"""Session settings persistence must remain tied to its exact reviewed local profile."""

from __future__ import annotations

import copy
import hashlib
import json
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLineEdit, QMessageBox

import app as app_module
from mutaui.adapters import settings
from mutaui.ui.controllers import session_actions_controller as controller


def session_row() -> dict:
    return {
        "identifier": "sync-review",
        "name": "Reviewed",
        "status": "watching",
        "alpha": {"protocol": 0, "path": "/synthetic/a"},
        "beta": {"protocol": 0, "path": "/synthetic/b"},
    }


def harness(tmp_path, monkeypatch, *, onboarding_overlay=False):
    path = tmp_path / "settings.json"
    values = copy.deepcopy(settings.DEFAULT_SETTINGS)
    values["binary"] = "test-mutagen"
    values["onboarding_completed"] = False
    settings.write_settings(path, values)
    monkeypatch.setattr(controller, "settings_path", lambda: path)
    cls = type("Harness", (controller.SessionActionsMixin,), {})
    window = cls()
    window.conf = settings.load_settings(path).values
    if onboarding_overlay:
        window.conf["onboarding_completed"] = True
    window.client = SimpleNamespace(binary="test-mutagen")
    window.snapshot = SimpleNamespace(binary="test-mutagen", sync=[session_row()], forward=[])
    window.demo = False
    return window, path


def test_settings_revision_and_parsed_values_come_from_one_read(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    settings.write_settings(path, settings.DEFAULT_SETTINGS)
    original = settings.read_private_bytes
    reads = []

    def read(target, **kwargs):
        reads.append(target)
        return original(target, **kwargs)

    monkeypatch.setattr(settings, "read_private_bytes", read)
    loaded, revision = settings.load_settings_with_revision(path)
    assert reads == [path]
    assert loaded.values == settings.load_settings(path).values
    assert revision == hashlib.sha256(path.read_bytes()).hexdigest()
    missing, missing_revision = settings.load_settings_with_revision(tmp_path / "missing.json")
    assert not missing.warnings and missing_revision is None
    path.write_text("{bad", encoding="utf-8")
    invalid, invalid_revision = settings.load_settings_with_revision(path)
    assert invalid.warnings and invalid_revision is not None


@pytest.mark.parametrize(
    "raw",
    [
        '{"theme":"system","theme":"dark"}',
        '{"session_prefs":{"id":{"note":"a","note":"b"}}}',
        '{"future":NaN}',
        '{"future":1e309}',
        '{"future":{"keep":"unrecognized"}}',
        '{"favorites":{"sync":[],"forward":[],"future":[]}}',
        '{"session_prefs":{"id":{"note":"keep","future":{"value":1}}}}',
    ],
)
def test_reviewed_settings_refuse_ambiguous_or_discarded_fields_without_rewriting(tmp_path, raw):
    path = tmp_path / "settings.json"
    path.write_text(raw, encoding="utf-8")
    before = path.read_bytes()
    # Ordinary loading retains its established normalization contract.
    assert not settings.load_settings(path).warnings
    reviewed, revision = settings.load_settings_with_revision(path)
    assert reviewed.warnings
    assert revision == hashlib.sha256(before).hexdigest()
    assert path.read_bytes() == before


def test_reviewed_memory_unknown_fields_cannot_be_silently_discarded(tmp_path, monkeypatch):
    window, path = harness(tmp_path, monkeypatch)
    before = path.read_bytes()
    window.conf["future"] = {"unrecognized": "keep"}
    with pytest.raises(settings.ConcurrentSettingsChange):
        window._capture_session_preferences_review("sync", window.snapshot.sync[0])
    assert path.read_bytes() == before
    assert window.conf["future"] == {"unrecognized": "keep"}


def test_reviewed_cas_rejects_external_change_at_existing_final_read(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    settings.write_settings(path, settings.DEFAULT_SETTINGS)
    loaded, revision = settings.load_settings_with_revision(path)
    desired = copy.deepcopy(loaded.values)
    desired["interval"] = 10
    external = copy.deepcopy(loaded.values)
    external["theme"] = "dark" if external["theme"] != "dark" else "light"
    external_bytes = json.dumps(external, indent=2, ensure_ascii=False).encode("utf-8")
    initial_read = settings.read_private_bytes
    reads = []

    def read(target, **kwargs):
        reads.append(target)
        if len(reads) == 2:
            path.write_bytes(external_bytes)
        return initial_read(target, **kwargs)

    monkeypatch.setattr(settings, "read_private_bytes", read)
    with pytest.raises(settings.ConcurrentSettingsChange):
        settings.write_settings_if_unchanged(path, desired, expected_sha256=revision)
    assert reads == [path, path]
    assert path.read_bytes() == external_bytes

    # The unreviewed settings path still has its original one read and behavior.
    reads.clear()
    settings.write_settings(path, desired)
    assert reads == [path]
    monkeypatch.setattr(settings, "read_private_bytes", initial_read)
    assert settings.load_settings(path).values == desired


def test_exact_startup_overlay_is_accepted_and_unrelated_state_preserved(tmp_path, monkeypatch):
    window, path = harness(tmp_path, monkeypatch, onboarding_overlay=True)
    values = copy.deepcopy(window.conf)
    review = window._capture_session_preferences_review("sync", window.snapshot.sync[0])
    preferences = {
        "note": "draft",
        "notifications": False,
        "configuration_proposal": {},
        "forward_configuration_proposal": {},
    }
    window._save_session_preferences_review(review, preferences)
    values["session_prefs"]["sync-review"] = preferences
    assert window.conf == values
    assert settings.load_settings(path).values == values
    assert values["onboarding_completed"] is True


def test_memory_path_session_and_external_unrelated_changes_are_refused(tmp_path, monkeypatch):
    window, path = harness(tmp_path, monkeypatch)
    row = window.snapshot.sync[0]
    preferences = {
        "note": "draft",
        "notifications": True,
        "configuration_proposal": {},
        "forward_configuration_proposal": {},
    }
    original = path.read_bytes()
    review = window._capture_session_preferences_review("sync", row)
    window.conf["theme"] = "dark" if window.conf["theme"] != "dark" else "light"
    with pytest.raises(settings.ConcurrentSettingsChange):
        window._save_session_preferences_review(review, preferences)
    assert path.read_bytes() == original
    with pytest.raises(settings.ConcurrentSettingsChange):
        window._capture_session_preferences_review("sync", row)
    window.conf = settings.load_settings(path).values

    review = window._capture_session_preferences_review("sync", row)
    other_path = tmp_path / "other.json"
    monkeypatch.setattr(controller, "settings_path", lambda: other_path)
    with pytest.raises(settings.ConcurrentSettingsChange):
        window._save_session_preferences_review(review, preferences)
    assert not other_path.exists()
    monkeypatch.setattr(controller, "settings_path", lambda: path)

    review = window._capture_session_preferences_review("sync", row)
    window.snapshot.sync = [{**row, "alpha": {"protocol": 0, "path": "/different"}}]
    with pytest.raises(settings.ConcurrentSettingsChange):
        window._save_session_preferences_review(review, preferences)
    assert path.read_bytes() == original
    window.snapshot.sync = [row]

    review = window._capture_session_preferences_review("sync", row)
    external = settings.load_settings(path).values
    external["theme"] = "dark" if external["theme"] != "dark" else "light"
    settings.write_settings(path, external)
    external_bytes = path.read_bytes()
    with pytest.raises(settings.ConcurrentSettingsChange):
        window._save_session_preferences_review(review, preferences)
    assert path.read_bytes() == external_bytes
    assert "sync-review" not in window.conf["session_prefs"]


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(QTimer, "singleShot", lambda *_args: None)
    application = QApplication.instance() or QApplication([])
    instance = app_module.MainWindow(demo=True)
    yield instance
    instance.timer.stop()
    instance.metric_timer.stop()
    instance.tail_timer.stop()
    instance._allow_exit = True
    instance.close()
    instance.history.close()
    assert application is not None


@pytest.mark.parametrize("failure", ["external", "final_read_drift", "write_error", None])
def test_modal_save_keeps_draft_until_actual_cas_write(window, tmp_path, monkeypatch, failure):
    path = tmp_path / "settings.json"
    row = session_row()
    window.snapshot.sync = [row]
    original_conf = copy.deepcopy(window.conf)
    original_bytes = path.read_bytes() if path.exists() else None
    messages = []
    calls = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: messages.append(args[-1]))
    original_write = controller.write_settings_if_unchanged

    def write(*args, **kwargs):
        calls.append(args[0])
        if failure == "write_error":
            raise OSError("synthetic write failure")
        return original_write(*args, **kwargs)

    monkeypatch.setattr(controller, "write_settings_if_unchanged", write)
    expected_external = None

    def modal(dialog):
        nonlocal expected_external
        note = next(edit for edit in dialog.findChildren(QLineEdit) if edit.maxLength() == 180)
        note.setText("keep this editable draft")
        if failure in ("external", "final_read_drift"):
            external = settings.load_settings(path).values
            external["theme"] = "dark" if external["theme"] != "dark" else "light"
            if failure == "external":
                settings.write_settings(path, external)
                expected_external = path.read_bytes()
            else:
                expected_external = json.dumps(
                    external, indent=2, ensure_ascii=False
                ).encode("utf-8")
                original_read = settings.read_private_bytes
                read_count = 0

                def read(target, **kwargs):
                    nonlocal read_count
                    read_count += 1
                    if read_count == 2:
                        path.write_bytes(expected_external)
                    return original_read(target, **kwargs)

                monkeypatch.setattr(settings, "read_private_bytes", read)
        controls = dialog.findChild(QDialogButtonBox)
        assert controls is not None
        controls.button(QDialogButtonBox.StandardButton.Save).click()
        assert calls == [path]
        if failure:
            assert dialog.result() != QDialog.DialogCode.Accepted
            assert note.text() == "keep this editable draft"
            assert messages
            assert window.conf == original_conf
            dialog.reject()
        else:
            assert dialog.result() == QDialog.DialogCode.Accepted
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", modal)
    window.open_session_preferences("sync", session=row)
    if failure in ("external", "final_read_drift"):
        assert path.read_bytes() == expected_external
    elif failure == "write_error":
        assert (path.read_bytes() if path.exists() else None) == original_bytes
    else:
        assert settings.load_settings(path).values["session_prefs"]["sync-review"]["note"] == "keep this editable draft"
