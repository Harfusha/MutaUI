import hashlib
import os
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QEventLoop,
    QObject,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox

import mutaui.ui.localization as localization_module
import mutaui.ui.project_viewer as project_viewer_module
import mutaui.ui.project_yaml_editor_dialog as yaml_dialog_module
from mutaui.projects.native_project import (
    ProjectReferenceStore,
    ProjectSession,
    load_native_project,
)
from mutaui.projects.project_actions import prepare_action_plan, project_target_id
from mutaui.services.action_planner import ActionPlanner
from mutaui.ui.project_viewer import (
    NativeProjectActionDialog,
    NativeProjectCreationDialog,
    NativeProjectManagerDialog,
    NativeProjectViewerDialog,
)
from mutaui.ui.project_yaml_editor_dialog import ProjectYamlEditorDialog


def _app():
    return QApplication.instance() or QApplication([])


def _run_event_loop(loop: QEventLoop, timeout_ms: int) -> None:
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    timeout.start(timeout_ms)
    try:
        loop.exec()
    finally:
        timeout.stop()


@pytest.fixture(autouse=True)
def _close_project_dialogs_after_test():
    app = _app()
    existing = tuple(app.topLevelWidgets())
    pool = QThreadPool.globalInstance()
    yield
    assert pool.waitForDone(3000), "project dialog workers did not finish during teardown"
    for widget in app.topLevelWidgets():
        if any(widget is previous for previous in existing) or not isinstance(
            widget,
            (
                NativeProjectActionDialog,
                NativeProjectCreationDialog,
                NativeProjectManagerDialog,
                NativeProjectViewerDialog,
                ProjectYamlEditorDialog,
            ),
        ):
            continue
        widget.reject()
        widget.deleteLater()
    from mutaui.ui.project_watch_process import close_project_watchers

    pending = close_project_watchers(app)
    if pending:
        loop = QEventLoop()
        poll = QTimer()
        poll.setInterval(10)
        poll.timeout.connect(
            lambda: loop.quit() if not getattr(app, "_project_watch_processes", set()) else None
        )
        poll.start()
        try:
            _run_event_loop(loop, 5000)
        finally:
            poll.stop()
        assert not getattr(app, "_project_watch_processes", set())
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def _viewer(*args, **kwargs):
    dialog = NativeProjectViewerDialog(*args, **kwargs)
    _wait_viewer(dialog)
    return dialog


def _wait_viewer(dialog):
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: loop.quit() if not dialog._loading else None)
    timer.start()
    try:
        _run_event_loop(loop, 5000)
    finally:
        timer.stop()
    assert not dialog._loading
    QApplication.processEvents()


def _wait_action_preview(dialog):
    def idle():
        return (
            not dialog._preview_pending
            and not dialog._preview_workers
            and dialog._preview_request is None
        )

    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: loop.quit() if idle() else None)
    timer.start()
    try:
        _run_event_loop(loop, 5000)
    finally:
        timer.stop()
    assert idle()
    assert QThreadPool.globalInstance().waitForDone(3000)
    QApplication.processEvents()
    assert idle()


def _wait_project_creation(dialog):
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: loop.quit() if dialog._worker is None else None)
    timer.start()
    try:
        _run_event_loop(loop, 5000)
    finally:
        timer.stop()
    assert dialog._worker is None
    QApplication.processEvents()


def _run_project_creation_work_inline(dialog, monkeypatch):
    def run(work, on_result, on_error):
        try:
            result = work()
        except Exception as exc:
            on_error(str(exc))
        else:
            on_result(result)
        dialog._worker_finished()

    monkeypatch.setattr(dialog, "_start_worker", run)


def test_project_viewer_shows_hooks_without_running_or_rewriting(tmp_path):
    _app()
    project = tmp_path / "mutagen.yml"
    source = "sync: {}\nbeforeCreate:\n  - touch sentinel\n"
    project.write_text(source, encoding="utf-8")

    dialog = _viewer(project)
    dialog._watch_current_project()

    assert "touch sentinel" in dialog.summary.toPlainText()
    assert "never executed" in dialog.summary.toPlainText()
    assert dialog.yaml.toPlainText() == source
    assert project.read_text(encoding="utf-8") == source


def test_project_viewer_explains_action_availability_requirements(tmp_path):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")

    no_executor = _viewer(project)
    assert not no_executor.actions_button.isEnabled()
    assert "Select a Mutagen CLI" in no_executor.actions_button.toolTip()
    no_executor._show_actions()

    no_audit = _viewer(project, executor=object())
    assert not no_audit.actions_button.isEnabled()
    assert "audit path is required" in no_audit.actions_button.toolTip()

    ready = _viewer(project, executor=object(), audit_path=tmp_path / "audit.jsonl")
    assert ready.actions_button.isEnabled()


def test_project_viewer_does_not_readd_already_watched_project_paths(tmp_path):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    dialog = _viewer(project)
    watched_file = str(dialog.current.path)
    watched_directory = str(dialog.current.path.parent)

    original_generation = dialog._watch_generation
    dialog._watch_current_project()
    assert dialog._watch_path == watched_file
    assert dialog._watch_generation == original_generation
    assert watched_directory == str(dialog.current.path.parent)


def test_project_viewer_replaces_watch_generation_and_skips_unchanged_refresh(tmp_path):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    dialog = _viewer(project)
    previous_generation = dialog._watch_generation
    replacement = tmp_path / "replacement.yml"
    replacement.write_text("forward: {}\n", encoding="utf-8")
    dialog._loading_path = replacement
    dialog._loading = True
    dialog._watch_current_project()
    assert dialog._watch_generation > previous_generation
    assert dialog._watch_path == str(replacement)
    dialog._loading = False
    dialog._loading_path = None

    dialog._refresh_timer.timeout.emit()
    _wait_viewer(dialog)


def test_project_viewer_renders_effective_settings_commands_and_retained_keys(tmp_path):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    dialog = _viewer(project)
    snapshot = replace(
        dialog.current,
        sessions=(
            ProjectSession("build", "sync", False, "./source", "dev@example:/srv"),
            ProjectSession(
                "web",
                "forward",
                None,
                "tcp:localhost:8080",
                "tcp:localhost:80",
                (("watch.mode", "portable"),),
            ),
        ),
        sync_default_settings=(("ignore.vcs", "true"),),
        commands=(("logs", "echo logs"),),
        unknown_root_keys=("x-local-note",),
        warnings=("unknown extension is retained",),
    )

    dialog._render(snapshot)
    text = dialog.summary.toPlainText()

    assert "Sync sessions: 1" in text
    assert "Forward sessions: 1" in text
    assert "flushOnCreate disabled" in text
    assert "Effective watch.mode: portable" in text
    assert "Sync default values:" in text
    assert "logs: echo logs" in text
    assert "Other root keys retained in source:" in text
    assert "Validation notes:" in text


def test_project_details_and_action_preview_use_czech_labels(tmp_path, monkeypatch):
    _app()
    monkeypatch.setattr(project_viewer_module, "active_language", lambda: "cs")
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\nbeforeCreate:\n  - echo sentinel\n", encoding="utf-8")

    viewer = _viewer(project)
    preview = NativeProjectActionDialog(
        viewer.current, object(), tmp_path / "audit.jsonl", ActionPlanner(now=lambda: 0.0)
    )
    preview.action.setCurrentIndex(preview.action.findData("start"))
    _wait_action_preview(preview)

    assert "Adresář projektu:" in viewer.summary.toPlainText()
    assert "Přesné argumenty příkazu (JSON):" in preview.preview.toPlainText()
    assert '"start"' in preview.preview.toPlainText()
    assert "echo sentinel" in preview.preview.toPlainText()


def test_project_manager_selection_uses_reference_id(tmp_path):
    _app()
    project = tmp_path / "project" / "mutagen.yml"
    store_path = tmp_path / "mutagen-projects.json"
    reference = ProjectReferenceStore(store_path).add(project)

    dialog = NativeProjectManagerDialog(store_path)
    dialog.table.selectRow(0)

    assert dialog.selected_reference() == reference


def test_project_viewer_debounces_external_file_changes(tmp_path):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    dialog = _viewer(project)

    project.write_text("sync:\n  app:\n    alpha: ./src\n", encoding="utf-8")
    dialog._schedule_external_refresh()
    dialog._schedule_external_refresh()
    assert dialog._refresh_timer.isSingleShot()
    assert dialog._refresh_timer.interval() == 300
    assert dialog._refresh_timer.isActive()
    dialog._refresh_timer.timeout.emit()
    _wait_viewer(dialog)

    assert "alpha: ./src" in dialog.diff.toPlainText()
    assert dialog.current.sha256 != dialog.baseline.sha256


def test_project_action_preview_lists_hooks_and_resets_consent_on_change(tmp_path):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\nbeforeCreate:\n  - docker compose up -d\n", encoding="utf-8")

    class Executor:
        def run(self, argv, *, timeout_seconds, readonly=False):
            raise AssertionError("Preview must not execute commands.")

    dialog = NativeProjectActionDialog(
        load_native_project(project), Executor(), tmp_path / "project-actions.jsonl"
    )
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    _wait_action_preview(dialog)

    assert "docker compose up -d" in dialog.preview.toPlainText()
    assert "--project-file" in dialog.preview.toPlainText()
    assert "Risk: R3" in dialog.preview.toPlainText()
    assert "Typed confirmation required: APPLY project:" in dialog.preview.toPlainText()
    dialog.consent.setChecked(True)
    dialog.shell_consent.setChecked(True)
    dialog.action.setCurrentIndex(dialog.action.findData("list"))
    _wait_action_preview(dialog)
    assert not dialog.consent.isChecked()
    assert not dialog.shell_consent.isChecked()


def _accept_project_confirmation(monkeypatch, text):
    def accept_prompt(prompt):
        prompt.setTextValue(text)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QInputDialog, "exec", accept_prompt)


def test_project_action_missing_shell_consent_cancels_planner_lock(tmp_path, monkeypatch):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\nbeforeCreate:\n  - echo test\n", encoding="utf-8")

    class Executor:
        def __init__(self):
            self.calls = []

        def run(self, argv, *, timeout_seconds, readonly=False):
            self.calls.append(argv)
            raise AssertionError("Missing shell consent must not execute the CLI.")

    executor = Executor()
    planner = ActionPlanner(now=lambda: 1.0)
    dialog = NativeProjectActionDialog(
        load_native_project(project), executor, tmp_path / "project-actions.jsonl", planner
    )
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    _wait_action_preview(dialog)
    preview_plan = prepare_action_plan(dialog.current_plan(), planner)
    typed_confirmation = preview_plan.typed_confirmation
    planner.cancel(preview_plan.plan_id)

    _accept_project_confirmation(monkeypatch, typed_confirmation)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    dialog.consent.setChecked(True)

    dialog.execute()

    assert warnings == ["Explicit consent is required for project hooks or shell commands."]
    assert executor.calls == []
    assert planner.audit[-1].decision == "cancelled"
    _wait_action_preview(dialog)
    retry_plan = prepare_action_plan(dialog.current_plan(), planner)
    planner.cancel(retry_plan.plan_id)


def test_replica_project_start_typed_confirmation_cancel_never_runs(tmp_path, monkeypatch):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text(
        "sync:\n  app:\n    alpha: ./src\n    beta: ./replica\n    mode: one-way-replica\n",
        encoding="utf-8",
    )

    class Executor:
        def __init__(self):
            self.calls = []

        def run(self, argv, *, timeout_seconds, readonly=False):
            self.calls.append((argv, timeout_seconds, readonly))
            raise AssertionError("A cancelled R3 project start must not execute.")

    executor = Executor()
    planner = ActionPlanner(now=lambda: 1.0)
    dialog = NativeProjectActionDialog(
        load_native_project(project), executor, tmp_path / "project-actions.jsonl", planner
    )
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    _wait_action_preview(dialog)
    dialog.consent.setChecked(True)
    typed_prompts = []
    monkeypatch.setattr(
        QInputDialog,
        "exec",
        lambda _prompt: typed_prompts.append(True) or QDialog.DialogCode.Rejected,
    )

    dialog.execute()

    assert "Risk: R3" in dialog.preview.toPlainText()
    assert typed_prompts == [True]
    assert executor.calls == []
    assert planner.audit[-1].decision == "cancelled"


def test_project_creation_preview_requires_valid_new_file_path(tmp_path, monkeypatch):
    _app()
    dialog = NativeProjectCreationDialog()
    _run_project_creation_work_inline(dialog, monkeypatch)

    dialog.preview()
    assert not dialog.create_button.isEnabled()
    assert "Choose the new project file path." in dialog.status.text()

    dialog.path.setText(str(tmp_path / "wrong-name.yml"))
    dialog.preview()
    assert "must be named mutagen.yml" in dialog.status.text()

    dialog.path.setText(str(tmp_path / "missing" / "mutagen.yml"))
    dialog.preview()
    assert "directory must already exist" in dialog.status.text()

    dialog.path.setText(str(tmp_path / "mutagen.yml"))
    dialog.preview()
    assert dialog.create_button.isEnabled()
    assert "Preview valid" in dialog.status.text()

    (tmp_path / "mutagen.yml").write_text("sync: {}\n", encoding="utf-8")
    dialog.preview()
    assert (tmp_path / "mutagen.yml").read_text() == "sync: {}\n"
    assert "never overwrites" in dialog.status.text()


@pytest.mark.parametrize(
    "kind,entry,corrected",
    [
        ("sync", 'alpha: ""\n    beta: host:/app', 'alpha: "./local path"\n    beta: host:/app'),
        (
            "forward",
            'source: "   "\n    destination: tcp:localhost:80',
            "source: tcp:localhost:8080\n    destination: tcp:localhost:80",
        ),
    ],
)
def test_project_creation_preview_blocks_blank_endpoint_until_corrected(
    tmp_path, monkeypatch, kind, entry, corrected
):
    _app()
    dialog = NativeProjectCreationDialog()
    _run_project_creation_work_inline(dialog, monkeypatch)
    target = tmp_path / "mutagen.yml"
    dialog.path.setText(str(target))
    dialog.yaml.setPlainText(f"{kind}:\n  test:\n    {entry}\n")
    dialog.preview()
    assert "blank" in dialog.status.text()
    assert not dialog.create_button.isEnabled()
    assert not target.exists()
    dialog.yaml.setPlainText(f"{kind}:\n  test:\n    {corrected}\n")
    dialog.preview()
    assert "Preview valid" in dialog.status.text()
    assert dialog.create_button.isEnabled()
    assert not target.exists()


def test_project_creation_preview_leaves_destination_untouched(tmp_path, monkeypatch):
    _app()
    audit_path = tmp_path / "mutagen.yml"
    dialog = NativeProjectCreationDialog()
    _run_project_creation_work_inline(dialog, monkeypatch)
    dialog.path.setText(str(audit_path))

    dialog.preview()

    assert dialog.create_button.isEnabled()
    assert not audit_path.exists()


def test_closed_project_dialogs_ignore_late_callbacks(tmp_path):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")

    creation = NativeProjectCreationDialog()
    creation._creation_finished(None)
    creation._writing = True
    close_event = QCloseEvent()
    creation.closeEvent(close_event)
    assert not close_event.isAccepted()
    creation._writing = False
    creation.close()
    creation.reject()
    creation.preview()
    creation.create_file()
    creation._worker_failed("late failure")
    creation._creation_finished(None)
    assert creation.created_path is None

    action = NativeProjectActionDialog(
        load_native_project(project), object(), tmp_path / "actions.jsonl"
    )
    _wait_action_preview(action)
    action.refresh_preview()
    _wait_action_preview(action)
    generation = action._preview_generation
    action._preview_plan = None
    with pytest.raises(project_viewer_module.ProjectActionError):
        action.current_plan()
    assert action._preview_key_for(generation - 1) is None
    assert not action._finish_preview(generation - 1, None, None, None, False, "")
    action._preview_succeeded(None)
    action._preview_succeeded(())
    action._preview_succeeded(("generation", None, None, False, None, None))
    action._preview_succeeded((generation, None, None, False, None, None))
    assert action._finish_preview(generation, None, None, None, False, "preview missing")
    action._preview_failed("no active worker")
    action.reject()
    action.refresh_preview()
    action._preview_succeeded((action._preview_generation, None, None, False, None, None))
    action._preview_failed("late failure")
    assert not action._preview_pending

    viewer = _viewer(project)
    snapshot = viewer.current
    watch_generation = viewer._watch_generation
    callbacks = []
    viewer._worker_result_callback = lambda value: callbacks.append(("result", value))
    viewer._load_succeeded((viewer._load_generation, snapshot))
    viewer._load_succeeded((viewer._load_generation, snapshot))
    viewer._worker_error_callback = lambda value: callbacks.append(("error", value))
    viewer._load_succeeded((viewer._load_generation, "late error"))
    viewer._show_actions()
    viewer._load_succeeded((viewer._load_generation, object()))
    viewer.reject()
    viewer._load_project(project, purpose="initial")
    viewer._load_succeeded(object())
    viewer._load_succeeded((viewer._load_generation - 1, None))
    viewer._load_succeeded((viewer._load_generation, None))
    viewer._watch_ready(watch_generation)
    viewer._watch_changed(watch_generation - 1)
    viewer._watch_changed(watch_generation)
    viewer._watch_failed(watch_generation)
    viewer._poll_project()
    viewer._schedule_external_refresh()
    viewer._refresh_external_change()
    assert viewer.current is snapshot

    class Executor:
        def run(self, _argv, *, timeout_seconds, readonly=False):
            raise AssertionError("Missing audit path must block action opening.")

    no_audit_viewer = _viewer(project, executor=Executor())
    no_audit_viewer._show_actions()


def test_project_creation_chooser_cancel_and_create_success(tmp_path, monkeypatch):
    _app()
    dialog = NativeProjectCreationDialog()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args: ("", ""))
    dialog.choose_path()
    assert dialog.path.text() == ""

    project = tmp_path / "mutagen.yml"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args: (str(project), ""))
    dialog.choose_path()
    dialog.preview()
    _wait_project_creation(dialog)
    assert dialog.create_button.isEnabled()
    dialog.create_file()
    _wait_project_creation(dialog)

    assert dialog.created_path == project
    assert project.is_file()


def test_project_creation_locks_dialog_until_worker_finishes(tmp_path, monkeypatch):
    from threading import Event

    _app()
    project = tmp_path / "mutagen.yml"
    dialog = NativeProjectCreationDialog()
    dialog.path.setText(str(project))
    dialog.preview()
    _wait_project_creation(dialog)
    entered, release = Event(), Event()
    create = project_viewer_module.create_native_project_file

    def delayed_create(path, text):
        entered.set()
        assert release.wait(3)
        return create(path, text)

    monkeypatch.setattr(project_viewer_module, "create_native_project_file", delayed_create)
    dialog.create_file()
    assert entered.wait(2)
    assert dialog._writing
    assert not dialog.path.isEnabled()
    assert not dialog.yaml.isEnabled()
    assert not dialog.browse_button.isEnabled()
    assert not dialog.cancel_button.isEnabled()
    dialog.reject()
    assert not dialog._closed
    release.set()
    _wait_project_creation(dialog)
    assert dialog.created_path == project


def test_project_creation_reports_failure_after_file_written(tmp_path, monkeypatch):
    _app()
    project = tmp_path / "mutagen.yml"
    dialog = NativeProjectCreationDialog()
    dialog.path.setText(str(project))
    dialog.preview()
    _wait_project_creation(dialog)
    create = project_viewer_module.create_native_project_file

    def create_then_fail(path, text):
        snapshot = create(path, text)
        raise project_viewer_module.ProjectStoreError(
            f"Project file was created at {snapshot.path}, but verification failed: simulated"
        )

    monkeypatch.setattr(project_viewer_module, "create_native_project_file", create_then_fail)
    dialog.create_file()
    _wait_project_creation(dialog)

    assert project.is_file()
    assert dialog.created_path is None
    assert "verification failed" in dialog.status.text()
    assert "simulated" in dialog.status.text()


def test_project_creation_discards_preview_when_disabled_input_changes(tmp_path, monkeypatch):
    from threading import Event

    _app()
    dialog = NativeProjectCreationDialog()
    dialog.path.setText(str(tmp_path / "mutagen.yml"))
    entered, release = Event(), Event()
    validate = project_viewer_module.validate_native_project_text

    def delayed_validate(text):
        entered.set()
        assert release.wait(3)
        return validate(text)

    monkeypatch.setattr(project_viewer_module, "validate_native_project_text", delayed_validate)
    dialog.preview()
    assert entered.wait(2)
    dialog.path.setText(str(tmp_path / "other" / "mutagen.yml"))
    dialog.yaml.setPlainText("sync: {}\n")
    release.set()
    _wait_project_creation(dialog)

    assert dialog._preview_input is None
    assert not dialog._preview_blocked
    assert dialog.create_button.isEnabled()


def test_project_creation_validation_and_write_run_off_gui_thread(tmp_path, monkeypatch):
    from threading import get_ident

    _app()
    gui_thread = get_ident()
    worker_threads = {}
    validate = project_viewer_module.validate_native_project_text
    create = project_viewer_module.create_native_project_file

    def track_validate(text):
        worker_threads["validate"] = get_ident()
        return validate(text)

    def track_create(path, text):
        worker_threads["create"] = get_ident()
        return create(path, text)

    monkeypatch.setattr(project_viewer_module, "validate_native_project_text", track_validate)
    monkeypatch.setattr(project_viewer_module, "create_native_project_file", track_create)
    project = tmp_path / "mutagen.yml"
    dialog = NativeProjectCreationDialog()
    dialog.path.setText(str(project))
    dialog.preview()
    _wait_project_creation(dialog)
    assert worker_threads["validate"] != gui_thread

    dialog.create_file()
    _wait_project_creation(dialog)
    assert worker_threads["create"] != gui_thread
    assert dialog.created_path == project


def test_project_creation_submit_failure_restores_ui_without_writing(tmp_path, monkeypatch):
    _app()
    project = tmp_path / "mutagen.yml"
    dialog = NativeProjectCreationDialog()
    dialog.path.setText(str(project))
    dialog.preview()
    _wait_project_creation(dialog)

    class FailedPool:
        def start(self, _worker):
            raise RuntimeError("worker submission rejected")

    monkeypatch.setattr(QThreadPool, "globalInstance", lambda: FailedPool())
    dialog.create_file()

    assert not project.exists()
    assert dialog._worker is None
    assert not dialog._writing
    assert dialog.path.isEnabled()
    assert dialog.yaml.isEnabled()
    assert dialog.browse_button.isEnabled()
    assert dialog.preview_button.isEnabled()
    assert dialog.cancel_button.isEnabled()
    assert dialog.create_button.isEnabled()
    assert "worker submission rejected" in dialog.status.text()


def test_project_viewer_controls_follow_validity_and_audit_requirements(tmp_path):
    _app()
    invalid = tmp_path / "invalid.yml"
    invalid.write_text("sync: [", encoding="utf-8")

    invalid_viewer = _viewer(invalid, audit_path=tmp_path / "audit.jsonl")
    assert not invalid_viewer.edit_button.isEnabled()
    assert not invalid_viewer.reference_button.isEnabled()
    assert "Invalid native project" in invalid_viewer.summary.toPlainText()

    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    no_audit = _viewer(project)
    assert no_audit.edit_button.isEnabled()
    assert "Select a Mutagen CLI" in no_audit.actions_button.toolTip()

    no_executor = _viewer(project, audit_path=tmp_path / "audit.jsonl")
    assert no_executor.edit_button.isEnabled()
    assert not no_executor.actions_button.isEnabled()
    assert "Select a Mutagen CLI" in no_executor.actions_button.toolTip()


def test_project_viewer_open_another_cancel_and_refresh_updates_snapshot(tmp_path, monkeypatch):
    _app()
    original = tmp_path / "mutagen.yml"
    original.write_text("sync: {}\n", encoding="utf-8")
    other = tmp_path / "other.yml"
    other.write_text("forward: {}\n", encoding="utf-8")
    viewer = _viewer(original)

    monkeypatch.setattr(project_viewer_module, "active_language", lambda: "cs")
    picker_titles = []
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda _parent, title, *_args: (picker_titles.append(title) or "", ""),
    )
    viewer.open_another()
    assert picker_titles == ["Načíst nativní projekt Mutagenu"]
    _wait_viewer(viewer)
    assert viewer.current.path == original

    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda _parent, title, *_args: (picker_titles.append(title) or str(other), ""),
    )
    viewer.open_another()
    assert picker_titles == ["Načíst nativní projekt Mutagenu"] * 2
    _wait_viewer(viewer)
    assert viewer.current.path == other
    assert viewer.tabs.currentWidget() is viewer.summary
    assert viewer.diff.toPlainText() == "Nejsou zjištěny žádné externí změny."

    other.write_text("forward:\n  defaults:\n    watch: true\n", encoding="utf-8")
    viewer.refresh_project()
    _wait_viewer(viewer)
    assert "watch: true" in viewer.yaml.toPlainText()
    assert viewer.tabs.currentWidget() is viewer.diff
    assert viewer.reference_button.isEnabled() is False


def test_project_viewer_add_reference_handles_error_and_success(tmp_path, monkeypatch):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")

    class Store:
        def __init__(self, fail=False):
            self.fail = fail
            self.added = []

        def add(self, path):
            if self.fail:
                raise OSError("reference write failed")
            self.added.append(path)
            return type("Reference", (), {"name": "mutagen.yml"})()

    monkeypatch.setattr(project_viewer_module, "active_language", lambda: "cs")
    messages = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: messages.append(args))
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args))

    viewer_without_store = _viewer(project)
    viewer_without_store.add_reference()
    assert messages == []

    failing_store = Store(fail=True)
    _viewer(project, failing_store).add_reference()
    assert messages[-1][1] == "Nativní projekt Mutagenu"

    store = Store()
    _viewer(project, store).add_reference()
    assert store.added == [project]
    assert messages[-1][1:] == (
        "Nativní projekt Mutagenu",
        "Lokální reference přidána: mutagen.yml\n\nSoubor nativního projektu zůstal beze změny.",
    )


def test_project_viewer_baseline_edit_and_action_dialog_gates(tmp_path, monkeypatch):
    _app()
    monkeypatch.setattr(project_viewer_module, "active_language", lambda: "cs")
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    audit = tmp_path / "audit.jsonl"
    viewer = _viewer(project)

    viewer.accept_current_baseline()
    assert viewer.baseline == viewer.current
    assert (
        viewer.diff.toPlainText()
        == "Aktuální zdroj nastaven jako nová základna porovnání v paměti."
    )

    # A local edit is available without an audit path. Cancel the actual editor
    # instead of leaving a modal window open in an unattended test.
    with monkeypatch.context() as cancelled:
        cancelled.setattr(
            project_viewer_module.ProjectYamlEditorDialog,
            "exec",
            lambda _dialog: QDialog.DialogCode.Rejected,
        )
        viewer.edit_yaml()
    assert viewer.current.path == project
    assert not audit.exists()
    viewer.open_actions()
    assert viewer.tabs.currentWidget() is viewer.diff

    class Editor:
        def __init__(self, *_args):
            self.receipt = SimpleNamespace(
                write=SimpleNamespace(new_sha256=hashlib.sha256(project.read_bytes()).hexdigest())
            )

        def exec(self):
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(project_viewer_module, "ProjectYamlEditorDialog", Editor)
    editor_viewer = _viewer(project, audit_path=audit)
    editor_viewer.edit_yaml()
    _wait_viewer(editor_viewer)
    assert editor_viewer.current.path == project
    assert editor_viewer.diff.toPlainText() == (
        "YAML projektu byl uložen. Náhled a spuštění akcí projektu proveďte samostatně."
    )

    class Executor:
        pass

    calls = []

    class ActionDialog:
        def __init__(self, *_args):
            pass

        def exec(self):
            calls.append("exec")
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(project_viewer_module, "NativeProjectActionDialog", ActionDialog)
    action_viewer = _viewer(project, executor=Executor(), audit_path=audit)
    action_viewer.open_actions()
    _wait_viewer(action_viewer)
    assert calls == ["exec"]


def test_project_manager_import_open_and_remove_decisions(tmp_path, monkeypatch):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    store_path = tmp_path / "references.json"
    store = ProjectReferenceStore(store_path)
    reference = store.add(project)
    manager = NativeProjectManagerDialog(store_path)

    monkeypatch.setattr(project_viewer_module, "active_language", lambda: "cs")
    picker_titles = []
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda _parent, title, *_args: (picker_titles.append(title) or "", ""),
    )
    manager.import_project()
    assert picker_titles == ["Načíst nativní projekt Mutagenu"]
    assert manager.table.rowCount() == 1

    invalid = tmp_path / "invalid.yml"
    invalid.write_text("sync: [", encoding="utf-8")
    messages = []
    invalid_viewers = []

    class InvalidViewer:
        def __init__(self, path, *_args, **_kwargs):
            invalid_viewers.append(path)

        def exec(self):
            return QDialog.DialogCode.Rejected

    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda _parent, title, *_args: (picker_titles.append(title) or str(invalid), ""),
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: messages.append("warning"))
    monkeypatch.setattr(project_viewer_module, "NativeProjectViewerDialog", InvalidViewer)
    manager.import_project()
    assert messages == []
    assert invalid_viewers == [str(invalid)]

    dialogs = []

    class Viewer:
        def __init__(self, *args, **kwargs):
            dialogs.append("viewer")

        def exec(self):
            return QDialog.DialogCode.Rejected

    monkeypatch.setattr(project_viewer_module, "NativeProjectViewerDialog", Viewer)
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda _parent, title, *_args: (picker_titles.append(title) or str(project), ""),
    )
    manager.import_project()
    assert picker_titles == ["Načíst nativní projekt Mutagenu"] * 3
    manager.table.selectRow(0)
    manager.open_selected()
    assert dialogs == ["viewer", "viewer"]

    manager.table.setCurrentCell(-1, -1)
    manager.open_selected()
    manager.remove_selected()
    assert manager.reference_store.references == [reference]
    questions = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args: questions.append(args) or QMessageBox.StandardButton.Cancel,
    )
    manager.table.selectRow(0)
    manager.remove_selected()
    assert questions[-1][1:3] == (
        "Odebrat referenci projektu",
        f"Odstranit místní referenci pro {reference.name}? Soubor nativního projektu zůstane beze změny.",
    )
    assert manager.reference_store.references == [reference]

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: QMessageBox.StandardButton.Yes,
    )
    manager.remove_selected()
    assert manager.reference_store.references == []


@pytest.mark.parametrize(
    ("fail_postcheck", "expected"),
    [
        (False, "Project state verified."),
        (True, "list verification failed"),
    ],
)
def test_project_action_execute_reports_success_and_postcheck_failure(
    tmp_path, monkeypatch, fail_postcheck, expected
):
    from types import SimpleNamespace

    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    calls = []

    class Executor:
        def run(self, argv, *, timeout_seconds, readonly=False):
            calls.append((argv, timeout_seconds, readonly))
            if fail_postcheck and argv[1:2] == ("list",) and argv[0] == "sync":
                raise OSError("list verification failed")
            if argv[:2] == ("project", "start") and "--help" not in argv:
                from pathlib import Path

                approved = Path(argv[-1])
                approved.with_name(approved.name + ".lock").write_text(
                    "proj_" + "a" * 43, encoding="ascii"
                )
            return SimpleNamespace(
                stdout="[]" if argv[1] == "list" else "", stderr="", returncode=0
            )

    messages = []
    monkeypatch.setattr(
        QMessageBox,
        "information",
        lambda _parent, _title, message: messages.append(message),
    )
    planner = ActionPlanner(now=lambda: 1.0)
    from mutaui.projects.project_actions import project_target_id

    _accept_project_confirmation(monkeypatch, f"APPLY {project_target_id(project)}")
    dialog = NativeProjectActionDialog(
        load_native_project(project), Executor(), tmp_path / "audit.jsonl", planner
    )
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    _wait_action_preview(dialog)
    dialog.consent.setChecked(True)

    dialog.execute()

    assert len(calls) == (3 if fail_postcheck else 4)
    assert expected in messages[0]
    assert "[]" not in messages[0]


def test_project_action_preview_renders_risk_session_and_named_command_paths(tmp_path):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text(
        "sync:\n  app:\n    alpha: ./src\n    beta: ./replica\n    mode: one-way-replica\n"
        "beforeCreate:\n  - echo prepare\ncommands:\n  logs: echo logs\n",
        encoding="utf-8",
    )

    class Executor:
        pass

    dialog = NativeProjectActionDialog(
        load_native_project(project), Executor(), tmp_path / "audit.jsonl"
    )
    _wait_action_preview(dialog)
    assert "Sync app" in dialog.preview.toPlainText()
    assert "None declared" not in dialog.preview.toPlainText()

    dialog.action.setCurrentIndex(dialog.action.findData("start"))

    _wait_action_preview(dialog)
    assert "Risk: R3" in dialog.preview.toPlainText()
    assert "Typed confirmation required" in dialog.preview.toPlainText()
    assert "Start creates all declared sessions" in dialog.preview.toPlainText()
    for action, description in (
        ("flush", "Flush triggers synchronization"),
        ("reset", "Reset clears synchronization history"),
        ("terminate", "Terminate ends project sessions"),
    ):
        dialog.action.setCurrentIndex(dialog.action.findData(action))
        _wait_action_preview(dialog)
        assert description in dialog.preview.toPlainText()

    dialog.action.setCurrentIndex(dialog.action.findData("run"))

    _wait_action_preview(dialog)
    dialog.command.setCurrentText("logs")
    assert "Custom shell command:" in dialog.preview.toPlainText()
    assert "echo logs" in dialog.preview.toPlainText()
    assert not dialog.shell_consent.isHidden()


@pytest.mark.parametrize(
    ("language", "title", "label", "cancel"),
    [
        (
            "en",
            "Second Confirmation",
            "Type APPLY sync-project to approve this project action.",
            "Cancel",
        ),
        ("cs", "Druhé potvrzení", "Akci projektu schválíte zadáním APPLY sync-project.", "Zrušit"),
    ],
)
def test_project_action_cancels_r3_plan_when_second_confirmation_is_declined(
    tmp_path, monkeypatch, language, title, label, cancel
):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    cancelled = []
    planner = type("Planner", (), {"cancel": lambda _self, plan_id: cancelled.append(plan_id)})()
    monkeypatch.setattr(
        project_viewer_module,
        "prepare_action_plan",
        lambda *_args, **_kwargs: type(
            "Plan",
            (),
            {
                "requires_typed_confirmation": True,
                "typed_confirmation": "APPLY sync-project",
                "plan_id": "plan-exact",
                "preflight_fingerprint": "fingerprint",
                "target_ids": (project_target_id(project),),
            },
        )(),
    )
    prompts = []
    monkeypatch.setattr(project_viewer_module, "active_language", lambda: language)

    def decline_prompt():
        prompt = QApplication.activeModalWidget()
        if isinstance(prompt, QInputDialog):
            prompts.append((prompt.windowTitle(), prompt.labelText(), prompt.cancelButtonText()))
        if isinstance(prompt, QDialog):
            prompt.reject()

    dialog = NativeProjectActionDialog(
        load_native_project(project),
        object(),
        tmp_path / "audit.jsonl",
        action_planner=planner,
    )
    dialog.action.setCurrentIndex(dialog.action.findData("reset"))
    _wait_action_preview(dialog)

    QTimer.singleShot(0, decline_prompt)
    dialog.execute()

    assert prompts == [(title, label, cancel)]
    assert cancelled == ["plan-exact"]


@pytest.mark.parametrize(
    (
        "requires_confirmation",
        "accepted",
        "confirmation",
        "postcheck_error",
        "postcheck_stdout",
        "expected_suffix",
    ),
    [
        (False, False, None, None, None, ""),
        (
            True,
            True,
            "APPLY project:exact-id",
            "audit write failed",
            None,
            "Action ran; verification or audit issue: audit write failed",
        ),
        (
            False,
            False,
            None,
            None,
            "unrelated-forward-session",
            "Project state verified.",
        ),
        (
            False,
            False,
            None,
            None,
            "",
            "Project state verified.",
        ),
    ],
)
def test_project_action_forwards_optional_exact_confirmation_to_planner(
    tmp_path,
    monkeypatch,
    requires_confirmation,
    accepted,
    confirmation,
    postcheck_error,
    postcheck_stdout,
    expected_suffix,
):
    from types import SimpleNamespace

    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    from mutaui.projects.project_actions import plan_project_action

    plan = plan_project_action(load_native_project(project), "start")
    action_plan = SimpleNamespace(
        requires_typed_confirmation=requires_confirmation,
        typed_confirmation="APPLY project:exact-id",
        plan_id="plan-exact",
        preflight_fingerprint="preflight-exact",
        target_ids=(project_target_id(project),),
    )
    consent_calls = []

    class Planner:
        def prepare(self, _request):
            return action_plan

        def consent(self, plan_id, **kwargs):
            consent_calls.append((plan_id, kwargs))
            return "consented-plan"

    prompts = []

    def finish_prompt(prompt):
        prompts.append(True)
        if accepted:
            prompt.setTextValue("APPLY project:exact-id")
            return QDialog.DialogCode.Accepted
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QInputDialog, "exec", finish_prompt)
    receipt = SimpleNamespace(
        action_result=SimpleNamespace(stdout="completed"),
        postcheck_error=postcheck_error,
        postcheck_result=(
            SimpleNamespace(stdout=postcheck_stdout) if postcheck_stdout is not None else None
        ),
    )
    execute_calls = []
    messages = []
    monkeypatch.setattr(
        project_viewer_module,
        "execute_project_action",
        lambda *args, **kwargs: execute_calls.append((args, kwargs)) or receipt,
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: messages.append(_args[-1]))

    dialog = NativeProjectActionDialog(
        load_native_project(project), object(), tmp_path / "audit.jsonl", Planner()
    )
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    _wait_action_preview(dialog)
    dialog._preview_plan = plan
    dialog._preview_target_id = project_target_id(project)
    dialog.execute()

    assert prompts == ([True] if requires_confirmation else [])
    assert len(consent_calls) == 1
    assert consent_calls[0][0] == "plan-exact"
    assert consent_calls[0][1]["typed_confirmation"] == confirmation
    assert consent_calls[0][1]["current_preflight_fingerprint"] == "preflight-exact"
    assert len(execute_calls) == 1
    assert len(messages) == 1
    assert messages[0].startswith("completed")
    assert "unrelated-forward-session" not in messages[0]
    if expected_suffix:
        assert expected_suffix in messages[0]


def test_project_action_execution_failure_warns_and_cancels_created_plan(tmp_path, monkeypatch):
    from types import SimpleNamespace

    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    from mutaui.projects.project_actions import plan_project_action

    plan = plan_project_action(load_native_project(project), "start")
    action_plan = SimpleNamespace(
        requires_typed_confirmation=False,
        plan_id="plan-failed",
        preflight_fingerprint="fingerprint",
        target_ids=(project_target_id(project),),
    )
    cancelled = []

    class Planner:
        def prepare(self, _request):
            return action_plan

        def consent(self, *_args, **_kwargs):
            return action_plan

        def cancel(self, plan_id):
            cancelled.append(plan_id)
            raise ValueError("already cancelled")

    planner = Planner()
    monkeypatch.setattr(
        project_viewer_module,
        "execute_project_action",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("execution failed")),
    )
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    dialog = NativeProjectActionDialog(
        load_native_project(project), object(), tmp_path / "audit.jsonl", planner
    )
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    _wait_action_preview(dialog)
    dialog._preview_plan = plan
    dialog._preview_target_id = project_target_id(project)

    dialog.execute()

    assert warnings == ["execution failed"]
    assert cancelled == ["plan-failed"]
    dialog.reject()


@pytest.mark.parametrize(
    ("accepted", "has_receipt", "writes_change"),
    [(False, False, False), (True, False, False), (True, True, True)],
)
def test_project_viewer_yaml_edit_requires_acceptance_and_receipt(
    tmp_path, monkeypatch, accepted, has_receipt, writes_change
):
    _app()
    project = tmp_path / "mutagen.yml"
    original = "sync: {}\n"
    changed = "sync: {}\ncommands:\n  logs: echo logs\n"
    project.write_text(original, encoding="utf-8")
    dialog = _viewer(project, audit_path=tmp_path / "audit.jsonl")

    class Editor:
        receipt = (
            SimpleNamespace(
                write=SimpleNamespace(
                    new_sha256=hashlib.sha256(
                        changed.replace("\n", os.linesep).encode()
                    ).hexdigest()
                )
            )
            if has_receipt
            else None
        )

        def __init__(self, *_args):
            pass

        def exec(self):
            if writes_change:
                project.write_text(changed, encoding="utf-8")
            return QDialog.DialogCode.Accepted if accepted else QDialog.DialogCode.Rejected

    monkeypatch.setattr(project_viewer_module, "ProjectYamlEditorDialog", Editor)
    dialog.edit_yaml()
    _wait_viewer(dialog)

    if writes_change:
        assert dialog.current.raw_text.replace("\r\n", "\n") == changed
        assert "Project YAML saved" in dialog.diff.toPlainText()
    else:
        assert project.read_text(encoding="utf-8").replace("\r\n", "\n") == original
        assert dialog.current.raw_text.replace("\r\n", "\n") == original


def test_project_viewer_yaml_edit_keeps_external_write_after_save_as_current(tmp_path, monkeypatch):
    _app()
    project = tmp_path / "mutagen.yml"
    original = "sync: {}\n"
    saved = "sync: {}\ncommands:\n  logs: echo saved\n"
    foreign = "sync: {}\ncommands:\n  logs: echo foreign\n"
    project.write_text(original, encoding="utf-8")
    dialog = _viewer(project, audit_path=tmp_path / "audit.jsonl")

    class Editor:
        receipt = SimpleNamespace(
            write=SimpleNamespace(
                new_sha256=hashlib.sha256(saved.replace("\n", os.linesep).encode()).hexdigest()
            )
        )

        def __init__(self, *_args):
            pass

        def exec(self):
            project.write_text(saved, encoding="utf-8")
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(project_viewer_module, "ProjectYamlEditorDialog", Editor)
    load_project = dialog._load_project

    def write_foreign_then_load(path, *, purpose, expected_sha256=None):
        project.write_text(foreign, encoding="utf-8")
        load_project(path, purpose=purpose, expected_sha256=expected_sha256)

    monkeypatch.setattr(dialog, "_load_project", write_foreign_then_load)
    dialog.edit_yaml()
    _wait_viewer(dialog)

    assert project.read_text(encoding="utf-8") == foreign
    assert dialog.baseline.raw_text.replace("\r\n", "\n") == original
    assert dialog.current.raw_text.replace("\r\n", "\n") == foreign
    assert "Project YAML changed again after the editor saved it." in dialog.diff.toPlainText()
    assert "echo foreign" in dialog.diff.toPlainText()


def test_project_viewer_yaml_edit_does_not_reload_after_switching_project(tmp_path, monkeypatch):
    _app()
    project = tmp_path / "mutagen.yml"
    other_project = tmp_path / "other.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    other_project.write_text("sync:\n  mode: two-way-safe\n", encoding="utf-8")
    dialog = _viewer(project, audit_path=tmp_path / "audit.jsonl")

    class Editor:
        receipt = SimpleNamespace(
            write=SimpleNamespace(new_sha256=hashlib.sha256(project.read_bytes()).hexdigest())
        )

        def __init__(self, *_args):
            pass

        def exec(self):
            dialog.current = load_native_project(other_project)
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(project_viewer_module, "ProjectYamlEditorDialog", Editor)
    loads = []
    monkeypatch.setattr(dialog, "_load_project", lambda *args, **kwargs: loads.append(args[0]))

    dialog.edit_yaml()

    assert loads == []
    assert dialog.current.path == other_project


def test_project_viewer_dirty_rescan_with_same_hash_keeps_editor_conflict_warning(
    tmp_path, monkeypatch
):
    _app()
    project = tmp_path / "mutagen.yml"
    original = "sync: {}\n"
    saved = "sync: {}\ncommands:\n  logs: echo saved\n"
    foreign = "sync: {}\ncommands:\n  logs: echo foreign\n"
    project.write_text(original, encoding="utf-8")
    dialog = _viewer(project, audit_path=tmp_path / "audit.jsonl")

    class Editor:
        receipt = SimpleNamespace(
            write=SimpleNamespace(
                new_sha256=hashlib.sha256(saved.replace("\n", os.linesep).encode()).hexdigest()
            )
        )

        def __init__(self, *_args):
            pass

        def exec(self):
            project.write_text(saved, encoding="utf-8")
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(project_viewer_module, "ProjectYamlEditorDialog", Editor)
    load_native = project_viewer_module.load_native_project
    during_editor_load = False

    def mark_dirty_during_editor_load(path):
        nonlocal during_editor_load
        snapshot = load_native(path)
        if (
            not during_editor_load
            and path == project
            and snapshot.raw_text.replace("\r\n", "\n") == saved
        ):
            during_editor_load = True
            dialog._external_dirty = True
            project.write_text(foreign, encoding="utf-8")
            return load_native(path)
        return snapshot

    monkeypatch.setattr(project_viewer_module, "load_native_project", mark_dirty_during_editor_load)
    dialog.edit_yaml()
    _wait_viewer(dialog)

    assert dialog._refresh_timer.isActive()
    dialog._refresh_timer.stop()
    dialog._refresh_external_change()
    _wait_viewer(dialog)

    assert dialog.current.raw_text.replace("\r\n", "\n") == foreign
    assert "Project YAML changed again after the editor saved it." in dialog.diff.toPlainText()


@pytest.mark.parametrize("accepted", [False, True])
def test_project_viewer_action_refreshes_after_accepted_action_only(
    tmp_path, monkeypatch, accepted
):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    dialog = _viewer(project, executor=object(), audit_path=tmp_path / "audit.jsonl")
    refreshes = []
    dialog.refresh_project = lambda: refreshes.append(True)

    class ActionDialog:
        def __init__(self, *_args):
            pass

        def exec(self):
            return QDialog.DialogCode.Accepted if accepted else QDialog.DialogCode.Rejected

    monkeypatch.setattr(project_viewer_module, "NativeProjectActionDialog", ActionDialog)
    dialog.open_actions()
    _wait_viewer(dialog)

    assert len(refreshes) == (1 if accepted else 0)


@pytest.mark.parametrize("invalidate_after_refresh", [True, False])
def test_project_viewer_action_stops_if_project_becomes_invalid_or_audit_is_missing(
    tmp_path, monkeypatch, invalidate_after_refresh
):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    audit_path = None if not invalidate_after_refresh else tmp_path / "audit.jsonl"
    dialog = _viewer(project, executor=object(), audit_path=audit_path)
    refreshes = []

    def refresh():
        refreshes.append(True)
        if invalidate_after_refresh:
            dialog.current = replace(dialog.current, valid=False)

    monkeypatch.setattr(
        project_viewer_module,
        "load_native_project",
        lambda path: replace(load_native_project(path), valid=False),
    )
    monkeypatch.setattr(
        project_viewer_module,
        "NativeProjectActionDialog",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("Actions must not open without a valid audited project")
        ),
    )

    dialog.open_actions()
    _wait_viewer(dialog)

    assert refreshes == []


@pytest.mark.parametrize(
    ("accepted", "created_path"),
    [(False, None), (True, None)],
)
def test_project_manager_create_stops_on_cancel_or_missing_created_path(
    tmp_path, monkeypatch, accepted, created_path
):
    _app()
    manager = NativeProjectManagerDialog(tmp_path / "references.json")

    class CreationDialog:
        def __init__(self, *_args):
            self.created_path = created_path

        def exec(self):
            return QDialog.DialogCode.Accepted if accepted else QDialog.DialogCode.Rejected

    monkeypatch.setattr(project_viewer_module, "NativeProjectCreationDialog", CreationDialog)
    monkeypatch.setattr(
        project_viewer_module,
        "NativeProjectViewerDialog",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("No viewer should open without a created path")
        ),
    )

    manager.create_project()


def test_project_manager_opens_viewer_after_successful_project_creation(tmp_path, monkeypatch):
    _app()
    project = tmp_path / "created.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    manager = NativeProjectManagerDialog(tmp_path / "references.json")
    opened = []

    class CreationDialog:
        created_path = project

        def __init__(self, *_args):
            pass

        def exec(self):
            return QDialog.DialogCode.Accepted

    class Viewer:
        def __init__(self, path, *_args, **_kwargs):
            opened.append(path)

        def exec(self):
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(project_viewer_module, "NativeProjectCreationDialog", CreationDialog)
    monkeypatch.setattr(project_viewer_module, "NativeProjectViewerDialog", Viewer)
    refreshes = []
    monkeypatch.setattr(manager, "refresh", lambda: refreshes.append(True))

    manager.create_project()

    assert opened == [project]
    assert refreshes == [True]


def test_project_recovery_is_visible_and_requires_separate_consent(tmp_path, monkeypatch):
    from mutaui.projects.project_execution import (
        ProjectExecutionLease,
        pending_project_executions,
        project_lock_path,
        read_project_identifier,
    )

    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    identifier = "proj_" + "a" * 43
    with (
        pytest.raises(RuntimeError),
        ProjectExecutionLease(project, project.read_bytes(), None, "start") as lease,
    ):
        lease.command(("project", "start", "--project-file", str(project)))
        project_lock_path(lease.snapshot).write_text(identifier, encoding="ascii")
        raise RuntimeError("interrupted")
    dialog = NativeProjectActionDialog(
        load_native_project(project), object(), tmp_path / "audit.jsonl"
    )
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    _wait_action_preview(dialog)
    assert not dialog.recovery_button.isHidden()
    assert not dialog.execute_button.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Cancel)
    dialog.recover_interrupted_action()
    assert pending_project_executions(project)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    messages = []
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: messages.append(_args[-1]))
    dialog.recover_interrupted_action()
    assert not pending_project_executions(project)
    _wait_action_preview(dialog)
    assert read_project_identifier(project) == identifier
    assert dialog.recovery_button.isHidden()
    assert "Project state recovered" in messages[0]
    assert not dialog.consent.isChecked()
    assert not dialog._running


def test_yaml_editor_preview_runs_off_gui_thread_and_closed_dialog_discards_result(
    tmp_path, monkeypatch
):
    import threading

    from PySide6.QtCore import QThreadPool

    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    snapshot = load_native_project(project)
    entered, release = threading.Event(), threading.Event()
    caller_thread = threading.get_ident()
    worker_threads = []

    def preview(_snapshot, _text):
        worker_threads.append(threading.get_ident())
        entered.set()
        assert release.wait(3)
        return object()

    monkeypatch.setattr(yaml_dialog_module, "preview_project_yaml_edit", preview)
    dialog = ProjectYamlEditorDialog(snapshot)
    dialog.stage_edit()
    assert entered.wait(1)
    assert not dialog.editor.isEnabled()
    dialog.reject()
    assert dialog.result() == QDialog.DialogCode.Rejected
    release.set()
    assert QThreadPool.globalInstance().waitForDone(3000)
    QApplication.processEvents()
    assert worker_threads and worker_threads[0] != caller_thread
    assert dialog.preview is None
    assert dialog.receipt is None


def test_yaml_editor_apply_blocks_close_until_worker_finishes(tmp_path, monkeypatch):
    import threading

    from PySide6.QtCore import QThreadPool

    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    snapshot = load_native_project(project)
    dialog = ProjectYamlEditorDialog(snapshot)
    dialog.editor.setPlainText(snapshot.raw_text + "# saved\n")
    dialog.preview = yaml_dialog_module.preview_project_yaml_edit(
        snapshot, dialog.editor.toPlainText()
    )
    entered, release = threading.Event(), threading.Event()
    apply_thread_ids = []

    def apply(_preview):
        apply_thread_ids.append(threading.get_ident())
        assert _preview is dialog.preview
        entered.set()
        assert release.wait(3)
        return object()

    monkeypatch.setattr(yaml_dialog_module, "apply_project_yaml_edit", apply)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    gui_callback_threads = []
    monkeypatch.setattr(
        QMessageBox,
        "information",
        lambda *_args: gui_callback_threads.append(threading.get_ident()),
    )
    dialog.apply_edit()
    assert entered.wait(1)
    assert not dialog.editor.isEnabled()
    assert not dialog.apply_button.isEnabled()
    close_event = QCloseEvent()
    dialog.closeEvent(close_event)
    assert not close_event.isAccepted()
    dialog.reject()
    assert dialog.result() == 0
    release.set()
    assert QThreadPool.globalInstance().waitForDone(3000)
    QApplication.processEvents()
    assert apply_thread_ids[0] != threading.get_ident()
    assert gui_callback_threads == [
        threading.get_ident(),
        threading.get_ident(),
    ]
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_project_viewer_load_is_off_thread_and_does_not_block_event_loop(tmp_path, monkeypatch):
    import threading

    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    entered, release = threading.Event(), threading.Event()
    gui_tick = threading.Event()
    worker_threads = []
    real_load = load_native_project

    def delayed_load(path):
        worker_threads.append(threading.get_ident())
        entered.set()
        assert release.wait(3)
        return real_load(path)

    monkeypatch.setattr(project_viewer_module, "load_native_project", delayed_load)
    caller_thread = threading.get_ident()
    dialog = NativeProjectViewerDialog(project)
    assert entered.wait(1)
    assert dialog._loading
    loop = QEventLoop()
    QTimer.singleShot(0, lambda: (gui_tick.set(), loop.quit()))
    loop.exec()
    assert gui_tick.is_set()
    release.set()
    assert QThreadPool.globalInstance().waitForDone(3000)
    QApplication.processEvents()
    assert worker_threads[0] != caller_thread
    assert not dialog._loading
    assert dialog.current.path == project


def test_project_viewer_drops_stale_path_result_and_closed_result(tmp_path, monkeypatch):
    import threading

    _app()
    first = tmp_path / "first.yml"
    second = tmp_path / "second.yml"
    first.write_text("sync: {}\n", encoding="utf-8")
    second.write_text("forward: {}\n", encoding="utf-8")
    entered, release = threading.Event(), threading.Event()
    real_load = load_native_project

    def delayed_first(path):
        if Path(path) == first:
            entered.set()
            assert release.wait(3)
        return real_load(path)

    from pathlib import Path

    monkeypatch.setattr(project_viewer_module, "load_native_project", delayed_first)
    dialog = NativeProjectViewerDialog(first)
    assert entered.wait(1)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args: (str(second), ""))
    dialog.open_another()
    _wait_viewer(dialog)
    assert dialog.current.path == second
    release.set()
    assert QThreadPool.globalInstance().waitForDone(3000)
    QApplication.processEvents()
    assert dialog.current.path == second

    entered.clear()
    release.clear()
    closed = NativeProjectViewerDialog(first)
    assert entered.wait(1)
    closed.close()
    assert closed._closed
    closed.reject()
    release.set()
    assert QThreadPool.globalInstance().waitForDone(3000)
    QApplication.processEvents()
    assert closed.current is None


def test_project_viewer_rescans_once_when_watcher_fires_during_load(tmp_path, monkeypatch):
    import threading

    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    entered, release = threading.Event(), threading.Event()
    calls = []
    real_load = load_native_project

    def delayed_first_read(path):
        calls.append(1)
        snapshot = real_load(path)
        if len(calls) == 1:
            entered.set()
            assert release.wait(3)
        return snapshot

    monkeypatch.setattr(project_viewer_module, "load_native_project", delayed_first_read)
    dialog = NativeProjectViewerDialog(project)
    assert entered.wait(1)
    project.write_text("sync:\n  app:\n    alpha: ./new\n", encoding="utf-8")
    dialog._schedule_external_refresh()
    release.set()

    loop = QEventLoop()
    poll = QTimer()

    def check_done():
        if (
            len(calls) >= 2
            and not dialog._loading
            and dialog.current is not None
            and "alpha: ./new" in dialog.current.raw_text
        ):
            loop.quit()

    poll.setInterval(5)
    poll.timeout.connect(check_done)
    poll.start()
    try:
        _run_event_loop(loop, 5000)
    finally:
        poll.stop()
    assert len(calls) == 2
    assert dialog.current is not None and "alpha: ./new" in dialog.current.raw_text


def test_project_viewer_queued_stale_result_does_not_disconnect_current_worker(
    tmp_path, monkeypatch
):
    import threading
    from pathlib import Path

    _app()
    first = tmp_path / "first.yml"
    second = tmp_path / "second.yml"
    first.write_text("sync: {}\n", encoding="utf-8")
    second.write_text("forward: {}\n", encoding="utf-8")
    entered, release = threading.Event(), threading.Event()
    real_load = load_native_project

    def delayed_first(path):
        if Path(path) == first:
            entered.set()
            assert release.wait(3)
        return real_load(path)

    monkeypatch.setattr(project_viewer_module, "load_native_project", delayed_first)
    dialog = NativeProjectViewerDialog(first)
    assert entered.wait(1)
    stale_generation = dialog._load_generation
    dialog._load_project(second, purpose="open")
    active_worker = dialog._active_worker
    dialog._load_succeeded((stale_generation, real_load(first)))
    assert dialog._active_worker is active_worker
    assert dialog._loading
    release.set()
    _wait_viewer(dialog)
    assert dialog.current.path == second


def test_project_viewer_loading_and_error_status_are_localized_and_accessible(
    tmp_path, monkeypatch
):
    _app()
    project = tmp_path / "mutagen.yml"
    monkeypatch.setattr(project_viewer_module, "active_language", lambda: "cs")
    monkeypatch.setattr(localization_module, "active_language", lambda: "cs")
    monkeypatch.setattr(
        project_viewer_module,
        "load_native_project",
        lambda _path: (_ for _ in ()).throw(OSError("disk unavailable")),
    )
    dialog = NativeProjectViewerDialog(project)
    assert dialog.status.text() == "Načítání projektu…"
    assert dialog.status.accessibleName() == dialog.status.text()
    _wait_viewer(dialog)
    expected_error = "Projekt se nepodařilo načíst: disk unavailable"
    fallback_notice = (
        "Sledování v reálném čase není dostupné. Změny mohou být zjištěny se zpožděním."
    )
    assert dialog.status.text() == f"{expected_error}\n{fallback_notice}"
    assert dialog.status.accessibleName() == f"{expected_error}\n{fallback_notice}"


def test_project_viewer_failed_open_restores_watcher_for_current_path(tmp_path, monkeypatch):
    _app()
    current = tmp_path / "current.yml"
    missing = tmp_path / "missing.yml"
    current.write_text("sync: {}\n", encoding="utf-8")
    dialog = _viewer(current)
    real_load = load_native_project

    def fail_new_path(path):
        if str(path) == str(missing):
            raise OSError("temporary read failure")
        return real_load(path)

    monkeypatch.setattr(project_viewer_module, "load_native_project", fail_new_path)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args: (str(missing), ""))
    dialog.open_another()
    _wait_viewer(dialog)
    assert dialog.current.path == current
    assert dialog._watch_path == str(current)
    assert "temporary read failure" in dialog.status.text()


def test_project_viewer_pre_action_waits_for_rescan_after_dirty_signal(tmp_path, monkeypatch):
    import threading

    class WatchProcess(QObject):
        ready = Signal(int)
        changed = Signal(int)
        failed = Signal(int)
        finished = Signal()

        def __init__(self, _parent):
            super().__init__()
            self.generation = 0

        def set_path(self, _path):
            self.generation += 1
            return self.generation

        def close(self):
            self.finished.emit()

    _app()
    monkeypatch.setattr(project_viewer_module, "ProjectWatchProcess", WatchProcess)
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    dialog = _viewer(project, executor=object(), audit_path=tmp_path / "audit.jsonl")
    entered, release = threading.Event(), threading.Event()
    calls = []
    real_load = load_native_project
    shown = []

    def delayed_pre_action(path):
        calls.append(1)
        snapshot = real_load(path)
        if len(calls) == 1:
            entered.set()
            assert release.wait(3)
        return snapshot

    class ActionDialog:
        def __init__(self, snapshot, *_args):
            shown.append(snapshot)

        def exec(self):
            return QDialog.DialogCode.Rejected

    monkeypatch.setattr(project_viewer_module, "load_native_project", delayed_pre_action)
    monkeypatch.setattr(project_viewer_module, "NativeProjectActionDialog", ActionDialog)
    dialog.open_actions()
    assert entered.wait(1)
    project.write_text("sync:\n  app:\n    alpha: ./fresh\n", encoding="utf-8")
    dialog._schedule_external_refresh()
    release.set()

    loop = QEventLoop()
    poll = QTimer()

    def check_done():
        if shown:
            loop.quit()

    poll.setInterval(5)
    poll.timeout.connect(check_done)
    poll.start()
    try:
        _run_event_loop(loop, 5000)
    finally:
        poll.stop()
    assert len(calls) == 2
    assert shown and "alpha: ./fresh" in shown[0].raw_text


def test_project_viewer_close_stops_pending_watcher_timer(tmp_path):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    dialog = _viewer(project)
    dialog._schedule_external_refresh()
    assert dialog._refresh_timer.isActive()
    dialog.reject()
    assert not dialog._refresh_timer.isActive()
    assert not dialog._poll_timer.isActive()
    dialog._refresh_external_change()
    assert not dialog._loading


def test_project_viewer_polls_after_watcher_failure_and_recovers_missing_file(
    tmp_path, monkeypatch
):
    class WatchProcess(QObject):
        ready = Signal(int)
        changed = Signal(int)
        failed = Signal(int)
        finished = Signal()

        def __init__(self, _parent):
            super().__init__()
            self.generation = 0

        def set_path(self, _path):
            self.generation += 1
            return self.generation

        def close(self):
            self.finished.emit()

    project = tmp_path / "appears-later.yml"
    monkeypatch.setattr(project_viewer_module, "ProjectWatchProcess", WatchProcess)
    dialog = NativeProjectViewerDialog(project)
    _wait_viewer(dialog)
    generation = dialog._watch_generation
    dialog._watch_failed(generation)
    dialog._poll_timer.setInterval(250)
    dialog._poll_timer.start()
    assert "Periodic checks" in dialog.status.text()

    project.write_text("sync: {}\n", encoding="utf-8")
    loop = QEventLoop()
    poll = QTimer()

    def check_loaded_snapshot():
        snapshot = dialog.current
        if (
            snapshot is not None
            and snapshot.raw_text is not None
            and snapshot.raw_text.replace("\r\n", "\n") == "sync: {}\n"
            and "Periodic checks" in dialog.status.text()
        ):
            loop.quit()

    poll.timeout.connect(check_loaded_snapshot)
    poll.start(5)
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    timeout.start(3000)
    try:
        loop.exec()
    finally:
        poll.stop()
        timeout.stop()
    snapshot = dialog.current
    assert snapshot is not None and snapshot.raw_text is not None
    assert snapshot.raw_text.replace("\r\n", "\n") == "sync: {}\n"


def test_project_viewer_rechecks_after_watcher_registration_once(tmp_path, monkeypatch):
    class WatchProcess(QObject):
        ready = Signal(int)
        changed = Signal(int)
        failed = Signal(int)
        finished = Signal()

        def __init__(self, _parent):
            super().__init__()
            self.generation = 0

        def set_path(self, _path):
            self.generation += 1
            return self.generation

        def close(self):
            self.finished.emit()

    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    monkeypatch.setattr(project_viewer_module, "ProjectWatchProcess", WatchProcess)
    dialog = _viewer(project)
    real_load = load_native_project
    reads = []

    def count_load(path):
        reads.append(1)
        return real_load(path)

    monkeypatch.setattr(project_viewer_module, "load_native_project", count_load)
    project.write_text("sync:\n  app: ./changed\n", encoding="utf-8")
    generation = dialog._watch_generation
    dialog._watch_ready(generation)
    dialog._watch_ready(generation)

    loop = QEventLoop()
    poll = QTimer()
    poll.timeout.connect(
        lambda: (
            loop.quit()
            if dialog.current is not None and "./changed" in dialog.current.raw_text
            else None
        )
    )
    poll.start(5)
    try:
        _run_event_loop(loop, 3000)
    finally:
        poll.stop()
    assert dialog.current is not None and "./changed" in dialog.current.raw_text
    assert len(reads) == 1

    loop = QEventLoop()
    QTimer.singleShot(350, loop.quit)
    loop.exec()
    assert len(reads) == 1


def test_project_viewer_worker_start_failure_leaves_file_unmodified(tmp_path, monkeypatch):
    _app()
    project = tmp_path / "mutagen.yml"
    original = "sync: {}\n"
    project.write_text(original, encoding="utf-8")

    class FailedPool:
        def start(self, _worker):
            raise RuntimeError("worker submission rejected")

    monkeypatch.setattr(QThreadPool, "globalInstance", lambda: FailedPool())
    dialog = NativeProjectViewerDialog(project, audit_path=tmp_path / "audit.jsonl")

    assert not dialog._loading
    assert dialog._active_worker is None
    assert dialog.current is None
    assert "worker submission rejected" in dialog.status.text()
    assert not dialog.edit_button.isEnabled()
    assert project.read_text(encoding="utf-8") == original


def test_project_viewer_poll_during_failed_initial_load_reopens_path(tmp_path, monkeypatch):
    import threading

    class WatchProcess(QObject):
        ready = Signal(int)
        changed = Signal(int)
        failed = Signal(int)
        finished = Signal()

        def __init__(self, _parent):
            super().__init__()
            self.generation = 0

        def set_path(self, _path):
            self.generation += 1
            return self.generation

        def close(self):
            self.finished.emit()

    _app()
    project = tmp_path / "appears-later.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    entered, release = threading.Event(), threading.Event()
    calls = []
    real_load = load_native_project

    def fail_first_read(path):
        calls.append(1)
        if len(calls) == 1:
            entered.set()
            assert release.wait(3)
            raise OSError("temporary initial read failure")
        return real_load(path)

    monkeypatch.setattr(project_viewer_module, "ProjectWatchProcess", WatchProcess)
    monkeypatch.setattr(project_viewer_module, "load_native_project", fail_first_read)
    dialog = NativeProjectViewerDialog(project)
    dialog._poll_timer.setInterval(10)
    assert entered.wait(1)
    dialog._poll_project()
    assert dialog._external_dirty
    release.set()

    loop = QEventLoop()
    poll = QTimer()
    poll.setInterval(5)
    poll.timeout.connect(
        lambda: (
            loop.quit()
            if len(calls) >= 2 and not dialog._loading and dialog.current is not None
            else None
        )
    )
    poll.start()
    try:
        _run_event_loop(loop, 3000)
    finally:
        poll.stop()
    assert len(calls) >= 2
    assert dialog.current is not None and dialog.current.path == project


def test_project_viewer_ignores_delayed_watcher_event_after_project_switch(tmp_path, monkeypatch):
    class WatchProcess(QObject):
        ready = Signal(int)
        changed = Signal(int)
        failed = Signal(int)
        finished = Signal()

        def __init__(self, _parent):
            super().__init__()
            self.generation = 0

        def set_path(self, _path):
            self.generation += 1
            return self.generation

        def close(self):
            self.finished.emit()

    _app()
    first = tmp_path / "first.yml"
    second = tmp_path / "second.yml"
    first.write_text("sync: {}\n", encoding="utf-8")
    second.write_text("forward: {}\n", encoding="utf-8")
    monkeypatch.setattr(project_viewer_module, "ProjectWatchProcess", WatchProcess)
    dialog = _viewer(first)
    first_generation = dialog._watch_generation
    reads = []
    real_load = load_native_project

    def count_load(path):
        reads.append(Path(path))
        return real_load(path)

    from pathlib import Path

    monkeypatch.setattr(project_viewer_module, "load_native_project", count_load)
    dialog._load_project(second, purpose="open")
    _wait_viewer(dialog)
    second_generation = dialog._watch_generation
    first.write_text("sync:\n  app: ./wrong-file\n", encoding="utf-8")
    dialog._watch_changed(first_generation)

    loop = QEventLoop()
    QTimer.singleShot(350, loop.quit)
    loop.exec()
    assert dialog._watch_generation == second_generation
    assert dialog.current is not None and dialog.current.path == second
    assert reads == [second]


def test_project_viewer_skips_refresh_and_baseline_without_loaded_project(tmp_path, monkeypatch):
    import threading

    _app()
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    entered, release = threading.Event(), threading.Event()
    calls = []

    def blocked_failure(_path):
        calls.append(1)
        entered.set()
        assert release.wait(3)
        raise OSError("initial read failed")

    monkeypatch.setattr(project_viewer_module, "load_native_project", blocked_failure)
    dialog = NativeProjectViewerDialog(project)
    assert entered.wait(1)
    generation = dialog._load_generation
    dialog.refresh_project()
    dialog.accept_current_baseline()
    assert dialog._load_generation == generation
    assert dialog.baseline is None
    release.set()
    _wait_viewer(dialog)
    assert dialog.current is None

    # A watcher notification retries a failed initial read. Manual refresh
    # and baseline selection still require a successfully loaded snapshot.
    generation = dialog._load_generation
    dialog._refresh_external_change()
    _wait_viewer(dialog)
    assert dialog._load_generation == generation + 1
    assert len(calls) == 2
    assert dialog.current is None
    generation = dialog._load_generation
    call_count = len(calls)
    dialog.refresh_project()
    dialog.accept_current_baseline()
    assert len(calls) == call_count
    assert dialog._load_generation == generation
    assert dialog.baseline is None


def test_new_project_invalid_preview_blocks_creation_until_changed(tmp_path):
    _app()
    dialog = NativeProjectCreationDialog()
    assert not dialog.create_button.isEnabled()
    dialog.path.setText(str(tmp_path / "mutagen.yml"))
    assert dialog.create_button.isEnabled()
    dialog._preview_input = (dialog.path.text().strip(), dialog.yaml.toPlainText())
    dialog._preview_finished((False, ("Invalid",)))
    assert not dialog.create_button.isEnabled()
    dialog.yaml.setPlainText("sync: {}")
    assert dialog._preview_input is None
    assert dialog.create_button.isEnabled()
    dialog.close()


def _viewer_without_background_reads(project, monkeypatch):
    # Exercise the actual load/observation path deterministically; separately
    # tested watch/poll routes must not schedule an extra read during this fixture.
    monkeypatch.setattr(NativeProjectViewerDialog, "_watch_current_project", lambda _self: None)
    monkeypatch.setattr(NativeProjectViewerDialog, "_ensure_polling", lambda _self: None)
    return _viewer(project)


def test_project_viewer_distinguishes_empty_source_from_missing_and_restored(tmp_path, monkeypatch):
    _app()
    project = tmp_path / "empty.yml"
    project.write_bytes(b"")
    viewer = _viewer_without_background_reads(project, monkeypatch)
    baseline = viewer.baseline
    assert viewer.current.valid and viewer.current.raw_text == ""
    assert viewer.baseline_button.isEnabled()

    project.unlink()
    viewer.refresh_project(external=True)
    _wait_viewer(viewer)
    assert viewer.current.sha256 == baseline.sha256  # Actual legacy loader digest.
    assert not viewer.current.valid and viewer.current.raw_text is None
    assert viewer.baseline is baseline and not viewer.baseline_button.isEnabled()
    viewer.accept_current_baseline()
    assert viewer.baseline is baseline

    project.write_bytes(b"")
    viewer.refresh_project(external=True)
    _wait_viewer(viewer)
    assert viewer.current.valid and viewer.current.raw_text == ""
    assert viewer.baseline_button.isEnabled()
    viewer.accept_current_baseline()
    assert viewer.baseline is viewer.current
    viewer.close()


def test_project_viewer_recovers_initial_missing_to_real_empty_source(tmp_path, monkeypatch):
    _app()
    project = tmp_path / "appears-empty.yml"
    viewer = _viewer_without_background_reads(project, monkeypatch)
    assert not viewer.current.valid and viewer.current.raw_text is None
    assert not viewer.baseline_button.isEnabled()
    project.write_bytes(b"")
    viewer.refresh_project(external=True)
    _wait_viewer(viewer)
    assert viewer.current.valid and viewer.current.raw_text == ""
    assert viewer.baseline_button.isEnabled()
    viewer.close()


def test_project_viewer_accepts_observed_invalid_text_but_not_failed_current_read(
    tmp_path, monkeypatch,
):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_bytes(b"sync: {}\n")
    viewer = _viewer_without_background_reads(project, monkeypatch)
    baseline = viewer.baseline
    project.write_bytes(b"sync: [\n")
    viewer.refresh_project(external=True)
    _wait_viewer(viewer)
    observed = viewer.current
    assert not observed.valid and observed.raw_text == "sync: [\n"
    assert viewer.baseline_button.isEnabled()
    original_load = project_viewer_module.load_native_project

    def failed(_path):
        raise OSError("synthetic read failure")

    with monkeypatch.context() as patch:
        patch.setattr(project_viewer_module, "load_native_project", failed)
        viewer.refresh_project()
        _wait_viewer(viewer)
        assert viewer.current is observed and viewer.baseline is baseline
        assert not viewer.baseline_button.isEnabled()
        viewer.accept_current_baseline()
        assert viewer.baseline is baseline

    assert project_viewer_module.load_native_project is original_load
    viewer.refresh_project(external=True)
    _wait_viewer(viewer)
    assert viewer.current is observed  # Same complete observation skips rerender.
    assert viewer.baseline_button.isEnabled()
    viewer.accept_current_baseline()
    assert viewer.baseline is observed
    viewer.close()


def test_project_viewer_failed_open_other_path_keeps_last_observed_baseline_control(
    tmp_path, monkeypatch,
):
    _app()
    project = tmp_path / "mutagen.yml"
    project.write_bytes(b"sync: {}\n")
    viewer = _viewer_without_background_reads(project, monkeypatch)
    observed = viewer.current
    other = tmp_path / "other.yml"

    def failed(_path):
        raise OSError("synthetic different path failure")

    with monkeypatch.context() as patch:
        patch.setattr(project_viewer_module, "load_native_project", failed)
        viewer._load_project(other, purpose="open")
        _wait_viewer(viewer)
    assert viewer.current is observed and viewer.baseline_button.isEnabled()
    viewer.accept_current_baseline()
    assert viewer.baseline is observed
    viewer.close()
