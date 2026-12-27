"""Empty ignore reviews/presets must never rewrite the session draft."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QPlainTextEdit

from mutaui.services.ignore_presets import IgnoreConversionPreview, IgnoreRulePreview
from mutaui.ui import session_dialog as session_module
from mutaui.ui.ignore_rules import IgnoreConversionDialog


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def _preview():
    return IgnoreConversionPreview(
        "gitignore",
        (
            IgnoreRulePreview(1, "cache/", "cache/", True, "Supported"),
            IgnoreRulePreview(2, "unsupported", None, False, "Unsupported"),
            IgnoreRulePreview(3, "!cache/item", "!cache/item", True, "Supported"),
            IgnoreRulePreview(4, "cache/", "cache/", True, "Supported"),
        ),
    )


def test_apply_tracks_current_checked_rows_and_preserves_order(qapp):
    dialog = IgnoreConversionDialog(_preview())
    try:
        box = dialog.findChild(QDialogButtonBox)
        apply = box.button(QDialogButtonBox.StandardButton.Apply)
        assert apply.isEnabled()
        assert dialog.selected_patterns() == ("cache/", "!cache/item", "cache/")
        for row in (0, 2, 3):
            dialog.table.item(row, 0).setCheckState(Qt.CheckState.Unchecked)
        assert not apply.isEnabled()
        assert dialog.selected_patterns() == ()
        dialog.accept()
        assert dialog.result() != QDialog.DialogCode.Accepted
        dialog.table.item(2, 0).setCheckState(Qt.CheckState.Checked)
        assert apply.isEnabled()
        dialog.table.item(3, 0).setCheckState(Qt.CheckState.Checked)
        assert dialog.selected_patterns() == ("!cache/item", "cache/")
        dialog.accept()
        assert dialog.result() == QDialog.DialogCode.Accepted
    finally:
        dialog.close()


def test_unsupported_only_cannot_accept(qapp):
    dialog = IgnoreConversionDialog(
        IgnoreConversionPreview(
            "gitignore", (IgnoreRulePreview(1, "unsupported", None, False, "Unsupported"),)
        )
    )
    try:
        apply = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Apply)
        assert not apply.isEnabled()
        dialog.accept()
        assert dialog.result() != QDialog.DialogCode.Accepted
    finally:
        dialog.close()


def _editor():
    editor = QPlainTextEdit("seed\n")
    cursor = editor.textCursor()
    cursor.setPosition(0)
    editor.setTextCursor(cursor)
    editor.insertPlainText("x")
    assert editor.toPlainText() == "xseed\n"
    assert editor.document().isUndoAvailable()
    return editor


def _assert_unmodified(editor):
    assert editor.toPlainText() == "xseed\n"
    assert editor.textCursor().position() == 1
    assert editor.document().isUndoAvailable()


def test_empty_preset_does_not_replace_draft_or_undo(qapp):
    editor = _editor()
    try:
        holder = SimpleNamespace(
            ignore=editor,
            ignore_preset=SimpleNamespace(itemData=lambda _i: "None", itemText=lambda _i: ""),
            ignore_presets={"fixture": ("cache/", "!cache/item", "cache/")},
        )
        session_module.SessionDialog.apply_ignore_preset(holder, 0)
        _assert_unmodified(editor)
        holder.ignore_preset.itemData = lambda _i: "fixture"
        session_module.SessionDialog.apply_ignore_preset(holder, 1)
        assert editor.toPlainText() == "xseed\ncache/\n!cache/item\ncache/"
    finally:
        editor.close()


class _FakePath:
    def __init__(self, value):
        self.name = ".gitignore"

    @staticmethod
    def cwd():
        return "/synthetic"

    def stat(self):
        return SimpleNamespace(st_size=6)

    def read_bytes(self):
        return b"cache/"


def test_empty_import_does_not_replace_draft_or_undo(qapp, monkeypatch):
    editor = _editor()
    try:
        selection = SimpleNamespace(patterns=(), result=QDialog.DialogCode.Accepted)
        monkeypatch.setattr(session_module, "Path", _FakePath)
        monkeypatch.setattr(
            session_module, "QFileDialog",
            SimpleNamespace(getOpenFileName=lambda *_args: ("synthetic.gitignore", "")),
        )
        monkeypatch.setattr(
            session_module, "parse_ignore_file", lambda *_a, **_kw: _preview(), raising=False
        )
        # Also works after the existing bounded-file-reader source successor.
        monkeypatch.setattr(
            session_module, "load_ignore_file", lambda *_a, **_kw: _preview(), raising=False
        )
        monkeypatch.setattr(
            session_module, "IgnoreConversionDialog",
            lambda *_args: SimpleNamespace(
                exec=lambda: selection.result, selected_patterns=lambda: selection.patterns
            ),
        )
        holder = SimpleNamespace(ignore=editor)
        session_module.SessionDialog.import_ignore_file(holder)
        _assert_unmodified(editor)
        selection.result = QDialog.DialogCode.Rejected
        selection.patterns = ("never-applied",)
        session_module.SessionDialog.import_ignore_file(holder)
        _assert_unmodified(editor)
        selection.result = QDialog.DialogCode.Accepted
        selection.patterns = ("cache/", "!cache/item", "cache/")
        session_module.SessionDialog.import_ignore_file(holder)
        assert editor.toPlainText() == "xseed\ncache/\n!cache/item\ncache/"
    finally:
        editor.close()
