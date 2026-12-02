"""Real planner authority at mutation boundaries; native effects are fixtures."""

from __future__ import annotations

import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QThreadPool

from mutaui.adapters import mutagen_client
from mutaui.adapters.mutagen_client import MutagenClient, MutagenError
from mutaui.projects.native_project import load_native_project
from mutaui.projects.project_actions import (
    ProjectActionError,
    execute_project_action,
    plan_project_action,
    prepare_action_plan,
)
from mutaui.services.action_planner import (
    ActionExecution,
    ActionPlanner,
    ActionPlanningError,
    ActionRequest,
)
from mutaui.services.replacement import replace_non_project_mutagen_session
from mutaui.ui.controllers import command_controller
from tests import test_mainwindow_flows as window_fixtures
from tests.test_replacement import _case as replacement_case

qapp = window_fixtures.qapp
window = window_fixtures.window


class Clock:
    value = 10.0

    def __call__(self):
        return self.value


def _consent(planner, request):
    planned = planner.prepare(request)
    return planner.consent(
        planned.plan_id,
        consent=True,
        current_preflight_fingerprint=planned.preflight_fingerprint,
        typed_confirmation=planned.typed_confirmation,
        backup_choice=planned.backup_choice,
    )


def _request():
    return ActionRequest(
        action="sync_pause",
        target_ids=("sync-exact",),
        argv=("sync", "pause", "sync-exact"),
        preflight_fingerprint="reviewed-source",
        capabilities=("sync_pause",),
    )


class FixtureClient(MutagenClient):
    def __init__(self, planner):
        super().__init__(sys.executable, action_planner=planner)
        self.commands = []
        self.sessions = []
        self.running = False
        self.registration = "unregistered"
        self.on_dispatch = lambda: None

    def _daemon_state(self):
        return self.running

    def list_sessions(self, _kind):
        return list(self.sessions)

    def command(self, arguments, **_kwargs):
        self.commands.append(tuple(arguments))
        self.on_dispatch()
        kind, action = arguments[:2]
        if kind == "daemon":
            if action in {"start", "stop"}:
                self.running = action == "start"
            else:
                self.registration = "registered" if action == "register" else "unregistered"
            return "fixture daemon action completed"
        identifier = f"{kind}-created-{len(self.commands)}"
        first, second = ("alpha", "beta") if kind == "sync" else ("source", "destination")
        endpoint_key = "path" if kind == "sync" else "endpoint"
        self.sessions.append(
            {
                "identifier": identifier,
                first: {"protocol": 0, endpoint_key: arguments[-2]},
                second: {"protocol": 0, endpoint_key: arguments[-1]},
            }
        )
        return f"Created session {identifier}"


def _case(gateway, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    clock = Clock()
    planner = ActionPlanner(now=clock, plan_ttl_seconds=30)
    client = FixtureClient(planner)
    monkeypatch.setattr(
        mutagen_client,
        "read_registration",
        lambda _binary: (client.registration, "fixture-registration"),
    )
    if gateway in {"sync", "forward"}:
        options = (
            [str(tmp_path / "alpha"), str(tmp_path / "beta")]
            if gateway == "sync"
            else ["tcp:localhost:50111", "tcp:localhost:50112"]
        )
        request = client.preflight_create_request(gateway, options)

        def execute(plan):
            return client.execute(
                gateway, "create", options=options, operator_consent=True, action_plan=plan
            )

    else:
        client.running = gateway == "stop"
        client.registration = "registered" if gateway == "unregister" else "unregistered"
        request = client.preflight_daemon_request(gateway)

        def execute(plan):
            return client.execute("daemon", gateway, operator_consent=True, action_plan=plan)

    plan = _consent(planner, request)
    return clock, planner, client, request, plan, execute


def _retire(planner, plan, clock, state):
    if state == "cancelled":
        planner.cancel(plan.plan_id)
    elif state == "finished":
        execution = planner.claim_execution(plan)
        planner.finish_execution(
            execution, verified_target_ids=plan.target_ids, outcome="fixture already completed"
        )
    else:
        clock.value = plan.expires_at


@pytest.mark.parametrize("gateway", ["sync", "forward", "start", "stop", "register", "unregister"])
@pytest.mark.parametrize("closed_state", ["cancelled", "finished", "expired"])
def test_native_gateway_refuses_old_consented_copy_before_dispatch(
    gateway, closed_state, tmp_path, monkeypatch
):
    clock, planner, client, request, plan, execute = _case(gateway, tmp_path, monkeypatch)
    _retire(planner, plan, clock, closed_state)

    with pytest.raises(MutagenError, match="ActionPlan"):
        execute(plan)

    assert client.commands == []
    assert client.sessions == []
    assert planner.audit[-1].decision == ("stale" if closed_state == "expired" else closed_state)
    retry = planner.prepare(request)
    planner.cancel(retry.plan_id)


@pytest.mark.parametrize("gateway", ["sync", "forward", "start", "stop", "register", "unregister"])
def test_successful_native_plan_is_not_reusable(gateway, tmp_path, monkeypatch):
    _clock, planner, client, _request, plan, execute = _case(gateway, tmp_path, monkeypatch)
    execute(plan)
    created_receipt = client.last_created_session

    with pytest.raises(MutagenError, match="not available for execution"):
        execute(plan)

    assert len(client.commands) == 1
    assert client.last_created_session == created_receipt
    assert [event.decision for event in planner.audit] == [
        "planned",
        "consented",
        "executing",
        "finished",
    ]


@pytest.mark.parametrize("gateway", ["sync", "start"])
def test_replay_cannot_release_or_expire_an_active_native_execution(gateway, tmp_path, monkeypatch):
    clock, planner, client, request, plan, execute = _case(gateway, tmp_path, monkeypatch)
    entered, release = threading.Event(), threading.Event()

    def wait_for_release():
        entered.set()
        assert release.wait(5)

    client.on_dispatch = wait_for_release
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(execute, plan)
        try:
            assert entered.wait(3)
            with pytest.raises(MutagenError, match="not available for execution"):
                execute(plan)
            with pytest.raises(ActionPlanningError, match="executing"):
                planner.cancel(plan.plan_id)
            with pytest.raises(ActionPlanningError, match="Only a consented plan"):
                planner.finish(plan.plan_id, verified_target_ids=plan.target_ids, outcome="replay")
            clock.value = plan.expires_at + 1
            with pytest.raises(ActionPlanningError, match="already locked"):
                planner.prepare(request)
            assert len(client.commands) == 1
            assert planner.audit[-1].decision == "executing"
        finally:
            release.set()
        assert future.result(timeout=3)
    assert planner.audit[-1].decision == "finished"
    retry = planner.prepare(request)
    planner.cancel(retry.plan_id)


def test_execution_claim_is_atomic_across_simultaneous_callers():
    planner = ActionPlanner(now=Clock())
    plan = _consent(planner, _request())
    barrier = threading.Barrier(8)

    def claim():
        barrier.wait(timeout=3)
        try:
            return planner.claim_execution(plan)
        except ActionPlanningError:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = list(pool.map(lambda _index: claim(), range(8)))
    accepted = [claim for claim in claims if claim is not None]
    assert len(accepted) == 1
    assert [event.decision for event in planner.audit].count("executing") == 1
    planner.finish_execution(
        accepted[0], verified_target_ids=plan.target_ids, outcome="one invocation completed"
    )


@pytest.mark.parametrize(
    "changed",
    [
        {"argv": ("sync", "terminate", "sync-exact")},
        {"preflight_fingerprint": "different-source"},
        {"target_ids": ("different-target",)},
        {"action": "sync_terminate"},
        {"expires_at": 999999.0},
        {"backup_choice": "unreviewed-choice"},
        {"requires_typed_confirmation": True, "typed_confirmation": "APPLY another-target"},
        {"risk": "R0"},
    ],
)
def test_claim_uses_all_registered_review_fields_and_preserves_valid_consent(changed):
    planner = ActionPlanner(now=Clock())
    plan = _consent(planner, _request())

    with pytest.raises(ActionPlanningError, match="differs from its registered"):
        planner.claim_execution(replace(plan, **changed))

    assert planner.audit[-1].decision == "consented"
    execution = planner.claim_execution(plan)
    planner.cancel_execution(execution)


def test_forged_consent_state_and_execution_tokens_cannot_acquire_or_close_authority():
    planner = ActionPlanner(now=Clock())
    planned = planner.prepare(_request())
    with pytest.raises(ActionPlanningError, match="not available for execution"):
        planner.claim_execution(replace(planned, state="consented"))
    consented = planner.consent(
        planned.plan_id, consent=True, current_preflight_fingerprint=planned.preflight_fingerprint
    )
    execution = planner.claim_execution(consented)
    for forged in (
        ActionExecution(execution.plan),
        replace(execution, plan=replace(execution.plan, argv=("sync", "pause", "other"))),
    ):
        with pytest.raises(ActionPlanningError, match="Only the owning execution"):
            planner.finish_execution(
                forged, verified_target_ids=consented.target_ids, outcome="bad"
            )
        with pytest.raises(ActionPlanningError, match="Only the owning execution"):
            planner.cancel_execution(forged)
    assert planner.audit[-1].decision == "executing"
    planner.cancel_execution(execution)
    with pytest.raises(ActionPlanningError, match="Only the owning execution"):
        planner.finish_execution(
            execution, verified_target_ids=consented.target_ids, outcome="late"
        )


@pytest.mark.parametrize("gateway", ["sync", "start"])
def test_failed_execution_preflight_releases_only_its_claim(gateway, tmp_path, monkeypatch):
    _clock, planner, client, request, plan, execute = _case(gateway, tmp_path, monkeypatch)

    def unreadable(*_args):
        raise OSError("fixture preflight source disappeared")

    if gateway == "sync":
        monkeypatch.setattr(mutagen_client, "create_plan_fingerprint", unreadable)
    else:
        monkeypatch.setattr(client, "_daemon_fingerprint", unreadable)
    with pytest.raises(OSError, match="preflight source disappeared"):
        execute(plan)
    assert not client.commands
    assert planner.audit[-1].decision == "cancelled"
    retry = planner.prepare(request)
    planner.cancel(retry.plan_id)


@pytest.mark.parametrize("gateway", ["sync", "start"])
def test_native_completion_stays_with_its_original_planner(gateway, tmp_path, monkeypatch):
    _clock, planner, client, request, plan, execute = _case(gateway, tmp_path, monkeypatch)
    other = ActionPlanner(now=Clock())
    other_plan = _consent(other, request)
    client.on_dispatch = lambda: setattr(client, "action_planner", other)

    assert execute(plan)

    assert planner.audit[-1].decision == "finished"
    assert other.audit[-1].decision == "consented"
    assert other.audit[-1].plan_id == other_plan.plan_id
    other.cancel(other_plan.plan_id)


def test_rejected_native_replay_worker_shows_czech_claim_error(window, qapp, tmp_path, monkeypatch):
    _clock, planner, client, _request, plan, execute = _case("sync", tmp_path, monkeypatch)
    planner.cancel(plan.plan_id)
    shown, completed = [], []
    window.pool = QThreadPool()
    monkeypatch.setattr(command_controller, "active_language", lambda: "cs")
    monkeypatch.setattr(
        command_controller.QMessageBox,
        "critical",
        lambda _parent, title, message: shown.append((title, message)),
    )
    window.submit(
        lambda: execute(plan),
        lambda _result: pytest.fail("cancelled consent reached the success callback"),
        window.report_error,
        lambda: completed.append(True),
    )
    assert window.pool.waitForDone(5000)
    qapp.processEvents()

    assert completed == [True]
    assert shown == [
        ("Mutagen — chyba", "Plán akce už nelze spustit; zkontrolujte a potvrďte nový náhled.")
    ]
    assert not client.commands


@pytest.mark.parametrize("closed_state", ["cancelled", "finished", "expired"])
def test_project_replay_is_rejected_before_audit_staging_or_executor(tmp_path, closed_state):
    path = tmp_path / "mutagen.yml"
    path.write_text("sync:\n  app:\n    alpha: ./alpha\n    beta: ./beta\n", encoding="utf-8")
    project = plan_project_action(load_native_project(path), "start")
    clock = Clock()
    planner = ActionPlanner(now=clock)
    prepared = prepare_action_plan(project, planner)
    plan = planner.consent(
        prepared.plan_id,
        consent=True,
        current_preflight_fingerprint=prepared.preflight_fingerprint,
        typed_confirmation=prepared.typed_confirmation,
    )
    _retire(planner, plan, clock, closed_state)

    class NeverCalled:
        def run(self, *_args, **_kwargs):
            pytest.fail("replayed project reached the executor")

    with pytest.raises(ProjectActionError, match="ActionPlan"):
        execute_project_action(
            project,
            NeverCalled(),
            consent=True,
            audit_path=tmp_path / "actions.jsonl",
            action_planner=planner,
            action_plan=plan,
        )
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["mutagen.yml"]


@pytest.mark.parametrize("closed_state", ["cancelled", "finished", "expired"])
def test_replacement_replay_is_rejected_before_any_journal_or_backend_call(tmp_path, closed_state):
    clock = Clock()
    planner = ActionPlanner(now=clock)
    request, backend = replacement_case(planner)
    _retire(planner, request.plan, clock, closed_state)

    with pytest.raises(ActionPlanningError, match="ActionPlan"):
        replace_non_project_mutagen_session(
            request,
            SimpleNamespace(action_planner=planner),
            consent=True,
            audit=lambda _event: pytest.fail("replay wrote a replacement audit event"),
            journal_root=tmp_path / "journal",
        )

    assert not backend.commands
    assert not list(tmp_path.iterdir())


def test_replacement_replay_failure_does_not_finish_another_execution(tmp_path):
    planner = ActionPlanner(now=Clock())
    request, _backend = replacement_case(planner)
    execution = planner.claim_execution(request.plan)
    with pytest.raises(ActionPlanningError, match="not available for execution"):
        replace_non_project_mutagen_session(
            request,
            SimpleNamespace(action_planner=planner),
            consent=True,
            audit=lambda _event: pytest.fail("replay wrote an audit event"),
            journal_root=tmp_path / "journal",
        )
    assert planner.audit[-1].decision == "executing"
    assert not list(tmp_path.iterdir())
    planner.finish_execution(
        execution,
        verified_target_ids=request.plan.target_ids,
        outcome="owning invocation completed",
    )
