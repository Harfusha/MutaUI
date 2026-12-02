"""Verify installed PE version resources and optional current-candidate CLI pipes."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PARTS = ("MajorPart", "MinorPart", "BuildPart", "PrivatePart")
VERSION_FIELDS = ("FileVersion", "ProductVersion")
NUMERIC_FIELDS = tuple(f"{kind}{part}" for kind in ("File", "Product") for part in PARTS)
MAX_METADATA_CHARACTERS = 16 * 1024
CLI_TIMEOUT_SECONDS = 30
INVALID_OPTION = "--mutaui-invalid-acceptance-option"


def validate_pe_version(metadata: object, expected_version: str) -> None:
    """Require both resource strings and both fixed numeric versions to agree."""
    if not re.fullmatch(
        r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", expected_version
    ):
        raise ValueError("Expected version must be an exact stable major.minor.patch version")
    parts = tuple(int(value) for value in expected_version.split(".")) + (0,)
    if any(part > 65535 for part in parts):
        raise ValueError("Expected version exceeds the PE 16-bit component limit")
    if not isinstance(metadata, dict) or set(metadata) != {*VERSION_FIELDS, *NUMERIC_FIELDS}:
        raise ValueError("PE metadata must contain exactly both version strings and numeric parts")
    for field in VERSION_FIELDS:
        if metadata[field] != expected_version:
            raise ValueError(f"Installed PE {field} does not match {expected_version}")
    for kind in ("File", "Product"):
        for suffix, expected in zip(PARTS, parts, strict=True):
            field = kind + suffix
            if type(metadata[field]) is not int or metadata[field] != expected:
                raise ValueError(f"Installed PE {field} does not match {expected}")


def verify_candidate_cli(executable: Path, expected_version: str) -> None:
    """Capture real candidate process handles; historical binaries use PE checks only."""
    for option in ("--version", "--help", INVALID_OPTION):
        result = subprocess.run(
            [str(executable), option],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=CLI_TIMEOUT_SECONDS,
            check=False,
        )
        if option == INVALID_OPTION:
            if (
                result.returncode != 2
                or result.stdout
                or not result.stderr.startswith(b"usage:")
                or INVALID_OPTION.encode("ascii") not in result.stderr
            ):
                raise ValueError("Candidate invalid-option route did not report usage on stderr")
        elif result.returncode != 0 or result.stderr:
            raise ValueError(f"Candidate {option} failed or wrote unexpected stderr")
        elif option == "--version":
            version = expected_version.encode("ascii")
            if result.stdout not in (version + b"\n", version + b"\r\n"):
                raise ValueError(
                    "Candidate --version did not write exactly one expected version line"
                )
        elif (
            not result.stdout.startswith(b"usage:")
            or not result.stdout.endswith(b"\n")
            or any(flag not in result.stdout for flag in (b"--help", b"--version", b"--self-test"))
        ):
            raise ValueError("Candidate --help did not write complete command usage")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-version", required=True)
    parser.add_argument("--candidate-executable", type=Path)
    args = parser.parse_args(argv)
    try:
        payload = sys.stdin.read(MAX_METADATA_CHARACTERS + 1)
        if len(payload) > MAX_METADATA_CHARACTERS:
            raise ValueError("PE metadata input exceeds the size limit")
        validate_pe_version(json.loads(payload), args.expected_version)
        if args.candidate_executable is not None:
            verify_candidate_cli(args.candidate_executable, args.expected_version)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"[verify_windows_version] {exc}", file=sys.stderr)
        return 1
    print(f"Verified installed PE version: {args.expected_version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
