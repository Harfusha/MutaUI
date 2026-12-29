"""System monitoring and metrics mixin for MainWindow."""

from __future__ import annotations

import math
import sqlite3
import time
from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSystemTrayIcon,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from mutaui.adapters.mutagen_client import human_bytes
from mutaui.services.alert_engine import observed_metric
from mutaui.services.health_network_monitor import (
    attach_health_network_monitor,
    health_network_changed,
)
from mutaui.services.health_tracker import (
    HealthPolicy,
    health_policy_from_settings,
)
from mutaui.services.monitoring import (
    Sample,
    export_metrics_csv_from_file,
    query_metrics_from_file,
    statistics_from_file,
    write_metrics_csv,
)
from mutaui.services.quiet_hours import quiet_hours_active
from mutaui.ui.formatters import (
    application_load_text,
    field_format,
    format_process_cpu as _format_process_cpu,
    format_process_memory as _format_process_memory,
)
from mutaui.ui.localization import (
    set_localized_accessible_name,
    set_localized_text,
    set_localized_tooltip,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.text_export import review_export_destination, write_png_export
from mutaui.ui.theme_constants import BG, BLUE, RED, TEAL
from mutaui.ui.widgets.basic import add_localized_item, button, card, label, localized_label
from mutaui.ui.widgets.flow_layout import FlowLayout
from mutaui.ui.widgets.graph import Graph


class _ProcessNumberItem(QTableWidgetItem):
    """Sort a displayed metric by its unrounded native numeric value."""

    def __lt__(self, other: QTableWidgetItem) -> bool:
        left = self.data(Qt.ItemDataRole.UserRole)
        right = other.data(Qt.ItemDataRole.UserRole)
        left_known = isinstance(left, (int, float))
        right_known = isinstance(right, (int, float))
        if left_known and right_known:
            return left < right
        if left_known != right_known:
            return left_known
        return super().__lt__(other)


def _format_process_io_rate(value: float | int | None) -> str:
    return human_bytes(value) + "/s" if value is not None else "—"


def _localized_resource_alert(message: str, language: str) -> str:
    test_prefix = "Test resource limit notification"
    if message.startswith(test_prefix):
        return translate_text(test_prefix, language) + message[len(test_prefix) :]
    for prefix in ("Mutagen CPU:", "Mutagen RAM:"):
        if message.startswith(prefix):
            message = translate_text(prefix, language) + message[len(prefix) :]
            break
    head, separator, tail = message.partition(" (limit ")
    if separator:
        return f"{head} ({translate_text('limit', language)} {tail}"
    return message


def _set_monitoring_data_copy(
    demo: bool, history_persistent: bool, notice: Any, summary: Any, csv_button: Any
) -> None:
    if demo:
        notice_text = "Demo graphs use illustrative synthetic data; they are not measurements."
        notice_czech = "Grafy v demo režimu používají syntetická ilustrační data, nejde o měření."
    elif history_persistent:
        notice_text = (
            "Data are stored locally for 48 hours. Graphs show actual measurements; "
            "history has a gap while the application is closed."
        )
        notice_czech = (
            "Data se ukládají místně po dobu 48 hodin. Grafy zobrazují skutečná měření; "
            "po dobu zavření aplikace v historii vznikne mezera."
        )
    else:
        notice_text = "History storage is unavailable. Measurements are kept only while the application is open."
        notice_czech = (
            "Úložiště historie není dostupné. Naměřená data zůstanou jen po dobu běhu aplikace."
        )
    set_localized_text(
        notice,
        notice_text,
        czech=notice_czech,
    )
    set_localized_text(
        summary,
        "Selected Period Summary · Illustrative Data"
        if demo
        else "Selected Period Summary · Actual Measurements",
        czech=(
            "Souhrn vybraného období · ilustrační data"
            if demo
            else "Souhrn vybraného období · skutečná měření"
        ),
    )
    tooltip = (
        "Exports illustrative synthetic demo data to a CSV file for analysis in another tool"
        if demo
        else "Exports measured data to a CSV file for analysis in another tool"
    )
    czech_tooltip = (
        "Exportuje syntetická ilustrační data z demo režimu do CSV pro analýzu v jiném nástroji"
        if demo
        else "Exportuje naměřená data do CSV pro analýzu v jiném nástroji"
    )
    csv_button.setProperty("mutauiSourceTooltip", tooltip)
    csv_button.setProperty("mutauiCzechTooltip", czech_tooltip)
    csv_button.setToolTip(czech_tooltip if active_language() == "cs" else tooltip)


def _update_history_footer_tooltip(
    window: Any, text: str | None, *, localized: bool = False
) -> None:
    footer = window.footer
    current = footer.toolTip()
    source = footer.property("mutauiSourceTooltip")
    czech = footer.property("mutauiCzechTooltip")
    rejected_source = "History record was not accepted"
    owned_localized = (
        source == rejected_source
        and czech == translate_text(rejected_source, "cs")
        and current in ("", source, czech)
    )
    error_source = footer.property("mutauiHistoryFooterTooltip")
    owned_error = current and error_source == current
    if text is None:
        if owned_localized or owned_error:
            footer.setToolTip("")
            if owned_localized:
                footer.setProperty("mutauiSourceTooltip", None)
                footer.setProperty("mutauiCzechTooltip", None)
            if owned_error:
                footer.setProperty("mutauiHistoryFooterTooltip", None)
        elif error_source:
            footer.setProperty("mutauiHistoryFooterTooltip", None)
        return
    if (current and not (owned_localized or owned_error)) or (
        not current and (source or czech or error_source) and not (owned_localized or owned_error)
    ):
        if error_source and not owned_error:
            footer.setProperty("mutauiHistoryFooterTooltip", None)
        return
    if owned_localized:
        footer.setProperty("mutauiSourceTooltip", None)
        footer.setProperty("mutauiCzechTooltip", None)
    if localized:
        footer.setProperty("mutauiHistoryFooterTooltip", None)
        set_localized_tooltip(footer, text)
    else:
        footer.setToolTip(text)
        footer.setProperty("mutauiHistoryFooterTooltip", text)


class MonitoringMixin:
    _stats_cache_range: float | None = None

    def refresh_resources(self: Any) -> None:
        if getattr(self, "_shutdown_pending", False):
            return
        if self.demo:
            self.apply_resource_metrics(
                {
                    "cpu": 4.8,
                    "memory": 126_877_696,
                    "processes": 2,
                    "read_rate": 80_000,
                    "write_rate": 160_000,
                    "gui_cpu": 0.4,
                    "gui_memory": 124_000_000,
                }
            )
            return
        if self._resource_pending:
            return
        owner = object()
        self._resource_refresh_owner = owner
        self._resource_pending = True

        def is_current() -> bool:
            return (
                isValid(self)
                and self._resource_refresh_owner is owner
                and not getattr(self, "_shutdown_pending", False)
            )

        def result(data: dict[str, Any]) -> None:
            if not is_current():
                return
            previous = getattr(self, "_resource_error_tooltip", None)
            if previous is not None and self.footer.toolTip() == previous:
                self.footer.setToolTip("")
            self._resource_error_tooltip = None
            self.apply_resource_metrics(data)

        def error(message: str) -> None:
            if not is_current():
                return
            tooltip = translate_text("Process monitoring: {message}", active_language()).format(
                message=message
            )
            self._resource_error_tooltip = tooltip
            self.footer.setToolTip(tooltip)
            # Failure is not a measurement. Revoke current resource observations and
            # break unverified alert holds, but do not record or consume history input.
            self.apply_resource_metrics(
                dict.fromkeys((
                    "cpu", "memory", "processes", "read_rate", "write_rate",
                    "gui_cpu", "gui_memory",
                )),
                record_sample=False,
            )

        def finish() -> None:
            if self._resource_refresh_owner is owner:
                self._resource_refresh_owner = None
                self._resource_pending = False

        try:
            self.submit(self.sampler.sample_detailed, result, on_error=error, on_done=finish)
        except Exception as exc:
            try:
                error(str(exc))
            finally:
                finish()

    def apply_resource_metrics(
        self: Any, data: dict[str, Any], *, record_sample: bool = True
    ) -> None:
        # Runs in the GUI thread; psutil enumeration itself happens in QThreadPool.
        self.last_metrics = data
        cpu, ram, count = data["cpu"], data["memory"], data["processes"]
        resource_alert_incidents = getattr(self, "_resource_alert_incidents", {})
        if not isinstance(resource_alert_incidents, dict):
            resource_alert_incidents = {}
        resource_alert_delivered = getattr(self, "_resource_alert_delivered", set())
        if not isinstance(resource_alert_delivered, set):
            resource_alert_delivered = set()
        if not self.demo:
            for alert in self.alert_engine.evaluate(
                cpu,
                ram,
                enabled_cpu=bool(self.conf.get("cpu_alert_on", False)),
                enabled_ram=bool(self.conf.get("ram_alert_on", False)),
                cpu_limit=float(self.conf.get("cpu_alert_limit", 90)),
                ram_limit_mb=float(self.conf.get("ram_alert_limit", 1024)),
                hold_seconds=float(self.conf.get("alert_hold", 20)),
            ):
                resource_alert_incidents[alert.key] = alert.message
                self.add_log("WARNING: " + alert.message)
                resource_alert_delivered.discard(alert.key)
            fired = getattr(self.alert_engine, "fired", None)
            if fired is not None:
                resource_alert_incidents = {
                    key: message
                    for key, message in resource_alert_incidents.items()
                    if key in fired
                }
            # Keep banner/log evidence independent of whether the tray may
            # deliver it now. An incident that recovers before delivery is
            # discarded; an active incident is delivered at most once.
            resource_alert_delivered.intersection_update(resource_alert_incidents)
            observed_metrics = {
                "cpu": observed_metric(cpu) is not None,
                "ram": observed_metric(ram) is not None,
            }
            pending_notifications = [
                (key, message)
                for key, message in resource_alert_incidents.items()
                if key not in resource_alert_delivered and observed_metrics.get(key, False)
            ]
            if (
                pending_notifications
                and self.conf.get("alerts", True)
                and self.tray.isVisible()
                and not quiet_hours_active(
                    datetime.now(),
                    enabled=bool(self.conf.get("quiet_hours_enabled", False)),
                    start=str(self.conf.get("quiet_hours_start", "22:00")),
                    end=str(self.conf.get("quiet_hours_end", "07:00")),
                )
            ):
                for key, message in pending_notifications:
                    display_message = _localized_resource_alert(
                        message, getattr(self, "ui_language", active_language())
                    )
                    self._last_notification_session_keys = ()
                    self.tray.showMessage(
                        translate_text("Mutagen Control — Limit", active_language()),
                        display_message,
                        QSystemTrayIcon.MessageIcon.Warning,
                        7000,
                    )
                    resource_alert_delivered.add(key)
        else:
            resource_alert_incidents.clear()
            resource_alert_delivered.clear()
        self._resource_alert_incidents = resource_alert_incidents
        self._resource_alert_delivered = resource_alert_delivered
        active_alerts = [
            resource_alert_incidents[key]
            for key in ("cpu", "ram")
            if key in resource_alert_incidents
        ]
        self._active_resource_alert_messages = active_alerts
        self._test_resource_alert_active = False
        self.active_resource_alert = "; ".join(active_alerts) if active_alerts else None
        MonitoringMixin.refresh_resource_alert_label(self)
        if hasattr(self, "writer_status") and self.recorder is None:
            set_localized_text(
                self.writer_status,
                "History: demo mode" if self.demo else "History: memory only",
            )
        if hasattr(self, "gui_usage_label"):
            self.gui_usage_label.setText(application_load_text(data, self.ui_language))
        if hasattr(self, "snapshot"):
            self.snapshot.cpu, self.snapshot.memory, self.snapshot.processes = cpu, ram, count
            self.snapshot.resource_observed_at = (
                datetime.now().astimezone()
                if any(value is not None for value in (cpu, ram, count)) else None
            )
        if not hasattr(self, "session_counts"):
            return
        # State changes only on CLI polls, not on each CPU sample.
        active, problems = self.session_counts
        if record_sample:
            forward_rates = (
                self.traffic_rates if self.demo or self._traffic_sample_pending else (None, None)
            )
            self._traffic_sample_pending = False
            cli_launch_count = (
                self.client.total_cli_launches()
                if hasattr(self.client, "total_cli_launches")
                else self.client.cli_launch_count
            )
            sample = Sample(
                ts=time.time(),
                cpu=cpu,
                memory=ram,
                read_rate=data["read_rate"],
                write_rate=data["write_rate"],
                forward_out_rate=forward_rates[0],
                forward_in_rate=forward_rates[1],
                processes=count,
                active_sessions=active,
                problem_sessions=problems,
                tray_idle_seconds=self.tray_idle_seconds(),
                cli_launches=max(0, cli_launch_count - self._last_recorded_cli_launch_count),
            )
            recorded = False
            if self.recorder is not None:
                recorded = self.recorder.add(sample)
                if hasattr(self, "writer_status"):
                    lost = self.recorder.dropped + self.recorder.failed
                    if not recorded:
                        key = (
                            "History: last record not accepted; {count} reported drops or failures"
                            if lost
                            else "History: last record not accepted"
                        )
                        self.writer_status.setText(
                            translate_text(key, active_language()).format(count=lost)
                            if lost
                            else translate_text(key, active_language())
                        )
                        self.writer_status.setToolTip(self.recorder.last_error)
                    elif self.recorder.last_error:
                        set_localized_text(self.writer_status, "History: write error")
                        self.writer_status.setToolTip(self.recorder.last_error)
                    elif lost:
                        self.writer_status.setText(
                            translate_text(
                                "History: {count} records reported dropped or failed", active_language()
                            ).format(count=lost)
                        )
                        self.writer_status.setToolTip("")
                    else:
                        set_localized_text(self.writer_status, "History: saving continuously")
                        self.writer_status.setToolTip("")
                if not recorded:
                    _update_history_footer_tooltip(
                        self, "History record was not accepted", localized=True
                    )
                elif self.recorder.last_error:
                    _update_history_footer_tooltip(self, "History: " + self.recorder.last_error)
                else:
                    _update_history_footer_tooltip(self, None)
            else:
                try:
                    self.history.add(sample)
                    recorded = True
                except sqlite3.Error as exc:
                    self.footer.setToolTip(str(exc))
            if recorded:
                self._last_recorded_cli_launch_count = cli_launch_count
                self.commit_tray_idle_sample()
        self.cpu_value.setText(_format_process_cpu(cpu))
        self.mem_value.setText(_format_process_memory(ram))
        if hasattr(self, "monitor_labels"):
            outbound_rate, inbound_rate = self.traffic_rates
            self.monitor_labels["cpu"].setText(_format_process_cpu(cpu))
            self.monitor_labels["memory"].setText(_format_process_memory(ram))
            self.monitor_labels["disk"].setText(
                f"↓ {_format_process_io_rate(data['read_rate'])} · "
                f"↑ {_format_process_io_rate(data['write_rate'])}"
            )
            self.monitor_labels["traffic"].setText(
                f"{translate_text('outbound', self.ui_language)} "
                f"{human_bytes(outbound_rate) if outbound_rate is not None else '—'}/s · "
                f"{translate_text('inbound', self.ui_language)} "
                f"{human_bytes(inbound_rate) if inbound_rate is not None else '—'}/s"
            )
            self.monitor_labels["sessions"].setText(
                f"{active if active is not None else '—'} {translate_text('active', self.ui_language)} · "
                f"{problems if problems is not None else '—'} {translate_text('issues', self.ui_language)}"
            )
        if hasattr(self, "process_table") and self.pages.currentIndex() == 6:
            detail = (
                [
                    {
                        "pid": 1840,
                        "name": "mutagen.exe",
                        "cpu": 3.7,
                        "memory": 100_000_000,
                        "read_rate": 50_000,
                        "write_rate": 100_000,
                    },
                    {
                        "pid": 2480,
                        "name": "mutagen-agent.exe",
                        "cpu": 1.1,
                        "memory": 26_877_696,
                        "read_rate": 30_000,
                        "write_rate": 60_000,
                    },
                ]
                if self.demo
                else (self.sampler.last_processes if record_sample else [])
            )
            self.fill_processes(detail)
        if record_sample:
            self.refresh_charts()

    def fill_processes(self: Any, processes: list[dict[str, Any]]) -> None:
        table = self.process_table
        selected_rows = table.selectionModel().selectedRows(0)
        selected_item = table.item(selected_rows[0].row(), 0) if selected_rows else None
        selected_pid = (
            selected_item.data(Qt.ItemDataRole.UserRole) if selected_item is not None else None
        )
        table.setSortingEnabled(False)
        table.setUpdatesEnabled(False)
        try:
            table.setRowCount(len(processes))
            for idx, proc in enumerate(processes):
                cells = [
                    str(proc["pid"]),
                    proc["name"],
                    _format_process_cpu(proc["cpu"]),
                    _format_process_memory(proc["memory"]),
                    _format_process_io_rate(proc["read_rate"]),
                    _format_process_io_rate(proc["write_rate"]),
                ]
                sort_values = (
                    proc["pid"],
                    None,
                    proc["cpu"],
                    proc["memory"],
                    proc["read_rate"],
                    proc["write_rate"],
                )
                for col, (cell, sort_value) in enumerate(zip(cells, sort_values, strict=True)):
                    numeric = col in (0, 2, 3, 4, 5)
                    item = table.item(idx, col)
                    if item is None:
                        item = (
                            _ProcessNumberItem(str(cell))
                            if numeric
                            else QTableWidgetItem(str(cell))
                        )
                        table.setItem(idx, col, item)
                        if numeric:
                            item.setTextAlignment(
                                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                            )
                    elif item.text() != str(cell):
                        item.setText(str(cell))
                    if numeric and item.data(Qt.ItemDataRole.UserRole) != sort_value:
                        item.setData(Qt.ItemDataRole.UserRole, sort_value)
            table.setSortingEnabled(True)
            if selected_pid is not None:
                # The reused row items may now represent other PIDs after sorting.
                for row in range(table.rowCount()):
                    item = table.item(row, 0)
                    if item.data(Qt.ItemDataRole.UserRole) == selected_pid:
                        if not item.isSelected():
                            table.selectRow(row)
                        break
                else:
                    table.clearSelection()
        finally:
            table.setUpdatesEnabled(True)
        self.fit_table_to_rows(table)

    def refresh_charts(self: Any, *_args: object, force: bool = False) -> None:
        if getattr(self, "_shutdown_pending", False) or (self.chart_frozen and not force):
            return
        page_index = self.pages.currentIndex()
        if page_index not in (0, 6):
            return  # No SQLite reads or paints for invisible chart pages.
        if not self.isVisible() and not force:
            return
        gate = self._chart_dashboard_gate if page_index == 0 else self._chart_monitor_gate
        if not gate.ready(force):
            return
        try:
            if page_index == 0:
                recent = self.history.query(hours=5 / 60, max_points=320)
                self.cpu_chart.set_data((r["ts"], r["cpu"], None) for r in recent)
                self.mem_chart.set_data((r["ts"], r["memory"], None) for r in recent)
                if hasattr(self, "overview_history_warning"):
                    self.overview_history_warning.clear()
                    self.overview_history_warning.hide()
                return
            if not hasattr(self, "monitor_graphs"):
                return
            hours = float(self.monitor_range.currentData())
            if self.demo or self.history.path == ":memory:":
                self.apply_monitor_chart_data(self.history.query(hours=hours), hours)
            elif not self._chart_query_pending:
                path = self.history.path
                scope = (path, hours)
                owner = object()
                self._chart_query_pending = True
                self._chart_query_token = owner
                self._chart_query_pending_scope = scope
                self._chart_query_requested_scope = None
                # A force requested during this pause may show the explicitly
                # chosen range. A live read that was already running may not.
                self._chart_query_paused_generation = (
                    getattr(self, "_chart_pause_generation", 0)
                    if force and self.chart_frozen
                    else None
                )

                def current_chart_scope() -> bool:
                    return (
                        getattr(self, "_chart_query_token", None) is owner
                        and not getattr(self, "_shutdown_pending", False)
                        and self.pages.currentIndex() == 6
                        and (self.history.path, float(self.monitor_range.currentData())) == scope
                        and (
                            not self.chart_frozen
                            or self._chart_query_paused_generation
                            == getattr(self, "_chart_pause_generation", 0)
                        )
                    )

                def finished_query(*, allow_handoff: bool = True) -> None:
                    if getattr(self, "_chart_query_token", None) is not owner:
                        return
                    latest = self._chart_query_requested_scope
                    self._chart_query_pending = False
                    self._chart_query_token = None
                    self._chart_query_pending_scope = None
                    self._chart_query_requested_scope = None
                    self._chart_query_paused_generation = None
                    if (
                        allow_handoff
                        and latest is not None
                        and self.pages.currentIndex() == 6
                        and self.isVisible()
                        and not getattr(self, "_shutdown_pending", False)
                        and (self.history.path, float(self.monitor_range.currentData())) == latest[0]
                        and (not self.chart_frozen or latest[1])
                    ):
                        self._chart_monitor_gate.reset()
                        self.refresh_charts(force=True)

                def query_succeeded(rows: list[dict[str, Any]]) -> None:
                    if current_chart_scope():
                        self.apply_monitor_chart_data(rows, hours)

                def query_failed(error: str) -> None:
                    if current_chart_scope():
                        self.show_chart_history_error(error, hours)

                try:
                    self.submit(
                        lambda: query_metrics_from_file(path, hours=hours),
                        query_succeeded,
                        query_failed,
                        on_done=finished_query,
                    )
                except Exception as exc:
                    try:
                        query_failed(str(exc))
                    finally:
                        finished_query(allow_handoff=False)
            else:
                scope = (self.history.path, hours)
                if self._chart_query_pending_scope == scope:
                    # Repeated periodic ticks (and A -> B -> A) can use the
                    # pending read. Do not restart a slow full history scan.
                    # An explicit same-range operation while paused can adopt
                    # this read, but only for the current pause generation.
                    if force and self.chart_frozen:
                        self._chart_query_paused_generation = getattr(
                            self, "_chart_pause_generation", 0
                        )
                    self._chart_query_requested_scope = None
                else:
                    previous = self._chart_query_requested_scope
                    explicitly_requested = force or (
                        previous is not None and previous[0] == scope and previous[1]
                    )
                    self._chart_query_requested_scope = (scope, explicitly_requested)
            # Statistics have their own one-flight latest-selection lifecycle.
            # A range requested during a slow P95/max read must still complete
            # while live charts are paused, without launching another graph query.
            def request_statistics(selected_hours: float) -> None:
                path = self.history.path
                scope = (path, selected_hours)
                display_scope = getattr(
                    self, "_stats_display_scope", (path, self._stats_cache_range)
                )

                def show_loading() -> None:
                    self._stats_display_scope = scope
                    warning_en = self.chart_history_warning(selected_hours, "en")
                    warning_cs = self.chart_history_warning(selected_hours, "cs")
                    set_localized_text(
                        self.stats_label,
                        "Loading statistics for the selected period…"
                        + (f"\n{warning_en}" if warning_en else ""),
                        czech="Načítám statistiky za vybrané období…"
                        + (f"\n{warning_cs}" if warning_cs else ""),
                    )

                if (
                    self._stats_cache_range == selected_hours
                    and getattr(self, "_stats_cache_path", path) == path
                    and time.monotonic() - self._stats_cache_at < 20
                ):
                    self._stats_requested_scope = None
                    if display_scope != scope and hasattr(self, "_last_monitor_stats"):
                        self.apply_statistics(
                            self._last_monitor_stats, selected_hours, observed=False
                        )
                    return
                if self._stats_pending:
                    previous_request = getattr(self, "_stats_requested_scope", None)
                    self._stats_requested_scope = (
                        None if getattr(self, "_stats_pending_scope", None) == scope else scope
                    )
                    if display_scope != scope or (
                        self._stats_requested_scope is not None
                        and previous_request != self._stats_requested_scope
                    ):
                        show_loading()
                    return
                if self.demo or path == ":memory:":
                    try:
                        stats = self.history.statistics(hours=selected_hours)
                    except sqlite3.Error as exc:
                        self.show_statistics_error(exc, selected_hours)
                    else:
                        self.apply_statistics(stats, selected_hours)
                    return

                owner = object()
                self._stats_pending = True
                self._stats_pending_token = owner
                self._stats_pending_scope = scope
                self._stats_requested_scope = None

                def current_scope() -> bool:
                    return (
                        getattr(self, "_stats_pending_token", None) is owner
                        and not getattr(self, "_shutdown_pending", False)
                        and self.pages.currentIndex() == 6
                        and (self.history.path, float(self.monitor_range.currentData())) == scope
                    )

                def statistics_succeeded(data: dict[str, Any]) -> None:
                    if current_scope():
                        self.apply_statistics(data, selected_hours)

                def statistics_failed(error: str) -> None:
                    if current_scope():
                        self.show_statistics_error(error, selected_hours)

                def statistics_finished(*, allow_handoff: bool = True) -> None:
                    if getattr(self, "_stats_pending_token", None) is not owner:
                        return
                    latest = getattr(self, "_stats_requested_scope", None)
                    self._stats_pending = False
                    self._stats_pending_token = None
                    self._stats_pending_scope = None
                    self._stats_requested_scope = None
                    if (
                        allow_handoff
                        and latest is not None
                        and self.pages.currentIndex() == 6
                        and self.isVisible()
                        and not getattr(self, "_shutdown_pending", False)
                        and (self.history.path, float(self.monitor_range.currentData())) == latest
                    ):
                        request_statistics(latest[1])

                try:
                    show_loading()
                    self.submit(
                        lambda: statistics_from_file(path, hours=selected_hours),
                        statistics_succeeded,
                        statistics_failed,
                        on_done=statistics_finished,
                    )
                except Exception as exc:
                    try:
                        statistics_failed(str(exc))
                    finally:
                        statistics_finished(allow_handoff=False)

            request_statistics(hours)
        except sqlite3.Error as exc:
            if page_index == 0 and hasattr(self, "overview_history_warning"):
                message = str(exc)[:150]
                set_localized_text(
                    self.overview_history_warning,
                    f"Could not refresh overview graphs; showing previous data: {message}",
                    czech=f"Grafy přehledu se nepodařilo obnovit; zobrazuji předchozí data: {message}",
                )
                self.overview_history_warning.show()
            elif page_index == 6 and hasattr(self, "stats_label"):
                self.show_chart_history_error(exc, hours)

    def apply_monitor_chart_data(self: Any, rows: list[dict[str, Any]], hours: float) -> None:
        if self.pages.currentIndex() != 6 or float(self.monitor_range.currentData()) != hours:
            return  # Ignore asynchronous results for a previously selected range.
        mapping = {
            "cpu": ("cpu", None),
            "memory": ("memory", None),
            "disk": ("read_rate", "write_rate"),
            "traffic": ("forward_out_rate", "forward_in_rate"),
            "sessions": ("active_sessions", "problem_sessions"),
        }
        for name, (left, right) in mapping.items():
            self.monitor_graphs[name].set_data(
                (row["ts"], row[left], row[right] if right else None) for row in rows
            )
        chart_error = getattr(self, "_chart_history_error", None)
        if chart_error is not None:
            self._chart_history_error = None
            self.stats_label.setToolTip("")
            if getattr(self, "_stats_cache_range", None) == hours:
                self.apply_statistics(self._last_monitor_stats, hours, observed=False)

    def chart_history_warning(self: Any, hours: float, language: str) -> str:
        chart_error = getattr(self, "_chart_history_error", None)
        if chart_error is None or chart_error[0] != hours:
            return ""
        return str(
            translate_text(
                "Could not refresh graph history; showing previous data: {error}", language
            ).format(error=chart_error[1])
        )

    def show_statistics_error(self: Any, error: object, hours: float) -> None:
        if self.pages.currentIndex() != 6 or float(self.monitor_range.currentData()) != hours:
            return
        message = str(error)[:140]
        self._stats_display_scope = (self.history.path, hours)
        warning_en = self.chart_history_warning(hours, "en")
        warning_cs = self.chart_history_warning(hours, "cs")
        set_localized_text(
            self.stats_label,
            f"Could not load statistics: {message}" + (f"\n{warning_en}" if warning_en else ""),
            czech="Statistiky se nepodařilo načíst: "
            + message
            + (f"\n{warning_cs}" if warning_cs else ""),
        )

    def show_chart_history_error(self: Any, error: object, hours: float) -> None:
        message = str(error)[:150]
        self._chart_history_error = (hours, message)
        self.stats_label.setToolTip(
            translate_text("Graph history: {error}", active_language()).format(error=message)
        )
        self.stats_label.setText(
            translate_text(
                "Could not refresh graph history; showing previous data: {error}",
                active_language(),
            ).format(error=message)
        )

    def apply_statistics(
        self: Any, stats: dict[str, Any], hours: float, *, observed: bool = True
    ) -> None:
        if self.pages.currentIndex() != 6 or float(self.monitor_range.currentData()) != hours:
            return  # Ignore an outdated result from another selected interval.
        path = self.history.path
        if not observed and getattr(self, "_stats_cache_path", path) != path:
            return  # Never re-render a cache for a different history source.
        if observed:
            self._stats_cache_at = time.monotonic()
            self._stats_cache_range = hours
            self._stats_cache_path = path
            self._last_monitor_stats = stats
        self._stats_display_scope = (path, hours)

        def fmt(field: str, unit: str) -> str:
            values = stats["fields"][field]
            localized_unit = translate_text(unit, self.ui_language)
            return (
                f"{localized_unit}: {translate_text('current', self.ui_language)} "
                f"{field_format(field, values['latest'])}  ·  "
                f"{translate_text('average', self.ui_language)} "
                f"{field_format(field, values['avg'])}  ·  "
                f"P95 {field_format(field, values['p95'])}  ·  "
                f"{translate_text('maximum', self.ui_language)} "
                f"{field_format(field, values['max'])}"
            )

        warning = self.chart_history_warning(hours, self.ui_language)
        self.stats_label.setText(
            translate_text(
                "Measured {samples} samples; missing periods are not interpolated.",
                self.ui_language,
            ).format(samples=stats["samples"])
            + "\n"
            + fmt("cpu", "CPU")
            + "\n"
            + fmt("memory", "RAM")
            + "\n"
            + fmt("read_rate", "Disk Read")
            + "\n"
            + fmt("write_rate", "Disk Write")
            + "\n"
            + fmt("forward_out_rate", "Forward out")
            + "\n"
            + fmt("forward_in_rate", "Forward Inbound")
            + (f"\n{warning}" if warning else "")
        )

    def monitoring_page(self: Any) -> QScrollArea:
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        page.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setMaximumWidth(1800)
        body.setObjectName("scrollbody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 3, 3, 18)
        layout.setSpacing(15)
        links = FlowLayout()
        layout.addLayout(links)
        control, cl = card()
        heading = FlowLayout()
        cl.addWidget(label("Time range and exports", size=19, bold=True))
        heading.addWidget(label("Show:", muted=True))
        self.monitor_range = QComboBox()
        set_localized_accessible_name(self.monitor_range, "Monitoring period")
        for title, hours in [
            ("5 minutes", 5 / 60),
            ("30 minutes", 0.5),
            ("2 hours", 2),
            ("12 hours", 12),
            ("24 hours", 24),
            ("48 hours", 48),
        ]:
            add_localized_item(self.monitor_range, title, hours)
        self.monitor_range.setCurrentIndex(1)
        self.monitor_range.currentIndexChanged.connect(
            lambda _=None: self.refresh_charts(force=True)
        )
        heading.addWidget(self.monitor_range)
        self.monitor_live_button = button("Pause live charts", self.toggle_charts)
        set_localized_tooltip(
            self.monitor_live_button, "Stops automatic graph updates for easier viewing"
        )
        heading.addWidget(self.monitor_live_button)
        png_btn = button("Save PNG", self.export_monitor_png)
        set_localized_tooltip(png_btn, "Saves the currently displayed graphs as a PNG image")
        heading.addWidget(png_btn)
        csv_btn = button("Export CSV", self.export_metrics, kind="primary")
        heading.addWidget(csv_btn)
        cl.addLayout(heading)
        self.monitoring_data_notice = label("", muted=True, size=11)
        self.monitoring_summary_title = label("", size=15, bold=True)
        _set_monitoring_data_copy(
            self.demo,
            self.recorder is not None,
            self.monitoring_data_notice,
            self.monitoring_summary_title,
            csv_btn,
        )
        cl.addWidget(self.monitoring_data_notice)
        self.gui_usage_label = label(
            "Application load: waiting for measurements", muted=True, size=11
        )
        self.gui_usage_label.setWordWrap(True)
        cl.addWidget(self.gui_usage_label)
        layout.addWidget(control)
        stats_panel, stats_layout = card()
        stats_layout.addWidget(self.monitoring_summary_title)
        self.stats_label = localized_label("Waiting for data…")
        self.stats_label.setTextFormat(Qt.TextFormat.PlainText)
        self.stats_label.setWordWrap(True)
        self.stats_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        stats_layout.addWidget(self.stats_label)
        self.monitor_graphs = {}
        self.monitor_labels = {}
        chart_specs = [
            ("cpu", "CPU", "Local Mutagen process usage (may exceed 100%)", BLUE, None, "percent"),
            ("memory", "RAM", "Resident memory of local processes", TEAL, None, "memory"),
            (
                "disk",
                "Process Disk I/O",
                "Read (blue) · write (green); values depend on the operating system",
                BLUE,
                TEAL,
                "bytes_s",
            ),
            (
                "traffic",
                "Forwarded Data",
                "Outbound (blue) · inbound (green); based on cumulative forward-session counters",
                BLUE,
                TEAL,
                "bytes_s",
            ),
            ("sessions", "Session Status", "Active (green) · issues (red)", TEAL, RED, "number"),
        ]
        for index in range(0, len(chart_specs), 2):
            line = QHBoxLayout()
            line.setSpacing(14)
            for key, title, subtitle, color, secondary, unit in chart_specs[index : index + 2]:
                panel, content = card()
                title_label = label(title, size=15, bold=True)
                val = label("—", size=12 if key in {"disk", "traffic"} else 16, bold=True)
                val.setWordWrap(True)
                self.monitor_labels[key] = val
                if key in {"disk", "traffic"}:
                    content.addWidget(title_label)
                    content.addWidget(val)
                else:
                    top = FlowLayout()
                    top.addWidget(title_label)
                    top.addWidget(val)
                    content.addLayout(top)
                detail = label(subtitle, muted=True, size=10)
                detail.setWordWrap(True)
                content.addWidget(detail)
                graph = Graph(color, panel, unit=unit, secondary=secondary)
                graph.set_accessible_name(title, description=subtitle)
                graph.setMinimumHeight(178)
                content.addWidget(graph)
                self.monitor_graphs[key] = graph
                line.addWidget(panel, 1)
            if len(chart_specs[index : index + 2]) == 1:
                line.addStretch(1)
            layout.addLayout(line)
        process_card, process_l = card()
        process_l.addWidget(label("Individual Local Mutagen Processes", size=16, bold=True))
        process_l.addWidget(
            label("Usage is measured per process, not per sync session.", muted=True)
        )
        self.process_table = self.make_table(
            ["PID", "PROCESS", "CPU", "RAM", "READ", "WRITE"], height=180, stretch_columns=(1,)
        )
        self.process_table.setMinimumHeight(0)
        self.process_table.setMaximumHeight(16777215)
        process_l.addWidget(self.process_table)
        layout.addWidget(stats_panel)
        layout.addWidget(process_card)
        for title, section in (
            ("Live charts", control),
            ("Period summary", stats_panel),
            ("Local processes", process_card),
        ):
            links.addWidget(
                button(
                    title,
                    lambda _checked=False, target=section: page.verticalScrollBar().setValue(
                        target.y() - 8
                    ),
                    kind="quiet",
                )
            )
        layout.addStretch()
        page.setWidget(body)
        return page

    def toggle_charts(self: Any) -> None:
        self.chart_frozen = not self.chart_frozen
        if self.chart_frozen:
            self._chart_pause_generation = getattr(self, "_chart_pause_generation", 0) + 1
        set_localized_text(
            self.monitor_live_button,
            "Resume live charts" if self.chart_frozen else "Pause live charts",
        )
        if not self.chart_frozen:
            self.refresh_charts(force=True)

    def refresh_resource_alert_label(self: Any) -> None:
        if not hasattr(self, "alert_runtime_label") or not isValid(self.alert_runtime_label):
            return
        language = getattr(self, "ui_language", active_language())
        if getattr(self, "_test_resource_alert_active", False):
            messages = getattr(self, "_active_resource_alert_messages", ())
            localized = [_localized_resource_alert(message, language) for message in messages]
            self.alert_runtime_label.setText("⚠️ " + "; ".join(localized))
            return
        metrics = getattr(self, "last_metrics", None)
        if not isinstance(metrics, dict):
            return
        messages = getattr(self, "_active_resource_alert_messages", ())
        localized = [
            translate_text("At trigger: {message}", language).format(
                message=_localized_resource_alert(message, language)
            )
            for message in messages
        ]
        prefix = f"⚠️ {'; '.join(localized)}  ·  " if localized else ""
        cpu, ram, count = metrics["cpu"], metrics["memory"], metrics["processes"]
        count_text = translate_text("Processes: {count}", language).format(
            count=count if count is not None else "—"
        )
        self.alert_runtime_label.setText(
            f"{prefix}CPU: {_format_process_cpu(cpu)}  ·  RAM: {_format_process_memory(ram)}  ·  "
            f"{count_text}"
        )

    def send_test_alert(self: Any) -> tuple[bool, str]:
        """Request a test notification without replacing live resource observations."""
        test_msg = "Test resource limit notification (CPU: 95%, RAM: 2.1 GB)"
        self.add_log("TEST ALERT: " + test_msg)

        def outcome(requested: bool, english: str, czech: str) -> tuple[bool, str]:
            result = getattr(self, "alert_test_result", None)
            if result is not None:
                set_localized_text(result, english, czech=czech)
            return requested, english

        if not bool(self.conf.get("alerts", True)):
            return outcome(
                False,
                "Test logged in Action History only "
                "(desktop notifications disabled in saved settings).",
                "Test zaznamenán pouze v Historii akcí "
                "(oznámení jsou v uloženém nastavení vypnuta).",
            )
        if quiet_hours_active(
            datetime.now(),
            enabled=bool(self.conf.get("quiet_hours_enabled", False)),
            start=str(self.conf.get("quiet_hours_start", "22:00")),
            end=str(self.conf.get("quiet_hours_end", "07:00")),
        ):
            return outcome(
                False,
                "Test logged in Action History only (quiet hours active).",
                "Test zaznamenán pouze v Historii akcí (probíhají klidové hodiny).",
            )
        tray = getattr(self, "tray", None)
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return outcome(
                    False,
                    "Test logged in Action History only (system tray unavailable).",
                    "Test zaznamenán pouze v Historii akcí (systémová oblast je nedostupná).",
                )
            if not QSystemTrayIcon.supportsMessages():
                return outcome(
                    False,
                    "Test logged in Action History only (desktop notifications unsupported).",
                    "Test zaznamenán pouze v Historii akcí (oznámení nejsou podporována).",
                )
            if tray is None or not tray.isVisible():
                return outcome(
                    False,
                    "Test logged in Action History only (tray icon hidden).",
                    "Test zaznamenán pouze v Historii akcí (ikona v systémové oblasti je skrytá).",
                )
            display_message = _localized_resource_alert(
                test_msg, getattr(self, "ui_language", active_language())
            )
            tray.showMessage(
                translate_text("Mutagen Control — Limit (Test)", active_language()),
                display_message,
                QSystemTrayIcon.MessageIcon.Warning,
                5000,
            )
        except RuntimeError:
            return outcome(
                False,
                "Test logged in Action History only (notification request failed).",
                "Test zaznamenán pouze v Historii akcí (požadavek na oznámení selhal).",
            )
        # Qt submits a request, but the OS may suppress the actual display.
        return outcome(
            True,
            "Test notification requested; check your desktop. Test logged in Action History.",
            "Testovací oznámení vyžádáno; zkontrolujte plochu. Test zaznamenán v Historii akcí.",
        )

    def export_monitor_png(self: Any) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            translate_text("Save Current Graphs to PNG", active_language()),
            "mutagen-monitoring.png",
            translate_text("PNG (*.png)", active_language()),
        )
        if not path:
            return
        try:
            reviewed = review_export_destination(path, history_path=self.history.path)
            # Render full scroll-area contents, including all five off-screen cards.
            scroll = self.pages.widget(6)
            body = scroll.widget()
            image = QPixmap(body.size())
            image.fill(QColor(BG))
            body.render(image)
            write_png_export(reviewed, image)
        except (OSError, ValueError) as exc:
            self.report_error(translate_text(str(exc), active_language()))
            return
        self.add_log("Monitoring saved as PNG")

    def export_metrics(self: Any) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            translate_text("Export Monitoring", active_language()),
            "mutagen-demo-metrics.csv" if self.demo else "mutagen-metrics.csv",
            translate_text("CSV (*.csv)", active_language()),
        )
        if not path:
            return
        hours = float(self.monitor_range.currentData())
        source = self.history.path
        retention_hours = self.history.retention_hours
        # A memory database cannot be reopened in a worker. Copy its rows while
        # on the owning thread, then keep file I/O in the export task.
        try:
            reviewed = review_export_destination(path, history_path=source)
            rows = self.history.csv_rows(hours=hours) if source == ":memory:" else None
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.report_error(
                translate_text("CSV export failed: {error}", active_language()).format(error=exc)
            )
            return

        target = reviewed.target

        def do_export() -> int:
            reviewed.recheck()
            if rows is not None:
                write_metrics_csv(target, rows, before_publish=reviewed.recheck)
            else:
                export_metrics_csv_from_file(
                    source, target, hours, retention_hours, before_publish=reviewed.recheck,
                )
            return target.stat().st_size

        def on_success(size: int) -> None:
            self.add_log(
                f"Monitoring history ({hours:.1f}h, {human_bytes(size)}) exported to CSV: {target.name}"
            )

        def on_error(err: str) -> None:
            self.report_error(
                translate_text("CSV export failed: {error}", active_language()).format(error=err)
            )

        self.submit(do_export, on_success, on_error=on_error)

    def seed_demo_history(self: Any) -> None:
        """Populate illustrative graphs offline (only in explicitly marked demo mode)."""
        now = time.time()
        for i in range(125):
            phase = i / 5.0
            spike = 33 if i % 43 in range(12, 17) else 0
            cpu = max(0.0, 6 + 5 * math.sin(phase) + spike)
            memory = int((112 + i * 0.22 + 7 * math.sin(phase / 2)) * 1024**2)
            sample = Sample(
                ts=now - (124 - i) * 14,
                cpu=cpu,
                memory=memory,
                read_rate=32000 + 60000 * abs(math.sin(phase)),
                write_rate=54000 + 85000 * abs(math.cos(phase / 1.3)),
                forward_out_rate=18000 + 65000 * abs(math.cos(phase / 1.8)),
                forward_in_rate=65000 + 100000 * abs(math.sin(phase / 2)),
                processes=2,
                active_sessions=2,
                problem_sessions=0,
            )
            self.history.add(sample)

    def health_policy_from_settings(self: Any) -> HealthPolicy:
        return health_policy_from_settings(self.conf)

    def _attach_health_network_monitor(self: Any) -> None:
        information, reachability = attach_health_network_monitor(self._health_network_changed)
        self._health_network_information = information
        self._health_network_reachability = reachability

    def _health_network_changed(self: Any, reachability: object) -> None:
        health_network_changed(self, reachability)
