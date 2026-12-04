"""Session empty state must distinguish verified emptiness from unknown data."""

from dataclasses import replace

import pytest
from PySide6.QtWidgets import QApplication

from app import MainWindow
from mutaui.ui.preferences import active_language, set_active_language


@pytest.mark.parametrize("kind,index", [("sync", 1), ("forward", 2)])
@pytest.mark.parametrize("language", ["en", "cs"])
def test_session_empty_state_requires_authoritative_snapshot(
    tmp_path, monkeypatch, kind, index, language
):
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    app = QApplication.instance() or QApplication([])
    old_language = active_language()
    window = MainWindow(demo=True)
    window.set_ui_mode("advanced")
    window.apply_ui_language(language)
    window.resize(1200, 675)
    window.show()
    app.processEvents()
    window.timer.stop()
    window.metric_timer.stop()
    try:
        base = window.snapshot
        empty = replace(base, sync=[], forward=[])
        window.apply_snapshot(empty)
        window.set_page(index)
        app.processEvents()
        heading = getattr(window, f"{kind}_empty_heading")
        description = getattr(window, f"{kind}_empty_description")
        create = getattr(window, f"{kind}_empty_create_button")
        assert create.isVisible()
        assert description.height() >= description.heightForWidth(description.width())

        unavailable = replace(
            empty,
            daemon=False,
            daemon_state="unavailable",
            sync_observed_at=None,
            forward_observed_at=None,
            sessions_stale=True,
        )
        window.apply_snapshot(unavailable)
        app.processEvents()
        assert heading.text() == (
            "Session list unavailable" if language == "en" else "Seznam relací není dostupný"
        )
        assert not create.isVisible()
        assert description.height() >= description.heightForWidth(description.width())

        # Return to empty with fresh observations while the row signature stays identical.
        window.apply_snapshot(empty)
        app.processEvents()
        assert create.isVisible()
        assert heading.text() != (
            "Session list unavailable" if language == "en" else "Seznam relací není dostupný"
        )
    finally:
        window._allow_exit = True
        window.close()
        window.history.close()
        set_active_language(old_language)
