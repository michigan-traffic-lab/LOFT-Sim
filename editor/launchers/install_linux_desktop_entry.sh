#!/bin/sh
# Install the Linux desktop entry for LOFT-Edit.
#
# The .desktop spec requires Exec and Icon to be absolute paths, and a checkout
# has no fixed location, so launchers/loft-edit.desktop ships as a template and
# this script materialises it for wherever the repository actually lives.
#
# Usage:
#   launchers/install_linux_desktop_entry.sh             install for the current user
#   launchers/install_linux_desktop_entry.sh --uninstall remove it again
#
# Nothing outside ~/.local/share/applications is touched, and no elevated
# permissions are needed or requested.
#
# This file is plain ASCII with no byte-order mark: a UTF-8 BOM ahead of the
# shebang makes the kernel see "\xef\xbb\xbf#!/bin/sh" and refuse to run it.

set -eu

REPO_ROOT=$(cd "$(dirname "$0")/.." && pwd)
LAUNCHERS="$REPO_ROOT/launchers"
TEMPLATE="$LAUNCHERS/loft-edit.desktop"
TARGET_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
TARGET="$TARGET_DIR/loft-edit.desktop"

if [ "${1:-}" = "--uninstall" ]; then
    if [ -f "$TARGET" ]; then
        rm -f "$TARGET"
        echo "Removed $TARGET"
    else
        echo "Nothing to remove: $TARGET does not exist"
    fi
    command -v update-desktop-database >/dev/null 2>&1 &&
        update-desktop-database "$TARGET_DIR" 2>/dev/null || true
    exit 0
fi

[ -f "$TEMPLATE" ] || {
    echo "Template not found: $TEMPLATE" >&2
    exit 1
}

LAUNCHER="$LAUNCHERS/loft-edit.sh"
[ -x "$LAUNCHER" ] || {
    echo "Launcher is not executable: $LAUNCHER" >&2
    echo "Run: chmod +x '$LAUNCHER'" >&2
    exit 1
}

ICON="$LAUNCHERS/LOFT-Edit.app/Contents/Resources/ControlPanelIcon.png"

mkdir -p "$TARGET_DIR"

# Rewrite the three location-dependent keys and drop the template's explanatory
# comment block, which only makes sense in the checkout copy.
awk -v launcher="$LAUNCHER" -v icon="$ICON" -v root="$REPO_ROOT" '
    /^# / { next }
    /^Exec=/ { print "Exec=" launcher; next }
    /^Icon=/ { print "Icon=" icon; next }
    /^Path=/ { print "Path=" root; next }
    { print }
' "$TEMPLATE" > "$TARGET"

chmod 644 "$TARGET"
echo "Installed $TARGET"
echo "  Exec=$LAUNCHER"

if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$TARGET" && echo "  desktop-file-validate: OK"
fi
command -v update-desktop-database >/dev/null 2>&1 &&
    update-desktop-database "$TARGET_DIR" 2>/dev/null || true
