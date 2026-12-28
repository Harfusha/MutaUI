"""Synthetic server filter scope ownership; no actual Mutagen sessions."""

from __future__ import annotations

from contextlib import ExitStack
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.adapters.mutagen_client import classify
from mutaui.services.server_groups import session_servers
from mutaui.ui.controllers import servers_endpoints_controller as servers
from mutaui.ui.controllers import session_table_controller as table_controller


KEY_A = "ssh:synthetic-a:22"
KEY_B = "ssh:synthetic-b:22"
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
        self.blocked = False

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

    def blockSignals(self, blocked):
        self.blocked = blocked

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
        self.data = {}

    def text(self):
        return self.value

    def setText(self, value):
        self.value = value

    def setData(self, key, value):
        self.data[key] = value

    def setToolTip(self, _value):
        pass


class Overview:
    def __init__(self):
        self.items = {}
        self.scroll = 0

    def currentIndex(self):
        return SimpleNamespace(isValid=lambda: False)

    def selectionModel(self):
        return SimpleNamespace(clear=lambda: None)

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
        self.items = {key: value for key, value in self.items.items() if key[0] < count}

    def item(self, row, col):
        return self.items.get((row, col))

    def setItem(self, row, col, item):
        self.items[(row, col)] = item


class Label:
    def __init__(self):
        self.value = ""
        self.visible = False
        self.props = {}

    def setVisible(self, visible):
        self.visible = visible

    def isVisible(self):
        return self.visible

    def text(self):
        return self.value

    def setText(self, value):
        self.value = value

    def property(self, key):
        return self.props.get(key)

    def setProperty(self, key, value):
        self.props[key] = value


class SessionTable:
    def __init__(self):
        self.entries = []
        self.hidden = set()
        self.selected = None
        self.visible = True

    def replace_sessions(self, sessions):
        self.entries = [
            (s["identifier"], s["name"].casefold(), classify(s, "sync")[0], session_servers(s, "sync"))
            for s in sessions
        ]
        self.hidden.clear()

    def model(self):
        return self

    def rowCount(self):
        return len(self.entries)

    def filter_entries(self):
        return self.entries

    def setUpdatesEnabled(self, _enabled):
        pass

    def isRowHidden(self, row):
        return row in self.hidden

    def setRowHidden(self, row, hidden):
        self.hidden.add(row) if hidden else self.hidden.discard(row)

    def currentIndex(self):
        return SimpleNamespace(isValid=lambda: self.selected is not None, row=lambda: self.selected)

    def selectionModel(self):
        return SimpleNamespace(clear=lambda: setattr(self, "selected", None))

    def setVisible(self, visible):
        self.visible = visible

    def visible_identifiers(self):
        return [entry[0] for i, entry in enumerate(self.entries) if i not in self.hidden]


class Harness(servers.ServersEndpointsMixin, table_controller.SessionTableMixin):
    def __init__(self):
        self.ui_language = "en"
        self.server_selector = Combo()
        self.sync_server_filter = Combo()
        self.server_overview = Overview()
        self.pages = SimpleNamespace(currentIndex=lambda: 1)
        self.sync_table = SessionTable()
        self.sync_search = SimpleNamespace(text=lambda: "")
        self.sync_state_filter = SimpleNamespace(currentIndex=lambda: 0)
        self.sync_favorites_only = SimpleNamespace(isChecked=lambda: False)
        self.favorites = {"sync": set()}
        self.sync_filter_feedback = Label()
        self.sync_clear_filters = Label()
        self.sync_selection_hint = Label()
        self.filter_calls = 0
        self.snapshot = SimpleNamespace(sync=[], forward=[])

    def fit_table_to_rows(self, _table, **_kwargs):
        pass

    def filter_table(self, kind, value=None):
        self.filter_calls += 1
        table_controller.SessionTableMixin.filter_table(self, kind, value)

    def apply_sessions(self, sessions):
        self.snapshot = SimpleNamespace(sync=sessions, forward=[])
        self.sync_table.replace_sessions(sessions)
        self.filter_table("sync")
        self.update_server_groups()

    def choose(self, key):
        self.sync_server_filter.setCurrentIndex(self.sync_server_filter.findData(key))
        self.filter_table("sync")


class SyncServerFilterScopeTest(unittest.TestCase):
    def setUp(self):
        self.holder = Harness()
        holder = self.holder
        stack = ExitStack()
        self.addCleanup(stack.close)
        for obj, name, value in (
            (servers, "QTableWidgetItem", Item),
            (servers, "translate_text", translated),
            (servers, "add_localized_item", lambda combo, text, key: combo.addItem(translated(text, holder.ui_language), key)),
            (table_controller, "set_localized_text", lambda widget, text, **_kwargs: widget.setText(text)),
            (table_controller, "announce_accessible_message", lambda *_args: None),
        ):
            stack.enter_context(patch.object(obj, name, value))
        self.a = session("synthetic-a", "a")
        self.b = session("synthetic-b", "b")
        holder.apply_sessions([self.a, self.b])
        holder.choose(KEY_A)
        self.assertEqual(holder.sync_table.visible_identifiers(), ["a"])

    def test_disappearing_server_never_broadens_visible_table(self):
        h = self.holder
        h.sync_table.selected = 0
        h.apply_sessions([self.b])
        self.assertEqual(h.sync_server_filter.currentData(), KEY_A)
        self.assertEqual(h.sync_server_filter.currentText(), MISSING)
        self.assertEqual(h.sync_table.visible_identifiers(), [])
        self.assertIsNone(h.sync_table.selected)
        self.assertTrue(h.sync_clear_filters.visible)

    def test_same_exact_key_returns_with_only_its_sessions(self):
        h = self.holder
        h.apply_sessions([self.b])
        a2 = session("synthetic-a", "a-returned")
        h.apply_sessions([a2, self.b])
        self.assertEqual(h.sync_server_filter.currentData(), KEY_A)
        self.assertEqual(h.sync_server_filter.currentText(), "synthetic-a:22")
        self.assertEqual(h.sync_table.visible_identifiers(), ["a-returned"])

    def test_repeated_missing_group_does_not_rebuild_or_refilter(self):
        h = self.holder
        h.apply_sessions([self.b])
        clears, filters = h.sync_server_filter.clears, h.filter_calls
        h.update_server_groups()
        h.update_server_groups()
        self.assertEqual(h.sync_server_filter.clears, clears)
        self.assertEqual(h.filter_calls, filters)
        self.assertEqual(h.sync_server_filter.currentData(), KEY_A)

    def test_intentional_all_selection_is_never_restored_to_old_key(self):
        h = self.holder
        h.apply_sessions([self.b])
        h.choose("__all__")
        self.assertEqual(h.sync_table.visible_identifiers(), ["b"])
        h.update_server_groups()
        self.assertEqual(h.sync_server_filter.findData(KEY_A), -1)
        h.apply_sessions([self.a, self.b])
        self.assertEqual(h.sync_server_filter.currentData(), "__all__")
        self.assertEqual(h.sync_table.visible_identifiers(), ["a", "b"])

    def test_same_host_different_port_never_substitutes_for_exact_key(self):
        h = self.holder
        h.apply_sessions([session("synthetic-a", "other-port", port=2222), self.b])
        self.assertEqual(h.sync_server_filter.currentData(), KEY_A)
        self.assertEqual(h.sync_table.visible_identifiers(), [])
        self.assertEqual(h.sync_server_filter.currentText(), MISSING)

    def test_ssh_config_port_does_not_match_forced22_filter(self):
        h = self.holder
        implicit = session("SYNTHETIC-A", "implicit", port=0)
        implicit_key = "ssh:synthetic-a:default"
        h.apply_sessions([self.a, implicit, self.b])
        self.assertEqual(h.sync_table.visible_identifiers(), ["a"])
        h.choose(implicit_key)
        self.assertEqual(h.sync_table.visible_identifiers(), ["implicit"])
        h.apply_sessions([self.a, self.b])
        self.assertEqual(h.sync_server_filter.currentData(), implicit_key)
        self.assertEqual(h.sync_server_filter.currentText(), MISSING)
        self.assertEqual(h.sync_table.visible_identifiers(), [])
        h.apply_sessions([self.a, implicit, self.b])
        self.assertEqual(h.sync_table.visible_identifiers(), ["implicit"])

    def test_missing_label_localizes_without_changing_key(self):
        h = self.holder
        h.apply_sessions([self.b])
        h.ui_language = "cs"
        h.update_server_groups()
        self.assertEqual(h.sync_server_filter.currentData(), KEY_A)
        self.assertEqual(h.sync_server_filter.currentText(), MISSING_CS)
        self.assertEqual(h.sync_table.visible_identifiers(), [])

    def test_empty_snapshot_and_explicit_new_group_selection(self):
        h = self.holder
        h.apply_sessions([])
        self.assertEqual(h.sync_server_filter.currentData(), KEY_A)
        self.assertEqual(h.sync_table.visible_identifiers(), [])
        h.apply_sessions([self.b])
        h.choose(KEY_B)
        h.update_server_groups()
        self.assertEqual(h.sync_server_filter.currentData(), KEY_B)
        self.assertEqual(h.sync_table.visible_identifiers(), ["b"])
        self.assertEqual(h.sync_server_filter.findData(KEY_A), -1)


if __name__ == "__main__":
    unittest.main()
