import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
)

from mutaui.services.connection_profiles import (
    CURRENT_SCHEMA_VERSION,
    ConnectionProfileStore,
    ProfileStoreError,
    duplicate_profile,
    load_profile_store,
)
from mutaui.ui.connection_profiles_dialog import (
    ConnectionProfilesDialog as _app_ConnectionProfilesDialog,
)
from mutaui.ui.connection_profiles_dialog import (
    _bind_endpoint_labels,
)


def _app():
    return QApplication.instance() or QApplication([])


def test_profile_store_creates_versioned_profiles_with_tags_and_favorites(tmp_path):
    path = tmp_path / "connection-profiles.json"
    store = ConnectionProfileStore(path)

    profile = store.create(
        "Work laptop",
        "C:/Projects/app",
        "dev@example:/srv/app",
        kind="sync",
        tags=("work", "python"),
        favorite=True,
        defaults={"watch.mode": "force-poll", "watch.pollingInterval": 30},
    )

    loaded = load_profile_store(path)
    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == CURRENT_SCHEMA_VERSION
    assert loaded.valid
    assert loaded.profiles == (profile,)
    assert profile.favorite
    assert profile.tags == ("work", "python")


def test_profile_endpoint_labels_follow_selected_type():
    _app()
    kind = QComboBox()
    kind.addItem("Sync", "sync")
    kind.addItem("Forward", "forward")
    form = QFormLayout()
    endpoint_a, endpoint_b = QLineEdit(), QLineEdit()
    form.addRow(QLabel(), endpoint_a)
    form.addRow(QLabel(), endpoint_b)

    _bind_endpoint_labels(form, kind, endpoint_a, endpoint_b)
    assert form.labelForField(endpoint_a).property("mutauiSourceText") == "Endpoint A"
    assert form.labelForField(endpoint_b).property("mutauiSourceText") == "Endpoint B"

    kind.setCurrentIndex(1)
    assert form.labelForField(endpoint_a).property("mutauiSourceText") == "Endpoint A / Source"
    assert form.labelForField(endpoint_b).property("mutauiSourceText") == "Endpoint B / Destination"


def test_profile_manager_preserves_identity_when_toggling_favorite(tmp_path):
    _app()
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    profile = store.create("Build", "./source", "dev@example:/srv", kind="sync")
    dialog = _app_ConnectionProfilesDialog(None, store)
    dialog.table.selectRow(0)

    dialog.toggle_favorite()

    selected = dialog.selected_profile()
    assert selected is not None
    assert selected.id == profile.id
    assert selected.favorite is True
    assert store.profiles[0].id == profile.id
    assert store.profiles[0].favorite is True


def test_profile_manager_empty_selection_is_a_noop(tmp_path, monkeypatch):
    _app()
    dialog = _app_ConnectionProfilesDialog(None, ConnectionProfileStore(tmp_path / "profiles.json"))
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: (_ for _ in ()).throw(AssertionError("No profile should be prompted")),
    )

    dialog.duplicate_selected()
    dialog.toggle_favorite()
    dialog.delete_selected()

    assert not dialog.store.profiles


def test_profile_manager_enter_activates_selected_profile_for_editing(tmp_path, monkeypatch):
    app = _app()
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    store.create("Work", "./source", "dev@example:/srv", kind="sync")
    dialog = _app_ConnectionProfilesDialog(None, store)
    opened = []
    monkeypatch.setattr(
        dialog, "edit_selected", lambda: opened.append(dialog.selected_profile())
    )
    dialog.show()
    dialog.table.setCurrentCell(0, 0)
    dialog.table.setFocus()

    QTest.keyClick(dialog.table, Qt.Key.Key_Enter)
    app.processEvents()

    assert len(opened) == 1
    assert opened[0] is not None
    assert opened[0].name == "Work"
    dialog.close()


def test_profile_manager_new_profile_cancel_and_invalid_defaults_are_safe(tmp_path, monkeypatch):
    _app()
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    dialog = _app_ConnectionProfilesDialog(None, store)
    monkeypatch.setattr(QDialog, "exec", lambda _self: QDialog.DialogCode.Rejected)
    dialog.new_profile()
    assert not store.profiles

    def reject_invalid_defaults(window):
        name, alpha, beta, _tags = window.findChildren(QLineEdit)
        name.setText("Build")
        alpha.setText("./source")
        beta.setText("./target")
        window.findChild(QPlainTextEdit).setPlainText("[]")
        window.show()
        window.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        assert window.isVisible()
        assert any("JSON object" in label.text() for label in window.findChildren(QLabel))
        window.reject()
        return window.result()

    monkeypatch.setattr(QDialog, "exec", reject_invalid_defaults)
    dialog.new_profile()
    assert not store.profiles


def test_profile_manager_creates_and_selects_valid_profile(tmp_path, monkeypatch):
    _app()
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    dialog = _app_ConnectionProfilesDialog(None, store)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))

    def accept_profile(window):
        fields = window.findChildren(QLineEdit)
        for field, value in zip(
            fields,
            ("Build", "./source", "dev@example:/srv", " work, python "),
            strict=True,
        ):
            field.setText(value)
        window.findChild(QPlainTextEdit).setPlainText('{"watch.mode": "force-poll"}')
        window.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        return window.result()

    monkeypatch.setattr(QDialog, "exec", accept_profile)
    dialog.new_profile()

    created = dialog.selected_profile()
    assert warnings == []
    assert created is not None
    assert created.name == "Build"
    assert created.kind == "sync"
    assert created.tags == ("work", "python")
    assert created.defaults == {"watch.mode": "force-poll"}


@pytest.mark.parametrize(
    "operation,name,kind,favorite,tags,expected",
    [
        ("new", "Other forward", "forward", False, "", ("", None, False)),
        ("edit", "Other rename", "sync", True, "", ("", "sync", True)),
        ("new", "Work new", "sync", True, "", ("Work", "sync", True)),
        ("edit", "Other rename", "sync", True, "Work", ("Work", "sync", True)),
        ("cancel", "Other cancel", "forward", False, "", ("Work", "sync", True)),
        ("failure", "Other failure", "forward", False, "", ("Work", "sync", True)),
    ],
)
def test_profile_manager_reveals_saved_profile_without_discarding_matching_filters(
    tmp_path, monkeypatch, operation, name, kind, favorite, tags, expected
):
    _app()
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    original = store.create("Work old", "./old", "./target", kind="sync", favorite=True)

    class CountingManager(_app_ConnectionProfilesDialog):
        def refresh(self, *args):
            self.refresh_count = getattr(self, "refresh_count", 0) + 1
            super().refresh(*args)

    manager = CountingManager(None, store)
    manager.search_input.setText("Work")
    manager.kind_filter.setCurrentIndex(manager.kind_filter.findData("sync"))
    manager.favorites_only.setChecked(True)
    manager.table.selectRow(0)
    assert manager.selected_profile() == original
    before = manager.refresh_count

    def fill_editor(editor):
        for field, value in zip(
            editor.findChildren(QLineEdit), (name, "./source", "./destination", tags), strict=True
        ):
            field.setText(value)
        combo = editor.findChild(QComboBox)
        combo.setCurrentIndex(combo.findData(kind))
        editor.findChild(QCheckBox).setChecked(favorite)
        if operation != "cancel":
            editor.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
            if operation == "failure":
                assert editor.result() != QDialog.DialogCode.Accepted
            else:
                assert editor.result() == QDialog.DialogCode.Accepted
        if operation in {"cancel", "failure"}:
            editor.reject()
        return editor.result()

    if operation == "failure":
        def reject_save(*_args, **_kwargs):
            raise ProfileStoreError("synthetic save rejected")

        monkeypatch.setattr(store, "update", reject_save)
    monkeypatch.setattr(QDialog, "exec", fill_editor)
    try:
        (manager.new_profile if operation == "new" else manager.edit_selected)()
        if operation in {"cancel", "failure"}:
            assert store.profiles == [original]
            saved = original
            assert manager.refresh_count == before
        else:
            saved = next(profile for profile in store.profiles if profile.name == name)
            if operation == "edit":
                assert saved.id == original.id
            assert manager.refresh_count == before + 1
        assert manager.selected_profile() == saved
        assert (
            manager.search_input.text(),
            manager.kind_filter.currentData(),
            manager.favorites_only.isChecked(),
        ) == expected
    finally:
        manager.close()


def test_profile_editor_keeps_inputs_until_invalid_defaults_are_corrected(tmp_path, monkeypatch):
    _app()
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    manager = _app_ConnectionProfilesDialog(None, store)

    def edit_and_save(editor):
        name, alpha, beta, _tags = editor.findChildren(QLineEdit)
        name.setText("Build")
        alpha.setText("./source")
        beta.setText("./target")
        defaults = editor.findChild(QPlainTextEdit)
        defaults.setPlainText("[]")
        save = editor.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save)
        editor.show()
        save.click()
        assert editor.isVisible()
        assert not store.profiles
        assert name.text() == "Build"
        error = next(
            label for label in editor.findChildren(QLabel) if "JSON object" in label.text()
        )
        assert error.isVisible()
        defaults.setPlainText("{}")
        assert error.isHidden()
        save.click()
        return editor.result()

    monkeypatch.setattr(QDialog, "exec", edit_and_save)
    manager.new_profile()

    assert store.profiles[0].name == "Build"


@pytest.mark.parametrize("editing", [False, True])
def test_profile_editor_preserves_input_when_required_fields_are_invalid(tmp_path, monkeypatch, editing):
    _app()
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    if editing:
        store.create("Old", "./old", "./target", kind="sync")
    manager = _app_ConnectionProfilesDialog(None, store)
    if editing:
        manager.table.selectRow(0)

    def edit_and_save(editor):
        name, alpha, beta, tags = editor.findChildren(QLineEdit)
        name.setText(" ")
        alpha.setText("./source")
        beta.setText(" ")
        tags.setText("keep-me")
        save = editor.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save)
        editor.show()
        save.click()
        assert editor.isVisible()
        assert any("120" in item.text() and item.isVisible() for item in editor.findChildren(QLabel))
        name.setText("Build")
        save.click()
        assert editor.isVisible()
        assert any("Endpoint B" in item.text() and "4096" in item.text() and item.isVisible()
                   for item in editor.findChildren(QLabel))
        assert tags.text() == "keep-me"
        assert alpha.text() == "./source"
        beta.setText("./target")
        save.click()
        return editor.result()

    monkeypatch.setattr(QDialog, "exec", edit_and_save)
    if editing:
        manager.edit_selected()
    else:
        manager.new_profile()
    assert len(store.profiles) == 1
    assert store.profiles[0].name == "Build"
    assert store.profiles[0].tags == ("keep-me",)


def test_profile_manager_duplicates_selected_profile_with_new_identity(tmp_path):
    _app()
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    original = store.create("Build", "./source", "dev@example:/srv", kind="sync", tags=("ci",))
    dialog = _app_ConnectionProfilesDialog(None, store)
    dialog.table.selectRow(0)

    dialog.duplicate_selected()

    assert len(store.profiles) == 2
    duplicate = next(profile for profile in store.profiles if profile.id != original.id)
    assert duplicate.id != original.id
    assert duplicate.name == "Build copy"
    assert duplicate.tags == original.tags
    assert dialog.selected_profile() == duplicate


@pytest.mark.parametrize("language", ["en", "cs"])
@pytest.mark.parametrize("fails", [False, True])
def test_profile_manager_duplicate_reveals_copy_under_favorite_filter(
    tmp_path, monkeypatch, language, fails
):
    _app()
    monkeypatch.setattr("mutaui.ui.connection_profiles_dialog.active_language", lambda: language)
    path = tmp_path / "profiles.json"
    store = ConnectionProfileStore(path)
    original = store.create(
        "Work Build", "./source", "./destination", kind="sync",
        tags=("ci",), favorite=True, defaults={"watch.mode": "force-poll"},
    )
    store.create("Other", "./other", "./target", kind="forward", favorite=True)

    class CountingManager(_app_ConnectionProfilesDialog):
        def refresh(self, *args):
            self.refresh_count = getattr(self, "refresh_count", 0) + 1
            super().refresh(*args)

    manager = CountingManager(None, store)
    manager.search_input.setText("Work")
    manager.kind_filter.setCurrentIndex(manager.kind_filter.findData("sync"))
    manager.favorites_only.setChecked(True)
    manager.table.selectRow(0)
    assert manager.selected_profile() == original
    before = manager.refresh_count
    original_bytes = path.read_bytes()
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))

    if fails:
        def reject_duplicate(*_args, **_kwargs):
            raise OSError("synthetic read-only profile store")

        monkeypatch.setattr(store, "add", reject_duplicate)

    try:
        manager.duplicate_selected()
        assert manager.search_input.text() == "Work"
        assert manager.kind_filter.currentData() == "sync"
        assert next(profile for profile in store.profiles if profile.id == original.id) == original
        if fails:
            assert len(store.profiles) == 2
            assert path.read_bytes() == original_bytes
            assert len(warnings) == 1
            assert manager.selected_profile() == original
            assert manager.favorites_only.isChecked()
            assert manager.table.rowCount() == 1
            assert manager.refresh_count == before
        else:
            assert len(store.profiles) == 3
            copy_name = "Work Build kopie" if language == "cs" else "Work Build copy"
            duplicate = next(profile for profile in store.profiles if profile.name == copy_name)
            assert duplicate.id != original.id
            assert duplicate.tags == original.tags
            assert duplicate.defaults == original.defaults
            assert duplicate.endpoint_a == original.endpoint_a
            assert duplicate.endpoint_b == original.endpoint_b
            assert not duplicate.favorite
            assert not warnings
            assert manager.selected_profile() == duplicate
            assert not manager.favorites_only.isChecked()
            assert manager.table.rowCount() == 2
            assert manager.refresh_count == before + 1
            assert manager.edit_button.isEnabled()
    finally:
        manager.close()


def test_profile_manager_delete_requires_confirmation_and_removes_only_local_profile(
    tmp_path, monkeypatch
):
    _app()
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    profile = store.create("Build", "./source", "dev@example:/srv", kind="sync")
    dialog = _app_ConnectionProfilesDialog(None, store)
    dialog.table.selectRow(0)
    answers = iter((QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes))
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: next(answers))

    dialog.delete_selected()
    assert [item.id for item in store.profiles] == [profile.id]
    dialog.table.selectRow(0)
    dialog.delete_selected()

    assert store.profiles == []


def test_profile_manager_reports_local_store_failures(tmp_path, monkeypatch):
    _app()
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    profile = store.create("Build", "./source", "dev@example:/srv", kind="sync")
    dialog = _app_ConnectionProfilesDialog(None, store)
    dialog.table.selectRow(0)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)

    def fail(*_args, **_kwargs):
        raise OSError("profile store is read-only")

    monkeypatch.setattr(store, "add", fail)
    dialog.duplicate_selected()
    monkeypatch.setattr(store, "update", fail)
    dialog.toggle_favorite()
    monkeypatch.setattr(store, "delete", fail)
    dialog.delete_selected()

    assert len(warnings) == 3
    assert all("profile store is read-only" in message for message in warnings)
    assert store.profiles == [profile]


def test_stale_profile_edit_preserves_draft_and_close_reopen_in_czech(tmp_path, monkeypatch):
    _app()
    path = tmp_path / "profiles.json"
    store = ConnectionProfileStore(path)
    profile = store.create("Build", "./source", "dev@example:/srv", kind="sync")
    stale_writer = ConnectionProfileStore(path)
    dialog = _app_ConnectionProfilesDialog(None, store)
    dialog.table.selectRow(0)
    stale_writer.create("Other", "./other", "dev@example:/other", kind="sync")
    monkeypatch.setattr("mutaui.ui.connection_profiles_dialog.active_language", lambda: "cs")

    def edit_stale_profile(editor):
        editor.findChild(QLineEdit).setText("Changed")
        editor.show()
        editor.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        assert editor.isVisible()
        assert editor.findChild(QLineEdit).text() == "Changed"
        notice = next(label.text().casefold() for label in editor.findChildren(QLabel)
                      if "nebyl uložen" in label.text().casefold())
        assert "koncept zůstává otevřený" in notice
        assert "zkopírujte změny" in notice
        assert "znovu otevřete profily připojení" in notice
        editor.reject()
        return editor.result()

    monkeypatch.setattr(QDialog, "exec", edit_stale_profile)
    dialog.edit_selected()
    assert store.profiles == [profile]
    assert len(load_profile_store(path).profiles) == 2


def test_duplicate_gets_new_identity_and_can_change_name(tmp_path):
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    original = store.create("Build", "C:/a", "C:/b", kind="sync", tags=("ci",))

    copy = duplicate_profile(original, name="Build staging")
    store.add(copy)

    assert copy.id != original.id
    assert copy.name == "Build staging"
    assert copy.tags == original.tags
    assert len(store.profiles) == 2


def test_search_filters_by_name_tag_and_favorite(tmp_path):
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    store.create("Work laptop", "a", "b", kind="sync", tags=("work",), favorite=True)
    store.create("Home server", "c", "d", kind="forward", tags=("home",))

    assert [profile.name for profile in store.search("work")] == ["Work laptop"]
    assert [profile.name for profile in store.search(favorites_only=True)] == ["Work laptop"]
    assert [profile.kind for profile in store.search(kind="forward")] == ["forward"]


def test_invalid_json_or_future_schema_is_retained_and_never_overwritten(tmp_path):
    path = tmp_path / "profiles.json"
    original = b"{invalid"
    path.write_bytes(original)

    loaded = load_profile_store(path)
    assert not loaded.valid
    assert path.read_bytes() == original
    with pytest.raises(ProfileStoreError):
        ConnectionProfileStore(path).create("x", "a", "b", kind="sync")
    assert path.read_bytes() == original


def test_duplicate_ids_unknown_fields_bad_defaults_and_duplicate_tags_are_rejected(tmp_path):
    path = tmp_path / "profiles.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": CURRENT_SCHEMA_VERSION,
                "profiles": [
                    {
                        "id": "same",
                        "name": "A",
                        "kind": "sync",
                        "endpoint_a": "a",
                        "endpoint_b": "b",
                    },
                    {
                        "id": "same",
                        "name": "B",
                        "kind": "sync",
                        "endpoint_a": "c",
                        "endpoint_b": "d",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    assert not load_profile_store(path).valid


@pytest.mark.parametrize(
    "changes",
    [
        {"id": ""},
        {"name": "  "},
        {"kind": "unknown"},
        {"endpoint_a": ""},
        {"endpoint_b": "bad\x00endpoint"},
        {"favorite": 1},
        {"tags": "not-a-list"},
        {"tags": [""]},
        {"defaults": []},
        {"defaults": {1: "value"}},
        {"created_at": 1},
    ],
)
def test_profile_store_rejects_invalid_field_types_and_values(tmp_path, changes):
    raw_profile = {
        "id": "profile-1",
        "name": "Profile",
        "kind": "sync",
        "endpoint_a": "./a",
        "endpoint_b": "host:/b",
    }
    raw_profile.update(changes)
    path = tmp_path / "profiles.json"
    path.write_text(
        json.dumps({"schema_version": CURRENT_SCHEMA_VERSION, "profiles": [raw_profile]}),
        encoding="utf-8",
    )

    assert not load_profile_store(path).valid


def test_profile_store_reports_read_errors_and_missing_store(tmp_path, monkeypatch):
    missing = load_profile_store(tmp_path / "missing.json")
    assert missing.valid and not missing.profiles

    path = tmp_path / "unreadable.json"
    path.write_text("{}", encoding="utf-8")

    def denied(_self, **_kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr("mutaui.services.connection_profiles.read_private_bytes", denied)
    result = load_profile_store(path)
    assert not result.valid and "PermissionError" in result.warnings[0]


def test_profile_store_guards_identity_operations_without_backup(tmp_path):
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    profile = store.create("A", "./a", "host:/a", kind="sync")
    with pytest.raises(ProfileStoreError, match="already exists"):
        store.add(profile)
    with pytest.raises(KeyError):
        store.update(profile.__class__("missing", "B", "sync", "./b", "host:/b"))
    with pytest.raises(KeyError):
        store.delete("missing")

    store.create("B", "./b", "host:/b", kind="sync")
    store.create("C", "./c", "host:/c", kind="sync")
    backups = list(tmp_path.glob("profiles.json.*.bak"))
    assert not (tmp_path / "profiles.json.bak").exists()
    assert not backups


@pytest.mark.parametrize("editing", [False, True])
@pytest.mark.parametrize("failure", [OSError, ProfileStoreError])
def test_profile_editor_save_failure_retains_complete_draft_then_retries(tmp_path, monkeypatch, editing, failure):
    _app()
    path = tmp_path / "profiles.json"
    store = ConnectionProfileStore(path)
    original = store.create("Old", "./old", "./target", kind="sync") if editing else None
    manager = _app_ConnectionProfilesDialog(None, store)
    if editing:
        manager.table.selectRow(0)
    method = "update" if editing else "create"
    actual = getattr(store, method)
    calls = []

    def fail_once(*args, **kwargs):
        calls.append((args, kwargs))
        if len(calls) == 1:
            raise failure("synthetic save rejected")
        return actual(*args, **kwargs)

    monkeypatch.setattr(store, method, fail_once)
    def edit_and_save(editor):
        fields = editor.findChildren(QLineEdit)
        draft = ("New name", "./new-source", "./new-destination", "work, python")
        for field, value in zip(fields, draft, strict=True):
            field.setText(value)
        defaults = editor.findChild(QPlainTextEdit)
        defaults.setPlainText('{"watch.mode":"force-poll"}')
        editor.show()
        save = editor.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save)
        save.click()
        assert editor.isVisible() and editor.result() != QDialog.DialogCode.Accepted
        assert [f.text() for f in fields] == list(draft)
        assert defaults.toPlainText() == '{"watch.mode":"force-poll"}'
        assert any("synthetic save rejected" in label.text() and label.isVisible()
                   for label in editor.findChildren(QLabel))
        assert store.profiles == ([original] if original else [])
        if original:
            assert load_profile_store(path).profiles == (original,)
        else:
            assert not path.exists()
        save.click()
        assert editor.result() == QDialog.DialogCode.Accepted
        assert not editor.isVisible()
        return editor.result()

    monkeypatch.setattr(QDialog, "exec", edit_and_save)
    (manager.edit_selected if editing else manager.new_profile)()
    assert len(calls) == 2 and len(store.profiles) == 1
    saved = store.profiles[0]
    assert saved.name == "New name" and saved.endpoint_a == "./new-source"
    assert saved.endpoint_b == "./new-destination" and saved.tags == ("work", "python")
    assert saved.defaults == {"watch.mode": "force-poll"}
    assert manager.selected_profile() == saved
    if original:
        assert saved.id == original.id
