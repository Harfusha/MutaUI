"""Actual resource sampler, alert and UI source on synthetic processes/history only."""

from __future__ import annotations

import ast
import math
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal
from unittest.mock import patch

from mutaui.services import alert_engine
from mutaui.services.monitoring import HistoryStore, Sample

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "src/mutaui/adapters/mutagen_client.py"
MONITOR = ROOT / "src/mutaui/ui/controllers/monitoring_controller.py"
FORMATTERS = ROOT / "src/mutaui/ui/formatters.py"
DIAGNOSTICS = ROOT / "src/mutaui/ui/controllers/diagnostics_controller.py"


def _nodes(path, names):
    return [
        n for n in ast.parse(path.read_text(encoding="utf-8")).body
        if isinstance(n, (ast.ClassDef, ast.FunctionDef)) and n.name in names
    ]


def _compile(nodes, scope):
    module = ast.Module(
        body=ast.parse("from __future__ import annotations").body + nodes, type_ignores=[]
    )
    exec(compile(ast.fix_missing_locations(module), "<actual-resource-source>", "exec"), scope)


class _Error(Exception):
    pass


class _Gone(_Error):
    pass


class _Denied(_Error):
    pass


class _Process:
    def __init__(self, pid=1, identity=10.0, name="mutagen"):
        self.pid = pid
        self.info = {"name": name}
        self.identity = identity
        self.total_cpu = 1.0
        self.rss = 200
        self.read = 100
        self.write = 200
        self.identity_error = None
        self.identity_current = True
        self.identity_check_error = None
        self.identity_checks = 0
        self.cpu_error = None
        self.memory_error = None

    def create_time(self):
        if self.identity_error:
            raise self.identity_error
        return self.identity

    def is_running(self):
        self.identity_checks += 1
        if self.identity_check_error:
            raise self.identity_check_error
        return self.identity_current

    def cpu_times(self):
        if self.cpu_error:
            raise self.cpu_error
        return SimpleNamespace(user=self.total_cpu, system=0.0)

    def memory_info(self):
        if self.memory_error:
            raise self.memory_error
        return SimpleNamespace(rss=self.rss)

    def io_counters(self):
        return SimpleNamespace(read_bytes=self.read, write_bytes=self.write)


class _Gui:
    def __init__(self):
        self.cpu_error = False
        self.memory_error = False

    def cpu_percent(self, interval=None):
        if self.cpu_error:
            raise _Denied("GUI CPU")
        return 12.5

    def memory_info(self):
        if self.memory_error:
            raise _Denied("GUI RAM")
        return SimpleNamespace(rss=500)


def _sampler(processes):
    gui = _Gui()
    state = SimpleNamespace(processes=processes, now=1.0, enumeration_error=False, reads=0)

    def inventory(_attrs):
        state.reads += 1
        for proc in state.processes:
            yield proc
        if state.enumeration_error:
            raise _Denied("interrupted inventory")

    psutil = SimpleNamespace(
        Process=lambda _pid: gui, process_iter=inventory, Error=_Error, NoSuchProcess=_Gone,
    )
    scope = dict(math=math, os=os, psutil=psutil, Any=Any)
    _compile(_nodes(ADAPTER, {"ProcessSampler"}), scope)
    sampler = scope["ProcessSampler"]()

    def poll():
        with patch.object(time, "monotonic", lambda: state.now):
            result = sampler.sample_detailed()
        state.now += 2
        return result

    return SimpleNamespace(gui=gui, state=state, sampler=sampler, poll=poll)


def test_empty_named_inventory_is_measured_zero_not_missing():
    f = _sampler([_Process(name="python")])
    data = f.poll()
    assert {k: data[k] for k in ("cpu", "memory", "processes", "read_rate", "write_rate")} == {
        "cpu": 0.0, "memory": 0, "processes": 0, "read_rate": 0.0, "write_rate": 0.0,
    }
    assert f.sampler.last_processes == []
    assert f.state.reads == 1
    assert f.state.processes[0].identity_checks == 0


def test_new_reused_reset_and_unchanged_pid_cpu_contain_no_invented_measurement():
    proc = _Process()
    f = _sampler([proc])
    first = f.poll()
    assert first["cpu"] is None and f.sampler.last_processes[0]["cpu"] is None
    assert first["memory"] == 200 and first["processes"] == 1
    proc.total_cpu += 1.0
    proc.read += 80
    second = f.poll()
    assert second["cpu"] == 50.0 and second["read_rate"] == 40.0
    proc.identity += 1
    proc.total_cpu = 50.0
    proc.read = 900
    reused = f.poll()
    assert reused["cpu"] is None and reused["read_rate"] is None
    assert f.poll()["cpu"] == 0.0
    proc.total_cpu = 1.0
    assert f.poll()["cpu"] is None
    assert f.poll()["cpu"] == 0.0
    assert f.state.reads == 6


def test_partial_per_metric_access_denied_preserves_other_complete_measurements():
    first, second = _Process(1), _Process(2)
    f = _sampler([first, second])
    f.poll()
    first.total_cpu += 1
    second.cpu_error = _Denied("CPU unavailable")
    second.read += 20
    partial = f.poll()
    assert partial["cpu"] is None and partial["memory"] == 400
    assert partial["processes"] == 2 and partial["read_rate"] == 10.0
    rows = {r["pid"]: r for r in f.sampler.last_processes}
    assert rows[1]["cpu"] == 50.0 and rows[2]["cpu"] is None
    assert rows[2]["memory"] == 200
    second.cpu_error = None
    second.memory_error = _Denied("RSS unavailable")
    recovered_baseline = f.poll()
    assert recovered_baseline["cpu"] is None and recovered_baseline["memory"] is None
    assert f.sampler.last_processes[-1]["memory"] is None
    valid_cpu = f.poll()
    assert valid_cpu["cpu"] == 0.0 and valid_cpu["memory"] is None
    second.memory_error = None
    assert f.poll()["memory"] == 400


def test_identity_or_inventory_failure_cannot_prove_aggregate_zero():
    proc = _Process(32)
    f = _sampler([proc])
    proc.identity_error = _Denied("identity")
    data = f.poll()
    assert all(data[k] is None for k in ("cpu", "memory", "processes", "read_rate", "write_rate"))
    assert f.sampler.last_processes == [{
        "pid": 32, "name": "mutagen", "cpu": None, "memory": None,
        "read_rate": None, "write_rate": None,
    }]
    proc.identity_error = _Gone("gone")
    gone = f.poll()
    assert gone["processes"] == 0 and gone["cpu"] == 0.0 and gone["memory"] == 0
    f.state.processes = []
    f.state.enumeration_error = True
    broken = f.poll()
    assert all(broken[k] is None for k in ("cpu", "memory", "processes", "read_rate", "write_rate"))


def test_gui_cpu_baseline_and_failure_are_independent_from_gui_memory():
    f = _sampler([])
    assert f.poll()["gui_cpu"] is None
    assert f.poll()["gui_cpu"] == 12.5
    f.gui.cpu_error = True
    failed = f.poll()
    assert failed["gui_cpu"] is None and failed["gui_memory"] == 500
    f.gui.cpu_error = False
    f.gui.memory_error = True
    recovered = f.poll()
    assert recovered["gui_cpu"] is None and recovered["gui_memory"] is None
    assert f.poll()["gui_cpu"] == 12.5


def test_unknown_alert_breaks_hold_without_proving_recovery_or_rearming_fired_incident():
    engine = alert_engine.AlertEngine()
    cfg = dict(enabled_cpu=True, cpu_limit=50, hold_seconds=10)
    assert not engine.evaluate(90, 0, now=0, **cfg)
    assert not engine.evaluate(None, 0, now=9, **cfg)
    assert not engine.evaluate(90, 0, now=11, **cfg)
    assert [a.key for a in engine.evaluate(90, 0, now=21, **cfg)] == ["cpu"]
    assert not engine.evaluate(None, 0, now=22, **cfg)
    assert engine.fired == {"cpu"}
    assert not engine.evaluate(95, 0, now=23, **cfg)
    assert not engine.evaluate(0, 0, now=24, **cfg)
    assert engine.fired == set()
    assert not engine.evaluate(90, 0, now=25, **cfg)
    assert [a.key for a in engine.evaluate(90, 0, now=35, **cfg)] == ["cpu"]


class _Label:
    def __init__(self):
        self.text = ""
        self.tooltip = ""

    def setText(self, value):
        self.text = value

    def setToolTip(self, value):
        self.tooltip = value

    def toolTip(self):
        return self.tooltip


def _monitor_scope():
    scope = {
        # Pure Python stand-ins have no native Qt lifetime. Real deletion is
        # covered separately in test_monitoring_shutdown.py.
        "isValid": lambda obj: obj is not None,
        "Any": Any, "time": time, "sqlite3": __import__("sqlite3"), "datetime": datetime,
        "Sample": Sample, "active_language": lambda: "en",
        "translate_text": lambda text, lang: text,
        "set_localized_text": lambda widget, text, **_kw: widget.setText(text),
        "quiet_hours_active": lambda *_args, **_kwargs: False,
        "QSystemTrayIcon": SimpleNamespace(MessageIcon=SimpleNamespace(Warning="warning")),
        "observed_metric": getattr(alert_engine, "observed_metric", lambda value: value),
    }
    _compile(_nodes(ADAPTER, {"human_bytes"}), scope)
    _compile(_nodes(FORMATTERS, {
        "format_process_cpu", "format_process_memory", "application_load_text",
    }), scope)
    scope["_format_process_cpu"] = scope["format_process_cpu"]
    scope["_format_process_memory"] = scope["format_process_memory"]
    tree = ast.parse(MONITOR.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "MonitoringMixin")
    cls.body = [
        n for n in cls.body if not isinstance(n, ast.FunctionDef)
        or n.name in {"refresh_resources", "apply_resource_metrics", "refresh_resource_alert_label"}
    ]
    helpers = [
        n for n in tree.body if isinstance(n, ast.FunctionDef)
        and n.name in {
            "_format_process_io_rate", "_localized_resource_alert",
        }
    ]
    _compile(helpers + [cls], scope)
    return scope


def _snapshot():
    scope = dict(
        dataclass=dataclass, field=field, Any=Any, Literal=Literal, datetime=datetime,
        classify_daemon_error=lambda _error: "unavailable",
    )
    _compile(_nodes(ADAPTER, {"Snapshot"}), scope)
    return scope["Snapshot"]()


def test_unknown_values_are_visible_and_persist_as_null_not_zero():
    scope = _monitor_scope()
    snapshot = _snapshot()
    assert snapshot.cpu is None and snapshot.memory is None and snapshot.processes is None
    history = HistoryStore(":memory:")
    notifications = []
    log = []
    target = SimpleNamespace(
        demo=False, ui_language="en", conf={"cpu_alert_on": True, "cpu_alert_limit": 50,
                                            "alert_hold": 0},
        alert_engine=alert_engine.AlertEngine(), tray=SimpleNamespace(
            isVisible=lambda: True, showMessage=lambda *args: notifications.append(args),
        ), add_log=log.append, snapshot=snapshot,
        session_counts=(0, 0), traffic_rates=(None, None), _traffic_sample_pending=False,
        client=SimpleNamespace(total_cli_launches=lambda: 0), recorder=None,
        history=history, _last_recorded_cli_launch_count=0,
        tray_idle_seconds=lambda: 0, commit_tray_idle_sample=lambda: None,
        cpu_value=_Label(), mem_value=_Label(), gui_usage_label=_Label(),
        alert_runtime_label=_Label(),
        monitor_labels={k: _Label() for k in ("cpu", "memory", "disk", "traffic", "sessions")},
        refresh_charts=lambda: None,
    )
    try:
        scope["MonitoringMixin"].apply_resource_metrics(target, {
            "cpu": None, "memory": None, "processes": None,
            "read_rate": None, "write_rate": None, "gui_cpu": None, "gui_memory": 500,
        })
        assert target.cpu_value.text == "—" and target.mem_value.text == "—"
        assert target.monitor_labels["cpu"].text == "—"
        assert target.gui_usage_label.text == (
            "Application load: CPU —  ·  RAM 500 B  ·  measured for the UI process, not Mutagen"
        )
        assert "Processes: —" in target.alert_runtime_label.text
        assert snapshot.resource_observed_at is None
        assert snapshot.cpu is None and snapshot.memory is None and snapshot.processes is None
        assert history.db.execute("SELECT cpu,memory,processes FROM metrics").fetchone() == (
            None, None, None,
        )
        assert notifications == [] and log == []
        scope["MonitoringMixin"].apply_resource_metrics(target, {
            "cpu": 0.0, "memory": 0, "processes": 0, "read_rate": 0.0, "write_rate": 0.0,
            "gui_cpu": 0.0, "gui_memory": 500,
        })
        assert target.cpu_value.text == "0.0 %" and target.mem_value.text == "0 B"
        assert target.gui_usage_label.text == (
            "Application load: CPU 0.0 %  ·  RAM 500 B  ·  measured for the UI process, not Mutagen"
        )
        assert snapshot.resource_observed_at is not None
        assert history.db.execute(
            "SELECT cpu,memory,processes FROM metrics ORDER BY ts DESC LIMIT 1"
        ).fetchone() == (0.0, 0.0, 0)
    finally:
        history.close()


def test_pending_resource_notification_is_not_delivered_on_unknown_measurement():
    scope = _monitor_scope()
    quiet = [True]
    scope["quiet_hours_active"] = lambda *_a, **_k: quiet[0]
    notifications, logs = [], []
    target = SimpleNamespace(
        demo=False, ui_language="en", conf={"cpu_alert_on": True, "cpu_alert_limit": 50,
                                             "alert_hold": 0, "alerts": True},
        alert_engine=alert_engine.AlertEngine(),
        tray=SimpleNamespace(
            isVisible=lambda: True, showMessage=lambda *a: notifications.append(a),
        ),
        add_log=logs.append,
    )
    def apply(cpu):
        scope["MonitoringMixin"].apply_resource_metrics(target, {
            "cpu": cpu, "memory": 1, "processes": 1, "read_rate": 0, "write_rate": 0,
        })
    apply(90)
    quiet[0] = False
    apply(None)
    assert not notifications and len(logs) == 1
    apply(95)
    assert len(notifications) == len(logs) == 1
    apply(None)
    apply(95)
    assert len(notifications) == len(logs) == 1
    apply(0)
    apply(95)
    assert len(notifications) == len(logs) == 2


def test_full_diagnostics_summary_does_not_render_unknown_or_unobserved_metrics_as_zero():
    scope = _monitor_scope()
    tree = ast.parse(DIAGNOSTICS.read_text(encoding="utf-8"))
    block = next(n for n in ast.walk(tree) if isinstance(n, ast.If)
                 and ast.unparse(n.test) == "self.demo"
                 and "Mutagen processes:" in ast.unparse(n))
    snap = _snapshot()
    scope.update(snap=snap, self=SimpleNamespace(demo=False))
    _compile([block], scope)
    assert "Mutagen processes: — | CPU: — | RAM: —" in scope["summary"]
    snap.cpu, snap.memory, snap.processes = 0.0, 0, 0
    snap.resource_observed_at = datetime.now().astimezone()
    _compile([block], scope)
    assert "Mutagen processes: 0 | CPU: 0.0 % | RAM: 0 B" in scope["summary"]
    scope["self"].demo = True
    snap.cpu, snap.memory, snap.processes = 4.8, 126877696, 2
    _compile([block], scope)
    assert "CPU: 4.8 %" in scope["summary"] and "(simulated)" in scope["summary"]



def _resource_poll_host():
    scope = _monitor_scope()
    mixin = scope["MonitoringMixin"]
    state = SimpleNamespace(tasks=[], submit_failure=False, calls=[], draws=[], logs=[])
    host = SimpleNamespace(
        demo=False, ui_language="en", conf={"cpu_alert_on": True, "cpu_alert_limit": 50,
                                            "alert_hold": 10},
        alert_engine=alert_engine.AlertEngine(), tray=SimpleNamespace(
            isVisible=lambda: True, showMessage=lambda *args: state.logs.append(args),
        ), add_log=state.logs.append, snapshot=_snapshot(),
        session_counts=(2, 1), traffic_rates=(8.0, 9.0), _traffic_sample_pending=False,
        client=SimpleNamespace(total_cli_launches=lambda: state.calls.append("cli") or 10),
        recorder=None, history=HistoryStore(":memory:"), _last_recorded_cli_launch_count=0,
        tray_idle_seconds=lambda: 1, commit_tray_idle_sample=lambda: state.calls.append("commit"),
        cpu_value=_Label(), mem_value=_Label(), gui_usage_label=_Label(), footer=_Label(),
        alert_runtime_label=_Label(),
        monitor_labels={k: _Label() for k in ("cpu", "memory", "disk", "traffic", "sessions")},
        refresh_charts=lambda: state.calls.append("chart"),
        process_table=object(), pages=SimpleNamespace(currentIndex=lambda: state.page),
        fill_processes=lambda rows: state.draws.append(list(rows)),
        sampler=SimpleNamespace(last_processes=[{"pid": 42}], sample_detailed=lambda: {}),
        _shutdown_pending=False, _resource_pending=False, _resource_refresh_owner=None,
        _resource_error_tooltip=None,
    )
    state.page = 6

    def submit(work, result, on_error, on_done):
        state.tasks.append((work, result, on_error, on_done))
        if state.submit_failure:
            raise RuntimeError("pool start failed")

    host.submit = submit
    host.apply_resource_metrics = lambda data, **kwargs: mixin.apply_resource_metrics(
        host, data, **kwargs
    )
    host.refresh = lambda: mixin.refresh_resources(host)
    return host, state


def _sample(cpu=90.0):
    return {"cpu": cpu, "memory": 200, "processes": 1, "read_rate": 11,
            "write_rate": 22, "gui_cpu": 3.0, "gui_memory": 400}


def _complete(task, cpu=90.0):
    task[1](_sample(cpu))
    task[3]()


def test_resource_dispatch_failure_releases_owner_without_fake_history_or_accounting():
    host, state = _resource_poll_host()
    try:
        host.refresh()
        _complete(state.tasks[-1])
        assert host.snapshot.cpu == 90.0 and host.alert_engine.started
        assert host.history.db.execute("SELECT COUNT(*) FROM metrics").fetchone()[0] == 1
        host._traffic_sample_pending = True
        state.submit_failure = True
        expected_calls = list(state.calls)

        host.refresh()

        assert not host._resource_pending and host._resource_refresh_owner is None
        assert host.snapshot.cpu is None and host.snapshot.resource_observed_at is None
        assert host.cpu_value.text == "—" and host.mem_value.text == "—"
        assert "Processes: —" in host.alert_runtime_label.text
        assert all(value is None for value in host.last_metrics.values())
        assert not host.alert_engine.started and not host.alert_engine.fired
        assert host._traffic_sample_pending and host._last_recorded_cli_launch_count == 10
        assert state.calls == expected_calls
        assert host.history.db.execute("SELECT COUNT(*) FROM metrics").fetchone()[0] == 1
        assert state.draws[-1] == [] and host.sampler.last_processes == [{"pid": 42}]
        assert host.footer.toolTip() == "Process monitoring: pool start failed"
        assert len(state.tasks) == 2  # no immediate retry

        state.submit_failure = False
        host.refresh()
        _complete(state.tasks[-1], 0.0)
        assert not host._resource_pending and len(state.tasks) == 3
        assert host.cpu_value.text == "0.0 %" and host.footer.toolTip() == ""
        assert host.history.db.execute(
            "SELECT COUNT(*), SUM(forward_out_rate) FROM metrics"
        ).fetchone() == (2, 8.0)
    finally:
        host.history.close()


def test_resource_failure_and_old_callbacks_cannot_release_or_overwrite_new_poll():
    host, state = _resource_poll_host()
    try:
        host.refresh()
        old = state.tasks[-1]
        host.refresh()
        assert len(state.tasks) == 1
        old[2]("access unavailable")
        assert host._resource_pending and host.snapshot.resource_observed_at is None
        old[3]()
        assert not host._resource_pending
        assert host.footer.toolTip() == "Process monitoring: access unavailable"

        host.refresh()
        new = state.tasks[-1]
        host.footer.setToolTip("new unrelated warning")
        old[1](_sample())
        old[2]("obsolete error")
        old[3]()
        assert host._resource_pending and host.snapshot.cpu is None
        assert host.footer.toolTip() == "new unrelated warning"
        assert host.history.db.execute("SELECT COUNT(*) FROM metrics").fetchone()[0] == 0

        _complete(new, 0.0)
        assert host.snapshot.cpu == 0.0 and not host._resource_pending
        assert host.footer.toolTip() == "new unrelated warning"
        assert host.history.db.execute("SELECT COUNT(*) FROM metrics").fetchone()[0] == 1
        assert host._resource_error_tooltip is None
    finally:
        host.history.close()


def test_failed_hidden_sample_cannot_repopulate_previous_processes_on_page_open():
    host, state = _resource_poll_host()
    source = ROOT / "src/mutaui/ui/main_window.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    set_page = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
                    and n.name == "set_page")
    block = next(n for n in set_page.body if isinstance(n, ast.If)
                 and ast.unparse(n.test) == "index == 6 and hasattr(self, 'process_table')")
    try:
        state.page = 1
        host.refresh()
        state.tasks[-1][2]("sample unavailable")
        state.tasks[-1][3]()
        assert state.draws == []
        state.page = 6
        _compile([block], {"self": host, "index": 6})
        assert state.draws == [[]]

        host.refresh()
        _complete(state.tasks[-1], 0.0)
        _compile([block], {"self": host, "index": 6})
        assert state.draws[-2:] == [[{"pid": 42}], [{"pid": 42}]]
    finally:
        host.history.close()


def test_resource_poll_shutdown_denies_new_work_and_ignores_late_results():
    host, state = _resource_poll_host()
    try:
        host.refresh()
        old = state.tasks[-1]
        host._shutdown_pending = True
        host.refresh()
        assert len(state.tasks) == 1
        old[1](_sample())
        old[2]("late error")
        old[3]()
        assert host.snapshot.resource_observed_at is None and not state.draws
        assert host.footer.toolTip() == ""
        assert host.history.db.execute("SELECT COUNT(*) FROM metrics").fetchone()[0] == 0
        host.refresh()
        assert len(state.tasks) == 1
    finally:
        host.history.close()


def test_resource_failed_sample_breaks_hold_but_never_rearms_known_incident():
    host, state = _resource_poll_host()
    try:
        now = [0.0]
        with patch.object(alert_engine.time, "monotonic", lambda: now[0]):
            host.refresh()
            _complete(state.tasks[-1])
            assert host.alert_engine.started == {"cpu": 0.0}
            now[0] = 9.0
            host.refresh()
            state.tasks[-1][2]("sample unavailable")
            state.tasks[-1][3]()
            now[0] = 11.0
            host.refresh()
            _complete(state.tasks[-1])
            assert not state.logs and host.alert_engine.started == {"cpu": 11.0}
            now[0] = 21.0
            host.refresh()
            _complete(state.tasks[-1])
            assert len(state.logs) == 2 and host.alert_engine.fired == {"cpu"}
            now[0] = 22.0
            host.refresh()
            state.tasks[-1][2]("sample unavailable")
            state.tasks[-1][3]()
            now[0] = 23.0
            host.refresh()
            _complete(state.tasks[-1])
            assert len(state.logs) == 2 and host.alert_engine.fired == {"cpu"}
    finally:
        host.history.close()


def test_pid_reuse_during_observation_never_commits_foreign_metrics_or_baseline():
    proc = _Process()
    unrelated = _Process(2, name="python")
    f = _sampler([proc, unrelated])
    first = f.poll()
    assert first["processes"] == 1 and first["cpu"] is None
    proc.total_cpu += 8
    proc.rss = 900
    proc.read += 500
    proc.write += 1000
    # create_time remains cached at the original identity; is_running detects
    # the process was replaced by the time the metrics have been collected.
    proc.identity_current = False
    lost = f.poll()
    assert all(lost[key] is None for key in ("cpu", "memory", "processes", "read_rate", "write_rate"))
    assert f.sampler._previous == {}
    assert f.sampler.last_processes == [{
        "pid": 1, "name": "mutagen", "cpu": None, "memory": None,
        "read_rate": None, "write_rate": None,
    }]
    proc.identity += 1.0
    proc.identity_current = True
    resumed = f.poll()
    assert resumed["memory"] == 900 and resumed["processes"] == 1
    assert resumed["cpu"] is None and resumed["read_rate"] is None and resumed["write_rate"] is None
    proc.total_cpu += 1
    proc.read += 8
    proc.write += 10
    current = f.poll()
    assert current["cpu"] == 50.0 and current["read_rate"] == 4.0 and current["write_rate"] == 5.0
    assert proc.identity_checks == 4
    assert unrelated.identity_checks == 0


def test_unknown_final_identity_preserves_verified_peer_detail_but_not_aggregate():
    first, second = _Process(1), _Process(2)
    f = _sampler([first, second])
    f.poll()
    first.total_cpu += 1
    second.identity_check_error = _Denied("identity disappeared")
    data = f.poll()
    assert all(data[key] is None for key in ("cpu", "memory", "processes", "read_rate", "write_rate"))
    assert set(f.sampler._previous) == {1}
    rows = {r["pid"]: r for r in f.sampler.last_processes}
    assert rows[1]["cpu"] == 50.0 and rows[1]["memory"] == 200
    assert rows[2]["cpu"] is None and rows[2]["memory"] is None
