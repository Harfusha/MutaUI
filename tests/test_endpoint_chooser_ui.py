"""Endpoint chooser identity and localization coverage."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QProgressBar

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
    qapp, language, unverified, simulated, monkeypatch
):
    from mutaui.ui.controllers import servers_endpoints_controller as controller
    now = datetime(2026, 1, 1, 12, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(controller, "datetime", Clock)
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
        sync_observed_at=now,
        forward_observed_at=now,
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

    # Even the retained "fresh" flag expires with its own observation clock.
    snapshot.sync_observed_at = now - timedelta(seconds=60, microseconds=1)
    ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)
    assert_source(0, text=unverified)
    assert_source(1)
    assert combo.currentData() == ("sync", "sync-one")
    assert combo.currentText() == "my search draft"
    assert combo.lineEdit().cursorPosition() == 3

    # An explicit stale status remains unavailable even with a recent timestamp.
    snapshot.sync_observed_at = now
    snapshot.sync_status = "stale"
    ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)
    assert_source(0, text=unverified)
    assert_source(1)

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


def test_endpoint_chooser_duplicate_prefixes_match_original_identity_policy(qapp):
    # Include exact duplicates, a prefix of another ID, short and empty IDs,
    # non-ASCII text, and collisions across sync/forward sessions.
    sync = [
        {"identifier": identifier, "name": "same", "paused": True}
        for identifier in ("abcdefgh", "abcdefgh-1", "abcdefgh-2", "abcdefgh-1", "short", "", "ábcdefghi")
    ]
    forward = [
        {"identifier": identifier, "name": "same", "paused": True}
        for identifier in ("abcdefgh-20", "ábcdefghj", "another-exact")
    ]
    isolated = {"identifier": "abcdefgh-1", "name": "unrelated", "paused": True}
    combo = _update_endpoint_chooser(qapp, "en", sync=sync + [isolated], forward=forward)
    ids = [row["identifier"] for row in sync + forward]

    def original_suffix(identifier):
        if not identifier:
            return ""
        prefix = identifier[:8]
        while len(prefix) < len(identifier) and any(
            other != identifier and other.startswith(prefix) for other in ids
        ):
            prefix = identifier[:len(prefix) + 1]
        return f" ({prefix})"

    expected = [
        (kind, row, "" if row is isolated else original_suffix(row["identifier"]))
        for kind, rows in (("Sync", sync + [isolated]), ("Forwarding", forward))
        for row in rows
    ]
    for index, (kind, row, suffix) in enumerate(expected):
        assert combo.itemText(index) == f"{kind} · {row['name']}{suffix}"
        assert combo.itemData(index) == ("sync" if kind == "Sync" else "forward", row["identifier"])
        item = combo.model().item(index)
        assert f"ID: {row['identifier']}" in item.data(Qt.ItemDataRole.ToolTipRole)


def test_endpoint_chooser_large_same_name_group_preserves_labels_and_draft(qapp):
    sessions = [
        {"identifier": f"sync_{index:05d}-suffix", "name": "same", "paused": True}
        for index in range(1000)
    ]
    combo = QComboBox()
    combo.setEditable(True)
    window = SimpleNamespace(
        endpoint_combo=combo, ui_language="en",
        pages=SimpleNamespace(currentIndex=lambda: 0), update_endpoint_details=lambda: None,
    )
    snapshot = Snapshot(daemon=True, sync=sessions, sync_status="fresh", forward_status="fresh")
    ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)
    for index, row in enumerate(sessions):
        assert combo.itemText(index) == f"Sync · same ({row['identifier'][:10]})"
        assert combo.itemData(index) == ("sync", row["identifier"])

    combo.setCurrentIndex(500)
    combo.setEditText("my search draft")
    combo.lineEdit().setCursorPosition(3)
    model = combo.model()
    ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)
    assert combo.model() is model
    assert combo.currentData() == ("sync", sessions[500]["identifier"])
    assert combo.currentText() == "my search draft"
    assert combo.lineEdit().cursorPosition() == 3

    snapshot.sync = list(reversed(sessions))
    ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)
    assert combo.currentData() == ("sync", sessions[500]["identifier"])
    assert combo.currentText() == "my search draft"
    assert combo.lineEdit().cursorPosition() == 3


def test_endpoint_chooser_never_selects_another_session_after_established_list_empties(qapp):
    combo = QComboBox()
    combo.setEditable(True)
    window = SimpleNamespace(
        endpoint_combo=combo, ui_language="en",
        pages=SimpleNamespace(currentIndex=lambda: 0), update_endpoint_details=lambda: None,
    )
    a = {"identifier": "sync-a", "name": "A", "paused": True}
    b = {"identifier": "sync-b", "name": "B", "paused": True}
    c = {"identifier": "sync-c", "name": "C", "paused": True}
    snapshot = Snapshot(daemon=True, sync_status="fresh", forward_status="fresh")
    update = lambda: ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)

    # Startup with no sessions does not consume first-ever legitimate convenience.
    update()
    assert combo.currentIndex() == -1
    snapshot.sync = [a]
    update()
    assert combo.currentData() == ("sync", "sync-a")

    snapshot.sync = []
    update()
    assert combo.currentIndex() == -1
    snapshot.sync = [b, c]
    update()
    assert combo.currentIndex() == -1 and combo.currentData() is None
    combo.setCurrentIndex(0)
    combo.setEditText("exact draft")
    combo.lineEdit().setCursorPosition(3)
    snapshot.sync = [c, b]
    update()
    assert combo.currentData() == ("sync", "sync-b")
    assert combo.currentText() == "exact draft"
    assert combo.lineEdit().cursorPosition() == 3

    # Identical keys cannot select the first of two different rows.
    snapshot.sync = [b, {**b, "name": "Other B"}]
    update()
    assert combo.currentIndex() == -1 and combo.currentData() is None
    assert combo.currentText() == "exact draft"


def test_first_unpopulated_endpoint_search_draft_prevents_implicit_selection(qapp):
    combo = QComboBox()
    combo.setEditable(True)
    window = SimpleNamespace(
        endpoint_combo=combo, ui_language="en",
        pages=SimpleNamespace(currentIndex=lambda: 0), update_endpoint_details=lambda: None,
    )
    combo.setEditText("still searching")
    combo.lineEdit().setCursorPosition(4)
    snapshot = Snapshot(daemon=True, sync_status="fresh", forward_status="fresh",
                        sync=[{"identifier":"sync-one","name":"One","paused":True}])
    ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)
    assert combo.currentIndex() == -1 and combo.currentData() is None
    assert combo.currentText() == "still searching"
    assert combo.lineEdit().cursorPosition() == 4


def test_endpoint_completion_requires_exact_unique_current_key(qapp):
    combo = QComboBox()
    combo.setEditable(True)
    updates = []
    window = SimpleNamespace(
        endpoint_combo=combo, ui_language="en",
        pages=SimpleNamespace(currentIndex=lambda: 0),
        update_endpoint_details=lambda: updates.append(True),
    )
    snapshot = Snapshot(daemon=True, sync_status="fresh", forward_status="fresh", sync=[
        {"identifier":"duplicate","name":"First","paused":True},
        {"identifier":"duplicate","name":"Second","paused":True},
        {"identifier":"unique","name":"Unique","paused":True},
    ])
    ServersEndpointsMixin.update_endpoint_sessions(window, snapshot)
    assert combo.currentIndex() == -1
    combo.setCurrentIndex(2)
    combo.setEditText("duplicate search")
    combo.lineEdit().setCursorPosition(4)
    ServersEndpointsMixin.pick_endpoint_completion(window, combo.model().index(0, 0))
    assert combo.currentIndex() == -1 and combo.currentData() is None
    assert combo.currentText() == "duplicate search"
    assert combo.lineEdit().cursorPosition() == 4
    ServersEndpointsMixin.pick_endpoint_completion(window, combo.model().index(2, 0))
    assert combo.currentData() == ("sync", "unique")
    assert updates


def test_ambiguous_endpoint_details_clear_all_selectable_addresses(qapp, monkeypatch):
    from mutaui.ui.controllers import servers_endpoints_controller as controller

    combo = QComboBox()
    combo.setEditable(True)
    combo.addItem("Duplicate", ("sync", "same"))
    cards = {}
    for side in ("left", "right"):
        cards[side] = {key: QLabel("previous result") for key in
                       ("title", "address", "conn", "stats", "issues", "stage")}
        cards[side]["address"].setToolTip("previous address")
        cards[side]["progress"] = QProgressBar()
    window = SimpleNamespace(
        endpoint_combo=combo,
        snapshot=Snapshot(daemon=True, sync_status="fresh", forward_status="fresh", sync=[
            {"identifier":"same","name":"First","paused":True},
            {"identifier":"same","name":"Second","paused":True},
        ]),
        endpoint_status=QLabel(), endpoint_session_info=QLabel("previous result"),
        endpoint_cards=cards, demo=False,
    )
    monkeypatch.setattr(controller, "inspect_session", lambda *_a, **_k: pytest.fail("ambiguous endpoint inspected"))
    ServersEndpointsMixin.update_endpoint_details(window)
    assert window.endpoint_status.property("mutauiSourceText") == (
        "Selected session identity is duplicated. Refresh status or choose another session."
    )
    assert window.endpoint_status.property("mutauiCzechText") == (
        "Vybraná identita relace je duplicitní. Obnovte stav nebo vyberte jinou relaci."
    )
    for view in cards.values():
        assert view["address"].text() == "—"
        assert view["address"].toolTip() == ""
        assert view["progress"].isHidden() and view["stage"].isHidden()
