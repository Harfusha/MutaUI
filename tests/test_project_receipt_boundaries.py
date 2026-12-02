"""Project restart inventory rejects ambiguous evidence before taking a native lease."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.projects import project_execution


@pytest.mark.parametrize("operation", ["command", "publish"])
def test_project_lease_cannot_mutate_or_publish_before_it_is_held(tmp_path, operation):
    source = tmp_path / "mutagen.yml"
    original = b"sync: {}\n"
    source.write_bytes(original)
    lease = project_execution.ProjectExecutionLease(source, original, None, "start")
    with pytest.raises(project_execution.ProjectExecutionError, match="bound|not held"):
        if operation == "command":
            lease.command(("project", "start", "--project-file", str(source)))
        else:
            lease.publish()
    assert list(tmp_path.iterdir()) == [source]
    assert source.read_bytes() == original


def test_held_project_lease_rejects_command_for_another_source_before_marking_execution(tmp_path):
    source = tmp_path / "mutagen.yml"
    original = b"sync: {}\n"
    source.write_bytes(original)
    with project_execution.ProjectExecutionLease(source, original, None, "start") as lease:
        receipt = lease.receipt.read_bytes()
        with pytest.raises(project_execution.ProjectExecutionError, match="bound"):
            lease.command(("project", "start", "--project-file", str(tmp_path / "other.yml")))
        assert lease.receipt.read_bytes() == receipt
        assert json.loads(receipt)["phase"] == "prepared"
    assert not lease.snapshot.exists() and not lease.receipt.exists()
    assert source.read_bytes() == original


@pytest.mark.parametrize("linked", ["snapshot", "lock", "receipt"])
def test_project_cleanup_preserves_every_artifact_when_one_is_marked_as_linked(
    tmp_path, monkeypatch, linked
):
    snapshot, receipt = tmp_path / "approved.yml", tmp_path / "receipt.json"
    paths = {
        "snapshot": snapshot,
        "lock": project_execution.project_lock_path(snapshot),
        "receipt": receipt,
    }
    for name, path in paths.items():
        path.write_bytes(name.encode())
    real_check = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == paths[linked] or real_check(path))
    with pytest.raises(project_execution.ProjectExecutionError, match="symbolic links"):
        project_execution._cleanup(snapshot, receipt)
    assert {name: path.read_bytes() for name, path in paths.items()} == {
        name: name.encode() for name in paths
    }


def test_project_recovery_inventory_bounds_work_without_deleting_excess_evidence(tmp_path):
    source = tmp_path / "mutagen.yml"
    original = b"sync: {}\n"
    source.write_bytes(original)
    record = json.dumps(
        {"schema_version": 1, "source_path": str(tmp_path / "unrelated.yml")}
    ).encode()
    for index in range(1001):
        (tmp_path / f".mutaui-project-action-{index:032x}.json").write_bytes(record)
    with pytest.raises(project_execution.ProjectExecutionError, match="Too many interrupted"):
        project_execution.pending_project_executions(source)
    receipts = list(tmp_path.glob(".mutaui-project-action-*.json"))
    assert len(receipts) == 1001 and all(path.read_bytes() == record for path in receipts)
    assert source.read_bytes() == original
    assert not project_execution.project_lock_path(source).exists()


@pytest.mark.parametrize("version", [True, False, None, 1.0, "1", 2])
def test_project_receipt_schema_is_an_exact_supported_integer(tmp_path, version):
    path = tmp_path / "mutagen.yml"
    receipt = tmp_path / (".mutaui-project-action-" + "a" * 32 + ".json")
    original = json.dumps({"schema_version": version, "source_path": str(path)}).encode()
    receipt.write_bytes(original)
    with pytest.raises(project_execution.ProjectExecutionError, match="receipt is invalid"):
        project_execution.pending_project_executions(path)
    assert receipt.read_bytes() == original
    assert not project_execution.project_lock_path(path).exists()


@pytest.mark.parametrize("source", [None, 42, ["mutagen.yml"]])
def test_project_receipt_requires_a_string_source_before_matching_a_project(tmp_path, source):
    path = tmp_path / "mutagen.yml"
    receipt = tmp_path / (".mutaui-project-action-" + "a" * 32 + ".json")
    original = json.dumps({"schema_version": 1, "source_path": source}).encode()
    receipt.write_bytes(original)
    with pytest.raises(project_execution.ProjectExecutionError, match="receipt is invalid"):
        project_execution.pending_project_executions(path)
    assert receipt.read_bytes() == original


def test_deeply_nested_project_receipt_is_a_recoverable_validation_error(tmp_path):
    path = tmp_path / "mutagen.yml"
    receipt = tmp_path / (".mutaui-project-action-" + "a" * 32 + ".json")
    original = b"[" * 3500 + b"]" * 3500
    receipt.write_bytes(original)
    with pytest.raises(project_execution.ProjectExecutionError, match="receipt is invalid"):
        project_execution.pending_project_executions(path)
    assert receipt.read_bytes() == original


def test_unrelated_project_receipt_does_not_lock_out_another_source(tmp_path):
    selected, other = tmp_path / "selected.yml", tmp_path / "other.yml"
    receipt = tmp_path / (".mutaui-project-action-" + "a" * 32 + ".json")
    receipt.write_text(
        json.dumps({"schema_version": 1, "source_path": str(other)}), encoding="utf-8"
    )
    before = receipt.read_bytes()
    assert project_execution.pending_project_executions(selected) == ()
    assert project_execution.pending_project_executions(other) == (receipt,)
    assert receipt.read_bytes() == before


def test_project_receipt_removed_before_private_open_does_not_become_false_evidence(
    tmp_path, monkeypatch
):
    path = tmp_path / "mutagen.yml"
    receipt = tmp_path / (".mutaui-project-action-" + "a" * 32 + ".json")
    receipt.write_text(json.dumps({"schema_version": 1, "source_path": str(path)}))
    actual = project_execution.read_private_bytes

    def removed(candidate, **kwargs):
        candidate.unlink()
        return actual(candidate, **kwargs)

    monkeypatch.setattr(project_execution, "read_private_bytes", removed)
    assert project_execution.pending_project_executions(path) == ()


def test_native_project_lease_rejects_reparse_metadata_and_releases_descriptor_and_mutex(
    tmp_path, monkeypatch
):
    lock_path = tmp_path / "mutagen.yml.lock"
    lock_path.write_bytes(b"retained lock bytes")
    descriptors = []

    def reparse_metadata(descriptor):
        actual = os.fstat(descriptor)
        descriptors.append(descriptor)
        return SimpleNamespace(
            st_mode=actual.st_mode,
            st_nlink=actual.st_nlink,
            st_file_attributes=0x400,
        )

    # This tests the portable metadata policy, not Windows reparse opening semantics.
    monkeypatch.setattr(
        project_execution, "os", SimpleNamespace(**{**vars(os), "fstat": reparse_metadata})
    )
    with (
        pytest.raises(project_execution.ProjectExecutionError, match="regular, unlinked"),
        project_execution._native_lock(lock_path),
    ):
        pytest.fail("a reparse lock must not be yielded")
    assert lock_path.read_bytes() == b"retained lock bytes"
    assert len(descriptors) == 1
    with pytest.raises(OSError):
        os.fstat(descriptors[0])
    assert not project_execution._path_mutex(lock_path).locked()


def test_linked_project_lock_metadata_is_rejected_without_leaking_path_mutex(tmp_path, monkeypatch):
    lock_path = tmp_path / "mutagen.yml.lock"
    lock_path.write_bytes(b"retained")
    actual = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == lock_path or actual(path))
    with (
        pytest.raises(project_execution.ProjectExecutionError, match="symbolic link"),
        project_execution._native_lock(lock_path),
    ):
        pytest.fail("a linked lock must not be yielded")
    assert lock_path.read_bytes() == b"retained"
    assert not project_execution._path_mutex(lock_path).locked()
