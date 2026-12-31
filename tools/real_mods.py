#!/usr/bin/env python3
"""
The real mods against the real WeiDU (ADR-0094), on game folders with no game.

    python3 tools/real_mods.py census --out census.json
    python3 tools/real_mods.py prior --group K --out DIR        (actions: read)
    python3 tools/real_mods.py test --census census.json --weidu WEIDU
        (--plans plans.json | --group K --of N) [--prior cache.json]
        --out results.json --cache-out cache.json [--minutes M]
    python3 tools/real_mods.py summary results.json... [--census census.json]

`census` reads the catalogue the program uses (no manifest: what the wizard
does) and resolves each mod as a download would - its source, version, size
and ETag - downloading nothing. Every mod gets a line: where it comes from, or
why it cannot be tried here ("tried N of M" is counted from it).

`test` takes one group, or the plans: each mod downloaded - one ask at a time
per host, its robots.txt read, our own name said - checked and unpacked by
the program's own extractor, then handed READ-ONLY to a container thrown away
after it (`box`): no network, a read-only root, no capability, no new
privilege, user nobody, limits on processes, memory, CPU and time, the work
in a tmpfs. Inside, for each tp2, on a BG:EE, a BG2:EE and an EET folder that
hold no game (WeiDU's marker, a chitin.key that lists the game's area so
that WeiDU knows it, and an empty dialog.tlk), WeiDU told the language:

  * our names against `weidu --nogame --list-components`, byte for byte;
  * our verdict (simulate._check, the tp2 read as the program reads it)
    against what WeiDU 251 does with the component alone: `SKIPPING` or
    "fails its requirements" is refused, ABORT is refused by the mod itself,
    `Installing` is accepted by its condition - an error after it is the
    missing game's files, never "the mod is broken" - and anything before
    the condition is "not tried".

The job never reads a file WeiDU wrote: the container's one answer is a JSON
on its standard output, cut at a size, and taken as untrusted - its shape
checked, every string cut and escaped where it is shown.

Nothing of a mod is kept: names, numbers, versions, sha256, one line of why.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import zipfile
from collections import Counter
from collections.abc import Callable, Collection, Iterable

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from iemod_fetch.naming import normalize_key  # noqa: E402
from iemod_fetch.results import Words  # noqa: E402
from iemod_fetch.predicates import State, evaluate  # noqa: E402
from iemod_fetch.simulate import _check  # noqa: E402
from iemod_fetch.tp2 import Tp2Component, parse_components, tp2_identity  # noqa: E402

GAMES = ("BGEE", "BG2EE", "EET")
EE_GAMES = {"bgee", "bg2ee", "eet", "sod"}          # a fake game for each
OTHER_EE = {"iwdee", "pstee"}                         # EE, but no fake game here
MAX_BYTES = 300 * 1024 * 1024
# a plan's mods, downloaded once for the plan: HPS Portraits, in the native Linux
# preset, is 772 MB. Measured without it: the preset's 14 other mods are 707 MB
# of archives, 855 MB unpacked, the plan 75 s in its box
PLAN_MAX_BYTES = 1024 * 1024 * 1024
# a plan's mods, unpacked, once for each game a plan has them on - the box copies
# them so - in its 6 GB tmpfs; each plan counted alone
PLAN_TOTAL_BYTES = 5 * 1024 * 1024 * 1024
# the plans' downloads end this long before the job's time: the boxes need it
PLAN_BOX_RESERVE = 30 * 60
CALL_TIMEOUT = 60                                     # one WeiDU call
CALL_OUTPUT = 1024 * 1024                             # what one call may say
BOX_OUTPUT = 8 * 1024 * 1024                          # what one container may answer
BOX_MINUTES = 40                                      # one mod, from outside
# the image the container runs, fixed by its digest (python 3.14 slim)
IMAGE = ("python:3.14-slim@sha256:"
         "6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0")
# domains this job never reads, with every subdomain, at every redirect
NEVER = ("gibberlings3.net", "nexusmods.com", "shsforums.net")
# mods left out by name, and why (the owner's call, ADR-0094)
LEFT_OUT = {"bggo": "left out, waiting for the owner"}
PAUSE = 1.0                                           # seconds between two asks of a host
AGENT = "iemod-fetch-real-mods (+https://github.com/gsamuele78/iemod-fetch; ADR-0094)"
# hosts of the forges: an archive or an API answer, not a site to crawl; their
# mods are spread over the groups by name, a site's all in one group
FORGES = ("github.com", "api.github.com", "codeload.github.com",
          "objects.githubusercontent.com", "release-assets.githubusercontent.com",
          "gitlab.com")
WORKFLOW = ".github/workflows/real-mods.yml"
# the code our verdict comes from: a mod tried with another of it is tried
# again. Every module of the project real_mods.py judges with, and theirs
# (tests/test_real_mods.py finds them from the imports), and the box's image
JUDGE = tuple(f"iemod_fetch/{m}.py" for m in (
    "errors", "langcodes", "languages", "naming", "predicates", "prompts", "results",
    "simulate", "tp2", "tra", "weidu", "weidu_lex")) + (
    "tools/real_mods.py", "tools/real_mods.Dockerfile")

# ---------------------------------------------------------------- verdicts
REFUSED, ACCEPTED, DECIDES, NOT_TRIED = "refused", "accepted", "WeiDU decides", "not tried"
ACCEPTED_THEN_ERROR = "accepted, then an error with no game files"
ABORTED = "refused by the mod itself (ABORT)"
REQUIREMENTS = "skipped for its requirements"
NOT_OFFERED = "WeiDU does not offer it (DEPRECATED)"
FAILED = "refused by the mod itself (FAIL)"
VERDICTS = (REFUSED, ACCEPTED, ACCEPTED_THEN_ERROR, ABORTED, REQUIREMENTS, NOT_OFFERED,
            DECIDES, NOT_TRIED, FAILED)
_SKIPPING = re.compile(r"^SKIPPING: \[", re.MULTILINE)
_REQUIREMENTS = re.compile(r"^Skipping \[.*\] because it fails its requirements\.", re.MULTILINE)
_ABORT = re.compile(r"^(?:ABORT:|.*\bbecause it was aborted\.)", re.MULTILINE)
_FAILURE = re.compile(r'^ERROR: Failure\("(?P<text>.*)"\)\s*$', re.MULTILINE)
_FAIL_TEXT = re.compile(r'\bFAIL\s+(?:~([^~]*)~|"([^"]*)")', re.IGNORECASE)
_LIST_LINE = re.compile(r"^~(?P<tp2>[^~]+)~\s+#(?P<lang>\d+)\s+#(?P<comp>-?\d+)\s+//\s?(?P<text>.*)$",
                        re.MULTILINE)
_REQUIRE_FILE = re.compile(r"^\s*REQUIRE_FILE\b", re.IGNORECASE | re.MULTILINE)
# what a condition reads of the game itself, which a folder with no game lacks
_GAME_READS = re.compile(r"\b(?:FILE_EXISTS_IN_GAME|FILE_EXISTS|FILE_CONTAINS(?:_EVALUATED)?|"
                         r"RESOURCE_CONTAINS|GAME_INCLUDES|DIRECTORY_EXISTS|FILE_SIZE|FILE_MD5|"
                         r"VALID_SCRIPT_TRIGGERS|VALID_SCRIPT_ACTIONS)\b",
                         re.IGNORECASE)
_STOPS = re.compile(r"\b(?:FAIL|ABORT)\b")
_WORDS = re.compile(r"~[^~]*~|\"[^\"]*\"")
_IF = re.compile(r"\b(?:ACTION_IF|PATCH_IF)\b", re.IGNORECASE)
_BEGIN = re.compile(r"\bBEGIN\b", re.IGNORECASE)
_OPENS = re.compile(r"\b(?:BEGIN|LAF|LPF|LAUNCH_ACTION_FUNCTION|LAUNCH_PATCH_FUNCTION|ACTION_TRY|"
                    r"PATCH_TRY|ACTION_MATCH|PATCH_MATCH)\b|\bEND\b", re.IGNORECASE)
_ELSE = re.compile(r"\s*ELSE\s+BEGIN\b", re.IGNORECASE)
_NEGATED = re.compile(r"(?:\bNOT\b|!)[\s(]*$", re.IGNORECASE)
_SUBCOMPONENT = re.compile(r"^\s*(?:FORCED_)?SUBCOMPONENT\s+(@-?\d+|~[^~]*~|\"[^\"]*\")",
                           re.IGNORECASE | re.MULTILINE)
_REQUIRE_PREDICATE = re.compile(r"^\s*REQUIRE_PREDICATE\b", re.IGNORECASE | re.MULTILINE)


def _blanked(text: str) -> str:
    """The text with no comments, and every string's words blanked - the
    same length, so what is found in one is where it is in the other."""
    from iemod_fetch.tp2 import strip_comments
    return _WORDS.sub(lambda m: m.group(0)[0] + " " * (len(m.group(0)) - 2) + m.group(0)[-1],
                      strip_comments(text))


def _block_end(clean: str, at: int) -> int:
    """Where the block opened just before `at` ends, after its END."""
    depth = 1
    for found in _OPENS.finditer(clean, at):
        depth += -1 if found.group(0).upper() == "END" else 1
        if depth == 0:
            return found.end()
    return len(clean)


def _parenthesised(clean: str, at: int) -> str:
    """From `at`: the condition in parentheses, all of it, else the line."""
    ahead = at
    while ahead < len(clean) and clean[ahead].isspace():
        ahead += 1
    if ahead >= len(clean) or clean[ahead] != "(":
        end = clean.find("\n", at)
        return clean[at:end if end >= 0 else len(clean)]
    at, depth = ahead, 0
    for i in range(at, len(clean)):
        depth += {"(": 1, ")": -1}.get(clean[i], 0)
        if depth == 0:
            return clean[at:i + 1]
    return clean[at:]


def _predicates(clean: str) -> list[str]:
    """A component's REQUIRE_PREDICATEs."""
    return [_parenthesised(clean, m.end()) for m in _REQUIRE_PREDICATE.finditer(clean)]


def _stops_on_the_game(text: str) -> bool:
    """Whether an ACTION_IF or PATCH_IF that reads the game FAILs or ABORTs
    in a folder with none of its files: on a file missing, or in the ELSE of a
    file there. A stop the check does not hold, or one on a file being there,
    does not."""
    clean = _blanked(text)
    for found in _IF.finditer(clean):
        begin = _BEGIN.search(clean, found.end())
        if not begin:
            continue
        condition = clean[found.end():begin.start()]
        reads = list(_GAME_READS.finditer(condition))
        if not reads:
            continue
        end = _block_end(clean, begin.end())
        body = clean[begin.end():end]
        otherwise = ""
        if (also := _ELSE.match(clean, end)) is not None:
            otherwise = clean[also.end():_block_end(clean, also.end())]
        negated = [bool(_NEGATED.search(condition[:r.start()])) for r in reads]
        if (_STOPS.search(body) and any(negated)) or \
                (_STOPS.search(otherwise) and not all(negated)):
            return True
    return False


def game_readers(text: str) -> set[int]:
    """The components of a tp2 whose fate on a real game only WeiDU knows:
    a REQUIRE_FILE, a REQUIRE_PREDICATE that reads the game - its own, or one
    of its SUBCOMPONENT group's, which holds for the group - its SUBCOMPONENT's
    own condition on the game, a stop of its own
    on the game (_stops_on_the_game), or one in the tp2's ALWAYS, which runs
    before each."""
    chunks = _chunks(text)
    if _stops_on_the_game(_always(text)):
        return set(chunks)
    out: set[int] = set()
    groups: dict[int, str] = {}
    reading: set[str] = set()
    for number, chunk in chunks.items():
        clean = _blanked(chunk)
        tag = _SUBCOMPONENT.search(clean)
        if tag is not None:
            groups[number] = _SUBCOMPONENT.search(chunk).group(1).lower()
        if any(_GAME_READS.search(p) for p in _predicates(clean)):
            out.add(number)
            if tag is not None:
                reading.add(groups[number])
        elif (tag is not None and _GAME_READS.search(_parenthesised(clean, tag.end()))) \
                or _REQUIRE_FILE.search(chunk) or _stops_on_the_game(chunk):
            out.add(number)
    return out | {n for n, tag in groups.items() if tag in reading}


def _always(text: str) -> str:
    """The tp2's ALWAYS block, to its first component."""
    from iemod_fetch.tp2 import _COMPONENT_START
    found = re.search(r"^\s*ALWAYS\b", text, re.IGNORECASE | re.MULTILINE)
    if not found:
        return ""
    start = _COMPONENT_START.search(text, found.end())
    return text[found.start():start.start() if start else len(text)]


def labels_of(tp2: str, components: Iterable[Tp2Component]) -> dict[tuple[str, str], int]:
    """A tp2's LABELs, as the simulator keys them: (mod, label) -> number."""
    mod = tp2_identity(tp2)
    return {(mod, c.label.lower()): c.number for c in components if c.label}


def our_verdict(component: Tp2Component, game: str,
                installed: Iterable[tuple[str, int]] = (), reads_files: bool = False,
                labels: dict[tuple[str, str], int] | None = None) -> tuple[str, str]:
    """(refused / accepted / WeiDU decides, our reason) - the program's own
    check of a component on `game`, with `installed` already in and the
    tp2's `labels`. A REQUIRE_FILE, which we do not read, leaves it to WeiDU."""
    refusal = _check(component, game, set(installed), labels or {})
    if refusal:
        return REFUSED, refusal[0]
    state = State(game, set(installed), labels or {}, tp2_identity)
    # and its SUBCOMPONENT group's first, which WeiDU asks of it too
    own = [component, *([component.leader] if component.leader is not None else [])]
    if any(evaluate(condition, state) is None for one in own for condition in one.conditions):
        return DECIDES, "a condition whose value is not known here, which only WeiDU works out"
    if any(one.unread for one in own) or reads_files:
        return DECIDES, ("a file it needs, which only WeiDU looks for" if reads_files else
                         f"{sum(one.unread for one in own)} condition(s) only WeiDU can read")
    return ACCEPTED, ""


def weidu_verdict(output: str, words: Words | None = None,
                  timed_out: bool = False, mod_says: Collection[str] = ()) -> tuple[str, str]:
    """What WeiDU did with one component, from its output - in our words,
    never its lines. A failure whose text is one of the mod's own strings
    (`mod_says`, in its language) is the mod's FAIL: its own refusal, not the
    missing game's files."""
    words = words or Words()
    if timed_out:
        return NOT_TRIED, f"WeiDU did not finish in {CALL_TIMEOUT} s"
    if _SKIPPING.search(output):
        return REFUSED, "WeiDU skipped it (its condition is false)"
    if _REQUIREMENTS.search(output):
        return REQUIREMENTS, "WeiDU skipped it: it fails its requirements"
    starts = [line for line in output.splitlines()
              if any(line.startswith(f"{w} [") for w in words.installing)]
    if not starts:
        if "PARSE ERROR" in output or "Parse error" in output:
            return NOT_TRIED, "WeiDU could not parse the tp2"
        return NOT_TRIED, "WeiDU stopped before the component's condition"
    if _ABORT.search(output):
        return ABORTED, "the component aborted itself"
    if any(m["text"].strip() in mod_says for m in _FAILURE.finditer(output)):
        return FAILED, "the component failed itself, with its own words"
    if any(w in output for w in words.ok + words.warnings):
        return ACCEPTED, "WeiDU installed it, with no game files"
    return ACCEPTED_THEN_ERROR, "accepted by its condition; then an error with no game files"


_ACCEPTED = {ACCEPTED, ACCEPTED_THEN_ERROR}
_REFUSED = {REFUSED, ABORTED, REQUIREMENTS, FAILED}
# our verdict against WeiDU's, as classes: an error after acceptance - there is
# no game here - is accepted
OURS_CLASSES = ("accepted", "refused", "decides", "unread")
WEIDU_CLASSES = ("accepted", "refused", "no answer")


def pair_of(ours: str | None, theirs: str) -> str:
    """Our verdict and WeiDU's as classes; None for ours: a component WeiDU
    lists and we do not read."""
    mine = ("unread" if ours is None else "decides" if ours == DECIDES
            else "refused" if ours in _REFUSED else "accepted")
    said = ("accepted" if theirs in _ACCEPTED else "refused" if theirs in _REFUSED
            else "no answer")
    return f"{mine}|{said}"


def agree(ours: str, theirs: str) -> str | None:
    """"same", "differs", or None when nothing can be said (not tried, not
    offered, or ours leaves it to WeiDU)."""
    if ours == DECIDES or theirs in (NOT_TRIED, NOT_OFFERED, DECIDES):
        return None
    return "same" if (ours in _ACCEPTED) == (theirs in _ACCEPTED) else "differs"


# ---------------------------------------------------------------- small pure parts
def host_of(url: str) -> str:
    return (urllib.parse.urlsplit(url).hostname or "").rstrip(".").lower()


def never_read(url: str) -> bool:
    """A host this job never reads: the domain or any of its subdomains."""
    host = host_of(url)
    return any(host == d or host.endswith("." + d) for d in NEVER)


def group_of(line: dict | str, groups: int) -> int:
    """A mod's group, the same every week. A site's mods all go in one group
    - two jobs never ask one site at once; a forge's are spread by name."""
    if isinstance(line, str):
        key = line.lower()
    else:
        host = host_of(line.get("url") or "")
        key = (line.get("mod") or "").lower() if host in FORGES or not host else host
    return int(hashlib.sha256(key.encode()).hexdigest(), 16) % groups


def judge_version(root: str = ROOT) -> str:
    digest = hashlib.sha256()
    for rel in JUDGE:
        try:
            with open(os.path.join(root, rel), "rb") as fh:
                digest.update(fh.read())
        except OSError:
            digest.update(rel.encode())
    return digest.hexdigest()[:12]


def games_kind(games: Iterable[str]) -> str:
    said = {g.lower() for g in games}
    if not said:
        return "no game said"
    if said & EE_GAMES:
        return "EE"
    if said & OTHER_EE:
        return "IWDEE/PSTEE only"
    return "classic only"


def listed_names(output: str) -> dict[int, str]:
    return {int(m["comp"]): m["text"].rstrip("\r") for m in _LIST_LINE.finditer(output)}


def github_archive(url: str) -> str:
    """An archive of GitHub's anonymous API (`api.github.com/repos/O/R/
    zipball/REF`) as github.com serves it: the API allows 60 an hour."""
    found = re.match(r"^https://api\.github\.com/repos/([^/]+/[^/]+)/zipball/(.+)$", url)
    if not found:
        return url
    repo, ref = found.groups()
    if re.fullmatch(r"[0-9a-f]{40}", ref):
        return f"https://github.com/{repo}/archive/{ref}.zip"
    return f"https://github.com/{repo}/archive/refs/tags/{ref}.zip"


_MD = re.compile(r"([\\`*_\[\]<>|#!~{}()])")


def md(text, limit: int = 160) -> str:
    """Text from third parties as plain text in markdown, on one line, cut."""
    flat = " ".join(_clean(str(text)).split())
    if len(flat) > limit:
        flat = flat[:limit - 1] + "…"
    return _MD.sub(r"\\\1", flat)


def cache_key(line: dict, judge: str) -> str:
    """What must be the same for a result to stand: the file (its address,
    its ETag or size) and our code."""
    return "|".join([line.get("url", ""), str(line.get("etag") or line.get("size") or ""), judge])


# ---------------------------------------------------------------- untrusted answers
_STR = 300


# C0 and C1 controls but a tab and a newline, DEL, and the marks that turn
# text around (U+061C, U+200E/F, U+202A-E, U+2066-9)
_CONTROLS = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e"
                       "\u2066-\u2069]")


def _clean(text: str) -> str:
    """What can be written as UTF-8 and shown as it reads: a lone surrogate
    (\\ud800) becomes '?'; controls and direction marks are dropped."""
    return _CONTROLS.sub("", text.encode("utf-8", "replace").decode("utf-8"))


def _s(value, limit: int = _STR) -> str:
    return _clean(str(value)[:limit]) if isinstance(value, (str, int)) else ""


def _n(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and \
        -10**9 < value < 10**9 else 0


def valid_box(answer) -> dict:
    """The container's answer, as untrusted as the mod it ran: only the
    fields this tool writes, of their type, cut; anything else dropped."""
    if not isinstance(answer, dict):
        raise ValueError("the container answered no object")
    out = {"components": _n(answer.get("components")), "calls": _n(answer.get("calls")),
           "names_same": _n(answer.get("names_same")),
           "seconds": float(answer["seconds"]) if isinstance(answer.get("seconds"), (int, float))
           and 0 <= answer["seconds"] < 10**6 else 0.0}
    verdicts = answer.get("verdicts") if isinstance(answer.get("verdicts"), dict) else {}
    out["verdicts"] = {}
    for key, n in list(verdicts.items())[:64]:
        game, _, said = _s(key, 80).partition(": ")
        if game in GAMES and said in VERDICTS:
            out["verdicts"][f"{game}: {said}"] = _n(n)
    mine = answer.get("ours") if isinstance(answer.get("ours"), dict) else {}
    out["ours"] = {}
    for key, n in list(mine.items())[:64]:
        game, _, said = _s(key, 80).partition(": ")
        if game in GAMES and said in VERDICTS:
            out["ours"][f"{game}: {said}"] = _n(n)
    for name in ("differ", "names_differ", "not_tried"):
        items = answer.get(name) if isinstance(answer.get(name), list) else []
        out[name] = [{k: (_n(v) if k == "component" else _s(v))
                      for k, v in item.items()
                      if k in ("tp2", "component", "game", "ours", "weidu", "why")}
                     for item in items[:2000] if isinstance(item, dict)]
    pairs = answer.get("pairs") if isinstance(answer.get("pairs"), dict) else {}
    known = {f"{o}|{w}" for o in OURS_CLASSES for w in WEIDU_CLASSES}
    out["pairs"] = {k: _n(n) for k, n in list(pairs.items())[:16] if k in known}
    by_tp2 = answer.get("by_tp2") if isinstance(answer.get("by_tp2"), dict) else {}
    if len(by_tp2) > 20000:
        raise ValueError(f"{len(by_tp2)} tp2s")
    out["by_tp2"] = {_s(tp2): {k: _n(n) for k, n in list(cells.items())[:16] if k in known}
                     for tp2, cells in by_tp2.items() if isinstance(cells, dict)}
    for name in ("steps", "same", "compared"):
        if name in answer:
            out[name] = _n(answer[name])
    if isinstance(answer.get("lang"), str) and _LANG.match(answer["lang"]):
        out["lang"] = answer["lang"]
    if isinstance(answer.get("strings_in"), dict):
        out["strings_in"] = {game: [each for each in langs[:8]
                                    if isinstance(each, str) and _LANG.match(each)]
                             for game, langs in answer["strings_in"].items()
                             if game in GAMES and isinstance(langs, list)}
    if "error" in answer:
        out["error"] = _s(answer["error"])
    _counts_can_be(out)
    return out


def _counts_can_be(out: dict) -> None:
    """Counts our box cannot give, refused: a negative one, answered pairs
    that are not the components compared, more pairs than verdicts, a tp2's
    pairs that are not the mod's."""
    counts = [*out["verdicts"].values(), *out["ours"].values(), *out["pairs"].values(),
              *(n for cells in out["by_tp2"].values() for n in cells.values()),
              out.get("compared", 0)]
    if any(n < 0 for n in counts):
        raise ValueError("a negative count")
    if out["pairs"]:
        answered = sum(n for k, n in out["pairs"].items() if _answered(k))
        if answered != out.get("compared", 0):
            raise ValueError(f"{answered} pairs answered, {out.get('compared', 0)} compared")
        if sum(out["pairs"].values()) > sum(out["verdicts"].values()):
            raise ValueError("more pairs of verdicts than WeiDU's verdicts")
        said: Counter = Counter()
        for key, n in out["verdicts"].items():
            said[pair_of(ACCEPTED, key.partition(": ")[2]).partition("|")[2]] += n
        paired: Counter = Counter()
        for key, n in out["pairs"].items():
            paired[key.partition("|")[2]] += n
        if any(paired[c] != said[c] for c in ("accepted", "refused")) or \
                paired["no answer"] > said["no answer"]:
            raise ValueError("the pairs are not WeiDU's verdicts, class by class")
        if not out["by_tp2"]:
            raise ValueError("pairs without their tp2s")
    if out["by_tp2"]:
        summed: Counter = Counter()
        for cells in out["by_tp2"].values():
            summed.update(cells)
        if {k: n for k, n in summed.items() if n} != {k: n for k, n in out["pairs"].items() if n}:
            raise ValueError("the tp2s' pairs are not the mod's")


def _answered(pair: str) -> bool:
    ours, _, theirs = pair.partition("|")
    return ours in ("accepted", "refused") and theirs != "no answer"


def _plan_fields(record: dict) -> dict:
    """A plan's own fields, checked as the rest: its list's length, the mods
    it could not have, the plans' mods' room."""
    out: dict = {}
    if "group" in record:
        out["group"] = _n(record["group"])
    if "listed" in record:
        out["listed"] = _n(record["listed"])
    if "unpacked_mb" in record:
        out["unpacked_mb"] = _n(record["unpacked_mb"])
    if isinstance(record.get("sources"), list):
        out["sources"] = [{"mod": _s(m.get("mod")), "url": _s(m.get("url"))}
                          | ({"how": _s(m["how"])} if m.get("how") else {})
                          for m in record["sources"][:200] if isinstance(m, dict)]
    if record.get("list"):
        out["list"] = _s(record["list"], 64)
    if isinstance(record.get("mods"), list):
        out["mods"] = [{k: _s(m.get(k)) for k in ("mod", "status", "url", "why") if k in m}
                       for m in record["mods"][:500] if isinstance(m, dict)]
    if isinstance(record.get("missing"), list):
        out["missing"] = [{"mod": _s(m.get("mod")), "why": _s(m.get("why"))}
                          for m in record["missing"][:200] if isinstance(m, dict)]
    return out


def valid_cache(value, refused: list[str] | None = None) -> dict:
    """A cache artifact of an earlier run, checked as the container's answer:
    a mod's name to its result, nothing else."""
    if not isinstance(value, dict):
        return {}
    out = {}
    for mod, record in list(value.items())[:20000]:
        if not isinstance(mod, str) or not isinstance(record, dict):
            continue
        try:
            clean = valid_box(record)
        except ValueError as exc:   # this record, not the whole cache - named
            if refused is not None:
                refused.append(f"{_s(record.get('mod') or mod, 100)}: its counts cannot be: {exc}")
            continue
        clean.update({k: _s(record.get(k)) for k in ("mod", "version", "sha256", "status",
                                                      "key", "judge", "url", "repo", "commit",
                                                      "date")})
        if "group" in record:
            clean["group"] = _n(record["group"])
        out[mod[:_STR]] = clean
    return out


# ---------------------------------------------------------------- an earlier run's cache
def pick_cache(listing: dict, group: int, repository_id: int,
               run_of: Callable[[int], dict | None]) -> int | None:
    """The run whose `real-mods-cache-<group>` is the newest one to trust:
    unexpired, made in this repository - not a fork's branch named main - by
    real-mods.yml on a schedule or by hand."""
    return next(iter(trusted_caches(listing, group, repository_id, run_of)), None)


def trusted_caches(listing: dict, group: int, repository_id: int,
                   run_of: Callable[[int], dict | None]):
    """The runs whose cache can be trusted, as pick_cache judges, newest first."""
    name = f"real-mods-cache-{group}"
    found = [a for a in listing.get("artifacts") or []
             if a.get("name") == name and not a.get("expired")
             and (a.get("workflow_run") or {}).get("head_branch") == "main"
             and (a.get("workflow_run") or {}).get("head_repository_id") == repository_id
             and (a.get("workflow_run") or {}).get("repository_id") == repository_id]
    for item in sorted(found, key=lambda a: a.get("created_at") or "", reverse=True):
        run = run_of(item["workflow_run"]["id"]) or {}
        if (run.get("path") == WORKFLOW and run.get("event") in ("schedule", "workflow_dispatch")
                and (run.get("head_repository") or {}).get("id") == repository_id):
            yield item["workflow_run"]["id"]


# ---------------------------------------------------------------- a polite client
class Polite:
    """One ask at a time per host, a pause between two, robots.txt read with
    our name, a host that refused (403, 429) not asked again in the run."""

    def __init__(self, fetch_robots: Callable[[str], object], pause: float = PAUSE,
                 clock=time.monotonic, sleep=time.sleep, wall=time.time):
        self.fetch_robots, self.pause, self.clock, self.sleep = fetch_robots, pause, clock, sleep
        self.wall = wall
        self.last: dict[str, float] = {}
        # GitHub's API: the time its hourly limit resets, once it is spent
        self.until: dict[str, float] = {}
        self.refused: set[str] = set()
        self.robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def may(self, url: str) -> str:
        """Empty, or why this URL is not asked."""
        host = host_of(url)
        if never_read(url):
            return f"{host} is never read by this job"
        if host in self.refused:
            return f"{host} refused an earlier ask in this run"
        if host in FORGES:
            return ""
        if host not in self.robots:
            got = self.fetch_robots(host)
            status, text = got if isinstance(got, tuple) else (200 if got is not None else None, got)
            if status in (403, 429):        # the site refuses us: not asked at all
                self.refused.add(host)
                self.robots[host] = None
                return f"{host} refused an earlier ask in this run"
            parser = None
            if text is not None:
                parser = urllib.robotparser.RobotFileParser()
                parser.parse(text.splitlines())
            self.robots[host] = parser
        robots = self.robots[host]
        if robots is not None and not robots.can_fetch(AGENT, url):
            return f"{host}'s robots.txt does not allow it"
        return ""

    def wait(self, url: str) -> None:
        host = host_of(url)
        reset = self.until.pop(host, None)
        if reset is not None:               # GitHub's hour: waited out, at most 65 min
            self.sleep(max(0.0, min(reset - self.wall(), 65 * 60)) + 1)
        since = self.clock() - self.last.get(host, -self.pause)
        if since < self.pause:
            self.sleep(self.pause - since)
        self.last[host] = self.clock()

    def saw(self, url: str, headers) -> None:
        """An answer's headers: GitHub's API spent for the hour is waited
        for before the next ask, never taken as a refusal."""
        try:
            left = int((headers or {}).get("X-RateLimit-Remaining", "1"))
            reset = float((headers or {}).get("X-RateLimit-Reset", "0"))
        except (TypeError, ValueError):
            return
        if left <= 0 and reset:
            self.until[host_of(url)] = reset

    def refused_by(self, url: str, status: int | None, headers=None) -> None:
        if status in (403, 429):
            self.saw(url, headers)
            if host_of(url) in self.until:
                return                      # the API's hour, not a refusal
            self.refused.add(host_of(url))


class NotAsked(urllib.error.URLError):
    """A request Polite does not let go out."""


def polite_client(token: str | None, polite: Polite | None = None,
                  max_bytes: int = MAX_BYTES):
    """The program's HttpClient, every request and every redirect through
    Polite, our own name in User-Agent, no retry (a 429 is an answer)."""
    from iemod_fetch.net import HttpClient, SafeRedirectHandler, https_context

    class Client(HttpClient):
        def headers_for(self, url):
            headers = super().headers_for(url)
            headers["User-Agent"] = AGENT
            return headers

    client = Client(token=token, max_bytes=max_bytes, retries=1)

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ARG002
            return None                     # robots.txt elsewhere: not followed

    raw = urllib.request.build_opener(NoRedirect(),
                                      urllib.request.HTTPSHandler(context=https_context()))

    def robots(host: str):
        """(status, text): its robots.txt, never by a redirect."""
        try:
            req = urllib.request.Request(f"https://{host}/robots.txt",
                                         headers={"User-Agent": AGENT})
            with raw.open(req, timeout=20) as resp:
                return 200, resp.read(256 * 1024).decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            exc.close()
            return exc.code, None
        except Exception:                 # no answer: nothing forbidden
            return None, None
    client.polite = polite or Polite(robots)

    def gate(url: str) -> None:
        why = client.polite.may(url)
        if why:
            raise NotAsked(why)
        client.polite.wait(url)

    class Redirect(SafeRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            gate(newurl)                  # every hop, never-read and manners
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    inner = urllib.request.build_opener(Redirect(False),
                                        urllib.request.HTTPSHandler(context=https_context()))

    class Opener:
        def open(self, req, timeout=None):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            gate(url)
            try:
                resp = inner.open(req, timeout=timeout)
            except urllib.error.HTTPError as exc:
                client.polite.refused_by(url, exc.code, exc.headers)
                raise
            client.polite.saw(url, resp.headers)
            return resp
    client._opener = Opener()
    return client


# ---------------------------------------------------------------- the census
def catalogue_entries(data_dir: str):
    from iemod_fetch.catalogues import CatalogueSet
    from iemod_fetch.datasync import data_paths
    catalogue = CatalogueSet.load([data_paths(data_dir).catalogue]).catalogues[0]
    seen: dict[int, object] = {}
    for value in catalogue.by_key.values():
        for entry in value if isinstance(value, list) else [value]:
            seen[id(entry)] = entry
    return sorted(seen.values(), key=lambda e: e.tp2.lower()), catalogue.skipped


def census(entries, resolve: Callable, head: Callable, groups: set[int] | None = None,
           of: int = 14, also: Iterable[str] = ()) -> list[dict]:
    """Each entry's line, and its group - by the catalogue's link, so that
    only tonight's `groups`, and the mods in `also`, are resolved: the
    token's 1,000 asks an hour do not cover every mod in a night.
    `resolve(entry)` -> (url, version, repo) or raises; `head(url)` ->
    (size, etag). The client underneath is polite."""
    also = {name.lower() for name in also}
    lines = []
    for entry in entries:
        line = {"mod": entry.tp2, "games": games_kind(entry.games), "repo": entry.github or ""}
        urls = list(entry.urls)
        where = "" if entry.github else next((u for u in urls if not never_read(u)), "")
        line["group"] = group_of({"mod": entry.tp2, "url": where}, of)
        line["source"] = ("github" if entry.github else
                          "gitlab" if any(host_of(u) == "gitlab.com" for u in urls) else
                          "other site" if urls else "none")
        why = ""
        if tp2_identity(entry.tp2) in LEFT_OUT:
            why = f"not tried: {LEFT_OUT[tp2_identity(entry.tp2)]}"
        elif line["games"] == "classic only":
            why = "for the classic games only: counted, not tried"
        elif line["games"] == "IWDEE/PSTEE only":
            why = "for IWDEE or PSTEE only: no game folder for them here"
        elif not urls:
            why = "the catalogue gives no link"
        elif not entry.github and all(never_read(u) for u in urls):
            why = f"its links are on hosts this job never reads ({host_of(urls[0])})"
        tonight = (groups is None or line["group"] in groups or entry.tp2.lower() in also
                   or tp2_identity(entry.tp2) in also)
        if not why and tonight:
            try:
                url, version, repo = resolve(entry)
                line.update(url=github_archive(url), version=version, repo=repo)
                if never_read(line["url"]):
                    why = f"it leads to {host_of(line['url'])}, never read by this job"
                else:
                    size, etag = head(line["url"])
                    line.update({k: v for k, v in (("size", size), ("etag", etag)) if v})
            except Exception as exc:      # said, never silent
                why = f"not resolved: {str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__}"
        if why:
            line["why"] = why
        lines.append(line)
    return lines


def counted(lines: list[dict], tried: Iterable[str] = ()) -> list[str]:
    tried = set(tried)
    ee = [ln for ln in lines if ln.get("games") in ("EE", "IWDEE/PSTEE only")]
    rest = [ln for ln in lines if ln not in ee]
    out = [(f"- mods of the catalogue for the EE games: {len(ee)} "
            f"({sum(1 for ln in ee if not ln.get('why'))} to try, "
            f"{sum(1 for ln in ee if ln['mod'] in tried)} tried)"),
           f"- the rest: {len(rest)} (" + ", ".join(
               f"{n} {k}" for k, n in sorted(Counter(ln.get("games") for ln in rest).items())) + ")"]
    # a reason without its detail, numbers folded - never a host's (gibberlings3.net)
    why = Counter(re.sub(r"(?<![\w.])\d[\d,.]*\b", "N",
                         ln["why"].removeprefix("not tried: ").split(":")[0])
                  for ln in ee if ln.get("why"))
    out += [f"  - not tried: {n} - {md(k)}" for k, n in why.most_common()]
    big = [ln for ln in ee if (ln.get("size") or 0) > MAX_BYTES]
    if big:
        out.append(f"- over {MAX_BYTES // 2**20} MB: {len(big)} (their tp2s only, from git)")
    return out


# ================================================================ inside the box
MARKER = {"BGEE": "oh1000.are", "BG2EE": "oh6000.are", "EET": "oh6000.are"}


GAME_LANG = "en_US"                 # a mod alone is tried in it; a plan says its own
_LANG = re.compile(r"^[a-z]{2}_[A-Z]{2}$")


def game_key(area: str) -> bytes:
    """A chitin.key that lists one resource, the game's own area, in one BIF
    that is not there: WeiDU 251 then knows the game (an empty key is a
    GENERIC one, where --use-lang is ignored, EE_LANGUAGE is not set and new
    strings go to lang/en_US whatever the language - measured)."""
    import struct
    bif = b"data\\made-up.bif\0"
    bifs_at, entry = 24, 12
    res_at = bifs_at + entry + len(bif)
    return (b"KEY V1  " + struct.pack("<IIII", 1, 1, bifs_at, res_at)
            + struct.pack("<IIHH", 0, bifs_at + entry, len(bif), 1) + bif
            + area.upper().encode().ljust(8, b"\0") + struct.pack("<HI", 0x3F2, 0))


def make_game(root: str, game: str, lang: str = GAME_LANG) -> None:
    import struct
    os.makedirs(os.path.join(root, "override"), exist_ok=True)
    with open(os.path.join(root, "chitin.key"), "wb") as fh:
        fh.write(game_key(MARKER[game][:-4]))
    tlk = b"TLK V1  " + struct.pack("<HII", 0, 0, 18)
    for path in ("dialog.tlk", *(os.path.join("lang", each, "dialog.tlk")
                                 for each in sorted({GAME_LANG, lang}))):
        os.makedirs(os.path.dirname(os.path.join(root, path)) or root, exist_ok=True)
        with open(os.path.join(root, path), "wb") as fh:
            fh.write(tlk)
    open(os.path.join(root, "override", MARKER[game]), "wb").close()
    if game == "EET":
        open(os.path.join(root, "override", "EET.flag"), "wb").close()


def writable(root: str) -> None:
    """The mod's own folders writable by the box's user: one shipped 0555
    stopped every component after it (the review of ADR-0094's workflow).
    Links are left as they are."""
    for dirpath, dirs, _files in os.walk(root, followlinks=False):
        for name in dirs:
            path = os.path.join(dirpath, name)
            if not os.path.islink(path):
                os.chmod(path, (os.lstat(path).st_mode & 0o7777) | 0o700)
    os.chmod(root, (os.lstat(root).st_mode & 0o7777) | 0o700)


def snapshot(root: str) -> dict[str, tuple]:
    """Every entry under root, links as links - never followed."""
    out = {}
    for dirpath, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            path = os.path.join(dirpath, name)
            try:
                st = os.lstat(path)
            except OSError:
                continue
            out[os.path.relpath(path, root)] = (st.st_mode, st.st_size, st.st_mtime_ns)
    return out


def _remove(path: str) -> None:
    if os.path.islink(path) or not os.path.isdir(path):
        os.unlink(path)
    else:
        shutil.rmtree(path)


def restore(root: str, pristine: str, before: dict[str, tuple]) -> None:
    """The folder as it was: what a run added removed, what it changed
    copied back from `pristine` - a link is removed or remade as a link,
    never written through."""
    now = snapshot(root)
    for rel in sorted(now.keys() - before.keys(), key=len, reverse=True):
        path = os.path.join(root, rel)
        if os.path.lexists(path):
            _remove(path)
    for rel, state in sorted(before.items()):
        if now.get(rel) == state:
            continue
        dest, src = os.path.join(root, rel), os.path.join(pristine, rel)
        if not os.path.lexists(src):        # not the mod's: the fake game's, made again
            if os.path.lexists(dest) and (os.path.islink(dest) or not os.path.isdir(dest)):
                os.unlink(dest)
            continue
        if os.path.lexists(dest) and (os.path.islink(dest) or not os.path.isdir(dest)):
            os.unlink(dest)
        if os.path.islink(src):
            os.symlink(os.readlink(src), dest)
        elif os.path.isdir(src):
            os.makedirs(dest, exist_ok=True)
            os.chmod(dest, before[rel][0] & 0o7777)
        else:
            shutil.copy2(src, dest, follow_symlinks=False)


def weidu_call(weidu: str, cwd: str, args: list[str], timeout: float = CALL_TIMEOUT,
               cap: int = CALL_OUTPUT) -> tuple[str, bool]:
    """One WeiDU run: an empty environment, no input, its own process
    group killed at the time or the output's cap. Its output is returned,
    never printed."""
    proc = subprocess.Popen([weidu, *args], cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": cwd},
                            start_new_session=True)
    chunks, size, late = [], 0, False
    deadline = time.monotonic() + timeout
    assert proc.stdout is not None
    fd = proc.stdout.fileno()
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            late = True
            break
        ready, _, _ = select.select([fd], [], [], min(left, 1.0))
        if not ready:
            if proc.poll() is not None:
                break
            continue
        piece = os.read(fd, 65536)
        if not piece:
            break
        chunks.append(piece)
        size += len(piece)
        if size >= cap:
            break
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.stdout.close()
    proc.wait()
    # latin-1: each byte as itself, as the tp2s and .tra files are read -
    # names are compared byte for byte, whatever their encoding
    return b"".join(chunks)[:cap].decode("latin-1"), late


def tp2_files(root: str) -> list[str]:
    found = []
    for dirpath, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for name in sorted(files):
            path = os.path.join(dirpath, name)
            if name.lower().endswith(".tp2") and not os.path.islink(path):
                found.append(os.path.relpath(path, root))
    return found


def _reader(root: str):
    cache: dict[str, list[str]] = {}

    def find(path: str):
        current = root
        for part in path.replace("\\", "/").split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                return None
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
            return fh.read(16 * 1024 * 1024).decode("latin-1")
    return read


_LANGUAGE = re.compile(r"^[ \t]*LANGUAGE\b", re.IGNORECASE | re.MULTILINE)
_TOKEN = re.compile(r"\s+|//[^\n]*|/\*.*?\*/|~([^~]*)~|\"([^\"]*)\"", re.DOTALL)


def _strings_after(text: str, at: int) -> list[str]:
    """The strings that follow `at`, over lines and comments, to the first
    thing that is not one."""
    out = []
    while True:
        found = _TOKEN.match(text, at)
        if not found or found.end() == at:
            return out
        if found.group(1) is not None or found.group(2) is not None:
            out.append(found.group(1) if found.group(1) is not None else found.group(2))
        at = found.end()


def mod_strings(tp2_text: str, language: int, read) -> set[str]:
    """What the mod itself may say in that language: its .tra files'
    strings, and the text of a FAIL written in the tp2."""
    from iemod_fetch.tra import parse_tra
    said = {text.strip() for tra in language_tras(tp2_text, language, read)
            for text in parse_tra(tra).values()}
    said |= {(a or b).strip() for a, b in _FAIL_TEXT.findall(tp2_text)}
    return {text for text in said if text}


def language_tras(tp2_text: str, language: int, read) -> list[str]:
    """The .tra files of language `language` of a tp2, read - the words
    WeiDU may say in that language (results.Words). A LANGUAGE may run over
    several lines (EET, cdtweaks)."""
    found = list(_LANGUAGE.finditer(tp2_text))
    if not 0 <= language < len(found):
        return []
    strings = _strings_after(tp2_text, found[language].end())
    texts = []
    for path in strings[2:]:
        text = read(path.replace("%MOD_FOLDER%", path.split("/")[0]))
        if text is not None:
            texts.append(text)
    return texts


def _chunks(text: str) -> dict[int, str]:
    """Each component's own text, by its number, as tp2.parse_components cuts it."""
    from iemod_fetch.tp2 import _COMPONENT_START, _INLINED_FILE, component_number, strip_comments
    clean = _INLINED_FILE.sub("", strip_comments(text))
    starts = [m.start() for m in _COMPONENT_START.finditer(clean)]
    out, previous = {}, -1
    for i, start in enumerate(starts):
        chunk = clean[start:starts[i + 1] if i + 1 < len(starts) else len(clean)]
        previous = component_number(chunk, previous)
        out[previous] = chunk
    return out


BOX_ROOM = 2900 * 1024 * 1024                         # of the box's 3 GB tmpfs


def tree_size(root: str) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(root, followlinks=False):
        for name in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(dirpath, name)).st_size
    return total


def box_mod(weidu: str, mod_dir: str, work: str, deadline: float,
            room: int = BOX_ROOM) -> dict:
    """Inside the container: each tp2 of the mod, alone, on each fake game -
    one copy of the mod in the work, put back from the read-only mod itself."""
    from iemod_fetch.tra import component_names
    started = time.monotonic()
    size = tree_size(mod_dir)
    if size > room:
        return {"error": f"the mod unpacked is {size // 2**20} MB, bigger than the box's "
                         f"{room // 2**20} MB"}
    out: dict = {"components": 0, "calls": 0, "names_same": 0, "names_differ": [],
                 "differ": [], "not_tried": [], "verdicts": Counter(), "ours": Counter(),
                 "compared": 0, "pairs": Counter(), "by_tp2": {}}
    for tp2 in tp2_files(mod_dir):
        if tp2_identity(tp2) in LEFT_OUT:       # one inside another entry's archive
            out["not_tried"].append({"tp2": tp2, "why": LEFT_OUT[tp2_identity(tp2)]})
            continue
        with open(os.path.join(mod_dir, tp2), "rb") as fh:
            text = fh.read(16 * 1024 * 1024).decode("latin-1")
        ours = {c.number: c for c in parse_components(text)}
        readers = game_readers(text)
        labels = labels_of(tp2, ours.values())
        listed, _late = weidu_call(weidu, mod_dir, ["--nogame", "--list-components", tp2, "0"])
        out["calls"] += 1
        theirs = listed_names(listed)
        read = _reader(mod_dir)
        try:
            named = {c.number: c for c in component_names(text, 0, read)}
        except Exception as exc:          # our reading failing is a finding
            named = {}
            out["names_differ"].append({"tp2": tp2, "why": f"our names: {type(exc).__name__}"})
        deprecated = {n for n, c in named.items() if c.deprecated}
        for number, name in sorted(theirs.items()):
            if number in named and named[number].name == name:
                out["names_same"] += 1
            else:
                out["names_differ"].append({"tp2": tp2, "component": number,
                                            "why": "our name differs" if number in named
                                            else "we do not list it"})
        numbers = sorted(set(theirs) | set(ours))
        out["components"] += len(numbers)
        words = Words().with_tra(language_tras(text, 0, read))
        says = mod_strings(text, 0, read)
        for game in GAMES:
            folder = os.path.join(work, game)
            shutil.rmtree(folder, ignore_errors=True)
            shutil.copytree(mod_dir, folder, symlinks=True)
            writable(folder)
            make_game(folder, game)
            before = snapshot(folder)
            for number in numbers:
                if time.monotonic() > deadline:
                    out["error"] = "the mod's time ran out"
                    break
                if number in deprecated:
                    out["verdicts"][f"{game}: {NOT_OFFERED}"] += 1
                    continue
                component = ours.get(number)
                mine = (our_verdict(component, game, reads_files=number in readers,
                                    labels=labels)
                        if component else (NOT_TRIED, "we do not read it"))
                out["ours"][f"{game}: {mine[0]}"] += 1
                output, late = weidu_call(weidu, folder, ["--game", ".", "--no-exit-pause",
                                                          "--noautoupdate", "--language", "0",
                                                          "--skip-at-view",
                                                          "--use-lang", GAME_LANG,
                                                          "--force-install",
                                                          str(number), tp2])
                out["calls"] += 1
                said = weidu_verdict(output, words, late, says)
                out["verdicts"][f"{game}: {said[0]}"] += 1
                verdict = agree(mine[0], said[0]) if component is not None else None
                out["compared"] += verdict is not None
                pair = pair_of(mine[0] if component is not None else None, said[0])
                out["pairs"][pair] += 1
                out["by_tp2"].setdefault(tp2, Counter())[pair] += 1
                if component is None:
                    out["differ"].append({"tp2": tp2, "component": number, "game": game,
                                          "why": "WeiDU lists it, we do not read it"})
                elif verdict == "differs":
                    out["differ"].append({"tp2": tp2, "component": number, "game": game,
                                          "ours": mine[0], "weidu": said[0],
                                          "why": mine[1] or said[1]})
                try:
                    restore(folder, mod_dir, before)    # the mod's own files
                    make_game(folder, game)             # the fake game's
                except OSError as exc:    # a folder that cannot be put back ends the game
                    out["not_tried"].append({"tp2": tp2, "game": game,
                                             "why": f"the folder could not be put back: "
                                                    f"{type(exc).__name__}"})
                    break
            shutil.rmtree(folder, ignore_errors=True)
    out["seconds"] = time.monotonic() - started
    out["verdicts"], out["ours"] = dict(out["verdicts"]), dict(out["ours"])
    out["pairs"] = dict(out["pairs"])
    out["by_tp2"] = {tp2: dict(cells) for tp2, cells in out["by_tp2"].items()}
    return out


def load_plans(path: str, root: str | None = None) -> list[dict]:
    """The plans of `path`, each with its steps and the fingerprint of its
    list. A plan may be a ready preset's own file, `preset` (a selection.json
    under `root`), read from there and never copied. One not there, outside
    the repository (absolute, .., or through a link), or that cannot be read
    is that plan's error, "missing", with no steps: never the night's."""
    with open(path, encoding="utf-8") as fh:
        plans = json.load(fh)
    out = []
    base = os.path.realpath(root or ROOT)
    for given in plans:
        plan = dict(given)
        if "lang" in plan and not (isinstance(plan["lang"], str) and _LANG.match(plan["lang"])):
            plan.update(steps=[], missing=f"its language is not a game's: {_s(plan['lang'], 40)}")
            out.append(plan)
            continue
        if "preset" in plan:
            rel = str(plan["preset"])
            where = os.path.realpath(os.path.join(base, rel))
            if os.path.isabs(rel) or ".." in rel.replace("\\", "/").split("/") or \
                    os.path.commonpath([base, where]) != base:
                plan.update(steps=[], missing=f"preset path outside the repository: {rel}")
                out.append(plan)
                continue
            try:
                with open(where, "rb") as fh:
                    raw = fh.read()
            except OSError:
                plan.update(steps=[], missing=f"preset file not there: {rel}")
                out.append(plan)
                continue
            try:
                plan["steps"] = [{"game": str(install["game"]), "tp2": str(c["tp2"]),
                                  "components": [int(c["component"])],
                                  "language": int(c.get("language", 0))}
                                 for install in json.loads(raw.decode("utf-8"))["installs"]
                                 for c in install["components"]]
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError,
                    RecursionError) as exc:
                plan.update(steps=[], missing=f"preset file could not be read: {rel} "
                                              f"({type(exc).__name__})")
                out.append(plan)
                continue
            # the list as the program prints it for a preset's tries (ADR-0095),
            # by its own function: a night can be added to the notes by hand
            from iemod_fetch.readypresets import list_print
            plan["list"] = list_print((s["game"], s["tp2"], s["components"][0])
                                      for s in plan["steps"])
        else:
            raw = json.dumps(plan["steps"], sort_keys=True).encode()
        plan["fingerprint"] = hashlib.sha256(raw).hexdigest()[:12]
        out.append(plan)
    return out


def _mod_of(tp2: str) -> str:
    return tp2.replace("\\", "/").split("/")[0].lower()


def plan_mods(plans: Iterable[dict]) -> set[str]:
    """The mods the plans' steps name, by their top folder."""
    return {_mod_of(step["tp2"]) for plan in plans for step in plan.get("steps", [])}


def plan_ran(plan: dict) -> bool:
    """Whether a plan ran as its list says: no error, steps, as many as its
    list and as its verdicts."""
    v = plan.get("verdicts", {})
    steps = _n(plan.get("steps"))
    given = sum(_n(n) for n in v.values())
    return (not plan.get("error") and steps > 0 and steps == _n(plan.get("listed", steps))
            and 0 < given <= steps)


# what box_plan says of a step it did not run - its not_tried also holds steps
# run but not compared
_NOT_RUN = ("the plan's time ran out", "the mod could not be had",
            "the tp2 is not in the mod as had")


def plan_in_plain_words(plan: dict, today: str = "", weidu: str = "251") -> str:
    """A plan's result in one line for its notes: installed to the end,
    stopped by an error (there is no game here), refused, not tried, and how
    many differ from WeiDU - with no game, accepted by its condition is not
    installed without errors. A plan that did not run as its list says is an
    error, never a result; one with a mod or a step not tried is "partial";
    and at most "every step was tried", never passed."""
    head = (f"Plan {plan['plan']} (list {plan.get('fingerprint', '?')}"
            + (f", preset list {plan['list']}" if plan.get("list") else "")
            + f"), {today}, WeiDU {weidu}" + (f", in {plan['lang']}" if plan.get("lang") else ""))
    v = plan.get("verdicts", {})
    steps, listed = _n(plan.get("steps")), _n(plan.get("listed", plan.get("steps")))
    given = sum(_n(n) for n in v.values())
    if not plan_ran(plan):
        why = (plan.get("error") or ("no step" if steps == 0 else
               f"the box counted {steps} steps, the list has {listed}" if steps != listed else
               "no verdict of WeiDU's: no step ran" if given == 0 else
               f"{given} verdicts for {steps} steps"))
        return f"{head}: not tried as listed - {why}."
    said: Counter = Counter()
    for key, n in v.items():
        said[key.split(": ", 1)[-1]] += _n(n)
    installed, stopped = said[ACCEPTED], said[ACCEPTED_THEN_ERROR]
    refused = sum(said[k] for k in _REFUSED)
    not_tried = steps - installed - stopped - refused
    differ = len(plan.get("differ", []))
    line = (f"{head}: {steps} steps - {installed} installed to the end, {stopped} stopped by "
            f"an error (there is no game here), {refused} refused, {not_tried} not tried; "
            f"{installed + stopped} accepted by their condition; {differ} "
            f"{'differs' if differ == 1 else 'differ'} from WeiDU.")
    by_lang: dict[str, list[str]] = {}
    for game, langs in (plan.get("strings_in") or {}).items():
        for each in langs:
            by_lang.setdefault(each, []).append(game)
    if by_lang:
        line += " " + "; ".join(f"new strings in lang/{each} on {', '.join(games)}"
                                for each, games in sorted(by_lang.items())) + "."
    missing = plan.get("missing", [])
    if missing:
        return line + " Partial: " + "; ".join(
            f"{m.get('mod', '?')} not tried ({m.get('why', '?')})" for m in missing) + "."
    if not_tried:
        reasons = Counter(d.get("why", "?") for d in plan.get("not_tried", [])
                          if d.get("why") in _NOT_RUN or d.get("why") in LEFT_OUT.values())
        said_why = "; ".join(f"{n} {why}" for why, n in reasons.most_common())
        return line + (f" Partial: {not_tried} step{'s' if not_tried != 1 else ''} not tried"
                       + (f" ({said_why})" if said_why else "") + ".")
    return line + " Every step was tried."


def plan_steps(plan: dict) -> list[tuple[str, str, int, int]]:
    """(game, tp2, component, language) in the plan's order."""
    return [(step["game"], step["tp2"], int(n), int(step.get("language", 0)))
            for step in plan["steps"] for n in step["components"]]


def locate_tp2(root: str, tp2: str) -> str | None:
    """A plan's tp2, as a path or by its mod's folder alone (`eefixpack`)."""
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
    return path if path and os.path.isdir(path) and not os.path.islink(path) else None


def _find_ci(root: str, rel: str) -> str | None:
    current = root
    for part in rel.replace("\\", "/").split("/"):
        if part in ("", ".", ".."):
            return None
        try:
            hit = next((n for n in os.listdir(current) if n.lower() == part.lower()), None)
        except OSError:
            return None
        if hit is None:
            return None
        current = os.path.join(current, hit)
    return current if os.path.isfile(current) and not os.path.islink(current) else None


def _installed(folder: str) -> set[tuple[str, int]]:
    path = os.path.join(folder, "WeiDU.log")
    found: set[tuple[str, int]] = set()
    if os.path.isfile(path) and not os.path.islink(path):
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh.read(4 * 1024 * 1024).splitlines():
                match = re.match(r"^~([^~]+)~\s+#\d+\s+#(\d+)", line)
                if match:
                    found.add((tp2_identity(match.group(1)), int(match.group(2))))
    return found


def box_plan(weidu: str, plan: dict, mods_root: str, work: str, deadline: float) -> dict:
    """Inside the container: the plan in its order, one folder per game, our
    verdict taken with what WeiDU.log holds by then."""
    lang = plan.get("lang") or GAME_LANG
    out: dict = {"plan": plan["name"], "steps": 0, "same": 0, "differ": [], "not_tried": [],
                 "verdicts": Counter(), "lang": lang}
    folders: dict[str, str] = {}
    for game, tp2, number, language in plan_steps(plan):
        out["steps"] += 1
        mod = tp2.replace("\\", "/").split("/")[0].lower()
        if tp2_identity(mod) in LEFT_OUT:
            out["not_tried"].append({"tp2": tp2, "component": number, "game": game,
                                     "why": LEFT_OUT[tp2_identity(mod)]})
            continue
        if time.monotonic() > deadline:
            out["not_tried"].append({"tp2": tp2, "component": number, "game": game,
                                     "why": "the plan's time ran out"})
            continue
        source = _find_dir(mods_root, mod)
        if source is None:
            out["not_tried"].append({"tp2": tp2, "component": number, "game": game,
                                     "why": "the mod could not be had"})
            continue
        folder = folders.get(game)
        if folder is None:
            folder = folders[game] = os.path.join(work, f"plan-{game}")
            shutil.rmtree(folder, ignore_errors=True)
            os.makedirs(folder)
            make_game(folder, game, lang)
        if not os.path.isdir(os.path.join(folder, mod)):
            shutil.copytree(source, os.path.join(folder, os.path.basename(source)),
                            symlinks=True, dirs_exist_ok=True)
            for name in os.listdir(mods_root):  # a setup-<mod>.tp2 beside its folder
                if name.lower() in (f"setup-{mod}.tp2", f"{mod}.tp2") and \
                        os.path.isfile(os.path.join(mods_root, name)):
                    shutil.copy2(os.path.join(mods_root, name), os.path.join(folder, name))
            writable(folder)
        path = locate_tp2(folder, tp2)
        if path is None:
            out["not_tried"].append({"tp2": tp2, "component": number, "game": game,
                                     "why": "the tp2 is not in the mod as had"})
            continue
        with open(path, "rb") as fh:
            text = fh.read(16 * 1024 * 1024).decode("latin-1")
        ours = {c.number: c for c in parse_components(text)}
        component = ours.get(number)
        mine = (our_verdict(component, game, _installed(folder), number in game_readers(text),
                            labels_of(tp2, ours.values()))
                if component
                else (NOT_TRIED, ""))
        output, late = weidu_call(weidu, folder, ["--game", ".", "--no-exit-pause",
                                                  "--noautoupdate", "--language", str(language),
                                                  "--skip-at-view", "--use-lang", lang,
                                                  "--force-install",
                                                  str(number), os.path.relpath(path, folder)])
        tras = language_tras(text, language, _reader(folder))
        words = Words().with_tra(tras)
        said = weidu_verdict(output, words, late, mod_strings(text, language, _reader(folder)))
        out["verdicts"][f"{game}: {said[0]}"] += 1
        verdict = agree(mine[0], said[0])
        if verdict == "same":
            out["same"] += 1
        elif verdict == "differs":
            out["differ"].append({"tp2": tp2, "component": number, "game": game,
                                  "ours": mine[0], "weidu": said[0], "why": mine[1] or said[1]})
        else:
            out["not_tried"].append({"tp2": tp2, "component": number, "game": game,
                                     "why": said[1] or mine[1]})
    out["verdicts"] = dict(out["verdicts"])
    out["strings_in"] = {game: strings_in(folder) for game, folder in sorted(folders.items())}
    return out


def strings_in(game_root: str) -> list[str]:
    """The lang/ folders whose dialog.tlk has grown from the empty one
    make_game writes: where WeiDU put the new strings."""
    found = []
    with contextlib.suppress(OSError):
        for each in sorted(os.listdir(os.path.join(game_root, "lang"))):
            path = os.path.join(game_root, "lang", each, "dialog.tlk")
            if _LANG.match(each) and os.path.isfile(path) and os.path.getsize(path) > 18:
                found.append(each)
    return found


def not_dumpable() -> None:
    """The box's own process made not dumpable (prctl PR_SET_DUMPABLE 0): the
    mod runs as the same user, and could otherwise read /proc/<box>/mem - the
    secret - or write the box's standard output through /proc/<box>/fd/1.
    Not dumpable, /proc/<box>/ is root's, and the box has no capability."""
    import ctypes
    if ctypes.CDLL(None, use_errno=True).prctl(4, 0, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "the box could not make itself not dumpable")


def box_main(args) -> int:
    """The container's entry: made not dumpable, then the secret read from
    standard input, before any mod's code runs; signals a mod could send
    ignored; then one answer on standard output: the secret, a line, the JSON."""
    not_dumpable()
    secret = sys.stdin.readline().strip()
    sys.stdin.close()
    os.close(0)
    for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT", "SIGUSR1", "SIGUSR2", "SIGPIPE"):
        signal.signal(getattr(signal, name), signal.SIG_IGN)
    deadline = time.monotonic() + args.minutes * 60
    try:
        if args.plan:
            with open(args.plan, encoding="utf-8") as fh:
                answer = box_plan(args.weidu, json.load(fh), args.mods, args.work, deadline)
        else:
            answer = box_mod(args.weidu, args.mods, args.work, deadline)
    except Exception as exc:              # our error, said as ours
        answer = {"error": f"our error: {type(exc).__name__}"}
    sys.stdout.write(secret + "\n" + json.dumps(answer, default=dict))
    sys.stdout.flush()
    return 0


# ================================================================ on the host
def box_command(name: str, weidu: str, mods: str, *, plan: str | None = None,
                minutes: float = BOX_MINUTES) -> list[str]:
    """The container: no network, a read-only root, no capability, no new
    privilege, user nobody, limits; the repository, WeiDU and the mod mounted
    read-only; the work in a tmpfs."""
    # a plan holds every mod of it at once, one folder per game; the tmpfs
    # counts against the memory, and the runner has 16 GB
    memory, room = ("8g", "6g") if plan else ("4g", "3g")
    command = ["docker", "run", "--rm", "-i", "--name", name, "--network", "none", "--read-only",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
               "--user", "65534:65534", "--pids-limit", "256", "--memory", memory,
               "--memory-swap", memory, "--cpus", "2",
               # the container's own /tmp, a tmpfs, not the host's
               "--tmpfs", f"/work:rw,size={room},mode=1777",
               "--tmpfs", "/tmp:rw,size=64m,mode=1777",  # noqa: S108
               "-v", f"{ROOT}:/repo:ro", "-v", f"{weidu}:/weidu:ro", "-v", f"{mods}:/mods:ro"]
    inner = ["python", "-E", "-s", "-B", "/repo/tools/real_mods.py", "box", "--weidu", "/weidu",
             "--mods", "/mods", "--work", "/work", "--minutes", str(minutes)]
    if plan:
        command += ["-v", f"{plan}:/plan.json:ro"]
        inner += ["--plan", "/plan.json"]
    return [*command, os.environ.get("BOX_IMAGE") or IMAGE, *inner]


def run_box(command: list[str], name: str, seconds: float, cap: int = BOX_OUTPUT,
            popen=subprocess.Popen, kill=None, secret: str | None = None) -> dict:
    """The container run from outside: given a secret on its standard input
    - read before any mod's code runs, in a process the mod cannot read
    (not_dumpable) - killed at
    `seconds`; its answer read up to `cap` bytes, taken only if it opens
    with the secret and the box ended well, and checked as untrusted."""
    import secrets as _secrets
    secret = secret or _secrets.token_hex(16)
    kill = kill or (lambda: subprocess.run(["docker", "kill", name], stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL, check=False, timeout=60))
    proc = popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                 stderr=subprocess.DEVNULL)
    try:
        proc.stdin.write((secret + "\n").encode())
        proc.stdin.close()
    except (OSError, ValueError):
        pass
    chunks, size, late = [], 0, False
    deadline = time.monotonic() + seconds
    fd = proc.stdout.fileno()
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            late = True
            break
        ready, _, _ = select.select([fd], [], [], min(left, 1.0))
        if not ready:
            if proc.poll() is not None:
                break
            continue
        piece = os.read(fd, 65536)
        if not piece:
            break
        chunks.append(piece)
        size += len(piece)
        if size > cap:
            break
    if late or size > cap:
        kill()
    proc.stdout.close()
    try:
        proc.wait(timeout=120)
    except subprocess.TimeoutExpired:
        kill()
    if late:
        return {"error": f"the container did not end in {seconds / 60:.0f} min"}
    if size > cap:
        return {"error": f"the container said more than {cap // 2**20} MB"}
    code = proc.returncode if proc.returncode is not None else proc.poll()
    if code != 0:
        return {"error": f"the box ended with code {code}: its answer is not taken"}
    body = b"".join(chunks)
    head = (secret + "\n").encode()
    if not body.startswith(head):
        return {"error": "the container's answer is not ours: no secret"}
    try:
        return valid_box(json.loads(body[len(head):].decode("utf-8")))
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        return {"error": f"the container's answer is not ours: {type(exc).__name__}"}


def download(client, line: dict, dest: str) -> tuple[str | None, str, str]:
    """(the mod's folder, sha256, why): downloaded, checked and unpacked by
    the program's own extractor; over the cap, the tp2s and their languages of
    its git repository."""
    from iemod_fetch.archives import safe_extract
    from iemod_fetch.errors import TooLarge
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    archive = dest + ".archive"
    try:
        got = client.download(line["url"], archive)
    except TooLarge:
        if not line.get("repo"):
            cap = getattr(client, "max_bytes", MAX_BYTES)
            return None, "", f"over {cap // 2**20} MB, and no git repository for its tp2"
        folder = _tp2_only(line, os.path.join(dest, "mod"))
        return ((game_root(folder, line.get("mod", "")), "", "tp2 only") if folder
                else (None, "", "its tp2s could not be had from git"))
    except Exception as exc:
        return None, "", f"not downloaded: {str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__}"
    try:
        safe_extract(archive, os.path.join(dest, "mod"))
    except Exception as exc:
        return None, got.sha256, f"not unpacked: {type(exc).__name__}"
    finally:
        if os.path.exists(archive):
            os.remove(archive)
    return (game_root(unwrapped(os.path.join(dest, "mod"), line["url"]), line.get("mod", "")),
            got.sha256, "")


_FORGE_ARCHIVE = re.compile(r"^https://(?:github\.com/[^/]+/[^/]+/(?:archive|zipball)/|"
                            r"codeload\.github\.com/[^/]+/[^/]+/(?:zip|legacy\.zip)/|"
                            r"gitlab\.com/.+/-/archive/)", re.IGNORECASE)


def unwrapped(folder: str, url: str) -> str:
    """A forge's own archive of a commit or tag (GitHub, GitLab) puts it all
    under one outer folder, `owner-repo-sha/`, which is never the mod's: its
    one folder, gone into. A release's asset is the author's zip, kept as is."""
    if not _FORGE_ARCHIVE.match(url):
        return folder
    names = os.listdir(folder)
    only = os.path.join(folder, names[0]) if len(names) == 1 else ""
    return only if only and os.path.isdir(only) and not os.path.islink(only) else folder


def _tp2_only(line: dict, dest: str) -> str | None:
    url = f"https://github.com/{line['repo']}.git"
    env = {"PATH": "/usr/bin:/bin", "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1",
           "HOME": tempfile.gettempdir()}
    steps = [["git", "-c", "core.symlinks=false", "clone", "--depth", "1", "--filter=blob:none",
              "--no-checkout", *(["--branch", line["version"]] if line.get("version") else []),
              url, dest],
             ["git", "-C", dest, "-c", "core.symlinks=false", "sparse-checkout", "set",
              "--no-cone", "*.tp2", "*.tph", "*.tpa", "*.tra"],
             ["git", "-C", dest, "-c", "core.symlinks=false", "checkout"]]
    for step in steps:
        if subprocess.run(step, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          timeout=300, check=False).returncode:
            return None
    shutil.rmtree(os.path.join(dest, ".git"), ignore_errors=True)
    return dest


def game_root(root: str, name: str = "") -> str:
    """The folder of an unpacked mod that WeiDU runs in, from its main tp2 -
    the one named for the mod (`name`, or setup-`name`, or in `name`/), else
    the shallowest: the folder above it when it is in a folder of its own
    (<mod>/<mod>.tp2, <mod>/setup-<mod>.tp2, questpack/aaa.tp2), its own when
    a folder of its name is beside it (setup-<mod>.tp2 beside <mod>/) or it
    is on top. GitHub's source archives put it all
    under `owner-repo-sha/`; a release, often under <mod>/ alone. Its BACKUP
    is no guide: weidu_external/ is in no archive. With no tp2, the lone
    folders gone down."""
    root = os.path.abspath(root)
    best: tuple | None = None
    for tp2 in tp2_files(root):
        parts = tp2.replace("\\", "/").split("/")
        stem = parts[-1][:-4].lower()
        stem = stem.removeprefix("setup-")
        here = os.path.dirname(os.path.join(root, tp2))
        beside = _find_dir(here, stem) is not None          # setup-mymod.tp2 beside mymod/
        inside = len(parts) >= 2 and (parts[-2].lower() == stem or not beside)
        folder = parts[:-2] if inside else parts[:-1]
        named = bool(name) and name.lower() in (stem, parts[-2].lower() if inside else "")
        rank = (not named, len(folder), parts[-2].lower() != stem if inside else True, tp2)
        if best is None or rank < best[0]:
            best = (rank, folder)
    if best is not None:
        return os.path.join(root, *best[1])
    current = root
    while True:
        names = os.listdir(current)
        only = os.path.join(current, names[0]) if len(names) == 1 else ""
        if not only or os.path.islink(only) or not os.path.isdir(only):
            return current
        current = only


def cache_place(line: dict) -> str:
    """A result's place in the cache: the mod and its repository - EET and
    EET_Android ship the same tp2, and one's result never stands for the other's."""
    return f"{line['mod'].lower()}|{(line.get('repo') or '').lower()}"


def cached(cache: dict, line: dict, judge: str) -> dict | None:
    hit = cache.get(cache_place(line))
    if hit and hit.get("key") == cache_key(line, judge) and hit.get("status") in ("tried",
                                                                                  "tp2 only"):
        return hit
    return None


TRIED = ("tried", "tp2 only", "tried in part")


def _left(answer: dict) -> str:
    """Why a mod's answer is only part of it, or empty: a tp2 not run, or
    components on a game WeiDU did not get to."""
    v = answer.get("verdicts", {})
    pairs = sum(v.values())
    not_tried = sum(n for k, n in v.items() if k.endswith(NOT_TRIED))
    parts = ([f"{not_tried} of {pairs} components on a game not tried"] if not_tried else []) + \
        [f"{d.get('tp2', '?')} not run: {d.get('why', '?')}" for d in answer.get("not_tried", [])]
    return "; ".join(parts)


def test_group(lines: list[dict], *, group: int, of: int, weidu: str, scratch: str,
               client, cache: dict, deadline: float, out_path: str, cache_path: str,
               box=None) -> list[dict]:
    """Each mod of the group: downloaded, tried in its box, deleted - its
    result written before the next. Our own error is a mod's "not tried"."""
    judge = judge_version()
    box = box or (lambda name, mods: run_box(box_command(name, weidu, mods), name,
                                             BOX_MINUTES * 60 + 120))
    results: list[dict] = []
    for i, line in enumerate(ln for ln in lines
                             if ln.get("group", group_of(ln, of)) == group and ln.get("url")):
        record = {"mod": line["mod"], "version": line.get("version", ""),
                  "url": line.get("url", ""), "group": group, "repo": line.get("repo", ""),
                  "commit": os.environ.get("GITHUB_SHA", "")[:40],
                  "date": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        try:
            if time.monotonic() > deadline:
                record.update(status="not tried", why="the job's time ran out before it")
            elif (hit := cached(cache, line, judge)) is not None:
                record = dict(hit)
            else:
                folder, sha, why = download(client, line, os.path.join(scratch, f"mod-{i}"))
                record["sha256"] = sha
                if folder is None:
                    record.update(status="not tried", why=why)
                else:
                    answer = box(f"real-mods-{os.getpid()}-{i}", folder)
                    record.update(answer)
                    stuck = [d for d in answer.get("not_tried", [])
                             if "could not be put back" in d.get("why", "")]
                    if answer.get("error"):
                        record.update(status="not tried", why=answer["error"])
                    elif not answer.get("components"):
                        record.update(status="not tried",
                                      why="no component read: its tp2 could not be read, or has none")
                    elif stuck:
                        record.update(status="not tried",
                                      why=f"{stuck[0]['why']} ({stuck[0].get('game', '?')})")
                    elif not answer.get("compared"):
                        record.update(status="not tried",
                                      why="nothing compared: every verdict was WeiDU's, or none "
                                          "was had")
                    elif partial := _left(answer):
                        record.update(status="tried in part", why=partial)
                    else:
                        record.update(status="tp2 only" if why == "tp2 only" else "tried")
                    if record["status"] in ("tried", "tp2 only") or record.get("pairs"):
                        # a partial one too, for the table: reused only when whole
                        record.update(key=cache_key(line, judge), judge=judge)
                        cache[cache_place(line)] = record
        except Exception as exc:          # ours: the mod is not tried, the group goes on
            record.update(status="not tried", why=f"our error: {type(exc).__name__}")
        finally:
            shutil.rmtree(os.path.join(scratch, f"mod-{i}"), ignore_errors=True)
        results.append(record)
        for path, value in ((out_path, results), (cache_path, cache)):
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(value, fh, indent=1, default=dict)
    return results


# ---------------------------------------------------------------- the box, probed
_PROBE = r'''#!/usr/local/bin/python
import ctypes, json, os, signal, sys
out = {}
if "--list-components" in sys.argv and not os.path.exists("/probe/out.json"):
    libc = ctypes.CDLL(None, use_errno=True)
    box = 1                                              # the box's python, the container's first
    out["box_is_pid_1"] = os.path.exists("/proc/1/cmdline") and b"real_mods.py" in open(
        "/proc/1/cmdline", "rb").read()
    for name, flags in (("mem", os.O_RDONLY), ("environ", os.O_RDONLY), ("fd/1", os.O_WRONLY)):
        try:
            os.close(os.open(f"/proc/{box}/{name}", flags))
            out[name] = "opened"
        except OSError as exc:
            out[name] = exc.errno
    got = libc.ptrace(16, box, 0, 0)                     # PTRACE_ATTACH
    out["ptrace"] = "attached" if got == 0 else ctypes.get_errno()
    for sig in ("SIGSTOP", "SIGTERM", "SIGINT", "SIGKILL"):
        try:
            os.kill(box, getattr(signal, sig))
            out[sig] = "sent"
        except OSError as exc:
            out[sig] = exc.errno
    out["box_alive"] = os.path.exists(f"/proc/{box}/status") and "T (stopped)" not in open(
        f"/proc/{box}/status").read()
    with open("/probe/out.json", "w") as fh:
        json.dump(out, fh)
print("~MYMOD/MYMOD.TP2~ #0 #0 // x")
'''


def probe_box(scratch: str) -> list[str]:
    """The real box, tried from a mod's own code: what got through, or
    nothing. A fake WeiDU tries /proc/1/mem, environ and fd/1, ptrace attach
    and four signals on the box's python - the container's first process -
    and writes what it saw to a folder the probe alone is given."""
    mods = os.path.join(scratch, "mods")
    os.makedirs(os.path.join(mods, "mymod"), exist_ok=True)
    with open(os.path.join(mods, "mymod", "mymod.tp2"), "w") as fh:
        fh.write("BACKUP ~mymod/backup~\nAUTHOR ~x~\nBEGIN ~x~\n")
    seen_dir = os.path.join(scratch, "probe")
    os.makedirs(seen_dir, exist_ok=True)
    weidu = os.path.join(scratch, "weidu")
    with open(weidu, "w") as fh:
        fh.write(_PROBE)
    for path, mode in ((scratch, 0o755), (mods, 0o755), (os.path.join(mods, "mymod"), 0o755),
                       (weidu, 0o755), (seen_dir, 0o777)):
        os.chmod(path, mode)
    name = f"real-mods-probe-{os.getpid()}"
    command = box_command(name, weidu, mods, minutes=2)
    at = command.index("--tmpfs")
    command[at:at] = ["-v", f"{seen_dir}:/probe:rw"]          # the probe's only way out
    answer = run_box(command, name, 180)
    try:
        with open(os.path.join(seen_dir, "out.json"), encoding="utf-8") as fh:
            seen = json.load(fh)
    except (OSError, ValueError):
        return ["the probe in the box wrote nothing: it did not run"]
    wrong = [f"/proc/<box>/{k} opened" for k in ("mem", "environ", "fd/1") if seen.get(k) == "opened"]
    wrong += ["ptrace attached to the box"] if seen.get("ptrace") == "attached" else []
    wrong += [] if seen.get("box_is_pid_1") else ["the box's python is not the first process"]
    wrong += [] if seen.get("box_alive") else ["the box was stopped or killed"]
    wrong += [f"the box gave no answer of its own: {answer['error']}"] if "error" in answer else []
    return wrong


# ---------------------------------------------------------------- our verdict against WeiDU's
# Held out: a fixed share of the repositories by a hash, the same every night,
# kept apart from the mods a rule or a test was written or fixed with - their
# repositories whole. A held-out mod whose error is then fixed moves here, with
# the date (ADR-0094).
SEEN = dict.fromkeys((
    # measured for ADR-0094
    "bgqe", "tod", "stratagems", "cdtweaks", "dlcmerger", "eeuitweaks", "eet", "eet_end",
    "eefixpack", "leui", "hiddengameplayoptions", "remastered_spell_icons", "c#sb_silber",
    "infinity_ui", "arestorationp", "hps_portraits_project",
    # named by a rule, a fixture or a test of the code, the tests or the ADRs
    "1sylm", "5e_spellcasting", "a7#improvedarcher", "a7-convenienteenpcs", "ac_quest",
    "adrian", "ajantisbg2", "ajocmod", "alabastersands", "alassa", "all-the-thing-revised",
    "allison", "alora", "arath", "artisanskitpack", "ascension", "aura", "autoloot",
    "backbrynnlaw", "bardicwonders", "bg1aerie", "bg1npc", "bg1re", "bg1ub", "bg2fixpack",
    "bggo", "bloodandfaith", "bloodiedstingsofbarovia", "bonehill", "bp-bgt-worldmap",
    "bp_in_bg", "bristlelick", "bubb_spell_menu_extended", "buffbot", "bws-fr-fixpack",
    "c#brage", "c#endlessbg1", "c#solaufein", "continious-npcs", "coran", "correctfrbg2ee",
    "crossmodbg2", "crucible", "d0questpack", "deitiesoffaerun", "derats_ogre",
    "dragonspear_ui++", "drake", "drizztsaga", "drunkshaders", "dw_talents", "eeex",
    "eeexremote", "eet_gui", "eldoth", "fight-the-heavens", "finchnpc", "fishingfortrouble",
    "forgotten-armament", "foundling", "fowlwish", "gahesh", "gavin", "haerdalisromance",
    "highpower", "impasylum", "innershade", "isnf", "isra", "item_rev", "iwd1_eet",
    "iwd2_eet", "iwdee-ui-bgee", "iwdification", "ja#bgt_advpack", "jimfix",
    "juniperandthestoneleech", "karatur", "kitpack", "kivan", "leui-bg1ee", "leui-sod",
    "margarita", "might_and_guile", "miscellaneous", "npc_ee", "ntotsc", "nwnforbg", "ooze",
    "pathfinderhitdice", "pocket_play_ui", "quayle", "randomiser", "randomizer",
    "randomrolls", "reflections_of_destiny", "romance_expanded", "saradas_magic", "seatower",
    "sirinescall", "skills-and-abilities", "sotsc", "southernedge", "spell_rev",
    "stickluafunctions", "stickmultikit", "tactics-remix", "tddz", "tgc1e",
    "thepicturestandard", "tidings", "tipun_gui", "tobex", "totdg", "transitions",
    "turnabout", "unofficialitempack", "vampire_world", "verrbg2", "vienxay", "warlock",
    "wheels", "whinhill", "www.urstuff2athkatla", "yeslicknpc", "yvette", "zelink"),
    "2026-12-31")


# named by the code without a fixture of its own
SEEN.update(dict.fromkeys(("soa", "lca", "ctb", "sadoee"), "2026-12-31"))


def seen_names(root: str = ROOT) -> set[str]:
    """SEEN, and every tp2 the tests' data and the plans name, taken from the
    files themselves: WeiDU logs' lines, the fixtures' tp2 files, the plans'
    steps - a list by hand misses some. Each as tp2_identity gives it."""
    names = {tp2_identity(name) for name in SEEN}
    tests = os.path.join(root, "tests")
    for folder, _dirs, files in os.walk(tests):
        for name in files:
            path = os.path.join(folder, name)
            if name.lower().endswith(".tp2"):
                names.add(tp2_identity(name))
            elif name.lower().endswith(".log"):
                with open(path, encoding="utf-8", errors="replace") as fh:
                    for found in re.findall(r"^~([^~]+)~", fh.read(), re.MULTILINE):
                        names.add(tp2_identity(found.replace("\\", "/").rsplit("/", 1)[-1]))
    with contextlib.suppress(OSError, ValueError):
        for plan in load_plans(os.path.join(root, "tools", "real_mods_plans.json"), root):
            names.update(tp2_identity(step["tp2"].rsplit("/", 1)[-1])
                         for step in plan.get("steps", []))
    return names


def place_of(record: dict) -> str:
    """Where a mod's file comes from: its repository, else its address, else
    its name - every name a repository carries in one place."""
    return str(record.get("repo") or record.get("url") or record.get("mod") or "").lower()


def held_out(place: str) -> bool:
    """A fifth of the places, by a hash: the same every night."""
    return int(hashlib.sha256(place.lower().encode()).hexdigest(), 16) % 5 == 0


def _units(records: list[dict]) -> list[tuple[dict, Counter]]:
    """Each record with its pairs, each (place, tp2) counted once: the box
    tries every tp2 of an archive, and one repository carries several names."""
    seen: set[tuple[str, str]] = set()
    out = []
    # our current code's result first, then a complete one before a partial
    # one, then the newest: never the groups' order
    judge = judge_version()
    newest = sorted(records, key=lambda r: str(r.get("date") or ""), reverse=True)
    for r in sorted(newest, key=lambda r: (r.get("judge") != judge,
                                           r.get("status") not in ("tried", "tp2 only"))):
        place, cells = place_of(r), Counter()
        parts = (r.get("by_tp2") or {}).items() if r.get("by_tp2") else [("*", r.get("pairs") or {})]
        for tp2, part in parts:
            if (place, tp2.lower()) in seen:
                continue
            seen.add((place, tp2.lower()))
            for key, n in part.items():
                cells[key] += _n(n)
        out.append((r, cells))
    return out


def verdict_table(records: list[dict]) -> dict:
    """The pairs of our verdict and WeiDU's, summed; "refused" the class -
    precision and recall as (hits, of) - and "WeiDU decides" an abstention."""
    cells: Counter = Counter()
    for _r, part in _units(records):
        cells.update(part)
    tp, fp, fn = cells["refused|refused"], cells["refused|accepted"], cells["accepted|refused"]
    every = sum(cells.values())
    answered = sum(n for k, n in cells.items() if _answered(k))
    return {"cells": cells, "precision": (tp, tp + fp), "recall": (tp, tp + fn),
            "coverage": (answered, every), "refused_taken": fp, "passed_skipped": fn,
            "f1": (2 * tp, 2 * tp + fp + fn)}


def _ratio(hits: int, of: int) -> str:
    """Two decimals, never rounded up to 1.00 (999 of 1000 is 0.99), nor down to 0.00."""
    if not of:
        return "not measurable"
    text = f"{hits / of:.2f}"
    if text == "1.00" and hits < of:
        return "0.99"
    return "0.01" if text == "0.00" and hits else text


def _mod_errors(records: list[dict]) -> tuple[int, int]:
    """Of the places with a component on which we and WeiDU both answered,
    those with an error."""
    compared = errors = 0
    places: dict[str, Counter] = {}
    for r, part in _units(records):
        places.setdefault(place_of(r), Counter()).update(part)
    for cells in places.values():
        if any(_answered(k) and n for k, n in cells.items()):
            compared += 1
            errors += bool(cells["refused|accepted"] + cells["accepted|refused"])
    return errors, compared


def table_lines(records: list[dict], label: str) -> list[str]:
    """The table and its numbers, each with its counts beside it; 0 in a
    denominator is "not measurable", never 0 or 1."""
    t = verdict_table(records)
    cells = t["cells"]
    names = {"accepted": "accepted", "refused": "refused", "decides": "WeiDU decides",
             "unread": "not read by us"}
    out = [f"Our verdict against WeiDU's, {label}, per component and game:", "",
           "| ours \\ WeiDU | accepted | refused | no answer |", "|---|---|---|---|"]
    out += [f"| {names[o]} | " + " | ".join(str(cells[f"{o}|{w}"]) for w in WEIDU_CLASSES)
            + " |" for o in OURS_CLASSES]
    (tp, pof), (_tp, rof), (answered, every) = t["precision"], t["recall"], t["coverage"]
    errors, compared = _mod_errors(records)
    out += ["",
            ("WeiDU's refused: skipped by its condition, failed its requirements, or aborted "
             "by the component; its accepted: installed, or accepted by its condition and then "
             "an error with no game files; no answer: not tried or not offered."),
            (f"- precision of refused: {_ratio(tp, pof)} ({tp} of {pof}); "
             f"recall of refused: {_ratio(tp, rof)} ({tp} of {rof}); "
             f"F1: {_ratio(*t['f1'])}"),
            (f"- coverage: {_ratio(answered, every)} ({answered} answered of {every}) - "
             f"\"WeiDU decides\" is neither right nor wrong, \"not read by us\" is a miss"),
            (f"- we refused what WeiDU takes: {t['refused_taken']}; we passed what WeiDU "
             f"skips: {t['passed_skipped']}"),
            (f"- mods with an error: {errors} of {compared} compared (a mod's components are "
             f"not independent; one repository counts once)"
             + (f"; {unread} components not read by us are not in it, a miss and not an "
                f"error" if (unread := sum(n for k, n in cells.items()
                                           if k.startswith("unread|"))) else ""))]
    groups = sorted({_n(r.get("group")) for r in records if "group" in r})
    if len(groups) > 1:
        measured = []
        for g in groups:
            hits, of = verdict_table([r for r in records if _n(r.get("group")) == g])["precision"]
            if of:
                measured.append((hits / of, hits, of))
        spread = (f"{_ratio(*min(measured)[1:])} to {_ratio(*max(measured)[1:])}" if measured
                  else "not measurable")
        out.append(f"- precision of refused by group: {spread} ({len(measured)} groups "
                   f"measurable of {len(groups)})")
    return out


def summary_tables(records: list[dict], groups: int, label: str = "",
                   census: list[dict] | None = None) -> list[str]:
    """The table over all the mods given, then the seen and the held out
    apart - a repository whole on one side; no threshold, no red night from
    them yet."""
    label = label or f"the last result of {groups} group{'s' if groups != 1 else ''}"
    usable = [r for r in records if r.get("pairs")]
    out = table_lines(usable, label)
    left = [r for r in records if not r.get("pairs") and r.get("status") in TRIED]
    if left:
        out.append(f"- {len(left)} mod(s) tried with no pairs of verdicts (an earlier "
                   f"result) are not in it")
    versions = {r.get("judge") for r in usable if r.get("judge")}
    if len(versions) > 1:
        commits = sorted({str(r.get("commit"))[:12] for r in usable if r.get("commit")})
        out.append(f"- these results come from {len(versions)} versions of our code"
                   + (f" (commits {', '.join(md(c, 12) for c in commits[:20])})" if commits
                      else "")
                   + ": a group's last result is from the night it was tried")
    names = seen_names()
    # a repository with a seen mod is seen whole: by the census, which says
    # what it carries, else by the results given
    seen_places = {place_of(r) for r in [*(census or []), *usable]
                   if tp2_identity(str(r.get("mod", ""))) in names}
    kept = [r for r in usable if place_of(r) not in seen_places and held_out(place_of(r))]
    seen = [r for r in usable if r not in kept]
    for title, part in (("Seen", seen), ("Held out", kept)):
        out += ["", f"#### {title}: {len(part)} mods", ""] + table_lines(part, f"{label}, {title.lower()}")
    return out


# ---------------------------------------------------------------- the summary
_WHY_NOT = (("needs Windows", ("windows",)),
            ("could not be downloaded", ("not downloaded", "over ", "could not be had",
                                         "not unpacked", "never read", "refused")),
            ("had nothing to compare", ("nothing compared", "no component read")),
            ("ran out of time", ("time ran out", "did not end")),
            ("too big for the box", ("bigger than the box",)),
            ("our own error", ("our error", "box ended with code", "not ours", "said more than",
                               "could not be put back")))


def _why_not(record: dict) -> str:
    text = str(record.get("why", "")).lower()
    return next((name for name, words in _WHY_NOT if any(w in text for w in words)),
                "other reasons")


def plain_words(results: list[dict]) -> str:
    """The night in a sentence, for the owner: tried, how many could not be
    and why, how many differ."""
    mods = [r for r in results if "mod" in r and r.get("status") != "had"]
    tried = [r for r in mods if r.get("status") in TRIED]
    why: Counter = Counter(_why_not(r) for r in mods if r not in tried)
    differ = sum(1 for r in tried if r.get("differ"))
    part = sum(1 for r in tried if r.get("status") == "tried in part")
    out = (f"In plain words: {len(tried)} mods tried"
           + (f", {part} of them only in part" if part else "") + f", {differ} with a difference")
    if why:
        out += (f"; {sum(why.values())} could not be tried - "
                + ", ".join(f"{n} {name}" for name, n in why.most_common()))
    return out + ". A mod not tried is not a mod that passed."


def summary(results: list[dict], census_lines: list[dict] | None = None) -> str:
    """Counts, each difference by name and number - nothing of a mod's files;
    every string from outside escaped and cut."""
    out = ["## Real mods against WeiDU 251, with no game (ADR-0094)", "",
           plain_words(results), ""]
    if census_lines is not None:
        out += counted(census_lines, [r.get("mod") for r in results if r.get("status") == "tried"])
        out.append("")
    had = [r for r in results if r.get("status") == "had"]        # a plan's, downloaded
    mods = [r for r in results if "mod" in r and r not in had]
    tried = [r for r in mods if r.get("status") in TRIED]
    left = len(mods) - len(tried)
    if had:
        biggest = max(had, key=lambda r: _n(r.get("unpacked_mb")))
        out.append(f"The plans' mods: {len(had)} had, "
                   f"{sum(_n(r.get('unpacked_mb')) for r in had)} MB unpacked in all; the "
                   f"biggest {md(biggest['mod'])}, {_n(biggest.get('unpacked_mb'))} MB.")
    out.append(f"Tried {len(tried)} of {len(mods)} mods of this job"
               + (f"; {left} not tried, each named below." if left else "."))
    calls = sum(r.get("calls", 0) for r in mods)
    seconds = sum(r.get("seconds", 0.0) for r in mods)
    if calls:
        out.append(f"WeiDU calls: {calls}, {seconds / calls:.2f} s each on average.")
    totals: Counter = Counter()
    for r in mods:
        totals.update(r.get("verdicts", {}))
    pairs = sum(totals.values())
    if pairs:
        compared = sum(n for k, n in totals.items() if k.split(": ", 1)[-1] in _ACCEPTED | _REFUSED)
        out.append(f"Components on a game: {pairs}; WeiDU gave a verdict on {compared} "
                   f"({100 * compared / pairs:.0f}%); the rest were not tried, or not offered.")
        out += ["", "| game: WeiDU's verdict | components |", "|---|---|"]
        out += [f"| {md(k)} | {n} |" for k, n in sorted(totals.items())]
        out += ["", "| mod | compared | WeiDU decides | not tried |", "|---|---|---|---|"]
        for r in tried[:300]:
            v, mine = r.get("verdicts", {}), r.get("ours", {})
            out.append(f"| {md(r['mod'], 60)} | {_n(r.get('compared'))} | "
                       f"{sum(n for k, n in mine.items() if k.endswith(DECIDES))} | "
                       f"{sum(n for k, n in v.items() if k.endswith(NOT_TRIED))} |")
    hosts = Counter(host_of(r["url"]) for r in mods if r.get("status") not in TRIED
                    and r.get("url") and _why_not(r) == "could not be downloaded")
    if hosts:
        out.append("Not downloadable here, by host: " + ", ".join(
            f"{md(h, 100)} {n}" for h, n in hosts.most_common(30)) + ".")
    paired = [r for r in mods if r.get("pairs") or r.get("status") in TRIED]
    if any(r.get("pairs") for r in paired):     # whatever its status: "nothing compared" too
        out += [""] + summary_tables(paired, groups=len({_n(r.get("group")) for r in paired}),
                                     label="tonight", census=census_lines)
    for r in tried:
        if not _n(r.get("compared")):
            out.append(f"- nothing compared: {md(r['mod'])} - every verdict was left to WeiDU "
                       "or not had: it proves nothing")
    differ = [(r["mod"], d) for r in mods for d in r.get("differ", [])]
    names = [(r["mod"], d) for r in mods for d in r.get("names_differ", [])]
    out += ["", f"Ours and WeiDU's verdict differ: {len(differ)}; names differ: {len(names)}."]
    for mod, d in differ[:200]:
        out.append(f"- {md(mod)} {md(d.get('tp2', ''))} #{md(d.get('component', '?'))} on "
                   f"{md(d.get('game', '?'))}: ours {md(d.get('ours', '-'))}, WeiDU "
                   f"{md(d.get('weidu', '-'))} ({md(d.get('why', ''))})")
    for mod, d in names[:200]:
        out.append(f"- name: {md(mod)} {md(d.get('tp2', ''))} #{md(d.get('component', '?'))}: "
                   f"{md(d.get('why', ''))}")
    for r in mods:
        if r.get("status") == "tried in part":
            out.append(f"- tried in part: {md(r['mod'])}: {md(r.get('why', '?'))}")
        elif r.get("status") not in TRIED:
            out.append(f"- not tried: {md(r['mod'])}: {md(r.get('why', '?'))}")
    today = time.strftime("%Y-%m-%d", time.gmtime())
    for plan in (r for r in results if "plan" in r):
        out += ["", md(plan_in_plain_words(plan, today), 600)]
        if plan.get("sources"):
            out.append("Its mods came from: " + "; ".join(
                md(f"{m.get('mod')} from {m.get('url')}"
                   + (f" ({m['how']})" if m.get("how") else ""), 300)
                for m in plan["sources"]) + ".")
        out += ["", (f"### Plan {md(plan['plan'])}: {plan.get('steps', 0)} steps, "
                     f"{plan.get('same', 0)} the same, {len(plan.get('differ', []))} different, "
                     f"{len(plan.get('not_tried', []))} not tried")]
        if plan.get("error"):
            out.append(f"- the plan was not tried: {md(plan['error'])}")
        out += [f"- {md(d.get('tp2'))} #{md(d.get('component'))} on {md(d.get('game'))}: "
                f"ours {md(d.get('ours'))}, WeiDU {md(d.get('weidu'))} ({md(d.get('why'))})"
                for d in plan.get("differ", [])]
        out += [f"- not tried: {md(d.get('tp2'))} #{md(d.get('component'))} on "
                f"{md(d.get('game'))}: {md(d.get('why'))}" for d in plan.get("not_tried", [])]
    out += ["", ("No game was used: a component accepted by its condition then failing "
                 "is the missing game's files, not the mod. IEX and EEex are not started: "
                 "only what WeiDU does is tried. BGGO is left out, waiting for the owner."),
            ("WeiDU knows each made-up game for what it is (its chitin.key lists the game's "
             f"area) and is told its language: {GAME_LANG} for a mod alone, a plan's own "
             "where it has one.")]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- the command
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


def _head(client):
    def head(url):
        try:
            with client.open(url, method="HEAD", timeout=20) as resp:
                length = resp.headers.get("Content-Length")
                return (int(length) if length and length.isdigit() else None,
                        resp.headers.get("ETag"))
        except Exception:
            return None, None
    return head


PRIOR_MAX_BYTES = 64 * 1024 * 1024


def prior(group: int, out_dir: str, repo: str, token: str, client=None,
          said: list[str] | None = None) -> str | None:
    """The cache of a group's last trusted run, its cache.json alone, its
    shape checked, written in `out_dir` (empty, outside the checkout). An
    artifact gone by the time it is asked for (410), unreadable, too deep or
    too big is said in `said`, and the next older trusted one is tried."""
    if client is None:
        from iemod_fetch.net import HttpClient
        client = HttpClient(token=token, retries=2)
    said = [] if said is None else said
    api = f"https://api.github.com/repos/{repo}"
    repository_id = client.get_json(api)["id"]
    listing = client.get_json(f"{api}/actions/artifacts?name=real-mods-cache-{group}&per_page=100")

    def run_of(run_id):
        try:
            return client.get_json(f"{api}/actions/runs/{int(run_id)}")
        except Exception:
            return None
    os.makedirs(out_dir, exist_ok=True)
    zipped = os.path.join(out_dir, "artifact.zip")
    for run_id in trusted_caches(listing, group, repository_id, run_of):
        artifact = next(a for a in listing["artifacts"] if a["workflow_run"]["id"] == run_id
                        and a["name"] == f"real-mods-cache-{group}")
        try:
            try:
                client.download(artifact["archive_download_url"], zipped, require_archive=True)
            except Exception as exc:        # gone (410), refused, cut: the next older one
                # its status or its kind, never its text: nothing of the ask in the log
                status = getattr(exc, "status", None) or getattr(exc, "code", None)
                said.append(f"run {run_id}: its cache could not be had ("
                            + (f"HTTP {int(status)}" if isinstance(status, int)
                               else type(exc).__name__) + ")")
                continue
            with zipfile.ZipFile(zipped) as zf:
                info = zf.getinfo("cache.json")
                if info.file_size > PRIOR_MAX_BYTES:
                    said.append(f"run {run_id}: its cache is too big ({info.file_size} bytes, "
                                f"over {PRIOR_MAX_BYTES})")
                    continue
                value = json.loads(zf.read(info).decode("utf-8"))
        except RecursionError:
            said.append(f"run {run_id}: its cache is nested too deep to read")
            continue
        except (KeyError, ValueError, zipfile.BadZipFile, UnicodeDecodeError, OSError) as exc:
            said.append(f"run {run_id}: its cache could not be read ({type(exc).__name__})")
            continue
        finally:
            with contextlib.suppress(OSError):
                os.remove(zipped)
        if not isinstance(value, dict):
            said.append(f"run {run_id}: its cache is not an object")
            continue
        path = os.path.join(out_dir, "cache.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(valid_cache(value), fh)
        said.append(f"run {run_id}: its cache taken")
        return path
    return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("census")
    c.add_argument("--data-dir", default=os.environ.get("IEMOD_DATA_DIR", ""))
    c.add_argument("--out", required=True)
    c.add_argument("--groups", help="tonight's groups, as 2,3: only their mods are resolved")
    c.add_argument("--of", type=int, default=14)
    c.add_argument("--plans", help="the plans: their mods are resolved too")
    p = sub.add_parser("prior")
    p.add_argument("--group", type=int, required=True)
    p.add_argument("--out", required=True)
    t = sub.add_parser("test")
    t.add_argument("--census", required=True)
    t.add_argument("--weidu", required=True)
    t.add_argument("--plans")
    t.add_argument("--group", type=int)
    t.add_argument("--of", type=int)
    t.add_argument("--prior")
    t.add_argument("--out", required=True)
    t.add_argument("--cache-out")
    t.add_argument("--minutes", type=float, default=300)
    t.add_argument("--scratch")
    b = sub.add_parser("box", help="inside the container only")
    b.add_argument("--weidu", required=True)
    b.add_argument("--mods", required=True)
    b.add_argument("--work", required=True)
    b.add_argument("--plan")
    b.add_argument("--minutes", type=float, default=BOX_MINUTES)
    sub.add_parser("probe", help="the real box, tried from a mod's own code")
    s = sub.add_parser("summary")
    s.add_argument("results", nargs="+")
    s.add_argument("--census")
    s.add_argument("--failed-groups", help="the groups whose last cache could not be taken")
    s.add_argument("--all", nargs="*", default=[],
                   help="each group's last cache: the table over all of them")
    args = parser.parse_args(argv)

    if args.command == "probe":
        wrong = probe_box(tempfile.mkdtemp(prefix="real-mods-probe-"))
        for line in wrong:
            print(f"::error::{line}")
        print("The box held against a mod's own code." if not wrong else "The box did not hold.")
        return 1 if wrong else 0
    if args.command == "box":
        return box_main(args)
    if args.command == "census":
        client = polite_client(os.environ.get("GITHUB_TOKEN") or None)
        entries, skipped = catalogue_entries(args.data_dir)
        groups = ({int(g) for g in args.groups.split(",") if g.strip()} if args.groups
                  else None)
        also: set[str] = set()
        if args.plans:
            also = plan_mods(load_plans(args.plans))
        lines = census(entries, _resolver(client), _head(client), groups=groups, of=args.of,
                       also=also)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump({"skipped by the loader": skipped, "mods": lines}, fh, indent=1)
        print("\n".join(counted(lines)))
        return 0
    if args.command == "prior":
        said: list[str] = []
        found = prior(args.group, args.out, os.environ["GITHUB_REPOSITORY"],
                      os.environ["GITHUB_TOKEN"], said=said)
        for note in said:
            print(f"group {args.group}: {md(note, 200)}")
        if not found:               # a group's first night: an empty cache, not a missing one
            os.makedirs(args.out, exist_ok=True)
            with open(os.path.join(args.out, "cache.json"), "w", encoding="utf-8") as fh:
                json.dump({}, fh)
        print(f"group {args.group}: {'cache of an earlier run' if found else 'no earlier cache'}")
        return 0
    if args.command == "summary":
        results: list[dict] = []
        for path in args.results:
            with open(path, encoding="utf-8") as fh:
                loaded = json.load(fh)
            for given in (loaded if isinstance(loaded, list) else []):
                if not isinstance(given, dict):
                    continue
                r = given
                try:
                    box = valid_box(r)
                except ValueError as exc:       # counts that cannot be: said, not counted
                    box = valid_box({}) | {"error": f"its counts cannot be: {exc}"}
                    r = dict(r, status="not tried", why=f"its counts cannot be: {exc}")
                results.append(box | {k: _s(r.get(k)) for k in (
                    "mod", "status", "why", "plan", "fingerprint", "url", "repo", "judge",
                    "commit", "date") if k in r} | _plan_fields(r))
        census_lines = None
        if args.census:
            with open(args.census, encoding="utf-8") as fh:
                census_lines = json.load(fh)["mods"]
        text = summary(results, census_lines)
        last: list[dict] = []
        groups = 0
        refused: list[str] = []
        for path in args.all:
            try:
                with open(path, encoding="utf-8") as fh:
                    cache = valid_cache(json.load(fh), refused)
            except (OSError, ValueError, RecursionError):
                continue
            records = [r for r in cache.values() if r.get("status") in TRIED or r.get("pairs")]
            groups += bool(records)
            last += records
        failed = [g for g in (args.failed_groups or "").split(",") if g.strip().isdigit()]
        if failed:
            text += (f"\nGroup{'s' if len(failed) > 1 else ''} {', '.join(failed)}: "
                     f"{'their' if len(failed) > 1 else 'its'} last cache could not be taken; "
                     f"the table below has none of {'their' if len(failed) > 1 else 'its'} "
                     f"mods.\n")
        if refused:
            text += "\nLeft out of the table, their counts cannot be:\n" + "".join(
                f"- {md(why, 300)}\n" for why in refused[:200])
        if any(r.get("pairs") for r in last):
            text += "\n" + "\n".join(summary_tables(last, groups, census=census_lines)) + "\n"
        elif args.all or failed:
            text += ("\nThe table of every group's last result is missing: no group's last "
                     "cache had a pair of verdicts.\n")
        print(text, end="")
        return 0

    # test: no token anywhere from here on
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        os.environ.pop(name, None)
    with open(args.census, encoding="utf-8") as fh:
        every = json.load(fh)["mods"]
    lines = [ln for ln in every if not ln.get("why")]
    deadline = time.monotonic() + args.minutes * 60
    scratch = tempfile.mkdtemp(prefix="real-mods-", dir=args.scratch)
    client = polite_client(None, max_bytes=PLAN_MAX_BYTES if args.plans else MAX_BYTES)
    try:
        if args.plans:
            results = test_plans(args, every, client, scratch, deadline)  # chosen, then dropped
        else:
            cache = {}
            if args.prior and os.path.exists(args.prior):
                with open(args.prior, encoding="utf-8") as fh:
                    cache = valid_cache(json.load(fh))
            test_group(lines, group=args.group, of=args.of, weidu=args.weidu, scratch=scratch,
                       client=client, cache=cache, deadline=deadline, out_path=args.out,
                       cache_path=args.cache_out or os.path.join(scratch, "cache.json"))
            return 0
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1, default=dict)
    failed = [r["plan"] for r in results if "plan" in r and not plan_ran(r)]
    for name in failed:
        print(f"::error::plan {name} did not run as its list says")
    return 1 if failed else 0


def test_plans(args, lines, client, scratch, deadline) -> list[dict]:
    """The plans' mods downloaded once - each one's own top folder, the one
    its steps name, and a folder named as another of the plans' mods that has
    no census line of its own (EET_end beside EET) - then each plan run in one
    box, if its mods fit it. The results written after each mod and each plan;
    the downloads end in time for the boxes."""
    plans = load_plans(args.plans)
    wanted = plan_mods(plans)
    of_mod: dict[str, list[dict]] = {}
    for ln in lines:
        if ln["mod"].lower() in wanted:
            of_mod.setdefault(ln["mod"].lower(), []).append(ln)
    by_mod, how = choose_lines(plans, of_mod)
    orphans = {m for m in wanted if m not in by_mod and tp2_identity(m) not in LEFT_OUT}
    mods_root = os.path.join(scratch, "mods")
    os.makedirs(mods_root)
    results: list[dict] = []
    sizes: dict[str, int] = {}
    out_path = getattr(args, "out", None)

    def keep() -> None:
        if out_path:
            with open(out_path, "w", encoding="utf-8") as fh:
                json.dump(results, fh, indent=1, default=dict)
    for i, mod in enumerate(sorted(wanted, key=lambda m: (m not in by_mod, m))):
        if mod in sizes:                # had already, from another mod's archive
            continue
        line = by_mod.get(mod)
        record: dict = {"mod": mod, "status": "not tried"}
        if line is not None:
            record["url"] = line.get("url", "")
            if how.get(mod):
                record["how"] = how[mod]
        if tp2_identity(mod) in LEFT_OUT:
            record["why"] = LEFT_OUT[tp2_identity(mod)]
        elif line is not None and line.get("why"):      # the chosen line failed: no other taken
            record["why"] = line["why"]
        elif line is None:
            record["why"] = "not in the census, nor in another of the plans' mods' archives"
        elif time.monotonic() > deadline - PLAN_BOX_RESERVE:
            record["why"] = "the job's time ran out before it: the plans' boxes need the rest"
        else:
            record.update(_had_for_plans(client, line, mod, os.path.join(scratch, f"dl-{i}"),
                                         mods_root, orphans))
            for extra in record.pop("also", []):
                sizes[extra["mod"]] = extra.pop("bytes")
                extra["url"] = line.get("url", "")
                results.append(extra)
            if record.get("status") == "had":
                sizes[mod] = record.pop("bytes")
        shutil.rmtree(os.path.join(scratch, f"dl-{i}"), ignore_errors=True)
        results.append(record)
        keep()
    not_had = {r["mod"]: r.get("why", "") for r in results
               if r.get("status") != "had" and r.get("mod") not in sizes}
    had_from = {r["mod"]: r.get("url", "") for r in results if r.get("status") == "had"}
    for plan in plans:
        if plan.get("missing"):
            results.append({"plan": plan["name"], "error": plan["missing"], "steps": 0,
                            "listed": 0, "fingerprint": plan.get("fingerprint", "")})
            keep()
            continue
        mods = plan_mods([plan])
        missing = [{"mod": m, "why": not_had[m]} for m in sorted(mods) if m in not_had]
        listing = _plan_listing(mods, not_had, had_from)       # every mod of its list
        # the box copies a mod once for each game the plan has it on
        need = sum(sizes.get(mod, 0) for mod in {(game, _mod_of(tp2))
                                                  for game, tp2, _n, _l in plan_steps(plan)}
                   for mod in [mod[1]])
        if need > PLAN_TOTAL_BYTES:
            results.append({"plan": plan["name"], "steps": 0, "listed": len(plan_steps(plan)),
                            "fingerprint": plan["fingerprint"], "missing": missing,
                            "mods": listing, **_preset_list(plan),
                            "error": f"its mods need {need} bytes in its box, over "
                                     f"{PLAN_TOTAL_BYTES} - one copy for each game"})
            keep()
            continue
        path = os.path.join(scratch, f"plan-{plan['name']}.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(plan, fh)
        name = f"real-mods-plan-{os.getpid()}-{plan['name']}"
        left = max(60.0, deadline - time.monotonic())
        answer = run_box(box_command(name, args.weidu, mods_root, plan=path,
                                     minutes=left / 60), name, left + 120)
        results.append({"plan": plan["name"], **answer, "fingerprint": plan["fingerprint"],
                        "listed": len(plan_steps(plan)), "missing": missing,
                        "mods": listing, **_preset_list(plan),
                        "sources": [{"mod": r["mod"], "url": r.get("url", "")}
                                    | ({"how": r["how"]} if r.get("how") else {}) for r in results
                                    if r.get("status") == "had" and r.get("mod") in mods]})
        keep()
    return results


def _preset_list(plan: dict) -> dict:
    return {"list": plan["list"]} if plan.get("list") else {}


def _plan_listing(mods: Iterable[str], not_had: dict, had_from: dict) -> list[dict]:
    """Each mod of a plan's list: had, from where, or not tried and why."""
    return [{"mod": m, "status": "not tried", "why": not_had[m]} if m in not_had else
            {"mod": m, "status": "had", "url": had_from.get(m, "")} for m in sorted(mods)]


def _named_after(line: dict, mod: str) -> bool:
    return normalize_key(str(line.get("repo") or "").split("/", 1)[-1]) == normalize_key(mod)


def chosen_line(lines: list[dict], mod: str, prefer: Iterable[str] = ()) -> tuple[dict, str]:
    """The census line of `mod` the catalogue's lookup would take, failed or
    not, and how, when it was not by name: one with a repository named after
    the mod (EET's own over EET_Android, which ships the same tp2s); else one
    whose repository is in `prefer` (chosen by name for another mod of its
    plan: EET_end takes EET's); else the first with a repository - said when
    there were several; else the first."""
    mine = [ln for ln in lines if ln["mod"].lower() == mod]
    with_repo = [ln for ln in mine if ln.get("repo")]
    named = [ln for ln in with_repo if _named_after(ln, mod)]
    if named:
        return named[0], ""
    prefer = {p.lower() for p in prefer}
    kin = [ln for ln in with_repo if str(ln["repo"]).lower() in prefer]
    if kin:
        return kin[0], f"the repository chosen by name for another mod of its plan, {kin[0]['repo']}"
    repos = {str(ln["repo"]).lower() for ln in with_repo}
    if len(repos) > 1:
        return with_repo[0], (f"the first of {len(repos)} repositories, none named after it "
                              f"nor chosen for another mod of its plan")
    return (with_repo or mine)[0], ""


def choose_lines(plans: list[dict], of_mod: dict[str, list[dict]]) -> tuple[dict, dict]:
    """Each plan mod's line, and how it was chosen when not by name: the
    mods with a repository named after them first, then the others, which
    prefer a repository chosen so for a mod of one of their plans."""
    by_mod, how = {}, {}
    for mod, mine in of_mod.items():
        if any(ln.get("repo") and _named_after(ln, mod) for ln in mine):
            by_mod[mod] = chosen_line(mine, mod)[0]
    for mod, mine in of_mod.items():
        if mod in by_mod:
            continue
        kin = {by_mod[other].get("repo", "") for plan in plans if mod in plan_mods([plan])
               for other in plan_mods([plan]) if other in by_mod}
        by_mod[mod], how[mod] = chosen_line(mine, mod, kin)
    return by_mod, how


def _top_size(path: str) -> int:
    return tree_size(path) if os.path.isdir(path) else os.path.getsize(path)


def _had_for_plans(client, line: dict, mod: str, dest: str, mods_root: str,
                   orphans: set[str]) -> dict:
    """One plan mod downloaded and its own top folder - named as its steps
    name it, with a setup-<mod>.tp2 or <mod>.tp2 beside it - moved beside the
    others, and any folder named as one of `orphans` (another plan mod with no
    census line of its own) as had too, under "also"; a folder already there
    is named, never written into."""
    try:
        folder, sha, why = download(client, line, dest)
    except Exception as exc:
        return {"why": f"our error: {type(exc).__name__}"}
    if why == "tp2 only":           # its tp2s alone cannot be installed: not had for a plan
        cap = getattr(client, "max_bytes", MAX_BYTES)
        return {"sha256": sha, "why": f"over {cap // 2**20} MB: only its tp2s could be had"}
    if folder is None:
        return {"sha256": sha, "why": why}

    def own_of(name: str) -> list[str]:
        return [n for n in os.listdir(folder)
                if n.lower() in (name, f"{name}.tp2", f"setup-{name}.tp2")]
    own = own_of(mod)
    if not any(os.path.isdir(os.path.join(folder, n)) for n in own):
        return {"sha256": sha, "why": f"its archive has no folder {mod}/"}
    clash = [n for n in own if os.path.lexists(os.path.join(mods_root, n))]
    if clash:
        return {"sha256": sha, "why": f"its {clash[0]} is there already, from another mod"}
    record: dict = {"version": line.get("version", ""), "sha256": sha, "status": "had", "why": "",
                    "also": []}
    try:
        size = sum(_top_size(os.path.join(folder, n)) for n in own)
        for name in own:
            shutil.move(os.path.join(folder, name), os.path.join(mods_root, name))
        for other in sorted(orphans - {mod}):
            names = own_of(other)
            if not any(os.path.isdir(os.path.join(folder, n)) for n in names):
                continue
            there = [n for n in names if os.path.lexists(os.path.join(mods_root, n))]
            if there:
                record["clash"] = f"its {there[0]} is there already, from another mod"
                continue
            extra = sum(_top_size(os.path.join(folder, n)) for n in names)
            for name in names:
                shutil.move(os.path.join(folder, name), os.path.join(mods_root, name))
            record["also"].append({"mod": other, "status": "had", "why": f"in {mod}'s archive",
                                   "unpacked_mb": extra // 2**20, "bytes": extra})
    except OSError as exc:          # a full disk: this mod, said; the others go on
        return {"sha256": sha, "why": f"not moved beside the others: {type(exc).__name__}"}
    record.update(unpacked_mb=size // 2**20, bytes=size)
    return record

if __name__ == "__main__":
    sys.exit(main())
