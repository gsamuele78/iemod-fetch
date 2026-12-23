"""
The mods folder lower-cased, for Linux (ADR-0022, amendment of 2026-12-22).

mod_installer hands WeiDU lower-cased paths (`eet/eet.tp2`), so on a
case-sensitive file system a mod extracted as `EET/EET.TP2` is "not found"
partway through the install. GUIDE 10.1 gave the player a `find ... mv`
command; this does the same, on the player's word (the install page asks):

- every name below the mods folder, at any depth, is lower-cased, the
  deepest first, so a parent's rename never moves a path still to do;
- hidden entries, at any depth, are left as they are, with all below them:
  the mods folder's own (`.staging`, `.backup`, the state file) are this
  program's, and a mod's own (`.git/HEAD`, `.git/refs/heads/Main`) are its
  tools', whose names matter to them and never to WeiDU;
- only A-Z is lower-cased: WeiDU's file names are ASCII, and a tp2 that
  names `Écran.bmp` would no longer find `écran.bmp` (review of #144);
  the check before the install asks the same question;
- links are renamed as entries and never followed;
- two names that would become one (`EET.tp2` beside `eet.tp2`) stop it
  before anything is renamed, and both are named: which one WeiDU should see
  is not this program's to choose;
- a folder its owner cannot write is made writable by its owner first (some
  unpackers restore 0555), as install.py does with a mod's folder;
- a rename that still fails stops it there and says how many were made: it
  can run again, and an all-lower-case folder is left untouched.
"""
import contextlib
import os
import stat

from . import atomic
from .errors import ConfigError

CHOSEN = ".iemod-fetch-lowercase"     # the player's yes, kept in the mods folder
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


class RenameFailed(ConfigError):
    """A rename that failed partway: `path` (relative to the folder) is the
    name that could not be renamed."""

    def __init__(self, message: str, path: str) -> None:
        super().__init__(message)
        self.path = path


def lower(name: str) -> str:
    """`name` with A-Z lower-cased, and nothing else changed."""
    return name.translate(_ASCII_LOWER)


def _visible(names) -> list[str]:
    return sorted(name for name in names if not name.startswith("."))


def _walk(root: str) -> list[tuple[str, list[str]]]:
    """(folder, visible names) for `root` and every visible folder below it,
    deepest first; hidden entries are not looked into, links are names,
    never followed."""
    if not os.path.isdir(root):
        return []
    found = []
    for here, dirs, files in os.walk(root, topdown=True, followlinks=False):
        dirs[:] = _visible(dirs)              # not into .git, .staging, ...
        found.append((here, _visible(dirs + files)))
    # top-down lists a folder before what is in it: reversed, what is in it first
    return found[::-1]


def mixed_case(root: str) -> list[str]:
    """The paths below `root`, relative to it, whose own name has a letter
    A-Z; [] when there are none or `root` is not a folder."""
    found = []
    for here, names in _walk(root):
        for name in names:
            if name != lower(name):
                found.append(os.path.relpath(os.path.join(here, name), root))
    return sorted(found)


def collisions(root: str) -> list[list[str]]:
    """Groups of paths (relative to `root`) that lower-casing would make one."""
    clashes = []
    for here, names in _walk(root):
        by_lower: dict[str, list[str]] = {}
        for name in names:
            by_lower.setdefault(lower(name), []).append(name)
        for group in by_lower.values():
            if len(group) > 1:
                clashes.append(sorted(os.path.relpath(os.path.join(here, n), root)
                                      for n in group))
    return sorted(clashes)


def _writable(folder: str) -> None:
    with contextlib.suppress(OSError):
        mode = stat.S_IMODE(os.stat(folder).st_mode)
        if mode & stat.S_IRWXU != stat.S_IRWXU:
            os.chmod(folder, mode | stat.S_IRWXU)


def lowercase_tree(root: str) -> list[tuple[str, str]]:
    """Lower-case every visible name below `root` and return the renames
    made, (old, new) relative to `root`. ConfigError, and nothing renamed,
    when two names would become one; ConfigError too when a rename fails,
    saying how many were made before it."""
    clashes = collisions(root)
    if clashes:
        raise ConfigError("cannot lower-case the mods: these names differ only in case - "
                          + "; ".join(" and ".join(group) for group in clashes)
                          + " - keep one of each and try again")
    todo = [(here, name) for here, names in _walk(root) for name in names
            if name != lower(name)]
    done: list[tuple[str, str]] = []
    for here, name in todo:
        old, new = os.path.join(here, name), os.path.join(here, lower(name))
        _writable(here)                       # the folder whose entry is renamed
        if os.path.isdir(old) and not os.path.islink(old):
            _writable(old)                    # a moved folder rewrites its ".."
        try:
            atomic.rename(old, new)
        except OSError as exc:
            raise RenameFailed(
                f"lower-cased {len(done)} of {len(todo)} name(s) in {root}, then "
                f"{os.path.relpath(old, root)} could not be renamed ({exc}) - fix that "
                f"and lower-case again: the names already done stay so",
                os.path.relpath(old, root)) from exc
        done.append((os.path.relpath(old, root), os.path.relpath(new, root)))
    return done


def chosen(root: str) -> bool:
    """Whether the player had `root` lower-cased here: a new copy then comes
    lower-cased too (install.py)."""
    return os.path.isfile(os.path.join(root, CHOSEN))


def mark_chosen(root: str) -> None:
    """Keep the player's yes in `root` (hidden: never renamed, never listed)."""
    atomic.write_text(os.path.join(root, CHOSEN),
                      "The mods here were lower-cased for mod_installer on Linux, on the "
                      "player's word; iemod-fetch lower-cases a new copy too. Delete this "
                      "file to stop it.\n")
