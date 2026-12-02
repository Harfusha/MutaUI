"""Crash, rollback and concurrent-writer regressions for local import transactions."""

import json
from pathlib import Path

import pytest

from mutaui.adapters.private_files import read_private_bytes
from mutaui.services import portable_import
from mutaui.services.portable_import import (
    JOURNAL_NAME,
    PortableImportRecoveryError,
    recover_portable_import,
    staged_portable_import,
)


def _profile(tmp_path):
    settings = tmp_path / "settings.json"
    before = {
        "settings.json": b'{"theme":"dark"}',
        "settings.json.last-valid.bak": b'{"theme":"dark"}',
        "connection-profiles.json": b'{"profiles":[]}',
        "ignore-presets.json": b'{"presets":[]}',
    }
    for name, data in before.items():
        (tmp_path / name).write_bytes(data)
    return settings, before


def test_import_stages_every_file_before_publishing_and_keeps_private_backups(tmp_path):
    settings, before = _profile(tmp_path)
    with staged_portable_import(settings) as stage:
        for name, old in before.items():
            assert (stage / name).read_bytes() == old
            (stage / name).write_bytes(old + b"\n")
        assert {name: (tmp_path / name).read_bytes() for name in before} == before
    for name, old in before.items():
        assert (tmp_path / name).read_bytes() == old + b"\n"
        (backup,) = tmp_path.glob(f"{name}.pre-import.*.bak")
        assert backup.read_bytes() == old
    assert not (tmp_path / JOURNAL_NAME).exists()
    assert recover_portable_import(settings) is False


def test_staging_failure_never_changes_live_profile_or_recovery_sidecar(tmp_path):
    settings, before = _profile(tmp_path)
    with (
        pytest.raises(ValueError, match="invalid staged"),
        staged_portable_import(settings) as stage,
    ):
        (stage / "settings.json").write_bytes(b"new")
        (stage / "settings.json.last-valid.bak").write_bytes(b"new")
        raise ValueError("invalid staged setting")
    assert {name: (tmp_path / name).read_bytes() for name in before} == before
    assert not (tmp_path / JOURNAL_NAME).exists()


@pytest.mark.parametrize("crash_after", [1, 2, 3, 4])
def test_restart_restores_all_originals_after_each_partial_commit(
    tmp_path, monkeypatch, crash_after
):
    settings, before = _profile(tmp_path)
    real_write = portable_import.atomic_private_write
    writes = 0

    def crash(path, data):
        nonlocal writes
        real_write(path, data)
        writes += 1
        if writes == crash_after:
            raise SystemExit("simulated process death")

    monkeypatch.setattr(portable_import, "atomic_private_write", crash)
    with pytest.raises(SystemExit), staged_portable_import(settings) as stage:
        for name in before:
            (stage / name).write_bytes(b"new " + name.encode())
    assert (tmp_path / JOURNAL_NAME).exists()
    monkeypatch.setattr(portable_import, "atomic_private_write", real_write)
    assert recover_portable_import(settings)
    assert {name: (tmp_path / name).read_bytes() for name in before} == before
    assert not (tmp_path / JOURNAL_NAME).exists()


def test_restart_keeps_committed_generation_when_cleanup_was_interrupted(tmp_path, monkeypatch):
    settings, before = _profile(tmp_path)
    real_write = portable_import.atomic_private_write

    def crash_after_commit(path, data):
        real_write(path, data)
        if path.name == JOURNAL_NAME and json.loads(data)["state"] == "committed":
            raise SystemExit("death after durable commit")

    monkeypatch.setattr(portable_import, "atomic_private_write", crash_after_commit)
    with pytest.raises(SystemExit), staged_portable_import(settings) as stage:
        for name in before:
            (stage / name).write_bytes(b"committed")
    monkeypatch.setattr(portable_import, "atomic_private_write", real_write)
    assert recover_portable_import(settings)
    assert all((tmp_path / name).read_bytes() == b"committed" for name in before)


def test_recovery_preserves_external_changes_and_journal_for_review(tmp_path, monkeypatch):
    settings, before = _profile(tmp_path)
    real_write = portable_import.atomic_private_write

    def crash(path, data):
        real_write(path, data)
        raise SystemExit("death")

    monkeypatch.setattr(portable_import, "atomic_private_write", crash)
    with pytest.raises(SystemExit), staged_portable_import(settings) as stage:
        (stage / "settings.json").write_bytes(b"imported")
    settings.write_bytes(b"external edit after crash")
    monkeypatch.setattr(portable_import, "atomic_private_write", real_write)
    with pytest.raises(PortableImportRecoveryError, match="newer external changes"):
        recover_portable_import(settings)
    assert settings.read_bytes() == b"external edit after crash"
    assert (tmp_path / JOURNAL_NAME).exists()
    assert (tmp_path / "settings.json.last-valid.bak").read_bytes() == before[
        "settings.json.last-valid.bak"
    ]


def test_failure_rolls_back_only_owned_replacements_and_newly_created_files(tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    real_write = portable_import.atomic_private_write

    def fail_settings(path, data):
        if path.name == settings.name:
            raise OSError("disk failure")
        real_write(path, data)

    monkeypatch.setattr(portable_import, "atomic_private_write", fail_settings)
    with pytest.raises(OSError, match="disk failure"), staged_portable_import(settings) as stage:
        (stage / "connection-profiles.json").write_bytes(b"new profiles")
        (stage / settings.name).write_bytes(b"new settings")
    assert not settings.exists()
    assert not (tmp_path / "connection-profiles.json").exists()
    assert not (tmp_path / JOURNAL_NAME).exists()


def test_external_edit_during_staging_is_never_rolled_back(tmp_path):
    settings, before = _profile(tmp_path)
    with (
        pytest.raises(PortableImportRecoveryError, match="no files were changed"),
        staged_portable_import(settings) as stage,
    ):
        (stage / settings.name).write_bytes(b"imported")
        settings.write_bytes(b"concurrent")
    assert settings.read_bytes() == b"concurrent"
    assert (tmp_path / "settings.json.last-valid.bak").read_bytes() == before[
        "settings.json.last-valid.bak"
    ]
    assert not (tmp_path / JOURNAL_NAME).exists()


def test_external_edit_during_commit_is_preserved_and_journal_retained(tmp_path, monkeypatch):
    settings, _before = _profile(tmp_path)
    real_write = portable_import.atomic_private_write

    def concurrent_write(path, data):
        real_write(path, data)
        if path.name == "connection-profiles.json":
            path.write_bytes(b"external profiles")

    monkeypatch.setattr(portable_import, "atomic_private_write", concurrent_write)
    with (
        pytest.raises(PortableImportRecoveryError, match="recovery requires review"),
        staged_portable_import(settings) as stage,
    ):
        (stage / "connection-profiles.json").write_bytes(b"imported profiles")
        (stage / settings.name).write_bytes(b"imported settings")
    assert (tmp_path / "connection-profiles.json").read_bytes() == b"external profiles"
    assert (tmp_path / JOURNAL_NAME).exists()


@pytest.mark.parametrize("payload", [b"{", b"[]", b'{"schema_version":99}', b"[" * 2000])
def test_malformed_journal_fails_closed_without_touching_data(tmp_path, payload):
    settings, before = _profile(tmp_path)
    (tmp_path / JOURNAL_NAME).write_bytes(payload)
    with pytest.raises(PortableImportRecoveryError, match="journal is unreadable"):
        recover_portable_import(settings)
    assert {name: (tmp_path / name).read_bytes() for name in before} == before
    assert (tmp_path / JOURNAL_NAME).read_bytes() == payload


def test_journal_rejects_unrelated_paths_even_with_matching_checksum(tmp_path):
    settings, before = _profile(tmp_path)
    payload = {
        "schema_version": 1,
        "state": "prepared",
        "files": {"../outside": {"before": None, "after": "eA=="}},
    }
    (tmp_path / JOURNAL_NAME).write_bytes(portable_import._journal_bytes(payload))
    with pytest.raises(PortableImportRecoveryError, match="file list"):
        recover_portable_import(settings)
    assert {name: (tmp_path / name).read_bytes() for name in before} == before


def test_no_change_import_creates_no_journal_or_backup(tmp_path):
    settings, _before = _profile(tmp_path)
    with staged_portable_import(settings):
        pass
    assert not (tmp_path / JOURNAL_NAME).exists()
    assert list(tmp_path.glob("*.pre-import.*.bak")) == []


def test_read_bound_rejects_a_file_that_grows_beyond_limit(tmp_path):
    path = tmp_path / "large"
    path.write_bytes(b"x" * 17)
    with pytest.raises(OSError, match="size limit"):
        read_private_bytes(path, limit=16)
    assert read_private_bytes(tmp_path / "missing", limit=16) is None


def test_recovery_refuses_symlink_participant(tmp_path, monkeypatch):
    settings, _before = _profile(tmp_path)
    other = tmp_path / "outside"
    other.write_bytes(b"private")
    settings.unlink()
    try:
        settings.symlink_to(other)
    except OSError:
        original_is_symlink = Path.is_symlink
        monkeypatch.setattr(
            Path, "is_symlink", lambda path: path == settings or original_is_symlink(path)
        )
    with pytest.raises(OSError, match="symbolic link"), staged_portable_import(settings):
        pytest.fail("Unsafe path reached staging")
    assert other.read_bytes() == b"private"


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": 99},
        {"schema_version": True},
        {"state": "unknown"},
        {"state": []},
        {"files": []},
        {"files": {}},
        {"files": {"settings.json": []}},
        {"files": {"settings.json": {"before": None}}},
        {"files": {"settings.json": {"before": 42, "after": "eA=="}}},
        {"files": {"settings.json": {"before": None, "after": None}}},
        {"files": {"settings.json": {"before": None, "after": "%%%"}}},
    ],
)
def test_recovery_rejects_invalid_journal_fields_with_valid_checksum(tmp_path, change):
    settings, before = _profile(tmp_path)
    payload = {
        "schema_version": 1,
        "state": "prepared",
        "files": {"settings.json": {"before": None, "after": "eA=="}},
        **change,
    }
    journal = tmp_path / JOURNAL_NAME
    journal.write_bytes(portable_import._journal_bytes(payload))
    with pytest.raises(PortableImportRecoveryError, match="journal is unreadable"):
        recover_portable_import(settings)
    assert {name: (tmp_path / name).read_bytes() for name in before} == before
    assert journal.exists()


def test_recovery_rejects_modified_journal_without_overwriting_profile(tmp_path):
    settings, before = _profile(tmp_path)
    payload = json.loads(
        portable_import._journal_bytes(
            {
                "schema_version": 1,
                "state": "prepared",
                "files": {"settings.json": {"before": None, "after": "eA=="}},
            }
        )
    )
    payload["files"]["settings.json"]["after"] = "eQ=="
    journal = tmp_path / JOURNAL_NAME
    journal.write_text(json.dumps(payload))
    with pytest.raises(PortableImportRecoveryError, match="checksum mismatch"):
        recover_portable_import(settings)
    assert {name: (tmp_path / name).read_bytes() for name in before} == before


def test_recovery_rejects_payload_that_exceeds_decoded_limit(tmp_path, monkeypatch):
    settings, before = _profile(tmp_path)
    journal = tmp_path / JOURNAL_NAME
    journal.write_bytes(
        portable_import._journal_bytes(
            {
                "schema_version": 1,
                "state": "prepared",
                "files": {"settings.json": {"before": None, "after": "eHg="}},
            }
        )
    )
    monkeypatch.setattr(portable_import, "MAX_FILE_BYTES", 1)
    with pytest.raises(PortableImportRecoveryError, match="payload exceeds"):
        recover_portable_import(settings)
    assert {name: (tmp_path / name).read_bytes() for name in before} == before


def test_restart_removes_only_file_created_by_interrupted_import(tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    real_write = portable_import.atomic_private_write

    def crash(path, data):
        real_write(path, data)
        raise SystemExit(1)

    monkeypatch.setattr(portable_import, "atomic_private_write", crash)
    with pytest.raises(SystemExit), staged_portable_import(settings) as stage:
        (stage / settings.name).write_bytes(b"new settings")
    assert settings.exists()
    monkeypatch.setattr(portable_import, "atomic_private_write", real_write)
    assert recover_portable_import(settings)
    assert not settings.exists()


def test_import_refuses_a_staged_deletion(tmp_path):
    settings, before = _profile(tmp_path)
    with (
        pytest.raises(ValueError, match="cannot delete"),
        staged_portable_import(settings) as stage,
    ):
        (stage / settings.name).unlink()
    assert {name: (tmp_path / name).read_bytes() for name in before} == before


def test_external_change_during_backup_is_not_overwritten(tmp_path, monkeypatch):
    settings, _before = _profile(tmp_path)
    real_backup = portable_import.exclusive_private_write

    def save_backup_then_edit(path, contents):
        real_backup(path, contents)
        if ".pre-import." in path.name:
            settings.write_bytes(b"external during backup")

    monkeypatch.setattr(portable_import, "exclusive_private_write", save_backup_then_edit)
    with (
        pytest.raises(PortableImportRecoveryError, match="recovery requires review"),
        staged_portable_import(settings) as stage,
    ):
        (stage / settings.name).write_bytes(b"imported")
    assert settings.read_bytes() == b"external during backup"
    assert (tmp_path / JOURNAL_NAME).exists()


def test_recovery_rechecks_generation_at_restore_boundary(tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    settings.write_bytes(b"imported")
    journal = tmp_path / JOURNAL_NAME
    journal.write_bytes(
        portable_import._journal_bytes(
            {
                "schema_version": 1,
                "state": "prepared",
                "files": {settings.name: {"before": "b3JpZ2luYWw=", "after": "aW1wb3J0ZWQ="}},
            }
        )
    )
    real_read = portable_import._read
    reads = 0

    def concurrent_read(path):
        nonlocal reads
        reads += 1
        if reads == 2:
            path.write_bytes(b"new external version")
        return real_read(path)

    monkeypatch.setattr(portable_import, "_read", concurrent_read)
    with pytest.raises(PortableImportRecoveryError, match="concurrent change"):
        recover_portable_import(settings)
    assert settings.read_bytes() == b"new external version"
    assert journal.exists()


def test_disappearing_journal_does_not_restore_guessed_data(tmp_path, monkeypatch):
    settings, before = _profile(tmp_path)
    journal = tmp_path / JOURNAL_NAME
    journal.write_bytes(b"anything")
    real_read = portable_import.read_private_bytes

    def disappear(path, **kwargs):
        if path == journal:
            path.unlink()
            return None
        return real_read(path, **kwargs)

    monkeypatch.setattr(portable_import, "read_private_bytes", disappear)
    with pytest.raises(PortableImportRecoveryError, match="journal disappeared"):
        recover_portable_import(settings)
    assert {name: (tmp_path / name).read_bytes() for name in before} == before


def test_published_commit_is_never_rolled_back_when_directory_flush_fails(tmp_path, monkeypatch):
    settings, before = _profile(tmp_path)
    real_write = portable_import.atomic_private_write

    def commit_then_fail(path, data):
        real_write(path, data)
        if path.name == JOURNAL_NAME and json.loads(data)["state"] == "committed":
            raise OSError("directory flush failed after marker publication")

    monkeypatch.setattr(portable_import, "atomic_private_write", commit_then_fail)
    monkeypatch.setattr(
        portable_import,
        "_rollback",
        lambda *_: pytest.fail("published commit must never roll back"),
    )
    with (
        pytest.raises(PortableImportRecoveryError, match="files were committed"),
        staged_portable_import(settings) as stage,
    ):
        for name in before:
            (stage / name).write_bytes(b"committed")
    assert all((tmp_path / name).read_bytes() == b"committed" for name in before)
    assert json.loads((tmp_path / JOURNAL_NAME).read_bytes())["state"] == "committed"
    assert recover_portable_import(settings)
    assert all((tmp_path / name).read_bytes() == b"committed" for name in before)


def test_committed_recovery_rejects_mixed_generations_without_mutating_them(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_bytes(b"original")
    journal = tmp_path / JOURNAL_NAME
    journal.write_bytes(
        portable_import._journal_bytes(
            {
                "schema_version": 1,
                "state": "committed",
                "files": {settings.name: {"before": "b3JpZ2luYWw=", "after": "bmV3"}},
            }
        )
    )
    with pytest.raises(PortableImportRecoveryError, match="Committed portable import has changed"):
        recover_portable_import(settings)
    assert settings.read_bytes() == b"original"
    assert journal.exists()


def test_interruption_before_prepared_journal_publication_leaves_no_visible_journal(
    tmp_path, monkeypatch
):
    from mutaui.adapters import private_files

    settings, before = _profile(tmp_path)
    real_link = private_files.os.link

    def fail_publish(source, target, *args, **kwargs):
        if Path(target).name == JOURNAL_NAME:
            raise SystemExit("process died before publication")
        return real_link(source, target, *args, **kwargs)

    monkeypatch.setattr(private_files.os, "link", fail_publish)
    with pytest.raises(SystemExit), staged_portable_import(settings) as stage:
        (stage / settings.name).write_bytes(b"new")
    assert not (tmp_path / JOURNAL_NAME).exists()
    assert {name: (tmp_path / name).read_bytes() for name in before} == before
