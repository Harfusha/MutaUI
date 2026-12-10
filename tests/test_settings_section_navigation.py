"""Keyboard and compact-layout coverage for settings section jumps."""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton, QScrollArea

from app import MainWindow
from mutaui.adapters.yaml_config import load_yaml_file
from mutaui.ui import global_config_editor
from mutaui.ui.controllers import settings_bundle_controller
from mutaui.ui.page_shell import PAGE_ROUTES
from mutaui.ui.preferences import active_language, set_active_language, translate_text
from mutaui.ui.settings_registry import setting_tooltip


@pytest.fixture
def settings_window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path / "demo-config"))
    if not QFontDatabase.families() and "WINDIR" in os.environ:
        QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"]) / "Fonts/segoeui.ttf"))
    language = active_language()
    window = MainWindow(demo=True)
    try:
        yield window, app
    finally:
        window._allow_exit = True
        window.close()
        window.history.close()
        set_active_language(language)


@pytest.mark.parametrize("language", ["en", "cs"])
def test_settings_section_jump_moves_focus_and_scroll(settings_window, language):
    window, qapp = settings_window
    window.apply_ui_language(language)
    window.resize(720, 675)
    settings_index = next(i for i, route in enumerate(PAGE_ROUTES) if route.route_id == "settings")
    window.set_page(settings_index)
    window.show()
    qapp.processEvents()

    page = window.pages.currentWidget()
    assert isinstance(page, QScrollArea)
    assert page.horizontalScrollBar().maximum() == 0
    jump = page.findChild(QPushButton, "settingsJump.globalYaml")
    assert jump is not None
    jump.setFocus()
    QTest.keyClick(jump, Qt.Key.Key_Space)
    qapp.processEvents()

    heading = qapp.focusWidget()
    assert heading is not None
    assert heading.objectName() == "settingsSection.globalYaml"
    assert page.viewport().rect().contains(heading.mapTo(page.viewport(), heading.rect().topLeft()))
    assert page.verticalScrollBar().value() > 0
    QTest.keyClick(heading, Qt.Key.Key_Tab)
    assert qapp.focusWidget() is window.global_config_path_input


def test_setting_tooltips_follow_live_language_switch(settings_window):
    window, _qapp = settings_window
    settings_index = next(i for i, route in enumerate(PAGE_ROUTES) if route.route_id == "settings")
    window.set_page(settings_index)
    fields = (
        ("theme", "theme_input"),
        ("language", "language_input"),
        ("binary", "binary_edit"),
        ("interval", "interval_input"),
        ("metric_interval", "metric_interval_input"),
        ("adaptive_poll", "adaptive_input"),
        ("adaptive_fast", "fast_interval_input"),
        ("adaptive_idle", "idle_interval_input"),
        ("adaptive_quiet", "quiet_after_input"),
        ("new_sync_profile", "new_sync_profile_input"),
        ("eco_tray", "eco_tray_input"),
        ("tray", "tray_input"),
        ("alerts", "alert_input"),
    )

    for language in ("en", "cs"):
        window.apply_ui_language(language)
        for key, name in fields:
            assert getattr(window, name).toolTip() == setting_tooltip(key, language)


@pytest.mark.parametrize("language", ["en", "cs"])
def test_global_yaml_metadata_is_tab_accessible_and_clears_when_path_changes(
    settings_window, tmp_path, language, monkeypatch
):
    window, qapp = settings_window
    window.apply_ui_language(language)
    settings_index = next(i for i, route in enumerate(PAGE_ROUTES) if route.route_id == "settings")
    window.set_page(settings_index)
    window.show()
    qapp.processEvents()
    global_config_editor._ensure_yaml_request_tracking(window)

    status = window.global_config_status
    source_path = str(tmp_path / "mutagen.yml")
    digest = "a" * 64
    global_config_editor._show_loaded_snapshot(
        window, source_path, SimpleNamespace(valid=True, sha256=digest)
    )
    loaded_details = status.accessibleDescription()
    assert source_path in loaded_details
    assert digest in loaded_details
    assert status.toolTip() == loaded_details
    details_button = window.global_yaml_details_button
    assert details_button.isVisible()
    assert details_button.text() == (
        "File details…" if language == "en" else "Podrobnosti o souboru…"
    )
    expected_action_hint = (
        "Show the current YAML file or backup path and SHA-256."
        if language == "en"
        else "Zobrazí cestu k aktuálnímu souboru YAML nebo záloze a kontrolní součet SHA-256."
    )
    assert details_button.toolTip() == expected_action_hint
    assert details_button.accessibleDescription() == expected_action_hint
    dialogs = []
    monkeypatch.setattr(
        QMessageBox,
        "exec",
        lambda dialog: (
            dialogs.append(
                (
                    dialog.windowTitle(),
                    dialog.text(),
                    dialog.textInteractionFlags(),
                    dialog.buttons()[0].text(),
                )
            )
            or 0
        ),
    )
    window.global_config_path_input.setFocus()
    QTest.keyClick(window.global_config_path_input, Qt.Key.Key_Tab)
    qapp.processEvents()
    assert qapp.focusWidget() is details_button
    QTest.keyClick(details_button, Qt.Key.Key_Space)
    assert dialogs[0][0] == (
        "Global YAML file details" if language == "en" else "Podrobnosti globálního YAML"
    )
    assert dialogs[0][1] == loaded_details
    assert dialogs[0][2] & Qt.TextInteractionFlag.TextSelectableByKeyboard
    assert dialogs[0][3] == ("Close" if language == "en" else "Zavřít")
    assert qapp.focusWidget() is details_button

    backup_path = source_path + ".bak"
    saved_details = translate_text(
        "Saved reviewed changes to {path}. Backup: {backup} · new SHA-256 {sha256}", language
    ).format(path=source_path, backup=backup_path, sha256=digest)
    global_config_editor._set_yaml_status(window, "Saved safely.", saved_details)
    assert backup_path in status.accessibleDescription()
    assert digest in status.accessibleDescription()
    assert status.toolTip() == status.accessibleDescription()
    QTest.keyClick(details_button, Qt.Key.Key_Space)
    assert dialogs[1][1] == saved_details

    window.global_config_path_input.setText(str(tmp_path / "another-mutagen.yml"))
    assert status.toolTip() == ""
    assert status.accessibleDescription() == ""
    assert details_button.isHidden()


def test_demo_settings_hide_global_yaml_and_live_host_integrations(settings_window):
    window, qapp = settings_window
    settings_index = next(i for i, route in enumerate(PAGE_ROUTES) if route.route_id == "settings")
    window.set_page(settings_index)
    qapp.processEvents()

    assert window.global_config_path_input.text() == ""
    assert window.global_config_editor.isReadOnly()
    assert "demo" in window.global_config_status.text().casefold()
    page = window.pages.currentWidget()
    for name in (
        "globalYaml.browse",
        "globalYaml.load",
        "globalYaml.recovery",
        "globalYaml.save",
        "settings.manageSSHProfiles",
        "settings.manageNativeProjects",
    ):
        button = page.findChild(QPushButton, name)
        assert button is not None, name
        assert not button.isEnabled(), name
        assert button.toolTip()
        assert button.accessibleDescription() == button.toolTip()

    window.apply_ui_language("cs")
    page = window.pages.currentWidget()
    for name in (
        "globalYaml.browse",
        "globalYaml.load",
        "globalYaml.recovery",
        "globalYaml.save",
        "settings.manageSSHProfiles",
        "settings.manageNativeProjects",
    ):
        button = page.findChild(QPushButton, name)
        assert button.toolTip() == "Tato akce není v demo režimu dostupná."
        assert button.accessibleDescription() == button.toolTip()


def test_demo_settings_callbacks_cannot_touch_host_yaml_or_live_tools(
    settings_window, tmp_path, monkeypatch
):
    window, qapp = settings_window
    settings_index = next(i for i, route in enumerate(PAGE_ROUTES) if route.route_id == "settings")
    window.set_page(settings_index)
    qapp.processEvents()
    target = tmp_path / "mutagen.yml"
    target.write_text("sync:\n  defaults: {}\n", encoding="utf-8")
    window.global_config_path_input.setText(str(target))
    window._global_config_snapshot = load_yaml_file(target)
    window.client.binary = "mutagen.exe"

    actions = []

    class FakeDialog:
        def exec(self):
            return 0

    monkeypatch.setattr(
        global_config_editor.QFileDialog,
        "getOpenFileName",
        lambda *_args, **_kwargs: (actions.append("browse") or "", ""),
    )
    monkeypatch.setattr(
        global_config_editor,
        "_submit_yaml_task",
        lambda *_args, **_kwargs: actions.append("yaml I/O"),
    )
    monkeypatch.setattr(
        global_config_editor.QDialog,
        "exec",
        lambda _dialog: actions.append("recovery dialog"),
    )
    monkeypatch.setattr(
        settings_bundle_controller,
        "NativeProjectManagerDialog",
        lambda *_args, **_kwargs: (actions.append("native project manager"), FakeDialog())[1],
    )
    monkeypatch.setattr(
        settings_bundle_controller,
        "SSHProfileManagerDialog",
        lambda *_args, **_kwargs: (actions.append("SSH profile manager"), FakeDialog())[1],
    )

    window.browse_global_config()
    window.load_global_config()
    window.preview_global_config()
    window.manage_native_projects()
    window.manage_ssh_profiles()

    assert actions == []
