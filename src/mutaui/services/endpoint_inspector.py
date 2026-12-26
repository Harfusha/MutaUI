"""Read-only interpretation of endpoint state exported by *local* Mutagen daemon.

No sockets, SSH connections, remote commands, or helper services are created here.
The Mutagen CLI obtains this information through its existing daemon API.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mutaui.adapters.mutagen_client import classify, endpoint_text


@dataclass(frozen=True)
class EndpointView:
    side: str
    address: str
    connected: bool | None
    scanned: bool | None
    files: int | None
    directories: int | None
    symlinks: int | None
    total_file_size: int | None
    scan_problems: int | None
    transition_problems: int | None
    staging_path: str
    staging_bytes: int | None
    staging_expected_bytes: int | None
    staging_files: int | None
    staging_expected_files: int | None
    staging_percent: float | None
    staging_active: bool | None


def _nonnegative(value: Any) -> int | None:
    # Native exported counters are uint64; never turn a malformed value into zero.
    return value if type(value) is int and 0 <= value <= 2**64 - 1 else None


def _problems(
    endpoint: dict[str, Any], name: str, *, infer_zero: bool, allow_omissions: bool
) -> int | None:
    excluded_name = "excluded" + name[0].upper() + name[1:]
    if name not in endpoint and excluded_name not in endpoint:
        return 0 if infer_zero else None
    if not allow_omissions and (name not in endpoint or excluded_name not in endpoint):
        return None
    entries = endpoint.get(name, [])
    excluded = _nonnegative(endpoint.get(excluded_name, 0))
    if (
        not isinstance(entries, list)
        or any(not isinstance(item, dict) for item in entries)
        or excluded is None
        or (excluded > 0 and not entries)
    ):
        return None
    return len(entries) + excluded


def endpoint_view(
    endpoint: dict[str, Any] | None,
    side: str,
    kind: str = "sync",
    *,
    demo: bool = False,
) -> EndpointView:
    endpoint = endpoint if isinstance(endpoint, dict) else {}
    connected_value = endpoint.get("connected")
    connected = connected_value if type(connected_value) is bool else None
    is_sync = kind == "sync"

    # Mutagen 0.18.1 exports the embedded EndpointState iff connected.
    # Scanned is an explicit boolean in that state; only then do omitted
    # uint64 counters represent zero rather than an unavailable observation.
    scanned_value = endpoint.get("scanned")
    state_known = is_sync and connected is True and type(scanned_value) is bool
    state_available = state_known or (is_sync and demo and connected is True)
    scanned = scanned_value if state_available and type(scanned_value) is bool else None
    have_scan = state_known and scanned is True
    protocol = endpoint.get("protocol")
    path = endpoint.get("path")
    host = endpoint.get("host")
    native_identity = (
        type(protocol) is int
        and protocol in {0, 1, 11}
        and isinstance(path, str)
        and bool(path)
        and "\0" not in path
        and (
            protocol == 0
            or (isinstance(host, str) and bool(host) and "\0" not in host)
        )
    )
    native_state = state_known and native_identity
    infer_scan_zero = have_scan and native_identity

    def scan_count(name: str) -> int | None:
        if not (have_scan or (state_available and demo)):
            return None
        if name not in endpoint:
            return 0 if infer_scan_zero else None
        return _nonnegative(endpoint[name])

    staging = endpoint.get("stagingProgress")
    staging_active: bool | None = None
    received = expected = received_files = expected_files = None
    staging_path = ""
    progress = None
    if state_available:
        if "stagingProgress" not in endpoint:
            if native_state or demo:
                staging_active = False
        elif isinstance(staging, dict) and staging:
            # ReceiverState is non-nil only while staging. Its counters are
            # explicit fields, so a missing counter is not a measured zero.
            staging_active = True
            path = staging.get("path")
            staging_path = path if isinstance(path, str) else ""
            received = _nonnegative(staging.get("receivedSize"))
            expected = _nonnegative(staging.get("expectedSize"))
            received_files = _nonnegative(staging.get("receivedFiles"))
            expected_files = _nonnegative(staging.get("expectedFiles"))
            if expected and received is not None:
                progress = max(0.0, min(100.0, 100.0 * received / expected))
            elif expected_files and received_files is not None:
                progress = max(0.0, min(100.0, 100.0 * received_files / expected_files))

    return EndpointView(
        side=side,
        address=endpoint_text(endpoint, kind),
        connected=connected,
        scanned=scanned,
        files=scan_count("files"),
        directories=scan_count("directories"),
        symlinks=scan_count("symbolicLinks"),
        total_file_size=scan_count("totalFileSize"),
        scan_problems=(
            _problems(
                endpoint, "scanProblems", infer_zero=infer_scan_zero,
                allow_omissions=native_state or demo,
            )
            if state_available else None
        ) if is_sync else 0,
        transition_problems=(
            _problems(
                endpoint, "transitionProblems", infer_zero=infer_scan_zero,
                allow_omissions=native_state or demo,
            )
            if state_available else None
        ) if is_sync else 0,
        staging_path=staging_path,
        staging_bytes=received,
        staging_expected_bytes=expected,
        staging_files=received_files,
        staging_expected_files=expected_files,
        staging_percent=progress,
        staging_active=staging_active,
    )


def session_views(
    session: dict[str, Any], kind: str, *, demo: bool = False
) -> tuple[EndpointView, EndpointView]:
    if kind == "sync":
        return endpoint_view(session.get("alpha"), "ALPHA", kind, demo=demo), endpoint_view(
            session.get("beta"), "BETA", kind, demo=demo
        )
    if kind == "forward":
        return endpoint_view(session.get("source"), "SOURCE", kind, demo=demo), endpoint_view(
            session.get("destination"), "DESTINATION", kind, demo=demo
        )
    raise ValueError("Unknown session type")


def summary(session: dict[str, Any], kind: str, *, demo: bool = False) -> dict[str, Any]:
    left, right = session_views(session, kind, demo=demo)
    state, text = classify(session, kind)
    base = {
        "name": str(session.get("name") or session.get("identifier") or "Session"),
        "identifier": str(session.get("identifier") or ""),
        "state": state,
        "state_text": text,
        "paused": bool(session.get("paused")),
        "last_error": str(session.get("lastError") or ""),
        "left": left,
        "right": right,
        "kind": kind,
    }
    if kind == "sync":
        base.update(
            successful_cycles=_nonnegative(session.get("successfulCycles")) or 0,
            conflicts=len(session.get("conflicts") or [])
            + (_nonnegative(session.get("excludedConflicts")) or 0),
        )
    else:
        base.update(
            open_connections=_nonnegative(session.get("openConnections")) or 0,
            total_connections=_nonnegative(session.get("totalConnections")) or 0,
            total_inbound_data=_nonnegative(session.get("totalInboundData")) or 0,
            total_outbound_data=_nonnegative(session.get("totalOutboundData")) or 0,
        )
    return base
