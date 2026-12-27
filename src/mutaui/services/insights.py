"""Privacy-conscious diagnostics, trend summaries and alert state machine.

No Qt dependency: this module can be tested without opening a UI.
"""

from __future__ import annotations

import ipaddress
import math
import os
import platform
import re
import sqlite3
import time
from array import array
from collections.abc import Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from mutaui.adapters.mutagen_client import classify, conflict_count, problem_count

SESSION_LOG_EVENT_LIMIT = 500
SESSION_LOG_LINE_LIMIT = 1200
MEASUREMENT_FIELDS = (
    "cpu",
    "memory",
    "read_rate",
    "write_rate",
    "forward_out_rate",
    "forward_in_rate",
)


def local_self_check(
    *,
    app_path: str | os.PathLike[str],
    settings_path: str | os.PathLike[str],
    history_path: str | os.PathLike[str],
    qt_version: str,
    mutagen_version: str,
) -> dict[str, Any]:
    """Check local app paths and runtime health without changing local or remote state."""
    app_file = os.fspath(app_path)
    settings_file = os.fspath(settings_path)
    app_exists = os.path.isfile(app_file)
    settings_parent_exists = os.path.isdir(os.path.dirname(settings_file))
    settings_parent_writable = settings_parent_exists and os.access(
        os.path.dirname(settings_file), os.W_OK
    )
    if os.fspath(history_path) == ":memory:":
        integrity = "in-memory database not checked"
        database_status = "warning"
    else:
        try:
            database_file = Path(history_path).resolve()
            if not database_file.is_file():
                raise FileNotFoundError
            database = sqlite3.connect(
                f"{database_file.as_uri()}?mode=ro",
                uri=True,
                timeout=5,
            )
            try:
                integrity = database.execute("PRAGMA integrity_check").fetchone()[0]
            finally:
                database.close()
            database_status = "ok" if integrity == "ok" else "error"
        except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
            integrity = "missing" if isinstance(exc, FileNotFoundError) else type(exc).__name__
            database_status = "error"
    return {
        "schema": "mutagen-control-self-check-v1",
        "checks": {
            "application_path": {
                "status": "ok" if app_exists else "warning",
                "detail": "found" if app_exists else "missing",
            },
            "settings_path": {
                "status": "ok" if settings_parent_writable else "warning",
                "detail": "directory writable"
                if settings_parent_writable
                else "directory unavailable or read-only",
            },
            "history_database": {
                "status": database_status,
                "detail": str(integrity),
            },
            "python": {"status": "ok", "detail": platform.python_version()},
            "qt": {
                "status": "ok" if qt_version else "warning",
                "detail": qt_version or "unavailable",
            },
            "mutagen_cli": {
                "status": "ok" if mutagen_version else "warning",
                "detail": mutagen_version or "unavailable",
            },
        },
        "remote_writes": False,
    }


def _measured_number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        numeric = float(value)
        return numeric if math.isfinite(numeric) else None
    except (ValueError, TypeError, OverflowError):
        return None


def measurement_summary(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Calculate statistics from raw samples, consuming a cursor only once."""
    # A packed double preserves the converted float exactly without retaining
    # every source row or boxing all six complete columns as Python objects.
    measurements = {field: array("d") for field in MEASUREMENT_FIELDS}
    latest: dict[str, float | None] = dict.fromkeys(MEASUREMENT_FIELDS)
    samples = 0
    for row in rows:
        samples += 1
        for field, column in measurements.items():
            value = _measured_number(row.get(field))
            latest[field] = value
            if value is not None:
                column.append(value)

    result: dict[str, Any] = {"samples": samples, "fields": {}}
    for field, column in measurements.items():
        values = sorted(column)
        if not values:
            result["fields"][field] = {
                "min": None,
                "avg": None,
                "p95": None,
                "max": None,
                "latest": None,
                "measured_samples": 0,
            }
            continue
        result["fields"][field] = {
            "min": values[0],
            "avg": sum(values) / len(values),
            "p95": values[min(len(values) - 1, math.ceil(0.95 * len(values)) - 1)],
            "max": values[-1],
            "latest": latest[field],
            "measured_samples": len(values),
        }
        del values  # Release this sorted column before allocating the next.
    return result

def state_transitions(
    previous: dict[tuple[str, str], str], current: dict[tuple[str, str], str]
) -> list[tuple[str, str, str, str]]:
    """Report meaningful transitions, not brief normal busy/active oscillations."""
    events = []
    for identity, state in current.items():
        old = previous.get(identity)
        if old is None or old == state:
            continue
        old_group = "working" if old in ("active", "busy") else old
        new_group = "working" if state in ("active", "busy") else state
        if old_group != new_group:
            events.append((*identity, old, state))
    return events


def _safe_age_seconds(value: Any, now: float) -> int | None:
    if not isinstance(value, datetime):
        return None
    try:
        return max(0, round(now - value.timestamp()))
    except (OverflowError, OSError, ValueError):
        return None


def _safe_version(value: Any) -> str:
    text = str(value or "")[:64]
    match = re.match(r"v?(\d+(?:\.\d+){0,3})", text)
    if match is None:
        return "unknown"
    version = match.group(1)
    try:
        ipaddress.IPv4Address(version)
    except ValueError:
        return version
    return "unknown"


def safe_diagnostic_report(
    snapshot: Any,
    *,
    now: float | None = None,
    application_version: str = "unknown",
    qt_version: str = "unknown",
    problem_codes: tuple[str, ...] | list[str] = (),
    build_id: str | None = None,
    recent_event_count: int = 0,
    event_count_capped: bool = False,
) -> dict[str, Any]:
    """Strict allow-list: excludes identifiers, names, paths, hosts, auth and errors.

    Unlike redaction of a raw snapshot, new upstream fields are excluded by
    default so future Mutagen versions won't accidentally leak secrets.
    """
    now = time.time() if now is None else now
    codes = sorted(
        {
            code
            for code in problem_codes
            if isinstance(code, str) and re.fullmatch(r"[a-z0-9_]{1,64}", code)
        }
    )
    if build_id is not None and not re.fullmatch(r"[0-9]{1,20}", build_id):
        build_id = None
    version = str(snapshot.version or "")
    version_match = re.search(r"(?:Mutagen version )?([0-9]+(?:\.[0-9]+){1,3})", version)
    os_name = platform.system()
    resource_observed = getattr(snapshot, "resource_observed_at", None) is not None
    cpu_percent = _measured_number(getattr(snapshot, "cpu", None)) if resource_observed else None
    memory_bytes = (
        _measured_number(getattr(snapshot, "memory", None)) if resource_observed else None
    )
    process_count = (
        _measured_number(getattr(snapshot, "processes", None)) if resource_observed else None
    )
    report: dict[str, Any] = {
        "schema": "mutagen-control-safe-diagnostics-v1",
        "timestamp_unix": round(now),
        "application_version": _safe_version(application_version),
        "runtime": {
            "os": os_name if os_name in {"Windows", "Linux", "Darwin"} else "Other",
            "os_release": "redacted",
            "python_version": _safe_version(platform.python_version()),
            "qt_version": _safe_version(qt_version),
        },
        "ci_build_id": build_id,
        "freshness": {
            "sessions_stale": bool(getattr(snapshot, "sessions_stale", True)),
            "sync_age_seconds": _safe_age_seconds(getattr(snapshot, "sync_observed_at", None), now),
            "forward_age_seconds": _safe_age_seconds(
                getattr(snapshot, "forward_observed_at", None), now
            ),
            "resource_age_seconds": _safe_age_seconds(
                getattr(snapshot, "resource_observed_at", None), now
            ),
        },
        "observed_capabilities": {
            "mutagen_version_reported": bool(version_match),
            "sync_snapshot_available": getattr(snapshot, "sync_observed_at", None) is not None,
            "forward_snapshot_available": getattr(snapshot, "forward_observed_at", None)
            is not None,
        },
        "problem_codes": codes,
        "event_counts": {
            "recent_events": max(0, min(int(recent_event_count), 500)),
            "capped": bool(event_count_capped),
        },
        "daemon_running": bool(snapshot.daemon),
        "mutagen_version": "redacted" if version_match else "unknown",
        "registration": snapshot.registration
        if snapshot.registration
        in ("registered", "unregistered", "other", "unknown", "unsupported")
        else "unknown",
        "local_processes": int(process_count) if process_count is not None else None,
        "cpu_percent_total": cpu_percent,
        "memory_bytes_total": int(memory_bytes) if memory_bytes is not None else None,
        "sessions": [],
    }
    for kind, sessions in (("sync", snapshot.sync), ("forward", snapshot.forward)):
        for item in sessions:
            state, _ = classify(item, kind)
            session = {
                "kind": kind,
                "state": state,
                "paused": bool(item.get("paused")),
                "has_error": bool(item.get("lastError")),
            }
            if kind == "sync":
                session.update(
                    conflict_count=conflict_count(item),
                    problem_count=problem_count(item),
                    successful_cycles=int(item.get("successfulCycles") or 0),
                    alpha_connected=bool((item.get("alpha") or {}).get("connected")),
                    beta_connected=bool((item.get("beta") or {}).get("connected")),
                )
            else:
                session.update(
                    open_connections=int(item.get("openConnections") or 0),
                    total_connections=int(item.get("totalConnections") or 0),
                )
            report["sessions"].append(session)
    return report


def session_log_report(
    events: list[tuple[float, str, str]],
    monitored_log_lines: list[str],
    *,
    now: float | None = None,
    include_event_messages: bool = False,
    include_monitored_log_lines: bool = False,
) -> dict[str, Any]:
    """Build a bounded local log snapshot; raw text is omitted unless selected."""
    now = time.time() if now is None else now
    bounded_events = events[-SESSION_LOG_EVENT_LIMIT:]
    bounded_lines = monitored_log_lines[-SESSION_LOG_LINE_LIMIT:]
    report: dict[str, Any] = {
        "schema": "mutagen-control-session-logs-v1",
        "timestamp_unix": round(now),
        "event_count": len(events),
        "event_count_capped": len(events) > SESSION_LOG_EVENT_LIMIT,
        "monitored_line_count": len(monitored_log_lines),
        "monitored_line_count_capped": len(monitored_log_lines) > SESSION_LOG_LINE_LIMIT,
        "events": [],
        "monitored_log_lines": list(bounded_lines) if include_monitored_log_lines else [],
    }
    for timestamp, severity, message in bounded_events:
        event = {
            "timestamp_unix": _measured_number(timestamp),
            "severity": severity if severity in ("info", "warning", "error") else "unknown",
        }
        if include_event_messages:
            event["message"] = str(message)
        report["events"].append(event)
    return report
