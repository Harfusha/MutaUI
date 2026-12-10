"""Reject corrupt daemon output before it can affect UI state or mutation scope."""

import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from mutaui.adapters.bounded_process import CommandOutputLimitError, run_bounded_command
from mutaui.adapters.mutagen_client import (
    MutagenClient,
    MutagenError,
    classify,
    parse_sessions_checked,
    validate_session_entry,
)


def test_running_cli_capture_can_be_cancelled_before_its_timeout(tmp_path):
    from mutaui.adapters.bounded_process import CommandCancelledError

    marker = tmp_path / "started"
    code = "from pathlib import Path; import sys, time; Path(sys.argv[1]).touch(); time.sleep(30)"
    cancel_event = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            run_bounded_command,
            [sys.executable, "-c", code, str(marker)],
            env=os.environ.copy(),
            timeout=10,
            cancel_event=cancel_event,
        )
        try:
            deadline = time.monotonic() + 5
            while not marker.is_file() and not future.done() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert marker.is_file(), "the child must be running when cancellation is requested"
        finally:
            cancel_event.set()
        with pytest.raises(CommandCancelledError):
            future.result(timeout=3)


def test_client_cancellation_stops_only_readonly_commands(tmp_path):
    from mutaui.adapters.bounded_process import CommandCancelledError

    marker = tmp_path / "ran"
    code = "from pathlib import Path; import sys; Path(sys.argv[1]).touch()"
    cancel_event = threading.Event()
    cancel_event.set()
    client = MutagenClient(sys.executable, readonly_cancel_event=cancel_event)
    with pytest.raises(CommandCancelledError):
        client.command(["-c", code, str(marker)], readonly=True)
    assert not marker.exists()

    client.command(["-c", code, str(marker)])
    assert marker.is_file()


@pytest.mark.parametrize(
    "field,value",
    [
        ("excludedConflicts", "broken"),
        ("excludedConflicts", -1),
        ("excludedConflicts", None),
        ("openConnections", True),
        ("totalInboundData", 1.2),
        ("totalOutboundData", None),
        ("totalFileSize", 10**400),
        ("conflicts", "bad"),
        ("conflicts", ["bad"]),
        ("labels", {"team": []}),
        ("lastError", {}),
        ("configuration", []),
        ("alpha", {"scanProblems": "bad"}),
        ("alpha", {"scanProblems": None}),
        ("beta", {"transitionProblems": None}),
        ("alpha", {"scanProblems": [{"path": [], "error": "failed"}]}),
        ("beta", {"transitionProblems": [{"path": "file", "error": {}}]}),
        ("alpha", {"scanned": "yes"}),
        ("alpha", {"protocol": True}),
        ("source", {"protocol": []}),
        ("alpha", {"totalFileSize": None}),
        ("alpha", {"excludedScanProblems": "bad"}),
        ("beta", {"stagingProgress": {"receivedSize": "bad"}}),
        ("beta", {"stagingProgress": []}),
        ("beta", {"stagingProgress": {"receivedSize": None, "expectedSize": None}}),
        ("conflicts", [{"alphaChanges": [{"path": []}]}]),
        ("conflicts", [{"betaChanges": [{"path": {}, "new": {}}]}]),
        ("source", {"connected": "yes"}),
        ("destination", {"port": 99999}),
    ],
)
def test_invalid_known_fields_cannot_enter_authoritative_snapshot(field, value):
    malformed = {"identifier": "broken", field: value}
    valid = {"identifier": "good", "futureField": {"nested": [1, 2]}}
    result = parse_sessions_checked(json.dumps([valid, malformed]))
    assert result.sessions == [valid]
    assert result.rejected_count == 1
    assert result.incomplete


def test_duplicate_ids_reject_both_rows_without_arbitrarily_choosing_one():
    result = parse_sessions_checked(
        json.dumps(
            [
                {"identifier": "duplicate", "paused": False},
                {"identifier": "good"},
                {"identifier": "duplicate", "paused": True},
            ]
        )
    )
    assert result.sessions == [{"identifier": "good"}]
    assert result.rejected_count == 2
    assert result.rejected_reasons == ("duplicate_identifier",)


@pytest.mark.parametrize("identifier", ["-all", "id with space", "id\0", "x" * 257])
def test_native_identifier_must_be_one_bounded_exact_argument(identifier):
    assert validate_session_entry({"identifier": identifier}) == "invalid_identifier"


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_future_numeric_state_is_visible_as_unknown_not_healthy(kind):
    assert classify({"status": 999}, kind) == ("error", "Unknown status: 999")


def test_recursive_json_is_a_domain_error():
    with pytest.raises(MutagenError):
        parse_sessions_checked("[" * 2000 + "]" * 2000)


def test_nested_unknown_native_data_cannot_crash_snapshot_freezing():
    nested = 0
    for _ in range(600):
        nested = [nested]
    result = parse_sessions_checked(
        json.dumps(
            [
                {"identifier": "valid", "futureField": {"children": [1, 2]}},
                {"identifier": "too-deep", "futureField": nested},
            ]
        )
    )
    assert [row["identifier"] for row in result.sessions] == ["valid"]
    assert result.rejected_reasons == ("excessive_structure_depth",)


def test_uint64_maximum_is_accepted_but_its_successor_is_rejected():
    assert validate_session_entry({"identifier": "valid", "totalFileSize": 2**64 - 1}) is None
    assert (
        validate_session_entry({"identifier": "invalid", "totalFileSize": 2**64})
        == "invalid_counter:totalFileSize"
    )


def test_native_nullable_changes_and_valid_staging_counters_are_preserved():
    row = {
        "identifier": "native-session",
        "alpha": {
            "protocol": 0,
            "scanProblems": [{"path": "blocked", "error": "permission denied"}],
        },
        "beta": {"stagingProgress": {"expectedSize": 123, "receivedSize": 0}},
        "conflicts": [
            {
                "root": "item.txt",
                "alphaChanges": [{"path": "item.txt", "old": None, "new": {}}],
                "betaChanges": [{"path": "item.txt", "old": {}, "new": None}],
            }
        ],
    }
    parsed = parse_sessions_checked(json.dumps([row]))
    assert parsed.sessions == [row]
    assert not parsed.incomplete
    assert not parsed.rejected_reasons


def test_cli_output_uses_utf8_independently_of_host_codepage():
    result = run_bounded_command(
        [sys.executable, "-c", "import os; os.write(1, 'Příliš žluťoučký'.encode('utf-8'))"],
        env=os.environ.copy(),
        timeout=5,
    )
    assert result.stdout == "Příliš žluťoučký"


def test_cli_capture_limit_stops_a_noisy_process():
    started = time.monotonic()
    with pytest.raises(CommandOutputLimitError, match="incomplete"):
        run_bounded_command(
            [sys.executable, "-c", "import os,time; os.write(1,b'x'*131072); time.sleep(20)"],
            env=os.environ.copy(),
            timeout=5,
            max_output_bytes=65536,
        )
    assert time.monotonic() - started < 3


def test_cli_capture_limit_includes_stderr_from_a_process_that_exits_successfully():
    with pytest.raises(CommandOutputLimitError, match="incomplete"):
        run_bounded_command(
            [
                sys.executable,
                "-c",
                "import os; os.write(1, b'x'*40000); os.write(2, b'y'*40000)",
            ],
            env=os.environ.copy(),
            timeout=5,
            max_output_bytes=65536,
        )


def test_cli_deadline_does_not_wait_for_slow_output():
    with pytest.raises(subprocess.TimeoutExpired):
        run_bounded_command(
            [sys.executable, "-c", "import time; time.sleep(20)"],
            env=os.environ.copy(),
            timeout=0.1,
        )


@pytest.mark.parametrize("timeout", [float("nan"), float("inf"), True])
def test_cli_deadline_rejects_nonfinite_or_boolean_values_before_start(timeout, monkeypatch):
    monkeypatch.setattr(
        subprocess, "Popen", lambda *_args, **_kwargs: pytest.fail("must not spawn")
    )
    with pytest.raises(ValueError):
        run_bounded_command([sys.executable], env=os.environ.copy(), timeout=timeout)


@pytest.mark.parametrize("limit", [float("nan"), float("inf"), 1.5, True])
def test_cli_byte_budget_requires_a_positive_integer_before_start(limit, monkeypatch):
    monkeypatch.setattr(
        subprocess, "Popen", lambda *_args, **_kwargs: pytest.fail("must not spawn")
    )
    with pytest.raises(ValueError):
        run_bounded_command(
            [sys.executable], env=os.environ.copy(), timeout=1, max_output_bytes=limit
        )
