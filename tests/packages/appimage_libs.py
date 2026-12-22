#!/usr/bin/env python3
"""
What an AppImage's folder needs from the player's system, held to AppImage's
excludelist (ADR-0066): the community's list of the libraries every desktop
has and an AppImage leaves to it. A library outside it that the AppImage does
not carry is one some player lacks.

    APPIMAGE --appimage-extract && python tests/packages/appimage_libs.py squashfs-root

`excludelist` beside this file is AppImageCommunity/pkg2appimage's, at commit
c6b215fdd8b3d4df8de5e78debbe34ebea454259. appimagelint, which made this kind of
check, has only a moving "continuous" build; this reads the same ELF headers
with readelf (binutils).
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# Known and accepted, each with why (ADR-0066): said at every run, not failed on
KNOWN = dict.fromkeys(("libwayland-cursor.so.0", "libwayland-egl.so.1"), "PyInstaller leaves every libwayland* to the system; a GTK or Qt desktop on " "Wayland has it, and without it Qt opens the window through XWayland")
NEEDED = re.compile(r"\(NEEDED\).*\[(.+)\]")


def excludelist():
    with open(os.path.join(HERE, "excludelist"), encoding="utf-8") as fh:
        return {name for line in fh if (name := line.split("#")[0].strip())}


def needs(root):
    """({library: [who needs it]}, the libraries the folder carries)."""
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
    return needed, carried


def missing(root):
    needed, carried = needs(root)
    if not needed:
        raise SystemExit(f"no program in {root}: nothing was checked")
    return {library: users for library, users in needed.items()
            if library not in carried and library not in excludelist()}


def main(argv):
    found = missing(argv[0])
    for library in sorted(found.keys() & KNOWN):
        print(f"KNOWN {library}: {KNOWN[library]}")
        del found[library]
    for library, users in sorted(found.items()):
        print(f"MISSING {library}: not in the AppImage nor in the excludelist; needed by "
              + ", ".join(sorted(users)[:6]))
    if not found:
        print("LIBRARIES ok: what it does not carry is in AppImage's excludelist")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
