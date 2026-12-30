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
import datetime as dt
import os
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from . import results as verdicts
from .atomic import replace
from .prompts import Key
import contextlib

FILE, PREVIOUS = "timeline.log", "timeline.previous.log"
SAID_AT = (60.0, 300.0, 600.0)       # seconds of silence; then every THEN_EVERY
THEN_EVERY = 600.0
LONGEST = 240                        # of a mod's text on one line
NOT_IN = "not installed"
_SOURCES = {"player": "from the player", "recorded": "recorded in the plan",
            "by question": "given before the install", "EET": "BG:EE's folder"}


def open_file(path: str):
    return open(path, "a", encoding="utf-8", errors="replace", newline="\n")


def stamp(when: float) -> str:
    """Local time with its offset from UTC, the same on every system."""
    return dt.datetime.fromtimestamp(when).astimezone().strftime("%Y-%m-%d %H:%M:%S %z")


def plain(text: object, limit: int = LONGEST) -> str:
    """A mod's text on one line: no control character, no mark that turns the
    reading, not longer than `limit`."""
    said = " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())
    return said if len(said) <= limit else said[:limit - 3] + "..."


def clean(line: str) -> str:
    """A line without control characters, its spaces as they are."""
    return "".join(c if c.isprintable() else " " for c in line)


def lasted(seconds: float) -> str:
    minutes = int(seconds // 60)
    if not minutes:
        return f"{max(0.0, seconds):.0f} s"
    hours, minutes = divmod(minutes, 60)
    return " ".join([f"{hours} h"] * bool(hours) + [f"{minutes} min"] * bool(minutes))


def clock_time(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600:02}:{whole // 60 % 60:02}:{whole % 60:02}"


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
        self.now: dict[str, Any] = {}
        self._file: Any = None
        self._labels: dict[Key, str] = {}
        self._total = self._count = self._quiet = 0
        self._current: Key | None = None
        self._todo: list[Key] = []           # of the batch, after the current one
        self._unsure: list[Key] = []         # ended, WeiDU's word on it not understood
        self._step = False                   # the current one's "Installing" was read
        self._verdict = ""
        self._errors: list[str] = []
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
        why = getattr(exc, "strerror", None) or str(exc)
        self.complain(f"warning: {FILE} cannot be written ({why}): the install goes on "
                      f"without it")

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

    def note(self, kind: str, text: str) -> None:
        self._put(f"{stamp(self.clock())}  {kind:<9} {text}")

    # ----------------------------------------------------------- what happens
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
                  f"{self._total} component(s) planned")

    def label(self, key: Key) -> str:
        name = plain(self._labels.get(key, ""), 80)
        return f"{plain(key[0], 80)} #{key[1]}" + (f" ({name})" if name else "")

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
        self.note("start", f"{self.label(self._current)}, {self._count} of {self._total}")
        self.now = {"component": self.label(self._current), "since": self._since}
        self.changed()

    def output(self, text: str) -> None:
        """A line of WeiDU's, as it came."""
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
        if what and what != verdicts.INSTALLING:
            self._verdict = what
        elif verdicts.is_error(text):
            self._errors.append(text)

    def _finish(self, listed: bool | None = None, cut: bool = False) -> None:
        """The current component ended. `listed`: whether WeiDU.log has it,
        known once WeiDU has ended."""
        key, self._current = self._current, None
        if key is None:
            return
        took = f"after {lasted(self.clock() - self._since)}"
        if listed and self._verdict not in (verdicts.OK, verdicts.WARNINGS):
            self._verdict = verdicts.OK
        elif listed is False and self._verdict not in (verdicts.SKIPPED, verdicts.ERRORS):
            self._verdict = verdicts.ERRORS if self._errors else NOT_IN
        if cut and not listed:
            self.note("cut off", f"{self.label(key)}, {took}")
        elif not self._verdict:
            self._unsure.append(key)
            self.note("end", f"{self.label(key)}, {took}")
        else:
            went_in = self._verdict in (verdicts.OK, verdicts.WARNINGS)
            kind = "done" if went_in else "skipped" if self._verdict == verdicts.SKIPPED else "FAILED"
            why = f": {plain(self._errors[0])}" if self._errors and not went_in else ""
            self.note(kind, f"{self.label(key)}: {self._verdict}, {took}{why}")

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

    def asked(self, question: str, player: bool, key: Key | None = None) -> None:
        self._asked = self.clock()
        said, key = plain(question), key or self._current
        who = self.label(key) if key else "WeiDU"
        self.note("question", f"{who} asks{', waiting for the player' if player else ''}: {said}")
        if player:
            self.now = {**self.now, "question": said, "asked": self._asked}
            self.changed()

    def answered(self, answer: str | None, source: str) -> None:
        """None: the question was not one, WeiDU had failed."""
        waited = f", after {lasted(self.clock() - self._asked)}" if source == "player" else ""
        self.note("answer", "none: it was no question, WeiDU had failed" if answer is None else
                  f"'{plain(answer)}', {_SOURCES.get(source, source)}{waited}")
        if "question" in self.now:
            self.now = {k: v for k, v in self.now.items() if k not in ("question", "asked")}
            self.changed()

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

    def end(self, run: Mapping[str, Any], found: Sequence[verdicts.Result]) -> dict | None:
        """The install ended as `run` (run.json) says: the last lines, and what
        stopped it: {"component", "why"}, None when nothing did."""
        cancelled = str(run.get("state", "")).startswith("cancelled")
        self._close_batch(cut=cancelled)
        bad = next((r for r in found if r.status in (verdicts.ERRORS, verdicts.NOT_REACHED)), None)
        stopped = None
        if bad is not None:
            stopped = {"component": self.label(bad.key),
                       "why": plain(bad.errors[0]) if bad.errors else
                       plain(self._errors[0]) if self._errors else ""}
        tally: dict[str, int] = {}
        for result in found:
            tally[result.status] = tally.get(result.status, 0) + 1
        code = run.get("returncode")
        self._put(f"=== {'Cancelled' if cancelled else 'Ended'} {stamp(self.clock())}"
                  + (f" ({run['state']})" if cancelled else "")
                  + f", exit status {code}, after {clock_time(float(run.get('seconds', 0)))}: "
                  + (", ".join(f"{n} {status}" for status, n in tally.items()) or "nothing planned"))
        self._put(sentence({**run, "stopped_at": stopped}))
        self.close()
        return stopped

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
        return "The install ran to its end."
    where = stopped.get("component") or during or "a component not known"
    return (f"It stopped at {where}" + (f", {stamp(ended)}" if ended else "") + ": "
            + (stopped.get("why") or f"why is not known (exit status {code})"))
