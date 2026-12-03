from __future__ import annotations

import ctypes
import io
import json
import os
import signal
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, QProcess, QTimer

from mutaui.ui import project_watch_child as child
from mutaui.ui.project_watch_process import ProjectWatchProcess, _ProcessState


def _read(raw: bytes, monkeypatch: pytest.MonkeyPatch, *, pipe_state: str = "closed") -> object:
    monkeypatch.setattr(child, "_input_pipe_state", lambda _stream: pipe_state)
    return child._read_request(io.BytesIO(raw))


def _request(base_directory: Path, **updates: object) -> bytes:
    value: dict[str, object] = {
        "v": 1,
        "generation": 3,
        "file": str(base_directory / "config.yaml"),
        "directory": str(base_directory),
    }
    value.update(updates)
    return json.dumps(value, separators=(",", ":")).encode() + b"\n"


def test_request_parser_accepts_only_one_complete_valid_message(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    request = _request(tmp_path)
    assert _read(request, monkeypatch) == (3, str(tmp_path / "config.yaml"), str(tmp_path))
    assert _read(request[:-1], monkeypatch) is None
    assert _read(request + request, monkeypatch, pipe_state="data") is None
    assert _read(b"not-json\n", monkeypatch) is None
    duplicate = request.replace(b'"v":1,', b'"v":1,"v":1,')
    assert _read(duplicate, monkeypatch) is None
    assert _read(b"\xff\n", monkeypatch) is None


@pytest.mark.parametrize(
    "updates",
    [
        {"v": True},
        {"v": 2},
        {"generation": True},
        {"generation": 0},
        {"generation": 2**63},
        {"file": ""},
        {"directory": ""},
        {"file": "relative/config.yaml"},
        {"directory": "relative"},
        {"directory": "/tmp"},
        {"file_nul": True},
        {"extra": "unexpected"},
    ],
)
def test_request_parser_rejects_invalid_schema_and_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, updates: dict[str, object]
) -> None:
    if updates.pop("file_nul", False):
        updates["file"] = str(tmp_path / "\u0000.yaml")
    assert _read(_request(tmp_path, **updates), monkeypatch) is None


def test_request_parser_rejects_oversize_or_multiple_pending_input(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    assert _read(b"x" * (child._MAX_MESSAGE_BYTES + 1), monkeypatch) is None

    monkeypatch.setattr(child, "_input_pipe_state", lambda _stream: "data")
    assert child._read_request(io.BytesIO(_request(tmp_path))) is None

    monkeypatch.setattr(child, "_input_pipe_state", lambda _stream: "error")
    assert child._read_request(io.BytesIO(_request(tmp_path))) is None


def test_pipe_state_distinguishes_open_data_and_closed_pipes() -> None:
    read_fd, write_fd = os.pipe()
    stream = os.fdopen(read_fd, "rb", buffering=0)
    try:
        assert child._input_pipe_state(stream) == "open"
        os.write(write_fd, b"request")
        assert child._input_pipe_state(stream) == "data"
    finally:
        stream.close()
        os.close(write_fd)

    read_fd, write_fd = os.pipe()
    os.close(write_fd)
    with os.fdopen(read_fd, "rb", buffering=0) as closed_stream:
        assert child._input_pipe_state(closed_stream) == "closed"


def test_emit_is_compact_bounded_json_and_rejects_oversize_event() -> None:
    output = io.BytesIO()
    child._emit(output, 9, "ready")
    assert json.loads(output.getvalue()) == {"v": 1, "generation": 9, "event": "ready"}
    assert b" " not in output.getvalue()

    with pytest.raises(ValueError, match="event exceeds protocol limit"):
        child._emit(output, 9, "x" * child._MAX_MESSAGE_BYTES)


def test_stdio_binary_uses_existing_binary_buffer_and_fails_closed_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = io.BytesIO()
    monkeypatch.setattr(child.sys, "stdout", type("TextStream", (), {"buffer": stream})())
    assert child._stdio_binary(input_stream=False) is stream

    monkeypatch.setattr(child.sys, "stdin", None)
    if os.name == "nt":

        class ApiFunction:
            argtypes: object = None
            restype: object = None

            def __call__(self, *_args: object) -> int:
                return 0

        class Kernel32:
            GetStdHandle = ApiFunction()
            GetCurrentProcess = ApiFunction()
            DuplicateHandle = ApiFunction()
            CloseHandle = ApiFunction()

        monkeypatch.setattr(ctypes, "WinDLL", lambda *_args, **_kwargs: Kernel32())
    with pytest.raises(OSError, match="stdio pipe unavailable"):
        child._stdio_binary(input_stream=True)


def test_private_entrypoint_dispatches_only_exact_private_modes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(child, "run_watch_child", lambda: calls.append("supervisor") or 7)
    monkeypatch.setattr(child, "run_watch_leaf", lambda: calls.append("leaf") or 8)

    assert child.run_private_entrypoint(["--watcher-supervisor=v1"]) == 7
    assert child.run_private_entrypoint(["--watcher-leaf=v1"]) == 8
    assert child.run_private_entrypoint(["--watcher-supervisor=v2"]) is None
    assert child.run_private_entrypoint(["--watcher-leaf=v1", "extra"]) is None
    assert calls == ["supervisor", "leaf"]


def test_leaf_watch_rearms_removed_file_and_quits_when_rearm_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    events: list[str] = []

    class App:
        def __init__(self, _args: list[str]) -> None:
            self.quit_called = False

        def quit(self) -> None:
            self.quit_called = True

        def exec(self) -> int:
            directory_callback(str(tmp_path))
            return 0

    class Watcher:
        def __init__(self) -> None:
            self.files_added: list[str] = []
            self.watched_files = [str(tmp_path / "config.yaml")]
            self.fileChanged = Signal()
            self.directoryChanged = Signal()

        def addPath(self, value: str) -> bool:
            self.files_added.append(value)
            return not (value == str(tmp_path / "config.yaml") and len(self.files_added) > 2)

        def files(self) -> list[str]:
            return self.watched_files

    class Signal:
        def connect(self, callback: object) -> None:
            self.callback = callback

    app_box: list[App] = []
    watcher_box: list[Watcher] = []

    def app_factory(args: list[str]) -> App:
        app = App(args)
        app_box.append(app)
        return app

    def watcher_factory() -> Watcher:
        watcher = Watcher()
        watcher_box.append(watcher)
        return watcher

    class Output:
        def write(self, data: bytes) -> None:
            events.append(json.loads(data)["event"])

        def flush(self) -> None:
            return None

    request = _request(tmp_path)
    monkeypatch.setattr(
        child,
        "_stdio_binary",
        lambda *, input_stream: io.BytesIO(request) if input_stream else Output(),
    )
    monkeypatch.setattr(child, "_input_pipe_state", lambda _stream: "closed")
    monkeypatch.setattr(child, "_arm_linux_parent_death", lambda _pid: None)
    monkeypatch.setattr(child, "qInstallMessageHandler", lambda _handler: None)
    monkeypatch.setattr(child, "QCoreApplication", app_factory)
    monkeypatch.setattr(child, "QFileSystemWatcher", watcher_factory)

    def directory_callback(_path: str) -> None:
        watcher_box[0].watched_files.clear()
        watcher_box[0].directoryChanged.callback(_path)

    assert child.run_watch_leaf() == 0
    assert events == ["ready", "changed", "error"]
    assert app_box[0].quit_called
    assert watcher_box[0].files_added == [
        str(tmp_path),
        str(tmp_path / "config.yaml"),
        str(tmp_path / "config.yaml"),
    ]


@pytest.mark.parametrize("failure", ["directory", "file", "ready-output"])
def test_leaf_rejects_initial_watch_failure_and_broken_stdout(
    failure: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[str] = []

    class Signal:
        def connect(self, callback: object) -> None:
            self.callback = callback

    class App:
        def __init__(self, _args: list[str]) -> None:
            self.quit_called = False
            self.exec_called = False

        def quit(self) -> None:
            self.quit_called = True

        def exec(self) -> int:
            self.exec_called = True
            return 0

    class Watcher:
        def __init__(self) -> None:
            self.fileChanged = Signal()
            self.directoryChanged = Signal()
            self.add_calls = 0

        def addPath(self, _path: str) -> bool:
            self.add_calls += 1
            return failure == "ready-output" or self.add_calls != (
                1 if failure == "directory" else 2
            )

        def files(self) -> list[str]:
            return [str(tmp_path / "config.yaml")]

    class Output:
        def write(self, data: bytes) -> None:
            if failure == "ready-output":
                raise OSError("pipe closed")
            events.append(json.loads(data)["event"])

        def flush(self) -> None:
            return None

    app = App([])
    watcher = Watcher()
    request = _request(tmp_path)
    monkeypatch.setattr(
        child,
        "_stdio_binary",
        lambda *, input_stream: io.BytesIO(request) if input_stream else Output(),
    )
    monkeypatch.setattr(child, "_input_pipe_state", lambda _stream: "closed")
    monkeypatch.setattr(child, "_arm_linux_parent_death", lambda _pid: None)
    monkeypatch.setattr(child, "qInstallMessageHandler", lambda _handler: None)
    monkeypatch.setattr(child, "QCoreApplication", lambda _args: app)
    monkeypatch.setattr(child, "QFileSystemWatcher", lambda: watcher)

    assert child.run_watch_leaf() == 2
    assert not app.exec_called
    if failure == "ready-output":
        assert app.quit_called
        assert events == []
        assert watcher.add_calls == 2
    else:
        assert events == ["error"]
        assert watcher.add_calls == (1 if failure == "directory" else 2)


def test_supervisor_relays_leaf_event_and_returns_leaf_status(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    event = b'{"v":1,"generation":3,"event":"ready"}\n'

    class Input:
        def __init__(self) -> None:
            self.value = bytearray()

        def write(self, data: bytes) -> int:
            self.value.extend(data)
            return len(data)

        def close(self) -> None:
            return None

    class Leaf:
        def __init__(self) -> None:
            self.stdin = Input()
            self.stdout = io.BytesIO(event)
            self.returncode = 6
            self.killed = False

        def poll(self) -> int:
            return self.returncode

        def wait(self) -> int:
            return self.returncode

        def kill(self) -> None:
            self.killed = True

    leaf = Leaf()
    output = io.BytesIO()
    request = _request(tmp_path)
    pipe_checks = 0
    relay_threads: list[threading.Thread] = []
    thread_factory = threading.Thread

    def pipe_state(_stream: object) -> str:
        nonlocal pipe_checks
        pipe_checks += 1
        return "closed" if pipe_checks == 1 else "open"

    def track_thread(*args: object, **kwargs: object) -> threading.Thread:
        thread = thread_factory(*args, **kwargs)
        relay_threads.append(thread)
        return thread

    monkeypatch.setattr(
        child,
        "_stdio_binary",
        lambda *, input_stream: io.BytesIO(request) if input_stream else output,
    )
    monkeypatch.setattr(child, "_input_pipe_state", pipe_state)
    monkeypatch.setattr(child, "_arm_linux_parent_death", lambda _pid: None)
    monkeypatch.setattr(child.subprocess, "Popen", lambda *_args, **_kwargs: leaf)
    monkeypatch.setattr(child.threading, "Thread", track_thread)
    monkeypatch.setattr(child.os, "setsid", lambda: None, raising=False)
    monkeypatch.setattr(child.signal, "signal", lambda *_args: None)

    assert child.run_watch_child() == 6
    assert json.loads(leaf.stdin.value) == {
        "v": 1,
        "generation": 3,
        "file": str(tmp_path / "config.yaml"),
        "directory": str(tmp_path),
    }
    assert output.getvalue() == event
    assert not leaf.killed
    relay_threads[0].join(timeout=1)
    assert not relay_threads[0].is_alive()


def test_supervisor_returns_clean_error_when_leaf_cannot_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    request = _request(tmp_path)
    monkeypatch.setattr(
        child,
        "_stdio_binary",
        lambda *, input_stream: io.BytesIO(request),
    )
    monkeypatch.setattr(child, "_input_pipe_state", lambda _stream: "closed")
    monkeypatch.setattr(child, "_arm_linux_parent_death", lambda _pid: None)
    monkeypatch.setattr(
        child.subprocess,
        "Popen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("executable unavailable")),
    )
    monkeypatch.setattr(child.os, "setsid", lambda: None, raising=False)
    monkeypatch.setattr(child.signal, "signal", lambda *_args: None)

    assert child.run_watch_child() == 2


@pytest.mark.parametrize(
    ("leaf_output", "broken_parent_output"),
    [
        (b"x" * (child._MAX_MESSAGE_BYTES + 1) + b"\n", False),
        (b'{"v":1,"generation":3,"event":"ready"}', False),
        (b'{"v":1,"generation":3,"event":"ready"}\n', True),
    ],
)
def test_supervisor_kills_leaf_on_bad_event_or_disconnected_parent(
    leaf_output: bytes,
    broken_parent_output: bool,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class Input:
        def write(self, _data: bytes) -> int:
            return 0

        def close(self) -> None:
            return None

    class Leaf:
        def __init__(self) -> None:
            self.stdin = Input()
            self.stdout = io.BytesIO(leaf_output)
            self.returncode = -9
            self.killed = False
            self.waited = False

        def poll(self) -> None:
            return None

        def wait(self) -> int:
            self.waited = True
            return self.returncode

        def kill(self) -> None:
            self.killed = True

    class Output:
        def write(self, _data: bytes) -> None:
            if broken_parent_output:
                raise OSError("parent pipe closed")

        def flush(self) -> None:
            return None

    leaf = Leaf()
    request = _request(tmp_path)
    pipe_checks = 0
    relay_threads: list[threading.Thread] = []
    thread_factory = threading.Thread

    def pipe_state(_stream: object) -> str:
        nonlocal pipe_checks
        pipe_checks += 1
        return "closed" if pipe_checks == 1 else "open"

    def track_thread(*args: object, **kwargs: object) -> threading.Thread:
        thread = thread_factory(*args, **kwargs)
        relay_threads.append(thread)
        return thread

    monkeypatch.setattr(
        child,
        "_stdio_binary",
        lambda *, input_stream: io.BytesIO(request) if input_stream else Output(),
    )
    monkeypatch.setattr(child, "_input_pipe_state", pipe_state)
    monkeypatch.setattr(child, "_arm_linux_parent_death", lambda _pid: None)
    monkeypatch.setattr(child.subprocess, "Popen", lambda *_args, **_kwargs: leaf)
    monkeypatch.setattr(child.threading, "Thread", track_thread)
    monkeypatch.setattr(child.os, "setsid", lambda: None, raising=False)
    monkeypatch.setattr(child.signal, "signal", lambda *_args: None)

    assert child.run_watch_child() == 2
    assert leaf.killed and leaf.waited
    relay_threads[0].join(timeout=1)
    assert not relay_threads[0].is_alive()


@pytest.mark.parametrize(("state_after_request", "status"), [("closed", 0), ("error", 2)])
def test_supervisor_stops_leaf_when_parent_input_closes_or_errors(
    state_after_request: str,
    status: int,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class Input:
        def write(self, _data: bytes) -> int:
            return 0

        def close(self) -> None:
            return None

    class Leaf:
        stdin = Input()
        stdout = io.BytesIO()
        killed = False
        waited = False
        returncode = 0

        def poll(self) -> None:
            return None

        def wait(self) -> int:
            self.waited = True
            return self.returncode

        def kill(self) -> None:
            self.killed = True

    leaf = Leaf()
    request = _request(tmp_path)
    checks = 0
    monkeypatch.setattr(
        child,
        "_stdio_binary",
        lambda *, input_stream: io.BytesIO(request) if input_stream else io.BytesIO(),
    )

    def pipe_state(_stream: object) -> str:
        nonlocal checks
        checks += 1
        return "closed" if checks == 1 else state_after_request

    monkeypatch.setattr(child, "_input_pipe_state", pipe_state)
    monkeypatch.setattr(child, "_arm_linux_parent_death", lambda _pid: None)
    monkeypatch.setattr(child.subprocess, "Popen", lambda *_args, **_kwargs: leaf)
    monkeypatch.setattr(child.os, "setsid", lambda: None, raising=False)
    monkeypatch.setattr(child.signal, "signal", lambda *_args: None)

    assert child.run_watch_child() == status
    assert leaf.killed and leaf.waited


def test_linux_parent_death_setup_is_noop_off_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(child.sys, "platform", "win32")
    child._arm_linux_parent_death(os.getpid())


def test_linux_parent_death_setup_surfaces_prctl_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    class Prctl:
        argtypes: object = None
        restype: object = None

        def __call__(self, *_args: object) -> int:
            return -1

    class LibC:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            self.prctl = Prctl()

    monkeypatch.setattr("ctypes.CDLL", LibC)
    monkeypatch.setattr(child.sys, "platform", "linux")
    monkeypatch.setattr(signal, "SIGKILL", 9, raising=False)
    monkeypatch.setattr(os, "getppid", lambda: 1)
    with pytest.raises(OSError, match="PR_SET_PDEATHSIG failed"):
        child._arm_linux_parent_death(1)


@pytest.mark.parametrize("parent_changed", [False, True])
def test_linux_parent_death_setup_kills_child_if_parent_changed(
    monkeypatch: pytest.MonkeyPatch, parent_changed: bool
) -> None:
    class Prctl:
        argtypes: object = None
        restype: object = None

        def __call__(self, *_args: object) -> int:
            return 0

    class LibC:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            self.prctl = Prctl()

    monkeypatch.setattr("ctypes.CDLL", LibC)
    monkeypatch.setattr(child.sys, "platform", "linux")
    monkeypatch.setattr(signal, "SIGKILL", 9, raising=False)
    monkeypatch.setattr(child.os, "getppid", lambda: 2 if parent_changed else 1)
    kills: list[tuple[int, int]] = []

    def kill(pid: int, sig: int) -> None:
        kills.append((pid, sig))
        raise RuntimeError("child terminated")

    monkeypatch.setattr(child.os, "kill", kill)
    if parent_changed:
        with pytest.raises(RuntimeError, match="child terminated"):
            child._arm_linux_parent_death(1)
        assert kills == [(os.getpid(), 9)]
    else:
        child._arm_linux_parent_death(1)
        assert kills == []


def test_close_without_children_finishes_once_and_unregisters() -> None:
    parent = QObject()
    parent._project_watch_processes = "invalid registry"
    manager = ProjectWatchProcess(parent, launch_prefix=["unused"])
    finished: list[bool] = []
    manager.finished.connect(lambda: finished.append(True))

    manager.close()
    manager.close()

    assert finished == [True]
    assert manager._closed
    assert parent._project_watch_processes == set()
    assert manager.set_path("ignored.yaml") == 0


@pytest.mark.parametrize(
    "message",
    [
        None,
        [],
        {"v": True, "generation": 4, "event": "ready"},
        {"v": 1, "generation": True, "event": "ready"},
        {"v": 1, "generation": 3, "event": "ready"},
        {"v": 1, "generation": 4, "event": "ready", "extra": 1},
    ],
)
def test_process_message_rejects_bad_envelopes_and_releases_process(
    message: object,
) -> None:
    manager = ProjectWatchProcess(launch_prefix=["unused"])
    manager._generation = 4
    process = QProcess(manager)
    state = _ProcessState(4, QTimer(process), bytearray())
    manager._processes[process] = state
    failed: list[int] = []
    manager.failed.connect(failed.append)

    manager._message(process, message)

    assert failed == [4]
    assert process not in manager._processes


def test_process_message_requires_ready_before_change_and_only_fails_once() -> None:
    manager = ProjectWatchProcess(launch_prefix=["unused"])
    manager._generation = 2
    process = QProcess(manager)
    state = _ProcessState(2, QTimer(process), bytearray())
    manager._processes[process] = state
    failed: list[int] = []
    manager.failed.connect(failed.append)

    manager._message(process, {"v": 1, "generation": 2, "event": "changed"})

    assert failed == [2]
    assert process not in manager._processes


def test_process_stderr_limit_fails_at_first_byte_over_bound() -> None:
    class Process(QObject):
        chunks = [b"x" * 8192, b"private stderr"]

        def readAllStandardError(self) -> bytes:
            return self.chunks.pop(0)

        def state(self) -> QProcess.ProcessState:
            return QProcess.ProcessState.NotRunning

    manager = ProjectWatchProcess(launch_prefix=["unused"])
    manager._generation = 1
    process = Process(manager)
    state = _ProcessState(1, QTimer(process), bytearray())
    manager._processes[process] = state
    failed: list[int] = []
    manager.failed.connect(failed.append)

    manager._read_stderr(process)
    assert state.stderr_size == 8192
    assert failed == []
    manager._read_stderr(process)

    assert failed == [1]
    assert process not in manager._processes


def test_retired_process_callbacks_are_ignored() -> None:
    manager = ProjectWatchProcess(launch_prefix=["unused"])
    process = QProcess(manager)

    manager._read_stdout(process)
    manager._read_stderr(process)
    manager._fail(process)

    assert process not in manager._processes


def test_old_process_finish_does_not_fail_current_generation() -> None:
    manager = ProjectWatchProcess(launch_prefix=["unused"])
    manager._generation = 4
    process = QProcess(manager)
    manager._processes[process] = _ProcessState(3, QTimer(process), bytearray())
    failed: list[int] = []
    manager.failed.connect(failed.append)

    manager._process_finished(process)

    assert failed == []
    assert process not in manager._processes


def test_process_escalation_skips_child_that_already_exited() -> None:
    class Process(QObject):
        states = iter([QProcess.ProcessState.Running, QProcess.ProcessState.NotRunning])
        killed = False

        def state(self) -> QProcess.ProcessState:
            return next(self.states)

        def closeWriteChannel(self) -> None:
            pass

        def kill(self) -> None:
            self.killed = True

    manager = ProjectWatchProcess(launch_prefix=["unused"])
    process = Process()
    state = _ProcessState(1, QTimer(process), bytearray())
    manager._processes[process] = state

    manager._stop(process)
    assert state.kill_timer is not None
    state.kill_timer.timeout.emit()

    assert not process.killed
    manager._closed = True
    manager._process_finished(process)


def test_process_group_kill_unavailable_falls_back_to_child_kill(monkeypatch):
    class Process(QObject):
        killed = False

        def state(self) -> QProcess.ProcessState:
            return QProcess.ProcessState.Running

        def closeWriteChannel(self) -> None:
            pass

        def processId(self) -> int:
            return 42

        def kill(self) -> None:
            self.killed = True

    manager = ProjectWatchProcess(launch_prefix=["unused"])
    manager._grouped_supervisor = True
    process = Process()
    state = _ProcessState(1, QTimer(process), bytearray())
    manager._processes[process] = state
    monkeypatch.setattr(
        "mutaui.ui.project_watch_process.os",
        SimpleNamespace(name="posix", killpg=None),
    )

    manager._stop(process)
    assert state.kill_timer is not None
    state.kill_timer.timeout.emit()

    assert process.killed
    manager._closed = True
    manager._process_finished(process)


def test_process_close_waits_for_other_children_before_finishing() -> None:
    manager = ProjectWatchProcess(launch_prefix=["unused"])
    manager._closed = True
    first, second = QProcess(manager), QProcess(manager)
    manager._processes[first] = _ProcessState(1, QTimer(first), bytearray())
    manager._processes[second] = _ProcessState(2, QTimer(second), bytearray())
    finished: list[bool] = []
    manager.finished.connect(lambda: finished.append(True))

    manager._process_finished(first)

    assert first not in manager._processes
    assert second in manager._processes
    assert finished == []


def test_windows_job_termination_prevents_fallback_kill(monkeypatch):
    class Process(QObject):
        killed = False

        def state(self) -> QProcess.ProcessState:
            return QProcess.ProcessState.Running

        def closeWriteChannel(self) -> None:
            pass

        def kill(self) -> None:
            self.killed = True

    manager = ProjectWatchProcess(launch_prefix=["unused"])
    process = Process()
    state = _ProcessState(1, QTimer(process), bytearray(), job=123)
    manager._processes[process] = state
    terminated: list[int | None] = []
    monkeypatch.setattr("mutaui.ui.project_watch_process.os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(
        "mutaui.ui.project_watch_process._terminate_job",
        lambda handle: terminated.append(handle) or True,
    )
    monkeypatch.setattr("mutaui.ui.project_watch_process._close_job_handle", lambda _h: None)

    manager._stop(process)
    assert state.kill_timer is not None
    state.kill_timer.timeout.emit()

    assert terminated == [123]
    assert not process.killed
    manager._closed = True
    manager._process_finished(process)
