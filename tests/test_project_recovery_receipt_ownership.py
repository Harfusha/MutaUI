"""Synthetic project lock/receipt ownership; never starts Mutagen or runs project hooks."""

import ast
import asyncio
import hashlib
import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from mutaui.adapters.private_files import read_private_bytes
from mutaui.projects import project_execution as pe

PROJECT_ID = "proj_" + "a" * 43


def interrupted(tmp_path):
    source = tmp_path / "synthetic.yml"
    source.write_text("sync: {}\n", encoding="utf-8")
    try:
        with pe.ProjectExecutionLease(source, source.read_bytes(), None, "start") as lease:
            lease.command(("project", "start", "--project-file", str(source)))
            # Synthetic receipt effect only; no native command or hook is run.
            pe.project_lock_path(lease.snapshot).write_text(PROJECT_ID, encoding="ascii")
            raise RuntimeError("synthetic lost reply")
    except RuntimeError as error:
        assert str(error) == "synthetic lost reply"
    (receipt,) = pe.pending_project_executions(source)
    raw = receipt.read_bytes()
    return source, receipt, raw, ((str(receipt), hashlib.sha256(raw).hexdigest()),)


def changed(receipt, raw, **values):
    value = json.loads(raw)
    value.update(values)
    receipt.write_text(json.dumps(value), encoding="utf-8")


def expect_error(error_type, action):
    try:
        action()
    except error_type:
        return
    raise AssertionError("expected recovery to fail closed")


def test_exact_current_review_and_direct_api(tmp_path):
    source, receipt, raw, expected = interrupted(tmp_path)
    assert pe.pending_project_receipts(source) == ((receipt, raw),)
    assert pe.recover_project_execution(source, consent=True, expected_receipts=expected) == 1
    assert not receipt.exists()
    assert pe.read_project_identifier(source) == PROJECT_ID
    direct = tmp_path / 'direct'
    direct.mkdir()
    source, receipt, _, _ = interrupted(direct)
    assert pe.recover_project_execution(source, consent=True) == 1
    assert not receipt.exists()


def test_stale_extra_foreign_and_invalid_receipts_fail_before_reconciliation(tmp_path):
    for case in ("changed", "extra", "foreign", "invalid"):
        directory = tmp_path / case
        directory.mkdir()
        source, receipt, raw, expected = interrupted(directory)
        original = pe.project_lock_path(source).read_bytes()
        if case == "changed":
            changed(receipt, raw, phase="published")
        elif case == "extra":
            token = "b" * 32
            extra = source.with_name(f".mutaui-project-action-{token}.json")
            changed(extra, raw, snapshot_name=f".mutaui-approved-{token}.yml")
        elif case == "foreign":
            changed(receipt, raw, source_path=str(directory / "foreign.yml"))
        else:
            changed(receipt, raw, schema_version=False)
        before = receipt.read_bytes()
        error_type = pe.ProjectExecutionError if case == "invalid" else pe.ProjectRecoveryChanged
        expect_error(error_type, lambda: pe.recover_project_execution(source, consent=True, expected_receipts=expected))
        assert pe.project_lock_path(source).read_bytes() == original
        assert receipt.read_bytes() == before
        if case == "extra":
            assert extra.exists()


def test_worker_rechecks_after_native_lock_and_preserves_receipts(tmp_path):
    source, receipt, raw, expected = interrupted(tmp_path)
    original = pe.project_lock_path(source).read_bytes()
    native_lock = pe._native_lock

    @contextmanager
    def changed_at_lock(path, **kwargs):
        with native_lock(path, **kwargs) as descriptor:
            if path == pe.project_lock_path(source):
                changed(receipt, raw, phase="published")
            yield descriptor

    with patch.object(pe, "_native_lock", changed_at_lock):
        expect_error(pe.ProjectRecoveryChanged, lambda: pe.recover_project_execution(
            source, consent=True, expected_receipts=expected
        ))
    assert pe.project_lock_path(source).read_bytes() == original
    assert json.loads(receipt.read_bytes())["phase"] == "published"

    # Review the current receipt, then replace it during snapshot-lock admission.
    current = receipt.read_bytes()
    fresh_expected = ((str(receipt), hashlib.sha256(current).hexdigest()),)

    @contextmanager
    def changed_at_snapshot(path, **kwargs):
        with native_lock(path, **kwargs) as descriptor:
            if path != pe.project_lock_path(source):
                changed(receipt, current, phase="interrupted")
            yield descriptor

    with patch.object(pe, "_native_lock", changed_at_snapshot):
        expect_error(pe.ProjectExecutionError, lambda: pe.recover_project_execution(
            source, consent=True, expected_receipts=fresh_expected
        ))
    assert pe.project_lock_path(source).read_bytes() == original
    assert json.loads(receipt.read_bytes())["phase"] == "interrupted"


def test_replaced_after_identity_write_is_not_cleaned_up_and_missing_lock_not_recreated(tmp_path):
    source, receipt, raw, expected = interrupted(tmp_path)
    write_locked = pe._write_locked

    def change_after_write(descriptor, identifier):
        write_locked(descriptor, identifier)
        changed(receipt, raw, phase="published")

    with patch.object(pe, "_write_locked", change_after_write):
        expect_error(pe.ProjectExecutionError, lambda: pe.recover_project_execution(
            source, consent=True, expected_receipts=expected
        ))
    assert json.loads(receipt.read_bytes())["phase"] == "published"
    new_raw = receipt.read_bytes()
    new_expected = ((str(receipt), hashlib.sha256(new_raw).hexdigest()),)
    original_lock = pe.project_lock_path(source)
    original_lock.unlink()
    expect_error(OSError, lambda: pe.recover_project_execution(
        source, consent=True, expected_receipts=new_expected
    ))
    assert not original_lock.exists()
    assert receipt.read_bytes() == new_raw


def actual_mcp_tool(source, change_at_worker):
    """Execute the actual registered MCP function body without a server or daemon."""
    source_file = Path(__file__).resolve().parents[1] / "src/mutaui/mcp_server.py"
    tree = ast.parse(source_file.read_text(encoding="utf-8"))
    function = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "recover_project_action"
    )
    function.decorator_list = []
    module = ast.Module(body=[function], type_ignores=[])
    project = SimpleNamespace(id="synthetic-ID", path=str(source), name="Synthetic fixture")
    calls = []

    async def to_thread(fn, *args, **kwargs):
        calls.append((fn.__name__, kwargs))
        if fn.__name__ == "recover_project_execution":
            change_at_worker()
        return fn(*args, **kwargs)

    scope = {
        "Context": object, "Any": Any, "Path": Path, "json": json, "hashlib": hashlib,
        "settings_path": lambda: source.parent / "settings.json",
        "load_project_references": lambda path: SimpleNamespace(valid=True, references=[project]),
        "pending_project_executions": pe.pending_project_executions,
        "pending_project_receipts": getattr(pe, "pending_project_receipts", None),
        "recover_project_execution": pe.recover_project_execution,
        "ProjectExecutionError": pe.ProjectExecutionError,
        "ProjectRecoveryChanged": getattr(pe, "ProjectRecoveryChanged", pe.ProjectExecutionError),
        "read_private_bytes": read_private_bytes,
        "ClientCapabilities": lambda **kwargs: kwargs, "ElicitationCapability": object,
        "_RecoveryConsent": object, "asyncio": SimpleNamespace(to_thread=to_thread),
    }
    exec(compile(ast.fix_missing_locations(module), str(source_file), "exec"), scope)
    return scope["recover_project_action"], calls


def test_mcp_passes_reviewed_receipt_identity_at_worker_boundary(tmp_path):
    source, receipt, raw, expected = interrupted(tmp_path)
    tool, calls = actual_mcp_tool(source, lambda: changed(receipt, raw, phase="published"))

    class Consent:
        session = SimpleNamespace(check_client_capability=lambda required: True)

        async def elicit(self, prompt, schema):
            assert receipt.name in prompt and "RECOVER PROJECT synthetic-ID" in prompt
            return SimpleNamespace(action="accept", data=SimpleNamespace(
                approve=True, typed_confirmation="RECOVER PROJECT synthetic-ID"
            ))

    result = asyncio.run(tool("synthetic-ID", Consent()))
    assert result["status"] == "stale"
    assert receipt.exists()
    assert json.loads(receipt.read_bytes())["phase"] == "published"
    assert calls[-1] == ("recover_project_execution", {"consent": True, "expected_receipts": expected})
    assert pe.read_project_identifier(source) == PROJECT_ID
