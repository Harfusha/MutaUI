"""Opt-in, per-user Linux file-manager hooks for packaged MutaUI builds."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Final


class IntegrationError(RuntimeError):
    """Raised when an integration cannot be changed safely."""


_NAUTILUS_RELATIVE: Final = Path("nautilus/scripts/MutaUI/Open folder in MutaUI")
_DOLPHIN_RELATIVE: Final = Path("kio/servicemenus/mutaui-open-folder.desktop")
_NEMO_RELATIVE: Final = Path("nemo/scripts/Open folder in MutaUI")
_MANIFEST_RELATIVE: Final = Path("mutaui/integrations/linux-file-manager.json")
_LEGACY_MANAGED_FILES: Final = (_NAUTILUS_RELATIVE, _DOLPHIN_RELATIVE)
_MANAGED_FILES: Final = (*_LEGACY_MANAGED_FILES, _NEMO_RELATIVE)
_LEGACY_MANIFEST_VERSION: Final = 2
_PREVIOUS_MANIFEST_VERSION: Final = 3
_MANIFEST_VERSION: Final = 4


def _assert_linux(platform_name: str | None) -> None:
    platform = sys.platform if platform_name is None else platform_name
    if not platform.startswith("linux"):
        raise IntegrationError("Linux only: file-manager integration is unavailable.")


def _data_home(data_home: Path | str | None) -> Path:
    if data_home is None:
        configured = os.environ.get("XDG_DATA_HOME")
        root = Path(configured).expanduser() if configured else Path.home() / ".local/share"
    else:
        root = Path(data_home).expanduser()
    if not root.is_absolute():
        raise IntegrationError("XDG data directory must be an absolute path.")
    return root


def _safe_path(root: Path, relative: Path) -> Path:
    """Return a managed path after rejecting symlinked existing components."""
    current = root
    if current.exists() and (current.is_symlink() or not current.is_dir()):
        raise IntegrationError("XDG data directory is not a safe directory.")
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise IntegrationError(f"Refusing symlink in integration path: {current}")
        if current.exists() and not current.is_dir() and current != root / relative:
            raise IntegrationError(f"Integration path component is not a directory: {current}")
    return current


def _desktop_exec_arg(value: str) -> str:
    """Encode one executable argument for a freedesktop Desktop Entry Exec key."""
    escaped = value.replace("%", "%%")
    escaped = escaped.replace("\\", "\\\\")
    for char in ('"', "`", "$"):
        escaped = escaped.replace(char, "\\" + char)
    # Desktop Entry string escapes are decoded before Exec quoting.
    escaped = escaped.replace("\\", "\\\\")
    escaped = escaped.replace("\t", r"\t").replace("\n", r"\n").replace("\r", r"\r")
    return f'"{escaped}"'


def _hook_contents(executable: Path) -> dict[Path, bytes]:
    executable_text = str(executable)
    shell_executable = shlex.quote(executable_text)

    def selection_script(environment_variable: str) -> bytes:
        return (
            "#!/bin/sh\n"
            "set -eu\n"
            "if [ ! -r /dev/fuse ] || [ ! -w /dev/fuse ]; then\n"
            "  APPIMAGE_EXTRACT_AND_RUN=1\n"
            "  export APPIMAGE_EXTRACT_AND_RUN\n"
            "fi\n"
            f"selected=${{{environment_variable}-}}\n"
            "newline='\n'\n"
            'case "$selected" in\n'
            '  *"$newline") selected=${selected%"$newline"} ;;\n'
            "esac\n"
            '[ -n "$selected" ] || exit 2\n'
            'case "$selected" in *"$newline"*) exit 2 ;; esac\n'
            f'exec {shell_executable} --open-folder "$selected"\n'
        ).encode()

    dolphin = (
        "[Desktop Entry]\n"
        "Type=Service\n"
        "MimeType=inode/directory;\n"
        "X-KDE-ServiceTypes=KonqPopupMenu/Plugin\n"
        "X-KDE-RequiredNumberOfUrls=1\n"
        "Actions=mutauiOpenFolder;\n"
        "X-KDE-Priority=TopLevel\n"
        "\n"
        "[Desktop Action mutauiOpenFolder]\n"
        "Name=Open folder in MutaUI\n"
        "Name[cs]=Otevřít složku v MutaUI\n"
        f"Exec=/usr/bin/env APPIMAGE_EXTRACT_AND_RUN=1 {_desktop_exec_arg(executable_text)} --open-folder %f\n"
        "Icon=folder-open\n"
    ).encode()
    return {
        _NAUTILUS_RELATIVE: selection_script("NAUTILUS_SCRIPT_SELECTED_FILE_PATHS"),
        _DOLPHIN_RELATIVE: dolphin,
        _NEMO_RELATIVE: selection_script("NEMO_SCRIPT_SELECTED_FILE_PATHS"),
    }


def _digest(contents: bytes) -> str:
    return hashlib.sha256(contents).hexdigest()


def _load_manifest(path: Path, *, allow_legacy: bool = False) -> dict[str, object]:
    if path.is_symlink() or not path.is_file():
        raise IntegrationError("Integration ownership manifest is missing or unsafe.")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise IntegrationError("Integration ownership manifest is invalid.") from exc
    if not isinstance(manifest, dict):
        raise IntegrationError("Integration ownership manifest has an unsupported format.")
    version = manifest.get("version")
    if version in (_LEGACY_MANIFEST_VERSION, _PREVIOUS_MANIFEST_VERSION) and not allow_legacy:
        raise IntegrationError(
            "Legacy integration manifest requires explicit migration; run "
            "--migrate-linux-file-manager-integration first."
        )
    if version == _LEGACY_MANIFEST_VERSION and allow_legacy:
        managed_files: tuple[Path, ...] = _LEGACY_MANAGED_FILES
    elif version == _PREVIOUS_MANIFEST_VERSION and allow_legacy or version == _MANIFEST_VERSION:
        managed_files = _MANAGED_FILES
    else:
        raise IntegrationError("Integration ownership manifest has an unsupported format.")
    files = manifest.get("files")
    expected = {relative.as_posix() for relative in managed_files}
    if not isinstance(files, dict) or set(files) != expected:
        raise IntegrationError("Integration ownership manifest has unexpected paths.")
    executable = manifest.get("executable")
    if not isinstance(executable, str) or not Path(executable).is_absolute():
        raise IntegrationError("Integration ownership manifest has no valid executable path.")
    return manifest


def _verify_owned_files(root: Path, manifest: dict[str, object]) -> list[tuple[Path, str]]:
    files = manifest["files"]
    assert isinstance(files, dict)
    verified: list[tuple[Path, str]] = []
    for relative_text in files:
        relative = Path(relative_text)
        destination = _safe_path(root, relative)
        expected_hash = files[relative.as_posix()]
        if not isinstance(expected_hash, str):
            raise IntegrationError("Integration ownership manifest has invalid hashes.")
        if not destination.is_file() or _digest(destination.read_bytes()) != expected_hash:
            raise IntegrationError(
                f"Managed integration file was modified or removed: {destination}"
            )
        verified.append((destination, expected_hash))
    return verified


def _make_parents(root: Path, destination: Path, created_dirs: list[Path]) -> None:
    if not root.exists():
        missing_root: list[Path] = []
        current = root
        while not current.exists():
            missing_root.append(current)
            current = current.parent
        if current.is_symlink() or not current.is_dir():
            raise IntegrationError("XDG data directory parent is not a safe directory.")
        for directory in reversed(missing_root):
            directory.mkdir()
            created_dirs.append(directory)
    elif root.is_symlink() or not root.is_dir():
        raise IntegrationError("XDG data directory is not a safe directory.")
    parent = destination.parent
    missing: list[Path] = []
    current = parent
    while current != root and not current.exists():
        missing.append(current)
        current = current.parent
    if current != root and (current.is_symlink() or not current.is_dir()):
        raise IntegrationError(f"Integration parent is not a safe directory: {current}")
    for directory in reversed(missing):
        directory.mkdir()
        created_dirs.append(directory)


def _write_exclusive(path: Path, contents: bytes, mode: int) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _ensure_dolphin_executable(path: Path) -> int | None:
    """Set the user execute bit required for Dolphin service-menu actions."""
    if os.name != "posix":
        return None
    mode = path.stat().st_mode & 0o777
    if mode & 0o100:
        return None
    path.chmod(mode | 0o100)
    return mode


def _replace_file(path: Path, contents: bytes, mode: int) -> None:
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix=f".{path.name}.", dir=path.parent, delete=False
        ) as stream:
            temporary_path = Path(stream.name)
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        temporary_path.chmod(mode)
        os.replace(temporary_path, path)
    except OSError:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise


def _replace_manifest(path: Path, contents: bytes) -> None:
    _replace_file(path, contents, path.stat().st_mode & 0o777)


def is_transient_extraction_path(path: Path | str) -> bool:
    """Check if the path is located in a transient AppImage or PyInstaller extraction directory."""
    str_path = str(path)
    return any(
        token in str_path
        for token in ("/tmp/", "/temp/", "/var/tmp/", ".mount_", "appimage_extracted")
    )


def install_linux_file_manager_integration(
    executable: Path | str,
    *,
    data_home: Path | str | None = None,
    platform_name: str | None = None,
) -> str:
    """Install Nautilus, Dolphin, and Nemo hooks for the current user."""
    _assert_linux(platform_name)
    binary = Path(executable).expanduser()
    if is_transient_extraction_path(binary):
        appimage_path = os.environ.get("APPIMAGE", "").strip()
        if appimage_path:
            binary = Path(appimage_path).expanduser()
        else:
            raise IntegrationError(
                f"Refusing to register transient extraction path: {binary}. "
                "Set APPIMAGE environment variable to your permanent AppImage file path."
            )
    if not binary.is_absolute() or not binary.is_file() or binary.is_symlink():
        raise IntegrationError("Install requires an existing absolute packaged executable.")
    root = _data_home(data_home)
    contents = _hook_contents(binary)
    destinations = {relative: _safe_path(root, relative) for relative in _MANAGED_FILES}
    manifest_path = _safe_path(root, _MANIFEST_RELATIVE)

    if manifest_path.exists():
        manifest = _load_manifest(manifest_path, allow_legacy=True)
        if manifest["version"] != _MANIFEST_VERSION:
            _verify_owned_files(root, manifest)
            migrate_linux_file_manager_integration(
                binary, data_home=root, platform_name=platform_name
            )
            manifest = _load_manifest(manifest_path)
        _verify_owned_files(root, manifest)
        old_exe_str = str(manifest.get("executable", ""))
        if old_exe_str != str(binary):
            old_binary = Path(old_exe_str)
            if not old_binary.exists() or is_transient_extraction_path(old_binary):
                remove_linux_file_manager_integration(data_home=root, platform_name=platform_name)
            else:
                raise IntegrationError(
                    "Integration is installed for a different executable; remove it before reinstalling."
                )
        elif manifest["version"] == _MANIFEST_VERSION:
            try:
                repaired_mode = _ensure_dolphin_executable(destinations[_DOLPHIN_RELATIVE])
            except OSError as exc:
                raise IntegrationError(f"Could not enable the Dolphin service menu: {exc}") from exc
            return "installed" if repaired_mode is not None else "already_installed"
        else:
            raise IntegrationError(
                "Legacy integration manifest requires explicit migration; run "
                "--migrate-linux-file-manager-integration first."
            )

    if any(path.exists() for path in (*destinations.values(), manifest_path)):
        raise IntegrationError("Integration conflict: refusing to overwrite an existing file.")

    created_dirs: list[Path] = []
    created_files: list[Path] = []
    try:
        for relative, destination in destinations.items():
            _make_parents(root, destination, created_dirs)
            mode = (
                0o755
                if relative in (_NAUTILUS_RELATIVE, _DOLPHIN_RELATIVE, _NEMO_RELATIVE)
                else 0o644
            )
            _write_exclusive(destination, contents[relative], mode)
            created_files.append(destination)
        _make_parents(root, manifest_path, created_dirs)
        manifest_bytes = (
            json.dumps(
                {
                    "version": _MANIFEST_VERSION,
                    "executable": str(binary),
                    "files": {
                        relative.as_posix(): _digest(payload)
                        for relative, payload in contents.items()
                    },
                },
                indent=2,
                sort_keys=True,
            ).encode("utf-8")
            + b"\n"
        )
        _write_exclusive(manifest_path, manifest_bytes, 0o600)
        created_files.append(manifest_path)
    except (OSError, IntegrationError) as exc:
        for path in reversed(created_files):
            path.unlink(missing_ok=True)
        for directory in reversed(created_dirs):
            with suppress(OSError):
                directory.rmdir()
        if isinstance(exc, IntegrationError):
            raise
        raise IntegrationError(f"Could not install Linux file-manager integration: {exc}") from exc
    return "installed"


def remove_linux_file_manager_integration(
    *, data_home: Path | str | None = None, platform_name: str | None = None
) -> str:
    """Remove only unchanged hooks whose ownership is recorded by our manifest."""
    _assert_linux(platform_name)
    root = _data_home(data_home)
    manifest_path = _safe_path(root, _MANIFEST_RELATIVE)
    if not manifest_path.exists():
        if any(_safe_path(root, relative).exists() for relative in _MANAGED_FILES):
            raise IntegrationError(
                "Integration conflict: hooks exist without an ownership manifest."
            )
        return "not_installed"

    manifest = _load_manifest(manifest_path, allow_legacy=True)
    verified = _verify_owned_files(root, manifest)
    for path, _ in verified:
        path.unlink()
    manifest_path.unlink()
    for directory in (root / "nautilus/scripts/MutaUI", root / "nemo/scripts"):
        with suppress(OSError):
            directory.rmdir()
    return "removed"


def migrate_linux_file_manager_integration(
    executable: Path | str,
    *,
    data_home: Path | str | None = None,
    platform_name: str | None = None,
) -> str:
    """Explicitly upgrade a verified v2/v3 ownership manifest to v4."""
    _assert_linux(platform_name)
    binary = Path(executable).expanduser()
    if not binary.is_absolute() or not binary.is_file() or binary.is_symlink():
        raise IntegrationError("Migration requires an existing absolute packaged executable.")
    root = _data_home(data_home)
    manifest_path = _safe_path(root, _MANIFEST_RELATIVE)
    manifest = _load_manifest(manifest_path, allow_legacy=True)
    if manifest["version"] == _MANIFEST_VERSION:
        return "already_current"
    _verify_owned_files(root, manifest)

    contents = _hook_contents(binary)
    files = manifest["files"]
    assert isinstance(files, dict)
    destinations = {relative: _safe_path(root, relative) for relative in _MANAGED_FILES}
    missing = [relative for relative in _MANAGED_FILES if relative.as_posix() not in files]
    if any(destinations[relative].exists() for relative in missing):
        raise IntegrationError("Integration conflict: refusing to overwrite an existing file.")

    created_dirs: list[Path] = []
    created_files: list[Path] = []
    replaced_files: list[tuple[Path, bytes, int]] = []
    dolphin_mode_before: int | None = None
    try:
        for relative, destination in destinations.items():
            if relative in missing:
                _make_parents(root, destination, created_dirs)
                _write_exclusive(destination, contents[relative], 0o755)
                created_files.append(destination)
            elif destination.read_bytes() != contents[relative]:
                old_contents = destination.read_bytes()
                old_mode = destination.stat().st_mode & 0o777
                mode = 0o755 if relative == _DOLPHIN_RELATIVE else old_mode
                _replace_file(destination, contents[relative], mode)
                replaced_files.append((destination, old_contents, old_mode))
        dolphin_mode_before = _ensure_dolphin_executable(destinations[_DOLPHIN_RELATIVE])
        upgraded = {
            "version": _MANIFEST_VERSION,
            "executable": str(binary),
            "files": {
                relative.as_posix(): _digest(contents[relative]) for relative in _MANAGED_FILES
            },
        }
        _replace_manifest(
            manifest_path,
            (json.dumps(upgraded, indent=2, sort_keys=True) + "\n").encode("utf-8"),
        )
    except (OSError, IntegrationError) as exc:
        if dolphin_mode_before is not None:
            with suppress(OSError):
                destinations[_DOLPHIN_RELATIVE].chmod(dolphin_mode_before)
        for path, old_contents, old_mode in reversed(replaced_files):
            with suppress(OSError):
                _replace_file(path, old_contents, old_mode)
        for path in reversed(created_files):
            path.unlink(missing_ok=True)
        for directory in reversed(created_dirs):
            with suppress(OSError):
                directory.rmdir()
        if isinstance(exc, IntegrationError):
            raise
        raise IntegrationError(f"Could not migrate Linux file-manager integration: {exc}") from exc
    return "migrated"
