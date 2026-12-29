"""Controller regressions for rejected plans, stale delivery, and failed local I/O."""

import copy
import json
import sys
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool, QTimer
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
)
from shiboken6 import isValid

import mutaui.adapters.mutagen_client as client_module
import mutaui.adapters.settings as settings_module
import mutaui.services.sync_configuration as sync_configuration_module
import mutaui.ui.controllers.command_controller as command_module
import mutaui.ui.controllers.diagnostics_controller as diagnostics_module
import mutaui.ui.controllers.onboarding_controller as onboarding_module
import mutaui.ui.controllers.session_actions_controller as session_module
from mutaui.adapters.mutagen_client import MutagenClient, MutagenError
from mutaui.services.action_planner import ActionPlanner
from mutaui.services.sync_configuration import SYNC_CONFIG_FIELDS
from mutaui.ui.onboarding import CLIDiscovery
from tests import test_mainwindow_flows as window_fixtures

qapp = window_fixtures.qapp
window = window_fixtures.window


@pytest.mark.parametrize(
    (
        "language",
        "severity",
        "heading",
        "details_heading",
        "code_label",
        "context_line",
        "session_identifier",
    ),
    [
        (
            "en",
            "info",
            "Information · Confirmed",
            "Technical details",
            "Diagnostic code",
            "Session identifier: sync_demo_gamma<&>",
            "sync_demo_gamma<&>",
        ),
        (
            "cs",
            "info",
            "Informace · Potvrzeno",
            "Technické podrobnosti",
            "Diagnostický kód",
            "Identifikátor relace: sync_demo_gamma<&>",
            "sync_demo_gamma<&>",
        ),
        (
            "en",
            "critical",
            "Critical · Confirmed",
            "Technical details",
            "Diagnostic code",
            "Context: Global (no session identifier)",
            None,
        ),
        (
            "cs",
            "critical",
            "Kritické · Potvrzeno",
            "Technické podrobnosti",
            "Diagnostický kód",
            "Kontext: Globální (bez ID relace)",
            None,
        ),
    ],
)
def test_diagnostics_localizes_finding_and_keeps_escaped_support_identifiers(
    window,
    monkeypatch,
    language,
    severity,
    heading,
    details_heading,
    code_label,
    context_line,
    session_identifier,
):
    issue = SimpleNamespace(
        severity=severity,
        certainty="confirmed",
        code="intentional_pause<&>",
        session_identifier=session_identifier,
        explanation="A paused session.",
        observed_at=None,
        technical_detail='<script>alert("x")</script>',
        suggested_actions=(),
        article_url=None,
    )
    report = SimpleNamespace(authoritative=True, session_count=1, issue_count=1, issues=(issue,))
    monkeypatch.setattr(diagnostics_module, "active_language", lambda: language)
    monkeypatch.setattr(diagnostics_module, "diagnose_sessions", lambda _context: report)

    window.update_diagnostics(window_fixtures._app_Snapshot(binary="mutagen", daemon=True))

    rendered = window.diagnostics_view.toPlainText()
    html = window.diagnostics_view.toHtml()
    assert heading in rendered
    assert f"{details_heading}\n{code_label}: intentional_pause<&>" in rendered
    assert context_line in rendered
    if session_identifier is None:
        assert "Session identifier:" not in rendered
    assert "&lt;script&gt;" in html
    assert "<script>alert" not in html


@pytest.mark.parametrize(
    ("language", "rows", "expected_session_label"),
    [
        (
            "en",
            [{"identifier": "sync<&>", "name": "<Gamma & Co>"}],
            "Session: <Gamma & Co>",
        ),
        (
            "cs",
            [{"identifier": "sync<&>", "name": "<Gamma & Co>"}],
            "Relace: <Gamma & Co>",
        ),
        (
            "en",
            [
                {"identifier": "sync<&>", "name": "Gamma"},
                {"identifier": "sync<&>", "name": "Other"},
            ],
            None,
        ),
        (
            "cs",
            [
                {"identifier": "sync<&>", "name": "Gamma"},
                {"identifier": "sync<&>", "name": "Other"},
            ],
            None,
        ),
        ("en", [{"identifier": "sync<&>", "name": "  "}], None),
        ("cs", [{"identifier": "sync<&>", "name": 42}], None),
        ("en", [{"identifier": "another-session", "name": "Gamma"}], None),
        ("cs", [], None),
    ],
)
def test_diagnostics_shows_name_only_for_unique_exact_snapshot_match(
    window, monkeypatch, language, rows, expected_session_label
):
    issue = SimpleNamespace(
        severity="info",
        certainty="confirmed",
        code="session_state",
        session_identifier="sync<&>",
        explanation="A paused session.",
        observed_at=None,
        technical_detail="",
        suggested_actions=(),
        article_url=None,
    )
    report = SimpleNamespace(authoritative=True, session_count=1, issue_count=1, issues=(issue,))
    monkeypatch.setattr(diagnostics_module, "active_language", lambda: language)
    monkeypatch.setattr(diagnostics_module, "diagnose_sessions", lambda _context: report)

    snapshot = window_fixtures._app_Snapshot(binary="mutagen", daemon=True, sync=rows)
    window.update_diagnostics(snapshot)

    rendered = window.diagnostics_view.toPlainText()
    html = window.diagnostics_view.toHtml()
    if expected_session_label:
        assert expected_session_label in rendered
        assert rendered.index(expected_session_label) < rendered.index("A paused session.")
        assert "&lt;Gamma &amp; Co&gt;" in html
    else:
        assert "Session:" not in rendered
        assert "Relace:" not in rendered
    identifier_detail = (
        "Identifikátor relace: sync<&>" if language == "cs" else "Session identifier: sync<&>"
    )
    assert identifier_detail in rendered
    assert "sync&lt;&amp;&gt;" in html


def test_diagnostics_indexes_session_names_once_and_rejects_ambiguous_or_invalid_names(
    window, monkeypatch
):
    class CountingRows(list):
        iterations = 0

        def __iter__(self):
            self.iterations += 1
            return super().__iter__()

    sync_rows = CountingRows(
        [
            {"identifier": "duplicate<&>", "name": "Gamma"},
            {"identifier": "duplicate<&>", "name": "Other"},
            {"identifier": "invalid-name", "name": 42},
        ]
    )
    forward_rows = CountingRows([])
    issues = tuple(
        SimpleNamespace(
            severity="info",
            certainty="confirmed",
            code="session_state",
            session_identifier=identifier,
            explanation="A paused session.",
            observed_at=None,
            technical_detail="",
            suggested_actions=(),
            article_url=None,
        )
        for identifier in ("duplicate<&>", "invalid-name")
    )
    report = SimpleNamespace(authoritative=True, session_count=3, issue_count=2, issues=issues)
    monkeypatch.setattr(diagnostics_module, "active_language", lambda: "en")
    monkeypatch.setattr(diagnostics_module, "diagnose_sessions", lambda _context: report)

    snapshot = window_fixtures._app_Snapshot(
        binary="mutagen", daemon=True, sync=sync_rows, forward=forward_rows
    )
    window.update_diagnostics(snapshot)

    rendered = window.diagnostics_view.toPlainText()
    assert "Session:" not in rendered
    assert "Session identifier: duplicate<&>" in rendered
    assert "Session identifier: invalid-name" in rendered
    assert sync_rows.iterations == 2  # parse once, then build the name index once
    assert forward_rows.iterations == 2


@pytest.mark.parametrize(
    "failure",
    [
        "registration_unavailable",
        "registration_declined",
        "registration_consent",
        "registration_run",
        "submission",
    ],
)
def test_aborted_create_and_registration_release_every_exact_plan(
    window, tmp_path, monkeypatch, failure
):
    window.demo = False
    planner = ActionPlanner(now=lambda: 1.0)
    client = MutagenClient(sys.executable, action_planner=planner)
    window.action_planner = planner
    window.client = client
    options = [str(tmp_path / "alpha"), str(tmp_path / "beta")]
    commands, errors = [], []
    monkeypatch.setattr(command_module, "MutagenClient", lambda *_args, **_kwargs: client)
    monkeypatch.setattr(client, "_daemon_fingerprint", lambda _action: "daemon-state-reviewed")
    monkeypatch.setattr(
        client_module,
        "read_registration",
        lambda _binary: (
            "unsupported" if failure == "registration_unavailable" else "unregistered",
            "fixture registration status",
        ),
    )
    questions = iter(
        [
            QMessageBox.StandardButton.Yes,
            QMessageBox.StandardButton.No
            if failure == "registration_declined"
            else QMessageBox.StandardButton.Yes,
        ]
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: next(questions))
    monkeypatch.setattr(window, "report_error", errors.append)
    original_consent = client.consent_action_plan

    def consent(plan, **kwargs):
        if failure == "registration_consent" and plan.action == "daemon_register":
            raise MutagenError("registration consent failed")
        return original_consent(plan, **kwargs)

    def command(arguments, **_kwargs):
        commands.append(tuple(arguments))
        raise MutagenError("registration command failed")

    def submit(work, on_result, on_error, on_done):
        if failure == "submission":
            raise RuntimeError("background pool unavailable")
        try:
            on_result(work())
        except Exception as exc:
            on_error(str(exc))
        finally:
            on_done()

    monkeypatch.setattr(client, "consent_action_plan", consent)
    monkeypatch.setattr(client, "command", command)
    monkeypatch.setattr(window, "submit", submit)

    try:
        window.run_command("sync", "create", options=options, register_before=True)
        remained_pending = window.pending_action
    finally:
        window.pending_action = False

    assert not remained_pending
    assert commands == ([("daemon", "register")] if failure == "registration_run" else [])
    assert bool(errors) is (failure != "registration_declined")
    # A fresh review of the same exact endpoints must work immediately, not
    # remain blocked until the unused consented plan's TTL expires.
    retry = client.prepare_create_plan("sync", options)
    assert retry.state == "planned"
    planner.cancel(retry.plan_id)
    if failure != "registration_unavailable":
        retry_registration = client.prepare_daemon_plan("register")
        assert retry_registration.state == "planned"
        planner.cancel(retry_registration.plan_id)


@pytest.mark.parametrize("operation", ["daemon", "local_test", "cli_check"])
@pytest.mark.parametrize("failed", [False, True])
@pytest.mark.parametrize(
    "closed_state", ["reopened", "deleted", "hidden", "client_changed", "current"]
)
def test_onboarding_worker_delivers_only_to_current_open_wizard(
    window, qapp, monkeypatch, operation, failed, closed_state
):
    entered, release = threading.Event(), threading.Event()
    effects, errors, qt_errors = [], [], []
    pool = QThreadPool()
    window.pool = pool
    window.demo = False
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(
        sys, "excepthook", lambda _type, error, _traceback: qt_errors.append(str(error))
    )

    def delayed(*_args, **_kwargs):
        effects.append(operation)
        entered.set()
        assert release.wait(5), "test did not release the onboarding worker"
        if failed:
            raise OSError("onboarding native reply unavailable")
        return (
            CLIDiscovery(binary="reviewed-mutagen", version="0.18.1", capabilities=("sync",))
            if operation == "cli_check"
            else "old operation finished"
        )

    client = window.client
    client.binary = sys.executable
    client.action_planner = window.action_planner
    monkeypatch.setattr(
        client, "prepare_daemon_plan", lambda _operation: SimpleNamespace(state="planned", plan_id="synthetic-plan")
    )
    monkeypatch.setattr(
        client,
        "consent_action_plan",
        lambda plan, *, consent: SimpleNamespace(
            state="consented" if consent else "planned", plan_id=plan.plan_id
        ),
    )
    monkeypatch.setattr(client, "execute", delayed)
    window.client = client
    monkeypatch.setattr(onboarding_module, "run_isolated_local_sync_test", delayed)
    monkeypatch.setattr(onboarding_module, "inspect_cli", delayed)
    window.open_onboarding()
    old_wizard = window.onboarding_wizard
    try:
        getattr(
            window,
            {
                "daemon": "start_onboarding_daemon",
                "local_test": "run_onboarding_local_test",
                "cli_check": "check_onboarding_cli",
            }[operation],
        )()
        assert entered.wait(3)
        current_label = (
            window.onboarding_cli_status
            if operation == "cli_check"
            else window.onboarding_test_status
        )
        expected_text = current_label.text()
        if closed_state in {"reopened", "deleted", "hidden"}:
            old_wizard.reject()
        if closed_state == "reopened":
            window.open_onboarding()
            current_label = (
                window.onboarding_cli_status
                if operation == "cli_check"
                else window.onboarding_test_status
            )
            expected_text = current_label.text()
        elif closed_state == "deleted":
            old_wizard.deleteLater()
        elif closed_state == "client_changed":
            window._onboarding_pending_client = SimpleNamespace(binary="new-mutagen")
        if closed_state in {"reopened", "deleted"}:
            QCoreApplication.sendPostedEvents(old_wizard, QEvent.Type.DeferredDelete)
            assert not isValid(old_wizard)
    finally:
        release.set()
        assert pool.waitForDone(5000)
        qapp.processEvents()
        QTest.qWait(10)

    assert effects == [operation]
    assert not window.workers
    assert not errors
    assert not qt_errors
    expected_result = (
        "onboarding native reply unavailable"
        if failed
        else {
            "daemon": "Mutagen daemon started successfully.",
            "local_test": "old operation finished",
            "cli_check": "0.18.1",
        }[operation]
    )
    if closed_state == "current":
        assert expected_result in current_label.text()
    elif closed_state in {"reopened", "client_changed"}:
        assert expected_result not in current_label.text()
    elif closed_state != "deleted":
        assert current_label.text() == expected_text
    if isValid(window.onboarding_wizard):
        window.onboarding_wizard.reject()


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_session_note_rejects_unreviewed_settings_without_mutation(
    window, monkeypatch, kind
):
    session = {"identifier": f"{kind}-exact", "name": "Reviewed session"}
    window.conf["session_prefs"] = {session["identifier"]: {"note": "saved note"}}
    before = copy.deepcopy(window.conf)
    errors, refreshes = [], []
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(window, "refresh_detail", refreshes.append)

    def accept_note(dialog):
        note = next(field for field in dialog.findChildren(QLineEdit) if not field.isReadOnly())
        note.setText("new local draft")
        buttons = dialog.findChild(QDialogButtonBox)
        buttons.button(QDialogButtonBox.StandardButton.Save).click()
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", accept_note)

    window.open_session_preferences(kind, session=session)

    assert errors == [
        "Settings or the session changed after opening. Copy your draft and reopen the review."
    ]
    assert window.conf == before
    assert not refreshes


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_session_note_save_failure_preserves_persisted_and_visible_metadata(
    window, tmp_path, monkeypatch, kind
):
    session = getattr(window.snapshot, kind)[0]
    identifier = session["identifier"]
    window.conf["session_prefs"] = {identifier: {"note": "saved note"}}
    path = tmp_path / "settings.json"
    settings_module.write_settings(path, window.conf)
    persisted = path.read_bytes()
    before = copy.deepcopy(window.conf)
    warnings, refreshes, writes = [], [], []

    def reject_write(target, payload):
        writes.append((target, json.loads(payload)["session_prefs"][identifier]["note"]))
        raise OSError("settings volume unavailable")

    def accept_note(dialog):
        note = next(field for field in dialog.findChildren(QLineEdit) if not field.isReadOnly())
        assert note.text() == "saved note"
        note.setText("new local draft")
        buttons = dialog.findChild(QDialogButtonBox)
        buttons.button(QDialogButtonBox.StandardButton.Save).click()
        assert dialog.result() != QDialog.DialogCode.Accepted
        assert note.text() == "new local draft"
        return dialog.result()

    monkeypatch.setattr(settings_module, "_atomic_write_bytes", reject_write)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    monkeypatch.setattr(window, "refresh_detail", refreshes.append)
    monkeypatch.setattr(QDialog, "exec", accept_note)

    window.open_session_preferences(kind, session=session)

    assert writes == [(path, "new local draft")]
    assert warnings == ["settings volume unavailable"]
    assert path.read_bytes() == persisted
    assert window.conf == before
    assert not refreshes


@pytest.mark.parametrize(
    ("existing_rules", "draft", "valid"),
    [
        ([], "", True),
        (["already-ignored/"], "", True),
        (["already-ignored/"], '["draft-only/"]', True),
        (["/private.txt", "!/private.txt"], "", True),
        (["native-only/"], '["/private.txt", "!/private.txt"]', True),
        (["already-ignored/"], '{"invalid":"shape"}', False),
        (["already-ignored/"], "[null]", False),
        (["already-ignored/"], "[", False),
    ],
)
def test_quick_ignore_draft_does_not_change_native_snapshot_when_dialog_is_cancelled(
    window, tmp_path, monkeypatch, existing_rules, draft, valid
):
    root = tmp_path / "root"
    root.mkdir()
    selected = root / "private.txt"
    selected.write_text("fixture", encoding="utf-8")
    session = {
        "identifier": "sync-exact",
        "alpha": {"protocol": 0, "path": str(root)},
        "beta": {"protocol": 1, "host": "example.test", "path": "/target"},
        "ignore": {"paths": list(existing_rules)},
    }
    snapshot_before = copy.deepcopy(session)
    config_before = copy.deepcopy(window.conf)
    dialogs = []
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    monkeypatch.setattr(
        window,
        "_capture_session_preferences_review",
        lambda *_args: SimpleNamespace(identifier=session["identifier"], settings=window.conf),
    )
    monkeypatch.setattr(QDialog, "exec", lambda dialog: dialogs.append(dialog) or 0)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args: (str(selected), ""))
    monkeypatch.setattr(
        session_module,
        "write_settings_if_unchanged",
        lambda *_args, **_kwargs: pytest.fail("unaccepted ignore draft must not write settings"),
    )
    window.open_session_preferences("sync", session=session)
    dialog = dialogs.pop()
    try:
        quick_ignore = next(
            control
            for control in dialog.findChildren(QPushButton)
            if "Quick Ignore" in control.text()
        )
        table = dialog.findChild(QTableWidget)
        ignore_label = next(
            field.label for field in SYNC_CONFIG_FIELDS if field.key == "ignore.paths"
        )
        row = next(
            index
            for index in range(table.rowCount())
            if table.item(index, 0).text() == ignore_label
        )
        table.item(row, 5).setText(draft)
        quick_ignore.click()
        if valid:
            previous = json.loads(draft) if draft else existing_rules
            assert json.loads(table.item(row, 5).text()) == [*previous, "/private.txt"]
            assert not warnings
        else:
            assert table.item(row, 5).text() == draft
            assert len(warnings) == 1
        dialog.reject()
        assert session == snapshot_before
        assert window.conf == config_before
    finally:
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize(
    ("operation", "change"),
    [
        ("forward_create", "none"),
        ("forward_create", "client"),
        ("forward_create", "binary"),
        ("forward_create", "planner"),
        ("forward_create", "options"),
        ("forward_create", "global_config"),
        ("forward_create", "demo"),
        ("forward_create", "new_owner"),
        ("forward_create", "native_error"),
        ("forward_create", "stale_error"),
        ("daemon_stop", "none"),
        ("register_resume", "none"),
    ],
)
def test_command_preflight_keeps_qt_responsive_and_rechecks_context_before_consent(
    window, qapp, tmp_path, monkeypatch, operation, change
):
    window.demo = False
    pool = QThreadPool()
    window.pool = pool
    planner = ActionPlanner(now=lambda: 1.0)
    client = MutagenClient(sys.executable, action_planner=planner)
    window.client = client
    window.action_planner = planner
    entered, release = threading.Event(), threading.Event()
    thread_ids, questions, errors = [], [], []
    main_thread = threading.get_ident()
    config = tmp_path / "global.yml"
    config.write_text("forward: {}\n", encoding="utf-8")
    fingerprint = sync_configuration_module.compute_global_config_fingerprint
    monkeypatch.setattr(
        sync_configuration_module, "compute_global_config_fingerprint", lambda: fingerprint(config)
    )
    monkeypatch.setattr(command_module, "MutagenClient", lambda *_args, **_kwargs: client)
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: questions.append(_args[2]) or QMessageBox.StandardButton.No,
    )
    monkeypatch.setattr(
        client, "execute", lambda *_args, **_kwargs: pytest.fail("no native mutation was approved")
    )
    monkeypatch.setattr(
        client_module, "read_registration", lambda _binary: ("registered", "fixture")
    )

    def slow_native_read(*_args, **_kwargs):
        thread_ids.append(threading.get_ident())
        entered.set()
        assert release.wait(5), "test did not release the native preflight read"
        if change in {"native_error", "stale_error"}:
            raise MutagenError("capability read failed")
        return (
            "Options:\n  --socket-owner-source string\n" if operation == "forward_create" else True
        )

    if operation == "forward_create":
        monkeypatch.setattr(client, "command", slow_native_read)
    else:
        monkeypatch.setattr(client, "_daemon_state", slow_native_read)
    heartbeat = QTimer(window)
    heartbeat_spy = QSignalSpy(heartbeat.timeout)
    heartbeat.start(1)
    options = ["--socket-owner-source=1000", "unix:/tmp/source.sock", "tcp:localhost:8080"]
    try:
        if operation == "forward_create":
            window.run_command("forward", "create", options=options)
        elif operation == "daemon_stop":
            window.run_command("daemon", "stop")
        else:
            window.snapshot.sync = [{"identifier": "sync-reviewed", "paused": True}]
            window.run_command("sync", "resume", target="sync-reviewed", register_before=True)
        assert entered.wait(3)
        assert window.pending_action
        assert not planner.audit, "read-only preflight must not reserve an unattended plan"
        assert heartbeat_spy.count() > 0 or heartbeat_spy.wait(1000), (
            "native preflight blocked the Qt event loop"
        )
        assert thread_ids and all(identifier != main_thread for identifier in thread_ids)
        assert not questions
        if change in {"client", "stale_error"}:
            window.client = MutagenClient(sys.executable, action_planner=planner)
        elif change == "binary":
            client.binary = "different-mutagen"
        elif change == "planner":
            window.action_planner = ActionPlanner(now=lambda: 1.0)
        elif change == "options":
            options[-1] = "tcp:localhost:9090"
        elif change == "demo":
            window.demo = True
        elif change == "new_owner":
            window._command_preparation_token = object()
        release.set()
        assert pool.waitForDone(5000)
        if change == "global_config":
            # Change after the worker has captured its fingerprint but before
            # its queued GUI callback can create or show a consent plan.
            config.write_text("forward:\n  defaults: {}\n", encoding="utf-8")
        qapp.processEvents()
        QTest.qWait(10)
        assert window.pending_action is (change == "new_owner")
        if change == "none":
            assert len(questions) == 1
            assert not errors
            if operation != "register_resume":
                assert [event.decision for event in planner.audit] == ["planned", "cancelled"]
        else:
            assert not questions
            assert not planner.audit
            assert bool(errors) is (change not in {"demo", "new_owner", "stale_error"})
    finally:
        release.set()
        assert pool.waitForDone(5000)
        heartbeat.stop()
        window.pending_action = False
        qapp.processEvents()


@pytest.mark.parametrize("failure", ["fingerprint", "preview", "toast", "dispatch"])
def test_any_exception_before_command_submission_releases_the_reserved_plan(
    window, tmp_path, monkeypatch, failure
):
    window.demo = False
    planner = ActionPlanner(now=lambda: 1.0)
    client = MutagenClient(sys.executable, action_planner=planner)
    window.client = client
    window.action_planner = planner
    options = [str(tmp_path / "alpha"), str(tmp_path / "beta")]
    errors, executions = [], []
    monkeypatch.setattr(command_module, "MutagenClient", lambda *_args, **_kwargs: client)
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(client, "execute", lambda *_args, **_kwargs: executions.append(True))
    current_fingerprint = command_module.create_plan_fingerprint
    observed = 0
    submitted = 0

    def fail_second_read(arguments):
        nonlocal observed
        observed += 1
        if failure == "fingerprint" and observed == 2:
            raise OSError("configuration changed while opening preview")
        return current_fingerprint(arguments)

    def preview(*_args):
        if failure == "preview":
            raise RuntimeError("preview display unavailable")
        return QMessageBox.StandardButton.Yes

    def submit(work, result, error, done):
        nonlocal submitted
        submitted += 1
        if failure == "dispatch" and submitted == 2:
            raise RuntimeError("execution pool unavailable")
        try:
            result(work())
        except Exception as exc:
            error(str(exc))
        finally:
            done()

    monkeypatch.setattr(command_module, "create_plan_fingerprint", fail_second_read)
    monkeypatch.setattr(QMessageBox, "question", preview)
    monkeypatch.setattr(window, "submit", submit)
    if failure == "toast":
        display = window._show_command_progress

        def fail_execution_progress(text, czech):
            if text == "Creating session…":
                raise RuntimeError("command feedback unavailable")
            display(text, czech)

        monkeypatch.setattr(window, "_show_command_progress", fail_execution_progress)

    window.run_command("sync", "create", options=options)

    assert len(errors) == 1
    assert not executions
    assert not window.pending_action
    assert planner.audit[-1].decision == "cancelled"
    retry = client.prepare_create_plan("sync", options)
    planner.cancel(retry.plan_id)


def test_creation_preflight_handoff_keeps_busy_and_retains_the_consented_native_task(
    window, qapp, tmp_path, monkeypatch
):
    window.demo = False
    pool = QThreadPool()
    window.pool = pool
    planner = ActionPlanner(now=lambda: 1.0)
    client = MutagenClient(sys.executable, action_planner=planner)
    window.client = client
    window.action_planner = planner
    entered, release = threading.Event(), threading.Event()
    commands, errors, prompts = [], [], []
    monkeypatch.setattr(command_module, "MutagenClient", lambda *_args, **_kwargs: client)
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: prompts.append(_args[2]) or QMessageBox.StandardButton.Yes,
    )

    def complete_fixture_command(kind, action, target, options, *, action_plan, **_kwargs):
        commands.append((kind, action, target, tuple(options), threading.get_ident()))
        assert action_plan.state == "consented"
        entered.set()
        assert release.wait(5)
        planner.finish(
            action_plan.plan_id,
            verified_target_ids=action_plan.target_ids,
            outcome="fixture completed",
        )
        return "fixture command completed"

    monkeypatch.setattr(client, "execute", complete_fixture_command)
    options = [str(tmp_path / "alpha"), str(tmp_path / "beta")]
    try:
        window.run_command("sync", "create", options=options)
        assert window.command_progress.property("mutauiSourceText") == "Preparing action…"
        assert not window.command_progress.isHidden()
        assert pool.waitForDone(5000)
        qapp.processEvents()
        assert entered.wait(3)
        qapp.processEvents()
        assert window.pending_action
        assert not window.command_progress.isHidden()
        assert window.command_progress.property("mutauiSourceText") == "Creating session…"
        assert [event.decision for event in planner.audit] == ["planned", "consented"]
        window.run_command("sync", "create", options=options)
        assert len(prompts) == 1
    finally:
        release.set()
        assert pool.waitForDone(5000)
        qapp.processEvents()
        QTest.qWait(10)

    assert not errors
    assert not window.pending_action
    assert window.command_progress.isHidden()
    assert len(commands) == 1
    assert commands[0][:4] == ("sync", "create", "", tuple(options))
    assert commands[0][-1] != threading.get_ident()
    assert [event.decision for event in planner.audit] == ["planned", "consented", "finished"]


@pytest.mark.parametrize("stage", ["preview", "typed"])
@pytest.mark.parametrize(
    "change", ["client", "binary", "planner", "options", "new_owner", "shutdown"]
)
def test_modal_consent_rechecks_context_and_preserves_only_its_own_busy_state(
    window, tmp_path, monkeypatch, stage, change
):
    window.demo = False
    planner = ActionPlanner(now=lambda: 1.0)
    client = MutagenClient(sys.executable, action_planner=planner)
    window.client = client
    window.action_planner = planner
    options = [str(tmp_path / "alpha"), str(tmp_path / "beta")]
    if stage == "typed":
        options.insert(0, "--mode=one-way-replica")
    original_options = list(options)
    errors, observed_busy = [], []
    foreign_owner = object()
    monkeypatch.setattr(command_module, "MutagenClient", lambda *_args, **_kwargs: client)
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(
        client, "execute", lambda *_args, **_kwargs: pytest.fail("changed consent context executed")
    )

    def mutate_context():
        observed_busy.append(window.pending_action)
        if change == "client":
            window.client = MutagenClient(sys.executable, action_planner=planner)
        elif change == "binary":
            client.binary = "different-mutagen"
        elif change == "planner":
            window.action_planner = ActionPlanner(now=lambda: 1.0)
        elif change == "options":
            options[-1] = str(tmp_path / "changed-target")
        elif change == "new_owner":
            window._command_execution_token = foreign_owner
        else:
            window._shutdown_pending = True

    def question(*_args):
        if stage == "preview":
            mutate_context()
        return QMessageBox.StandardButton.Yes

    def typed(*_args):
        mutate_context()
        target = next(event.target_ids[0] for event in planner.audit if event.decision == "planned")
        return f"APPLY {target}", True

    def submit(work, result, error, done):
        try:
            result(work())
        except Exception as exc:
            error(str(exc))
        finally:
            done()

    monkeypatch.setattr(QMessageBox, "question", question)
    monkeypatch.setattr(QInputDialog, "getText", typed)
    monkeypatch.setattr(window, "submit", submit)
    try:
        window.run_command(
            "sync", "create", options=options, backup_choice="operator-confirmed-backup"
        )
        assert observed_busy == [True]
        assert planner.audit[-1].decision == "cancelled"
        assert bool(errors) is (change not in {"new_owner", "shutdown"})
        assert window.pending_action is (change == "new_owner")
        if change == "new_owner":
            assert window._command_execution_token is foreign_owner
        retry = client.prepare_create_plan(
            "sync", original_options, backup_choice="operator-confirmed-backup"
        )
        planner.cancel(retry.plan_id)
    finally:
        window._shutdown_pending = False
        window.pending_action = False


@pytest.mark.parametrize("save_fails", [False, True])
def test_onboarding_candidate_and_committed_client_share_the_window_planner(
    window, monkeypatch, save_fails
):
    window.open_onboarding()
    original_client = window.client
    shared = window.action_planner
    before = copy.deepcopy(window.conf)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args: (sys.executable, ""))

    def write(_candidate):
        if save_fails:
            raise OSError("profile is read-only")

    monkeypatch.setattr(onboarding_module, "write_settings", write)
    window.choose_onboarding_cli()
    candidate = window._onboarding_pending_client
    assert candidate is not None and candidate.action_planner is shared
    # Adoption also repairs a candidate prepared earlier with another client
    # planner, after (and only after) the settings write succeeds.
    foreign = ActionPlanner(now=lambda: 1.0)
    candidate.action_planner = foreign
    window.complete_onboarding()
    if save_fails:
        assert window.client is original_client
        assert window.conf == before
        assert candidate.action_planner is foreign
    else:
        assert window.client is candidate
        assert window.client.action_planner is window.action_planner is shared
    window.onboarding_wizard.reject()

@pytest.mark.parametrize("language", ["en", "cs"])
@pytest.mark.parametrize("outcome", ["success", "error", "cancel", "dispatch_error", "foreign_owner"])
def test_native_command_feedback_keeps_owned_progress_and_related_controls(
    window, monkeypatch, language, outcome
):
    from mutaui.ui.preferences import active_language, set_active_language

    previous_language = active_language()
    set_active_language(language)
    window.demo = False
    identifier = window.snapshot.sync[0]["identifier"]
    window.snapshot.sync[0]["paused"] = False
    window.fill_table(window.sync_table, window.snapshot.sync, "sync")
    assert window.focus_session_from_navigator("sync", identifier)
    window.refresh_detail("sync")
    pause = window.sync_controls["pause"]
    assert pause.isEnabled()
    assert window.sync_favorite_button.isEnabled()
    jobs, errors = [], []
    monkeypatch.setattr(window, "report_error", errors.append)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args: (
            QMessageBox.StandardButton.No if outcome == "cancel" else QMessageBox.StandardButton.Yes
        ),
    )

    def submit(*callbacks):
        if outcome == "dispatch_error":
            raise RuntimeError("fixture pool unavailable")
        jobs.append(callbacks)

    monkeypatch.setattr(window, "submit", submit)
    try:
        window.run_command("sync", "pause", identifier)
        if outcome in {"cancel", "dispatch_error"}:
            assert not window.pending_action
            assert not jobs
            assert pause.isEnabled()
            assert window.command_progress.isHidden()
            assert bool(errors) is (outcome == "dispatch_error")
            return

        assert window.pending_action
        assert len(jobs) == 1
        assert not pause.isEnabled()
        assert all(not control.isEnabled() for control in window._command_static_buttons)
        assert not window.stop_button.isEnabled()
        assert window.sync_favorite_button.isEnabled()
        assert window.sync_search.isEnabled()
        assert not window.command_progress.isHidden()
        assert window.command_progress.text() == (
            "Pozastavování relace…" if language == "cs" else "Pausing session…"
        )
        # Unrelated short notifications must not replace the owned progress.
        window.statusBar().showMessage("unrelated", 1)
        assert not window.command_progress.isHidden()
        assert ("relace" if language == "cs" else "session") in window.command_progress.text()
        other_language = "en" if language == "cs" else "cs"
        window.apply_ui_language(other_language)
        assert window.command_progress.text() == (
            "Pozastavování relace…" if other_language == "cs" else "Pausing session…"
        )
        window.apply_ui_language(language)
        _work, result, error, done = jobs[0]
        if outcome == "foreign_owner":
            owner = object()
            window._command_execution_token = owner
            window._show_command_progress("Second action…", "Druhá akce…")
            done()
            assert window.pending_action
            assert window._command_execution_token is owner
            assert not window.command_progress.isHidden()
            assert window.command_progress.text() == (
                "Druhá akce…" if language == "cs" else "Second action…"
            )
            return
        if outcome == "success":
            result("fixture verified")
        else:
            error("fixture failure")
        done()
        assert not window.pending_action
        assert window.command_progress.isHidden()
        assert pause.isEnabled()
        assert all(control.isEnabled() for control in window._command_static_buttons)
        assert bool(errors) is (outcome == "error")
        expected = {
            ("en", "success"): "Action completed",
            ("cs", "success"): "Akce dokončena",
            ("en", "error"): "Action failed",
            ("cs", "error"): "Akce selhala",
        }
        assert window.statusBar().currentMessage() == expected[(language, outcome)]
    finally:
        window.pending_action = False
        set_active_language(previous_language)
