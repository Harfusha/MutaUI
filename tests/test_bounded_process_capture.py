"""Exercise bounded CLI capture with synthetic Python children and temporary files."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import unittest

from mutaui.adapters.bounded_process import (
    CommandCancelledError,
    CommandOutputLimitError,
    _read_capture,
    run_bounded_command,
)


def capture(code: str, *, limit: int = 1024, timeout: float = 3.0, cancel=None):
    return run_bounded_command(
        [sys.executable, "-c", code],
        env=os.environ,
        timeout=timeout,
        max_output_bytes=limit,
        cancel_event=cancel,
    )


class GrowingCapture:
    """Append synthetic bytes between the initial size observation and read."""

    def __init__(self, stream, suffix: bytes):
        self.stream = stream
        self.suffix = suffix
        self.requests: list[int] = []

    def fileno(self):
        return self.stream.fileno()

    def read(self, size: int):
        if not self.requests:
            self.stream.seek(0, os.SEEK_END)
            self.stream.write(self.suffix)
            self.stream.flush()
            self.stream.seek(0)
        self.requests.append(size)
        return self.stream.read(size)


class BoundedCaptureTests(unittest.TestCase):
    def test_exact_stdout_stderr_utf8_exit_and_empty(self):
        code = "import os; os.write(1, b'hello\\xc3\\xa9\\xff'); os.write(2, b'error'); raise SystemExit(7)"
        result = capture(code)
        self.assertEqual(result.args, [sys.executable, "-c", code])
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout, "helloé\ufffd")
        self.assertEqual(result.stderr, "error")
        empty = capture("pass")
        self.assertEqual((empty.returncode, empty.stdout, empty.stderr), (0, "", ""))

    def test_combined_cap_boundary_and_oversize(self):
        exact = capture("import os; os.write(1, b'x'*60); os.write(2, b'y'*40)", limit=100)
        self.assertEqual((exact.stdout, exact.stderr), ("x"*60, "y"*40))
        for code in (
            "import os; os.write(1, b'x'*101)",
            "import os; os.write(2, b'y'*101)",
            "import os; os.write(1, b'x'*60); os.write(2, b'y'*41)",
        ):
            with self.subTest(code=code), self.assertRaises(CommandOutputLimitError):
                capture(code, limit=100)

    def test_large_exact_capture_preserved(self):
        size = 2 * 1024 * 1024
        exact = capture(f"import os; os.write(1, b'x'*{size}); os.write(2, b'y'*17)", limit=size+17)
        self.assertEqual((exact.stdout, exact.stderr), ("x"*size, "y"*17))

    def test_tiny_read_requests_only_observed_size_plus_sentinel(self):
        with tempfile.TemporaryFile() as stream:
            stream.write(b"x"*64)
            stream.flush()
            stream.seek(0)
            wrapped = GrowingCapture(stream, b"")
            self.assertEqual(_read_capture(wrapped, 16*1024*1024+1), b"x"*64)
            self.assertEqual(wrapped.requests, [65])
            self.assertEqual(_read_capture(wrapped, 0), b"")
            self.assertEqual(wrapped.requests, [65])

    def test_growth_remains_bounded_and_complete(self):
        for prefix, suffix, cap in (
            (b"", b"g"*17, 100),
            (b"x"*64, b"g"*200_000, 65_550),
            (b"x"*64, b"g"*200_000, 300_000),
            (b"x"*64, b"", 32),
        ):
            with self.subTest(prefix=len(prefix), suffix=len(suffix), cap=cap):
                with tempfile.TemporaryFile() as stream:
                    stream.write(prefix)
                    stream.flush()
                    stream.seek(0)
                    wrapped = GrowingCapture(stream, suffix)
                    self.assertEqual(_read_capture(wrapped, cap), (prefix+suffix)[:cap])
                    self.assertEqual(wrapped.requests[0], min(cap,len(prefix)+1))
                    self.assertTrue(all(0 < n <= 64*1024 for n in wrapped.requests[1:]))

    def test_timeout_and_already_cancelled_are_not_success(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            capture("import time; time.sleep(5)", timeout=0.1)
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaises(CommandCancelledError):
            capture("raise SystemExit(99)", cancel=cancelled)

    def test_cancel_during_capture(self):
        cancelled = threading.Event()
        timer = threading.Timer(0.1, cancelled.set)
        timer.start()
        try:
            with self.assertRaises(CommandCancelledError):
                capture("import time; time.sleep(5)", cancel=cancelled)
        finally:
            timer.cancel()
            timer.join()


if __name__ == "__main__":
    unittest.main()
