"""Tray shows a current confirmed issue without pretending all lists are fresh."""
from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.adapters.mutagen_client import classify
from mutaui.services.session_notification_gate import SessionNotificationGate
from mutaui.services.tray_status import worst_tray_status
from mutaui.ui import session_alerts
from mutaui.ui.preferences import active_language, set_active_language
from mutaui.ui.tray_status import update_tray_status


class FakeTray:
    def __init__(self) -> None:
        self.icon = None
        self.tip = ""
        self.messages = []

    def setIcon(self, icon):
        self.icon = icon

    def setToolTip(self, text):
        self.tip = text

    def isVisible(self):
        return True

    def showMessage(self, *args):
        self.messages.append(args)


def snapshot(sync=(), forward=(), *, sync_status="fresh", forward_status="fresh",
             daemon=True, daemon_state="running"):
    return SimpleNamespace(
        binary="synthetic-cli", sync=list(sync), forward=list(forward), daemon=daemon, daemon_state=daemon_state,
        sync_status=sync_status, forward_status=forward_status,
        sessions_stale=sync_status != "fresh" or forward_status != "fresh",
    )


def sync_row(identifier, *, failed=False):
    return {"identifier": identifier, "name": identifier, "status": "watching",
            **({"conflicts": [{"path": "synthetic"}]} if failed else {})}


def forward_row(identifier, *, failed=False):
    return {"identifier": identifier, "name": identifier, "status": "forwarding",
            **({"lastError": "synthetic failure"} if failed else {})}


class TrayPartialObservationTests(unittest.TestCase):
    def setUp(self):
        self.original_language = active_language()
        set_active_language("en")
        self.addCleanup(set_active_language, self.original_language)
        self.tray = FakeTray()
        self.rows = []
        self.logs = []
        self.now = 0.0
        self.window = SimpleNamespace(
            client=SimpleNamespace(binary="synthetic-cli"),
            previous_daemon=True, previous_states=None, conf={"alerts": True, "session_prefs": {}},
            tray=self.tray, session_notification_gate=SessionNotificationGate(),
            add_log=self.logs.append, update_tray_status=self.update_tray,
        )

    def update_tray(self, receipt, states):
        self.rows.append(dict(states))
        update_tray_status(self.tray, lambda status: status, receipt, states)

    def observe(self, receipt):
        with patch.object(session_alerts.time, "monotonic", lambda: self.now):
            session_alerts.check_alerts(
                self.window, receipt, classify_session=classify,
                quiet_hours=lambda *_args, **_kwargs: False,
            )

    def test_confirmed_forward_error_with_stale_sync_is_red_and_explicitly_partial(self):
        self.observe(snapshot(sync=[sync_row("old", failed=True)]))
        self.now = 1
        self.observe(snapshot(sync=[sync_row("old", failed=True)], sync_status="stale",
                              forward=[forward_row("live", failed=True)]))
        self.assertEqual(self.rows[-1], {("forward", "live"): "error"})
        self.assertEqual(self.window.previous_states[("sync", "old")], "error")
        self.assertEqual(self.tray.icon, "issue")
        self.assertEqual(self.tray.tip,
                         "Status: confirmed session issue; remaining session data unverified")
        self.assertEqual(self.tray.messages, [])
        self.now = 11
        self.observe(snapshot(sync=[sync_row("old", failed=True)], sync_status="stale",
                              forward=[forward_row("live", failed=True)]))
        self.assertEqual(len(self.tray.messages), 1)
        self.assertIn("live", self.tray.messages[0][1])
        self.assertNotIn("old", self.tray.messages[0][1])
        self.assertEqual(self.window._last_notification_session_keys, (("forward", "live"),))
        self.assertIs(self.window._last_notification_scope[0], self.window.client)
        self.assertEqual(self.window._last_notification_scope[1], "synthetic-cli")

    def test_stale_historical_error_is_not_a_current_red_issue(self):
        self.observe(snapshot(sync=[sync_row("old", failed=True)]))
        self.assertEqual(self.tray.icon, "issue")
        self.observe(snapshot(sync=[sync_row("old", failed=True)], sync_status="stale",
                              forward=[forward_row("live")]))
        self.assertEqual(self.rows[-1], {("forward", "live"): "active"})
        self.assertEqual(self.window.previous_states[("sync", "old")], "error")
        self.assertEqual((self.tray.icon, self.tray.tip), ("unknown", "Status: session state unknown"))

    def test_incomplete_group_observed_error_is_current_but_absent_prior_error_is_not(self):
        self.observe(snapshot(sync=[sync_row("old", failed=True)]))
        self.observe(snapshot(sync=[sync_row("live", failed=True)], sync_status="incomplete"))
        self.assertEqual(self.rows[-1], {("sync", "live"): "error"})
        self.assertEqual(self.tray.icon, "issue")
        self.observe(snapshot(sync=[], sync_status="incomplete"))
        self.assertEqual(self.rows[-1], {})
        self.assertEqual(self.tray.icon, "unknown")
        self.assertEqual(self.window.previous_states[("sync", "old")], "error")
        self.assertEqual(self.window.previous_states[("sync", "live")], "error")

    def test_partial_healthy_and_empty_are_unknown_and_full_receipts_keep_previous_meaning(self):
        for receipt, expected in (
            (snapshot(sync=[sync_row("active")], forward_status="unavailable"), "unknown"),
            (snapshot(sync_status="incomplete"), "unknown"),
            (snapshot(sync=[sync_row("active")]), "healthy"),
            (snapshot(), "idle"),
            (snapshot(sync=[sync_row("bad", failed=True)]), "issue"),
            (snapshot(daemon=False, daemon_state="unavailable"), "unknown"),
            (snapshot(daemon=False, daemon_state="stopped"), "offline"),
        ):
            with self.subTest(expected=expected):
                self.observe(receipt)
                self.assertEqual(self.tray.icon, expected)
                if expected == "issue":
                    self.assertEqual(self.tray.tip, "Status: session needs attention")

    def test_partial_confirmed_attention_has_czech_tooltip(self):
        set_active_language("cs")
        self.observe(snapshot(sync=[sync_row("live", failed=True)], forward_status="stale"))
        self.assertEqual(self.tray.icon, "issue")
        self.assertEqual(self.tray.tip, "Stav: potvrzený problém relace; část údajů není ověřena")

    def test_reducer_prioritizes_only_confirmed_current_error_in_partial_data(self):
        for states, expected in (
            (["error", "active"], "issue"), (["conflicted"], "issue"),
            (["active"], "unknown"), (["idle"], "unknown"),
            (["paused"], "unknown"), (["busy"], "unknown"), ([], "unknown"),
        ):
            self.assertEqual(worst_tray_status(
                daemon_online=True, sessions_stale=True, states=iter(states),
            ), expected)
        self.assertEqual(worst_tray_status(
            daemon_online=False, sessions_stale=True, states=["error"],
        ), "offline")


if __name__ == "__main__":
    unittest.main()
