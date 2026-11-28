#!/usr/bin/env bash
# Install InkPDF as a per-user Linux desktop application with its icon.
set -euo pipefail

ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
APP_BIN="$ROOT/.venv/bin/inkpdf"
ICON_SVG="$ROOT/inkipdf/assets/icons/inkpdf.svg"
ICON_PNG="$ROOT/inkipdf/assets/icons/inkpdf.png"
ICON_ROOT="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor"
APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
BIN_DIR="$HOME/.local/bin"

if [[ ! -x "$APP_BIN" ]]; then
    echo "error: $APP_BIN is missing; run 'cd $ROOT && .venv/bin/pip install -e .' first" >&2
    exit 1
fi

if [[ -f "$ICON_SVG" ]] && command -v rsvg-convert >/dev/null 2>&1; then
    for size in 16 22 24 32 48 64 128 256 512; do
        install -d "$ICON_ROOT/${size}x${size}/apps"
        rsvg-convert -w "$size" -h "$size" "$ICON_SVG" \
            -o "$ICON_ROOT/${size}x${size}/apps/inkpdf.png"
    done
elif [[ -f "$ICON_PNG" ]]; then
    for size in 16 22 24 32 48 64 128 256 512; do
        install -d "$ICON_ROOT/${size}x${size}/apps"
        convert "$ICON_PNG" -resize "${size}x${size}" \
            "$ICON_ROOT/${size}x${size}/apps/inkpdf.png"
    done
else
    echo "error: no icon source found" >&2
    exit 1
fi

install -d "$ICON_ROOT/scalable/apps"
install -m 644 "$ICON_SVG" "$ICON_ROOT/scalable/apps/inkpdf.svg"

# Also register the scalable SVG in user-installed macOS-style dock themes (used by iNiR)
USER_ICONS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons"
for theme_dir in "$USER_ICONS_DIR"/MacTahoe "$USER_ICONS_DIR"/WhiteSur "$USER_ICONS_DIR"/hicolor; do
    [[ -d "$theme_dir/apps/scalable" ]] || continue
    install -m 644 "$ICON_SVG" "$theme_dir/apps/scalable/inkpdf.svg"
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -f -t "$theme_dir" >/dev/null 2>&1 || true
    fi
done

install -d "$APPS_DIR" "$BIN_DIR"
ln -sfn "$APP_BIN" "$BIN_DIR/inkpdf"

cat > "$APPS_DIR/inkpdf.desktop" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=InkPDF
GenericName=PDF Reader
Comment=Read, annotate, write on and edit PDFs
Exec="$APP_BIN" %F
TryExec=$APP_BIN
Path=$ROOT
Icon=inkpdf
Terminal=false
Categories=Office;Viewer;
MimeType=application/pdf;application/x-pdf;
Keywords=pdf;reader;annotate;handwriting;exam;study;
StartupNotify=true
StartupWMClass=inkpdf
Actions=NewWindow;

[Desktop Action NewWindow]
Name=New Window
Exec="$APP_BIN"
EOF
chmod 755 "$APPS_DIR/inkpdf.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPS_DIR" || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$ICON_ROOT" >/dev/null 2>&1 || true
fi

echo "Installed InkPDF:"
echo "  launcher: $APPS_DIR/inkpdf.desktop"
echo "  command:  $BIN_DIR/inkpdf -> $APP_BIN"
echo "  icon:     $ICON_ROOT/512x512/apps/inkpdf.png"
