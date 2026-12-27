"""Presentation checks for sync and forwarding creation dialogs."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QApplication,
    QDialogButtonBox,
    QFileDialog,
    QListView,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTreeView,
)

import mutaui.ui.session_dialog as session_dialog_module
from mutaui.services.connection_profiles import ConnectionProfileStore
from mutaui.services.ignore_presets import IgnorePresetError
from mutaui.ui.preferences import (
    active_language,
    set_active_language,
    theme_color,
    theme_stylesheet,
)
from mutaui.ui.session_dialog import SessionDialog
from mutaui.ui.styles.main_stylesheet import CSS
from mutaui.ui.theme_constants import CARD, TEXT


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_file_picker_lists_use_the_selected_theme(qapp, tmp_path, theme):
    window = QMainWindow()
    window.setStyleSheet(theme_stylesheet(CSS, theme))
    dialog = QFileDialog(window, "Select a file", str(tmp_path))
    dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
    dialog.ensurePolished()

    role = QPalette.ColorRole
    expected_colors = {
        role.Base: theme_color(CARD, theme),
        role.Text: theme_color(TEXT, theme),
        role.Highlight: theme_color("#233D4F", theme),
        role.HighlightedText: theme_color(TEXT, theme),
    }
    for view in (dialog.findChild(QTreeView, "treeView"), dialog.findChild(QListView, "listView")):
        assert view is not None
        view.ensurePolished()
        for color_role, expected in expected_colors.items():
            assert view.palette().color(color_role).name().upper() == expected


@pytest.mark.parametrize("language,expected", [("en", "Review session…"), ("cs", "Zkontrolovat relaci…")])
def test_review_action_survives_qt_retranslation(qapp, language, expected):
    from PySide6.QtCore import QEvent

    previous_language = active_language()
    try:
        set_active_language(language)
        dialog = SessionDialog("sync")
        controls = dialog.findChild(QDialogButtonBox)
        qapp.sendEvent(controls, QEvent(QEvent.Type.LanguageChange))
        assert dialog.review_session_button.text() == expected
        assert controls.buttonRole(dialog.review_session_button) == QDialogButtonBox.ButtonRole.AcceptRole
        dialog.deleteLater()
    finally:
        set_active_language(previous_language)


def test_self_check_keeps_its_action_after_qt_retranslation(qapp):
    from PySide6.QtCore import QEvent

    from mutaui.ui.support_bundle_dialog import SupportBundleDialog

    dialog = SupportBundleDialog(snapshot_preview="", event_count=0, monitored_line_count=0)
    dialog.mode.setCurrentIndex(dialog.mode.findData("self_check"))
    save = dialog.button_box.button(QDialogButtonBox.StandardButton.Save)
    expected = save.text()
    assert expected in {"Run self-check", "Spustit kontrolu"}
    qapp.sendEvent(dialog.button_box, QEvent(QEvent.Type.LanguageChange))
    assert save.text() == expected
    dialog.deleteLater()


def test_standard_dialog_buttons_follow_the_application_language(qapp):
    previous_language = active_language()
    button = QDialogButtonBox.StandardButton
    try:
        for language, expected in (
            ("en", ("Cancel", "Yes", "No")),
            ("cs", ("Zrušit", "Ano", "Ne")),
            ("cs", ("Zrušit", "Ano", "Ne")),
            ("en", ("Cancel", "Yes", "No")),
        ):
            set_active_language(language)
            box = QDialogButtonBox(button.Cancel | button.Yes | button.No)
            actual = tuple(
                box.button(role).text().replace("&", "")
                for role in (button.Cancel, button.Yes, button.No)
            )
            assert actual == expected
    finally:
        set_active_language(previous_language)


@pytest.mark.parametrize(
    ("language", "mode", "expected"),
    [
        (
            "en",
            "two-way-resolved",
            "This mode resolves conflicts automatically with ALPHA as the winner. "
            "Unmerged changes on BETA can be lost. Continue?",
        ),
        (
            "cs",
            "two-way-resolved",
            "Tento režim automaticky řeší konflikty ve prospěch ALPHA. "
            "Nesloučené změny na BETA mohou být ztraceny. Pokračovat?",
        ),
        (
            "en",
            "one-way-replica",
            "This mode makes BETA an exact copy of ALPHA and can overwrite or delete "
            "files on BETA that are not on ALPHA. Continue?",
        ),
        (
            "cs",
            "one-way-replica",
            "Tento režim vytvoří na BETA přesnou kopii ALPHA a může přepsat nebo smazat "
            "soubory, které na ALPHA nejsou. Pokračovat?",
        ),
    ],
)
def test_risky_sync_mode_warning_is_localized_and_defaults_to_no(
    qapp, monkeypatch, language, mode, expected
):
    monkeypatch.setattr(session_dialog_module, "active_language", lambda: language)
    warnings = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *args: warnings.append(args) or QMessageBox.StandardButton.No,
    )
    dialog = SessionDialog("sync", ui_mode="advanced")
    dialog.a.setText("C:/source")
    dialog.b.setText("user@host:/target")
    dialog.mode.setCurrentText(mode)

    dialog.validate()

    assert warnings[-1][2] == expected
    assert warnings[-1][3] == QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
    assert warnings[-1][4] == QMessageBox.StandardButton.No
    assert dialog.result() == 0
    dialog.close()


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", "Could not read ignore rules: fixture parse failure"),
        ("cs", "Pravidla ignorování nelze načíst: fixture parse failure"),
    ],
)
def test_ignore_import_error_message_is_localized(qapp, tmp_path, monkeypatch, language, expected):
    monkeypatch.setattr(session_dialog_module, "active_language", lambda: language)
    source = tmp_path / ".gitignore"
    source.write_text("*.tmp\n", encoding="utf-8")
    monkeypatch.setattr(
        session_dialog_module.QFileDialog,
        "getOpenFileName",
        lambda *_args: (str(source), ""),
    )
    monkeypatch.setattr(
        session_dialog_module,
        "load_ignore_file",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(IgnorePresetError("fixture parse failure")),
    )
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))

    SessionDialog("sync").import_ignore_file()

    assert warnings[-1][2] == expected


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", "Could not explain this ignore path: fixture config failure"),
        ("cs", "Pravidlo pro tuto cestu nelze vysvětlit: fixture config failure"),
    ],
)
def test_ignore_preview_error_message_is_localized(qapp, monkeypatch, language, expected):
    monkeypatch.setattr(session_dialog_module, "active_language", lambda: language)
    monkeypatch.setattr(
        session_dialog_module.QInputDialog,
        "getText",
        lambda *_args: ("file.txt", True),
    )
    monkeypatch.setattr(
        session_dialog_module,
        "load_effective_sync_configuration",
        lambda *_args: SimpleNamespace(valid=False, error="fixture config failure"),
    )
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))

    SessionDialog("sync").explain_ignore()

    assert warnings[-1][2] == expected


@pytest.mark.parametrize("language", ["en", "cs"])
def test_basic_forward_reveals_saved_socket_settings_and_matches_advanced(qapp, tmp_path, language):
    original_language = active_language()
    set_active_language(language)
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    protected = store.create(
        "Secure local relay",
        "unix:/tmp/source.sock",
        "tcp:localhost:8080",
        kind="forward",
        defaults={"source.socket.permissionMode": "0600", "source.socket.owner": "relay"},
    )
    simple = store.create("HTTP relay", "tcp:localhost:9000", "tcp:localhost:80", kind="forward")
    basic = SessionDialog(
        "forward",
        ui_mode="basic",
        saved_profiles=(protected, simple),
        settings_file=tmp_path / "settings.json",
    )
    advanced = SessionDialog(
        "forward",
        ui_mode="advanced",
        saved_profiles=(protected, simple),
        settings_file=tmp_path / "settings.json",
    )
    try:
        basic.resize(740, 700)
        basic.show()
        qapp.processEvents()
        section = getattr(basic, "socket_section", None)
        assert section is None or section.isHidden()
        basic.connection_profile.setCurrentIndex(1)
        advanced.connection_profile.setCurrentIndex(1)
        qapp.processEvents()
        assert basic.arguments() == advanced.arguments()
        assert basic.socket_section.isVisible()
        assert basic.socket_overwrite_source.width() == basic.socket_owner_source.width()
        assert "--socket-permission-mode-source=0600" in basic.arguments()
        assert "--socket-owner-source=relay" in basic.arguments()
        assert basic.socket_permission_source.text() == "0600"
        assert basic.forward_socket_error() is None
        basic.socket_permission_source.setText("0770")
        assert "--socket-permission-mode-source=0770" in basic.command_preview.toPlainText()
        basic.a.setText("tcp:localhost:8080")
        assert basic.forward_socket_error() is not None
        basic.connection_profile.setCurrentIndex(2)
        assert basic.socket_section.isHidden()
        assert not any("socket-" in arg for arg in basic.arguments())
        basic.connection_profile.setCurrentIndex(0)
        assert basic.socket_section.isHidden()
        assert basic.socket_permission_source.text() == ""
    finally:
        basic.close()
        advanced.close()
        set_active_language(original_language)


@pytest.mark.parametrize("language", ["en", "cs"])
@pytest.mark.parametrize("mode", ["basic", "advanced"])
def test_sync_saved_detection_and_unrepresented_defaults_are_explicit(
    qapp, tmp_path, monkeypatch, language, mode
):
    original_language = active_language()
    set_active_language(language)
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    custom = store.create(
        "Custom",
        "./source",
        "./target",
        kind="sync",
        defaults={
            "watch.mode": "force-poll",
            "watch.pollingInterval": 17,
            "scanMode": "full",
            "alpha.permissions.defaultFileMode": "0600",
            "permissions.defaultDirectoryMode": "0700",
        },
    )
    plain = store.create("Plain", "./source", "./target", kind="sync")
    dialog = SessionDialog(
        "sync",
        ui_mode=mode,
        saved_profiles=(custom, plain),
        settings_file=tmp_path / "settings.json",
    )
    try:
        dialog.show()
        dialog.connection_profile.setCurrentIndex(1)
        args = dialog.arguments()
        assert "--watch-mode=force-poll" in args
        assert "--watch-polling-interval=17" in args
        assert "--scan-mode=full" in args
        assert (
            dialog.profile_detection_detail.isVisible()
            and "17" in dialog.profile_detection_detail.text()
        )
        assert dialog.unapplied_profile_notice.isVisible()
        assert "alpha.permissions.defaultFileMode" in dialog.unapplied_profile_notice.text()
        assert "0600" in dialog.unapplied_profile_notice.text()
        assert "permissions.defaultDirectoryMode" in dialog.unapplied_profile_notice.text()
        assert not dialog.use_supported_profile_fields.isChecked()
        assert not dialog.review_session_button.isEnabled()
        accepted = []
        dialog.accept = lambda: accepted.append(True)
        monkeypatch.setattr(dialog, "endpoint_error", lambda _endpoint: None)
        dialog.validate()
        assert not accepted
        dialog.use_supported_profile_fields.setChecked(True)
        assert dialog.review_session_button.isEnabled()
        dialog.validate()
        assert accepted == [True]
        dialog.connection_profile.setCurrentIndex(2)
        assert not dialog.unapplied_profile_notice.isVisible()
        assert not dialog.use_supported_profile_fields.isChecked()
        assert dialog.review_session_button.isEnabled()
        assert "--watch-polling-interval=17" not in dialog.arguments()
        dialog.connection_profile.setCurrentIndex(1)
        assert not dialog.use_supported_profile_fields.isChecked()
        assert not dialog.review_session_button.isEnabled()
        dialog.profile.setCurrentIndex(dialog.profile.findData("balanced_poll"))
        assert "--watch-polling-interval=20" in dialog.arguments()
        assert "--watch-polling-interval=17" not in dialog.arguments()
        assert not dialog.profile_detection_detail.isVisible()
    finally:
        dialog.close()
        set_active_language(original_language)


def test_basic_forward_profile_does_not_bypass_socket_overwrite_review(qapp, tmp_path, monkeypatch):
    profile = ConnectionProfileStore(tmp_path / "profiles.json").create(
        "Relay",
        "unix:/tmp/source.sock",
        "tcp:localhost:8080",
        kind="forward",
        defaults={"source.socket.overwriteMode": "overwrite"},
    )
    dialog = SessionDialog(
        "forward",
        ui_mode="basic",
        saved_profiles=(profile,),
        settings_file=tmp_path / "settings.json",
    )
    monkeypatch.setattr(SessionDialog, "local_unix_socket_supported", staticmethod(lambda: True))
    monkeypatch.setattr(
        "mutaui.services.forward_configuration.local_unix_socket_entry_type",
        lambda _endpoint: "socket",
    )
    reviews = []
    accepted = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda *args: reviews.append(args) or QMessageBox.StandardButton.No
    )
    dialog.accept = lambda: accepted.append(True)
    dialog.connection_profile.setCurrentIndex(1)
    dialog.validate()
    assert len(reviews) == 1
    assert "unix:/tmp/source.sock" in reviews[0][2]
    assert reviews[0][4] == QMessageBox.StandardButton.No
    assert not accepted
    dialog.close()


def test_advanced_forward_profile_applies_and_clears_socket_proposals(qapp, tmp_path):
    store = ConnectionProfileStore(tmp_path / "profiles.json")
    profile = store.create(
        "Sensitive forward",
        "socket:/run/source.sock",
        "socket:/run/destination.sock",
        kind="forward",
        defaults={
            "source.socket.owner": "source-owner",
            "source.socket.group": "source-group",
            "source.socket.permissionMode": "0600",
            "source.socket.overwriteMode": "overwrite",
            "destination.socket.owner": "destination-owner",
            "destination.socket.group": "destination-group",
            "destination.socket.permissionMode": "0660",
            "destination.socket.overwriteMode": "overwrite",
        },
    )
    dialog = SessionDialog("forward", ui_mode="advanced", saved_profiles=(profile,))
    assert dialog.connection_profile is not None

    dialog.connection_profile.setCurrentIndex(1)

    assert dialog.a.text() == profile.endpoint_a
    assert dialog.b.text() == profile.endpoint_b
    assert dialog.socket_owner_source.text() == "source-owner"
    assert dialog.socket_group_source.text() == "source-group"
    assert dialog.socket_permission_source.text() == "0600"
    assert dialog.socket_overwrite_source.currentData() == "overwrite"
    assert dialog.socket_owner_destination.text() == "destination-owner"
    assert dialog.socket_group_destination.text() == "destination-group"
    assert dialog.socket_permission_destination.text() == "0660"
    assert dialog.socket_overwrite_destination.currentData() == "overwrite"

    dialog.connection_profile.setCurrentIndex(0)

    assert dialog.a.text() == dialog._base_a
    assert dialog.b.text() == dialog._base_b
    for control in (
        dialog.socket_owner_source,
        dialog.socket_group_source,
        dialog.socket_permission_source,
        dialog.socket_owner_destination,
        dialog.socket_group_destination,
        dialog.socket_permission_destination,
    ):
        assert control.text() == ""
    assert dialog.socket_overwrite_source.currentData() == "leave"
    assert dialog.socket_overwrite_destination.currentData() == "leave"
    dialog.close()


def test_advanced_forward_rejects_socket_overwrite_confirmation(qapp, monkeypatch):
    dialog = SessionDialog("forward", ui_mode="advanced")
    dialog.a.setText("unix:/tmp/source.sock")
    dialog.b.setText("unix:/tmp/destination.sock")
    dialog.socket_overwrite_source.setCurrentIndex(
        dialog.socket_overwrite_source.findData("overwrite")
    )
    monkeypatch.setattr(SessionDialog, "local_unix_socket_supported", staticmethod(lambda: True))
    monkeypatch.setattr(
        "mutaui.services.forward_configuration.local_unix_socket_entry_type",
        lambda _endpoint: "socket",
    )
    warnings = []
    accepted = []

    def reject_overwrite(*args):
        warnings.append(args)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "warning", reject_overwrite)
    dialog.accept = lambda: accepted.append(True)

    dialog.validate()

    assert len(warnings) == 1
    assert warnings[0][1] == "Review Socket Overwrite"
    assert "unix:/tmp/source.sock" in warnings[0][2]
    assert "high-risk confirmation" in warnings[0][2]
    assert warnings[0][3] == QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
    assert warnings[0][4] == QMessageBox.StandardButton.No
    assert accepted == []
    dialog.close()


def test_advanced_forward_accepts_socket_overwrite_after_explicit_yes(qapp, monkeypatch):
    dialog = SessionDialog("forward", ui_mode="advanced")
    dialog.a.setText("unix:/tmp/source.sock")
    dialog.b.setText("unix:/tmp/destination.sock")
    dialog.socket_overwrite_source.setCurrentIndex(
        dialog.socket_overwrite_source.findData("overwrite")
    )
    monkeypatch.setattr(SessionDialog, "local_unix_socket_supported", staticmethod(lambda: True))
    monkeypatch.setattr(
        "mutaui.services.forward_configuration.local_unix_socket_entry_type",
        lambda _endpoint: "socket",
    )
    warnings = []
    accepted = []

    def confirm_overwrite(*args):
        warnings.append(args)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "warning", confirm_overwrite)
    dialog.accept = lambda: accepted.append(True)

    dialog.validate()

    assert len(warnings) == 1
    assert warnings[0][1] == "Review Socket Overwrite"
    assert warnings[0][3] == QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
    assert warnings[0][4] == QMessageBox.StandardButton.No
    assert accepted == [True]
    dialog.close()


@pytest.mark.parametrize("language", ["en", "cs"])
@pytest.mark.parametrize("mode", ["basic", "advanced"])
def test_sync_browse_buttons_select_either_local_folder(
    qapp, monkeypatch, tmp_path, language, mode
):
    from mutaui.ui.preferences import active_language, set_active_language

    old_language = active_language()
    set_active_language(language)
    try:
        dialog = SessionDialog("sync", ui_mode=mode)
        by_name = {button.accessibleName(): button for button in dialog.findChildren(QPushButton)}
        alpha_name, beta_name = (
            ("Browse ALPHA folder", "Browse BETA folder")
            if language == "en"
            else ("Vybrat složku ALPHA", "Vybrat složku BETA")
        )
        assert dialog.a.accessibleName() == (
            "Endpoint A (ALPHA)" if language == "en" else "Koncový bod A (ALPHA)"
        )
        assert dialog.b.accessibleName() == (
            "Endpoint B (BETA)" if language == "en" else "Koncový bod B (BETA)"
        )
        alpha, beta = str(tmp_path / "alpha"), str(tmp_path / "beta")
        choices = iter((alpha, beta, ""))
        monkeypatch.setattr(
            session_dialog_module.QFileDialog,
            "getExistingDirectory",
            lambda *_args: next(choices),
        )
        by_name[alpha_name].click()
        by_name[beta_name].click()
        assert dialog.a.text() == alpha
        assert dialog.b.text() == beta
        by_name[beta_name].click()
        assert dialog.a.text() == alpha
        assert dialog.b.text() == beta
        dialog.close()
    finally:
        set_active_language(old_language)
