"""Command-output contracts; Win32 ports below are fault injection, not native proof."""

from __future__ import annotations

import ctypes
import io
import os
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import app
from mutaui import __version__
from mutaui.adapters._win32_stdio import write_standard_handle
from mutaui.services import command_line


class RecordingStream(io.StringIO):
    def __init__(self, failure=""):
        super().__init__()
        self.failure = failure
        self.flush_count = 0

    def write(self, text):
        if self.failure == "write":
            raise OSError("closed pipe")
        if self.failure == "short":
            return super().write(text[:-1])
        return super().write(text)

    def flush(self):
        self.flush_count += 1
        if self.failure == "flush":
            raise OSError("flush failed")
        return super().flush()


@pytest.mark.parametrize("error", [False, True])
def test_available_launch_stream_is_flushed_and_remains_owned_by_caller(monkeypatch, error):
    output, diagnostics = RecordingStream(), RecordingStream()
    state = SimpleNamespace(stdout=output, stderr=diagnostics, platform="win32")
    monkeypatch.setattr(command_line, "sys", state)
    monkeypatch.setattr(
        command_line, "write_standard_handle", lambda *_a, **_kw: pytest.fail("stream is available")
    )

    assert command_line.write_launch_output("verze ✓\n", error=error)

    selected, other = (diagnostics, output) if error else (output, diagnostics)
    assert selected.getvalue() == "verze ✓\n"
    assert selected.flush_count == 1
    assert not selected.closed
    assert other.getvalue() == ""
    assert state.stdout is output and state.stderr is diagnostics


@pytest.mark.parametrize("failure", ["write", "short", "flush", "closed"])
def test_stream_write_failures_never_report_success_or_switch_destination(monkeypatch, failure):
    stream = RecordingStream(failure)
    if failure == "closed":
        stream.close()
    monkeypatch.setattr(
        command_line,
        "write_standard_handle",
        lambda *_a, **_kw: pytest.fail("no fallback on failure"),
    )

    assert not command_line.write_launch_output("9.7.0\n", file=stream)
    assert stream.closed is (failure == "closed")


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_unavailable_nonwindows_output_returns_failure_without_allocating_stream(
    monkeypatch, platform
):
    state = SimpleNamespace(stdout=None, stderr=None, platform=platform)
    monkeypatch.setattr(command_line, "sys", state)
    monkeypatch.setattr(
        command_line, "write_standard_handle", lambda *_a, **_kw: pytest.fail("Win32 only")
    )

    assert not command_line.write_launch_output("version\n")
    assert state.stdout is None and state.stderr is None


@pytest.mark.parametrize("error", [False, True])
def test_windowed_output_encodes_utf8_and_selects_only_requested_standard_handle(
    monkeypatch, error
):
    state = SimpleNamespace(stdout=None, stderr=None, platform="win32")
    monkeypatch.setattr(command_line, "sys", state)
    native_port = Mock()
    monkeypatch.setattr(command_line, "write_standard_handle", native_port)

    assert command_line.write_launch_output("nápověda\n", error=error)

    native_port.assert_called_once_with("nápověda\n".encode(), error=error)
    assert state.stdout is None and state.stderr is None


@pytest.mark.parametrize("error", [False, True])
@pytest.mark.parametrize("partial", [False, True])
def test_win32_write_port_completes_partial_bytes_without_closing_borrowed_handle(
    monkeypatch, error, partial
):
    captured = bytearray()
    payload = "nápověda\n".encode() + b"\x00tail"

    def write(handle, buffer, count, written, overlapped):
        assert handle == 123
        assert overlapped is None
        accepted = min(count, 3) if partial else count
        captured.extend(ctypes.string_at(buffer, accepted))
        ctypes.cast(written, ctypes.POINTER(wintypes.DWORD)).contents.value = accepted
        return True

    native_port = SimpleNamespace(
        GetStdHandle=Mock(return_value=123), WriteFile=Mock(side_effect=write)
    )
    monkeypatch.setitem(vars(ctypes), "WinDLL", Mock(return_value=native_port))

    write_standard_handle(payload, error=error)

    assert bytes(captured) == payload
    native_port.GetStdHandle.assert_called_once_with(0xFFFFFFF4 if error else 0xFFFFFFF5)
    assert native_port.GetStdHandle.restype is wintypes.HANDLE
    assert native_port.WriteFile.call_count == ((len(payload) + 2) // 3 if partial else 1)
    # This port deliberately has no CloseHandle, SetStdHandle, or console API.


@pytest.mark.parametrize("handle", [None, 0, ctypes.c_void_p(-1).value])
def test_win32_write_port_rejects_missing_or_invalid_handles_before_writing(monkeypatch, handle):
    native_port = SimpleNamespace(GetStdHandle=Mock(return_value=handle), WriteFile=Mock())
    monkeypatch.setitem(vars(ctypes), "WinDLL", Mock(return_value=native_port))

    with pytest.raises(OSError, match="No inherited"):
        write_standard_handle(b"version\n")

    native_port.WriteFile.assert_not_called()


@pytest.mark.parametrize("failure", ["native_error", "zero_bytes", "invalid_count"])
def test_win32_write_port_rejects_failed_or_nonprogressing_writes(monkeypatch, failure):
    def write(_handle, _buffer, count, written, _overlapped):
        ctypes.cast(written, ctypes.POINTER(wintypes.DWORD)).contents.value = (
            count + 1 if failure == "invalid_count" else 0
        )
        return failure != "native_error"

    native_port = SimpleNamespace(
        GetStdHandle=Mock(return_value=123), WriteFile=Mock(side_effect=write)
    )
    monkeypatch.setitem(vars(ctypes), "WinDLL", Mock(return_value=native_port))

    with pytest.raises(OSError):
        write_standard_handle(b"version\n")

    assert native_port.WriteFile.call_count == 1


@pytest.mark.parametrize("failed", [False, True])
def test_version_exits_without_qt_and_reports_windowed_output_failure(monkeypatch, failed):
    monkeypatch.setattr(app._sys, "argv", ["mutagen-control", "--version"])
    monkeypatch.setattr(
        app, "_QApplication", lambda *_a: pytest.fail("version must not initialize Qt")
    )
    state = SimpleNamespace(stdout=None, stderr=None, platform="win32")
    monkeypatch.setattr(command_line, "sys", state)
    port = Mock(side_effect=OSError("output unavailable") if failed else None)
    monkeypatch.setattr(command_line, "write_standard_handle", port)

    assert app.main() == (1 if failed else 0)

    port.assert_called_once_with(f"{__version__}\n".encode(), error=False)


@pytest.mark.parametrize("argument,exit_code,error", [("--help", 0, False), ("--unknown", 2, True)])
@pytest.mark.parametrize("failed", [False, True])
def test_help_and_argument_diagnostics_share_windowed_output_and_exit_contract(
    monkeypatch, argument, exit_code, error, failed
):
    state = SimpleNamespace(stdout=None, stderr=None, platform="win32")
    monkeypatch.setattr(command_line, "sys", state)
    port = Mock(side_effect=OSError("output unavailable") if failed else None)
    monkeypatch.setattr(command_line, "write_standard_handle", port)

    with pytest.raises(SystemExit) as result:
        command_line.parse_launch_command([argument])

    assert result.value.code == (1 if failed else exit_code)
    ((payload,), keyword) = port.call_args
    assert payload.startswith(b"usage: mutagen-control")
    assert b"--version" in payload
    assert (b"error:" in payload) is error
    assert keyword == {"error": error}
    assert state.stdout is None and state.stderr is None


@pytest.mark.parametrize("argument,exit_code,error", [("--help", 0, False), ("--unknown", 2, True)])
def test_normal_help_and_parse_errors_keep_argparse_stream_and_exit_behavior(
    argument, exit_code, error, capsys
):
    with pytest.raises(SystemExit) as result:
        command_line.parse_launch_command([argument])

    assert result.value.code == exit_code
    captured = capsys.readouterr()
    selected, other = (captured.err, captured.out) if error else (captured.out, captured.err)
    assert selected.startswith("usage: mutagen-control")
    assert ("error:" in selected) is error
    assert not other


def test_explicit_argparse_help_destination_preserves_write_only_stream_contract():
    class WriteOnlyDestination:
        def __init__(self):
            self.output = ""

        def write(self, text):
            self.output += text

    output = WriteOnlyDestination()
    parser = command_line._LaunchArgumentParser(prog="mutagen-control")

    parser.print_help(output)

    assert output.output == parser.format_help()


_PYTHONW_SCRIPT = """
import ctypes
import sys
from ctypes import wintypes
mode = sys.argv.pop()
# pythonw can create Python streams when the parent passes valid pipe handles.
# Retain them: the fallback probe removes only the Python adapters, leaving
# real inherited operating-system handles alive and owned by the child process.
original_streams = (sys.stdout, sys.stderr)
if mode != 'default':
    sys.stdout = None
    sys.stderr = None
import app
from mutaui.services.command_line import write_launch_output
def no_gui(*args):
    raise AssertionError('launch command initialized Qt')
app._QApplication = no_gui
missing = mode == 'missing'
error = sys.argv[1] == '--unknown'
if missing:
    set_handle = ctypes.WinDLL('kernel32', use_last_error=True).SetStdHandle
    set_handle.argtypes = [wintypes.DWORD, wintypes.HANDLE]
    set_handle.restype = wintypes.BOOL
    assert set_handle(0xFFFFFFF4 if error else 0xFFFFFFF5, None)
try:
    status = app.main()
except SystemExit as exc:
    status = exc.code
if not missing and mode != 'default':
    assert write_launch_output('borrowed-handle-still-open\\n', error=error)
raise SystemExit(status)
"""


def _run_pythonw_launch(tmp_path, argument, mode):
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    assert pythonw.is_file(), "The Windows test environment must provide pythonw.exe"
    environment = dict(os.environ, MUTAGEN_CONTROL_CONFIG_DIR=str(tmp_path / "unused-profile"))

    result = subprocess.run(
        [str(pythonw), "-c", _PYTHONW_SCRIPT, argument, mode],
        cwd=Path(__file__).resolve().parents[1],
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
        check=False,
    )

    assert not (tmp_path / "unused-profile").exists()
    return result


@pytest.mark.skipif(
    sys.platform != "win32", reason="Native Windows pythonw inherited standard handles"
)
@pytest.mark.parametrize(
    "argument", ["--version", "--help", "--unknown"], ids=["version", "help", "invalid"]
)
@pytest.mark.parametrize("missing", [False, True], ids=["pipe", "missing_handle"])
def test_pythonw_launch_output_uses_real_inherited_handles(tmp_path, argument, missing):
    """Remove Python adapters; exercise real inherited handles and Win32 calls."""
    result = _run_pythonw_launch(tmp_path, argument, "missing" if missing else "pipe")

    if missing:
        assert result.returncode == 1
        assert result.stdout == result.stderr == b""
        return
    assert result.returncode == (2 if argument == "--unknown" else 0)
    selected, other = (
        (result.stderr, result.stdout)
        if argument == "--unknown"
        else (result.stdout, result.stderr)
    )
    assert other == b""
    assert selected.endswith(b"borrowed-handle-still-open\n")
    if argument == "--version":
        assert selected == f"{__version__}\nborrowed-handle-still-open\n".encode()
    else:
        assert selected.startswith(b"usage: mutagen-control")
        assert b"--version" in selected
        assert (b"error:" in selected) is (argument == "--unknown")


@pytest.mark.skipif(
    sys.platform != "win32", reason="Native Windows pythonw inherited standard handles"
)
@pytest.mark.parametrize(
    "argument", ["--version", "--help", "--unknown"], ids=["version", "help", "invalid"]
)
def test_pythonw_default_stream_routes_preserve_text_output_contract(tmp_path, argument):
    """Use the host's pythonw stream setup without assuming adapter availability."""
    result = _run_pythonw_launch(tmp_path, argument, "default")

    assert result.returncode == (2 if argument == "--unknown" else 0)
    selected, other = (
        (result.stderr, result.stdout)
        if argument == "--unknown"
        else (result.stdout, result.stderr)
    )
    assert other == b""
    if argument == "--version":
        assert selected in (f"{__version__}\n".encode(), f"{__version__}\r\n".encode())
    else:
        assert selected.startswith(b"usage: mutagen-control")
        assert selected.endswith(b"\n")
        assert b"--version" in selected
        assert (b"error:" in selected) is (argument == "--unknown")
