"""Synthetic refresh ownership controls. No Mutagen executable or real settings."""
from __future__ import annotations

import unittest
from datetime import UTC, datetime
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from mutaui.adapters.mutagen_client import Snapshot
from mutaui.ui.controllers import snapshot_controller as controller
from mutaui.ui.controllers import session_table_controller as table_controller
from mutaui.ui.controllers import tray_controller as tray_controller


def fresh(binary="synthetic-a", identifier="old"):
    observed = datetime.now(UTC)
    return Snapshot(
        binary=binary, daemon=True, daemon_state="running",
        sync=[{"identifier": identifier}], sync_status="fresh",
        forward_status="fresh", sync_observed_at=observed, forward_observed_at=observed,
    )


class Host(controller.SnapshotLifecycleMixin, table_controller.SessionTableMixin):
    def __init__(self):
        self.demo = False
        self.client = SimpleNamespace(binary="synthetic-a")
        self.snapshot = fresh()
        self.pending_poll = self.pending_action = False
        self._refresh_again = False
        self._snapshot_poll_owner = None
        self._refresh_generation = 0
        self._refresh_cancel_event = Event()
        self._shutdown_pending = False
        self._version_cache = ("", 0.0, "")
        self.poll_backoff = SimpleNamespace(can_retry=lambda force: True)
        self._pending_launch_requests = [{"command": "open_session", "session_id": "old"}]
        self.submissions = []
        self.errors = []
        self.routed = []
        self.applied = []
        self.submit_error = False
        self.render_error = False

    def submit(self, work, on_result=None, on_error=None, on_done=None):
        self.submissions.append((work, on_result, on_error, on_done))
        if self.submit_error:
            raise RuntimeError("synthetic dispatcher start failed")

    def apply_snapshot(self, snapshot, /, *, generation=None):
        self.applied.append(snapshot)
        if self.render_error:
            raise RuntimeError("synthetic presentation failed")
        self.snapshot = snapshot

    def report_refresh_error(self, message):
        self.errors.append(message)

    def handle_launch_request(self, message):
        self.routed.append(dict(message))


class SnapshotRefreshOwnershipTest(unittest.TestCase):
    def setUp(self):
        self.notices = []
        patches = (
            patch.object(
                controller, "MutagenClient", lambda binary, **_kw: SimpleNamespace(binary=binary)
            ),
            patch.object(table_controller, "QMessageBox", SimpleNamespace(
                information=lambda _parent, title, message: self.notices.append((title, message))
            )),
            patch.object(table_controller, "active_language", lambda: "en"),
        )
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def assert_unavailable(self, host, message):
        self.assertFalse(host._has_authoritative_session_lists())
        self.assertFalse(host.pending_poll)
        self.assertIsNone(host._snapshot_poll_owner)
        self.assertFalse(host.snapshot.daemon)
        self.assertEqual(host.snapshot.daemon_state, "unavailable")
        self.assertEqual(host.errors, [message])
        self.assertEqual(host.routed, [])
        self.assertEqual(host._pending_launch_requests, [])
        self.assertEqual(self.notices, [
            ("Open session", "A current session list is unavailable. Refresh status and retry.")
        ])

    def test_synchronous_dispatch_failure_releases_exact_owner_and_explicit_retry(self):
        host = Host()
        host.submit_error = True
        host.refresh(force=True)
        self.assert_unavailable(host, "synthetic dispatcher start failed")
        self.assertEqual(len(host.submissions), 1)
        host.submit_error = False
        host.refresh(force=True)
        self.assertTrue(host.pending_poll)
        _, success, _, done = host.submissions[-1]
        success(fresh(identifier="new"))
        done()
        self.assertFalse(host.pending_poll)
        self.assertTrue(host._has_authoritative_session_lists())

    def test_synchronous_client_setup_failure_never_submits_and_keeps_retry_available(self):
        host = Host()
        with patch.object(
            controller, "MutagenClient", side_effect=RuntimeError("synthetic setup failed")
        ):
            host.refresh(force=True)
        self.assert_unavailable(host, "synthetic setup failed")
        self.assertEqual(host.submissions, [])
        host.refresh(force=True)
        self.assertEqual(len(host.submissions), 1)
        host.submissions[0][1](fresh())
        host.submissions[0][3]()
        self.assertTrue(host._has_authoritative_session_lists())

    def test_worker_failure_never_uses_last_successful_list(self):
        host = Host()
        host.refresh(force=True)
        _, success, error, done = host.submissions[0]
        error("synthetic read failed")
        done()
        self.assert_unavailable(host, "synthetic read failed")
        self.assertEqual(host.applied[0].sync_status, "unavailable")
        self.assertEqual(host.applied[0].forward_status, "unavailable")
        success(fresh(identifier="late"))
        done()
        self.assertEqual(len(host.applied), 1)
        self.assertFalse(host.pending_poll)

    def test_force_coalesces_and_retired_callbacks_never_release_successor(self):
        host = Host()
        host.refresh(force=True)
        _, success, error, done = host.submissions[0]
        host.refresh(force=True)
        host.refresh(force=True)
        self.assertEqual(len(host.submissions), 1)
        error("retired error")
        success(fresh(identifier="retired"))
        done()
        self.assertEqual(len(host.submissions), 2)
        owner = host._snapshot_poll_owner
        done()
        error("retired error")
        self.assertIs(host._snapshot_poll_owner, owner)
        self.assertTrue(host.pending_poll)
        self.assertEqual(host.errors, [])
        self.assertEqual(host.applied, [])
        host.submissions[1][1](fresh(identifier="latest"))
        host.submissions[1][3]()
        self.assertFalse(host.pending_poll)
        self.assertEqual(host.routed, [{"command": "open_session", "session_id": "old"}])
        self.assertEqual(self.notices, [])

    def test_ordinary_success_and_exact_binary_replacement(self):
        host = Host()
        host.refresh(force=True)
        _, success, error, done = host.submissions[0]
        host.client = SimpleNamespace(binary="synthetic-b")
        host.refresh(force=True)
        host.client = SimpleNamespace(binary="synthetic-a")
        host.refresh(force=True)
        success(fresh(identifier="old-generation"))
        error("obsolete")
        done()
        self.assertEqual(len(host.submissions), 2)
        self.assertEqual(host.applied, [])
        self.assertEqual(host.errors, [])
        self.assertTrue(host.pending_poll)
        host.submissions[1][1](fresh(identifier="new-generation"))
        host.submissions[1][3]()
        self.assertTrue(host._has_authoritative_session_lists())
        self.assertFalse(host.pending_poll)
        self.assertEqual(len(host.applied), 1)
        self.assertEqual(host.snapshot.sync[0]["identifier"], "new-generation")

    def test_render_exception_is_nonrecursive_and_cannot_reauthorize_old_list(self):
        host = Host()
        host.render_error = True
        host.refresh(force=True)
        _, success, _, done = host.submissions[0]
        success(fresh(identifier="unused"))
        done()
        self.assert_unavailable(host, "synthetic presentation failed")
        self.assertEqual(len(host.applied), 1)
        self.assertEqual(host.snapshot.sync_status, "stale")
        self.assertEqual(host.snapshot.forward_status, "stale")

    def test_cancelled_scope_drops_old_result_and_does_not_start_new_poll(self):
        host = Host()
        host.refresh(force=True)
        _, success, error, done = host.submissions[0]
        host._refresh_cancel_event.set()
        host._shutdown_pending = True
        success(fresh(identifier="late"))
        error("late")
        done()
        host.refresh(force=True)
        self.assertFalse(host.pending_poll)
        self.assertEqual(len(host.submissions), 1)
        self.assertEqual(host.applied, [])
        self.assertEqual(host.errors, [])
        self.assertEqual(host.routed, [])

    def test_true_close_retires_poll_without_discarding_worker_tracking(self):
        host = Host()
        host.refresh(force=True)
        owner = host._snapshot_poll_owner
        host._allow_exit = False
        host.conf = {"tray": True}
        host.tray = SimpleNamespace(isVisible=lambda: True)
        host.hide = lambda: None
        stopped = []
        host.tail_timer = SimpleNamespace(stop=lambda: stopped.append("tail"))
        host.timer = SimpleNamespace(stop=lambda: stopped.append("poll"))
        host.workers = {123}
        host.statusBar = lambda: SimpleNamespace(showMessage=lambda _msg: None)
        event = SimpleNamespace(ignore=lambda: None, accept=lambda: None)
        with patch.object(
            tray_controller, "QSystemTrayIcon", SimpleNamespace(isSystemTrayAvailable=lambda: True)
        ):
            tray_controller.TrayMixin.closeEvent(host, event)
            self.assertIs(host._snapshot_poll_owner, owner)
            self.assertTrue(host.pending_poll)
            self.assertFalse(host._refresh_cancel_event.is_set())
            self.assertEqual(stopped, [])
            host._allow_exit = True
            tray_controller.TrayMixin.closeEvent(host, event)
        self.assertIsNone(host._snapshot_poll_owner)
        self.assertFalse(host.pending_poll)
        self.assertTrue(host._refresh_cancel_event.is_set())
        self.assertEqual(host._pending_launch_requests, [])
        self.assertEqual(host.workers, {123})
        self.assertTrue(host._shutdown_pending)
        self.assertEqual(stopped, ["tail", "poll"])


if __name__ == "__main__":
    unittest.main()
