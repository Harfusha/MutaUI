from __future__ import annotations

import io
import json
import os
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QObject, QProcess, QTimer

from mutaui.ui import project_watch_child as child
from mutaui.ui import project_watch_process as watcher


@pytest.mark.parametrize(
    "line",
    [b"\n", b"not json\n", b"x" * (watcher._MAX_LINE + 1) + b"\n"],
    ids=["empty", "malformed", "overlong"],
)
def test_read_stdout_fails_on_empty_malformed_or_overlong_line(line: bytes) -> None:
    manager = watcher.ProjectWatchProcess(QObject(), launch_prefix=["unused"])

    class Process:
        def readAllStandardOutput(self) -> bytes:
            return line

    process = Process()
    failures: list[object] = []
    manager._processes[process] = SimpleNamespace(
        buffer=bytearray(), failed=False, stopping=False
    )
    manager._fail = failures.append

    manager._read_stdout(process)

    assert failures == [process]


def _request() -> bytes:
    return (
        json.dumps(
            {
                "v": 1,
                "generation": 3,
                "file": os.path.join(os.getcwd(), "config.yaml"),
                "directory": os.getcwd(),
            }
        ).encode()
        + b"\n"
    )


class _Leaf:
    def __init__(self, *, stdin: object | None = None, output: bytes = b"") -> None:
        self.stdin = stdin or io.BytesIO()
        self.stdout = io.BytesIO(output)
        self.killed = False
        self.waited = False
        self.returncode = -9

    def poll(self) -> None:
        return None

    def kill(self) -> None:
        self.killed = True

    def wait(self) -> int:
        self.waited = True
        return self.returncode


def _prepare_supervisor(monkeypatch: pytest.MonkeyPatch, leaf: _Leaf) -> None:
    monkeypatch.setattr(child, "_stdio_binary", lambda *, input_stream: io.BytesIO(_request()))
    monkeypatch.setattr(child, "_input_pipe_state", lambda _stream: "closed")
    monkeypatch.setattr(child, "_arm_linux_parent_death", lambda _pid: None)
    monkeypatch.setattr(child.subprocess, "Popen", lambda *_args, **_kwargs: leaf)
    monkeypatch.setattr(child.os, "setsid", lambda: None, raising=False)
    monkeypatch.setattr(child.signal, "signal", lambda *_args: None)


def test_supervisor_kills_and_waits_for_leaf_when_stdin_write_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BrokenInput:
        def write(self, _data: bytes) -> int:
            raise OSError("leaf stdin closed")

        def close(self) -> None:
            pass

    leaf = _Leaf(stdin=BrokenInput())
    _prepare_supervisor(monkeypatch, leaf)

    assert child.run_watch_child() == 2
    assert leaf.killed and leaf.waited


@pytest.mark.parametrize("failure", ["acquire", "write"])
def test_supervisor_kills_and_waits_for_leaf_when_parent_stdout_fails(
    failure: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    event = b'{"v":1,"generation":3,"event":"ready"}\n'
    leaf = _Leaf(output=event)
    _prepare_supervisor(monkeypatch, leaf)
    calls = 0

    class BrokenOutput:
        def write(self, _data: bytes) -> int:
            raise OSError("parent stdout closed")

        def flush(self) -> None:
            pass

    def stdio(*, input_stream: bool) -> object:
        nonlocal calls
        calls += 1
        if input_stream:
            return io.BytesIO(_request())
        if failure == "acquire":
            raise OSError("parent stdout unavailable")
        return BrokenOutput()

    monkeypatch.setattr(child, "_stdio_binary", stdio)
    monkeypatch.setattr(child, "_input_pipe_state", lambda _stream: "open")

    assert child.run_watch_child() == 2
    assert leaf.killed and leaf.waited
    assert calls == 2


def test_posix_group_kill_oserror_falls_back_to_process_kill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    QCoreApplication.instance() or QCoreApplication([])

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

    manager = watcher.ProjectWatchProcess(QObject(), launch_prefix=["unused"])
    process = Process()
    state = watcher._ProcessState(1, QTimer(), bytearray())
    manager._processes[process] = state
    manager._grouped_supervisor = True
    monkeypatch.setattr(watcher.os, "name", "posix")

    def fail_group(_pid: int, _signal: int) -> None:
        raise OSError("group no longer exists")

    monkeypatch.setattr(watcher.os, "killpg", fail_group, raising=False)
    manager._stop(process)

    assert state.kill_timer is not None
    state.kill_timer.timeout.emit()
    assert process.killed


@pytest.mark.parametrize("has_setsid", [True, False])
def test_supervisor_signal_kills_leaf_and_exits_cleanly(
    monkeypatch: pytest.MonkeyPatch, has_setsid: bool
) -> None:
    leaf = _Leaf()
    _prepare_supervisor(monkeypatch, leaf)
    os_values = {"name": "posix", "getppid": lambda: 42, "path": os.path}
    if has_setsid:
        os_values["setsid"] = lambda: None
    fake_os = SimpleNamespace(**os_values)
    monkeypatch.setattr(child, "os", fake_os)
    registered: list[object] = []

    def register(_signum: int, handler: object) -> None:
        registered.append(handler)

    monkeypatch.setattr(child.signal, "signal", register)

    def stdio(*, input_stream: bool) -> object:
        if input_stream:
            return io.BytesIO(_request())
        handler = registered[0]
        assert callable(handler)
        handler(15, None)
        return io.BytesIO()

    monkeypatch.setattr(child, "_stdio_binary", stdio)
    monkeypatch.setattr(child, "_input_pipe_state", lambda _stream: "open")

    assert child.run_watch_child() == 0
    assert leaf.killed and leaf.waited


def test_supervisor_rejects_missing_request_before_starting_leaf(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_os = SimpleNamespace(name="nt", getppid=lambda: 42, path=os.path)
    monkeypatch.setattr(child, "os", fake_os)
    monkeypatch.setattr(child, "_stdio_binary", lambda **_kwargs: io.BytesIO())
    monkeypatch.setattr(child, "_input_pipe_state", lambda _stream: "closed")
    monkeypatch.setattr(
        child.subprocess, "Popen", lambda *_args, **_kwargs: pytest.fail("leaf started")
    )

    assert child.run_watch_child() == 2


def test_frozen_windows_supervisor_starts_leaf_without_posix_signal_hooks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    leaf = _Leaf()
    command: list[str] = []
    fake_os = SimpleNamespace(name="nt", getppid=lambda: 42, path=os.path)
    monkeypatch.setattr(child, "os", fake_os)
    monkeypatch.setattr(child, "_stdio_binary", lambda *, input_stream: io.BytesIO(_request()))
    monkeypatch.setattr(child, "_input_pipe_state", lambda _stream: "closed")
    monkeypatch.setattr(child, "_arm_linux_parent_death", lambda _pid: None)
    monkeypatch.setattr(
        child.subprocess,
        "Popen",
        lambda args, **_kwargs: command.extend(args) or leaf,
    )
    monkeypatch.setattr(child.sys, "frozen", True, raising=False)
    monkeypatch.setattr(
        child.signal, "signal", lambda *_args: pytest.fail("POSIX signal hook used")
    )

    assert child.run_watch_child() == 0
    assert command == [child.sys.executable, child._LEAF_FLAG]
    assert leaf.killed and leaf.waited


@pytest.mark.parametrize(
    "event",
    [
        b"x" * (child._MAX_MESSAGE_BYTES + 1) + b"\n",
        b"ready event without a newline",
    ],
    ids=["overlong", "unterminated"],
)
def test_supervisor_kills_leaf_for_overlong_or_unterminated_event(
    event: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    leaf = _Leaf(output=event)
    _prepare_supervisor(monkeypatch, leaf)
    monkeypatch.setattr(child, "_input_pipe_state", lambda _stream: "open")

    assert child.run_watch_child() == 2
    assert leaf.killed and leaf.waited


def test_leaf_rejects_missing_request_before_watcher_start(monkeypatch):
    monkeypatch.setattr(child, "_stdio_binary", lambda **_kwargs: io.BytesIO())

    assert child.run_watch_leaf() == 2
