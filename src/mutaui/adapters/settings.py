"""Validated, versioned settings storage for Mutagen Control."""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mutaui.adapters.private_files import (
    exclusive_private_write,
    flush_directory,
    profile_lock,
    read_private_bytes,
)
from mutaui.services.forward_configuration import validate_forward_proposal
from mutaui.services.sync_configuration import validate_sync_proposal
from mutaui.services.sync_profiles import PROFILES

CURRENT_SCHEMA_VERSION = 1
MAX_SETTINGS_BYTES = 16 * 1024 * 1024


def settings_path() -> Path:
    return _config_directory() / "settings.json"


def _config_directory() -> Path:
    custom_dir = os.getenv("MUTAGEN_CONTROL_CONFIG_DIR")
    if custom_dir:
        return Path(custom_dir)
    import sys

    if sys.platform == "win32":
        return Path(os.getenv("APPDATA") or str(Path.home() / ".config")) / "MutagenControl"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "MutagenControl"
    xdg_config = Path(os.getenv("XDG_CONFIG_HOME") or str(Path.home() / ".config"))
    return xdg_config / "MutagenControl"


def _legacy_config_directories() -> tuple[Path, ...]:
    import sys

    if os.getenv("MUTAGEN_CONTROL_CONFIG_DIR"):
        return ()
    xdg_config = Path(os.getenv("XDG_CONFIG_HOME") or str(Path.home() / ".config"))
    if sys.platform == "darwin":
        return (xdg_config / "MutagenControl",)
    if sys.platform != "win32":
        return (Path.home() / ".mutaui", xdg_config / "mutaui")
    return ()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _sqlite_source_state(source: Path) -> tuple[tuple[str, tuple[int, ...] | None], ...]:
    state: list[tuple[str, tuple[int, ...] | None]] = []
    for path in (
        source,
        source.with_name(source.name + "-journal"),
        source.with_name(source.name + "-wal"),
    ):
        try:
            info = path.lstat()
        except FileNotFoundError:
            state.append((path.name, None))
            continue
        if not stat.S_ISREG(info.st_mode):
            raise SettingsValidationError(
                f"History database snapshot contains a non-file: {path.name}"
            )
        state.append(
            (
                path.name,
                (
                    info.st_dev,
                    info.st_ino,
                    info.st_size,
                    info.st_mtime_ns,
                    info.st_ctime_ns,
                ),
            )
        )
    return tuple(state)


def _backup_sqlite_file(source: Path, destination: Path) -> None:
    with tempfile.TemporaryDirectory(prefix=".profile-sqlite-", dir=destination.parent) as folder:
        snapshot = Path(folder) / source.name
        # Preserve hot rollback/WAL recovery by letting SQLite open a private copy.
        # Main and sidecars are copied separately, so reject any source change
        # detected across the copy instead of treating a mixed copy as a snapshot.
        before = _sqlite_source_state(source)
        shutil.copy2(source, snapshot)
        for suffix, (_name, file_state) in zip(("-journal", "-wal"), before[1:], strict=True):
            if file_state is not None:
                sidecar = source.with_name(source.name + suffix)
                shutil.copy2(sidecar, snapshot.with_name(snapshot.name + suffix))
        after = _sqlite_source_state(source)
        if before != after:
            raise SettingsValidationError(
                f"History database changed while its snapshot was copied: {source.name}"
            )
        for suffix, (_name, file_state) in zip(("", "-journal", "-wal"), before, strict=True):
            if file_state is not None:
                copied = snapshot.with_name(snapshot.name + suffix)
                original = source.with_name(source.name + suffix) if suffix else source
                if _file_sha256(original) != _file_sha256(copied):
                    raise SettingsValidationError(
                        f"History database changed while its snapshot was copied: {source.name}"
                    )
        if after != _sqlite_source_state(source):
            raise SettingsValidationError(
                f"History database changed while its snapshot was verified: {source.name}"
            )
        source_db = sqlite3.connect(snapshot)
        target_db = sqlite3.connect(destination)
        try:
            source_db.backup(target_db)
        finally:
            target_db.close()
            source_db.close()


def _same_sqlite_snapshot(source: Path, destination: Path) -> bool:
    with tempfile.TemporaryDirectory(prefix=".profile-compare-", dir=destination.parent) as folder:
        source_snapshot = Path(folder) / "source.sqlite3"
        destination_snapshot = Path(folder) / "destination.sqlite3"
        _backup_sqlite_file(source, source_snapshot)
        # A second process may have committed changes only to the destination WAL.
        # The backup includes those pages before its bytes are compared; hashing
        # the main file alone would incorrectly accept a stale copy.
        _backup_sqlite_file(destination, destination_snapshot)
        return _file_sha256(source_snapshot) == _file_sha256(destination_snapshot)


def migrate_legacy_profile() -> tuple[Path, ...]:
    """Copy old profile files safely and record imported sources for crash recovery."""
    target_root = _config_directory()
    receipt_path = target_root / ".mutagen-profile-migration.json"
    receipt: dict[str, dict[str, str]] = {}
    if receipt_path.is_symlink():
        raise SettingsValidationError("Cannot follow a linked profile migration receipt.")
    try:
        receipt_bytes = read_private_bytes(receipt_path)
        if receipt_bytes is not None:
            data = json.loads(receipt_bytes.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Unsupported profile migration receipt")
            version = data.get("schema_version")
            expected_fields = {"schema_version", "sources"}
            if version == 2:
                expected_fields.add("completed")
            if (
                type(version) is not int
                or version not in (1, 2)
                or set(data) != expected_fields
                or not isinstance(data.get("sources"), dict)
                or (version == 2 and type(data.get("completed")) is not bool)
            ):
                raise ValueError("Unsupported profile migration receipt")
            receipt = data["sources"]
            if any(
                not isinstance(source_root, str)
                or not isinstance(entries, dict)
                or any(
                    not isinstance(relative, str)
                    or not isinstance(digest, str)
                    or len(digest) != 64
                    or any(char not in "0123456789abcdef" for char in digest)
                    for relative, digest in entries.items()
                )
                for source_root, entries in receipt.items()
            ):
                raise ValueError("Malformed profile migration receipt")
            if version == 2 and data["completed"]:
                return ()
            if version == 1:
                _atomic_write_bytes(
                    receipt_path,
                    json.dumps(
                        {"schema_version": 2, "completed": True, "sources": receipt},
                        sort_keys=True,
                        indent=2,
                    ).encode("utf-8")
                    + b"\n",
                )
                return ()
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        raise SettingsValidationError(f"Profile migration receipt is invalid: {exc}") from exc
    sources = tuple(
        source
        for source in _legacy_config_directories()
        if source.resolve() != target_root.resolve() and source.is_dir()
    )
    if any(source.is_symlink() for source in sources):
        raise SettingsValidationError("Cannot migrate a linked legacy profile directory.")
    files: dict[Path, list[tuple[Path, Path, str]]] = {}
    for source in sources:
        if (
            any(
                (source / f"metrics.sqlite3{suffix}").exists()
                for suffix in ("-journal", "-wal", "-shm")
            )
            and not (source / "metrics.sqlite3").is_file()
        ):
            raise SettingsValidationError(
                f"History database sidecar has no database to recover: {source}"
            )
        for path in source.rglob("*"):
            if path.is_symlink():
                raise SettingsValidationError(f"Cannot migrate linked profile data: {path}")
            if not path.is_file():
                continue
            relative = path.relative_to(source)
            if relative.name in {
                "metrics.sqlite3-journal",
                "metrics.sqlite3-wal",
                "metrics.sqlite3-shm",
            }:
                continue
            digest = _file_sha256(path)
            previous = files.get(relative, [])
            if previous and previous[0][2] != digest:
                raise SettingsValidationError(
                    f"Conflicting legacy profile files need manual resolution: {relative}"
                )
            if relative.name == receipt_path.name:
                raise SettingsValidationError(f"Reserved profile migration filename: {relative}")
            previous.append((source, path, digest))
            files[relative] = previous

    plan: dict[Path, tuple[Path, str]] = {}
    receipt_updates: dict[str, dict[str, str]] = {}
    for relative, candidates in files.items():
        source_root, source, source_digest = candidates[0]
        destination = target_root / relative
        parent = target_root
        for part in relative.parts[:-1]:
            parent /= part
            if parent.is_symlink():
                raise SettingsValidationError(
                    f"Cannot migrate through linked profile data: {parent}"
                )
        if destination.is_symlink() or (destination.exists() and not destination.is_file()):
            raise SettingsValidationError(
                f"Cannot migrate over non-file profile data: {destination}"
            )
        imported = all(
            receipt.get(str(source_root.resolve()), {}).get(relative.as_posix()) == digest
            for source_root, _candidate, digest in candidates
        )
        if relative.name == "metrics.sqlite3" and destination.exists() and imported:
            # A receipt hashes the main file, but committed WAL pages may change
            # without changing those bytes. Compare the SQLite backup bytes before
            # treating a previously copied history database as imported.
            imported = _same_sqlite_snapshot(source, destination)
        if destination.exists() and imported:
            continue
        same_source = destination.exists() and _file_sha256(destination) == source_digest
        same_sqlite = (
            destination.exists()
            and relative.name == "metrics.sqlite3"
            and not imported
            and not same_source
            and _same_sqlite_snapshot(source, destination)
        )
        if destination.exists() and not imported and not same_source and not same_sqlite:
            raise SettingsValidationError(
                f"Conflicting current and legacy profile files need manual resolution: {relative}"
            )
        if (
            relative.name == "metrics.sqlite3"
            and destination.exists()
            and not imported
            and not same_sqlite
        ):
            suffixes = ("-journal", "-wal", "-shm")
            sidecars = tuple(source.with_name(source.name + suffix) for suffix in suffixes) + tuple(
                destination.with_name(destination.name + suffix) for suffix in suffixes
            )
            if any(sidecar.exists() for sidecar in sidecars):
                raise SettingsValidationError(
                    "Conflicting history databases need manual resolution before migration."
                )
        if not destination.exists():
            plan[relative] = (source, source_digest)
        for candidate_root, _candidate, digest in candidates:
            receipt_source_root = str(candidate_root.resolve())
            receipt_updates.setdefault(receipt_source_root, {})[relative.as_posix()] = digest

    copied: list[Path] = []
    for relative, (source, source_digest) in plan.items():
        destination = target_root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".profile-migration-", dir=destination.parent
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            if relative.name == "metrics.sqlite3":
                _backup_sqlite_file(source, temporary)
            else:
                shutil.copy2(source, temporary)
                try:
                    staged_digest = _file_sha256(temporary)
                    current_source_digest = _file_sha256(source)
                except OSError as exc:
                    raise SettingsValidationError(
                        f"Legacy profile changed during migration: {relative}"
                    ) from exc
                if staged_digest != source_digest or current_source_digest != source_digest:
                    raise SettingsValidationError(
                        f"Legacy profile changed during migration: {relative}"
                    )
            try:
                os.link(temporary, destination)
            except FileExistsError as exc:
                if _file_sha256(destination) != _file_sha256(temporary):
                    raise SettingsValidationError(
                        f"Profile changed during migration: {relative}"
                    ) from exc
            copied.append(destination)
        finally:
            temporary.unlink(missing_ok=True)

    # Do not mark the migration complete if a source changed after it was staged.
    # SQLite is first copied through its backup API so committed WAL pages are
    # included. The resulting backup files are compared byte-for-byte (not by
    # row content), which can conservatively flag equal data with different layout.
    for relative, candidates in files.items():
        if relative.name == "metrics.sqlite3":
            destination = target_root / relative
            for _source_root, source, _source_digest in candidates:
                try:
                    same_snapshot = _same_sqlite_snapshot(source, destination)
                except (OSError, sqlite3.DatabaseError) as exc:
                    raise SettingsValidationError(
                        f"History database changed during migration: {relative}"
                    ) from exc
                if not same_snapshot:
                    raise SettingsValidationError(
                        f"Conflicting current and legacy profile files need manual resolution: {relative}"
                    )
            continue
        if relative in plan:
            destination = target_root / relative
            try:
                published_digest = _file_sha256(destination)
            except OSError as exc:
                raise SettingsValidationError(
                    f"Current profile changed during migration: {relative}"
                ) from exc
            if published_digest != plan[relative][1]:
                raise SettingsValidationError(
                    f"Current profile changed during migration: {relative}"
                )
        for _source_root, source, source_digest in candidates:
            try:
                current_source_digest = _file_sha256(source)
            except OSError as exc:
                raise SettingsValidationError(
                    f"Legacy profile changed during migration: {relative}"
                ) from exc
            if current_source_digest != source_digest:
                raise SettingsValidationError(
                    f"Legacy profile changed during migration: {relative}"
                )

    for receipt_source_root, entries in receipt_updates.items():
        receipt.setdefault(receipt_source_root, {}).update(entries)
    _atomic_write_bytes(
        receipt_path,
        json.dumps(
            {"schema_version": 2, "completed": True, "sources": receipt},
            sort_keys=True,
            indent=2,
        ).encode("utf-8")
        + b"\n",
    )

    return tuple(copied)


DEFAULT_SETTINGS: dict[str, Any] = {
    "schema_version": CURRENT_SCHEMA_VERSION,
    "theme": "system",
    "language": "en",
    "onboarding_completed": False,
    "check_updates_on_startup": False,
    "binary": "",
    "interval": 4,
    "metric_interval": 2,
    "adaptive_poll": True,
    "adaptive_fast": 2,
    "adaptive_idle": 30,
    "adaptive_quiet": 90,
    "new_sync_profile": "default",
    "eco_tray": True,
    "tray": True,
    "alerts": True,
    "quiet_hours_enabled": False,
    "quiet_hours_start": "22:00",
    "quiet_hours_end": "07:00",
    "cpu_alert_on": False,
    "cpu_alert_limit": 90,
    "ram_alert_on": False,
    "ram_alert_limit": 1024,
    "alert_hold": 20,
    "health_mode": "monitor_only",
    "health_failure_count": 3,
    "health_failure_elapsed": 120,
    "health_cooldown": 60,
    "health_max_attempts": 2,
    "health_attempt_window": 1800,
    "health_environment_grace": 120,
    "favorites": {"sync": [], "forward": []},
    "session_prefs": {},
}


@dataclass(frozen=True)
class SettingsLoad:
    values: dict[str, Any]
    warnings: tuple[str, ...] = ()


class SettingsValidationError(OSError):
    """Raised when a settings write would persist invalid or future data."""


@dataclass(frozen=True)
class SettingsMigrationResult:
    migrated: bool
    backup_path: Path | None = None
    message: str = ""


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise SettingsValidationError("Settings data cannot be a symbolic link.")
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=".settings-restore-", suffix=".tmp", delete=False
        ) as stream:
            temp_path = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
        flush_directory(path.parent)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _exclusive_backup(path: Path, label: str, data: bytes) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    backup = path.with_name(f"{path.name}.{label}.{stamp}.bak")
    exclusive_private_write(backup, data)
    return backup


def migrate_settings_file(path: str | Path) -> SettingsMigrationResult:
    """Normalize a legacy supported settings file, preserving exact rollback bytes."""
    target = Path(path)
    with profile_lock(target.parent):
        return _migrate_settings_file_locked(target)


def _migrate_settings_file_locked(target: Path) -> SettingsMigrationResult:
    try:
        original = read_private_bytes(target)
        if original is None:
            raise FileNotFoundError("Settings source is missing.")
        raw = json.loads(original.decode("utf-8"))
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        raise SettingsValidationError(f"Settings cannot be migrated safely: {exc}") from exc
    if not isinstance(raw, dict):
        raise SettingsValidationError("Settings root is not an object; source was left unchanged.")
    version = raw.get("schema_version", 0)
    if type(version) is not int or version < 0 or version > CURRENT_SCHEMA_VERSION:
        raise SettingsValidationError("Settings schema is unsupported; source was left unchanged.")
    validated = _validate_settings(raw, allow_legacy=True)
    if validated.warnings:
        raise SettingsValidationError(
            "Settings validation failed; source was left unchanged: "
            + "; ".join(validated.warnings)
        )
    if version == CURRENT_SCHEMA_VERSION and validated.values == raw:
        return SettingsMigrationResult(False, None, "Settings are already current.")
    migrated_values = {key: copy.deepcopy(validated.values[key]) for key in DEFAULT_SETTINGS}
    migrated_values["schema_version"] = CURRENT_SCHEMA_VERSION
    sidecar = target.with_name(target.name + ".last-valid.bak")
    previous_sidecar = read_private_bytes(sidecar)
    backup = _exclusive_backup(target, "pre-migration", original)
    if read_private_bytes(target) != original:
        raise SettingsValidationError(
            "Settings changed during migration preparation; original backup retained."
        )
    expected = json.dumps(migrated_values, indent=2, ensure_ascii=False).encode("utf-8")
    try:
        write_settings(target, migrated_values)
        checked = load_settings(target)
        if checked.warnings or checked.values != migrated_values:
            raise SettingsValidationError("Migrated settings did not pass read-back validation.")
    except Exception as exc:
        current_bytes = read_private_bytes(target)
        current_sidecar = read_private_bytes(sidecar)
        if current_bytes not in (original, expected) or current_sidecar not in (
            previous_sidecar,
            expected,
        ):
            raise SettingsValidationError(
                "Settings changed during migration recovery; newer bytes and the original backup were preserved."
            ) from exc
        if current_bytes == expected:
            _atomic_write_bytes(target, original)
        if current_sidecar == expected and current_sidecar != previous_sidecar:
            if previous_sidecar is None:
                sidecar.unlink()
                flush_directory(sidecar.parent)
            else:
                _atomic_write_bytes(sidecar, previous_sidecar)
        raise
    return SettingsMigrationResult(
        True, backup, "Legacy settings migrated; exact source backup created."
    )


def rollback_settings_migration(path: str | Path, backup_path: str | Path) -> Path:
    """Restore an exact migration backup after validating both current and backup data."""
    target = Path(path)
    backup = Path(backup_path)
    try:
        with profile_lock(target.parent):
            return _rollback_settings_migration_locked(target, backup)
    except OSError as exc:
        raise SettingsValidationError(
            f"Settings rollback could not complete safely: {exc}"
        ) from exc


def _rollback_settings_migration_locked(target: Path, backup: Path) -> Path:
    prefix = target.name + ".pre-migration."
    if (
        backup.parent.resolve() != target.parent.resolve()
        or not backup.name.startswith(prefix)
        or not backup.name.endswith(".bak")
    ):
        raise SettingsValidationError("Rollback backup must be a sibling pre-migration backup.")
    current_bytes = read_private_bytes(target)
    if current_bytes is None:
        raise SettingsValidationError("Current settings are missing; rollback refused.")
    try:
        current = validate_settings(json.loads(current_bytes.decode("utf-8")))
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise SettingsValidationError("Current settings are invalid; rollback refused.") from exc
    if current.warnings:
        raise SettingsValidationError("Current settings are invalid; refusing rollback overwrite.")
    try:
        original = read_private_bytes(backup)
        if original is None:
            raise FileNotFoundError("Migration backup is missing.")
        raw = json.loads(original.decode("utf-8"))
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        raise SettingsValidationError(f"Migration backup is unreadable: {exc}") from exc
    previous = _validate_settings(raw, allow_legacy=True)
    if previous.warnings:
        raise SettingsValidationError("Migration backup is invalid; rollback refused.")
    _exclusive_backup(target, "pre-rollback", current_bytes)
    if read_private_bytes(target) != current_bytes or read_private_bytes(backup) != original:
        raise SettingsValidationError(
            "Settings or backup changed during rollback preparation; all generations were retained."
        )
    _atomic_write_bytes(target, original)
    return target


def _is_int(value: Any, minimum: int, maximum: int) -> bool:
    return type(value) is int and minimum <= value <= maximum


def validate_settings(raw: Any) -> SettingsLoad:
    return _validate_settings(raw, allow_legacy=False)


def _validate_settings(raw: Any, *, allow_legacy: bool) -> SettingsLoad:
    if not isinstance(raw, dict):
        return SettingsLoad(
            copy.deepcopy(DEFAULT_SETTINGS), ("Settings root must be a JSON object.",)
        )

    values = copy.deepcopy(DEFAULT_SETTINGS)
    values.update(
        {key: copy.deepcopy(value) for key, value in raw.items() if key in DEFAULT_SETTINGS}
    )
    warnings: list[str] = []

    version = raw.get("schema_version")
    if type(version) is not int or version < 0:
        if "schema_version" not in raw:
            version = 0 if allow_legacy else CURRENT_SCHEMA_VERSION
        else:
            warnings.append("Settings schema version is invalid; defaults were used for it.")
            version = CURRENT_SCHEMA_VERSION
        values["schema_version"] = CURRENT_SCHEMA_VERSION
    elif version < CURRENT_SCHEMA_VERSION and not allow_legacy:
        warnings.append("Settings require migration; defaults were used until migration completes.")
        values["schema_version"] = CURRENT_SCHEMA_VERSION
    elif version > CURRENT_SCHEMA_VERSION:
        warnings.append(
            "Settings were written by a newer application; saving is blocked to preserve them."
        )
        values["schema_version"] = version
    else:
        values["schema_version"] = CURRENT_SCHEMA_VERSION

    string_keys = {"binary": 4096}
    for key, max_length in string_keys.items():
        value = raw.get(key, DEFAULT_SETTINGS[key])
        if not isinstance(value, str) or len(value) > max_length or "\x00" in value:
            values[key] = DEFAULT_SETTINGS[key]
            warnings.append(f"Invalid setting '{key}'; default used.")

    for key in ("quiet_hours_start", "quiet_hours_end"):
        value = raw.get(key, DEFAULT_SETTINGS[key])
        if (
            not isinstance(value, str)
            or len(value) != 5
            or value[2] != ":"
            or not value[:2].isdigit()
            or not value[3:].isdigit()
            or int(value[:2]) > 23
            or int(value[3:]) > 59
        ):
            values[key] = DEFAULT_SETTINGS[key]
            warnings.append(f"Invalid setting '{key}'; default used.")

    integer_ranges = {
        "interval": (2, 30),
        "metric_interval": (1, 10),
        "adaptive_fast": (2, 15),
        "adaptive_idle": (5, 180),
        "adaptive_quiet": (15, 900),
        "cpu_alert_limit": (1, 1600),
        "ram_alert_limit": (64, 131072),
        "alert_hold": (5, 600),
        "health_failure_count": (3, 10),
        "health_failure_elapsed": (30, 900),
        "health_cooldown": (60, 3600),
        "health_max_attempts": (1, 2),
        "health_attempt_window": (1800, 86400),
        "health_environment_grace": (30, 900),
    }
    for key, (minimum, maximum) in integer_ranges.items():
        value = raw.get(key, DEFAULT_SETTINGS[key])
        valid = _is_int(value, minimum, maximum)
        if key == "metric_interval":
            valid = valid and value in {1, 2, 3, 5, 10}
        if not valid:
            values[key] = DEFAULT_SETTINGS[key]
            warnings.append(f"Invalid setting '{key}'; default used.")

    boolean_keys = {
        "adaptive_poll",
        "eco_tray",
        "tray",
        "alerts",
        "quiet_hours_enabled",
        "cpu_alert_on",
        "ram_alert_on",
        "onboarding_completed",
        "check_updates_on_startup",
    }
    for key in boolean_keys:
        value = raw.get(key, DEFAULT_SETTINGS[key])
        if type(value) is not bool:
            values[key] = DEFAULT_SETTINGS[key]
            warnings.append(f"Invalid setting '{key}'; default used.")

    profile = raw.get("new_sync_profile", DEFAULT_SETTINGS["new_sync_profile"])
    if not isinstance(profile, str) or profile not in PROFILES:
        values["new_sync_profile"] = DEFAULT_SETTINGS["new_sync_profile"]
        warnings.append("Invalid setting 'new_sync_profile'; default used.")

    health_mode = raw.get("health_mode", DEFAULT_SETTINGS["health_mode"])
    if not isinstance(health_mode, str) or health_mode not in {
        "monitor_only",
        "assisted",
        "auto_safe",
    }:
        values["health_mode"] = DEFAULT_SETTINGS["health_mode"]
        warnings.append("Invalid setting 'health_mode'; monitor-only mode used.")

    for key, choices in (("theme", {"system", "light", "dark"}), ("language", {"en", "cs"})):
        value = raw.get(key, DEFAULT_SETTINGS[key])
        if not isinstance(value, str) or value not in choices:
            values[key] = DEFAULT_SETTINGS[key]
            warnings.append(f"Invalid setting '{key}'; default used.")

    favorites = raw.get("favorites", DEFAULT_SETTINGS["favorites"])
    if not isinstance(favorites, dict):
        values["favorites"] = copy.deepcopy(DEFAULT_SETTINGS["favorites"])
        warnings.append("Invalid setting 'favorites'; defaults used.")
    else:
        clean_favorites: dict[str, list[str]] = {}
        for kind in ("sync", "forward"):
            entries = favorites.get(kind, [])
            if (
                not isinstance(entries, list)
                or len(entries) > 10000
                or any(not isinstance(item, str) or len(item) > 2048 for item in entries)
            ):
                clean_favorites[kind] = []
                warnings.append(f"Invalid favorites for '{kind}'; defaults used.")
            else:
                clean_favorites[kind] = list(dict.fromkeys(entries))
        values["favorites"] = clean_favorites

    session_prefs = raw.get("session_prefs", {})
    clean_prefs: dict[str, dict[str, Any]] = {}
    if not isinstance(session_prefs, dict) or len(session_prefs) > 10000:
        warnings.append("Invalid setting 'session_prefs'; defaults used.")
    else:
        for identifier, prefs in session_prefs.items():
            if (
                not isinstance(identifier, str)
                or len(identifier) > 2048
                or not isinstance(prefs, dict)
            ):
                warnings.append("Invalid session preference entry; entry ignored.")
                continue
            note = prefs.get("note", "")
            notifications = prefs.get("notifications", True)
            if not isinstance(note, str) or len(note) > 10000 or type(notifications) is not bool:
                warnings.append("Invalid session preference values; entry ignored.")
                continue
            proposed = prefs.get("configuration_proposal", {})
            clean_proposed: dict[str, Any] = {}
            if not isinstance(proposed, dict) or len(proposed) > 64:
                warnings.append("Invalid session configuration proposal; proposals discarded.")
            else:
                for field, value in proposed.items():
                    if not isinstance(field, str):
                        warnings.append("Invalid proposed configuration field; proposal ignored.")
                        continue
                    try:
                        clean_proposed[field] = validate_sync_proposal(field, value)
                    except (ValueError, TypeError):
                        warnings.append(
                            f"Invalid proposed configuration '{field}'; proposal ignored."
                        )
            forward_proposed = prefs.get("forward_configuration_proposal", {})
            clean_forward_proposed: dict[str, Any] = {}
            if not isinstance(forward_proposed, dict) or len(forward_proposed) > 64:
                warnings.append("Invalid forwarding configuration proposal; proposals discarded.")
            else:
                for field, value in forward_proposed.items():
                    if not isinstance(field, str):
                        warnings.append("Invalid proposed forwarding field; proposal ignored.")
                        continue
                    try:
                        clean_forward_proposed[field] = validate_forward_proposal(field, value)
                    except (ValueError, TypeError):
                        warnings.append(
                            f"Invalid proposed forwarding configuration '{field}'; proposal ignored."
                        )
            clean_prefs[identifier] = {
                "note": note,
                "notifications": notifications,
                "configuration_proposal": clean_proposed,
                "forward_configuration_proposal": clean_forward_proposed,
            }
    values["session_prefs"] = clean_prefs

    return SettingsLoad(values, tuple(dict.fromkeys(warnings)))


def load_settings(path: str | Path) -> SettingsLoad:
    path = Path(path)
    try:
        source = read_private_bytes(path, limit=MAX_SETTINGS_BYTES)
    except OSError:
        return SettingsLoad(
            copy.deepcopy(DEFAULT_SETTINGS), ("Settings file is unreadable; safe defaults loaded.",)
        )
    if source is None:
        restored = _restore_last_valid_settings(path, source)
        if restored is not None:
            return restored
        return SettingsLoad(copy.deepcopy(DEFAULT_SETTINGS))
    try:
        raw = json.loads(source.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        restored = _restore_last_valid_settings(path, source)
        if restored is not None:
            return restored
        return SettingsLoad(
            copy.deepcopy(DEFAULT_SETTINGS), ("Settings file is unreadable; safe defaults loaded.",)
        )
    return _validate_settings(raw, allow_legacy=False)


def _restore_last_valid_settings(path: Path, source: bytes | None) -> SettingsLoad | None:
    backup = _load_last_valid_settings(path)
    if backup is None:
        return None
    backup_path = path.with_name(path.name + ".last-valid.bak")
    try:
        with profile_lock(path.parent):
            changed_warning = (
                "Settings changed during recovery; current data was left untouched.",
            )
            if read_private_bytes(path) != source or read_private_bytes(backup_path) != backup[0]:
                return SettingsLoad(copy.deepcopy(DEFAULT_SETTINGS), changed_warning)
            if source is not None:
                _exclusive_backup(path, "corrupt", source)
            if read_private_bytes(path) != source or read_private_bytes(backup_path) != backup[0]:
                return SettingsLoad(copy.deepcopy(DEFAULT_SETTINGS), changed_warning)
            _atomic_write_bytes(path, backup[0])
            return SettingsLoad(
                backup[1].values, ("Settings restored from the last valid settings backup.",)
            )
    except OSError:
        return SettingsLoad(
            copy.deepcopy(DEFAULT_SETTINGS),
            ("Settings recovery failed; inspect current settings and retained backups.",),
        )


def _load_last_valid_settings(path: Path) -> tuple[bytes, SettingsLoad] | None:
    backup_path = path.with_name(path.name + ".last-valid.bak")
    try:
        payload = read_private_bytes(backup_path, limit=MAX_SETTINGS_BYTES)
        if payload is None:
            return None
        loaded = validate_settings(json.loads(payload.decode("utf-8")))
    except (OSError, UnicodeError, ValueError, TypeError, RecursionError):
        return None
    if loaded.warnings:
        return None
    return payload, loaded


def write_settings(path: str | Path, data: dict[str, Any]) -> None:
    path = Path(path)
    with profile_lock(path.parent):
        _write_settings_locked(path, data)


def _write_settings_locked(path: Path, data: dict[str, Any]) -> None:
    if not isinstance(data, dict):
        raise SettingsValidationError("Settings must be a JSON object.")
    if (
        type(data.get("schema_version", CURRENT_SCHEMA_VERSION)) is int
        and data.get("schema_version", CURRENT_SCHEMA_VERSION) > CURRENT_SCHEMA_VERSION
    ):
        raise SettingsValidationError(
            "Settings were written by a newer application; refusing to overwrite them."
        )

    validated = validate_settings(data)
    if validated.warnings:
        raise SettingsValidationError(
            "Refusing to save invalid settings: " + "; ".join(validated.warnings)
        )
    payload = json.dumps(validated.values, indent=2, ensure_ascii=False).encode("utf-8")
    if len(payload) > MAX_SETTINGS_BYTES:
        raise SettingsValidationError("Settings exceed the size limit; current data was retained.")

    path.parent.mkdir(parents=True, exist_ok=True)
    previous_bytes = read_private_bytes(path)
    if previous_bytes is not None:
        try:
            raw = json.loads(previous_bytes)
        except (UnicodeError, ValueError, RecursionError):
            raw = None
        if (
            isinstance(raw, dict)
            and type(raw.get("schema_version")) is int
            and raw["schema_version"] > CURRENT_SCHEMA_VERSION
        ):
            raise SettingsValidationError(
                "Settings on disk were written by a newer application; refusing to overwrite them."
            )
        if validate_settings(raw).warnings:
            backup = path.with_name(path.name + ".invalid.bak")
            if not backup.exists():
                exclusive_private_write(backup, previous_bytes)

    # Write the main settings file first. Only after a successful replace,
    # update the sidecar as the newest confirmed known-good settings generation.
    _atomic_write_bytes(path, payload)
    with contextlib.suppress(OSError):
        _atomic_write_bytes(path.with_name(path.name + ".last-valid.bak"), payload)
