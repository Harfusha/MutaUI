"""Sync and forward session creation dialog."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from mutaui.adapters.settings import settings_path as _default_settings_path
from mutaui.services.connection_profiles import ConnectionProfile
from mutaui.services.ignore_presets import (
    IgnorePresetError,
    explain_ignore_path,
    format_ignore_layers,
    load_ignore_file,
    load_ignore_presets,
)
from mutaui.services.session_configuration import build_session_arguments
from mutaui.services.sync_configuration import (
    load_effective_forward_configuration,
    load_effective_sync_configuration,
    validate_sync_proposal,
)
from mutaui.services.sync_profiles import PROFILES
from mutaui.ui.ignore_rules import IgnoreConversionDialog
from mutaui.ui.localization import (
    set_localized_accessible_name,
    set_localized_placeholder,
    set_localized_text,
    set_localized_title,
    set_localized_tooltip,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.widgets.basic import (
    add_localized_item,
    add_localized_row,
    button,
    card,
    label,
    localized_checkbox,
    scroll_page,
    titled_dialog_layout,
)
from mutaui.ui.widgets.flow_layout import FlowLayout


def _text(text: str) -> str:
    return translate_text(text, active_language())


def _profile_has_socket_options(profile: ConnectionProfile) -> bool:
    return any(
        key.startswith(("source.socket.", "destination.socket.", "socket."))
        for key in profile.defaults
    )


_SAVED_DETECTION = "saved-profile-detection"
_DETECTION_FIELDS = {
    "watch.mode": ("--watch-mode", "Watch mode"),
    "watch.pollingInterval": ("--watch-polling-interval", "Polling interval"),
    "scanMode": ("--scan-mode", "Scan mode"),
}


class SessionDialog(QDialog):
    def __init__(
        self,
        kind: str,
        parent: QWidget | None = None,
        default_profile: str = "default",
        ui_mode: str = "basic",
        executable: str = "mutagen",
        saved_profiles: tuple[ConnectionProfile, ...] = (),
        initial_path: str | None = None,
        settings_file: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.kind = kind
        self.ui_mode = ui_mode if ui_mode in {"basic", "advanced"} else "basic"
        self.executable = executable or "mutagen"
        self.settings_file = settings_file or _default_settings_path()
        self.default_profile = default_profile
        self.default_sync_mode = "two-way-safe"
        title = "New Sync" if kind == "sync" else "New Forward"
        set_localized_title(self, title)
        self.setMinimumSize(360, 360)
        available = self.screen().availableGeometry()
        window_width = parent.window().width() if parent is not None else 740
        self.resize(
            min(740, window_width, available.width() - 48), min(720, available.height() - 72)
        )
        outer = titled_dialog_layout(self, title)
        body = QWidget()
        body.setObjectName("scrollbody")
        box = QVBoxLayout(body)
        box.setSpacing(14)
        box.setContentsMargins(0, 0, 10, 0)
        self.form_scroll = scroll_page(body)
        outer.addWidget(self.form_scroll, 1)

        def add_section(title: str) -> QVBoxLayout:
            frame, section = card()
            heading = label(title, size=15, bold=True)
            heading.setWordWrap(True)
            section.addWidget(heading)
            box.addWidget(frame)
            return section

        def add_form(section: QVBoxLayout) -> QFormLayout:
            form = QFormLayout()
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            form.setVerticalSpacing(10)
            section.addLayout(form)
            return form

        endpoints = add_section("Endpoints")
        endpoint_hint = label(
            "Choose both locations to synchronize. ALPHA and BETA identify endpoints, not direction. Choose a sync mode below to set direction. Either can be local, SSH, or Docker."
            if kind == "sync"
            else "The source listens for connections and sends traffic to the destination.",
            muted=True,
        )
        endpoint_hint.setWordWrap(True)
        endpoints.addWidget(endpoint_hint)
        form = add_form(endpoints)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.name = QLineEdit()
        set_localized_placeholder(self.name, "e.g. my-project")
        self.a = QLineEdit()
        self.b = QLineEdit()
        for field in (self.name, self.a, self.b):
            field.setClearButtonEnabled(True)
        self.socket_overwrite_source: QComboBox | None = None
        self.socket_overwrite_destination: QComboBox | None = None
        self.socket_owner_source: QLineEdit | None = None
        self.socket_owner_destination: QLineEdit | None = None
        self.socket_group_source: QLineEdit | None = None
        self.socket_group_destination: QLineEdit | None = None
        self.socket_permission_source: QLineEdit | None = None
        self.socket_permission_destination: QLineEdit | None = None
        self.socket_section: QWidget | None = None
        self._saved_detection_flags: tuple[str, ...] = ()
        self._unapplied_profile_keys: tuple[str, ...] = ()
        self.unapplied_profile_notice: QLabel | None = None
        self.use_supported_profile_fields: QCheckBox | None = None
        matching_profiles = [profile for profile in saved_profiles if profile.kind == kind]
        self.connection_profile = None
        if matching_profiles:
            self.connection_profile = QComboBox()
            add_localized_item(self.connection_profile, "No saved profile", None)
            for profile in matching_profiles:
                prefix = "★ " if profile.favorite else ""
                tags = f" · {', '.join(profile.tags)}" if profile.tags else ""
                self.connection_profile.addItem(prefix + profile.name + tags, profile)
            add_localized_row(form, "Connection Profile", self.connection_profile)
            if kind == "sync":
                self.unapplied_profile_notice = label("", muted=True)
                self.unapplied_profile_notice.setWordWrap(True)
                self.unapplied_profile_notice.setTextFormat(Qt.TextFormat.PlainText)
                self.unapplied_profile_notice.hide()
                self.use_supported_profile_fields = localized_checkbox(
                    "Use only supported settings"
                )
                self.use_supported_profile_fields.hide()
                form.addRow(self.unapplied_profile_notice)
                form.addRow(self.use_supported_profile_fields)
        if kind == "sync":
            set_localized_placeholder(self.a, "C:\\Projects\\web")
            set_localized_tooltip(
                self.a,
                "ALPHA: local or remote path.\nSSH: user@host:/path  |  Docker: docker://name/path",
            )
            set_localized_placeholder(self.b, "user@server:/var/www/web")
            set_localized_tooltip(
                self.b,
                "BETA: the second sync endpoint. Mutagen synchronizes the contents of both directories.",
            )
        else:
            set_localized_placeholder(self.a, "tcp:localhost:8080")
            set_localized_tooltip(
                self.a,
                "Source: local address where forwarding will listen.\nExample: tcp:localhost:8080",
            )
            set_localized_placeholder(self.b, "docker://web:tcp:localhost:8080")
            set_localized_tooltip(
                self.b, "Destination: remote address to which traffic is forwarded (SSH or Docker)."
            )
        rowa = QHBoxLayout()
        rowa.setSpacing(8)
        rowa.addWidget(self.a)
        if kind == "sync":
            browse_alpha = button("Browse…", self.browse_alpha)
            set_localized_accessible_name(browse_alpha, "Browse ALPHA folder")
            set_localized_tooltip(browse_alpha, "Browse ALPHA folder")
            rowa.addWidget(browse_alpha)
        source_label = "Endpoint A (ALPHA)" if kind == "sync" else "Listening address"
        set_localized_accessible_name(self.a, source_label)
        add_localized_row(form, source_label, rowa)
        destination_label = "Endpoint B (BETA)" if kind == "sync" else "Destination address"
        set_localized_accessible_name(self.b, destination_label)
        if kind == "sync":
            rowb = QHBoxLayout()
            rowb.setSpacing(8)
            rowb.addWidget(self.b)
            browse_beta = button("Browse…", self.browse_beta)
            set_localized_accessible_name(browse_beta, "Browse BETA folder")
            set_localized_tooltip(browse_beta, "Browse BETA folder")
            rowb.addWidget(browse_beta)
            add_localized_row(form, destination_label, rowb)
        else:
            add_localized_row(form, destination_label, self.b)
        add_localized_row(form, "Name", self.name)
        options = add_section("Sync options" if kind == "sync" else "Forwarding options")
        form = add_form(options)
        self.pause = localized_checkbox("Start paused")
        set_localized_text(self.pause, "Start paused", czech="Začít pozastaveně")
        set_localized_tooltip(self.pause, "Start the session manually with Resume.")
        if kind == "forward":
            form.addRow(self.pause)
        if kind == "forward" and (
            self.ui_mode == "advanced"
            or any(_profile_has_socket_options(p) for p in matching_profiles)
        ):
            socket_content = add_section("Unix socket options")
            self.socket_section = socket_content.parentWidget()
            if self.ui_mode == "basic":
                notice = label(
                    "This profile supplies Unix socket settings. Review them before creating the session.",
                    muted=True,
                )
                notice.setWordWrap(True)
                socket_content.addWidget(notice)
                if self.socket_section is not None:
                    self.socket_section.hide()
            socket_form = add_form(socket_content)
            socket_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            self.socket_overwrite_source = QComboBox()
            add_localized_item(self.socket_overwrite_source, "Leave existing entry", "leave")
            add_localized_item(
                self.socket_overwrite_source, "Overwrite existing entry", "overwrite"
            )
            self.socket_overwrite_destination = QComboBox()
            add_localized_item(self.socket_overwrite_destination, "Leave existing entry", "leave")
            add_localized_item(
                self.socket_overwrite_destination, "Overwrite existing entry", "overwrite"
            )
            self.socket_owner_source = QLineEdit()
            self.socket_owner_destination = QLineEdit()
            self.socket_group_source = QLineEdit()
            self.socket_group_destination = QLineEdit()
            self.socket_permission_source = QLineEdit()
            self.socket_permission_destination = QLineEdit()
            for control in (self.socket_owner_source, self.socket_owner_destination):
                set_localized_placeholder(control, "Optional socket owner")
            for control in (self.socket_group_source, self.socket_group_destination):
                set_localized_placeholder(control, "Optional socket group")
            for control in (self.socket_permission_source, self.socket_permission_destination):
                set_localized_placeholder(control, "Optional octal mode, e.g. 0600")
            add_localized_row(
                socket_form, "Source socket overwrite mode", self.socket_overwrite_source
            )
            add_localized_row(
                socket_form, "Destination socket overwrite mode", self.socket_overwrite_destination
            )
            add_localized_row(socket_form, "Source socket owner", self.socket_owner_source)
            add_localized_row(
                socket_form, "Destination socket owner", self.socket_owner_destination
            )
            add_localized_row(socket_form, "Source socket group", self.socket_group_source)
            add_localized_row(
                socket_form, "Destination socket group", self.socket_group_destination
            )
            add_localized_row(
                socket_form, "Source socket permission mode", self.socket_permission_source
            )
            add_localized_row(
                socket_form,
                "Destination socket permission mode",
                self.socket_permission_destination,
            )
            socket_note = label(
                "Socket flags are checked against the installed Mutagen CLI before creation. "
                "Remote endpoint support is validated by Mutagen. Leave preserves existing "
                "entries; overwrite requires high-risk typed confirmation.",
                muted=True,
            )
            socket_note.setWordWrap(True)
            socket_form.addRow(socket_note)
        self.mode = QComboBox()
        sync_modes = ["two-way-safe", "one-way-safe"]
        if self.ui_mode == "advanced":
            sync_modes = ["two-way-safe", "two-way-resolved", "one-way-safe", "one-way-replica"]
        self.mode.addItems(sync_modes)
        self.mode_descriptions = {
            "two-way-safe": (
                "Bidirectional: changes from ALPHA and BETA flow both ways. Conflicts that "
                "would discard unsynchronized data stay for manual resolution.",
                "Obousměrná synchronizace: změny z ALPHA i BETA se přenášejí na druhou stranu. "
                "Konflikty, jejichž automatické vyřešení by ztratilo nesynchronizovaná data, "
                "zůstávají k ručnímu vyřešení.",
            ),
            "two-way-resolved": (
                "Bidirectional: ALPHA wins every conflict, including when an ALPHA deletion "
                "overwrites a BETA change. BETA changes can be overwritten or deleted.",
                "Obousměrná synchronizace: ALPHA vyhrává každý konflikt, i když smazání na "
                "ALPHA přepíše změnu na BETA. Změny na BETA mohou být přepsány nebo smazány.",
            ),
            "one-way-safe": (
                "Only changes from ALPHA to BETA propagate. BETA-only content is preserved; "
                "conflicting BETA edits stay unresolved, while deletions of ALPHA content on "
                "BETA are restored from ALPHA.",
                "Přenášejí se jen změny z ALPHA na BETA. Obsah pouze na BETA zůstává; "
                "konfliktní úpravy na BETA se nevyřeší automaticky a smazaný obsah ALPHA se "
                "na BETA obnoví z ALPHA.",
            ),
            "one-way-replica": (
                "One-way ALPHA to BETA: BETA becomes an exact copy of ALPHA. Deletes BETA-only "
                "content and overwrites BETA changes.",
                "Jednosměrně z ALPHA na BETA: BETA bude přesnou kopií ALPHA. Smaže obsah jen na "
                "BETA a přepíše změny na BETA.",
            ),
        }
        self.mode_help = label("", muted=True)
        self.mode_help.setWordWrap(True)

        def update_mode_help(mode: str) -> None:
            english, czech = self.mode_descriptions[mode]
            set_localized_text(self.mode_help, english, czech=czech)

        self.mode.currentTextChanged.connect(update_mode_help)
        self.ignore = QPlainTextEdit()
        self.ignore.setMinimumHeight(140)
        self.ignore.setMaximumHeight(260)
        set_localized_placeholder(self.ignore, "One ignore pattern per line, e.g. node_modules")
        set_localized_tooltip(
            self.ignore,
            "File/directory patterns to ignore (glob, one per line).\nExamples: node_modules, *.log, .DS_Store, build/",
        )
        self.ignore_vcs = localized_checkbox("Ignore VCS folders")
        set_localized_text(self.ignore_vcs, "Ignore VCS folders", czech="Vynechat Git/SVN")
        self.ignore_vcs.setTristate(True)
        self.ignore_vcs.setCheckState(Qt.CheckState.PartiallyChecked)
        set_localized_tooltip(
            self.ignore_vcs,
            "Checked: ignore VCS directories. Unchecked: propagate them. Partially checked: inherit global and Mutagen defaults.",
        )
        if kind == "sync":
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            self.profile = QComboBox()
            for code, (title, _flags) in PROFILES.items():
                add_localized_item(self.profile, title, code)
            self.profile.setCurrentIndex(max(0, self.profile.findData(default_profile)))
            set_localized_tooltip(
                self.profile,
                "The profile controls how Mutagen watches for file changes when creating a session.\ninotify/FSEvents = native OS events (fast, low overhead).\nPolling = active checks — slower, but also works on network drives.",
            )
            add_localized_row(form, "File Change Detection", self.profile)
            self.profile_detection_detail = label("", muted=True)
            self.profile_detection_detail.setWordWrap(True)
            self.profile_detection_detail.hide()
            form.addRow(self.profile_detection_detail)
            self.profile.currentIndexChanged.connect(self._show_detection_details)
            add_localized_row(form, "Mode", self.mode)
            form.addRow(self.mode_help)
            update_mode_help(self.mode.currentText())
            form.addRow(self.pause)
            ignore_form = add_form(add_section("Ignore rules"))
            self.ignore_preset = QComboBox()
            self.ignore_presets = {
                "None": (),
                "Python": ("__pycache__/", "*.py[cod]", ".venv/", ".pytest_cache/"),
                "Node.js": ("node_modules/", "dist/"),
                "PHP / Composer": ("vendor/", "cache/", "*.log"),
                "JetBrains IDE": (".idea/",),
                "VS Code": (".vscode/",),
                "Temporary files and logs": ("*.tmp", "*.swp", "*.log", ".DS_Store", "Thumbs.db"),
                "IDE and logs": (".idea/", ".vscode/", "*.log", ".DS_Store"),
            }
            saved_ignores = load_ignore_presets(self.settings_file.with_name("ignore-presets.json"))
            if saved_ignores.valid:
                for preset in saved_ignores.presets:
                    title = preset.name
                    if title in self.ignore_presets:
                        title += " (custom)"
                    self.ignore_presets[title] = preset.patterns
            elif saved_ignores.warnings:
                self.ignore_store_warning = " ".join(saved_ignores.warnings)
            add_localized_item(self.ignore_preset, "No ignore preset", "None")
            self.ignore_preset.addItems([name for name in self.ignore_presets if name != "None"])
            set_localized_accessible_name(self.ignore_preset, "Ignore preset")
            self.ignore_preset.activated.connect(self.apply_ignore_preset)
            preset_row = FlowLayout()
            preset_row.addWidget(self.ignore_preset)
            import_button = button("Import rules…", self.import_ignore_file)
            set_localized_text(import_button, "Import rules…", czech="Import pravidel…")
            set_localized_tooltip(import_button, "Import .gitignore/.dockerignore…")
            preset_row.addWidget(import_button)
            preset_row.addWidget(button("Explain path…", self.explain_ignore))
            add_localized_row(ignore_form, "Ignore preset", preset_row)
            add_localized_row(ignore_form, "Ignore", self.ignore)
            ignore_form.addRow(self.ignore_vcs)
        review = add_section("Review and create")
        preview_button = button("Preview setup…", self.preview_effective_session_configuration)
        set_localized_text(preview_button, "Preview setup…", czech="Náhled nastavení…")
        review.addWidget(preview_button, alignment=Qt.AlignmentFlag.AlignLeft)
        preview_caption = "Exact CLI argument preview (JSON array; no shell parsing)"
        self.command_preview = QPlainTextEdit()
        self.command_preview.setReadOnly(True)
        self.command_preview.setFixedHeight(156)
        set_localized_accessible_name(self.command_preview, preview_caption)
        caption = label(preview_caption, muted=True)
        caption.setWordWrap(True)
        review.addWidget(caption)
        review.addWidget(self.command_preview)
        self.name.textChanged.connect(self.update_command_preview)
        self.a.textChanged.connect(self.update_command_preview)
        self.b.textChanged.connect(self.update_command_preview)
        self.pause.stateChanged.connect(lambda _state: self.update_command_preview())
        if kind == "sync":
            self.mode.currentIndexChanged.connect(self.update_command_preview)
            self.profile.currentIndexChanged.connect(self.update_command_preview)
            self.ignore_vcs.stateChanged.connect(lambda _state: self.update_command_preview())
            self.ignore.textChanged.connect(self.update_command_preview)
        elif self.socket_section is not None:
            for combo_control in (
                self.socket_overwrite_source,
                self.socket_overwrite_destination,
            ):
                if combo_control is not None:
                    combo_control.currentIndexChanged.connect(self.update_command_preview)
            for text_control in (
                self.socket_owner_source,
                self.socket_owner_destination,
                self.socket_group_source,
                self.socket_group_destination,
                self.socket_permission_source,
                self.socket_permission_destination,
            ):
                if text_control is not None:
                    text_control.textChanged.connect(self.update_command_preview)
        if self.connection_profile is not None:
            self.connection_profile.currentIndexChanged.connect(self.apply_connection_profile)
        if initial_path:
            norm_path = initial_path.replace("/", "\\") if os.name == "nt" else initial_path
            self.a.setText(norm_path)
            if not self.name.text():
                folder_name = Path(initial_path).name
                if folder_name:
                    self.name.setText(folder_name)
        self._base_name = self.name.text()
        self._base_a = self.a.text()
        self._base_b = self.b.text()
        self._manual_profile_draft: dict[str, Any] | None = None
        self._profile_selection_generation = 0
        self.update_command_preview()
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        # Standard OK captions can be reset by Qt on a language change.
        review_button = button("Review session…", kind="primary")
        controls.addButton(review_button, QDialogButtonBox.ButtonRole.AcceptRole)
        self.review_session_button = review_button
        set_localized_text(controls.button(QDialogButtonBox.StandardButton.Cancel), "Cancel")
        controls.accepted.connect(self.validate)
        controls.rejected.connect(self.reject)
        if self.use_supported_profile_fields is not None:
            self.use_supported_profile_fields.toggled.connect(self._update_profile_review)
        outer.addWidget(controls)
        for field_label in body.findChildren(QLabel):
            field_label.setWordWrap(True)
        for combo in body.findChildren(QComboBox):
            combo.setMinimumContentsLength(12)
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
        (self.b if initial_path else self.a).setFocus()

    def browse_alpha(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, translate_text("Choose Local Directory", active_language())
        )
        if selected:
            self.a.setText(selected.replace("/", "\\") if os.name == "nt" else selected)

    def browse_beta(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, translate_text("Choose Local Directory", active_language())
        )
        if selected:
            self.b.setText(selected.replace("/", "\\") if os.name == "nt" else selected)

    def apply_ignore_preset(self, index: int) -> None:
        name = self.ignore_preset.itemData(index) or self.ignore_preset.itemText(index)
        preset = self.ignore_presets.get(name, ())
        if not preset:
            return
        existing = self.ignore.toPlainText().splitlines()
        self.ignore.setPlainText("\n".join([*existing, *preset]))

    def import_ignore_file(self) -> None:
        source, _ = QFileDialog.getOpenFileName(
            self,
            translate_text("Import Ignore Rules", active_language()),
            str(Path.cwd()),
            translate_text(
                "Ignore files (.gitignore .dockerignore);;All files (*)", active_language()
            ),
        )
        if not source:
            return
        path = Path(source)
        source_format: Literal["gitignore", "dockerignore"] = (
            "dockerignore" if path.name == ".dockerignore" else "gitignore"
        )
        try:
            preview = load_ignore_file(path, source_format=source_format)
        except (OSError, IgnorePresetError) as exc:
            QMessageBox.warning(
                self,
                translate_text("Ignore Import", active_language()),
                translate_text("Could not read ignore rules: {error}", active_language()).format(
                    error=translate_text(str(exc), active_language())
                ),
            )
            return
        dialog = IgnoreConversionDialog(preview, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        patterns = dialog.selected_patterns()
        if not patterns:
            return
        existing = self.ignore.toPlainText().splitlines()
        self.ignore.setPlainText("\n".join([*existing, *patterns]))

    def explain_ignore(self) -> None:
        path, accepted = QInputDialog.getText(
            self,
            translate_text("Explain Ignore Rules", active_language()),
            translate_text("Path relative to the sync root:", active_language()),
        )
        if not accepted:
            return
        try:
            global_preview = load_effective_sync_configuration(Path.home() / ".mutagen.yml", ())
            effective_preview = load_effective_sync_configuration(
                Path.home() / ".mutagen.yml", self.arguments()[:-2]
            )
            if not global_preview.valid or not effective_preview.valid:
                raise IgnorePresetError(global_preview.error or effective_preview.error)
            global_values = global_preview.as_mapping()
            effective_values = effective_preview.as_mapping()
            global_rules = tuple(global_values.get("ignore.paths", ()))
            vcs_rules = (".git/", ".svn/", ".hg/", ".bzr/", "_darcs/")
            vcs_origin = effective_preview.origin_for("ignore.vcs")
            if effective_values.get("ignore.vcs") is True and vcs_origin == "global config":
                global_rules += vcs_rules
            project_rules: tuple[str, ...] = ()
            session_rules = tuple(self.ignore.toPlainText().splitlines())
            if effective_values.get("ignore.vcs") is True and vcs_origin == "command line":
                session_rules += vcs_rules
            result = explain_ignore_path(
                path,
                global_rules=global_rules,
                project_rules=project_rules,
                session_rules=session_rules,
            )
        except IgnorePresetError as exc:
            QMessageBox.warning(
                self,
                translate_text("Ignore Preview", active_language()),
                translate_text(
                    "Could not explain this ignore path: {error}", active_language()
                ).format(error=exc),
            )
            return
        status = (
            "Known rules indicate ignored" if result.ignored else "Known rules indicate not ignored"
        )
        matched = (
            f"\nLast matching rule: {result.matched_rule} ({result.scope})"
            if result.matched_rule
            else "\nNo rule matched."
        )
        QMessageBox.information(
            self,
            translate_text("Ignore Preview", active_language()),
            f"{status}{matched}\n\n"
            f"{format_ignore_layers(global_rules=global_rules, project_rules=project_rules, session_rules=session_rules, annotate=True)}"
            "\n\nNative project defaults are not selected here. Built-in defaults are not enumerated.\n"
            f"{result.note}",
        )

    def preview_effective_session_configuration(self) -> None:
        config_path = Path.home() / ".mutagen.yml"
        if self.kind == "sync":
            preview = load_effective_sync_configuration(config_path, self.arguments()[:-2])
            details = (
                "New standalone sync only. Global defaults precede CLI options; ignore paths append.",
                "Built-in defaults and unselected native project defaults are not enumerated.",
            )
        else:
            preview = load_effective_forward_configuration(config_path, self.arguments()[:-2])
            details = (
                "New standalone forward only. Global defaults precede CLI options.",
                "Built-in defaults are not enumerated.",
            )
        if not preview.valid:
            QMessageBox.warning(
                self,
                translate_text("Effective Configuration", active_language()),
                preview.error,
            )
            return
        summary = [
            f"{translate_text('Global source', active_language())}: {preview.source_path}",
            " ".join(translate_text(detail, active_language()) for detail in details),
        ]
        values = [
            f"{key} = {json.dumps(value, ensure_ascii=False)}  [{origin}]"
            for key, value, origin in preview.values
        ]
        summary.append(
            "\n".join(values)
            or translate_text("No explicit global or CLI configuration values.", active_language())
        )
        QMessageBox.information(
            self,
            translate_text("Effective Configuration", active_language()),
            "\n\n".join(summary),
        )

    def apply_connection_profile(self, *_args: object) -> None:
        if self.connection_profile is None:
            return
        self._profile_selection_generation = getattr(self, "_profile_selection_generation", 0) + 1
        if hasattr(self, "_reviewed_creation"):
            self._reviewed_creation = None
        previous_batch = getattr(self, "_applying_connection_profile", False)
        self._applying_connection_profile = True
        try:
            self._apply_connection_profile_values()
        finally:
            self._applying_connection_profile = previous_batch
            if not previous_batch:
                self.update_command_preview()

    def _capture_manual_profile_draft(self) -> dict[str, Any]:
        draft: dict[str, Any] = {
            "name": self.name.text(),
            "alpha": self.a.text(),
            "beta": self.b.text(),
        }
        if self.kind == "sync":
            draft.update(
                mode=self.mode.currentText(),
                ignore=self.ignore.toPlainText(),
                ignore_vcs=self.ignore_vcs.checkState(),
                detection=self.profile.currentData(),
            )
        elif self.socket_section is not None:
            draft["socket_modes"] = tuple(
                ctrl.currentData() if ctrl is not None else None
                for ctrl in (self.socket_overwrite_source, self.socket_overwrite_destination)
            )
            draft["socket_text"] = tuple(
                ctrl.text() if ctrl is not None else ""
                for ctrl in (
                    self.socket_owner_source,
                    self.socket_owner_destination,
                    self.socket_group_source,
                    self.socket_group_destination,
                    self.socket_permission_source,
                    self.socket_permission_destination,
                )
            )
        return draft

    def _restore_manual_profile_draft(self, draft: Mapping[str, Any]) -> None:
        self.name.setText(draft["name"])
        self.a.setText(draft["alpha"])
        self.b.setText(draft["beta"])
        if self.kind == "sync":
            self.mode.setCurrentText(draft["mode"])
            self.ignore.setPlainText(draft["ignore"])
            self.ignore_vcs.setCheckState(draft["ignore_vcs"])
            self._apply_saved_detection({})
            index = self.profile.findData(draft["detection"])
            if index >= 0:
                self.profile.setCurrentIndex(index)
            # Template-specific unapplied-settings acknowledgement is never a draft value.
            self._show_unapplied_profile_defaults({}, set())
        elif self.socket_section is not None:
            for ctrl, value in zip(
                (self.socket_overwrite_source, self.socket_overwrite_destination),
                draft["socket_modes"],
                strict=True,
            ):
                if ctrl is not None:
                    ctrl.setCurrentIndex(max(0, ctrl.findData(value)))
            for ctrl, value in zip(
                (
                    self.socket_owner_source,
                    self.socket_owner_destination,
                    self.socket_group_source,
                    self.socket_group_destination,
                    self.socket_permission_source,
                    self.socket_permission_destination,
                ),
                draft["socket_text"],
                strict=True,
            ):
                if ctrl is not None:
                    ctrl.setText(value)

    def _apply_connection_profile_values(self) -> None:
        if self.connection_profile is None:
            return
        profile = self.connection_profile.currentData()
        manual = getattr(self, "_manual_profile_draft", None)
        if isinstance(profile, ConnectionProfile) and manual is None:
            self._manual_profile_draft = self._capture_manual_profile_draft()
        if self.socket_section is not None and self.ui_mode == "basic":
            self.socket_section.setVisible(
                isinstance(profile, ConnectionProfile) and _profile_has_socket_options(profile)
            )
        if not isinstance(profile, ConnectionProfile):
            if manual is not None:
                self._restore_manual_profile_draft(manual)
                self._manual_profile_draft = None
                return
            self.name.setText(self._base_name)
            self.a.setText(self._base_a)
            self.b.setText(self._base_b)
            if self.kind == "sync":
                self.mode.setCurrentText(self.default_sync_mode)
                self.ignore.setPlainText("")
                self.ignore_vcs.setCheckState(Qt.CheckState.PartiallyChecked)
                self._apply_saved_detection({})
                self._show_unapplied_profile_defaults({}, set())
            elif self.socket_section is not None:
                if self.socket_overwrite_source is not None:
                    self.socket_overwrite_source.setCurrentIndex(0)
                if self.socket_overwrite_destination is not None:
                    self.socket_overwrite_destination.setCurrentIndex(0)
                for ctrl in (
                    self.socket_owner_source,
                    self.socket_owner_destination,
                    self.socket_group_source,
                    self.socket_group_destination,
                    self.socket_permission_source,
                    self.socket_permission_destination,
                ):
                    if ctrl is not None:
                        ctrl.setText("")
            return
        self.name.setText(profile.name)
        self.a.setText(profile.endpoint_a)
        self.b.setText(profile.endpoint_b)
        if self.kind == "sync":
            defaults = profile.defaults
            applied: set[str] = set()
            mode = defaults.get("mode")
            if isinstance(mode, str) and self.mode.findText(mode) >= 0:
                self.mode.setCurrentText(mode)
                applied.add("mode")
            else:
                self.mode.setCurrentText(self.default_sync_mode)
            ignore_paths = defaults.get("ignore.paths")
            if isinstance(ignore_paths, (list, tuple)) and all(
                isinstance(item, str)
                and item
                and item == item.strip()
                and len(item.splitlines()) == 1
                and "\x00" not in item
                for item in ignore_paths
            ):
                self.ignore.setPlainText("\n".join(ignore_paths))
                applied.add("ignore.paths")
            else:
                self.ignore.setPlainText("")
            ignore_vcs = defaults.get("ignore.vcs")
            if isinstance(ignore_vcs, bool):
                self.ignore_vcs.setChecked(ignore_vcs)
                applied.add("ignore.vcs")
            else:
                self.ignore_vcs.setCheckState(Qt.CheckState.PartiallyChecked)
            applied.update(self._apply_saved_detection(defaults))
            self._show_unapplied_profile_defaults(defaults, applied)
        elif self.socket_section is not None:
            defaults = profile.defaults
            for side, combo, owner_ctrl, group_ctrl, perm_ctrl in (
                (
                    "source",
                    self.socket_overwrite_source,
                    self.socket_owner_source,
                    self.socket_group_source,
                    self.socket_permission_source,
                ),
                (
                    "destination",
                    self.socket_overwrite_destination,
                    self.socket_owner_destination,
                    self.socket_group_destination,
                    self.socket_permission_destination,
                ),
            ):
                side_overwrite = defaults.get(
                    f"{side}.socket.overwriteMode", defaults.get("socket.overwriteMode", "leave")
                )
                if combo is not None:
                    combo_idx = combo.findData(side_overwrite)
                    combo.setCurrentIndex(max(0, combo_idx))
                if owner_ctrl is not None:
                    owner_ctrl.setText(str(defaults.get(f"{side}.socket.owner", "")))
                if group_ctrl is not None:
                    group_ctrl.setText(str(defaults.get(f"{side}.socket.group", "")))
                if perm_ctrl is not None:
                    perm_ctrl.setText(str(defaults.get(f"{side}.socket.permissionMode", "")))

    def _show_detection_details(self, *_args: object) -> None:
        self.profile_detection_detail.setVisible(self.profile.currentData() == _SAVED_DETECTION)

    def _apply_saved_detection(self, defaults: Mapping[str, Any]) -> set[str]:
        previous = self.profile.findData(_SAVED_DETECTION)
        if previous >= 0:
            self.profile.removeItem(previous)
        self._saved_detection_flags = ()
        default_index = max(0, self.profile.findData(self.default_profile))
        selected = {key: defaults[key] for key in _DETECTION_FIELDS if key in defaults}
        try:
            selected = {key: validate_sync_proposal(key, value) for key, value in selected.items()}
        except (ValueError, TypeError):
            self.profile.setCurrentIndex(default_index)
            return set()
        if not selected:
            self.profile.setCurrentIndex(default_index)
            return set()

        preset = None
        if "scanMode" not in selected:
            preset = {
                ("portable", None): "events",
                ("force-poll", 5): "fast_poll",
                ("force-poll", 20): "balanced_poll",
                ("force-poll", 60): "eco_poll",
                ("no-watch", None): "manual",
            }.get((selected.get("watch.mode"), selected.get("watch.pollingInterval")))
        if preset is not None and (index := self.profile.findData(preset)) >= 0:
            self.profile.setCurrentIndex(index)
            return set(selected)

        self._saved_detection_flags = tuple(
            f"{_DETECTION_FIELDS[key][0]}={value}" for key, value in selected.items()
        )

        def detail(language: str) -> str:
            return "; ".join(
                f"{translate_text(_DETECTION_FIELDS[key][1], language)}: {value}"
                + (" s" if key == "watch.pollingInterval" else "")
                for key, value in selected.items()
            )

        set_localized_text(self.profile_detection_detail, detail("en"), czech=detail("cs"))
        add_localized_item(self.profile, "Saved file detection settings", _SAVED_DETECTION)
        self.profile.setCurrentIndex(self.profile.count() - 1)
        return set(selected)

    def _show_unapplied_profile_defaults(
        self, defaults: Mapping[str, Any], applied: set[str]
    ) -> None:
        self._unapplied_profile_keys = tuple(key for key in defaults if key not in applied)
        if self.unapplied_profile_notice is None or self.use_supported_profile_fields is None:
            return
        any_unapplied = bool(self._unapplied_profile_keys)
        self.unapplied_profile_notice.setVisible(any_unapplied)
        self.use_supported_profile_fields.setChecked(False)
        self.use_supported_profile_fields.setVisible(any_unapplied)
        self._update_profile_review()
        if not any_unapplied:
            return
        notice = "Settings not applied by this wizard (including Advanced mode):"
        next_step = (
            "Keep them in a native Mutagen YAML project under Projects, "
            "or choose Use only supported settings to continue without them."
        )
        values = "\n".join(
            f"{key} = {json.dumps(defaults[key], ensure_ascii=False)}"
            for key in self._unapplied_profile_keys
        )
        set_localized_text(
            self.unapplied_profile_notice,
            f"{notice}\n{values}\n\n{next_step}",
            czech=f"{translate_text(notice, 'cs')}\n{values}\n\n{translate_text(next_step, 'cs')}",
        )

    def _update_profile_review(self, *_args: object) -> None:
        review_button = getattr(self, "review_session_button", None)
        if review_button is not None:
            review_button.setEnabled(
                not self._unapplied_profile_keys
                or bool(
                    self.use_supported_profile_fields
                    and self.use_supported_profile_fields.isChecked()
                )
            )

    def update_command_preview(self, *_args: object) -> None:
        if getattr(self, "_applying_connection_profile", False):
            return
        command = [self.executable, self.kind, "create", *self.arguments()]
        self.command_preview.setPlainText(json.dumps(command, ensure_ascii=False, indent=2))

    def endpoint_error(self, endpoint: str) -> str | None:
        value = endpoint.strip()
        if not value:
            return _text("Enter both endpoints.")
        if "\x00" in value or value.startswith("-"):
            return _text("Endpoint contains an invalid NUL or option-like value.")
        if self.kind == "sync":
            if value.startswith("ssh://"):
                return _text("Use Mutagen's native SSH form, such as user@host:/path.")
            if value.startswith("docker://") and not value.removeprefix("docker://").strip("/:"):
                return _text("Docker endpoint needs a container name or path.")
            # A bare user@host (even followed by a slash) remains ambiguous.
            # A path separator before '@' identifies an explicit local path,
            # including ./name@host, absolute paths and nested path components.
            if "@" in value and ":" not in value:
                before_at = value.split("@", 1)[0]
                if "/" not in before_at and "\\" not in before_at:
                    return _text(
                        "SSH endpoint needs a path after the host, for example user@host:/path."
                    )
            return None
        if value.startswith(("tcp:", "tcp4:", "tcp6:")):
            address = value.split(":", 1)[1]
            if ":" not in address:
                return _text("TCP endpoint needs a host and port, for example tcp:localhost:8080.")
            host, port = address.rsplit(":", 1)
            try:
                valid_port = 1 <= int(port) <= 65535
            except ValueError:
                valid_port = False
            if not host or not valid_port:
                return _text("TCP endpoint needs a host and a port from 1 to 65535.")
        elif value.startswith("unix:") and not value.removeprefix("unix:").strip():
            return _text("Unix socket endpoint needs a path.")
        elif value.startswith("unix:") and not self.local_unix_socket_supported():
            return _text("Unix sockets are unavailable on this local platform.")
        elif value.startswith("npipe:") and os.name != "nt":
            return _text("Windows named pipes are available only on Windows endpoints.")
        elif value.startswith("docker://") and not value.removeprefix("docker://").strip("/:"):
            return _text("Docker forwarding endpoint needs a container and address.")
        return None

    @staticmethod
    def local_unix_socket_supported() -> bool:
        if os.name == "posix":
            return True
        if sys.platform == "win32":
            try:
                return sys.getwindowsversion().build >= 17063
            except AttributeError:
                return False
        return False

    def forward_socket_error(self) -> str | None:
        if self.socket_overwrite_source is None:
            return None
        assert self.socket_overwrite_destination is not None
        assert self.socket_owner_source is not None
        assert self.socket_owner_destination is not None
        assert self.socket_group_source is not None
        assert self.socket_group_destination is not None
        assert self.socket_permission_source is not None
        assert self.socket_permission_destination is not None
        from mutaui.services.forward_configuration import validate_forward_proposal

        endpoints = {
            "source": (self.a.text().strip(), "source"),
            "destination": (self.b.text().strip(), "destination"),
        }
        fields = {
            "source": {
                "overwriteMode": self.socket_overwrite_source.currentData(),
                "owner": self.socket_owner_source.text().strip(),
                "group": self.socket_group_source.text().strip(),
                "permissionMode": self.socket_permission_source.text().strip(),
            },
            "destination": {
                "overwriteMode": self.socket_overwrite_destination.currentData(),
                "owner": self.socket_owner_destination.text().strip(),
                "group": self.socket_group_destination.text().strip(),
                "permissionMode": self.socket_permission_destination.text().strip(),
            },
        }
        from mutaui.services.forward_configuration import (
            is_unix_forward_endpoint,
            local_unix_socket_entry_type,
        )

        for side, (endpoint, field_side) in endpoints.items():
            values = fields[field_side]
            explicitly_configured = values["overwriteMode"] != "leave" or any(
                values[key] for key in ("owner", "group", "permissionMode")
            )
            if explicitly_configured and not is_unix_forward_endpoint(endpoint):
                return _text("Socket settings for {side} require a Unix socket endpoint.").format(
                    side=side.title()
                )
            if values["overwriteMode"] == "overwrite":
                entry_type = local_unix_socket_entry_type(endpoint)
                if entry_type == "directory":
                    return _text(
                        "A directory already exists at the local socket path; overwrite is blocked."
                    )
                if entry_type in {"unavailable", "special filesystem entry"}:
                    return _text(
                        "The local socket path cannot be safely inspected; overwrite is blocked."
                    )
            try:
                for key, value in values.items():
                    if key in {"owner", "group", "permissionMode"} and not value:
                        continue
                    validate_forward_proposal(f"{side}.socket.{key}", value)
            except ValueError as exc:
                return _text(str(exc))
        return None

    def validate(self) -> None:
        if (
            self._unapplied_profile_keys
            and self.use_supported_profile_fields is not None
            and not self.use_supported_profile_fields.isChecked()
        ):
            self.use_supported_profile_fields.setFocus()
            self.form_scroll.ensureWidgetVisible(self.use_supported_profile_fields)
            return
        for endpoint in (self.a, self.b):
            endpoint_message = self.endpoint_error(endpoint.text())
            if endpoint_message:
                QMessageBox.warning(
                    self, translate_text("Invalid Endpoint", active_language()), endpoint_message
                )
                endpoint.setFocus()
                self.form_scroll.ensureWidgetVisible(endpoint)
                return
        socket_message = self.forward_socket_error()
        if socket_message:
            QMessageBox.warning(
                self, translate_text("Invalid Socket Settings", active_language()), socket_message
            )
            return
        if self.kind == "forward" and any(
            control is not None and control.currentData() == "overwrite"
            for control in (self.socket_overwrite_source, self.socket_overwrite_destination)
        ):
            from mutaui.services.forward_configuration import local_unix_socket_entry_type

            overwrite_endpoints = ", ".join(
                f"{endpoint} ({translate_text(local_unix_socket_entry_type(endpoint) or 'remote path not inspected', active_language())})"
                for control, endpoint in (
                    (self.socket_overwrite_source, self.a.text().strip()),
                    (self.socket_overwrite_destination, self.b.text().strip()),
                )
                if control is not None and control.currentData() == "overwrite"
            )
            response = QMessageBox.warning(
                self,
                translate_text("Review Socket Overwrite", active_language()),
                translate_text(
                    "Socket overwrite may remove one existing file, symbolic link, or socket at {endpoint}. A directory is never removed.",
                    active_language(),
                ).format(endpoint=overwrite_endpoints)
                + "\n\n"
                + translate_text("Continue to the high-risk confirmation?", active_language()),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if response != QMessageBox.StandardButton.Yes:
                return
        if self.kind == "forward":
            from mutaui.services.forward_configuration import classify_forward_listener

            classification = classify_forward_listener(self.a.text().strip())
            if classification.warning_required:
                response = QMessageBox.warning(
                    self,
                    translate_text("Public Forwarding Listener", active_language()),
                    translate_text(
                        "This source binds outside loopback ({scope}): {desc}.\n\n"
                        "Traffic to the destination may be exposed publicly or to other network devices. Continue?",
                        active_language(),
                    ).format(
                        scope=classification.scope,
                        desc=translate_text(classification.description, active_language()),
                    ),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if response != QMessageBox.StandardButton.Yes:
                    return
        if self.kind == "sync":
            mode = self.mode.currentText()
            if mode in {"two-way-resolved", "one-way-replica"}:
                warning = (
                    "This mode resolves conflicts automatically with ALPHA as the winner. "
                    "Unmerged changes on BETA can be lost. Continue?"
                    if mode == "two-way-resolved"
                    else "This mode makes BETA an exact copy of ALPHA and can overwrite or delete "
                    "files on BETA that are not on ALPHA. Continue?"
                )
                response = QMessageBox.warning(
                    self,
                    translate_text("Risky Mode", active_language()),
                    translate_text(warning, active_language()),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if response != QMessageBox.StandardButton.Yes:
                    return
        self.accept()

    @property
    def backup_choice(self) -> str | None:
        return None

    def arguments(self) -> list[str]:
        ignore_state = self.ignore_vcs.checkState()
        profile = self.profile.currentData() if self.kind == "sync" else "default"
        return build_session_arguments(
            self.kind,
            name=self.name.text(),
            paused=self.pause.isChecked(),
            mode=self.mode.currentText(),
            profile="default" if profile == _SAVED_DETECTION else profile,
            detection_flags=self._saved_detection_flags if profile == _SAVED_DETECTION else None,
            ignore_vcs=(
                True
                if ignore_state == Qt.CheckState.Checked
                else False
                if ignore_state == Qt.CheckState.Unchecked
                else None
            ),
            ignore_patterns=self.ignore.toPlainText().splitlines(),
            alpha=self.a.text(),
            beta=self.b.text(),
            socket_options={
                "source": (
                    self.socket_overwrite_source.currentData()
                    if self.socket_overwrite_source is not None
                    else None,
                    self.socket_owner_source.text() if self.socket_owner_source is not None else "",
                    self.socket_group_source.text() if self.socket_group_source is not None else "",
                    self.socket_permission_source.text()
                    if self.socket_permission_source is not None
                    else "",
                ),
                "destination": (
                    self.socket_overwrite_destination.currentData()
                    if self.socket_overwrite_destination is not None
                    else None,
                    self.socket_owner_destination.text()
                    if self.socket_owner_destination is not None
                    else "",
                    self.socket_group_destination.text()
                    if self.socket_group_destination is not None
                    else "",
                    self.socket_permission_destination.text()
                    if self.socket_permission_destination is not None
                    else "",
                ),
            },
        )
