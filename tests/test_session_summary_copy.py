"""Visible English summaries use normal singular/plural nouns."""

from dataclasses import replace

from PySide6.QtWidgets import QApplication

from app import MainWindow
from mutaui.ui.preferences import active_language, set_active_language


def test_session_count_summary_uses_singular_and_plural(tmp_path, monkeypatch):
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    app = QApplication.instance() or QApplication([])
    original = active_language()
    window = MainWindow(demo=True)
    window.apply_ui_language("en")
    window.show()
    app.processEvents()
    window.timer.stop()
    try:
        window.apply_snapshot(window.snapshot)
        assert window.forward_summary.text().startswith("1 forwarding session ·")
        assert window.sync_summary.text().startswith("3 sync sessions •")

        window.apply_snapshot(replace(window.snapshot, sync=window.snapshot.sync[:1], forward=[]))
        assert window.sync_summary.text().startswith("1 sync session •")
        assert window.forward_summary.text().startswith("0 forwarding sessions ·")
    finally:
        window._allow_exit = True
        window.close()
        window.history.close()
        set_active_language(original)
