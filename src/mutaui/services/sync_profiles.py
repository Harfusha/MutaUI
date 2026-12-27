"""Native Mutagen creation profiles, and low-cost GUI polling policy.

Existing Mutagen sessions cannot be reconfigured in place using the standard
Mutagen sync CLI. Profiles here are ONLY applied at session creation.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from mutaui.adapters.mutagen_client import classify

if TYPE_CHECKING:
    from mutaui.adapters.mutagen_client import Snapshot

PROFILES = {
    "default": ("Default Mutagen configuration", ()),
    "events": (
        "File change events (portable watch)",
        ("--watch-mode=portable", "--scan-mode=accelerated"),
    ),
    "fast_poll": (
        "Poll every 5 s (higher load)",
        ("--watch-mode=force-poll", "--watch-polling-interval=5"),
    ),
    "balanced_poll": (
        "Poll every 20 s",
        ("--watch-mode=force-poll", "--watch-polling-interval=20"),
    ),
    "eco_poll": ("Eco poll every 60 s", ("--watch-mode=force-poll", "--watch-polling-interval=60")),
    "manual": ("No file watching (Sync now manually)", ("--watch-mode=no-watch",)),
}


def profile_flags(profile: str) -> list[str]:
    if profile not in PROFILES:
        raise ValueError(f"Unknown profile: {profile}")
    return list(PROFILES[profile][1])


def native_config_text(session: dict[str, Any]) -> str:
    watch = session.get("watch") or {}
    config = {
        "Watch mode": watch.get("mode", "default"),
        "Polling interval": watch.get("pollingInterval", "default"),
        "Scan mode": session.get("scanMode", "default"),
        "Compression algorithm": (session.get("compression") or {}).get("algorithm", "default"),
    }
    return "\n".join(f"{key}: {val}" for key, val in config.items())


@dataclass
class AdaptivePolling:
    """Throttle GUI's local CLI reads, never alter Mutagen daemon's sync timing."""

    fast: int = 2
    idle: int = 20
    quiet_after: int = 90
    clock: Callable[[], float] = time.monotonic
    last_activity: float | None = None
    previous_signature: tuple[tuple[str, str, bool, str, int, int, str, int], ...] | None = None
    busy: bool = False

    def observe(self, snapshot: Snapshot) -> None:
        now = self.clock()
        signature_items: list[tuple[str, str, bool, str, int, int, str, int]] = []
        previous = self.previous_signature or ()
        current_observed = False
        self.busy = False
        if not snapshot.daemon:
            return
        for kind, group, status in (
            ("sync", snapshot.sync, snapshot.sync_status),
            ("forward", snapshot.forward, snapshot.forward_status),
        ):
            if status != "fresh":
                # A retained stale or incomplete list is not current work and
                # is not evidence that previously known sessions disappeared.
                signature_items.extend(item for item in previous if item[0] == kind)
                continue
            current_observed = True
            for s in group:
                state = classify(s, kind)[0]
                signature_items.append(
                    (
                        kind,
                        str(s.get("identifier") or ""),
                        bool(s.get("paused")),
                        state,
                        int(s.get("successfulCycles") or 0),
                        len(s.get("conflicts") or []),
                        str(s.get("lastError") or ""),
                        int(s.get("totalConnections") or 0),
                    )
                )
                if state == "busy":
                    self.busy = True
        if not current_observed:
            return
        signature = tuple(sorted(signature_items))
        if self.previous_signature != signature or self.busy:
            self.last_activity = now
        self.previous_signature = signature

    def interval(self, *, enabled: bool, normal: int, eco: bool = False) -> int:
        normal = max(2, min(30, int(normal)))
        if enabled:
            now = self.clock()
            recent = self.last_activity is not None and now - self.last_activity < self.quiet_after
            value = self.fast if self.busy or recent else self.idle
        else:
            value = normal
        return max(15, value) if eco else max(2, value)
