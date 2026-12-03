from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, QProcess, QTimer

from mutaui.ui import project_watch_child as child
from mutaui.ui import project_watch_process as process


class FakeFunction:
    def __init__(self, callback):
        self.callback = callback
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self.callback(*args)


def _windows_os(module, monkeypatch, **extra):
    monkeypatch.setattr(module, "os", SimpleNamespace(name="nt", **extra))


@pytest.mark.parametrize("failure", ["set_info", "open_process", "assign"])
def test_assign_kill_job_failure_closes_owned_handles(monkeypatch, failure):
    from ctypes import wintypes

    calls = []
    job, child_handle = 101, 202
    kernel32 = SimpleNamespace(
        CreateJobObjectW=FakeFunction(lambda *_: job),
        SetInformationJobObject=FakeFunction(lambda *_: failure != "set_info"),
        OpenProcess=FakeFunction(lambda *_: 0 if failure == "open_process" else child_handle),
        AssignProcessToJobObject=FakeFunction(lambda *_: failure != "assign"),
        CloseHandle=FakeFunction(lambda handle: calls.append(handle) or True),
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel32, raising=False)
    _windows_os(process, monkeypatch)

    assert process._assign_kill_job_on_close(42) is None
    if failure in {"set_info", "open_process"}:
        assert calls == [job]
    else:
        assert calls == [job, child_handle]
    assert kernel32.CreateJobObjectW.restype is wintypes.HANDLE


def test_assign_kill_job_keeps_job_and_closes_process_handle(monkeypatch):
    calls = []
    kernel32 = SimpleNamespace(
        CreateJobObjectW=FakeFunction(lambda *_: 101),
        SetInformationJobObject=FakeFunction(lambda *_: True),
        OpenProcess=FakeFunction(lambda *_: 202),
        AssignProcessToJobObject=FakeFunction(lambda *_: True),
        CloseHandle=FakeFunction(lambda handle: calls.append(handle) or True),
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel32, raising=False)
    _windows_os(process, monkeypatch)

    assert process._assign_kill_job_on_close(42) == 101
    assert calls == [202]


def test_assign_kill_job_returns_when_job_creation_fails(monkeypatch):
    kernel32 = SimpleNamespace(
        CreateJobObjectW=FakeFunction(lambda *_: 0),
        SetInformationJobObject=FakeFunction(lambda *_: pytest.fail("job was not created")),
        OpenProcess=FakeFunction(lambda *_: pytest.fail("job was not created")),
        AssignProcessToJobObject=FakeFunction(lambda *_: pytest.fail("job was not created")),
        CloseHandle=FakeFunction(lambda *_: pytest.fail("no owned handle to close")),
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel32, raising=False)
    _windows_os(process, monkeypatch)

    assert process._assign_kill_job_on_close(42) is None


def test_close_job_handle_skips_missing_and_closes_windows_handle(monkeypatch):
    calls = []
    kernel32 = SimpleNamespace(CloseHandle=FakeFunction(lambda handle: calls.append(handle.value)))
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel32, raising=False)
    _windows_os(process, monkeypatch)

    process._close_job_handle(None)
    process._close_job_handle(0x1234)
    assert calls == [0x1234]


@pytest.mark.parametrize(("result", "expected"), [(True, True), (False, False)])
def test_terminate_job_returns_windows_result(monkeypatch, result, expected):
    calls = []
    kernel32 = SimpleNamespace(
        TerminateJobObject=FakeFunction(
            lambda handle, code: calls.append((handle.value, code)) or result
        )
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel32, raising=False)
    _windows_os(process, monkeypatch)

    assert process._terminate_job(0x4321) is expected
    assert calls == [(0x4321, 1)]
    assert process._terminate_job(None) is False


@pytest.mark.parametrize("invalid", [None, 0, ctypes.c_void_p(-1).value])
def test_stdio_binary_rejects_invalid_handle_without_duplicate(monkeypatch, invalid):
    calls = []
    kernel32 = SimpleNamespace(
        GetStdHandle=FakeFunction(lambda _id: invalid),
        GetCurrentProcess=FakeFunction(lambda: 1),
        DuplicateHandle=FakeFunction(lambda *_: calls.append("duplicate")),
        CloseHandle=FakeFunction(lambda *_: calls.append("close")),
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel32, raising=False)
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace())
    monkeypatch.setattr(child.sys, "stdin", None)
    _windows_os(child, monkeypatch, O_RDONLY=os.O_RDONLY, O_WRONLY=os.O_WRONLY, O_BINARY=0)

    with pytest.raises(OSError, match="stdio pipe unavailable"):
        child._stdio_binary(input_stream=True)
    assert calls == []


def test_stdio_binary_duplicate_failure_reports_os_error(monkeypatch):
    kernel32 = SimpleNamespace(
        GetStdHandle=FakeFunction(lambda _id: 55),
        GetCurrentProcess=FakeFunction(lambda: 1),
        DuplicateHandle=FakeFunction(lambda *_: False),
        CloseHandle=FakeFunction(lambda *_: pytest.fail("no owned handle to close")),
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel32, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace())
    monkeypatch.setattr(child.sys, "stdin", None)
    _windows_os(child, monkeypatch, O_RDONLY=os.O_RDONLY, O_WRONLY=os.O_WRONLY, O_BINARY=0)

    with pytest.raises(OSError, match="stdio pipe duplication failed") as error:
        child._stdio_binary(input_stream=True)
    assert error.value.errno == 5


def test_stdio_binary_wraps_duplicated_handle_without_closing_original(monkeypatch):
    from ctypes import wintypes

    calls = []

    def duplicate(*args):
        calls.append(args[1])
        args[3]._obj.value = 987
        return True

    kernel32 = SimpleNamespace(
        GetStdHandle=FakeFunction(lambda _id: 654),
        GetCurrentProcess=FakeFunction(lambda: 1),
        DuplicateHandle=FakeFunction(duplicate),
        CloseHandle=FakeFunction(lambda *_: calls.append("close")),
    )
    sentinel = object()
    crt = SimpleNamespace(open_osfhandle=lambda handle, _flags: calls.append(handle) or 42)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel32, raising=False)
    monkeypatch.setitem(sys.modules, "msvcrt", crt)
    monkeypatch.setattr(child.sys, "stdin", None)
    _windows_os(
        child,
        monkeypatch,
        O_RDONLY=os.O_RDONLY,
        O_WRONLY=os.O_WRONLY,
        O_BINARY=0,
        fdopen=lambda fd, mode, buffering: calls.append((fd, mode, buffering)) or sentinel,
    )

    assert child._stdio_binary(input_stream=True) is sentinel
    assert calls == [654, 987, (42, "rb", 0)]
    assert kernel32.DuplicateHandle.restype is wintypes.BOOL


@pytest.mark.parametrize("stage", ["open_fd", "fdopen"])
def test_stdio_binary_closes_duplicate_on_conversion_failure(monkeypatch, stage):
    from ctypes import wintypes

    closed_handles, closed_fds = [], []

    def duplicate(*args):
        args[3]._obj.value = 987
        return True

    kernel32 = SimpleNamespace(
        GetStdHandle=FakeFunction(lambda _id: 654),
        GetCurrentProcess=FakeFunction(lambda: 1),
        DuplicateHandle=FakeFunction(duplicate),
        CloseHandle=FakeFunction(lambda handle: closed_handles.append(handle.value)),
    )
    crt = SimpleNamespace(
        open_osfhandle=lambda *_: (
            (_ for _ in ()).throw(OSError("open failed")) if stage == "open_fd" else 42
        )
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel32, raising=False)
    monkeypatch.setitem(sys.modules, "msvcrt", crt)
    monkeypatch.setattr(child.sys, "stdin", None)
    _windows_os(
        child,
        monkeypatch,
        O_RDONLY=os.O_RDONLY,
        O_WRONLY=os.O_WRONLY,
        O_BINARY=0,
        fdopen=lambda *_a, **_k: (_ for _ in ()).throw(ValueError("fdopen failed")),
        close=lambda fd: closed_fds.append(fd),
    )

    with pytest.raises((OSError, ValueError)):
        child._stdio_binary(input_stream=True)
    assert closed_handles == ([987] if stage == "open_fd" else [])
    assert closed_fds == ([42] if stage == "fdopen" else [])
    assert kernel32.CloseHandle.restype is wintypes.BOOL


@pytest.mark.parametrize(
    ("success", "available", "last_error", "expected"),
    [
        (True, 3, 0, "data"),
        (True, 0, 0, "open"),
        (False, 0, 109, "closed"),
        (False, 0, 232, "closed"),
        (False, 0, 5, "error"),
    ],
)
def test_input_pipe_state_peek_named_pipe_outcomes(
    monkeypatch, success, available, last_error, expected
):
    def peek(*args):
        if success:
            args[4]._obj.value = available
        return success

    kernel32 = SimpleNamespace(PeekNamedPipe=FakeFunction(peek))
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel32, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: last_error, raising=False)
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(get_osfhandle=lambda fd: fd + 10))
    _windows_os(child, monkeypatch)

    assert child._input_pipe_state(SimpleNamespace(fileno=lambda: 7)) == expected


@pytest.mark.parametrize("job", [None, 0x1234])
def test_started_requires_windows_job_and_writes_one_bounded_request(monkeypatch, job):
    class Process(QObject):
        def __init__(self):
            super().__init__()
            self.writes = []

        def processId(self):
            return 42

        def state(self):
            return QProcess.ProcessState.NotRunning

        def write(self, data):
            self.writes.append(data)

        def closeWriteChannel(self):
            pass

    manager = process.ProjectWatchProcess(launch_prefix=["unused"])
    manager._generation = 3
    process_obj = Process()
    state = process._ProcessState(3, QTimer(process_obj), bytearray())
    manager._processes[process_obj] = state
    failed = []
    manager.failed.connect(failed.append)
    monkeypatch.setattr(process, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(process, "_assign_kill_job_on_close", lambda _pid: job)

    manager._started(process_obj, Path("C:/mutagen.yml"))
    manager._started(process_obj, Path("C:/mutagen.yml"))

    if job is None:
        assert failed == [3]
        assert process_obj not in manager._processes
        assert process_obj.writes == []
    else:
        assert failed == []
        assert state.job == job
        assert state.sent
        assert len(process_obj.writes) == 1


def test_started_rejects_oversized_request_before_write(monkeypatch):
    class Process(QObject):
        def __init__(self):
            super().__init__()
            self.writes = []

        def state(self):
            return QProcess.ProcessState.NotRunning

        def write(self, data):
            self.writes.append(data)

        def closeWriteChannel(self):
            pass

    manager = process.ProjectWatchProcess(launch_prefix=["unused"])
    manager._generation = 3
    process_obj = Process()
    state = process._ProcessState(3, QTimer(process_obj), bytearray())
    manager._processes[process_obj] = state
    failed = []
    manager.failed.connect(failed.append)
    monkeypatch.setattr(process, "os", SimpleNamespace(name="posix"))

    manager._started(process_obj, Path("C:/" + "x" * process._MAX_REQUEST))

    assert failed == [3]
    assert process_obj not in manager._processes
    assert process_obj.writes == []
