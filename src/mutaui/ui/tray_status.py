from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QSystemTrayIcon

from mutaui.services.tray_status import worst_tray_status
from mutaui.ui.localization import set_localized_tooltip


def update_tray_status(
    tray: QSystemTrayIcon,
    icon_for_status: Callable[[str], QIcon],
    snapshot: Any,
    states: Mapping[tuple[str, str], str],
) -> None:
    daemon_online = bool(snapshot.daemon)
    daemon_state = getattr(snapshot, "daemon_state", None)
    sessions_stale = bool(getattr(snapshot, "sessions_stale", False))
    tooltip = None
    if not daemon_online and daemon_state != "stopped":
        # Unconfigured, checking or failed/unknown observations do not prove
        # that the daemon is stopped. Keep the existing confirmed-state reducer.
        status = "unknown"
        tooltip = {
            "checking": "Checking daemon status…",
            "unconfigured": "●  Mutagen CLI not found",
        }.get(daemon_state, "Connection unverified")
    else:
        status = worst_tray_status(
            daemon_online=daemon_online,
            sessions_stale=sessions_stale,
            states=states.values(),
        )
        if status == "issue" and sessions_stale:
            tooltip = "Status: confirmed session issue; remaining session data unverified"
    set_localized_tooltip(
        tray,
        tooltip or {
            "issue": "Status: session needs attention",
            "paused": "Status: session paused",
            "busy": "Status: connecting or scanning",
            "healthy": "Status: sessions active",
            "disconnected": "Status: one or more sessions disconnected",
            "idle": "Status: no sessions",
            "offline": "Status: Mutagen daemon offline",
            "unknown": "Status: session state unknown",
        }[status],
    )
    tray.setIcon(icon_for_status(status))
