"""
The post-install report and the diagnostic zip (GUI-AUDIT M8 item 53a,
ADR-0073): what a player attaches to a bug report.

Only what is listed here goes in: the plan, the choices and answers, the
run's record and output, and of each game its WeiDU.log and what this run
added to WSETUP.DEBUG. No game or mod file, no environment, no settings file,
no download state or cache. Names and paths are removed (redact.py), then
looked for again: a file in which anything is left stays out, and with anything
left in the report itself nothing is written. Nothing is sent
anywhere: the player chooses what to do with the file.
"""
import contextlib
import getpass
import json
import locale
import os
import platform
import socket
import sys
import tempfile
import time
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from . import __version__, backup, gamelock, install_run, redact, timeline
from . import results as verdicts
from .atomic import replace
from .errors import ConfigError

KIB, MIB = 1024, 1024 * 1024
HEAD = 64 * KIB                    # of a long log: its start and its end
TAIL = 8 * MIB
SMALL = 2 * MIB                    # any other file
TOTAL = 40 * MIB                   # all of them, unpacked
ATTACHABLE = 25 * 1000 * 1000      # GitHub's limit for an attached zip
TAIL_LINES = 16 * KIB               # where the output's last line is looked for
MARGIN = 64 * KIB                  # read past a cut, redacted before it is cut

LABELS = {"BGEE": "GAME_BGEE", "BG2EE": "GAME_BG2EE", "EET": "GAME_BG2EE"}
# a computer or user called like the system it runs keeps its name in the versions
SYSTEM_WORDS = frozenset(("arch", "bazzite", "cachyos", "debian", "fedora", "linux", "mint",
                          "steamdeck", "steamos", "suse", "ubuntu", "windows"))

# from the project, and from the plan folder
PROJECT_FILES = ("selection.json", "selection-notes.json", "decisions.json", "install-order.txt",
                 "install-answers.json")
PLAN_FILES = (install_run.PRE_EET_LOG, install_run.EET_LOG,
              "resume/" + install_run.PRE_EET_LOG, "resume/" + install_run.EET_LOG,
              install_run.RESULTS_FILE, install_run.ASKED_FILE, install_run.RUN_FILE,
              "RESOLUTION.json", "why.txt", timeline.FILE, timeline.PREVIOUS)
OUTPUT_FILES = (install_run.OUTPUT_FILE, install_run.PREVIOUS_OUTPUT_FILE)

CHECK_FIRST = """**Check the zip before you attach it.** Your home folder, user name,
computer name and the folders of this install were replaced by placeholders, and
any other folder by `<ELSEWHERE>`. What this program cannot know may remain: a
person's name in a folder inside those of this install or in a mod's own text,
and very short names (one or two Latin letters) outside paths."""


class LeftOver(ConfigError):
    """Something that names the player was still there: nothing was written."""


class Outside(Exception):
    """A file that is a link to somewhere else, or not a file."""


@dataclass(frozen=True)
class Source:
    name: str                      # in the zip
    path: str
    root: str = ""                 # the folder the file must really be in
    start: int = 0                 # of the file: what this run added begins here
    head: int = 0                  # kept from the start when it is too long
    tail: int = SMALL


def _open(path: str, root: str):
    """`path` for reading, only when it is a file that lies in `root`: a link
    to a key or a password elsewhere is never followed."""
    real = os.path.realpath(path)
    if root:
        inside = os.path.realpath(root)
        if os.path.commonpath([real, inside]) != inside:
            raise Outside("a link to a file elsewhere, not followed")
    if not os.path.isfile(real):
        raise Outside("not a file")
    if os.stat(real).st_nlink > 1:
        raise Outside("a hard link, which may be a file from elsewhere")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    return os.fdopen(os.open(real, flags), "rb")


def _fallback() -> str:
    """The computer's own code page, for a line that is not utf-8."""
    page = locale.getencoding()
    return "cp1252" if page.lower().replace("-", "") in ("utf8", "cp65001") else page


def _trim(text: str, size: int, end: bool) -> str:
    """The first (or last) `size` characters of redacted text, at a line's end
    where there is one."""
    if size <= 0:
        return ""
    if len(text) <= size:
        return text
    if end:
        kept = text[-size:]
        at = kept.find("\n")
        return kept[at + 1:] if 0 <= at < len(kept) - 1 else kept
    kept = text[:size]
    return kept[:kept.rfind("\n") + 1] or kept


def _read(source: Source, clean: Callable[[str], str]) -> tuple[str | None, int]:
    """(the redacted text, how many bytes were cut); None when it is not text.
    A long file is redacted past each cut before it is cut: half a path would
    not be recognised."""
    with _open(source.path, source.root) as fh:
        size = fh.seek(0, os.SEEK_END)
        start = source.start if size >= source.start else 0    # replaced since
        fh.seek(0)
        encoding = redact.encoding_of(fh.read(4000))
        unit = 2 if encoding.startswith("utf-16") else 1
        fh.seek(start)
        if size - start <= source.head + source.tail + MARGIN:
            text = redact.decode(fh.read(), encoding, _fallback())
            if text is None:
                return None, 0
            text = clean(text)
            if size - start <= source.head + source.tail:
                return text, 0
            first, last = text, text
        else:
            head = fh.read(source.head + MARGIN if source.head else 0)
            fh.seek((size - source.tail - MARGIN) // unit * unit)
            tail = fh.read()
            parts = [redact.decode(part, encoding, _fallback()) for part in (head, tail)]
            if parts[0] is None or parts[1] is None:
                return None, 0
            first, last = clean(parts[0]), clean(parts[1])
    first, last = _trim(first, source.head, False), _trim(last, source.tail, True)
    cut = max(1, size - start - len(first.encode("utf-8")) - len(last.encode("utf-8")))
    return f"{first}[... about {cut} bytes left out ...]\n{last}", cut


def _json_plain(text: str) -> str:
    """JSON written again with its letters as they are: \\u00e0 would hide one."""
    try:
        return json.dumps(json.loads(text), indent=1, ensure_ascii=False) + "\n"
    except ValueError:
        return text


def _text(path: str, root: str) -> str:
    """A small file's text, "" when there is none to read."""
    try:
        with _open(path, root) as fh:
            return str(fh.read(TAIL), "utf-8", "replace")
    except (OSError, ValueError, Outside):
        return ""


def _load(path: str, root: str) -> dict:
    try:
        data = json.loads(_text(path, root))
    except ValueError:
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


def identity(folders: dict[str, str] | None = None,
             also: Sequence[tuple[str, str]] = ()) -> redact.Identity:
    """This computer's names, and the folders ({label: path}) to name; `also`:
    (label, path), more than one of a label."""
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
    # beside each game, so its path is the game's; and where the player moved ours
    for label, path in tuple(roots.items()):
        if path and label.startswith("GAME"):
            roots[label.replace("GAME", "BACKUPS")] = path.rstrip("/\\") + backup.BESIDE
    for label in ("CACHE", "STATE", "DATA"):
        path = env(f"XDG_{label}_HOME", "")
        roots[label] = path if os.path.isabs(path) else ""
    if getattr(sys, "frozen", False):
        roots["APP"] = env("APPDIR") or os.path.dirname(sys.executable)
    found: list[tuple[str, str]] = []
    for label, path in [*roots.items(), *also, *(("HOME", h) for h in homes)]:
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


def _sources(project: str, plan: str, games: dict[str, str], run: dict,
             logs: Sequence[str] = ()) -> list[Source]:
    sources = [Source(name, os.path.join(project, name), project) for name in PROJECT_FILES]
    sources += [Source(f"plan/{name}", os.path.join(plan, *name.split("/")), plan)
                for name in PLAN_FILES]
    sources += [Source(name, os.path.join(plan, name), plan, tail=TAIL)
                for name in OUTPUT_FILES]
    since = {os.path.normcase(os.path.abspath(g["folder"])): g.get("debug_from", 0)
             for g in run.get("games", []) if isinstance(g, dict) and g.get("folder")}
    for name, folder in games.items():
        if not folder:
            continue
        start = since.get(os.path.normcase(os.path.abspath(folder)), 0)
        sources += [
            Source(f"games/{name}/WeiDU.log", os.path.join(folder, "WeiDU.log"), folder),
            Source(f"games/{name}/{install_run.DEBUG_FILE}",
                   os.path.join(folder, install_run.DEBUG_FILE), folder, start=start,
                   head=HEAD, tail=TAIL)]
    sources += [Source(f"app/{os.path.basename(path)}", path, os.path.dirname(path), tail=TAIL)
                for path in logs]
    return sources


def _components(plan: str, games: dict[str, str]) -> tuple[list[dict], str]:
    """Each component's outcome, and where it comes from: results.json, else
    the games' WeiDU.logs against the plan (an install run by its scripts)."""
    recorded = _load(os.path.join(plan, install_run.RESULTS_FILE), plan).get("components")
    if recorded:
        return recorded, "the run's results"
    found: list[dict] = []
    with contextlib.suppress(ConfigError, OSError):
        for log, folder in install_run.phases(plan, {k: v for k, v in games.items() if v}):
            planned = verdicts.log_keys(_text(log, plan))
            after = _text(os.path.join(folder, "WeiDU.log"), folder)
            found += [r.as_dict() for r in verdicts.results(planned, "", after, "")]
    return found, "the games' WeiDU.log only"


def _duration(seconds: float) -> str:
    return time.strftime("%H:%M:%S", time.gmtime(seconds)) if seconds < 86400 \
        else f"{seconds / 3600:.1f} h"


def _where(run: dict, plan: str) -> str:
    """The sentence the report opens with: where the install stopped
    (timeline.sentence). For a run whose record just stops, with the output's
    last line and the time it was written."""
    path = os.path.join(plan, install_run.OUTPUT_FILE)
    last, when = "", None
    if run.get("state") == "running":
        with contextlib.suppress(OSError, Outside):
            with _open(path, plan) as fh:
                when = os.fstat(fh.fileno()).st_mtime
                fh.seek(max(0, os.fstat(fh.fileno()).st_size - TAIL_LINES))
                lines = fh.read().decode("utf-8", "replace").splitlines()
            last = next((said for line in reversed(lines) if (said := verdicts.weidu_text(line))), "")
    return timeline.sentence(run, last, when)


def _report(run: dict, components: list[dict], source: str, error: str | None) -> str:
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
        left_out = [item for item in components if item.get("status") == verdicts.SKIPPED]
        if left_out:
            lines += ["", (f"**WeiDU left out {len(left_out)} planned component(s)**; an exit "
                      "code of 0 does not say it:"), ""]
            lines += [f"- {item.get('tp2')} #{item.get('component')} {item.get('name', '')}: "
                      f"{item.get('note') or 'no reason given'}" for item in left_out]
        lines += ["", "| Component | Outcome |", "|---|---|"]
        lines += [f"| {item.get('tp2')} #{item.get('component')} {item.get('name', '')} "
                  f"| {item.get('status')} |" for item in components]
    else:
        lines.append("None recorded.")
    return "\n".join(lines) + "\n"


def _pieces(redactor: redact.Redactor, left: list[str]) -> Callable:
    """What the report says of an install, cleaned one text at a time: where something
    still names the player the rules stand for that text alone, and `left` has them."""
    def said(value, what: str):
        if isinstance(value, dict):
            return {key: said(item, what) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [said(item, what) for item in value]
        if not isinstance(value, str):
            return value
        text = redactor.text(value)
        if not (rules := ", ".join(redactor.residue(text))):
            return text
        left.append(f"report.md, {what}: {rules}")
        return f"left out: ({rules})"
    return said


def _for_versions(who: redact.Identity) -> redact.Identity:
    """Without names that are only the system's: "Fedora Linux" names nobody."""
    def real(names: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(n for n in names if n.split(".")[0].casefold() not in SYSTEM_WORDS)
    return redact.Identity(who.roots, real(who.users), real(who.hosts), who.names)


def _collected(sources, redactor: redact.Redactor) -> tuple[
        list[tuple[str, str]], list[tuple[str, str]], list[tuple[str, int]], list[str]]:
    """The files of the zip, cleaned: (name, text); those left out: (name, why);
    those cut: (name, bytes); and in which something still named the player."""
    entries: list[tuple[str, str]] = []
    excluded: list[tuple[str, str]] = []
    cut: list[tuple[str, int]] = []
    left: list[str] = []
    total = 0
    for source in sources:
        if not os.path.lexists(source.path):
            continue
        clean = redactor.text
        if source.name.endswith(".json"):
            clean = lambda text: redactor.text(_json_plain(text))     # noqa: E731
        try:
            text, dropped = _read(source, clean)
        except Outside as exc:
            excluded.append((source.name, str(exc)))
            continue
        except OSError as exc:
            excluded.append((source.name, f"cannot be read: {exc.strerror}"))
            continue
        if text is None:
            excluded.append((source.name, "not a text file"))
            continue
        # look again; one file that is not clean does not cost the player the report
        if rules := redactor.residue(text):
            left.append(f"{source.name}: {', '.join(rules)}")
            excluded.append((source.name, f"something that names you was still in it ({', '.join(rules)})"))
            continue
        size = len(text.encode("utf-8"))
        if total + size > TOTAL:
            excluded.append((source.name, "over the zip's total size"))
            continue
        total += size
        entries.append((source.name, text))
        if dropped:
            cut.append((source.name, dropped))
    return entries, excluded, cut, left


def write(dest: str, project: str, games: dict[str, str], mods_dir: str | None = None,
          tools: dict[str, str | None] | None = None, error: str | None = None,
          who: redact.Identity | None = None,
          clock: Callable[[], float] = time.time, logs: Sequence[str] = (),
          also: Sequence[tuple[str, str]] = ()) -> dict:
    """
    The diagnostic zip at `dest`: {"path", "bytes", "files": [(name, size)],
    "redactions", "excluded": [(name, why)], "note"}. ConfigError when there
    is no plan or `dest` cannot be written; LeftOver, naming the file and the
    rule, when something that names the player is still in the report itself.
    """
    plan = plan_folder(project)
    run = _load(os.path.join(plan, install_run.RUN_FILE), plan)
    folders = {"PROJECT": project, "MODS": mods_dir or ""}
    for name, folder in games.items():
        folders.setdefault(LABELS.get(name, "GAME"), folder or "")
    programs = run.get("programs")
    # the games it ran in may be others than the project's now
    whole = run.get("folders")
    ran_in = [*(whole if isinstance(whole, list) else ()), *(
        g.get("folder") for g in run.get("games") or () if isinstance(g, dict))]
    who = who or identity(folders, [*also, *(("GAME", str(p)) for p in ran_in if p), *(
        ("PROGRAMS", str(p)) for p in (programs if isinstance(programs, list) else ()))])
    redactor = redact.Redactor(who, _fallback())
    version_redactor = redact.Redactor(_for_versions(who), _fallback())
    recorded = run.get("versions")
    if not isinstance(recorded, dict):
        recorded = {}
    seen = {name: version_redactor.text(str(value)) for name, value in
            {**versions(tools), **{k: v for k, v in recorded.items() if v}}.items()}

    entries, excluded, cut, left = _collected(_sources(project, plan, games, run, logs), redactor)
    components, source_of = _components(plan, games)
    said = _pieces(redactor, left)
    where = said(_where(run, plan), "where it stopped")
    body = redactor.text(_report(run, said(components, "a component"), source_of,
                                 said(error, "the error")))
    # the names in the zip are this program's own words: never redacted
    listed = "\n## Files\n\n" + "".join(
        f"- `{n}` ({len(t.encode('utf-8')):,} bytes)\n" for n, t in entries)
    reasons = redactor.data([why for _name, why in excluded])
    if excluded:
        listed += "\n## Left out\n\n" + "".join(
            f"- `{n}`: {why}\n" for (n, _), why in zip(excluded, reasons, strict=True))
    header = (CHECK_FIRST + "\n\n# iemod-fetch diagnostic report\n\n"
              + f"**{where}**\n\n## Versions\n\n"
              + "".join(f"- {name}: {value}\n" for name, value in seen.items()) + "\n")
    manifest = {
        "v": 1, "written": round(clock()), "versions": seen,
        "files": [{"name": n, "bytes": len(t.encode("utf-8"))} for n, t in entries],
        "cut": [{"name": n, "bytes": b} for n, b in cut],
        "excluded": [{"name": n, "why": why}
                     for (n, _), why in zip(excluded, reasons, strict=True)],
        "redactions": dict(sorted(redactor.counts.items())),
    }

    # look again at what holds the rest together: without it there is no report
    ours = [f"report.md: {rule}" for rule in redactor.residue(f"{where}\n{body}")]
    ours += [f"manifest.json: {rule}" for rule in redactor.residue("\n".join(reasons))]
    ours += [f"the versions: {rule}"
             for rule in version_redactor.residue("\n".join(seen.values()))]
    entries = [("report.md", header + body + listed),
               ("manifest.json", json.dumps(manifest, indent=1, ensure_ascii=False) + "\n"),
               *entries]
    if ours:
        raise LeftOver("the diagnostic zip was not written: something that names you is "
                       "still in it (the value is not shown) - " + "; ".join(ours + left)
                       + ". Please report these file and rule names.")

    size = _zip(dest, entries)
    notes = []
    if left:
        notes.append(f"{len(left)} file(s) or text(s) in which something still names you were left out")
    if size > ATTACHABLE:
        notes.append(f"{size:,} bytes: more than GitHub takes as an attachment")
    return {"path": dest, "bytes": size,
            "files": [(n, len(t.encode("utf-8"))) for n, t in entries],
            "redactions": sum(redactor.counts.values()), "excluded": excluded,
            "note": "; ".join(notes) or None}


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
