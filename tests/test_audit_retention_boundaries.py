"""Operational logs reject unsafe targets and bound retention work."""

import json
import os
import threading

import pytest

from mutaui.adapters.private_files import profile_lock
from mutaui.services.audit_retention import (
    MAX_AUDIT_FILE_BYTES,
    MAX_AUDIT_RECORD_BYTES,
    AuditRetentionError,
    audit_file_status,
    rotate_audit_file,
    safe_append_audit_record,
)


def test_oversize_audit_record_is_rejected_before_creating_files(tmp_path):
    with pytest.raises(AuditRetentionError, match="record exceeds"):
        safe_append_audit_record(tmp_path / "audit.jsonl", {"event": "x" * MAX_AUDIT_RECORD_BYTES})
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("suffix", ["", ".1", ".3"])
def test_audit_never_mutates_hardlinked_records_or_backups(tmp_path, suffix):
    target = tmp_path / "outside.jsonl"
    target.write_bytes(b'{"event":"outside"}\n')
    audit = tmp_path / "audit.jsonl"
    if suffix:
        audit.write_bytes(b'{"event":"original"}\n')
    os.link(target, audit.with_name(audit.name + suffix))
    with pytest.raises(AuditRetentionError, match="without links"):
        safe_append_audit_record(audit, {"event": "next"}, max_bytes=1)
    assert target.read_bytes() == b'{"event":"outside"}\n'


def test_concurrent_profile_writer_cannot_interleave_audit_rotation(tmp_path):
    entered, release = threading.Event(), threading.Event()

    def hold_lock():
        with profile_lock(tmp_path):
            entered.set()
            assert release.wait(3)

    worker = threading.Thread(target=hold_lock)
    worker.start()
    assert entered.wait(2)
    try:
        with pytest.raises(OSError, match="being changed"):
            safe_append_audit_record(tmp_path / "audit.jsonl", {"event": "blocked"})
        assert not (tmp_path / "audit.jsonl").exists()
    finally:
        release.set()
        worker.join(2)
    safe_append_audit_record(tmp_path / "audit.jsonl", {"event": "after lock"})
    assert json.loads((tmp_path / "audit.jsonl").read_text()) == {"event": "after lock"}


def test_external_same_inode_change_is_not_appended_to(tmp_path, monkeypatch):
    audit = tmp_path / "audit.jsonl"
    audit.write_bytes(b'{"event":"original"}\n')
    real_open = os.open

    def changed_before_open(path, flags, *args, **kwargs):
        if path == audit and flags & os.O_WRONLY:
            audit.write_bytes(b'{"event":"changed externally"}\n')
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", changed_before_open)
    with pytest.raises(AuditRetentionError, match="changed"):
        safe_append_audit_record(audit, {"event": "must not append"})
    assert audit.read_bytes() == b'{"event":"changed externally"}\n'


def test_audit_status_stops_at_the_documented_byte_limit(tmp_path):
    audit = tmp_path / "audit.jsonl"
    with audit.open("wb") as stream:
        stream.write(b'{"event":"first"}\n')
        stream.truncate(MAX_AUDIT_FILE_BYTES + MAX_AUDIT_RECORD_BYTES + 1)
    status = audit_file_status(audit)
    assert status["records"] == 1
    assert status["records_truncated"]


@pytest.mark.parametrize("limit", [0, -1, True, 1.5])
def test_invalid_audit_byte_limit_is_rejected(tmp_path, limit):
    with pytest.raises(ValueError, match="positive integer"):
        safe_append_audit_record(tmp_path / "audit.jsonl", {}, max_bytes=limit)


@pytest.mark.parametrize("count", [0, -1, True, 33])
def test_invalid_audit_retention_count_is_rejected(tmp_path, count):
    with pytest.raises(ValueError, match="between 1 and 32"):
        safe_append_audit_record(tmp_path / "audit.jsonl", {}, max_backups=count)
    with pytest.raises(ValueError, match="between 1 and 32"):
        rotate_audit_file(tmp_path / "audit.jsonl", max_backups=count)
