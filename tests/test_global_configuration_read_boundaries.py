"""Global configuration readers reject blocked/unbounded input before create consent."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.adapters import private_files
from mutaui.adapters.mutagen_client import MutagenClient, MutagenError
from mutaui.adapters.yaml_config import YAML_MAX_BYTES
from mutaui.services import sync_configuration as configuration
from mutaui.services.action_planner import ActionPlanner

READERS = ("fingerprint", "sync", "forward")


def read_configuration(kind, path):
    if kind == "fingerprint":
        return configuration.compute_global_config_fingerprint(path)
    loader = getattr(configuration, f"load_effective_{kind}_configuration")
    return loader(path, [])


def assert_unreadable(kind, result):
    if kind == "fingerprint":
        assert result == ("unreadable", False)
    else:
        assert not result.valid
        assert result.values == ()
        assert "Could not read global Mutagen configuration" in result.error


@pytest.mark.parametrize("kind", READERS)
def test_missing_global_configuration_is_distinct_from_unsafe_existing_path(tmp_path, kind):
    path = tmp_path / "global.yml"
    absent = read_configuration(kind, path)
    if kind == "fingerprint":
        assert absent == ("none", False)
    else:
        assert absent.valid and not absent.values
    path.mkdir()
    assert_unreadable(kind, read_configuration(kind, path))
    assert path.is_dir()


def test_valid_global_configuration_keeps_original_fingerprint_and_effective_defaults(tmp_path):
    path = tmp_path / "global.yml"
    payload = b"sync:\n  defaults:\n    mode: two-way-safe\nforward:\n  defaults:\n    socket:\n      owner: adam\n"
    path.write_bytes(payload)
    assert configuration.compute_global_config_fingerprint(path) == (
        hashlib.sha256(payload).hexdigest()[:16],
        True,
    )
    sync = configuration.load_effective_sync_configuration(path, [])
    forward = configuration.load_effective_forward_configuration(path, [])
    assert sync.valid and sync.as_mapping()["mode"] == "two-way-safe"
    assert forward.valid and forward.as_mapping()["socket.owner"] == "adam"
    assert path.read_bytes() == payload


@pytest.mark.parametrize("kind", READERS)
def test_global_configuration_reader_enforces_limit_before_parsing_or_hashing(
    tmp_path, monkeypatch, kind
):
    assert configuration.YAML_MAX_BYTES == YAML_MAX_BYTES == 4 * 1024 * 1024
    monkeypatch.setattr(configuration, "YAML_MAX_BYTES", 64)
    path = tmp_path / "global.yml"
    payload = b"#" + b"x" * 62 + b"\n"
    path.write_bytes(payload)
    exact = read_configuration(kind, path)
    assert exact[1] if kind == "fingerprint" else exact.valid
    path.write_bytes(payload + b"\n")
    assert_unreadable(kind, read_configuration(kind, path))
    assert path.read_bytes() == payload + b"\n"


@pytest.mark.parametrize("kind", READERS)
@pytest.mark.parametrize(
    "error",
    [PermissionError("sharing denied"), OSError("locked"), FileNotFoundError("changed after open")],
)
def test_failed_read_or_lost_generation_never_becomes_missing_configuration(
    tmp_path, monkeypatch, kind, error
):
    path = tmp_path / "global.yml"
    path.write_text("sync: {}\n", encoding="utf-8")

    def refuse(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(configuration, "read_private_bytes", refuse)
    assert_unreadable(kind, read_configuration(kind, path))
    assert path.read_text() == "sync: {}\n"


@pytest.mark.parametrize("kind", READERS)
@pytest.mark.parametrize(
    "metadata",
    [
        SimpleNamespace(st_mode=stat.S_IFIFO | 0o600, st_file_attributes=0),
        SimpleNamespace(st_mode=stat.S_IFCHR | 0o600, st_file_attributes=0),
        SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_file_attributes=0x400),
    ],
)
def test_global_readers_reject_nonregular_and_windows_reparse_metadata_before_stream_read(
    tmp_path, monkeypatch, kind, metadata
):
    path = tmp_path / "global.yml"
    path.write_text("sync: {}\n", encoding="utf-8")
    filesystem = SimpleNamespace(**vars(os))
    filesystem.fstat = lambda _descriptor: metadata
    filesystem.fdopen = lambda *_args, **_kwargs: pytest.fail(
        "unsafe metadata must be rejected before reading"
    )
    monkeypatch.setattr(private_files, "os", filesystem)
    assert_unreadable(kind, read_configuration(kind, path))
    assert path.read_text() == "sync: {}\n"


@pytest.mark.parametrize("kind", READERS)
def test_global_readers_refuse_a_generation_changed_during_read(tmp_path, monkeypatch, kind):
    path = tmp_path / "global.yml"
    path.write_text("sync: {}\n", encoding="utf-8")
    original_stat = private_files.os.fstat
    calls = 0

    def changed(descriptor):
        nonlocal calls
        info = original_stat(descriptor)
        calls += 1
        if calls == 1:
            return info
        return SimpleNamespace(
            st_size=info.st_size, st_mtime_ns=info.st_mtime_ns + 1, st_ctime_ns=info.st_ctime_ns
        )

    filesystem = SimpleNamespace(**vars(os))
    filesystem.fstat = changed
    monkeypatch.setattr(private_files, "os", filesystem)
    assert_unreadable(kind, read_configuration(kind, path))
    assert calls == 2


@pytest.mark.skipif(os.name == "nt", reason="POSIX FIFO semantics")
def test_fifo_global_configuration_reads_return_without_waiting_for_writer(tmp_path):
    path = tmp_path / "global.yml"
    os.mkfifo(path, 0o600)
    source = """
import json, sys
from mutaui.services.sync_configuration import (
    compute_global_config_fingerprint, load_effective_sync_configuration,
    load_effective_forward_configuration,
)
path = sys.argv[1]
print(json.dumps({
    'fingerprint': compute_global_config_fingerprint(path),
    'sync_valid': load_effective_sync_configuration(path, []).valid,
    'forward_valid': load_effective_forward_configuration(path, []).valid,
}))
"""
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    result = subprocess.run(
        [sys.executable, "-c", source, str(path)],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    )
    assert json.loads(result.stdout) == {
        "fingerprint": ["unreadable", False],
        "sync_valid": False,
        "forward_valid": False,
    }
    assert stat.S_ISFIFO(path.lstat().st_mode)


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_unreadable_config_cannot_authorize_create_or_reserve_a_plan(tmp_path, monkeypatch, kind):
    (tmp_path / ".mutagen.yml").mkdir()
    monkeypatch.setattr(configuration.Path, "home", classmethod(lambda _class: tmp_path))
    planner = ActionPlanner(now=lambda: 1.0)
    client = MutagenClient(sys.executable, action_planner=planner)
    monkeypatch.setattr(
        client,
        "command",
        lambda *_args, **_kwargs: pytest.fail("unreadable config must not reach the CLI"),
    )
    with pytest.raises(MutagenError, match="unreadable or unsafe"):
        client.prepare_create_plan(kind, ["alpha", "beta"])
    assert not planner.audit


def test_config_becoming_unreadable_after_consent_blocks_cli_and_releases_plan(
    tmp_path, monkeypatch
):
    path = tmp_path / ".mutagen.yml"
    path.write_text("sync: {}\n", encoding="utf-8")
    monkeypatch.setattr(configuration.Path, "home", classmethod(lambda _class: tmp_path))
    planner = ActionPlanner(now=lambda: 1.0)
    client = MutagenClient(sys.executable, action_planner=planner)
    options = [str(tmp_path / "alpha"), str(tmp_path / "beta")]
    request = client.preflight_create_request("sync", options)
    plan = client.consent_action_plan(planner.prepare(request), consent=True)
    path.unlink()
    path.mkdir()
    monkeypatch.setattr(
        client,
        "command",
        lambda *_args, **_kwargs: pytest.fail("unreadable config must not reach the CLI"),
    )
    with pytest.raises(MutagenError, match="unreadable or unsafe"):
        client.execute("sync", "create", options=options, operator_consent=True, action_plan=plan)
    assert planner.audit[-1].decision == "cancelled"
    retry = planner.prepare(request)
    planner.cancel(retry.plan_id)
