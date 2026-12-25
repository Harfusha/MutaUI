from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from html import escape

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mutaui.services.connection_profiles import (
    ConnectionProfile,
    ConnectionProfileStore,
    ProfileStoreError,
    duplicate_profile,
)
from mutaui.ui.localization import (
    set_localized_accessible_name,
    set_localized_placeholder,
    set_localized_text,
    set_localized_title,
    set_localized_tooltip,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.theme_constants import RED
from mutaui.ui.widgets.basic import (
    add_localized_item,
    add_localized_row,
    button,
    dialog_heading,
    label,
    localized_checkbox,
    set_themed_style,
)
from mutaui.ui.widgets.flow_layout import FlowLayout


def _bind_endpoint_labels(
    form: QFormLayout, kind: QComboBox, endpoint_a: QLineEdit, endpoint_b: QLineEdit
) -> None:
    def update(_index: int = -1) -> None:
        labels = (
            ("Endpoint A / Source", "Endpoint B / Destination")
            if kind.currentData() == "forward"
            else ("Endpoint A", "Endpoint B")
        )
        for field, text in zip((endpoint_a, endpoint_b), labels, strict=True):
            caption = form.labelForField(field)
            if caption is not None:
                set_localized_text(caption, text)

    kind.currentIndexChanged.connect(update)
    update()


def _profile_error_message(error: Exception) -> str:
    message = str(error)
    if "reload before editing" in message:
        return translate_text(
            "Connection profile data changed on disk. The attempted change was not saved. "
            "Close and reopen Connection Profiles to load the latest data. If you were editing "
            "a profile, open its editor again and re-enter your changes.",
            active_language(),
        )
    return message


def _editor_form(dialog: QDialog, title: str) -> QFormLayout:
    dialog.resize(620, 420)
    form = QFormLayout(dialog)
    form.setContentsMargins(24, 20, 24, 20)
    form.setSpacing(10)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    form.addRow(dialog_heading(title))
    return form


def _profile_defaults(text: str) -> dict[str, object]:
    defaults = json.loads(text)
    if not isinstance(defaults, dict):
        raise ValueError("Default settings must be a JSON object.")
    return defaults


def _add_editor_actions(
    dialog: QDialog, form: QFormLayout, defaults: QPlainTextEdit,
    name: QLineEdit, endpoint_a: QLineEdit, endpoint_b: QLineEdit,
    persist: Callable[[dict[str, object]], None],
) -> None:
    error = label("")
    error.setTextFormat(Qt.TextFormat.PlainText)
    error.setWordWrap(True)
    set_themed_style(error, f"color: {RED};")
    form.addRow(error)
    error.hide()

    def validate() -> None:
        for field, invalid, message in (
            (name, not 1 <= len(name.text().strip()) <= 120,
             "Enter a profile name of 1–120 characters."),
            (endpoint_a, not endpoint_a.text().strip() or len(endpoint_a.text()) > 4096,
             "Enter a valid Endpoint A (1–4096 characters)."),
            (endpoint_b, not endpoint_b.text().strip() or len(endpoint_b.text()) > 4096,
             "Enter a valid Endpoint B (1–4096 characters)."),
        ):
            if invalid:
                set_localized_text(error, message)
                error.show()
                field.setFocus()
                return
        try:
            raw_defaults = _profile_defaults(defaults.toPlainText())
        except json.JSONDecodeError:
            set_localized_text(error, "Enter valid JSON for default settings.")
        except ValueError:
            set_localized_text(error, "Default settings must be a JSON object.")
        else:
            try:
                persist(raw_defaults)
            except (ProfileStoreError, ValueError, OSError, KeyError) as exc:
                if "reload before editing" in str(exc):
                    message = translate_text(
                        "Connection profile data changed on disk. Your draft is still open and was not saved. Copy your changes before closing the editor and reopening Connection Profiles.",
                        active_language(),
                    )
                else:
                    message = translate_text(
                        "Profile was not saved. Your draft is still open: {error}",
                        active_language(),
                    ).format(error=str(exc))
                error.setText(message)
                error.show()
                return
            dialog.accept()
            return
        error.show()
        defaults.setFocus()

    defaults.textChanged.connect(error.hide)
    for field in (name, endpoint_a, endpoint_b):
        field.textChanged.connect(error.hide)
    controls = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
    )
    save = controls.button(QDialogButtonBox.StandardButton.Save)
    save.setObjectName("primary")
    set_localized_text(save, "Save")
    set_localized_text(controls.button(QDialogButtonBox.StandardButton.Cancel), "Cancel")
    controls.accepted.connect(validate)
    controls.rejected.connect(dialog.reject)
    form.addRow(controls)


class ConnectionProfilesDialog(QDialog):
    """Manage versioned local connection profiles without touching Mutagen sessions."""

    def __init__(self, parent: QWidget | None, store: ConnectionProfileStore) -> None:
        super().__init__(parent)
        self.store = store
        set_localized_title(self, "Connection Profiles")
        self.resize(980, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        heading = QHBoxLayout()
        title = label("Saved local connection profiles", size=20, bold=True)
        title.setWordWrap(True)
        heading.addWidget(title, 1)
        self.new_button = button("New…", self.new_profile, kind="primary")
        # Enter in the profile table should activate the selected row, not the
        # unrelated primary action through QDialog's auto-default behavior.
        self.new_button.setAutoDefault(False)
        heading.addWidget(self.new_button)
        layout.addLayout(heading)
        filters = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setClearButtonEnabled(True)
        set_localized_placeholder(self.search_input, "Search name or tag")
        set_localized_accessible_name(self.search_input, "Search name or tag")
        self.kind_filter = QComboBox()
        add_localized_item(self.kind_filter, "All types", None)
        add_localized_item(self.kind_filter, "Sync", "sync")
        add_localized_item(self.kind_filter, "Forward", "forward")
        self.favorites_only = localized_checkbox("Favorites only")
        filters.addWidget(self.search_input, 1)
        filters.addWidget(self.kind_filter)
        filters.addWidget(self.favorites_only)
        layout.addLayout(filters)
        self.table = QTableWidget(0, 6)
        set_localized_accessible_name(self.table, "Connection profiles table")
        columns = (
            "Name",
            "Type",
            "Endpoint A",
            "Endpoint B",
            "Tags",
            "Favorite",
        )
        self.table.setHorizontalHeaderLabels(
            [translate_text(text, active_language()) for text in columns]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(58)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(0, 130)
        self.table.setColumnWidth(4, 82)
        self.table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self.profile_view = QStackedWidget()
        self.empty_state = label("", muted=True)
        self.empty_state.setWordWrap(True)
        self.empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.profile_view.addWidget(self.table)
        self.profile_view.addWidget(self.empty_state)
        layout.addWidget(self.profile_view, 1)

        controls = FlowLayout()
        self.edit_button = button("Edit…", self.edit_selected)
        self.duplicate_button = button("Duplicate", self.duplicate_selected)
        self.favorite_button = button("Add to favorites", self.toggle_favorite)
        self.delete_button = button("Delete", self.delete_selected, kind="danger")
        set_localized_tooltip(
            self.delete_button,
            "Delete this local connection profile. Existing Mutagen sessions stay unchanged.",
        )
        for action in (
            self.edit_button,
            self.duplicate_button,
            self.favorite_button,
            self.delete_button,
        ):
            action.setAutoDefault(False)
            controls.addWidget(action)
        footer = QHBoxLayout()
        footer.addLayout(controls, 1)
        done_button = button("Done", self.accept)
        done_button.setAutoDefault(False)
        footer.addWidget(done_button, alignment=Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(footer)
        # Use Qt's activation signal rather than double-click only: Enter/Return
        # activates the selected row for keyboard users, while mouse double-click
        # continues to work through the same single path.
        self.table.itemActivated.connect(lambda _item: self.edit_selected())
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.search_input.textChanged.connect(self.refresh)
        self.kind_filter.currentIndexChanged.connect(self.refresh)
        self.favorites_only.stateChanged.connect(lambda _state: self.refresh())
        self.refresh()

    def selected_profile(self) -> ConnectionProfile | None:
        rows = self.table.selectionModel().selectedRows()
        item = self.table.item(rows[0].row(), 0) if rows else None
        profile = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        return profile if isinstance(profile, ConnectionProfile) else None

    def _selection_changed(self) -> None:
        profile = self.selected_profile()
        for action in (
            self.edit_button,
            self.duplicate_button,
            self.favorite_button,
            self.delete_button,
        ):
            action.setEnabled(profile is not None)
        set_localized_text(
            self.favorite_button,
            "Remove from favorites" if profile and profile.favorite else "Add to favorites",
        )

    def refresh(self, *_args: object) -> None:
        kind = self.kind_filter.currentData()
        profiles = self.store.search(
            self.search_input.text(),
            kind=kind,
            favorites_only=self.favorites_only.isChecked(),
        )
        selected = self.selected_profile()
        selected_id = selected.id if selected else None
        self.table.clearSelection()
        self.table.setRowCount(len(profiles))
        for row, profile in enumerate(profiles):
            values = (
                profile.name,
                translate_text(profile.kind.title(), active_language()),
                profile.endpoint_a,
                profile.endpoint_b,
                ", ".join(profile.tags),
                translate_text("Yes", active_language()) if profile.favorite else "",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(f"<p>{escape(value)}</p>" if value else "")
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, profile)
                self.table.setItem(row, column, item)
            if profile.id == selected_id:
                self.table.selectRow(row)
        if not profiles:
            set_localized_text(
                self.empty_state,
                "No profiles match these filters."
                if self.store.profiles
                else "No saved profiles yet. Choose New… to create one.",
            )
        self.profile_view.setCurrentWidget(self.table if profiles else self.empty_state)
        self._selection_changed()

    def _select_saved_profile(self, identifier: str) -> None:
        profile = next((item for item in self.store.profiles if item.id == identifier), None)
        if profile is not None:
            # Saving is an explicit action. Reveal the saved profile without
            # discarding filters that still match it or refreshing for each change.
            with (
                QSignalBlocker(self.search_input),
                QSignalBlocker(self.kind_filter),
                QSignalBlocker(self.favorites_only),
            ):
                if not any(item.id == identifier for item in self.store.search(self.search_input.text())):
                    self.search_input.clear()
                if self.kind_filter.currentData() not in (None, profile.kind):
                    self.kind_filter.setCurrentIndex(0)  # All types
                if self.favorites_only.isChecked() and not profile.favorite:
                    self.favorites_only.setChecked(False)
        self.refresh()
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item and item.data(Qt.ItemDataRole.UserRole).id == identifier:
                self.table.selectRow(row)
                self.table.scrollToItem(item)
                break

    def new_profile(self) -> None:
        dialog = QDialog(self)
        set_localized_title(dialog, "New Connection Profile")
        form = _editor_form(dialog, "New Connection Profile")
        name = QLineEdit()
        kind = QComboBox()
        add_localized_item(kind, "Sync", "sync")
        add_localized_item(kind, "Forward", "forward")
        endpoint_a = QLineEdit()
        endpoint_b = QLineEdit()
        tags = QLineEdit()
        favorite = localized_checkbox("Favorite")
        defaults = QPlainTextEdit("{}")
        defaults.setMinimumHeight(140)
        defaults.setMaximumHeight(240)
        add_localized_row(form, "Name", name)
        add_localized_row(form, "Type", kind)
        add_localized_row(form, "Endpoint A", endpoint_a)
        add_localized_row(form, "Endpoint B", endpoint_b)
        _bind_endpoint_labels(form, kind, endpoint_a, endpoint_b)
        add_localized_row(form, "Tags (comma-separated)", tags)
        add_localized_row(form, "Default settings (JSON)", defaults)
        form.addRow("", favorite)
        profile: ConnectionProfile | None = None

        def persist(raw_defaults: dict[str, object]) -> None:
            nonlocal profile
            profile = self.store.create(
                name.text(),
                endpoint_a.text(),
                endpoint_b.text(),
                kind=kind.currentData(),
                tags=tuple(tag.strip() for tag in tags.text().split(",") if tag.strip()),
                favorite=favorite.isChecked(),
                defaults=raw_defaults,
            )
        _add_editor_actions(dialog, form, defaults, name, endpoint_a, endpoint_b, persist)
        if dialog.exec() != QDialog.DialogCode.Accepted or profile is None:
            return
        self._select_saved_profile(profile.id)

    def edit_selected(self) -> None:
        profile = self.selected_profile()
        if profile is None:
            QMessageBox.warning(
                self,
                translate_text("No Selection", active_language()),
                translate_text("Please select a profile to edit.", active_language()),
            )
            return
        dialog = QDialog(self)
        set_localized_title(dialog, "Edit Connection Profile")
        form = _editor_form(dialog, "Edit Connection Profile")
        name = QLineEdit(profile.name)
        kind = QComboBox()
        add_localized_item(kind, "Sync", "sync")
        add_localized_item(kind, "Forward", "forward")
        kind.setCurrentIndex(max(0, kind.findData(profile.kind)))
        endpoint_a = QLineEdit(profile.endpoint_a)
        endpoint_b = QLineEdit(profile.endpoint_b)
        tags = QLineEdit(", ".join(profile.tags))
        favorite = localized_checkbox("Favorite")
        favorite.setChecked(profile.favorite)
        defaults = QPlainTextEdit(json.dumps(dict(profile.defaults), indent=2))
        defaults.setMinimumHeight(140)
        defaults.setMaximumHeight(240)
        add_localized_row(form, "Name", name)
        add_localized_row(form, "Type", kind)
        add_localized_row(form, "Endpoint A", endpoint_a)
        add_localized_row(form, "Endpoint B", endpoint_b)
        _bind_endpoint_labels(form, kind, endpoint_a, endpoint_b)
        add_localized_row(form, "Tags (comma-separated)", tags)
        add_localized_row(form, "Default settings (JSON)", defaults)
        form.addRow("", favorite)
        note = label(
            "Editing a profile updates future session creation only. Existing active sessions remain unaffected.",
            muted=True,
            size=11,
        )
        form.addRow(note)
        persisted = False

        def persist(raw_defaults: dict[str, object]) -> None:
            nonlocal persisted
            updated_profile = replace(
                profile,
                name=name.text().strip(),
                kind=kind.currentData(),
                endpoint_a=endpoint_a.text().strip(),
                endpoint_b=endpoint_b.text().strip(),
                tags=tuple(tag.strip() for tag in tags.text().split(",") if tag.strip()),
                favorite=favorite.isChecked(),
                defaults=raw_defaults,
            )
            self.store.update(updated_profile)
            persisted = True
        _add_editor_actions(dialog, form, defaults, name, endpoint_a, endpoint_b, persist)
        if dialog.exec() != QDialog.DialogCode.Accepted or not persisted:
            return
        self._select_saved_profile(profile.id)

    def duplicate_selected(self) -> None:
        profile = self.selected_profile()
        if profile is None:
            return
        duplicate = duplicate_profile(profile)
        try:
            self.store.add(duplicate)
        except (ProfileStoreError, OSError) as exc:
            QMessageBox.warning(
                self,
                translate_text("Could not duplicate profile", active_language()),
                _profile_error_message(exc),
            )
            return
        self._select_saved_profile(duplicate.id)

    def toggle_favorite(self) -> None:
        profile = self.selected_profile()
        if profile is None:
            return
        try:
            self.store.update(replace(profile, favorite=not profile.favorite))
        except (ProfileStoreError, OSError) as exc:
            QMessageBox.warning(
                self,
                translate_text("Could not update profile", active_language()),
                _profile_error_message(exc),
            )
            return
        self.refresh()

    def delete_selected(self) -> None:
        profile = self.selected_profile()
        if profile is None:
            return
        czech = active_language().startswith("cs")
        message = (
            "Smazat profil připojení {name}? Stávající relace zůstanou beze změny."
            if czech
            else "Delete connection profile {name}? Existing sessions will stay unchanged."
        )
        answer = QMessageBox.question(
            self,
            "Potvrdit odstranění" if czech else "Confirm deletion",
            message.format(name=profile.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.delete(profile.id)
        except (ProfileStoreError, OSError, KeyError) as exc:
            QMessageBox.warning(
                self,
                translate_text("Could not delete profile", active_language()),
                _profile_error_message(exc),
            )
        self.refresh()
