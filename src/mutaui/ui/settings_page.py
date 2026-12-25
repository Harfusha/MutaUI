"""Main settings page construction."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QResizeEvent, QWheelEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from mutaui.services.sync_profiles import PROFILES
from mutaui.ui.global_config_editor import configure_yaml_view, show_global_yaml_file_details
from mutaui.ui.localization import (
    set_localized_accessible_description,
    set_localized_accessible_name,
    set_localized_placeholder,
    set_localized_tooltip,
)
from mutaui.ui.preferences import translate
from mutaui.ui.settings_registry import setting_tooltip
from mutaui.ui.widgets.basic import (
    add_localized_item,
    add_localized_row,
    button,
    card,
    label,
    localized_checkbox,
)
from mutaui.ui.widgets.flow_layout import FlowLayout


class _SettingsComboBox(QComboBox):
    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()


class _SettingsSpinBox(QSpinBox):
    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()


class _SettingsScrollArea(QScrollArea):
    def __init__(self, body: QWidget, save: Callable[[], None]) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._footer, footer_layout = card()
        self._footer.setParent(self)
        footer_layout.setContentsMargins(15, 8, 15, 8)
        row = QHBoxLayout()
        row.setSpacing(12)
        summary = label("Saves display, CLI, and application behavior settings.", muted=True)
        summary.setWordWrap(True)
        row.addWidget(summary, 1)
        row.addWidget(button("Save Settings", save, kind="primary"))
        footer_layout.addLayout(row)
        self._footer.installEventFilter(self)
        self.setWidget(body)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._footer and event.type() == QEvent.Type.LayoutRequest:
            self._layout_footer()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._layout_footer()

    def _layout_footer(self) -> None:
        viewport = self.viewport().geometry()
        width = max(0, min(viewport.width() - 8, 1800))
        height = self._footer.heightForWidth(width)
        if self.viewportMargins().bottom() != height + 8:
            self.setViewportMargins(0, 0, 0, height + 8)
        self._footer.setGeometry(
            viewport.left() + max(0, (viewport.width() - width) // 2),
            self.contentsRect().bottom() - height + 1,
            width,
            height,
        )


def _settings_form() -> QFormLayout:
    form = QFormLayout()
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
    form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    form.setHorizontalSpacing(16)
    form.setVerticalSpacing(9)
    return form


def build_settings_page(window: Any) -> QScrollArea:
    root = QWidget()
    root.setMaximumWidth(1800)
    root.setObjectName("scrollbody")
    layout = QVBoxLayout(root)
    layout.setContentsMargins(0, 3, 8, 8)
    layout.setSpacing(16)
    layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    page = _SettingsScrollArea(root, window.save_settings)
    page.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
    sections: dict[str, tuple[QFrame, QLabel]] = {}

    def demo_control(text: str, callback: Any, name: str, *, kind: str = "") -> QWidget:
        control = button(text, callback, kind=kind)
        control.setObjectName(name)
        if window.demo:
            control.setEnabled(False)
            set_localized_tooltip(control, "This action is unavailable in demo mode.")
            set_localized_accessible_description(
                control, "This action is unavailable in demo mode."
            )
        return control

    def jump_to_section(key: str) -> None:
        section, heading = sections[key]
        heading.setFocus(Qt.FocusReason.ShortcutFocusReason)
        page.verticalScrollBar().setValue(section.y() - layout.contentsMargins().top())

    def add_section(key: str, title: str) -> QVBoxLayout:
        section, content = card()
        heading = label(title, size=16, bold=True)
        heading.setObjectName(f"settingsSection.{key}")
        heading.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        content.addWidget(heading)
        sections[key] = section, heading
        layout.addWidget(section)
        return content

    navigation, nav_layout = card()
    nav_layout.setContentsMargins(16, 11, 16, 11)
    nav_layout.setSpacing(8)
    nav_layout.addWidget(label("Settings sections", bold=True))
    jumps = FlowLayout()
    jumps.setSpacing(6)
    for key, title in (
        ("appearance", "Appearance"),
        ("cli", "Mutagen CLI"),
        ("behavior", "Behavior"),
        ("globalYaml", "Global YAML"),
        ("profiles", "Connection Profiles"),
        ("ignores", "Ignore Presets"),
        ("projects", "Projects"),
        ("portability", "Import and Export"),
        ("about", "About"),
    ):
        link = button(title, lambda _checked=False, section=key: jump_to_section(section))
        link.setObjectName(f"settingsJump.{key}")
        jumps.addWidget(link)
    nav_layout.addLayout(jumps)
    layout.addWidget(navigation)

    al = add_section("appearance", "Display and Language")
    appearance_form = _settings_form()
    window.theme_input = _SettingsComboBox()
    window.theme_input.setMinimumWidth(156)
    window.theme_input.setToolTip(setting_tooltip("theme", window.ui_language))
    for theme in ("system", "light", "dark"):
        window.theme_input.addItem(translate(f"appearance.{theme}", window.ui_language), theme)
    window.theme_input.setCurrentIndex(
        max(0, window.theme_input.findData(window.conf.get("theme", "system")))
    )
    window.theme_input.currentIndexChanged.connect(
        lambda _index: window.apply_theme(window.theme_input.currentData())
    )
    add_localized_row(appearance_form, "Theme", window.theme_input)
    window.language_input = _SettingsComboBox()
    window.language_input.setMinimumWidth(156)
    window.language_input.setToolTip(setting_tooltip("language", window.ui_language))
    for language, key in (("en", "appearance.english"), ("cs", "appearance.czech")):
        window.language_input.addItem(translate(key, window.ui_language), language)
    window.language_input.setCurrentIndex(
        max(0, window.language_input.findData(window.ui_language))
    )
    window.language_input.currentIndexChanged.connect(
        lambda _index: window.apply_ui_language(window.language_input.currentData())
    )
    add_localized_row(appearance_form, "Language", window.language_input)
    al.addLayout(appearance_form)
    al.addWidget(
        label(
            "Mode changes are temporary. Theme and language are saved with application settings.",
            muted=True,
        )
    )
    pl = add_section("cli", "Mutagen CLI Location")
    placeholder_path = (
        "C:\\Program Files\\Mutagen\\mutagen.exe   (or blank = PATH)"
        if sys.platform == "win32"
        else "/usr/local/bin/mutagen   (or blank = PATH)"
    )
    pl.addWidget(
        label(
            "The application communicates with the Mutagen CLI. If it is not on the system PATH, select it manually.",
            muted=True,
        )
    )
    r = QHBoxLayout()
    window.binary_edit = QLineEdit(window.conf.get("binary", ""))
    set_localized_accessible_name(window.binary_edit, "Mutagen executable")
    window.binary_edit.setToolTip(setting_tooltip("binary", window.ui_language))
    set_localized_placeholder(window.binary_edit, placeholder_path)
    r.addWidget(window.binary_edit, 1)
    r.addWidget(button("Select…", window.browse_binary))
    pl.addLayout(r)
    window.version_label = label(window._version_label_text, muted=True)
    pl.addWidget(window.version_label)
    pl.addWidget(
        demo_control("Open Mutagen setup", window.open_onboarding, "cli.openSetup"),
        alignment=Qt.AlignmentFlag.AlignLeft,
    )
    pr = add_section("behavior", "Application Behavior")
    form = _settings_form()
    window.interval_input = _SettingsSpinBox()
    window.interval_input.setRange(2, 30)
    window.interval_input.setSuffix(" s")
    window.interval_input.setMinimumWidth(108)
    window.interval_input.setValue(max(2, min(30, int(window.conf.get("interval", 4)))))
    window.interval_input.setToolTip(setting_tooltip("interval", window.ui_language))
    add_localized_row(form, "Session Refresh", window.interval_input)
    window.metric_interval_input = _SettingsComboBox()
    for seconds in (1, 2, 3, 5, 10):
        window.metric_interval_input.addItem(f"{seconds} s", seconds)
    saved = int(window.conf.get("metric_interval", 2))
    window.metric_interval_input.setCurrentIndex(
        max(0, window.metric_interval_input.findData(saved))
    )
    window.metric_interval_input.setMinimumWidth(108)
    window.metric_interval_input.setToolTip(setting_tooltip("metric_interval", window.ui_language))
    add_localized_row(form, "CPU/RAM Sampling", window.metric_interval_input)
    window.adaptive_input = localized_checkbox("Enable adaptive polling")
    window.adaptive_input.setChecked(bool(window.conf.get("adaptive_poll", True)))
    window.adaptive_input.setToolTip(setting_tooltip("adaptive_poll", window.ui_language))
    add_localized_row(form, "Adaptive Status Polling", window.adaptive_input)
    window.fast_interval_input = _SettingsSpinBox()
    window.fast_interval_input.setRange(2, 15)
    window.fast_interval_input.setValue(int(window.conf.get("adaptive_fast", 2)))
    window.fast_interval_input.setSuffix(" s")
    window.fast_interval_input.setMinimumWidth(108)
    window.fast_interval_input.setToolTip(setting_tooltip("adaptive_fast", window.ui_language))
    add_localized_row(form, "During Activity", window.fast_interval_input)
    window.idle_interval_input = _SettingsSpinBox()
    window.idle_interval_input.setRange(5, 180)
    window.idle_interval_input.setValue(int(window.conf.get("adaptive_idle", 30)))
    window.idle_interval_input.setSuffix(" s")
    window.idle_interval_input.setMinimumWidth(108)
    window.idle_interval_input.setToolTip(setting_tooltip("adaptive_idle", window.ui_language))
    add_localized_row(form, "When Idle", window.idle_interval_input)
    window.quiet_after_input = _SettingsSpinBox()
    window.quiet_after_input.setRange(15, 900)
    window.quiet_after_input.setValue(int(window.conf.get("adaptive_quiet", 90)))
    window.quiet_after_input.setSuffix(" s")
    window.quiet_after_input.setMinimumWidth(108)
    window.quiet_after_input.setToolTip(setting_tooltip("adaptive_quiet", window.ui_language))
    add_localized_row(form, "Idle After", window.quiet_after_input)
    for field in (window.fast_interval_input, window.idle_interval_input, window.quiet_after_input):
        field.setEnabled(window.adaptive_input.isChecked())
        window.adaptive_input.toggled.connect(field.setEnabled)
    window.new_sync_profile_input = _SettingsComboBox()
    for code, (title, _) in PROFILES.items():
        add_localized_item(window.new_sync_profile_input, title, code)
    window.new_sync_profile_input.setCurrentIndex(
        max(
            0,
            window.new_sync_profile_input.findData(window.conf.get("new_sync_profile", "default")),
        )
    )
    window.new_sync_profile_input.setToolTip(
        setting_tooltip("new_sync_profile", window.ui_language)
    )
    add_localized_row(form, "New Sync Sessions", window.new_sync_profile_input)
    pr.addLayout(form)
    pr.addWidget(
        label(
            "Adaptive mode changes only how often the UI polls status. Mutagen watches for file changes itself. "
            "Profiles for new sessions configure native watch/polling settings at creation. "
            "This does not change existing sessions' internal configuration or limit transfer speed.",
            muted=True,
        )
    )
    pr.addWidget(label("Window and Notifications", bold=True))
    window.eco_tray_input = localized_checkbox("Enable power-saving mode")
    window.eco_tray_input.setChecked(window.conf.get("eco_tray", True))
    window.eco_tray_input.setToolTip(setting_tooltip("eco_tray", window.ui_language))
    pr.addWidget(window.eco_tray_input)
    window.tray_input = localized_checkbox("Minimize on close")
    window.tray_input.setChecked(window.conf.get("tray", True))
    window.tray_input.setToolTip(setting_tooltip("tray", window.ui_language))
    pr.addWidget(window.tray_input)
    window.alert_input = localized_checkbox("Notify on new issues")
    window.alert_input.setChecked(window.conf.get("alerts", True))
    window.alert_input.setToolTip(setting_tooltip("alerts", window.ui_language))
    pr.addWidget(window.alert_input)
    global_layout = add_section("globalYaml", "Global Mutagen YAML")
    global_layout.addWidget(
        label(
            "Edit Mutagen defaults for newly created sessions. Existing sessions keep their creation-time configuration.",
            muted=True,
        )
    )
    window.global_config_path_input = QLineEdit()
    window.global_config_path_input.setText(
        "" if window.demo else str(Path.home() / ".mutagen.yml")
    )
    window.global_config_path_input.setReadOnly(True)
    set_localized_accessible_name(window.global_config_path_input, "Global YAML file")
    set_localized_placeholder(
        window.global_config_path_input, "Select the Mutagen global YAML file"
    )
    config_file_actions = QHBoxLayout()
    config_file_actions.setSpacing(10)
    config_file_actions.addWidget(window.global_config_path_input, 1)
    config_file_actions.addWidget(
        demo_control("Choose file…", window.browse_global_config, "globalYaml.browse")
    )
    config_file_actions.addWidget(
        demo_control("Load", window.load_global_config, "globalYaml.load")
    )
    global_layout.addLayout(config_file_actions)
    window.global_config_status = label(
        "Unavailable in demo mode." if window.demo else "No global config loaded.",
        muted=True,
    )
    window.global_config_status.setWordWrap(True)
    status_row = QHBoxLayout()
    status_row.addWidget(window.global_config_status, 1)
    window.global_yaml_details_button = button(
        "File details…", lambda: show_global_yaml_file_details(window)
    )
    window.global_yaml_details_button.setObjectName("globalYaml.details")
    window.global_yaml_details_button.setVisible(False)
    set_localized_tooltip(
        window.global_yaml_details_button,
        "Show the YAML file path and SHA-256.",
    )
    set_localized_accessible_description(
        window.global_yaml_details_button,
        "Show the YAML file path and SHA-256.",
    )
    status_row.addWidget(window.global_yaml_details_button)
    global_layout.addLayout(status_row)
    window.global_config_editor = QPlainTextEdit()
    set_localized_accessible_name(window.global_config_editor, "Global YAML draft")
    set_localized_placeholder(
        window.global_config_editor, "Load a global Mutagen YAML file to edit it safely."
    )
    window.global_config_editor.setMinimumHeight(180)
    configure_yaml_view(window.global_config_editor)
    window.global_config_editor.setReadOnly(window.demo)
    global_layout.addWidget(window.global_config_editor)
    window.global_yaml_recovery_button = demo_control(
        "Open read-only recovery…", window.show_global_yaml_recovery, "globalYaml.recovery"
    )
    window.global_yaml_recovery_button.setEnabled(False)
    config_actions = FlowLayout()
    config_actions.addWidget(
        demo_control(
            "Review diff and save…",
            window.preview_global_config,
            "globalYaml.save",
            kind="primary",
        )
    )
    config_actions.addWidget(window.global_yaml_recovery_button)
    global_layout.addLayout(config_actions)
    profiles_layout = add_section("profiles", "Connection Profiles")
    profiles_layout.addWidget(
        label(
            "Store reusable endpoint pairs, safe defaults, tags, and favorites locally. Profiles do not own or change Mutagen sessions.",
            muted=True,
        )
    )
    profile_actions = FlowLayout()
    profile_actions.addWidget(
        button("Manage Connection Profiles…", window.manage_connection_profiles)
    )
    profile_actions.addWidget(
        demo_control(
            "Inspect SSH Profiles…", window.manage_ssh_profiles, "settings.manageSSHProfiles"
        )
    )
    profiles_layout.addLayout(profile_actions)
    ignore_layout = add_section("ignores", "Ignore Presets")
    ignore_layout.addWidget(
        label(
            "Manage ordered local rules for new sync drafts. Imported rules are reviewed before use; source files and existing sessions stay unchanged.",
            muted=True,
        )
    )
    ignore_layout.addWidget(
        button("Manage Ignore Presets…", window.manage_ignore_presets),
        alignment=Qt.AlignmentFlag.AlignLeft,
    )
    projects_layout = add_section("projects", "Native Mutagen Projects")
    projects_layout.addWidget(
        label(
            "Import and inspect mutagen.yml files without editing them or running project hooks and commands.",
            muted=True,
        )
    )
    projects_layout.addWidget(
        demo_control(
            "Manage Native Projects…",
            window.manage_native_projects,
            "settings.manageNativeProjects",
        ),
        alignment=Qt.AlignmentFlag.AlignLeft,
    )
    portability_layout = add_section("portability", "Import and Export")
    portability_layout.addWidget(
        label(
            "Portable bundles include validated connection profiles and selected safe preferences. Session notes, history, Mutagen state, executable paths, and private keys stay local.",
            muted=True,
        )
    )
    transfer = FlowLayout()
    transfer.addWidget(button("Export Portable Bundle…", window.export_portable_bundle))
    transfer.addWidget(button("Import Portable Bundle…", window.import_portable_bundle))
    portability_layout.addLayout(transfer)
    nl = add_section("about", "Information and Limitations")
    text = label(
        "• CPU, RAM, and process I/O are totals for local Mutagen processes, not individual sessions.\n"
        "• The Mutagen CLI provides no universal bandwidth limit for existing sync sessions; watch/polling profiles apply to new sessions.\n"
        "• File and conflict counts come from the exported session status.\n"
        "• Sessions may prompt for SSH credentials; unattended SSH keys are recommended.\n"
        "• This application is not an official Mutagen product and does not modify its internal database.",
        muted=True,
    )
    text.setWordWrap(True)
    nl.addWidget(text)
    layout.addStretch()
    return page
