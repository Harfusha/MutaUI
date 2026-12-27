"""Exercise the actual MCP session-detail tool body with fake operator consent and native snapshots."""

import ast
import asyncio
import copy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal


class SyntheticMutagenError(Exception):
    pass


class FakeNative:
    def __init__(self):
        self.rows = [{"identifier": "exact-A", "source": "synthetic-old", "name": "alpha"}]
        self.incomplete = False
        self.error = None
        self.calls = []

    def list_sessions_checked(self, kind):
        self.calls.append(kind)
        if self.error:
            raise self.error
        return SimpleNamespace(
            sessions=copy.deepcopy(self.rows), incomplete=self.incomplete, rejected_count=3
        )


class Consent:
    def __init__(self, *, capability=True, approve=True, change=None):
        self.session = SimpleNamespace(check_client_capability=lambda required: capability)
        self.approve = approve
        self.change = change
        self.prompts = []

    async def elicit(self, prompt, schema):
        self.prompts.append(prompt)
        if self.change:
            self.change()
        return SimpleNamespace(
            action="accept" if self.approve else "decline",
            data=SimpleNamespace(approve=self.approve),
        )


def actual_tool(native):
    source = Path(__file__).resolve().parents[1] / "src/mutaui/mcp_server.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    function = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "get_session_details"
    )
    function.decorator_list = []
    module = ast.Module(body=[function], type_ignores=[])

    async def to_thread(fn, *args):
        return fn(*args)

    scope = {
        "Literal": Literal, "Context": object, "Any": Any,
        "ClientCapabilities": lambda **kwargs: kwargs, "ElicitationCapability": object,
        "_ActionConsent": object, "MutagenError": SyntheticMutagenError,
        "asyncio": SimpleNamespace(to_thread=to_thread),
        "json": json, "mutagen": native,
    }
    exec(compile(ast.fix_missing_locations(module), str(source), "exec"), scope)
    return scope["get_session_details"]


def test_rejected_and_declined_requests_do_not_read_native_details():
    native = FakeNative()
    tool = actual_tool(native)
    ctx = Consent()
    for identifier in ("", " exact-A", "exact-A ", "-flag"):
        result = asyncio.run(tool("sync", identifier, ctx))
        assert result["status"] == "rejected"
    assert ctx.prompts == []
    unavailable = Consent(capability=False)
    assert asyncio.run(tool("sync", "exact-A", unavailable))["status"] == "rejected"
    assert unavailable.prompts == []
    declined = Consent(approve=False)
    assert asyncio.run(tool("sync", "exact-A", declined))["status"] == "cancelled"
    assert len(declined.prompts) == 1
    assert native.calls == []


def test_pending_consent_does_not_read_then_uses_exact_current_row():
    native = FakeNative()
    tool = actual_tool(native)

    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()

        class DeferredConsent(Consent):
            async def elicit(self, prompt, schema):
                self.prompts.append(prompt)
                started.set()
                await release.wait()
                return SimpleNamespace(action="accept", data=SimpleNamespace(approve=True))

        ctx = DeferredConsent()
        request = asyncio.create_task(tool("forward", "exact-A", ctx))
        try:
            await started.wait()
            assert native.calls == [], "reading private details must wait for consent"
            native.rows = [
                {"identifier": "foreign", "source": "synthetic-foreign"},
                {"identifier": "exact-A", "source": "synthetic-current", "name": "alpha"},
            ]
        finally:
            release.set()
        result = await request
        assert native.calls == ["forward"]
        assert len(ctx.prompts) == 1 and "exact-A" in ctx.prompts[0] and "forward" in ctx.prompts[0]
        assert result == {
            "status": "ok", "kind": "forward", "identifier": "exact-A",
            "sensitive_data_included": True,
            "session": {"identifier": "exact-A", "source": "synthetic-current", "name": "alpha"},
        }

    asyncio.run(scenario())


def test_approval_scope_does_not_return_stale_or_foreign_session():
    def missing(n):
        n.rows = [{"identifier": "foreign", "name": "alpha"}]

    def ambiguous(n):
        n.rows = [{"identifier": "exact-A"}, {"identifier": "exact-A"}]

    def incomplete(n):
        n.incomplete = True

    def unavailable(n):
        n.error = SyntheticMutagenError("synthetic native unavailable")

    for change, status in (
        (missing, "not_found"), (ambiguous, "ambiguous"),
        (incomplete, "incomplete"), (unavailable, "unavailable"),
    ):
        native = FakeNative()
        ctx = Consent(change=lambda: change(native))
        result = asyncio.run(actual_tool(native)("sync", "exact-A", ctx))
        assert result["status"] == status
        assert "session" not in result and "sensitive_data_included" not in result
        assert native.calls == ["sync"]
        assert len(ctx.prompts) == 1
        if status == "incomplete":
            assert result["rejected_entries"] == 3


def test_current_approved_payload_keeps_serialization_and_size_limits():
    for payload, expected in (
        ("z" * (256 * 1024), "rejected"),
        (object(), "unavailable"),
    ):
        native = FakeNative()

        def change():
            native.rows = [{"identifier": "exact-A", "details": payload}]

        result = asyncio.run(actual_tool(native)("sync", "exact-A", Consent(change=change)))
        assert result["status"] == expected
        assert "session" not in result
        assert native.calls == ["sync"]
