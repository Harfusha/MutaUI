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
