#!/bin/sh
# Installs what build.sh built, for this user only. `install.sh --remove` takes it away and
# leaves the history.
set -eu
cd "$(dirname "$0")"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
lib="$HOME/.local/lib/satchel"; bin="$HOME/.local/bin/satchel"
unit="$HOME/.config/systemd/user/satchel.service"
entry="$data/applications/satchel.desktop"; icon="$data/icons/hicolor/scalable/apps/satchel.svg"
if [ "${1:-}" = --remove ]; then
    systemctl --user disable --now satchel 2>/dev/null || true
    rm -f "$bin" "$unit" "$entry" "$icon" "$lib/satchel-window" "$lib/satchel.py" "$lib"/fonts/Inter*.ttf "$lib/fonts/LICENSE.txt"
    rmdir "$lib/fonts" "$lib" 2>/dev/null || true
    systemctl --user daemon-reload
    echo "Satchel is removed. Your history is still in $data/satchel"; exit 0
fi
[ ! -e "$bin" ] || [ -L "$bin" ] || { echo "$bin exists and isn't ours" >&2; exit 1; }
mkdir -p "$lib/fonts" "$HOME/.local/bin" "$(dirname "$unit")" "$(dirname "$entry")" "$(dirname "$icon")"
mkdir -p -m 700 "$data/satchel"
# Renamed into place, so a running copy isn't disturbed.
put() { install -m 755 "$1" "$lib/$2.new" && mv -f "$lib/$2.new" "$lib/$2"; }
put build/satchel-window satchel-window
put recorder/satchel.py satchel.py
install -m 644 build/fonts/* "$lib/fonts/"
install -m 644 packaging/satchel.svg "$icon"
install -m 644 recorder/satchel.service "$unit"
ln -sfn "$lib/satchel.py" "$bin"
cat > "$entry" <<END
[Desktop Entry]
Type=Application
Name=Satchel
GenericName=Clipboard History
Comment=What you copied on your iPhone, MacBook and this laptop
Exec=$lib/satchel-window
Icon=satchel
Terminal=false
Categories=Utility;
Keywords=clipboard;copy;paste;history;clip;
StartupWMClass=satchel
END
update-desktop-database "$(dirname "$entry")" 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable satchel >/dev/null 2>&1
systemctl --user restart satchel
echo "Satchel is installed. Find it in your launcher, or run: satchel"
