"""A saved connection profile renders one final, exact command preview."""
from __future__ import annotations

import json

import pytest
from PySide6.QtWidgets import QApplication

from mutaui.services.connection_profiles import ConnectionProfile
from mutaui.ui.session_dialog import SessionDialog


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def _sync_profiles():
    return (
        ConnectionProfile(
            "sync-custom", "Sync custom", "sync", "./alpha", "user@fixture:/beta",
            defaults={
                "mode": "one-way-safe",
                "ignore.paths": ["cache/", "!cache/item", "a,b"],
                "ignore.vcs": True,
                "watch.mode": "force-poll",
                "watch.pollingInterval": 20,
                "scanMode": "full",
                "compression.algorithm": "deflate",
            },
        ),
        ConnectionProfile(
            "sync-balanced", "Sync balanced", "sync", "./other", "host:/other",
            defaults={
                "mode": "two-way-safe",
                "watch.mode": "force-poll",
                "watch.pollingInterval": 20,
            },
        ),
    )


def _forward_profile():
    return ConnectionProfile(
        "forward-fixture", "Forward fixture", "forward",
        "user@fixture:unix:/alpha", "user@fixture:unix:/beta",
        defaults={
            "source.socket.overwriteMode": "overwrite",
            "source.socket.owner": "owner-a",
            "source.socket.group": "group-a",
            "source.socket.permissionMode": "0600",
            "destination.socket.overwriteMode": "overwrite",
            "destination.socket.owner": "owner-b",
            "destination.socket.group": "group-b",
            "destination.socket.permissionMode": "0640",
        },
    )


def _count_preview(wizard, monkeypatch):
    calls, rendered = [], []
    original_args = wizard.arguments
    original_preview = wizard.command_preview.setPlainText

    def arguments():
        calls.append(True)
        return original_args()

    def preview(text):
        rendered.append(text)
        original_preview(text)

    monkeypatch.setattr(wizard, "arguments", arguments)
    monkeypatch.setattr(wizard.command_preview, "setPlainText", preview)
    return calls, rendered, original_args


def _expect(wizard, calls, rendered, original_args, expected_vector):
    assert len(calls) == len(rendered) == 1
    assert original_args() == expected_vector
    expected_text = json.dumps(
        [wizard.executable, wizard.kind, "create", *expected_vector], ensure_ascii=False, indent=2
    )
    assert rendered[0] == expected_text
    assert wizard.command_preview.toPlainText() == expected_text
    calls.clear()
    rendered.clear()


def test_sync_saved_profile_choices_render_final_vector_once(qapp, tmp_path, monkeypatch):
    wizard = SessionDialog(
        "sync", saved_profiles=_sync_profiles(), settings_file=tmp_path / "settings.json"
    )
    try:
        calls, rendered, original_args = _count_preview(wizard, monkeypatch)
        initial = original_args()
        wizard.connection_profile.setCurrentIndex(1)
        custom = [
            "--name=Sync custom", "--mode=one-way-safe", "--watch-mode=force-poll",
            "--watch-polling-interval=20", "--scan-mode=full", "--ignore-vcs",
            "--ignore=cache/", "--ignore=!cache/item", '--ignore="a,b"',
            "./alpha", "user@fixture:/beta",
        ]
        _expect(wizard, calls, rendered, original_args, custom)
        assert wizard._unapplied_profile_keys == ("compression.algorithm",)
        assert not wizard.review_session_button.isEnabled()
        wizard.use_supported_profile_fields.setChecked(True)
        assert wizard.review_session_button.isEnabled()
        assert calls == rendered == []
        wizard.connection_profile.setCurrentIndex(2)
        balanced = [
            "--name=Sync balanced", "--mode=two-way-safe", "--watch-mode=force-poll",
            "--watch-polling-interval=20", "./other", "host:/other",
        ]
        _expect(wizard, calls, rendered, original_args, balanced)
        assert wizard._unapplied_profile_keys == () and wizard.review_session_button.isEnabled()
        wizard.connection_profile.setCurrentIndex(0)
        _expect(wizard, calls, rendered, original_args, initial)

        # A manual edit still updates immediately; batching is profile application only.
        wizard.name.setText("Edited")
        _expect(wizard, calls, rendered, original_args, ["--name=Edited", *initial])
    finally:
        wizard.close()


def test_forward_socket_profile_and_manual_controls_render_once(qapp, tmp_path, monkeypatch):
    wizard = SessionDialog(
        "forward", saved_profiles=(_forward_profile(),), settings_file=tmp_path / "settings.json"
    )
    try:
        calls, rendered, original_args = _count_preview(wizard, monkeypatch)
        initial = original_args()
        wizard.connection_profile.setCurrentIndex(1)
        expected = [
            "--name=Forward fixture", "--socket-overwrite-mode=leave",
            "--socket-overwrite-mode-source=overwrite", "--socket-owner-source=owner-a",
            "--socket-group-source=group-a", "--socket-permission-mode-source=0600",
            "--socket-overwrite-mode-destination=overwrite", "--socket-owner-destination=owner-b",
            "--socket-group-destination=group-b", "--socket-permission-mode-destination=0640",
            "user@fixture:unix:/alpha", "user@fixture:unix:/beta",
        ]
        _expect(wizard, calls, rendered, original_args, expected)
        assert not wizard.socket_section.isHidden()
        wizard.socket_owner_source.setText("reviewed-owner")
        expected[3] = "--socket-owner-source=reviewed-owner"
        _expect(wizard, calls, rendered, original_args, expected)
        wizard.connection_profile.setCurrentIndex(0)
        _expect(wizard, calls, rendered, original_args, initial)
        assert wizard.socket_section.isHidden()
    finally:
        wizard.close()
