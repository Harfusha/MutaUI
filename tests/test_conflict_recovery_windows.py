import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mutaui.services.conflict_recovery_journal import (
    RecoveryJournalError,
    create_recovery_record,
    inspect_recovery_journal,
    list_recovery_records,
    restore_journaled_original,
)
from mutaui.services.conflict_recovery_windows import (
    _create_private_journal_directory,
    require_private_journal_directory,
)

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows ACL semantics")


def test_windows_journal_accepts_private_owner_directory(tmp_path):
    import ctypes

    root = tmp_path / "private"
    assert _create_private_journal_directory(root)
    assert not _create_private_journal_directory(root)
    with require_private_journal_directory(root):
        assert root.is_dir()
        with pytest.raises(OSError):
            root.rename(tmp_path / "moved")
    # Hosted Windows CI runs elevated. Prove that the creation fix does not
    # weaken the exact-user check into accepting the token's default owner group.
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    if shell.IsUserAnAdmin():
        executable = Path(os.environ["SYSTEMROOT"]) / "System32" / "icacls.exe"
        subprocess.run(
            [str(executable), str(root), "/setowner", "*S-1-5-32-544"],
            check=True,
            capture_output=True,
            timeout=10,
        )
        assert not _create_private_journal_directory(root)
        with pytest.raises(RecoveryJournalError, match="different user"):
            create_recovery_record(root, _record(tmp_path))
        assert not list(root.iterdir())


def test_windows_journal_rejects_directory_granted_to_everyone(tmp_path):
    root = tmp_path / "public"
    _create_private_journal_directory(root)
    executable = Path(os.environ["SYSTEMROOT"]) / "System32" / "icacls.exe"
    subprocess.run(
        [str(executable), str(root), "/grant", "*S-1-1-0:(OI)(CI)F"],
        check=True,
        capture_output=True,
        timeout=10,
    )
    with pytest.raises(RecoveryJournalError), require_private_journal_directory(root):
        pass


def _record(tmp_path):
    directory = tmp_path.stat()
    proposal = tmp_path / "proposal"
    proposal_info = proposal.stat() if proposal.exists() else None
    return {
        "session": "sync-123",
        "target": str(tmp_path / "target"),
        "quarantine": str(tmp_path / "held"),
        "proposal": str(tmp_path / "proposal"),
        "backup": str(tmp_path / "backup"),
        "original_device": "1",
        "original_inode": "2",
        "proposal_device": str(proposal_info.st_dev) if proposal_info else "1",
        "proposal_inode": str(proposal_info.st_ino) if proposal_info else "3",
        "proposal_sha256": hashlib.sha256(proposal.read_bytes()).hexdigest()
        if proposal_info
        else "b" * 64,
        "target_directory_device": str(directory.st_dev),
        "target_directory_inode": str(directory.st_ino),
        "quarantine_directory_device": str(directory.st_dev),
        "quarantine_directory_inode": str(directory.st_ino),
        "original_sha256": "a" * 64,
        "native_digest": "native+/=",
    }


def test_windows_journal_survives_abrupt_process_exit(tmp_path):
    root = tmp_path / "journal"
    record = _record(tmp_path)
    script = """
import json, os, sys
from pathlib import Path
from mutaui.services.conflict_recovery_journal import create_recovery_record
create_recovery_record(Path(sys.argv[1]), json.loads(sys.argv[2]))
os._exit(0)
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    subprocess.run(
        [sys.executable, "-c", script, str(root), json.dumps(record)],
        env=env,
        check=True,
        timeout=15,
    )
    records = list_recovery_records(root)
    assert list(records.values()) == [record]


def test_windows_journal_refuses_incomplete_record(tmp_path):
    root = tmp_path / "journal"
    name = create_recovery_record(root, _record(tmp_path))
    (root / name).write_bytes(b'{"session":')
    with pytest.raises(RecoveryJournalError):
        list_recovery_records(root)
    second = root / ("f" * 32 + ".json")
    # Create an independently valid entry with the same explicit owner policy.
    from mutaui.services.conflict_recovery_windows import _open_windows_record

    descriptor = _open_windows_record(second, write=True)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(json.dumps(_record(tmp_path)).encode())
    inspection = inspect_recovery_journal(root)
    assert inspection.records == {second.name: _record(tmp_path)}
    assert [issue.name for issue in inspection.issues] == [name]


@pytest.mark.parametrize("stage", ["created", "flushed"])
def test_interrupted_record_publication_preserves_previous_records(tmp_path, stage):
    root = tmp_path / "journal"
    record = _record(tmp_path)
    existing = create_recovery_record(root, record)
    script = """
import json, os, sys
from pathlib import Path
from mutaui.services import conflict_recovery_windows as windows
if sys.argv[3] == 'created':
    original = windows._open_windows_record
    def interrupt(path, *, write, renamable=False):
        fd = original(path, write=write, renamable=renamable)
        if renamable:
            os._exit(23)
        return fd
    windows._open_windows_record = interrupt
else:
    windows._publish_windows_record = lambda *args: os._exit(23)
windows.create_windows_recovery_record(Path(sys.argv[1]), json.loads(sys.argv[2]))
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    result = subprocess.run(
        [sys.executable, "-c", script, str(root), json.dumps(record), stage],
        env=env,
        check=False,
        timeout=15,
    )
    assert result.returncode == 23
    assert list_recovery_records(root) == {existing: record}
    assert len(list(root.glob("*.pending"))) == 1
    inspection = inspect_recovery_journal(root)
    assert inspection.records == {existing: record}
    assert inspection.pending == tuple(path.name for path in root.glob("*.pending"))
    assert not inspection.issues


def test_record_publication_never_replaces_existing_record(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from mutaui.services import conflict_recovery_windows as windows

    root = tmp_path / "journal"
    record = _record(tmp_path)
    monkeypatch.setattr(windows, "uuid4", lambda: SimpleNamespace(hex="a" * 32))
    name = create_recovery_record(root, record)
    with pytest.raises(RecoveryJournalError):
        create_recovery_record(root, {**record, "session": "other"})
    assert list_recovery_records(root) == {name: record}


def test_journal_rejects_hardlinked_pending_entry(tmp_path):
    root = tmp_path / "journal"
    create_recovery_record(root, _record(tmp_path))
    outside = tmp_path / "outside"
    outside.write_bytes(b"not a journal record")
    os.link(outside, root / ("a" * 32 + ".pending"))
    with pytest.raises(RecoveryJournalError):
        list_recovery_records(root)


def test_windows_journal_rejects_case_alias_and_alternate_stream(tmp_path):
    root = tmp_path / "journal"
    record = _record(tmp_path)
    for changed in (
        {**record, "proposal": record["target"].upper()},
        {**record, "target": record["target"] + ":hidden"},
        {**record, "target": str(tmp_path / "CON.txt")},
        {**record, "target": str(tmp_path / "COM¹")},
        {**record, "target": str(tmp_path / "CONOUT$")},
    ):
        with pytest.raises(RecoveryJournalError):
            create_recovery_record(root, changed)
    assert not root.exists()


def test_windows_journal_refuses_hardlinked_record(tmp_path):
    root = tmp_path / "journal"
    name = create_recovery_record(root, _record(tmp_path))
    os.link(root / name, tmp_path / "alias")
    with pytest.raises(RecoveryJournalError):
        list_recovery_records(root)


def test_windows_journal_rejects_record_granted_to_everyone(tmp_path):
    root = tmp_path / "journal"
    name = create_recovery_record(root, _record(tmp_path))
    executable = Path(os.environ["SYSTEMROOT"]) / "System32" / "icacls.exe"
    subprocess.run(
        [str(executable), str(root / name), "/grant", "*S-1-1-0:F"],
        check=True,
        capture_output=True,
        timeout=10,
    )
    with pytest.raises(RecoveryJournalError):
        list_recovery_records(root)


def test_windows_journal_detects_acl_change_while_pinned(tmp_path):
    root = tmp_path / "private"
    _create_private_journal_directory(root)
    executable = Path(os.environ["SYSTEMROOT"]) / "System32" / "icacls.exe"
    with pytest.raises(RecoveryJournalError), require_private_journal_directory(root):
        subprocess.run(
            [str(executable), str(root), "/grant", "*S-1-1-0:(OI)(CI)F"],
            check=True,
            capture_output=True,
            timeout=10,
        )


@pytest.mark.parametrize("crash_after", [1, 2])
def test_windows_journaled_install_survives_exit_after_original_move(tmp_path, crash_after):
    import hashlib

    target, proposal, quarantine = (tmp_path / name for name in ("target", "proposal", "held"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"new")
    original = target.stat()
    record = {
        **_record(tmp_path),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
    }
    root = tmp_path / "journal"
    script = """
import json, os, sys
from pathlib import Path
from mutaui.services import conflict_resolver as resolver
from mutaui.services.conflict_recovery_windows import journaled_windows_quarantine_install
record = json.loads(sys.argv[2])
rename = resolver._windows_rename_file
calls = 0
def exit_after_rename(*args, **kwargs):
    global calls
    rename(*args, **kwargs)
    if str(args[2]) not in (record['target'], record['quarantine']):
        return
    calls += 1
    if calls == int(sys.argv[3]):
        os._exit(23)
resolver._windows_rename_file = exit_after_rename
journaled_windows_quarantine_install(Path(sys.argv[1]), record)
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    result = subprocess.run(
        [sys.executable, "-c", script, str(root), json.dumps(record), str(crash_after)],
        env=env,
        check=False,
        timeout=15,
    )
    assert result.returncode == 23
    records = list_recovery_records(root)
    assert list(records.values()) == [record]
    assert quarantine.read_bytes() == b"old"
    if crash_after == 1:
        assert not target.exists()
        assert proposal.read_bytes() == b"new"
    else:
        assert target.read_bytes() == b"new"
        assert not proposal.exists()
    name = next(iter(records))
    if crash_after == 1:
        target.write_bytes(b"competing")
    else:
        (tmp_path / "saved-proposal").write_bytes(target.read_bytes())
    with pytest.raises(RecoveryJournalError):
        restore_journaled_original(root, name)
    assert target.read_bytes() == (b"competing" if crash_after == 1 else b"new")
    target.unlink()
    restore_journaled_original(root, name)
    assert target.read_bytes() == b"old"
    assert quarantine.read_bytes() == b"old"
    assert os.path.samefile(target, quarantine)
    assert (proposal if crash_after == 1 else tmp_path / "saved-proposal").read_bytes() == b"new"


def test_windows_journaled_install_preserves_competing_target(tmp_path, monkeypatch):
    import hashlib

    from mutaui.services import conflict_resolver as resolver
    from mutaui.services.conflict_recovery_windows import journaled_windows_quarantine_install

    target, proposal, quarantine = (tmp_path / name for name in ("target", "proposal", "held"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"new")
    original = target.stat()
    record = {
        **_record(tmp_path),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
    }
    root = tmp_path / "journal"
    rename = resolver._windows_rename_file

    def create_competing_target(set_info, handle, destination, **kwargs):
        rename(set_info, handle, destination, **kwargs)
        if destination == quarantine:
            subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(b'rival')",
                    str(target),
                ],
                check=True,
                timeout=15,
            )

    monkeypatch.setattr(resolver, "_windows_rename_file", create_competing_target)
    with pytest.raises(RecoveryJournalError):
        journaled_windows_quarantine_install(root, record)
    assert target.read_bytes() == b"rival"
    assert quarantine.read_bytes() == b"old"
    assert proposal.read_bytes() == b"new"
    assert list(list_recovery_records(root).values()) == [record]


@pytest.mark.parametrize("change", ["content", "identity"])
def test_windows_journaled_install_rejects_replaced_proposal(tmp_path, change):
    import hashlib

    from mutaui.services.conflict_recovery_journal import _valid_record
    from mutaui.services.conflict_recovery_windows import journaled_windows_quarantine_install

    target, proposal, quarantine = (tmp_path / name for name in ("target", "proposal", "held"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"winner")
    original, expected_proposal = target.stat(), proposal.stat()
    record = {
        **_record(tmp_path),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
        "proposal_device": str(expected_proposal.st_dev),
        "proposal_inode": str(expected_proposal.st_ino),
        "proposal_sha256": hashlib.sha256(b"winner").hexdigest(),
    }
    assert _valid_record(record)
    if change == "content":
        proposal.write_bytes(b"rival")
    else:
        rival = tmp_path / "rival"
        rival.write_bytes(b"winner")
        os.replace(rival, proposal)
    with pytest.raises(RecoveryJournalError):
        journaled_windows_quarantine_install(tmp_path / "journal", record)
    assert target.read_bytes() == b"old"
    assert proposal.read_bytes() == (b"rival" if change == "content" else b"winner")
    assert not quarantine.exists()


def test_windows_journaled_install_refuses_removed_record_before_move(tmp_path, monkeypatch):
    import hashlib

    from mutaui.services import conflict_recovery_windows as windows

    target, proposal, quarantine = (tmp_path / name for name in ("target", "proposal", "held"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"new")
    original = target.stat()
    record = {
        **_record(tmp_path),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
    }
    root = tmp_path / "journal"
    create_record = windows.create_windows_recovery_record

    def remove_after_creation(path, data):
        name = create_record(path, data)
        (path / name).unlink()
        return name

    monkeypatch.setattr(windows, "create_windows_recovery_record", remove_after_creation)
    with pytest.raises(RecoveryJournalError):
        windows.journaled_windows_quarantine_install(root, record)
    assert target.read_bytes() == b"old"
    assert proposal.read_bytes() == b"new"
    assert not quarantine.exists()


def test_windows_journal_is_pinned_through_file_moves(tmp_path, monkeypatch):
    import hashlib

    from mutaui.services import conflict_resolver as resolver
    from mutaui.services.conflict_recovery_windows import journaled_windows_quarantine_install

    target, proposal, quarantine = (tmp_path / name for name in ("target", "proposal", "held"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"new")
    original = target.stat()
    record = {
        **_record(tmp_path),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
    }
    root = tmp_path / "journal"
    rename = resolver._windows_rename_file
    rejected = []

    def try_removing_record(set_info, handle, destination, **kwargs):
        rename(set_info, handle, destination, **kwargs)
        if destination == quarantine:
            path = next(root.iterdir())
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "import pathlib,sys; pathlib.Path(sys.argv[1]).unlink()",
                    str(path),
                ],
                check=False,
                capture_output=True,
                timeout=15,
            )
            rejected.append(result.returncode != 0)

    monkeypatch.setattr(resolver, "_windows_rename_file", try_removing_record)
    name = journaled_windows_quarantine_install(root, record)
    assert rejected == [True]
    assert list_recovery_records(root) == {name: record}
    assert target.read_bytes() == b"new"
    assert quarantine.read_bytes() == b"old"


def test_windows_journaled_install_blocks_concurrent_proposal_write(tmp_path, monkeypatch):
    from mutaui.services import conflict_resolver as resolver
    from mutaui.services.conflict_recovery_windows import journaled_windows_quarantine_install

    target, proposal, quarantine = (tmp_path / name for name in ("target", "proposal", "held"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"winner")
    original = target.stat()
    record = {
        **_record(tmp_path),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
    }
    root = tmp_path / "journal"
    rename = resolver._windows_rename_file
    rejected = []

    def competing_write(set_info, handle, destination, **kwargs):
        rename(set_info, handle, destination, **kwargs)
        if destination == quarantine:
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(b'rival')",
                    str(proposal),
                ],
                check=False,
                capture_output=True,
                timeout=15,
            )
            rejected.append(result.returncode != 0)

    monkeypatch.setattr(resolver, "_windows_rename_file", competing_write)
    name = journaled_windows_quarantine_install(root, record)
    assert rejected == [True]
    assert target.read_bytes() == b"winner"
    assert quarantine.read_bytes() == b"old"
    assert list_recovery_records(root) == {name: record}


def test_windows_winner_handle_blocks_concurrent_write_and_replace(tmp_path):
    from mutaui.services.conflict_recovery_windows import hold_windows_conflict_source
    from mutaui.services.conflict_resolver import _file_evidence

    winner = tmp_path / "winner"
    winner.write_bytes(b"selected")
    evidence = _file_evidence(str(tmp_path), "winner")
    with hold_windows_conflict_source(evidence) as content:
        assert content == b"selected"
        for script in (
            "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(b'rival')",
            "import pathlib,sys; p=pathlib.Path(sys.argv[1]); q=p.with_name('rival'); q.write_bytes(b'rival'); q.replace(p)",
        ):
            result = subprocess.run(
                [sys.executable, "-c", script, str(winner)],
                check=False,
                capture_output=True,
                timeout=15,
            )
            assert result.returncode != 0
    assert winner.read_bytes() == b"selected"


def test_windows_winner_handle_refuses_stale_preview(tmp_path):
    from mutaui.services.conflict_recovery_windows import hold_windows_conflict_source
    from mutaui.services.conflict_resolver import _file_evidence

    winner = tmp_path / "winner"
    winner.write_bytes(b"selected")
    evidence = _file_evidence(str(tmp_path), "winner")
    winner.write_bytes(b"newer")
    with pytest.raises(RecoveryJournalError), hold_windows_conflict_source(evidence):
        pass
    assert winner.read_bytes() == b"newer"


def test_windows_winner_handle_refuses_existing_writable_mapping(tmp_path):
    import mmap

    from mutaui.services.conflict_recovery_windows import hold_windows_conflict_source
    from mutaui.services.conflict_resolver import _file_evidence

    winner = tmp_path / "winner"
    winner.write_bytes(b"selected")
    evidence = _file_evidence(str(tmp_path), "winner")
    with winner.open("r+b") as stream:
        mapping = mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_WRITE)
    try:
        with pytest.raises(RecoveryJournalError), hold_windows_conflict_source(evidence):
            pass
    finally:
        mapping.close()
    assert winner.read_bytes() == b"selected"


def test_windows_winner_handle_refuses_hardlinked_source(tmp_path):
    from mutaui.services.conflict_recovery_windows import hold_windows_conflict_source
    from mutaui.services.conflict_resolver import _file_evidence

    winner = tmp_path / "winner"
    winner.write_bytes(b"selected")
    evidence = _file_evidence(str(tmp_path), "winner")
    os.link(winner, tmp_path / "alias")
    with pytest.raises(RecoveryJournalError), hold_windows_conflict_source(evidence):
        pass
    assert winner.read_bytes() == b"selected"


@pytest.mark.parametrize("change", ["winner", "proposal"])
def test_windows_conflict_install_refuses_unmatched_winner(tmp_path, change):
    from mutaui.services.conflict_recovery_windows import install_windows_conflict
    from mutaui.services.conflict_resolver import _file_evidence

    target, proposal, winner = (tmp_path / name for name in ("target", "proposal", "winner"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"winner")
    winner.write_bytes(b"winner")
    evidence = _file_evidence(str(tmp_path), "winner")
    original = target.stat()
    record = {
        **_record(tmp_path),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
    }
    if change == "winner":
        winner.write_bytes(b"newer")
    else:
        proposal.write_bytes(b"rival")
        record.update(_record(tmp_path))
        record["original_device"] = str(original.st_dev)
        record["original_inode"] = str(original.st_ino)
        record["original_sha256"] = hashlib.sha256(b"old").hexdigest()
    with pytest.raises(RecoveryJournalError):
        install_windows_conflict(tmp_path / "journal", record, evidence)
    assert target.read_bytes() == b"old"
    assert not (tmp_path / "held").exists()


def test_windows_journal_is_pinned_through_recovery(tmp_path, monkeypatch):
    import hashlib

    from mutaui.services import conflict_resolver as resolver

    quarantine = tmp_path / "held"
    quarantine.write_bytes(b"old")
    original = quarantine.stat()
    record = {
        **_record(tmp_path),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
    }
    root = tmp_path / "journal"
    name = create_recovery_record(root, record)
    link = resolver._windows_link_open_file
    rejected = []

    def try_removing_record(handle, target):
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import pathlib,sys; pathlib.Path(sys.argv[1]).unlink()",
                str(root / name),
            ],
            check=False,
            capture_output=True,
            timeout=15,
        )
        rejected.append(result.returncode != 0)
        link(handle, target)

    monkeypatch.setattr(resolver, "_windows_link_open_file", try_removing_record)
    restore_journaled_original(root, name)
    assert rejected == [True]
    assert list_recovery_records(root) == {name: record}
    assert (tmp_path / "target").read_bytes() == b"old"
    assert quarantine.read_bytes() == b"old"


def test_windows_journaled_install_runs_with_exact_session_paused(tmp_path):
    import hashlib
    from types import SimpleNamespace

    from mutaui.services.conflict_recovery_windows import journaled_windows_quarantine_install
    from mutaui.services.conflict_session_guard import with_paused_conflict_session

    class Client:
        def __init__(self):
            self.row = {"identifier": "sync-123", "paused": False}
            self.actions = []

        def list_sessions_checked(self, _area):
            return SimpleNamespace(incomplete=False, sessions=[dict(self.row)])

        def session_preflight_fingerprint(self, rows):
            return repr(rows)

        def execute(self, area, action, identifier, **_kwargs):
            self.actions.append((area, action, identifier))
            self.row["paused"] = True

    target, proposal, quarantine = (tmp_path / name for name in ("target", "proposal", "held"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"new")
    original = target.stat()
    record = {
        **_record(tmp_path),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
    }
    root = tmp_path / "journal"
    client = Client()
    fingerprint = client.session_preflight_fingerprint([client.row])

    def install(_require_paused):
        assert client.row["paused"] is True
        return journaled_windows_quarantine_install(root, record)

    name = with_paused_conflict_session(
        client,
        "sync-123",
        "APPLY sync-123",
        True,
        lambda listing: None,
        install,
        expected_fingerprint=fingerprint,
    )
    assert client.actions == [("sync", "pause", "sync-123")]
    assert client.row["paused"] is True
    assert target.read_bytes() == b"new"
    assert quarantine.read_bytes() == b"old"
    assert list_recovery_records(root) == {name: record}


@pytest.mark.parametrize("phase", ["first", "second"])
def test_windows_journaled_install_retains_files_on_flush_failure(tmp_path, monkeypatch, phase):
    import hashlib

    from mutaui.services import conflict_recovery_windows as windows

    target, proposal, quarantine = (tmp_path / name for name in ("target", "proposal", "held"))
    target.write_bytes(b"old")
    proposal.write_bytes(b"new")
    original = target.stat()
    record = {
        **_record(tmp_path),
        "original_device": str(original.st_dev),
        "original_inode": str(original.st_ino),
        "original_sha256": hashlib.sha256(b"old").hexdigest(),
    }
    root = tmp_path / "journal"
    flush = windows._flush_windows_directory

    def fail_after_move(path):
        if quarantine.exists() and (target.exists() == (phase == "second")):
            raise RecoveryJournalError("injected flush failure")
        flush(path)

    monkeypatch.setattr(windows, "_flush_windows_directory", fail_after_move)
    with pytest.raises(RecoveryJournalError):
        windows.journaled_windows_quarantine_install(root, record)
    assert quarantine.read_bytes() == b"old"
    if phase == "first":
        assert not target.exists()
        assert proposal.read_bytes() == b"new"
    else:
        assert target.read_bytes() == b"new"
        assert not proposal.exists()
    assert list(list_recovery_records(root).values()) == [record]


def test_windows_conflict_inspector_shows_real_recovery_record(tmp_path, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit

    from mutaui.ui.conflict_inspector_dialog import ConflictInspectorDialog

    app = QApplication.instance() or QApplication([])
    assert app is not None
    root = tmp_path / "journal"
    record = _record(tmp_path)
    create_recovery_record(root, record)
    messages = []
    monkeypatch.setattr(
        QDialog,
        "exec",
        lambda instance: messages.append(instance.findChild(QPlainTextEdit).toPlainText()),
    )
    dialog = ConflictInspectorDialog((), recovery_path=root)
    try:
        # A native ACL scan may outlast the old one-second GUI polling window.
        # Separate worker completion from queued GUI delivery so either failure
        # identifies the responsible boundary without changing journal trust.
        assert dialog._inspection_pool.waitForDone(5000), "Native recovery scan did not finish"
        app.processEvents()
        assert dialog._recovery_task is None, "Finished native scan did not deliver its result"
        assert dialog._recovery_connection is None
        assert not dialog.recovery_button.isHidden()
        dialog.recovery_button.click()
        assert record["session"] in messages[0]
        assert record["quarantine"] in messages[0]
        assert record["target"] in messages[0]
    finally:
        dialog.close()
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)


def test_windows_recovery_rejects_missing_authority_before_native_calls(tmp_path):
    from types import SimpleNamespace

    from mutaui.services.conflict_recovery_windows import (
        hold_windows_conflict_source,
        journaled_windows_quarantine_install,
        restore_windows_journaled_original,
    )

    with (
        pytest.raises(RecoveryJournalError, match="identity snapshot"),
        hold_windows_conflict_source(SimpleNamespace(parent_chain_identities=())),
    ):
        pytest.fail("A source without a pinned identity must not be opened.")

    with pytest.raises(RecoveryJournalError, match="Invalid Windows recovery operation"):
        journaled_windows_quarantine_install(tmp_path, {})

    with pytest.raises(RecoveryJournalError, match="Invalid Windows recovery record name"):
        restore_windows_journaled_original(tmp_path, "../record.json")
