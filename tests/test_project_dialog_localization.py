import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QThreadPool, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QWidget,
)

import mutaui.ui.project_viewer as project_viewer_module
from mutaui.projects.native_project import load_native_project
from mutaui.projects.project_actions import PROJECT_ACTIONS
from mutaui.services.action_planner import ACTION_SPECS
from mutaui.ui.page_shell import PAGE_ROUTES
from mutaui.ui.preferences import active_language, set_active_language, translate_text
from mutaui.ui.preferences_controller import PreferencesController
from mutaui.ui.project_viewer import NativeProjectActionDialog, NativeProjectCreationDialog


def _app():
    return QApplication.instance() or QApplication([])


def _wait_project_creation(dialog):
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: loop.quit() if dialog._worker is None else None)
    timer.start()
    QTimer.singleShot(5000, loop.quit)
    loop.exec()
    timer.stop()
    assert dialog._worker is None
    QApplication.processEvents()


def _delete_project_creation(dialog):
    assert QThreadPool.globalInstance().waitForDone(3000)
    app = QApplication.instance()
    assert app is not None
    app.processEvents()
    dialog.close()
    dialog.deleteLater()
    QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)


def _wait_action_preview(dialog):
    def idle():
        return (
            not dialog._preview_pending
            and not dialog._preview_workers
            and dialog._preview_request is None
        )

    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: loop.quit() if idle() else None)
    timer.start()
    QTimer.singleShot(5000, loop.quit)
    loop.exec()
    timer.stop()
    assert idle()
    assert QThreadPool.globalInstance().waitForDone(3000)
    QApplication.processEvents()
    assert idle()


def _delete_action_dialog(dialog):
    assert QThreadPool.globalInstance().waitForDone(3000)
    app = QApplication.instance()
    assert app is not None
    app.processEvents()
    dialog.close()
    dialog.deleteLater()
    QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)


class _LanguageWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.nav = [QPushButton(self) for _ in PAGE_ROUTES]
        self.pages = QTabWidget(self)
        self.pages.addTab(QWidget(), "")
        self.page_name = QLabel(self)
        self.page_caption = QLabel(self)
        self.nav_section_labels = {}
        self.snapshot = None

    def update_endpoint_sessions(self, _snapshot):
        pass


def test_project_creation_preview_localizes_blocked_and_valid_states(tmp_path):
    _app()
    set_active_language("cs")
    dialog = NativeProjectCreationDialog(tmp_path / "audit.jsonl")
    try:
        dialog.preview()
        _wait_project_creation(dialog)
        assert (
            dialog.status.text() == "Náhled zablokován:\nVyberte cestu k novému souboru projektu."
        )
        assert dialog.consent.text() == "Souhlasím s vytvořením tohoto nového souboru projektu"

        dialog.path.setText(str(tmp_path / "mutagen.yml"))
        dialog.preview()
        _wait_project_creation(dialog)
        assert not dialog.create_button.isEnabled()
        dialog.consent.setChecked(True)
        assert dialog.create_button.isEnabled()
        assert dialog.status.text() == (
            "Náhled je platný. Vytvoří se pouze nový soubor; hooky se nespustí."
        )
    finally:
        _delete_project_creation(dialog)
        set_active_language("en")


def test_project_creation_preview_rejects_unsafe_paths_without_overwriting(tmp_path):
    _app()
    dialog = NativeProjectCreationDialog(tmp_path / "audit.jsonl")
    existing = tmp_path / "mutagen.yml"
    existing.write_text("sync: {}\n", encoding="utf-8")
    cases = (
        ("", "Choose the new project file path."),
        (str(tmp_path / "wrong-name.yml"), "must be named mutagen.yml"),
        (str(tmp_path / "missing" / "mutagen.yml"), "directory must already exist"),
        (str(existing), "File already exists; this flow never overwrites native YAML."),
    )
    try:
        for path, error in cases:
            dialog.path.setText(path)
            dialog.preview()
            _wait_project_creation(dialog)
            assert not dialog.create_button.isEnabled()
            assert error in dialog.status.text()
        assert existing.read_text(encoding="utf-8") == "sync: {}\n"
    finally:
        _delete_project_creation(dialog)


def test_project_creation_preview_validation_callback_runs_on_test_thread(tmp_path, monkeypatch):
    _app()
    dialog = NativeProjectCreationDialog(tmp_path / "audit.jsonl")
    existing = tmp_path / "mutagen.yml"
    existing.write_text("sync: {}\n", encoding="utf-8")
    cases = (
        ("", "Choose the new project file path."),
        (str(tmp_path / "wrong-name.yml"), "must be named mutagen.yml"),
        (str(tmp_path / "missing" / "mutagen.yml"), "directory must already exist"),
        (str(existing), "File already exists; this flow never overwrites native YAML."),
        (str(tmp_path / "mutagen.yaml"), None),
    )
    pending = []
    monkeypatch.setattr(
        dialog,
        "_start_worker",
        lambda work, on_result, on_error: pending.append((work, on_result, on_error)),
    )
    try:
        for path, error in cases:
            dialog.path.setText(path)
            dialog.preview()
            assert len(pending) == 1
            work, on_result, on_error = pending.pop()
            on_result(work())
            dialog._worker_finished()
            assert not dialog.create_button.isEnabled()
            if error is None:
                assert dialog._preview_valid
                assert dialog.status.text().startswith("Preview valid.")
            else:
                assert not dialog._preview_valid
                assert error in dialog.status.text()
        assert existing.read_text(encoding="utf-8") == "sync: {}\n"
    finally:
        _delete_project_creation(dialog)


def test_project_creation_current_status_tracks_language_switch(tmp_path):
    _app()
    set_active_language("en")
    window = _LanguageWindow()
    dialog = NativeProjectCreationDialog(tmp_path / "audit.jsonl", window)
    try:
        dialog.preview()
        _wait_project_creation(dialog)
        assert dialog.status.text() == "Preview blocked:\nChoose the new project file path."

        PreferencesController(window).apply_ui_language("cs")
        assert (
            dialog.status.text() == "Náhled zablokován:\nVyberte cestu k novému souboru projektu."
        )

        dialog.path.setText(str(tmp_path / "mutagen.yml"))
        dialog.preview()
        _wait_project_creation(dialog)
        assert dialog.status.text() == (
            "Náhled je platný. Vytvoří se pouze nový soubor; hooky se nespustí."
        )
        PreferencesController(window).apply_ui_language("en")
        assert dialog.status.text() == (
            "Preview valid. Creation writes a new file only; it does not execute hooks."
        )
    finally:
        _delete_project_creation(dialog)


def test_project_creation_chooser_and_worker_failure_localize(tmp_path, monkeypatch):
    _app()
    set_active_language("cs")
    path = tmp_path / "mutagen.yml"
    dialog = NativeProjectCreationDialog(path)
    chooser_args = []
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *_args: chooser_args.append(_args) or ("", ""),
    )
    dialog.choose_path()
    assert chooser_args[0][1] == "Vytvořit nativní projekt Mutagenu"
    assert chooser_args[0][3] == "Projekt Mutagenu (mutagen.yml *.yaml)"

    dialog.audit_path = tmp_path / "audit.jsonl"
    dialog.path.setText(str(path))
    dialog.preview()
    _wait_project_creation(dialog)
    dialog.consent.setChecked(True)

    def fail_creation(*_args, **_kwargs):
        raise project_viewer_module.ProjectStoreError(
            "Project audit must be stored in a separate local file."
        )

    monkeypatch.setattr(
        project_viewer_module,
        "create_native_project_file",
        fail_creation,
    )
    dialog.create_file()
    _wait_project_creation(dialog)
    assert not path.exists()
    assert dialog.status.text() == (
        "Operace se souborem projektu selhala: "
        "Audit projektu musí být uložen do samostatného místního souboru."
    )
    set_active_language("en")


@pytest.mark.parametrize(
    ("language", "list_label", "start_label", "run_label"),
    [
        ("en", "List project sessions", "Start project sessions", "Run named command"),
        ("cs", "Zobrazit relace projektu", "Spustit relace projektu", "Spustit pojmenovaný příkaz"),
    ],
)
def test_project_action_labels_preserve_exact_cli_selection(
    tmp_path, language, list_label, start_label, run_label
):
    _app()
    previous_language = active_language()
    set_active_language(language)
    project = tmp_path / "mutagen.yml"
    project.write_text(
        "sync: {}\nbeforeCreate:\n  - echo prepare\ncommands:\n  logs: echo logs\n",
        encoding="utf-8",
    )
    dialog = NativeProjectActionDialog(
        load_native_project(project), object(), tmp_path / "audit.jsonl"
    )
    try:
        assert dialog.action.currentText() == list_label
        for action_id, label, arguments in (
            ("list", list_label, ("list",)),
            ("start", start_label, ("start",)),
            ("run", run_label, ("run", "logs")),
        ):
            index = dialog.action.findData(action_id)
            assert index >= 0
            dialog.action.setCurrentIndex(index)
            _wait_action_preview(dialog)
            assert dialog.action.currentText() == label
            plan = dialog.current_plan()
            assert plan.action == action_id
            assert plan.argv == ("project", *arguments, "--project-file", str(project))
            assert plan.read_only == (action_id == "list")
            if action_id != "list":
                assert plan.shell_consent_required
                assert not dialog.execute_button.isEnabled()
                # Show what will run before the command details that may fill the viewport.
                preview = dialog.preview.toPlainText()
                shell_text = "echo prepare" if action_id == "start" else "echo logs"
                argv_heading = (
                    "Přesné argumenty příkazu (JSON):" if language == "cs" else "Exact argv (JSON):"
                )
                assert preview.index(shell_text) < preview.index(argv_heading)
                if language == "cs":
                    risk = (
                        "Spustí relace a hooky tohoto projektu"
                        if action_id == "start"
                        else "Spustí jeden příkaz shellu z tohoto projektu"
                    )
                    assert f"Riziko: R3 · {risk}" in preview
                    assert "ID nativního projektu: Není spuštěn" in preview
    finally:
        _delete_action_dialog(dialog)
        set_active_language(previous_language)


def test_mutating_project_action_risk_descriptions_have_czech_copy():
    for action_id in PROJECT_ACTIONS:
        if action_id == "list":
            continue
        description = ACTION_SPECS[f"project_{action_id}"].description
        assert translate_text(description, "cs") != description


def test_project_action_preflight_failure_localizes_title_and_message(tmp_path, monkeypatch):
    _app()
    set_active_language("cs")
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    dialog = NativeProjectActionDialog(
        load_native_project(project), object(), tmp_path / "audit.jsonl"
    )
    try:
        _wait_action_preview(dialog)
        dialog._preview_key = None
        warnings = []
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda _parent, title, message: warnings.append((title, message)),
        )
        dialog.execute()
        assert warnings == [
            (
                "Nativní projekt Mutagenu",
                "Cíl projektu se od náhledu změnil; aktualizujte jej a znovu zkontrolujte.",
            )
        ]
    finally:
        _delete_action_dialog(dialog)
        set_active_language("en")


def test_project_action_execution_failure_localizes_title_and_message(tmp_path, monkeypatch):
    _app()
    set_active_language("cs")
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    dialog = NativeProjectActionDialog(
        load_native_project(project), object(), tmp_path / "audit.jsonl"
    )
    try:
        dialog.action.setCurrentIndex(dialog.action.findData("list"))
        _wait_action_preview(dialog)
        error = "Project target changed after preview; refresh and review again."

        def fail_action(*_args, **_kwargs):
            raise project_viewer_module.ProjectActionError(error)

        monkeypatch.setattr(project_viewer_module, "execute_project_action", fail_action)
        warnings = []
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda _parent, title, message: warnings.append((title, message)),
        )
        dialog.execute()
        assert warnings == [
            (
                "Nativní projekt Mutagenu",
                "Cíl projektu se od náhledu změnil; aktualizujte jej a znovu zkontrolujte.",
            )
        ]
    finally:
        _delete_action_dialog(dialog)
        set_active_language("en")
