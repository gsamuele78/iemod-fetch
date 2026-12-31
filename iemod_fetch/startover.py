"""
A project taken back to its beginning (ADR-0078): the game folders, the
languages and every other setting stay, and what was chosen, ordered, decided,
answered and planned goes - into a dated folder of the project, not away
(ADR-0007). The game folders are not touched: that is a restore's (restoring.py).

    what = look(project, files, mods_dir, games, kept)     # changes nothing
    begin(project, files, mods_dir, games, kept)           # moves them

`kept`: {what it is: path} of what must stay where it is, besides the games -
the backups, the programs.

Only the files named are moved; anything else in the project - presets, a
manifest, the player's own - is left where it is.
"""
import contextlib
import os
import threading
import time
from collections.abc import Callable

from . import atomic, gamelock, resume
from .errors import ConfigError
from .install import State

DESKTOPS = ("desktop.ini", "thumbs.db")   # Windows leaves these in any folder
ASIDE = "before-start-over-"
WHEN = "<date>"                        # in what look() says, before there is one


def look(project: str, files: dict[str, str], mods_dir: str, games: dict[str, str],
         kept: dict[str, str] | None = None, cancel: threading.Event | None = None) -> dict:
    """{"reset": {file: what it is} of those there, "installed": {game: how many
    components are in it}, "blocked": why nothing can be moved, or None,
    "mods": {"path", "there", "bytes", "to", "others", "problem"}} - `to`:
    where they would go, `others`: what is with them and is no mod, `problem`:
    why they cannot be moved aside too. It walks the mods folder: seconds on a
    large one, and InterruptedError once `cancel` is set."""
    mods_dir = os.path.normpath(mods_dir)
    there = {name: what for name, what in files.items()
             if os.path.lexists(os.path.join(project, name))}
    return {"reset": there, "installed": installed(games),
            "blocked": _blocked(project, there, {**_named(games), **(kept or {}),
                                                 "the downloaded mods": mods_dir}),
            "mods": {"path": mods_dir, "there": _holds_something(mods_dir),
                     "bytes": _size(mods_dir, cancel), "others": _others(mods_dir),
                     "to": _mods_target(mods_dir, project, os.path.join(project, ASIDE + WHEN),
                                        WHEN),
                     "problem": _not_movable(mods_dir, project, games, kept or {})}}


def installed(games: dict[str, str]) -> dict[str, int]:
    """{game: how many components are in it}, of those with any."""
    counts = {name: _installed(folder) for name, folder in games.items()}
    return {name: count for name, count in counts.items() if count}


def at_work() -> str | None:
    """An installation that runs now, whose; None when none is seen."""
    busy = gamelock.installers(gamelock.running_executables())
    return busy[0] if busy else None


def kept_copies(project: str, name: str) -> list[str]:
    """The files of this name among what was moved aside in `project`, the newest first."""
    try:
        folders = sorted((one for one in os.listdir(project) if one.startswith(ASIDE)), reverse=True)
    except OSError:
        return []
    paths = (os.path.join(project, one, name) for one in folders)
    return [path for path in paths if os.path.isfile(path)]


def _named(games: dict[str, str]) -> dict[str, str]:
    return {f"{name}'s folder": folder for name, folder in games.items()}


def _blocked(project: str, names: dict[str, str] | list[str], stay: dict[str, str]) -> str | None:
    """Something that stays is inside a folder that goes: it would go too."""
    for name in names:
        folder = os.path.join(project, name)
        for what, path in stay.items():
            if path and os.path.lexists(path) and \
                    _within(os.path.realpath(path), os.path.realpath(folder)):
                return f"{what} ({path}) would be moved with {name}: put it elsewhere first"
    return None


def _others(mods_dir: str) -> list[str]:
    """What is in the mods folder and is no mod: neither put there by this
    program, as its state file tells, nor holding a .tp2."""
    known = State.load(mods_dir).mods
    try:
        names = sorted(os.listdir(mods_dir))
    except OSError:
        return []
    return [name for name in names if not name.startswith(".") and name.lower() not in known
            and name.lower() not in DESKTOPS
            and not _is_mod(os.path.join(mods_dir, name))]


def _is_mod(path: str) -> bool:
    if not os.path.isdir(path):
        return path.lower().endswith(".tp2")
    with contextlib.suppress(OSError):
        return any(name.lower().endswith(".tp2") for name in os.listdir(path))
    return False


def _mods_target(mods_dir: str, project: str, aside: str, stamp: str) -> str:
    """Into the same folder as the rest, or beside itself when it is outside
    the project or on another drive: a rename, never a copy of gigabytes."""
    inside = _within(os.path.realpath(mods_dir), os.path.realpath(project))
    with contextlib.suppress(OSError):
        inside = inside and os.stat(mods_dir).st_dev == os.stat(project).st_dev
    return (os.path.join(aside, os.path.basename(mods_dir)) if inside else
            f"{mods_dir}-{ASIDE}{stamp}")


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


def _size(folder: str, cancel: threading.Event | None = None) -> int:
    total = 0
    for here, _dirs, names in os.walk(folder):
        if cancel is not None and cancel.is_set():
            raise InterruptedError("cancelled")
        for name in names:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(here, name)).st_size
    return total


def _not_movable(mods_dir: str, project: str, games: dict[str, str],
                 kept: dict[str, str]) -> str | None:
    """A mods folder the project was pointed at may be one that holds more than
    mods: it is moved whole, so only when nothing else is in it. In the
    project's own, what is no mod is only told (look's `others`): the programs
    an install runs may have left it there."""
    if os.path.islink(mods_dir) or os.path.ismount(mods_dir):
        return f"{mods_dir} is a link or a drive of its own"
    target = os.path.realpath(mods_dir)
    for what, path in (("the project", project), ("your home", os.path.expanduser("~")),
                       *_named(games).items(), *kept.items()):
        if path and os.path.lexists(path) and _within(os.path.realpath(path), target):
            return f"{mods_dir} holds {what}"
    for name, folder in games.items():
        if folder and _within(target, os.path.realpath(folder)):
            return f"{mods_dir} is inside {name}'s folder"
    if not _within(target, os.path.realpath(project)):
        others = _others(mods_dir)
        if others:
            more = f" and {len(others) - 3} more" if len(others) > 3 else ""
            return f"{mods_dir} holds what is no mod: {', '.join(others[:3])}{more}"
    return None


def _within(path: str, folder: str) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(path), os.path.normcase(folder)]) \
            == os.path.normcase(folder)
    except ValueError:                      # another drive
        return False


def begin(project: str, files: dict[str, str], mods_dir: str | None = None,
          games: dict[str, str] | None = None, kept: dict[str, str] | None = None,
          stay: dict[str, str] | None = None,
          first: Callable[[str], None] | None = None, always: bool = False) -> dict:
    """Move the files there are into <project>/before-start-over-<time>/, and
    `mods_dir` whole when given (_mods_target). `stay`: more of what stays,
    that is not looked for in the mods folder - the mods themselves.
    {"aside": the folder or None, "moved": [name], "mods": where they are now or
    None}. All or nothing: a move that fails puts back those before it. `first`
    is called with the folder once nothing speaks against it, before any move;
    when it raises, nothing is moved. `always`: a folder is made though there is
    nothing to move into it."""
    busy = at_work()
    if busy:
        raise ConfigError(f"nothing changed: an installation is at work: {busy} - let it end, "
                          f"or stop it, and try again. {gamelock.NEVER_ENDS}")
    if mods_dir is not None:
        mods_dir = os.path.normpath(mods_dir)      # "link/" is a link too
        problem = _not_movable(mods_dir, project, games or {}, kept or {})
        if problem:
            raise ConfigError(f"nothing changed: {problem}, so it is not moved aside")
        if not _holds_something(mods_dir):
            mods_dir = None
    names = [name for name in files if os.path.lexists(os.path.join(project, name))]
    blocked = _blocked(project, names, {**_named(games or {}), **(kept or {}), **(stay or {})})
    if blocked:
        raise ConfigError(f"nothing changed: {blocked}")
    if not names and mods_dir is None and not always:
        return {"aside": None, "moved": [], "mods": None}
    stamp = time.strftime("%Y%m%dT%H%M%S")
    try:
        aside = _new_folder(os.path.join(project, ASIDE + stamp))
    except OSError as exc:
        raise ConfigError(f"nothing changed: {exc}") from exc
    if first is not None:
        try:
            first(aside)
        except (OSError, ConfigError) as exc:
            with contextlib.suppress(OSError):
                os.rmdir(aside)
            raise ConfigError(f"nothing changed: {exc}") from exc
    moves = [(os.path.join(project, name), os.path.join(aside, name)) for name in names]
    mods_now = None
    if mods_dir is not None:
        mods_now = _free(_mods_target(mods_dir, project, aside, stamp))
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
    if not names and not always and mods_now is not None and not mods_now.startswith(aside + os.sep):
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
