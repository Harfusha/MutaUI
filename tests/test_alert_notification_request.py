"""The explicit test notification never claims delivery or replaces live status."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from mutaui.ui.controllers import monitoring_controller as monitoring
from mutaui.ui.controllers.onboarding_controller import OnboardingMixin
from mutaui.ui.controllers.pages_controller import PagesMixin


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


class _Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        value = datetime(2026, 1, 2, 23, 0)
        return value if tz is None else value.replace(tzinfo=tz)


def _holder(monkeypatch, *, available=True, supported=True, visible=True, conf=None, fail=False):
    requests, logs = [], []

    def request(*args):
        requests.append(args)
        if fail:
            raise RuntimeError("synthetic tray failure")

    fake_tray = SimpleNamespace(
        isVisible=lambda: visible,
        showMessage=request,
    )
    monkeypatch.setattr(
        monitoring,
        "QSystemTrayIcon",
        SimpleNamespace(
            isSystemTrayAvailable=lambda: available,
            supportsMessages=lambda: supported,
            MessageIcon=SimpleNamespace(Warning="warning"),
        ),
    )
    monkeypatch.setattr(monitoring, "datetime", _Clock)
    holder = SimpleNamespace(
        conf=conf or {},
        tray=fake_tray,
        ui_language="en",
        demo=False,
        active_resource_alert="real active warning",
        _active_resource_alert_messages=["real active warning"],
        _test_resource_alert_active=False,
        _resource_alert_incidents={"cpu": "real active warning"},
        _resource_alert_delivered={"cpu"},
        last_metrics={"cpu": 9.0, "memory": 1024, "processes": 1},
        alert_runtime_label=QLabel("real current values"),
        alert_test_result=QLabel(),
        add_log=logs.append,
    )
    holder.send_test_alert = lambda: monitoring.MonitoringMixin.send_test_alert(holder)
    return holder, requests, logs


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"conf": {"alerts": False}}, "disabled"),
        ({"conf": {"quiet_hours_enabled": True}}, "quiet hours active"),
        ({"available": False}, "system tray unavailable"),
        ({"supported": False}, "unsupported"),
        ({"visible": False}, "tray icon hidden"),
    ],
)
def test_unavailable_or_suppressed_only_logs_without_request(qapp, monkeypatch, kwargs, reason):
    holder, requests, logs = _holder(monkeypatch, **kwargs)
    try:
        submitted, message = holder.send_test_alert()
        assert submitted is False and reason in message
        assert requests == [] and len(logs) == 1
        assert holder.alert_runtime_label.text() == "real current values"
        assert holder.active_resource_alert == "real active warning"
        assert holder._active_resource_alert_messages == ["real active warning"]
        assert holder._test_resource_alert_active is False
        assert holder._resource_alert_incidents == {"cpu": "real active warning"}
        assert holder._resource_alert_delivered == {"cpu"}
        assert holder.last_metrics == {"cpu": 9.0, "memory": 1024, "processes": 1}
        assert reason in holder.alert_test_result.property("mutauiSourceText")
    finally:
        holder.alert_runtime_label.close()
        holder.alert_test_result.close()


def test_supported_request_is_not_confirmed_delivery_and_preserves_live_state(qapp, monkeypatch):
    holder, requests, logs = _holder(monkeypatch)
    try:
        submitted, message = holder.send_test_alert()
        assert submitted is True and "requested" in message and "Delivered" not in message
        assert len(requests) == len(logs) == 1
        assert holder.alert_runtime_label.text() == "real current values"
        assert holder.active_resource_alert == "real active warning"
        assert holder._active_resource_alert_messages == ["real active warning"]
        assert holder._test_resource_alert_active is False
        assert holder._resource_alert_incidents == {"cpu": "real active warning"}
        assert holder._resource_alert_delivered == {"cpu"}
        assert holder.last_metrics == {"cpu": 9.0, "memory": 1024, "processes": 1}
        assert "vyžádáno" in holder.alert_test_result.property("mutauiCzechText")
    finally:
        holder.alert_runtime_label.close()
        holder.alert_test_result.close()


def test_notification_request_runtime_failure_is_logged_only(qapp, monkeypatch):
    holder, requests, logs = _holder(monkeypatch, fail=True)
    try:
        submitted, message = holder.send_test_alert()
        assert submitted is False and "request failed" in message
        assert len(requests) == len(logs) == 1
        assert holder.active_resource_alert == "real active warning"
    finally:
        holder.alert_runtime_label.close()
        holder.alert_test_result.close()


def test_alert_page_requests_only_after_explicit_click(qapp, monkeypatch):
    holder, requests, logs = _holder(monkeypatch)
    original_labels = (holder.alert_runtime_label, holder.alert_test_result)
    holder.save_alert_rules = lambda: None
    holder.check_for_release_update = lambda: pytest.fail("No release check requested")
    holder.save_release_check_preference = lambda: None
    holder.open_release_page = lambda: pytest.fail("No browser requested")
    holder.refresh_release_check_status = lambda: None
    holder._release_check_running = False
    holder._refresh_release_check_button = lambda: OnboardingMixin._refresh_release_check_button(holder)
    page = PagesMixin.alerts_page(holder)
    try:
        assert requests == logs == []
        before = holder.alert_runtime_label.text()
        holder.alert_test_button.click()
        assert len(requests) == len(logs) == 1
        assert holder.alert_runtime_label.text() == before
        assert "requested" in holder.alert_test_result.property("mutauiSourceText")
    finally:
        page.close()
        for original in original_labels:
            original.close()
