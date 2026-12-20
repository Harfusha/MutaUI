"""Persistence refuses changed observations before mutating durable user data."""

import json
import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.adapters import settings
from mutaui.services import audit_retention, connection_profiles, ignore_presets


@pytest.mark.parametrize("missing", ["current", "backup", "invalid_current"])
def test_settings_load_never_promotes_old_generations(tmp_path, missing):
    current = tmp_path / "settings.json"
    backup = tmp_path / "settings.json.pre-migration.saved.bak"
    payload = json.dumps({**settings.DEFAULT_SETTINGS, "theme": "dark"}).encode()
    if missing != "current":
        current.write_bytes(payload if missing != "invalid_current" else b'{"schema_version":99}')
    if missing != "backup":
        backup.write_bytes(payload)
    before = {p.name: p.read_bytes() for p in (current, backup) if p.exists()}

    current_settings = settings.load_settings(current)
    assert current_settings.values["theme"] == ("dark" if missing == "backup" else "system")

    assert {p.name: p.read_bytes() for p in (current, backup) if p.exists()} == before
    assert not list(tmp_path.glob("*.pre-rollback.*"))


def test_settings_migration_does_not_create_a_missing_source(tmp_path):
    target = tmp_path / "settings.json"
    with pytest.raises(settings.SettingsValidationError, match="missing"):
        settings.migrate_settings_file(target)
    assert not target.exists()
    assert not list(tmp_path.glob("*.bak"))


def test_recovery_atomic_writer_refuses_a_target_marked_as_linked(tmp_path, monkeypatch):
    target = tmp_path / "settings.json"
    target.write_bytes(b"external target")
    real_check = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda p: p == target or real_check(p))
    with pytest.raises(settings.SettingsValidationError, match="symbolic link"):
        settings._atomic_write_bytes(target, b"must not replace")
    assert target.read_bytes() == b"external target"
    assert not list(tmp_path.glob(".settings-restore-*.tmp"))


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_legacy_profile_sources_follow_the_platform_without_changing_the_active_profile(
    tmp_path, monkeypatch, platform
):
    monkeypatch.delenv("MUTAGEN_CONTROL_CONFIG_DIR", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(sys, "platform", platform)
    sources = settings._legacy_config_directories()
    assert sources == ((tmp_path / "xdg" / "MutagenControl",) if platform == "darwin" else ())
    assert settings.settings_path().parent not in sources


@pytest.mark.parametrize("store_kind", ["profiles", "presets"])
def test_first_store_save_preserves_a_file_created_during_staging(
    tmp_path, monkeypatch, store_kind
):
    path = tmp_path / "store.json"
    if store_kind == "profiles":
        module, store_type, error = (
            connection_profiles,
            connection_profiles.ConnectionProfileStore,
            connection_profiles.ProfileStoreError,
        )

        def create(store):
            return store.create("Local", "./alpha", "./beta", kind="sync")
    else:
        module, store_type, error = (
            ignore_presets,
            ignore_presets.IgnorePresetStore,
            ignore_presets.IgnorePresetError,
        )

        def create(store):
            return store.create("Local", ("build/",))

    store = store_type(path)
    external = b"external generation created during staging"
    mkstemp = module.tempfile.mkstemp

    def external_create(*args, **kwargs):
        result = mkstemp(*args, **kwargs)
        path.write_bytes(external)
        return result

    monkeypatch.setattr(module.tempfile, "mkstemp", external_create)
    with pytest.raises(error, match="changed"):
        create(store)
    assert path.read_bytes() == external
    assert not list(tmp_path.glob("*.bak"))
    assert not list(tmp_path.glob("*.tmp"))


def test_connection_profile_duplicate_tags_are_normalized_without_duplicate_rows(tmp_path):
    store = connection_profiles.ConnectionProfileStore(tmp_path / "profiles.json")
    created = store.create("Example", "a", "b", kind="sync", tags=(" Team ", "Team", "Work"))
    assert created.tags == ("Team", "Work")
    assert connection_profiles.load_profile_store(store.path).profiles == (created,)


def test_ignore_negation_does_not_claim_to_override_unrelated_paths():
    preview = ignore_presets.parse_ignore_file(
        "build/\n!important.txt\n", source_format="gitignore"
    )
    assert preview.rules[1].overrides == ()


def _changed_metadata(metadata, **changes):
    values = {name: getattr(metadata, name) for name in dir(metadata) if name.startswith("st_")}
    return SimpleNamespace(**(values | changes))


@pytest.mark.parametrize(
    ("phase", "fault"),
    [
        ("inspect", "type"),
        ("inspect", "links"),
        ("inspect", "identity"),
        ("append", "type"),
        ("append", "links"),
        ("append", "reparse"),
    ],
)
def test_audit_append_rejects_unsafe_opened_metadata_and_closes_its_descriptor(
    tmp_path, monkeypatch, phase, fault
):
    audit = tmp_path / "audit.jsonl"
    original = b'{"event":"original"}\n'
    audit.write_bytes(original)
    real_open, real_fstat = os.open, os.fstat
    descriptors = {}

    def track_open(path, flags, *args, **kwargs):
        descriptor = real_open(path, flags, *args, **kwargs)
        if Path(path) == audit:
            descriptors[descriptor] = "append" if flags & os.O_WRONLY else "inspect"
        return descriptor

    def changed(descriptor):
        metadata = real_fstat(descriptor)
        if descriptors.get(descriptor) != phase:
            return metadata
        changes = {
            "type": {"st_mode": stat.S_IFDIR | 0o700},
            "links": {"st_nlink": 2},
            "identity": {"st_ino": metadata.st_ino + 1},
            "reparse": {"st_file_attributes": 0x400},
        }[fault]
        return _changed_metadata(metadata, **changes)

    monkeypatch.setattr(os, "open", track_open)
    monkeypatch.setattr(os, "fstat", changed)
    with pytest.raises(audit_retention.AuditRetentionError, match="regular|changed"):
        audit_retention.safe_append_audit_record(audit, {"event": "must not append"})
    assert audit.read_bytes() == original
    for descriptor in descriptors:
        with pytest.raises(OSError):
            real_fstat(descriptor)


@pytest.mark.parametrize("fault", ["missing", "identity"])
def test_audit_append_requires_the_path_to_still_name_the_opened_file(tmp_path, monkeypatch, fault):
    audit = tmp_path / "audit.jsonl"
    original = b'{"event":"original"}\n'
    audit.write_bytes(original)
    real_metadata = audit_retention._regular_metadata
    observations = []

    def observe(path):
        value = real_metadata(path)
        if path == audit:
            observations.append(value)
            if len(observations) == 2:
                return (
                    None
                    if fault == "missing"
                    else _changed_metadata(value, st_ino=value.st_ino + 1)
                )
        return value

    monkeypatch.setattr(audit_retention, "_regular_metadata", observe)
    with pytest.raises(audit_retention.AuditRetentionError, match="changed before append"):
        audit_retention.safe_append_audit_record(audit, {"event": "must not append"})
    assert audit.read_bytes() == original


def test_audit_rotation_stops_if_an_external_writer_recreates_the_current_path(
    tmp_path, monkeypatch
):
    audit = tmp_path / "audit.jsonl"
    original = b'{"event":"original"}\n'
    external = b'{"event":"external"}\n'
    audit.write_bytes(original)
    rotate = audit_retention.rotate_audit_file

    def recreate(path, **kwargs):
        rotate(path, **kwargs)
        path.write_bytes(external)

    monkeypatch.setattr(audit_retention, "rotate_audit_file", recreate)
    with pytest.raises(audit_retention.AuditRetentionError, match="rotation did not remove"):
        audit_retention.safe_append_audit_record(audit, {"event": "must not append"}, max_bytes=1)
    assert audit.read_bytes() == external
    assert audit.with_name(audit.name + ".1").read_bytes() == original


def test_existing_empty_audit_file_accepts_its_first_complete_record(tmp_path):
    audit = tmp_path / "audit.jsonl"
    audit.touch()
    audit_retention.safe_append_audit_record(audit, {"event": "first"})
    assert audit.read_bytes() == b'{"event":"first"}\n'
    assert audit_retention.audit_file_status(audit)["records"] == 1


def test_audit_status_does_not_treat_a_directory_as_a_record_file(tmp_path):
    assert audit_retention.audit_file_status(tmp_path) == {
        "exists": False,
        "bytes": 0,
        "records": 0,
        "backups": 0,
    }
