"""macOS native power event monitor via NSWorkspace notifications."""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Any, Literal

PowerEvent = Literal["sleep", "wake"]


def install_macos_power_event_monitor(
    application: Any, callback: Callable[[PowerEvent], None]
) -> Any | None:
    """Observe device sleep/wake through NSWorkspace's workspace notification center."""
    del application  # NSWorkspace notifications are delivered by AppKit's main run loop.
    if sys.platform != "darwin":
        return None

    try:
        from AppKit import (
            NSWorkspace,
            NSWorkspaceDidWakeNotification,
            NSWorkspaceWillSleepNotification,
        )
        from Foundation import NSObject
    except ImportError:
        return None

    class WorkspacePowerObserver(NSObject):  # type: ignore[misc]
        _event_callback: Callable[[PowerEvent], None]

        def willSleep_(self, _notification: Any) -> None:
            self._event_callback("sleep")

        def didWake_(self, _notification: Any) -> None:
            self._event_callback("wake")

    workspace = NSWorkspace.sharedWorkspace()
    center = workspace.notificationCenter()
    observer = WorkspacePowerObserver.alloc().init()
    if observer is None:
        return None
    observer._event_callback = callback
    center.addObserver_selector_name_object_(
        observer, b"willSleep:", NSWorkspaceWillSleepNotification, None
    )
    center.addObserver_selector_name_object_(
        observer, b"didWake:", NSWorkspaceDidWakeNotification, None
    )

    class WorkspacePowerMonitor:
        def stop(self) -> None:
            center.removeObserver_(observer)

    return WorkspacePowerMonitor()
