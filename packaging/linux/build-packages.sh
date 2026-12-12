#!/usr/bin/env bash
set -euo pipefail

APP_BUNDLE="${1:-dist-platform/MutagenControl}"
OUTPUT_DIR="${2:-dist}"
VERSION="${MUTAUI_VERSION:?MUTAUI_VERSION must be set from the project version}"
VERSION="${VERSION#v}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
APP_BUNDLE="$(cd "$ROOT/$APP_BUNDLE" && pwd)"
OUTPUT_DIR="$ROOT/$OUTPUT_DIR"
ASSETS="$ROOT/packaging/linux"
copy_legal_notices() {
  local destination="$1"
  mkdir -p "$destination/licenses"
  cp "$ROOT/LICENSE" "$ROOT/NOTICE.md" "$destination/"
  cp "$ROOT"/licenses/LGPL-*.txt "$destination/licenses/"
  test -s "$destination/LICENSE"
  test -s "$destination/NOTICE.md"
  test -s "$destination/licenses/LGPL-3.0.txt"
  test -s "$destination/licenses/LGPL-2.1.txt"
}
copy_bundle() {
  local destination="$1"
  cp -a "$APP_BUNDLE/." "$destination/"
  # Fontconfig must match the runtime distribution's font configuration.
  rm -f -- "$destination/_internal"/libfontconfig.so*
}
copy_appimage_xcb_library() {
  local package="$1"
  local soname="$2"
  local target="$APPDIR/usr/bin/mutagen-control/_internal/$soname"
  local source
  source="$(dpkg-query -L "$package:amd64" | awk -F / -v soname="$soname" '$NF == soname { print }')"
  if [[ ! -f "$source" || -L "$target" || ( -e "$target" && ! -f "$target" ) ]]; then
    echo "Expected an installed $soname from $package and a regular AppImage destination." >&2
    return 1
  fi
  cp -L -- "$source" "$target"
  test -s "/usr/share/doc/$package/copyright"
  cp -L -- "/usr/share/doc/$package/copyright" \
    "$APPDIR/usr/share/doc/mutagen-control/licenses/$package-copyright"
}
STAGING="$(mktemp -d)"
trap 'rm -rf "$STAGING"' EXIT

test -x "$APP_BUNDLE/MutagenControl"
mkdir -p "$OUTPUT_DIR"

APPDIR="$STAGING/MutagenControl.AppDir"
mkdir -p "$APPDIR/usr/bin/mutagen-control" "$APPDIR/usr/share/icons/hicolor/scalable/apps"
copy_legal_notices "$APPDIR/usr/share/doc/mutagen-control"
copy_bundle "$APPDIR/usr/bin/mutagen-control"
copy_appimage_xcb_library libxcb-icccm4 libxcb-icccm.so.4
copy_appimage_xcb_library libxcb-keysyms1 libxcb-keysyms.so.1
copy_appimage_xcb_library libxcb-shape0 libxcb-shape.so.0
python3 "$ROOT/scripts/ci/audit_native_libraries.py" \
  "$APPDIR/usr/bin/mutagen-control/_internal"
cp "$ASSETS/AppRun" "$APPDIR/AppRun"
cp "$ASSETS/mutagen-control-appimage.desktop" "$APPDIR/mutagen-control.desktop"
cp "$ASSETS/mutagen-control.svg" "$APPDIR/mutagen-control.svg"
cp "$ASSETS/mutagen-control.svg" "$APPDIR/.DirIcon"
chmod 755 "$APPDIR/AppRun"

DEB="$STAGING/deb"
mkdir -p "$DEB/DEBIAN" "$DEB/opt/mutagen-control" "$DEB/usr/bin" \
  "$DEB/usr/share/applications" "$DEB/usr/share/icons/hicolor/scalable/apps"
copy_legal_notices "$DEB/usr/share/doc/mutagen-control"
copy_bundle "$DEB/opt/mutagen-control"
cp "$ASSETS/mutagen-control.desktop" "$DEB/usr/share/applications/mutagen-control.desktop"
cp "$ASSETS/mutagen-control.svg" "$DEB/usr/share/icons/hicolor/scalable/apps/mutagen-control.svg"
cat > "$DEB/usr/bin/mutagen-control" <<'LAUNCHER'
#!/bin/sh
exec /opt/mutagen-control/MutagenControl "$@"
LAUNCHER
chmod 755 "$DEB/usr/bin/mutagen-control"
cat > "$DEB/DEBIAN/control" <<CONTROL
Package: mutagen-control
Version: $VERSION
Section: utils
Priority: optional
Architecture: amd64
Maintainer: Mutagen Control contributors
Depends: libc6 (>= 2.39), libstdc++6, libx11-6, libxcb1, libxkbcommon0, libxkbcommon-x11-0, libxcb-cursor0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-randr0, libxcb-render0, libxcb-shape0, libxcb-xfixes0, libxcb-xinerama0, libegl1, libgl1, libdbus-1-3, libfontconfig1
Description: Desktop control center for the Mutagen CLI
 A PySide6 desktop application for inspecting and managing local Mutagen sessions.
CONTROL
dpkg-deb --root-owner-group --build "$DEB" "$OUTPUT_DIR/MutagenControl-$VERSION-linux-amd64.deb"

# Validate the pinned repository manifest before executing any third-party binary.
APPIMAGETOOL_METADATA="$(python3 "$ROOT/scripts/ci/appimage_manifest.py" "$ASSETS/supply-chain.json")"
read -r APPIMAGETOOL_VERSION APPIMAGETOOL_SHA256 APPIMAGETOOL_URL <<< "$APPIMAGETOOL_METADATA"
RUNTIME_METADATA="$(python3 "$ROOT/scripts/ci/appimage_manifest.py" "$ASSETS/supply-chain.json" --runtime)"
read -r RUNTIME_VERSION RUNTIME_SHA256 RUNTIME_URL <<< "$RUNTIME_METADATA"

curl --fail --location --retry 3 --connect-timeout 15 --max-time 120 \
  --output "$STAGING/appimagetool.AppImage" \
  "$APPIMAGETOOL_URL"
curl --fail --location --retry 3 --connect-timeout 15 --max-time 120 \
  --output "$STAGING/runtime-x86_64" \
  "$RUNTIME_URL"
printf '%s  %s\n' "$APPIMAGETOOL_SHA256" "$STAGING/appimagetool.AppImage" \
  "$RUNTIME_SHA256" "$STAGING/runtime-x86_64" | sha256sum --check
chmod 755 "$STAGING/appimagetool.AppImage"
TMPDIR="$STAGING" ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$STAGING/appimagetool.AppImage" \
  --runtime-file "$STAGING/runtime-x86_64" \
  "$APPDIR" "$OUTPUT_DIR/MutagenControl-$VERSION-linux-x86_64.AppImage"
chmod 755 "$OUTPUT_DIR/MutagenControl-$VERSION-linux-x86_64.AppImage"
