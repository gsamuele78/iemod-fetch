#!/usr/bin/env bash
# The Flatpak as a player runs it (ADR-0066): installed, started on a display
# with a session bus, xdg-desktop-portal and the document portal, and driven
# through a mock EET install with the game folders given in one of three ways.
#
#   tests/packages/flatpak.sh BUNDLE override|override-game|portal|portal-parent|browse OUT
#
# override       `flatpak override --filesystem=` of the folder holding both games;
# override-game  of each game folder alone, the command its first page gives;
# portal         each game folder through the document portal, as its Browse
#                button gives it (/run/user/UID/doc/ID/BG2EE);
# portal-parent  the folder that holds both games, through the portal: what is
#                beside a game is then writable too;
# browse         only that Browse opens the desktop's own dialog.
# Exit 0 when the install is done (or Browse opened it), 1 when it is not.
# Needs what appimage.sh needs, and flatpak with the flathub remote (--user),
# xdg-desktop-portal, xdg-desktop-portal-gtk, a /run/user/UID of this user's.
set -euo pipefail
bundle="$(realpath "$1")"; case="$2"; out="$(realpath -m "$3")"
here="$(cd "$(dirname "$0")" && pwd)"
python="${PYTHON:-python}"; system="${SYSTEM_PYTHON:-/usr/bin/python3}"
# The bundle's own app ID, never this checkout's: a release's may be older
# (iemod_fetch up to 4.2.0; ADR-0064)
installed() {
  flatpak list --user --app --columns=application | grep -E '^io\.github\.gsamuele78\.iemod[-_]fetch$' || true
}
app=""
mkdir -p "$out"
world="$(mktemp -d -p "$HOME" iemod-world.XXXX)/world"        # not /tmp: the sandbox has its own
XDG_RUNTIME_DIR="/run/user/$(id -u)"; export XDG_RUNTIME_DIR
pids=()
cleanup() {
  [ -z "$app" ] || flatpak override --user --reset "$app" || true
  fusermount3 -uz "$XDG_RUNTIME_DIR/doc" 2> /dev/null || true
  for pid in "${pids[@]}"; do kill "$pid" 2> /dev/null || true; done
}
trap cleanup EXIT

# this bundle, never one left installed by an earlier run
for earlier in $(installed); do flatpak uninstall --user --noninteractive -y "$earlier" > /dev/null; done
flatpak install --user --noninteractive -y --bundle "$bundle" > /dev/null
app="$(installed)"
[ -n "$app" ] || { echo "::error::no iemod-fetch after installing $bundle"; exit 1; }
echo "APP $app"
"$python" "$here/world.py" make "$world"
"$python" "$here/world.py" serve "$world" > /dev/null 2>&1 & pids+=($!)
# the project where the Flatpak keeps it with no --project, and its cache
mine="$HOME/.var/app/$app"
rm -rf "$mine/data/project" "$mine/data/backups" "$mine/cache/iemod-fetch"
mkdir -p "$mine/data" "$mine/cache"
mv "$world/project" "$mine/data/project"; ln -s "$mine/data/project" "$world/project"
mv "$world/cache/iemod-fetch" "$mine/cache/iemod-fetch"

Xvfb :88 -screen 0 1280x900x24 -nolisten tcp > /dev/null 2>&1 & pids+=($!)
export DISPLAY=:88 SHOOT="import -window root"
unset WAYLAND_DISPLAY
sleep 2

cat > "$out/session.sh" << 'RUN'
set -eu
dbus-update-activation-environment DISPLAY XDG_RUNTIME_DIR XDG_CURRENT_DESKTOP
games="$WORLD/games"; more=""
# what the file dialog's portal grants for a folder the player chose
give() { flatpak document-export --app="$APP" -r -w -g "$1" | tail -1; }
case "$CASE" in
  override) flatpak override --user --filesystem="$games" "$APP"
            bgee="$games/BGEE"; bg2ee="$games/BG2EE" ;;
  override-game) flatpak override --user --filesystem="$games/BGEE" \
              --filesystem="$games/BG2EE" "$APP"
            bgee="$games/BGEE"; bg2ee="$games/BG2EE" ;;
  portal)   bgee="$(give "$games/BGEE")"
            bg2ee="$(give "$games/BG2EE")" ;;
  portal-parent) seen="$(give "$games")"
            bgee="$seen/BGEE"; bg2ee="$seen/BG2EE" ;;
  browse)   flatpak override --user --filesystem="$games" "$APP"
            bgee="$games/BGEE"; bg2ee="$games/BG2EE"; more="--browse" ;;
esac
sed -i "s#^bgee_dir = .*#bgee_dir = $bgee#; s#^bg2ee_dir = .*#bg2ee_dir = $bg2ee#" \
  "$WORLD/project/iemod-fetch.ini"
echo "PORTAL $(dpkg-query -W -f '${Package} ${Version} ' flatpak xdg-desktop-portal 2> /dev/null || true)"
echo "FOLDER $bg2ee"
# the known limit (xdg-desktop-portal #1812), and what a backup needs
flatpak run --command=python3 "$APP" -c '
import os, sys
os.chdir(sys.argv[1])
try: print("GETCWD", os.getcwd())
except OSError as e: print("GETCWD", e)
beside = os.path.join(os.path.dirname(sys.argv[1]), "beside")
try: os.mkdir(beside); os.rmdir(beside); print("BESIDE writable")
except OSError as e: print("BESIDE", e)' "$bg2ee" 2>&1 || true
exec "$SYSTEM" "$HERE/drive.py" "$WORLD" $more --shots "$OUT" -- \
  flatpak run --env=QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 "$APP"
RUN
code=0
WORLD="$world" CASE="$case" APP="$app" HERE="$here" SYSTEM="$system" OUT="$out" \
  XDG_CURRENT_DESKTOP=GNOME timeout 700 dbus-run-session -- bash "$out/session.sh" 2>&1 \
  | grep --line-buffered -v '^dbus-daemon\|qt.accessibility.atspi' | tee "$out/driven.txt" || code=1
[ "$case" = browse ] && exit "$code"
"$python" "$here/world.py" verify "$world" | tee "$out/verified.txt" || code=1
exit "$code"
