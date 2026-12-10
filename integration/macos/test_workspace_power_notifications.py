"""Exercise the macOS notification bridge without suspending the machine."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(sys.platform != "darwin", reason="requires AppKit")
def test_workspace_delivers_device_sleep_and_wake() -> None:
    script = Path(__file__).resolve()
    env = os.environ | {"PYTHONPATH": str(script.parents[2] / "src")}
    # The interpreter and script are owned by the test environment.
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-X", "faulthandler", str(script)],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, (
        f"AppKit power probe exited {result.returncode}\n{result.stdout}\n{result.stderr}"
    )


def _exercise_workspace_notifications() -> None:
    from AppKit import (
        NSWorkspace,
        NSWorkspaceDidWakeNotification,
        NSWorkspaceScreensDidSleepNotification,
        NSWorkspaceWillSleepNotification,
    )

    from mutaui.platform.macos.power_monitor import PowerEvent, install_macos_power_event_monitor

    workspace = NSWorkspace.sharedWorkspace()
    center = workspace.notificationCenter()
    observed: list[PowerEvent] = []
    monitor = install_macos_power_event_monitor(None, observed.append)
    assert monitor is not None
    try:
        # NSWorkspace uses a process-local notification center.
        center.postNotificationName_object_(NSWorkspaceScreensDidSleepNotification, workspace)
        assert observed == []
        center.postNotificationName_object_(NSWorkspaceWillSleepNotification, workspace)
        assert observed == ["sleep"]
        center.postNotificationName_object_(NSWorkspaceDidWakeNotification, workspace)
        assert observed == ["sleep", "wake"]
    finally:
        monitor.stop()

    center.postNotificationName_object_(NSWorkspaceWillSleepNotification, workspace)
    assert observed == ["sleep", "wake"]

    reinstalled: list[PowerEvent] = []
    monitor = install_macos_power_event_monitor(None, reinstalled.append)
    assert monitor is not None
    try:
        center.postNotificationName_object_(NSWorkspaceDidWakeNotification, workspace)
        assert reinstalled == ["wake"]
        assert observed == ["sleep", "wake"]
    finally:
        monitor.stop()


if __name__ == "__main__":
    _exercise_workspace_notifications()
