#!/bin/sh
# Inside a distribution's container, as root: only what every AppImage leaves to
# the system (its excludelist: GL driver, X11/xcb, fontconfig, freetype), the CA
# certificates an installed desktop has, and with "fuse" what mounts an AppImage.
# And libwayland-cursor and -egl, which PyInstaller does not bundle and a Wayland
# desktop's own GTK or Qt brings (appimage_libs.py's KNOWN).
# Nothing of Qt's: a library Qt needs and the AppImage lacks must fail the test.
#
#   player_system.sh UID [fuse]
set -eu
uid="$1"; shift
. /etc/os-release
fuse="${1:-}"
case " $ID ${ID_LIKE:-} " in
  *" debian "*|*" ubuntu "*)
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -q > /dev/null
    # shellcheck disable=SC2086
    apt-get install -y -q --no-install-recommends ca-certificates libgl1 libegl1 \
      libx11-6 libx11-xcb1 libxcb1 libfontconfig1 libfreetype6 libwayland-client0 \
      libwayland-cursor0 libwayland-egl1 ${fuse:+fuse3} > /dev/null ;;
  *" fedora "*)
    # shellcheck disable=SC2086
    dnf -q install -y ca-certificates libglvnd-glx libglvnd-egl libX11 libX11-xcb libxcb \
      fontconfig freetype libwayland-client libwayland-cursor libwayland-egl \
      ${fuse:+fuse3} > /dev/null ;;
  *" arch "*)
    { pacman-key --init && pacman-key --populate archlinux; } > /dev/null 2>&1
    # shellcheck disable=SC2086
    pacman -Syu --noconfirm --needed ca-certificates libglvnd libx11 libxcb fontconfig \
      freetype2 wayland ${fuse:+fuse3} > /dev/null ;;
  *suse*)
    # shellcheck disable=SC2086
    zypper -q --non-interactive install --no-recommends ca-certificates-mozilla \
      Mesa-libGL1 Mesa-libEGL1 libX11-6 libX11-xcb1 libxcb1 fontconfig libfreetype6 \
      libwayland-client0 libwayland-cursor0 libwayland-egl1 ${fuse:+fuse3} > /dev/null ;;
  *) echo "no package list for $ID" >&2; exit 1 ;;
esac
# fusermount3 wants the user it runs for to have a name
getent passwd "$uid" > /dev/null || echo "player:x:$uid:$uid::/tmp:/bin/sh" >> /etc/passwd
echo "SYSTEM $ID ${VERSION_ID:-rolling}${fuse:+ with FUSE}"
