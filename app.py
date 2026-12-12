"""Mutagen Control — desktop companion for the native Mutagen CLI.

Start with: python app.py
Preview (offline demo, actions disabled): python app.py --demo
"""

from __future__ import annotations

import json as _json
import os as _os
import sqlite3 as _sqlite3
import sys as _sys
import tempfile as _tempfile
import time as _time
import traceback as _traceback
from collections.abc import Iterator as _Iterator
from contextlib import contextmanager as _contextmanager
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
from PySide6.QtWidgets import QMessageBox as _QMessageBox

from mutaui import __version__ as _APP_VERSION
from mutaui.adapters.private_files import read_private_bytes as _read_private_bytes
from mutaui.adapters.settings import (
    MAX_SETTINGS_BYTES as _MAX_SETTINGS_BYTES,
)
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
from mutaui.services.command_line import LaunchCommand as _LaunchCommand
from mutaui.services.command_line import write_launch_output as _write_launch_output
from mutaui.services.monitoring import migrate_history_database as _migrate_history_database
from mutaui.services.portable_import import recover_portable_import as _recover_portable_import
from mutaui.ui.main_window import MainWindow

del annotations

__all__ = [
    "MainWindow",
    "main",
]


def main() -> int:
    from mutaui.ui.project_watch_child import run_private_entrypoint

    private_result = run_private_entrypoint(_sys.argv[1:])
    if private_result is not None:
        return private_result
    from mutaui.services.command_line import parse_launch_command, write_launch_output

    launch = parse_launch_command(_sys.argv[1:])
    if launch.version:
        return 0 if write_launch_output(f"{_APP_VERSION}\n") else 1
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
    with _isolated_launch_profile(launch):
        return _run_gui(launch)


@_contextmanager
def _isolated_launch_profile(launch: _LaunchCommand) -> _Iterator[None]:
    previous_profile = _os.environ.get("MUTAGEN_CONTROL_CONFIG_DIR")
    previous_qt_platform = _os.environ.get("QT_QPA_PLATFORM")
    temporary = None
    recovery_history = _os.environ.get("MUTAUI_SELF_TEST_HISTORY_PATH")
    if launch.demo or (
        launch.self_test
        and previous_profile is None
        and recovery_history is None
        and "MUTAUI_SELF_TEST_EXPECT_RECOVERED_THEME" not in _os.environ
    ):
        temporary = _tempfile.TemporaryDirectory(
            prefix="mutaui-demo-profile-" if launch.demo else "mutaui-self-test-profile-"
        )
        _os.environ["MUTAGEN_CONTROL_CONFIG_DIR"] = temporary.name
    elif launch.self_test and previous_profile is None and recovery_history is not None:
        _os.environ["MUTAGEN_CONTROL_CONFIG_DIR"] = str(_Path(recovery_history).parent)
    if launch.self_test:
        _os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        yield
    finally:
        if previous_profile is None:
            _os.environ.pop("MUTAGEN_CONTROL_CONFIG_DIR", None)
        else:
            _os.environ["MUTAGEN_CONTROL_CONFIG_DIR"] = previous_profile
        if previous_qt_platform is None:
            _os.environ.pop("QT_QPA_PLATFORM", None)
        else:
            _os.environ["QT_QPA_PLATFORM"] = previous_qt_platform
        if temporary is not None:
            temporary.cleanup()


def _run_gui(launch: _LaunchCommand) -> int:
    self_test = launch.self_test
    if self_test:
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
            if _sys.platform == "darwin":
                from mutaui.platform.macos.power_monitor import install_macos_power_event_monitor

                monitor = install_macos_power_event_monitor(app, lambda _event: None)
                if monitor is None:
                    raise RuntimeError(
                        "Packaged AppKit power notification observer is unavailable."
                    )
                monitor.stop()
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
                window._shutdown_pending = True
                for timer_name in ("timer", "metric_timer", "tail_timer"):
                    timer = getattr(window, timer_name, None)
                    if timer is not None:
                        timer.stop()
                pool = getattr(window, "pool", None)
                if pool is not None:
                    if not pool.waitForDone(8_000):
                        result_path.write_text(
                            "FAILED: background workers did not finish within the shutdown deadline.\n",
                            encoding="utf-8",
                        )
                        # A stuck native thread cannot be safely cancelled. This
                        # exceptional exit is a failure, never a success shortcut.
                        _os._exit(1)
                    app.processEvents()
                window.close()
                history = getattr(window, "history", None)
                close_history = getattr(history, "close", None)
                if callable(close_history):
                    with _suppress(Exception):
                        close_history()
                app.processEvents()
        if exit_code == 0:
            suffix = " Settings recovery and file-backed history reopened." if history_path else ""
            result_path.write_text(
                f"OK: UI pages and server groups rendered. Project hook consent verified.{suffix}\n",
                encoding="utf-8",
            )
        return exit_code
    from mutaui.services.instance_lifecycle import (
        InstanceLifecycleError,
        SingleInstanceBroker,
    )

    broker = None
    try:
        try:
            broker = SingleInstanceBroker()
            primary = broker.start_or_forward(launch.instance_message())
        except (InstanceLifecycleError, OSError) as exc:
            _write_launch_output(f"Mutagen Control: {exc}\n", error=True)
            _show_startup_error(
                app,
                launch,
                "Mutagen Control could not safely establish single-instance coordination.",
                "Nepodařilo se bezpečně zajistit koordinaci jediné instance Mutagen Control.",
                str(exc),
            )
            return 2
        if not primary:
            return 0
        try:
            prepared_settings = _prepare_profile_data()
        except (OSError, _SettingsValidationError, _sqlite3.DatabaseError) as exc:
            _write_launch_output(f"Mutagen Control: data migration failed: {exc}\n", error=True)
            _show_startup_error(
                app,
                launch,
                "Mutagen Control could not safely prepare its profile.",
                "Profil Mutagen Control se nepodařilo bezpečně připravit.",
                str(exc),
            )
            return 2
        window = MainWindow(
            demo=launch.demo,
            initial_settings=prepared_settings,
            show_startup_onboarding=launch.command == "focus",
        )
        from mutaui.services.power_events import install_platform_power_event_monitor

        window._power_event_monitor = install_platform_power_event_monitor(
            app,
            lambda event: window.health_tracker.note_environment_event(
                event, now=_time.monotonic()
            ),
        )
        if window._power_event_monitor is not None and hasattr(window._power_event_monitor, "stop"):
            app.aboutToQuit.connect(window._power_event_monitor.stop)
        broker.request_received.connect(window.handle_launch_request)
        window.show()
        if launch.command != "focus":
            window.handle_launch_request(launch.instance_message())
        return app.exec()
    finally:
        if broker is not None:
            broker.close()


def _show_startup_error(
    app: _QApplication,
    launch: _LaunchCommand,
    english_message: str,
    czech_message: str,
    detail: str,
) -> None:
    """Show startup failures only for an interactive primary GUI launch."""
    if (
        launch.command == "doctor"
        or launch.demo
        or launch.self_test
        or _QApplication.instance() is not app
    ):
        return
    try:
        payload = _read_private_bytes(_settings_path(), limit=_MAX_SETTINGS_BYTES)
        settings = _json.loads(payload.decode("utf-8")) if payload is not None else None
        language = "cs" if isinstance(settings, dict) and settings.get("language") == "cs" else "en"
    except (OSError, UnicodeError, ValueError, RecursionError):
        language = "en"
    if language == "cs":
        title = "Mutagen Control se nepodařilo spustit"
        message = f"{czech_message}\n\nPodrobnosti: {detail}"
    else:
        title = "Mutagen Control could not start"
        message = f"{english_message}\n\nDetails: {detail}"
    _QMessageBox.critical(None, title, message)


def _prepare_profile_data() -> _SettingsLoad | None:
    settings_file = _settings_path()
    _recover_portable_import(settings_file)
    _migrate_legacy_profile()
    loaded = None
    warnings: tuple[str, ...] = ()
    if settings_file.is_file():
        loaded = _load_settings(settings_file)
        try:
            _migrate_settings_file(settings_file)
        except _SettingsValidationError as exc:
            # Keep corrupt/future data untouched and expose the validated in-memory
            # settings with a visible warning. The writer also rejects future data.
            warnings = (f"Settings were preserved without migration: {exc}",)
        current = _load_settings(settings_file)
        loaded = _SettingsLoad(
            current.values, tuple(dict.fromkeys(loaded.warnings + current.warnings + warnings))
        )
    history_path = _os.environ.get("MUTAUI_SELF_TEST_HISTORY_PATH")
    try:
        _migrate_history_database(history_path or settings_file.with_name("metrics.sqlite3"))
    except (OSError, _sqlite3.DatabaseError) as exc:
        if history_path is not None:
            # Installer/recovery acceptance explicitly requires this database.
            raise
        current = loaded or _load_settings(settings_file)
        loaded = _SettingsLoad(
            current.values,
            current.warnings
            + (f"Persistent history is unavailable; using in-memory history: {exc}",),
        )
    return loaded


if __name__ == "__main__":
    _sys.exit(main())
