"""Synthetic project watcher terminal-state controls, with no child process."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.ui import project_watch_process as watcher


class Signal:
    def __init__(self):
        self.events = []
        self.callback = None

    def emit(self, *values):
        self.events.append(values)
        if self.callback is not None:
            self.callback(*values)

    def connect(self, callback):
        self.callback = callback


class Timer:
    def __init__(self, _parent=None):
        self.timeout = Signal()
        self.stops = 0
        self.starts = []

    def stop(self):
        self.stops += 1

    def start(self, ms):
        self.starts.append(ms)

    def setSingleShot(self, _enabled):
        pass


class Process:
    def __init__(self):
        self.running = True
        self.stdout = b""
        self.stderr = b""
        self.stdout_reads = 0
        self.stderr_reads = 0
        self.writes = []
        self.write_closes = 0
        self.deleted = 0

    def state(self):
        return "running" if self.running else "stopped"

    def processId(self):
        return 101

    def write(self, payload):
        self.writes.append(payload)

    def closeWriteChannel(self):
        self.write_closes += 1

    def readAllStandardOutput(self):
        self.stdout_reads += 1
        data, self.stdout = self.stdout, b""
        return data

    def readAllStandardError(self):
        self.stderr_reads += 1
        data, self.stderr = self.stderr, b""
        return data

    def deleteLater(self):
        self.deleted += 1


def frame(event, generation=1):
    return json.dumps({"v": 1, "generation": generation, "event": event}).encode() + b"\n"


class Host:
    _started = watcher.ProjectWatchProcess._started
    _read_stdout = watcher.ProjectWatchProcess._read_stdout
    _read_stderr = watcher.ProjectWatchProcess._read_stderr
    _message = watcher.ProjectWatchProcess._message
    _timeout = watcher.ProjectWatchProcess._timeout
    _error = watcher.ProjectWatchProcess._error
    _fail = watcher.ProjectWatchProcess._fail
    _stop = watcher.ProjectWatchProcess._stop
    _process_finished = watcher.ProjectWatchProcess._process_finished

    def __init__(self, process):
        self._generation = 1
        self._closed = False
        self._pending = None
        self._terminate_timeout_ms = 250
        self._grouped_supervisor = False
        self.state = watcher._ProcessState(1, Timer(), bytearray())
        self._processes = {process: self.state}
        self.ready = Signal()
        self.changed = Signal()
        self.failed = Signal()
        self.finished = Signal()
        self.pending_starts = 0

    def _start_pending(self):
        self.pending_starts += 1


class ProjectWatchTerminalFramesTest(unittest.TestCase):
    def setUp(self):
        self.process = Process()
        self.host = Host(self.process)
        self.closed_jobs = []
        self.assigned_jobs = []

        def assign(pid):
            self.assigned_jobs.append(pid)
            return 500

        self.platform = SimpleNamespace(name="posix")
        for key, value in {
            "QProcess": SimpleNamespace(ProcessState=SimpleNamespace(NotRunning="stopped")),
            "QTimer": Timer,
            "isValid": lambda obj: obj is not None,
            "os": self.platform,
            "_assign_kill_job_on_close": assign,
            "_close_job_handle": self.closed_jobs.append,
        }.items():
            active = patch.object(watcher, key, value)
            active.start()
            self.addCleanup(active.stop)

    def feed(self, payload):
        self.process.stdout += payload
        self.host._read_stdout(self.process)

    def assert_no_recovery_signal(self):
        self.assertEqual(self.host.ready.events, [])
        self.assertEqual(self.host.changed.events, [])
        self.assertTrue(self.host.state.failed)
        self.assertTrue(self.host.state.stopping)
        self.assertEqual(self.host.failed.events, [(1,)])
        self.assertEqual(self.host.state.buffer, bytearray())

    def test_healthy_request_and_ready_changed_are_unchanged(self):
        path = Path("/synthetic/project.yml")
        self.host._started(self.process, path)
        self.host._started(self.process, path)
        self.assertEqual(len(self.process.writes), 1)
        self.assertEqual(json.loads(self.process.writes[0]), {
            "v": 1, "generation": 1, "file": str(path), "directory": str(path.parent),
        })
        self.feed(frame("ready") + frame("changed"))
        self.assertEqual(self.host.ready.events, [(1,)])
        self.assertEqual(self.host.changed.events, [(1,)])
        self.assertEqual(self.host.failed.events, [])
        self.assertTrue(self.host.state.settled)
        self.assertFalse(self.host.state.stopping)

    def test_timeout_before_start_neither_writes_request_nor_resurrects(self):
        self.host._timeout(self.process)
        self.host._started(self.process, Path("/synthetic/project.yml"))
        self.assertEqual(self.process.writes, [])
        self.feed(frame("ready") + frame("changed"))
        self.assert_no_recovery_signal()
        self.assertEqual(self.process.write_closes, 1)

    def test_invalid_frame_then_ready_changed_in_same_buffer_cannot_resurrect(self):
        self.feed(b'{"v":99,"generation":1,"event":"ready"}\n' + frame("ready") + frame("changed"))
        self.assert_no_recovery_signal()

    def test_duplicate_keys_cannot_admit_a_watcher_ready_frame(self):
        for raw in (
            b'{"v":99,"v":1,"generation":1,"event":"ready"}\n',
            b'{"v":1,"generation":2,"generation":1,"event":"ready"}\n',
            b'{"v":1,"generation":1,"event":"error","event":"ready"}\n',
            b'{"v":1,"generation":1,"event":"ready","event":"ready"}\n',
            b'{"v":1,"generation":1,"\\u0065vent":"error","event":"ready"}\n',
        ):
            with self.subTest(raw=raw):
                self.process = Process()
                self.host = Host(self.process)
                self.feed(raw + frame("ready") + frame("changed"))
                self.assert_no_recovery_signal()
                self.assertEqual(self.process.write_closes, 1)

    def test_duplicate_key_after_ready_cannot_emit_a_change(self):
        self.feed(frame("ready"))
        self.feed(b'{"v":1,"generation":1,"event":"error","event":"changed"}\n' + frame("changed"))
        self.assertEqual(self.host.ready.events, [(1,)])
        self.assertEqual(self.host.changed.events, [])
        self.assertEqual(self.host.failed.events, [(1,)])
        self.assertTrue(self.host.state.failed)
        self.assertTrue(self.host.state.stopping)

    def test_bounded_but_excessively_nested_frame_fails_without_raising(self):
        raw = b"[" * 1500 + b"0" + b"]" * 1500 + b"\n"
        self.assertLess(len(raw), watcher._MAX_LINE)
        self.feed(raw + frame("ready") + frame("changed"))
        self.assert_no_recovery_signal()

    def test_decoder_recursion_failure_is_terminal_on_all_platforms(self):
        raw = frame("ready") + frame("changed")
        # Decoder recursion limits differ across Python builds; a decoder
        # exception at the admitted boundary must always retire this watcher.
        with patch.object(watcher.json, "loads", side_effect=RecursionError("decoder depth")):
            self.feed(raw)
        self.assert_no_recovery_signal()

    def test_non_integer_and_nonfinite_numbers_remain_terminal(self):
        for version in (b"1.0", b"1e0", b"NaN", b"Infinity", b"-Infinity", b"1e999"):
            with self.subTest(version=version):
                self.process = Process()
                self.host = Host(self.process)
                self.feed(b'{"v":' + version + b',"generation":1,"event":"ready"}\n' + frame("ready"))
                self.assert_no_recovery_signal()

    def test_valid_fragmented_frames_still_dispatch_once_in_order(self):
        ready, changed = frame("ready"), frame("changed")
        self.feed(ready[:10])
        self.assertEqual(self.host.ready.events, [])
        self.feed(ready[10:] + changed[:5])
        self.assertEqual(self.host.ready.events, [(1,)])
        self.assertEqual(self.host.changed.events, [])
        self.feed(changed[5:])
        self.assertEqual(self.host.changed.events, [(1,)])
        self.assertEqual(self.host.failed.events, [])
        self.assertEqual(self.host.state.buffer, bytearray())

    def test_duplicate_ready_terminal_error_ignores_following_change(self):
        self.feed(frame("ready"))
        self.assertEqual(self.host.ready.events, [(1,)])
        self.feed(frame("ready") + frame("changed"))
        self.assertEqual(self.host.failed.events, [(1,)])
        self.assertEqual(self.host.changed.events, [])
        self.assertTrue(self.host.state.failed)

    def test_stderr_failure_ignores_later_stdout_and_drains_late_stderr(self):
        self.process.stderr = b"x" * (watcher._MAX_STDERR + 1)
        self.host._read_stderr(self.process)
        self.feed(frame("ready") + frame("changed"))
        self.process.stderr = b"late"
        self.host._read_stderr(self.process)
        self.assert_no_recovery_signal()
        self.assertEqual(self.process.stderr, b"")
        self.assertEqual(self.process.stderr_reads, 2)

    def test_superseded_start_cannot_send_obsolete_request(self):
        self.host._generation = 2
        self.host._stop(self.process)
        self.host._started(self.process, Path("/synthetic/project.yml"))
        self.feed(frame("ready") + frame("changed"))
        self.assertEqual(self.process.writes, [])
        self.assertEqual(self.host.ready.events, [])
        self.assertEqual(self.host.changed.events, [])
        self.assertEqual(self.host.failed.events, [])
        self.assertEqual(self.process.write_closes, 1)

    def test_reentrant_stop_on_ready_ignores_rest_of_same_buffer(self):
        self.host.ready.callback = lambda _generation: self.host._stop(self.process)
        self.feed(frame("ready") + frame("changed"))
        self.assertEqual(self.host.ready.events, [(1,)])
        self.assertEqual(self.host.changed.events, [])
        self.assertEqual(self.host.failed.events, [])
        self.assertTrue(self.host.state.stopping)

    def test_terminal_cleanup_releases_process_without_duplicate_failure(self):
        self.host._timeout(self.process)
        self.process.running = False
        self.host._process_finished(self.process)
        self.host._process_finished(self.process)
        self.assertEqual(self.host.failed.events, [(1,)])
        self.assertEqual(self.host._processes, {})
        self.assertEqual(self.process.deleted, 1)
        self.assertEqual(self.host.pending_starts, 1)
        self.assertEqual(self.closed_jobs, [None])

    def test_windows_job_assignment_only_for_live_start(self):
        self.platform.name = "nt"
        self.host._timeout(self.process)
        self.host._started(self.process, Path("/synthetic/project.yml"))
        self.assertEqual(self.assigned_jobs, [])
        self.assertEqual(self.process.writes, [])
        fresh = Process()
        healthy = Host(fresh)
        healthy._started(fresh, Path("/synthetic/project.yml"))
        self.assertEqual(self.assigned_jobs, [101])
        self.assertEqual(healthy.state.job, 500)
        self.assertEqual(len(fresh.writes), 1)

    def test_oversized_buffer_is_discarded_after_failure(self):
        self.feed(b"x" * (watcher._MAX_STDOUT_BUFFER + 1))
        self.assert_no_recovery_signal()
        self.feed(frame("ready"))
        self.assert_no_recovery_signal()
        self.assertEqual(self.process.stdout, b"")


if __name__ == "__main__":
    unittest.main()
