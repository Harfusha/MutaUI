"""Returning from a saved connection profile restores the manual draft."""
from __future__ import annotations

import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from mutaui.services.connection_profiles import ConnectionProfile
from mutaui.ui import session_dialog as session_module
from mutaui.ui.session_dialog import SessionDialog


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def _template(kind, identifier):
    if kind == "sync":
        return ConnectionProfile(
            identifier, "Template " + identifier, "sync",
            "./template-" + identifier, "host:/template-" + identifier,
            defaults={
                "mode": "two-way-safe",
                "ignore.paths": ["template/"],
                "ignore.vcs": True,
                "watch.mode": "force-poll",
                "watch.pollingInterval": 20,
                "compression.algorithm": "deflate",
            },
        )
    return ConnectionProfile(
        identifier, "Forward template", "forward",
        "host:unix:/template-source", "host:unix:/template-destination",
        defaults={
            "source.socket.overwriteMode": "overwrite",
            "source.socket.owner": "template-owner",
            "destination.socket.permissionMode": "0640",
        },
    )


def _counter(wizard, monkeypatch):
    calls = []
    original = wizard.arguments

    def counted():
        calls.append(True)
        return original()

    monkeypatch.setattr(wizard, "arguments", counted)
    return calls, original


def _one_preview(wizard, calls, original):
    assert calls == [True]
    assert wizard.command_preview.toPlainText() == json.dumps(
        [wizard.executable, wizard.kind, "create", *original()], ensure_ascii=False, indent=2
    )
    calls.clear()


def test_manual_sync_draft_survives_template_roundtrip(qapp, tmp_path, monkeypatch):
    wizard = SessionDialog(
        "sync", saved_profiles=(_template("sync", "A"), _template("sync", "B")),
        settings_file=tmp_path / "settings.json",
    )
    try:
        wizard.name.setText(" manual name ")
        wizard.a.setText("./manual alpha")
        wizard.b.setText("manual-host:/draft beta")
        wizard.mode.setCurrentText("one-way-safe")
        wizard.ignore.setPlainText("cache/\n!cache/item\n")
        wizard.ignore_vcs.setCheckState(Qt.CheckState.PartiallyChecked)
        wizard.profile.setCurrentIndex(wizard.profile.findData("eco_poll"))
        calls, original = _counter(wizard, monkeypatch)
        manual_vector = tuple(original())

        wizard.connection_profile.setCurrentIndex(1)
        _one_preview(wizard, calls, original)
        assert wizard.name.text() == "Template A"
        assert not wizard.review_session_button.isEnabled()
        wizard.use_supported_profile_fields.setChecked(True)
        assert wizard.review_session_button.isEnabled()
        wizard.name.setText("Edited template A")
        wizard.pause.setChecked(True)
        calls.clear()

        wizard.connection_profile.setCurrentIndex(2)
        _one_preview(wizard, calls, original)
        assert wizard.name.text() == "Template B"
        wizard.connection_profile.setCurrentIndex(1)
        _one_preview(wizard, calls, original)
        assert wizard.name.text() == "Template A"  # templates still load their saved values
        wizard.connection_profile.setCurrentIndex(0)
        _one_preview(wizard, calls, original)
        assert wizard.name.text() == " manual name "
        assert wizard.a.text() == "./manual alpha" and wizard.b.text() == "manual-host:/draft beta"
        assert wizard.mode.currentText() == "one-way-safe"
        assert wizard.ignore.toPlainText() == "cache/\n!cache/item\n"
        assert wizard.ignore_vcs.checkState() == Qt.CheckState.PartiallyChecked
        assert wizard.profile.currentData() == "eco_poll"
        assert wizard.pause.isChecked()  # latest global control is not restored from the draft
        assert tuple(x for x in original() if x != "--paused") == manual_vector
        assert wizard._unapplied_profile_keys == ()
        assert not wizard.use_supported_profile_fields.isChecked()
        assert wizard.review_session_button.isEnabled()
    finally:
        wizard.close()


def test_manual_forward_socket_draft_survives_template_roundtrip(qapp, tmp_path, monkeypatch):
    wizard = SessionDialog(
        "forward", ui_mode="advanced", saved_profiles=(_template("forward", "A"),),
        settings_file=tmp_path / "settings.json",
    )
    try:
        wizard.name.setText(" Manual forward ")
        wizard.a.setText("host:unix:/manual-source")
        wizard.b.setText("host:unix:/manual-destination")
        wizard.socket_overwrite_source.setCurrentIndex(
            wizard.socket_overwrite_source.findData("overwrite")
        )
        wizard.socket_owner_source.setText(" manual-owner ")
        wizard.socket_group_source.setText("manual-group")
        wizard.socket_permission_destination.setText("0600")
        calls, original = _counter(wizard, monkeypatch)
        manual_vector = tuple(original())
        wizard.connection_profile.setCurrentIndex(1)
        _one_preview(wizard, calls, original)
        assert wizard.socket_owner_source.text() == "template-owner"
        wizard.connection_profile.setCurrentIndex(0)
        _one_preview(wizard, calls, original)
        assert wizard.name.text() == " Manual forward "
        assert wizard.a.text() == "host:unix:/manual-source"
        assert wizard.socket_owner_source.text() == " manual-owner "
        assert wizard.socket_group_source.text() == "manual-group"
        assert wizard.socket_permission_destination.text() == "0600"
        assert tuple(original()) == manual_vector
    finally:
        wizard.close()


def test_profile_aba_invalidates_old_review_even_when_final_vector_matches(
    qapp, tmp_path, monkeypatch
):
    wizard = SessionDialog(
        "sync", saved_profiles=(_template("sync", "A"),),
        settings_file=tmp_path / "settings.json",
    )
    try:
        if not hasattr(wizard, "_creation_review_context"):
            pytest.skip("Requires the separately composed reviewed-creation context predecessor")
        wizard.name.setText("Manual")
        wizard.a.setText("./manual-a")
        wizard.b.setText("./manual-b")
        reviewed = wizard._creation_review_context()
        wizard._reviewed_creation = reviewed
        warnings = []
        monkeypatch.setattr(
            session_module.QMessageBox, "warning", lambda *_args: warnings.append(True)
        )
        wizard.connection_profile.setCurrentIndex(1)
        wizard.connection_profile.setCurrentIndex(0)
        assert tuple(wizard.arguments()) == reviewed.arguments
        assert wizard._reviewed_creation is None
        assert not wizard._creation_review_current(reviewed)
        assert warnings == [True]
    finally:
        wizard.close()
