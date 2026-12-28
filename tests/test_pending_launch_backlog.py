"""Synthetic launch backlog tests; no daemon, real path or native window."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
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
            sync_status="unknown", forward_status="unknown",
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

    def observe(self, observed_at=None):
        self.snapshot.daemon = True
        self.snapshot.sessions_stale = False
        self.snapshot.sync_status = "fresh"
        self.snapshot.forward_status = "fresh"
        receipt = datetime.now(UTC) if observed_at is None else observed_at
        self.snapshot.sync_observed_at = receipt
        self.snapshot.forward_observed_at = receipt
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

    @staticmethod
    def notification(window, kind, identifier="synthetic-a"):
        return {
            "command": "open_notification_session", "session_kind": kind,
            "session_id": identifier, "notification_scope": (window.client, window.client.binary),
        }

    def test_actual_single_tray_click_opens_current_typed_session_without_refresh(self):
        from mutaui.ui.controllers.tray_controller import TrayMixin

        window = FakeWindow()
        window.observe()
        window.snapshot.forward = ({"identifier": "synthetic-a"},)
        window.snapshot.sync_status = "unavailable"
        window.snapshot.sessions_stale = True
        window._last_notification_session_keys = (("forward", "synthetic-a"),)
        window._last_notification_scope = (window.client, window.client.binary)
        TrayMixin.open_notified_issue(window)
        self.assertEqual(window.routes, [("forward", "synthetic-a")])
        self.assertEqual(window.refreshes, [])
        self.assertEqual(window._pending_launch_requests, [])

    def test_private_notification_route_is_not_an_external_ipc_command(self):
        from mutaui.services.instance_lifecycle import (
            InstanceLifecycleError, validate_instance_message,
        )

        window = FakeWindow()
        with self.assertRaises(InstanceLifecycleError):
            validate_instance_message(self.notification(window, "forward"))
        with self.assertRaises(InstanceLifecycleError):
            validate_instance_message({**A, "session_kind": "forward"})
        self.assertEqual(validate_instance_message(A), A)

    def test_typed_notification_uses_only_its_fresh_kind_without_extra_refresh(self):
        for kind, other in (("sync", "forward"), ("forward", "sync")):
            for status in ("stale", "unavailable", "unknown", "incomplete"):
                with self.subTest(kind=kind, sibling_status=status):
                    window = FakeWindow()
                    window.observe()
                    setattr(window.snapshot, kind, ({"identifier": "synthetic-a"},))
                    setattr(window.snapshot, other, ({"identifier": "synthetic-a"},))
                    setattr(window.snapshot, f"{other}_status", status)
                    window.snapshot.sessions_stale = True
                    window.handle_launch_request(self.notification(window, kind))
                    self.assertEqual(window.routes, [(kind, "synthetic-a")])
                    self.assertEqual(window.refreshes, [])
                    self.assertEqual(window._pending_launch_requests, [])
                    # The external, untyped session route still needs both full lists.
                    window.handle_launch_request(A)
                    self.assertEqual(window.routes, [(kind, "synthetic-a")])
                    self.assertEqual(window.refreshes, [True])
                    self.assertEqual(window._pending_launch_requests, [A])

    def test_typed_notification_rejects_duplicate_within_kind_not_other_kind(self):
        window = FakeWindow()
        window.observe()
        window.snapshot.sync = ({"identifier": "synthetic-a"}, {"identifier": "synthetic-a"})
        window.snapshot.forward = ({"identifier": "synthetic-a"},)
        window.handle_launch_request(self.notification(window, "sync"))
        self.assertEqual(window.routes, [])
        self.assertEqual(window.refreshes, [])
        self.assertEqual(len(self.notices), 1)
        window.handle_launch_request(self.notification(window, "forward"))
        self.assertEqual(window.routes, [("forward", "synthetic-a")])

    def test_typed_notification_waits_only_on_its_own_list_then_routes_once(self):
        window = FakeWindow()
        window.observe()
        window.snapshot.forward = ({"identifier": "synthetic-a"},)
        window.snapshot.forward_status = "stale"
        window.snapshot.sessions_stale = True
        request = self.notification(window, "forward")
        window.handle_launch_request(request)
        window.handle_launch_request(request)
        self.assertEqual(window.refreshes, [True])
        self.assertEqual(window._pending_launch_requests, [request])
        self.assertEqual(window.routes, [])
        window.observe()
        window.snapshot.forward = ({"identifier": "synthetic-a"},)
        window.snapshot.sync_status = "unavailable"
        window.snapshot.sessions_stale = True
        window._complete_pending_launch_requests()
        self.assertEqual(window.routes, [("forward", "synthetic-a")])
        self.assertEqual(window.refreshes, [True])

    def test_notification_client_switch_aba_retires_pending_and_old_click(self):
        window = FakeWindow()
        request = self.notification(window, "sync")
        window.handle_launch_request(request)
        self.assertEqual(window.refreshes, [True])
        original = window.client
        window.client = SimpleNamespace(binary="different-cli")
        window.client = SimpleNamespace(binary=original.binary)
        window.observe()
        window._complete_pending_launch_requests()
        self.assertEqual(window.routes, [])
        self.assertEqual(window._pending_launch_requests, [])
        self.assertEqual(len(self.notices), 1)
        window.handle_launch_request(request)
        self.assertEqual(window.routes, [])
        self.assertEqual(window.refreshes, [True])
        self.assertEqual(len(self.notices), 2)
        window.handle_launch_request(self.notification(window, "sync"))
        self.assertEqual(window.routes, [("sync", "synthetic-a")])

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

    def test_fresh_sync_folder_ignores_unrelated_forward_failure_without_refresh(self):
        for forward_status in ("stale", "unavailable", "incomplete", "unknown"):
            with self.subTest(forward_status=forward_status):
                window = FakeWindow()
                window.observe()
                window.snapshot.sessions_stale = True
                window.snapshot.forward_status = forward_status
                # A stale forwarding row cannot supply or veto a sync path owner.
                window.snapshot.forward = ({"identifier": "synthetic-a"},)
                if forward_status == "unavailable":
                    window.snapshot.forward_observed_at = None
                projected = []
                with patch.object(
                    controller, "from_session_dict",
                    side_effect=lambda kind, raw, **kw: projected.append(
                        (kind, raw["identifier"], kw["stale_reason"])
                    ) or raw,
                ):
                    window.handle_launch_request(F)
                self.assertEqual(window.routes, [("sync", "synthetic-a")])
                self.assertEqual(projected, [
                    ("sync", "synthetic-a", None), ("sync", "synthetic-b", None),
                ])
                self.assertEqual(window.refreshes, [])
                self.assertEqual(window._pending_launch_requests, [])
                # The same untyped ID still requires both current lists.
                window.handle_launch_request(A)
                self.assertEqual(window._pending_launch_requests, [A])
                self.assertEqual(window.refreshes, [True])
        self.assertEqual(self.notices, [])

    def test_authoritative_launch_timestamp_exact_inclusive_age_and_aware_offset(self):
        now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
        window = FakeWindow()
        window.observe(now - timedelta(seconds=controller.FRESHNESS_SECONDS))
        self.assertTrue(window._has_authoritative_session_lists("open_folder", now=now))
        self.assertTrue(window._has_authoritative_session_lists("open_session", now=now))
        window.observe((now - timedelta(seconds=1)).astimezone(timezone(timedelta(hours=2))))
        self.assertTrue(window._has_authoritative_session_lists("open_session", now=now))
        invalid = (
            now - timedelta(seconds=controller.FRESHNESS_SECONDS, microseconds=1),
            now + timedelta(microseconds=1), now.replace(tzinfo=None), object(), None,
        )
        for stamp in invalid:
            with self.subTest(stamp=stamp):
                window.observe(now)
                window.snapshot.sync_observed_at = stamp
                self.assertFalse(window._has_authoritative_session_lists("open_folder", now=now))
                self.assertFalse(window._has_authoritative_session_lists("open_session", now=now))
                window.observe(now)
                window.snapshot.forward_observed_at = stamp
                self.assertTrue(window._has_authoritative_session_lists("open_folder", now=now))
                self.assertFalse(window._has_authoritative_session_lists("open_session", now=now))
        window.demo = True
        self.assertTrue(window._has_authoritative_session_lists("open_session", now=now))

    def test_expired_fresh_flag_queues_existing_refresh_and_never_reads_old_folder(self):
        window = FakeWindow()
        window.observe(datetime.now(UTC) - timedelta(seconds=controller.FRESHNESS_SECONDS + 1))
        with patch.object(path_lookup, "find_local_sessions_for_path") as lookup:
            window.handle_launch_request(F)
            window.handle_launch_request(A)
            lookup.assert_not_called()
        self.assertEqual(window.refreshes, [True])
        self.assertEqual(window._pending_launch_requests, [F, A])
        self.assertEqual(window.routes, [])

        # Even another expired observation cannot route or automatically retry.
        window.pending_poll = False
        window._complete_pending_launch_requests()
        self.assertEqual(window.refreshes, [True])
        self.assertEqual(window.routes, [])
        self.assertEqual(window._pending_launch_requests, [])
        self.assertEqual(len(self.notices), 1)

        # A new explicit request after a genuinely recent observation proceeds.
        window.observe()
        window.handle_launch_request(F)
        self.assertEqual(window.routes, [("sync", "synthetic-a")])
        self.assertEqual(window.refreshes, [True])

    def test_expired_forward_receipt_does_not_veto_current_sync_folder(self):
        window = FakeWindow()
        window.observe()
        window.snapshot.forward_observed_at -= timedelta(seconds=controller.FRESHNESS_SECONDS + 1)
        window.handle_launch_request(F)
        self.assertEqual(window.routes, [("sync", "synthetic-a")])
        self.assertEqual(window.refreshes, [])
        window.handle_launch_request(A)
        self.assertEqual(window._pending_launch_requests, [A])
        self.assertEqual(window.refreshes, [True])

    def test_folder_requires_current_unique_sync_receipt_and_never_uses_stale_paths(self):
        for missing in ("stale", "incomplete", "unknown", "unavailable", "timestamp",
                        "binary", "daemon", "unconfigured"):
            with self.subTest(missing=missing):
                window = FakeWindow()
                window.observe()
                window.snapshot.sessions_stale = True
                if missing in {"stale", "incomplete", "unknown", "unavailable"}:
                    window.snapshot.sync_status = missing
                elif missing == "timestamp":
                    window.snapshot.sync_observed_at = None
                elif missing == "binary":
                    window.snapshot.binary = "foreign-cli"
                elif missing == "daemon":
                    window.snapshot.daemon = False
                else:
                    window.snapshot.binary = window.client.binary = None
                with patch.object(path_lookup, "find_local_sessions_for_path") as lookup:
                    window.handle_launch_request(F)
                    window.pending_poll = False
                    window._complete_pending_launch_requests()
                    lookup.assert_not_called()
                self.assertEqual(window.refreshes, [True])
                self.assertEqual(window.routes, [])
                self.assertEqual(window._pending_launch_requests, [])

        window = FakeWindow()
        window.observe()
        window.snapshot.sync = (
            {"identifier": "synthetic-a"}, {"identifier": "synthetic-a"},
        )
        window.handle_launch_request(F)
        self.assertEqual(window.routes, [])
        self.assertEqual(window.refreshes, [])
        self.assertIn("unavailable or ambiguous", self.notices[-1][1])

    def test_verified_empty_sync_is_not_an_unavailable_folder_lookup(self):
        window = FakeWindow()
        window.observe()
        window.snapshot.sync = ()
        window.snapshot.sessions_stale = True
        window.snapshot.forward_status = "unavailable"
        window.snapshot.forward_observed_at = None
        with patch.object(path_lookup, "find_local_sessions_for_path", return_value=()) as lookup:
            window.handle_launch_request(F)
            lookup.assert_called_once_with([], F["path"])
        self.assertEqual(window.routes, [])
        self.assertEqual(window.refreshes, [])
        self.assertEqual(self.notices, [
            ("Open folder", "No current local sync root contains this path.")
        ])

    def test_folder_scope_does_not_weaken_untyped_cross_kind_ambiguity(self):
        window = FakeWindow()
        window.observe()
        window.snapshot.forward = ({"identifier": "synthetic-a"},)
        window.handle_launch_request(F)
        window.handle_launch_request(A)
        self.assertEqual(window.routes, [("sync", "synthetic-a")])
        self.assertEqual(window.refreshes, [])
        self.assertIn("unavailable or ambiguous", self.notices[-1][1])

    def test_partial_batch_routes_available_folders_in_order_and_coalesces_untyped_failure(self):
        window = FakeWindow()
        for message in (A, F, F, B, G, F):
            window.handle_launch_request(message)
        self.assertEqual(window._pending_launch_requests, [A, F, B, G, F])
        window.observe()
        window.snapshot.sessions_stale = True
        window.snapshot.forward_status = "unavailable"
        window.snapshot.forward_observed_at = None
        window._complete_pending_launch_requests()
        self.assertEqual(window.routes, [
            ("sync", "synthetic-a"), ("sync", "synthetic-b"), ("sync", "synthetic-a"),
        ])
        self.assertEqual(window.refreshes, [True])
        self.assertEqual(window._pending_launch_requests, [])
        self.assertEqual(self.notices, [
            ("Open session", "A current session list is unavailable. Refresh status and retry.")
        ])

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
