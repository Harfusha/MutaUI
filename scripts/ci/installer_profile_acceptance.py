"""Seed and verify persistent user data across the Windows installer lifecycle."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from contextlib import closing
from importlib import import_module
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
source = Path(os.environ.get("MUTAUI_INSTALLER_PROFILE_SOURCE", str(ROOT)))
sys.path.insert(0, str(source / "src"))
if (source / "settings.py").is_file():  # Releases before the src package layout.
    sys.path.insert(0, str(source))
    settings_module = import_module("settings")
    profiles_module = import_module("connection_profiles")
    history_module = import_module("monitoring")
else:
    settings_module = import_module("mutaui.adapters.settings")
    profiles_module = import_module("mutaui.services.connection_profiles")
    history_module = import_module("mutaui.services.monitoring")

PROFILES = {
    "Upgrade sync one": (
        r"C:\upgrade\source-one",
        r"C:\upgrade\destination-one",
        ("installer",),
        True,
    ),
    "Upgrade sync two": (
        r"C:\upgrade\source-two",
        r"C:\upgrade\destination-two",
        ("rollback",),
        False,
    ),
}
HISTORY_MESSAGES = {"baseline history event", "settings history event", "incident history event"}


def _paths() -> tuple[Path, Path]:
    config_dir = Path(os.environ["MUTAGEN_CONTROL_CONFIG_DIR"])
    history_path = Path(os.environ["MUTAUI_SELF_TEST_HISTORY_PATH"])
    if settings_module.settings_path().parent.resolve() != config_dir.resolve():
        raise AssertionError("Settings path is outside the persistent installer profile.")
    return config_dir, history_path


def _seed() -> None:
    config_dir, history_path = _paths()
    settings_module.write_settings(
        settings_module.settings_path(), {**settings_module.DEFAULT_SETTINGS, "theme": "dark"}
    )
    profiles = profiles_module.ConnectionProfileStore(config_dir / "connection-profiles.json")
    for name, (alpha, beta, tags, favorite) in PROFILES.items():
        profiles.create(name, alpha, beta, kind="sync", tags=tags, favorite=favorite)
    with closing(history_module.HistoryStore(history_path)) as history:
        for message in sorted(HISTORY_MESSAGES):
            history.add_event(message, "warning" if "incident" in message else "info")


def _verify() -> None:
    config_dir, history_path = _paths()
    settings = json.loads(settings_module.settings_path().read_text(encoding="utf-8"))
    if settings.get("theme") != "dark":
        raise AssertionError("The persistent theme setting was not preserved.")
    loaded = profiles_module.load_profile_store(config_dir / "connection-profiles.json")
    observed = {
        profile.name: (profile.endpoint_a, profile.endpoint_b, profile.tags, profile.favorite)
        for profile in loaded.profiles
        if profile.kind == "sync"
    }
    if not loaded.valid or len(loaded.profiles) != len(PROFILES) or observed != PROFILES:
        raise AssertionError(f"Saved connection profiles were not preserved: {loaded.warnings}")
    with closing(sqlite3.connect(f"{history_path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        messages = {row[0] for row in db.execute("SELECT message FROM events")}
    if not messages >= HISTORY_MESSAGES:
        raise AssertionError(
            f"SQLite history entries were not preserved: {HISTORY_MESSAGES - messages}"
        )
    if version != history_module.HISTORY_SCHEMA_VERSION:
        raise AssertionError(
            f"History schema is {version}, expected {history_module.HISTORY_SCHEMA_VERSION}."
        )


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in {"seed", "verify"}:
        print("Usage: installer_profile_acceptance.py seed|verify", file=sys.stderr)
        return 2
    if sys.argv[1] == "seed":
        _seed()
    else:
        _verify()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
