"""Per-user single-instance request forwarding over a bounded local socket."""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import re
import stat
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QLockFile, QObject, QThread, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

MAX_MESSAGE_BYTES = 4096
MAX_CONNECTIONS = 32
_REQUEST_ID = re.compile(r"[0-9a-f]{32}\Z")
_COMMAND_FIELDS = {
    "open_session": "session_id",
    "open_folder": "path",
    "open_project": "path",
    "doctor": None,
    "focus": None,
}


class InstanceLifecycleError(RuntimeError):
    """Raised when a request cannot be safely forwarded to the running app."""


def _unique_instance_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject ambiguous wire objects rather than letting the last field win."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate instance object field.")
        result[key] = value
    return result


def _user_identity() -> str:
    return str(os.getuid()) if hasattr(os, "getuid") else getpass.getuser()


def instance_socket_name(
    *, user_identity: str | None = None, profile_directory: Path | None = None
) -> str:
    """Use a stable namespace for this OS user and the selected local profile."""
    if profile_directory is None:
        from mutaui.adapters.settings import settings_path

        profile_directory = settings_path().parent
    identity = user_identity or _user_identity()
    profile = os.path.normcase(str(profile_directory.expanduser().resolve()))
    suffix = hashlib.sha256(f"{identity}\0{profile}".encode("utf-8", errors="replace")).hexdigest()[
        :20
    ]
    return f"mutaui-v9-{suffix}"


def _instance_lock_path(socket_name: str) -> Path:
    identity = hashlib.sha256(_user_identity().encode("utf-8", errors="replace")).hexdigest()[:20]
    directory = Path(tempfile.gettempdir()) / f"mutaui-ipc-{identity}"
    try:
        directory.mkdir(mode=0o700, exist_ok=True)
        info = directory.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & 0x400
            or (
                hasattr(os, "getuid")
                and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077)
            )
        ):
            raise InstanceLifecycleError("The local instance lock directory is not private.")
    except OSError as exc:
        raise InstanceLifecycleError("The local instance lock directory is unavailable.") from exc
    name = hashlib.sha256(socket_name.encode("utf-8")).hexdigest() + ".lock"
    return directory / name


def validate_instance_message(value: object) -> dict[str, str | None]:
    if not isinstance(value, Mapping):
        raise InstanceLifecycleError("Instance message must be a JSON object.")
    command = value.get("command")
    if not isinstance(command, str) or command not in _COMMAND_FIELDS:
        raise InstanceLifecycleError("Unsupported instance command.")
    field = _COMMAND_FIELDS[command]
    argument = value.get(field) if field else None
    if field and (
        not isinstance(argument, str)
        or not argument.strip()
        or len(argument.encode("utf-8")) > 2048
        or "\x00" in argument
        or argument.startswith("-")
        or (field == "path" and not Path(argument).is_absolute())
    ):
        raise InstanceLifecycleError("Instance command has an invalid exact argument.")
    if any(key not in {"command", field} for key in value):
        raise InstanceLifecycleError("Instance message contains unsupported fields.")
    return {"command": command, field: argument} if field else {"command": command}


class SingleInstanceBroker(QObject):
    """Hold the primary lock/socket or forward one validated command to its owner."""

    request_received = Signal(object)

    def __init__(
        self, socket_name: str | None = None, *, profile_directory: Path | None = None
    ) -> None:
        super().__init__()
        self.socket_name = socket_name or instance_socket_name(profile_directory=profile_directory)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.setMaxPendingConnections(MAX_CONNECTIONS)
        self.server.newConnection.connect(self._accept_connections)
        self._instance_lock = QLockFile(str(_instance_lock_path(self.socket_name)))
        # A long-running or suspended application still owns its socket. Only
        # dead-owner detection, never elapsed wall-clock time, can reclaim a lock.
        self._instance_lock.setStaleLockTime(0)
        self.primary = False
        self._buffers: dict[int, bytearray] = {}
        self._clients: dict[int, QLocalSocket] = {}
        self._deadlines: dict[int, QTimer] = {}

    @staticmethod
    def _remaining(deadline: float) -> int:
        return max(0, int((deadline - time.monotonic()) * 1000))

    def start_or_forward(self, message: Mapping[str, object], *, timeout_ms: int = 1500) -> bool:
        normalized = validate_instance_message(message)
        if self.primary:
            return True
        deadline = time.monotonic() + max(100, min(timeout_ms, 3000)) / 1000
        owns_lock = self._instance_lock.tryLock(0)
        if owns_lock and self.server.listen(self.socket_name):
            self.primary = True
            return True
        socket = QLocalSocket(self)
        socket.setReadBufferSize(MAX_MESSAGE_BYTES + 1)
        try:
            while True:
                socket.connectToServer(self.socket_name)
                if socket.waitForConnected(max(1, min(200, self._remaining(deadline)))):
                    break
                error = socket.error()
                socket.abort()
                if owns_lock:
                    # Possessing the independent owner lock proves no cooperating
                    # server is live. A timeout alone never proves a stale socket.
                    if (
                        error
                        in {
                            QLocalSocket.LocalSocketError.ServerNotFoundError,
                            QLocalSocket.LocalSocketError.ConnectionRefusedError,
                        }
                        and QLocalServer.removeServer(self.socket_name)
                        and self.server.listen(self.socket_name)
                    ):
                        self.primary = True
                        return True
                    raise InstanceLifecycleError(
                        "Could not reach the existing instance; its socket was retained for safety."
                    )
                remaining = self._remaining(deadline)
                if remaining <= 0:
                    raise InstanceLifecycleError(
                        "Could not reach the existing instance; its socket was retained for safety."
                    )
                QThread.msleep(min(10, remaining))
            if owns_lock:
                # A connectable server always wins, even if it predates the lock
                # protocol. Never unlink a listening socket to claim its name.
                self._instance_lock.unlock()
                owns_lock = False
            request_id = uuid4().hex
            payload = (
                json.dumps(
                    {**normalized, "request_id": request_id},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
                + b"\n"
            )
            if len(payload) > MAX_MESSAGE_BYTES:
                raise InstanceLifecycleError("Instance message exceeds the byte limit.")
            if socket.write(payload) != len(payload) or (
                socket.bytesToWrite() and not socket.waitForBytesWritten(self._remaining(deadline))
            ):
                raise InstanceLifecycleError("Could not send request to the running instance.")
            self._read_acknowledgement(socket, request_id, deadline)
            return False
        except Exception:
            socket.abort()
            raise
        finally:
            if owns_lock and not self.primary:
                self._instance_lock.unlock()
            socket.disconnectFromServer()
            socket.deleteLater()

    def _read_acknowledgement(self, socket: QLocalSocket, request_id: str, deadline: float) -> None:
        buffer = bytearray()
        while b"\n" not in buffer:
            if not socket.bytesAvailable():
                remaining = self._remaining(deadline)
                if remaining <= 0 or not socket.waitForReadyRead(remaining):
                    reason = (
                        "invalid acknowledgement" if buffer else "did not acknowledge the request"
                    )
                    raise InstanceLifecycleError(f"Running instance returned {reason}.")
            buffer.extend(bytes(socket.read(MAX_MESSAGE_BYTES + 1 - len(buffer))))
            if len(buffer) > MAX_MESSAGE_BYTES:
                raise InstanceLifecycleError(
                    "Running instance returned an oversized acknowledgement."
                )
        try:
            if buffer.count(b"\n") != 1 or not buffer.endswith(b"\n"):
                raise ValueError("Invalid frame")
            response = json.loads(
                buffer.decode("utf-8"), object_pairs_hook=_unique_instance_fields
            )
        except (UnicodeError, ValueError, RecursionError) as exc:
            raise InstanceLifecycleError(
                "Running instance returned an invalid acknowledgement."
            ) from exc
        if not isinstance(response, dict) or response.get("accepted") is not True:
            raise InstanceLifecycleError("Running instance refused the request.")
        if set(response) != {"accepted", "request_id"} or response.get("request_id") != request_id:
            raise InstanceLifecycleError("Running instance returned an invalid acknowledgement.")

    def _accept_connections(self) -> None:
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            if socket is None:
                continue
            if len(self._clients) >= MAX_CONNECTIONS:
                socket.abort()
                socket.deleteLater()
                continue
            key = id(socket)
            self._clients[key] = socket
            self._buffers[key] = bytearray()
            socket.setReadBufferSize(MAX_MESSAGE_BYTES + 1)
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda current=socket: self._expire_client(current))
            self._deadlines[key] = timer
            socket.readyRead.connect(lambda current=socket: self._read_request(current))
            socket.disconnected.connect(lambda current=socket: self._release_client(current))
            timer.start(3000)
            if socket.bytesAvailable():
                self._read_request(socket)

    def _release_client(self, socket: QLocalSocket) -> None:
        key = id(socket)
        self._buffers.pop(key, None)
        self._clients.pop(key, None)
        timer = self._deadlines.pop(key, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        socket.deleteLater()

    def _expire_client(self, socket: QLocalSocket) -> None:
        socket.abort()
        self._release_client(socket)

    def _reply(
        self, socket: QLocalSocket, *, accepted: bool, request_id: str | None = None
    ) -> None:
        self._buffers.pop(id(socket), None)
        response: dict[str, bool | str] = {"accepted": accepted}
        if request_id is not None:
            response["request_id"] = request_id
        socket.write(json.dumps(response, separators=(",", ":")).encode("utf-8") + b"\n")
        socket.flush()
        socket.disconnectFromServer()

    def _read_request(self, socket: QLocalSocket) -> None:
        buffer = self._buffers.get(id(socket))
        if buffer is None:
            return
        buffer.extend(bytes(socket.read(MAX_MESSAGE_BYTES + 1 - len(buffer))))
        if len(buffer) > MAX_MESSAGE_BYTES:
            self._reply(socket, accepted=False)
            return
        if b"\n" not in buffer:
            return
        payload = bytes(buffer)
        if payload.count(b"\n") != 1 or not payload.endswith(b"\n"):
            self._reply(socket, accepted=False)
            return
        request_id = None
        try:
            raw = json.loads(
                payload.decode("utf-8"), object_pairs_hook=_unique_instance_fields
            )
            request_id = raw.get("request_id") if isinstance(raw, dict) else None
            if not isinstance(request_id, str) or not _REQUEST_ID.fullmatch(request_id):
                request_id = None
                raise InstanceLifecycleError("Invalid request ID.")
            message = validate_instance_message(
                {key: value for key, value in raw.items() if key != "request_id"}
            )
        except (UnicodeError, ValueError, RecursionError, InstanceLifecycleError):
            self._reply(socket, accepted=False, request_id=request_id)
            return
        # Acceptance acknowledges this validated handoff, not completion of
        # the GUI action. A handler can enter a modal event loop, so consume
        # the frame and flush its receipt before invoking the handler.
        self._reply(socket, accepted=True, request_id=request_id)
        self.request_received.emit(message)

    def close(self) -> None:
        for socket in list(self._clients.values()):
            socket.abort()
            self._release_client(socket)
        self._buffers.clear()
        self.server.close()
        if self.primary:
            self._instance_lock.unlock()
        self.primary = False
