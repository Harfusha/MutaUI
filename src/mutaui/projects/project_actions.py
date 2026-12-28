"""Previewed native Mutagen project commands with hook-consent gates."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from mutaui.adapters.cli_executor import CommandExecutor, CommandResult
from mutaui.adapters.mutagen_client import _endpoint_matches, parse_sessions_checked
from mutaui.services.action_planner import (
    ActionExecution,
    ActionPlan,
    ActionPlanner,
    ActionPlanningError,
    ActionRequest,
)

from .native_project import NativeProjectSnapshot, load_native_project
from .project_execution import (
    ProjectExecutionLease,
    pending_project_executions,
    read_project_identifier,
)

PROJECT_ACTION_HOOKS = {
    "start": ("beforeCreate", "afterCreate"),
    "terminate": ("beforeTerminate", "afterTerminate"),
    "pause": ("beforePause", "afterPause"),
    "resume": ("beforeResume", "afterResume"),
}
PROJECT_ACTIONS = ("list", "start", "pause", "resume", "flush", "reset", "terminate", "run")


class ProjectActionError(ValueError):
    """Raised when a native project action lacks a safe, current precondition."""


@dataclass(frozen=True, slots=True)
class ProjectActionPlan:
    action: str
    path: Path
    project_sha256: str
    argv: tuple[str, ...]
    session_names: tuple[str, ...]
    hooks: tuple[tuple[str, tuple[str, ...]], ...]
    command_name: str | None = None
    command_text: str | None = None
    project_identifier: str | None = None

    @property
    def read_only(self) -> bool:
        return self.action == "list"

    @property
    def shell_consent_required(self) -> bool:
        return bool(self.hooks) or self.action == "run"


@dataclass(frozen=True, slots=True)
class ProjectActionReceipt:
    plan: ProjectActionPlan
    action_result: CommandResult
    postcheck_result: CommandResult | None
    postcheck_error: str = ""

    @property
    def verified(self) -> bool:
        return self.plan.read_only or (
            self.postcheck_result is not None and not self.postcheck_error
        )


def plan_project_action(
    snapshot: NativeProjectSnapshot,
    action: str,
    command_name: str | None = None,
) -> ProjectActionPlan:
    if not snapshot.valid:
        raise ProjectActionError("Invalid native project cannot be operated.")
    if action not in PROJECT_ACTIONS:
        raise ProjectActionError("Unsupported native project action.")
    if action != "list" and (snapshot.unknown_root_keys or snapshot.warnings):
        details = (*snapshot.unknown_root_keys, *snapshot.warnings)
        raise ProjectActionError(
            "Project contains unrecognized or invalid configuration; operation is blocked: "
            + "; ".join(details)
        )
    path = snapshot.path.expanduser().absolute()
    if not path.is_file():
        raise ProjectActionError("Native project file is missing; reload before operating.")

    if action != "list" and pending_project_executions(path):
        raise ProjectActionError(
            "An interrupted project action needs recovery before another mutation."
        )
    project_identifier = read_project_identifier(path) if action != "list" else None
    command_text = None
    if action == "run":
        if not command_name:
            raise ProjectActionError("Select a named project command.")
        command_text = next(
            (value for name, value in snapshot.commands if name == command_name), None
        )
        if command_text is None:
            raise ProjectActionError("Selected project command is not declared in this file.")

    hooks_by_name = dict(snapshot.hooks)
    hook_names = PROJECT_ACTION_HOOKS.get(action, ())
    hooks = tuple((name, hooks_by_name[name]) for name in hook_names if name in hooks_by_name)
    arguments = ["project", action]
    if command_name is not None and action == "run":
        arguments.append(command_name)
    arguments.extend(("--project-file", str(path)))
    return ProjectActionPlan(
        action,
        path,
        snapshot.sha256,
        tuple(arguments),
        tuple(item.name for item in snapshot.sessions),
        hooks,
        command_name,
        command_text,
        project_identifier,
    )


def prepare_action_plan(
    plan: ProjectActionPlan,
    action_planner: ActionPlanner,
    *,
    target_id: str | None = None,
) -> ActionPlan:
    action_key = f"project_{plan.action}"
    return action_planner.prepare(
        ActionRequest(
            action=action_key,
            target_ids=(target_id or project_target_id(plan.path),),
            argv=plan.argv,
            preflight_fingerprint=plan.project_sha256,
            affected_paths=(str(plan.path),),
            capabilities=(action_key,),
        )
    )


def project_target_id(path: str | Path) -> str:
    target = os.path.normcase(os.path.realpath(path))
    digest = hashlib.sha256(target.encode("utf-8", errors="replace")).hexdigest()[:16]
    return f"project:{digest}"


def execute_project_action(
    plan: ProjectActionPlan,
    executor: CommandExecutor,
    *,
    consent: bool = False,
    shell_consent: bool = False,
    audit_path: str | Path | None = None,
    action_planner: ActionPlanner | None = None,
    action_plan: ActionPlan | None = None,
) -> ProjectActionReceipt:
    if not plan.read_only and not consent:
        raise ProjectActionError("Explicit consent is required for this project action.")
    if plan.shell_consent_required and not shell_consent:
        raise ProjectActionError(
            "Explicit consent is required for project hooks or shell commands."
        )
    execution: ActionExecution | None = None
    if not plan.read_only:
        if action_planner is None:
            raise ProjectActionError("A shared ActionPlanner is required for project mutations.")
        expected_action = f"project_{plan.action}"
        if (
            action_plan is None
            or action_plan.state != "consented"
            or action_plan.action != expected_action
            or action_plan.target_ids != (project_target_id(plan.path),)
            or action_plan.argv != plan.argv
            or action_plan.preflight_fingerprint != plan.project_sha256
        ):
            raise ProjectActionError("A consented matching ActionPlanner plan is required.")
        try:
            execution = action_planner.claim_execution(action_plan)
        except ActionPlanningError as exc:
            raise ProjectActionError(str(exc)) from exc

    def close_planner(outcome: str, *, verified: bool = False) -> None:
        if action_planner is None or execution is None:
            return
        action_planner.finish_execution(
            execution,
            verified_target_ids=execution.plan.target_ids if verified else (),
            outcome=outcome,
        )

    audit_target = Path(audit_path) if audit_path is not None else None
    if not plan.read_only and audit_target is None:
        close_planner("local audit path is unavailable")
        raise ProjectActionError("A local audit path is required before a project mutation.")
    try:
        current = load_native_project(plan.path)
    except Exception:
        close_planner("project file could not be read before execution")
        raise
    if not current.valid or current.sha256 != plan.project_sha256:
        close_planner("project file changed before execution")
        raise ProjectActionError(
            "Native project changed after preview; reload and review it again."
        )

    try:
        executor.run(("project", plan.action, "--help"), timeout_seconds=15, readonly=True)
        current = load_native_project(plan.path)
    except Exception as exc:
        close_planner("native project preflight failed")
        raise ProjectActionError(f"Native project preflight failed: {exc}") from exc
    if not current.valid or current.sha256 != plan.project_sha256:
        close_planner("project file changed during preflight")
        raise ProjectActionError("Native project changed during preflight; no action was run.")

    event_id = uuid4().hex
    if not plan.read_only:
        assert audit_target is not None
        try:
            _append_audit(
                audit_target,
                {
                    "event_id": event_id,
                    "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
                    "phase": "prepared",
                    "action": plan.action,
                    "project_path": str(plan.path),
                    "project_sha256": plan.project_sha256,
                    "command_name": plan.command_name,
                    "hook_names": [name for name, _ in plan.hooks],
                    "consent": consent,
                    "shell_consent": shell_consent,
                },
            )
        except OSError as exc:
            close_planner("project audit could not be recorded before execution")
            raise ProjectActionError(f"Project audit could not be recorded: {exc}") from exc
    postcheck: CommandResult | None = None
    postcheck_error = ""
    try:
        if plan.read_only:
            action_result = executor.run(plan.argv, timeout_seconds=120, readonly=True)
            return ProjectActionReceipt(plan, action_result, None)
        # Reconstruct the reviewed contract too: a caller cannot omit a hook
        # from a forged plan while retaining the same source hash.
        if plan_project_action(current, plan.action, plan.command_name) != plan:
            raise ProjectActionError("Project plan no longer matches the reviewed native source.")
        if plan.action == "start" and plan.project_identifier is not None:
            raise ProjectActionError("Native project is already running.")
        if plan.action != "start" and plan.project_identifier is None:
            raise ProjectActionError("Native project is not running; refresh before operating.")
        with ProjectExecutionLease(
            plan.path, current.raw_bytes, plan.project_identifier, plan.action
        ) as lease:
            before = (
                {} if plan.action == "start" else _project_sessions(executor, lease.identifier)[0]
            )
            if plan.action in {"pause", "resume"} and not _matches_reviewed_project_membership(
                current, before
            ):
                raise ProjectActionError(
                    "Native project membership does not match the reviewed sessions; no action was run."
                )
            action_result = executor.run(
                lease.command(plan.argv), timeout_seconds=120, readonly=False
            )
            lease.publish()
            try:
                after, postcheck = _project_sessions(
                    executor,
                    plan.project_identifier if plan.action == "terminate" else lease.identifier,
                )
                postcheck_error = _verify_project_effect(
                    plan, current, before, after, lease.identifier
                )
            except Exception as exc:
                # Preserve native success separately from a failed verification.
                postcheck_error = str(exc)
    except Exception as exc:
        is_timeout = "timeout" in type(exc).__name__.lower() or "timeout" in str(exc).lower()
        close_planner(
            "native project action timed out; outcome uncertain"
            if is_timeout
            else "native project action failed; refresh before retrying"
        )
        if not plan.read_only:
            assert audit_target is not None
            # Preserve the native exception if a secondary audit write fails.
            with contextlib.suppress(OSError):
                _append_audit(
                    audit_target,
                    {
                        "event_id": event_id,
                        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
                        "phase": "timeout-uncertain" if is_timeout else "failed",
                        "error": str(exc),
                    },
                )
        if is_timeout:
            raise ProjectActionError(
                f"Native project action timed out after 120s; execution status is uncertain: {exc}"
            ) from exc
        raise
    try:
        assert audit_target is not None
        _append_audit(
            audit_target,
            {
                "event_id": event_id,
                "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
                "phase": "completed",
                "postcheck_verified": postcheck is not None and not postcheck_error,
                "postcheck_error": postcheck_error,
            },
        )
    except OSError as exc:
        postcheck_error = "; ".join(
            filter(None, (postcheck_error, f"audit completion write failed: {exc}"))
        )
    close_planner(
        "native project post-check passed"
        if not postcheck_error
        else "native project outcome is uncertain",
        verified=not postcheck_error and postcheck is not None,
    )
    return ProjectActionReceipt(plan, action_result, postcheck, postcheck_error)


def _project_sessions(
    executor: CommandExecutor, project_identifier: str | None
) -> tuple[dict[tuple[str, str], dict[str, object]], CommandResult]:
    selected: dict[tuple[str, str], dict[str, object]] = {}
    result: CommandResult | None = None
    for kind in ("sync", "forward"):
        result = executor.run(
            (kind, "list", "--template", "{{ json . }}"), timeout_seconds=30, readonly=True
        )
        parsed = parse_sessions_checked(result.stdout)
        if parsed.incomplete:
            raise ProjectActionError("Native session list is incomplete; refresh first.")
        for session in parsed.sessions:
            labels = session.get("labels")
            if (
                project_identifier is None
                or not isinstance(labels, dict)
                or labels.get("io.mutagen.project") != project_identifier
            ):
                continue
            identifier = session.get("identifier")
            if not isinstance(identifier, str) or not identifier or (kind, identifier) in selected:
                raise ProjectActionError("Native project inventory contains ambiguous identifiers.")
            selected[(kind, identifier)] = session
    assert result is not None
    return selected, result


def _absolute_project_endpoint(endpoint: str | None, kind: str, directory: Path) -> str:
    if endpoint is None or not endpoint.strip():
        raise ProjectActionError("Project endpoint is unavailable for verification.")
    if (
        kind == "sync"
        and not Path(endpoint).is_absolute()
        and not re.search(r"^[^/\\]*:", endpoint)
    ):
        return str((directory / endpoint).resolve())
    if kind == "forward" and endpoint.startswith("unix:"):
        socket_path = endpoint.removeprefix("unix:")
        if not Path(socket_path).is_absolute():
            return "unix:" + str((directory / socket_path).resolve())
    return endpoint


def _matches_reviewed_project_membership(
    snapshot: NativeProjectSnapshot,
    observed: dict[tuple[str, str], dict[str, object]],
) -> bool:
    """Compare existing native project labels against the reviewed kind/name roster."""
    expected = {(session.kind, session.name) for session in snapshot.sessions}
    actual: set[tuple[str, str]] = set()
    for (kind, _identifier), session in observed.items():
        name = session.get("name")
        if not isinstance(name, str) or not name or (kind, name) in actual:
            return False
        actual.add((kind, name))
    return len(expected) == len(snapshot.sessions) and actual == expected


def _verify_project_effect(
    plan: ProjectActionPlan,
    snapshot: NativeProjectSnapshot,
    before: dict[tuple[str, str], dict[str, object]],
    after: dict[tuple[str, str], dict[str, object]],
    native_identifier: str | None,
) -> str:
    if plan.action == "terminate":
        if after or native_identifier is not None:
            return "Terminated project exact IDs or native lock remain: " + ", ".join(
                identifier for _kind, identifier in after
            )
        return ""
    if native_identifier is None:
        return "Native project identifier is unavailable after execution."
    if plan.action == "start":
        expected = {(session.kind, session.name): session for session in snapshot.sessions}
        grouped: dict[tuple[str, object], list[dict[str, object]]] = {}
        for (kind, _identifier), session in after.items():
            grouped.setdefault((kind, session.get("name")), []).append(session)
        if set(grouped) != set(expected) or any(len(values) != 1 for values in grouped.values()):
            return "Native project membership does not match the reviewed sessions: " + ", ".join(
                plan.session_names
            )
        for key, session_plan in expected.items():
            session = grouped[key][0]
            kind = session_plan.kind
            first = "alpha" if kind == "sync" else "source"
            second = "beta" if kind == "sync" else "destination"
            if not _endpoint_matches(
                session.get(first),
                _absolute_project_endpoint(session_plan.alpha_or_source, kind, plan.path.parent),
                kind,
            ) or not _endpoint_matches(
                session.get(second),
                _absolute_project_endpoint(
                    session_plan.beta_or_destination, kind, plan.path.parent
                ),
                kind,
            ):
                return (
                    "Native project endpoints do not match the reviewed session: "
                    + session_plan.name
                )
        return ""
    if set(before) != set(after):
        return "Native project exact session IDs changed during execution."
    if plan.action in {"pause", "resume"}:
        if not _matches_reviewed_project_membership(
            snapshot, before
        ) or not _matches_reviewed_project_membership(snapshot, after):
            return "Native project membership does not match the reviewed sessions."
        if not after:
            return "Native project contains no sessions; no paused state was available to verify."
        paused = plan.action == "pause"
        if any(session.get("paused") is not paused for session in after.values()):
            return "Native project post-check did not confirm the requested paused state."
    return ""


from mutaui.services.audit_retention import safe_append_audit_record


def _append_audit(path: Path, event: dict[str, object]) -> None:
    safe_append_audit_record(path, event)
