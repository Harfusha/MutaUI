"""Canonical removal of Mutagen runtime-only session fields."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

RUNTIME_SESSION_FIELDS = frozenset(
    {
        "status",
        "files",
        "directories",
        "symbolicLinks",
        "totalFileSize",
        "connected",
        "scanned",
        "openConnections",
        "totalConnections",
        "totalOutboundData",
        "totalInboundData",
        "conflicts",
        "excludedConflicts",
        "problems",
        "transitionProblems",
        "scanProblems",
        "excludedScanProblems",
        "excludedTransitionProblems",
        "lastError",
        "lastErrorInfo",
        "lastSuccessfulScan",
        "lastSuccessfulTransfer",
        "successfulCycles",
        "lastSuccessfulCycle",
        "stagingProgress",
        "alphaFiles",
        "betaFiles",
    }
)


def without_runtime_session_fields(value: Any) -> Any:
    return _strip_runtime_fields(value, session_root=True)


def _strip_runtime_fields(value: Any, *, session_root: bool = False) -> Any:
    if isinstance(value, Mapping):
        stable = {}
        for key, child in value.items():
            if key in RUNTIME_SESSION_FIELDS:
                continue
            if (
                session_root
                and key == "labels"
                and isinstance(child, Mapping)
                and all(isinstance(k, str) and isinstance(v, str) for k, v in child.items())
            ):
                # Native label names are user data, not runtime field names.
                # Preserve them even when a label is called "status" or "files".
                stable[key] = dict(child)
            else:
                stable[key] = _strip_runtime_fields(child)
        return stable
    if isinstance(value, (list, tuple)):
        return [_strip_runtime_fields(child) for child in value]
    return value
