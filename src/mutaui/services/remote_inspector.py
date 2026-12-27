"""Opt-in, bounded, read-only SSH/SFTP conflict-file inspection."""

from __future__ import annotations

import base64
import codecs
import contextlib
import hashlib
import importlib
import math
import os
import posixpath
import stat
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any, Protocol, TypeVar
from uuid import uuid4


class RemoteInspectionError(ValueError):
    """Raised when remote conflict inspection cannot stay within its trust scope."""


class RemoteInspectionCancelled(RemoteInspectionError):
    """The caller cancelled inspection before receiving a verified copy."""


class RemoteInspectionTimeout(RemoteInspectionError):
    """The complete inspection exceeded its wall-clock budget."""


_T = TypeVar("_T")


class _InspectionBudget:
    def __init__(self, timeout: float, cancel_event: threading.Event | None) -> None:
        self.deadline = time.monotonic() + timeout
        self.cancel_event = cancel_event
        self.stopped = threading.Event()
        self.lock = threading.Lock()
        self.resources: list[Any] = []
        self.channel: Any = None

    def remaining(self) -> float:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise RemoteInspectionCancelled("Remote inspection was cancelled.")
        remaining = self.deadline - time.monotonic()
        if self.stopped.is_set() or remaining <= 0:
            raise RemoteInspectionTimeout("Remote inspection exceeded its total time limit.")
        return remaining

    def register(self, resource: Any) -> None:
        with self.lock:
            self.resources.append(resource)
            stopped = self.stopped.is_set()
        if stopped:
            self._close_later(resource)
        self.remaining()

    def call(self, operation: Callable[[], _T]) -> _T:
        remaining = self.remaining()
        if self.channel is not None:
            self.channel.settimeout(remaining)
        result = operation()
        self.remaining()
        return result

    def acquire(self, operation: Callable[[], _T]) -> _T:
        remaining = self.remaining()
        if self.channel is not None:
            self.channel.settimeout(remaining)
        resource = operation()
        # Register a late-created handle before checking the deadline so that
        # cancellation can close it even when the acquisition itself stalled.
        self.register(resource)
        return resource

    @staticmethod
    def _close_later(resource: Any) -> None:
        def close() -> None:
            with contextlib.suppress(Exception):
                resource.close()

        threading.Thread(target=close, name="remote-inspection-close", daemon=True).start()

    def abort(self) -> None:
        with self.lock:
            self.stopped.set()
            resources = tuple(self.resources)
        # Closing one unresponsive SFTP handle must not delay transport shutdown.
        for resource in resources:
            self._close_later(resource)


def _same_remote_metadata(first: Any, second: Any) -> bool:
    return all(
        getattr(first, field, None) == getattr(second, field, None)
        for field in ("st_mode", "st_size", "st_mtime", "st_uid", "st_gid", "st_dev", "st_ino")
    )


class SFTPFile(Protocol):
    def read(self, size: int = -1) -> bytes: ...

    def close(self) -> None: ...


class SFTPClient(Protocol):
    def normalize(self, path: str) -> str: ...

    def lstat(self, path: str) -> Any: ...

    def open(self, path: str, mode: str) -> SFTPFile: ...

    def get_channel(self) -> Any: ...

    def close(self) -> None: ...


class SSHClient(Protocol):
    def load_host_keys(self, filename: str) -> None: ...

    def set_missing_host_key_policy(self, policy: object) -> None: ...

    def connect(self, hostname: str, **kwargs: object) -> None: ...

    def open_sftp(self) -> SFTPClient: ...

    def get_transport(self) -> Any: ...

    def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class RemoteInspectionRequest:
    hostname: str
    username: str
    endpoint_root: str
    relative_path: str
    known_hosts_path: Path
    private_key_path: Path
    port: int = 22
    max_bytes: int = 2 * 1024 * 1024
    timeout_seconds: float = 10.0
    audit_path: Path | None = None


@dataclass(slots=True)
class RemoteInspectionArtifact:
    local_path: Path
    remote_path: str
    size_bytes: int
    sha256: str
    is_text: bool
    modified_time: int | None
    host_key_sha256: str
    _temporary_directory: tempfile.TemporaryDirectory[str]

    @property
    def temporary_root(self) -> Path:
        return Path(self._temporary_directory.name)

    def close(self) -> None:
        self._temporary_directory.cleanup()

    def __enter__(self) -> RemoteInspectionArtifact:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


from mutaui.services.audit_retention import AuditRetentionError, safe_append_audit_record


def _append_audit(path: Path, record: dict[str, object]) -> None:
    try:
        safe_append_audit_record(path, record)
    except (AuditRetentionError, OSError) as exc:
        raise RemoteInspectionError("Remote inspection audit could not be persisted.") from exc


def _checked_path(endpoint_root: str, relative_path: str) -> tuple[str, tuple[str, ...]]:
    if (
        not endpoint_root.startswith("/")
        or "\x00" in endpoint_root
        or "\\" in endpoint_root
        or not relative_path
        or "\x00" in relative_path
        or "\\" in relative_path
    ):
        raise RemoteInspectionError(
            "A POSIX endpoint root and conflict-relative path are required."
        )
    relative = PurePosixPath(relative_path)
    if relative.is_absolute() or any(part in ("", ".", "..") for part in relative.parts):
        raise RemoteInspectionError("Remote conflict path must stay under its endpoint root.")
    if ".." in PurePosixPath(endpoint_root).parts:
        raise RemoteInspectionError("Remote endpoint root is invalid.")
    root = posixpath.normpath(endpoint_root)
    return root, relative.parts


class ParamikoRemoteInspector:
    """Read one regular conflict file using an explicit SSH key and known_hosts."""

    def __init__(self, client_factory: Callable[[], SSHClient] | None = None) -> None:
        self._client_factory = client_factory

    def inspect(
        self,
        request: RemoteInspectionRequest,
        *,
        consent: bool,
        cancel_event: threading.Event | None = None,
    ) -> RemoteInspectionArtifact:
        if not consent:
            raise RemoteInspectionError("Explicit consent is required before remote file access.")
        if (
            isinstance(request.timeout_seconds, bool)
            or not isinstance(request.timeout_seconds, (int, float))
            or not math.isfinite(request.timeout_seconds)
            or not (1 <= request.timeout_seconds <= 30)
        ):
            raise RemoteInspectionError(
                "Remote inspection timeout must be between 1 and 30 seconds."
            )
        budget = _InspectionBudget(request.timeout_seconds, cancel_event)
        budget.remaining()
        completed = threading.Event()
        outcome: list[RemoteInspectionArtifact | Exception] = []

        def inspect_in_worker() -> None:
            try:
                result: RemoteInspectionArtifact | Exception = self._inspect(request, budget=budget)
            except Exception as exc:
                result = exc
            with budget.lock:
                stopped = budget.stopped.is_set()
                if not stopped:
                    outcome.append(result)
                completed.set()
            if stopped and isinstance(result, RemoteInspectionArtifact):
                result.close()

        threading.Thread(target=inspect_in_worker, name="remote-inspection", daemon=True).start()
        try:
            while not completed.wait(min(0.02, budget.remaining())):
                budget.remaining()
            budget.remaining()
            result = outcome.pop()
            if isinstance(result, Exception):
                raise result
            return result
        except (RemoteInspectionCancelled, RemoteInspectionTimeout):
            budget.abort()
            with budget.lock:
                abandoned = outcome[0] if outcome else None
                outcome.clear()
            if isinstance(abandoned, RemoteInspectionArtifact):
                budget._close_later(abandoned)
            raise

    def _inspect(
        self, request: RemoteInspectionRequest, *, budget: _InspectionBudget
    ) -> RemoteInspectionArtifact:
        if type(request.port) is not int or not (1 <= request.port <= 65535):
            raise RemoteInspectionError("SSH port is outside the valid range.")
        if type(request.max_bytes) is not int or not (1 <= request.max_bytes <= 16 * 1024 * 1024):
            raise RemoteInspectionError("Remote file size limit must be between 1 byte and 16 MiB.")
        if not request.hostname or request.hostname.startswith("-") or not request.username:
            raise RemoteInspectionError("An explicit SSH host and username are required.")
        if request.audit_path is None:
            raise RemoteInspectionError("A local audit path is required before remote inspection.")
        audit_path = request.audit_path.expanduser().absolute()
        if audit_path.is_symlink() or (audit_path.exists() and not audit_path.is_file()):
            raise RemoteInspectionError(
                "Remote inspection audit path must be a regular local file."
            )
        if not audit_path.parent.is_dir():
            raise RemoteInspectionError("Remote inspection audit directory must already exist.")
        known_hosts = request.known_hosts_path.expanduser().absolute()
        private_key = request.private_key_path.expanduser().absolute()
        for path, label in ((known_hosts, "known_hosts"), (private_key, "private key")):
            if path.is_symlink() or not path.is_file():
                raise RemoteInspectionError(f"A regular local {label} file is required.")
        root, parts = _checked_path(request.endpoint_root, request.relative_path)
        target_hash = hashlib.sha256(
            f"{request.hostname}\0{root}\0{'/'.join(parts)}".encode()
        ).hexdigest()
        event_id = uuid4().hex
        audit_common = {
            "event_id": event_id,
            "host_sha256": hashlib.sha256(request.hostname.encode("utf-8")).hexdigest(),
            "remote_target_sha256": target_hash,
        }
        _append_audit(
            audit_path,
            {**audit_common, "phase": "prepared", "timestamp": datetime.now(UTC).isoformat()},
        )
        if self._client_factory is None:
            try:
                paramiko = importlib.import_module("paramiko")
            except ImportError as exc:
                _append_audit(
                    audit_path,
                    {
                        **audit_common,
                        "phase": "failed",
                        "timestamp": datetime.now(UTC).isoformat(),
                        "error_type": type(exc).__name__,
                    },
                )
                raise RemoteInspectionError(
                    "Remote inspection requires the optional Paramiko runtime dependency."
                ) from exc
            factory: Callable[[], SSHClient] = paramiko.SSHClient
            reject_policy: object = paramiko.RejectPolicy()
        else:
            factory = self._client_factory
            reject_policy = _RejectUnknownHostKey()

        client: SSHClient | None = None
        temporary_directory: tempfile.TemporaryDirectory[str] | None = None
        artifact: RemoteInspectionArtifact | None = None
        sftp: SFTPClient | None = None
        try:
            budget.remaining()
            client = factory()
            # Register the allocated client before local staging can block or fail.
            budget.register(client)
            temporary_directory = tempfile.TemporaryDirectory(prefix="mutaui-remote-inspect-")
            budget.call(lambda: client.load_host_keys(str(known_hosts)))
            budget.call(lambda: client.set_missing_host_key_policy(reject_policy))
            remaining = budget.remaining()
            client.connect(
                request.hostname,
                port=request.port,
                username=request.username,
                key_filename=str(private_key),
                allow_agent=False,
                look_for_keys=False,
                timeout=remaining,
                banner_timeout=remaining,
                auth_timeout=remaining,
                channel_timeout=remaining,
            )
            budget.remaining()
            transport = client.get_transport()
            if transport is None or not transport.is_active():
                raise RemoteInspectionError("SSH transport is not active.")
            host_key = transport.get_remote_server_key()
            host_key_fingerprint = (
                base64.b64encode(hashlib.sha256(host_key.asbytes()).digest())
                .decode("ascii")
                .rstrip("=")
            )
            transport.channel_timeout = budget.remaining()
            sftp = budget.acquire(client.open_sftp)
            budget.channel = sftp.get_channel()
            root_stat = budget.call(lambda: sftp.lstat(root))
            if stat.S_ISLNK(root_stat.st_mode) or not stat.S_ISDIR(root_stat.st_mode):
                raise RemoteInspectionError("Remote endpoint root must be a real directory.")
            canonical_root = posixpath.normpath(budget.call(lambda: sftp.normalize(root)))
            current = canonical_root
            for index, part in enumerate(parts):
                current = posixpath.join(current, part)
                metadata = budget.call(partial(sftp.lstat, current))
                if stat.S_ISLNK(metadata.st_mode):
                    raise RemoteInspectionError("Remote conflict path crosses a symbolic link.")
                if index < len(parts) - 1 and not stat.S_ISDIR(metadata.st_mode):
                    raise RemoteInspectionError("Remote conflict path has a non-directory parent.")
            normalized = posixpath.normpath(budget.call(lambda: sftp.normalize(current)))
            if posixpath.commonpath((canonical_root, normalized)) != canonical_root:
                raise RemoteInspectionError("Resolved remote path escaped the endpoint root.")
            metadata = budget.call(lambda: sftp.lstat(normalized))
            if not stat.S_ISREG(metadata.st_mode):
                raise RemoteInspectionError("Only a regular remote conflict file can be inspected.")
            if metadata.st_size < 0 or metadata.st_size > request.max_bytes:
                raise RemoteInspectionError(
                    "Remote conflict file exceeds the configured size limit."
                )

            local_path = Path(temporary_directory.name) / "remote-conflict-copy"
            digest = hashlib.sha256()
            total = 0
            is_text = True
            decoder = codecs.getincrementaldecoder("utf-8")("strict")
            remote_file = budget.acquire(partial(sftp.open, normalized, "rb"))
            try:
                opened_stat = getattr(remote_file, "stat", None)
                handle_metadata = budget.call(opened_stat) if callable(opened_stat) else None
                if callable(opened_stat) and not _same_remote_metadata(metadata, handle_metadata):
                    raise RemoteInspectionError(
                        "Opened remote conflict differs from inspected metadata."
                    )
                with local_path.open("xb") as output:
                    while True:
                        size = min(65536, request.max_bytes - total + 1)
                        chunk = budget.call(partial(remote_file.read, size))
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > request.max_bytes:
                            raise RemoteInspectionError(
                                "Remote conflict changed or exceeded the size limit during read."
                            )
                        digest.update(chunk)
                        if output.write(chunk) != len(chunk):
                            raise RemoteInspectionError(
                                "Local remote-inspection copy was not fully written."
                            )
                        if is_text:
                            if b"\x00" in chunk:
                                is_text = False
                            else:
                                try:
                                    decoder.decode(chunk, final=False)
                                except UnicodeDecodeError:
                                    is_text = False
                    output.flush()
                    os.fsync(output.fileno())
                if callable(opened_stat) and not _same_remote_metadata(
                    handle_metadata, budget.call(opened_stat)
                ):
                    raise RemoteInspectionError("Opened remote conflict changed during inspection.")
            finally:
                remote_file.close()
            local_path.chmod(stat.S_IREAD)
            if total != metadata.st_size:
                raise RemoteInspectionError("Remote conflict changed during inspection.")
            current_metadata = budget.call(lambda: sftp.lstat(normalized))
            if not _same_remote_metadata(current_metadata, metadata):
                raise RemoteInspectionError("Remote conflict metadata changed during inspection.")
            if is_text:
                try:
                    decoder.decode(b"", final=True)
                except UnicodeDecodeError:
                    is_text = False
            budget.remaining()
            artifact = RemoteInspectionArtifact(
                local_path,
                normalized,
                total,
                digest.hexdigest(),
                is_text,
                getattr(metadata, "st_mtime", None),
                host_key_fingerprint,
                temporary_directory,
            )
            _append_audit(
                audit_path,
                {
                    **audit_common,
                    "phase": "completed",
                    "timestamp": datetime.now(UTC).isoformat(),
                    "size_bytes": total,
                    "content_sha256": artifact.sha256,
                    "host_key_sha256": host_key_fingerprint,
                },
            )
            budget.remaining()
            return artifact
        except RemoteInspectionError as exc:
            if temporary_directory is not None:
                temporary_directory.cleanup()
            _append_audit(
                audit_path,
                {
                    **audit_common,
                    "phase": "failed",
                    "timestamp": datetime.now(UTC).isoformat(),
                    "error_type": type(exc).__name__,
                },
            )
            raise
        except Exception as exc:
            if temporary_directory is not None:
                temporary_directory.cleanup()
            _append_audit(
                audit_path,
                {
                    **audit_common,
                    "phase": "failed",
                    "timestamp": datetime.now(UTC).isoformat(),
                    "error_type": type(exc).__name__,
                },
            )
            raise RemoteInspectionError(
                f"Remote inspection failed safely: {type(exc).__name__}."
            ) from exc
        finally:
            if sftp is not None:
                with contextlib.suppress(Exception):
                    sftp.close()
            if client is not None:
                with contextlib.suppress(Exception):
                    client.close()


class _RejectUnknownHostKey:
    def missing_host_key(self, _client: object, hostname: str, _key: object) -> None:
        raise RemoteInspectionError(f"SSH host key for {hostname} is not trusted.")
