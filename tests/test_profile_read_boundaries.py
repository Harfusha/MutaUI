"""Profile readers reject unsafe objects and recovery preserves competing generations."""

import json
import os
import select
import subprocess
import sys
from pathlib import Path

import pytest

from mutaui.adapters import settings
from mutaui.services import connection_profiles, ignore_presets

READERS = {
    "settings": (settings.load_settings, {**settings.DEFAULT_SETTINGS, "theme": "dark"}),
    "profiles": (connection_profiles.load_profile_store, {"schema_version": 1, "profiles": []}),
    "presets": (ignore_presets.load_ignore_presets, {"schema_version": 1, "presets": []}),
}


def _rejected(result):
    return bool(result.warnings) if isinstance(result, settings.SettingsLoad) else not result.valid


@pytest.mark.parametrize("language", ["en", "cs"])
@pytest.mark.parametrize(
    ("warning", "english", "czech"),
    [
        (
            "Settings changed during recovery; current data was left untouched.",
            "Settings changed during recovery. Safe defaults are active; reload the current settings before saving.",
            "Nastavení se během obnovy změnila. Používají se bezpečné výchozí hodnoty; před uložením znovu načtěte současná nastavení.",
        ),
        (
            "Settings recovery failed; inspect current settings and retained backups.",
            "Settings recovery could not finish. Inspect the current file and retained backups before saving.",
            "Obnovu nastavení se nepodařilo dokončit. Před uložením zkontrolujte současný soubor a zachované zálohy.",
        ),
    ],
)
def test_recovery_failure_warning_explains_the_current_state_in_both_languages(
    monkeypatch, language, warning, english, czech
):
    from mutaui.ui import formatters

    monkeypatch.setattr(formatters, "active_language", lambda: language)
    assert formatters.settings_warning_message((warning,)) == (
        english if language == "en" else czech
    )


def test_missing_settings_without_recovery_data_leave_the_profile_directory_absent(tmp_path):
    path = tmp_path / "uncreated" / "settings.json"
    loaded = settings.load_settings(path)
    assert loaded.values == settings.DEFAULT_SETTINGS and not loaded.warnings
    assert not path.parent.exists()


@pytest.mark.parametrize("store_kind", ["profiles", "presets"])
@pytest.mark.parametrize("missing_first", [False, True])
def test_store_edit_is_bound_to_the_bytes_that_produced_its_loaded_rows(
    tmp_path, monkeypatch, store_kind, missing_first
):
    path = tmp_path / "store.json"
    if store_kind == "profiles":
        module, store_type, error_type = (
            connection_profiles,
            connection_profiles.ConnectionProfileStore,
            connection_profiles.ProfileStoreError,
        )

        def create(store, name):
            return store.create(name, "./source", "./target", kind="sync")
    else:
        module, store_type, error_type = (
            ignore_presets,
            ignore_presets.IgnorePresetStore,
            ignore_presets.IgnorePresetError,
        )

        def create(store, name):
            return store.create(name, ("build/",))

    seed = store_type(path)
    create(seed, "Original")
    original = path.read_bytes()
    create(seed, "External addition")
    external = path.read_bytes()
    if missing_first:
        path.unlink()
    else:
        path.write_bytes(original)
    actual_read = module.read_private_bytes
    reads = []

    def edit_after_snapshot(target, **kwargs):
        result = actual_read(target, **kwargs)
        if target == path:
            reads.append(result)
            if len(reads) == 1:
                path.write_bytes(external)
        return result

    monkeypatch.setattr(module, "read_private_bytes", edit_after_snapshot)
    loaded = store_type(path)
    with pytest.raises(error_type, match="changed"):
        create(loaded, "Local addition")
    assert reads[0] == (None if missing_first else original)
    assert path.read_bytes() == external


@pytest.mark.parametrize("store_kind", ["profiles", "presets"])
def test_store_cannot_write_a_generation_that_its_bounded_reader_cannot_reopen(
    tmp_path, monkeypatch, store_kind
):
    path = tmp_path / "store.json"
    if store_kind == "profiles":
        store = connection_profiles.ConnectionProfileStore(path)
        first = store.create("First", "./source", "./target", kind="sync")
        before = path.read_bytes()
        monkeypatch.setattr(connection_profiles, "MAX_PROFILE_STORE_BYTES", len(before) + 5)
        with pytest.raises(connection_profiles.ProfileStoreError, match="size limit"):
            store.create("Second", "./other", "./destination", kind="sync")
        assert store.profiles == [first]
    else:
        store = ignore_presets.IgnorePresetStore(path)
        first = store.create("First", ("build/",))
        before = path.read_bytes()
        monkeypatch.setattr(ignore_presets, "MAX_IGNORE_FILE_BYTES", (len(before) + 5) // 5)
        with pytest.raises(ignore_presets.IgnorePresetError, match="size limit"):
            store.create("Second", ("dist/",))
        assert store.presets == [first]
    assert path.read_bytes() == before
    assert not list(tmp_path.glob("*.bak"))


def test_oversized_settings_write_preserves_main_and_last_valid_generation(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    settings.write_settings(path, settings.DEFAULT_SETTINGS)
    sidecar = path.with_name(path.name + ".last-valid.bak")
    before, saved = path.read_bytes(), sidecar.read_bytes()
    monkeypatch.setattr(settings, "MAX_SETTINGS_BYTES", len(before) + 5)
    candidate = {**settings.DEFAULT_SETTINGS, "favorites": {"sync": ["session-id"], "forward": []}}
    with pytest.raises(settings.SettingsValidationError, match="size limit"):
        settings.write_settings(path, candidate)
    assert path.read_bytes() == before and sidecar.read_bytes() == saved


@pytest.mark.parametrize("reader", READERS)
def test_profile_reader_rejects_link_metadata_without_consuming_target(
    tmp_path, monkeypatch, reader
):
    load, value = READERS[reader]
    path = tmp_path / "data.json"
    original = json.dumps(value).encode()
    path.write_bytes(original)
    actual = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda item: item == path or actual(item))
    assert _rejected(load(path))
    assert path.read_bytes() == original


@pytest.mark.parametrize("reader", READERS)
def test_profile_reader_does_not_allocate_an_unbounded_file(tmp_path, monkeypatch, reader):
    load, _ = READERS[reader]
    path = tmp_path / "data.json"
    limit = 5 * ignore_presets.MAX_IGNORE_FILE_BYTES if reader == "presets" else 16 * 1024 * 1024
    with path.open("wb") as stream:
        stream.truncate(limit + 1)

    def forbidden(*_args, **_kwargs):
        pytest.fail("a profile reader must not use an unbounded pathname read")

    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    assert _rejected(load(path))
    assert path.stat().st_size == limit + 1


@pytest.mark.parametrize("reader", READERS)
def test_profile_reader_rejects_nonregular_objects_without_waiting_for_a_writer(tmp_path, reader):
    load, _ = READERS[reader]
    assert _rejected(load(tmp_path))
    if hasattr(os, "mkfifo"):
        fifo = tmp_path / "profile.pipe"
        os.mkfifo(fifo)
        code = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[3])
from mutaui.adapters import settings
from mutaui.services import connection_profiles, ignore_presets
readers={'settings':settings.load_settings,'profiles':connection_profiles.load_profile_store,'presets':ignore_presets.load_ignore_presets}
print("READY", flush=True)
result=readers[sys.argv[1]](Path(sys.argv[2]))
assert result.warnings
print("DONE", flush=True)
"""
        process = subprocess.Popen(
            [sys.executable, "-c", code, reader, str(fifo), str(Path(__file__).parents[1] / "src")],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            assert process.stdout is not None
            ready, _, _ = select.select([process.stdout], [], [], 15)
            assert ready and process.stdout.readline() == b"READY\n", (
                "reader subprocess did not initialize"
            )
            finished, _, _ = select.select([process.stdout], [], [], 3)
            assert finished and process.stdout.readline() == b"DONE\n", (
                "profile reader waited on the FIFO"
            )
            process.wait(timeout=3)
            assert process.returncode == 0, process.stderr.read().decode(errors="replace")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def test_unsafe_last_valid_sidecar_cannot_be_promoted_to_current_settings(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    backup = path.with_name(path.name + ".last-valid.bak")
    original = json.dumps({**settings.DEFAULT_SETTINGS, "theme": "dark"}).encode()
    backup.write_bytes(original)
    actual = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda item: item == backup or actual(item))
    loaded = settings.load_settings(path)
    assert loaded.values["theme"] == settings.DEFAULT_SETTINGS["theme"]
    assert not path.exists() and backup.read_bytes() == original


@pytest.mark.parametrize("change_at", ["before_backup", "after_backup"])
def test_settings_recovery_preserves_newer_main_file_instead_of_restoring_old_backup(
    tmp_path, monkeypatch, change_at
):
    path = tmp_path / "settings.json"
    path.write_bytes(b"corrupt original")
    backup = path.with_name(path.name + ".last-valid.bak")
    backup.write_bytes(json.dumps({**settings.DEFAULT_SETTINGS, "theme": "light"}).encode())
    external = json.dumps({**settings.DEFAULT_SETTINGS, "theme": "dark"}).encode()
    if change_at == "before_backup":
        actual_load = settings._load_last_valid_settings

        def change_then_load(item):
            path.write_bytes(external)
            return actual_load(item)

        monkeypatch.setattr(settings, "_load_last_valid_settings", change_then_load)
    else:
        actual_backup = settings._exclusive_backup

        def backup_then_change(item, label, payload):
            result = actual_backup(item, label, payload)
            path.write_bytes(external)
            return result

        monkeypatch.setattr(settings, "_exclusive_backup", backup_then_change)

    loaded = settings.load_settings(path)
    assert path.read_bytes() == external
    assert loaded.warnings
    assert "restored" not in " ".join(loaded.warnings).lower()


@pytest.mark.parametrize("changed_file", ["current", "backup"])
def test_settings_rollback_refuses_generation_changed_during_backup_io(
    tmp_path, monkeypatch, changed_file
):
    path = tmp_path / "settings.json"
    settings.write_settings(path, {**settings.DEFAULT_SETTINGS, "theme": "dark"})
    original_current = path.read_bytes()
    backup = path.with_name(path.name + ".pre-migration.reviewed.bak")
    original_backup = b'{"theme":"light"}'
    backup.write_bytes(original_backup)
    external = json.dumps({**settings.DEFAULT_SETTINGS, "theme": "system"}).encode()
    actual_backup = settings._exclusive_backup

    def concurrently_edited(item, label, payload):
        result = actual_backup(item, label, payload)
        (path if changed_file == "current" else backup).write_bytes(external)
        return result

    monkeypatch.setattr(settings, "_exclusive_backup", concurrently_edited)
    with pytest.raises(settings.SettingsValidationError, match="changed during rollback"):
        settings.rollback_settings_migration(path, backup)
    assert path.read_bytes() == (external if changed_file == "current" else original_current)
    assert backup.read_bytes() == (external if changed_file == "backup" else original_backup)
    (retained,) = tmp_path.glob("*.pre-rollback.*.bak")
    assert retained.read_bytes() == original_current


def test_settings_migration_rejects_link_metadata_before_backup_or_normalization(
    tmp_path, monkeypatch
):
    path = tmp_path / "settings.json"
    original = b'{"theme":"dark"}'
    path.write_bytes(original)
    actual = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda item: item == path or actual(item))
    with pytest.raises(settings.SettingsValidationError, match="cannot be migrated safely"):
        settings.migrate_settings_file(path)
    assert path.read_bytes() == original
    assert not list(tmp_path.glob("*.bak"))
