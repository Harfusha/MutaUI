"""Synthetic launch backlog tests; no daemon, real path or native window."""

from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.ui.controllers import session_table_controller as controller
from mutaui.services import path_lookup


A = {"command": "open_session", "session_id": "synthetic-a"}
B = {"command": "open_session", "session_id": "synthetic-b"}
F = {"command": "open_folder", "path": "/synthetic/a"}
G = {"command": "open_folder", "path": "/synthetic/b"}


class FakeTable:
    def __init__(self):
        self.selected = []

    def model(self):
        return SimpleNamespace(
            row_for_identifier=lambda identifier: {"synthetic-a": 0, "synthetic-b": 1}[identifier]
        )

    def selectRow(self, row):
        self.selected.append(row)


class FakeWindow(controller.SessionTableMixin):
    def __init__(self, *, initial=False):
        self.demo = False
        self.client = SimpleNamespace(binary="synthetic-cli")
        self.pending_poll = False
        self._initial_refresh_pending = initial
        self._pending_launch_requests = []
        self.snapshot = SimpleNamespace(
            binary="synthetic-cli", daemon=False, sessions_stale=True,
            sync_observed_at=None, forward_observed_at=None,
            sync=(), forward=(),
        )
        self.refreshes = []
        self.routes = []
        self.pages = []
        self.sync_table = FakeTable()
        self.forward_table = FakeTable()

    def showNormal(self):
        pass

    def raise_(self):
        pass

    def activateWindow(self):
        pass

    def refresh(self, *, force=False):
        self.refreshes.append(force)
        self.pending_poll = True

    def set_page(self, page):
        self.pages.append(page)

    def refresh_detail(self, kind):
        self.routes.append((kind, self.current_id))

    def focus_session_from_navigator(self, kind, identifier):
        # The Safe46 successor delegates the already verified exact route.
        self.set_page(1 if kind == "sync" else 2)
        table = self.sync_table if kind == "sync" else self.forward_table
        table.selectRow(table.model().row_for_identifier(identifier))
        return True

    def observe(self):
        self.snapshot.daemon = True
        self.snapshot.sessions_stale = False
        self.snapshot.sync_observed_at = object()
        self.snapshot.forward_observed_at = object()
        self.snapshot.sync = ({"identifier": "synthetic-a"}, {"identifier": "synthetic-b"})
        self.pending_poll = False
        self._initial_refresh_pending = False


class PendingLaunchBacklogTest(unittest.TestCase):
    def setUp(self):
        self.notices = []
        self.lang = "en"
        self.on_notice = None

        def information(_parent, title, message):
            self.notices.append((title, message))
            if self.on_notice:
                self.on_notice()

        for patcher in (
            patch.object(controller, "QMessageBox", SimpleNamespace(information=information)),
            patch.object(controller, "active_language", lambda: self.lang),
            patch.object(controller, "from_session_dict", lambda kind, raw, **kwargs: raw),
            patch.object(
                path_lookup,
                "find_local_sessions_for_path",
                lambda _sessions, path: ("synthetic-a" if path == F["path"] else "synthetic-b",),
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_adjacent_repeated_clicks_wait_for_one_initial_route(self):
        window = FakeWindow(initial=True)
        for _ in range(40):
            window.handle_launch_request(dict(A))
        self.assertEqual(window._pending_launch_requests, [A])
        self.assertEqual(window.refreshes, [])
        window.observe()
        window._complete_pending_launch_requests()
        self.assertEqual(window.routes, [("sync", "synthetic-a")])
        self.assertEqual(window._pending_launch_requests, [])
        self.assertEqual(self.notices, [])

    def test_exact_aba_final_selection_and_single_active_poll(self):
        window = FakeWindow()
        for message in (A, A, B, B, A, A):
            window.handle_launch_request(message)
        self.assertEqual(window.refreshes, [True])
        self.assertEqual(window._pending_launch_requests, [A, B, A])
        window.observe()
        window._complete_pending_launch_requests()
        self.assertEqual(
            window.routes,
            [("sync", "synthetic-a"), ("sync", "synthetic-b"), ("sync", "synthetic-a")],
        )
        self.assertEqual(window.current_id, "synthetic-a")

    def test_folder_routes_preserve_distinct_raw_paths_and_cross_command_order(self):
        window = FakeWindow()
        for message in (F, F, G, A, A):
            window.handle_launch_request(message)
        self.assertEqual(window._pending_launch_requests, [F, G, A])
        window.observe()
        window._complete_pending_launch_requests()
        self.assertEqual(
            window.routes,
            [("sync", "synthetic-a"), ("sync", "synthetic-b"), ("sync", "synthetic-a")],
        )

    def test_failed_mixed_batch_one_notice_no_automatic_retry(self):
        window = FakeWindow()
        for message in (A, B, A, F, G):
            window.handle_launch_request(message)
        window.pending_poll = False
        window._complete_pending_launch_requests()
        self.assertEqual(self.notices, [
            ("Open session", "A current session list is unavailable. Refresh status and retry.")
        ])
        self.assertEqual(window._pending_launch_requests, [])
        self.assertEqual(window.refreshes, [True])
        self.assertEqual(window.routes, [])
        window._complete_pending_launch_requests()
        self.assertEqual(len(self.notices), 1)

    def test_failed_folder_batch_localized_title_and_notice(self):
        self.lang = "cs"
        window = FakeWindow(initial=True)
        for message in (F, G):
            window.handle_launch_request(message)
        window._complete_pending_launch_requests()
        self.assertEqual(self.notices, [
            (
                "Otevřít složku",
                "Aktuální seznam relací není dostupný. Obnovte stav a zkuste to znovu.",
            )
        ])

    def test_new_explicit_request_during_failure_notice_is_not_lost(self):
        window = FakeWindow(initial=True)
        window.handle_launch_request(A)
        window._initial_refresh_pending = False
        self.on_notice = lambda: window.handle_launch_request(B)
        window._complete_pending_launch_requests()
        self.on_notice = None
        self.assertEqual(window._pending_launch_requests, [B])
        self.assertEqual(window.refreshes, [True])
        window.observe()
        window._complete_pending_launch_requests()
        self.assertEqual(window.routes, [("sync", "synthetic-b")])

    def test_immediate_non_session_and_fresh_explicit_repeats_are_not_coalesced(self):
        window = FakeWindow(initial=True)
        window.handle_launch_request({"command": "focus"})
        window.handle_launch_request({"command": "doctor"})
        self.assertEqual(window.pages, [7])
        self.assertEqual(window._pending_launch_requests, [])
        window.observe()
        window.handle_launch_request(A)
        window.handle_launch_request(A)
        self.assertEqual(window.routes, [("sync", "synthetic-a"), ("sync", "synthetic-a")])
        self.assertEqual(window.refreshes, [])


if __name__ == "__main__":
    unittest.main()
