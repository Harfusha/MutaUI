"""Synthetic Servers page selection recovery; no actual Mutagen sessions or actions."""

from __future__ import annotations

from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.ui.controllers import servers_endpoints_controller as servers


KEY_A = "ssh:synthetic-a:22"
KEY_B = "ssh:synthetic-b:22"
UNAVAILABLE = "__unavailable__"
MISSING = "Previously selected group is no longer available"
MISSING_CS = "Dříve vybraná skupina není dostupná"


def session(host, identifier, *, port=22):
    return {
        "identifier": identifier, "name": identifier, "status": "watching",
        "alpha": {"protocol": 0, "path": "/synthetic-local"},
        "beta": {"protocol": 1, "host": host, "port": port, "path": "/synthetic-remote"},
    }


def translated(text, language):
    if language.startswith("cs"):
        return {MISSING: MISSING_CS, "All Sessions": "Všechny relace"}.get(text, text)
    return text


class Combo:
    def __init__(self):
        self.items = [("All Sessions", "__all__")]
        self.index = 0
        self.clears = 0

    def currentData(self):
        return self.itemData(self.index)

    def itemData(self, index):
        return self.items[index][1] if 0 <= index < len(self.items) else None

    def itemText(self, index):
        return self.items[index][0] if 0 <= index < len(self.items) else ""

    def currentText(self):
        return self.itemText(self.index)

    def count(self):
        return len(self.items)

    def blockSignals(self, _blocked):
        pass

    def clear(self):
        self.clears += 1
        self.items.clear()
        self.index = -1

    def addItem(self, text, data):
        self.items.append((text, data))

    def setCurrentIndex(self, index):
        self.index = index

    def findData(self, value):
        return next((i for i, (_, key) in enumerate(self.items) if key == value), -1)


class Item:
    def __init__(self, value=""):
        self.value = value
        self._data = {}

    def text(self):
        return self.value

    def setText(self, value):
        self.value = value

    def setData(self, key, value):
        self._data[key] = value

    def data(self, key):
        return self._data.get(key)

    def setToolTip(self, _value):
        pass


class Widget:
    def __init__(self):
        self.enabled = False
        self.visible = False
        self.text = ""

    def setEnabled(self, enabled):
        self.enabled = enabled

    def setVisible(self, visible):
        self.visible = visible

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False


class Table(Widget):
    def __init__(self):
        super().__init__()
        self.items = {}
        self.current = None
        self.selected = None
        self.count = 0
        self.scroll = 0
        self.hidden = set()

    def currentIndex(self):
        return SimpleNamespace(
            isValid=lambda: self.current is not None,
            row=lambda: self.current[0],
            column=lambda: self.current[1],
        )

    def selectionModel(self):
        def clear():
            self.current = self.selected = None

        return SimpleNamespace(
            clear=clear,
            isSelected=lambda index: (
                self.selected is not None and self.selected == index.row()
            ),
        )

    def setCurrentCell(self, row, column, *_flags):
        self.current = (row, column)
        self.selected = row

    def rowCount(self):
        return self.count

    def isRowHidden(self, row):
        return row in self.hidden

    def verticalScrollBar(self):
        return SimpleNamespace(
            value=lambda: self.scroll,
            setValue=lambda value: setattr(self, "scroll", value),
        )

    def setSortingEnabled(self, _enabled):
        pass

    def setUpdatesEnabled(self, _enabled):
        pass

    def setRowCount(self, count):
        self.count = count
        self.items = {key: value for key, value in self.items.items() if key[0] < count}
        if self.current is not None and self.current[0] >= count:
            self.current = (count - 1, self.current[1]) if count else None
            self.selected = self.current[0] if self.current is not None else None

    def item(self, row, col):
        return self.items.get((row, col))

    def setItem(self, row, col, item):
        self.items[(row, col)] = item

    def names(self):
        return [self.items[(row, 0)].text() for row in sorted({key[0] for key in self.items})]


class Harness(servers.ServersEndpointsMixin):
    def __init__(self):
        self.ui_language = "en"
        self.demo = False
        self.client = SimpleNamespace(binary="synthetic-cli")
        self.server_selector = Combo()
        self.sync_server_filter = Combo()
        self.server_overview = Table()
        self.server_sync_table = Table()
        self.server_forward_table = Table()
        self.server_sync_empty = Widget()
        self.server_forward_empty = Widget()
        self.server_scope_label = Widget()
        self.pages = SimpleNamespace(currentIndex=lambda: 10)
        self.action_buttons = []
        for name in (
            "b_srv_sync", "b_srv_pause", "b_srv_resume", "b_fwd_pause",
            "b_fwd_resume", "server_advanced_button",
        ):
            button = Widget()
            setattr(self, name, button)
            self.action_buttons.append(button)

    def fit_table_to_rows(self, _table, **_kwargs):
        pass

    def filter_table(self, _kind):
        pass

    def apply_sessions(
        self, sessions, *, forward=(), fresh=True, partial=False, binary="synthetic-cli", observed=True
    ):
        observed_at = datetime.now(UTC) if observed is True else None if observed is False else observed
        self.snapshot = SimpleNamespace(
            sync=sessions, forward=list(forward), daemon=True, binary=binary,
            sessions_stale=not fresh or partial,
            sync_status="incomplete" if partial else ("fresh" if fresh else "stale"),
            forward_status="fresh" if fresh else "stale",
            sync_observed_at=observed_at,
            forward_observed_at=observed_at,
        )
        self.update_server_groups()

    def choose(self, key):
        self.server_selector.setCurrentIndex(self.server_selector.findData(key))
        self.update_server_details()

    def enabled(self):
        return [button.enabled for button in self.action_buttons]


class ServerSelectorRecoveryTest(unittest.TestCase):
    def setUp(self):
        h = self.host = Harness()
        stack = ExitStack()
        self.addCleanup(stack.close)
        for obj, name, value in (
            (servers, "QTableWidgetItem", Item),
            (servers, "translate_text", translated),
            (servers, "add_localized_item", lambda combo, text, key: combo.addItem(translated(text, h.ui_language), key)),
            (servers, "set_localized_text", lambda widget, text, **_kw: setattr(widget, "text", text)),
        ):
            stack.enter_context(patch.object(obj, name, value))
        self.a = session("synthetic-a", "a")
        self.b = session("synthetic-b", "b")
        h.apply_sessions([self.a, self.b])
        h.choose(KEY_A)
        self.assertEqual(h.server_sync_table.names(), ["a"])
        self.assertEqual(h.enabled(), [True, True, True, False, False, True])

    def lose_a(self):
        self.host.apply_sessions([self.b])
        self.assertEqual(self.host.server_selector.currentData(), UNAVAILABLE)
        self.assertEqual(self.host.server_selector.currentText(), MISSING)
        self.assertEqual(self.host.server_targets("sync", "server"), [])
        self.assertFalse(any(self.host.enabled()))

    def test_table_selection_follows_exact_group_and_session_after_reorder(self):
        h = self.host
        h.server_overview.setCurrentCell(1, 2)
        h.server_overview.scroll = 12
        h.choose("__all__")
        h.server_sync_table.setCurrentCell(1, 3)
        h.server_sync_table.scroll = 17
        inserted = session("aaa-before", "new")
        h.apply_sessions([self.b, inserted, self.a])
        self.assertEqual(h.server_overview.current, (2, 2))
        self.assertEqual(h.server_overview.selected, 2)
        self.assertEqual(h.server_overview.scroll, 12)
        self.assertEqual(h.server_sync_table.current, (0, 3))
        self.assertEqual(h.server_sync_table.selected, 0)
        self.assertEqual(h.server_sync_table.scroll, 17)
        self.assertEqual(h.server_sync_table.names()[0], "b")
        self.assertEqual(h.server_selector.currentData(), "__all__")
        h.pick_server_row(2, 2)
        self.assertEqual(h.server_selector.currentData(), KEY_B)

    def test_forward_table_keeps_identity_when_other_rows_change(self):
        h = self.host
        h.choose("__all__")
        def forward(identifier):
            return {
                "identifier": identifier, "name": identifier, "status": "forwarding",
                "source": {"protocol": 0, "endpoint": "tcp:1234"},
                "destination": {"protocol": 1, "host": "synthetic-b", "endpoint": "tcp:2345"},
            }
        left, right = forward("f-left"), forward("f-right")
        h.apply_sessions([self.a, self.b], forward=[left, right])
        h.server_forward_table.setCurrentCell(1, 3)
        h.apply_sessions([self.a, self.b], forward=[right, left])
        self.assertEqual(h.server_forward_table.current, (0, 3))
        self.assertEqual(h.server_forward_table.selected, 0)
        self.assertEqual(h.server_forward_table.names()[0], "f-right")
        h.apply_sessions([self.a, self.b], forward=[left])
        self.assertIsNone(h.server_forward_table.current)
        self.assertIsNone(h.server_forward_table.selected)
        self.assertEqual(h.server_selector.currentData(), "__all__")

    def test_removed_table_identity_clears_current_without_switching_scope(self):
        h = self.host
        h.choose("__all__")
        h.server_overview.setCurrentCell(0, 0)
        h.server_sync_table.setCurrentCell(0, 1)
        h.apply_sessions([self.b])
        self.assertIsNone(h.server_overview.current)
        self.assertIsNone(h.server_overview.selected)
        self.assertIsNone(h.server_sync_table.current)
        self.assertIsNone(h.server_sync_table.selected)
        self.assertEqual(h.server_selector.currentData(), "__all__")
        self.assertEqual(h.server_targets("sync", "server"), [self.b])

    def test_unselected_or_ambiguous_current_row_cannot_inherit_identity(self):
        h = self.host
        h.choose("__all__")
        h.server_overview.setCurrentCell(0, 0)
        h.server_overview.selected = None
        h.server_sync_table.setCurrentCell(0, 0)
        h.apply_sessions([self.a, self.a, self.b])
        self.assertIsNone(h.server_overview.current)
        self.assertIsNone(h.server_sync_table.current)
        self.assertIsNone(h.server_sync_table.selected)
        self.assertEqual(h.server_selector.currentData(), "__all__")

    def test_exact_missing_group_returns_without_reselect_and_only_its_ids(self):
        self.lose_a()
        self.host.apply_sessions([session("synthetic-a", "a-returned"), self.b])
        self.assertEqual(self.host.server_selector.currentData(), KEY_A)
        self.assertEqual(self.host.server_sync_table.names(), ["a-returned"])
        self.assertEqual([row["identifier"] for row in self.host.server_targets("sync", "server")], ["a-returned"])
        self.assertEqual(self.host.enabled(), [True, True, True, False, False, True])

    def test_repeated_missing_group_does_not_rebuild_selector(self):
        self.lose_a()
        clears = self.host.server_selector.clears
        self.host.update_server_groups()
        self.host.update_server_groups()
        self.assertEqual(self.host.server_selector.clears, clears)
        self.assertEqual(self.host.server_selector.currentData(), UNAVAILABLE)

    def test_historical_partial_and_foreign_cli_rows_do_not_reenable_recovered_group(self):
        self.lose_a()
        for kwargs in (
            {"fresh": False}, {"partial": True}, {"binary": "different-cli"}, {"observed": False},
            {"observed": datetime.now(UTC) - timedelta(seconds=61)},
            {"observed": datetime.now(UTC) + timedelta(seconds=30)},
            {"observed": datetime.now(UTC).replace(tzinfo=None)}, {"observed": object()},
        ):
            with self.subTest(kwargs=kwargs):
                self.host.apply_sessions([self.a, self.b], **kwargs)
                self.assertEqual(self.host.server_selector.currentData(), UNAVAILABLE)
                self.assertEqual(self.host.server_targets("sync", "server"), [])
                self.assertFalse(any(self.host.enabled()))
        self.host.apply_sessions([self.a, self.b])
        self.assertEqual(self.host.server_selector.currentData(), KEY_A)
        self.assertEqual(self.host.enabled(), [True, True, True, False, False, True])

    def test_same_host_other_port_does_not_substitute(self):
        self.lose_a()
        self.host.apply_sessions([session("synthetic-a", "other-port", port=2222), self.b])
        self.assertEqual(self.host.server_selector.currentData(), UNAVAILABLE)
        self.assertFalse(any(self.host.enabled()))
        self.host.apply_sessions([self.a, self.b])
        self.assertEqual(self.host.server_selector.currentData(), KEY_A)

    def test_ssh_config_port_and_forced22_never_substitute_action_scope(self):
        h = self.host
        implicit_key = "ssh:synthetic-a:default"
        implicit = session("SYNTHETIC-A", "implicit", port=0)
        h.apply_sessions([self.a, self.b, implicit])
        h.choose(KEY_A)
        self.assertEqual(h.server_selector.currentText(), "synthetic-a:22")
        self.assertEqual([row["identifier"] for row in h.server_targets("sync", "server")], ["a"])
        h.choose(implicit_key)
        self.assertEqual(h.server_selector.currentText(), "synthetic-a")
        self.assertEqual([row["identifier"] for row in h.server_targets("sync", "server")], ["implicit"])
        self.assertEqual([row["identifier"] for row in h.server_targets("sync", "all")], ["a", "b", "implicit"])
        h.apply_sessions([self.a, self.b])
        self.assertEqual(h.server_selector.currentData(), UNAVAILABLE)
        self.assertEqual(h.server_targets("sync", "server"), [])
        self.assertFalse(any(h.enabled()))
        h.apply_sessions([self.a, self.b, implicit])
        self.assertEqual(h.server_selector.currentData(), implicit_key)
        self.assertEqual([row["identifier"] for row in h.server_targets("sync", "server")], ["implicit"])

    def test_explicit_all_selection_wins_even_if_old_key_returns(self):
        self.lose_a()
        self.host.choose("__all__")
        self.host.apply_sessions([self.a, self.b])
        self.assertEqual(self.host.server_selector.currentData(), "__all__")
        self.assertEqual(self.host.server_sync_table.names(), ["a", "b"])

    def test_explicit_other_group_wins_even_if_old_key_returns(self):
        self.lose_a()
        self.host.choose(KEY_B)
        self.host.apply_sessions([self.a, self.b])
        self.assertEqual(self.host.server_selector.currentData(), KEY_B)
        self.assertEqual(self.host.server_sync_table.names(), ["b"])

    def test_new_explicit_group_becoming_unavailable_replaces_old_remembered_intent(self):
        self.lose_a()
        self.host.choose(KEY_B)
        self.host.apply_sessions([self.a])
        self.assertEqual(self.host.server_selector.currentData(), UNAVAILABLE)
        self.assertFalse(any(self.host.enabled()))
        self.host.apply_sessions([self.a, self.b])
        self.assertEqual(self.host.server_selector.currentData(), KEY_B)
        self.assertEqual(self.host.server_sync_table.names(), ["b"])

    def test_unavailable_placeholder_localizes_once_without_losing_exact_key(self):
        self.lose_a()
        self.host.ui_language = "cs"
        self.host.update_server_groups()
        self.assertEqual(self.host.server_selector.currentText(), MISSING_CS)
        clears = self.host.server_selector.clears
        self.host.update_server_groups()
        self.assertEqual(self.host.server_selector.clears, clears)
        self.host.apply_sessions([self.a, self.b])
        self.assertEqual(self.host.server_selector.currentData(), KEY_A)

    def test_unknown_sentinel_never_broadens_without_explicit_selection(self):
        self.lose_a()
        self.host._unavailable_server_key = None
        self.host.apply_sessions([self.a, self.b])
        self.assertEqual(self.host.server_selector.currentData(), UNAVAILABLE)
        self.assertFalse(any(self.host.enabled()))
        self.host.choose(KEY_B)
        self.assertEqual(self.host.server_selector.currentData(), KEY_B)

    def test_demo_return_does_not_enable_mutation_buttons(self):
        self.lose_a()
        self.host.demo = True
        self.host.apply_sessions([self.a, self.b])
        self.assertEqual(self.host.server_selector.currentData(), KEY_A)
        self.assertFalse(any(self.host.enabled()))


if __name__ == "__main__":
    unittest.main()
