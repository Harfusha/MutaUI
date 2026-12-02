"""Persistence limits, file permissions and stale-generation regressions."""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.adapters import settings, yaml_config_editor
from mutaui.adapters.private_files import (
    atomic_private_write,
    exclusive_private_write,
    profile_lock,
    read_private_bytes,
)
from mutaui.adapters.yaml_config import load_yaml_file
from mutaui.services import session_provenance
from mutaui.services.connection_profiles import ConnectionProfileStore, ProfileStoreError
from mutaui.services.ignore_presets import IgnorePresetError, IgnorePresetStore
from mutaui.services.portable_bundle import load_bundle
from mutaui.services.session_provenance import ProvenanceStoreError, SessionProvenanceStore


def test_provenance_rejects_serialized_overflow_before_replacing_valid_store(tmp_path, monkeypatch):
    path = tmp_path / "provenance.json"
    store = SessionProvenanceStore(path)
    store.record("existing", ("sync", "create", "/a", "/b"))
    before = path.read_bytes()
    monkeypatch.setattr(session_provenance, "MAX_STORE_BYTES", len(before) + 1)
    with pytest.raises(ProvenanceStoreError, match="size limit"):
        store.record("new", ("sync", "create", "/c", "/d"))
    assert path.read_bytes() == before
    assert store.get("existing") is not None
    assert store.get("new") is None


def test_capacity_does_not_report_invalid_provenance_as_an_empty_store(tmp_path):
    path = tmp_path / "provenance.json"
    path.write_bytes(b"not-json")
    with pytest.raises(ProvenanceStoreError, match="malformed"):
        SessionProvenanceStore(path).capacity()


def test_default_provenance_archive_keeps_exact_inactive_records(tmp_path):
    path = tmp_path / "provenance.json"
    store = SessionProvenanceStore(path)
    store.record("active", ("sync", "create", "/a", "/b"))
    store.record("inactive", ("sync", "create", "/c", "/d"))
    before = json.loads(path.read_bytes())["records"]["inactive"]
    assert store.archive_inactive_records({"active"}) == (1, 1)
    (archive,) = tmp_path.glob("provenance.json.archive.*.json")
    assert json.loads(archive.read_bytes())["records"] == {"inactive": before}
    assert store.get("active") is not None
    assert store.get("inactive") is None
    if os.name != "nt":
        assert archive.stat().st_mode & 0o777 == 0o600


def test_provenance_archive_never_overwrites_an_existing_archive(tmp_path):
    path = tmp_path / "provenance.json"
    store = SessionProvenanceStore(path)
    store.record("inactive", ("sync", "create", "/c", "/d"))
    before = path.read_bytes()
    archive = tmp_path / "archive.json"
    archive.write_bytes(b"older archive")
    with pytest.raises(ProvenanceStoreError, match="archive"):
        store.archive_inactive_records(set(), archive_path=archive)
    assert path.read_bytes() == before
    assert archive.read_bytes() == b"older archive"


def test_stale_profile_writer_cannot_erase_another_writer(tmp_path):
    path = tmp_path / "profiles.json"
    first, stale = ConnectionProfileStore(path), ConnectionProfileStore(path)
    first.create("First", "./a", "./b", kind="sync")
    before = path.read_bytes()
    with pytest.raises(ProfileStoreError, match="changed on disk"):
        stale.create("Second", "./c", "./d", kind="sync")
    assert path.read_bytes() == before


def test_stale_preset_writer_cannot_erase_another_writer(tmp_path):
    path = tmp_path / "presets.json"
    first, stale = IgnorePresetStore(path), IgnorePresetStore(path)
    first.create("First", ("*.tmp",))
    before = path.read_bytes()
    with pytest.raises(IgnorePresetError, match="changed on disk"):
        stale.create("Second", ("*.log",))
    assert path.read_bytes() == before


def test_settings_reject_future_schema_already_on_disk_even_with_current_input(tmp_path):
    path = tmp_path / "settings.json"
    original = b'{"schema_version":999,"future":{"retain":true}}'
    path.write_bytes(original)
    with pytest.raises(settings.SettingsValidationError, match="newer application"):
        settings.write_settings(path, dict(settings.DEFAULT_SETTINGS))
    assert path.read_bytes() == original
    assert not path.with_name(path.name + ".last-valid.bak").exists()


def test_settings_and_profile_backups_are_no_more_public_than_private_sources(tmp_path):
    settings_file = tmp_path / "settings.json"
    settings_file.write_bytes(b"invalid")
    if os.name != "nt":
        settings_file.chmod(0o600)
    settings.write_settings(settings_file, dict(settings.DEFAULT_SETTINGS))
    profile_path = tmp_path / "connection-profiles.json"
    store = ConnectionProfileStore(profile_path)
    first = store.create("First", "./a", "./b", kind="sync")
    store.delete(first.id)
    paths = [
        settings_file,
        settings_file.with_name("settings.json.invalid.bak"),
        profile_path,
        profile_path.with_suffix(".json.bak"),
    ]
    if os.name != "nt":
        assert all(path.stat().st_mode & 0o077 == 0 for path in paths)
    assert settings_file.with_name("settings.json.invalid.bak").read_bytes() == b"invalid"


def test_yaml_rechecks_source_after_backup_io_and_preserves_external_edit(tmp_path, monkeypatch):
    path = tmp_path / "mutagen.yml"
    original = b"sync: {}\n"
    path.write_bytes(original)
    preview = yaml_config_editor.preview_yaml_edit(load_yaml_file(path), {"sync": {"defaults": {}}})
    real_backup = yaml_config_editor.exclusive_private_write
    external = b"sync: {}\n# external editor saved during backup\n"

    def concurrent_backup(backup, payload):
        real_backup(backup, payload)
        path.write_bytes(external)

    if os.name == "nt":
        monkeypatch.setattr(
            yaml_config_editor,
            "os",
            SimpleNamespace(
                name="posix",
                fdopen=os.fdopen,
                fsync=os.fsync,
                chmod=os.chmod,
                replace=os.replace,
            ),
        )
        monkeypatch.setattr(yaml_config_editor, "_flush_directory", lambda _path: None)
    monkeypatch.setattr(yaml_config_editor, "exclusive_private_write", concurrent_backup)
    with pytest.raises(yaml_config_editor.ConcurrentConfigChange):
        yaml_config_editor.apply_yaml_edit(preview)
    assert path.read_bytes() == external
    (backup,) = tmp_path.glob("mutagen.yml.*.bak")
    assert backup.read_bytes() == original
    if os.name != "nt":
        assert backup.stat().st_mode & 0o077 == 0


def test_profile_lock_is_reentrant_and_excludes_other_processes(tmp_path):
    code = """
import sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[2])
from mutaui.adapters.private_files import profile_lock
try:
    with profile_lock(Path(sys.argv[1])):
        sys.exit(12)
except OSError:
    sys.exit(0)
"""
    with profile_lock(tmp_path), profile_lock(tmp_path):
        child = subprocess.run(
            [sys.executable, "-c", code, str(tmp_path), str(Path(__file__).parents[1] / "src")],
            timeout=10,
            capture_output=True,
            check=False,
        )
        assert child.returncode == 0, child.stderr.decode()
    with profile_lock(tmp_path):
        pass


def test_exclusive_backup_refuses_overwrite_and_atomic_file_is_complete(tmp_path):
    path = tmp_path / "data"
    exclusive_private_write(path, b"original")
    with pytest.raises(FileExistsError):
        exclusive_private_write(path, b"replacement")
    assert path.read_bytes() == b"original"
    atomic_private_write(path, b"new data")
    assert read_private_bytes(path) == b"new data"


def test_bundle_deep_nesting_is_validation_failure_not_uncaught_recursion():
    result = load_bundle(b"[" * 2000 + b"]" * 2000)
    assert not result.valid
    assert result.warnings


def test_bounded_reader_rejects_non_regular_files_without_blocking(tmp_path):
    with pytest.raises(OSError):
        read_private_bytes(tmp_path)
    if hasattr(os, "mkfifo"):
        fifo = tmp_path / "pipe"
        os.mkfifo(fifo)
        code = """
import sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[2])
from mutaui.adapters.private_files import read_private_bytes
try:
    read_private_bytes(Path(sys.argv[1]))
except OSError:
    sys.exit(0)
sys.exit(1)
"""
        child = subprocess.run(
            [sys.executable, "-c", code, str(fifo), str(Path(__file__).parents[1] / "src")],
            capture_output=True,
            timeout=5,
            check=False,
        )
        assert child.returncode == 0, child.stderr.decode()


def test_migration_validation_failure_restores_both_settings_generations(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    sidecar = tmp_path / "settings.json.last-valid.bak"
    original = b'{"schema_version":0,"theme":"dark"}'
    prior_sidecar = b"previous recovery bytes"
    path.write_bytes(original)
    sidecar.write_bytes(prior_sidecar)
    monkeypatch.setattr(
        settings, "load_settings", lambda _: settings.SettingsLoad({}, ("invalid readback",))
    )
    with pytest.raises(settings.SettingsValidationError, match="read-back validation"):
        settings.migrate_settings_file(path)
    assert path.read_bytes() == original
    assert sidecar.read_bytes() == prior_sidecar


def test_failed_migration_never_restores_over_external_writes(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    original = b'{"schema_version":0,"theme":"dark"}'
    path.write_bytes(original)

    def external_write_then_fail(target, _data):
        target.write_bytes(b"newer external settings")
        raise OSError("save failed")

    monkeypatch.setattr(settings, "write_settings", external_write_then_fail)
    with pytest.raises(settings.SettingsValidationError, match="newer bytes"):
        settings.migrate_settings_file(path)
    assert path.read_bytes() == b"newer external settings"
    (backup,) = tmp_path.glob("settings.json.pre-migration.*.bak")
    assert backup.read_bytes() == original


@pytest.mark.parametrize("replacement", [b"long enough to exceed the limit", b"edit"])
def test_reader_detects_growth_or_change_during_read(tmp_path, monkeypatch, replacement):
    from mutaui.adapters import private_files

    path = tmp_path / "data"
    path.write_bytes(b"old")
    real_fstat = private_files.os.fstat
    calls = 0

    def changing_fstat(descriptor):
        nonlocal calls
        metadata = real_fstat(descriptor)
        calls += 1
        if calls == 1:
            path.write_bytes(replacement)
        return metadata

    monkeypatch.setattr(private_files.os, "fstat", changing_fstat)
    with pytest.raises(OSError):
        read_private_bytes(path, limit=8)
    assert path.read_bytes() == replacement


def test_reader_detects_path_replacement_after_opened_file_was_read(tmp_path, monkeypatch):
    from mutaui.adapters import private_files

    path = tmp_path / "data"
    path.write_bytes(b"old")
    replacement = tmp_path / "replacement"
    replacement.write_bytes(b"new")
    real_fstat = private_files.os.fstat
    calls = 0
    replaced = []

    def replace_after_read(descriptor):
        nonlocal calls
        metadata = real_fstat(descriptor)
        calls += 1
        if calls == 2:
            try:
                os.replace(replacement, path)
            except PermissionError:
                # Windows can refuse replacement of this open descriptor.
                replaced.append(False)
            else:
                replaced.append(True)
        return metadata

    monkeypatch.setattr(private_files.os, "fstat", replace_after_read)
    try:
        result = read_private_bytes(path)
    except OSError as exc:
        assert "changed while" in str(exc)
        result = None
    if replaced == [True]:
        assert result is None
        assert path.read_bytes() == b"new"
    else:
        assert replaced == [False]
        assert result == b"old"
        assert path.read_bytes() == b"old"


def test_profile_lock_is_exclusive_between_threads(tmp_path):
    import threading

    results = []

    def contender():
        try:
            with profile_lock(tmp_path):
                results.append("incorrectly acquired")
        except OSError:
            results.append("blocked")

    with profile_lock(tmp_path):
        thread = threading.Thread(target=contender)
        thread.start()
        thread.join(timeout=2)
        assert not thread.is_alive()
    assert results == ["blocked"]


def test_private_writers_and_lock_reject_symlink_paths(tmp_path, monkeypatch):
    original = Path.is_symlink
    targets = {tmp_path / "data", tmp_path / ".mutaui-profile.lock"}
    monkeypatch.setattr(Path, "is_symlink", lambda path: path in targets or original(path))
    with pytest.raises(OSError, match="symbolic link"):
        atomic_private_write(tmp_path / "data", b"replacement")
    with pytest.raises(OSError, match="symbolic link"), profile_lock(tmp_path):
        pytest.fail("linked lock was acquired")


def test_lock_refuses_hardlinked_lock_file(tmp_path, monkeypatch):
    from mutaui.adapters import private_files

    real_fstat = private_files.os.fstat

    def linked_metadata(descriptor):
        result = real_fstat(descriptor)
        return SimpleNamespace(st_mode=result.st_mode, st_nlink=2, st_size=result.st_size)

    monkeypatch.setattr(private_files.os, "fstat", linked_metadata)
    with pytest.raises(OSError, match="private regular file"), profile_lock(tmp_path):
        pytest.fail("hardlinked lock was acquired")


def test_windows_lock_adapter_locks_first_byte_on_every_open(tmp_path, monkeypatch):
    from mutaui.adapters import private_files

    calls = []
    monkeypatch.setattr(private_files, "os", SimpleNamespace(**{**vars(os), "name": "nt"}))
    monkeypatch.setitem(
        sys.modules,
        "msvcrt",
        SimpleNamespace(LK_NBLCK=2, locking=lambda fd, mode, size: calls.append((mode, size))),
    )
    with profile_lock(tmp_path):
        pass
    with profile_lock(tmp_path):
        pass
    assert calls == [(2, 1), (2, 1)]
    assert (tmp_path / ".mutaui-profile.lock").read_bytes() == b"\0"


def test_failed_backup_flush_reports_error_and_preserves_partial_evidence(tmp_path, monkeypatch):
    from mutaui.adapters import private_files

    path = tmp_path / "backup"

    def fail_flush(_descriptor):
        raise OSError("sync failed")

    monkeypatch.setattr(private_files.os, "fsync", fail_flush)
    with pytest.raises(OSError, match="sync failed"):
        exclusive_private_write(path, b"evidence")
    assert path.read_bytes() == b"evidence"


def test_windows_directory_flush_does_not_call_unsupported_posix_open(tmp_path, monkeypatch):
    from mutaui.adapters import private_files

    monkeypatch.setattr(private_files, "os", SimpleNamespace(name="nt"))
    private_files.flush_directory(tmp_path)


def test_provenance_archive_refuses_source_alias_and_preserves_external_edits(
    tmp_path, monkeypatch
):
    path = tmp_path / "provenance.json"
    store = SessionProvenanceStore(path)
    store.record("inactive", ("sync", "create", "/a", "/b"))
    original = path.read_bytes()
    with pytest.raises(ProvenanceStoreError, match="different file"):
        store.archive_inactive_records(set(), archive_path=path)
    real_backup = session_provenance.exclusive_private_write

    def backup_then_external_edit(archive, data):
        real_backup(archive, data)
        path.write_bytes(b"external change")

    monkeypatch.setattr(session_provenance, "exclusive_private_write", backup_then_external_edit)
    archive = tmp_path / "archive.json"
    with pytest.raises(ProvenanceStoreError, match="changed during archival"):
        store.archive_inactive_records(set(), archive_path=archive)
    assert path.read_bytes() == b"external change"
    assert json.loads(archive.read_bytes()) == json.loads(original)


def test_provenance_write_detects_external_edit_before_commit(tmp_path, monkeypatch):
    path = tmp_path / "provenance.json"
    store = SessionProvenanceStore(path)
    store.record("existing", ("sync", "create", "/a", "/b"))
    original = path.read_bytes()
    real_temp = session_provenance.tempfile.NamedTemporaryFile

    def temp_then_edit(**kwargs):
        stream = real_temp(**kwargs)
        path.write_bytes(original + b"\n")
        return stream

    monkeypatch.setattr(session_provenance.tempfile, "NamedTemporaryFile", temp_then_edit)
    with pytest.raises(ProvenanceStoreError, match="changed during save"):
        store.record("new", ("sync", "create", "/c", "/d"))
    assert path.read_bytes() == original + b"\n"
