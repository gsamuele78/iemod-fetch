"""
install-plan/timeline.log (ADR-0086): what an install did and when, one line
for each fact, for a person to read when it stops.

    === Install started 2026-12-30 13:24:12 +0100; 850 component(s) planned
    2026-12-30 13:24:12 +0100  start     ub.tp2 #0 (Restorations), 1 of 850
    2026-12-30 13:29:12 +0100  quiet     ub.tp2 #0 (Restorations): still at work or ...
    2026-12-30 13:29:40 +0100  question  ub.tp2 #0 (Restorations) asks, waiting for ...

Each line is written as it happens and flushed, so a program killed leaves it.
A silence is said at 1, 5 and 10 minutes, then every 10. WeiDU's own words are
the mods' (results.Words): where they are not known, the game's WeiDU.log says
whether a component went in. A file that cannot be written is said once, and
the install goes on.
"""
import contextlib
import datetime as dt
import functools
import logging
import os
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from . import results as verdicts
from .atomic import replace
from .prompts import Key

FILE, PREVIOUS = "timeline.log", "timeline.previous.log"
SAID_AT = (60.0, 300.0, 600.0)       # seconds of silence; then every THEN_EVERY
THEN_EVERY = 600.0
LONGEST = 240                        # of a mod's text on one line
NOT_IN = "not installed"
_SOURCES = {"player": "from the player", "recorded": "recorded in the plan",
            "by question": "given before the install", "EET": "BG:EE's folder"}


_LOG = logging.getLogger("iemod_fetch.install")


def _harmless[**P, R](call: Callable[P, R]) -> Callable[P, R | None]:
    """The install goes on whatever goes wrong in here: said once in the
    program's log, and the timeline ends there."""
    @functools.wraps(call)
    def guarded(*args: P.args, **kwargs: P.kwargs) -> R | None:
        own: Any = args[0]
        if own.broken:
            return None
        try:
            return call(*args, **kwargs)
        except Exception as exc:
            _LOG.exception("%s stops here", FILE)
            own.fault(exc)
            return None
    return guarded


def open_file(path: str):
    return open(path, "a", encoding="utf-8", errors="replace", newline="\n")


def stamp(when: float) -> str:
    """Local time with its offset from UTC, the same on every system."""
    return dt.datetime.fromtimestamp(when).astimezone().strftime("%Y-%m-%d %H:%M:%S %z")


# mod_installer's own last word, and WeiDU's on a number a mod does not have
_OWN_WORD = re.compile(r"^\[\S+ +ERROR +mod_installer[\w:]*\] *(?P<said>.*\S)")
_SAYS_NOTHING = ("Weidu command failed", "Weidu process", "Dumping log")
_NO_SUCH = re.compile(r"^WARNING: mod .* does not have a component \d+")


_PATH_START = re.compile(r"(?:^|[^\w/\\.])((?:[A-Za-z]:)?[/\\]+(?=[^\s/\\]))")


def plain(text: object, limit: int = LONGEST) -> str:
    """A mod's text on one line: no control character, no mark that turns the
    reading, not longer than `limit`."""
    said = " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())
    if len(said) <= limit:
        return said
    # nothing is left in part: half a path, or half a name, is not known any more
    # by what takes the player's out of the diagnostic zip
    said = said[:limit - 3]
    paths = [match.start(1) for match in _PATH_START.finditer(said)]
    return (said[:paths[-1]] if paths else said.rpartition(" ")[0]).rstrip() + "..."


def clean(line: str) -> str:
    """A line without control characters, its spaces as they are."""
    return "".join(c if c.isprintable() else " " for c in line)


def lasted(seconds: float) -> str:
    seconds = max(0.0, seconds)                 # a clock may be put back meanwhile
    minutes = int(seconds // 60)
    if not minutes:
        return f"{seconds:.0f} s"
    hours, minutes = divmod(minutes, 60)
    return " ".join([f"{hours} h"] * bool(hours) + [f"{minutes} min"] * bool(minutes))


def clock_time(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600:02}:{whole // 60 % 60:02}:{whole % 60:02}"


def _why(errors: Sequence[str]) -> str:
    """The errors that ended a component on one line: the first may be one the
    mod caught, the last ones are what stopped it (results.shown_errors)."""
    return " / ".join(plain(line) for line in verdicts.shown_errors(list(errors), 2))


def _stopped_at(found: Sequence[verdicts.Result], begun: int) -> verdicts.Result | None:
    """The component an install that failed stopped at: the last of the
    `begun` ones, unless it ended well; else the last WeiDU gave up on; else
    the first not reached after all that were; else one WeiDU said was in and
    its log does not list (a `note`)."""
    bad = (verdicts.ERRORS, verdicts.NOT_REACHED)
    if 0 < begun <= len(found) and found[begun - 1].status in bad:
        return found[begun - 1]
    failed = [r for r in found if r.status == verdicts.ERRORS]
    if given_up := [r for r in failed if not r.note]:
        return given_up[-1]
    reached = max((n for n, r in enumerate(found) if r.status != verdicts.NOT_REACHED), default=-1)
    if reached + 1 < len(found):
        return found[reached + 1]
    return failed[-1] if failed else None


class Timeline:
    """The file, and what is going on (`now`: also in run.json)."""

    def __init__(self, folder: str | None, clock: Callable[[], float]) -> None:
        self.folder, self.clock = folder, clock
        self.complain: Callable[[str], None] = lambda _text: None
        self.changed: Callable[[], None] = lambda: None        # `now` did
        # whether the WeiDU.log of the game this run's nth component goes into
        # lists it; None: not known
        self.in_game: Callable[[Key, int], bool | None] = lambda _key, _nth: None
        self.words = verdicts.Words()
        self.broken = False
        self.now: dict[str, Any] = {}
        self._file: Any = None
        self._labels: dict[Key, str] = {}
        self._total = self._count = self._quiet = 0
        self._current: Key | None = None
        self._todo: list[Key] = []           # of the batch, after the current one
        self._unsure: list[Key] = []         # ended, WeiDU's word on it not understood
        self._step = False                   # the current one's "Installing" was read
        self._verdict = ""
        self._errors: list[str] = []             # the current one's
        self._undoing = False                    # WeiDU takes it back: errors of that
        self._said: dict[Key, list[str]] = {}    # each one's, once it ended
        self.stopped: tuple[verdicts.Result, str] | None = None    # where, and why
        self._own_word = ""                      # said since it began, not by its mod
        self._heard = False                      # WeiDU said something
        self._last, self._since, self._asked = "", 0.0, 0.0
        self._silence = 0.0

    # ------------------------------------------------------------- the file
    def _open(self, keep: bool) -> None:
        if not self.folder:
            return
        path = os.path.join(self.folder, FILE)
        try:
            if not keep and os.path.exists(path):
                replace(path, os.path.join(self.folder, PREVIOUS), budget_s=1.0)
            self._file = open_file(path)
        except OSError as exc:
            self._failed(exc)

    def _failed(self, exc: Exception) -> None:
        self.close()
        why = getattr(exc, "strerror", None) or str(exc) or type(exc).__name__
        self.complain(f"warning: {FILE} cannot be written ({why}): the install goes on "
                      f"without it")

    def fault(self, exc: Exception) -> None:
        """A mistake of this program's: no more of this file, and it says so.
        Each step by itself: what is wrong may be what one of them uses."""
        self.broken, self.now = True, {}           # what was going on may no longer be
        with contextlib.suppress(Exception):
            self._put(f"!!! This file stops here, for a fault of this program "
                      f"({type(exc).__name__}). The install goes on: see output.log")
        with contextlib.suppress(Exception):
            self._failed(exc)
        with contextlib.suppress(Exception):
            self.changed()

    def _put(self, line: str) -> None:
        if self._file is None:
            return
        try:
            self._file.write(line + "\n")
            self._file.flush()
        except (OSError, ValueError) as exc:
            self._failed(exc)

    def close(self) -> None:
        file, self._file = self._file, None
        if file is not None:
            with contextlib.suppress(OSError):
                file.close()

    @_harmless
    def note(self, kind: str, text: str) -> None:
        self._put(f"{stamp(self.clock())}  {kind:<9} {text}")

    # ----------------------------------------------------------- what happens
    @_harmless
    def begin(self, planned: Sequence[tuple[Key, str]], resumed: bool = False) -> None:
        """`planned`: every component of this run and what the plan calls it.
        A resume goes on in the same file; an install begins a new one, the
        one before kept beside it."""
        self._labels = dict(planned)
        self._total = len(planned)
        self._open(keep=resumed)
        if resumed:
            self._put("")
        self._put(f"=== Install {'resumed' if resumed else 'started'} {stamp(self.clock())}; "
                  + (f"{self._total} component(s) planned" if planned else
                     "what is planned is not known"))

    def label(self, key: Key) -> str:
        name = plain(self._labels.get(key, ""), 80)
        return f"{plain(key[0], 80)} #{key[1]}" + (f" ({name})" if name else "")

    @_harmless
    def batch(self, batch: Sequence[Key]) -> None:
        self._close_batch()
        self._todo = list(batch)
        self._start_next()

    def _start_next(self) -> None:
        if not self._todo:
            return
        self._current = self._todo.pop(0)
        self._count += 1
        self._since = self.clock()
        self._step, self._verdict, self._errors, self._last = False, "", [], ""
        self._undoing, self._own_word = False, ""
        self.note("start", f"{self.label(self._current)}, {self._count}"
                           + (f" of {self._total}" if self._total else ""))
        self.now = {"component": self.label(self._current), "since": self._since}
        self.changed()

    @_harmless
    def warning(self, text: str) -> None:
        """Its first line."""
        self.note("warning", plain(text.strip().partition("\n")[0]))

    @_harmless
    def line(self, line: str) -> None:
        """A line of mod_installer's output, as it came."""
        if (own := _OWN_WORD.match(line)) and (
                "signal:" in own["said"] or not own["said"].startswith(_SAYS_NOTHING)):
            self._own_word = own["said"]
        self.output(verdicts.weidu_text(line))

    @_harmless
    def output(self, text: str) -> None:
        """What WeiDU says in it."""
        self._heard = self._heard or bool(text.strip())
        if self._quiet:
            self.note("output", f"again after {lasted(self._silence)}")
        self._quiet = 0
        if self._current is None or not text.strip():
            return
        self._last = text
        what, _name = self.words.step(text) or ("", "")
        if what in (verdicts.INSTALLING, verdicts.SKIPPED):
            if self._step and self._todo:
                self._finish()
                self._start_next()
                self._last = text
            self._step = True
        if what:                                 # a translated `failing` may begin alike
            self._verdict = self._verdict if what == verdicts.INSTALLING else what
        elif text.startswith(self.words.failing):
            self._undoing = True                 # what follows is no cause (results._runs)
        elif verdicts.is_error(text) and text not in self._errors and not (
                self._undoing and self._errors):
            self._errors.append(text)
        elif _NO_SUCH.match(text):
            self._own_word = text

    def _finish(self, listed: bool | None = None, cut: bool = False) -> None:
        """The current component ended. `listed`: whether WeiDU.log has it,
        known once WeiDU has ended."""
        key, self._current = self._current, None
        if key is None:
            return
        self._said[key] = self._errors
        why = _why(self._errors) or (                # not of one skipped: of the next
            plain(self._own_word) if self._verdict != verdicts.SKIPPED else "")
        why = f": {why}" if why else ""
        took = f"after {lasted(self.clock() - self._since)}"
        if listed and self._verdict not in (verdicts.OK, verdicts.WARNINGS):
            self._verdict = verdicts.OK
        elif listed is False and self._verdict not in (verdicts.SKIPPED, verdicts.ERRORS):
            self._verdict = verdicts.ERRORS if self._errors else NOT_IN
        if cut and not listed:
            self.note("cut off", f"{self.label(key)}, {took}{why}")
        elif not self._verdict:
            self._unsure.append(key)
            self.note("end", f"{self.label(key)}, {took}{why}")
        else:
            went_in = self._verdict in (verdicts.OK, verdicts.WARNINGS)
            kind = "done" if went_in else "skipped" if self._verdict == verdicts.SKIPPED else "FAILED"
            self.note(kind, f"{self.label(key)}: {self._verdict}, {took}"
                            + ("" if went_in else why))

    def _close_batch(self, cut: bool = False) -> None:
        if self._current is not None:
            self._finish(self.in_game(self._current, self._count), cut)
        for key in self._unsure:
            listed = self.in_game(key, self._count)
            if listed is not None:
                self.note("done" if listed else "FAILED",
                          f"{self.label(key)}: {verdicts.OK if listed else NOT_IN}")
        for key in self._todo:                       # WeiDU ended before it
            if self.in_game(key, self._count + 1):
                self._count += 1
                self.note("done", f"{self.label(key)}: {verdicts.OK}")
        self._unsure, self._todo = [], []

    @_harmless
    def asked(self, about: Callable[[], tuple[str, Key | None]], player: bool) -> None:
        """`about`: the question, and whose it is where that is known."""
        self._asked = self.clock()
        question, key = about()
        said, key = plain(question), key or self._current
        who = self.label(key) if key else "WeiDU"
        self.note("question", f"{who} asks{', waiting for the player' if player else ''}: {said}")
        if player:
            self.now = {**self.now, "question": said, "asked": self._asked}
            self.changed()

    @_harmless
    def answered(self, answer: str | None, source: str) -> None:
        """None: the question was not one, WeiDU had failed."""
        waited = f", after {lasted(self.clock() - self._asked)}" if source == "player" else ""
        self.note("answer", "none: it was no question, WeiDU had failed" if answer is None else
                  f"'{plain(answer)}', {_SOURCES.get(source, source)}{waited}")
        if "question" in self.now:
            self.now = {k: v for k, v in self.now.items() if k not in ("question", "asked")}
            self.changed()

    @_harmless
    def silent(self, seconds: float) -> None:
        """No output for `seconds`: said when its turn comes."""
        self._silence = seconds
        at = (SAID_AT[self._quiet] if self._quiet < len(SAID_AT)
              else SAID_AT[-1] + THEN_EVERY * (self._quiet - len(SAID_AT) + 1))
        if seconds < at:
            return
        self._quiet += 1
        who = self.label(self._current) if self._current else "mod_installer"
        self.note("quiet", f"{who}: still at work or stuck, no output for {lasted(seconds)}; "
                           f"the last line: {plain(self._last) or '(none yet)'}")

    @_harmless
    def end(self, run: Mapping[str, Any], found: Sequence[verdicts.Result]) -> dict | None:
        """The install ended as `run` (run.json) says: the last lines, and for
        run.json `stopped_at`, {"component", "why"}, and `not_in`, {"count",
        "skipped", "first"}: what was planned and is not in, though it ended
        well; `skipped`: by WeiDU, and not in `count`."""
        cancelled = str(run.get("state", "")).startswith("cancelled")
        if cancelled and self._current and self.in_game(self._current, self._count):
            self.now = {}                      # between two: this one went in, whole
            self.changed()
        self._close_batch(cut=cancelled)
        stopped = not_in = None
        planned = [r for r in found if r.note != verdicts.UNPLANNED]
        if run.get("returncode") and (bad := _stopped_at(planned, self._count)) is not None:
            why = self._why_of(bad) or plain(self._own_word)
            stopped = {"component": self.label(bad.key), "why": why}
            if not (self._count or self._heard) and all(
                    r.status == verdicts.NOT_REACHED for r in found):
                stopped["component"] = "the start, before any component"    # no WeiDU ran
            else:
                self.stopped = bad, why
        out, skipped = verdicts.not_in(found)
        if (out or skipped) and not run.get("returncode"):
            first = (out or skipped)[0]
            why = self._why_of(first) or plain(first.note)
            not_in = {"count": len(out), "skipped": len(skipped),
                      "first": self.label(first.key) + (f", {why}" if why else "")}
        tally: dict[str, int] = {}
        for result in found:
            tally[result.status] = tally.get(result.status, 0) + 1
        code = run.get("returncode")
        self._put(f"=== {'Cancelled' if cancelled else 'Ended'} {stamp(self.clock())}"
                  + (f" ({run['state']})" if cancelled else "")
                  + f", exit status {code}, after {clock_time(float(run.get('seconds', 0)))}: "
                  + (", ".join(f"{n} {status}" for status, n in tally.items()) or "nothing planned"))
        ended = {"stopped_at": stopped, "not_in": not_in}
        self._put(sentence({**run, **ended}))
        self.close()
        return ended

    def _why_of(self, result: verdicts.Result) -> str:
        return _why(result.errors or self._said.get(result.key, []))

    @_harmless
    def not_started(self, why: str) -> None:
        self._put(sentence({"state": "not started", "why": why}))
        self.close()


def sentence(run: Mapping[str, Any], last: str = "", last_at: float | None = None) -> str:
    """
    One sentence for `run` (run.json): where the install stopped, since when,
    why where it is known. `last`, `last_at`: the output's last line and when
    it came, for a run whose record just stops.
    """
    if not run:
        return "No run is recorded, so where an install stopped is not known."
    state, now = str(run.get("state") or ""), run.get("now") or {}
    stopped, ended = run.get("stopped_at") or {}, run.get("ended")
    if state == "not started":
        return ("mod_installer did not start, and nothing was installed: "
                + (plain(run.get("why") or "") or "why is not known"))
    during = str(now.get("component") or "")
    waiting = f", waiting for the player's answer to: {now['question']}" if now.get("question") else ""
    if state.startswith("cancelled"):
        return (f"It was {state}" + (f" {stamp(ended)}" if ended else "")
                + (f", while {during} was being installed" if during else "") + waiting)
    if state != "ended":
        if not during:
            return "The record stops before the first component. Why is not known."
        text = (f"The record stops while {during} was being installed, since "
                f"{stamp(now.get('since') or 0)}{waiting}")
        if waiting:
            return f"{text} (asked {stamp(now.get('asked') or 0)})"
        if last_at is not None:
            text += f"; the last output came {stamp(last_at)}: {plain(last) or '(empty)'}"
        return (f"{text}. Why is not known: the program or the computer was stopped, or it "
                f"is still at work.")
    code = run.get("returncode")
    if not stopped and not code:
        if left := run.get("not_in"):
            if not left["count"]:
                return (f"The install ran to its end, but WeiDU skipped {left['skipped']} planned "
                        f"component(s): first {left['first']}")
            return (f"The install ran to its end, but {left['count']} planned component(s) are "
                    f"not in: first {left['first']}"
                    + (f"; WeiDU skipped {left['skipped']} more" if left["skipped"] else ""))
        return "The install ran to its end."
    where = stopped.get("component") or during or "a component not known"
    return (f"It stopped at {where}" + (f", {stamp(ended)}" if ended else "") + ": "
            + (stopped.get("why") or f"why is not known (exit status {code})"))
