from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from PySide6.QtCore import QMetaObject, QObject, QSignalBlocker, Qt, QThreadPool, Slot
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from mutaui.services.ssh_profiles import (
    SSHCommandResult,
    SSHHostProfile,
    parse_ssh_config,
    resolve_ssh_options,
    test_ssh_connection,
)
from mutaui.ui.localization import (
    announce_accessible_message,
    set_localized_accessible_name,
    set_localized_placeholder,
    set_localized_title,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.widgets.basic import button, dialog_heading, label
from mutaui.ui.widgets.flow_layout import FlowLayout
from mutaui.ui.worker import Worker


def _localized_ssh_result_message(message: str) -> str:
    language = active_language()
    prefix = "Could not run OpenSSH: "
    if message.startswith(prefix):
        return translate_text("Could not run OpenSSH: {error}", language).format(
            error=message.removeprefix(prefix)
        )
    return translate_text(message, language)


class SSHProfileManagerDialog(QDialog):
    """Inspect local SSH aliases and run an explicit strict-host-key test."""

    def __init__(
        self, parent: QWidget | None = None, config_path: str | Path | None = None
    ) -> None:
        super().__init__(parent)
        self.config_path = Path(config_path) if config_path else Path.home() / ".ssh" / "config"
        self._profiles: dict[str, SSHHostProfile] = {}
        self._missing_alias = ""
        self._config_valid = False
        self._config_missing = False
        self._running = False
        self._closed = False
        self._active_worker: Worker | None = None
        self._worker_connections: list[QMetaObject.Connection] = []
        self._result_callback: Callable[[object], None] | None = None
        self._error_callback: Callable[[str], None] | None = None
        set_localized_title(self, "SSH Profiles")
        self.resize(760, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(dialog_heading("OpenSSH profile inspection"))
        layout.addWidget(
            label(
                "Inspect aliases from your local OpenSSH config. The optional connection test requires a known host key.",
                muted=True,
            )
        )
        self.config_status = label("", muted=True)
        self.config_status.setTextFormat(Qt.TextFormat.PlainText)
        self.config_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.config_status.setWordWrap(True)
        self.config_status.setMinimumWidth(1)
        layout.addWidget(self.config_status)
        config_row = QHBoxLayout()
        self.config_path_field = QLineEdit(str(self.config_path))
        self.config_path_field.setReadOnly(True)
        self.config_path_field.setCursorPosition(0)
        self.config_path_field.setAccessibleName(
            "Cesta ke konfiguraci SSH" if active_language() == "cs" else "SSH configuration path"
        )
        config_row.addWidget(self.config_path_field, 1)
        self.reload_button = button("Reload config", self.reload_config)
        config_row.addWidget(self.reload_button)
        layout.addLayout(config_row)
        self.config_notices = QPlainTextEdit()
        self.config_notices.setReadOnly(True)
        self.config_notices.setMinimumHeight(120)
        self.config_notices.setMaximumHeight(220)
        set_localized_accessible_name(self.config_notices, "SSH configuration notices")
        layout.addWidget(self.config_notices)

        row = QHBoxLayout()
        self.alias_input = QComboBox()
        self.alias_input.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        alias_label = label("SSH alias")
        alias_label.setBuddy(self.alias_input)
        set_localized_accessible_name(self.alias_input, "SSH alias")
        set_localized_placeholder(self.alias_input, "Choose an SSH alias")
        row.addWidget(alias_label)
        row.addWidget(self.alias_input, 1)
        layout.addLayout(row)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        set_localized_accessible_name(self.details, "SSH details")
        set_localized_placeholder(
            self.details, "Select an SSH alias, then choose Resolve with ssh -G."
        )
        layout.addWidget(self.details, 1)

        controls = FlowLayout()
        self.resolve_button = button(
            "Resolve with ssh -G",
            self.resolve_selected,
            kind="primary",
        )
        self.test_button = button(
            "Test connection…",
            self.test_selected,
        )
        controls.addWidget(self.resolve_button)
        controls.addWidget(self.test_button)
        controls.addWidget(button("Done", self.accept))
        layout.addLayout(controls)
        self.alias_input.currentTextChanged.connect(self._selection_changed)
        self.reload_config()

    def _can_close(self) -> bool:
        if self._running and not self._closed:
            answer = QMessageBox.question(
                self,
                translate_text("SSH operation in progress", active_language()),
                translate_text(
                    "An SSH resolution or connection test is currently running. Close anyway?",
                    active_language(),
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        return True

    def _release_worker(self) -> None:
        for connection in self._worker_connections:
            with suppress(RuntimeError, TypeError):
                QObject.disconnect(connection)
        self._worker_connections.clear()
        worker, self._active_worker = self._active_worker, None
        if worker is not None:
            worker.signals = None
        self._result_callback = None
        self._error_callback = None
        self._running = False

    def done(self, result: int) -> None:
        if not self._can_close():
            return
        self._closed = True
        self._release_worker()
        super().done(result)

    def accept(self) -> None:
        self.done(QDialog.DialogCode.Accepted)

    def reject(self) -> None:
        self.done(QDialog.DialogCode.Rejected)

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._can_close():
            event.ignore()
            return
        self._closed = True
        self._release_worker()
        super().closeEvent(event)

    def _start_operation(
        self,
        work: Callable[[], SSHCommandResult],
        on_result: Callable[[object], None],
        on_error: Callable[[str], None],
    ) -> None:
        worker = Worker(work)
        signals = worker.signals
        assert signals is not None
        self._active_worker = worker
        self._result_callback = on_result
        self._error_callback = on_error
        self._worker_connections = [
            signals.result.connect(self._operation_succeeded),
            signals.error.connect(self._operation_failed),
        ]
        try:
            QThreadPool.globalInstance().start(worker)
        except Exception as exc:
            self._operation_failed(str(exc))

    @Slot(object)
    def _operation_succeeded(self, result: object) -> None:
        callback = self._result_callback
        self._release_worker()
        if not self._closed and isValid(self) and callback is not None:
            callback(result)

    @Slot(str)
    def _operation_failed(self, error: str) -> None:
        callback = self._error_callback
        self._release_worker()
        if not self._closed and isValid(self) and callback is not None:
            callback(error)

    def reload_config(self) -> None:
        selected = self.alias_input.currentText() or self._missing_alias
        result = parse_ssh_config(self.config_path)
        self._profiles = {profile.alias: profile for profile in result.profiles}
        with QSignalBlocker(self.alias_input):
            self.alias_input.clear()
            self.alias_input.addItems(list(self._profiles))
            if selected in self._profiles:
                self.alias_input.setCurrentText(selected)
            elif selected:
                # Reload must not silently retarget Resolve/Test to a different host.
                self._missing_alias = selected
                self.alias_input.setCurrentIndex(-1)
            elif self._profiles:
                self.alias_input.setCurrentIndex(0)
        language = active_language()
        self._config_missing = any(
            warning.startswith("SSH config not found:") for warning in result.warnings
        )
        status = translate_text(
            "SSH configuration file not found."
            if self._config_missing
            else "Read-only"
            if result.valid
            else "Config could not be read safely. SSH operations are disabled.",
            language,
        )
        self.config_status.setText(status)
        # The status and selectable path already identify the missing file.
        notices = [
            warning for warning in result.warnings
            if warning != f"SSH config not found: {self.config_path}"
        ]
        self.config_notices.setPlainText("\n".join(notices))
        self.config_notices.setVisible(bool(notices))
        self._config_valid = result.valid
        self._selection_changed()

    def _selection_changed(self) -> None:
        self.details.clear()
        if self.alias_input.currentText() in self._profiles:
            self._missing_alias = ""
        if self._config_missing:
            message = "Create an OpenSSH config with a Host alias at the path above, then reload the config."
        elif not self._config_valid:
            message = "Review the configuration notices, fix the file, and reload before testing a connection."
        elif not self._profiles:
            message = "No concrete SSH aliases found. Add a Host alias to the config and reload. Wildcard and Match rules appear in configuration notices."
        elif self._missing_alias:
            message = "The selected SSH alias is no longer available. Choose an alias to continue."
        else:
            message = ""
        if message:
            self.details.setPlainText(
                translate_text(message, active_language())
            )
        self._update_actions()

    def _update_actions(self) -> None:
        available = self._config_valid and bool(self._profiles) and not self._running
        self.alias_input.setEnabled(available)
        self.reload_button.setEnabled(not self._running)
        selected = available and self.alias_input.currentText() in self._profiles
        self.resolve_button.setEnabled(selected)
        self.test_button.setEnabled(selected)

    def resolve_selected(self, checked: bool = False) -> None:
        if self._closed:
            return
        alias = self.alias_input.currentText()
        if not self._config_valid or alias not in self._profiles or self._running:
            return
        answer = QMessageBox.question(
            self,
            translate_text("Resolve effective SSH configuration", active_language()),
            translate_text(
                "Resolve effective OpenSSH options for {alias}? OpenSSH can run local commands from Match exec directives while resolving configuration. This does not connect to the host. Continue?",
                active_language(),
            ).format(alias=alias),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._running = True
        self._update_actions()
        self.details.setPlainText(
            translate_text(
                "Resolving effective SSH configuration in background…", active_language()
            )
        )

        def do_resolve() -> SSHCommandResult:
            return resolve_ssh_options(alias, allow_match_exec=True)

        def on_success(result: object) -> None:
            self._running = False
            self._update_actions()
            success = getattr(result, "success", False)
            message = _localized_ssh_result_message(
                getattr(result, "message", "") or "SSH resolution failed"
            )
            stderr = getattr(result, "stderr", "")
            if not success:
                self.details.setPlainText(message + ("\n" + stderr if stderr else ""))
                return
            keys = (
                "hostname",
                "user",
                "port",
                "identityfile",
                "identitiesonly",
                "proxyjump",
                "stricthostkeychecking",
                "userknownhostsfile",
                "globalknownhostsfile",
                "connecttimeout",
            )
            language = active_language()
            lines = [
                translate_text("Alias: {alias}", language).format(alias=alias),
                translate_text("Effective values from local `ssh -G`:", language),
            ]
            options = getattr(result, "options", {})
            for key in keys:
                values = options.get(key)
                if not values:
                    continue
                lines.append(f"{key}: " + "; ".join(values))
                if key == "identityfile":
                    for value in values:
                        key_path = Path(value).expanduser()
                        exists = translate_text("Yes" if key_path.is_file() else "No", language)
                        lines.append(
                            translate_text(
                                "  Key file exists: {exists} (contents not read)", language
                            ).format(exists=exists)
                        )
            profile = self._profiles.get(alias)
            if profile and profile.unsupported:
                lines.append(
                    translate_text(
                        "Unexpanded directives in config listing: {directives}", language
                    ).format(directives=", ".join(profile.unsupported))
                )
            if str(options.get("stricthostkeychecking", ("",))[0]).lower() == "no":
                lines.append(
                    translate_text(
                        "WARNING: effective config disables strict host-key checking. Connection test overrides it to yes.",
                        language,
                    )
                )
            self.details.setPlainText("\n".join(lines))

        def on_error(err_str: str) -> None:
            self._running = False
            self._update_actions()
            self.details.setPlainText(
                translate_text("Error resolving SSH config: {error}", active_language()).format(
                    error=err_str
                )
            )

        self._start_operation(do_resolve, on_success, on_error)

    def test_selected(self, checked: bool = False) -> None:
        if self._closed:
            return
        alias = self.alias_input.currentText()
        if not self._config_valid or alias not in self._profiles or self._running:
            return
        answer = QMessageBox.question(
            self,
            translate_text("Test SSH connection", active_language()),
            translate_text(
                "Connect to {alias} now? The test uses BatchMode and strict target host-key checking. It opens a new target connection, disables automatic key updates and secondary IP-key checks, and clears configured port forwards. Configured helpers such as Match exec, ProxyCommand and ProxyJump can have their own effects.",
                active_language(),
            ).format(alias=alias),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._running = True
        self._update_actions()
        self.details.appendPlainText(
            translate_text("\nTesting SSH connection in background…", active_language())
        )

        def do_test() -> SSHCommandResult:
            return test_ssh_connection(alias)

        def on_success(result: object) -> None:
            self._running = False
            self._update_actions()
            message = _localized_ssh_result_message(getattr(result, "message", ""))
            stderr = getattr(result, "stderr", "")
            detail = message
            if stderr.strip():
                detail += "\n\n" + stderr.strip()
            self.details.appendPlainText(detail)
            self.details.ensureCursorVisible()
            announce_accessible_message(self, message)
            notify = (
                QMessageBox.information
                if getattr(result, "success", False)
                else QMessageBox.warning
            )
            notify(self, translate_text("Test SSH connection", active_language()), detail[:1200])

        def on_error(err_str: str) -> None:
            self._running = False
            self._update_actions()
            detail = translate_text("SSH test failed: {error}", active_language()).format(
                error=err_str
            )
            self.details.appendPlainText(detail)
            self.details.ensureCursorVisible()
            announce_accessible_message(self, detail)
            QMessageBox.warning(
                self, translate_text("Test SSH connection", active_language()), detail
            )

        self._start_operation(do_test, on_success, on_error)
