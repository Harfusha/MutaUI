"""Malformed native endpoints and conflicting create evidence never gain ownership."""

import json
from types import SimpleNamespace

import pytest

from mutaui.adapters import mutagen_client as client_module
from mutaui.adapters.mutagen_client import MutagenClient, MutagenError, parse_sessions_checked


@pytest.mark.parametrize(
    ("native", "requested", "kind"),
    [
        ({"protocol": 77, "path": "/data"}, "/data", "sync"),
        ({"protocol": "future", "path": "/data"}, "/data", "sync"),
        (
            {"protocol": 1, "host": "server", "port": "invalid", "path": "/data"},
            "server:/data",
            "sync",
        ),
        ([{"protocol": 0, "path": "/data"}], "/data", "sync"),
        ({"protocol": 11, "host": "container", "path": "/data"}, "docker://container", "sync"),
        ({"protocol": 11, "host": "", "path": "/data"}, "docker:///data", "sync"),
        (
            {"protocol": 11, "host": "", "endpoint": "tcp:localhost:80"},
            "docker://:tcp:localhost:80",
            "forward",
        ),
        (
            {"protocol": 11, "host": "container", "endpoint": ""},
            "docker://container:",
            "forward",
        ),
        ("opaque-transport", "opaque-transport", "forward"),
    ],
)
def test_unknown_or_incomplete_endpoints_cannot_match_a_creation_request(native, requested, kind):
    assert not client_module._endpoint_matches(native, requested, kind)


def test_native_session_response_size_limit_is_checked_before_json_decoding(monkeypatch):
    def unexpected_decode(_payload):
        pytest.fail("An oversized native response must not reach the JSON decoder")

    monkeypatch.setattr(client_module, "json", SimpleNamespace(loads=unexpected_decode))
    with pytest.raises(MutagenError, match="16 MiB limit"):
        parse_sessions_checked(" " * (16 * 1024 * 1024 + 1))


@pytest.mark.parametrize("payload", [{"sessions": []}, "session", None])
def test_native_session_response_requires_a_list_not_a_wrapper_or_scalar(payload):
    with pytest.raises(MutagenError, match="Unexpected data structure"):
        parse_sessions_checked(json.dumps(payload))


def test_native_session_count_limit_accepts_exactly_ten_thousand_unique_rows():
    rows = [{"identifier": f"sync-exact-{index}"} for index in range(10000)]
    result = parse_sessions_checked(json.dumps(rows))
    assert result.sessions == rows
    assert not result.incomplete
    assert result.rejected_count == 0

    with pytest.raises(MutagenError, match="more than 10000 sessions"):
        parse_sessions_checked(json.dumps([*rows, {"identifier": "sync-one-too-many"}]))


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_cli_returned_id_cannot_select_a_different_named_session_from_the_fresh_candidates(
    tmp_path, kind
):
    endpoints = (
        [str(tmp_path / "alpha"), str(tmp_path / "beta")]
        if kind == "sync"
        else ["tcp:localhost:50121", "tcp:localhost:50122"]
    )
    first, second = ("alpha", "beta") if kind == "sync" else ("source", "destination")
    endpoint_key = "path" if kind == "sync" else "endpoint"
    matching = {
        "identifier": f"{kind}-reviewed-name",
        "name": "reviewed-name",
        first: {"protocol": 0, endpoint_key: endpoints[0]},
        second: {"protocol": 0, endpoint_key: endpoints[1]},
    }
    other = {**matching, "identifier": f"{kind}-different-name", "name": "other-name"}

    class ObservedClient(MutagenClient):
        def __init__(self):
            super().__init__("")
            self.snapshots = iter(([], [matching, other]))
            self.commands = []

        def list_sessions(self, area):
            assert area == kind
            return next(self.snapshots)

        def command(self, arguments, *, timeout):
            self.commands.append(tuple(arguments))
            return f"Created session {other['identifier']}"

    client = ObservedClient()
    options = ["--no-global-configuration", *endpoints, "--name=reviewed-name"]
    plan = client.prepare_create_plan(kind, options)
    consented = client.consent_action_plan(plan, consent=True)

    with pytest.raises(MutagenError, match="returned by CLI does not match observed session"):
        client.execute(
            kind,
            "create",
            options=options,
            operator_consent=True,
            action_plan=consented,
        )

    assert client.commands == [(kind, "create", *options)]
    assert client.last_created_session is None
    assert client.action_planner.audit[-1].decision == "stale"
    assert client.action_planner.audit[-1].reason == "post-check target mismatch"
    retry = client.prepare_create_plan(kind, options)
    client.action_planner.cancel(retry.plan_id)
