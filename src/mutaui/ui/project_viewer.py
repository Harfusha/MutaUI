"""Read-only Mutagen project import and external-change diff viewer."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import suppress
from functools import partial
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QMetaObject, QObject, Qt, QThreadPool, QTimer, Slot
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from mutaui.adapters.cli_executor import CommandExecutor
from mutaui.projects.native_project import (
    NativeProjectSnapshot,
    ProjectReference,
    ProjectReferenceStore,
    ProjectStoreError,
    create_native_project_file,
    load_native_project,
    project_diff,
    validate_native_project_text,
)
from mutaui.projects.project_actions import (
    PROJECT_ACTIONS,
    ProjectActionError,
    ProjectActionPlan,
    ProjectActionReceipt,
    execute_project_action,
    plan_project_action,
    prepare_action_plan,
    project_target_id,
)
from mutaui.projects.project_execution import pending_project_executions, recover_project_execution
from mutaui.services.action_planner import ACTION_SPECS, ActionPlanner
from mutaui.services.audit_retention import safe_append_audit_record
from mutaui.ui.localization import (
    set_localized_accessible_name,
    set_localized_placeholder,
    set_localized_text,
    set_localized_title,
    set_localized_tooltip,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.project_yaml_editor_dialog import ProjectYamlEditorDialog
from mutaui.ui.widgets.basic import (
    add_localized_row,
    add_localized_tab,
    button,
    label,
    localized_checkbox,
    scroll_page,
)
from mutaui.ui.widgets.flow_layout import FlowLayout
from mutaui.ui.worker import Worker


class NativeProjectCreationDialog(QDialog):
    def __init__(self, audit_path: str | Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.audit_path = Path(audit_path)
        set_localized_title(self, "Create Native Mutagen Project")
        available = self.screen().availableGeometry()
        self.resize(min(760, available.width() - 48), min(600, available.height() - 72))
        self.created_path: Path | None = None
        layout = QVBoxLayout(self)
        body = QWidget()
        body.setObjectName("scrollbody")
        fields = QVBoxLayout(body)
        fields.setContentsMargins(0, 0, 6, 0)
        layout.addWidget(scroll_page(body), 1)
        fields.addWidget(
            label(
                "Creates a new mutagen.yml or mutagen.yaml. Project actions and hooks require separate consent.",
                muted=True,
            )
        )
        path_caption = label("Native file", bold=True)
        fields.addWidget(path_caption)
        self.path = QLineEdit()
        path_caption.setBuddy(self.path)
        set_localized_accessible_name(self.path, "Native file")
        set_localized_placeholder(self.path, "Choose a directory and mutagen.yml filename")
        path_row = QHBoxLayout()
        browse = button("Choose file…", self.choose_path)
        path_row.addWidget(self.path, 1)
        path_row.addWidget(browse)
        fields.addLayout(path_row)
        yaml_caption = label("Project YAML", bold=True)
        fields.addWidget(yaml_caption)
        self.yaml = QPlainTextEdit()
        yaml_caption.setBuddy(self.yaml)
        set_localized_accessible_name(self.yaml, "Project YAML")
        self.yaml.setPlainText("sync:\n  defaults: {}\nforward:\n  defaults: {}\n")
        fields.addWidget(self.yaml, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        fields.addWidget(self.status)
        controls = FlowLayout()
        self.preview_button = button("Preview and validate", self.preview)
        self.create_button = button("Create new file", self.create_file, kind="primary")
        self.create_button.setAutoDefault(False)
        controls.addWidget(self.preview_button)
        controls.addWidget(self.create_button)
        controls.addWidget(button("Cancel", self.reject))
        layout.addLayout(controls)
        self.yaml.textChanged.connect(self.invalidate_preview)
        self.path.textChanged.connect(self.invalidate_preview)
        self.invalidate_preview()
        self.path.setFocus()

    def invalidate_preview(self) -> None:
        self.create_button.setEnabled(False)
        set_localized_text(self.status, "Preview required before file creation.")

    def choose_path(self) -> None:
        initial = self.path.text().strip() or str(Path.home() / "mutagen.yml")
        path, _ = QFileDialog.getSaveFileName(
            self, "Create Native Mutagen Project", initial, "Mutagen project (mutagen.yml *.yaml)"
        )
        if path:
            self.path.setText(path)

    def preview(self) -> None:
        path = Path(self.path.text().strip()).expanduser() if self.path.text().strip() else None
        valid, errors = validate_native_project_text(self.yaml.toPlainText())
        if path is None:
            errors = (*errors, "Choose the new project file path.")
        elif path.name.casefold() not in {"mutagen.yml", "mutagen.yaml"}:
            errors = (*errors, "New project file must be named mutagen.yml or mutagen.yaml.")
        elif not path.parent.is_dir():
            errors = (*errors, "Project directory must already exist.")
        elif path.exists():
            errors = (*errors, "File already exists; this flow never overwrites native YAML.")
        self.create_button.setEnabled(valid and not errors)
        self.status.setText(
            "Preview valid. Creation writes a new file only; it does not execute hooks."
            if valid and not errors
            else "Preview blocked:\n" + "\n".join(errors)
        )

    def create_file(self) -> None:
        try:
            snapshot = create_native_project_file(
                self.path.text().strip(), self.yaml.toPlainText(), audit_path=self.audit_path
            )
        except (OSError, ProjectStoreError) as exc:
            self.create_button.setEnabled(False)
            QMessageBox.warning(self, "Create Native Mutagen Project", str(exc))
            return
        self.created_path = snapshot.path
        self.accept()


class NativeProjectActionDialog(QDialog):
    def __init__(
        self,
        snapshot: NativeProjectSnapshot,
        executor: CommandExecutor,
        audit_path: str | Path,
        action_planner: ActionPlanner | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.snapshot = snapshot
        self.executor = executor
        self.audit_path = Path(audit_path)
        self.action_planner = action_planner
        self._running = False
        self._closed = False
        self._active_worker: Worker | None = None
        self._worker_connections: list[QMetaObject.Connection] = []
        self._worker_result_callback: Callable[[object], None] | None = None
        self._worker_error_callback: Callable[[str], None] | None = None
        self._preview_plan: ProjectActionPlan | None = None
        set_localized_title(self, "Preview Native Mutagen Project Action")
        available = self.screen().availableGeometry()
        self.resize(min(760, available.width() - 48), min(560, available.height() - 72))
        layout = QVBoxLayout(self)
        body = QWidget()
        body.setObjectName("scrollbody")
        content = QVBoxLayout(body)
        content.setContentsMargins(0, 0, 6, 0)
        layout.addWidget(scroll_page(body), 1)
        warning = label(
            "Hooks and custom project commands can run arbitrary shell commands.", muted=True
        )
        warning.setWordWrap(True)
        content.addWidget(warning)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        project_file = QLineEdit(str(snapshot.path))
        project_file.setReadOnly(True)
        project_file.setCursorPosition(0)
        project_file.setToolTip(str(snapshot.path))
        self.action = QComboBox()
        self.action.addItems(PROJECT_ACTIONS)
        self.command = QComboBox()
        self.command.addItems([name for name, _ in snapshot.commands])
        for caption, field in (
            ("Native file", project_file),
            ("Project action", self.action),
            ("Named command", self.command),
        ):
            add_localized_row(form, caption, field)
            set_localized_accessible_name(field, caption)
        content.addLayout(form)
        preview_caption = label("Action preview", bold=True)
        content.addWidget(preview_caption)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        preview_caption.setBuddy(self.preview)
        set_localized_accessible_name(self.preview, "Action preview")
        content.addWidget(self.preview, 1)
        self.consent = localized_checkbox("Authorize exact action")
        self.shell_consent = localized_checkbox("Authorize listed commands")
        set_localized_accessible_name(self.consent, "Authorize this exact action and file")
        set_localized_accessible_name(self.shell_consent, "Authorize the listed shell commands")
        layout.addWidget(self.consent)
        layout.addWidget(self.shell_consent)
        controls = FlowLayout()
        self.execute_button = button(
            "Execute previewed action", lambda: self.execute(async_execution=True), kind="primary"
        )
        self.execute_button.setAutoDefault(False)
        controls.addWidget(self.execute_button)
        self.recovery_button = button(
            "Recover interrupted project action…",
            lambda: self.recover_interrupted_action(async_execution=True),
        )
        self.recovery_button.setAutoDefault(False)
        self.recovery_button.setVisible(False)
        controls.addWidget(self.recovery_button)
        controls.addWidget(button("Cancel", self.reject))
        layout.addLayout(controls)
        self.action.currentTextChanged.connect(self.selection_changed)
        self.command.currentTextChanged.connect(self.selection_changed)
        self.consent.toggled.connect(self._update_execute_enabled)
        self.shell_consent.toggled.connect(self._update_execute_enabled)
        self.refresh_preview()
        self.action.setFocus()

    def _confirm_close(self) -> bool:
        if self._closed or not self._running:
            return True
        answer = QMessageBox.question(
            self,
            translate_text("Project Action in Progress", active_language()),
            translate_text(
                "A native project action is currently executing. Closing now leaves the execution and verification status unverified. Close anyway?",
                active_language(),
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return bool(answer == QMessageBox.StandardButton.Yes)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._confirm_close():
            self._closed = True
            self._disconnect_worker_ui()
            super().closeEvent(event)
        else:
            event.ignore()

    def done(self, result: int) -> None:
        if self._confirm_close():
            self._closed = True
            self._disconnect_worker_ui()
            super().done(result)

    def accept(self) -> None:
        self.done(QDialog.DialogCode.Accepted)

    def reject(self) -> None:
        # Escape and the Cancel button bypass closeEvent in QDialog.
        self.done(QDialog.DialogCode.Rejected)

    def _disconnect_worker_ui(self) -> None:
        for connection in self._worker_connections:
            with suppress(RuntimeError, TypeError):
                QObject.disconnect(connection)
        self._worker_connections.clear()
        self._active_worker = None
        self._worker_result_callback = None
        self._worker_error_callback = None
        # The pool still owns a queued/running Worker. Never clear its func or
        # signals: confirmed close dismisses UI delivery, not approved work or
        # the service's durable receipt and planner finalization.

    def _start_worker(
        self,
        work: Callable[[], object],
        on_result: Callable[[object], None],
        on_error: Callable[[str], None],
    ) -> None:
        worker = Worker(work)
        self._active_worker = worker
        self._worker_result_callback = on_result
        self._worker_error_callback = on_error
        assert worker.signals is not None
        # Bound Qt slots use this dialog as their receiver. Qt drops queued
        # delivery after deletion; _closed also discards already queued signals
        # for a hidden dialog after its connections have been disconnected.
        self._worker_connections = [
            worker.signals.result.connect(self._worker_succeeded),
            worker.signals.error.connect(self._worker_failed),
        ]
        try:
            QThreadPool.globalInstance().start(worker)
        except Exception as exc:
            self._worker_failed(str(exc))

    @Slot(object)
    def _worker_succeeded(self, receipt: object) -> None:
        callback = self._worker_result_callback
        self._disconnect_worker_ui()
        if callback is not None and not self._closed and isValid(self):
            callback(receipt)

    @Slot(str)
    def _worker_failed(self, error: str) -> None:
        callback = self._worker_error_callback
        self._disconnect_worker_ui()
        if callback is not None and not self._closed and isValid(self):
            callback(error)

    def selection_changed(self) -> None:
        self.consent.setChecked(False)
        self.shell_consent.setChecked(False)
        self.refresh_preview()

    def current_plan(self) -> ProjectActionPlan:
        action = self.action.currentText()
        command_name = self.command.currentText() if action == "run" else None
        return plan_project_action(self.snapshot, action, command_name or None)

    def refresh_preview(self) -> None:
        try:
            self.recovery_button.setVisible(bool(pending_project_executions(self.snapshot.path)))
            self.recovery_button.setEnabled(not self._running)
        except OSError as exc:
            self.preview.setPlainText(str(exc))
            self.recovery_button.setVisible(False)
            self._preview_plan = None
            self._update_execute_enabled()
            return
        self.command.setEnabled(self.action.currentText() == "run" and self.command.count() > 0)
        try:
            plan = self.current_plan()
        except (ProjectActionError, OSError) as exc:
            self._preview_plan = None
            self.preview.setPlainText(translate_text(str(exc), active_language()))
            self.consent.setVisible(False)
            self.shell_consent.setVisible(False)
            self._update_execute_enabled()
            return
        tr = partial(translate_text, language=active_language())
        lines = [
            tr("Exact argv (JSON):"),
            json.dumps(plan.argv, ensure_ascii=False, indent=2),
            "",
            tr("Native file SHA-256:"),
            plan.project_sha256,
            "",
            tr("Project sessions affected:"),
        ]
        if not plan.read_only:
            target_id = project_target_id(plan.path)
            spec = ACTION_SPECS[f"project_{plan.action}"]
            lines.extend(
                (
                    "",
                    tr("Risk: {risk} · {description}").format(
                        risk=spec.risk, description=tr(spec.description)
                    ),
                    tr("Exact project target: {target}").format(target=target_id),
                    tr("Native project ID: {identifier}").format(
                        identifier=plan.project_identifier or tr("Not running")
                    ),
                )
            )
            if spec.risk == "R3":
                lines.append(
                    tr("Typed confirmation required: {phrase}").format(phrase=f"APPLY {target_id}")
                )
        missing_endpoint = tr("endpoint missing")
        if self.snapshot.sessions:
            lines.extend(
                f"{tr(session.kind.title())} {session.name}: "
                f"{session.alpha_or_source or missing_endpoint} → "
                f"{session.beta_or_destination or missing_endpoint}"
                for session in self.snapshot.sessions
            )
        else:
            lines.append(tr("None declared"))
        if plan.action == "start":
            lines.extend(("", tr("Start creates all declared sessions and may transfer files.")))
        elif plan.action == "flush":
            lines.extend(("", tr("Flush triggers synchronization for project sessions.")))
        elif plan.action == "reset":
            lines.extend(("", tr("Reset clears synchronization history for project sessions.")))
        elif plan.action == "terminate":
            lines.extend(("", tr("Terminate ends project sessions and runs declared hooks.")))
        if plan.hooks:
            lines.extend(("", tr("Hooks that Mutagen will execute:")))
            for name, commands in plan.hooks:
                lines.append(name + ":")
                lines.extend("  " + value for value in commands)
        if plan.command_text is not None:
            lines.extend(("", tr("Custom shell command:"), plan.command_text))
        self._preview_plan = plan
        self.preview.setPlainText("\n".join(lines))
        self.consent.setVisible(not plan.read_only)
        self.shell_consent.setVisible(plan.shell_consent_required)
        self._update_execute_enabled()

    def _update_execute_enabled(self) -> None:
        plan = self._preview_plan
        self.execute_button.setEnabled(
            not self._running
            and plan is not None
            and (plan.read_only or self.consent.isChecked())
            and (not plan.shell_consent_required or self.shell_consent.isChecked())
        )

    def recover_interrupted_action(self, *, async_execution: bool = False) -> None:
        if self._closed or self._running:
            return
        tr = partial(translate_text, language=active_language())
        answer = QMessageBox.question(
            self,
            tr("Recover interrupted project action"),
            tr(
                "Reconcile the saved native project state for {path}? Recovery updates project bookkeeping without rerunning hooks or changing sessions."
            ).format(path=self.snapshot.path),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._running = True
        self.recovery_button.setEnabled(False)
        self.action.setEnabled(False)
        self.command.setEnabled(False)
        self._update_execute_enabled()
        source = self.snapshot.path
        audit_path = self.audit_path

        def recover() -> int:
            safe_append_audit_record(
                audit_path,
                {
                    "phase": "project-recovery-prepared",
                    "project_path": str(source),
                    "consent": True,
                },
            )
            count = recover_project_execution(source, consent=True)
            try:
                safe_append_audit_record(
                    audit_path,
                    {
                        "phase": "project-recovery-completed",
                        "project_path": str(source),
                        "receipts": count,
                    },
                )
            except OSError as exc:
                raise OSError(
                    f"Project recovery completed; audit completion failed: {exc}"
                ) from exc
            return count

        def finished(error: str = "") -> None:
            self._running = False
            self.action.setEnabled(True)
            self.snapshot = load_native_project(self.snapshot.path)
            self.consent.setChecked(False)
            self.shell_consent.setChecked(False)
            self.refresh_preview()
            if error:
                QMessageBox.warning(self, tr("Recover interrupted project action"), error)
            else:
                QMessageBox.information(
                    self,
                    tr("Recover interrupted project action"),
                    tr(
                        "Project state recovered. Refresh native sessions and review a new action before continuing."
                    ),
                )

        if not async_execution:
            try:
                recover()
            except Exception as exc:
                finished(str(exc))
            else:
                finished()
            return
        self._start_worker(recover, lambda _count: finished(), finished)

    def execute(self, checked: bool = False, *, async_execution: bool = False) -> None:
        if self._closed or self._running:
            return
        action_plan = None
        plan = None
        try:
            plan = self.current_plan()
            if plan != self._preview_plan:
                raise ProjectActionError(
                    "Project target changed after preview; refresh and review again."
                )
            if not plan.read_only and self.action_planner is not None:
                action_plan = prepare_action_plan(plan, self.action_planner)
                typed_confirmation = None
                if action_plan.requires_typed_confirmation:
                    typed_confirmation, accepted = QInputDialog.getText(
                        self,
                        "Second Confirmation",
                        f"Type {action_plan.typed_confirmation} to approve this destructive project action:",
                    )
                    if not accepted:
                        self.action_planner.cancel(action_plan.plan_id)
                        return
                action_plan = self.action_planner.consent(
                    action_plan.plan_id,
                    consent=self.consent.isChecked(),
                    current_preflight_fingerprint=action_plan.preflight_fingerprint,
                    typed_confirmation=typed_confirmation,
                )
        except Exception as exc:
            if action_plan is not None and self.action_planner is not None:
                with suppress(ValueError):
                    self.action_planner.cancel(action_plan.plan_id)
            QMessageBox.warning(self, "Native Mutagen Project", str(exc))
            return

        self._running = True
        self.execute_button.setEnabled(False)
        self.recovery_button.setEnabled(False)
        self.action.setEnabled(False)
        self.command.setEnabled(False)
        self.consent.setEnabled(False)
        self.shell_consent.setEnabled(False)
        self.preview.appendPlainText("\nRunning project action in background thread…")

        consent_checked = self.consent.isChecked()
        shell_consent_checked = self.shell_consent.isChecked()
        executor = self.executor
        audit_path = self.audit_path
        action_planner = self.action_planner
        plan_cleanup_attempted = False

        def cancel_unfinished_plan() -> None:
            nonlocal plan_cleanup_attempted
            if plan_cleanup_attempted:
                return
            plan_cleanup_attempted = True
            if action_plan is not None and action_planner is not None:
                with suppress(ValueError):
                    action_planner.cancel(action_plan.plan_id)

        def do_action() -> ProjectActionReceipt:
            try:
                return execute_project_action(
                    plan,
                    executor,
                    consent=consent_checked,
                    shell_consent=shell_consent_checked,
                    audit_path=audit_path,
                    action_planner=action_planner,
                    action_plan=action_plan,
                )
            except Exception:
                # Finalize even when the UI has been dismissed or destroyed.
                # Normally the service has already finished the exact plan;
                # this also releases failures before its execution boundary.
                cancel_unfinished_plan()
                raise

        def on_success(receipt: object) -> None:
            self._running = False
            action_result = getattr(receipt, "action_result", None)
            stdout = getattr(action_result, "stdout", "") if action_result else ""
            result = stdout.strip() or "Mutagen completed without output."
            postcheck_error = getattr(receipt, "postcheck_error", None)
            postcheck_result = getattr(receipt, "postcheck_result", None)
            if postcheck_error:
                result += "\n\nAction ran; verification or audit issue: " + str(postcheck_error)
            elif postcheck_result is not None:
                postcheck_stdout = getattr(postcheck_result, "stdout", "")
                result += "\n\nPost-check:\n" + (
                    postcheck_stdout.strip() or "Mutagen returned no project status output."
                )
            QMessageBox.information(self, "Native Mutagen Project", result)
            self.accept()

        def on_error(err_str: str) -> None:
            # Includes submission failure, before the worker can run.
            cancel_unfinished_plan()
            self._running = False
            self.action.setEnabled(True)
            self.command.setEnabled(self.action.currentText() == "run" and self.command.count() > 0)
            self.consent.setEnabled(True)
            self.shell_consent.setEnabled(True)
            self.refresh_preview()
            QMessageBox.warning(
                self, "Native Mutagen Project", translate_text(str(err_str), active_language())
            )

        if not async_execution:
            try:
                receipt = do_action()
                on_success(receipt)
            except Exception as exc:
                on_error(str(exc))
            return

        self._start_worker(do_action, on_success, on_error)


class NativeProjectViewerDialog(QDialog):
    def __init__(
        self,
        path: str | Path,
        reference_store: ProjectReferenceStore | None = None,
        parent: QWidget | None = None,
        *,
        executor: CommandExecutor | None = None,
        audit_path: str | Path | None = None,
        action_planner: ActionPlanner | None = None,
    ) -> None:
        super().__init__(parent)
        self.reference_store = reference_store
        self.executor = executor
        self.action_planner = action_planner
        self.audit_path = Path(audit_path) if audit_path is not None else None
        self.baseline = load_native_project(path)
        self.current = self.baseline
        self._last_seen_hash = self.current.sha256
        set_localized_title(self, "Native Mutagen Project Inspector")
        available = self.screen().availableGeometry()
        self.resize(min(980, available.width() - 48), min(680, available.height() - 72))
        layout = QVBoxLayout(self)
        layout.addWidget(
            label(
                "Inspection reads the local file only. Project actions require separate preview and consent.",
                muted=True,
            )
        )
        file_form = QFormLayout()
        self.heading = QLineEdit()
        self.heading.setReadOnly(True)
        add_localized_row(file_form, "Native file", self.heading)
        set_localized_accessible_name(self.heading, "Native file")
        layout.addLayout(file_form)
        file_controls = FlowLayout()
        self.open_button = button("Open another file…", self.open_another)
        self.reference_button = button("Add local project reference", self.add_reference)
        self.refresh_button = button("Check for external changes", self.refresh_project)
        self.baseline_button = button("Use current as baseline", self.accept_current_baseline)
        for control in (
            self.open_button,
            self.reference_button,
            self.refresh_button,
            self.baseline_button,
        ):
            file_controls.addWidget(control)
        layout.addLayout(file_controls)
        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(True)
        self.summary = QPlainTextEdit()
        self.yaml = QPlainTextEdit()
        self.diff = QPlainTextEdit()
        self.diff.setPlainText("No external changes detected.")
        for page, title in (
            (self.summary, "Project summary"),
            (self.yaml, "Native YAML"),
            (self.diff, "External change diff"),
        ):
            page.setReadOnly(True)
            set_localized_accessible_name(page, title)
            add_localized_tab(self.tabs, page, title)
        layout.addWidget(self.tabs, 1)
        controls = FlowLayout()
        self.edit_button = button("Edit project YAML…", self.edit_yaml)
        if audit_path is None:
            set_localized_tooltip(
                self.edit_button, "A local audit path is required before editing project YAML."
            )
        self.actions_button = button("Project actions…", self.open_actions, kind="primary")
        if executor is None:
            set_localized_tooltip(
                self.actions_button, "Select a Mutagen CLI in Settings to enable project actions."
            )
        elif self.audit_path is None:
            set_localized_tooltip(
                self.actions_button, "A local project action audit path is required."
            )
        controls.addWidget(self.actions_button)
        controls.addWidget(self.edit_button)
        controls.addWidget(button("Done", self.accept))
        layout.addLayout(controls)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._schedule_external_refresh)
        self._watcher.directoryChanged.connect(self._schedule_external_refresh)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(300)
        self._refresh_timer.timeout.connect(self._refresh_external_change)
        self._watch_current_project()
        self._render(self.current)
        self.tabs.setFocus()

    def _watch_current_project(self) -> None:
        file_path = str(self.current.path)
        directory_path = str(self.current.path.parent)
        desired_files = {file_path} if self.current.path.is_file() else set()
        desired_directories = {directory_path} if self.current.path.parent.is_dir() else set()
        for stale_path in set(self._watcher.files()) - desired_files:
            self._watcher.removePath(stale_path)
        for stale_path in set(self._watcher.directories()) - desired_directories:
            self._watcher.removePath(stale_path)
        if desired_files and file_path not in self._watcher.files():
            self._watcher.addPath(file_path)
        if desired_directories and directory_path not in self._watcher.directories():
            self._watcher.addPath(directory_path)

    def _schedule_external_refresh(self, _path: str = "") -> None:
        self._refresh_timer.start()

    def _refresh_external_change(self) -> None:
        latest = load_native_project(self.current.path)
        self._watch_current_project()
        if latest.sha256 == self._last_seen_hash:
            return
        self.refresh_project()

    def _render(self, snapshot: NativeProjectSnapshot) -> None:
        tr = partial(translate_text, language=active_language())
        self.heading.setText(str(snapshot.path))
        self.heading.setCursorPosition(0)
        self.heading.setToolTip(str(snapshot.path))
        self.edit_button.setEnabled(self.audit_path is not None and snapshot.valid)
        self.reference_button.setEnabled(self.reference_store is not None and snapshot.valid)
        self.actions_button.setEnabled(
            self.executor is not None and self.audit_path is not None and snapshot.valid
        )
        if not snapshot.valid:
            self.summary.setPlainText(
                f"{tr('Invalid native project file')}\n\n{snapshot.error}\n\nSHA-256: {snapshot.sha256}"
            )
        else:
            none_declared = tr("None declared")
            missing_endpoint = tr("endpoint missing")
            rows = [
                tr("Project directory: {path}").format(path=snapshot.path.parent),
                f"SHA-256: {snapshot.sha256}",
                tr("Sync sessions: {count}").format(
                    count=sum(item.kind == "sync" for item in snapshot.sessions)
                ),
                tr("Forward sessions: {count}").format(
                    count=sum(item.kind == "forward" for item in snapshot.sessions)
                ),
                tr("Hooks: {hooks} · Custom commands: {commands}").format(
                    hooks=len(snapshot.hooks), commands=len(snapshot.commands)
                ),
                tr("Sync defaults: {defaults}").format(
                    defaults=", ".join(snapshot.sync_defaults) or none_declared
                ),
                tr("Forward defaults: {defaults}").format(
                    defaults=", ".join(snapshot.forward_defaults) or none_declared
                ),
                "",
                tr("Declared sessions:"),
            ]
            for session in snapshot.sessions:
                flush = (
                    " · flushOnCreate"
                    if session.flush_on_create is True
                    else " · " + tr("flushOnCreate disabled")
                    if session.flush_on_create is False
                    else ""
                )
                rows.append(
                    f"  {tr(session.kind.title())}: {session.name}{flush}\n"
                    f"    {session.alpha_or_source or missing_endpoint} → "
                    f"{session.beta_or_destination or missing_endpoint}"
                )
                if session.effective_settings:
                    rows.extend(
                        "    " + tr("Effective {key}: {value}").format(key=key, value=value)
                        for key, value in session.effective_settings
                    )
            for label, settings in (
                ("Sync default values", snapshot.sync_default_settings),
                ("Forward default values", snapshot.forward_default_settings),
            ):
                if settings:
                    rows.extend(("", tr(label) + ":"))
                    rows.extend(f"  {key}: {value}" for key, value in settings)
            rows.extend(("", tr("Hooks (shown, never executed):")))
            if snapshot.hooks:
                for name, commands in snapshot.hooks:
                    rows.append(f"  {name}:")
                    rows.extend(f"    {command}" for command in commands)
            else:
                rows.append("  " + none_declared)
            rows.extend(("", tr("Custom commands (shown, never executed):")))
            rows.extend(f"  {name}: {command}" for name, command in snapshot.commands)
            if not snapshot.commands:
                rows.append("  " + none_declared)
            if snapshot.unknown_root_keys:
                rows.extend(
                    ("", tr("Other root keys retained in source:"), *snapshot.unknown_root_keys)
                )
            if snapshot.warnings:
                rows.extend(
                    ("", tr("Validation notes:"), *("• " + item for item in snapshot.warnings))
                )
            self.summary.setPlainText("\n".join(rows))
        self.yaml.setPlainText(snapshot.raw_text or snapshot.error)

    def open_another(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Native Mutagen Project",
            str(self.current.path.parent),
            "Mutagen project (*.yml *.yaml);;All files (*)",
        )
        if not path:
            return
        loaded = load_native_project(path)
        self.baseline = loaded
        self.current = loaded
        self._last_seen_hash = loaded.sha256
        self.diff.setPlainText("No external changes detected.")
        self._watch_current_project()
        self._render(loaded)
        self.tabs.setCurrentWidget(self.summary)

    def refresh_project(self) -> None:
        latest = load_native_project(self.current.path)
        try:
            change = project_diff(self.baseline, latest)
        except ValueError as exc:
            change = str(exc)
        self.current = latest
        self._last_seen_hash = latest.sha256
        self.diff.setPlainText(change)
        self._render(latest)
        self._watch_current_project()
        self.tabs.setCurrentWidget(self.diff)

    def accept_current_baseline(self) -> None:
        self.baseline = self.current
        self.diff.setPlainText("Current source accepted as the new in-memory comparison baseline.")
        self.tabs.setCurrentWidget(self.diff)

    def add_reference(self) -> None:
        if self.reference_store is None or not self.current.valid:
            return
        try:
            reference = self.reference_store.add(self.current.path)
        except (ProjectStoreError, OSError) as exc:
            QMessageBox.warning(self, "Native Mutagen Project", str(exc))
            return
        QMessageBox.information(
            self,
            "Native Mutagen Project",
            f"Added local reference: {reference.name}\n\nThe native project file remains unchanged.",
        )

    def edit_yaml(self) -> None:
        if self.audit_path is None or not self.current.valid:
            return
        dialog = ProjectYamlEditorDialog(self.current, self.audit_path, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.receipt is None:
            return
        latest = load_native_project(self.current.path)
        self.baseline = latest
        self.current = latest
        self._last_seen_hash = latest.sha256
        self.diff.setPlainText(
            "Project YAML saved with a backup. Review and run project actions separately."
        )
        self._watch_current_project()
        self._render(latest)
        self.tabs.setCurrentWidget(self.diff)

    def open_actions(self) -> None:
        if self.executor is None or not self.current.valid:
            return
        self.refresh_project()
        if not self.current.valid:
            return
        if self.audit_path is None:
            return
        dialog = NativeProjectActionDialog(
            self.current,
            self.executor,
            self.audit_path,
            self.action_planner,
            self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh_project()


class NativeProjectManagerDialog(QDialog):
    def __init__(
        self,
        reference_path: str | Path,
        parent: QWidget | None = None,
        *,
        executor: CommandExecutor | None = None,
        audit_path: str | Path | None = None,
        action_planner: ActionPlanner | None = None,
    ) -> None:
        super().__init__(parent)
        self.reference_store = ProjectReferenceStore(reference_path)
        self.executor = executor
        self.action_planner = action_planner
        self.audit_path = (
            Path(audit_path)
            if audit_path is not None
            else Path(reference_path).with_name("mutagen-project-actions.jsonl")
        )
        set_localized_title(self, "Native Mutagen Projects")
        available = self.screen().availableGeometry()
        self.resize(min(850, available.width() - 48), min(480, available.height() - 72))
        layout = QVBoxLayout(self)
        intro = label(
            "This list stores local references to native Mutagen project files.", muted=True
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        file_controls = FlowLayout()
        import_button = button("Open project file…", self.import_project)
        file_controls.addWidget(import_button)
        file_controls.addWidget(button("Create project file…", self.create_project))
        layout.addLayout(file_controls)
        self.reference_status = label("", muted=True)
        self.reference_status.setWordWrap(True)
        layout.addWidget(self.reference_status)
        self.table = QTableWidget(0, 3)
        lang = active_language()
        self.table.setHorizontalHeaderLabels(
            [translate_text(title, lang) for title in ("Project", "Native file", "Reference ID")]
        )
        set_localized_accessible_name(self.table, "Local project references")
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.resizeSection(0, 150)
        header.resizeSection(2, 130)
        self.table.verticalHeader().hide()
        self.table.itemSelectionChanged.connect(self._update_selection_controls)
        layout.addWidget(self.table, 1)
        controls = FlowLayout()
        self.open_button = button("Inspect selected…", self.open_selected, kind="primary")
        self.remove_button = button("Remove local reference", self.remove_selected)
        controls.addWidget(self.open_button)
        controls.addWidget(self.remove_button)
        controls.addWidget(button("Done", self.accept))
        layout.addLayout(controls)
        self.refresh()
        (self.table if self.table.rowCount() else import_button).setFocus()

    def refresh(self) -> None:
        selected = self.selected_reference()
        count = len(self.reference_store.references)
        self.table.clearSelection()
        self.table.setRowCount(count)
        selected_row = -1
        for row, reference in enumerate(self.reference_store.references):
            self.table.setItem(row, 0, QTableWidgetItem(reference.name))
            path_item = QTableWidgetItem(reference.path)
            path_item.setToolTip(reference.path)
            self.table.setItem(row, 1, path_item)
            item = QTableWidgetItem(reference.id)
            item.setData(Qt.ItemDataRole.UserRole, reference.id)
            item.setToolTip(reference.id)
            self.table.setItem(row, 2, item)
            if selected is not None and selected.id == reference.id:
                selected_row = row
        if selected_row >= 0:
            self.table.selectRow(selected_row)
        if count:
            source = "Local project references: {count}"
            set_localized_text(
                self.reference_status,
                source.format(count=count),
                czech=translate_text(source, "cs").format(count=count),
            )
        else:
            set_localized_text(
                self.reference_status, "No references yet. Open a project file to add one."
            )
        self._update_selection_controls()

    def _update_selection_controls(self) -> None:
        selected = self.selected_reference() is not None
        self.open_button.setEnabled(selected)
        self.remove_button.setEnabled(selected)

    def selected_reference(self) -> ProjectReference | None:
        if not self.table.selectionModel().hasSelection():
            return None
        row = self.table.currentRow()
        item = self.table.item(row, 2) if row >= 0 else None
        identifier = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        return next(
            (
                reference
                for reference in self.reference_store.references
                if reference.id == identifier
            ),
            None,
        )

    def import_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Native Mutagen Project",
            str(Path.home()),
            "Mutagen project (*.yml *.yaml);;All files (*)",
        )
        if not path:
            return
        snapshot = load_native_project(path)
        if not snapshot.valid:
            QMessageBox.warning(self, "Native Mutagen Project", snapshot.error)
            return
        viewer = NativeProjectViewerDialog(
            path,
            self.reference_store,
            self,
            executor=self.executor,
            audit_path=self.audit_path,
            action_planner=self.action_planner,
        )
        viewer.exec()
        self.refresh()

    def create_project(self) -> None:
        dialog = NativeProjectCreationDialog(self.audit_path, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.created_path is None:
            return
        viewer = NativeProjectViewerDialog(
            dialog.created_path,
            self.reference_store,
            self,
            executor=self.executor,
            audit_path=self.audit_path,
            action_planner=self.action_planner,
        )
        viewer.exec()
        self.refresh()

    def open_selected(self) -> None:
        reference = self.selected_reference()
        if reference is None:
            return
        dialog = NativeProjectViewerDialog(
            reference.path,
            self.reference_store,
            self,
            executor=self.executor,
            audit_path=self.audit_path,
            action_planner=self.action_planner,
        )
        dialog.exec()
        self.refresh()

    def remove_selected(self) -> None:
        reference = self.selected_reference()
        if reference is None:
            return
        answer = QMessageBox.question(
            self,
            "Remove Project Reference",
            f"Remove the local reference to {reference.name}? The native project file will remain untouched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.reference_store.remove(reference.id)
            self.refresh()
        except (ProjectStoreError, OSError) as exc:
            QMessageBox.warning(self, "Native Mutagen Projects", str(exc))


__all__ = ["NativeProjectManagerDialog", "NativeProjectViewerDialog"]
