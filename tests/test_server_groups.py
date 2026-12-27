"""Server grouping must never need a network connection or other service."""

import pytest

from mutaui.adapters.mutagen_client import _endpoint_matches, endpoint_text, example_snapshot
from mutaui.services.server_groups import group_servers, session_servers


def ep(host, protocol=1, port=0):
    return {"protocol": protocol, "host": host, "port": port, "path": "/src"}


def ss(identifier, host, *, paused=False, status=6):
    return {
        "identifier": identifier,
        "alpha": {"protocol": 0, "path": "C:\\local"},
        "beta": ep(host),
        "paused": paused,
        "status": status,
    }


def test_many_syncs_one_server_and_other_server():
    groups = group_servers(
        [
            ss("one", "prod.example.com"),
            ss("two", "PROD.EXAMPLE.COM", paused=True),
            ss("three", "stage.example.com"),
        ],
        [],
    )
    assert len(groups) == 2
    prod = next(g for g in groups if g.name == "prod.example.com")
    assert prod.sync_ids == ["one", "two"]
    assert prod.paused == 1
    assert prod.count == 2


def test_two_remote_endpoints_do_not_double_count_single_server():
    a = ss("both", "host")
    a["alpha"] = ep("HOST")
    groups = group_servers([a], [])
    assert len(groups) == 1
    assert groups[0].sync_ids == ["both"]
    assert session_servers(a, "sync") == {"ssh:host:22"}
    assert session_servers({"alpha": [], "beta": None}, "sync") == set()


def test_forward_and_sync_share_server_but_local_endpoints_not_grouped():
    f = {
        "identifier": "forward1",
        "source": {"protocol": 0, "endpoint": "tcp:localhost:555"},
        "destination": {"protocol": 1, "host": "host", "endpoint": "tcp:127.0.0.1:55"},
        "status": 3,
    }
    groups = group_servers([ss("sync1", "host")], [f])
    assert len(groups) == 1
    assert groups[0].sync_ids == ["sync1"] and groups[0].forward_ids == ["forward1"]


def test_no_guessing_dns_aliases_and_no_network_calls(monkeypatch):
    import socket

    monkeypatch.setattr(
        socket, "create_connection", lambda *a, **k: pytest.fail("unexpected network access")
    )
    groups = group_servers(
        [
            ss("one", "app-alias"),
            ss("two", "app.internal"),
            ss("local", "host") | {"beta": {"protocol": 0, "path": "D:\\local"}},
        ],
        [],
    )
    assert len(groups) == 2


def test_ssh_ports_and_docker_are_distinct_servers():
    first = ss("one", "host")
    second = ss("two", "host")
    second["beta"]["port"] = 2222
    docker = ss("three", "host")
    docker["beta"]["protocol"] = 11
    groups = group_servers([first, second, docker], [])
    assert {g.key for g in groups} == {"ssh:host:22", "ssh:host:2222", "docker:host"}


def test_example_snapshot_maps_multiple_servers():
    snap = example_snapshot()
    groups = group_servers(snap.sync, snap.forward)
    assert sum(len(g.sync_ids) for g in groups) == 3
    assert sum(len(g.forward_ids) for g in groups) == 1


def test_invalid_ssh_port_falls_back_and_missing_identifier_is_ignored():
    session = ss("bad-port", "host")
    session["beta"]["port"] = "not-a-port"
    missing_id = ss("", "ignored.example")

    groups = group_servers([session, missing_id], [])

    assert len(groups) == 1
    assert groups[0].key == "ssh:host:22"
    assert groups[0].sync_ids == ["bad-port"]


def test_ssh_protocol_name_uses_conservative_protocol_mapping():
    session = ss("named-protocol", "host")
    session["beta"]["protocol"] = "SSH"

    groups = group_servers([session], [])

    assert len(groups) == 1
    assert groups[0].key == "ssh:host:22"


def test_non_mapping_endpoint_is_ignored():
    malformed = {"identifier": "bad", "alpha": {"protocol": 0}, "beta": ["not", "an endpoint"]}
    assert session_servers(malformed, "sync") == set()


def test_docker_exact_case_matches_native_endpoint_and_scoped_sessions():
    upper = ss("upper", "Engine")
    upper["beta"] = ep("Engine", protocol=11)
    upper["alpha"] = ep("Engine", protocol="docker")  # same exact container, count once
    lower = ss("lower", "engine")
    lower["beta"] = ep("engine", protocol=11)
    forward = {
        "identifier": "forward-upper",
        "source": {"protocol": 0, "endpoint": "tcp:localhost:555"},
        "destination": {"protocol": "docker", "host": "Engine", "endpoint": "tcp:127.0.0.1:55"},
        "status": 3,
    }

    assert endpoint_text(upper["beta"]) == "docker://Engine/src"
    assert _endpoint_matches(upper["beta"], "docker://Engine/src")
    assert not _endpoint_matches(upper["beta"], "docker://engine/src")
    groups = group_servers([upper, lower], [forward])
    assert [g.key for g in groups] == ["docker:Engine", "docker:engine"]
    assert [g.name for g in groups] == ["Docker · Engine", "Docker · engine"]
    assert [(g.sync_ids, g.forward_ids) for g in groups] == [
        (["upper"], ["forward-upper"]), (["lower"], [])
    ]
    assert session_servers(upper, "sync") == {"docker:Engine"}
    assert session_servers(lower, "sync") == {"docker:engine"}
    assert session_servers(forward, "forward") == {"docker:Engine"}
    assert [s["identifier"] for s in [upper, lower] if "docker:Engine" in session_servers(s, "sync")] == ["upper"]
    assert [g.key for g in group_servers([lower, upper], [forward])] == ["docker:Engine", "docker:engine"]


def test_malformed_docker_host_is_not_trimmed_or_coerced_into_another_group():
    valid = ss("valid", "Engine")
    valid["beta"] = ep("Engine", protocol=11)
    malformed = []
    for index, host in enumerate((" Engine ", "", "  ", 123)):
        session = ss(f"bad-{index}", host)
        session["beta"] = ep(host, protocol=11)
        malformed.append(session)
    assert all(not session_servers(s, "sync") for s in malformed)
    groups = group_servers([valid, *malformed], [])
    assert [g.key for g in groups] == ["docker:Engine"]
    assert groups[0].sync_ids == ["valid"]


def test_ssh_casefolding_remains_independent_of_docker_case():
    ssh_upper = ss("ssh-upper", "Engine")
    ssh_lower = ss("ssh-lower", "engine")
    docker = ss("docker", "Engine")
    docker["beta"] = ep("Engine", protocol=11)
    groups = group_servers([ssh_upper, ssh_lower, docker], [])
    assert {g.key: g.sync_ids for g in groups} == {
        "ssh:engine:22": ["ssh-upper", "ssh-lower"], "docker:Engine": ["docker"]
    }


def test_one_session_can_belong_to_two_exact_docker_containers():
    both = ss("both", "Engine")
    both["alpha"] = ep("Engine", protocol=11)
    both["beta"] = ep("engine", protocol=11)
    groups = group_servers([both], [])
    assert [g.key for g in groups] == ["docker:Engine", "docker:engine"]
    assert all(g.sync_ids == ["both"] and g.count == 1 for g in groups)
    assert session_servers(both, "sync") == {"docker:Engine", "docker:engine"}
