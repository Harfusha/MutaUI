"""Session JSON export uses the shared atomic writer and history boundary."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.ui import text_export
from mutaui.ui.controllers import session_actions_controller as controller


class _Host(controller.SessionActionsMixin):
    def __init__(self, history: Path):
        self.history = SimpleNamespace(path=history)
        self.session = {
            "identifier": "synthetic-sync",
            "name": "Příliš žluťoučký kůň",
            "alpha": {"path": "synthetic-source"},
            "beta": {"path": "synthetic-destination"},
        }
        self.logs = []
        self.errors = []

    def selected_session(self, kind):
        assert kind in ("sync", "forward")
        return self.session

    def add_log(self, message):
        self.logs.append(message)

    def report_error(self, message):
        self.errors.append(message)


def _dialog(monkeypatch, target, *, on_open=lambda: None):
    def save(*args):
        on_open()
        assert "JSON" in args[3]
        return str(target), "JSON (*.json)"

    monkeypatch.setattr(controller, "QFileDialog", SimpleNamespace(getSaveFileName=save))
    monkeypatch.setattr(controller, "active_language", lambda: "en")
    monkeypatch.setattr(controller, "translate_text", lambda text, _language: text)


def test_session_json_success_preserves_utf8_and_prior_file_replacement(tmp_path, monkeypatch):
    history = tmp_path / "synthetic-history.sqlite"
    history.write_bytes(b"fixture database")
    target = tmp_path / "session.json"
    target.write_bytes(b"previous")
    host = _Host(history)
    expected = json.dumps(host.session, indent=2, ensure_ascii=False).encode("utf-8")
    _dialog(monkeypatch, target)

    host.export_session_json("sync")

    assert target.read_bytes() == expected
    assert history.read_bytes() == b"fixture database"
    assert host.logs == ["Session JSON export complete"]
    assert not host.errors


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"])
def test_session_json_cannot_overwrite_history_or_sidecar(tmp_path, monkeypatch, suffix):
    history = tmp_path / "synthetic-history.sqlite"
    history.write_bytes(b"fixture database")
    protected = Path(f"{history}{suffix}")
    protected.write_bytes(b"keep")
    host = _Host(history)
    _dialog(monkeypatch, protected)

    host.export_session_json("sync")

    assert protected.read_bytes() == b"keep"
    assert not host.logs
    assert len(host.errors) == 1
    assert "history database" in host.errors[0]


@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_session_json_cannot_overwrite_history_alias(tmp_path, monkeypatch, link):
    history = tmp_path / "synthetic-history.sqlite"
    history.write_bytes(b"keep")
    alias = tmp_path / "session.json"
    try:
        if link == "symlink":
            alias.symlink_to(history)
        else:
            os.link(history, alias)
    except OSError:
        pytest.skip("Filesystem does not provide the requested link")
    host = _Host(history)
    _dialog(monkeypatch, alias)

    host.export_session_json("forward")

    assert history.read_bytes() == b"keep"
    assert not host.logs
    assert len(host.errors) == 1


def test_nested_dialog_snapshot_refresh_does_not_change_exported_session(tmp_path, monkeypatch):
    history = tmp_path / "synthetic-history.sqlite"
    target = tmp_path / "session.json"
    host = _Host(history)
    original = json.dumps(host.session, indent=2, ensure_ascii=False).encode("utf-8")

    def refresh():
        host.session["alpha"]["path"] = "changed"
        host.session["identifier"] = "different-session"
        host.session = {"identifier": "unrelated"}

    _dialog(monkeypatch, target, on_open=refresh)
    host.export_session_json("sync")

    assert target.read_bytes() == original
    assert host.logs == ["Session JSON export complete"]
    assert not host.errors


@pytest.mark.parametrize("change", ["history", "history-path", "shutdown"])
def test_session_json_refuses_retired_export_owner(tmp_path, monkeypatch, change):
    history = tmp_path / "synthetic-history.sqlite"
    target = tmp_path / "session.json"
    target.write_bytes(b"previous")
    host = _Host(history)

    def retire():
        if change == "history":
            host.history = SimpleNamespace(path=tmp_path / "new.sqlite")
        elif change == "history-path":
            host.history.path = tmp_path / "new.sqlite"
        else:
            host._shutdown_pending = True

    _dialog(monkeypatch, target, on_open=retire)
    host.export_session_json("forward")

    assert target.read_bytes() == b"previous"
    assert not host.logs
    assert len(host.errors) == (0 if change == "shutdown" else 1)


@pytest.mark.parametrize("failure", ["short", "commit"])
def test_session_json_failed_atomic_save_keeps_old_target(tmp_path, monkeypatch, failure):
    history = tmp_path / "synthetic-history.sqlite"
    target = tmp_path / "session.json"
    target.write_bytes(b"previous")
    host = _Host(history)
    calls = []

    class Save:
        def __init__(self, path):
            assert path == str(target.resolve())

        def setDirectWriteFallback(self, enabled):
            assert enabled is False

        def open(self, _mode):
            return True

        def write(self, payload):
            return len(payload) - 1 if failure == "short" else len(payload)

        def commit(self):
            calls.append("commit")
            return False

        def errorString(self):
            return "synthetic failure"

        def cancelWriting(self):
            calls.append("cancel")

    monkeypatch.setattr(text_export, "QSaveFile", Save)
    _dialog(monkeypatch, target)
    host.export_session_json("sync")

    assert target.read_bytes() == b"previous"
    assert calls == (["cancel"] if failure == "short" else ["commit", "cancel"])
    assert not host.logs
    assert host.errors == ["synthetic failure"]


def test_cancel_or_missing_session_never_writes(tmp_path, monkeypatch):
    history = tmp_path / "synthetic-history.sqlite"
    host = _Host(history)
    attempts = []
    _dialog(monkeypatch, "", on_open=lambda: attempts.append(True))
    host.export_session_json("sync")
    host.session = None
    host.export_session_json("sync")
    assert attempts == [True]
    assert not host.logs and not host.errors
    assert not list(tmp_path.iterdir())


def test_unserializable_snapshot_reports_failure_before_dialog(tmp_path, monkeypatch):
    host = _Host(tmp_path / "synthetic-history.sqlite")
    host.session["unsupported"] = object()
    attempts = []
    _dialog(monkeypatch, tmp_path / "session.json", on_open=lambda: attempts.append(True))
    host.export_session_json("sync")
    assert not attempts
    assert not host.logs
    assert len(host.errors) == 1
    assert not list(tmp_path.iterdir())
