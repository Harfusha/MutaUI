"""Interrupted profile migration never trusts corrupt receipts or competing writes."""

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from mutaui.adapters import settings


@pytest.fixture
def migration_paths(tmp_path, monkeypatch):
    source, target = tmp_path / "legacy", tmp_path / "current"
    source.mkdir()
    target.mkdir()
    monkeypatch.setattr(settings, "_config_directory", lambda: target)
    monkeypatch.setattr(settings, "_legacy_config_directories", lambda: (source,))
    return source, target, target / ".mutagen-profile-migration.json"


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"schema_version": True, "sources": {}},
        {"schema_version": 3, "sources": {}},
        {"schema_version": 2, "sources": {}, "completed": "yes"},
        {"schema_version": 2, "sources": {}, "completed": True, "future": "keep"},
        {"schema_version": 2, "sources": {"legacy": []}, "completed": True},
        {"schema_version": 2, "sources": {"legacy": {"file": "z" * 64}}, "completed": True},
        {"schema_version": 2, "sources": {"legacy": {"file": 123}}, "completed": False},
        {"schema_version": 1, "sources": {"legacy": {"file": "short"}}},
    ],
)
def test_invalid_migration_receipt_blocks_copy_and_is_preserved(migration_paths, payload):
    source, target, receipt = migration_paths
    (source / "settings.json").write_bytes(b"legacy settings to preserve")
    original = json.dumps(payload).encode()
    receipt.write_bytes(original)

    with pytest.raises(settings.SettingsValidationError, match="receipt is invalid"):
        settings.migrate_legacy_profile()

    assert receipt.read_bytes() == original
    assert not (target / "settings.json").exists()
    assert (source / "settings.json").read_bytes() == b"legacy settings to preserve"


@pytest.mark.parametrize("raw", [b"invalid JSON", b"\xff", b"[" * 1500 + b"]" * 1500])
def test_unreadable_migration_receipt_never_escapes_as_an_unhandled_parser_error(
    migration_paths, raw
):
    _, target, receipt = migration_paths
    receipt.write_bytes(raw)
    with pytest.raises(settings.SettingsValidationError, match="receipt is invalid"):
        settings.migrate_legacy_profile()
    assert receipt.read_bytes() == raw
    assert list(target.iterdir()) == [receipt]


def test_directory_at_migration_receipt_path_is_rejected_before_any_copy(migration_paths):
    source, target, receipt = migration_paths
    receipt.mkdir()
    (source / "settings.json").write_bytes(b"unmigrated")
    with pytest.raises(settings.SettingsValidationError, match="receipt is invalid"):
        settings.migrate_legacy_profile()
    assert not (target / "settings.json").exists()
    assert receipt.is_dir()


def test_oversized_migration_receipt_is_rejected_before_allocating_or_copying(migration_paths):
    source, target, receipt = migration_paths
    (source / "settings.json").write_bytes(b"unmigrated")
    with receipt.open("wb") as stream:
        stream.truncate(16 * 1024 * 1024 + 1)
    with pytest.raises(settings.SettingsValidationError, match="size limit"):
        settings.migrate_legacy_profile()
    assert receipt.stat().st_size == 16 * 1024 * 1024 + 1
    assert not (target / "settings.json").exists()


def test_partial_receipt_keeps_an_already_imported_and_later_edited_file(migration_paths):
    source, target, receipt = migration_paths
    original = b"old imported generation"
    (source / "settings.json").write_bytes(original)
    (target / "settings.json").write_bytes(b"newer local edit")
    (source / "nested").mkdir()
    (source / "nested" / "profiles.json").write_bytes(b"additional file")
    receipt.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "completed": False,
                "sources": {
                    str(source.resolve()): {"settings.json": hashlib.sha256(original).hexdigest()}
                },
            }
        ),
        encoding="utf-8",
    )

    assert settings.migrate_legacy_profile() == (target / "nested" / "profiles.json",)
    assert (target / "settings.json").read_bytes() == b"newer local edit"
    assert (target / "nested" / "profiles.json").read_bytes() == b"additional file"
    assert json.loads(receipt.read_bytes())["completed"] is True


@pytest.mark.parametrize("same_generation", [False, True])
def test_concurrent_destination_publication_is_never_overwritten(
    migration_paths, monkeypatch, same_generation
):
    source, target, receipt = migration_paths
    original = b"incoming generation"
    (source / "settings.json").write_bytes(original)
    real_link = settings.os.link
    competing = original if same_generation else b"other writer generation"

    def competing_publication(src, dest, *args, **kwargs):
        Path(dest).write_bytes(competing)
        return real_link(src, dest, *args, **kwargs)

    monkeypatch.setattr(settings.os, "link", competing_publication)
    if same_generation:
        assert settings.migrate_legacy_profile() == (target / "settings.json",)
        assert json.loads(receipt.read_bytes())["completed"] is True
    else:
        with pytest.raises(settings.SettingsValidationError, match="changed during migration"):
            settings.migrate_legacy_profile()
        assert not receipt.exists()
    assert (target / "settings.json").read_bytes() == competing
    assert (source / "settings.json").read_bytes() == original
    assert not list(target.glob(".profile-migration-*"))


def test_legacy_source_changed_while_copying_is_not_published_or_receipted(
    migration_paths, monkeypatch
):
    source, target, receipt = migration_paths
    original = b'legacy generation: {"theme":"light"}'
    changed = b'newer legacy generation: {"theme":"dark"}'
    legacy_file = source / "settings.json"
    legacy_file.write_bytes(original)
    real_copy2 = settings.shutil.copy2

    def copy_then_edit(source_path, destination_path, *args, **kwargs):
        result = real_copy2(source_path, destination_path, *args, **kwargs)
        Path(source_path).write_bytes(changed)
        return result

    monkeypatch.setattr(settings.shutil, "copy2", copy_then_edit)
    with pytest.raises(settings.SettingsValidationError, match="changed during migration"):
        settings.migrate_legacy_profile()

    assert legacy_file.read_bytes() == changed
    assert not (target / "settings.json").exists()
    assert not receipt.exists()
    assert not list(target.glob(".profile-migration-*"))


def test_legacy_source_changed_after_publish_is_not_marked_complete(migration_paths, monkeypatch):
    source, target, receipt = migration_paths
    original = b"legacy generation before publish"
    changed = b"newer legacy generation after publish"
    legacy_file = source / "settings.json"
    legacy_file.write_bytes(original)
    real_link = settings.os.link

    def publish_then_edit(source_path, destination_path, *args, **kwargs):
        result = real_link(source_path, destination_path, *args, **kwargs)
        legacy_file.write_bytes(changed)
        return result

    monkeypatch.setattr(settings.os, "link", publish_then_edit)
    with pytest.raises(settings.SettingsValidationError, match="changed during migration"):
        settings.migrate_legacy_profile()

    assert legacy_file.read_bytes() == changed
    assert (target / "settings.json").read_bytes() == original
    assert not receipt.exists()
    assert not list(target.glob(".profile-migration-*"))


def test_new_destination_changed_after_publish_is_not_receipted(migration_paths, monkeypatch):
    source, target, receipt = migration_paths
    original = b"legacy generation"
    concurrent = b"concurrent destination generation"
    legacy_file = source / "settings.json"
    destination = target / "settings.json"
    legacy_file.write_bytes(original)
    real_link = settings.os.link

    def publish_then_edit(source_path, destination_path, *args, **kwargs):
        result = real_link(source_path, destination_path, *args, **kwargs)
        Path(destination_path).write_bytes(concurrent)
        return result

    monkeypatch.setattr(settings.os, "link", publish_then_edit)
    with pytest.raises(settings.SettingsValidationError, match="Current profile changed"):
        settings.migrate_legacy_profile()

    assert legacy_file.read_bytes() == original
    assert destination.read_bytes() == concurrent
    assert not receipt.exists()
    assert not list(target.glob(".profile-migration-*"))


@pytest.mark.parametrize("sidecar", ["-wal", "-journal", "-shm"])
def test_orphan_history_sidecar_blocks_migration_without_omitting_recovery_data(
    migration_paths, sidecar
):
    source, target, receipt = migration_paths
    orphan = source / f"metrics.sqlite3{sidecar}"
    orphan.write_bytes(b"retained recovery data")
    with pytest.raises(settings.SettingsValidationError, match="sidecar has no database"):
        settings.migrate_legacy_profile()
    assert orphan.read_bytes() == b"retained recovery data"
    assert not receipt.exists() and list(target.iterdir()) == []


@pytest.mark.parametrize("has_sidecar", [False, True])
def test_equal_history_main_files_still_require_review_of_recovery_sidecars(
    migration_paths, has_sidecar
):
    source, target, receipt = migration_paths
    database = source / "metrics.sqlite3"
    connection = sqlite3.connect(database)
    try:
        connection.execute("CREATE TABLE retained (value TEXT)")
        connection.execute("INSERT INTO retained VALUES ('original')")
        connection.commit()
    finally:
        connection.close()
    original = database.read_bytes()
    (target / database.name).write_bytes(original)
    sidecar = database.with_name(database.name + "-wal")
    if has_sidecar:
        sidecar.write_bytes(b"recovery data must be retained for review")
        with pytest.raises(settings.SettingsValidationError, match="Conflicting history databases"):
            settings.migrate_legacy_profile()
        assert sidecar.read_bytes() == b"recovery data must be retained for review"
        assert not receipt.exists()
    else:
        assert settings.migrate_legacy_profile() == ()
        assert json.loads(receipt.read_bytes())["completed"] is True
    assert database.read_bytes() == original
    assert (target / database.name).read_bytes() == original


def test_legacy_profile_cannot_supply_its_own_migration_receipt(migration_paths):
    source, target, receipt = migration_paths
    (source / receipt.name).write_bytes(b"do not interpret this as current state")
    with pytest.raises(settings.SettingsValidationError, match="Reserved profile migration"):
        settings.migrate_legacy_profile()
    assert not receipt.exists() and list(target.iterdir()) == []


def test_nonfile_destination_blocks_all_planned_copies(migration_paths):
    source, target, receipt = migration_paths
    (source / "settings.json").write_bytes(b"original")
    (target / "settings.json").mkdir()
    with pytest.raises(settings.SettingsValidationError, match="non-file profile data"):
        settings.migrate_legacy_profile()
    assert (target / "settings.json").is_dir()
    assert not receipt.exists()


@pytest.mark.parametrize("linked_part", ["receipt", "legacy", "source", "parent"])
def test_link_metadata_cannot_redirect_migration(migration_paths, monkeypatch, linked_part):
    source, target, receipt = migration_paths
    (source / "nested").mkdir()
    incoming = source / "nested" / "settings.json"
    incoming.write_bytes(b"original")
    (target / "nested").mkdir()
    linked = {
        "receipt": receipt,
        "legacy": source,
        "source": incoming,
        "parent": target / "nested",
    }[linked_part]
    actual = Path.is_symlink
    # The policy consumes filesystem metadata; native link/open semantics are tested separately.
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == linked or actual(path))
    with pytest.raises(settings.SettingsValidationError, match="linked"):
        settings.migrate_legacy_profile()
    assert incoming.read_bytes() == b"original"
    assert not (target / "nested" / "settings.json").exists()
    assert not receipt.exists()


def _create_history_database(path: Path) -> None:
    with sqlite3.connect(path) as database:
        database.execute("CREATE TABLE retained (value TEXT)")
        database.execute("INSERT INTO retained VALUES ('original')")


@pytest.mark.parametrize("nonfile", ["database", "-journal", "-wal"])
def test_sqlite_snapshot_rejects_nonregular_database_or_sidecar_without_overwrite(
    migration_paths, nonfile
):
    _source, target, _receipt = migration_paths
    database = target / "metrics.sqlite3"
    destination = target / "snapshot.sqlite3"
    destination.write_bytes(b"existing destination")
    if nonfile == "database":
        database.mkdir()
        rejected = database
    else:
        _create_history_database(database)
        rejected = database.with_name(database.name + nonfile)
        rejected.mkdir()

    with pytest.raises(settings.SettingsValidationError, match="non-file"):
        settings._backup_sqlite_file(database, destination)

    assert rejected.is_dir()
    assert destination.read_bytes() == b"existing destination"
    assert not list(target.glob(".profile-sqlite-*"))


@pytest.mark.parametrize("changed_part", ["database", "-journal", "-wal"])
def test_sqlite_snapshot_rejects_source_or_sidecar_change_during_copy(
    migration_paths, monkeypatch, changed_part
):
    source_dir, target, _receipt = migration_paths
    database = source_dir / "metrics.sqlite3"
    destination = target / "snapshot.sqlite3"
    _create_history_database(database)
    destination.write_bytes(b"existing destination")
    sidecar = (
        database.with_name(database.name + changed_part) if changed_part != "database" else None
    )
    if sidecar is not None:
        sidecar.write_bytes(b"original sidecar")
    real_copy2 = settings.shutil.copy2
    changed = False

    def copy_then_edit(source_path, destination_path, *args, **kwargs):
        nonlocal changed
        result = real_copy2(source_path, destination_path, *args, **kwargs)
        if not changed and (
            (changed_part == "database" and Path(source_path) == database)
            or (sidecar is not None and Path(source_path) == sidecar)
        ):
            changed = True
            if changed_part == "database":
                with sqlite3.connect(database) as writer:
                    writer.execute("UPDATE retained SET value='new generation'")
            else:
                sidecar.write_bytes(b"new sidecar recovery data")
        return result

    monkeypatch.setattr(settings.shutil, "copy2", copy_then_edit)
    with pytest.raises(
        settings.SettingsValidationError, match="changed while its snapshot was copied"
    ):
        settings._backup_sqlite_file(database, destination)

    assert changed
    if sidecar is None:
        with sqlite3.connect(database) as reader:
            assert reader.execute("SELECT value FROM retained").fetchone() == ("new generation",)
    else:
        assert sidecar.read_bytes() == b"new sidecar recovery data"
    assert destination.read_bytes() == b"existing destination"
    assert not list(target.glob(".profile-sqlite-*"))


def test_sqlite_snapshot_rechecks_source_after_copy_verification(migration_paths, monkeypatch):
    source_dir, target, _receipt = migration_paths
    database = source_dir / "metrics.sqlite3"
    destination = target / "snapshot.sqlite3"
    _create_history_database(database)
    destination.write_bytes(b"existing destination")
    real_digest = settings._file_sha256
    changed = False

    def digest_then_edit(path: Path) -> str:
        nonlocal changed
        digest = real_digest(path)
        if path == database and not changed:
            changed = True
            with sqlite3.connect(database) as writer:
                writer.execute("UPDATE retained SET value='new generation'")
        return digest

    monkeypatch.setattr(settings, "_file_sha256", digest_then_edit)
    with pytest.raises(
        settings.SettingsValidationError, match="changed while its snapshot was verified"
    ):
        settings._backup_sqlite_file(database, destination)

    assert changed
    with sqlite3.connect(database) as reader:
        assert reader.execute("SELECT value FROM retained").fetchone() == ("new generation",)
    assert destination.read_bytes() == b"existing destination"
    assert not list(target.glob(".profile-sqlite-*"))
