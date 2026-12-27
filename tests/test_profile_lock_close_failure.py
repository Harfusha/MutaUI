"""Profile lock owner handoff; real threads, synthetic OS descriptors only."""
import stat
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from mutaui.adapters import private_files


class SyntheticDirectory:
    def __init__(self, value, *, symlink=False):
        self.value = value
        self.symlink = symlink

    def mkdir(self, **kwargs):
        assert kwargs == {"parents": True, "exist_ok": True}

    def resolve(self):
        return self.value

    def __truediv__(self, name):
        assert name == ".mutaui-profile.lock"
        return self

    def is_symlink(self):
        return self.symlink


class SyntheticOS:
    """No filesystem, process lock, descriptor or native lock call is made."""

    O_RDWR = 2
    O_CREAT = 64
    O_NOFOLLOW = 128
    SEEK_SET = 0

    def __init__(self, name):
        self.name = name
        self.guard = threading.Lock()
        self.opened = {}
        self.locked = {}
        self.close_calls = []
        self.native_attempts = []
        self.write_calls = []
        self.seek_calls = []
        self.sequence = 100
        self.next_close = None
        self.next_open_error = None
        self.next_bad_metadata = False
        self.next_native_error = False
        self.fcntl = SimpleNamespace(LOCK_EX=1, LOCK_NB=2, flock=self.flock)
        self.msvcrt = SimpleNamespace(LK_NBLCK=7, locking=self.locking)

    def import_module(self, name):
        if name == "fcntl":
            assert self.name == "posix"
            return self.fcntl
        assert name == "msvcrt" and self.name == "nt"
        return self.msvcrt

    def open(self, path, flags, mode):
        assert flags == self.O_RDWR | self.O_CREAT | self.O_NOFOLLOW
        assert mode == 0o600
        with self.guard:
            if self.next_open_error:
                error, self.next_open_error = self.next_open_error, None
                raise error
            self.sequence += 1
            self.opened[self.sequence] = path.value
            return self.sequence

    def fstat(self, descriptor):
        assert descriptor in self.opened
        if self.next_bad_metadata:
            self.next_bad_metadata = False
            return SimpleNamespace(st_mode=stat.S_IFDIR, st_nlink=1, st_size=0)
        return SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_nlink=1, st_size=0)

    def write(self, descriptor, payload):
        assert self.name == "nt" and payload == b"\0"
        self.write_calls.append(descriptor)
        return 1

    def lseek(self, descriptor, offset, mode):
        assert self.name == "nt" and (offset, mode) == (0, self.SEEK_SET)
        self.seek_calls.append(descriptor)
        return 0

    def flock(self, descriptor, mode):
        assert self.name == "posix" and mode == 3
        self.acquire_native(descriptor)

    def locking(self, descriptor, mode, size):
        assert self.name == "nt" and (mode, size) == (7, 1)
        self.acquire_native(descriptor)

    def acquire_native(self, descriptor):
        with self.guard:
            key = self.opened[descriptor]
            self.native_attempts.append((key, descriptor))
            if self.next_native_error:
                self.next_native_error = False
                raise OSError("synthetic native lock denied")
            if key in self.locked:
                raise OSError("synthetic existing native lock remains")
            self.locked[key] = descriptor

    def close(self, descriptor):
        with self.guard:
            self.close_calls.append(descriptor)
            assert descriptor in self.opened, "a descriptor must never be closed twice"
            behaviour, self.next_close = self.next_close, None
            if behaviour == "retained-error":
                raise OSError("synthetic native close uncertain")
            self.release_descriptor(descriptor)
            if behaviour == "released-error":
                raise OSError("synthetic native close uncertain")
            if behaviour == "interrupt":
                raise KeyboardInterrupt("synthetic close interrupted")

    def release_descriptor(self, descriptor):
        key = self.opened.pop(descriptor)
        if self.locked.get(key) == descriptor:
            del self.locked[key]

    def observe_external_release(self, descriptor):
        # Models a later independent native release, not a close retry from MutaUI.
        with self.guard:
            self.release_descriptor(descriptor)


class ProfileLockCloseFailureTests(unittest.TestCase):
    def setUp(self):
        self.directory = SyntheticDirectory("/synthetic/profile-A")

    def configure(self, name):
        fake = SyntheticOS(name)
        patcher = patch.multiple(private_files, os=fake, import_module=fake.import_module,
                                 _LOCKS={}, _LOCKS_GUARD=threading.Lock(),
                                 _HELD=threading.local())
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake

    def owner_then_contender(self, owner, contender):
        """Keep the original thread alive to expose a leaked real RLock."""
        owner_finished = threading.Event()
        stop_owner = threading.Event()
        outcome = []

        def run_owner():
            try:
                owner()
            except BaseException as exc:
                outcome.append(exc)
            finally:
                outcome.append(set(getattr(private_files._HELD, "directories", set())))
                owner_finished.set()
                stop_owner.wait(3.0)

        thread = threading.Thread(target=run_owner)
        thread.start()
        try:
            self.assertTrue(owner_finished.wait(2.0), "owner did not finish")
            return outcome, contender()
        finally:
            stop_owner.set()
            thread.join(2.0)
            self.assertFalse(thread.is_alive(), "synthetic worker did not exit")

    def attempt_lock(self, directory=None):
        try:
            with private_files.profile_lock(directory or self.directory):
                return "acquired"
        except OSError as exc:
            return str(exc)

    def simple_handoff(self, name, behaviour, *, invalid_metadata=False, native_denied=False):
        fake = self.configure(name)
        fake.next_close = behaviour
        fake.next_bad_metadata = invalid_metadata
        fake.next_native_error = native_denied
        def owner():
            with private_files.profile_lock(self.directory):
                if invalid_metadata or native_denied:
                    self.fail("unvalidated native lock entered body")
        outcome, handoff = self.owner_then_contender(owner, self.attempt_lock)
        self.assertEqual(len(outcome), 2)
        self.assertIsInstance(outcome[0], KeyboardInterrupt if behaviour == "interrupt" else OSError)
        self.assertEqual(outcome[1], set())
        self.assertEqual(handoff, "acquired")
        self.assertEqual(fake.close_calls, [101,102])
        self.assertEqual(fake.locked, {})
        self.assertEqual(fake.opened, {})

    def test_posix_close_failure_does_not_strand_different_worker(self):
        self.simple_handoff("posix", "released-error")

    def test_windows_close_failure_does_not_strand_different_worker(self):
        self.simple_handoff("nt", "released-error")

    def test_close_failure_after_bad_lock_file_still_releases_local_guard(self):
        self.simple_handoff("posix", "released-error", invalid_metadata=True)

    def test_close_failure_after_native_admission_refusal_releases_local_guard(self):
        self.simple_handoff("posix", "released-error", native_denied=True)

    def test_base_exception_from_native_close_releases_local_guard(self):
        self.simple_handoff("posix", "interrupt")

    def test_native_close_uncertainty_never_skips_later_OS_admission_or_retries_close(self):
        fake = self.configure("posix")
        fake.next_close = "retained-error"
        def owner():
            with private_files.profile_lock(self.directory):
                pass
        def contender():
            denied = self.attempt_lock()
            self.assertEqual(denied, "synthetic existing native lock remains")
            self.assertEqual(fake.close_calls, [101,102])
            self.assertEqual(fake.locked, {self.directory.value:101})
            # No production close retry. A separate fake OS observation releases its lock.
            fake.observe_external_release(101)
            return self.attempt_lock()
        outcome, handoff = self.owner_then_contender(owner, contender)
        self.assertEqual(str(outcome[0]), "synthetic native close uncertain")
        self.assertEqual(outcome[1], set())
        self.assertEqual(handoff, "acquired")
        self.assertEqual(fake.close_calls, [101,102,103])
        self.assertEqual(len(fake.native_attempts), 3)

    def test_nested_reentrant_outer_close_failure_releases_both_local_acquisitions(self):
        fake = self.configure("nt")
        fake.next_close = "released-error"
        activity = []
        def owner():
            with private_files.profile_lock(self.directory):
                with private_files.profile_lock(self.directory):
                    activity.append(len(fake.native_attempts))
        outcome, handoff = self.owner_then_contender(owner, self.attempt_lock)
        self.assertEqual(activity, [1])
        self.assertEqual(str(outcome[0]), "synthetic native close uncertain")
        self.assertEqual(outcome[1], set())
        self.assertEqual(handoff, "acquired")
        self.assertEqual(fake.close_calls, [101,102])
        self.assertEqual(fake.write_calls, [101,102])
        self.assertEqual(fake.seek_calls, [101,102])

    def test_open_error_releases_guard_without_closing_unowned_descriptor(self):
        fake = self.configure("posix")
        fake.next_open_error = OSError("synthetic open denied")
        outcome, handoff = self.owner_then_contender(
            lambda: self.open_body(), self.attempt_lock)
        self.assertEqual(str(outcome[0]), "synthetic open denied")
        self.assertEqual(handoff, "acquired")
        self.assertEqual(fake.close_calls, [101])

    def open_body(self):
        with private_files.profile_lock(self.directory):
            pass

    def test_body_exception_and_close_failure_preserve_error_chain_and_release_guard(self):
        fake = self.configure("posix")
        fake.next_close = "released-error"
        def owner():
            with private_files.profile_lock(self.directory):
                raise ValueError("synthetic save failure before close")
        outcome, handoff = self.owner_then_contender(owner, self.attempt_lock)
        self.assertIsInstance(outcome[0], OSError)
        self.assertIsInstance(outcome[0].__context__, ValueError)
        self.assertEqual(str(outcome[0].__context__), "synthetic save failure before close")
        self.assertEqual(handoff, "acquired")
        self.assertEqual(fake.close_calls, [101,102])

    def test_symlink_refusal_releases_guard_without_native_open(self):
        fake = self.configure("posix")
        self.directory.symlink = True
        def contender():
            self.directory.symlink = False
            return self.attempt_lock()
        outcome, handoff = self.owner_then_contender(self.open_body, contender)
        self.assertIn("cannot be a symbolic link", str(outcome[0]))
        self.assertEqual(handoff, "acquired")
        self.assertEqual(fake.close_calls, [101])
        self.assertEqual(len(fake.native_attempts), 1)

    def test_normal_reentrant_lock_excludes_other_thread_and_independent_scope_works(self):
        fake = self.configure("posix")
        entered, finish = threading.Event(), threading.Event()
        errors = []
        def owner():
            try:
                with private_files.profile_lock(self.directory):
                    with private_files.profile_lock(self.directory):
                        entered.set()
                        self.assertTrue(finish.wait(2.0))
            except BaseException as exc:
                errors.append(exc)
        thread = threading.Thread(target=owner)
        thread.start()
        try:
            self.assertTrue(entered.wait(2.0))
            self.assertIn("being changed", self.attempt_lock())
            self.assertEqual(len(fake.native_attempts), 1)
            self.assertEqual(self.attempt_lock(SyntheticDirectory("/synthetic/profile-B")), "acquired")
        finally:
            finish.set()
            thread.join(2.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(self.attempt_lock(), "acquired")
        self.assertEqual(len(fake.native_attempts), 3)
        self.assertEqual(sorted(fake.close_calls), [101,102,103])

    def test_normal_body_exception_propagates_with_no_leaked_lock(self):
        fake = self.configure("posix")
        def owner():
            with private_files.profile_lock(self.directory):
                raise ValueError("synthetic body failure")
        outcome, handoff = self.owner_then_contender(owner, self.attempt_lock)
        self.assertIsInstance(outcome[0], ValueError)
        self.assertEqual(outcome[1], set())
        self.assertEqual(handoff, "acquired")
        self.assertEqual(fake.close_calls, [101,102])


if __name__ == "__main__":
    unittest.main()
