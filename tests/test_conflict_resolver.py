import errno
import hashlib
import json
import os
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.domain.models import Endpoint, SessionIdentity, SessionSnapshot
from mutaui.services import conflict_resolver
from mutaui.services.action_planner import ActionPlanner
from mutaui.services.conflict_inspector import ConflictRecord
from mutaui.services.conflict_resolver import (
    ConflictResolutionError,
    ManualFlushOutcome,
    apply_manual_resolution,
    manual_resolution_fingerprint,
    prepare_manual_resolution,
)


@pytest.fixture(autouse=True)
def enable_platform_independent_resolver_unit_tests(monkeypatch, request):
    production_gate_tests = {
        "test_manual_resolution_gate_matches_safe_platform_support",
        "test_manual_resolution_production_gate_keeps_writes_disabled",
    }
    if request.node.name not in production_gate_tests:
        monkeypatch.setattr(conflict_resolver, "MANUAL_RESOLUTION_ENABLED", True)


def test_manual_resolution_gate_matches_safe_platform_support():
    assert (conflict_resolver.sys.platform in {"linux", "win32"}) == conflict_resolver.MANUAL_RESOLUTION_ENABLED


def _observer(identifier, alpha, beta, *, stale=None):
    return SessionSnapshot(
        identity=SessionIdentity("sync", identifier, identifier),
        native_config={},
        alpha_or_source=alpha,
        beta_or_destination=beta,
        state="watching",
        conflicts=(),
        problems=(),
        counters={},
        measured_at=datetime.now(UTC),
        stale_reason=stale,
    )


def _local_endpoint(path):
    return Endpoint("local", str(path), path=str(path))


def test_observer_check_accepts_disjoint_local_sessions(tmp_path):
    alpha, beta, backup, other = (tmp_path / name for name in ("alpha", "beta", "backup", "other"))
    for path in (alpha, beta, backup, other):
        path.mkdir()
    first, second = alpha / "file", beta / "file"
    first.write_bytes(b"a")
    second.write_bytes(b"b")
    sessions = [
        _observer("selected", _local_endpoint(alpha), _local_endpoint(beta)),
        _observer("other", _local_endpoint(other), _local_endpoint(other)),
    ]
    conflict_resolver.ensure_conflict_observer_isolation(
        sessions, "selected", first, second, backup, alpha, beta
    )


@pytest.mark.parametrize("missing_side", ["alpha", "beta"])
def test_observer_check_allows_one_quarantined_conflict_name(tmp_path, missing_side):
    alpha, beta, backup = (tmp_path / name for name in ("alpha", "beta", "backup"))
    for path in (alpha, beta, backup):
        path.mkdir()
    first, second = alpha / "file", beta / "file"
    first.write_bytes(b"a")
    second.write_bytes(b"b")
    if missing_side == "alpha":
        first.unlink()
    else:
        second.unlink()
    sessions = [_observer("selected", _local_endpoint(alpha), _local_endpoint(beta))]

    conflict_resolver.ensure_conflict_observer_isolation(
        sessions,
        "selected",
        first,
        second,
        backup,
        alpha,
        beta,
        allow_missing_files=True,
    )
    with pytest.raises(ConflictResolutionError):
        conflict_resolver.ensure_conflict_observer_isolation(
            sessions, "selected", first, second, backup, alpha, beta
        )


@pytest.mark.parametrize("overlap", ["alpha", "beta", "backup", "inside_backup"])
def test_observer_check_rejects_overlapping_session(tmp_path, overlap):
    alpha, beta, backup = (tmp_path / name for name in ("alpha", "beta", "backup"))
    for path in (alpha, beta, backup):
        path.mkdir()
    first, second = alpha / "file", beta / "file"
    first.write_bytes(b"a")
    second.write_bytes(b"b")
    nested = backup / "nested"
    nested.mkdir()
    other_root = {"alpha": alpha, "beta": beta, "backup": backup, "inside_backup": nested}[overlap]
    sessions = [
        _observer("selected", _local_endpoint(alpha), _local_endpoint(beta)),
        _observer("other", _local_endpoint(other_root), _local_endpoint(other_root)),
    ]
    with pytest.raises(ConflictResolutionError, match="another session"):
        conflict_resolver.ensure_conflict_observer_isolation(
            sessions, "selected", first, second, backup, alpha, beta
        )


def test_observer_check_rejects_hardlinked_file_endpoint(tmp_path):
    alpha, beta, backup, other = (tmp_path / name for name in ("alpha", "beta", "backup", "other"))
    for path in (alpha, beta, backup, other):
        path.mkdir()
    first, second = alpha / "file", beta / "file"
    first.write_bytes(b"a")
    second.write_bytes(b"b")
    alias = other / "alias"
    os.link(first, alias)
    sessions = [
        _observer("selected", _local_endpoint(alpha), _local_endpoint(beta)),
        _observer("other", _local_endpoint(alias), _local_endpoint(other)),
    ]
    with pytest.raises(ConflictResolutionError, match="another session"):
        conflict_resolver.ensure_conflict_observer_isolation(
            sessions, "selected", first, second, backup, alpha, beta
        )


def test_observer_check_rejects_file_outside_selected_endpoint(tmp_path):
    alpha, beta, backup, outside = (
        tmp_path / name for name in ("alpha", "beta", "backup", "outside")
    )
    for path in (alpha, beta, backup, outside):
        path.mkdir()
    first, second = outside / "file", beta / "file"
    first.write_bytes(b"a")
    second.write_bytes(b"b")
    sessions = [_observer("selected", _local_endpoint(alpha), _local_endpoint(beta))]
    with pytest.raises(ConflictResolutionError, match="selected session"):
        conflict_resolver.ensure_conflict_observer_isolation(
            sessions, "selected", first, second, backup, alpha, beta
        )


@pytest.mark.parametrize(
    "condition", ["stale", "remote", "missing", "duplicate", "absent", "selected_changed"]
)
def test_observer_check_refuses_unknown_scope(tmp_path, condition):
    alpha, beta, backup, other = (tmp_path / name for name in ("alpha", "beta", "backup", "other"))
    for path in (alpha, beta, backup, other):
        path.mkdir()
    first, second = alpha / "file", beta / "file"
    first.write_bytes(b"a")
    second.write_bytes(b"b")
    selected = _observer(
        "selected",
        _local_endpoint(other if condition == "selected_changed" else alpha),
        _local_endpoint(beta),
    )
    endpoint = (
        Endpoint("ssh", "remote", host="remote", path="/data")
        if condition == "remote"
        else None
        if condition == "missing"
        else _local_endpoint(other)
    )
    extra = _observer(
        "selected" if condition == "duplicate" else "other",
        endpoint,
        _local_endpoint(other),
        stale="stale" if condition == "stale" else None,
    )
    sessions = [extra] if condition == "absent" else [selected, extra]
    with pytest.raises(ConflictResolutionError):
        conflict_resolver.ensure_conflict_observer_isolation(
            sessions, "selected", first, second, backup, alpha, beta
        )


@pytest.mark.parametrize("side", ["source", "target"])
@pytest.mark.parametrize("name", ["", ".", "..", "nested/file", "bad\0name"])
def test_posix_no_replace_rejects_unsafe_path_components(name, side):
    source, target = (name, "target") if side == "source" else ("source", name)
    with pytest.raises(ConflictResolutionError, match="single safe path component"):
        conflict_resolver._posix_rename_no_replace(-1, source, -1, target)


def test_posix_no_replace_refuses_unsupported_platform(monkeypatch):
    monkeypatch.setattr(conflict_resolver.sys, "platform", "unsupported")
    with pytest.raises(OSError) as exc:
        conflict_resolver._posix_rename_no_replace(-1, "source", -1, "target")
    assert exc.value.errno == errno.ENOTSUP


def test_posix_inspection_refuses_missing_nofollow_support(tmp_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.delattr(conflict_resolver.os, "O_NOFOLLOW", raising=False)
        with pytest.raises(ConflictResolutionError, match="inspection is unsupported"):
            conflict_resolver._file_evidence_posix(tmp_path / "file")


def test_posix_directory_chain_refuses_missing_native_flags(tmp_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.delattr(conflict_resolver.os, "O_NOFOLLOW", raising=False)
        with pytest.raises(ConflictResolutionError, match="inspection is unsupported"):
            conflict_resolver._open_posix_directory_chain(tmp_path)


def test_posix_directory_chain_pins_each_component_and_closes_on_failure(tmp_path, monkeypatch):
    calls = []

    def open_directory(path, _flags, *, dir_fd=None):
        calls.append((path, dir_fd))
        return len(calls) + 10

    with monkeypatch.context() as patch:
        patch.setattr(conflict_resolver.os, "O_NOFOLLOW", 1, raising=False)
        patch.setattr(conflict_resolver.os, "O_DIRECTORY", 2, raising=False)
        patch.setattr(conflict_resolver.os, "open", open_directory)
        patch.setattr(
            conflict_resolver.os,
            "fstat",
            lambda descriptor: SimpleNamespace(st_dev=7, st_ino=descriptor),
        )

        root = Path(tmp_path.anchor)
        descriptors, identities = conflict_resolver._open_posix_directory_chain(
            root / "alpha" / "beta"
        )

        assert descriptors == [11, 12, 13]
        assert identities == ((7, 11), (7, 12), (7, 13))
        assert calls == [(str(root), None), ("alpha", 11), ("beta", 12)]


def test_posix_directory_chain_closes_open_handles_after_component_failure(tmp_path, monkeypatch):
    closed = []

    def open_directory(_path, _flags, *, dir_fd=None):
        if dir_fd is not None:
            raise OSError("component changed")
        return 41

    with monkeypatch.context() as patch:
        patch.setattr(conflict_resolver.os, "O_NOFOLLOW", 1, raising=False)
        patch.setattr(conflict_resolver.os, "O_DIRECTORY", 2, raising=False)
        patch.setattr(conflict_resolver.os, "open", open_directory)
        patch.setattr(conflict_resolver.os, "close", closed.append)

        with pytest.raises(OSError, match="component changed"):
            conflict_resolver._open_posix_directory_chain(tmp_path / "child")

        assert closed == [41]


def test_directory_identities_uses_and_closes_posix_chain(tmp_path, monkeypatch):
    closed = []
    identities = ((7, 41),)
    with monkeypatch.context() as patch:
        patch.setattr(conflict_resolver.os, "name", "posix")
        patch.setattr(
            conflict_resolver,
            "_open_posix_directory_chain",
            lambda _path: ([41], identities),
        )
        patch.setattr(conflict_resolver.os, "close", closed.append)

        assert conflict_resolver._directory_identities(tmp_path) == identities
        assert closed == [41]


def test_posix_no_replace_selects_macos_exclusive_rename(monkeypatch):
    import ctypes

    calls = []

    def rename(*args):
        calls.append(args)
        return 0

    with monkeypatch.context() as patch:
        patch.setattr(conflict_resolver.sys, "platform", "darwin")
        patch.setattr(
            ctypes, "CDLL", lambda *_args, **_kwargs: SimpleNamespace(renameatx_np=rename)
        )
        conflict_resolver._posix_rename_no_replace(11, "source", 22, "target")

    assert calls == [(11, b"source", 22, b"target", 4)]


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_posix_no_replace_refuses_missing_native_api(monkeypatch, platform):
    import ctypes

    with monkeypatch.context() as patch:
        patch.setattr(conflict_resolver.sys, "platform", platform)
        patch.setattr(ctypes, "CDLL", lambda *_args, **_kwargs: SimpleNamespace())
        with pytest.raises(OSError) as exc:
            conflict_resolver._posix_rename_no_replace(0, "source", 0, "target")

    assert exc.value.errno == errno.ENOTSUP


@pytest.mark.skipif(os.name == "nt", reason="POSIX no-replace rename semantics")
def test_posix_rename_no_replace_preserves_occupied_destination(tmp_path):
    source, occupied, vacant = tmp_path / "source", tmp_path / "occupied", tmp_path / "vacant"
    source.write_bytes(b"source")
    occupied.write_bytes(b"existing")
    directory = os.open(tmp_path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        with pytest.raises(OSError) as exc:
            conflict_resolver._posix_rename_no_replace(directory, "source", directory, "occupied")
        assert exc.value.errno == errno.EEXIST
        assert source.read_bytes() == b"source"
        assert occupied.read_bytes() == b"existing"
        conflict_resolver._posix_rename_no_replace(directory, "source", directory, "vacant")
    finally:
        os.close(directory)
    assert not source.exists()
    assert vacant.read_bytes() == b"source"
    assert occupied.read_bytes() == b"existing"


@pytest.mark.skipif(os.name == "nt", reason="POSIX no-replace rename semantics")
def test_posix_quarantine_preserves_concurrent_process_writes(tmp_path):
    import subprocess
    import sys

    target, held, replacement = tmp_path / "target", tmp_path / "held", tmp_path / "replacement"
    target.write_bytes(b"old-data")
    replacement.write_bytes(b"new-data")
    child = """
import os, sys
fd = os.open(sys.argv[1], os.O_WRONLY)
print('ready', flush=True)
sys.stdin.readline()
os.write(fd, b'EDIT')
os.fsync(fd)
os.close(fd)
with open(sys.argv[1], 'xb') as stream:
    stream.write(b'concurrent-entry')
"""
    process = subprocess.Popen(
        [sys.executable, "-c", child, str(target)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    directory = os.open(tmp_path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "ready"
        conflict_resolver._posix_rename_no_replace(directory, "target", directory, "held")
        _, error = process.communicate(input="continue\n", timeout=10)
        assert process.returncode == 0, error
        with pytest.raises(OSError) as exc:
            conflict_resolver._posix_rename_no_replace(
                directory, "replacement", directory, "target"
            )
        assert exc.value.errno == errno.EEXIST
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        os.close(directory)
    assert held.read_bytes() == b"EDITdata"
    assert target.read_bytes() == b"concurrent-entry"
    assert replacement.read_bytes() == b"new-data"


@pytest.mark.skipif(os.name == "nt", reason="POSIX no-replace rename semantics")
def test_posix_quarantine_must_recheck_source_identity(tmp_path):
    target, rival, held = tmp_path / "target", tmp_path / "rival", tmp_path / "held"
    target.write_bytes(b"inspected")
    rival.write_bytes(b"concurrent")
    directory = os.open(tmp_path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    original = os.open(target, os.O_RDONLY)
    try:
        os.replace(rival, target)
        conflict_resolver._posix_rename_no_replace(directory, "target", directory, "held")
        inspected_identity = (os.fstat(original).st_dev, os.fstat(original).st_ino)
        moved_identity = (held.stat().st_dev, held.stat().st_ino)
        assert inspected_identity != moved_identity
        assert os.read(original, 100) == b"inspected"
        assert held.read_bytes() == b"concurrent"
    finally:
        os.close(original)
        os.close(directory)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux descriptor-bound recovery")
@pytest.mark.parametrize("occupied", [False, True])
def test_linux_recovery_never_overwrites_new_target(tmp_path, occupied):
    original, target = tmp_path / "original", tmp_path / "target"
    original.write_bytes(b"old")
    if occupied:
        target.write_bytes(b"newer")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    descriptor = os.open(original, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        if occupied:
            with pytest.raises(ConflictResolutionError, match="Recovery"):
                conflict_resolver._linux_restore_quarantined(
                    directory, "original", descriptor, directory, "target"
                )
        else:
            conflict_resolver._linux_restore_quarantined(
                directory, "original", descriptor, directory, "target"
            )
    finally:
        os.close(descriptor)
        os.close(directory)
    assert target.read_bytes() == (b"newer" if occupied else b"old")
    assert original.read_bytes() == b"old"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux descriptor-bound recovery")
def test_linux_recovery_uses_open_original_if_quarantine_swapped(tmp_path, monkeypatch):
    original, target, saved = (tmp_path / name for name in ("original", "target", "saved"))
    original.write_bytes(b"old")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    descriptor = os.open(original, os.O_RDONLY | os.O_NOFOLLOW)
    link = conflict_resolver._linux_link_open_file

    def swap_then_link(descriptor, target_dir, destination):
        original.rename(saved)
        original.write_bytes(b"rival")
        link(descriptor, target_dir, destination)

    monkeypatch.setattr(conflict_resolver, "_linux_link_open_file", swap_then_link)
    try:
        conflict_resolver._linux_restore_quarantined(
            directory, "original", descriptor, directory, "target"
        )
    finally:
        os.close(descriptor)
        os.close(directory)
    assert saved.read_bytes() == b"old"
    assert target.read_bytes() == b"old"
    assert original.read_bytes() == b"rival"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux descriptor-bound recovery")
def test_linux_recovery_refuses_concurrent_target_creation(tmp_path, monkeypatch):
    import subprocess

    original, target = tmp_path / "original", tmp_path / "target"
    original.write_bytes(b"old")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    descriptor = os.open(original, os.O_RDONLY | os.O_NOFOLLOW)
    link = conflict_resolver._linux_link_open_file

    def create_target_then_link(original_fd, target_dir, destination):
        process = subprocess.run(
            [
                sys.executable,
                "-c",
                "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(b'rival')",
                str(target),
            ],
            capture_output=True,
            timeout=10,
            check=False,
        )
        assert process.returncode == 0, process.stderr
        link(original_fd, target_dir, destination)

    monkeypatch.setattr(conflict_resolver, "_linux_link_open_file", create_target_then_link)
    try:
        with pytest.raises(ConflictResolutionError, match="Recovery"):
            conflict_resolver._linux_restore_quarantined(
                directory, "original", descriptor, directory, "target"
            )
    finally:
        os.close(descriptor)
        os.close(directory)
    assert original.read_bytes() == b"old"
    assert target.read_bytes() == b"rival"


def test_linux_recovery_refuses_missing_linkat(monkeypatch):
    import ctypes

    with monkeypatch.context() as patch:
        patch.setattr(conflict_resolver.sys, "platform", "linux")
        patch.setattr(ctypes, "CDLL", lambda *_args, **_kwargs: SimpleNamespace())
        with pytest.raises(OSError) as exc:
            conflict_resolver._linux_link_open_file(12, 13, "target")

    assert exc.value.errno == errno.ENOTSUP


@pytest.mark.skipif(os.name == "nt", reason="POSIX no-replace quarantine semantics")
@pytest.mark.parametrize("race", ["none", "competing", "source_swapped", "replacement_swapped"])
def test_posix_quarantine_install_preserves_races(tmp_path, monkeypatch, race):
    import subprocess
    import sys

    target, replacement, quarantine = (tmp_path / name for name in ("target", "new", "original"))
    target.write_bytes(b"old")
    replacement.write_bytes(b"chosen")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original = os.open(target, os.O_RDONLY)
    proposed = os.open(replacement, os.O_RDONLY)
    rename = conflict_resolver._posix_rename_no_replace

    def create_rival_after_quarantine(source_dir, source, dest_dir, dest):
        if race == "source_swapped" and source == target.name:
            target.rename(tmp_path / "held-original")
            target.write_bytes(b"rival")
        if race == "replacement_swapped" and source == replacement.name:
            replacement.rename(tmp_path / "held-proposal")
            replacement.write_bytes(b"rival")
        rename(source_dir, source, dest_dir, dest)
        if race == "competing" and dest == quarantine.name:
            child = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(b'rival')",
                    str(target),
                ],
                capture_output=True,
                timeout=15,
                check=False,
            )
            assert child.returncode == 0, child.stderr

    monkeypatch.setattr(
        conflict_resolver, "_posix_rename_no_replace", create_rival_after_quarantine
    )
    try:
        if race == "none":
            conflict_resolver._posix_quarantine_install(
                directory,
                target.name,
                original,
                directory,
                quarantine.name,
                replacement.name,
                proposed,
            )
        else:
            with pytest.raises(ConflictResolutionError, match="recovery"):
                conflict_resolver._posix_quarantine_install(
                    directory,
                    target.name,
                    original,
                    directory,
                    quarantine.name,
                    replacement.name,
                    proposed,
                )
    finally:
        os.close(original)
        os.close(proposed)
        os.close(directory)

    if race == "source_swapped":
        assert not target.exists()
        assert (tmp_path / "held-original").read_bytes() == b"old"
        assert quarantine.read_bytes() == b"rival"
    elif race == "replacement_swapped":
        assert quarantine.read_bytes() == b"old"
        assert target.read_bytes() == b"rival"
        assert (tmp_path / "held-proposal").read_bytes() == b"chosen"
    else:
        assert quarantine.read_bytes() == b"old"
        assert target.read_bytes() == (b"rival" if race == "competing" else b"chosen")
    assert replacement.exists() == (race in {"competing", "source_swapped"})
    if race in {"competing", "source_swapped"}:
        assert replacement.read_bytes() == b"chosen"


@pytest.mark.skipif(os.name == "nt", reason="POSIX concurrent open writer")
@pytest.mark.parametrize("restore_mtime", [False, True])
def test_posix_quarantine_detects_writer_after_original_moves(tmp_path, monkeypatch, restore_mtime):
    import select
    import subprocess
    import sys

    target, proposal, quarantine = (tmp_path / name for name in ("target", "new", "original"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"chosen")
    child = """
import os, sys
fd = os.open(sys.argv[1], os.O_WRONLY)
before = os.fstat(fd)
print('ready', flush=True)
sys.stdin.readline()
os.write(fd, b'new' if sys.argv[2] == 'restore' else b'newer edit')
os.fsync(fd)
if sys.argv[2] == 'restore':
    os.utime(fd, ns=(before.st_atime_ns, before.st_mtime_ns))
os.close(fd)
"""
    process = subprocess.Popen(
        [sys.executable, "-c", child, str(target), "restore" if restore_mtime else "normal"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original = os.open(target, os.O_RDONLY)
    proposed = os.open(proposal, os.O_RDONLY)
    rename = conflict_resolver._posix_rename_no_replace

    def finish_writer_after_quarantine(source_dir, source, dest_dir, dest):
        rename(source_dir, source, dest_dir, dest)
        if dest == quarantine.name:
            _, error = process.communicate(input="continue\n", timeout=10)
            assert process.returncode == 0, error

    monkeypatch.setattr(
        conflict_resolver, "_posix_rename_no_replace", finish_writer_after_quarantine
    )
    try:
        assert process.stdout is not None
        assert select.select([process.stdout], [], [], 10)[0]
        assert process.stdout.readline().strip() == "ready"
        with pytest.raises(ConflictResolutionError, match="recovery"):
            conflict_resolver._posix_quarantine_install(
                directory, "target", original, directory, "original", "new", proposed
            )
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        os.close(original)
        os.close(proposed)
        os.close(directory)
    assert not target.exists()
    assert quarantine.read_bytes() == (b"new" if restore_mtime else b"newer edit")
    assert proposal.read_bytes() == b"chosen"


@pytest.mark.skipif(os.name == "nt", reason="POSIX no-replace quarantine semantics")
def test_posix_quarantine_rejects_bad_replacement_name_before_moving_original(tmp_path):
    target = tmp_path / "target"
    target.write_bytes(b"old")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original = os.open(target, os.O_RDONLY)
    try:
        with pytest.raises(ConflictResolutionError, match="single safe path component"):
            conflict_resolver._posix_quarantine_install(
                directory, "target", original, directory, "original", "../bad", original
            )
    finally:
        os.close(original)
        os.close(directory)
    assert target.read_bytes() == b"old"
    assert not (tmp_path / "original").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX no-replace quarantine semantics")
def test_posix_quarantine_rejects_closed_proposal_before_moving_original(tmp_path):
    target = tmp_path / "target"
    target.write_bytes(b"old")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original = os.open(target, os.O_RDONLY)
    closed = os.dup(original)
    os.close(closed)
    try:
        with pytest.raises(ConflictResolutionError, match="before moving"):
            conflict_resolver._posix_quarantine_install(
                directory, "target", original, directory, "original", "new", closed
            )
    finally:
        os.close(original)
        os.close(directory)
    assert target.read_bytes() == b"old"
    assert not (tmp_path / "original").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX no-replace quarantine semantics")
def test_posix_quarantine_rejects_hardlinked_original_before_moving(tmp_path):
    target, proposal = tmp_path / "target", tmp_path / "new"
    target.write_bytes(b"old")
    proposal.write_bytes(b"chosen")
    os.link(target, tmp_path / "alias")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original = os.open(target, os.O_RDONLY)
    proposed = os.open(proposal, os.O_RDONLY)
    try:
        with pytest.raises(ConflictResolutionError, match="before moving"):
            conflict_resolver._posix_quarantine_install(
                directory, "target", original, directory, "original", "new", proposed
            )
    finally:
        os.close(original)
        os.close(proposed)
        os.close(directory)
    assert target.read_bytes() == b"old"
    assert (tmp_path / "alias").read_bytes() == b"old"
    assert not (tmp_path / "original").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission semantics")
def test_posix_quarantine_refuses_permission_change_before_moving_original(tmp_path):
    target, proposal = tmp_path / "target", tmp_path / "new"
    target.write_bytes(b"old")
    proposal.write_bytes(b"chosen")
    target.chmod(0o600)
    proposal.chmod(0o644)
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original = os.open(target, os.O_RDONLY)
    proposed = os.open(proposal, os.O_RDONLY)
    try:
        with pytest.raises(ConflictResolutionError, match="before moving"):
            conflict_resolver._posix_quarantine_install(
                directory, "target", original, directory, "original", "new", proposed
            )
    finally:
        os.close(original)
        os.close(proposed)
        os.close(directory)
    assert target.read_bytes() == b"old"
    assert target.stat().st_mode & 0o777 == 0o600
    assert not (tmp_path / "original").exists()


@pytest.mark.skipif(not hasattr(os, "setxattr"), reason="Extended attributes unavailable")
def test_posix_quarantine_refuses_lost_extended_attributes_before_moving(tmp_path):
    target, proposal = tmp_path / "target", tmp_path / "new"
    target.write_bytes(b"old")
    proposal.write_bytes(b"chosen")
    os.setxattr(target, "user.mutaui-test", b"private")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original = os.open(target, os.O_RDONLY)
    proposed = os.open(proposal, os.O_RDONLY)
    try:
        with pytest.raises(ConflictResolutionError, match="before moving"):
            conflict_resolver._posix_quarantine_install(
                directory, "target", original, directory, "original", "new", proposed
            )
    finally:
        os.close(original)
        os.close(proposed)
        os.close(directory)
    assert target.read_bytes() == b"old"
    assert os.getxattr(target, "user.mutaui-test") == b"private"
    assert not (tmp_path / "original").exists()


@pytest.mark.skipif(not hasattr(os, "setxattr"), reason="Extended attributes unavailable")
def test_posix_quarantine_preserves_matching_extended_attributes(tmp_path):
    target, proposal = tmp_path / "target", tmp_path / "new"
    target.write_bytes(b"old")
    proposal.write_bytes(b"chosen")
    os.setxattr(target, "user.mutaui-test", b"private")
    os.setxattr(proposal, "user.mutaui-test", b"private")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original = os.open(target, os.O_RDONLY)
    proposed = os.open(proposal, os.O_RDONLY)
    try:
        conflict_resolver._posix_quarantine_install(
            directory, "target", original, directory, "original", "new", proposed
        )
    finally:
        os.close(original)
        os.close(proposed)
        os.close(directory)
    assert target.read_bytes() == b"chosen"
    assert os.getxattr(target, "user.mutaui-test") == b"private"
    assert os.getxattr(tmp_path / "original", "user.mutaui-test") == b"private"


@pytest.mark.skipif(not hasattr(os, "setxattr"), reason="Extended attributes unavailable")
def test_posix_quarantine_detects_attribute_change_during_preflight(tmp_path, monkeypatch):
    target, proposal = tmp_path / "target", tmp_path / "new"
    target.write_bytes(b"old")
    proposal.write_bytes(b"chosen")
    os.setxattr(target, "user.mutaui-test", b"before")
    os.setxattr(proposal, "user.mutaui-test", b"before")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original = os.open(target, os.O_RDONLY)
    proposed = os.open(proposal, os.O_RDONLY)
    read_attributes = conflict_resolver._posix_extended_attributes

    def update_after_read(descriptor):
        attributes = read_attributes(descriptor)
        if descriptor == original:
            os.setxattr(target, "user.mutaui-test", b"newer")
        return attributes

    monkeypatch.setattr(conflict_resolver, "_posix_extended_attributes", update_after_read)
    try:
        with pytest.raises(ConflictResolutionError, match="before moving"):
            conflict_resolver._posix_quarantine_install(
                directory, "target", original, directory, "original", "new", proposed
            )
    finally:
        os.close(original)
        os.close(proposed)
        os.close(directory)
    assert target.read_bytes() == b"old"
    assert os.getxattr(target, "user.mutaui-test") == b"newer"
    assert not (tmp_path / "original").exists()


def test_posix_xattrs_refuses_missing_linux_api(monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(conflict_resolver.sys, "platform", "linux")
        patch.delattr(conflict_resolver.os, "listxattr", raising=False)
        with pytest.raises(ConflictResolutionError, match="inspection is unavailable"):
            conflict_resolver._posix_extended_attributes(-1)


def test_darwin_xattrs_reads_named_values_from_open_file(monkeypatch):
    import ctypes

    calls = []

    class NativeCall:
        def __init__(self, listing):
            self.listing = listing

        def __call__(self, descriptor, *args):
            calls.append((self.listing, descriptor, args[-1]))
            if self.listing:
                buffer, size = args[0], args[1]
                data = b"user.example\0"
            else:
                assert args[0] == b"user.example"
                buffer, size = args[1], args[2]
                data = b"value"
            if buffer is None:
                return len(data)
            assert size == len(data)
            ctypes.memmove(buffer, data, len(data))
            return len(data)

    native = SimpleNamespace(flistxattr=NativeCall(True), fgetxattr=NativeCall(False))
    with monkeypatch.context() as patch:
        patch.setattr(conflict_resolver.sys, "platform", "darwin")
        patch.setattr(ctypes, "CDLL", lambda *_args, **_kwargs: native)
        attributes = conflict_resolver._posix_extended_attributes(23)

    assert attributes == {b"user.example": b"value"}
    assert all(descriptor == 23 and options == 0 for _, descriptor, options in calls)
    assert len(calls) == 6


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink quarantine semantics")
@pytest.mark.parametrize("side", ["original", "proposal"])
def test_posix_quarantine_refuses_symlink_before_moving_original(tmp_path, side):
    target, proposal = tmp_path / "target", tmp_path / "new"
    target.write_bytes(b"old")
    proposal.write_bytes(b"chosen")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    original = os.open(target, os.O_RDONLY)
    proposed = os.open(proposal, os.O_RDONLY)
    chosen = target if side == "original" else proposal
    held = tmp_path / "held"
    chosen.rename(held)
    chosen.symlink_to(held.name)
    try:
        with pytest.raises(ConflictResolutionError, match="before moving"):
            conflict_resolver._posix_quarantine_install(
                directory, "target", original, directory, "original", "new", proposed
            )
    finally:
        os.close(original)
        os.close(proposed)
        os.close(directory)
    assert held.read_bytes() == (b"old" if side == "original" else b"chosen")
    assert chosen.is_symlink()
    assert not (tmp_path / "original").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink race")
def test_posix_conflict_inspection_refuses_symlink_swapped_at_open(tmp_path, monkeypatch):
    root = tmp_path / "sync"
    root.mkdir()
    target, held, outside = root / "target", root / "held", tmp_path / "outside"
    target.write_bytes(b"inspected")
    outside.write_bytes(b"outside-secret")
    path_open, os_open = Path.open, os.open

    def swapped(operation):
        os.replace(target, held)
        target.symlink_to(outside)
        try:
            return operation()
        finally:
            target.unlink()
            os.replace(held, target)

    def racing_path_open(path, *args, **kwargs):
        if path == target:
            return swapped(lambda: path_open(path, *args, **kwargs))
        return path_open(path, *args, **kwargs)

    def racing_os_open(path, flags, *args, **kwargs):
        if os.fspath(path) in (str(target), target.name) and (
            os.fspath(path) == str(target) or kwargs.get("dir_fd") is not None
        ):
            return swapped(lambda: os_open(path, flags, *args, **kwargs))
        return os_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(Path, "open", racing_path_open)
    monkeypatch.setattr(os, "open", racing_os_open)
    with pytest.raises(ConflictResolutionError):
        conflict_resolver._file_evidence(str(root), "target")
    monkeypatch.undo()
    assert target.read_bytes() == b"inspected"
    assert outside.read_bytes() == b"outside-secret"


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory symlink race")
def test_posix_conflict_inspection_refuses_parent_swapped_at_open(tmp_path, monkeypatch):
    root = tmp_path / "sync"
    parent, held, outside = root / "nested", root / "held", tmp_path / "outside"
    parent.mkdir(parents=True)
    outside.mkdir()
    (parent / "target").write_bytes(b"inspected")
    (outside / "target").write_bytes(b"outside-secret")
    original_open = os.open

    def racing_open(path, flags, *args, **kwargs):
        if os.fspath(path) == "nested" and kwargs.get("dir_fd") is not None:
            os.replace(parent, held)
            parent.symlink_to(outside, target_is_directory=True)
            try:
                return original_open(path, flags, *args, **kwargs)
            finally:
                parent.unlink()
                os.replace(held, parent)
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", racing_open)
    with pytest.raises(ConflictResolutionError):
        conflict_resolver._file_evidence(str(root), "nested/target")
    monkeypatch.undo()
    assert (parent / "target").read_bytes() == b"inspected"
    assert (outside / "target").read_bytes() == b"outside-secret"


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory rename race")
def test_posix_conflict_inspection_refuses_parent_moved_during_read(tmp_path, monkeypatch):
    root = tmp_path / "sync"
    parent, moved = root / "nested", tmp_path / "moved"
    parent.mkdir(parents=True)
    target = parent / "target"
    target.write_bytes(b"inspected")
    inode = target.stat().st_ino
    original_read = os.read
    moved_once = False

    def move_parent_during_read(descriptor, size):
        nonlocal moved_once
        chunk = original_read(descriptor, size)
        if chunk and not moved_once and os.fstat(descriptor).st_ino == inode:
            moved_once = True
            os.replace(parent, moved)
            parent.mkdir()
            target.write_bytes(b"replacement")
        return chunk

    monkeypatch.setattr(os, "read", move_parent_during_read)
    try:
        with pytest.raises(ConflictResolutionError):
            conflict_resolver._file_evidence(str(root), "nested/target")
        assert moved_once
    finally:
        monkeypatch.undo()
        if moved_once:
            target.unlink()
            parent.rmdir()
            os.replace(moved, parent)
    assert target.read_bytes() == b"inspected"


@pytest.mark.skipif(os.name != "nt", reason="Windows inspection race")
def test_windows_conflict_inspection_refuses_file_swapped_at_open(tmp_path, monkeypatch):
    root = tmp_path / "sync"
    root.mkdir()
    target, held, outside = root / "target", root / "held", tmp_path / "outside"
    target.write_bytes(b"inspected")
    outside.write_bytes(b"outside-secret")
    path_open = Path.open
    native_open = getattr(conflict_resolver, "_open_windows_inspection_fd", None)

    def install_rival():
        os.replace(target, held)
        os.link(outside, target)

    def restore():
        target.unlink()
        os.replace(held, target)

    def racing_path_open(path, *args, **kwargs):
        if path != target:
            return path_open(path, *args, **kwargs)
        install_rival()
        stream = path_open(path, *args, **kwargs)

        class RestoreOnClose:
            def __enter__(self):
                return stream

            def __exit__(self, *_args):
                stream.close()
                restore()

        return RestoreOnClose()

    def racing_native_open(path):
        install_rival()
        try:
            return native_open(path)
        finally:
            restore()

    monkeypatch.setattr(Path, "open", racing_path_open)
    if native_open is not None:
        monkeypatch.setattr(conflict_resolver, "_open_windows_inspection_fd", racing_native_open)
    with pytest.raises(ConflictResolutionError):
        conflict_resolver._file_evidence(str(root), "target")
    monkeypatch.undo()
    assert target.read_bytes() == b"inspected"
    assert outside.read_bytes() == b"outside-secret"


@pytest.mark.skipif(os.name != "nt", reason="Windows handle rename semantics")
def test_windows_handle_rename_defaults_to_no_replace(tmp_path):
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    source, occupied, vacant = tmp_path / "source", tmp_path / "occupied", tmp_path / "vacant"
    source.write_bytes(b"source")
    occupied.write_bytes(b"existing")
    handle = create_file(str(source), 0x10000, 1, None, 3, 0x200000, None)
    assert handle != ctypes.c_void_p(-1).value
    try:
        with pytest.raises(OSError):
            conflict_resolver._windows_rename_file(
                kernel32.SetFileInformationByHandle, handle, occupied
            )
        assert occupied.read_bytes() == b"existing"
        conflict_resolver._windows_rename_file(kernel32.SetFileInformationByHandle, handle, vacant)
    finally:
        close_handle(handle)
    assert not source.exists()
    assert vacant.read_bytes() == b"source"
    assert occupied.read_bytes() == b"existing"


@pytest.mark.skipif(os.name != "nt", reason="Windows handle-bound recovery")
@pytest.mark.parametrize("occupied", [False, True])
def test_windows_recovery_never_overwrites_new_target(tmp_path, occupied):
    import ctypes
    from ctypes import wintypes

    original, target = tmp_path / "original", tmp_path / "target"
    original.write_bytes(b"old")
    if occupied:
        target.write_bytes(b"rival")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateFileW(str(original), 0x80000000 | 0x10000, 1, None, 3, 0x200000, None)
    assert handle != ctypes.c_void_p(-1).value
    try:
        if occupied:
            with pytest.raises(OSError):
                conflict_resolver._windows_link_open_file(handle, target)
        else:
            conflict_resolver._windows_link_open_file(handle, target)
    finally:
        kernel32.CloseHandle(handle)

    assert original.read_bytes() == b"old"
    assert target.read_bytes() == (b"rival" if occupied else b"old")
    assert os.path.samefile(original, target) is (not occupied)


@pytest.mark.skipif(os.name != "nt", reason="Windows handle-bound recovery")
def test_windows_recovery_refuses_concurrent_target_creation(tmp_path):
    import ctypes
    import subprocess
    from ctypes import wintypes

    original, target = tmp_path / "original", tmp_path / "target"
    original.write_bytes(b"old")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateFileW(str(original), 0x80000000 | 0x10000, 1, None, 3, 0x200000, None)
    assert handle != ctypes.c_void_p(-1).value
    try:
        rival = subprocess.run(
            [
                sys.executable,
                "-c",
                "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(b'rival')",
                str(target),
            ],
            capture_output=True,
            timeout=10,
            check=False,
        )
        assert rival.returncode == 0, rival.stderr
        with pytest.raises(OSError):
            conflict_resolver._windows_link_open_file(handle, target)
    finally:
        kernel32.CloseHandle(handle)

    assert original.read_bytes() == b"old"
    assert target.read_bytes() == b"rival"


@pytest.mark.skipif(os.name != "nt", reason="Windows handle-bound recovery")
@pytest.mark.parametrize("name", ["../escape", "file:stream", "nul\0name"])
def test_windows_recovery_rejects_unsafe_target_names(tmp_path, name):
    with pytest.raises(ConflictResolutionError, match="target"):
        conflict_resolver._windows_link_open_file(0, tmp_path / name)


@pytest.mark.skipif(os.name != "nt", reason="Windows handle quarantine semantics")
@pytest.mark.parametrize("compete", [False, True])
def test_windows_quarantine_install_preserves_competing_creation(tmp_path, monkeypatch, compete):
    import ctypes
    import subprocess
    import sys
    from ctypes import wintypes

    target, replacement, quarantine = (tmp_path / name for name in ("target", "new", "original"))
    target.write_bytes(b"old")
    replacement.write_bytes(b"chosen")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.SetFileInformationByHandle.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    original = kernel32.CreateFileW(str(target), 0x80000000 | 0x10000, 1, None, 3, 0x200000, None)
    proposed = kernel32.CreateFileW(
        str(replacement), 0x80000000 | 0x10000, 1, None, 3, 0x200000, None
    )
    invalid = ctypes.c_void_p(-1).value
    assert original != invalid and proposed != invalid
    rename = conflict_resolver._windows_rename_file

    def create_rival_after_quarantine(set_info, handle, destination, **kwargs):
        rename(set_info, handle, destination, **kwargs)
        if compete and destination == quarantine:
            child = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(b'rival')",
                    str(target),
                ],
                capture_output=True,
                timeout=15,
                check=False,
            )
            assert child.returncode == 0, child.stderr

    monkeypatch.setattr(conflict_resolver, "_windows_rename_file", create_rival_after_quarantine)
    try:
        if compete:
            with pytest.raises(ConflictResolutionError, match="Original retained"):
                conflict_resolver._windows_quarantine_install(
                    kernel32.SetFileInformationByHandle, original, proposed, target, quarantine
                )
        else:
            conflict_resolver._windows_quarantine_install(
                kernel32.SetFileInformationByHandle, original, proposed, target, quarantine
            )
    finally:
        kernel32.CloseHandle(original)
        kernel32.CloseHandle(proposed)

    assert quarantine.read_bytes() == b"old"
    assert target.read_bytes() == (b"rival" if compete else b"chosen")
    if compete:
        assert replacement.read_bytes() == b"chosen"
    else:
        assert not replacement.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows handle quarantine semantics")
def test_windows_quarantine_rejects_invalid_handle_before_moving_original(tmp_path):
    import ctypes
    from ctypes import wintypes

    target, quarantine = tmp_path / "target", tmp_path / "original"
    target.write_bytes(b"old")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.SetFileInformationByHandle.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    original = kernel32.CreateFileW(str(target), 0x80000000 | 0x10000, 1, None, 3, 0x200000, None)
    assert original != ctypes.c_void_p(-1).value
    try:
        with pytest.raises(ConflictResolutionError, match="before moving"):
            conflict_resolver._windows_quarantine_install(
                kernel32.SetFileInformationByHandle, original, 0, target, quarantine
            )
        with pytest.raises(ConflictResolutionError, match="before moving"):
            conflict_resolver._windows_quarantine_install(
                kernel32.SetFileInformationByHandle, original, original, target, quarantine
            )
    finally:
        kernel32.CloseHandle(original)
    assert target.read_bytes() == b"old"
    assert not quarantine.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows security descriptor semantics")
def test_windows_quarantine_refuses_different_security_before_move(tmp_path):
    import ctypes
    import subprocess
    from ctypes import wintypes

    target, replacement, quarantine = (tmp_path / name for name in ("target", "new", "original"))
    target.write_bytes(b"old")
    replacement.write_bytes(b"chosen")
    result = subprocess.run(
        [
            str(Path(os.environ["SYSTEMROOT"]) / "System32" / "icacls.exe"),
            str(replacement),
            "/inheritance:d",
        ],
        capture_output=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.SetFileInformationByHandle.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    original = kernel32.CreateFileW(str(target), 0x80000000 | 0x10000, 1, None, 3, 0x200000, None)
    proposed = kernel32.CreateFileW(
        str(replacement), 0x80000000 | 0x10000, 1, None, 3, 0x200000, None
    )
    invalid = ctypes.c_void_p(-1).value
    assert original != invalid and proposed != invalid
    try:
        with pytest.raises(ConflictResolutionError, match="security"):
            conflict_resolver._windows_quarantine_install(
                kernel32.SetFileInformationByHandle, original, proposed, target, quarantine
            )
    finally:
        kernel32.CloseHandle(original)
        kernel32.CloseHandle(proposed)
    assert target.read_bytes() == b"old"
    assert replacement.read_bytes() == b"chosen"
    assert not quarantine.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows security descriptor semantics")
def test_windows_quarantine_refuses_unreadable_security_before_move(tmp_path):
    import ctypes
    from ctypes import wintypes

    target, replacement, quarantine = (tmp_path / name for name in ("target", "new", "original"))
    target.write_bytes(b"old")
    replacement.write_bytes(b"chosen")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    original = kernel32.CreateFileW(str(target), 0x80000000 | 0x10000, 1, None, 3, 0x200000, None)
    proposed = kernel32.CreateFileW(str(replacement), 0x10000, 1, None, 3, 0x200000, None)
    invalid = ctypes.c_void_p(-1).value
    assert original != invalid and proposed != invalid
    try:
        with pytest.raises(ConflictResolutionError, match="security"):
            conflict_resolver._windows_quarantine_install(
                kernel32.SetFileInformationByHandle, original, proposed, target, quarantine
            )
    finally:
        kernel32.CloseHandle(original)
        kernel32.CloseHandle(proposed)
    assert target.read_bytes() == b"old"
    assert replacement.read_bytes() == b"chosen"
    assert not quarantine.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows alternate stream semantics")
@pytest.mark.parametrize("side", ["original", "replacement"])
def test_windows_quarantine_refuses_alternate_stream_before_move(tmp_path, side):
    import ctypes
    from ctypes import wintypes

    target, replacement, quarantine = (tmp_path / name for name in ("target", "new", "original"))
    target.write_bytes(b"old")
    replacement.write_bytes(b"chosen")
    stream_path = str(target if side == "original" else replacement) + ":private"
    with open(stream_path, "wb") as stream:
        stream.write(b"private data")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    original = kernel32.CreateFileW(str(target), 0x80000000 | 0x10000, 1, None, 3, 0x200000, None)
    proposed = kernel32.CreateFileW(
        str(replacement), 0x80000000 | 0x10000, 1, None, 3, 0x200000, None
    )
    invalid = ctypes.c_void_p(-1).value
    assert original != invalid and proposed != invalid
    try:
        with pytest.raises(ConflictResolutionError, match="stream"):
            conflict_resolver._windows_quarantine_install(
                kernel32.SetFileInformationByHandle, original, proposed, target, quarantine
            )
    finally:
        kernel32.CloseHandle(original)
        kernel32.CloseHandle(proposed)
    assert target.read_bytes() == b"old"
    with open(stream_path, "rb") as stream:
        assert stream.read() == b"private data"
    assert replacement.read_bytes() == b"chosen"
    assert not quarantine.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows handle sharing semantics")
def test_windows_exclusive_target_denies_competing_process_posix_replace(tmp_path):
    import ctypes
    import subprocess
    import sys
    from ctypes import wintypes

    target, rival = tmp_path / "target", tmp_path / "rival"
    target.write_bytes(b"old-data")
    rival.write_bytes(b"rival-data")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.CreateFileW(str(target), 0x80000000 | 0x10000, 1, None, 3, 0x200000, None)
    assert handle != ctypes.c_void_p(-1).value
    child = r"""
import ctypes, sys
from ctypes import wintypes
from pathlib import Path
from mutaui.services.conflict_resolver import _windows_rename_file
k = ctypes.WinDLL('kernel32', use_last_error=True)
k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                          wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
k.CreateFileW.restype = wintypes.HANDLE
k.CloseHandle.argtypes = [wintypes.HANDLE]
k.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]
root = Path(sys.argv[1])
h = k.CreateFileW(str(root / 'rival'), 0x10000, 1, None, 3, 0x200000, None)
if h == ctypes.c_void_p(-1).value:
    raise OSError(ctypes.get_last_error(), 'rival open failed')
try:
    try:
        _windows_rename_file(k.SetFileInformationByHandle, h, root / 'target', replace_existing=True)
    except OSError as exc:
        if exc.winerror != 32:
            raise
    else:
        raise AssertionError('competing replacement succeeded')
finally:
    k.CloseHandle(h)
"""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    try:
        result = subprocess.run(
            [sys.executable, "-c", child, str(tmp_path)],
            capture_output=True,
            text=True,
            env=env,
            timeout=15,
            check=False,
        )
        assert result.returncode == 0, result.stderr
    finally:
        kernel32.CloseHandle(handle)
    assert target.read_bytes() == b"old-data"
    assert rival.read_bytes() == b"rival-data"


@pytest.mark.skipif(os.name != "nt", reason="Windows POSIX rename semantics")
def test_windows_posix_replace_keeps_existing_target_handles_valid(tmp_path):
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    target = tmp_path / "target.txt"
    temporary = tmp_path / "temporary.txt"
    target.write_bytes(b"current")
    temporary.write_bytes(b"replacement")
    target_handle = create_file(
        str(target),
        0x80000000 | 0x0080 | 0x00010000,
        0x0001 | 0x0004,
        None,
        3,
        0x00200000,
        None,
    )
    temporary_handle = create_file(str(temporary), 0x00010000, 0x0001, None, 3, 0x00200000, None)
    invalid = ctypes.c_void_p(-1).value
    assert target_handle != invalid and temporary_handle != invalid

    try:
        conflict_resolver._windows_rename_file(
            kernel32.SetFileInformationByHandle, temporary_handle, target, replace_existing=True
        )
    finally:
        close_handle(target_handle)
        close_handle(temporary_handle)
    assert target.read_bytes() == b"replacement"


@pytest.mark.skipif(os.name != "nt", reason="Windows POSIX rename race")
def test_windows_prototype_overwrites_competing_posix_rename(monkeypatch, tmp_path):
    import ctypes
    from ctypes import wintypes

    parent = tmp_path / "sync"
    parent.mkdir()
    target = parent / "file.txt"
    competing = parent / "competing.txt"
    target.write_bytes(b"before")
    competing.write_bytes(b"concurrent edit")
    chain = conflict_resolver._windows_directory_identities(parent)
    original_rename = conflict_resolver._windows_rename_file
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    observed = []

    def competing_rename(set_info, handle, destination, *, replace_existing):
        rival = kernel32.CreateFileW(str(competing), 0x10000, 0x1, None, 3, 0x200000, None)
        assert rival != ctypes.c_void_p(-1).value
        try:
            original_rename(set_info, rival, destination, replace_existing=True)
        finally:
            kernel32.CloseHandle(rival)
        observed.append(destination.read_bytes())
        original_rename(set_info, handle, destination, replace_existing=replace_existing)

    monkeypatch.setattr(conflict_resolver, "_windows_rename_file", competing_rename)
    conflict_resolver._atomic_replace(
        target,
        b"resolver overwrite",
        mode=0o600,
        expected_existing_sha256=hashlib.sha256(b"before").hexdigest(),
        expected_parent_identity=chain[-1],
        expected_parent_chain=chain,
    )
    assert observed == [b"concurrent edit"]
    assert target.read_bytes() == b"resolver overwrite"


def _case(tmp_path):
    alpha_root = tmp_path / "alpha"
    beta_root = tmp_path / "beta"
    backup_parent = tmp_path / "backups"
    alpha_root.mkdir()
    beta_root.mkdir()
    backup_parent.mkdir()
    (alpha_root / "same.txt").write_bytes(b"ALPHA")
    (beta_root / "same.txt").write_bytes(b"BETA!")
    record = ConflictRecord(
        "sync-exact-123", "Project", "same.txt", (), (), native_digest="native-conflict-1"
    )
    digest = manual_resolution_fingerprint(
        record,
        alpha_root=str(alpha_root),
        beta_root=str(beta_root),
        native_digest="native-conflict-1",
    )
    plan = prepare_manual_resolution(
        ActionPlanner(now=lambda: 1.0),
        record,
        alpha_root=str(alpha_root),
        beta_root=str(beta_root),
        winner="alpha",
        backup_parent=backup_parent,
        native_digest="native-conflict-1",
        current_fingerprint=digest,
        typed_confirmation="APPLY sync-exact-123",
    )
    return alpha_root, beta_root, backup_parent, plan


def _record(plan):
    return ConflictRecord(
        plan.session_identifier,
        "Project",
        plan.relative_path,
        (),
        (),
        native_digest=plan.native_digest,
    )


def test_manual_resolution_fingerprint_requires_the_same_native_digest(tmp_path):
    alpha_root, beta_root, _backup_parent, plan = _case(tmp_path)
    record = _record(plan)

    with pytest.raises(ConflictResolutionError, match="current native conflict digest"):
        manual_resolution_fingerprint(
            record,
            alpha_root=str(alpha_root),
            beta_root=str(beta_root),
            native_digest="changed-native-conflict",
        )


def _prepare_again(plan, *, planner=None, **overrides):
    values = {
        "alpha_root": plan.alpha_root,
        "beta_root": plan.beta_root,
        "winner": plan.winner,
        "backup_parent": plan.backup_parent,
        "native_digest": plan.native_digest,
        "current_fingerprint": conflict_resolver._resolution_fingerprint(
            plan.native_digest, plan.alpha, plan.beta
        ),
        "typed_confirmation": plan.typed_confirmation,
    }
    values.update(overrides)
    return prepare_manual_resolution(
        planner or ActionPlanner(now=lambda: 1.0), _record(plan), **values
    )


def test_manual_resolution_production_gate_keeps_writes_disabled(tmp_path, monkeypatch):
    alpha, beta, backups, plan = _case(tmp_path)
    monkeypatch.setattr(conflict_resolver, "MANUAL_RESOLUTION_ENABLED", False)
    audit_path = tmp_path / "audit.jsonl"
    calls = []

    with pytest.raises(ConflictResolutionError, match="read-only"):
        apply_manual_resolution(
            plan,
            consent=True,
            typed_confirmation=plan.typed_confirmation,
            pause_session=lambda session: session == "sync-exact-123",
            pause_for_restore=lambda session: session == "sync-exact-123",
            current_native_digest=lambda *_: calls.append("digest") or "native-conflict-1",
            flush_and_verify=lambda *_: calls.append("flush") or ManualFlushOutcome(True, True),
        )

    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"BETA!"
    assert calls == []
    assert not audit_path.exists()
    assert list(backups.iterdir()) == []


def test_manual_resolution_gate_cannot_be_overridden_by_a_caller():
    with pytest.raises(TypeError, match="feature_enabled"):
        apply_manual_resolution(feature_enabled=True)


def test_one_file_resolution_backups_both_sides_and_verifies_convergence(tmp_path):
    alpha, beta, backups, plan = _case(tmp_path)
    audit = tmp_path / "audit.jsonl"

    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=lambda session: ManualFlushOutcome(
            accepted=session == "sync-exact-123", convergence_verified=True
        ),
    )

    assert receipt.verified
    assert receipt.local_update_applied
    assert receipt.flush_accepted is True
    assert not receipt.recovery_uncertain
    assert plan.planner.audit[-1].decision == "finished"
    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"ALPHA"
    assert (receipt.backup_directory / "alpha.backup").read_bytes() == b"ALPHA"
    assert (receipt.backup_directory / "beta.backup").read_bytes() == b"BETA!"
    manifest = json.loads((receipt.backup_directory / "manifest.json").read_text())
    assert manifest["native_digest"] == "native-conflict-1"
    assert not audit.exists()


def test_accepted_flush_without_convergence_is_reported_separately(tmp_path):
    alpha, beta, _backups, plan = _case(tmp_path)

    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=lambda *_: ManualFlushOutcome(True, False),
    )

    assert receipt.local_update_applied
    assert receipt.flush_accepted is True
    assert not receipt.verified
    assert receipt.rollback_attempted


@pytest.mark.parametrize(
    ("outcome", "accepted"),
    [
        (ManualFlushOutcome(False, False), False),
        (RuntimeError("flush uncertain"), None),
        (None, None),
    ],
)
def test_flush_rejection_and_unknown_acceptance_are_not_conflated(tmp_path, outcome, accepted):
    alpha, beta, _backups, plan = _case(tmp_path)

    def flush_and_verify(_session):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=flush_and_verify,
    )

    assert receipt.local_update_applied
    assert receipt.flush_accepted is accepted
    assert not receipt.verified
    assert receipt.rollback_attempted
    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"BETA!"


def test_flush_claim_cannot_replace_both_endpoint_digest_check(tmp_path):
    alpha, beta, _backups, plan = _case(tmp_path)

    def flush_and_verify(_session):
        alpha.joinpath("same.txt").write_bytes(b"unexpected change")
        return ManualFlushOutcome(True, True)

    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=flush_and_verify,
    )

    assert not receipt.verified
    assert receipt.flush_accepted is True
    assert receipt.recovery_uncertain
    assert alpha.joinpath("same.txt").read_bytes() == b"unexpected change"
    assert beta.joinpath("same.txt").read_bytes() == b"BETA!"


def test_changed_native_conflict_blocks_before_backup_or_file_write(tmp_path):
    alpha, beta, backup_parent, plan = _case(tmp_path)

    with pytest.raises(ConflictResolutionError, match="Native conflict changed"):
        apply_manual_resolution(
            plan,
            consent=True,
            typed_confirmation=plan.typed_confirmation,
            pause_session=lambda session: session == "sync-exact-123",
            pause_for_restore=lambda session: session == "sync-exact-123",
            current_native_digest=lambda *_: "changed",
            flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
        )

    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"BETA!"
    assert not tuple(backup_parent.iterdir())
    assert plan.planner.audit[-1].decision == "cancelled"


def test_changed_file_after_preview_blocks_before_backup_or_file_write(tmp_path):
    alpha, beta, backup_parent, plan = _case(tmp_path)
    (beta / "same.txt").write_bytes(b"CHANGED AFTER PREVIEW")

    with pytest.raises(ConflictResolutionError, match="BETA file changed after preview"):
        apply_manual_resolution(
            plan,
            consent=True,
            typed_confirmation=plan.typed_confirmation,
            pause_session=lambda session: session == "sync-exact-123",
            pause_for_restore=lambda session: session == "sync-exact-123",
            current_native_digest=lambda *_: "native-conflict-1",
            flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
        )

    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"CHANGED AFTER PREVIEW"
    assert not tuple(backup_parent.iterdir())


def test_failed_native_verification_restores_original_losing_copy(tmp_path):
    alpha, beta, _backups, plan = _case(tmp_path)

    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=lambda *_: ManualFlushOutcome(True, False),
    )

    assert not receipt.verified
    assert receipt.rollback_attempted
    assert receipt.recovery_uncertain
    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"BETA!"
    assert (receipt.backup_directory / "alpha.backup").read_bytes() == b"ALPHA"
    assert (receipt.backup_directory / "beta.backup").read_bytes() == b"BETA!"


def test_native_conflict_change_after_backup_retains_backups_without_replacement(tmp_path):
    alpha, beta, _backups, plan = _case(tmp_path)
    digests = iter(("native-conflict-1", "changed-after-backup"))

    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: next(digests),
        flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
    )

    assert not receipt.verified
    assert not receipt.rollback_attempted
    assert not receipt.recovery_uncertain
    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"BETA!"
    assert (receipt.backup_directory / "alpha.backup").read_bytes() == b"ALPHA"
    assert (receipt.backup_directory / "beta.backup").read_bytes() == b"BETA!"


def test_replace_failure_before_commit_keeps_sources_and_both_backups(tmp_path, monkeypatch):
    alpha, beta, _backups, plan = _case(tmp_path)

    def fail_replace(*_args, **_kwargs):
        raise OSError("injected replace failure")

    monkeypatch.setattr(conflict_resolver, "_atomic_replace", fail_replace)
    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
    )

    assert not receipt.verified
    assert not receipt.rollback_attempted
    assert not receipt.recovery_uncertain
    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"BETA!"
    assert (receipt.backup_directory / "alpha.backup").read_bytes() == b"ALPHA"
    assert (receipt.backup_directory / "beta.backup").read_bytes() == b"BETA!"


def test_backup_fsync_failure_reports_partial_backup_without_touching_sources(
    tmp_path, monkeypatch
):
    alpha, beta, backups, plan = _case(tmp_path)
    real_fsync = conflict_resolver.os.fsync
    failed_backups = []

    def fail_first_backup_fsync(descriptor):
        opened = os.fstat(descriptor)
        for backup in backups.glob("*/alpha.backup"):
            metadata = backup.stat()
            if (opened.st_dev, opened.st_ino) == (metadata.st_dev, metadata.st_ino):
                failed_backups.append(backup.name)
                raise OSError(errno.ENOSPC, "injected disk full")
        real_fsync(descriptor)

    monkeypatch.setattr(conflict_resolver.os, "fsync", fail_first_backup_fsync)

    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
    )

    assert failed_backups == ["alpha.backup"]
    assert not receipt.verified
    assert not receipt.rollback_attempted
    assert not receipt.recovery_uncertain
    assert not receipt.audit_complete
    assert "source files were not modified" in receipt.message
    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"BETA!"
    assert receipt.backup_directory is not None
    assert sorted(path.name for path in receipt.backup_directory.iterdir()) == ["alpha.backup", "manifest.json"]
    assert (receipt.backup_directory / "alpha.backup").read_bytes() == b"ALPHA"
    assert receipt.backup_directory.parent == backups


@pytest.mark.parametrize("failure_stage", ["temporary-fsync", "rename"])
def test_atomic_replace_failure_cleans_temporary_file_and_keeps_sources(
    tmp_path, monkeypatch, failure_stage
):
    alpha, beta, _backups, plan = _case(tmp_path)
    real_fsync = conflict_resolver.os.fsync
    fsync_calls = 0

    def fail_temporary_fsync(descriptor):
        nonlocal fsync_calls
        fsync_calls += 1
        if fsync_calls == 5:  # Audit, two copies, and manifest precede the replace temp.
            raise OSError(errno.EIO, "injected temporary fsync failure")
        real_fsync(descriptor)

    def fail_rename(*_args, **_kwargs):
        raise OSError("injected rename failure")

    def fail_windows_operation(*_args, **_kwargs):
        raise OSError("injected Windows replacement failure")

    if os.name == "nt" and failure_stage == "temporary-fsync":
        monkeypatch.setattr(conflict_resolver, "_windows_flush_file", fail_windows_operation)
    elif os.name == "nt":
        monkeypatch.setattr(conflict_resolver, "_windows_rename_file", fail_windows_operation)
    elif failure_stage == "temporary-fsync":
        monkeypatch.setattr(conflict_resolver.os, "fsync", fail_temporary_fsync)
    else:
        monkeypatch.setattr(conflict_resolver.os, "replace", fail_rename)

    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
    )

    assert not receipt.verified
    assert not receipt.rollback_attempted
    assert not receipt.recovery_uncertain
    if failure_stage == "temporary-fsync":
        assert fsync_calls == (0 if os.name == "nt" else 5)
    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"BETA!"
    assert receipt.backup_directory is not None
    assert (receipt.backup_directory / "alpha.backup").read_bytes() == b"ALPHA"
    assert (receipt.backup_directory / "beta.backup").read_bytes() == b"BETA!"
    assert (receipt.backup_directory / "manifest.json").is_file()
    assert not tuple(beta.glob(".mutaui-conflict-*"))


def test_failed_restore_keeps_backups_and_marks_recovery_uncertain(tmp_path, monkeypatch):
    alpha, beta, _backups, plan = _case(tmp_path)
    original_replace = conflict_resolver._atomic_replace
    replace_calls = 0

    def fail_restore_on_second_replace(*args, **kwargs):
        nonlocal replace_calls
        replace_calls += 1
        if replace_calls == 2:
            raise OSError("injected restore failure")
        original_replace(*args, **kwargs)

    monkeypatch.setattr(conflict_resolver, "_atomic_replace", fail_restore_on_second_replace)
    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=lambda *_: ManualFlushOutcome(True, False),
    )

    assert replace_calls == 2
    assert not receipt.verified
    assert receipt.rollback_attempted
    assert receipt.recovery_uncertain
    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"ALPHA"
    assert (receipt.backup_directory / "alpha.backup").read_bytes() == b"ALPHA"
    assert (receipt.backup_directory / "beta.backup").read_bytes() == b"BETA!"


def test_conflict_file_changed_by_another_client_while_pausing(tmp_path):
    alpha, beta, _backups, plan = _case(tmp_path)

    def pause(session):
        assert session == plan.session_identifier
        (beta / "same.txt").write_bytes(b"concurrent")
        return True

    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=pause,
        pause_for_restore=lambda _: pytest.fail("Nothing to restore"),
        current_native_digest=lambda *_: plan.native_digest,
        flush_and_verify=lambda _: pytest.fail("Nothing to flush"),
    )
    assert not receipt.verified
    assert "changed while pausing" in receipt.message
    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"concurrent"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"native_digest": "stale"}, "current native conflict digest"),
        ({"winner": "gamma"}, "Choose exactly ALPHA or BETA"),
        ({"current_fingerprint": "stale"}, "File fingerprint changed"),
    ],
)
def test_prepare_rejects_stale_or_invalid_conflict_choices(tmp_path, overrides, message):
    _alpha, _beta, _backups, plan = _case(tmp_path)

    with pytest.raises(ConflictResolutionError, match=message):
        _prepare_again(plan, **overrides)


def test_prepare_rejects_identical_files_same_file_and_backup_inside_sync_root(tmp_path):
    alpha, beta, _backups, plan = _case(tmp_path)
    (beta / "same.txt").write_bytes((alpha / "same.txt").read_bytes())
    with pytest.raises(ConflictResolutionError, match="identical contents"):
        _prepare_again(plan)

    (beta / "same.txt").write_bytes(b"BETA!")
    with pytest.raises(ConflictResolutionError, match="different local files"):
        _prepare_again(plan, beta_root=str(alpha))
    with pytest.raises(ConflictResolutionError, match="outside both sync roots"):
        _prepare_again(plan, backup_parent=alpha)


def test_prepare_rejects_non_directory_backup_parent(tmp_path):
    _alpha, _beta, _backups, plan = _case(tmp_path)
    backup_file = tmp_path / "backup-file"
    backup_file.write_text("not a directory", encoding="utf-8")

    with pytest.raises(ConflictResolutionError, match="existing regular backup directory"):
        _prepare_again(plan, backup_parent=backup_file)


def test_prepare_rejects_symbolic_link_sync_root(tmp_path, monkeypatch):
    _alpha, _beta, _backups, plan = _case(tmp_path)
    original = Path.is_symlink
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self: self == Path(plan.alpha_root) or original(self),
    )

    with pytest.raises(ConflictResolutionError, match="roots cannot be symbolic links"):
        _prepare_again(plan)


def test_prepare_skips_uncomparable_backup_root_when_commonpath_rejects(monkeypatch, tmp_path):
    _alpha, _beta, _backups, plan = _case(tmp_path)
    original = conflict_resolver.os.path.commonpath

    def reject_backup_comparison(paths):
        if str(plan.backup_parent) in paths:
            raise ValueError("different drives")
        return original(paths)

    monkeypatch.setattr(conflict_resolver.os.path, "commonpath", reject_backup_comparison)

    prepared = _prepare_again(plan)

    assert prepared.action_plan.state == "consented"


def test_prepare_rejects_planner_that_did_not_consent(monkeypatch, tmp_path):
    _alpha, _beta, _backups, plan = _case(tmp_path)
    original_consent = ActionPlanner.consent

    def refuse(self, *args, **kwargs):
        action = original_consent(self, *args, **kwargs)
        return replace(action, state="prepared")

    monkeypatch.setattr(ActionPlanner, "consent", refuse)

    with pytest.raises(ConflictResolutionError, match="did not reach consented state"):
        _prepare_again(plan)


@pytest.mark.parametrize("kind", ["directory", "stale", "late_symlink", "late_change"])
def test_atomic_replace_rechecks_target_before_write(kind, monkeypatch, tmp_path):
    target = tmp_path / "target.txt"
    target.write_bytes(b"before")
    digest = hashlib.sha256(b"before").hexdigest()

    if kind == "directory":
        target.unlink()
        target.mkdir()
    elif kind == "stale":
        monkeypatch.setattr(Path, "read_bytes", lambda _self: b"changed")
        digest = hashlib.sha256(b"before").hexdigest()
    elif kind == "late_symlink":
        original = Path.is_symlink
        seen = 0

        def flip_symlink(self):
            nonlocal seen
            if self == target:
                seen += 1
                return seen > 1
            return original(self)

        monkeypatch.setattr(Path, "is_symlink", flip_symlink)
    elif kind == "late_change":
        reads = 0

        def change_between_reads(self):
            nonlocal reads
            if self == target:
                reads += 1
                return b"before" if reads == 1 else b"changed"
            return Path.read_bytes(self)

        monkeypatch.setattr(Path, "read_bytes", change_between_reads)

    with pytest.raises(ConflictResolutionError):
        conflict_resolver._atomic_replace(
            target, b"after", mode=0o600, expected_existing_sha256=digest
        )

    if kind == "directory":
        assert target.is_dir()
    else:
        with target.open("rb") as stream:
            assert stream.read() == b"before"


def test_atomic_replace_refuses_parent_replaced_after_preflight(tmp_path):
    root = tmp_path / "sync"
    parent = root / "subdir"
    parent.mkdir(parents=True)
    target = parent / "file.txt"
    target.write_bytes(b"before")
    if os.name == "nt":
        chain_identity = conflict_resolver._windows_directory_identities(parent)
        identity = chain_identity[-1]
    else:
        chain_identity = ()
        identity = (parent.stat().st_dev, parent.stat().st_ino)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file.txt").write_bytes(b"before")
    parent.rename(root / "original")
    parent.mkdir()
    (parent / "file.txt").write_bytes(b"before")

    with pytest.raises(ConflictResolutionError, match="directory changed"):
        conflict_resolver._atomic_replace(
            target,
            b"after",
            mode=0o600,
            expected_existing_sha256=hashlib.sha256(b"before").hexdigest(),
            expected_parent_identity=identity,
            expected_parent_chain=chain_identity,
        )
    assert (outside / "file.txt").read_bytes() == b"before"
    assert (parent / "file.txt").read_bytes() == b"before"


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory symlink race")
def test_posix_replace_refuses_symlinked_ancestor_after_preview(tmp_path):
    root = tmp_path / "sync"
    parent = root / "nested"
    parent.mkdir(parents=True)
    target = parent / "file.txt"
    target.write_bytes(b"before")
    evidence = conflict_resolver._file_evidence_posix(target)
    moved = tmp_path / "moved-sync"
    root.rename(moved)
    root.symlink_to(moved, target_is_directory=True)

    with pytest.raises(ConflictResolutionError, match="directory changed"):
        conflict_resolver._atomic_replace(
            target,
            b"after",
            mode=evidence.mode,
            expected_existing_sha256=evidence.sha256,
            expected_parent_identity=(evidence.parent_device, evidence.parent_inode),
            expected_parent_chain=evidence.parent_chain_identities,
        )

    assert (moved / "nested" / "file.txt").read_bytes() == b"before"


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory rename race")
def test_posix_replace_refuses_ancestor_moved_during_write(tmp_path, monkeypatch):
    root = tmp_path / "sync"
    parent = root / "nested"
    parent.mkdir(parents=True)
    target = parent / "file.txt"
    target.write_bytes(b"before")
    evidence = conflict_resolver._file_evidence_posix(target)
    moved = tmp_path / "moved-sync"
    original_fsync = os.fsync

    def move_parent(descriptor):
        original_fsync(descriptor)
        root.rename(moved)
        root.symlink_to(moved, target_is_directory=True)

    monkeypatch.setattr(os, "fsync", move_parent)
    with pytest.raises(ConflictResolutionError, match="directory changed"):
        conflict_resolver._atomic_replace(
            target,
            b"after",
            mode=evidence.mode,
            expected_existing_sha256=evidence.sha256,
            expected_parent_identity=(evidence.parent_device, evidence.parent_inode),
            expected_parent_chain=evidence.parent_chain_identities,
        )

    assert (moved / "nested" / "file.txt").read_bytes() == b"before"
    assert list((moved / "nested").iterdir()) == [moved / "nested" / "file.txt"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_atomic_replace_preserves_exact_mode_under_restrictive_umask(tmp_path):
    parent = tmp_path / "sync"
    parent.mkdir()
    target = parent / "file.txt"
    target.write_bytes(b"before")
    target.chmod(0o664)
    identity = (parent.stat().st_dev, parent.stat().st_ino)
    old_umask = os.umask(0o077)
    try:
        conflict_resolver._atomic_replace(
            target,
            b"after",
            mode=0o664,
            expected_existing_sha256=hashlib.sha256(b"before").hexdigest(),
            expected_parent_identity=identity,
        )
    finally:
        os.umask(old_umask)

    assert target.read_bytes() == b"after"
    assert target.stat().st_mode & 0o777 == 0o664


@pytest.mark.skipif(os.name != "nt", reason="Windows directory-handle race")
def test_windows_atomic_replace_pins_ancestors_during_rename(monkeypatch, tmp_path):
    root = tmp_path / "sync"
    parent = root / "subdir"
    parent.mkdir(parents=True)
    target = parent / "file.txt"
    target.write_bytes(b"before")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file.txt").write_bytes(b"outside")
    chain = conflict_resolver._windows_directory_identities(parent)
    original_rename = conflict_resolver._windows_rename_file
    blocked = []
    blocked_temporary = []

    def race_ancestor_move(set_info, handle, destination, *, replace_existing):
        try:
            root.rename(tmp_path / "moved-sync")
        except OSError:
            blocked.append(True)
        else:
            raise AssertionError("Pinned Windows directory was renamed during replacement.")
        temporary = next(parent.glob(".mutaui-conflict-*"))
        try:
            temporary.rename(parent / "attacker-replacement")
        except OSError:
            blocked_temporary.append(True)
        else:
            raise AssertionError("Open Windows temporary file was renamed during replacement.")
        return original_rename(set_info, handle, destination, replace_existing=replace_existing)

    monkeypatch.setattr(conflict_resolver, "_windows_rename_file", race_ancestor_move)
    conflict_resolver._atomic_replace(
        target,
        b"after",
        mode=0o600,
        expected_existing_sha256=hashlib.sha256(b"before").hexdigest(),
        expected_parent_identity=chain[-1],
        expected_parent_chain=chain,
    )

    assert blocked == [True]
    assert blocked_temporary == [True]
    assert target.read_bytes() == b"after"
    assert not (parent / "attacker-replacement").exists()
    assert (outside / "file.txt").read_bytes() == b"outside"


@pytest.mark.skipif(os.name != "nt", reason="Windows target freshness race")
def test_windows_atomic_replace_rechecks_target_after_temp_is_ready(monkeypatch, tmp_path):
    parent = tmp_path / "sync"
    parent.mkdir()
    target = parent / "file.txt"
    target.write_bytes(b"before")
    chain = conflict_resolver._windows_directory_identities(parent)
    original_flush = conflict_resolver._windows_flush_file

    def change_target_after_temp_flush(flush_file, handle):
        original_flush(flush_file, handle)
        target.write_bytes(b"changed during temp preparation")

    monkeypatch.setattr(conflict_resolver, "_windows_flush_file", change_target_after_temp_flush)
    with pytest.raises(ConflictResolutionError, match="Target changed immediately"):
        conflict_resolver._atomic_replace(
            target,
            b"after",
            mode=0o600,
            expected_existing_sha256=hashlib.sha256(b"before").hexdigest(),
            expected_parent_identity=chain[-1],
            expected_parent_chain=chain,
        )

    assert target.read_bytes() == b"changed during temp preparation"
    assert not tuple(parent.glob(".mutaui-conflict-*"))


@pytest.mark.skipif(os.name != "nt", reason="Windows destination share lock")
def test_windows_atomic_replace_blocks_writers_until_rename(monkeypatch, tmp_path):
    parent = tmp_path / "sync"
    parent.mkdir()
    target = parent / "file.txt"
    target.write_bytes(b"before")
    chain = conflict_resolver._windows_directory_identities(parent)
    original_rename = conflict_resolver._windows_rename_file
    writer_blocked = []

    def race_writer_during_rename(set_info, handle, destination, *, replace_existing):
        try:
            target.write_bytes(b"concurrent user edit")
        except OSError:
            writer_blocked.append(True)
        else:
            writer_blocked.append(False)
        return original_rename(set_info, handle, destination, replace_existing=replace_existing)

    monkeypatch.setattr(conflict_resolver, "_windows_rename_file", race_writer_during_rename)
    conflict_resolver._atomic_replace(
        target,
        b"after",
        mode=0o600,
        expected_existing_sha256=hashlib.sha256(b"before").hexdigest(),
        expected_parent_identity=chain[-1],
        expected_parent_chain=chain,
    )

    assert writer_blocked == [True]
    assert target.read_bytes() == b"after"


@pytest.mark.skipif(os.name != "nt", reason="Windows destination share lock")
def test_windows_atomic_replace_blocks_rename_based_writer_until_rename(monkeypatch, tmp_path):
    parent = tmp_path / "sync"
    parent.mkdir()
    target = parent / "file.txt"
    replacement = parent / "editor-save.txt"
    target.write_bytes(b"before")
    replacement.write_bytes(b"concurrent user edit")
    chain = conflict_resolver._windows_directory_identities(parent)
    original_rename = conflict_resolver._windows_rename_file
    rename_blocked = []

    def race_replacing_writer(set_info, handle, destination, *, replace_existing):
        try:
            replacement.replace(target)
        except OSError:
            rename_blocked.append(True)
        else:
            rename_blocked.append(False)
        return original_rename(set_info, handle, destination, replace_existing=replace_existing)

    monkeypatch.setattr(conflict_resolver, "_windows_rename_file", race_replacing_writer)
    conflict_resolver._atomic_replace(
        target,
        b"after",
        mode=0o600,
        expected_existing_sha256=hashlib.sha256(b"before").hexdigest(),
        expected_parent_identity=chain[-1],
        expected_parent_chain=chain,
    )

    assert rename_blocked == [True]
    assert target.read_bytes() == b"after"


@pytest.mark.skipif(os.name != "nt", reason="Windows destination share lock")
def test_windows_atomic_replace_refuses_target_with_existing_writer(tmp_path):
    parent = tmp_path / "sync"
    parent.mkdir()
    target = parent / "file.txt"
    target.write_bytes(b"before")
    chain = conflict_resolver._windows_directory_identities(parent)

    with target.open("r+b"), pytest.raises(ConflictResolutionError):
        conflict_resolver._atomic_replace(
            target,
            b"after",
            mode=0o600,
            expected_existing_sha256=hashlib.sha256(b"before").hexdigest(),
            expected_parent_identity=chain[-1],
            expected_parent_chain=chain,
        )

    assert target.read_bytes() == b"before"
    assert not tuple(parent.glob(".mutaui-conflict-*"))


def test_prepare_wrong_confirmation_cancels_planner_lease(tmp_path):
    _alpha, _beta, _backups, plan = _case(tmp_path)
    planner = ActionPlanner(now=lambda: 1.0)

    with pytest.raises(ConflictResolutionError, match="confirmation no longer matches"):
        _prepare_again(plan, planner=planner, typed_confirmation="APPLY another-session")

    assert planner.audit[-1].decision == "cancelled"


def test_file_evidence_rejects_missing_nonregular_symlink_oversize_and_race(tmp_path, monkeypatch):
    target = tmp_path / "regular.txt"
    target.write_bytes(b"small")

    monkeypatch.setattr(conflict_resolver, "safe_local_conflict_path", lambda *_args: None)
    with pytest.raises(ConflictResolutionError, match="existing contained local files"):
        conflict_resolver._file_evidence(str(tmp_path), "missing.txt")

    monkeypatch.setattr(conflict_resolver, "safe_local_conflict_path", lambda *_args: tmp_path)
    with pytest.raises(ConflictResolutionError, match="bounded regular files"):
        conflict_resolver._file_evidence(str(tmp_path), "directory")

    monkeypatch.setattr(conflict_resolver, "safe_local_conflict_path", lambda *_args: target)
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == target)
    with pytest.raises(ConflictResolutionError, match="existing contained local files"):
        conflict_resolver._file_evidence(str(tmp_path), "regular.txt")

    monkeypatch.setattr(Path, "is_symlink", lambda _self: False)
    monkeypatch.setattr(conflict_resolver, "MAX_CONFLICT_BYTES", 4)
    with pytest.raises(ConflictResolutionError, match="bounded regular files"):
        conflict_resolver._file_evidence(str(tmp_path), "regular.txt")

    original_lstat = Path.lstat
    calls = 0

    def smaller_initial_stat(path):
        nonlocal calls
        if path == target:
            calls += 1
            actual = original_lstat(path)
            if calls == 1:
                return SimpleNamespace(
                    st_dev=actual.st_dev,
                    st_size=4,
                    st_mtime_ns=actual.st_mtime_ns,
                    st_ino=actual.st_ino,
                    st_mode=actual.st_mode,
                )
        return original_lstat(path)

    target.write_bytes(b"more-than-limit")
    if os.name == "nt":
        monkeypatch.setattr(Path, "lstat", smaller_initial_stat)
    else:
        original_fstat = os.fstat
        target_inode = target.stat().st_ino

        def smaller_initial_fstat(descriptor):
            nonlocal calls
            actual = original_fstat(descriptor)
            if actual.st_ino == target_inode:
                calls += 1
                if calls == 1:
                    return SimpleNamespace(
                        st_dev=actual.st_dev,
                        st_ino=actual.st_ino,
                        st_size=4,
                        st_mtime_ns=actual.st_mtime_ns,
                        st_ctime_ns=actual.st_ctime_ns,
                        st_mode=actual.st_mode,
                    )
            return actual

        monkeypatch.setattr(os, "fstat", smaller_initial_fstat)
    with pytest.raises(ConflictResolutionError, match="exceeds the size limit"):
        conflict_resolver._file_evidence(str(tmp_path), "regular.txt")


def test_file_evidence_rejects_file_changed_during_inspection(tmp_path, monkeypatch):
    target = tmp_path / "same.txt"
    target.write_bytes(b"content")
    original_lstat = Path.lstat
    calls = 0

    def changed_second_stat(path):
        nonlocal calls
        if path == target:
            calls += 1
            actual = original_lstat(path)
            if calls == 2:
                return SimpleNamespace(
                    st_dev=actual.st_dev,
                    st_size=actual.st_size,
                    st_mtime_ns=actual.st_mtime_ns + 1,
                    st_ino=actual.st_ino,
                    st_mode=actual.st_mode,
                )
        return original_lstat(path)

    monkeypatch.setattr(conflict_resolver, "safe_local_conflict_path", lambda *_args: target)
    monkeypatch.setattr(Path, "is_symlink", lambda _self: False)
    if os.name == "nt":
        monkeypatch.setattr(Path, "lstat", changed_second_stat)
    else:
        original_read = os.read
        target_inode = target.stat().st_ino
        original_time = target.stat().st_mtime_ns

        def change_during_read(descriptor, size):
            nonlocal calls
            chunk = original_read(descriptor, size)
            if chunk and not calls and os.fstat(descriptor).st_ino == target_inode:
                calls += 1
                target.write_bytes(b"changed")
                os.utime(target, ns=(original_time, original_time + 1_000_000_000))
            return chunk

        monkeypatch.setattr(os, "read", change_during_read)
    with pytest.raises(ConflictResolutionError, match="changed while it was inspected"):
        conflict_resolver._file_evidence(str(tmp_path), "same.txt")


@pytest.mark.parametrize(
    ("consent", "typed_confirmation", "audit_path", "message"),
    [
        (False, "APPLY sync-exact-123", "audit.jsonl", "consented R3 ActionPlan"),
        (True, "wrong", "audit.jsonl", "Typed confirmation does not match"),
    ],
)
def test_apply_rejects_missing_consent_confirmation_or_audit_target(
    tmp_path, consent, typed_confirmation, audit_path, message
):
    alpha, beta, _backups, plan = _case(tmp_path)

    with pytest.raises(ConflictResolutionError, match=message):
        apply_manual_resolution(
            plan,
            consent=consent,
            typed_confirmation=typed_confirmation,
            pause_session=lambda session: session == "sync-exact-123",
            pause_for_restore=lambda session: session == "sync-exact-123",
            current_native_digest=lambda *_: "native-conflict-1",
            flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
        )

    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"BETA!"


@pytest.mark.parametrize("failure", ["manifest", "pause_error", "pause_unverified"])
def test_failed_preconditions_never_replace_files(tmp_path, monkeypatch, failure):
    alpha, beta, _backups, plan = _case(tmp_path)
    pauses = []

    def pause(session):
        pauses.append(session)
        if failure == "pause_error":
            raise OSError("session unavailable")
        return False

    def fail_sync(_fd):
        raise OSError("manifest not persisted")

    if failure == "manifest":
        monkeypatch.setattr(os, "fsync", fail_sync)
    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=pause,
        pause_for_restore=lambda _: pytest.fail("Nothing to restore"),
        current_native_digest=lambda *_: plan.native_digest,
        flush_and_verify=lambda _: pytest.fail("Nothing to flush"),
    )
    assert pauses == ([] if failure == "manifest" else [plan.session_identifier])
    assert not receipt.verified
    assert not receipt.local_update_applied
    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"BETA!"


def test_alpha_change_after_preview_blocks_before_backup(tmp_path):
    alpha, beta, backups, plan = _case(tmp_path)
    (alpha / "same.txt").write_bytes(b"changed alpha")

    with pytest.raises(ConflictResolutionError, match="ALPHA file changed after preview"):
        apply_manual_resolution(
            plan,
            consent=True,
            typed_confirmation=plan.typed_confirmation,
            pause_session=lambda session: session == "sync-exact-123",
            pause_for_restore=lambda session: session == "sync-exact-123",
            current_native_digest=lambda *_: "native-conflict-1",
            flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
        )

    assert not tuple(backups.iterdir())
    assert (beta / "same.txt").read_bytes() == b"BETA!"


@pytest.mark.parametrize("side", ["alpha", "beta"])
def test_identical_replacement_after_preview_blocks_before_backup(tmp_path, side):
    alpha, beta, backups, plan = _case(tmp_path)
    target = (alpha if side == "alpha" else beta) / "same.txt"
    replacement = target.with_name("replacement.txt")
    replacement.write_bytes(target.read_bytes())
    replacement.replace(target)

    with pytest.raises(ConflictResolutionError, match=f"{side.upper()} file changed after preview"):
        apply_manual_resolution(
            plan,
            consent=True,
            typed_confirmation=plan.typed_confirmation,
            pause_session=lambda session: session == "sync-exact-123",
            pause_for_restore=lambda session: session == "sync-exact-123",
            current_native_digest=lambda *_: "native-conflict-1",
            flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
        )

    assert not tuple(backups.iterdir())
    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"BETA!"


def test_identical_replacement_invalidates_preview_fingerprint(tmp_path):
    alpha, _beta, _backups, plan = _case(tmp_path)
    target = alpha / "same.txt"
    replacement = target.with_name("replacement.txt")
    replacement.write_bytes(target.read_bytes())
    replacement.replace(target)

    with pytest.raises(ConflictResolutionError, match="fingerprint changed"):
        _prepare_again(plan)


def test_replaced_backup_directory_is_refused(tmp_path):
    alpha, beta, backups, plan = _case(tmp_path)
    moved = tmp_path / "previous-backups"
    backups.rename(moved)
    backups.mkdir()

    with pytest.raises(ConflictResolutionError, match="Backup directory changed"):
        apply_manual_resolution(
            plan,
            consent=True,
            typed_confirmation=plan.typed_confirmation,
            pause_session=lambda session: session == "sync-exact-123",
            pause_for_restore=lambda session: session == "sync-exact-123",
            current_native_digest=lambda *_: "native-conflict-1",
            flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
        )

    assert not tuple(backups.iterdir())
    assert not tuple(moved.iterdir())
    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"BETA!"


def test_identical_file_swap_before_backup_is_refused(tmp_path, monkeypatch):
    alpha, beta, _backups, plan = _case(tmp_path)
    original_evidence = conflict_resolver._file_evidence

    def replace_alpha_after_beta_read(root, relative_path, **kwargs):
        evidence = original_evidence(root, relative_path, **kwargs)
        if root == plan.beta_root:
            target = alpha / "same.txt"
            replacement = alpha / "replacement.txt"
            replacement.write_bytes(target.read_bytes())
            replacement.replace(target)
        return evidence

    monkeypatch.setattr(conflict_resolver, "_file_evidence", replace_alpha_after_beta_read)
    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
    )

    assert not receipt.verified
    assert receipt.message == "File changed during backup."
    assert (beta / "same.txt").read_bytes() == b"BETA!"


def test_file_change_during_backup_stops_before_replacement(tmp_path, monkeypatch):
    alpha, beta, _backups, plan = _case(tmp_path)
    original_evidence = conflict_resolver._file_evidence

    def change_alpha_after_beta_read(root, relative_path, **kwargs):
        evidence = original_evidence(root, relative_path, **kwargs)
        if root == plan.beta_root:
            (alpha / "same.txt").write_bytes(b"changed during backup")
        return evidence

    monkeypatch.setattr(conflict_resolver, "_file_evidence", change_alpha_after_beta_read)
    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
    )

    assert not receipt.verified
    assert receipt.message == "File changed during backup."
    assert (alpha / "same.txt").read_bytes() == b"changed during backup"
    assert (beta / "same.txt").read_bytes() == b"BETA!"


def test_losing_side_changed_after_backup_stops_without_replacement(tmp_path, monkeypatch):
    alpha, beta, _backups, plan = _case(tmp_path)
    tmp_path / "audit.jsonl"
    original_read_bytes = Path.read_bytes
    beta_reads = 0

    def change_losing_side(self):
        nonlocal beta_reads
        if self == beta / "same.txt":
            beta_reads += 1
            if beta_reads == 1:
                return b"BETA changed after backup"
        return original_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", change_losing_side)
    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
    )

    assert not receipt.verified
    assert "stopped before replacement" in receipt.message
    assert beta_reads >= 1
    assert original_read_bytes(alpha / "same.txt") == b"ALPHA"
    assert original_read_bytes(beta / "same.txt") == b"BETA!"


def test_convergence_failure_refuses_automatic_restore_after_target_changes(tmp_path, monkeypatch):
    alpha, beta, _backups, plan = _case(tmp_path)
    tmp_path / "audit.jsonl"
    original_atomic_replace = conflict_resolver._atomic_replace

    def corrupt_after_replace(
        target,
        payload,
        *,
        mode,
        expected_existing_sha256,
        expected_parent_identity=None,
        expected_parent_chain=(),
    ):
        original_atomic_replace(
            target,
            payload,
            mode=mode,
            expected_existing_sha256=expected_existing_sha256,
            expected_parent_identity=expected_parent_identity,
            expected_parent_chain=expected_parent_chain,
        )
        target.write_bytes(b"changed immediately after replacement")

    monkeypatch.setattr(conflict_resolver, "_atomic_replace", corrupt_after_replace)
    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
    )

    assert not receipt.verified
    assert receipt.rollback_attempted
    assert receipt.recovery_uncertain
    assert "restore uncertain" in receipt.message
    assert (alpha / "same.txt").read_bytes() == b"ALPHA"
    assert (beta / "same.txt").read_bytes() == b"changed immediately after replacement"


def test_apply_exception_does_not_cancel_action_that_is_not_consented(tmp_path, monkeypatch):
    _alpha, _beta, _backups, plan = _case(tmp_path)
    monkeypatch.setattr(conflict_resolver, "MANUAL_RESOLUTION_ENABLED", False)
    plan = replace(plan, action_plan=replace(plan.action_plan, state="prepared"))

    with pytest.raises(ConflictResolutionError, match="read-only"):
        apply_manual_resolution(
            plan,
            consent=True,
            typed_confirmation=plan.typed_confirmation,
            pause_session=lambda session: session == "sync-exact-123",
            pause_for_restore=lambda session: session == "sync-exact-123",
            current_native_digest=lambda *_: "native-conflict-1",
            flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
        )

    assert plan.action_plan.state == "prepared"


def test_apply_unverified_receipt_does_not_cancel_action_that_is_not_consented(
    monkeypatch, tmp_path
):
    _alpha, _beta, _backups, plan = _case(tmp_path)
    plan = replace(plan, action_plan=replace(plan.action_plan, state="prepared"))
    monkeypatch.setattr(
        conflict_resolver,
        "_apply_manual_resolution",
        lambda *_args, **_kwargs: SimpleNamespace(verified=False),
    )

    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=lambda *_: ManualFlushOutcome(True, True),
    )

    assert not receipt.verified
    assert plan.action_plan.state == "prepared"


def test_beta_winner_updates_only_alpha_and_verifies(tmp_path):
    alpha, beta, _backups, initial = _case(tmp_path)
    plan = _prepare_again(initial, winner="beta")

    receipt = apply_manual_resolution(
        plan,
        consent=True,
        typed_confirmation=plan.typed_confirmation,
        pause_session=lambda session: session == "sync-exact-123",
        pause_for_restore=lambda session: session == "sync-exact-123",
        current_native_digest=lambda *_: "native-conflict-1",
        flush_and_verify=lambda session: ManualFlushOutcome(
            session == "sync-exact-123", session == "sync-exact-123"
        ),
    )

    assert receipt.verified
    assert receipt.resolved_side == alpha / "same.txt"
    assert (alpha / "same.txt").read_bytes() == b"BETA!"
    assert (beta / "same.txt").read_bytes() == b"BETA!"


@pytest.mark.skipif(os.name != "nt", reason="Windows directory handle preflight")
def test_windows_directory_chain_rejects_relative_path():
    with pytest.raises(ConflictResolutionError, match="must be absolute"):
        conflict_resolver._open_windows_directory_chain(Path("relative"))


@pytest.mark.skipif(os.name != "nt", reason="Windows directory identity preflight")
def test_windows_atomic_replace_requires_directory_identity_chain(tmp_path):
    target = tmp_path / "target"
    target.write_bytes(b"before")

    with pytest.raises(ConflictResolutionError, match="identity snapshot is required"):
        conflict_resolver._atomic_replace(
            target,
            b"after",
            mode=target.stat().st_mode,
            expected_existing_sha256=hashlib.sha256(b"before").hexdigest(),
            expected_parent_identity=(1, 2),
        )

    assert target.read_bytes() == b"before"
