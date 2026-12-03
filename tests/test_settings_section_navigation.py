"""Keyboard and compact-layout coverage for settings section jumps."""

import os
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QScrollArea

from app import MainWindow
from mutaui.ui.page_shell import PAGE_ROUTES
from mutaui.ui.preferences import active_language, set_active_language
from mutaui.ui.settings_registry import setting_tooltip


@pytest.fixture
def settings_window():
    app = QApplication.instance() or QApplication([])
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
