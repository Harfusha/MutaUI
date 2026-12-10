"""Endpoint chooser identity and localization coverage."""

from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox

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
