"""Resource incident logs and banners are independent of tray delivery policy."""
from types import SimpleNamespace

import pytest

from mutaui.services.alert_engine import AlertEngine
from mutaui.ui.controllers import monitoring_controller


def _target(monkeypatch, *, quiet=False, visible=True, alerts=True, ram_enabled=False):
    state = {"quiet": quiet, "visible": visible}
    notifications, logs = [], []
    monkeypatch.setattr(monitoring_controller, "active_language", lambda: "en")
    monkeypatch.setattr(monitoring_controller, "quiet_hours_active", lambda *a, **k: state["quiet"])
    target = SimpleNamespace(
        demo=False, ui_language="en",
        conf={"cpu_alert_on": True, "cpu_alert_limit": 50, "ram_alert_on": ram_enabled,
              "ram_alert_limit": 100, "alert_hold": 0, "alerts": alerts,
              "quiet_hours_enabled": True},
        alert_engine=AlertEngine(),
        tray=SimpleNamespace(isVisible=lambda: state["visible"],
                             showMessage=lambda *args: notifications.append(args)),
        add_log=logs.append,
    )
    return target, state, notifications, logs


def _apply(target, cpu=85.0, ram=200 * 1024**2):
    monitoring_controller.MonitoringMixin.apply_resource_metrics(
        target, {"cpu": cpu, "memory": ram, "processes": 2, "read_rate": 0,
                 "write_rate": 0, "gui_cpu": 0, "gui_memory": 0},
    )


def test_immediate_allowed_delivery_still_occurs_once_per_incident(monkeypatch):
    target, _, notifications, logs = _target(monkeypatch)
    _apply(target)
    _apply(target, cpu=90.0)
    assert len(notifications) == len(logs) == 1
    assert target.active_resource_alert == "Mutagen CPU: 85.0 % (limit 50.0 %)"
    _apply(target, cpu=20)
    assert target.active_resource_alert is None
    _apply(target, cpu=90.0)
    assert len(notifications) == len(logs) == 2


def test_quiet_hours_delays_active_resource_notification_without_relogging(monkeypatch):
    target, state, notifications, logs = _target(monkeypatch, quiet=True)
    _apply(target)
    assert len(logs) == 1 and not notifications
    assert target.active_resource_alert == "Mutagen CPU: 85.0 % (limit 50.0 %)"
    _apply(target, cpu=90.0)
    assert not notifications and len(logs) == 1
    state["quiet"] = False
    _apply(target, cpu=90.0)
    _apply(target, cpu=92.0)
    assert len(notifications) == len(logs) == 1
    assert notifications[0][1] == "Mutagen CPU: 85.0 % (limit 50.0 %)"


def test_recovered_resource_during_quiet_hours_has_no_delayed_notification(monkeypatch):
    target, state, notifications, logs = _target(monkeypatch, quiet=True)
    _apply(target)
    _apply(target, cpu=20)
    state["quiet"] = False
    _apply(target, cpu=20)
    assert not notifications and len(logs) == 1 and target.active_resource_alert is None
    _apply(target, cpu=90.0)
    assert len(notifications) == 1 and len(logs) == 2


@pytest.mark.parametrize("reason", ["hidden_tray", "disabled_alerts"])
def test_active_resource_can_deliver_once_when_notification_policy_allows(monkeypatch, reason):
    target, state, notifications, logs = _target(
        monkeypatch, visible=reason != "hidden_tray", alerts=reason != "disabled_alerts")
    _apply(target)
    assert not notifications and len(logs) == 1
    state["visible"] = True
    target.conf["alerts"] = True
    _apply(target)
    _apply(target)
    assert len(notifications) == len(logs) == 1


def test_only_still_active_cpu_or_ram_incident_is_delivered_after_suppression(monkeypatch):
    target, state, notifications, logs = _target(monkeypatch, quiet=True, ram_enabled=True)
    _apply(target)
    assert len(logs) == 2 and not notifications
    _apply(target, cpu=20)
    state["quiet"] = False
    _apply(target, cpu=20)
    _apply(target, cpu=20)
    assert len(notifications) == 1 and len(logs) == 2
    assert notifications[0][1] == "Mutagen RAM: 200.0 MB (limit 100.0 MB)"
    assert target.active_resource_alert == "Mutagen RAM: 200.0 MB (limit 100.0 MB)"


def test_missing_metric_does_not_deliver_or_rearm_a_previous_incident(monkeypatch):
    target, state, notifications, logs = _target(monkeypatch, quiet=True)
    _apply(target, cpu=90)
    state["quiet"] = False
    _apply(target, cpu=None)
    assert len(logs) == 1 and not notifications
    assert target.active_resource_alert == "Mutagen CPU: 90.0 % (limit 50.0 %)"
    _apply(target, cpu=95)
    assert len(notifications) == len(logs) == 1
    _apply(target, cpu=None)
    _apply(target, cpu=98)
    assert len(notifications) == len(logs) == 1
    _apply(target, cpu=0)
    _apply(target, cpu=90)
    assert len(notifications) == len(logs) == 2
