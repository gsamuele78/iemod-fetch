"""
Games brought back to their backups on the player's word (ADR-0078): what
there is to choose from, what a restore would do and whether it can, and the
restore - of both of an EET install's games in one go. backup.py does each
game; here are the questions around it.

    offered = choices(games, backups_dir)          # each game's own backups
    plan = plan_games(games, picks)                 # nothing is changed
    restore_games(games, picks)                     # one game after the other

`games` is {name: folder}; `picks` {name: backup's path}, a game left out is
left as it is. A restore cut short is finished by running it again
(ADR-0042): `interrupted` marks the backup it was of.
"""
import os
import re
import shutil
import threading
from collections.abc import Callable

from . import backup, gamelock, resume
from .errors import ConfigError, ModFetchError

LOG = "weidu.log"
TRACE = re.compile(r"wsetup\.debug|setup-[^/]*\.(debug|exe|tp2)|[^/]+(/[^/]+)?\.tp2")

Progress = Callable[[dict], None] | None


def _components(path: str) -> int:
    """How many components the game had when it was backed up; 0 without a log."""
    root = os.path.join(path, backup.FILES)
    for name in os.listdir(root) if os.path.isdir(root) else []:
        if name.lower() == LOG:
            with open(os.path.join(root, name), encoding="utf-8", errors="replace") as fh:
                return len(resume.components(fh.read()))
    return 0


def _traces(inventory: dict) -> list[str]:
    """What WeiDU and mods leave in a game folder, among a backup's files: a
    log may be missing, or empty, while an install that stopped was there."""
    return sorted(rel for rel in inventory
                  if TRACE.fullmatch(rel.lower()) and rel.count("/") <= 1)


def mods_in(path: str) -> dict:
    """{"components", "traces"} of the backup at `path`, as in choices()."""
    return {"components": _components(path),
            "traces": _traces(backup.read_manifest(path)["inventory"])}


def _content(manifest: dict) -> dict[str, object]:
    """What a backup says the game was, to compare with another's: names
    without case (they may have been lower-cased since), WeiDU's own files out."""
    copied = manifest["copied"]
    return {rel.lower(): copied[rel]["sha256"] if rel in copied else size
            for rel, size in manifest["inventory"].items()
            if rel.lower() not in (LOG, "weidu.conf")}


def choices(games: dict[str, str], backups_dir: Callable[[str], str]) -> dict[str, dict]:
    """{name: {"folder", "backups", "best", "stuck"}}: the backups of that very
    folder, newest first, each with

    - `components`: how many its WeiDU.log has;
    - `traces`: what mods left in it, whatever the log says;
    - `unlike`: with neither, how it differs from the oldest such backup of
      the folder ({"created", "files"}) - the store updated the game, or
      something else changed it - or None;
    - `interrupted`: a restore of it was cut short.

    `best` is the index offered first: the interrupted one, else the newest
    with no component and no trace, else the newest; None when there is none.
    `stuck`: the backups a restore was cut short from that are not in the
    list, {"path", "of"}: of another folder (`of`: the game was moved since),
    or not readable now (`of` None)."""
    found = {}
    for name, folder in games.items():
        listed: list[dict] = []
        oldest: tuple[str, dict] | None = None
        entries = backup.list_backups(backups_dir(folder)) if folder else []
        for entry in reversed([e for e in entries if same_folder(e["game_dir"], folder)]):
            manifest = backup.read_manifest(entry["path"])
            seen = {**entry, "components": _components(entry["path"]),
                    "traces": _traces(manifest["inventory"]), "unlike": None}
            if not seen["components"] and not seen["traces"]:
                content = _content(manifest)
                if oldest is None:
                    oldest = entry["created"], content
                else:
                    differ = sum(oldest[1].get(rel) != content.get(rel)
                                 for rel in oldest[1].keys() | content.keys())
                    if differ:
                        seen["unlike"] = {"created": oldest[0], "files": differ}
            listed.insert(0, seen)
        best = next((i for i, b in enumerate(listed) if b["interrupted"]), None)
        if best is None:
            best = next((i for i, b in enumerate(listed)
                         if not b["components"] and not b["traces"]), 0 if listed else None)
        cut = backup.unfinished(folder, [backups_dir(folder)]) if folder else []
        found[name] = {"folder": folder, "backups": listed, "best": best,
                       "stuck": [{"path": path, "of": _made_of(path)} for path in cut
                                 if path not in {os.path.abspath(b["path"]) for b in listed}]}
    return found


def _made_of(path: str) -> str | None:
    try:
        return str(backup.read_manifest(path)["game_dir"])
    except ModFetchError:
        return None


def forget(folder: str, backups_dir: str, even_whole: bool = False) -> None:
    """Drop the mark of a restore cut short; the game is left as it is, for the
    player to repair. While a marked backup is whole it could finish it, so
    that takes `even_whole`: the player was told and wants it all the same - a
    game installed again since is not half restored, and the mark, which is
    the path's, cannot tell."""
    for path in [] if even_whole else backup.unfinished(folder, [backups_dir]):
        try:
            whole = backup.verify(path)["ok"]
        except (ModFetchError, OSError):
            whole = False
        if whole:
            raise ConfigError(f"{path} is whole: restoring it can still finish it")
    backup.supersede(folder, [backups_dir])


def same_folder(one: str, other: str) -> bool:
    """By what the disk says where both are there: a link, macOS' capitals."""
    try:
        return os.path.samefile(one, other)
    except OSError:
        pass
    return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(other))


def in_use(folders: dict[str, str], confirmed_closed: bool) -> list[str]:
    """Why the games cannot be written into now, in words; [] when nothing."""
    seen = gamelock.running_executables()
    found = gamelock.problems(folders, lambda: seen, confirmed_closed=confirmed_closed)
    return found + [f"an installation is at work: {line} - let it end, or stop it, and try again"
                    for line in gamelock.installers(seen)]


def plan_games(games: dict[str, str], picks: dict[str, str], on_event: Progress = None,
               cancel: threading.Event | None = None) -> dict:
    """What restoring `picks` would do, each backup checked against its
    sha256s first: {"games": {name: plan_restore's}, "problems": what stops
    it, in words, "damaged": the backups that are, "steps": how many files it
    moves and copies, "unfinished": the games with a restore cut short, to
    finish even with no step left}. Where the
    running programs cannot be seen, that is not a problem here: the restore
    asks for the player's word."""
    told = _counting(picks, on_event, checks=2)
    plans: dict[str, dict] = {}
    problems: list[str] = []
    damaged: list[str] = []
    for name, path in picks.items():
        try:
            check = backup.verify(path, told, cancel)
            if not check["ok"]:
                damaged.append(path)
                problems.append(f"{name}: the backup {path} is damaged, it cannot be restored "
                                f"({'; '.join(check['problems'][:3])})")
                continue
            plan = backup.plan_restore(path, games[name], told, cancel)
        except InterruptedError:
            raise
        except (ModFetchError, OSError) as exc:
            problems.append(f"{name}: {exc}")
            continue
        plans[name] = plan
        problems += [f"{name}: {rel} is, or holds, a junction, a mount or another drive: "
                     f"remove it first" for rel in plan["blocked"][:5]]
    problems += _room(plans)
    problems += in_use({name: games[name] for name in picks}, confirmed_closed=True)
    return {"games": plans, "problems": problems, "damaged": damaged,
            "steps": sum(map(_steps, plans.values())),
            "unfinished": [name for name, path in picks.items()
                           if backup.unfinished(games[name], [os.path.dirname(path)])]}


def _steps(plan: dict) -> int:
    return len(plan["put_back"]) + int(plan["aside"])


def _room(plans: dict[str, dict]) -> list[str]:
    """Drives without the room a restore takes. What is moved aside goes into
    the backup's folder: on the game's own drive that takes nothing, on
    another it takes there and gives back here, before anything is copied."""
    needs: dict[int, list] = {}                       # device: [bytes, a folder on it]
    for plan in plans.values():
        put_back, aside = plan["bytes"]["put_back"], plan["bytes"]["aside"]
        try:
            here, there = os.stat(plan["game_dir"]).st_dev, os.stat(plan["backup"]).st_dev
        except OSError:                 # gone since: the restore says it, and changes nothing
            continue
        if here == there:
            needs.setdefault(here, [0, plan["game_dir"]])[0] += put_back
        else:
            needs.setdefault(here, [0, plan["game_dir"]])[0] += max(0, put_back - aside)
            needs.setdefault(there, [0, plan["backup"]])[0] += aside
    short = []
    for need, folder in needs.values():
        if not need:
            continue
        asked = need + need // 20 + 64 * 2**20
        try:
            free = shutil.disk_usage(folder).free
        except OSError:                 # not measured: the copy will say it
            continue
        if free < asked:
            short.append(f"not enough room on the drive of {folder}: it needs "
                         f"{asked / 2**20:,.0f} MiB, {free / 2**20:,.0f} MiB are free")
    return short


def _counting(picks: dict[str, str], on_event: Progress, checks: int) -> Progress:
    """backup.py's `checked` events as {"event": "checking", "bytes", "total"}:
    each byte is read `checks` times (the copy, then the game's own file)."""
    if on_event is None:
        return None
    total = 0
    for path in picks.values():
        try:
            total += checks * sum(m["size"] for m in backup.read_manifest(path)["copied"].values())
        except ModFetchError:
            continue
    done = [0]

    def told(event: dict) -> None:
        if event["event"] == "checked":
            done[0] += event["bytes"]
            on_event({"event": "checking", "bytes": min(done[0], total), "total": total})
        else:
            on_event(event)
    return told


def restore_games(games: dict[str, str], picks: dict[str, str], on_event: Progress = None,
                  cancel: threading.Event | None = None, confirmed_closed: bool = False,
                  planned: dict | None = None) -> dict:
    """Bring each picked game back to its backup, deleting nothing.

    {"games": {name: backup.restore's} of the ones finished, "stopped": None
    or {"game", "why", "cancelled", "half"} of the one it stopped at, "left":
    the ones after it, untouched}. `half`: that game is neither as it was nor
    as it was then; running it again finishes it. A game that was finished is
    finished whatever happens to the next.

    `planned`: what plan_games said of the same picks; what is on the disk is
    looked at again all the same, by backup.restore, and what runs right
    before each game's first change. Before any game is begun, ConfigError
    when something is in the way and InterruptedError on a cancel."""
    if not picks:
        raise ConfigError("no backup chosen: nothing to restore")
    if planned is None:
        planned = plan_games(games, picks, on_event, cancel)
        problems = planned["problems"]
    else:
        problems = _room(planned["games"])          # the drive may have filled up since
    problems = problems + [p for p in in_use({name: games[name] for name in picks},
                                             confirmed_closed) if p not in problems]
    if problems:
        raise ConfigError("nothing restored: " + "; ".join(problems))
    checking, total, done = _counting(picks, on_event, checks=2), planned["steps"], [0]

    def told(name: str) -> Progress:
        def step(event: dict) -> None:
            if on_event is None or checking is None:
                return
            if event["event"] == "checked":
                checking(event)
            elif event["event"] in ("restore_displaced", "restore_put_back"):
                done[0] += 1
                on_event({"event": "restoring", "game": name, "file": event["file"],
                          "done": min(done[0], total), "total": total})
        return step

    def before(name: str) -> Callable[[dict], None]:
        def look(plan: dict) -> None:
            if not planned["steps"] and _steps(plan):
                raise ConfigError("the game changed since it was checked: check again")
            busy = in_use({name: games[name]}, confirmed_closed)
            if busy:
                raise ConfigError("; ".join(busy))
        return look
    results: dict[str, dict] = {}
    names = list(picks)
    for index, name in enumerate(names):
        path, folder = picks[name], games[name]
        try:
            # the player's own folder: the backups offered are of that very one
            results[name] = backup.restore(path, folder, on_progress=told(name),
                                           cancel=cancel, before=before(name))
            backup.supersede(folder, [os.path.dirname(path)])
        except Exception as exc:     # whatever it is, the games before it are to be told
            return {"games": results, "left": names[index + 1:],
                    "stopped": {"game": name, "why": str(exc) or type(exc).__name__,
                                "cancelled": isinstance(exc, InterruptedError),
                                "half": bool(backup.unfinished(folder, [os.path.dirname(path)]))}}
    return {"games": results, "stopped": None, "left": []}
