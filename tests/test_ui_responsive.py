"""Regression checks for narrow windows and live theme changes."""

import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QModelIndex, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QAccessible, QColor, QFontDatabase, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QFormLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
)

from app import MainWindow
from mutaui.ui.page_shell import PAGE_ROUTES
from mutaui.ui.preferences import active_language, set_active_language, theme_color
from mutaui.ui.quick_navigator import QuickNavigator
from mutaui.ui.theme_constants import BLUE


@pytest.fixture
def demo_window(monkeypatch, tmp_path):
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    language = active_language()
    app = QApplication.instance() or QApplication([])
    if not QFontDatabase.families() and "WINDIR" in os.environ:
        QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"]) / "Fonts/segoeui.ttf"))
    window = MainWindow(demo=True)
    try:
        window.set_ui_mode("advanced")
        window.apply_ui_language("cs")
        window.resize(900, 675)
        window.show()
        app.processEvents()
        window.apply_snapshot(window.snapshot)
        yield app, window
    finally:
        window._allow_exit = True
        if not window.close():
            from PySide6.QtTest import QTest

            for _ in range(500):
                app.processEvents()
                if not window.isVisible():
                    break
                QTest.qWait(10)
            assert not window.isVisible(), "The responsive test window did not close"
        window.history.close()
        # Closing hides the Qt window but leaves it and its widgets alive.
        window.deleteLater()
        QCoreApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)
        app.processEvents()
        set_active_language(language)


def test_settings_numeric_field_leaves_wheel_for_scroll_and_allows_keys(demo_window):
    app, window = demo_window
    window.set_page(5)
    field = window.quiet_after_input
    field.setFocus()
    app.processEvents()
    before = field.value()
    event = QWheelEvent(
        QPointF(),
        QPointF(),
        QPoint(),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.ScrollUpdate,
        False,
    )
    QApplication.sendEvent(field, event)
    assert not event.isAccepted()
    assert field.value() == before
    QTest.keyClick(field, Qt.Key.Key_Up)
    assert field.value() == before + 1


def test_initial_window_geometry_fits_small_high_dpi_screen(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    available = QRect(0, 0, 480, 270)
    screen = SimpleNamespace(availableGeometry=lambda: available)
    monkeypatch.setattr(MainWindow, "screen", lambda _self: screen)
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    language = active_language()
    window = MainWindow(demo=True)
    try:
        window.show()
        app.processEvents()
        assert window.minimumWidth() <= available.width()
        assert window.minimumHeight() <= available.height()
        assert window.width() <= available.width()
        assert window.height() <= available.height()
    finally:
        window._allow_exit = True
        window.close()
        window.history.close()
        set_active_language(language)


def test_czech_navigation_preserves_heading_and_buttons_in_narrow_window(demo_window):
    app, window = demo_window
    for index in range(len(PAGE_ROUTES)):
        window.set_page(index)
        app.processEvents()
        assert window.page_name.width() >= window.page_name.fontMetrics().horizontalAdvance(
            window.page_name.text()
        )
        assert window.refresh_btn.width() >= window.refresh_btn.sizeHint().width()
    nav_viewport = window.sidebar.findChild(QScrollArea).viewport()
    active = window.nav[-1]
    bottom = active.mapTo(nav_viewport, active.rect().bottomLeft())
    assert 0 <= bottom.y() < nav_viewport.height()
    active_bounds = active.rect().translated(active.mapTo(nav_viewport, active.rect().topLeft()))
    assert nav_viewport.rect().intersects(active_bounds)


def test_overview_fits_compact_window_with_accessible_icon_navigation(demo_window):
    app, window = demo_window
    width = 432
    if width < window.minimumWidth():
        window.setMinimumSize(width, window.minimumHeight())
    window.resize(width, 675)
    app.processEvents()

    assert window.sidebar.width() == 64
    assert window.nav[0].text() == ""
    czech_name = window.nav[0].accessibleName()
    assert czech_name
    assert window.pages.currentWidget().horizontalScrollBar().maximum() == 0

    window.apply_ui_language("en")
    app.processEvents()
    assert window.nav[0].text() == ""
    assert window.nav[0].accessibleName() != czech_name


@pytest.mark.parametrize(("width", "height"), [(1380, 900), (720, 675)])
@pytest.mark.parametrize("language", ["en", "cs"])
def test_overview_resource_values_fit_on_first_sample(demo_window, width, height, language):
    app, window = demo_window
    window.resize(width, height)
    window.apply_ui_language(language)
    window.set_page(0)
    values = (window.cpu_value, window.mem_value)
    for value in values:
        value.setText("—")
    app.processEvents()

    window.refresh_resources()

    assert tuple(value.text() for value in values) == ("4.8 %", "121.0 MB")
    for value in values:
        assert value.contentsRect().width() >= value.sizeHint().width()


def test_basic_navigation_keeps_only_the_current_advanced_route(demo_window):
    app, window = demo_window
    window.set_ui_mode("basic")
    window.set_page(9)
    app.processEvents()
    assert window.nav[9].isVisible()
    assert window.nav_section_labels["endpoints"].isVisible()

    window.set_page(0)
    app.processEvents()
    assert window.nav[9].isHidden()
    assert window.nav_section_labels["endpoints"].isHidden()


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_session_filter_reports_no_matches_and_can_be_cleared(demo_window, kind, monkeypatch):
    app, window = demo_window
    window.set_page(1 if kind == "sync" else 2)
    search = getattr(window, f"{kind}_search")
    table = getattr(window, f"{kind}_table")
    announcements = []
    monkeypatch.setattr(
        "mutaui.ui.controllers.session_table_controller.announce_accessible_message",
        lambda _widget, text: announcements.append(text),
    )
    search.setText("nonexistent-session")
    window.statusBar().clearMessage()
    app.processEvents()
    feedback = window.findChild(QLabel, f"{kind}FilterFeedback")
    clear = window.findChild(QPushButton, f"{kind}ClearFilters")
    assert feedback.isVisible()
    assert feedback.text() == "Žádné relace neodpovídají. Upravte hledání nebo zrušte filtry."
    assert table.isHidden()
    assert announcements == [feedback.text()]
    search.setText("still-nonexistent")
    app.processEvents()
    assert announcements == [feedback.text()]

    clear.setFocus()
    QTest.keyClick(clear, Qt.Key.Key_Space)
    app.processEvents()
    assert search.text() == ""
    assert search.hasFocus()
    assert feedback.isHidden()
    assert table.isVisible()


def test_sync_search_description_and_status_search_follow_language(demo_window):
    app, window = demo_window
    search = window.sync_search

    for language, placeholder in (
        ("en", "Search sessions…"),
        ("cs", "Hledat relace…"),
    ):
        window.apply_ui_language(language)
        assert search.placeholderText() == placeholder
        assert search.accessibleName() == (
            "Search sessions by name, endpoint, or status…"
            if language == "en"
            else "Hledat relace podle názvu, koncového bodu nebo stavu…"
        )
        assert search.toolTip() == (
            "Searches session names, endpoints, and statuses"
            if language == "en"
            else "Prohledává názvy relací, koncové body a stavy"
        )
        model = window.sync_table.model()
        for column in (0, 1, 2, 3):
            row, value = next(
                (row, str(model.data(model.index(row, column), Qt.ItemDataRole.DisplayRole)))
                for row in range(model.rowCount())
                if model.data(model.index(row, column), Qt.ItemDataRole.DisplayRole)
            )
            search.setText(value)
            window.filter_table("sync")
            app.processEvents()
            assert not window.sync_table.isRowHidden(row)


def test_quick_navigator_has_czech_accessible_names(demo_window):
    _, window = demo_window
    navigator = QuickNavigator(window)
    assert navigator.search.accessibleName() == "Hledat stránky, relace a příkazy"
    assert navigator.list.accessibleName() == "Výsledky hledání"


@pytest.mark.parametrize(
    ("kind", "page", "status", "label"),
    [("sync", 1, "watching", "sleduje změny"), ("forward", 2, "forwarding", "přesměrovává")],
)
def test_live_session_status_is_spoken_in_czech(demo_window, kind, page, status, label):
    _, window = demo_window
    session = {"identifier": "test-session", "name": "Test", "status": status}
    window.apply_snapshot(replace(window.snapshot, **{kind: [session]}))
    window.set_page(page)
    table = getattr(window, f"{kind}_table")
    table.setCurrentIndex(table.model().index(0, 0))
    assert table.model().index(0, 1).data(Qt.ItemDataRole.AccessibleTextRole) == label.capitalize()
    detail = QAccessible.queryAccessibleInterface(getattr(window, f"{kind}_details"))
    assert label.capitalize() in detail.text(QAccessible.Text.Name)


@pytest.mark.parametrize(("kind", "page_index"), [("sync", 1), ("forward", 2)])
@pytest.mark.parametrize("focus_suffix", ["table", "search"])
@pytest.mark.parametrize(
    ("language", "button_text"),
    [("en", "Show details · Alt+D"), ("cs", "Zobrazit detail · Alt+D")],
)
def test_short_session_page_has_localized_keyboard_jump_to_selected_details(
    demo_window, kind, page_index, language, button_text, focus_suffix
):
    app, window = demo_window
    window.resize(720, 520)
    window.apply_ui_language(language)
    window.set_page(page_index)
    table = getattr(window, f"{kind}_table")
    table.setCurrentIndex(table.model().index(0, 0))
    focused = getattr(window, f"{kind}_{focus_suffix}")
    focused.setFocus()
    app.processEvents()

    button = getattr(window, f"{kind}_details_button")
    assert button.isEnabled()
    assert button.text() == button_text
    page = window.pages.widget(page_index)
    button_pos = button.mapTo(page.viewport(), button.rect().topLeft())
    assert page.viewport().rect().contains(button_pos)
    QTest.keyClick(focused, Qt.Key.Key_D, Qt.KeyboardModifier.AltModifier)
    app.processEvents()
    target = getattr(window, f"{kind}_details")
    target_pos = target.mapTo(page.viewport(), target.rect().topLeft())
    assert target.hasFocus()
    assert page.viewport().rect().contains(target_pos)
    assert (
        target_pos.y() < 50
        or page.verticalScrollBar().value() == page.verticalScrollBar().maximum()
    )
    assert target_pos.y() + min(target.height(), 100) <= page.viewport().height()
    assert target.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByKeyboard
    if language == "cs":
        controls = getattr(window, f"{kind}_controls")
        assert controls["terminate"].text() == "Ukončit relaci"
        if kind == "sync":
            assert controls["reset"].text() == "Resetovat historii"
            assert "Problémy:" in target.text()
            assert "Issues:" not in target.text()
        else:
            assert "Celkem:" in target.text()
            assert "Total:" not in target.text()


@pytest.mark.parametrize(("kind", "page_index"), [("sync", 1), ("forward", 2)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_session_detail_draws_focus_ring(demo_window, kind, page_index, theme):
    app, window = demo_window
    window.apply_theme(theme)
    window.set_page(page_index)
    table = getattr(window, f"{kind}_table")
    table.setCurrentIndex(table.model().index(0, 0))
    table.setFocus()
    app.processEvents()
    detail = getattr(window, f"{kind}_details")
    focus_color = QColor(theme_color(BLUE, theme))

    def border_color():
        image = detail.grab().toImage()
        return image.pixelColor(round(image.width() / 2), 0)

    assert border_color() != focus_color
    QTest.keyClick(table, Qt.Key.Key_D, Qt.KeyboardModifier.AltModifier)
    app.processEvents()
    assert detail.hasFocus()
    assert border_color() == focus_color


@pytest.mark.parametrize(("kind", "page_index"), [("sync", 1), ("forward", 2)])
@pytest.mark.parametrize("language", ["en", "cs"])
def test_session_details_empty_state_explains_selection(demo_window, kind, page_index, language):
    app, window = demo_window
    window.apply_ui_language(language)
    window.set_page(page_index)
    table = getattr(window, f"{kind}_table")
    table.selectionModel().clear()
    window.refresh_detail(kind)
    app.processEvents()
    details = getattr(window, f"{kind}_details")
    expected = (
        "Select a session to see its details and actions."
        if language == "en"
        else "Vyberte relaci. Zobrazí se podrobnosti a dostupné akce."
    )
    assert details.text() == expected
    assert details.focusPolicy() == Qt.FocusPolicy.NoFocus
    assert not getattr(window, f"{kind}_details_button").isEnabled()


def test_bulk_confirmation_names_its_scope_under_a_table_filter(demo_window, monkeypatch):
    _, window = demo_window
    window.set_page(1)
    window.sync_search.setText("web-project")
    window.demo = False
    monkeypatch.setattr(window.client, "binary", window.snapshot.binary)
    prompts = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args: prompts.append(args[2]) or QMessageBox.StandardButton.No,
    )

    window.bulk_action("sync", "pause")

    assert "Filtry tabulky rozsah této akce nemění." in prompts[0]
    assert "sync_demo_alpha" in prompts[0]
    assert "sync_demo_beta" in prompts[0]


def test_dark_onboarding_pages_use_dark_canvas(demo_window):
    app, window = demo_window
    window.apply_theme("dark")
    window.open_onboarding()
    wizard = window.onboarding_wizard
    try:
        for index in range(3):
            app.processEvents()
            image = wizard.grab().toImage()
            assert image.pixelColor(image.width() - 30, image.height() - 90).lightness() < 90, index
            if index < 2:
                wizard.next()
    finally:
        wizard.reject()


def test_onboarding_does_not_claim_untested_local_sync_is_ready(demo_window, monkeypatch):
    _, window = demo_window
    monkeypatch.setattr(window.client, "binary", window.snapshot.binary)
    window.open_onboarding()
    try:
        assert window.onboarding_test_status.text() == "Místní test zatím neproběhl."
    finally:
        window.onboarding_wizard.reject()


def test_settings_appearance_labels_follow_live_language_switch(demo_window):
    _, window = demo_window
    window.set_page(5)
    form = next(
        layout
        for layout in window.findChildren(QFormLayout)
        if layout.labelForField(window.theme_input) is not None
    )
    theme_label = form.labelForField(window.theme_input)
    language_label = form.labelForField(window.language_input)
    assert (theme_label.text(), language_label.text()) == ("Vzhled", "Jazyk")

    window.apply_ui_language("en")

    assert (theme_label.text(), language_label.text()) == ("Theme", "Language")


def test_session_status_foreground_follows_live_theme(demo_window):
    _, window = demo_window
    model = window.sync_table.model()
    status = model.index(0, 1)
    assert status.isValid()
    window.apply_theme("dark")
    dark = model.data(status, Qt.ItemDataRole.ForegroundRole)
    window.apply_theme("light")
    light = model.data(status, Qt.ItemDataRole.ForegroundRole)
    assert dark.lightness() > 125
    assert light.lightness() < 125


@pytest.mark.parametrize("width", [720, 900])
def test_primary_scroll_pages_keep_actions_in_viewport(demo_window, width):
    app, window = demo_window
    if width < window.minimumWidth():
        window.setMinimumSize(width, window.minimumHeight())
    window.resize(width, 675)
    app.processEvents()
    for index in range(len(PAGE_ROUTES)):
        window.set_page(index)
        app.processEvents()
        page = window.pages.currentWidget()
        assert isinstance(page, QScrollArea)
        assert page.horizontalScrollBar().maximum() == 0, PAGE_ROUTES[index].route_id


@pytest.mark.parametrize(("width", "compact"), [(760, True), (960, True), (1380, False)])
@pytest.mark.parametrize("language", ["en", "cs"])
@pytest.mark.parametrize(("kind", "page_index"), [("sync", 1), ("forward", 2)])
def test_session_create_action_fits_with_and_without_selection(
    demo_window, width, compact, language, kind, page_index
):
    app, window = demo_window
    window.resize(width, 675)
    window.apply_ui_language(language)
    window.set_page(page_index)
    app.processEvents()
    page = window.pages.currentWidget()
    table = getattr(window, f"{kind}_table")
    header = getattr(window, f"{kind}_session_header")
    for index in (QModelIndex(), table.model().index(0, 0)):
        table.setCurrentIndex(index)
        window.refresh_detail(kind)
        app.processEvents()
        title = header.itemAt(0).layout().itemAt(0).widget()
        create_button = header.itemAt(1).widget()
        assert page.horizontalScrollBar().maximum() == 0
        assert table.verticalScrollBar().maximum() == 0
        assert create_button.isVisible() and create_button.isEnabled()
        assert create_button.width() >= create_button.sizeHint().width()
        button_right = create_button.mapTo(page.viewport(), QPoint()).x() + create_button.width()
        assert button_right <= page.viewport().width()
        if compact:
            assert create_button.y() > title.geometry().bottom()
        else:
            assert create_button.x() > title.geometry().right()


@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_advanced_session_dialog_keeps_confirmation_visible(demo_window, kind):
    from PySide6.QtWidgets import QDialogButtonBox

    from mutaui.ui.session_dialog import SessionDialog

    app, window = demo_window
    dialog = SessionDialog(kind, window, ui_mode="advanced")
    try:
        dialog.resize(640, 500)
        dialog.show()
        app.processEvents()
        buttons = dialog.findChild(QDialogButtonBox)
        assert dialog.height() == 500
        assert buttons.geometry().bottom() < dialog.height()
        scroll = dialog.findChild(QScrollArea)
        assert scroll.verticalScrollBar().maximum() > 0
        assert scroll.horizontalScrollBar().maximum() == 0
    finally:
        dialog.close()


def test_quick_navigation_accepts_unaccented_czech_and_reports_no_matches(demo_window):
    from mutaui.ui.quick_navigator import QuickNavigator

    _, window = demo_window
    navigator = QuickNavigator(window)
    try:
        navigator.search.setText("presmerovani")
        assert navigator.list.count() >= 1
        assert navigator.list.item(0).data(Qt.ItemDataRole.UserRole) == 2
        navigator.search.setText("nonexistent navigation result")
        assert navigator.list.count() == 0
        assert not navigator.no_results.isHidden()
    finally:
        navigator.close()


def test_conflict_inspector_keeps_actions_in_compact_dialog(demo_window):
    from mutaui.adapters.mutagen_snapshot import from_session_dict
    from mutaui.ui.conflict_inspector_dialog import ConflictInspectorDialog

    app, window = demo_window
    observed_at = window.snapshot.sync_observed_at
    assert observed_at is not None
    raw = {**window.snapshot.sync[0], "conflicts": [{"root": "fixture.txt"}]}
    snapshot = from_session_dict("sync", raw, measured_at=observed_at)
    dialog = ConflictInspectorDialog([snapshot], window)
    try:
        dialog.resize(820, 540)
        dialog.show()
        app.processEvents()
        scroll = dialog.findChild(QScrollArea)
        assert dialog.width() == 820
        assert scroll.verticalScrollBar().maximum() > 0
        scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
        app.processEvents()
        compare = QRect(
            dialog.compare_remote_local.mapTo(scroll.viewport(), QPoint()),
            dialog.compare_remote_local.size(),
        )
        assert scroll.viewport().rect().contains(compare)
    finally:
        dialog.close()


def test_troubleshooter_heading_uses_the_light_theme_and_actions_wrap(demo_window):
    from PySide6.QtWidgets import QLabel

    from mutaui.ui.troubleshooter_dialog import TroubleshooterDialog

    app, window = demo_window
    window.apply_theme("light")
    dialog = TroubleshooterDialog(
        [], on_refresh=lambda: None, on_open_settings=lambda _: None, parent=window
    )
    try:
        dialog.resize(640, 500)
        dialog.show()
        app.processEvents()
        title = next(
            label
            for label in dialog.findChildren(QLabel)
            if label.text() == "Diagnostický pomocník Mutagenu"
        )
        assert title.palette().color(title.foregroundRole()).lightness() < 125
        assert dialog.width() == 640
        assert dialog.rect().contains(dialog.refresh_btn.geometry())
    finally:
        dialog.close()


def _wait_for_wrapped_detail_layout(details: QLabel) -> None:
    for _ in range(50):
        if details.width() > 0 and details.height() >= details.heightForWidth(details.width()):
            return
        QTest.qWait(20)
    assert details.height() >= details.heightForWidth(details.width())


def test_session_actions_appear_only_after_selecting_a_session(demo_window):
    app, window = demo_window
    window.resize(1380, 900)
    window.set_page(1)
    app.processEvents()
    assert window.sync_selection_actions.isHidden()

    window.sync_table.selectRow(0)
    card = window.sync_detail_card
    details = window.sync_details
    _wait_for_wrapped_detail_layout(details)
    assert window.sync_selection_actions.isVisible()
    pause = window.sync_controls["pause"]
    terminate = window.sync_controls["terminate"]
    assert pause.mapTo(card, pause.rect().bottomLeft()).y() < details.geometry().top()
    assert details.height() >= details.heightForWidth(details.width())
    assert details.geometry().bottom() < terminate.mapTo(card, QPoint()).y()
    table = window.sync_table
    table.setFocus()
    QTest.keyClick(table, Qt.Key.Key_D, Qt.KeyboardModifier.AltModifier)
    app.processEvents()
    assert details.hasFocus()
    page = window.pages.widget(1)
    assert page.viewport().rect().contains(details.mapTo(page.viewport(), QPoint()))
    window.apply_theme("light")
    assert "color:#17212B" in window.sync_details.text()
    window.apply_theme("dark")
    assert "color:#F1F6FA" in window.sync_details.text()

    window.sync_table.selectionModel().clear()
    app.processEvents()
    assert window.sync_selection_actions.isHidden()


def test_long_session_details_expand_and_scroll_to_the_end(demo_window):
    app, window = demo_window
    window.resize(720, 675)
    window.set_page(1)
    session = window.snapshot.sync[0]
    session["lastError"] = " ".join(
        f"Diagnostic detail segment {index} remains available to the operator."
        for index in range(120)
    )
    window.sync_table.selectRow(0)
    window.refresh_detail("sync")
    app.processEvents()

    details = window.sync_details
    page = window.pages.widget(1)
    scroll_bar = page.verticalScrollBar()
    _wait_for_wrapped_detail_layout(details)
    assert details.height() >= details.heightForWidth(details.width())
    assert details.height() > page.viewport().height()
    assert scroll_bar.maximum() > 0

    window.sync_table.setFocus()
    QTest.keyClick(window.sync_table, Qt.Key.Key_D, Qt.KeyboardModifier.AltModifier)
    app.processEvents()
    assert details.hasFocus()
    details_bottom_in_content = details.mapTo(page.widget(), QPoint(0, details.height())).y()
    scroll_bar.setValue(max(0, details_bottom_in_content - page.viewport().height()))
    app.processEvents()
    bottom_in_view = details.mapTo(page.viewport(), QPoint(0, details.height())).y()
    assert 0 < bottom_in_view <= page.viewport().height()


def test_overview_exposes_both_creation_workflows(demo_window, monkeypatch):
    from PySide6.QtWidgets import QPushButton

    _, window = demo_window
    requested = []
    monkeypatch.setattr(window, "create_session", requested.append)
    window.set_page(0)
    next(
        button
        for button in window.findChildren(QPushButton)
        if button.property("mutauiActionId") == "overviewCreateSync"
    ).click()
    window.findChild(QPushButton, "overviewCreateForward").click()
    assert requested == ["sync", "forward"]


def test_demo_overview_creation_buttons_explain_disabled_actions_in_both_languages(
    demo_window,
):
    _, window = demo_window
    sync_button = next(
        button
        for button in window.findChildren(QPushButton)
        if button.property("mutauiActionId") == "overviewCreateSync"
    )
    forward_button = window.findChild(QPushButton, "overviewCreateForward")
    buttons = (sync_button, forward_button)

    assert all(button.isEnabled() for button in buttons)
    assert all(button.toolTip() == "V demo režimu jsou akce vypnuté." for button in buttons)

    window.apply_ui_language("en")

    assert all(button.toolTip() == "Actions are disabled in demo mode." for button in buttons)


def test_history_search_follows_selected_tab_and_finds_next_event(demo_window, monkeypatch):
    app, window = demo_window
    window.set_page(3)
    app.processEvents()
    calls = []
    monkeypatch.setattr(window.event_search, "setFocus", lambda: calls.append("events"))
    monkeypatch.setattr(window.tail_filter, "setFocus", lambda: calls.append("file"))
    window.event_search.setText("marker")
    window.log_view.setPlainText("message\nmarker first\nmarker second")
    window.find_next_event()
    assert window.log_view.textCursor().selectedText() == "marker"
    first = window.log_view.textCursor().selectionStart()
    window.find_next_event()
    assert window.log_view.textCursor().selectionStart() > first
    window.focus_search()
    window.history_tabs.setCurrentIndex(1)
    window.focus_search()
    assert calls == ["events", "file"]


def test_flow_layout_wraps_visible_controls_and_allows_removal():
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QWidget

    from mutaui.ui.widgets.flow_layout import FlowLayout

    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    layout = FlowLayout()
    parent.setLayout(layout)
    first, second = QPushButton("First action"), QPushButton("Second action")
    layout.addWidget(first)
    layout.addWidget(second)
    parent.show()
    app.processEvents()

    width = max(first.sizeHint().width(), second.sizeHint().width())
    layout.setGeometry(QRect(0, 0, width, 200))
    assert second.y() >= first.y() + first.height()
    assert layout.heightForWidth(width) >= first.height() + second.height()
    assert layout.minimumSize().width() >= max(first.minimumSizeHint().width(), 0)
    assert layout.itemAt(-1) is None
    assert layout.takeAt(2) is None
    removed = layout.takeAt(1)
    assert removed is not None and removed.widget() is second
    assert layout.count() == 1
    parent.close()


def test_quick_navigator_handles_empty_results_and_arrow_boundaries():
    from PySide6.QtTest import QTest

    from mutaui.ui.quick_navigator import QuickNavigator

    app = QApplication.instance() or QApplication([])
    navigator = QuickNavigator(None)
    navigator.show()
    app.processEvents()
    navigator.list.setCurrentRow(0)
    QTest.keyClick(navigator.search, Qt.Key.Key_Up)
    assert navigator.list.currentRow() == 0
    last = navigator.list.count() - 1
    navigator.list.setCurrentRow(last)
    QTest.keyClick(navigator.search, Qt.Key.Key_Down)
    assert navigator.list.currentRow() == last
    navigator.search.setText("no matching route 987654321")
    assert navigator.list.count() == 0
    QTest.keyClick(navigator.search, Qt.Key.Key_Down)
    QTest.keyClick(navigator.search, Qt.Key.Key_Up)
    navigator.choose()
    assert navigator.isVisible()
    navigator.close()


def test_flow_layout_ignores_hidden_controls_and_measures_wrapped_text():
    from mutaui.ui.widgets.flow_layout import FlowLayout

    app = QApplication.instance() or QApplication([])
    parent = QLabel()
    layout = FlowLayout()
    parent.setLayout(layout)
    wrapped = QLabel("A long explanation that must wrap in a narrow layout")
    wrapped.setWordWrap(True)
    hidden = QPushButton("Hidden action")
    layout.addWidget(wrapped)
    layout.addWidget(hidden)
    parent.show()
    hidden.hide()
    app.processEvents()

    width = 90
    assert wrapped.hasHeightForWidth()
    assert layout.heightForWidth(width) == wrapped.heightForWidth(width)
    assert layout.minimumSize() == wrapped.minimumSizeHint()
    assert layout.sizeHint() == wrapped.sizeHint()
    parent.close()


@pytest.mark.parametrize(
    ("czech", "retry_label"),
    [(False, "Refresh failed. Retry"), (True, "Kontrola selhala. Zkusit znovu")],
)
def test_troubleshooter_refresh_failure_allows_retry(demo_window, czech, retry_label):
    from mutaui.ui.troubleshooter_dialog import TroubleshooterDialog

    _, window = demo_window
    calls = []

    def fail_refresh():
        calls.append("refresh")
        raise RuntimeError("Refresh failed")

    dialog = TroubleshooterDialog([], on_refresh=fail_refresh, parent=window)
    dialog._czech = czech
    dialog._refresh_status()
    assert calls == ["refresh"]
    assert dialog.refresh_btn.isEnabled()
    assert dialog.refresh_btn.text() == retry_label
    dialog._refresh_status()
    assert calls == ["refresh", "refresh"]
    dialog.refresh_btn.setEnabled(False)
    dialog._refresh_status()
    assert calls == ["refresh", "refresh"]
    dialog.close()


def test_troubleshooter_summary_includes_details_and_optional_remedy_commands(
    demo_window, monkeypatch
):
    from types import SimpleNamespace

    from mutaui.ui.troubleshooter_dialog import TroubleshooterDialog

    _, window = demo_window
    dialog = TroubleshooterDialog([], parent=window)
    identity = SimpleNamespace(identifier="session-1", name="Important sync")
    dialog._sessions = [SimpleNamespace(identity=identity, state="watching", stale_reason=None)]
    dialog.session_combo.clear()
    dialog.session_combo.addItem("Important sync", "session-1")
    dialog.session_combo.setCurrentIndex(0)
    issues = [
        SimpleNamespace(
            severity="error", certainty="confirmed",
            code="inotify_limit",
            explanation="Watch limit reached",
            technical_detail="  backend detail  ",
        ),
        SimpleNamespace(
            severity="warning", certainty="possible",
            code="unknown_code",
            explanation="Other issue",
            technical_detail="",
        ),
    ]
    monkeypatch.setattr(dialog, "_issues_for_session", lambda _identifier: issues)

    summary = dialog._generate_diagnostic_summary()
    assert "Important sync" in summary
    detail_label = "Podrobnosti" if dialog._czech else "Detail"
    assert f"{detail_label}: backend detail" in summary
    command_label = "Příkaz" if dialog._czech else "Command"
    assert f"{command_label}: sudo sysctl -w fs.inotify.max_user_watches=524288" in summary
    assert "Other issue" in summary
    assert summary.count(f"{command_label}:") == 1
    dialog.close()


@pytest.mark.parametrize(
    ("kind", "source", "destination"),
    [
        ("sync", "C:/source", "user@host:/target"),
        ("forward", "tcp:127.0.0.1:8080", "tcp:localhost:9000"),
    ],
)
def test_safe_session_creation_does_not_prompt_for_risky_modes(
    demo_window, monkeypatch, kind, source, destination
):
    from mutaui.ui.session_dialog import SessionDialog

    _, window = demo_window
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: pytest.fail("Unexpected warning"))
    dialog = SessionDialog(kind, window, ui_mode="advanced", executable="mutagen.exe")
    dialog.a.setText(source)
    dialog.b.setText(destination)
    dialog.validate()
    assert dialog.result() == dialog.DialogCode.Accepted
    dialog.close()


@pytest.mark.parametrize(("kind", "index"), [("sync", 1), ("forward", 2)])
@pytest.mark.parametrize("language", ["en", "cs"])
def test_selected_session_detail_starts_with_identity_and_status(
    demo_window, kind, index, language
):
    app, window = demo_window
    window.apply_ui_language(language)
    window.set_page(index)
    table = getattr(window, f"{kind}_table")
    table.setCurrentIndex(table.model().index(0, 0))
    app.processEvents()
    details = getattr(window, f"{kind}_details")
    session = window.selected_session(kind)
    assert session is not None
    text = details.text()
    name_heading = "Session name" if language == "en" else "Název relace"
    state_heading = "Session status" if language == "en" else "Stav relace"
    identifier_heading = "IDENTIFIER" if language == "en" else "IDENTIFIKÁTOR"
    assert text.index(name_heading) < text.index(state_heading) < text.index(identifier_heading)
    assert str(session["name"]) in text
    if kind == "sync":
        endpoint = "Endpoint A (ALPHA)" if language == "en" else "Koncový bod A (ALPHA)"
        assert endpoint in text


@pytest.mark.parametrize(("width", "height"), [(1380, 900), (720, 675)])
@pytest.mark.parametrize(
    ("language", "hint"),
    [
        ("en", "Select a session to see its details and actions."),
        ("cs", "Vyberte relaci. Zobrazí se podrobnosti a dostupné akce."),
    ],
)
def test_sync_empty_detail_collapses_without_selecting_and_restores_on_selection(
    demo_window, width, height, language, hint
):
    app, window = demo_window
    window.resize(width, height)
    window.apply_ui_language(language)
    window.set_page(1)
    table = window.sync_table
    table.selectionModel().clear()
    table.setCurrentIndex(QModelIndex())
    window.refresh_detail("sync")
    app.processEvents()

    detail_card = window.sync_details.parentWidget()
    selection_hint = table.parentWidget().findChild(QLabel, "syncSelectionHint")
    assert not table.currentIndex().isValid()
    assert detail_card.isHidden()
    assert selection_hint is not None and selection_hint.isVisible()
    assert selection_hint.text() == hint
    if width >= 1280:
        assert table.width() >= window.pages.widget(1).viewport().width() - 80
    header = table.horizontalHeader()
    assert header.sectionResizeMode(0) == header.ResizeMode.Stretch
    assert header.sectionResizeMode(2) == header.ResizeMode.Stretch
    assert header.sectionResizeMode(3) == header.ResizeMode.Stretch
    assert header.sectionResizeMode(4) == header.ResizeMode.ResizeToContents

    table.selectRow(0)
    table.setFocus()
    app.processEvents()
    assert table.currentIndex().isValid()
    assert not detail_card.isHidden()
    assert selection_hint.isHidden()
    assert window.sync_details_button.isEnabled()
    QTest.keyClick(table, Qt.Key.Key_D, Qt.KeyboardModifier.AltModifier)
    app.processEvents()
    assert window.sync_details.hasFocus()
    page = window.pages.widget(1)
    details_pos = window.sync_details.mapTo(page.viewport(), QPoint())
    assert page.viewport().rect().contains(details_pos)

    table.selectionModel().clear()
    table.setCurrentIndex(QModelIndex())
    app.processEvents()
    assert not table.currentIndex().isValid()
    assert detail_card.isHidden()
    assert selection_hint.isVisible()


@pytest.mark.parametrize("language", ["en", "cs"])
def test_diagnostics_informational_pause_is_not_a_red_problem(demo_window, language):
    app, window = demo_window
    window.apply_ui_language(language)
    window.set_page(7)
    window.update_diagnostics(window.snapshot)
    app.processEvents()
    label = window.diag_problem_count
    expected = (
        "No errors or warnings in this snapshot"
        if language == "en"
        else "V tomto snímku nejsou chyby ani varování"
    )
    from mutaui.ui.theme_constants import BLUE, RED

    assert expected in label.text()
    style = label.property("mutauiBaseStyleSheet")
    assert BLUE in style and RED not in style


def test_demo_daemon_registration_controls_are_disabled(demo_window):
    app, window = demo_window
    window.apply_ui_language("en")
    window.set_page(4)
    app.processEvents()
    controls = {
        button.text(): button
        for button in window.pages.currentWidget().findChildren(QPushButton)
        if button.text() in {"Register", "Unregister"}
    }
    assert set(controls) == {"Register", "Unregister"}
    assert all(not button.isEnabled() for button in controls.values())


@pytest.mark.parametrize(
    ("language", "expected"), [("en", "Simulated data"), ("cs", "Simulovaná data")]
)
def test_demo_endpoint_status_discloses_simulated_source(demo_window, language, expected):
    app, window = demo_window
    window.apply_ui_language(language)
    window.set_page(9)
    window.update_endpoint_details()
    app.processEvents()
    assert expected in window.endpoint_status.text()


@pytest.mark.parametrize("language", ["en", "cs"])
@pytest.mark.parametrize("kind", ["sync", "forward"])
def test_narrow_endpoint_comparison_names_both_sides_without_horizontal_scroll(demo_window, language, kind):
    app, window = demo_window
    window.resize(760, 675)
    window.apply_ui_language(language)
    window.set_page(9)
    combo = window.endpoint_combo
    combo.setCurrentIndex(next(i for i in range(combo.count()) if combo.itemData(i)[0] == kind))
    window.update_endpoint_details()
    app.processEvents()
    expected = {
        ("en", "sync"): ("Endpoint A (ALPHA)", "Endpoint B (BETA)"),
        ("cs", "sync"): ("Koncový bod A (ALPHA)", "Koncový bod B (BETA)"),
        ("en", "forward"): ("Listening address", "Destination address"),
        ("cs", "forward"): ("Adresa naslouchání", "Cílová adresa"),
    }[language, kind]
    assert tuple(window.endpoint_cards[side]["title"].text() for side in ("left", "right")) == expected
    assert window.pages.currentWidget().horizontalScrollBar().maximum() == 0
    refresh_labels = {"Refresh status", "Obnovit stav", "\u21bb Refresh from Mutagen", "\u21bb Obnovit z Mutagenu"}
    refresh_actions = [item for item in window.findChildren(QPushButton)
                       if item.isVisible() and item.text() in refresh_labels]
    assert refresh_actions == [window.refresh_btn]


@pytest.mark.parametrize(
    ("language", "hint"),
    [
        ("en", "Server groups use simulated sessions. Actions are disabled in demo mode."),
        ("cs", "Skupiny serverů vycházejí z ukázkových relací. V demo režimu jsou akce vypnuté."),
    ],
)
def test_demo_server_groups_keep_bulk_actions_unavailable(demo_window, language, hint):
    app, window = demo_window
    window.set_page(10)
    window.apply_ui_language(language)
    window.server_selector.setCurrentIndex(1)
    app.processEvents()

    controls = (
        window.b_srv_sync,
        window.b_srv_pause,
        window.b_srv_resume,
        window.b_fwd_pause,
        window.b_fwd_resume,
        window.server_advanced_button,
    )
    assert all(not control.isEnabled() for control in controls)
    assert any(label.text() == hint for label in window.pages.currentWidget().findChildren(QLabel))


def test_demo_labels_distinguish_mutagen_samples_from_local_application_measures(demo_window):
    _, window = demo_window
    window.apply_ui_language("en")
    assert (
        window.hero_sub.text()
        == "No daemon is connected. Mutagen sessions and metrics are simulated."
    )

    window.set_page(9)
    tooltip = window.endpoint_combo.itemData(0, Qt.ItemDataRole.ToolTipRole)
    assert "ALPHA:" in tooltip and "BETA:" in tooltip
    window.apply_ui_language("cs")
    tooltip = window.endpoint_combo.itemData(0, Qt.ItemDataRole.ToolTipRole)
    assert "\nStav: " in tooltip
    assert window.page_caption.text() == "Porovnání koncových bodů vybrané relace"


@pytest.mark.parametrize(
    ("language", "sample_status", "delete_history", "history_hint"),
    [
        (
            "en",
            "Simulated data",
            "Delete saved history…",
            "Demo events are kept only in this window.",
        ),
        (
            "cs",
            "Simulovaná data",
            "Smazat uloženou historii…",
            "Ukázkové události jsou jen v tomto okně.",
        ),
    ],
)
def test_demo_sessions_and_history_explain_their_data(
    demo_window, language, sample_status, delete_history, history_hint, monkeypatch
):
    _, window = demo_window
    window.apply_ui_language(language)
    assert window.sync_summary.text().endswith(sample_status)
    assert window.forward_summary.text().endswith(sample_status)

    window.set_page(3)
    page = window.pages.currentWidget()
    purge = next(
        (button for button in page.findChildren(QPushButton) if button.text() == delete_history),
        None,
    )
    assert purge is not None
    assert not purge.isEnabled()
    assert any(label.text() == history_hint for label in page.findChildren(QLabel))

    def unexpected_confirmation(*_args):
        pytest.fail("Demo offered permanent history deletion")

    monkeypatch.setattr(QMessageBox, "question", unexpected_confirmation)
    window.purge_database_history()


def test_offline_footer_keeps_the_workspace_visible_in_compact_window(demo_window):
    app, window = demo_window
    window.demo = False
    window.updated.show()
    window.resize(720, 520)
    window.apply_snapshot(window.snapshot)
    app.processEvents()
    healthy_height = window.pages.height()

    offline = replace(
        window.snapshot,
        binary="C:/" + "long-directory/" * 16 + "mutagen.exe",
        daemon=False,
        daemon_state="unavailable",
        sessions_stale=True,
        sync_status="stale",
        forward_status="stale",
        error="Unreachable test daemon.",
    )
    window.apply_snapshot(offline)
    app.processEvents()

    line_height = window.updated.fontMetrics().lineSpacing()
    assert window.pages.height() >= healthy_height - line_height
    assert window.updated.height() <= line_height
    assert window.updated.text() in window.updated.toolTip()
