"""English demo summaries show loaded counts and identify simulated data."""

from dataclasses import replace

from PySide6.QtWidgets import QApplication

from app import MainWindow
from mutaui.ui.preferences import active_language, set_active_language


def test_demo_session_summaries_show_loaded_counts_and_empty_state(tmp_path, monkeypatch):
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
        assert window.forward_summary.text() == "Loaded sessions: 1 · Simulated data"
        assert window.sync_summary.text() == "Loaded sessions: 3 · Simulated data"

        window.apply_snapshot(replace(window.snapshot, sync=window.snapshot.sync[:1], forward=[]))
        assert window.sync_summary.text() == "Loaded sessions: 1 · Simulated data"
        assert window.forward_summary.isHidden()
        assert not window.forward_empty_state.isHidden()
        assert window.forward_summary.text() == "0 forwarding sessions · Simulated data"
    finally:
        window._allow_exit = True
        window.close()
        window.history.close()
        set_active_language(original)
