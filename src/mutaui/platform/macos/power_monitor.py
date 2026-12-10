"""macOS native power event monitor via NSWorkspace notifications."""

from __future__ import annotations

import sys
from collections.abc import Callable
from functools import cache
from typing import Any, Literal

PowerEvent = Literal["sleep", "wake"]


@cache
def _workspace_power_observer_class(NSObject: type[Any]) -> type[Any]:
    """Reuse the class registered in Objective-C for all observer instances."""

    class WorkspacePowerObserver(NSObject):  # type: ignore[misc]
        _event_callback: Callable[[PowerEvent], None]

        def willSleep_(self, _notification: Any) -> None:
            self._event_callback("sleep")

        def didWake_(self, _notification: Any) -> None:
            self._event_callback("wake")

    return WorkspacePowerObserver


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

    observer_class = _workspace_power_observer_class(NSObject)
    workspace = NSWorkspace.sharedWorkspace()
    center = workspace.notificationCenter()
    observer = observer_class.alloc().init()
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
