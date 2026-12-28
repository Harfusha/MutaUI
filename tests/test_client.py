"""Tests for the CLI adapter; no Mutagen installation is required."""

import json
import os
import sys
from datetime import datetime

import pytest

from mutaui.adapters import mutagen_client
from mutaui.adapters.mutagen_client import (
    MutagenClient,
    MutagenCommandError,
    MutagenCommandTimeout,
    MutagenError,
    MutagenLaunchError,
    ProcessSampler,
    classify,
    conflict_count,
    endpoint_text,
    human_bytes,
    parse_sessions,
    problem_count,
    read_registration,
)
from mutaui.services.action_planner import ActionPlanningError
from mutaui.services.session_provenance import SessionProvenanceStore


def test_list_sessions_rejects_an_incomplete_native_listing(monkeypatch):
    client = MutagenClient("dummy_mutagen")
    partial = mutagen_client.SessionListParseResult(
        sessions=[{"identifier": "sync_1", "paused": True}],
        rejected_count=1,
        rejected_reasons=("non_object",),
        incomplete=True,
    )
    monkeypatch.setattr(client, "list_sessions_checked", lambda _kind: partial)

    with pytest.raises(MutagenError, match="incomplete"):
        client.list_sessions("sync")


@pytest.mark.parametrize(
    "endpoint", ["tcp4:localhost:80", "tcp6:[::1]:80", r"npipe:\\.\pipe\audit"]
)
def test_forward_endpoint_protocols_are_local_not_ssh(endpoint):
    identity = mutagen_client._endpoint_identity(endpoint, "forward", native=False)
    assert identity is not None
    assert identity[0] == "local"
    assert mutagen_client._endpoint_matches(
        {"protocol": 0, "endpoint": endpoint}, endpoint, "forward"
    )


def test_local_endpoint_identity_normalizes_relative_unix_and_home_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    relative = mutagen_client._endpoint_identity("unix:socket.sock", "forward", native=False)
    absolute = mutagen_client._endpoint_identity(
        f"unix:{os.path.abspath('socket.sock')}", "forward", native=False
    )
    assert relative == absolute
    assert mutagen_client._endpoint_identity("~/beta", "sync", native=False) == (
        "local",
        mutagen_client._normalized_local_path(str(tmp_path / "beta")),
    )


def test_docker_endpoint_parser_keeps_at_sign_in_path_and_normalizes_windows_drive():
    path_endpoint = "docker://container/beta@two"
    windows_endpoint = r"docker://container/C:\beta"
    assert mutagen_client._endpoint_identity(path_endpoint, "sync", native=False) == (
        "docker",
        "container",
        "",
        "/beta@two",
    )
    assert mutagen_client._endpoint_matches(
        {"protocol": 11, "host": "container", "user": "", "path": "/beta@two"},
        path_endpoint,
        "sync",
    )
    assert mutagen_client._endpoint_identity(windows_endpoint, "sync", native=False) == (
        "docker",
        "container",
        "",
        r"C:\beta",
    )
    assert mutagen_client._endpoint_matches(
        {"protocol": 11, "host": "container", "user": "", "path": r"C:\beta"},
        windows_endpoint,
        "sync",
    )


@pytest.mark.parametrize(
    ("kind", "requested", "native"),
    [
        ("forward", "tcp4:localhost:80", {"protocol": 0, "endpoint": "tcp4:localhost:80"}),
        ("forward", "tcp6:[::1]:80", {"protocol": 0, "endpoint": "tcp6:[::1]:80"}),
        ("forward", r"npipe:\\.\pipe\audit", {"protocol": 0, "endpoint": r"npipe:\\.\pipe\audit"}),
        (
            "sync",
            "docker://container/beta@two",
            {"protocol": 11, "host": "container", "path": "/beta@two"},
        ),
        (
            "sync",
            r"docker://container/C:\beta",
            {"protocol": 11, "host": "container", "path": r"C:\beta"},
        ),
        ("forward", "unix:socket.sock", None),
        ("sync", "~/beta", None),
    ],
)
def test_create_verifies_reported_endpoint_and_records_provenance(
    tmp_path, monkeypatch, kind, requested, native
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    if requested == "unix:socket.sock":
        native = {"protocol": 0, "endpoint": f"unix:{os.path.abspath('socket.sock')}"}
    elif requested == "~/beta":
        native = {"protocol": 0, "path": str(tmp_path / "beta")}

    class CreateClient(MutagenClient):
        def __init__(self):
            super().__init__("")
            self.batches = iter(([], [created]))
            self.commands = []

        def list_sessions(self, _kind):
            return next(self.batches)

        def command(self, arguments, *, timeout):
            self.commands.append((arguments, timeout))
            return "created"

    other = "tcp:localhost:81" if kind == "forward" else str(tmp_path / "other")
    other_native = (
        {"protocol": 0, "endpoint": other} if kind == "forward" else {"protocol": 0, "path": other}
    )
    first, second = ("source", "destination") if kind == "forward" else ("alpha", "beta")
    created = {"identifier": f"{kind}-new-exact", first: native, second: other_native}
    client = CreateClient()
    options = [requested, other]
    plan = client.prepare_create_plan(kind, options)
    plan = client.consent_action_plan(plan, consent=True)

    assert (
        client.execute(kind, "create", options=options, operator_consent=True, action_plan=plan)
        == "created"
    )
    assert client.commands == [([kind, "create", *options], 120)]
    assert client.action_planner.audit[-1].decision == "finished"
    assert client.last_created_session == (kind, created["identifier"], (kind, "create", *options))
    store = SessionProvenanceStore(tmp_path / "provenance.json")
    store.record(created["identifier"], client.last_created_session[2])
    assert store.get(created["identifier"]).create_arguments == (kind, "create", *options)


def test_json_export_model():
    payload = [
        {
            "identifier": "sync_test",
            "name": "web",
            "status": 6,
            "paused": False,
            "alpha": {"protocol": 0, "path": "C:\\\\dev", "files": 3},
            "beta": {"protocol": 1, "user": "root", "host": "test", "path": "/app"},
        }
    ]
    sessions = parse_sessions(json.dumps(payload))
    assert sessions[0]["name"] == "web"
    assert classify(sessions[0], "sync") == ("active", "Watching")
    assert endpoint_text(sessions[0]["beta"]) == "root@test:/app"


def test_empty_export_and_invalid():
    assert parse_sessions("[]\n") == []
    with pytest.raises(MutagenError):
        parse_sessions("no sessions")
    with pytest.raises(MutagenError):
        parse_sessions('{"name":"foo"}')


def test_empty_executable_discovery_returns_empty_when_nothing_is_installed(monkeypatch):
    monkeypatch.setattr(mutagen_client.shutil, "which", lambda _name: None)
    monkeypatch.setattr(mutagen_client, "_known_mutagen_locations", lambda: ())

    assert mutagen_client.clean_executable("") == ""


def test_empty_executable_discovery_prefers_a_path_binary(monkeypatch):
    monkeypatch.setattr(
        mutagen_client.shutil,
        "which",
        lambda name: "C:/tools/mutagen.exe" if name == "mutagen" else None,
    )

    assert mutagen_client.clean_executable("") == "C:/tools/mutagen.exe"


def test_status_and_counters():
    session = {
        "paused": False,
        "status": 11,
        "conflicts": [1],
        "excludedConflicts": 2,
        "alpha": {"scanProblems": [{"path": "x"}], "excludedScanProblems": 3},
        "beta": {"transitionProblems": [1, 2]},
    }
    assert classify(session, "sync")[0] == "error"
    assert conflict_count(session) == 3
    assert problem_count(session) == 6
    assert classify({"paused": True, "status": 6}, "sync")[0] == "paused"
    assert classify({"paused": False, "status": 2}, "sync")[0] == "error"
    assert classify({"paused": False, "status": 3}, "forward")[0] == "active"


@pytest.mark.parametrize(
    ("kind", "status", "expected"),
    [
        ("sync", "watching", ("active", "watching")),
        ("sync", "scanning", ("busy", "scanning")),
        ("sync", "staging-alpha", ("busy", "staging-alpha")),
        ("sync", "staging-beta", ("busy", "staging-beta")),
        ("sync", "waiting-for-rescan", ("error", "waiting-for-rescan")),
        ("sync", "halted-error", ("error", "halted-error")),
        ("sync", "halted-on-root-emptied", ("error", "Halted: empty root")),
        ("sync", "halted-on-root-deletion", ("error", "Halted: deleted root")),
        ("sync", "halted-on-root-type-change", ("error", "Halted: root type change")),
        ("sync", "disconnected", ("idle", "disconnected")),
        ("sync", "connecting", ("busy", "connecting")),
        ("sync", "new-status", ("error", "Unknown status: new-status")),
        ("forward", "forwarding", ("active", "forwarding")),
        ("forward", "connecting-destination", ("busy", "connecting-destination")),
        ("forward", "connecting-source", ("busy", "connecting-source")),
        ("forward", "disconnected", ("idle", "disconnected")),
        ("forward", "connecting", ("busy", "connecting")),
        ("forward", "scanning", ("error", "Unknown status: scanning")),
        ("sync", "Staging-Alpha", ("busy", "Staging-Alpha")),
    ],
)
def test_string_session_statuses_are_classified_by_kind(kind, status, expected):
    assert classify({"status": status}, kind) == expected


def test_endpoints():
    assert (
        endpoint_text({"protocol": 11, "host": "php", "path": "/var/www"}) == "docker://php/var/www"
    )
    assert (
        endpoint_text({"protocol": 0, "endpoint": "tcp:localhost:5432"}, "forward")
        == "tcp:localhost:5432"
    )
    assert endpoint_text(None) == "—"


def test_snapshot_distinguishes_incomplete_and_stale_native_lists():
    from mutaui.adapters.mutagen_client import Snapshot

    incomplete = Snapshot(binary="mutagen", daemon=True, sync_incomplete_count=1)
    assert incomplete.sync_status == "incomplete"
    stale = Snapshot(
        binary="mutagen", daemon=False, sync_observed_at=datetime.now(), sync=[{"identifier": "s"}]
    )
    unavailable = Snapshot(binary="mutagen", daemon=False)
    assert stale.sync_status == "stale"
    assert unavailable.sync_status == "unavailable"


def test_session_parser_keeps_valid_rows_and_reports_malformed_neighbors():
    valid = {"identifier": "sync-id", "alpha": {"protocol": "local"}}
    result = mutagen_client.validate_session_rows([valid, "malformed", {"identifier": "other"}])
    assert result.sessions == [valid, {"identifier": "other"}]
    assert result.rejected_count == 1


def test_endpoint_match_is_transport_and_session_type_specific():
    from mutaui.adapters.mutagen_client import _endpoint_matches

    docker = {"protocol": 11, "host": "container", "path": "/beta"}
    assert _endpoint_matches(docker, "docker://container/beta", "sync")
    assert not _endpoint_matches(docker, "/beta", "sync")
    forwarded = {"protocol": 1, "host": "host", "user": "u", "endpoint": "tcp:localhost:80"}
    assert _endpoint_matches(forwarded, "u@host:tcp:localhost:80", "forward")
    assert not _endpoint_matches(forwarded, "tcp:localhost:80", "forward")
    assert human_bytes(23) == "23 B"
    assert human_bytes(1024) == "1.0 KB"
    assert human_bytes(2 * 1024**2) == "2.0 MB"
    assert human_bytes(1024**3) == "1.0 GB"
    assert human_bytes(1024**5) == "1024.0 TB"


@pytest.mark.parametrize(
    ("native", "requested", "kind"),
    [
        (
            {"protocol": 11, "host": "container", "endpoint": "tcp:localhost:80"},
            "docker://container:tcp:localhost:80",
            "forward",
        ),
        (
            {"protocol": 11, "host": "container", "user": "u", "path": "/beta"},
            "docker://u@container/beta",
            "sync",
        ),
        (
            {"protocol": 11, "host": "container", "path": "~/beta"},
            "docker://container/~/beta",
            "sync",
        ),
        (
            {"protocol": 0, "path": os.path.abspath("relative")},
            "relative",
            "sync",
        ),
        (
            {"protocol": 0, "path": os.path.abspath("absolute")},
            os.path.abspath("absolute"),
            "sync",
        ),
    ],
)
def test_endpoint_match_uses_structured_native_identity(native, requested, kind):
    from mutaui.adapters.mutagen_client import _endpoint_matches

    assert _endpoint_matches(native, requested, kind)


def test_docker_endpoint_display_keeps_user_and_protocol_separator():
    assert (
        endpoint_text({"protocol": 11, "host": "container", "user": "u", "path": "/beta"})
        == "docker://u@container/beta"
    )
    assert (
        endpoint_text(
            {"protocol": 11, "host": "container", "endpoint": "tcp:localhost:80"}, "forward"
        )
        == "docker://container:tcp:localhost:80"
    )
    assert endpoint_text({"protocol": 11, "host": "container", "path": "~/beta"}) == (
        "docker://container/~/beta"
    )
    assert (
        endpoint_text({"protocol": 11, "host": "container", "path": r"C:\\beta"})
        == r"docker://container/C:\\beta"
    )


def test_macos_registration_absence_is_unregistered(tmp_path, monkeypatch):
    monkeypatch.setattr(mutagen_client.sys, "platform", "darwin")
    monkeypatch.setattr(mutagen_client.Path, "home", lambda: tmp_path)
    state, path = read_registration("/opt/mutagen")
    assert state == "unregistered"
    assert path.endswith("io.mutagen.mutagen.plist")


def test_command_validation_prevents_bulk_actions():
    client = MutagenClient("")
    with pytest.raises(MutagenError, match="specific session"):
        client.execute("sync", "terminate")
    with pytest.raises(MutagenError, match="Invalid command"):
        client.execute("sync", "shell", "x")
    with pytest.raises(MutagenError, match="Invalid session identifier"):
        client.execute("sync", "pause", "--all")
    with pytest.raises(MutagenError, match="Two endpoints"):
        client.execute("sync", "create")


def test_clean_executable_finds_windows_program_files_install_after_path(tmp_path, monkeypatch):
    install = tmp_path / "Program Files" / "Mutagen"
    install.mkdir(parents=True)
    binary = install / "mutagen.exe"
    binary.write_bytes(b"test executable")
    monkeypatch.setattr(mutagen_client.sys, "platform", "win32")
    monkeypatch.setattr(mutagen_client.shutil, "which", lambda _name: None)
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "Program Files"))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "Program Files"))
    monkeypatch.delenv("ProgramW6432", raising=False)
    monkeypatch.delenv("PROGRAMW6432", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("LocalAppData", raising=False)

    assert mutagen_client.clean_executable("") == str(binary)


def test_clean_executable_finds_linux_user_bin_after_path(tmp_path, monkeypatch):
    install = tmp_path / ".local" / "bin"
    install.mkdir(parents=True)
    binary = install / "mutagen"
    binary.write_bytes(b"test executable")
    monkeypatch.setattr(mutagen_client.sys, "platform", "linux")
    monkeypatch.setattr(mutagen_client.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(mutagen_client.shutil, "which", lambda _name: None)
    monkeypatch.delenv("ProgramFiles", raising=False)
    monkeypatch.delenv("ProgramW6432", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    assert mutagen_client.clean_executable("") == str(binary)


def test_exec_without_shell_and_readonly_env(monkeypatch, tmp_path):
    exe = tmp_path / "mutagen.exe"
    exe.write_bytes(b"stub")
    captured = []

    class Completed:
        returncode = 0
        stdout = "[]"
        stderr = ""

    def fake_run(cmd, **kwargs):
        captured.append((cmd, kwargs))
        return Completed()

    from mutaui.adapters import mutagen_client

    monkeypatch.setattr(mutagen_client, "run_bounded_command", fake_run)
    client = MutagenClient(str(exe))
    assert client.list_sessions("sync") == []
    assert client.cli_launch_count == 1
    cmd, kwargs = captured[0]
    assert cmd[0] == str(exe)
    assert cmd[1:] == ["sync", "list", "--template", "{{ json . }}"]
    assert kwargs["env"]["MUTAGEN_DISABLE_AUTOSTART"] == "1"
    assert kwargs["stdin"] is not None
    assert kwargs["shell"] is False
    assert kwargs["creationflags"] == getattr(mutagen_client.subprocess, "CREATE_NO_WINDOW", 0)


def test_execute_uses_exact_target_no_shell(monkeypatch, tmp_path):
    exe = tmp_path / "mutagen.exe"
    exe.write_bytes(b"stub")
    commands = []

    class Completed:
        returncode = 0
        stdout = "paused"
        stderr = ""

    from mutaui.adapters import mutagen_client

    monkeypatch.setattr(
        mutagen_client,
        "run_bounded_command",
        lambda command, **kw: commands.append(command) or Completed(),
    )
    client = MutagenClient(str(exe))
    native_row = {
        "identifier": "sync_abc",
        "configuration": {"mode": "two-way-safe"},
        "paused": False,
    }
    snapshots = iter([[native_row], [{**native_row, "paused": True}]])
    client.list_sessions = lambda _area: next(snapshots)
    fingerprint = client.session_preflight_fingerprint([native_row])
    assert (
        client.execute(
            "sync",
            "pause",
            "sync_abc",
            operator_consent=True,
            expected_preflight_fingerprint=fingerprint,
        )
        == "paused"
    )
    assert commands == [[str(exe), "sync", "pause", "sync_abc"]]
    assert [event.decision for event in client.action_planner.audit] == [
        "planned",
        "consented",
        "executing",
        "finished",
    ]


def test_execute_refuses_stale_session_snapshot_before_mutation(monkeypatch, tmp_path):
    exe = tmp_path / "mutagen.exe"
    exe.write_bytes(b"stub")
    commands = []

    class Completed:
        returncode = 0
        stdout = "paused"
        stderr = ""

    from mutaui.adapters import mutagen_client

    monkeypatch.setattr(
        mutagen_client,
        "run_bounded_command",
        lambda command, **kw: commands.append(command) or Completed(),
    )
    client = MutagenClient(str(exe))
    original = {"identifier": "sync_abc", "configuration": {"mode": "two-way-safe"}}
    changed = {"identifier": "sync_abc", "configuration": {"mode": "one-way-safe"}}
    client.list_sessions = lambda _area: [changed]

    with pytest.raises(MutagenError, match="changed after its action preview"):
        client.execute(
            "sync",
            "pause",
            "sync_abc",
            operator_consent=True,
            expected_preflight_fingerprint=client.session_preflight_fingerprint([original]),
        )

    assert commands == []
    assert client.action_planner.audit[-1].decision == "stale"


def test_preflight_ignores_live_counters_but_tracks_configuration():
    original = {
        "identifier": "sync_abc",
        "configuration": {"mode": "two-way-safe"},
        "status": 6,
        "files": 20,
        "conflicts": [],
    }
    active = {**original, "status": 9, "files": 24}
    changed = {**active, "configuration": {"mode": "one-way-safe"}}

    fingerprint = MutagenClient.session_preflight_fingerprint([original])

    assert MutagenClient.session_preflight_fingerprint([active]) == fingerprint
    assert MutagenClient.session_preflight_fingerprint([changed]) != fingerprint


def test_preflight_ignores_nested_live_telemetry_but_tracks_endpoint_configuration():
    original = {
        "identifier": "forward_abc",
        "source": {
            "protocol": 0,
            "endpoint": "tcp:localhost:8080",
            "connected": True,
            "totalConnections": 1,
            "socket": {"permissionMode": "0600"},
        },
    }
    active = {
        "identifier": "forward_abc",
        "source": {
            "protocol": 0,
            "endpoint": "tcp:localhost:8080",
            "connected": False,
            "totalConnections": 2,
            "socket": {"permissionMode": "0600"},
        },
    }
    changed = {
        "identifier": "forward_abc",
        "source": {
            "protocol": 0,
            "endpoint": "tcp:localhost:8080",
            "connected": True,
            "totalConnections": 1,
            "socket": {"permissionMode": "0660"},
        },
    }
    fingerprint = MutagenClient.session_preflight_fingerprint([original])
    assert MutagenClient.session_preflight_fingerprint([active]) == fingerprint
    assert MutagenClient.session_preflight_fingerprint([changed]) != fingerprint


def test_preflight_ignores_staging_progress():
    original = {
        "identifier": "sync_abc",
        "status": "staging-beta",
        "stagingProgress": {"receivedSize": 10, "totalReceivedSize": 20},
    }
    active = {
        **original,
        "stagingProgress": {"receivedSize": 15, "totalReceivedSize": 25},
    }
    assert MutagenClient.session_preflight_fingerprint([active]) == (
        MutagenClient.session_preflight_fingerprint([original])
    )


def test_preflight_ignores_sync_and_forward_traffic_counters():
    original = {
        "identifier": "sync_abc",
        "alpha": {"directories": 5, "totalFileSize": 100},
        "source": {"openConnections": 1, "totalOutboundData": 200, "totalInboundData": 300},
    }
    active = {
        "identifier": "sync_abc",
        "alpha": {"directories": 9, "totalFileSize": 500},
        "source": {"openConnections": 4, "totalOutboundData": 600, "totalInboundData": 700},
    }

    assert MutagenClient.session_preflight_fingerprint([original]) == (
        MutagenClient.session_preflight_fingerprint([active])
    )


def test_execute_requires_explicit_consent_before_native_preflight():
    client = MutagenClient("")
    client.list_sessions = lambda _area: pytest.fail("preflight must not run before consent")

    with pytest.raises(MutagenError, match="explicit operator confirmation"):
        client.execute("sync", "pause", "sync_abc")


@pytest.mark.parametrize(
    "failure,expected", [
        (None, True),
        (MutagenCommandError("unable to connect to daemon"), False),
        (MutagenCommandError("daemon not running"), False),
        (MutagenCommandError("connection refused"), False),
        (MutagenCommandTimeout("timed out"), None),
        (MutagenLaunchError("daemon not running"), None),
        (MutagenCommandError("permission denied; unable to connect"), None),
        (MutagenCommandError(""), None),
        (MutagenCommandError("unrecognized failure"), None),
        (MutagenError("Native session list is incomplete; refresh before retrying."), None),
        (MutagenError("Mutagen did not return valid JSON."), None),
        (MutagenError("daemon not running"), None),
    ],
)
def test_daemon_probe_requires_typed_native_stopped_evidence(monkeypatch, failure, expected):
    client = MutagenClient("mutagen")
    probes = []
    def list_sessions(kind):
        probes.append(kind)
        if failure is not None:
            raise failure
        return []
    monkeypatch.setattr(client, "list_sessions", list_sessions)
    assert client._daemon_state() is expected
    assert probes == ["sync"]


@pytest.mark.parametrize(
    "failure", [
        MutagenCommandTimeout("timed out"),
        MutagenLaunchError("failed to launch"),
        MutagenCommandError("permission denied"),
        MutagenError("Native session list is incomplete; refresh before retrying."),
        MutagenError("Mutagen did not return valid JSON."),
        MutagenCommandError(""),
    ],
)
def test_daemon_stop_postcheck_unknown_never_finishes_receipt(monkeypatch, failure):
    client = MutagenClient("mutagen")
    probes, commands = [], []
    def list_sessions(kind):
        probes.append(kind)
        if commands:
            raise failure
        return []
    monkeypatch.setattr(client, "list_sessions", list_sessions)
    monkeypatch.setattr(client, "command", lambda args, **_kwargs: commands.append(args) or "stop acknowledged")
    monkeypatch.setattr(mutagen_client, "read_registration", lambda _binary: ("unsupported", ""))
    plan = client.prepare_daemon_plan("stop")
    consented = client.consent_action_plan(plan, consent=True, typed_confirmation=plan.typed_confirmation)
    with pytest.raises(MutagenError, match="post-check could not verify the current state"):
        client.execute("daemon", "stop", operator_consent=True, action_plan=consented)
    assert commands == [["daemon", "stop"]]
    assert probes == ["sync", "sync", "sync"]
    assert client.action_planner.audit[-1].decision == "stale"


def test_daemon_stop_postcheck_known_native_disconnection_finishes_receipt(monkeypatch):
    client = MutagenClient("mutagen")
    probes, commands = [], []
    def list_sessions(kind):
        probes.append(kind)
        if commands:
            raise MutagenCommandError("unable to connect to daemon")
        return []
    monkeypatch.setattr(client, "list_sessions", list_sessions)
    monkeypatch.setattr(client, "command", lambda args, **_kwargs: commands.append(args) or "stop acknowledged")
    monkeypatch.setattr(mutagen_client, "read_registration", lambda _binary: ("unsupported", ""))
    plan = client.prepare_daemon_plan("stop")
    consented = client.consent_action_plan(plan, consent=True, typed_confirmation=plan.typed_confirmation)
    assert client.execute("daemon", "stop", operator_consent=True, action_plan=consented) == "stop acknowledged"
    assert commands == [["daemon", "stop"]]
    assert probes == ["sync", "sync", "sync"]
    assert client.action_planner.audit[-1].decision == "finished"


def test_daemon_unknown_initial_preflight_has_no_consent_or_native_action(monkeypatch):
    client = MutagenClient("mutagen")
    probes, commands = [], []
    def list_sessions(kind):
        probes.append(kind)
        raise MutagenCommandTimeout("timed out")
    monkeypatch.setattr(client, "list_sessions", list_sessions)
    monkeypatch.setattr(client, "command", lambda args, **_kwargs: commands.append(args))
    monkeypatch.setattr(mutagen_client, "read_registration", lambda _binary: ("unsupported", ""))
    with pytest.raises(MutagenError, match="daemon state could not be verified"):
        client.prepare_daemon_plan("start")
    assert probes == ["sync"]
    assert commands == []
    assert not client.action_planner.audit


def test_daemon_known_stopped_preview_cannot_match_unknown_execution_probe(monkeypatch):
    client = MutagenClient("mutagen")
    probes, commands = [], []
    def list_sessions(kind):
        probes.append(kind)
        if len(probes) == 1:
            raise MutagenCommandError("daemon not running")
        raise MutagenCommandTimeout("timed out")
    monkeypatch.setattr(client, "list_sessions", list_sessions)
    monkeypatch.setattr(client, "command", lambda args, **_kwargs: commands.append(args) or "unexpected")
    monkeypatch.setattr(mutagen_client, "read_registration", lambda _binary: ("unsupported", ""))
    plan = client.prepare_daemon_plan("start")
    consented = client.consent_action_plan(plan, consent=True)
    with pytest.raises(MutagenError, match="daemon state could not be verified"):
        client.execute("daemon", "start", operator_consent=True, action_plan=consented)
    assert probes == ["sync", "sync"]
    assert commands == []
    assert client.action_planner.audit[-1].decision == "cancelled"


def test_daemon_start_unknown_postcheck_is_not_native_success(monkeypatch):
    client = MutagenClient("mutagen")
    probes, commands = [], []
    def list_sessions(kind):
        probes.append(kind)
        if commands:
            raise MutagenCommandTimeout("timed out")
        raise MutagenCommandError("daemon not running")
    monkeypatch.setattr(client, "list_sessions", list_sessions)
    monkeypatch.setattr(client, "command", lambda args, **_kwargs: commands.append(args) or "start acknowledged")
    monkeypatch.setattr(mutagen_client, "read_registration", lambda _binary: ("unsupported", ""))
    plan = client.prepare_daemon_plan("start")
    consented = client.consent_action_plan(plan, consent=True)
    with pytest.raises(MutagenError, match="post-check could not verify the current state"):
        client.execute("daemon", "start", operator_consent=True, action_plan=consented)
    assert probes == ["sync", "sync", "sync"]
    assert commands == [["daemon", "start"]]
    assert client.action_planner.audit[-1].decision == "stale"


def test_daemon_start_uses_planned_exact_command_and_native_postcheck(monkeypatch):
    from mutaui.adapters import mutagen_client

    state = {"running": False}

    class PlannedDaemonClient(MutagenClient):
        def _daemon_state(self):
            return state["running"]

        def command(self, arguments, *, timeout):
            assert arguments == ["daemon", "start"]
            assert timeout == 40
            state["running"] = True
            return "started"

    monkeypatch.setattr(mutagen_client, "read_registration", lambda _binary: ("unsupported", ""))
    client = PlannedDaemonClient("mutagen")
    plan = client.prepare_daemon_plan("start")
    assert plan.target_ids[0].startswith("daemon:")
    plan = client.consent_action_plan(plan, consent=True)

    result = client.execute("daemon", "start", operator_consent=True, action_plan=plan)

    assert result == "started"
    assert client.action_planner.audit[-1].decision == "finished"
    assert client.action_planner.audit[-1].target_ids == plan.target_ids


def test_daemon_stop_requires_typed_r3_confirmation_and_verifies_stopped(monkeypatch):
    from mutaui.adapters import mutagen_client

    state = {"running": True}

    class PlannedDaemonClient(MutagenClient):
        def _daemon_state(self):
            return state["running"]

        def command(self, arguments, *, timeout):
            assert arguments == ["daemon", "stop"]
            state["running"] = False
            return "stopped"

    monkeypatch.setattr(mutagen_client, "read_registration", lambda _binary: ("unsupported", ""))
    client = PlannedDaemonClient("mutagen")
    plan = client.prepare_daemon_plan("stop")
    assert plan.risk == "R3"
    assert plan.requires_typed_confirmation
    plan = client.consent_action_plan(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
    )

    result = client.execute("daemon", "stop", operator_consent=True, action_plan=plan)

    assert result == "stopped"
    assert client.action_planner.audit[-1].decision == "finished"


def test_daemon_action_rejects_changed_preflight_without_running_command(monkeypatch):
    from mutaui.adapters import mutagen_client

    class ChangingDaemonClient(MutagenClient):
        def __init__(self):
            super().__init__("mutagen")
            self.states = iter((False, True))
            self.commands = []

        def _daemon_state(self):
            return next(self.states)

        def command(self, arguments, *, timeout):
            self.commands.append(arguments)
            return "unexpected"

    monkeypatch.setattr(mutagen_client, "read_registration", lambda _binary: ("unsupported", ""))
    client = ChangingDaemonClient()
    plan = client.prepare_daemon_plan("start")
    plan = client.consent_action_plan(plan, consent=True)

    with pytest.raises(MutagenError, match="changed after its action preview"):
        client.execute("daemon", "start", operator_consent=True, action_plan=plan)

    assert client.commands == []
    assert client.action_planner.audit[-1].decision == "stale"


def test_daemon_actions_reject_session_targets_and_unplanned_execution():
    client = MutagenClient("mutagen")
    with pytest.raises(MutagenError, match="do not accept session targets"):
        client.execute("daemon", "start", target="unexpected")
    with pytest.raises(MutagenError, match="consented exact daemon ActionPlan"):
        client.execute("daemon", "start", operator_consent=True)


def test_postcheck_failure_closes_plan_as_stale(monkeypatch, tmp_path):
    exe = tmp_path / "mutagen.exe"
    exe.write_bytes(b"stub")
    commands = []

    class Completed:
        returncode = 0
        stdout = "paused"
        stderr = ""

    from mutaui.adapters import mutagen_client

    monkeypatch.setattr(
        mutagen_client,
        "run_bounded_command",
        lambda command, **kw: commands.append(command) or Completed(),
    )
    client = MutagenClient(str(exe))
    native_row = {"identifier": "sync_abc", "configuration": {"mode": "two-way-safe"}}
    calls = 0

    def list_sessions(_area):
        nonlocal calls
        calls += 1
        return [native_row] if calls == 1 else []

    client.list_sessions = list_sessions
    fingerprint = client.session_preflight_fingerprint([native_row])

    with pytest.raises(MutagenError, match="post-check"):
        client.execute(
            "sync",
            "pause",
            "sync_abc",
            operator_consent=True,
            expected_preflight_fingerprint=fingerprint,
        )

    assert commands == [[str(exe), "sync", "pause", "sync_abc"]]
    assert client.action_planner.audit[-1].decision == "stale"


def test_create_requires_reviewed_plan_and_verifies_new_native_id():
    class CreateClient(MutagenClient):
        def __init__(self, session_batches):
            super().__init__("")
            self.session_batches = iter(session_batches)
            self.commands = []

        def list_sessions(self, _area):
            return next(self.session_batches)

        def command(self, arguments, *, timeout):
            self.commands.append((arguments, timeout))
            return "created"

    options = ["--name=created-exact", "--mode=two-way-safe", "/alpha", "/beta"]
    created = {
        "identifier": "sync-new-exact",
        "name": "created-exact",
        "alpha": {"protocol": 0, "path": "/alpha"},
        "beta": {"protocol": 0, "path": "/beta"},
    }
    client = CreateClient([[], [created]])
    plan = client.prepare_create_plan("sync", options)
    plan = client.consent_action_plan(plan, consent=True)

    output = client.execute(
        "sync",
        "create",
        options=options,
        operator_consent=True,
        action_plan=plan,
    )

    assert output == "created"
    assert client.commands == [(["sync", "create", *options], 120)]
    assert client.action_planner.audit[-1].decision == "finished"
    assert "sync-new-exact" in client.action_planner.audit[-1].reason
    assert client.last_created_session == (
        "sync",
        "sync-new-exact",
        ("sync", "create", *options),
    )


def test_replica_create_requires_exact_typed_confirmation():
    client = MutagenClient("")
    options = ["--mode=one-way-replica", "/alpha", "/beta"]

    plan = client.prepare_create_plan("sync", options)
    assert not plan.backup_required
    assert plan.risk == "R3"
    assert plan.requires_typed_confirmation

    with pytest.raises(ActionPlanningError, match="Typed confirmation"):
        client.consent_action_plan(
            plan,
            consent=True,
            typed_confirmation="APPLY wrong-target",
        )
    assert client.action_planner.audit[-1].decision == "cancelled"


def test_create_postcheck_refuses_ambiguous_new_session_ids():
    class AmbiguousCreateClient(MutagenClient):
        def __init__(self):
            super().__init__("")
            self.session_batches = iter(
                [
                    [],
                    [
                        {"identifier": "sync-new-a", "name": "first"},
                        {"identifier": "sync-new-b", "name": "second"},
                    ],
                ]
            )

        def list_sessions(self, _area):
            return next(self.session_batches)

        def command(self, _arguments, *, timeout):
            assert timeout == 120
            return "created"

    client = AmbiguousCreateClient()
    options = ["--mode=two-way-safe", "/alpha", "/beta"]
    plan = client.prepare_create_plan("sync", options)
    plan = client.consent_action_plan(plan, consent=True)

    with pytest.raises(MutagenError, match="new exact session ID could not be verified"):
        client.execute(
            "sync",
            "create",
            options=options,
            operator_consent=True,
            action_plan=plan,
        )

    assert client.action_planner.audit[-1].decision == "stale"


def test_registration_platform():
    if sys.platform == "darwin":
        assert read_registration("")[0] == "unregistered"
    elif sys.platform != "win32":
        assert read_registration("")[0] == "unsupported"


def test_forward_create_fails_closed_when_socket_option_is_not_advertised(monkeypatch):
    client = MutagenClient("mutagen")
    calls = []

    def command(args, **kwargs):
        calls.append((args, kwargs))
        return "Options:\n  --socket-overwrite-mode=<mode>\n"

    monkeypatch.setattr(client, "command", command)

    with pytest.raises(MutagenError, match="not supported by the installed Mutagen"):
        client.prepare_create_plan(
            "forward",
            [
                "--socket-owner-source=operator",
                "unix:/tmp/source.sock",
                "unix:/tmp/destination.sock",
            ],
        )

    assert calls == [(["forward", "create", "--help"], {"readonly": True, "timeout": 5})]


def test_forward_create_accepts_socket_options_advertised_by_installed_cli(monkeypatch):
    client = MutagenClient("mutagen")
    calls = []

    def command(args, **kwargs):
        calls.append((args, kwargs))
        return (
            "Options:\n"
            "  --socket-owner-source=<owner>\n"
            "  --socket-permission-mode-destination=<mode>\n"
        )

    monkeypatch.setattr(client, "command", command)
    options = [
        "--socket-owner-source=operator",
        "--socket-permission-mode-destination=0600",
        "unix:/tmp/source.sock",
        "unix:/tmp/destination.sock",
    ]

    plan = client.prepare_create_plan("forward", options)

    assert plan.argv == ("forward", "create", *options)
    assert plan.risk == "R2"
    assert calls == [(["forward", "create", "--help"], {"readonly": True, "timeout": 5})]


def test_forward_socket_overwrite_uses_high_risk_plan(monkeypatch):
    client = MutagenClient("mutagen")
    monkeypatch.setattr(
        client,
        "command",
        lambda *_args, **_kwargs: "Options:\n  --socket-overwrite-mode-source=<mode>\n",
    )

    plan = client.prepare_create_plan(
        "forward",
        [
            "--socket-overwrite-mode-source=overwrite",
            "unix:/tmp/source.sock",
            "tcp:localhost:8080",
        ],
    )

    assert plan.action == "forward_socket_overwrite"
    assert plan.risk == "R3"


def test_command_requires_a_discoverable_binary_and_supported_environment(tmp_path, monkeypatch):
    # This case verifies the missing-binary path even when integration tests
    # expose an isolated Mutagen executable through PATH.
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(MutagenError, match="was not found"):
        MutagenClient("").command(["version"])
    missing = MutagenClient("mutagen")
    missing.binary = str(tmp_path / "missing-mutagen.exe")
    with pytest.raises(MutagenError, match="executable not found"):
        missing.command(["version"])

    binary = tmp_path / "mutagen.exe"
    binary.write_bytes(b"fake")
    client = MutagenClient(str(binary))
    with pytest.raises(MutagenError, match="Unsupported Mutagen environment"):
        client.command(["version"], env_overrides={"OTHER": "x"})
    with pytest.raises(MutagenError, match="absolute path"):
        client.command(["version"], env_overrides={"MUTAGEN_DATA_DIRECTORY": "relative"})


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr", "message"),
    [
        (1, "fallback output", "command failed", "command failed"),
        (1, "fallback output", "", "fallback output"),
        (2, "", "", "Exit code: 2"),
    ],
)
def test_command_reports_native_failure_details(
    tmp_path, monkeypatch, returncode, stdout, stderr, message
):
    binary = tmp_path / "mutagen.exe"
    binary.write_bytes(b"fake")
    client = MutagenClient(str(binary))
    monkeypatch.setattr(
        mutagen_client,
        "run_bounded_command",
        lambda *_args, **_kwargs: type(
            "Result", (), {"returncode": returncode, "stdout": stdout, "stderr": stderr}
        )(),
    )

    with pytest.raises(MutagenCommandError, match=message):
        client.command(["version"])


def test_command_translates_timeout_and_launch_errors(tmp_path, monkeypatch):
    binary = tmp_path / "mutagen.exe"
    binary.write_bytes(b"fake")
    client = MutagenClient(str(binary))
    monkeypatch.setattr(
        mutagen_client,
        "run_bounded_command",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            mutagen_client.subprocess.TimeoutExpired("mutagen", 5)
        ),
    )
    with pytest.raises(MutagenCommandTimeout, match="timed out after 35 s"):
        client.command(["version"])
    assert client.cli_launch_count == 1

    monkeypatch.setattr(
        mutagen_client,
        "run_bounded_command",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("launch failed")),
    )
    with pytest.raises(MutagenLaunchError, match="launch failed"):
        client.command(["version"])
    assert client.cli_launch_count == 1


def test_command_timeout_terminates_real_child_process(tmp_path):
    import time

    import psutil

    marker = tmp_path / "child.pid"
    code = (
        "import os,time; "
        f"open({str(marker)!r}, 'wb', buffering=0).write(str(os.getpid()).encode('ascii')); "
        "time.sleep(30)"
    )
    client = MutagenClient(sys.executable)

    with pytest.raises(MutagenCommandTimeout, match="timed out after 5 s"):
        client.command(["-c", code], timeout=5)

    child_pid = int(marker.read_text(encoding="ascii"))
    deadline = time.monotonic() + 1
    while psutil.pid_exists(child_pid) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not psutil.pid_exists(child_pid)


@pytest.mark.parametrize("second_read,expected_read_rate", [(180, 40.0), (80, None)])
def test_process_sampler_tracks_only_mutagen_and_ignores_counter_resets(
    monkeypatch, second_read, expected_read_rate
):
    from types import SimpleNamespace

    class GuiProcess:
        def cpu_percent(self, *, interval):
            assert interval is None
            return 4.5

        def memory_info(self):
            return SimpleNamespace(rss=500)

    class Process:
        pid = 12
        info = {"name": "Mutagen.exe", "memory_info": SimpleNamespace(rss=200)}

        def __init__(self):
            self.cpu = 1.0
            self.read = 100
            self.write = 200

        def create_time(self):
            return 1.0

        def is_running(self):
            return True

        def cpu_times(self):
            return SimpleNamespace(user=self.cpu, system=0.0)

        def io_counters(self):
            return SimpleNamespace(read_bytes=self.read, write_bytes=self.write)

    process = Process()
    monkeypatch.setattr(mutagen_client.psutil, "Process", lambda _pid: GuiProcess())
    sampler = ProcessSampler()
    monkeypatch.setattr(
        mutagen_client.psutil,
        "process_iter",
        lambda _attrs: [SimpleNamespace(info={"name": "python.exe"}), process],
    )
    times = iter((1.0, 3.0))
    monkeypatch.setattr(mutagen_client.time, "monotonic", lambda: next(times))

    first = sampler.sample_detailed()
    process.cpu = 2.0
    process.read = second_read
    process.write = 100
    second = sampler.sample_detailed()

    assert first["processes"] == 1
    assert first["cpu"] is None and first["gui_cpu"] is None
    assert first["memory"] == 200 and first["gui_memory"] == 500
    assert first["read_rate"] is None and first["write_rate"] is None
    assert second["cpu"] == 50.0
    assert second["read_rate"] == expected_read_rate
    assert second["write_rate"] is None
    assert second["memory"] == 200
    assert second["gui_cpu"] == 4.5
    assert sampler.last_processes[0]["name"] == "mutagen.exe"


def test_process_sampler_handles_unavailable_os_counters_and_memory(monkeypatch):
    from types import SimpleNamespace

    class GuiProcess:
        def cpu_percent(self, *, interval):
            raise OSError("process disappeared")

        def memory_info(self):
            raise OSError("process disappeared")

    class Process:
        pid = 22
        info = {"name": "mutagen-agent"}

        def create_time(self):
            return 2.0

        def is_running(self):
            return True

        def cpu_times(self):
            return SimpleNamespace(user=1.0, system=0.5)

        def memory_info(self):
            raise OSError("memory unavailable")

    class BrokenProcess:
        info = {"name": "mutagen"}

        def create_time(self):
            raise OSError("process exited")

    monkeypatch.setattr(mutagen_client.psutil, "Process", lambda _pid: GuiProcess())
    sampler = ProcessSampler()
    monkeypatch.setattr(
        mutagen_client.psutil,
        "process_iter",
        lambda _attrs: [SimpleNamespace(info={}), BrokenProcess(), Process()],
    )
    monkeypatch.setattr(mutagen_client.time, "monotonic", lambda: 1.0)

    result = sampler.sample_detailed()

    assert result["processes"] is None
    assert result["cpu"] is None
    assert result["memory"] is None
    assert result["gui_cpu"] is None
    assert result["gui_memory"] is None
    assert result["read_rate"] is None and result["write_rate"] is None
    assert sampler.last_processes[0]["read_rate"] is None


@pytest.mark.parametrize(
    ("raw", "expected", "result"),
    [
        ('"C:/Mutagen/mutagen.exe" daemon start', "C:/Mutagen/mutagen.exe", "registered"),
        ("other command", "C:/Mutagen/mutagen.exe", "other"),
        (17, "C:/Mutagen/mutagen.exe", "unknown"),
    ],
)
def test_windows_registration_classifies_read_only_registry_values(
    monkeypatch, raw, expected, result
):
    from types import SimpleNamespace

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    fake_winreg = SimpleNamespace(
        HKEY_CURRENT_USER=object(),
        KEY_READ=1,
        OpenKey=lambda *_args: Key(),
        QueryValueEx=lambda *_args: (raw, 1),
    )
    monkeypatch.setitem(sys.modules, "winreg", fake_winreg)
    monkeypatch.setattr(mutagen_client.sys, "platform", "win32")

    assert read_registration(expected)[0] == result


def test_daemon_planning_rejects_invalid_and_unsupported_registration_actions(monkeypatch):
    monkeypatch.setattr(mutagen_client, "read_registration", lambda _binary: ("unsupported", ""))
    client = MutagenClient("mutagen")

    with pytest.raises(MutagenError, match="Invalid daemon command"):
        client.prepare_daemon_plan("restart")
    with pytest.raises(MutagenError, match="unsupported on this platform"):
        client.prepare_daemon_plan("register")

    fingerprint = client._daemon_fingerprint("start", probe=False)
    assert len(fingerprint) == 64


@pytest.mark.parametrize(
    "options",
    [
        ["--all", "/alpha", "/beta"],
        ["--mode=two-way-safe", "/alpha\x00", "/beta"],
        ["--mode=two-way-safe", 17, "/beta"],
    ],
)
def test_create_plan_rejects_broad_and_malformed_arguments(options):
    with pytest.raises(MutagenError, match="invalid or broad argument"):
        MutagenClient("mutagen").prepare_create_plan("sync", options)


@pytest.mark.parametrize(
    "option",
    [
        "--socket-unrecognized=owner",
        "--socket-owner-source",
        "--socket-owner-source=",
        "--socket-owner-source=bad\nvalue",
    ],
)
def test_forward_create_rejects_invalid_socket_option_syntax(option):
    with pytest.raises(MutagenError, match="socket option"):
        MutagenClient("mutagen").prepare_create_plan(
            "forward", [option, "unix:/tmp/source", "unix:/tmp/destination"]
        )


def test_session_action_requires_every_exact_target_before_planning():
    client = MutagenClient("mutagen")
    client.list_sessions = lambda _area: []

    with pytest.raises(MutagenError, match="exact session no longer exists"):
        client._planned_session_action(
            "sync",
            "pause",
            ["missing-id"],
            ["sync", "pause", "missing-id"],
            expected_fingerprint="snapshot",
            operator_consent=True,
            timeout=40,
        )


def test_create_execution_rejects_a_consent_for_different_arguments():
    client = MutagenClient("")
    planned = client.prepare_create_plan("sync", ["--mode=two-way-safe", "/a", "/b"])
    consented = client.consent_action_plan(planned, consent=True)

    with pytest.raises(MutagenError, match="do not match"):
        client._execute_planned_create(
            ["sync", "create", "--mode=two-way-safe", "/other", "/b"],
            consented,
            operator_consent=True,
            timeout=120,
        )

    assert client.action_planner.audit[-1].decision == "cancelled"


def test_execute_terminate_refuses_a_session_that_remains_in_native_status():
    native = {"identifier": "sync-exact", "name": "Sync target"}

    class Client(MutagenClient):
        def __init__(self):
            super().__init__("mutagen")
            self.snapshots = iter(([native], [native]))

        def list_sessions(self, _area):
            return next(self.snapshots)

        def command(self, _args, *, timeout):
            return "terminated"

    client = Client()
    fingerprint = client.session_preflight_fingerprint([native])

    with pytest.raises(MutagenError, match="terminated session still present"):
        client.execute(
            "sync",
            "terminate",
            "sync-exact",
            operator_consent=True,
            expected_preflight_fingerprint=fingerprint,
        )

    assert client.action_planner.audit[-1].decision == "stale"


def test_registration_platform_fallback_and_windows_value_classification(monkeypatch, tmp_path):
    monkeypatch.setattr(mutagen_client.sys, "platform", "darwin")
    monkeypatch.setattr(mutagen_client.Path, "home", lambda: tmp_path)
    assert read_registration("/usr/bin/mutagen")[0] == "unregistered"
    assert mutagen_client._known_mutagen_locations()[0].as_posix() == "/opt/homebrew/bin/mutagen"

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    binary = r"C:\Mutagen\mutagen.exe"
    expected = f'"{binary}" daemon start'

    class Winreg:
        HKEY_CURRENT_USER = object()
        KEY_READ = 1

        @staticmethod
        def OpenKey(*_args):
            return Key()

        @staticmethod
        def QueryValueEx(_key, _name):
            return expected, 1

    monkeypatch.setattr(mutagen_client.sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "winreg", Winreg)
    assert read_registration(binary) == ("registered", expected)


def test_execute_many_deduplicates_explicit_targets_and_keeps_flush_nonblocking(monkeypatch):
    client = MutagenClient("")
    captured = {}

    def planned(area, action, targets, arguments, **kwargs):
        captured.update(area=area, action=action, targets=targets, arguments=arguments, **kwargs)
        return "planned"

    monkeypatch.setattr(client, "_planned_session_action", planned)

    result = client.execute_many(
        "sync",
        "flush",
        ["session-a", "session-a", "session-b"],
        operator_consent=True,
        expected_preflight_fingerprint="snapshot-hash",
    )

    assert result == "planned"
    assert captured["targets"] == ["session-a", "session-b"]
    assert captured["arguments"] == ["sync", "flush", "--skip-wait", "session-a", "session-b"]
    assert captured["expected_fingerprint"] == "snapshot-hash"
    assert captured["timeout"] == 120


@pytest.mark.parametrize(
    "action,daemon_running,registration,expected_error",
    [
        ("start", False, "unregistered", "could not find the started daemon"),
        ("stop", True, "unregistered", "daemon still running"),
        ("register", False, "unregistered", "could not verify daemon registration"),
        ("unregister", False, "registered", "could not verify registration removal"),
    ],
)
def test_planned_daemon_actions_fail_when_native_postcheck_does_not_converge(
    monkeypatch, action, daemon_running, registration, expected_error
):
    client = MutagenClient("mutagen")
    commands = []
    state = {"running": daemon_running, "registration": registration}
    monkeypatch.setattr(client, "_daemon_state", lambda: state["running"])
    monkeypatch.setattr(
        mutagen_client,
        "read_registration",
        lambda _binary: (state["registration"], "mutagen daemon " + state["registration"]),
    )
    monkeypatch.setattr(
        client,
        "command",
        lambda args, **_kwargs: commands.append(args) or "completed",
    )
    plan = client.prepare_daemon_plan(action)
    consented = client.consent_action_plan(
        plan, consent=True, typed_confirmation=plan.typed_confirmation
    )

    with pytest.raises(MutagenError, match=expected_error):
        client.execute("daemon", action, operator_consent=True, action_plan=consented)

    assert commands == [["daemon", action]]


def test_command_requires_absolute_isolated_mutagen_data_directory(monkeypatch):
    client = MutagenClient("mutagen")
    client.binary = "mutagen.exe"
    monkeypatch.setattr(mutagen_client.os.path, "isfile", lambda _path: True)

    with pytest.raises(MutagenError, match="data directory must be an absolute path"):
        client.command(
            ["daemon", "start"],
            env_overrides={"MUTAGEN_DATA_DIRECTORY": "relative-test-data"},
        )


def test_command_forwards_only_the_valid_isolated_data_directory(tmp_path, monkeypatch):
    client = MutagenClient("mutagen")
    client.binary = "mutagen.exe"
    captured = {}
    monkeypatch.setattr(mutagen_client.os.path, "isfile", lambda _path: True)

    def run(argv, **kwargs):
        captured.update(argv=argv, kwargs=kwargs)
        return mutagen_client.subprocess.CompletedProcess(argv, 0, "version", "")

    monkeypatch.setattr(mutagen_client, "run_bounded_command", run)
    data_directory = str(tmp_path / "isolated-mutagen-data")

    assert (
        client.command(
            ["version"],
            readonly=True,
            env_overrides={"MUTAGEN_DATA_DIRECTORY": data_directory},
        )
        == "version"
    )
    assert captured["argv"] == ["mutagen.exe", "version"]
    assert captured["kwargs"]["env"]["MUTAGEN_DATA_DIRECTORY"] == data_directory
    assert captured["kwargs"]["env"]["MUTAGEN_DISABLE_AUTOSTART"] == "1"
    assert captured["kwargs"]["env"]["NO_COLOR"] == "1"


def test_list_sessions_rejects_unsupported_kind_before_cli(monkeypatch):
    client = MutagenClient("mutagen")
    monkeypatch.setattr(
        client, "command", lambda *_args, **_kwargs: pytest.fail("CLI must not run")
    )

    with pytest.raises(ValueError, match="Unknown session type"):
        client.list_sessions("daemon")


def test_create_execution_requires_consent_and_a_consented_exact_plan():
    client = MutagenClient("mutagen")
    with pytest.raises(MutagenError, match="explicit operator confirmation"):
        client.execute("sync", "create", options=["/alpha", "/beta"])
    with pytest.raises(MutagenError, match="consented create ActionPlan"):
        client.execute("sync", "create", options=["/alpha", "/beta"], operator_consent=True)


def test_create_plan_rejects_missing_exact_endpoint():
    with pytest.raises(MutagenError, match="two exact endpoints"):
        MutagenClient("mutagen").prepare_create_plan("sync", ["/alpha"])


def test_execute_many_non_flush_does_not_inject_flush_only_flag(monkeypatch):
    client = MutagenClient("mutagen")
    captured = {}

    def planned(area, action, targets, arguments, **kwargs):
        captured.update(area=area, action=action, targets=targets, arguments=arguments)
        return "planned"

    monkeypatch.setattr(client, "_planned_session_action", planned)
    assert client.execute_many("sync", "pause", ["session-one"], operator_consent=True) == "planned"
    assert captured["arguments"] == ["sync", "pause", "session-one"]
