"""No Qt or network is required to inspect both Mutagen endpoints."""

import json

import pytest

from mutaui.adapters.mutagen_client import example_snapshot, parse_sessions_checked
from mutaui.services.endpoint_inspector import endpoint_view, session_views, summary


def test_both_endpoints_are_taken_from_local_snapshot():
    s = example_snapshot().sync[0]
    a, b = session_views(s, "sync", demo=True)
    assert a.side == "ALPHA" and b.side == "BETA"
    assert a.connected and b.connected
    assert a.files == b.files == 12486
    assert a.address.startswith("C:")
    assert "dev.example.com" in b.address
    assert summary(s, "sync", demo=True)["successful_cycles"] == 1324


def test_stage_is_reported_not_invented():
    assert endpoint_view({}, "BETA").staging_percent is None
    e = endpoint_view(
        {
            "protocol": 0, "path": "/synthetic",
            "connected": True,
            "scanned": True,
            "stagingProgress": {
                "receivedSize": 25,
                "expectedSize": 100,
                "path": "/tmp/a.txt",
                "receivedFiles": 1,
                "expectedFiles": 4,
            }
        },
        "BETA",
    )
    assert e.staging_percent == 25
    assert e.staging_files == 1 and e.staging_expected_files == 4
    assert (
        endpoint_view(
            {
                "protocol": 0, "path": "/synthetic",
                "connected": True, "scanned": True,
                "stagingProgress": {"receivedFiles": 1, "expectedFiles": 2},
            },
            "BETA",
        ).staging_percent
        == 50
    )


def test_missing_values_are_unknown_not_zero():
    e = endpoint_view({"connected": False}, "ALPHA")
    assert e.scanned is None
    assert e.files is None
    assert e.total_file_size is None
    assert not e.connected


def test_problem_totals_include_truncated_records():
    e = endpoint_view(
        {
            "protocol": 0, "path": "/synthetic",
            "connected": True,
            "scanned": True,
            "scanProblems": [{"path": "a"}],
            "excludedScanProblems": 3,
            "transitionProblems": [{"path": "b"}, {"path": "c"}],
            "excludedTransitionProblems": 2,
        },
        "ALPHA",
    )
    assert e.scan_problems == 4 and e.transition_problems == 4


def test_forwarding_has_source_and_destination_and_traffic():
    s = example_snapshot().forward[0]
    v = summary(s, "forward")
    assert v["left"].side == "SOURCE"
    assert v["right"].side == "DESTINATION"
    assert v["open_connections"] == 2
    assert v["total_inbound_data"] > v["total_outbound_data"]
    assert v["left"].files is None


def test_snapshot_interpretation_never_opens_a_connection(monkeypatch):
    import socket

    def forbidden(*args, **kwargs):
        raise AssertionError("Network should not be needed for parsing a snapshot")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    for s in example_snapshot().sync:
        assert summary(s, "sync", demo=True)["identifier"] == s["identifier"]


def test_endpoint_view_fails_closed_for_invalid_staging_and_kind_specific_fields():
    invalid_staging = endpoint_view(
        {
            "protocol": 0, "path": "/synthetic",
            "connected": True, "stagingProgress": ["unknown"], "scanned": True,
        },
        "ALPHA",
    )
    empty_progress = endpoint_view(
        {
            "protocol": 0, "path": "/synthetic",
            "connected": True,
            "scanned": True,
            "stagingProgress": {
                "receivedSize": 5,
                "expectedSize": 0,
                "receivedFiles": 0,
                "expectedFiles": 0,
            }
        },
        "ALPHA",
    )
    forwarding = endpoint_view(
        {"scanned": True, "files": 5, "scanProblems": ["ignored"]},
        "SOURCE",
        kind="forward",
    )

    assert invalid_staging.staging_percent is None
    assert invalid_staging.scanned is True
    assert empty_progress.staging_percent is None
    assert forwarding.scanned is None
    assert forwarding.files is None
    assert forwarding.scan_problems == 0


def test_unknown_session_kind_is_rejected():
    with pytest.raises(ValueError, match="Unknown session type"):
        session_views({}, "unknown")


def _native_sync_row(**fields):
    # Mutagen 0.18.1 API model exports these required fields. Only the running
    # state counters (successfulCycles/conflicts/excludedConflicts) may omit zero.
    row = {
        "identifier": "sync-synthetic",
        "version": 1,
        "creationTime": "2026-01-01T12:00:00Z",
        "creatingVersion": "0.18.1",
        "paused": False,
        "status": 6,
        "alpha": {"protocol": 0, "path": "/alpha", "connected": True},
        "beta": {"protocol": 1, "host": "synthetic.invalid", "path": "/beta", "connected": True},
    }
    row.update(fields)
    return row


@pytest.mark.parametrize(
    ("updates", "expected"),
    [
        ({}, (0, 0)),
        ({"paused": True}, (None, None)),
        ({"paused": True, "successfulCycles": 5, "conflicts": [], "excludedConflicts": 0}, (None, None)),
        ({"paused": None}, (None, None)),
        ({"paused": None, "successfulCycles": 5, "conflicts": [], "excludedConflicts": 0}, (None, None)),
        ({"version": 0}, (None, None)),
        ({"status": -1}, (None, None)),
        ({"creatingVersion": ""}, (None, None)),
        ({"alpha": {"protocol": 0, "path": "/alpha"}}, (None, None)),
        ({"successfulCycles": 0, "conflicts": [], "excludedConflicts": 0}, (0, 0)),
        ({"successfulCycles": 7, "conflicts": [{"path": "a"}], "excludedConflicts": 2}, (7, 3)),
        ({"successfulCycles": 2**64 - 1, "conflicts": [{"path": "a"}]}, (2**64 - 1, 1)),
        ({"successfulCycles": False, "conflicts": [], "excludedConflicts": 3}, (None, None)),
        ({"successfulCycles": -1, "conflicts": "bad"}, (None, None)),
        ({"successfulCycles": 2**64, "excludedConflicts": None}, (None, None)),
        ({"conflicts": ["bad"]}, (0, None)),
        ({"excludedConflicts": 4}, (0, None)),
    ],
)
def test_sync_session_counts_follow_embedded_native_state(updates, expected):
    view = summary(_native_sync_row(**updates), "sync")
    assert (view["successful_cycles"], view["conflicts"]) == expected


def test_partial_sync_and_demo_do_not_turn_unobserved_state_into_native_zero():
    row = {"identifier": "sync-synthetic", "paused": False}
    view = summary(row, "sync")
    assert (view["successful_cycles"], view["conflicts"]) == (None, None)
    demo = summary(row, "sync", demo=True)
    assert (demo["successful_cycles"], demo["conflicts"]) == (0, 0)
    explicit = summary({"successfulCycles": 4, "conflicts": [], "excludedConflicts": 0}, "sync")
    assert (explicit["successful_cycles"], explicit["conflicts"]) == (4, 0)


@pytest.mark.parametrize(
    ("updates", "expected"),
    [
        ({"paused": True}, (None, None, None, None)),
        ({"paused": False}, (None, None, None, None)),
        ({"paused": True, "openConnections": 3, "totalConnections": 4}, (None, None, None, None)),
        ({"paused": False, "openConnections": 0, "totalConnections": 0,
          "totalInboundData": 0, "totalOutboundData": 0}, (0, 0, 0, 0)),
        ({"openConnections": 2, "totalConnections": 4,
          "totalInboundData": 2**64 - 1, "totalOutboundData": 5}, (2, 4, 2**64 - 1, 5)),
        ({"openConnections": False, "totalConnections": -1,
          "totalInboundData": 2**64, "totalOutboundData": 0}, (None, None, None, 0)),
        ({"openConnections": 1, "totalInboundData": 1024}, (1, None, 1024, None)),
    ],
)
def test_forward_session_counters_are_explicit_even_when_unpaused(updates, expected):
    view = summary({"identifier": "forward-synthetic", **updates}, "forward")
    assert tuple(view[key] for key in (
        "open_connections", "total_connections", "total_inbound_data", "total_outbound_data"
    )) == expected


def test_native_parser_preserves_embedded_state_absence_across_pause_and_resume():
    paused = _native_sync_row(paused=True, status=0)
    resumed = _native_sync_row(paused=False, status=6)
    forward_paused = {"identifier": "forward-synthetic", "paused": True, "status": 0}
    forward_resumed = {"identifier": "forward-synthetic", "paused": False, "status": 3,
                       "openConnections": 0, "totalConnections": 0,
                       "totalInboundData": 0, "totalOutboundData": 0}
    for kind, raw, expected in (
        ("sync", paused, (None, None)),
        ("sync", resumed, (0, 0)),
        ("forward", forward_paused, (None, None, None, None)),
        ("forward", forward_resumed, (0, 0, 0, 0)),
    ):
        parsed = parse_sessions_checked(json.dumps([raw]))
        assert not parsed.incomplete and parsed.rejected_count == 0
        view = summary(parsed.sessions[0], kind)
        keys = (("successful_cycles", "conflicts") if kind == "sync" else
                ("open_connections", "total_connections", "total_inbound_data", "total_outbound_data"))
        assert tuple(view[key] for key in keys) == expected
