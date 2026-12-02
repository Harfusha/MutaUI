"""Invalid replacement inputs must preserve exact targets and local metadata."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime

import pytest

from mutaui.adapters.mutagen_snapshot import from_session_dict
from mutaui.adapters.settings import DEFAULT_SETTINGS
from mutaui.services.forward_configuration import (
    normalize_forward_configuration,
    render_forward_replacement_arguments,
)
from mutaui.services.reconfiguration import validate_native_command_snapshot
from mutaui.services.replacement import (
    load_replacement_metadata,
    migrate_replacement_preferences,
)
from mutaui.services.session_provenance import SessionProvenanceStore
from mutaui.services.sync_configuration import load_effective_forward_configuration


@pytest.mark.parametrize(
    "original",
    [
        ("forward", "create", "source"),
        ("sync", "create", "source", "destination"),
        ("forward", "create", "", "destination"),
        ("forward", "create", "source\x00other", "destination"),
        ("forward", "create", "source", None),
    ],
)
def test_forward_replacement_refuses_unreplayable_original_arguments(original):
    with pytest.raises(ValueError, match="original forwarding|forwarding arguments"):
        render_forward_replacement_arguments(original, {}, "--no-global-configuration --paused")


@pytest.mark.parametrize("missing", ["--paused", "--no-global-configuration"])
def test_forward_replacement_requires_both_isolation_flags_before_rendering(missing):
    original = ("forward", "create", "tcp:localhost:8080", "tcp:localhost:80")
    help_text = "--paused --no-global-configuration".replace(missing, "")
    with pytest.raises(ValueError, match=f"does not document {missing}"):
        render_forward_replacement_arguments(original, {}, help_text)


def test_forward_replacement_preserves_existing_isolation_without_duplicate_flags():
    original = (
        "forward",
        "create",
        "--name=reviewed-listener",
        "--paused",
        "--no-global-configuration",
        "--socket-owner-source=previous-owner",
        "unix:/reviewed/source.sock",
        "unix:/reviewed/destination.sock",
    )
    rendered = render_forward_replacement_arguments(
        original,
        {"source.socket.owner": "current-owner"},
        "--socket-owner-source --paused --no-global-configuration",
    )
    assert rendered == tuple(
        arg for arg in original if arg != "--socket-owner-source=previous-owner"
    ) + ("--socket-owner-source=current-owner",)
    assert rendered.count("--paused") == rendered.count("--no-global-configuration") == 1


@pytest.mark.parametrize(
    ("configuration", "expected", "invalid_path"),
    [
        (
            {"socket": ["invalid-shared"], "source": {"socket": {"owner": "source-owner"}}},
            {"source": {"socket": {"owner": "source-owner"}}, "destination": {}},
            "socket",
        ),
        (
            {"socket": {"owner": "shared-owner"}, "source": {"socket": "invalid-endpoint"}},
            {
                "source": {"socket": {"owner": "shared-owner"}},
                "destination": {"socket": {"owner": "shared-owner"}},
            },
            "source.socket",
        ),
        (
            {"socket": None},
            {"source": {}, "destination": {}},
            None,
        ),
    ],
)
def test_forward_display_normalization_does_not_authorize_malformed_native_configuration(
    configuration, expected, invalid_path
):
    original = copy.deepcopy(configuration)
    assert normalize_forward_configuration(configuration) == expected
    assert configuration == original
    if invalid_path is not None:
        snapshot = from_session_dict(
            "forward",
            {"identifier": "forward-reviewed", **configuration},
            measured_at=datetime(2026, 12, 2, tzinfo=UTC),
        )
        validation = validate_native_command_snapshot(
            snapshot,
            command_arguments=("forward", "create", "tcp:localhost:8080", "tcp:localhost:80"),
            command_target_identifier="forward-reviewed",
        )
        assert invalid_path in validation.unknown_configuration_paths
        assert not validation.snapshot_inputs_complete


@pytest.mark.parametrize(
    ("old_id", "new_id", "kind"),
    [("", "new", "sync"), ("old", "", "sync"), ("same", "same", "sync"), ("old", "new", "daemon")],
)
def test_replacement_metadata_requires_distinct_exact_session_ids(old_id, new_id, kind):
    settings = {"session_prefs": {"old": {"label": "keep"}}, "favorites": {"sync": ["old"]}}
    original = copy.deepcopy(settings)
    with pytest.raises(ValueError, match="Distinct exact IDs"):
        migrate_replacement_preferences(settings, old_id, new_id, kind)
    assert settings == original


@pytest.mark.parametrize(
    "invalid",
    [
        {"session_prefs": []},
        {"session_prefs": {"old": []}},
        {"session_prefs": {"old": {}, "new": "invalid-newer-edit"}},
        {"favorites": []},
        {"favorites": {"sync": "old"}},
        {"favorites": {"sync": ["old", 17]}},
    ],
)
def test_replacement_metadata_rejects_malformed_stores_without_partial_local_edits(invalid):
    settings = {
        "session_prefs": {"old": {"label": "keep"}},
        "favorites": {"sync": ["old"], "forward": ["unrelated"]},
        **invalid,
    }
    original = copy.deepcopy(settings)
    with pytest.raises(ValueError, match="Local session (preferences|favorites) are invalid"):
        migrate_replacement_preferences(settings, "old", "new", "sync")
    assert settings == original


@pytest.mark.parametrize("current", [{"schema_version": 99}, {**DEFAULT_SETTINGS, "theme": []}])
def test_replacement_metadata_warning_cannot_restore_or_adopt_an_older_settings_backup(
    tmp_path, current
):
    path = tmp_path / "settings.json"
    sidecar = path.with_name(path.name + ".last-valid.bak")
    payload = json.dumps(current).encode()
    known_good = json.dumps(DEFAULT_SETTINGS).encode()
    path.write_bytes(payload)
    sidecar.write_bytes(known_good)
    with pytest.raises(ValueError, match="need review"):
        load_replacement_metadata(path)
    assert path.read_bytes() == payload
    assert sidecar.read_bytes() == known_good
    assert {item.name for item in tmp_path.iterdir()} == {path.name, sidecar.name}


@pytest.mark.parametrize("explicit_archive", [False, True])
def test_archiving_only_active_provenance_never_rewrites_the_store_or_archive(
    tmp_path, explicit_archive
):
    path = tmp_path / "provenance.json"
    store = SessionProvenanceStore(path)
    arguments = ("sync", "create", "/reviewed/alpha", "/reviewed/beta")
    store.record("sync-active", arguments)
    archive = tmp_path / "existing-archive.json" if explicit_archive else None
    if archive is not None:
        archive.write_bytes(b"preserve previous archive")
    original = path.read_bytes()
    original_files = {item.name for item in tmp_path.iterdir()}
    assert store.archive_inactive_records({"sync-active"}, archive_path=archive) == (0, 1)
    assert path.read_bytes() == original
    assert {item.name for item in tmp_path.iterdir()} == original_files
    if archive is not None:
        assert archive.read_bytes() == b"preserve previous archive"
    assert store.get("sync-active").create_arguments == arguments


@pytest.mark.parametrize("payload", [b"forward: [", b"- sequence-root\n", b"\xffinvalid-utf8"])
def test_invalid_global_forward_yaml_stays_invalid_without_local_rewrite(tmp_path, payload):
    path = tmp_path / "global.yml"
    path.write_bytes(payload)
    result = load_effective_forward_configuration(path, [])
    assert not result.valid
    assert result.values == () and result.error
    assert result.source_path == str(path)
    assert path.read_bytes() == payload
