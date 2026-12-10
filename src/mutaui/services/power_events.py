"""Native operating-system power event adapters."""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Callable
from ctypes import wintypes
from typing import Any, Literal

PowerEvent = Literal["sleep", "wake"]

_LOGIND_SERVICE = "org.freedesktop.login1"
_LOGIND_PATH = "/org/freedesktop/login1"
_LOGIND_INTERFACE = "org.freedesktop.login1.Manager"
_LOGIND_SIGNAL = "PrepareForSleep"


def decode_windows_power_broadcast(message_id: int, event_code: int) -> PowerEvent | None:
    """Map documented Windows suspend/resume messages to health events."""
    if message_id != 0x0218:  # WM_POWERBROADCAST
        return None
    if event_code == 0x0004:  # PBT_APMSUSPEND
        return "sleep"
    if event_code in (0x0006, 0x0007, 0x0012):
        return "wake"
    return None


def install_windows_power_event_filter(
    application: Any, callback: Callable[[PowerEvent], None]
) -> Any | None:
    """Install a retained Qt native filter on Windows; return None elsewhere."""
    if sys.platform != "win32":
        return None

    from PySide6.QtCore import QAbstractNativeEventFilter

    class WindowsPowerEventFilter(QAbstractNativeEventFilter):
        def nativeEventFilter(self, event_type: Any, message: Any) -> tuple[bool, int]:
            del event_type
            message_id = ctypes.cast(int(message), ctypes.POINTER(wintypes.MSG)).contents.message
            event = decode_windows_power_broadcast(
                message_id, ctypes.cast(int(message), ctypes.POINTER(wintypes.MSG)).contents.wParam
            )
            if event is not None:
                callback(event)
            return False, 0

    event_filter = WindowsPowerEventFilter()
    application.installNativeEventFilter(event_filter)
    return event_filter


def decode_logind_prepare_for_sleep(starting: object) -> PowerEvent | None:
    """Map logind's PrepareForSleep boolean to a sleep/wake event."""
    if not isinstance(starting, bool):
        return None
    return "sleep" if starting else "wake"


def decode_macos_workspace_notification(name: str) -> PowerEvent | None:
    """Map device sleep/wake notifications, excluding display-only events."""
    if name == "NSWorkspaceWillSleepNotification":
        return "sleep"
    if name == "NSWorkspaceDidWakeNotification":
        return "wake"
    return None


def _linux_logind_system_bus() -> Any:
    from PySide6.QtDBus import QDBusConnection

    return QDBusConnection.systemBus()


def install_linux_logind_power_event_monitor(
    application: Any, callback: Callable[[PowerEvent], None]
) -> Any | None:
    """Observe logind sleep preparation over the system bus without inhibiting sleep."""
    del application  # QDBusConnection delivers its QObject slot through Qt's main loop.
    if not sys.platform.startswith("linux"):
        return None

    from PySide6.QtCore import SLOT, QObject, Slot

    connection = _linux_logind_system_bus()
    if not connection.isConnected():
        return None

    class LogindPowerReceiver(QObject):
        # Qt D-Bus calls the Python method by its registered slot name.
        @Slot(bool)
        def handle_prepare_for_sleep(self, starting: bool) -> None:
            event = decode_logind_prepare_for_sleep(starting)
            if event is not None:
                callback(event)

    receiver = LogindPowerReceiver()
    slot = SLOT("handle_prepare_for_sleep(bool)")
    args = (
        _LOGIND_SERVICE,
        _LOGIND_PATH,
        _LOGIND_INTERFACE,
        _LOGIND_SIGNAL,
        "b",
        receiver,
        slot,
    )
    if not connection.connect(*args):
        receiver.deleteLater()
        return None

    class LogindPowerMonitor:
        def stop(self) -> None:
            connection.disconnect(*args)
            receiver.deleteLater()

    return LogindPowerMonitor()


from mutaui.platform.macos.power_monitor import install_macos_power_event_monitor


def install_platform_power_event_monitor(
    application: Any, callback: Callable[[PowerEvent], None]
) -> Any | None:
    """Install the native power event source supported by the current desktop OS."""
    if sys.platform == "win32":
        return install_windows_power_event_filter(application, callback)
    if sys.platform == "darwin":
        return install_macos_power_event_monitor(application, callback)
    if sys.platform.startswith("linux"):
        return install_linux_logind_power_event_monitor(application, callback)
    return None
