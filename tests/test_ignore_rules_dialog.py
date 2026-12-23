from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from mutaui.services.ignore_presets import IgnorePresetStore, parse_ignore_file
from mutaui.ui.ignore_rules import IgnoreConversionDialog, IgnorePresetManagerDialog


def _app():
    return QApplication.instance() or QApplication([])


def test_conversion_dialog_applies_only_reviewed_supported_rows():
    _app()
    preview = parse_ignore_file("build/\n../outside\n!build/keep.txt\n", source_format="gitignore")
    dialog = IgnoreConversionDialog(preview)

    assert dialog.selected_patterns() == ("build/", "!build/keep.txt")
    dialog.table.item(2, 0).setCheckState(Qt.CheckState.Unchecked)
    assert dialog.selected_patterns() == ("build/",)
    clean = IgnoreConversionDialog(parse_ignore_file("build/", source_format="gitignore"))
    assert clean.warnings == ()


def test_conversion_keeps_a_repeated_rule_after_its_negation():
    _app()
    preview = parse_ignore_file("*.txt\n!keep.txt\n*.txt", source_format="gitignore")
    dialog = IgnoreConversionDialog(preview)

    assert dialog.selected_patterns() == ("*.txt", "!keep.txt", "*.txt")


def test_preset_manager_persists_custom_ordered_patterns(tmp_path):
    _app()
    path = tmp_path / "ignore-presets.json"
    dialog = IgnorePresetManagerDialog(path)
    dialog.name.setText("Review project")
    dialog.description.setText("Kept ordered")
    dialog.patterns.setPlainText("build/\n!build/keep.txt")
    dialog._create()

    from mutaui.services.ignore_presets import IgnorePresetStore

    saved = IgnorePresetStore(path).presets
    assert len(saved) == 1
    assert saved[0].patterns == ("build/", "!build/keep.txt")
    reloaded = IgnorePresetManagerDialog(path)
    assert reloaded.presets.count() == 1


def test_stale_preset_write_keeps_draft_and_explains_reopen_in_czech(tmp_path, monkeypatch):
    _app()
    path = tmp_path / "ignore-presets.json"
    dialog = IgnorePresetManagerDialog(path)
    IgnorePresetStore(path).create("External", ("cache/",))
    dialog.name.setText("Draft")
    dialog.patterns.setPlainText("build/\n!build/keep.txt")
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: warnings.append(_args[-1]))
    monkeypatch.setattr("mutaui.ui.ignore_rules.active_language", lambda: "cs")

    dialog._create()

    assert dialog.name.text() == "Draft"
    assert dialog.patterns.toPlainText() == "build/\n!build/keep.txt"
    assert "zkopírujte neuložené změny" in warnings[0].casefold()
    assert "zavřete a znovu otevřete" in warnings[0].casefold()


def test_preset_manager_update_delete_and_empty_selection_paths(tmp_path, monkeypatch):
    _app()
    path = tmp_path / "ignore-presets.json"
    dialog = IgnorePresetManagerDialog(path)
    dialog.name.setText("Review")
    dialog.patterns.setPlainText("build/")
    dialog._create()
    dialog.presets.setCurrentRow(0)
    assert dialog.presets.currentRow() == 0

    dialog._update()
    dialog._new()
    dialog.presets.setCurrentRow(-1)
    dialog._update()
    dialog._delete()
    assert dialog.name.text() == ""
    assert len(dialog.store.presets) == 1

    dialog.presets.setCurrentRow(0)
    dialog.name.setText("Updated")
    dialog.patterns.setPlainText("cache/\n!cache/keep.txt")
    dialog._update()
    assert dialog.store.presets[0].name == "Updated"
    assert dialog.store.presets[0].patterns == ("cache/", "!cache/keep.txt")

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: QMessageBox.StandardButton.Cancel,
    )
    dialog._delete()
    assert len(dialog.store.presets) == 1

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: QMessageBox.StandardButton.Yes,
    )
    dialog._delete()
    assert dialog.store.presets == []


def test_preset_manager_keeps_unsaved_edits_when_switching_presets(tmp_path):
    _app()
    path = tmp_path / "ignore-presets.json"
    store = IgnorePresetStore(path)
    store.create("First", ("build/",))
    store.create("Second", ("cache/",))
    dialog = IgnorePresetManagerDialog(path)
    dialog.name.setText("First draft")
    dialog.patterns.setPlainText("build/\n\n!build/keep.txt")
    dialog.presets.setCurrentRow(1)
    dialog.description.setText("Second draft")
    dialog._new()
    dialog.name.setText("New draft")
    dialog.patterns.setPlainText("tmp/")
    dialog.presets.setCurrentRow(0)
    assert dialog.name.text() == "First draft"
    assert dialog.patterns.toPlainText() == "build/\n\n!build/keep.txt"
    dialog._update()
    dialog.presets.setCurrentRow(1)
    assert dialog.description.text() == "Second draft"
    dialog._new()
    assert dialog.name.text() == "New draft"
    assert dialog.patterns.toPlainText() == "tmp/"
    assert [preset.name for preset in IgnorePresetStore(path).presets] == ["First draft", "Second"]


def test_sync_wizard_loads_saved_custom_presets_and_applies_in_order(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path / "MutagenControl"))
    from mutaui.services.ignore_presets import IgnorePresetStore
    from mutaui.ui.session_dialog import SessionDialog

    IgnorePresetStore(tmp_path / "MutagenControl" / "ignore-presets.json").create(
        "Review", ("cache/", "!cache/keep.txt")
    )
    dialog = SessionDialog("sync")
    index = dialog.ignore_preset.findText("Review")
    assert index >= 0
    dialog.apply_ignore_preset(index)
    assert dialog.ignore.toPlainText().splitlines() == ["cache/", "!cache/keep.txt"]


def test_sync_wizard_preset_appends_rules_even_if_they_match_earlier_rules(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    from mutaui.ui.session_dialog import SessionDialog

    IgnorePresetStore(tmp_path / "ignore-presets.json").create("Exclude again", ("*.txt",))
    dialog = SessionDialog("sync")
    dialog.ignore.setPlainText("*.txt\n!keep.txt")
    index = dialog.ignore_preset.findText("Exclude again")
    assert index >= 0

    dialog.apply_ignore_preset(index)

    assert [arg for arg in dialog.arguments() if arg.startswith("--ignore=")] == [
        "--ignore=*.txt",
        "--ignore=!keep.txt",
        "--ignore=*.txt",
    ]


def test_sync_wizard_import_appends_reviewed_rules_including_repetitions(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    from PySide6.QtWidgets import QDialog, QFileDialog

    from mutaui.ui.session_dialog import SessionDialog

    ignore_file = tmp_path / ".gitignore"
    ignore_file.write_text("!*.txt\n*.txt\n!*.txt\ncomma,name.txt\n", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args: (str(ignore_file), ""))
    monkeypatch.setattr(IgnoreConversionDialog, "exec", lambda _dialog: QDialog.DialogCode.Accepted)
    dialog = SessionDialog("sync")
    dialog.ignore.setPlainText("*.txt")

    dialog.import_ignore_file()

    assert [arg for arg in dialog.arguments() if arg.startswith("--ignore=")] == [
        "--ignore=*.txt",
        "--ignore=!*.txt",
        "--ignore=*.txt",
        "--ignore=!*.txt",
        '--ignore="comma,name.txt"',
    ]


def test_portable_import_preview_offers_explicit_custom_preset_choice(tmp_path):
    _app()
    from mutaui.services.ignore_presets import IgnorePresetStore, preset_to_record
    from mutaui.services.portable_bundle import build_bundle, load_bundle
    from mutaui.ui.portable_import_preview import PortableImportPreviewDialog

    preset = IgnorePresetStore(tmp_path / "source.json").create("Project", ("dist/",))
    bundle = load_bundle(
        build_bundle([], {}, app_version="test", ignore_presets=[preset_to_record(preset)]).text
    )
    dialog = PortableImportPreviewDialog(None, bundle, [], [])
    assert dialog.ignore_choices() == {preset.id: "create"}
