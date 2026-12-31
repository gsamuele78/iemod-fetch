"""Per-mod pipeline and concurrent orchestration."""
import calendar
import logging
import contextlib
import os
import re
import shutil
import tempfile
import threading
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from dataclasses import replace as _replace

from . import casing
from .contract import SCHEMA_VERSION
from .archives import Kind, detect_kind
from .errors import (Cancelled, ChecksumMismatch, ExtractionError, InsecureURL,
                     InstallConflict, ModFetchError, NetworkError, NotAnArchive, NotThisMod,
                     TooLarge, UnsafeArchive, Unresolved, VerificationFailed, TRY_LATER)
from .install import State, install_from_archive, verify_mod_dir
from .tp2 import read_mod_tp2
from .manifest import ModSource
from .naming import archive_filename, normalize_key
from .net import DownloadResult, host_of, sha256_file
from .plan import Plan, WorkItem
from .report import Record, RunReport, Status, line_for
from .resolvers import (Candidate, GitHubResolver, LandingPageResolver, Resolution,
                        repo_from_url,
                        for_another_system, unpinnable_branch)
from .urls import gitlab_project, is_forum_post
from .freshness import file_verdict, from_github, release_offer, repo_of
from .gittags import highest, rankable, tag_verdict, valid_tag

# where a copy came from: freshness decides it, for the run and the wizard alike
_from_github = from_github

_LOG = logging.getLogger("iemod_fetch.download")


# A source that gave no file to look into: the next one is tried. Not here: a
# pinned sha256 that differs, a folder already there, a stop.
_NO_FILE = (NetworkError, NotAnArchive, ExtractionError, InsecureURL, TooLarge,
            UnsafeArchive)


_WRONG = "it is not this mod"

# A game with the mod's folder keeps its own copy: mod_installer copies no mod
# over its folder there, and --overwrite would delete WeiDU's backups in it too
# (review of #192: v1 in the game, v2 in Mods - v1 ran).
_IN_THE_GAME = ("A game that already has the mod's folder keeps running its own copy: mod_installer does not copy a mod over its folder in the game. To use the new version there, restore the game's clean backup (Restore a backup...) and install again, or uninstall the mod with WeiDU and then remove its folder from the game")


CHANGED = "the new release changed its components: "
# a version in a title (`Portraits v1.5`) is not the component changing
_VERSION_WORD = re.compile(r"\s*\(?\bv?\d+(?:\.\d+)+[a-z]?\)?|\s*\(?\bv\d+[a-z]?\)?",
                           re.IGNORECASE)


def _title(text: str) -> str:
    """A component's title as compared: no version in it, no accents, no case."""
    plain = unicodedata.normalize("NFKD", _VERSION_WORD.sub("", text or ""))
    return " ".join("".join(c for c in plain if not unicodedata.combining(c)).lower().split())


def changed_components_of(detail: str | None) -> str:
    """What a take's detail says it changed of the components, or ''."""
    head, _, rest = (detail or "").partition(CHANGED)
    return rest.split(" - check what your selection installs", 1)[0] if _ else ""


def _spelled(url: str | None) -> str | None:
    """repo_of, spelled as the URL spells it (repo_of lowercases)."""
    came = repo_of(url)
    if not came:
        return None
    at = (url or "").lower().find(came)
    return (url or "")[at:at + len(came)] if at >= 0 else came


def _gitlab_repo(url: str | None) -> str | None:
    """`namespace/project` of a gitlab.com URL, or None."""
    parts = urllib.parse.urlsplit(url or "")
    path = [p for p in parts.path.split("/") if p]
    if (parts.hostname or "").lower() != "gitlab.com" or len(path) < 2:
        return None
    if path[:3] == ["api", "v4", "projects"] and len(path) > 3:
        # the API's archive of a commit, as the GitLab sources fetch it
        return urllib.parse.unquote(path[3]) or None
    names = path[:path.index("-")] if "-" in path else path[:2]
    return "/".join(names).removesuffix(".git") if len(names) >= 2 else None


def _came_elsewhere(kept: dict, repo: str) -> bool:
    """Whether a copy came from a repository other than `repo`, the one the
    scan compares the mod with: GitLab's, or another GitHub one."""
    url, origin = kept.get("url") or "", kept.get("origin")
    if host_of(url) == "gitlab.com":
        # only a copy its tags can rank: a direct or supplied one keeps the
        # GitHub release by its tp2's VERSION (third review of #198)
        return rankable(origin, kept.get("version"))
    came = repo_of(url) if from_github(url, origin) else None
    return bool(came) and came != repo.lower()


def _epoch(stamp) -> float | None:
    """installed_at ("2026-12-01T10:00:00Z") as seconds; None when absent or
    malformed - then any answer of the day is used."""
    try:
        return float(calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")))
    except (TypeError, ValueError):
        return None


def _tag_archive(host: str | None, repo: str, tag: str) -> Candidate | None:
    """A tag's source archive, outside GitHub's API: none for a tag name that
    could leave the URL's path (ADR-0083)."""
    if not valid_tag(tag):
        return None
    quoted = urllib.parse.quote(tag, safe="")
    name = repo.rsplit("/", 1)[-1]
    url = (f"https://gitlab.com/{repo}/-/archive/{quoted}/{name}-{quoted}.zip"
           if host == "gitlab.com" else
           f"https://github.com/{repo}/archive/refs/tags/{quoted}.zip")
    return Candidate(url=url, filename=f"{name}-{quoted}.zip", origin="tag-snapshot",
                     version=tag)


title_key = _title           # api compares a chosen component's name the same way


def _changed_components(before: dict, after: dict) -> str:
    """
    What a newer release changed of the components a selection names by
    number: one renamed (0 was "Portraits", is now "Delete all NPCs") would
    install another thing, one gone would fail (review of #192).
    """
    if not before or not after:
        return ""
    lines = [f'component {n} was "{before[n]}", is now "{after[n]}"'
             for n in sorted(before) if n in after and _title(after[n]) != _title(before[n])]
    lines += [f'component {n} ("{before[n]}") is gone' for n in sorted(before)
              if n not in after]
    if not lines:
        return ""
    shown = ", ".join(lines[:5]) + (f" and {len(lines) - 5} more" if len(lines) > 5 else "")
    return f"{CHANGED}{shown} - check what your selection installs"


@dataclass(frozen=True)
class _Left:
    """A link given up during a mod's download, and why."""
    url: str
    why: str
    unread: bool = False        # it gave no file to look into
    hop: bool = False           # it led to GitHub, whose release was taken


def _reasons(left: list[_Left]) -> str:
    """`; <link>: <why>` for each - but not when all of them only held another
    mod, which the sentence before says already."""
    every = any(link.unread for link in left)
    return "".join(f"; {link.url}: {link.why}" for link in left
                   if every or link.why != _WRONG)


def _pinned(source) -> str:
    """What pins a source to one file, if anything: a sha256, a tag, an asset."""
    return ", ".join(f"{name} {value}" for name, value in (
        ("sha256", source.sha256), ("release_tag", source.release_tag),
        ("asset", source.asset)) if value)


def _unpinned(source, repo):
    """The same source, as a GitHub repository's latest release."""
    return _replace(source, url=None, github=repo, release_tag=None, asset=None,
                    sha256=None)


@dataclass
class Options:
    target_dir: str
    workers: int = 4
    dry_run: bool = False
    force: bool = False
    allow_exe: bool = False
    accept_offsite: bool = False
    refresh: bool = False          # re-download even if verified on disk
    discovery_attempts: int = 1    # trusted-owner candidates to actually try
    # folders (lowercased) whose newer GitHub release replaces the copy on
    # disk; "all" takes every one a run offered (ADR-0039 amendment)
    take_newer: frozenset = frozenset()
    # folders (lowercased) the player supplied a saved file for, from a page
    # this tool cannot download from (GUI-AUDIT item 68, ADR-0052)
    supplied: dict = field(default_factory=dict)


_LEFT_AFTER = 24 * 3600          # seconds: longer than any run


def _drop_old_shared(staging: str) -> None:
    """The shared archives of a run that was killed (nothing else removes
    them). A recent one may be another run's, at work now."""
    try:
        entries = list(os.scandir(staging))
    except OSError:
        return
    for entry in entries:
        with contextlib.suppress(OSError):
            if (entry.name.startswith("shared-") and entry.is_dir()
                    and time.time() - entry.stat().st_mtime > _LEFT_AFTER):
                shutil.rmtree(entry.path, ignore_errors=True)


class Runner:
    """
    Fetch every mod of a plan, several at a time.

    `on_event`, when given, receives a dict for each thing that happens -
    run_started, mod_started, download_progress, mod_finished, run_finished -
    each with `schema_version` and `event` (ADR-0030). It is called from worker
    threads, one call at a time. `cancel` is a threading.Event: once set, no
    new mod starts, a download or an unpacking stops within a second, and the
    report says `cancelled`. Ctrl-C sets it too.
    """

    def __init__(self, client, options: Options, stream=None, org_index=None,
                 catalogue=None, on_event=None, cancel=None, releases=None,
                 release_cache=None, components_of=None, tagscan=None):
        self.client = client
        self.options = options
        # mod key -> (owner/repo, the latest release krion64's weekly scan saw)
        self.releases = releases or {}
        # owner/repo (lowercased) -> release: the whole scan, for the
        # repository a copy from GitHub came from (ADR-0079)
        self.release_cache = release_cache or {}
        # (mod folder, tp2 file) -> {component number: name}: what a take
        # changed is said (review of #192); api passes its reader
        self.components_of = components_of
        # a repository's tags, for a copy the release scan cannot judge (ADR-0083)
        self.tagscan = tagscan
        # what the copies were compared with, so that no offer is not read as
        # "up to date" (review of #192): compared, offered, not compared
        self.release_stats = {"compared": 0, "offered": 0, "not_compared": 0, "by_tags": 0}
        self.org_index = org_index
        self.catalogue = catalogue
        self.github = GitHubResolver(client, allow_exe=options.allow_exe)
        self.landing = LandingPageResolver(client, accept_offsite=options.accept_offsite,
                                           allow_exe=options.allow_exe)
        self.state = State.load(options.target_dir)
        self._lock = threading.Lock()
        # one archive for the mods that share it (ADR-0084)
        self._sharing: set[str] = set()
        self._shared_dir = ""
        self._groups: dict[str, str] = {}             # folder -> the source it shares
        self._waiting: dict[str, int] = {}            # source -> mods still to come
        self._users: dict[str, set[str]] = {}         # address -> sources using it
        self._kept: dict[str, tuple[str, DownloadResult]] = {}
        self._url_locks: dict[str, threading.Lock] = {}
        self._stream = stream
        self._on_event = on_event
        self.cancel = cancel if cancel is not None else threading.Event()
        # a wait between the client's retries ends when the run is cancelled
        if getattr(client, "cancel", False) is None:
            client.cancel = self.cancel

    def _emit(self, event: str, **fields) -> None:
        if self._on_event is None:
            return
        with self._lock:
            self._on_event({"schema_version": SCHEMA_VERSION, "event": event, **fields})

    @property
    def has_fallbacks(self) -> bool:
        """True when something other than the manifest can resolve a mod."""
        return bool(self.catalogue) or self.org_index is not None

    # -------------------------------------------------------------- one mod
    def _entry(self, folder, source):
        """The catalogue entry for this mod: by folder, manifest key, or repo."""
        if not self.catalogue:
            return None
        return self.catalogue.find(folder=folder,
                                   key=source.key if source else None,
                                   repo=source.github if source else None)

    def _advisories(self, folder, source, game):
        """Health notes the catalogue raises about this mod, if any."""
        entry = self._entry(folder, source)
        if not entry:
            return []
        return entry.advisories() + entry.game_advisories(game)

    def _local_file(self, path: str, expected_sha256: str | None) -> DownloadResult:
        """A file the player saved, held to what a download is held to: a
        regular file, under the byte ceiling, an archive by its first bytes,
        and the pinned sha256 when the manifest has one (ADR-0052)."""
        if not os.path.isfile(path):
            raise VerificationFailed(f"{path} is not a file")
        size = os.path.getsize(path)
        ceiling = getattr(self.client, "max_bytes", None)
        if ceiling and size > ceiling:
            raise TooLarge(f"{path}: {size:,} bytes, over the {ceiling:,} byte ceiling")
        with open(path, "rb") as fh:
            head = fh.read(512)
        kind = detect_kind(head)
        if kind is Kind.UNKNOWN:
            raise NotAnArchive(path, head[:160])
        actual = sha256_file(path)
        if expected_sha256 and actual.lower() != expected_sha256.lower():
            # never taken in its place: the pin stays what it was
            raise ChecksumMismatch(f"this file is not the one pinned for this mod ({path})",
                                   expected_sha256, actual)
        return DownloadResult(path, actual, size, kind, path)

    def _attempt(self, source, folder, candidate, expect_tp2,  # noqa: ARG002
                 force=False, local=None):
        """Download one candidate - or take the file the player supplied,
        `local` - and install it. Exceptions propagate."""
        if local is not None:
            result = self._local_file(local, candidate.sha256)
            self._emit("mod_extracting", folder=folder)
            # read where it is: the player's file is never moved or changed
            outcome = install_from_archive(local, self.options.target_dir, folder,
                                           force=force, allow_exe=self.options.allow_exe,
                                           expect_tp2=expect_tp2, cancel=self.cancel)
            return result, outcome
        staging = os.path.join(self.options.target_dir, ".staging")
        os.makedirs(staging, exist_ok=True)
        workdir = tempfile.mkdtemp(prefix=f"iemod-{folder}-", dir=staging)
        try:
            archive = os.path.join(workdir,
                                   archive_filename(candidate.filename, f"{folder}.bin"))
            extra: dict = {}
            if self._on_event is not None:
                extra["progress"] = lambda done, total: self._emit(
                    "download_progress", folder=folder, bytes=done, total=total)
            extra["cancel"] = self.cancel
            if folder in self._sharing:
                archive, result = self._shared(folder, candidate, archive, extra)
            else:
                result = self.client.download(candidate.url, archive,
                                              expected_sha256=candidate.sha256, **extra)
            self._emit("mod_extracting", folder=folder)
            outcome = install_from_archive(archive, self.options.target_dir, folder,
                                           force=self.options.force or force,
                                           allow_exe=self.options.allow_exe,
                                           expect_tp2=expect_tp2, cancel=self.cancel)
            return result, outcome
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def _shared(self, folder: str, candidate, archive: str, extra: dict):
        """(the file, its download) for an archive several mods come from (EET
        and EET_end): fetched by the first, kept until the run ends."""
        with self._lock:
            once = self._url_locks.setdefault(candidate.url, threading.Lock())
        with once:
            if self.cancel.is_set():          # stopped while waiting for the other
                raise Cancelled("cancelled")
            with self._lock:
                # said before the copy is looked at: nobody removes it now
                self._users.setdefault(candidate.url, set()).add(self._groups[folder])
                kept = self._kept.get(candidate.url)
            if kept and candidate.sha256 in (None, "", kept[1].sha256):
                return kept
            with self._lock:
                if not self._shared_dir:
                    staging = os.path.join(self.options.target_dir, ".staging")
                    os.makedirs(staging, exist_ok=True)
                    # this run's own: another run's end does not take it away
                    self._shared_dir = tempfile.mkdtemp(prefix="shared-", dir=staging)
            keep = os.path.join(tempfile.mkdtemp(dir=self._shared_dir),
                                os.path.basename(archive))
            result = self.client.download(candidate.url, keep,
                                          expected_sha256=candidate.sha256, **extra)
            self._kept[candidate.url] = (keep, result)
            return keep, result

    def _shared_folders(self, items) -> set[str]:
        """The mods whose first source is another's too."""
        by_source: dict[str, list[str]] = {}
        for item in items:
            entry = self._entry(item.folder, item.source)
            source = item.source
            named = ((source.github or source.url) if source else None) or (
                entry and (entry.github or next(iter(entry.http_urls), None)))
            if named:
                # "o/r" and any address of that repository are one source
                by_source.setdefault((repo_from_url(named) or named).lower(),
                                     []).append(item.folder)
        self._users = {}
        self._groups = {folder: key for key, folders in by_source.items() if len(folders) > 1
                        for folder in folders}
        self._waiting = {key: len(by_source[key]) for key in set(self._groups.values())}
        return set(self._groups)

    def _done_with_shared(self, folder: str) -> None:
        """The last mod of a source has had its turn: its archives go now."""
        key = self._groups.get(folder)
        if key is None:
            return
        gone = []
        with self._lock:
            self._waiting[key] -= 1
            if not self._waiting[key]:
                for url, users in self._users.items():
                    users.discard(key)
                    if not users and url in self._kept:     # no other source's
                        gone.append(self._kept.pop(url)[0])
        for path in gone:
            shutil.rmtree(os.path.dirname(path), ignore_errors=True)

    def process(self, item: WorkItem) -> Record:
        if self.cancel.is_set():
            return Record(item.folder, Status.CANCELLED, "the run was stopped before it",
                          error_code=Cancelled.code)
        self._emit("mod_started", folder=item.folder)
        try:
            return self._process(item)
        finally:
            self._done_with_shared(item.folder)

    def _process(self, item: WorkItem) -> Record:
        folder, source = item.folder, item.source
        dest = os.path.join(self.options.target_dir, folder)
        advisories = self._advisories(folder, source, item.game)
        entry = self._entry(folder, source)
        # The tp2 this mod really ships, when it is not the WeiDU folder name:
        # the manifest's explicit override first, then the catalogue's record.
        expect_tp2 = ((source.expect_tp2 if source else None)
                      or (entry.expected_tp2 if entry else None))

        taking = self._taking_newer(folder, expect_tp2, source)
        if taking:
            return self._take_newer(item, taking, expect_tp2, advisories)
        supplied = self.options.supplied.get(folder.lower())
        if supplied:
            return self._supply(item, supplied, expect_tp2, advisories)

        if not self.options.refresh:
            existing: str | None = None
            # the name the log gives, then the name the archive uses; each
            # also lower-cased for mod_installer on Linux (casing.py): the
            # same mod, not one to fetch again beside it
            names = [folder] + ([expect_tp2] if expect_tp2 else [])
            for name in [n for given in names for n in (given, casing.lower(given))]:
                if existing:
                    break
                here = os.path.join(self.options.target_dir, name)
                existing = verify_mod_dir(here, folder, expect_tp2)
                if existing:
                    dest = here
            if existing:
                kept = self._as_on_disk(dest, self.state.get(os.path.basename(dest)) or {})
                newer, note = self._compared(folder, kept, source)
                site = self._on_its_site(kept) if not newer else None
                return Record(folder, Status.SKIPPED,
                              f"already installed and verified ({existing})",
                              source_key=source.key if source else None,
                              tp2_file=existing,
                              advisories=advisories + self._offer(folder, newer, note)
                              + ([site] if site else []),
                              # the wizard's column: the site's word, else the tags'
                              newer=newer, update_note=site or (note if not newer else None))

        if source is None:
            if not self.has_fallbacks:
                return Record(folder, Status.MANUAL,
                              item.detail or "no entry in the manifest for this mod",
                              advisories=advisories, error_code=Unresolved.code)
            source = ModSource(key=folder, name=folder)   # resolved by fallback only

        resolution, discovered = self._resolve(source, folder)
        if not resolution.ok:
            # a server's limit passes: that mod is tried again, not fetched by hand
            status = Status.FAILED if TRY_LATER in resolution.reason else Status.MANUAL
            return Record(folder, status, resolution.reason,
                          source_key=source.key, url=source.url,
                          advisories=advisories, warnings=list(resolution.warnings),
                          error_code=Unresolved.code)

        candidate = resolution.candidate
        if self.options.dry_run:
            return Record(folder, Status.PLANNED,
                          f"would download {candidate.origin} {candidate.filename}",
                          source_key=source.key, url=candidate.url,
                          version=candidate.version, origin=candidate.origin,
                          tag=candidate.version,
                          asset=(candidate.filename if candidate.origin == "release-asset"
                                 else None),
                          discovered_github=discovered, advisories=advisories,
                          warnings=list(resolution.warnings))

        left: list[_Left] = []          # each link given up, in order, and why
        try:
            skip = {candidate.url}      # what was refused, and each source used
            branch_tried = ""           # said when a branch had nothing either
            from_branch: dict[str, str] = {}      # a fallback's URL -> its branch
            while True:
                try:
                    result, outcome = self._attempt(source, folder, candidate, expect_tp2)
                    break
                except VerificationFailed as exc:
                    # The artefact is not this mod: the manifest's, or the
                    # catalogue's first source - a file scraped from a forum
                    # thread lcc-docs lists was a save game, debug logs or
                    # another mod's patch. Each of the catalogue's other sources gets
                    # one turn - a source, not a URL: one that redirects to a
                    # new signed URL each time would otherwise come round
                    # forever - and the same strict check gates every one.
                    if self.cancel.is_set():
                        raise Cancelled("cancelled") from exc
                    left.append(_Left(candidate.url, _WRONG if isinstance(exc, NotThisMod)
                                      else str(exc)))
                    # A release with nothing to install, whose tag's source
                    # does not hold the mod either: the tag may predate the
                    # files (Improved-Asylum, GUI-AUDIT M7 item 60). The same
                    # repository's default branch, once, never for a pin.
                    alternate = None
                    if (isinstance(exc, NotThisMod) and candidate.tag_of
                            and not _pinned(source)):
                        found = self.github.branch_snapshot(candidate.tag_of, source)
                        if found and found[0].url not in skip:
                            alternate, branch = found
                            skip.add(alternate.url)
                            from_branch[alternate.url] = branch
                            branch_tried += (
                                f"; release {candidate.version or '?'} of "
                                f"{candidate.tag_of} publishes no installable package, "
                                f"and neither its tag's source nor the default branch "
                                f"'{branch}' holds this mod")
                            resolution.warnings.append(
                                f"{folder}: release {candidate.version or '?'} of "
                                f"{candidate.tag_of} has no package and its tag's source "
                                f"does not hold the mod; trying the default branch "
                                f"'{branch}', which is whatever is committed today")
                            if unpinnable_branch(alternate):
                                resolution.warnings.append(
                                    f"{folder}: {unpinnable_branch(alternate)}")
                    if alternate is None and not _pinned(source):
                        alternate = self._catalogue_alternate(source, folder, entry, skip)
                    if alternate is None:
                        if sum(not link.hop for link in left) > 1:
                            raise VerificationFailed(
                                f"none of the {len(left)} links tried contained this "
                                f"mod: {', '.join(link.url for link in left)}"
                                f"{_reasons(left)}{branch_tried}") from exc
                        raise
                    candidate = alternate
                except _NO_FILE as exc:
                    # The link answered 404, timed out, gave a page or a broken
                    # archive: the catalogue's next source gets its turn, as
                    # after a file that is another mod's (ADR-0076).
                    led = (self._github_behind(source, folder, exc, skip, resolution)
                           if isinstance(exc, NotAnArchive) else None)
                    if led is not None:
                        left.append(_Left(candidate.url, "it leads to GitHub", hop=True))
                        skip.add(led.url)
                        candidate = led
                        continue
                    left.append(_Left(candidate.url, str(exc), unread=True))
                    if self.cancel.is_set():
                        raise Cancelled("cancelled") from exc
                    alternate = (None if _pinned(source) else
                                 self._catalogue_alternate(source, folder, entry, skip))
                    if alternate is None:
                        raise
                    candidate = alternate
            if any(not link.hop for link in left):
                unread = any(link.unread for link in left)
                used = from_branch.get(candidate.url)
                where = (f"the default branch '{used}'" if used
                         else entry.origin if entry else "another source")
                resolution.warnings.append(
                    f"{folder}: {', '.join(link.url for link in left)} "
                    f"{'could not be used' if unread else 'did not contain this mod'}; "
                    f"installed from {where} instead ({candidate.url}){_reasons(left)}")
        except Cancelled as exc:
            return Record(folder, Status.CANCELLED, "stopped while it was downloaded or unpacked",
                          source_key=source.key, url=candidate.url, error_code=exc.code)
        except InstallConflict as exc:
            return Record(folder, Status.CONFLICT, str(exc), source_key=source.key,
                          url=candidate.url, error_code=exc.code)
        except ModFetchError as exc:
            tried = ("" if len(left) < 2 or isinstance(exc, VerificationFailed) else
                     "; tried before it: " + "; ".join(
                         f"{link.url}: {link.why}" for link in left[:-1]))
            # the first link's page is where the player looks for the file
            said = str(exc)
            if tried and left[-1].url not in said:      # an unpacker's names no link
                said = f"{left[-1].url}: {said}"
            return Record(folder, Status.FAILED, f"{said}{tried}", source_key=source.key,
                          url=left[0].url if left else candidate.url, error_code=exc.code)
        except OSError as exc:
            return Record(folder, Status.FAILED, f"filesystem error: {exc}",
                          source_key=source.key, url=candidate.url,
                          error_code="filesystem")

        # What the mod says about itself beats what any catalogue guessed.
        advisories = self._reconcile_with_tp2(advisories, outcome, item.game)
        if is_forum_post(candidate.url):
            declared = outcome.version or candidate.version or "no version"
            advisories.append(
                f"installed from a forum post ({candidate.url}), which may be older "
                f"than the author's release: the mod declares {declared}")
        newer, note = self._compared(folder, {
            "url": candidate.url, "origin": candidate.origin, "version": candidate.version,
            "mod_version": outcome.version}, source)
        advisories += self._offer(folder, newer, note)   # the name --take-newer reads

        with self._lock:
            self.state.record(outcome.folder, sha256=result.sha256, url=candidate.url,
                              etag=getattr(result, "etag", None),
                              last_modified=getattr(result, "last_modified", None),
                              content_length=result.size,
                              version=candidate.version, tp2_file=outcome.tp2_file,
                              mod_version=outcome.version,
                              declares_games=", ".join(
                                  outcome.tp2_info.normalised_games) or None
                              if outcome.tp2_info else None,
                              source_key=source.key, origin=candidate.origin,
                              asset=(candidate.filename
                                     if candidate.origin == "release-asset" else None))
        # Prefer the version the mod declares over the release tag it shipped in.
        shown = outcome.version or candidate.version
        detail = f"installed {outcome.tp2_file} ({result.size:,} bytes"
        detail += f", {shown})" if shown else ")"
        if outcome.renamed_from:
            detail += (f"; the mod now ships as '{outcome.folder}' (your log says "
                       f"'{outcome.renamed_from}') - installed under the new name")
        if outcome.backup:
            detail += f"; previous copy kept at {os.path.basename(outcome.backup)}"
        if outcome.note:
            detail += f"; {outcome.note}"
        return Record(outcome.folder, Status.OK, detail, source_key=source.key,
                      url=candidate.url, sha256=result.sha256,
                      version=outcome.version or candidate.version,
                      tag=candidate.version,
                      asset=(candidate.filename if candidate.origin == "release-asset"
                             else None),
                      tp2_file=outcome.tp2_file,
                      origin=candidate.origin, bytes=result.size,
                      discovered_github=discovered, advisories=advisories,
                      warnings=list(resolution.warnings), newer=newer,
                      update_note=note if not newer else None)

    def _github_behind(self, source, folder, exc, skip, resolution):
        """
        The release behind a link that answered with a GitHub page, or None.
        baldurs-gate.de's XenForo `/download` answers 301 to the mod's GitHub
        releases page - HTML, not the file. That page names the repository the
        author publishes from, so its release is taken instead: once, and held
        to the same .tp2 check (GUI-AUDIT M7 item 55).
        """
        repo = repo_from_url(exc.final_url or "")
        if (not repo or _pinned(source)
                or ("github", repo.lower()) in {
                    (k, str(v).lower()) for k, v in
                    (s for s in skip if isinstance(s, tuple))}):
            return None
        skip.update({("github", repo), ("github", repo.lower())})
        probe = self.github.resolve(_unpinned(source, repo))
        if probe.candidate is None:
            note = f"; it leads to {repo} on GitHub, whose release could not be had: "
            exc.args = (f"{exc}{note}{probe.reason}",)
            return None
        if probe.candidate.url in skip:           # tried already
            return None
        resolution.warnings.append(
            f"{folder}: {exc.url} leads to {repo} on GitHub; its release is used instead")
        return probe.candidate

    # ------------------------------------------------- a file supplied by hand
    def _supply(self, item, path, expect_tp2, advisories) -> Record:
        """
        Install the file the player saved from a page this tool cannot
        download from - behind Cloudflare, a JavaScript button, a login
        (GUI-AUDIT item 68, ADR-0052). It is held to the manifest's pinned
        sha256 when there is one; with none, to what every download is held
        to: it unpacks to this mod, its .tp2 where WeiDU looks. The file is
        read where it is; no folder is scanned or watched.
        """
        folder, source = item.folder, item.source
        key = source.key if source else None
        page = source.url if source else None
        pin = source.sha256 if source else None
        candidate = Candidate(url=page or "", filename=os.path.basename(path),
                              origin="supplied", sha256=pin)
        try:
            # the player chose this mod's file: a copy on disk is replaced,
            # kept in .backup/ as --force keeps it
            result, outcome = self._attempt(source, folder, candidate, expect_tp2,
                                            force=True, local=path)
        except Cancelled as exc:
            return Record(folder, Status.CANCELLED, "stopped while it was unpacked",
                          source_key=key, url=page, advisories=advisories, error_code=exc.code)
        except ModFetchError as exc:
            return Record(folder, Status.FAILED, f"{os.path.basename(path)}: {exc}",
                          source_key=key, url=page, advisories=advisories,
                          error_code=exc.code)
        except OSError as exc:
            return Record(folder, Status.FAILED, f"filesystem error: {exc}",
                          source_key=key, url=page, advisories=advisories,
                          error_code="filesystem")
        advisories = self._reconcile_with_tp2(advisories, outcome, item.game)
        with self._lock:
            self.state.record(outcome.folder, sha256=result.sha256, url=page,
                              tp2_file=outcome.tp2_file, mod_version=outcome.version,
                              declares_games=", ".join(
                                  outcome.tp2_info.normalised_games) or None
                              if outcome.tp2_info else None,
                              source_key=key, origin="supplied",
                              supplied_file=os.path.basename(path))
        checked = ("its sha256 matches the pinned one" if pin else
                   "no sha256 is pinned for it: checked by its .tp2, its sha256 recorded")
        detail = (f"installed {outcome.tp2_file} ({result.size:,} bytes"
                  f"{', ' + outcome.version if outcome.version else ''}) from the file "
                  f"you chose, {os.path.basename(path)}; {checked}")
        if outcome.backup:
            detail += f"; previous copy kept at {os.path.basename(outcome.backup)}"
        if outcome.note:
            detail += f"; {outcome.note}"
        return Record(outcome.folder, Status.OK, detail, source_key=key, url=page,
                      sha256=result.sha256, version=outcome.version,
                      tp2_file=outcome.tp2_file, origin="supplied", bytes=result.size,
                      advisories=advisories)

    # ------------------------------------------------- a newer GitHub release
    def _compared(self, folder, kept, source, count=True):
        """
        (the GitHub release to offer instead of the copy `kept` describes - its
        "url", "origin", "version" (the tag it came as) and "mod_version" (its
        tp2's VERSION) - or None, a note when it cannot be told). The latest
        release of the repository named like the mod, as krion64's weekly scan
        saw it: for a copy from GitHub, compared by the tag it came from and
        only from that same repository; never for a source pinned to a file
        (ADR-0079, freshness.release_offer).
        """
        pinned = _pinned(source) if source else ""
        known = self._release_of(folder, kept)
        if known and _came_elsewhere(kept, known[0]):
            # a fork's copy, or GitLab's: the mod's release is not its newer
            # version - its own repository's tags are read (review of #198)
            known = None
        if not known:
            try:
                newer, note, read = (None, None, False) if pinned else self._by_tags(kept)
            except Exception:              # a check never fails the mod: logged
                _LOG.exception("the tags of %s were not read", kept.get("url"))
                newer, note, read = None, None, False
            if count and not pinned:
                self._count("offered" if newer else "compared" if read and not note
                            else "not_compared")
                if read:
                    self._count("by_tags")
            return newer, note
        repo, release = known
        newer, note = release_offer(repo, release.tag, release.date, release.url,
                                    copy_url=kept.get("url"), origin=kept.get("origin"),
                                    copy_tag=kept.get("version"),
                                    version=kept.get("mod_version"), pinned=pinned)
        if count and not pinned:
            self._count("offered" if newer else "not_compared" if note else "compared")
        return newer, note

    def _on_its_site(self, kept):
        """For a copy downloaded off GitHub, what its site says of the file
        now, when it is not "the same" (freshness.file_verdict; ADR-0083)."""
        url = kept.get("url")
        if self.tagscan is None or not url or from_github(url, kept.get("origin")) \
                or kept.get("origin") in ("supplied", "tag-snapshot"):
            return None
        if not (kept.get("etag") or kept.get("last_modified") or kept.get("content_length")):
            return None                    # recorded before: said nothing, asked nothing
        try:
            seen = self.tagscan.file(url, since=_epoch(kept.get("installed_at")))
        except Exception:                  # a check never fails the mod: logged
            _LOG.exception("the site check of %s failed", url)
            return None
        verdict, text = file_verdict(kept, seen)
        return text if verdict in ("changed", "might have changed", "no longer answers",
                                   "no answer") else None

    def _by_tags(self, kept):
        """
        (an offer, a note) from the tags of the repository a copy from GitHub
        or GitLab came from, when the release scan has none of it (ADR-0083):
        the highest tag (gittags.highest), what it means for the copy
        (gittags.tag_verdict) - its release asked by its tag only for a tag
        newer than the copy, as a release comes first.
        """
        url, origin = kept.get("url"), kept.get("origin")
        host = "gitlab.com" if host_of(url or "") == "gitlab.com" else "github.com"
        repo = _spelled(url) if host == "github.com" and from_github(url, origin) else (
            _gitlab_repo(url) if host == "gitlab.com" else None)
        if self.tagscan is None or not repo or not rankable(origin, kept.get("version")):
            return None, None, False
        scanned = self.release_cache.get(repo.lower())
        if scanned is not None and getattr(scanned, "archived", False):
            return None, f"{repo} is archived: not compared", False
        tags, status = self.tagscan.tags(host, repo)
        if status == "unreachable":
            return None, f"{repo} does not answer (gone, or private): not compared", False
        if tags is None:
            return None, f"{repo}'s tags were not read (no answer in time): not compared", False
        best, note = highest(tags)
        if best is None:
            return None, f"{repo}: {note}" if note else None, bool(tags)
        if origin in ("tag-snapshot", "source-snapshot") and kept.get("version") \
                and kept["version"] not in tags:
            if host != "gitlab.com":
                # tags kept since before this copy's tag was made: on GitHub
                # an archive by tag is a tag - not ranked, nothing offered
                return None, (f"{repo}: this copy's tag {kept['version']} is not among its "
                              "tags as last read: not compared"), False
            # GitLab's archive address is the same for a branch: not a tag of
            # the repository, it is a branch's snapshot (review of #198)
            origin = "branch-snapshot"
        args = {"origin": origin, "copy_tag": kept.get("version")}
        first = tag_verdict(repo, best, release="unverified", **args)
        if first is None or not first.get("pending"):
            return (first or {}).get("offer"), (first or {}).get("note"), True
        said = tag_verdict(repo, best, release=self.tagscan.release(host, repo, best), **args)
        offer = said["offer"] if said else None
        if offer:
            offer["host"] = host
        return offer, said["note"] if said else None, True

    def _count(self, what):
        with self._lock:
            self.release_stats[what] = self.release_stats.get(what, 0) + 1
            if what == "offered":
                self.release_stats["compared"] += 1


    @staticmethod
    def _as_on_disk(dest, kept):
        """
        The record of the copy at `dest`, if it still is that copy: where the
        record has the tp2's VERSION and the tp2 says another, the player
        unpacked a release over it by hand - judged by what is on disk, as a
        copy from nowhere known (review of #192: v3.0 by hand, recorded v1.0,
        --take-newer all brought back v2.0; the wizard's _fetched_copies
        checks the same).
        """
        recorded, tp2_file = kept.get("mod_version"), kept.get("tp2_file")
        if not recorded or not tp2_file:
            return kept
        info = read_mod_tp2(dest, tp2_file)
        if info is None:
            return {}
        if info.version != recorded:
            return {"mod_version": info.version}
        return kept

    def _components(self, folder, kept):
        """{number: name} of the copy of `folder` in the mods folder, or {}."""
        tp2_file = kept.get("tp2_file")
        if self.components_of is None or not tp2_file:
            return {}
        try:
            return self.components_of(folder, tp2_file) or {}
        except (OSError, ValueError):
            return {}

    def _release_of(self, folder, kept):
        """(repo, release) a copy is compared with: for one from GitHub, the
        repository it came from when the scan has it; else the mod's."""
        if from_github(kept.get("url"), kept.get("origin")):
            came = repo_of(kept.get("url"))
            release = self.release_cache.get(came) if came else None
            if release and not release.archived:
                mine = self.releases.get(normalize_key(folder))
                # as a source spells it where one does; GitHub's API reads
                # names in any case (the scan's keys are lowercased)
                spelled = mine[0] if mine and mine[0].lower() == came else came
                return spelled, release
        return self.releases.get(normalize_key(folder))

    @staticmethod
    def _offer(folder, newer, note=None):
        if not newer:
            return [note] if note else []
        when = f", {newer['date']}" if newer.get("date") else ""
        copy = {"release": "is release", "tag": "is tag"}.get(
            newer.get("installed_from") or "", "declares")
        if newer.get("kind") == "tag":
            # a tag is not a release: said so (ADR-0083)
            how = ("which has a release" if newer.get("path") == "release"
                   else "with no release: its source archive would be installed")
            what = f"{newer['repo']} has a newer tag: {newer['version']}, {how}"
        else:
            what = f"GitHub has a newer release: {newer['version']} ({newer['repo']}{when})"
        return [(f"{what}; this copy {copy} {newer['installed']}. To install it instead: "
                 f"--take-newer {folder}. {_IN_THE_GAME}")]

    def _taking_newer(self, folder, expect_tp2, source=None):
        """
        The (repo, release) to install for `folder` under --take-newer: only
        one offered for the copy on disk, named or by `all`. Asking by name
        never takes an older release, nor the same one again on each run
        (review of #52).
        """
        wanted = self.options.take_newer
        if not wanted or not (folder.lower() in wanted or "all" in wanted):
            return None
        name = folder if self.state.get(folder) else expect_tp2
        kept = (self.state.get(folder) or (self.state.get(expect_tp2) if expect_tp2 else None)
                or {})
        here = os.path.join(self.options.target_dir, name or folder)
        if not os.path.isdir(here):
            here = os.path.join(self.options.target_dir, casing.lower(name or folder))
        kept = self._as_on_disk(here, kept)
        offer = self._compared(folder, kept, source, count=False)[0]
        if not offer:
            return None
        if offer.get("kind") == "tag":
            return offer                # by its release or the tag's archive (ADR-0083)
        repo, release = self._release_of(folder, kept)
        return {"repo": repo, "version": release.tag, "path": "release"}

    def _take_newer(self, item, known, expect_tp2, advisories) -> Record:
        """
        Install the GitHub release asked for, over the copy on disk (kept in
        .backup/, as --force keeps it). Only that release - its tag, not
        whatever GitHub calls latest now (review of #52): if it cannot be had,
        the mod is left as it is - the catalogue's other sources would only
        bring back the copy being replaced.
        """
        folder = item.folder
        repo, tag = known["repo"], known["version"]
        before = self._components(folder, self.state.get(folder) or {})
        source = _replace(item.source or ModSource(key=folder, name=folder),
                          url=None, github=repo, release_tag=tag, asset=None,
                          sha256=None)
        if known.get("path") == "archive" or known.get("host") == "gitlab.com":
            # GitLab's release of a tag is that tag's source: its archive, never
            # the GitHub resolver - group/project there may be someone else's
            # a tag with no release: its source archive, as a release's
            # snapshot is taken - the same checks after (ADR-0083)
            resolution = Resolution(candidate=_tag_archive(known.get("host"), repo, tag))
        else:
            resolution = self.github.resolve(source)
        candidate = resolution.candidate
        if candidate is None:
            return Record(folder, Status.MANUAL,
                          f"--take-newer: {repo} {tag} could not be had "
                          f"({resolution.reason}); the copy on disk is kept",
                          source_key=source.key, advisories=advisories,
                          error_code=Unresolved.code)
        if self.options.dry_run:
            return Record(folder, Status.PLANNED,
                          f"would replace the copy on disk with {repo} {tag}",
                          source_key=source.key, url=candidate.url,
                          version=candidate.version, origin=candidate.origin,
                          advisories=advisories)
        try:
            result, outcome = self._attempt(source, folder, candidate, expect_tp2,
                                            force=True)
        except Cancelled as exc:
            return Record(folder, Status.CANCELLED, "stopped while it was downloaded or unpacked",
                          source_key=source.key, url=candidate.url, error_code=exc.code)
        except ModFetchError as exc:
            return Record(folder, Status.FAILED, f"{exc}; the copy on disk is kept",
                          source_key=source.key, url=candidate.url, error_code=exc.code)
        except OSError as exc:
            return Record(folder, Status.FAILED, f"filesystem error: {exc}",
                          source_key=source.key, url=candidate.url,
                          error_code="filesystem")
        # the new copy's own GAME_IS, as for any other download
        advisories = self._reconcile_with_tp2(advisories, outcome, item.game)
        with self._lock:
            self.state.record(outcome.folder, sha256=result.sha256, url=candidate.url,
                              etag=getattr(result, "etag", None),
                              last_modified=getattr(result, "last_modified", None),
                              content_length=result.size,
                              version=candidate.version, tp2_file=outcome.tp2_file,
                              mod_version=outcome.version,
                              declares_games=", ".join(
                                  outcome.tp2_info.normalised_games) or None
                              if outcome.tp2_info else None,
                              source_key=source.key, origin=candidate.origin,
                              asset=(candidate.filename
                                     if candidate.origin == "release-asset" else None))
        detail = (f"installed {outcome.tp2_file} ({result.size:,} bytes, "
                  f"{outcome.version or candidate.version}) from {repo}, as asked")
        changed = _changed_components(before, self._components(
            outcome.folder, {"tp2_file": outcome.tp2_file}))
        if changed:
            detail += "; " + changed
        if outcome.backup:
            detail += f"; previous copy kept at {os.path.basename(outcome.backup)}"
        if outcome.note:
            detail += f"; {outcome.note}"
        return Record(outcome.folder, Status.OK, detail, source_key=source.key,
                      url=candidate.url, sha256=result.sha256,
                      version=outcome.version or candidate.version,
                      tp2_file=outcome.tp2_file, origin=candidate.origin,
                      tag=candidate.version,
                      asset=(candidate.filename if candidate.origin == "release-asset"
                             else None),
                      bytes=result.size, advisories=advisories,
                      warnings=list(resolution.warnings))

    def _led_to_github(self, source, folder, landing):
        """
        The release of the repository a landing page redirected to (item 55) -
        never for a source pinned to a file: a pin means that file or nothing.
        """
        if _pinned(source):
            landing.reason += (f"; it is pinned to a file ({_pinned(source)}), so "
                               f"{landing.github}'s release is not taken instead")
            return landing
        probe = self.github.resolve(_unpinned(source, landing.github))
        if not probe.ok:
            landing.reason += f"; {probe.reason}"
            return landing
        probe.warnings.append(f"{folder}: {source.url} leads to {landing.github} on "
                              f"GitHub; its release is used")
        return probe

    def _resolve(self, source, folder):
        """
        Catalogue first, trusted owners only as a fallback.

        Returns (resolution, discovered_repo_or_None). A discovered repo is
        still only a candidate: the archive must pass the strict .tp2 check in
        install_from_archive before anything is written.
        """
        if source.github or (source.url or "").startswith("https://github.com/"):
            resolution = self.github.resolve(source)
        elif source.url:
            resolution = self.landing.resolve(source)
            if resolution.github:
                resolution = self._led_to_github(source, folder, resolution)
        else:
            resolution = Resolution(reason="entry has no url and no github repository")

        entry = self.catalogue.lookup(folder, source.key) if self.catalogue else None
        if resolution.ok:
            return resolution, None

        # 1. a curated catalogue knows where this mod actually lives
        empty = not (source.url or source.github)      # no manifest entry for it
        if entry:
            tried: list = []
            probe = self._probe_catalogue(source, folder, entry, tried)
            if probe:
                # a GitLab source that answered 404, 403 or its limit is named
                # when another is taken (ADR-0081)
                skipped = [] if empty or not gitlab_project(source.url or "") else [
                    f"{source.url}: {resolution.reason}"]
                skipped += [line for line in tried if "gitlab" in line.lower()]
                if skipped:
                    probe[0].warnings.append(f"{folder}: passed over " + "; ".join(skipped))
                return probe
            if tried:
                # what the catalogue's sources answered, not only that the
                # (absent) manifest entry had none
                said = f"{entry.origin}: " + "; ".join(tried)
                resolution.reason = said if empty else f"{resolution.reason}; {said}"
        elif empty and self.catalogue:
            resolution.reason = "no manifest entry, and the catalogue does not list this mod"
        if not self.org_index:
            return resolution, None

        candidates = self.org_index.candidates(folder, source.name)
        if not candidates:
            return resolution, None

        for candidate in candidates[:max(0, self.options.discovery_attempts)]:
            repo = candidate.repo.full_name
            probe = self.github.resolve(_replace(source, github=repo, url=None))
            if probe.ok:
                probe.warnings.append(
                    f"{folder}: no catalogue source resolved; using {repo} found in "
                    f"your trusted owners ({candidate.rationale}). It will only be "
                    f"installed if it contains {folder}.tp2 or setup-{folder}.tp2.")
                return probe, repo

        shortlist = ", ".join(f"{c.repo.full_name} ({c.rationale})" for c in candidates)
        resolution.reason += f"; trusted-owner candidates to review: {shortlist}"
        return resolution, None

    @staticmethod
    def _reconcile_with_tp2(advisories, outcome, game):
        """
        Replace guessed compatibility notes with what the .tp2 actually declares.

        A catalogue's `games` list is maintained by hand and lags reality. The
        mod's own GAME_IS is not a guess, so when the two disagree the tp2 wins:
        it either withdraws a false alarm or raises a better-founded one.
        """
        info = outcome.tp2_info
        if not info or not game:
            return advisories
        verdict = info.supports(game)
        if verdict is None:
            return advisories                      # the mod states no requirement

        kept = [note for note in advisories if "-compatible" not in note]
        if verdict is False:
            kept.append(
                f"the mod's own .tp2 declares support for "
                f"{', '.join(info.normalised_games)} - not {game}")
        return kept

    def _catalogue_alternate(self, source, folder, entry, skip: set):
        """The catalogue's best candidate from a source not used yet, whose URL
        was not refused; the source and the URL join `skip`."""
        if not entry:
            return None
        used: list = []
        probe = self._probe_catalogue(source, folder, entry, skip=skip, used=used)
        if not probe:
            return None
        candidate = probe[0].candidate
        skip.update(used)
        skip.add(candidate.url)
        return candidate

    def _probe_catalogue(self, source, folder, entry, tried=None, skip=(), used=None):
        """
        Try the sources a supplementary catalogue lists, best first.

        A URL that is itself the archive beats a repository (no guessing which
        release asset is meant), which beats a landing page (no scraping). A
        forum thread, or a file attached to one, comes after all of them: what
        anyone in the thread posted is often not the mod, or an old copy of it
        (ADR-0039 amendment). All of them still have to pass the .tp2 check
        before anything is installed. Why each one failed is added to `tried`,
        when given. A source in `skip`, or whose candidate is - used already,
        or downloaded and refused - is passed over, so the next one gets its
        turn; the source returned is added to `used`, when given.
        """
        def failed(where, probe):
            if tried is not None and probe.reason:
                tried.append(f"{where}: {probe.reason}")

        def fresh(probe, slot):
            if slot in skip or not probe.ok or probe.candidate.url in skip:
                return False
            if used is not None:
                used.append(slot)
            return True

        def from_url(url, how, kind):
            if (kind, url) in skip:
                return None
            src = _replace(source, url=url, github=None)
            probe = self.landing.resolve(src)
            if probe.github:            # a link that redirected to GitHub (item 55)
                probe = self._led_to_github(src, folder, probe)
            if fresh(probe, (kind, url)):
                probe.warnings.append(f"{folder}: resolved via {entry.origin} {how}-> {url}")
                return probe
            failed(url, probe)
            return None

        direct = entry.direct_urls
        # a repository PAGE is covered by entry.github; a direct file link is not
        pages = [u for u in entry.http_urls if u not in direct and not repo_from_url(u)]

        # another system's file (Mod_WIN.zip) waits for the other links
        elsewhere = [u for u in direct if for_another_system(u)]
        for url in direct:
            if url not in elsewhere and not is_forum_post(url) and (
                    probe := from_url(url, "direct download ", "direct")):
                return probe, None

        if entry.github and ("github", entry.github) not in skip:
            # without the manifest's url: a tag's address there would be read
            # again as the pin, and this repository never tried (review of #198)
            probe = self.github.resolve(_replace(source, github=entry.github, url=None))
            if fresh(probe, ("github", entry.github)):
                probe.warnings.append(
                    f"{folder}: resolved via {entry.origin} -> {entry.github}; it will "
                    f"only be installed if it contains {folder}.tp2 or setup-{folder}.tp2")
                return probe, entry.github
            failed(entry.github, probe)

        for url in pages:
            if not is_forum_post(url) and (probe := from_url(url, "", "page")):
                return probe, None
        for url in elsewhere:
            if not is_forum_post(url) and (
                    probe := from_url(url, "direct download ", "direct")):
                return probe, None
        for url in direct:
            if url not in elsewhere and is_forum_post(url) and (
                    probe := from_url(url, "forum attachment ", "direct")):
                return probe, None
        for url in pages:
            if is_forum_post(url) and (probe := from_url(url, "forum thread ", "page")):
                return probe, None
        for url in elsewhere:
            if is_forum_post(url) and (probe := from_url(url, "forum attachment ", "direct")):
                return probe, None
        return None

    def _collect(self, report: RunReport, item: WorkItem, future) -> None:
        try:
            record = future.result()
        except Exception as exc:                          # never lose a worker crash
            record = Record(item.folder, Status.FAILED,
                            f"internal error: {type(exc).__name__}: {exc}",
                            error_code="internal")
        report.records.append(record)
        _LOG.info("mod %s: %s: %s; %s", record.folder, record.status.value, record.detail,
                  {k: v for k, v in vars(record).items()
                   if v and k not in ("folder", "status", "detail")})
        report.warnings.extend(record.warnings)
        self._emit("mod_finished", folder=record.folder, status=record.status.value,
                   detail=record.detail)
        if self._stream:
            print(line_for(record, self._stream), file=self._stream, flush=True)

    # ------------------------------------------------------------- all mods
    def run(self, plan: Plan) -> RunReport:
        report = RunReport(warnings=list(plan.warnings))
        os.makedirs(os.path.join(self.options.target_dir, ".staging"), exist_ok=True)
        _drop_old_shared(os.path.join(self.options.target_dir, ".staging"))

        targets = list(plan.items)
        if self.has_fallbacks:
            targets += list(plan.unresolved)     # a fallback may still find them
        else:
            for item in plan.unresolved:
                hints = [vars(s) for s in plan.suggestions if s.folder == item.folder]
                report.unresolved.append({
                    "folder": item.folder,
                    "detail": "no entry in mod_downloads.json for this WeiDU mod folder",
                    "suggestions": hints})
        report.suggestions = [vars(s) for s in plan.suggestions]
        self._sharing, self._kept = self._shared_folders(targets), {}

        workers = max(1, min(self.options.workers, len(targets) or 1))
        self._emit("run_started", mods=len(targets))
        staging = os.path.join(self.options.target_dir, ".staging")
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {pool.submit(self.process, item): item for item in targets}
                try:
                    for future in as_completed(futures):
                        self._collect(report, futures[future], future)
                except KeyboardInterrupt:
                    # Stop the downloads and unpackings in flight instead of
                    # waiting for each to finish; what completed is still recorded.
                    self.cancel.set()
                    for future in futures:
                        future.cancel()
                    report.cancelled = True
                    raise
        finally:
            # also when the run is broken off: a shared archive is EET's 205 MB
            if self._shared_dir:
                shutil.rmtree(self._shared_dir, ignore_errors=True)
                self._shared_dir = ""
        report.cancelled = self.cancel.is_set()
        self._emit("run_finished", cancelled=report.cancelled, counts=report.counts())

        try:
            self.state.save()
        except OSError as exc:
            report.warnings.append(f"could not write state file: {exc}")
        if os.path.isdir(staging) and not os.listdir(staging):
            os.rmdir(staging)
        report.records.sort(key=lambda r: (r.status.value, r.folder.lower()))
        return report
