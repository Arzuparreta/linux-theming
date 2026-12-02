#!/usr/bin/env bash
# Development build only. Never installs dependencies or touches desktop config.
set -euo pipefail
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-$repo/.venv/bin/python}"
appimage_tool="${APPIMAGETOOL:-}"
appimage_runtime="${APPIMAGE_RUNTIME:-}"
if [[ ! -x "$python_bin" ]]; then
    echo 'Create .venv and explicitly install requirements-build.txt first.' >&2
    exit 1
fi
if [[ ! -x "$appimage_tool" ]]; then
    echo 'Set APPIMAGETOOL to a verified appimagetool executable.' >&2
    exit 1
fi
if [[ ! -f "$appimage_runtime" ]]; then
    echo 'Set APPIMAGE_RUNTIME to a verified type2-runtime file.' >&2
    exit 1
fi
cd "$repo"
"$python_bin" scripts/build-qt-resources.py --output build/qt-resources
"$python_bin" -m PyInstaller --noconfirm --clean packaging/linux-theming.spec
if command -v strip >/dev/null 2>&1; then
    shopt -s nullglob
    py_libs=(dist/linux-theming/_internal/libpython*.so*)
    shopt -u nullglob
    if (( ${#py_libs[@]} )); then
        strip --strip-unneeded "${py_libs[@]}" || true
    fi
fi
"$python_bin" packaging/prepare-shiboken-files.py \
    "$repo/dist/linux-theming/_internal/shiboken6/files.dir"
appdir="$repo/build/LinuxTheming.AppDir"
# Only remove our generated directory, never a caller-supplied path.
rm -rf -- "$appdir"
mkdir -p "$appdir/usr"
cp -a dist/linux-theming "$appdir/usr/app"
install -m 644 packaging/linux-theming.desktop "$appdir/linux-theming.desktop"
# File managers and AppImage tools read .DirIcon, which the AppImage format
# expects to be a PNG. Ship it as a regular file, plus hicolor theme icons.
install -m 644 assets/icon.png "$appdir/linux-theming.png"
install -m 644 assets/icon.png "$appdir/.DirIcon"
install -D -m 644 assets/icon.png "$appdir/usr/share/icons/hicolor/256x256/apps/linux-theming.png"
install -D -m 644 linux_theming/ui/icon.svg "$appdir/usr/share/icons/hicolor/scalable/apps/linux-theming.svg"
cc_bin="${CC:-cc}"
if command -v "$cc_bin" >/dev/null 2>&1; then
    "$cc_bin" -O2 -Wall -Wextra -s -o "$appdir/AppRun" packaging/apprun.c
else
    cat > "$appdir/AppRun" <<'EOF'
#!/bin/sh
appdir=${0%/*}
case "$appdir" in
    /*) ;;
    *) appdir=$(CDPATH= cd -- "$appdir" && pwd) ;;
esac
# Keep the user's PATH and XDG roots: discovery must inspect the host, not the bundle.
# Qt is private to the frozen process; do not inherit another app's Qt plugins.
unset QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH QML2_IMPORT_PATH QML_IMPORT_PATH
export QT_QUICK_CONTROLS_STYLE=Basic
exec "$appdir/usr/app/linux-theming" "$@"
EOF
fi
chmod +x "$appdir/AppRun"
export ARCH="${ARCH:-$(uname -m)}"
export APPIMAGE_EXTRACT_AND_RUN=1
# Publish by rename so an already-running AppImage keeps its original inode.
artifact="$repo/dist/LinuxTheming-$ARCH.AppImage"
partial="$repo/dist/.LinuxTheming-$ARCH-$$.AppImage"
trap 'rm -f -- "$partial"' EXIT
# Keep startup-hot libraries, image plugins, Python, and pre-compiled .qmlc
# uncompressed with 16 KiB blocks for fast FUSE paging, while compressing large cold assets.
"$appimage_tool" --runtime-file "$appimage_runtime" \
    --mksquashfs-opt -b --mksquashfs-opt 16384 \
    --mksquashfs-opt -noI \
    --mksquashfs-opt -action \
    --mksquashfs-opt 'uncompressed@!name(libicudata*)&&!name(QtOpenGL*)&&!name(QtQuick.abi3*)&&!name(QtQuickControls2.abi3*)&&!name(*QuickDialogs2*)&&!subpathname(/usr/app/_internal/PIL/*)&&!subpathname(/usr/app/_internal/pillow.libs/*)&&!subpathname(/usr/app/_internal/PySide6/Qt/qml/QtQuick/Dialogs/*)&&!name(ui.rcc)&&!subpathname(/usr/app/_internal/licenses/*)' \
    "$appdir" "$partial"
mv -f -- "$partial" "$artifact"
