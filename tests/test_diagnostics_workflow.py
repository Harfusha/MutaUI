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
