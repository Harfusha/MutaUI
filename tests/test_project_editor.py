import hashlib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from threading import Event
from time import monotonic, sleep

import pytest
import shiboken6
from PySide6.QtCore import QEvent, QEventLoop, Qt, QThreadPool, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

import mutaui.projects.project_editor as project_editor
import mutaui.ui.project_yaml_editor_dialog as project_yaml_editor_dialog
from mutaui.adapters.yaml_config import load_yaml_file
from mutaui.adapters.yaml_config_editor import preview_yaml_text
from mutaui.projects.native_project import load_native_project
from mutaui.projects.project_editor import (
    ProjectEditError,
    ProjectEditPreview,
    apply_project_yaml_edit,
    preview_project_yaml_edit,
)
from mutaui.ui.project_viewer import NativeProjectViewerDialog
from mutaui.ui.project_yaml_editor_dialog import ProjectYamlEditorDialog


def _wait_for_editor_worker() -> None:
    app = QApplication.instance()
    assert app is not None
    pool = QThreadPool.globalInstance()
    deadline = monotonic() + 3
    while pool.activeThreadCount() and monotonic() < deadline:
        app.processEvents()
        sleep(0.001)
    app.processEvents()
    assert pool.activeThreadCount() == 0


def _wait_for_project_watcher_cleanup(manager, app, finished: list[bool]) -> None:
    manager_id = id(manager)
    if not finished:
        loop = QEventLoop()
        manager.finished.connect(loop.quit)
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
    assert finished, "viewer destruction did not finish its watcher process"
    assert not any(
        id(candidate) == manager_id for candidate in getattr(app, "_project_watch_processes", set())
    )


PROJECT = "# keep this comment\nsync:\n  app:\n    alpha: ./src\n    beta: host:/srv\n    mode: two-way-safe\n"
PROPOSAL = PROJECT.replace("two-way-safe", "one-way-safe")


def test_project_edit_preview_is_exact_comment_preserving_and_does_not_write(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    snapshot = load_native_project(path)

    preview = preview_project_yaml_edit(snapshot, PROPOSAL)

    assert "two-way-safe" in preview.yaml_preview.diff
    assert "one-way-safe" in preview.yaml_preview.diff
    assert "# keep this comment" in preview.yaml_preview.yaml_text
    assert path.read_text(encoding="utf-8") == PROJECT


def test_project_edit_requires_valid_semantics_and_fresh_source(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    snapshot = load_native_project(path)

    with pytest.raises(ProjectEditError, match="Invalid proposed"):
        preview_project_yaml_edit(snapshot, "sync: []\n")

    path.write_text(PROJECT.replace("./src", "./external"), encoding="utf-8")
    with pytest.raises(ProjectEditError, match="changed since it was loaded"):
        preview_project_yaml_edit(snapshot, PROPOSAL)


def test_project_edit_no_recovery_copy_and_stale_write_guards(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    preview = preview_project_yaml_edit(load_native_project(path), PROPOSAL)
    audit = tmp_path / "project-edit.jsonl"

    result = apply_project_yaml_edit(preview)

    assert result.write.backup_path is None
    assert path.read_text(encoding="utf-8") == PROPOSAL
    assert not audit.exists()

    with pytest.raises(ProjectEditError, match="changed after preview"):
        apply_project_yaml_edit(preview)


def test_project_edit_accepts_yaml_without_terminal_newline(tmp_path):
    path = tmp_path / "mutagen.yml"
    original = "sync: {app: {alpha: ./src, beta: host:/srv}}"
    proposed = "sync: {app: {alpha: ./src, beta: host:/new}}"
    path.write_text(original, encoding="utf-8")
    preview = preview_project_yaml_edit(load_native_project(path), proposed)

    result = apply_project_yaml_edit(preview)

    assert path.read_bytes() == preview.yaml_preview.yaml_bytes
    assert result.write.backup_path is None


def test_project_apply_rejects_changed_bytes_even_with_updated_proposed_hash(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    preview = preview_project_yaml_edit(load_native_project(path), PROPOSAL)
    changed_yaml = replace(
        preview.yaml_preview,
        yaml_bytes=b"sync:\n  app:\n    alpha: ./other\n    beta: host:/srv\n",
    )
    tampered = replace(
        preview,
        yaml_preview=changed_yaml,
        proposed_sha256=hashlib.sha256(changed_yaml.yaml_bytes).hexdigest(),
    )
    audit = tmp_path / "audit.jsonl"

    with pytest.raises(ProjectEditError, match="changed after review"):
        apply_project_yaml_edit(tampered)

    assert path.read_text(encoding="utf-8") == PROJECT
    assert not audit.exists()


def test_project_apply_revalidates_native_semantics_before_audit(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    current = load_yaml_file(path)
    yaml_preview = preview_yaml_text(current, "sync: []\n")
    preview = ProjectEditPreview(
        yaml_preview,
        path,
        current.sha256,
        hashlib.sha256(yaml_preview.yaml_bytes).hexdigest(),
    )
    audit = tmp_path / "audit.jsonl"

    with pytest.raises(ProjectEditError, match="Invalid proposed Mutagen project"):
        apply_project_yaml_edit(preview)

    assert path.read_text(encoding="utf-8") == PROJECT
    assert not audit.exists()


def test_project_yaml_editor_stages_diff_without_writing(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    dialog = ProjectYamlEditorDialog(load_native_project(path))
    dialog.editor.setPlainText(PROPOSAL)
    dialog.stage_edit()
    _wait_for_editor_worker()

    assert "one-way-safe" in dialog.diff.toPlainText()
    assert dialog.apply_button.isEnabled()
    assert path.read_text(encoding="utf-8") == PROJECT
    assert app is not None


def test_project_preview_rejects_wrong_name_and_invalid_snapshot(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    snapshot = load_native_project(path)

    with pytest.raises(ProjectEditError, match="named mutagen.yml"):
        preview_project_yaml_edit(replace(snapshot, path=tmp_path / "other.yml"), PROPOSAL)
    with pytest.raises(ProjectEditError, match="invalid or unreadable"):
        preview_project_yaml_edit(replace(snapshot, valid=False), PROPOSAL)


def test_project_edit_refuses_deleted_source(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    preview = preview_project_yaml_edit(load_native_project(path), PROPOSAL)
    path.unlink()
    with pytest.raises((ProjectEditError, FileNotFoundError)):
        apply_project_yaml_edit(preview)
    assert not path.exists()


def test_project_edit_rejects_new_symlink(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    preview = preview_project_yaml_edit(load_native_project(path), PROPOSAL)
    alias_target = tmp_path / "original.yml"
    path.replace(alias_target)
    try:
        path.symlink_to(alias_target)
    except OSError:
        return
    with pytest.raises(ProjectEditError, match="became a symbolic link"):
        apply_project_yaml_edit(preview)


def test_project_edit_rechecks_symlink_before_write(tmp_path, monkeypatch):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    preview = preview_project_yaml_edit(load_native_project(path), PROPOSAL)
    original_is_symlink = Path.is_symlink
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda candidate: candidate == path or original_is_symlink(candidate),
    )

    with pytest.raises(ProjectEditError, match="became a symbolic link"):
        apply_project_yaml_edit(preview)


def test_project_write_failure_preserves_original_and_allows_retry(tmp_path, monkeypatch):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    audit = tmp_path / "audit.jsonl"
    preview = preview_project_yaml_edit(load_native_project(path), PROPOSAL)
    write_yaml_edit = project_editor.apply_yaml_edit
    monkeypatch.setattr(
        project_editor,
        "apply_yaml_edit",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("write failed")),
    )

    with pytest.raises(OSError, match="write failed"):
        apply_project_yaml_edit(preview)
    assert path.read_text(encoding="utf-8") == PROJECT
    assert not audit.exists()
    monkeypatch.setattr(project_editor, "apply_yaml_edit", write_yaml_edit)
    apply_project_yaml_edit(preview)
    assert path.read_text(encoding="utf-8") == PROPOSAL


@pytest.mark.parametrize("line_break", ["\n", "\r\n"])
def test_opening_unchanged_project_never_starts_a_save(tmp_path, line_break, monkeypatch):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "mutagen.yml"
    original = PROJECT.replace("\n", line_break).encode("utf-8")
    path.write_bytes(original)
    dialog = ProjectYamlEditorDialog(load_native_project(path))
    monkeypatch.setattr(dialog, "_start_worker", lambda *args: pytest.fail("unexpected save"))
    try:
        assert not dialog.apply_button.isEnabled()
        dialog.apply_edit()
        assert path.read_bytes() == original
        assert dialog.receipt is None
    finally:
        dialog.reject()
        dialog.deleteLater()
        app.processEvents()


def test_project_yaml_dialog_validates_before_save(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(project_yaml_editor_dialog, "active_language", lambda: "cs")
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    dialog = ProjectYamlEditorDialog(load_native_project(path))
    dialog.apply_edit()
    assert not dialog.apply_button.isEnabled()

    warnings = []
    warning_titles = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda _parent, title, message: (warning_titles.append(title), warnings.append(message)),
    )
    dialog.editor.setPlainText("sync: [broken\n")
    dialog.stage_edit()
    _wait_for_editor_worker()
    assert dialog._active_worker is None
    assert dialog.preview is None
    assert dialog.apply_button.isEnabled()
    assert warnings
    assert warning_titles[-1] == "Nativní projekt Mutagenu"

    dialog.editor.setPlainText(PROPOSAL)
    dialog.stage_edit()
    _wait_for_editor_worker()
    assert dialog.apply_button.isEnabled()
    assert path.read_text(encoding="utf-8") == PROJECT
    dialog.apply_edit()
    _wait_for_editor_worker()
    assert dialog.receipt is not None
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert path.read_text(encoding="utf-8") == PROPOSAL


def test_project_yaml_editor_dialog_shows_warning_when_apply_fails(tmp_path, monkeypatch):
    _app = QApplication.instance() or QApplication([])
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    dialog = ProjectYamlEditorDialog(load_native_project(path))
    dialog.editor.setPlainText(PROPOSAL)
    dialog.stage_edit()
    _wait_for_editor_worker()

    warnings = []
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message)
    )

    def _fail_apply(*_args, **_kwargs):
        raise ProjectEditError("disk full during save")

    monkeypatch.setattr("mutaui.ui.project_yaml_editor_dialog.apply_project_yaml_edit", _fail_apply)
    dialog.apply_edit()
    _wait_for_editor_worker()
    assert warnings == ["disk full during save"]
    assert dialog.receipt is None


def test_project_edit_refuses_directory_at_write(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    preview = preview_project_yaml_edit(load_native_project(path), PROPOSAL)
    path.unlink()
    path.mkdir()
    with pytest.raises((ProjectEditError, OSError)):
        apply_project_yaml_edit(preview)
    assert path.is_dir()


def test_project_yaml_preview_worker_start_failure_restores_editor_without_write(
    tmp_path, monkeypatch
):
    QApplication.instance() or QApplication([])
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    warnings = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message)
    )

    class FailedPool:
        def start(self, _worker):
            raise RuntimeError("worker submission rejected")

    monkeypatch.setattr(QThreadPool, "globalInstance", lambda: FailedPool())
    dialog = ProjectYamlEditorDialog(load_native_project(path))
    dialog.editor.setPlainText(PROPOSAL)
    dialog.stage_edit()

    assert dialog._active_worker is None
    assert dialog.preview is None
    assert dialog.editor.isEnabled()
    assert dialog.stage_button.isEnabled()
    assert dialog.apply_button.isEnabled()
    assert warnings == ["worker submission rejected"]
    assert path.read_text(encoding="utf-8") == PROJECT


def test_project_yaml_exec_survives_viewer_destruction_during_save(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    viewer = NativeProjectViewerDialog(path, audit_path=tmp_path / "audit.jsonl")
    watcher = viewer._watch_process
    watcher_finished: list[bool] = []
    watcher.finished.connect(lambda: watcher_finished.append(True))
    _wait_for_editor_worker()
    assert viewer.current is not None

    reloads = []
    viewer._load_project = lambda *_args, **_kwargs: reloads.append("reload")
    save_started = Event()
    release_save = Event()
    aborted = Event()
    failures = []
    real_apply = apply_project_yaml_edit

    def controlled_apply(*args, **kwargs):
        if aborted.is_set():
            raise RuntimeError("save aborted by test deadline")
        save_started.set()
        if not release_save.wait(5) or aborted.is_set():
            raise RuntimeError("save aborted by test deadline")
        return real_apply(*args, **kwargs)

    monkeypatch.setattr(
        "mutaui.ui.project_yaml_editor_dialog.apply_project_yaml_edit", controlled_apply
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: None)

    created = []
    dialog_state = []
    real_dialog = ProjectYamlEditorDialog

    class TrackingDialog(real_dialog):
        exec_result = None

        def exec(self):
            self.exec_result = super().exec()
            return self.exec_result

    def create_dialog(*args):
        dialog = TrackingDialog(*args)
        dialog.editor.setPlainText(PROPOSAL)
        dialog.stage_edit()
        _wait_for_editor_worker()
        created.append(dialog)
        deadline = monotonic() + 3

        def apply_and_destroy_parent():
            dialog.apply_edit()
            dialog_state.append((dialog.parentWidget(), dialog.isModal()))

            def finish_parent_destruction():
                if not save_started.is_set():
                    if monotonic() >= deadline:
                        failures.append("save worker did not start before deadline")
                        aborted.set()
                        release_save.set()
                        dialog._applying = False
                        dialog.reject()
                        return
                    QTimer.singleShot(1, finish_parent_destruction)
                    return
                try:
                    viewer.deleteLater()
                    app.sendPostedEvents(viewer, QEvent.Type.DeferredDelete)
                finally:
                    release_save.set()

            QTimer.singleShot(0, finish_parent_destruction)

        QTimer.singleShot(0, apply_and_destroy_parent)
        return dialog

    import mutaui.ui.project_viewer as project_viewer

    monkeypatch.setattr(project_viewer, "ProjectYamlEditorDialog", create_dialog)
    viewer.edit_yaml()
    _wait_for_editor_worker()

    dialog = created[0]
    assert failures == []
    assert dialog.exec_result == QDialog.DialogCode.Accepted
    assert dialog_state == [(None, True)]
    assert dialog.receipt is not None
    assert path.read_text(encoding="utf-8") == PROPOSAL
    assert not shiboken6.isValid(viewer)
    assert reloads == []
    _wait_for_project_watcher_cleanup(watcher, app, watcher_finished)


def test_project_yaml_exec_survives_viewer_close_during_save(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    viewer = NativeProjectViewerDialog(path, audit_path=tmp_path / "audit.jsonl")
    watcher = viewer._watch_process
    watcher_finished: list[bool] = []
    watcher.finished.connect(lambda: watcher_finished.append(True))
    viewer.show()
    _wait_for_editor_worker()
    assert viewer.current is not None

    reloads = []
    viewer._load_project = lambda *_args, **_kwargs: reloads.append("reload")
    save_started = Event()
    release_save = Event()
    aborted = Event()
    failures = []
    quit_events = []

    def on_quit():
        quit_events.append(True)

    app.aboutToQuit.connect(on_quit)
    real_apply = apply_project_yaml_edit

    def controlled_apply(*args, **kwargs):
        if aborted.is_set():
            raise RuntimeError("save aborted by test deadline")
        save_started.set()
        if not release_save.wait(5) or aborted.is_set():
            raise RuntimeError("save aborted by test deadline")
        return real_apply(*args, **kwargs)

    monkeypatch.setattr(
        "mutaui.ui.project_yaml_editor_dialog.apply_project_yaml_edit", controlled_apply
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: None)

    created = []
    real_dialog = ProjectYamlEditorDialog

    class TrackingDialog(real_dialog):
        exec_result = None

        def exec(self):
            self.exec_result = super().exec()
            return self.exec_result

    def create_dialog(*args):
        dialog = TrackingDialog(*args)
        dialog.editor.setPlainText(PROPOSAL)
        dialog.stage_edit()
        _wait_for_editor_worker()
        created.append(dialog)
        deadline = monotonic() + 3

        def apply_and_close_viewer():
            dialog.apply_edit()

            def close_after_save_starts():
                if not save_started.is_set():
                    if monotonic() >= deadline:
                        failures.append("save worker did not start before deadline")
                        aborted.set()
                        release_save.set()
                        dialog._applying = False
                        dialog.reject()
                        return
                    QTimer.singleShot(1, close_after_save_starts)
                    return
                viewer.close()
                release_save.set()

            QTimer.singleShot(0, close_after_save_starts)

        QTimer.singleShot(0, apply_and_close_viewer)
        return dialog

    import mutaui.ui.project_viewer as project_viewer

    monkeypatch.setattr(project_viewer, "ProjectYamlEditorDialog", create_dialog)
    try:
        viewer.edit_yaml()
    finally:
        app.aboutToQuit.disconnect(on_quit)
    _wait_for_editor_worker()

    dialog = created[0]
    assert failures == []
    assert dialog.exec_result == QDialog.DialogCode.Accepted
    assert dialog.parentWidget() is None
    assert dialog.receipt is not None
    assert path.read_text(encoding="utf-8") == PROPOSAL
    assert shiboken6.isValid(viewer)
    assert not viewer.isVisible()
    assert viewer._closed
    assert quit_events == []
    assert reloads == []
    _wait_for_project_watcher_cleanup(watcher, app, watcher_finished)


def test_project_yaml_exec_keeps_live_parent_and_editor_after_save_failure(tmp_path, monkeypatch):
    _app = QApplication.instance() or QApplication([])
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    parent = QWidget()
    parent.show()
    dialog = ProjectYamlEditorDialog(load_native_project(path))
    dialog.editor.setPlainText(PROPOSAL)
    dialog.stage_edit()
    _wait_for_editor_worker()
    dialog.editor.setFocus()

    warnings = []

    def fail_apply(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(
        "mutaui.ui.project_yaml_editor_dialog.apply_project_yaml_edit",
        fail_apply,
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message)
    )
    state = []
    deadline = monotonic() + 3

    def apply_and_check_failure():
        dialog.apply_edit()

        def check_failure():
            if dialog._applying:
                if monotonic() >= deadline:
                    state.append("worker failure did not arrive before deadline")
                    dialog._applying = False
                    dialog.reject()
                    return
                QTimer.singleShot(1, check_failure)
                return
            state.append(
                (
                    dialog.parentWidget() is None and shiboken6.isValid(parent),
                    dialog.isVisible(),
                    dialog.isModal(),
                    dialog.editor.isEnabled(),
                    dialog.editor.focusPolicy() != Qt.FocusPolicy.NoFocus,
                )
            )
            assert dialog.apply_button.isEnabled()
            dialog.reject()

        QTimer.singleShot(0, check_failure)

    QTimer.singleShot(0, apply_and_check_failure)
    result = dialog.exec()
    _wait_for_editor_worker()

    assert result == QDialog.DialogCode.Rejected
    assert state == [(True, True, True, True, True)]
    assert warnings == ["disk full"]
    assert path.read_text(encoding="utf-8") == PROJECT


@pytest.mark.parametrize("close_method", ["reject", "close"])
@pytest.mark.parametrize("locale", ["en", "cs"])
def test_dirty_project_yaml_requires_explicit_discard(tmp_path, monkeypatch, close_method, locale):
    monkeypatch.setattr(project_yaml_editor_dialog, "active_language", lambda: locale)
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    dialog = ProjectYamlEditorDialog(load_native_project(path))
    dialog.editor.setPlainText(PROPOSAL)
    dialog.show()
    app.processEvents()
    questions = []
    answer = QMessageBox.StandardButton.No

    def question(*args):
        questions.append(args)
        return answer

    monkeypatch.setattr(QMessageBox, "question", question)
    getattr(dialog, close_method)()
    assert dialog.isVisible()
    assert not dialog._closed
    assert dialog.editor.toPlainText() == PROPOSAL
    assert dialog.apply_button.isEnabled()
    assert len(questions) == 1
    assert questions[0][-1] == QMessageBox.StandardButton.No
    expected = "Discard unsaved project YAML?" if locale == "en" else "Zahodit neuložené YAML projektu?"
    assert questions[0][1] == expected
    assert path.read_text(encoding="utf-8") == PROJECT

    answer = QMessageBox.StandardButton.Yes
    getattr(dialog, close_method)()
    assert not dialog.isVisible()
    assert dialog._closed
    assert len(questions) == 2
    assert path.read_text(encoding="utf-8") == PROJECT


def test_unchanged_project_yaml_closes_without_discard_question(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    dialog = ProjectYamlEditorDialog(load_native_project(path))
    dialog.show()
    app.processEvents()
    monkeypatch.setattr(QMessageBox, "question", lambda *_: pytest.fail("unexpected discard question"))
    dialog.close()
    assert not dialog.isVisible()
    assert dialog._closed



def test_cancelled_window_close_keeps_pending_yaml_preview(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    dialog = ProjectYamlEditorDialog(load_native_project(path))
    dialog.editor.setPlainText(PROPOSAL)
    dialog.show()
    started, release = Event(), Event()
    real_preview = preview_project_yaml_edit

    def controlled_preview(*args):
        started.set()
        if not release.wait(2):
            raise RuntimeError("synthetic preview deadline")
        return real_preview(*args)

    monkeypatch.setattr(project_yaml_editor_dialog, "preview_project_yaml_edit", controlled_preview)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    dialog.stage_edit()
    try:
        assert started.wait(1)
        worker = dialog._active_worker
        dialog.close()
        assert dialog.isVisible()
        assert dialog._active_worker is worker
        assert not dialog._closed
    finally:
        release.set()
        _wait_for_editor_worker()
    assert dialog.preview is not None
    assert "one-way-safe" in dialog.diff.toPlainText()
    assert path.read_text(encoding="utf-8") == PROJECT
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    dialog.reject()
    assert not dialog.isVisible()
    app.processEvents()


@pytest.mark.parametrize("operation", ["stage_edit", "apply_edit"])
@pytest.mark.parametrize("phase", ["construct", "signals", "first_connect", "second_connect", "dispatch"])
def test_worker_setup_failure_keeps_yaml_draft_editable_and_retriable(tmp_path, monkeypatch, operation, phase):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    dialog = ProjectYamlEditorDialog(load_native_project(path))
    dialog.editor.setPlainText(PROPOSAL)
    if operation == "apply_edit":
        dialog.stage_edit()
        _wait_for_editor_worker()
    old_preview = dialog.preview
    connections = []
    disconnected = []
    dispatches = []
    warnings = []

    class SignalMock:
        def __init__(self, kind):
            self.kind = kind

        def connect(self, _callback):
            if phase == self.kind:
                raise RuntimeError("synthetic setup failure")
            connection = object()
            connections.append(connection)
            return connection

    class WorkerMock:
        def __init__(self, _work):
            if phase == "construct":
                raise RuntimeError("synthetic setup failure")
            self.signals = None if phase == "signals" else SimpleNamespace(
                result=SignalMock("first_connect"), error=SignalMock("second_connect")
            )

    class PoolMock:
        @staticmethod
        def globalInstance():
            return PoolMock()

        def start(self, worker):
            dispatches.append(worker)
            raise RuntimeError("synthetic setup failure")

    with monkeypatch.context() as patch:
        patch.setattr(project_yaml_editor_dialog, "Worker", WorkerMock)
        patch.setattr(project_yaml_editor_dialog, "QObject", SimpleNamespace(disconnect=disconnected.append))
        patch.setattr(project_yaml_editor_dialog, "QThreadPool", PoolMock)
        patch.setattr(QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message))
        getattr(dialog, operation)()
        assert len(warnings) == 1
        assert warnings[0]
        assert dialog._active_worker is None
        assert not dialog._applying
        assert not dialog._worker_connections
        assert dialog._on_result is None and dialog._on_error is None
        assert disconnected == connections
        assert len(dispatches) == (1 if phase == "dispatch" else 0)
        assert dialog.editor.isEnabled() and dialog.stage_button.isEnabled() and dialog.apply_button.isEnabled()
        assert dialog.editor.toPlainText() == PROPOSAL
        assert dialog.receipt is None
        assert dialog.preview is old_preview
        assert path.read_text(encoding="utf-8") == PROJECT

    # A new explicit preview request can use the normal worker after recovery.
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message))
    dialog.stage_edit()
    _wait_for_editor_worker()
    assert dialog.preview is not None
    assert path.read_text(encoding="utf-8") == PROJECT
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    dialog.reject()
    dialog.deleteLater()
    app.processEvents()
