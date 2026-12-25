from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import mutaui.services.connection_profiles as profile_store
import mutaui.ui.controllers.settings_bundle_controller as controller


@pytest.mark.parametrize("language", ["en", "cs"])
@pytest.mark.parametrize("mode", ["valid", "second-read-invalid", "invalid", "read-error", "constructor-error"])
def test_profile_manager_opens_one_authoritative_snapshot_or_reports_failure(
    tmp_path, monkeypatch, language, mode
):
    path = tmp_path / "connection-profiles.json"
    valid = json.dumps({"schema_version": 1, "profiles": []}).encode("utf-8")
    initial_bytes = b"{broken" if mode == "invalid" else valid
    path.write_bytes(initial_bytes)
    reads = []
    opened = []
    warnings = []
    original_read = profile_store.read_private_bytes
    host = object()

    def tracked_read(target, *args, **kwargs):
        assert target == path
        reads.append(target)
        if mode == "second-read-invalid" and len(reads) > 1:
            return b"{changed"
        if mode == "read-error":
            raise PermissionError("synthetic read denied")
        return original_read(target, *args, **kwargs)

    def fake_dialog(parent, store):
        assert parent is host
        assert store.path == path
        assert store.profiles == []
        return SimpleNamespace(exec=lambda: opened.append(store))

    monkeypatch.setattr(profile_store, "read_private_bytes", tracked_read)
    monkeypatch.setattr(controller, "settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(controller, "active_language", lambda: language)
    monkeypatch.setattr(controller, "ConnectionProfilesDialog", fake_dialog)
    monkeypatch.setattr(controller.QMessageBox, "warning", lambda *args: warnings.append(args[1:]))

    if mode == "constructor-error":
        def fail_constructor(target):
            assert target == path
            raise OSError("synthetic constructor error")

        monkeypatch.setattr(controller, "ConnectionProfileStore", fail_constructor)

    controller.SettingsBundleMixin.manage_connection_profiles(host)

    # Constructor is the only reader, so a change after the accepted snapshot
    # cannot race a duplicate preflight. Existing store write guards still own
    # later edit-generation checks.
    assert len(reads) == (0 if mode == "constructor-error" else 1)
    assert path.read_bytes() == initial_bytes
    if mode in {"valid", "second-read-invalid"}:
        assert len(opened) == 1
        assert not warnings
    else:
        assert not opened
        assert len(warnings) == 1
        title, text = warnings[0]
        if language == "cs":
            assert title == "Profily připojení nejsou dostupné"
            assert text.startswith("Místní soubor profilů se nepodařilo otevřít a zůstal beze změny.")
        else:
            assert title == "Connection Profiles Unavailable"
            assert text.startswith("The local profile file could not be opened and was left unchanged.")
        assert {
            "invalid": "JSONDecodeError",
            "read-error": "PermissionError",
            "constructor-error": "synthetic constructor error",
        }[mode] in text
