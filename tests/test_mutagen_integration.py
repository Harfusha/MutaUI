"""Opt-in local-daemon integration test; never touches the user's normal daemon."""

import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Lock

import pytest

from mutaui.adapters.cli_executor import MutagenCliExecutor
from mutaui.adapters.mutagen_client import MutagenClient, MutagenError
from mutaui.adapters.mutagen_snapshot import from_session_dict
from mutaui.projects.native_project import load_native_project
from mutaui.projects.project_actions import (
    ProjectActionError,
    execute_project_action,
    plan_project_action,
    prepare_action_plan,
)
from mutaui.services.action_planner import ActionPlanner, ActionPlanningError, ActionRequest
from mutaui.services.conflict_inspector import conflicts_for_snapshot
from mutaui.services.conflict_resolver import (
    MANUAL_RESOLUTION_ENABLED,
    ManualFlushOutcome,
    apply_manual_resolution,
    manual_resolution_fingerprint,
    prepare_manual_resolution,
)
from mutaui.services.forward_configuration import (
    extract_forward_configuration,
    forward_configuration_rows,
    forward_replacement_values,
    render_forward_replacement_arguments,
)
from mutaui.services.ignore_presets import path_aware_ignore_rule
from mutaui.services.reconfiguration import (
    build_reconfiguration_preview,
    extract_sync_configuration,
    validate_native_command_snapshot,
)
from mutaui.services.replacement import (
    MutagenReplacementBackend,
    ReplacementRequest,
    replace_non_project_session,
)
from mutaui.services.replacement_command import render_sync_replacement_arguments
from mutaui.services.session_provenance import SessionProvenanceStore
from mutaui.ui.onboarding import detect_binary_architectures


@pytest.fixture
def short_daemon_data_dir():
    """Unique short path for Mutagen daemon IPC, with test-owned cleanup."""
    root = Path(tempfile.mkdtemp(prefix="mu-", dir="/tmp" if os.name != "nt" else None))
    try:
        yield root / "data"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _mutagen_binary():
    return (
        os.environ.get("MUTAGEN_BINARY") or shutil.which("mutagen") or shutil.which("mutagen.exe")
    )


def _close_gui_window(window):
    """Complete the GUI lifecycle even when startup single-shot timers are disabled."""
    from PySide6.QtCore import QCoreApplication, QEvent

    window._allow_exit = True
    window._shutdown_pending = True
    window._refresh_again = False
    window.timer.stop()
    window.metric_timer.stop()
    window.tail_timer.stop()
    assert window.pool.waitForDone(10000), "GUI worker did not finish during test cleanup"
    dispatcher = window._worker_dispatcher
    if dispatcher is not None:
        # waitForDone joins native work, not the queued GUI completion that
        # removes task IDs and callbacks. Drain that bridge before closing.
        QCoreApplication.sendPostedEvents(dispatcher, QEvent.Type.MetaCall)
    assert not window.workers
    assert not window._worker_callbacks
    if window.recorder is not None:
        assert window.recorder.close(timeout=10), window.recorder.last_error
    # The tests replace QTimer.singleShot to suppress startup jobs. An initial
    # asynchronous recorder close would otherwise suppress its own retry too.
    assert window.close(), "GUI did not accept close after workers and recorder finished"
    assert window._worker_dispatcher is None
    if dispatcher is not None:
        QCoreApplication.sendPostedEvents(dispatcher, QEvent.Type.DeferredDelete)
    window.deleteLater()
    QCoreApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)


def _mutagen_process_ids(binary: str | Path, data_directory: Path) -> set[int]:
    import psutil

    expected_binary = os.path.normcase(os.path.realpath(binary))
    expected_data_directory = os.path.normcase(os.path.realpath(data_directory))
    found = set()
    for process in psutil.process_iter(["pid", "exe", "environ"]):
        try:
            info = process.info
            executable = info.get("exe")
            environment = info.get("environ") or {}
            process_data_directory = environment.get("MUTAGEN_DATA_DIRECTORY")
            if (
                executable
                and os.path.normcase(os.path.realpath(executable)) == expected_binary
                and process_data_directory
                and os.path.normcase(os.path.realpath(process_data_directory))
                == expected_data_directory
            ):
                found.add(int(info["pid"]))
        except (
            psutil.AccessDenied,
            psutil.NoSuchProcess,
            psutil.ZombieProcess,
            OSError,
            ValueError,
        ):
            continue
    return found


def test_mutagen_process_enumeration_filters_to_isolated_data_directory(monkeypatch, tmp_path):
    from types import SimpleNamespace

    import psutil

    binary = tmp_path / "mutagen.exe"
    data_directory = tmp_path / "isolated-data"
    processes = [
        SimpleNamespace(
            info={
                "pid": 101,
                "exe": str(binary),
                "environ": {"MUTAGEN_DATA_DIRECTORY": str(data_directory)},
            }
        ),
        SimpleNamespace(
            info={
                "pid": 202,
                "exe": str(binary),
                "environ": {"MUTAGEN_DATA_DIRECTORY": str(tmp_path / "other-data")},
            }
        ),
        SimpleNamespace(
            info={
                "pid": 303,
                "exe": str(tmp_path / "other-mutagen.exe"),
                "environ": {"MUTAGEN_DATA_DIRECTORY": str(data_directory)},
            }
        ),
    ]
    monkeypatch.setattr(psutil, "process_iter", lambda _attrs: processes)

    assert _mutagen_process_ids(str(binary), data_directory) == {101}


def _start_daemon_ready(client: MutagenClient, timeout: float = 20.0) -> None:
    """Start the isolated daemon and poll until it actively responds to queries."""
    client.command(["daemon", "start"], timeout=timeout)
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        try:
            client.command(
                ["sync", "list", "--template", "{{ json . }}"],
                timeout=5,
                readonly=True,
            )
            client.command(
                ["forward", "list", "--template", "{{ json . }}"],
                timeout=5,
                readonly=True,
            )
            return
        except MutagenError as exc:
            last_error = str(exc)
            err_lower = last_error.casefold()
            if "unable to connect to daemon" not in err_lower and "timed out" not in err_lower:
                raise
            time.sleep(0.2)
        except Exception as exc:
            last_error = str(exc)
            time.sleep(0.2)
    raise TimeoutError(
        f"Isolated Mutagen daemon failed to become ready within {timeout}s: {last_error}"
    )


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_installed_mutagen_binary_architecture_is_detectable():
    assert detect_binary_architectures(_mutagen_binary())


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_real_mutagen_safe_report_export_uses_isolated_cli_snapshot(
    tmp_path, monkeypatch, short_daemon_data_dir
):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication, QFileDialog

    import app as app_module

    binary = _mutagen_binary()
    daemon_data = short_daemon_data_dir
    destination = tmp_path / "safe-report.json"
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(daemon_data))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(QTimer, "singleShot", lambda *_args: None)
    import mutaui.adapters.mutagen_client as mutagen_client_module

    monkeypatch.setattr(
        mutagen_client_module, "read_registration", lambda _binary: ("unregistered", "")
    )
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(destination), "JSON (*.json)"),
    )

    client = MutagenClient(binary)
    window = None
    daemon_started = False
    try:
        _start_daemon_ready(client)
        daemon_started = True

        qapp = QApplication.instance() or QApplication([])
        assert qapp is not None
        window = app_module.MainWindow(demo=False, history_path=tmp_path / "history.sqlite")
        window.client = client
        window._version_cache = ("", 0.0, "")
        window.timer.stop()
        window.metric_timer.stop()
        window.tail_timer.stop()

        loop = QEventLoop()
        wait_timer = QTimer()
        wait_timer.setInterval(10)

        def finish_when_snapshot_is_ready():
            observed = window.snapshot
            if (
                (observed.sync_observed_at and observed.forward_observed_at)
                or not window.pending_poll
                or time.monotonic() >= deadline
            ):
                loop.quit()

        deadline = time.monotonic() + 20
        wait_timer.timeout.connect(finish_when_snapshot_is_ready)
        wait_timer.start()
        window.refresh(force=True)
        loop.exec()
        wait_timer.stop()

        snapshot = window.snapshot
        assert not window.pending_poll
        assert snapshot.daemon
        assert snapshot.sync_observed_at is not None
        assert snapshot.forward_observed_at is not None
        assert snapshot.version

        window.export_safe_report()

        exported = json.loads(destination.read_text(encoding="utf-8"))
        payload = json.dumps(exported, ensure_ascii=False)
        assert exported["schema"] == "mutagen-control-safe-diagnostics-v2"
        assert exported["daemon_running"] is True
        assert exported["mutagen_version"] != "unknown"
        assert str(binary) not in payload
        assert str(daemon_data) not in payload
    finally:
        if window is not None:
            _close_gui_window(window)
        if daemon_started:
            with suppress(Exception):
                client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_frozen_real_mutagen_refresh_does_not_spawn_process_storm(
    tmp_path, monkeypatch, short_daemon_data_dir
):
    import psutil
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication

    import app as app_module

    binary = _mutagen_binary()
    daemon_data = short_daemon_data_dir
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(daemon_data))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")

    def binary_process_ids():
        return _mutagen_process_ids(binary, daemon_data)

    client = MutagenClient(binary)
    before_daemon = binary_process_ids()
    daemon_pid = None
    window = None
    try:
        _start_daemon_ready(client)
        new_daemons = binary_process_ids() - before_daemon
        assert len(new_daemons) == 1
        daemon_pid = new_daemons.pop()
        daemon = psutil.Process(daemon_pid)
        qapp = QApplication.instance() or QApplication([])
        assert qapp is not None
        monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
        monkeypatch.setattr(QTimer, "singleShot", lambda *_args: None)
        import mutaui.adapters.mutagen_client as mutagen_client_module

        monkeypatch.setattr(
            mutagen_client_module, "read_registration", lambda _binary: ("unregistered", "")
        )
        window = app_module.MainWindow(demo=False, history_path=tmp_path / "history.sqlite")
        window.client = type("ClientRef", (), {"binary": binary})()
        window._version_cache = ("3.2.1", time.monotonic(), binary)
        window.timer.stop()
        window.metric_timer.stop()
        window.tail_timer.stop()

        event_loop = QEventLoop()
        pulse_times = []
        max_pulse_gap = 0.0
        refresh_requests = 0
        peak_cli_processes = 0

        def record_pulse():
            nonlocal max_pulse_gap
            now = time.monotonic()
            if pulse_times:
                max_pulse_gap = max(max_pulse_gap, now - pulse_times[-1])
            pulse_times.append(now)
            if refresh_requests >= 20 and len(pulse_times) >= 40:
                event_loop.quit()

        pulse_timer = QTimer()
        pulse_timer.setInterval(10)
        pulse_timer.timeout.connect(record_pulse)
        request_timer = QTimer()
        request_timer.setInterval(50)

        def request_refresh():
            nonlocal refresh_requests
            if refresh_requests >= 20:
                request_timer.stop()
                if len(pulse_times) >= 40:
                    event_loop.quit()
                return
            window.refresh(force=refresh_requests % 2 == 0)
            refresh_requests += 1
            if refresh_requests >= 20:
                request_timer.stop()
                if len(pulse_times) >= 40:
                    event_loop.quit()

        request_timer.timeout.connect(request_refresh)
        observed_cli = Event()
        process_lock = Lock()
        launched_processes = []
        original_popen = subprocess.Popen

        def track_cli_process(*args, **kwargs):
            nonlocal peak_cli_processes
            argv = args[0] if args else kwargs.get("args")
            environment = kwargs.get("env") or {}
            is_isolated_cli = (
                isinstance(argv, (list, tuple))
                and bool(argv)
                and os.path.normcase(os.path.realpath(argv[0]))
                == os.path.normcase(os.path.realpath(binary))
                and environment.get("MUTAGEN_DATA_DIRECTORY") == str(daemon_data)
            )
            if is_isolated_cli:
                with process_lock:
                    process = original_popen(*args, **kwargs)
                    launched_processes[:] = [p for p in launched_processes if p.poll() is None]
                    launched_processes.append(process)
                    peak_cli_processes = max(peak_cli_processes, len(launched_processes))
                    observed_cli.set()
                    return process
            return original_popen(*args, **kwargs)

        monkeypatch.setattr(mutagen_client_module.subprocess, "Popen", track_cli_process)

        stop_timer = QTimer()
        stop_timer.setSingleShot(True)
        stop_timer.timeout.connect(event_loop.quit)

        daemon.suspend()
        window.refresh()
        try:
            assert observed_cli.wait(30), "Isolated Mutagen CLI was not observed."
            pulse_timer.start()
            request_timer.start()
            stop_timer.start(10000)
            event_loop.exec()
        finally:
            pulse_timer.stop()
            request_timer.stop()
            stop_timer.stop()

        assert refresh_requests >= 15
        assert len(pulse_times) >= 40
        assert max_pulse_gap < 1.5
        assert window.pending_poll is True
        assert peak_cli_processes in (1, 2)
    finally:
        if window is not None:
            window._refresh_again = False
        if daemon_pid is not None:
            with suppress(psutil.NoSuchProcess):
                daemon = psutil.Process(daemon_pid)
                if daemon.status() == psutil.STATUS_STOPPED:
                    daemon.resume()
        if window is not None:
            _close_gui_window(window)
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_paused_local_session_stays_paused_after_daemon_restart(
    tmp_path, monkeypatch, short_daemon_data_dir
):
    alpha, beta = tmp_path / "alpha", tmp_path / "beta"
    alpha.mkdir()
    beta.mkdir()
    marker = alpha / "paused-crash.txt"
    marker.write_text("preserve this file", encoding="utf-8")
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(short_daemon_data_dir))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    client = MutagenClient(_mutagen_binary())
    name = "mutaui-pause-" + uuid.uuid4().hex[:12]
    try:
        _start_daemon_ready(client)
        client.command(
            [
                "sync",
                "create",
                "--no-global-configuration",
                f"--name={name}",
                str(alpha),
                str(beta),
            ],
            timeout=45,
        )
        before = client.list_sessions_checked("sync")
        matches = [row for row in before.sessions if row.get("name") == name]
        assert not before.incomplete and len(matches) == 1
        assert matches[0].get("paused") is False
        identifier = matches[0]["identifier"]
        client.command(["sync", "flush", identifier], timeout=45)
        assert (beta / marker.name).read_text(encoding="utf-8") == "preserve this file"
        client.execute(
            "sync",
            "pause",
            identifier,
            operator_consent=True,
            expected_preflight_fingerprint=client.session_preflight_fingerprint(matches),
        )
        paused = client.list_sessions_checked("sync")
        matches = [row for row in paused.sessions if row.get("identifier") == identifier]
        assert not paused.incomplete and len(matches) == 1 and matches[0].get("paused") is True

        quarantine = tmp_path / "quarantined-original"
        crashed = subprocess.run(
            [
                sys.executable,
                "-c",
                "import os,sys; os.rename(sys.argv[1], sys.argv[2]); os._exit(37)",
                str(marker),
                str(quarantine),
            ],
            check=False,
        )
        assert crashed.returncode == 37
        assert (
            not marker.exists() and quarantine.read_text(encoding="utf-8") == "preserve this file"
        )

        client.command(["daemon", "stop"], timeout=20)
        _start_daemon_ready(client)
        after = client.list_sessions_checked("sync")
        matches = [row for row in after.sessions if row.get("identifier") == identifier]
        assert not after.incomplete and len(matches) == 1
        assert matches[0].get("paused") is True
        assert (beta / marker.name).read_text(encoding="utf-8") == "preserve this file"
        assert quarantine.read_text(encoding="utf-8") == "preserve this file"

        quarantine.rename(marker)
        marker.write_text("updated while paused", encoding="utf-8")
        client.execute(
            "sync",
            "resume",
            identifier,
            operator_consent=True,
            expected_preflight_fingerprint=client.session_preflight_fingerprint(matches),
        )
        client.command(["sync", "flush", identifier], timeout=45)
        resumed = client.list_sessions_checked("sync")
        matches = [row for row in resumed.sessions if row.get("identifier") == identifier]
        assert not resumed.incomplete and len(matches) == 1 and matches[0].get("paused") is False
        assert (beta / marker.name).read_text(encoding="utf-8") == "updated while paused"
    finally:
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_real_conflict_pause_guard_uses_exact_session(tmp_path, monkeypatch, short_daemon_data_dir):
    from mutaui.services.conflict_session_guard import with_paused_conflict_session

    alpha, beta = tmp_path / "alpha", tmp_path / "beta"
    alpha.mkdir()
    beta.mkdir()
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(short_daemon_data_dir))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    client = MutagenClient(_mutagen_binary())
    name = "mutaui-guard-" + uuid.uuid4().hex[:12]
    try:
        _start_daemon_ready(client)
        client.command(
            [
                "sync",
                "create",
                "--no-global-configuration",
                f"--name={name}",
                str(alpha),
                str(beta),
            ],
            timeout=45,
        )
        listing = client.list_sessions_checked("sync")
        matches = [row for row in listing.sessions if row.get("name") == name]
        assert not listing.incomplete and len(matches) == 1
        identifier = matches[0]["identifier"]
        fingerprint = client.session_preflight_fingerprint(matches)
        checks = []

        def exact_scope(current):
            assert not current.incomplete
            assert [row["identifier"] for row in current.sessions] == [identifier]
            checks.append(True)

        def operation(_require_paused):
            current = client.list_sessions_checked("sync")
            assert len(current.sessions) == 1 and current.sessions[0].get("paused") is True
            return "observed"

        assert (
            with_paused_conflict_session(
                client,
                identifier,
                f"APPLY {identifier}",
                True,
                exact_scope,
                operation,
                expected_fingerprint=fingerprint,
            )
            == "observed"
        )
        assert len(checks) == 3
        after = client.list_sessions_checked("sync")
        assert not after.incomplete and len(after.sessions) == 1
        assert after.sessions[0].get("paused") is True
    finally:
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows NTFS journaled installation")
@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
@pytest.mark.parametrize(
    "crash_after_move",
    [
        0,
        1,
        2,
        "external_resume",
        "external_observer",
        "external_resume_before_install",
        "external_observer_before_install",
        "external_resume_during_install",
        "external_resume_after_quarantine",
        "external_observer_after_quarantine",
    ],
)
def test_real_paused_session_survives_windows_journaled_install(
    tmp_path, monkeypatch, short_daemon_data_dir, crash_after_move
):
    import hashlib

    from mutaui.services.conflict_recovery_journal import (
        RecoveryJournalError,
        list_recovery_records,
        restore_journaled_original,
    )
    from mutaui.services.conflict_recovery_windows import (
        hold_windows_conflict_source,
        install_windows_conflict,
    )
    from mutaui.services.conflict_resolver import (
        _file_evidence,
        ensure_conflict_observer_isolation,
    )
    from mutaui.services.conflict_session_guard import (
        PausedConflictError,
        with_paused_conflict_session,
    )

    alpha, beta, backup = (tmp_path / name for name in ("alpha", "beta", "backup"))
    for path in (alpha, beta, backup):
        path.mkdir()
    target, peer = alpha / "item.txt", beta / "item.txt"
    target.write_bytes(b"old")
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(short_daemon_data_dir))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    client = MutagenClient(_mutagen_binary())
    name = "mutaui-journal-" + uuid.uuid4().hex[:12]
    try:
        _start_daemon_ready(client)
        client.command(
            [
                "sync",
                "create",
                "--no-global-configuration",
                "--sync-mode=two-way-safe",
                f"--name={name}",
                str(alpha),
                str(beta),
            ],
            timeout=45,
        )
        listing = client.list_sessions_checked("sync")
        selected = [row for row in listing.sessions if row.get("name") == name]
        assert not listing.incomplete and len(selected) == 1
        identifier = selected[0]["identifier"]
        client.command(["sync", "flush", identifier], timeout=45)
        assert peer.read_bytes() == b"old"
        listing = client.list_sessions_checked("sync")
        selected = [row for row in listing.sessions if row.get("identifier") == identifier]
        assert not listing.incomplete and len(selected) == 1
        client.execute(
            "sync",
            "pause",
            identifier,
            operator_consent=True,
            expected_preflight_fingerprint=client.session_preflight_fingerprint(selected),
        )
        target.write_bytes(b"loser")
        peer.write_bytes(b"winner")
        listing = client.list_sessions_checked("sync")
        paused = [row for row in listing.sessions if row.get("identifier") == identifier]
        assert not listing.incomplete and len(paused) == 1 and paused[0].get("paused") is True
        client.execute(
            "sync",
            "resume",
            identifier,
            operator_consent=True,
            expected_preflight_fingerprint=client.session_preflight_fingerprint(paused),
        )
        deadline = time.monotonic() + 30
        conflict = None
        while time.monotonic() < deadline:
            listing = client.list_sessions_checked("sync")
            selected = [row for row in listing.sessions if row.get("identifier") == identifier]
            assert not listing.incomplete and len(selected) == 1
            snapshot = from_session_dict("sync", selected[0], measured_at=datetime.now(UTC))
            conflict = next(
                (
                    item
                    for item in conflicts_for_snapshot(snapshot)
                    if item.relative_path == "item.txt"
                ),
                None,
            )
            if conflict is not None:
                break
            time.sleep(0.2)
        assert conflict is not None and conflict.native_digest
        if crash_after_move in (
            0,
            "external_resume",
            "external_observer",
            "external_resume_before_install",
            "external_observer_before_install",
            "external_resume_during_install",
            "external_resume_after_quarantine",
            "external_observer_after_quarantine",
        ):
            from mutaui.services import conflict_resolver as resolver
            from mutaui.services import manual_resolution_windows as candidate
            from mutaui.services.manual_resolution_windows import install_paused_windows_plan

            monkeypatch.setattr(resolver, "MANUAL_RESOLUTION_ENABLED", True)
            preview = manual_resolution_fingerprint(
                conflict,
                alpha_root=str(alpha),
                beta_root=str(beta),
                native_digest=conflict.native_digest,
            )
            plan = prepare_manual_resolution(
                ActionPlanner(now=time.monotonic),
                conflict,
                alpha_root=str(alpha),
                beta_root=str(beta),
                winner="beta",
                backup_parent=backup,
                native_digest=conflict.native_digest,
                current_fingerprint=preview,
                typed_confirmation=f"APPLY {identifier}",
            )

            def start_observer():
                client.command(
                    [
                        "sync",
                        "create",
                        "--no-global-configuration",
                        "--sync-mode=two-way-safe",
                        f"--name={name}-observer",
                        str(alpha),
                        str(beta),
                    ],
                    timeout=45,
                )

            if crash_after_move in ("external_resume", "external_observer"):
                original_create = candidate.create_windows_recovery_record

                def external_resume(*args):
                    result = original_create(*args)
                    if crash_after_move == "external_resume":
                        client.command(["sync", "resume", identifier], timeout=45)
                    else:
                        start_observer()
                    return result

                monkeypatch.setattr(candidate, "create_windows_recovery_record", external_resume)
            if crash_after_move in (
                "external_resume_before_install",
                "external_observer_before_install",
            ):
                original_flush = candidate._flush_windows_directory

                def resume_after_proposal(path):
                    original_flush(path)
                    if path.parent == backup and list(path.glob(".mutaui-*.tmp")):
                        if crash_after_move == "external_resume_before_install":
                            client.command(["sync", "resume", identifier], timeout=45)
                        else:
                            start_observer()

                monkeypatch.setattr(candidate, "_flush_windows_directory", resume_after_proposal)
            if crash_after_move == "external_resume_during_install":
                original_install = resolver._windows_quarantine_install

                def resume_under_file_locks(*install_args, **install_kwargs):
                    client.command(["sync", "resume", identifier], timeout=45)
                    return original_install(*install_args, **install_kwargs)

                monkeypatch.setattr(
                    resolver, "_windows_quarantine_install", resume_under_file_locks
                )
            if crash_after_move in (
                "external_resume_after_quarantine",
                "external_observer_after_quarantine",
            ):
                original_rename = resolver._windows_rename_file
                gap_state = {}
                original_conflict_install = candidate.install_windows_conflict

                def track_install_check(
                    root, record, winner, *, check_before_install, private_proposal_security
                ):
                    assert (
                        isinstance(private_proposal_security, bytes) and private_proposal_security
                    )

                    def check():
                        gap_state["checked_before_install"] = True
                        check_before_install()

                    return original_conflict_install(
                        root,
                        record,
                        winner,
                        check_before_install=check,
                        private_proposal_security=private_proposal_security,
                    )

                monkeypatch.setattr(candidate, "install_windows_conflict", track_install_check)

                def resume_in_missing_name_window(set_info, handle, destination):
                    original_rename(set_info, handle, destination)
                    if destination.name == "original":
                        gap_state["target_missing_at_quarantine"] = not target.exists()
                        if crash_after_move == "external_resume_after_quarantine":
                            client.command(["sync", "resume", identifier], timeout=45)
                        else:
                            start_observer()
                            listing = client.list_sessions_checked("sync")
                            observers = [
                                row
                                for row in listing.sessions
                                if row.get("name") == f"{name}-observer"
                            ]
                            assert not listing.incomplete and len(observers) == 1
                            gap_state["observer_active"] = observers[0].get("paused") is False
                            gap_state["observer_identifier"] = observers[0]["identifier"]
                        gap_state["peer_at_quarantine"] = (
                            peer.read_bytes() if peer.exists() else None
                        )

                monkeypatch.setattr(resolver, "_windows_rename_file", resume_in_missing_name_window)
            args = dict(
                consent=True,
                typed_confirmation=f"APPLY {identifier}",
                expected_session_fingerprint=client.session_preflight_fingerprint(selected),
            )
            if crash_after_move in (
                "external_resume",
                "external_observer",
                "external_resume_before_install",
                "external_observer_before_install",
            ):
                with pytest.raises(PausedConflictError):
                    install_paused_windows_plan(plan, client, tmp_path / "journal", **args)
                assert target.read_bytes() == b"loser"
                assert peer.read_bytes() == b"winner"
                records = list_recovery_records(tmp_path / "journal")
                assert len(records) == 1
                assert next(iter(records.values()))["proposal_inode"] == "0"
                proposals = list(backup.glob("*/.mutaui-*.tmp"))
                assert len(proposals) == (
                    1 if str(crash_after_move).endswith("before_install") else 0
                )
                return
            if crash_after_move == "external_resume_during_install":
                with pytest.raises(PausedConflictError):
                    install_paused_windows_plan(plan, client, tmp_path / "journal", **args)
                # The resumed daemon can change the live endpoints. The retained files
                # prove that the guard stopped before installing the staged replacement.
                records = list_recovery_records(tmp_path / "journal")
                assert len(records) == 1
                recovery = next(iter(records.values()))
                assert recovery["session"] == identifier
                assert recovery["proposal_inode"] != "0"
                backup_dir = Path(recovery["backup"])
                assert (backup_dir / "alpha.backup").read_bytes() == b"loser"
                assert (backup_dir / "beta.backup").read_bytes() == b"winner"
                assert Path(recovery["quarantine"]).read_bytes() == b"loser"
                assert Path(recovery["proposal"]).read_bytes() == b"winner"
                rows = [
                    row
                    for row in client.list_sessions_checked("sync").sessions
                    if row.get("identifier") == identifier
                ]
                assert len(rows) == 1 and rows[0].get("paused") is False
                return
            if crash_after_move in (
                "external_resume_after_quarantine",
                "external_observer_after_quarantine",
            ):
                with pytest.raises(PausedConflictError):
                    install_paused_windows_plan(plan, client, tmp_path / "journal", **args)
                assert gap_state["checked_before_install"] is True
                backup_dirs = list(backup.glob("mutaui-conflict-*"))
                assert len(backup_dirs) == 1
                backup_dir = backup_dirs[0]
                assert (backup_dir / "alpha.backup").read_bytes() == b"loser"
                assert (backup_dir / "beta.backup").read_bytes() == b"winner"
                assert (backup_dir / "original").read_bytes() == b"loser"
                assert gap_state["target_missing_at_quarantine"] is True
                files = [
                    (backup_dir / "alpha.backup").read_bytes(),
                    (backup_dir / "beta.backup").read_bytes(),
                    (backup_dir / "original").read_bytes(),
                ]
                files.extend(path.read_bytes() for path in (target, peer) if path.exists())
                assert b"loser" in files and b"winner" in files
                records = list_recovery_records(tmp_path / "journal")
                assert len(records) == 1
                recovery = next(iter(records.values()))
                assert recovery["proposal_inode"] != "0"
                proposal = Path(recovery["proposal"])
                assert proposal.exists()
                assert proposal.read_bytes() == b"winner"
                if crash_after_move == "external_resume_after_quarantine":
                    assert gap_state["peer_at_quarantine"] == b"winner", gap_state
                    client.command(["sync", "flush", identifier], timeout=45)
                else:
                    assert gap_state["observer_active"] is True, gap_state
                    assert gap_state["peer_at_quarantine"] == b"winner", gap_state
                    client.command(["sync", "flush", gap_state["observer_identifier"]], timeout=45)
                    listing = client.list_sessions_checked("sync")
                    sessions = {row.get("name"): row for row in listing.sessions}
                    assert not listing.incomplete
                    assert sessions[name].get("paused") is True
                    assert sessions[f"{name}-observer"].get("paused") is False
                assert target.read_bytes() == peer.read_bytes() == b"winner"
                return
            result = install_paused_windows_plan(
                plan,
                client,
                tmp_path / "journal",
                **args,
            )
            assert (result.backup_directory / "alpha.backup").read_bytes() == b"loser"
            assert (result.backup_directory / "beta.backup").read_bytes() == b"winner"
            assert result.quarantine.read_bytes() == b"loser"
            assert result.journal_name in list_recovery_records(tmp_path / "journal")
            assert target.read_bytes() == peer.read_bytes() == b"winner"
            paused = client.list_sessions_checked("sync")
            rows = [row for row in paused.sessions if row.get("identifier") == identifier]
            assert not paused.incomplete and len(rows) == 1 and rows[0].get("paused") is True
            client.execute(
                "sync",
                "resume",
                identifier,
                operator_consent=True,
                expected_preflight_fingerprint=client.session_preflight_fingerprint(rows),
            )
            client.command(["sync", "flush", identifier], timeout=45)
            after = client.list_sessions_checked("sync")
            rows = [row for row in after.sessions if row.get("identifier") == identifier]
            assert not after.incomplete and len(rows) == 1
            snapshot = from_session_dict("sync", rows[0], measured_at=datetime.now(UTC))
            assert not any(
                item.relative_path == "item.txt" for item in conflicts_for_snapshot(snapshot)
            )
            assert target.read_bytes() == peer.read_bytes() == b"winner"
            return
        winning_source = _file_evidence(str(beta), "item.txt")
        fingerprint = client.session_preflight_fingerprint(selected)
        proposal, quarantine = alpha / ".proposal", tmp_path / "held"
        original, target_dir, held_dir = target.stat(), alpha.stat(), tmp_path.stat()
        record = {
            "session": identifier,
            "target": str(target),
            "proposal": str(proposal),
            "quarantine": str(quarantine),
            "backup": str(backup),
            "original_device": str(original.st_dev),
            "original_inode": str(original.st_ino),
            "original_sha256": hashlib.sha256(b"loser").hexdigest(),
            "proposal_device": "0",
            "proposal_inode": "0",
            "proposal_sha256": winning_source.sha256,
            "native_digest": conflict.native_digest,
            "target_directory_device": str(target_dir.st_dev),
            "target_directory_inode": str(target_dir.st_ino),
            "quarantine_directory_device": str(held_dir.st_dev),
            "quarantine_directory_inode": str(held_dir.st_ino),
        }
        journal = tmp_path / "journal"
        preview_fingerprint = manual_resolution_fingerprint(
            conflict,
            alpha_root=str(alpha),
            beta_root=str(beta),
            native_digest=conflict.native_digest,
        )
        phase = {"started": False}

        def exact_scope(current):
            assert not current.incomplete
            snapshots = [
                from_session_dict("sync", row, measured_at=datetime.now(UTC))
                for row in current.sessions
            ]
            ensure_conflict_observer_isolation(
                snapshots, identifier, target, peer, backup, alpha, beta
            )
            selected_snapshot = next(
                item for item in snapshots if item.identity.identifier == identifier
            )
            current_conflicts = [
                item
                for item in conflicts_for_snapshot(selected_snapshot)
                if item.relative_path == "item.txt"
            ]
            selected_row = next(row for row in current.sessions if row["identifier"] == identifier)
            if selected_row.get("paused") is False or current_conflicts:
                assert len(current_conflicts) == 1
                assert current_conflicts[0].native_digest == record["native_digest"]
            if not phase["started"]:
                assert (
                    manual_resolution_fingerprint(
                        conflict,
                        alpha_root=str(alpha),
                        beta_root=str(beta),
                        native_digest=conflict.native_digest,
                    )
                    == preview_fingerprint
                )

        def install_from_source(winner_content):
            proposal.write_bytes(winner_content)
            proposal_info = proposal.stat()
            record["proposal_device"] = str(proposal_info.st_dev)
            record["proposal_inode"] = str(proposal_info.st_ino)
            if crash_after_move:
                script = """
import json, os, sys
from pathlib import Path
from mutaui.services import conflict_resolver as resolver
from mutaui.services.conflict_recovery_windows import journaled_windows_quarantine_install
record = json.loads(sys.argv[2])
rename = resolver._windows_rename_file
calls = 0
def exit_after_rename(*args, **kwargs):
    global calls
    rename(*args, **kwargs)
    if str(args[2]) not in (record['target'], record['quarantine']):
        return
    calls += 1
    if calls == int(sys.argv[3]):
        os._exit(23)
resolver._windows_rename_file = exit_after_rename
journaled_windows_quarantine_install(Path(sys.argv[1]), record)
"""
                env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
                result = subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        script,
                        str(journal),
                        json.dumps(record),
                        str(crash_after_move),
                    ],
                    env=env,
                    check=False,
                    timeout=30,
                )
                assert result.returncode == 23
                raise PausedConflictError("Journaled installation was interrupted.")
            return install_windows_conflict(journal, record, winning_source)

        def install(_require_paused):
            phase["started"] = True
            with hold_windows_conflict_source(winning_source) as winner_content:
                assert winner_content == b"winner"
                return install_from_source(winner_content)

        guard_args = (client, identifier, f"APPLY {identifier}", True, exact_scope, install)
        if crash_after_move:
            with pytest.raises(PausedConflictError):
                with_paused_conflict_session(*guard_args, expected_fingerprint=fingerprint)
            records = list_recovery_records(journal)
            assert list(records.values()) == [record]
            assert quarantine.read_bytes() == b"loser"
            if crash_after_move == 1:
                assert not target.exists()
                assert proposal.read_bytes() == b"winner"
            else:
                assert target.read_bytes() == b"winner"
                assert not proposal.exists()
            assert peer.read_bytes() == b"winner"
            client.command(["daemon", "stop"], timeout=20)
            _start_daemon_ready(client)
            after_restart = client.list_sessions_checked("sync")
            rows = [row for row in after_restart.sessions if row.get("identifier") == identifier]
            assert not after_restart.incomplete and len(rows) == 1 and rows[0].get("paused") is True
            if crash_after_move == 1:
                restore_journaled_original(journal, next(iter(records)))
                assert target.read_bytes() == b"loser"
                assert proposal.read_bytes() == b"winner"
            else:
                with pytest.raises(RecoveryJournalError):
                    restore_journaled_original(journal, next(iter(records)))
                assert target.read_bytes() == b"winner"
            assert quarantine.read_bytes() == b"loser"
            still_paused = client.list_sessions_checked("sync")
            rows = [row for row in still_paused.sessions if row.get("identifier") == identifier]
            assert not still_paused.incomplete and len(rows) == 1 and rows[0].get("paused") is True
            return
        journal_name = with_paused_conflict_session(*guard_args, expected_fingerprint=fingerprint)
        assert list_recovery_records(journal) == {journal_name: record}
        assert target.read_bytes() == b"winner"
        assert quarantine.read_bytes() == b"loser"
        assert peer.read_bytes() == b"winner"
        paused = client.list_sessions_checked("sync")
        rows = [row for row in paused.sessions if row.get("identifier") == identifier]
        assert not paused.incomplete and len(rows) == 1 and rows[0].get("paused") is True
        client.execute(
            "sync",
            "resume",
            identifier,
            operator_consent=True,
            expected_preflight_fingerprint=client.session_preflight_fingerprint(rows),
        )
        client.command(["sync", "flush", identifier], timeout=45)
        assert peer.read_bytes() == b"winner"
        assert target.read_bytes() == b"winner"
        assert quarantine.read_bytes() == b"loser"
        after = client.list_sessions_checked("sync")
        selected = [row for row in after.sessions if row.get("identifier") == identifier]
        assert not after.incomplete and len(selected) == 1
        snapshot = from_session_dict("sync", selected[0], measured_at=datetime.now(UTC))
        assert not any(
            item.relative_path == "item.txt" for item in conflicts_for_snapshot(snapshot)
        )
    finally:
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_gui_exit_tray_exit_and_restart_leave_isolated_daemon_running(
    tmp_path, monkeypatch, short_daemon_data_dir
):
    binary = _mutagen_binary()
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(short_daemon_data_dir))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    client = MutagenClient(binary)
    gui_lifecycle = """
import sys
import time
import os
from pathlib import Path
from PySide6.QtWidgets import QApplication
import app as app_module

from mutaui.adapters.mutagen_client import MutagenClient

settings = Path(sys.argv[1])
binary = sys.argv[2]
os.environ["MUTAGEN_CONTROL_CONFIG_DIR"] = str(settings.parent)
qapp = QApplication.instance() or QApplication([])
client = MutagenClient(binary)

def assert_daemon_running(stage):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if client._daemon_state():
            return
        time.sleep(0.1)
    raise AssertionError(f"daemon did not remain available after {stage}")

def open_window():
    return app_module.MainWindow(demo=True)

def close_for_cleanup(window):
    window.timer.stop()
    window.metric_timer.stop()
    window.tail_timer.stop()
    window._allow_exit = True
    window.close()
    window.history.close()

normal_exit = open_window()
normal_exit.conf["tray"] = False
normal_exit.close()
assert_daemon_running("normal GUI exit")

tray_exit = open_window()
tray_exit.quit_app()
assert_daemon_running("tray quit")

restarted = open_window()
assert_daemon_running("GUI restart")
close_for_cleanup(restarted)
"""

    try:
        _start_daemon_ready(client)
        result = subprocess.run(  # noqa: S603 - runs this test's fixed GUI lifecycle script
            [sys.executable, "-c", gui_lifecycle, str(tmp_path / "settings.json"), binary],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
    finally:
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_gui_reads_existing_isolated_session_without_mutating_it(
    tmp_path, monkeypatch, short_daemon_data_dir
):
    binary = _mutagen_binary()
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(short_daemon_data_dir))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    client = MutagenClient(binary)
    alpha, beta = tmp_path / "alpha", tmp_path / "beta"
    alpha.mkdir()
    beta.mkdir()
    options = [
        f"--name=mutaui-gui-{uuid.uuid4().hex[:10]}",
        "--sync-mode=two-way-safe",
        str(alpha),
        str(beta),
    ]
    created_identifier = None
    gui_snapshot = """
import sys
import time
import json
import os
from pathlib import Path
from PySide6.QtWidgets import QApplication

binary, settings_path, expected_identifier = sys.argv[1:]
os.environ["MUTAGEN_CONTROL_CONFIG_DIR"] = str(Path(settings_path).parent)
import app as app_module
from mutaui.adapters.mutagen_client import MutagenClient

Path(settings_path).write_text(
    json.dumps({"schema_version": 1, "binary": binary}), encoding="utf-8"
)
real_client = MutagenClient
qapp = QApplication.instance() or QApplication([])
window = app_module.MainWindow()
assert window.client.binary == binary
window.refresh(force=True)
deadline = time.monotonic() + 20
while time.monotonic() < deadline:
    qapp.processEvents()
    if any(item.get("identifier") == expected_identifier for item in window.snapshot.sync):
        break
    time.sleep(0.02)
assert any(item.get("identifier") == expected_identifier for item in window.snapshot.sync), (
    "GUI refresh did not display the pre-existing native session"
)
window.timer.stop()
window.metric_timer.stop()
window.tail_timer.stop()
window._allow_exit = True
window.close()
window.history.close()
assert expected_identifier in {
    item.get("identifier") for item in real_client(binary).list_sessions("sync")
}, "GUI refresh or exit removed the pre-existing session"
"""

    try:
        _start_daemon_ready(client)
        plan = client.prepare_create_plan("sync", options)
        plan = client.consent_action_plan(plan, consent=True)
        client.execute("sync", "create", options=options, operator_consent=True, action_plan=plan)
        created_identifier = client.last_created_session[1]
        result = subprocess.run(  # noqa: S603 - runs this test's fixed GUI snapshot script
            [
                sys.executable,
                "-c",
                gui_snapshot,
                binary,
                str(tmp_path / "settings.json"),
                created_identifier,
            ],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
    finally:
        if created_identifier:
            with suppress(Exception):
                sessions = client.list_sessions("sync")
                selected = next(
                    item for item in sessions if item.get("identifier") == created_identifier
                )
                client.execute(
                    "sync",
                    "terminate",
                    created_identifier,
                    operator_consent=True,
                    expected_preflight_fingerprint=client.session_preflight_fingerprint([selected]),
                )
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_local_sync_against_isolated_mutagen_daemon(tmp_path, monkeypatch, short_daemon_data_dir):
    binary = _mutagen_binary()
    daemon_data = short_daemon_data_dir
    alpha = tmp_path / "alpha"
    beta = tmp_path / "beta"
    alpha.mkdir()
    beta.mkdir()
    marker = alpha / "mutaui-integration.txt"
    marker.write_text("local daemon integration\n", encoding="utf-8")
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(daemon_data))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    client = MutagenClient(binary)
    name = "mutaui-test-" + uuid.uuid4().hex[:12]
    created_identifier = None

    try:
        _start_daemon_ready(client)
        create_options = [
            f"--name={name}",
            "--mode=two-way-safe",
            str(alpha),
            str(beta),
        ]
        create_plan = client.prepare_create_plan("sync", create_options)
        create_plan = client.consent_action_plan(create_plan, consent=True)
        client.execute(
            "sync",
            "create",
            options=create_options,
            operator_consent=True,
            action_plan=create_plan,
        )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            sessions = client.list_sessions("sync")
            created = next((item for item in sessions if item.get("name") == name), None)
            if created:
                created_identifier = created.get("identifier")
            if (beta / marker.name).exists():
                assert (beta / marker.name).read_text(
                    encoding="utf-8"
                ) == "local daemon integration\n"
                break
            time.sleep(0.25)
        else:
            pytest.fail("Mutagen did not synchronize the local marker within 30 seconds")
        assert created_identifier
        original = next(
            item
            for item in client.list_sessions("sync")
            if item.get("identifier") == created_identifier
        )
        original_configuration = extract_sync_configuration(original)
        snapshot = from_session_dict("sync", original, measured_at=datetime.now(UTC))
        original_arguments = ("sync", "create", *create_options)
        help_text = client.command(["sync", "create", "--help"], readonly=True)
        proposals = {"watch.mode": "force-poll"}
        replacement_arguments = render_sync_replacement_arguments(
            original_arguments, proposals, help_text
        )
        replacement_configuration = json.loads(json.dumps(original_configuration))
        replacement_configuration.setdefault("watch", {})["mode"] = "force-poll"
        validation = validate_native_command_snapshot(
            snapshot,
            command_arguments=original_arguments,
            command_target_identifier=created_identifier,
        )
        preview = build_reconfiguration_preview(
            snapshot,
            replacement_configuration,
            command_arguments=original_arguments,
            command_target_identifier=created_identifier,
        )
        assert validation.snapshot_inputs_complete
        assert preview.changes
        planner = ActionPlanner(now=time.monotonic)
        plan = planner.prepare(
            ActionRequest(
                action="sync_reconfigure",
                target_ids=(created_identifier,),
                argv=replacement_arguments,
                preflight_fingerprint=preview.source_sha256,
                capabilities=("sync_reconfigure",),
            )
        )
        plan = planner.consent(
            plan.plan_id,
            consent=True,
            current_preflight_fingerprint=preview.source_sha256,
        )
        audit_events = []
        receipt = replace_non_project_session(
            ReplacementRequest(
                plan=plan,
                previous_session_identifier=created_identifier,
                source_sha256=preview.source_sha256,
                old_create_arguments=original_arguments,
                new_create_arguments=replacement_arguments,
                old_configuration={"configuration": original_configuration},
                new_configuration={"configuration": replacement_configuration},
                snapshot_validation=validation,
            ),
            MutagenReplacementBackend(client),
            consent=True,
            audit=audit_events.append,
        )
        assert receipt.verified and receipt.new_session_identifier
        assert receipt.new_session_identifier != created_identifier
        assert [event.phase for event in audit_events] == ["preflight", "terminate", "postcheck"]
        created_identifier = receipt.new_session_identifier

        current = next(
            item
            for item in client.list_sessions("sync")
            if item.get("identifier") == created_identifier
        )
        current_configuration = extract_sync_configuration(current)
        current_snapshot = from_session_dict("sync", current, measured_at=datetime.now(UTC))
        current_validation = validate_native_command_snapshot(
            current_snapshot,
            command_arguments=replacement_arguments,
            command_target_identifier=created_identifier,
        )
        failed_arguments = (*replacement_arguments, "--mutaui-invalid-option")
        current_preview = build_reconfiguration_preview(
            current_snapshot,
            current_configuration,
            command_arguments=replacement_arguments,
            command_target_identifier=created_identifier,
        )
        restore_planner = ActionPlanner(now=time.monotonic)
        restore_plan = restore_planner.prepare(
            ActionRequest(
                action="sync_reconfigure",
                target_ids=(created_identifier,),
                argv=failed_arguments,
                preflight_fingerprint=current_preview.source_sha256,
                capabilities=("sync_reconfigure",),
            )
        )
        restore_plan = restore_planner.consent(
            restore_plan.plan_id,
            consent=True,
            current_preflight_fingerprint=current_preview.source_sha256,
        )
        restore_events = []
        restore_receipt = replace_non_project_session(
            ReplacementRequest(
                plan=restore_plan,
                previous_session_identifier=created_identifier,
                source_sha256=current_preview.source_sha256,
                old_create_arguments=replacement_arguments,
                new_create_arguments=failed_arguments,
                old_configuration={"configuration": current_configuration},
                new_configuration={"configuration": current_configuration},
                snapshot_validation=current_validation,
            ),
            MutagenReplacementBackend(client),
            consent=True,
            audit=restore_events.append,
        )
        assert not restore_receipt.verified
        assert restore_receipt.restore_attempted
        assert restore_receipt.restored_session_identifier
        assert not restore_receipt.recovery_uncertain
        assert [event.phase for event in restore_events] == [
            "preflight",
            "terminate",
            "replacement",
            "restore",
        ]
        created_identifier = restore_receipt.restored_session_identifier
    finally:
        if created_identifier:
            with suppress(Exception):
                sessions = client.list_sessions("sync")
                current = next(
                    item for item in sessions if item.get("identifier") == created_identifier
                )
                client.execute(
                    "sync",
                    "terminate",
                    created_identifier,
                    operator_consent=True,
                    expected_preflight_fingerprint=client.session_preflight_fingerprint([current]),
                )
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_mutagen_ignore_order_and_negation_match_live_sync(
    tmp_path, monkeypatch, short_daemon_data_dir
):
    binary = _mutagen_binary()
    daemon_data = short_daemon_data_dir
    alpha, beta = tmp_path / "alpha", tmp_path / "beta"
    alpha.mkdir()
    beta.mkdir()
    for name in ("ignored.txt", "keep.txt", "other.log", "data.bin"):
        (alpha / name).write_text(name, encoding="utf-8")
    (alpha / "logs").mkdir()
    exact_ignored = alpha / "logs" / "private report.txt"
    exact_ignored.write_text("private", encoding="utf-8")
    exact_rule = path_aware_ignore_rule(alpha, exact_ignored)
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(daemon_data))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    client = MutagenClient(binary)
    session_name = "mutaui-ignore-" + uuid.uuid4().hex[:12]
    session_identifier = None
    try:
        _start_daemon_ready(client)
        options = [
            f"--name={session_name}",
            "--no-global-configuration",
            "--mode=two-way-safe",
            "--ignore=*.txt",
            "--ignore=!keep.txt",
            f"--ignore={exact_rule}",
            str(alpha),
            str(beta),
        ]
        plan = client.prepare_create_plan("sync", options)
        plan = client.consent_action_plan(plan, consent=True)
        client.execute("sync", "create", options=options, operator_consent=True, action_plan=plan)
        deadline = time.monotonic() + 20
        expected = {"keep.txt", "other.log", "data.bin", "logs"}
        while time.monotonic() < deadline:
            sessions = client.list_sessions("sync")
            current = next((item for item in sessions if item.get("name") == session_name), None)
            if current:
                session_identifier = current.get("identifier")
            if expected.issubset({item.name for item in beta.iterdir()}):
                break
            time.sleep(0.2)
        assert session_identifier
        assert {item.name for item in beta.iterdir()} == expected
        assert not (beta / "logs" / exact_ignored.name).exists()
    finally:
        if session_identifier:
            with suppress(Exception):
                sessions = client.list_sessions("sync")
                current = next(
                    item for item in sessions if item.get("identifier") == session_identifier
                )
                client.execute(
                    "sync",
                    "terminate",
                    session_identifier,
                    operator_consent=True,
                    expected_preflight_fingerprint=client.session_preflight_fingerprint([current]),
                )
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_mutagen_global_defaults_are_inherited_and_cli_values_win(
    tmp_path, monkeypatch, short_daemon_data_dir
):
    binary = _mutagen_binary()
    daemon_data = short_daemon_data_dir
    user_home = tmp_path / "isolated-home"
    alpha, beta = tmp_path / "alpha", tmp_path / "beta"
    user_home.mkdir()
    alpha.mkdir()
    beta.mkdir()
    (alpha / "kept.txt").write_text("kept", encoding="utf-8")
    (alpha / "ignored.log").write_text("ignored", encoding="utf-8")
    (user_home / ".mutagen.yml").write_text(
        "sync:\n  defaults:\n    mode: one-way-safe\n    watch:\n      mode: no-watch\n    ignore:\n      paths:\n        - '*.log'\n      vcs: true\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(user_home))
    monkeypatch.setenv("USERPROFILE", str(user_home))
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(daemon_data))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    client = MutagenClient(binary)
    session_name = "mutaui-global-" + uuid.uuid4().hex[:12]
    session_identifier = None
    try:
        _start_daemon_ready(client)
        options = [
            f"--name={session_name}",
            "--mode=two-way-safe",
            "--watch-mode=force-poll",
            "--watch-polling-interval=15",
            "--ignore=*.tmp",
            "--no-ignore-vcs",
            str(alpha),
            str(beta),
        ]
        plan = client.prepare_create_plan("sync", options)
        plan = client.consent_action_plan(plan, consent=True)
        client.execute("sync", "create", options=options, operator_consent=True, action_plan=plan)

        deadline = time.monotonic() + 15
        session = None
        while time.monotonic() < deadline:
            sessions = client.list_sessions("sync")
            session = next((item for item in sessions if item.get("name") == session_name), None)
            if session:
                session_identifier = session.get("identifier")
                break
            time.sleep(0.2)
        assert session is not None
        configuration = extract_sync_configuration(session)
        assert configuration["mode"] == "two-way-safe"
        assert configuration["watch"]["mode"] == "force-poll"
        assert configuration["watch"]["pollingInterval"] == 15
        assert configuration["ignore"]["paths"] == ["*.log", "*.tmp"]
        assert configuration["ignore"]["vcs"] is False
        assert (beta / "kept.txt").is_file()
        assert not (beta / "ignored.log").exists()
    finally:
        if session_identifier:
            with suppress(Exception):
                current = next(
                    item
                    for item in client.list_sessions("sync")
                    if item.get("identifier") == session_identifier
                )
                client.execute(
                    "sync",
                    "terminate",
                    session_identifier,
                    operator_consent=True,
                    expected_preflight_fingerprint=client.session_preflight_fingerprint([current]),
                )
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_mutagen_forward_inherits_global_socket_defaults(
    tmp_path, monkeypatch, short_daemon_data_dir
):
    binary = _mutagen_binary()
    daemon_data = short_daemon_data_dir
    user_home = tmp_path / "isolated-home"
    user_home.mkdir()
    (user_home / ".mutagen.yml").write_text(
        "forward:\n  defaults:\n    socket:\n      overwriteMode: overwrite\n      owner: operator\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(user_home))
    monkeypatch.setenv("USERPROFILE", str(user_home))
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(daemon_data))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        source_port = probe.getsockname()[1]
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        destination_port = probe.getsockname()[1]
    client = MutagenClient(binary)
    session_name = "mutaui-forward-global-" + uuid.uuid4().hex[:12]
    session_identifier = None
    try:
        _start_daemon_ready(client)
        options = [
            f"--name={session_name}",
            f"tcp:localhost:{source_port}",
            f"tcp:localhost:{destination_port}",
        ]
        plan = client.prepare_create_plan("forward", options)
        plan = client.consent_action_plan(plan, consent=True)
        client.execute(
            "forward", "create", options=options, operator_consent=True, action_plan=plan
        )

        deadline = time.monotonic() + 15
        session = None
        while time.monotonic() < deadline:
            sessions = client.list_sessions("forward")
            session = next((item for item in sessions if item.get("name") == session_name), None)
            if session:
                session_identifier = session.get("identifier")
                break
            time.sleep(0.2)
        assert session is not None
        assert session["socket"]["overwriteMode"] == "overwrite"
        assert session["socket"]["owner"] == "operator"
        rows = {row.key: row for row in forward_configuration_rows(session)}
        assert rows["source.socket.overwriteMode"].current_value == "overwrite"
        assert rows["destination.socket.owner"].current_value == "operator"
    finally:
        if session_identifier:
            with suppress(Exception):
                current = next(
                    item
                    for item in client.list_sessions("forward")
                    if item.get("identifier") == session_identifier
                )
                client.execute(
                    "forward",
                    "terminate",
                    session_identifier,
                    operator_consent=True,
                    expected_preflight_fingerprint=client.session_preflight_fingerprint([current]),
                )
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
@pytest.mark.parametrize("reject_replacement", [False, True])
def test_real_forward_replacement_preserves_shared_socket_defaults(
    tmp_path, monkeypatch, short_daemon_data_dir, reject_replacement
):
    user_home = tmp_path / "isolated-home"
    user_home.mkdir()
    (user_home / ".mutagen.yml").write_text(
        "forward:\n  defaults:\n    socket:\n      permissionMode: '0600'\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(user_home))
    monkeypatch.setenv("USERPROFILE", str(user_home))
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(short_daemon_data_dir))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    client = MutagenClient(_mutagen_binary())
    planner = client.action_planner
    session_name = "mutaui-forward-replace-" + uuid.uuid4().hex[:12]
    original_args = (
        "forward",
        "create",
        f"--name={session_name}",
        "tcp4:127.0.0.1:0",
        "tcp:127.0.0.1:1",
    )
    try:
        _start_daemon_ready(client)
        options = list(original_args[2:])
        create_plan = client.prepare_create_plan("forward", options)
        create_plan = client.consent_action_plan(create_plan, consent=True)
        client.execute(
            "forward", "create", options=options, operator_consent=True, action_plan=create_plan
        )
        _, identifier, _ = client.last_created_session
        original = next(
            row for row in client.list_sessions("forward") if row["identifier"] == identifier
        )
        assert original["socket"]["permissionMode"] == "0600"
        old_config = extract_forward_configuration(original)
        new_config = json.loads(json.dumps(old_config))
        new_config.setdefault("source", {}).setdefault("socket", {})["permissionMode"] = "0660"
        values = forward_replacement_values(original)
        help_text = client.command(["forward", "create", "--help"], timeout=12, readonly=True)
        old_args = render_forward_replacement_arguments(original_args, values, help_text)
        new_args = render_forward_replacement_arguments(
            original_args, {**values, "source.socket.permissionMode": "0660"}, help_text
        )
        snapshot = from_session_dict("forward", original, measured_at=datetime.now(UTC))
        preview = build_reconfiguration_preview(
            snapshot, new_config, command_arguments=old_args, command_target_identifier=identifier
        )
        plan = planner.prepare(
            ActionRequest(
                action="forward_reconfigure",
                target_ids=(identifier,),
                argv=new_args,
                preflight_fingerprint=preview.source_sha256,
                capabilities=("forward_reconfigure",),
            )
        )
        plan = planner.consent(
            plan.plan_id, consent=True, current_preflight_fingerprint=preview.source_sha256
        )

        class FailFirstVerification(MutagenReplacementBackend):
            def __init__(self):
                super().__init__(client, kind="forward")
                self.calls = 0

            def verify(self, session_identifier, expected_configuration):
                verified = super().verify(session_identifier, expected_configuration)
                self.calls += 1
                if self.calls == 1 and reject_replacement:
                    assert verified
                    return False
                return verified

        receipt = replace_non_project_session(
            ReplacementRequest(
                plan,
                identifier,
                preview.source_sha256,
                old_args,
                new_args,
                old_config,
                new_config,
                preview.validation,
                kind="forward",
            ),
            FailFirstVerification(),
            consent=True,
            audit=lambda _event: None,
        )
        assert receipt.verified is not reject_replacement
        assert receipt.restore_attempted is reject_replacement
        assert not receipt.recovery_uncertain, receipt.error
        expected_id = (
            receipt.restored_session_identifier
            if reject_replacement
            else receipt.new_session_identifier
        )
        assert expected_id
        replacement = next(
            row for row in client.list_sessions("forward") if row["identifier"] == expected_id
        )
        assert replacement["source"]["socket"]["permissionMode"] == (
            "0600" if reject_replacement else "0660"
        )
        assert replacement["destination"]["socket"]["permissionMode"] == "0600"
        assert replacement["paused"] is False
    finally:
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_real_forward_endpoint_protocols_preserve_creation_provenance(
    tmp_path, monkeypatch, short_daemon_data_dir
):
    user_home = tmp_path / "isolated-home"
    user_home.mkdir()
    monkeypatch.setenv("HOME", str(user_home))
    monkeypatch.setenv("USERPROFILE", str(user_home))
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(short_daemon_data_dir))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path / "config"))
    client = MutagenClient(_mutagen_binary())
    store = SessionProvenanceStore(tmp_path / "provenance.json")
    endpoints = ["tcp4:127.0.0.1:0", "tcp6:[::1]:0"]
    if os.name == "nt":
        endpoints.append(r"npipe:\\.\pipe\mutaui-audit-" + uuid.uuid4().hex)

    try:
        _start_daemon_ready(client)
        for endpoint in endpoints:
            options = ["--paused", "--no-global-configuration", endpoint, "tcp:127.0.0.1:1"]
            plan = client.prepare_create_plan("forward", options)
            plan = client.consent_action_plan(plan, consent=True)
            client.execute(
                "forward", "create", options=options, operator_consent=True, action_plan=plan
            )
            kind, identifier, argv = client.last_created_session
            assert kind == "forward"
            store.record(identifier, argv)
            assert store.get(identifier).create_arguments == tuple(argv)
    finally:
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_mutagen_forward_reports_source_port_conflict(tmp_path, monkeypatch, short_daemon_data_dir):
    binary = _mutagen_binary()
    daemon_data = short_daemon_data_dir
    user_home = tmp_path / "isolated-home"
    user_home.mkdir()
    monkeypatch.setenv("HOME", str(user_home))
    monkeypatch.setenv("USERPROFILE", str(user_home))
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(daemon_data))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    client = MutagenClient(binary)
    session_name = "mutaui-forward-port-conflict-" + uuid.uuid4().hex[:12]
    session_identifier = None

    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        source_port = occupied.getsockname()[1]
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            destination_port = probe.getsockname()[1]

        _start_daemon_ready(client)
        try:
            options = [
                f"--name={session_name}",
                f"tcp:localhost:{source_port}",
                f"tcp:localhost:{destination_port}",
            ]
            plan = client.prepare_create_plan("forward", options)
            plan = client.consent_action_plan(plan, consent=True)
            client.execute(
                "forward", "create", options=options, operator_consent=True, action_plan=plan
            )

            deadline = time.monotonic() + 15
            session = None
            while time.monotonic() < deadline:
                session = next(
                    (
                        item
                        for item in client.list_sessions("forward")
                        if item.get("name") == session_name
                    ),
                    None,
                )
                if session and session.get("lastError"):
                    break
                time.sleep(0.2)

            assert session is not None
            session_identifier = session.get("identifier")
            error = session.get("lastError", "")
            assert "listen" in error.lower()
            assert str(source_port) in error
        finally:
            if session_identifier:
                with suppress(Exception):
                    current = next(
                        item
                        for item in client.list_sessions("forward")
                        if item.get("identifier") == session_identifier
                    )
                    client.execute(
                        "forward",
                        "terminate",
                        session_identifier,
                        operator_consent=True,
                        expected_preflight_fingerprint=client.session_preflight_fingerprint(
                            [current]
                        ),
                    )
            with suppress(Exception):
                client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_local_unix_forward_leave_preserves_entry_and_overwrite_is_explicit(
    tmp_path, monkeypatch, short_daemon_data_dir
):
    import sys

    if os.name == "nt" and sys.getwindowsversion().build < 17063:
        pytest.skip("Windows Unix sockets require build 17063 or newer")
    binary = _mutagen_binary()
    assert binary
    isolated_home = tmp_path / "home"
    isolated_home.mkdir()
    monkeypatch.setenv("HOME", str(isolated_home))
    monkeypatch.setenv("USERPROFILE", str(isolated_home))
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(short_daemon_data_dir))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    client = MutagenClient(binary)
    leave_name = "mutaui-unix-leave-" + uuid.uuid4().hex[:10]
    overwrite_name = "mutaui-unix-overwrite-" + uuid.uuid4().hex[:10]
    socket_path = short_daemon_data_dir.parent / "source.sock"
    socket_path.write_text("preserve until overwrite is selected", encoding="utf-8")

    def create_forward(name, mode):
        options = [
            f"--name={name}",
            f"--socket-overwrite-mode-source={mode}",
            "--socket-permission-mode-source=0600",
            f"unix:{socket_path}",
            "tcp:localhost:1",
        ]
        plan = client.prepare_create_plan("forward", options)
        consented = client.consent_action_plan(
            plan,
            consent=True,
            typed_confirmation=plan.typed_confirmation,
        )
        client.execute(
            "forward",
            "create",
            options=options,
            operator_consent=True,
            action_plan=consented,
        )

    try:
        _start_daemon_ready(client)
        with suppress(MutagenError):
            create_forward(leave_name, "leave")
        assert socket_path.is_file()
        assert socket_path.read_text(encoding="utf-8") == "preserve until overwrite is selected"

        create_forward(overwrite_name, "overwrite")

        overwrite_session = next(
            item for item in client.list_sessions("forward") if item.get("name") == overwrite_name
        )
        if hasattr(socket, "AF_UNIX"):

            def socket_accepts_connection():
                try:
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                        probe.settimeout(1)
                        probe.connect(str(socket_path))
                    return True
                except OSError:
                    return False

            deadline = time.monotonic() + 15
            while time.monotonic() < deadline and not socket_accepts_connection():
                time.sleep(0.2)
            assert socket_accepts_connection(), overwrite_session
        else:
            # Python may omit AF_UNIX on Windows even when Mutagen supports
            # socket forwarding. Endpoint setup is asynchronous, so wait for
            # the existing regular file to be replaced instead of racing it.
            deadline = time.monotonic() + 15
            preserved_contents = "preserve until overwrite is selected"
            while time.monotonic() < deadline:
                try:
                    preserved_contents = socket_path.read_text(encoding="utf-8")
                except (OSError, UnicodeError):
                    preserved_contents = None
                if preserved_contents != "preserve until overwrite is selected":
                    break
                time.sleep(0.2)
            assert preserved_contents != "preserve until overwrite is selected", overwrite_session
        assert overwrite_session["status"] == "forwarding"
        assert overwrite_session["source"]["connected"] is True
        assert overwrite_session["source"]["socket"]["overwriteMode"] == "overwrite"
        assert overwrite_session["source"]["socket"]["permissionMode"] == "0600"
    finally:
        for name in (leave_name, overwrite_name):
            with suppress(Exception):
                current = next(
                    item for item in client.list_sessions("forward") if item.get("name") == name
                )
                client.execute(
                    "forward",
                    "terminate",
                    current["identifier"],
                    operator_consent=True,
                    expected_preflight_fingerprint=client.session_preflight_fingerprint([current]),
                )
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
def test_native_project_start_and_terminate_against_isolated_mutagen(
    tmp_path, monkeypatch, short_daemon_data_dir
):
    binary = _mutagen_binary()
    daemon_data = short_daemon_data_dir
    alpha, beta = tmp_path / "alpha", tmp_path / "beta"
    alpha.mkdir()
    beta.mkdir()
    (alpha / "project-check.txt").write_text("project integration\n", encoding="utf-8")
    project_file = tmp_path / "mutagen.yml"
    hook_script = tmp_path / "project-hook.py"
    hook_script.write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "Path(__file__).with_name(sys.argv[1]).write_text('ran', encoding='utf-8')\n",
        encoding="utf-8",
    )
    quote_command = subprocess.list2cmdline if os.name == "nt" else shlex.join
    start_marker = tmp_path / "before-create.txt"
    terminate_marker = tmp_path / "after-terminate.txt"
    start_command = quote_command([sys.executable, str(hook_script), start_marker.name])
    terminate_command = quote_command([sys.executable, str(hook_script), terminate_marker.name])
    project_file.write_text(
        "sync:\n  integration:\n    alpha: ./alpha\n    beta: ./beta\n"
        f"beforeCreate:\n  - {json.dumps(start_command)}\n"
        f"afterTerminate:\n  - {json.dumps(terminate_command)}\n",
        encoding="utf-8",
    )
    original_project = project_file.read_bytes()
    audit_path = tmp_path / "project-audit.jsonl"
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(daemon_data))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    client = MutagenClient(binary)
    executor = MutagenCliExecutor(client)
    planner = ActionPlanner(now=time.monotonic)

    def run_project_action(action, *, shell_consent=False):
        project_plan = plan_project_action(load_native_project(project_file), action)
        action_plan = prepare_action_plan(project_plan, planner)
        action_plan = planner.consent(
            action_plan.plan_id,
            consent=True,
            current_preflight_fingerprint=project_plan.project_sha256,
            typed_confirmation=action_plan.typed_confirmation,
        )
        try:
            return execute_project_action(
                project_plan,
                executor,
                consent=True,
                shell_consent=shell_consent,
                audit_path=audit_path,
                action_planner=planner,
                action_plan=action_plan,
            )
        except ProjectActionError:
            with suppress(ActionPlanningError):
                planner.cancel(action_plan.plan_id)
            raise

    def session_ids():
        listing = client.command(
            ["sync", "list", "--template", "{{ json . }}"], timeout=10, readonly=True
        )
        return {row["identifier"] for row in json.loads(listing)}

    try:
        _start_daemon_ready(client)
        unrelated_alpha = tmp_path / "unrelated-alpha"
        unrelated_beta = tmp_path / "unrelated-beta"
        unrelated_alpha.mkdir()
        unrelated_beta.mkdir()
        client.command(
            ["sync", "create", "--name", "unrelated", str(unrelated_alpha), str(unrelated_beta)],
            timeout=30,
        )
        unrelated_sessions = session_ids()
        assert len(unrelated_sessions) == 1
        with pytest.raises(ProjectActionError, match="project hooks or shell commands"):
            run_project_action("start")
        assert not start_marker.exists()
        assert not terminate_marker.exists()
        assert session_ids() == unrelated_sessions
        assert not audit_path.exists()

        start_receipt = run_project_action("start", shell_consent=True)
        assert start_receipt.verified, start_receipt.postcheck_error
        assert start_marker.read_text(encoding="utf-8") == "ran"
        assert not terminate_marker.exists()
        started_sessions = session_ids()
        assert unrelated_sessions < started_sessions
        assert len(started_sessions - unrelated_sessions) == 1
        deadline = time.monotonic() + 20
        while not (beta / "project-check.txt").is_file() and time.monotonic() < deadline:
            time.sleep(0.2)
        assert (beta / "project-check.txt").read_text(encoding="utf-8") == "project integration\n"

        with pytest.raises(ProjectActionError, match="project hooks or shell commands"):
            run_project_action("terminate")
        assert not terminate_marker.exists()
        assert session_ids() == started_sessions

        terminate_receipt = run_project_action("terminate", shell_consent=True)
        assert terminate_receipt.verified, terminate_receipt.postcheck_error
        assert terminate_marker.read_text(encoding="utf-8") == "ran"
        assert session_ids() == unrelated_sessions
        assert project_file.read_bytes() == original_project
        audit = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()]
        prepared = [entry for entry in audit if entry["phase"] == "prepared"]
        completed = [entry for entry in audit if entry["phase"] == "completed"]
        assert [(entry["action"], entry["hook_names"]) for entry in prepared] == [
            ("start", ["beforeCreate"]),
            ("terminate", ["afterTerminate"]),
        ]
        assert all(entry["shell_consent"] for entry in prepared)
        assert [entry["event_id"] for entry in completed] == [
            entry["event_id"] for entry in prepared
        ]
        assert all(entry["postcheck_verified"] for entry in completed)
    finally:
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)


@pytest.mark.skipif(not _mutagen_binary(), reason="Mutagen CLI is not installed")
@pytest.mark.skipif(
    not MANUAL_RESOLUTION_ENABLED,
    reason="Manual conflict writes are disabled until concurrent replacement is safe",
)
def test_real_native_conflict_resolution_flushes_and_verifies_exact_session(
    tmp_path, monkeypatch, short_daemon_data_dir
):
    binary = _mutagen_binary()
    alpha, beta, backups = (tmp_path / name for name in ("alpha", "beta", "backups"))
    for root in (alpha, beta, backups):
        root.mkdir()
    file_name = "conflict.txt"
    (alpha / file_name).write_text("base", encoding="utf-8")
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(short_daemon_data_dir))
    monkeypatch.setenv("MUTAGEN_DISABLE_AUTOSTART", "0")
    client = MutagenClient(binary)
    planner = ActionPlanner(now=time.monotonic)
    identifier = None

    def current_record():
        rows = client.list_sessions_checked("sync")
        assert not rows.incomplete
        raw = next(item for item in rows.sessions if item.get("identifier") == identifier)
        snapshot = from_session_dict("sync", raw, measured_at=datetime.now(UTC), stale_reason=None)
        return raw, conflicts_for_snapshot(snapshot)

    def planned_action(action):
        return client.execute(
            "sync",
            action,
            identifier,
            operator_consent=True,
        )

    try:
        _start_daemon_ready(client)
        options = [
            f"--name=mutaui-conflict-{uuid.uuid4().hex[:12]}",
            "--sync-mode=two-way-safe",
            str(alpha),
            str(beta),
        ]
        plan = client.prepare_create_plan("sync", options)
        plan = client.consent_action_plan(plan, consent=True)
        client.execute("sync", "create", options=options, operator_consent=True, action_plan=plan)
        identifier = client.last_created_session[1]
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            raw, _ = current_record()
            if (beta / file_name).is_file():
                break
            time.sleep(0.2)
        assert (beta / file_name).is_file(), raw
        assert (beta / file_name).read_text(encoding="utf-8") == "base"

        planned_action("pause")
        (alpha / file_name).write_text("alpha wins", encoding="utf-8")
        (beta / file_name).write_text("beta loses", encoding="utf-8")
        planned_action("resume")
        deadline = time.monotonic() + 30
        record = None
        while time.monotonic() < deadline:
            raw, records = current_record()
            record = next((item for item in records if item.relative_path == file_name), None)
            if record:
                break
            time.sleep(0.2)
        assert record and record.native_digest, raw.get("conflicts")

        fingerprint = manual_resolution_fingerprint(
            record,
            alpha_root=str(alpha),
            beta_root=str(beta),
            native_digest=record.native_digest,
        )
        resolution = prepare_manual_resolution(
            planner,
            record,
            alpha_root=str(alpha),
            beta_root=str(beta),
            winner="alpha",
            backup_parent=backups,
            native_digest=record.native_digest,
            current_fingerprint=fingerprint,
            typed_confirmation=f"APPLY {identifier}",
        )

        def live_digest(session_identifier, relative_path):
            if session_identifier != identifier:
                return None
            _, records = current_record()
            match = next((item for item in records if item.relative_path == relative_path), None)
            return match.native_digest if match else None

        def pause_and_verify(session_identifier):
            assert session_identifier == identifier
            planned_action("pause")
            raw, _ = current_record()
            return raw.get("paused") is True

        def flush_and_verify(session_identifier):
            assert session_identifier == identifier
            planned_action("resume")
            planned_action("flush")
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                _, records = current_record()
                if not any(item.relative_path == file_name for item in records):
                    return ManualFlushOutcome(
                        True,
                        (alpha / file_name).read_text(encoding="utf-8")
                        == (beta / file_name).read_text(encoding="utf-8")
                        == "alpha wins",
                    )
                time.sleep(0.2)
            return ManualFlushOutcome(True, False)

        receipt = apply_manual_resolution(
            resolution,
            consent=True,
            typed_confirmation=resolution.typed_confirmation,
            pause_session=pause_and_verify,
            pause_for_restore=pause_and_verify,
            current_native_digest=live_digest,
            flush_and_verify=flush_and_verify,
        )
        assert receipt.verified, receipt.message
        assert (alpha / file_name).read_text(encoding="utf-8") == "alpha wins"
        assert (beta / file_name).read_text(encoding="utf-8") == "alpha wins"
        assert (receipt.backup_directory / "alpha.backup").read_text(encoding="utf-8") == (
            "alpha wins"
        )
        assert (receipt.backup_directory / "beta.backup").read_text(encoding="utf-8") == (
            "beta loses"
        )
    finally:
        if identifier:
            with suppress(Exception):
                current = next(
                    item
                    for item in client.list_sessions("sync")
                    if item.get("identifier") == identifier
                )
                client.execute(
                    "sync",
                    "terminate",
                    identifier,
                    operator_consent=True,
                    expected_preflight_fingerprint=client.session_preflight_fingerprint([current]),
                )
        with suppress(Exception):
            client.command(["daemon", "stop"], timeout=20)
