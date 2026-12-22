"""
The mods folder lower-cased, for Linux (ADR-0022, amendment of 2026-12-22).

mod_installer hands WeiDU lower-cased paths (`eet/eet.tp2`), so on a
case-sensitive file system a mod extracted as `EET/EET.TP2` is "not found"
partway through the install. GUIDE 10.1 gave the player a `find ... mv`
command; this does the same, on the player's word (the install page asks):

- every name below the mods folder, at any depth, is lower-cased, the
  deepest first, so a parent's rename never moves a path still to do;
- the mods folder's own hidden entries (`.staging`, `.backup`, the state
  file) are this program's and are left as they are;
- links are renamed as entries and never followed;
- two names that would become one (`EET.tp2` beside `eet.tp2`) stop it
  before anything is renamed, and both are named: which one WeiDU should see
  is not this program's to choose;
- it can run again: an all-lower-case folder is left untouched.
"""
import os

from . import atomic
from .errors import ConfigError


def _top_level(root: str) -> list[str]:
    try:
        return sorted(entry for entry in os.listdir(root) if not entry.startswith("."))
    except OSError:
        return []


def _walk(root: str):
    """(folder, names) for every folder below `root`'s own visible entries,
    deepest first; links are names, never followed."""
    for top in _top_level(root):
        path = os.path.join(root, top)
        if os.path.isdir(path) and not os.path.islink(path):
            for here, dirs, files in os.walk(path, topdown=False, followlinks=False):
                yield here, sorted(dirs + files)
    yield root, _top_level(root)


def mixed_case(root: str) -> list[str]:
    """The paths below `root`, relative to it, whose own name has an upper-case
    letter; [] when there are none or `root` is not a folder."""
    found = []
    for here, names in _walk(root):
        for name in names:
            if name != name.lower():
                found.append(os.path.relpath(os.path.join(here, name), root))
    return sorted(found)


def collisions(root: str) -> list[list[str]]:
    """Groups of paths (relative to `root`) that lower-casing would make one."""
    clashes = []
    for here, names in _walk(root):
        by_lower: dict[str, list[str]] = {}
        for name in names:
            by_lower.setdefault(name.lower(), []).append(name)
        for group in by_lower.values():
            if len(group) > 1:
                clashes.append(sorted(os.path.relpath(os.path.join(here, n), root)
                                      for n in group))
    return sorted(clashes)


def lowercase_tree(root: str) -> list[tuple[str, str]]:
    """Lower-case every name below `root` (but its own hidden entries) and
    return the renames made, (old, new) relative to `root`. ConfigError, and
    nothing renamed, when two names would become one."""
    clashes = collisions(root)
    if clashes:
        raise ConfigError("cannot lower-case the mods: these names differ only in case - "
                          + "; ".join(" and ".join(group) for group in clashes)
                          + " - keep one of each and try again")
    done = []
    for here, names in _walk(root):
        for name in names:
            lower = name.lower()
            if lower == name:
                continue
            atomic.rename(os.path.join(here, name), os.path.join(here, lower))
            done.append((os.path.relpath(os.path.join(here, name), root),
                         os.path.relpath(os.path.join(here, lower), root)))
    return done
