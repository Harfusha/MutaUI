"""Launch policy keeps native-loader handles and cleans failed self-tests honestly.

Native loader and application ports are explicit fixtures. These cases verify
selection and teardown policy, not a packaged Windows installation.
"""

import ctypes
import importlib.util
import os
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import app
from mutaui.services.command_line import LaunchCommand


@pytest.mark.parametrize("available", [(), ("PySide6",), ("shiboken6",), ("PySide6", "shiboken6")])
def test_frozen_import_retains_loader_handles_only_for_existing_bundle_directories(
    tmp_path, monkeypatch, available
):
    for name in available:
        (tmp_path / name).mkdir()
    handles = []

    def add_directory(path):
        handle = SimpleNamespace(path=path)
        handles.append(handle)
        return handle

    original_path = os.environ.get("PATH", "")
    monkeypatch.setenv("PATH", original_path)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(os, "add_dll_directory", add_directory, raising=False)
    namespace = runpy.run_path(str(Path(app.__file__).resolve()), run_name="mutaui_loader_probe")

    assert [Path(handle.path).name for handle in handles] == list(available)
    assert namespace["_DLL_DIRECTORY_HANDLES"] == handles
    assert os.environ["PATH"].split(os.pathsep)[:3] == [
        str(tmp_path / "PySide6"),
        str(tmp_path / "shiboken6"),
        str(tmp_path),
    ]


@pytest.mark.parametrize(
    "case",
    [
        "no_spec",
        "no_origin",
        "no_directories",
        "pyside",
        "shiboken",
        "both",
        "lookup_error",
        "loader_error",
    ],
)
def test_source_windows_import_handles_incomplete_package_discovery(tmp_path, monkeypatch, case):
    if case in {"pyside", "both", "loader_error"}:
        (tmp_path / "PySide6").mkdir()
    if case in {"shiboken", "both"}:
        (tmp_path / "shiboken6").mkdir()
    real_find = importlib.util.find_spec
    handles = []

    def find_package(name, *args, **kwargs):
        if name != "PySide6":
            return real_find(name, *args, **kwargs)
        if case == "lookup_error":
            raise ImportError("fixture package metadata is unavailable")
        if case == "no_spec":
            return None
        return SimpleNamespace(
            origin=None if case == "no_origin" else str(tmp_path / "PySide6" / "__init__.py")
        )

    def add_directory(path):
        if case == "loader_error":
            raise OSError("fixture native loader rejected the directory")
        handle = SimpleNamespace(path=path)
        handles.append(handle)
        return handle

    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(importlib.util, "find_spec", find_package)
    monkeypatch.setattr(os, "add_dll_directory", add_directory, raising=False)
    namespace = runpy.run_path(str(Path(app.__file__).resolve()), run_name="mutaui_loader_probe")
    expected = {
        "pyside": ["PySide6"],
        "shiboken": ["shiboken6"],
        "both": ["PySide6", "shiboken6"],
    }.get(case, [])
    assert [Path(handle.path).name for handle in handles] == expected
    assert namespace["_DLL_DIRECTORY_HANDLES"] == handles
    assert namespace["__all__"] == ["MainWindow", "main"]


def test_self_test_profile_restores_absent_environment_and_removes_temporary_data(monkeypatch):
    for name in (
        "MUTAGEN_CONTROL_CONFIG_DIR",
        "QT_QPA_PLATFORM",
        "MUTAUI_SELF_TEST_HISTORY_PATH",
        "MUTAUI_SELF_TEST_EXPECT_RECOVERED_THEME",
    ):
        monkeypatch.delenv(name, raising=False)
    with app._isolated_launch_profile(LaunchCommand("focus", self_test=True)):
        profile = Path(os.environ["MUTAGEN_CONTROL_CONFIG_DIR"])
        assert profile.is_dir()
        assert os.environ["QT_QPA_PLATFORM"] == "offscreen"
        (profile / "probe").write_bytes(b"isolated")
    assert not profile.exists()
    assert "MUTAGEN_CONTROL_CONFIG_DIR" not in os.environ
    assert "QT_QPA_PLATFORM" not in os.environ


def test_file_manager_install_dispatches_the_persistent_executable_without_appimage_env(
    monkeypatch,
):
    from mutaui.services import linux_file_manager_integration as integration

    # The installer is an explicit port here; its own tests verify the binary
    # and managed filesystem entries. This boundary selects its exact input.
    executable = Path(Path.cwd().anchor) / "mutaui-test-bundle" / "MutagenControl.AppImage"
    selected = []
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.setattr(sys, "argv", [str(executable), "--install-linux-file-manager-integration"])
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(executable))
    monkeypatch.setattr(
        integration, "install_linux_file_manager_integration", lambda path: selected.append(path)
    )
    assert app.main() == 0
    assert selected == [executable.resolve()]


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_failed_self_test_drains_workers_and_closes_history_without_a_success_marker(
    tmp_path, monkeypatch, platform
):
    events = []
    log = tmp_path / "self-test.log"
    monkeypatch.setenv("MUTAUI_SELF_TEST_LOG", str(log))
    monkeypatch.delenv("MUTAUI_SELF_TEST_HISTORY_PATH", raising=False)
    monkeypatch.delenv("MUTAUI_SELF_TEST_EXPECT_RECOVERED_THEME", raising=False)
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(
        ctypes,
        "windll",
        SimpleNamespace(
            shell32=SimpleNamespace(
                SetCurrentProcessExplicitAppUserModelID=lambda value: events.append(
                    ("app-id", value)
                )
            )
        ),
        raising=False,
    )
    monkeypatch.setattr(app, "_prepare_profile_data", lambda: None)
    monkeypatch.setattr(
        app,
        "_QApplication",
        lambda *_: SimpleNamespace(
            setApplicationName=lambda *_: None,
            setOrganizationName=lambda *_: None,
            setQuitOnLastWindowClosed=lambda *_: None,
            processEvents=lambda: events.append("events"),
        ),
    )

    def render_failure():
        raise RuntimeError("fixture render failure")

    def drain(timeout):
        assert timeout == 8_000
        assert events[-3:] == ["stop-timer", "stop-metric", "stop-tail"]
        events.append("drained")
        return True

    window = SimpleNamespace(
        show=render_failure,
        timer=SimpleNamespace(stop=lambda: events.append("stop-timer")),
        metric_timer=SimpleNamespace(stop=lambda: events.append("stop-metric")),
        tail_timer=SimpleNamespace(stop=lambda: events.append("stop-tail")),
        pool=SimpleNamespace(waitForDone=drain),
        history=SimpleNamespace(close=lambda: events.append("history-closed")),
        close=lambda: events.append("window-closed"),
        pending_action=True,
    )
    monkeypatch.setattr(app, "MainWindow", lambda **_: window)
    monkeypatch.setattr(
        os, "_exit", lambda *_: pytest.fail("finished workers require ordinary cleanup")
    )

    assert app._run_gui(LaunchCommand("focus", self_test=True)) == 1
    assert events[-4:] == ["events", "window-closed", "history-closed", "events"]
    assert (
        ("app-id", "MutagenControl.Desktop") in events
        if platform == "win32"
        else "app-id" not in events
    )
    assert not window.pending_action and window._shutdown_pending and window._allow_exit
    assert "fixture render failure" in log.read_text()
    assert "OK:" not in log.read_text()
