"""Validate the AppImage build tool and runtime pins."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def _load_pinned_asset(
    path: Path, name: str, version_pattern: str, url_template: str
) -> tuple[str, str, str]:
    metadata = json.loads(path.read_text(encoding="utf-8"))
    asset = metadata[name]
    version = asset["version"]
    architecture = asset["architecture"]
    checksum = asset["sha256"]
    url = asset["url"]
    if not isinstance(version, str) or re.fullmatch(version_pattern, version) is None:
        raise ValueError(f"Invalid {name} version")
    if architecture != "x86_64":
        raise ValueError(f"Unsupported {name} architecture")
    if not isinstance(checksum, str) or re.fullmatch(r"[a-f0-9]{64}", checksum) is None:
        raise ValueError(f"Invalid {name} SHA-256")
    expected = url_template.format(version=version)
    if url != expected:
        raise ValueError(f"{name} URL does not match the pinned release")
    return version, checksum, expected


def load_pinned_tool(path: Path) -> tuple[str, str, str]:
    """Return the version, SHA-256 and URL for the x86-64 build tool."""
    return _load_pinned_asset(
        path,
        "appimagetool",
        r"[0-9]+\.[0-9]+\.[0-9]+",
        "https://github.com/AppImage/appimagetool/releases/download/{version}/appimagetool-x86_64.AppImage",
    )


def load_pinned_runtime(path: Path) -> tuple[str, str, str]:
    """Return the version, SHA-256 and URL for the x86-64 embedded runtime."""
    return _load_pinned_asset(
        path,
        "runtime",
        r"[0-9]{8}",
        "https://github.com/AppImage/type2-runtime/releases/download/{version}/runtime-x86_64",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--runtime", action="store_true", help="Read the embedded runtime pin")
    args = parser.parse_args()
    load = load_pinned_runtime if args.runtime else load_pinned_tool
    try:
        version, checksum, url = load(args.manifest)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"AppImage manifest rejected: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(version, checksum, url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
