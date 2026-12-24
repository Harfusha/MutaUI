"""Synthetic session-list status transitions without a daemon or network."""

from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from mutaui.ui.controllers.session_table_controller import SessionTableMixin
from mutaui.ui.preferences import active_language, set_active_language


@pytest.mark.parametrize("kind", ["sync", "forward"])
@pytest.mark.parametrize("language", ["en", "cs"])
def test_fresh_session_summary_replaces_old_loading_and_stale_labels(kind, language):
    app = QApplication.instance() or QApplication([])
    old_language = active_language()
    root = QWidget()
    summary = QLabel("No sessions loaded yet", root)
    empty_state = QWidget(root)
    create = QPushButton(root)
    holder = SimpleNamespace(**{
        f"{kind}_empty_heading": QLabel(root),
        f"{kind}_empty_description": QLabel(root),
        f"{kind}_empty_create_button": create,
        f"{kind}_empty_state": empty_state,
        f"{kind}_session_summary": summary,
        f"{kind}_empty_default_text": (
            "No sessions", "Žádné relace", "Create a session", "Vytvořte relaci",
        ),
    })
    # The exact same session objects survive every status-only transition.
    rows = [{"identifier": "synthetic-one"}, {"identifier": "synthetic-two"}]

    def refresh(daemon, state, status, sessions=rows):
        holder.snapshot = SimpleNamespace(**{
            kind: sessions, f"{kind}_status": status,
            "daemon": daemon, "daemon_state": state,
        })
        SessionTableMixin.refresh_session_empty_state(holder, kind)

    try:
        set_active_language(language)
        fresh = "Loaded sessions: 2" if language == "en" else "Načtené relace: 2"
        stale = (
            "Showing the last available session list." if language == "en"
            else "Zobrazuji poslední dostupný seznam relací."
        )
        checking = (
            "Checking Mutagen; showing the last available session list." if language == "en"
            else "Kontroluji Mutagen; zobrazuji poslední dostupný seznam relací."
        )
        refresh(True, "running", "fresh")
        assert summary.text() == fresh
        assert not summary.isHidden() and empty_state.isHidden()
        refresh(False, "unavailable", "stale")
        assert summary.text() == stale
        refresh(False, "checking", "unknown")
        assert summary.text() == checking
        refresh(True, "running", "fresh")
        assert summary.text() == fresh
        refresh(True, "running", "fresh", rows[:1])
        assert summary.text() == fresh.replace("2", "1")
        refresh(False, "unavailable", "stale", [])
        assert summary.isHidden() and not empty_state.isHidden() and create.isHidden()
        refresh(True, "running", "fresh", [])
        assert summary.isHidden() and not empty_state.isHidden() and not create.isHidden()
    finally:
        set_active_language(old_language)
        root.deleteLater()
        app.processEvents()
