"""Offline quick navigation identity and same-name keyboard selection."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from mutaui.ui.preferences import active_language, set_active_language, translate_text
from mutaui.ui.quick_navigator import QuickNavigator


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def _commands(language):
    commands = []
    for identifier, name in (
        ("sync-fixture-a", "shared-fixture"),
        ("sync-fixture-b", "shared-fixture"),
        ("sync-fixture-unique", "unique-fixture"),
    ):
        for action, template in (
            ("focus_session", "Focus sync: {name}"),
            ("flush_session", "Flush sync: {name}"),
        ):
            english = template.format(name=name)
            title = translate_text(template, language).format(name=name)
            commands.append((action, "sync", identifier, title, f"{english} {title} {identifier}"))
    return commands


@pytest.mark.parametrize("language", ["en", "cs"])
def test_same_named_sessions_have_visible_exact_identity_and_keyboard_selection(qapp, language):
    previous = active_language()
    set_active_language(language)
    navigator = QuickNavigator(None, commands=_commands(language))
    try:
        navigator.show()
        qapp.processEvents()
        navigator.search.setText("shared-fixture")
        assert navigator.list.count() == 4
        labels = [navigator.list.item(i).text() for i in range(4)]
        assert len(set(labels)) == 4
        for index in range(4):
            item = navigator.list.item(index)
            _, action, kind, identifier = item.data(Qt.ItemDataRole.UserRole)
            assert kind == "sync"
            assert action in {"focus_session", "flush_session"}
            assert item.text().endswith(" · " + identifier)
            assert item.toolTip() == item.text()

        # Search by exact stable identity, then navigate and accept a specific
        # action by keyboard. No command handler or actual session is invoked.
        navigator.search.setText("sync-fixture-b")
        assert navigator.list.count() == 2
        assert all(
            navigator.list.item(i).text().endswith(" · sync-fixture-b")
            for i in range(2)
        )
        QTest.keyClick(navigator.search, Qt.Key.Key_Down)
        QTest.keyClick(navigator.search, Qt.Key.Key_Return)
        assert navigator.command == ("flush_session", "sync", "sync-fixture-b")
        assert navigator.target is None
    finally:
        navigator.close()
        set_active_language(previous)
        qapp.processEvents()


def test_unique_command_label_stays_uncluttered_and_dispatch_identity_unchanged(qapp):
    previous = active_language()
    set_active_language("en")
    navigator = QuickNavigator(None, commands=_commands("en"))
    try:
        navigator.search.setText("unique-fixture")
        assert navigator.list.count() == 2
        assert [navigator.list.item(i).text() for i in range(2)] == [
            "Focus sync: unique-fixture", "Flush sync: unique-fixture"
        ]
        navigator.list.setCurrentRow(0)
        navigator.choose()
        assert navigator.command == ("focus_session", "sync", "sync-fixture-unique")
        assert navigator.target is None
    finally:
        navigator.close()
        set_active_language(previous)
        qapp.processEvents()
