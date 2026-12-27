"""Synthetic portable export destination ownership; no actual user file."""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import PurePosixPath
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.adapters import private_files
from mutaui.ui.controllers import settings_bundle_controller as controller


DESTINATION = "/synthetic-only/export.json"
PAYLOAD = '{"synthetic":true}\n'


class SyntheticPath:
    def __init__(self, value, fs):
        self.path = PurePosixPath(str(value))
        self.fs = fs

    def __str__(self):
        return str(self.path)

    def __truediv__(self, value):
        return SyntheticPath(self.path / value, self.fs)

    @property
    def parent(self):
        return SyntheticPath(self.path.parent, self.fs)

    @property
    def name(self):
        return self.path.name

    def with_name(self, name):
        return SyntheticPath(self.path.with_name(name), self.fs)

    def exists(self):
        return str(self) in self.fs.entries

    def is_symlink(self):
        entry = self.fs.entries.get(str(self))
        return entry is not None and stat.S_ISLNK(entry["metadata"].st_mode)

    def lstat(self):
        if not self.exists():
            raise FileNotFoundError(str(self))
        return self.fs.entries[str(self)]["metadata"]

    def mkdir(self, **_kwargs):
        pass

    def unlink(self, *, missing_ok=False):
        if str(self) not in self.fs.entries and not missing_ok:
            raise FileNotFoundError(str(self))
        self.fs.entries.pop(str(self), None)


class SyntheticStream:
    def __init__(self, fs, name):
        self.fs = fs
        self.name = name

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def fileno(self):
        return 101

    def flush(self):
        pass

    def write(self, data):
        payload = data.encode("utf-8") if isinstance(data, str) else data
        self.fs.put(self.name, payload)
        if self.fs.on_write is not None:
            action, self.fs.on_write = self.fs.on_write, None
            action()


class SyntheticFilesystem:
    def __init__(self):
        self.entries = {}
        self.generation = 0
        self.name = "posix"
        self.link_calls = []
        self.rename_calls = []
        self.replace_calls = []
        self.flush_calls = []
        self.on_write = None
        self.link_error = None

    def put(self, path, data, *, mode=stat.S_IFREG | 0o600, attributes=0):
        self.generation += 1
        self.entries[str(path)] = {
            "data": data,
            "metadata": SimpleNamespace(
                st_dev=11, st_ino=self.generation, st_mode=mode, st_size=len(data),
                st_mtime_ns=self.generation, st_ctime_ns=self.generation,
                st_file_attributes=attributes,
            ),
        }

    def rewrite(self, path, data):
        before = self.entries[str(path)]["metadata"]
        self.put(path, data, mode=before.st_mode, attributes=before.st_file_attributes)
        self.entries[str(path)]["metadata"].st_ino = before.st_ino

    def new_temporary(self, directory):
        name = str(PurePosixPath(str(directory)) / ".synthetic-temp")
        self.put(name, b"")
        return name

    def named_temporary(self, *, dir, **_kwargs):
        return SyntheticStream(self, self.new_temporary(dir))

    def mkstemp(self, *, dir, **_kwargs):
        name = self.new_temporary(dir)
        self.open_name = name
        return 101, name

    def fdopen(self, _fd, _mode):
        return SyntheticStream(self, self.open_name)

    def fsync(self, _fd):
        pass

    def link(self, source, target):
        self.link_calls.append((str(source), str(target)))
        if self.link_error is not None:
            raise self.link_error
        if str(target) in self.entries:
            raise FileExistsError(str(target))
        self.entries[str(target)] = self.entries[str(source)]

    def rename(self, source, target):
        self.rename_calls.append((str(source), str(target)))
        if str(target) in self.entries:
            raise FileExistsError(str(target))
        self.entries[str(target)] = self.entries.pop(str(source))

    def replace(self, source, target):
        self.replace_calls.append((str(source), str(target)))
        self.entries[str(target)] = self.entries.pop(str(source))

    def flush_directory(self, directory):
        self.flush_calls.append(str(directory))


class PortableExportTargetReviewTest(unittest.TestCase):
    def setUp(self):
        self.fs = SyntheticFilesystem()
        self.questions = []
        self.warnings = []
        self.information = []
        self.after_confirmation = None
        self.replace_answer = 1
        self.include_answer = 2
        owner = self

        class FakePath:
            def __new__(cls, value):
                return SyntheticPath(value, owner.fs)

            @staticmethod
            def home():
                return SyntheticPath("/synthetic-home", owner.fs)

        buttons = SimpleNamespace(Yes=1, No=2, Cancel=4)

        def question(_window, title, text, *_args):
            owner.questions.append((title, text))
            if title == "Include machine-specific paths?":
                return owner.include_answer
            if owner.after_confirmation is not None:
                callback, owner.after_confirmation = owner.after_confirmation, None
                callback()
            return owner.replace_answer

        def build(*_args, **kwargs):
            return SimpleNamespace(
                valid=True, text=PAYLOAD,
                warnings=["Machine-specific endpoint paths were included by explicit request."] if kwargs["include_local_paths"] else [],
            )

        dialog = SimpleNamespace(
            Option=SimpleNamespace(DontConfirmOverwrite=1),
            getSaveFileName=lambda *_args: (DESTINATION, ""),
        )
        message = SimpleNamespace(
            StandardButton=buttons, question=question,
            warning=lambda _window, title, body: owner.warnings.append((title, body)),
            information=lambda _window, title, body: owner.information.append((title, body)),
        )
        stack = ExitStack()
        self.addCleanup(stack.close)
        for obj, key, value in (
            (controller, "Path", FakePath),
            (controller, "os", self.fs),
            (controller, "tempfile", SimpleNamespace(NamedTemporaryFile=self.fs.named_temporary)),
            (controller, "QFileDialog", dialog),
            (controller, "QMessageBox", message),
            (controller, "active_language", lambda: "en"),
            (controller, "translate_text", lambda text, _language: text),
            (controller, "settings_path", lambda: FakePath("/synthetic-only/settings.json")),
            (controller, "load_profile_store", lambda _path: SimpleNamespace(valid=True, profiles=[])),
            (controller, "load_ignore_presets", lambda _path: SimpleNamespace(valid=True, presets=[])),
            (controller, "load_project_references", lambda _path: SimpleNamespace(valid=True, references=[])),
            (controller, "_load_portable_settings", lambda _path: SimpleNamespace(values={})),
            (controller, "build_bundle", build),
            (private_files, "Path", FakePath),
            (private_files, "os", self.fs),
            (private_files, "tempfile", SimpleNamespace(mkstemp=self.fs.mkstemp)),
            (private_files, "flush_directory", self.fs.flush_directory),
        ):
            stack.enter_context(patch.object(obj, key, value))

    def export(self):
        controller.SettingsBundleMixin().export_portable_bundle()

    def data(self):
        return self.fs.entries[DESTINATION]["data"]

    def test_new_target_uses_atomic_nonreplacement_existing_adapter(self):
        self.export()
        self.assertEqual(self.data(), PAYLOAD.encode())
        self.assertEqual(len(self.fs.link_calls), 1)
        self.assertEqual(self.fs.replace_calls, [])
        self.assertEqual(len(self.questions), 1)
        self.assertEqual(len(self.information), 1)
        self.assertEqual(self.warnings, [])

    def test_windows_fresh_export_does_not_require_hard_links(self):
        self.fs.name = "nt"
        self.fs.link_error = OSError("synthetic filesystem does not support hard links")
        self.export()
        self.assertEqual(self.data(), PAYLOAD.encode())
        self.assertEqual(len(self.fs.rename_calls), 1)
        self.assertEqual(self.fs.link_calls, [])
        self.assertEqual(self.fs.replace_calls, [])
        self.assertEqual(self.warnings, [])

    def test_windows_new_destination_race_never_replaces(self):
        self.fs.name = "nt"
        self.fs.on_write = lambda: self.fs.put(DESTINATION, b"new foreign file")
        self.export()
        self.assertEqual(self.data(), b"new foreign file")
        self.assertEqual(self.fs.replace_calls, [])
        self.assertEqual(len(self.fs.rename_calls), 1)
        self.assertIn("Select and confirm", self.warnings[-1][1])
        self.assertEqual(self.information, [])

    def test_target_appearing_during_temp_write_never_overwritten(self):
        self.fs.on_write = lambda: self.fs.put(DESTINATION, b"new foreign file")
        self.export()
        self.assertEqual(self.data(), b"new foreign file")
        self.assertEqual(self.fs.replace_calls, [])
        self.assertEqual(len(self.information), 0)
        self.assertIn("Select and confirm", self.warnings[-1][1])
        self.assertEqual(len(self.fs.entries), 1)

    def test_target_replaced_during_confirmation_never_overwritten(self):
        self.fs.put(DESTINATION, b"original")
        self.after_confirmation = lambda: self.fs.put(DESTINATION, b"newer file")
        self.export()
        self.assertEqual(self.data(), b"newer file")
        self.assertEqual(self.fs.replace_calls, [])
        self.assertEqual(len(self.information), 0)
        self.assertIn("Select and confirm", self.warnings[-1][1])

    def test_same_size_target_rewritten_during_temp_never_overwritten(self):
        self.fs.put(DESTINATION, b"old value")
        self.fs.on_write = lambda: self.fs.rewrite(DESTINATION, b"new value")
        self.export()
        self.assertEqual(self.data(), b"new value")
        self.assertEqual(self.fs.replace_calls, [])
        self.assertEqual(len(self.information), 0)

    def test_unchanged_explicit_replace_keeps_normal_flow(self):
        self.fs.put(DESTINATION, b"old")
        self.include_answer = 1
        self.export()
        self.assertEqual(self.data(), PAYLOAD.encode())
        self.assertEqual(len(self.fs.replace_calls), 1)
        self.assertEqual(self.fs.link_calls, [])
        self.assertEqual(len(self.questions), 2)
        self.assertIn("included by explicit request", self.information[-1][1])
        self.assertEqual(self.warnings, [])

    def test_confirmed_target_disappears_before_replace_is_not_recreated(self):
        self.fs.put(DESTINATION, b"original")
        self.after_confirmation = lambda: self.fs.entries.pop(DESTINATION)
        self.export()
        self.assertNotIn(DESTINATION, self.fs.entries)
        self.assertEqual(self.fs.replace_calls, [])
        self.assertEqual(self.information, [])
        self.assertTrue(self.warnings)

    def test_explicit_cancel_keeps_original(self):
        self.fs.put(DESTINATION, b"original")
        self.replace_answer = 4
        self.export()
        self.assertEqual(self.data(), b"original")
        self.assertEqual(self.fs.replace_calls, [])
        self.assertEqual(self.fs.link_calls, [])
        self.assertEqual(self.information, [])
        self.assertEqual(self.warnings, [])

    def test_nonregular_and_reparse_destination_refused(self):
        for mode, attributes in ((stat.S_IFLNK | 0o777, 0), (stat.S_IFREG | 0o600, 0x400), (stat.S_IFIFO | 0o600, 0)):
            with self.subTest(mode=mode, attributes=attributes):
                self.fs.put(DESTINATION, b"preserve", mode=mode, attributes=attributes)
                self.export()
                self.assertEqual(self.data(), b"preserve")
                self.assertEqual(self.fs.replace_calls, [])
                self.assertEqual(self.fs.link_calls, [])
                self.assertEqual(self.information, [])
                self.assertTrue(self.warnings)

    def test_czech_changed_destination_warning(self):
        self.fs.put(DESTINATION, b"original")
        self.after_confirmation = lambda: self.fs.put(DESTINATION, b"newer file")
        with patch.object(controller, "active_language", lambda: "cs"):
            self.export()
        self.assertEqual(self.data(), b"newer file")
        self.assertIn("Znovu vyberte a potvrďte cíl", self.warnings[-1][1])

    def test_fresh_no_replace_primitive_failure_has_no_destructive_fallback(self):
        self.fs.link_error = OSError("synthetic filesystem does not support atomic link")
        self.export()
        self.assertNotIn(DESTINATION, self.fs.entries)
        self.assertEqual(self.fs.replace_calls, [])
        self.assertEqual(self.information, [])
        self.assertIn("Could not save bundle", self.warnings[-1][1])


if __name__ == "__main__":
    unittest.main()
