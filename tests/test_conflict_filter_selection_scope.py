"""Synthetic conflict selection ownership; no actual conflict files or SSH."""

from __future__ import annotations

from contextlib import ExitStack, nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.services.conflict_inspector import ConflictChange, ConflictRecord
from mutaui.ui import conflict_inspector_dialog as dialog


class Widget:
    def __init__(self):
        self.enabled = False
        self.visible = False
        self.value = ""

    def setEnabled(self, enabled):
        self.enabled = enabled

    def setToolTip(self, _text):
        pass

    def setText(self, text):
        self.value = text

    def setVisible(self, visible):
        self.visible = visible

    def clear(self):
        self.value = ""

    def setPlaceholderText(self, _text):
        pass

    def setPlainText(self, text):
        self.value = text


class Search:
    def __init__(self):
        self.value = ""
        self.focused = False

    def text(self):
        return self.value

    def clear(self):
        self.value = ""

    def setFocus(self):
        self.focused = True


class Filter:
    def __init__(self):
        self.key = ""

    def currentData(self):
        return self.key

    def setCurrentIndex(self, _index):
        self.key = ""


class Item:
    def __init__(self, _value):
        pass

    def setToolTip(self, _text):
        pass


class Table:
    def __init__(self):
        self.rows = 0
        self.current = None
        self.selected = None
        self.explicit_selections = []

    def setRowCount(self, rows):
        self.rows = rows
        if self.selected is not None and self.selected >= rows:
            self.clear()

    def setItem(self, _row, _column, _item):
        pass

    def currentRow(self):
        return self.current if self.current is not None else -1

    def selectionModel(self):
        return SimpleNamespace(
            hasSelection=lambda: self.selected is not None,
            clear=self.clear,
        )

    def clear(self):
        self.current = None
        self.selected = None

    def selectRow(self, row):
        assert 0 <= row < self.rows
        self.current = row
        self.selected = row
        self.explicit_selections.append(row)


class Harness:
    _refresh = dialog.ConflictInspectorDialog._refresh
    _clear_filters = dialog.ConflictInspectorDialog._clear_filters
    _selected = dialog.ConflictInspectorDialog._selected
    _show_details = dialog.ConflictInspectorDialog._show_details
    _update_detail_actions = dialog.ConflictInspectorDialog._update_detail_actions
    _update_manual_resolution_action = dialog.ConflictInspectorDialog._update_manual_resolution_action
    _supports_manual_resolution = dialog.ConflictInspectorDialog._supports_manual_resolution
    _selected_artifact = dialog.ConflictInspectorDialog._selected_artifact
    _update_compare_enabled = dialog.ConflictInspectorDialog._update_compare_enabled

    def __init__(self, records):
        self._records = tuple(records)
        self._visible_records = ()
        self.search = Search()
        self.session_filter = Filter()
        self.table = Table()
        endpoint = SimpleNamespace(kind="local", path="/synthetic")
        shared = SimpleNamespace(
            measured_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            identity=SimpleNamespace(kind="sync"), stale_reason=None,
            alpha_or_source=endpoint, beta_or_destination=endpoint,
            native_config={},
        )
        self._snapshots = {r.session_identifier: shared for r in records}
        self._session_labels = {r.session_identifier: r.session_name for r in records}
        self._empty_status = "No synthetic conflicts"
        self._recommendation_policy = None
        self._recovery_pending = False
        self._on_manual_resolution = lambda _record: False
        self._audit_path = None
        self._inspection_task = None
        self._diff_process = None
        self._remote_artifact = None
        self._remote_artifact_target = None
        self._remote_artifact_side = None
        for key in (
            "clear_filters", "results_status", "details", "copy_details_button",
            "open_alpha", "open_beta", "inspect_alpha", "inspect_beta",
            "open_remote_copy", "compare_remote_local", "preview_status", "resolve_selected",
        ):
            setattr(self, key, Widget())

    def _local_path(self, _record, _side):
        return object()  # No actual filesystem access.

    def _remote_endpoint(self, _record, _side):
        return None

    def choose(self, record):
        self.table.selectRow(self._visible_records.index(record))
        self._show_details()

    def search_for(self, query):
        self.search.value = query
        self._refresh()


def record(identifier, name, path):
    return ConflictRecord(identifier, name, path,
                          (ConflictChange(path, "modified"),),
                          (ConflictChange(path, "modified"),))


class ConflictFilterSelectionScopeTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        for key, value in {
            "QSignalBlocker": lambda _widget: nullcontext(),
            "QTableWidgetItem": Item,
            "_text": lambda text: text,
            "MANUAL_RESOLUTION_ENABLED": True,
            "manual_resolution_winners": lambda _config: ("alpha", "beta"),
            "recommend_conflict_choice": lambda *_args, **_kwargs: None,
        }.items():
            stack.enter_context(patch.object(dialog, key, value))
        self.a = record("synthetic-session-a", "Session A", "shared.txt")
        self.b = record("synthetic-session-b", "Session B", "shared.txt")
        self.c = record("synthetic-session-c", "Session C", "different.txt")
        self.host = Harness((self.a, self.b, self.c))
        self.host._refresh()

    def assert_no_action_selection(self):
        h = self.host
        self.assertIsNone(h._selected())
        self.assertEqual(h.details.value, "")
        for button in (h.resolve_selected, h.copy_details_button, h.open_alpha,
                       h.open_beta, h.inspect_alpha, h.inspect_beta,
                       h.open_remote_copy, h.compare_remote_local):
            self.assertFalse(button.enabled)

    def test_initial_first_record_remains_selected_for_convenience(self):
        h = self.host
        self.assertIs(h._selected(), self.a)
        self.assertTrue(h.resolve_selected.enabled)
        self.assertTrue(h.open_alpha.enabled)
        self.assertIn(self.a.session_identifier, h.details.value)

    def test_filter_hiding_selected_record_never_selects_another_conflict(self):
        h = self.host
        h.search_for("different")
        self.assertEqual(h._visible_records, (self.c,))
        self.assert_no_action_selection()
        self.assertEqual(h.table.explicit_selections, [0])

    def test_same_relative_path_other_session_not_silently_selected(self):
        h = self.host
        h.session_filter.key = self.b.session_identifier
        h._refresh()
        self.assertEqual(h._visible_records, (self.b,))
        self.assert_no_action_selection()

    def test_still_visible_exact_record_preserved_at_new_row(self):
        h = self.host
        h.choose(self.c)
        h.search_for("different")
        self.assertIs(h._selected(), self.c)
        self.assertEqual(h.table.currentRow(), 0)
        self.assertTrue(h.resolve_selected.enabled)
        self.assertIn(self.c.session_identifier, h.details.value)

    def test_clearing_filters_after_lost_selection_requires_explicit_choice(self):
        h = self.host
        h.search_for("no-match")
        self.assert_no_action_selection()
        h._clear_filters()
        self.assertEqual(h._visible_records, (self.a, self.b, self.c))
        self.assert_no_action_selection()
        self.assertTrue(h.search.focused)
        h.choose(self.b)
        self.assertIs(h._selected(), self.b)
        self.assertTrue(h.resolve_selected.enabled)
        self.assertIn(self.b.session_identifier, h.details.value)

    def test_user_cleared_selection_not_recreated_by_filter_refresh(self):
        h = self.host
        h.table.selectionModel().clear()
        h._show_details()
        h._refresh()
        self.assert_no_action_selection()

    def test_remote_preview_action_stays_off_when_owning_record_hidden(self):
        h = self.host
        h._remote_artifact = SimpleNamespace(
            is_text=True, size_bytes=12, sha256="synthetic", host_key_sha256="synthetic",
            local_path="/synthetic-copy",
        )
        h._remote_artifact_target = (self.a.session_identifier, self.a.relative_path)
        h._remote_artifact_side = "alpha"
        h._show_details()
        self.assertTrue(h.open_remote_copy.enabled)
        self.assertTrue(h.compare_remote_local.enabled)
        h.search_for("Session B")
        self.assert_no_action_selection()
        h._clear_filters()
        self.assert_no_action_selection()
        h.choose(self.a)
        self.assertTrue(h.open_remote_copy.enabled)
        self.assertTrue(h.compare_remote_local.enabled)

    def test_initial_empty_and_later_population_do_not_select_without_user_action(self):
        prior_snapshot = self.host._snapshots[self.a.session_identifier]
        h = self.host = Harness(())
        h._refresh()
        self.assert_no_action_selection()
        h._records = (self.a,)
        h._session_labels[self.a.session_identifier] = self.a.session_name
        h._snapshots[self.a.session_identifier] = prior_snapshot
        # The list may be replenished; no automatic different record is chosen.
        h._refresh()
        self.assert_no_action_selection()


if __name__ == "__main__":
    unittest.main()
