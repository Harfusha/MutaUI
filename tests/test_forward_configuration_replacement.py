from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from mutaui.adapters.mutagen_snapshot import from_session_dict
from mutaui.services.action_planner import ActionPlanner, ActionRequest
from mutaui.services.forward_configuration import (
    extract_forward_configuration,
    forward_configuration_rows,
    forward_replacement_values,
    normalize_forward_configuration,
    render_forward_replacement_arguments,
)
from mutaui.services.reconfiguration import build_reconfiguration_preview
from mutaui.services.replacement import ReplacementRequest, replace_non_project_mutagen_session

HELP = (
    "--socket-owner-source --socket-owner-destination "
    "--socket-group-source --socket-group-destination "
    "--socket-permission-mode-source --socket-permission-mode-destination "
    "--socket-overwrite-mode-source --socket-overwrite-mode-destination "
    "--no-global-configuration --paused"
)


def test_endpoint_overrides_take_precedence_over_shared_socket_values():
    session = {
        "socket": {"owner": "shared", "overwriteMode": "leave"},
        "source": {"socket": {"owner": "source", "overwriteMode": "overwrite"}},
        "destination": {"socket": {"owner": "destination"}},
    }

    rows = {row.key: row for row in forward_configuration_rows(session)}

    assert rows["source.socket.owner"].current_value == "source"
    assert rows["destination.socket.owner"].current_value == "destination"
    assert rows["source.socket.overwriteMode"].current_value == "overwrite"
    assert rows["destination.socket.overwriteMode"].current_value == "leave"
    assert extract_forward_configuration(session) == {
        "socket": {"owner": "shared", "overwriteMode": "leave"},
        "source": {"socket": {"overwriteMode": "overwrite", "owner": "source"}},
        "destination": {"socket": {"owner": "destination"}},
    }


def test_forward_renderer_preserves_exact_targets_and_applies_only_supported_proposals():
    original = ("forward", "create", "--name=service", "tcp:localhost:8080", "tcp:remote:80")

    rendered = render_forward_replacement_arguments(
        original,
        {"source.socket.owner": "operator", "destination.socket.permissionMode": "0600"},
        HELP,
    )

    assert rendered == (
        *original,
        "--socket-owner-source=operator",
        "--socket-permission-mode-destination=0600",
        "--no-global-configuration",
        "--paused",
    )


def test_shared_socket_configuration_is_explicit_in_replacement_and_restore_arguments():
    session = {
        "socket": {"permissionMode": "0600"},
        "source": {"endpoint": "tcp:localhost:8080"},
        "destination": {"endpoint": "tcp:remote:80"},
    }

    args = render_forward_replacement_arguments(
        ("forward", "create", "tcp:localhost:8080", "tcp:remote:80"),
        forward_replacement_values(session),
        HELP,
    )

    assert "--socket-permission-mode-source=0600" in args
    assert "--socket-permission-mode-destination=0600" in args
    assert "--no-global-configuration" in args


def test_shared_and_endpoint_socket_configuration_have_same_effective_snapshot():
    shared = {
        "socket": {"permissionMode": "0600"},
        "source": {"endpoint": "tcp:localhost:8080"},
        "destination": {"endpoint": "tcp:remote:80"},
    }
    expanded = {
        "source": {
            "endpoint": "tcp:localhost:8080",
            "socket": {"permissionMode": "0600"},
        },
        "destination": {
            "endpoint": "tcp:remote:80",
            "socket": {"permissionMode": "0600"},
        },
    }
    assert normalize_forward_configuration(shared) == normalize_forward_configuration(expanded)


@pytest.mark.parametrize("reject_replacement", [False, True])
def test_forward_replacement_checks_expanded_socket_values_on_apply_and_restore(
    reject_replacement, tmp_path
):
    original_id = "forward-original"
    targets = {"source": "tcp:localhost:8080", "destination": "tcp:localhost:80"}
    endpoints = {side: {"endpoint": url} for side, url in targets.items()}
    original = {"identifier": original_id, "socket": {"permissionMode": "0600"}, **endpoints}
    old_config = extract_forward_configuration(original)
    new_config = {**old_config, "source": {"socket": {"permissionMode": "0660"}}}
    argv = ("forward", "create", *targets.values())
    old_values = forward_replacement_values(original)
    old_argv = render_forward_replacement_arguments(argv, old_values, HELP)
    new_argv = render_forward_replacement_arguments(
        argv, {**old_values, "source.socket.permissionMode": "0660"}, HELP
    )
    snapshot = from_session_dict("forward", original, measured_at=datetime.now(UTC))
    preview = build_reconfiguration_preview(
        snapshot, new_config, command_arguments=old_argv, command_target_identifier=original_id
    )
    planner = ActionPlanner(now=lambda: 1.0)
    plan = planner.prepare(
        ActionRequest(
            action="forward_reconfigure",
            target_ids=(original_id,),
            argv=new_argv,
            preflight_fingerprint=preview.source_sha256,
            capabilities=("forward_reconfigure",),
        )
    )
    plan = planner.consent(
        plan.plan_id, consent=True, current_preflight_fingerprint=preview.source_sha256
    )
    rows = {original_id: original}
    resumed = []

    def command(args, **_kwargs):
        if args[1] == "terminate":
            del rows[args[2]]
            return
        is_replacement = tuple(args) == new_argv
        identifier = "forward-new" if is_replacement else "forward-restored"
        row = {"identifier": identifier, "paused": "--paused" in args}
        for side, endpoint in endpoints.items():
            flag = f"--socket-permission-mode-{side}="
            mode = next(arg.removeprefix(flag) for arg in args if arg.startswith(flag))
            if is_replacement and reject_replacement and side == "source":
                mode = "0644"
            row[side] = {**endpoint, "socket": {"permissionMode": mode}}
        rows[identifier] = row
        return f"Created session {identifier}"

    client = SimpleNamespace(
        action_planner=planner,
        list_sessions=lambda _kind: list(rows.values()),
        command=command,
        execute_many=lambda _kind, _action, identifiers, **_kwargs: resumed.extend(identifiers),
    )
    receipt = replace_non_project_mutagen_session(
        ReplacementRequest(
            plan,
            original_id,
            preview.source_sha256,
            old_argv,
            new_argv,
            old_config,
            new_config,
            preview.validation,
            kind="forward",
        ),
        client,
        consent=True,
        audit=lambda _event: None,
        kind="forward",
        journal_root=tmp_path / "replacement-journal",
    )
    assert receipt.verified is not reject_replacement
    assert receipt.restore_attempted is reject_replacement
    assert not receipt.recovery_uncertain
    expected_id = "forward-restored" if reject_replacement else "forward-new"
    assert list(rows) == resumed == [expected_id]


def test_forward_renderer_rejects_undocumented_flags_and_broad_targeting():
    with pytest.raises(ValueError, match="does not document"):
        render_forward_replacement_arguments(
            ("forward", "create", "source", "destination"),
            {"source.socket.owner": "operator"},
            "--no-global-configuration --paused",
        )
    with pytest.raises(ValueError, match="Broad"):
        render_forward_replacement_arguments(
            ("forward", "create", "--all", "source", "destination"), {}, HELP
        )
