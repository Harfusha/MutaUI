"""Validate fields consumed by the UI before native JSON enters a snapshot.

Unknown native fields are preserved. Known counters, collections and identities
must have their actual native types; coercion must not turn corrupt input into
healthy state or authorize a mutation of an ambiguous session.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

_MAX_COUNTER = 2**64 - 1
_MAX_STRUCTURE_DEPTH = 64

_COUNTERS = (
    "files",
    "directories",
    "symbolicLinks",
    "totalFileSize",
    "successfulCycles",
    "excludedConflicts",
    "openConnections",
    "totalConnections",
    "totalInboundData",
    "totalOutboundData",
    "excludedScanProblems",
    "excludedTransitionProblems",
    "expectedFiles",
    "receivedFiles",
    "expectedSize",
    "receivedSize",
)


def _counter_problem(value: dict[str, Any]) -> str | None:
    for key in _COUNTERS:
        counter = value.get(key)
        if key in value and (type(counter) is not int or not 0 <= counter <= _MAX_COUNTER):
            return f"invalid_counter:{key}"
    return None


def _structure_problem(value: dict[str, Any]) -> str | None:
    """Bound recursion in later snapshot freezing without discarding unknown keys."""
    stack: list[tuple[Iterator[object], int]] = [(iter((value,)), 0)]
    while stack:
        values, depth = stack[-1]
        try:
            current = next(values)
        except StopIteration:
            stack.pop()
            continue
        if not isinstance(current, (dict, list)):
            continue
        if depth >= _MAX_STRUCTURE_DEPTH:
            return "excessive_structure_depth"
        children = current.values() if isinstance(current, dict) else current
        stack.append((iter(children), depth + 1))
    return None


def _mapping_problem(value: dict[str, Any]) -> str | None:
    problem = _counter_problem(value)
    if problem:
        return problem
    for key in ("path", "endpoint", "host", "user", "lastError", "error", "root", "digest"):
        if key in value and not isinstance(value[key], str):
            return f"invalid_text:{key}"
    for key in ("connected", "scanned"):
        if key in value and type(value[key]) is not bool:
            return f"invalid_boolean:{key}"
    for key in ("configuration", "configurationAlpha", "configurationBeta", "old", "new"):
        if value.get(key) is not None and not isinstance(value[key], dict):
            return f"invalid_object:{key}"
    for key in ("scanProblems", "transitionProblems", "conflicts", "alphaChanges", "betaChanges"):
        if key not in value:
            continue
        entries = value[key]
        if not isinstance(entries, list) or any(not isinstance(item, dict) for item in entries):
            return f"invalid_collection:{key}"
        for entry in entries:
            problem = _mapping_problem(entry)
            if problem:
                return problem
    return None


def known_session_fields_problem(value: dict[str, Any]) -> str | None:
    problem = _structure_problem(value) or _mapping_problem(value)
    if problem:
        return problem
    labels = value.get("labels", {})
    if not isinstance(labels, dict) or any(
        not isinstance(key, str) or not isinstance(item, str) for key, item in labels.items()
    ):
        return "invalid_labels"
    for endpoint_key in ("alpha", "beta", "source", "destination"):
        endpoint = value.get(endpoint_key)
        if endpoint is None:
            continue
        if not isinstance(endpoint, dict):
            return "invalid_endpoint"
        problem = _mapping_problem(endpoint)
        if problem:
            return problem
        protocol = endpoint.get("protocol")
        if protocol is not None and (
            isinstance(protocol, bool) or not isinstance(protocol, (str, int))
        ):
            return "invalid_protocol"
        port = endpoint.get("port")
        if port is not None and (type(port) is not int or not 0 <= port <= 65535):
            return "invalid_port"
        progress = endpoint.get("stagingProgress")
        if progress is not None:
            if not isinstance(progress, dict):
                return "invalid_staging_progress"
            problem = _mapping_problem(progress)
            if problem:
                return problem
    return None
