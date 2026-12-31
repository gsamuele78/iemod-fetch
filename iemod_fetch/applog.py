"""
The application's own log (ADR-0080): what the program did, for a bug report.

Local rotating files in the user's state folder, every line through redact.py
before it is written. Nothing is sent anywhere. Modules log with
`logging.getLogger("iemod_fetch.<what>")`; without `start` nothing is kept.
A log that cannot be written never stops the program.
"""
import contextlib
import faulthandler
import logging
import logging.handlers
import os
import platform
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from . import atomic, childenv, diagnostics, redact

NAME = "iemod-fetch.log"
CRASH = "iemod-fetch-gui-crash.log"     # what a crash of the interpreter or Qt leaves
CRASH_READ = 256 * 1024
MAX_BYTES, BACKUPS = 2 * 1024 * 1024, 3
ROOT = logging.getLogger("iemod_fetch")


def folder() -> str:
    """Where the log is: IEMOD_FETCH_LOG_DIR, else the system's place for a
    program's state (a Flatpak's own data, which lasts)."""
    env = os.environ.get
    if env("IEMOD_FETCH_LOG_DIR"):
        return os.path.abspath(env("IEMOD_FETCH_LOG_DIR", ""))
    if sys.platform == "win32":
        base = env("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
        return os.path.join(base, "iemod-fetch", "logs")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Logs/iemod-fetch")
    base = childenv.xdg_home("XDG_STATE_HOME", "~/.local/state")
    if env("FLATPAK_ID"):
        base = childenv.xdg_home("XDG_DATA_HOME", base)
    return os.path.join(base, "iemod-fetch", "logs")


def files() -> list[str]:
    """The log files there are, the newest first, then a crash's trace not
    yet in them."""
    base, crash = (os.path.join(folder(), name) for name in (NAME, CRASH))
    found = [p for p in (base, *(f"{base}.{n}" for n in range(1, BACKUPS + 1)))
             if os.path.isfile(p)]
    with contextlib.suppress(OSError):
        if os.path.getsize(crash):
            found.append(crash)
    return found


class _Redacted(logging.Formatter):
    """Every record, its traceback too, without what names the player."""

    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s: %(message)s")
        self.renew()

    def renew(self) -> None:
        who = diagnostics.identity()
        for label, given in _folders:
            path = given          # relative with the working folder gone: as given
            with contextlib.suppress(OSError):
                path = os.path.abspath(given)
            # also as given: Windows' abspath adds a drive the text may not hold
            forms = [path, given] if given.startswith(("/", "\\")) else [path]
            for form in forms:
                found = diagnostics.identity({label: form})
                who = replace(who, roots=tuple(dict.fromkeys((*found.roots, *who.roots))))
        self.redactor = redact.Redactor(who)

    def format(self, record: logging.LogRecord) -> str:
        text = self.redactor.text(super().format(record))
        # indented: a line break in a name cannot pass for another record
        return "\n    ".join(text.splitlines())


RETRY_S = 60.0                  # after a rotation another program blocked


class _Quiet(logging.handlers.RotatingFileHandler):
    blocked_until = 0.0

    def shouldRollover(self, record: logging.LogRecord) -> bool:  # noqa: N802
        # each try waits for the file: at every line that froze the window
        return time.monotonic() >= self.blocked_until and bool(super().shouldRollover(record))

    def doRollover(self) -> None:  # noqa: N802 (logging's name)
        """The older files move only once this one could be moved: where
        another program holds it (Windows), it goes on being appended to,
        and nothing is deleted."""
        if self.stream:
            self.stream.close()
            self.stream = None
        aside = self.baseFilename + ".rolling"
        self.blocked_until = time.monotonic() + RETRY_S
        with contextlib.suppress(OSError):
            atomic.replace(self.baseFilename, aside, budget_s=0.5)
            self.blocked_until = 0.0
            for n in range(self.backupCount - 1, 0, -1):
                with contextlib.suppress(OSError):
                    atomic.replace(f"{self.baseFilename}.{n}",
                                   f"{self.baseFilename}.{n + 1}", budget_s=0.5)
            atomic.replace(aside, f"{self.baseFilename}.1", budget_s=0.5)
        self.stream = self._open()

    def handleError(self, record: logging.LogRecord) -> None:
        pass


_handlers: list[_Quiet] = []              # the one that keeps the log, if any
_folders: dict[tuple[str, str], None] = {}   # (label, path), removed from every line


def note_folders(folders: Mapping[str, str | None]) -> None:
    """Folders of this run ({label: path}), written as <label> from here on."""
    new = [(label, path) for label, path in folders.items()
           if path and (label, path) not in _folders]
    if not new:
        return
    _folders.update(dict.fromkeys(new))
    for handler in _handlers:
        if isinstance(handler.formatter, _Redacted):
            handler.formatter.renew()


def noted() -> list[tuple[str, str]]:
    """(label, folder) of each one told to note_folders since the program began."""
    return list(_folders)


def start(program: str, argv: Sequence[str] = ()) -> str:
    """Keep a log from here on; the folder it is in, "" when it cannot be.
    Exceptions nothing caught are logged with their traceback."""
    stop()
    try:
        where = folder()
        os.makedirs(where, exist_ok=True)
        handler = _Quiet(os.path.join(where, NAME), maxBytes=MAX_BYTES,
                         backupCount=BACKUPS, encoding="utf-8", errors="replace")
    except OSError:
        return ""
    handler.setFormatter(_Redacted())
    ROOT.addHandler(handler)
    _handlers.append(handler)
    ROOT.setLevel(logging.DEBUG)
    ROOT.propagate = False
    said = ", ".join(f"{name} {value}" for name, value in diagnostics.versions().items())
    ROOT.info("started %s: %s; %s; arguments %s", program, said, platform.platform(),
              list(argv))
    _hook()
    return where


_crash: list[Any] = []                    # the crash file: faulthandler has only its number


def catch_crashes() -> None:
    """From here on a crash (a segfault in Qt, say), which ends the program
    before it can log anything, leaves every thread's stack in CRASH. Its
    writer cannot remove names: what an earlier run left goes through the log,
    which does, and the file is emptied. Where it cannot be written, standard
    error; never an error of its own."""
    path = os.path.join(folder(), CRASH)
    try:
        if _handlers:
            _tell_crash(path)
        file = open(path, "ab")      # noqa: SIM115 - kept open to the end
    except OSError:
        with contextlib.suppress(Exception):         # no stderr in a windowed build
            faulthandler.enable(all_threads=True)
        return
    faulthandler.enable(file=file, all_threads=True)
    _crash[:] = [file]


def _tell_crash(path: str) -> None:
    try:
        with open(path, "rb") as fh:
            left = fh.read(CRASH_READ).decode("utf-8", "replace").strip()
            when = os.fstat(fh.fileno()).st_mtime
    except FileNotFoundError:
        return
    if left:
        ROOT.critical("an earlier run left the trace of a crash, %s:\n%s",
                      time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when)), left)
        os.truncate(path, 0)


def stop() -> None:
    while _handlers:
        handler = _handlers.pop()
        ROOT.removeHandler(handler)
        handler.close()


def _hook() -> None:
    """Once: what nothing caught is logged, then handled as before."""
    if getattr(sys.excepthook, "iemod_log", False):
        return
    before, threads = sys.excepthook, threading.excepthook

    def uncaught(kind, value, trace) -> None:
        ROOT.critical("unhandled exception", exc_info=(kind, value, trace))
        before(kind, value, trace)

    def in_thread(args) -> None:
        ROOT.critical("unhandled exception in thread %s",
                      getattr(args.thread, "name", "?"),
                      exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
        threads(args)
    uncaught.iemod_log = True  # type: ignore[attr-defined]
    sys.excepthook, threading.excepthook = uncaught, in_thread
