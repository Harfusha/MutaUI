"""Private stdio entrypoint for process-isolated project file watching."""

from __future__ import annotations

import json
import os
import queue
import select
import signal
import subprocess
import sys
import threading
from typing import Any, BinaryIO

from PySide6.QtCore import QCoreApplication, QFileSystemWatcher, qInstallMessageHandler

_MAX_MESSAGE_BYTES = 4096
_MAX_PATH_CHARS = 2048
_MAX_GENERATION = 2**63 - 1
_REQUEST_KEYS = {"v", "generation", "file", "directory"}
_LEAF_FLAG = "--watcher-leaf=v1"
_SUPERVISOR_FLAG = "--watcher-supervisor=v1"


def _stdio_binary(*, input_stream: bool) -> BinaryIO:
    stream = sys.stdin if input_stream else sys.stdout
    if stream is not None:
        return stream.buffer
    if os.name != "nt":
        raise OSError("stdio pipe unavailable")
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel32 = vars(ctypes)["WinDLL"]("kernel32", use_last_error=True)
    get_std_handle = kernel32.GetStdHandle
    get_std_handle.argtypes = (wintypes.DWORD,)
    get_std_handle.restype = wintypes.HANDLE
    get_current_process = kernel32.GetCurrentProcess
    get_current_process.argtypes = ()
    get_current_process.restype = wintypes.HANDLE
    duplicate_handle = kernel32.DuplicateHandle
    duplicate_handle.argtypes = (
        wintypes.HANDLE,
        wintypes.HANDLE,
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.HANDLE),
        wintypes.DWORD,
        wintypes.BOOL,
        wintypes.DWORD,
    )
    duplicate_handle.restype = wintypes.BOOL
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = (wintypes.HANDLE,)
    close_handle.restype = wintypes.BOOL

    std_id = wintypes.DWORD(-10 if input_stream else -11).value
    inherited_handle = get_std_handle(std_id)
    invalid_handle = ctypes.c_void_p(-1).value
    if inherited_handle in (None, 0, invalid_handle):
        raise OSError("stdio pipe unavailable")
    process = get_current_process()
    owned_handle = wintypes.HANDLE()
    if not duplicate_handle(
        process,
        inherited_handle,
        process,
        ctypes.byref(owned_handle),
        0,
        False,
        0x2,
    ):
        raise OSError(vars(ctypes)["get_last_error"](), "stdio pipe duplication failed")
    assert owned_handle.value is not None
    flags = (os.O_RDONLY if input_stream else os.O_WRONLY) | vars(os)["O_BINARY"]
    try:
        descriptor = vars(msvcrt)["open_osfhandle"](owned_handle.value, flags)
    except BaseException:
        close_handle(owned_handle)
        raise
    try:
        return os.fdopen(descriptor, "rb" if input_stream else "wb", buffering=0)
    except BaseException:
        os.close(descriptor)
        raise


def _discard_qt_message(_kind: Any, _context: Any, _message: str) -> None:
    return


def _emit(stream: BinaryIO, generation: int, event: str) -> None:
    data = (
        json.dumps(
            {"v": 1, "generation": generation, "event": event},
            separators=(",", ":"),
        ).encode("ascii")
        + b"\n"
    )
    if len(data) > _MAX_MESSAGE_BYTES:
        raise ValueError("event exceeds protocol limit")
    stream.write(data)
    stream.flush()


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _input_pipe_state(stream: BinaryIO) -> str:
    if os.name == "nt":
        import ctypes
        import msvcrt
        from ctypes import wintypes

        kernel32 = vars(ctypes)["WinDLL"]("kernel32", use_last_error=True)
        peek_pipe = kernel32.PeekNamedPipe
        peek_pipe.argtypes = (
            wintypes.HANDLE,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
        )
        peek_pipe.restype = wintypes.BOOL
        available = wintypes.DWORD()
        handle = vars(msvcrt)["get_osfhandle"](stream.fileno())
        if peek_pipe(
            handle,
            None,
            0,
            None,
            ctypes.byref(available),
            None,
        ):
            return "data" if available.value else "open"
        if vars(ctypes)["get_last_error"]() in (109, 232):
            return "closed"
        return "error"

    readable, _, _ = select.select([stream], [], [], 0)
    if not readable:
        return "open"
    return "data" if stream.read(1) else "closed"


def _read_request(stream: BinaryIO) -> tuple[int, str, str] | None:
    raw = stream.readline(_MAX_MESSAGE_BYTES + 1)
    if len(raw) > _MAX_MESSAGE_BYTES or not raw.endswith(b"\n"):
        return None
    if _input_pipe_state(stream) in {"data", "error"}:
        return None
    try:
        request = json.loads(raw, object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None
    if not isinstance(request, dict) or set(request) != _REQUEST_KEYS:
        return None
    generation = request["generation"]
    file_path = request["file"]
    directory = request["directory"]
    if (
        request["v"] != 1
        or type(request["v"]) is not int
        or type(generation) is not int
        or not 1 <= generation <= _MAX_GENERATION
        or not isinstance(file_path, str)
        or not isinstance(directory, str)
        or not file_path
        or not directory
        or len(file_path) > _MAX_PATH_CHARS
        or len(directory) > _MAX_PATH_CHARS
        or "\0" in file_path
        or "\0" in directory
        or not os.path.isabs(file_path)
        or not os.path.isabs(directory)
        or os.path.normcase(os.path.normpath(directory))
        != os.path.normcase(os.path.dirname(os.path.normpath(file_path)))
    ):
        return None
    return generation, file_path, directory


def _arm_linux_parent_death(parent_pid: int) -> None:
    if not sys.platform.startswith("linux"):
        return
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = (
        ctypes.c_int,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_ulong,
    )
    libc.prctl.restype = ctypes.c_int
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0:  # PR_SET_PDEATHSIG
        raise OSError(ctypes.get_errno(), "PR_SET_PDEATHSIG failed")
    if os.getppid() != parent_pid:
        os.kill(os.getpid(), signal.SIGKILL)


def run_watch_child() -> int:
    """Supervise a leaf watcher without entering its Qt/native calls."""
    # Give forced shutdown a private POSIX process group containing this supervisor and its leaf.
    if os.name != "nt":
        setsid = getattr(os, "setsid", None)
        if callable(setsid):
            setsid()
    original_parent_pid = os.getppid()
    try:
        input_stream = _stdio_binary(input_stream=True)
        request = _read_request(input_stream)
    except (OSError, ValueError):
        return 2
    if request is None:
        return 2
    _arm_linux_parent_death(original_parent_pid)
    generation, file_path, directory = request
    leaf_request = (
        json.dumps(
            {"v": 1, "generation": generation, "file": file_path, "directory": directory},
            separators=(",", ":"),
        ).encode("utf-8")
        + b"\n"
    )
    if getattr(sys, "frozen", False):
        leaf_command = [sys.executable, _LEAF_FLAG]
    else:
        leaf_command = [sys.executable, "-m", "mutaui.ui.project_watch_child", _LEAF_FLAG]
    try:
        leaf = subprocess.Popen(  # noqa: S603 - fixed executable and private mode argument
            leaf_command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            bufsize=0,
        )
    except OSError:
        return 2
    assert leaf.stdin is not None and leaf.stdout is not None
    leaf_stdout = leaf.stdout
    shutdown_requested = False

    def request_shutdown(_signum: int, _frame: Any) -> None:
        nonlocal shutdown_requested
        shutdown_requested = True

    if os.name != "nt":
        signal.signal(signal.SIGTERM, request_shutdown)
    try:
        leaf.stdin.write(leaf_request)
        leaf.stdin.close()
    except OSError:
        leaf.kill()
        leaf.wait()
        return 2

    lines: queue.Queue[bytes | None] = queue.Queue(maxsize=8)

    def relay_leaf_stdout() -> None:
        try:
            while line := leaf_stdout.readline(_MAX_MESSAGE_BYTES + 1):
                lines.put(line)
        finally:
            lines.put(None)

    threading.Thread(target=relay_leaf_stdout, name="watcher-leaf-output", daemon=True).start()
    try:
        output_stream = _stdio_binary(input_stream=False)
    except (OSError, ValueError):
        leaf.kill()
        leaf.wait()
        return 2
    eof = False
    while True:
        if shutdown_requested:
            leaf.kill()
            leaf.wait()
            return 0
        state = _input_pipe_state(input_stream)
        if state != "open":
            leaf.kill()
            leaf.wait()
            return 0 if state == "closed" else 2
        try:
            line = lines.get(timeout=0.05)
        except queue.Empty:
            line = b""
        if line is None:
            eof = True
        elif line:
            try:
                if len(line) > _MAX_MESSAGE_BYTES or not line.endswith(b"\n"):
                    leaf.kill()
                    leaf.wait()
                    return 2
                output_stream.write(line)
                output_stream.flush()
            except OSError:
                leaf.kill()
                leaf.wait()
                return 2
        if eof and leaf.poll() is not None:
            leaf.wait()
            return leaf.returncode


def run_watch_leaf() -> int:
    """Watch one file; this process may block in Qt without affecting its supervisor."""
    original_parent_pid = os.getppid()
    try:
        input_stream = _stdio_binary(input_stream=True)
        output_stream = _stdio_binary(input_stream=False)
        request = _read_request(input_stream)
    except (OSError, ValueError):
        return 2
    if request is None:
        return 2
    _arm_linux_parent_death(original_parent_pid)

    generation, file_path, directory = request
    qInstallMessageHandler(_discard_qt_message)
    app = QCoreApplication([])
    watcher = QFileSystemWatcher()
    failed = False

    def send(event: str) -> bool:
        try:
            _emit(output_stream, generation, event)
        except (OSError, ValueError):
            app.quit()
            return False
        return True

    def fail() -> None:
        nonlocal failed
        if failed:
            return
        failed = True
        send("error")
        app.quit()

    def changed(_path: str) -> None:
        if not send("changed"):
            return
        if file_path not in watcher.files() and not watcher.addPath(file_path):
            fail()

    if not watcher.addPath(directory) or not watcher.addPath(file_path):
        send("error")
        return 2

    watcher.fileChanged.connect(changed)
    watcher.directoryChanged.connect(changed)
    if not send("ready"):
        return 2
    return app.exec()


def run_private_entrypoint(arguments: list[str]) -> int | None:
    """Dispatch private watcher modes before starting the desktop UI."""
    if arguments == [_SUPERVISOR_FLAG]:
        return run_watch_child()
    if arguments == [_LEAF_FLAG]:
        return run_watch_leaf()
    return None


if __name__ == "__main__":
    result = run_private_entrypoint(sys.argv[1:])
    raise SystemExit(2 if result is None else result)
