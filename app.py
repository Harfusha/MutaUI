"""Mutagen Control 8.2 — Windows desktop companion for Mutagen CLI.

Start with: python app.py
Preview (offline demo, actions disabled): python app.py --demo
"""

from __future__ import annotations

import os as _os
import sqlite3 as _sqlite3
import sys as _sys
import tempfile as _tempfile
import time as _time
import traceback as _traceback
from contextlib import suppress as _suppress
from pathlib import Path as _Path

_SOURCE_PACKAGE_PATH = _Path(__file__).resolve().parent / "src"
if _SOURCE_PACKAGE_PATH.is_dir() and str(_SOURCE_PACKAGE_PATH) not in _sys.path:
    _sys.path.insert(0, str(_SOURCE_PACKAGE_PATH))

_DLL_DIRECTORY_HANDLES = []
if getattr(_sys, "frozen", False) and hasattr(_os, "add_dll_directory"):
    _bundle_root = _Path(_sys.__dict__["_MEIPASS"])
    _dll_directories = (_bundle_root / "PySide6", _bundle_root / "shiboken6")
    _os.environ["PATH"] = _os.pathsep.join(
        [*(str(path) for path in _dll_directories), str(_bundle_root), _os.environ.get("PATH", "")]
    )
    for _dll_directory in _dll_directories:
        if _dll_directory.is_dir():
            _DLL_DIRECTORY_HANDLES.append(_os.add_dll_directory(str(_dll_directory)))
elif _sys.platform == "win32" and hasattr(_os, "add_dll_directory"):
    try:
        import importlib.util as _importlib_util

        _spec = _importlib_util.find_spec("PySide6")
        if _spec and _spec.origin:
            _pyside_package = _Path(_spec.origin).parent
            if _pyside_package.is_dir():
                _DLL_DIRECTORY_HANDLES.append(_os.add_dll_directory(str(_pyside_package)))
            _shiboken_package = _pyside_package.parent / "shiboken6"
            if _shiboken_package.is_dir():
                _DLL_DIRECTORY_HANDLES.append(_os.add_dll_directory(str(_shiboken_package)))
    except Exception:
        pass

from PySide6.QtWidgets import QApplication as _QApplication

from mutaui import __version__ as _APP_VERSION
from mutaui.adapters.settings import (
    SettingsLoad as _SettingsLoad,
)
from mutaui.adapters.settings import (
    SettingsValidationError as _SettingsValidationError,
)
from mutaui.adapters.settings import (
    load_settings as _load_settings,
)
from mutaui.adapters.settings import (
    migrate_legacy_profile as _migrate_legacy_profile,
)
from mutaui.adapters.settings import (
    migrate_settings_file as _migrate_settings_file,
)
from mutaui.adapters.settings import (
    settings_path as _settings_path,
)
from mutaui.services.monitoring import migrate_history_database as _migrate_history_database
from mutaui.ui.main_window import MainWindow

del annotations

__all__ = [
    "MainWindow",
    "main",
]


def main() -> int:
    from mutaui.services.command_line import parse_launch_command

    launch = parse_launch_command(_sys.argv[1:])
    if launch.version:
        print(_APP_VERSION)
        return 0
    if launch.linux_file_manager_action:
        from mutaui.services.linux_file_manager_integration import (
            IntegrationError,
            install_linux_file_manager_integration,
            is_transient_extraction_path,
            migrate_linux_file_manager_integration,
            remove_linux_file_manager_integration,
        )

        try:
            if launch.linux_file_manager_action == "install":
                if _sys.platform != "linux":
                    raise IntegrationError("Linux only: file-manager integration is unavailable.")
                if not getattr(_sys, "frozen", False):
                    raise IntegrationError(
                        "Install the packaged AppImage first; source-mode integration is unsupported."
                    )
                appimage_env = _os.environ.get("APPIMAGE", "").strip()
                if appimage_env:
                    binary = _Path(appimage_env).resolve()
                else:
                    exe = _Path(_sys.executable).resolve()
                    if is_transient_extraction_path(exe):
                        raise IntegrationError(
                            "Cannot register integration from temporary AppImage extraction directory. "
                            "Please run via the AppImage file directly or set the APPIMAGE environment variable "
                            "to the persistent AppImage path."
                        )
                    binary = exe
                result = install_linux_file_manager_integration(binary)
            elif launch.linux_file_manager_action == "migrate":
                if _sys.platform != "linux":
                    raise IntegrationError("Linux only: file-manager integration is unavailable.")
                if not getattr(_sys, "frozen", False):
                    raise IntegrationError(
                        "Run the migration from the installed packaged AppImage."
                    )
                appimage_env = _os.environ.get("APPIMAGE", "").strip()
                binary = (
                    _Path(appimage_env).resolve()
                    if appimage_env
                    else _Path(_sys.executable).resolve()
                )
                if is_transient_extraction_path(binary):
                    raise IntegrationError(
                        "Migration requires the persistent AppImage path; set APPIMAGE if needed."
                    )
                result = migrate_linux_file_manager_integration(binary)
            else:
                result = remove_linux_file_manager_integration()
        except IntegrationError as exc:
            print(f"Mutagen Control: {exc}", file=_sys.stderr)
            return 2
        print(f"Mutagen Control Linux integration: {result}")
        return 0
    self_test = launch.self_test
    self_test_profile = None
    if self_test:
        # A packaged EXE can prove it can load Qt and construct every page,
        # without touching the user's live Mutagen sessions.
        _os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

        if (
            "MUTAGEN_CONTROL_CONFIG_DIR" not in _os.environ
            and "MUTAUI_SELF_TEST_EXPECT_RECOVERED_THEME" not in _os.environ
        ):
            self_test_profile = _tempfile.TemporaryDirectory(prefix="mutaui-self-test-profile-")
            _os.environ["MUTAGEN_CONTROL_CONFIG_DIR"] = self_test_profile.name

        result_path = _Path(
            _os.environ.get(
                "MUTAUI_SELF_TEST_LOG",
                str(_Path(_tempfile.gettempdir()) / "mutagen-control-self-test.log"),
            )
        )
        result_path.write_text("Self-test started.\n", encoding="utf-8")
    # Windows taskbar icon groups the application with its native window.
    import sys

    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MutagenControl.Desktop")
        except Exception:
            pass
    app = _QApplication([_sys.argv[0]])
    app.setApplicationName("Mutagen Control")
    app.setOrganizationName("MutagenControl")
    app.setQuitOnLastWindowClosed(False)
    if self_test:
        window = None
        try:
            _prepare_profile_data()
            result_path.write_text("Qt initialized; building demo window.\n", encoding="utf-8")
            history_path = _os.environ.get("MUTAUI_SELF_TEST_HISTORY_PATH")
            window = (
                MainWindow(demo=True)
                if history_path is None
                else MainWindow(demo=True, history_path=history_path)
            )
            expected_theme = _os.environ.get("MUTAUI_SELF_TEST_EXPECT_RECOVERED_THEME")
            if expected_theme is not None and window.conf.get("theme") != expected_theme:
                raise AssertionError(
                    "Packaged settings recovery did not restore the expected state."
                )
            if (
                history_path is not None
                and _Path(window.history.path).resolve() != _Path(history_path).resolve()
            ):
                raise AssertionError(
                    "Packaged self-test did not open the requested history database."
                )
            result_path.write_text("Demo window built; rendering pages.\n", encoding="utf-8")
            window.show()
            app.processEvents()
            window.apply_snapshot(window.snapshot)
            for index in range(window.pages.count()):
                window.set_page(index)
                app.processEvents()
            result_path.write_text("Pages rendered; checking server groups.\n", encoding="utf-8")
            import shiboken6

            assert shiboken6.isValid(window.cpu_chart)
            assert shiboken6.isValid(window.mem_chart)
            assert shiboken6.isValid(window.register_message)
            window.set_page(10)
            for index in range(window.server_selector.count()):
                window.server_selector.setCurrentIndex(index)
                assert window.server_sync_table.rowCount() == len(
                    window.server_targets("sync", "server")
                )
                assert window.server_forward_table.rowCount() == len(
                    window.server_targets("forward", "server")
                )
            result_path.write_text("Testing packaged project hook consent.\n", encoding="utf-8")
            from mutaui.services.packaged_project_acceptance import run_project_hook_acceptance

            run_project_hook_acceptance()
            exit_code = 0
        except Exception:
            result_path.write_text(_traceback.format_exc(), encoding="utf-8")
            exit_code = 1
        finally:
            if window is not None:
                # A demo page may enqueue an action callback while Qt events
                # are pumped; self-test has no operator to answer its dialog.
                window.pending_action = False
                window._allow_exit = True
                pool = getattr(window, "pool", None)
                if pool is not None:
                    pool.waitForDone(8_000)
                    app.processEvents()
                window.close()
        if self_test_profile is not None:
            try:
                history = getattr(window, "history", None)
                close_history = getattr(history, "close", None)
                if callable(close_history):
                    with _suppress(Exception):
                        close_history()
            finally:
                if _os.environ.get("MUTAGEN_CONTROL_CONFIG_DIR") == self_test_profile.name:
                    _os.environ.pop("MUTAGEN_CONTROL_CONFIG_DIR", None)
                self_test_profile.cleanup()
        if exit_code == 0:
            suffix = " Settings recovery and file-backed history reopened." if history_path else ""
            result_path.write_text(
                f"OK: UI pages and server groups rendered. Project hook consent verified.{suffix}\n",
                encoding="utf-8",
            )
        # The windowed PyInstaller bootloader can retain worker threads after
        # the test window closes; explicit process status is the CI contract.
        _os._exit(exit_code)
    from mutaui.services.instance_lifecycle import (
        InstanceLifecycleError,
        SingleInstanceBroker,
    )

    broker = SingleInstanceBroker()
    try:
        primary = broker.start_or_forward(launch.instance_message())
    except InstanceLifecycleError as exc:
        print(f"Mutagen Control: {exc}", file=_sys.stderr)
        return 2
    if not primary:
        return 0
    try:
        prepared_settings = _prepare_profile_data()
    except (OSError, _SettingsValidationError, _sqlite3.DatabaseError) as exc:
        print(f"Mutagen Control: data migration failed: {exc}", file=_sys.stderr)
        return 2
    window = MainWindow(demo=launch.demo, initial_settings=prepared_settings)
    from mutaui.services.power_events import install_platform_power_event_monitor

    window._power_event_monitor = install_platform_power_event_monitor(
        app,
        lambda event: window.health_tracker.note_environment_event(event, now=_time.monotonic()),
    )
    if window._power_event_monitor is not None and hasattr(window._power_event_monitor, "stop"):
        app.aboutToQuit.connect(window._power_event_monitor.stop)
    broker.request_received.connect(window.handle_launch_request)
    window.show()
    if launch.command != "focus":
        window.handle_launch_request(launch.instance_message())
    return app.exec()


def _prepare_profile_data() -> _SettingsLoad | None:
    _migrate_legacy_profile()
    settings_file = _settings_path()
    loaded = None
    if settings_file.is_file():
        loaded = _load_settings(settings_file)
        _migrate_settings_file(settings_file)
        current = _load_settings(settings_file)
        loaded = _SettingsLoad(
            current.values, tuple(dict.fromkeys(loaded.warnings + current.warnings))
        )
    history_path = _os.environ.get("MUTAUI_SELF_TEST_HISTORY_PATH")
    _migrate_history_database(history_path or settings_file.with_name("metrics.sqlite3"))
    return loaded


if __name__ == "__main__":
    _sys.exit(main())
