"""Regression for one authoritative creation-provenance observation.

The complete production store runs against synthetic, in-memory private-file
and lock boundaries. No actual sessions, credentials, or profile files are used.
"""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack, contextmanager
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.services import session_provenance as provenance

_ROOT = Path("/synthetic-provenance")
_STORE = _ROOT / "session-provenance.json"
_ARCHIVE = _ROOT / "chosen-archive.json"
_STAMP = "2026-01-01T00:00:00+00:00"
_A_ACTIVE = "sync-active-a"
_A_INACTIVE = "sync-inactive-a"
_B_ACTIVE = "sync-active-b"
_B_INACTIVE = "sync-inactive-b"
_NEW = "sync-new"


def _argv(name):
    return ("sync", "create", f"/synthetic/{name}/left", f"/synthetic/{name}/right")


def _make_records(*identifiers):
    return {
        name: {
            "create_arguments": list(_argv(name)),
            "created_at": _STAMP,
            "integrity_sha256": provenance._record_digest(name, _argv(name), _STAMP),
        }
        for name in identifiers
    }


def _bytes(*identifiers):
    return provenance.SessionProvenanceStore._serialize(_make_records(*identifiers))


def _keys(raw):
    return set(json.loads(raw)["records"])


class _Writer(io.BytesIO):
    def __init__(self, world, path):
        super().__init__()
        self.world = world
        self.name = str(path)
        self.path = path

    def fileno(self):
        return 441

    def close(self):
        if not self.closed:
            self.world.files[self.path] = self.getvalue()
        super().close()


class _World:
    def __init__(self, initial=None, *, transitions=None, change_on_archive=None):
        self.files = {} if initial is None else {_STORE: initial}
        self.transitions = transitions or {}
        self.change_on_archive = change_on_archive
        self.reads = Counter()
        self.stat_calls = 0
        self.archive_writes = []
        self.replaces = []
        self.temps = []
        self.lock_entries = 0
        self.symlinks = set()

    def read(self, path, *, limit):
        self.reads[path] += 1
        if path in self.symlinks:
            raise OSError("Refusing symbolic link")
        current = self.files.get(path)
        if current is not None and len(current) > limit:
            raise OSError("Data file exceeds the size limit")
        if path == _STORE and self.reads[path] in self.transitions:
            after = self.transitions[self.reads[path]]
            if after is None:
                self.files.pop(path, None)
            else:
                self.files[path] = after
        return current

    def exclusive_write(self, path, payload):
        if path in self.files or path in self.symlinks:
            raise FileExistsError(path)
        self.files[path] = payload
        self.archive_writes.append(path)
        if self.change_on_archive is not None:
            self.files[_STORE] = self.change_on_archive

    def tempfile(self, **kwargs):
        assert kwargs["mode"] == "wb" and kwargs["dir"] == _ROOT and not kwargs["delete"]
        path = _ROOT / f".synthetic-{len(self.temps)}.tmp"
        self.temps.append(path)
        return _Writer(self, path)

    def replace(self, temporary, target):
        assert target == _STORE and temporary in self.temps
        self.files[target] = self.files.pop(temporary)
        self.replaces.append(target)

    def unlink(self, path, *, missing_ok=False):
        if not missing_ok and path not in self.files:
            raise FileNotFoundError(path)
        self.files.pop(path, None)

    def file_stat(self, path):
        self.stat_calls += 1
        return SimpleNamespace(st_size=len(self.files[path]))

    @contextmanager
    def lock(self, directory):
        assert directory == _ROOT
        self.lock_entries += 1
        yield

    @contextmanager
    def installed(self):
        with ExitStack() as stack:
            stack.enter_context(patch.object(provenance, "read_private_bytes", self.read))
            stack.enter_context(patch.object(provenance, "exclusive_private_write", self.exclusive_write))
            stack.enter_context(patch.object(provenance, "profile_lock", self.lock))
            stack.enter_context(patch.object(provenance, "flush_directory", lambda path: None))
            stack.enter_context(patch.object(provenance, "tempfile", SimpleNamespace(NamedTemporaryFile=self.tempfile)))
            stack.enter_context(patch.object(provenance, "os", SimpleNamespace(
                name="posix", chmod=lambda *args: None, fsync=lambda fd: None, replace=self.replace
            )))
            stack.enter_context(patch.object(Path, "is_symlink", lambda path: path in self.symlinks))
            stack.enter_context(patch.object(Path, "exists", lambda path: path in self.files))
            stack.enter_context(patch.object(Path, "stat", lambda path: self.file_stat(path)))
            stack.enter_context(patch.object(Path, "mkdir", lambda *_a, **_kw: None))
            stack.enter_context(patch.object(Path, "unlink", lambda path, **kw: self.unlink(path, **kw)))
            yield provenance.SessionProvenanceStore(_STORE)

    def no_temps(self):
        return not any(p in self.files for p in self.temps)


class ProvenanceSnapshotAuthorityTests(unittest.TestCase):
    def test_record_aba_external_snapshot_never_overwrites_original_records(self):
        a = _bytes(_A_ACTIVE, _A_INACTIVE)
        b = _bytes(_B_ACTIVE, _B_INACTIVE)
        world = _World(a, transitions={1: b, 2: a})
        with world.installed() as store:
            with self.assertRaisesRegex(provenance.ProvenanceStoreError, "changed during save"):
                store.record(_NEW, _argv(_NEW))
        self.assertEqual(world.files[_STORE], a)
        self.assertEqual(world.replaces, [])
        self.assertEqual(world.reads[_STORE], 2)
        self.assertTrue(world.no_temps())

    def test_archive_aba_never_publishes_records_from_other_snapshot(self):
        a = _bytes(_A_ACTIVE, _A_INACTIVE)
        b = _bytes(_B_ACTIVE, _B_INACTIVE)
        world = _World(a, transitions={1: b, 2: a})
        with world.installed() as store:
            with self.assertRaisesRegex(provenance.ProvenanceStoreError, "changed during archival"):
                store.archive_inactive_records({_A_ACTIVE}, archive_path=_ARCHIVE)
        self.assertNotIn(_ARCHIVE, world.files)
        self.assertEqual(world.files[_STORE], a)
        self.assertEqual(world.replaces, [])
        self.assertEqual(world.archive_writes, [])
        self.assertEqual(world.reads[_STORE], 2)

    def test_archive_persistent_external_edit_never_publishes_foreign_records(self):
        a = _bytes(_A_ACTIVE, _A_INACTIVE)
        b = _bytes(_B_ACTIVE, _B_INACTIVE)
        world = _World(a, transitions={1: b})
        with world.installed() as store:
            with self.assertRaisesRegex(provenance.ProvenanceStoreError, "changed during archival"):
                store.archive_inactive_records({_A_ACTIVE}, archive_path=_ARCHIVE)
        self.assertNotIn(_ARCHIVE, world.files)
        self.assertEqual(world.files[_STORE], b)
        self.assertEqual(world.replaces, [])
        self.assertEqual(world.archive_writes, [])

    def test_record_external_edit_preserves_current_bytes_and_no_temp(self):
        a = _bytes(_A_ACTIVE)
        b = _bytes(_B_ACTIVE)
        world = _World(a, transitions={1: b})
        with world.installed() as store:
            with self.assertRaisesRegex(provenance.ProvenanceStoreError, "changed during save"):
                store.record(_NEW, _argv(_NEW))
        self.assertEqual(world.files[_STORE], b)
        self.assertEqual(world.replaces, [])
        self.assertTrue(world.no_temps())

    def test_change_during_archive_write_preserves_archive_of_reviewed_snapshot_and_new_store(self):
        a = _bytes(_A_ACTIVE, _A_INACTIVE)
        b = _bytes(_B_ACTIVE, _B_INACTIVE)
        world = _World(a, change_on_archive=b)
        with world.installed() as store:
            with self.assertRaisesRegex(provenance.ProvenanceStoreError, "changed during (save|archival)"):
                store.archive_inactive_records({_A_ACTIVE}, archive_path=_ARCHIVE)
        self.assertEqual(world.files[_STORE], b)
        self.assertEqual(_keys(world.files[_ARCHIVE]), {_A_INACTIVE})
        self.assertEqual(world.replaces, [])
        self.assertTrue(world.no_temps())

    def test_stable_record_merges_against_one_parsed_read_and_final_cas(self):
        a = _bytes(_A_ACTIVE)
        world = _World(a)
        with world.installed() as store:
            store.record(_NEW, _argv(_NEW))
            self.assertEqual(world.reads[_STORE], 2)
            result = store.get(_NEW)
            self.assertEqual(result.create_arguments, _argv(_NEW))
            self.assertEqual(world.reads[_STORE], 3)
        self.assertEqual(_keys(world.files[_STORE]), {_A_ACTIVE, _NEW})
        self.assertEqual(world.replaces, [_STORE])
        self.assertTrue(world.no_temps())

    def test_stable_archive_preserves_active_and_exact_deleted_creation_arguments(self):
        a = _bytes(_A_ACTIVE, _A_INACTIVE)
        world = _World(a)
        with world.installed() as store:
            counts = store.archive_inactive_records({_A_ACTIVE}, archive_path=_ARCHIVE)
            self.assertEqual(counts, (1, 1))
            self.assertEqual(world.reads[_STORE], 3)
            archived = provenance.SessionProvenanceStore(_ARCHIVE).get(_A_INACTIVE)
            self.assertEqual(archived.create_arguments, _argv(_A_INACTIVE))
            self.assertEqual(store.get(_A_ACTIVE).create_arguments, _argv(_A_ACTIVE))
        self.assertEqual(_keys(world.files[_STORE]), {_A_ACTIVE})
        self.assertEqual(_keys(world.files[_ARCHIVE]), {_A_INACTIVE})
        self.assertEqual(world.replaces, [_STORE])
        self.assertEqual(world.archive_writes, [_ARCHIVE])
        self.assertTrue(world.no_temps())

    def test_capacity_bytes_and_count_describe_same_parse_despite_later_edit(self):
        a = _bytes(_A_ACTIVE)
        b = _bytes(_B_ACTIVE, _B_INACTIVE, _NEW)
        world = _World(a, transitions={1: b})
        with world.installed() as store:
            capacity = store.capacity()
        self.assertEqual(capacity.record_count, 1)
        self.assertEqual(capacity.file_bytes, len(a))
        self.assertEqual(world.reads[_STORE], 1)
        self.assertEqual(world.stat_calls, 0)
        self.assertEqual(world.files[_STORE], b)

    def test_archive_noop_does_not_create_any_file_or_second_parse(self):
        a = _bytes(_A_ACTIVE)
        world = _World(a)
        with world.installed() as store:
            self.assertEqual(store.archive_inactive_records({_A_ACTIVE},archive_path=_ARCHIVE),(0,1))
        self.assertEqual(world.reads[_STORE],1)
        self.assertEqual(world.files,{_STORE:a})
        self.assertEqual(world.archive_writes,[])

    def test_missing_store_capacity_archive_and_creation(self):
        world = _World()
        with world.installed() as store:
            cap = store.capacity()
            self.assertEqual((cap.record_count,cap.file_bytes),(0,0))
            self.assertEqual(store.archive_inactive_records(set(),archive_path=_ARCHIVE),(0,0))
            world.reads.clear()
            store.record(_NEW,_argv(_NEW))
            self.assertEqual(world.reads[_STORE],2)
        self.assertEqual(_keys(world.files[_STORE]),{_NEW})
        self.assertNotIn(_ARCHIVE,world.files)

    def test_idempotent_exact_record_no_write_and_different_args_refused(self):
        a = _bytes(_A_ACTIVE)
        world = _World(a)
        with world.installed() as store:
            store.record(_A_ACTIVE, _argv(_A_ACTIVE))
            self.assertEqual(world.reads[_STORE], 1)
            with self.assertRaisesRegex(provenance.ProvenanceStoreError,"exact ID already exists"):
                store.record(_A_ACTIVE,_argv(_NEW))
        self.assertEqual(world.files[_STORE],a)
        self.assertEqual(world.replaces,[])

    def test_foreign_archive_path_and_existing_file_never_overwritten(self):
        a = _bytes(_A_ACTIVE,_A_INACTIVE)
        world = _World(a)
        world.files[_ARCHIVE] = b"existing synthetic archive"
        with world.installed() as store:
            with self.assertRaisesRegex(provenance.ProvenanceStoreError,"different file"):
                store.archive_inactive_records({_A_ACTIVE},archive_path=_STORE)
            with self.assertRaises(provenance.ProvenanceStoreError):
                store.archive_inactive_records({_A_ACTIVE},archive_path=_ARCHIVE)
        self.assertEqual(world.files[_STORE],a)
        self.assertEqual(world.files[_ARCHIVE],b"existing synthetic archive")
        self.assertEqual(world.replaces,[])
        self.assertEqual(world.archive_writes,[])

    def test_bad_schema_and_credential_shaped_arguments_fail_closed(self):
        world = _World(b'{"schema_version":2,"records":{}}')
        with world.installed() as store:
            with self.assertRaises(provenance.ProvenanceStoreError):
                store.capacity()
            reads = world.reads[_STORE]
            with self.assertRaisesRegex(provenance.ProvenanceStoreError,"invalid or secret-shaped"):
                store.record(_NEW,("sync","create","/synthetic","password=synthetic"))
            self.assertEqual(world.reads[_STORE], reads)
        self.assertEqual(world.replaces,[])
        self.assertEqual(world.archive_writes,[])

    def test_symlink_and_invalid_integrity_never_write(self):
        a = _bytes(_A_ACTIVE)
        world = _World(a)
        world.symlinks.add(_STORE)
        with world.installed() as store:
            with self.assertRaisesRegex(provenance.ProvenanceStoreError,"symbolic link"):
                store.record(_NEW,_argv(_NEW))
        self.assertEqual(world.replaces,[])
        bad = json.loads(a)
        bad["records"][_A_ACTIVE]["integrity_sha256"] = "0"*64
        world = _World(json.dumps(bad).encode("utf-8"))
        with world.installed() as store:
            with self.assertRaisesRegex(provenance.ProvenanceStoreError,"integrity check failed"):
                store.archive_inactive_records(set(),archive_path=_ARCHIVE)
        self.assertNotIn(_ARCHIVE,world.files)
        self.assertEqual(world.replaces,[])


if __name__ == "__main__":
    unittest.main()
