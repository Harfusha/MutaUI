"""Native offscreen profile paging acceptance; synthetic in-memory inventory only."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from mutaui.services.connection_profiles import ConnectionProfile, ConnectionProfileStore
from mutaui.ui.connection_profiles_dialog import ConnectionProfilesDialog


def _app():
    return QApplication.instance() or QApplication([])


def _store(tmp_path, count):
    store = ConnectionProfileStore(tmp_path / "synthetic-profiles.json")
    store.profiles = [
        ConnectionProfile(
            str(i), f"Profile {i:05}", "sync" if i % 2 == 0 else "forward",
            "./source", "./destination", ("Skupina žluťoučký",) if i % 2 == 0 else ("Other",),
            favorite=i % 3 == 0,
        )
        for i in range(count)
    ]
    return store


def _language(monkeypatch, language):
    monkeypatch.setattr("mutaui.ui.connection_profiles_dialog.active_language", lambda: language)
    monkeypatch.setattr("mutaui.ui.localization.active_language", lambda: language)


def test_large_profile_inventory_keyboard_and_full_search(tmp_path, monkeypatch):
    app = _app()
    _language(monkeypatch, "en")
    store = _store(tmp_path, 10_000)
    dialog = ConnectionProfilesDialog(None, store)
    dialog.show()
    try:
        assert len(store.profiles) == 10_000
        assert dialog.table.rowCount() == 200
        assert not dialog.page_controls.isHidden()
        assert dialog.page_summary.text() == "Profiles 1–200 of 10000"
        assert not dialog.page_previous.isEnabled() and dialog.page_next.isEnabled()
        dialog.table.setFocus()
        app.processEvents()
        QTest.keyClick(dialog.table, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        assert dialog.search_input.hasFocus()
        dialog.table.selectRow(0)
        assert dialog.selected_profile().id == "0"
        dialog.page_next.setFocus()
        QTest.keyClick(dialog.page_next, Qt.Key.Key_Space)
        app.processEvents()
        assert dialog.table.rowCount() == 200
        assert dialog.page_summary.text() == "Profiles 201–400 of 10000"
        assert dialog.selected_profile() is None and not dialog.edit_button.isEnabled()

        # Search beyond the current rendered page, then reveal a saved profile
        # through all 10k rows without silently hiding the result.
        dialog.search_input.setText("Profile 09999")
        assert dialog.table.rowCount() == 1
        assert dialog.page_controls.isHidden()
        dialog.search_input.setText("not matching")
        dialog._select_saved_profile("9999")
        assert dialog.search_input.text() == ""
        assert dialog.page_summary.text() == "Profiles 9801–10000 of 10000"
        assert dialog.selected_profile().id == "9999"
        assert dialog.edit_button.isEnabled() and not dialog.page_next.isEnabled()
        dialog.page_previous.click()
        assert dialog.selected_profile() is None and not dialog.edit_button.isEnabled()
        assert len(store.profiles) == 10_000
        assert not store.path.exists()
    finally:
        dialog.close()


def test_favorite_waits_for_worker_and_keeps_selection(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox, QWidget

    app = _app()
    requests = []
    errors = []

    class Host(QWidget):
        def submit(self, work, result, *, on_error):
            requests.append((work, result, on_error))

    host = Host()
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    profile = store.create("Local", "./a", "./b", kind="sync")
    dialog = ConnectionProfilesDialog(host, store)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(args[2]))
    dialog.table.selectRow(0)
    dialog.favorite_button.click()
    dialog.favorite_button.click()
    assert len(requests) == 1
    assert not dialog.isEnabled() and not store.profiles[0].favorite
    requests.pop()[2]("disk full")
    assert errors == ["disk full"]
    assert dialog.isEnabled() and dialog.selected_profile() == profile
    dialog.favorite_button.click()
    work, result, _ = requests.pop()
    result(work())
    assert dialog.isEnabled() and dialog.selected_profile().id == profile.id
    assert dialog.selected_profile().favorite
    assert ConnectionProfileStore(store.path).profiles[0].favorite
    host.deleteLater()
    app.processEvents()


def test_filtered_selection_moves_to_its_page_in_czech(tmp_path, monkeypatch):
    app = _app()
    _language(monkeypatch, "cs")
    dialog = ConnectionProfilesDialog(None, _store(tmp_path, 1000))
    app.processEvents()
    try:
        dialog._change_page(1)
        dialog._change_page(1)
        dialog.table.selectRow(50)
        assert dialog.selected_profile().id == "450"
        dialog.search_input.setText("zlutoucky")
        assert dialog.selected_profile().id == "450"
        assert dialog.page_summary.text() == "Profily 201–400 z 500"
        assert dialog.edit_button.isEnabled()
    finally:
        dialog.close()


def test_small_inventory_unchanged_and_empty_filters_disable_actions(tmp_path, monkeypatch):
    app = _app()
    _language(monkeypatch, "en")
    dialog = ConnectionProfilesDialog(None, _store(tmp_path, 12))
    app.processEvents()
    try:
        assert dialog.table.rowCount() == 12 and dialog.page_controls.isHidden()
        dialog.table.selectRow(4)
        dialog.refresh()
        assert dialog.selected_profile().id == "4"
        dialog.search_input.setText("missing")
        assert dialog.table.rowCount() == 0
        assert dialog.page_controls.isHidden()
        assert dialog.selected_profile() is None and not dialog.edit_button.isEnabled()
        assert dialog.profile_view.currentWidget() is dialog.empty_state
    finally:
        dialog.close()
