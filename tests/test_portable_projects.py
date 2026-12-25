"""Optional project-reference import never opens project content or executes hooks."""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox

from mutaui.adapters.settings import load_settings, write_settings
from mutaui.projects.native_project import ProjectReferenceStore, ProjectStoreError
from mutaui.services.connection_profiles import ConnectionProfileStore
from mutaui.services.ignore_presets import IgnorePresetStore, preset_to_record
from mutaui.services.portable_bundle import _canonical, build_bundle, load_bundle
from mutaui.services.portable_import import staged_portable_import
from mutaui.services.portable_projects import (
    REDACTED_PROJECT_PATH,
    apply_project_import,
    parse_portable_project_references,
    preview_project_import,
    project_reference_record,
)
from mutaui.ui import portable_import_preview as preview_ui
from mutaui.ui.controllers import settings_bundle_controller as controller
from mutaui.ui.portable_import_preview import PortableImportPreviewDialog
from mutaui.ui.preferences import active_language, set_active_language


def _reference(tmp_path, name="Project"):
    path = tmp_path / "project" / "mutagen.yml"
    path.parent.mkdir(exist_ok=True)
    path.write_text("beforeCreate: [do-not-run]\nsync: {}\n")
    return ProjectReferenceStore(tmp_path / "source-refs.json").add(path, name)


def test_project_export_redacts_paths_by_default_and_discloses_only_with_consent(tmp_path):
    reference = _reference(tmp_path)
    redacted = load_bundle(
        build_bundle(
            [], {}, app_version="test", project_references=[project_reference_record(reference)]
        ).text
    )
    assert redacted.valid
    assert redacted.data["items"]["project_references"][0]["path"] == REDACTED_PROJECT_PATH
    assert str(tmp_path) not in json.dumps(redacted.data)
    disclosed = load_bundle(
        build_bundle(
            [],
            {},
            app_version="test",
            include_local_paths=True,
            project_references=[project_reference_record(reference)],
        ).text
    )
    assert disclosed.valid
    assert disclosed.data["items"]["project_references"][0]["path"] == reference.path


def test_project_import_creates_only_reference_and_does_not_read_or_change_project(
    tmp_path, monkeypatch
):
    reference = _reference(tmp_path)
    original = Path(reference.path).read_bytes()
    monkeypatch.setattr(
        "mutaui.projects.native_project.load_native_project",
        lambda *_: pytest.fail("import read project content"),
    )
    store = ProjectReferenceStore(tmp_path / "destination.json")
    assert apply_project_import(
        store, [project_reference_record(reference)], {reference.id: "create"}
    ) == ("create",)
    assert ProjectReferenceStore(store.path).references == [reference]
    assert Path(reference.path).read_bytes() == original
    assert apply_project_import(store, [project_reference_record(reference)], {}) == ("skip",)


def test_redacted_project_requires_explicit_local_path_before_create(tmp_path):
    reference = _reference(tmp_path)
    record = {**project_reference_record(reference), "path": REDACTED_PROJECT_PATH}
    store = ProjectReferenceStore(tmp_path / "destination.json")
    assert preview_project_import([record], [])[0].action == "unavailable"
    with pytest.raises(ProjectStoreError, match="local absolute"):
        apply_project_import(store, [record], {reference.id: "create"})
    assert not store.path.exists()
    assert apply_project_import(
        store, [record], {reference.id: "create"}, {reference.id: reference.path}
    ) == ("create",)
    assert store.references[0].path == reference.path


def test_project_reference_conflicts_require_explicit_choice_and_keep_unique_ids(tmp_path):
    reference = _reference(tmp_path)
    store = ProjectReferenceStore(tmp_path / "destination.json")
    apply_project_import(store, [project_reference_record(reference)], {reference.id: "create"})
    same_path = replace(reference, name="Renamed")
    preview = preview_project_import([project_reference_record(same_path)], store.references)[0]
    assert preview.action == "conflict" and not preview.can_create
    apply_project_import(store, [project_reference_record(same_path)], {reference.id: "merge"})
    assert store.references == [same_path]
    moved = replace(reference, path=str(tmp_path / "another.yml"))
    assert preview_project_import([project_reference_record(moved)], store.references)[0].can_create
    apply_project_import(store, [project_reference_record(moved)], {reference.id: "create"})
    assert len(store.references) == 2
    assert len({item.id for item in store.references}) == 2
    assert store.references[0] == same_path


def test_project_import_rejects_duplicate_paths_stale_stores_and_invalid_choices(tmp_path):
    reference = _reference(tmp_path)
    store = ProjectReferenceStore(tmp_path / "destination.json")
    duplicate = replace(reference, id="different")
    apply_project_import(store, [project_reference_record(reference)], {reference.id: "create"})
    assert (
        preview_project_import([project_reference_record(duplicate)], store.references)[0].action
        == "skip"
    )
    with pytest.raises(ProjectStoreError, match="exact path"):
        apply_project_import(store, [project_reference_record(duplicate)], {duplicate.id: "create"})
    before = store.path.read_bytes()
    for choices in ({"unseen": "create"}, {reference.id: "bad"}, {reference.id: "merge"}):
        with pytest.raises(ProjectStoreError):
            apply_project_import(store, [project_reference_record(reference)], choices)
        assert store.path.read_bytes() == before
    ProjectReferenceStore(store.path).add(tmp_path / "concurrent.yml")
    changed = store.path.read_bytes()
    with pytest.raises(ProjectStoreError, match="changed after preview"):
        apply_project_import(store, [project_reference_record(reference)], {})
    assert store.path.read_bytes() == changed


@pytest.mark.parametrize("records", [None, {}, ["bad"], [{}], [{"id": "bad"}]])
def test_portable_reference_schema_rejects_unknown_or_incomplete_records(records):
    with pytest.raises(ProjectStoreError):
        parse_portable_project_references(records)


@pytest.mark.parametrize(
    "key,value",
    [
        ("id", ""),
        ("id", "x" * 81),
        ("name", None),
        ("name", "\0bad"),
        ("path", "relative.yml"),
        ("created_at", "x" * 129),
    ],
)
def test_portable_reference_fields_are_bounded(tmp_path, key, value):
    record = project_reference_record(_reference(tmp_path))
    record[key] = value
    with pytest.raises(ProjectStoreError):
        parse_portable_project_references([record])


def test_portable_project_bounds_ids_and_disclosure_flag(tmp_path, monkeypatch):
    import hashlib

    from mutaui.services import portable_projects

    reference = _reference(tmp_path)
    record = project_reference_record(reference)
    with pytest.raises(ProjectStoreError, match="unique"):
        parse_portable_project_references([record, record])
    monkeypatch.setattr(portable_projects, "MAX_PROJECT_REFERENCES", 0)
    with pytest.raises(ProjectStoreError, match="at most"):
        parse_portable_project_references([record])
    monkeypatch.setattr(portable_projects, "MAX_PROJECT_REFERENCES", 1000)
    with pytest.raises(ProjectStoreError, match="identify imported"):
        preview_project_import([record], [], {"unseen": reference.path})
    payload = json.loads(build_bundle([], {}, app_version="test", project_references=[record]).text)
    payload["items"]["project_references"][0]["path"] = reference.path
    payload["checksum"] = hashlib.sha256(
        _canonical({key: value for key, value in payload.items() if key != "checksum"})
    ).hexdigest()
    result = load_bundle(json.dumps(payload))
    assert not result.valid and "unredacted project path" in result.warnings[0]


def test_import_dialog_defaults_to_skip_and_binds_chosen_path_to_exact_id(tmp_path, monkeypatch):
    qapp = QApplication.instance() or QApplication([])
    reference = _reference(tmp_path)
    bundle = load_bundle(
        build_bundle(
            [], {}, app_version="test", project_references=[project_reference_record(reference)]
        ).text
    )
    dialog = PortableImportPreviewDialog(None, bundle, [], [], [])
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog.project_choices() == {reference.id: "skip"}
        assert not dialog.apply_button.isEnabled()
        assert dialog.selection_notice.isVisible()
        assert dialog.project_table.cellWidget(0, 3).findData("create") == -1
        monkeypatch.setattr(preview_ui.QFileDialog, "getOpenFileName", lambda *_: ("", ""))
        dialog._choose_project_file(0)
        assert dialog.project_paths() == {}
        monkeypatch.setattr(
            preview_ui.QFileDialog, "getOpenFileName", lambda *_: (reference.path, "YAML")
        )
        dialog._choose_project_file(0)
        assert dialog.project_paths() == {reference.id: reference.path}
        control = dialog.project_table.cellWidget(0, 3)
        assert control.findData("create") >= 0
        assert not dialog.apply_button.isEnabled()
        control.setCurrentIndex(control.findData("create"))
        assert dialog.project_choices() == {reference.id: "create"}
        assert dialog.apply_button.isEnabled()
        assert not dialog.selection_notice.isVisible()
        assert dialog.project_table.item(0, 1).text() == reference.path
        control.setCurrentIndex(control.findData("skip"))
        assert not dialog.apply_button.isEnabled()
        assert dialog.selection_notice.isVisible()
    finally:
        dialog.close()


@pytest.mark.parametrize(
    "language,merging,alias", [("en", False, False), ("cs", True, False), ("cs", False, True)]
)
def test_import_dialog_keeps_duplicate_project_file_choices_visible_until_resolved(
    tmp_path, monkeypatch, language, merging, alias
):
    qapp = QApplication.instance() or QApplication([])
    previous_language = active_language()
    set_active_language(language)
    reference = _reference(tmp_path, "First bookmark")
    second_path = tmp_path / "other.yml"
    second = replace(reference, id="second", name="Second bookmark", path=str(second_path))
    store = ProjectReferenceStore(tmp_path / "destination.json")
    if merging:
        existing = store.add(tmp_path / "older.yml", "Old bookmark")
        reference = replace(reference, id=existing.id, created_at=existing.created_at)
    incoming = [project_reference_record(item) for item in (reference, second)]
    bundle = load_bundle(
        build_bundle([], {"theme": "dark"}, app_version="test", project_references=incoming).text
    )
    dialog = PortableImportPreviewDialog(None, bundle, [], [], store.references)

    def pick(row, path):
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(path), "YAML"))
        dialog._choose_project_file(row)

    def select(row, choice):
        control = dialog.project_table.cellWidget(row, 3)
        control.setCurrentIndex(control.findData(choice))

    try:
        dialog.show()
        qapp.processEvents()
        pick(0, reference.path)
        same_file = Path(reference.path)
        if alias:
            same_file = same_file.parent / ".." / same_file.parent.name / same_file.name
        pick(1, same_file)
        select(0, "merge" if merging else "create")
        select(1, "create")
        choices = dialog.project_choices()
        paths = dialog.project_paths()
        before = store.path.read_bytes() if store.path.exists() else None
        with pytest.raises(ProjectStoreError, match="exact path already exists"):
            apply_project_import(store, bundle.data["items"]["project_references"], choices, paths)
        assert (store.path.read_bytes() if store.path.exists() else None) == before
        assert not dialog.apply_button.isEnabled() and dialog.selection_notice.isVisible()
        expected = (
            "Vybrané projekty používají stejný soubor. Vyberte různé soubory nebo jeden přeskočte."
            if language == "cs"
            else "Selected projects use the same local file. Choose distinct files or skip one."
        )
        assert dialog.selection_notice.text() == expected
        dialog.accept()
        assert dialog.isVisible() and dialog.result() != QDialog.DialogCode.Accepted
        assert dialog.project_choices() == choices and dialog.project_paths() == paths
        assert dialog.selected_preferences() == {"theme"}
        select(1, "skip")
        assert dialog.apply_button.isEnabled() and dialog.selection_notice.isHidden()
        pick(1, second_path)
        select(1, "create")
        assert dialog.project_choices() == choices
        assert dialog.apply_button.isEnabled() and dialog.selection_notice.isHidden()
        dialog.accept()
        assert dialog.result() == QDialog.DialogCode.Accepted
    finally:
        dialog.close()
        set_active_language(previous_language)


def test_import_dialog_enables_apply_only_for_selected_preferences_or_presets(tmp_path):
    qapp = QApplication.instance() or QApplication([])
    preset = IgnorePresetStore(tmp_path / "source.json").create("Preset", ("dist/",))
    bundle = load_bundle(build_bundle(
        [], {"theme": "dark"}, app_version="test", ignore_presets=[preset_to_record(preset)]
    ).text)
    dialog = PortableImportPreviewDialog(None, bundle, [], [], [])
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog.apply_button.isEnabled()
        control = dialog.ignore_table.cellWidget(0, 2)
        control.setCurrentIndex(control.findData("skip"))
        assert dialog.apply_button.isEnabled()  # preference remains selected
        dialog.preference_checks["theme"].setChecked(False)
        assert not dialog.apply_button.isEnabled()
        assert dialog.selection_notice.isVisible()
        control.setCurrentIndex(control.findData("create"))
        assert dialog.apply_button.isEnabled()
        assert not dialog.selection_notice.isVisible()
    finally:
        dialog.close()


def test_gui_import_applies_selected_project_bookmark_in_same_transaction(tmp_path, monkeypatch):
    reference = _reference(tmp_path)
    profile = tmp_path / "profile"
    profile.mkdir()
    settings = profile / "settings.json"
    write_settings(settings, {"theme": "light"})
    source = tmp_path / "bundle.json"
    source.write_text(
        build_bundle(
            [],
            {"theme": "dark"},
            app_version="test",
            project_references=[project_reference_record(reference)],
        ).text
    )
    monkeypatch.setattr(controller, "settings_path", lambda: settings)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(source), "JSON"))
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *_: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: pytest.fail(args[2]))
    monkeypatch.setattr(
        controller,
        "PortableImportPreviewDialog",
        lambda *_: SimpleNamespace(
            exec=lambda: QDialog.DialogCode.Accepted,
            selected_preferences=lambda: {"theme"},
            profile_choices=lambda: {},
            ignore_choices=lambda: {},
            project_choices=lambda: {reference.id: "create"},
            project_paths=lambda: {reference.id: reference.path},
        ),
    )
    host = SimpleNamespace(conf={"theme": "light"}, _sync_imported_preferences=lambda *_: None)
    controller.SettingsBundleMixin.import_portable_bundle(host)
    assert host.conf["theme"] == "dark"
    assert load_settings(settings).values["theme"] == "dark"
    assert not list(profile.glob("*.bak"))
    assert ProjectReferenceStore(profile / "mutagen-projects.json").references == [reference]
    assert Path(reference.path).read_text().startswith("beforeCreate: [do-not-run]")


def test_project_reference_import_remains_published_after_process_interruption(
    tmp_path, monkeypatch
):
    from mutaui.services import portable_import

    reference = _reference(tmp_path)
    profile = tmp_path / "profile"
    profile.mkdir()
    settings = profile / "settings.json"
    real_write = portable_import.atomic_private_write

    def crash(path, data):
        real_write(path, data)
        if path.name == "mutagen-projects.json":
            raise SystemExit(1)

    monkeypatch.setattr(portable_import, "atomic_private_write", crash)
    with pytest.raises(SystemExit), staged_portable_import(settings) as stage:
        apply_project_import(
            ProjectReferenceStore(stage / "mutagen-projects.json"),
            [project_reference_record(reference)],
            {reference.id: "create"},
        )
    assert (profile / "mutagen-projects.json").exists()
    with staged_portable_import(settings) as stage:
        assert (stage / "mutagen-projects.json").read_bytes() == (
            profile / "mutagen-projects.json"
        ).read_bytes()


@pytest.mark.parametrize("include_paths", [False, True])
def test_gui_export_includes_project_bookmarks_with_explicit_path_consent(
    tmp_path, monkeypatch, include_paths
):
    reference = _reference(tmp_path)
    settings = tmp_path / "settings.json"
    write_settings(settings, {})
    ProjectReferenceStore(tmp_path / "mutagen-projects.json")._save([reference])
    destination = tmp_path / "portable.json"
    monkeypatch.setattr(controller, "settings_path", lambda: settings)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_, **_kwargs: (str(destination), "JSON"))
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_: (
            QMessageBox.StandardButton.Yes if include_paths else QMessageBox.StandardButton.No
        ),
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *_: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: pytest.fail(args[2]))
    controller.SettingsBundleMixin.export_portable_bundle(SimpleNamespace())
    exported = load_bundle(destination.read_bytes())
    assert exported.valid
    assert exported.data["items"]["project_references"] == [
        {
            **project_reference_record(reference),
            "path": reference.path if include_paths else REDACTED_PROJECT_PATH,
        }
    ]


def test_gui_export_stops_on_incomplete_settings_instead_of_exporting_defaults(
    tmp_path, monkeypatch
):
    settings = tmp_path / "settings.json"
    settings.write_bytes(b"not valid json")
    destination = tmp_path / "portable.json"
    warnings = []
    monkeypatch.setattr(controller, "settings_path", lambda: settings)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_, **_kwargs: (str(destination), "JSON"))
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))

    controller.SettingsBundleMixin.export_portable_bundle(SimpleNamespace())

    assert len(warnings) == 1
    assert "incomplete or unavailable" in warnings[0]
    assert not destination.exists()
    assert settings.read_bytes() == b"not valid json"


def test_gui_export_refuses_invalid_settings_despite_old_backup(tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    write_settings(settings, {"theme": "dark"})
    recovery = settings.with_name(settings.name + ".last-valid.bak")
    recovery.write_bytes(settings.read_bytes())
    settings.write_bytes(b"not valid json")
    destination = tmp_path / "portable.json"
    messages = []
    monkeypatch.setattr(controller, "settings_path", lambda: settings)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_, **_kwargs: (str(destination), "JSON"))
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[2]))
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: messages.append(args[2]))

    controller.SettingsBundleMixin.export_portable_bundle(SimpleNamespace())

    assert messages
    assert not destination.exists()
    assert settings.read_bytes() == b"not valid json"


def test_gui_import_stops_on_incomplete_settings_before_confirm_or_write(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    profile.mkdir()
    settings = profile / "settings.json"
    settings.write_bytes(b"not valid json")
    original = settings.read_bytes()
    source = tmp_path / "portable.json"
    source.write_text(build_bundle([], {"theme": "dark"}, app_version="test").text)
    warnings = []
    monkeypatch.setattr(controller, "settings_path", lambda: settings)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(source), "JSON"))
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_: pytest.fail("incomplete settings must stop before apply confirmation"),
    )
    monkeypatch.setattr(
        controller,
        "PortableImportPreviewDialog",
        lambda *_: SimpleNamespace(
            exec=lambda: QDialog.DialogCode.Accepted,
            selected_preferences=lambda: {"theme"},
            profile_choices=lambda: {},
            ignore_choices=lambda: {},
            project_choices=lambda: {},
            project_paths=lambda: {},
        ),
    )
    host = SimpleNamespace(conf={"theme": "light"}, _sync_imported_preferences=lambda *_: None)

    controller.SettingsBundleMixin.import_portable_bundle(host)

    assert len(warnings) == 1
    assert "incomplete or unavailable" in warnings[0]
    assert settings.read_bytes() == original
    assert host.conf == {"theme": "light"}


def test_gui_import_refuses_invalid_settings_despite_old_backup(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    profile.mkdir()
    settings = profile / "settings.json"
    write_settings(settings, {"theme": "light"})
    recovery = settings.with_name(settings.name + ".last-valid.bak")
    recovery.write_bytes(settings.read_bytes())
    settings.write_bytes(b"not valid json")
    source = tmp_path / "portable.json"
    source.write_text(build_bundle([], {"theme": "dark"}, app_version="test").text)
    prompts = []
    monkeypatch.setattr(controller, "settings_path", lambda: settings)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(source), "JSON"))
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args: prompts.append(args[2]) or QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *_: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: prompts.append(args[2]))
    monkeypatch.setattr(
        controller,
        "PortableImportPreviewDialog",
        lambda *_: SimpleNamespace(
            exec=lambda: QDialog.DialogCode.Accepted,
            selected_preferences=lambda: {"theme"},
            profile_choices=lambda: {},
            ignore_choices=lambda: {},
            project_choices=lambda: {},
            project_paths=lambda: {},
        ),
    )
    host = SimpleNamespace(conf={"theme": "light"}, _sync_imported_preferences=lambda *_: None)

    controller.SettingsBundleMixin.import_portable_bundle(host)

    assert prompts
    assert settings.read_bytes() == b"not valid json"


def test_gui_import_without_preferences_can_proceed_with_incomplete_settings(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    profile.mkdir()
    settings = profile / "settings.json"
    settings.write_bytes(b"not valid json")
    source = tmp_path / "portable.json"
    incoming = ConnectionProfileStore(tmp_path / "incoming.json").create(
        "Remote", "./source", "host:/destination", kind="sync"
    )
    source.write_text(build_bundle([incoming], {"theme": "dark"}, app_version="test").text)
    monkeypatch.setattr(controller, "settings_path", lambda: settings)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(source), "JSON"))
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *_: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: pytest.fail(args[2]))
    monkeypatch.setattr(
        controller,
        "PortableImportPreviewDialog",
        lambda *_: SimpleNamespace(
            exec=lambda: QDialog.DialogCode.Accepted,
            selected_preferences=lambda: set(),
            profile_choices=lambda: {incoming.id: "create"},
            ignore_choices=lambda: {},
            project_choices=lambda: {},
            project_paths=lambda: {},
        ),
    )
    host = SimpleNamespace(conf={"theme": "light"}, _sync_imported_preferences=lambda *_: None)

    controller.SettingsBundleMixin.import_portable_bundle(host)

    assert incoming.id in {
        item.id for item in ConnectionProfileStore(profile / "connection-profiles.json").profiles
    }
    assert settings.read_bytes() == b"not valid json"


def test_gui_import_reports_ignore_preset_replacements_as_selected(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    profile.mkdir()
    settings = profile / "settings.json"
    write_settings(settings, {"theme": "light"})
    ignore_store = IgnorePresetStore(profile / "ignore-presets.json")
    existing = ignore_store.create("Build", ("build/",))
    incoming = replace(existing, name="Build outputs", patterns=("out/",))
    source = tmp_path / "portable.json"
    source.write_text(
        build_bundle([], {}, app_version="test", ignore_presets=[preset_to_record(incoming)]).text
    )
    messages = []
    monkeypatch.setattr(controller, "settings_path", lambda: settings)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(source), "JSON"))
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[2]))
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: pytest.fail(args[2]))
    monkeypatch.setattr(
        controller,
        "PortableImportPreviewDialog",
        lambda *_: SimpleNamespace(
            exec=lambda: QDialog.DialogCode.Accepted,
            selected_preferences=lambda: set(),
            profile_choices=lambda: {},
            ignore_choices=lambda: {incoming.id: "merge"},
            project_choices=lambda: {},
            project_paths=lambda: {},
        ),
    )
    host = SimpleNamespace(conf={"theme": "light"}, _sync_imported_preferences=lambda *_: None)

    controller.SettingsBundleMixin.import_portable_bundle(host)

    assert IgnorePresetStore(ignore_store.path).presets[0] == incoming
    assert "Ignore presets: 1 selected for create/replace." in messages[0]


def test_gui_project_change_after_preview_keeps_external_write_and_preferences(
    tmp_path, monkeypatch
):
    reference = _reference(tmp_path)
    settings = tmp_path / "settings.json"
    write_settings(settings, {"theme": "light"})
    original_settings = settings.read_bytes()
    projects = ProjectReferenceStore(tmp_path / "mutagen-projects.json")
    source = tmp_path / "portable.json"
    source.write_text(
        build_bundle(
            [],
            {"theme": "dark"},
            app_version="test",
            include_local_paths=True,
            project_references=[project_reference_record(reference)],
        ).text
    )
    monkeypatch.setattr(controller, "settings_path", lambda: settings)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(source), "JSON"))
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    monkeypatch.setattr(
        controller,
        "PortableImportPreviewDialog",
        lambda *_: SimpleNamespace(
            exec=lambda: edit_before_accepting(),
            selected_preferences=lambda: {"theme"},
            profile_choices=lambda: {},
            ignore_choices=lambda: {},
            project_choices=lambda: {reference.id: "create"},
            project_paths=lambda: {},
        ),
    )

    def edit_before_accepting():
        projects.add(tmp_path / "external.yml", "External writer")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    host = SimpleNamespace(conf={"theme": "light"}, _sync_imported_preferences=lambda *_: None)
    controller.SettingsBundleMixin.import_portable_bundle(host)
    assert any("changed after preview" in message for message in warnings)
    assert host.conf == {"theme": "light"}
    assert settings.read_bytes() == original_settings
    assert ProjectReferenceStore(projects.path).references == projects.references
    assert len(projects.references) == 1 and projects.references[0].name == "External writer"
