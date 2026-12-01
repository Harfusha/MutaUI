"""Offline checks for diagnostic and support workflow states."""

from datetime import UTC, datetime

from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLabel

from mutaui.adapters.mutagen_snapshot import from_session_dict
from mutaui.services.session_doctor import SessionDoctorReport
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
