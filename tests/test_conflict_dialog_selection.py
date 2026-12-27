from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QPushButton, QScrollArea

from mutaui.domain.models import Endpoint, SessionIdentity, SessionSnapshot
from mutaui.services.conflict_recommendations import ConflictRecommendationPolicy
from mutaui.services.remote_inspector import RemoteInspectionArtifact
from mutaui.ui.conflict_inspector_dialog import ConflictInspectorDialog
from mutaui.ui.conflict_recommendations_dialog import ConflictRecommendationsDialog
from mutaui.ui.styles.main_stylesheet import CSS


def _snapshot(tmp_path):
    return SessionSnapshot(
        identity=SessionIdentity("sync", "sync-id", "Build tree"),
        native_config={},
        alpha_or_source=Endpoint("local", str(tmp_path), path=str(tmp_path)),
        beta_or_destination=None,
        state="conflicts",
        conflicts=({"root": "a.txt"}, {"root": "b.txt"}),
        problems=(),
        counters={},
        measured_at=datetime(2026, 11, 13, tzinfo=UTC),
    )


def test_filter_preserves_selection_and_preview_stays_with_its_conflict(tmp_path):
    app = QApplication.instance() or QApplication([])
    dialog = ConflictInspectorDialog((_snapshot(tmp_path),))
    try:
        dialog.table.selectRow(1)
        dialog.search.setText("sync-id")
        assert dialog._selected().relative_path == "b.txt"

        temporary = TemporaryDirectory()
        artifact_path = Path(temporary.name) / "b.txt"
        artifact_path.write_text("remote", encoding="utf-8")
        artifact = RemoteInspectionArtifact(
            artifact_path, "/remote/b.txt", 6, "hash", True, None, "key", temporary
        )
        dialog._inspection_target = ("sync-id", "b.txt")
        dialog._inspection_side = "beta"
        dialog._inspection_completed(artifact, None)
        assert dialog.open_remote_copy.isEnabled()

        dialog.search.setText("a.txt")
        assert dialog._selected() is None
        assert not dialog.open_remote_copy.isEnabled()
        assert not dialog.compare_remote_local.isEnabled()
        assert str(artifact_path) not in dialog.details.toPlainText()

        dialog.search.setText("b.txt")
        assert dialog._selected() is None
        assert not dialog.open_remote_copy.isEnabled()
        dialog.table.selectRow(0)
        assert dialog._selected().relative_path == "b.txt"
        assert dialog.open_remote_copy.isEnabled()
        assert str(artifact_path) in dialog.details.toPlainText()

        dialog.search.setText("no match")
        assert dialog.table.rowCount() == 0
        assert dialog.details.toPlainText() == ""
        dialog.clear_filters.click()
        assert dialog.table.rowCount() == 2
        assert dialog._selected() is None
        assert dialog.details.toPlainText() == ""
        assert not dialog.open_remote_copy.isEnabled()
        assert not dialog.clear_filters.isEnabled()
    finally:
        dialog.close()
        app.processEvents()


def test_missing_native_path_never_enables_file_actions(tmp_path):
    app = QApplication.instance() or QApplication([])
    (tmp_path / "(path unavailable)").touch()
    snapshot = replace(
        _snapshot(tmp_path),
        conflicts=({"alphaChanges": []},),
        beta_or_destination=Endpoint(
            "ssh", "alice@example:/srv", host="example", user="alice", path="/srv"
        ),
    )
    dialog = ConflictInspectorDialog(
        (snapshot,), audit_path=tmp_path / "audit.jsonl", on_manual_resolution=lambda _: True
    )
    try:
        assert dialog.table.rowCount() == 1
        assert not dialog.open_alpha.isEnabled()
        assert not dialog.inspect_beta.isEnabled()
        assert not dialog.resolve_selected.isEnabled()
    finally:
        dialog.close()
        app.processEvents()


def test_wrapped_conflict_actions_leave_room_for_the_footer():
    app = QApplication.instance() or QApplication([])
    previous_style = app.styleSheet()
    app.setStyleSheet(CSS)
    dialog = ConflictInspectorDialog((), on_manual_resolution=lambda _: True)
    try:
        dialog.resize(620, 460)
        dialog.show()
        app.processEvents()
        scroll = dialog.findChild(QScrollArea)
        content = scroll.widget()
        content_buttons = [
            button
            for button in dialog.findChildren(QPushButton)
            if button.isVisible() and content.isAncestorOf(button)
        ]
        footer_buttons = [
            button
            for button in dialog.findChildren(QPushButton)
            if button.isVisible() and not content.isAncestorOf(button)
        ]
        content_positions = [
            QRect(button.mapTo(content, QPoint()), button.size()) for button in content_buttons
        ]
        footer_positions = [
            QRect(button.mapTo(dialog, QPoint()), button.size()) for button in footer_buttons
        ]
        assert all(content.rect().contains(rect) for rect in content_positions)
        assert all(dialog.rect().contains(rect) for rect in footer_positions)
        assert all(not scroll.geometry().intersects(rect) for rect in footer_positions)
        for positions in (content_positions, footer_positions):
            for index, rect in enumerate(positions):
                assert all(not rect.intersects(other) for other in positions[index + 1 :])
    finally:
        dialog.close()
        app.setStyleSheet(previous_style)
        app.processEvents()


def test_advice_draft_requires_add_before_policy_can_be_saved():
    app = QApplication.instance() or QApplication([])
    dialog = ConflictRecommendationsDialog(ConflictRecommendationPolicy(()))
    dialog.show()
    app.processEvents()
    save = dialog.buttons.button(QDialogButtonBox.StandardButton.Save)
    assert save.isEnabled()
    assert not dialog.remove_button.isEnabled()

    dialog.path_input.setText("b.txt")
    dialog.reason_input.setText("Review the ALPHA copy first.")
    assert not save.isEnabled()
    dialog.accept()
    assert dialog.result() == 0

    dialog.reason_input.setFocus()
    QTest.keyClick(dialog.reason_input, Qt.Key.Key_Return)
    assert dialog.isVisible()
    assert dialog.rules_table.rowCount() == 1
    assert save.isEnabled()
    assert dialog.remove_button.isEnabled()
    dialog.accept()
    assert dialog.policy.rules[0].exact_relative_path == "b.txt"
    app.processEvents()


def test_conflicts_in_same_named_sessions_have_distinct_visible_labels(tmp_path):
    app = QApplication.instance() or QApplication([])
    first = _snapshot(tmp_path)
    second = replace(first, identity=SessionIdentity("sync", "sync-other", "Build tree"))
    dialog = ConflictInspectorDialog((first, second))
    try:
        choices = {
            dialog.session_filter.itemData(i): dialog.session_filter.itemText(i)
            for i in range(1, dialog.session_filter.count())
        }
        assert choices == {"sync-id": "Build tree (sync-id)", "sync-other": "Build tree (sync-other)"}
        assert {dialog.table.item(i, 1).text() for i in range(dialog.table.rowCount())} == set(choices.values())
        dialog.table.selectRow(next(
            i for i in range(dialog.table.rowCount())
            if dialog.table.item(i, 1).text() == choices["sync-id"]
        ))
        dialog.session_filter.setCurrentIndex(dialog.session_filter.findData("sync-other"))
        assert dialog.table.rowCount() == 2
        assert dialog._selected() is None
        dialog.table.selectRow(0)
        assert dialog._selected().session_identifier == "sync-other"
    finally:
        dialog.close()
        app.processEvents()
