"""Platform-neutral runner for static checks in CI and release workflows.

Executes each static analysis tool in sequence, terminating immediately on the
first failure so that no step can mask a previous error.
"""

from __future__ import annotations

import subprocess
import sys


def run_command(cmd: list[str]) -> None:
    print(f"[run_static_checks] Executing: {' '.join(cmd)}")
    result = subprocess.run(cmd)
    if result.returncode != 0:
        print(
            f"[run_static_checks] Command failed with exit code {result.returncode}: {' '.join(cmd)}",
            file=sys.stderr,
        )
        sys.exit(result.returncode or 1)


def main() -> int:
    commands = [
        [sys.executable, "-m", "ruff", "check", "."],
        [sys.executable, "-m", "ruff", "format", "--check", "."],
        [sys.executable, "-m", "mypy"],
        [sys.executable, "scripts/generate_settings_reference.py", "--check"],
        [
            sys.executable,
            "-m",
            "pymarkdown",
            "--enable-extensions",
            "front-matter",
            "-d",
            "MD013,MD029",
            "scan",
            "--recurse",
            "README.md",
            "AGENTS.md",
            "ARCHITECTURE.md",
            "CONTRIBUTING.md",
            "SECURITY.md",
            "SUPPORT.md",
            ".local-ai-hub/README.md",
            "docs",
        ],
        [sys.executable, "-m", "mkdocs", "build", "--strict"],
        [sys.executable, "scripts/ci/verify_source.py"],
    ]

    for cmd in commands:
        run_command(cmd)

    print("[run_static_checks] All static checks PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
