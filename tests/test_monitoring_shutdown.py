"""Delayed resource callbacks must respect Qt object lifetimes."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from shiboken6 import isValid

from mutaui.ui.controllers.monitoring_controller import MonitoringMixin


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


class ResourceWindow(QWidget, MonitoringMixin):
    def __init__(self):
        super().__init__()
        self.demo = False
        self._resource_pending = False
        self.sampler = SimpleNamespace(sample_detailed=lambda: {})
        self.footer = QLabel(self)
        self.alert_runtime_label = QLabel(self)
        self.last_metrics = None

    def submit(self, worker, result, *, on_error, on_done):
        self.result = result
        self.error = on_error
        self.finish = on_done

    def apply_resource_metrics(self, data, *, record_sample=True):
        self.last_metrics = data
        self.refresh_resource_alert_label()


@pytest.mark.parametrize("callback", ["result", "error"])
def test_resource_callback_after_window_deletion(qapp, callback):
    window = ResourceWindow()
    window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    window.refresh_resources()
    window.close()
    qapp.sendPostedEvents(window, QEvent.Type.DeferredDelete)
    assert not isValid(window)

    if callback == "result":
        window.result({"cpu": 1.0, "memory": 1024, "processes": 1})
    else:
        window.error("sample failed")
    window.finish()
    assert window.last_metrics is None
    assert not window._resource_pending


def test_resource_result_keeps_metrics_after_alert_label_deletion(qapp):
    window = ResourceWindow()
    window.refresh_resources()
    label = window.alert_runtime_label
    label.deleteLater()
    qapp.sendPostedEvents(label, QEvent.Type.DeferredDelete)
    assert not isValid(label)

    metrics = {"cpu": 1.0, "memory": 1024, "processes": 1}
    window.result(metrics)
    window.finish()
    assert window.last_metrics == metrics
    assert not window._resource_pending
    window.deleteLater()
