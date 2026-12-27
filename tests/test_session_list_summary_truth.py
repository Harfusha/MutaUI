"""Read-only session summary projection with synthetic observations only."""

from __future__ import annotations

from types import SimpleNamespace
import unittest

from mutaui.services.snapshot_status import (
    compute_overview_scope,
    format_session_list_summaries,
    format_side_status,
)


def czech_plural(count, forms):
    return forms[0] if count == 1 else forms[1] if 2 <= count <= 4 else forms[2]


def snapshot(sync_status, forward_status, sync=(), forward=(), *, daemon=True):
    return SimpleNamespace(
        binary="synthetic-cli", daemon=daemon,
        daemon_state="running" if daemon else "unavailable",
        sessions_stale=(sync_status != "fresh" or forward_status != "fresh"),
        sync_status=sync_status, forward_status=forward_status,
        sync=list(sync), forward=list(forward),
        sync_observed_at=None, forward_observed_at=None,
    )


class SessionListSummariesTest(unittest.TestCase):
    def setUp(self):
        self.classified = []

    def classify(self, row, kind):
        self.classified.append((row.get("identifier"), kind))
        return row.get("state", "active"), ""

    def render(self, snap, *, demo=False):
        scope = compute_overview_scope(
            snap, self.classify, retry_seconds=5, duration_ms=0, refreshed_time="00:00:00"
        )
        self.classified.clear()
        labels = format_session_list_summaries(
            snap, scope, self.classify, czech_plural=czech_plural, demo=demo
        )
        sidebar = format_side_status(snap, czech_plural=czech_plural)[1]
        return (*labels, sidebar)

    def test_confirmed_empty_lists_keep_existing_fresh_exact_labels(self):
        sync, forward, dashboard, side = self.render(snapshot("fresh", "fresh"))
        self.assertEqual(sync.en, "0 sync sessions • 0 paused · Current")
        self.assertEqual(sync.cs, "0 synchronizací · 0 pozastaveno · Aktuální")
        self.assertEqual(forward.en, "0 forwarding sessions · Current")
        self.assertEqual(dashboard.en, "No forwarding sessions · Current")
        self.assertEqual(dashboard.cs, "Žádná přesměrování · Aktuální")
        self.assertEqual(side.en, "0 syncs · 0 port forwards")
        self.assertEqual(self.classified, [])

    def test_fresh_nonempty_preserves_existing_exact_count_and_activity(self):
        sync, forward, dashboard, side = self.render(snapshot(
            "fresh", "fresh",
            sync=({"identifier": "s1", "paused": True}, {"identifier": "s2"}),
            forward=(
                {"identifier": "f1", "state": "active", "openConnections": 3},
                {"identifier": "f2", "state": "idle", "openConnections": 0},
            ),
        ))
        self.assertEqual(sync.en, "2 sync sessions • 1 paused · Current")
        self.assertEqual(forward.en, "2 forwarding sessions · Current")
        self.assertEqual(dashboard.en, "2 total · 1 active · 1 with open connections · Current")
        self.assertEqual(dashboard.cs, "2 celkem · 1 aktivní · 1 s otevřeným spojením · Aktuální")
        self.assertEqual(side.en, "2 syncs · 2 port forwards")
        self.assertEqual(self.classified, [("f1", "forward"), ("f2", "forward")])

    def test_unknown_and_unavailable_never_show_zero_or_unverified_rows(self):
        for state in ("unknown", "unavailable"):
            with self.subTest(state=state):
                sync, forward, dashboard, side = self.render(snapshot(
                    state, state, sync=({"identifier": "unverified-s"},),
                    forward=({"identifier": "unverified-f", "openConnections": 9},),
                ))
                expected = "Unavailable" if state == "unavailable" else "Unverified"
                self.assertEqual(sync.en, f"Sync sessions · {expected}")
                self.assertEqual(forward.en, f"Forwarding sessions · {expected}")
                self.assertEqual(dashboard, forward)
                self.assertTrue(sync.cs.startswith("Seznam synchronizací"))
                self.assertTrue(forward.cs.startswith("Seznam přesměrování"))
                self.assertIn(f"Sync: {expected.lower()}", side.en)
                self.assertIn(f"Forwarding: {expected.lower()}", side.en)
                self.assertEqual(self.classified, [])

    def test_mixed_fresh_and_unavailable_keep_only_confirmed_kind_count(self):
        sync, forward, dashboard, side = self.render(snapshot(
            "fresh", "unavailable", sync=({"identifier": "s", "paused": True},)
        ))
        self.assertEqual(sync.en, "1 sync session • 1 paused · Current")
        self.assertEqual(forward.en, "Forwarding sessions · Unavailable")
        self.assertEqual(dashboard, forward)
        self.assertEqual(side.en, "1 sync · Forwarding: unavailable (partial)")
        self.assertNotIn("0", side.cs)

    def test_incomplete_empty_is_observed_subset_not_verified_empty(self):
        sync, forward, dashboard, side = self.render(snapshot("incomplete", "incomplete"))
        self.assertEqual(sync.en, "Observed: 0 sync sessions • 0 paused · Incomplete")
        self.assertEqual(forward.en, "Observed: 0 forwarding sessions · Incomplete")
        self.assertEqual(dashboard, forward)
        self.assertIn("Zjištěno: 0", dashboard.cs)
        self.assertEqual(side.en, "Observed: 0 syncs · Observed: 0 port forwards (partial)")

    def test_incomplete_nonempty_is_observed_count_not_total(self):
        sync, forward, dashboard, side = self.render(snapshot(
            "incomplete", "incomplete", sync=({"identifier": "s"},),
            forward=({"identifier": "f1", "state": "busy", "openConnections": 1},),
        ))
        self.assertEqual(sync.en, "Observed: 1 sync session • 0 paused · Incomplete")
        self.assertEqual(forward.en, "Observed: 1 forwarding session · Incomplete")
        self.assertEqual(dashboard.en, "Observed: 1 · 1 active · 1 with open connections · Incomplete")
        self.assertNotIn("total", dashboard.en)
        self.assertIn("Zjištěno: 1", dashboard.cs)
        self.assertEqual(self.classified, [("f1", "forward")])

    def test_stale_zero_is_last_known_not_current_empty(self):
        sync, forward, dashboard, side = self.render(snapshot("stale", "stale"))
        self.assertEqual(sync.en, "0 sync sessions • 0 paused · Last known")
        self.assertEqual(forward.en, "0 forwarding sessions · Last known")
        self.assertEqual(dashboard, forward)
        self.assertEqual(side.en, "Last known: 0 syncs · Last known: 0 port forwards (partial)")
        self.assertIn("Poslední stav", side.cs)

    def test_stale_nonzero_counts_remain_labeled_last_known(self):
        sync, forward, dashboard, side = self.render(snapshot(
            "stale", "stale",
            sync=({"identifier": "s", "paused": True},),
            forward=({"identifier": "f", "state": "active", "openConnections": 1},),
        ))
        self.assertEqual(sync.en, "1 sync session • 1 paused · Last known")
        self.assertEqual(forward.en, "1 forwarding session · Last known")
        self.assertEqual(dashboard.en, "1 total · 1 active · 1 with open connections · Last known")
        self.assertIn("Last known: 1 port forward", side.en)

    def test_demo_counts_remain_explicit_simulated_even_if_status_not_observed(self):
        sync, forward, dashboard, _ = self.render(snapshot(
            "unknown", "unknown", sync=({"identifier": "demo"},), daemon=False
        ), demo=True)
        self.assertEqual(sync.en, "1 sync session • 0 paused · Simulated data")
        self.assertEqual(forward.en, "0 forwarding sessions · Simulated data")
        self.assertEqual(dashboard.en, "No forwarding sessions · Simulated data")
        self.assertEqual(dashboard.cs, "Žádná přesměrování · Simulovaná data")

    def test_legacy_fixture_without_per_kind_fields_uses_existing_daemon_fallback(self):
        snap = snapshot("fresh", "fresh")
        del snap.sync_status
        del snap.forward_status
        sync, forward, dashboard, side = self.render(snap)
        self.assertEqual(sync.en, "0 sync sessions • 0 paused · Current")
        self.assertEqual(dashboard.en, "No forwarding sessions · Current")
        self.assertEqual(side.en, "0 syncs · 0 port forwards")


if __name__ == "__main__":
    unittest.main()
