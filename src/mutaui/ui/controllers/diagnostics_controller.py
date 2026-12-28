"""Diagnostics and Session Doctor mixin for MainWindow."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import time
from datetime import UTC, datetime
from functools import partial
from html import escape as html_escape
from pathlib import Path
from typing import Any, Literal

from PySide6.QtCore import Qt, qVersion
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QMessageBox,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from mutaui import __version__ as APP_VERSION
from mutaui.adapters.mutagen_client import MutagenClient, Snapshot, human_bytes
from mutaui.adapters.mutagen_snapshot import from_session_dict
from mutaui.adapters.settings import settings_path
from mutaui.services.conflict_inspector import ConflictRecord, conflicts_for_snapshot
from mutaui.services.conflict_resolver import (
    MANUAL_RESOLUTION_ENABLED,
    ConflictResolutionError,
    ManualFlushOutcome,
    apply_manual_resolution,
    ensure_conflict_observer_isolation,
    manual_resolution_fingerprint,
    manual_resolution_winners,
    prepare_manual_resolution,
    temporary_recovery_parent,
)
from mutaui.services.insights import (
    SESSION_LOG_EVENT_LIMIT,
    local_self_check,
    safe_diagnostic_report,
    session_log_report,
)
from mutaui.services.replacement import (
    MutagenReplacementBackend,
    ReplacementReceipt,
    append_replacement_audit,
    load_replacement_metadata,
)
from mutaui.services.replacement_journal import (
    ReplacementRecoveryRecord,
    pending_replacements,
    recover_replacement,
)
from mutaui.services.session_doctor import SessionDoctorContext, diagnose_sessions
from mutaui.services.session_health_observer import observe_session_health
from mutaui.ui.conflict_inspector_dialog import ConflictInspectorDialog
from mutaui.ui.localization import (
    set_localized_accessible_name,
    set_localized_text,
    set_localized_tooltip,
)
from mutaui.ui.preferences import active_language, theme_color, translate_text
from mutaui.ui.replacement_recovery_dialog import ReplacementRecoveryDialog
from mutaui.ui.support_bundle_dialog import SupportBundleDialog
from mutaui.ui.text_export import write_text_export
from mutaui.ui.theme_constants import AMBER, BG, BLUE, BORDER, RED, TEAL, TEXT
from mutaui.ui.troubleshooter_dialog import TroubleshooterDialog
from mutaui.ui.widgets.basic import (
    button,
    card,
    label,
    localized_label,
    set_themed_style,
)
from mutaui.ui.widgets.flow_layout import FlowLayout


class DiagnosticsMixin:
    _doctor_observation_key: tuple[datetime | None, datetime | None] | None = None
    _doctor_previous_issue_count: int | None = None
    _doctor_current_issue_count: int | None = None

    def refresh_replacement_recovery(self: Any, *, review: bool = False) -> None:
        if self.demo:
            set_localized_text(self.replacement_recovery_status, "No interrupted replacements.")
            return
        if getattr(self, "_shutdown_pending", False):
            return
        if getattr(self, "_replacement_recovery_pending", False):
            return
        self._replacement_recovery_pending = True
        root = settings_path().with_name("replacement-journal")

        def loaded(records: tuple[ReplacementRecoveryRecord, ...]) -> None:
            if records:
                set_localized_text(
                    self.replacement_recovery_status,
                    f"Interrupted replacements need review: {len(records)}",
                    czech=f"Přerušená nahrazení vyžadují kontrolu: {len(records)}",
                )
                self.statusBar().showMessage(self.replacement_recovery_status.text(), 15000)
            else:
                set_localized_text(self.replacement_recovery_status, "No interrupted replacements.")
            if review and records:
                dialog = ReplacementRecoveryDialog(records, self)

                def request_recovery(record: ReplacementRecoveryRecord) -> None:
                    if self.pending_action:
                        dialog.show_feedback("Wait for the current command to finish first.")
                    elif self.recover_interrupted_replacement(record):
                        dialog.accept()

                dialog.recover_requested.connect(request_recovery)
                dialog.exec()

        def failed(message: str) -> None:
            set_localized_text(
                self.replacement_recovery_status,
                "Replacement recovery records could not be read. Preserve them for review.",
            )
            self.replacement_recovery_status.setToolTip(f"{root}\n{message}")
            if review:
                self.report_error(f"{self.replacement_recovery_status.text()}\n{root}\n{message}")

        self.submit(
            lambda: pending_replacements(root),
            loaded,
            on_error=failed,
            on_done=lambda: setattr(self, "_replacement_recovery_pending", False),
        )

    def review_interrupted_replacements(self: Any) -> None:
        self.refresh_replacement_recovery(review=True)

    def recover_interrupted_replacement(self: Any, record: ReplacementRecoveryRecord) -> bool:
        if self.demo or self.pending_action or getattr(self, "_shutdown_pending", False):
            return False
        kind = translate_text("Sync" if record.kind == "sync" else "Forward", active_language())
        answer = QMessageBox.question(
            self,
            translate_text("Interrupted replacements", active_language()),
            translate_text(
                "Recover this exact replacement after checking current native state?",
                active_language(),
            )
            + f"\n\n{kind}: {record.session_identifier}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        if getattr(self, "_shutdown_pending", False):
            self.report_error(
                translate_text(
                    "Application is closing; action was not submitted.", active_language()
                )
            )
            return False
        if self.pending_action:
            self.report_error(
                translate_text("Wait for the current command to finish first.", active_language())
            )
            return False
        self.pending_action = True

        def completed(receipt: ReplacementReceipt) -> None:
            if receipt.recovery_uncertain:
                self.report_error(receipt.error)
                return
            identifier = receipt.new_session_identifier or receipt.restored_session_identifier
            if identifier:
                try:
                    metadata = load_replacement_metadata(settings_path())
                    self.conf.update(metadata)
                    self.favorites = {
                        kind: set(metadata["favorites"].get(kind, ()))
                        for kind in ("sync", "forward")
                    }
                except (OSError, ValueError) as exc:
                    self.add_log(
                        translate_text(
                            "Verified native result; committed local metadata could not be reloaded: {error}",
                            active_language(),
                        ).format(error=exc)
                    )
            self.add_log(f"Replacement recovery checked: {record.session_identifier}")
            set_localized_text(
                self.replacement_recovery_status,
                "Replacement recovery completed. Refresh to review remaining records.",
            )

        def finished() -> None:
            self.pending_action = False
            self.refresh(force=True)

        try:
            root = settings_path().with_name("replacement-journal")
            audit_path = settings_path().with_name("session-replacement-audit.jsonl")
            backend = MutagenReplacementBackend(
                MutagenClient(self.client.binary, action_planner=self.client.action_planner),
                record.kind,
            )
            self.submit(
                lambda: recover_replacement(
                    root,
                    record.session_identifier,
                    backend,
                    consent=True,
                    reviewed_record=record,
                    audit=partial(append_replacement_audit, audit_path),
                ),
                completed,
                on_done=finished,
            )
        except Exception as exc:
            self.pending_action = False
            self.report_error(str(exc))
            return False
        return True

    def diagnostics_page(self: Any) -> QScrollArea:
        root = QWidget()
        root.setMaximumWidth(1800)
        root.setObjectName("main")
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        page.setFrameShape(QFrame.Shape.NoFrame)
        page.setWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 3, 0, 0)
        layout.setSpacing(16)

        problems, findings = card()
        findings.addWidget(label("Conflicts, Errors, and Issues", size=17, bold=True))
        self.diag_problem_count = label("Waiting for data…", muted=True)
        self.diag_problem_count.setWordWrap(True)
        findings.addWidget(self.diag_problem_count)

        self.diagnostics_summary_view = QTextBrowser()
        self.diagnostics_summary_view.setOpenExternalLinks(True)
        self.diagnostics_summary_view.setMaximumHeight(420)
        self.diagnostics_summary_view.hide()
        set_localized_accessible_name(self.diagnostics_summary_view, "Diagnostic summary")
        set_themed_style(
            self.diagnostics_summary_view,
            f"background:{BG};color:{TEXT};border:1px solid {BORDER};border-radius:8px;",
        )
        findings.addWidget(self.diagnostics_summary_view)

        investigation = FlowLayout()
        troubleshoot_btn = button("Troubleshoot…", self.open_troubleshooter, kind="primary")
        set_localized_text(troubleshoot_btn, "Troubleshoot…", czech="Řešení potíží…")
        set_localized_tooltip(
            troubleshoot_btn, "Analyze sync failures and guide step-by-step resolution"
        )
        investigation.addWidget(troubleshoot_btn)
        conflicts_btn = button("Conflict Inspector", self.open_conflict_inspector)
        set_localized_text(conflicts_btn, "Conflict Inspector", czech="Přehled konfliktů")
        set_localized_tooltip(conflicts_btn, "Inspect file conflicts between endpoints")
        investigation.addWidget(conflicts_btn)

        copy_findings_btn = button("Copy visible findings", self.copy_visible_findings)
        set_localized_tooltip(
            copy_findings_btn,
            "Copies the visible finding summaries. Session names may be included.",
        )
        investigation.addWidget(copy_findings_btn)

        self.diagnostics_technical_button = button("Show technical details")
        self.diagnostics_technical_button.setCheckable(True)
        set_localized_tooltip(
            self.diagnostics_technical_button,
            "Show diagnostic codes, identifiers, snapshot details, and session health history",
        )
        self.diagnostics_technical_button.toggled.connect(
            self.set_diagnostics_technical_details_visible
        )
        investigation.addWidget(self.diagnostics_technical_button)
        findings.addLayout(investigation)

        self.diagnostics_view = QTextBrowser()
        self.diagnostics_view.setOpenExternalLinks(True)
        self.diagnostics_view.setVisible(False)
        set_localized_accessible_name(self.diagnostics_view, "Technical diagnostic details")
        set_themed_style(
            self.diagnostics_view,
            f"background:{BG};color:{TEXT};border:1px solid {BORDER};border-radius:8px;min-height:420px;",
        )
        findings.addWidget(self.diagnostics_view, 1)

        recovery = QHBoxLayout()
        recovery.setSpacing(10)
        self.replacement_recovery_button = button(
            "Interrupted replacements",
            self.review_interrupted_replacements,
        )
        recovery.addWidget(self.replacement_recovery_button)
        self.replacement_recovery_status = label(
            "No interrupted replacements." if self.demo else "Checking interrupted replacements…",
            muted=True,
        )
        self.replacement_recovery_status.setWordWrap(True)
        recovery.addWidget(self.replacement_recovery_status, 1)
        findings.addLayout(recovery)
        layout.addWidget(problems)

        support, support_layout = card()
        support_layout.addWidget(label("Reports and Support", size=16, bold=True))
        report_actions = FlowLayout()
        copy_btn = button("Copy Safe Summary", self.copy_diagnostics, kind="primary")
        set_localized_tooltip(copy_btn, "Copies the sanitized diagnostic summary to the clipboard")
        report_actions.addWidget(copy_btn)
        support_btn = button("Support tools", self.open_support_bundle)
        set_localized_tooltip(support_btn, "Export reports or run a local check")
        report_actions.addWidget(support_btn)
        support_layout.addLayout(report_actions)
        layout.addWidget(support)

        system, system_layout = card()
        system_layout.addWidget(label("System Status", size=16, bold=True))
        self.diag_summary = localized_label("Waiting for data…")
        self.diag_summary.setWordWrap(True)
        self.diag_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.diag_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        system_layout.addWidget(self.diag_summary)

        hub_row = FlowLayout()
        hub_row.setSpacing(10)
        hub_row.addWidget(label("Related tools:", muted=True, size=11))

        daemon_btn = button("Daemon (Ctrl+5) →", partial(self.set_page, 4))
        set_localized_text(daemon_btn, "Daemon (Ctrl+5) →", czech="Služba Mutagen (Ctrl+5) →")
        set_localized_tooltip(daemon_btn, "Open Mutagen daemon management and registration")
        hub_row.addWidget(daemon_btn)

        history_btn = button("Action History (Ctrl+4) →", partial(self.set_page, 3))
        set_localized_text(
            history_btn, "Action History (Ctrl+4) →", czech="Historie akcí (Ctrl+4) →"
        )
        set_localized_tooltip(history_btn, "View records of commands executed by this application")
        hub_row.addWidget(history_btn)

        monitoring_btn = button("Monitoring (Ctrl+7) →", partial(self.set_page, 6))
        set_localized_text(monitoring_btn, "Monitoring (Ctrl+7) →", czech="Monitorování (Ctrl+7) →")
        set_localized_tooltip(monitoring_btn, "View historical resource usage and process graphs")
        hub_row.addWidget(monitoring_btn)

        system_layout.addLayout(hub_row)
        layout.addWidget(system)
        layout.addStretch(1)
        return page

    def open_conflict_inspector(self: Any) -> None:
        sessions = []
        for raw in self.snapshot.sync:
            if not isinstance(raw, dict) or not isinstance(raw.get("identifier"), str):
                continue
            observed_at = self.snapshot.sync_observed_at
            sessions.append(
                from_session_dict(
                    "sync",
                    raw,
                    measured_at=observed_at or datetime(2000, 1, 1, tzinfo=UTC),
                    stale_reason=(
                        "Native snapshot is stale or has no observation timestamp"
                        if self.snapshot.sessions_stale or observed_at is None
                        else None
                    ),
                )
            )
        ConflictInspectorDialog(
            sessions,
            self,
            audit_path=settings_path().with_name("mutagen-remote-inspection.jsonl"),
            recommendation_path=settings_path().with_name("conflict-recommendations.json"),
            on_manual_resolution=getattr(self, "resolve_manual_conflict", None),
            recovery_path=settings_path().with_name("conflict-recovery")
            if sys.platform in {"linux", "win32"}
            else None,
        ).exec()

    def resolve_manual_conflict(self: Any, record: ConflictRecord) -> bool:
        if not MANUAL_RESOLUTION_ENABLED:
            return False
        session_pause_attempted = False
        resume_note = ""
        try:
            client = MutagenClient(self.client.binary, action_planner=self.client.action_planner)
            observed = client.list_sessions_checked("sync")
            if observed.incomplete:
                raise ConflictResolutionError("The current sync list is incomplete; refresh first.")
            rows = [
                row
                for row in observed.sessions
                if row.get("identifier") == record.session_identifier
            ]
            if len(rows) != 1:
                raise ConflictResolutionError("The exact session is missing or ambiguous.")
            raw = rows[0]
            if raw.get("paused") is True:
                raise ConflictResolutionError(
                    translate_text(
                        "Resume the exact sync session before resolving its conflict.",
                        active_language(),
                    )
                )
            labels = raw.get("labels", {})
            if not isinstance(labels, dict) or "io.mutagen.project" in labels:
                raise ConflictResolutionError(
                    "Project-managed sessions cannot use manual resolution."
                )
            snapshot = from_session_dict("sync", raw, measured_at=datetime.now(UTC))
            matches = [
                item
                for item in conflicts_for_snapshot(snapshot)
                if item.relative_path == record.relative_path
                and item.native_digest == record.native_digest
            ]
            if len(matches) != 1:
                raise ConflictResolutionError("The exact native conflict changed; refresh first.")
            fresh_record = matches[0]
            allowed_winners = manual_resolution_winners(raw)
            if not allowed_winners:
                raise ConflictResolutionError(
                    translate_text(
                        "This conflict has an unknown or unsupported Mutagen sync mode.",
                        active_language(),
                    )
                )
            alpha = snapshot.alpha_or_source
            beta = snapshot.beta_or_destination
            if (
                alpha is None
                or beta is None
                or alpha.kind != "local"
                or beta.kind != "local"
                or not alpha.path
                or not beta.path
            ):
                raise ConflictResolutionError(
                    "Manual resolution supports local/local sessions only."
                )

            fingerprint = manual_resolution_fingerprint(
                fresh_record,
                alpha_root=alpha.path,
                beta_root=beta.path,
                native_digest=fresh_record.native_digest or "",
            )
            if len(allowed_winners) == 1:
                winner: Literal["alpha", "beta"] = allowed_winners[0]
            else:
                winner_text, accepted = QInputDialog.getItem(
                    self,
                    translate_text("Resolve conflict", active_language()),
                    translate_text("Choose the winning copy", active_language()),
                    [side.upper() for side in allowed_winners],
                    0,
                    False,
                )
                if not accepted:
                    return False
                winner = "alpha" if winner_text == "ALPHA" else "beta"
            backup_parent = temporary_recovery_parent(alpha.path, beta.path)
            language = active_language()
            message = "\n".join(
                (
                    f"{translate_text('Session', language)}: {record.session_identifier}",
                    f"{translate_text('Conflict path', language)}: {record.relative_path}",
                    f"{translate_text('Winning copy', language)}: {winner.upper()}",
                    *(
                        [translate_text("In one-way-safe mode, only ALPHA can win.", language)]
                        if allowed_winners == ("alpha",)
                        else []
                    ),
                    translate_text("The other local copy will be replaced.", language),
                    translate_text(
                        "MutaUI pauses this exact session briefly, then resumes it for sync.",
                        language,
                    ),
                    "",
                    translate_text(
                        "Temporary recovery data stays in a system temporary folder until the "
                        "result is verified. Close other Mutagen clients that can change these paths.",
                        language,
                    ),
                )
            )
            if (
                QMessageBox.question(
                    self,
                    translate_text("Review manual resolution", active_language()),
                    message,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                != QMessageBox.StandardButton.Yes
            ):
                return False
            protected_alpha = Path(alpha.path) / fresh_record.relative_path
            protected_beta = Path(beta.path) / fresh_record.relative_path
            selected_alpha_root = Path(alpha.path)
            selected_beta_root = Path(beta.path)

            def ensure_scope(listing: Any) -> None:
                if listing.incomplete:
                    raise ConflictResolutionError(
                        "The current sync list is incomplete; refresh first."
                    )
                snapshots = [
                    from_session_dict("sync", item, measured_at=datetime.now(UTC))
                    for item in listing.sessions
                ]
                selected = next(
                    (
                        item
                        for item in snapshots
                        if item.identity.identifier == record.session_identifier
                    ),
                    None,
                )
                if selected is None or winner not in manual_resolution_winners(
                    selected.native_config
                ):
                    raise ConflictResolutionError(
                        translate_text(
                            "The selected session mode changed or no longer supports this winner.",
                            active_language(),
                        )
                    )
                ensure_conflict_observer_isolation(
                    snapshots,
                    record.session_identifier,
                    protected_alpha,
                    protected_beta,
                    Path(backup_parent),
                    selected_alpha_root,
                    selected_beta_root,
                )

            ensure_scope(client.list_sessions_checked("sync"))
            plan = prepare_manual_resolution(
                client.action_planner,
                fresh_record,
                alpha_root=alpha.path,
                beta_root=beta.path,
                winner=winner,
                backup_parent=backup_parent,
                native_digest=fresh_record.native_digest or "",
                current_fingerprint=fingerprint,
                operator_consent=True,
            )

            def current_digest(identifier: str, path: str) -> str | None:
                listing = client.list_sessions_checked("sync")
                if listing.incomplete:
                    return None
                try:
                    ensure_scope(listing)
                except ConflictResolutionError:
                    return None
                current_rows = [
                    row for row in listing.sessions if row.get("identifier") == identifier
                ]
                if len(current_rows) != 1:
                    return None
                fresh_snapshot = from_session_dict(
                    "sync", current_rows[0], measured_at=datetime.now(UTC)
                )
                matching = [
                    conflict
                    for conflict in conflicts_for_snapshot(fresh_snapshot)
                    if conflict.relative_path == path
                ]
                if len(matching) != 1:
                    return None
                return matching[0].native_digest

            def set_session_paused(
                identifier: str, paused: bool, *, require_change: bool = False
            ) -> bool:
                nonlocal session_pause_attempted
                try:
                    listing = client.list_sessions_checked("sync")
                    ensure_scope(listing)
                    current_rows = [
                        row
                        for row in listing.sessions
                        if row.get("identifier") == identifier
                    ]
                    if len(current_rows) != 1:
                        return False
                    current_paused = current_rows[0].get("paused", False) is True
                    if current_paused == paused:
                        if require_change:
                            return False
                        if not paused:
                            session_pause_attempted = False
                        return True
                    if paused:
                        session_pause_attempted = True
                    client.execute(
                        "sync",
                        "pause" if paused else "resume",
                        identifier,
                        operator_consent=True,
                    )
                    updated = client.list_sessions_checked("sync")
                    ensure_scope(updated)
                    updated_rows = [
                        row
                        for row in updated.sessions
                        if row.get("identifier") == identifier
                    ]
                    if len(updated_rows) != 1:
                        return False
                    verified = updated_rows[0].get("paused", False) is True
                    if verified == paused:
                        session_pause_attempted = paused
                        return True
                    return False
                except Exception:
                    return False

            def pause_for_operation(identifier: str) -> bool:
                return set_session_paused(identifier, True, require_change=True)

            def flush_and_verify(identifier: str) -> ManualFlushOutcome:
                if not set_session_paused(identifier, False):
                    return ManualFlushOutcome(False, False)
                flush_client = MutagenClient(client.binary)
                flush_client.execute("sync", "flush", identifier, operator_consent=True)
                listing = flush_client.list_sessions_checked("sync")
                if listing.incomplete:
                    return ManualFlushOutcome(True, False)
                try:
                    ensure_scope(listing)
                except ConflictResolutionError:
                    return ManualFlushOutcome(True, False)
                current_rows = [
                    row for row in listing.sessions if row.get("identifier") == identifier
                ]
                if len(current_rows) != 1:
                    return ManualFlushOutcome(True, False)
                current = current_rows[0]
                endpoints = (current.get("alpha"), current.get("beta"))
                excluded = current.get("excludedConflicts", 0)
                if (
                    current.get("status") != "watching"
                    or current.get("paused", False) is not False
                    or current.get("lastError")
                    or type(excluded) is not int
                    or excluded != 0
                    or any(
                        not isinstance(endpoint, dict) or endpoint.get("connected") is not True
                        for endpoint in endpoints
                    )
                ):
                    return ManualFlushOutcome(True, False)
                conflicts = current.get("conflicts", [])
                return ManualFlushOutcome(
                    True,
                    isinstance(conflicts, list)
                    and all(
                        isinstance(conflict, dict)
                        and isinstance(conflict.get("root"), str)
                        and conflict["root"] != record.relative_path
                        for conflict in conflicts
                    ),
                )

            try:
                receipt = apply_manual_resolution(
                    plan,
                    consent=True,
                    typed_confirmation=plan.typed_confirmation,
                    current_native_digest=current_digest,
                    pause_session=pause_for_operation,
                    pause_for_restore=partial(set_session_paused, paused=True),
                    flush_and_verify=flush_and_verify,
                )
            finally:
                if session_pause_attempted and not set_session_paused(
                    record.session_identifier, False
                ):
                    resume_note = translate_text(
                        "The sync session may still be paused; check its status in MutaUI.",
                        active_language(),
                    )
            if receipt.verified:
                cleanup_note = ""
                if receipt.backup_directory is not None:
                    transaction = receipt.backup_directory
                    try:
                        if transaction.exists():
                            expected_parent = Path(backup_parent).resolve(strict=True)
                            if (
                                transaction.parent.resolve(strict=True) != expected_parent
                                or not transaction.name.startswith("mutaui-conflict-")
                                or transaction.is_symlink()
                            ):
                                raise OSError("temporary recovery path changed")
                            for item in transaction.iterdir():
                                if not item.is_symlink() and item.is_file():
                                    item.chmod(0o600)
                            shutil.rmtree(transaction)
                    except (OSError, RuntimeError):
                        cleanup_label = translate_text(
                            "Temporary recovery data remains at:", active_language()
                        )
                        cleanup_note = f"\n\n{cleanup_label} {transaction}"
                QMessageBox.information(
                    self,
                    translate_text("Conflict resolved", active_language()),
                    f"{receipt.message}{cleanup_note}"
                    + (f"\n\n{resume_note}" if resume_note else ""),
                )
                if hasattr(self, "refresh"):
                    self.refresh()
                return True
            QMessageBox.warning(
                self,
                translate_text("Conflict resolution incomplete", active_language()),
                f"{receipt.message}\n\n{self._manual_resolution_recovery_message(receipt)}"
                + (f"\n\n{resume_note}" if resume_note else ""),
            )
            return False
        except Exception as exc:
            QMessageBox.warning(
                self,
                translate_text("Conflict resolution refused", active_language()),
                f"{translate_text(str(exc), active_language())}\n\n{resume_note}"
                if resume_note
                else translate_text(str(exc), active_language()),
            )
            return False

    def _manual_resolution_recovery_message(receipt: Any) -> str:
        language = active_language()
        if receipt.backup_directory is None:
            return translate_text(
                "No temporary recovery data was created; original files were not changed.",
                language,
            )
        return "\n".join(
            (
                f"{translate_text('Temporary recovery folder (files may be incomplete):', language)} "
                f"{receipt.backup_directory}",
                translate_text(
                    "Keep the affected sync paused. Compare current files with alpha.backup and "
                    "beta.backup before restoring; choose which version to keep.",
                    language,
                ),
            )
        )

    def open_troubleshooter(self: Any, session_id: str | None = None) -> None:
        sessions = []
        observed_sessions: tuple[
            tuple[Literal["sync", "forward"], list[dict[str, Any]], datetime | None], ...
        ] = (
            ("sync", self.snapshot.sync, self.snapshot.sync_observed_at),
            ("forward", self.snapshot.forward, self.snapshot.forward_observed_at),
        )
        for kind, rows, observed_at in observed_sessions:
            for raw in rows:
                if not isinstance(raw, dict) or not isinstance(raw.get("identifier"), str):
                    continue
                sessions.append(
                    from_session_dict(
                        kind,
                        raw,
                        measured_at=observed_at or datetime(2000, 1, 1, tzinfo=UTC),
                        stale_reason=(
                            "Native snapshot is stale or has no observation timestamp"
                            if self.snapshot.sessions_stale or observed_at is None
                            else None
                        ),
                    )
                )
        report = diagnose_sessions(
            SessionDoctorContext(
                cli_available=bool(self.snapshot.binary),
                daemon_running=self.snapshot.daemon,
                sync_observed_at=self.snapshot.sync_observed_at,
                forward_observed_at=self.snapshot.forward_observed_at,
                sessions=tuple(sessions),
                version=self.snapshot.version or None,
                snapshot_error=self.snapshot.error,
                sessions_stale=self.snapshot.sessions_stale,
                cpu_percent=self.snapshot.cpu,
                resource_observed_at=self.snapshot.resource_observed_at,
            )
        )

        def refresh_diagnosis() -> bool:
            if getattr(self, "pending_action", False):
                return False
            # An explicit refresh must not be dropped by background polling backoff.
            # An already-running poll will update the same dialog on completion.
            if not getattr(self, "pending_poll", False):
                self.refresh(force=True)
            return True

        dialog = TroubleshooterDialog(
            sessions=sessions,
            report=report,
            selected_identifier=session_id,
            on_refresh=refresh_diagnosis if hasattr(self, "refresh") else None,
            on_open_settings=self.edit_session if hasattr(self, "edit_session") else None,
            parent=self,
        )
        self._active_troubleshooter = dialog
        try:
            dialog.exec()
        finally:
            self._active_troubleshooter = None

    def set_diagnostics_technical_details_visible(self: Any, visible: bool) -> None:
        self.diagnostics_view.setVisible(visible)
        set_localized_text(
            self.diagnostics_technical_button,
            "Hide technical details" if visible else "Show technical details",
        )

    def update_diagnostics(self: Any, snap: Snapshot, *, render: bool = True) -> bool:
        sessions = []
        observed_sessions: tuple[
            tuple[Literal["sync", "forward"], list[dict[str, Any]], datetime | None], ...
        ] = (
            ("sync", snap.sync, snap.sync_observed_at),
            ("forward", snap.forward, snap.forward_observed_at),
        )
        for kind, rows, observed_at in observed_sessions:
            for raw in rows:
                if not isinstance(raw, dict) or not isinstance(raw.get("identifier"), str):
                    continue
                sessions.append(
                    from_session_dict(
                        kind,
                        raw,
                        measured_at=observed_at or datetime(2000, 1, 1, tzinfo=UTC),
                        stale_reason=(
                            "Native snapshot is stale or has no observation timestamp"
                            if snap.sessions_stale or observed_at is None
                            else None
                        ),
                    )
                )
        report = diagnose_sessions(
            SessionDoctorContext(
                cli_available=bool(snap.binary),
                daemon_running=snap.daemon,
                sync_observed_at=snap.sync_observed_at,
                forward_observed_at=snap.forward_observed_at,
                sessions=tuple(sessions),
                version=snap.version or None,
                snapshot_error=snap.error,
                sessions_stale=snap.sessions_stale,
                cpu_percent=snap.cpu,
                resource_observed_at=snap.resource_observed_at,
            )
        )
        self._safe_problem_codes = tuple(
            sorted({issue.code for issue in report.issues if isinstance(issue.code, str)})
        )
        failed_sessions = {
            issue.session_identifier
            for issue in report.issues
            if issue.session_identifier
            and issue.severity == "error"
            and issue.certainty == "confirmed"
        }
        uncertain_sessions = {
            issue.session_identifier
            for issue in report.issues
            if issue.session_identifier
            and issue.severity == "error"
            and issue.certainty != "confirmed"
        }
        health_now = time.monotonic()
        health_results = observe_session_health(
            self.health_tracker,
            sessions,
            failed_sessions=failed_sessions,
            sync_observed_at=snap.sync_observed_at,
            forward_observed_at=snap.forward_observed_at,
            command_durations=snap.command_durations,
            now=health_now,
            prune_missing=report.authoritative,
            uncertain_sessions=uncertain_sessions,
        )
        snapshot_time_key = (snap.sync_observed_at, snap.forward_observed_at)
        if report.authoritative and snapshot_time_key != self._doctor_observation_key:
            if self._doctor_observation_key is not None:
                self._doctor_previous_issue_count = self._doctor_current_issue_count
            self._doctor_observation_key = snapshot_time_key
            self._doctor_current_issue_count = report.issue_count
        language = active_language()
        auto_safe_notes: list[str] = []
        if self.health_tracker.policy.mode == "auto_safe":
            eligible = [
                health.session_identifier
                for health in health_results
                if health.session_identifier in failed_sessions
                and self.health_tracker.recovery_gate(
                    health.session_identifier,
                    action="refresh_status",
                    now=health_now,
                    preconditions_stable=report.authoritative,
                ).allowed
            ]
            if eligible:
                if getattr(self, "pending_poll", False):
                    auto_safe_notes.append(
                        "  "
                        + translate_text(
                            "[AUTO-SAFE] Status refresh coalesced with active poll for {count} session(s)",
                            language,
                        ).format(count=len(eligible))
                    )
                elif getattr(self, "pending_action", False):
                    auto_safe_notes.append(
                        "  "
                        + translate_text(
                            "[AUTO-SAFE] Status refresh deferred: user action pending for {count} session(s)",
                            language,
                        ).format(count=len(eligible))
                    )
                else:
                    self._pending_autosafe_sessions = tuple(
                        self.health_tracker.begin_recovery_attempt(
                            identifier,
                            action="refresh_status",
                            now=health_now,
                        )
                        for identifier in eligible
                    )
                    auto_safe_notes.append(
                        "  "
                        + translate_text(
                            "[AUTO-SAFE] Scoped status refresh requested for {count} session(s)",
                            language,
                        ).format(count=len(eligible))
                    )
                    self.refresh(force=True)
        if (
            hasattr(self, "_active_troubleshooter")
            and self._active_troubleshooter is not None
            and getattr(self._active_troubleshooter, "isVisible", lambda: False)()
        ):
            self._active_troubleshooter.update_diagnosis(sessions, report)
        # Health, support findings, trend, automatic refresh admission and an
        # open Troubleshooter belong to every observation. Hidden text-browser
        # rendering does not. Opening Diagnostics renders the current snapshot.
        if not render:
            return report.authoritative

        if self.demo:
            demo_count = str(snap.processes) if snap.processes is not None else "—"
            demo_cpu = f"{snap.cpu:.1f} %" if snap.cpu is not None else "—"
            demo_ram = human_bytes(snap.memory) if snap.memory is not None else "—"
            summary = (
                "Demo values are simulated; no daemon is connected.\n"
                f"Mutagen: {snap.binary or 'not found'} (simulated)\n"
                f"Version: {snap.version or 'unknown'} (simulated)\n"
                "Daemon: not connected\n"
                f"Mutagen processes: {demo_count} (simulated) | CPU: {demo_cpu} | "
                f"RAM: {demo_ram}\n"
                f"Sync sessions: {len(snap.sync)} | Forwarding: {len(snap.forward)} (simulated)\n"
                "Daemon autostart: simulated"
            )
            czech_summary = (
                "Hodnoty dema jsou simulované; démon není připojen.\n"
                f"Mutagen: {snap.binary or 'nenalezen'} (simulované)\n"
                f"Verze: {snap.version or 'neznámá'} (simulovaná)\n"
                "Démon: není připojen\n"
                f"Procesy Mutagenu: {demo_count} (simulované) | CPU: {demo_cpu} | "
                f"RAM: {demo_ram}\n"
                f"Synchronizace: {len(snap.sync)} | Přesměrování: {len(snap.forward)} "
                "(simulované)\nAutomatické spuštění démona: simulované"
            )
        else:
            observed = snap.resource_observed_at is not None
            process_count = str(snap.processes) if observed and snap.processes is not None else "—"
            cpu = f"{snap.cpu:.1f} %" if observed and snap.cpu is not None else "—"
            ram = human_bytes(snap.memory) if observed and snap.memory is not None else "—"
            summary = (
                f"Mutagen: {snap.binary or 'not found'}\nVersion: {snap.version or 'unknown'}\n"
                f"Daemon: {'online' if snap.daemon else 'offline'}\n"
                f"Mutagen processes: {process_count} | CPU: {cpu} | RAM: {ram}\n"
                f"Sync sessions: {len(snap.sync)} | Forwarding: {len(snap.forward)}\n"
                f"Daemon autostart: {snap.registration}"
            )
            czech_summary = None
        if snap.error:
            summary += "\nCLI error: " + snap.error
            if self.demo:
                czech_summary = (czech_summary or "") + "\nChyba CLI: " + snap.error
        set_localized_text(self.diag_summary, summary, czech=czech_summary)
        health_mode = {
            "monitor_only": "Monitor only",
            "assisted": "Assisted — manual recommendations",
            "auto_safe": "Auto-safe — status checks only",
        }.get(self.health_tracker.policy.mode, self.health_tracker.policy.mode)
        notes = [
            f"{translate_text('Complete current snapshot', language)}: "
            + translate_text(
                "yes" if report.authoritative else "NO — refresh required", language
            ),
            f"{translate_text('Sessions assessed', language)}: {report.session_count}; "
            f"{translate_text('findings', language)}: {report.issue_count}",
            f"{translate_text('Health mode', language)}: {translate_text(health_mode, language)}",
        ]
        trend_label = translate_text("Trend", language)
        if not report.authoritative:
            notes.append(
                f"{trend_label}: "
                + translate_text("unavailable; snapshot is stale or incomplete", language)
            )
        elif self._doctor_previous_issue_count is None:
            notes.append(
                f"{trend_label}: "
                + translate_text("baseline; next complete snapshot enables comparison", language)
            )
        else:
            previous = self._doctor_previous_issue_count
            trend = (
                "unchanged"
                if report.issue_count == previous
                else "increased"
                if report.issue_count > previous
                else "decreased"
            )
            notes.append(
                f"{trend_label}: {translate_text(trend, language)} "
                f"({previous} → {report.issue_count})"
            )
        severity_counts: dict[str, int] = {}
        for issue in report.issues:
            severity_counts[issue.severity] = severity_counts.get(issue.severity, 0) + 1
        severity_labels = (
            {
                "critical": "kritické",
                "error": "chyby",
                "warning": "upozornění",
                "info": "informace",
            }
            if language == "cs"
            else {
                "critical": "critical",
                "error": "errors",
                "warning": "warnings",
                "info": "information",
            }
        )
        severity_summary = ", ".join(
            f"{severity_labels.get(severity, severity)}: {count}"
            for severity, count in severity_counts.items()
        ) or translate_text("none", language)
        notes.append(f"{translate_text('Severity summary', language)}: {severity_summary}")
        theme = self.diagnostics_view.window().property("mutauiResolvedTheme") or "dark"
        link_color = theme_color(BLUE, theme)
        findings: list[str] = []
        summary_findings: list[str] = []
        health_notes: list[str] = []
        affected: dict[str, int] = {}
        ambiguous_name = object()
        session_names: dict[str, object] = {}
        for rows in (snap.sync, snap.forward):
            for raw in rows:
                if not isinstance(raw, dict):
                    continue
                identifier = raw.get("identifier")
                if not isinstance(identifier, str):
                    continue
                if identifier in session_names:
                    session_names[identifier] = ambiguous_name
                else:
                    session_names[identifier] = raw.get("name")
        for issue in report.issues:
            name = issue.session_identifier or "Mutagen / global"
            affected[name] = affected.get(name, 0) + 1
            stamp = (
                issue.observed_at.isoformat(timespec="seconds") if issue.observed_at else "unknown"
            )
            is_czech = language == "cs"
            severity_label = {
                "critical": "Kritické" if is_czech else "Critical",
                "error": "Chyba" if is_czech else "Error",
                "warning": "Upozornění" if is_czech else "Warning",
                "info": "Informace" if is_czech else "Information",
            }.get(issue.severity, issue.severity)
            certainty_label = {
                "confirmed": "Potvrzeno" if is_czech else "Confirmed",
                "suspected": "Podezření" if is_czech else "Suspected",
            }.get(issue.certainty, issue.certainty)
            finding_heading = " · ".join(
                html_escape(translate_text(label, language))
                for label in (severity_label, certainty_label)
            )
            explanation = html_escape(translate_text(issue.explanation, language))
            observed = translate_text("Observed {time}", language).format(time=stamp)
            finding_lines = [
                f"<b>{finding_heading}</b>",
            ]
            summary_lines = [f"<b>{finding_heading}</b>"]
            if issue.session_identifier:
                matching_name = session_names.get(issue.session_identifier)
                session_label = "Relace" if is_czech else "Session"
                if (
                    matching_name is not ambiguous_name
                    and isinstance(matching_name, str)
                    and matching_name.strip()
                ):
                    session_name = matching_name.strip()
                    finding_lines.append(
                        f"<b>{html_escape(session_label)}: {html_escape(session_name)}</b>"
                    )
                else:
                    session_name = (
                        "Název relace není dostupný" if is_czech else "Session name unavailable"
                    )
                    finding_lines.append(f"<b>{html_escape(session_name)}</b>")
                summary_lines.append(
                    f"<b>{html_escape(session_label)}: {html_escape(session_name)}</b>"
                )
            else:
                summary_lines.append(
                    f"<b>{'Mutagen / globální' if is_czech else 'Mutagen / global'}</b>"
                )
            finding_lines.extend((explanation, f"<small>{html_escape(observed)}</small>"))
            summary_lines.append(explanation)
            summary_findings.append(f"<p>{'<br>'.join(summary_lines)}</p>")
            details_label = "Technické podrobnosti" if is_czech else "Technical details"
            code_label = "Diagnostický kód" if is_czech else "Diagnostic code"
            identifier_label = "Identifikátor relace" if is_czech else "Session identifier"
            context_label = "Kontext" if is_czech else "Context"
            details = [
                f"{html_escape(code_label)}: {html_escape(issue.code)}",
            ]
            if issue.session_identifier:
                details.append(
                    f"{html_escape(identifier_label)}: {html_escape(issue.session_identifier)}"
                )
            else:
                global_context = (
                    "Globální (bez ID relace)" if is_czech else "Global (no session identifier)"
                )
                details.append(f"{html_escape(context_label)}: {html_escape(global_context)}")
            if issue.technical_detail:
                details.append(html_escape(issue.technical_detail[:500]).replace("\n", "<br>"))
            finding_lines.append(
                f"<small><b>{html_escape(details_label)}</b><br>{'<br>'.join(details)}</small>"
            )
            findings.append(f"<p>{'<br>'.join(finding_lines)}</p>")
            if issue.suggested_actions:
                actions = "".join(
                    f"<li>{html_escape(translate_text(action, language))}</li>"
                    for action in issue.suggested_actions
                )
                heading = html_escape(translate_text("Suggested next steps", language))
                action_list = f"<p><b>{heading}</b></p><ul>{actions}</ul>"
                findings.append(action_list)
                summary_findings.append(action_list)
            if issue.article_url:
                safe_url = html_escape(issue.article_url, quote=True)
                help_text = html_escape(translate_text("Mutagen documentation", language))
                help_link = (
                    f'<p><a href="{safe_url}" style="color:{link_color};">{help_text}</a></p>'
                )
                findings.append(help_link)
                summary_findings.append(help_link)
        for health in health_results:
            if health.last_success_at is None:
                success_age = translate_text("unknown", language)
            else:
                elapsed = max(0.0, health_now - health.last_success_at)
                success_age = f"{elapsed:.0f} s" if language == "cs" else f"{elapsed:.0f}s"
            if health.last_command_duration_seconds is None:
                duration = translate_text("unknown", language)
            elif language == "cs":
                duration = f"{health.last_command_duration_seconds:.2f}".replace(".", ",") + " s"
            else:
                duration = f"{health.last_command_duration_seconds:.2f}s"
            health_notes.append(
                translate_text(
                    "[HEALTH] {identifier}: {state}; confirmed error streak={streak}; "
                    "reconnects={reconnects}; last healthy observation age={success_age}; "
                    "latest list command={duration}",
                    language,
                ).format(
                    identifier=health.session_identifier,
                    state=health.state,
                    streak=health.error_streak,
                    reconnects=health.reconnect_count,
                    success_age=success_age,
                    duration=duration,
                )
            )
            if health.incident_id:
                health_notes.append(
                    "  "
                    + translate_text("Incident: {identifier}", language).format(
                        identifier=health.incident_id
                    )
                )
            for transition in health.transitions[-5:]:
                previous_state = (
                    translate_text("initial", language)
                    if transition.from_state is None
                    else transition.from_state
                )
                health_notes.append(
                    "  "
                    + translate_text(
                        "Transition: {from_state} → {to_state} ({observed_at})", language
                    ).format(
                        from_state=previous_state,
                        to_state=transition.to_state,
                        observed_at=transition.observed_at.isoformat(timespec="seconds"),
                    )
                )
            if health.environment_event:
                environment_events = {
                    "sleep": "Device sleep",
                    "wake": "Device wake",
                    "network_change": "Network change",
                }
                environment_event = translate_text(
                    environment_events.get(health.environment_event, health.environment_event),
                    language,
                )
                health_notes.append(
                    "  "
                    + translate_text("Environment grace: {event}", language).format(
                        event=environment_event
                    )
                )
            if health.recommend_manual_action:
                health_notes.append(
                    "  "
                    + translate_text(
                        "Assisted recommendation is ready; no recovery action was executed.",
                        language,
                    )
                )
        health_notes.extend(auto_safe_notes)
        notes.append(
            f"{translate_text('Per-session finding counts', language)}: "
            + (", ".join(f"{name}={count}" for name, count in affected.items())
               or translate_text("none", language))
        )
        snapshot_heading = html_escape(translate_text("Snapshot details", language))
        sections = [*findings, f"<h4>{snapshot_heading}</h4>", "<br>".join(map(html_escape, notes))]
        if health_notes:
            health_heading = html_escape(translate_text("Session health", language))
            sections.extend(
                (f"<h4>{health_heading}</h4>", "<br>".join(map(html_escape, health_notes)))
            )
        summary_html = "".join(summary_findings)
        if not summary_html and not report.authoritative:
            summary_html = (
                "<p><b>Snapshot unknown or stale.</b> Refresh for current findings.</p>"
                if language != "cs"
                else "<p><b>Stav snímku není známý nebo je zastaralý.</b> Obnovte aktuální stav.</p>"
            )
        summary_minimum = min(420, 230 + len(summary_findings) * 28) if summary_findings else 70
        self.diagnostics_summary_view.setMinimumHeight(summary_minimum)
        self.diagnostics_summary_view.setMaximumHeight(420 if summary_findings else 70)
        self.diagnostics_summary_view.setHtml(summary_html)
        self.diagnostics_summary_view.setVisible(bool(summary_html))
        scroll = self.diagnostics_view.verticalScrollBar()
        scroll_position = scroll.value()
        self.diagnostics_view.setHtml("".join(sections))
        scroll.setValue(scroll_position)
        if hasattr(self, "diag_problem_count"):
            if report.issue_count:
                session_ids = {
                    issue.session_identifier for issue in report.issues if issue.session_identifier
                }
                session_count = len(session_ids)
                global_count = sum(1 for issue in report.issues if not issue.session_identifier)
                finding_word = "finding" if report.issue_count == 1 else "findings"
                session_word = "session" if session_count == 1 else "sessions"
                global_word = "finding" if global_count == 1 else "findings"
                text = f"⚠  {report.issue_count} {finding_word}"
                if session_count:
                    text += f" · {session_count} affected {session_word}"
                if global_count:
                    text += f" · {global_count} global {global_word}"
                czech = f"⚠  Nálezy: {report.issue_count}"
                if session_count:
                    czech += f" · Dotčené relace: {session_count}"
                if global_count:
                    czech += f" · Globální nálezy: {global_count}"
                severities = {issue.severity for issue in report.issues}
                if severities == {"info"}:
                    text = (
                        f"ℹ  Informational notes: {report.issue_count}"
                        " · No errors or warnings in this snapshot"
                    )
                    czech = (
                        f"ℹ  Informace: {report.issue_count}"
                        " · V tomto snímku nejsou chyby ani varování"
                    )
                    color = BLUE
                elif severities.intersection({"error", "critical"}):
                    color = RED
                else:
                    color = AMBER
                if not report.authoritative:
                    text += " · Snapshot incomplete or stale"
                    czech += " · Snímek je neúplný nebo zastaralý"
                    color = AMBER if color == BLUE else color
                set_localized_text(self.diag_problem_count, text, czech=czech)
                set_themed_style(self.diag_problem_count, f"color:{color};font-size:11px;")
            elif not report.authoritative:
                set_localized_text(self.diag_problem_count, "?  snapshot unknown or stale")
                set_themed_style(self.diag_problem_count, f"color:{AMBER};font-size:11px;")
            else:
                set_localized_text(self.diag_problem_count, "✓  no findings in recent snapshot")
                set_themed_style(self.diag_problem_count, f"color:{TEAL};font-size:11px;")
        return report.authoritative

    def export_safe_report(self: Any) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            translate_text("Safe Diagnostics Report", active_language()),
            "mutagen-safe-report.json",
            translate_text("JSON (*.json)", active_language()),
        )
        if not path:
            return
        try:
            events = self.history.events(limit=501)
            snap, demo, received_age, now = DiagnosticsMixin._safe_diagnostic_source(self)
            data = safe_diagnostic_report(
                snap,
                now=now.timestamp(),
                received_age=received_age,
                demo=demo,
                application_version=APP_VERSION,
                qt_version=qVersion(),
                problem_codes=getattr(self, "_safe_problem_codes", ()) if snap is not None else (),
                build_id=os.environ.get("GITHUB_RUN_ID"),
                recent_event_count=len(events),
                event_count_capped=len(events) > 500,
            )
            data["resource_summary"] = self.history.statistics(hours=1)
            write_text_export(
                path, json.dumps(data, ensure_ascii=False, indent=2), history_path=self.history.path
            )
            self.add_log("Safe diagnostics report saved (no paths or addresses)")
        except (OSError, sqlite3.Error, ValueError) as exc:
            self.report_error(str(exc))

    def open_support_bundle(self: Any) -> None:
        # A broken local history must not block the self-check designed to
        # diagnose that history, or prevent unrelated support actions.
        try:
            events: list[tuple[float, str, str]] | None = list(
                self.history.events(limit=SESSION_LOG_EVENT_LIMIT + 1)
            )
        except (OSError, sqlite3.Error):
            events = None
        try:
            monitored_lines = list(self.tail_lines)
            snapshot_payload = self._full_snapshot_payload()
            dialog = SupportBundleDialog(
                snapshot_preview=json.dumps(snapshot_payload, ensure_ascii=False, indent=2),
                event_count=None if events is None else len(events),
                monitored_line_count=len(monitored_lines),
                parent=self,
            )
        except (OSError, sqlite3.Error) as exc:
            self.report_error(str(exc))
            return
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        mode = dialog.mode.currentData()
        if mode == "safe":
            self.export_safe_report()
        elif mode == "full":
            self.export_snapshot(snapshot_payload=snapshot_payload)
        elif mode == "self_check":
            self.run_local_self_check()
        elif mode == "logs":
            if events is None:
                self.report_error(
                    "Místní historie není dostupná. Zavřete nástroje podpory a otevřete je znovu."
                    if active_language().startswith("cs")
                    else "Local history is unavailable. Close and reopen Support tools to retry."
                )
                return
            self.export_session_log_snapshot(
                include_event_messages=dialog.include_event_messages.isChecked(),
                include_monitored_log_lines=dialog.include_monitored_log_lines.isChecked(),
                log_snapshot=(events, monitored_lines),
            )

    def run_local_self_check(self: Any) -> None:
        if (getattr(self, "_local_self_check_pending", False)
                or getattr(self, "_shutdown_pending", False)):
            return
        self._local_self_check_pending = True
        checking_message = (
            "Probíhá místní kontrola aplikace…"
            if active_language().casefold().startswith("cs")
            else "Checking the local application…"
        )
        self.statusBar().showMessage(checking_message)
        app_path = (
            Path(sys.executable)
            if getattr(sys, "frozen", False)
            else Path(sys.argv[0] or (Path(__file__).parents[4] / "app.py"))
        ).resolve()
        selected_settings_path = settings_path()
        history = self.history
        history_path = history.path
        client = self.client
        binary = client.binary
        qt_version = qVersion()

        def owner_current() -> bool:
            # Settings and onboarding replace the client on every accepted
            # binary switch, including A → B → A. A path match alone is not
            # authority to display a result from the prior client.
            return (
                not getattr(self, "_shutdown_pending", False)
                and self.client is client
                and self.client.binary == binary
                and self.history is history
                and self.history.path == history_path
                and settings_path() == selected_settings_path
            )

        def inspect_local_state() -> dict[str, Any]:
            try:
                mutagen_version = client.get_version()
            except Exception:
                mutagen_version = "unavailable"
            return local_self_check(
                app_path=app_path,
                settings_path=selected_settings_path,
                history_path=history_path,
                qt_version=qt_version,
                mutagen_version=mutagen_version,
            )

        def show_result(result: dict[str, Any]) -> None:
            if not owner_current():
                return
            checks = result["checks"]
            czech = active_language().casefold().startswith("cs")
            labels = {
                "application_path": "Cesta aplikace" if czech else "Application path",
                "settings_path": "Cesta nastavení" if czech else "Settings path",
                "history_database": "Databáze historie" if czech else "History database",
                "python": "Python",
                "qt": "Qt",
                "mutagen_cli": "Mutagen CLI",
            }
            statuses = {
                "ok": "v pořádku" if czech else "ok",
                "warning": "upozornění" if czech else "warning",
                "error": "chyba" if czech else "error",
            }
            detail_translation = {
                "found": "nalezeno",
                "missing": "nenalezeno",
                "directory writable": "adresář je zapisovatelný",
                "directory unavailable or read-only": "adresář není dostupný nebo je jen pro čtení",
                "in-memory database not checked": "databáze v paměti nebyla kontrolována",
                "unavailable": "nedostupné",
            }
            lines = []
            for name, check in checks.items():
                detail = check["detail"]
                if czech:
                    detail = detail_translation.get(detail, detail)
                lines.append(f"{labels[name]}: {statuses[check['status']]} ({detail})")
            lines.append("Vzdálené zápisy: ne" if czech else "Remote writes: no")
            title = "Místní kontrola aplikace" if czech else "Local application self-check"
            QMessageBox.information(self, title, "\n".join(lines))

        def show_error(message: str) -> None:
            if owner_current():
                self.report_error(message)

        def finished() -> None:
            self._local_self_check_pending = False
            if (getattr(self, "_shutdown_pending", False)
                    or self.statusBar().currentMessage() != checking_message):
                return
            if owner_current():
                self.statusBar().clearMessage()
            else:
                message = (
                    "Nastavení se během místní kontroly změnilo. Spusťte kontrolu znovu."
                    if active_language().casefold().startswith("cs")
                    else "Configuration changed during the local check. Run the check again."
                )
                self.statusBar().showMessage(message, 10000)

        try:
            self.submit(
                inspect_local_state,
                show_result,
                on_error=show_error,
                on_done=finished,
            )
        except Exception as exc:
            finished()
            show_error(str(exc))

    def _full_snapshot_payload(self: Any) -> dict[str, Any]:
        return {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "daemon": self.snapshot.daemon,
            "version": self.snapshot.version,
            "binary": self.snapshot.binary,
            "error": self.snapshot.error,
            "registration": self.snapshot.registration,
            "freshness": {
                "sessions_stale": self.snapshot.sessions_stale,
                "sync_status": self.snapshot.sync_status,
                "forward_status": self.snapshot.forward_status,
            },
            "sync": self.snapshot.sync,
            "forward": self.snapshot.forward,
        }

    def export_session_log_snapshot(
        self: Any,
        *,
        include_event_messages: bool = False,
        include_monitored_log_lines: bool = False,
        log_snapshot: tuple[list[tuple[float, str, str]], list[str]] | None = None,
    ) -> None:
        if include_event_messages or include_monitored_log_lines:
            czech = active_language().startswith("cs")
            answer = QMessageBox.question(
                self,
                "Citlivé údaje v protokolu" if czech else "Sensitive Log Details",
                "Vybrané zprávy mohou obsahovat cesty, uživatelská jména nebo další soukromé údaje. Uložit?"
                if czech
                else "Selected messages may contain paths, usernames or other private data. Save them?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        path, _ = QFileDialog.getSaveFileName(
            self,
            translate_text("Session Log Snapshot", active_language()),
            "mutagen-session-logs.json",
            translate_text("JSON (*.json)", active_language()),
        )
        if not path:
            return
        try:
            if log_snapshot is None:
                events = self.history.events(limit=SESSION_LOG_EVENT_LIMIT + 1)
                monitored_lines = list(self.tail_lines)
            else:
                events, monitored_lines = log_snapshot
            data = session_log_report(
                events,
                monitored_lines,
                include_event_messages=include_event_messages,
                include_monitored_log_lines=include_monitored_log_lines,
            )
            write_text_export(
                path, json.dumps(data, ensure_ascii=False, indent=2), history_path=self.history.path
            )
            self.add_log("Session log snapshot saved locally")
        except (OSError, sqlite3.Error, ValueError) as exc:
            self.report_error(str(exc))

    @staticmethod
    def _safe_diagnostic_source(self: Any) -> tuple[Snapshot | None, bool, float | None, datetime]:
        snap = getattr(self, "snapshot", None)
        demo = bool(getattr(self, "demo", False))
        selected_binary = getattr(getattr(self, "client", None), "binary", None)
        if snap is not None and not demo and snap.binary != selected_binary:
            snap = None
        now = datetime.now(UTC)
        received_at = getattr(self, "_last_snapshot_received_monotonic", None)
        received_age = time.monotonic() - received_at if received_at is not None else None
        return snap, demo, received_age, now

    @staticmethod
    def _safe_copy_observation_lines(
        observation: dict[str, Any],
        *,
        language: str,
    ) -> tuple[str, str]:
        """Only allowlisted status/count labels; never raw probe errors or paths."""

        def localized(en: str, cs: str) -> str:
            return cs if language == "cs" else en

        state = observation["daemon_state"]
        if state == "demo":
            daemon = localized(
                "Daemon status: demo (simulated; no live daemon)",
                "Stav služby: demo (simulace; bez skutečné služby)",
            )
        elif state == "unconfigured":
            daemon = localized("Daemon status: CLI not configured", "Stav služby: CLI nenastaveno")
        elif state == "online":
            daemon = localized("Daemon status: online", "Stav služby: online")
        elif state == "offline":
            daemon = localized("Daemon status: offline", "Stav služby: offline")
        elif state == "last_observed_online":
            daemon = localized(
                "Daemon status: last observed online; current status unverified",
                "Stav služby: naposledy online; aktuální stav neověřen",
            )
        elif state == "last_observed_offline":
            daemon = localized(
                "Daemon status: last observed offline; current status unverified",
                "Stav služby: naposledy offline; aktuální stav neověřen",
            )
        else:
            daemon = localized("Daemon status: unverified", "Stav služby: neověřen")

        def count(kind: str) -> str:
            kind_scope = observation[kind]
            status = kind_scope["state"]
            known_count = kind_scope["known_count"]
            if status == "current":
                return localized(f"{known_count} (current)", f"{known_count} (aktuální)")
            if status == "unknown_incomplete":
                return localized("unknown (incomplete list)", "neznámý (neúplný seznam)")
            if status == "partial_current":
                return localized(
                    f"{known_count} known (incomplete; not total)",
                    f"{known_count} známých (neúplný; nejde o celkový počet)",
                )
            if status == "partial_last_known":
                return localized(
                    f"{known_count} last known (incomplete; not total)",
                    f"{known_count} posledních známých (neúplný; nejde o celkový počet)",
                )
            if status == "last_known":
                return localized(f"{known_count} (last known)", f"{known_count} (poslední známý)")
            return localized("unknown", "neznámý")

        sync_count, forward_count = count("sync"), count("forward")
        summary = localized(
            f"Session summary: Sync: {sync_count} · Forwarding: {forward_count}",
            f"Přehled relací: Synchronizace: {sync_count} · Přesměrování: {forward_count}",
        )
        return daemon, summary

    def copy_diagnostics(self: Any, *, safe: bool = True) -> None:
        """Copy diagnostic summary to clipboard. Defaults to safe sanitized report without sensitive paths/hosts."""
        if safe:
            snap, demo, received_age, now = DiagnosticsMixin._safe_diagnostic_source(self)
            language = active_language()
            safe_report = safe_diagnostic_report(
                snap,
                now=now.timestamp(),
                received_age=received_age,
                demo=demo,
                application_version=getattr(self, "application_version", APP_VERSION),
                qt_version=qVersion(),
            )
            translate = partial(translate_text, language=language)
            mutagen_ver = safe_report["mutagen_version"]
            daemon_status, session_summary = DiagnosticsMixin._safe_copy_observation_lines(
                safe_report["observation"],
                language=language,
            )
            procs = safe_report["local_processes"]
            cpu = safe_report["cpu_percent_total"]
            memory = safe_report["memory_bytes_total"]
            registration = translate(f"registration: {safe_report['registration']}")
            process_count = (
                translate("unknown processes")
                if procs is None
                else translate("1 process" if procs == 1 else "{count} processes").format(
                    count=procs
                )
            )
            resource_usage = " | ".join(
                (
                    process_count,
                    f"CPU: {cpu:.1f} %" if cpu is not None else translate("CPU: unknown"),
                    f"RAM: {human_bytes(memory)}"
                    if memory is not None
                    else translate("RAM: unknown"),
                )
            )

            lines = [
                translate("=== MutaUI Safe Diagnostic Summary (Sanitized) ==="),
                translate("Application version: {version}").format(
                    version=safe_report["application_version"]
                ),
                translate(f"Mutagen version: {mutagen_ver} (binary path redacted)"),
                f"{daemon_status} ({registration})",
                translate("System resource usage: {usage}").format(usage=resource_usage),
                session_summary,
                translate(
                    "Endpoints, session names, local paths, and private hostnames: [REDACTED FOR SAFE SHARING]"
                ),
            ]
            QApplication.clipboard().setText("\n".join(lines))
            self.add_log("Safe diagnostics summary copied (paths and identities excluded)")
        else:
            self.copy_full_diagnostics()

    def copy_visible_findings(self: Any) -> None:
        """Copy visible finding summaries without technical identifiers or raw diagnostics."""
        text = self.diagnostics_summary_view.toPlainText().strip()
        if text:
            QApplication.clipboard().setText(text)

    def copy_full_diagnostics(self: Any) -> None:
        """Copy full unredacted diagnostics to clipboard after explicit user confirmation."""
        if (
            QMessageBox.question(
                self,
                translate_text("Sensitive Diagnostics Details", active_language()),
                translate_text(
                    "Full diagnostics text contains local filesystem paths, binary locations, usernames, and error messages. "
                    "Copy to clipboard only if sharing through a secure channel. Continue?",
                    active_language(),
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        QApplication.clipboard().setText(
            self.diag_summary.text() + "\n\n" + self.diagnostics_view.toPlainText()
        )
        self.add_log("Full raw diagnostics copied (with operator consent)")

    def export_snapshot(self: Any, *, snapshot_payload: dict[str, Any] | None = None) -> None:
        language = active_language()
        # SupportBundleDialog already showed the exact payload before acceptance.
        if snapshot_payload is None:
            czech = language.startswith("cs")
            review = QMessageBox(self)
            review.setWindowTitle("Úplný snímek" if czech else "Full snapshot")
            review.setText(
                "Tento úplný snímek může obsahovat místní cesty, SSH hostitele, uživatelská jména a názvy relací. Uložte jej nebo sdílejte pouze s důvěryhodnými osobami. Pokračovat?"
                if czech
                else "This snapshot may include local paths, SSH hosts, usernames and session names. Only share it with trusted people. Continue?"
            )
            yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
            review.setStandardButtons(yes | no)
            review.button(yes).setText("Ano" if czech else "Yes")
            review.button(no).setText("Ne" if czech else "No")
            review.setDefaultButton(no)
            review.setEscapeButton(no)
            if review.exec() != yes:
                return
        path, _ = QFileDialog.getSaveFileName(
            self,
            translate_text("Export diagnostiky", language),
            "mutagen-snapshot.json",
            translate_text("JSON (*.json)", language),
        )
        if not path:
            return
        data = snapshot_payload if snapshot_payload is not None else self._full_snapshot_payload()
        try:
            write_text_export(
                path, json.dumps(data, ensure_ascii=False, indent=2), history_path=self.history.path
            )
            self.add_log("Diagnostics export complete")
        except (OSError, ValueError) as exc:
            self.report_error(str(exc))
