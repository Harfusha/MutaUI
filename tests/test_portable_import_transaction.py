"""Per-file atomic import and concurrent writer regressions."""

import pytest

from mutaui.adapters.private_files import read_private_bytes
from mutaui.services import portable_import
from mutaui.services.portable_import import (
    PortableImportError,
    staged_portable_import,
)


def _profile(tmp_path):
    settings = tmp_path / "settings.json"
    before = {
        "settings.json": b'{"theme":"dark"}',
        "connection-profiles.json": b'{"profiles":[]}',
        "ignore-presets.json": b'{"presets":[]}',
    }
    for name, data in before.items():
        (tmp_path / name).write_bytes(data)
    return settings, before


def test_staging_keeps_live_files_unchanged_until_commit(tmp_path):
    settings, before = _profile(tmp_path)
    with staged_portable_import(settings) as stage:
        for name, old in before.items():
            assert (stage / name).read_bytes() == old
            (stage / name).write_bytes(old + b"\n")
        assert {name: (tmp_path / name).read_bytes() for name in before} == before
    for name, old in before.items():
        assert (tmp_path / name).read_bytes() == old + b"\n"
    assert not list(tmp_path.glob("*.bak"))
    assert not stage.exists()


def test_staging_failure_never_changes_live_profile_or_recovery_sidecar(tmp_path):
    settings, before = _profile(tmp_path)
    with (
        pytest.raises(ValueError, match="invalid staged"),
        staged_portable_import(settings) as stage,
    ):
        (stage / "settings.json").write_bytes(b"new")
        (stage / "settings.json.last-valid.bak").write_bytes(b"new")
        raise ValueError("invalid staged setting")
    assert {name: (tmp_path / name).read_bytes() for name in before} == before


@pytest.mark.parametrize("fail_at", [1, 2, 3, 4])
@pytest.mark.parametrize("failure", [OSError, SystemExit])
def test_interrupted_import_preserves_completed_files_only(tmp_path, monkeypatch, fail_at, failure):
    settings, before = _profile(tmp_path)
    names = [
        "connection-profiles.json",
        "ignore-presets.json",
        "mutagen-projects.json",
        settings.name,
    ]
    real_write = portable_import.atomic_private_write
    writes = []

    def interrupted(path, data):
        writes.append(path.name)
        if len(writes) == fail_at:
            raise failure("interrupted")
        real_write(path, data)

    monkeypatch.setattr(portable_import, "atomic_private_write", interrupted)
    expected = PortableImportError if failure is OSError else SystemExit
    with pytest.raises(expected) as caught, staged_portable_import(settings) as stage:
        for name in names:
            (stage / name).write_bytes(b"new")
    if failure is OSError:
        assert caught.value.partially_applied
    assert writes == names[:fail_at]
    for i, name in enumerate(names):
        assert read_private_bytes(tmp_path / name, limit=1024) == (
            b"new" if i < fail_at - 1 else before.get(name)
        )
    assert not stage.exists()
    assert not list(tmp_path.glob("*.bak"))


def test_external_edit_during_staging_is_never_rolled_back(tmp_path):
    settings, before = _profile(tmp_path)
    with (
        pytest.raises(PortableImportError, match="no files were changed"),
        staged_portable_import(settings) as stage,
    ):
        (stage / settings.name).write_bytes(b"imported")
        settings.write_bytes(b"concurrent")
    assert (tmp_path / "ignore-presets.json").read_bytes() == before["ignore-presets.json"]


def test_external_edit_before_next_replacement_is_preserved(tmp_path, monkeypatch):
    settings, _before = _profile(tmp_path)
    real_write = portable_import.atomic_private_write

    def concurrent_write(path, data):
        real_write(path, data)
        if path.name == "connection-profiles.json":
            settings.write_bytes(b"external settings")

    monkeypatch.setattr(portable_import, "atomic_private_write", concurrent_write)
    with (
        pytest.raises(PortableImportError, match="Local data changed") as caught,
        staged_portable_import(settings) as stage,
    ):
        (stage / "connection-profiles.json").write_bytes(b"imported profiles")
        (stage / settings.name).write_bytes(b"imported settings")
    assert caught.value.partially_applied
    assert settings.read_bytes() == b"external settings"
    assert (tmp_path / "connection-profiles.json").read_bytes() == b"imported profiles"


def test_no_change_import_creates_no_journal_or_backup(tmp_path):
    settings, _before = _profile(tmp_path)
    with staged_portable_import(settings):
        pass
    assert list(tmp_path.glob("*.pre-import.*.bak")) == []


def test_read_bound_rejects_a_file_that_grows_beyond_limit(tmp_path):
    path = tmp_path / "large"
    path.write_bytes(b"x" * 17)
    with pytest.raises(OSError, match="size limit"):
        read_private_bytes(path, limit=16)
    assert read_private_bytes(tmp_path / "missing", limit=16) is None


def test_import_refuses_a_staged_deletion(tmp_path):
    settings, before = _profile(tmp_path)
    with (
        pytest.raises(ValueError, match="cannot delete"),
        staged_portable_import(settings) as stage,
    ):
        (stage / settings.name).unlink()
    assert {name: (tmp_path / name).read_bytes() for name in before} == before
