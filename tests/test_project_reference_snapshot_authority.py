"""Project bookmark parsing and CAS must share one immutable byte observation."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from mutaui.projects import native_project as projects


_ROOT = Path("C:/synthetic-bookmark-fixture") if os.name == "nt" else Path("/synthetic-bookmark-fixture")
_STORE = _ROOT / "projects.json"
_CREATED = "2026-01-01T00:00:00+00:00"
_NO_CHANGE = object()


def _project_path(name):
    return str(_ROOT / name / "mutagen.yml")


def _bytes(*names):
    return json.dumps({
        "schema_version": projects.PROJECT_STORE_SCHEMA,
        "projects": [{"id": name, "name": name, "path": _project_path(name),
                      "created_at": _CREATED} for name in names],
    }).encode("utf-8")


class _VirtualReferenceFile:
    def __init__(self, value=None, *, replace_after_first=_NO_CHANGE, first_missing_exception=False,
                 fail_reads=()):
        self.value = value
        self.replace_after_first = replace_after_first
        self.first_missing_exception = first_missing_exception
        self.fail_reads = set(fail_reads)
        self.reads = 0
        self.writes = []
        self.locks = []

    def read(self, path, *, limit):
        assert Path(path) == _STORE and limit == projects.PROJECT_STORE_MAX_BYTES
        self.reads += 1
        if self.reads in self.fail_reads:
            raise OSError("synthetic read failure")
        old = self.value
        if self.reads == 1 and self.replace_after_first is not _NO_CHANGE:
            self.value = self.replace_after_first
        if self.reads == 1 and self.first_missing_exception:
            raise FileNotFoundError("synthetic absent source")
        if old is not None and len(old) > limit:
            raise ValueError("synthetic file exceeds limit")
        return old

    def write(self, path, payload):
        assert Path(path) == _STORE
        self.writes.append(payload)
        self.value = payload

    def lock(self, parent):
        assert Path(parent) == _STORE.parent
        self.locks.append(str(parent))
        return nullcontext()

    @contextmanager
    def installed(self):
        # Actual parser/store/CAS and byte serialization, virtual bounded local
        # I/O. Avoid resolving paths against any real user filesystem.
        with patch.object(projects, "read_private_bytes", self.read), \
             patch.object(projects, "atomic_private_write", self.write), \
             patch.object(projects, "profile_lock", self.lock), \
             patch.object(projects.os.path, "realpath", lambda path: os.path.normpath(path)), \
             patch.object(Path, "mkdir", lambda *_a, **_kw: None):
            yield self

    def names(self):
        if self.value is None:
            return []
        return [row["name"] for row in json.loads(self.value)["projects"]]


class ProjectReferenceSnapshotAuthorityTests(unittest.TestCase):
    def test_inter_read_add_cannot_erase_concurrent_reference(self):
        updated = _bytes("first", "concurrent")
        world = _VirtualReferenceFile(_bytes("first"), replace_after_first=updated)
        with world.installed():
            store = projects.ProjectReferenceStore(_STORE)
            with self.assertRaisesRegex(projects.ProjectStoreError, "changed on disk"):
                store.add(_project_path("new"), "new")
        self.assertEqual(world.value, updated)
        self.assertEqual(world.writes, [])
        self.assertEqual(world.names(), ["first", "concurrent"])
        self.assertEqual([r.name for r in store.references], ["first"])

    def test_inter_read_remove_cannot_erase_another_concurrent_reference(self):
        updated = _bytes("remove", "keep", "concurrent")
        world = _VirtualReferenceFile(_bytes("remove", "keep"), replace_after_first=updated)
        with world.installed():
            store = projects.ProjectReferenceStore(_STORE)
            with self.assertRaisesRegex(projects.ProjectStoreError, "changed on disk"):
                store.remove("remove")
        self.assertEqual(world.value, updated)
        self.assertEqual(world.writes, [])
        self.assertEqual(world.names(), ["remove", "keep", "concurrent"])

    def test_missing_source_then_external_creation_is_not_overwritten(self):
        updated = _bytes("external")
        world = _VirtualReferenceFile(None, replace_after_first=updated)
        with world.installed():
            store = projects.ProjectReferenceStore(_STORE)
            with self.assertRaisesRegex(projects.ProjectStoreError, "changed on disk"):
                store.add(_project_path("new"), "new")
        self.assertEqual(world.value, updated)
        self.assertEqual(world.writes, [])
        self.assertEqual(store.references, [])

    def test_missing_exception_then_external_creation_is_not_overwritten(self):
        updated = _bytes("external")
        world = _VirtualReferenceFile(None, replace_after_first=updated, first_missing_exception=True)
        with world.installed():
            store = projects.ProjectReferenceStore(_STORE)
            with self.assertRaisesRegex(projects.ProjectStoreError, "changed on disk"):
                store.add(_project_path("new"), "new")
        self.assertEqual(world.value, updated)
        self.assertEqual(world.writes, [])

    def test_constructor_reads_exactly_once_and_stable_add_remove_succeeds(self):
        world = _VirtualReferenceFile(_bytes("first"))
        with world.installed():
            store = projects.ProjectReferenceStore(_STORE)
            self.assertEqual(world.reads, 1)
            self.assertEqual(world.writes, [])
            added = store.add(_project_path("new"), "new")
            self.assertEqual(world.names(), ["first", "new"])
            self.assertEqual(store.add(_project_path("new"), "different").id, added.id)
            self.assertEqual(len(world.writes), 1)
            store.remove("first")
            self.assertEqual(world.names(), ["new"])
            self.assertEqual(store.references, [added])
            self.assertEqual(len(world.writes), 2)
            self.assertEqual(len(world.locks), 2)

    def test_later_external_change_keeps_existing_cas_protection(self):
        world = _VirtualReferenceFile(_bytes("first"))
        with world.installed():
            store = projects.ProjectReferenceStore(_STORE)
            updated = _bytes("first", "external")
            world.value = updated
            with self.assertRaisesRegex(projects.ProjectStoreError, "changed on disk"):
                store.add(_project_path("new"), "new")
        self.assertEqual(world.value, updated)
        self.assertEqual(world.writes, [])

    def test_unneeded_second_read_failure_does_not_prevent_valid_open(self):
        world = _VirtualReferenceFile(_bytes("first"), fail_reads={2})
        with world.installed():
            store = projects.ProjectReferenceStore(_STORE)
        self.assertEqual([r.name for r in store.references], ["first"])
        self.assertEqual(world.reads, 1)
        self.assertEqual(world.writes, [])

    def test_standalone_load_has_single_read_and_same_reference(self):
        world = _VirtualReferenceFile(_bytes("first"), replace_after_first=_bytes("external"))
        with world.installed():
            loaded = projects.load_project_references(_STORE)
        self.assertTrue(loaded.valid)
        self.assertEqual([r.name for r in loaded.references], ["first"])
        self.assertEqual(world.reads, 1)
        self.assertEqual(world.names(), ["external"])

    def test_standalone_missing_is_valid_empty(self):
        for exception in (False, True):
            with self.subTest(exception=exception):
                world = _VirtualReferenceFile(None, first_missing_exception=exception)
                with world.installed():
                    loaded = projects.load_project_references(_STORE)
                self.assertTrue(loaded.valid)
                self.assertEqual(loaded.references, ())
                self.assertEqual(world.reads, 1)

    def test_stable_missing_can_create_new_store(self):
        world = _VirtualReferenceFile(None)
        with world.installed():
            store = projects.ProjectReferenceStore(_STORE)
            store.add(_project_path("new"), "new")
        self.assertEqual(world.names(), ["new"])
        self.assertEqual(len(world.writes), 1)

    def test_malformed_store_keeps_existing_read_only_error(self):
        for raw in (b"{", b'{"schema_version":999,"projects":[]}', _bytes("same","same"),
                    b"\xff", b'{"schema_version":true,"projects":[]}'):
            with self.subTest(raw=raw):
                world = _VirtualReferenceFile(raw)
                with world.installed():
                    loaded = projects.load_project_references(_STORE)
                    self.assertFalse(loaded.valid)
                    with self.assertRaisesRegex(projects.ProjectStoreError, "Cannot edit invalid"):
                        projects.ProjectReferenceStore(_STORE)
                self.assertEqual(world.value, raw)
                self.assertEqual(world.writes, [])

    def test_size_and_read_errors_keep_existing_invalid_load_contract(self):
        for value,fail in ((b"x" * (projects.PROJECT_STORE_MAX_BYTES+1), ()), (None, (1,))):
            with self.subTest(fail=fail):
                world = _VirtualReferenceFile(value, fail_reads=fail)
                with world.installed():
                    loaded = projects.load_project_references(_STORE)
                self.assertFalse(loaded.valid)
                self.assertTrue(loaded.warnings)
                self.assertEqual(world.writes, [])
