from types import SimpleNamespace

import pytest

from mutaui.services.conflict_session_guard import PausedConflictError, with_paused_conflict_session


class FakeClient:
    def __init__(self, *, paused=False):
        self.row = {"identifier": "sync-exact", "paused": paused, "alpha": {"path": "a"}}
        self.incomplete = False
        self.calls = []

    def list_sessions_checked(self, area):
        assert area == "sync"
        return SimpleNamespace(incomplete=self.incomplete, sessions=[dict(self.row)])

    def session_preflight_fingerprint(self, rows):
        return repr(rows)

    def execute(self, area, action, identifier, **kwargs):
        self.calls.append((area, action, identifier, kwargs))
        self.row["paused"] = True


def test_guard_pauses_exact_session_before_operation():
    client = FakeClient()
    scope_checks = []

    def operation(_require_paused):
        assert client.row["paused"] is True
        return "written"

    result = with_paused_conflict_session(
        client,
        "sync-exact",
        "APPLY sync-exact",
        True,
        lambda listing: scope_checks.append(listing),
        operation,
        expected_fingerprint=client.session_preflight_fingerprint([client.row]),
    )
    assert result == "written"
    assert len(scope_checks) == 3
    assert [(area, action, identifier) for area, action, identifier, _ in client.calls] == [
        ("sync", "pause", "sync-exact")
    ]
    assert client.row["paused"] is True


def test_guard_refuses_session_changed_after_preview():
    client = FakeClient()
    calls = []
    with pytest.raises(PausedConflictError):
        with_paused_conflict_session(
            client,
            "sync-exact",
            "APPLY sync-exact",
            True,
            lambda _: None,
            lambda _require_paused: calls.append("called"),
            expected_fingerprint="stale",
        )
    assert not calls
    assert not client.calls


def test_guard_refuses_duplicate_unrelated_session_ids():
    client = FakeClient()
    client.list_sessions_checked = lambda _area: SimpleNamespace(
        incomplete=False,
        sessions=[dict(client.row), {"identifier": "other"}, {"identifier": "other"}],
    )
    operations = []
    with pytest.raises(PausedConflictError):
        with_paused_conflict_session(
            client,
            "sync-exact",
            "APPLY sync-exact",
            True,
            lambda _: None,
            lambda _require_paused: operations.append(True),
            expected_fingerprint=client.session_preflight_fingerprint([client.row]),
        )
    assert not client.calls
    assert not operations


@pytest.mark.parametrize("failure", ["incomplete", "missing", "invalid"])
def test_guard_refuses_incomplete_session_listing_before_pause(failure):
    client = FakeClient()
    sessions = [] if failure == "missing" else [dict(client.row)]
    if failure == "invalid":
        sessions.append({"identifier": None})
    client.list_sessions_checked = lambda _area: SimpleNamespace(
        incomplete=failure == "incomplete", sessions=sessions
    )
    operations = []
    with pytest.raises(PausedConflictError):
        with_paused_conflict_session(
            client,
            "sync-exact",
            "APPLY sync-exact",
            True,
            lambda _: None,
            lambda _require_paused: operations.append(True),
            expected_fingerprint=client.session_preflight_fingerprint([client.row]),
        )
    assert not client.calls
    assert not operations


def test_guard_keeps_pause_when_native_pause_result_is_unknown():
    client = FakeClient()
    operations = []

    def uncertain_pause(_area, _action, _identifier, **_kwargs):
        client.row["paused"] = True
        raise TimeoutError("response lost")

    client.execute = uncertain_pause
    with pytest.raises(PausedConflictError, match="unverified"):
        with_paused_conflict_session(
            client,
            "sync-exact",
            "APPLY sync-exact",
            True,
            lambda _: None,
            lambda _require_paused: operations.append(True),
            expected_fingerprint=client.session_preflight_fingerprint([client.row]),
        )
    assert client.row["paused"] is True
    assert not operations


def test_guard_reports_incomplete_listing_after_operation():
    client = FakeClient()

    def operation(_require_paused):
        client.incomplete = True
        return "written"

    with pytest.raises(PausedConflictError, match="complete sync"):
        with_paused_conflict_session(
            client,
            "sync-exact",
            "APPLY sync-exact",
            True,
            lambda _: None,
            operation,
            expected_fingerprint=client.session_preflight_fingerprint([client.row]),
        )
    assert client.row["paused"] is True


def test_guard_keeps_existing_pause_and_never_resumes_on_error():
    client = FakeClient(paused=True)

    def fail(_require_paused):
        raise RuntimeError("write uncertain")

    with pytest.raises(RuntimeError, match="uncertain"):
        with_paused_conflict_session(
            client,
            "sync-exact",
            "APPLY sync-exact",
            True,
            lambda _: None,
            fail,
            expected_fingerprint=client.session_preflight_fingerprint([client.row]),
        )
    assert client.calls == []
    assert client.row["paused"] is True


def test_guard_keeps_new_pause_on_operation_failure():
    client = FakeClient()

    def fail(_require_paused):
        raise RuntimeError("write uncertain")

    with pytest.raises(RuntimeError, match="uncertain"):
        with_paused_conflict_session(
            client,
            "sync-exact",
            "APPLY sync-exact",
            True,
            lambda _: None,
            fail,
            expected_fingerprint=client.session_preflight_fingerprint([client.row]),
        )
    assert [action for _, action, _, _ in client.calls] == ["pause"]
    assert client.row["paused"] is True


def test_guard_reports_session_resumed_during_operation():
    client = FakeClient()

    def concurrent_resume(_require_paused):
        client.row["paused"] = False

    with pytest.raises(PausedConflictError, match="pause changed"):
        with_paused_conflict_session(
            client,
            "sync-exact",
            "APPLY sync-exact",
            True,
            lambda _: None,
            concurrent_resume,
            expected_fingerprint=client.session_preflight_fingerprint([client.row]),
        )
    assert [action for _, action, _, _ in client.calls] == ["pause"]


@pytest.mark.parametrize(
    "reason",
    ["consent", "phrase", "unknown_pause", "unconfirmed_pause", "changed_session", "scope"],
)
def test_guard_refuses_uncertain_state_without_running_operation(reason):
    client = FakeClient()
    if reason == "unknown_pause":
        client.row["paused"] = None
    if reason in {"unconfirmed_pause", "changed_session"}:

        def altered_execute(area, action, identifier, **kwargs):
            if reason == "changed_session":
                client.row["paused"] = True
                client.row["alpha"] = {"path": "other"}

        client.execute = altered_execute
    calls = []

    def scope(_listing):
        if reason == "scope" and client.row["paused"] is True:
            raise PausedConflictError("overlapping session")

    with pytest.raises(PausedConflictError):
        with_paused_conflict_session(
            client,
            "sync-exact",
            "WRONG" if reason == "phrase" else "APPLY sync-exact",
            reason != "consent",
            scope,
            lambda _require_paused: calls.append("called"),
            expected_fingerprint=client.session_preflight_fingerprint([client.row]),
        )
    assert calls == []
