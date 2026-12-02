"""Reject corrupt daemon output before it can affect UI state or mutation scope."""

import json
import os
import subprocess
import sys
import time

import pytest

from mutaui.adapters.bounded_process import CommandOutputLimitError, run_bounded_command
from mutaui.adapters.mutagen_client import (
    MutagenError,
    classify,
    parse_sessions_checked,
    validate_session_entry,
)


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
        ("alpha", {"totalFileSize": None}),
        ("alpha", {"excludedScanProblems": "bad"}),
        ("beta", {"stagingProgress": {"receivedSize": "bad"}}),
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
