"""Late persistence races preserve other writers and original recovery evidence."""

import hashlib
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.adapters import private_files, settings, yaml_config_editor
from mutaui.adapters.yaml_config import load_yaml_file
from mutaui.services import connection_profiles, ignore_presets, session_provenance


def test_migration_uses_windows_lock_when_legacy_profile_routing_selects_linux(
    tmp_path, monkeypatch
):
    target = tmp_path / "settings.json"
    original = b'{"schema_version":0,"theme":"dark"}'
    target.write_bytes(original)
    calls = []
    # Path discovery can select a different platform without changing the running OS APIs.
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(private_files, "os", SimpleNamespace(**{**vars(os), "name": "nt"}))
    monkeypatch.setitem(sys.modules, "fcntl", None)
    monkeypatch.setitem(
        sys.modules,
        "msvcrt",
        SimpleNamespace(LK_NBLCK=2, locking=lambda fd, mode, size: calls.append((mode, size))),
    )

    result = settings.migrate_settings_file(target)

    assert result.migrated and result.backup_path is not None
    assert result.backup_path.read_bytes() == original
    loaded = settings.load_settings(target)
    assert not loaded.warnings and loaded.values["theme"] == "dark"
    assert loaded.values["schema_version"] == settings.CURRENT_SCHEMA_VERSION
    assert target.with_name(target.name + ".last-valid.bak").read_bytes() == target.read_bytes()
    assert calls == [(2, 1)]  # The nested settings write reuses the acquired migration lock.
    assert (tmp_path / ".mutaui-profile.lock").read_bytes() == b"\0"


@pytest.mark.parametrize("external_change", [False, True])
def test_interrupted_sqlite_profile_copy_reconciles_snapshot_before_recording_receipt(
    tmp_path, monkeypatch, external_change
):
    legacy, current = tmp_path / "legacy", tmp_path / "current"
    legacy.mkdir()
    source = legacy / "metrics.sqlite3"
    destination = current / source.name
    receipt = current / ".mutagen-profile-migration.json"
    monkeypatch.setattr(settings, "_config_directory", lambda: current)
    monkeypatch.setattr(settings, "_legacy_config_directories", lambda: (legacy,))
    real_atomic_write = settings._atomic_write_bytes

    def interrupted_receipt(path, data):
        if path == receipt:
            raise OSError("interrupted after database copy")
        real_atomic_write(path, data)

    database = sqlite3.connect(source)
    other_writer = None
    try:
        database.execute("PRAGMA journal_mode=WAL")
        database.execute("CREATE TABLE retained (value TEXT)")
        database.execute("INSERT INTO retained VALUES ('retained from WAL')")
        database.commit()
        source_bytes = source.read_bytes()
        wal = source.with_name(source.name + "-wal")
        wal_bytes = wal.read_bytes()
        monkeypatch.setattr(settings, "_atomic_write_bytes", interrupted_receipt)
        with pytest.raises(OSError, match="interrupted after database copy"):
            settings.migrate_legacy_profile()
        assert destination.exists() and not receipt.exists()
        # A SQLite backup incorporates WAL pages, so a raw source-file comparison is insufficient.
        assert destination.read_bytes() != source_bytes
        if external_change:
            before_external_write = destination.read_bytes()
            other_writer = sqlite3.connect(destination)
            other_writer.execute("INSERT INTO retained VALUES ('newer local row')")
            other_writer.commit()
            assert destination.read_bytes() == before_external_write
            assert destination.with_name(destination.name + "-wal").exists()
        destination_bytes = destination.read_bytes()
        monkeypatch.setattr(settings, "_atomic_write_bytes", real_atomic_write)
        if external_change:
            with pytest.raises(settings.SettingsValidationError, match="Conflicting current"):
                settings.migrate_legacy_profile()
            assert not receipt.exists()
        else:
            assert settings.migrate_legacy_profile() == ()
            assert json.loads(receipt.read_bytes())["completed"] is True
        assert destination.read_bytes() == destination_bytes
        assert source.read_bytes() == source_bytes
        assert wal.read_bytes() == wal_bytes
        assert not list(current.glob(".profile-compare-*"))
        with closing(sqlite3.connect(destination)) as checked:
            rows = checked.execute("SELECT value FROM retained ORDER BY rowid").fetchall()
        expected = [("retained from WAL",)]
        if external_change:
            expected.append(("newer local row",))
        assert rows == expected
    finally:
        if other_writer is not None:
            other_writer.close()
        database.close()


def test_partial_history_receipt_does_not_skip_newer_legacy_wal_pages(tmp_path, monkeypatch):
    legacy, current = tmp_path / "legacy", tmp_path / "current"
    legacy.mkdir()
    current.mkdir()
    source = legacy / "metrics.sqlite3"
    destination = current / source.name
    receipt = current / ".mutagen-profile-migration.json"
    monkeypatch.setattr(settings, "_config_directory", lambda: current)
    monkeypatch.setattr(settings, "_legacy_config_directories", lambda: (legacy,))

    database = sqlite3.connect(source)
    try:
        database.execute("PRAGMA journal_mode=WAL")
        database.execute("CREATE TABLE retained (value TEXT)")
        database.execute("INSERT INTO retained VALUES ('first committed row')")
        database.commit()
        original_main = source.read_bytes()
        settings._backup_sqlite_file(source, destination)
        source_digest = hashlib.sha256(original_main).hexdigest()
        receipt.write_text(
            json.dumps(
                {
                    "schema_version": 2,
                    "completed": False,
                    "sources": {str(legacy.resolve()): {"metrics.sqlite3": source_digest}},
                }
            ),
            encoding="utf-8",
        )

        database.execute("INSERT INTO retained VALUES ('newer committed WAL row')")
        database.commit()
        assert source.read_bytes() == original_main
        original_destination = destination.read_bytes()
        original_receipt = receipt.read_bytes()

        with pytest.raises(settings.SettingsValidationError, match="Conflicting current"):
            settings.migrate_legacy_profile()

        assert source.read_bytes() == original_main
        assert destination.read_bytes() == original_destination
        assert receipt.read_bytes() == original_receipt
        with closing(sqlite3.connect(destination)) as checked:
            rows = checked.execute("SELECT value FROM retained ORDER BY rowid").fetchall()
        assert rows == [("first committed row",)]
        assert not list(current.glob(".profile-compare-*"))
    finally:
        database.close()


def test_history_write_during_snapshot_does_not_mark_legacy_migration_complete(
    tmp_path, monkeypatch
):
    legacy, current = tmp_path / "legacy", tmp_path / "current"
    legacy.mkdir()
    current.mkdir()
    source = legacy / "metrics.sqlite3"
    destination = current / source.name
    receipt = current / ".mutagen-profile-migration.json"
    monkeypatch.setattr(settings, "_config_directory", lambda: current)
    monkeypatch.setattr(settings, "_legacy_config_directories", lambda: (legacy,))

    database = sqlite3.connect(source)
    real_backup = settings._backup_sqlite_file
    updated = False
    try:
        database.execute("PRAGMA journal_mode=WAL")
        database.execute("CREATE TABLE retained (value TEXT)")
        database.execute("INSERT INTO retained VALUES ('snapshot row')")
        database.commit()

        def backup_then_commit_source_write(source_path, destination_path):
            nonlocal updated
            real_backup(source_path, destination_path)
            if not updated and Path(source_path) == source:
                updated = True
                database.execute("INSERT INTO retained VALUES ('new WAL row')")
                database.commit()

        monkeypatch.setattr(settings, "_backup_sqlite_file", backup_then_commit_source_write)
        with pytest.raises(settings.SettingsValidationError, match="Conflicting current"):
            settings.migrate_legacy_profile()

        assert updated
        assert not receipt.exists()
        with closing(sqlite3.connect(source)) as checked_source:
            source_rows = checked_source.execute(
                "SELECT value FROM retained ORDER BY rowid"
            ).fetchall()
        with closing(sqlite3.connect(destination)) as checked_destination:
            destination_rows = checked_destination.execute(
                "SELECT value FROM retained ORDER BY rowid"
            ).fetchall()
        assert source_rows == [("snapshot row",), ("new WAL row",)]
        assert destination_rows == [("snapshot row",)]
    finally:
        database.close()


def test_checkpoint_between_main_and_wal_copy_does_not_complete_migration(tmp_path, monkeypatch):
    legacy, current = tmp_path / "legacy", tmp_path / "current"
    legacy.mkdir()
    current.mkdir()
    source = legacy / "metrics.sqlite3"
    destination = current / source.name
    receipt = current / ".mutagen-profile-migration.json"
    monkeypatch.setattr(settings, "_config_directory", lambda: current)
    monkeypatch.setattr(settings, "_legacy_config_directories", lambda: (legacy,))

    database = sqlite3.connect(source)
    real_copy2 = settings.shutil.copy2
    checkpointed = False
    try:
        database.execute("PRAGMA journal_mode=WAL")
        database.execute("CREATE TABLE retained (value TEXT)")
        database.execute("INSERT INTO retained VALUES ('snapshot row')")
        database.commit()

        def copy_then_checkpoint(source_path, destination_path, *args, **kwargs):
            nonlocal checkpointed
            copied = real_copy2(source_path, destination_path, *args, **kwargs)
            if (
                not checkpointed
                and Path(source_path) == source
                and Path(destination_path).name == source.name
                and Path(destination_path).parent.parent.name.startswith(".profile-compare-")
            ):
                checkpointed = True
                database.execute("INSERT INTO retained VALUES ('checkpointed row')")
                database.commit()
                assert database.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
            return copied

        monkeypatch.setattr(settings.shutil, "copy2", copy_then_checkpoint)
        with pytest.raises(settings.SettingsValidationError, match="History database changed"):
            settings.migrate_legacy_profile()

        assert checkpointed
        assert not receipt.exists()
        assert destination.exists()
        with closing(sqlite3.connect(source)) as checked_source:
            source_rows = checked_source.execute(
                "SELECT value FROM retained ORDER BY rowid"
            ).fetchall()
        with closing(sqlite3.connect(destination)) as checked_destination:
            destination_rows = checked_destination.execute(
                "SELECT value FROM retained ORDER BY rowid"
            ).fetchall()
        assert source_rows == [("snapshot row",), ("checkpointed row",)]
        assert destination_rows == [("snapshot row",)]
    finally:
        database.close()


def test_hot_journal_is_recovered_from_private_copy_without_changing_source(tmp_path, monkeypatch):
    import subprocess
    import sys

    source_root, target = tmp_path / "legacy", tmp_path / "current"
    source_root.mkdir()
    target.mkdir()
    receipt = target / ".mutagen-profile-migration.json"
    monkeypatch.setattr(settings, "_config_directory", lambda: target)
    monkeypatch.setattr(settings, "_legacy_config_directories", lambda: (source_root,))
    source = source_root / "metrics.sqlite3"
    with closing(sqlite3.connect(source)) as database:
        database.execute("CREATE TABLE retained (value TEXT)")
        database.execute("INSERT INTO retained VALUES ('committed row')")
        database.commit()

    crash = (
        "import os, sqlite3, sys\n"
        "db = sqlite3.connect(sys.argv[1])\n"
        "db.execute('PRAGMA journal_mode=DELETE')\n"
        "db.execute('BEGIN IMMEDIATE')\n"
        "db.execute(\"UPDATE retained SET value='uncommitted row'\")\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, "-c", crash, str(source)], check=True)
    journal = source.with_name(source.name + "-journal")
    assert journal.is_file()
    original_main, original_journal = source.read_bytes(), journal.read_bytes()

    assert settings.migrate_legacy_profile() == (target / source.name,)
    assert receipt.exists()
    assert source.read_bytes() == original_main
    assert journal.read_bytes() == original_journal
    with closing(sqlite3.connect(target / source.name)) as migrated:
        assert migrated.execute("SELECT value FROM retained").fetchall() == [("committed row",)]


def test_settings_migration_rechecks_after_backup_and_preserves_external_generation(
    tmp_path, monkeypatch
):
    target = tmp_path / "settings.json"
    original = b'{"schema_version": 0, "theme": "light"}\n'
    external = b'{"schema_version": 0, "theme": "dark"}\n'
    target.write_bytes(original)
    sidecar = target.with_name(target.name + ".last-valid.bak")
    sidecar.write_bytes(b"prior recovery generation")
    real_backup = settings._exclusive_backup

    def backup_then_external_edit(path, label, data):
        backup = real_backup(path, label, data)
        target.write_bytes(external)
        return backup

    monkeypatch.setattr(settings, "_exclusive_backup", backup_then_external_edit)
    with pytest.raises(settings.SettingsValidationError, match="migration preparation"):
        settings.migrate_settings_file(target)
    assert target.read_bytes() == external
    assert sidecar.read_bytes() == b"prior recovery generation"
    (backup,) = tmp_path.glob("settings.json.pre-migration.*.bak")
    assert backup.read_bytes() == original


def test_settings_rollback_rejects_link_reported_after_its_backup(tmp_path, monkeypatch):
    target = tmp_path / "settings.json"
    settings.write_settings(target, {"theme": "dark"})
    original = target.read_bytes()
    backup = tmp_path / "settings.json.pre-migration.fixture.bak"
    backup.write_bytes(b'{"schema_version": 0, "theme": "light"}')
    real_backup, real_is_symlink = settings._exclusive_backup, Path.is_symlink

    def backup_then_report_link(path, label, data):
        result = real_backup(path, label, data)
        monkeypatch.setattr(
            Path, "is_symlink", lambda candidate: candidate == target or real_is_symlink(candidate)
        )
        return result

    monkeypatch.setattr(settings, "_exclusive_backup", backup_then_report_link)
    with pytest.raises(settings.SettingsValidationError, match="symbolic link"):
        settings.rollback_settings_migration(target, backup)
    assert target.read_bytes() == original
    (recovery,) = tmp_path.glob("settings.json.pre-rollback.*.bak")
    assert recovery.read_bytes() == original


def test_unreadable_settings_load_warns_without_replacing_source(tmp_path, monkeypatch):
    target = tmp_path / "settings.json"
    original = b'{"schema_version": 1, "theme": "dark"}'
    target.write_bytes(original)
    real_read = settings.read_private_bytes

    def denied(path, *args, **kwargs):
        if path == target:
            raise PermissionError("settings temporarily unavailable")
        return real_read(path, *args, **kwargs)

    monkeypatch.setattr(settings, "read_private_bytes", denied)
    loaded = settings.load_settings(target)
    assert loaded.values == settings.DEFAULT_SETTINGS
    assert any("unreadable" in warning for warning in loaded.warnings)
    assert target.read_bytes() == original
    assert not list(tmp_path.glob("*.bak"))


@pytest.mark.parametrize("store_kind", ["profiles", "presets"])
def test_store_rechecks_after_backup_without_publishing_memory_or_erasing_external_edit(
    tmp_path, monkeypatch, store_kind
):
    target = tmp_path / f"{store_kind}.json"
    if store_kind == "profiles":
        module = connection_profiles
        store = connection_profiles.ConnectionProfileStore(target)
        create = lambda name: store.create(name, "./alpha", "./beta", kind="sync")
        error = connection_profiles.ProfileStoreError
    else:
        module = ignore_presets
        store = ignore_presets.IgnorePresetStore(target)
        create = lambda name: store.create(name, ("*.tmp",))
        error = ignore_presets.IgnorePresetError
    create("Original")
    original = target.read_bytes()
    original_items = list(store.profiles if store_kind == "profiles" else store.presets)
    real_backup = module.exclusive_private_write
    external = b"external writer replaced this file during backup"

    def backup_then_external_edit(path, payload):
        real_backup(path, payload)
        target.write_bytes(external)

    monkeypatch.setattr(module, "exclusive_private_write", backup_then_external_edit)
    with pytest.raises(error, match="changed during save"):
        create("Not committed")
    assert target.read_bytes() == external
    assert target.with_suffix(".json.bak").read_bytes() == original
    assert (store.profiles if store_kind == "profiles" else store.presets) == original_items
    assert store._source_bytes == original
    assert not list(tmp_path.glob("*.tmp"))


def test_yaml_rechecks_link_status_after_private_backup(tmp_path, monkeypatch):
    target = tmp_path / "mutagen.yml"
    target.write_bytes(b"sync: {}\n")
    snapshot = load_yaml_file(target)
    preview = yaml_config_editor.preview_yaml_edit(snapshot, {"sync": {"defaults": {}}})
    real_backup, real_is_symlink = yaml_config_editor.exclusive_private_write, Path.is_symlink

    def backup_then_report_link(path, data):
        real_backup(path, data)
        monkeypatch.setattr(
            Path, "is_symlink", lambda candidate: candidate == target or real_is_symlink(candidate)
        )

    # Exercise the POSIX backup boundary on every test host; Windows uses ReplaceFileW instead.
    monkeypatch.setattr(
        yaml_config_editor,
        "os",
        SimpleNamespace(name="posix", fdopen=os.fdopen, fsync=os.fsync, chmod=os.chmod),
    )
    monkeypatch.setattr(yaml_config_editor, "exclusive_private_write", backup_then_report_link)
    with pytest.raises(yaml_config_editor.InvalidConfigForWrite, match="became a symlink"):
        yaml_config_editor.apply_yaml_edit(preview)
    assert target.read_bytes() == snapshot.raw_bytes
    (backup,) = tmp_path.glob("mutagen.yml.*.bak")
    assert backup.read_bytes() == snapshot.raw_bytes
    assert not list(tmp_path.glob("*.tmp"))


def test_provenance_rechecks_link_status_after_serialization(tmp_path, monkeypatch):
    target = tmp_path / "session-provenance.json"
    store = session_provenance.SessionProvenanceStore(target)
    store.record("retained", ("sync", "create", "./a", "./b"))
    original = target.read_bytes()
    real_serialize, real_is_symlink = store._serialize, Path.is_symlink

    def serialize_then_report_link(records):
        payload = real_serialize(records)
        monkeypatch.setattr(
            Path, "is_symlink", lambda candidate: candidate == target or real_is_symlink(candidate)
        )
        return payload

    monkeypatch.setattr(store, "_serialize", serialize_then_report_link)
    with pytest.raises(session_provenance.ProvenanceStoreError, match="symbolic link"):
        store.record("uncommitted", ("sync", "create", "./c", "./d"))
    assert target.read_bytes() == original
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("redirect", ["outside", "different-subdirectory"])
def test_quick_ignore_refuses_redirected_parent_paths(tmp_path, monkeypatch, redirect):
    root = tmp_path / "root"
    selected = root / "alias" / "generated.txt"
    selected.parent.mkdir(parents=True)
    selected.write_text("selected")
    resolved = (
        tmp_path / "outside" / "generated.txt"
        if redirect == "outside"
        else root / "other" / "generated.txt"
    )
    resolved.parent.mkdir(parents=True)
    resolved.write_text("redirected")
    real_resolve = Path.resolve

    def redirected_parent(path, *args, **kwargs):
        # Directory junctions can redirect a parent without making this file a symlink.
        return resolved if path == selected else real_resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", redirected_parent)
    with pytest.raises(ignore_presets.IgnorePresetError, match="outside|Symlinked path components"):
        ignore_presets.path_aware_ignore_rule(root, selected)
    assert selected.read_text() == "selected"
    assert resolved.read_text() == "redirected"
