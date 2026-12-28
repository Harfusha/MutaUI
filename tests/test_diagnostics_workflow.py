"""Offline checks for diagnostic and support workflow states."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLabel

from mutaui.adapters.mutagen_snapshot import from_session_dict
from mutaui.services.session_doctor import SessionDoctorReport
from mutaui.ui import support_bundle_dialog as support_dialog_module
from mutaui.ui.controllers import diagnostics_controller as controller
from mutaui.ui.support_bundle_dialog import SupportBundleDialog
from mutaui.ui.troubleshooter_dialog import TroubleshooterDialog


def test_troubleshooter_distinguishes_stale_and_fresh_sessions() -> None:
    app = QApplication.instance() or QApplication([])
    now = datetime.now(UTC)
    session = from_session_dict(
        "sync", {"identifier": "sync-one", "status": 7, "name": "Workspace"}, measured_at=now
    )
    stale = SessionDoctorReport((), False, now, 1, ("sync",))
    fresh = SessionDoctorReport((), True, now, 1, ())
    dialog = TroubleshooterDialog([session], stale)
    try:
        assert "🟢" not in dialog.session_combo.currentText()
        dialog.update_diagnosis([session], fresh)
        assert "🟢" in dialog.session_combo.currentText()
    finally:
        dialog.close()
        app.processEvents()


def test_troubleshooter_disables_session_actions_when_selection_disappears() -> None:
    app = QApplication.instance() or QApplication([])
    now = datetime.now(UTC)
    session = from_session_dict("sync", {"identifier": "sync-one", "status": 7}, measured_at=now)
    dialog = TroubleshooterDialog([session], on_open_settings=lambda _: None)
    try:
        assert dialog.copy_btn.isEnabled()
        dialog.update_diagnosis([], SessionDoctorReport((), True, now, 0, ()))
        assert not dialog.copy_btn.isEnabled()
        assert not dialog.export_btn.isEnabled()
        assert not dialog.settings_btn.isEnabled()
    finally:
        dialog.close()
        app.processEvents()


def test_support_export_discloses_sensitive_content_outside_preview() -> None:
    app = QApplication.instance() or QApplication([])
    dialog = SupportBundleDialog(
        snapshot_preview='{"path":"C:/private"}', event_count=4, monitored_line_count=2
    )
    try:
        dialog.show()
        app.processEvents()
        notice = dialog.findChild(QLabel, "supportExportDisclosure")
        assert notice is not None and notice.isVisible()
        assert not dialog.include_event_messages.isVisible()
        dialog.mode.setCurrentIndex(dialog.mode.findData("logs"))
        assert dialog.include_event_messages.isVisible()
        assert not dialog.include_event_messages.isChecked()
        previous = notice.text()
        dialog.include_event_messages.setChecked(True)
        assert notice.text() != previous
        dialog.mode.setCurrentIndex(dialog.mode.findData("full"))
        assert not dialog.include_event_messages.isVisible()
        assert "C:/private" in dialog.preview.toPlainText()
        assert dialog.button_box.button(QDialogButtonBox.StandardButton.Save).isEnabled()
    finally:
        dialog.close()


@pytest.mark.parametrize("language", ["en", "cs"])
def test_failed_history_does_not_disable_unrelated_support_modes(monkeypatch, language):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(support_dialog_module, "active_language", lambda: language)
    dialog = SupportBundleDialog(
        snapshot_preview="{}", event_count=None, monitored_line_count=2
    )
    try:
        save = dialog.button_box.button(QDialogButtonBox.StandardButton.Save)
        for mode in ("safe", "full", "self_check"):
            dialog.mode.setCurrentIndex(dialog.mode.findData(mode))
            assert save.isEnabled()
        dialog.mode.setCurrentIndex(dialog.mode.findData("logs"))
        assert not save.isEnabled()
        assert not dialog.include_event_messages.isEnabled()
        assert not dialog.include_monitored_log_lines.isEnabled()
        assert (
            "historie není dostupná" if language == "cs" else "history is unavailable"
        ) in dialog.disclosure.text()
        assert ("není známý" if language == "cs" else "unknown") in dialog.preview.toPlainText()
        assert "0" not in dialog.preview.toPlainText()
        dialog.mode.setCurrentIndex(dialog.mode.findData("self_check"))
        assert save.isEnabled()
    finally:
        dialog.close()
        app.processEvents()


@pytest.mark.parametrize("mode", ["safe", "full", "self_check", "logs", None])
@pytest.mark.parametrize("failure", ["missing_table", "io"])
def test_support_tools_remain_accessible_if_local_history_fails(monkeypatch, mode, failure):
    import sqlite3

    from mutaui.services.monitoring import HistoryStore

    reads, actions, errors = [], [], []
    db = sqlite3.connect(":memory:")
    # Deliberately omit the events table to execute the real failed history SQL.
    def history_events(*, limit):
        reads.append(limit)
        if failure == "io":
            raise OSError("synthetic private path")
        return HistoryStore.events(SimpleNamespace(db=db), limit=limit)

    def open_dialog(**kwargs):
        assert kwargs["event_count"] is None
        assert kwargs["monitored_line_count"] == 2
        assert '"synthetic"' in kwargs["snapshot_preview"]
        return SimpleNamespace(
            exec=lambda: (
                controller.QDialog.DialogCode.Rejected if mode is None
                else controller.QDialog.DialogCode.Accepted
            ),
            mode=SimpleNamespace(currentData=lambda: mode),
        )

    host = SimpleNamespace(
        history=SimpleNamespace(events=history_events),
        tail_lines=["synthetic-line-1", "synthetic-line-2"],
        _full_snapshot_payload=lambda: {"synthetic": True},
        export_safe_report=lambda: actions.append("safe"),
        export_snapshot=lambda **kwargs: actions.append(("full", kwargs["snapshot_payload"])),
        run_local_self_check=lambda: actions.append("self_check"),
        export_session_log_snapshot=lambda **_kwargs: pytest.fail("unavailable logs dispatched"),
        report_error=errors.append,
    )
    monkeypatch.setattr(controller, "SupportBundleDialog", open_dialog)
    monkeypatch.setattr(controller, "active_language", lambda: "en")
    try:
        controller.DiagnosticsMixin.open_support_bundle(host)
    finally:
        db.close()

    assert reads == [501]
    expected = [("full", {"synthetic": True})] if mode == "full" else (
        [mode] if mode in ("safe", "self_check") else []
    )
    assert actions == expected
    assert errors == (
        ["Local history is unavailable. Close and reopen Support tools to retry."]
        if mode == "logs" else []
    )
    assert "synthetic private path" not in str(errors)


def test_support_log_export_freezes_previewed_input_and_keeps_raw_consent(tmp_path, monkeypatch):
    destination = tmp_path / "synthetic-session-logs.json"
    events = [(1.0, "info", "captured-event")]
    monitored_lines = ["captured-line"]
    reads = []
    prompts = []

    def history_events(*, limit):
        reads.append(limit)
        return events

    def open_dialog(**kwargs):
        assert kwargs["event_count"] == 1
        assert kwargs["monitored_line_count"] == 1

        def accept():
            events.append((2.0, "warning", "unreviewed-after-dialog"))
            monitored_lines.append("unreviewed-line-after-dialog")
            return controller.QDialog.DialogCode.Accepted

        return SimpleNamespace(
            exec=accept,
            mode=SimpleNamespace(currentData=lambda: "logs"),
            include_event_messages=SimpleNamespace(isChecked=lambda: True),
            include_monitored_log_lines=SimpleNamespace(isChecked=lambda: True),
        )

    def confirm(*_args):
        prompts.append("raw-consent")
        return controller.QMessageBox.StandardButton.Yes

    def choose_file(*_args):
        events.append((3.0, "error", "unreviewed-after-save-picker"))
        monitored_lines.append("unreviewed-line-after-save-picker")
        return str(destination), "JSON (*.json)"

    host = SimpleNamespace(
        history=SimpleNamespace(events=history_events, path=":memory:"),
        tail_lines=monitored_lines,
        _full_snapshot_payload=lambda: {},
        add_log=lambda _message: None,
        report_error=lambda message: pytest.fail(str(message)),
    )
    host.export_session_log_snapshot = lambda **kwargs: (
        controller.DiagnosticsMixin.export_session_log_snapshot(host, **kwargs)
    )
    monkeypatch.setattr(controller, "SupportBundleDialog", open_dialog)
    monkeypatch.setattr(controller.QMessageBox, "question", confirm)
    monkeypatch.setattr(controller.QFileDialog, "getSaveFileName", choose_file)

    controller.DiagnosticsMixin.open_support_bundle(host)

    data = json.loads(destination.read_text(encoding="utf-8"))
    assert [event["message"] for event in data["events"]] == ["captured-event"]
    assert data["monitored_log_lines"] == ["captured-line"]
    assert data["event_count"] == data["monitored_line_count"] == 1
    assert prompts == ["raw-consent"]
    assert reads == [501]


@pytest.mark.parametrize(
    ("language", "event_cap", "line_cap", "omitted", "count_only"),
    [
        ("en", "latest 500 events", "latest 1200 of 1201", "text omitted", "counts only"),
        ("cs", "posledních 500 událostí", "posledních 1200 z 1201", "text vynechán", "jen počty"),
    ],
)
def test_support_log_preview_explains_actual_caps_and_omitted_text(
    monkeypatch, language, event_cap, line_cap, omitted, count_only
):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(support_dialog_module, "active_language", lambda: language)
    dialog = SupportBundleDialog(
        snapshot_preview="{}", event_count=501, monitored_line_count=1201
    )
    try:
        dialog.mode.setCurrentIndex(dialog.mode.findData("logs"))
        assert event_cap in dialog.preview.toPlainText()
        assert omitted in dialog.preview.toPlainText()
        assert count_only in dialog.preview.toPlainText()
        assert not dialog.include_event_messages.isChecked()
        assert not dialog.include_monitored_log_lines.isChecked()
        dialog.include_monitored_log_lines.setChecked(True)
        assert line_cap in dialog.preview.toPlainText()
        assert not dialog.include_event_messages.isChecked()
    finally:
        dialog.close()
        app.processEvents()


@pytest.mark.parametrize("include_raw", [False, True])
def test_direct_session_log_export_keeps_live_read_and_raw_decline(
    tmp_path, monkeypatch, include_raw
):
    destination = tmp_path / "synthetic-direct-logs.json"
    events = [(1.0, "info", "raw-before")]
    reads = []
    prompts = []
    picks = []

    def history_events(*, limit):
        reads.append(limit)
        return events

    def decline(*_args):
        prompts.append("raw-consent")
        return controller.QMessageBox.StandardButton.No

    def choose_file(*_args):
        picks.append("picker")
        events.append((2.0, "warning", "raw-after-picker"))
        return str(destination), "JSON (*.json)"

    host = SimpleNamespace(
        history=SimpleNamespace(events=history_events, path=":memory:"),
        tail_lines=["raw-line"],
        add_log=lambda _message: None,
        report_error=lambda message: pytest.fail(str(message)),
    )
    monkeypatch.setattr(controller.QMessageBox, "question", decline)
    monkeypatch.setattr(controller.QFileDialog, "getSaveFileName", choose_file)
    controller.DiagnosticsMixin.export_session_log_snapshot(
        host, include_event_messages=include_raw
    )

    if include_raw:
        assert prompts == ["raw-consent"]
        assert picks == reads == []
        assert not destination.exists()
    else:
        assert prompts == []
        assert picks == ["picker"]
        assert reads == [501]
        data = json.loads(destination.read_text(encoding="utf-8"))
        assert data["event_count"] == 2
        assert data["monitored_log_lines"] == []
        assert "raw-before" not in json.dumps(data)
        assert "raw-after-picker" not in json.dumps(data)


@pytest.mark.parametrize(
    ("change", "outcome", "language", "newer_message"),
    [
        ("none", "success", "en", False),
        ("none", "success", "cs", False),
        ("none", "error", "en", False),
        ("none", "submit_error", "cs", False),
        ("binary", "success", "en", False),
        ("binary", "error", "cs", False),
        ("aba", "success", "cs", False),
        ("aba", "error", "en", True),
        ("aba", "submit_error", "en", False),
        ("same_client_binary", "success", "en", False),
        ("history", "success", "en", False),
        ("history_path", "success", "cs", False),
        ("settings_path", "success", "en", False),
        ("shutdown", "success", "en", False),
        ("shutdown", "error", "cs", True),
        ("shutdown_at_start", "success", "en", False),
    ],
)
def test_local_self_check_only_presents_captured_current_owner(
    monkeypatch, change, outcome, language, newer_message
):
    from pathlib import Path

    dialogs, errors, reads, jobs, reports = [], [], [], [], []
    status = SimpleNamespace(message="")
    config = {"path": Path("synthetic-settings-a.json")}

    def show_message(message, _timeout=0):
        status.message = message

    def client(binary):
        def get_version():
            reads.append(binary)
            return "version-" + binary

        return SimpleNamespace(binary=binary, get_version=get_version)

    original = client("A")
    host = SimpleNamespace(
        client=original,
        history=SimpleNamespace(path=":memory:"),
        _shutdown_pending=change == "shutdown_at_start",
        statusBar=lambda: SimpleNamespace(
            showMessage=show_message,
            currentMessage=lambda: status.message,
            clearMessage=lambda: show_message(""),
        ),
        report_error=errors.append,
    )

    def change_owner():
        if change == "binary":
            host.client = client("B")
        elif change == "aba":
            host.client = client("B")
            host.client = client("A")
        elif change == "same_client_binary":
            host.client.binary = "B"
        elif change == "history":
            host.history = SimpleNamespace(path=":memory:")
        elif change == "history_path":
            host.history.path = "synthetic-other-history.db"
        elif change == "settings_path":
            config["path"] = Path("synthetic-settings-b.json")
        elif change == "shutdown":
            host._shutdown_pending = True
        if newer_message:
            show_message("A newer operation owns this status")

    def submit(work, on_result, *, on_error, on_done):
        jobs.append((work, on_result, on_error, on_done))
        if outcome == "submit_error":
            change_owner()
            raise RuntimeError("synthetic scheduling error")

    host.submit = submit
    monkeypatch.setattr(controller, "active_language", lambda: language)
    monkeypatch.setattr(controller, "settings_path", lambda: config["path"])
    monkeypatch.setattr(controller, "qVersion", lambda: "synthetic-Qt")
    monkeypatch.setattr(
        controller.QMessageBox, "information", lambda _host, title, text: dialogs.append((title, text))
    )

    def local_self_check(**kwargs):
        reports.append(kwargs)
        return {"checks": {"mutagen_cli": {"status": "ok", "detail": kwargs["mutagen_version"]}}}

    monkeypatch.setattr(controller, "local_self_check", local_self_check)
    def check():
        controller.DiagnosticsMixin.run_local_self_check(host)

    check()
    if change == "shutdown_at_start":
        assert jobs == dialogs == errors == reads == []
        assert not getattr(host, "_local_self_check_pending", False)
        return
    assert len(jobs) == 1
    if outcome != "submit_error":
        assert host._local_self_check_pending
        check()  # A second click while waiting must not dispatch another read.
        assert len(jobs) == 1
        work, result, failed, finished = jobs[0]
        receipt = work()
        assert reads == ["A"]
        assert reports[0]["settings_path"] == Path("synthetic-settings-a.json")
        assert reports[0]["history_path"] == ":memory:"
        change_owner()
        if outcome == "success":
            result(receipt)
        else:
            failed("synthetic worker error")
        finished()
    else:
        assert reads == reports == []
    assert not host._local_self_check_pending

    if change == "none":
        assert status.message == ""
        if outcome == "success":
            assert len(dialogs) == 1 and "version-A" in dialogs[0][1]
            assert errors == []
        else:
            assert dialogs == []
            assert errors == [
                "synthetic worker error" if outcome == "error" else "synthetic scheduling error"
            ]
    else:
        assert dialogs == errors == []
        if newer_message:
            assert status.message == "A newer operation owns this status"
        elif change == "shutdown":
            assert status.message == "Checking the local application…"
        else:
            assert status.message == (
                "Nastavení se během místní kontroly změnilo. Spusťte kontrolu znovu."
                if language == "cs"
                else "Configuration changed during the local check. Run the check again."
            )

    if change == "binary" and outcome == "success":
        check()  # Explicit retry now uses the current B, not the retained A.
        assert len(jobs) == 2
        work, result, _failed, finished = jobs[1]
        result(work())
        finished()
        assert reads == ["A", "B"]
        assert len(dialogs) == 1 and "version-B" in dialogs[0][1]
        assert status.message == ""
