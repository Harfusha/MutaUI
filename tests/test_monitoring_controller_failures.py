"""Monitoring must keep async failures attached to the period that produced them."""

import csv
import os
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from mutaui.services.monitoring import HistoryStore, Sample
from mutaui.ui.controllers import monitoring_controller
from mutaui.ui.controllers.monitoring_controller import MonitoringMixin, _set_monitoring_data_copy
from mutaui.ui.preferences_controller import PreferencesController


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize(
    ("demo", "history_persistent", "english", "czech"),
    [
        (
            True,
            False,
            "Demo graphs use illustrative synthetic data; they are not measurements.",
            "Grafy v demo režimu používají syntetická ilustrační data, nejde o měření.",
        ),
        (
            False,
            True,
            "Data are stored locally for 48 hours. Graphs show actual measurements; "
            "history has a gap while the application is closed.",
            "Data se ukládají místně po dobu 48 hodin. Grafy zobrazují skutečná měření; "
            "po dobu zavření aplikace v historii vznikne mezera.",
        ),
        (
            False,
            False,
            "History storage is unavailable. Measurements are kept only while the application is open.",
            "Úložiště historie není dostupné. Naměřená data zůstanou jen po dobu běhu aplikace.",
        ),
    ],
)
def test_monitoring_data_notice_is_truthful_and_switches_language(
    qapp, demo, history_persistent, english, czech
):
    from PySide6.QtWidgets import QWidget

    from mutaui.ui.page_shell import PAGE_ROUTES

    window = QWidget()
    window.nav = [QLabel() for _ in PAGE_ROUTES]
    window.nav_section_labels = {}
    window.pages = SimpleNamespace(currentIndex=lambda: 0)
    window.page_name = QLabel()
    window.page_caption = QLabel()
    window.snapshot = None
    window.update_endpoint_sessions = lambda _snapshot: None
    notice = QLabel(window)
    summary = QLabel(window)
    csv_button = QPushButton(window)
    _set_monitoring_data_copy(demo, history_persistent, notice, summary, csv_button)
    controller = PreferencesController(window)

    controller.apply_ui_language("en")
    assert notice.text() == english
    assert summary.text() == (
        "Selected Period Summary · Illustrative Data"
        if demo
        else "Selected Period Summary · Actual Measurements"
    )
    assert ("synthetic demo data" in csv_button.toolTip()) == demo
    controller.apply_ui_language("cs")
    assert notice.text() == czech
    assert summary.text() == (
        "Souhrn vybraného období · ilustrační data"
        if demo
        else "Souhrn vybraného období · skutečná měření"
    )
    assert ("syntetická ilustrační data" in csv_button.toolTip()) == demo
    assert not (demo and "48 hours" in notice.text())
    controller.apply_ui_language("en")
    window.close()


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "Mutagen CPU: 95.0 % (limit 90.0 %)",
            "Procesor Mutagen: 95.0 % (mezní hodnota 90.0 %)",
        ),
        (
            "Mutagen RAM: 2048 MB (limit 1024 MB)",
            "Paměť Mutagen: 2048 MB (mezní hodnota 1024 MB)",
        ),
    ],
)
def test_resource_limit_alert_localizes_metric_labels(message, expected):
    assert monitoring_controller._localized_resource_alert(message, "cs") == expected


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
        self._chart_dashboard_gate = SimpleNamespace(ready=lambda _force: True)
        self._chart_query_pending = False
        self._chart_query_requested_scope = None
        self._stats_pending = False
        self._stats_cache_range = None
        self._stats_cache_at = 0
        self.stats_label = QLabel("Existing statistics")
        self.overview_history_warning = QLabel()
        self.overview_history_warning.setTextFormat(Qt.TextFormat.PlainText)
        self.overview_history_warning.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.cpu_chart = SimpleNamespace(set_data=lambda values: list(values))
        self.mem_chart = SimpleNamespace(set_data=lambda values: list(values))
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
    assert getattr(host, "_chart_history_error", None) is None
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


@pytest.mark.parametrize("succeeds", [True, False])
def test_pause_retires_pending_automatic_chart_but_not_statistics(qapp, succeeds):
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host.monitor_live_button = QPushButton()
    chart_results = []
    chart_errors = []
    statistics_results = []
    host.apply_monitor_chart_data = lambda rows, hours: chart_results.append((rows, hours))
    host.show_chart_history_error = lambda error, hours: chart_errors.append((error, hours))
    host.apply_statistics = lambda data, hours: statistics_results.append((data, hours))
    host.refresh_charts()
    chart, statistics = host.tasks
    host.toggle_charts()

    if succeeds:
        chart[1]([{"receipt": "old automatic"}])
    else:
        chart[2]("old automatic error")
    chart[3]()
    statistics[1]({"receipt": "statistics"})
    statistics[3]()
    assert host.chart_frozen
    assert chart_results == []
    assert chart_errors == []
    assert statistics_results == [({"receipt": "statistics"}, 1.0)]
    assert not host._chart_query_pending
    assert len(host.tasks) == 2

    host.toggle_charts()
    assert not host.chart_frozen
    host.tasks[2][1]([{"receipt": "new resumed"}])
    host.tasks[2][3]()
    assert chart_results == [([{"receipt": "new resumed"}], 1.0)]


def test_explicit_same_range_while_paused_adopts_pending_read_once(qapp):
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host.monitor_live_button = QPushButton()
    results = []
    host.apply_monitor_chart_data = lambda rows, hours: results.append((rows, hours))
    host.refresh_charts()
    chart = host.tasks[0]
    host.toggle_charts()
    host.refresh_charts(force=True)
    assert len(host.tasks) == 2
    chart[1]([{"receipt": "explicit"}])
    chart[3]()
    assert results == [([{"receipt": "explicit"}], 1.0)]
    assert not host._chart_query_pending


def test_new_pause_invalidates_previous_explicit_grant(qapp):
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host.monitor_live_button = QPushButton()
    results = []
    host.apply_monitor_chart_data = lambda rows, hours: results.append((rows, hours))
    host.toggle_charts()
    host.refresh_charts(force=True)
    chart = host.tasks[0]
    host.toggle_charts()
    host.toggle_charts()
    chart[1]([{"receipt": "old pause"}])
    chart[3]()
    assert results == []
    assert len(host.tasks) == 2


def test_distinct_explicit_period_hands_off_while_paused(qapp):
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host.monitor_live_button = QPushButton()
    results = []
    host.apply_monitor_chart_data = lambda rows, hours: results.append((rows, hours))
    host.refresh_charts()
    old_chart, old_statistics = host.tasks
    host.toggle_charts()
    host.hours = 2.0
    host.refresh_charts(force=True)
    assert len(host.tasks) == 2
    old_chart[1]([{"receipt": "old range"}])
    old_chart[3]()
    assert len(host.tasks) == 3
    assert results == []
    host.tasks[2][1]([{"receipt": "explicit new range"}])
    host.tasks[2][3]()
    assert results == [([{"receipt": "explicit new range"}], 2.0)]
    assert host.chart_frozen
    assert not host._chart_query_pending
    old_statistics[3]()
    assert len(host.tasks) == 4


def test_current_database_errors_are_visible_and_allow_another_query(qapp):
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host.refresh_charts()
    for _work, _result, error, done in tuple(host.tasks):
        error("database busy")
        done()
    assert "database busy" in host.stats_label.text()
    assert "showing previous data" in host.stats_label.text()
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
    assert "Could not refresh graph history" in host.stats_label.text()
    assert "closed database" in host.stats_label.toolTip()


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", "Could not refresh overview graphs; showing previous data: <b>database busy</b>"),
        (
            "cs",
            "Grafy přehledu se nepodařilo obnovit; zobrazuji předchozí data: <b>database busy</b>",
        ),
    ],
)
def test_overview_history_warning_is_single_localized_and_clears_after_recovery(
    qapp, monkeypatch, language, expected
):
    monkeypatch.setattr(monitoring_controller, "active_language", lambda: language)
    monkeypatch.setattr("mutaui.ui.localization.active_language", lambda: language)

    class RecoveringHistory:
        path = "history.sqlite3"
        fail = True

        def query(self, **_kwargs):
            if self.fail:
                raise sqlite3.OperationalError("<b>database busy</b>")
            return []

    host = MonitoringHost(RecoveringHistory())
    host.page = 0
    host.refresh_charts()
    host.refresh_charts()
    assert host.overview_history_warning.isVisible()
    assert host.overview_history_warning.text() == expected
    assert host.overview_history_warning.textFormat() == Qt.TextFormat.PlainText
    assert host.overview_history_warning.focusPolicy() == Qt.FocusPolicy.TabFocus
    assert (
        QAccessible.queryAccessibleInterface(host.overview_history_warning).text(
            QAccessible.Text.Name
        )
        == expected
    )

    host.history.fail = False
    host.refresh_charts()
    assert not host.overview_history_warning.isVisible()
    assert host.overview_history_warning.text() == ""


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", "Could not refresh graph history; showing previous data: database busy"),
        ("cs", "Historii grafu se nepodařilo obnovit; zobrazuji předchozí data: database busy"),
    ],
)
def test_current_chart_failure_is_visible_in_both_languages(qapp, monkeypatch, language, expected):
    monkeypatch.setattr(monitoring_controller, "active_language", lambda: language)
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host.refresh_charts()

    host.tasks[0][2]("database busy")

    assert host.stats_label.text() == expected
    assert host.stats_label.toolTip() == (
        "Graph history: database busy" if language == "en" else "Historie grafu: database busy"
    )


def test_statistics_keep_only_a_current_chart_warning(qapp):
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host.ui_language = "en"
    stats = {
        "samples": 3,
        "fields": {
            name: {key: 1.0 for key in ("latest", "avg", "p95", "max")}
            for name in (
                "cpu",
                "memory",
                "read_rate",
                "write_rate",
                "forward_out_rate",
                "forward_in_rate",
            )
        },
    }

    host._chart_history_error = (1.0, "database busy")
    host.apply_statistics(stats, 1.0)
    assert "showing previous data: database busy" in host.stats_label.text()

    host._chart_history_error = None
    host.apply_statistics(stats, 1.0)
    assert "showing previous data" not in host.stats_label.text()


def test_successful_chart_refresh_clears_error_and_reuses_current_statistics(qapp):
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host.ui_language = "en"
    stats = {
        "samples": 3,
        "fields": {
            name: {key: 1.0 for key in ("latest", "avg", "p95", "max")}
            for name in (
                "cpu",
                "memory",
                "read_rate",
                "write_rate",
                "forward_out_rate",
                "forward_in_rate",
            )
        },
    }
    host._stats_cache_range = host.hours
    host._last_monitor_stats = stats
    host._chart_history_error = (host.hours, "database busy")
    host.stats_label.setToolTip("Graph history: database busy")

    host.apply_monitor_chart_data(
        [
            {
                "ts": 1,
                "cpu": 1,
                "memory": 1,
                "read_rate": 1,
                "write_rate": 1,
                "forward_out_rate": 1,
                "forward_in_rate": 1,
                "active_sessions": 1,
                "problem_sessions": 0,
            }
        ],
        host.hours,
    )

    assert host._chart_history_error is None
    assert host.stats_label.toolTip() == ""
    assert "showing previous data" not in host.stats_label.text()


def test_successful_new_period_clears_old_chart_error(qapp):
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host.hours = 2.0
    host._chart_history_error = (1.0, "old period failed")
    host.stats_label.setToolTip("Graph history: old period failed")
    row = {
        "ts": 1,
        "cpu": 1,
        "memory": 1,
        "read_rate": 1,
        "write_rate": 1,
        "forward_out_rate": 1,
        "forward_in_rate": 1,
        "active_sessions": 1,
        "problem_sessions": 0,
    }

    host.apply_monitor_chart_data([row], 2.0)

    assert host._chart_history_error is None
    assert host.stats_label.toolTip() == ""


def test_sync_statistics_failure_does_not_mark_successful_chart_as_failed(qapp):
    class StatisticsFailureHistory:
        path = ":memory:"

        def query(self, **_kwargs):
            return [
                {
                    "ts": 1,
                    "cpu": 1,
                    "memory": 1,
                    "read_rate": 1,
                    "write_rate": 1,
                    "forward_out_rate": 1,
                    "forward_in_rate": 1,
                    "active_sessions": 1,
                    "problem_sessions": 0,
                }
            ]

        def statistics(self, **_kwargs):
            raise sqlite3.OperationalError("statistics unavailable")

    host = MonitoringHost(StatisticsFailureHistory())

    host.refresh_charts()

    assert len(host.draws) == 5
    assert "Could not load statistics: statistics unavailable" in host.stats_label.text()
    assert "Could not refresh graph history" not in host.stats_label.text()
    assert host.stats_label.toolTip() == ""
    assert getattr(host, "_chart_history_error", None) is None


def test_refresh_keeps_chart_warning_visible_while_statistics_load(qapp, monkeypatch):
    monkeypatch.setattr(monitoring_controller, "active_language", lambda: "en")
    host = MonitoringHost(SimpleNamespace(path="history.sqlite3"))
    host._chart_history_error = (1.0, "database busy")
    host.stats_label.setToolTip("Graph history: database busy")

    host.refresh_charts()

    assert "Loading statistics for the selected period…" in host.stats_label.text()
    assert "showing previous data: database busy" in host.stats_label.text()
    assert host.stats_label.toolTip() == "Graph history: database busy"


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

    def unavailable_volume(*_args, **_kwargs):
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


@pytest.mark.parametrize(
    ("demo", "expected_name"),
    [(True, "mutagen-demo-metrics.csv"), (False, "mutagen-metrics.csv")],
)
def test_export_suggests_mode_specific_name_without_writing(qapp, monkeypatch, demo, expected_name):
    host = MonitoringHost(SimpleNamespace())
    host.demo = demo
    dialog_args = []
    monkeypatch.setattr(
        monitoring_controller.QFileDialog,
        "getSaveFileName",
        lambda *args: dialog_args.extend(args) or ("", "CSV"),
    )

    host.export_metrics()

    assert dialog_args[2] == expected_name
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


@pytest.mark.parametrize("route", ["csv", "png"])
def test_monitoring_export_rejects_managed_target_before_read_or_render(
    qapp, tmp_path, monkeypatch, route,
):
    from mutaui.ui import text_export

    settings = tmp_path / "settings.json"
    settings.write_bytes(b"synthetic managed state")
    monkeypatch.setattr(text_export, "settings_path", lambda: settings)
    monkeypatch.setattr(text_export, "active_language", lambda: "en")
    monkeypatch.setattr(monitoring_controller, "active_language", lambda: "en")
    monkeypatch.setattr(
        monitoring_controller.QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(settings), route),
    )

    def unexpected(*_args, **_kwargs):
        pytest.fail("Protected destination must stop before reading or rendering")

    host = MonitoringHost(SimpleNamespace(path=":memory:", retention_hours=48, csv_rows=unexpected))
    host.pages = SimpleNamespace(widget=unexpected)
    if route == "csv":
        host.export_metrics()
    else:
        host.export_monitor_png()
    assert settings.read_bytes() == b"synthetic managed state"
    assert host.tasks == [] and host.logs == []
    assert len(host.errors) == 1 and "managed data" in host.errors[0]


@pytest.mark.parametrize("when", ["before_worker", "during_write"])
def test_monitoring_csv_rechecks_managed_alias_before_publication(
    qapp, tmp_path, monkeypatch, when,
):
    from mutaui.ui import text_export

    settings, target = tmp_path / "settings.json", tmp_path / "metrics.csv"
    settings.write_bytes(b"synthetic managed state")
    probe = tmp_path / "capability-check"
    try:
        os.link(settings, probe)
    except OSError:
        pytest.skip("Filesystem does not provide hardlinks")
    probe.unlink()
    monkeypatch.setattr(text_export, "settings_path", lambda: settings)
    monkeypatch.setattr(text_export, "active_language", lambda: "en")
    monkeypatch.setattr(
        monitoring_controller.QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(target), "CSV"),
    )
    host = MonitoringHost(SimpleNamespace(
        path=":memory:", retention_hours=48, csv_rows=lambda **_kwargs: [(1000, 1)],
    ))
    host.export_metrics()
    assert len(host.tasks) == 1 and not target.exists()
    work, _success, error, _done = host.tasks[0]
    if when == "before_worker":
        os.link(settings, target)
    else:
        original = monitoring_controller.write_metrics_csv

        def rebound_write(path, rows, *, before_publish):
            def rebound_rows():
                yield from rows
                os.link(settings, target)
            return original(path, rebound_rows(), before_publish=before_publish)

        monkeypatch.setattr(monitoring_controller, "write_metrics_csv", rebound_write)

    with pytest.raises(ValueError, match="managed data") as failure:
        work()
    error(str(failure.value))
    assert settings.read_bytes() == target.read_bytes() == b"synthetic managed state"
    assert host.logs == [] and len(host.errors) == 1
    assert sorted(item.name for item in tmp_path.iterdir()) == ["metrics.csv", "settings.json"]


def test_monitoring_png_atomic_success_and_rebind_refusal(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QWidget
    from mutaui.ui import text_export

    settings, target = tmp_path / "settings.json", tmp_path / "metrics.png"
    settings.write_bytes(b"synthetic managed state")
    monkeypatch.setattr(text_export, "settings_path", lambda: settings)
    monkeypatch.setattr(text_export, "active_language", lambda: "en")
    monkeypatch.setattr(monitoring_controller, "active_language", lambda: "en")
    monkeypatch.setattr(
        monitoring_controller.QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(target), "PNG"),
    )
    host = MonitoringHost(SimpleNamespace(path=":memory:"))
    body = QWidget()
    body.resize(16, 16)
    host.pages = SimpleNamespace(widget=lambda _index: SimpleNamespace(widget=lambda: body))
    host.export_monitor_png()
    assert target.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert host.logs == ["Monitoring saved as PNG"] and host.errors == []
    target.unlink()

    probe = tmp_path / "capability-check"
    try:
        os.link(settings, probe)
    except OSError:
        pytest.skip("Filesystem does not provide hardlinks")
    probe.unlink()

    def rebound_save(_image, output, _format):
        assert output.write(b"synthetic encoded image") == len(b"synthetic encoded image")
        os.link(settings, target)
        return True

    monkeypatch.setattr(monitoring_controller.QPixmap, "save", rebound_save)
    host.export_monitor_png()
    assert settings.read_bytes() == target.read_bytes() == b"synthetic managed state"
    assert host.logs == ["Monitoring saved as PNG"]
    assert len(host.errors) == 1 and "managed data" in host.errors[0]
