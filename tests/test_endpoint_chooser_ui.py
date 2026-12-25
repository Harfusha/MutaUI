"""Endpoint chooser identity and localization coverage."""

from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox

from mutaui.adapters.mutagen_client import Snapshot
from mutaui.ui.controllers.servers_endpoints_controller import (
    _ENDPOINT_SEARCH_ROLE,
    ServersEndpointsMixin,
)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _update_endpoint_chooser(qapp, language: str, sync=(), forward=()):
    combo = QComboBox()
    combo.setEditable(True)
    window = SimpleNamespace(
        endpoint_combo=combo,
        ui_language=language,
        pages=SimpleNamespace(currentIndex=lambda: 0),
        update_endpoint_details=lambda: None,
    )
    snapshot = SimpleNamespace(sync=list(sync), forward=list(forward))
    ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)
    return combo


def test_endpoint_chooser_shows_ids_only_for_duplicate_names_and_keeps_identity(qapp):
    sessions = [
        {"identifier": "ab123456-a001", "name": "web-project", "paused": True},
        {"identifier": "ab123456-b002", "name": "web-project", "paused": True},
        {"identifier": "sync-demo-unique", "name": "unique-project", "paused": True},
    ]

    combo = _update_endpoint_chooser(qapp, "en", sync=sessions)

    assert combo.itemText(0) == "Sync · web-project (ab123456-a)"
    assert combo.itemText(1) == "Sync · web-project (ab123456-b)"
    assert combo.itemText(2) == "Sync · unique-project"
    for index, session in enumerate(sessions):
        item = combo.model().item(index)
        identifier = session["identifier"]
        assert item.data(Qt.ItemDataRole.UserRole) == ("sync", identifier)
        assert f"ID: {identifier}" in item.data(Qt.ItemDataRole.ToolTipRole)
        assert f"ID: {identifier}" in item.data(_ENDPOINT_SEARCH_ROLE)


@pytest.mark.parametrize(
    ("language", "kind_label", "status_label", "source_label", "destination_label"),
    [
        ("en", "Forwarding", "Status: Paused", "Source", "Destination"),
        ("cs", "Přesměrování", "Stav: Pozastaveno", "Zdroj", "Cíl"),
    ],
)
def test_endpoint_chooser_tooltip_localizes_forwarding_labels(
    qapp, language, kind_label, status_label, source_label, destination_label
):
    combo = _update_endpoint_chooser(
        qapp,
        language,
        forward=[
            {
                "identifier": "forwarding-exact-id-123",
                "name": "api-tunnel",
                "paused": True,
                "source": {},
                "destination": {},
            }
        ],
    )

    item = combo.model().item(0)
    tooltip = item.data(Qt.ItemDataRole.ToolTipRole)
    assert combo.itemText(0) == f"{kind_label} · api-tunnel"
    assert status_label in tooltip
    assert f"{source_label}:" in tooltip
    assert f"{destination_label}:" in tooltip
    assert "ID: forwarding-exact-id-123" in tooltip


@pytest.mark.parametrize(
    ("language", "unverified", "simulated"),
    [
        ("en", "Unverified status", "Simulated data"),
        ("cs", "Neověřený stav", "Simulovaná data"),
    ],
)
def test_endpoint_chooser_discloses_freshness_without_losing_search_draft(
    qapp, language, unverified, simulated
):
    combo = QComboBox()
    combo.setEditable(True)
    window = SimpleNamespace(
        endpoint_combo=combo,
        ui_language=language,
        demo=False,
        pages=SimpleNamespace(currentIndex=lambda: 0),
        update_endpoint_details=lambda: None,
    )
    snapshot = Snapshot(
        daemon=True,
        sync=[{"identifier": "sync-one", "name": "Sync1", "paused": True}],
        forward=[{"identifier": "forward-one", "name": "Forward1", "paused": True}],
        sync_status="fresh",
        forward_status="fresh",
    )

    def assert_source(index, *, text=None):
        item = combo.model().item(index)
        tooltip = item.data(Qt.ItemDataRole.ToolTipRole)
        search = item.data(_ENDPOINT_SEARCH_ROLE)
        for marker in (unverified, simulated):
            assert (marker in tooltip) == (marker == text)
            assert (marker in search) == (marker == text)

    ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)
    for index in (0, 1):
        assert_source(index)
    combo.setCurrentIndex(0)
    combo.setEditText("my search draft")
    combo.lineEdit().setCursorPosition(3)

    # Same session payload, but the sync observation is now stale. Forwarding
    # remains fresh and must not inherit the sync warning.
    snapshot.sync_status = "stale"
    ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)
    assert_source(0, text=unverified)
    assert_source(1)
    assert combo.currentData() == ("sync", "sync-one")
    assert combo.currentText() == "my search draft"
    assert combo.lineEdit().cursorPosition() == 3

    # A missing daemon cannot make even a formerly fresh session live.
    snapshot.daemon = False
    ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)
    assert_source(0, text=unverified)
    assert_source(1, text=unverified)

    # Demo data has its own explicit source label, not a local daemon status.
    window.demo = True
    ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)
    assert_source(0, text=simulated)
    assert_source(1, text=simulated)

    window.demo = False
    snapshot.daemon = True
    snapshot.sync_status = "fresh"
    ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)
    assert_source(0)
    assert_source(1)
    assert combo.currentData() == ("sync", "sync-one")
    assert combo.currentText() == "my search draft"
