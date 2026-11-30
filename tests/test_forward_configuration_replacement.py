import pytest

from mutaui.services.forward_configuration import (
    extract_forward_configuration,
    forward_configuration_rows,
    forward_replacement_values,
    render_forward_replacement_arguments,
)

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
