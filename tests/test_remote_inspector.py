import json
import stat
import threading
import time
from io import BytesIO
from types import SimpleNamespace

import pytest

from mutaui.services.remote_inspector import (
    ParamikoRemoteInspector,
    RemoteInspectionCancelled,
    RemoteInspectionError,
    RemoteInspectionRequest,
    RemoteInspectionTimeout,
)


class FakeSFTP:
    def __init__(self, payload=b"remote contents", *, link_path=None, grow=False):
        self.payload = payload
        self.link_path = link_path
        self.grow = grow
        self.opened = []
        self.stat_count = 0

    def normalize(self, path):
        import posixpath

        return posixpath.normpath(path)

    def lstat(self, path):
        if path == self.link_path:
            return SimpleNamespace(st_mode=stat.S_IFLNK, st_size=0, st_mtime=10)
        is_dir = path in {"/srv", "/srv/sub"}
        size = len(self.payload)
        self.stat_count += 1
        if self.grow and self.stat_count >= 4:
            size += 1
        return SimpleNamespace(
            st_mode=stat.S_IFDIR if is_dir else stat.S_IFREG | 0o600,
            st_size=0 if is_dir else size,
            st_mtime=10,
        )

    def open(self, path, mode):
        self.opened.append((path, mode))
        return BytesIO(self.payload)

    def get_channel(self):
        return SimpleNamespace(settimeout=lambda _value: None)

    def close(self):
        pass


class FakeClient:
    def __init__(self, sftp=None):
        self.sftp = sftp or FakeSFTP()
        self.calls = []
        self.policy = None

    def load_host_keys(self, filename):
        self.calls.append(("known_hosts", filename))

    def set_missing_host_key_policy(self, policy):
        self.policy = policy

    def connect(self, hostname, **kwargs):
        self.calls.append(("connect", hostname, kwargs))

    def get_transport(self):
        return SimpleNamespace(
            is_active=lambda: True,
            get_remote_server_key=lambda: SimpleNamespace(asbytes=lambda: b"host-key"),
        )

    def open_sftp(self):
        return self.sftp

    def close(self):
        self.calls.append(("closed",))


def _request(tmp_path, **changes):
    known_hosts = tmp_path / "known_hosts"
    private_key = tmp_path / "id_key"
    known_hosts.write_text("trusted host key", encoding="utf-8")
    private_key.write_text("private key placeholder", encoding="utf-8")
    values = {
        "hostname": "sync-host",
        "username": "tester",
        "endpoint_root": "/srv",
        "relative_path": "sub/file.txt",
        "known_hosts_path": known_hosts,
        "private_key_path": private_key,
        "audit_path": tmp_path / "remote-inspection.jsonl",
    }
    values.update(changes)
    return RemoteInspectionRequest(**values)


def test_remote_read_requires_explicit_opt_in_and_audit_before_network(tmp_path):
    client = FakeClient()
    inspector = ParamikoRemoteInspector(lambda: client)
    request = _request(tmp_path)

    with pytest.raises(RemoteInspectionError, match="Explicit consent"):
        inspector.inspect(request, consent=False)
    assert not client.calls
    assert not request.audit_path.exists()


def test_remote_read_uses_verified_host_key_bounded_read_and_private_temp_copy(tmp_path):
    client = FakeClient()
    request = _request(tmp_path)

    with ParamikoRemoteInspector(lambda: client).inspect(request, consent=True) as artifact:
        assert artifact.local_path.read_bytes() == b"remote contents"
        assert artifact.size_bytes == len(b"remote contents")
        assert artifact.remote_path == "/srv/sub/file.txt"
        assert artifact.host_key_sha256
        assert artifact.temporary_root == artifact.local_path.parent
        assert client.sftp.opened == [("/srv/sub/file.txt", "rb")]
        connect = next(call for call in client.calls if call[0] == "connect")
        assert connect[2]["allow_agent"] is False
        assert connect[2]["look_for_keys"] is False
        assert len(request.audit_path.read_text(encoding="utf-8").splitlines()) == 2
        assert "sub/file.txt" not in request.audit_path.read_text(encoding="utf-8")
        temp_path = artifact.local_path

    assert not temp_path.exists()
    events = [json.loads(line) for line in request.audit_path.read_text().splitlines()]
    assert [event["phase"] for event in events] == ["prepared", "completed"]


def test_remote_inspector_rejects_size_limit_traversal_symlink_and_untrusted_host(tmp_path):
    request = _request(tmp_path, max_bytes=4)
    client = FakeClient()
    with pytest.raises(RemoteInspectionError, match="size limit"):
        ParamikoRemoteInspector(lambda: client).inspect(request, consent=True)
    assert not client.sftp.opened

    with pytest.raises(RemoteInspectionError, match="stay under"):
        ParamikoRemoteInspector(lambda: FakeClient()).inspect(
            _request(tmp_path, relative_path="../secret"), consent=True
        )

    symlinked = FakeClient(FakeSFTP(link_path="/srv/sub"))
    with pytest.raises(RemoteInspectionError, match="symbolic link"):
        ParamikoRemoteInspector(lambda: symlinked).inspect(_request(tmp_path), consent=True)

    # The injected policy mirrors Paramiko RejectPolicy's fail-closed contract.
    from mutaui.services.remote_inspector import _RejectUnknownHostKey

    with pytest.raises(RemoteInspectionError, match="not trusted"):
        _RejectUnknownHostKey().missing_host_key(None, "unknown", None)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"port": True}, "port is outside"),
        ({"port": 65536}, "port is outside"),
        ({"max_bytes": 0}, "size limit must be"),
        ({"max_bytes": 16 * 1024 * 1024 + 1}, "size limit must be"),
        ({"timeout_seconds": True}, "timeout must be"),
        ({"timeout_seconds": float("nan")}, "timeout must be"),
        ({"timeout_seconds": 31}, "timeout must be"),
        ({"hostname": "-option"}, "explicit SSH host"),
        ({"username": ""}, "explicit SSH host"),
        ({"audit_path": None}, "local audit path"),
        ({"endpoint_root": "relative"}, "POSIX endpoint root"),
        ({"relative_path": "/absolute/file"}, "stay under"),
        ({"relative_path": "sub/../secret"}, "stay under"),
    ],
)
def test_remote_inspection_rejects_invalid_request_before_connect(tmp_path, changes, message):
    client = FakeClient()

    with pytest.raises(RemoteInspectionError, match=message):
        ParamikoRemoteInspector(lambda: client).inspect(_request(tmp_path, **changes), consent=True)

    assert not any(call[0] == "connect" for call in client.calls)


@pytest.mark.parametrize("endpoint_root", ["/srv/..", "/srv/../other", "/../etc"])
def test_remote_endpoint_root_rejects_parent_components(endpoint_root):
    from mutaui.services.remote_inspector import _checked_path

    with pytest.raises(RemoteInspectionError, match="endpoint root is invalid"):
        _checked_path(endpoint_root, "sub/file.txt")


def test_remote_inspector_rejects_inactive_transport_and_closes_client(tmp_path):
    class InactiveClient(FakeClient):
        def get_transport(self):
            return SimpleNamespace(is_active=lambda: False)

    client = InactiveClient()
    request = _request(tmp_path)

    with pytest.raises(RemoteInspectionError, match="transport is not active"):
        ParamikoRemoteInspector(lambda: client).inspect(request, consent=True)

    assert ("closed",) in client.calls
    events = [json.loads(line) for line in request.audit_path.read_text().splitlines()]
    assert [event["phase"] for event in events] == ["prepared", "failed"]


@pytest.mark.parametrize("field", ["known_hosts_path", "private_key_path"])
def test_remote_inspector_requires_existing_local_trust_files(tmp_path, field):
    client = FakeClient()
    request = _request(tmp_path, **{field: tmp_path / "missing-file"})

    with pytest.raises(RemoteInspectionError, match="regular local"):
        ParamikoRemoteInspector(lambda: client).inspect(request, consent=True)

    assert not client.calls


@pytest.mark.parametrize("audit_kind", ["directory", "missing_parent"])
def test_remote_inspector_requires_safe_existing_audit_parent(tmp_path, audit_kind):
    client = FakeClient()
    audit_path = (
        tmp_path / "audit-dir"
        if audit_kind == "directory"
        else tmp_path / "missing" / "audit.jsonl"
    )
    if audit_kind == "directory":
        audit_path.mkdir()
    request = _request(tmp_path, audit_path=audit_path)

    with pytest.raises(RemoteInspectionError, match="audit"):
        ParamikoRemoteInspector(lambda: client).inspect(request, consent=True)

    assert not client.calls


def test_remote_inspector_audit_write_failure_blocks_remote_access(tmp_path, monkeypatch):
    import mutaui.services.remote_inspector as remote_module

    client = FakeClient()
    request = _request(tmp_path)

    def fail_fsync(_fd):
        raise OSError("disk full")

    monkeypatch.setattr(remote_module.os, "fsync", fail_fsync)
    with pytest.raises(RemoteInspectionError, match="audit could not be persisted"):
        ParamikoRemoteInspector(lambda: client).inspect(request, consent=True)

    assert not client.calls


def test_remote_inspector_reports_missing_optional_paramiko_dependency(tmp_path, monkeypatch):
    import mutaui.services.remote_inspector as remote_module

    def missing_dependency(_name):
        raise ImportError("not installed")

    monkeypatch.setattr(remote_module.importlib, "import_module", missing_dependency)
    request = _request(tmp_path)

    with pytest.raises(RemoteInspectionError, match="optional Paramiko"):
        ParamikoRemoteInspector().inspect(request, consent=True)

    events = [json.loads(line) for line in request.audit_path.read_text().splitlines()]
    assert [event["phase"] for event in events] == ["prepared", "failed"]


@pytest.mark.parametrize(
    "failure", ["root_link", "root_file", "parent_file", "file_link", "file_dir"]
)
def test_remote_inspector_rejects_unsafe_remote_file_types(tmp_path, failure):
    class UnsafeSFTP(FakeSFTP):
        def lstat(self, path):
            if failure == "root_link" and path == "/srv":
                return SimpleNamespace(st_mode=stat.S_IFLNK, st_size=0, st_mtime=10)
            if failure == "root_file" and path == "/srv":
                return SimpleNamespace(st_mode=stat.S_IFREG, st_size=0, st_mtime=10)
            if failure == "parent_file" and path == "/srv/sub":
                return SimpleNamespace(st_mode=stat.S_IFREG, st_size=1, st_mtime=10)
            if failure == "file_link" and path == "/srv/sub/file.txt":
                return SimpleNamespace(st_mode=stat.S_IFLNK, st_size=0, st_mtime=10)
            if failure == "file_dir" and path == "/srv/sub/file.txt":
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_size=0, st_mtime=10)
            return super().lstat(path)

    client = FakeClient(UnsafeSFTP())
    request = _request(tmp_path)

    with pytest.raises(RemoteInspectionError):
        ParamikoRemoteInspector(lambda: client).inspect(request, consent=True)

    assert not client.sftp.opened
    assert ("closed",) in client.calls


def test_remote_inspector_rejects_server_normalization_outside_endpoint_root(tmp_path):
    class EscapingSFTP(FakeSFTP):
        def normalize(self, path):
            if path == "/srv":
                return "/srv"
            return "/outside/file.txt"

    client = FakeClient(EscapingSFTP())

    with pytest.raises(RemoteInspectionError, match="escaped the endpoint root"):
        ParamikoRemoteInspector(lambda: client).inspect(_request(tmp_path), consent=True)

    assert not client.sftp.opened


def test_remote_inspector_rejects_file_growth_during_bounded_read(tmp_path):
    class UnderreportingSFTP(FakeSFTP):
        def lstat(self, path):
            result = super().lstat(path)
            if path == "/srv/sub/file.txt":
                return SimpleNamespace(
                    st_mode=result.st_mode,
                    st_size=4,
                    st_mtime=result.st_mtime,
                )
            return result

    client = FakeClient(UnderreportingSFTP(payload=b"12345"))
    request = _request(tmp_path, max_bytes=4)

    with pytest.raises(RemoteInspectionError, match="during read"):
        ParamikoRemoteInspector(lambda: client).inspect(request, consent=True)

    assert client.sftp.opened
    assert ("closed",) in client.calls


def test_remote_inspector_rejects_size_and_metadata_changes_after_read(tmp_path):
    growing = FakeClient(FakeSFTP(payload=b"short", grow=True))
    with pytest.raises(RemoteInspectionError, match="changed during inspection"):
        ParamikoRemoteInspector(lambda: growing).inspect(_request(tmp_path), consent=True)

    class ChangingMetadata(FakeSFTP):
        def lstat(self, path):
            result = super().lstat(path)
            if path == "/srv/sub/file.txt" and self.stat_count >= 5:
                return SimpleNamespace(
                    st_mode=result.st_mode,
                    st_size=result.st_size,
                    st_mtime=result.st_mtime + 1,
                )
            return result

    changed = FakeClient(ChangingMetadata())
    request = _request(tmp_path, audit_path=tmp_path / "changed-audit.jsonl")
    with pytest.raises(RemoteInspectionError, match="metadata changed"):
        ParamikoRemoteInspector(lambda: changed).inspect(request, consent=True)


def test_remote_inspector_marks_binary_payload_and_cleans_up_on_connect_error(tmp_path):
    binary = FakeClient(FakeSFTP(payload=b"\xff\x00binary"))
    with ParamikoRemoteInspector(lambda: binary).inspect(
        _request(tmp_path), consent=True
    ) as artifact:
        assert not artifact.is_text

    class FailingClient(FakeClient):
        def connect(self, _hostname, **_kwargs):
            raise OSError("network unavailable")

    failing = FailingClient()
    request = _request(tmp_path, audit_path=tmp_path / "failed-audit.jsonl")
    with pytest.raises(RemoteInspectionError, match="failed safely: OSError"):
        ParamikoRemoteInspector(lambda: failing).inspect(request, consent=True)

    assert ("closed",) in failing.calls
    events = [json.loads(line) for line in request.audit_path.read_text().splitlines()]
    assert [event["phase"] for event in events] == ["prepared", "failed"]


def test_remote_inspector_uses_optional_paramiko_factory_when_injected_absent(
    tmp_path, monkeypatch
):
    import mutaui.services.remote_inspector as remote_module

    client = FakeClient()
    paramiko = SimpleNamespace(SSHClient=lambda: client, RejectPolicy=lambda: object())
    monkeypatch.setattr(remote_module.importlib, "import_module", lambda _name: paramiko)

    with ParamikoRemoteInspector().inspect(_request(tmp_path), consent=True) as artifact:
        assert artifact.size_bytes == len(b"remote contents")

    assert client.policy is not None


def test_remote_inspection_cancellation_before_start_performs_no_io(tmp_path):
    cancelled = threading.Event()
    cancelled.set()
    client = FakeClient()
    request = _request(tmp_path)
    with pytest.raises(RemoteInspectionCancelled):
        ParamikoRemoteInspector(lambda: client).inspect(
            request, consent=True, cancel_event=cancelled
        )
    assert not client.calls
    assert not request.audit_path.exists()


@pytest.mark.parametrize("completion", ["after_cancel", "before_cancel"])
def test_cancelled_remote_artifact_is_removed_on_either_side_of_worker_completion(
    tmp_path, monkeypatch, completion
):
    import tempfile
    from pathlib import Path

    from mutaui.services import remote_inspector as module

    cancelled, entered, released, cleaned = (threading.Event() for _ in range(4))
    directory = tempfile.TemporaryDirectory(prefix="cancelled-inspection-", dir=tmp_path)
    temporary_root = Path(directory.name)
    local = temporary_root / "copy.txt"
    local.write_bytes(b"private remote copy")

    class ObservedArtifact(module.RemoteInspectionArtifact):
        def close(self):
            super().close()
            cleaned.set()

    artifact = ObservedArtifact(
        local, "/srv/copy.txt", local.stat().st_size, "digest", True, 0, "host-key", directory
    )

    class ControlledInspector(ParamikoRemoteInspector):
        def _inspect(self, request, *, budget):
            entered.set()
            if completion == "after_cancel":
                assert released.wait(2)
            return artifact

    trigger = None
    if completion == "after_cancel":

        def cancel_started_worker():
            assert entered.wait(2)
            cancelled.set()

        trigger = threading.Thread(target=cancel_started_worker, daemon=True)
        trigger.start()
    else:

        class CompletedBeforeCallerResumes(threading.Thread):
            def start(self):
                super().start()
                if self.name == "remote-inspection":
                    self.join(2)
                    assert not self.is_alive()
                    cancelled.set()

        # Control only thread scheduling: the real worker and artifact cleanup
        # still run. This makes the result-handoff race deterministic, without SSH.
        monkeypatch.setattr(
            module,
            "threading",
            SimpleNamespace(
                Thread=CompletedBeforeCallerResumes,
                Event=threading.Event,
                Lock=threading.Lock,
            ),
        )
    try:
        try:
            with pytest.raises(RemoteInspectionCancelled):
                ControlledInspector().inspect(
                    _request(tmp_path), consent=True, cancel_event=cancelled
                )
        finally:
            released.set()
            if trigger is not None:
                trigger.join(2)
                assert not trigger.is_alive()
        assert cleaned.wait(2)
        assert not temporary_root.exists()
    finally:
        directory.cleanup()


@pytest.mark.parametrize("stage", ["connect", "channel"])
def test_remote_cancellation_closes_transport_during_setup(tmp_path, stage):
    cancelled, entered, released, finished = (threading.Event() for _ in range(4))
    closes_lock = threading.Lock()

    class BlockingClient(FakeClient):
        def __init__(self):
            super().__init__()
            self.closes = 0

        def connect(self, hostname, **kwargs):
            super().connect(hostname, **kwargs)
            if stage == "connect":
                entered.set()
                assert released.wait(5)

        def open_sftp(self):
            entered.set()
            assert released.wait(5)
            return self.sftp

        def close(self):
            super().close()
            released.set()
            with closes_lock:
                self.closes += 1
                if self.closes >= 2:
                    finished.set()

    def cancel_when_started():
        assert entered.wait(5)
        cancelled.set()

    client = BlockingClient()
    trigger = threading.Thread(target=cancel_when_started, daemon=True)
    trigger.start()
    request = _request(tmp_path)
    with pytest.raises(RemoteInspectionCancelled):
        ParamikoRemoteInspector(lambda: client).inspect(
            request, consent=True, cancel_event=cancelled
        )
    assert finished.wait(5)
    trigger.join(timeout=5)
    assert not client.sftp.opened
    assert [json.loads(row)["phase"] for row in request.audit_path.read_text().splitlines()] == [
        "prepared",
        "failed",
    ]


def test_total_deadline_returns_even_when_connection_ignores_close(tmp_path):
    connected = threading.Event()
    released = threading.Event()
    aborted = threading.Event()
    finished = threading.Event()

    class UnresponsiveClient(FakeClient):
        connection_thread: threading.Thread | None = None

        def connect(self, hostname, **kwargs):
            super().connect(hostname, **kwargs)
            self.connection_thread = threading.current_thread()
            connected.set()
            assert released.wait(3)

        def close(self):
            super().close()
            if threading.current_thread() is self.connection_thread:
                finished.set()
            else:
                aborted.set()

    client = UnresponsiveClient()
    request = _request(tmp_path, timeout_seconds=1)
    started = time.monotonic()
    try:
        with pytest.raises(RemoteInspectionTimeout, match="total time limit"):
            ParamikoRemoteInspector(lambda: client).inspect(request, consent=True)
        assert time.monotonic() - started < 1.8
        assert connected.is_set()
        assert aborted.wait(1)
        assert not finished.is_set()
        assert not released.is_set()
        assert not client.sftp.opened
    finally:
        released.set()
    assert finished.wait(2)
    assert not client.sftp.opened


def test_deadline_is_shared_by_all_remote_metadata_operations(tmp_path):
    closed = threading.Event()

    class SlowSFTP(FakeSFTP):
        def lstat(self, path):
            time.sleep(0.25)
            return super().lstat(path)

        def normalize(self, path):
            time.sleep(0.25)
            return super().normalize(path)

        def close(self):
            closed.set()

    client = FakeClient(SlowSFTP())
    started = time.monotonic()
    with pytest.raises(RemoteInspectionTimeout):
        ParamikoRemoteInspector(lambda: client).inspect(
            _request(tmp_path, timeout_seconds=1), consent=True
        )
    assert time.monotonic() - started < 1.8
    assert closed.wait(1)
    assert not client.sftp.opened


def test_remote_channel_timeouts_use_only_the_remaining_budget(tmp_path):
    timeouts = []
    timeout_budget = 10

    class ObservedSFTP(FakeSFTP):
        def get_channel(self):
            return SimpleNamespace(settimeout=timeouts.append)

    client = FakeClient(ObservedSFTP())
    with ParamikoRemoteInspector(lambda: client).inspect(
        _request(tmp_path, timeout_seconds=timeout_budget), consent=True
    ):
        pass
    connect = next(call for call in client.calls if call[0] == "connect")
    assert 0 < connect[2]["timeout"] <= timeout_budget
    assert timeouts and all(0 < value <= connect[2]["timeout"] for value in timeouts)
    assert timeouts == sorted(timeouts, reverse=True)


@pytest.mark.parametrize("changed_at", ["open", "after_read"])
def test_remote_open_handle_metadata_must_match_before_and_after_read(tmp_path, changed_at):
    class ChangedFile(BytesIO):
        stats = 0

        def stat(self):
            self.stats += 1
            return SimpleNamespace(
                st_mode=stat.S_IFREG | 0o600,
                st_size=len(b"remote contents"),
                st_mtime=11 if changed_at == "open" or self.stats > 1 else 10,
            )

    class ReplacedSFTP(FakeSFTP):
        def open(self, path, mode):
            self.opened.append((path, mode))
            return ChangedFile(self.payload)

    client = FakeClient(ReplacedSFTP())
    with pytest.raises(RemoteInspectionError, match="Opened remote conflict"):
        ParamikoRemoteInspector(lambda: client).inspect(_request(tmp_path), consent=True)
    assert ("closed",) in client.calls


class _SyntheticSetupPath:
    def __init__(self, value):
        self.value = value

    @property
    def parent(self):
        return self

    def expanduser(self):
        return self

    def absolute(self):
        return self

    def is_symlink(self):
        return False

    def exists(self):
        return False

    def is_file(self):
        return True

    def is_dir(self):
        return True

    def __str__(self):
        return self.value


def _setup_request():
    # Path methods and the audit sink are fake; no key, audit or temp file is read/written.
    return RemoteInspectionRequest(
        hostname="synthetic-host", username="synthetic-user", endpoint_root="/srv",
        relative_path="sub/file.txt", known_hosts_path=_SyntheticSetupPath("known"),
        private_key_path=_SyntheticSetupPath("key"), audit_path=_SyntheticSetupPath("audit"),
    )


def _setup_audit(monkeypatch, *, cancellation=None):
    import mutaui.services.remote_inspector as remote

    records = []
    failed = threading.Event()

    def audit(_path, record):
        records.append(dict(record))
        if record["phase"] == "prepared" and cancellation is not None:
            cancellation.set()
        if record["phase"] == "failed":
            failed.set()

    monkeypatch.setattr(remote, "_append_audit", audit)
    return remote, records, failed


def test_remote_client_factory_failure_is_typed_and_audited(monkeypatch):
    remote, records, _failed = _setup_audit(monkeypatch)
    allocations = []

    def factory():
        raise OSError("synthetic factory failure")

    monkeypatch.setattr(remote, "tempfile", SimpleNamespace(
        TemporaryDirectory=lambda **_kwargs: allocations.append("unexpected")
    ))
    with pytest.raises(RemoteInspectionError, match="failed safely: OSError"):
        ParamikoRemoteInspector(factory).inspect(_setup_request(), consent=True)
    assert allocations == []
    assert [r["phase"] for r in records] == ["prepared", "failed"]
    assert records[-1]["error_type"] == "OSError"


def test_remote_temp_allocation_failure_closes_client_and_records_failure(monkeypatch):
    remote, records, _failed = _setup_audit(monkeypatch)
    client = FakeClient()

    def fail_temp(**_kwargs):
        raise OSError("synthetic disk unavailable")

    monkeypatch.setattr(remote, "tempfile", SimpleNamespace(TemporaryDirectory=fail_temp))
    with pytest.raises(RemoteInspectionError, match="failed safely: OSError"):
        ParamikoRemoteInspector(lambda: client).inspect(_setup_request(), consent=True)
    assert client.calls == [("closed",)]
    assert [r["phase"] for r in records] == ["prepared", "failed"]
    assert records[-1]["error_type"] == "OSError"


def test_remote_cancel_during_temp_setup_closes_registered_client_before_stage_returns(monkeypatch):
    remote, records, failed = _setup_audit(monkeypatch)
    entered, release, closed, cleaned, cancelled = (threading.Event() for _ in range(5))

    class Client(FakeClient):
        def close(self):
            super().close()
            closed.set()

    client = Client()

    def blocking_temp(**_kwargs):
        entered.set()
        assert release.wait(5)
        return SimpleNamespace(cleanup=cleaned.set)

    monkeypatch.setattr(remote, "tempfile", SimpleNamespace(TemporaryDirectory=blocking_temp))

    def trigger_cancel():
        assert entered.wait(5)
        cancelled.set()

    trigger = threading.Thread(target=trigger_cancel, daemon=True)
    trigger.start()
    try:
        with pytest.raises(RemoteInspectionCancelled):
            ParamikoRemoteInspector(lambda: client).inspect(
                _setup_request(), consent=True, cancel_event=cancelled
            )
        assert closed.wait(0.5), "allocated client must close while local staging is still blocked"
        assert not release.is_set()
        assert not client.sftp.opened
    finally:
        release.set()
        trigger.join(2)
        assert failed.wait(2)
        assert cleaned.wait(2)
    assert [r["phase"] for r in records] == ["prepared", "failed"]
    assert records[-1]["error_type"] == "RemoteInspectionCancelled"
    assert all(call == ("closed",) for call in client.calls)


def test_remote_late_factory_result_is_registered_and_closed_without_local_stage(monkeypatch):
    remote, records, failed = _setup_audit(monkeypatch)
    entered, release, closed, cancelled = (threading.Event() for _ in range(4))
    allocations = []

    class Client(FakeClient):
        def close(self):
            super().close()
            closed.set()

    client = Client()

    def late_factory():
        entered.set()
        assert release.wait(5)
        return client

    monkeypatch.setattr(remote, "tempfile", SimpleNamespace(
        TemporaryDirectory=lambda **_kwargs: allocations.append("unexpected") or SimpleNamespace(cleanup=lambda: None)
    ))

    def trigger_cancel():
        assert entered.wait(5)
        cancelled.set()

    trigger = threading.Thread(target=trigger_cancel, daemon=True)
    trigger.start()
    try:
        with pytest.raises(RemoteInspectionCancelled):
            ParamikoRemoteInspector(late_factory).inspect(
                _setup_request(), consent=True, cancel_event=cancelled
            )
    finally:
        release.set()
        trigger.join(2)
        assert failed.wait(2)
        assert closed.wait(2)
    assert allocations == []
    assert all(call == ("closed",) for call in client.calls)
    assert [r["phase"] for r in records] == ["prepared", "failed"]


def test_remote_cancellation_after_prepared_audit_never_allocates_client(monkeypatch):
    cancelled = threading.Event()
    remote, records, failed = _setup_audit(monkeypatch, cancellation=cancelled)
    allocations = []

    def factory():
        allocations.append("client")
        return FakeClient()

    monkeypatch.setattr(remote, "tempfile", SimpleNamespace(
        TemporaryDirectory=lambda **_kwargs: allocations.append("stage")
    ))
    with pytest.raises(RemoteInspectionCancelled):
        ParamikoRemoteInspector(factory).inspect(
            _setup_request(), consent=True, cancel_event=cancelled
        )
    assert failed.wait(2)
    assert allocations == []
    assert [r["phase"] for r in records] == ["prepared", "failed"]


def test_remote_guarded_setup_retains_verified_success_and_artifact_cleanup(monkeypatch):
    remote, records, _failed = _setup_audit(monkeypatch)
    contents = {}
    cleaned = threading.Event()
    fake_payload = b"synthetic conflict copy"
    client = FakeClient(FakeSFTP(fake_payload))

    class MemoryCopyPath:
        def __init__(self, value):
            self.value = str(value)

        def __truediv__(self, name):
            return MemoryCopyPath(self.value + "/" + name)

        def open(self, mode):
            assert mode == "xb"
            destination = self.value

            class Output(BytesIO):
                def fileno(inner):
                    return 0

                def close(inner):
                    if not inner.closed:
                        contents[destination] = inner.getvalue()
                    super().close()

            return Output()

        def chmod(self, mode):
            assert mode == stat.S_IREAD

        def read_bytes(self):
            return contents[self.value]

    def cleanup():
        contents.clear()
        cleaned.set()

    monkeypatch.setattr(remote, "Path", MemoryCopyPath)
    monkeypatch.setattr(remote, "os", SimpleNamespace(fsync=lambda fd: None))
    monkeypatch.setattr(remote, "tempfile", SimpleNamespace(
        TemporaryDirectory=lambda **_kwargs: SimpleNamespace(name="synthetic-temp", cleanup=cleanup)
    ))
    with ParamikoRemoteInspector(lambda: client).inspect(_setup_request(), consent=True) as artifact:
        assert artifact.local_path.read_bytes() == fake_payload
        assert artifact.size_bytes == len(fake_payload)
        assert artifact.remote_path == "/srv/sub/file.txt"
        assert artifact.host_key_sha256
        assert artifact.is_text
        assert client.sftp.opened == [("/srv/sub/file.txt", "rb")]
        assert [r["phase"] for r in records] == ["prepared", "completed"]
        connect = next(call for call in client.calls if call[0] == "connect")
        assert connect[2]["allow_agent"] is False and connect[2]["look_for_keys"] is False
    assert cleaned.is_set() and contents == {}
    assert client.calls[-1] == ("closed",)


@pytest.mark.parametrize(
    ("payload", "is_text"),
    [
        (b"", True),
        (b"ordinary text", True),
        (b"a" * 65535 + "€".encode("utf-8"), True),
        (b"a" * 65534 + "😀".encode("utf-8") + b"\n", True),
        (b"a" * 65535 + b"\xe2\x82", False),
        (b"a" * 65535 + b"\xe2X", False),
        (b"text\x00but valid UTF-8", False),
        (b"\xff", False),
    ],
)
def test_remote_text_classification_streams_exact_verified_bytes(
    tmp_path, monkeypatch, payload, is_text
):
    import hashlib
    from pathlib import Path

    original_read_bytes = Path.read_bytes

    def no_local_reread(path):
        if path.name == "remote-conflict-copy":
            raise AssertionError("Inspection must not read the entire local copy again.")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", no_local_reread)
    client = FakeClient(FakeSFTP(payload))
    request = _request(tmp_path, max_bytes=max(1, len(payload)))
    with ParamikoRemoteInspector(lambda: client).inspect(request, consent=True) as artifact:
        assert artifact.is_text is is_text
        assert artifact.size_bytes == len(payload)
        assert artifact.sha256 == hashlib.sha256(payload).hexdigest()
        with artifact.local_path.open("rb") as copy:
            assert copy.read() == payload
        copied = artifact.local_path
    assert not copied.exists()
    events = [json.loads(line) for line in request.audit_path.read_text().splitlines()]
    assert [event["phase"] for event in events] == ["prepared", "completed"]


def test_remote_inspector_short_local_write_never_publishes_artifact(tmp_path, monkeypatch):
    from pathlib import Path

    original_open = Path.open
    copied = []

    class ShortWrite:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.stream.close()

        def write(self, data):
            return self.stream.write(data[:-1])

    def open_with_short_write(path, mode="r", *args, **kwargs):
        stream = original_open(path, mode, *args, **kwargs)
        if path.name == "remote-conflict-copy" and mode == "xb":
            copied.append(path)
            return ShortWrite(stream)
        return stream

    monkeypatch.setattr(Path, "open", open_with_short_write)

    client = FakeClient(FakeSFTP(b"synthetic text"))
    request = _request(tmp_path)
    with pytest.raises(RemoteInspectionError, match="not fully written"):
        ParamikoRemoteInspector(lambda: client).inspect(request, consent=True)
    assert copied and not copied[0].exists()
    assert ("closed",) in client.calls
    events = [json.loads(line) for line in request.audit_path.read_text().splitlines()]
    assert [event["phase"] for event in events] == ["prepared", "failed"]
