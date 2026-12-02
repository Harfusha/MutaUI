"""Candidate orchestration over explicit ports, without emulated WinAPI safety.

The real planner, pause guard, observer checks, backup writes and manifests run
against disposable local files. Native identity inspection, handle pinning,
source sharing and installation are injected ports. Successful delegation here
does not establish NTFS atomicity, ACL safety or Mutagen exclusivity.
"""

import errno
import hashlib
import json
import os
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from mutaui.services import conflict_resolver as resolver
from mutaui.services import manual_resolution_windows as candidate
from mutaui.services.action_planner import ActionPlanner
from mutaui.services.conflict_inspector import ConflictRecord
from mutaui.services.conflict_recovery_journal import RecoveryJournalError
from mutaui.services.conflict_session_guard import PausedConflictError


def _identities(path):
    return tuple(
        (info.st_dev, info.st_ino)
        for info in (part.stat() for part in (*reversed(path.parents), path))
    )


def _local_evidence(root, relative_path, *, capture=None):
    path = Path(root) / relative_path
    payload, info, parent = path.read_bytes(), path.stat(), path.parent.stat()
    if capture is not None:
        capture.append(payload)
    return resolver.FileEvidence(
        path=path,
        sha256=hashlib.sha256(payload).hexdigest(),
        size_bytes=len(payload),
        modified_ns=info.st_mtime_ns,
        mode=info.st_mode,
        device=info.st_dev,
        inode=info.st_ino,
        parent_device=parent.st_dev,
        parent_inode=parent.st_ino,
        parent_chain_identities=_identities(path.parent),
    )


@pytest.fixture
def operation(tmp_path, monkeypatch):
    alpha, beta, backup = (tmp_path / name for name in ("alpha", "beta", "backup"))
    for path in (alpha, beta, backup):
        path.mkdir()
    (alpha / "item.txt").write_bytes(b"alpha version")
    (beta / "item.txt").write_bytes(b"beta version")
    state = SimpleNamespace(
        alpha=alpha,
        beta=beta,
        backup=backup,
        journal=tmp_path / "journal",
        hooks={},
        reached=set(),
        events=[],
        opened_handles=[],
        closed_handles=[],
        descriptors={},
        held=False,
        held_at_install=False,
        native_calls=[],
        scope_checks=[],
        preparation=None,
        preparation_proposal_existed=None,
        fail_pin=None,
        fail_flush=None,
        fail_trust=None,
    )

    def checkpoint(name):
        hook = state.hooks.pop(name, None)
        if hook is not None:
            state.reached.add(name)
            hook()

    class Client:
        def __init__(self):
            self.row = {
                "identifier": "sync-exact",
                "paused": False,
                "alpha": {"protocol": 0, "path": str(alpha)},
                "beta": {"protocol": 0, "path": str(beta)},
                "conflicts": [{"root": "item.txt", "digest": "native-conflict"}],
            }
            self.observers = []
            self.actions = []

        def list_sessions_checked(self, area):
            assert area == "sync"
            return SimpleNamespace(incomplete=False, sessions=[dict(self.row), *self.observers])

        def session_preflight_fingerprint(self, rows):
            return repr(rows)

        def execute(self, area, action, identifier, **kwargs):
            assert kwargs["operator_consent"] is True
            assert kwargs["expected_preflight_fingerprint"] == state.expected_fingerprint
            self.actions.append((area, action, identifier))
            state.events.append(("pause", identifier))
            self.row["paused"] = True
            checkpoint("after_pause")

    state.client = Client()
    state.expected_fingerprint = state.client.session_preflight_fingerprint([state.client.row])
    monkeypatch.setattr(resolver, "_file_evidence", _local_evidence)
    monkeypatch.setattr(resolver, "_directory_identities", _identities)
    conflict = ConflictRecord(
        "sync-exact", "test", "item.txt", (), (), native_digest="native-conflict"
    )
    fingerprint = resolver.manual_resolution_fingerprint(
        conflict, alpha_root=str(alpha), beta_root=str(beta), native_digest=conflict.native_digest
    )

    def make_plan(winner):
        return resolver.prepare_manual_resolution(
            ActionPlanner(now=lambda: 1.0),
            conflict,
            alpha_root=str(alpha),
            beta_root=str(beta),
            winner=winner,
            backup_parent=backup,
            native_digest=conflict.native_digest,
            current_fingerprint=fingerprint,
            typed_confirmation="APPLY sync-exact",
        )

    state.make_plan = make_plan
    state.plan = make_plan("alpha")
    # Enable only the internal candidate under test. Production keeps its gate
    # false, and these injected ports supply no native safety evidence.
    monkeypatch.setattr(resolver, "MANUAL_RESOLUTION_ENABLED", True)
    monkeypatch.setattr(candidate, "sys", SimpleNamespace(platform="win32"))

    def pin(path, *, expected_identities, add_file):
        assert add_file is True
        if path == state.fail_pin:
            raise OSError(errno.EACCES, "controlled pin failure")
        identities = _identities(path)
        if identities != expected_identities:
            raise resolver.ConflictResolutionError("Directory identity changed at the pin boundary")
        token = object()
        state.opened_handles.append(token)
        return [token], identities

    def release(handles):
        state.closed_handles.extend(reversed(handles))

    @contextmanager
    def hold(source):
        if _local_evidence(source.path.parent, source.path.name) != source:
            raise RecoveryJournalError("Source evidence changed")
        state.held = True
        try:
            checkpoint("source_held")
            yield source.path.read_bytes()
        finally:
            state.held = False

    def make_directory(path):
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            return False
        return True

    @contextmanager
    def accepted_directory(_path):
        yield

    @contextmanager
    def accepted_file(path, *, is_file):
        assert is_file
        if path.name == state.fail_trust:
            raise RecoveryJournalError("controlled private-file verification failure")
        # An opaque descriptor token from the accepted native security port.
        yield b"private descriptor for " + path.name.encode()

    def open_file(path, *, write):
        assert write
        descriptor = os.open(
            path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600
        )
        state.descriptors[descriptor] = path
        state.events.append(("write", path.name))
        return descriptor

    def flush_file(descriptor):
        if state.descriptors[descriptor].name == state.fail_flush:
            raise OSError(errno.EIO, "controlled backup flush failure")
        os.fsync(descriptor)

    def flush_directory(path):
        if path.parent == backup and list(path.glob(".mutaui-*.tmp")):
            checkpoint("after_proposal")

    def prepare_record(root, record):
        state.preparation = dict(record)
        state.preparation_proposal_existed = Path(record["proposal"]).exists()
        root.mkdir(exist_ok=True)
        name = "0" * 32 + ".json"
        (root / name).write_bytes(json.dumps(record).encode("utf-8"))
        state.events.append(("preparation", name))
        checkpoint("after_prepare")
        return name

    def delegate_install(root, record, source, *, check_before_install, private_proposal_security):
        assert root == state.journal
        assert source is (state.plan.alpha if state.plan.winner == "alpha" else state.plan.beta)
        assert private_proposal_security == (
            b"private descriptor for " + Path(record["proposal"]).name.encode()
        )
        state.held_at_install = state.held
        state.native_calls.append(dict(record))
        state.events.append(("delegate_install", None))
        checkpoint("before_install")
        assert callable(check_before_install)
        check_before_install()
        checkpoint("after_install")
        return "f" * 32 + ".json"

    isolate = resolver.ensure_conflict_observer_isolation

    def check_scope(*args, **kwargs):
        state.scope_checks.append((args[4], kwargs["allow_missing_files"]))
        return isolate(*args, **kwargs)

    monkeypatch.setattr(resolver, "_open_windows_directory_chain", pin)
    monkeypatch.setattr(resolver, "_close_windows_directory_handles", release)
    monkeypatch.setattr(resolver, "ensure_conflict_observer_isolation", check_scope)
    monkeypatch.setattr(candidate, "_require_fixed_ntfs", lambda _path: None)
    monkeypatch.setattr(candidate, "hold_windows_conflict_source", hold)
    monkeypatch.setattr(candidate, "_create_private_journal_directory", make_directory)
    monkeypatch.setattr(candidate, "require_private_journal_directory", accepted_directory)
    monkeypatch.setattr(candidate, "_require_private_journal_object", accepted_file)
    monkeypatch.setattr(candidate, "_open_windows_record", open_file)
    monkeypatch.setattr(candidate, "_flush_windows_directory", flush_directory)
    monkeypatch.setattr(candidate, "create_windows_recovery_record", prepare_record)
    monkeypatch.setattr(candidate, "install_windows_conflict", delegate_install)
    monkeypatch.setattr(candidate, "os", SimpleNamespace(**{**vars(os), "fsync": flush_file}))
    yield state
    assert state.held is False
    assert state.closed_handles == list(reversed(state.opened_handles))
    for descriptor in state.descriptors:
        with pytest.raises(OSError) as error:
            os.fstat(descriptor)
        assert error.value.errno == errno.EBADF


def _install(operation, **overrides):
    arguments = {
        "consent": True,
        "typed_confirmation": operation.plan.typed_confirmation,
        "expected_session_fingerprint": operation.expected_fingerprint,
    }
    arguments.update(overrides)
    return candidate.install_paused_windows_plan(
        operation.plan, operation.client, operation.journal, **arguments
    )


def _causes(error):
    messages = []
    while error is not None:
        messages.append(str(error))
        error = error.__cause__
    return "\n".join(messages)


@pytest.mark.parametrize("winner", ["alpha", "beta"])
def test_candidate_publishes_backups_and_preparation_before_delegating_exact_install(
    operation, winner
):
    operation.plan = operation.make_plan(winner)
    result = _install(operation)
    assert operation.client.actions == [("sync", "pause", "sync-exact")]
    assert operation.client.row["paused"] is True
    assert (result.backup_directory / "alpha.backup").read_bytes() == b"alpha version"
    assert (result.backup_directory / "beta.backup").read_bytes() == b"beta version"
    manifest = json.loads((result.backup_directory / "manifest.json").read_bytes())
    assert manifest["session_identifier"] == "sync-exact"
    assert manifest["native_digest"] == "native-conflict"
    assert (
        operation.preparation["proposal_device"] == operation.preparation["proposal_inode"] == "0"
    )
    assert operation.preparation_proposal_existed is False
    assert len(operation.native_calls) == 1
    installed = operation.native_calls[0]
    proposed = Path(installed["proposal"])
    info = proposed.stat()
    assert (installed["proposal_device"], installed["proposal_inode"]) == (
        str(info.st_dev),
        str(info.st_ino),
    )
    assert proposed.read_bytes() == (b"alpha version" if winner == "alpha" else b"beta version")
    assert manifest["target"] == str(
        operation.beta / "item.txt" if winner == "alpha" else operation.alpha / "item.txt"
    )
    assert result.quarantine == Path(manifest["quarantine"])
    assert result.journal_name == "f" * 32 + ".json"
    steps = [event for event, _value in operation.events]
    assert (
        steps.index("pause")
        < steps.index("write")
        < steps.index("preparation")
        < steps.index("delegate_install")
    )
    assert operation.held_at_install is True
    for location in (operation.backup, operation.journal.parent):
        assert (location, False) in operation.scope_checks
        assert (location, True) in operation.scope_checks
    # The install port is deliberately not a Windows rename emulator.
    assert (operation.alpha / "item.txt").read_bytes() == b"alpha version"
    assert (operation.beta / "item.txt").read_bytes() == b"beta version"


@pytest.mark.parametrize(
    "invalid",
    ["no_consent", "truthy_consent", "unconsented_plan", "wrong_target", "relative_journal"],
)
def test_candidate_rejects_inexact_authority_before_pause_or_backup(operation, invalid):
    arguments = {}
    if invalid in {"no_consent", "truthy_consent"}:
        arguments["consent"] = False if invalid == "no_consent" else 1
    elif invalid == "unconsented_plan":
        operation.plan = replace(
            operation.plan, action_plan=replace(operation.plan.action_plan, state="prepared")
        )
    elif invalid == "wrong_target":
        arguments["typed_confirmation"] = "APPLY different-session"
    else:
        operation.journal = Path("relative-journal")
    with pytest.raises(
        resolver.ConflictResolutionError, match="consented exact Windows conflict plan"
    ):
        _install(operation, **arguments)
    assert operation.client.actions == []
    assert list(operation.backup.iterdir()) == []
    assert operation.preparation is None


def test_candidate_rejects_a_journal_within_the_sync_scope_before_pausing(operation):
    operation.journal = operation.alpha / "journal"
    with pytest.raises(resolver.ConflictResolutionError, match="outside sync roots"):
        _install(operation)
    assert operation.client.actions == []
    assert list(operation.backup.iterdir()) == []


def test_candidate_accepts_journal_scope_comparisons_on_different_drives(operation, monkeypatch):
    compared = []

    def different_drives(paths):
        compared.append(tuple(paths))
        raise ValueError("Paths are on different drives")

    # Windows can report this for a separate journal volume. Model the path
    # comparison result only; the storage ports retain their own checks.
    monkeypatch.setattr(
        candidate.os,
        "path",
        SimpleNamespace(**{**vars(candidate.os.path), "commonpath": different_drives}),
    )
    _install(operation)
    assert compared == [
        (str(operation.alpha), str(operation.journal.parent)),
        (str(operation.beta), str(operation.journal.parent)),
    ]
    assert operation.client.actions == [("sync", "pause", "sync-exact")]
    assert len(operation.native_calls) == 1


@pytest.mark.parametrize("changed", ["already_paused", "native_conflict", "file", "observer"])
def test_candidate_requires_fresh_native_scope_and_files_before_pause(operation, changed):
    if changed == "already_paused":
        operation.client.row["paused"] = True
        expected = "native conflict must be checked before pause"
    elif changed == "native_conflict":
        operation.client.row["conflicts"] = [{"root": "item.txt", "digest": "new-conflict"}]
        expected = "native conflict changed after preview"
    elif changed == "file":
        (operation.alpha / "item.txt").write_bytes(b"changed before pause")
        expected = "files changed after preview"
    else:
        operation.client.observers.append({**operation.client.row, "identifier": "other-session"})
        expected = "overlaps another session"
    with pytest.raises(PausedConflictError) as error:
        _install(operation)
    assert expected.lower() in _causes(error.value).lower()
    assert operation.client.actions == []
    assert list(operation.backup.iterdir()) == []
    assert operation.preparation is None


@pytest.mark.parametrize("changed", ["file", "backup_identity"])
def test_candidate_rechecks_file_and_directory_authority_after_pause(operation, changed):
    def replace_after_pause():
        if changed == "file":
            (operation.beta / "item.txt").write_bytes(b"new losing version")
        else:
            operation.backup.rename(operation.backup.with_name("old-backup"))
            operation.backup.mkdir()

    operation.hooks["after_pause"] = replace_after_pause
    with pytest.raises(PausedConflictError):
        _install(operation)
    assert "after_pause" in operation.reached
    assert operation.client.actions == [("sync", "pause", "sync-exact")]
    assert list(operation.backup.iterdir()) == []
    assert operation.native_calls == []
    assert operation.preparation is None


@pytest.mark.parametrize(
    "phase", ["after_prepare", "after_proposal", "before_install", "after_install"]
)
@pytest.mark.parametrize("change", ["resumed", "observer"])
def test_candidate_rechecks_pause_and_observers_at_each_persistent_boundary(
    operation, phase, change
):
    def intervene():
        if change == "resumed":
            operation.client.row["paused"] = False
        else:
            operation.client.observers.append(
                {**operation.client.row, "identifier": "other-session", "paused": False}
            )

    operation.hooks[phase] = intervene
    with pytest.raises(PausedConflictError) as error:
        _install(operation)
    assert phase in operation.reached
    expected = "pause changed" if change == "resumed" else "overlaps another session"
    assert expected in _causes(error.value)
    assert operation.client.actions == [("sync", "pause", "sync-exact")]
    prepared = operation.preparation
    backup = Path(prepared["backup"])
    assert (backup / "alpha.backup").read_bytes() == b"alpha version"
    assert (backup / "beta.backup").read_bytes() == b"beta version"
    assert (backup / "manifest.json").is_file()
    assert Path(prepared["proposal"]).exists() is (phase != "after_prepare")
    assert len(operation.native_calls) == (1 if phase in {"before_install", "after_install"} else 0)
    assert (operation.alpha / "item.txt").read_bytes() == b"alpha version"
    assert (operation.beta / "item.txt").read_bytes() == b"beta version"


@pytest.mark.parametrize("failure", ["target_pin", "backup_flush", "backup_trust", "install"])
def test_candidate_closes_ports_and_retains_existing_evidence_after_failure(operation, failure):
    if failure == "target_pin":
        operation.fail_pin = operation.beta
    elif failure == "backup_flush":
        operation.fail_flush = "beta.backup"
    elif failure == "backup_trust":
        operation.fail_trust = "beta.backup"
    else:

        def failed_install():
            raise OSError(errno.EIO, "controlled native install failure")

        operation.hooks["before_install"] = failed_install
    with pytest.raises(PausedConflictError):
        _install(operation)
    assert operation.client.row["paused"] is True
    assert (operation.alpha / "item.txt").read_bytes() == b"alpha version"
    assert (operation.beta / "item.txt").read_bytes() == b"beta version"
    backups = list(operation.backup.iterdir())
    if failure == "target_pin":
        assert backups == []
    else:
        assert len(backups) == 1
        assert (backups[0] / "alpha.backup").read_bytes() == b"alpha version"
        assert (backups[0] / "beta.backup").read_bytes() == b"beta version"
        assert (backups[0] / "manifest.json").exists() is (failure == "install")
    assert (operation.preparation is not None) is (failure == "install")


def test_candidate_refuses_a_losing_file_changed_between_source_hold_and_backup(operation):
    def edit_loser():
        (operation.beta / "item.txt").write_bytes(b"new losing version")

    operation.hooks["source_held"] = edit_loser
    with pytest.raises(PausedConflictError) as error:
        _install(operation)
    assert "source_held" in operation.reached
    assert "losing file changed after preview" in _causes(error.value)
    assert (operation.beta / "item.txt").read_bytes() == b"new losing version"
    assert list(operation.backup.iterdir()) == []
    assert operation.preparation is None
    assert operation.native_calls == []


def test_candidate_requires_backup_and_loser_to_report_the_same_volume(operation, monkeypatch):
    path_stat = Path.stat

    def reported_volume(path, *args, **kwargs):
        info = path_stat(path, *args, **kwargs)
        if path != operation.backup:
            return info
        fields = {name: getattr(info, name) for name in dir(info) if name.startswith("st_")}
        fields["st_dev"] += 1
        return SimpleNamespace(**fields)

    monkeypatch.setattr(Path, "stat", reported_volume)
    with pytest.raises(PausedConflictError) as error:
        _install(operation)
    assert "must be on the same volume" in _causes(error.value)
    assert operation.client.actions == [("sync", "pause", "sync-exact")]
    assert operation.opened_handles == []
    assert list(operation.backup.iterdir()) == []


def test_quarantine_preflight_refuses_the_target_as_its_own_recovery_name(tmp_path):
    path = tmp_path / "target"
    path.write_bytes(b"preserve source")

    def unexpected_native_call(*_args):
        pytest.fail("Invalid recovery scope reached a native mutation")

    with pytest.raises(resolver.ConflictResolutionError, match="recovery path must differ"):
        resolver._windows_quarantine_install(unexpected_native_call, -1, -1, path, path)
    assert path.read_bytes() == b"preserve source"
