"""Synthetic single-instance handoff ordering; no real sockets or UI."""

from __future__ import annotations

import json
import os
import unittest

from mutaui.services.instance_lifecycle import (
    InstanceLifecycleError,
    MAX_MESSAGE_BYTES,
    SingleInstanceBroker,
)


REQUEST_ID = "0123456789abcdef0123456789abcdef"
PROJECT_PATH = r"C:\synthetic\mutagen.yml" if os.name == "nt" else "/synthetic/mutagen.yml"


def request(command="open_project", **extra):
    return json.dumps({"command": command, "request_id": REQUEST_ID, **extra}).encode() + b"\n"


class Socket:
    def __init__(self, chunks, events):
        self.chunks = list(chunks)
        self.events = events
        self.writes = []
        self.alive = True

    def read(self, count):
        if not self.chunks:
            return b""
        chunk = self.chunks.pop(0)
        if len(chunk) > count:
            self.chunks.insert(0, chunk[count:])
        return chunk[:count]

    def write(self, payload):
        if not self.alive:
            raise RuntimeError("synthetic socket disposed during modal callback")
        self.writes.append(payload)
        self.events.append("write")
        return len(payload)

    def flush(self):
        self.events.append("flush")

    def disconnectFromServer(self):
        self.events.append("disconnect")


class Signal:
    def __init__(self, events):
        self.events = events
        self.messages = []
        self.callback = None

    def emit(self, message):
        self.messages.append(message)
        self.events.append("dispatch")
        if self.callback is not None:
            self.callback(message)


class Broker:
    _read_request = SingleInstanceBroker._read_request
    _reply = SingleInstanceBroker._reply

    def __init__(self, socket, events):
        self._buffers = {id(socket): bytearray()}
        self.request_received = Signal(events)


class InstanceAckBeforeDispatchTest(unittest.TestCase):
    def fixture(self, *chunks):
        events = []
        socket = Socket(chunks, events)
        broker = Broker(socket, events)
        return broker, socket, events

    def accepted(self, socket):
        self.assertEqual([json.loads(payload) for payload in socket.writes], [
            {"accepted": True, "request_id": REQUEST_ID},
        ])

    def test_modal_project_handler_sees_flushed_receipt_before_dispatch(self):
        broker, socket, events = self.fixture(request(path=PROJECT_PATH))

        def modal(_message):
            # The actual open_project route can remain inside dialog.exec().
            self.accepted(socket)
            self.assertNotIn(id(socket), broker._buffers)
            self.assertEqual(events, ["write", "flush", "disconnect", "dispatch"])

        broker.request_received.callback = modal
        broker._read_request(socket)
        self.assertEqual(broker.request_received.messages, [{"command": "open_project", "path": PROJECT_PATH}])

    def test_nested_ready_read_of_same_frame_cannot_dispatch_twice(self):
        broker, socket, events = self.fixture(request(path=PROJECT_PATH))

        def reenter(_message):
            if len(broker.request_received.messages) == 1:
                broker._read_request(socket)

        broker.request_received.callback = reenter
        broker._read_request(socket)
        self.accepted(socket)
        self.assertEqual(len(broker.request_received.messages), 1)
        self.assertEqual(events, ["write", "flush", "disconnect", "dispatch"])

    def test_modal_handler_may_dispose_socket_after_ack_without_late_write(self):
        broker, socket, _events = self.fixture(request(path=PROJECT_PATH))
        broker.request_received.callback = lambda _message: setattr(socket, "alive", False)
        broker._read_request(socket)
        self.accepted(socket)
        self.assertFalse(socket.alive)

    def test_split_frame_preserves_receipt_id_and_ignores_later_bytes(self):
        payload = request("focus")
        broker, socket, events = self.fixture(payload[:20], payload[20:])
        broker._read_request(socket)
        self.assertEqual(events, [])
        self.assertEqual(broker.request_received.messages, [])
        broker._read_request(socket)
        self.accepted(socket)
        socket.chunks.append(payload)
        broker._read_request(socket)
        self.assertEqual(socket.chunks, [payload])
        self.assertEqual(broker.request_received.messages, [{"command": "focus"}])
        self.assertEqual(events, ["write", "flush", "disconnect", "dispatch"])

    def test_invalid_framing_route_and_argument_preserve_refusal(self):
        for payload in (
            b"not-json\n",
            request("unknown"),
            request("open_project", path="relative.yml"),
            request("focus") + b"\n",
            b"x" * (MAX_MESSAGE_BYTES + 1),
        ):
            with self.subTest(payload=payload[:100]):
                broker, socket, events = self.fixture(payload)
                broker._read_request(socket)
                self.assertEqual(len(socket.writes), 1)
                self.assertIs(json.loads(socket.writes[0])["accepted"], False)
                self.assertEqual(broker.request_received.messages, [])
                self.assertEqual(events, ["write", "flush", "disconnect"])

    def test_accepted_handoff_is_not_a_later_action_success_receipt(self):
        broker, socket, events = self.fixture(request("doctor"))

        def synthetic_handler_error(_message):
            raise InstanceLifecycleError("synthetic UI action failed after accepted handoff")

        broker.request_received.callback = synthetic_handler_error
        with self.assertRaises(InstanceLifecycleError):
            broker._read_request(socket)
        self.accepted(socket)
        self.assertEqual(events, ["write", "flush", "disconnect", "dispatch"])


if __name__ == "__main__":
    unittest.main()
