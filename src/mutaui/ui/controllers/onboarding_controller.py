"""Onboarding and release update mixin for MainWindow."""

from __future__ import annotations

import threading
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QVBoxLayout,
    QWidget,
    QWizard,
    QWizardPage,
)
from shiboken6 import isValid

from mutaui import __version__ as APP_VERSION
from mutaui.adapters.mutagen_client import MutagenClient
from mutaui.adapters.settings import ConcurrentSettingsChange, write_settings_if_unchanged
from mutaui.services.update_checker import (
    RELEASES_URL,
    UpdateCheckResult,
    check_for_update,
)
from mutaui.ui.controllers.session_actions_controller import _load_reviewed_session_settings
from mutaui.ui.formatters import get_settings_path, write_settings
from mutaui.ui.localization import (
    set_localized_text,
    set_localized_title,
)
from mutaui.ui.onboarding import (
    CLIDiscovery,
    host_architecture,
    inspect_cli,
    run_isolated_local_sync_test,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.settings_registry import setting_tooltip
from mutaui.ui.widgets.basic import (
    button,
    card,
    label,
    localized_button,
    localized_checkbox,
    localized_label,
    scroll_page,
)
from mutaui.ui.widgets.flow_layout import FlowLayout


def _onboarding_page_layout(page: QWizardPage) -> QVBoxLayout:
    body = QWidget()
    body.setObjectName("scrollbody")
    content = QVBoxLayout(body)
    content.setContentsMargins(0, 0, 4, 0)
    content.setAlignment(Qt.AlignmentFlag.AlignTop)
    frame = QVBoxLayout(page)
    frame.addWidget(scroll_page(body))
    return content


def _update_onboarding_daemon_actions(host: Any) -> None:
    client = getattr(host, "_onboarding_pending_client", None) or getattr(host, "client", None)
    enabled = bool(getattr(client, "binary", None)) and (
        getattr(host, "_onboarding_daemon_pending", None) is None
    )
    for name in ("onboarding_local_test_button", "onboarding_start_daemon_button"):
        action = getattr(host, name, None)
        if action is not None and isValid(action):
            action.setEnabled(enabled)


class _OnboardingWizard(QWizard):
    def __init__(self, parent: QWidget, commit: Callable[[], bool]) -> None:
        super().__init__(parent)
        self._commit = commit

    def done(self, result: int) -> None:
        # QWizard closes before its accepted signal; persist first so a failed save is retryable.
        if result == QWizard.DialogCode.Accepted and not self._commit():
            return
        super().done(result)


class OnboardingMixin:
    onboarding_wizard: QWizard | None = None
    _release_check_result: UpdateCheckResult | None = None
    _onboarding_check_seq: int = 0
    _onboarding_cli_pending: object | None = None
    _onboarding_test_seq: int = 0
    _onboarding_daemon_pending: object | None = None
    _onboarding_start_pending: object | None = None

    def _begin_onboarding_daemon_action(
        self: Any, client: MutagenClient
    ) -> Callable[[], None] | None:
        wizard = self.onboarding_wizard
        if (
            self._onboarding_daemon_pending is not None
            or getattr(self, "_shutdown_pending", False)
            or wizard is None
            or not isValid(wizard)
            or not wizard.isVisible()
        ):
            return None
        token = object()
        self._onboarding_daemon_pending = token
        self._onboarding_test_seq += 1
        sequence = self._onboarding_test_seq
        _update_onboarding_daemon_actions(self)

        def finish() -> None:
            # The operation owns the daemon gate across wizard lifetimes.
            # Only its exact terminal callback may release it.
            if self._onboarding_daemon_pending is not token:
                return
            self._onboarding_daemon_pending = None
            current_wizard = self.onboarding_wizard
            if (
                current_wizard is not None
                and isValid(current_wizard)
                and current_wizard.isVisible()
            ):
                current_client = self._onboarding_pending_client or self.client
                if (
                    wizard is not current_wizard
                    or sequence != self._onboarding_test_seq
                    or client is not current_client
                ):
                    set_localized_text(
                        self.onboarding_test_status,
                        "The local test has not run yet."
                        if current_client.binary
                        else "Select or install the Mutagen CLI before running the local test.",
                    )
                _update_onboarding_daemon_actions(self)

        return finish

    def _onboarding_callback(
        self: Any, callback: Callable[[Any], None], *, sequence_attribute: str
    ) -> Callable[[Any], None]:
        wizard = self.onboarding_wizard
        client = self._onboarding_pending_client or self.client
        sequence = getattr(self, sequence_attribute)

        def deliver(value: Any) -> None:
            if (
                wizard is not self.onboarding_wizard
                or wizard is None
                or not isValid(wizard)
                or not wizard.isVisible()
                or client is not (self._onboarding_pending_client or self.client)
                or sequence != getattr(self, sequence_attribute)
            ):
                return
            callback(value)

        return deliver

    def open_onboarding(self: Any) -> None:
        if self.onboarding_wizard is not None:
            if isValid(self.onboarding_wizard) and self.onboarding_wizard.isVisible():
                self.onboarding_wizard.raise_()
                self.onboarding_wizard.activateWindow()
                return
            if isValid(self.onboarding_wizard):
                self.onboarding_wizard.deleteLater()
            self.onboarding_wizard = None

        wizard = _OnboardingWizard(self, self.complete_onboarding)
        wizard.setWizardStyle(QWizard.WizardStyle.ClassicStyle)
        set_localized_title(wizard, "Welcome to Mutagen Control")
        wizard.setMinimumSize(550, 385)
        available = wizard.screen().availableGeometry()
        wizard.resize(min(670, available.width() - 42), min(465, available.height() - 64))
        for role, text in (
            (QWizard.WizardButton.NextButton, "Next"),
            (QWizard.WizardButton.FinishButton, "Finish"),
        ):
            wizard.setButton(role, button(text, kind="primary"))
        for role, text in (
            (QWizard.WizardButton.BackButton, "Back"),
            (QWizard.WizardButton.NextButton, "Next"),
            (QWizard.WizardButton.FinishButton, "Finish"),
            (QWizard.WizardButton.CancelButton, "Cancel"),
        ):
            wizard.setButtonText(role, translate_text(text, self.ui_language))
        self.onboarding_wizard = wizard
        self._onboarding_pending_client: MutagenClient | None = None
        # A previous wizard may have closed while its daemon action is still running.
        self._onboarding_cli_pending = None
        self._onboarding_check_seq += 1
        self._onboarding_test_seq += 1

        welcome = QWizardPage()
        set_localized_title(welcome, "Welcome", page_title=True)
        welcome_layout = _onboarding_page_layout(welcome)
        welcome_intro, welcome_content = card()
        welcome_content.addWidget(label("Set up Mutagen Control", size=21, bold=True))
        welcome_text = localized_label(
            "Mutagen Control uses the Mutagen CLI already installed on this computer. This guide checks the local CLI only. It does not connect to remote endpoints or create sessions unless you explicitly run the isolated local test."
        )
        welcome_text.setWordWrap(True)
        welcome_content.addWidget(welcome_text)
        welcome_layout.addWidget(welcome_intro)
        updates_card, updates_content = card()
        self.onboarding_update_check = localized_checkbox("Check releases on startup")
        self.onboarding_update_check.setChecked(
            bool(self.conf.get("check_updates_on_startup", False))
        )
        self.onboarding_update_check.setToolTip(
            setting_tooltip("check_updates_on_startup", self.ui_language)
        )
        updates_content.addWidget(self.onboarding_update_check)
        update_consent_note = localized_label(
            "Optional. If enabled, MutaUI checks public GitHub release metadata at startup. No session or device data is sent; no files are downloaded or installed."
        )
        update_consent_note.setWordWrap(True)
        updates_content.addWidget(update_consent_note)
        welcome_layout.addWidget(updates_card)
        welcome_layout.addStretch(1)
        wizard.addPage(welcome)

        cli_page = QWizardPage()
        set_localized_title(cli_page, "Find and check Mutagen", page_title=True)
        cli_page_layout = _onboarding_page_layout(cli_page)
        cli_card, cli_layout = card()
        cli_layout.addWidget(label("Mutagen executable", size=20, bold=True))
        cli_page_layout.addWidget(cli_card)
        self.onboarding_cli_status = localized_label(
            "CLI not checked yet. Version and help checks are read-only and disable daemon autostart."
            if self.client.binary
            else "Mutagen CLI was not found. Select its executable or open the official installation guide."
        )
        self.onboarding_cli_status.setWordWrap(True)
        cli_layout.addWidget(self.onboarding_cli_status)
        cli_actions = FlowLayout()
        choose = localized_button("Choose Mutagen executable…")
        choose.clicked.connect(self.choose_onboarding_cli)
        cli_actions.addWidget(choose)
        self.onboarding_cli_check_button = localized_button("Check detected CLI")
        self.onboarding_cli_check_button.setEnabled(bool(self.client.binary))
        self.onboarding_cli_check_button.clicked.connect(self.check_onboarding_cli)
        cli_actions.addWidget(self.onboarding_cli_check_button)
        install_help = localized_button("Open official Mutagen installation guide")
        install_help.setObjectName("cli.installGuide")
        install_help.clicked.connect(self.open_mutagen_install_guide)
        cli_actions.addWidget(install_help)
        cli_layout.addLayout(cli_actions)
        cli_page_layout.addStretch(1)
        wizard.addPage(cli_page)

        daemon_page = QWizardPage()
        set_localized_title(daemon_page, "Daemon verification", page_title=True)
        daemon_page_layout = _onboarding_page_layout(daemon_page)
        daemon_card, daemon_layout = card()
        daemon_layout.addWidget(label("Local daemon", size=20, bold=True))
        daemon_page_layout.addWidget(daemon_card)
        daemon_note = localized_label(
            "Mutagen manages sessions through a per-user background daemon. Mutagen Control will automatically connect to your daemon when starting."
        )
        daemon_note.setWordWrap(True)
        daemon_layout.addWidget(daemon_note)
        self.onboarding_test_status = localized_label(
            "The local test has not run yet."
            if self.client.binary
            else "Select or install the Mutagen CLI before running the local test."
        )
        if self._onboarding_daemon_pending is not None:
            set_localized_text(
                self.onboarding_test_status,
                "Waiting for the previous onboarding operation to finish…",
                czech="Čeká se na dokončení předchozí operace průvodce…",
            )
        self.onboarding_test_status.setWordWrap(True)
        daemon_layout.addWidget(self.onboarding_test_status)
        self.onboarding_local_test_button = localized_button("Run isolated local-only sync test")
        self.onboarding_local_test_button.clicked.connect(self.run_onboarding_local_test)
        daemon_actions = FlowLayout()
        daemon_actions.addWidget(self.onboarding_local_test_button)
        self.onboarding_start_daemon_button = localized_button("Start Mutagen daemon")
        self.onboarding_start_daemon_button.clicked.connect(self.start_onboarding_daemon)
        daemon_actions.addWidget(self.onboarding_start_daemon_button)
        _update_onboarding_daemon_actions(self)
        daemon_layout.addLayout(daemon_actions)
        self.onboarding_save_error = label("")
        self.onboarding_save_error.setWordWrap(True)
        self.onboarding_save_error.hide()
        daemon_page_layout.addWidget(self.onboarding_save_error)
        daemon_page_layout.addStretch(1)
        wizard.addPage(daemon_page)

        wizard.open()

    def start_onboarding_daemon(self: Any) -> None:
        if self._onboarding_daemon_pending is not None or getattr(self, "demo", False):
            return
        client = self._onboarding_pending_client or self.client
        if not client.binary:
            set_localized_text(
                self.onboarding_test_status,
                "Select or install the Mutagen CLI before starting the daemon.",
            )
            _update_onboarding_daemon_actions(self)
            return
        planner = self.action_planner
        if self.pending_action or planner.has_active_mutations():
            set_localized_text(
                self.onboarding_test_status,
                "Finish the active Mutagen action before starting the daemon.",
                czech="Před spuštěním služby Mutagen dokončete probíhající akci.",
            )
            return
        if client.action_planner is not planner:
            set_localized_text(
                self.onboarding_test_status,
                "The setup action context changed. Review the selected executable again.",
                czech="Kontext akce průvodce se změnil. Znovu zkontrolujte vybraný spustitelný soubor.",
            )
            return

        finish = self._begin_onboarding_daemon_action(client)
        if finish is None:
            return
        token = self._onboarding_daemon_pending
        wizard = self.onboarding_wizard
        sequence = self._onboarding_test_seq
        binary = client.binary
        closed = threading.Event()
        once = threading.Lock()
        connected = False
        language = active_language()
        stale_message = (
            "Výběr v průvodci se změnil. Požadavek na spuštění služby nebyl odeslán."
            if language.startswith("cs")
            else "The setup selection changed. Daemon start was not submitted."
        )
        self._onboarding_start_pending = token
        self.pending_action = True

        def invalidate(_result: int) -> None:
            closed.set()

        def current() -> bool:
            # Worker checks Python-owned state only. The GUI finished signal
            # invalidates unstarted work without accessing a QWidget off-thread.
            return (
                not closed.is_set()
                and self._onboarding_daemon_pending is token
                and self._onboarding_start_pending is token
                and self.pending_action
                and not getattr(self, "_shutdown_pending", False)
                and self.onboarding_wizard is wizard
                and self._onboarding_test_seq == sequence
                and (self._onboarding_pending_client or self.client) is client
                and client.binary == binary
                and self.action_planner is planner
                and client.action_planner is planner
            )

        def start() -> str:
            if not once.acquire(blocking=False):
                raise RuntimeError(stale_message)
            plan = None
            completed = False
            try:
                if not current():
                    raise RuntimeError(stale_message)
                if planner.has_active_mutations():
                    raise RuntimeError(
                        "Jiná akce Mutagenu získala oprávnění. Spuštění služby nebylo odesláno."
                        if language.startswith("cs")
                        else "Another Mutagen action acquired authority. Daemon start was not submitted."
                    )
                plan = client.prepare_daemon_plan("start")
                if not current():
                    raise RuntimeError(stale_message)
                # The explicit Start click is consent for this exact R1 start,
                # not registration, restart or a different executable.
                plan = client.consent_action_plan(plan, consent=True)
                if plan.state != "consented" or not current():
                    raise RuntimeError(stale_message)
                result = client.execute("daemon", "start", operator_consent=True, action_plan=plan)
                completed = True
                return result
            finally:
                if plan is not None and not completed:
                    # Only an unclaimed plan can be cancelled. Native execution
                    # owns its claimed lease and post-check; never retry it here.
                    with suppress(ValueError):
                        planner.cancel(plan.plan_id)

        def finish_start() -> None:
            if self._onboarding_start_pending is not token:
                return
            try:
                if connected and wizard is not None and isValid(wizard):
                    with suppress(RuntimeError, TypeError):
                        wizard.finished.disconnect(invalidate)
                finish()
            finally:
                if self._onboarding_start_pending is token:
                    self._onboarding_start_pending = None
                    self.pending_action = False
                    self._refresh_command_controls()

        try:
            wizard.finished.connect(invalidate)
            connected = True
            self._refresh_command_controls()
            set_localized_text(self.onboarding_test_status, "Starting Mutagen daemon…")
            self.submit(
                start,
                self._onboarding_callback(
                    lambda _out: set_localized_text(
                        self.onboarding_test_status, "Mutagen daemon started successfully."
                    ),
                    sequence_attribute="_onboarding_test_seq",
                ),
                on_error=self._onboarding_callback(
                    lambda err: self.onboarding_test_status.setText(
                        translate_text("Could not start daemon: {message}", active_language()).format(
                            message=err
                        )
                    ),
                    sequence_attribute="_onboarding_test_seq",
                ),
                on_done=finish_start,
            )
        except Exception:
            finish_start()
            raise

    def open_mutagen_install_guide(self: Any) -> None:
        QDesktopServices.openUrl(QUrl("https://mutagen.io/documentation/introduction/installation"))

    def choose_onboarding_cli(self: Any) -> None:
        language = active_language()
        path, _ = QFileDialog.getOpenFileName(
            self,
            translate_text("Select Mutagen executable", language),
            str(Path.home()),
            translate_text("All files (*)", language),
        )
        if not path:
            return
        candidate = MutagenClient(path, action_planner=self.action_planner)
        if not candidate.binary:
            set_localized_text(
                self.onboarding_cli_status, "That file is not an available Mutagen executable."
            )
            return
        self._onboarding_check_seq = getattr(self, "_onboarding_check_seq", 0) + 1
        self._onboarding_test_seq += 1
        self._onboarding_pending_client = candidate
        self._onboarding_cli_pending = None
        check_button = getattr(self, "onboarding_cli_check_button", None)
        if check_button is not None:
            check_button.setEnabled(True)
        if getattr(self, "_onboarding_daemon_pending", None) is not None:
            set_localized_text(
                self.onboarding_test_status,
                "Waiting for the previous onboarding operation to finish…",
                czech="Čeká se na dokončení předchozí operace průvodce…",
            )
        else:
            set_localized_text(self.onboarding_test_status, "The local test has not run yet.")
        _update_onboarding_daemon_actions(self)
        self.onboarding_cli_status.setText(
            f"{translate_text('Selected CLI:', language)} {candidate.binary} "
            f"({translate_text('Unverified', language)}). "
            f"{translate_text('Choose Check detected CLI to read its version and capabilities.', language)}"
        )

    def check_onboarding_cli(self: Any) -> None:
        wizard = self.onboarding_wizard
        if (
            self._onboarding_cli_pending is not None
            or getattr(self, "_shutdown_pending", False)
            or wizard is None
            or not isValid(wizard)
            or not wizard.isVisible()
        ):
            return
        client = self._onboarding_pending_client or self.client
        if not client.binary:
            set_localized_text(
                self.onboarding_cli_status,
                "Mutagen CLI was not found. Select its executable or open the official installation guide.",
            )
            return
        set_localized_text(
            self.onboarding_cli_status, "Checking CLI version and command capabilities…"
        )
        self._onboarding_check_seq = getattr(self, "_onboarding_check_seq", 0) + 1
        seq = self._onboarding_check_seq
        target_binary = client.binary
        token = object()
        self._onboarding_cli_pending = token
        self.onboarding_cli_check_button.setEnabled(False)

        def finish() -> None:
            # An older check must not unlock a new selection or reopened wizard.
            if (
                wizard is not self.onboarding_wizard
                or self._onboarding_cli_pending is not token
            ):
                return
            self._onboarding_cli_pending = None
            if isValid(wizard) and wizard.isVisible():
                current_client = self._onboarding_pending_client or self.client
                self.onboarding_cli_check_button.setEnabled(bool(current_client.binary))

        try:
            self.submit(
                lambda: (seq, target_binary, inspect_cli(client)),
                self._onboarding_callback(
                    self.show_onboarding_cli_result, sequence_attribute="_onboarding_check_seq"
                ),
                on_error=self._onboarding_callback(
                    lambda message: self.show_onboarding_cli_result(
                        (
                            seq,
                            target_binary,
                            CLIDiscovery(
                                binary=target_binary, version="", capabilities=(), error=message
                            ),
                        )
                    ),
                    sequence_attribute="_onboarding_check_seq",
                ),
                on_done=finish,
            )
        except Exception:
            finish()
            raise

    def show_onboarding_cli_result(self: Any, result_payload: Any) -> None:
        if isinstance(result_payload, tuple) and len(result_payload) == 3:
            seq, target_binary, result = result_payload
            current_target = (self._onboarding_pending_client or self.client).binary
            if seq != getattr(self, "_onboarding_check_seq", 0) or target_binary != current_target:
                return  # Discard stale check result for non-matching or superseded selection
        else:
            result = result_payload
        language = active_language()
        capabilities = ", ".join(result.capabilities) or translate_text(
            "No session commands confirmed.", language
        )
        binary_architecture = ", ".join(result.architectures) or translate_text("Unknown", language)
        detail = (
            f"{result.version or result.error}\n"
            f"{translate_text('Path:', language)} "
            f"{result.binary or translate_text('Not found', language)}\n"
            f"{translate_text('Binary architecture', language)}: {binary_architecture}\n"
            f"{translate_text('Host architecture', language)}: {host_architecture()}\n"
            f"{translate_text('Capabilities:', language)} {capabilities}"
        )
        if result.error and result.version:
            detail += f"\n{translate_text('Some help checks failed:', language)} {result.error}"
        self.onboarding_cli_status.setText(detail)

    def run_onboarding_local_test(self: Any) -> None:
        if self._onboarding_daemon_pending is not None:
            return
        client = self._onboarding_pending_client or self.client
        if not client.binary:
            set_localized_text(
                self.onboarding_test_status,
                "Select or install the Mutagen CLI before running the local test.",
            )
            _update_onboarding_daemon_actions(self)
            return
        finish = self._begin_onboarding_daemon_action(client)
        if finish is None:
            return
        set_localized_text(
            self.onboarding_test_status, "Running a disposable local-only sync test…"
        )
        try:
            self.submit(
                lambda: run_isolated_local_sync_test(client),
                self._onboarding_callback(
                    self.onboarding_test_status.setText, sequence_attribute="_onboarding_test_seq"
                ),
                on_error=self._onboarding_callback(
                    lambda message: self.onboarding_test_status.setText(
                        translate_text("Test failed: {message}", active_language()).format(
                            message=message
                        )
                    ),
                    sequence_attribute="_onboarding_test_seq",
                ),
                on_done=finish,
            )
        except Exception:
            finish()
            raise

    def complete_onboarding(self: Any) -> bool:
        candidate = self._onboarding_pending_client
        binary_changed = candidate is not None and candidate.binary != self.client.binary
        if binary_changed and (
            self.pending_action or self.action_planner.has_active_mutations()
        ):
            language = active_language()
            message = (
                "Před změnou spustitelného souboru Mutagenu dokončete probíhající akci. "
                "Rozpracovaná nastavení nebyla uložena."
                if language.startswith("cs")
                else "Finish the active Mutagen action before changing the executable. "
                "Your draft settings have not been saved."
            )
            self.statusBar().showMessage(message, 10000)
            error_label = getattr(self, "onboarding_save_error", None)
            if error_label is not None and isValid(error_label):
                error_label.setText(message)
                error_label.show()
            return False
        update_check = getattr(self, "onboarding_update_check", None)
        try:
            path = get_settings_path()
            staged_conf, revision = _load_reviewed_session_settings(
                path, self.conf, demo=self.demo
            )
            staged_conf["onboarding_completed"] = True
            if update_check is not None:
                staged_conf["check_updates_on_startup"] = update_check.isChecked()
            if candidate is not None:
                staged_conf["binary"] = candidate.binary
            write_settings_if_unchanged(path, staged_conf, expected_sha256=revision)
        except (ConcurrentSettingsChange, OSError) as exc:
            language = active_language()
            if isinstance(exc, ConcurrentSettingsChange):
                message = (
                    "Nastavení se změnilo. Rozpracovaná nastavení nebyla uložena."
                    if language.startswith("cs")
                    else "Settings changed. Your onboarding draft has not been saved."
                )
                retry_message = (
                    "Před dalším uložením načtěte aktuální nastavení znovu."
                    if language.startswith("cs")
                    else "Reload the current settings before saving again."
                )
            else:
                message = translate_text(
                    "Could not save onboarding status: {error}", language
                ).format(error=exc)
                retry_message = translate_text(
                    "Fix the settings location and choose Finish again.", language
                )
            self.statusBar().showMessage(message, 10000)
            error_label = getattr(self, "onboarding_save_error", None)
            if error_label is not None and isValid(error_label):
                error_label.setText(message + "\n" + retry_message)
                error_label.show()
            return False
        error_label = getattr(self, "onboarding_save_error", None)
        if error_label is not None and isValid(error_label):
            error_label.hide()
        # Disk write succeeded: safely commit in-memory changes
        self.conf.clear()
        self.conf.update(staged_conf)
        release_preference = getattr(self, "check_updates_on_startup", None)
        if release_preference is not None and update_check is not None:
            release_preference.setChecked(update_check.isChecked())
        if candidate is not None:
            if binary_changed:
                candidate.action_planner = self.action_planner
                self.client = candidate
            if hasattr(self, "binary_edit"):
                self.binary_edit.setText(self.client.binary)
            if not self.demo and binary_changed:
                # A switch back to the same executable must not reauthorize
                # observations captured before the intervening selection.
                self.snapshot.sessions_stale = True
                # Match Settings' binary-change lifecycle: never wait for the
                # normal/backoff timer to observe a newly accepted executable.
                self._version_cache = ("", 0.0, "")
                self._table_signatures.clear()
                # A pending initial refresh already owns the first read unless
                # an old poll is active and needs generation invalidation.
                if self.pending_poll or not self._initial_refresh_pending:
                    self.refresh(force=True)
        return True

    def check_for_release_update_on_startup(self: Any) -> None:
        if (
            not self.demo
            and self.conf.get("onboarding_completed", False)
            and self.conf.get("check_updates_on_startup", False)
        ):
            self.check_for_release_update(startup=True)

    def save_release_check_preference(self: Any) -> None:
        candidate = {
            **self.conf,
            "check_updates_on_startup": self.check_updates_on_startup.isChecked(),
        }
        try:
            write_settings(candidate)
        except OSError as exc:
            self.report_error(str(exc))
            return
        self.conf.clear()
        self.conf.update(candidate)
        self.add_log("Release-check preference saved")

    def check_for_release_update(self: Any, *, startup: bool = False) -> None:
        if self.demo or self._release_check_running:
            return
        # The manual button is explicit one-time consent, independent of the
        # persisted recurring startup preference.
        if startup and not self.conf.get("check_updates_on_startup", False):
            return
        self._release_check_running = True
        self._refresh_release_check_button()
        if hasattr(self, "update_status_label"):
            self.update_status_label.setText(
                translate_text("Checking for releases…", self.ui_language)
            )
        self.submit(
            lambda: check_for_update(current_version=APP_VERSION, enabled=True),
            self._release_check_succeeded,
            self._release_check_failed,
            self._release_check_finished,
        )

    def _release_check_succeeded(self: Any, result: UpdateCheckResult) -> None:
        self._release_check_result = result
        self._release_check_error = False
        self.refresh_release_check_status()

    def _release_check_failed(self: Any, _message: str) -> None:
        self._release_check_result = None
        self._release_check_error = True
        self.refresh_release_check_status()

    def _refresh_release_check_button(self: Any) -> None:
        check_button = getattr(self, "update_check_button", None)
        if check_button is not None:
            check_button.setEnabled(not self.demo and not self._release_check_running)

    def _release_check_finished(self: Any) -> None:
        self._release_check_running = False
        self._refresh_release_check_button()
        self.refresh_release_check_status()

    def refresh_release_check_status(self: Any) -> None:
        status_label = getattr(self, "update_status_label", None)
        if status_label is None:
            return
        result = self._release_check_result
        if self._release_check_running:
            message = translate_text("Checking for releases…", self.ui_language)
        elif self._release_check_error:
            message = translate_text("Release check failed. See GitHub Releases.", self.ui_language)
        elif result is None or result.latest_version is None:
            message = translate_text("Update status has not been checked.", self.ui_language)
        elif result.available:
            message = translate_text(
                "A newer release is available: v{version}.", self.ui_language
            ).format(version=result.latest_version)
        else:
            message = translate_text(
                "Latest published release: v{version}.", self.ui_language
            ).format(version=result.latest_version)
        status_label.setText(message)
        open_button = getattr(self, "open_release_button", None)
        if open_button is not None:
            open_button.setVisible(bool(result and result.available))

    def open_release_page(self: Any) -> None:
        target_url = (
            self._release_check_result.release_url
            if self._release_check_result and self._release_check_result.release_url
            else RELEASES_URL
        )
        QDesktopServices.openUrl(QUrl(target_url))
