"""Command execution and session action mixin for MainWindow."""

from __future__ import annotations

import sys
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QDialog,
    QInputDialog,
    QMessageBox,
)

from mutaui.adapters.mutagen_client import (
    MutagenClient,
    create_plan_fingerprint,
    session_preflight_fingerprint,
)
from mutaui.adapters.settings import settings_path
from mutaui.services.action_planner import ACTION_SPECS, ActionPlan, ActionPlanner, ActionRequest
from mutaui.services.connection_profiles import load_profile_store
from mutaui.services.session_provenance import ProvenanceStoreError
from mutaui.ui.localization import announce_accessible_message, set_localized_text
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.session_dialog import SessionDialog


@dataclass(frozen=True, slots=True)
class _CommandPreflight:
    create: ActionRequest | None = None
    daemon: ActionRequest | None = None
    registration: ActionRequest | None = None


@dataclass(slots=True)
class _CommandPlanReservation:
    planner: ActionPlanner
    plan_ids: list[str] = field(default_factory=list)
    submitted: bool = False

    def prepare(self, request: ActionRequest) -> ActionPlan:
        plan = self.planner.prepare(request)
        self.plan_ids.append(plan.plan_id)
        return plan

    def cancel(self) -> None:
        pending, self.plan_ids = self.plan_ids, []
        for plan_id in reversed(pending):
            with suppress(ValueError):
                self.planner.cancel(plan_id)


class CommandExecutionMixin:
    """Mixin providing creation, lifecycle commands, and error reporting for sessions/daemon."""

    def _refresh_command_controls(self: Any) -> None:
        for control in self._command_static_buttons:
            control.setEnabled(not self.pending_action)
        for control in self._daemon_registration_buttons:
            control.setEnabled(
                not self.pending_action and not self.demo and sys.platform in {"win32", "darwin"}
            )
        for kind in ("sync", "forward"):
            getattr(self, f"{kind}_empty_create_button").setEnabled(not self.pending_action)
            self.refresh_detail(kind)
        self.update_daemon_action_controls(self.snapshot)

    def _show_command_progress(self: Any, text: str, czech: str) -> None:
        was_hidden = self.command_progress.isHidden()
        set_localized_text(self.command_progress, text, czech=czech)
        self.command_progress.show()
        if was_hidden:
            self._refresh_command_controls()
        announce_accessible_message(self.command_progress, self.command_progress.text())

    def _hide_command_progress(self: Any) -> None:
        self.command_progress.hide()
        self._refresh_command_controls()

    def create_session(self: Any, kind: str, initial_path: str | None = None) -> None:
        if self.pending_action:
            return
        if self.demo:
            QMessageBox.information(
                self,
                translate_text("Demo", active_language()),
                translate_text("Actions are disabled in demo mode.", active_language()),
            )
            return
        if not self.client.binary:
            binary_label = "mutagen.exe" if sys.platform == "win32" else "Mutagen CLI"
            QMessageBox.warning(
                self,
                translate_text("Mutagen not found", active_language()),
                translate_text(f"First, configure {binary_label} in Settings.", active_language()),
            )
            self.set_page(5)
            return
        profile_load = load_profile_store(settings_path().with_name("connection-profiles.json"))
        if not profile_load.valid:
            QMessageBox.warning(
                self,
                translate_text("Connection Profiles Unavailable", active_language()),
                "Local profiles were left unchanged and will not be applied to this session.\n\n"
                + "\n".join(profile_load.warnings),
            )
        dlg = SessionDialog(
            kind,
            self,
            default_profile=self.conf.get("new_sync_profile", "default"),
            ui_mode=self.ui_mode,
            executable=self.client.binary or "mutagen",
            saved_profiles=profile_load.profiles if profile_load.valid else (),
            initial_path=initial_path,
            settings_file=settings_path(),
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.run_command(
                kind,
                "create",
                options=dlg.arguments(),
                backup_choice=dlg.backup_choice,
            )

    def session_action(self: Any, kind: str, action: str) -> None:
        sess = self.selected_session(kind)
        if not sess:
            return
        self.run_command(kind, action, target=sess.get("identifier", ""))

    def daemon_action(self: Any, action: str) -> None:
        self.run_command("daemon", action)

    def run_command(
        self: Any,
        kind: str,
        action: str,
        target: str = "",
        options: list[str] | None = None,
        register_before: bool = False,
        backup_choice: str | None = None,
    ) -> None:
        if self.demo or self.pending_action:
            return
        source_client = self.client
        source_binary = source_client.binary
        source_planner = self.action_planner
        source_options = tuple(options or ())

        def context_current() -> bool:
            return bool(
                self.client is source_client
                and self.client.binary == source_binary
                and self.action_planner is source_planner
                and tuple(options or ()) == source_options
            )

        client = MutagenClient(self.client.binary, action_planner=self.action_planner)
        if (
            (action == "create" and kind in {"sync", "forward"})
            or kind == "daemon"
            or register_before
        ):
            self._prepare_command(
                kind,
                action,
                target=target,
                options=options,
                register_before=register_before,
                backup_choice=backup_choice,
                client=client,
                context_current=context_current,
            )
            return
        self._run_prepared_command(
            kind,
            action,
            target,
            options,
            register_before,
            backup_choice,
            client=client,
            context_current=context_current,
        )

    def _prepare_command(
        self: Any,
        kind: str,
        action: str,
        *,
        target: str,
        options: list[str] | None,
        register_before: bool,
        backup_choice: str | None,
        client: MutagenClient,
        context_current: Callable[[], bool],
    ) -> None:
        if self._shutdown_pending:
            self.report_error(
                translate_text(
                    "Application is closing; action was not submitted.", active_language()
                )
            )
            return
        source_client = self.client
        source_binary = source_client.binary
        source_planner = self.action_planner
        reviewed_options = tuple(options or ())
        expected_argv = (kind, "create", *reviewed_options)
        token = object()
        self._command_preparation_token = token
        self.pending_action = True

        def release() -> None:
            if getattr(self, "_command_preparation_token", None) is token:
                self._command_preparation_token = None
                self.pending_action = False
                self._hide_command_progress()

        def prepare() -> _CommandPreflight:
            create = (
                client.preflight_create_request(
                    kind, list(reviewed_options), backup_choice=backup_choice
                )
                if action == "create" and kind in {"sync", "forward"}
                else None
            )
            daemon = client.preflight_daemon_request(action) if kind == "daemon" else None
            registration = client.preflight_daemon_request("register") if register_before else None
            return _CommandPreflight(create, daemon, registration)

        def prepared(preflight: _CommandPreflight) -> None:
            if getattr(self, "_command_preparation_token", None) is not token:
                return
            release()
            if self.demo or self._shutdown_pending:
                return
            if (
                self.client is not source_client
                or self.client.binary != source_binary
                or self.action_planner is not source_planner
            ):
                self.report_error(
                    translate_text(
                        "Mutagen action context changed during preflight. Review it again.",
                        active_language(),
                    )
                )
                return
            if tuple(options or ()) != reviewed_options or (
                preflight.create is not None and preflight.create.argv != expected_argv
            ):
                self.report_error(
                    translate_text(
                        "Command options changed during preflight. Review them again.",
                        active_language(),
                    )
                )
                return
            try:
                if preflight.create is not None and (
                    create_plan_fingerprint(list(expected_argv))
                    != preflight.create.preflight_fingerprint
                ):
                    raise ValueError(
                        translate_text(
                            "The global Mutagen configuration was modified after preflight preparation; execution aborted.",
                            active_language(),
                        )
                    )
                self._run_prepared_command(
                    kind,
                    action,
                    target=target,
                    options=list(reviewed_options) if options is not None else None,
                    register_before=register_before,
                    backup_choice=backup_choice,
                    client=client,
                    preflight=preflight,
                    context_current=context_current,
                )
            except Exception as exc:
                self.report_error(translate_text(str(exc), active_language()))

        def failed(message: str) -> None:
            if getattr(self, "_command_preparation_token", None) is token:
                release()
                if (
                    not self.demo
                    and not self._shutdown_pending
                    and self.client is source_client
                    and self.client.binary == source_binary
                    and self.action_planner is source_planner
                    and tuple(options or ()) == reviewed_options
                ):
                    self.report_error(translate_text(str(message), active_language()))

        try:
            self._show_command_progress("Preparing action…", "Příprava akce…")
            self.submit(
                prepare,
                prepared,
                failed,
                release,
            )
        except Exception as exc:
            failed(str(exc))

    def _run_prepared_command(
        self: Any,
        kind: str,
        action: str,
        target: str = "",
        options: list[str] | None = None,
        register_before: bool = False,
        backup_choice: str | None = None,
        *,
        client: MutagenClient,
        context_current: Callable[[], bool],
        preflight: _CommandPreflight | None = None,
    ) -> None:
        reservation = _CommandPlanReservation(self.action_planner)
        try:
            self._confirm_prepared_command(
                kind,
                action,
                target,
                options,
                register_before,
                backup_choice,
                client=client,
                preflight=preflight,
                reservation=reservation,
                context_current=context_current,
            )
        except Exception as exc:
            self.report_error(translate_text(str(exc), active_language()))
        finally:
            if not reservation.submitted:
                reservation.cancel()
                if getattr(self, "_command_execution_token", None) is reservation:
                    self._command_execution_token = None
                    self.pending_action = False
                    self._hide_command_progress()

    def _confirm_prepared_command(
        self: Any,
        kind: str,
        action: str,
        target: str = "",
        options: list[str] | None = None,
        register_before: bool = False,
        backup_choice: str | None = None,
        *,
        client: MutagenClient,
        preflight: _CommandPreflight | None,
        reservation: _CommandPlanReservation,
        context_current: Callable[[], bool],
    ) -> None:
        if self.demo or self.pending_action:
            return
        if not context_current():
            self.report_error(
                translate_text(
                    "Mutagen action context changed during preflight. Review it again.",
                    active_language(),
                )
            )
            return
        self._command_execution_token = reservation
        self.pending_action = True
        self._show_command_progress("Reviewing action…", "Kontrola akce…")
        create_plan = None
        daemon_plan = None
        register_plan = None

        def cancel_open_plans() -> None:
            # A combined action can own both a creation and registration lease.
            # Release every unused plan if consent or the earlier step fails;
            # native execution has already closed any plan that actually ran.
            reservation.cancel()

        expected_preflight_fingerprint = ""
        if action == "create" and kind in {"sync", "forward"}:
            try:
                if preflight is None or preflight.create is None:
                    raise ValueError("A current creation preflight request is required.")
                create_plan = reservation.prepare(preflight.create)
            except Exception as exc:
                self.report_error(str(exc))
                return
        if kind == "daemon":
            try:
                if preflight is None or preflight.daemon is None:
                    raise ValueError("A current daemon preflight request is required.")
                daemon_plan = reservation.prepare(preflight.daemon)
            except Exception as exc:
                self.report_error(str(exc))
                return
            language = active_language()
            preview_lines = [
                f"{translate_text(daemon_plan.description, language)} · {daemon_plan.risk}",
                translate_text("Command preview: {command}", language).format(
                    command="mutagen " + " ".join(daemon_plan.argv)
                ),
            ]
            if action == "stop":
                preview_lines.append(
                    translate_text(
                        "Stopping interrupts all sync and forwarding sessions managed by this daemon.",
                        language,
                    )
                )
            answer = QMessageBox.question(
                self,
                translate_text("Review Planned Action", language),
                "\n\n".join(preview_lines),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                cancel_open_plans()
                return
            typed_confirmation = None
            if daemon_plan.requires_typed_confirmation:
                typed_confirmation, accepted = QInputDialog.getText(
                    self,
                    translate_text("Second Confirmation", language),
                    translate_text(
                        "To confirm this destructive action, type {expected}:", language
                    ).format(expected=daemon_plan.typed_confirmation),
                )
                if not accepted:
                    cancel_open_plans()
                    return
            try:
                daemon_plan = client.consent_action_plan(
                    daemon_plan,
                    consent=True,
                    typed_confirmation=typed_confirmation,
                )
            except Exception as exc:
                cancel_open_plans()
                self.report_error(str(exc))
                return
        if create_plan is not None:
            language = active_language()
            preflight_fp = getattr(create_plan, "preflight_fingerprint", None)
            if preflight_fp is not None:
                current_fingerprint = create_plan_fingerprint(list(create_plan.argv))
                if preflight_fp != current_fingerprint:
                    cancel_open_plans()
                    QMessageBox.warning(
                        self,
                        translate_text("Configuration Changed", language),
                        translate_text(
                            "The global Mutagen configuration was modified after preflight preparation; execution aborted.",
                            language,
                        ),
                    )
                    return

            from mutaui.services.sync_configuration import compute_global_config_fingerprint

            cfg_hash, cfg_exists = compute_global_config_fingerprint()
            global_cfg_info = (
                f"{translate_text('Global configuration fingerprint', language)}: {cfg_hash}"
                if cfg_exists
                else translate_text("Global configuration: none", language)
            )

            preview_lines = [
                f"{translate_text(create_plan.description, language)} · {create_plan.risk}",
                translate_text("Command preview: {command}", language).format(
                    command="mutagen " + " ".join(create_plan.argv)
                ),
                global_cfg_info,
            ]

            if kind == "forward" and len(create_plan.argv) >= 3:
                from mutaui.services.forward_configuration import classify_forward_listener

                source_ep = create_plan.argv[-2]
                dest_ep = create_plan.argv[-1]
                classification = classify_forward_listener(source_ep)
                scope_str = (
                    translate_text("Listener scope: Loopback only", language)
                    if classification.is_loopback
                    else f"{translate_text('WARNING: Listener scope', language)}: {translate_text(classification.description, language)}"
                )
                preview_lines.append(f"{scope_str} -> {dest_ep}")

            if create_plan.backup_required:
                preview_lines.append(
                    translate_text("A recoverable destination backup was confirmed.", language)
                )

            preview_lines.append(
                translate_text(
                    "Built-in Mutagen defaults and remote server capabilities are confirmed upon session observation.",
                    language,
                )
            )

            preview = "\n\n".join(preview_lines)
            typed_confirmation = None
            if create_plan.requires_typed_confirmation:
                typed_confirmation, accepted = QInputDialog.getText(
                    self,
                    translate_text("Review Planned Action", language),
                    preview
                    + "\n\n"
                    + translate_text(
                        "To confirm this destructive action, type {expected}:", language
                    ).format(expected=create_plan.typed_confirmation),
                )
                if (
                    not accepted
                    or typed_confirmation.strip() != create_plan.typed_confirmation
                ):
                    cancel_open_plans()
                    return
            else:
                answer = QMessageBox.question(
                    self,
                    translate_text("Review Planned Action", language),
                    preview,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    cancel_open_plans()
                    return
            try:
                create_plan = client.consent_action_plan(
                    create_plan,
                    consent=True,
                    typed_confirmation=typed_confirmation,
                    backup_choice=backup_choice,
                )
            except Exception as exc:
                cancel_open_plans()
                self.report_error(str(exc))
                return
        if kind in {"sync", "forward"} and target and action != "create":
            current_sessions = getattr(self.snapshot, kind, [])
            selected = [
                session
                for session in current_sessions
                if str(session.get("identifier") or "") == target
            ]
            if not selected:
                QMessageBox.information(
                    self,
                    translate_text("Refresh Required", active_language()),
                    translate_text(
                        "The exact session is not in the current snapshot. Refresh before retrying.",
                        active_language(),
                    ),
                )
                return
            expected_preflight_fingerprint = session_preflight_fingerprint(selected)
            action_key = f"{kind}_{action}"
            spec = ACTION_SPECS.get(action_key)
            if spec is None:
                self.report_error("This session action has no registered risk policy.")
                return
            language = active_language()
            effects = {
                "reset": "Mutagen may rescan and reevaluate file changes after clearing history.",
                "terminate": "This ends the session; files at both endpoints remain.",
            }
            effect = effects.get(action)
            preview = "\n".join(
                [
                    f"{translate_text(spec.description, language)} · {spec.risk}",
                    translate_text("Exact session identifier: {identifier}", language).format(
                        identifier=target
                    ),
                    translate_text("Command preview: {command}", language).format(
                        command="mutagen " + " ".join((kind, action, target))
                    ),
                ]
                + ([translate_text(effect, language)] if effect else [])
            )
            answer = QMessageBox.question(
                self,
                translate_text("Review Planned Action", active_language()),
                preview,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        if register_before:
            try:
                if preflight is None or preflight.registration is None:
                    raise ValueError("A current registration preflight request is required.")
                register_plan = reservation.prepare(preflight.registration)
            except Exception as exc:
                cancel_open_plans()
                self.report_error(str(exc))
                return
            language = active_language()
            answer = QMessageBox.question(
                self,
                translate_text("Review Planned Action", language),
                "\n\n".join(
                    (
                        f"{translate_text(register_plan.description, language)} · {register_plan.risk}",
                        translate_text("Command preview: {command}", language).format(
                            command="mutagen " + " ".join(register_plan.argv)
                        ),
                        translate_text(
                            "Registration affects every unpaused Mutagen session for this user.",
                            language,
                        ),
                    )
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                cancel_open_plans()
                return
            try:
                register_plan = client.consent_action_plan(register_plan, consent=True)
            except Exception as exc:
                cancel_open_plans()
                self.report_error(str(exc))
                return
        if self.demo or self._shutdown_pending:
            return
        if not context_current():
            self.report_error(
                translate_text(
                    "Mutagen action context changed during preflight. Review it again.",
                    active_language(),
                )
            )
            return
        if getattr(self, "_command_execution_token", None) is not reservation:
            return
        action_labels = {
            "pause": ("Pausing session…", "Pozastavování relace…"),
            "resume": ("Resuming session…", "Obnovování relace…"),
            "flush": ("Syncing now…", "Spouštění synchronizace…"),
            "reset": ("Resetting history…", "Resetování historie…"),
            "terminate": ("Terminating session…", "Ukončování relace…"),
            "create": ("Creating session…", "Vytváření relace…"),
            "start": ("Starting daemon…", "Spouštění služby…"),
            "stop": ("Stopping daemon…", "Zastavování služby…"),
            "restart": ("Restarting daemon…", "Restartování služby…"),
            "register": ("Registering daemon…", "Registrace služby…"),
            "unregister": ("Unregistering daemon…", "Rušení registrace služby…"),
        }
        lbl = action_labels.get(action, (f"{action.capitalize()}…", f"{action}…"))
        self._show_command_progress(*lbl)
        self.add_log(
            f"Running: mutagen {kind} {action}" + (" (selected session)" if target else "")
        )
        if expected_preflight_fingerprint:
            self.add_log("Action preview approved: mutagen " + " ".join((kind, action, target)))
        if create_plan is not None:
            self.add_log("Action preview approved: mutagen " + " ".join(create_plan.argv))

        def dispatch_current() -> bool:
            return (
                not self.demo
                and not self._shutdown_pending
                and getattr(self, "_command_execution_token", None) is reservation
                and context_current()
            )

        def do() -> str:
            try:
                # A queued worker may start after Settings replaced the approved
                # client. Do not dispatch a new native command in that context.
                if not dispatch_current():
                    raise RuntimeError(
                        "Kontext akce Mutagenu se před spuštěním změnil. Akce nebyla spuštěna; zkontrolujte ji znovu."
                        if active_language() == "cs"
                        else "The Mutagen action context changed before execution. No action was submitted; review it again."
                    )
                if register_plan is not None:
                    client.execute(
                        "daemon",
                        "register",
                        operator_consent=True,
                        action_plan=register_plan,
                    )
                    # Registration has its own verified receipt. If context
                    # changed during it, do not start the remaining action.
                    if not dispatch_current():
                        raise RuntimeError(
                            "Registrace služby byla dokončena. Zbývající akce nebyla spuštěna; zkontrolujte aktuální kontext Mutagenu."
                            if active_language() == "cs"
                            else "Daemon registration completed. The remaining action was not submitted; review the current Mutagen context."
                        )
                return str(
                    client.execute(
                        kind,
                        action,
                        target,
                        options,
                        operator_consent=True,
                        expected_preflight_fingerprint=expected_preflight_fingerprint,
                        action_plan=daemon_plan or create_plan,
                    )
                )
            except Exception:
                cancel_open_plans()
                raise

        def success(output: str) -> None:
            created = getattr(client, "last_created_session", None)
            if created is not None:
                created_kind, created_id, create_arguments = created
                try:
                    self.session_provenance.record(created_id, create_arguments)
                except ProvenanceStoreError as exc:
                    self.add_log(
                        "Created session verified, but replacement provenance was not saved: "
                        + str(exc)
                    )
                else:
                    self.add_log(
                        f"Saved local creation provenance for {created_kind} session {created_id}"
                    )
                    try:
                        cap = self.session_provenance.capacity()
                    except (OSError, ProvenanceStoreError) as exc:
                        self.add_log(f"Could not inspect provenance capacity: {exc}")
                    else:
                        if cap.is_near_limit:
                            self.add_log(
                                f"Notice: provenance store is near capacity ({cap.record_count}/{cap.max_records} records). "
                                "Consider archiving inactive sessions."
                            )
            elif action == "create":
                self.add_log(
                    "Session creation finished, but provenance was not recorded due to unverified ID or endpoints."
                )
            if output:
                self.add_log(output[:1800])
            self.add_log(f"Completed: {kind} {action}")
            if getattr(self, "_command_execution_token", None) is reservation:
                self.statusBar().showMessage(
                    "Akce dokončena" if active_language() == "cs" else "Action completed", 4000
                )

        def error(message: str) -> None:
            self.report_error(message)
            if getattr(self, "_command_execution_token", None) is reservation:
                self.statusBar().showMessage(
                    "Akce selhala" if active_language() == "cs" else "Action failed", 4000
                )

        def done() -> None:
            if getattr(self, "_command_execution_token", None) is reservation:
                self._command_execution_token = None
                self.pending_action = False
                self._hide_command_progress()
            QTimer.singleShot(450, lambda: self.refresh(force=True))

        try:
            self.submit(do, success, error, done)
        except Exception as exc:
            cancel_open_plans()
            if getattr(self, "_command_execution_token", None) is reservation:
                self._command_execution_token = None
                self.pending_action = False
                self._hide_command_progress()
            self.report_error(str(exc))
        else:
            reservation.submitted = True

    def report_error(self: Any, message: str) -> None:
        message = translate_text(message, active_language())
        self.add_log("ERROR: " + message)
        QMessageBox.critical(self, translate_text("Mutagen — Error", active_language()), message)

    def archive_inactive_provenance(
        self: Any,
        active_session_ids: set[str] | list[str] | tuple[str, ...],
        *,
        archive_path: Path | None = None,
    ) -> tuple[int, int]:
        """Archive inactive provenance records to free capacity while retaining active sessions."""
        store = getattr(self, "session_provenance", None)
        if store is None:
            return 0, 0
        try:
            archived, retained = store.archive_inactive_records(
                active_session_ids, archive_path=archive_path
            )
            self.add_log(
                f"Provenance archived: {archived} inactive records removed, {retained} active records retained."
            )
            return archived, retained
        except Exception as exc:
            self.report_error(f"Failed to archive provenance records: {exc}")
            return 0, 0
