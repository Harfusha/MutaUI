import json
import os
import sys
from types import SimpleNamespace
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

import mutaui.services.instance_lifecycle as lifecycle_module
from mutaui.services.instance_lifecycle import (
    MAX_MESSAGE_BYTES,
    InstanceLifecycleError,
    SingleInstanceBroker,
    instance_socket_name,
    validate_instance_message,
)

_APP: QApplication | None = None


def _application() -> QApplication:
    global _APP
    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
    return _APP


def test_single_instance_socket_name_is_stable_and_does_not_expose_user_identity():
    first = instance_socket_name(user_identity="user@example.test")
    second = instance_socket_name(user_identity="user@example.test")
    assert first == second
    assert "user@example.test" not in first


def test_single_instance_socket_namespace_includes_normalized_profile(tmp_path):
    first = instance_socket_name(user_identity="user", profile_directory=tmp_path / "one")
    second = instance_socket_name(user_identity="user", profile_directory=tmp_path / "two")
    alias = instance_socket_name(
        user_identity="user", profile_directory=tmp_path / "sub" / ".." / "one"
    )
    assert first != second
    assert first == alias
    assert str(tmp_path) not in first


@pytest.mark.parametrize("replacement", ["file", "symlink"])
def test_instance_lock_refuses_preexisting_untrusted_runtime_path(
    tmp_path, monkeypatch, replacement
):
    monkeypatch.setattr(
        lifecycle_module, "tempfile", SimpleNamespace(gettempdir=lambda: str(tmp_path))
    )
    directory = lifecycle_module._instance_lock_path("test-socket").parent
    directory.rmdir()
    if replacement == "file":
        directory.write_bytes(b"existing data")
    else:
        external = tmp_path / "external"
        external.mkdir()
        try:
            directory.symlink_to(external, target_is_directory=True)
        except OSError as exc:
            if os.name == "nt" and exc.winerror == 1314:
                pytest.skip("Windows symlink privilege is unavailable")
            raise
    with pytest.raises(InstanceLifecycleError, match="lock directory"):
        lifecycle_module._instance_lock_path("test-socket")
    if replacement == "file":
        assert directory.read_bytes() == b"existing data"
    else:
        assert directory.is_symlink()
        assert not list(external.iterdir())


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ({"command": "focus"}, {"command": "focus"}),
        (
            {"command": "open_session", "session_id": "exact-id-1"},
            {"command": "open_session", "session_id": "exact-id-1"},
        ),
        (
            {
                "command": "open_folder",
                "path": "C:/Users/test/Sync" if sys.platform == "win32" else "/home/test/Sync",
            },
            {
                "command": "open_folder",
                "path": "C:/Users/test/Sync" if sys.platform == "win32" else "/home/test/Sync",
            },
        ),
    ],
)
def test_single_instance_messages_allow_only_named_routes(message, expected):
    assert validate_instance_message(message) == expected


@pytest.mark.parametrize(
    "message",
    [
        {"command": "shell", "argv": ["cmd.exe"]},
        {"command": "open_session", "session_id": "--all"},
        {"command": "open_project", "path": "\x00"},
        {"command": "focus", "unexpected": "value"},
        [],
    ],
)
def test_single_instance_messages_reject_unknown_or_injected_arguments(message):
    with pytest.raises(InstanceLifecycleError):
        validate_instance_message(message)


def test_primary_server_acknowledges_and_emits_one_validated_request():
    app = _application()
    name = instance_socket_name(user_identity="test-" + uuid4().hex)
    primary = SingleInstanceBroker(name)
    received = []
    assert primary.start_or_forward({"command": "focus"})
    assert primary.start_or_forward({"command": "focus"})
    primary.request_received.connect(received.append)
    client = QLocalSocket()
    client.connectToServer(name)
    assert client.waitForConnected(1000)
    client.write(b'{"command":"doctor","request_id":"0123456789abcdef0123456789abcdef"}\n')
    client.flush()
    loop = QEventLoop()
    client.readyRead.connect(loop.quit)
    QTimer.singleShot(1500, loop.quit)
    loop.exec()

    assert b'"accepted":true' in bytes(client.readAll())
    assert received == [{"command": "doctor"}]
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not primary._buffers
    assert not primary._clients
    assert not primary._deadlines
    assert not primary.server.findChildren(QLocalSocket)
    client.abort()
    primary.close()
    QLocalServer.removeServer(name)
    assert app is not None


class _Signal:
    def connect(self, _callback):
        pass


class _Server:
    SocketOption = QLocalServer.SocketOption

    def __init__(self, *_args):
        self.newConnection = _Signal()

    def setSocketOptions(self, _options):
        pass

    def setMaxPendingConnections(self, _maximum):
        pass

    def listen(self, _name):
        return False

    def close(self):
        pass

    def findChildren(self, _kind):
        return []


class _HeldLock:
    def __init__(self, _path):
        pass

    def setStaleLockTime(self, _timeout):
        pass

    def tryLock(self, _timeout):
        return False


class _OwnedLock(_HeldLock):
    unlocked = False

    def tryLock(self, _timeout):
        return True

    def unlock(self):
        self.unlocked = True


class _ForwardSocket:
    def __init__(
        self,
        *,
        connected=True,
        write_result=None,
        written=True,
        readable=True,
        response=None,
    ):
        self.connected = connected
        self.write_result = write_result
        self.written = written
        self.readable = readable
        self.response = response
        self.payload = b""
        self.aborted = False
        self.disconnected = False

    def connectToServer(self, _name):
        pass

    def setReadBufferSize(self, _size):
        pass

    def error(self):
        return QLocalSocket.LocalSocketError.ConnectionRefusedError

    def waitForConnected(self, _timeout):
        return self.connected

    def write(self, payload):
        self.payload = bytes(payload)
        if self.response is None:
            self.response = (
                json.dumps(
                    {"accepted": True, "request_id": json.loads(payload)["request_id"]}
                ).encode()
                + b"\n"
            )
        return len(payload) if self.write_result is None else self.write_result

    def bytesToWrite(self):
        return len(self.payload)

    def waitForBytesWritten(self, _timeout):
        return self.written

    def waitForReadyRead(self, _timeout):
        return self.readable and bool(self.response)

    def bytesAvailable(self):
        return len(self.response or b"") if self.readable else 0

    def readAll(self):
        return self.response

    def read(self, length):
        result, self.response = self.response[:length], self.response[length:]
        return result

    def disconnectFromServer(self):
        self.disconnected = True

    def abort(self):
        self.aborted = True

    def deleteLater(self):
        pass


@pytest.mark.parametrize(
    ("socket", "error"),
    [
        (_ForwardSocket(connected=False), "Could not reach"),
        (_ForwardSocket(write_result=0), "Could not send"),
        (_ForwardSocket(written=False), "Could not send"),
        (_ForwardSocket(readable=False), "did not acknowledge"),
        (_ForwardSocket(response=b"not-json\n"), "invalid acknowledgement"),
        (_ForwardSocket(response=b"\xff\n"), "invalid acknowledgement"),
        (_ForwardSocket(response=b"{}\n{}\n"), "invalid acknowledgement"),
        (_ForwardSocket(response=b"{}\ntrailing"), "invalid acknowledgement"),
        (_ForwardSocket(response=b"{}\n"), "refused"),
        (_ForwardSocket(response=b"[]\n"), "refused"),
        (
            _ForwardSocket(response=b'{"accepted":true,"request_id":"incorrect"}\n'),
            "invalid acknowledgement",
        ),
        (_ForwardSocket(response=b"x" * (MAX_MESSAGE_BYTES + 1)), "oversized"),
    ],
)
def test_forwarder_fails_closed_on_socket_and_acknowledgement_errors(monkeypatch, socket, error):
    _application()
    monkeypatch.setattr(lifecycle_module, "QLocalServer", _Server)
    monkeypatch.setattr(lifecycle_module, "QLockFile", _HeldLock)
    monkeypatch.setattr(lifecycle_module, "QLocalSocket", lambda *_args: socket)
    broker = SingleInstanceBroker("fake-socket")

    with pytest.raises(InstanceLifecycleError, match=error):
        broker.start_or_forward({"command": "focus"}, timeout_ms=100)
    if not socket.connected:
        assert socket.payload == b""
    if not socket.written or socket.write_result == 0 or not socket.readable:
        assert socket.aborted


@pytest.mark.parametrize(
    "response",
    [
        b'{"accepted":false,"accepted":true,"request_id":"0123456789abcdef0123456789abcdef"}\n',
        b'{"accepted":true,"accepted":true,"request_id":"0123456789abcdef0123456789abcdef"}\n',
        b'{"accepted":true,"request_id":"wrong","request_id":"0123456789abcdef0123456789abcdef"}\n',
        b'{"accepted":true,"request_id":"wrong","request_\\u0069d":"0123456789abcdef0123456789abcdef"}\n',
    ],
)
def test_forwarder_rejects_duplicate_acknowledgement_fields(monkeypatch, response):
    _application()
    monkeypatch.setattr(lifecycle_module, "QLocalServer", _Server)
    monkeypatch.setattr(lifecycle_module, "QLockFile", _HeldLock)
    monkeypatch.setattr(
        lifecycle_module, "uuid4", lambda: SimpleNamespace(hex="0123456789abcdef0123456789abcdef")
    )
    socket = _ForwardSocket(response=response)
    monkeypatch.setattr(lifecycle_module, "QLocalSocket", lambda *_args: socket)
    broker = SingleInstanceBroker("duplicate-ack")
    with pytest.raises(InstanceLifecycleError, match="invalid acknowledgement"):
        broker.start_or_forward({"command": "focus"})
    assert socket.aborted
    assert socket.disconnected


def test_forwarder_sends_one_bounded_request_and_accepts_exact_ack(monkeypatch):
    _application()
    monkeypatch.setattr(lifecycle_module, "QLocalServer", _Server)
    monkeypatch.setattr(lifecycle_module, "QLockFile", _HeldLock)
    socket = _ForwardSocket()
    monkeypatch.setattr(lifecycle_module, "QLocalSocket", lambda *_args: socket)
    broker = SingleInstanceBroker("fake-socket")

    assert broker.start_or_forward({"command": "open_session", "session_id": "exact-id"}) is False
    assert socket.payload.endswith(b"\n")
    assert b'"session_id":"exact-id"' in socket.payload


def test_forwarder_waits_for_complete_split_acknowledgement(monkeypatch):
    _application()
    monkeypatch.setattr(lifecycle_module, "QLocalServer", _Server)
    monkeypatch.setattr(lifecycle_module, "QLockFile", _HeldLock)

    class SplitSocket(_ForwardSocket):
        waiting = True

        def bytesAvailable(self):
            return 0 if self.waiting else super().bytesAvailable()

        def waitForReadyRead(self, timeout):
            self.waiting = False
            return super().waitForReadyRead(timeout)

        def read(self, length):
            return super().read(min(length, 7))

    socket = SplitSocket()
    monkeypatch.setattr(lifecycle_module, "QLocalSocket", lambda *_args: socket)
    broker = SingleInstanceBroker("split-ack")
    assert broker.start_or_forward({"command": "focus"}) is False
    assert not socket.response
    assert socket.disconnected


@pytest.mark.parametrize("owns_lock", [False, True])
def test_connection_timeout_never_unlinks_a_socket(monkeypatch, owns_lock):
    _application()
    removals = []

    class Server(_Server):
        @staticmethod
        def removeServer(name):
            removals.append(name)
            return True

    class Socket(_ForwardSocket):
        LocalSocketError = QLocalSocket.LocalSocketError

        def __init__(self, *_args):
            super().__init__(connected=False)

        def error(self):
            return self.LocalSocketError.SocketTimeoutError

    monkeypatch.setattr(lifecycle_module, "QLocalServer", Server)
    monkeypatch.setattr(lifecycle_module, "QLocalSocket", Socket)
    monkeypatch.setattr(lifecycle_module, "QLockFile", _OwnedLock if owns_lock else _HeldLock)
    broker = SingleInstanceBroker("timeout-socket")
    with pytest.raises(InstanceLifecycleError, match="socket was retained"):
        broker.start_or_forward({"command": "focus"}, timeout_ms=100)
    assert not removals
    if owns_lock:
        assert broker._instance_lock.unlocked


def test_stale_socket_requires_owner_lock_and_refused_connection(monkeypatch):
    _application()
    events = []

    class Server(_Server):
        attempts = 0

        def listen(self, _name):
            self.attempts += 1
            events.append("listen")
            return self.attempts > 1

        @staticmethod
        def removeServer(_name):
            events.append("remove")
            return True

    class Socket(_ForwardSocket):
        LocalSocketError = QLocalSocket.LocalSocketError

        def __init__(self, *_args):
            super().__init__(connected=False)

    monkeypatch.setattr(lifecycle_module, "QLocalServer", Server)
    monkeypatch.setattr(lifecycle_module, "QLocalSocket", Socket)
    monkeypatch.setattr(lifecycle_module, "QLockFile", _OwnedLock)
    broker = SingleInstanceBroker("stale-socket")
    assert broker.start_or_forward({"command": "focus"})
    assert events == ["listen", "remove", "listen"]
    assert not broker._instance_lock.unlocked
    broker.close()
    assert broker._instance_lock.unlocked


def test_connectable_server_is_retained_even_when_lock_was_unclaimed(monkeypatch):
    _application()
    monkeypatch.setattr(lifecycle_module, "QLocalServer", _Server)
    monkeypatch.setattr(lifecycle_module, "QLockFile", _OwnedLock)
    socket = _ForwardSocket()
    monkeypatch.setattr(lifecycle_module, "QLocalSocket", lambda *_args: socket)
    broker = SingleInstanceBroker("connectable-socket")
    assert broker.start_or_forward({"command": "focus"}) is False
    assert broker._instance_lock.unlocked


def test_forwarder_disconnects_if_serialized_request_exceeds_wire_limit(monkeypatch):
    _application()
    monkeypatch.setattr(lifecycle_module, "QLocalServer", _Server)
    monkeypatch.setattr(lifecycle_module, "QLockFile", _HeldLock)
    socket = _ForwardSocket()
    monkeypatch.setattr(lifecycle_module, "QLocalSocket", lambda *_args: socket)
    monkeypatch.setattr(lifecycle_module, "MAX_MESSAGE_BYTES", 20)
    broker = SingleInstanceBroker("fake-socket")

    with pytest.raises(InstanceLifecycleError, match="byte limit"):
        broker.start_or_forward({"command": "focus"})
    assert socket.disconnected
    assert socket.aborted


def test_accept_connections_ignores_socket_created_without_pending_connection():
    broker = SingleInstanceBroker("reader-socket")

    class EmptyServer:
        pending = True

        def hasPendingConnections(self):
            return self.pending

        def nextPendingConnection(self):
            self.pending = False
            return None

    broker.server = EmptyServer()
    broker._accept_connections()
    assert broker._buffers == {}


class _ReadSocket:
    def __init__(self, *chunks):
        self.chunks = list(chunks)
        self.writes = []
        self.disconnected = False

    def read(self, length):
        if not self.chunks:
            return b""
        chunk = self.chunks.pop(0)
        if len(chunk) > length:
            self.chunks.insert(0, chunk[length:])
        return chunk[:length]

    def write(self, payload):
        self.writes.append(bytes(payload))
        return len(payload)

    def disconnectFromServer(self):
        self.disconnected = True

    def flush(self):
        pass


def test_pending_client_limit_and_expiry_release_buffers_and_socket_objects():
    _application()
    broker = SingleInstanceBroker("bounded-client-test")

    class Signal:
        def __init__(self):
            self.callbacks = []

        def connect(self, callback):
            self.callbacks.append(callback)

        def emit(self):
            for callback in self.callbacks:
                callback()

    class PendingSocket(_ReadSocket):
        def __init__(self):
            super().__init__(b'{"command":')
            self.readyRead = Signal()
            self.disconnected = Signal()
            self.aborted = False
            self.deleted = False
            self.buffer_limit = None

        def bytesAvailable(self):
            return len(self.chunks[0]) if self.chunks else 0

        def setReadBufferSize(self, limit):
            self.buffer_limit = limit

        def abort(self):
            self.aborted = True
            self.disconnected.emit()

        def deleteLater(self):
            self.deleted = True

    clients = [PendingSocket() for _ in range(lifecycle_module.MAX_CONNECTIONS + 1)]

    class PendingServer:
        def __init__(self):
            self.pending = list(clients)

        def hasPendingConnections(self):
            return bool(self.pending)

        def nextPendingConnection(self):
            return self.pending.pop(0)

        def close(self):
            pass

    broker.server = PendingServer()
    broker._accept_connections()
    assert len(broker._clients) == lifecycle_module.MAX_CONNECTIONS
    assert len(broker._buffers) == lifecycle_module.MAX_CONNECTIONS
    assert clients[-1].aborted and clients[-1].deleted
    assert all(client.buffer_limit == MAX_MESSAGE_BYTES + 1 for client in clients[:-1])
    first = clients[0]
    broker._deadlines[id(first)].timeout.emit()
    assert first.aborted and first.deleted
    assert id(first) not in broker._buffers
    assert id(first) not in broker._clients
    assert id(first) not in broker._deadlines
    broker.close()
    assert not broker._buffers and not broker._clients and not broker._deadlines
    assert all(client.aborted and client.deleted for client in clients)


@pytest.mark.parametrize(
    "payload",
    [
        b"{" + b" " * MAX_MESSAGE_BYTES + b"}\n",
        b'{"request_id":"0123456789abcdef0123456789abcdef"}\n\n',
        b"not-json\n",
        b'{"command":"focus","request_id":"short"}\n',
        b'{"command":"unknown","request_id":"0123456789abcdef0123456789abcdef"}\n',
        b'{"command":"open_session","command":"focus","request_id":"0123456789abcdef0123456789abcdef"}\n',
        b'{"command":"focus","command":"focus","request_id":"0123456789abcdef0123456789abcdef"}\n',
        b'{"command":"focus","request_id":"wrong","request_id":"0123456789abcdef0123456789abcdef"}\n',
        b'{"command":"open_session","session_id":"old","session_id":"new","request_id":"0123456789abcdef0123456789abcdef"}\n',
        b'{"command":"doctor","\\u0063ommand":"focus","request_id":"0123456789abcdef0123456789abcdef"}\n',
    ],
)
def test_primary_rejects_oversized_malformed_or_unapproved_requests(payload):
    _application()
    broker = SingleInstanceBroker("reader-socket")
    received = []
    broker.request_received.connect(received.append)
    socket = _ReadSocket(payload)
    broker._buffers[id(socket)] = bytearray()

    broker._read_request(socket)

    assert len(socket.writes) == 1
    assert json.loads(socket.writes[0])["accepted"] is False
    assert socket.disconnected
    assert received == []


def test_primary_waits_for_newline_before_accepting_a_split_request():
    _application()
    broker = SingleInstanceBroker("reader-socket")
    received = []
    broker.request_received.connect(received.append)
    request = b'{"command":"focus","request_id":"0123456789abcdef0123456789abcdef"}\n'
    socket = _ReadSocket(request[:20], request[20:])
    broker._buffers[id(socket)] = bytearray()

    broker._read_request(socket)
    assert socket.writes == []
    broker._read_request(socket)
    # A queued readyRead after the reply cannot dispatch a second command on
    # the same client or recreate its already released request buffer.
    socket.chunks.append(request)
    broker._read_request(socket)

    assert received == [{"command": "focus"}]
    assert socket.chunks == [request]
    assert [json.loads(response) for response in socket.writes] == [
        {"accepted": True, "request_id": "0123456789abcdef0123456789abcdef"}
    ]


def test_primary_server_close_disconnects_pending_local_clients():
    app = _application()
    name = instance_socket_name(user_identity="pending-" + uuid4().hex)
    primary = SingleInstanceBroker(name)
    client = QLocalSocket()
    assert primary.start_or_forward({"command": "focus"})
    client.connectToServer(name)
    assert client.waitForConnected(1000)
    assert primary.server.waitForNewConnection(1000)
    app.processEvents()
    assert primary.server.findChildren(QLocalSocket)

    primary.close()

    assert client.waitForDisconnected(1000)
    client.abort()
    primary.deleteLater()
    app.processEvents()
    QLocalServer.removeServer(name)
