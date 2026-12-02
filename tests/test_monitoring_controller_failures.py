"""Monitoring must keep async failures attached to the period that produced them."""

import csv
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from mutaui.services.monitoring import HistoryStore, Sample
from mutaui.ui.controllers import monitoring_controller
from mutaui.ui.controllers.monitoring_controller import MonitoringMixin


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


class MonitoringHost(MonitoringMixin):
    def __init__(self, history):
        self.history = history
        self.page = 6
        self.hours = 1.0
        self.pages = SimpleNamespace(currentIndex=lambda: self.page)
        self.monitor_range = SimpleNamespace(currentData=lambda: self.hours)
        self.chart_frozen = False
        self.demo = False
        self.isVisible = lambda: True
        self.resets = []
        self._chart_monitor_gate = SimpleNamespace(
            ready=lambda _force: True, reset=lambda: self.resets.append(True)
        )
        self._chart_query_pending = False
        self._chart_query_reschedule = False
        self._stats_pending = False
        self._stats_cache_range = None
        self._stats_cache_at = 0
        self.stats_label = QLabel("Existing statistics")
        self.draws = []
        self.monitor_graphs = {
            name: SimpleNamespace(set_data=lambda values: self.draws.append(list(values)))
            for name in ("cpu", "memory", "disk", "traffic", "sessions")
        }
        self.tasks = []
        self.logs = []
        self.errors = []

    def submit(self, function, on_result, on_error=None, on_done=None):
        self.tasks.append((function, on_result, on_error, on_done))

    def add_log(self, message):
        self.logs.append(message)

    def report_error(self, message):
        self.errors.append(message)


@pytest.mark.parametrize("leaving_page", [False, True])
def test_old_period_errors_do_not_replace_current_statistics(qapp, leaving_page):
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host.refresh_charts()
    assert len(host.tasks) == 2
    if leaving_page:
        host.page = 1
    else:
        host.hours = 24
    host.stats_label.setText("Current period")
    host.stats_label.setToolTip("Current period details")

    for _work, _result, error, done in host.tasks:
        error("old query failed")
        done()

    assert host.stats_label.text() == "Current period"
    assert host.stats_label.toolTip() == "Current period details"
    assert host._stats_pending is False
    assert host._chart_query_pending is False


def test_latest_chart_range_is_coalesced_and_stale_results_are_ignored(qapp):
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host.refresh_charts()
    old_query, old_statistics = host.tasks
    host.hours = 2
    host.refresh_charts()
    host.hours = 24
    host.refresh_charts()
    assert len(host.tasks) == 2

    # These values would fail rendering if an obsolete result reached the current graph.
    old_query[1]([{"obsolete": True}])
    old_statistics[1]({"obsolete": True})
    old_statistics[3]()
    old_query[3]()

    assert host.draws == []
    assert len(host.tasks) == 4
    assert host.resets == [True]
    assert host._chart_query_pending is True
    assert host._stats_pending is True


def test_leaving_monitor_does_not_restart_coalesced_query(qapp):
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host.refresh_charts()
    host.refresh_charts()
    host.page = 1
    for task in tuple(host.tasks):
        task[3]()
    assert len(host.tasks) == 2
    assert host.resets == []
    assert not host._chart_query_pending
    assert not host._stats_pending


def test_current_database_errors_are_visible_and_allow_another_query(qapp):
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host.refresh_charts()
    for _work, _result, error, done in tuple(host.tasks):
        error("database busy")
        done()
    assert "database busy" in host.stats_label.text()
    assert "database busy" in host.stats_label.toolTip()
    assert not host._chart_query_pending
    assert not host._stats_pending
    host.refresh_charts()
    assert len(host.tasks) == 4


def test_closed_memory_history_does_not_escape_refresh(qapp):
    history = HistoryStore()
    host = MonitoringHost(history)
    history.close()
    host.refresh_charts()
    assert host.tasks == []
    assert host.draws == []


def test_memory_export_copies_rows_before_worker_outlives_connection(qapp, tmp_path, monkeypatch):
    target = tmp_path / "metrics.csv"
    history = HistoryStore()
    history.add(Sample(ts=time.time(), cpu=37, active_sessions=None))
    host = MonitoringHost(history)
    monkeypatch.setattr(
        monitoring_controller.QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(target), "CSV"),
    )
    host.export_metrics()
    assert not target.exists()
    history.close()

    work, success, _error, _done = host.tasks[0]
    with ThreadPoolExecutor(max_workers=1) as pool:
        size = pool.submit(work).result(timeout=5)
    success(size)

    with target.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["cpu"] for row in rows] == ["37.0"]
    assert rows[0]["active_sessions"] == ""
    assert len(host.logs) == 1
    assert "exported to CSV" in host.logs[0]
    assert host.errors == []


def test_export_error_reports_failure_without_claiming_success(qapp, tmp_path, monkeypatch):
    target = tmp_path / "metrics.csv"
    target.write_bytes(b"previous export")
    history = HistoryStore()
    host = MonitoringHost(history)
    monkeypatch.setattr(
        monitoring_controller.QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(target), "CSV"),
    )

    def unavailable_volume(*_args):
        raise OSError("volume unavailable")

    monkeypatch.setattr(monitoring_controller, "write_metrics_csv", unavailable_volume)
    try:
        host.export_metrics()
        work, _success, error, _done = host.tasks[0]
        with pytest.raises(OSError, match="volume unavailable") as failure:
            work()
        error(str(failure.value))
        assert target.read_bytes() == b"previous export"
        assert host.logs == []
        assert host.errors == ["CSV export failed: volume unavailable"]
    finally:
        history.close()


def test_cancelled_export_never_reads_or_submits(qapp, monkeypatch):
    host = MonitoringHost(SimpleNamespace())
    monkeypatch.setattr(
        monitoring_controller.QFileDialog, "getSaveFileName", lambda *_args: ("", "CSV")
    )
    host.export_metrics()
    assert host.tasks == []


def test_memory_export_read_error_never_submits(qapp, tmp_path, monkeypatch):
    history = HistoryStore()
    host = MonitoringHost(history)
    target = tmp_path / "metrics.csv"
    monkeypatch.setattr(
        monitoring_controller.QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(target), "CSV"),
    )
    history.close()
    host.export_metrics()
    assert host.tasks == []
    assert not target.exists()
    assert "closed database" in host.errors[0]
