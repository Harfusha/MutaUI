"""Real Qt worker delivery and closed-dialog behavior without external SSH hosts."""

import threading

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from shiboken6 import isValid

from mutaui.services.ssh_profiles import SSHCommandResult
from mutaui.ui import ssh_profile_manager as module


@pytest.fixture
def qapp():
    application = QApplication.instance() or QApplication([])
    yield application
    assert QThreadPool.globalInstance().waitForDone(3000)
    application.processEvents()


def _dialog(tmp_path):
    config = tmp_path / "ssh_config"
    config.write_text("Host host\nHostName host.example\n", encoding="utf-8")
    dialog = module.SSHProfileManagerDialog(config_path=config)
    dialog.show()
    return dialog


def test_missing_ssh_config_guides_user_until_reload(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "active_language", lambda: "en")
    config = tmp_path / "ssh_config"
    dialog = module.SSHProfileManagerDialog(config_path=config)
    assert "not found" in dialog.config_status.text()
    assert dialog.config_path_field.isReadOnly()
    assert dialog.config_path_field.text() == str(config)
    assert not dialog.config_notices.toPlainText()
    assert "Create an OpenSSH config" in dialog.details.toPlainText()
    assert not dialog.test_button.isEnabled()
    config.write_text("Host *\n  User deploy\n", encoding="utf-8")
    dialog.reload_config()
    assert "Add a Host alias" in dialog.details.toPlainText()
    assert not dialog.resolve_button.isEnabled()
    config.write_text("Host host\nHostName host.example\n", encoding="utf-8")
    dialog.reload_config()
    assert dialog.details.toPlainText() == ""
    assert dialog.test_button.isEnabled()
    assert dialog.resolve_button.isEnabled()
    dialog.close()


@pytest.mark.parametrize("language", ["en", "cs"])
def test_manager_lists_equals_delimited_host_without_ssh(qapp, tmp_path, monkeypatch, language):
    monkeypatch.setattr(module, "active_language", lambda: language)
    config = tmp_path / "ssh_config"
    original = "Host=build\nHostName = build.example\n"
    config.write_text(original, encoding="utf-8")
    dialog = module.SSHProfileManagerDialog(config_path=config)
    try:
        assert dialog.alias_input.count() == 1
        assert dialog.alias_input.currentText() == "build"
        assert dialog.resolve_button.isEnabled() and dialog.test_button.isEnabled()
        assert dialog.details.toPlainText() == ""
        assert config.read_text(encoding="utf-8") == original
    finally:
        dialog.close()


def test_invalid_ssh_config_shows_how_to_recover(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "active_language", lambda: "en")
    config = tmp_path / "ssh_config"
    config.write_bytes(b"Host host\n\xff")
    dialog = module.SSHProfileManagerDialog(config_path=config)
    assert "operations are disabled" in dialog.config_status.text()
    assert "fix the file, and reload" in dialog.details.toPlainText()
    assert not dialog.test_button.isEnabled()
    assert not dialog.resolve_button.isEnabled()
    assert dialog.reload_button.isEnabled()
    dialog.close()


@pytest.mark.parametrize("language, notice", [
    ("en", "The selected SSH alias is no longer available. Choose an alias to continue."),
    ("cs", "Vybraný alias SSH již není dostupný. Vyberte alias, se kterým chcete pokračovat."),
])
def test_reload_missing_selected_alias_never_silently_switches_host(qapp, tmp_path, monkeypatch, language, notice):
    monkeypatch.setattr(module, "active_language", lambda: language)
    config = tmp_path / "ssh_config"
    config.write_text("Host alpha\n  HostName alpha.example\nHost beta\n  HostName beta.example\n", encoding="utf-8")
    dialog = module.SSHProfileManagerDialog(config_path=config)
    try:
        assert dialog.alias_input.currentText() == "alpha"
        dialog.alias_input.setCurrentText("beta")
        assert dialog.test_button.isEnabled() and dialog.resolve_button.isEnabled()
        config.write_text("Host alpha\n  HostName alpha.example\nHost gamma\n  HostName gamma.example\n", encoding="utf-8")
        for _ in range(2):
            dialog.reload_config()
            assert dialog.alias_input.currentIndex() == -1
            assert dialog.alias_input.isEnabled()
            assert not dialog.test_button.isEnabled() and not dialog.resolve_button.isEnabled()
            assert notice in dialog.details.toPlainText()
        monkeypatch.setattr(QMessageBox, "question", lambda *_args: pytest.fail("must not offer another host"))
        dialog.resolve_selected()
        dialog.test_selected()
        config.write_text("Host gamma\n  HostName gamma.example\nHost beta\n  HostName beta.example\n", encoding="utf-8")
        dialog.reload_config()
        assert dialog.alias_input.currentText() == "beta"
        assert dialog.test_button.isEnabled() and dialog.resolve_button.isEnabled()
    finally:
        dialog.close()


def test_explicit_alias_choice_after_reload_replaces_missing_selection(qapp, tmp_path):
    config = tmp_path / "ssh_config"
    config.write_text("Host alpha\nHost beta\n", encoding="utf-8")
    dialog = module.SSHProfileManagerDialog(config_path=config)
    try:
        dialog.alias_input.setCurrentText("beta")
        config.write_text("Host alpha\nHost gamma\n", encoding="utf-8")
        dialog.reload_config()
        assert dialog.alias_input.currentIndex() == -1
        dialog.show()
        dialog.alias_input.setFocus()
        QTest.keyClick(dialog.alias_input, Qt.Key.Key_End)
        assert dialog.alias_input.currentText() == "gamma"
        assert dialog.test_button.isEnabled()
        config.write_text("Host beta\nHost gamma\n", encoding="utf-8")
        dialog.reload_config()
        assert dialog.alias_input.currentText() == "gamma"
        assert dialog.resolve_button.isEnabled()
    finally:
        dialog.close()


def _blocked_connection(dialog, monkeypatch, outcome="success"):
    started, release = threading.Event(), threading.Event()
    messages = []

    def run(_alias):
        started.set()
        assert release.wait(3)
        if outcome == "error":
            raise OSError("late connection error")
        return SSHCommandResult(True, "late connection success")

    monkeypatch.setattr(module, "test_ssh_connection", run)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    for kind in ("information", "warning"):
        monkeypatch.setattr(QMessageBox, kind, lambda *_args: messages.append(str(_args[-1])))
    dialog.test_button.click()
    assert started.wait(2)
    return release, messages


def _close(dialog, route):
    if route == "done":
        dialog.accept()
    elif route == "escape":
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
    else:
        dialog.close()


@pytest.mark.parametrize("action", ["resolve", "test"])
@pytest.mark.parametrize("outcome", ["success", "error"])
def test_ssh_worker_delivers_on_gui_thread_and_releases_its_reference(
    qapp, tmp_path, monkeypatch, action, outcome
):
    started, release = threading.Event(), threading.Event()
    worker_threads, gui_threads = [], []
    gui_thread = threading.get_ident()
    messages = []

    def run(alias, **kwargs):
        assert alias == "host"
        if action == "resolve":
            assert kwargs == {"allow_match_exec": True}
        else:
            assert not kwargs
        worker_threads.append(threading.get_ident())
        started.set()
        assert release.wait(3)
        if outcome == "error":
            raise OSError("controlled SSH failure")
        return SSHCommandResult(True, "SSH completed", {"hostname": ("host.example",)})

    monkeypatch.setattr(
        module, "resolve_ssh_options" if action == "resolve" else "test_ssh_connection", run
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    for kind in ("information", "warning"):
        monkeypatch.setattr(QMessageBox, kind, lambda *_args: messages.append(str(_args[-1])))
    dialog = _dialog(tmp_path)
    dialog.details.textChanged.connect(lambda: gui_threads.append(threading.get_ident()))
    try:
        getattr(dialog, f"{action}_button").click()
        assert started.wait(2)
        assert dialog._running
        assert not dialog.alias_input.isEnabled()
        release.set()
        # Complete the real worker before pumping GUI events. A temporary local
        # Worker/WorkerSignals reference must not lose its queued result here.
        assert QThreadPool.globalInstance().waitForDone(3000)
        qapp.processEvents()
        assert not dialog._running
        assert dialog.alias_input.isEnabled()
        assert getattr(dialog, "_active_worker", None) is None
        expected = (
            "controlled SSH failure"
            if outcome == "error"
            else ("host.example" if action == "resolve" else "SSH completed")
        )
        assert expected in dialog.details.toPlainText()
        assert worker_threads and all(identity != gui_thread for identity in worker_threads)
        assert gui_threads and set(gui_threads) == {gui_thread}
        assert len(messages) == (1 if action == "test" else 0)
    finally:
        release.set()
        assert QThreadPool.globalInstance().waitForDone(3000)
        dialog.close()
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("route", ["done", "escape", "window"])
@pytest.mark.parametrize("outcome", ["success", "error"])
def test_closing_busy_ssh_dialog_discards_late_result_and_message_boxes(
    qapp, tmp_path, monkeypatch, route, outcome
):
    dialog = _dialog(tmp_path)
    release, messages = _blocked_connection(dialog, monkeypatch, outcome)
    before = dialog.details.toPlainText()
    try:
        _close(dialog, route)
        assert not dialog.isVisible()
        assert not dialog._running
        assert dialog._active_worker is None
        assert not dialog._worker_connections
        if route == "window":
            dialog.deleteLater()
            QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)
            assert not isValid(dialog)
        release.set()
        assert QThreadPool.globalInstance().waitForDone(3000)
        qapp.processEvents()
        assert messages == []
        if isValid(dialog):
            assert dialog.details.toPlainText() == before
    finally:
        release.set()
        assert QThreadPool.globalInstance().waitForDone(3000)
        if isValid(dialog):
            dialog.deleteLater()
            QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("route", ["done", "escape", "window"])
def test_declining_ssh_close_preserves_the_active_worker_and_its_result(
    qapp, tmp_path, monkeypatch, route
):
    dialog = _dialog(tmp_path)
    release, messages = _blocked_connection(dialog, monkeypatch)
    active = dialog._active_worker
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.No)
    try:
        _close(dialog, route)
        assert dialog.isVisible()
        assert dialog._running
        assert dialog._active_worker is active
        release.set()
        assert QThreadPool.globalInstance().waitForDone(3000)
        qapp.processEvents()
        assert not dialog._running
        assert dialog._active_worker is None
        assert messages == ["late connection success"]
    finally:
        release.set()
        assert QThreadPool.globalInstance().waitForDone(3000)
        dialog.close()
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("outcome", ["success", "error"])
def test_ssh_result_already_queued_when_dialog_closes_is_not_delivered(
    qapp, tmp_path, monkeypatch, outcome
):
    dialog = _dialog(tmp_path)
    release, messages = _blocked_connection(dialog, monkeypatch, outcome)
    before = dialog.details.toPlainText()
    try:
        release.set()
        assert QThreadPool.globalInstance().waitForDone(3000)
        dialog.accept()
        qapp.processEvents()
        assert messages == []
        assert dialog.details.toPlainText() == before
        assert dialog._active_worker is None
    finally:
        release.set()
        assert QThreadPool.globalInstance().waitForDone(3000)
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)
