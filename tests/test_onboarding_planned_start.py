"""Actual onboarding action and daemon planner path with synthetic controls and CLI."""

from __future__ import annotations

import ast
import sys
import threading
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from mutaui.services.action_planner import (
    ActionPlan, ActionPlanner, ActionPlanningError, ActionRequest,
)

ROOT = Path(__file__).resolve().parents[1]
CONTROLLER = ROOT / "src/mutaui/ui/controllers/onboarding_controller.py"
ADAPTER = ROOT / "src/mutaui/adapters/mutagen_client.py"


def _compile(nodes, scope):
    module = ast.Module(
        body=ast.parse("from __future__ import annotations").body + nodes, type_ignores=[]
    )
    exec(compile(ast.fix_missing_locations(module), "<actual-onboarding-source>", "exec"), scope)


def _class(path, name):
    return next(
        node for node in ast.parse(path.read_text(encoding="utf-8")).body
        if isinstance(node, ast.ClassDef) and node.name == name
    )


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)

    def emit(self, value):
        for slot in tuple(self.slots):
            slot(value)


class _Wizard:
    def __init__(self):
        self.finished = _Signal()
        self.visible = True

    def isVisible(self):
        return self.visible

    def close(self):
        self.visible = False
        self.finished.emit(0)


class _Control:
    def __init__(self):
        self.enabled = True
        self.text = ""

    def setEnabled(self, value):
        self.enabled = value

    def setText(self, value):
        self.text = value


class _Clock:
    value = 0.0

    def __call__(self):
        return self.value


class _Client:
    def __init__(self, planner, binary="synthetic-A"):
        self.binary = binary
        self.action_planner = planner
        self.commands = []
        self.fingerprints = []
        self.running = False
        self.fingerprint_hook = None
        self.command_hook = None
        self.failed_start = False

    def _daemon_target_id(self):
        return "daemon:" + self.binary

    def _daemon_fingerprint(self, action):
        self.fingerprints.append(action)
        if self.fingerprint_hook:
            result = self.fingerprint_hook(len(self.fingerprints))
            if result is not None:
                return result
        return "fixture-fingerprint"

    def _daemon_state(self):
        return self.running

    def command(self, args, **kwargs):
        self.commands.append((tuple(args), kwargs))
        if self.command_hook:
            self.command_hook()
        if not self.failed_start:
            self.running = True
        return "synthetic output"


def _client_methods():
    adapter = _class(ADAPTER, "MutagenClient")
    names = {
        "prepare_daemon_plan", "preflight_daemon_request", "consent_action_plan",
        "_execute_planned_daemon", "execute",
    }
    error = _class(ADAPTER, "MutagenError")
    scope = dict(
        ActionRequest=ActionRequest, ActionPlan=ActionPlan, ActionPlanningError=ActionPlanningError,
        sys=sys, read_registration=lambda _binary: ("unsupported", ""),
    )
    _compile([error] + [n for n in adapter.body if isinstance(n, ast.FunctionDef) and n.name in names], scope)
    for name in names:
        setattr(_Client, name, scope[name])


def _fixture(*, pending=False, fail_submit=False, language="en"):
    _client_methods()
    clock = _Clock()
    planner = ActionPlanner(now=clock)
    wizard = _Wizard()
    client = _Client(planner)
    submissions = []
    refreshes = []
    controls = []
    local_tests = []
    class_host = _class(CONTROLLER, "OnboardingMixin")
    selected = {
        "_begin_onboarding_daemon_action", "_onboarding_callback",
        "start_onboarding_daemon", "run_onboarding_local_test",
    }
    class_host.body = [
        n for n in class_host.body
        if not isinstance(n, ast.FunctionDef) or n.name in selected
    ]
    tree = ast.parse(CONTROLLER.read_text(encoding="utf-8"))
    update = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                  and n.name == "_update_onboarding_daemon_actions")
    scope = {
        "Any": Any, "Callable": Callable, "MutagenClient": _Client, "QWizard": _Wizard,
        "UpdateCheckResult": object, "threading": threading, "suppress": suppress,
        "isValid": lambda widget: widget is not None, "active_language": lambda: language,
        "translate_text": lambda text, _language: text,
        "set_localized_text": lambda control, en, czech=None: control.setText(
            czech if language == "cs" and czech is not None else en
        ),
        "run_isolated_local_sync_test": lambda selected_client: (
            local_tests.append(selected_client) or "synthetic local test"
        ),
    }
    _compile([update, class_host], scope)
    host = scope["OnboardingMixin"]()
    host.onboarding_wizard = wizard
    host.client = client
    host._onboarding_pending_client = None
    host.action_planner = planner
    host.pending_action = pending
    host.demo = False
    host._shutdown_pending = False
    host.onboarding_test_status = _Control()
    host.onboarding_local_test_button = _Control()
    host.onboarding_start_daemon_button = _Control()
    host._refresh_command_controls = lambda: controls.append(host.pending_action)

    def submit(work, result, on_error=None, on_done=None):
        if fail_submit:
            raise RuntimeError("synthetic dispatch failure")
        submissions.append((work, result, on_error, on_done))

    host.submit = submit
    return SimpleNamespace(
        host=host, planner=planner, clock=clock, client=client, wizard=wizard,
        submissions=submissions, refreshes=refreshes, controls=controls, local_tests=local_tests,
    )


def _receive(task):
    work, result, error, done = task
    try:
        try:
            value = work()
        except RuntimeError as exc:
            error(str(exc))
            return str(exc)
        else:
            result(value)
            return None
    finally:
        done()


def _plan(planner):
    return planner.prepare(ActionRequest(
        action="sync_pause", target_ids=("session",), argv=("sync", "pause", "session"),
        preflight_fingerprint="fixture", capabilities=("sync_pause",),
    ))


def test_onboarding_start_uses_exact_existing_plan_and_one_native_invocation():
    f = _fixture()
    f.host.start_onboarding_daemon()
    f.host.start_onboarding_daemon()
    f.host.run_onboarding_local_test()
    assert len(f.submissions) == 1
    assert f.host.pending_action
    work, result, error, done = f.submissions[0]
    assert work() == "synthetic output"
    assert [a.decision for a in f.planner.audit] == ["planned", "consented", "executing", "finished"]
    assert f.planner.audit[-1].target_ids == ("daemon:synthetic-A",)
    assert f.client.commands == [(("daemon", "start"), {"timeout": 40})]
    assert f.client.fingerprints == ["start", "start"]
    try:
        work()
    except RuntimeError:
        pass
    else:
        raise AssertionError("same action worker ran twice")
    assert len(f.client.commands) == 1
    result("synthetic output")
    done()
    assert not f.host.pending_action
    assert f.host._onboarding_daemon_pending is None
    assert f.controls == [True, False]
    assert f.host.onboarding_test_status.text == "Mutagen daemon started successfully."


def test_ordinary_pending_or_existing_planner_mutation_refuses_before_work():
    for pending in (True, False):
        f = _fixture(pending=pending)
        if not pending:
            plan = _plan(f.planner)
        f.host.start_onboarding_daemon()
        assert f.submissions == [] and f.client.commands == []
        assert f.host.onboarding_test_status.text == (
            "Finish the active Mutagen action before starting the daemon."
        )
        assert f.host.pending_action is pending
        if not pending:
            f.planner.cancel(plan.plan_id)


def test_closed_or_reselected_or_foreign_planner_before_worker_never_prepares_or_starts():
    for change in (
        lambda f: f.wizard.close(),
        lambda f: setattr(f.host, "_onboarding_pending_client", _Client(f.planner, "synthetic-B")),
        lambda f: setattr(f.host, "_onboarding_test_seq", f.host._onboarding_test_seq + 1),
        lambda f: setattr(f.host, "action_planner", ActionPlanner(now=f.clock)),
        lambda f: setattr(f.host, "_shutdown_pending", True),
    ):
        f = _fixture()
        f.host.start_onboarding_daemon()
        change(f)
        assert _receive(f.submissions[0])
        assert f.client.fingerprints == [] and f.client.commands == []
        assert f.planner.audit == ()
        assert not f.host.pending_action and f.host._onboarding_daemon_pending is None


def test_selection_changes_after_preflight_release_only_unclaimed_plan():
    f = _fixture()
    def change(_attempt):
        f.host._onboarding_test_seq += 1
    f.client.fingerprint_hook = change
    f.host.start_onboarding_daemon()
    assert _receive(f.submissions[0])
    assert f.client.fingerprints == ["start"] and f.client.commands == []
    assert [a.decision for a in f.planner.audit] == ["planned", "cancelled"]
    assert not f.planner.has_active_mutations() and not f.host.pending_action


def test_selection_changes_after_consent_release_only_unclaimed_plan():
    f = _fixture()
    consent = f.client.consent_action_plan
    def change(plan, **kwargs):
        result = consent(plan, **kwargs)
        f.host._onboarding_test_seq += 1
        return result
    f.client.consent_action_plan = change
    f.host.start_onboarding_daemon()
    assert _receive(f.submissions[0])
    assert f.client.commands == []
    assert [a.decision for a in f.planner.audit] == ["planned", "consented", "cancelled"]
    assert not f.planner.has_active_mutations() and not f.host.pending_action


def test_native_fingerprint_change_or_unverified_postcheck_never_retries():
    for changed in (True, False):
        f = _fixture()
        if changed:
            f.client.fingerprint_hook = lambda n: "changed" if n == 2 else None
        else:
            f.client.failed_start = True
        f.host.start_onboarding_daemon()
        assert _receive(f.submissions[0])
        assert len(f.client.commands) == (0 if changed else 1)
        assert [a.decision for a in f.planner.audit] == ["planned", "consented", "executing", "stale"]
        assert not f.planner.has_active_mutations() and not f.host.pending_action
        assert len(f.submissions) == 1


def test_close_after_native_admission_does_not_cancel_real_plan_or_update_reopened_wizard():
    f = _fixture()
    def close():
        f.wizard.close()
        f.host.onboarding_wizard = _Wizard()
        f.host._onboarding_test_seq += 1
    f.client.command_hook = close
    f.host.start_onboarding_daemon()
    task = f.submissions[0]
    assert _receive(task) is None
    assert len(f.client.commands) == 1
    assert f.planner.audit[-1].decision == "finished"
    assert not f.host.pending_action
    assert f.host.onboarding_test_status.text == "The local test has not run yet."
    f.client.command_hook = None
    f.host._onboarding_pending_client = _Client(f.planner, "synthetic-B")
    f.host._onboarding_test_seq += 1
    f.host.start_onboarding_daemon()
    assert f.host.pending_action and len(f.submissions) == 2
    task[3]()
    assert f.host.pending_action  # duplicate old terminal cannot release successor.
    assert _receive(f.submissions[1]) is None


def test_submit_failure_releases_both_gates_and_preserves_no_native_command():
    f = _fixture(fail_submit=True)
    try:
        f.host.start_onboarding_daemon()
    except RuntimeError as exc:
        assert "synthetic dispatch failure" in str(exc)
    else:
        raise AssertionError("expected setup failure")
    assert f.host._onboarding_daemon_pending is None and not f.host.pending_action
    assert f.client.commands == [] and f.planner.audit == ()
    assert f.host.onboarding_start_daemon_button.enabled


def test_isolated_local_test_remains_available_during_ordinary_pending_action():
    f = _fixture(pending=True)
    f.host.run_onboarding_local_test()
    assert len(f.submissions) == 1
    assert _receive(f.submissions[0]) is None
    assert f.local_tests == [f.client]
    assert f.host.pending_action
    assert f.client.commands == [] and f.planner.audit == ()
