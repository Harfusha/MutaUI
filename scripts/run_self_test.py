"""Run a packaged demo self-test and wait for its explicit success marker."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SUCCESS_MARKER = "OK: UI pages and server groups rendered."
PROJECT_HOOKS_MARKER = "Project hook consent verified."


def _log_path() -> Path:
    configured = os.environ.get("MUTAUI_SELF_TEST_LOG")
    if configured:
        return Path(configured)
    runner_temp = os.environ.get("RUNNER_TEMP")
    if runner_temp:
        return Path(runner_temp) / "mutagen-control-self-test.log"
    return Path(tempfile.mkdtemp(prefix="mutagen-control-self-test-")) / "self-test.log"


def run_self_test(
    executable: Path,
    *,
    timeout_seconds: float = 120.0,
    require_project_hooks: bool = False,
    isolated_profile: bool = False,
) -> int:
    environment = os.environ.copy()
    if isolated_profile:
        # Ordinary build smoke must not inherit the operator's profile or
        # installer/recovery fixture paths. The app creates its own temporary
        # profile when these overrides are absent; use a separate fresh log.
        for key in (
            "MUTAGEN_CONTROL_CONFIG_DIR",
            "MUTAUI_SELF_TEST_HISTORY_PATH",
            "MUTAUI_SELF_TEST_EXPECT_RECOVERED_THEME",
            "MUTAUI_SELF_TEST_LOG",
        ):
            environment.pop(key, None)
        environment["QT_QPA_PLATFORM"] = "offscreen"
        with tempfile.TemporaryDirectory(prefix="mutaui-build-smoke-") as directory:
            return _run_self_test(
                executable,
                Path(directory) / "self-test.log",
                environment,
                timeout_seconds=timeout_seconds,
                require_project_hooks=require_project_hooks,
            )
    # Explicit installer/profile recovery acceptance deliberately uses its
    # provided synthetic fixture paths; preserve that existing mode.
    environment.setdefault("QT_QPA_PLATFORM", "offscreen")
    return _run_self_test(
        executable,
        _log_path(),
        environment,
        timeout_seconds=timeout_seconds,
        require_project_hooks=require_project_hooks,
    )


def _run_self_test(
    executable: Path,
    log_path: Path,
    environment: dict[str, str],
    *,
    timeout_seconds: float,
    require_project_hooks: bool,
) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.unlink(missing_ok=True)
    environment["MUTAUI_SELF_TEST_LOG"] = str(log_path)
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        process = subprocess.Popen(
            [str(executable), "--self-test"],
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation_flags,
            shell=False,
        )
    except OSError as exc:
        print(f"Could not start packaged app: {exc}", file=sys.stderr)
        return 1

    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            log_text = log_path.read_text(encoding="utf-8").strip()
        except OSError:
            log_text = ""
        success = log_text.startswith(SUCCESS_MARKER) and (
            not require_project_hooks or PROJECT_HOOKS_MARKER in log_text
        )
        exit_code = process.poll()
        if exit_code is not None:
            if exit_code == 0 and success:
                print(f"Packaged self-test passed with clean shutdown: {executable}")
                return 0
            break
        time.sleep(0.25)
    else:
        process.kill()
        process.wait()
        exit_code = 124

    print(f"Packaged self-test failed (exit code {exit_code}).", file=sys.stderr)
    if log_path.exists():
        log_text = log_path.read_text(encoding="utf-8", errors="replace")
        if require_project_hooks and PROJECT_HOOKS_MARKER not in log_text:
            print("Project hook consent was not verified.", file=sys.stderr)
        print(log_text, file=sys.stderr)
    else:
        print(f"Self-test log not created: {log_path}", file=sys.stderr)
    return exit_code or 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--require-project-hooks", action="store_true")
    parser.add_argument(
        "--isolated-profile",
        action="store_true",
        help="Use a fresh smoke profile and log, ignoring inherited fixture paths.",
    )
    arguments = parser.parse_args()
    if arguments.timeout <= 0:
        parser.error("--timeout must be positive")
    return run_self_test(
        arguments.executable,
        timeout_seconds=arguments.timeout,
        require_project_hooks=arguments.require_project_hooks,
        isolated_profile=arguments.isolated_profile,
    )


if __name__ == "__main__":
    raise SystemExit(main())
