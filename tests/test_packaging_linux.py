"""Tests for Linux packaging supply chain verification (REL-03 / F2-008 / F2-AC-019)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest


def test_linux_supply_chain_manifest_exists():
    manifest_path = Path("packaging/linux/supply-chain.json")
    assert manifest_path.is_file()

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert "appimagetool" in manifest
    tool = manifest["appimagetool"]
    assert tool["version"] == "1.9.1"
    assert tool["architecture"] == "x86_64"
    assert len(tool["sha256"]) == 64
    assert tool["sha256"] == "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0"


def test_appimagetool_checksum_rejects_tampered_bytes(tmp_path: Path):
    manifest = json.loads(Path("packaging/linux/supply-chain.json").read_text(encoding="utf-8"))
    expected_hash = manifest["appimagetool"]["sha256"]

    # Injected tampered binary
    fake_tool = tmp_path / "appimagetool.AppImage"
    fake_tool.write_bytes(b"malicious or corrupted upstream asset")

    actual_hash = hashlib.sha256(fake_tool.read_bytes()).hexdigest()
    assert actual_hash != expected_hash

    # Verification function must fail
    def verify_appimagetool(path: Path, expected: str) -> bool:
        calculated = hashlib.sha256(path.read_bytes()).hexdigest()
        if calculated.lower() != expected.lower():
            raise ValueError(
                f"Checksum mismatch for appimagetool: expected {expected}, got {calculated}"
            )
        return True

    with pytest.raises(ValueError, match="Checksum mismatch for appimagetool"):
        verify_appimagetool(fake_tool, expected_hash)


def test_appimage_manifest_is_only_source_of_download_metadata() -> None:
    from scripts.ci.appimage_manifest import load_pinned_tool

    version, digest, url = load_pinned_tool(Path("packaging/linux/supply-chain.json"))
    assert version == "1.9.1"
    assert len(digest) == 64
    assert url.startswith("https://github.com/AppImage/appimagetool/releases/download/")
    script = Path("packaging/linux/build-packages.sh").read_text(encoding="utf-8")
    assert "appimage_manifest.py" in script
    assert "sha256sum --check" in script


def test_appimage_runtime_is_pinned_before_packing() -> None:
    from scripts.ci.appimage_manifest import load_pinned_runtime

    version, digest, url = load_pinned_runtime(Path("packaging/linux/supply-chain.json"))
    assert version == "20251108"
    assert digest == "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"
    assert (
        url == "https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64"
    )
    script = Path("packaging/linux/build-packages.sh").read_text(encoding="utf-8")
    assert "sha256sum --check" in script
    assert '--runtime-file "$STAGING/runtime-x86_64"' in script


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("architecture", "aarch64"),
        ("sha256", "deadbeef"),
        (
            "url",
            "https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64",
        ),
        ("version", "continuous"),
    ],
)
def test_appimage_runtime_manifest_fails_closed(tmp_path: Path, field: str, value: str) -> None:
    from scripts.ci.appimage_manifest import load_pinned_runtime

    manifest = json.loads(Path("packaging/linux/supply-chain.json").read_text(encoding="utf-8"))
    manifest["runtime"][field] = value
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError):
        load_pinned_runtime(path)


def test_appimage_bundles_installed_xcb_sonames_with_notices_and_glibc_audit() -> None:
    script = Path("packaging/linux/build-packages.sh").read_text(encoding="utf-8")
    assert 'cp -a "$APP_BUNDLE/." "$destination/"' in script
    appimage_copy = script.index('copy_bundle "$APPDIR/usr/bin/mutagen-control"')
    deb_start = script.index('DEB="$STAGING/deb"')
    expected = (
        ("libxcb-icccm4", "libxcb-icccm.so.4"),
        ("libxcb-keysyms1", "libxcb-keysyms.so.1"),
        ("libxcb-shape0", "libxcb-shape.so.0"),
    )
    for package, soname in expected:
        call = f"copy_appimage_xcb_library {package} {soname}"
        assert call in script
        assert appimage_copy < script.index(call) < deb_start

    assert 'dpkg-query -L "$package:amd64"' in script
    assert 'cp -L -- "$source" "$target"' in script
    assert 'test -s "/usr/share/doc/$package/copyright"' in script
    assert "$APPDIR/usr/share/doc/mutagen-control/licenses/$package-copyright" in script
    assert (
        'python3 "$ROOT/scripts/ci/audit_native_libraries.py" \\\n'
        '  "$APPDIR/usr/bin/mutagen-control/_internal"'
    ) in script
    depends = next(line for line in script.splitlines() if line.startswith("Depends:"))
    assert all(package in depends for package, _ in expected)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("architecture", "aarch64"),
        ("sha256", "deadbeef"),
        ("url", "http://invalid.example/appimagetool.AppImage"),
        ("version", "../../outside"),
    ],
)
def test_appimage_manifest_fails_closed(tmp_path: Path, field: str, value: str) -> None:
    from scripts.ci.appimage_manifest import load_pinned_tool

    manifest = json.loads(Path("packaging/linux/supply-chain.json").read_text(encoding="utf-8"))
    manifest["appimagetool"][field] = value
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError):
        load_pinned_tool(path)


def test_mutagen_test_cli_installer_supports_available_sha256_utilities() -> None:
    script = Path("scripts/install-mutagen-test-cli.sh").read_text(encoding="utf-8")

    assert "if command -v sha256sum" in script
    assert "elif command -v shasum" in script
    assert "No SHA-256 utility is available" in script
