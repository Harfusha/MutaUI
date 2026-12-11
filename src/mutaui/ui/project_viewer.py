"""Read-only Mutagen project import and external-change diff viewer."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import suppress
from functools import partial
from pathlib import Path

from PySide6.QtCore import QMetaObject, QObject, Qt, QThreadPool, QTimer, Slot
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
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
from mutaui.ui.project_watch_process import ProjectWatchProcess
from mutaui.ui.project_yaml_editor_dialog import ProjectYamlEditorDialog
from mutaui.ui.widgets.basic import (
    add_localized_row,
    add_localized_tab,
    button,
    label,
    localized_checkbox,
    scroll_page,
    titled_dialog_layout,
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
        self._closed = False
        self._writing = False
        self._preview_valid = False
        self._preview_input: tuple[str, str] | None = None
        self._worker: Worker | None = None
        layout = titled_dialog_layout(self, "Create Native Mutagen Project")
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
        self.browse_button = button("Choose file…", self.choose_path)
        path_row.addWidget(self.path, 1)
        path_row.addWidget(self.browse_button)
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
        layout.addWidget(self.status)
        self.consent = localized_checkbox("I authorize creating this new project file")
        set_localized_text(
            self.consent,
            "I authorize creating this new project file",
            czech="Souhlasím s vytvořením tohoto nového souboru projektu",
        )
        self.consent.setEnabled(False)
        layout.addWidget(self.consent)
        controls = FlowLayout()
        self.preview_button = button("Preview and validate", self.preview)
        self.create_button = button("Create new file", self.create_file, kind="primary")
        self.create_button.setAutoDefault(False)
        self.cancel_button = button("Cancel", self.reject)
        controls.addWidget(self.preview_button)
        controls.addWidget(self.create_button)
        controls.addWidget(self.cancel_button)
        layout.addLayout(controls)
        self.yaml.textChanged.connect(self.invalidate_preview)
        self.path.textChanged.connect(self.invalidate_preview)
        self.consent.toggled.connect(self._update_create_enabled)
        self.invalidate_preview()
        self.path.setFocus()

    def invalidate_preview(self) -> None:
        self._preview_input = None
        self._preview_valid = False
        self.consent.setChecked(False)
        self.consent.setEnabled(False)
        self.create_button.setEnabled(False)
        set_localized_text(self.status, "Preview required before file creation.")

    def choose_path(self) -> None:
        initial = self.path.text().strip() or str(Path.home() / "mutagen.yml")
        language = active_language()
        path, _ = QFileDialog.getSaveFileName(
            self,
            translate_text("Create Native Mutagen Project", language),
            initial,
            translate_text("Mutagen project (mutagen.yml *.yaml)", language),
        )
        if path:
            self.path.setText(path)

    def preview(self) -> None:
        if self._closed or self._worker is not None:
            return
        raw_path, text = self.path.text().strip(), self.yaml.toPlainText()
        self._preview_input = (raw_path, text)

        def validate() -> tuple[bool, tuple[str, ...]]:
            path = Path(raw_path).expanduser() if raw_path else None
            valid, errors = validate_native_project_text(text)
            if path is None:
                errors = (*errors, "Choose the new project file path.")
            elif path.name.casefold() not in {"mutagen.yml", "mutagen.yaml"}:
                errors = (*errors, "New project file must be named mutagen.yml or mutagen.yaml.")
            elif not path.parent.is_dir():
                errors = (*errors, "Project directory must already exist.")
            elif path.expanduser().absolute() == self.audit_path.expanduser().absolute():
                errors = (*errors, "Project audit must be stored in a separate local file.")
            elif path.exists():
                errors = (*errors, "File already exists; this flow never overwrites native YAML.")
            return valid and not errors, errors

        self._preview_valid = False
        self.consent.setChecked(False)
        self.consent.setEnabled(False)
        self.preview_button.setEnabled(False)
        self.create_button.setEnabled(False)
        self.path.setEnabled(False)
        self.yaml.setEnabled(False)
        self.browse_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        set_localized_text(
            self.status,
            "Validating project file…",
            czech="Ověřuje se soubor projektu…",
        )
        self._start_worker(validate, self._preview_finished, self._worker_failed)

    def _start_worker(
        self,
        work: Callable[[], object],
        on_result: Callable[[object], None],
        on_error: Callable[[str], None],
    ) -> None:
        worker = Worker(work)
        self._worker = worker
        assert worker.signals is not None
        worker.signals.result.connect(on_result)
        worker.signals.error.connect(on_error)
        worker.signals.finished.connect(self._worker_finished)
        try:
            QThreadPool.globalInstance().start(worker)
        except Exception as exc:
            self._worker = None
            on_error(str(exc))
            self._worker_finished()

    @Slot(object)
    def _preview_finished(self, result: object) -> None:
        if (
            self._closed
            or not isValid(self)
            or not isinstance(result, tuple)
            or len(result) != 2
            or self._preview_input != (self.path.text().strip(), self.yaml.toPlainText())
        ):
            return
        valid, errors = result
        self._preview_valid = bool(valid)
        self.consent.setEnabled(self._preview_valid)
        if valid:
            set_localized_text(
                self.status,
                "Preview valid. Creation writes a new file only; it does not execute hooks.",
            )
            self._update_create_enabled()
            return
        set_localized_text(
            self.status,
            "Preview blocked:\n" + "\n".join(errors),
            czech="Náhled zablokován:\n"
            + "\n".join(translate_text(error, "cs") for error in errors),
        )

    @Slot(str)
    def _worker_failed(self, error: str) -> None:
        if not self._closed and isValid(self):
            self._preview_valid = False
            self.consent.setEnabled(False)
            if self._writing and error.startswith("Project file was created at "):
                set_localized_text(
                    self.status,
                    f"Project file was created, but audit completion failed: {error}",
                    czech=f"Soubor projektu byl vytvořen, ale dokončení auditu selhalo: {error}",
                )
                return
            set_localized_text(
                self.status,
                f"Project file operation failed: {error}",
                czech=f"Operace se souborem projektu selhala: {translate_text(error, 'cs')}",
            )

    @Slot()
    def _worker_finished(self) -> None:
        self._worker = None
        self._writing = False
        if not isValid(self) or self._closed:
            return
        self.preview_button.setEnabled(True)
        self.path.setEnabled(True)
        self.yaml.setEnabled(True)
        self.browse_button.setEnabled(True)
        self.cancel_button.setEnabled(True)
        self._update_create_enabled()

    def _update_create_enabled(self, *_args: object) -> None:
        self.create_button.setEnabled(
            self._worker is None and self._preview_valid and self.consent.isChecked()
        )

    def create_file(self) -> None:
        current_input = (self.path.text().strip(), self.yaml.toPlainText())
        if (
            self._closed
            or self._worker is not None
            or not self._preview_valid
            or self._preview_input != current_input
            or not self.consent.isChecked()
        ):
            return
        path, text = current_input
        self._preview_valid = False
        self.create_button.setEnabled(False)
        self.preview_button.setEnabled(False)
        self.path.setEnabled(False)
        self.yaml.setEnabled(False)
        self.browse_button.setEnabled(False)
        self.consent.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self._writing = True
        set_localized_text(
            self.status,
            "Creating new project file…",
            czech="Vytváří se nový soubor projektu…",
        )

        def create() -> NativeProjectSnapshot:
            return create_native_project_file(path, text, audit_path=self.audit_path)

        self._start_worker(create, self._creation_finished, self._worker_failed)

    @Slot(object)
    def _creation_finished(self, snapshot: object) -> None:
        if not isValid(self) or self._closed:
            return
        if isinstance(snapshot, NativeProjectSnapshot):
            self.created_path = snapshot.path
            self._closed = True
            self.accept()

    def reject(self) -> None:
        if self._writing:
            self._show_close_blocked()
            return
        self._closed = True
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._writing:
            self._show_close_blocked()
            event.ignore()
            return
        self._closed = True
        super().closeEvent(event)

    def _show_close_blocked(self) -> None:
        set_localized_text(
            self.status,
            "Wait until project creation finishes before closing.",
            czech="Před zavřením počkejte na dokončení vytváření projektu.",
        )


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
        self._preview_target_id: str | None = None
        self._preview_generation = 0
        self._preview_key: tuple[str, str, str] | None = None
        self._preview_workers: dict[int, tuple[Worker, list[QMetaObject.Connection]]] = {}
        self._preview_request: (
            tuple[int, NativeProjectSnapshot, str, str, tuple[str, str, str]] | None
        ) = None
        self._preview_pending = False
        set_localized_title(self, "Preview Native Mutagen Project Action")
        available = self.screen().availableGeometry()
        self.resize(min(760, available.width() - 48), min(560, available.height() - 72))
        layout = titled_dialog_layout(self, "Preview Native Mutagen Project Action")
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
        self._preview_generation += 1
        self._preview_request = None
        for _worker, connections in self._preview_workers.values():
            for connection in connections:
                with suppress(RuntimeError, TypeError):
                    QObject.disconnect(connection)
        self._preview_workers.clear()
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
        selection = (
            str(self.snapshot.path),
            action,
            self.command.currentText() if action == "run" else "",
        )
        if self._preview_pending or self._preview_key != selection or self._preview_plan is None:
            raise ProjectActionError(
                "The current action preview is not ready; refresh and review it."
            )
        return self._preview_plan

    def refresh_preview(self) -> None:
        if self._closed:
            return
        self.consent.setChecked(False)
        self.shell_consent.setChecked(False)
        self._preview_generation += 1
        generation = self._preview_generation
        snapshot = self.snapshot
        action = self.action.currentText()
        command = self.command.currentText() if action == "run" else ""
        key = (str(snapshot.path), action, command)
        self._preview_key = None
        self._preview_pending = True
        self._preview_plan = None
        self._preview_target_id = None
        self.consent.setEnabled(False)
        self.shell_consent.setEnabled(False)
        self.command.setEnabled(self.action.currentText() == "run" and self.command.count() > 0)
        self.preview.setPlainText(translate_text("Loading action preview…", active_language()))
        self.recovery_button.setEnabled(False)
        self._update_execute_enabled()
        self._preview_request = (generation, snapshot, action, command, key)
        self._start_preview_request()

    def _start_preview_request(self) -> None:
        if self._closed or self._preview_workers or self._preview_request is None:
            return
        generation, snapshot, action, command, key = self._preview_request
        self._preview_request = None

        def make_preview() -> tuple[
            int, NativeProjectSnapshot | None, ProjectActionPlan | None, bool, str, str | None
        ]:
            fresh_snapshot = None
            try:
                fresh_snapshot = load_native_project(snapshot.path)
                plan = plan_project_action(
                    fresh_snapshot, action, command if action == "run" else None
                )
            except Exception as exc:
                try:
                    pending = bool(pending_project_executions(snapshot.path))
                except Exception:
                    pending = False
                return generation, fresh_snapshot, None, pending, str(exc), None
            try:
                pending = bool(pending_project_executions(snapshot.path))
                target_id = None if plan.read_only else project_target_id(plan.path)
                return generation, fresh_snapshot, plan, pending, "", target_id
            except Exception as exc:
                return generation, None, None, False, str(exc), None

        worker = Worker(make_preview)
        assert worker.signals is not None
        connections = [
            worker.signals.result.connect(self._preview_succeeded),
            worker.signals.error.connect(self._preview_failed),
        ]
        self._preview_workers[generation] = (worker, connections)
        try:
            QThreadPool.globalInstance().start(worker)
        except Exception as exc:
            self._finish_preview(generation, key, None, None, False, str(exc))
            self._start_preview_request()

    @Slot(object)
    def _preview_succeeded(self, result: object) -> None:
        if self._closed or not isValid(self):
            return
        if not isinstance(result, tuple) or len(result) != 6:
            return
        generation, snapshot, plan, pending, error, target_id = result
        if not isinstance(generation, int):
            return
        self._finish_preview(
            generation,
            self._preview_key_for(generation) if generation == self._preview_generation else None,
            snapshot,
            plan,
            pending,
            error,
            target_id,
        )
        self._start_preview_request()

    @Slot(str)
    def _preview_failed(self, error: str) -> None:
        if self._closed or not isValid(self) or not self._preview_workers:
            return
        generation = next(iter(self._preview_workers))
        self._finish_preview(
            generation,
            self._preview_key_for(generation) if generation == self._preview_generation else None,
            None,
            None,
            False,
            error,
        )
        self._start_preview_request()

    def _preview_key_for(self, generation: int) -> tuple[str, str, str] | None:
        # A generation is current only while its captured selection still matches.
        if generation != self._preview_generation:
            return None
        action = self.action.currentText()
        return (
            str(self.snapshot.path),
            action,
            self.command.currentText() if action == "run" else "",
        )

    def _finish_preview(
        self,
        generation: int,
        key: tuple[str, str, str] | None,
        snapshot: NativeProjectSnapshot | None,
        plan: ProjectActionPlan | None,
        pending: bool,
        error: str,
        target_id: str | None = None,
    ) -> bool:
        entry = self._preview_workers.pop(generation, None)
        if entry is not None:
            for connection in entry[1]:
                with suppress(RuntimeError, TypeError):
                    QObject.disconnect(connection)
        if generation != self._preview_generation or self._closed or not isValid(self):
            return False
        if snapshot is not None:
            self.snapshot = snapshot
            command = self.command.currentText()
            names = [name for name, _ in snapshot.commands]
            if [self.command.itemText(i) for i in range(self.command.count())] != names:
                self.command.blockSignals(True)
                self.command.clear()
                self.command.addItems(names)
                self.command.setCurrentText(
                    command if command in names else (names[0] if names else "")
                )
                self.command.blockSignals(False)
                new_key = (
                    str(self.snapshot.path),
                    self.action.currentText(),
                    self.command.currentText() if self.action.currentText() == "run" else "",
                )
                if key != new_key:
                    self.refresh_preview()
                    return True
        self._preview_pending = False
        self.recovery_button.setVisible(pending)
        self.recovery_button.setEnabled(not self._running)
        if error or plan is None or pending:
            self.preview.setPlainText(
                translate_text(error or "Unable to plan project action.", active_language())
            )
            self.recovery_button.setVisible(pending)
            self.consent.setVisible(False)
            self.shell_consent.setVisible(False)
            self.consent.setEnabled(False)
            self.shell_consent.setEnabled(False)
            self._preview_plan = None
            self._update_execute_enabled()
            return True
        self._preview_target_id = target_id
        self._preview_key = key
        self.consent.setChecked(False)
        self.shell_consent.setChecked(False)
        self._render_preview(plan)
        valid_preview = self._preview_plan is plan and self._preview_key == key
        self.consent.setEnabled(valid_preview)
        self.shell_consent.setEnabled(valid_preview)
        return True

    def _render_preview(self, plan: ProjectActionPlan) -> None:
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
            target_id = self._preview_target_id
            if target_id is None:
                self._preview_plan = None
                self._update_execute_enabled()
                return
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
            and not self._preview_pending
            and self._preview_key
            == (
                str(self.snapshot.path),
                self.action.currentText(),
                self.command.currentText() if self.action.currentText() == "run" else "",
            )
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

        def recover() -> tuple[int, NativeProjectSnapshot | None, str | None]:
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
            try:
                snapshot = load_native_project(source)
            except Exception as exc:
                return count, None, str(exc)
            if not snapshot.valid:
                return count, snapshot, snapshot.error or "Native project could not be loaded."
            return count, snapshot, None

        def finished(result: object = None, error: str = "") -> None:
            self._running = False
            self.action.setEnabled(True)
            if isinstance(result, tuple) and len(result) == 3:
                _, snapshot, load_error = result
                if isinstance(snapshot, NativeProjectSnapshot):
                    self.snapshot = snapshot
                if load_error:
                    error = translate_text(
                        "Project recovery completed, but reloading the project failed: {error}",
                        active_language(),
                    ).format(error=load_error)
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
                result = recover()
            except Exception as exc:
                finished(error=str(exc))
            else:
                finished(result)
            return
        self._start_worker(recover, finished, lambda error: finished(error=error))

    def execute(self, checked: bool = False, *, async_execution: bool = False) -> None:
        if self._closed or self._running:
            return
        action_plan = None
        plan = None
        try:
            plan = self._preview_plan
            selection = (
                str(self.snapshot.path),
                self.action.currentText(),
                self.command.currentText() if self.action.currentText() == "run" else "",
            )
            if (
                self._preview_pending
                or self._preview_key != selection
                or plan is None
                or plan.action != selection[1]
                or plan.command_name != (selection[2] or None)
            ):
                raise ProjectActionError(
                    "Project target changed after preview; refresh and review again."
                )
            if not plan.read_only and self.action_planner is None:
                raise ProjectActionError(
                    translate_text(
                        "Action planning is unavailable; no project action was run.",
                        active_language(),
                    )
                )
            if not plan.read_only and self.action_planner is not None:
                target_id = self._preview_target_id
                if target_id is None:
                    raise ProjectActionError(
                        "Project target identity is unavailable; refresh preview."
                    )
                action_plan = prepare_action_plan(plan, self.action_planner, target_id=target_id)
                if action_plan.target_ids != (target_id,):
                    with suppress(ValueError):
                        self.action_planner.cancel(action_plan.plan_id)
                    action_plan = None
                    raise ProjectActionError(
                        "Project target changed after preview; refresh and review again."
                    )
                typed_confirmation = None
                if action_plan.requires_typed_confirmation:
                    language = active_language()
                    prompt = QInputDialog(self)
                    prompt.setWindowTitle(translate_text("Second Confirmation", language))
                    prompt.setLabelText(
                        translate_text(
                            "Type {confirmation} to approve this project action.", language
                        ).format(confirmation=action_plan.typed_confirmation)
                    )
                    prompt.setCancelButtonText(translate_text("Cancel", language))
                    accepted = prompt.exec()
                    typed_confirmation = prompt.textValue()
                    prompt.deleteLater()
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
            language = active_language()
            QMessageBox.warning(
                self,
                translate_text("Native Mutagen Project", language),
                translate_text(str(exc), language),
            )
            return

        self._running = True
        self.execute_button.setEnabled(False)
        self.recovery_button.setEnabled(False)
        self.action.setEnabled(False)
        self.command.setEnabled(False)
        self.consent.setEnabled(False)
        self.shell_consent.setEnabled(False)
        self.preview.appendPlainText(
            "\n" + translate_text("Running project action in background thread…", active_language())
        )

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
            result = stdout.strip() or translate_text(
                "Mutagen completed without output.", active_language()
            )
            postcheck_error = getattr(receipt, "postcheck_error", None)
            postcheck_result = getattr(receipt, "postcheck_result", None)
            if postcheck_error:
                result += "\n\n" + translate_text(
                    "Action ran; verification or audit issue: {error}", active_language()
                ).format(error=postcheck_error)
            elif postcheck_result is not None:
                result += "\n\n" + translate_text("Project state verified.", active_language())
            QMessageBox.information(
                self, translate_text("Native Mutagen Project", active_language()), result
            )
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
            language = active_language()
            QMessageBox.warning(
                self,
                translate_text("Native Mutagen Project", language),
                translate_text(str(err_str), language),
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
        self._closed = False
        self._loading = True
        self._load_generation = 0
        self._loading_path: Path | None = None
        self._external_dirty = False
        self._show_actions_after_rescan = False
        self._watch_path: str | None = None
        self._watch_generation = 0
        self._watch_available = False
        self._watch_process = ProjectWatchProcess(QApplication.instance())
        self._watch_process.ready.connect(self._watch_ready)
        self._watch_process.changed.connect(self._watch_changed)
        self._watch_process.failed.connect(self._watch_failed)
        self._watch_process.finished.connect(self._watch_process.deleteLater)
        watch_process = self._watch_process
        self.destroyed.connect(
            lambda _dialog=None, manager=watch_process: (
                manager.close() if isValid(manager) else None
            )
        )
        self._active_worker: Worker | None = None
        self._worker_connections: list[QMetaObject.Connection] = []
        self._worker_result_callback: Callable[[object], None] | None = None
        self._worker_error_callback: Callable[[str], None] | None = None
        self.baseline: NativeProjectSnapshot | None = None
        self.current: NativeProjectSnapshot | None = None
        self._last_seen_hash = ""
        initial_path = Path(path)
        set_localized_title(self, "Native Mutagen Project Inspector")
        available = self.screen().availableGeometry()
        self.resize(min(980, available.width() - 48), min(680, available.height() - 72))
        layout = titled_dialog_layout(self, "Native Mutagen Project Inspector")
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
        self.status = label("Loading project…", muted=True)
        set_localized_text(self.status, "Loading project…", czech="Načítání projektu…")
        self.status.setWordWrap(True)
        self.status.setAccessibleName(self.status.text())
        layout.addWidget(self.status)
        self.diff.setPlainText(translate_text("No external changes detected.", active_language()))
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
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(300)
        self._refresh_timer.timeout.connect(self._refresh_external_change)
        self._poll_timer = QTimer(self)
        self._poll_timer.setSingleShot(True)
        self._poll_timer.setInterval(2500)
        self._poll_timer.timeout.connect(self._poll_project)
        self._set_controls_enabled(False)
        self.tabs.setFocus()
        self._load_project(initial_path, purpose="initial")

    def _set_controls_enabled(self, enabled: bool) -> None:
        self.open_button.setEnabled(True)
        for control in (
            self.reference_button,
            self.refresh_button,
            self.baseline_button,
            self.edit_button,
            self.actions_button,
        ):
            control.setEnabled(enabled)

    def _disconnect_load_worker(self) -> None:
        for connection in self._worker_connections:
            with suppress(RuntimeError, TypeError):
                QObject.disconnect(connection)
        self._worker_connections.clear()
        self._active_worker = None
        self._worker_result_callback = None
        self._worker_error_callback = None

    def _load_project(
        self, path: Path, *, purpose: str, expected_sha256: str | None = None
    ) -> None:
        if self._closed:
            return
        self._refresh_timer.stop()
        self._disconnect_load_worker()
        if purpose != "external":
            self._show_actions_after_rescan = False
        self._load_generation += 1
        generation = self._load_generation
        self._loading = True
        self._loading_path = path
        self._external_dirty = False
        self._set_controls_enabled(False)
        set_localized_text(self.status, "Loading project…", czech="Načítání projektu…")
        self.status.setAccessibleName(self.status.text())
        self._watch_current_project()

        def loaded(value: object) -> None:
            if self._closed or generation != self._load_generation:
                return
            snapshot = value
            assert isinstance(snapshot, NativeProjectSnapshot)
            self._loading = False
            if purpose == "external" and snapshot.sha256 == self._last_seen_hash:
                self.status.clear()
                self.status.setAccessibleName("")
                self._watch_current_project()
                self._set_controls_enabled(True)
                rescan_scheduled = self._schedule_dirty_rescan()
                if rescan_scheduled:
                    self._set_controls_enabled(False)
                if self._show_actions_after_rescan and not rescan_scheduled:
                    self._show_actions_after_rescan = False
                    self._show_actions()
                self._ensure_polling()
                return
            editor_conflict = (
                purpose == "editor"
                and expected_sha256 is not None
                and snapshot.sha256 != expected_sha256
            )
            if purpose in {"initial", "open", "editor"} and not editor_conflict:
                self.baseline = snapshot
                self.current = snapshot
                self._last_seen_hash = snapshot.sha256
                self.diff.setPlainText(
                    translate_text(
                        "Project YAML saved with a backup. Review and run project actions separately.",
                        active_language(),
                    )
                    if purpose == "editor"
                    else translate_text("No external changes detected.", active_language())
                )
                self.tabs.setCurrentWidget(
                    self.summary
                    if purpose == "open"
                    else self.diff
                    if purpose == "editor"
                    else self.summary
                )
            else:
                assert self.baseline is not None
                try:
                    change = project_diff(self.baseline, snapshot)
                except ValueError as exc:
                    change = str(exc)
                self.current = snapshot
                self._last_seen_hash = snapshot.sha256
                if editor_conflict:
                    change = (
                        translate_text(
                            "Project YAML changed again after the editor saved it. "
                            "Current file contents are shown; review the changes.",
                            active_language(),
                        )
                        + "\n\n"
                        + change
                    )
                self.diff.setPlainText(change)
                self.tabs.setCurrentWidget(self.diff)
            self.status.clear()
            self.status.setAccessibleName("")
            self._set_controls_enabled(True)
            self._render(snapshot)
            self._watch_current_project()
            rescan_scheduled = self._schedule_dirty_rescan()
            if rescan_scheduled:
                self._set_controls_enabled(False)
            if purpose == "pre_action":
                if rescan_scheduled:
                    self._show_actions_after_rescan = True
                else:
                    self._show_actions()
            elif purpose == "external" and self._show_actions_after_rescan and not rescan_scheduled:
                self._show_actions_after_rescan = False
                self._show_actions()
            self._ensure_polling()

        def failed(error: str) -> None:
            if self._closed or generation != self._load_generation:
                return
            self._loading = False
            set_localized_text(
                self.status,
                f"Project could not be loaded: {error}",
                czech=f"Projekt se nepodařilo načíst: {error}",
            )
            self.status.setAccessibleName(self.status.text())
            self._set_controls_enabled(self.current is not None)
            if self.current is not None:
                self._render(self.current)
            self._loading_path = self.current.path if self.current is not None else path
            self._watch_current_project()
            rescan_scheduled = self._schedule_dirty_rescan()
            if rescan_scheduled:
                self._set_controls_enabled(False)
            if purpose == "external" and self._show_actions_after_rescan and not rescan_scheduled:
                self._show_actions_after_rescan = False
            self._ensure_polling()

        def read() -> tuple[int, NativeProjectSnapshot | str]:
            try:
                return generation, load_native_project(path)
            except Exception as exc:
                return generation, str(exc)

        worker = Worker(read)
        self._active_worker = worker
        self._worker_result_callback = loaded
        self._worker_error_callback = failed
        assert worker.signals is not None
        self._worker_connections = [
            worker.signals.result.connect(self._load_succeeded),
        ]
        try:
            QThreadPool.globalInstance().start(worker)
        except Exception as exc:
            self._disconnect_load_worker()
            failed(str(exc))

    @Slot(object)
    def _load_succeeded(self, result: object) -> None:
        if not isinstance(result, tuple) or len(result) != 2:
            return
        generation, value = result
        if generation != self._load_generation or self._closed or not isValid(self):
            return
        callback = self._worker_result_callback
        error_callback = self._worker_error_callback
        self._disconnect_load_worker()
        if isinstance(value, NativeProjectSnapshot):
            if callback is not None:
                callback(value)
        else:
            if error_callback is not None:
                error_callback(str(value))

    def done(self, result: int) -> None:
        self._closed = True
        self._load_generation += 1
        self._refresh_timer.stop()
        self._poll_timer.stop()
        self._watch_process.close()
        self._external_dirty = False
        self._show_actions_after_rescan = False
        self._disconnect_load_worker()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._closed = True
        self._load_generation += 1
        self._refresh_timer.stop()
        self._poll_timer.stop()
        self._watch_process.close()
        self._external_dirty = False
        self._show_actions_after_rescan = False
        self._disconnect_load_worker()
        super().closeEvent(event)

    def _watch_current_project(self) -> None:
        path = (
            self._loading_path
            if self._loading
            else (self.current.path if self.current is not None else None)
        )
        if path is None:
            return
        file_path = str(path)
        if file_path == self._watch_path:
            return
        self._watch_path = file_path
        self._watch_available = False
        self._watch_generation = self._watch_process.set_path(file_path)
        self._poll_timer.start()

    def _watch_ready(self, generation: int) -> None:
        if self._closed or generation != self._watch_generation:
            return
        if self._watch_available:
            return
        self._watch_available = True
        self._poll_timer.stop()
        # Re-read after registration to catch edits between the load and watch setup.
        self._schedule_external_refresh()

    def _watch_changed(self, generation: int) -> None:
        if generation == self._watch_generation:
            self._schedule_external_refresh()

    def _watch_failed(self, generation: int) -> None:
        if self._closed or generation != self._watch_generation:
            return
        self._watch_available = False
        self._ensure_polling()

    def _ensure_polling(self) -> None:
        if self._watch_available:
            return
        if not self._closed and self._watch_path is not None:
            self._poll_timer.start()
            if not self._loading:
                warning = translate_text(
                    "Real-time watching is unavailable. Periodic checks may detect changes with delay.",
                    active_language(),
                )
                if warning not in self.status.text():
                    existing = self.status.text()
                    set_localized_text(
                        self.status,
                        f"{existing}\n{warning}" if existing else warning,
                        czech=(
                            f"{existing}\nSledování v reálném čase není dostupné. Změny mohou být zjištěny se zpožděním."
                            if existing
                            else "Sledování v reálném čase není dostupné. Změny mohou být zjištěny se zpožděním."
                        ),
                    )
                    self.status.setAccessibleName(self.status.text())

    def _poll_project(self) -> None:
        if self._closed:
            return
        if self._loading:
            self._external_dirty = True
        elif self.current is not None:
            self.refresh_project(external=True)
        elif self._loading_path is not None:
            self._load_project(
                self._loading_path,
                purpose="initial" if self.baseline is None else "external",
            )

    def _schedule_external_refresh(self, _path: str = "") -> None:
        if self._closed:
            return
        if self._loading:
            self._external_dirty = True
            return
        self._refresh_timer.start()

    def _schedule_dirty_rescan(self) -> bool:
        if self._external_dirty and not self._closed:
            self._external_dirty = False
            self._refresh_timer.start()
            return True
        return False

    def _refresh_external_change(self) -> None:
        if self._closed:
            return
        if self._loading:
            self._external_dirty = True
            return
        if self.current is None:
            return
        self.refresh_project(external=True)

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
            translate_text("Import Native Mutagen Project", active_language()),
            str(self.current.path.parent) if self.current is not None else str(Path.home()),
            "Mutagen project (*.yml *.yaml);;All files (*)",
        )
        if not path:
            return
        self._load_project(Path(path), purpose="open")

    def refresh_project(self, *, external: bool = False) -> None:
        if self.current is None or self._loading:
            return
        self._load_project(self.current.path, purpose="external" if external else "refresh")

    def accept_current_baseline(self) -> None:
        if self.current is None or self._loading:
            return
        self.baseline = self.current
        self.diff.setPlainText(
            translate_text(
                "Current source accepted as the new in-memory comparison baseline.",
                active_language(),
            )
        )
        self.tabs.setCurrentWidget(self.diff)

    def add_reference(self) -> None:
        if (
            self.current is None
            or self._loading
            or self.reference_store is None
            or not self.current.valid
        ):
            return
        try:
            reference = self.reference_store.add(self.current.path)
        except (ProjectStoreError, OSError) as exc:
            QMessageBox.warning(
                self,
                translate_text("Native Mutagen Project", active_language()),
                str(exc),
            )
            return
        QMessageBox.information(
            self,
            translate_text("Native Mutagen Project", active_language()),
            translate_text(
                "Added local reference: {name}\n\nThe native project file remains unchanged.",
                active_language(),
            ).format(name=reference.name),
        )

    def edit_yaml(self) -> None:
        if (
            self.current is None
            or self._loading
            or self.audit_path is None
            or not self.current.valid
        ):
            return
        edited_snapshot = self.current
        dialog = ProjectYamlEditorDialog(edited_snapshot, self.audit_path)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.receipt is None:
            return
        if not isValid(self) or self._closed:
            return
        if self.current is None or self.current.path != edited_snapshot.path:
            return
        self._load_project(
            edited_snapshot.path,
            purpose="editor",
            expected_sha256=dialog.receipt.write.new_sha256,
        )

    def open_actions(self) -> None:
        if self.current is None or self._loading or self.executor is None or not self.current.valid:
            return
        self._load_project(self.current.path, purpose="pre_action")

    def _show_actions(self) -> None:
        if self.current is None or not self.current.valid:
            return
        executor = self.executor
        if executor is None:
            return
        if self.audit_path is None:
            return
        dialog = NativeProjectActionDialog(
            self.current,
            executor,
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
        layout = titled_dialog_layout(self, "Native Mutagen Projects")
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
            translate_text("Import Native Mutagen Project", active_language()),
            str(Path.home()),
            "Mutagen project (*.yml *.yaml);;All files (*)",
        )
        if not path:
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
            translate_text("Remove Project Reference", active_language()),
            translate_text(
                "Remove the local reference to {name}? The native project file will remain untouched.",
                active_language(),
            ).format(name=reference.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.reference_store.remove(reference.id)
            self.refresh()
        except (ProjectStoreError, OSError) as exc:
            QMessageBox.warning(
                self,
                translate_text("Native Mutagen Projects", active_language()),
                str(exc),
            )


__all__ = ["NativeProjectManagerDialog", "NativeProjectViewerDialog"]
