"""Synthetic Servers page selection recovery; no actual Mutagen sessions or actions."""

from __future__ import annotations

from contextlib import ExitStack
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
        self.data = {}

    def text(self):
        return self.value

    def setText(self, value):
        self.value = value

    def setData(self, key, value):
        self.data[key] = value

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
        self, sessions, *, fresh=True, partial=False, binary="synthetic-cli", observed=True
    ):
        self.snapshot = SimpleNamespace(
            sync=sessions, forward=[], daemon=True, binary=binary,
            sessions_stale=not fresh or partial,
            sync_status="incomplete" if partial else ("fresh" if fresh else "stale"),
            forward_status="fresh" if fresh else "stale",
            sync_observed_at=object() if observed else None,
            forward_observed_at=object() if observed else None,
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
