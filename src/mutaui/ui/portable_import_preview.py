from __future__ import annotations

from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mutaui.services.connection_profiles import ConnectionProfile
from mutaui.services.ignore_presets import IgnorePreset, preview_preset_import
from mutaui.services.portable_bundle import PREFERENCE_KEYS, BundleLoad, preview_profile_import
from mutaui.ui.localization import set_localized_accessible_name, set_localized_title
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.settings_registry import HELP_BY_KEY
from mutaui.ui.widgets.basic import add_localized_item, button, card, label, scroll_page


class PortableImportPreviewDialog(QDialog):
    """Dry-run choices for portable profiles and selected safe preferences."""

    def __init__(
        self,
        parent: QWidget | None,
        bundle: BundleLoad,
        existing_profiles: list[ConnectionProfile] | tuple[ConnectionProfile, ...],
        existing_ignores: list[IgnorePreset] | tuple[IgnorePreset, ...] = (),
    ) -> None:
        super().__init__(parent)
        self.bundle = bundle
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
        summary_layout.addWidget(label("Import preview · no files changed yet", size=18, bold=True))
        summary_layout.addWidget(
            label(
                "Choose create, merge, or skip for each profile. Application binary, session notes, and history stay local. Import never creates or edits Mutagen sessions.",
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
            rows: int, columns: tuple[str, ...], accessible_name: str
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
            header.setSectionResizeMode(len(columns) - 2, QHeaderView.ResizeMode.ResizeToContents)
            return table

        self.table = preview_table(
            len(self.preview),
            ("Name", "Type", "Stable ID", "Import action", "Reason"),
            "Portable profile preview table",
        )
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
            self.table.setCellWidget(row, 3, control)
            self.table.setItem(row, 4, _preview_item(reason))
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
                self.ignore_table.setCellWidget(row, 2, control)
                self.ignore_table.setItem(row, 3, _preview_item(reason))
            tabs.addTab(self.ignore_table, localized("Ignore Presets"))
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
        if items["project_references"]:
            layout.addWidget(
                label(
                    localized("Project references: {count} (not imported in this stage).").format(
                        count=len(items["project_references"])
                    ),
                    muted=True,
                )
            )
        controls = QHBoxLayout()
        controls.addStretch(1)
        cancel = button("Cancel", self.reject)
        controls.addWidget(cancel)
        controls.addWidget(button("Apply selected…", self.accept, kind="primary"))
        layout.addLayout(controls)
        cancel.setDefault(True)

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


def _preview_item(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setToolTip(text)
    return item
