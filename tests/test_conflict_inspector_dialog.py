from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, get_ident
from types import SimpleNamespace
from weakref import ref

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QProcess, QRect
from PySide6.QtGui import QCloseEvent, QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
)

import mutaui.ui.conflict_inspector_dialog as dialog_module
from mutaui.domain.models import Endpoint, SessionIdentity, SessionSnapshot
from mutaui.services.conflict_recommendations import (
    ConflictChoiceRule,
    ConflictRecommendationPolicy,
)
from mutaui.services.remote_inspector import RemoteInspectionArtifact
from mutaui.ui.conflict_inspector_dialog import ConflictInspectorDialog


@pytest.fixture(autouse=True)
def _isolated_manual_recovery_scan(monkeypatch):
    # No dialog fixture may enumerate the host's actual recovery folders.
    monkeypatch.setattr(
        dialog_module,
        "scan_pending_manual_recovery",
        lambda: dialog_module.PendingManualRecoveryScan(()),
    )


def _app():
    return QApplication.instance() or QApplication([])


def _snapshot(
    tmp_path: Path,
    *,
    alpha: Endpoint | None = None,
    beta: Endpoint | None = None,
    conflicts: tuple[object, ...] = (({"root": "src/main.py"}),),
    config: dict[str, object] | None = None,
    stale_reason: str | None = None,
) -> SessionSnapshot:
    return SessionSnapshot(
        identity=SessionIdentity("sync", "sync-id", "Build tree"),
        native_config=config or {},
        alpha_or_source=alpha or Endpoint("local", str(tmp_path), path=str(tmp_path)),
        beta_or_destination=beta,
        state="conflicts",
        conflicts=conflicts,
        problems=(),
        counters={},
        measured_at=datetime(2026, 11, 13, tzinfo=UTC),
        stale_reason=stale_reason,
    )


def _dialog(tmp_path: Path, **kwargs):
    _app()
    return ConflictInspectorDialog((_snapshot(tmp_path, **kwargs),))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Choose an SSH private key", "Vybrat soukromý klíč SSH"),
        ("Inspect remote conflict copy", "Zkontrolovat vzdálenou kopii konfliktu"),
    ],
)
def test_remote_inspection_copy_has_czech_translations(monkeypatch, text, expected):
    monkeypatch.setattr(dialog_module, "active_language", lambda: "cs")

    assert dialog_module._text(text) == expected


def test_remote_inspection_consent_copy_keeps_target_and_scope_in_czech(monkeypatch):
    monkeypatch.setattr(dialog_module, "active_language", lambda: "cs")
    template = dialog_module._text(
        "Read this single conflict file over SSH/SFTP?\n\n{target}\n\n"
        "The host key must already be trusted in ~/.ssh/known_hosts. "
        "The copy is limited to 2 MiB and kept in a temporary folder until this window closes. "
        "No remote file is changed."
    )

    assert template.format(target="alice@example:2222/srv/src/main.py") == (
        "Číst tento jediný soubor konfliktu přes SSH/SFTP?\n\n"
        "alice@example:2222/srv/src/main.py\n\n"
        "Klíč hostitele už musí být důvěryhodný v ~/.ssh/known_hosts. "
        "Kopie má omezení 2 MiB a zůstane v dočasné složce, dokud toto okno nezavřete. "
        "Vzdálený soubor se nezmění."
    )


def _finish_recovery_scan(dialog):
    assert dialog._inspection_pool.waitForDone(5000), "Recovery scan did not finish"
    _app().processEvents()
    assert dialog._recovery_task is None, "Finished recovery scan did not deliver its result"
    assert dialog._recovery_connection is None


def test_interrupted_recovery_is_visible_with_paths(tmp_path, monkeypatch):
    _app()
    journal = tmp_path / "journal"
    journal.mkdir()
    record = {
        "session": "sync-id",
        "target": "/tmp/target",
        "quarantine": "/tmp/held",
        "proposal": "/tmp/proposal",
        "backup": "/tmp/backup",
        "proposal_device": "0",
        "proposal_inode": "0",
    }
    monkeypatch.setattr(
        dialog_module,
        "inspect_recovery_journal",
        lambda _path: dialog_module.RecoveryJournalInspection({"entry.json": record}, (), ()),
    )
    messages = []
    actions = []

    def capture_dialog(instance):
        messages.append(instance.findChild(QPlainTextEdit).toPlainText())
        actions.append([button.text() for button in instance.findChildren(QPushButton)])

    monkeypatch.setattr(
        QDialog,
        "exec",
        capture_dialog,
    )
    dialog = ConflictInspectorDialog((_snapshot(tmp_path),), recovery_path=journal)
    _finish_recovery_scan(dialog)
    assert not dialog.recovery_button.isHidden()
    dialog.recovery_button.click()
    assert "sync-id" in messages[0]
    assert "/tmp/target" in messages[0]
    assert "/tmp/held" in messages[0]
    assert "/tmp/backup" in messages[0]
    assert "Keep affected sessions paused" in messages[0]
    assert "Automatic recovery is not available" in messages[0]
    assert "Preparation interrupted before the proposed file was identified." in messages[0]
    assert actions == [["Close"]]


def test_unreadable_recovery_journal_shows_warning(tmp_path, monkeypatch):
    _app()
    journal = tmp_path / "journal"
    journal.mkdir()

    def fail(_path):
        raise OSError("read failed")

    monkeypatch.setattr(dialog_module, "inspect_recovery_journal", fail)
    dialog = ConflictInspectorDialog((_snapshot(tmp_path),), recovery_path=journal)
    _finish_recovery_scan(dialog)
    assert not dialog.recovery_status.isHidden()
    assert str(journal) in dialog.recovery_status.text()
    assert dialog.recovery_button.isHidden()


def test_closing_waits_for_recovery_scan(tmp_path, monkeypatch):
    import threading

    _app()
    journal = tmp_path / "journal"
    journal.mkdir()
    started, release = threading.Event(), threading.Event()
    main_thread = threading.get_ident()
    worker_threads = []

    def scan(_path):
        worker_threads.append(threading.get_ident())
        started.set()
        assert release.wait(5)
        return dialog_module.RecoveryJournalInspection({}, (), ())

    monkeypatch.setattr(dialog_module, "inspect_recovery_journal", scan)
    dialog = ConflictInspectorDialog((_snapshot(tmp_path),), recovery_path=journal)
    dialog.show()
    try:
        assert started.wait(2)
        assert not dialog.close()
    finally:
        release.set()
    _finish_recovery_scan(dialog)
    assert worker_threads and worker_threads[0] != main_thread
    assert not dialog.isVisible()


@pytest.mark.parametrize("outcome", ["success", "error"])
def test_recovery_task_survives_until_gui_delivery_then_releases_signals(
    tmp_path, monkeypatch, outcome
):
    app = _app()
    journal = tmp_path / "journal"
    journal.mkdir()
    started, release = Event(), Event()
    worker_threads, callback_threads = [], []
    gui_thread = get_ident()
    completed = ConflictInspectorDialog._recovery_completed

    def scan(_path):
        worker_threads.append(get_ident())
        started.set()
        assert release.wait(3)
        if outcome == "error":
            raise OSError("controlled recovery scan error")
        return dialog_module.RecoveryJournalInspection({}, (), ())

    def receive(dialog, records, error):
        callback_threads.append(get_ident())
        completed(dialog, records, error)

    monkeypatch.setattr(dialog_module, "inspect_recovery_journal", scan)
    monkeypatch.setattr(ConflictInspectorDialog, "_recovery_completed", receive)
    dialog = ConflictInspectorDialog((), recovery_path=journal)
    task_reference = ref(dialog._recovery_task)
    signals_reference = ref(dialog._recovery_task.signals)
    try:
        assert started.wait(2)
        release.set()
        # Finish the real worker before pumping the GUI. Only the dialog holds
        # the task alive while its queued result is waiting for delivery.
        assert dialog._inspection_pool.waitForDone(5000)
        assert task_reference() is not None
        assert callback_threads == []
        app.processEvents()
        assert dialog._recovery_task is None
        assert dialog._recovery_connection is None
        assert worker_threads and worker_threads[0] != gui_thread
        assert callback_threads == [gui_thread]
        assert dialog.recovery_status.isHidden() == (outcome == "success")
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert task_reference() is None
        assert signals_reference() is None
    finally:
        release.set()
        assert dialog._inspection_pool.waitForDone(5000)
        app.processEvents()
        dialog.close()
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)


def test_manual_recovery_scan_is_worker_owned_and_blocks_only_pending_manual_dispatch(tmp_path, monkeypatch):
    _app()
    monkeypatch.setattr(dialog_module, "MANUAL_RESOLUTION_ENABLED", True)
    journal = tmp_path / "journal"
    journal.mkdir()
    started, release = Event(), Event()
    worker_threads, dispatched = [], []
    gui_thread = get_ident()

    def scan_manual():
        worker_threads.append(get_ident())
        started.set()
        assert release.wait(5)
        return dialog_module.PendingManualRecoveryScan((
            dialog_module.PendingManualRecovery(tmp_path / "synthetic", "sync-id", "src/main.py", "alpha"),
        ))

    monkeypatch.setattr(dialog_module, "scan_pending_manual_recovery", scan_manual)
    monkeypatch.setattr(
        dialog_module, "inspect_recovery_journal",
        lambda _path: dialog_module.RecoveryJournalInspection({}, (), ()),
    )
    snapshot = _snapshot(
        tmp_path, beta=Endpoint("local", str(tmp_path), path=str(tmp_path)),
        config={"configuration": {"synchronizationMode": "two-way-safe"}},
    )
    dialog = ConflictInspectorDialog(
        (snapshot,), recovery_path=journal,
        on_manual_resolution=lambda record: dispatched.append(record) or False,
    )
    try:
        assert started.wait(2)
        assert not dialog.recovery_status.isHidden()
        assert "Checking interrupted" in dialog.recovery_status.text()
        assert not dialog.resolve_selected.isEnabled()
        assert dialog._selected() is not None
        assert dialog.copy_details_button.isEnabled()
        dialog._resolve_selected()
        assert dispatched == []
    finally:
        release.set()
    _finish_recovery_scan(dialog)
    assert worker_threads and worker_threads[0] != gui_thread
    assert "Interrupted conflict operations need review" in dialog.recovery_status.text()
    assert not dialog.recovery_button.isHidden()
    assert dialog.resolve_selected.isEnabled()
    dialog._resolve_selected()
    assert len(dispatched) == 1
    dialog.close()


@pytest.mark.parametrize("unavailable", ["journal", "manual"])
def test_independent_recovery_observations_preserve_available_rows(tmp_path, monkeypatch, unavailable):
    _app()
    monkeypatch.setattr(dialog_module, "MANUAL_RESOLUTION_ENABLED", True)
    journal = tmp_path / "journal"
    journal.mkdir()
    row = {"session": "synthetic"}
    manual = dialog_module.PendingManualRecovery(tmp_path / "manual", "sync-id")

    def read_journal(_path):
        if unavailable == "journal":
            raise OSError("synthetic journal failure")
        return dialog_module.RecoveryJournalInspection({"entry": row}, (), ())

    def read_manual():
        return dialog_module.PendingManualRecoveryScan((manual,), unavailable == "manual")

    monkeypatch.setattr(dialog_module, "inspect_recovery_journal", read_journal)
    monkeypatch.setattr(dialog_module, "scan_pending_manual_recovery", read_manual)
    dialog = ConflictInspectorDialog((), recovery_path=journal)
    _finish_recovery_scan(dialog)
    assert not dialog.recovery_button.isHidden()
    assert dialog._manual_recovery_directories == (manual,)
    if unavailable == "journal":
        assert "Recovery records could not be read" in dialog.recovery_status.text()
        assert str(journal) in dialog.recovery_status.text()
        assert dialog._recovery_records == {}
    else:
        assert "Temporary recovery folders could not all be checked" in dialog.recovery_status.text()
        assert dialog._recovery_records == {"entry": row}
    dialog.close()


def test_manual_recovery_without_configured_journal_has_no_invisible_scan(tmp_path, monkeypatch):
    _app()
    monkeypatch.setattr(dialog_module, "MANUAL_RESOLUTION_ENABLED", True)
    calls = []
    monkeypatch.setattr(dialog_module, "scan_pending_manual_recovery", lambda: calls.append(True))
    dialog = ConflictInspectorDialog((_snapshot(tmp_path),))
    assert dialog._recovery_task is None
    assert dialog._recovery_pending is False
    assert calls == []
    assert dialog.close()


def test_close_drains_manual_recovery_without_late_result_publication(tmp_path, monkeypatch):
    _app()
    monkeypatch.setattr(dialog_module, "MANUAL_RESOLUTION_ENABLED", True)
    journal = tmp_path / "journal"
    journal.mkdir()
    started, release = Event(), Event()

    def scan_manual():
        started.set()
        assert release.wait(5)
        return dialog_module.PendingManualRecoveryScan((
            dialog_module.PendingManualRecovery(tmp_path / "manual", "sync-id"),
        ))

    monkeypatch.setattr(dialog_module, "scan_pending_manual_recovery", scan_manual)
    monkeypatch.setattr(
        dialog_module, "inspect_recovery_journal",
        lambda _path: dialog_module.RecoveryJournalInspection({}, (), ()),
    )
    dialog = ConflictInspectorDialog((), recovery_path=journal)
    dialog.show()
    try:
        assert started.wait(2)
        pending_text = dialog.recovery_status.text()
        assert not dialog.close()
    finally:
        release.set()
    _finish_recovery_scan(dialog)
    assert not dialog.isVisible()
    assert dialog._manual_recovery_directories == ()
    assert dialog.recovery_status.text() == pending_text


def test_empty_conflict_dialog_and_recommendation_status_paths(tmp_path):
    dialog = _dialog(tmp_path, conflicts=(), config={"excludedConflicts": 2})
    assert dialog.table.rowCount() == 0
    assert dialog.table.isHidden()
    assert dialog.search.isHidden()
    assert dialog.details.isHidden()
    assert not dialog.manage_recommendations.isEnabled()
    assert dialog.manage_recommendations.text() == dialog_module._text("Advice rules…")
    assert dialog.manage_recommendations.accessibleName() == dialog_module._text(
        "Manage advice rules"
    )
    assert "settings location" in dialog.manage_recommendations.toolTip()
    assert any(
        "omitted 2 additional conflict(s)" in label.text() for label in dialog.findChildren(QLabel)
    )
    assert "disabled" in dialog.recommendation_status.text()
    assert dialog.resolve_selected.isHidden()
    assert not dialog.resolve_selected.isEnabled()
    dialog._show_details()
    dialog._manage_recommendations()


def test_empty_conflict_state_distinguishes_stale_from_confirmed_empty(tmp_path):
    unavailable = _dialog(tmp_path, conflicts=(), stale_reason="snapshot is stale")
    unavailable.show()
    _app().processEvents()
    assert unavailable.table.rowCount() == 0
    assert (
        unavailable.results_status.text()
        == "Current sync status is unavailable. Refresh sessions and try again."
    )
    assert unavailable.results_status.isVisible()
    assert unavailable.results_status.wordWrap()
    unavailable.close()

    empty = _dialog(tmp_path, conflicts=())
    empty.show()
    _app().processEvents()
    assert empty.table.rowCount() == 0
    assert (
        empty.results_status.text()
        == "No active file conflicts were reported in the available snapshots."
    )
    assert empty.results_status.isVisible()
    assert empty.results_status.wordWrap()
    empty.close()


def test_large_text_conflict_inspector_keeps_close_action_on_screen(tmp_path, monkeypatch):
    app = _app()
    previous_font = app.font()
    previous_style = app.styleSheet()
    app.setStyleSheet("")
    app.setFont(QFont("Sans Serif", 29))
    available = QRect(0, 0, 800, 800)
    screen = SimpleNamespace(availableGeometry=lambda: available)
    monkeypatch.setattr(QDialog, "screen", lambda _dialog: screen)
    dialog = _dialog(tmp_path)
    try:
        dialog.show()
        app.processEvents()
        close = next(
            button for button in dialog.findChildren(QPushButton) if button.text() == "Close"
        )
        scroll = dialog.findChild(QScrollArea)
        assert scroll is not None
        assert scroll.verticalScrollBar().maximum() > 0
        assert scroll.horizontalScrollBar().maximum() == 0
        assert dialog.width() <= available.width()
        assert dialog.height() <= available.height()
        assert close.isVisible()
        assert dialog.rect().contains(close.geometry())
    finally:
        dialog.close()
        app.setStyleSheet(previous_style)
        app.setFont(previous_font)


def test_conflict_filter_and_selection_populate_details(tmp_path):
    dialog = _dialog(
        tmp_path,
        conflicts=(
            {
                "root": "src/main.py",
                "alphaChanges": [{"path": "src/main.py", "old": None, "new": {}}],
                "betaChanges": [{"path": "src/main.py", "old": {}, "new": None}],
            },
            {"root": "docs/readme.md"},
        ),
    )
    assert dialog.table.rowCount() == 2
    dialog.table.selectRow(next(
        i for i in range(dialog.table.rowCount())
        if dialog.table.item(i, 0).text() == "docs/readme.md"
    ))
    dialog.search.setText("src/main.py")
    assert dialog.table.rowCount() == 1
    assert dialog._selected() is None
    dialog.table.selectRow(0)
    dialog._show_details()
    assert "Exact session identifier: sync-id" in dialog.details.toPlainText()
    assert "added" in dialog.details.toPlainText()
    dialog.search.setText("missing")
    assert dialog.table.rowCount() == 0
    assert not dialog.open_alpha.isEnabled()
    assert not dialog.inspect_beta.isEnabled()
    assert dialog._selected() is None


def test_manual_resolution_button_passes_exact_selection_when_platform_gate_is_enabled(
    tmp_path, monkeypatch
):
    _app()
    monkeypatch.setattr(dialog_module, "MANUAL_RESOLUTION_ENABLED", True)
    snapshot = _snapshot(
        tmp_path,
        beta=Endpoint("local", "beta", path=str(tmp_path / "beta")),
        config={"configuration": {"synchronizationMode": "two-way-safe"}},
    )
    selected = []
    dialog = ConflictInspectorDialog(
        (snapshot,), on_manual_resolution=lambda record: selected.append(record) or True
    )

    assert not dialog.resolve_selected.isHidden()
    assert dialog.resolve_selected.isEnabled()
    dialog._resolve_selected()

    assert selected[0].session_identifier == "sync-id"
    assert selected[0].relative_path == "src/main.py"
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_manual_resolution_button_explains_safety_gate(tmp_path, monkeypatch):
    _app()
    monkeypatch.setattr(dialog_module, "MANUAL_RESOLUTION_ENABLED", False)
    selected = []
    dialog = ConflictInspectorDialog(
        (_snapshot(tmp_path),), on_manual_resolution=lambda record: selected.append(record) or True
    )

    assert dialog.resolve_selected.isHidden()
    assert not dialog.resolve_selected.isEnabled()
    dialog._show_details()
    assert dialog.details.toPlainText().startswith(dialog_module.MANUAL_RESOLUTION_DISABLED_REASON)
    dialog._resolve_selected()
    assert selected == []


def test_local_conflict_open_requires_contained_existing_path(tmp_path, monkeypatch):
    root = tmp_path / "sync"
    root.mkdir()
    target = root / "src" / "main.py"
    target.parent.mkdir()
    target.write_text("local", encoding="utf-8")
    dialog = _dialog(
        tmp_path,
        alpha=Endpoint("local", str(root), path=str(root)),
        conflicts=(({"root": "src/main.py"}),),
    )
    opened = []
    monkeypatch.setattr(dialog_module.QDesktopServices, "openUrl", lambda url: opened.append(url))
    dialog._open_selected("alpha")
    assert len(opened) == 1

    monkeypatch.setattr(dialog_module, "active_language", lambda: "cs")
    messages = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args))
    dialog._open_selected("beta")
    assert messages[-1][1:] == (
        "Nedostupné",
        "Místní cesta konfliktu není dostupná.",
    )


def test_remote_endpoint_and_inspection_cancel_guards(tmp_path, monkeypatch):
    ssh = Endpoint("ssh", "alice@example:/srv", host="example", user="alice", path="/srv")
    dialog = _dialog(tmp_path, beta=ssh, conflicts=(({"root": "src/main.py"}),))
    record = dialog._selected()
    assert record is not None
    assert dialog._remote_endpoint(record, "beta") is None
    assert dialog._remote_endpoint(record, "alpha") is None
    dialog_with_audit = ConflictInspectorDialog(
        (_snapshot(tmp_path, beta=ssh),), audit_path=tmp_path / "audit.jsonl"
    )
    audited_record = dialog_with_audit._selected()
    assert audited_record is not None
    assert dialog_with_audit._remote_endpoint(audited_record, "beta") == ssh

    dialog._inspect_selected_remote("beta")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args: ("", ""))
    dialog_with_audit._inspect_selected_remote("beta")
    assert dialog_with_audit._inspection_task is None
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args: ("/tmp/key", ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.No)
    dialog_with_audit._inspect_selected_remote("beta")
    assert dialog_with_audit._inspection_task is None


@pytest.mark.parametrize(
    ("host", "user", "path", "audit_path"),
    [
        (None, "alice", "/srv", "audit"),
        ("example", None, "/srv", "audit"),
        ("example", "alice", None, "audit"),
        ("example", "alice", "/srv", None),
    ],
)
def test_remote_endpoint_rejects_incomplete_or_stale_target(tmp_path, host, user, path, audit_path):
    endpoint = Endpoint("ssh", "incomplete", host=host, user=user, path=path)
    snapshot = _snapshot(tmp_path, beta=endpoint)
    dialog = ConflictInspectorDialog(
        (snapshot,), audit_path=tmp_path / audit_path if audit_path else None
    )

    record = dialog._selected()
    assert record is not None
    assert dialog._remote_endpoint(record, "beta") is None


def test_remote_endpoint_rejects_stale_snapshot_for_existing_conflict_record(tmp_path):
    ssh = Endpoint("ssh", "alice@example:/srv", host="example", user="alice", path="/srv")
    current = _snapshot(tmp_path, beta=ssh)
    dialog = ConflictInspectorDialog((current,), audit_path=tmp_path / "audit.jsonl")
    record = dialog._selected()
    assert record is not None
    dialog._snapshots[record.session_identifier] = _snapshot(
        tmp_path, beta=ssh, stale_reason="snapshot is stale"
    )

    assert dialog._remote_endpoint(record, "beta") is None


@pytest.mark.parametrize(
    ("language", "expected_title"),
    [("en", "Remote inspection"), ("cs", "Vzdálená kontrola")],
)
def test_inspection_completion_handles_error_unexpected_and_changed_target(
    tmp_path, monkeypatch, language, expected_title
):
    dialog = _dialog(tmp_path, conflicts=({"root": "a.txt"}, {"root": "b.txt"}))
    monkeypatch.setattr(dialog_module, "active_language", lambda: language)
    messages = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: messages.append(args))
    first = dialog._selected()
    assert first.relative_path == "a.txt"
    dialog._inspection_target = (first.session_identifier, first.relative_path)
    dialog._inspection_completed(None, RuntimeError("network failed"))
    assert messages[0][1] == expected_title
    assert messages[0][2] == "network failed"

    dialog.table.selectRow(1)
    current = dialog._selected()
    assert current.relative_path == "b.txt"
    dialog._inspection_completed(None, RuntimeError("obsolete failure"))
    assert len(messages) == 1, "an obsolete inspection must not warn over the current conflict"
    assert dialog._selected() is current

    dialog._inspection_target = (current.session_identifier, current.relative_path)
    dialog._inspection_completed(None, RuntimeError("current failure"))
    assert len(messages) == 2
    assert messages[1][1] == expected_title
    assert messages[1][2] == "current failure"
    dialog._inspection_completed(object(), None)
    assert dialog._remote_artifact is None

    temp = TemporaryDirectory()
    artifact_path = Path(temp.name) / "copy"
    artifact_path.write_text("remote", encoding="utf-8")
    artifact = RemoteInspectionArtifact(
        artifact_path, "/srv/main.py", 6, "digest", True, None, "host-key", temp
    )
    dialog._inspection_target = ("different-id", "other.py")
    dialog._inspection_completed(artifact, None)
    assert dialog._remote_artifact is None
    assert not artifact_path.exists()


def test_remote_copy_compare_guards_and_diff_lifecycle(tmp_path, monkeypatch):
    dialog = _dialog(tmp_path)
    messages = []
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: messages.append("info"))
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: messages.append("warning"))
    dialog._open_remote_copy()
    dialog._compare_remote_with_local()
    assert messages == []

    dialog._diff_process = None
    dialog._close_pending = False
    dialog._diff_finished()
    dialog._diff_error(QProcess.ProcessError.FailedToStart)
    assert messages == []


def test_external_diff_unavailable_copy_message_is_localized(tmp_path, monkeypatch):
    ssh = Endpoint("ssh", "alice@example:/srv", host="example", user="alice", path="/srv")
    dialog = _dialog(tmp_path, alpha=ssh, beta=ssh)
    temporary = TemporaryDirectory()
    remote_path = Path(temporary.name) / "remote"
    remote_path.write_text("remote", encoding="utf-8")
    dialog._remote_artifact = RemoteInspectionArtifact(
        remote_path, "/remote", 6, "hash", True, None, "key", temporary
    )
    dialog._remote_artifact_side = "alpha"
    record = dialog._selected()
    assert record is not None
    dialog._remote_artifact_target = (record.session_identifier, record.relative_path)
    monkeypatch.setattr(dialog_module, "active_language", lambda: "cs")
    messages = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args))

    dialog._compare_remote_with_local()

    assert messages[-1][1:] == (
        "Externí porovnání není dostupné",
        "Porovnání vyžaduje jeden vzdálený SSH a jeden místní koncový bod.",
    )
    dialog._remote_artifact.close()


def test_external_diff_file_picker_title_is_localized(tmp_path, monkeypatch):
    ssh = Endpoint("ssh", "alice@example:/srv", host="example", user="alice", path="/srv")
    root = tmp_path / "local"
    target = root / "src" / "main.py"
    target.parent.mkdir(parents=True)
    target.write_text("local", encoding="utf-8")
    dialog = _dialog(
        tmp_path,
        alpha=ssh,
        beta=Endpoint("local", str(root), path=str(root)),
    )
    temporary = TemporaryDirectory()
    remote_path = Path(temporary.name) / "remote"
    remote_path.write_text("remote", encoding="utf-8")
    dialog._remote_artifact = RemoteInspectionArtifact(
        remote_path, "/remote", 6, "hash", True, None, "key", temporary
    )
    dialog._remote_artifact_side = "alpha"
    record = dialog._selected()
    assert record is not None
    dialog._remote_artifact_target = (record.session_identifier, record.relative_path)
    monkeypatch.setattr(dialog_module, "active_language", lambda: "cs")
    titles = []
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda _parent, title, *_args: (titles.append(title) or "", ""),
    )

    dialog._compare_remote_with_local()

    assert titles == ["Vybrat externí nástroj pro porovnání"]
    dialog._remote_artifact.close()


def test_compare_does_not_use_old_artifact_after_selection_changes_in_picker(tmp_path, monkeypatch):
    root = tmp_path / "local"
    root.mkdir()
    (root / "a.txt").write_text("a", encoding="utf-8")
    (root / "b.txt").write_text("b", encoding="utf-8")
    ssh = Endpoint("ssh", "alice@example:/srv", host="example", user="alice", path="/srv")
    dialog = _dialog(
        tmp_path,
        alpha=ssh,
        beta=Endpoint("local", str(root), path=str(root)),
        conflicts=({"root": "a.txt"}, {"root": "b.txt"}),
    )
    temporary = TemporaryDirectory()
    remote_path = Path(temporary.name) / "remote"
    remote_path.write_text("remote", encoding="utf-8")
    dialog._remote_artifact = RemoteInspectionArtifact(
        remote_path, "/srv/a.txt", 6, "hash", True, None, "key", temporary
    )
    dialog._remote_artifact_side = "alpha"
    dialog._remote_artifact_target = ("sync-id", "a.txt")
    dialog.table.selectRow(0)

    def choose_other_conflict(*_args):
        dialog.table.selectRow(1)
        return "fake-diff", ""

    monkeypatch.setattr(QFileDialog, "getOpenFileName", choose_other_conflict)
    monkeypatch.setattr(
        dialog_module,
        "copy_local_conflict_for_diff",
        lambda *_args, **_kwargs: pytest.fail("Selection changed; no local copy should be created"),
    )
    try:
        dialog._compare_remote_with_local()
        assert dialog._diff_process is None
        assert not dialog.compare_remote_local.isEnabled()
        assert remote_path.exists()
    finally:
        dialog.close()


@pytest.mark.parametrize("change", ["resolved-path", "endpoint", "unchanged"])
def test_compare_revalidates_exact_endpoint_path_after_picker(tmp_path, monkeypatch, change):
    root = tmp_path / "local"
    original = root / "src" / "main.py"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"local")
    other = root / "other.py"
    other.write_bytes(b"other")
    ssh = Endpoint("ssh", "alice@example:/srv", host="example", user="alice", path="/srv")
    local = Endpoint("local", str(root), path=str(root))
    dialog = _dialog(
        tmp_path, alpha=ssh, beta=local, conflicts=({"root": "src/main.py"},)
    )
    temporary = TemporaryDirectory()
    remote_path = Path(temporary.name) / "remote"
    remote_path.write_bytes(b"remote")
    artifact = RemoteInspectionArtifact(
        remote_path, "/srv/src/main.py", 6, "hash", True, None, "key", temporary
    )
    dialog._remote_artifact = artifact
    dialog._remote_artifact_side = "alpha"
    record = dialog._selected()
    assert record is not None
    dialog._remote_artifact_target = (record.session_identifier, record.relative_path)
    observed = [original]
    calls = []
    messages = []
    monkeypatch.setattr(
        dialog_module,
        "safe_local_conflict_path",
        lambda endpoint, relative: observed[0],
    )

    def choose(_parent, *_args):
        if change == "resolved-path":
            observed[0] = other
        elif change == "endpoint":
            dialog._snapshots[record.session_identifier] = _snapshot(
                tmp_path,
                alpha=ssh,
                beta=Endpoint("local", str(other.parent / "new"), path=str(other.parent / "new")),
            )
        return "fake-diff", ""

    def fake_copy(*args, **kwargs):
        calls.append((args, kwargs))
        raise OSError("Synthetic copy refusal")

    monkeypatch.setattr(QFileDialog, "getOpenFileName", choose)
    monkeypatch.setattr(dialog_module, "copy_local_conflict_for_diff", fake_copy)
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: messages.append(_args[-1]))
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: messages.append(_args[-1]))
    try:
        dialog._compare_remote_with_local()
        assert dialog._diff_process is None
        if change == "unchanged":
            assert len(calls) == 1
            assert calls[0][0] == (str(root), "src/main.py")
            assert calls[0][1]["expected_source"] == original
            assert calls[0][1]["max_bytes"] == 2 * 1024 * 1024
        else:
            assert calls == []
            assert messages == [
                dialog_module._text("The exact native conflict changed; refresh first.")
            ]
    finally:
        dialog.close()


def test_recommendation_policy_load_and_advice_are_exact_and_manual(tmp_path):
    rule = ConflictChoiceRule("rule1", "src/main.py", "alpha", "Prefer reviewed source")
    policy = ConflictRecommendationPolicy((rule,), enabled=True)
    dialog = ConflictInspectorDialog((_snapshot(tmp_path),), recommendation_policy=policy)
    assert "Exact-path advice is enabled" in dialog.recommendation_status.text()
    assert "ADVISORY ONLY" in dialog.details.toPlainText()
    assert "Preferred side: ALPHA" in dialog.details.toPlainText()

    invalid_policy = tmp_path / "invalid-policy.json"
    invalid_policy.write_text("not json", encoding="utf-8")
    failed = ConflictInspectorDialog((_snapshot(tmp_path),), recommendation_path=invalid_policy)
    assert "could not be loaded" in failed.recommendation_status.text()


def test_recommendation_manager_cancel_save_and_write_failure(tmp_path, monkeypatch):
    policy_path = tmp_path / "recommendations.json"
    messages = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: messages.append("warning"))

    dialog = ConflictInspectorDialog((_snapshot(tmp_path),), recommendation_path=policy_path)
    manager_class = dialog_module.ConflictRecommendationsDialog
    monkeypatch.setattr(manager_class, "exec", lambda self: QDialog.DialogCode.Rejected)
    dialog._manage_recommendations()
    assert not policy_path.exists()

    def author_and_save(manager):
        manager.path_input.setText("src/main.py")
        manager.reason_input.setText("Review BETA")
        manager.side_input.setCurrentIndex(manager.side_input.findData("beta"))
        manager.add_button.click()
        manager.enabled_checkbox.setChecked(True)
        manager.accept()
        return manager.result()

    monkeypatch.setattr(manager_class, "exec", author_and_save)
    original_save = dialog_module.save_recommendation_policy
    monkeypatch.setattr(
        dialog_module,
        "save_recommendation_policy",
        lambda *_args: (_ for _ in ()).throw(OSError("disk full")),
    )
    dialog._manage_recommendations()
    assert messages == ["warning"]
    assert not policy_path.exists()
    assert not dialog._recommendation_policy.enabled

    monkeypatch.setattr(dialog_module, "save_recommendation_policy", original_save)
    dialog._manage_recommendations()
    assert policy_path.is_file()
    assert dialog._recommendation_policy.enabled
    assert "Exact-path advice is enabled" in dialog.recommendation_status.text()


def test_inspection_completion_success_replaces_artifact_and_close_cleans(tmp_path):
    root = tmp_path / "sync"
    target = root / "src" / "main.py"
    target.parent.mkdir(parents=True)
    target.write_text("local copy", encoding="utf-8")
    snapshot = _snapshot(
        tmp_path,
        alpha=Endpoint("local", str(root), path=str(root)),
        conflicts=(({"root": "src/main.py"}),),
    )
    dialog = ConflictInspectorDialog((snapshot,))

    old_temp = TemporaryDirectory()
    old_path = Path(old_temp.name) / "old"
    old_path.write_text("old", encoding="utf-8")
    old_artifact = RemoteInspectionArtifact(old_path, "/old", 3, "old", True, None, "key", old_temp)
    new_temp = TemporaryDirectory()
    new_path = Path(new_temp.name) / "remote"
    new_path.write_text("remote", encoding="utf-8")
    new_artifact = RemoteInspectionArtifact(
        new_path, "/remote", 6, "new", False, 1, "key", new_temp
    )
    dialog._remote_artifact = old_artifact
    dialog._inspection_target = ("sync-id", "src/main.py")
    dialog._inspection_side = "beta"
    dialog._inspection_completed(new_artifact, None)

    assert not old_path.exists()
    assert dialog._remote_artifact is new_artifact
    assert dialog.open_remote_copy.isEnabled()
    assert dialog.compare_remote_local.isEnabled()

    dialog.closeEvent(QCloseEvent())
    assert dialog._remote_artifact is None
    assert not new_path.exists()


@pytest.mark.parametrize("artifact_result", ["artifact", "unexpected"])
def test_pending_close_finishes_after_inspection_and_cleans_artifact(tmp_path, artifact_result):
    dialog = _dialog(tmp_path)
    temporary = TemporaryDirectory()
    artifact_path = Path(temporary.name) / "copy"
    artifact_path.write_text("remote", encoding="utf-8")
    artifact = RemoteInspectionArtifact(
        artifact_path, "/remote", 6, "hash", True, None, "key", temporary
    )
    completed = []
    dialog.close = lambda: completed.append(True)
    dialog._close_pending = True

    result = artifact if artifact_result == "artifact" else object()
    dialog._inspection_completed(result, None)

    assert completed == [True]
    assert artifact_path.exists() is (artifact_result == "unexpected")
    assert dialog._remote_artifact is None
    artifact.close()


@pytest.mark.parametrize("result_kind", ["cancelled", "late_artifact"])
def test_dialog_close_cancels_running_remote_worker_and_discards_late_result(
    tmp_path, monkeypatch, result_kind
):
    import threading

    from mutaui.services.remote_inspector import RemoteInspectionCancelled

    _app()
    entered = threading.Event()
    passed_events = []
    warnings = []
    temporary = TemporaryDirectory()
    artifact_path = Path(temporary.name) / "copy"
    artifact_path.write_text("late remote copy", encoding="utf-8")
    artifact = RemoteInspectionArtifact(
        artifact_path, "/srv/src/main.py", 16, "hash", True, None, "key", temporary
    )

    class ControlledInspector:
        def inspect(self, _request, *, consent, cancel_event):
            assert consent
            passed_events.append(cancel_event)
            entered.set()
            assert cancel_event.wait(2)
            if result_kind == "cancelled":
                raise RemoteInspectionCancelled("cancelled")
            return artifact

    monkeypatch.setattr(dialog_module, "ParamikoRemoteInspector", ControlledInspector)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args: (str(tmp_path / "key"), ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append("warning"))
    ssh = Endpoint("ssh", "alice@example:/srv", host="example", user="alice", path="/srv")
    dialog = ConflictInspectorDialog(
        (_snapshot(tmp_path, beta=ssh),), audit_path=tmp_path / "audit.jsonl"
    )
    dialog.show()
    try:
        dialog._inspect_selected_remote("beta")
        task = dialog._inspection_task
        assert task is not None
        assert entered.wait(1)
        assert dialog.close() is False
        assert task.cancel_event.is_set()
        for _ in range(100):
            if dialog._inspection_task is None:
                break
            QTest.qWait(10)
        assert dialog._inspection_task is None
        assert passed_events == [task.cancel_event]
        assert task.signals is None and task.request is None
        assert not warnings
        assert not dialog.isVisible()
        assert dialog._remote_artifact is None
        if result_kind == "late_artifact":
            assert not artifact_path.exists()
    finally:
        if dialog._inspection_task is not None:
            dialog._inspection_task.cancel_event.set()
        assert dialog._inspection_pool.waitForDone(2000)
        artifact.close()
        dialog.close()


def test_compare_remote_copy_rejects_missing_local_and_reports_copy_errors(
    tmp_path, monkeypatch, request
):
    ssh = Endpoint("ssh", "alice@example:/srv", host="example", user="alice", path="/srv")
    remote_only = _dialog(tmp_path, alpha=ssh, conflicts=(({"root": "src/main.py"}),))
    temp = TemporaryDirectory()
    remote = Path(temp.name) / "remote"
    remote.write_text("remote", encoding="utf-8")
    artifact = RemoteInspectionArtifact(remote, "/srv/main.py", 6, "hash", True, None, "key", temp)
    request.addfinalizer(artifact.close)
    remote_only._remote_artifact = artifact
    remote_only._remote_artifact_side = "alpha"
    record = remote_only._selected()
    assert record is not None
    remote_only._remote_artifact_target = (record.session_identifier, record.relative_path)

    messages = []
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: messages.append("info"))
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: messages.append("warning"))
    remote_only._compare_remote_with_local()
    assert messages == ["info"]

    root = tmp_path / "local"
    target = root / "src" / "main.py"
    target.parent.mkdir(parents=True)
    target.write_text("local", encoding="utf-8")
    local_remote = _dialog(
        tmp_path,
        alpha=ssh,
        beta=Endpoint("local", str(root), path=str(root)),
        conflicts=(({"root": "src/main.py"}),),
    )
    local_remote._remote_artifact = artifact
    local_remote._remote_artifact_side = "alpha"
    record = local_remote._selected()
    assert record is not None
    local_remote._remote_artifact_target = (record.session_identifier, record.relative_path)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args: ("", ""))
    local_remote._compare_remote_with_local()
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *_args: ("diff-tool", ""),
    )
    monkeypatch.setattr(
        dialog_module,
        "copy_local_conflict_for_diff",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("copy failed")),
    )
    local_remote._compare_remote_with_local()
    assert messages == ["info", "warning"]


@pytest.mark.parametrize("started", [True, False])
def test_external_diff_process_start_is_reported_and_owned(tmp_path, monkeypatch, started):
    _app()
    local_root = tmp_path / "local"
    local_file = local_root / "src" / "main.py"
    local_file.parent.mkdir(parents=True)
    local_file.write_text("local", encoding="utf-8")
    ssh = Endpoint("ssh", "alice@example:/srv", host="example", user="alice", path="/srv")
    local = Endpoint("local", str(local_root), path=str(local_root))
    dialog = ConflictInspectorDialog(
        (_snapshot(tmp_path, alpha=ssh, beta=local),), audit_path=tmp_path / "audit.jsonl"
    )
    remote_temp = TemporaryDirectory()
    remote_path = Path(remote_temp.name) / "remote.py"
    remote_path.write_text("remote", encoding="utf-8")
    dialog._remote_artifact = RemoteInspectionArtifact(
        remote_path, "/srv/src/main.py", 6, "hash", True, None, "key", remote_temp
    )
    dialog._remote_artifact_side = "alpha"
    record = dialog._selected()
    assert record is not None
    dialog._remote_artifact_target = (record.session_identifier, record.relative_path)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args: ("fake-diff", ""))
    monkeypatch.setattr(
        dialog_module,
        "external_diff_arguments",
        lambda executable, left, right: [executable, "--", str(left), str(right)],
    )

    class Signal:
        def connect(self, callback):
            self.callback = callback

        def emit(self, *args):
            self.callback(*args)

    class Process:
        ProcessState = QProcess.ProcessState

        def __init__(self, _parent):
            self.finished = Signal()
            self.errorOccurred = Signal()
            self.program = None
            self.arguments = None
            self.started = False

        def setProgram(self, program):
            self.program = program

        def setArguments(self, arguments):
            self.arguments = arguments

        def start(self):
            self.started = True
            if not started:
                self.errorOccurred.emit(QProcess.ProcessError.FailedToStart)

        def state(self):
            return QProcess.ProcessState.Running if started else QProcess.ProcessState.NotRunning

        def waitForStarted(self, _timeout):
            pytest.fail("External diff startup must not block the GUI thread")

    monkeypatch.setattr(dialog_module, "QProcess", Process)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))

    dialog._compare_remote_with_local()

    if started:
        assert dialog._diff_process is not None
        assert dialog._diff_process.program == "fake-diff"
        assert dialog._diff_process.started
        assert warnings == []
        process = dialog._diff_process
        assert not dialog.compare_remote_local.isEnabled()
        assert not dialog.inspect_alpha.isEnabled()
        assert "Close the external diff tool" in dialog.preview_status.text()
        dialog._compare_remote_with_local()
        dialog._inspect_selected_remote("alpha")
        assert dialog._diff_process is process
        assert dialog._inspection_task is None
        process.finished.emit()
        assert dialog._diff_process is None
        assert dialog.compare_remote_local.isEnabled()
        assert dialog.inspect_alpha.isEnabled()
        monkeypatch.setattr(dialog_module, "active_language", lambda: "cs")
        dialog._compare_remote_with_local()
        replacement = dialog._diff_process
        assert replacement is not None and replacement is not process
        assert process.arguments[-1] != replacement.arguments[-1]
        assert Path(process.arguments[-1]).read_text(encoding="utf-8") == "local"
        assert Path(replacement.arguments[-1]).read_text(encoding="utf-8") == "local"
        assert "zavřete externí porovnávací nástroj" in dialog.preview_status.text()
        process.finished.emit()
        assert dialog._diff_process is replacement
        replacement.finished.emit()
        assert dialog._diff_process is None
    else:
        assert dialog._diff_process is None
        assert warnings == ["The selected diff tool failed to start."]
    dialog._remote_artifact.close()


def test_inspection_approval_starts_bounded_task_and_rejects_incomplete_endpoint(
    tmp_path, monkeypatch
):
    ssh = Endpoint("ssh", "alice@example:/srv", host="example", user="alice", path="/srv")
    dialog = ConflictInspectorDialog(
        (_snapshot(tmp_path, beta=ssh),), audit_path=tmp_path / "audit.jsonl"
    )
    started = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args: ("/tmp/key", ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(dialog._inspection_pool, "start", lambda task: started.append(task))

    dialog._inspect_selected_remote("beta")

    assert len(started) == 1
    assert started[0] is dialog._inspection_task
    assert dialog._inspection_task.request.hostname == "example"
    assert dialog._inspection_task.request.relative_path == "src/main.py"

    incomplete = _dialog(tmp_path)
    monkeypatch.setattr(
        incomplete,
        "_remote_endpoint",
        lambda *_args: Endpoint("ssh", "incomplete", user="alice", path="/srv"),
    )
    incomplete._audit_path = tmp_path / "audit.jsonl"
    incomplete._inspect_selected_remote("beta")
    assert incomplete._inspection_task is None


def test_completion_without_selected_conflict_and_remote_copy_open(tmp_path, monkeypatch):
    empty = _dialog(tmp_path, conflicts=())
    empty._inspection_completed(None, None)
    assert empty._remote_artifact is None

    dialog = _dialog(tmp_path)
    temporary = TemporaryDirectory()
    remote_path = Path(temporary.name) / "remote"
    remote_path.write_text("remote", encoding="utf-8")
    artifact = RemoteInspectionArtifact(
        remote_path, "/remote", 6, "hash", True, None, "key", temporary
    )
    selected = dialog._selected()
    assert selected is not None
    dialog._inspection_target = (selected.session_identifier, selected.relative_path)
    dialog._inspection_side = "alpha"
    dialog._inspection_completed(artifact, None)
    assert dialog._remote_artifact is artifact
    dialog._remote_artifact = artifact
    opened = []
    monkeypatch.setattr(dialog_module.QDesktopServices, "openUrl", lambda url: opened.append(url))
    dialog._open_remote_copy()
    assert len(opened) == 1
    artifact.close()


@pytest.mark.parametrize(
    ("language", "expected_title", "expected_message"),
    [
        ("en", "External diff", "The selected diff tool failed to start."),
        (
            "cs",
            "Externí porovnání",
            "Vybraný nástroj pro porovnání se nepodařilo spustit.",
        ),
    ],
)
def test_diff_close_and_error_paths_defer_dialog_close(
    tmp_path, monkeypatch, language, expected_title, expected_message
):
    dialog = _dialog(tmp_path)
    monkeypatch.setattr(dialog_module, "active_language", lambda: language)
    closed = []
    warnings = []
    dialog.close = lambda: closed.append(True)
    dialog._close_pending = True
    dialog._diff_process = object()
    dialog._diff_finished()
    assert closed == [True]

    class Process:
        def state(self):
            return QProcess.ProcessState.NotRunning

    dialog._diff_process = Process()
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append((args[1], args[2])))
    dialog._close_pending = False
    dialog._diff_error(QProcess.ProcessError.FailedToStart)
    assert warnings == [(expected_title, expected_message)]
    assert closed == [True]

    dialog._diff_process = Process()
    dialog._close_pending = True
    dialog._diff_error(QProcess.ProcessError.FailedToStart)
    assert warnings == [(expected_title, expected_message)] * 2
    assert closed == [True, True]


def test_close_event_defers_while_inspection_or_diff_is_active(tmp_path):
    dialog = _dialog(tmp_path)

    class Event:
        ignored = False

        def ignore(self):
            self.ignored = True

    event = Event()
    from threading import Event as Cancellation
    from types import SimpleNamespace

    cancel_event = Cancellation()
    dialog._inspection_task = SimpleNamespace(cancel_event=cancel_event)
    dialog.closeEvent(event)
    assert event.ignored
    assert dialog._close_pending
    assert cancel_event.is_set()

    class Process:
        def state(self):
            return QProcess.ProcessState.Running

    dialog._inspection_task = None
    dialog._diff_process = Process()
    event = Event()
    dialog.closeEvent(event)
    assert event.ignored
