from __future__ import annotations

from functools import partial
from html import escape
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mutaui.projects.native_project import ProjectReference, ProjectStoreError, _reference_path_key
from mutaui.services.connection_profiles import ConnectionProfile
from mutaui.services.ignore_presets import IgnorePreset, preview_preset_import
from mutaui.services.portable_bundle import (
    PREFERENCE_KEYS,
    BundleLoad,
    _redact_endpoint,
    preview_profile_import,
)
from mutaui.services.portable_projects import preview_project_import
from mutaui.ui.localization import (
    announce_accessible_message,
    set_localized_accessible_name,
    set_localized_text,
    set_localized_title,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.settings_registry import HELP_BY_KEY
from mutaui.ui.widgets.basic import (
    add_localized_item,
    button,
    card,
    dialog_heading,
    label,
    scroll_page,
)


class PortableImportPreviewDialog(QDialog):
    """Review profiles, project bookmarks, presets and safe preferences before import."""

    def __init__(
        self,
        parent: QWidget | None,
        bundle: BundleLoad,
        existing_profiles: list[ConnectionProfile] | tuple[ConnectionProfile, ...],
        existing_ignores: list[IgnorePreset] | tuple[IgnorePreset, ...] = (),
        existing_projects: list[ProjectReference] | tuple[ProjectReference, ...] = (),
    ) -> None:
        super().__init__(parent)
        self.bundle = bundle
        self._existing_projects = tuple(existing_projects)
        self._project_paths: dict[str, str] = {}
        self._project_path_keys: dict[str, str] = {}
        self.project_preview = preview_project_import(
            bundle.data["items"]["project_references"], existing_projects
        )
        self.preview = preview_profile_import(bundle, existing_profiles)
        self.ignore_preview = preview_preset_import(
            bundle.data["items"]["ignore_presets"], existing_ignores
        )
        language = active_language()
        localized = partial(translate_text, language=language)
        set_localized_title(self, "Review Portable Import")
        self.resize(860, 560)
        layout = QVBoxLayout(self)
        summary, summary_layout = card()
        summary_layout.addWidget(dialog_heading("Import preview · no files changed yet"))
        summary_layout.addWidget(
            label(
                "Review each import action. Project references start skipped; choose a local file where needed. Import never runs project hooks or creates or edits Mutagen sessions.",
                muted=True,
            )
        )
        if bundle.warnings:
            warning = label("\n".join(map(localized, bundle.warnings)), bold=True)
            warning.setWordWrap(True)
            summary_layout.addWidget(warning)
        layout.addWidget(summary)
        tabs = QTabWidget(self)
        tabs.tabBar().setExpanding(False)

        def preview_table(
            rows: int,
            columns: tuple[str, ...],
            accessible_name: str,
            *,
            action_column: int | None = None,
        ) -> QTableWidget:
            table = QTableWidget(rows, len(columns), self)
            set_localized_accessible_name(table, accessible_name)
            table.setHorizontalHeaderLabels(list(map(localized, columns)))
            table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            table.setAlternatingRowColors(True)
            table.verticalHeader().hide()
            table.verticalHeader().setDefaultSectionSize(38)
            header = table.horizontalHeader()
            header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            header.setStretchLastSection(True)
            header.setSectionResizeMode(
                len(columns) - 2 if action_column is None else action_column,
                QHeaderView.ResizeMode.ResizeToContents,
            )
            return table

        self.table = preview_table(
            len(self.preview),
            ("Name", "Type", "Stable ID", "Import action", "Endpoints", "Reason"),
            "Portable profile preview table",
            action_column=3,
        )
        self.table.setColumnWidth(4, 225)
        self.table.horizontalHeaderItem(4).setToolTip(
            "Najeďte na hodnotu pro úplné endpointy, včetně stávajících při konfliktu."
            if language == "cs"
            else "Hover for full endpoints, including existing values on conflicts."
        )
        existing_by_id = {profile.id: profile for profile in existing_profiles}
        for row, item in enumerate(self.preview):
            self.table.setItem(row, 0, QTableWidgetItem(item.profile.name))
            self.table.setItem(row, 1, QTableWidgetItem(localized(item.profile.kind.title())))
            self.table.setItem(row, 2, _preview_item(item.profile.id))
            control = QComboBox()
            options = [("Create new", "create")]
            if item.action == "conflict":
                options.append(("Merge / replace same ID", "merge"))
            options.append(("Skip", "skip"))
            for title, value in options:
                add_localized_item(control, title, value)
            default = control.findData(
                "skip" if item.action in {"skip", "conflict"} else item.action
            )
            control.setCurrentIndex(max(0, default))
            reason = localized(item.reason)
            control.setToolTip(reason)
            control.setAccessibleName(f"{item.profile.name} · {localized('Import action')}")
            control.currentIndexChanged.connect(self._sync_apply_selection)
            self.table.setCellWidget(row, 3, control)
            existing = existing_by_id.get(item.profile.id) if item.action == "conflict" else None
            self.table.setItem(
                row, 4, _profile_endpoint_review_item(item.profile, existing, language)
            )
            self.table.setRowHeight(row, 108 if existing is not None else 58)
            self.table.setItem(row, 5, _preview_item(reason))
        if self.preview:
            tabs.addTab(self.table, localized("Connection Profiles"))
        else:
            self.table.hide()
        items = bundle.data["items"]
        prefs = items["preferences"]
        self.preference_checks: dict[str, QCheckBox] = {}
        if self.ignore_preview:
            self.ignore_table = preview_table(
                len(self.ignore_preview),
                ("Preset", "Ordered rules", "Import action", "Reason"),
                "Ignore preset preview table",
            )
            for row, preset_item in enumerate(self.ignore_preview):
                self.ignore_table.setItem(row, 0, QTableWidgetItem(preset_item.preset.name))
                self.ignore_table.setItem(
                    row, 1, _preview_item(" · ".join(preset_item.preset.patterns))
                )
                control = QComboBox()
                add_localized_item(control, "Create new", "create")
                if preset_item.action == "conflict":
                    add_localized_item(control, "Replace same ID", "merge")
                add_localized_item(control, "Skip", "skip")
                control.setCurrentIndex(
                    max(
                        0,
                        control.findData(
                            "skip"
                            if preset_item.action in {"skip", "conflict"}
                            else preset_item.action
                        ),
                    )
                )
                reason = localized(preset_item.reason)
                control.setToolTip(reason)
                control.setAccessibleName(
                    f"{preset_item.preset.name} · {localized('Import action')}"
                )
                control.currentIndexChanged.connect(self._sync_apply_selection)
                self.ignore_table.setCellWidget(row, 2, control)
                self.ignore_table.setItem(row, 3, _preview_item(reason))
            tabs.addTab(self.ignore_table, localized("Ignore Presets"))
        if self.project_preview:
            self.project_table = preview_table(
                len(self.project_preview),
                ("Name", "Local project file", "Choose file", "Import action", "Reason"),
                "Portable project reference preview table",
            )
            self.project_table.setColumnWidth(0, 150)
            self.project_table.setColumnWidth(1, 200)
            for row, project_item in enumerate(self.project_preview):
                self.project_table.setItem(row, 0, _preview_item(project_item.reference.name))
                choose = button(
                    "Choose file…",
                    lambda _checked=False, index=row: self._choose_project_file(index),
                    kind="quiet",
                )
                choose.setAccessibleName(
                    f"{project_item.reference.name} · {localized('Choose local Mutagen project file')}"
                )
                self.project_table.setCellWidget(row, 2, choose)
                choose.ensurePolished()
                # Styled table cells reserve 8 px on each side of embedded widgets.
                self.project_table.setColumnWidth(2, choose.sizeHint().width() + 18)
                self.project_table.setRowHeight(row, choose.sizeHint().height() + 18)
                self._refresh_project_row(row)
            tabs.addTab(self.project_table, localized("Project references"))
        if prefs:
            preferences = QWidget()
            preferences.setObjectName("scrollbody")
            choices = QVBoxLayout(preferences)
            choices.addWidget(label("Select safe preferences to import", bold=True))
            for key in sorted(PREFERENCE_KEYS & set(prefs)):
                help_item = HELP_BY_KEY.get(key)
                title = localized(key.replace("_", " ").capitalize())
                if help_item:
                    title = help_item.title_cs if language == "cs" else help_item.title_en
                value = prefs[key]
                if isinstance(value, bool):
                    value = localized("Yes" if value else "No")
                check = QCheckBox(title)
                check.setAccessibleDescription(str(value))
                check.setChecked(True)
                check.toggled.connect(self._sync_apply_selection)
                self.preference_checks[key] = check
                choices.addWidget(check)
                detail = label(str(value), muted=True)
                detail.setTextFormat(Qt.TextFormat.PlainText)
                detail.setWordWrap(True)
                detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                choices.addWidget(detail)
            choices.addStretch(1)
            tabs.addTab(scroll_page(preferences), localized("Preferences"))
        if tabs.count():
            layout.addWidget(tabs, 1)
        else:
            tabs.hide()
            layout.addWidget(label("Nothing to import.", muted=True), 1)
        self._has_import_items = tabs.count() > 0
        self.selection_notice = label("Select at least one item to import.", muted=True)
        self.selection_notice.setWordWrap(True)
        layout.addWidget(self.selection_notice)
        controls = QHBoxLayout()
        controls.addStretch(1)
        cancel = button("Cancel", self.reject)
        controls.addWidget(cancel)
        self.apply_button = button("Apply selected", self.accept, kind="primary")
        controls.addWidget(self.apply_button)
        layout.addLayout(controls)
        cancel.setDefault(True)
        self._sync_apply_selection()

    def _sync_apply_selection(self, *_args: object) -> None:
        if not hasattr(self, "apply_button"):
            return
        project_choices = self.project_choices()
        selected = bool(self.selected_preferences()) or any(
            choice in {"create", "merge"}
            for choices in (self.profile_choices(), self.ignore_choices(), project_choices)
            for choice in choices.values()
        )
        selected_paths = [
            self._project_path_keys[identifier]
            for identifier, choice in project_choices.items()
            if choice in {"create", "merge"}
        ]
        duplicate_project_file = len(selected_paths) != len(set(selected_paths))
        previous_notice = self.selection_notice.text()
        if duplicate_project_file:
            set_localized_text(
                self.selection_notice,
                "Selected projects use the same local file. Choose distinct files or skip one.",
                czech="Vybrané projekty používají stejný soubor. Vyberte různé soubory nebo jeden přeskočte.",
            )
        else:
            set_localized_text(self.selection_notice, "Select at least one item to import.")
        self.apply_button.setEnabled(selected and not duplicate_project_file)
        self.selection_notice.setVisible(duplicate_project_file or (self._has_import_items and not selected))
        if duplicate_project_file and self.selection_notice.text() != previous_notice:
            announce_accessible_message(self.selection_notice, self.selection_notice.text())

    def accept(self) -> None:
        self._sync_apply_selection()
        if self.apply_button.isEnabled():
            super().accept()

    def _refresh_project_row(self, row: int) -> None:
        item = self.project_preview[row]
        # Cache the backend's path identity only when a reviewed path changes.
        if item.can_create or item.action == "conflict":
            self._project_path_keys[item.reference.id] = _reference_path_key(item.reference.path)
        else:
            self._project_path_keys.pop(item.reference.id, None)
        self.project_table.setItem(row, 1, _preview_item(item.reference.path))
        control = QComboBox()
        if item.can_create:
            add_localized_item(control, "Create new", "create")
        if item.action == "conflict":
            add_localized_item(control, "Replace same ID", "merge")
        add_localized_item(control, "Skip", "skip")
        control.setCurrentIndex(control.findData("skip"))
        reason = translate_text(item.reason, active_language())
        control.setToolTip(reason)
        control.setAccessibleName(
            f"{item.reference.name} · {translate_text('Import action', active_language())}"
        )
        control.currentIndexChanged.connect(self._sync_apply_selection)
        self.project_table.setCellWidget(row, 3, control)
        self.project_table.setItem(row, 4, _preview_item(reason))
        self._sync_apply_selection()

    def _choose_project_file(self, row: int) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            translate_text("Choose local Mutagen project file", active_language()),
            str(Path.home()),
            translate_text("YAML (*.yml *.yaml);;All files (*)", active_language()),
        )
        if not path:
            return
        identifier = self.project_preview[row].reference.id
        local_paths = {**self._project_paths, identifier: str(Path(path).expanduser().absolute())}
        try:
            preview = preview_project_import(
                self.bundle.data["items"]["project_references"],
                self._existing_projects,
                local_paths,
            )
        except (ProjectStoreError, OSError) as exc:
            QMessageBox.warning(
                self, translate_text("Project references", active_language()), str(exc)
            )
            return
        self._project_paths = local_paths
        self.project_preview = preview
        self._refresh_project_row(row)

    def project_choices(self) -> dict[str, str]:
        choices = {}
        for row, item in enumerate(self.project_preview):
            control = self.project_table.cellWidget(row, 3)
            if isinstance(control, QComboBox):
                choices[item.reference.id] = str(control.currentData())
        return choices

    def project_paths(self) -> dict[str, str]:
        return dict(self._project_paths)

    def profile_choices(self) -> dict[str, str]:
        choices: dict[str, str] = {}
        for row, item in enumerate(self.preview):
            control = self.table.cellWidget(row, 3)
            if isinstance(control, QComboBox):
                choices[item.profile.id] = control.currentData()
        return choices

    def selected_preferences(self) -> set[str]:
        return {key for key, check in self.preference_checks.items() if check.isChecked()}

    def ignore_choices(self) -> dict[str, str]:
        choices: dict[str, str] = {}
        for row, item in enumerate(self.ignore_preview):
            control = self.ignore_table.cellWidget(row, 2)
            if isinstance(control, QComboBox):
                choices[item.preset.id] = control.currentData()
        return choices


def _profile_endpoint_review_item(
    incoming: ConnectionProfile, existing: ConnectionProfile | None, language: str
) -> QTableWidgetItem:
    """Review imported endpoint values before replacing a stable profile ID."""
    czech = language == "cs"
    short_lines: list[str] = []
    full_lines: list[str] = []

    def add(label: str, endpoint: str) -> None:
        # Use the same credential removal policy as portable export. The
        # local review keeps paths exactly as supplied (including redacted
        # placeholders), without exposing an existing embedded password.
        safe = _redact_endpoint(endpoint, include_local_paths=True, warnings=[])
        omitted = safe != endpoint
        detail = " (přihlašovací údaj skryt)" if czech else " (credential omitted)"
        visible = safe.replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
        if len(visible) > 48:
            visible = visible[:47] + "…"
        mask = " [skryto]" if czech else " [masked]"
        short_lines.append(f"{label}: {visible}" + (mask if omitted else ""))
        full_lines.append(f"{label}: {safe}" + (detail if omitted else ""))

    add("Nové A" if czech else "Incoming A", incoming.endpoint_a)
    add("Nové B" if czech else "Incoming B", incoming.endpoint_b)
    if existing is not None:
        add("Stávající A" if czech else "Existing A", existing.endpoint_a)
        add("Stávající B" if czech else "Existing B", existing.endpoint_b)
    return _preview_item("\n".join(short_lines), tooltip="\n".join(full_lines))


def _preview_item(text: str, *, tooltip: str | None = None) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    detail = text if tooltip is None else tooltip
    # Qt tooltips interpret rich text; imported names, paths and rules are literal.
    item.setToolTip("<p>" + escape(detail).replace("\n", "<br>") + "</p>" if detail else "")
    return item
