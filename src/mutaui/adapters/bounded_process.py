"""Bound CLI capture memory and time without waiting on inherited pipe handles."""

from __future__ import annotations

import math
import os
import subprocess
import tempfile
import time
from collections.abc import Mapping, Sequence
from threading import Event
from typing import BinaryIO


# A terminated child may not become waitable immediately. Keep this final
# reap attempt finite even after the command deadline or cancellation.
_CLEANUP_WAIT_SECONDS = 0.25


class CommandOutputLimitError(RuntimeError):
    """The process exceeded its combined stdout/stderr capture budget."""


class CommandCancelledError(RuntimeError):
    """The caller cancelled the subprocess before it completed."""


def _read_capture(stream: BinaryIO, limit: int) -> bytes:
    """Read at most limit bytes without allocating the cap for a tiny capture."""
    if limit <= 0:
        return b""
    # The CLI has exited, but an inherited handle may still append. Read one
    # byte beyond the observed size and continue only if it was actually filled.
    initial = min(limit, os.fstat(stream.fileno()).st_size + 1)
    first = stream.read(initial)
    if len(first) < initial or initial == limit:
        return first
    parts = [first]
    remaining = limit - len(first)
    while remaining:
        requested = min(remaining, 64 * 1024)
        chunk = stream.read(requested)
        if chunk:
            parts.append(chunk)
        if len(chunk) < requested:
            break
        remaining -= len(chunk)
    return b"".join(parts)


def run_bounded_command(
    argv: Sequence[str],
    *,
    env: Mapping[str, str],
    timeout: float,
    creationflags: int = 0,
    stdin: int = subprocess.DEVNULL,
    shell: bool = False,
    max_output_bytes: int = 16 * 1024 * 1024,
    cancel_event: Event | None = None,
) -> subprocess.CompletedProcess[str]:
    """Capture UTF-8 CLI output with a finite byte budget and wall-clock deadline.

    Temporary anonymous files keep capture out of RAM and avoid inherited-pipe
    hangs when the native CLI starts its daemon. Check the combined size while
    it runs; only bounded contents are ever read back into Python. Failure
    cleanup has a separate bounded reap grace, not an unbounded wait.
    """
    if (
        shell
        or isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
        or type(max_output_bytes) is not int
        or max_output_bytes < 1
    ):
        raise ValueError("A finite timeout, positive output limit and shell=False are required.")
    if cancel_event is not None and cancel_event.is_set():
        raise CommandCancelledError("CLI command cancelled.")
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        # Popen.__exit__ waits without a timeout. Own this exact child directly
        # so the failure path does not reintroduce that implicit wait.
        process = subprocess.Popen(  # noqa: S603 - caller supplies validated argv, shell=False
            list(argv),
            stdin=stdin,
            stdout=output,
            stderr=errors,
            env=env,
            creationflags=creationflags,
            shell=False,
        )
        try:
            deadline = time.monotonic() + timeout
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise CommandCancelledError("CLI command cancelled.")
                captured = os.fstat(output.fileno()).st_size + os.fstat(errors.fileno()).st_size
                if captured > max_output_bytes:
                    raise CommandOutputLimitError(
                        f"CLI output exceeded the {max_output_bytes} byte limit; result is incomplete."
                    )
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(list(argv), timeout)
                try:
                    process.wait(timeout=min(0.025, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
            output.seek(0)
            errors.seek(0)
            stdout = _read_capture(output, max_output_bytes + 1)
            stderr = _read_capture(errors, max_output_bytes + 1 - len(stdout))
            if len(stdout) + len(stderr) > max_output_bytes:
                raise CommandOutputLimitError(
                    f"CLI output exceeded the {max_output_bytes} byte limit; result is incomplete."
                )
            return subprocess.CompletedProcess(
                list(argv),
                process.returncode,
                stdout.decode("utf-8", errors="replace"),
                stderr.decode("utf-8", errors="replace"),
            )
        except BaseException as failure:
            # Do not signal a PID, process group, or daemon discovered later.
            # A failed kill or reap must not mask the original typed outcome.
            try:
                process.kill()
            except Exception:
                pass
            try:
                process.wait(timeout=_CLEANUP_WAIT_SECONDS)
            except Exception:
                failure.add_note("CLI child cleanup could not be verified within the bounded grace.")
            raise
        finally:
            # stdout/stderr are the temporary files above. Close any pipe
            # Popen itself owns (e.g. stdin=PIPE) without its waiting __exit__.
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
