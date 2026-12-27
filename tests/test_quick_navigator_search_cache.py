"""Synthetic quick-navigation search index; no actual sessions or GUI."""

from __future__ import annotations

from contextlib import ExitStack
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.ui import quick_navigator as navigator


class Item:
    def __init__(self, *values):
        self.title = values[-1]
        self.data = None
        self.tooltip = ""

    def setData(self, _role, value):
        self.data = value

    def setToolTip(self, value):
        self.tooltip = value


class ListWidget:
    def __init__(self):
        self.items = []
        self.row = -1
        self.visible = False

    def clear(self):
        self.items.clear()
        self.row = -1

    def insertItem(self, index, item):
        self.items.insert(index, item)

    def addItem(self, item):
        self.items.append(item)

    def count(self):
        return len(self.items)

    def setVisible(self, visible):
        self.visible = visible

    def setCurrentRow(self, row):
        self.row = row


class Visibility:
    def __init__(self):
        self.visible = False

    def setVisible(self, visible):
        self.visible = visible


class Harness:
    filter = navigator.QuickNavigator.filter
    if hasattr(navigator.QuickNavigator, "_indexed_commands"):
        _indexed_commands = navigator.QuickNavigator._indexed_commands

    def __init__(self, commands):
        self.commands = tuple(commands)
        self.list = ListWidget()
        self.no_results = Visibility()

    def parentWidget(self):
        return None

    def payload(self):
        return [(item.title, item.data, item.tooltip) for item in self.list.items]


class QuickNavigatorSearchCacheTest(unittest.TestCase):
    def setUp(self):
        self.routes = []
        self.language = "en"
        self.translations = []
        self.normalizations = []
        real_search = navigator._search_text

        def translated(text, language):
            self.translations.append((text, language))
            mapping = {
                "Open Build": "Otevřít sestavení",
                "Open Other": "Otevřít sestavení",
                "Pause Build": "Pozastavit sestavení",
                "Sessions": "Relace",
            }
            return mapping.get(text, text) if language == "cs" else text

        def search_text(value):
            self.normalizations.append(value)
            return real_search(value)

        stack = ExitStack()
        self.addCleanup(stack.close)
        for key, value in {
            "PAGE_ROUTES": self.routes,
            "active_language": lambda: self.language,
            "translate_text": translated,
            "translate_route": lambda _route, field, lang, fallback: "Relace" if field == "title" and lang == "cs" else fallback,
            "_search_text": search_text,
            "QListWidgetItem": Item,
            "stroke_icon": lambda *_args: "synthetic-icon",
        }.items():
            stack.enter_context(patch.object(navigator, key, value))

    def test_static_command_metadata_reused_across_eight_keystrokes(self):
        size = 1000
        holder = Harness(("open", "sync", f"id-{i}", f"Command {i}", f"Search {i}") for i in range(size))
        for query in ("x", "xy", "xyz", "other", "otherx", "never", "neverx", "none"):
            holder.filter(query)
            self.assertEqual(holder.payload(), [])
        self.assertEqual(len(self.translations), 2 * size)
        self.assertEqual(len(self.normalizations), size + 8)
        self.assertTrue(holder.no_results.visible)
        self.assertFalse(holder.list.visible)

    def test_exact_duplicate_title_disambiguation_includes_all_commands(self):
        holder = Harness((
            ("open", "sync", "id-a", "Open Build", "žluťoučký kůň alpha"),
            ("open", "sync", "id-b", "Open Build", "other beta"),
        ))
        holder.filter("zlutoucky")
        self.assertEqual(holder.payload(), [
            ("Open Build · id-a", ("command", "open", "sync", "id-a"), "Open Build · id-a"),
        ])
        holder.filter("open")
        self.assertEqual([x[0] for x in holder.payload()], ["Open Build · id-a", "Open Build · id-b"])
        self.assertEqual(holder.list.row, 0)
        self.assertTrue(holder.list.visible)

    def test_language_change_rebuilds_localized_collision_and_search(self):
        holder = Harness((
            ("open", "sync", "id-a", "Open Build", "alpha"),
            ("open", "sync", "id-b", "Open Other", "beta"),
        ))
        holder.filter("open")
        self.assertEqual([x[0] for x in holder.payload()], ["Open Build", "Open Other"])
        self.assertEqual(len(self.translations), 4)
        self.language = "cs"
        holder.filter("otevrit sestaveni")
        self.assertEqual([x[0] for x in holder.payload()], [
            "Otevřít sestavení · id-a", "Otevřít sestavení · id-b",
        ])
        self.assertEqual(len(self.translations), 6)
        holder.filter("beta")
        self.assertEqual([x[0] for x in holder.payload()], ["Otevřít sestavení · id-b"])
        self.assertEqual(len(self.translations), 6)

    def test_replaced_command_tuple_never_returns_old_results(self):
        holder = Harness((("open", "sync", "old-id", "Open Build", "old-token"),))
        holder.filter("old-token")
        self.assertEqual(holder.payload()[0][1][-1], "old-id")
        holder.commands = (("pause", "sync", "new-id", "Pause Build", "new-token"),)
        holder.filter("old-token")
        self.assertEqual(holder.payload(), [])
        holder.filter("new-token")
        self.assertEqual(holder.payload()[0], (
            "Pause Build", ("command", "pause", "sync", "new-id"), "Pause Build",
        ))
        self.assertEqual(len(self.translations), 4)

    def test_exact_route_priority_and_command_order_are_unchanged(self):
        self.routes.extend((
            SimpleNamespace(route_id="overview", title="Overview", caption="Summary", search_description="Sessions overview"),
            SimpleNamespace(route_id="sessions", title="Sessions", caption="Manage", search_description="Active sessions"),
        ))
        holder = Harness((
            ("open", "sync", "id-a", "Open Build", "sessions"),
            ("pause", "sync", "id-b", "Pause Build", "sessions"),
        ))
        holder.filter("sessions")
        self.assertEqual([x[0] for x in holder.payload()], ["Sessions", "Overview", "Open Build", "Pause Build"])
        self.assertEqual([x[1] for x in holder.payload()], [
            1, 0, ("command", "open", "sync", "id-a"), ("command", "pause", "sync", "id-b"),
        ])

    def test_empty_query_keeps_full_catalog_and_no_results_state(self):
        holder = Harness(("open", "sync", f"id-{i}", f"Title {i}", f"Token {i}") for i in range(1200))
        holder.filter("")
        self.assertEqual(len(holder.payload()), 1200)
        self.assertFalse(holder.no_results.visible)
        holder.filter("no-synthetic-match")
        self.assertEqual(holder.payload(), [])
        self.assertTrue(holder.no_results.visible)
        holder.filter("")
        self.assertEqual(len(holder.payload()), 1200)
        self.assertFalse(holder.no_results.visible)


if __name__ == "__main__":
    unittest.main()
