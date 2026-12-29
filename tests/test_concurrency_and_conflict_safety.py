"""Regression tests for Batch 2E: Concurrency, SSH, Conflict Safety & Privacy (M32-M39)."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit

from mutaui.projects.project_actions import (
    ProjectActionError,
    ProjectActionReceipt,
    execute_project_action,
)
from mutaui.services.audit_retention import (
    AuditRetentionError,
    audit_file_status,
    rotate_audit_file,
    safe_append_audit_record,
)
from mutaui.services.conflict_resolver import (
    ManualResolutionReceipt,
)
from mutaui.services.session_provenance import (
    ProvenanceStoreError,
    SessionProvenanceStore,
)
from mutaui.ui.controllers.diagnostics_controller import DiagnosticsMixin
from mutaui.ui.global_config_editor import show_config_compare_dialog
from tests.test_project_actions import approved_action_arguments


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


# ============================================================================
# M32: Session Provenance Store Capacity & User Management
# ============================================================================


def test_session_provenance_capacity(tmp_path: Path) -> None:
    store_file = tmp_path / "session-provenance.json"
    store = SessionProvenanceStore(store_file)

    cap_empty = store.capacity()
    assert cap_empty.record_count == 0
    assert not cap_empty.is_near_limit
    assert not cap_empty.is_full

    store.record("session-1", ["sync", "create", "C:/a", "C:/b"])
    cap_one = store.capacity()
    assert cap_one.record_count == 1
    assert cap_one.file_bytes > 0


def test_session_provenance_archive_inactive(tmp_path: Path) -> None:
    store_file = tmp_path / "session-provenance.json"
    archive_file = tmp_path / "archive.json"
    store = SessionProvenanceStore(store_file)

    store.record("active-1", ["sync", "create", "C:/a", "C:/b"])
    store.record("inactive-2", ["sync", "create", "C:/c", "C:/d"])
    store.record("inactive-3", ["forward", "create", "tcp:127.0.0.1:8080", "tcp:remote:8080"])

    # Active session set: only "active-1"
    archived_count, remaining_count = store.archive_inactive_records(
        {"active-1"}, archive_path=archive_file
    )
    assert archived_count == 2
    assert remaining_count == 1

    # Active session provenance is intact
    prov = store.get("active-1")
    assert prov is not None
    assert prov.session_identifier == "active-1"
    assert store.get("inactive-2") is None

    # Archive file contains valid JSON with archived records
    archive_payload = json.loads(archive_file.read_text(encoding="utf-8"))
    assert set(archive_payload["records"].keys()) == {"inactive-2", "inactive-3"}


def test_session_provenance_full_store_raises_clear_error(tmp_path: Path) -> None:
    store_file = tmp_path / "session-provenance.json"
    store = SessionProvenanceStore(store_file)

    with patch("mutaui.services.session_provenance.MAX_RECORDS", 2):
        store.record("s1", ["sync", "create", "C:/a", "C:/b"])
        store.record("s2", ["sync", "create", "C:/c", "C:/d"])
        with pytest.raises(ProvenanceStoreError) as exc_info:
            store.record("s3", ["sync", "create", "C:/e", "C:/f"])
        assert "Archive inactive records" in str(exc_info.value)


# ============================================================================
# M33: Config Editor Concurrency, Comparison with Draft
# ============================================================================


def test_global_config_compare_dialog(qapp: QApplication) -> None:
    external_text = "sync:\n  mode: two-way-safe"
    draft_text = "sync:\n  mode: one-way-replica"
    lines: list[str] = []

    def read_diff(dialog: QDialog) -> None:
        lines.extend(dialog.findChild(QPlainTextEdit).toPlainText().splitlines())

    with patch.object(QDialog, "exec", read_diff):
        show_config_compare_dialog(None, external_text, draft_text)
    assert "-  mode: two-way-safe" in lines
    assert "+  mode: one-way-replica" in lines
    assert sum(line.startswith("\\ ") for line in lines) == 2


# ============================================================================
# M34 & M35: Project Actions Background Timeout & Verification Truthfulness
# ============================================================================


def test_project_actions_timeout_uncertain_outcome(tmp_path: Path) -> None:
    from mutaui.projects.native_project import load_native_project
    from mutaui.projects.project_actions import plan_project_action

    project = tmp_path / "mutagen.yml"
    project.write_text("sync:\n  test:\n    alpha: ./alpha\n    beta: ./beta\n", encoding="utf-8")
    plan = plan_project_action(load_native_project(project), "start")
    audit_file = tmp_path / "project.audit.jsonl"

    class TimeoutExecutor:
        def run(self, argv: list[str] | tuple[str, ...], **kwargs: object) -> MagicMock:
            if argv[0] == "project" and argv[1] == "start" and argv[2] == "--help":
                return MagicMock(stdout="", stderr="", exit_code=0)
            raise TimeoutError("Execution timed out after 120s")

    with pytest.raises(ProjectActionError, match="status is uncertain"):
        execute_project_action(
            plan,
            TimeoutExecutor(),
            consent=True,
            shell_consent=False,
            audit_path=audit_file,
            **approved_action_arguments(plan),
        )

    # Audit phase must record timeout-uncertain
    audit_content = audit_file.read_text(encoding="utf-8")
    assert "timeout-uncertain" in audit_content


def test_project_action_receipt_unverified_on_postcheck_error() -> None:
    mock_action = MagicMock(stdout="Started 1 session")
    receipt = ProjectActionReceipt(
        plan=MagicMock(),
        action_result=mock_action,
        postcheck_result=None,
        postcheck_error="Could not connect to daemon",
    )
    assert receipt.postcheck_error == "Could not connect to daemon"
    assert receipt.postcheck_result is None


# ============================================================================
# M36 & M37: Remote Inspection Cleanup & Conflict Resolution Recovery Guide
# ============================================================================


def test_manual_resolution_receipt_recovery_guide(tmp_path: Path) -> None:
    backup_dir = tmp_path / "mutaui-conflict-1234"
    backup_dir.mkdir()
    receipt = ManualResolutionReceipt(
        backup_directory=backup_dir,
        resolved_side=None,
        verified=False,
        rollback_attempted=True,
        recovery_uncertain=True,
        message="Restore failed",
    )
    guide = receipt.recovery_instructions
    assert "mutaui-conflict-1234" in guide
    assert "alpha.backup" in guide
    assert "beta.backup" in guide
    assert "Keep the affected sync paused" in guide
    assert "may be incomplete" in guide
    assert "Compare current files" in guide


def test_manual_resolution_receipt_recovery_guide_no_backups() -> None:
    receipt = ManualResolutionReceipt(
        backup_directory=None,
        resolved_side=None,
        verified=False,
        rollback_attempted=False,
        recovery_uncertain=False,
        message="Preflight cancelled",
    )
    assert "original files were not changed" in receipt.recovery_instructions


# ============================================================================
# M38: Safe Diagnostics Sharing Default
# ============================================================================


class DummyDiagnosticsHost(DiagnosticsMixin):
    def __init__(self) -> None:
        self.logs: list[str] = []
        self.snapshot = MagicMock(
            binary="C:/Users/SecretUser/AppData/Local/mutagen.exe",
            version="Mutagen version 0.17.4",
            daemon=True,
            sync=[
                {
                    "identifier": "private-session",
                    "name": "private-project",
                    "alpha": {"path": "C:/Users/SecretUser/repo", "connected": True},
                    "beta": {
                        "host": "private.ssh.internal",
                        "path": "/secret/path",
                        "user": "private-user",
                        "connected": False,
                    },
                    "status": 6,
                    "conflicts": [],
                }
            ],
            forward=[],
            processes=2,
            cpu=1.5,
            memory=1024 * 1024 * 50,
            registration="registered",
            sessions_stale=False,
            error="Failed to connect to user@private.ssh.internal",
        )
        self.diag_summary = MagicMock()
        self.diag_summary.text.return_value = (
            "Mutagen: C:/Users/SecretUser/AppData/Local/mutagen.exe\nVersion: 0.17.4"
        )
        self.diagnostics_view = MagicMock()
        self.diagnostics_view.toPlainText.return_value = (
            "Session: private-project -> user@private.ssh.internal:secret/path"
        )

    def add_log(self, msg: str) -> None:
        self.logs.append(msg)


def test_copy_diagnostics_defaults_to_safe(qapp: QApplication) -> None:
    host = DummyDiagnosticsHost()
    host.snapshot.resource_observed_at = None
    host.application_version = "9.8.0-adam-laptop"
    host.snapshot.version = "Mutagen version 0.18.1-alice"
    host.snapshot.registration = "alice-private"
    host.copy_diagnostics(safe=True)

    clipboard_text = QApplication.clipboard().text()
    clipboard_lines = clipboard_text.splitlines()
    assert "=== MutaUI Safe Diagnostic Summary (Sanitized) ===" in clipboard_lines
    assert "Application version: 9.8.0" in clipboard_lines
    assert "Mutagen version: unknown (binary path redacted)" in clipboard_lines
    assert "Daemon status: unverified (registration: unknown)" in clipboard_lines
    assert (
        "System resource usage: unknown processes | CPU: unknown | RAM: unknown" in clipboard_lines
    )
    assert "adam-laptop" not in clipboard_text
    assert "alice" not in clipboard_text
    assert "SecretUser" not in clipboard_text
    assert "private.ssh.internal" not in clipboard_text
    assert "private-project" not in clipboard_text
    assert "REDACTED FOR SAFE SHARING" in clipboard_text
    assert any("Safe diagnostics summary copied" in log for log in host.logs)


@pytest.mark.parametrize(
    ("language", "processes", "expected"),
    [
        ("en", 2, "System resource usage: 2 processes | CPU: 1.5 % | RAM: 50.0 MB"),
        ("en", 1, "System resource usage: 1 process | CPU: 1.5 % | RAM: 50.0 MB"),
        ("cs", 1, "Využití prostředků: počet procesů: 1 | CPU: 1.5 % | RAM: 50.0 MB"),
    ],
)
def test_copy_safe_diagnostics_includes_measured_resource_metrics(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
    language: str,
    processes: int,
    expected: str,
) -> None:
    monkeypatch.setattr(
        "mutaui.ui.controllers.diagnostics_controller.active_language", lambda: language
    )
    host = DummyDiagnosticsHost()
    host.client = SimpleNamespace(binary=host.snapshot.binary)
    host._last_snapshot_received_monotonic = time.monotonic()
    host.snapshot.daemon_state = "running"
    host.snapshot.command_durations = {"sync list": 0.1, "forward list": 0.1}
    host.snapshot.sync_status = "fresh"
    host.snapshot.forward_status = "fresh"
    host.snapshot.sync_observed_at = datetime.now().astimezone()
    host.snapshot.forward_observed_at = datetime.now().astimezone()
    host.snapshot.resource_observed_at = datetime.now().astimezone()
    host.snapshot.processes = processes

    host.copy_diagnostics(safe=True)

    clipboard_lines = QApplication.clipboard().text().splitlines()
    assert expected in clipboard_lines


def test_copy_safe_diagnostics_localizes_czech_summary(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "mutaui.ui.controllers.diagnostics_controller.active_language", lambda: "cs"
    )
    host = DummyDiagnosticsHost()
    host.application_version = "9.8.0-private-build"
    host.snapshot.version = "Mutagen version 0.18.1-private-build"
    host.snapshot.registration = "unsupported"
    host.snapshot.resource_observed_at = None

    host.copy_diagnostics(safe=True)

    clipboard = QApplication.clipboard().text()
    assert "=== Bezpečný diagnostický souhrn MutaUI ===" in clipboard
    assert "Verze aplikace: 9.8.0" in clipboard
    assert "Verze Mutagenu: nezjištěna (cesta ke spustitelnému souboru je skrytá)" in clipboard
    assert "Stav služby: neověřen" in clipboard
    assert "Využití prostředků: počet procesů neznámý | CPU: neznámé | RAM: neznámá" in clipboard
    assert "Synchronizace: neznámý · Přesměrování: neznámý" in clipboard
    assert "[SKRYTO PRO BEZPEČNÉ SDÍLENÍ]" in clipboard
    for private in ("private-build", "0.18.1", "private-project", "private.ssh.internal"):
        assert private not in clipboard


def test_copy_safe_diagnostics_rejects_untrusted_resource_values(qapp: QApplication) -> None:
    host = DummyDiagnosticsHost()
    host.snapshot.resource_observed_at = datetime.now().astimezone()
    host.snapshot.processes = "private-user"
    host.snapshot.cpu = "private.ssh.internal"
    host.snapshot.memory = r"C:\Users\SecretUser"

    host.copy_diagnostics(safe=True)

    clipboard_text = QApplication.clipboard().text()
    assert (
        "System resource usage: unknown processes | CPU: unknown | RAM: unknown" in clipboard_text
    )
    for secret in ("private-user", "private.ssh.internal", "SecretUser"):
        assert secret not in clipboard_text


def test_copy_full_diagnostics_requires_consent(qapp: QApplication) -> None:
    host = DummyDiagnosticsHost()

    # User declines consent
    with patch("PySide6.QtWidgets.QMessageBox.question", return_value=0):
        host.copy_full_diagnostics()
        assert not any("Full raw diagnostics copied" in log for log in host.logs)


# ============================================================================
# M39: Operational Audit Retention and Rotation
# ============================================================================


def test_safe_append_audit_record_and_rotation(tmp_path: Path) -> None:
    audit_file = tmp_path / "test.audit.jsonl"

    # Symlink check
    symlink_file = tmp_path / "symlink.audit.jsonl"
    target_file = tmp_path / "target.jsonl"
    target_file.touch()
    try:
        symlink_file.symlink_to(target_file)
        with pytest.raises(AuditRetentionError):
            safe_append_audit_record(symlink_file, {"event": "test"})
    except (OSError, NotImplementedError):
        pass  # Windows unprivileged symlink fallback

    # Normal append with small max_bytes to force rotation
    record = {"event": "audit_event_1", "data": "x" * 350}
    safe_append_audit_record(audit_file, record, max_bytes=300, max_backups=2)
    assert audit_file.exists()

    status1 = audit_file_status(audit_file)
    assert status1["records"] == 1
    assert status1["backups"] == 0

    # Write second record exceeding 300 bytes to trigger rotation
    safe_append_audit_record(audit_file, record, max_bytes=300, max_backups=2)
    status2 = audit_file_status(audit_file)
    assert status2["backups"] == 1
    assert (tmp_path / "test.audit.jsonl.1").exists()


def test_audit_short_write_fails_closed(tmp_path: Path, monkeypatch) -> None:
    import mutaui.services.audit_retention as audit_retention

    original_write = audit_retention.os.write

    def short_write(descriptor, payload):
        return original_write(descriptor, payload[:1])

    monkeypatch.setattr(audit_retention.os, "write", short_write)
    with pytest.raises(AuditRetentionError, match="incomplete"):
        safe_append_audit_record(tmp_path / "audit.jsonl", {"event": "prepared"})


def test_audit_refuses_append_after_interrupted_record(tmp_path: Path) -> None:
    audit_file = tmp_path / "audit.jsonl"
    audit_file.write_bytes(b'{"event":"interrupted"')

    with pytest.raises(AuditRetentionError, match="incomplete"):
        safe_append_audit_record(audit_file, {"event": "next"})

    assert audit_file.read_bytes() == b'{"event":"interrupted"'


def test_audit_does_not_rotate_an_incomplete_record(tmp_path: Path) -> None:
    audit_file = tmp_path / "audit.jsonl"
    audit_file.write_bytes(b'{"event":"interrupted"')

    with pytest.raises(AuditRetentionError, match="incomplete"):
        safe_append_audit_record(audit_file, {"event": "next"}, max_bytes=1)

    assert audit_file.read_bytes() == b'{"event":"interrupted"'
    assert not audit_file.with_name("audit.jsonl.1").exists()


def test_audit_refuses_replaced_file_before_append(tmp_path: Path, monkeypatch) -> None:
    audit_file = tmp_path / "audit.jsonl"
    original = tmp_path / "original.jsonl"
    rival = tmp_path / "rival.jsonl"
    audit_file.write_bytes(b'{"event":"original"}\n')
    rival.write_bytes(b'{"event":"rival"}\n')
    real_open = os.open

    def swap_then_open(path, flags, *args, **kwargs):
        if Path(path) == audit_file and flags & os.O_WRONLY:
            audit_file.rename(original)
            rival.replace(audit_file)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", swap_then_open)
    with pytest.raises(AuditRetentionError, match="changed"):
        safe_append_audit_record(audit_file, {"event": "next"})
    assert audit_file.read_bytes() == b'{"event":"rival"}\n'
    assert original.read_bytes() == b'{"event":"original"}\n'


@pytest.mark.skipif(os.name == "nt", reason="POSIX no-follow audit open")
@pytest.mark.parametrize("swap_at", ["read", "append"])
def test_audit_refuses_symlink_swapped_before_open(tmp_path: Path, monkeypatch, swap_at) -> None:
    audit_file = tmp_path / "audit.jsonl"
    original = tmp_path / "original.jsonl"
    outside = tmp_path / "outside.jsonl"
    audit_file.write_bytes(b'{"event":"original"}\n')
    outside.write_bytes(b'{"event":"outside"}\n')
    real_open = os.open
    open_count = 0

    def swap_then_open(path, flags, *args, **kwargs):
        nonlocal open_count
        if Path(path) == audit_file:
            open_count += 1
            if open_count == (1 if swap_at == "read" else 2):
                audit_file.rename(original)
                audit_file.symlink_to(outside)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", swap_then_open)
    with pytest.raises(OSError):
        safe_append_audit_record(audit_file, {"event": "next"})
    assert outside.read_bytes() == b'{"event":"outside"}\n'
    assert original.read_bytes() == b'{"event":"original"}\n'


def test_rotate_audit_file_bounded(tmp_path: Path) -> None:
    base = tmp_path / "op.audit.jsonl"
    base.write_text("base\n", encoding="utf-8")
    (tmp_path / "op.audit.jsonl.1").write_text("bak1\n", encoding="utf-8")
    (tmp_path / "op.audit.jsonl.2").write_text("bak2\n", encoding="utf-8")

    rotate_audit_file(base, max_backups=2)
    assert not base.exists()
    assert (tmp_path / "op.audit.jsonl.1").read_text(encoding="utf-8") == "base\n"
    assert (tmp_path / "op.audit.jsonl.2").read_text(encoding="utf-8") == "bak1\n"
