"""Synthetic manual recovery metadata; never enumerate actual system temp roots."""

import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.services import conflict_resolver as resolver


def _entry(root: Path, name: str, payload: bytes | None) -> Path:
    directory = root / ("mutaui-conflict-" + name)
    directory.mkdir()
    if payload is not None:
        (directory / "manifest.json").write_bytes(payload)
    return directory


def _data(session: str = "sync-synthetic") -> bytes:
    return json.dumps({
        "session_identifier": session, "relative_path": "synthetic.txt", "winner": "alpha",
    }).encode()


def _inspect(root: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(resolver, "_temporary_recovery_roots", lambda: (root, root))
    scan = resolver.scan_pending_manual_recovery()
    return {item.directory.name: item for item in scan.directories}


def _incomplete(item) -> None:
    assert item.session_identifier is None
    assert item.relative_path is None
    assert item.winner is None


def test_recovery_manifest_retains_valid_and_incomplete_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    payload = _data()
    for name, value in (
        ("valid", payload), ("exact-cap", payload + b" " * (4096 - len(payload))),
        ("too-large", payload + b" " * (4097 - len(payload))), ("missing", None),
        ("bad-json", b"{"), ("bad-utf8", b"\xff"), ("bom", b"\xef\xbb\xbf" + payload),
        ("wrong-fields", b'{"session_identifier":false,"relative_path":3,"winner":"other"}'),
    ):
        _entry(tmp_path, name, value)
    (tmp_path / "mutaui-conflict-file").write_bytes(b"not a directory")
    (tmp_path / "unrelated").mkdir()
    result = _inspect(tmp_path, monkeypatch)
    assert len(result) == 8
    for name in ("valid", "exact-cap"):
        current = result["mutaui-conflict-" + name]
        assert current.session_identifier == "sync-synthetic"
        assert current.relative_path == "synthetic.txt"
        assert current.winner == "alpha"
    for name in ("too-large", "missing", "bad-json", "bad-utf8", "bom", "wrong-fields"):
        _incomplete(result["mutaui-conflict-" + name])


@pytest.mark.parametrize("change", ["growth", "leaf-replacement", "directory-replacement"])
def test_observed_manifest_change_never_supplies_recovery_details(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str,
):
    directory = _entry(tmp_path, "changing", _data("original"))
    manifest = directory / "manifest.json"
    original_inode = manifest.lstat().st_ino
    _entry(tmp_path, "stable", _data())
    substitute = tmp_path / "substitute"
    substitute.write_bytes(_data("foreign"))
    original_read_text = Path.read_text
    original_fdopen = os.fdopen
    original_read_private_bytes = resolver.read_private_bytes
    changed = False

    def mutate():
        nonlocal changed
        if changed:
            return
        changed = True
        if change == "growth":
            with manifest.open("ab") as stream:
                stream.write(b" " * 8192)
        elif change == "leaf-replacement":
            substitute.replace(manifest)
        else:
            directory.rename(tmp_path / "retired")
            directory.mkdir()
            substitute.replace(manifest)

    def intercept_text(path, *args, **kwargs):
        if path == manifest:
            mutate()
        return original_read_text(path, *args, **kwargs)

    def intercept_descriptor(descriptor, *args, **kwargs):
        if os.fstat(descriptor).st_ino == original_inode:
            mutate()
        return original_fdopen(descriptor, *args, **kwargs)

    if change == "directory-replacement":
        def intercept_private_read(path, *args, **kwargs):
            if path == manifest:
                mutate()
            return original_read_private_bytes(path, *args, **kwargs)

        monkeypatch.setattr(resolver, "read_private_bytes", intercept_private_read)
    else:
        monkeypatch.setattr(Path, "read_text", intercept_text)
        monkeypatch.setattr(os, "fdopen", intercept_descriptor)
    result = _inspect(tmp_path, monkeypatch)
    assert changed
    assert result["mutaui-conflict-stable"].session_identifier == "sync-synthetic"
    if change == "directory-replacement":
        assert "mutaui-conflict-changing" not in result, sorted(path.name for path in tmp_path.iterdir())
    else:
        _incomplete(result["mutaui-conflict-changing"])


def test_fifo_and_symlink_manifests_are_incomplete_and_directory_alias_is_omitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    external = tmp_path / "unrelated"
    external.mkdir()
    foreign_manifest = external / "manifest.json"
    foreign_manifest.write_bytes(_data("foreign"))
    leaf = _entry(tmp_path, "alias", None)
    fifo = _entry(tmp_path, "fifo", None)
    if not hasattr(os, "mkfifo"):
        pytest.skip("FIFO unsupported")
    try:
        (leaf / "manifest.json").symlink_to(foreign_manifest)
        (tmp_path / "mutaui-conflict-directory-alias").symlink_to(external, target_is_directory=True)
        os.mkfifo(fifo / "manifest.json")
    except (OSError, NotImplementedError):
        pytest.skip("synthetic filesystem aliases unavailable")
    result = _inspect(tmp_path, monkeypatch)
    assert set(result) == {"mutaui-conflict-alias", "mutaui-conflict-fifo"}
    for item in result.values():
        _incomplete(item)


def test_observed_directory_reparse_is_not_a_recovery_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    reparse = _entry(tmp_path, "reparse", _data("foreign"))
    _entry(tmp_path, "stable", _data())
    original_lstat = Path.lstat

    def simulated_reparse(path, *args, **kwargs):
        info = original_lstat(path, *args, **kwargs)
        if path == reparse:
            return SimpleNamespace(
                st_mode=stat.S_IFDIR, st_dev=info.st_dev, st_ino=info.st_ino,
                st_file_attributes=getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400),
            )
        return info

    monkeypatch.setattr(Path, "lstat", simulated_reparse)
    result = _inspect(tmp_path, monkeypatch)
    assert set(result) == {"mutaui-conflict-stable"}


def test_scan_retains_partial_rows_and_other_root_after_iteration_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    candidate = _entry(first, "one", _data("one"))
    _entry(second, "two", _data("two"))
    missing = tmp_path / "optional-missing"
    original_iterdir = Path.iterdir

    def fail_after_one(path):
        if path == first:
            yield candidate
            raise PermissionError("synthetic interrupted root iteration")
        yield from original_iterdir(path)

    monkeypatch.setattr(Path, "iterdir", fail_after_one)
    monkeypatch.setattr(resolver, "_temporary_recovery_roots", lambda: (first, missing, second))
    scan = resolver.scan_pending_manual_recovery()
    assert scan.incomplete
    assert {item.session_identifier for item in scan.directories} == {"one", "two"}


def test_missing_optional_root_is_not_scan_failure_but_unreadable_root_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    missing = tmp_path / "optional-missing"
    inaccessible, good = tmp_path / "inaccessible", tmp_path / "good"
    inaccessible.mkdir()
    good.mkdir()
    _entry(good, "stable", _data())
    original_lstat = Path.lstat

    def denied(path, *args, **kwargs):
        if path == inaccessible:
            raise PermissionError("synthetic unreadable root")
        return original_lstat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", denied)
    monkeypatch.setattr(resolver, "_temporary_recovery_roots", lambda: (missing, good))
    scan = resolver.scan_pending_manual_recovery()
    assert not scan.incomplete
    assert len(scan.directories) == 1
    monkeypatch.setattr(resolver, "_temporary_recovery_roots", lambda: (missing, inaccessible, good))
    scan = resolver.scan_pending_manual_recovery()
    assert scan.incomplete
    assert len(scan.directories) == 1


def test_observed_entry_directory_replacement_reports_partial_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    folder = _entry(tmp_path, "changing", _data())
    _entry(tmp_path, "stable", _data("stable"))
    original_read = resolver.read_private_bytes

    def replace_parent(path, *, limit):
        result = original_read(path, limit=limit)
        if path.parent == folder:
            folder.rename(tmp_path / "retired-folder")
            folder.mkdir()
            (folder / "manifest.json").write_bytes(_data("foreign"))
        return result

    monkeypatch.setattr(resolver, "read_private_bytes", replace_parent)
    monkeypatch.setattr(resolver, "_temporary_recovery_roots", lambda: (tmp_path,))
    scan = resolver.scan_pending_manual_recovery()
    assert scan.incomplete
    assert [item.session_identifier for item in scan.directories] == ["stable"]
