"""Session actions, preferences, and replacement mixin for MainWindow."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Literal, cast

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QInputDialog,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mutaui.adapters.mutagen_client import (
    BULK_OPERATION_LIMIT,
    MutagenClient,
    classify,
    endpoint_text,
    human_bytes,
    problem_count,
    session_preflight_fingerprint,
)
from mutaui.adapters.mutagen_snapshot import from_session_dict
from mutaui.adapters.settings import (
    ConcurrentSettingsChange,
    load_settings_with_revision,
    validate_settings_for_review,
    write_settings_if_unchanged,
)
from mutaui.services.action_planner import ACTION_SPECS, ActionRequest
from mutaui.services.endpoint_inspector import session_counter_text, session_runtime_counters
from mutaui.services.forward_configuration import (
    FORWARD_CONFIG_FIELDS,
    ForwardConfigField,
    ForwardConfigRow,
    extract_forward_configuration,
    forward_configuration_rows,
    forward_replacement_values,
    render_forward_replacement_arguments,
)
from mutaui.services.ignore_presets import (
    IgnorePresetError,
    path_aware_ignore_rule,
)
from mutaui.services.reconfiguration import (
    build_reconfiguration_preview,
    extract_sync_configuration,
    validate_native_command_snapshot,
)
from mutaui.services.replacement import (
    ReplacementReceipt,
    ReplacementRequest,
    append_replacement_audit,
    load_replacement_metadata,
    replace_non_project_mutagen_session,
)
from mutaui.services.replacement_command import (
    render_sync_replacement_arguments,
)
from mutaui.services.session_configuration import build_session_configuration_proposal
from mutaui.services.session_doctor import FRESHNESS_SECONDS
from mutaui.services.snapshot_status import session_detail_observation, staging_progress_projection
from mutaui.services.sync_configuration import (
    SYNC_CONFIG_FIELDS,
    SyncConfigField,
    SyncConfigRow,
    session_configuration_rows,
)
from mutaui.ui.formatters import get_settings_path as settings_path
from mutaui.ui.formatters import (
    readable_record_lines,
    session_detail_html,
)
from mutaui.ui.localization import (
    set_localized_accessible_name,
    set_localized_text,
    set_localized_title,
    set_localized_tooltip,
)
from mutaui.ui.performance_tuning import apply_performance_assistant
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.session_configuration_table import fill_session_configuration_table
from mutaui.ui.text_export import write_text_export
from mutaui.ui.theme_constants import AMBER, BLUE, RED, TEAL
from mutaui.ui.widgets.basic import (
    SaveActionBox,
    add_localized_row,
    button,
    dialog_heading,
    label,
    localized_checkbox,
    scroll_page,
    set_themed_style,
    titled_dialog_layout,
)
from mutaui.ui.widgets.flow_layout import FlowLayout

_REGISTRATION_CAN_BE_CONFIGURED = {"registered", "unregistered", "other"}


@dataclass(frozen=True)
class _SessionPreferencesReview:
    path: Path
    client: Any
    binary: str
    config_owner: dict[str, Any]
    settings: dict[str, Any]
    revision: str | None
    kind: str
    identifier: str
    session_fingerprint: str
    snapshot_binary: str
    demo: bool


def _session_preferences_changed_message() -> str:
    return (
        "Nastavení nebo relace se od otevření změnily. Návrh zkopírujte a otevřete nastavení znovu."
        if active_language().startswith("cs")
        else "Settings or the session changed after opening. Copy your draft and reopen the review."
    )


def _load_reviewed_session_settings(
    path: Path, conf: dict[str, Any], *, demo: bool
) -> tuple[dict[str, Any], str | None]:
    loaded, revision = load_settings_with_revision(path)
    memory = validate_settings_for_review(conf)
    # MainWindow marks an upgraded existing deployment as onboarded in
    # memory before the next settings save. Preserve only that known overlay.
    disk_values = dict(loaded.values)
    if (
        not demo and not disk_values.get("onboarding_completed")
        and memory.values.get("onboarding_completed") is True
        and memory.values.get("binary")
    ):
        disk_values["onboarding_completed"] = True
    if loaded.warnings or memory.warnings or memory.values != disk_values:
        raise ConcurrentSettingsChange(_session_preferences_changed_message())
    return memory.values, revision


class SessionActionsMixin:
    def _warn_replacement_failure(self: Any, receipt: ReplacementReceipt) -> None:
        language = active_language()
        restore_result = (
            translate_text("Restore operation returned session ID: {identifier}.", language).format(
                identifier=receipt.restored_session_identifier
            )
            if receipt.restored_session_identifier
            else translate_text("Restore operation returned no session ID.", language)
        )
        recovery_state = translate_text(
            "Recovery is uncertain; review Diagnostics before continuing."
            if receipt.recovery_uncertain
            else "No recovery uncertainty was recorded.",
            language,
        )
        message = [
            translate_text("Replacement was not verified.", language),
            restore_result,
            recovery_state,
        ]
        if receipt.error:
            message.append(
                translate_text("Technical details were recorded in Action History.", language)
            )
        QMessageBox.warning(
            self,
            translate_text("Replacement not verified", language),
            "\n\n".join(message),
        )

    def _submit_mutating_action(
        self: Any,
        work: Any,
        on_result: Any,
        on_error: Any,
        on_done: Any,
        *,
        plan_id: str | None = None,
    ) -> None:
        """Recover UI and consent state when a worker cannot be queued."""
        if getattr(self, "_shutdown_pending", False):
            try:
                if plan_id:
                    self.client.action_planner.cancel(plan_id)
            except Exception as cancel_error:
                self.report_error(str(cancel_error))
            finally:
                self.pending_action = False
            self.report_error(
                translate_text(
                    "Application is closing; action was not submitted.", active_language()
                )
            )
            return
        try:
            self.submit(work, on_result, on_error, on_done)
        except Exception as exc:
            try:
                if plan_id:
                    self.client.action_planner.cancel(plan_id)
            except Exception as cancel_error:
                self.report_error(str(cancel_error))
            finally:
                self.pending_action = False
            self.report_error(str(exc))

    def refresh_detail(self: Any, kind: str) -> None:
        sess = self.selected_session(kind)
        table = self.sync_table if kind == "sync" else self.forward_table
        getattr(self, f"{kind}_detail_card").setVisible(bool(sess))
        getattr(self, f"{kind}_selection_hint").setVisible(
            not sess and table.model().rowCount() > 0 and not table.isHidden()
        )
        selection_actions = getattr(self, f"{kind}_selection_actions", None)
        if selection_actions is not None:
            selection_actions.setVisible(bool(sess))
        details = self.sync_details if kind == "sync" else self.forward_details
        details.setFocusPolicy(Qt.FocusPolicy.StrongFocus if sess else Qt.FocusPolicy.NoFocus)
        title = self.sync_title if kind == "sync" else self.forward_title
        tag = self.sync_tag if kind == "sync" else self.forward_tag
        controls = self.sync_controls if kind == "sync" else self.forward_controls
        progress_bar = self.sync_progress if kind == "sync" else self.forward_progress
        progress_bar.hide()
        fav_button = self.sync_favorite_button if kind == "sync" else self.forward_favorite_button
        fav_button.setEnabled(bool(sess))
        set_localized_text(
            fav_button,
            "★ Remove from Favorites"
            if sess and sess.get("identifier") in self.favorites[kind]
            else "☆ Add to Favorites",
        )
        for b in controls.values():
            b.setEnabled(bool(sess) and not self.demo and not self.pending_action)
        if kind == "sync":
            auto = self.sync_autostart_button
            registration = self.snapshot.registration
            can_configure = registration in _REGISTRATION_CAN_BE_CONFIGURED
            auto.setVisible(bool(sess) and can_configure)
            auto.setEnabled(
                bool(sess) and can_configure and not self.demo and not self.pending_action
            )
            if can_configure:
                startup_note = (
                    "Start at sign-in requires a registered Mutagen daemon and an unpaused session. "
                    "Turning it off pauses this session immediately."
                )
            elif registration == "unsupported":
                startup_note = (
                    "MutaUI cannot set up start at sign-in on this platform. "
                    "You can still pause or resume this sync."
                )
            else:
                startup_note = (
                    "MutaUI could not verify start at sign-in. Refresh the status to check again."
                )
            set_localized_text(self.sync_autostart_note, startup_note)
            if not sess:
                set_localized_text(auto, "Start at sign-in: select a session")
            elif sess.get("paused"):
                set_localized_text(auto, "◯ Start at sign-in: off")
            elif registration == "registered":
                set_localized_text(auto, "● Start at sign-in: on")
            else:
                set_localized_text(auto, "⚠ Enable start at sign-in · register daemon")
        if not sess:
            troubleshoot_btn = getattr(self, f"{kind}_troubleshoot_button", None)
            if troubleshoot_btn is not None:
                troubleshoot_btn.setVisible(False)
            set_localized_text(title, "Select a session")
            tag.setText("")
            set_localized_text(
                details,
                "Select a session to see its details and actions.",
            )
            return
        state, description = classify(sess, kind)
        language = active_language()
        title.setText(sess.get("name") or translate_text("Untitled Session", language))
        observation = session_detail_observation(self.snapshot, kind, demo=self.demo)
        scope = observation.label.cs if language.startswith("cs") else observation.label.en
        set_localized_text(
            tag, f"{description} · {observation.label.en}",
            czech=f"{translate_text(description, 'cs')} · {observation.label.cs}",
        )
        tag_color = ({"error": RED, "active": TEAL, "paused": AMBER}.get(state, BLUE)
                     if observation.current else AMBER)
        set_themed_style(tag, f"color:{tag_color}")
        first = endpoint_text(sess.get("alpha" if kind == "sync" else "source"), kind)
        second = endpoint_text(sess.get("beta" if kind == "sync" else "destination"), kind)
        sep = "─" * 44
        lines = [
            f"Session name\n{sess.get('name') or translate_text('Untitled Session', language)}",
            f"Session status\n{translate_text(description, language)} · {scope}",
            sep,
            f"IDENTIFIER\n{sess.get('identifier', '—')}",
            sep,
            f"{'ENDPOINTS' if kind == 'sync' else 'CONNECTION'}",
            f"{'Endpoint A (ALPHA)' if kind == 'sync' else 'Source'}\n{first}",
            f"{'Endpoint B (BETA)' if kind == 'sync' else 'Destination'}\n{second}",
        ]
        runtime_counters = session_runtime_counters(sess, kind, demo=self.demo)
        if kind == "sync":
            alpha = sess.get("alpha") or {}
            beta = sess.get("beta") or {}
            lines += [
                sep,
                "SYNC OVERVIEW",
                f"Files: ALPHA {alpha.get('files', '—')} · BETA {beta.get('files', '—')}",
                f"Total size: {human_bytes(alpha.get('totalFileSize', 0))}",
                f"Successful cycles: {session_counter_text(runtime_counters['successful_cycles'])}",
                f"Conflicts: {session_counter_text(runtime_counters['conflicts'])}",
                f"Issues: {problem_count(sess)}",
            ]
            stages = [
                ("ALPHA", alpha.get("stagingProgress")),
                ("BETA", beta.get("stagingProgress")),
            ]
            for target, prog in stages:
                if prog:
                    transfer_label = translate_text("Transfer to {target}", language).format(
                        target=target
                    )
                    projection = staging_progress_projection(prog)
                    if observation.current and projection.percentage is not None:
                        progress_bar.setValue(projection.percentage)
                        progress_bar.setFormat(f"{transfer_label}: %p %")
                        progress_bar.show()
                    czech = language.startswith("cs")
                    unknown = "neznámé" if czech else "unknown"
                    received = (human_bytes(projection.received_size)
                                if projection.received_size is not None else unknown)
                    expected = (human_bytes(projection.expected_size)
                                if projection.expected_size is not None else unknown)
                    if projection.percentage is not None:
                        percentage_label = f"{projection.percentage} %"
                    elif projection.estimate_exceeded:
                        percentage_label = "Odhad velikosti překročen" if czech else "Expected size exceeded"
                    else:
                        percentage_label = "Procenta neznámá" if czech else "Percentage unknown"
                    lines.append(
                        f"{transfer_label}: {prog.get('path', '')} · {percentage_label} ({received} / {expected})"
                    )
            confs = sess.get("conflicts") or []
            if confs:
                lines += [sep, "RECENT CONFLICTS"]
                for index, conflict in enumerate(confs, 1):
                    lines.append(f"{translate_text('Conflict', language)} {index}")
                    lines.extend(readable_record_lines(conflict, indent=2))
            probs = [
                *alpha.get("scanProblems", []),
                *alpha.get("transitionProblems", []),
                *beta.get("scanProblems", []),
                *beta.get("transitionProblems", []),
            ]
            if probs:
                lines += [sep, "RECENT ISSUES"]
                for index, problem in enumerate(probs, 1):
                    lines.append(f"{translate_text('Issue', language)} {index}")
                    lines.extend(readable_record_lines(problem, indent=2))
        else:
            lines += [
                sep,
                "CONNECTION OVERVIEW",
                f"Open connections: {session_counter_text(runtime_counters['open_connections'])}",
                f"Total: {session_counter_text(runtime_counters['total_connections'])}",
                f"Data out: {session_counter_text(runtime_counters['total_outbound_data'], byte_count=True)}",
                f"Data in: {session_counter_text(runtime_counters['total_inbound_data'], byte_count=True)}",
            ]
        if sess.get("lastError"):
            lines += [sep, f"{translate_text('⚠ LAST ERROR', language)}: {sess['lastError']}"]
        custom_note = (
            self.conf.get("session_prefs", {})
            .get(str(sess.get("identifier") or ""), {})
            .get("note")
        )
        if custom_note:
            lines += [sep, f"{translate_text('📝 NOTE', language)}: {custom_note}"]
        theme = details.window().property("mutauiResolvedTheme") or "dark"
        details.setText(session_detail_html(lines, sep, theme=theme))
        if "flush" in controls:
            controls["flush"].setEnabled(
                not sess.get("paused") and not self.demo and not self.pending_action
            )
        if "pause" in controls:
            controls["pause"].setEnabled(
                not sess.get("paused") and not self.demo and not self.pending_action
            )
        if "resume" in controls:
            controls["resume"].setEnabled(
                bool(sess.get("paused")) or state in ("error", "idle")
                if not self.demo and not self.pending_action
                else False
            )
        troubleshoot_btn = getattr(self, f"{kind}_troubleshoot_button", None)
        if troubleshoot_btn is not None:
            has_issue = bool(
                sess.get("lastError")
                or state in ("error", "halted")
                or sess.get("conflicts")
                or (kind == "sync" and bool(problem_count(sess)))
            )
            troubleshoot_btn.setVisible(has_issue)

    def open_troubleshooter_for_selected(self: Any, kind: str) -> None:
        sess = self.selected_session(kind)
        sess_id = str(sess.get("identifier")) if sess and sess.get("identifier") else None
        if hasattr(self, "open_troubleshooter"):
            self.open_troubleshooter(sess_id)

    def edit_session(self: Any, session_identifier: str) -> None:
        """Open settings dialog directly for the specified session identifier (M19)."""
        if not session_identifier:
            return
        sess = next(
            (s for s in self.snapshot.sync if str(s.get("identifier") or "") == session_identifier),
            None,
        )
        kind = "sync"
        if sess is None:
            sess = next(
                (
                    s
                    for s in self.snapshot.forward
                    if str(s.get("identifier") or "") == session_identifier
                ),
                None,
            )
            kind = "forward"
        if sess is None:
            QMessageBox.information(
                self,
                translate_text("Session Unavailable", active_language()),
                translate_text(
                    "The selected session is no longer available in the current snapshot.",
                    active_language(),
                ),
            )
            return
        if hasattr(self, "focus_session_from_navigator"):
            self.focus_session_from_navigator(kind, session_identifier)
        self.open_session_preferences(kind, session=sess)

    def _session_preferences_review_current(
        self: Any, review: _SessionPreferencesReview
    ) -> bool:
        if (
            getattr(self, "_shutdown_pending", False)
            or self.client is not review.client
            or self.client.binary != review.binary
            or settings_path() != review.path
            or self.conf is not review.config_owner
            or bool(self.demo) != review.demo
            or self.snapshot.binary != review.snapshot_binary
            or (not review.demo and review.snapshot_binary != review.binary)
        ):
            return False
        current = validate_settings_for_review(self.conf)
        if current.warnings or current.values != review.settings:
            return False
        matching = [
            row for row in getattr(self.snapshot, review.kind)
            if row.get("identifier") == review.identifier
        ]
        return len(matching) == 1 and (
            session_preflight_fingerprint(matching) == review.session_fingerprint
        )

    def _capture_session_preferences_review(
        self: Any, kind: str, session: dict[str, Any]
    ) -> _SessionPreferencesReview:
        identifier = str(session.get("identifier") or "")
        if kind not in ("sync", "forward") or not identifier:
            raise ConcurrentSettingsChange(_session_preferences_changed_message())
        path = settings_path()
        reviewed, revision = _load_reviewed_session_settings(path, self.conf, demo=self.demo)
        review = _SessionPreferencesReview(
            path, self.client, self.client.binary, self.conf, reviewed,
            revision, kind, identifier, session_preflight_fingerprint([session]),
            self.snapshot.binary, bool(self.demo),
        )
        if not self._session_preferences_review_current(review):
            raise ConcurrentSettingsChange(_session_preferences_changed_message())
        return review

    def _save_session_preferences_review(
        self: Any, review: _SessionPreferencesReview, preferences: dict[str, Any]
    ) -> None:
        if not self._session_preferences_review_current(review):
            raise ConcurrentSettingsChange(_session_preferences_changed_message())
        candidate = copy.deepcopy(review.settings)
        candidate["session_prefs"][review.identifier] = preferences
        write_settings_if_unchanged(review.path, candidate, expected_sha256=review.revision)
        self.conf.clear()
        self.conf.update(candidate)

    def open_session_preferences(
        self: Any, kind: str, session: dict[str, Any] | None = None
    ) -> None:
        sess = session or self.selected_session(kind)
        if not sess:
            QMessageBox.information(
                self,
                translate_text("Select a session", active_language()),
                translate_text("First, select a session in the table.", active_language()),
            )
            return
        try:
            review = self._capture_session_preferences_review(kind, sess)
        except (OSError, ConcurrentSettingsChange) as exc:
            self.report_error(str(exc))
            return
        identifier = review.identifier
        prefs = copy.deepcopy(review.settings.get("session_prefs", {}).get(identifier, {}))
        language = active_language()
        session_name = str(sess.get("name") or translate_text("Unnamed session", language))
        dialog = QDialog(self)
        set_localized_title(dialog, "Session settings")
        dialog.setMinimumSize(500, 380)
        available = dialog.screen().availableGeometry()
        dialog.resize(min(900, available.width() - 48), min(660, available.height() - 72))
        box = QVBoxLayout(dialog)
        box.setSpacing(12)
        box.setContentsMargins(24, 18, 24, 18)
        title = dialog_heading("")
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setWordWrap(True)
        title.setText(session_name)
        box.addWidget(title)
        identity = QFormLayout()
        exact_id = QLineEdit(identifier)
        exact_id.setReadOnly(True)
        add_localized_row(identity, "Exact Mutagen ID", exact_id)
        box.addLayout(identity)

        tabs = QTabWidget(dialog)
        box.addWidget(tabs, 1)
        general = QWidget()
        general_form = QFormLayout(general)
        general_form.setContentsMargins(16, 16, 16, 16)
        general_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        general_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        notifications = localized_checkbox("Notify about session issues and recovery")
        notifications.setChecked(bool(prefs.get("notifications", True)))
        note = QLineEdit(str(prefs.get("note", "")))
        note.setMaxLength(180)
        add_localized_row(general_form, "Session Note", note)
        general_form.addRow(notifications)
        tabs.addTab(general, translate_text("General", language))

        fields_by_key: Mapping[str, SyncConfigField | ForwardConfigField]
        config_rows: Sequence[SyncConfigRow | ForwardConfigRow]
        if kind in ("sync", "forward"):
            configuration = QWidget()
            configuration.setObjectName("scrollbody")
            config_layout = QVBoxLayout(configuration)
            config_layout.setContentsMargins(14, 14, 14, 14)
            config_layout.setSpacing(10)
            config_page = scroll_page(configuration)
            tabs.addTab(config_page, translate_text("Configuration", language))

            config_table = QTableWidget(0, 6)
            set_localized_accessible_name(config_table, "Configuration")
            headers = ("Field", "Native value", "Origin", "Impact", "Capability", "Proposed value")
            config_table.setHorizontalHeaderLabels(
                [translate_text(text, language) for text in headers]
            )
            config_table.setWordWrap(True)
            config_table.setMinimumHeight(120)
            config_table.setAlternatingRowColors(True)
            config_table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
            config_table.verticalHeader().setVisible(False)
            config_table.horizontalHeader().moveSection(5, 2)
            for column, width in enumerate((150, 108, 132, 150, 152, 156)):
                config_table.setColumnWidth(column, width)
            actions = FlowLayout()
            apply_proposal = button("Review saved draft…")
            set_localized_text(apply_proposal, "Review saved draft…", czech="Kontrola návrhu…")
            set_localized_tooltip(
                apply_proposal,
                "Uses the last saved proposal. Save edits before reviewing replacement.",
            )
        if kind == "sync":
            proposals = prefs.get("configuration_proposal", {})
            if not isinstance(proposals, dict):
                proposals = {}
            fields_by_key = {field.key: field for field in SYNC_CONFIG_FIELDS}
            sync_rows = session_configuration_rows(sess, proposals)
            config_rows = sync_rows
            config_table.setRowCount(len(config_rows))
            set_localized_accessible_name(config_table, "Project configuration table")
            fill_session_configuration_table(
                config_table,
                sync_rows,
                fields_by_key,
                proposals,
                proposal_tooltip="Local proposal only. Installed Mutagen support must be verified before replacement.",
            )
            if self.ui_mode == "advanced":
                performance_assistant = button("Tune performance…")
                set_localized_text(performance_assistant, "Tune performance…", czech="Ladit výkon…")
                performance_assistant.setObjectName("performanceTuningAssistant")
                performance_assistant.setAccessibleName(
                    "Asistent ladění výkonu"
                    if active_language().casefold().startswith("cs")
                    else "Performance Tuning Assistant"
                )
                performance_assistant.setEnabled(not self.demo and not self.snapshot.sessions_stale)

                def open_performance_assistant() -> None:
                    apply_performance_assistant(
                        sess,
                        config_table,
                        sync_rows,
                        stale=self.snapshot.sessions_stale,
                        parent=dialog,
                    )

                performance_assistant.clicked.connect(open_performance_assistant)
                performance_assistant.setToolTip(
                    "Ukazuje kvalitativní doporučení z dokumentace. Návrhy vyplní pouze místní koncept náhrady."
                    if active_language().casefold().startswith("cs")
                    else "Shows qualitative, documentation-based guidance. Suggestions only fill a local replacement draft."
                )
                actions.addWidget(performance_assistant)

            def quick_ignore_selected_file() -> None:
                local_roots = []
                for side, endpoint_label in (("alpha", "ALPHA"), ("beta", "BETA")):
                    endpoint = sess.get(side)
                    if not isinstance(endpoint, dict):
                        continue
                    raw_path = endpoint.get("path")
                    if (
                        endpoint.get("protocol") not in (0, "local")
                        or not isinstance(raw_path, str)
                        or not Path(raw_path).expanduser().is_dir()
                    ):
                        continue
                    local_roots.append((endpoint_label, Path(raw_path).expanduser()))
                if not local_roots:
                    QMessageBox.information(
                        dialog,
                        translate_text("Quick Ignore unavailable", active_language()),
                        translate_text("No local sync endpoint was reported.", active_language()),
                    )
                    return
                root_label, root_path = local_roots[0]
                if len(local_roots) > 1:
                    choices = [f"{side} — {path}" for side, path in local_roots]
                    choice, accepted = QInputDialog.getItem(
                        dialog,
                        translate_text("Choose Local Sync Endpoint", active_language()),
                        translate_text(
                            "Select the local root for this ignore rule:", active_language()
                        ),
                        choices,
                        0,
                        False,
                    )
                    if not accepted:
                        return
                    index = choices.index(choice)
                    root_label, root_path = local_roots[index]
                selected, _filter = QFileDialog.getOpenFileName(
                    dialog,
                    translate_text("Select file for Quick Ignore", active_language()),
                    str(root_path),
                    translate_text("All files (*)", active_language()),
                )
                if not selected:
                    return
                try:
                    pattern = path_aware_ignore_rule(root_path, selected)
                    ignore_row = next(
                        index for index, row in enumerate(config_rows) if row.key == "ignore.paths"
                    )
                    draft_text = (
                        cast(QTableWidgetItem, config_table.item(ignore_row, 5)).text().strip()
                    )
                    if draft_text:
                        patterns = json.loads(draft_text)
                    else:
                        native_ignore = sess.get("ignore", {})
                        patterns = (
                            native_ignore.get("paths", [])
                            if isinstance(native_ignore, dict)
                            else []
                        )
                    if not isinstance(patterns, list) or any(
                        not isinstance(value, str) for value in patterns
                    ):
                        raise ValueError("The current ignore paths are not a known list.")
                    # Native snapshot values remain evidence of applied state.
                    # Quick Ignore edits only the local proposal, including when
                    # its starting rules came directly from that snapshot.
                    patterns = list(patterns)
                    if not patterns or patterns[-1] != pattern:
                        patterns.append(pattern)
                    cast(QTableWidgetItem, config_table.item(ignore_row, 5)).setText(
                        json.dumps(patterns, ensure_ascii=False)
                    )
                    self.add_log(f"Quick Ignore drafted for {root_label}: {pattern}")
                except (IgnorePresetError, OSError, ValueError, json.JSONDecodeError) as exc:
                    QMessageBox.warning(
                        dialog,
                        translate_text("Quick Ignore unavailable", active_language()),
                        str(exc),
                    )

            actions.addWidget(button("Quick Ignore a Local File…", quick_ignore_selected_file))
            apply_proposal.setEnabled(bool(proposals) and not self.demo)
            apply_proposal.clicked.connect(
                lambda _checked=False, exact_id=identifier: self.review_sync_replacement(exact_id)
            )
        elif kind == "forward":
            proposals = prefs.get("forward_configuration_proposal", {})
            if not isinstance(proposals, dict):
                proposals = {}
            fields_by_key = {field.key: field for field in FORWARD_CONFIG_FIELDS}
            forward_rows = forward_configuration_rows(sess, proposals)
            config_rows = forward_rows
            config_table.setRowCount(len(config_rows))
            set_localized_accessible_name(config_table, "Forwarding configuration table")
            fill_session_configuration_table(
                config_table,
                forward_rows,
                fields_by_key,
                proposals,
                proposal_tooltip="Local proposal only. CLI, endpoint and platform support must be verified before replacement.",
            )
            apply_proposal.setEnabled(bool(proposals) and not self.demo)
            apply_proposal.clicked.connect(
                lambda _checked=False, exact_id=identifier: self.review_forward_replacement(
                    exact_id
                )
            )
        if kind in ("sync", "forward"):
            actions.addWidget(apply_proposal)
            explanation = label("", muted=True)
            set_localized_text(
                explanation,
                "Edit Proposed value and save a local draft. Review the saved draft to replace the session.",
                czech="Upravte navrhovanou hodnotu a uložte místní návrh. Před náhradou relace návrh zkontrolujte.",
            )
            explanation.setWordWrap(True)
            config_layout.addWidget(explanation)
            config_table.resizeRowsToContents()
            config_layout.addWidget(config_table, 1)
            config_layout.addLayout(actions)
        controls = SaveActionBox()
        save = controls.button(QDialogButtonBox.StandardButton.Save)
        save.setObjectName("primary")
        set_localized_text(save, "Save local settings")
        set_localized_text(controls.button(QDialogButtonBox.StandardButton.Cancel), "Cancel")

        saving = False
        saved = False

        def accept_dialog() -> None:
            nonlocal saving, saved
            if saving or saved:
                return
            saving = True
            try:
                if kind in ("sync", "forward"):
                    try:
                        proposal_values = {
                            row.key: cast(QTableWidgetItem, config_table.item(row_index, 5)).text()
                            for row_index, row in enumerate(config_rows)
                        }
                        proposal = build_session_configuration_proposal(
                            kind, sess, fields_by_key, proposal_values
                        )
                    except (ValueError, TypeError, json.JSONDecodeError) as exc:
                        tabs.setCurrentWidget(config_page)
                        QMessageBox.warning(
                            dialog, translate_text("Invalid proposal", active_language()), str(exc)
                        )
                        return
                    proposal_key = (
                        "configuration_proposal" if kind == "sync" else "forward_configuration_proposal"
                    )
                    prefs[proposal_key] = proposal
                preferences = {
                    "notifications": notifications.isChecked(),
                    "note": note.text().strip(),
                    "configuration_proposal": prefs.get("configuration_proposal", {}),
                    "forward_configuration_proposal": prefs.get("forward_configuration_proposal", {}),
                }
                try:
                    self._save_session_preferences_review(review, preferences)
                except ConcurrentSettingsChange:
                    QMessageBox.warning(
                        dialog, translate_text("Session settings", active_language()),
                        _session_preferences_changed_message(),
                    )
                    return
                except OSError as exc:
                    QMessageBox.warning(
                        dialog, translate_text("Session settings", active_language()), str(exc)
                    )
                    return
                saved = True
                dialog.accept()
            finally:
                saving = False

        controls.accepted.connect(accept_dialog)
        controls.rejected.connect(dialog.reject)
        box.addWidget(controls)
        note.setFocus()
        if dialog.exec() != QDialog.DialogCode.Accepted or not saved:
            return
        self.refresh_detail(kind)
        self.add_log("Session settings saved")

    def show_raw_native_session_json(
        self: Any, session: dict[str, Any], parent: QWidget | None = None
    ) -> None:
        dialog = QDialog(parent or self)
        set_localized_title(dialog, "Raw Mutagen session JSON")
        dialog.setMinimumSize(420, 290)
        available = dialog.screen().availableGeometry()
        dialog.resize(min(760, available.width() - 48), min(580, available.height() - 72))
        layout = titled_dialog_layout(dialog, "Raw Mutagen session JSON")
        notice = label(
            "Read-only native snapshot. It may include local paths and remote endpoint details.",
            muted=True,
        )
        notice.setWordWrap(True)
        layout.addWidget(notice)
        raw_json = QPlainTextEdit(dialog)
        raw_json.setObjectName("rawNativeSessionJsonSource")
        raw_json.setPlainText(json.dumps(session, ensure_ascii=False, indent=2))
        raw_json.setReadOnly(True)
        raw_json.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        raw_json.setTabChangesFocus(True)
        set_localized_accessible_name(raw_json, "Raw Mutagen session JSON")
        layout.addWidget(raw_json, 1)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        copy_button = button(
            "Copy JSON", lambda: QApplication.clipboard().setText(raw_json.toPlainText())
        )
        copy_button.setObjectName("copyRawNativeSessionJson")
        controls.addButton(copy_button, QDialogButtonBox.ButtonRole.ActionRole)
        close = controls.button(QDialogButtonBox.StandardButton.Close)
        set_localized_text(close, "Close")
        controls.rejected.connect(dialog.accept)
        layout.addWidget(controls)
        close.setFocus()
        dialog.exec()

    def review_sync_replacement(self: Any, session_identifier: str) -> None:
        """Preview and, after explicit consent, replace one eligible sync session."""
        SessionActionsMixin._review_sync_replacement(self, session_identifier, help_text=None)

    def _request_replacement_help(
        self: Any, kind: Literal["sync", "forward"], session_identifier: str
    ) -> None:
        """Load native capabilities without blocking Qt; recheck state before consent."""
        if getattr(self, "_shutdown_pending", False):
            self.pending_action = False
            self.report_error(
                translate_text(
                    "Application is closing; action was not submitted.", active_language()
                )
            )
            return
        client = self.client
        self.pending_action = True
        delivered = False

        def loaded(help_text: str) -> None:
            nonlocal delivered
            delivered = True
            self.pending_action = False
            if self.client is not client:
                self.report_error(
                    translate_text(
                        "Mutagen executable changed while preparing replacement. Review it again.",
                        active_language(),
                    )
                )
                return
            review = (
                SessionActionsMixin._review_sync_replacement
                if kind == "sync"
                else SessionActionsMixin._review_forward_replacement
            )
            review(self, session_identifier, help_text=help_text)

        def finished() -> None:
            # A successful callback can hand ownership to the replacement worker.
            # Its completion, rather than this earlier help task, clears busy state.
            if not delivered:
                self.pending_action = False

        try:
            self.submit(
                lambda: client.command([kind, "create", "--help"], timeout=12, readonly=True),
                loaded,
                lambda error: self.report_error(str(error)),
                finished,
            )
        except Exception:
            self.pending_action = False
            raise

    def _review_sync_replacement(
        self: Any, session_identifier: str, *, help_text: str | None
    ) -> None:
        if self.demo or self.pending_action or self.snapshot.sessions_stale:
            QMessageBox.warning(
                self,
                translate_text("Replacement unavailable", active_language()),
                translate_text("Refresh current native sessions first.", active_language()),
            )
            return
        observed_at = self.snapshot.sync_observed_at
        if (
            observed_at is None
            or (datetime.now(UTC) - observed_at).total_seconds() > FRESHNESS_SECONDS
        ):
            QMessageBox.warning(
                self,
                translate_text("Replacement unavailable", active_language()),
                translate_text(
                    "Session status is stale. Refresh and review again.", active_language()
                ),
            )
            return
        session = next(
            (item for item in self.snapshot.sync if item.get("identifier") == session_identifier),
            None,
        )
        if session is None:
            QMessageBox.warning(
                self,
                translate_text("Replacement unavailable", active_language()),
                translate_text("The exact session is no longer loaded.", active_language()),
            )
            return
        labels = session.get("labels", {})
        if not isinstance(labels, dict) or "io.mutagen.project" in labels:
            QMessageBox.warning(
                self,
                translate_text("Replacement unavailable", active_language()),
                translate_text(
                    "Project-owned sessions must be changed through their native project workflow.",
                    active_language(),
                ),
            )
            return
        try:
            provenance = self.session_provenance.get(session_identifier)
            if provenance is None:
                raise ValueError("This session has no verified local creation provenance.")
            prefs = self.conf.get("session_prefs", {}).get(session_identifier, {})
            proposals = prefs.get("configuration_proposal", {}) if isinstance(prefs, dict) else {}
            if not isinstance(proposals, dict) or not proposals:
                raise ValueError("Save at least one configuration proposal before replacement.")
            native_configuration = extract_sync_configuration(session)
            if not native_configuration:
                raise ValueError("Native configuration is missing or has an unknown shape.")
            if help_text is None:
                SessionActionsMixin._request_replacement_help(self, "sync", session_identifier)
                return
            fields = {field.key: field for field in SYNC_CONFIG_FIELDS}
            effective_values = {}
            for key, field in fields.items():
                effective_target: object = native_configuration
                for part in field.path:
                    if not isinstance(effective_target, dict) or part not in effective_target:
                        break
                    effective_target = effective_target[part]
                else:
                    effective_values[key] = effective_target
            old_arguments = render_sync_replacement_arguments(
                provenance.create_arguments, effective_values, help_text
            )
            new_arguments = render_sync_replacement_arguments(
                provenance.create_arguments, {**effective_values, **proposals}, help_text
            )
            new_configuration = json.loads(json.dumps(native_configuration))
            for key, value in proposals.items():
                field = fields[key]
                target = new_configuration
                for part in field.path[:-1]:
                    if not isinstance(target.get(part), dict):
                        target[part] = {}
                    target = target[part]
                target[field.path[-1]] = value
            snapshot = from_session_dict("sync", session, measured_at=datetime.now(UTC))
            validation = validate_native_command_snapshot(
                snapshot,
                command_arguments=old_arguments,
                command_target_identifier=session_identifier,
            )
            preview = build_reconfiguration_preview(
                snapshot,
                new_configuration,
                command_arguments=old_arguments,
                command_target_identifier=session_identifier,
            )
            if not validation.snapshot_inputs_complete or not preview.changes:
                raise ValueError(
                    "The native snapshot is incomplete, contains unknown fields, or has no effective changes."
                )
            if new_configuration.get("mode") == "one-way-replica":
                raise ValueError(
                    "Replica mode is a destructive change and cannot use this replacement flow."
                )
            plan = self.client.action_planner.prepare(
                ActionRequest(
                    action="sync_reconfigure",
                    target_ids=(session_identifier,),
                    argv=tuple(new_arguments),
                    preflight_fingerprint=preview.source_sha256,
                    capabilities=("sync_reconfigure",),
                )
            )
            changes = "\n".join(
                f"• {change.path}: {change.current!r} → {change.proposed!r}"
                for change in preview.changes
            )
            prompt = (
                f"Replace exact Mutagen session {session_identifier}?\n\n{changes}\n\n"
                "Replacement terminates the old session, clears its sync history, and triggers a rescan. "
                "A best-effort restore runs if creation or verification fails.\n\n"
                + "Command preview: mutagen "
                + " ".join(new_arguments)
            )
            answer = QMessageBox.question(
                self,
                translate_text("Review sync replacement", active_language()),
                prompt,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.client.action_planner.cancel(plan.plan_id)
                return
            plan = self.client.consent_action_plan(plan, consent=True)
        except Exception as exc:
            self.report_error(str(exc))
            return

        request = ReplacementRequest(
            plan=plan,
            previous_session_identifier=session_identifier,
            source_sha256=preview.source_sha256,
            old_create_arguments=old_arguments,
            new_create_arguments=tuple(new_arguments),
            old_configuration={"configuration": native_configuration},
            new_configuration={"configuration": new_configuration},
            snapshot_validation=validation,
            project_owned=False,
            previous_paused=session.get("paused") is True,
        )
        client = MutagenClient(self.client.binary, action_planner=self.client.action_planner)
        audit_path = settings_path().with_name("session-replacement-audit.jsonl")
        self.pending_action = True

        def execute_replacement() -> ReplacementReceipt:
            audit = partial(append_replacement_audit, audit_path)
            return replace_non_project_mutagen_session(request, client, consent=True, audit=audit)

        def replaced(receipt: ReplacementReceipt) -> None:
            if receipt.error:
                self.add_log(receipt.error)
            if not receipt.recovery_uncertain and (
                receipt.new_session_identifier or receipt.restored_session_identifier
            ):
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
            if receipt.recovery_uncertain:
                self.add_log(
                    translate_text(
                        "Replacement recovery remains pending; review Diagnostics.",
                        active_language(),
                    )
                )
            if receipt.verified and receipt.new_session_identifier:
                self.add_log(
                    f"Replaced exact session {session_identifier} with {receipt.new_session_identifier}."
                )
            else:
                self.add_log(
                    "Replacement did not verify. Restore session: "
                    + str(receipt.restored_session_identifier or "unverified")
                    + "; recovery uncertain: "
                    + str(receipt.recovery_uncertain)
                )
                SessionActionsMixin._warn_replacement_failure(self, receipt)
            self.refresh(force=True)

        SessionActionsMixin._submit_mutating_action(
            self,
            execute_replacement,
            replaced,
            lambda error: self.report_error(str(error)),
            lambda: setattr(self, "pending_action", False),
            plan_id=plan.plan_id,
        )

    def review_forward_replacement(self: Any, session_identifier: str) -> None:
        SessionActionsMixin._review_forward_replacement(self, session_identifier, help_text=None)

    def _review_forward_replacement(
        self: Any, session_identifier: str, *, help_text: str | None
    ) -> None:
        if self.demo or self.pending_action or self.snapshot.sessions_stale:
            QMessageBox.warning(
                self,
                translate_text("Replacement unavailable", active_language()),
                translate_text("Refresh current native sessions first.", active_language()),
            )
            return
        observed_at = self.snapshot.forward_observed_at
        if (
            observed_at is None
            or (datetime.now(UTC) - observed_at).total_seconds() > FRESHNESS_SECONDS
        ):
            QMessageBox.warning(
                self,
                translate_text("Replacement unavailable", active_language()),
                translate_text(
                    "Session status is stale. Refresh and review again.", active_language()
                ),
            )
            return
        session = next(
            (
                item
                for item in self.snapshot.forward
                if item.get("identifier") == session_identifier
            ),
            None,
        )
        if session is None:
            QMessageBox.warning(
                self,
                translate_text("Replacement unavailable", active_language()),
                translate_text("The exact session is no longer loaded.", active_language()),
            )
            return
        labels = session.get("labels", {})
        if not isinstance(labels, dict) or "io.mutagen.project" in labels:
            QMessageBox.warning(
                self,
                translate_text("Replacement unavailable", active_language()),
                translate_text(
                    "Project-owned sessions must be changed through their native project workflow.",
                    active_language(),
                ),
            )
            return
        try:
            provenance = self.session_provenance.get(session_identifier)
            if provenance is None:
                raise ValueError("This session has no verified local creation provenance.")
            prefs = self.conf.get("session_prefs", {}).get(session_identifier, {})
            proposals = (
                prefs.get("forward_configuration_proposal", {}) if isinstance(prefs, dict) else {}
            )
            if not isinstance(proposals, dict) or not proposals:
                raise ValueError("Save at least one forwarding proposal before replacement.")
            native_configuration = extract_forward_configuration(session)
            if not native_configuration:
                raise ValueError("Native forwarding configuration is missing or unknown.")
            if help_text is None:
                SessionActionsMixin._request_replacement_help(self, "forward", session_identifier)
                return
            fields = {field.key: field for field in FORWARD_CONFIG_FIELDS}
            effective_values = forward_replacement_values(session)
            old_arguments = render_forward_replacement_arguments(
                provenance.create_arguments, effective_values, help_text
            )
            new_arguments = render_forward_replacement_arguments(
                provenance.create_arguments, {**effective_values, **proposals}, help_text
            )
            new_configuration = json.loads(json.dumps(native_configuration))
            for key, value in proposals.items():
                field = fields[key]
                target = new_configuration
                for part in field.path[:-1]:
                    if not isinstance(target.get(part), dict):
                        target[part] = {}
                    target = target[part]
                target[field.path[-1]] = value
            snapshot = from_session_dict("forward", session, measured_at=datetime.now(UTC))
            validation = validate_native_command_snapshot(
                snapshot,
                command_arguments=old_arguments,
                command_target_identifier=session_identifier,
            )
            preview = build_reconfiguration_preview(
                snapshot,
                new_configuration,
                command_arguments=old_arguments,
                command_target_identifier=session_identifier,
            )
            if not validation.snapshot_inputs_complete or not preview.changes:
                raise ValueError("The forwarding configuration cannot be safely reproduced.")
            plan = self.client.action_planner.prepare(
                ActionRequest(
                    action="forward_reconfigure",
                    target_ids=(session_identifier,),
                    argv=tuple(new_arguments),
                    preflight_fingerprint=preview.source_sha256,
                    capabilities=("forward_reconfigure",),
                )
            )
            changes = "\n".join(
                f"• {change.path}: {change.current!r} → {change.proposed!r}"
                for change in preview.changes
            )
            answer = QMessageBox.question(
                self,
                translate_text("Review forwarding replacement", active_language()),
                f"Replace exact Mutagen forwarding session {session_identifier}?\n\n{changes}\n\n"
                "The listener will stop briefly. A pre-paused replacement is verified before it resumes; failure triggers a best-effort restore.\n\n"
                + "Command preview: mutagen "
                + " ".join(new_arguments),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.client.action_planner.cancel(plan.plan_id)
                return
            plan = self.client.consent_action_plan(plan, consent=True)
        except Exception as exc:
            self.report_error(str(exc))
            return

        request = ReplacementRequest(
            plan=plan,
            previous_session_identifier=session_identifier,
            source_sha256=preview.source_sha256,
            old_create_arguments=old_arguments,
            new_create_arguments=tuple(new_arguments),
            old_configuration={"configuration": native_configuration},
            new_configuration={"configuration": new_configuration},
            snapshot_validation=validation,
            previous_paused=session.get("paused") is True,
            kind="forward",
        )
        client = MutagenClient(self.client.binary, action_planner=self.client.action_planner)
        audit_path = settings_path().with_name("session-replacement-audit.jsonl")
        self.pending_action = True

        def execute_replacement() -> ReplacementReceipt:
            audit = partial(append_replacement_audit, audit_path)
            return replace_non_project_mutagen_session(
                request, client, consent=True, audit=audit, kind="forward"
            )

        def replaced(receipt: ReplacementReceipt) -> None:
            if receipt.error:
                self.add_log(receipt.error)
            if not receipt.recovery_uncertain and (
                receipt.new_session_identifier or receipt.restored_session_identifier
            ):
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
            if receipt.recovery_uncertain:
                self.add_log(
                    translate_text(
                        "Replacement recovery remains pending; review Diagnostics.",
                        active_language(),
                    )
                )
            if receipt.verified and receipt.new_session_identifier:
                self.add_log(
                    f"Replaced exact forwarding session {session_identifier} with {receipt.new_session_identifier}."
                )
            else:
                self.add_log(
                    "Forward replacement did not verify. Restore session: "
                    + str(receipt.restored_session_identifier or "unverified")
                    + "; recovery uncertain: "
                    + str(receipt.recovery_uncertain)
                )
                SessionActionsMixin._warn_replacement_failure(self, receipt)
            self.refresh(force=True)

        SessionActionsMixin._submit_mutating_action(
            self,
            execute_replacement,
            replaced,
            lambda error: self.report_error(str(error)),
            lambda: setattr(self, "pending_action", False),
            plan_id=plan.plan_id,
        )

    def new_current_session(self: Any) -> None:
        page = self.pages.currentIndex()
        if page in (1, 2):
            self.create_session("sync" if page == 1 else "forward")

    def toggle_favorite(self: Any, kind: str) -> None:
        session = self.selected_session(kind)
        if not session:
            return
        identifier = str(session.get("identifier") or "")
        if not identifier:
            return
        try:
            path = settings_path()
            reviewed, revision = _load_reviewed_session_settings(path, self.conf, demo=self.demo)
            favorites = {key: set(ids) for key, ids in self.favorites.items()}
            if favorites != {key: set(ids) for key, ids in reviewed["favorites"].items()}:
                raise ConcurrentSettingsChange(_session_preferences_changed_message())
            favorite_ids = favorites[kind]
            if identifier in favorite_ids:
                favorite_ids.remove(identifier)
            else:
                favorite_ids.add(identifier)
            candidate = {**reviewed, "favorites": {key: sorted(ids) for key, ids in favorites.items()}}
            write_settings_if_unchanged(path, candidate, expected_sha256=revision)
        except ConcurrentSettingsChange:
            self.report_error(
                "Nastavení se změnilo. Načtěte je znovu před úpravou oblíbených relací."
                if active_language().startswith("cs")
                else "Settings changed. Reload them before editing session favorites."
            )
            return
        except OSError as exc:
            self.report_error(str(exc))
            return
        self.conf.clear()
        self.conf.update(candidate)
        self.favorites.clear()
        self.favorites.update(favorites)
        self._table_signatures.pop(kind, None)
        self._table_signatures.pop("dashboard", None)
        self.fill_table(
            self.sync_table if kind == "sync" else self.forward_table,
            self.snapshot.sync if kind == "sync" else self.snapshot.forward,
            kind,
        )
        self.filter_table(kind)
        self.refresh_detail(kind)

    def copy_session_id(self: Any, kind: str) -> None:
        sess = self.selected_session(kind)
        if sess:
            QApplication.clipboard().setText(str(sess.get("identifier", "")))
            self.add_log("Session identifier copied to clipboard")

    def export_session_json(self: Any, kind: str) -> None:
        sess = self.selected_session(kind)
        if not sess:
            return
        try:
            # A native file dialog may process newer polls or selection changes.
            # Export the session snapshot the operator chose, not a mutable row.
            payload = json.dumps(sess, indent=2, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            self.report_error(str(exc))
            return
        history = self.history
        history_path = history.path
        path, _ = QFileDialog.getSaveFileName(
            self,
            translate_text(
                "Export Session (may contain server names and paths)", active_language()
            ),
            "mutagen-session.json",
            translate_text("JSON (*.json)", active_language()),
        )
        if not path:
            return
        if getattr(self, "_shutdown_pending", False):
            return
        if self.history is not history or history.path != history_path:
            self._session_review_changed()
            return
        try:
            write_text_export(path, payload, history_path=history_path)
        except (OSError, ValueError) as exc:
            self.report_error(str(exc))
            return
        self.add_log("Session JSON export complete")

    def copy_session_paths(self: Any, kind: str) -> None:
        sess = self.selected_session(kind)
        if not sess:
            return
        def copy_address(value: Any) -> str:
            if isinstance(value, str):
                return value if value.strip() else ""
            if not isinstance(value, Mapping):
                return ""
            raw = value.get("raw")
            fallback = raw if isinstance(raw, str) and raw.strip() else ""
            address = value.get("path" if kind == "sync" else "endpoint")
            if not isinstance(address, str) or not address.strip():
                return fallback
            protocol = str(value.get("protocol", 0)).lower()
            if protocol not in {"0", "local", "1", "ssh", "11", "docker"}:
                return fallback
            if protocol in {"1", "11", "ssh", "docker"}:
                host = value.get("host")
                user = value.get("user", "")
                if not isinstance(host, str) or not host.strip() or not isinstance(user, str):
                    return fallback
                if protocol in {"1", "ssh"}:
                    port = value.get("port", 0)
                    port_text = str(port)
                    if port and (
                        isinstance(port, bool)
                        or not port_text.isascii()
                        or not port_text.isdigit()
                        or len(port_text) > 5
                        or not 1 <= int(port_text) <= 65535
                    ):
                        return fallback
            return endpoint_text(dict(value), kind)

        first_key, second_key = ("alpha", "beta") if kind == "sync" else ("source", "destination")
        first = copy_address(sess.get(first_key))
        second = copy_address(sess.get(second_key))
        separator = " <-> " if kind == "sync" else " -> "
        text = f"{first}{separator}{second}" if first and second else (first or second)
        if text:
            QApplication.clipboard().setText(text)
            if hasattr(self, "statusBar") and self.statusBar():
                self.statusBar().showMessage(
                    translate_text("Copied endpoint paths to clipboard", active_language()),
                    3000,
                )

    def open_current_session_menu(self: Any, kind: str) -> None:
        table = self.sync_table if kind == "sync" else self.forward_table
        index = table.currentIndex()
        if not index.isValid() or table.isRowHidden(index.row()):
            return
        name_index = index.siblingAtColumn(0)
        table.scrollTo(name_index)
        self.session_context_menu(kind, table.visualRect(name_index).center())

    def _reviewed_session(
        self: Any, kind: str, identifier: str, client: Any, binary: str, planner: Any
    ) -> dict[str, Any] | None:
        if (
            getattr(self, "_shutdown_pending", False)
            or self.client is not client
            or self.client.binary != binary
            or self.action_planner is not planner
        ):
            return None
        current = self.selected_session(kind)
        return current if current and current.get("identifier") == identifier else None

    def _session_review_changed(self: Any) -> None:
        self.report_error(
            "Výběr relace nebo kontext akce se změnil. Zkontrolujte akci znovu."
            if active_language().startswith("cs")
            else "Session selection or action context changed. Review the action again."
        )

    def session_context_menu(self: Any, kind: str, point: QPoint) -> None:
        table = self.sync_table if kind == "sync" else self.forward_table
        if hasattr(table, "indexAt"):
            index = table.indexAt(point)
            if not index.isValid():
                return
            row = index.row()
        elif hasattr(table, "itemAt"):
            item = table.itemAt(point)
            if not item:
                return
            row = item.row() if callable(item.row) else item.row
        else:
            return
        table.selectRow(row)
        if hasattr(self, "on_select"):
            self.on_select(kind)
        sess = self.selected_session(kind)
        identifier = sess.get("identifier") if sess else None
        if not isinstance(identifier, str) or not identifier:
            return
        source_client = self.client
        source_binary = source_client.binary
        source_planner = self.action_planner
        reviewed_binary = self.snapshot.binary
        reviewed_paused = bool(sess.get("paused"))
        reviewed_registration = self.snapshot.registration
        reviewed_favorite = identifier in self.favorites[kind]

        def invoke(callback: Any, *, review: str = "") -> None:
            current = self._reviewed_session(
                kind, identifier, source_client, source_binary, source_planner
            )
            index = table.currentIndex()
            if (
                current is None
                or self.snapshot.binary != reviewed_binary
                or not index.isValid()
                or table.isRowHidden(index.row())
                or not table.selectionModel().hasSelection()
                or (
                    review == "favorite"
                    and (identifier in self.favorites[kind]) != reviewed_favorite
                )
                or (
                    review in {"pause", "startup"}
                    and bool(current.get("paused")) != reviewed_paused
                )
                or (review == "startup" and self.snapshot.registration != reviewed_registration)
                or (
                    review in {"pause", "startup", "command"}
                    and (
                        self.demo
                        or self.pending_action
                        or not source_binary
                        or reviewed_binary != source_binary
                    )
                )
            ):
                if not getattr(self, "_shutdown_pending", False):
                    self._session_review_changed()
                return
            callback()

        menu = QMenu(table)
        favorite_text = (
            "★ Remove from Favorites" if reviewed_favorite else "☆ Add to Favorites"
        )
        menu.addAction(
            translate_text(favorite_text, active_language()),
            lambda: invoke(lambda: self.toggle_favorite(kind), review="favorite"),
        )
        menu.addAction(
            translate_text("Copy ID", active_language()),
            lambda: invoke(lambda: self.copy_session_id(kind)),
        )
        if hasattr(self, "statusBar") and hasattr(self, "copy_session_paths"):
            menu.addAction(
                translate_text("Copy Path / Endpoints", active_language()),
                lambda: invoke(lambda: self.copy_session_paths(kind)),
            )
        menu.addAction(
            translate_text("Export JSON", active_language()) + "…",
            lambda: invoke(lambda: self.export_session_json(kind)),
        )
        if hasattr(self, "open_troubleshooter"):
            menu.addAction(
                translate_text("Troubleshoot…", active_language()),
                lambda: invoke(lambda: self.open_troubleshooter(identifier)),
            )
        if not self.demo and not self.pending_action:
            menu.addSeparator()
            if reviewed_paused:
                menu.addAction(
                    translate_text("Resume", active_language()),
                    lambda: invoke(lambda: self.session_action(kind, "resume"), review="pause"),
                )
            else:
                menu.addAction(
                    translate_text("Pause", active_language()),
                    lambda: invoke(lambda: self.session_action(kind, "pause"), review="pause"),
                )
            if kind == "sync":
                menu.addAction(
                    translate_text("Sync Now", active_language()),
                    lambda: invoke(lambda: self.session_action(kind, "flush"), review="command"),
                )
                if reviewed_registration in _REGISTRATION_CAN_BE_CONFIGURED:
                    startup_text = (
                        "Disable Start at Sign-In (Pause)"
                        if reviewed_registration == "registered" and not reviewed_paused
                        else "Enable Start at Sign-In"
                    )
                    menu.addAction(
                        translate_text(startup_text, active_language()),
                        lambda: invoke(self.toggle_sync_startup, review="startup"),
                    )
        menu.exec(table.viewport().mapToGlobal(point))

    def bulk_action(self: Any, kind: str, action: str, scope: str = "all") -> None:
        if self.demo:
            QMessageBox.information(
                self,
                translate_text("Demo", active_language()),
                translate_text("Actions are disabled in demo mode.", active_language()),
            )
            return
        if self.pending_action:
            return
        if (
            scope != "all"
            and hasattr(self, "server_selector")
            and self.server_selector.currentData() == "__unavailable__"
        ):
            QMessageBox.warning(
                self,
                translate_text("Group Unavailable", active_language()),
                translate_text(
                    "Previously selected group is no longer available. Explicitly choose a group or All Sessions before running actions.",
                    active_language(),
                ),
            )
            return
        source_client = self.client
        source_binary = source_client.binary
        source_planner = self.action_planner
        source_scope = self.server_selector.currentData() if scope != "all" else None
        reviewed_binary = self.snapshot.binary
        context_message = "Mutagen action context changed during preflight. Review it again."

        def binding_current() -> bool:
            # This plain-object check is also safe at the worker boundary;
            # never access a Qt selector from that worker.
            return (
                not self.demo
                and not getattr(self, "_shutdown_pending", False)
                and self.client is source_client
                and self.client.binary == source_binary
                and self.action_planner is source_planner
            )

        candidates = self.server_targets(kind, scope)
        if action == "flush" or action == "pause":
            candidates = [s for s in candidates if not s.get("paused")]
        elif action == "resume":
            candidates = [
                s
                for s in candidates
                if s.get("paused") or classify(s, kind)[0] in ("error", "idle")
            ]
        ids = [str(s.get("identifier") or "") for s in candidates]
        ids = list(dict.fromkeys(identifier for identifier in ids if identifier))
        if not ids:
            QMessageBox.information(
                self,
                translate_text("No Sessions", active_language()),
                translate_text("No eligible sessions for this action.", active_language()),
            )
            return
        if len(ids) > BULK_OPERATION_LIMIT:
            QMessageBox.warning(
                self,
                translate_text("Limit Exceeded", active_language()),
                translate_text(
                    "There are {count} eligible sessions. The bulk action limit is {limit}. Choose a smaller group on Servers or act on one session at a time.",
                    active_language(),
                ).format(count=len(ids), limit=BULK_OPERATION_LIMIT),
            )
            return
        if not source_binary or reviewed_binary != source_binary or not binding_current():
            self.report_error(context_message)
            return
        reviewed_ids = tuple(ids)
        reviewed_id_set = set(reviewed_ids)
        candidates_by_id = {
            str(session.get("identifier") or ""): session
            for session in candidates
            if str(session.get("identifier") or "") in reviewed_id_set
        }
        preflight_fingerprint = session_preflight_fingerprint(
            [candidates_by_id[identifier] for identifier in reviewed_ids]
        )
        language = active_language()
        action_name = {
            "flush": "Sync now",
            "pause": "Pause",
            "resume": "Resume",
            "reset": "Reset session history",
            "terminate": "Terminate sessions",
        }[action]
        group_name = (
            translate_text("All Sessions", language)
            if scope == "all"
            else self.server_selector.currentText()
        )
        body = translate_text(
            "{action}\n\nScope: {scope}\nSessions affected: {count}", language
        ).format(action=translate_text(action_name, language), scope=group_name, count=len(ids))
        if scope == "all":
            body += "\n" + translate_text("Table filters do not change this scope.", language)
        action_spec = ACTION_SPECS.get(f"{kind}_{action}")
        if action_spec is not None:
            body += f"\n\n{translate_text(action_spec.description, language)} · {action_spec.risk}"
        if action == "flush":
            body += "\n\n" + translate_text(
                "This starts a sync cycle and does not wait for all transfers to finish.", language
            )
        if action in ("pause", "resume"):
            body += "\n\n" + translate_text(
                "This changes the current session status and their behavior at the daemon's next start.",
                language,
            )
        if action in ("reset", "terminate"):
            body += "\n\n" + translate_text(
                "This may change sync history or permanently terminate sessions.", language
            )
        preview_args = [kind, action]
        if kind == "sync" and action == "flush":
            preview_args.append("--skip-wait")
        preview_args.extend(ids)
        body += "\n\n" + translate_text("Exact session IDs:", language) + "\n" + "\n".join(ids)
        body += "\n\n" + translate_text("Command preview: {command}", language).format(
            command="mutagen " + " ".join(preview_args)
        )
        if action in ("reset", "terminate"):
            expected = "RESET" if action == "reset" else "TERMINATE"
            value, accepted = QInputDialog.getText(
                self,
                translate_text("Confirm Bulk Action", active_language()),
                body
                + "\n\n"
                + translate_text(
                    "To confirm this action for {count} sessions, type {expected}:",
                    active_language(),
                ).format(count=len(ids), expected=expected),
            )
            if not accepted or value.strip() != expected:
                return
        else:
            choice = QMessageBox.question(
                self,
                translate_text("Confirm Bulk Action", active_language()),
                body,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                return
        if (
            not binding_current()
            or self.pending_action
            or not source_binary
            or reviewed_binary != source_binary
            or self.snapshot.binary != source_binary
            or (scope != "all" and self.server_selector.currentData() != source_scope)
        ):
            self.report_error(context_message)
            return
        current_by_id = {
            str(session.get("identifier") or ""): session
            for session in self.server_targets(kind, scope)
            if str(session.get("identifier") or "") in reviewed_id_set
        }
        if set(current_by_id) != reviewed_id_set or session_preflight_fingerprint(
            [current_by_id[identifier] for identifier in reviewed_ids]
        ) != preflight_fingerprint:
            self.report_error(context_message)
            return

        try:
            client = MutagenClient(source_binary, action_planner=source_planner)
        except Exception as exc:
            self.report_error(str(exc))
            return
        if client.binary != source_binary or not binding_current() or self.pending_action:
            self.report_error(context_message)
            return
        self.pending_action = True
        self.add_log(f"Bulk action: {kind} {action} · {len(reviewed_ids)} explicit IDs")

        def execute() -> str:
            if not binding_current() or client.binary != source_binary:
                raise RuntimeError(context_message)
            return client.execute_many(
                kind,
                action,
                list(reviewed_ids),
                operator_consent=True,
                expected_preflight_fingerprint=preflight_fingerprint,
            )

        def success(output: str) -> None:
            self.add_log(f"Bulk action submitted: {action}, {len(reviewed_ids)} sessions")
            if output:
                self.add_log(output[:1000])

        def done() -> None:
            self.pending_action = False
            self.refresh(force=True)

        SessionActionsMixin._submit_mutating_action(
            self,
            execute,
            success,
            self.report_error,
            done,
        )

    def toggle_sync_startup(self: Any) -> None:
        """Native semantics: Mutagen persists paused/unpaused state across daemon restarts."""
        if (
            self.demo
            or self.pending_action
            or self.snapshot.registration not in _REGISTRATION_CAN_BE_CONFIGURED
        ):
            return
        session = self.selected_session("sync")
        if not session:
            return
        ident = session.get("identifier")
        if not isinstance(ident, str) or not ident:
            return
        source_client = self.client
        source_binary = source_client.binary
        source_planner = self.action_planner
        reviewed_registration = self.snapshot.registration
        reviewed_paused = bool(session.get("paused"))

        def still_current() -> bool:
            current = self._reviewed_session(
                "sync", ident, source_client, source_binary, source_planner
            )
            if (
                current is not None
                and not self.demo
                and not self.pending_action
                and bool(source_binary)
                and self.snapshot.binary == source_binary
                and self.snapshot.registration == reviewed_registration
                and bool(current.get("paused")) == reviewed_paused
            ):
                return True
            if not getattr(self, "_shutdown_pending", False):
                self._session_review_changed()
            return False

        if not still_current():
            return
        if not reviewed_paused:
            if reviewed_registration != "registered":
                answer = QMessageBox.question(
                    self,
                    translate_text("Enable Start at Sign-In?", active_language()),
                    translate_text(
                        "Register the Mutagen daemon to start at sign-in? This also affects other unpaused sessions.",
                        active_language(),
                    ),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer == QMessageBox.StandardButton.Yes and still_current():
                    self.run_command("daemon", "register")
                return
            choice = QMessageBox.question(
                self,
                translate_text("Turn Off Sync Start?", active_language()),
                translate_text(
                    "Turn off start at sign-in by pausing this session now? It will stay paused until you resume it.",
                    active_language(),
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice == QMessageBox.StandardButton.Yes and still_current():
                self.run_command("sync", "pause", target=ident)
            return
        needs_registration = reviewed_registration != "registered"
        if needs_registration:
            response = QMessageBox.question(
                self,
                translate_text("Register Mutagen Daemon Start?", active_language()),
                translate_text(
                    "For sessions to resume at sign-in, the Mutagen daemon itself must be registered. Registration also affects other unpaused sessions. Register the daemon and resume this sync now?",
                    active_language(),
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if response != QMessageBox.StandardButton.Yes:
                return
        if still_current():
            self.run_command("sync", "resume", target=ident, register_before=needs_registration)
