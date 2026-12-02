"""Portable scope checks and filesystem races before any conflict file mutation."""

import errno
import stat
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.domain.models import Endpoint, SessionIdentity, SessionSnapshot
from mutaui.services import conflict_resolver as resolver


def _endpoint(path):
    return Endpoint("local", str(path), path=str(path))


def _session(identifier, alpha, beta):
    return SessionSnapshot(
        identity=SessionIdentity("sync", identifier, identifier),
        native_config={},
        alpha_or_source=alpha,
        beta_or_destination=beta,
        state="paused",
        conflicts=(),
        problems=(),
        counters={},
        measured_at=datetime.now(UTC),
    )


@pytest.fixture
def scope(tmp_path):
    alpha, beta, backup, other = (tmp_path / name for name in ("alpha", "beta", "backup", "other"))
    for path in (alpha, beta, backup, other):
        path.mkdir()
    first, second = alpha / "file", beta / "file"
    first.write_bytes(b"alpha")
    second.write_bytes(b"beta")
    return SimpleNamespace(
        alpha=alpha,
        beta=beta,
        first=first,
        second=second,
        backup=backup,
        other=other,
        sessions=[
            _session("selected", _endpoint(alpha), _endpoint(beta)),
            _session("other", _endpoint(other), _endpoint(other)),
        ],
    )


def _validate(scope, *, allow_missing_files=False):
    resolver.ensure_conflict_observer_isolation(
        scope.sessions,
        "selected",
        scope.first,
        scope.second,
        scope.backup,
        scope.alpha,
        scope.beta,
        allow_missing_files=allow_missing_files,
    )


def test_scope_refuses_a_backup_directory_replaced_by_a_file(scope):
    scope.backup.rmdir()
    scope.backup.write_bytes(b"preserve existing file")
    with pytest.raises(resolver.ConflictResolutionError, match="backup directory are unavailable"):
        _validate(scope)
    assert scope.backup.read_bytes() == b"preserve existing file"
    assert scope.first.read_bytes() == b"alpha"
    assert scope.second.read_bytes() == b"beta"


def test_scope_refuses_a_directory_at_a_conflict_name(scope):
    scope.first.unlink()
    scope.first.mkdir()
    marker = scope.first / "preserve"
    marker.write_bytes(b"new directory content")
    with pytest.raises(resolver.ConflictResolutionError, match="are unavailable"):
        _validate(scope)
    assert marker.read_bytes() == b"new directory content"
    assert scope.second.read_bytes() == b"beta"


@pytest.mark.parametrize("unknown", ["missing", "remote", "missing_path"])
def test_selected_session_must_have_two_known_local_endpoints(scope, unknown):
    endpoint = {
        "missing": None,
        "remote": Endpoint("ssh", "remote:/data", host="remote", path="/data"),
        "missing_path": Endpoint("local", "unresolved", path=None),
    }[unknown]
    scope.sessions[0] = replace(scope.sessions[0], beta_or_destination=endpoint)
    with pytest.raises(
        resolver.ConflictResolutionError, match="selected session has an unknown scope"
    ):
        _validate(scope)
    assert scope.first.read_bytes() == b"alpha"
    assert scope.second.read_bytes() == b"beta"


@pytest.mark.parametrize("selected", [False, True], ids=["observer", "selected"])
def test_scope_never_resolves_a_relative_session_endpoint_against_process_cwd(scope, selected):
    index = 0 if selected else 1
    scope.sessions[index] = replace(
        scope.sessions[index], alpha_or_source=_endpoint("relative-root")
    )
    expected = "selected session endpoint changed" if selected else "relative local root"
    with pytest.raises(resolver.ConflictResolutionError, match=expected):
        _validate(scope)


def test_scope_refuses_an_observer_root_that_disappears_after_resolution(scope, monkeypatch):
    resolve = Path.resolve
    removed = False

    def disappear(path, *args, **kwargs):
        nonlocal removed
        result = resolve(path, *args, **kwargs)
        if path == scope.other and not removed:
            scope.other.rmdir()
            removed = True
        return result

    monkeypatch.setattr(Path, "resolve", disappear)
    with pytest.raises(resolver.ConflictResolutionError, match="invalid local root"):
        _validate(scope)
    assert removed
    assert scope.first.read_bytes() == b"alpha"
    assert scope.second.read_bytes() == b"beta"


@pytest.mark.parametrize("allow_missing", [False, True])
def test_scope_handles_a_conflict_name_disappearing_between_resolution_and_lstat(
    scope, monkeypatch, allow_missing
):
    lstat = Path.lstat
    removed = False

    def disappear(path, *args, **kwargs):
        nonlocal removed
        if path == scope.first and not removed:
            scope.first.unlink()
            removed = True
        return lstat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", disappear)
    if allow_missing:
        # Missing names are permitted for a quarantined-file scope check only;
        # this check does not authorize installation or recovery itself.
        _validate(scope, allow_missing_files=True)
    else:
        with pytest.raises(resolver.ConflictResolutionError, match="are unavailable"):
            _validate(scope)
    assert removed
    assert not scope.first.exists()
    assert scope.second.read_bytes() == b"beta"


def test_scope_refuses_reparse_metadata_even_when_the_name_looks_regular(scope, monkeypatch):
    lstat = Path.lstat

    def metadata(path, *args, **kwargs):
        if path == scope.first:
            # This is the portable decision over reported metadata, not an
            # emulation or proof of Windows reparse-point handle semantics.
            return SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_file_attributes=0x400)
        return lstat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", metadata)
    with pytest.raises(resolver.ConflictResolutionError, match="are unavailable"):
        _validate(scope)


def test_scope_reports_filesystem_access_failure_without_treating_observer_as_disjoint(
    scope, monkeypatch
):
    resolve = Path.resolve

    def deny(path, *args, **kwargs):
        if path == scope.other:
            raise PermissionError(errno.EACCES, "controlled root denial")
        return resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", deny)
    with pytest.raises(
        resolver.ConflictResolutionError, match="isolation could not be verified"
    ) as error:
        _validate(scope)
    assert isinstance(error.value.__cause__, PermissionError)
    assert scope.first.read_bytes() == b"alpha"
    assert scope.second.read_bytes() == b"beta"


def test_scope_reports_invalid_endpoint_text_as_an_unverifiable_scope(scope):
    bad_endpoint = _endpoint(str(scope.other / "embedded\0nul"))
    scope.sessions[1] = replace(scope.sessions[1], alpha_or_source=bad_endpoint)
    with pytest.raises(resolver.ConflictResolutionError, match="isolation could not be verified"):
        _validate(scope)


def test_scope_accepts_disjoint_roots_when_commonpath_reports_different_volumes(scope, monkeypatch):
    commonpath = resolver.os.path.commonpath

    def incomparable(paths):
        if str(scope.other) in paths:
            raise ValueError("Paths are on different drives")
        return commonpath(paths)

    monkeypatch.setattr(
        resolver,
        "os",
        SimpleNamespace(
            path=SimpleNamespace(**{**vars(resolver.os.path), "commonpath": incomparable})
        ),
    )
    _validate(scope)
    assert scope.first.read_bytes() == b"alpha"
    assert scope.second.read_bytes() == b"beta"
