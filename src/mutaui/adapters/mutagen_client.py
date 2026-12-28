"""Mutagen CLI adapter. No shell, no hidden destructive commands."""

from __future__ import annotations

import hashlib
import json
import math
import os
import plistlib
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from xml.parsers.expat import ExpatError

import psutil

from mutaui.adapters.bounded_process import CommandOutputLimitError, run_bounded_command
from mutaui.adapters.private_files import read_private_bytes
from mutaui.domain.models import SYNC_ROOT_HALT_DETAILS
from mutaui.services.action_planner import (
    ActionPlan,
    ActionPlanner,
    ActionPlanningError,
    ActionRequest,
)
from mutaui.services.session_fingerprint import without_runtime_session_fields

SYNC_STATUS = {
    0: "Disconnected",
    1: SYNC_ROOT_HALT_DETAILS["1"],
    2: SYNC_ROOT_HALT_DETAILS["2"],
    3: SYNC_ROOT_HALT_DETAILS["3"],
    4: "Connecting ALPHA",
    5: "Connecting BETA",
    6: "Watching",
    7: "Scanning",
    8: "Waiting to retry",
    9: "Reconciling",
    10: "Staging to ALPHA",
    11: "Staging to BETA",
    12: "Saving",
    13: "Saving",
}
FORWARD_STATUS = {
    0: "Disconnected",
    1: "Connecting source",
    2: "Connecting destination",
    3: "Forwarding active",
}

_FORWARD_SOCKET_FLAGS = frozenset(
    f"--socket-{name}{endpoint}"
    for name in ("overwrite-mode", "owner", "group", "permission-mode")
    for endpoint in ("", "-source", "-destination")
)
_FORWARD_SOCKET_HELP_FLAG = re.compile(r"(?m)^\s*(--socket-[a-z0-9-]+)(?=[=\s]|$)")
_CREATED_SESSION_ID_RE = re.compile(
    r"(?:Created\s+session(?:\s+|:\s*)|Session\s+)([a-zA-Z0-9_\-]+)",
    re.IGNORECASE,
)
BULK_OPERATION_LIMIT = 500


def _endpoint_matches(session_endpoint: Any, requested_endpoint: str, kind: str = "sync") -> bool:
    if not requested_endpoint:
        return True
    actual = _endpoint_identity(session_endpoint, kind, native=True)
    requested = _endpoint_identity(requested_endpoint, kind, native=False)
    return actual is not None and actual == requested


def _endpoint_identity(endpoint: Any, kind: str, *, native: bool) -> tuple[Any, ...] | None:
    if isinstance(endpoint, Mapping):
        protocol = endpoint.get("protocol", 0)
        try:
            protocol = int(protocol)
        except (TypeError, ValueError):
            protocol = {"local": 0, "ssh": 1, "docker": 11}.get(str(protocol).lower(), -1)
        path = str(endpoint.get("path" if kind == "sync" else "endpoint", ""))
        host, user = str(endpoint.get("host", "")), str(endpoint.get("user", ""))
        port = endpoint.get("port", 0)
        if protocol == 0:
            return (
                ("local", _normalized_local_path(path))
                if kind == "sync"
                else ("local", _normalized_unix_endpoint(path))
            )
        if protocol == 1:
            try:
                port_value = int(port or 22)
            except (TypeError, ValueError):
                return None
            return ("ssh", host.strip("[]").casefold(), user, port_value, path)
        if protocol == 11:
            if kind == "sync" and path.startswith("/~"):
                path = path[1:]
            return ("docker", host, user, path)
        return None

    if not isinstance(endpoint, str):
        return None
    value = endpoint.strip()
    if value.startswith("docker://"):
        authority_path = value.removeprefix("docker://")
        authority, separator, path = authority_path.partition("/")
        if not separator:
            authority, separator, path = authority_path.partition(":")
        if not separator:
            return None
        user, at, host = authority.partition("@")
        if not at:
            user, host = "", authority
        if kind == "forward":
            if not host or not path:
                return None
        else:
            if not host:
                return None
            path = f"/{path}"
            if path.startswith("/~"):
                path = path[1:]
            if re.match(r"^/[A-Za-z]:[\\/]", path):
                path = path[1:]
        return ("docker", host, user, path)
    if value.startswith(("tcp:", "tcp4:", "tcp6:", "npipe:")):
        return ("local", value)
    if value.startswith("unix:"):
        return ("local", _normalized_unix_endpoint(value))
    if kind == "sync" and os.path.isabs(value):
        return ("local", _normalized_local_path(value))
    ssh_match = re.fullmatch(
        r"(?:(?P<user>[^@:/]+)@)?(?P<host>\[[^]]+\]|[^:/]+)"
        r"(?::(?P<port>\d+))?:(?P<path>.+)",
        value,
    )
    if ssh_match:
        return (
            "ssh",
            ssh_match.group("host").strip("[]").casefold(),
            ssh_match.group("user") or "",
            int(ssh_match.group("port") or 22),
            ssh_match.group("path"),
        )
    if kind == "sync":
        return ("local", _normalized_local_path(value))
    return ("local", value) if native else None


def _normalized_local_path(path: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(os.path.expanduser(path))))


def _normalized_unix_endpoint(value: str) -> str:
    if not value.startswith("unix:"):
        return value
    return f"unix:{_normalized_local_path(value.removeprefix('unix:'))}"


def _create_action_key(area: str, options: list[str]) -> str:
    replica_mode = area == "sync" and any(
        value in {"--mode=one-way-replica", "--sync-mode=one-way-replica"} for value in options
    )
    socket_overwrite = area == "forward" and any(
        re.fullmatch(r"--socket-overwrite-mode(?:-(?:source|destination))?=overwrite", value)
        for value in options
    )
    if replica_mode:
        return "sync_replica"
    if socket_overwrite:
        return "forward_socket_overwrite"
    return f"{area}_create"


def _create_endpoints(arguments: list[str]) -> tuple[str, str]:
    positional = [argument for argument in arguments[2:] if not argument.startswith("-")]
    if len(positional) != 2:
        raise MutagenError("Create preview must contain exactly two endpoints.")
    return positional[0], positional[1]


def session_preflight_fingerprint(sessions: list[dict[str, Any]]) -> str:
    """Fingerprint exact native rows for consent-to-execution freshness checks."""
    stable_rows = [without_runtime_session_fields(session) for session in sessions]
    canonical = json.dumps(
        sorted(stable_rows, key=lambda item: str(item.get("identifier", ""))),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def native_sync_startup_state(session: dict[str, Any], daemon_registration: str) -> str:
    """State under Mutagen's own persistent pause + Windows daemon registration.

    There is no separate per-session auto-run flag in Mutagen.
    """
    if session.get("paused"):
        return "paused"
    return "enabled" if daemon_registration == "registered" else "needs-registration"


class MutagenError(RuntimeError):
    pass


class MutagenCommandError(MutagenError):
    """Raised when Mutagen exits with a failure status."""


class MutagenCommandTimeout(MutagenError):
    """Raised when Mutagen does not return before its command timeout."""


class MutagenLaunchError(MutagenError):
    """Raised when the Mutagen process could not be started."""


def clean_executable(path: str) -> str:
    path = path.strip().strip('"')
    if not path:
        found = shutil.which("mutagen") or shutil.which("mutagen.exe")
        if found:
            return found
        for candidate in _known_mutagen_locations():
            if candidate.is_file():
                return str(candidate)
        return ""
    expanded = os.path.expandvars(os.path.expanduser(path))
    if os.path.isfile(expanded):
        return expanded
    found = shutil.which(expanded)
    return found or ""


def _known_mutagen_locations() -> tuple[Path, ...]:
    """Return bounded, conventional install locations without scanning user files."""
    home = Path.home()
    if sys.platform == "win32":
        candidates = [
            os.environ.get("PROGRAMFILES") or os.environ.get("ProgramFiles"),  # noqa: SIM112
            os.environ.get("PROGRAMW6432") or os.environ.get("ProgramW6432"),  # noqa: SIM112
        ]
        locations = [Path(root) / "Mutagen" / "mutagen.exe" for root in candidates if root]
        local_app_data = os.environ.get("LOCALAPPDATA") or os.environ.get("LocalAppData")  # noqa: SIM112
        if local_app_data:
            locations.append(Path(local_app_data) / "Programs" / "Mutagen" / "mutagen.exe")
        locations.append(home / "bin" / "mutagen.exe")
        return tuple(locations)
    if sys.platform == "darwin":
        return (
            Path("/opt/homebrew/bin/mutagen"),
            Path("/usr/local/bin/mutagen"),
            home / "bin" / "mutagen",
        )
    return (
        Path("/usr/local/bin/mutagen"),
        Path("/usr/bin/mutagen"),
        Path("/home/linuxbrew/.linuxbrew/bin/mutagen"),
        home / ".local" / "bin" / "mutagen",
        home / "bin" / "mutagen",
    )


@dataclass(frozen=True, slots=True)
class SessionListParseResult:
    """Validated session rows plus rejection metadata for M05 integrity checks."""

    sessions: list[dict[str, Any]]
    rejected_count: int = 0
    rejected_reasons: tuple[str, ...] = ()
    incomplete: bool = False


def validate_session_entry(item: object) -> str | None:
    """Return a short rejection reason for malformed rows or None when valid."""
    if not isinstance(item, dict):
        return "non_object"
    identifier = item.get("identifier")
    if not isinstance(identifier, str) or not identifier.strip():
        return "missing_identifier"
    if (
        len(identifier) > 256
        or identifier.startswith("-")
        or "\x00" in identifier
        or any(char.isspace() for char in identifier)
    ):
        return "invalid_identifier"
    if "name" in item and item["name"] is not None and not isinstance(item["name"], str):
        return "invalid_name"
    if "paused" in item and not isinstance(item["paused"], bool):
        return "invalid_paused"
    if "status" in item and item["status"] is not None:
        raw_status = item["status"]
        if isinstance(raw_status, bool) or not isinstance(raw_status, (int, str)):
            return "invalid_status"
    for endpoint_key in ("alpha", "beta", "source", "destination"):
        if (
            endpoint_key in item
            and item[endpoint_key] is not None
            and not isinstance(item[endpoint_key], dict)
        ):
            return "invalid_endpoint"
    from mutaui.adapters.session_validation import known_session_fields_problem

    return known_session_fields_problem(item)


def validate_session_rows(
    items: list[Any], *, allow_all_invalid_error: bool = False
) -> SessionListParseResult:
    """Separate valid session mappings from malformed rows without hiding corruption."""
    valid: list[dict[str, Any]] = []
    reasons: list[str] = []
    counts: dict[str, int] = {}
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("identifier"), str):
            identifier = item["identifier"]
            counts[identifier] = counts.get(identifier, 0) + 1
    for item in items:
        reason = validate_session_entry(item)
        if reason is None and counts[item["identifier"]] > 1:
            reason = "duplicate_identifier"
        if reason is None and isinstance(item, dict):
            valid.append(item)
        elif reason is not None:
            reasons.append(reason)
    if reasons and not valid and allow_all_invalid_error:
        raise MutagenError(
            "Mutagen returned malformed session entries instead of valid session objects."
        )
    return SessionListParseResult(
        sessions=valid,
        rejected_count=len(reasons),
        rejected_reasons=tuple(dict.fromkeys(reasons)),
        incomplete=bool(reasons),
    )


class _AmbiguousSessionJSON(ValueError):
    """Structurally ambiguous native JSON cannot authorize a session snapshot."""


def _unique_session_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _AmbiguousSessionJSON("duplicate object key")
        result[key] = value
    return result


def _finite_session_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise _AmbiguousSessionJSON("non-finite number")
    return number


def _reject_session_constant(_value: str) -> float:
    raise _AmbiguousSessionJSON("non-finite number")


def parse_sessions_checked(output: str) -> SessionListParseResult:
    """Parse and validate Mutagen Go-template JSON list output."""
    if len(output) > 16 * 1024 * 1024:
        raise MutagenError("Mutagen session response exceeds the 16 MiB limit.")
    try:
        payload = json.loads(
            output.strip(),
            object_pairs_hook=_unique_session_object,
            parse_float=_finite_session_float,
            parse_constant=_reject_session_constant,
        )
    except _AmbiguousSessionJSON as exc:
        raise MutagenError(
            "Mutagen returned ambiguous or non-finite session JSON; response is incomplete."
        ) from exc
    except (ValueError, RecursionError) as exc:
        raise MutagenError(
            "Mutagen did not return valid JSON. Check the Mutagen version and --template support."
        ) from exc
    if not isinstance(payload, list):
        raise MutagenError("Unexpected data structure in Mutagen response.")
    if len(payload) > 10000:
        raise MutagenError("Mutagen returned more than 10000 sessions; response is incomplete.")
    return validate_session_rows(payload, allow_all_invalid_error=True)


def parse_sessions(output: str) -> list[dict[str, Any]]:
    """JSON Go-template output; returns [] only for a genuinely empty daemon list."""
    return parse_sessions_checked(output).sessions


def endpoint_text(endpoint: Any, kind: str = "sync") -> str:
    """Reconstruct human-oriented endpoint address from exported model."""
    if not isinstance(endpoint, dict):
        return "—"
    protocol = endpoint.get("protocol", 0)
    path = str(endpoint.get("path" if kind == "sync" else "endpoint", ""))
    host = str(endpoint.get("host", ""))
    user = str(endpoint.get("user", ""))
    port = endpoint.get("port", 0)
    try:
        proto = int(protocol)
    except (TypeError, ValueError):
        proto = {"local": 0, "ssh": 1, "docker": 11}.get(str(protocol).lower(), 0)
    if proto == 1:
        who = (user + "@") if user else ""
        port_text = f":{port}" if port else ""
        return f"{who}{host}{port_text}:{path}"
    if proto == 11:
        authority = f"{user}@{host}" if user else host
        if kind == "forward":
            return f"docker://{authority}:{path}"
        if path.startswith("~") or re.match(r"^[A-Za-z]:[/\\]", path):
            path = f"/{path}"
        return f"docker://{authority}{path}"
    return path or "—"


def classify(session: dict[str, Any], kind: str) -> tuple[str, str]:
    if session.get("paused"):
        return "paused", "Paused"
    endpoints = (session.get("alpha") or {}, session.get("beta") or {})
    has_problems = any(
        endpoint.get(key)
        for endpoint in endpoints
        for key in (
            "scanProblems",
            "transitionProblems",
            "excludedScanProblems",
            "excludedTransitionProblems",
        )
    )
    if session.get("lastError") or (
        kind == "sync"
        and (session.get("conflicts") or session.get("excludedConflicts") or has_problems)
    ):
        return "error", "Needs attention"
    raw = session.get("status", 0)
    if isinstance(raw, str):
        text_status = raw.casefold()
        if kind == "sync":
            if text_status in {"watching"}:
                return "active", raw
            if text_status in {
                "scanning",
                "staging",
                "staging-alpha",
                "staging-beta",
                "transitioning",
                "saving",
                "reconciling",
                "connecting-alpha",
                "connecting-beta",
                "waiting-for-rescan",
            }:
                return ("error", raw) if text_status == "waiting-for-rescan" else ("busy", raw)
            if text_status.startswith("halted-"):
                return "error", SYNC_ROOT_HALT_DETAILS.get(text_status, raw)
            if text_status == "disconnected":
                return "idle", raw
        else:
            if text_status == "forwarding":
                return "active", raw
            if text_status in {"connecting-source", "connecting-destination"}:
                return "busy", raw
            if text_status == "disconnected":
                return "idle", raw
        if text_status == "connecting":
            return "busy", raw
        return "error", f"Unknown status: {raw}"
    try:
        status = int(raw)
    except (ValueError, TypeError):
        status = -1
    if kind == "sync":
        if status not in SYNC_STATUS:
            return "error", f"Unknown status: {raw}"
        text = SYNC_STATUS[status]
        if status in (1, 2, 3, 8):
            return "error", text
        return (
            "active"
            if status == 6
            else "busy"
            if status in (4, 5, 7, 9, 10, 11, 12, 13)
            else "idle",
            text,
        )
    if status not in FORWARD_STATUS:
        return "error", f"Unknown status: {raw}"
    text = FORWARD_STATUS[status]
    return ("active" if status == 3 else "busy" if status in (1, 2) else "idle", text)


def conflict_count(session: dict[str, Any]) -> int:
    return len(session.get("conflicts") or []) + int(session.get("excludedConflicts") or 0)


def problem_count(session: dict[str, Any]) -> int:
    total = 0
    for endpoint in (session.get("alpha") or {}, session.get("beta") or {}):
        for name in ("scanProblems", "transitionProblems"):
            total += len(endpoint.get(name) or [])
        for name in ("excludedScanProblems", "excludedTransitionProblems"):
            total += int(endpoint.get(name) or 0)
    return total


def human_bytes(number: float | int) -> str:
    number = float(number)
    if abs(number) < 1024:
        return f"{number:.0f} B"
    number /= 1024
    if abs(number) < 1024:
        return f"{number:.1f} KB"
    number /= 1024
    if abs(number) < 1024:
        return f"{number:.1f} MB"
    number /= 1024
    if abs(number) < 1024:
        return f"{number:.1f} GB"
    number /= 1024
    return f"{number:.1f} TB"


def classify_daemon_error(error: str) -> Literal["stopped", "unavailable"]:
    """Distinguish a confirmed stopped daemon from an unresponsive/unavailable CLI state."""
    lowered = error.casefold()
    if any(
        token in lowered
        for token in (
            "timed out",
            "timeout",
            "failed to launch",
            "permission denied",
            "access is denied",
            "not configured",
            "not found",
            "unreadable",
            "malformed",
            "did not return valid json",
            "unexpected data structure",
        )
    ):
        return "unavailable"
    if any(
        token in lowered
        for token in (
            "stopped",
            "not running",
            "unable to connect to daemon",
            "unable to connect",
            "connection refused",
            "no daemon",
            "daemon is unavailable",
        )
    ):
        return "stopped"
    return "unavailable" if lowered.strip() else "stopped"


@dataclass
class Snapshot:
    binary: str = ""
    daemon: bool = False
    sync: list[dict[str, Any]] = field(default_factory=list)
    forward: list[dict[str, Any]] = field(default_factory=list)
    cpu: float | None = None
    memory: int | None = None
    processes: int | None = None
    error: str = ""
    sessions_stale: bool = False
    version: str = ""
    registration: str = "unknown"
    registration_command: str = ""
    sync_observed_at: datetime | None = None
    forward_observed_at: datetime | None = None
    resource_observed_at: datetime | None = None
    command_durations: dict[str, float] = field(default_factory=dict)
    daemon_state: Literal["unconfigured", "running", "stopped", "unavailable", "checking"] = (
        "checking"
    )
    sync_status: Literal["fresh", "stale", "unavailable", "incomplete", "unknown"] = "unknown"
    forward_status: Literal["fresh", "stale", "unavailable", "incomplete", "unknown"] = "unknown"
    sync_error: str = ""
    forward_error: str = ""
    sync_incomplete_count: int = 0
    forward_incomplete_count: int = 0
    version_status: Literal["fresh", "cached", "unavailable", "invalid", "unknown"] = "unknown"
    version_error: str = ""
    last_contact_at: datetime | None = None
    # Internal observation clock for forwarding rates; not a wall-clock timestamp.
    forward_observed_monotonic: float | None = field(default=None, repr=False, compare=False)

    @classmethod
    def unobserved(cls, binary: str) -> Snapshot:
        """Initial UI scope before any CLI result; absence of a probe is not a stopped daemon."""
        snap = cls(binary=binary)
        if binary:
            snap.daemon_state = "checking"
            snap.sync_status = snap.forward_status = "unknown"
        return snap

    def __post_init__(self) -> None:
        lowered_error = self.error.casefold()
        if not self.forward_error and "forward" in lowered_error:
            self.forward_error = self.error
        if not self.sync_error and "sync" in lowered_error and "forward" not in lowered_error:
            self.sync_error = self.error
        if self.daemon_state == "checking":
            if not self.binary:
                self.daemon_state = "unconfigured"
            elif self.daemon:
                self.daemon_state = "running"
            elif self.error:
                self.daemon_state = classify_daemon_error(self.error)
            else:
                self.daemon_state = "stopped"
        if self.sync_status == "unknown":
            self.sync_status = self._infer_kind_status(
                incomplete_count=self.sync_incomplete_count,
                kind_error=self.sync_error,
                other_error=self.forward_error,
                observed_at=self.sync_observed_at,
                has_rows=bool(self.sync),
            )
        if self.forward_status == "unknown":
            self.forward_status = self._infer_kind_status(
                incomplete_count=self.forward_incomplete_count,
                kind_error=self.forward_error,
                other_error=self.sync_error,
                observed_at=self.forward_observed_at,
                has_rows=bool(self.forward),
            )
        if self.version_status == "unknown" and self.version:
            self.version_status = "fresh"
        if self.last_contact_at is None and self.daemon:
            self.last_contact_at = self.sync_observed_at or self.forward_observed_at

    def _infer_kind_status(
        self,
        *,
        incomplete_count: int,
        kind_error: str,
        other_error: str,
        observed_at: datetime | None,
        has_rows: bool,
    ) -> Literal["fresh", "stale", "unavailable", "incomplete"]:
        if incomplete_count > 0:
            return "incomplete"
        if kind_error or not self.daemon:
            return "stale" if observed_at is not None else "unavailable"
        if self.sessions_stale:
            if other_error and (has_rows or observed_at is not None):
                return "fresh"
            return "stale" if observed_at is not None or has_rows else "unavailable"
        return "fresh"


_MACOS_REGISTRATION_MAX_BYTES = 64 * 1024
_MACOS_REGISTRATION_FIELDS = {
    "Label", "ProgramArguments", "LimitLoadToSessionType", "KeepAlive",
}


class _UniqueRegistrationPlist(dict[str, Any]):
    def __setitem__(self, key: Any, value: Any) -> None:
        if key in self:
            raise ValueError("Duplicate registration property")
        super().__setitem__(key, value)


def _read_macos_registration(
    binary: str, *, include_identity: bool = False,
) -> tuple[str, str, str | None]:
    """Observe the native job and optionally bind the same bytes to a review."""
    try:
        plist_path = Path.home() / "Library" / "LaunchAgents" / "io.mutagen.mutagen.plist"
        payload = read_private_bytes(plist_path, limit=_MACOS_REGISTRATION_MAX_BYTES)
    except (OSError, RuntimeError, ValueError):
        return "unknown", "", None
    if payload is None:
        return "unregistered", str(plist_path), "absent" if include_identity else None
    identity = hashlib.sha256(payload).hexdigest() if include_identity else None
    try:
        document = plistlib.loads(payload, dict_type=_UniqueRegistrationPlist)
        if (
            not isinstance(document, dict)
            or set(document) != _MACOS_REGISTRATION_FIELDS
            or document["Label"] != "io.mutagen.mutagen"
            or document["LimitLoadToSessionType"] != "Aqua"
            or document["KeepAlive"] is not True
        ):
            return "unknown", "", identity
        arguments = document["ProgramArguments"]
        if (
            not isinstance(arguments, list)
            or len(arguments) != 3
            or not isinstance(arguments[0], str)
            or not os.path.isabs(arguments[0])
            or "\x00" in arguments[0]
            or arguments[1:] != ["daemon", "run"]
            or not binary
            or "\x00" in binary
        ):
            return "unknown", "", identity
        # Homebrew and other installations may expose a symlink to the
        # executable. Compare its resolved path, never a substring.
        if os.path.realpath(arguments[0]) == os.path.realpath(binary):
            return "registered", str(plist_path), identity
        return "other", str(plist_path), identity
    except (OSError, RuntimeError, plistlib.InvalidFileException, ExpatError, ValueError, TypeError):
        return "unknown", "", identity


def read_registration(binary: str) -> tuple[str, str]:
    r"""Official Windows daemon registration lives in HKCU\...\Run\Mutagen.

    macOS daemon registration lives in ~/Library/LaunchAgents/io.mutagen.mutagen.plist.
    Linux is unsupported by upstream Mutagen daemon register.
    No registry modifications are done here.
    """
    if sys.platform != "win32":
        if sys.platform == "darwin":
            status, command, _identity = _read_macos_registration(binary)
            return status, command
        return "unsupported", ""
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_READ,
        )
        with key:
            raw, _ = winreg.QueryValueEx(key, "Mutagen")
    except FileNotFoundError:
        return "unregistered", ""
    except OSError:
        return "unknown", ""
    if not isinstance(raw, str):
        return "unknown", ""
    expected = f'"{binary}" daemon start'
    if binary and os.path.normcase(raw.strip()) == os.path.normcase(expected):
        return "registered", raw
    return "other", raw


def create_plan_fingerprint(arguments: Sequence[str]) -> str:
    from mutaui.services.sync_configuration import compute_global_config_fingerprint

    cfg_hash, cfg_exists = compute_global_config_fingerprint()
    if cfg_hash == "unreadable":
        raise MutagenError(
            "Global Mutagen configuration is unreadable or unsafe; creation is blocked."
        )
    data = {
        "arguments": list(arguments),
        "global_config": cfg_hash,
        "global_config_exists": cfg_exists,
    }
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


class MutagenClient:
    _global_cli_launch_lock = threading.Lock()
    _global_cli_launch_count = 0

    def __init__(
        self,
        binary: str = "",
        *,
        action_planner: ActionPlanner | None = None,
        process_environment: Mapping[str, str] | None = None,
        readonly_cancel_event: threading.Event | None = None,
    ):
        self.binary = clean_executable(binary)
        # A disposable daemon must never require process-wide environment changes.
        self._process_environment = (
            dict(process_environment) if process_environment is not None else None
        )
        self._readonly_cancel_event = readonly_cancel_event
        self.action_planner = action_planner or ActionPlanner(now=time.monotonic)
        self.last_created_session: tuple[str, str, tuple[str, ...]] | None = None
        self._cli_launch_lock = threading.Lock()
        self._cli_launch_count = 0

    @classmethod
    def total_cli_launches(cls) -> int:
        """Total CLI executions across all client instances in this process."""
        with cls._global_cli_launch_lock:
            return cls._global_cli_launch_count

    @property
    def cli_launch_count(self) -> int:
        """Instance CLI launch counter."""
        with self._cli_launch_lock:
            return self._cli_launch_count

    @property
    def instance_cli_launch_count(self) -> int:
        with self._cli_launch_lock:
            return self._cli_launch_count

    def _record_cli_launch(self) -> None:
        with self._cli_launch_lock:
            self._cli_launch_count += 1
        with MutagenClient._global_cli_launch_lock:
            MutagenClient._global_cli_launch_count += 1

    @staticmethod
    def session_preflight_fingerprint(sessions: list[dict[str, Any]]) -> str:
        return session_preflight_fingerprint(sessions)

    def _daemon_target_id(self) -> str:
        executable = os.path.normcase(os.path.realpath(self.binary))
        digest = hashlib.sha256(executable.encode("utf-8", errors="replace")).hexdigest()[:16]
        return f"daemon:{digest}"

    def _daemon_state(self) -> bool | None:
        """Probe without autostart: True=running, False=stopped, None=unverified."""
        try:
            self.list_sessions("sync")
            return True
        except MutagenCommandError as exc:
            # Only a native exit reporting a known stopped-daemon condition
            # is negative evidence. A failed parse, timeout or launch is not.
            if str(exc).strip() and classify_daemon_error(str(exc)) == "stopped":
                return False
            return None
        except MutagenError:
            return None

    def _daemon_fingerprint(self, action: str, *, probe: bool = True) -> str:
        running: bool | str = "not-checked"
        if probe:
            observation = self._daemon_state()
            if observation is None:
                raise MutagenError(
                    "The daemon state could not be verified; refresh before retrying."
                )
            running = observation
        registration_identity = None
        if sys.platform == "darwin":
            registration, registration_command, registration_identity = _read_macos_registration(
                self.binary, include_identity=True
            )
            if registration_identity is None:
                raise MutagenError(
                    "macOS daemon registration could not be verified; review the LaunchAgent before trying again."
                )
        else:
            registration, registration_command = read_registration(self.binary)
        payload = {
            "binary": os.path.normcase(os.path.realpath(self.binary)),
            "action": action,
            "running": running,
            "registration": registration,
            "registration_command": registration_command,
        }
        if registration_identity is not None:
            payload["registration_identity"] = registration_identity
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    def prepare_daemon_plan(self, action: str) -> ActionPlan:
        return self.action_planner.prepare(self.preflight_daemon_request(action))

    def preflight_daemon_request(self, action: str) -> ActionRequest:
        """Observe daemon preconditions without acquiring a consent-plan lease."""
        allowed = {"start", "stop", "register", "unregister"}
        if action not in allowed:
            raise MutagenError("Invalid daemon command.")
        if (
            action in {"register", "unregister"}
            and sys.platform != "darwin"
            and read_registration(self.binary)[0] == "unsupported"
        ):
            raise MutagenError("Mutagen daemon registration is unsupported on this platform.")
        action_key = f"daemon_{action}"
        fingerprint = self._daemon_fingerprint(action)
        return ActionRequest(
            action=action_key,
            target_ids=(self._daemon_target_id(),),
            argv=("daemon", action),
            preflight_fingerprint=fingerprint,
            capabilities=(action_key,),
        )

    def _execute_planned_daemon(
        self,
        action: str,
        plan: ActionPlan | None,
        *,
        operator_consent: bool,
        timeout: int,
    ) -> str:
        planner = self.action_planner
        action_key = f"daemon_{action}"
        target_ids = (self._daemon_target_id(),)
        if (
            not operator_consent
            or plan is None
            or plan.state != "consented"
            or plan.action != action_key
            or plan.target_ids != target_ids
            or plan.argv != ("daemon", action)
        ):
            raise MutagenError("A consented exact daemon ActionPlan is required.")
        try:
            execution = planner.claim_execution(plan)
        except ActionPlanningError as exc:
            raise MutagenError(str(exc)) from exc
        plan = execution.plan
        try:
            fingerprint = self._daemon_fingerprint(action)
        except Exception:
            planner.cancel_execution(execution)
            raise
        if fingerprint != plan.preflight_fingerprint:
            planner.finish_execution(
                execution,
                verified_target_ids=(),
                outcome="daemon state changed after preview; refresh before retrying",
            )
            raise MutagenError("The daemon changed after its action preview; no command ran.")
        try:
            output = self.command(["daemon", action], timeout=timeout)
            if action in {"start", "stop"}:
                running = self._daemon_state()
                if running is None:
                    raise MutagenError(
                        "Native daemon post-check could not verify the current state."
                    )
                if action == "start" and running is not True:
                    raise MutagenError("Native post-check could not find the started daemon.")
                if action == "stop" and running is not False:
                    raise MutagenError("Native post-check found the daemon still running.")
            if action == "register" and read_registration(self.binary)[0] != "registered":
                raise MutagenError("Native post-check could not verify daemon registration.")
            if action == "unregister" and read_registration(self.binary)[0] != "unregistered":
                raise MutagenError("Native post-check could not verify registration removal.")
        except Exception:
            planner.finish_execution(
                execution,
                verified_target_ids=(),
                outcome="daemon result or native post-check is uncertain; refresh before retrying",
            )
            raise
        planner.finish_execution(
            execution,
            verified_target_ids=target_ids,
            outcome=f"native daemon {action} post-check passed",
        )
        return output

    def _planned_session_action(
        self,
        area: str,
        action: str,
        target_ids: list[str],
        arguments: list[str],
        *,
        expected_fingerprint: str,
        operator_consent: bool,
        timeout: int,
    ) -> str:
        planner = self.action_planner
        if not operator_consent:
            raise MutagenError("An explicit operator confirmation is required for this action.")
        current = self.list_sessions(area)
        by_id = {str(item.get("identifier") or ""): item for item in current}
        if len(by_id) != len(current):
            raise MutagenError("Native session list contains duplicate identifiers; refresh first.")
        selected = [by_id[target] for target in target_ids if target in by_id]
        if len(selected) != len(target_ids):
            raise MutagenError(
                "A selected exact session no longer exists; refresh before retrying."
            )
        action_key = f"{area}_{action}"
        current_fingerprint = self.session_preflight_fingerprint(selected)
        plan = planner.prepare(
            ActionRequest(
                action=action_key,
                target_ids=tuple(target_ids),
                argv=tuple(arguments),
                preflight_fingerprint=expected_fingerprint or current_fingerprint,
                capabilities=(action_key,),
            )
        )
        consented = planner.consent(
            plan.plan_id,
            consent=True,
            current_preflight_fingerprint=current_fingerprint,
        )
        if consented.state != "consented":
            raise MutagenError(
                "The selected session changed after its action preview; no command ran."
            )
        execution = planner.claim_execution(consented)
        try:
            output = self.command(arguments, timeout=timeout)
            after = self.list_sessions(area)
            after_by_id = {str(item.get("identifier") or ""): item for item in after}
            if len(after_by_id) != len(after):
                raise MutagenError("Native post-check contains duplicate session identifiers.")
            after_ids = set(after_by_id)
            if action == "terminate":
                still_present = [target for target in target_ids if target in after_ids]
                if still_present:
                    raise MutagenError(
                        f"Native post-check found terminated session still present: {', '.join(still_present)}"
                    )
            elif action == "pause":
                missing = [target for target in target_ids if target not in after_ids]
                if missing:
                    raise MutagenError(
                        f"Native post-check could not find paused session(s): {', '.join(missing)}"
                    )
                not_paused = [
                    target for target in target_ids if after_by_id[target].get("paused") is not True
                ]
                if not_paused:
                    raise MutagenError(
                        f"Native post-check did not confirm session(s) paused: {', '.join(not_paused)}"
                    )
            elif action == "resume":
                missing = [target for target in target_ids if target not in after_ids]
                if missing:
                    raise MutagenError(
                        f"Native post-check could not find resumed session(s): {', '.join(missing)}"
                    )
                still_paused = [
                    target
                    for target in target_ids
                    if after_by_id[target].get("paused") is not False
                ]
                if still_paused:
                    raise MutagenError(
                        f"Native post-check did not confirm session(s) resumed: {', '.join(still_paused)}"
                    )
            elif any(target not in after_ids for target in target_ids):
                raise MutagenError("Native post-check could not find every selected session.")
        except Exception:
            planner.finish_execution(
                execution,
                verified_target_ids=(),
                outcome="native result or post-check is uncertain; refresh before retrying",
            )
            raise
        if action == "flush":
            outcome = (
                "native flush cycle requested; remote completion depends on subsequent observation"
            )
        elif action == "reset":
            outcome = "native reset command executed; session state present"
        else:
            outcome = f"native exact-ID {action} post-check passed"
        planner.finish_execution(
            execution,
            verified_target_ids=target_ids,
            outcome=outcome,
        )
        return output

    def prepare_create_plan(
        self,
        area: str,
        options: list[str],
        *,
        backup_choice: str | None = None,
    ) -> ActionPlan:
        return self.action_planner.prepare(
            self.preflight_create_request(area, options, backup_choice=backup_choice)
        )

    def preflight_create_request(
        self,
        area: str,
        options: list[str],
        *,
        backup_choice: str | None = None,
    ) -> ActionRequest:
        """Check native creation capabilities without reserving a planner target.

        GUI callers run this potentially blocking phase in a worker, then
        recheck its exact command/configuration before preparing a consent plan.
        Abandoned preflight results therefore never leave a target locked.
        """
        if area not in {"sync", "forward"} or len(options) < 2:
            raise MutagenError("A supported create action needs two exact endpoints.")
        arguments = [area, "create", *options]
        if any(
            not isinstance(value, str)
            or not value
            or "\x00" in value
            or value.casefold() in {"--all", "--all=true"}
            for value in arguments
        ):
            raise MutagenError("Create preview contains an invalid or broad argument.")
        _create_endpoints(arguments)
        if area == "forward":
            self._verify_forward_socket_options(options)
        action_key = _create_action_key(area, options)
        digest = create_plan_fingerprint(arguments)
        target = f"create:{digest}"
        return ActionRequest(
            action=action_key,
            target_ids=(target,),
            argv=tuple(arguments),
            preflight_fingerprint=digest,
            capabilities=(action_key, "forward_create")
            if action_key == "forward_socket_overwrite"
            else (action_key,),
            backup_choice=backup_choice,
        )

    def _verify_forward_socket_options(self, options: list[str]) -> None:
        requested: set[str] = set()
        for option in options:
            if not option.startswith("--socket-"):
                continue
            flag, separator, value = option.partition("=")
            if flag not in _FORWARD_SOCKET_FLAGS:
                raise MutagenError(f"Unrecognized forwarding socket option: {flag}")
            if not separator or not value.strip() or any(char in value for char in "\r\n\x00"):
                raise MutagenError(f"Invalid value for forwarding socket option: {flag}")
            requested.add(flag)
        if not requested:
            return
        try:
            help_text = self.command(["forward", "create", "--help"], timeout=5, readonly=True)
        except MutagenError as exc:
            raise MutagenError(
                "Could not verify forwarding socket options against the installed Mutagen CLI; "
                "creation is blocked."
            ) from exc
        supported = set(_FORWARD_SOCKET_HELP_FLAG.findall(help_text))
        unsupported = sorted(requested - supported)
        if unsupported:
            raise MutagenError(
                "Forwarding socket options are not supported by the installed Mutagen: "
                + ", ".join(unsupported)
            )

    def consent_action_plan(
        self,
        plan: ActionPlan,
        *,
        consent: bool,
        typed_confirmation: str | None = None,
        backup_choice: str | None = None,
    ) -> ActionPlan:
        try:
            return self.action_planner.consent(
                plan.plan_id,
                consent=consent,
                current_preflight_fingerprint=plan.preflight_fingerprint,
                typed_confirmation=typed_confirmation,
                backup_choice=backup_choice,
            )
        except ActionPlanningError:
            self.action_planner.cancel(plan.plan_id)
            raise

    def _execute_planned_create(
        self,
        arguments: list[str],
        plan: ActionPlan | None,
        *,
        operator_consent: bool,
        timeout: int,
    ) -> str:
        planner = self.action_planner
        if not operator_consent or plan is None or plan.state != "consented":
            raise MutagenError("A consented create ActionPlan is required.")
        try:
            execution = planner.claim_execution(plan)
        except ActionPlanningError as exc:
            raise MutagenError(str(exc)) from exc
        plan = execution.plan
        self.last_created_session = None
        # Recompute the deterministic plan identity without creating a second lock.
        try:
            digest = create_plan_fingerprint(arguments)
            action_key = _create_action_key(arguments[0], arguments[2:])
            req_ep1, req_ep2 = _create_endpoints(arguments)
            if (
                plan.action != action_key
                or plan.argv != tuple(arguments)
                or plan.preflight_fingerprint != digest
                or plan.target_ids != (f"create:{digest}",)
            ):
                if plan.argv == tuple(arguments) and plan.action == action_key:
                    raise MutagenError(
                        "Global Mutagen configuration was modified after preflight plan was created; execution aborted."
                    )
                raise MutagenError("Create arguments do not match the consented ActionPlan.")
            before = self.list_sessions(arguments[0])
            before_ids = {str(item.get("identifier") or "") for item in before}
        except Exception:
            planner.cancel_execution(execution)
            raise
        try:
            output = self.command(arguments, timeout=timeout)
            after = self.list_sessions(arguments[0])
        except Exception:
            planner.finish_execution(
                execution,
                verified_target_ids=(),
                outcome="create outcome unknown; refresh native sessions before retrying",
            )
            raise
        created = [item for item in after if str(item.get("identifier") or "") not in before_ids]
        requested_name = next(
            (value.removeprefix("--name=") for value in arguments if value.startswith("--name=")),
            None,
        )
        if requested_name is not None:
            created = [item for item in created if item.get("name") == requested_name]

        cli_match = _CREATED_SESSION_ID_RE.search(output)
        cli_returned_id = cli_match.group(1).strip() if cli_match else None

        # Positional arguments after subcommands are target endpoints
        if cli_returned_id:
            # M07: Bind to exact ID returned by supported Mutagen CLI output
            matching_after = [
                item for item in after if str(item.get("identifier") or "") == cli_returned_id
            ]
            if not matching_after or cli_returned_id in before_ids:
                planner.finish_execution(
                    execution,
                    verified_target_ids=(),
                    outcome="created session ID returned by CLI not found in fresh native session list",
                )
                raise MutagenError(
                    "Created session identifier returned by CLI could not be verified in the observed session list."
                )
            created_item = matching_after[0]
        else:
            if (
                len(created) != 1
                or not isinstance(created[0].get("identifier"), str)
                or not created[0].get("identifier")
            ):
                planner.finish_execution(
                    execution,
                    verified_target_ids=(),
                    outcome="could not identify exactly one created session by native ID",
                )
                raise MutagenError(
                    "Create completed, but the new exact session ID could not be verified."
                )
            created_item = created[0]

        # A returned ID is not sufficient if its observed settings contradict
        # the explicitly reviewed creation request. Never publish provenance
        # for that receipt or try a compensating mutation automatically.
        if requested_name is not None and created_item.get("name") != requested_name:
            planner.finish_execution(
                execution,
                verified_target_ids=(),
                outcome="created session name does not match requested arguments; refresh before retrying",
            )
            raise MutagenError(
                "The create command may have created a session, but the requested name "
                "could not be verified. Refresh native sessions before retrying."
            )
        if "--paused" in arguments[2:] and created_item.get("paused") is not True:
            planner.finish_execution(
                execution,
                verified_target_ids=(),
                outcome="created session pause state unconfirmed; refresh before retrying",
            )
            raise MutagenError(
                "The create command may have created a session that is not confirmed paused. "
                "Refresh native sessions before retrying."
            )

        kind = arguments[0]
        ep1_actual = created_item.get("alpha" if kind == "sync" else "source")
        ep2_actual = created_item.get("beta" if kind == "sync" else "destination")
        if (not _endpoint_matches(ep1_actual, req_ep1, kind)) or (
            not _endpoint_matches(ep2_actual, req_ep2, kind)
        ):
            planner.finish_execution(
                execution,
                verified_target_ids=(),
                outcome="created session endpoints do not match requested arguments",
            )
            raise MutagenError("Created session endpoints do not match the requested targets.")

        created_identifier = str(created_item["identifier"])
        planner.finish_execution(
            execution,
            verified_target_ids=plan.target_ids,
            outcome=f"native post-check identified new session {created_identifier}",
        )
        self.last_created_session = (arguments[0], created_identifier, tuple(arguments))
        return output

    def command(
        self,
        args: list[str],
        *,
        timeout: int = 35,
        readonly: bool = False,
        env_overrides: dict[str, str] | None = None,
    ) -> str:
        if not self.binary:
            binary_name = "mutagen.exe" if sys.platform == "win32" else "mutagen"
            raise MutagenError(f"{binary_name} was not found. Please select it in Settings.")
        # PATH lookup may have been reconfigured; never use a shell command string.
        if not os.path.isfile(self.binary) and not shutil.which(self.binary):
            raise MutagenError(f"Mutagen executable not found: {self.binary}")
        env = (
            dict(self._process_environment)
            if self._process_environment is not None
            else os.environ.copy()
        )
        if readonly:
            env["MUTAGEN_DISABLE_AUTOSTART"] = "1"
        if env_overrides:
            if set(env_overrides) != {"MUTAGEN_DATA_DIRECTORY"}:
                raise MutagenError("Unsupported Mutagen environment override.")
            data_directory = env_overrides["MUTAGEN_DATA_DIRECTORY"]
            if not os.path.isabs(data_directory):
                raise MutagenError("Mutagen data directory must be an absolute path.")
            env["MUTAGEN_DATA_DIRECTORY"] = data_directory
        env["NO_COLOR"] = "1"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            result = run_bounded_command(
                [self.binary, *args],
                stdin=subprocess.DEVNULL,
                env=env,
                timeout=timeout,
                creationflags=creationflags,
                shell=False,
                cancel_event=self._readonly_cancel_event if readonly else None,
            )
        except CommandOutputLimitError as exc:
            self._record_cli_launch()
            raise MutagenCommandError(str(exc)) from exc
        except subprocess.TimeoutExpired as exc:
            self._record_cli_launch()
            raise MutagenCommandTimeout(
                f"Command timed out after {timeout} s. Check your connection and SSH authentication."
            ) from exc
        except OSError as exc:
            raise MutagenLaunchError(f"Failed to launch Mutagen: {exc}") from exc
        self._record_cli_launch()
        if result.returncode:
            detail = (result.stderr or result.stdout or f"Exit code: {result.returncode}").strip()
            raise MutagenCommandError(detail[:1600])
        return (result.stdout or "").strip()

    def list_sessions_checked(self, kind: str) -> SessionListParseResult:
        if kind not in ("sync", "forward"):
            raise ValueError("Unknown session type")
        return parse_sessions_checked(
            self.command([kind, "list", "--template", "{{ json . }}"], timeout=12, readonly=True)
        )

    def list_sessions(self, kind: str) -> list[dict[str, Any]]:
        result = self.list_sessions_checked(kind)
        if result.incomplete:
            raise MutagenError("Native session list is incomplete; refresh before retrying.")
        return result.sessions

    def execute(
        self,
        area: str,
        action: str,
        target: str = "",
        options: list[str] | None = None,
        *,
        operator_consent: bool = False,
        expected_preflight_fingerprint: str = "",
        action_plan: ActionPlan | None = None,
    ) -> str:
        allowed = {
            "daemon": {"start", "stop", "register", "unregister"},
            "sync": {"create", "pause", "resume", "flush", "reset", "terminate"},
            "forward": {"create", "pause", "resume", "terminate"},
        }
        if action not in allowed.get(area, set()):
            raise MutagenError("Invalid command.")
        if area == "daemon" and (target or options):
            raise MutagenError("Daemon actions do not accept session targets or options.")
        arguments = [area, action]
        if action == "create":
            if not options or len(options) < 2:
                raise MutagenError("Two endpoints are required to create a session.")
            arguments += options
        elif area in ("sync", "forward") and not target:
            raise MutagenError(
                "You must select a specific session; bulk operations are not allowed."
            )
        elif target:
            # Accept only explicit identifier from session list, not raw CLI flags.
            if target.startswith("-"):
                raise MutagenError("Invalid session identifier.")
            arguments.append(target)
        timeout = 120 if action in {"create", "flush", "reset"} else 40
        if area in {"sync", "forward"} and action != "create":
            return self._planned_session_action(
                area,
                action,
                [target],
                arguments,
                expected_fingerprint=expected_preflight_fingerprint,
                operator_consent=operator_consent,
                timeout=timeout,
            )
        if area == "daemon":
            return self._execute_planned_daemon(
                action,
                action_plan,
                operator_consent=operator_consent,
                timeout=timeout,
            )
        if not operator_consent:
            raise MutagenError("An explicit operator confirmation is required for this action.")
        return self._execute_planned_create(
            arguments,
            action_plan,
            operator_consent=operator_consent,
            timeout=timeout,
        )

    def execute_many(
        self,
        area: str,
        action: str,
        targets: list[str],
        *,
        operator_consent: bool = False,
        expected_preflight_fingerprint: str = "",
    ) -> str:
        """Run an explicit bulk selection. Never use --all or shell expansion.

        The application itself confirms the scope before calling this method.
        """
        allowed = {
            "sync": {"pause", "resume", "flush", "reset", "terminate"},
            "forward": {"pause", "resume", "terminate"},
        }
        if action not in allowed.get(area, set()):
            raise MutagenError("Bulk action is not allowed.")
        if not targets or len(targets) > BULK_OPERATION_LIMIT:
            raise MutagenError(f"Select between 1 and {BULK_OPERATION_LIMIT} specific sessions.")
        if any(
            not isinstance(t, str)
            or not t.strip()
            or t.startswith("-")
            or any(c.isspace() for c in t)
            for t in targets
        ):
            raise MutagenError("Invalid session identifier.")
        unique = list(dict.fromkeys(targets))
        args = [area, action]
        if area == "sync" and action == "flush":
            # Force a cycle without holding the GUI action queue until every
            # remote endpoint finishes synchronizing.
            args.append("--skip-wait")
        args.extend(unique)
        return self._planned_session_action(
            area,
            action,
            unique,
            args,
            expected_fingerprint=expected_preflight_fingerprint,
            operator_consent=operator_consent,
            timeout=120 if action in ("reset", "flush") else 60,
        )

    def get_version(self) -> str:
        return self.command(["version"], timeout=8, readonly=True)


class ProcessSampler:
    """Aggregate observed local Mutagen processes, without inventing missing metrics.

    Disk counters measure process I/O reported by the OS, not necessarily
    physical disk throughput. CPU percentage can exceed 100 on multi-core PCs.
    """

    def __init__(self) -> None:
        self._previous: dict[
            int, tuple[float, float, float | None, int | None, int | None]
        ] = {}
        self.last_processes: list[dict[str, Any]] = []
        self._gui_process = psutil.Process(os.getpid())
        self._gui_cpu_ready = False

    def sample_detailed(self) -> dict[str, float | int | None]:
        import time

        def measured_number(value: object) -> float | None:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            try:
                number = float(value)
                return number if math.isfinite(number) and number >= 0 else None
            except (TypeError, ValueError, OverflowError):
                return None

        def measured_bytes(value: object) -> int | None:
            return value if type(value) is int and value >= 0 else None

        now = time.monotonic()
        current: dict[int, tuple[float, float, float | None, int | None, int | None]] = {}
        cpu = read_rate = write_rate = 0.0
        known_cpu = known_memory = known_read = known_write = known_count = True
        rss = count = 0
        details: list[dict[str, Any]] = []
        # Read only names for unrelated processes. Query the actual metrics only
        # for Mutagen matches; an inaccessible metric must not become zero.
        try:
            for process in psutil.process_iter(["pid", "name"]):
                raw_name = process.info.get("name")
                name = raw_name.lower() if isinstance(raw_name, str) else ""
                if name not in {"mutagen.exe", "mutagen", "mutagen-agent.exe", "mutagen-agent"}:
                    continue
                pid = getattr(process, "pid", None)
                try:
                    identity = measured_number(process.create_time())
                except psutil.NoSuchProcess:
                    continue
                except (psutil.Error, OSError, AttributeError, KeyError, TypeError, ValueError):
                    identity = None
                if identity is None or type(pid) is not int:
                    # An observed matching name without a stable identity is
                    # not a complete process inventory or aggregate sample.
                    known_cpu = known_memory = known_read = known_write = known_count = False
                    if type(pid) is int:
                        details.append({
                            "pid": pid, "name": name, "cpu": None, "memory": None,
                            "read_rate": None, "write_rate": None,
                        })
                    continue

                try:
                    times = process.cpu_times()
                    user = measured_number(times.user)
                    system = measured_number(times.system)
                    total_cpu = (
                        measured_number(user + system)
                        if user is not None and system is not None else None
                    )
                except (psutil.Error, OSError, AttributeError, KeyError, TypeError, ValueError):
                    total_cpu = None
                try:
                    io = getattr(process, "io_counters")()
                except (AttributeError, OSError, NotImplementedError, TypeError, psutil.Error):
                    io = None
                read_bytes = measured_bytes(getattr(io, "read_bytes", None))
                write_bytes = measured_bytes(getattr(io, "write_bytes", None))
                previous_cpu: float | None = None
                previous_read: float | None = None
                previous_write: float | None = None
                prev = self._previous.get(pid)
                if prev and prev[0] == identity and now > prev[1]:
                    elapsed = now - prev[1]
                    if total_cpu is not None and prev[2] is not None and total_cpu >= prev[2]:
                        previous_cpu = measured_number((total_cpu - prev[2]) / elapsed * 100)
                    if read_bytes is not None and prev[3] is not None and read_bytes >= prev[3]:
                        previous_read = measured_number((read_bytes - prev[3]) / elapsed)
                    if write_bytes is not None and prev[4] is not None and write_bytes >= prev[4]:
                        previous_write = measured_number((write_bytes - prev[4]) / elapsed)
                try:
                    memory_info = process.info.get("memory_info")
                    if memory_info is None:
                        memory_info = process.memory_info()
                    proc_memory = measured_bytes(getattr(memory_info, "rss", None))
                except (AttributeError, psutil.Error, OSError, TypeError, ValueError):
                    proc_memory = None
                # psutil caches creation time on a Process instance. Its
                # is_running() performs a fresh PID/creation identity check
                # before these observed metrics may own an aggregate or baseline.
                try:
                    identity_current = process.is_running() is True
                except (psutil.Error, OSError, AttributeError, KeyError, TypeError, ValueError):
                    identity_current = False
                if not identity_current:
                    known_cpu = known_memory = known_read = known_write = known_count = False
                    details.append({
                        "pid": pid, "name": name, "cpu": None, "memory": None,
                        "read_rate": None, "write_rate": None,
                    })
                    continue

                count += 1
                known_cpu = known_cpu and previous_cpu is not None
                known_read = known_read and previous_read is not None
                known_write = known_write and previous_write is not None
                known_memory = known_memory and proc_memory is not None
                if previous_cpu is not None:
                    cpu += previous_cpu
                if previous_read is not None:
                    read_rate += previous_read
                if previous_write is not None:
                    write_rate += previous_write
                if proc_memory is not None:
                    rss += proc_memory
                current[pid] = (identity, now, total_cpu, read_bytes, write_bytes)
                details.append({
                    "pid": pid, "name": name, "cpu": previous_cpu, "memory": proc_memory,
                    "read_rate": previous_read, "write_rate": previous_write,
                })
        except (
            psutil.Error, OSError, AttributeError, KeyError, TypeError, ValueError, OverflowError
        ):
            # An interrupted enumeration cannot prove an aggregate or zero.
            known_cpu = known_memory = known_read = known_write = known_count = False
        self._previous = current
        self.last_processes = sorted(
            details, key=lambda row: (row["cpu"] is not None, row["cpu"] or 0), reverse=True
        )
        # CPU percent without an earlier successful reading is just a baseline.
        # The GUI RAM observation is independent of CPU availability.
        try:
            gui_sample = measured_number(self._gui_process.cpu_percent(interval=None))
        except (psutil.Error, OSError, TypeError, ValueError):
            gui_sample = None
        gui_cpu = gui_sample if self._gui_cpu_ready else None
        self._gui_cpu_ready = gui_sample is not None
        try:
            gui_memory = measured_bytes(self._gui_process.memory_info().rss)
        except (AttributeError, psutil.Error, OSError, TypeError, ValueError):
            gui_memory = None
        return {
            "cpu": round(cpu, 2) if known_cpu and math.isfinite(cpu) else None,
            "memory": rss if known_memory else None,
            "processes": count if known_count else None,
            "read_rate": round(read_rate, 2) if known_read and math.isfinite(read_rate) else None,
            "write_rate": (
                round(write_rate, 2) if known_write and math.isfinite(write_rate) else None
            ),
            "gui_cpu": gui_cpu,
            "gui_memory": gui_memory,
        }

    def sample(self) -> tuple[float | None, int | None, int | None]:
        metrics = self.sample_detailed()
        cpu, memory, processes = metrics["cpu"], metrics["memory"], metrics["processes"]
        return (
            float(cpu) if cpu is not None else None,
            int(memory) if memory is not None else None,
            int(processes) if processes is not None else None,
        )


def example_snapshot() -> Snapshot:
    observed_at = datetime.now().astimezone()
    return Snapshot(
        binary=r"C:\Program Files\Mutagen\mutagen.exe",
        daemon=True,
        sync_observed_at=observed_at,
        forward_observed_at=observed_at,
        cpu=4.8,
        memory=126_877_696,
        processes=2,
        version="Mutagen version 0.18.1 (demo data)",
        sync=[
            dict(
                identifier="sync_demo_alpha",
                name="web-project",
                alpha=dict(
                    protocol=0,
                    path=r"C:\Projects\website",
                    connected=True,
                    files=12486,
                    directories=1380,
                    totalFileSize=482344112,
                ),
                beta=dict(
                    protocol=1,
                    host="dev.example.com",
                    user="deploy",
                    path="/var/www/app",
                    connected=True,
                    files=12486,
                ),
                paused=False,
                status=6,
                successfulCycles=1324,
            ),
            dict(
                identifier="sync_demo_beta",
                name="docker-api",
                alpha=dict(protocol=0, path=r"C:\Projects\backend", connected=True, files=3840),
                beta=dict(protocol=11, host="api", path="/app", connected=True),
                paused=False,
                status=11,
                successfulCycles=849,
            ),
            dict(
                identifier="sync_demo_gamma",
                name="assets-backup",
                alpha=dict(protocol=0, path=r"D:\Assets", connected=False),
                beta=dict(
                    protocol=1, host="storage.example.com", path="/srv/assets", connected=False
                ),
                paused=True,
                status=0,
            ),
        ],
        forward=[
            dict(
                identifier="fwrd_demo",
                name="database-tunnel",
                source=dict(protocol=0, endpoint="tcp:localhost:5432", connected=True),
                destination=dict(
                    protocol=1, host="db.example.com", endpoint="tcp:localhost:5432", connected=True
                ),
                paused=False,
                status=3,
                openConnections=2,
                totalConnections=118,
                totalOutboundData=1024000,
                totalInboundData=45126400,
            )
        ],
    )
