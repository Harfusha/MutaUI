from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

import app
from mutaui.adapters.settings import rollback_settings_migration, settings_path
from scripts.ci import installer_profile_acceptance


def test_installer_profile_fixture_seeds_and_verifies_real_settings_profiles_and_history(
    tmp_path, monkeypatch
):
    profile_dir = tmp_path / "MutagenControl"
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(profile_dir))
    monkeypatch.setenv("MUTAUI_SELF_TEST_HISTORY_PATH", str(profile_dir / "history.sqlite3"))

    installer_profile_acceptance._seed()
    installer_profile_acceptance._verify()

    history_path = profile_dir / "history.sqlite3"
    with closing(sqlite3.connect(history_path)) as db:
        db.execute("PRAGMA user_version = 0")
    with pytest.raises(AssertionError, match="History schema is 0"):
        installer_profile_acceptance._verify()
    with closing(sqlite3.connect(history_path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (0,)


def test_profile_startup_migrates_legacy_settings_and_rolls_back_exact_bytes(tmp_path, monkeypatch):
    profile_dir = tmp_path / "MutagenControl"
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(profile_dir))
    monkeypatch.setenv("MUTAUI_SELF_TEST_HISTORY_PATH", str(profile_dir / "history.sqlite3"))
    installer_profile_acceptance._seed()
    original = b'{ "schema_version": 0, "theme": "dark", "interval": 8 }\r\n'
    settings_path().write_bytes(original)

    app._prepare_profile_data()

    backups = list(profile_dir.glob("settings.json.pre-migration.*.bak"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == original
    installer_profile_acceptance._verify()
    migrated_bytes = settings_path().read_bytes()
    rollback_settings_migration(settings_path(), backups[0])
    assert settings_path().read_bytes() == original
    rollback_backups = list(profile_dir.glob("settings.json.pre-rollback.*.bak"))
    assert len(rollback_backups) == 1
    assert rollback_backups[0].read_bytes() == migrated_bytes
