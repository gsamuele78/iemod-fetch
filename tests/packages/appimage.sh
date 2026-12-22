#!/usr/bin/env bash
# The AppImage as a player on another distribution runs it (ADR-0066): started
# in IMAGE's container, which has only what an AppImage leaves to the system,
# on a real display of this machine's - X11 (Xvfb) or Wayland (weston) - and
# driven from here, outside the container, to the end of a mock EET install.
#
#   tests/packages/appimage.sh APPIMAGE IMAGE x11|wayland mount|extract OUT
#
# mount: with FUSE, as a double click does. extract: no FUSE in the container,
# --appimage-extract-and-run, the documented way without it.
# Needs: docker, dbus, at-spi2-core, python3-gi, gir1.2-atspi-2.0, python3-xlib, xvfb,
# imagemagick or weston; PYTHON with pytest, for the fixtures (world.py);
# PLAYER_DOCKER_FLAGS: more `docker run` options (a proxy, its CA).
# SYSTEM_PYTHON, the one python3-gi is for (default /usr/bin/python3).
set -euo pipefail
appimage="$(realpath "$1")"; image="$2"; display="$3"; mode="$4"; out="$(realpath -m "$5")"
here="$(cd "$(dirname "$0")" && pwd)"
python="${PYTHON:-python}"
mkdir -p "$out"
world="$(mktemp -d)/world"
session="$(mktemp -d)"; chmod 700 "$session"
pids=()
cleanup() {
  docker rm -f "player-$$" > /dev/null 2>&1 || true
  docker rmi -f "player-system-$$" > /dev/null 2>&1 || true
  for pid in "${pids[@]}"; do kill "$pid" 2> /dev/null || true; done
}
trap cleanup EXIT

pulled=""
docker image inspect "$image" > /dev/null 2>&1 && pulled="$image"      # there already
for candidate in "$image" "public.ecr.aws/docker/library/$image"; do
  [ -n "$pulled" ] && break
  if docker pull -q "$candidate" > /dev/null; then pulled="$candidate"; fi
done
test -n "$pulled" || { echo "::error::no registry gave $image"; exit 1; }
fuse=""; flags=(); [ "$mode" = mount ] && fuse=fuse
docker run --name "player-$$" -v "$here/player_system.sh:/player_system.sh:ro" "$pulled" \
  sh /player_system.sh "$(id -u)" $fuse
docker commit "player-$$" "player-system-$$" > /dev/null
docker rm "player-$$" > /dev/null
# until the bundle finds each distribution's CA certificates by itself (ADR-0066):
# WORKAROUND_TLS=1 tells it where they are, as a player can
if [ -n "${WORKAROUND_TLS:-}" ]; then
  ca="$(docker run --rm "player-system-$$" sh -c 'for f in /etc/ssl/certs/ca-certificates.crt \
    /etc/ssl/ca-bundle.pem /etc/pki/tls/certs/ca-bundle.crt; do
      if [ -s "$f" ]; then echo "$f"; break; fi; done')"
  echo "WORKAROUND SSL_CERT_FILE=$ca"
  flags+=(-e "SSL_CERT_FILE=$ca")
fi

"$python" "$here/world.py" make "$world"
"$python" "$here/world.py" serve "$world" > /dev/null 2>&1 & pids+=($!)

export XDG_RUNTIME_DIR="$session"
if [ "$display" = x11 ]; then
  Xvfb :87 -screen 0 1280x900x24 -nolisten tcp > "$out/display.log" 2>&1 & pids+=($!)
  export DISPLAY=:87 SHOOT="import -window root"
  unset WAYLAND_DISPLAY
  flags+=(-e DISPLAY=:87 -v /tmp/.X11-unix:/tmp/.X11-unix)
else
  weston --backend=headless --socket=wayland-iemod --width=1280 --height=900 \
    --idle-time=0 > "$out/display.log" 2>&1 & pids+=($!)
  unset DISPLAY
  flags+=(-e WAYLAND_DISPLAY=wayland-iemod)
fi
# docker's AppArmor profile keeps a container off this machine's D-Bus, which is
# how the window is read; and /dev/fuse is docker's to give
flags+=(--security-opt apparmor=unconfined)
[ "$mode" = mount ] && flags+=(--device /dev/fuse --cap-add SYS_ADMIN)
[ "$mode" = extract ] && flags+=(-e APPIMAGE_EXTRACT_AND_RUN=1)
sleep 2

mkdir -p "$session/bus"
cat > "$session/run.sh" << RUN
#!/bin/sh
exec ${SYSTEM_PYTHON:-/usr/bin/python3} "$here/drive.py" "$world" --shots "$out" -- \
  docker run --rm --init --name "player-$$" --network host --ipc host --user "$(id -u):$(id -g)" \
    -e DBUS_SESSION_BUS_ADDRESS="\$DBUS_SESSION_BUS_ADDRESS" -e XDG_RUNTIME_DIR="$session" \
    -e QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 -e HOME="$world/home" -e XDG_CACHE_HOME="$world/cache" \
    ${flags[*]} ${PLAYER_DOCKER_FLAGS:-} -v "$session:$session" -v "$world:$world" -v "$appimage:/iemod-fetch-gui.AppImage:ro" \
    -w "$world" "player-system-$$" /iemod-fetch-gui.AppImage --project "$world/project"
RUN
# both buses' sockets in the folder the container sees
sed "s#<listen>.*</listen>#<listen>unix:dir=$session/bus</listen>#" \
  /usr/share/dbus-1/session.conf > "$session/session.conf"
timeout 600 dbus-run-session --config-file="$session/session.conf" -- sh "$session/run.sh" 2>&1 \
  | grep --line-buffered -v '^dbus-daemon\|qt.accessibility.atspi' | tee "$out/driven.txt"
"$python" "$here/world.py" verify "$world" | tee "$out/verified.txt"
