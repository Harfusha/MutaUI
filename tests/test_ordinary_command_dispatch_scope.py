"""Source-derived ordinary queued-command tests with fake native client; no Qt or CLI."""

import ast
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace


def source_tree():
    source = Path(__file__).resolve().parents[1] / "src/mutaui/ui/controllers/command_controller.py"
    return ast.parse(source.read_text(encoding="utf-8"))


def nested(parent, name):
    return next(node for node in parent.body if isinstance(node, ast.FunctionDef) and node.name == name)


def compile_nodes(nodes, scope):
    module = ast.Module(body=nodes, type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), "<actual-command-source>", "exec"), scope)


def fixture(*, combined=False, language="en", on_execute=None):
    tree = source_tree()
    mixin = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "CommandExecutionMixin")
    run = nested(mixin, "run_command")
    confirm = nested(mixin, "_confirm_prepared_command")
    source_client = SimpleNamespace(binary="synthetic-cli-A")
    source_planner = object()
    reservation = object()
    window = SimpleNamespace(client=source_client, action_planner=source_planner, demo=False,
        _shutdown_pending=False, _command_execution_token=reservation)
    options = ["synthetic-option"]
    calls, cancelled = [], []
    source_scope = {
        "self": window, "source_client": source_client, "source_binary": source_client.binary,
        "source_planner": source_planner, "source_options": tuple(options), "options": options,
    }
    compile_nodes([nested(run, "context_current")], source_scope)

    class Client:
        def execute(self, *args, **kwargs):
            calls.append((args, kwargs))
            if on_execute:
                on_execute(window, args)
            return "synthetic-output"

    register_plan = object() if combined else None
    main_plan = object() if combined else None
    scope = {
        "self": window, "reservation": reservation, "context_current": source_scope["context_current"],
        "active_language": lambda: language, "client": Client(),
        "kind": "daemon" if combined else "sync",
        "action": "start" if combined else "pause",
        "target": "" if combined else "exact-session",
        "options": options, "register_plan": register_plan,
        "daemon_plan": main_plan, "create_plan": None,
        "expected_preflight_fingerprint": "reviewed-fingerprint",
        "cancel_open_plans": lambda: cancelled.append(True),
    }
    functions = [node for node in confirm.body if isinstance(node, ast.FunctionDef)
                 and node.name in {"dispatch_current", "do"}]
    compile_nodes(functions, scope)
    return SimpleNamespace(window=window, options=options, calls=calls, cancelled=cancelled,
        worker=scope["do"], register_plan=register_plan, main_plan=main_plan)


def fails(worker):
    try:
        worker()
    except RuntimeError as error:
        return str(error)
    raise AssertionError("stale dispatch unexpectedly ran")


def test_queued_settings_binary_or_owner_change_does_not_dispatch():
    for change in (
        lambda f: setattr(f.window, "client", SimpleNamespace(binary="synthetic-cli-B")),
        lambda f: setattr(f.window, "action_planner", object()),
        lambda f: setattr(f.window, "_command_execution_token", object()),
        lambda f: setattr(f.window, "_shutdown_pending", True),
        lambda f: setattr(f.window, "demo", True),
        lambda f: f.options.append("not-reviewed"),
    ):
        f = fixture()
        change(f)
        assert "No action was submitted" in fails(f.worker)
        assert f.calls == []
        assert f.cancelled == [True]


def test_current_ordinary_command_and_already_dispatched_receipt():
    def change_during_dispatch(window, args):
        window.client = SimpleNamespace(binary="synthetic-cli-B")

    f = fixture(on_execute=change_during_dispatch)
    assert f.worker() == "synthetic-output"
    assert f.calls == [(("sync", "pause", "exact-session", ["synthetic-option"]), {
        "operator_consent": True, "expected_preflight_fingerprint": "reviewed-fingerprint", "action_plan": None,
    })]
    assert f.cancelled == [], "already-dispatched verified work is not cancelled or reported as never submitted"


def test_combined_registration_and_main_action_keep_exact_order_and_partial_truth():
    normal = fixture(combined=True)
    assert normal.worker() == "synthetic-output"
    assert [args[:2] for args, _ in normal.calls] == [("daemon", "register"), ("daemon", "start")]
    assert normal.calls[0][1]["action_plan"] is normal.register_plan
    assert normal.calls[1][1]["action_plan"] is normal.main_plan
    assert normal.cancelled == []

    def change_after_registration(window, args):
        if args[:2] == ("daemon", "register"):
            window.client = SimpleNamespace(binary="synthetic-cli-B")

    f = fixture(combined=True, on_execute=change_after_registration)
    message = fails(f.worker)
    assert "registration completed" in message and "remaining action was not submitted" in message
    assert [args[:2] for args, _ in f.calls] == [("daemon", "register")]
    assert f.cancelled == [True]


def test_combined_registration_failure_and_czech_context_message():
    def failed_registration(window, args):
        raise RuntimeError("synthetic registration failed")

    f = fixture(combined=True, on_execute=failed_registration)
    assert fails(f.worker) == "synthetic registration failed"
    assert [args[:2] for args, _ in f.calls] == [("daemon", "register")]
    assert f.cancelled == [True]
    stale = fixture(language="cs")
    stale.window.client = SimpleNamespace(binary="synthetic-cli-B")
    assert "Akce nebyla spuštěna" in fails(stale.worker)
    assert stale.calls == []


def test_unused_plan_reservation_release_does_not_reopen_completed_claim():
    tree = source_tree()
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "_CommandPlanReservation")
    scope = {"dataclass": dataclass, "field": field, "ActionPlanner": object,
             "ActionPlan": object, "ActionRequest": object, "suppress": suppress}
    compile_nodes([cls], scope)
    attempts = []

    class Planner:
        def cancel(self, plan_id):
            attempts.append(plan_id)
            if plan_id == "already-registered":
                raise ValueError("synthetic completed claim")

    reservation = scope["_CommandPlanReservation"](Planner())
    reservation.plan_ids.extend(["already-registered", "unused-main"])
    reservation.cancel()
    assert attempts == ["unused-main", "already-registered"]
    assert reservation.plan_ids == []
