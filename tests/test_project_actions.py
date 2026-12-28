import json
from pathlib import Path

import pytest

from mutaui.adapters.cli_executor import CommandResult
from mutaui.projects.native_project import (
    ProjectStoreError,
    create_native_project_file,
    load_native_project,
    validate_native_project_text,
)
from mutaui.projects.project_actions import (
    ProjectActionError,
    execute_project_action,
    plan_project_action,
    prepare_action_plan,
)
from mutaui.services.action_planner import ActionPlanner

PROJECT_TEXT = """sync:
  defaults: {}
  app:
    alpha: ./src
    beta: user@example.org:/srv/app
beforeCreate:
  - docker compose up -d
commands:
  logs: docker compose logs
"""


@pytest.mark.parametrize(
    "kind,first,second,valid_endpoint",
    [
        ("sync", "alpha", "beta", "./valid path"),
        ("forward", "source", "destination", "tcp:127.0.0.1:8000"),
    ],
)
@pytest.mark.parametrize("blank", ["", "   "])
@pytest.mark.parametrize("blank_first", [True, False])
def test_blank_native_endpoint_cannot_create_or_plan_project(
    tmp_path, kind, first, second, valid_endpoint, blank, blank_first
):
    path = tmp_path / "mutagen.yml"
    endpoints = (blank, valid_endpoint) if blank_first else (valid_endpoint, blank)
    text = f"{kind}:\n  test:\n    {first}: {json.dumps(endpoints[0])}\n    {second}: {json.dumps(endpoints[1])}\n"
    valid, errors = validate_native_project_text(text)
    assert not valid and any("blank" in error for error in errors)
    with pytest.raises(ProjectStoreError, match="blank"):
        create_native_project_file(path, text)
    assert not path.exists()
    path.write_text(text, encoding="utf-8")
    snapshot = load_native_project(path)
    assert snapshot.valid  # Keep the existing file readable for inspection and repair.
    assert any("blank" in warning for warning in snapshot.warnings)
    assert (
        snapshot.sessions[0].alpha_or_source
        if blank_first
        else snapshot.sessions[0].beta_or_destination
    ) is None
    assert plan_project_action(snapshot, "list").read_only
    with pytest.raises(ProjectActionError, match="blank"):
        plan_project_action(snapshot, "start")
    assert path.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("kind", ["sync", "forward"])
@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_endpoint_never_resolves_to_project_directory(tmp_path, kind, blank):
    from mutaui.projects.project_actions import _absolute_project_endpoint

    with pytest.raises(ProjectActionError, match="unavailable"):
        _absolute_project_endpoint(blank, kind, tmp_path)


def test_nonblank_native_endpoint_preserves_intentional_spaces(tmp_path):
    from mutaui.projects.project_actions import _absolute_project_endpoint

    path = tmp_path / "mutagen.yml"
    text = 'sync:\n  app:\n    alpha: "./ name with spaces "\n    beta: "host:/the destination"\n'
    assert validate_native_project_text(text) == (True, ())
    path.write_text(text, encoding="utf-8")
    snapshot = load_native_project(path)
    assert snapshot.warnings == ()
    assert snapshot.sessions[0].alpha_or_source == "./ name with spaces "
    assert _absolute_project_endpoint(
        snapshot.sessions[0].alpha_or_source, "sync", tmp_path
    ) == str((tmp_path / "./ name with spaces ").resolve())
    assert plan_project_action(snapshot, "start").action == "start"


PROJECT_ID = "proj_" + "a" * 43


def running_project(path):
    path.with_name(path.name + ".lock").write_text(PROJECT_ID, encoding="ascii")


def approved_action_arguments(plan):
    planner = ActionPlanner(now=lambda: 1.0)
    action_plan = prepare_action_plan(plan, planner)
    action_plan = planner.consent(
        action_plan.plan_id,
        consent=True,
        current_preflight_fingerprint=plan.project_sha256,
        typed_confirmation=action_plan.typed_confirmation,
    )
    return {"action_planner": planner, "action_plan": action_plan}


def test_prepare_action_plan_accepts_cached_target_identity_without_resolving_path(
    tmp_path, monkeypatch
):
    import mutaui.projects.project_actions as actions

    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    plan = plan_project_action(load_native_project(project), "start")
    monkeypatch.setattr(
        actions.os.path, "realpath", lambda *_args: (_ for _ in ()).throw(AssertionError())
    )
    action_plan = prepare_action_plan(
        plan, ActionPlanner(now=lambda: 1.0), target_id="project:cached-review-target"
    )
    assert action_plan.target_ids == ("project:cached-review-target",)


class FakeExecutor:
    def __init__(self):
        self.calls = []
        self.sessions = []

    def run(self, argv, *, timeout_seconds, readonly=False):
        call = (tuple(argv), timeout_seconds, readonly)
        self.calls.append(call)
        output = ""
        if "--help" in argv:
            output = "native help"
        elif tuple(argv[:2]) == ("sync", "list"):
            output = json.dumps(self.sessions)
        elif tuple(argv[:2]) == ("forward", "list"):
            output = "[]"
        elif tuple(argv[:2]) == ("project", "start"):
            approved = Path(argv[-1])
            snapshot = load_native_project(approved)
            approved.with_name(approved.name + ".lock").write_text(PROJECT_ID, encoding="ascii")
            self.sessions = [
                {
                    "identifier": "sync-owned",
                    "name": session.name,
                    "paused": False,
                    "labels": {"io.mutagen.project": PROJECT_ID},
                    "alpha": {
                        "path": str((approved.parent / session.alpha_or_source).resolve()),
                        "protocol": 0,
                    },
                    "beta": {
                        "path": "/srv/app",
                        "protocol": 1,
                        "host": "example.org",
                        "user": "user",
                    },
                }
                for session in snapshot.sessions
            ]
        elif tuple(argv[:2]) == ("project", "terminate"):
            approved = Path(argv[-1])
            approved.with_name(approved.name + ".lock").unlink(missing_ok=True)
            self.sessions = []
        elif tuple(argv[:2]) in {("project", "pause"), ("project", "resume")}:
            for session in self.sessions:
                session["paused"] = argv[1] == "pause"
        elif tuple(argv[:2]) == ("project", "list"):
            output = "sessions: app"
        return CommandResult(tuple(argv), 0, output, "", 0.01)


def test_native_project_creation_validates_and_never_overwrites(tmp_path):
    path = tmp_path / "mutagen.yml"
    audit = tmp_path / "project-actions.jsonl"
    created = create_native_project_file(path, PROJECT_TEXT)
    assert created.valid
    assert path.read_text(encoding="utf-8") == PROJECT_TEXT
    with pytest.raises(ProjectStoreError, match="never overwritten"):
        create_native_project_file(path, PROJECT_TEXT.replace("./src", "./other"))
    assert "alpha: ./src" in path.read_text(encoding="utf-8")
    assert not audit.exists()


def test_native_project_creation_rejects_invalid_or_unsafe_shape(tmp_path):
    assert not validate_native_project_text("sync: [not, mapping]\n")[0]
    assert not validate_native_project_text("sync:\n  app:\n    alpha: ./src\n")[0]
    with pytest.raises(ProjectStoreError, match="invalid native project"):
        create_native_project_file(tmp_path / "mutagen.yml", "sync: [bad]\n")
    with pytest.raises(ProjectStoreError, match="named mutagen.yml"):
        create_native_project_file(tmp_path / "project.yml", PROJECT_TEXT)


def test_project_action_preview_contains_exact_file_and_shell_hooks(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    snapshot = load_native_project(path)

    start = plan_project_action(snapshot, "start")
    run = plan_project_action(snapshot, "run", "logs")

    assert start.argv == ("project", "start", "--project-file", str(path.absolute()))
    assert start.hooks == (("beforeCreate", ("docker compose up -d",)),)
    assert start.shell_consent_required
    assert run.command_text == "docker compose logs"
    assert run.shell_consent_required


def test_project_action_requires_consent_and_verifies_after_operation(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    plan = plan_project_action(load_native_project(path), "start")
    executor = FakeExecutor()
    audit = tmp_path / "project-actions.jsonl"

    with pytest.raises(ProjectActionError, match="Explicit consent"):
        execute_project_action(plan, executor, consent=False, shell_consent=False, audit_path=audit)
    with pytest.raises(ProjectActionError, match="hooks or shell commands"):
        execute_project_action(plan, executor, consent=True, shell_consent=False, audit_path=audit)
    assert executor.calls == []

    receipt = execute_project_action(
        plan,
        executor,
        consent=True,
        shell_consent=True,
        audit_path=audit,
        **approved_action_arguments(plan),
    )

    assert receipt.verified
    assert executor.calls[0][0] == ("project", "start", "--help")
    assert executor.calls[1][0][:-1] == plan.argv[:-1]
    assert Path(executor.calls[1][0][-1]).parent == path.parent
    assert [call[0][:2] for call in executor.calls[2:]] == [("sync", "list"), ("forward", "list")]
    assert executor.calls[0][2] is True
    assert executor.calls[1][2] is False
    assert executor.calls[2][2] is True
    events = audit.read_text(encoding="utf-8").splitlines()
    assert '"phase":"prepared"' in events[0]
    assert '"phase":"completed"' in events[1]
    assert "docker compose up -d" not in audit.read_text(encoding="utf-8")


def test_project_mutation_without_action_planner_never_reaches_executor(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    plan = plan_project_action(load_native_project(path), "pause")
    executor = FakeExecutor()

    with pytest.raises(ProjectActionError, match="shared ActionPlanner"):
        execute_project_action(
            plan,
            executor,
            consent=True,
            audit_path=tmp_path / "audit.jsonl",
        )

    assert executor.calls == []


def test_project_action_rejects_stale_file_before_cli(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    plan = plan_project_action(load_native_project(path), "run", "logs")
    path.write_text(PROJECT_TEXT.replace("./src", "./new"), encoding="utf-8")
    executor = FakeExecutor()

    with pytest.raises(ProjectActionError, match="changed after preview"):
        execute_project_action(
            plan,
            executor,
            consent=True,
            shell_consent=True,
            audit_path=tmp_path / "project-actions.jsonl",
            **approved_action_arguments(plan),
        )
    assert executor.calls == []


def test_project_action_uses_shared_planner_and_exact_typed_scope(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    project_plan = plan_project_action(load_native_project(path), "start")
    planner = ActionPlanner(now=lambda: 1.0)
    action_plan = prepare_action_plan(project_plan, planner)

    assert action_plan.risk == "R3"
    assert action_plan.argv == project_plan.argv
    assert action_plan.target_ids[0].startswith("project:")
    action_plan = planner.consent(
        action_plan.plan_id,
        consent=True,
        current_preflight_fingerprint=project_plan.project_sha256,
        typed_confirmation=action_plan.typed_confirmation,
    )
    receipt = execute_project_action(
        project_plan,
        FakeExecutor(),
        consent=True,
        shell_consent=True,
        audit_path=tmp_path / "actions.jsonl",
        action_planner=planner,
        action_plan=action_plan,
    )

    assert receipt.verified
    assert planner.audit[-1].decision == "finished"


def test_project_terminate_is_planned_as_r3_and_checks_sessions_absent(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    running_project(path)
    project_plan = plan_project_action(load_native_project(path), "terminate")
    planner = ActionPlanner(now=lambda: 1.0)
    action_plan = prepare_action_plan(project_plan, planner)
    action_plan = planner.consent(
        action_plan.plan_id,
        consent=True,
        current_preflight_fingerprint=project_plan.project_sha256,
        typed_confirmation=action_plan.typed_confirmation,
    )

    executor = FakeExecutor()
    receipt = execute_project_action(
        project_plan,
        executor,
        consent=True,
        shell_consent=True,
        audit_path=tmp_path / "actions.jsonl",
        action_planner=planner,
        action_plan=action_plan,
    )

    assert receipt.verified
    assert project_plan.hooks == ()
    assert planner.audit[-1].decision == "finished"


def test_project_terminate_requires_a_reviewed_running_project_identity(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    project_plan = plan_project_action(load_native_project(path), "terminate")
    executor = FakeExecutor()
    with pytest.raises(ProjectActionError, match="not running"):
        execute_project_action(
            project_plan,
            executor,
            consent=True,
            audit_path=tmp_path / "audit.jsonl",
            **approved_action_arguments(project_plan),
        )
    assert executor.calls == [(("project", "terminate", "--help"), 15, True)]


def test_project_action_blocks_unknown_config_but_keeps_readonly_list(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT + "futureRoot: retained\n", encoding="utf-8")
    snapshot = load_native_project(path)

    with pytest.raises(ProjectActionError, match="unrecognized or invalid configuration"):
        plan_project_action(snapshot, "start")
    assert plan_project_action(snapshot, "list").read_only


def test_project_action_planning_rejects_invalid_unsupported_missing_and_bad_run(tmp_path):
    invalid_path = tmp_path / "invalid.yml"
    invalid_path.write_text("sync: [\n", encoding="utf-8")
    with pytest.raises(ProjectActionError, match="Invalid native project"):
        plan_project_action(load_native_project(invalid_path), "list")

    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    snapshot = load_native_project(path)
    with pytest.raises(ProjectActionError, match="Unsupported"):
        plan_project_action(snapshot, "unrecognized")
    with pytest.raises(ProjectActionError, match="Select a named"):
        plan_project_action(snapshot, "run")
    with pytest.raises(ProjectActionError, match="not declared"):
        plan_project_action(snapshot, "run", "missing")

    path.unlink()
    with pytest.raises(ProjectActionError, match="file is missing"):
        plan_project_action(snapshot, "list")


def test_project_list_is_read_only_and_needs_no_audit_or_consent(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    plan = plan_project_action(load_native_project(path), "list")
    executor = FakeExecutor()

    receipt = execute_project_action(plan, executor)

    assert receipt.verified
    assert receipt.postcheck_result is None
    assert [call[0] for call in executor.calls] == [
        ("project", "list", "--help"),
        plan.argv,
    ]
    assert all(call[2] for call in executor.calls)


def test_project_action_rechecks_file_after_preflight_before_mutation(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    plan = plan_project_action(load_native_project(path), "start")

    class EditingExecutor(FakeExecutor):
        def run(self, argv, *, timeout_seconds, readonly=False):
            call = super().run(argv, timeout_seconds=timeout_seconds, readonly=readonly)
            if tuple(argv) == ("project", "start", "--help"):
                path.write_text(PROJECT_TEXT.replace("./src", "./changed"), encoding="utf-8")
            return call

    executor = EditingExecutor()
    with pytest.raises(ProjectActionError, match="changed during preflight"):
        execute_project_action(
            plan,
            executor,
            consent=True,
            shell_consent=True,
            audit_path=tmp_path / "audit.jsonl",
            **approved_action_arguments(plan),
        )

    assert len(executor.calls) == 1


def test_project_action_wraps_preflight_errors_without_running_mutation(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    plan = plan_project_action(load_native_project(path), "pause")

    class BrokenPreflight(FakeExecutor):
        def run(self, argv, *, timeout_seconds, readonly=False):
            if tuple(argv) == ("project", "pause", "--help"):
                raise OSError("help unavailable")
            return super().run(argv, timeout_seconds=timeout_seconds, readonly=readonly)

    executor = BrokenPreflight()
    with pytest.raises(ProjectActionError, match="preflight failed: help unavailable"):
        execute_project_action(
            plan,
            executor,
            consent=True,
            audit_path=tmp_path / "audit.jsonl",
            **approved_action_arguments(plan),
        )

    assert executor.calls == []


def test_project_action_rejects_missing_audit_and_mismatched_shared_plan(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    plan = plan_project_action(load_native_project(path), "pause")
    executor = FakeExecutor()

    with pytest.raises(ProjectActionError, match="audit path is required"):
        execute_project_action(plan, executor, consent=True, **approved_action_arguments(plan))
    assert executor.calls == []

    planner = ActionPlanner(now=lambda: 1.0)
    with pytest.raises(ProjectActionError, match="consented matching ActionPlanner"):
        execute_project_action(
            plan,
            executor,
            consent=True,
            audit_path=tmp_path / "audit.jsonl",
            action_planner=planner,
        )
    assert executor.calls == []


def test_project_action_postcheck_failure_is_reported_as_unverified(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    plan = plan_project_action(load_native_project(path), "start")

    class MissingProject(FakeExecutor):
        def run(self, argv, *, timeout_seconds, readonly=False):
            if tuple(argv[:2]) == ("sync", "list"):
                raise OSError("list unavailable")
            return super().run(argv, timeout_seconds=timeout_seconds, readonly=readonly)

    receipt = execute_project_action(
        plan,
        MissingProject(),
        consent=True,
        shell_consent=True,
        audit_path=tmp_path / "audit.jsonl",
        **approved_action_arguments(plan),
    )

    assert not receipt.verified
    assert receipt.postcheck_error == "list unavailable"


def test_project_action_postcheck_requires_every_project_session(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    plan = plan_project_action(load_native_project(path), "start")

    class EmptyProject(FakeExecutor):
        def run(self, argv, *, timeout_seconds, readonly=False):
            if tuple(argv[:2]) == ("sync", "list"):
                return CommandResult(tuple(argv), 0, "[]", "", 0.01)
            return super().run(argv, timeout_seconds=timeout_seconds, readonly=readonly)

    receipt = execute_project_action(
        plan,
        EmptyProject(),
        consent=True,
        shell_consent=True,
        audit_path=tmp_path / "audit.jsonl",
        **approved_action_arguments(plan),
    )

    assert not receipt.verified
    assert "app" in receipt.postcheck_error


def test_project_action_postcheck_rejects_duplicate_owned_session_ids(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    plan = plan_project_action(load_native_project(path), "start")

    class DuplicateOwnedSession(FakeExecutor):
        def run(self, argv, *, timeout_seconds, readonly=False):
            result = super().run(argv, timeout_seconds=timeout_seconds, readonly=readonly)
            if tuple(argv[:2]) == ("sync", "list") and self.sessions:
                self.sessions.append(dict(self.sessions[0]))
                result = CommandResult(tuple(argv), 0, json.dumps(self.sessions), "", 0.01)
            return result

    receipt = execute_project_action(
        plan,
        DuplicateOwnedSession(),
        consent=True,
        shell_consent=True,
        audit_path=tmp_path / "audit.jsonl",
        **approved_action_arguments(plan),
    )

    assert not receipt.verified
    assert "malformed session entries" in receipt.postcheck_error


@pytest.mark.parametrize("action", ["start", "list"])
def test_project_action_records_mutation_failure_but_keeps_list_read_only(tmp_path, action):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    plan = plan_project_action(load_native_project(path), action)

    class FailedAction(FakeExecutor):
        def run(self, argv, *, timeout_seconds, readonly=False):
            if tuple(argv[:2]) == ("project", action) and "--help" not in argv:
                raise OSError("native action failed")
            return super().run(argv, timeout_seconds=timeout_seconds, readonly=readonly)

    audit = tmp_path / "audit.jsonl"
    executor = FailedAction()
    kwargs = (
        {}
        if action == "list"
        else {"consent": True, "shell_consent": True, **approved_action_arguments(plan)}
    )
    with pytest.raises(OSError, match="native action failed"):
        execute_project_action(plan, executor, audit_path=audit, **kwargs)

    if action == "list":
        assert not audit.exists()
    else:
        events = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
        assert [event["phase"] for event in events] == ["prepared", "failed"]


def test_project_terminate_reports_sessions_that_remain(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    running_project(path)
    plan = plan_project_action(load_native_project(path), "terminate")

    class RemainingSession(FakeExecutor):
        def run(self, argv, *, timeout_seconds, readonly=False):
            self.calls.append((tuple(argv), timeout_seconds, readonly))
            if tuple(argv[:2]) == ("sync", "list"):
                return CommandResult(
                    tuple(argv),
                    0,
                    json.dumps(
                        [
                            {
                                "identifier": "sync-1",
                                "name": "app",
                                "labels": {"io.mutagen.project": PROJECT_ID},
                            }
                        ]
                    ),
                    "",
                    0.01,
                )
            if tuple(argv[:2]) == ("forward", "list"):
                return CommandResult(tuple(argv), 0, "[]", "", 0.01)
            return CommandResult(tuple(argv), 0, "terminated", "", 0.01)

    receipt = execute_project_action(
        plan,
        RemainingSession(),
        consent=True,
        audit_path=tmp_path / "audit.jsonl",
        **approved_action_arguments(plan),
    )

    assert not receipt.verified
    assert "sync-1" in receipt.postcheck_error


def test_project_terminate_does_not_verify_incomplete_session_listing(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    running_project(path)
    plan = plan_project_action(load_native_project(path), "terminate")

    class IncompleteSessionList(FakeExecutor):
        def run(self, argv, *, timeout_seconds, readonly=False):
            if tuple(argv[:2]) == ("sync", "list"):
                payload = [{"identifier": "other"}, {"name": "app"}]
                return CommandResult(tuple(argv), 0, json.dumps(payload), "", 0.01)
            return super().run(argv, timeout_seconds=timeout_seconds, readonly=readonly)

    with pytest.raises(ProjectActionError, match="incomplete"):
        execute_project_action(
            plan,
            IncompleteSessionList(),
            consent=True,
            audit_path=tmp_path / "audit.jsonl",
            **approved_action_arguments(plan),
        )


def test_terminate_verification_ignores_unrelated_session_with_identical_name(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    running_project(path)
    plan = plan_project_action(load_native_project(path), "terminate")

    class SharedName(FakeExecutor):
        def run(self, argv, **kwargs):
            result = super().run(argv, **kwargs)
            if tuple(argv[:2]) == ("sync", "list"):
                return CommandResult(
                    tuple(argv),
                    0,
                    json.dumps(
                        [
                            {
                                "identifier": "sync-unrelated",
                                "name": "app",
                                "labels": {"io.mutagen.project": "proj_" + "b" * 43},
                            }
                        ]
                    ),
                    "",
                    0.01,
                )
            return result

    receipt = execute_project_action(
        plan,
        SharedName(),
        consent=True,
        audit_path=tmp_path / "audit.jsonl",
        **approved_action_arguments(plan),
    )
    assert receipt.verified


def test_pause_postcheck_requires_actual_paused_state_for_exact_project_ids(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT_TEXT, encoding="utf-8")
    running_project(path)
    plan = plan_project_action(load_native_project(path), "pause")

    class Unpaused(FakeExecutor):
        def run(self, argv, **kwargs):
            result = super().run(argv, **kwargs)
            if tuple(argv[:2]) == ("sync", "list"):
                return CommandResult(
                    tuple(argv),
                    0,
                    json.dumps(
                        [
                            {
                                "identifier": "sync-owned",
                                "name": "app",
                                "paused": False,
                                "labels": {"io.mutagen.project": PROJECT_ID},
                            }
                        ]
                    ),
                    "",
                    0.01,
                )
            return result

    receipt = execute_project_action(
        plan,
        Unpaused(),
        consent=True,
        audit_path=tmp_path / "audit.jsonl",
        **approved_action_arguments(plan),
    )
    assert not receipt.verified
    assert "paused state" in receipt.postcheck_error


ROSTER_PROJECT_TEXT = """sync:
  app:
    alpha: ./src
    beta: user@example.org:/srv/app
forward:
  web:
    source: tcp:127.0.0.1:8000
    destination: tcp:127.0.0.1:8001
"""


def _owned_project_row(kind, identifier, name, paused):
    return kind, {
        "identifier": identifier,
        "name": name,
        "paused": paused,
        "labels": {"io.mutagen.project": PROJECT_ID},
    }


class ProjectRosterExecutor:
    """Synthetic exact labelled inventory; never invokes the Mutagen executable."""

    def __init__(self, before, after):
        self.before = before
        self.after = after
        self.calls = []
        self.dispatched = False

    def run(self, argv, *, timeout_seconds, readonly=False):
        self.calls.append((tuple(argv), timeout_seconds, readonly))
        if "--help" in argv:
            output = "native help"
        elif tuple(argv[:2]) in {("sync", "list"), ("forward", "list")}:
            roster = self.after if self.dispatched else self.before
            output = json.dumps([row for kind, row in roster if kind == argv[0]])
        elif tuple(argv[:2]) in {("project", "pause"), ("project", "resume")}:
            self.dispatched = True
            output = ""
        else:
            raise AssertionError(f"Unexpected synthetic command: {argv}")
        return CommandResult(tuple(argv), 0, output, "", 0.01)


@pytest.mark.parametrize("action", ["pause", "resume"])
@pytest.mark.parametrize("case", ["empty", "wrong_name", "missing", "extra", "duplicate_name", "wrong_kind"])
def test_pause_resume_refuse_observed_roster_mismatch_before_native_dispatch(tmp_path, action, case):
    from mutaui.projects.project_execution import pending_project_executions

    path = tmp_path / "mutagen.yml"
    path.write_text(ROSTER_PROJECT_TEXT, encoding="utf-8")
    running_project(path)
    plan = plan_project_action(load_native_project(path), action)
    requested = action == "pause"
    before = [
        _owned_project_row("sync", "sync-owned", "app", not requested),
        _owned_project_row("forward", "forward-owned", "web", not requested),
    ]
    if case == "empty":
        before = []
    elif case == "wrong_name":
        before[0][1]["name"] = "other"
    elif case == "missing":
        before.pop()
    elif case == "extra":
        before.append(_owned_project_row("sync", "sync-extra", "extra", not requested))
    elif case == "duplicate_name":
        before.append(_owned_project_row("sync", "sync-duplicate", "app", not requested))
    else:
        before[1] = _owned_project_row("sync", "sync-web", "web", not requested)
    after = [(kind, {**row, "paused": requested}) for kind, row in before]

    executor = ProjectRosterExecutor(before, after)
    audit = tmp_path / "audit.jsonl"
    kwargs = approved_action_arguments(plan)
    with pytest.raises(ProjectActionError, match="membership.*no action was run"):
        execute_project_action(plan, executor, consent=True, audit_path=audit, **kwargs)
    assert executor.dispatched is False
    assert [call[0][:2] for call in executor.calls] == [
        ("project", action), ("sync", "list"), ("forward", "list")
    ]
    assert all(call[2] for call in executor.calls)
    assert pending_project_executions(path) == ()
    assert path.read_text(encoding="utf-8") == ROSTER_PROJECT_TEXT
    assert path.with_name(path.name + ".lock").read_text(encoding="ascii") == PROJECT_ID
    events = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
    assert [event["phase"] for event in events] == ["prepared", "failed"]


@pytest.mark.parametrize("action", ["pause", "resume"])
def test_pause_resume_exact_roster_observation_retains_single_dispatch_and_paused_proof(tmp_path, action):
    path = tmp_path / "mutagen.yml"
    path.write_text(ROSTER_PROJECT_TEXT, encoding="utf-8")
    running_project(path)
    plan = plan_project_action(load_native_project(path), action)
    requested = action == "pause"
    before = [_owned_project_row("sync", "sync-owned", "app", not requested),
              _owned_project_row("forward", "forward-owned", "web", not requested)]
    after = [(kind, {**row, "paused": requested}) for kind, row in reversed(before)]
    executor = ProjectRosterExecutor(before, after)
    receipt = execute_project_action(plan, executor, consent=True,
        audit_path=tmp_path / "audit.jsonl", **approved_action_arguments(plan))
    assert receipt.verified
    assert [call[0][:2] for call in executor.calls] == [
        ("project", action), ("sync", "list"), ("forward", "list"),
        ("project", action), ("sync", "list"), ("forward", "list")
    ]
    assert len([call for call in executor.calls if not call[2]]) == 1


@pytest.mark.parametrize("action", ["pause", "resume"])
def test_pause_resume_same_ids_but_changed_reviewed_membership_is_unverified(tmp_path, action):
    path = tmp_path / "mutagen.yml"
    path.write_text(ROSTER_PROJECT_TEXT, encoding="utf-8")
    running_project(path)
    plan = plan_project_action(load_native_project(path), action)
    requested = action == "pause"
    before = [_owned_project_row("sync", "sync-owned", "app", not requested),
              _owned_project_row("forward", "forward-owned", "web", not requested)]
    after = [(kind, {**row, "paused": requested}) for kind, row in before]
    after[0][1]["name"] = "different"
    executor = ProjectRosterExecutor(before, after)
    receipt = execute_project_action(plan, executor, consent=True,
        audit_path=tmp_path / "audit.jsonl", **approved_action_arguments(plan))
    assert executor.dispatched
    assert not receipt.verified
    assert "membership" in receipt.postcheck_error


@pytest.mark.parametrize("action", ["pause", "resume"])
def test_truly_empty_reviewed_project_can_run_but_cannot_claim_paused_state_observation(tmp_path, action):
    path = tmp_path / "mutagen.yml"
    path.write_text("sync: {}\n", encoding="utf-8")
    running_project(path)
    plan = plan_project_action(load_native_project(path), action)
    executor = ProjectRosterExecutor([], [])
    receipt = execute_project_action(plan, executor, consent=True,
        audit_path=tmp_path / "audit.jsonl", **approved_action_arguments(plan))
    assert executor.dispatched  # Maintain the intentional empty-project action.
    assert not receipt.verified
    assert receipt.action_result.returncode == 0
    assert "no sessions" in receipt.postcheck_error
