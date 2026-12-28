"""Server scope text and controls follow each locally observed list independently."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QPushButton, QTableWidget

from mutaui.adapters.mutagen_client import Snapshot
from mutaui.ui.controllers import servers_endpoints_controller as controller
from mutaui.ui.preferences import active_language, set_active_language


@pytest.fixture
def view():
    app = QApplication.instance() or QApplication([])
    previous = active_language()
    set_active_language("en")
    selector = QComboBox()
    selector.addItem("All Sessions", "__all__")
    sync_filter = QComboBox()
    sync_filter.addItem("All Sessions", "__all__")
    window = SimpleNamespace(
        snapshot=Snapshot(
            binary="synthetic-cli", daemon=True, sync_status="fresh", forward_status="fresh",
            sync_observed_at=datetime.now(UTC), forward_observed_at=datetime.now(UTC),
        ),
        client=SimpleNamespace(binary="synthetic-cli"),
        demo=False, ui_language="en", pending_action=False,
        server_selector=selector, sync_server_filter=sync_filter,
        server_scope_label=QLabel(), server_sync_empty=QLabel(), server_forward_empty=QLabel(),
        server_group_empty=QLabel(), server_group_hint=QLabel(),
        server_sync_table=QTableWidget(0, 4), server_forward_table=QTableWidget(0, 4),
        server_overview=QTableWidget(0, 5), pages=SimpleNamespace(currentIndex=lambda: 0),
        fit_table_to_rows=lambda _table: None, filter_table=lambda _kind: None,
    )
    for name in (
        "b_srv_sync", "b_srv_pause", "b_srv_resume", "b_fwd_pause",
        "b_fwd_resume", "server_advanced_button",
    ):
        setattr(window, name, QPushButton())
    window.server_targets = lambda kind, scope: controller.ServersEndpointsMixin.server_targets(
        window, kind, scope
    )
    window.update_server_details = lambda **kwargs: controller.ServersEndpointsMixin.update_server_details(
        window, **kwargs
    )
    window.update_server_groups = lambda: controller.ServersEndpointsMixin.update_server_groups(
        window
    )
    yield window
    set_active_language(previous)
    assert app is not None


def _rows():
    return (
        [{"identifier": "sync-one", "name": "sync-test", "paused": True,
          "alpha": {"path": "/local"},
          "beta": {"protocol": "ssh", "host": "synthetic-host", "port": 22}}],
        [{"identifier": "forward-one", "name": "forward-test", "paused": True,
          "source": {"path": "tcp:1234"},
          "destination": {"protocol": "ssh", "host": "synthetic-host", "path": "tcp:2345"}}],
    )


def _states(window):
    return [getattr(window, name).isEnabled() for name in (
        "b_srv_sync", "b_srv_pause", "b_srv_resume", "b_fwd_pause",
        "b_fwd_resume", "server_advanced_button"
    )]


def test_server_tables_restore_selected_key_and_clear_removed_current_index(view):
    def row(identifier, host):
        return {
            "identifier": identifier,
            "name": identifier,
            "status": "watching",
            "alpha": {"path": "/local"},
            "beta": {"protocol": 1, "host": host},
        }

    first, second, before = row("first", "a-host"), row("second", "b-host"), row("new", "0-host")
    view.snapshot.sync = [first, second]
    view.update_server_groups()
    view.update_server_details()
    for table in (view.server_overview, view.server_sync_table):
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        table.setCurrentCell(
            1, 2, QItemSelectionModel.SelectionFlag.ClearAndSelect
            | QItemSelectionModel.SelectionFlag.Rows
        )

    view.snapshot.sync = [before, first, second]
    view.update_server_groups()
    view.update_server_details()
    for table, expected in (
        (view.server_overview, "ssh:b-host:default"), (view.server_sync_table, "second")
    ):
        assert table.currentRow() == 2 and table.currentColumn() == 2
        assert table.selectionModel().isSelected(table.currentIndex())
        assert table.item(2, 0).data(Qt.ItemDataRole.UserRole) == expected
    assert view.server_selector.currentData() == "__all__"

    view.snapshot.sync = [before, first]
    view.update_server_groups()
    view.update_server_details()
    for table in (view.server_overview, view.server_sync_table):
        assert not table.currentIndex().isValid()
        assert not table.selectedItems()
    assert view.server_selector.currentData() == "__all__"


def test_fresh_kind_remains_usable_while_other_kind_is_stale_or_incomplete(view):
    view.snapshot.sync, view.snapshot.forward = _rows()
    view.snapshot.forward_status = "stale"
    view.update_server_details()
    assert _states(view) == [True, True, True, False, False, True]
    assert "1 sync session" in view.server_scope_label.text()
    assert "1 port forward (last known)" in view.server_scope_label.text()
    assert "Unverified status" not in view.server_sync_table.item(0, 1).text()
    assert "Unverified status" in view.server_forward_table.item(0, 1).text()

    view.snapshot.sync_status = "incomplete"
    view.snapshot.forward_status = "fresh"
    view.update_server_details()
    assert _states(view) == [False, False, False, True, True, True]
    assert "Sync: 1 observed, total unknown" in view.server_scope_label.text()
    assert "Unverified status" not in view.server_sync_table.item(0, 1).text()
    assert view.server_forward_table.rowCount() == 1

    view.snapshot.daemon = False
    view.update_server_details()
    assert _states(view) == [False] * 6
    assert "count unavailable" in view.server_scope_label.text()
    assert view.server_sync_table.rowCount() == view.server_forward_table.rowCount() == 1


def test_empty_current_unknown_and_demo_are_distinct(view):
    view.snapshot.sync_status = "unavailable"
    view.snapshot.forward_status = "incomplete"
    view.update_server_details()
    assert _states(view) == [False] * 6
    assert "Sync: count unavailable" in view.server_scope_label.text()
    assert "Forwarding: 0 observed, total unknown" in view.server_scope_label.text()
    assert "cannot be verified" in view.server_sync_empty.text()
    assert "cannot be verified" in view.server_forward_empty.text()

    view.snapshot.sync_status = view.snapshot.forward_status = "fresh"
    view.update_server_details()
    assert "0 sync sessions" in view.server_scope_label.text()
    assert "0 port forwards" in view.server_scope_label.text()
    assert "has no sync sessions" in view.server_sync_empty.text()
    assert _states(view) == [False] * 6

    view.snapshot.sync, view.snapshot.forward = _rows()
    view.demo = True
    view.update_server_details()
    assert "(simulated)" in view.server_scope_label.text()
    assert "Simulated data" in view.server_sync_table.item(0, 1).text()
    assert _states(view) == [False] * 6

    view.demo = False
    view.pending_action = True
    view.update_server_details()
    assert _states(view) == [False] * 6
    view.pending_action = False
    view.update_server_details()
    assert _states(view) == [True] * 6


def test_partial_group_overview_and_selected_scope_are_localized(view):
    view.snapshot.sync, view.snapshot.forward = _rows()
    view.snapshot.sync_status = "stale"
    view.update_server_groups()
    assert "partial or last known" in view.server_group_hint.text()
    assert view.server_overview.rowCount() == 2  # explicit port 22 and SSH-config default

    set_active_language("cs")
    view.ui_language = "cs"
    view.update_server_details()
    assert "poslední známé" in view.server_scope_label.text()
    assert "Neověřený stav" in view.server_sync_table.item(0, 1).text()

    view.snapshot.sync = view.snapshot.forward = []
    view.snapshot.sync_status = view.snapshot.forward_status = "unavailable"
    view.update_server_groups()
    assert "nelze" in view.server_group_empty.text()
    view.snapshot.sync_status = view.snapshot.forward_status = "fresh"
    view.update_server_groups()
    assert "nelze" not in view.server_group_empty.text()


@pytest.mark.parametrize("change", ["stale", "expired", "scope"])
def test_advanced_menu_rechecks_source_and_scope_without_running_stale_action(
    view, monkeypatch, change
):
    view.snapshot.sync, view.snapshot.forward = _rows()
    view.snapshot.forward_status = "stale"
    actions = []
    calls = []

    class Action:
        def __init__(self, callback):
            self.callback = callback
            self.enabled = True

        def setEnabled(self, enabled):
            self.enabled = enabled

    class Menu:
        def __init__(self, *_args):
            pass

        def addAction(self, _label, callback):
            action = Action(callback)
            actions.append(action)
            return action

        def addSeparator(self):
            pass

        def exec(self, _pos):
            assert [a.enabled for a in actions] == [True, True, False]
            # Nested menu event loop can receive a new stale observation.
            if change == "stale":
                view.snapshot.sync_status = "stale"
            elif change == "expired":
                view.snapshot.sync_observed_at = datetime.now(UTC) - timedelta(seconds=61)
            else:
                view.server_selector.addItem("synthetic-host", "ssh:synthetic-host:22")
                view.server_selector.setCurrentIndex(1)
            actions[0].callback()

    monkeypatch.setattr(controller, "QMenu", Menu)
    view.cursor = lambda: SimpleNamespace(pos=lambda: None)
    view.bulk_action = lambda *args: calls.append(args)
    controller.ServersEndpointsMixin.show_server_advanced_actions(view)
    assert calls == []
    expected = [False] * 6 if change in ("stale", "expired") else [True, True, True, False, False, True]
    assert _states(view) == expected


def test_actions_require_the_selected_binary_and_per_kind_observation(view):
    view.snapshot.sync, view.snapshot.forward = _rows()
    view.snapshot.sync_observed_at = None
    view.update_server_details()
    assert _states(view) == [False, False, False, True, True, True]
    assert "Sync: count unavailable" in view.server_scope_label.text()
    view.snapshot.sync_observed_at = datetime.now(UTC)

    view.client.binary = "another-synthetic-cli"
    view.update_server_details()
    assert _states(view) == [False] * 6
    assert view.server_scope_label.text().count("count unavailable") == 2

    view.client.binary = "synthetic-cli"
    view.update_server_details()
    assert _states(view) == [True] * 6


@pytest.mark.parametrize(
    ("age", "expected_source"),
    [(0, "fresh"), (60, "fresh"), (60.000001, "stale"), (-1, "unknown"),
     ("naive", "unknown"), ("malformed", "unknown"), (None, "unknown")],
)
def test_server_scope_uses_one_clock_and_exact_observation_age(view, monkeypatch, age, expected_source):
    now = datetime(2026, 12, 28, 12, tzinfo=UTC)
    calls = []

    class FixedClock(datetime):
        @classmethod
        def now(cls, _zone):
            calls.append(True)
            return now

    monkeypatch.setattr(controller, "datetime", FixedClock)
    view.snapshot.sync, view.snapshot.forward = _rows()
    view.snapshot.forward_observed_at = now
    view.snapshot.sync_observed_at = (
        now.replace(tzinfo=None) if age == "naive"
        else object() if age == "malformed"
        else None if age is None
        else now - timedelta(seconds=age)
    )
    view.update_server_details()
    assert calls == [True]
    assert _states(view) == [expected_source == "fresh"] * 3 + [True, True, True]
    if expected_source == "fresh":
        assert "1 sync session" in view.server_scope_label.text()
        assert "Unverified status" not in view.server_sync_table.item(0, 1).text()
    elif expected_source == "stale":
        assert "1 sync session (last known)" in view.server_scope_label.text()
        assert "Unverified status" in view.server_sync_table.item(0, 1).text()
    else:
        assert "Sync: count unavailable" in view.server_scope_label.text()
        assert "Unverified status" in view.server_sync_table.item(0, 1).text()


def test_server_groups_and_visible_details_share_clock_for_expired_empty(view, monkeypatch):
    now = datetime(2026, 12, 28, 12, tzinfo=UTC)
    calls = []

    class FixedClock(datetime):
        @classmethod
        def now(cls, _zone):
            calls.append(True)
            return now

    monkeypatch.setattr(controller, "datetime", FixedClock)
    view.pages = SimpleNamespace(currentIndex=lambda: 10)
    view.snapshot.sync_observed_at = view.snapshot.forward_observed_at = now - timedelta(seconds=61)
    view.update_server_groups()
    assert calls == [True]
    assert "cannot be verified" in view.server_group_empty.text()
    assert "0 sync sessions (last known)" in view.server_scope_label.text()
    assert "0 port forwards (last known)" in view.server_scope_label.text()
    assert "cannot be verified" in view.server_sync_empty.text()
    assert _states(view) == [False] * 6


def test_server_aged_partial_rows_keep_unknown_total_and_last_known_labels(view, monkeypatch):
    now = datetime(2026, 12, 28, 12, tzinfo=UTC)

    class FixedClock(datetime):
        @classmethod
        def now(cls, _zone):
            return now

    monkeypatch.setattr(controller, "datetime", FixedClock)
    view.snapshot.sync, view.snapshot.forward = _rows()
    view.snapshot.sync_status = "incomplete"
    view.snapshot.sync_observed_at = now - timedelta(seconds=61)
    view.snapshot.forward_observed_at = now
    view.update_server_details()
    assert "Sync: 1 observed, total unknown (last known)" in view.server_scope_label.text()
    assert "Unverified status" in view.server_sync_table.item(0, 1).text()
    assert _states(view) == [False, False, False, True, True, True]

    set_active_language("cs")
    view.ui_language = "cs"
    view.update_server_details()
    assert "celkem neznámo (poslední známé)" in view.server_scope_label.text()
    assert "Neověřený stav" in view.server_sync_table.item(0, 1).text()
