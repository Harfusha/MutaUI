"""The recovery UI binds consent to a concrete reviewed exact-ID record."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

from mutaui.services.replacement import ReplacementReceipt
from mutaui.services.replacement_journal import ReplacementRecoveryRecord
from mutaui.ui.controllers import diagnostics_controller
from mutaui.ui.controllers.diagnostics_controller import DiagnosticsMixin
from mutaui.ui.preferences import active_language, set_active_language
from mutaui.ui.replacement_recovery_dialog import ReplacementRecoveryDialog


@pytest.fixture
def qapp():
    application = QApplication.instance() or QApplication([])
    previous = active_language()
    set_active_language("en")
    yield application
    set_active_language(previous)


@pytest.fixture
def record():
    return ReplacementRecoveryRecord(
        transaction_id="transaction-1",
        session_identifier="sync-original-1",
        kind="sync",
        phase="created",
        operation_phase="creating",
        source_sha256="a" * 64,
        old_create_arguments=("sync", "create", "/original-a", "/original-b"),
        new_create_arguments=("sync", "create", "/proposed-a", "/proposed-b"),
        old_configuration={},
        new_configuration={},
        previous_paused=False,
        new_identifier="sync-new-1",
    )


def test_dialog_reviews_and_emits_only_the_selected_record(qapp, record):
    second = replace(record, session_identifier="sync-original-2", new_identifier="sync-new-2")
    dialog = ReplacementRecoveryDialog((record, second))
    received = []
    dialog.recover_requested.connect(received.append)
    try:
        assert "sync-original-1" in dialog.details.toPlainText()
        assert "/original-a" in dialog.details.toPlainText()
        assert "/proposed-a" in dialog.details.toPlainText()
        assert dialog.details.isReadOnly()
        dialog.selection.setCurrentIndex(1)
        assert "sync-original-2" in dialog.details.toPlainText()
        dialog.recover.click()
        assert received == [second]
        assert dialog.result() == dialog.DialogCode.Accepted
    finally:
        dialog.close()


def test_empty_recovery_dialog_cannot_request_an_action(qapp):
    dialog = ReplacementRecoveryDialog(())
    received = []
    dialog.recover_requested.connect(received.append)
    try:
        assert not dialog.recover.isEnabled()
        assert dialog.selection.isHidden()
        assert dialog.details.isHidden()
        assert not dialog.details.toPlainText()
        dialog._recover()
        assert not received
    finally:
        dialog.close()


def test_recovery_dialog_has_czech_review_labels(qapp, record):
    set_active_language("cs")
    dialog = ReplacementRecoveryDialog((record,))
    try:
        assert dialog.windowTitle() == "Přerušená nahrazení relací"
        assert "Původní příkaz" in dialog.details.toPlainText()
        assert dialog.selection.accessibleName() == "Relace"
    finally:
        dialog.close()


@pytest.mark.parametrize("mode", ["demo", "busy", "declined"])
def test_recovery_cannot_start_without_available_ui_and_consent(qapp, monkeypatch, record, mode):
    host = SimpleNamespace(demo=mode == "demo", pending_action=mode == "busy")
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.No)
    DiagnosticsMixin.recover_interrupted_replacement(host, record)
    assert host.pending_action is (mode == "busy")


@pytest.mark.parametrize("verified,uncertain", [(True, False), (False, False), (False, True)])
def test_consented_recovery_keeps_reviewed_record_and_handles_verified_metadata(
    qapp, tmp_path, monkeypatch, record, verified, uncertain
):
    requests, refreshes, errors, logs = [], [], [], []
    committed_id = record.new_identifier if verified else "sync-restored"
    committed_metadata = {
        "session_prefs": {committed_id: {"note": "retained, committed note"}},
        "favorites": {"sync": [committed_id], "forward": []},
    }
    host = SimpleNamespace(
        demo=False,
        pending_action=False,
        client=SimpleNamespace(binary="mutagen", action_planner=object()),
        conf={"theme": "dark", "session_prefs": {record.session_identifier: {"note": "old UI"}}},
        favorites={"sync": {record.session_identifier}, "forward": set()},
        replacement_recovery_status=QLabel(),
        report_error=errors.append,
        add_log=logs.append,
        refresh=lambda **kwargs: refreshes.append(kwargs),
    )
    receipt = ReplacementReceipt(
        record.session_identifier,
        record.new_identifier if verified else None,
        verified,
        not verified,
        "sync-restored" if not verified and not uncertain else None,
        "Native result is uncertain" if uncertain else "",
        uncertain,
    )

    def submit(work, on_success, on_done):
        assert host.pending_action
        on_success(work())
        on_done()

    host.submit = submit
    backend = object()
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(diagnostics_controller, "settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(diagnostics_controller, "MutagenClient", lambda *args, **kwargs: object())
    monkeypatch.setattr(diagnostics_controller, "MutagenReplacementBackend", lambda *args: backend)
    monkeypatch.setattr(
        diagnostics_controller, "load_replacement_metadata", lambda _path: committed_metadata
    )

    def recover(root, identifier, actual_backend, **kwargs):
        requests.append((root, identifier, actual_backend, kwargs))
        return receipt

    monkeypatch.setattr(diagnostics_controller, "recover_replacement", recover)
    DiagnosticsMixin.recover_interrupted_replacement(host, record)
    assert requests[0][:3] == (tmp_path / "replacement-journal", record.session_identifier, backend)
    assert requests[0][3]["reviewed_record"] is record
    assert requests[0][3]["consent"] is True
    assert not host.pending_action
    assert refreshes == [{"force": True}]
    if uncertain:
        assert errors == [receipt.error]
        assert record.session_identifier in host.conf["session_prefs"]
        assert host.favorites["sync"] == {record.session_identifier}
    else:
        assert host.conf["session_prefs"] == committed_metadata["session_prefs"]
        assert host.conf["favorites"] == committed_metadata["favorites"]
        assert host.favorites["sync"] == {committed_id}
        assert host.conf["theme"] == "dark"
        assert not errors


def test_failed_recovery_inventory_is_visible_and_finishes_pending_state(
    qapp, tmp_path, monkeypatch
):
    errors = []
    host = SimpleNamespace(
        demo=False,
        replacement_recovery_status=QLabel(),
        report_error=errors.append,
    )

    def submit(work, _success, *, on_error, on_done):
        assert host._replacement_recovery_pending
        with pytest.raises(OSError, match="untrusted journal"):
            work()
        on_error("untrusted journal")
        on_done()

    host.submit = submit
    monkeypatch.setattr(diagnostics_controller, "settings_path", lambda: tmp_path / "settings.json")

    def fail(_root):
        raise OSError("untrusted journal")

    monkeypatch.setattr(diagnostics_controller, "pending_replacements", fail)
    DiagnosticsMixin.refresh_replacement_recovery(host, review=True)
    assert not host._replacement_recovery_pending
    assert "could not be read" in host.replacement_recovery_status.text()
    assert "untrusted journal" in errors[0]
