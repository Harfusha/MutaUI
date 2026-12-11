import hashlib
import json
from dataclasses import replace
from pathlib import Path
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


def test_project_edit_consent_backup_audit_and_stale_write_guards(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    preview = preview_project_yaml_edit(load_native_project(path), PROPOSAL)
    audit = tmp_path / "project-edit.jsonl"

    with pytest.raises(ProjectEditError, match="Explicit consent"):
        apply_project_yaml_edit(preview, consent=False, audit_path=audit)
    assert not audit.exists()

    result = apply_project_yaml_edit(preview, consent=True, audit_path=audit)

    assert result.audit_complete
    assert result.write.backup_path.read_text(encoding="utf-8") == PROJECT
    assert path.read_text(encoding="utf-8") == PROPOSAL
    events = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
    assert [event["phase"] for event in events] == ["prepared", "applied"]
    assert events[1]["new_sha256"] == result.write.new_sha256

    with pytest.raises(ProjectEditError, match="changed after preview"):
        apply_project_yaml_edit(preview, consent=True, audit_path=audit)


def test_project_edit_accepts_yaml_without_terminal_newline(tmp_path):
    path = tmp_path / "mutagen.yml"
    original = "sync: {app: {alpha: ./src, beta: host:/srv}}"
    proposed = "sync: {app: {alpha: ./src, beta: host:/new}}"
    path.write_text(original, encoding="utf-8")
    preview = preview_project_yaml_edit(load_native_project(path), proposed)

    result = apply_project_yaml_edit(preview, consent=True, audit_path=tmp_path / "audit.jsonl")

    assert path.read_bytes() == preview.yaml_preview.yaml_bytes
    assert result.write.backup_path.read_text(encoding="utf-8") == original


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
        apply_project_yaml_edit(tampered, consent=True, audit_path=audit)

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
        apply_project_yaml_edit(preview, consent=True, audit_path=audit)

    assert path.read_text(encoding="utf-8") == PROJECT
    assert not audit.exists()


def test_project_yaml_editor_stages_diff_and_requires_consent(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    dialog = ProjectYamlEditorDialog(load_native_project(path), tmp_path / "audit.jsonl")
    dialog.editor.setPlainText(PROPOSAL)
    dialog.stage_edit()
    _wait_for_editor_worker()

    assert "one-way-safe" in dialog.diff.toPlainText()
    assert not dialog.apply_button.isEnabled()
    dialog.consent.setChecked(True)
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


def test_project_edit_rejects_audit_alias_and_missing_directory(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    preview = preview_project_yaml_edit(load_native_project(path), PROPOSAL)

    with pytest.raises(ProjectEditError, match="outside the native project"):
        apply_project_yaml_edit(preview, consent=True, audit_path=path)
    with pytest.raises(ProjectEditError, match="directory must already exist"):
        apply_project_yaml_edit(
            preview, consent=True, audit_path=tmp_path / "missing" / "audit.jsonl"
        )


def test_project_edit_rejects_hardlink_audit_alias_and_new_symlink(tmp_path):
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    preview = preview_project_yaml_edit(load_native_project(path), PROPOSAL)
    hardlink = tmp_path / "audit-alias.jsonl"
    try:
        hardlink.hardlink_to(path)
    except OSError:
        pytest.skip("hard links unavailable on this filesystem")
    with pytest.raises(ProjectEditError, match="must not alias"):
        apply_project_yaml_edit(preview, consent=True, audit_path=hardlink)

    alias_target = tmp_path / "original.yml"
    path.replace(alias_target)
    try:
        path.symlink_to(alias_target)
    except OSError:
        return
    with pytest.raises(ProjectEditError, match="became a symbolic link"):
        apply_project_yaml_edit(preview, consent=True, audit_path=tmp_path / "fresh-audit.jsonl")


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
        apply_project_yaml_edit(preview, consent=True, audit_path=tmp_path / "fresh-audit.jsonl")


def test_project_edit_records_failed_write_and_reports_incomplete_final_audit(
    tmp_path, monkeypatch
):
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
        apply_project_yaml_edit(preview, consent=True, audit_path=audit)
    assert [json.loads(line)["phase"] for line in audit.read_text().splitlines()] == [
        "prepared",
        "failed",
    ]

    path.write_text(PROJECT, encoding="utf-8")
    preview = preview_project_yaml_edit(load_native_project(path), PROPOSAL)
    monkeypatch.setattr(project_editor, "apply_yaml_edit", write_yaml_edit)
    append = project_editor._append_audit
    calls = 0

    def fail_applied_audit(audit_path, record):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise ProjectEditError("audit unavailable")
        append(audit_path, record)

    monkeypatch.setattr(project_editor, "_append_audit", fail_applied_audit)
    receipt = apply_project_yaml_edit(preview, consent=True, audit_path=audit)

    assert not receipt.audit_complete
    assert path.read_text(encoding="utf-8") == PROPOSAL


def test_project_yaml_dialog_requires_staged_consent_and_confirmed_apply(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(project_yaml_editor_dialog, "active_language", lambda: "cs")
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    dialog = ProjectYamlEditorDialog(load_native_project(path), tmp_path / "audit.jsonl")
    dialog.apply_edit()
    dialog.consent.setChecked(True)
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
    assert dialog.preview is None
    assert not dialog.apply_button.isEnabled()
    assert warnings
    assert warning_titles[-1] == "Nativní projekt Mutagenu"

    dialog.editor.setPlainText(PROPOSAL)
    dialog.stage_edit()
    _wait_for_editor_worker()
    dialog.consent.setChecked(True)
    assert dialog.apply_button.isEnabled()
    questions = []
    decisions = iter((QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes))
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args: questions.append(args) or next(decisions),
    )
    dialog.apply_edit()
    _wait_for_editor_worker()
    assert dialog.receipt is None
    assert path.read_text(encoding="utf-8") == PROJECT

    infos = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: infos.append(args))
    dialog.apply_edit()
    _wait_for_editor_worker()
    assert dialog.receipt is not None
    assert path.read_text(encoding="utf-8") == PROPOSAL
    assert questions[-1][1:3] == (
        "Použít konfiguraci projektu",
        "Zapsat tento zkontrolovaný rozdíl do přesného souboru projektu a ponechat zálohu?",
    )
    assert infos[0][1] == "Nativní projekt Mutagenu"
    assert infos[0][2].startswith("YAML projektu byl uložen. Záloha:")
    assert f"Záloha: {dialog.receipt.write.backup_path}." in infos[0][2]
    assert infos[0][2].endswith(
        "Samostatný náhled akcí projektu použijte k provedení změn spravovaných projektem."
    )


def test_project_yaml_editor_dialog_shows_warning_when_apply_fails(tmp_path, monkeypatch):
    _app = QApplication.instance() or QApplication([])
    path = tmp_path / "mutagen.yml"
    path.write_text(PROJECT, encoding="utf-8")
    dialog = ProjectYamlEditorDialog(load_native_project(path), audit_path=tmp_path / "audit.jsonl")
    dialog.editor.setPlainText(PROPOSAL)
    dialog.stage_edit()
    _wait_for_editor_worker()
    dialog.consent.setChecked(True)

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


def test_project_audit_append_refuses_symbolic_links_and_nonfiles(tmp_path, monkeypatch):
    import os
    import stat

    audit = tmp_path / "audit.jsonl"
    original_lstat = type(audit).lstat
    monkeypatch.setattr(
        type(audit),
        "lstat",
        lambda candidate: (
            os.stat_result((stat.S_IFLNK | 0o777, 1, 1, 1, 0, 0, 0, 0, 0, 0))
            if candidate == audit
            else original_lstat(candidate)
        ),
    )
    with pytest.raises(ProjectEditError, match="without links"):
        project_editor._append_audit(audit, {"phase": "prepared"})

    monkeypatch.setattr(type(audit), "lstat", original_lstat)
    audit.mkdir()
    with pytest.raises(ProjectEditError, match="regular file"):
        project_editor._append_audit(audit, {"phase": "prepared"})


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
    dialog = ProjectYamlEditorDialog(load_native_project(path), tmp_path / "audit.jsonl")
    dialog.editor.setPlainText(PROPOSAL)
    dialog.stage_edit()

    assert dialog._active_worker is None
    assert dialog.preview is None
    assert dialog.editor.isEnabled()
    assert dialog.stage_button.isEnabled()
    assert not dialog.apply_button.isEnabled()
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
        dialog.consent.setChecked(True)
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
        dialog.consent.setChecked(True)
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
    dialog = ProjectYamlEditorDialog(load_native_project(path), tmp_path / "audit.jsonl")
    dialog.editor.setPlainText(PROPOSAL)
    dialog.stage_edit()
    _wait_for_editor_worker()
    dialog.consent.setChecked(True)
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
            dialog.consent.setChecked(True)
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
