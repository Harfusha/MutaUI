"""Unit tests for the interactive TroubleshooterDialog."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

from mutaui.adapters.mutagen_snapshot import from_session_dict
from mutaui.domain.models import DiagnosticIssue, SessionSnapshot
from mutaui.services.session_doctor import (
    SessionDoctorReport,
    get_diagnostic_remedy,
)
from mutaui.ui.troubleshooter_dialog import TroubleshooterDialog


def _dummy_session(
    identifier: str = "sess-1",
    name: str = "web-sync",
    state: str = "Watching",
    last_error: str = "",
) -> SessionSnapshot:
    raw: dict[str, Any] = {
        "identifier": identifier,
        "name": name,
        "status": 0 if state == "Disconnected" else 7,
        "lastError": last_error,
        "alpha": {"path": "C:\\repo", "connected": True},
        "beta": {"path": "/var/www", "host": "devbox", "connected": state != "Disconnected"},
    }
    return from_session_dict(
        "sync",
        raw,
        measured_at=datetime.now(UTC),
    )


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_troubleshooter_dialog_empty_sessions() -> None:
    _app()
    dialog = TroubleshooterDialog(sessions=(), report=None)

    assert dialog.session_combo.count() == 1
    combo_text = dialog.session_combo.itemText(0).casefold()
    assert any(
        text in combo_text for text in ("no sessions", "žádné relace", "unverified", "neověřen")
    )
    dialog.close()


@pytest.mark.parametrize(
    ("authoritative", "language", "expected", "expected_combo"),
    [
        (False, "en", "Could not verify the session list", "Session list unverified"),
        (True, "en", "No sessions found", "No sessions"),
        (False, "cs", "Seznam relací se nepodařilo ověřit", "Neověřený seznam relací"),
        (True, "cs", "Nebyly nalezeny žádné relace", "Žádné relace"),
    ],
)
def test_empty_state_distinguishes_unverified_from_confirmed_empty(
    monkeypatch: Any, authoritative: bool, language: str, expected: str, expected_combo: str
) -> None:
    _app()
    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.active_language", lambda: language)
    report = SessionDoctorReport(
        issues=(),
        authoritative=authoritative,
        generated_at=datetime.now(UTC),
        session_count=0,
        stale_kinds=(),
    )
    dialog = TroubleshooterDialog(sessions=(), report=report)
    try:
        labels = [widget.text() for widget in dialog.findChildren(QLabel)]
        assert expected in labels
        assert dialog.session_combo.itemText(0) == expected_combo
        has_refresh_hint = any(
            "Refresh status" in text or "Obnovte stav" in text for text in labels
        )
        assert has_refresh_hint is not authoritative
    finally:
        dialog.close()


def test_troubleshooter_dialog_healthy_session() -> None:
    _app()
    session = _dummy_session(identifier="healthy-1", name="Healthy Sync", state="Watching")
    report = SessionDoctorReport(
        issues=(),
        authoritative=True,
        generated_at=datetime.now(UTC),
        session_count=1,
        stale_kinds=(),
    )

    dialog = TroubleshooterDialog(sessions=[session], report=report)

    assert dialog.session_combo.count() == 1
    assert "Healthy Sync" in dialog.session_combo.itemText(0)
    assert "🟢" in dialog.session_combo.itemText(0)
    assert "Current:" in dialog.session_combo.itemText(0)
    dialog.close()


@pytest.mark.parametrize(
    ("language", "kind", "expected"),
    [
        ("en", "error", "Error"),
        ("en", "warning", "Warning"),
        ("en", "current", "Current"),
        ("en", "unknown", "Unverified"),
        ("cs", "error", "Chyba"),
        ("cs", "warning", "Varování"),
        ("cs", "current", "Aktuální"),
        ("cs", "unknown", "Neověřeno"),
    ],
)
def test_session_selector_labels_health_without_color(
    monkeypatch: Any, language: str, kind: str, expected: str
) -> None:
    _app()
    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.active_language", lambda: language)
    session = _dummy_session()
    if kind == "error":
        session = replace(session, state="halted")
    if kind == "warning":
        session = replace(session, conflicts=("path",))
    report = (
        None
        if kind == "unknown"
        else SessionDoctorReport(
            issues=(),
            authoritative=True,
            generated_at=datetime.now(UTC),
            session_count=1,
            stale_kinds=(),
        )
    )

    dialog = TroubleshooterDialog(sessions=[session], report=report)

    assert expected in dialog.session_combo.itemText(0)
    dialog.close()


def test_troubleshooter_dialog_with_detected_issues() -> None:
    _app()
    session = _dummy_session(
        identifier="locked-1",
        name="Locked Project",
        state="Halted",
        last_error="open C:\\repo\\index.lock: The process cannot access the file because it is being used by another process.",
    )
    issue = DiagnosticIssue(
        code="file_locked",
        severity="error",
        confidence=0.98,
        evidence=(),
        cause="A file is locked by another running program or process.",
        explanation="A file is locked by another running program or process.",
        suggested_actions=("Close the program locking the file.",),
        can_auto_fix=False,
        source_version="0.18.1",
        certainty="confirmed",
        technical_detail="open C:\\repo\\index.lock: The process cannot access the file because it is being used by another process.",
        article_url="https://mutagen.io/documentation/synchronization/",
        session_identifier="locked-1",
        observed_at=datetime.now(UTC),
    )
    report = SessionDoctorReport(
        issues=(issue,),
        authoritative=True,
        generated_at=datetime.now(UTC),
        session_count=1,
        stale_kinds=(),
    )

    dialog = TroubleshooterDialog(sessions=[session], report=report, selected_identifier="locked-1")

    assert "🔴" in dialog.session_combo.itemText(0)
    assert dialog.session_combo.currentData() == "locked-1"
    dialog.close()


def test_troubleshooter_dialog_ssh_host_key_changed_command() -> None:
    _app()
    session = _dummy_session(
        identifier="ssh-1",
        name="Remote Box",
        state="Disconnected",
        last_error="ssh: connect to host dev.server.com: Host key verification failed",
    )
    issue = DiagnosticIssue(
        code="ssh_host_key_changed",
        severity="error",
        confidence=0.98,
        evidence=(),
        cause="SSH host key verification failed because the remote host key has changed.",
        explanation="SSH host key verification failed because the remote host key has changed.",
        suggested_actions=("Verify host and update known_hosts.",),
        can_auto_fix=False,
        source_version="0.18.1",
        certainty="confirmed",
        technical_detail="ssh: connect to host dev.server.com: Host key verification failed",
        article_url="https://mutagen.io/documentation/synchronization/",
        session_identifier="ssh-1",
        observed_at=datetime.now(UTC),
    )
    report = SessionDoctorReport(
        issues=(issue,),
        authoritative=True,
        generated_at=datetime.now(UTC),
        session_count=1,
        stale_kinds=(),
    )

    dialog = TroubleshooterDialog(sessions=[session], report=report)

    remedy = get_diagnostic_remedy(
        "ssh_host_key_changed",
        language="en",
        detail="ssh: connect to host dev.server.com: Host key verification failed",
    )
    assert "dev.server.com" in remedy.quick_command
    assert "ssh-keygen -R dev.server.com" in dialog._generate_diagnostic_summary()
    report_text = dialog._generate_diagnostic_report("markdown")
    assert "ssh-keygen -R dev.server.com" in report_text
    assert "ssh-keygen -R dev.server.com" in dialog._generate_diagnostic_report("json")

    dialog._czech = True
    report_text = dialog._generate_diagnostic_report("markdown")
    assert "# Diagnostická zpráva MutaUI" in report_text
    assert "**Vysvětlení**:" in report_text
    dialog.close()


def test_troubleshooter_dialog_actions(monkeypatch: Any) -> None:
    _app()
    monkeypatch.setattr(
        "mutaui.ui.troubleshooter_dialog.QMessageBox.question",
        lambda *_args: QMessageBox.StandardButton.Yes,
    )
    refreshed = []
    opened_settings = []

    session = _dummy_session(identifier="act-1", name="Action Test", state="Error")
    dialog = TroubleshooterDialog(
        sessions=[session],
        report=None,
        on_refresh=lambda: refreshed.append(True),
        on_open_settings=lambda sid: opened_settings.append(sid),
    )

    # Test copy diagnostics
    dialog._copy_diagnostic_summary()
    clipboard_text = QApplication.clipboard().text()
    assert "Action Test" in clipboard_text

    # Test refresh callback
    dialog.refresh_btn.click()
    assert refreshed == [True]

    # Test open settings callback
    dialog.settings_btn.click()
    assert opened_settings == ["act-1"]
    dialog.close()


def test_copy_diagnostic_summary_requires_sensitive_data_consent(monkeypatch: Any) -> None:
    _app()
    session = _dummy_session(identifier="private-session-id", name="private session", state="Error")
    dialog = TroubleshooterDialog(sessions=[session], report=None)
    clipboard = QApplication.clipboard()
    clipboard.setText("existing clipboard")
    prompts: list[tuple[Any, ...]] = []

    def decline(*args: Any) -> QMessageBox.StandardButton:
        prompts.append(args)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.QMessageBox.question", decline)
    dialog._copy_diagnostic_summary()

    assert clipboard.text() == "existing clipboard"
    assert len(prompts) == 1
    assert prompts[0][-1] == QMessageBox.StandardButton.No
    assert "session names" in prompts[0][2]

    monkeypatch.setattr(
        "mutaui.ui.troubleshooter_dialog.QMessageBox.question",
        lambda *_args: QMessageBox.StandardButton.Yes,
    )
    dialog._copy_diagnostic_summary()
    assert "private session" in clipboard.text()
    dialog.close()


def test_diagnostic_summary_uses_current_ui_language() -> None:
    _app()
    session = _dummy_session(identifier="cz-summary", name="Česká relace", state="Watching")
    dialog = TroubleshooterDialog(
        sessions=[session],
        report=None,
    )
    dialog._czech = True

    summary = dialog._generate_diagnostic_summary()

    assert "Diagnostika relace MutaUI: Česká relace" in summary
    assert "Stav: probíhá" in summary
    assert "Nalezené problémy: 0" in summary
    dialog.close()


def test_derived_session_state_is_localized_in_user_facing_views(monkeypatch: Any) -> None:
    _app()
    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.active_language", lambda: "cs")
    session = _dummy_session(identifier="cz-state", name="Česká relace", state="Watching")
    dialog = TroubleshooterDialog(
        sessions=[session],
        report=SessionDoctorReport(
            issues=(),
            authoritative=True,
            generated_at=datetime.now(UTC),
            session_count=1,
            stale_kinds=(),
        ),
    )

    assert dialog._czech
    assert "(probíhá)" in dialog.session_combo.itemText(0)
    assert any(label.text() == "Česká relace · probíhá" for label in dialog.findChildren(QLabel))
    assert "Stav: probíhá" in dialog._generate_diagnostic_summary()
    report = dialog._generate_diagnostic_report("markdown")
    assert "**Stav**: `probíhá`" in report
    assert '"state": "busy"' in dialog._generate_diagnostic_report("json")
    dialog.close()


def test_diagnostic_summary_translates_issue_explanation(monkeypatch: Any) -> None:
    _app()
    session = _dummy_session(identifier="cz-issue", name="Česká relace", state="Error")
    issue = DiagnosticIssue(
        code="inotify_limit",
        severity="error",
        confidence=0.98,
        evidence=(),
        cause="Linux inotify limit.",
        explanation="Linux inotify watch limit reached.",
        suggested_actions=(),
        can_auto_fix=False,
        source_version="0.18.1",
        certainty="confirmed",
        technical_detail="",
        article_url="",
        session_identifier="cz-issue",
        observed_at=datetime.now(UTC),
    )
    report = SessionDoctorReport(
        issues=(issue,),
        authoritative=True,
        generated_at=datetime.now(UTC),
        session_count=1,
        stale_kinds=(),
    )
    dialog = TroubleshooterDialog(sessions=[session], report=report)
    monkeypatch.setattr(
        "mutaui.ui.troubleshooter_dialog.translate_text",
        lambda text, language: "České vysvětlení" if language == "cs" else text,
    )
    dialog._czech = True

    summary = dialog._generate_diagnostic_summary()

    assert "České vysvětlení" in summary
    dialog.close()


def test_troubleshooter_dialog_warning_session() -> None:
    _app()
    session = _dummy_session(identifier="warn-1", name="Warning Session", state="Watching")
    issue = DiagnosticIssue(
        code="conflicts",
        severity="warning",
        confidence=0.98,
        evidence=(),
        cause="Mutagen reports file conflicts.",
        explanation="Mutagen reports file conflicts.",
        suggested_actions=("Review conflict details.",),
        can_auto_fix=False,
        source_version="0.18.1",
        certainty="confirmed",
        technical_detail="1 file conflict",
        article_url="https://mutagen.io/documentation/synchronization/",
        session_identifier="warn-1",
        observed_at=datetime.now(UTC),
    )
    report = SessionDoctorReport(
        issues=(issue,),
        authoritative=True,
        generated_at=datetime.now(UTC),
        session_count=1,
        stale_kinds=(),
    )

    dialog = TroubleshooterDialog(sessions=[session], report=report)
    assert "🟠" in dialog.session_combo.itemText(0)
    dialog.close()


def test_troubleshooter_dialog_halted_fallback_card() -> None:
    _app()
    raw: dict[str, Any] = {
        "identifier": "halt-1",
        "name": "Halted Raw",
        "status": 1,
        "lastError": "Halted: empty root",
        "alpha": {"path": "C:\\empty", "connected": True},
        "beta": {"path": "/var/empty", "connected": True},
    }
    session = from_session_dict("sync", raw, measured_at=datetime.now(UTC))
    report = SessionDoctorReport(
        issues=(),
        authoritative=True,
        generated_at=datetime.now(UTC),
        session_count=1,
        stale_kinds=(),
    )

    dialog = TroubleshooterDialog(sessions=[session], report=report)
    assert "🔴" in dialog.session_combo.itemText(0)
    dialog.close()


def test_troubleshooter_dialog_quick_command_click() -> None:
    _app()
    session = _dummy_session(identifier="inotify-1", name="Inotify Limit", state="Error")
    issue = DiagnosticIssue(
        code="inotify_limit",
        severity="error",
        confidence=0.98,
        evidence=(),
        cause="Linux inotify file watch limit reached.",
        explanation="Linux inotify file watch limit reached.",
        suggested_actions=("Increase watch limit.",),
        can_auto_fix=False,
        source_version="0.18.1",
        certainty="confirmed",
        technical_detail="user limit of inotify watches reached",
        article_url="https://mutagen.io/documentation/synchronization/",
        session_identifier="inotify-1",
        observed_at=datetime.now(UTC),
    )
    report = SessionDoctorReport(
        issues=(issue,),
        authoritative=True,
        generated_at=datetime.now(UTC),
        session_count=1,
        stale_kinds=(),
    )

    dialog = TroubleshooterDialog(sessions=[session], report=report)

    from PySide6.QtWidgets import QPushButton

    copy_btns = [
        btn
        for btn in dialog.findChildren(QPushButton)
        if "Kopírovat příkaz" in btn.text() or "Copy Command" in btn.text()
    ]
    assert len(copy_btns) == 1
    remedy = get_diagnostic_remedy("inotify_limit", language="en")
    dialog._copy_command(remedy.quick_command, copy_btns[0])
    QApplication.processEvents()
    assert "Zkopírováno!" in copy_btns[0].text() or "Copied!" in copy_btns[0].text()
    if QApplication.clipboard().text():
        assert "sudo sysctl" in QApplication.clipboard().text()
    dialog.close()


def test_troubleshooter_dialog_empty_selection_and_no_settings() -> None:
    _app()
    dialog = TroubleshooterDialog(sessions=(), report=None)
    dialog.session_combo.setCurrentIndex(-1)
    dialog._open_selected_settings()
    dialog._copy_diagnostic_summary()
    dialog._refresh_status()
    dialog.close()


def test_open_troubleshooter_controller_flow(monkeypatch: Any) -> None:
    _app()
    from types import SimpleNamespace

    import mutaui.ui.controllers.diagnostics_controller as diag_ctrl

    captured = []
    refreshes = []

    class DummyDialog:
        def __init__(self, sessions: Any, report: Any, **kwargs: Any) -> None:
            captured.append((sessions, report, kwargs))

        def exec(self) -> None:
            captured.append("exec")

    monkeypatch.setattr(diag_ctrl, "TroubleshooterDialog", DummyDialog)

    fake_window = SimpleNamespace(
        snapshot=SimpleNamespace(
            binary="mutagen.exe",
            daemon=True,
            version="0.18.1",
            error="",
            sessions_stale=False,
            cpu=10.0,
            resource_observed_at=datetime.now(UTC),
            sync=[
                None,
                {},
                {"identifier": 42},
                {"identifier": "sync-test-1", "name": "Sync Test", "status": 7},
            ],
            forward=[{"identifier": "fwd-test-1", "name": "Fwd Test", "status": 0}],
            sync_observed_at=datetime.now(UTC),
            forward_observed_at=datetime.now(UTC),
        ),
        refresh=lambda **kwargs: refreshes.append(kwargs),
        edit_session=lambda sid: None,
    )

    diag_ctrl.DiagnosticsMixin.open_troubleshooter(fake_window, "sync-test-1")

    assert len(captured) == 2
    sessions, report, kwargs = captured[0]
    assert len(sessions) == 2
    assert kwargs["selected_identifier"] == "sync-test-1"
    assert captured[1] == "exec"
    assert kwargs["on_refresh"]() is True
    assert refreshes == [{"force": True}]
    fake_window.pending_poll = True
    assert kwargs["on_refresh"]() is True
    assert refreshes == [{"force": True}]  # Join the current poll.
    fake_window.pending_poll = False
    fake_window.pending_action = True
    assert kwargs["on_refresh"]() is False
    assert refreshes == [{"force": True}]


def test_troubleshooter_dialog_copy_summary_with_issue_details(monkeypatch: Any) -> None:
    _app()
    monkeypatch.setattr(
        "mutaui.ui.troubleshooter_dialog.QMessageBox.question",
        lambda *_args: QMessageBox.StandardButton.Yes,
    )
    session = _dummy_session(identifier="copy-1", name="Copy Detail", state="Error")
    issue = DiagnosticIssue(
        code="inotify_limit",
        severity="error",
        confidence=0.98,
        evidence=(),
        cause="Linux inotify limit.",
        explanation="Linux inotify watch limit reached.",
        suggested_actions=("Increase watches.",),
        can_auto_fix=False,
        source_version="0.18.1",
        certainty="confirmed",
        technical_detail="user limit of inotify watches reached",
        article_url="https://mutagen.io/documentation/synchronization/",
        session_identifier="copy-1",
        observed_at=datetime.now(UTC),
    )
    report = SessionDoctorReport(
        issues=(issue,),
        authoritative=True,
        generated_at=datetime.now(UTC),
        session_count=1,
        stale_kinds=(),
    )
    dialog = TroubleshooterDialog(sessions=[session], report=report)
    summary = dialog._generate_diagnostic_summary()
    assert "user limit of inotify watches" in summary
    assert "sudo sysctl" in summary
    dialog._copy_diagnostic_summary()
    dialog.close()


@pytest.mark.parametrize(
    ("language", "warning_text", "endpoint_text"),
    [
        ("en", "raw technical details", "endpoint paths or hosts"),
        ("cs", "surové technické podrobnosti", "cesty nebo hostitele koncových bodů"),
    ],
)
def test_troubleshooter_declined_sensitive_report_stays_local(
    monkeypatch: Any, language: str, warning_text: str, endpoint_text: str
) -> None:
    _app()
    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.active_language", lambda: language)
    prompts: list[tuple[str, str]] = []

    def decline(_parent: Any, title: str, message: str, *_args: Any) -> QMessageBox.StandardButton:
        prompts.append((title, message))
        return QMessageBox.StandardButton.No

    save_dialog_calls: list[bool] = []
    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.QMessageBox.question", decline)
    monkeypatch.setattr(
        "mutaui.ui.troubleshooter_dialog.QFileDialog.getSaveFileName",
        lambda *_args: save_dialog_calls.append(True),
    )

    dialog = TroubleshooterDialog(sessions=[_dummy_session()], report=None)
    clipboard_writes: list[str] = []

    class Clipboard:
        def setText(self, text: str) -> None:
            clipboard_writes.append(text)

    class ClipboardApp:
        @staticmethod
        def clipboard() -> Clipboard:
            return Clipboard()

    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.QApplication", ClipboardApp)

    dialog._copy_diagnostic_summary()
    assert clipboard_writes == []

    dialog._export_diagnostic_report()
    assert save_dialog_calls == []
    assert len(prompts) == 2
    assert warning_text in prompts[0][1].casefold()
    assert warning_text in prompts[1][1].casefold()
    assert endpoint_text in prompts[0][1].casefold()
    assert endpoint_text in prompts[1][1].casefold()
    dialog.close()


def test_troubleshooter_dialog_switching_and_empty_detail_and_no_url() -> None:
    _app()
    healthy = _dummy_session(identifier="h-1", name="Healthy", state="Watching")
    err = _dummy_session(identifier="e-1", name="Error", state="Error")
    issue = DiagnosticIssue(
        code="session_error",
        severity="error",
        confidence=0.98,
        evidence=(),
        cause="Session error.",
        explanation="Session error without detail.",
        suggested_actions=("Check logs.",),
        can_auto_fix=False,
        source_version="0.18.1",
        certainty="confirmed",
        technical_detail="",
        article_url="",
        session_identifier="e-1",
        observed_at=datetime.now(UTC),
    )
    report = SessionDoctorReport(
        issues=(issue,),
        authoritative=True,
        generated_at=datetime.now(UTC),
        session_count=2,
        stale_kinds=(),
    )
    # Start with healthy session
    dialog = TroubleshooterDialog(sessions=[healthy, err], report=report, selected_identifier="h-1")
    # Switch to error session (cleans layout containing stretch spacer item)
    dialog.session_combo.setCurrentIndex(1)
    dialog.close()

@pytest.mark.parametrize(
    ("language", "expected_rejected", "expected_retry", "expected_unverified"),
    [
        ("en", "Refresh not started. Retry", "Refresh failed. Retry", "Status unverified. Retry"),
        (
            "cs",
            "Kontrola nespuštěna. Zkusit znovu",
            "Kontrola selhala. Zkusit znovu",
            "Stav neověřen. Zkusit znovu",
        ),
    ],
)
def test_troubleshooter_refresh_recovers_from_rejected_or_unverified_request(
    monkeypatch, language, expected_rejected, expected_retry, expected_unverified
):
    _app()
    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.active_language", lambda: language)
    accepted = False
    dialog = TroubleshooterDialog([], on_refresh=lambda: accepted)
    try:
        dialog.refresh_btn.click()
        assert dialog.refresh_btn.isEnabled()
        assert dialog.refresh_btn.text() == expected_rejected

        accepted = True
        dialog.refresh_btn.click()
        assert not dialog.refresh_btn.isEnabled()
        report = SessionDoctorReport((), False, datetime.now(UTC), 0, ("sync",))
        dialog.update_diagnosis([], report)
        assert dialog.refresh_btn.isEnabled()
        assert dialog.refresh_btn.text() == expected_unverified

        dialog.refresh_btn.click()
        assert not dialog.refresh_btn.isEnabled()
        dialog.refresh_failed()
        assert dialog.refresh_btn.isEnabled()
        assert dialog.refresh_btn.text() == expected_retry
    finally:
        dialog.close()

def test_async_snapshot_failure_reenables_modal_troubleshooter():
    from types import SimpleNamespace

    from mutaui.ui.controllers.snapshot_controller import SnapshotLifecycleMixin

    _app()
    dialog = TroubleshooterDialog([], on_refresh=lambda: True)
    logs = []
    host = SimpleNamespace(footer=QLabel(), add_log=logs.append, _active_troubleshooter=dialog)
    try:
        dialog.refresh_btn.click()
        assert not dialog.refresh_btn.isEnabled()
        SnapshotLifecycleMixin.report_refresh_error(host, "poll failed")
        assert dialog.refresh_btn.isEnabled()
        assert logs == ["ERROR: poll failed"]
    finally:
        dialog.close()

@pytest.mark.parametrize(
    ("language", "missing_message", "placeholder"),
    [
        ("en", "The selected session is not in the current list.", "Choose a session"),
        ("cs", "Vybraná relace není v aktuálním seznamu.", "Vyberte relaci"),
    ],
)
def test_troubleshooter_preserves_exact_selection_when_names_collide_and_session_disappears(
    monkeypatch: Any, language: str, missing_message: str, placeholder: str
) -> None:
    _app()
    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.active_language", lambda: language)
    first_id = "sync_first_123456789abc"
    second_id = "sync_second_abcdef123456"
    first = _dummy_session(identifier=first_id, name="Web sync")
    second = _dummy_session(identifier=second_id, name="web sync")
    other = _dummy_session(identifier="sync_unique_987654321def", name="Unique")
    report = SessionDoctorReport((), True, datetime.now(UTC), 3, ())
    opened: list[str] = []
    dialog = TroubleshooterDialog(
        [first, second, other], report, selected_identifier=second_id,
        on_open_settings=opened.append,
    )
    try:
        labels = [dialog.session_combo.itemText(i) for i in range(3)]
        assert first_id[-12:] in labels[0]
        assert second_id[-12:] in labels[1]
        assert other.identity.identifier[-12:] not in labels[2]
        assert len(set(labels)) == 3
        assert dialog.session_combo.itemData(0, Qt.ItemDataRole.ToolTipRole) == first_id
        assert dialog.session_combo.itemData(1, Qt.ItemDataRole.ToolTipRole) == second_id
        assert dialog.session_combo.currentData() == second_id
        assert second_id in dialog._generate_diagnostic_summary()
        assert first_id not in dialog._generate_diagnostic_summary()
        dialog.settings_btn.click()
        assert opened == [second_id]

        # A reordering still selects the same exact session, not the matching name.
        dialog.update_diagnosis([other, second, first], report)
        assert dialog.session_combo.currentData() == second_id

        # Removing the selected session never substitutes a different one.
        dialog.update_diagnosis([first, other], report)
        assert dialog.session_combo.currentIndex() == -1
        assert dialog.session_combo.isEnabled()
        assert dialog.session_combo.placeholderText() == placeholder
        assert any(missing_message in label.text() for label in dialog.findChildren(QLabel))
        assert not dialog.settings_btn.isEnabled()
        assert not dialog.copy_btn.isEnabled()
        assert not dialog.export_btn.isEnabled()
        assert dialog._generate_diagnostic_summary() == ""
        assert opened == [second_id]

        # A repeated refresh does not silently select the first remaining session.
        dialog.update_diagnosis([other, first], report)
        assert dialog.session_combo.currentIndex() == -1

        # Only the previous exact ID may return automatically; an explicit choice wins.
        dialog.update_diagnosis([first, second, other], report)
        assert dialog.session_combo.currentData() == second_id
        dialog.session_combo.setCurrentIndex(0)
        dialog.settings_btn.click()
        assert opened[-1] == first_id
        dialog.update_diagnosis([other, second, first], report)
        assert dialog.session_combo.currentData() == first_id
    finally:
        dialog.close()


def test_troubleshooter_duplicate_short_suffix_falls_back_to_full_identifier() -> None:
    _app()
    first = _dummy_session(identifier="sync_first_123456789abc", name="same")
    second = _dummy_session(identifier="sync_second_123456789abc", name="same")
    dialog = TroubleshooterDialog([first, second])
    try:
        assert first.identity.identifier in dialog.session_combo.itemText(0)
        assert second.identity.identifier in dialog.session_combo.itemText(1)
        assert dialog.session_combo.itemText(0) != dialog.session_combo.itemText(1)
    finally:
        dialog.close()


def test_troubleshooter_missing_initial_target_never_substitutes_another_session() -> None:
    _app()
    session = _dummy_session(identifier="existing-session")
    opened: list[str] = []
    dialog = TroubleshooterDialog(
        [session], selected_identifier="missing-session", on_open_settings=opened.append,
    )
    try:
        assert dialog.session_combo.currentIndex() == -1
        assert not dialog.settings_btn.isEnabled()
        dialog.show()
        dialog.session_combo.setFocus()
        QTest.keyClick(dialog.session_combo, Qt.Key.Key_Down)
        QApplication.processEvents()
        assert dialog.settings_btn.isEnabled()
        dialog.settings_btn.click()
        assert opened == ["existing-session"]
    finally:
        dialog.close()

@pytest.mark.parametrize(
    ("language", "warning_text"),
    [
        ("en", "The selected session changed during export."),
        ("cs", "Vybraná relace se při exportu změnila."),
    ],
)
def test_troubleshooter_export_aborts_if_selected_session_disappears_during_save_dialog(
    monkeypatch: Any, tmp_path, language: str, warning_text: str
) -> None:
    _app()
    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.active_language", lambda: language)
    selected = _dummy_session(identifier="selected-session", name="Same")
    other = _dummy_session(identifier="another-session", name="Same")
    report = SessionDoctorReport((), True, datetime.now(UTC), 2, ())
    dialog = TroubleshooterDialog([selected, other], report, selected_identifier=selected.identity.identifier)
    destination = tmp_path / "report.json"
    warnings = []

    def choose_file(*_args):
        dialog.update_diagnosis([other], report)
        return str(destination), "JSON (*.json)"

    monkeypatch.setattr(dialog, "_confirm_sensitive_report", lambda **_kwargs: True)
    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.QFileDialog.getSaveFileName", choose_file)
    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.QMessageBox.warning",
                        lambda _parent, _title, text: warnings.append(text))
    try:
        dialog._export_diagnostic_report()
        assert not destination.exists()
        assert dialog.session_combo.currentIndex() == -1
        assert warnings and warning_text in warnings[0]
    finally:
        dialog.close()

def test_troubleshooter_export_does_not_open_save_dialog_if_target_changes_during_consent(
    monkeypatch: Any, tmp_path
) -> None:
    _app()
    selected = _dummy_session(identifier="selected-session")
    other = _dummy_session(identifier="another-session")
    report = SessionDoctorReport((), True, datetime.now(UTC), 2, ())
    dialog = TroubleshooterDialog([selected, other], report, selected_identifier=selected.identity.identifier)
    destination = tmp_path / "existing-report.json"
    destination.write_text("unchanged", encoding="utf-8")
    opened = []

    def confirm(**_kwargs):
        dialog.update_diagnosis([other], report)
        return True

    monkeypatch.setattr(dialog, "_confirm_sensitive_report", confirm)
    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.QFileDialog.getSaveFileName",
                        lambda *_args: opened.append(True) or (str(destination), "JSON (*.json)"))
    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.QMessageBox.warning", lambda *_args: None)
    try:
        dialog._export_diagnostic_report()
        assert opened == []
        assert destination.read_text(encoding="utf-8") == "unchanged"
        assert dialog.session_combo.currentIndex() == -1
    finally:
        dialog.close()


@pytest.mark.parametrize(
    ("language", "confirmed_message", "unverified_message"),
    [
        ("en", "No active issues detected.",
         "No findings in the available snapshot. Current session health is unverified."),
        ("cs", "Nebyly zjištěny žádné aktivní problémy.",
         "V dostupném snímku nejsou zjištěné problémy. Aktuální stav relace není ověřen."),
    ],
)
@pytest.mark.parametrize("freshness", ["current", "unverified_report", "stale_session", "no_report"])
def test_empty_diagnostic_export_does_not_confirm_unverified_health(
    monkeypatch, language, confirmed_message, unverified_message, freshness
):
    _app()
    monkeypatch.setattr("mutaui.ui.troubleshooter_dialog.active_language", lambda: language)
    session = _dummy_session(identifier="synthetic-empty-diagnosis")
    if freshness == "stale_session":
        session = replace(session, stale_reason="synthetic stale snapshot")
    report = (
        None if freshness == "no_report"
        else SessionDoctorReport((), freshness != "unverified_report", datetime.now(UTC), 1, ())
    )
    dialog = TroubleshooterDialog([session], report)
    try:
        summary = dialog._generate_diagnostic_summary()
        markdown = dialog._generate_diagnostic_report("markdown")
        structured = dialog._generate_diagnostic_report("json")
        if freshness == "current":
            assert confirmed_message in markdown
            assert unverified_message not in markdown and unverified_message not in summary
            assert '"snapshot_authoritative": true' in structured
        else:
            assert unverified_message in markdown and unverified_message in summary
            assert confirmed_message not in markdown
            assert '"snapshot_authoritative": false' in structured
        assert '"issues": []' in structured
    finally:
        dialog.close()
