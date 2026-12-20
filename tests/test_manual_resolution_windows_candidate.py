import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.services.action_planner import ActionPlanner
from mutaui.services.conflict_inspector import ConflictRecord
from mutaui.services.conflict_recovery_journal import (
    RecoveryJournalError,
    list_recovery_records,
    restore_journaled_original,
)
from mutaui.services.conflict_resolver import (
    manual_resolution_fingerprint,
    prepare_manual_resolution,
)
from mutaui.services.conflict_session_guard import PausedConflictError

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows NTFS candidate")


def test_candidate_rejects_disabled_manual_writes(tmp_path, monkeypatch):
    monkeypatch.setattr("mutaui.services.conflict_resolver.MANUAL_RESOLUTION_ENABLED", False)
    from mutaui.services.conflict_resolver import ConflictResolutionError
    from mutaui.services.manual_resolution_windows import install_paused_windows_plan

    with pytest.raises(ConflictResolutionError, match="only for two local endpoints"):
        install_paused_windows_plan(
            None,
            None,
            tmp_path / "journal",
            consent=True,
            typed_confirmation="",  # type: ignore[arg-type]
            expected_session_fingerprint="",
        )
    assert not (tmp_path / "journal").exists()


def test_candidate_backup_directory_has_private_owner_and_refuses_collision(tmp_path):
    from mutaui.services.conflict_recovery_windows import require_private_journal_directory
    from mutaui.services.conflict_resolver import ConflictResolutionError
    from mutaui.services.manual_resolution_windows import _create_windows_backup_directory

    backup = tmp_path / "backup"
    _create_windows_backup_directory(backup)
    # This verifies actual TokenUser ownership/DACL, including elevated Windows
    # runners whose ordinary mkdir may default to the Administrators owner.
    with require_private_journal_directory(backup):
        marker = backup / "existing-data"
        marker.write_bytes(b"preserve existing backup")
        before = backup.stat()
        with pytest.raises(ConflictResolutionError, match="already exists"):
            _create_windows_backup_directory(backup)
        after = backup.stat()
        assert (before.st_dev, before.st_ino) == (after.st_dev, after.st_ino)
        assert marker.read_bytes() == b"preserve existing backup"


@pytest.mark.parametrize(
    "scenario",
    [
        "success",
        "winner_changed",
        "loser_changed",
        "proposal_interrupted",
        "resumed_before_proposal",
        "resumed_before_install",
        "observer_before_proposal",
        "observer_before_install",
    ],
)
def test_candidate_backs_up_both_sides_and_leaves_exact_session_paused(
    tmp_path, monkeypatch, scenario
):
    import mutaui.services.conflict_resolver as resolver
    import mutaui.services.manual_resolution_windows as candidate
    from mutaui.services.manual_resolution_windows import install_paused_windows_plan

    monkeypatch.setattr(resolver, "MANUAL_RESOLUTION_ENABLED", True)
    alpha, beta, backups = (tmp_path / name for name in ("alpha", "beta", "backups"))
    for path in (alpha, beta, backups):
        path.mkdir()
    (alpha / "item.txt").write_bytes(b"winner")
    (beta / "item.txt").write_bytes(b"loser")
    conflict = ConflictRecord("sync-exact", "test", "item.txt", (), (), native_digest="native-1")
    fingerprint = manual_resolution_fingerprint(
        conflict, alpha_root=str(alpha), beta_root=str(beta), native_digest="native-1"
    )
    plan = prepare_manual_resolution(
        ActionPlanner(now=lambda: 1.0),
        conflict,
        alpha_root=str(alpha),
        beta_root=str(beta),
        winner="alpha",
        backup_parent=backups,
        native_digest="native-1",
        current_fingerprint=fingerprint,
        typed_confirmation="APPLY sync-exact",
    )

    class Client:
        def __init__(self):
            self.row = {
                "identifier": "sync-exact",
                "paused": False,
                "alpha": {"protocol": 0, "path": str(alpha)},
                "beta": {"protocol": 0, "path": str(beta)},
                "conflicts": [{"root": "item.txt", "digest": "native-1"}],
            }
            self.actions = []
            self.observers = []

        def list_sessions_checked(self, _area):
            return SimpleNamespace(incomplete=False, sessions=[dict(self.row), *self.observers])

        def session_preflight_fingerprint(self, rows):
            return repr(rows)

        def execute(self, area, action, identifier, **_kwargs):
            self.actions.append((area, action, identifier))
            self.row["paused"] = True
            if scenario == "winner_changed":
                (alpha / "item.txt").write_bytes(b"newer winner")

    client = Client()

    def add_observer():
        client.observers.append(
            {
                "identifier": "sync-other",
                "paused": False,
                "alpha": {"protocol": 0, "path": str(alpha)},
                "beta": {"protocol": 0, "path": str(beta)},
            }
        )

    if scenario in {"resumed_before_proposal", "observer_before_proposal"}:
        original_create = candidate.create_windows_recovery_record

        def resume_after_record(*args):
            name = original_create(*args)
            if scenario.startswith("resumed_"):
                client.row["paused"] = False
            else:
                add_observer()
            return name

        monkeypatch.setattr(candidate, "create_windows_recovery_record", resume_after_record)
    if scenario in {"resumed_before_install", "observer_before_install"}:
        original_flush = candidate._flush_windows_directory

        def resume_after_proposal(path):
            original_flush(path)
            if path.parent == backups and list(path.glob(".mutaui-*.tmp")):
                if scenario.startswith("resumed_"):
                    client.row["paused"] = False
                else:
                    add_observer()

        monkeypatch.setattr(candidate, "_flush_windows_directory", resume_after_proposal)
    if scenario == "loser_changed":
        original_install = candidate.install_windows_conflict

        def change_before_install(*args, **kwargs):
            (beta / "item.txt").write_bytes(b"newer loser")
            return original_install(*args, **kwargs)

        monkeypatch.setattr(candidate, "install_windows_conflict", change_before_install)
    if scenario == "proposal_interrupted":
        original_open = candidate._open_windows_record

        def interrupt_after_create(path, *, write):
            descriptor = original_open(path, write=write)
            if path.suffix == ".tmp":
                if os.environ.get("MUTAUI_TEST_CRASH_AFTER_PROPOSAL_CREATE") == "1":
                    os._exit(23)
                os.close(descriptor)
                raise OSError("simulated interruption after proposal creation")
            return descriptor

        monkeypatch.setattr(candidate, "_open_windows_record", interrupt_after_create)
    args = {
        "consent": True,
        "typed_confirmation": "APPLY sync-exact",
        "expected_session_fingerprint": client.session_preflight_fingerprint([client.row]),
    }
    if scenario != "success":
        with pytest.raises(PausedConflictError):
            install_paused_windows_plan(plan, client, tmp_path / "journal", **args)
        assert client.actions == [("sync", "pause", "sync-exact")]
        assert client.row["paused"] is (not scenario.startswith("resumed_"))
        if scenario.startswith("observer_"):
            # An unrelated failure before the injected observer is not evidence
            # that the install checks for a newly competing session.
            assert [row["identifier"] for row in client.observers] == ["sync-other"]
        assert (alpha / "item.txt").read_bytes() == (
            b"newer winner" if scenario == "winner_changed" else b"winner"
        )
        assert (beta / "item.txt").read_bytes() == (
            b"newer loser" if scenario == "loser_changed" else b"loser"
        )
        if scenario == "proposal_interrupted":
            backup = next(backups.iterdir())
            manifest = json.loads((backup / "manifest.json").read_text())
            assert manifest["target"] == str(beta / "item.txt")
            assert manifest["quarantine"] == str(backup / "original")
            assert Path(manifest["proposal"]).is_file()
        return
    result = install_paused_windows_plan(plan, client, tmp_path / "journal", **args)
    assert client.actions == [("sync", "pause", "sync-exact")]
    assert client.row["paused"] is True
    assert (alpha / "item.txt").read_bytes() == b"winner"
    assert (beta / "item.txt").read_bytes() == b"winner"
    assert (result.backup_directory / "alpha.backup").read_bytes() == b"winner"
    assert (result.backup_directory / "beta.backup").read_bytes() == b"loser"
    assert result.quarantine.read_bytes() == b"loser"
    records = list_recovery_records(tmp_path / "journal")
    assert set(records) == {result.journal_name}
    assert Path(records[result.journal_name]["proposal"]).parent == result.backup_directory
    assert len(list((tmp_path / "journal").glob("*.json"))) == 2


def test_candidate_process_exit_after_proposal_creation_retains_manifest(tmp_path):
    child_dir = tmp_path / "child"
    env = {**os.environ, "MUTAUI_TEST_CRASH_AFTER_PROPOSAL_CREATE": "1"}
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/test_manual_resolution_windows_candidate.py::"
            "test_candidate_backs_up_both_sides_and_leaves_exact_session_paused[proposal_interrupted]",
            "--basetemp",
            str(child_dir),
            "-q",
        ],
        env=env,
        check=False,
        timeout=30,
        capture_output=True,
    )
    assert result.returncode == 23, result.stderr
    manifest_path = next(child_dir.glob("*/backups/*/manifest.json"))
    manifest = json.loads(manifest_path.read_text())
    assert Path(manifest["proposal"]).parent == manifest_path.parent
    assert Path(manifest["proposal"]).is_file()
    assert Path(manifest["target"]).read_bytes() == b"loser"
    assert not Path(manifest["quarantine"]).exists()
    assert (manifest_path.parent / "alpha.backup").read_bytes() == b"winner"
    assert (manifest_path.parent / "beta.backup").read_bytes() == b"loser"
    journal = manifest_path.parents[2] / "journal"
    records = list_recovery_records(journal)
    assert len(records) == 1
    name, prepared = next(iter(records.items()))
    assert prepared["proposal"] == manifest["proposal"]
    assert prepared["proposal_device"] == prepared["proposal_inode"] == "0"
    with pytest.raises(RecoveryJournalError, match="preparation record"):
        restore_journaled_original(journal, name)
    assert Path(manifest["target"]).read_bytes() == b"loser"
