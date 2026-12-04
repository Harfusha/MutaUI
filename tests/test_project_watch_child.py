from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from mutaui.ui.project_watch_process import ProjectWatchProcess

_MAX_MESSAGE_BYTES = 4096


def _run_event_loop(loop: QEventLoop, timeout_ms: int) -> None:
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    timeout.start(timeout_ms)
    try:
        loop.exec()
    finally:
        timeout.stop()


def test_app_source_entrypoint_starts_without_pythonpath(tmp_path):
    root = Path(__file__).resolve().parents[1]
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    result = subprocess.run(
        [sys.executable, str(root / "app.py"), "--version"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout.strip()


_ENTRYPOINT = "-m"


class WatchChild:
    def __init__(self, path: Path, payload: bytes) -> None:
        root = Path(__file__).resolve().parents[1]
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join([str(root / "src"), env.get("PYTHONPATH", "")])
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
        self.process = subprocess.Popen(
            [
                sys.executable,
                _ENTRYPOINT,
                "mutaui.ui.project_watch_child",
                "--watcher-supervisor=v1",
            ],
            cwd=root.parent,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert self.process.stdin is not None
        self.lines: queue.Queue[bytes | None] = queue.Queue()
        self.stdout_thread = threading.Thread(target=self._read_stdout, daemon=True)
        self.stdout_thread.start()
        request = (
            payload
            or json.dumps(
                {
                    "v": 1,
                    "generation": 1,
                    "file": str(path),
                    "directory": str(path.parent),
                },
                separators=(",", ":"),
            ).encode()
            + b"\n"
        )
        self.process.stdin.write(request)
        self.process.stdin.flush()

    def _read_stdout(self) -> None:
        assert self.process.stdout is not None
        while line := self.process.stdout.readline(_MAX_MESSAGE_BYTES + 1):
            self.lines.put(line)
        self.lines.put(None)

    def event(self, timeout: float = 8) -> dict[str, Any]:
        line = self.lines.get(timeout=timeout)
        if line is None:
            assert self.process.stderr is not None
            raise AssertionError(
                f"child exited with {self.process.poll()}: "
                f"{self.process.stderr.read().decode(errors='replace')}"
            )
        assert len(line) <= _MAX_MESSAGE_BYTES
        assert line.endswith(b"\n")
        return json.loads(line)

    def drain(self, duration: float) -> list[dict[str, Any]]:
        deadline = time.monotonic() + duration
        received = []
        while time.monotonic() < deadline:
            try:
                received.append(self.event(max(0.01, deadline - time.monotonic())))
            except queue.Empty:
                break
        return received

    def stop(self) -> bytes:
        if self.process.poll() is None:
            assert self.process.stdin is not None
            self.process.stdin.close()
        self.process.wait(timeout=2)
        self.stdout_thread.join(timeout=2)
        assert not self.stdout_thread.is_alive()
        assert self.process.stderr is not None
        return self.process.stderr.read()


def _request(path: Path) -> bytes:
    return (
        json.dumps(
            {
                "v": 1,
                "generation": 12,
                "file": str(path),
                "directory": str(path.parent),
            },
            separators=(",", ":"),
        ).encode()
        + b"\n"
    )


def test_watch_child_ready_atomic_replace_rearms_file_and_stdout_is_json(tmp_path):
    project = tmp_path / "project with spaces & ampersand.yml"
    project.write_text("old", encoding="utf-8")
    child = WatchChild(project, _request(project))
    try:
        assert child.event() == {"v": 1, "generation": 12, "event": "ready"}

        staged = tmp_path / "replacement.yml"
        staged.write_text("replacement", encoding="utf-8")
        replace_deadline = time.monotonic() + 2
        while True:
            try:
                os.replace(staged, project)
                break
            except PermissionError:
                if os.name != "nt" or time.monotonic() >= replace_deadline:
                    raise
                # Windows scanners can briefly deny atomic replacement on hosted runners.
                time.sleep(0.025)
        assert child.event() == {"v": 1, "generation": 12, "event": "changed"}
        child.drain(0.2)

        project.write_text("in-place after replace", encoding="utf-8")
        assert child.event() == {"v": 1, "generation": 12, "event": "changed"}
    finally:
        stderr = child.stop()
    assert stderr == b""


@pytest.mark.parametrize(
    "mutate",
    [
        lambda value: value.update(v=True),
        lambda value: value.update(generation=True),
        lambda value: value.update(file="relative.yml"),
        lambda value: value.update(directory="/unrelated"),
        lambda value: value.update(extra="rejected"),
    ],
)
def test_watch_child_rejects_invalid_request_without_logging(tmp_path, mutate):
    project = tmp_path / "project.yml"
    request = {
        "v": 1,
        "generation": 1,
        "file": str(project),
        "directory": str(project.parent),
    }
    mutate(request)
    child = WatchChild(project, json.dumps(request).encode() + b"\n")
    assert child.process.wait(timeout=20) != 0
    child.stdout_thread.join(timeout=2)
    assert child.lines.get_nowait() is None
    assert child.stop() == b""


def test_watch_child_rejects_oversized_request_without_echo_or_log(tmp_path):
    child = WatchChild(tmp_path / "project.yml", b"x" * (_MAX_MESSAGE_BYTES + 1) + b"\n")
    assert child.process.wait(timeout=20) != 0
    child.stdout_thread.join(timeout=2)
    assert child.lines.get_nowait() is None
    assert child.stop() == b""


def test_watch_child_has_bounded_process_shutdown(tmp_path):
    project = tmp_path / "project.yml"
    project.write_text("fixture", encoding="utf-8")
    child = WatchChild(project, _request(project))
    assert child.event() == {"v": 1, "generation": 12, "event": "ready"}
    started = time.monotonic()
    assert child.stop() == b""
    assert time.monotonic() - started < 2


def test_parent_death_kills_leaf_while_add_path_holds_gil(tmp_path):
    project = tmp_path / "project.yml"
    project.write_text("fixture", encoding="utf-8")
    entered = tmp_path / "entered"
    root = Path(__file__).resolve().parents[1]
    probe_dir = tmp_path / "gil_probe"
    probe_dir.mkdir()
    (probe_dir / "sitecustomize.py").write_text(
        "import ctypes, os\n"
        "from pathlib import Path\n"
        "from PySide6.QtCore import QFileSystemWatcher\n"
        "original = QFileSystemWatcher.addPath\n"
        "def blocked(self, path):\n"
        "    Path(os.environ['WATCH_ENTERED']).write_text(str(os.getpid()))\n"
        "    if os.name == 'nt': ctypes.PyDLL('kernel32').Sleep(30000)\n"
        "    else: ctypes.PyDLL(None).sleep(30)\n"
        "    return original(self, path)\n"
        "QFileSystemWatcher.addPath = blocked\n",
        encoding="utf-8",
    )
    entrypoint = [sys.executable, "-m", "mutaui.ui.project_watch_child", "--watcher-supervisor=v1"]
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(probe_dir), str(root / "src"), env.get("PYTHONPATH", "")]
    )
    env["WATCH_ENTERED"] = str(entered)
    request = _request(project).decode()
    parent_code = f"""
import os, subprocess, sys, time
from pathlib import Path
supervisor = subprocess.Popen({entrypoint!r}, stdin=subprocess.PIPE,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=os.environ.copy())
supervisor.stdin.write({request!r}.encode())
supervisor.stdin.flush()
deadline = time.monotonic() + 10
marker = Path({str(entered)!r})
while not marker.exists() and time.monotonic() < deadline:
    time.sleep(.01)
os._exit(0 if marker.exists() else 3)
"""
    parent = subprocess.Popen([sys.executable, "-c", parent_code], env=env)
    try:
        parent.wait(timeout=12)
        assert parent.returncode == 0
        pid = int(entered.read_text())
        deadline = time.monotonic() + 8
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            kernel32.WaitForSingleObject.restype = wintypes.DWORD
            kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
            handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
            if not handle:
                assert ctypes.get_last_error() == 87, (
                    "OpenProcess failed for a reason other than the child already exiting"
                )
                return
            try:
                assert kernel32.WaitForSingleObject(handle, 8000) == 0, (
                    "orphan watcher survived parent death"
                )
            finally:
                kernel32.CloseHandle(handle)
        else:
            while time.monotonic() < deadline:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.05)
            else:
                pytest.fail("orphan watcher survived parent death")
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait(timeout=2)


def test_app_shutdown_reaps_leaf_blocked_inside_add_path(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    project = tmp_path / "project.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    entered = tmp_path / "entered"
    probe_dir = tmp_path / "gil_probe"
    probe_dir.mkdir()
    (probe_dir / "sitecustomize.py").write_text(
        "import ctypes, os\n"
        "from pathlib import Path\n"
        "from PySide6.QtCore import QFileSystemWatcher\n"
        "original = QFileSystemWatcher.addPath\n"
        "def blocked(self, path):\n"
        "    Path(os.environ['WATCH_ENTERED']).write_text(str(os.getpid()))\n"
        "    ctypes.PyDLL('kernel32').Sleep(30000) if os.name == 'nt' else ctypes.PyDLL(None).sleep(30)\n"
        "    return original(self, path)\n"
        "QFileSystemWatcher.addPath = blocked\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PYTHONPATH", str(probe_dir))
    monkeypatch.setenv("WATCH_ENTERED", str(entered))
    watcher = ProjectWatchProcess(app, startup_timeout_ms=15000)
    manager_id = id(watcher)
    assert watcher in getattr(app, "_project_watch_processes", set())
    watcher.set_path(project)
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: loop.quit() if entered.exists() else None)
    timer.start()
    try:
        _run_event_loop(loop, 10000)
    finally:
        timer.stop()
    assert entered.exists(), "isolated watcher never reached the blocked addPath call"

    closed: list[bool] = []
    watcher.finished.connect(lambda: (closed.append(True), loop.quit()))
    watcher.close()
    _run_event_loop(loop, 5000)
    assert closed, "application shutdown did not finish watcher cleanup"
    assert not any(
        id(manager) == manager_id for manager in getattr(app, "_project_watch_processes", set())
    )


def test_destroyed_viewer_reaps_leaf_blocked_inside_add_path(tmp_path, monkeypatch):
    from shiboken6 import isValid

    from mutaui.ui.project_viewer import NativeProjectViewerDialog

    app = QApplication.instance() or QApplication([])
    project = tmp_path / "project.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    entered = tmp_path / "entered"
    probe_dir = tmp_path / "gil_probe"
    probe_dir.mkdir()
    (probe_dir / "sitecustomize.py").write_text(
        "import ctypes, os\n"
        "from pathlib import Path\n"
        "from PySide6.QtCore import QFileSystemWatcher\n"
        "original = QFileSystemWatcher.addPath\n"
        "def blocked(self, path):\n"
        "    Path(os.environ['WATCH_ENTERED']).write_text(str(os.getpid()))\n"
        "    ctypes.PyDLL('kernel32').Sleep(30000) if os.name == 'nt' else ctypes.PyDLL(None).sleep(30)\n"
        "    return original(self, path)\n"
        "QFileSystemWatcher.addPath = blocked\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PYTHONPATH", str(probe_dir))
    monkeypatch.setenv("WATCH_ENTERED", str(entered))
    dialog = NativeProjectViewerDialog(project)
    manager = dialog._watch_process
    manager_id = id(manager)
    assert manager in getattr(app, "_project_watch_processes", set())
    closed: list[bool] = []
    loop = QEventLoop()
    manager.finished.connect(lambda: (closed.append(True), loop.quit()))

    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: loop.quit() if entered.exists() else None)
    timer.start()
    try:
        _run_event_loop(loop, 10000)
    finally:
        timer.stop()
    assert entered.exists(), "isolated watcher never reached the blocked addPath call"

    dialog.deleteLater()
    QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)
    assert not isValid(dialog)
    assert manager._closed
    _run_event_loop(loop, 5000)
    assert closed, "destroying the viewer did not finish its watcher process"
    assert not any(
        id(candidate) == manager_id for candidate in getattr(app, "_project_watch_processes", set())
    )
    leaf_pid = int(entered.read_text(encoding="utf-8"))
    deadline = time.monotonic() + 8
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel32.OpenProcess(0x00100000, False, leaf_pid)  # SYNCHRONIZE
        if handle:
            try:
                assert kernel32.WaitForSingleObject(handle, 8000) == 0
            finally:
                kernel32.CloseHandle(handle)
        else:
            assert ctypes.get_last_error() == 87
    else:
        while time.monotonic() < deadline:
            try:
                os.kill(leaf_pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            pytest.fail("destroying the viewer left its blocked leaf process alive")


@pytest.mark.skipif(os.name != "nt", reason="Windows stdio HANDLE contract")
@pytest.mark.parametrize("input_stream", [True, False])
def test_pythonw_stdio_duplicates_full_width_handle_without_closing_original(
    monkeypatch, input_stream
):
    import ctypes
    from ctypes import wintypes

    from mutaui.ui import project_watch_child

    inherited = 0x1_2345_6789
    duplicate = 0x2_3456_789A
    calls: dict[str, Any] = {}
    sentinel = object()

    class FakeFunction:
        def __init__(self, callback):
            self.callback = callback
            self.argtypes = None
            self.restype = None

        def __call__(self, *args):
            return self.callback(*args)

    get_std_handle = FakeFunction(lambda std_id: (calls.update(std_id=std_id), inherited)[1])
    get_current_process = FakeFunction(lambda: 0x7FFF)
    close_handle = FakeFunction(lambda handle: calls.setdefault("closed_handle", handle))

    def duplicate_handle(*args):
        calls["duplicate_args"] = args
        args[3]._obj.value = duplicate
        return True

    duplicate_handle_fn = FakeFunction(duplicate_handle)
    kernel32 = SimpleNamespace(
        GetStdHandle=get_std_handle,
        GetCurrentProcess=get_current_process,
        DuplicateHandle=duplicate_handle_fn,
        CloseHandle=close_handle,
    )
    fake_crt = SimpleNamespace(
        open_osfhandle=lambda handle, flags: calls.update(open_handle=handle, flags=flags) or 123
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_args, **_kwargs: kernel32)
    monkeypatch.setitem(sys.modules, "msvcrt", fake_crt)
    monkeypatch.setattr(project_watch_child.sys, "stdin", None)
    monkeypatch.setattr(project_watch_child.sys, "stdout", None)
    monkeypatch.setattr(project_watch_child.os, "fdopen", lambda *_args, **_kwargs: sentinel)

    assert project_watch_child._stdio_binary(input_stream=input_stream) is sentinel
    assert calls["std_id"] == wintypes.DWORD(-10 if input_stream else -11).value
    assert calls["open_handle"] == duplicate
    assert calls["duplicate_args"][1] == inherited
    assert calls["duplicate_args"][5] is False
    assert "closed_handle" not in calls
    assert get_std_handle.restype is wintypes.HANDLE
    assert get_current_process.restype is wintypes.HANDLE
    assert duplicate_handle_fn.restype is wintypes.BOOL


@pytest.mark.skipif(os.name != "nt", reason="Windows stdio HANDLE contract")
def test_pythonw_stdio_rejects_pointer_width_invalid_handle(monkeypatch):
    import ctypes
    from ctypes import wintypes

    from mutaui.ui import project_watch_child

    class FakeFunction:
        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    duplicate_called = False

    def duplicate_handle(*_args):
        nonlocal duplicate_called
        duplicate_called = True
        return True

    kernel32 = SimpleNamespace(
        GetStdHandle=FakeFunction(lambda _std_id: ctypes.c_void_p(-1).value),
        GetCurrentProcess=FakeFunction(lambda: 0x7FFF),
        DuplicateHandle=FakeFunction(duplicate_handle),
        CloseHandle=FakeFunction(lambda _handle: True),
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_args, **_kwargs: kernel32)
    monkeypatch.setattr(project_watch_child.sys, "stdin", None)
    monkeypatch.setattr(project_watch_child.sys, "stdout", None)
    with pytest.raises(OSError, match="stdio pipe unavailable"):
        project_watch_child._stdio_binary(input_stream=True)
    assert not duplicate_called
    assert wintypes.HANDLE(-1).value == ctypes.c_void_p(-1).value
