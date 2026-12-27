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
        self.cpu_error = None
        self.memory_error = None

    def create_time(self):
        if self.identity_error:
            raise self.identity_error
        return self.identity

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

    def setText(self, value):
        self.text = value


def _monitor_scope():
    scope = {
        "Any": Any, "time": time, "sqlite3": __import__("sqlite3"), "datetime": datetime,
        "Sample": Sample, "active_language": lambda: "en",
        "translate_text": lambda text, lang: text,
        "set_localized_text": lambda widget, text, **_kw: widget.setText(text),
        "quiet_hours_active": lambda *_args, **_kwargs: False,
        "QSystemTrayIcon": SimpleNamespace(MessageIcon=SimpleNamespace(Warning="warning")),
        "observed_metric": getattr(alert_engine, "observed_metric", lambda value: value),
    }
    _compile(_nodes(ADAPTER, {"human_bytes"}), scope)
    tree = ast.parse(MONITOR.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "MonitoringMixin")
    cls.body = [
        n for n in cls.body if not isinstance(n, ast.FunctionDef)
        or n.name in {"apply_resource_metrics", "refresh_resource_alert_label"}
    ]
    helpers = [
        n for n in tree.body if isinstance(n, ast.FunctionDef)
        and n.name in {
            "_format_process_io_rate", "_format_process_cpu", "_format_process_memory",
            "_localized_resource_alert",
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
        assert "CPU —" in target.gui_usage_label.text and "RAM 500 B" in target.gui_usage_label.text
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
