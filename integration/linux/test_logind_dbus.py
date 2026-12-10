"""Exercise Qt D-Bus delivery of Linux sleep and wake notifications."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest


def test_logind_delivers_sleep_and_wake() -> None:
    if sys.platform != "linux":
        pytest.skip("Linux D-Bus regression requires Linux")

    script = Path(__file__).resolve()
    env = os.environ | {"PYTHONPATH": str(script.parents[2] / "src")}
    dbus_run_session = shutil.which("dbus-run-session")
    assert dbus_run_session, "Install dbus-daemon to run the Linux D-Bus regression."
    # The executable comes from PATH and all arguments are test-owned.
    result = subprocess.run(  # noqa: S603
        [dbus_run_session, "--", sys.executable, "-X", "faulthandler", str(script)],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, (
        f"Linux D-Bus probe exited {result.returncode}\n{result.stdout}\n{result.stderr}"
    )


def _exercise_logind_signals() -> None:
    import resource

    # A native Qt crash must fail pytest without generating a core dump.
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    address = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    assert address.startswith("unix:")
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = address

    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtDBus import QDBusConnection, QDBusMessage

    from mutaui.services.power_events import PowerEvent, install_linux_logind_power_event_monitor

    app = QCoreApplication([])
    system_bus = QDBusConnection.systemBus()
    emitter_name = "mutaui-test-logind"
    emitter = QDBusConnection.connectToBus(address, emitter_name)
    assert system_bus.isConnected() and emitter.isConnected()
    assert emitter.registerService("org.freedesktop.login1")

    observed: list[PowerEvent] = []
    monitor = install_linux_logind_power_event_monitor(app, observed.append)
    assert monitor is not None
    try:
        for index, starting in enumerate((True, False), start=1):
            signal = QDBusMessage.createSignal(
                "/org/freedesktop/login1",
                "org.freedesktop.login1.Manager",
                "PrepareForSleep",
            )
            signal.setArguments([starting])
            assert emitter.send(signal)
            deadline = time.monotonic() + 4
            while len(observed) < index and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.01)
            assert observed == ["sleep", "wake"][:index]
    finally:
        monitor.stop()
        emitter.unregisterService("org.freedesktop.login1")
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QDBusConnection.disconnectFromBus(emitter_name)
        QDBusConnection.disconnectFromBus(system_bus.name())
        app.processEvents()


if __name__ == "__main__":
    _exercise_logind_signals()
