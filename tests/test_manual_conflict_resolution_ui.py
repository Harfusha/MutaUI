from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

import mutaui.ui.controllers.diagnostics_controller as controller
from mutaui.adapters.mutagen_snapshot import from_session_dict
from mutaui.services.action_planner import ActionPlanner
from mutaui.services.conflict_inspector import conflicts_for_snapshot


def _row(tmp_path, *, labels=None, beta=None, conflicts=None):
    alpha = tmp_path / "alpha"
    beta_root = tmp_path / "beta"
    alpha.mkdir()
    beta_root.mkdir()
    return {
        "identifier": "sync-exact-123",
        "configuration": {"synchronizationMode": "two-way-safe"},
        "name": "Build tree",
        **({"labels": labels} if labels is not None else {}),
        "alpha": {"protocol": 0, "path": str(alpha), "connected": True},
        "beta": {"protocol": 0, "path": str(beta_root), "connected": True}
        if beta is None
        else beta,
        "conflicts": [{"root": "src/main.py"}] if conflicts is None else conflicts,
    }


def _record(row):
    return conflicts_for_snapshot(from_session_dict("sync", row, measured_at=datetime.now(UTC)))[0]


def _host():
    return SimpleNamespace(
        client=SimpleNamespace(binary="mutagen", action_planner=object()),
        _manual_resolution_recovery_message=lambda receipt: receipt.recovery_instructions,
    )


def test_manual_resolution_rechecks_file_changed_while_user_confirms(tmp_path, monkeypatch):
    monkeypatch.setattr(controller, "MANUAL_RESOLUTION_ENABLED", True)
    row = _row(tmp_path)
    for side, contents in (("alpha", "original"), ("beta", "other")):
        directory = tmp_path / side / "src"
        directory.mkdir()
        (directory / "main.py").write_text(contents, encoding="utf-8")
    backup = tmp_path / "backups"
    backup.mkdir()
    record = _record(row)

    class FakeClient:
        def __init__(self, _binary, *, action_planner):
            self.action_planner = action_planner

        def list_sessions_checked(self, _kind):
            return SimpleNamespace(incomplete=False, sessions=[row])

    monkeypatch.setattr(controller, "MutagenClient", FakeClient)
    monkeypatch.setattr(QInputDialog, "getItem", lambda *_args, **_kwargs: ("ALPHA", True))
    monkeypatch.setattr(
        QInputDialog, "getText", lambda *_args, **_kwargs: ("APPLY sync-exact-123", True)
    )
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_args, **_kwargs: str(backup))

    def confirm_after_edit(*_args, **_kwargs):
        (tmp_path / "alpha" / "src" / "main.py").write_text("newer", encoding="utf-8")
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm_after_edit)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    applied = []
    monkeypatch.setattr(
        controller, "apply_manual_resolution", lambda *_args, **_kwargs: applied.append(True)
    )
    host = _host()
    host.client.action_planner = ActionPlanner(now=lambda: 1.0)

    assert not controller.DiagnosticsMixin.resolve_manual_conflict(host, record)
    assert not applied
    assert any("fingerprint changed" in warning for warning in warnings)
    assert (tmp_path / "beta" / "src" / "main.py").read_text(encoding="utf-8") == "other"


def test_manual_resolution_refuses_new_overlapping_session(tmp_path, monkeypatch):
    monkeypatch.setattr(controller, "MANUAL_RESOLUTION_ENABLED", True)
    row = _row(tmp_path)
    for side, contents in (("alpha", "original"), ("beta", "other")):
        directory = tmp_path / side / "src"
        directory.mkdir()
        (directory / "main.py").write_text(contents, encoding="utf-8")
    backup = tmp_path / "backups"
    backup.mkdir()
    record = _record(row)
    second = dict(row, identifier="sync-other", name="Other session")

    class FakeClient:
        def __init__(self, _binary, *, action_planner):
            self.action_planner = action_planner
            self.calls = 0

        def list_sessions_checked(self, _kind):
            self.calls += 1
            return SimpleNamespace(
                incomplete=False, sessions=[row] if self.calls == 1 else [row, second]
            )

    monkeypatch.setattr(controller, "MutagenClient", FakeClient)
    monkeypatch.setattr(QInputDialog, "getItem", lambda *_args, **_kwargs: ("ALPHA", True))
    monkeypatch.setattr(
        QInputDialog, "getText", lambda *_args, **_kwargs: ("APPLY sync-exact-123", True)
    )
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_args, **_kwargs: str(backup))
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes
    )
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    applied = []
    monkeypatch.setattr(
        controller, "apply_manual_resolution", lambda *_args, **_kwargs: applied.append(True)
    )
    host = _host()
    host.client.action_planner = ActionPlanner(now=lambda: 1.0)

    assert not controller.DiagnosticsMixin.resolve_manual_conflict(host, record)
    assert not applied
    assert any("another session" in warning for warning in warnings)
    assert (tmp_path / "beta" / "src" / "main.py").read_text(encoding="utf-8") == "other"


def test_manual_resolution_rechecks_observers_before_backup(tmp_path, monkeypatch):
    import mutaui.services.conflict_resolver as resolver

    monkeypatch.setattr(controller, "MANUAL_RESOLUTION_ENABLED", True)
    monkeypatch.setattr(resolver, "MANUAL_RESOLUTION_ENABLED", True)
    row = _row(tmp_path)
    for side, contents in (("alpha", "original"), ("beta", "other")):
        directory = tmp_path / side / "src"
        directory.mkdir()
        (directory / "main.py").write_text(contents, encoding="utf-8")
    backup = tmp_path / "backups"
    backup.mkdir()
    record = _record(row)
    second = dict(row, identifier="sync-other", name="Other session")

    class FakeClient:
        def __init__(self, _binary, *, action_planner):
            self.action_planner = action_planner
            self.calls = 0

        def list_sessions_checked(self, _kind):
            self.calls += 1
            return SimpleNamespace(
                incomplete=False, sessions=[row] if self.calls < 3 else [row, second]
            )

    monkeypatch.setattr(controller, "MutagenClient", FakeClient)
    monkeypatch.setattr(controller, "settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(QInputDialog, "getItem", lambda *_args, **_kwargs: ("ALPHA", True))
    monkeypatch.setattr(
        QInputDialog, "getText", lambda *_args, **_kwargs: ("APPLY sync-exact-123", True)
    )
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_args, **_kwargs: str(backup))
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes
    )
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    host = _host()
    host.client.action_planner = ActionPlanner(now=lambda: 1.0)

    assert not controller.DiagnosticsMixin.resolve_manual_conflict(host, record)
    assert any("changed after preview" in warning for warning in warnings)
    assert not tuple(backup.iterdir())
    assert (tmp_path / "alpha" / "src" / "main.py").read_text(encoding="utf-8") == "original"
    assert (tmp_path / "beta" / "src" / "main.py").read_text(encoding="utf-8") == "other"


def test_manual_resolution_ui_uses_fresh_exact_session_and_flushes_only_it(tmp_path, monkeypatch):
    monkeypatch.setattr(controller, "MANUAL_RESOLUTION_ENABLED", True)
    monkeypatch.setattr(controller, "active_language", lambda: "cs")
    row = _row(tmp_path)

    class FakeClient:
        flushed = False
        listing_mode = "normal"
        instances = []

        def __init__(self, binary, *, action_planner=None):
            self.binary = binary
            self.action_planner = action_planner or object()
            self.instances.append(self)

        def list_sessions_checked(self, _kind):
            if self.listing_mode == "incomplete":
                return SimpleNamespace(incomplete=True, sessions=[])
            current = dict(row)
            current["status"] = "watching"
            current["conflicts"] = (
                [{"root": "src/main.py"}, {"root": "src/main.py"}]
                if self.listing_mode == "duplicate_conflict"
                else []
                if self.flushed or self.listing_mode == "no_conflict"
                else row["conflicts"]
            )
            if self.listing_mode in {"missing", "flush_missing"}:
                sessions = []
            elif self.listing_mode in {"duplicate", "flush_duplicate"}:
                sessions = [current, current]
            else:
                sessions = [current]
            if self.listing_mode == "flush_unknown_conflicts":
                current["conflicts"] = None
            if self.listing_mode == "flush_conflict_remains":
                current["conflicts"] = row["conflicts"]
            if self.listing_mode == "flush_other_conflict":
                current["conflicts"] = [{"root": "other.txt"}]
            if self.listing_mode == "flush_truncated_conflicts":
                current["excludedConflicts"] = 1
            if self.listing_mode == "flush_malformed_conflict":
                current["conflicts"] = [{"root": None}]
            if self.listing_mode == "flush_omitted_conflicts":
                current.pop("conflicts", None)
            if self.listing_mode == "flush_paused":
                current["paused"] = True
            if self.listing_mode == "flush_invalid_paused":
                current["paused"] = "true"
            if self.listing_mode == "flush_invalid_excluded":
                current["excludedConflicts"] = False
            if self.listing_mode == "flush_error":
                current["lastError"] = "injected failure"
            if self.listing_mode == "flush_disconnected":
                current["status"] = "disconnected"
            return SimpleNamespace(incomplete=False, sessions=sessions)

        def execute(self, kind, action, target, *, operator_consent):
            assert (kind, action, target, operator_consent) == (
                "sync",
                "flush",
                "sync-exact-123",
                True,
            )
            type(self).flushed = True

    def check_scope(*_args):
        if FakeClient.listing_mode == "flush_overlap":
            raise controller.ConflictResolutionError("New overlapping session")

    monkeypatch.setattr(controller, "ensure_conflict_observer_isolation", check_scope)

    record = _record(row)
    calls = []
    monkeypatch.setattr(controller, "MutagenClient", FakeClient)
    monkeypatch.setattr(controller, "manual_resolution_fingerprint", lambda *_args, **_kwargs: "fp")
    verified_results = iter((True, False))
    monkeypatch.setattr(
        controller,
        "prepare_manual_resolution",
        lambda planner, fresh, **kwargs: (
            calls.append((planner, fresh, kwargs))
            or SimpleNamespace(typed_confirmation="APPLY sync-exact-123")
        ),
    )

    def apply(plan, **kwargs):
        calls.append((plan, kwargs))
        for mode in (
            "incomplete",
            "missing",
            "duplicate",
            "no_conflict",
            "duplicate_conflict",
        ):
            FakeClient.listing_mode = mode
            assert kwargs["current_native_digest"]("sync-exact-123", "src/main.py") is None
        for mode in (
            "incomplete",
            "flush_missing",
            "flush_duplicate",
            "flush_unknown_conflicts",
            "flush_conflict_remains",
            "flush_truncated_conflicts",
            "flush_malformed_conflict",
            "flush_paused",
            "flush_invalid_paused",
            "flush_invalid_excluded",
            "flush_error",
            "flush_disconnected",
            "flush_overlap",
        ):
            FakeClient.listing_mode = mode
            outcome = kwargs["flush_and_verify"]("sync-exact-123")
            assert outcome.accepted == (
                mode
                not in {
                    "incomplete",
                    "flush_missing",
                    "flush_duplicate",
                    "flush_overlap",
                    "flush_paused",
                }
            )
            assert not outcome.convergence_verified
        FakeClient.listing_mode = "flush_other_conflict"
        outcome = kwargs["flush_and_verify"]("sync-exact-123")
        assert outcome.accepted and outcome.convergence_verified
        FakeClient.listing_mode = "normal"
        FakeClient.flushed = False
        assert kwargs["current_native_digest"]("sync-exact-123", "src/main.py") == (
            record.native_digest
        )
        assert kwargs["flush_and_verify"]("sync-exact-123").convergence_verified
        FakeClient.listing_mode = "flush_omitted_conflicts"
        assert kwargs["flush_and_verify"]("sync-exact-123").convergence_verified
        return SimpleNamespace(
            backup_directory=None,
            verified=next(verified_results),
            message="Conflict result.",
            recovery_instructions="Preserve both files and inspect the backups.",
        )

    monkeypatch.setattr(controller, "apply_manual_resolution", apply)
    monkeypatch.setattr(controller, "settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(QInputDialog, "getItem", lambda *_args, **_kwargs: ("BETA", True))
    monkeypatch.setattr(
        QInputDialog, "getText", lambda *_args, **_kwargs: ("APPLY sync-exact-123", True)
    )
    monkeypatch.setattr(
        QFileDialog, "getExistingDirectory", lambda *_args, **_kwargs: str(tmp_path)
    )
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes
    )
    information = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: information.append(args))
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))

    refreshes = []
    host = _host()
    host.refresh = lambda: refreshes.append(True)

    assert controller.DiagnosticsMixin.resolve_manual_conflict(host, record), warnings
    assert calls[0][2]["winner"] == "beta"
    assert calls[0][2]["operator_consent"] is True
    assert calls[1][1]["typed_confirmation"] == "APPLY sync-exact-123"
    assert refreshes == [True]
    assert information[-1][1] == "Konflikt vyřešen"
    del host.refresh
    FakeClient.flushed = False
    FakeClient.listing_mode = "normal"
    assert not controller.DiagnosticsMixin.resolve_manual_conflict(host, record)
    assert warnings[-1][1] == "Řešení konfliktu nedokončeno"

    def refuse(*_args, **_kwargs):
        raise RuntimeError("Injected refusal")

    monkeypatch.setattr(controller, "apply_manual_resolution", refuse)
    assert not controller.DiagnosticsMixin.resolve_manual_conflict(host, record)
    assert warnings[-1][1] == "Řešení konfliktu odmítnuto"


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("incomplete", "The current sync list is incomplete; refresh first."),
        ("missing", "The exact session is missing or ambiguous."),
        ("duplicate", "The exact session is missing or ambiguous."),
        ("bad_labels", "Project-managed sessions cannot use manual resolution."),
        ("project", "Project-managed sessions cannot use manual resolution."),
        ("changed_conflict", "The exact native conflict changed; refresh first."),
        ("remote", "Manual resolution supports local/local sessions only."),
        ("unknown", "This conflict has an unknown or unsupported Mutagen sync mode."),
        ("missing_mode", "This conflict has an unknown or unsupported Mutagen sync mode."),
    ],
)
def test_manual_resolution_rejects_stale_or_unsupported_scope(tmp_path, monkeypatch, mode, message):
    monkeypatch.setattr(controller, "MANUAL_RESOLUTION_ENABLED", True)
    row = _row(tmp_path)
    record = _record(row)
    if mode == "bad_labels":
        row["labels"] = ["malformed"]
    elif mode == "project":
        row["labels"] = {"io.mutagen.project": "project-1"}
    elif mode == "changed_conflict":
        row["conflicts"] = [{"root": "src/changed.py"}]
    elif mode == "unknown":
        row["configuration"] = {"synchronizationMode": 99}
    elif mode == "missing_mode":
        row.pop("configuration")
    elif mode == "remote":
        row["beta"] = {"protocol": 1, "host": "example", "user": "root", "path": "/repo"}

    class FakeClient:
        def __init__(self, *_args, **_kwargs):
            pass

        def list_sessions_checked(self, _kind):
            if mode == "incomplete":
                return SimpleNamespace(incomplete=True, sessions=[])
            rows = [] if mode == "missing" else [row]
            if mode == "duplicate":
                rows.append(dict(row))
            return SimpleNamespace(incomplete=False, sessions=rows)

    warnings = []
    monkeypatch.setattr(controller, "MutagenClient", FakeClient)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    host = _host()

    assert not controller.DiagnosticsMixin.resolve_manual_conflict(host, record)
    assert warnings == [message]


def test_manual_resolution_can_be_explicitly_disabled_without_native_reads(monkeypatch):
    monkeypatch.setattr(controller, "MANUAL_RESOLUTION_ENABLED", False)
    monkeypatch.setattr(controller, "MutagenClient", lambda *_args, **_kwargs: pytest.fail())

    assert not controller.DiagnosticsMixin.resolve_manual_conflict(_host(), object())


@pytest.mark.parametrize("mode", ["cancel", "safe", "full", "self_check", "logs"])
def test_support_bundle_routes_only_the_selected_export(monkeypatch, mode):
    calls = []
    accepted = mode != "cancel"
    dialog = SimpleNamespace(
        exec=lambda: (
            controller.QDialog.DialogCode.Accepted
            if accepted
            else controller.QDialog.DialogCode.Rejected
        ),
        mode=SimpleNamespace(currentData=lambda: mode),
        include_event_messages=SimpleNamespace(isChecked=lambda: True),
        include_monitored_log_lines=SimpleNamespace(isChecked=lambda: False),
    )
    monkeypatch.setattr(controller, "SupportBundleDialog", lambda **_kwargs: dialog)
    host = SimpleNamespace(
        history=SimpleNamespace(events=lambda *, limit: []),
        _full_snapshot_payload=lambda: {"sync": [], "forward": []},
        tail_lines=[],
        export_safe_report=lambda: calls.append("safe"),
        export_snapshot=lambda **kwargs: calls.append(("full", kwargs["snapshot_payload"])),
        run_local_self_check=lambda: calls.append("self_check"),
        export_session_log_snapshot=lambda **kwargs: calls.append(("logs", kwargs)),
    )

    controller.DiagnosticsMixin.open_support_bundle(host)

    expected = {
        "cancel": [],
        "safe": ["safe"],
        "full": [("full", {"sync": [], "forward": []})],
        "self_check": ["self_check"],
        "logs": [
            (
                "logs",
                {
                    "include_event_messages": True,
                    "include_monitored_log_lines": False,
                    "log_snapshot": ([], []),
                },
            )
        ],
    }
    assert calls == expected[mode]


@pytest.mark.parametrize("cancel_at", ["winner", "review"])
def test_manual_resolution_user_cancellation_keeps_files_untouched(
    tmp_path, monkeypatch, cancel_at
):
    monkeypatch.setattr(controller, "MANUAL_RESOLUTION_ENABLED", True)
    row = _row(tmp_path)
    record = _record(row)

    class FakeClient:
        def __init__(self, binary, *, action_planner=None):
            self.binary = binary
            self.action_planner = action_planner or object()

        def list_sessions_checked(self, _kind):
            return SimpleNamespace(incomplete=False, sessions=[row])

    applied = []
    prompts = []

    def observe(step, result):
        prompts.append(step)
        return result

    monkeypatch.setattr(controller, "MutagenClient", FakeClient)
    monkeypatch.setattr(controller, "manual_resolution_fingerprint", lambda *_a, **_k: "fp")
    monkeypatch.setattr(controller, "prepare_manual_resolution", lambda *_a, **_k: "plan")
    monkeypatch.setattr(
        controller, "apply_manual_resolution", lambda *a, **k: applied.append((a, k))
    )
    monkeypatch.setattr(
        QInputDialog,
        "getItem",
        lambda *_a, **_k: observe("winner", ("ALPHA", cancel_at != "winner")),
    )
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_a, **_k: observe(
            "review",
            QMessageBox.StandardButton.No
            if cancel_at == "review"
            else QMessageBox.StandardButton.Yes,
        ),
    )

    assert not controller.DiagnosticsMixin.resolve_manual_conflict(_host(), record)
    assert applied == []
    steps = ["winner", "review"]
    assert prompts == steps[: steps.index(cancel_at) + 1]
