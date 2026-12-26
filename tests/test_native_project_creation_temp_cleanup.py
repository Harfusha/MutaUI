"""Synthetic project creation failures must not leak or retarget temporary YAML."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mutaui.projects import native_project as project


_TEXT = "sync:\n  local:\n    alpha: ./src\n    beta: ./copy\n"


class _FaultStream:
    def __init__(self, stream, fault, error):
        self.stream = stream
        self.fault = fault
        self.error = error
        self.name = stream.name

    def __enter__(self):
        self.stream.__enter__()
        return self

    def write(self, payload):
        if self.fault == "write":
            self.stream.write(payload[:4])
            raise self.error
        return self.stream.write(payload)

    def flush(self):
        if self.fault == "flush":
            raise self.error
        return self.stream.flush()

    def fileno(self):
        return self.stream.fileno()

    def __exit__(self, kind, value, trace):
        result = self.stream.__exit__(kind, value, trace)
        if kind is None and self.fault == "close":
            raise self.error
        if kind is None and self.fault == "reoccupy":
            path = Path(self.name)
            path.rename(path.with_suffix(".original"))
            path.write_bytes(b"synthetic foreign replacement")
        return result


class NativeProjectCreationTemporaryCleanupTests(unittest.TestCase):
    def _fail_before_link(self, fault):
        error = OSError(f"synthetic {fault} failure")
        create_temp = tempfile.NamedTemporaryFile
        with tempfile.TemporaryDirectory(prefix="muta-project-fault-") as directory:
            root = Path(directory)
            target = root / "mutagen.yml"
            with patch.object(
                project.tempfile, "NamedTemporaryFile",
                side_effect=lambda **kw: _FaultStream(create_temp(**kw), fault, error),
            ), patch.object(
                project.os, "fsync",
                side_effect=error if fault == "fsync" else os.fsync,
            ), patch.object(
                project.os, "link",
                side_effect=AssertionError("Failure must precede publication"),
            ) as link:
                with self.assertRaises(OSError) as caught:
                    project.create_native_project_file(target, _TEXT)
                self.assertIs(caught.exception, error)
                link.assert_not_called()
            self.assertFalse(target.exists())
            self.assertEqual(list(root.glob(".mutagen-project-*.tmp")), [])

    def test_write_failure_removes_owned_temporary(self):
        self._fail_before_link("write")

    def test_flush_failure_removes_owned_temporary(self):
        self._fail_before_link("flush")

    def test_fsync_failure_removes_owned_temporary(self):
        self._fail_before_link("fsync")

    def test_close_failure_removes_closed_owned_temporary(self):
        self._fail_before_link("close")

    def test_cleanup_failure_keeps_originating_error(self):
        error = OSError("synthetic original write failure")
        cleanup = OSError("synthetic cleanup failure")
        create_temp = tempfile.NamedTemporaryFile
        unlink = Path.unlink
        with tempfile.TemporaryDirectory(prefix="muta-project-fault-") as directory:
            root = Path(directory)
            target = root / "mutagen.yml"

            def fail_owned_path(path, *args, **kwargs):
                if path.parent == root and path.name.startswith(".mutagen-project-"):
                    raise cleanup
                return unlink(path, *args, **kwargs)

            with patch.object(
                project.tempfile, "NamedTemporaryFile",
                side_effect=lambda **kw: _FaultStream(create_temp(**kw), "write", error),
            ), patch.object(Path, "unlink", fail_owned_path):
                with self.assertRaises(OSError) as caught:
                    project.create_native_project_file(target, _TEXT)
                self.assertIs(caught.exception, error)
                self.assertTrue(any("cleanup" in note.lower()
                                    for note in getattr(caught.exception, "__notes__", ())))
            self.assertFalse(target.exists())
            self.assertEqual(len(list(root.glob(".mutagen-project-*.tmp"))), 1)

    def test_reoccupied_temporary_is_not_published_or_deleted(self):
        create_temp = tempfile.NamedTemporaryFile
        with tempfile.TemporaryDirectory(prefix="muta-project-fault-") as directory:
            root = Path(directory)
            target = root / "mutagen.yml"
            with patch.object(
                project.tempfile, "NamedTemporaryFile",
                side_effect=lambda **kw: _FaultStream(create_temp(**kw), "reoccupy", None),
            ), patch.object(
                project.os, "link",
                side_effect=AssertionError("Different temporary identity must not be published"),
            ) as link:
                with self.assertRaisesRegex(OSError, "identity"):
                    project.create_native_project_file(target, _TEXT)
                link.assert_not_called()
            self.assertFalse(target.exists())
            replacements = list(root.glob(".mutagen-project-*.tmp"))
            self.assertEqual(len(replacements), 1)
            self.assertEqual(replacements[0].read_bytes(), b"synthetic foreign replacement")

    def test_existing_destination_is_unchanged_without_allocation(self):
        with tempfile.TemporaryDirectory(prefix="muta-project-fault-") as directory:
            target = Path(directory) / "mutagen.yml"
            target.write_bytes(b"synthetic existing project")
            with patch.object(
                project.tempfile, "NamedTemporaryFile",
                side_effect=AssertionError("Existing destination must not allocate"),
            ) as create:
                with self.assertRaisesRegex(project.ProjectStoreError, "already exists"):
                    project.create_native_project_file(target, _TEXT)
                create.assert_not_called()
            self.assertEqual(target.read_bytes(), b"synthetic existing project")

    def test_competing_destination_remains_and_own_temporary_is_removed(self):
        with tempfile.TemporaryDirectory(prefix="muta-project-fault-") as directory:
            root = Path(directory)
            target = root / "mutagen.yml"
            error = FileExistsError("synthetic competing destination")

            def compete(_source, destination):
                self.assertEqual(destination, target)
                target.write_bytes(b"synthetic competing data")
                raise error

            with patch.object(project.os, "link", compete):
                with self.assertRaises(FileExistsError) as caught:
                    project.create_native_project_file(target, _TEXT)
                self.assertIs(caught.exception, error)
            self.assertEqual(target.read_bytes(), b"synthetic competing data")
            self.assertEqual(list(root.glob(".mutagen-project-*.tmp")), [])

    def test_success_publishes_exact_bytes_and_no_temporary(self):
        with tempfile.TemporaryDirectory(prefix="muta-project-fault-") as directory:
            root = Path(directory)
            target = root / "mutagen.yml"
            snapshot = project.create_native_project_file(target, _TEXT)
            self.assertEqual(snapshot.path, target.absolute())
            self.assertEqual(target.read_bytes(), _TEXT.encode("utf-8"))
            self.assertEqual(list(root.glob(".mutagen-project-*.tmp")), [])
