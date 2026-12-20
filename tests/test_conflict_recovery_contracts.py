"""Pure recovery contracts; these do not emulate native Windows safety guarantees."""

from types import SimpleNamespace

import pytest

from mutaui.services import conflict_resolver as resolver
from mutaui.services import manual_resolution_windows as candidate
from mutaui.services.conflict_recovery_windows import _deduplicate_preparation_records


def test_windows_candidate_rejects_disabled_writes_before_touching_the_plan(tmp_path, monkeypatch):
    monkeypatch.setattr(resolver, "MANUAL_RESOLUTION_ENABLED", False)
    with pytest.raises(resolver.ConflictResolutionError, match="only for two local endpoints"):
        candidate.install_paused_windows_plan(
            None,
            None,
            tmp_path / "journal",
            consent=True,
            typed_confirmation="",
            expected_session_fingerprint="",
        )
    assert list(tmp_path.iterdir()) == []


def test_windows_candidate_never_runs_on_an_unsupported_platform(tmp_path, monkeypatch):
    monkeypatch.setattr(resolver, "MANUAL_RESOLUTION_ENABLED", True)
    monkeypatch.setattr(candidate, "sys", SimpleNamespace(platform="unsupported"))
    with pytest.raises(resolver.ConflictResolutionError, match="exact Windows conflict plan"):
        candidate.install_paused_windows_plan(
            None,
            None,
            tmp_path / "journal",
            consent=True,
            typed_confirmation="",
            expected_session_fingerprint="",
        )
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("created", [True, False])
def test_backup_creation_contract_requires_new_private_directory_before_flush(
    tmp_path, monkeypatch, created
):
    destination = tmp_path / "backup"
    marker = destination / "existing-data"
    if not created:
        destination.mkdir()
        marker.write_bytes(b"preserve existing backup")
    calls = []

    def create(path):
        calls.append(("create_private", path))
        if created:
            path.mkdir()
        return created

    monkeypatch.setattr(candidate, "_create_private_journal_directory", create)
    monkeypatch.setattr(
        candidate, "_flush_windows_directory", lambda path: calls.append(("flush", path))
    )
    if created:
        candidate._create_windows_backup_directory(destination)
        assert calls == [("create_private", destination), ("flush", tmp_path)]
    else:
        with pytest.raises(resolver.ConflictResolutionError, match="already exists"):
            candidate._create_windows_backup_directory(destination)
        assert calls == [("create_private", destination)]
        assert marker.read_bytes() == b"preserve existing backup"
    assert destination.is_dir()


def test_preparation_deduplication_preserves_interrupted_and_independent_operations():
    # The inputs are already schema-validated by the native reader. Only the
    # operation-key and prepared/installed distinction are under test here.
    prepared = {
        "session": "exact-session",
        "target": "target",
        "native_digest": "native-conflict",
        "proposal_device": "0",
        "proposal_inode": "0",
    }
    installed = {**prepared, "proposal_device": "1", "proposal_inode": "2"}
    another_installed = {**installed, "proposal_inode": "3"}
    interrupted = {**prepared, "session": "another-session"}
    changed_conflict = {**prepared, "native_digest": "new-native-conflict"}
    records = {
        "prepared": prepared,
        "installed": installed,
        "second-installed": another_installed,
        "interrupted": interrupted,
        "changed-conflict": changed_conflict,
    }
    assert _deduplicate_preparation_records(records) == {
        "installed": installed,
        "second-installed": another_installed,
        "interrupted": interrupted,
        "changed-conflict": changed_conflict,
    }
    assert records["prepared"] is prepared
    assert _deduplicate_preparation_records({"prepared": prepared}) == {"prepared": prepared}
