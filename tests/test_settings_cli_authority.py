"""Actual settings/controller and planner ownership with synthetic widgets; no Qt or CLI."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from mutaui.services.action_planner import ActionPlanner, ActionRequest

ROOT = Path(__file__).resolve().parents[1]
CONTROLLERS = ROOT / "src/mutaui/ui/controllers"


def _method(file: str, cls: str, name: str):
    tree = ast.parse((CONTROLLERS / file).read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == cls)
    return next(node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == name)


def _compile(node, scope):
    module = ast.Module(body=[node], type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), "<actual-settings-source>", "exec"), scope)
    return scope[node.name]


class _Input:
    def __init__(self, value):
        self.data = value

    def text(self):
        return self.data

    def value(self):
        return self.data

    def currentData(self):
        return self.data

    def isChecked(self):
        return self.data


class _Clock:
    value = 0.0

    def __call__(self):
        return self.value


def _plan(planner, action="sync_pause", target="exact-session"):
    return planner.prepare(ActionRequest(
        action=action, target_ids=(target,), argv=("reviewed", target),
        preflight_fingerprint="fingerprint", capabilities=(action,),
    ))


def _fixture(*, binary="alias-A", pending=False, fail_write=False, language="en"):
    clock = _Clock()
    planner = ActionPlanner(now=clock, plan_ttl_seconds=5)
    prior = SimpleNamespace(binary="resolved-A", action_planner=planner)
    calls = []
    writes = []
    errors = []

    def make_client(value, *, action_planner):
        resolved = {"alias-A": "resolved-A", "alias-A-other": "resolved-A", "alias-B": "resolved-B", "missing": ""}[value]
        return SimpleNamespace(binary=resolved, action_planner=action_planner)

    target = object()
    revision = "a" * 64

    def review(path, conf, *, demo):
        assert path is target and not demo
        return dict(conf), revision

    def write(path, conf, *, expected_sha256):
        assert path is target and expected_sha256 == revision
        if fail_write:
            raise OSError("synthetic write failure")
        writes.append(dict(conf))

    def message(*args):
        errors.append(args[-1])

    window = SimpleNamespace(
        binary_edit=_Input(binary), client=prior, action_planner=planner,
        pending_action=pending, demo=False, conf={"binary": "alias-A", "theme": "light"},
        adaptive_policy=SimpleNamespace(),
        poll_backoff=SimpleNamespace(observe=lambda value: calls.append(("backoff", value))),
        snapshot=SimpleNamespace(sessions_stale=False),
        apply_theme=lambda value: calls.append(("theme", value)),
        apply_ui_language=lambda value: calls.append(("language", value)),
        update_polling_mode=lambda: calls.append(("polling",)),
        _version_cache=("old-version", 1.0, ""),
        _table_signatures={"old": "signature"},
        add_log=lambda value: calls.append(("log", value)),
        refresh=lambda **kwargs: calls.append(("refresh", kwargs)),
    )
    fields = {
        "interval": 4, "metric_interval": 2, "eco_tray": True, "tray": True,
        "alert": True, "adaptive": False, "fast_interval": 2, "idle_interval": 10,
        "quiet_after": 15, "new_sync_profile": "default", "theme": "dark", "language": "cs",
    }
    for key, value in fields.items():
        setattr(window, key + "_input", _Input(value))

    save = _compile(_method("settings_bundle_controller.py", "SettingsBundleMixin", "save_settings"), {
        "Any": Any, "MutagenClient": make_client, "settings_path": lambda: target,
        "_load_reviewed_session_settings": review, "write_settings_if_unchanged": write,
        "ConcurrentSettingsChange": type("ConcurrentSettingsChange", (Exception,), {}),
        "QMessageBox": SimpleNamespace(warning=message, critical=message),
        "translate_text": lambda text, _language: text, "active_language": lambda: language,
    })
    run = _method("command_controller.py", "CommandExecutionMixin", "run_command")
    context_node = next(
        node for node in run.body if isinstance(node, ast.FunctionDef) and node.name == "context_current"
    )
    options = ["reviewed-option"]
    context = _compile(context_node, {
        "self": window, "source_client": prior, "source_binary": prior.binary,
        "source_planner": planner, "source_options": tuple(options), "options": options,
    })
    return SimpleNamespace(
        window=window, planner=planner, clock=clock, prior=prior, writes=writes,
        calls=calls, errors=errors, save=lambda: save(window), context=context,
    )


def test_same_resolved_executable_preserves_queued_command_and_saves_cosmetics():
    f = _fixture(binary="alias-A-other", pending=True)
    plan = _plan(f.planner)
    audit_before = f.planner.audit
    f.save()
    assert f.window.client is f.prior
    assert f.context(), "the real queued-command identity check must remain valid"
    assert f.planner.audit == audit_before
    assert len(f.writes) == 1
    assert f.window.conf["binary"] == "alias-A-other"
    assert f.window.conf["theme"] == "dark"
    assert f.window.conf["language"] == "cs"
    assert not f.window.snapshot.sessions_stale
    assert f.errors == []
    f.planner.cancel(plan.plan_id)


def test_real_executable_switch_during_pending_preflight_leaves_draft_and_scope_intact():
    f = _fixture(binary="alias-B", pending=True)
    f.save()
    assert f.window.client is f.prior and f.context()
    assert f.window.binary_edit.text() == "alias-B"
    assert f.window.conf == {"binary": "alias-A", "theme": "light"}
    assert f.writes == [] and f.calls == []
    assert len(f.errors) == 1 and "active Mutagen action" in f.errors[0]
    assert f.window.pending_action is True


def test_planned_consented_and_claimed_mutations_block_switch_until_original_owner_finishes():
    for stage in ("planned", "consented", "executing"):
        f = _fixture(binary="alias-B")
        plan = _plan(f.planner)
        if stage != "planned":
            plan = f.planner.consent(
                plan.plan_id, consent=True, current_preflight_fingerprint="fingerprint"
            )
        if stage == "executing":
            execution = f.planner.claim_execution(plan)
            f.clock.value = 6.0  # executing claims do not expire or release authority.
        f.save()
        assert f.window.client is f.prior and f.context()
        assert f.writes == [] and f.calls == []
        assert len(f.errors) == 1
        if stage == "executing":
            f.planner.finish_execution(
                execution, verified_target_ids=plan.target_ids, outcome="synthetic receipt"
            )
        else:
            f.planner.cancel(plan.plan_id)
        f.save()
        assert len(f.writes) == 1
        assert f.window.client.binary == "resolved-B"
        assert not f.context()
        assert f.window.snapshot.sessions_stale


def test_expired_review_and_readonly_plan_do_not_block_idle_switch():
    for stage in ("planned", "consented", "readonly"):
        f = _fixture(binary="alias-B")
        if stage == "readonly":
            _plan(f.planner, action="refresh_status")
        else:
            plan = _plan(f.planner)
            if stage == "consented":
                f.planner.consent(
                    plan.plan_id, consent=True, current_preflight_fingerprint="fingerprint"
                )
            f.clock.value = 5.0
        f.save()
        assert f.window.client.binary == "resolved-B"
        assert len(f.writes) == 1 and f.errors == []
        assert f.window.snapshot.sessions_stale


def test_failed_settings_write_and_invalid_executable_leave_previous_context():
    for binary, fail_write in (("alias-B", True), ("missing", False)):
        f = _fixture(binary=binary, fail_write=fail_write)
        f.save()
        assert f.window.client is f.prior and f.context()
        assert f.writes == [] and f.calls == []
        assert len(f.errors) == 1
        assert f.window.conf == {"binary": "alias-A", "theme": "light"}


def test_idle_real_switch_and_return_cannot_reauthorize_the_original_client():
    f = _fixture(binary="alias-B")
    f.save()
    b = f.window.client
    f.window.binary_edit.data = "alias-A"
    f.save()
    assert len(f.writes) == 2 and f.errors == []
    assert b.binary == "resolved-B"
    assert f.window.client.binary == "resolved-A"
    assert f.window.client is not f.prior and not f.context()
    assert f.window.snapshot.sessions_stale
    assert [call for call in f.calls if call[0] == "refresh"] == [
        ("refresh", {"force": True}), ("refresh", {"force": True}),
    ]


def test_same_resolved_executable_does_not_consult_or_expire_planner():
    f = _fixture()
    plan = _plan(f.planner)
    f.clock.value = 6.0
    before = f.planner.audit
    f.save()
    assert f.window.client is f.prior and f.context()
    assert f.planner.audit == before
    assert f.planner.has_active_mutations() is False
    assert f.planner.audit[-1].decision == "stale"
    assert f.planner.audit[-1].plan_id == plan.plan_id


def test_active_executable_switch_warning_localizes_without_saving():
    f = _fixture(binary="alias-B", pending=True, language="cs")
    f.save()
    assert len(f.errors) == 1
    assert "Rozpracovaná nastavení nebyla uložena." in f.errors[0]
    assert f.writes == [] and f.context()
