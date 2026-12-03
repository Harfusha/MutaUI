"""Project identity, filesystem-interruption, and exact-effect regression tests.

CLI results are deterministic test fixtures, not native daemon acceptance.
"""

import json
import os
from dataclasses import replace
from pathlib import Path

import pytest

import mutaui.projects.native_project as native_module
import mutaui.projects.project_actions as actions_module
import mutaui.projects.project_execution as execution_module
from mutaui.adapters.cli_executor import CommandResult
from mutaui.projects.native_project import (
    ProjectReferenceStore,
    ProjectStoreError,
    load_native_project,
)
from mutaui.projects.project_actions import (
    ProjectActionError,
    execute_project_action,
    plan_project_action,
    prepare_action_plan,
)
from mutaui.projects.project_execution import (
    ProjectExecutionError,
    ProjectExecutionLease,
    pending_project_executions,
    project_lock_path,
    read_project_identifier,
    recover_project_execution,
)
from mutaui.services.action_planner import ActionPlanner
from tests.test_project_actions import (
    PROJECT_ID,
    PROJECT_TEXT,
    FakeExecutor,
    approved_action_arguments,
    running_project,
)


def _project(tmp_path, *, running=False):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    if running:
        running_project(path)
    return path


def _interrupted(path, *, known_id=True):
    with (
        pytest.raises(RuntimeError, match="interrupted"),
        ProjectExecutionLease(path, path.read_bytes(), None, "start") as lease,
    ):
        lease.command(("project", "start", "--project-file", str(path)))
        if known_id:
            project_lock_path(lease.snapshot).write_text(PROJECT_ID, encoding="ascii")
        raise RuntimeError("interrupted")
    return lease


def test_successful_cli_without_project_id_retains_evidence_and_blocks_duplicate_start(tmp_path):
    path = _project(tmp_path)
    plan = plan_project_action(load_native_project(path), "start")

    class LostProjectIdentity(FakeExecutor):
        def run(self, argv, **kwargs):
            result = super().run(argv, **kwargs)
            if tuple(argv[:2]) == ("project", "start") and "--help" not in argv:
                project_lock_path(Path(argv[-1])).write_bytes(b"")
            return result

    executor = LostProjectIdentity()
    receipt = execute_project_action(
        plan,
        executor,
        consent=True,
        shell_consent=True,
        audit_path=tmp_path / "audit.jsonl",
        **approved_action_arguments(plan),
    )
    assert not receipt.verified
    assert "identifier is unavailable" in receipt.postcheck_error
    assert executor.sessions  # The known native effect must not be silently discarded.
    assert len(pending_project_executions(path)) == 1
    with pytest.raises(ProjectActionError, match="interrupted"):
        plan_project_action(load_native_project(path), "start")
    with pytest.raises(ProjectExecutionError, match="outcome is unknown"):
        recover_project_execution(path, consent=True)
    assert len(pending_project_executions(path)) == 1


@pytest.mark.parametrize("payload", [b"\xff\x00", b"proj-truncated", b"--all"])
def test_invalid_native_lock_is_rejected_without_rewriting_or_staging(tmp_path, payload):
    path = _project(tmp_path)
    lock = project_lock_path(path)
    lock.write_bytes(payload)
    with pytest.raises(ProjectExecutionError, match="invalid identifier"):
        plan_project_action(load_native_project(path), "pause")
    assert lock.read_bytes() == payload
    assert not list(tmp_path.glob(".mutaui-*"))


def test_hardlinked_native_lock_never_becomes_a_write_target(tmp_path):
    path = _project(tmp_path)
    unrelated = tmp_path / "unrelated.lock"
    unrelated.write_text(PROJECT_ID, encoding="ascii")
    os.link(unrelated, project_lock_path(path))
    with (
        pytest.raises(ProjectExecutionError, match="regular, unlinked"),
        ProjectExecutionLease(path, path.read_bytes(), PROJECT_ID, "pause"),
    ):
        pytest.fail("must reject the shared lock inode before execution")
    assert unrelated.read_text(encoding="ascii") == PROJECT_ID
    assert not list(tmp_path.glob(".mutaui-*"))


def test_nested_lease_cannot_replace_the_live_transaction_artifacts(tmp_path):
    path = _project(tmp_path)
    with ProjectExecutionLease(path, path.read_bytes(), None, "start") as first:
        original = {item.name: item.read_bytes() for item in tmp_path.glob(".mutaui-*")}
        with (
            pytest.raises(ProjectExecutionError, match="already running"),
            ProjectExecutionLease(path, path.read_bytes(), None, "start"),
        ):
            pytest.fail("competing lease must fail")
        assert {item.name: item.read_bytes() for item in tmp_path.glob(".mutaui-*")} == original
        assert first.snapshot.exists()
    assert not list(tmp_path.glob(".mutaui-*"))


def test_lease_rechecks_pending_recovery_even_when_caller_bypasses_planning(tmp_path):
    path = _project(tmp_path)
    interrupted = _interrupted(path)
    original = interrupted.receipt.read_bytes()
    with (
        pytest.raises(ProjectExecutionError, match="interrupted"),
        ProjectExecutionLease(path, path.read_bytes(), PROJECT_ID, "pause"),
    ):
        pytest.fail("pending recovery must be checked under the native lock")
    assert interrupted.receipt.read_bytes() == original
    assert interrupted.snapshot.exists()
    assert read_project_identifier(path) == PROJECT_ID


def test_project_edit_between_plan_and_lease_is_preserved_without_execution(tmp_path):
    path = _project(tmp_path)
    reviewed = path.read_bytes()
    edited = reviewed.replace(b"./src", b"./edited")
    path.write_bytes(edited)
    with (
        pytest.raises(ProjectExecutionError, match="changed after preview"),
        ProjectExecutionLease(path, reviewed, None, "start"),
    ):
        pytest.fail("stale bytes must not reach execution")
    assert path.read_bytes() == edited
    assert not list(tmp_path.glob(".mutaui-*"))


def test_project_lock_replacement_during_execution_preserves_recovery_evidence(
    tmp_path, monkeypatch
):
    path = _project(tmp_path)
    same_lock = execution_module._same_lock
    with (
        pytest.raises(ProjectExecutionError, match="lock changed"),
        ProjectExecutionLease(path, path.read_bytes(), None, "start") as lease,
    ):
        lease.command(("project", "start", "--project-file", str(path)))
        project_lock_path(lease.snapshot).write_text(PROJECT_ID, encoding="ascii")
        # Inject the OS identity-check result. Actual platform locking is
        # exercised separately by the competing-process test.
        monkeypatch.setattr(
            execution_module,
            "_same_lock",
            lambda candidate, descriptor: (
                candidate != project_lock_path(path) and same_lock(candidate, descriptor)
            ),
        )
        lease.publish()
    assert lease.snapshot.exists()
    assert lease.receipt.exists()
    assert read_project_identifier(path) is None


def test_changed_native_identity_is_not_overwritten_by_publish(tmp_path):
    path = _project(tmp_path, running=True)
    foreign_id = "proj_" + "b" * 43
    with (
        pytest.raises(ProjectExecutionError, match="identity changed during execution"),
        ProjectExecutionLease(path, path.read_bytes(), PROJECT_ID, "pause") as lease,
    ):
        lease.command(("project", "pause", "--project-file", str(path)))
        # Fault injection at the held descriptor models a non-cooperating
        # writer without releasing the process's POSIX record lock.
        descriptor = lease._descriptor
        os.lseek(descriptor, 0, os.SEEK_SET)
        os.write(descriptor, foreign_id.encode("ascii"))
        os.fsync(descriptor)
        lease.publish()
    assert read_project_identifier(path) == foreign_id
    assert lease.receipt.exists()
    assert lease.snapshot.exists()


def test_short_native_identity_write_keeps_the_approved_copy_and_receipt(tmp_path, monkeypatch):
    path = _project(tmp_path)
    write = os.write
    with (
        pytest.raises(ProjectExecutionError, match="write was incomplete"),
        ProjectExecutionLease(path, path.read_bytes(), None, "start") as lease,
    ):
        lease.command(("project", "start", "--project-file", str(path)))
        project_lock_path(lease.snapshot).write_text(PROJECT_ID, encoding="ascii")

        def short_write(descriptor, payload):
            if descriptor == lease._descriptor:
                return 0
            return write(descriptor, payload)

        monkeypatch.setattr(os, "write", short_write)
        lease.publish()
    assert read_project_identifier(path) is None
    assert lease.receipt.exists()
    assert lease.snapshot.read_bytes() == path.read_bytes()
    assert project_lock_path(lease.snapshot).read_text(encoding="ascii") == PROJECT_ID


def test_recovery_refuses_replaced_original_lock_inode(tmp_path):
    path = _project(tmp_path)
    lease = _interrupted(path)
    replacement = tmp_path / "replacement.lock"
    replacement.write_text(PROJECT_ID, encoding="ascii")
    replacement.replace(project_lock_path(path))
    with pytest.raises(ProjectExecutionError, match="lock was replaced"):
        recover_project_execution(path, consent=True)
    assert read_project_identifier(path) == PROJECT_ID
    assert lease.receipt.exists()
    assert lease.snapshot.exists()


def test_recovery_rejects_disappeared_receipt_without_publishing_or_cleaning(tmp_path, monkeypatch):
    path = _project(tmp_path)
    lease = _interrupted(path)
    inventory = execution_module.pending_project_executions

    def remove_after_inventory(source):
        receipts = inventory(source)
        lease.receipt.unlink()
        return receipts

    monkeypatch.setattr(execution_module, "pending_project_executions", remove_after_inventory)
    with pytest.raises(ProjectExecutionError, match="receipt disappeared"):
        recover_project_execution(path, consent=True)
    assert read_project_identifier(path) == PROJECT_ID
    assert lease.snapshot.exists()


def test_forged_project_plan_cannot_omit_hook_consent(tmp_path):
    path = _project(tmp_path)
    reviewed = plan_project_action(load_native_project(path), "start")
    executor = FakeExecutor()
    with pytest.raises(ProjectActionError, match="no longer matches"):
        execute_project_action(
            replace(reviewed, hooks=()),
            executor,
            consent=True,
            shell_consent=False,
            audit_path=tmp_path / "audit.jsonl",
            **approved_action_arguments(replace(reviewed, hooks=())),
        )
    assert all(readonly for _argv, _timeout, readonly in executor.calls)
    assert read_project_identifier(path) is None
    assert not list(tmp_path.glob(".mutaui-approved-*"))
    assert not pending_project_executions(path)


def test_start_on_an_already_running_project_never_creates_another_scope(tmp_path):
    path = _project(tmp_path, running=True)
    plan = plan_project_action(load_native_project(path), "start")
    executor = FakeExecutor()
    with pytest.raises(ProjectActionError, match="already running"):
        execute_project_action(
            plan,
            executor,
            consent=True,
            shell_consent=True,
            audit_path=tmp_path / "audit.jsonl",
            **approved_action_arguments(plan),
        )
    assert all(readonly for _argv, _timeout, readonly in executor.calls)
    assert read_project_identifier(path) == PROJECT_ID


@pytest.mark.parametrize("failure_phase", ["prepared", "completed"])
def test_project_audit_failure_separates_preflight_refusal_from_completed_native_action(
    tmp_path, monkeypatch, failure_phase
):
    path = _project(tmp_path)
    plan = plan_project_action(load_native_project(path), "start")
    planner = ActionPlanner(now=lambda: 1.0)
    action_plan = prepare_action_plan(plan, planner)
    action_plan = planner.consent(
        action_plan.plan_id,
        consent=True,
        current_preflight_fingerprint=plan.project_sha256,
        typed_confirmation=action_plan.typed_confirmation,
    )
    append = actions_module._append_audit

    def fail_audit(path, event):
        if event["phase"] == failure_phase:
            raise OSError("audit disk full")
        append(path, event)

    monkeypatch.setattr(actions_module, "_append_audit", fail_audit)
    executor = FakeExecutor()
    arguments = dict(
        consent=True,
        shell_consent=True,
        audit_path=tmp_path / "audit.jsonl",
        action_planner=planner,
        action_plan=action_plan,
    )
    if failure_phase == "prepared":
        with pytest.raises(ProjectActionError, match="audit could not be recorded"):
            execute_project_action(plan, executor, **arguments)
        assert all(readonly for _argv, _timeout, readonly in executor.calls)
        assert read_project_identifier(path) is None
    else:
        receipt = execute_project_action(plan, executor, **arguments)
        assert not receipt.verified
        assert receipt.action_result.returncode == 0
        assert "audit completion write failed" in receipt.postcheck_error
        assert read_project_identifier(path) == PROJECT_ID
        assert executor.sessions
    # Both outcomes release the ActionPlanner lease for a new reviewed plan.
    assert prepare_action_plan(plan, planner).state == "planned"


@pytest.mark.parametrize("failure", ["wrong_endpoint", "duplicate_id"])
def test_start_postcheck_rejects_wrong_endpoint_or_ambiguous_owned_identity(tmp_path, failure):
    path = _project(tmp_path)
    plan = plan_project_action(load_native_project(path), "start")

    class InvalidResult(FakeExecutor):
        def run(self, argv, **kwargs):
            result = super().run(argv, **kwargs)
            if tuple(argv[:2]) == ("project", "start") and "--help" not in argv:
                if failure == "wrong_endpoint":
                    self.sessions[0]["alpha"]["path"] = str(tmp_path / "unreviewed")
                else:
                    self.sessions.append(dict(self.sessions[0]))
            return result

    executor = InvalidResult()
    receipt = execute_project_action(
        plan,
        executor,
        consent=True,
        shell_consent=True,
        audit_path=tmp_path / "audit.jsonl",
        **approved_action_arguments(plan),
    )
    assert not receipt.verified
    assert (
        "endpoints" if failure == "wrong_endpoint" else "malformed session"
    ) in receipt.postcheck_error
    assert read_project_identifier(path) == PROJECT_ID
    assert executor.sessions
    assert [argv[1] for argv, _timeout, readonly in executor.calls if not readonly] == ["start"]


@pytest.mark.parametrize("action", ["pause", "resume", "flush", "reset", "run"])
@pytest.mark.parametrize("replace_id", [False, True])
def test_project_postcheck_requires_stable_exact_ids_for_existing_scope(
    tmp_path, action, replace_id
):
    path = _project(tmp_path, running=True)
    plan = plan_project_action(
        load_native_project(path), action, "logs" if action == "run" else None
    )

    class ChangedScope(FakeExecutor):
        def run(self, argv, **kwargs):
            result = super().run(argv, **kwargs)
            if replace_id and tuple(argv[:2]) == ("project", action) and "--help" not in argv:
                self.sessions[0]["identifier"] = "sync-other-same-name"
            return result

    executor = ChangedScope()
    executor.sessions = [
        {
            "identifier": "sync-owned",
            "name": "app",
            "paused": True,
            "labels": {"io.mutagen.project": PROJECT_ID},
        }
    ]
    receipt = execute_project_action(
        plan,
        executor,
        consent=True,
        shell_consent=True,
        audit_path=tmp_path / "audit.jsonl",
        **approved_action_arguments(plan),
    )
    assert receipt.verified is not replace_id
    if replace_id:
        assert "exact session IDs changed" in receipt.postcheck_error
    elif action in {"pause", "resume"}:
        assert executor.sessions[0]["paused"] is (action == "pause")
    assert read_project_identifier(path) == PROJECT_ID


@pytest.mark.parametrize("relative", [False, True])
def test_forward_project_start_verifies_unix_endpoints_in_original_directory(tmp_path, relative):
    path = tmp_path / "mutagen.yml"
    socket = tmp_path / "source.sock"
    source = "unix:source.sock" if relative else f"unix:{socket}"
    path.write_text(
        f"forward:\n  tunnel:\n    source: {json.dumps(source)}\n"
        "    destination: tcp:localhost:8080\n",
        encoding="utf-8",
    )
    plan = plan_project_action(load_native_project(path), "start")

    class ForwardExecutor(FakeExecutor):
        def run(self, argv, **kwargs):
            if tuple(argv[:2]) == ("project", "start") and "--help" not in argv:
                self.calls.append((tuple(argv), kwargs["timeout_seconds"], kwargs["readonly"]))
                approved = Path(argv[-1])
                assert approved.parent == path.parent
                project_lock_path(approved).write_text(PROJECT_ID, encoding="ascii")
                return CommandResult(tuple(argv), 0, "started", "", 0.01)
            if tuple(argv[:2]) == ("forward", "list"):
                payload = [
                    {
                        "identifier": "forward-owned",
                        "name": "tunnel",
                        "labels": {"io.mutagen.project": PROJECT_ID},
                        "source": {"endpoint": f"unix:{socket}", "protocol": 0},
                        "destination": {"endpoint": "tcp:localhost:8080", "protocol": 0},
                    }
                ]
                return CommandResult(tuple(argv), 0, json.dumps(payload), "", 0.01)
            return super().run(argv, **kwargs)

    receipt = execute_project_action(
        plan,
        ForwardExecutor(),
        consent=True,
        audit_path=tmp_path / "audit.jsonl",
        **approved_action_arguments(plan),
    )
    assert receipt.verified
    assert read_project_identifier(path) == PROJECT_ID


def test_reference_edit_race_after_backup_preserves_external_edit_and_memory(tmp_path, monkeypatch):
    store = ProjectReferenceStore(tmp_path / "projects.json")
    first = store.add(tmp_path / "one" / "mutagen.yml")
    original = store.path.read_bytes()
    external = original.replace(b'"one"', b'"external edit"')
    write_backup = native_module.exclusive_private_write

    def edit_during_backup(path, payload):
        write_backup(path, payload)
        store.path.write_bytes(external)

    monkeypatch.setattr(native_module, "exclusive_private_write", edit_during_backup)
    with pytest.raises(ProjectStoreError, match="changed on disk"):
        store.add(tmp_path / "two" / "mutagen.yml")
    assert store.references == [first]
    assert store.path.read_bytes() == external
    assert store.path.with_suffix(".json.bak").read_bytes() == original


def test_oversized_reference_candidate_never_replaces_existing_store(tmp_path, monkeypatch):
    store = ProjectReferenceStore(tmp_path / "projects.json")
    first = store.add(tmp_path / "one" / "mutagen.yml")
    original = store.path.read_bytes()
    monkeypatch.setattr(native_module, "PROJECT_STORE_MAX_BYTES", len(original) + 1)
    with pytest.raises(ProjectStoreError, match="size limit"):
        store.add(tmp_path / "two" / "mutagen.yml")
    assert store.references == [first]
    assert store.path.read_bytes() == original
    assert not store.path.with_suffix(".json.bak").exists()
