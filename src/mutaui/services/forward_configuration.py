"""Forward configuration metadata, local proposals, and replacement arguments."""

from __future__ import annotations

import copy
import ipaddress
import re
import stat
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class ForwardListenerClassification:
    scope: str
    is_loopback: bool
    host: str
    port: int | None
    description: str
    warning_required: bool


@dataclass(frozen=True, slots=True)
class ForwardConfigField:
    key: str
    path: tuple[str, ...]
    label: str
    help_short: str
    help_full: str
    recommended: str
    impact: str
    validation: str = "string"
    options: tuple[str, ...] = ()
    endpoint: str | None = None
    support_status: str = "requires CLI and platform capability verification"


@dataclass(frozen=True, slots=True)
class ForwardConfigRow:
    key: str
    label: str
    present: bool
    current_value: Any
    origin: str
    impact: str
    support_status: str
    proposed_value: Any = None
    endpoint: str | None = None


_SOCKET_FIELDS = (
    (
        "overwriteMode",
        "Socket overwrite mode",
        "How an existing socket path is handled.",
        "Overwrite can replace an existing filesystem entry; never deletes it silently.",
        "leave",
        "Overwrite may affect existing paths.",
        "choice",
        ("leave", "overwrite"),
    ),
    (
        "owner",
        "Socket owner",
        "Owner assigned to a Unix socket where supported.",
        "Owner names and support depend on Mutagen version, endpoint and operating system.",
        "Mutagen default",
        "Can change access ownership.",
        "string",
        (),
    ),
    (
        "group",
        "Socket group",
        "Group assigned to a Unix socket where supported.",
        "Group names and support depend on Mutagen version, endpoint and operating system.",
        "Mutagen default",
        "Can change access ownership.",
        "string",
        (),
    ),
    (
        "permissionMode",
        "Socket permission mode",
        "POSIX mode for a Unix socket.",
        "Permission modes may be unsupported on Windows and some endpoints.",
        "Mutagen default",
        "May broaden or restrict access.",
        "octal-mode",
        (),
    ),
)

FORWARD_CONFIG_FIELDS = tuple(
    ForwardConfigField(
        key=f"{side.lower()}.socket.{native_key}",
        path=(side, "socket", native_key),
        label=f"{side.title()} {label.removeprefix('Socket ')}",
        help_short=short,
        help_full=full,
        recommended=recommended,
        impact=impact,
        validation=validation,
        options=options,
        endpoint=side.upper(),
    )
    for side in ("source", "destination")
    for native_key, label, short, full, recommended, impact, validation, options in _SOCKET_FIELDS
)
_FIELDS_BY_KEY = {field.key: field for field in FORWARD_CONFIG_FIELDS}
_MISSING = object()


def is_unix_forward_endpoint(endpoint: str) -> bool:
    """Recognize Mutagen Unix socket endpoint addresses, including remote transports."""
    return bool(re.search(r"(?:^|:)unix:", endpoint.strip(), flags=re.IGNORECASE))


def local_unix_socket_entry_type(endpoint: str) -> str | None:
    """Inspect a local Unix socket path without following or modifying its final entry."""
    value = endpoint.strip()
    if not value.lower().startswith("unix:"):
        return None
    path = Path(value[5:]).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "unavailable"
    if stat.S_ISLNK(mode):
        return "symbolic link"
    if stat.S_ISSOCK(mode):
        return "socket"
    if stat.S_ISDIR(mode):
        return "directory"
    if stat.S_ISREG(mode):
        return "file"
    return "special filesystem entry"


def classify_forward_listener(endpoint: str) -> ForwardListenerClassification:
    """Classify forwarding listener scope: loopback, wildcard, specific_interface, unix, pipe, remote."""
    value = endpoint.strip()
    if not value:
        return ForwardListenerClassification(
            scope="empty",
            is_loopback=False,
            host="",
            port=None,
            description="Empty endpoint address",
            warning_required=False,
        )
    # A local protocol prefix owns the entire address. In particular, '@'
    # and additional colons are ordinary characters in an IPC path.
    lowered = value.lower()
    if lowered.startswith("unix:"):
        return ForwardListenerClassification(
            scope="unix",
            is_loopback=True,
            host="",
            port=None,
            description="Local Unix domain socket (IPC)",
            warning_required=False,
        )
    if lowered.startswith("npipe:"):
        return ForwardListenerClassification(
            scope="named_pipe",
            is_loopback=True,
            host="",
            port=None,
            description="Local Windows named pipe (IPC)",
            warning_required=False,
        )

    tcp_prefixes = ("tcp4:", "tcp6:", "tcp:")
    for prefix in tcp_prefixes:
        if lowered.startswith(prefix):
            address = value[len(prefix) :]
            break
    else:
        # SSH forwarding allows [user@]host[:port]:<network-endpoint>.
        # A username is optional; an IPC protocol nested after a host is not
        # evidence that the listener belongs to this computer.
        if (
            "@" in value
            or lowered.startswith("docker://")
            or re.search(r":(?:tcp|tcp4|tcp6|unix|npipe):", lowered)
        ):
            return ForwardListenerClassification(
                scope="remote",
                is_loopback=False,
                host="",
                port=None,
                description="Remote listener endpoint (unverified network scope)",
                warning_required=True,
            )
        return ForwardListenerClassification(
            scope="other",
            is_loopback=False,
            host=value,
            port=None,
            description=f"Non-standard listener endpoint ({value})",
            warning_required=True,
        )

    if ":" not in address:
        host = address
        port = None
    else:
        host, port_str = address.rsplit(":", 1)
        try:
            port = int(port_str)
        except ValueError:
            port = None

    normalized_host = host.strip().lower()
    if normalized_host.startswith("[") and normalized_host.endswith("]"):
        normalized_host = normalized_host[1:-1].strip().lower()

    is_loopback = normalized_host == "localhost"
    with suppress(ValueError):
        is_loopback = is_loopback or ipaddress.ip_address(normalized_host).is_loopback
    if is_loopback:
        return ForwardListenerClassification(
            scope="loopback",
            is_loopback=True,
            host=host,
            port=port,
            description="Local loopback interface only (127.0.0.1 / ::1 / localhost)",
            warning_required=False,
        )

    if normalized_host in {"0.0.0.0", "::", ":", "*", ""}:
        return ForwardListenerClassification(
            scope="wildcard",
            is_loopback=False,
            host=host or "0.0.0.0",
            port=port,
            description="All available network interfaces (0.0.0.0 / ::)",
            warning_required=True,
        )

    return ForwardListenerClassification(
        scope="specific_interface",
        is_loopback=False,
        host=host,
        port=port,
        description=f"Specific non-loopback network interface ({host})",
        warning_required=True,
    )


def render_forward_reference() -> str:
    lines = [
        "## Native forwarding configuration proposals",
        "",
        "Socket controls are proposal-only until installed CLI, endpoint and platform support is verified.",
        "Existing forwarding sessions are not changed by MutaUI settings.",
        "",
        "| Field | Native path | Recommended | Support | Impact | Help |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for field in FORWARD_CONFIG_FIELDS:
        path = ".".join(field.path)
        impact = field.impact.replace("|", r"\|")
        help_short = field.help_short.replace("|", r"\|")
        lines.append(
            f"| `{field.key}` | `{path}` | {field.recommended} | {field.support_status} | "
            f"{impact} | {help_short} |"
        )
    return "\n".join(lines) + "\n"


def _lookup(session: Mapping[str, Any], path: tuple[str, ...]) -> Any:
    value: Any = session
    for part in path:
        if not isinstance(value, Mapping) or part not in value:
            return _MISSING
        value = value[part]
    return value


def extract_forward_configuration(session: Mapping[str, Any]) -> dict[str, Any]:
    shared_socket = session.get("socket")
    result: dict[str, Any] = (
        {"socket": copy.deepcopy(dict(shared_socket))} if isinstance(shared_socket, Mapping) else {}
    )
    for field in FORWARD_CONFIG_FIELDS:
        value = _lookup(session, field.path)
        if value is _MISSING:
            continue
        target = result
        for part in field.path[:-1]:
            child = target.setdefault(part, {})
            if not isinstance(child, dict):
                break
            target = child
        else:
            target[field.path[-1]] = copy.deepcopy(value)
    return result


def normalize_forward_configuration(configuration: Mapping[str, Any]) -> dict[str, Any]:
    """Expand shared socket values so snapshots compare by endpoint-effective values."""
    result = copy.deepcopy(dict(configuration))
    shared = result.pop("socket", {})
    if not isinstance(shared, Mapping):
        shared = {}
    for endpoint_name in ("source", "destination"):
        endpoint = result.get(endpoint_name)
        normalized = copy.deepcopy(dict(endpoint)) if isinstance(endpoint, Mapping) else {}
        endpoint_socket = normalized.get("socket", {})
        if not isinstance(endpoint_socket, Mapping):
            endpoint_socket = {}
        effective = {**shared, **endpoint_socket}
        if effective:
            normalized["socket"] = effective
        result[endpoint_name] = normalized
    return result


def forward_configuration_rows(
    session: Mapping[str, Any], proposals: Mapping[str, Any] | None = None
) -> tuple[ForwardConfigRow, ...]:
    proposals = proposals or {}
    result = []
    for field in FORWARD_CONFIG_FIELDS:
        value = _lookup(session, field.path)
        origin = "Mutagen session export; inheritance origin unknown"
        if value is _MISSING:
            shared_value = _lookup(session, ("socket", field.path[-1]))
            if shared_value is not _MISSING:
                value = shared_value
                origin = "Mutagen shared socket value; endpoint inheritance origin unknown"
        if value is _MISSING:
            origin = "Not reported by Mutagen export"
        result.append(
            ForwardConfigRow(
                key=field.key,
                label=field.label,
                present=value is not _MISSING,
                current_value=None if value is _MISSING else copy.deepcopy(value),
                origin=origin,
                impact=field.impact,
                support_status=field.support_status,
                proposed_value=copy.deepcopy(proposals[field.key])
                if field.key in proposals
                else None,
                endpoint=field.endpoint,
            )
        )
    return tuple(result)


def forward_replacement_values(session: Mapping[str, Any]) -> dict[str, Any]:
    return {
        row.key: row.current_value for row in forward_configuration_rows(session) if row.present
    }


class ForwardConfigurationDraft:
    """Local draft only; mutation requires a separate replacement workflow."""

    def __init__(self, session: Mapping[str, Any]) -> None:
        self.session = copy.deepcopy(dict(session))
        self.proposals: dict[str, Any] = {}

    def propose(self, key: str, value: Any) -> None:
        field = _FIELDS_BY_KEY.get(key)
        if field is None:
            raise ValueError(f"Unsupported forwarding configuration field: {key}")
        _validate(field, value)
        self.proposals[key] = copy.deepcopy(value)


def validate_forward_proposal(key: str, value: Any) -> Any:
    field = _FIELDS_BY_KEY.get(key)
    if field is None:
        raise ValueError(f"Unsupported forwarding configuration field: {key}")
    _validate(field, value)
    return copy.deepcopy(value)


def render_forward_replacement_arguments(
    original: tuple[str, ...], proposals: Mapping[str, object], help_text: str
) -> tuple[str, ...]:
    if len(original) < 4 or original[:2] != ("forward", "create"):
        raise ValueError("Exact original forwarding create arguments are required.")
    if any(not isinstance(arg, str) or not arg or "\x00" in arg for arg in original):
        raise ValueError("Original forwarding arguments are malformed.")
    if any(arg.casefold() in {"--all", "--all=true"} for arg in original):
        raise ValueError("Broad session targeting cannot be replayed.")
    available = set(re.findall(r"--[a-zA-Z][a-zA-Z0-9-]*", help_text))
    result = list(original)
    for key, raw_value in proposals.items():
        value = validate_forward_proposal(key, raw_value)
        field = _FIELDS_BY_KEY[key]
        native_name = {
            "overwriteMode": "overwrite-mode",
            "permissionMode": "permission-mode",
        }.get(field.path[-1], field.path[-1])
        flag = f"--socket-{native_name}"
        if field.endpoint:
            flag += f"-{field.endpoint.lower()}"
        if flag not in available:
            raise ValueError(f"Installed Mutagen help does not document {flag}.")
        result = [arg for arg in result if arg.split("=", 1)[0] != flag]
        result.append(f"{flag}={value}")
    for flag in ("--no-global-configuration", "--paused"):
        if flag not in available:
            raise ValueError(f"Installed Mutagen help does not document {flag}.")
        if flag not in result:
            result.append(flag)
    return tuple(result)


def _validate(field: ForwardConfigField, value: Any) -> None:
    if field.validation == "choice" and value not in field.options:
        raise ValueError(f"{field.label} must be one of: {', '.join(field.options)}")
    if field.validation == "octal-mode" and (
        not isinstance(value, str) or not re.fullmatch(r"0?[0-7]{3,4}", value)
    ):
        raise ValueError(f"{field.label} must be a three- or four-digit octal string")
    if field.validation == "string" and (not isinstance(value, str) or not value.strip()):
        raise ValueError(f"{field.label} must be a non-empty string")
