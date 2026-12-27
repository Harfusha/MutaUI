"""Synthetic monitoring range ownership; no actual SQLite, user history or native widgets."""

from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.ui.controllers import monitoring_controller as controller


FIELDS = ("cpu", "memory", "read_rate", "write_rate", "forward_out_rate", "forward_in_rate")


def statistics(hours):
    return {
        "samples": int(hours * 10),
        "fields": {
            field: {key: float(hours) for key in ("latest", "avg", "p95", "max")}
            for field in FIELDS
        },
    }


def graph_rows(hours):
    return [{
        "ts": 1, "cpu": hours, "memory": 1, "read_rate": 1, "write_rate": 1,
        "forward_out_rate": 1, "forward_in_rate": 1, "active_sessions": 1,
        "problem_sessions": 0,
    }]


class FakeLabel:
    def __init__(self):
        self.text = ""
        self.tip = ""

    def setText(self, text):
        self.text = text

    def setToolTip(self, text):
        self.tip = text


class MonitoringHost(controller.MonitoringMixin):
    def __init__(self):
        self.history = SimpleNamespace(path="synthetic-history-a")
        self.page = 6
        self.hours = 1.0
        self.visible = True
        self.pages = SimpleNamespace(currentIndex=lambda: self.page)
        self.monitor_range = SimpleNamespace(currentData=lambda: self.hours)
        self.chart_frozen = False
        self.demo = False
        self.ui_language = "en"
        self.resets = []
        self._chart_monitor_gate = SimpleNamespace(
            ready=lambda _force: True, reset=lambda: self.resets.append(True)
        )
        self._chart_dashboard_gate = SimpleNamespace(ready=lambda _force: True)
        self._chart_query_pending = False
        self._chart_query_requested_scope = None
        self._stats_pending = False
        self._stats_cache_range = None
        self._stats_cache_at = 0
        self.stats_label = FakeLabel()
        self.draws = []
        self.monitor_graphs = {
            name: SimpleNamespace(set_data=lambda rows: self.draws.append(list(rows)))
            for name in ("cpu", "memory", "disk", "traffic", "sessions")
        }
        self.tasks = []
        self.fail_submit = set()

    def isVisible(self):
        return self.visible

    def submit(self, work, on_result, on_error=None, on_done=None):
        kind = "stats" if "statistics_from_file" in work.__code__.co_names else "graph"
        if kind in self.fail_submit:
            raise RuntimeError(f"synthetic {kind} submission failure")
        self.tasks.append(SimpleNamespace(
            kind=kind, work=work, result=on_result, error=on_error, done=on_done, finished=False,
        ))

    def jobs(self, kind, *, pending=False):
        return [
            task for task in self.tasks if task.kind == kind and (not pending or not task.finished)
        ]

    def finish(self, task, *, error=None):
        assert not task.finished
        task.finished = True
        if error is None:
            task.result(task.work())
        else:
            task.error(error)
        task.done()

    def select(self, hours):
        self.hours = hours
        self.refresh_charts(force=True)


class StatsLatestSelectionTest(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.reads = []

        def read_graph(path, *, hours):
            self.reads.append(("graph", path, hours))
            return graph_rows(hours)

        def read_stats(path, *, hours):
            self.reads.append(("stats", path, hours))
            return statistics(hours)

        for patcher in (
            patch.object(controller, "query_metrics_from_file", read_graph),
            patch.object(controller, "statistics_from_file", read_stats),
            patch.object(
                controller, "set_localized_text", lambda widget, text, **_kw: widget.setText(text)
            ),
            patch.object(controller, "translate_text", lambda text, _lang: text),
            patch.object(controller, "time", SimpleNamespace(monotonic=lambda: self.now)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_paused_manual_range_gets_latest_stats_after_graphs_finish_without_extra_graph(self):
        host = MonitoringHost()
        host.refresh_charts()
        host.chart_frozen = True
        host.select(24.0)
        self.assertEqual(len(host.jobs("stats")), 1)
        self.assertIn("Loading statistics", host.stats_label.text)
        host.finish(host.jobs("graph")[0])
        host.finish(host.jobs("graph")[1])
        self.assertEqual(len(host.jobs("stats")), 1)
        host.finish(host.jobs("stats")[0])
        self.assertEqual(len(host.jobs("graph")), 2, "statistics continuation never starts a graph")
        self.assertEqual(len(host.jobs("stats")), 2)
        host.finish(host.jobs("stats")[1])
        self.assertIn("Measured 240 samples", host.stats_label.text)
        self.assertEqual(self.reads, [
            ("graph", "synthetic-history-a", 1.0), ("graph", "synthetic-history-a", 24.0),
            ("stats", "synthetic-history-a", 1.0), ("stats", "synthetic-history-a", 24.0),
        ])
        self.assertTrue(host.chart_frozen)

    def test_stats_finish_first_latest_range_does_not_duplicate_when_graph_catches_up(self):
        host = MonitoringHost()
        host.refresh_charts()
        host.select(2.0)
        host.finish(host.jobs("stats")[0])
        self.assertEqual(len(host.jobs("stats")), 2)
        self.assertEqual(len(host.jobs("graph")), 1)
        host.finish(host.jobs("graph")[0])
        self.assertEqual(len(host.jobs("stats")), 2)
        self.assertEqual(len(host.jobs("graph")), 2)
        host.finish(host.jobs("stats")[1])
        self.assertIn("Measured 20 samples", host.stats_label.text)

    def test_aba_pending_stats_reuses_same_scope_without_intermediate_worker(self):
        host = MonitoringHost()
        host.refresh_charts()
        host.chart_frozen = True
        host.select(12.0)
        host.select(1.0)
        host.finish(host.jobs("stats")[0])
        self.assertEqual(len(host.jobs("stats")), 1)
        self.assertIn("Measured 10 samples", host.stats_label.text)
        self.assertEqual([read for read in self.reads if read[0] == "stats"], [
            ("stats", "synthetic-history-a", 1.0)
        ])

    def test_same_pending_period_and_fresh_cache_do_not_duplicate_stats(self):
        host = MonitoringHost()
        host.refresh_charts()
        host.refresh_charts()
        host.select(1.0)
        self.assertEqual(len(host.jobs("stats")), 1)
        host.finish(host.jobs("stats")[0])
        self.now = 107.0
        host.refresh_charts()
        self.assertEqual(len(host.jobs("stats")), 1)
        self.assertEqual(host._stats_cache_at, 100.0)

    def test_cached_return_repaints_correct_period_without_renewing_freshness(self):
        host = MonitoringHost()
        host.refresh_charts()
        host.finish(host.jobs("stats")[0])
        self.assertIn("Measured 10 samples", host.stats_label.text)
        self.now = 105.0
        host.select(24.0)
        self.assertIn("Loading statistics", host.stats_label.text)
        self.assertEqual(len(host.jobs("stats")), 2)
        self.now = 108.0
        host.select(1.0)
        self.assertIn("Measured 10 samples", host.stats_label.text)
        self.assertEqual(host._stats_cache_at, 100.0)
        host.finish(host.jobs("stats")[1])
        self.assertIn("Measured 10 samples", host.stats_label.text)
        self.assertEqual(len(host.jobs("stats")), 2)
        self.now = 121.0
        host.select(1.0)
        self.assertEqual(len(host.jobs("stats")), 3, "cached repaint must not extend 20s TTL")

    def test_hidden_window_does_not_start_coalesced_graph_or_statistics_read(self):
        host = MonitoringHost()
        host.refresh_charts()
        host.select(24.0)
        host.visible = False
        host.finish(host.jobs("graph")[0])
        host.finish(host.jobs("stats")[0])
        self.assertEqual(len(host.jobs("graph")), 1)
        self.assertEqual(len(host.jobs("stats")), 1)
        host.visible = True
        host.refresh_charts(force=True)
        self.assertEqual(len(host.jobs("graph")), 2)
        self.assertEqual(len(host.jobs("stats")), 2)

    def test_leaving_page_does_not_restart_latest_statistics(self):
        host = MonitoringHost()
        host.refresh_charts()
        host.select(24.0)
        host.page = 1
        host.finish(host.jobs("stats")[0])
        host.finish(host.jobs("graph")[0])
        self.assertEqual(len(host.jobs("stats")), 1)
        self.assertEqual(len(host.jobs("graph")), 1)
        self.assertFalse(host._stats_pending)

    def test_duplicate_old_statistics_callback_cannot_release_new_owner(self):
        host = MonitoringHost()
        host.refresh_charts()
        old = host.jobs("stats")[0]
        host.select(24.0)
        host.finish(old)
        self.assertEqual(len(host.jobs("stats")), 2)
        old.done()
        self.assertTrue(host._stats_pending)
        host.select(24.0)
        self.assertEqual(len(host.jobs("stats")), 2)
        host.finish(host.jobs("stats")[1])
        self.assertIn("Measured 240 samples", host.stats_label.text)

    def test_graph_recovery_reuses_statistics_without_extending_ttl(self):
        host = MonitoringHost()
        host.apply_statistics(statistics(1.0), 1.0)
        host._chart_history_error = (1.0, "synthetic error")
        host.stats_label.setToolTip("old error")
        self.now = 108.0
        host.apply_monitor_chart_data(graph_rows(1.0), 1.0)
        self.assertEqual(host._stats_cache_at, 100.0)
        self.assertIn("Measured 10 samples", host.stats_label.text)
        self.assertEqual(host.stats_label.tip, "")

    def test_history_source_change_same_period_never_accepts_old_stats_or_cache(self):
        host = MonitoringHost()
        host.refresh_charts()
        host.history.path = "synthetic-history-b"
        host.select(1.0)
        host.finish(host.jobs("stats")[0])
        self.assertEqual(len(host.jobs("stats")), 2)
        self.assertIn("Loading statistics", host.stats_label.text)
        host.finish(host.jobs("stats")[1])
        self.assertEqual(host._stats_cache_path, "synthetic-history-b")
        self.assertEqual([read for read in self.reads if read[0] == "stats"], [
            ("stats", "synthetic-history-a", 1.0), ("stats", "synthetic-history-b", 1.0)
        ])
        host.history.path = "synthetic-history-c"
        host.select(1.0)
        self.assertEqual(len(host.jobs("stats")), 3)

    def test_current_failure_visible_no_implicit_retry_and_explicit_refresh_recovers(self):
        host = MonitoringHost()
        host.refresh_charts()
        host.finish(host.jobs("stats")[0], error="synthetic unavailable")
        self.assertIn("Could not load statistics: synthetic unavailable", host.stats_label.text)
        self.assertEqual(len(host.jobs("stats")), 1)
        self.assertFalse(host._stats_pending)
        host.select(1.0)
        self.assertEqual(len(host.jobs("stats")), 2)
        host.finish(host.jobs("stats")[1])
        self.assertIn("Measured 10 samples", host.stats_label.text)

    def test_same_scope_periodic_ticks_do_not_chain_scans_or_bypass_pause(self):
        host = MonitoringHost()
        host.refresh_charts()
        for _ in range(20):
            host.refresh_charts()
        host.chart_frozen = True
        host.finish(host.jobs("graph")[0])
        self.assertEqual(len(host.jobs("graph")), 1)
        self.assertFalse(host._chart_query_pending)
        self.assertEqual(host.resets, [])
        self.assertEqual([read for read in self.reads if read[0] == "graph"], [
            ("graph", "synthetic-history-a", 1.0)
        ])
        host.refresh_charts()
        self.assertEqual(len(host.jobs("graph")), 1)
        host.chart_frozen = False
        host.refresh_charts(force=True)
        self.assertEqual(len(host.jobs("graph")), 2)

    def test_explicit_latest_distinct_range_survives_periodic_tick_and_pause(self):
        host = MonitoringHost()
        host.refresh_charts()
        host.select(24.0)
        host.refresh_charts()  # A periodic tick must not overwrite the explicit intent.
        host.chart_frozen = True
        host.finish(host.jobs("graph")[0])
        self.assertEqual(len(host.jobs("graph")), 2)
        host.finish(host.jobs("graph")[1])
        self.assertEqual([read for read in self.reads if read[0] == "graph"], [
            ("graph", "synthetic-history-a", 1.0), ("graph", "synthetic-history-a", 24.0)
        ])
        self.assertEqual(len(host.draws), 5)
        self.assertTrue(host.chart_frozen)

    def test_aba_graph_reuses_exact_pending_scope_and_rejects_duplicate_terminal(self):
        host = MonitoringHost()
        host.refresh_charts()
        old = host.jobs("graph")[0]
        host.select(12.0)
        host.select(1.0)
        host.finish(old)
        self.assertEqual(len(host.jobs("graph")), 1)
        self.assertEqual(len(host.draws), 5)
        host.select(2.0)
        successor = host.jobs("graph")[1]
        old.result(graph_rows(1.0))
        old.error("obsolete error")
        old.done()
        self.assertTrue(host._chart_query_pending)
        self.assertEqual(len(host.jobs("graph")), 2)
        host.finish(successor)
        self.assertEqual(len(host.draws), 10)

    def test_graph_history_path_change_at_same_range_never_paints_old_source(self):
        host = MonitoringHost()
        host.refresh_charts()
        old = host.jobs("graph")[0]
        host.history.path = "synthetic-history-b"
        host.select(1.0)
        old.error("obsolete database error")
        self.assertNotIn("obsolete", host.stats_label.text)
        host.finish(old)
        self.assertEqual(host.draws, [])
        host.finish(host.jobs("graph")[1])
        self.assertEqual(len(host.draws), 5)
        self.assertEqual([read for read in self.reads if read[0] == "graph"], [
            ("graph", "synthetic-history-a", 1.0), ("graph", "synthetic-history-b", 1.0)
        ])

    def test_periodic_distinct_scope_does_not_restart_when_paused(self):
        host = MonitoringHost()
        host.refresh_charts()
        host.hours = 24.0
        host.refresh_charts()  # No explicit range selection was submitted.
        host.chart_frozen = True
        host.finish(host.jobs("graph")[0])
        self.assertEqual(len(host.jobs("graph")), 1)
        self.assertEqual(host.draws, [])
        self.assertFalse(host._chart_query_pending)

    def test_chart_and_statistics_dispatch_failure_release_only_current_owner(self):
        host = MonitoringHost()
        host.fail_submit = {"graph", "stats"}
        host.refresh_charts()
        self.assertEqual(host.tasks, [])
        self.assertFalse(host._chart_query_pending)
        self.assertFalse(host._stats_pending)
        self.assertIn("synthetic graph submission failure", host.stats_label.text)
        self.assertIn("synthetic stats submission failure", host.stats_label.text)
        host.fail_submit.clear()
        host.select(1.0)
        self.assertEqual(len(host.jobs("graph")), 1)
        self.assertEqual(len(host.jobs("stats")), 1)
        host.finish(host.jobs("graph")[0])
        host.finish(host.jobs("stats")[0])
        self.assertIn("Measured 10 samples", host.stats_label.text)
        self.assertNotIn("submission failure", host.stats_label.text)

    def test_shutdown_does_not_admit_or_apply_chart_work(self):
        host = MonitoringHost()
        host.refresh_charts()
        host._shutdown_pending = True
        host.refresh_charts(force=True)
        host.finish(host.jobs("graph")[0])
        host.finish(host.jobs("stats")[0])
        self.assertEqual(len(host.tasks), 2)
        self.assertEqual(host.draws, [])
        self.assertFalse(host._chart_query_pending)


if __name__ == "__main__":
    unittest.main()
