import json
import os
from types import SimpleNamespace

import pytest

from mutaui.services.session_provenance import (
    ProvenanceStoreError,
    SessionProvenanceStore,
)


def test_exact_creation_provenance_round_trips_by_native_identifier(tmp_path):
    path = tmp_path / "session-provenance.json"
    store = SessionProvenanceStore(path)
    argv = (
        "sync",
        "create",
        "--name=workspace",
        "--mode=two-way-safe",
        "C:/work",
        "user@example.test:/srv/work",
    )

    store.record("sync_native_123", argv)

    record = SessionProvenanceStore(path).get("sync_native_123")
    assert record is not None
    assert record.session_identifier == "sync_native_123"
    assert record.create_arguments == argv


def test_store_write_skips_posix_chmod_on_windows(tmp_path, monkeypatch):
    import mutaui.services.session_provenance as provenance

    monkeypatch.setattr(
        provenance,
        "os",
        SimpleNamespace(
            name="nt",
            chmod=lambda *_args: pytest.fail("Windows writes must not call POSIX chmod"),
            fsync=os.fsync,
            replace=os.replace,
        ),
    )
    store = SessionProvenanceStore(tmp_path / "session-provenance.json")

    store.record("sync_native_123", ("sync", "create", "/alpha", "/beta"))

    assert store.get("sync_native_123") is not None


@pytest.mark.parametrize(
    "argv",
    [
        ("sync", "pause", "sync_native_123"),
        ("sync", "create", "--all", "C:/work", "/srv/work"),
        ("sync", "create", "--password=secret", "C:/work", "/srv/work"),
        ("sync", "create", "--configuration-file=C:/private.yml", "C:/work", "/srv/work"),
    ],
)
def test_provenance_store_rejects_non_create_broad_or_sensitive_argv(tmp_path, argv):
    store = SessionProvenanceStore(tmp_path / "session-provenance.json")

    with pytest.raises(ProvenanceStoreError):
        store.record("sync_native_123", argv)


def test_provenance_store_fails_closed_on_malformed_file(tmp_path):
    path = tmp_path / "session-provenance.json"
    path.write_text(json.dumps({"schema_version": 99, "records": {}}), encoding="utf-8")

    with pytest.raises(ProvenanceStoreError, match="unsupported"):
        SessionProvenanceStore(path).get("sync_native_123")


def test_provenance_store_caps_record_count_and_preserves_existing_records(tmp_path):
    path = tmp_path / "session-provenance.json"
    store = SessionProvenanceStore(path)
    store.record("sync_native_1", ("sync", "create", "/alpha", "/beta"))
    store.record("sync_native_2", ("sync", "create", "/gamma", "/delta"))

    records = json.loads(path.read_text(encoding="utf-8"))["records"]
    assert set(records) == {"sync_native_1", "sync_native_2"}
    assert store.get("sync_native_1") is not None
    assert store.get("sync_native_2") is not None


def test_missing_store_returns_no_provenance(tmp_path):
    assert SessionProvenanceStore(tmp_path / "missing.json").get("sync_native_123") is None


@pytest.mark.parametrize(
    "identifier",
    ["", "  ", "-sync_native_123", "sync native", "sync\x00native", "x" * 2049, None, 123],
)
def test_store_rejects_invalid_identifiers(tmp_path, identifier):
    with pytest.raises(ProvenanceStoreError):
        SessionProvenanceStore(tmp_path / "session-provenance.json").record(
            identifier, ("sync", "create", "/alpha", "/beta")
        )


def test_record_is_idempotent_but_refuses_different_arguments(tmp_path):
    store = SessionProvenanceStore(tmp_path / "session-provenance.json")
    args = ("sync", "create", "/alpha", "/beta")
    store.record("sync_native_123", args)
    store.record("sync_native_123", args)

    with pytest.raises(ProvenanceStoreError, match="already exists"):
        store.record("sync_native_123", ("sync", "create", "/other", "/beta"))


@pytest.mark.parametrize(
    "arguments",
    [
        None,
        "sync create /alpha /beta",
        ("sync", "create", "/alpha"),
        ("sync", "create", "/alpha", "/beta", *(["x"] * 253)),
        ("sync", "create", "/alpha", 7),
        ("sync", "create", "/alpha", ""),
        ("sync", "create", "/alpha", "bad\x00path"),
        ("sync", "create", "/alpha", "x" * 16385),
        ("SYNC", "create", "/alpha", "/beta"),
        ("sync", "create", "--ALL=true", "/alpha", "/beta"),
        ("forward", "create", "--TOKEN=secret", "/alpha", "/beta"),
        ("sync", "create", "password =secret", "/alpha", "/beta"),
    ],
)
def test_store_rejects_invalid_or_unbounded_create_arguments(tmp_path, arguments):
    with pytest.raises(ProvenanceStoreError):
        SessionProvenanceStore(tmp_path / "session-provenance.json").record(
            "sync_native_123", arguments
        )


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"schema_version": 1},
        {"schema_version": 1, "records": []},
        {"schema_version": 1, "records": {"sync_native_123": None}},
        {
            "schema_version": 1,
            "records": {
                "sync_native_123": {
                    "create_arguments": ["sync", "create", "/a", "/b"],
                    "created_at": "now",
                    "integrity_sha256": "0" * 64,
                    "unexpected": True,
                }
            },
        },
    ],
)
def test_store_rejects_invalid_payload_and_record_shapes(tmp_path, payload):
    path = tmp_path / "session-provenance.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ProvenanceStoreError):
        SessionProvenanceStore(path).get("sync_native_123")


@pytest.mark.parametrize("created_at", [None, 7, "x" * 65])
def test_store_rejects_invalid_timestamps(tmp_path, created_at):
    path = tmp_path / "session-provenance.json"
    store = SessionProvenanceStore(path)
    store.record("sync_native_123", ("sync", "create", "/a", "/b"))
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["records"]["sync_native_123"]["created_at"] = created_at
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ProvenanceStoreError, match="timestamp"):
        store.get("sync_native_123")


@pytest.mark.parametrize("digest", [None, 7, "Z" * 64, "short"])
def test_store_rejects_invalid_integrity_digest_shape(tmp_path, digest):
    path = tmp_path / "session-provenance.json"
    store = SessionProvenanceStore(path)
    store.record("sync_native_123", ("sync", "create", "/a", "/b"))
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["records"]["sync_native_123"]["integrity_sha256"] = digest
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ProvenanceStoreError, match="digest"):
        store.get("sync_native_123")


def test_store_rejects_integrity_mismatch(tmp_path):
    path = tmp_path / "session-provenance.json"
    store = SessionProvenanceStore(path)
    store.record("sync_native_123", ("sync", "create", "/a", "/b"))
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["records"]["sync_native_123"]["created_at"] = "changed"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ProvenanceStoreError, match="integrity check"):
        store.get("sync_native_123")


def test_store_rejects_write_when_record_limit_is_reached(tmp_path, monkeypatch):
    import mutaui.services.session_provenance as provenance

    monkeypatch.setattr(provenance, "MAX_RECORDS", 0)
    with pytest.raises(ProvenanceStoreError, match="full"):
        SessionProvenanceStore(tmp_path / "session-provenance.json").record(
            "sync_native_123", ("sync", "create", "/alpha", "/beta")
        )


def test_store_rejects_oversized_file(tmp_path, monkeypatch):
    import mutaui.services.session_provenance as provenance

    path = tmp_path / "session-provenance.json"
    path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(provenance, "MAX_STORE_BYTES", 1)

    with pytest.raises(ProvenanceStoreError, match="size limit"):
        SessionProvenanceStore(path).get("sync_native_123")


def test_write_rechecks_symlink_before_replacing_store(tmp_path, monkeypatch):
    from pathlib import Path

    store = SessionProvenanceStore(tmp_path / "session-provenance.json")
    original = Path.is_symlink
    calls = 0

    def symlink_on_write(path):
        nonlocal calls
        calls += 1
        return calls == 2 or original(path)

    monkeypatch.setattr(Path, "is_symlink", symlink_on_write)
    with pytest.raises(ProvenanceStoreError, match="symbolic link"):
        store.record("sync_native_123", ("sync", "create", "/alpha", "/beta"))


def test_write_failure_before_temp_file_creation_is_wrapped(tmp_path, monkeypatch):
    import mutaui.services.session_provenance as provenance

    def fail_create(**kwargs):
        raise OSError("unavailable")

    monkeypatch.setattr(provenance.tempfile, "NamedTemporaryFile", fail_create)
    with pytest.raises(ProvenanceStoreError, match="Could not save"):
        SessionProvenanceStore(tmp_path / "session-provenance.json").record(
            "sync_native_123", ("sync", "create", "/alpha", "/beta")
        )


def test_read_rejects_symlink_path(tmp_path, monkeypatch):
    from pathlib import Path

    monkeypatch.setattr(Path, "is_symlink", lambda _path: True)
    with pytest.raises(ProvenanceStoreError, match="symbolic link"):
        SessionProvenanceStore(tmp_path / "session-provenance.json").get("sync_native_123")


def test_read_wraps_invalid_utf8_and_malformed_json(tmp_path):
    path = tmp_path / "session-provenance.json"
    store = SessionProvenanceStore(path)
    for content in (b"\xff", b"{"):
        path.write_bytes(content)
        with pytest.raises(ProvenanceStoreError, match="unreadable or malformed"):
            store.get("sync_native_123")


def test_write_sets_private_permissions_on_posix(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import mutaui.services.session_provenance as provenance

    chmod_calls = []
    original_os = provenance.os
    monkeypatch.setattr(
        provenance,
        "os",
        SimpleNamespace(
            name="posix",
            chmod=lambda path, mode: chmod_calls.append((path, mode)),
            fsync=original_os.fsync,
            replace=original_os.replace,
        ),
    )
    SessionProvenanceStore(tmp_path / "session-provenance.json").record(
        "sync_native_123", ("sync", "create", "/alpha", "/beta")
    )

    assert len(chmod_calls) == 1
    assert chmod_calls[0][1] == provenance.stat.S_IRUSR | provenance.stat.S_IWUSR


def _synthetic_snapshot(provenance, records):
    created_at = "2026-01-01T00:00:00+00:00"
    return provenance.SessionProvenanceStore._serialize({
        identifier: {
            "create_arguments": list(argv),
            "created_at": created_at,
            "integrity_sha256": provenance._record_digest(identifier, argv, created_at),
        }
        for identifier, argv in records.items()
    })


class _MemoryPath:
    def __init__(self, value):
        self.value = value.value if isinstance(value, _MemoryPath) else str(value)

    @property
    def parent(self):
        return _MemoryPath("synthetic-dir")

    @property
    def name(self):
        return self.value

    def absolute(self):
        return self.value

    def with_name(self, name):
        return _MemoryPath(name)

    def is_symlink(self):
        return False

    def mkdir(self, **_kwargs):
        pass

    def unlink(self, **_kwargs):
        pass

    def exists(self):
        return True

    def stat(self):
        raise AssertionError("stat must not inspect a different provenance generation")


class _MemoryProvenance:
    def __init__(self, monkeypatch, original, foreign=None, *, aba=False, change_on_stage=False):
        from contextlib import nullcontext
        import mutaui.services.session_provenance as provenance

        self.provenance = provenance
        self.original = original
        self.raw = original
        self.foreign = foreign
        self.aba = aba
        self.change_on_stage = change_on_stage
        self.reads = 0
        self.stage_started = False
        self.replaces = 0
        self.archives = {}
        self.temp_bytes = b""
        self.path = "synthetic-store"

        class Stream:
            name = "synthetic-tmp"

            def __enter__(inner):
                return inner

            def __exit__(inner, *_args):
                pass

            def write(inner, contents):
                self.temp_bytes = contents
                return len(contents)

            def flush(inner):
                pass

            def fileno(inner):
                return 0

        def begin_stage():
            self.stage_started = True
            if self.change_on_stage:
                self.raw = self.foreign

        def temp_file(**_kwargs):
            begin_stage()
            return Stream()

        def archive(path, contents):
            begin_stage()
            self.archives[path.value] = contents

        def read(path, *, limit):
            assert path.value == self.path
            self.reads += 1
            if self.aba and not self.stage_started and self.reads > 1:
                raw = self.foreign  # transient B during a redundant read; A returns before CAS
            else:
                raw = self.raw
            if raw is not None and len(raw) > limit:
                raise OSError("size limit")
            return raw

        def replace(_source, target):
            assert target.value == self.path
            self.replaces += 1
            self.raw = self.temp_bytes

        monkeypatch.setattr(provenance, "Path", _MemoryPath)
        monkeypatch.setattr(provenance, "profile_lock", lambda _path: nullcontext())
        monkeypatch.setattr(provenance, "read_private_bytes", read)
        monkeypatch.setattr(provenance, "exclusive_private_write", archive)
        monkeypatch.setattr(provenance, "flush_directory", lambda _path: None)
        monkeypatch.setattr(provenance, "tempfile", SimpleNamespace(NamedTemporaryFile=temp_file))
        monkeypatch.setattr(provenance, "os", SimpleNamespace(
            name="posix", chmod=lambda *_args: None, fsync=lambda _fd: None, replace=replace,
        ))
        self.store = provenance.SessionProvenanceStore(self.path)


def test_record_uses_same_parsed_generation_as_expected_cas(monkeypatch):
    import mutaui.services.session_provenance as provenance

    a = _synthetic_snapshot(provenance, {"original": ("sync", "create", "/a", "/b")})
    b = _synthetic_snapshot(provenance, {"foreign": ("sync", "create", "/c", "/d")})
    memory = _MemoryProvenance(monkeypatch, a, b, aba=True)
    memory.store.record("new", ("sync", "create", "/x", "/y"))
    saved = json.loads(memory.raw)["records"]
    assert set(saved) == {"original", "new"}
    assert saved["original"] == json.loads(a)["records"]["original"]
    assert memory.reads == 2  # one exact snapshot + authoritative final compare
    assert memory.replaces == 1


def test_archive_uses_exact_same_parsed_generation_and_retains_active_record(monkeypatch):
    import mutaui.services.session_provenance as provenance

    a = _synthetic_snapshot(provenance, {
        "active": ("sync", "create", "/a", "/b"), "inactive-a": ("sync", "create", "/c", "/d"),
    })
    memory = _MemoryProvenance(monkeypatch, a)
    assert memory.store.archive_inactive_records({"active"}, archive_path="synthetic-archive") == (1, 1)
    retained = json.loads(memory.raw)["records"]
    archived = json.loads(memory.archives["synthetic-archive"])["records"]
    assert retained == {"active": json.loads(a)["records"]["active"]}
    assert archived == {"inactive-a": json.loads(a)["records"]["inactive-a"]}
    assert memory.reads == 3  # same snapshot + archive guard + final CAS
    assert memory.replaces == 1


def test_archive_observed_foreign_generation_refuses_publication(monkeypatch):
    import mutaui.services.session_provenance as provenance

    a = _synthetic_snapshot(provenance, {
        "active": ("sync", "create", "/a", "/b"), "inactive-a": ("sync", "create", "/c", "/d"),
    })
    b = _synthetic_snapshot(provenance, {
        "active": ("sync", "create", "/foreign", "/b"), "inactive-b": ("sync", "create", "/e", "/f"),
    })
    memory = _MemoryProvenance(monkeypatch, a, b, aba=True)
    with pytest.raises(ProvenanceStoreError, match="changed during archival"):
        memory.store.archive_inactive_records({"active"}, archive_path="synthetic-archive")
    assert memory.raw == a and memory.replaces == 0
    assert memory.archives == {}
    assert memory.reads == 2


def test_capacity_counts_and_bytes_come_from_same_snapshot(monkeypatch):
    import mutaui.services.session_provenance as provenance

    a = _synthetic_snapshot(provenance, {"original": ("sync", "create", "/a", "/b")})
    memory = _MemoryProvenance(monkeypatch, a)
    capacity = memory.store.capacity()
    assert capacity.record_count == 1 and capacity.file_bytes == len(a)
    assert memory.reads == 1 and memory.replaces == 0


def test_existing_cas_still_rejects_foreign_change_after_staging(monkeypatch):
    import mutaui.services.session_provenance as provenance

    a = _synthetic_snapshot(provenance, {"original": ("sync", "create", "/a", "/b")})
    b = _synthetic_snapshot(provenance, {"foreign": ("sync", "create", "/c", "/d")})
    memory = _MemoryProvenance(monkeypatch, a, b, change_on_stage=True)
    with pytest.raises(ProvenanceStoreError, match="changed during save"):
        memory.store.record("new", ("sync", "create", "/x", "/y"))
    assert memory.raw == b and memory.replaces == 0


def test_archive_foreign_change_preserves_canonical_and_exact_archive(monkeypatch):
    import mutaui.services.session_provenance as provenance

    a = _synthetic_snapshot(provenance, {"original": ("sync", "create", "/a", "/b")})
    b = _synthetic_snapshot(provenance, {"foreign": ("sync", "create", "/c", "/d")})
    memory = _MemoryProvenance(monkeypatch, a, b, change_on_stage=True)
    with pytest.raises(ProvenanceStoreError, match="changed during archival"):
        memory.store.archive_inactive_records(set(), archive_path="synthetic-archive")
    assert memory.raw == b and memory.replaces == 0
    assert json.loads(memory.archives["synthetic-archive"]) == json.loads(a)


def test_missing_snapshot_and_idempotent_record_are_read_once(monkeypatch):
    import mutaui.services.session_provenance as provenance

    memory = _MemoryProvenance(monkeypatch, None)
    capacity = memory.store.capacity()
    assert capacity.record_count == 0 and capacity.file_bytes == 0
    assert memory.store.get("original") is None
    assert memory.reads == 2
    argv = ("sync", "create", "/a", "/b")
    memory.store.record("original", argv)
    assert memory.replaces == 1 and memory.reads == 4
    before = memory.raw
    memory.store.record("original", argv)
    assert memory.raw == before and memory.replaces == 1 and memory.reads == 5
    assert memory.store.archive_inactive_records({"original"}) == (0, 1)
    assert memory.reads == 6 and not memory.archives


def test_snapshot_validation_stays_fail_closed_before_any_stage(monkeypatch):
    import mutaui.services.session_provenance as provenance

    for raw in (b"{", b'{"schema_version":99,"records":{}}',
                b'{"schema_version":1,"records":{"invalid":null}}'):
        memory = _MemoryProvenance(monkeypatch, raw)
        with pytest.raises(ProvenanceStoreError):
            memory.store.record("original", ("sync", "create", "/a", "/b"))
        assert memory.raw == raw and not memory.stage_started and memory.replaces == 0
    raw = _synthetic_snapshot(provenance, {"original": ("sync", "create", "/a", "/b")})
    memory = _MemoryProvenance(monkeypatch, raw)
    monkeypatch.setattr(provenance, "MAX_STORE_BYTES", len(raw) - 1)
    with pytest.raises(ProvenanceStoreError, match="size limit"):
        memory.store.capacity()
    assert not memory.stage_started and memory.replaces == 0


def test_capacity_exact_limits_and_record_rejection_remain_unchanged(monkeypatch):
    import mutaui.services.session_provenance as provenance

    raw = _synthetic_snapshot(provenance, {"original": ("sync", "create", "/a", "/b")})
    memory = _MemoryProvenance(monkeypatch, raw)
    monkeypatch.setattr(provenance, "MAX_RECORDS", 1)
    monkeypatch.setattr(provenance, "MAX_STORE_BYTES", len(raw))
    capacity = memory.store.capacity()
    assert capacity.record_count == capacity.max_records == 1
    assert capacity.file_bytes == capacity.max_store_bytes == len(raw)
    assert capacity.is_near_limit and capacity.is_full
    with pytest.raises(ProvenanceStoreError, match="full"):
        memory.store.record("new", ("sync", "create", "/x", "/y"))
    assert memory.raw == raw and not memory.stage_started and memory.replaces == 0
