"""
A project taken back to its beginning (ADR-0078): the game folders, the
languages and every other setting stay, and what was chosen, ordered, decided,
answered and planned goes - into a dated folder of the project, not away
(ADR-0007). The game folders are not touched: that is a restore's (restoring.py).

    what = look(project, files, mods_dir, games)     # changes nothing
    begin(project, files, mods_dir)                  # moves them

Only the files named are moved; anything else in the project - presets, a
manifest, the player's own - is left where it is.
"""
import contextlib
import os
import time

from . import atomic, gamelock, resume
from .errors import ConfigError

ASIDE = "before-start-over-"


def look(project: str, files: dict[str, str], mods_dir: str, games: dict[str, str]) -> dict:
    """{"reset": {file: what it is} of those there, "installed": {game: how many
    components are in it}, "mods": {"path", "there", "bytes", "problem"}} -
    `problem`: why the downloaded mods cannot be moved aside too. It walks the
    mods folder: seconds on a large one."""
    there = {name: what for name, what in files.items()
             if os.path.lexists(os.path.join(project, name))}
    installed = {}
    for name, folder in games.items():
        count = _installed(folder)
        if count:
            installed[name] = count
    return {"reset": there, "installed": installed,
            "mods": {"path": mods_dir, "there": _holds_something(mods_dir),
                     "bytes": _size(mods_dir), "problem": _not_movable(mods_dir, project, games)}}


def _installed(folder: str) -> int:
    with contextlib.suppress(OSError):
        for name in os.listdir(folder) if folder else []:
            if name.lower() == "weidu.log":
                with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as fh:
                    return len(resume.components(fh.read()))
    return 0


def _holds_something(folder: str) -> bool:
    try:
        with os.scandir(folder) as entries:
            return any(True for _ in entries)
    except OSError:
        return False


def _size(folder: str) -> int:
    total = 0
    for here, _dirs, names in os.walk(folder):
        for name in names:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(here, name)).st_size
    return total


def _not_movable(mods_dir: str, project: str, games: dict[str, str]) -> str | None:
    """A mods folder the project was pointed at may be one that holds more than
    mods: it is moved whole, so only when nothing else of ours is in it."""
    if os.path.islink(mods_dir) or os.path.ismount(mods_dir):
        return f"{mods_dir} is a link or a drive of its own"
    target = os.path.realpath(mods_dir)
    for what, path in (("the project", project), ("your home", os.path.expanduser("~")),
                       *((f"{name}'s folder", folder) for name, folder in games.items())):
        if path and _within(os.path.realpath(path), target):
            return f"{mods_dir} holds {what}"
    for name, folder in games.items():
        if folder and _within(target, os.path.realpath(folder)):
            return f"{mods_dir} is inside {name}'s folder"
    return None


def _within(path: str, folder: str) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(path), os.path.normcase(folder)]) \
            == os.path.normcase(folder)
    except ValueError:                      # another drive
        return False


def begin(project: str, files: dict[str, str], mods_dir: str | None = None,
          games: dict[str, str] | None = None) -> dict:
    """Move the files there are into <project>/before-start-over-<time>/, and
    `mods_dir` whole when given: into it too, or beside itself when it is on
    another drive or outside the project (a rename, never a copy of gigabytes).
    {"aside": the folder or None, "moved": [name], "mods": where they are now or
    None}. All or nothing: a move that fails puts back those before it."""
    busy = gamelock.installers(gamelock.running_executables())
    if busy:
        raise ConfigError(f"nothing changed: an installation is at work: {busy[0]} - let it end, "
                          "or stop it, and try again")
    if mods_dir is not None:
        problem = _not_movable(mods_dir, project, games or {})
        if problem:
            raise ConfigError(f"nothing changed: {problem}, so it is not moved aside")
        if not _holds_something(mods_dir):
            mods_dir = None
    names = [name for name in files if os.path.lexists(os.path.join(project, name))]
    if not names and mods_dir is None:
        return {"aside": None, "moved": [], "mods": None}
    stamp = time.strftime("%Y%m%dT%H%M%S")
    aside = _new_folder(os.path.join(project, ASIDE + stamp))
    moves = [(os.path.join(project, name), os.path.join(aside, name)) for name in names]
    mods_now = None
    if mods_dir is not None:
        mods_dir = os.path.normpath(mods_dir)
        inside = _within(os.path.realpath(mods_dir), os.path.realpath(project)) and \
            os.stat(mods_dir).st_dev == os.stat(aside).st_dev
        mods_now = (os.path.join(aside, os.path.basename(mods_dir)) if inside else
                    _free(f"{mods_dir}-{ASIDE}{stamp}"))
        moves.append((mods_dir, mods_now))
    done: list[tuple[str, str]] = []
    try:
        for source, target in moves:
            atomic.rename(source, target)
            done.append((source, target))
    except OSError as exc:
        stuck = []
        for source, target in reversed(done):
            try:
                atomic.rename(target, source)
            except OSError:
                stuck.append(target)
        with contextlib.suppress(OSError):
            os.rmdir(aside)
        raise ConfigError(
            f"nothing changed: {exc}" if not stuck else
            f"it stopped half-way: {exc}. These are still in their new place, move them back by "
            f"hand: {', '.join(stuck)}") from exc
    if not names and mods_now is not None and not mods_now.startswith(aside + os.sep):
        os.rmdir(aside)                    # only the mods, and they are elsewhere
        return {"aside": None, "moved": [], "mods": mods_now}
    return {"aside": aside, "moved": names, "mods": mods_now}


def _free(path: str) -> str:
    for n in range(1, 10000):
        candidate = path if n == 1 else f"{path}-{n}"
        if not os.path.lexists(candidate):
            return candidate
    raise ConfigError(f"{path}: no free name")


def _new_folder(path: str) -> str:
    path = _free(path)
    os.makedirs(path)
    return path
