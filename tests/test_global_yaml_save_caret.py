"""Saving unchanged visible YAML after a verified reload keeps exactly the editing position."""

import hashlib
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPlainTextEdit, QPushButton

from mutaui.ui import global_config_editor


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
def test_verified_global_yaml_save_keeps_caret_selection_and_undo(tmp_path, monkeypatch, newline):
    app = QApplication.instance() or QApplication([])
    config = tmp_path / "mutagen.yml"
    config.write_bytes(b"sync: {}" + newline)
    snapshot = global_config_editor.load_yaml_file(config)
    assert snapshot.valid
    editor = QPlainTextEdit()
    editor.setPlainText(snapshot.text or "")
    draft = "sync:\n  defaults:\n    watch: true\n"
    cursor = editor.textCursor()
    cursor.select(QTextCursor.SelectionType.Document)
    cursor.insertText(draft)
    cursor.setPosition(6)
    cursor.setPosition(14, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    assert editor.toPlainText() == draft
    assert editor.document().isUndoAvailable()
    before = (cursor.position(), cursor.anchor(), cursor.selectedText())
    window = SimpleNamespace(
        global_config_editor=editor,
        global_config_path_input=QLineEdit(str(config)),
        global_yaml_recovery_button=QPushButton(),
        global_config_status=QLabel(),
        _global_yaml_request=1,
        _global_yaml_busy=False,
        _global_yaml_writing=False,
        _global_config_snapshot=snapshot,
    )
    monkeypatch.setattr(global_config_editor, "active_language", lambda: "en")
    # The real adapter writes only our temporary synthetic config; no MainWindow/daemon or profile access.
    monkeypatch.setattr(
        global_config_editor,
        "submit_background_task",
        lambda _host, work, on_result, _on_error: on_result(work()),
    )
    preview = global_config_editor.preview_yaml_text(snapshot, draft)
    global_config_editor._save_yaml_preview(window, 1, str(config), draft, preview)

    assert config.read_bytes() == draft.encode("utf-8").replace(b"\n", newline)
    assert window._global_config_snapshot.sha256 == hashlib.sha256(config.read_bytes()).hexdigest()
    assert not window._global_yaml_busy and not window._global_yaml_writing
    assert not editor.isReadOnly()
    assert window.global_config_path_input.isEnabled()
    assert window.global_config_status.text() == "Saved safely."
    after = editor.textCursor()
    assert (after.position(), after.anchor(), after.selectedText()) == before
    assert editor.document().isUndoAvailable()
    assert editor.toPlainText() == draft
    app.processEvents()
