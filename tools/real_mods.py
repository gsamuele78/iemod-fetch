#!/usr/bin/env python3
"""
The real mods against the real WeiDU (ADR-0094), on game folders with no game.

    python3 tools/real_mods.py census --out census.json [--plans plans.json]
    python3 tools/real_mods.py test --census census.json --weidu WEIDU
        (--plans plans.json | --group K --of N) [--cache cache.json]
        --out results.json [--minutes M]
    python3 tools/real_mods.py summary results.json [census.json]

`census` reads the catalogue the program uses (no manifest: what the wizard
does) and resolves each mod as a download would - its source, version and
size - downloading nothing. Every mod gets a line: where it comes from, or
why it cannot be tried here ("provati N di M" is counted from it).

`test` downloads the mods of one group, or of the plans, one at a time, from
the place the census found; tries them; and deletes them before the next.
For each mod alone, on a BG:EE, a BG2:EE and an EET folder that hold no game -
an empty chitin.key and dialog.tlk and WeiDU's marker file (as
tests/test_real_weidu.py) - it compares, component by component:

  * our names with `weidu --nogame --list-components` (language 0);
  * our verdict (simulate._check, read from the tp2 as the program reads it)
    with what WeiDU 251 does when told to install that component alone:
    `SKIPPING` is refused, `Installing` is accepted by the predicate - what
    follows, an error with no game files, is said as that and is never "the
    mod works" or "the mod is broken" - and anything before the predicate (a
    tp2 WeiDU cannot parse, a language, an ALWAYS block) is "not tried".

The plans are run in their order on one folder per game, our verdict taken
with what WeiDU's own WeiDU.log holds by then.

Nothing of a mod is kept: not in the results, the cache, the job's log or an
artifact. The results hold the mod's name, version, sha256, each component's
number and, where ours and WeiDU's differ, its name and one line of why in
our words; WeiDU's output stays in memory. The tp2s are third parties' code:
WeiDU runs them with an empty environment, a timeout, in a folder thrown
away; no token reaches it - and, with --isolate, as a user with no sudo and
none of the job's files, with no network. BGGO is left out (LEFT_OUT).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.robotparser
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from iemod_fetch.results import Words  # noqa: E402
from iemod_fetch.simulate import _check  # noqa: E402
from iemod_fetch.tp2 import Tp2Component, parse_components, tp2_identity  # noqa: E402

GAMES = ("BGEE", "BG2EE", "EET")
EE_GAMES = {"bgee", "bg2ee", "eet", "sod"}          # a fake game for each
OTHER_EE = {"iwdee", "pstee"}                         # EE, but no fake game here
MAX_BYTES = 300 * 1024 * 1024
CALL_TIMEOUT = 60
# hosts this job never reads (ADR-0094): a forum, a site that wants an
# account, Cloudflare's refusals measured on the runners (download-sources.yml)
NEVER = ("gibberlings3.net/forums", "www.gibberlings3.net", "gibberlings3.net",
         "nexusmods.com", "www.nexusmods.com", "www.shsforums.net", "shsforums.net")
PAUSE = 1.0                                           # seconds between two asks of a host
# mods left out by name, and why (the owner's call, ADR-0094)
LEFT_OUT = {"bggo": "left out, waiting for the owner"}
# the user WeiDU runs as, when set (--isolate): no sudo, no network, no access
# to the job's files - tp2s are third parties' code
ISOLATE: str | None = None
# the code our verdict comes from: a mod tried with another of it is tried again
JUDGE = ("iemod_fetch/simulate.py", "iemod_fetch/tp2.py", "iemod_fetch/tra.py",
         "tools/real_mods.py")

# ---------------------------------------------------------------- pure parts
REFUSED, ACCEPTED, DECIDES, NOT_TRIED = "refused", "accepted", "WeiDU decides", "not tried"
ACCEPTED_THEN_ERROR = "accepted, then an error with no game files"
_SKIPPING = re.compile(r"^SKIPPING: \[", re.MULTILINE)
_LIST_LINE = re.compile(r"^~(?P<tp2>[^~]+)~\s+#(?P<lang>\d+)\s+#(?P<comp>-?\d+)\s+//\s?(?P<text>.*)$",
                        re.MULTILINE)


def our_verdict(component: Tp2Component, game: str,
                installed: Iterable[tuple[str, int]] = ()) -> tuple[str, str]:
    """(refused / accepted / WeiDU decides, our reason) - the program's own
    check of a component on `game`, with `installed` already in."""
    reason = _check(component, game, set(installed))
    if reason:
        return REFUSED, reason
    if component.unread:
        return DECIDES, f"{component.unread} condition(s) only WeiDU can read"
    return ACCEPTED, ""


def weidu_verdict(output: str, words: Words | None = None,
                  timed_out: bool = False) -> tuple[str, str]:
    """What WeiDU did with one component, from its output - in our words,
    never its lines: refused, accepted (and what came after), or not tried."""
    words = words or Words()
    if timed_out:
        return NOT_TRIED, f"WeiDU did not finish in {CALL_TIMEOUT} s"
    if _SKIPPING.search(output):
        return REFUSED, "WeiDU skipped it (its condition is false)"
    starts = [line for line in output.splitlines()
              if any(line.startswith(f"{w} [") for w in words.installing)]
    if not starts:
        if "PARSE ERROR" in output or "Parse error" in output:
            return NOT_TRIED, "WeiDU could not parse the tp2"
        return NOT_TRIED, "WeiDU stopped before the component's condition"
    if any(w in output for w in words.ok + words.warnings):
        return ACCEPTED, "WeiDU installed it, with no game files"
    return ACCEPTED_THEN_ERROR, "accepted by its condition; then an error with no game files"


def agree(ours: str, theirs: str) -> str | None:
    """"same", "differs", or None when nothing can be said (not tried, or
    ours leaves it to WeiDU)."""
    if theirs == NOT_TRIED or ours == DECIDES:
        return None
    accepted = {ACCEPTED, ACCEPTED_THEN_ERROR}
    return "same" if (ours in accepted) == (theirs in accepted) else "differs"


def group_of(name: str, groups: int) -> int:
    """A mod's group, the same every week: by its name, not its place."""
    return int(hashlib.sha256(name.lower().encode()).hexdigest(), 16) % groups


def judge_version(root: str = os.path.dirname(HERE)) -> str:
    digest = hashlib.sha256()
    for rel in JUDGE:
        try:
            with open(os.path.join(root, rel), "rb") as fh:
                digest.update(fh.read())
        except OSError:
            digest.update(rel.encode())
    return digest.hexdigest()[:12]


def games_kind(games: Iterable[str]) -> str:
    """EE (a fake game here), EE without one, classic only, or unsaid."""
    said = {g.lower() for g in games}
    if not said:
        return "no game said"
    if said & EE_GAMES:
        return "EE"
    if said & OTHER_EE:
        return "IWDEE/PSTEE only"
    return "classic only"


def never_read(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    where = (parts.hostname or "") + parts.path
    return any(where == host or where.startswith(host + "/") or (parts.hostname or "") == host
               for host in NEVER)


def listed_names(output: str) -> dict[int, str]:
    return {int(m["comp"]): m["text"].strip() for m in _LIST_LINE.finditer(output)}


# ---------------------------------------------------------------- the census
@dataclass
class Line:
    """One mod of the catalogue: where it comes from, or why not tried."""
    mod: str
    games: str
    source: str = ""             # github / gitlab / other site / none
    url: str = ""
    version: str = ""
    repo: str = ""
    size: int | None = None
    why: str = ""                # empty: to be tried

    def to_json(self) -> dict:
        return {k: v for k, v in vars(self).items() if v not in ("", None)}


class Polite:
    """One ask at a time per host, a pause between two, robots.txt read,
    a host that refused (403, 429) not asked again in this run."""

    def __init__(self, client, pause: float = PAUSE, clock=time.monotonic, sleep=time.sleep):
        self.client, self.pause, self.clock, self.sleep = client, pause, clock, sleep
        self.last: dict[str, float] = {}
        self.refused: set[str] = set()
        self.robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def may(self, url: str) -> str:
        """Empty, or why this URL is not asked."""
        host = urllib.parse.urlsplit(url).hostname or ""
        if never_read(url):
            return f"{host} is never read by this job"
        if host in self.refused:
            return f"{host} refused an earlier ask in this run"
        robots = self.robots.get(host, False)
        if robots is False:
            robots = self._robots(host)
            self.robots[host] = robots
        if robots is not None and not robots.can_fetch("iemod-fetch", url):
            return f"{host}'s robots.txt does not allow it"
        return ""

    def _robots(self, host: str):
        if host in ("github.com", "api.github.com", "objects.githubusercontent.com",
                    "codeload.github.com", "gitlab.com"):
            return None                  # the hosts' API and archives, not crawled
        parser = urllib.robotparser.RobotFileParser()
        try:
            with self.client.open(f"https://{host}/robots.txt") as resp:
                parser.parse(resp.read(256 * 1024).decode("utf-8", "replace").splitlines())
        except Exception:                # no robots.txt: nothing forbidden
            return None
        return parser

    def wait(self, url: str) -> None:
        host = urllib.parse.urlsplit(url).hostname or ""
        since = self.clock() - self.last.get(host, -self.pause)
        if since < self.pause:
            self.sleep(self.pause - since)
        self.last[host] = self.clock()

    def refused_by(self, url: str, status: int | None) -> None:
        if status in (403, 429):
            self.refused.add(urllib.parse.urlsplit(url).hostname or "")


def catalogue_entries(data_dir: str):
    from iemod_fetch.catalogues import CatalogueSet
    from iemod_fetch.datasync import data_paths
    catalogue = CatalogueSet.load([data_paths(data_dir).catalogue]).catalogues[0]
    seen: dict[int, object] = {}
    for value in catalogue.by_key.values():
        for entry in value if isinstance(value, list) else [value]:
            seen[id(entry)] = entry
    return sorted(seen.values(), key=lambda e: e.tp2.lower()), catalogue.skipped


def census(entries, resolve: Callable, size_of: Callable, polite: Polite) -> list[Line]:
    """Each entry's line. `resolve(entry)` -> (url, version, repo) or raises;
    `size_of(url)` -> bytes or None."""
    lines = []
    for entry in entries:
        line = Line(mod=entry.tp2, games=games_kind(entry.games))
        urls = list(entry.urls)
        line.source = ("github" if entry.github else
                       "gitlab" if any("gitlab.com" in u for u in urls) else
                       "other site" if urls else "none")
        if tp2_identity(entry.tp2) in LEFT_OUT:
            line.why = f"not tried: {LEFT_OUT[tp2_identity(entry.tp2)]}"
        elif line.games == "classic only":
            line.why = "for the classic games only: counted, not tried"
        elif line.games == "IWDEE/PSTEE only":
            line.why = "for IWDEE or PSTEE only: no game folder for them here"
        elif not urls:
            line.why = "the catalogue gives no link"
        elif not entry.github and all(never_read(u) for u in urls):
            line.why = f"its links are on hosts this job never reads ({urllib.parse.urlsplit(urls[0]).hostname})"
        if line.why:
            lines.append(line)
            continue
        try:
            line.url, line.version, line.repo = resolve(entry)
        except Exception as exc:          # said, never silent
            line.why = f"not resolved: {str(exc).splitlines()[0][:160]}"
            lines.append(line)
            continue
        why = polite.may(line.url)
        if why:
            line.why = why
        else:
            polite.wait(line.url)
            line.size = size_of(line.url)
        lines.append(line)
    return lines


def counted(lines: list[Line], tried: Iterable[str] = ()) -> list[str]:
    """The census in a few lines: M by kind, and why the rest is not tried."""
    tried = set(tried)
    # the EE games are what counts for a player; IWDEE and PSTEE are among
    # them, though no fake game for them is made here
    ee = [ln for ln in lines if ln.games in ("EE", "IWDEE/PSTEE only")]
    rest = [ln for ln in lines if ln not in ee]
    out = [(f"- mods of the catalogue for the EE games: {len(ee)} "
            f"({sum(1 for ln in ee if not ln.why)} to try, "
            f"{sum(1 for ln in ee if ln.mod in tried)} tried)"),
           f"- the rest: {len(rest)} (" + ", ".join(
               f"{n} {k}" for k, n in sorted(Counter(ln.games for ln in rest).items())) + ")"]
    why = Counter(re.sub(r"\d[\d,.]*", "N", ln.why.split(":")[0]) for ln in ee if ln.why)
    out += [f"  - not tried: {n} - {md(k)}" for k, n in why.most_common()]
    big = [ln for ln in ee if ln.size and ln.size > MAX_BYTES]
    if big:
        out.append(f"- over {MAX_BYTES // 2**20} MB: {len(big)} (their tp2s only, from git)")
    return out


# ---------------------------------------------------------------- the trial
MARKER = {"BGEE": "oh1000.are", "BG2EE": "oh6000.are", "EET": "oh6000.are"}


def make_game(root: str, game: str) -> None:
    """A folder WeiDU takes for `game`: its marker, an empty chitin.key and
    dialog.tlk (tests/test_real_weidu.py); EET's flag too, for EET."""
    import struct
    os.makedirs(os.path.join(root, "override"), exist_ok=True)
    os.makedirs(os.path.join(root, "lang", "en_US"), exist_ok=True)
    with open(os.path.join(root, "chitin.key"), "wb") as fh:
        fh.write(b"KEY V1  " + struct.pack("<IIII", 0, 0, 24, 24))
    tlk = b"TLK V1  " + struct.pack("<HII", 0, 0, 18)
    for path in ("dialog.tlk", os.path.join("lang", "en_US", "dialog.tlk")):
        with open(os.path.join(root, path), "wb") as fh:
            fh.write(tlk)
    open(os.path.join(root, "override", MARKER[game]), "wb").close()
    if game == "EET":
        open(os.path.join(root, "override", "EET.flag"), "wb").close()


def open_up(root: str) -> None:
    """Writable by the user WeiDU runs as (--isolate): it has no other way
    into the folder, and the job none into its files but this."""
    if not ISOLATE:
        return
    for dirpath, dirs, files in os.walk(root):
        for name in dirs + files:
            # the folder alone, for WeiDU's own user (ADR-0094)
            os.chmod(os.path.join(dirpath, name), 0o777 if name in dirs else 0o666)  # noqa: S103
    os.chmod(root, 0o777)  # noqa: S103


def snapshot(root: str) -> dict[str, tuple[int, int]]:
    out = {}
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(dirpath, name)
            try:
                stat = os.lstat(path)
            except OSError:
                continue
            out[os.path.relpath(path, root)] = (stat.st_size, stat.st_mtime_ns)
    return out


def restore(root: str, pristine: str, before: dict[str, tuple[int, int]]) -> None:
    """The folder as it was: what a run added removed, what it changed put back."""
    now = snapshot(root)
    for rel in now.keys() - before.keys():
        os.remove(os.path.join(root, rel))
    for rel, state in before.items():
        if now.get(rel) != state:
            dest = os.path.join(root, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(pristine, rel), dest)
    for dirpath, dirs, _files in os.walk(root, topdown=False):
        for name in dirs:
            path = os.path.join(dirpath, name)
            if not os.listdir(path):
                os.rmdir(path)


def weidu_run(weidu: str, cwd: str, args: list[str], timeout: int = CALL_TIMEOUT,
              isolate: str | None = None) -> tuple[str, bool]:
    """WeiDU with an empty environment (no token, no HOME of the runner's),
    no input, a timeout. Its output is returned, never printed. With
    `isolate` (a user's name): as that user - no sudo, none of the job's
    files - in a network namespace with no network, what it creates left
    writable for the job to put the folder back."""
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": cwd}
    command = [weidu, *args]
    user = isolate if isolate is not None else ISOLATE
    if user:
        command = ["sudo", "-n", "unshare", "--net", "--",
                   "setpriv", f"--reuid={user}", f"--regid={user}", "--clear-groups", "--",
                   "env", "-i", "PATH=/usr/bin:/bin", "LANG=C.UTF-8", f"HOME={cwd}",
                   "sh", "-c", 'umask 000; exec "$0" "$@"', *command]
        env = {"PATH": "/usr/bin:/bin"}
    try:
        proc = subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return "", True
    return proc.stdout.decode("utf-8", "replace"), False


def tp2_files(root: str) -> list[str]:
    """Every tp2 under the mod's tree, relative to the folder WeiDU runs in:
    the parent of the mod's own folder (tools/tra_oracle.py)."""
    found = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for name in sorted(files):
            if name.lower().endswith(".tp2"):
                found.append(os.path.relpath(os.path.join(dirpath, name), root))
    return found


@dataclass
class ModResult:
    mod: str
    version: str = ""
    sha256: str = ""
    status: str = ""             # tried / tp2 only / not tried
    why: str = ""
    seconds: float = 0.0
    calls: int = 0
    components: int = 0
    names_same: int = 0
    names_differ: list[dict] = field(default_factory=list)
    verdicts: Counter = field(default_factory=Counter)
    differ: list[dict] = field(default_factory=list)

    def to_json(self) -> dict:
        out = {k: v for k, v in vars(self).items() if v not in ("", None, [], 0)}
        out["verdicts"] = dict(self.verdicts)
        return out


def try_mod(weidu: str, mod_dir: str, scratch: str, result: ModResult,
            run=weidu_run, deadline: float = float("inf")) -> ModResult:
    """Each tp2 of the mod in `mod_dir`, alone, on each fake game."""
    from iemod_fetch.tra import component_names
    started = time.monotonic()
    for tp2 in tp2_files(mod_dir):
        with open(os.path.join(mod_dir, tp2), "rb") as fh:
            text = fh.read().decode("latin-1")
        ours = {c.number: c for c in parse_components(text)}
        listed, _late = run(weidu, mod_dir, ["--nogame", "--list-components", tp2, "0"])
        result.calls += 1
        theirs = listed_names(listed)
        read = _reader(mod_dir)
        try:
            named = {c.number: c.name for c in component_names(text, 0, read)}
        except Exception as exc:          # our reading failing is a finding
            named = {}
            result.names_differ.append({"tp2": tp2, "why": f"our names: {type(exc).__name__}"})
        for number, name in sorted(theirs.items()):
            if named.get(number) == name:
                result.names_same += 1
            else:
                result.names_differ.append({"tp2": tp2, "component": number,
                                            "why": "our name differs" if number in named
                                            else "we do not list it"})
        numbers = sorted(set(theirs) | set(ours))
        result.components += len(numbers)
        for game in GAMES:
            folder = os.path.join(scratch, game)
            shutil.rmtree(folder, ignore_errors=True)
            shutil.copytree(mod_dir, folder, symlinks=False)
            make_game(folder, game)
            open_up(folder)
            pristine = folder + ".pristine"           # what a run changed is put back from
            shutil.rmtree(pristine, ignore_errors=True)
            shutil.copytree(folder, pristine, symlinks=False)
            before = snapshot(folder)
            for number in numbers:
                if time.monotonic() > deadline:
                    result.why = "the job's time ran out during this mod"
                    break
                component = ours.get(number)
                mine = our_verdict(component, game) if component else (NOT_TRIED, "we do not read it")
                output, late = run(weidu, folder, ["--game", ".", "--no-exit-pause", "--noautoupdate",
                                                   "--language", "0", "--skip-at-view",
                                                   "--force-install", str(number), tp2])
                result.calls += 1
                said = weidu_verdict(output, Words().with_tra(_tra_texts(folder)), late)
                result.verdicts[f"{game}: {said[0]}"] += 1
                if component is None:
                    result.differ.append({"tp2": tp2, "component": number, "game": game,
                                          "why": "WeiDU lists it, we do not read it"})
                elif agree(mine[0], said[0]) == "differs":
                    result.differ.append({"tp2": tp2, "component": number, "game": game,
                                          "ours": mine[0], "weidu": said[0],
                                          "why": mine[1] or said[1]})
                restore(folder, pristine, before)
            shutil.rmtree(folder, ignore_errors=True)
            shutil.rmtree(pristine, ignore_errors=True)
    result.seconds += time.monotonic() - started
    return result


def _reader(root: str):
    cache: dict[str, list[str]] = {}

    def find(path: str):
        current = root
        for part in path.replace("\\", "/").split("/"):
            if part in ("", "."):
                continue
            try:
                names = cache.setdefault(current, os.listdir(current))
            except OSError:
                return None
            hit = next((n for n in names if n.lower() == part.lower()), None)
            if hit is None:
                return None
            current = os.path.join(current, hit)
        return current if os.path.isfile(current) else None

    def read(path: str):
        found = find(path)
        if found is None:
            return None
        with open(found, "rb") as fh:
            return fh.read().decode("latin-1")
    return read


def _tra_texts(folder: str) -> list[str]:
    """The mod's .tra files, for the words WeiDU may say in its language."""
    texts = []
    for dirpath, _dirs, files in os.walk(folder):
        for name in files:
            if name.lower().endswith(".tra") and len(texts) < 40:
                try:
                    with open(os.path.join(dirpath, name), "rb") as fh:
                        texts.append(fh.read(512 * 1024).decode("latin-1"))
                except OSError:
                    pass
    return texts


def cached(cache: dict, line: dict, judge: str) -> dict | None:
    """The result of the same mod at the same version, tried by the same
    code of ours - never its files."""
    hit = cache.get(line["mod"].lower())
    if hit and hit.get("version") == line.get("version") and hit.get("judge") == judge:
        return hit
    return None


def pick_cache(listing: dict, group: int) -> int | None:
    """The run whose `real-mods-cache-<group>` is the newest unexpired one
    made on main: each group is tried once a week, so the last run's own
    artifact is another group's, or none."""
    name = f"real-mods-cache-{group}"
    found = [a for a in listing.get("artifacts") or []
             if a.get("name") == name and not a.get("expired")
             and (a.get("workflow_run") or {}).get("head_branch") == "main"]
    if not found:
        return None
    return max(found, key=lambda a: a.get("created_at") or "")["workflow_run"]["id"]


# ---------------------------------------------------------------- the plans
def plan_steps(plan: dict) -> list[tuple[str, str, int, int]]:
    """(game, tp2, component, language) in the plan's order; language 0
    where the step names none."""
    return [(step["game"], step["tp2"], int(n), int(step.get("language", 0)))
            for step in plan["steps"] for n in step["components"]]


def try_plan(weidu: str, plan: dict, mods: dict[str, str], scratch: str,
             run=weidu_run) -> dict:
    """The plan in its order, one folder per game, each component's verdict -
    ours, with what WeiDU.log holds by then - against WeiDU's."""
    out = {"plan": plan["name"], "steps": 0, "same": 0, "differ": [], "not_tried": [],
           "verdicts": Counter()}
    folders: dict[str, str] = {}
    for game, tp2, number, language in plan_steps(plan):
        out["steps"] += 1
        mod = tp2.replace("\\", "/").split("/")[0].lower()
        if tp2_identity(mod) in LEFT_OUT:
            out["not_tried"].append({"tp2": tp2, "component": number, "game": game,
                                     "why": LEFT_OUT[tp2_identity(mod)]})
            continue
        folder = folders.get(game)
        if folder is None:
            folder = folders[game] = os.path.join(scratch, f"plan-{plan['name']}-{game}")
            shutil.rmtree(folder, ignore_errors=True)
            os.makedirs(folder)
            make_game(folder, game)
            open_up(folder)
        source = mods.get(mod)
        if source is None:
            out["not_tried"].append({"tp2": tp2, "component": number, "game": game,
                                     "why": "the mod could not be had"})
            continue
        if not os.path.isdir(os.path.join(folder, mod)):
            for name in os.listdir(source):
                src, dest = os.path.join(source, name), os.path.join(folder, name)
                if os.path.isdir(src):
                    shutil.copytree(src, dest, dirs_exist_ok=True)
                elif not os.path.exists(dest):
                    shutil.copy2(src, dest)
            open_up(folder)
        path = locate_tp2(folder, tp2)
        if path is None:
            out["not_tried"].append({"tp2": tp2, "component": number, "game": game,
                                     "why": "the tp2 is not in the mod as had"})
            continue
        with open(path, "rb") as fh:
            ours = {c.number: c for c in parse_components(fh.read().decode("latin-1"))}
        installed = _installed(folder)
        component = ours.get(number)
        mine = our_verdict(component, game, installed) if component else (NOT_TRIED, "")
        output, late = run(weidu, folder, ["--game", ".", "--no-exit-pause", "--noautoupdate",
                                           "--language", str(language), "--skip-at-view",
                                           "--force-install", str(number),
                                           os.path.relpath(path, folder)])
        said = weidu_verdict(output, Words().with_tra(_tra_texts(os.path.join(folder, mod))), late)
        out["verdicts"][said[0]] += 1
        verdict = agree(mine[0], said[0])
        if verdict == "same":
            out["same"] += 1
        elif verdict == "differs":
            out["differ"].append({"tp2": tp2, "component": number, "game": game,
                                  "ours": mine[0], "weidu": said[0], "why": mine[1] or said[1]})
        else:
            out["not_tried"].append({"tp2": tp2, "component": number, "game": game,
                                     "why": said[1] or mine[1]})
    for folder in folders.values():
        shutil.rmtree(folder, ignore_errors=True)
    out["verdicts"] = dict(out["verdicts"])
    return out


def locate_tp2(root: str, tp2: str) -> str | None:
    """A plan's tp2, as a path or by its mod's folder alone (`eefixpack`):
    the folder's own tp2, `setup-` or not."""
    if tp2.lower().endswith(".tp2"):
        return _find_ci(root, tp2)
    folder = _find_dir(root, tp2)
    if folder is None:
        return None
    want = tp2_identity(tp2)
    for name in sorted(os.listdir(folder)):
        if name.lower().endswith(".tp2") and tp2_identity(name) == want:
            return os.path.join(folder, name)
    return None


def _find_dir(root: str, name: str) -> str | None:
    try:
        hit = next((n for n in os.listdir(root) if n.lower() == name.lower()), None)
    except OSError:
        return None
    path = os.path.join(root, hit) if hit else None
    return path if path and os.path.isdir(path) else None


def _find_ci(root: str, rel: str) -> str | None:
    current = root
    for part in rel.replace("\\", "/").split("/"):
        try:
            hit = next((n for n in os.listdir(current) if n.lower() == part.lower()), None)
        except OSError:
            return None
        if hit is None:
            return None
        current = os.path.join(current, hit)
    return current if os.path.isfile(current) else None


def _installed(folder: str) -> set[tuple[str, int]]:
    path = os.path.join(folder, "WeiDU.log")
    found = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                match = re.match(r"^~([^~]+)~\s+#\d+\s+#(\d+)", line)
                if match:
                    found.add((tp2_identity(match.group(1)), int(match.group(2))))
    return found


# ---------------------------------------------------------------- the summary
_MD = re.compile(r"([\\`*_\[\]<>|#!~{}()])")


def md(text, limit: int = 160) -> str:
    """Text from third parties - a mod's name, its tp2's path, a server's
    word - as plain text in the summary's markdown, on one line, cut."""
    flat = " ".join(str(text).split())
    if len(flat) > limit:
        flat = flat[:limit - 1] + "…"
    return _MD.sub(r"\\\1", flat)



def summary(results: list[dict], census_lines: list[dict] | None = None) -> str:
    """The job's summary: counts, and each difference by name and number -
    nothing of a mod's files."""
    out = ["## Real mods against WeiDU 251, with no game (ADR-0094)", ""]
    if census_lines is not None:
        lines = [Line(**{k: v for k, v in ln.items() if k in Line.__dataclass_fields__})
                 for ln in census_lines]
        out += counted(lines, [r["mod"] for r in results if r.get("status") == "tried"])
        out.append("")
    mods = [r for r in results if "mod" in r]
    tried = [r for r in mods if r.get("status") in ("tried", "tp2 only")]
    out.append(f"Tried {len(tried)} of {len(mods)} mods of this job"
               f"{'; ' + str(len(mods) - len(tried)) + ' not tried, each named below' if len(mods) > len(tried) else ''}.")
    calls = sum(r.get("calls", 0) for r in mods)
    seconds = sum(r.get("seconds", 0.0) for r in mods)
    if calls:
        out.append(f"WeiDU calls: {calls}, {seconds / calls:.2f} s each on average.")
    totals: Counter = Counter()
    for r in mods:
        totals.update(r.get("verdicts", {}))
    if totals:
        out += ["", "| game: WeiDU's verdict | components |", "|---|---|"]
        out += [f"| {k} | {n} |" for k, n in sorted(totals.items())]
    differ = [(r["mod"], d) for r in mods for d in r.get("differ", [])]
    names = [(r["mod"], d) for r in mods for d in r.get("names_differ", [])]
    out += ["", f"Ours and WeiDU's verdict differ: {len(differ)}; names differ: {len(names)}."]
    for mod, d in differ[:200]:
        out.append(f"- {md(mod)} {md(d.get('tp2', ''))} #{md(d.get('component', '?'))} on "
                   f"{md(d.get('game', '?'))}: ours {md(d.get('ours', '-'))}, WeiDU "
                   f"{md(d.get('weidu', '-'))} ({md(d.get('why', ''))})")
    for mod, d in names[:200]:
        out.append(f"- name: {md(mod)} {md(d.get('tp2', ''))} #{md(d.get('component', '?'))}: "
                   f"{md(d['why'])}")
    for r in mods:
        if r.get("status") not in ("tried", "tp2 only"):
            out.append(f"- not tried: {md(r['mod'])}: {md(r.get('why', '?'))}")
    for plan in (r for r in results if "plan" in r):
        out += ["", (f"### Plan {md(plan['plan'])}: {plan['steps']} steps, {plan['same']} the same, "
                     f"{len(plan['differ'])} different, {len(plan['not_tried'])} not tried")]
        out += [f"- {md(d['tp2'])} #{d['component']} on {d['game']}: ours {d['ours']}, "
                f"WeiDU {d['weidu']} ({md(d['why'])})" for d in plan["differ"]]
        out += [f"- not tried: {md(d['tp2'])} #{d['component']} on {d['game']}: {md(d['why'])}"
                for d in plan["not_tried"]]
    out += ["", ("No game was used: a component accepted by its condition then failing "
                 "is the missing game's files, not the mod. IEX and EEex are not started: "
                 "only what WeiDU does is tried.")]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- the command
def _client(token: str | None):
    from iemod_fetch.net import HttpClient
    return HttpClient(token=token, max_bytes=MAX_BYTES, retries=2)


def _resolver(client):
    from iemod_fetch.manifest import ModSource
    from iemod_fetch.resolvers import GitHubResolver, LandingPageResolver
    github, landing = GitHubResolver(client), LandingPageResolver(client)

    def resolve(entry):
        repo = entry.github
        if repo:
            got = github.resolve(ModSource(key=entry.tp2, name=entry.name, github=repo))
        else:
            url = next(u for u in entry.urls if not never_read(u))
            got = landing.resolve(ModSource(key=entry.tp2, name=entry.name, url=url))
        if not got.ok:
            raise RuntimeError(got.reason or "no candidate")
        return got.candidate.url, got.candidate.version or "", repo or ""
    return resolve


def _size_of(client):
    def size(url):
        try:
            with client.open(url, method="HEAD", timeout=20) as resp:
                length = resp.headers.get("Content-Length")
                return int(length) if length and length.isdigit() else None
        except Exception:
            return None
    return size


def _download(client, line: dict, scratch: str) -> tuple[str | None, str, str]:
    """(the mod's folder, sha256, why) - downloaded, checked and unpacked;
    over the size cap, the tp2s and their languages of its git repository."""
    from iemod_fetch.archives import safe_extract
    from iemod_fetch.errors import TooLarge
    dest = os.path.join(scratch, "mod")
    shutil.rmtree(dest, ignore_errors=True)
    archive = os.path.join(scratch, "mod.archive")
    try:
        got = client.download(line["url"], archive)
    except TooLarge:
        if not line.get("repo"):
            return None, "", f"over {MAX_BYTES // 2**20} MB, and no git repository for its tp2"
        return _tp2_only(line, dest), "", "tp2 only"
    except Exception as exc:
        return None, "", f"not downloaded: {str(exc).splitlines()[0][:160]}"
    try:
        safe_extract(archive, dest)
    except Exception as exc:
        return None, got.sha256, f"not unpacked: {str(exc).splitlines()[0][:160]}"
    finally:
        if os.path.exists(archive):
            os.remove(archive)
    return dest, got.sha256, ""


def _tp2_only(line: dict, dest: str) -> str | None:
    """The tp2s, tph/tpa and .tra of the repository at the version, nothing else."""
    url = f"https://github.com/{line['repo']}.git"
    env = {"PATH": "/usr/bin:/bin", "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1",
           "HOME": tempfile.gettempdir()}
    steps = [["git", "-c", "core.symlinks=false", "clone", "--depth", "1", "--filter=blob:none",
              "--no-checkout", *(["--branch", line["version"]] if line.get("version") else []),
              url, dest],
             ["git", "-C", dest, "sparse-checkout", "set", "--no-cone",
              "*.tp2", "*.tph", "*.tpa", "*.tra"],
             ["git", "-C", dest, "checkout"]]
    for step in steps:
        if subprocess.run(step, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          timeout=300, check=False).returncode:
            return None
    shutil.rmtree(os.path.join(dest, ".git"), ignore_errors=True)
    return dest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("census")
    c.add_argument("--data-dir", default=os.environ.get("IEMOD_DATA_DIR", ""))
    c.add_argument("--out", required=True)
    t = sub.add_parser("test")
    t.add_argument("--census", required=True)
    t.add_argument("--weidu", required=True)
    t.add_argument("--plans")
    t.add_argument("--group", type=int)
    t.add_argument("--of", type=int)
    t.add_argument("--cache")
    t.add_argument("--out", required=True)
    t.add_argument("--minutes", type=float, default=300)
    t.add_argument("--isolate", metavar="USER",
                   help="run WeiDU as USER, with no network (sudo, unshare, setpriv)")
    t.add_argument("--scratch", help="where the mods and fake games go (outside the job's home)")
    k = sub.add_parser("pick-cache", help="the run of a group's newest cache, from the "
                                          "artifacts' listing on standard input")
    k.add_argument("--group", type=int, required=True)
    s = sub.add_parser("summary")
    s.add_argument("results", nargs="+")
    s.add_argument("--census")
    args = parser.parse_args(argv)

    if args.command == "census":
        client = _client(os.environ.get("GITHUB_TOKEN") or None)
        entries, skipped = catalogue_entries(args.data_dir)
        lines = census(entries, _resolver(client), _size_of(client), Polite(client))
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump({"skipped by the loader": skipped,
                       "mods": [ln.to_json() for ln in lines]}, fh, indent=1)
        print("\n".join(counted(lines)))
        return 0

    if args.command == "pick-cache":
        run_id = pick_cache(json.load(sys.stdin), args.group)
        if run_id:
            print(run_id)
        return 0

    if args.command == "summary":
        results = []
        for path in args.results:
            with open(path, encoding="utf-8") as fh:
                results += json.load(fh)
        census_lines = None
        if args.census:
            with open(args.census, encoding="utf-8") as fh:
                census_lines = json.load(fh)["mods"]
        print(summary(results, census_lines), end="")
        return 0

    # test: no token from here on - WeiDU runs third parties' code
    for name in ("GITHUB_TOKEN", "GH_TOKEN", "ACTIONS_RUNTIME_TOKEN", "ACTIONS_ID_TOKEN_REQUEST_TOKEN"):
        os.environ.pop(name, None)
    with open(args.census, encoding="utf-8") as fh:
        lines = [ln for ln in json.load(fh)["mods"] if not ln.get("why")]
    deadline = time.monotonic() + args.minutes * 60
    cache = {}
    if args.cache and os.path.exists(args.cache):
        with open(args.cache, encoding="utf-8") as fh:
            cache = json.load(fh)
    judge = judge_version()
    client = _client(None)
    global ISOLATE  # noqa: PLW0603 - one setting for the whole run, read by weidu_run
    ISOLATE = args.isolate
    if ISOLATE:
        os.umask(0)                     # what the job makes, WeiDU's user may change
    scratch = tempfile.mkdtemp(prefix="real-mods-", dir=args.scratch)
    if ISOLATE:
        os.chmod(scratch, 0o777)  # noqa: S103 - WeiDU's own user writes in it
    results: list[dict] = []
    try:
        if args.plans:
            with open(args.plans, encoding="utf-8") as fh:
                plans = json.load(fh)
            wanted = {s["tp2"].replace("\\", "/").split("/")[0].lower()
                      for p in plans for s in p["steps"]}
            by_mod = {ln["mod"].lower(): ln for ln in lines}
            had: dict[str, str] = {}
            for mod in sorted(wanted):
                line = by_mod.get(mod)
                if line is None:
                    results.append({"mod": mod, "status": "not tried",
                                    "why": "not in the census, or not to be tried"})
                    continue
                folder, sha, why = _download(client, line, os.path.join(scratch, mod))
                if folder:
                    had[mod] = folder
                results.append({"mod": mod, "version": line.get("version", ""), "sha256": sha,
                                "status": "had" if folder else "not tried", "why": why})
            for plan in plans:
                results.append(try_plan(args.weidu, plan, had, scratch))
        else:
            mine = [ln for ln in lines if group_of(ln["mod"], args.of) == args.group]
            for line in mine:
                if time.monotonic() > deadline:
                    results.append({"mod": line["mod"], "status": "not tried",
                                    "why": "the job's time ran out before it"})
                    continue
                hit = cached(cache, line, judge)
                if hit:
                    results.append(dict(hit, status=hit.get("status", "tried")))
                    continue
                folder, sha, why = _download(client, line, scratch)
                result = ModResult(mod=line["mod"], version=line.get("version", ""), sha256=sha)
                if folder is None:
                    result.status, result.why = "not tried", why
                else:
                    try_mod(args.weidu, folder, scratch, result, deadline=deadline)
                    result.status = "tp2 only" if why == "tp2 only" else "tried"
                    shutil.rmtree(folder, ignore_errors=True)   # before the next
                record = dict(result.to_json(), judge=judge)
                results.append(record)
                if result.status != "not tried":
                    cache[line["mod"].lower()] = record
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1, default=dict)
    if args.cache:
        with open(args.cache, "w", encoding="utf-8") as fh:
            json.dump(cache, fh, indent=1, default=dict)
    return 0


if __name__ == "__main__":
    sys.exit(main())
