from __future__ import annotations

import gc
import sys

import pytest

_qt_application = None


@pytest.fixture(scope="session", autouse=True)
def finish_qt_workers_before_session_exit():
    yield
    core = sys.modules.get("PySide6.QtCore")
    if core is None or core.QCoreApplication.instance() is None:
        return
    assert core.QThreadPool.globalInstance().waitForDone(10000)
    core.QCoreApplication.processEvents()
    core.QCoreApplication.sendPostedEvents(None, core.QEvent.Type.DeferredDelete)
    gc.collect()
    core.QCoreApplication.processEvents()


@pytest.fixture(scope="module", autouse=True)
def drain_qt_deletions():
    """Release cyclic widget references on the GUI thread between test modules."""
    global _qt_application
    yield
    core = sys.modules.get("PySide6.QtCore")
    if core is None or core.QCoreApplication.instance() is None:
        return
    _qt_application = core.QCoreApplication.instance()
    core.QCoreApplication.sendPostedEvents(None, core.QEvent.Type.DeferredDelete)
    gc.collect()
    core.QCoreApplication.sendPostedEvents(None, core.QEvent.Type.DeferredDelete)


@pytest.fixture(autouse=True)
def isolate_gui_profile(tmp_path, request, monkeypatch):
    if {"qapp", "window"}.intersection(request.fixturenames) or request.path.name in {
        "test_gui_smoke.py",
        "test_mutagen_integration.py",
    }:
        monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path / "config"))
