#!/usr/bin/env python3
"""
What an AppImage's folder needs from the player's system, held to AppImage's
excludelist (ADR-0060, amendment): the community's list of the libraries every desktop
has and an AppImage leaves to it. A library outside it that the AppImage does
not carry is one some player lacks; one on it that the AppImage carries may not
match the player's graphics driver or X server.

    APPIMAGE --appimage-extract && python packaging/appimage_libs.py squashfs-root

`appimage/excludelist` is AppImageCommunity/pkg2appimage's, at commit
c6b215fdd8b3d4df8de5e78debbe34ebea454259. appimagelint, which made this kind of
check, has only a moving "continuous" build; this reads the same ELF headers
with readelf (binutils).
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NEEDED = re.compile(r"\(NEEDED\).*\[(.+)\]")
# On the excludelist and carried all the same, as the zip always did: libraries of
# their own, not halves of a driver, that PyInstaller takes from the build system.
# The window opened with them on every system of #145's matrix (that change is not
# merged yet), without a graphics card: ADR-0060's known risk. Anything else on the
# list stops the build: the GL driver, libgbm and libdrm (Mesa), libxcb, glibc,
# libwayland-client.
CARRIED = {"libX11.so.6", "libX11-xcb.so.1", "libfontconfig.so.1", "libfreetype.so.6",
           "libharfbuzz.so.0", "libfribidi.so.0", "libexpat.so.1", "libz.so.1",
           "libuuid.so.1", "libcom_err.so.2", "libgpg-error.so.0",
           "libgcc_s.so.1", "libstdc++.so.6"}


def excludelist():
    with open(os.path.join(HERE, "appimage", "excludelist"), encoding="utf-8") as fh:
        return {name for line in fh if (name := line.split("#")[0].strip())}


def needs(root):
    """({library: [who needs it]}, the libraries the folder carries). Carried is
    by file name, anywhere in it: the bootloader puts the bundle's folder on the
    loader's path and Qt's own libraries find each other by RPATH, so where one
    lies is not checked here - opening the window is (#145)."""
    carried, needed = set(), {}
    for where, _folders, files in os.walk(root):
        for name in files:
            path = os.path.join(where, name)
            carried.add(name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            with open(path, "rb") as fh:
                if fh.read(4) != b"\x7fELF":
                    continue
            said = subprocess.run(["readelf", "-d", path], capture_output=True, text=True,
                                  check=True).stdout
            for library in NEEDED.findall(said):
                needed.setdefault(library, []).append(os.path.relpath(path, root))
    if not needed:
        raise SystemExit(f"no program in {root}: nothing was checked")
    return needed, carried


def missing(needed, carried, system):
    return {library: users for library, users in needed.items()
            if library not in carried and library not in system}


def unwelcome(carried, system):
    """What it carries and should leave to the system."""
    return sorted((carried & system) - CARRIED)


def check(root):
    """Stop the build when a player's system may lack a library it needs, or
    would get one that must be its own."""
    needed, carried = needs(root)
    system = excludelist()
    found = missing(needed, carried, system)
    if found:
        raise SystemExit("build aborted: not in the AppImage, nor in AppImage's excludelist: "
                         + "; ".join(f"{library} (needed by {', '.join(sorted(users)[:3])})"
                                     for library, users in sorted(found.items())))
    if own := unwelcome(carried, system):
        raise SystemExit("build aborted: AppImage's excludelist leaves these to the system: "
                         + ", ".join(own))


def main(argv):
    check(argv[0])
    sys.stdout.write("libraries ok: what it does not carry is in AppImage's excludelist, and it carries none that must be the system's\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
