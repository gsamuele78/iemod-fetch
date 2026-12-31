"""
What each component of an install came to (GUI-AUDIT M8 item 69, ADR-0053):
not mod_installer's exit code alone, but WeiDU's own word on each component,
and WeiDU.log before and after.

Measured with the real mod_installer 16.0.0 and WeiDU v251: mod_installer
starts WeiDU with `--logapp --autolog --log-extern` (its default
`--weidu-log-mode`), so every WeiDU run of an install appends to one
WSETUP.DEBUG in the game folder. Each run is a block that opens with
`WeiDU v NNNNN Log` and the command line (`... mod/mod.tp2
--force-install-list 0 1 ...`), and has for each component
`Installing [Name]` and, once done, one of:

    SUCCESSFULLY INSTALLED      Name
    INSTALLED WITH WARNINGS     Name
    NOT INSTALLED DUE TO ERRORS Name

WeiDU.log is the authority on what is in the game: a component it lists is
installed, whatever the debug file says, and one it does not list is not.
The debug file adds why: with warnings, or not installed because of errors.

WeiDU speaks the mod's language (ADR-0077): a mod's .tra may translate
`Installing` and the verdicts, as EET's Italian does. Those words are read
from the mod's own files (Words.with_tra), never translated here. What WeiDU
writes itself in any language: `SKIPPING: [Name]` and its reason on the next
line, `ERROR ...`, `Stopping installation because of error.`

Pure: it reads texts; install_run reads the files.
"""
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cached_property

from .prompts import Key, tp2_name
from .weidu import is_stand_in

OK, WARNINGS, ERRORS = "installed", "installed with warnings", "not installed (errors)"
NOT_REACHED = "not reached"
INSTALLING = "installing"              # Words.step: a component begins
SKIPPED = "skipped"                    # WeiDU left it out, and says why
UNPLANNED = "installed, though the plan does not name it"     # a Result's note
_BLOCK = re.compile(r"^WeiDU v \d+ Log\s*$")
_COMMAND = re.compile(r"\s(?P<tp2>\S+\.tp2)\s.*?--force-install-list\s+(?P<numbers>[\d\s]+)",
                      re.IGNORECASE)
_SKIPPING = re.compile(r"^SKIPPING: \[(?P<name>.*?)\]")       # REQUIRE_PREDICATE false
# "Saving This Log:" - a component this run installed carries its name
_SAVED = re.compile(r"^(?P<tp2>\S+\.tp2)\s+\d+\s+(?P<number>\d+)\s+Installed\s+~(?P<name>.*)~\s*$",
                    re.IGNORECASE)
STOPPED = "Stopping installation because of error."
# a mod it cannot read: it ends there, with 0 and no word on the component
FATAL = "FATAL ERROR:"
_ENDED = "WeiDU Timings"         # the last thing it writes, however it ends by itself
CUT_OFF = "WeiDU ended while it was installing it"     # a Result's note: killed, or a crash
_ERROR_LINE = re.compile(r"^(?:ERROR\b|ABORT:|Resource \[|Shell command failed)")
# WeiDU goes on with the batch and names each component it gave up on
# (tpwork.ml; 251 and 252)
_GIVEN_UP = re.compile(r"^Automatically [Ss]kipping \[(?P<name>.*)\] because "
                       r"(?:of error|it was aborted)\.")
# what WeiDU prints while it undoes a failed component and sums the run up
_AFTERMATH = re.compile(r"^(?:ERROR\b|ABORT:|PARSE ERROR|Stopping installation|"
                        r"Automatically [Ss]kipping|Will uninstall|Uninstall(?:ed|ing)\b|"
                        r"Please make (?:a )?backup|Using Language|Saving This Log|"
                        r"Resource \[|Shell command failed)")
_OUTPUT = re.compile(r"mod_installer::(?:parser|weidu)\]\s?(?P<text>.*)$")
# a program a mod runs: the shell says why on standard error, which the debug
# file does not hold - read from the run's output
_SHELL_LINE = re.compile(r"^(?:\[[^\]]*\]\s?)?(?P<said>(?:/bin/sh: |sh: |Shell command failed"
                         r"|.*is not recognized as an internal or external).*)$")
MAX_ERRORS = 8
# WeiDU's strings a mod may translate (src/tphelp.ml): Installing, the verdicts
_TRA = re.compile(r'@\s*-(1004|1016|1017|1019|1032|1033)\s*=\s*'
                  r'(?:~~~~~(.*?)~~~~~|~(.*?)~|"(.*?)"|%(.*?)%)', re.DOTALL)
_TRA_FIELDS = {"1004": "failing", "1017": "failing", "1016": "installing", "1019": "ok", "1032": "errors", "1033": "warnings"}
_LOG_LINE = re.compile(r"^\s*~(?P<path>[^~]+)~\s+#\d+\s+#(?P<number>\d+)")


@dataclass(frozen=True)
class Words:
    """What WeiDU may call a step and its verdicts: its English, and what the
    installed mods' .tra files say instead."""
    installing: tuple[str, ...] = ("Installing",)
    ok: tuple[str, ...] = ("SUCCESSFULLY INSTALLED",)
    warnings: tuple[str, ...] = ("INSTALLED WITH WARNINGS",)
    errors: tuple[str, ...] = ("NOT INSTALLED DUE TO ERRORS",)
    failing: tuple[str, ...] = ("ERROR Installing [",)

    def goes_on(self, line: str) -> bool:
        """This line of mod_installer's output is WeiDU at other work: not
        the undoing or the summing up of a failure."""
        match = _OUTPUT.search(line.rstrip())
        text = match["text"].strip() if match else ""
        if (step := self.step(text)) and step[0] == INSTALLING:
            return True                 # though a translated `failing` begins alike
        # a verdict in a language not read here is still in capitals
        verdict = [word.isupper() for word in text.split()[:2]] == [True, True]
        return bool(text) and not (verdict or _AFTERMATH.match(text) or shell_line(text) or
                                   text.startswith((*self.failing, *self.errors,
                                                    *self.ok, *self.warnings)))

    @cached_property
    def _steps(self) -> tuple[re.Pattern, re.Pattern, dict[str, str]]:
        said = {word: status for status, group in
                ((OK, self.ok), (WARNINGS, self.warnings), (ERRORS, self.errors))
                for word in group}
        return (re.compile(rf"^{_any(self.installing)} ?\[(?P<name>.*?)\]"),
                re.compile(rf"^(?P<verdict>{_any(tuple(said))})\s+(?P<name>.*?)\s*$"), said)

    def step(self, text: str) -> tuple[str, str] | None:
        """What a line of WeiDU's says of a component, and the name it gives
        it: INSTALLING, SKIPPED, or its verdict (OK, WARNINGS, ERRORS)."""
        installing, verdict, said = self._steps
        if match := installing.match(text):
            return INSTALLING, match["name"]
        if match := _SKIPPING.match(text):
            return SKIPPED, match["name"]
        if match := verdict.match(text):
            return said[match["verdict"]], match["name"]
        return None

    def with_tra(self, texts: Iterable[str]) -> Words:
        found: dict[str, list[str]] = {name: list(getattr(self, name))
                                       for name in _TRA_FIELDS.values()}
        for text in texts:
            for number, *forms in _TRA.findall(text):
                said = next((form for form in forms if form), "").strip()
                # one without letters (Item Randomizer's Hindi: "[") is in any line
                if any(map(str.isalpha, said)) and said not in found[_TRA_FIELDS[number]]:
                    found[_TRA_FIELDS[number]].append(said)
        return Words(**{name: tuple(values) for name, values in found.items()})


def _any(words: tuple[str, ...]) -> str:
    return "(?:" + "|".join(map(re.escape, sorted(words, key=len, reverse=True))) + ")"


@dataclass
class Result:
    key: Key                       # (tp2 file name, component number)
    name: str                      # as WeiDU names it, "" when not known
    status: str                    # OK | WARNINGS | ERRORS | SKIPPED | NOT_REACHED
    note: str = ""                 # where the two sources disagree; why skipped
    errors: list[str] = field(default_factory=list)      # WeiDU's own lines

    def as_dict(self) -> dict:
        said = {"tp2": self.key[0], "component": self.key[1], "name": self.name,
                "status": self.status, "note": self.note}
        return {**said, "errors": self.errors} if self.errors else said


@dataclass
class _Run:
    """One WeiDU run of the debug file."""
    tp2: str
    numbers: list[int]                                     # as the command lists them
    verdicts: dict[int, tuple[str, str]] = field(default_factory=dict)
    skipped: dict[int, tuple[str, str]] = field(default_factory=dict)   # name, reason
    stopped: bool = False                                  # it failed
    cut: int | None = None                                 # the one it was in when it ended
    errors: list[str] = field(default_factory=list)      # of the last failure
    failures: dict[int, list[str]] = field(default_factory=dict)   # those WeiDU named


def _runs(text: str, words: Words) -> list[_Run]:
    """
    In each WeiDU run, its command line's components are taken in order by
    its `Installing [Name]` and `SKIPPING: [Name]` lines (measured: a
    component whose REQUIRE_PREDICATE fails gets `SKIPPING`, no verdict),
    and each verdict goes to the component it names. The `Installed ~Name~`
    lines WeiDU saves give the number of each one it installed exactly; where
    the order and those disagree - a component passed over without a word -
    only those exact numbers are kept, and a failure is left to the log
    (review of #109). A run cut short leaves its last component with no
    verdict."""
    installing = re.compile(rf"^{_any(words.installing)} ?\[(?P<name>.*?)\]")
    said_of = {word: status for status, group in
               ((OK, words.ok), (WARNINGS, words.warnings), (ERRORS, words.errors))
               for word in group}
    verdict = re.compile(rf"^(?P<verdict>{_any(tuple(said_of))})\s+(?P<name>.*?)\s*$")
    out: list[_Run] = []
    block: list[str] = []

    def close() -> None:
        run, numbers = None, []
        taken: list[tuple[int, str, bool]] = []       # (number, name, installing)
        reasons: dict[int, str] = {}
        rulings: list[tuple[str, str]] = []
        exact: dict[str, int] = {}
        stopped, after_skip, undoing = False, None, False
        errors: list[str] = []                   # since the step that is running
        seen: set[str] = set()
        given_up: list[tuple[str, list[str]]] = []
        after = ""                               # WeiDU's reason, said after the undoing

        def segment() -> list[str]:
            """The segment's lines; after the undoing a mod's own FAIL is
            printed, else only where nothing else was said."""
            own = after.startswith("ERROR: Failure(") or not errors
            return [*errors, after][-MAX_ERRORS:] if after and own else errors[-MAX_ERRORS:]
        for line in block:
            if run is None and (command := _COMMAND.search(line)):
                run = _Run(tp2_name(command["tp2"]), [])
                numbers = [int(n) for n in command["numbers"].split()]
                run.numbers = list(numbers)
                continue
            if after_skip is not None:
                if line.startswith("\t"):
                    reasons[after_skip] = line.strip()
                after_skip = None
            if (step := installing.match(line)) or (step := _SKIPPING.match(line)):
                errors, seen, undoing, after = [], set(), False, ""
                if len(taken) < len(numbers):
                    number = numbers[len(taken)]
                    skip = line.startswith("SKIPPING")
                    taken.append((number, step["name"], not skip))
                    after_skip = number if skip else None
                else:
                    numbers = []                         # more steps than components
            elif ruling := verdict.match(line):
                rulings.append((ruling["verdict"], ruling["name"]))
            elif (saved := _SAVED.match(line)) and run and tp2_name(saved["tp2"]) == run.tp2:
                exact[saved["name"]] = int(saved["number"])
            elif line.startswith((STOPPED, FATAL)):
                stopped = True
            elif line.startswith(words.failing):
                undoing = True                   # what follows is the undoing
            if gave := _GIVEN_UP.match(line):
                given_up.append((gave["name"], segment()))
                errors, seen, undoing, after = [], set(), False, ""
            elif undoing and line.startswith("ERROR: "):
                after = line
            elif not undoing and _ERROR_LINE.match(line) and line not in seen:
                seen.add(line)
                errors.append(line)
        if run is None:
            return
        ordered = bool(numbers) and all(exact.get(name, number) == number
                                        for number, name, _ in taken)
        pending = [(number, name) for number, name, installs in taken if installs]
        for said, name in rulings:
            status = said_of[said]
            match = next((p for p in pending if p[1] == name), None) if ordered else None
            if match is not None:
                pending.remove(match)
                run.verdicts[match[0]] = (status, name)
            elif name in exact and status != ERRORS:
                run.verdicts[exact[name]] = (status, name)
        # a skip's place is known when no step before it can have gone unread
        if ordered and (len(run.numbers) == 1 or len(taken) == len(run.numbers)
                        or any(installs for _n, _name, installs in taken)):
            run.skipped = {number: (name, reasons.get(number, ""))
                           for number, name, installs in taken if not installs}
        left = [(number, name) for number, name, installs in taken if installs]
        for name, said_of_it in given_up:
            match = next((p for p in left if p[1] == name), None) if ordered else None
            if match is not None:
                left.remove(match)
                run.failures[match[0]] = said_of_it
        run.stopped = stopped or bool(given_up)
        if ordered and pending and taken[-1][2] and not (
                run.stopped or any(_ENDED in line for line in block)):
            run.cut = taken[-1][0]
        run.errors = segment() or (given_up[-1][1] if given_up else [])
        out.append(run)

    for line in text.splitlines():
        if _BLOCK.match(line):
            close()
            block = []
        else:
            block.append(line)
    close()
    return out


def debug_verdicts(text: str, words: Words | None = None) -> dict[Key, tuple[str, str]]:
    """{(tp2, number): (status, name)} from a WSETUP.DEBUG text: see _runs."""
    return {(run.tp2, number): said for run in _runs(text, words or Words())
            for number, said in run.verdicts.items()}


def log_keys(text: str) -> list[Key]:
    """The components a WeiDU.log lists, in order."""
    return [(tp2_name(m["path"]), int(m["number"]))
            for line in text.splitlines() if (m := _LOG_LINE.match(line)) and not is_stand_in(line)]


def results(planned: list[Key], log_before: str, log_after: str,
            debug_text: str, words: Words | None = None) -> list[Result]:
    """
    What each planned component came to. WeiDU.log decides whether it is
    in: added since `log_before` and in `log_after`. The debug text says
    with warnings, skipped and why, or not installed because of errors; where
    it disagrees with the log, the log wins and the note says so. In a run
    that stopped on an error, the first component neither in the log nor
    skipped is the one that failed, whatever language said so. A component
    the log gained and the plan does not name comes last, and is said. Keys
    are the tp2's file name in lower case and the number: WeiDU writes
    capitals.
    """
    before = set(log_keys(log_before))
    after = set(log_keys(log_after))
    verdicts: dict[Key, tuple[str, str]] = {}
    skipped: dict[Key, tuple[str, str]] = {}
    failed: dict[Key, list[str]] = {}
    cut: set[Key] = set()
    for run in _runs(debug_text, words or Words()):
        for number, said in run.verdicts.items():
            verdicts[(run.tp2, number)] = said
            skipped.pop((run.tp2, number), None)
        skipped.update({(run.tp2, n): said for n, said in run.skipped.items()})
        failed.update({(run.tp2, n): said for n, said in run.failures.items()})
        if run.cut is not None:
            cut.add((run.tp2, run.cut))
        if run.stopped and not run.failures:
            left = next(((run.tp2, n) for n in run.numbers
                         if (run.tp2, n) not in after and n not in run.skipped), None)
            if left is not None:
                failed[left] = run.errors
    out = []
    for key in planned:
        status, name = verdicts.get(key, ("", ""))
        if key in after and key not in before:
            if status == ERRORS:
                out.append(Result(key, name, OK, "WeiDU.log lists it, though the debug "
                                                 "file says it failed"))
            else:
                out.append(Result(key, name, status or OK,
                                  "" if status else "no word on it in the debug file"))
        elif key in before:
            out.append(Result(key, name, OK, "already installed before this run"))
        elif status in (OK, WARNINGS):
            out.append(Result(key, name, ERRORS, "the debug file says it went in, but "
                                                 "WeiDU.log does not list it"))
        elif status == ERRORS or key in failed:
            out.append(Result(key, name, ERRORS, errors=list(failed.get(key, []))))
        elif key in skipped:
            name, reason = skipped[key]
            out.append(Result(key, name, SKIPPED, reason))
        else:
            out.append(Result(key, name, NOT_REACHED, CUT_OFF if key in cut else ""))
    # what mod_installer's own check would have stopped at (--check-last-installed,
    # turned off in install_run.command): a component nobody planned, said
    planned_keys = set(planned)
    for key in dict.fromkeys(log_keys(log_after)):
        if key not in before and key not in planned_keys:
            status, name = verdicts.get(key, (OK, ""))
            out.append(Result(key, name, WARNINGS if status == WARNINGS else OK,
                              UNPLANNED))
    return out


def not_in(found: Iterable[Result]) -> tuple[list[Result], list[Result]]:
    """The planned components that are not in the games: those that failed or
    were not reached, and those WeiDU skipped. mod_installer's exit status
    does not say it: it goes on past a mod WeiDU cannot read (measured)."""
    found = list(found)                 # one nobody planned is in, or not known of
    return ([r for r in found if r.status in (ERRORS, NOT_REACHED)],
            [r for r in found if r.status == SKIPPED])


def is_error(text: str) -> bool:
    """A line WeiDU says an error with, before it undoes the component."""
    return bool(_ERROR_LINE.match(text))


def weidu_text(line: str) -> str:
    """What WeiDU said in a line of mod_installer's output, "" when it is
    mod_installer's own. A record holds several of WeiDU's lines, the next
    ones indented."""
    match = _OUTPUT.search(line.rstrip())
    return match["text"].strip() if match else line.strip() if line.startswith("    ") else ""


def says_stopped(line: str) -> bool:
    """WeiDU says now that a component failed: its own words, in no mod's
    translation, in a line of its output - not one repeated inside the block
    mod_installer prints as a question."""
    text = line.rstrip()
    return bool(_OUTPUT.search(text)) and (STOPPED in text or
                                           "Automatically Skipping [" in text)


def shell_line(line: str) -> str:
    """What the line says when a shell or a program a mod runs failed, else ""."""
    match = _SHELL_LINE.match(line.strip())
    return match["said"] if match else ""


def with_shell(found: list[Result], shell: list[str]) -> None:
    """Put the batch's shell lines first in what its failed component said;
    of several, in those whose own lines name a shell command."""
    failed = [result for result in found if result.status == ERRORS]
    if len(failed) > 1:
        failed = [r for r in failed if any(shell_line(e) for e in r.errors)]
    for result in failed if shell else []:
        rest = [e for e in result.errors if e not in shell]
        result.errors = [*shell, *rest[-(MAX_ERRORS - len(shell)):]]


def shown_errors(errors: list[str], room: int = 3) -> list[str]:
    """The few lines to show: the shell's last ones, and always the last
    errors before WeiDU stopped."""
    said = [e for e in errors if e.startswith(("ERROR", "ABORT"))]
    if not said:
        return errors[-room:]
    others = [e for e in errors if e not in said][-(room - 1):]
    return [*others, *said[-(room - len(others)):]]


def skipped_keys(debug_text: str, words: Words | None = None) -> set[Key]:
    """The components a WSETUP.DEBUG says WeiDU skipped."""
    return {(run.tp2, number) for run in _runs(debug_text, words or Words())
            for number in run.skipped}


# what an error line usually means, for the player; "" when it is not known
_CAUSES = (
    ("not found in KEY file", ("a file the mod needs is not in the game: a mod that should "
                              "have been installed first is missing, or the game is not "
                              "the version the mod expects")),
    ("EACCES", ("a file cannot be written: the game folder is read-only, or a program "
               "holds it open")),
    ("Permission denied", ("a file cannot be written: the game folder is read-only, or a "
                          "program holds it open")),
    ("No space left", "the disk is full"),
    ("ENOSPC", "the disk is full"),
    ("Shell command failed", ("a program the mod runs failed or is missing: the line "
                             "before says which")),
    ("error loading [", "a file of the mod is missing"),
)


def known_cause(errors: list[str]) -> str:
    for mark, cause in _CAUSES:
        if any(mark in line for line in errors):
            return cause
    return ""
