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
    if isinstance(value, Mapping):
        return {
            key: without_runtime_session_fields(child)
            for key, child in value.items()
            if key not in RUNTIME_SESSION_FIELDS
        }
    if isinstance(value, (list, tuple)):
        return [without_runtime_session_fields(child) for child in value]
    return value
