"""Group Mutagen sessions by remote endpoint using only the local daemon's API data.

Host matching is deliberately conservative: DNS aliases and different hostnames
may point at the same machine, but we never guess or make network requests.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any


def _remote_key(endpoint: dict[str, Any]) -> tuple[str, str] | None:
    if not isinstance(endpoint, dict):
        return None
    protocol = endpoint.get("protocol", 0)
    if type(protocol) is int:
        number = protocol
    elif isinstance(protocol, str):
        number = {"1": 1, "ssh": 1, "11": 11, "docker": 11}.get(protocol.lower(), 0)
    else:
        return None
    host = endpoint.get("host")
    if (
        not isinstance(host, str)
        or not host
        or "\x00" in host
        or any(char.isspace() for char in host)
        or number not in (1, 11)
    ):
        return None
    # Mutagen's URL.port is a native uint32, omitted when zero. A missing/
    # zero SSH port leaves -p unspecified, allowing SSH config to choose
    # it. It is not evidence that the peer is on explicit port 22.
    port = endpoint.get("port", 0)
    if type(port) is not int or not 0 <= port <= 65535:
        return None
    if number == 1:
        host = host.lower()
        # Group by configured server identity, not SSH user, path or
        # display name. Do not resolve the actual remote network address.
        if port == 0:
            return (f"ssh:{host}:default", host)
        return (f"ssh:{host}:{port}", f"{host}:{port}")
    # Docker's native URL does not carry a TCP port. Container names/IDs
    # remain exact and case sensitive.
    if port != 0:
        return None
    return (f"docker:{host}", f"Docker · {host}")


def session_servers(session: dict[str, Any], kind: str) -> set[str]:
    names = ("alpha", "beta") if kind == "sync" else ("source", "destination")
    return {
        key
        for item in names
        if (ident := _remote_key(session.get(item) or {}))
        for key in (ident[0],)
    }


@dataclass
class ServerGroup:
    key: str
    name: str
    sync_ids: list[str] = field(default_factory=list)
    forward_ids: list[str] = field(default_factory=list)
    errors: int = 0
    paused: int = 0

    @property
    def count(self) -> int:
        return len(self.sync_ids) + len(self.forward_ids)


def group_servers(
    sync: Iterable[dict[str, Any]], forward: Iterable[dict[str, Any]]
) -> list[ServerGroup]:
    """Each session can be listed under two servers, but never twice under one."""
    from mutaui.adapters.mutagen_client import classify

    groups: dict[str, ServerGroup] = {}
    for kind, sessions in (("sync", sync), ("forward", forward)):
        for sess in sessions:
            identifier = str(sess.get("identifier") or "")
            if not identifier:
                continue
            endpoint_names = ("alpha", "beta") if kind == "sync" else ("source", "destination")
            seen = set()
            for end in endpoint_names:
                pair = _remote_key(sess.get(end) or {})
                if not pair or pair[0] in seen:
                    continue
                seen.add(pair[0])
                key, name = pair
                group = groups.setdefault(key, ServerGroup(key, name))
                (group.sync_ids if kind == "sync" else group.forward_ids).append(identifier)
                state = classify(sess, kind)[0]
                group.errors += int(state == "error")
                group.paused += int(state == "paused")
    return sorted(groups.values(), key=lambda group: (group.name.casefold(), group.key))
