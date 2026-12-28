"""History protection and atomic text-export regression controls."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from mutaui.services.monitoring import check_history_export_destination
from mutaui.ui import text_export


@pytest.fixture(autouse=True)
def synthetic_settings(tmp_path, monkeypatch):
    settings = tmp_path / "managed" / "settings.json"
    settings.parent.mkdir()
    monkeypatch.setattr(text_export, "settings_path", lambda: settings)
    monkeypatch.setattr(text_export, "active_language", lambda: "en")
    return settings


def test_native_text_export_replaces_complete_utf8_but_never_history(tmp_path):
    history = tmp_path / "synthetic-history.sqlite"
    history.write_bytes(b"synthetic database")
    target = tmp_path / "export.txt"
    target.write_bytes(b"old")
    original = "Příliš žluťoučký kůň\n原文\n"
    text_export.write_text_export(target, original, history_path=history)
    assert target.read_bytes() == original.encode("utf-8")
    with pytest.raises(ValueError, match="history database"):
        text_export.write_text_export(history, "forbidden", history_path=history)
    assert history.read_bytes() == b"synthetic database"


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"])
def test_exports_refuse_history_sidecars_and_hardlink_aliases(tmp_path, suffix):
    history = tmp_path / "synthetic-history.sqlite"
    history.write_bytes(b"database")
    protected = Path(f"{history}{suffix}")
    protected.write_bytes(b"unchanged")
    with pytest.raises(ValueError, match="history database"):
        check_history_export_destination(history, protected)
    alias = tmp_path / "alias.txt"
    try:
        os.link(protected, alias)
    except OSError:
        pytest.skip("Filesystem does not provide hardlinks")
    with pytest.raises(ValueError, match="history database"):
        text_export.write_text_export(alias, "forbidden", history_path=history)
    assert protected.read_bytes() == b"unchanged"


class _FakeSave:
    mode = ""
    created = []
    rebind = None

    def __init__(self, path):
        self.target = Path(path)
        self.payload = b""
        self.fallback = True
        self.cancelled = False
        self.commits = 0
        self.__class__.created.append(self)

    def setDirectWriteFallback(self, enabled):
        self.fallback = enabled

    def open(self, _mode):
        assert self.fallback is False
        return self.mode != "open"

    def errorString(self):
        return "synthetic failure"

    def write(self, payload):
        self.payload = bytes(payload)
        if self.rebind is not None:
            self.rebind(self.target)
        if self.mode == "raise":
            raise OSError("synthetic write failure")
        return len(payload) - 1 if self.mode == "short" else len(payload)

    def commit(self):
        self.commits += 1
        return False

    def cancelWriting(self):
        self.cancelled = True


@pytest.mark.parametrize("mode", ["open", "short", "raise", "commit"])
def test_text_export_failure_keeps_previous_file(tmp_path, monkeypatch, mode):
    history = tmp_path / "synthetic-history.sqlite"
    history.write_bytes(b"database")
    target = tmp_path / "export.txt"
    target.write_bytes(b"previous")
    _FakeSave.mode = mode
    _FakeSave.created = []
    _FakeSave.rebind = None
    monkeypatch.setattr(text_export, "QSaveFile", _FakeSave)
    with pytest.raises(OSError):
        text_export.write_text_export(target, "new", history_path=history)
    assert target.read_bytes() == b"previous"
    assert history.read_bytes() == b"database"
    output = _FakeSave.created[-1]
    assert output.fallback is False
    assert output.commits == (1 if mode == "commit" else 0)
    assert output.cancelled is (mode != "open")


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
def test_text_export_refuses_observed_rebinding_before_commit(tmp_path, monkeypatch, kind):
    history = tmp_path / "synthetic-history.sqlite"
    history.write_bytes(b"database")
    target = tmp_path / "export.txt"
    test_link = tmp_path / "capability-check"
    try:
        if kind == "symlink":
            test_link.symlink_to(history)
        else:
            os.link(history, test_link)
    except OSError:
        pytest.skip("Filesystem does not provide the requested link")
    test_link.unlink()

    def rebind(selected):
        if kind == "symlink":
            selected.symlink_to(history)
        else:
            os.link(history, selected)

    _FakeSave.mode = "commit"
    _FakeSave.created = []
    _FakeSave.rebind = staticmethod(rebind)
    monkeypatch.setattr(text_export, "QSaveFile", _FakeSave)
    try:
        with pytest.raises(ValueError):
            text_export.write_text_export(target, "new", history_path=history)
        assert _FakeSave.created[-1].commits == 0
        assert _FakeSave.created[-1].cancelled
        assert history.read_bytes() == b"database"
    finally:
        _FakeSave.rebind = None


_MANAGED_NAMES = (
    "settings.json", "connection-profiles.json", "ignore-presets.json",
    "mutagen-projects.json", "session-provenance.json",
    "mutagen-project-actions.jsonl", "session-replacement-audit.jsonl",
)


@pytest.mark.parametrize("name", _MANAGED_NAMES)
@pytest.mark.parametrize("exists", [False, True])
def test_text_export_protects_managed_names_before_qsavefile(
    synthetic_settings, monkeypatch, tmp_path, name, exists,
):
    target = synthetic_settings.with_name(name)
    if exists:
        target.write_bytes(b"synthetic managed state")
    _FakeSave.created = []
    monkeypatch.setattr(text_export, "QSaveFile", _FakeSave)
    with pytest.raises(ValueError, match="managed data"):
        text_export.write_text_export(target, "forbidden", history_path=tmp_path / "custom.sqlite")
    assert _FakeSave.created == []
    assert target.exists() is exists
    if exists:
        assert target.read_bytes() == b"synthetic managed state"


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"])
@pytest.mark.parametrize("active", ["custom", "memory"])
def test_text_export_protects_default_history_even_when_inactive(
    synthetic_settings, tmp_path, monkeypatch, suffix, active,
):
    target = Path(str(synthetic_settings.with_name("metrics.sqlite3")) + suffix)
    target.write_bytes(b"synthetic default history")
    source = ":memory:" if active == "memory" else tmp_path / "custom.sqlite"
    _FakeSave.created = []
    monkeypatch.setattr(text_export, "QSaveFile", _FakeSave)
    with pytest.raises(ValueError, match="history database"):
        text_export.write_text_export(target, "forbidden", history_path=source)
    assert _FakeSave.created == []
    assert target.read_bytes() == b"synthetic default history"


def test_text_export_protects_canonical_directory_and_hardlink_alias(
    synthetic_settings, tmp_path, monkeypatch,
):
    protected = synthetic_settings.with_name("connection-profiles.json")
    protected.write_bytes(b"synthetic profiles")
    alias = tmp_path / "via-alias"
    link = tmp_path / "ordinary.txt"
    try:
        alias.symlink_to(protected.parent, target_is_directory=True)
        os.link(protected, link)
    except OSError:
        pytest.skip("Filesystem does not provide the requested links")
    _FakeSave.created = []
    monkeypatch.setattr(text_export, "QSaveFile", _FakeSave)
    for target in (alias / protected.name, link):
        with pytest.raises(ValueError, match="managed data"):
            text_export.write_text_export(target, "forbidden", history_path=":memory:")
    assert _FakeSave.created == []
    assert protected.read_bytes() == b"synthetic profiles"


@pytest.mark.parametrize("kind", ["target_alias", "managed_alias"])
def test_text_export_refuses_managed_identity_appearing_during_write(
    synthetic_settings, tmp_path, monkeypatch, kind,
):
    protected = synthetic_settings.with_name("session-provenance.json")
    target = tmp_path / "ordinary.json"
    initial = protected if kind == "target_alias" else target
    initial.write_bytes(b"synthetic state")
    capability = tmp_path / "capability-check"
    try:
        os.link(initial, capability)
    except OSError:
        pytest.skip("Filesystem does not provide hardlinks")
    capability.unlink()

    def rebind(selected):
        if kind == "target_alias":
            os.link(protected, selected)
        else:
            os.link(selected, protected)

    _FakeSave.mode = "commit"
    _FakeSave.created = []
    _FakeSave.rebind = staticmethod(rebind)
    monkeypatch.setattr(text_export, "QSaveFile", _FakeSave)
    try:
        with pytest.raises(ValueError, match="managed data"):
            text_export.write_text_export(target, "forbidden", history_path=":memory:")
        assert _FakeSave.created[-1].commits == 0
        assert _FakeSave.created[-1].cancelled
        assert protected.read_bytes() == b"synthetic state"
        assert target.read_bytes() == b"synthetic state"
    finally:
        _FakeSave.rebind = None


def test_text_export_allows_unrelated_same_name_and_localizes_protected_error(
    synthetic_settings, tmp_path, monkeypatch,
):
    ordinary = tmp_path / synthetic_settings.name
    text_export.write_text_export(ordinary, "obyčejný export", history_path=":memory:")
    assert ordinary.read_bytes() == "obyčejný export".encode("utf-8")
    monkeypatch.setattr(text_export, "active_language", lambda: "cs")
    with pytest.raises(ValueError, match="Vyberte jiný soubor"):
        text_export.write_text_export(synthetic_settings, "forbidden", history_path=":memory:")
    assert not synthetic_settings.exists()
