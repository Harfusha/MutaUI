"""Targeted regression tests for Batch 2F: Packaging, SBOM, GLIBC, AppImage, and signing truthfulness."""

from __future__ import annotations

import os
import plistlib
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

import mutaui
from mutaui.services.linux_file_manager_integration import (
    IntegrationError,
    install_linux_file_manager_integration,
    is_transient_extraction_path,
)
from mutaui.ui.preferences import translate_text
from scripts.ci.audit_native_libraries import (
    MAX_GLIBC_VERSION,
    audit_directory,
    scan_glibc_symbols,
)
from scripts.ci.audit_native_libraries import main as audit_native_libraries_main
from scripts.ci.patch_macos_plist import patch_plist


def test_m49_version_consistency_across_modules() -> None:
    """M49: Ensure unified application version across pyproject.toml, core, and UI."""
    pyproject_path = Path("pyproject.toml")
    with pyproject_path.open("rb") as fp:
        project_data = tomllib.load(fp)
    declared_version = project_data["project"]["version"]

    assert mutaui.__version__ == declared_version

    # Check preferences dynamic localization for versioned titles
    cs_title = translate_text(f"Mutagen Control {declared_version} · Server Manager", "cs")
    assert cs_title == f"Mutagen Control {declared_version} · Správce serverů"

    # Arbitrary version string also dynamically translates correctly
    arbitrary_title = translate_text("Mutagen Control 10.4.2 · Server Manager", "cs")
    assert arbitrary_title == "Mutagen Control 10.4.2 · Správce serverů"

    # Version label
    ver_label = translate_text(f"v{declared_version}", "cs")
    assert ver_label == f"v{declared_version}"


def test_m64_file_manager_integration_transient_path_rejection_and_appimage_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M64: Transient extraction paths must be rejected unless resolved via $APPIMAGE."""
    transient_exe = tmp_path / "appimage_extracted_12345" / "MutagenControl"
    transient_exe.parent.mkdir(parents=True)
    transient_exe.write_bytes(b"temp binary")

    assert is_transient_extraction_path(transient_exe) is True
    assert is_transient_extraction_path("/usr/bin/mutagen-control") is False
    assert is_transient_extraction_path("/home/user/Applications/MutaUI.AppImage") is False

    data_home = tmp_path / "xdg-data"

    # Unset APPIMAGE: must fail with informative error
    monkeypatch.delenv("APPIMAGE", raising=False)
    with pytest.raises(IntegrationError, match="Refusing to register transient extraction path"):
        install_linux_file_manager_integration(
            transient_exe, data_home=data_home, platform_name="linux"
        )

    # Set persistent APPIMAGE path: must succeed and resolve to stable binary
    stable_appimage = tmp_path / "Applications" / "MutagenControl.AppImage"
    stable_appimage.parent.mkdir(parents=True)
    stable_appimage.write_bytes(b"stable appimage")

    monkeypatch.setenv("APPIMAGE", str(stable_appimage))
    result = install_linux_file_manager_integration(
        transient_exe, data_home=data_home, platform_name="linux"
    )
    assert result == "installed"

    # Verify manifest recorded the stable APPIMAGE path, not the transient extraction path
    manifest_file = data_home / "mutaui" / "integrations" / "linux-file-manager.json"
    assert manifest_file.is_file()
    import json

    manifest_data = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert manifest_data["executable"] == str(stable_appimage)
    assert str(transient_exe) != manifest_data["executable"]


def test_m64_file_manager_integration_auto_heals_missing_old_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M64: Re-registering when previous executable target no longer exists auto-heals."""
    monkeypatch.setattr(
        "mutaui.services.linux_file_manager_integration.is_transient_extraction_path",
        lambda _path: False,
    )
    first_bin = tmp_path / "first_app" / "MutagenControl"
    first_bin.parent.mkdir()
    first_bin.write_bytes(b"first")

    second_bin = tmp_path / "second_app" / "MutagenControl"
    second_bin.parent.mkdir()
    second_bin.write_bytes(b"second")

    data_home = tmp_path / "xdg-data"
    assert (
        install_linux_file_manager_integration(
            first_bin, data_home=data_home, platform_name="linux"
        )
        == "installed"
    )

    # While first_bin exists, installing for second_bin is rejected
    with pytest.raises(IntegrationError, match="different executable"):
        install_linux_file_manager_integration(
            second_bin, data_home=data_home, platform_name="linux"
        )

    # Delete first_bin (simulating deleted or transient path): install now auto-heals
    first_bin.unlink()
    assert (
        install_linux_file_manager_integration(
            second_bin, data_home=data_home, platform_name="linux"
        )
        == "installed"
    )


def test_m89_macos_patch_plist(tmp_path: Path) -> None:
    """M89: macOS Info.plist patcher injects version, bundle ID, and minimum OS 12.0."""
    sample_plist = tmp_path / "Info.plist"
    initial_data = {
        "CFBundleName": "MutagenControl",
        "CFBundleShortVersionString": "0.0.0",
        "CFBundleExecutable": "MutagenControl",
    }
    with sample_plist.open("wb") as fp:
        plistlib.dump(initial_data, fp, fmt=plistlib.FMT_XML)

    patch_plist(sample_plist, "9.1.1")

    with sample_plist.open("rb") as fp:
        patched = plistlib.load(fp)

    assert patched["CFBundleShortVersionString"] == "9.1.1"
    assert patched["CFBundleVersion"] == "9.1.1"
    assert patched["CFBundleIdentifier"] == "io.mutagen.control"
    assert patched["LSMinimumSystemVersion"] == "12.0"
    assert "Copyright" in patched["NSHumanReadableCopyright"]


def test_m74_native_library_classification(tmp_path: Path) -> None:
    """M74: Native library auditor accurately classifies Qt6, Python, OpenSSL, SQLite."""
    qt_lib = tmp_path / "libQt6Core.so.6.8.3"
    qt_lib.write_bytes(b"\x7fELFfake Qt library")

    py_lib = tmp_path / "libpython3.12.so.1.0"
    py_lib.write_bytes(b"\x7fELFfake Python library")

    ssl_lib = tmp_path / "libcrypto.so.3"
    ssl_lib.write_bytes(b"\x7fELFfake OpenSSL library")

    sqlite_lib = tmp_path / "sqlite3.dll"
    sqlite_lib.write_bytes(b"MZfake SQLite dll")
    elf_program = tmp_path / "mutagen-helper"
    elf_program.write_bytes(b"\x7fELF executable")

    records = audit_directory(tmp_path)
    components = {r.component for r in records}
    assert "Qt6" in components
    assert "Python Runtime" in components
    assert "OpenSSL" in components
    assert "SQLite" in components
    assert any(Path(record.path) == elf_program for record in records)


def test_m76_m77_glibc_symbol_scanning(tmp_path: Path) -> None:
    """M76 & M77: ELF GLIBC scanner detects required minimum GLIBC versions."""
    fake_elf = tmp_path / "fake_binary.so"
    # Embed simulated GLIBC symbol references
    fake_elf.write_bytes(b"\x7fELF ... GLIBC_2.2.5 ... GLIBC_2.39 ... GLIBC_2.17 ...")

    max_glibc = scan_glibc_symbols(fake_elf)
    assert max_glibc == "GLIBC_2.39"


def test_extensionless_elf_executable_is_checked_for_glibc_requirements(tmp_path: Path) -> None:
    executable = tmp_path / "MutagenControl"
    executable.write_bytes(b"\x7fELF ... GLIBC_2.42 ...")

    (record,) = audit_directory(tmp_path)

    assert record.name == "MutagenControl"
    assert record.max_glibc_symbol == "GLIBC_2.42"


def test_glibc_audit_uses_the_ubuntu_24_04_compatibility_floor(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    executable = tmp_path / "MutagenControl"
    executable.write_bytes(b"\x7fELF ... GLIBC_2.39 ...")
    assert audit_native_libraries_main([str(tmp_path)]) == 0

    executable.write_bytes(b"\x7fELF ... GLIBC_2.40 ...")
    assert audit_native_libraries_main([str(tmp_path)]) == 1
    assert "maximum is GLIBC_2.39" in capsys.readouterr().out


def test_m73_gitattributes_line_ending_enforcement() -> None:
    """M73: Repository must enforce LF across shell, yaml, json, desktop, python."""
    gitattributes = Path(".gitattributes")
    assert gitattributes.is_file(), ".gitattributes must be present to guarantee EOL consistency"
    content = gitattributes.read_text(encoding="utf-8")
    assert "* text=auto eol=lf" in content
    assert "*.sh text eol=lf" in content
    assert "*.yml text eol=lf" in content
    assert "*.yaml text eol=lf" in content
    assert "*.bat text eol=crlf" in content
    assert "*.cmd text eol=crlf" in content


def test_packaging_scripts_and_workflows_consistency() -> None:
    """M59, M60, M61, M62, M63, M75, M76, M77: Verify workflow & packaging constraints."""
    build_packages_sh = Path("packaging/linux/build-packages.sh").read_text(encoding="utf-8")
    assert "libc6 (>= 2.39)" in build_packages_sh
    assert (
        "MUTAUI_VERSION:?MUTAUI_VERSION must be set from the project version}" in build_packages_sh
    )

    ci_yml = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "os: [windows-latest, ubuntu-24.04, macos-15, macos-15-intel]" in ci_yml
    # Must not contain hardcoded previous version in SBOM or artifact names
    assert "dist/MutagenControl-9.1.0" not in ci_yml
    assert "path: ${{ runner.temp }}/mutaui-appimage-sbom/squashfs-root" in ci_yml
    assert "patch_macos_plist.py" in ci_yml

    release_yml = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    assert "os: [windows-latest, ubuntu-24.04, macos-15, macos-15-intel]" in release_yml
    # Must not contain bare github.ref_name for Linux package version or SBOM
    assert "MUTAUI_VERSION: ${{ github.ref_name }}" not in release_yml
    assert "dist/MutagenControl-${{ github.ref_name }}-linux" not in release_yml
    assert "bash packaging/linux/build-packages.sh dist-platform/MutagenControl dist" in release_yml
    assert "mutaui-release-package-${{ matrix.os }}" in release_yml
    # Releases stay unsigned while retaining reproducible Windows packaging.
    assert "Sign inner Windows executables" not in release_yml
    assert "Sign Windows installer package" not in release_yml
    assert "codesign" not in release_yml
    assert "notarytool" not in release_yml
    assert release_yml.index("Build Windows installer") < release_yml.index(
        "Package Windows release files"
    )
    # Must pin Inno Setup
    assert "innosetup --version 6.3.3" in release_yml

    installer_script = Path("packaging/windows/MutagenControl.iss").read_text(encoding="utf-8")
    # x64-compatible mode includes Arm64 Windows 11 emulation and avoids deprecated x64.
    assert "ArchitecturesInstallIn64BitMode=x64compatible" in installer_script
    assert 'Description: "{cm:CreateDesktopIcon}"' in installer_script
    assert 'Description: "{cm:LaunchProgram,{#MyAppName}}"' in installer_script
    assert "Flags: postinstall nowait skipifsilent unchecked" in installer_script


def test_windows_send_to_entry_lets_inno_add_the_shortcut_extension() -> None:
    installer_script = Path("packaging/windows/MutagenControl.iss").read_text(encoding="utf-8")
    entry = next(
        line for line in installer_script.splitlines() if line.startswith('Name: "{usersendto}')
    )
    assert entry.startswith(r'Name: "{usersendto}\Mutagen Control";')
    assert 'Parameters: "--open-folder"; Tasks: explorersendto' in entry


def test_appimage_apprun_reexecs_in_extract_mode_by_default(tmp_path: Path) -> None:
    apprun_source = Path("packaging/linux/AppRun").read_text(encoding="utf-8")
    if os.name == "nt":
        # Windows can't execute POSIX shell; verify both AppRun routes statically.
        assert (
            'if [ "${APPIMAGE_EXTRACT_AND_RUN:-}" != 1 ] && [ -n "${APPIMAGE:-}" ]; then'
            in apprun_source
        )
        assert 'APPIMAGE_EXTRACT_AND_RUN=1 exec "$APPIMAGE" "$@"' in apprun_source
        assert 'exec "$HERE/usr/bin/mutagen-control/MutagenControl" "$@"' in apprun_source
        return

    appdir = tmp_path / "appdir"
    apprun = appdir / "AppRun"
    executable = appdir / "usr/bin/mutagen-control/MutagenControl"
    executable.parent.mkdir(parents=True)
    apprun.write_text(apprun_source, encoding="utf-8")
    apprun.chmod(0o755)
    executable.write_text(
        '#!/bin/sh\nprintf "extract=%s arg=%s\\n" "${APPIMAGE_EXTRACT_AND_RUN:-unset}" "$1"\n',
        encoding="utf-8",
    )
    executable.chmod(0o755)

    fake_appimage = tmp_path / "fake.AppImage"
    fake_appimage.write_text(
        "#!/bin/sh\n"
        '[ "${APPIMAGE_EXTRACT_AND_RUN:-}" = 1 ] || exit 42\n'
        'exec "$APPDIR/AppRun" "$@"\n',
        encoding="utf-8",
    )
    fake_appimage.chmod(0o755)
    env = os.environ.copy()
    env.update(APPIMAGE=str(fake_appimage), APPDIR=str(appdir))
    env.pop("APPIMAGE_EXTRACT_AND_RUN", None)

    result = subprocess.run(
        [str(apprun), "--self-test"], capture_output=True, text=True, env=env, check=True
    )

    assert result.stdout == "extract=1 arg=--self-test\n"


def test_installation_guides_match_distribution_constraints() -> None:
    """Keep package constraints documented without freezing release acceptance status."""
    install_doc = Path("docs/installation.md").read_text(encoding="utf-8")
    windows_doc = Path("docs/getting-started/windows.md").read_text(encoding="utf-8")
    macos_doc = Path("docs/getting-started/macos.md").read_text(encoding="utf-8")
    linux_doc = Path("docs/getting-started/linux.md").read_text(encoding="utf-8")
    compat_doc = Path("docs/reference/compatibility-matrix.md").read_text(encoding="utf-8")

    # Signing limits are independent of whether a particular hosted build passed.
    assert "unsigned" in windows_doc.lower()
    assert "unsigned and unnotarized" in macos_doc.lower()
    assert "unsigned" in install_doc.lower()
    assert re.search(r"\b(?:not|no|without)\b[^.]*\battestations?\b", install_doc.lower())

    # Match the enforced native-library baseline, independent of Markdown typography.
    glibc_floor = ".".join(str(part) for part in MAX_GLIBC_VERSION)
    for document in (install_doc, compat_doc, linux_doc):
        assert re.search(rf"\bglibc\s+(?:>=\s*)?{re.escape(glibc_floor)}\b", document, re.I)

    # Detailed extraction instructions belong in the linked Linux setup guide.
    assert "getting-started/linux.md" in install_doc
    assert "APPIMAGE_EXTRACT_AND_RUN=1" in linux_doc
    assert "TMPDIR" in linux_doc
    assert "mktemp -d" in linux_doc
