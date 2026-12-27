"""Initial daemon observation and tray truth; synthetic state, no CLI calls."""

from __future__ import annotations

from types import SimpleNamespace
import unittest

from mutaui.adapters.mutagen_client import Snapshot
from mutaui.services.snapshot_status import compute_daemon_controls
from mutaui.ui.preferences import active_language, set_active_language
from mutaui.ui.tray_status import update_tray_status


class FakeTray:
    def __init__(self):
        self.icon = None
        self.tip = None

    def setIcon(self, icon):
        self.icon = icon

    def setToolTip(self, tip):
        self.tip = tip


class InitialDaemonObservationTest(unittest.TestCase):
    def setUp(self):
        old = active_language()
        self.addCleanup(set_active_language, old)
        set_active_language("en")

    def render(self, snap, states=None):
        tray = FakeTray()
        update_tray_status(tray, lambda status: status, snap, states or {})
        return tray.icon, tray.tip

    def test_configured_initial_scope_is_checking_not_stopped_and_controls_disabled(self):
        snap = Snapshot.unobserved("synthetic-executable")
        self.assertEqual(snap.daemon_state, "checking")
        self.assertEqual((snap.sync_status, snap.forward_status), ("unknown", "unknown"))
        self.assertFalse(snap.daemon)
        self.assertIsNone(snap.sync_observed_at)
        self.assertIsNone(snap.forward_observed_at)
        self.assertIsNone(snap.last_contact_at)
        policy = compute_daemon_controls(snap, demo=False, pending_action=False)
        self.assertFalse(policy.enable_start)
        self.assertFalse(policy.enable_stop)
        self.assertEqual(self.render(snap), ("unknown", "Checking daemon status…"))

    def test_unconfigured_initial_scope_distinct_and_not_confirmed_offline(self):
        snap = Snapshot.unobserved("")
        self.assertEqual(snap.daemon_state, "unconfigured")
        policy = compute_daemon_controls(snap, demo=False, pending_action=False)
        self.assertFalse(policy.enable_start)
        self.assertFalse(policy.enable_stop)
        self.assertEqual(self.render(snap), ("unknown", "●  Mutagen CLI not found"))

    def test_timeout_unavailable_and_missing_authority_not_confirmed_offline(self):
        for snap in (
            Snapshot(binary="synthetic", daemon_state="unavailable", error="timeout"),
            SimpleNamespace(daemon=False, sessions_stale=False),
        ):
            with self.subTest(snap=snap):
                self.assertEqual(self.render(snap), ("unknown", "Connection unverified"))

    def test_confirmed_stopped_remains_offline_and_start_available(self):
        snap = Snapshot(binary="synthetic", daemon_state="stopped")
        self.assertEqual(self.render(snap), ("offline", "Status: Mutagen daemon offline"))
        policy = compute_daemon_controls(snap, demo=False, pending_action=False)
        self.assertTrue(policy.enable_start)
        self.assertFalse(policy.enable_stop)

    def test_existing_running_and_stale_session_projection_remains_distinct(self):
        snap = Snapshot(binary="synthetic", daemon=True, daemon_state="running")
        policy = compute_daemon_controls(snap, demo=False, pending_action=False)
        self.assertFalse(policy.enable_start)
        self.assertTrue(policy.enable_stop)
        self.assertEqual(self.render(snap), ("idle", "Status: no sessions"))
        for state, icon, tip in (
            ("active", "healthy", "Status: sessions active"),
            ("error", "issue", "Status: session needs attention"),
            ("paused", "paused", "Status: session paused"),
            ("busy", "busy", "Status: connecting or scanning"),
        ):
            self.assertEqual(self.render(snap, {("sync", "fixture"): state}), (icon, tip))
        snap.sessions_stale = True
        self.assertEqual(self.render(snap), ("unknown", "Status: session state unknown"))

    def test_existing_constructor_inference_remains_unchanged_for_measured_callers(self):
        self.assertEqual(Snapshot(binary="synthetic", daemon=True).daemon_state, "running")
        self.assertEqual(
            Snapshot(binary="synthetic", error="daemon not running").daemon_state, "stopped"
        )
        self.assertEqual(
            Snapshot(binary="synthetic", error="daemon timed out").daemon_state, "unavailable"
        )
        self.assertEqual(Snapshot(binary="synthetic").daemon_state, "stopped")

    def test_czech_tray_copy_distinguishes_checking_unavailable_stopped_and_unconfigured(self):
        set_active_language("cs")
        for snap, expected in (
            (Snapshot.unobserved("synthetic"), ("unknown", "Kontroluje se stav služby Mutagen…")),
            (Snapshot.unobserved(""), ("unknown", "●  Mutagen CLI nebylo nalezeno")),
            (Snapshot(binary="synthetic", daemon_state="unavailable"),
             ("unknown", "Neověřené připojení")),
            (Snapshot(binary="synthetic", daemon_state="stopped"),
             ("offline", "Stav: démon Mutagenu není dostupný")),
        ):
            with self.subTest(snap=snap):
                self.assertEqual(self.render(snap), expected)


if __name__ == "__main__":
    unittest.main()
