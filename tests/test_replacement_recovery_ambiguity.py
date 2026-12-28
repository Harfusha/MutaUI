from contextlib import nullcontext
from pathlib import PurePosixPath
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.services import replacement_journal as journal_module
from mutaui.services.replacement_journal import (
    ReplacementJournal,
    pending_replacements,
    recover_replacement,
)


class VirtualPath(PurePosixPath):
    files = {}
    directories = set()
    writes = 0

    def is_symlink(self):
        return False

    def exists(self):
        return self in self.files or self in self.directories

    def mkdir(self, **_kwargs):
        self.directories.add(self)

    def iterdir(self):
        return iter(path for path in self.files if path.parent == self)

    def unlink(self):
        del self.files[self]

    def stat(self):
        return SimpleNamespace(st_mtime_ns=1)


class Backend:
    OLD = "sync-original-1"
    NEW = "sync-replacement-2"
    RESTORED = "sync-restored-3"

    def __init__(self, sessions):
        self.sessions = set(sessions)
        self.commands = []
        self.observations = []
        self.fingerprint = "a" * 64

    def session_exists(self, identifier):
        self.observations.append(("exists", identifier))
        return identifier in self.sessions

    def current_fingerprint(self, identifier):
        self.observations.append(("fingerprint", identifier))
        return self.fingerprint

    def verify(self, identifier, configuration):
        self.observations.append(("verify", identifier))
        return identifier in self.sessions and bool(configuration)

    def create(self, arguments):
        self.commands.append(("create", tuple(arguments)))
        self.sessions.add(self.RESTORED)
        return self.RESTORED

    def resume_exact(self, identifier):
        assert identifier in self.sessions
        self.commands.append(("resume", identifier))

    def terminate_exact(self, identifier):
        self.commands.append(("terminate", identifier))
        self.sessions.remove(identifier)


class RecoveryAmbiguityTests(unittest.TestCase):
    def setUp(self):
        VirtualPath.files = {}
        VirtualPath.directories = set()
        VirtualPath.writes = 0
        self.root = VirtualPath("/synthetic/replacement-journal")
        self.metadata = []

        def write(path, payload):
            VirtualPath.files[path] = bytes(payload)
            VirtualPath.writes += 1

        def finalize(_journal, identifier, arguments, *, restored=False):
            self.metadata.append((identifier, tuple(arguments), restored))

        changes = patch.multiple(
            journal_module,
            Path=VirtualPath,
            profile_lock=lambda _path: nullcontext(),
            read_private_bytes=lambda path, **_kwargs: VirtualPath.files.get(path),
            atomic_private_write=write,
            flush_directory=lambda _path: None,
        )
        self.addCleanup(changes.stop)
        changes.start()
        metadata = patch.object(ReplacementJournal, "finalize_metadata", finalize)
        self.addCleanup(metadata.stop)
        metadata.start()
        self.request = SimpleNamespace(
            plan=SimpleNamespace(plan_id="plan-1"),
            previous_session_identifier=Backend.OLD,
            kind="sync",
            source_sha256="a" * 64,
            old_create_arguments=("sync", "create", "local", "remote", "--paused"),
            new_create_arguments=("sync", "create", "local2", "remote2", "--paused"),
            old_configuration={"mode": "two-way-safe"},
            new_configuration={"mode": "one-way-safe"},
            previous_paused=False,
        )

    def prepare(self, phases, *, paused=False):
        self.request.previous_paused = paused
        with ReplacementJournal(self.root, Backend.OLD) as journal:
            journal.begin(self.request)
            for phase, kwargs in phases:
                journal.advance(phase, **kwargs)
        return pending_replacements(self.root)[0]

    def recover(self, reviewed, sessions):
        backend = Backend(sessions)
        receipt = recover_replacement(
            self.root, Backend.OLD, backend, consent=True,
            reviewed_record=reviewed, audit=lambda _event: None,
        )
        return receipt, backend

    def assert_refused(self, reviewed, sessions, reason):
        before = dict(VirtualPath.files)
        writes = VirtualPath.writes
        receipt, backend = self.recover(reviewed, sessions)
        self.assertTrue(receipt.recovery_uncertain)
        self.assertFalse(receipt.verified)
        self.assertIn(reason, receipt.error)
        self.assertEqual(backend.commands, [])
        self.assertEqual(backend.sessions, set(sessions))
        self.assertEqual(self.metadata, [])
        self.assertEqual(VirtualPath.writes, writes)
        self.assertEqual(VirtualPath.files, before)
        self.assertEqual(pending_replacements(self.root), (reviewed,))
        return backend

    def cleaned_then_restored(self, *, phase="restore-created", restored_id=Backend.RESTORED):
        phases = [
            ("terminating", {}), ("terminated", {}), ("creating", {}),
            ("created", {"new_identifier": Backend.NEW}),
            ("failed", {"outcome_uncertain": False}),
            ("cleaning", {}), ("cleaned", {}), ("restoring", {}),
            ("restore-created", {"restored_identifier": restored_id}),
        ]
        if phase != "restore-created":
            phases.append((phase, {"outcome_uncertain": False}))
        return phases

    def test_both_live_after_restore_created_are_not_guessed(self):
        reviewed = self.prepare(self.cleaned_then_restored())
        backend = self.assert_refused(
            reviewed, [Backend.NEW, Backend.RESTORED], "Both the recorded replacement and restore"
        )
        self.assertEqual(backend.observations, [
            ("exists", Backend.OLD), ("exists", Backend.NEW), ("exists", Backend.RESTORED)
        ])

    def test_both_live_after_verified_restore_metadata_failure_stay_pending(self):
        reviewed = self.prepare(self.cleaned_then_restored(phase="restore-native-verified"))
        self.assertFalse(reviewed.outcome_uncertain)
        self.assert_refused(
            reviewed, [Backend.NEW, Backend.RESTORED], "Both the recorded replacement and restore"
        )

    def test_single_live_id_with_two_persisted_roles_is_ambiguous(self):
        # The existing record schema admits the same ID in both roles.
        reviewed = self.prepare(self.cleaned_then_restored(restored_id=Backend.NEW))
        self.assertEqual(reviewed.new_identifier, reviewed.restored_identifier)
        self.assert_refused(reviewed, [Backend.NEW], "Both the recorded replacement and restore")

    def test_live_cleanup_target_remains_uncertain_even_with_old_false_flag(self):
        reviewed = self.prepare([
            ("terminating", {}), ("terminated", {}), ("creating", {}),
            ("created", {"new_identifier": Backend.NEW}),
            ("failed", {"outcome_uncertain": False}), ("cleaning", {}),
        ])
        self.assertEqual(reviewed.phase, "cleaning")
        self.assertEqual(reviewed.operation_phase, "cleaning")
        self.assertFalse(reviewed.outcome_uncertain)
        self.assert_refused(reviewed, [Backend.NEW], "Replacement cleanup is still uncertain")

    def test_live_cleanup_target_with_uncertainty_flag_also_remains_pending(self):
        reviewed = self.prepare([
            ("creating", {}), ("created", {"new_identifier": Backend.NEW}),
            ("failed", {"outcome_uncertain": True}), ("cleaning", {}),
        ])
        self.assertTrue(reviewed.outcome_uncertain)
        self.assert_refused(reviewed, [Backend.NEW], "Replacement cleanup is still uncertain")

    def test_absent_cleanup_target_preserves_explicit_restore_path(self):
        reviewed = self.prepare([
            ("creating", {}), ("created", {"new_identifier": Backend.NEW}),
            ("failed", {"outcome_uncertain": False}), ("cleaning", {}),
        ])
        receipt, backend = self.recover(reviewed, [])
        self.assertFalse(receipt.recovery_uncertain)
        self.assertTrue(receipt.restore_attempted)
        self.assertEqual(receipt.restored_session_identifier, Backend.RESTORED)
        self.assertEqual(backend.commands, [
            ("create", self.request.old_create_arguments), ("resume", Backend.RESTORED)
        ])
        self.assertEqual(self.metadata, [(Backend.RESTORED, self.request.old_create_arguments, True)])
        self.assertEqual(pending_replacements(self.root), ())

    def test_single_known_replacement_still_verifies_and_resumes(self):
        reviewed = self.prepare([
            ("creating", {}), ("created", {"new_identifier": Backend.NEW}),
        ])
        receipt, backend = self.recover(reviewed, [Backend.NEW])
        self.assertTrue(receipt.verified)
        self.assertFalse(receipt.recovery_uncertain)
        self.assertEqual(backend.commands, [("resume", Backend.NEW)])
        self.assertEqual(self.metadata, [(Backend.NEW, self.request.new_create_arguments, False)])
        self.assertEqual(pending_replacements(self.root), ())

    def test_single_known_paused_replacement_is_not_resumed(self):
        reviewed = self.prepare([
            ("creating", {}), ("created", {"new_identifier": Backend.NEW}),
        ], paused=True)
        receipt, backend = self.recover(reviewed, [Backend.NEW])
        self.assertTrue(receipt.verified)
        self.assertEqual(backend.commands, [])
        self.assertEqual(self.metadata, [(Backend.NEW, self.request.new_create_arguments, False)])
        self.assertEqual(pending_replacements(self.root), ())

    def test_single_verified_restored_session_finishes_metadata_without_resume(self):
        reviewed = self.prepare(self.cleaned_then_restored(phase="restore-native-verified"))
        receipt, backend = self.recover(reviewed, [Backend.RESTORED])
        self.assertFalse(receipt.recovery_uncertain)
        self.assertTrue(receipt.restore_attempted)
        self.assertEqual(receipt.restored_session_identifier, Backend.RESTORED)
        self.assertEqual(backend.commands, [])
        self.assertEqual(self.metadata, [(Backend.RESTORED, self.request.old_create_arguments, True)])
        self.assertEqual(pending_replacements(self.root), ())

    def test_original_only_still_reconciles_without_native_mutation(self):
        reviewed = self.prepare([])
        receipt, backend = self.recover(reviewed, [Backend.OLD])
        self.assertFalse(receipt.recovery_uncertain)
        self.assertFalse(receipt.verified)
        self.assertEqual(backend.commands, [])
        self.assertEqual(self.metadata, [])
        self.assertEqual(pending_replacements(self.root), ())

    def test_live_terminating_original_remains_pending_even_with_old_false_flag(self):
        reviewed = self.prepare([("terminating", {})])
        self.assertEqual(reviewed.phase, "terminating")
        self.assertEqual(reviewed.operation_phase, "terminating")
        self.assertFalse(reviewed.outcome_uncertain)
        self.assert_refused(reviewed, [Backend.OLD], "Native sessions changed")

    def test_live_terminating_original_with_uncertainty_flag_remains_pending(self):
        reviewed = self.prepare([("terminating", {"outcome_uncertain": True})])
        self.assertTrue(reviewed.outcome_uncertain)
        self.assert_refused(reviewed, [Backend.OLD], "Native sessions changed")

    def test_definitive_failed_termination_still_reconciles_original(self):
        reviewed = self.prepare([
            ("terminating", {}), ("failed", {"outcome_uncertain": False}),
        ])
        self.assertEqual(reviewed.operation_phase, "terminating")
        receipt, backend = self.recover(reviewed, [Backend.OLD])
        self.assertFalse(receipt.recovery_uncertain)
        self.assertFalse(receipt.verified)
        self.assertEqual(backend.commands, [])
        self.assertEqual(self.metadata, [])
        self.assertEqual(pending_replacements(self.root), ())

    def test_absent_terminating_original_still_allows_explicit_restore(self):
        reviewed = self.prepare([("terminating", {})])
        receipt, backend = self.recover(reviewed, [])
        self.assertFalse(receipt.recovery_uncertain)
        self.assertTrue(receipt.restore_attempted)
        self.assertEqual(receipt.restored_session_identifier, Backend.RESTORED)
        self.assertEqual(backend.commands, [
            ("create", self.request.old_create_arguments), ("resume", Backend.RESTORED)
        ])
        self.assertEqual(self.metadata, [(Backend.RESTORED, self.request.old_create_arguments, True)])
        self.assertEqual(pending_replacements(self.root), ())

    def test_original_and_replacement_conflict_remains_blocked(self):
        reviewed = self.prepare([
            ("creating", {}), ("created", {"new_identifier": Backend.NEW}),
        ])
        self.assert_refused(reviewed, [Backend.OLD, Backend.NEW], "Native sessions changed")


if __name__ == "__main__":
    unittest.main()
