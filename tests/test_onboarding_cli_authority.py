"""Actual Finish/command context and shared planner with fake wizard controls."""

from __future__ import annotations

import ast
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from mutaui.adapters.settings import ConcurrentSettingsChange
from mutaui.services.action_planner import ActionPlanner, ActionRequest

ROOT = Path(__file__).resolve().parents[1]
CONTROLLERS = ROOT / "src/mutaui/ui/controllers"


def _class(file, name):
    tree = ast.parse((CONTROLLERS / file).read_text(encoding="utf-8"))
    return next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == name)


def _method(owner, name):
    return next(node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == name)


def _compile(node, scope):
    module = ast.Module(body=[node], type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), "<actual-onboarding-source>", "exec"), scope)
    return scope[node.name]


class _Control:
    def __init__(self, value=None):
        self.value = value
        self.visible = False

    def isChecked(self):
        return self.value

    def setChecked(self, value):
        self.value = value

    def setText(self, value):
        self.value = value

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False


class _Clock:
    value = 0.0

    def __call__(self):
        return self.value


class _Wizard:
    DialogCode = SimpleNamespace(Accepted=1, Rejected=0)

    def __init__(self, _parent):
        self.closed = []

    def done(self, result):
        self.closed.append(result)


def _fixture(*, candidate="resolved-B", pending=False, fail_write=False,
             initial=False, poll=False, language="en", conflict_stage=None):
    clock = _Clock()
    planner = ActionPlanner(now=clock, plan_ttl_seconds=5)
    prior = SimpleNamespace(binary="resolved-A", action_planner=planner)
    staged = None if candidate is None else SimpleNamespace(binary=candidate, action_planner=None)
    writes, messages, refreshes = [], [], []

    reviewed_path = Path("fixture-settings.json")
    revision = "fixture-reviewed-revision"
    def review(path, conf, *, demo):
        assert path == reviewed_path and demo is False
        if conflict_stage == "review":
            raise ConcurrentSettingsChange("synthetic stale memory")
        return dict(conf), revision

    def write(path, conf, *, expected_sha256):
        assert path == reviewed_path and expected_sha256 == revision
        if conflict_stage == "cas":
            raise ConcurrentSettingsChange("synthetic concurrent write")
        if fail_write:
            raise OSError("synthetic disk failure")
        writes.append(dict(conf))

    host = SimpleNamespace(
        client=prior, action_planner=planner, pending_action=pending,
        _onboarding_pending_client=staged, conf={"binary": "resolved-A", "keep": 42},
        onboarding_update_check=_Control(True), check_updates_on_startup=_Control(False),
        onboarding_save_error=_Control(), binary_edit=_Control("before"),
        statusBar=lambda: SimpleNamespace(showMessage=lambda *args: messages.append(args)),
        demo=False, snapshot=SimpleNamespace(sessions_stale=False),
        _version_cache=("old-version", 1.0, ""), _table_signatures={"old": "signature"},
        pending_poll=poll, _initial_refresh_pending=initial,
        refresh=lambda **kwargs: refreshes.append(kwargs),
    )
    onboarding = _class("onboarding_controller.py", "OnboardingMixin")
    finish = _compile(_method(onboarding, "complete_onboarding"), {
        "Any": Any, "get_settings_path": lambda: reviewed_path,
        "_load_reviewed_session_settings": review, "write_settings_if_unchanged": write,
        "ConcurrentSettingsChange": ConcurrentSettingsChange, "active_language": lambda: language,
        "translate_text": lambda text, _language: text, "isValid": lambda widget: True,
    })
    wizard_type = _compile(_class("onboarding_controller.py", "_OnboardingWizard"), {
        "QWizard": _Wizard, "QWidget": object, "Callable": Callable,
    })
    wizard = wizard_type(None, lambda: finish(host))
    command = _class("command_controller.py", "CommandExecutionMixin")
    run = _method(command, "run_command")
    context_node = _method(run, "context_current")
    options = ["reviewed"]
    context = _compile(context_node, {
        "self": host, "source_client": prior, "source_binary": prior.binary,
        "source_planner": planner, "source_options": tuple(options), "options": options,
    })
    return SimpleNamespace(
        host=host, planner=planner, clock=clock, prior=prior, staged=staged,
        wizard=wizard, writes=writes, messages=messages, refreshes=refreshes, context=context,
        finish=lambda: wizard.done(_Wizard.DialogCode.Accepted),
    )


def _plan(planner, action="sync_pause"):
    return planner.prepare(ActionRequest(
        action=action, target_ids=("reviewed-session",), argv=("reviewed",),
        preflight_fingerprint="fingerprint", capabilities=(action,),
    ))


def test_onboarding_finish_same_resolved_executable_preserves_pending_command():
    f = _fixture(candidate="resolved-A", pending=True)
    plan = _plan(f.planner)
    audit_before = f.planner.audit
    f.finish()
    assert f.wizard.closed == [1]
    assert f.host.client is f.prior and f.context()
    assert f.planner.audit == audit_before
    assert len(f.writes) == 1
    assert f.host.conf == {
        "binary": "resolved-A", "keep": 42, "onboarding_completed": True,
        "check_updates_on_startup": True,
    }
    assert f.host.check_updates_on_startup.value is True
    assert f.host.binary_edit.value == "resolved-A"
    assert not f.host.snapshot.sessions_stale
    assert f.refreshes == []
    f.planner.cancel(plan.plan_id)


def test_onboarding_finish_rejects_real_switch_while_command_pending_and_keeps_wizard():
    f = _fixture(pending=True)
    f.finish()
    assert f.wizard.closed == []
    assert f.host.client is f.prior and f.context()
    assert f.host._onboarding_pending_client is f.staged
    assert f.host.conf == {"binary": "resolved-A", "keep": 42}
    assert f.host.check_updates_on_startup.value is False
    assert f.writes == [] and f.refreshes == []
    assert f.host.onboarding_save_error.visible
    assert "active Mutagen action" in f.host.onboarding_save_error.value
    assert len(f.messages) == 1
    f.host.pending_action = False
    f.finish()  # explicit operator retry after the previous action ends.
    assert f.wizard.closed == [1]
    assert not f.host.onboarding_save_error.visible
    assert f.host.client is f.staged and not f.context()
    assert len(f.writes) == 1
    assert f.refreshes == [{"force": True}]


def test_onboarding_finish_claimed_plan_retains_lease_and_real_switch_only_after_receipt():
    f = _fixture()
    plan = _plan(f.planner)
    consent = f.planner.consent(
        plan.plan_id, consent=True, current_preflight_fingerprint="fingerprint"
    )
    execution = f.planner.claim_execution(consent)
    f.clock.value = 6.0
    f.finish()
    assert f.wizard.closed == [] and f.writes == []
    assert f.host.client is f.prior and f.context()
    assert f.planner.audit[-1].decision == "executing"
    f.planner.finish_execution(
        execution, verified_target_ids=plan.target_ids, outcome="fixture receipt"
    )
    f.finish()
    assert f.wizard.closed == [1] and len(f.writes) == 1
    assert f.host.client is f.staged and not f.context()
    assert f.host.client.action_planner is f.planner


def test_onboarding_idle_expired_or_readonly_plan_preserves_initial_refresh_contract():
    for initial, poll in ((True, False), (True, True), (False, False)):
        for mode in ("expired", "readonly"):
            f = _fixture(initial=initial, poll=poll)
            _plan(f.planner, action="sync_pause" if mode == "expired" else "refresh_status")
            if mode == "expired":
                f.clock.value = 5.0
            f.finish()
            assert f.wizard.closed == [1]
            assert f.host.client is f.staged and f.host.client.action_planner is f.planner
            assert not f.context()
            assert f.host.snapshot.sessions_stale
            assert f.host._version_cache == ("", 0.0, "")
            assert f.host._table_signatures == {}
            assert f.refreshes == ([] if initial and not poll else [{"force": True}])


def test_onboarding_without_new_cli_can_finish_preferences_while_pending():
    f = _fixture(candidate=None, pending=True)
    f.finish()
    assert f.wizard.closed == [1]
    assert f.host.client is f.prior and f.context()
    assert len(f.writes) == 1
    assert f.host.conf["onboarding_completed"]
    assert f.host.binary_edit.value == "before"
    assert f.refreshes == []


def test_onboarding_failed_write_keeps_wizard_and_old_authority():
    f = _fixture(fail_write=True)
    f.finish()
    assert f.wizard.closed == []
    assert f.host.client is f.prior and f.context()
    assert f.host.conf == {"binary": "resolved-A", "keep": 42}
    assert f.host._onboarding_pending_client is f.staged
    assert f.host.onboarding_save_error.visible
    assert "synthetic disk failure" in f.host.onboarding_save_error.value
    assert f.refreshes == []
    assert f.host.binary_edit.value == "before"


def test_onboarding_revision_conflicts_keep_draft_wizard_and_runtime_unchanged():
    for stage in ("review", "cas"):
        for language in ("en", "cs"):
            f = _fixture(conflict_stage=stage, language=language)
            f.finish()
            assert f.wizard.closed == []
            assert f.host.client is f.prior and f.context()
            assert f.host.conf == {"binary": "resolved-A", "keep": 42}
            assert f.host._onboarding_pending_client is f.staged
            assert f.host.onboarding_update_check.value is True
            assert f.host.check_updates_on_startup.value is False
            assert f.host.onboarding_save_error.visible
            expected_message = "Nastavení se změnilo" if language == "cs" else "Settings changed"
            assert expected_message in f.host.onboarding_save_error.value
            assert f.host.binary_edit.value == "before"
            assert not f.host.snapshot.sessions_stale
            assert f.host._version_cache == ("old-version", 1.0, "")
            assert f.host._table_signatures == {"old": "signature"}
            assert f.writes == [] and f.refreshes == []
            assert len(f.messages) == 1


def test_onboarding_refusal_localizes_and_cancel_does_not_save():
    f = _fixture(pending=True, language="cs")
    f.finish()
    assert f.host.onboarding_save_error.visible
    assert "Rozpracovaná nastavení nebyla uložena." in f.host.onboarding_save_error.value
    assert f.writes == [] and f.context()
    f.wizard.done(_Wizard.DialogCode.Rejected)
    assert f.wizard.closed == [0] and f.writes == []
