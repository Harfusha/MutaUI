"""Process-isolated helper for watching one project file."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal
from shiboken6 import isValid

_MAX_REQUEST = 4096
_MAX_LINE = 4096
_MAX_STDOUT_BUFFER = 8192
_MAX_STDERR = 8192
_CHILD_FLAG = "--watcher-supervisor=v1"


def _unique_frame_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate watcher frame key")
        result[key] = value
    return result


def _reject_frame_number(_value: str) -> object:
    # V1 admits integer version/generation and a string event only.
    raise ValueError("invalid watcher frame number")


def _assign_kill_job_on_close(process_id: int) -> int | None:
    """Return a Windows Job Object handle that kills its members when closed."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class BasicLimit(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IoCounters(ctypes.Structure):
        _fields_ = [
            (name, ctypes.c_ulonglong)
            for name in (
                "ReadOperationCount",
                "WriteOperationCount",
                "OtherOperationCount",
                "ReadTransferCount",
                "WriteTransferCount",
                "OtherTransferCount",
            )
        ]

    class ExtendedLimit(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimit),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = vars(ctypes)["WinDLL"]("kernel32", use_last_error=True)
    create_job = kernel32.CreateJobObjectW
    create_job.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    create_job.restype = wintypes.HANDLE
    set_info = kernel32.SetInformationJobObject
    set_info.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    set_info.restype = wintypes.BOOL
    open_process = kernel32.OpenProcess
    open_process.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    open_process.restype = wintypes.HANDLE
    assign = kernel32.AssignProcessToJobObject
    assign.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    assign.restype = wintypes.BOOL
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = (wintypes.HANDLE,)
    close_handle.restype = wintypes.BOOL

    job = create_job(None, None)
    if not job:
        return None
    info = ExtendedLimit()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not set_info(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        close_handle(job)
        return None
    child = open_process(0x0001 | 0x0100, False, process_id)  # TERMINATE | SET_QUOTA
    if not child:
        close_handle(job)
        return None
    try:
        if not assign(job, child):
            close_handle(job)
            return None
    finally:
        close_handle(child)
    return int(job)


def _close_job_handle(handle: int | None) -> None:
    if handle is None or os.name != "nt":
        return
    import ctypes

    vars(ctypes)["WinDLL"]("kernel32", use_last_error=True).CloseHandle(ctypes.c_void_p(handle))


def _terminate_job(handle: int | None) -> bool:
    if handle is None or os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes

    terminate_job = vars(ctypes)["WinDLL"]("kernel32", use_last_error=True).TerminateJobObject
    terminate_job.argtypes = (wintypes.HANDLE, wintypes.UINT)
    terminate_job.restype = wintypes.BOOL
    return bool(terminate_job(wintypes.HANDLE(handle), 1))


def close_project_watchers(application: QObject) -> tuple[ProjectWatchProcess, ...]:
    """Begin asynchronous shutdown and return managers still awaiting cleanup."""
    registry = getattr(application, "_project_watch_processes", None)
    if not isinstance(registry, set):
        return ()
    pending = tuple(manager for manager in registry if isinstance(manager, ProjectWatchProcess))
    for manager in pending:
        manager.close()
    return tuple(manager for manager in pending if not manager._closed or manager._processes)


@dataclass(slots=True)
class _ProcessState:
    generation: int
    timer: QTimer
    buffer: bytearray
    stderr_size: int = 0
    sent: bool = False
    settled: bool = False
    failed: bool = False
    stopping: bool = False
    job: int | None = None
    kill_timer: QTimer | None = None


class ProjectWatchProcess(QObject):
    """Own watcher children until Qt reports each process has stopped.

    Closing a viewer should call ``close()`` and retain this object until its
    ``finished`` signal. Application shutdown must likewise remain in the Qt
    event loop until that signal; callers must not synchronously wait here.
    """

    ready = Signal(int)
    changed = Signal(int)
    failed = Signal(int)
    finished = Signal()

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        launch_prefix: Sequence[str] | None = None,
        startup_timeout_ms: int = 5000,
        terminate_timeout_ms: int = 250,
    ) -> None:
        super().__init__(parent)
        self._launch_prefix = (
            list(launch_prefix) if launch_prefix is not None else self._default_prefix()
        )
        self._grouped_supervisor = launch_prefix is None
        self._startup_timeout_ms = startup_timeout_ms
        self._terminate_timeout_ms = terminate_timeout_ms
        self._generation = 0
        self._closed = False
        self._pending: tuple[int, Path] | None = None
        self._processes: dict[QProcess, _ProcessState] = {}
        if parent is not None:
            registry_value: object = getattr(parent, "_project_watch_processes", None)
            if isinstance(registry_value, set):
                registry = cast(set[ProjectWatchProcess], registry_value)
            else:
                registry = set()
                vars(parent)["_project_watch_processes"] = registry
            registry.add(self)
        self.finished.connect(self._unregister)

    def _unregister(self) -> None:
        registry = getattr(self.parent(), "_project_watch_processes", None)
        if isinstance(registry, set):
            registry.discard(self)

    @staticmethod
    def _default_prefix() -> list[str]:
        if getattr(sys, "frozen", False):
            return [sys.executable]
        return [sys.executable, "-m", "mutaui.ui.project_watch_child"]

    def set_path(self, file_path: str | Path) -> int:
        """Watch an absolute file path; return its monotonically increasing generation."""
        if self._closed:
            return self._generation
        self._generation += 1
        generation = self._generation
        path = Path(os.path.abspath(os.fspath(file_path)))
        if not path.is_absolute():
            self.failed.emit(generation)
            return generation
        self._pending = (generation, path)
        for process in tuple(self._processes):
            self._stop(process)
        self._start_pending()
        return generation

    def _start_pending(self) -> None:
        if self._closed or self._processes or self._pending is None:
            return
        generation, path = self._pending
        self._pending = None
        self._start(generation, path)

    def _start(self, generation: int, path: Path) -> None:
        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        timer = QTimer(process)
        state = _ProcessState(generation, timer, bytearray())
        timer.setSingleShot(True)
        timer.timeout.connect(lambda p=process: self._timeout(p))
        self._processes[process] = state
        process.started.connect(lambda p=process: self._started(p, path))
        process.readyReadStandardOutput.connect(lambda p=process: self._read_stdout(p))
        process.readyReadStandardError.connect(lambda p=process: self._read_stderr(p))
        process.errorOccurred.connect(lambda error, p=process: self._error(p, error))
        process.finished.connect(lambda _code, _status, p=process: self._process_finished(p))
        timer.start(self._startup_timeout_ms)
        if not getattr(sys, "frozen", False):
            environment = QProcessEnvironment.systemEnvironment()
            source_root = str(Path(__file__).resolve().parents[2])
            existing = environment.value("PYTHONPATH")
            environment.insert(
                "PYTHONPATH",
                os.pathsep.join(filter(None, (source_root, existing))),
            )
            process.setProcessEnvironment(environment)
        process.start(self._launch_prefix[0], [*self._launch_prefix[1:], _CHILD_FLAG])

    def _started(self, process: QProcess, path: Path) -> None:
        state = self._processes.get(process)
        if state is None or state.sent or state.failed or state.stopping or not isValid(process):
            return
        if os.name == "nt":
            job = _assign_kill_job_on_close(int(process.processId()))
            if job is None:
                self._fail(process)
                return
            state.job = job
        generation = state.generation
        request = (
            json.dumps(
                {
                    "v": 1,
                    "generation": generation,
                    "file": str(path),
                    "directory": str(path.parent),
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            + b"\n"
        )
        if len(request) > _MAX_REQUEST:
            self._fail(process)
            return
        state.sent = True
        process.write(request)

    def _read_stdout(self, process: QProcess) -> None:
        state = self._processes.get(process)
        if state is None or not isValid(process):
            return
        buffer = state.buffer
        data = bytes(process.readAllStandardOutput())
        if state.failed or state.stopping:
            buffer.clear()
            return
        buffer.extend(data)
        if len(buffer) > _MAX_STDOUT_BUFFER:
            self._fail(process)
            return
        while b"\n" in buffer:
            line, _, rest = buffer.partition(b"\n")
            buffer[:] = rest
            if not line or len(line) > _MAX_LINE:
                self._fail(process)
                return
            try:
                message = json.loads(
                    line.decode("utf-8"),
                    object_pairs_hook=_unique_frame_object,
                    parse_float=_reject_frame_number,
                    parse_constant=_reject_frame_number,
                )
            except (ValueError, RecursionError):
                self._fail(process)
                return
            self._message(process, message)
            if self._processes.get(process) is not state or state.failed or state.stopping:
                buffer.clear()
                return

    def _read_stderr(self, process: QProcess) -> None:
        state = self._processes.get(process)
        if state is None or not isValid(process):
            return
        data = bytes(process.readAllStandardError())
        if state.failed or state.stopping:
            return
        remaining = _MAX_STDERR - state.stderr_size
        state.stderr_size = min(_MAX_STDERR, state.stderr_size + len(data))
        if len(data) > remaining:
            self._fail(process)

    def _message(self, process: QProcess, message: object) -> None:
        state = self._processes.get(process)
        if state is None or state.failed or state.stopping:
            return
        if not isinstance(message, dict):
            self._fail(process)
            return
        generation = state.generation
        if (
            set(message) != {"v", "generation", "event"}
            or message.get("v") != 1
            or type(message.get("v")) is not int
            or message.get("generation") != generation
            or type(message.get("generation")) is not int
        ):
            self._fail(process)
            return
        kind = message.get("event")
        if kind == "ready" and not state.settled:
            state.settled = True
            state.timer.stop()
            if generation == self._generation and not self._closed:
                self.ready.emit(generation)
        elif kind == "changed" and state.settled:
            if generation == self._generation and not self._closed:
                self.changed.emit(generation)
        elif kind == "error":
            self._fail(process)
        else:
            self._fail(process)

    def _timeout(self, process: QProcess) -> None:
        self._fail(process)

    def _error(self, process: QProcess, _error: QProcess.ProcessError) -> None:
        self._fail(process)

    def _fail(self, process: QProcess) -> None:
        state = self._processes.get(process)
        if state is None:
            return
        if not isValid(process) or not isValid(self):
            self._process_finished(process)
            return
        generation = state.generation
        if not state.failed:
            state.failed = True
            state.buffer.clear()
            state.timer.stop()
            if generation == self._generation and not self._closed:
                self.failed.emit(generation)
        self._stop(process)

    def _stop(self, process: QProcess) -> None:
        if not isValid(process) or process.state() == QProcess.ProcessState.NotRunning:
            self._process_finished(process)
            return
        state = self._processes.get(process)
        if state is None or state.stopping:
            return
        state.stopping = True
        state.buffer.clear()
        process.closeWriteChannel()
        timer = QTimer(process)
        timer.setSingleShot(True)

        def escalate() -> None:
            if (
                self._processes.get(process) is not state
                or not isValid(process)
                or process.state() == QProcess.ProcessState.NotRunning
            ):
                return
            if os.name == "nt" and _terminate_job(state.job):
                return
            if os.name != "nt" and self._grouped_supervisor:
                killpg = getattr(os, "killpg", None)
                if callable(killpg):
                    try:
                        killpg(int(process.processId()), 9)
                        return
                    except OSError:
                        pass
            process.kill()

        timer.timeout.connect(escalate)
        state.kill_timer = timer
        timer.start(max(self._terminate_timeout_ms, 1000))

    def _process_finished(self, process: QProcess) -> None:
        state = self._processes.pop(process, None)
        if state is None:
            return
        # Qt can deliver error/finished while a parent destroys its children.
        # Release native ownership before any signal can re-enter close().
        if isValid(state.timer):
            state.timer.stop()
        if state.kill_timer is not None and isValid(state.kill_timer):
            state.kill_timer.stop()
        _close_job_handle(state.job)
        if isValid(process):
            process.deleteLater()
        if not isValid(self):
            return
        if not self._closed and not state.failed and state.generation == self._generation:
            self.failed.emit(state.generation)
            if not isValid(self) or self._closed:
                return
        if self._closed and not self._processes:
            self.finished.emit()
        elif not self._closed:
            self._start_pending()

    def close(self) -> None:
        """Stop all children asynchronously; ``finished`` marks safe release."""
        if self._closed:
            return
        self._closed = True
        self._pending = None
        if not self._processes:
            self.finished.emit()
            return
        for process in tuple(self._processes):
            self._stop(process)
