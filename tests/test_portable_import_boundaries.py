"""Import validation and staged UI failures must not publish partial local changes."""

import hashlib
import json
from types import MethodType, SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QFileDialog, QMessageBox

from mutaui.adapters import settings
from mutaui.projects.native_project import ProjectReference
from mutaui.services.connection_profiles import ConnectionProfileStore, load_profile_store
from mutaui.services.ignore_presets import IgnorePresetStore, preset_to_record
from mutaui.services.portable_bundle import (
    PortableBundleError,
    _canonical,
    build_bundle,
    load_bundle,
    selected_preferences,
)
from mutaui.services.portable_projects import project_reference_record
from mutaui.ui import portable_import_preview as preview_ui
from mutaui.ui.controllers import settings_bundle_controller as controller


def _signed_payload(payload):
    unsigned = {key: value for key, value in payload.items() if key != "checksum"}
    payload["checksum"] = hashlib.sha256(_canonical(unsigned)).hexdigest()
    return json.dumps(payload)


@pytest.mark.parametrize(
    "case,expected",
    [
        ("profile_type", "profile list is invalid"),
        ("profile_ids", "profile IDs must be unique"),
        ("preset_ids", "preset IDs must be unique"),
        ("preference_value", "preferences failed validation"),
    ],
)
def test_valid_checksum_does_not_bypass_record_or_preference_validation(tmp_path, case, expected):
    profile = ConnectionProfileStore(tmp_path / "profiles.json").create(
        "Local mirror", "./alpha", "./beta", kind="sync"
    )
    preset = IgnorePresetStore(tmp_path / "presets.json").create("Generated", ("*.tmp",))
    payload = json.loads(
        build_bundle(
            [profile],
            {"theme": "dark"},
            app_version="test",
            ignore_presets=[preset_to_record(preset)],
        ).text
    )
    items = payload["items"]
    if case == "profile_type":
        items["connection_profiles"] = {"not": "a list"}
    elif case == "profile_ids":
        items["connection_profiles"] *= 2
    elif case == "preset_ids":
        items["ignore_presets"] *= 2
    else:
        items["preferences"]["theme"] = "unsupported-theme"
    result = load_bundle(_signed_payload(payload))
    assert not result.valid
    assert expected in result.warnings[0]
    assert result.data == {}


def test_invalid_selected_preferences_do_not_change_current_or_incoming_values():
    current = {"theme": "light", "binary": "/local/mutagen", "favorites": {"sync": ["native-id"]}}
    incoming = {"theme": "unsupported-theme"}
    current_before, incoming_before = json.dumps(current), json.dumps(incoming)
    with pytest.raises(PortableBundleError, match="preference validation failed"):
        selected_preferences(current, incoming, {"theme"})
    assert json.dumps(current) == current_before
    assert json.dumps(incoming) == incoming_before


@pytest.mark.parametrize(
    "payload",
    [
        {"schema_version": 1, "profiles": [], "unexpected": True},
        {
            "schema_version": 1,
            "profiles": [
                {
                    "id": "invalid-endpoint",
                    "name": "Unsafe endpoint type",
                    "kind": "sync",
                    "endpoint_a": {"path": "./alpha"},
                    "endpoint_b": "./beta",
                }
            ],
        },
    ],
)
def test_invalid_profile_store_is_preserved_and_cannot_be_exported_as_empty(tmp_path, payload):
    path = tmp_path / "connection-profiles.json"
    original = json.dumps(payload).encode()
    path.write_bytes(original)
    result = load_profile_store(path)
    assert not result.valid
    assert result.profiles == () and result.warnings
    assert path.read_bytes() == original


@pytest.fixture
def portable_ui(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    settings_file = profile / "settings.json"
    settings.write_settings(settings_file, {"theme": "light", "binary": "/local/mutagen"})
    source = tmp_path / "incoming.json"
    source.write_text(build_bundle([], {"theme": "dark"}, app_version="test").text)
    destination = tmp_path / "exported.json"
    choices = {"preferences": {"theme"}, "profiles": {}, "presets": {}, "projects": {}}
    warnings, notices, published = [], [], []
    host = SimpleNamespace(
        conf=settings.load_settings(settings_file).values,
        _sync_imported_preferences=lambda values, selected: published.append((values, selected)),
    )
    monkeypatch.setattr(controller, "settings_path", lambda: settings_file)
    monkeypatch.setattr(controller, "active_language", lambda: "en")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(source), "JSON"))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(destination), "JSON"))
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    monkeypatch.setattr(QMessageBox, "information", lambda *args: notices.append(args[2]))
    monkeypatch.setattr(
        controller,
        "PortableImportPreviewDialog",
        lambda *_: SimpleNamespace(
            exec=lambda: QDialog.DialogCode.Accepted,
            selected_preferences=lambda: choices["preferences"],
            profile_choices=lambda: choices["profiles"],
            ignore_choices=lambda: choices["presets"],
            project_choices=lambda: choices["projects"],
            project_paths=lambda: {},
        ),
    )
    return SimpleNamespace(
        profile=profile,
        settings=settings_file,
        source=source,
        destination=destination,
        choices=choices,
        warnings=warnings,
        notices=notices,
        published=published,
        host=host,
    )


@pytest.mark.parametrize("operation", ["export", "import"])
def test_corrupt_project_reference_store_blocks_portable_ui_without_overwriting_it(
    portable_ui, operation
):
    ui = portable_ui
    projects = ui.profile / "mutagen-projects.json"
    future = b'{"schema_version":999,"future_records":{"retained":true}}'
    projects.write_bytes(future)
    before = ui.settings.read_bytes()
    if operation == "export":
        controller.SettingsBundleMixin.export_portable_bundle(ui.host)
    else:
        controller.SettingsBundleMixin.import_portable_bundle(ui.host)
    assert any("project references are invalid" in warning for warning in ui.warnings)
    assert projects.read_bytes() == future
    assert ui.settings.read_bytes() == before
    assert ui.host.conf["theme"] == "light"
    assert not ui.destination.exists()
    assert not ui.published and not ui.notices


def test_bundle_disappearing_after_chooser_stops_before_preview(portable_ui, monkeypatch):
    ui = portable_ui
    ui.source.unlink()
    monkeypatch.setattr(
        controller, "PortableImportPreviewDialog", lambda *_: pytest.fail("Preview opened")
    )
    before = ui.settings.read_bytes()
    controller.SettingsBundleMixin.import_portable_bundle(ui.host)
    assert any("does not exist" in warning for warning in ui.warnings)
    assert ui.settings.read_bytes() == before
    assert not ui.published and not ui.notices


def test_failed_staging_recovery_sidecar_never_publishes_profiles_or_preferences(
    portable_ui, tmp_path, monkeypatch
):
    ui = portable_ui
    preset = IgnorePresetStore(tmp_path / "source-presets.json").create("Generated", ("*.tmp",))
    ui.source.write_text(
        build_bundle(
            [],
            {"theme": "dark"},
            app_version="test",
            ignore_presets=[preset_to_record(preset)],
        ).text
    )
    ui.choices["presets"] = {preset.id: "create"}
    before = ui.settings.read_bytes()
    sidecar = ui.settings.with_name(ui.settings.name + ".last-valid.bak")
    old_sidecar = sidecar.read_bytes()
    real_atomic = settings._atomic_write_bytes

    def unavailable_sidecar(path, data):
        if path.name.endswith(".last-valid.bak"):
            raise OSError("recovery sidecar volume unavailable")
        real_atomic(path, data)

    monkeypatch.setattr(settings, "_atomic_write_bytes", unavailable_sidecar)
    controller.SettingsBundleMixin.import_portable_bundle(ui.host)
    assert any("stage the settings recovery backup" in warning for warning in ui.warnings)
    assert ui.settings.read_bytes() == before
    assert sidecar.read_bytes() == old_sidecar
    assert not (ui.profile / "ignore-presets.json").exists()
    assert not (ui.profile / ".portable-import-transaction.json").exists()
    assert ui.host.conf["theme"] == "light"
    assert not ui.published and not ui.notices


def test_presets_only_import_keeps_settings_and_in_memory_preferences_unchanged(
    portable_ui, tmp_path
):
    ui = portable_ui
    preset = IgnorePresetStore(tmp_path / "source-presets.json").create("Generated", ("*.tmp",))
    ui.source.write_text(
        build_bundle([], {}, app_version="test", ignore_presets=[preset_to_record(preset)]).text
    )
    ui.choices["preferences"] = set()
    ui.choices["presets"] = {preset.id: "create"}
    before = ui.settings.read_bytes()
    old_conf = json.dumps(ui.host.conf, sort_keys=True)
    sidecar = ui.settings.with_name(ui.settings.name + ".last-valid.bak")
    old_sidecar = sidecar.read_bytes()
    controller.SettingsBundleMixin.import_portable_bundle(ui.host)
    assert not ui.warnings
    assert ui.notices and "No application preferences changed" in ui.notices[-1]
    assert IgnorePresetStore(ui.profile / "ignore-presets.json").presets == [preset]
    assert ui.settings.read_bytes() == before and sidecar.read_bytes() == old_sidecar
    assert json.dumps(ui.host.conf, sort_keys=True) == old_conf and not ui.published


def test_committed_selected_preferences_update_visible_controls_and_preserve_unselected_values(
    portable_ui,
):
    qapp = QApplication.instance() or QApplication([])
    ui = portable_ui
    ui.source.write_text(
        build_bundle(
            [], {"eco_tray": False, "alerts": False, "tray": False}, app_version="test"
        ).text
    )
    ui.choices["preferences"] = {"eco_tray", "alerts"}
    ui.host.eco_tray_input = QCheckBox()
    ui.host.alert_input = QCheckBox()
    ui.host.tray_input = QCheckBox()
    for checkbox in (ui.host.eco_tray_input, ui.host.alert_input, ui.host.tray_input):
        checkbox.setChecked(True)
    ui.host._sync_imported_preferences = MethodType(
        controller.SettingsBundleMixin._sync_imported_preferences, ui.host
    )
    controller.SettingsBundleMixin.import_portable_bundle(ui.host)
    qapp.processEvents()
    assert not ui.warnings and ui.notices
    assert not ui.host.eco_tray_input.isChecked()
    assert not ui.host.alert_input.isChecked()
    assert ui.host.tray_input.isChecked()
    stored = settings.load_settings(ui.settings).values
    assert stored["eco_tray"] is False and stored["alerts"] is False and stored["tray"] is True
    assert ui.host.conf == stored


def test_project_picker_validation_failure_preserves_prior_review_choices(tmp_path, monkeypatch):
    qapp = QApplication.instance() or QApplication([])
    path = str(tmp_path / "mutagen.yml")
    existing = ProjectReference("exact-id", "Previous name", path, "2026-12-02T10:00:00Z")
    incoming = ProjectReference("exact-id", "Reviewed name", path, existing.created_at)
    bundle = load_bundle(
        build_bundle(
            [],
            {"theme": "dark", "language": "cs"},
            app_version="test",
            include_local_paths=True,
            project_references=[project_reference_record(incoming)],
        ).text
    )
    dialog = preview_ui.PortableImportPreviewDialog(None, bundle, [], [], [existing])
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *_: (str(tmp_path / "new.yml"), "YAML")
    )

    def inaccessible(*_):
        raise OSError("selected local directory became inaccessible")

    monkeypatch.setattr(preview_ui, "preview_project_import", inaccessible)
    try:
        dialog.show()
        qapp.processEvents()
        assert dialog.selected_preferences() == {"theme", "language"}
        dialog.preference_checks["language"].setChecked(False)
        control = dialog.project_table.cellWidget(0, 3)
        assert control.findData("merge") >= 0
        control.setCurrentIndex(control.findData("merge"))
        dialog._choose_project_file(0)
        assert warnings == ["selected local directory became inaccessible"]
        assert dialog.project_choices() == {incoming.id: "merge"}
        assert dialog.project_paths() == {}
        assert dialog.project_table.item(0, 1).text() == path
        assert dialog.selected_preferences() == {"theme"}
    finally:
        dialog.close()


def test_portable_import_summary_is_localized_in_czech(portable_ui, monkeypatch):
    monkeypatch.setattr(controller, "active_language", lambda: "cs")
    controller.SettingsBundleMixin.import_portable_bundle(portable_ui.host)
    assert not portable_ui.warnings
    notice = portable_ui.notices[-1]
    assert "Profily: 0 vytvořeno, 0 sloučeno, 0 přeskočeno." in notice
    assert "Importované předvolby: theme." in notice
    assert "Restartujte aplikaci" in notice


def test_portable_import_missing_file_explanation_is_localized(portable_ui, monkeypatch):
    monkeypatch.setattr(controller, "active_language", lambda: "cs")
    portable_ui.source.unlink()
    controller.SettingsBundleMixin.import_portable_bundle(portable_ui.host)
    assert "Balíček se nepodařilo načíst" in portable_ui.warnings[-1]
    assert "Přenosný balíček neexistuje." in portable_ui.warnings[-1]
    assert not portable_ui.published
