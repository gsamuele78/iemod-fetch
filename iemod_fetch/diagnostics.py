"""
The post-install report and the diagnostic zip (GUI-AUDIT M8 item 53a,
ADR-0073): what a player attaches to a bug report.

Only what is listed here goes in: the plan, the choices and answers, the
run's record and output, and of each game its WeiDU.log and what this run
added to WSETUP.DEBUG. No game or mod file, no environment, no settings file,
no download state or cache. Names and paths are removed (redact.py), then
looked for again: if anything is left, nothing is written. Nothing is sent
anywhere: the player chooses what to do with the file.
"""
import contextlib
import getpass
import json
import os
import platform
import socket
import sys
import tempfile
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass

from . import __version__, gamelock, install_run, redact
from . import results as verdicts
from .atomic import replace
from .errors import ConfigError

KIB, MIB = 1024, 1024 * 1024
HEAD = 64 * KIB                    # of a long log: its start and its end
TAIL = 8 * MIB
SMALL = 2 * MIB                    # any other file
TOTAL = 40 * MIB                   # all of them, unpacked
ATTACHABLE = 25 * 1000 * 1000      # GitHub's limit for an attached zip

# from the project, and from the plan folder
PROJECT_FILES = ("selection.json", "decisions.json", "install-order.txt",
                 "install-answers.json")
PLAN_FILES = (install_run.PRE_EET_LOG, install_run.EET_LOG,
              "resume/" + install_run.PRE_EET_LOG, "resume/" + install_run.EET_LOG,
              install_run.RESULTS_FILE, install_run.ASKED_FILE, install_run.RUN_FILE)
OUTPUT_FILES = (install_run.OUTPUT_FILE, install_run.PREVIOUS_OUTPUT_FILE)

CHECK_FIRST = """**Check the zip before you attach it.** Your home folder, user name,
computer name and the folders of this install were replaced by placeholders.
What this program cannot know may remain: a person's name in another folder's
name or in a mod's own text, and names of one or two letters outside paths."""


class LeftOver(ConfigError):
    """Something that names the player was still there: nothing was written."""


@dataclass(frozen=True)
class Source:
    name: str                      # in the zip
    path: str
    start: int = 0                 # of the file: what this run added begins here
    head: int = 0                  # kept from the start when it is too long
    tail: int = SMALL


def _read(source: Source) -> tuple[str | None, int]:
    """(the text, how many bytes were cut); None when it is not text. Cuts are
    at line ends: half a path could not be recognised."""
    with open(source.path, "rb") as fh:
        size = fh.seek(0, os.SEEK_END)
        start = source.start if size >= source.start else 0    # replaced since
        fh.seek(0)
        encoding = redact.encoding_of(fh.read(4000))
        unit = 2 if encoding.startswith("utf-16") else 1
        fh.seek(start)
        if size - start <= source.head + source.tail:
            return redact.decode(fh.read(), encoding), 0
        head = fh.read(source.head - source.head % unit)
        fh.seek(size - source.tail + (source.tail % unit))
        tail = fh.read()
    first, last = redact.decode(head, encoding), redact.decode(tail, encoding)
    if first is None or last is None:
        return None, 0
    first = first[:first.rfind("\n") + 1]
    last = last[last.find("\n") + 1:] if "\n" in last else ""
    cut = size - start - len(head) - len(tail)
    return f"{first}[... {cut} bytes left out ...]\n{last}", cut


def _json_plain(text: str) -> str:
    """JSON written again with its letters as they are: \\u00e0 would hide one."""
    try:
        return json.dumps(json.loads(text), indent=1, ensure_ascii=False) + "\n"
    except ValueError:
        return text


def _load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def plan_folder(project: str) -> str:
    """The project's install-plan/, or `project` itself when it holds the
    planned logs (--plan-order's folder, installed by its scripts)."""
    inside = os.path.join(project, "install-plan")
    for folder in (inside, project):
        if any(os.path.isfile(os.path.join(folder, name))
               for name in (install_run.PRE_EET_LOG, install_run.EET_LOG)):
            return folder
    raise ConfigError(f"no install plan in {project}: there is nothing to report")


def packaging() -> str:
    """How this program was installed."""
    if os.environ.get("APPIMAGE"):
        return "AppImage"
    if gamelock.sandbox():
        return "Flatpak"
    if getattr(sys, "frozen", False):
        if sys.platform == "win32" and os.path.isfile(
                os.path.join(os.path.dirname(sys.executable), "unins000.exe")):
            return "Windows installer"
        return "bundle (zip)"
    if sys.argv and sys.argv[0].endswith(".pyz"):
        return ".pyz"
    return "Python package or source"


def system_name() -> str:
    """The system, in its own words; in a Flatpak the host's."""
    for path in ("/run/host/os-release", "/etc/os-release"):
        try:
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("PRETTY_NAME="):
                        return (line.split("=", 1)[1].strip().strip('"')
                                + f", {platform.system()} {platform.release()}")
        except OSError:
            continue
    return platform.platform()


def versions(tools: dict[str, str | None] | None = None) -> dict[str, str]:
    """What run.json records and the report says."""
    found = {"iemod-fetch": __version__, "python": platform.python_version(),
             "os": system_name(), "packaging": packaging()}
    found.update({name: version or "unknown" for name, version in (tools or {}).items()})
    return found


def _full_name() -> str:
    if sys.platform == "win32":
        return ""
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0]
    except (ImportError, KeyError):
        return ""


def identity(folders: dict[str, str] | None = None) -> redact.Identity:
    """This computer's names, and the folders ({label: path}) to name."""
    env = os.environ.get
    home = os.path.expanduser("~")
    homes = [home, env("HOME", ""), env("USERPROFILE", "")]
    users = [env("USER", ""), env("LOGNAME", ""), env("USERNAME", ""),
             os.path.basename(home.rstrip("/\\"))]
    with contextlib.suppress(OSError, KeyError, ImportError):
        users.append(getpass.getuser())
    hosts = [socket.gethostname(), platform.node(), env("COMPUTERNAME", ""),
             env("HOSTNAME", "")]
    roots = dict(folders or {})
    if getattr(sys, "frozen", False):
        roots["APP"] = env("APPDIR") or os.path.dirname(sys.executable)
    found: list[tuple[str, str]] = []
    for label, path in [*roots.items(), *(("HOME", h) for h in homes)]:
        if path:
            found += [(os.path.abspath(path) if os.path.exists(path) else path, label)]
            if os.path.exists(path):
                found.append((os.path.realpath(path), label))
    return redact.Identity(
        roots=tuple(dict.fromkeys(found)),
        # "root" names nobody
        users=tuple(u for u in dict.fromkeys(users) if u and u != "root"),
        hosts=tuple(h for h in dict.fromkeys(hosts) if h and h != "localhost"),
        names=tuple(n for n in (_full_name(),) if n and n != "root"))


def _sources(project: str, plan: str, games: dict[str, str], run: dict) -> list[Source]:
    sources = [Source(name, os.path.join(project, name)) for name in PROJECT_FILES]
    sources += [Source(f"plan/{name}", os.path.join(plan, *name.split("/")))
                for name in PLAN_FILES]
    sources += [Source(name, os.path.join(plan, name), head=0, tail=TAIL)
                for name in OUTPUT_FILES]
    since = {os.path.normcase(os.path.abspath(g["folder"])): g.get("debug_from", 0)
             for g in run.get("games", []) if isinstance(g, dict) and g.get("folder")}
    for name, folder in games.items():
        if not folder:
            continue
        start = since.get(os.path.normcase(os.path.abspath(folder)), 0)
        sources += [
            Source(f"games/{name}/WeiDU.log", os.path.join(folder, "WeiDU.log")),
            Source(f"games/{name}/{install_run.DEBUG_FILE}",
                   os.path.join(folder, install_run.DEBUG_FILE), start=start,
                   head=HEAD, tail=TAIL)]
    return sources


def _components(plan: str, games: dict[str, str]) -> tuple[list[dict], str]:
    """Each component's outcome, and where it comes from: results.json, else
    the games' WeiDU.logs against the plan (an install run by its scripts)."""
    recorded = _load(os.path.join(plan, install_run.RESULTS_FILE)).get("components")
    if recorded:
        return recorded, "the run's results"
    found: list[dict] = []
    with contextlib.suppress(ConfigError, OSError):
        for log, folder in install_run.phases(plan, {k: v for k, v in games.items() if v}):
            with open(log, encoding="utf-8", errors="replace") as fh:
                planned = verdicts.log_keys(fh.read())
            with open(os.path.join(folder, "WeiDU.log"), encoding="utf-8",
                      errors="replace") as fh:
                after = fh.read()
            found += [r.as_dict() for r in verdicts.results(planned, "", after, "")]
    return found, "the games' WeiDU.log only"


def _duration(seconds: float) -> str:
    return time.strftime("%H:%M:%S", time.gmtime(seconds)) if seconds < 86400 \
        else f"{seconds / 3600:.1f} h"


def _report(run: dict, components: list[dict], source: str, error: str | None,
            files: list[tuple[str, int]]) -> str:
    """The report's body: everything in it goes through the redactor."""
    lines = ["## The run", ""]
    if not run:
        lines.append("No record of a run: installed by the scripts, or not started. "
                     "Its output and duration are not known.")
    else:
        lines += [f"- state: {run.get('state')}",
                  f"- exit code: {run.get('returncode')}",
                  f"- duration: {_duration(run['seconds']) if 'seconds' in run else 'unknown'}",
                  f"- resumed: {'yes' if run.get('resumed') else 'no'}"]
    if error:
        lines += ["", "## The error", "", "```", error.strip(), "```"]
    lines += ["", f"## Components (from {source})", ""]
    if components:
        tally: dict[str, int] = {}
        for item in components:
            tally[str(item.get("status"))] = tally.get(str(item.get("status")), 0) + 1
        lines.append(", ".join(f"{count} {status}" for status, count in sorted(tally.items())))
        lines += ["", "| Component | Outcome |", "|---|---|"]
        lines += [f"| {item.get('tp2')} #{item.get('number')} {item.get('name', '')} "
                  f"| {item.get('status')} |" for item in components]
    else:
        lines.append("None recorded.")
    lines += ["", "## Files", ""]
    lines += [f"- `{name}` ({size:,} bytes)" for name, size in files]
    return "\n".join(lines) + "\n"


def _without(text: str, trusted: list[str]) -> str:
    """`text` less what this program wrote itself: a computer called "fedora"
    is not named by the system's own name."""
    for value in trusted:
        text = text.replace(value, "")
    return text


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    items = value.values() if isinstance(value, dict) else \
        value if isinstance(value, list) else []
    return [s for item in items for s in _strings(item)]


def write(dest: str, project: str, games: dict[str, str], mods_dir: str | None = None,
          tools: dict[str, str | None] | None = None, error: str | None = None,
          who: redact.Identity | None = None,
          clock: Callable[[], float] = time.time) -> dict:
    """
    The diagnostic zip at `dest`: {"path", "bytes", "files": [(name, size)],
    "redactions", "excluded": [(name, why)], "note"}. ConfigError when there
    is no plan or `dest` cannot be written; LeftOver, naming the file and the
    rule, when something that names the player is still there.
    """
    plan = plan_folder(project)
    run = _load(os.path.join(plan, install_run.RUN_FILE))
    folders = {"PROJECT": project, "MODS": mods_dir or ""}
    folders.update({f"GAME_{name}": folder for name, folder in games.items()})
    redactor = redact.Redactor(who or identity(folders))
    recorded = run.get("versions")
    if not isinstance(recorded, dict):
        recorded = {}
    seen = {**versions(tools), **{k: str(v) for k, v in recorded.items() if v}}

    entries: list[tuple[str, str]] = []
    excluded: list[tuple[str, str]] = []
    cut: list[tuple[str, int]] = []
    total = 0
    for source in _sources(project, plan, games, run):
        if not os.path.isfile(source.path):
            continue
        try:
            text, dropped = _read(source)
        except OSError as exc:
            excluded.append((source.name, f"cannot be read: {exc.strerror}"))
            continue
        if text is None:
            excluded.append((source.name, "not a text file"))
            continue
        if source.name.endswith(".json"):
            text = _json_plain(text)
        text = redactor.text(text)
        size = len(text.encode("utf-8"))
        if total + size > TOTAL:
            excluded.append((source.name, "over the zip's total size"))
            continue
        total += size
        entries.append((source.name, text))
        if dropped:
            cut.append((source.name, dropped))

    components, source_of = _components(plan, games)
    body = redactor.text(_report(run, redactor.data(components), source_of, error,
                                 [(n, len(t.encode("utf-8"))) for n, t in entries]))
    header = ("# iemod-fetch diagnostic report\n\n" + CHECK_FIRST + "\n\n## Versions\n\n"
              + "".join(f"- {name}: {value}\n" for name, value in seen.items()) + "\n")
    manifest = {
        "v": 1, "written": round(clock()), "versions": seen,
        "files": [{"name": n, "bytes": len(t.encode("utf-8"))} for n, t in entries],
        "cut": redactor.data([{"name": n, "bytes": b} for n, b in cut]),
        "excluded": redactor.data([{"name": n, "why": w} for n, w in excluded]),
        "redactions": dict(sorted(redactor.counts.items())),
    }
    entries = [("report.md", header + body),
               ("manifest.json", json.dumps(manifest, indent=1, ensure_ascii=False) + "\n"),
               *entries]
    entries = [(redactor.text(name), text) for name, text in entries]

    # its own words are not the player's; then look again, everywhere
    trusted = sorted(set(seen.values()), key=len, reverse=True)
    left = []
    for name, text in entries:
        if name == "report.md":
            checked = _without(header, trusted) + body
        elif name == "manifest.json":
            checked = _without("\n".join(_strings(
                {k: v for k, v in manifest.items() if k != "redactions"})), trusted)
        elif name == f"plan/{install_run.RUN_FILE}":
            checked = _without(text, trusted)
        else:
            checked = text
        left += [f"{name}: {rule}" for rule in redactor.residue(checked)]
        left += [f"the name of {name}: {rule}" for rule in redactor.residue(name)]
    if left:
        raise LeftOver("the diagnostic zip was not written: something that names you is "
                       "still in it (the value is not shown) - " + "; ".join(left)
                       + ". Please report these file and rule names.")

    size = _zip(dest, entries)
    return {"path": dest, "bytes": size,
            "files": [(n, len(t.encode("utf-8"))) for n, t in entries],
            "redactions": sum(redactor.counts.values()), "excluded": excluded,
            "note": (f"{size:,} bytes: more than GitHub takes as an attachment"
                     if size > ATTACHABLE else None)}


def _zip(dest: str, entries: list[tuple[str, str]]) -> int:
    """Whole or not at all where the folder allows it."""
    folder = os.path.dirname(os.path.abspath(dest))
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder, suffix=".zip", delete=False) as fh:
            temporary = fh.name
            with zipfile.ZipFile(fh, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, text in entries:
                    archive.writestr(name, text.encode("utf-8"))
        replace(temporary, dest)
    except OSError:
        if temporary:
            with contextlib.suppress(OSError):
                os.remove(temporary)
        # a folder that takes no second file (a sandbox's chosen one): in place
        try:
            with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, text in entries:
                    archive.writestr(name, text.encode("utf-8"))
        except OSError as exc:
            raise ConfigError(f"cannot write {dest}: {exc.strerror or exc}") from exc
    return os.path.getsize(dest)
