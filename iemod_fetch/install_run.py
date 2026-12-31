"""
Running the install: mod_installer, as a child of this program (GUI-AUDIT M4
item 22, ADR-0045, amending ADR-0022).

The command line still only writes the scripts; this is what the wizard's
Installation phase runs, once the player has said so. It starts the same
mod_installer command the scripts start, after the checks the scripts make
(a game folder, a game with no mods yet, mixed-case mod folders on Linux),
reads its output line by line and passes each one on, and answers WeiDU's
questions: EET's question for the BG:EE folder with that folder, then the
answers the planned log records for the batch being installed
(`// @wlb-inputs:`), and anything else by asking the player. Nothing it
downloaded is started by this program: mod_installer starts WeiDU, and
WeiDU runs the mods' tp2s - which is what installing them means.

Cancelling stops mod_installer and everything it started - WeiDU above all,
which would otherwise go on writing into the game folder: mod_installer runs
in a process group of its own (a session on POSIX, a new process group on
Windows), which is terminated, then killed after a grace period (POSIX:
killpg; Windows: `taskkill /T /F`). The WeiDU.log in the game folder says
what was installed: resuming from it is item 23.
"""
import contextlib
import json
import logging
import os
import queue
import re
import signal
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from . import casing, gamelock, gametext, launch, mi_parser, patchbreaks, redact, resume, unfit
from . import results as verdicts
from .langcodes import canonical
from .atomic import replace, write_text
from . import childenv, timeline
from .childenv import child_env
from .errors import ConfigError
from .gamedir import same_folder
from .tp2 import component_texts, read_mod_tp2
from .versions import compare_published
from .weidu import log_version
from .prompts import (EET_FOLDER_QUESTION, Answers, Event, Key, OutputReader,
                      match_question, question_line, recorded_answers, split_question)

_LOG = logging.getLogger("iemod_fetch.install")

# What the planned logs are called (ordering.PRE_EET_LOG, EET_LOG)
PRE_EET_LOG, EET_LOG = "WeiDU-BGEE.log", "WeiDU.log"
QUIET_S = 0.5            # no output for this long after a question: it is complete
GRACE_S = 10.0           # terminate, then kill after this long
DRAIN_S = 2.0            # its output still open this long after it ended: stop the rest
# No output for this long and no question: said, never acted on (ADR-0049
# point 4). Provisional: no real install's silences were measured yet - each
# run records its longest per batch (results.json "silences") to set it.
SILENT_S = 600.0
# a question nothing recorded or recognised must stay quiet this many times
# longer before the player is asked: output mistaken for one (ADR-0077)
SETTLE = 8


@dataclass
class Answered:
    question: str
    answer: str
    source: str           # "EET" | "recorded" | "by question" | "player"
    # the lines that lead to the question: a question can take two or three
    context: tuple[str, ...] = ()


@dataclass
class Outcome:
    returncode: int | None
    cancelled: bool = False
    answered: list[Answered] = field(default_factory=list)
    # what each planned component came to, by WeiDU.log and WeiDU's debug
    # file (item 69, ADR-0053); `ok` stays mod_installer's exit code
    results: list[verdicts.Result] = field(default_factory=list)
    # the longest stretch without output in each batch, in seconds (the
    # watchdog's measurement, ADR-0049 point 4)
    silences: list[tuple[tuple, float]] = field(default_factory=list)
    # where it stopped, one of `results`, and why where that is known: as
    # run.json and the timeline say (ADR-0086)
    stopped: verdicts.Result | None = None
    why: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.cancelled


ASKED_FILE = "answers.json"


RESULTS_FILE = "results.json"
PARSER_DIR = "mod_installer-config"   # ADR-0057, beside the plan
DEBUG_FILE = "WSETUP.DEBUG"     # WeiDU's --autolog, appended to (--logapp)
# ADR-0073: the run's record and output, for a bug report; local files, the
# names and paths in them are removed only in the diagnostic zip
RUN_FILE, OUTPUT_FILE, PREVIOUS_OUTPUT_FILE = "run.json", "output.log", "output.previous.log"
OUTPUT_MAX = 16 * 1024 * 1024     # each output file; its newest half is kept past it


class Journal:
    """
    install-plan/run.json and output.log (ADR-0073): when the run started and
    ended, each batch's time, how it ended, and every line of output, written
    as it comes so that a crash leaves it. Two output files at most, this
    run's and the one before. A record that cannot be written never stops the
    install.
    """

    def __init__(self, folder: str | None, record: dict | None = None,
                 limit: int = OUTPUT_MAX, clock: Callable[[], float] = time.time) -> None:
        self.folder, self.limit, self.clock = folder, limit, clock
        self.data: dict = {"v": 1, "state": "running", **(record or {}), "batches": []}
        self._file: Any = None
        self._size = 0
        self._batch: float | None = None
        self.timeline = timeline.Timeline(folder, clock)         # ADR-0086
        self.timeline.changed = self._now

    def _now(self) -> None:
        """What is going on, for a run whose record just stops."""
        self.data["now"] = self.timeline.now
        self._save()

    def start(self, planned: Sequence[tuple[Key, str]] = ()) -> None:
        if not self.folder:
            return
        self.data["started"] = self.clock()
        self.timeline.begin(planned, resumed=bool(self.data.get("resumed")))
        path = os.path.join(self.folder, OUTPUT_FILE)
        with contextlib.suppress(OSError):
            replace(path, os.path.join(self.folder, PREVIOUS_OUTPUT_FILE), budget_s=1.0)
        with contextlib.suppress(OSError):
            self._file = open(path, "wb")   # noqa: SIM115 - closed by end()
        self._save()

    def not_started(self, why: str = "", planned: Sequence[tuple[Key, str]] = ()) -> None:
        """Said in run.json and the timeline; the output of the run before is
        left as it is."""
        self.data.update(state="not started", why=why)
        self.timeline.begin(planned, resumed=bool(self.data.get("resumed")))
        self.timeline.not_started(why)
        self._save()

    def line(self, text: str) -> None:
        if self._file is None:
            return
        data = (text.rstrip("\r\n") + "\n").encode("utf-8", "replace")
        try:
            if self._size + len(data) > self.limit:
                self._halve()
            self._file.write(data)
            self._file.flush()
            self._size += len(data)
        except OSError:
            self._close()

    def _halve(self) -> None:
        path = os.path.join(self.folder or "", OUTPUT_FILE)
        self._file.close()
        with open(path, "rb") as fh:
            fh.seek(max(0, self._size - self.limit // 2))
            fh.readline()                     # never half a line
            kept = b"[earlier output dropped]\n" + fh.read()
        self._file = open(path, "wb")          # noqa: SIM115
        self._file.write(kept)
        self._size = len(kept)

    def batch(self, batch: tuple) -> None:
        self._end_batch()
        self.data["batches"].append(
            {"batch": [f"{tp2} #{number}" for tp2, number in batch]})
        self._batch = self.clock()
        self.timeline.batch(batch)               # saves, with what is going on

    def _end_batch(self) -> None:
        if self._batch is not None:
            self.data["batches"][-1]["seconds"] = round(self.clock() - self._batch, 1)
            self._batch = None

    def end(self, state: str, found: Sequence[verdicts.Result] = (), **more: Any) -> None:
        self._end_batch()
        self._close()
        if not self.folder:
            return
        self.data.update(more, state=state, ended=self.clock())
        self.data["seconds"] = round(self.data["ended"] - self.data["started"], 1)
        self.data.update(self.timeline.end(self.data, found) or {"stopped_at": None})
        self._save()

    def _close(self) -> None:
        if self._file is not None:
            with contextlib.suppress(OSError):
                self._file.close()
            self._file = None

    def _save(self) -> None:
        if self.folder:
            with contextlib.suppress(OSError, TypeError, ValueError):
                write_text(os.path.join(self.folder, RUN_FILE),
                           json.dumps(self.data, indent=1, ensure_ascii=False) + "\n")


def last_games(plan_dir: str) -> list[str]:
    """The game folders of the last install in `plan_dir`, by its record - all
    of them after a resume too; [] when it is not known."""
    try:
        with open(os.path.join(plan_dir, RUN_FILE), encoding="utf-8") as fh:
            run = json.load(fh)
            return [str(folder) for folder in run.get("folders") or
                    [game["folder"] for game in run["games"]]]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []


def last_second_game(plan_dir: str) -> str:
    """BG2:EE's folder of the last install in `plan_dir`, by its record; "" when
    it is not known, or the install was in BG:EE alone."""
    ran_in = last_games(plan_dir)
    if len(ran_in) > 1:
        return ran_in[-1]
    with contextlib.suppress(OSError, ValueError, TypeError, KeyError, AttributeError, IndexError), \
            open(os.path.join(plan_dir, RUN_FILE), encoding="utf-8") as fh:
        if json.load(fh)["games"][-1]["log"] == EET_LOG:
            return ran_in[-1]
    return ""


def has_eet(folder: str) -> bool:
    """EET's core is in the game's WeiDU.log."""
    return any((verdicts.tp2_name(tp2), number) == ("eet.tp2", 0) for (tp2, _language, number), _line
               in resume.components(_game_log(folder)))


def at_work(folders: Sequence[str]) -> list[str]:
    """mod_installer or WeiDU installing into these games now: left behind by a
    program that was closed by force, or another's."""
    return gamelock.at_work([folder for folder in folders if folder],
                            gamelock.running_executables())


def _put_in_before(plan_dir: str, folders: Sequence[str]) -> list[str]:
    """What the runs before the one to be recorded installed in the same games,
    for a resume: run.json is of the last run alone."""
    ran_in = last_games(plan_dir)
    if not ran_in or not all(any(same_folder(one, folder) for folder in folders)
                             for one in ran_in):
        return []
    try:
        with open(os.path.join(plan_dir, RUN_FILE), encoding="utf-8") as fh:
            run = json.load(fh)
        said = [*(run.get("before") or []), *(one for batch in run["batches"] for one in batch["batch"])]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []
    return list(dict.fromkeys(map(str, said)))


def not_ours(plan_dir: str, folder: str) -> list[str]:
    """The components in `folder`'s WeiDU.log that no record in `plan_dir` has:
    not its plan, not its runs, not what came of the last. Somebody else's."""
    ours: set[Key] = set()
    for name in (PRE_EET_LOG, EET_LOG):
        ours |= {(verdicts.tp2_name(tp2), number) for (tp2, _language, number), _line
                 in resume.components(_read(os.path.join(plan_dir, name)))}
    for name, listed in ((RUN_FILE, "batches"), (RESULTS_FILE, "components")):
        with contextlib.suppress(OSError, ValueError, TypeError, KeyError, AttributeError), \
                open(os.path.join(plan_dir, name), encoding="utf-8") as fh:
            told = json.load(fh)
            for entry in [*told[listed], {"batch": told.get("before") or [""]}]:
                if entry.get("note") == verdicts.UNPLANNED:
                    continue                # found there after the run: somebody else's
                for said in entry.get("batch") or [f"{entry['tp2']} #{entry['component']}"]:
                    tp2, _sep, number = str(said).rpartition(" #")
                    if tp2:
                        ours.add((tp2, int(number)))
    return [f"{tp2} #{number}" for (tp2, _language, number), _line
            in resume.components(_game_log(folder))
            if (verdicts.tp2_name(tp2), number) not in ours]


def save_results(path: str | None, found: list,
                 silences: Sequence[tuple[tuple, float]] = ()) -> None:
    """What each component came to (item 69), for the player and a bug
    report; written on every run, like answers.json. `silences`: each
    batch's longest stretch without output (the watchdog's measurement)."""
    if path:
        data: dict = {"v": 1, "components": [r.as_dict() for r in found]}
        if silences:
            data["silences"] = [{"batch": [f"{tp2} #{number}" for tp2, number in batch],
                                 "seconds": round(seconds, 1)} for batch, seconds in silences]
        with contextlib.suppress(OSError):
            write_text(path, json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def _lone_log(plan_dir: str, game: str) -> str:
    """The planned log of one game installed alone. The planner calls every
    log but EET's WeiDU-BGEE.log, BG2:EE's too; WeiDU.log is EET's, a resumed
    EET's game alone, or a plan written by hand."""
    if os.path.isfile(os.path.join(plan_dir, EET_LOG)):
        return EET_LOG
    alone = game == "BGEE" or os.path.isfile(os.path.join(plan_dir, PRE_EET_LOG))
    return PRE_EET_LOG if game != "EET" and alone else EET_LOG


def phases(plan_dir: str, games: dict[str, str]) -> list[tuple[str, str]]:
    """(planned log, game folder) for each game mod_installer installs into,
    as command() gives them to it."""
    if "EET" in games and "BGEE" in games:
        return [(os.path.join(plan_dir, PRE_EET_LOG), games["BGEE"]),
                (os.path.join(plan_dir, EET_LOG), games["EET"])]
    if len(games) != 1:
        raise ConfigError(f"one game, or BG:EE and EET, are installed into; not "
                          f"{', '.join(games) or 'none'}")
    (game, folder), = games.items()
    log = _lone_log(plan_dir, game)
    return [(os.path.join(plan_dir, log), folder)]


def _read(path: str, start: int = 0) -> str:
    try:
        with open(path, "rb") as fh:
            fh.seek(start)
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _within(folder: str, name: str) -> str:
    """`name` in `folder` as it is written there, whatever its case; else ""."""
    try:
        return next((os.path.join(folder, entry) for entry in os.listdir(folder)
                     if entry.lower() == name.lower()), "")
    except OSError:
        return ""


def _read_mixed(path: str, start: int = 0) -> str:
    """A WeiDU file's text: utf-8, else cp1252, line by line."""
    try:
        with open(path, "rb") as fh:
            fh.seek(start)
            data = fh.read()
    except OSError:
        return ""
    text = redact.decode(data, "utf-8")
    return data.decode("utf-8", errors="replace") if text is None else text


def _translations(plan_log: str, folders: Sequence[str]) -> list[str]:
    """The planned mods' .tra files that word WeiDU's own messages (@-10xx):
    a mod can say "Installing" and "NOT INSTALLED" its own way (ADR-0077)."""
    mods = {parts[0].lower() for parts in
            (p.replace("\\", "/").split("/") for p in re.findall(r"^~([^~]+)~", plan_log, re.MULTILINE))
            if len(parts) > 1}
    texts: list[str] = []
    for folder in folders:
        for mod in sorted(mods):
            root = _within(folder, mod) if folder else ""
            for at, _dirs, files in os.walk(root) if root else ():
                for name in files:
                    if not name.lower().endswith(".tra"):
                        continue
                    try:
                        with open(os.path.join(at, name), "rb") as fh:
                            data = fh.read()
                    except OSError:
                        continue
                    if b"@-10" not in data:
                        continue
                    try:
                        texts.append(data.decode("utf-8-sig"))
                    except UnicodeDecodeError:
                        texts.append(data.decode("cp1252", errors="replace"))
    return texts


def _case(folder: str) -> str:
    """Whether the folder tells capitals apart, by the game's own key file."""
    if not os.path.isfile(os.path.join(folder, "chitin.key")):
        return "case: unknown"
    insensitive = os.path.isfile(os.path.join(folder, "CHITIN.KEY"))
    return "case-insensitive" if insensitive else "case-sensitive"


class _Phase:
    """One game's WeiDU.log and debug file as they were before the run, to
    read what the run added (item 69)."""

    def __init__(self, plan_log: str, folder: str, mods_dir: str = "") -> None:
        self.plan_text = _read(plan_log)
        self.planned = verdicts.log_keys(self.plan_text)
        self.folders = (folder, mods_dir)
        self.log = os.path.join(folder, "WeiDU.log")
        self.debug = os.path.join(folder, DEBUG_FILE)
        self.log_before = _read(self.log)
        self.debug_from = _size(self.debug)

    def named(self) -> list[tuple[Key, str]]:
        """The planned components, each with what the plan's log calls it."""
        def name(comment: str) -> str:
            """Without the version, which is only sometimes there: "Mages: smarter"."""
            version = log_version(comment)
            said = comment.split(" // @")[0].strip()
            return said.removesuffix(version).rstrip(" :") if version else said
        names = [name(match[1]) for match in
                 re.finditer(r"^\s*~[^~]+~\s+#\d+\s+#\d+(?:[^\n]*?//)?([^\n]*)", self.plan_text,
                             re.MULTILINE)]
        if len(names) != len(self.planned):       # a line only one of the two reads
            names = [""] * len(self.planned)
        return list(zip(self.planned, names, strict=True))

    def results(self) -> list[verdicts.Result]:
        # appended to: what this run wrote starts where it ended; a file
        # that shrank was replaced, and is read whole
        start = self.debug_from if _size(self.debug) >= self.debug_from else 0
        words = verdicts.Words().with_tra(_translations(self.plan_text, self.folders))
        return verdicts.results(self.planned, self.log_before, _read(self.log),
                               _read_mixed(self.debug, start), words)


def save_answered(path: str | None, answered: list) -> None:
    """What this install answered, for the player and a bug report (item 63):
    each question's last line, the answer, where it came from. Written on
    every run, empty too, so a run that answered nothing does not leave an
    earlier run's record; on a resume it holds the resumed part only. A
    record only: nothing reads it back to decide."""
    if path:
        data = {"v": 1, "answered": [
            {"question": question_line(a.question), "answer": a.answer, "source": a.source,
             "context": list(a.context)} for a in answered]}
        with contextlib.suppress(OSError):
            write_text(path, json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def _has_mods(game_dir: str) -> str:
    """The WeiDU.log of a game that already has mods installed, else ''."""
    for name in ("WeiDU.log", "weidu.log"):
        path = os.path.join(game_dir, name)
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                if any(line.startswith("~") for line in fh):
                    return path
        except OSError:
            continue
    return ""


# mod_installer reads each of its options from an environment variable too
# (clap's `env`, read from its 16.0.0 source: config/args.rs and options.rs).
# One the command line does not set would come from the player's environment
# - NEW_EET_DIR or OVERWRITE change what the install does - so none reaches it
# (review of #86). Its OCAMLRUNPARAM option is WeiDU's memory tuning.
MOD_INSTALLER_ENV = (
    "ABORT_ON_WARNINGS", "BATCH_MODE", "BATCH_SIZE", "BATCH_SKIP", "BG1_GAME_DIRECTORY",
    "BG1_LOG_FILE", "BG2_GAME_DIRECTORY", "BG2_LOG_FILE", "CASEFOLD", "CHECK_LAST_INSTALLED",
    "DEPTH", "DOWNLOAD", "FETCH_WEIDU_BINARY", "GAME_DIRECTORY", "GENERATE_DIRECTORY",
    "LOG_FILE", "LOOKBACK", "MOD_DIRECTORIES", "NEVER_ABORT", "NEW_EET_DIR",
    "NEW_PRE_EET_DIR", "OCAMLRUNPARAM", "OVERWRITE", "SKIP_INSTALLED", "STRICT_MATCHING",
    "TICK", "TIMEOUT", "WEIDU_BINARY", "WEIDU_LOG_MODE")


def version_of(program: str, config_dir: str) -> str:
    """The version `program --version` says (mod_installer 16.0.0 prints
    "mod_installer 16.0.0"), "" when it says none: the parser config is
    written only for the version whose defaults it carries (ADR-0057).
    mod_installer loads, and on a mismatch rewrites, its parser config before
    it reads its arguments (src/main.rs): it is pointed at `config_dir`, the
    install's own folder, never the player's (review of #120)."""
    try:
        out = childenv.run([program, "--version"], capture_output=True,  # noqa: S603
                           text=True, encoding="utf-8", errors="replace", timeout=20,
                           check=False, stdin=subprocess.DEVNULL,
                           env={**mod_installer_env(),
                                **mi_parser.environment(config_dir)}).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    words = out.split()
    return words[1] if len(words) >= 2 and words[0] == mi_parser.APP else ""


def mod_installer_env() -> dict[str, str]:
    """The child's environment (childenv) without mod_installer's options,
    logging at info so its batches and questions are seen."""
    env = child_env({"RUST_LOG": "info"}) or dict(os.environ)
    drop = {name.upper() for name in MOD_INSTALLER_ENV}
    return {key: value for key, value in env.items() if key.upper() not in drop}


def _program(path: str) -> bool:
    """A file this system runs: executable on POSIX; on Windows, where every
    file reads as executable, by its extension (PATHEXT)."""
    if not os.path.isfile(path):
        return False
    if sys.platform == "win32":
        known = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").lower().split(";")
        return os.path.splitext(path)[1].lower() in known
    return os.access(path, os.X_OK)


def preflight(games: dict[str, str], mods_dir: str, mod_installer: str, weidu: str,
              allow_existing: bool = False,
              in_use: Callable[[dict[str, str]], list[str]] | None = None,
              confirmed_closed: bool = False) -> list[str]:
    """What stops the install before it starts, in words; [] when nothing.
    `in_use`: what says a game is running (gamelock, item 67).
    `confirmed_closed`: the player confirmed the games are closed, for where
    the running programs cannot be seen (a sandbox, ADR-0063)."""
    if in_use is None:
        def in_use(folders: dict[str, str]) -> list[str]:
            return gamelock.problems(folders, confirmed_closed=confirmed_closed)
    problems = []
    for name, folder in games.items():
        if not os.path.isdir(folder):
            problems.append(f"{name}: {folder} is not a folder")
        elif not os.path.isfile(os.path.join(folder, "chitin.key")):
            problems.append(f"{name}: no chitin.key in {folder} - not a game folder")
        elif not allow_existing and (installed := _has_mods(folder)):
            problems.append(f"{name}: {folder} already has mods installed "
                            f"({installed}); the plan is for a fresh game - "
                            "restore its backup first")
    if not os.path.isdir(mods_dir):
        problems.append(f"the mods folder {mods_dir} does not exist - download first")
    elif sys.platform.startswith("linux"):
        # mod_installer hands WeiDU lower-cased paths (ADR-0022): every name,
        # at any depth (casing.py lower-cases them on the player's word)
        mixed = casing.mixed_case(mods_dir)
        if mixed:
            problems.append(f"mods must be lower-case on Linux: {mixed[0]} in {mods_dir}"
                            + (f" and {len(mixed) - 1} more" if len(mixed) > 1 else ""))
    # An accented BG:EE folder is not refused: EET is told it through WeiDU's
    # input, as UTF-8, and the real WeiDU v251 opens it so on Windows too
    # (measured in CI, item 22b; ADR-0046).
    for name, path in (("mod_installer", mod_installer), ("WeiDU", weidu)):
        if not _program(path):
            problems.append(f"{name} is not a program here: {path}")
    problems += in_use({name: folder for name, folder in games.items()
                        if os.path.isdir(folder)})
    return problems


def command(plan_dir: str, games: dict[str, str], mods_dir: str, mod_installer: str,
            weidu: str, language: str = "en_US") -> list[str]:
    """mod_installer's command for a planned install, as the scripts write it
    but for --download.
    `games` is {"BGEE": ..., "EET": ...} for EET, else one game."""
    # --download=false: a mod missing is an error, not mod_installer asking for
    # a URL and downloading it itself (ADR-0046) - the generated scripts leave
    # that to the player at their terminal. --skip-installed=false: its skip
    # reads `weidu.log` in lower case (16.0.0), so on Linux it skips nothing
    # while elsewhere it would; what is left to install is worked out here
    # (resume.py), the same on every system (item 23).
    # --check-last-installed=false: after each component it compares the last
    # line of `weidu.log` with the plan, the tp2's case included, and WeiDU
    # writes it in capitals: on Windows, and in a Linux folder that does not
    # tell capitals (NTFS, ext4 with casefold), an install stopped after its first
    # component unless the mod's tp2 was in capitals too. What went in is
    # checked here, from the same log (results.py, ADR-0053)
    tail = ["--mod-directories", mods_dir, "--weidu-binary", weidu, "--language", language,
            "--download=false", "--skip-installed=false",
            "--check-last-installed=false"]
    if "EET" in games and "BGEE" in games:
        return [mod_installer, "eet",
                "--bg1-game-directory", games["BGEE"],
                "--bg1-log-file", os.path.join(plan_dir, PRE_EET_LOG),
                "--bg2-game-directory", games["EET"],
                "--bg2-log-file", os.path.join(plan_dir, EET_LOG), *tail]
    (game, folder), = games.items()
    log = _lone_log(plan_dir, game)
    return [mod_installer, "normal", "--game-directory", folder,
            "--log-file", os.path.join(plan_dir, log), *tail]


class InstallRun:
    """
    One run of mod_installer. `on_event` gets every line, batch and answer;
    `ask(question, batch)` is called for a question nothing recorded answers,
    from the thread that called run(), and returns the answer - None cancels.
    """

    def __init__(self, argv: list[str], logs: list[str], cwd: str,
                 ask: Callable[[str, tuple], str | None],
                 on_event: Callable[[Event], None] = lambda _event: None,
                 bgee_dir: str | None = None, quiet_s: float = QUIET_S,
                 grace_s: float = GRACE_S, drain_s: float = DRAIN_S,
                 silent_s: float = SILENT_S,
                 games: dict[str, str] | None = None, tools: tuple[str, ...] = (),
                 running: Callable[[], list[gamelock.Running] | gamelock.Unverifiable | None] =
                 gamelock.running_executables,
                 asked_file: str | None = None,
                 phases: list[tuple[str, str]] | None = None,
                 results_file: str | None = None,
                 expected: dict[Key, list[tuple[str, str]]] | None = None,
                 by_key: dict[Key, dict[str, str]] | None = None,
                 row_keys: dict[Key, list[str]] | None = None,
                 parser_dir: str | None = None,
                 raw_texts: dict[tuple[Key, str], str] | None = None,
                 journal: Journal | None = None, mods_dir: str = "",
                 settle_s: float | None = None) -> None:
        self.settle_s = SETTLE * quiet_s if settle_s is None else settle_s
        # the output not yet read; whether WeiDU is undoing a failure; whether
        # this batch's one Enter is spent; failures read, and how many had
        # been when the player was asked (ADR-0077)
        self._lines: queue.Queue[str | None] | None = None
        self._failed, self._entered = False, False
        self._failures = 0
        self._asked_at: int | None = None
        self._words = verdicts.Words()
        self._shell: list[str] = []          # this batch's shell failures
        self.journal = journal or Journal(None)
        self.journal.timeline.complain = self._complain
        recorded: dict = {}
        for path in logs:
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    recorded.update(recorded_answers(fh.read()))
            except OSError:
                continue
        self.argv, self.cwd, self.ask, self.on_event = argv, cwd, ask, on_event
        self.bgee_dir = bgee_dir
        self.asked_file = asked_file          # what was answered, recorded (item 63)
        # item 69: each game's log and debug file as they were before
        self._phases = [_Phase(log, folder, mods_dir) for log, folder in phases or []]
        self.results_file = results_file
        # item 67: a game started during the run is said at the next batch
        self.games, self.tools, self.running = games or {}, tools, running
        self._said: set[str] = set()
        # item 48 (ADR-0049): each component's questions, (key, text) in the
        # order its files ask them, and the player's answers by key
        self.expected = expected or {}
        self.by_key = by_key or {}
        self._given: set[tuple[Key, str]] = set()      # answered by key in this batch
        # the question of each recorded answer, only for the rows this program
        # wrote in that order (an Orchestrator log records them as asked)
        self.answers = Answers(recorded, row_keys or {})
        self.quiet_s, self.grace_s, self.drain_s = quiet_s, grace_s, drain_s
        self.silent_s = silent_s
        # ADR-0057: mod_installer's parser config for this install, with the
        # expected questions it would not ask; the phrases added
        self.parser_dir = parser_dir
        # each expected question as WeiDU prints it, by (component, key): its
        # lines and spaces, which the phrase is taken from; else its text
        self.raw_texts = raw_texts or {}
        self.parser_phrases: list[str] = []
        self._cancel = threading.Event()
        self._why = ""                       # said in the run's record when cancelled
        self._process: subprocess.Popen | None = None
        self._job = _Job()

    def _complain(self, text: str) -> None:
        _LOG.warning("%s", text)
        self.on_event(Event("line", text))

    def _planned(self) -> list[tuple[Key, str]]:
        """Every component of this run, in order, and what the plan calls it;
        for the timeline only, so nothing in here stops the install."""
        try:
            return [pair for phase in self._phases for pair in phase.named()]
        except Exception:
            _LOG.exception("what is planned is not known to %s", timeline.FILE)
            return []

    def _in_game(self, key: Key, nth: int) -> bool | None:
        """Whether the game the run's `nth` component goes into lists `key` by
        now: read at the end of a WeiDU, which writes its log then."""
        for phase in self._phases:
            if nth <= len(phase.planned):
                try:
                    with open(phase.log, "rb") as fh:
                        text = fh.read().decode("utf-8", "replace")
                except OSError:
                    return None                # not there, or not to be read: not a no
                return key in verdicts.log_keys(text)
            nth -= len(phase.planned)
        return None

    def _raw(self) -> list[str]:
        """Every expected question as WeiDU prints it - never the text with
        its spaces collapsed, whose phrase may match no line (review of #120)."""
        return [raw for raw in self.raw_texts.values() if raw]

    def cancel(self, why: str = "") -> None:
        """Stop the install, from any thread; `why` ("at closing") is recorded."""
        self._why = why
        self._cancel.set()

    def failed_meanwhile(self) -> bool:
        """WeiDU has failed since the player was asked, by what was read or
        still waits to be: what is shown is not a question any more. Not once
        this batch's Enter is spent: then the player decides. From any thread."""
        lines, since = self._lines, self._asked_at
        if lines is None or since is None or self._entered:
            return False
        with lines.mutex:
            waiting = list(lines.queue)
        return self._failures + sum(verdicts.says_stopped(w) for w in waiting if w) > since

    def describe(self, text: str, batch: tuple) -> dict:
        """What to show for a question: {"question", "recognised",
        "choices", "components": ["tp2 #n"]}."""
        expected = [(component, key, question) for component in batch
                    for key, question in self.expected.get(component, ()) if question]
        found = match_question(text, expected) if expected else None
        question, choices = split_question(text)
        components = list(batch)
        if found is not None:
            question = next(t for c, k, t in expected if (c, k) == found)
            components = [found[0]]
        return {"question": question, "recognised": found is not None, "choices": choices,
                "components": [f"{tp2} #{number}" for tp2, number in components]}

    def _recognised(self, text: str, batch: tuple) -> bool:
        """It ends with a question the scan of the batch's mods found."""
        expected = [(component, key, question) for component in batch
                    for key, question in self.expected.get(component, ())]
        return match_question(text, expected) is not None

    def _unsure(self, text: str, batch: tuple) -> bool:
        """Nothing says this is a question: not EET's, none of the batch's,
        no recorded answer waiting."""
        if self.bgee_dir and EET_FOLDER_QUESTION in text.lower():
            return False
        return not self.answers.waiting() and not self._recognised(text, batch)

    def _knew(self, text: str, batch: tuple) -> str:
        """What was known about a question, and so why it was or was not
        answered without the player (for the log, ADR-0080)."""
        expected = [(component, key, question) for component in batch
                    for key, question in self.expected.get(component, ())]
        found = match_question(text, expected) if expected else None
        if found is None:
            scan = (f"not one of the {len(expected)} question(s) the scan of the mods found"
                    if expected else "the scan of the mods found no question for it")
        else:
            stored = found[1] in self.by_key.get(found[0], {})
            scan = (f"recognised as {found[1]!r} of {found[0]}, "
                    f"{'with' if stored else 'without'} a stored answer")
        return (f"{scan}; {'a' if self.answers.waiting() else 'no'} recorded answer left; "
                f"BG:EE folder {'known' if self.bgee_dir else 'not set'}")

    def _send(self, process: subprocess.Popen, answer: str) -> bool:
        try:
            if process.stdin is None:
                raise OSError("no standard input")
            process.stdin.write(answer + "\n")
            process.stdin.flush()
        except OSError:
            return False                  # it ended meanwhile: its exit code says how
        return True

    def _release(self, process: subprocess.Popen, batch: tuple) -> None:
        """mod_installer waits for a line although WeiDU has failed: Enter,
        once a batch."""
        self._entered = True
        if self._send(process, ""):
            said = ("-- mod_installer asked for input after WeiDU had failed: its output, "
                    "not a question; Enter sent")
            self.journal.line(said)
            self.on_event(Event("line", said, batch))

    def run(self) -> Outcome:
        outcome = Outcome(None)
        # Its own process group (POSIX) or job (Windows): cancelling, or its
        # end, must reach WeiDU and whatever else it started too.
        group: dict = {"start_new_session": True}
        if sys.platform == "win32":
            group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        env = mod_installer_env()
        # only the mod_installer whose defaults the file carries uses it
        if self.parser_dir and version_of(self.argv[0], self.parser_dir) == mi_parser.VERSION:
            try:
                extra, self.parser_phrases = mi_parser.write(self.parser_dir, self._raw())
                env.update(extra)
            except OSError:
                self.parser_phrases = []   # its defaults: as without the config
        planned = self._planned()             # before there is a program to leave alone
        try:
            process = childenv.popen(  # the player's own mod_installer
                self.argv, cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, env=env,
                text=True, encoding="utf-8", errors="replace", bufsize=1, **group)
        except OSError as exc:
            # it never started: an earlier run's record must not stay (review of #98)
            save_answered(self.asked_file, [])
            save_results(self.results_file, [])
            self.journal.not_started(exc.strerror or str(exc), planned)
            raise
        self._process = process
        try:
            self._job = _Job.holding(process)
        except OSError as exc:
            # Whatever refused it: it must not go on where Cancel cannot reach
            # it, and nobody will read its output
            process.kill()
            for pipe in (process.stdin, process.stdout):
                if pipe is not None:
                    with contextlib.suppress(OSError):
                        pipe.close()
            process.wait()
            self.journal.not_started(exc.strerror or str(exc), planned)
            raise
        self.journal.timeline.in_game = self._in_game
        self.journal.start(planned)           # it is running: the output rotates
        state = "interrupted"
        _LOG.info("install: %s; game folders %s", self.argv,
                  {name: f"{folder} ({_case(folder)})" for name, folder in self.games.items()})
        try:
            self._pump(process, outcome)
            state = "cancelled" if outcome.cancelled else "ended"
        finally:
            save_answered(self.asked_file, outcome.answered)
            # Only standard input is closed here: the output belongs to the
            # thread reading it, which closes it at its end. Closing it from
            # here while that thread waits on it would wait as long as anything
            # mod_installer started keeps it open (review of the tree kill).
            with contextlib.suppress(OSError):
                if process.stdin is not None:
                    process.stdin.close()
            outcome.returncode = process.wait()
            self._job.close()
            outcome.results = [r for phase in self._phases for r in phase.results()]
            verdicts.with_shell(outcome.results, self._shell)
            save_results(self.results_file, outcome.results, outcome.silences)
            if outcome.cancelled and self._why:
                state = f"cancelled {self._why}"
                self.journal.line(f"-- the install was {state}")
            self.journal.end(state, outcome.results, returncode=outcome.returncode)
            if self.journal.timeline.stopped is not None:
                outcome.stopped, outcome.why = self.journal.timeline.stopped
            _LOG.info("install %s, exit status %s; %s", state, outcome.returncode,
                      "; ".join(f"{r.key[0]} #{r.key[1]} {r.status} {r.errors}"
                                for r in outcome.results if r.status != verdicts.OK))
        return outcome

    def _pump(self, process: subprocess.Popen, outcome: Outcome) -> None:
        """Read the output until it ends, answering and cancelling as it goes."""
        lines: queue.Queue[str | None] = queue.Queue()
        self._lines, self._failed, self._entered = lines, False, False
        self._words = verdicts.Words().with_tra(
            text for phase in self._phases
            for text in _translations(phase.plan_text, phase.folders))
        self.journal.timeline.words = self._words
        stdout = process.stdout

        def read() -> None:
            if stdout is not None:
                with stdout:
                    for line in stdout:
                        lines.put(line)
            lines.put(None)
        threading.Thread(target=read, daemon=True).start()
        reader = OutputReader()
        exited_at: float | None = None
        last_output, warned = time.monotonic(), False
        recent: list[str] = []                       # the last lines, for a warning
        batch: tuple = ()
        longest = 0.0

        def close_batch(up_to_now: bool = True) -> None:
            """Record the batch's longest silence; `up_to_now`: count the one
            still going (not when the player was the one being waited on)."""
            if batch:
                now = time.monotonic() - last_output if up_to_now else 0.0
                outcome.silences.append((batch, max(longest, now)))

        def watch() -> None:
            """The silence so far, measured and said once past the threshold:
            on every pass, so dots arriving faster than the queue's wait do not
            keep it from being looked at (second review of #115)."""
            nonlocal longest, warned
            silent = time.monotonic() - last_output
            longest = max(longest, silent)
            if not reader.asking:
                self.journal.timeline.silent(silent)
            if not warned and not reader.asking and silent >= self.silent_s:
                warned = True
                said = self._silence_text(silent, recent, batch)
                self.journal.timeline.warning(said)
                self.on_event(Event("watchdog", said, batch))
        while True:
            if self._cancel.is_set():
                self._stop(process)
                outcome.cancelled = True
                close_batch()
                return
            if exited_at is None and process.poll() is not None:
                exited_at = time.monotonic()
            if exited_at is not None and time.monotonic() - exited_at > self.drain_s:
                # mod_installer has ended and something it started still holds
                # its output (review of #83): what is left would go on writing
                # into the game folder, alone - it is stopped, and said so.
                self._stop(process)
                self.on_event(Event("line", "mod_installer ended, but what it started "
                                            "was still running: stopped"))
                close_batch()
                return
            try:
                line = lines.get(timeout=self.quiet_s if reader.asking
                                 else min(self.quiet_s, 0.1))
            except queue.Empty:
                if (reader.asking and not self._failed
                        and time.monotonic() - last_output < self.settle_s
                        and self._unsure(reader.pending, reader.batch)):
                    continue              # may be output, with more to come
                question = reader.question() if reader.asking else None
                if reader.overtaken and self._failed and not self._entered:
                    reader.overtaken = False
                    self._release(process, batch)
                if question is not None:
                    if not self._answer(process, question, outcome):
                        self._stop(process)
                        outcome.cancelled = True
                        close_batch(up_to_now=False)    # the player's time is not silence
                        return
                    # answered: alive; its window is not the last output any
                    # more (a silence after it is not that question waiting)
                    last_output, warned, recent = time.monotonic(), False, []
                    continue
                watch()
                continue
            if line is None:
                longest = max(longest, time.monotonic() - last_output)
                close_batch()
                return
            events = reader.feed(line)
            if verdicts.says_stopped(line):
                self._failures, self._failed = self._failures + 1, True
            elif self._failed and not reader.asking and self._words.goes_on(line):
                self._failed = False              # the next component is at work
            if said := verdicts.shell_line(line):
                self._shell = [*self._shell, said][-3:]
            if events:                  # not mod_installer's rows of dots
                self.journal.line(line)
            if events:
                # a line that says something; mod_installer 12.1.1's rows of
                # dots (no events) are not output - they come exactly while
                # WeiDU is silent (review of #115)
                longest = max(longest, time.monotonic() - last_output)
                last_output, warned = time.monotonic(), False
                if line.strip():
                    recent = (recent + [line.rstrip()])[-5:]
                if not reader.asking:          # not what the question repeats
                    self.journal.timeline.line(line)
            for event in events:
                if event.kind == "batch":
                    close_batch()
                    self.journal.batch(event.batch)
                    batch, longest = event.batch, 0.0
                    self._failed, self._entered, self._shell = False, False, []
                    reader.overtaken = False
                    self.answers.start(event.batch)
                    self._given = set()
                self.on_event(event)
                if event.kind == "batch":
                    self._game_started(event.batch)
            if not events:
                watch()                            # a dot: still silent

    def _silence_text(self, silent: float, recent: list[str], batch: tuple) -> str:
        """What the watchdog says (ADR-0049 point 4): how long, what it may
        be, the last lines - and the question mod_installer did not put to
        anyone when the last line is one the batch's mods ask."""
        minutes = f"{silent / 60:.0f} minute(s)" if silent >= 60 else f"{silent:.1f} s"
        expected = [(component, key, text) for component in batch
                    for key, text in self.expected.get(component, ())]
        window = "\n".join(recent)
        found = match_question(window, expected) if expected and window else None
        asked = {(c, k): t for c, k, t in expected}
        if found is not None and not mi_parser.asked(
                self.raw_texts.get(found) or asked.get(found, ""), self.parser_phrases):
            what = ("WeiDU seems to be waiting for an answer to a question mod_installer "
                    "does not put to anyone (it asks only questions with words such as "
                    "\"enter\" or \"choose\"): it will wait until mod_installer's timeout. "
                    "Cancel and install that mod by hand, or wait.")
        else:
            what = ("WeiDU may be working without a word (some components take long), or "
                    "waiting for an answer mod_installer did not recognise. Nothing is "
                    "stopped.")
        last = "\n".join(f"    {line}" for line in recent) or "    (no output yet)"
        return f"No output for {minutes}. {what} The last lines:\n{last}"

    def _game_started(self, batch: tuple) -> None:
        """Say once each program found running from a game folder at a
        batch: mod_installer has started this batch's WeiDU already, so it
        cannot be held back - only explained if WeiDU then fails (ADR-0051)."""
        if not self.games:
            return
        for line in gamelock.running_in(self.games, self.running(), ignore=self.tools):
            if line not in self._said:
                self._said.add(line)
                self.journal.timeline.warning(f"{line} is running from the game folder")
                self.on_event(Event("line", f"warning: {line} is running from the game "
                                            "folder while it is installed into - WeiDU "
                                            "fails if it cannot write dialog.tlk; close "
                                            "it", batch))

    def _answer(self, process: subprocess.Popen, question: Event, outcome: Outcome) -> bool:
        """Answer `question`; False when the player cancelled instead."""
        text = question.text
        history = self.journal.timeline

        def about() -> tuple[str, Key | None]:
            said, asker = self.describe(text, question.batch), None
            if said["recognised"]:
                tp2, _sep, number = said["components"][0].rpartition(" #")
                asker = (tp2, int(number))
            return said["question"] or question_line(text), asker
        if self.bgee_dir and EET_FOLDER_QUESTION in text.lower():
            answer, source = self.bgee_dir, "EET"
        else:
            known = self._by_question(text, question.batch)
            if known is not None:
                answer, source = known
            elif self._failed and not self._entered and not self._recognised(text,
                                                                           question.batch):
                self._release(process, question.batch)    # the failure's own output
                return True
            else:
                self._asked_at = self._failures
                history.asked(about, player=True)
                given = self.ask(text, question.batch)
                taken_back = not self._cancel.is_set() and self.failed_meanwhile()
                self._asked_at = None
                if taken_back:
                    history.answered(None, "")
                    self._release(process, question.batch)
                    return True
                if given is None:
                    _LOG.info("question while installing %s cancelled; %s; asked:\n%s",
                              [f"{tp2} #{number}" for tp2, number in question.batch],
                              self._knew(text, question.batch), text)
                    return False
                answer, source = given, "player"
        if source != "player":
            history.asked(about, player=False)
        history.answered(answer, source)
        if not self._send(process, answer):
            return True
        context = tuple(line.strip() for line in text.splitlines() if line.strip())[-4:]
        outcome.answered.append(Answered(text, answer, source, context))
        _LOG.info("question while installing %s, answered %r from %s; %s; asked:\n%s",
                  [f"{tp2} #{number}" for tp2, number in question.batch], answer, source,
                  self._knew(text, question.batch), text)
        self.journal.line(f"-> {answer}  ({source})")
        self.on_event(Event("answer", f"{answer}  ({source})", question.batch))
        return True

    def _by_question(self, text: str, batch: tuple) -> tuple[str, str] | None:
        """
        The answer to give without asking, and where it came from. A question
        recognised by its expected text (match_question) is answered by its
        key - the player's answer for it, else the log's recorded answer for
        that very question - and when neither has one it is asked: a
        recorded answer meant for another question is never given to it.
        One not recognised takes the next recorded answer, as ADR-0045 does.
        """
        expected = [(component, key, question) for component in batch
                    for key, question in self.expected.get(component, ())]
        found = match_question(text, expected) if expected else None
        if found is None:
            recorded = self.answers.next()
            return (recorded, "recorded") if recorded is not None else None
        component, key = found
        positional = self.answers.take(component, key)       # kept in step
        stored = self.by_key.get(component, {}).get(key)
        if (component, key) in self._given:
            # asked again in this batch: a loop refusing the answer, or a
            # question asked on purpose several times - the player answers
            # (review of #111: never the same stored answer forever)
            return (positional, "recorded") if positional is not None else None
        if stored is not None:
            self._given.add((component, key))
            return stored, "by question"
        if positional is None and not self.answers.keyed(component):
            # another tool's row (answers as asked): in order, as before
            positional = self.answers.next()
        return (positional, "recorded") if positional is not None else None

    def _stop(self, process: subprocess.Popen) -> None:
        """Stop mod_installer and what it started: terminate, then kill."""
        if process.poll() is None:
            self._signal(process, kill=False)
            deadline = time.monotonic() + self.grace_s
            while process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
        # WeiDU may outlive mod_installer: the group goes, whatever is left of it
        self._signal(process, kill=True)

    def _signal(self, process: subprocess.Popen, kill: bool) -> None:
        """Terminate (or kill) mod_installer's process group, or its job."""
        if sys.platform == "win32":
            if kill:
                # the job holds every process it started, living parent or not
                self._job.terminate()
            elif process.poll() is None:
                process.send_signal(signal.CTRL_BREAK_EVENT)
            return
        with contextlib.suppress(ProcessLookupError, PermissionError):   # gone already
            os.killpg(process.pid, signal.SIGKILL if kill else signal.SIGTERM)


class _Job:
    """
    Windows: a Job Object holding mod_installer and every process it starts
    (they inherit it), killed together whatever order they die in - taskkill
    /T walks the tree from a living parent, and finds nothing once
    mod_installer is gone (review of #83). It is also killed when this
    program ends (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE). Elsewhere it does
    nothing: the process group does this.
    """

    def __init__(self, handle: int | None = None) -> None:
        self.handle = handle

    @classmethod
    def holding(cls, process: subprocess.Popen) -> _Job:
        return cls(_new_job(process)) if sys.platform == "win32" else cls()

    def terminate(self) -> None:
        if self.handle and sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            ctypes.WinDLL("kernel32").TerminateJobObject(wintypes.HANDLE(self.handle), 1)

    def close(self) -> None:
        if self.handle and sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            ctypes.WinDLL("kernel32").CloseHandle(wintypes.HANDLE(self.handle))
        self.handle = None


def _ended(process: subprocess.Popen, within: float = 1.0) -> bool:
    """Whether `process` is over, or is ending now."""
    try:
        process.wait(within)
    except subprocess.TimeoutExpired:
        return False
    return True


def _new_job(process: subprocess.Popen) -> int | None:
    """A kill-on-close Job Object, `process` in it (Windows only). None when it
    has ended already: Windows refuses it ("access denied"), and what it said
    and its exit status are the outcome - an argument it does not take, a mod
    it does not find - not that it could not be held."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                        ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD),
                        ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t),
                        ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic),
                        ("IoInfo", ctypes.c_ulonglong * 6),
                        ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
        info = Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000   # KILL_ON_JOB_CLOSE
        ok = kernel32.SetInformationJobObject(
            wintypes.HANDLE(job), 9, ctypes.byref(info), ctypes.sizeof(info))
        ok = ok and kernel32.AssignProcessToJobObject(
            wintypes.HANDLE(job), wintypes.HANDLE(int(process._handle)))  # noqa: SLF001
        if not ok:
            error = ctypes.get_last_error()
            kernel32.CloseHandle(wintypes.HANDLE(job))
            if error == 5 and _ended(process):       # ERROR_ACCESS_DENIED
                return None
            raise OSError(error, "mod_installer could not be put in a job")
        return job
    raise OSError("Job Objects are Windows'")


RESUME_DIR = "resume"


def _game_log(folder: str) -> str:
    """The game's own WeiDU.log ("" when it has none), whatever its case."""
    for name in ("WeiDU.log", "weidu.log", "WEIDU.LOG"):
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as fh:
                return fh.read()
    return ""


def _phases(plan_dir: str, games: dict[str, str]) -> list[tuple[str, str]]:
    """(planned log, game folder) for each log the install runs, in order."""
    if "EET" in games and "BGEE" in games:
        pairs = [(PRE_EET_LOG, games["BGEE"]), (EET_LOG, games["EET"])]
    else:
        (game, folder), = games.items()
        log = _lone_log(plan_dir, game)
        pairs = [(log, folder)]
    return [(log, folder) for log, folder in pairs
            if os.path.isfile(os.path.join(plan_dir, log))]


def _in_folder(base: str, relative: str) -> str | None:
    """`relative` under `base`, each part matched whatever its case (WeiDU
    and the mods mix them; Linux does not); None when it is not there."""
    path = base
    for part in relative.replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        if part == ".." or not os.path.isdir(path):
            return None
        exact = os.path.join(path, part)
        if os.path.exists(exact):
            path = exact
            continue
        found = [name for name in os.listdir(path) if name.lower() == part.lower()]
        if not found:
            return None
        path = os.path.join(path, found[0])
    return path


_BACKUP = re.compile(r"^\s*BACKUP\s+(?P<q>[~\"])(?P<dir>[^~\"]+)(?P=q)", re.MULTILINE)


def _left_half_way(folder: str, tp2: str, number: int) -> str | None:
    """
    The uninstall record a component stopped half-way leaves in the game:
    WeiDU keeps <its BACKUP folder>/<n>/UNINSTALL.<n> from the component's
    start, and writes its WeiDU.log line only at its end. Measured with
    WeiDU 251, a Cancel inside a component: the files it had copied stay in
    the game, the record lists them, the log does not.
    """
    tp2_path = _in_folder(folder, tp2)
    backup = None
    if tp2_path is not None and os.path.isfile(tp2_path):
        with open(tp2_path, encoding="utf-8", errors="replace") as fh:
            match = _BACKUP.search(fh.read())
        backup = match["dir"].strip() if match else None
    folder_of_mod = os.path.dirname(tp2.replace("\\", "/"))
    if backup is None:
        backup = folder_of_mod + "/backup"
    # `BACKUP ~%MOD_FOLDER%/backup~`, a frequent form (review of #89)
    backup = re.sub(r"%MOD_FOLDER%", lambda _m: folder_of_mod, backup, flags=re.IGNORECASE)
    record = _in_folder(folder, f"{backup}/{number}/UNINSTALL.{number}")
    return record if record is not None and os.path.isfile(record) else None


# EET's core finds the Documents folder with a batch file (EET/lib/macros.tph,
# GET_USER_DIRECTORY, upstream since 38db44c): `for /f "tokens=3,*"` over
# `reg query ... /v Personal`, then `set DOC_DIR=` the first of the two
# variables - the third token only, so a value with a space is cut at it.
# Matched, not copied (EET is GPL-3.0): any variable letter, "tokens=3*"
# without the comma, and a `do (set ...)` are the same cut.
_EET_DOCUMENTS_CUT = re.compile(
    r'^\s*@?for\s+/f\s+"tokens=3,?\*"\s+%%(\w)\s+in\b[^\n]*/v\s+Personal\b[^\n]*\bdo\s*'
    r'(?P<open>\()?\s*set\s+"?DOC_DIR=%%\1"?\s*(?P<close>\))?\s*$', re.IGNORECASE | re.MULTILINE)
_COMMENT = re.compile(r"^\s*(?:@?rem\b|::|//)", re.IGNORECASE)


def _depth_change(line: str) -> int:
    """How many blocks a batch line opens less how many it closes: its `(`
    and `)` outside double quotes and not escaped with `^`."""
    change, quoted, escaped = 0, False, False
    for char in line:
        if escaped:
            escaped = False
        elif char == "^" and not quoted:
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted and char == "(":
            change += 1
        elif not quoted and char == ")":
            change -= 1
    return change


def _fixed_in_block(text: str, cut: re.Match) -> bool:
    """A cut that opens a block - `do (set DOC_DIR=%%a` - and sets the whole
    path within it before the block closes (`set "DOC_DIR=%%a %%b"`): the one
    way a later line fixes it (review of #100). Comments do not count. A
    block nested inside it (`if ... (` over lines, `) else (`) does not
    close it; a set inside such a block depends on its condition and does
    not count either (review of #100's merge)."""
    if not cut.group("open") or cut.group("close"):
        return False
    var = cut.group(1)
    whole = re.compile(r'^\s*set\s+"?DOC_DIR=%%' + var + r"\s+%%\w", re.IGNORECASE)
    depth = 1
    for line in text[cut.end():].splitlines():
        if not line.strip() or _COMMENT.match(line):
            continue
        if depth == 1 and whole.match(line):
            return True
        depth += _depth_change(line)
        if depth <= 0:
            return False
    return False


_SHELL_FOLDERS = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"


def _documents_value() -> str | None:
    """The Documents folder as the registry holds it, before %VARIABLES% are
    expanded - what EET's batch file reads; None off Windows or unreadable."""
    if sys.platform == "win32":
        import winreg  # noqa: PLC0415 (Windows only)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _SHELL_FOLDERS) as key:
                value, _kind = winreg.QueryValueEx(key, "Personal")
            return str(value)
        except OSError:
            return None
    return None


def _eet_core_in(folder: str) -> bool:
    """EET's core is already in this game's WeiDU.log: past the cut."""
    for name in ("WeiDU.log", "weidu.log", "WEIDU.LOG"):
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as fh:
                return re.search(r"^\s*~[^~]*\beet\.tp2~\s+#\d+\s+#0\b", fh.read(),
                                 re.IGNORECASE | re.MULTILINE) is not None
    return False


# EET v15 on: where macros.tph's INIT_WEIDU_BIN puts EET's own copy of WeiDU
_EET_WEIDU_COPY = "weidu_external/data/%tp2_base_name%"


def tell_eet(game: str, bgee_dir: str) -> None:
    """
    Write the BG:EE folder where EET v15 looks before it asks for it
    (lib/bgee_dir.tph: `weidu_external/data/EET/bgee_dir.txt`), so that it does
    not: the project knows it, and mod_installer answers in English only
    (ADR-0075). An earlier EET asks as before, and so does this one when the
    file cannot be written - but one left there naming another game would be
    believed: it goes, or the install does not start.
    """
    folder = os.path.join(game, "weidu_external", "data", "EET")
    path = os.path.join(folder, "bgee_dir.txt")
    try:
        # as WeiDU reads a path: the system's bytes, no line end
        data = os.path.abspath(bgee_dir).encode("mbcs" if sys.platform == "win32"
                                                else sys.getfilesystemencoding(),
                                                "strict" if sys.platform == "win32"
                                                else "surrogateescape")
        os.makedirs(folder, exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
    except (OSError, UnicodeError) as exc:
        try:
            os.remove(path)
        except (FileNotFoundError, NotADirectoryError):
            return                            # EET asks
        except OSError:
            raise ConfigError(f"EET would import the game named in {path}, which can be "
                              f"neither written nor removed ({exc})") from exc


def prepare_eet(game: str, mods_dir: str) -> str | None:
    """
    Give EET's data folder both its names, where a file system tells `EET`
    from `eet` (ADR-0075); the path of the link made, None when none is needed.

    EET v15 writes `weidu_external/data/EET/bgee_dir.txt`, then copies WeiDU
    to `weidu_external/data/<its tp2's name>/weidu`: `eet`, since mod_installer
    hands WeiDU lower-cased paths. WeiDU finds the folder whatever its case and
    copies into `EET`; the shell EET then starts it with does not, and the
    core fails ("weidu_external/data/eet/weidu: No such file or directory",
    measured with WeiDU 251 and 252). EET_end uses the capitals, so one name
    is not enough: the second is a link to the first.
    """
    macros = _in_folder(mods_dir, "EET/lib/macros.tph")
    if sys.platform == "win32" or not macros or not os.path.isfile(macros):
        return None
    with open(macros, encoding="utf-8", errors="replace") as fh:
        if _EET_WEIDU_COPY not in fh.read().lower():
            return None
    data = os.path.join(game, "weidu_external", "data")
    names = [os.path.join(data, name) for name in ("EET", "eet")]
    try:
        os.makedirs(data, exist_ok=True)
        if not any(os.path.isdir(path) for path in names):
            os.mkdir(names[0])
        missing = [path for path in names if not os.path.isdir(path)]
        if not missing:
            if os.path.samefile(*names):   # linked, or one name for both
                return None
            # two folders - one made by hand after EET's message: an empty one
            # gives way; two with files are not this program's to merge
            empty = [path for path in names if not os.listdir(path)]
            if not empty:
                raise OSError("both are there, each with its own files: keep one")
            os.rmdir(empty[-1])
            missing = empty[-1:]
        there = next(path for path in names if path not in missing)
        os.symlink(os.path.basename(there), missing[0], target_is_directory=True)
    except OSError as exc:
        raise ConfigError(f"EET cannot be installed into {game}: its data folder needs "
                          f"both its names, EET and eet, in {data}, and the second "
                          f"could not be made ({exc})") from exc
    return missing[0]


def _shown(path: str) -> str:
    """`%USERPROFILE%\\x` as the player knows it, for the message only."""
    return re.sub(r"%(\w+)%", lambda m: os.environ.get(m[1], m[0]), path)


def known_issues(games: dict[str, str], mods_dir: str,
                 documents: Callable[[], str | None] | None = None,
                 plan_dir: str | None = None) -> list[str]:
    """
    Known upstream faults this install will meet, in words; [] when none.
    Not refusals: the player decides, knowing (GUI-AUDIT M8 item 65).

    EET's core and a Documents folder whose registry value has a space
    (OneDrive's "OneDrive - Company\\Documents", "D:\\My Documents"): its
    batch file keeps the path up to the first space, and the core goes on
    with it - it creates a settings folder there and writes Baldur.lua
    (language, campaign, EET's state) into it (EET.tp2 L1091-1157, read at
    c26a11a; WeiDU's MKDIR makes the missing folders). The game finds its
    own Documents folder (engine.lua's engine_name) and never reads that
    one: the settings are lost to it, the saves are not affected (second
    review of #100). Read in the source, not run on Windows. A user name
    with a space is not this: the value is `%USERPROFILE%\\Documents`,
    expanded after the cut. Not said once EET's core is in the EET game (a
    resume past it).
    """
    issues = []
    if "EET" in games and not _eet_core_in(games["EET"]):
        value = ((documents or _documents_value)() or "").strip()
        macros = _in_folder(mods_dir, "EET/lib/macros.tph")
        if value and " " in value and macros and os.path.isfile(macros):
            with open(macros, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            cut = _EET_DOCUMENTS_CUT.search(text)
            if cut and not _fixed_in_block(text, cut):
                first = _shown(value.split(" ", 1)[0])
                wrong = first + "\\Baldur's Gate - Enhanced Edition Trilogy"
                issues.append(
                    f"EET's core will write the game's settings (Baldur.lua: language, "
                    f"campaign...) to '{wrong}' instead of your Documents folder, and the "
                    f"game will not see them - it may start in its default language and "
                    f"settings - or it may fail there. Your Documents folder is registered "
                    f"as '{value}', and EET's installer (EET/lib/macros.tph, "
                    f"GET_USER_DIRECTORY) keeps it only up to the first space. A known EET "
                    f"bug on Windows; your saves are not affected. Until EET fixes it, a "
                    f"Documents folder whose path has no space avoids it.")
    if plan_dir:
        issues += _iex_issues(games, mods_dir, plan_dir)
        issues += _older_in_game(games, mods_dir, plan_dir)
    return issues


def _iex_issues(games: dict[str, str], mods_dir: str, plan_dir: str) -> list[str]:
    """launch.iex_issues, of each game of the plan. The game's own copy of
    IEX is the one that runs, when it has one (_older_in_game)."""
    out = []
    for log, game in phases(plan_dir, games):
        planned, present = ([(verdicts.tp2_name(path), number)
                             for (path, _language, number), _line in resume.components(text)]
                            for text in (_read(log), _game_log(game)))
        own = _in_folder(game, "IEX")
        copy = own or _in_folder(mods_dir, "IEX")
        # as it is made to be: its own names, put there by hand
        kept = os.path.isfile(os.path.join(game, "IEX", "alias", "EEex.tp2"))
        out += launch.iex_issues(
            planned, present,
            [name for name in (launch.IEX_WINDOWS, launch.IEX_LINUX)
             if copy and _in_folder(copy, name)],
            [name for name in (*launch.WINDOWS_GAME, *launch.LINUX_GAME)
             if _in_folder(game, name)],
            where="the game folder" if own else "the mods folder",
            capitals=(sys.platform.startswith("linux") and not kept
                      and _case(game) == "case-sensitive"))
    return out


def tp2_version(folder: str) -> str | None:
    """The VERSION a mod folder's own tp2 declares (FOLDER.tp2 or
    setup-FOLDER.tp2, any case), or None."""
    name = os.path.basename(folder).lower()
    try:
        entries = os.listdir(folder)
    except OSError:
        return None
    for entry in entries:
        if entry.lower() in (f"{name}.tp2", f"setup-{name}.tp2"):
            info = read_mod_tp2(folder, entry)
            return info.version if info else None
    return None


SAID_IN_GAME = 5         # mods named in the warning itself; all of them after it


def said_in_game(game: str, found: Sequence[tuple[str, str, str]]) -> str:
    """
    One warning for the mods of the plan `game` already has its own copy of,
    (name, the game's VERSION, the mods folder's): the first SAID_IN_GAME
    named, the explanation once (the third review of #192: one ~370
    character line each made a 1392 px box for 10). A blank line, then each
    of them - what a front end puts in a question's details.
    """
    def one(name: str, there: str, here: str) -> str:
        odd = ", cannot be compared" if compare_published(here, there) is None else ""
        return f"{name} ({there}, mods folder {here}{odd})"
    named = ", ".join(one(*mod) for mod in found[:SAID_IN_GAME])
    more = (f" and {len(found) - SAID_IN_GAME} more (Show Details...)"
            if len(found) > SAID_IN_GAME else "")
    head = (f"{game} already has its own copy of {len(found)} mod(s) of the plan: {named}"
            f"{more}. mod_installer does not copy a mod over its folder in the game, so "
            f"the game's copy is what would be installed. To install the mods folder's, "
            f"restore the game's clean backup (Restore a backup...) first, or uninstall "
            f"each with WeiDU and then remove its folder from the game.")
    return head + "\n\n" + "\n".join(f"- {one(*mod)}" for mod in found)


def _older_in_game(games: dict[str, str], mods_dir: str, plan_dir: str) -> list[str]:
    """
    The mods of the plan whose folder the game they go into already has, at
    another VERSION than the mods folder's: mod_installer copies no mod over
    its folder in the game (this tool passes no --overwrite, which would
    delete WeiDU's backups in it too), so the game's copy is what WeiDU runs
    (review of #192: reproduced, v1 in the game and v2 in Mods ran v1). Two
    spellings of one release (v1.0, 1.0.0) are not told; two versions that
    cannot be ranked are (second review of #192). One warning per game
    (said_in_game).
    """
    try:
        staged = {name.lower(): name for name in os.listdir(mods_dir)
                  if os.path.isdir(os.path.join(mods_dir, name))}
    except OSError:
        return []
    out = []
    for log, game in phases(plan_dir, games):
        try:
            with open(log, encoding="utf-8", errors="replace") as fh:
                planned = resume.components(fh.read())
            present = {n.lower(): n for n in os.listdir(game)
                       if os.path.isdir(os.path.join(game, n))}
        except OSError:
            continue
        found = []
        for folder in sorted(dict.fromkeys(line[0].split("/", 1)[0]
                                           for line, _text in planned)):
            name, mine = present.get(folder), staged.get(folder)
            if name is None or mine is None:
                continue
            there = tp2_version(os.path.join(game, name))
            here = tp2_version(os.path.join(mods_dir, mine))
            if there and here and compare_published(here, there) != 0:
                found.append((name, there, here))
        if found:
            out.append(said_in_game(game, found))
    return out


_MAX_SOURCE_BYTES = 8 * 1024 * 1024        # as a tp2's: a menu is 1-2 MB
_MAX_SCRIPT_BYTES = 32 * 1024 * 1024       # of all a mod's scripts: the real ones have under 1


def _sources(folder: str, look: str | None) -> list[str]:
    """The texts to count in: the file `look`, or every source in `folder`.
    Only files that are files (a pipe would never end), of the mod's own
    folder wherever a link leads, and of a size a source has."""
    if look is not None:
        path = _in_folder(folder, look)
        paths = [path] if path and os.path.isfile(path) else []
    else:
        paths = [os.path.join(here, name) for here, _dirs, names in os.walk(folder)
                 for name in names if name.lower().endswith(patchbreaks.SOURCES)]
    texts, root = [], os.path.realpath(folder)
    for path in paths:
        with contextlib.suppress(OSError, ValueError):       # ValueError: another drive
            if (os.path.isfile(path) and os.path.getsize(path) <= _MAX_SOURCE_BYTES
                    and os.path.commonpath([root, os.path.realpath(path)]) == root):
                with open(path, encoding="utf-8", errors="replace") as fh:
                    texts.append(fh.read())
    return texts


def _every_script(folder: str) -> tuple[str, ...]:
    """Every Lua file of a mod's folder, or OSError: one passed over could be
    the one that says the mod is good. A link is not followed, so it is one."""
    def stop(error: OSError) -> None:
        raise error
    texts, left = [], _MAX_SCRIPT_BYTES
    for here, dirs, names in os.walk(folder, onerror=stop):
        for name in dirs:
            if os.path.islink(sub := os.path.join(here, name)) or os.path.isjunction(sub):
                raise OSError(f"{name}: a link to another folder")
        for name in names:
            if not name.lower().endswith(".lua"):
                continue
            path = os.path.join(here, name)
            found = os.lstat(path)
            left -= found.st_size
            if not stat.S_ISREG(found.st_mode) or found.st_size > _MAX_SOURCE_BYTES or left < 0:
                raise OSError(f"{name}: a link, no file, or too much to read")
            with open(path, encoding="utf-8", errors="replace") as fh:
                texts.append(fh.read())
    return tuple(texts)


def unfit_copy(game: str, mods_dir: str, tp2: str) -> unfit.Copy | None:
    """
    What unfit.py asks of the copy of `tp2` that WeiDU would run, as in
    patch_breaks (ADR-0093). None when it is no mod of its table, is not here,
    or cannot be read whole: half of it could be the half that proves nothing.
    """
    folder, _slash, name = tp2.replace("\\", "/").rpartition("/")
    key = patchbreaks.tp2_name(tp2)
    if key not in unfit.ROWS or not folder:
        return None
    with contextlib.suppress(OSError):
        copy = (_in_folder(game, folder) if game else None) or _in_folder(mods_dir, folder)
        texts = _sources(copy, name) if copy else []
        if copy and texts:
            loader = _in_folder(copy, "loader")
            return unfit.Copy(
                key, dict(component_texts(texts[0])),
                tuple(os.listdir(loader)) if loader and os.path.isdir(loader) else (),
                () if key == unfit.EEEX else _every_script(copy),
                tp2_version(copy))
    return None


def cannot_start(game: str) -> str:
    """Why the mods of unfit.py run on no patch in this game folder, or ""."""
    try:
        return launch.eeex_never(os.listdir(game)) if game else ""
    except OSError:
        return ""


def patch_breaks(games: dict[str, str], mods_dir: str, plan_dir: str,
                 level: Callable[[str], str | None]) -> patchbreaks.Breaks:
    """
    What the games' patch breaks among the mods of the plan (ADR-0087), each
    said once. `level` gives a game folder's patch ("2.6", "2.7" or None). A
    mod the game already has a folder of is read there: mod_installer copies
    none over it, so that is the copy WeiDU runs (_older_in_game).
    """
    out = patchbreaks.Breaks()
    for log, game in phases(plan_dir, games):
        patch = level(game)
        planned: dict[str, set[int]] = {}
        folders: dict[str, str] = {}
        # what is in the game already counts too: it may hold the remedy
        for text in (_read(log), _game_log(game)):
            for (path, _language, number), _line in resume.components(text):
                key = patchbreaks.tp2_name(path)
                planned.setdefault(key, set()).add(number)
                folders.setdefault(key, path.rsplit("/", 1)[0] if "/" in path else "")
        texts, versions = {}, {}
        rows = {**patchbreaks.USERS, **patchbreaks.PROVIDERS}
        for key, relative in folders.items():
            if patch is None or not relative or key not in (*rows, patchbreaks.EET):
                continue
            with contextlib.suppress(OSError):       # this mod's: the others are still said
                copy = _in_folder(game, relative) or _in_folder(mods_dir, relative)
                if copy is None:
                    continue
                if key in rows:
                    texts[key] = patchbreaks.count(_sources(copy, rows[key].look))
                else:
                    versions[key] = tp2_version(copy)
        own = patchbreaks.Texts()
        with contextlib.suppress(OSError):
            own = patchbreaks.count(_sources(game, "override/util.lua") if patch else [])
        found = patchbreaks.breaks(patch, planned, texts, versions, own)
        out.issues += [said for said in found.issues if said not in out.issues]
        out.notes += [said for said in found.notes if said not in out.notes]
    return out


def resume_state(plan_dir: str, games: dict[str, str]) -> resume.Resume:
    """How far the planned install went in the games: each game's WeiDU.log
    against its planned log (resume.py), and whether the component it
    stopped in was left half-way."""
    state = resume.Resume()
    for log, folder in _phases(plan_dir, games):
        with open(os.path.join(plan_dir, log), encoding="utf-8", errors="replace") as fh:
            planned = fh.read()
        words = verdicts.Words().with_tra(_translations(planned, (folder,)))
        skipped = verdicts.skipped_keys(_read_mixed(os.path.join(folder, DEBUG_FILE)), words)
        phase = resume.progress(planned, _game_log(folder), skipped)
        if phase.problem is None and phase.done < phase.total:
            tp2, _language, number = phase.planned[phase.done]
            record = _left_half_way(folder, tp2, number)
            if record is not None:
                phase.problem = resume.half_way(phase.next or tp2, record)
        state.phases[log] = phase
    return state


def copy_in_game(plan_dir: str, games: dict[str, str], log: str, component: str | None) -> str:
    """The game's own copy of the mod of `component` ("ub/setup-ub.tp2 #0"),
    "" when it has none. mod_installer copies a mod only where the game does
    not have it (16.0.0, measured): while this one is there, it is the one read."""
    folder = dict(_phases(plan_dir, games)).get(log)
    found = _in_folder(folder, component.replace("\\", "/").split("/")[0]) \
        if folder and component else None
    return found if found and os.path.isdir(found) else ""


def texts_begun_in(plan_dir: str, games: dict[str, str]) -> list[str]:
    """The languages the texts went to of what is in `games` of this plan: what
    each game's weidu.conf says and what run.json does, [] when nothing of it is in.
    One, or it cannot go on: a text's number is another text in another language.
    4.5.0 recorded none, and knew English alone. Of the logs: the window asks."""
    ran_in = [os.path.normcase(os.path.realpath(one)) for one in last_games(plan_dir)]
    if not games or not any(os.path.normcase(os.path.realpath(folder)) in ran_in and _game_log(folder)
                            for folder in games.values()):
        return []                       # by hand: a DLC Merger put in before this plan was made
    begun = [folder for log, folder in _phases(plan_dir, games)
             if {key for key, _line in resume.components(_game_log(folder))}
             & {key for key, _line in resume.components(_read(os.path.join(plan_dir, log)))}]
    if not begun:
        return []
    try:
        with open(os.path.join(plan_dir, RUN_FILE), encoding="utf-8") as fh:
            said = [json.load(fh).get("language")]
    except (OSError, ValueError, AttributeError):
        said = []
    found = [str(code) for code in (*map(gametext.kept, begun), *said) if code]
    return list(dict.fromkeys(found)) or [gametext.ENGLISH]


def only_imported(plan_dir: str, games: dict[str, str],
                  mods_dir: str) -> tuple[str, str | None] | None:
    """The folder of a BG:EE that `plan_dir`'s plan has nothing (left) to install in,
    before EET's core reads it, and the language EET is installed in; None when there
    is none, or EET has read it. A step already in, by hand too, changes nothing there."""
    if "BGEE" not in games or "EET" not in games:
        return None
    if any((verdicts.tp2_name(tp2), number) == ("eet.tp2", 0) for (tp2, _language, number), _line
           in resume.components(_game_log(games["EET"]))):
        return None
    phase = resume_state(plan_dir, games).phases.get(PRE_EET_LOG)
    if phase is not None and not phase.finished:
        return None
    return games["BGEE"], _eet_language(plan_dir, mods_dir)


def _eet_language(plan_dir: str, mods_dir: str) -> str | None:
    """That of EET's own texts, by the number the plan gives it."""
    for (tp2, language, number), _line in resume.components(_read(os.path.join(plan_dir, EET_LOG))):
        if (verdicts.tp2_name(tp2), number) == ("eet.tp2", 0):
            folder = _in_folder(mods_dir, tp2.split("/")[0])
            info = read_mod_tp2(folder, "eet.tp2") if folder else None
            if info is None or language >= len(info.language_decls):
                return None
            shown, directory = info.language_decls[language]
            return canonical(directory) or canonical(shown)
    return None


def _write_rest(plan_dir: str, games: dict[str, str],
                state: resume.Resume) -> tuple[str, dict[str, str]]:
    """The logs of what is left, in plan_dir/resume/, and the games to run
    them on. EET: BG:EE not finished - the eet run with BG:EE's rest and the
    whole EET log (its game must have nothing yet); finished - the EET game
    alone with its rest, as a normal install."""
    rest_dir = os.path.join(plan_dir, RESUME_DIR)
    os.makedirs(rest_dir, exist_ok=True)
    for stale in (PRE_EET_LOG, EET_LOG):
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(rest_dir, stale))
    pre, eet = state.phases.get(PRE_EET_LOG), state.phases.get(EET_LOG)
    if "EET" in games and "BGEE" in games and pre is not None and eet is not None:
        if pre.finished:
            write_text(os.path.join(rest_dir, EET_LOG), eet.rest())
            return rest_dir, {"EET": games["EET"]}
        # EET's game is fresh here: Resume.problem refuses it otherwise
        write_text(os.path.join(rest_dir, PRE_EET_LOG), pre.rest())
        write_text(os.path.join(rest_dir, EET_LOG), eet.rest())
        return rest_dir, games
    for log, phase in state.phases.items():
        write_text(os.path.join(rest_dir, log), phase.rest())
    return rest_dir, games


def start(plan_dir: str, games: dict[str, str], mods_dir: str, mod_installer: str,
          weidu: str, ask: Callable[[str, tuple], str | None],
          on_event: Callable[[Event], None] = lambda _event: None,
          language: str | None = None, allow_existing: bool = False,
          resume_install: bool = False,
          expected: dict[Key, list[tuple[str, str]]] | None = None,
          by_key: dict[Key, dict[str, str]] | None = None,
          row_keys: dict[Key, list[str]] | None = None,
          raw_texts: dict[tuple[Key, str], str] | None = None,
          confirmed_closed: bool = False, record: dict | None = None,
          **timing) -> InstallRun:
    """
    An install ready to run, after the checks; ConfigError says what stops
    it. `resume_install`: go on where the games' WeiDU.logs say it stopped
    (resume.py) - only the rest is installed; a game whose log is not the
    plan's beginning is refused. `confirmed_closed`: the player confirmed
    the games are closed (needed where that cannot be seen, ADR-0063).
    `language`: the game's texts', ADR-0100; a resume goes on in its own.
    """
    texts = gametext.choose(games, asked=language, begun=texts_begun_in(plan_dir, games)
                            if resume_install else (), imported=only_imported(plan_dir, games, mods_dir))
    if texts.problem:                            # WeiDU would end with status 0
        raise ConfigError(texts.problem)
    record = dict(record or {}, language=texts.code)
    asked_file = os.path.join(plan_dir, ASKED_FILE)   # beside the plan, not its rest
    results_dir = plan_dir
    # EET's core asks for BG:EE's folder: known from the games as given, also
    # when a resume runs the EET game alone (review of #89)
    bgee_dir = games.get("BGEE") if "EET" in games else None
    whole = list(games.values())                 # a resume may be of EET's game alone
    busy = at_work(whole)            # first: inside a component it looks stopped half-way
    if busy:
        raise ConfigError(f"an installation is still at work on these games: {busy[0]} - wait for "
                          f"it to end. {gamelock.NEVER_ENDS}")
    before = _put_in_before(plan_dir, whole) if resume_install else []
    if resume_install:
        state = resume_state(plan_dir, games)
        if state.state == "mismatch":
            raise ConfigError(f"cannot resume: {state.problem} - restore the backup to "
                              f"start again")
        if state.state == "finished":
            raise ConfigError("nothing to resume: every planned component is installed")
        if state.state == "partial":
            plan_dir, games = _write_rest(plan_dir, games, state)
            allow_existing = True
    problems = preflight(games, mods_dir, mod_installer, weidu, allow_existing,
                         confirmed_closed=confirmed_closed)
    if problems:
        raise ConfigError("; ".join(problems))
    if "EET" in games:
        prepare_eet(games["EET"], mods_dir)
        if bgee_dir:
            tell_eet(games["EET"], bgee_dir)
    argv = command(plan_dir, games, mods_dir, mod_installer, weidu, texts.code)
    logs = [os.path.join(plan_dir, name) for name in (PRE_EET_LOG, EET_LOG)]
    installed = phases(plan_dir, games)
    record = dict(record or {}, resumed=resume_install, folders=whole, before=before, games=[
        {"log": os.path.basename(log), "folder": folder,
         "debug_from": _size(os.path.join(folder, DEBUG_FILE))}
        for log, folder in installed])
    return InstallRun(argv, logs, cwd=mods_dir, ask=ask, on_event=on_event,
                      bgee_dir=bgee_dir, games=games, tools=(mod_installer, weidu),
                      asked_file=asked_file, phases=installed,
                      journal=Journal(results_dir, record),
                      results_file=os.path.join(results_dir, RESULTS_FILE),
                      expected=expected, by_key=by_key, row_keys=row_keys,
                      parser_dir=os.path.join(os.path.dirname(asked_file), PARSER_DIR),
                      raw_texts=raw_texts, mods_dir=mods_dir,
                      **timing)
