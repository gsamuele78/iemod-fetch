"""
The public API: what the command line does, as functions (ADR-0029, ADR-0030).

The command line and the GUI are two clients of this module. Neither holds
logic of its own: `cli.py` turns flags into `Settings` and prints; a GUI builds
`Settings` from its screens and reads the `Outcome`. Everything a front end may
rely on is in `__all__`; anything starting with an underscore may change.

    from iemod_fetch import api
    mods = api.list_mods("mod_downloads.json", catalogues=["lcc/db/mods.json"])
    outcome = api.run(api.Settings(selection="selection.json", target="Mods"),
                      on_event=print, cancel=threading.Event())
    outcome.exit_code, outcome.report, outcome.order_plan, outcome.conflict_report

`run` writes nothing to the terminal unless given a `stream`; its progress
reaches `on_event` (the events of schemas/events-v1.schema.json), and setting
`cancel` stops it at the next chunk. Errors are raised as `ModFetchError`
subclasses, each with a stable `code` (errors.py).
"""
import contextlib
import difflib
import functools
import json
import logging
import os
import re
import shutil
import stat
import struct
import sys
import tempfile
import time
import urllib.error
from dataclasses import dataclass, field, fields, replace
from datetime import datetime
from typing import Any
from collections.abc import Collection, Callable, Iterable, Mapping, Sequence

from .atomic import write_text
from .auth import resolve_credential
from . import applog, backup
from .available import (AvailableMod, available_mods, mark_fetched, mods_document,
                        release_for)
from .catalogues import CatalogueSet
# around a program the wizard itself starts (a browser): ADR-0058
from .childenv import spawning as starting_program  # noqa: F401
from .childenv import start_apart  # noqa: F401
from .childenv import xdg_home
from . import casing
from . import datasync
from . import diagnostics
from . import gamelock
from . import lastuse, timeline
from . import unfit
from . import why as reasons
from .conflicts import NEVER_DROPPED, ConflictReport, build_conflict_report, render_conflict_report
from .conflicts import RULES_SHOWN as RULES_SHOWN            # the wizard's
from .conflicts import group_findings as group_findings
from .conflicts import group_key as group_key
from .constraints import ModConstraints, load_constraints, tp2_rules
from .errors import TRY_LATER, ConfigError, HttpStatusError, ModFetchError
from .freshness import Release, from_github, parse_release_cache, release_offer, repo_of
from .versions import compare_published
from . import eetlist, gamedir, gametext
from . import mi_parser
from . import unfit as patch_unfit
from .gamedir import verify_eet
from .install import State, find_tp2_files
from .installer import build_installer
from . import config as _config
from .languages import (LANGUAGES, apply_language_preference, canonical, mod_languages,
                        parse_preferences)
from .languages import language_verdict as _language_verdict
from .manifest import Manifest, load_manifest
from .kinds import KindHint
from .moddb import ModDatabase
from .modmeta import find_metadata
from .naming import is_safe_component, normalize_key, safe_component
from .net import DEFAULT_MAX_BYTES, HttpClient, https_context
from .ordering import (EET_LOG, HEADER, PRE_EET_LOG, OrderIndex, broken_after_move, broken_pairs,
                       bws_sequence, plan_order, render_plan_summary, reverse, tp2_key)
from .ordering import order_fixes as _order_fixes
from .orgindex import OwnerIndex, load_trusted_owners
from .pinning import build_pinned_manifest, write_pinned_manifest
from .plan import build_plan, load_aliases
from .report import RunReport, render_summary
from . import (bio, choices, install_run, launch, limits, notes, patchbreaks, pi, premeta, prompts, readiness,
               readypresets,
               readln, restoring, startover, sortorder, toolchain)
from .decisions import Decisions, IgnoredOrder, decisions_to_json, parse_decisions
from .resolution import (ResolutionResult, apply_decisions, before_eet_core, drop_settled,
                         keep_both_rules, resolve_conflicts, resolve_refusals, settled_by)
from .rules import (DEPENDS, INCOMPATIBLE, ORDER, Context, Install, ModSpec, Rule, RuleSet,
                    check_all, load_suppressions)
from .results import UNPLANNED, known_cause, not_in, shown_errors
from .runner import Options, Runner, changed_components_of, title_key
from .tagscan import TagScan
from .selection import Install as SelectionInstall
from .selection import one_line_label, tp2_problem
from .selection import (Choice, Selection, parse_selection,
                        selection_from_logs, selection_to_json)
from .simulate import Refusal, SimulationResult, simulate_install, steps_of
from .tp2 import own_needs, read_mod_tp2
from .weidu_lex import languages as weidu_languages, legacy_charset
from .etagcache import ETagCache
from .urls import repo_from_url
from .languages import choose_language
from . import tra
from .contract import SCHEMA_VERSION, stable_id
from .weidu import InstalledMod, ParsedLog, parse_weidu_files, parse_weidu_log, split_log_spec
from . import __version__

__all__ = ["Settings", "Outcome", "run", "list_mods", "load_selection", "prepare_https",
           "install_questions",
           "backup_game", "verify_backup", "plan_restore", "restore_backup", "list_backups",
           "start_over_look", "start_over", "project_look", "project_used", "hold_project",
           "WIZARD_STATE_FILE",
           "restore_choices", "plan_restores", "restore_backups", "half_restored", "forget_restore",
           "backups_dir", "backups_note", "sandbox_data", "UNPLANNED", "known_cause", "not_in", "shown_errors",
           "selection_of_logs", "update_data", "data_status", "describe_mods",
           "load_bio_code", "bio_code_of", "check_game_folders", "languages", "language_verdict",
           "load_project", "save_project", "PROJECT_FILE", "mod_choices",
           "start_log", "catch_crashes", "note_folders", "log_folder", "write_beside_log",
           "save_selection", "SELECTION_FILE", "selection_conflicts",
           "NOTES_FILE", "take_out", "put_back", "keep_unfit", "forget_taken_out",
           "load_decisions", "save_decisions", "DECISIONS_FILE",
           "ignore_order", "unignore_order", "selection_digest", "start_install", "games_unseen", "sandbox", "mods_not_lowercase", "lowercase_mods", "install_progress", "NEVER_ENDS", "install_known_issues", "install_patch_breaks", "install_unfinished",
           "default_tools_dir", "find_tools", "tool_download", "download_tool",
           "selection_plan", "write_install_plan", "load_install_answers", "save_install_answers",
           "outdated_answers",
           "write_install_answers", "answer_key", "tp2_key", "writable_answer", "INSTALL_ANSWERS_FILE", "install_games", "game_texts", "INSTALL_PLAN_DIR",
           "save_install_order", "reset_install_order",
           "order_breaks", "order_breaks_after_move", "order_followers", "order_fixes",
           "preview_install_order",
           "INSTALL_ORDER_FILE", "project_settings", "download_selection", "download_mod",
           "can_download_mod", "mod_choice",
           "import_selection", "export_selection", "keep_awaited", "mod_is_staged", "folder_key", "gone_told", "rename_chosen", "ConfigError", "note_gone_told",
           "ready_presets", "import_ready", "note_preset", "noted_preset", "preset_said",
            "install_preset_notes"]


_LOG = logging.getLogger("iemod_fetch.plan")

# The command line's -m default. Unlike a manifest named on purpose, it may be
# absent: then, as for the wizard, the community catalogue is the source.
DEFAULT_MANIFEST = "mod_downloads.json"


@dataclass
class Settings:
    """
    Everything a run can be told. One field per command-line option, with the
    same name and default (`iemod-fetch --help` describes each), so a GUI and
    the command line mean the same thing by the same word.
    """
    # inputs
    manifest: str | None = DEFAULT_MANIFEST       # None: the catalogue only
    weidu_log: list[str] = field(default_factory=list)     # "PATH" or "PATH:GAME"
    selection_logs: list[str] = field(default_factory=list)  # written from a selection
    unsettled: list[str] = field(default_factory=list)       # not planned, and why
    selection: str | None = None
    bio_code: str | None = None         # a file holding a BIO-MODLIST-V1 code
    pi_list: str | None = None          # "PATH:GAME": a Project Infinity list
    aliases: str | None = None
    catalogue: list[str] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    mod_db: str | None = None
    order_catalogue: str | None = None
    eet_sequence: str | None = None     # BWS-NG games/eet.json
    releases: str | None = None         # krion64 data/version_cache.json
    suppress: str | None = None
    sorting_order: str | None = None    # a Project Infinity Sorting Order file
    fetch_metadata: bool = False           # fetch planned mods' own metadata inis
    all_manifest_entries: bool = False
    only: list[str] = field(default_factory=list)
    take_newer: list[str] = field(default_factory=list)
    # outputs
    target: str = "./Mods"
    json_report: str | None = None
    emit_pinned_manifest: str | None = None
    events: str | None = None
    list_mods: str | None = None
    describe_mods: str | None = None
    # a game folder's backup and restore (ADR-0042)
    backup: str | None = None           # GAME_DIR to back up
    backup_to: str | None = None        # where backups go
    verify_backup: str | None = None
    restore_backup: str | None = None
    restore_to: str | None = None       # the game folder (else the one backed up)
    apply: bool = False                    # restore: do it, not only show it
    emit_selection: str | None = None
    emit_bio_code: str | None = None
    plan_order: str | None = None
    resolve_conflicts: bool = False
    decisions: str | None = None        # decisions.json: the player's answers
    simulate: bool = False
    bgee_dir: str | None = None
    bg2ee_dir: str | None = None
    emit_installer: bool = False
    language_preference: Any = None        # "fr_FR,en_US" or a parsed list
    game_language: str | None = None
    conflict_report: str | None = None
    show_advisories: bool = False
    quiet: bool = False
    # behaviour
    include_optional: bool = False
    reassign_phase: bool = False
    check_only: bool = False
    dry_run: bool = False
    force: bool = False
    refresh: bool = False
    workers: int = 4
    allow_manual: bool = False
    accept_suggestions: bool = False
    # security and network
    allow_http: bool = False
    allow_exe: bool = False
    no_discovery: bool = False
    trusted_owners: str | None = None
    trusted_owner: list[str] = field(default_factory=list)
    discovery_attempts: int = 1
    owner_cache: str | None = None
    accept_offsite: bool = False
    max_bytes: int = DEFAULT_MAX_BYTES
    timeout: int = 45
    retries: int = 3
    # GitHub credential
    token_file: str | None = None
    no_gh_cli: bool = False
    no_git_credential: bool = False
    oauth_client_id: str | None = None
    # community data (ADR-0032)
    update_data: bool = False
    no_update_data: bool = False
    data_dir: str | None = None
    data_max_age: int = datasync.DEFAULT_MAX_AGE_HOURS
    no_default_data: bool = False

    @classmethod
    def from_namespace(cls, namespace) -> Settings:
        """From the command line's parsed arguments (or anything with the names)."""
        values = {}
        for f in fields(cls):
            if hasattr(namespace, f.name):
                value = getattr(namespace, f.name)
                if value is None and isinstance(getattr(cls(), f.name), list):
                    value = []
                values[f.name] = value
        return cls(**values)


@dataclass
class Outcome:
    """What a run produced. Any part may be None when the run did not make it."""
    exit_code: int
    report: RunReport | None = None
    order_plan: Any = None                  # ordering.OrderPlan, with --plan-order
    conflict_report: ConflictReport | None = None


class _Silent:
    """A stream that discards: `run` prints nothing unless given a stream."""

    def write(self, text: str) -> int:
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


def run(settings: Settings, stream=None, config=None, on_event=None,
        cancel=None, supplied: Mapping[str, str] | None = None,
        wanted: Sequence[str] = ()) -> Outcome:
    """
    Do what `settings` asks: list mods, convert a selection, check, plan, fetch.

    `stream` receives the human-readable report (the command line passes
    stdout); `on_event` receives progress events; `cancel` (a threading.Event)
    stops the run. `settings` is not modified. `supplied` ({mod folder:
    path}) installs the file the player saved for a mod instead of
    downloading it (GUI-AUDIT item 68, ADR-0052). `wanted` (mod folders) are
    the mods to fetch in place of a log or a selection: nothing is planned or
    checked with them, as no component is chosen (ADR-0097).
    """
    applog.note_folders({"MODS": settings.target, "GAME_BGEE": settings.bgee_dir,
                         "GAME_BG2EE": settings.bg2ee_dir})
    settings = replace(settings, weidu_log=list(settings.weidu_log or []))
    stream = stream if stream is not None else _Silent()
    if not settings.restore_backup and (settings.apply or settings.restore_to):
        raise ConfigError("--apply and --restore-to go with --restore-backup")
    if not settings.backup and settings.backup_to:
        raise ConfigError("--backup-to goes with --backup")
    if settings.backup or settings.verify_backup or settings.restore_backup:
        # the game folder only: no community data, no network
        return Outcome(exit_code=_backup_action(settings, stream, on_event, cancel))
    if settings.update_data:
        results = update_data(settings, force=True, stream=stream, on_event=on_event)
        return Outcome(1 if all(r.status == "failed" for r in results) else 0)
    _use_data(settings, stream, on_event)
    with tempfile.TemporaryDirectory(prefix="iemod-selection-") as workdir:
        imported = _use_selection(settings, workdir, stream)
        _emit_bio_code(settings, imported, stream)
        if wanted and settings.weidu_log:
            raise ConfigError("the mods wanted by name and a log or a selection: give one of them")
        return _run(settings, stream, config, on_event, cancel, supplied, wanted)


def prepare_https() -> None:
    """
    Build the process's TLS context now (ADR-0048): on Windows that reads the
    whole certificate store while holding the GIL, which a window must not
    wait on. The wizard calls this before its window is shown; a run that
    finds it built does not build it again. A failure here (a broken trust
    store, an SSLKEYLOGFILE that cannot be opened) does not stop the wizard
    opening: nothing is kept, and the first HTTPS client builds it again and
    reports the error as that run's.
    """
    with contextlib.suppress(Exception):
        https_context()


def check_https(url: str = "https://github.com/robots.txt") -> tuple[bool, str]:
    """
    One verified https request, as every download makes: whether a verified
    connection was made, and that in words. Any answer proves it, a refusal too
    (a proxy's 403, a 429, a 503 to every attempt): this asks about certificates, not about the page. A
    release's bundles are held to it on each distribution (ADR-0040, amendment):
    starting proves nothing of a program that carries the OpenSSL of the system
    it was built on.
    """
    try:
        HttpClient(retries=2).read_bytes(url, limit=1024 * 1024)
    except HttpStatusError as exc:
        return True, f"https ok (HTTP {exc.status})"
    except (ModFetchError, OSError) as exc:
        # a status worth retrying ends as "giving up", with the answer as its cause
        if isinstance(exc.__cause__, urllib.error.HTTPError):
            return True, f"https ok (HTTP {exc.__cause__.code})"
        return False, str(exc)
    return True, "https ok"


def update_data(settings: Settings | None = None, force: bool = False,
                stream=None, on_event=None) -> list[datasync.SyncResult]:
    """
    Refresh the cached community data (lcc-docs, BWS-NG, krion64, the EET list).

    Without `force`, a source checked within `settings.data_max_age` hours is
    left alone. A source that cannot be refreshed keeps its last good copy and
    is reported `failed`; this never raises for that.
    """
    settings = settings or Settings()
    results = datasync.refresh(_LazyClient(settings), _data_dir(settings),
                               datasync.SOURCES, max_age_hours=settings.data_max_age,
                               force=force)
    for result in results:
        if on_event is not None:
            on_event({"schema_version": SCHEMA_VERSION, "event": "data_source",
                      "name": result.name, "status": result.status,
                      "commit": result.commit, "date": result.date,
                      "changed": result.changed, "detail": result.detail,
                      "changes": result.changes})
    if stream is not None and not settings.quiet:
        for line in datasync.describe(results):
            if line.endswith(", fresh"):
                continue
            if line.startswith("    "):            # the detail of a change
                print(f"                {line.strip()}", file=stream)
            else:
                print(f"  data        : {line}", file=stream)
    return results


def data_status(data_dir: str | None = None) -> dict:
    """What the cache holds: per source, its repository, commit, date and check time."""
    return datasync.load_manifest(data_dir or datasync.default_data_dir())


def _data_dir(settings: Settings) -> str:
    return settings.data_dir or datasync.default_data_dir()


def _use_data(settings: Settings, stream, on_event) -> None:
    """
    Refresh the community data if it is older than `data_max_age`, then use it
    for every source flag the run was not given (ADR-0032). An explicit flag
    always wins; `--no-default-data` turns the defaults off.
    """
    if not (settings.no_update_data or os.environ.get("IEMOD_NO_UPDATE_DATA")):
        update_data(settings, stream=stream, on_event=on_event)
    if settings.no_default_data:
        return
    cached = datasync.data_paths(_data_dir(settings))
    if not settings.catalogue and cached.catalogue:
        settings.catalogue = [cached.catalogue]
    if not settings.rules and cached.rules:
        settings.rules = list(cached.rules)
    if not settings.mod_db and cached.mod_db:
        settings.mod_db = cached.mod_db
    if not settings.order_catalogue and cached.order_catalogue:
        settings.order_catalogue = cached.order_catalogue
    if not settings.eet_sequence and cached.eet_sequence:
        settings.eet_sequence = cached.eet_sequence
    if not settings.releases and cached.releases:
        settings.releases = cached.releases


def _before_eet_core(settings: Settings):
    """What may precede the EET core: BWS-NG's sequence if given, else EET's rule."""
    return before_eet_core(_eet_sequences(settings))


def _eet_sequences(settings, warnings: list[str] | None = None) -> dict | None:
    """
    BWS-NG's games/eet.json (--eet-sequence); None when not given, or not in
    the shape expected (the readers then stand on EET's own rule). A file
    given by hand that cannot be read stops the run; the data cache's own copy
    is only warned about: a broken download must not block every plan (review
    of #71).
    """
    if not settings.eet_sequence:
        return None
    try:
        with open(settings.eet_sequence, encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else None
    except (OSError, ValueError) as exc:
        cached = datasync.data_paths(_data_dir(settings)).eet_sequence
        if cached and os.path.abspath(cached) == os.path.abspath(settings.eet_sequence):
            if warnings is not None:
                warnings.append(f"BWS-NG's cached games/eet.json cannot be read ({exc}): "
                                f"its sequence places nothing; update the data")
            return None
        raise ConfigError(f"cannot read --eet-sequence {settings.eet_sequence}: "
                          f"{exc}") from exc


class _LazyClient:
    """
    The HTTP client, built on first use. Finding a credential runs `gh` and
    git's credential helper; a cache checked within the hour needs neither.
    """

    def __init__(self, settings: Settings):
        self._settings = settings
        self._client: HttpClient | None = None

    def _get(self) -> HttpClient:
        if self._client is None:
            self._client = _http_client(self._settings)
        return self._client

    def get_json(self, url: str):
        return self._get().get_json(url)

    def read_bytes(self, url: str, limit: int | None = None) -> bytes:
        return self._get().read_bytes(url, limit=limit)


def _http_client(settings: Settings) -> HttpClient:
    credential = resolve_credential(token_file=settings.token_file,
                                    use_gh=not settings.no_gh_cli,
                                    use_git_credential=not settings.no_git_credential,
                                    oauth_client_id=settings.oauth_client_id)
    client = HttpClient(token=credential.token, allow_http=settings.allow_http,
                        timeout=settings.timeout, max_bytes=settings.max_bytes,
                        retries=settings.retries)
    client.etags = ETagCache(_etag_dir(settings))
    return client


def _etag_dir(settings: Settings) -> str:
    """Beside the community data, never inside it: a refresh swaps that folder whole."""
    return os.path.normpath(_data_dir(settings)) + "-http"


def list_mods(manifest: str | None = None, catalogues: Sequence[str] = (),
              mod_db: str | None = None, allow_http: bool = False,
              releases: str | None = None,
              weidu_logs: Sequence[str] = ()) -> list[AvailableMod]:
    """
    Every mod the given sources know about, one entry each, sorted by name.

    `releases` is krion64's version_cache.json (its sibling mods/ adds the
    versions krion64 records); with `weidu_logs` ("PATH" or "PATH:GAME") each
    mod also says what is installed and whether a newer version exists (M2d).
    """
    if manifest and (os.path.exists(manifest) or not (catalogues or mod_db)):
        loaded = load_manifest(manifest, allow_http=allow_http)
    else:
        loaded = Manifest()       # a catalogue alone is enough to choose from
    release_cache, versions = _releases(releases)
    return available_mods(loaded, CatalogueSet.load(catalogues),
                          ModDatabase.load(mod_db) if mod_db else None,
                          releases=release_cache, versions=versions,
                          installed=_installed_versions(weidu_logs))


def _github_releases(settings) -> dict:
    """
    Mod key -> (owner/repo, its latest release) from krion64's weekly scan:
    what a copy is compared with (ADR-0039 amendment, ADR-0079), by
    available.release_for - the lookup the wizard and --list-mods use too.
    The repository is read from the release's own URL, so a renamed one
    (InfinityMods/Ascension, now Gibberlings3's) is downloaded from where it
    lives; without one, as a source spells it rather than lowercased.
    """
    if not settings.releases:
        return {}
    cache, _ = _releases(settings.releases)
    out = {}
    for mod in list_mods(settings.manifest, settings.catalogue, settings.mod_db,
                         settings.allow_http, settings.releases):
        hit = release_for(mod.key, mod.repos, cache) if mod.key else None
        if not hit:
            continue
        repo, release = hit
        spelled = {s["github"].lower(): s["github"] for s in mod.sources
                   if isinstance(s.get("github"), str)}
        out[mod.key] = (repo_from_url(release.url or "") or spelled.get(repo, repo), release)
    return out


def _refuse_a_game_folder(target: str) -> None:
    """The mods folder is never a game's own: a take moves a mod's folder
    aside, and in a game's that holds WeiDU's backups of what it changed
    (review of #192). A game folder is told by its chitin.key."""
    try:
        names = os.listdir(target)
    except OSError:
        return
    if any(name.lower() == "chitin.key" for name in names):
        raise ConfigError(f"the mods folder {target} is a game folder (it has chitin.key): "
                          "mods are downloaded into a folder of their own, and installed "
                          "into the game from there - choose another target (-t)")


def _releases_said(settings, stats: dict) -> dict:
    """What the run compared the copies with, in one line (review of #192: no
    offer read as "up to date", with no scan or no release to compare)."""
    out = dict(stats, date=None, scan=bool(settings.releases))
    if not settings.releases:
        out["line"] = ("not looked for: no release scan (krion64's data is not here; "
                       "--update-data fetches it)")
        return out
    data_dir = settings.data_dir or datasync.default_data_dir()
    if settings.releases == datasync.data_paths(data_dir).releases:
        out["date"] = _source_day(data_dir, "krion64")
    scan = (f"krion64's scan of {out['date']}" if out["date"]
            else f"the scan in {settings.releases}")
    by_tags = stats.get("by_tags", 0)
    out["line"] = (f"{scan}: {stats['compared']} compared, {stats['offered']} offered, "
                   f"{stats['not_compared']} not compared (no release of theirs in the "
                   "scan, or versions that cannot be ranked)"
                   + (f"; {by_tags} by its repository's tags, the scan having none of it"
                      if by_tags else ""))
    return out


def _components_of(target: str, folder: str, tp2_file: str) -> dict:
    """{component number: name} of the mod `folder`'s tp2 under `target`, as
    describe_mods reads it - for what a take changed (review of #192)."""
    for name in (folder, casing.lower(folder)):
        text = _text_under(target, f"{name}/{tp2_file}")
        if text is None:
            text = _text_under(target, tp2_file) if name == folder else None
        if text is not None:
            # in one language on both sides: a release that reorders its
            # LANGUAGEs would otherwise read as every title changed
            described = tra.describe(text, lambda p: _text_under(target, p),
                                     ["en_US"], weidu_os=_WEIDU_OS,
                                     path=f"{name}/{tp2_file}")
            # the title, with its subgroup: the name WeiDU prints ends in the
            # version, which every release changes
            return {c["number"]: (f"{c['subgroup']} -> {c['title']}" if c.get("subgroup")
                                  else c["title"] or c["name"])
                    for c in described["components"]}
    return {}


def _release_cache(settings) -> dict:
    """krion64's whole scan, owner/repo (lowercased) -> release: for a copy
    from GitHub, the repository it came from is the one compared (ADR-0079)."""
    return _releases(settings.releases)[0] if settings.releases else {}


def _releases(path: str | None):
    if not path:
        return {}, []
    try:
        with open(path, encoding="utf-8") as fh:
            cache = parse_release_cache(json.load(fh))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"--releases: cannot read {path}: {exc}") from None
    krion = os.path.join(os.path.dirname(os.path.abspath(path)), "mods")
    return cache, ([ModDatabase.load(krion, origin="krion64")]
                   if os.path.isdir(krion) else [])


def _installed_versions(specs: Sequence[str]) -> dict:
    """Mod key -> the version its WeiDU.log records, where it records one."""
    if not specs:
        return {}
    installed = parse_weidu_files([split_log_spec(spec) for spec in specs])
    return {normalize_key(mod.folder): mod.version
            for mod in installed.mods.values() if mod.version}


def load_selection(path: str) -> Selection:
    """Read and validate a selection.json; ConfigError names where and why."""
    with open(path, encoding="utf-8") as fh:
        return parse_selection(fh.read(), source=path)


def selection_of_logs(specs: Sequence[str]) -> Selection:
    """The selection that says what these WeiDU.logs ("PATH" or "PATH:GAME") say."""
    logs = []
    for spec in specs:
        path, game = split_log_spec(spec)
        logs.append((game, parse_weidu_files([(path, game)])))
    return selection_from_logs(logs)


_MAX_TEXT_BYTES = 8 * 1024 * 1024
_WEIDU_OS = "win32" if sys.platform.startswith("win") else (
    "osx" if sys.platform == "darwin" else "unix")


def _text_under(root: str, relative: str) -> str | None:
    """
    A mod's text file by the path its tp2 writes, as WeiDU on Windows finds it:
    case-insensitive, separators either way. Nothing outside `root` is read:
    `..` and symbolic links are refused at every step (an extracted mod never
    holds a link - archives.py refuses them), and the file itself is opened
    without following one.
    A file that cannot be read is None, like a missing one.
    """
    try:
        path = os.path.realpath(root)
        for part in relative.replace("\\", "/").split("/"):
            if part in ("", "."):
                continue
            # A drive ("C:"), a stream ("x:y") or an absolute part would leave root.
            if part == ".." or ":" in part or os.path.isabs(part) or not os.path.isdir(path):
                return None
            direct = os.path.join(path, part)
            if not os.path.lexists(direct):
                matches = [e for e in os.listdir(path) if e.lower() == part.lower()]
                if not matches:
                    return None
                direct = os.path.join(path, matches[0])
            if os.path.islink(direct):
                return None
            path = direct
        real_root = os.path.realpath(root)
        if os.path.commonpath([real_root, os.path.realpath(path)]) != real_root:
            return None
        if not stat.S_ISREG(os.lstat(path).st_mode):    # a FIFO would block the open
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as fh:
            info = os.fstat(fh.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_TEXT_BYTES:
                return None
            data = fh.read(_MAX_TEXT_BYTES + 1)
    except OSError:
        return None
    return _decode_text(data, relative)


def _decode_text(data: bytes, path: str = "") -> str:
    """
    UTF-8 (EE mods), else the code page of the language folder in `path` as
    WeiDU infers it (Russian cp1251, Polish and Czech cp1250, Chinese cp936,
    ...; GUI-AUDIT item 44), else Windows-1252 (pre-EE: 0x92
    is an apostrophe, not a control character), else Latin-1 for the five
    bytes 1252 leaves out.
    """
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    for charset in dict.fromkeys((legacy_charset(path), "cp1252")):
        try:
            return data.decode(charset)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")


# The wizard's project: one folder, one iemod-fetch.ini the CLI reads too
# (ADR-0031: every phase saves a file the command line also understands).
PROJECT_FILE = _config.FILENAME
_GUI_SECTION = "iemod-fetch-gui"
GAMES = ("EET", "BGEE", "BG2EE")


def check_game_folders(game: str, bgee_dir: str | None = None,
                       bg2ee_dir: str | None = None, project: str | None = None) -> dict:
    """
    Whether the folders are what `game` needs, as WeiDU's GAME_IS sees them:
    {"ok", "games": {"bgee", "bg2ee"}, "sod", "patches": {"bgee", "bg2ee"},
    "problems", "warnings", "notes", "begun"}: a problem makes "ok" false, a warning (two
    games at different patch levels) does not. "begun": this BG2:EE has mods, and
    `project`'s own install put them there: no problem then, for the page that
    goes on with it is past this check.
    """
    begun, why = _begun_here(project, bg2ee_dir) if project and bg2ee_dir else (False, "")
    report = gamedir.check_folders(game, bgee_dir, bg2ee_dir, begun, why)
    return {"game": game.upper(), "ok": not report.problems,
            "begun": any(gamedir.GO_ON in note for note in report.notes),
            "games": {"bgee": report.games[0], "bg2ee": report.games[1]},
            "sod": report.sod, "problems": list(report.problems),
            "patches": {"bgee": report.patches[0], "bg2ee": report.patches[1]},
            "warnings": list(report.warnings),
            "notes": list(report.notes)}


def _begun_here(project: str, folder: str) -> tuple[bool, str]:
    """Whether what is installed in `folder` is `project`'s own installation, by
    its records; and where it is not, what to add to the refusal: why, what to do."""
    plan_dir = os.path.join(project, INSTALL_PLAN_DIR)
    if not os.path.isdir(plan_dir):
        return False, ""
    way = (". To install in it, bring it back to a backup of before: the menu Game, "
           "\"Restore a backup...\"")
    ran_in = install_run.last_games(plan_dir)
    if not ran_in:
        return False, (f". Whether this project's own installation did it is not known: its record, "
                       f"{os.path.join(plan_dir, install_run.RUN_FILE)}, is missing or cannot be "
                       f"read{way}")
    if not any(restoring.same_folder(one, folder) for one in ran_in):
        was = install_run.last_second_game(plan_dir)
        # with no EET in its WeiDU.log what is in it is not known, as below
        if was and not os.path.exists(was) and not install_run.not_ours(plan_dir, folder) and (
                gamedir.identify(folder) != "EET" or install_run.has_eet(folder)):
            return False, (f". What is in it is what this project installed in {was}, which is not "
                           f"there now: if this is that folder, put it back there under that name (or "
                           f"connect its disk), choose it here, and you can go on")
        return False, way
    if gamedir.identify(folder) == "EET" and not install_run.has_eet(folder):
        # a WeiDU.log deleted by hand: EET's core would go in a second time
        return False, (f". Its WeiDU.log does not list EET itself, so what is in it is not "
                       f"known{way}")
    others = install_run.not_ours(plan_dir, folder)
    if others:
        return False, (f". This project's own installation was begun in it, but {others[0]}"
                       + (f" and {len(others) - 1} more are" if len(others) > 1 else " is")
                       + f" not of it{way}")
    return True, ""


def languages() -> list[dict]:
    """Every language a preference can name, as {"code", "name"}."""
    return [{"code": code, "name": name} for code, name in LANGUAGES]


def load_project(folder: str) -> dict:
    """
    The project saved in `folder` (its iemod-fetch.ini): game, the two game
    folders and the language preference. Missing values are None or []; a file
    that cannot be read is `problem`, with nothing else filled in.
    """
    applog.note_folders({"PROJECT": folder})
    path = os.path.join(folder, PROJECT_FILE)
    project: dict = {"path": path, "game": None, "bgee_dir": None, "bg2ee_dir": None,
                     "language_preference": [], "target": None, "problem": None,
                     "game_language": None}
    try:
        values = _config.load_config(explicit=path).values if os.path.isfile(path) else {}
        preference = values.get("language_preference")
        project["language_preference"] = parse_preferences(preference) if preference else []
    except ConfigError as exc:
        # A file the CLI would refuse too: say so, and start from nothing chosen.
        project["problem"] = str(exc)
        return project
    # from the first page on: a project opened again is saved only when it is left
    mods = values.get("target")
    applog.note_folders({"GAME_BGEE": values.get("bgee_dir"), "GAME_BG2EE": values.get("bg2ee_dir"),
                         "MODS": os.path.join(folder, mods) if mods else None})
    game = (_config.read_section(path, _GUI_SECTION).get("game") or "").upper()
    project.update(game=game if game in GAMES else None,
                   bgee_dir=values.get("bgee_dir"), bg2ee_dir=values.get("bg2ee_dir"),
                   target=values.get("target"),
                   game_language=values.get("game_language") or None)
    return project


def save_project(folder: str, game: str, bgee_dir: str | None = None,
                 bg2ee_dir: str | None = None,
                 language_preference: Sequence[str] = (),
                 game_language: str | None = None) -> str:
    """
    Write the project into `folder`/iemod-fetch.ini, keeping every other
    option there: `iemod-fetch` run in that folder then uses the same game
    folders and languages. A folder the game does not use is removed.
    `game_language`: chosen for the game's texts; None, as the mods' (ADR-0100).
    """
    applog.note_folders({"PROJECT": folder, "GAME_BGEE": bgee_dir, "GAME_BG2EE": bg2ee_dir})
    game = game.upper()
    if game not in GAMES:
        raise ConfigError(f"unknown game {game!r}: one of {', '.join(GAMES)}")
    preference = parse_preferences(list(language_preference))
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, PROJECT_FILE)
    _config.write_values(path, {
        "bgee_dir": bgee_dir if game in ("EET", "BGEE") and bgee_dir else None,
        "bg2ee_dir": bg2ee_dir if game in ("EET", "BG2EE") and bg2ee_dir else None,
        "language_preference": ",".join(preference) if preference else None,
        "game_language": game_language or None,
    }, extra={_GUI_SECTION: {"game": game}})
    return path


SELECTION_FILE = "selection.json"
NEVER_ENDS = gamelock.NEVER_ENDS          # what the wizard says of an installation at work


# the wizard imports only this module (ADR-0091)
on_bg2ee, split_bg2ee = choices.on_bg2ee, choices.split_bg2ee


def mod_choices(game: str | None = None, target: str | None = None,
                data_dir: str | None = None, catalogues: Sequence[str] = (),
                mod_db: str | None = None, krion: str | None = None,
                releases: str | None = None, manifest: str | None = None,
                weidu_logs: Sequence[str] = (), preferences: Sequence[str] = (),
                only: str | None = None) -> list[dict]:
    """
    Every mod a player can choose for `game`, with its components (ADR-0035):
    list_mods' entry plus "tp2s" - per tp2, its components and where they come
    from: the staged mod's own tp2 under `target` (exact), else krion64's
    records (`krion` is its data/ folder), else BWS-NG's (`mod_db`, ADR-0096). Sources not given come from the
    community-data cache (`data_dir`), as a run uses them. A mod with no known
    games is kept: unknown is not "does not run". With `only`, a mod's key,
    that mod alone, and no other's files are read (mod_choice).
    """
    cached = datasync.data_paths(data_dir or datasync.default_data_dir())
    catalogues = list(catalogues) or ([cached.catalogue] if cached.catalogue else [])
    mod_db = mod_db or cached.mod_db
    krion = krion or cached.order_catalogue
    releases = releases or cached.releases
    mods = list_mods(manifest=manifest, catalogues=catalogues, mod_db=mod_db,
                     releases=releases, weidu_logs=weidu_logs)
    # the day of krion64's data, said beside what it says (item 51): from the
    # cache's record of what it fetched, when the data is the cache's
    krion_date = (_source_day(data_dir or datasync.default_data_dir(), "krion64")
                  if releases == cached.releases else None)
    copies = _fetched_copies(target) if target and os.path.isdir(target) else {}
    scan = _releases(releases)[0] if copies and releases else {}
    if copies:
        # the day each copy under `target` was fetched: lcc-docs' newer date
        # marks it "maybe updated" (ADR-0044); a copy put there by hand has none
        mark_fetched(mods, {key: str(entry.get("installed_at") or "")
                            for key, entry in copies.items()})
    on_disk = (_with_needs(target, describe_mods(target, preferences, only))
               if target and os.path.isdir(target) else [])
    staged = choices.from_described(on_disk)
    own_versions = {choices.folder_key(d["tp2"]): d.get("version")
                    for d in on_disk if d.get("version")}
    refused = {choices.folder_key(d["tp2"]): d["weidu_refuses"]
               for d in on_disk if d.get("weidu_refuses")}
    listed = _eet_list(cached.eet_list) if (game or "").upper() == "EET" else None
    staged_languages = _staged_languages(on_disk)
    records = _bws_records(mod_db)     # once: per mod, the EET list took 15 s
    preferred = parse_preferences(preferences) if preferences else []
    bws = choices.from_bws(records, preferred, game)
    tp2s = choices.merged(staged, _krion_tp2s(krion), bws)
    second = _SecondOpinion(records, bws)
    in_bws = set(choices.from_bws(records))
    wanted = (game or "").lower()
    matched = _eet_matches(listed, mods)
    out = []
    for mod in mods:
        if only is not None and mod.key != only:
            continue
        if wanted and mod.games and wanted not in {g.lower() for g in mod.games}:
            continue
        entry = mod.as_dict()
        # the wizard's only, not the CLI's mods-v1 document (ADR-0044)
        entry.update(page=mod.page, fetched=mod.fetched, maybe_updated=mod.maybe_updated,
                     release=mod.release, krion_notes=[list(n) for n in mod.notes],
                     krion_date=krion_date)
        _judge_copy(entry, mod, copies.get(mod.key), scan)
        _say_refusal(entry, refused.get(choices.folder_key(mod.tp2)))
        # a staged mod's own tp2 is exact and wins over the catalogues; one
        # that declares no LANGUAGE has no text to translate
        entry["text_free"] = False
        own = staged_languages.get(choices.folder_key(mod.tp2))
        if own is not None and (own[0] or own[1]):
            codes, free = own
            entry.update(languages=list(codes), languages_from=["tp2"], text_free=free)
        entry["eet_list"] = None if mod.key in matched and matched[mod.key] is None else \
            _in_eet_list(listed, matched.get(mod.key), own_versions.get(
            choices.folder_key(mod.tp2)) or (copies.get(mod.key) or {}).get("mod_version"))
        entry["tp2s"], entry["names_disputed"] = [], []
        if (choices.folder_key(mod.tp2) not in tp2s
                and choices.folder_key(mod.tp2) in in_bws):
            entry["none_for_game"] = True      # listed, but nothing for this game
        for tp2 in tp2s.get(choices.folder_key(mod.tp2), []):
            described = tp2.as_dict()
            # A path selection.json would refuse cannot be chosen: say why.
            described["refused"] = tp2_problem(tp2.tp2)
            described["key"] = tp2_key(tp2.tp2)      # what rules and options name
            for component in described["components"]:         # EET's core: EET_end
                component["finished_by"] = choices.finishes(described["key"],
                                                            component["number"])
            if tp2.origin == choices.KRION:
                entry["names_disputed"] += second.settle(described)
            entry["tp2s"].append(described)
        if ((game or "").upper() == "EET" and entry["tp2s"]
                and choices.folder_key(mod.tp2) == choices.FIXPACK):
            entry["bg2ee_too"] = True          # offered for BG2:EE as well (ADR-0091)
        out.append(entry)
    return out


def _say_refusal(entry: dict, why: str | None) -> None:
    """A downloaded mod WeiDU would reject whole is warned about, not hidden."""
    if why:
        entry["advisories"] = [*(entry.get("advisories") or []), why]


def mod_choice(game: str | None, key: str, **given) -> dict | None:
    """One entry of mod_choices, by its "key", made again after its mod was
    downloaded (ADR-0097); `given` as mod_choices takes it. None when the
    list has no such mod."""
    return next(iter(mod_choices(game, only=key, **given)), None)


class _SecondOpinion:
    """
    BWS-NG's names beside krion64's, for a mod not downloaded (ADR-0096):
    measured on the mods' own tp2s, where the two differ BWS-NG alone was right
    83 times, both 15, krion64 alone once. Nothing is ticked or unticked by it,
    and the mod's tp2 decides once it is here.
    """

    def __init__(self, records: list, shown: dict):
        self.records = {choices.folder_key(str(r.get("tp2"))): r
                        for r in records if isinstance(r, dict) and r.get("tp2")}
        self.shown = shown          # in the player's language
        # what is judged: English, of every game - a number may carry, in the
        # other game, the name krion64 gives this one
        self.english = choices.from_bws(records)

    def settle(self, described: dict) -> list[int]:
        """Give `described`, krion64's, BWS-NG's name where the two are not of
        one component; the numbers to warn about."""
        key = choices.folder_key(described["tp2"])
        english, shown = ({c.number: c for tp2 in source.get(key, ()) for c in tp2.components}
                          for source in (self.english, self.shown))
        numbered: dict[str, set[int]] = {}
        for number, judged in english.items():
            numbered.setdefault(_name_key(judged.name), set()).add(number)
        disputed = []
        for component in described["components"]:
            number = component["number"]
            judged = english.get(number)
            if judged is None or judged.name.endswith(_NO_NAME):
                continue
            mine = _forms(component["name"], component["subgroup"])
            keys = {_name_key(f) for f in mine}
            theirs = _forms(judged.name, judged.subgroup)
            # exactly the name of another number, and not of this one: swapped,
            # however much alike the two are
            swapped = (bool(numbered.get(_name_key(component["name"]), set()) - {number})
                       and keys.isdisjoint(_name_key(f) for f in theirs))
            if not swapped and _of_one_component(mine, theirs):
                continue
            other = component["name"]
            said = shown.get(number, judged)
            component.update(name=said.name, krion64_name=other)
            if not (component["exclusive"] and component["subgroup"]):     # else krion64's
                component["subgroup"] = said.subgroup
            # a placeholder is no name, and BWS-NG's own name in another
            # language is no disagreement
            if not (_PLACEHOLDER.match(other)
                    or _bws_names(self.records.get(key), number) & keys):
                component["other_name"] = other
                disputed.append(number)
        return disputed


def _forms(name: str, subgroup: str) -> list[str]:
    return [name, f"{subgroup} -> {name}"] if subgroup else [name]


def _of_one_component(mine: list[str], theirs: list[str]) -> bool:
    """Whether two lists' names can be of one component: the same, one within
    the other word by word, or as alike as a reworded title is."""
    if not {_name_key(a) for a in mine}.isdisjoint(_name_key(b) for b in theirs):
        return True             # most are: decided before anything dearer
    words = [[set(re.findall(r"\w+", name.lower())) for name in names] for names in (mine, theirs)]
    return (any(a and b and (a <= b or b <= a) for a in words[0] for b in words[1])
            or max(_alike(a, b) for a in mine for b in theirs) >= _REWORDED)


def _krion_tp2s(krion: str | None) -> dict:
    records = os.path.join(krion, "mods") if krion else None
    return (choices.from_krion(_json_records(records))
            if records and os.path.isdir(records) else {})


def _bws_records(mod_db: str | None) -> list:
    return list(_json_records(mod_db)) if mod_db and os.path.isdir(mod_db) else []


def _presumed_tp2s(mod_db: str | None, krion: str | None) -> set[str]:
    """The tp2 paths, lower-cased, that only BWS-NG's guess gives (ADR-0096)."""
    stamps = tuple(map(_records_stamp, (mod_db, krion and os.path.join(krion, "mods"))))
    return set(_presumed_cached(mod_db, krion, stamps))


def _records_stamp(directory: str | None) -> tuple:
    """(name, time, size) of each record file in `directory`, to know whether
    what was read from them still holds. The folder's own time does not: two
    writes can get the same one (seen on Windows), and a file changed in place
    leaves it."""
    if not directory or not os.path.isdir(directory):
        return ()
    found = []
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.name.endswith(".json"):
                try:
                    stat = entry.stat()
                except OSError:
                    continue
                found.append((entry.name, stat.st_mtime_ns, stat.st_size))
    return tuple(sorted(found))


@functools.lru_cache(maxsize=4)        # two thousand files, asked at every check
def _presumed_cached(mod_db: str | None, krion: str | None, _stamps: tuple) -> frozenset:
    listed = _krion_tp2s(krion)
    records = _bws_records(mod_db)
    return frozenset(tp2.tp2.lower() for key, tp2s in choices.from_bws(records).items()
                     if key not in listed for tp2 in tp2s)


def _tp2_on_disk(target: str, tp2: str) -> list[str]:
    """The files under `target` that are `tp2` as WeiDU would take it: in its
    mod's folder, named `x.tp2` or `setup-x.tp2`, any case."""
    folder, _slash, name = tp2.replace("\\", "/").rpartition("/")
    stem = tp2_key(name)
    try:
        real = next(e for e in os.listdir(target) if e.lower() == folder.lower())
        entries = os.listdir(os.path.join(target, real))
    except (OSError, StopIteration):
        return []
    return sorted(f"{real}/{e}" for e in entries
                  if e.lower().endswith(".tp2") and tp2_key(e) == stem)


def _tp2s_in(target: str, folder: str) -> list[str]:
    try:
        real = next(e for e in os.listdir(target) if e.lower() == folder.lower())
        return sorted(f"{real}/{e}" for e in os.listdir(os.path.join(target, real))
                      if e.lower().endswith(".tp2"))
    except (OSError, StopIteration):
        return []


_NO_NAME = "(BWS-NG has no name for it)"
# what krion64 has where it has no name: a .tra's string, a number, a portrait's
_PLACEHOLDER = re.compile(r"(?:@-?\d+|#\d+|(?:BG\S*\s+)?Portrait \d+)$")
# English left untranslated in one of these is not that language's name
_NOT_LATIN = frozenset({"ru", "uk", "zh", "ko", "ja"})
_REWORDED = 0.6         # at least this alike: the same component, said otherwise


def _name_key(text: str) -> str:
    """A component's name as compared: its letters and figures, in any
    alphabet - spacing and punctuation made 21 of 46 alarms false (review)."""
    return "".join(c for c in title_key(text) if c.isalnum())


@dataclass(frozen=True)
class NameCheck:
    """A chosen number the downloaded mod may use for something else."""
    chosen: str                 # the name it was chosen by
    now: str                    # the name the mod gives that number
    to: int | None = None       # the number that has the chosen name, when one only
    reworded: bool = False      # alike enough to keep, with the new name, and say
    unsure: bool = False        # kept too, but it may well be another component

    def said(self, tp2: str, number: int) -> str:
        where = f"; #{self.to} has that name now" if self.to is not None else ""
        where += "; check it" if self.unsure else ""
        return f'{tp2} #{number} was chosen as "{self.chosen}" and is now "{self.now}"{where}'


def changed_components(chosen: Sequence[tuple[str, int]], labels: dict | None,
                       target: str | None, mod_db: str | None = None
                       ) -> dict[tuple[str, int], NameCheck]:
    """
    The choices whose number the downloaded mod uses for something else, or
    names otherwise (ADR-0096). A name chosen that is the title of one other
    number is that component, moved - krion64's lists swap numbers. Else
    BWS-NG's names, the tp2's own, say whether the number still means what it
    did; with none for the number, it is `unsure` where the two names have
    nothing alike, and else nothing is claimed. The name chosen may be
    another language's: each of the tp2's is read before anything is said.
    """
    if not target or not labels:
        return {}
    by_tp2: dict[str, list[tuple[str, int, str]]] = {}
    for given, number in chosen:
        label = labels.get((given, number))
        if label and not label.endswith(_NO_NAME):
            tp2, _copy = choices.split_bg2ee(given)
            by_tp2.setdefault(tp2, []).append((given, number, label))
    out: dict[tuple[str, int], NameCheck] = {}
    records: dict | None = None
    for tp2, rows in by_tp2.items():
        there = _tp2_on_disk(target, tp2)       # the file that came, its name read
        came = there[0] if len(there) == 1 else tp2
        text = _text_under(target, came)
        if text is None:
            continue
        titles, now = _titles_of(target, came, text, [(number, _name_key(label))
                                                for _given, number, label in rows])
        moved = False
        unsure: list[tuple[str, int, str]] = []
        for given, number, label in rows:
            wanted = _name_key(label)
            if not wanted or not titles.get(number) or wanted in titles[number]:
                continue
            others = [n for n, found in titles.items() if n != number and wanted in found]
            if len(others) == 1:
                out[given, number] = NameCheck(label, now[number], others[0])
                moved = True
                continue
            if records is None:
                mod_db = mod_db or datasync.data_paths(datasync.default_data_dir()).mod_db
                records = {str(r.get("tp2") or "").lower(): r
                           for r in (_json_records(mod_db) if mod_db else ())
                           if isinstance(r, dict)}
            witness = _bws_names(records.get(tp2_key(tp2)) or records.get(
                tp2.split("/")[0].lower()), number)
            if not witness:
                # no list to ask: said, never unticked, when nothing in the two
                # names is alike (8 of 5,183 real choices, ADR-0096)
                if _nothing_alike(label, titles[number]):
                    out[given, number] = NameCheck(label, now[number], reworded=True, unsure=True)
                continue
            if witness & titles[number]:
                # BWS-NG knows the tp2's name; the list chosen from had another
                if _alike(label, now[number]) < _REWORDED:
                    unsure.append((given, number, label))
                continue
            out[given, number] = NameCheck(label, now[number],
                                           reworded=_alike(label, now[number]) >= _REWORDED)
        # where one number is proven moved, the mod's list is not to be trusted
        for given, number, label in unsure if moved else ():
            out[given, number] = NameCheck(label, now[number], reworded=True, unsure=True)
    return out


def _alike(chosen: str, now: str) -> float:
    """How alike two names of a component are; 0 where only their figures
    differ ("Party 1", "Party 2"): those are two components."""
    a, b = _name_key(chosen), _name_key(now)
    if a != b and re.sub(r"\d+", "#", a) == re.sub(r"\d+", "#", b):
        return 0.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


_NOT_ALIKE = 0.45
_NUMBER_ONLY = re.compile(r"(?:^|-> )\s*@-?\d+\s*(?:$|->)")     # a .tra's string, not its text


def _nothing_alike(chosen: str, titles: set[str]) -> bool:
    """No word of four letters or more, by its first five, is in any title the
    mod gives the number, in any language, and none is much like it. A name
    with no such word says nothing."""
    stems = {_name_key(word)[:5] for word in re.findall(r"[^\W\d_]{4,}", chosen)}
    key = _name_key(chosen)
    return bool(stems) and any(titles) and not any(
        stem in title for stem in stems for title in titles) and all(
        difflib.SequenceMatcher(None, key, title, autojunk=False).ratio() < _NOT_ALIKE for title in titles)


def _titles_of(target: str, path: str, text: str, wanted: Sequence[tuple[int, str]]
               ) -> tuple[dict[int, set[str]], dict[int, str]]:
    """Every title the tp2 gives each number, and the first one as written:
    English's languages first, and the others only if a name in `wanted` is
    not found there. Each language is read once, whatever the rows."""
    declared = weidu_languages(text)
    english = choose_language([(x.name, x.directory) for x in declared], ["en_US"])
    first = english[0] if english else 0
    titles: dict[int, set[str]] = {}
    now: dict[int, str] = {}
    for index in [first, *(i for i in range(len(declared)) if i != first)]:
        for found in tra.component_names(text, index, lambda p: _text_under(target, p),
                                         weidu_os=_WEIDU_OS, path=path):
            known = titles.setdefault(found.number, set())
            both = f"{found.subgroup} -> {found.title}" if found.subgroup else found.title
            if not found.resolved or _NUMBER_ONLY.search(both):
                continue                    # no name was read: nothing to compare
            now.setdefault(found.number, both)
            known |= {_name_key(found.title), _name_key(both)}
        if all(label in titles.get(number, ()) for number, label in wanted):
            break
    return titles, now


def _bws_names(record: dict | None, number: int) -> set[str]:
    found = record.get("translations") if isinstance(record, dict) else None
    out = set()
    for language, entry in (found.items() if isinstance(found, dict) else ()):
        listed = entry.get("components") if isinstance(entry, dict) else None
        said = listed.get(str(number)) if isinstance(listed, dict) else None
        if (isinstance(said, str) and said
                and not (str(language)[:2] in _NOT_LATIN and said.isascii())):
            out.add(_name_key(said))
    return out


def loader_note(folder: str, chosen: Sequence[tuple[str, int]],
                findings: Sequence[dict], mod_db: str | None = None,
                labels: dict | None = None) -> str:
    """
    Said when choosing, not after installing: a component chosen needs EEex, or
    can use it, and the project's game is the native Linux one, which starts no
    version of it (launch.eeex_never, as ADR-0093 has it). "" when there is
    nothing to say.
    """
    project = load_project(folder)
    game = project["bg2ee_dir"] if project["game"] != "BGEE" else project["bgee_dir"]
    why = install_run.cannot_start(game)
    if not why or not chosen:
        return ""
    # EEex's own component was #0 until v0.11: the copy that came says which
    copy = install_run.unfit_copy(game, project_settings(folder).target, "EEex/EEex.tp2")
    own: set[int] | frozenset[int] = launch.LOADERS["eeex.tp2"].components
    if copy:
        own = unfit.loading(copy) or own
    else:       # a list may have the old numbering (krion64: "EEex" #0): by its name
        own = own | {number for (tp2, number), label in (labels or {}).items()
                     if tp2_key(tp2) == "eeex" and _name_key(label) == "eeex"}
    said = []
    if any(tp2_key(tp2) == "eeex" and number in own for tp2, number in chosen) or any(
            f.get("kind") == DEPENDS and normalize_key(str((f.get("right") or {}).get("key")
                                                           or (f.get("right") or {}).get("mod")))
            == "eeex" for f in findings):
        said.append("A chosen component needs EEex")
    else:
        mod_db = mod_db or datasync.data_paths(datasync.default_data_dir()).mod_db
        optional = _optional_eeex(mod_db)
        using = sorted({tp2_key(tp2) for tp2, number in chosen
                        if {(tp2_key(tp2), number), (tp2_key(tp2), None)} & optional})
        if using:
            said.append(f"{', '.join(using)} can also use EEex, and will do without that part")
    if not said:
        return ""
    return f"{said[0]}; this game folder is the native Linux game. {why}"


def _optional_eeex(mod_db: str | None) -> frozenset:
    """(mod, number or None for any) that BWS-NG says can use EEex without
    needing it."""
    if not mod_db or not os.path.isdir(mod_db):
        return frozenset()
    return _optional_cached(mod_db, _records_stamp(mod_db))


@functools.lru_cache(maxsize=4)        # two thousand files, asked at every tick
def _optional_cached(mod_db: str, _stamp: tuple) -> frozenset:
    out = set()
    for record in _json_records(mod_db):
        rules = record.get("rules") if isinstance(record, dict) else None
        listed = rules.get("dependencies") if isinstance(rules, dict) else None
        for entry in listed if isinstance(listed, list) else ():
            if not isinstance(entry, dict) or entry.get("optional") is not True:
                continue
            found = _OPTIONAL_EEEX.fullmatch(str(entry.get("rule") or "").lower())
            if found:
                out.add((tp2_key(found[1]), None if found[2] == "-" else int(found[2])))
    return frozenset(out)


_OPTIONAL_EEEX = re.compile(r"([^():]+)\((\d+|-)\):eeex\([^)]*\)")


def _real_tp2(target: str, tp2: str, presumed: set[str]) -> tuple[str, str | None]:
    """(`tp2` as the mod in `target` has it, why it cannot be known or None).
    A presumed name never stands for itself: one file must be there."""
    found = _tp2_on_disk(target, tp2)
    exact = [f for f in found if f.lower() == tp2.lower()]
    if exact:                       # the file chosen is there, whatever else is
        return (exact[0] if tp2.lower() in presumed else tp2), None
    if tp2.lower() in presumed:
        if len(found) == 1:
            return found[0], None
        mod = tp2.split("/")[0]
        if found:
            return tp2, f"{mod}: two tp2 files could be it ({', '.join(found)})"
        others = _tp2s_in(target, mod)
        if others:
            return tp2, (f"{mod}: its folder has {', '.join(others)}, not {mod}.tp2 or "
                         f"setup-{mod}.tp2 - choose the mod again on the mods page")
        return tp2, (f"{mod}: not in the mods folder, and its tp2's file name is not known "
                     f"until it is - download it first")
    if len(found) == 1 and found[0].lower() != tp2.lower():
        return found[0], None
    return tp2, None


def _realigned(target: str | None, chosen: Sequence[tuple[str, int]], labels: dict | None,
               presumed: set[str]) -> tuple[list[tuple[str, int]], dict, list[str]]:
    """`chosen` and `labels` with each tp2 as the mods folder has it, and what
    could not be settled (ADR-0096)."""
    out, named, problems, known = [], {}, [], {}
    for given, number in chosen:
        tp2, copy = choices.split_bg2ee(given)
        if tp2 not in known:
            real, problem = (_real_tp2(target, tp2, presumed) if target
                             else (tp2, None))
            known[tp2] = real
            if problem:
                problems.append(problem)
        real = choices.on_bg2ee(known[tp2]) if copy else known[tp2]
        out.append((real, number))
        if labels and (given, number) in labels:
            named[real, number] = labels[given, number]
    return out, named, problems


def folder_key(tp2: str) -> str:
    """The mod folder a tp2 names, however it is spelled."""
    return choices.folder_key(tp2)


def same_mod_file(tp2: str) -> tuple[str, str]:
    """What two spellings of one tp2 share: its folder and its name without
    `setup-` - a choice saved before the download finds the file that came."""
    return choices.folder_key(tp2), tp2_key(tp2)


def _eet_list(path: str | None) -> eetlist.Listed | None:
    """K4thos's list from the cache; None when it is not there or not read."""
    if not path:
        return None
    try:
        with open(path, "rb") as fh:
            data = fh.read(eetlist.MAX_BYTES + 1)
        return eetlist.Listed(eetlist.parse(data.decode("utf-8", errors="replace")))
    except (OSError, ConfigError):
        return None


def _eet_matches(listed, mods) -> dict:
    """{mod key: the list's entry, or None when it may be in the list and
    which entry is not sure: nothing is said of it}; a mod not here is not
    found. An entry several mods reach (two of one repository) is said only of
    those its name agrees with."""
    if listed is None:
        return {}
    reached: dict[int, list[tuple[str, bool, eetlist.Entry]]] = {}
    out: dict = {}
    for mod in mods:
        urls = [*(f"https://github.com/{r}" for r in mod.repos), *mod.links]
        names = [mod.name, mod.tp2]
        found = listed.match(urls=urls, names=names)
        if found:
            reached.setdefault(id(found[0]), []).append((mod.key, found[1], found[0]))
        elif listed.reaches(urls=urls, names=names):
            out[mod.key] = None
    for hits in reached.values():
        for key, named, entry in hits:
            out[key] = entry if named or len(hits) == 1 else None
    return out


def _in_eet_list(listed, found, version: str | None) -> dict | None:
    """What K4thos's list says of a mod (ADR-0084), None with no list: whether
    it names it, from which version, and of the player's copy "older", "ok",
    "unknown" (the two cannot be ranked) or None (no copy, or no minimum).
    Advice only: nothing is hidden or refused for it."""
    if listed is None:
        return None
    if found is None:
        return {"listed": False}
    copy = None
    if found.minimum and version:
        ranked = compare_published(version, found.minimum)
        copy = "unknown" if ranked is None else "older" if ranked < 0 else "ok"
    return {"listed": True, "section": found.section, "minimum": found.minimum, "copy": copy,
            "said": found.said}


def _staged_languages(described: Sequence[dict]) -> dict[str, tuple[tuple[str, ...], bool]]:
    """{folder key: (language codes, whether it is text-free)} from
    describe_mods: each declaration by its directory, else its name; the
    tp2s of one folder (EET's) together. Text-free is a tp2 with components
    and no LANGUAGE: an empty one says nothing (review of #183)."""
    out: dict[str, tuple[tuple[str, ...], bool]] = {}
    for mod in described:
        if not isinstance(mod, dict) or not isinstance(mod.get("tp2"), str):
            continue
        decls = [d for d in mod.get("languages") or [] if isinstance(d, dict)]
        codes = mod_languages(canonical(d.get("directory") or "") or d.get("name") or ""
                              for d in decls)
        key = choices.folder_key(mod["tp2"])
        before, free = out.get(key, ((), None))
        this_free = not decls and bool(mod.get("components"))
        out[key] = (tuple(dict.fromkeys(before + codes)),
                    this_free if free is None else free and this_free)
    return out


def language_verdict(languages: Sequence[str], preference: Sequence[str], *,
                     text_free: bool = False, any_language: bool = False,
                     chosen: bool = False, key: str = "") -> str:
    """What the mods page does with a mod for a language preference
    (languages.language_verdict): shown, hidden, kept, unknown or no text."""
    return _language_verdict(languages, preference, text_free=text_free,
                             any_language=any_language, chosen=chosen, key=key)


def _source_day(data_dir: str, name: str) -> str | None:
    """The day of the commit the cache holds of source `name`, or None."""
    entry = datasync.load_manifest(data_dir).get(name)
    day = str(entry.get("date") or "")[:10] if isinstance(entry, dict) else ""
    return day or None


def _judge_copy(entry: dict, mod, kept: dict | None, scan: dict) -> None:
    """
    For a copy this tool fetched into the project (`kept`, its record): the
    GitHub release to offer instead, as a run would offer it
    (freshness.release_offer, ADR-0079) - "newer", "newer_note", and
    "update_available" when no WeiDU.log said it (the wizard reads none: the
    filter "Updates available" stayed empty). A source pinned to a file in
    the project's manifest is never offered.
    """
    entry.setdefault("newer", None)
    entry.setdefault("newer_note", None)
    # where the copy in the project came from: its GitHub repository, "" for
    # anywhere else, None when there is none (the mods page says what an
    # offer depends on, third review of #192)
    entry.setdefault("copy_from", None)
    if not kept:
        return
    entry["copy_from"] = (repo_of(kept.get("url")) or ""
                          if from_github(kept.get("url"), kept.get("origin")) else "")
    # the run's own lookup (runner._release_of): the repository a copy from
    # GitHub came from, else available.release_for - never an archived one
    hit: tuple[str, Release] | None = None
    if from_github(kept.get("url"), kept.get("origin")):
        came = repo_of(kept.get("url"))
        found = scan.get(came) if came else None
        hit = (came, found) if came and found and not found.archived else None
    hit = hit or release_for(mod.key, mod.repos, scan)
    if not hit:
        return
    repo, found = hit
    pinned = ", ".join(f"{name} {source[name]}" for source in mod.sources
                       if source.get("origin") == "manifest"
                       for name in ("sha256", "release_tag", "asset") if source.get(name))
    newer, note = release_offer(repo, found.tag, found.date, None,
                                copy_url=kept.get("url"), origin=kept.get("origin"),
                                copy_tag=kept.get("version"), version=kept.get("mod_version"),
                                pinned=pinned)
    entry.update(newer=newer, newer_note=note)
    if entry.get("update_available") is None and not pinned:
        installed = kept.get("version") if from_github(kept.get("url"), kept.get("origin")) \
            else kept.get("mod_version")
        if newer:
            entry["update_available"] = True
        elif not note and installed and compare_published(found.tag, installed) in (0, -1):
            entry["update_available"] = False


def _fetched_copies(target: str) -> dict[str, dict]:
    """{mod key: its record} for the copies this tool fetched that are still
    the ones in `target`: the folder is there and, where the record has the
    tp2's VERSION, the tp2 still says it (review of #122: a release the
    player unpacked by hand over a fetched folder keeps the old record)."""
    try:
        present = {name.lower(): name for name in os.listdir(target)}
    except OSError:
        return {}
    days = {}
    records: Mapping[str, object] = State.load(target).mods     # a hand-edited file
    for folder, entry in records.items():
        if not isinstance(entry, dict):
            continue
        actual = present.get(folder.lower())
        if actual is None or not os.path.isdir(os.path.join(target, actual)):
            continue
        recorded, tp2_file = entry.get("mod_version"), entry.get("tp2_file")
        if recorded and tp2_file:
            info = read_mod_tp2(os.path.join(target, actual), tp2_file)
            if info is None or info.version != recorded:
                continue
        days[normalize_key(folder)] = entry
    return days


def save_selection(folder: str, game: str, chosen: Sequence[tuple[str, int]],
                   labels: dict | None = None, data_dir: str | None = None,
                   order_catalogue: str | None = None) -> str:
    """
    Write `folder`/selection.json: `chosen` is (tp2, component number) in
    install order. For EET it is two installs - the BG:EE phase and EET - as
    krion64's categories place each component (ADR-0038). The CLI reads it
    with --selection; it goes through selection.json's own checks first.
    """
    text = selection_to_json(_wizard_selection(game, chosen, labels,
                                               _order_index(data_dir, order_catalogue)))
    parse_selection(text, source="the wizard's selection")      # refuse before writing
    return _write_whole(folder, SELECTION_FILE, text)


def rename_chosen(folder: str, names: Mapping[tuple[str, int], str]) -> None:
    """The components of `folder`/selection.json that are `names`' - their tp2
    under either of its names - by the name each has now, and nothing else of
    the file. Where it cannot be written they keep the old one."""
    path = os.path.join(folder, SELECTION_FILE)
    now = {(same_mod_file(tp2), number): one_line_label(name)
           for (tp2, number), name in names.items()}
    with contextlib.suppress(ConfigError, OSError):
        selection = load_selection(path)
        renamed = replace(selection, installs=type(selection.installs)(
            replace(install, components=type(install.components)(
                replace(c, label=now.get((same_mod_file(c.tp2), c.component), c.label))
                for c in install.components)) for install in selection.installs))
        if renamed != selection:
            _write_whole(folder, SELECTION_FILE, selection_to_json(renamed))


def export_selection(path: str, game: str, chosen: Sequence[tuple[str, int]],
                     labels: dict | None = None, data_dir: str | None = None,
                     order_catalogue: str | None = None) -> str:
    """
    A preset (GUI-AUDIT item 19): the choice written as a selection.json at
    `path`, exactly as save_selection writes the project's, so either can be
    loaded back - or given to the command line with --selection.
    """
    text = selection_to_json(_wizard_selection(game, chosen, labels,
                                               _order_index(data_dir, order_catalogue)))
    parse_selection(text, source="the wizard's preset")
    folder, name = os.path.split(os.path.abspath(path))
    return _write_whole(folder, name, text)


def import_selection(path: str, game: str, known_tp2s: Sequence[str] = (),
                     target: str | None = None, data_dir: str | None = None,
                     order_catalogue: str | None = None) -> dict:
    """
    A preset to choose from (GUI-AUDIT item 19): a selection.json, a WeiDU.log,
    a BIO share code or a Project Infinity list, told apart by what the file
    holds. Its components are matched to the catalogue's tp2s (`known_tp2s`,
    as the wizard lists them): by path ignoring case, else by tp2 name - a log
    may spell `SETUP-EEFIXPACK.TP2` where the list has `eefixpack/setup-
    eefixpack.tp2`. A PI list's labels are resolved through the staged tp2s
    under `target`, then krion64's records, as --pi-list does.

    Returns {"kind": "selection" | "weidu-log" | "bio-code" | "pi-list",
    "games": [install games, in order], "chosen": [[tp2, number]] in the
    preset's order, "unmatched": ["tp2 #n" the list does not have], "unknown":
    the same as [[tp2, number]], "labels": {(tp2, number): its name there} where it
    names them (the Fixpack's copy on BG2:EE by its tp2, unmarked),
    "notes": [...], "other_game": whether it is for a game that `game` is not}.
    """
    try:
        with open(path, "rb") as fh:
            data = fh.read(_MAX_TEXT_BYTES + 1)
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    if len(data) > _MAX_TEXT_BYTES:
        raise ConfigError(f"{path}: larger than {_MAX_TEXT_BYTES} bytes, not a preset")
    text = _decode_text(data).lstrip("\ufeff")
    head = text.lstrip()
    notes: list[str] = []
    if head.startswith("{"):
        kind, selection = "selection", parse_selection(text, source=path)
    elif head.startswith(bio.PREFIX):
        kind, selection = "bio-code", bio.decode_share_code(head).to_selection()
    elif re.search(r"^\s*~[^~\r\n]+~\s*#\d+\s*#\d+", text, re.MULTILINE):
        parsed = parse_weidu_log(text, source=path)
        notes += parsed.notes
        kind = "weidu-log"
        selection = selection_from_logs([(parsed.game or parsed.detect_game() or game,
                                          parsed)])
    else:
        kind = "pi-list"
        index = pi.index_from_described(
            describe_mods(target) if target and os.path.isdir(target) else [])
        order = order_catalogue or datasync.data_paths(
            data_dir or datasync.default_data_dir()).order_catalogue
        krion = os.path.join(order, "mods") if order else None
        if krion and os.path.isdir(krion):
            pi.add_krion(index, _json_records(krion))
        selection, pi_notes = pi.selection_from_pi(pi.parse_pi_list(text), game, index)
        notes += pi_notes
    if not any(install.components for install in selection.installs):
        # a fresh game's WeiDU.log holds only its header: loading it would
        # clear the whole choice, saying nothing
        raise ConfigError(f"{path}: it chooses no component ({kind.replace('-', ' ')})")
    games = [install.game.upper() for install in selection.installs]
    expected = {"EET", "BGEE"} if game.upper() == "EET" else {game.upper()}
    if set(games) - expected:
        notes.append(f"the preset is for {', '.join(games)}; the project is {game.upper()}")
    elif game.upper() == "EET" and "EET" not in games:
        notes.append("the preset is a BG:EE build, not EET; its components are chosen "
                     "for this EET build")
    by_path = {tp2.lower(): tp2 for tp2 in known_tp2s}
    by_name: dict = {}
    for tp2 in known_tp2s:
        by_name.setdefault(tp2_key(tp2), tp2)
    chosen, unmatched, unknown = [], [], []
    labels: dict[tuple[str, int], str] = {}
    # two installs: what the EET one has of the Fixpack is BG2:EE's own copy
    two = game.upper() == "EET" and "BGEE" in games
    for install in selection.installs:
        for choice in install.components:
            known = by_path.get(choice.tp2.lower()) or by_name.get(tp2_key(choice.tp2))
            if choice.label:
                labels[known or choice.tp2, choice.component] = choice.label
            if known or not known_tp2s:
                tp2 = known or choice.tp2
                if two and install.game.upper() == "EET" and tp2_key(tp2) == choices.FIXPACK:
                    tp2 = choices.on_bg2ee(tp2)
                chosen.append([tp2, choice.component])
            else:
                unmatched.append(f"{choice.tp2} #{choice.component}")
                unknown.append([choice.tp2, choice.component])
    return {"kind": kind, "games": games, "chosen": chosen, "unmatched": unmatched,
            "unknown": unknown, "labels": labels, "notes": notes,
            "other_game": bool(set(games) - expected)}


def _copies_of(presets: Sequence[dict], target: str) -> dict[str, readypresets.Copy]:
    """{tp2 key: the copy} of the mods of `presets` that are in `target`."""
    try:
        there = {choices.folder_key(name): name for name in os.listdir(target)}
    except OSError:
        return {}
    keys = {choices.folder_key(tp2): tp2_key(tp2) for preset in presets
            for _game, tp2, _number in readypresets.selected(preset)}
    fetched = _fetched_copies(target)
    return {keys[key]: readypresets.Copy(
                install_run.tp2_version(os.path.join(target, there[key])),
                " ".join(str((fetched.get(normalize_key(there[key])) or {}).get(what) or "")
                         for what in ("version", "url")).strip())
            for key in keys.keys() & there.keys()}


_PLATFORM = sys.platform


def _game_kind(folder: str | None, platform: str | None = None) -> str | None:
    """"linux" or "windows": which system's game is in `folder`; on a Windows
    computer it can be no other."""
    if (platform or _PLATFORM).startswith("win"):
        return "windows"
    try:
        names = os.listdir(folder) if folder else []
    except OSError:
        return None
    return launch.game_kind(names)


def _games_seen(bgee_dir: str | None, bg2ee_dir: str | None,
                platform: str | None = None) -> dict[str, readypresets.Game]:
    return {name: readypresets.Game(_game_kind(folder, platform), gamedir.patch_level(folder))
            for name, folder in (("BG:EE", bgee_dir), ("BG2:EE", bg2ee_dir)) if folder}


def ready_presets(game: str, bg2ee_dir: str | None = None, target: str | None = None,
                  bgee_dir: str | None = None, platform: str | None = None) -> list[dict]:
    """
    The presets in the package that a player of `game` is offered (ADR-0095),
    ready to be shown: {"id", "revision", "name", "kind", "summary", "for", "game":
    [what is not known of the games, or not as it asks], "said": how far it was
    tried, "proven": whether that is enough not to be asked about first,
    "sections": [(heading, [lines])]}. Only those tried enough
    (readypresets.OFFERED_FROM), and for the kind of game in `bg2ee_dir`: a
    Linux or a Windows one, told by its program, both when it is not known.
    """
    kind = _game_kind(bg2ee_dir, platform)
    offered = readypresets.offered(readypresets.ready(), game, kind)
    have = _copies_of(offered, target) if target else {}
    games = _games_seen(bgee_dir, bg2ee_dir, platform)
    return [{"id": each["id"], "revision": each["revision"], "name": each["name"],
             "kind": readypresets.KINDS[each["kind"]],
             "summary": each["summary"], "for": each["for"],
             "game": readypresets.game_notes(each, games),
             "said": readypresets.said(each, have), "proven": readypresets.proven(each, have),
             "sections": readypresets.sections(each)}
            for each in offered]


def gone_told(folder: str) -> set[tuple[str, int]]:
    """The choices of `folder` the player was told the downloaded mod has no more."""
    return notes.gone_told(_noted_or_none(folder))


def note_gone_told(folder: str, keys: Sequence[tuple[str, int]]) -> None:
    """Those of `keys` have been said: not said again at each start. Where it
    cannot be written they are."""
    with contextlib.suppress(ConfigError, OSError):
        data = _load_notes(folder)
        _write_whole(folder, NOTES_FILE, notes.render(notes.with_gone_told(data, keys)))


def _noted_or_none(folder: str | None) -> dict:
    with contextlib.suppress(ConfigError, OSError):
        return _load_notes(folder) if folder else {}
    return {}


def note_preset(folder: str, preset: dict | None) -> None:
    """Write beside the selection the ready preset it was begun from, one of
    ready_presets', or that it was from none. Where it cannot be, it is not
    remembered, and nothing else is lost."""
    begun = None if preset is None else notes.FromPreset(preset["id"], preset["revision"],
                                                         preset["name"])
    with contextlib.suppress(ConfigError, OSError):
        data = _load_notes(folder)
        if notes.from_preset(data) != begun:
            _write_whole(folder, NOTES_FILE, notes.render(notes.with_preset(data, begun)))


def noted_preset(folder: str, game: str) -> dict | None:
    """The ready preset `folder`'s selection for `game` was begun from: {"id",
    "revision", "name"}, or None, as for one that is for another game."""
    with contextlib.suppress(ConfigError, OSError):
        begun = notes.from_preset(_load_notes(folder))
        if begun is not None and game.upper() == next(
                (each["game"] for each in _ready_all() if each["id"] == begun.id), "EET"):
            return {"id": begun.id, "revision": begun.revision, "name": begun.name}
    return None


def preset_misfits(preset: dict, folder: str) -> str:
    """What of the games in `folder`'s project the preset is not for, "" when
    nothing: the folders may have changed since it was chosen."""
    project = load_project(folder)
    games = _games_seen(project.get("bgee_dir"), project.get("bg2ee_dir"))
    return " ".join(line for each in _ready_all() if each["id"] == preset["id"]
                    for line in readypresets.misfits(each, games))


def preset_said(preset: dict, chosen: Sequence[tuple[str, int]],
                listed: Collection[tuple[str, int]]) -> str:
    """Whether `chosen` is still the ready preset it was begun from, in words;
    `listed` are the components today's list of mods has."""
    chosen_parts = {(tp2_key(tp2), number, copy) for given, number in chosen
                    for tp2, copy in [choices.split_bg2ee(given)]}
    keys = {(tp2_key(tp2), number) for tp2, number in listed}
    return readypresets.compared(
        notes.FromPreset(preset["id"], preset["revision"], preset["name"]), _ready_all(),
        chosen_parts, {(*key, copy) for key in keys for copy in (False, True)})


@functools.lru_cache(maxsize=1)         # the package's own: asked at every tick
def _ready_all() -> list[dict]:
    return readypresets.ready()


def import_ready(preset_id: str, game: str, known_tp2s: Sequence[str] = ()) -> dict:
    """A ready preset's components, as import_selection gives a file's."""
    preset = next(each for each in readypresets.ready() if each["id"] == preset_id)
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, SELECTION_FILE)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(readypresets.selection_text(preset))
        return import_selection(path, game, known_tp2s)


def install_preset_notes(plan_dir: str, mods_dir: str, folder: str | None = None) -> list[str]:
    """What the ready presets say before `plan_dir`'s plan is installed: that
    it is one of them, or was begun from one (`folder` is the project's), another
    order, and settings by hand not made yet."""
    logs = {}
    for name, game in ((PRE_EET_LOG, "BGEE"), (EET_LOG, "EET")):
        with contextlib.suppress(OSError), \
                open(os.path.join(plan_dir, name), encoding="utf-8", errors="replace") as fh:
            logs[game] = fh.read()
    presets = readypresets.offered(readypresets.ready(), "EET", None)
    if not presets or len(logs) < 2:
        return []
    project = load_project(folder) if folder else {}
    return readypresets.before_installing(
        presets, readypresets.planned(logs), lambda name: _text_under(mods_dir, name),
        _copies_of(presets, mods_dir),
        _games_seen(project.get("bgee_dir"), project.get("bg2ee_dir")),
        notes.from_preset(_noted_or_none(folder)))


def mod_is_staged(target: str, tp2: str) -> bool:
    """Whether `tp2`, a path as the lists have it, is a file under `target`."""
    return _text_under(target, tp2) is not None


def keep_awaited(mods: Sequence[dict], wanted: Sequence[tuple[str, int]],
                 labels: Mapping[tuple[str, int], str] | None = None) -> dict:
    """What a saved choice or a preset asks for and mod_choices does not know
    yet, added to its entries (choices.keep_awaited says which, and which not)."""
    return choices.keep_awaited(mods, [(choices.split_bg2ee(tp2)[0], number)
                                       for tp2, number in wanted], labels or {}, tp2_key)


def _order_index(data_dir: str | None, order_catalogue: str | None = None):
    """krion64's install order from the data cache (or the path given), if there."""
    path = order_catalogue or datasync.data_paths(
        data_dir or datasync.default_data_dir()).order_catalogue
    if not path:
        return None
    try:
        return OrderIndex.load(path)
    except ConfigError:
        return None


def _wizard_selection(game: str, chosen: Sequence[tuple[str, int]],
                      labels: dict | None = None, index=None) -> Selection:
    """
    The wizard's choice as a selection. An EET build is two installs: what
    krion64 files under a pre-EET category goes on BG:EE before the
    conversion, the rest on the EET game (ADR-0038). Without krion64's data,
    or for one game, it is one install.
    """
    labels = labels or {}

    def _choices(pairs):
        return [Choice(tp2=tp2, component=number,
                       label=one_line_label(labels.get((tp2, number), "")))
                for tp2, number in pairs]

    pairs: list[tuple[str, int]] = []
    copies: list[tuple[str, int]] = []
    for given, number in dict.fromkeys(chosen):
        tp2, copy = choices.split_bg2ee(given)
        (copies if copy else pairs).append((tp2, number))
    if game.upper() == "EET":
        def pre_eet(tp2: str, number: int) -> bool:
            if index is None:     # no krion64 data: split only what has two copies
                return bool(copies) and tp2_key(tp2) == choices.FIXPACK
            slot = index.component(tp2_key(tp2), number) or index.get(tp2_key(tp2))
            return bool(slot and slot.pre_eet)
        before = [pair for pair in pairs if pre_eet(*pair)]
        # a copy makes it two installs even with nothing for BG:EE: saved as
        # one, the Fixpack moved to BG:EE the next time (review of ADR-0091)
        if before or copies:
            rest = [pair for pair in pairs if not pre_eet(*pair)]
            return Selection([SelectionInstall("BGEE", _choices(before)),
                              SelectionInstall("EET", _choices([*copies, *rest]))])
    return Selection([SelectionInstall(game.upper(),
                                       _choices(list(dict.fromkeys([*copies, *pairs]))))])


def _write_whole(folder: str, name: str, text: str) -> str:
    """Write `folder`/`name` whole or not at all: a half-written file is never read."""
    path = os.path.join(folder, name)
    write_text(path, text)
    return path


DECISIONS_FILE = "decisions.json"


def load_decisions(folder: str) -> dict:
    """
    `folder`/decisions.json as {"choose": {finding: option}, "accept": {finding:
    why}, "problem": None or why it could not be read}. A missing file is no
    decisions; an unreadable one is reported, never silently replaced.
    """
    path = os.path.join(folder, DECISIONS_FILE)
    out: dict = {"choose": {}, "accept": {}, "ignored_order": {}, "problem": None}
    if not os.path.exists(path):
        return out
    try:
        with open(path, encoding="utf-8") as fh:
            decisions = parse_decisions(fh.read(), source=path)
    except (OSError, UnicodeDecodeError, ConfigError) as exc:
        out["problem"] = str(exc)
        return out
    out["choose"], out["accept"] = dict(decisions.choose), dict(decisions.accept)
    out["ignored_order"] = {unit: {"after": i.after, "rules": list(i.rules), "why": i.why}
                            for unit, i in decisions.ignored_order.items()}
    return out


def save_decisions(folder: str, choose: dict | None = None,
                   accept: dict | None = None,
                   ignored_order: dict | None = None) -> str:
    """
    Write `folder`/decisions.json (ADR-0033): `choose` maps a finding id to the
    option chosen, `accept` a finding id to why it is accepted. The CLI applies
    it with --decisions; it goes through that reader's checks first.
    `ignored_order` (load_decisions' shape) is the install order's ignored
    rows; None keeps those the file has, so the conflicts page, which never
    shows them, does not drop them.
    """
    if ignored_order is None:
        ignored_order = load_decisions(folder)["ignored_order"]
    text = decisions_to_json(Decisions(
        dict(choose or {}), dict(accept or {}),
        {unit: IgnoredOrder(unit, i["after"], tuple(i["rules"]), i["why"])
         for unit, i in ignored_order.items()}))
    parse_decisions(text, source="the wizard's decisions")    # refuse before writing
    return _write_whole(folder, DECISIONS_FILE, text)


NOTES_FILE = "selection-notes.json"


def _load_notes(folder: str) -> dict:
    """`folder`/selection-notes.json's dict (notes.py); a missing file is an empty
    one. ConfigError when it cannot be read, or is a newer version's."""
    path = os.path.join(folder, NOTES_FILE)
    try:
        with open(path, "rb") as fh:
            data = fh.read(_MAX_NOTES_BYTES + 1)
    except FileNotFoundError:
        return notes.empty()
    except OSError as exc:
        raise ConfigError(f"{NOTES_FILE}: {exc.strerror or exc}") from exc
    if len(data) > _MAX_NOTES_BYTES:
        raise ConfigError(f"{NOTES_FILE}: larger than {_MAX_NOTES_BYTES} bytes")
    return notes.parse(data.decode("utf-8", "replace"), source=NOTES_FILE)


_MAX_NOTES_BYTES = 1024 * 1024


def take_out(folder: str, items: Sequence[dict]) -> None:
    """
    Write in `folder`/selection-notes.json that the program takes these out of
    the selection: selection_refusals' "unfit" ones (ADR-0093). First this, then
    the selection: ConfigError or OSError when it cannot be remembered, and then
    nothing may be taken out - it would be again, each time, whatever the player
    said.
    """
    _note_unfit(folder, items, put_back=False)


def keep_unfit(folder: str, items: Sequence[dict]) -> None:
    """The player said yes to installing these, selection_refusals' "unfit"
    ones, though they cannot run: as put back, and not taken out after."""
    _note_unfit(folder, items, put_back=True)


def _note_unfit(folder: str, items: Sequence[dict], put_back: bool) -> None:
    _write_whole(folder, NOTES_FILE, notes.render(notes.take_out(_load_notes(folder), [
        notes.TakenOut(tp2, number, item["game"], notes.PATCH, item["patch"],
                       item["version"] or "", item["source"], put_back)
        for item in items for tp2, number in item["chosen"]])))


def put_back(folder: str, items: Sequence[dict]) -> None:
    """The player puts these back, selection_refusals' "taken_out" ones: they
    are not taken out again."""
    _write_whole(folder, NOTES_FILE, notes.render(notes.put_back(
        _load_notes(folder), {(i["tp2"].lower(), i["component"], i["game"]) for i in items})))


def note_chosen_again(folder: str, chosen: Sequence[tuple[str, int]]) -> None:
    """What was taken out and is among `chosen`, ticked by hand, is put back:
    written down, so that a list loaded later does not undo it. Where it cannot
    be, nothing is taken out anyway."""
    _change_noted(folder, chosen, notes.put_back)


def forget_taken_out(folder: str, chosen: Sequence[tuple[str, int]]) -> None:
    """A whole list was loaded with `chosen` in it: what was taken out of the
    one before is judged anew, what the player put back stays so. A file that
    cannot be read or written is left as it is: nothing is taken out then."""
    _change_noted(folder, chosen, notes.forget)


def _change_noted(folder: str, chosen: Sequence[tuple[str, int]],
                  change: Callable[[dict, set[tuple[str, int, str]]], dict]) -> None:
    """Write `change` of what was taken out and is in `chosen`, each entry
    under the number its component has in the copy here."""
    with contextlib.suppress(ConfigError, OSError):
        data = _load_notes(folder)
        entries = notes.taken_out(data)
        if not entries:
            return
        there = {(tp2.lower(), number) for tp2, number in chosen}
        now = _copy_now(folder, project_settings(folder).target)
        after = change(data, {entry.key for entry in entries
                              if (entry.tp2.lower(), now(entry)[1]) in there})
        if after.get("taken_out", []) != data.get("taken_out", []):
            _write_whole(folder, NOTES_FILE, notes.render(after))


def _copy_now(folder: str, target: str) -> Callable[
        [notes.TakenOut], tuple[patch_unfit.Copy | None, int | None]]:
    """For an entry of the notes: the copy there is now, and the number its
    component has in it (unfit.number_now)."""
    games = _games_or_none(folder)
    copy_of = functools.cache(install_run.unfit_copy)

    def now(entry: notes.TakenOut):
        copy = copy_of(games.get(entry.install, ""), target, entry.tp2)
        return copy, patch_unfit.number_now(copy, entry.component)
    return now


_WEIDU_FILES = (".tp2", ".tpa", ".tph", ".tpp", ".tpc", ".tra")


def _mod_files(mods_dir: str, folder: str) -> dict[str, str]:
    """Every WeiDU file of a mod folder, by its path from the game folder."""
    files: dict[str, str] = {}
    # the log may spell the folder in capitals; on Linux the name must match
    try:
        actual = next((n for n in os.listdir(mods_dir) if n.lower() == folder.lower()), folder)
    except OSError:
        return files
    root = os.path.join(mods_dir, actual)
    for base, _dirs, names in os.walk(root):
        for name in names:
            if name.lower().endswith(_WEIDU_FILES):
                path = os.path.join(base, name)
                try:
                    with open(path, "rb") as fh:
                        data = fh.read()
                except OSError:
                    continue
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    text = data.decode("cp1252", errors="replace")
                files[os.path.relpath(path, mods_dir).replace(os.sep, "/")] = text
    return files


def install_questions(plan_dir: str, mods_dir: str) -> dict:
    """
    The questions the planned install will meet, before it starts (GUI-AUDIT
    item 48, ADR-0049): for every component of `plan_dir`'s WeiDU-BGEE.log and
    WeiDU.log - the two logs mod_installer installs, in that order - the
    READLNs its mod's files reach (iemod_fetch/readln.py, in the language the
    log installs it in), and the answers the log records (`// @wlb-inputs:`).

    Returns {"components": [{"log", "tp2", "number", "language", "questions":
    [{"key", "text", "raw", "context", "known", "conditional", "repeats", "via",
    "file", "line", "beforehand", "by_question", "ambiguous"}], "recorded": [answers], "status", "unread": [...]}],
    "unattended": bool, "counts": {status: n}}. A status is:
      "unknown"     the mod is not in the mods folder, a question's text is set
                    elsewhere, or reading the component could not follow a path
                    (a question may sit there) - even when nothing was found;
      "none"        it asks nothing that was found;
      "answered"    an answer recorded for every question it may ask;
      "maybe"       answers for the questions it surely asks, not for those
                    under a condition, which may or may not come;
      "partial"     fewer answers than the questions it surely asks;
      "unanswered"  questions it surely asks, no answer.
    A question that repeats until valid counts once: the recorded answer is
    taken to be valid. A component EET v15 is told the answer of beforehand has
    "told": [{"key", "text", "raw", "known"}], questions it asks only if it
    refuses what it was told. "unattended" holds only with components and every one
    "none" or "answered" - a forecast, not a promise: a lexical reading misses
    what runs at install time. The wizard's planned logs carry no answers yet
    (the phase-5 questionnaire is to write them), so there a component that
    asks is "unanswered" or "maybe" today.
    """
    scans: dict[tuple[str, int], readln.ModPrompts] = {}
    files_of: dict[str, dict[str, str]] = {}
    components = []
    for name in ("WeiDU-BGEE.log", "WeiDU.log"):
        path = os.path.join(plan_dir, name)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8-sig", errors="replace") as fh:   # a BOM is not a line
            lines = fh.read().splitlines()
        for line in lines:
            match = prompts._LOG_LINE.match(line)
            if not match:
                continue
            tp2 = match["path"].replace("\\", "/")
            folder, number, lang = tp2.split("/", 1)[0], int(match["number"]), int(match["lang"])
            if folder.lower() not in files_of:
                files_of[folder.lower()] = _mod_files(mods_dir, folder)
            files = files_of[folder.lower()]
            key = next((k for k in files if k.lower() == tp2.lower()), tp2)
            if (key, lang) not in scans:
                scans[(key, lang)] = readln.scan(key, files, language_index=lang)
            found = scans[(key, lang)]
            every = found.of(number)
            asked = [q for q in every if not _told(q.file, files)]
            told = [q for q in every if q not in asked]
            unread = found.unread_of(number) if key in files else list(found.unread)
            recorded = prompts.wlb_inputs(line) or []
            read = key in files and not unread and all(q.keyed for q in asked)
            ahead = _beforehand(asked) if read else 0
            components.append({
                "log": name, "tp2": tp2, "number": number, "language": lang,
                "questions": [{"key": q.key, "text": q.text, "raw": q.raw, "known": q.keyed,
                               "context": q.context,
                               "conditional": q.conditional, "repeats": q.repeats,
                               "via": q.via, "file": q.file, "line": q.line,
                               "ambiguous": q.key in _ambiguous(asked),
                               "beforehand": i < ahead} for i, q in enumerate(asked)],
                "recorded": recorded, "status": _status(read, asked, recorded),
                "unread": unread})
            if told:
                components[-1]["told"] = [{"key": q.key, "text": q.text, "raw": q.raw,
                                           "known": q.keyed} for q in told]
    _one_batch_at_a_time(components)
    _by_question(components)
    return _coverage(components)


def _told(path: str | None, files: Mapping[str, str]) -> bool:
    """The question is EET v15's for the BG:EE folder: not asked, since the
    install writes the answer where EET looks first (install_run.tell_eet)."""
    if not (path or "").lower().endswith("eet/lib/bgee_dir.tph"):
        return False
    return "/bgee_dir.txt" in files.get(path or "", "")


def _status(read: bool, asked: Sequence[Any], recorded: Sequence[str]) -> str:
    """install_questions' status of one component (its docstring says each)."""
    conditional = [q.conditional if isinstance(q, readln.Prompt) else q["conditional"]
                   for q in asked]
    if not read:
        return "unknown"
    if not asked:
        return "none"
    if len(recorded) >= len(asked):
        return "answered"
    if len(recorded) >= conditional.count(False):
        return "maybe"
    return "partial" if recorded else "unanswered"


def _coverage(components: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for c in components:
        status = str(c["status"])
        counts[status] = counts.get(status, 0) + 1
    return {"components": components, "counts": counts,
            "unattended": bool(components) and all(c["status"] in ("none", "answered")
                                                   for c in components)}


def _ambiguous(asked: Sequence[readln.Prompt]) -> set[str]:
    """The keys under which one component asks different things: the same line
    after different lead-ins (item 64). One stored answer cannot serve both,
    so none is taken or offered for them."""
    said: dict[str, set[str]] = {}
    for q in asked:
        said.setdefault(q.key, set()).add(q.context)        # "" is a lead-in too
    return {key for key, contexts in said.items() if len(contexts) > 1}


def _beforehand(asked: Sequence[readln.Prompt]) -> int:
    """
    How many of a component's questions, from the first, can be answered
    before the install (phase-5 questionnaire, ADR-0049). The log's answers
    are given in order, one per question, so an answer is only safe where
    the questions before it are surely asked once: the run stops before a
    question under a condition (if it were not asked, its answer would go
    to the next one) and before a question whose key came already (two
    questions that read alike would share one answer), and ends after a
    question asked until valid (an answer it refused would go to the next
    one). A component with an unknown question has none (install_questions).
    """
    count, seen = 0, set()
    ambiguous = _ambiguous(asked)
    for q in asked:
        if q.conditional or not q.keyed or q.key in seen or q.key in ambiguous:
            break
        seen.add(q.key)
        count += 1
        if q.repeats:
            break
    return count


def _batches(components: list[dict]) -> list[list[dict]]:
    """
    The components as mod_installer runs them: one log after the other, the
    consecutive components of one mod in one batch (16.0.0's
    WeiduBatchedComponents). prompts.Answers hands a batch's recorded
    answers out from one queue, so one component's question left without
    its own answer takes the next component's.
    """
    out: list[list[dict]] = []
    for c in components:
        name = (c["log"], prompts.tp2_name(c["tp2"]))
        if out and (out[-1][0]["log"], prompts.tp2_name(out[-1][0]["tp2"])) == name:
            out[-1].append(c)
        else:
            out.append([c])
    return out


def _covers_all(component: dict, given: int) -> bool:
    """`given` answers leave this component nothing to ask - so nothing of
    the next component's can be taken: every question answered, none asked
    until valid (a refused answer takes the next one), all of it read."""
    questions = component["questions"]
    return (component["status"] != "unknown" and given == len(questions)
            and not any(q["repeats"] for q in questions))


def _one_batch_at_a_time(components: list[dict]) -> None:
    """
    In a batch, a component's questions are answerable beforehand only when
    every component before it in the batch can be answered in full: else a
    question of an earlier one, left to the player, would take this one's
    answer (review of #107). Marks the rest not "beforehand".
    """
    for batch in _batches(components):
        open_ = False
        for c in batch:
            if open_:
                for q in c["questions"]:
                    q["beforehand"] = False
            ahead = sum(1 for q in c["questions"] if q["beforehand"])
            if not _covers_all(c, ahead):
                open_ = True


def _by_question(components: list[dict]) -> None:
    """
    Marks each question "by_question": answered by its key when it comes
    (start_install) - its text known and long enough to tell apart
    (prompts.recognisable), one mod_installer puts to anyone at all
    (mi_parser.asked: by its own words, or by the phrase start_install adds
    to its parser config, ADR-0057; else WeiDU waits for its timeout), and no
    other component of its batch asking the same (match_question would not
    know whose it is). The questionnaire offers these and counts them
    answered; no other (review of #111).
    """
    for batch in _batches(components):
        seen: dict[str, set[int]] = {}
        for c in batch:
            for q in c["questions"]:
                if q["known"] and q["text"]:
                    seen.setdefault(" ".join(q["text"].split()), set()).add(c["number"])
        for c in batch:
            for q in c["questions"]:
                text = " ".join(q["text"].split()) if q["known"] else ""
                q["by_question"] = bool(
                    text and not q.get("ambiguous") and prompts.recognisable(text)
                    and mi_parser.asked(q.get("raw") or q["text"])
                    and seen.get(text, set()) == {c["number"]})


INSTALL_ANSWERS_FILE = "install-answers.json"


def writable_answer(answer: str) -> bool:
    """An answer a log line can carry (prompts.writable)."""
    return prompts.writable(answer)


def load_install_answers(folder: str) -> dict[str, dict[str, str | None]]:
    """
    The answers the player gave in the phase-5 questionnaire (ADR-0049),
    kept in `folder`/install-answers.json: {"tp2#number": {question key:
    answer}}. A question is keyed by its .tra reference, else its text
    (readln.Prompt.key), so a reordered or re-planned install finds them
    again. {} when there are none or the file cannot be read; an answer the
    log cannot carry (a comma, a line end - a file edited by hand) is left
    out, so the questionnaire asks it again rather than every install
    failing on it (review of #107).
    """
    try:
        with open(os.path.join(folder, INSTALL_ANSWERS_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    answers = data.get("answers") if isinstance(data, dict) else None
    if not isinstance(answers, dict):
        return {}
    # None: the player left it to be asked during the install (kept, so the
    # questionnaire does not offer it every time)
    return {str(component): {str(k): (None if v is None else str(v)) for k, v in given.items()
                             if v is None or writable_answer(str(v))}
            for component, given in answers.items() if isinstance(given, dict)}


def save_install_answers(folder: str, answers: dict[str, dict[str, str | None]],
                         components: Sequence[dict] = ()) -> str:
    """Keep the questionnaire's answers in `folder` (load_install_answers), and
    beside each the question as it read: `components` are install_questions',
    with only the questions the player was shown - an answer to another was
    given to whatever it read then. Of such a one, what was kept stays while
    the answer is the same."""
    path = os.path.join(folder, INSTALL_ANSWERS_FILE)
    before, said = load_install_answers(folder), _kept_questions(folder)
    # of two with one key the window shows the first
    now = {answer_key(c): {q["key"]: _as_read(q) for q in reversed(c["questions"])}
           for c in components}
    questions: dict[str, dict[str, str]] = {}
    for component, given in answers.items():
        for key, answer in given.items():
            text = now.get(component, {}).get(key)
            if text is None and before.get(component, {}).get(key) == answer:
                text = said.get(component, {}).get(key)
            if text is not None:
                questions.setdefault(component, {})[key] = text
    write_text(path, json.dumps({"v": 1, "answers": answers, "questions": questions}, indent=1,
                                sort_keys=True, ensure_ascii=False) + "\n")
    return path


def _as_read(question: dict) -> str:
    """A question as the player reads it: with what led to it, and one space
    where it has a line end (WeiDU's text is the same whatever the wrapping)."""
    return " ".join(f"{question.get('context') or ''} {question['text']}".split())


def _kept_questions(folder: str) -> dict[str, dict[str, str]]:
    try:
        with open(os.path.join(folder, INSTALL_ANSWERS_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    kept = data.get("questions") if isinstance(data, dict) else None
    return {str(c): {str(k): str(v) for k, v in given.items()} for c, given in kept.items()
            if isinstance(given, dict)} if isinstance(kept, dict) else {}


def outdated_answers(folder: str, components: Sequence[dict]) -> dict[str, dict[str, dict]]:
    """
    The answers kept in `folder` that were given to a question that reads
    otherwise now: {component: {question key: {"answer", "text"}}}, `text`
    the question then. A question is keyed by its .tra reference, the same in
    every language and version of the mod, but what may be answered is not:
    `s` for an Italian `[s]i` is no answer to `[y]es` (ADR-0049, amendment).
    `text` is None for an answer kept before the question was: it may fit, so
    it is to be confirmed. One whose key is its own text is outdated only by
    what led to it (`context`), the part the key has not.
    """
    kept, said = load_install_answers(folder), _kept_questions(folder)
    out: dict[str, dict[str, dict]] = {}
    for component in components:
        name = answer_key(component)
        reads: dict[str, set[str]] = {}
        for question in component["questions"]:
            reads.setdefault(question["key"], set()).add(_as_read(question))
        for key, now in reads.items():
            answer, then = kept.get(name, {}).get(key), said.get(name, {}).get(key)
            if answer is None or then in now or (then is None and not key.startswith("@")):
                continue
            out.setdefault(name, {})[key] = {"answer": answer, "text": then}
    return out


def answer_key(component: dict) -> str:
    """How a component of install_questions is named in the stored answers."""
    return f"{prompts.tp2_name(component['tp2'])}#{component['number']}"


def write_install_answers(plan_dir: str, mods_dir: str,
                          answers: dict[str, dict[str, str | None]],
                          coverage: dict | None = None) -> dict:
    """
    Put the player's answers into the planned logs (ADR-0049 point 5), as
    `// @wlb-inputs:` on each component's line, for the questions that can
    be answered beforehand (install_questions' "beforehand"), in order, up
    to the first one with no answer; in a batch, nothing after a component
    left with something to ask (its question would take the answers meant
    for the next). A component with nothing to give keeps its line as the
    plan wrote it. `coverage`: install_questions(plan_dir, mods_dir) when
    already read (it reads every mod's files). Returns the coverage with
    the answers written: what the install will still ask.
    """
    coverage = coverage if coverage is not None else install_questions(plan_dir, mods_dir)
    inputs: dict[str, dict[prompts.Key, list[str]]] = {}
    components = []
    for batch in _batches(coverage["components"]):
        open_ = False
        for component in batch:
            given = answers.get(answer_key(component), {})
            row: list[str] = []
            for question in component["questions"]:
                answer = given.get(question["key"])
                if open_ or not question["beforehand"] or answer is None:
                    break
                row.append(answer)
            if not _covers_all(component, len(row)):
                open_ = True
            if row:
                key = (prompts.tp2_name(component["tp2"]), component["number"])
                inputs.setdefault(component["log"], {})[key] = row
            recorded = row or component["recorded"]
            status = _status(component["status"] != "unknown", component["questions"],
                             recorded)
            # answered by question during the install (start_install): a
            # question whose text is known, with the player's answer for it
            if status in ("maybe", "partial", "unanswered") and all(
                    i < len(recorded) or (q.get("by_question")
                                          and given.get(q["key"]) is not None)
                    for i, q in enumerate(component["questions"])):
                status = "answered"
            components.append({**component, "recorded": recorded, "status": status})
    for name, rows in inputs.items():
        path = os.path.join(plan_dir, name)
        # read as text, written as text: the line ends are this system's,
        # as the plan wrote them (write_text)
        with open(path, encoding="utf-8-sig", errors="replace") as fh:
            text = fh.read()
        write_text(path, prompts.set_inputs(text, rows))
    return _coverage(components)


def start_install(plan_dir: str, games: dict[str, str], mods_dir: str,
                  mod_installer: str, weidu: str,
                  ask: Callable[[str, tuple], str | None],
                  on_event: Callable[[Any], None] | None = None,
                  language: str | None = None, allow_existing: bool = False,
                  resume: bool = False, answers: dict[str, dict[str, str | None]] | None = None,
                  questions: dict | None = None,
                  confirmed_closed: bool = False,
                  **timing: float) -> install_run.InstallRun:
    """
    An install of a planned order ready to run (GUI-AUDIT M4 item 22,
    ADR-0045): mod_installer over `plan_dir`'s WeiDU logs, the mods in
    `mods_dir`, onto `games` ({"BGEE": folder, "EET": folder} for EET, else
    one game). Its run() blocks until mod_installer ends and returns an
    Outcome; cancel() stops it from another thread. `on_event` gets each line
    of output, each batch of components started and each answer given;
    `ask(question, batch)` answers what neither EET's folder nor the log's
    recorded `// @wlb-inputs:` answer - None cancels. ConfigError names what
    stops the install before it starts: a folder that is not a game, a game
    with mods already, the mods missing, a program missing. `resume` (item
    23): go on where the games' WeiDU.logs say an earlier install stopped -
    only what is left runs; a game that is not the plan's beginning is
    refused (install_progress says which, beforehand).

    `answers` (load_install_answers' shape) and `questions`
    (install_questions(plan_dir, mods_dir), read if not given): a question
    mod_installer shows is recognised by its expected text and answered by
    its key (ADR-0049) - also one under a condition, which the log's order
    cannot answer; one not recognised takes the log's next answer, as before.

    `confirmed_closed`: the player confirmed the games are closed. Where
    the running programs cannot be seen (games_unseen() says why, ADR-0063)
    the install is refused without it; elsewhere it changes nothing.
    """
    applog.note_folders({"MODS": mods_dir, "PROJECT": os.path.dirname(os.path.abspath(plan_dir)),
                         **{diagnostics.LABELS.get(name, "GAME"): folder
                            for name, folder in games.items()}})
    _not_half_restored(list(games.values()))
    if questions is None:
        try:
            questions = install_questions(plan_dir, mods_dir)
        except (OSError, ValueError):     # not read: answered in order, as before
            questions = {"components": []}
    expected: dict[prompts.Key, list[tuple[str, str]]] = {}
    by_key: dict[prompts.Key, dict[str, str]] = {}
    row_keys: dict[prompts.Key, list[str]] = {}
    raw: dict[tuple[prompts.Key, str], str] = {}     # as WeiDU prints them (ADR-0057)
    for component in questions.get("components", []):
        key = (prompts.tp2_name(component["tp2"]), component["number"])
        # the ones it is told the answer of too: refused, EET asks after all, and
        # mod_installer must know the question to show it (review of #182)
        may_come = [*component["questions"], *component.get("told", ())]
        expected[key] = [(q["key"], q["text"] if q["known"] else "") for q in may_come]
        raw.update({(key, q["key"]): q.get("raw") or q["text"]
                    for q in may_come if q["known"] and q["text"]})
        given = (answers or {}).get(answer_key(component), {})
        unclear = {q["key"] for q in component["questions"] if q.get("ambiguous")}
        by_key[key] = {k: v for k, v in given.items() if v is not None and k not in unclear}
        # the recorded answers are this program's row (write_install_answers):
        # each one's question is known; any other row is handed out in order
        row = []
        for q in component["questions"]:
            if not q["beforehand"] or given.get(q["key"]) is None:
                break
            row.append(given[q["key"]])
        recorded = list(component.get("recorded", []))
        if recorded and recorded == row[:len(recorded)] and len(recorded) == len(row):
            row_keys[key] = [q["key"] for q in component["questions"][:len(row)]]
    programs = _note_programs(mod_installer, weidu)
    return install_run.start(plan_dir, games, mods_dir, mod_installer, weidu, ask,
                             on_event or (lambda _event: None), language=language,
                             allow_existing=allow_existing, resume_install=resume,
                             expected=expected, by_key=by_key, row_keys=row_keys,
                             raw_texts=raw, confirmed_closed=confirmed_closed,
                             record={"versions": diagnostics.versions({
                                 "weidu": toolchain.version_of(toolchain.WEIDU, weidu),
                                 "mod_installer": toolchain.version_of(
                                     toolchain.MOD_INSTALLER, mod_installer)}),
                                     "programs": programs},
                             **timing)


def write_diagnostics(dest: str, project: str, bgee_dir: str | None = None,
                      bg2ee_dir: str | None = None, error: str | None = None) -> dict:
    """
    The diagnostic zip of the project's last install at `dest`, names and
    paths removed (GUI-AUDIT M8 item 53a, ADR-0073): see diagnostics.write.
    The games are the project's, or `bgee_dir` / `bg2ee_dir`; `error`: what
    stopped an install, to be said in the report. Nothing is sent anywhere.
    ConfigError says why nothing was written.
    """
    diagnostics.plan_folder(project)          # nothing to report: said first
    try:
        games = install_games(project)
    except ConfigError:                       # no project file: the scripts' folder
        games = {}
    mods = project_settings(project).target
    if bg2ee_dir:
        games = {"BGEE": bgee_dir, "EET": bg2ee_dir} if bgee_dir else {"BG2EE": bg2ee_dir}
    elif bgee_dir:
        games = {"BGEE": bgee_dir}
    return diagnostics.write(dest, project, games, mods, error=error, logs=applog.files(),
                             also=applog.noted())


def start_log(program: str, argv: Sequence[str] = (),
              folders: Mapping[str, str | None] | None = None) -> str:
    """Keep the application's log (ADR-0080); its folder, "" when it cannot be.
    `folders` ({label: path}) are removed from the first line on."""
    applog.note_folders(folders or {})
    return applog.start(program, argv)


def catch_crashes() -> None:
    """A crash's trace is kept beside the log, and told in it at the next start."""
    applog.catch_crashes()


def note_folders(folders: Mapping[str, str | None]) -> None:
    """Folders the log writes as <label>, not by their path."""
    applog.note_folders(folders)


def log_folder() -> str:
    """Where the application's log is."""
    return applog.folder()


def write_beside_log(name: str, text: str) -> None:
    """`name` in the log's folder, replaced whole or not at all (OSError)."""
    folder = applog.folder()
    os.makedirs(folder, exist_ok=True)
    write_text(os.path.join(folder, name), text)


def has_diagnostics(project: str) -> bool:
    """Whether there is an install, planned or run, to report on."""
    if not project:                     # not the folder this program runs in
        return False
    try:
        diagnostics.plan_folder(project)
    except ConfigError:
        return False
    return True


def mods_not_lowercase(mods_dir: str) -> list[str]:
    """The names below the mods folder that mod_installer cannot find on
    Linux, relative to it (casing.py): any with an upper-case letter. []
    elsewhere, where the file system ignores case."""
    if not sys.platform.startswith("linux"):
        return []
    return casing.mixed_case(mods_dir)


def lowercase_mods(mods_dir: str) -> list[tuple[str, str]]:
    """Lower-case every name below the mods folder, on the player's word
    (ADR-0022): the renames made. ConfigError, nothing renamed, when two
    names would become one. The yes is kept there: a new copy downloaded
    into it comes lower-cased too."""
    done = casing.lowercase_tree(mods_dir)
    casing.mark_chosen(mods_dir)
    return done


def sandbox() -> str | None:
    """The sandbox this program runs in, in words (a Flatpak, ADR-0064), or
    None: what it may see and keep differs there."""
    return gamelock.sandbox()


def sandbox_data() -> str:
    """The folder a sandboxed app's own files last in: `$XDG_DATA_HOME`, in a
    Flatpak ~/.var/app/<id>/data. The rest of its home is not kept."""
    app = os.environ.get("FLATPAK_ID")
    return xdg_home("XDG_DATA_HOME", os.path.join("~", ".var", "app", app, "data") if app
                    else "~/.local/share")


def games_unseen() -> str | None:
    """Why this program cannot see whether a game is running, in words (it
    runs in a sandbox that hides the system's programs, ADR-0063); None when
    it can. start_install then needs the player's confirmation."""
    running = gamelock.running_executables()
    return running.reason if isinstance(running, gamelock.Unverifiable) else None


def install_known_issues(games: dict[str, str], mods_dir: str,
                         plan_dir: str | None = None) -> list[str]:
    """
    Known upstream faults the install of `games` with the mods in `mods_dir`
    will meet, each in words (GUI-AUDIT M8 item 65): said before installing,
    never a refusal. Today: EET's core and a Documents folder registered
    with a space, on Windows (EET's settings would go to a folder the game
    never reads).
    """
    return install_run.known_issues(games, mods_dir, plan_dir=plan_dir)


def install_patch_breaks(games: dict[str, str], mods_dir: str, plan_dir: str) -> dict:
    """
    What the patch of `games` breaks among the mods planned in `plan_dir`
    (ADR-0087): {"issues": [what will be broken in the game], "notes": [what
    is small or not known for sure]}, each in words, never a refusal; nothing
    of a game whose patch is not known. It reads the sources of a few mods:
    call it off a window's thread.
    """
    found = install_run.patch_breaks(games, mods_dir, plan_dir, gamedir.patch_level)
    return {"issues": found.issues, "notes": found.notes}


def install_launch_advice(plan_dir: str, platform: str | None = None) -> list[dict]:
    """
    How to start the game once `plan_dir`'s planned install is done
    (GUI-AUDIT M8 item 71, ADR-0054): for each planned log that installs a
    mod replacing how the game starts - EEex's main component - {"log",
    "tp2", "component", "program", "why", "platform_note"}. `platform`
    defaults to sys.platform; off Windows the note says what EEex needs
    there. Nothing is written; [] when no planned log asks for it.
    """
    logs = {}
    for name in (PRE_EET_LOG, EET_LOG):
        path = os.path.join(plan_dir, name)
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                logs[name] = fh.read()
        except OSError:
            continue
    return launch.launch_advice(logs, platform or sys.platform)


def install_unfinished(chosen: Sequence[tuple[str, int]]) -> str | None:
    """What to say, before installing, of (tp2, component) choices that lack
    the mod that must end them - EET's core without EET_end (ADR-0075)."""
    return choices.unfinished((tp2_key(tp2), number) for tp2, number in chosen)


def install_readiness(games: dict[str, str], mods_dir: str, weidu: str | None,
                      backups_dir: str | None = None) -> list[str]:
    """
    What may stop the install of `games` or their backup (GUI-AUDIT M8 item
    49, ADR-0055), each in words, never a refusal: room for a backup in
    `backups_dir` (exact), room for the install on each game's drive (an
    upper estimate, said as one), and WeiDU's version against the one this
    program is tested with and against what a staged mod requires. A drive
    whose free space cannot be read (a network path, a drive that is not
    there) is not measured: nothing is said of it, never an error. What
    lands on one drive is added up. It reads every game folder and every
    staged mod - seconds to minutes on a large install - so call it off a
    window's thread.
    """
    return readiness.findings(games, mods_dir, weidu, backups_dir)


def install_progress(plan_dir: str, games: dict[str, str]) -> dict:
    """
    How far the planned install in `plan_dir` went in `games` (GUI-AUDIT M4
    item 23): {"state": "fresh" | "partial" | "finished" | "mismatch" | "working",
    "done", "total", "skipped": how many of "done" WeiDU left out, "problem",
    "phases": [{"log", "done", "total", "next", "in": [[mod's key, number]] the
    game has, "copy": the game's copy of `next`'s mod, "" when it has none}],
    "ran_in": the folders the last run of this plan installed into, "at_work":
    what is installing into the games now ("path (pid N)")} - `next` names the
    first component left. "working": while it is, how far it went is not known. The games' own WeiDU.logs are the state;
    nothing is written.
    """
    busy = install_run.at_work(list(games.values()))
    if busy or not any(os.path.isfile(os.path.join(plan_dir, name))
                       for name in (PRE_EET_LOG, EET_LOG)):
        return {"state": "working" if busy else "fresh", "done": 0, "total": 0, "skipped": 0,
                "problem": None, "phases": [], "at_work": busy,
                "ran_in": install_run.last_games(plan_dir) if busy else []}
    state = install_run.resume_state(plan_dir, games)
    return {"state": state.state, "done": state.done, "total": state.total,
            "skipped": sum(phase.skipped for phase in state.phases.values()),
            "problem": state.problem, "ran_in": install_run.last_games(plan_dir),
            "at_work": [],
            "phases": [{"log": log, "done": phase.done, "total": phase.total,
                        "next": phase.next,
                        "copy": install_run.copy_in_game(plan_dir, games, log, phase.next),
                        "in": [[tp2_key(path), number] for path, _lang, number in phase.installed]}
                       for log, phase in state.phases.items()]}


def default_tools_dir() -> str:
    """Where mod_installer and WeiDU are downloaded: beside the community data."""
    return os.path.join(os.path.dirname(os.path.normpath(datasync.default_data_dir())),
                        "tools")


def _note_programs(*paths: str | None) -> list[str]:
    """Where the programs are, not told in the log nor in the report: chosen by
    the player, they may be in any folder. Not the system's own, which name nobody."""
    folders = [os.path.dirname(os.path.abspath(path)) for path in paths if path]
    folders = [f for f in dict.fromkeys(folders) if not f.startswith(("/usr/", "/bin", "/opt/bin"))]
    for folder in folders:
        applog.note_folders({"PROGRAMS": folder})
    return folders


def find_tools(mod_installer: str | None = None, weidu: str | None = None,
               tools_dir: str | None = None) -> dict[str, toolchain.Found]:
    """
    The programs an install runs (GUI-AUDIT M4 item 22b, ADR-0046): each
    where the player says, else on PATH, else downloaded in `tools_dir` -
    with its version, a problem when it cannot be used, a note when it was
    not one this program was tested with.
    """
    folder = tools_dir or default_tools_dir()
    _note_programs(mod_installer, weidu, *(shutil.which(name) for name in (
        toolchain.MOD_INSTALLER, toolchain.WEIDU)), os.path.join(folder, "x"))
    return {toolchain.MOD_INSTALLER: toolchain.find(toolchain.MOD_INSTALLER, mod_installer,
                                                    folder),
            toolchain.WEIDU: toolchain.find(toolchain.WEIDU, weidu, folder)}


def tool_download(tool: str) -> toolchain.Pin | None:
    """What downloading `tool` would fetch on this system (to ask the player
    first), None when nothing can be."""
    return toolchain.pin_for(tool)


def download_tool(tool: str, tools_dir: str | None = None,
                  progress: Callable[[int, int | None], None] | None = None,
                  cancel=None, client=None) -> toolchain.Found:
    """
    Download `tool`'s pinned release into `tools_dir` and check it against
    its sha256 - only on the player's word, as what it fetches is then run
    by the install (ADR-0046). ConfigError when this system has no pin.
    """
    return toolchain.download(client or HttpClient(), tool, tools_dir or default_tools_dir(),
                              progress=progress, cancel=cancel)


def selection_digest(game: str, chosen: Sequence[tuple[str, int]],
                     labels: dict | None = None, folder: str | None = None,
                     data_dir: str | None = None, target: str | None = None) -> str:
    """
    A digest of what a check or a plan of a wizard selection reads: the game,
    the components chosen, their labels, the project files that change the
    answer (its ini, install-order.txt, decisions.json,
    selection-notes.json), the data cache's
    record of its last refresh and its cache of the mods' own inis, and the
    mods staged under `target` - each mod folder and the files directly in it
    (its tp2, its metadata ini) - each by size and modification time. The
    same digest twice: nothing to check again (GUI-AUDIT M5b item 35).
    """
    data = data_dir or datasync.default_data_dir()
    paths = [(name, os.path.join(folder, name) if folder else "")
             for name in (PROJECT_FILE, INSTALL_ORDER_FILE, DECISIONS_FILE, NOTES_FILE)]
    paths += [("data", os.path.join(data, datasync.MANIFEST)),
              ("metadata", os.path.join(data, premeta.CACHE_FILE))]
    files = [[name, *_stamp(path)] for name, path in paths]
    return stable_id("selection", game.upper(), [list(key) for key in chosen],
                     sorted([list(key), str(label)] for key, label in (labels or {}).items()),
                     files, _staged_stamp(target))


def _stamp(path: str) -> list[int]:
    """[size, mtime_ns] of `path`, [] when it is not there."""
    try:
        stat = os.stat(path) if path else None
    except OSError:
        return []
    return [stat.st_size, stat.st_mtime_ns] if stat else []


def _staged_stamp(target: str | None) -> list:
    """The mods staged under `target`, two levels deep, by name, size and time:
    a mod staged, removed or extracted again changes it (review of #82)."""
    if not target or not os.path.isdir(target):
        return []
    out = []
    with os.scandir(target) as entries:
        for entry in sorted(entries, key=lambda e: e.name):
            out.append([entry.name, *_stamp(entry.path)])
            if entry.is_dir(follow_symlinks=False):
                with os.scandir(entry.path) as inner:
                    out += [[entry.name, child.name, *_stamp(child.path)]
                            for child in sorted(inner, key=lambda c: c.name)]
    return out


def ignore_order(folder: str, unit: str, after: str, rules: Sequence[str],
                 why: str) -> str:
    """
    Ignore the order rules `rules` that the row `unit` of the install order
    breaks, while it stays just after the row `after` ("" for the first):
    kept in `folder`/decisions.json (M5b item 33, ADR-0033).
    """
    current = load_decisions(folder)
    if current["problem"]:
        raise ConfigError(current["problem"])
    ignored = dict(current["ignored_order"])
    ignored[unit] = {"after": after, "rules": list(rules), "why": why}
    return save_decisions(folder, current["choose"], current["accept"], ignored)


def unignore_order(folder: str, unit: str) -> str:
    """Show the row `unit` as broken again: its ignore is forgotten."""
    current = load_decisions(folder)
    if current["problem"]:
        raise ConfigError(current["problem"])
    ignored = {u: i for u, i in current["ignored_order"].items() if u != unit}
    return save_decisions(folder, current["choose"], current["accept"], ignored)


def selection_conflicts(game: str, chosen: Sequence[tuple[str, int]],
                        labels: dict | None = None, folder: str | None = None,
                        target: str | None = None, data_dir: str | None = None,
                        rules: Sequence[str] = (), mod_db: str | None = None,
                        order_catalogue: str | None = None,
                        fetch_metadata: bool = False,
                        sorting_order: str | None = None) -> dict:
    """
    What fights what in a selection, before anything is downloaded (M3 phase 2,
    ADR-0033): the findings a run with --selection --plan-order reports, each
    with its options and the player's decision from `folder`/decisions.json.

    They are the findings of the run's --conflict-report, with the same ids,
    which are the ids --decisions matches; an order finding the planned order
    settles is marked `fixed_by_plan`. Without an order catalogue there is no
    plan, and the selection is judged as it is. Staged mods
    under `target` add their own tp2's rules, as in a run. Beyond the
    report's fields, each side and each option carries its rule `key` and
    `chosen`: the chosen (tp2, component) pairs it covers - what deselecting
    it removes.

    Returns {"findings": [...], "stale": [decided ids no finding has; none
    when no rule was checked],
    "rules_checked": n, "planned": bool, "problem": None or why decisions.json
    could not be read, "needs": the dependencies the selection satisfies now,
    [{"chosen": [[tp2, n]], "on": [[[tp2, n]] per alternative], "rule"}],
    "refusals": what WeiDU will leave out and no error finding names already
    (selection_refusals) - beside the findings, which --decisions must know}.

    Each mod's own metadata ini (Before/After) is used for the mods not staged
    yet when it is in the data cache; `fetch_metadata` fetches the missing ones
    first (network). `sorting_order` is a Project Infinity Sorting Order file.
    """
    decided = (load_decisions(folder) if folder
               else {"choose": {}, "accept": {}, "problem": None})
    with _selection_analysis(game, chosen, labels, target, data_dir, rules, mod_db,
                             order_catalogue, fetch_metadata, sorting_order,
                             decided) as (settings, analysis, ruleset, plan):
        # Named by role even with no plan: the ids are then the ones a planned
        # run gives, so a decision saved now still matches once there is one.
        installs = _judged_installs(settings, analysis, True)
        report = build_conflict_report(installs, ruleset, analysis.context, plan)
        needs = _needs(installs, ruleset, analysis.context, chosen)
        refusals = _refusals(plan, analysis, settings, chosen, folder)
        refusals["refused"] = _not_in_a_finding(refusals["refused"], report)
    findings = []
    for finding in report.findings:
        entry = finding.as_dict()
        for name, side in (("left", finding.left), ("right", finding.right)):
            if side is not None:
                entry[name]["key"] = side.key
                entry[name]["chosen"] = _covered(side.key, side.numbers, side.whole_mod,
                                                 chosen)
        for described, one in zip(entry["alternatives"], finding.alternatives, strict=True):
            described["key"] = one.key
        for described, option in zip(entry["options"], finding.options, strict=False):
            described["key"] = option.key
            described["chosen"] = _covered(option.key, option.components,
                                           option.whole_mod, chosen)
        entry["decision"] = _decision(finding, decided)
        findings.append(entry)
    known = {f["id"] for f in findings}
    # With no rule to judge by there are no findings, and every decision
    # would look stale: none is called so until something was judged.
    stale = (sorted((set(decided["choose"]) | set(decided["accept"])) - known)
             if report.rules_checked else [])
    return {"findings": findings, "stale": stale, "rules_checked": report.rules_checked,
            "planned": plan is not None, "problem": decided["problem"], "needs": needs,
            "refusals": refusals}


def _decision(finding, decided: dict) -> dict | None:
    """What decisions.json says of `finding`. A choice that is offered no more
    is named ("said"), and marked "not_done" where it is not followed either."""
    if finding.id not in decided["choose"]:
        return ({"accept": decided["accept"][finding.id]}
                if finding.id in decided["accept"] else None)
    out = {"choose": decided["choose"][finding.id]}
    for option in finding.withdrawn():
        if option.id(finding.id) == out["choose"]:
            out["said"] = option.description
            if option.key in NEVER_DROPPED:
                out["not_done"] = True
    return out


def _not_in_a_finding(refused: list[dict], report: ConflictReport) -> list[dict]:
    """Those of _refusals' that no error finding names already: a requirement
    missing, a mutual FORBID."""
    named = {(finding.log, side.key, number) for finding in report.findings
             if finding.severity == "error" and finding.kind in (DEPENDS, INCOMPATIBLE)
             for side in (finding.left, finding.right) if side is not None
             and (finding.kind == INCOMPATIBLE or side is finding.left)
             for number in side.numbers}
    return [item for item in refused if (item["log"], item["key"], item["component"]) not in named]


def _needs(installs, ruleset, context, chosen) -> list[dict]:
    """
    Every dependency rule the selection satisfies now, as chosen pairs: the
    components that need (`chosen`) and, per alternative, what they need
    (`on`) - so unticking a component tells at once who is left without what
    it needs (GUI-AUDIT M5b item 34). A rule already broken is a finding.
    """
    include_optional = bool(context and context.include_optional)
    out = []
    for install in installs:
        for rule in ruleset.rules:
            if rule.kind != DEPENDS or (rule.optional and not include_optional):
                continue
            hit = install.matched(rule.left)
            if not hit or any(install.matched(spec) is None for spec in rule.also):
                continue
            alternatives = []
            for spec in rule.right:
                met = install.met(spec)
                if met:
                    alternatives.append(_covered(met[0], sorted(met[1]), False, chosen))
            alternatives = [a for a in alternatives if a]
            needing = _covered(rule.left.mod, sorted(hit), False, chosen)
            if not (alternatives and needing):
                continue
            # any one of the alternatives will do; components wanted together
            # are one need each, so that unticking either one tells
            together = len(rule.right) == 1 and rule.right[0].every
            for on in ([[[pair]] for pair in alternatives[0]] if together else [alternatives]):
                out.append({"chosen": needing, "on": on,
                            "rule": f"{rule.left} needs "
                                    + " or ".join(str(spec) for spec in rule.right)})
    return out


@contextlib.contextmanager
def _selection_analysis(game, chosen, labels, target, data_dir, rules, mod_db,
                        order_catalogue, fetch_metadata, sorting_order, decided=None):
    """
    A wizard selection judged as a run judges it: its logs written as
    --selection writes them, the rules checked, and the order planned when
    krion64's data is there - with the "keep both" order the player chose in
    `decided` (load_decisions' dict). Yields (settings, analysis, ruleset, plan).
    """
    data_dir = data_dir or datasync.default_data_dir()
    cached = datasync.data_paths(data_dir)
    rules = list(rules) or list(cached.rules)
    mod_db = mod_db or cached.mod_db
    order_catalogue = order_catalogue or cached.order_catalogue
    index = _order_index(data_dir, order_catalogue)
    # before anything reads them: a presumed tp2 name is the real one, or said
    chosen, labels, _unsettled = _realigned(
        target, chosen, labels, _presumed_tp2s(mod_db, order_catalogue))
    selection = _wizard_selection(game, chosen, labels, index)
    with tempfile.TemporaryDirectory(prefix="iemod-selection-") as work:
        logs = []
        for log in selection.weidu_logs():
            path = os.path.join(work, log.name)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(log.text)
            logs.append(f"{path}:{log.game}")
        settings = Settings(weidu_log=logs, rules=rules, mod_db=mod_db,
                            order_catalogue=order_catalogue, quiet=True,
                            target=target or os.path.join(work, "Mods"),
                            data_dir=data_dir, fetch_metadata=fetch_metadata,
                            sorting_order=sorting_order,
                            catalogue=[cached.catalogue] if cached.catalogue else [],
                            eet_sequence=cached.eet_sequence)
        installed = parse_weidu_files([split_log_spec(spec) for spec in logs])
        analysis = _check_rules(settings, installed, _Silent())
        ruleset = RuleSet() if analysis.ruleset is None else analysis.ruleset
        plan = None
        if index is not None and logs:
            unread: list[str] = []
            sequence = bws_sequence(_eet_sequences(settings, unread))
            kinds, roles = _kind_hints(settings), _log_roles(logs)
            decisions = (Decisions(dict(decided["choose"]), dict(decided["accept"]))
                         if decided else None)
            plan, ruleset = _plan_with_decided_order(
                lambda rule_set: plan_order(roles, index, rule_set, analysis.context,
                                            kinds=kinds, sequence=sequence),
                ruleset, analysis.context, decisions)
            plan.warnings.extend(unread)
        yield settings, analysis, ruleset, plan


INSTALL_ORDER_FILE = "install-order.txt"
_PHASE_TITLES = {EET_LOG: "EET", PRE_EET_LOG: "BG:EE before the conversion"}


def selection_plan(game: str, chosen: Sequence[tuple[str, int]],
                   labels: dict | None = None, folder: str | None = None,
                   target: str | None = None, data_dir: str | None = None,
                   rules: Sequence[str] = (), mod_db: str | None = None,
                   order_catalogue: str | None = None,
                   fetch_metadata: bool = False) -> dict:
    """
    The install order of a wizard selection (M3 phase 3, ADR-0038), planned
    as a run with --selection --plan-order plans it. `folder`/install-order.txt,
    the order the player set by hand, is applied as --sorting-order applies it
    (ADR-0037): on top of the rules, and a contradiction is reported.

    Returns {"phases": [{"role", "title", "units": [{"node", "name", "tp2",
    "category", "components": [[tp2, number, label]], "constrained", "after",
    "placed_by",
    "placed_from",
    "no_place", "moved", "flagged"}]}], "cycles": [[names]], "rule_cycles": those
    the rules make without the order set by hand, "violations": [text], "planned",
    "custom": whether install-order.txt is in use}.
    """
    order_file = os.path.join(folder, INSTALL_ORDER_FILE) if folder else None
    custom = bool(order_file and os.path.isfile(order_file))
    return _selection_plan(game, chosen, labels, folder, order_file if custom else None,
                           target, data_dir, rules, mod_db, order_catalogue,
                           fetch_metadata)[0]


def selection_refusals(game: str, chosen: Sequence[tuple[str, int]],
                       labels: dict | None = None, folder: str | None = None,
                       target: str | None = None, data_dir: str | None = None,
                       rules: Sequence[str] = (), mod_db: str | None = None,
                       order_catalogue: str | None = None,
                       fetch_metadata: bool = False) -> dict:
    """
    What WeiDU would leave out of a wizard selection's install, by the tp2s of
    the mods already here, in the order it would be planned; nothing is
    written (ADR-0092). {"refused": [{"log", "mod", "component", "name",
    "reason", "where": the game, for a mod chosen on both of an EET build, else
    "", "chosen": [[tp2, number]], that game's copy}], "advised": the same, of those it
    tries though their author does not offer them there, "not_known": the same,
    of those WeiDU decides when it gets there (a file, a variable), "stops": the
    same, of those that end the install with an error: BG:EE components EET does
    not import, a number the mod does not have or offers no more. They are counted
    as installed for the rest: what falls when they are taken out is not in
    "refused" but in "then_refused": {"stops" or "advised": the same, of those
    refused once these are out}, "not_checked": [[tp2, number]] whose mod is not
    here, "checked": of how many the answer is known, refused or not, "problem":
    why nothing could be checked, or None}. All empty with no order data to plan by.

    With a project `folder`, also (ADR-0093): "patch": "2.7" when a game of it is
    at that; "unfit": the same shape, of those whose copy shows that they cannot
    run on it, each with "game", "patch", "version", "source", "works_from",
    "note" (why no version works in that game folder, or "") and
    "kept": the player wants it all the same; "taken_out": those the program took
    out and are not chosen, {"tp2", "component", "game", "mod", "why", "version",
    "source", "works_from", "note", "back": its number in the copy here, None when that
    has no such component, "fits_now": whether that copy is shown to work};
    "notes_problem": why what was taken out cannot be read. Then, and when
    take_out fails, nothing may be taken out.
    """
    order_file = os.path.join(folder, INSTALL_ORDER_FILE) if folder else None
    with _selection_analysis(game, chosen, labels, target or (
            project_settings(folder).target if folder else None), data_dir, rules, mod_db,
            order_catalogue, fetch_metadata,
            order_file if order_file and os.path.isfile(order_file) else None,
            load_decisions(folder) if folder else None) as (settings, analysis, _ruleset, plan):
        return _refusals(plan, analysis, settings, chosen, folder)


def _simulated(plan, constraints, games, without: Iterable[Refusal] = ()) -> SimulationResult:
    """The plan walked as WeiDU will run it, `without` some of its components."""
    gone = {(item.log, item.mod, item.component) for item in without}
    return simulate_install(
        {role: [step for step in steps_of(units) if (role, *step) not in gone]
         for role, units in plan.logs.items()},
        constraints.by_mod, games=games, eet_rules=constraints.eet)


def _write_why(plan_dir: str, plan, ruleset, context, constraints, simulation, decided: dict,
               own_order: bool = False, languages: Sequence[str] = (),
               hidden: Sequence[str] | None = None, patch: Sequence[str] = ()) -> str | None:
    """why.txt beside the planned logs (why.render); None when it cannot be
    written: the plan stands without it."""
    path = os.path.join(plan_dir, reasons.FILE)
    try:
        write_text(path, _why(plan, ruleset or RuleSet(), context, constraints, simulation, decided,
                              own_order, languages, hidden, patch))
    except Exception:
        _LOG.warning("%s cannot be written", reasons.FILE, exc_info=True)
        with contextlib.suppress(OSError):
            os.remove(path)                     # an earlier plan's says nothing of this one
        return None
    return path


def _why(plan, ruleset, context, constraints, simulation, decided, own_order, languages,
         hidden, patch) -> str:
    findings = {f.id: f for f in build_conflict_report(
        plan.installs(), ruleset, context, plan).findings} if (
            decided["choose"] or decided["accept"]) else {}

    def named(finding_id: str) -> str:
        found = findings.get(finding_id)
        return (f"{finding_id}, {found.left.describe(3)}"
                + (f" vs {found.right.describe(3)}" if found.right else "") if found
                else f"{finding_id}, which this plan no longer has")
    choices = ["your own order (install-order.txt) is used, over every source"] if own_order else []
    for finding_id, option_id in sorted(decided["choose"].items()):
        found = findings.get(finding_id)
        options = [*found.options, *found.withdrawn()] if found else []
        what = next((o.description for o in options if o.id(finding_id) == option_id), option_id)
        choices.append(f"decided: {named(finding_id)}: {what}")
    choices += [f"accepted: {named(finding_id)}: {why}"
                for finding_id, why in sorted(decided["accept"].items())]
    choices += [f"left where it is: {unit}: {held['why']}"
                for unit, held in sorted(decided["ignored_order"].items())]
    return reasons.render(
        plan, ruleset, context, when=timeline.stamp(time.time()), simulation=simulation,
        constraints=constraints.summary() if constraints.by_mod else "", choices=choices,
        languages=languages, hidden=hidden, patch=patch, plain=timeline.clean)


def _patch_said(refusals: dict) -> list[str]:
    """For why.txt: what cannot run on the game's patch, and what became of it
    (ADR-0093)."""
    out = [f"taken out by this program: {item['mod']} #{item['component']}"
           + (f", {item['version']}" if item["version"] else "")
           + f" [{item['game']}]: will not work on patch {item['patch']}: {item['why']}. "
           f"Source: {item['source']}" for item in refusals["taken_out"]]
    return out + [
        ("kept by your choice" if item["kept"] else "in the plan; installing it asks you first")
        + f": {item['mod']} #{item['component']} [{item['log']}]: {item['reason']}"
        for item in refusals["unfit"]]


def _refusals(plan, analysis, settings, chosen, folder=None) -> dict:
    """selection_refusals' answer, for a plan and what its analysis read. A
    check that fails is said, and stops neither the page nor the install."""
    out: dict = {"stops": [], "refused": [], "advised": [], "not_checked": [], "not_known": [],
                 "checked": 0, "then_refused": {}, "problem": None,
                 "unfit": [], "taken_out": [], "notes_problem": None, "patch": None}
    if plan is None:
        return out
    try:
        games = _role_folders(plan, _games_or_none(folder)) if folder else {}
        unfit = _unfit(plan, games, settings.target)
        judged = _judged_plan(plan, analysis.constraints or ModConstraints(),
                              _phase_games(settings, _log_roles(settings.weidu_log)),
                              chosen, [refusal for refusal, _more in unfit])
        for item, (_refusal, more) in zip(judged["unfit"], unfit, strict=True):
            item.update(more)
        if folder:
            judged.update(_noted(folder, judged["unfit"], chosen, settings.target))
        if any(_patch(game) == patch_unfit.NEW for _name, game in games.values()):
            judged["patch"] = patch_unfit.NEW
        return {**out, **judged}
    except Exception as exc:
        _LOG.exception("the check of what WeiDU will accept failed")
        return {**out, "problem": f"{type(exc).__name__}: {exc}"}


def _role_folders(plan, games: dict[str, str]) -> dict[str, tuple[str, str]]:
    """{the plan's log: (game, folder)} of the project's games."""
    if len(games) == 2:
        return {PRE_EET_LOG: ("BGEE", games["BGEE"]), EET_LOG: ("EET", games["EET"])}
    return {role: pair for pair in games.items() for role in plan.logs}


def _patch(game: str) -> str | None:
    """A game folder's patch; None when it is not known, or cannot be read."""
    if not game:
        return None
    try:
        return gamedir.patch_level(game)
    except OSError:
        _LOG.warning("the game's patch could not be read", exc_info=True)
        return None


def _unfit(plan, games: dict[str, tuple[str, str]], target: str) -> list[tuple[Refusal, dict]]:
    """The planned components whose copy shows that they cannot run on the
    patch of the game they are for (ADR-0093), and what to say of each."""
    out = []
    copy_of = functools.cache(install_run.unfit_copy)
    for role, units in plan.logs.items():
        name, game = games.get(role, ("", ""))
        if _patch(game) != patch_unfit.NEW:
            continue
        never = install_run.cannot_start(game)
        for unit in units:
            for path, _lang, number, _comment in unit.lines:
                row = patch_unfit.ROWS.get(patchbreaks.tp2_name(path))
                if row is None:
                    continue
                copy = copy_of(game, target, path)
                if copy is not None and number in patch_unfit.components(copy):
                    out.append((Refusal(role, unit.key, number, (
                        f"will not work on patch {patch_unfit.NEW}: {row.why}. "
                        + (never.rstrip(".") or f"{row.works_from} or later works"))), {"game": name, "patch": patch_unfit.NEW,
                                           "version": copy.version, "source": row.source,
                                           "works_from": row.works_from, "note": never}))
    return out


def _noted(folder: str, unfit: list[dict], chosen, target: str) -> dict:
    """What selection-notes.json says of them: marks those the player wants all
    the same ("kept": put back, or chosen again after they were taken out), and
    lists those that are out."""
    for item in unfit:
        item["kept"] = False
    try:
        entries = [e for e in notes.taken_out(_load_notes(folder)) if e.why == notes.PATCH]
    except ConfigError as exc:
        return {"notes_problem": str(exc)}
    now = _copy_now(folder, target)
    # each under the number it has by now: the word was on the component
    said = {((e.tp2.lower(), now(e)[1], e.install), e.patch) for e in entries}
    for item in unfit:
        item["kept"] = any(((tp2.lower(), number, item["game"]), item["patch"]) in said
                           for tp2, number in item["chosen"])
    there = {(tp2.lower(), number) for tp2, number in chosen}
    games = _games_or_none(folder)
    patch_of, never = functools.cache(_patch), functools.cache(install_run.cannot_start)
    out = []
    for entry in entries:
        row = patch_unfit.ROWS.get(patchbreaks.tp2_name(entry.tp2))
        if entry.put_back or row is None:
            continue
        game = games.get(entry.install, "")
        copy, back = now(entry)
        if (entry.tp2.lower(), back) in there:
            continue
        out.append({"tp2": entry.tp2, "component": entry.component, "game": entry.install,
                    "mod": " ".join(entry.tp2.split("/")[0].split())[:200],
                    "patch": entry.patch, "why": row.why,
                    "version": entry.version, "source": row.source,
                    "works_from": row.works_from, "back": back, "note": never(game),
                    "fits_now": (back is not None and not never(game)
                                 and patch_unfit.fits(copy, back, patch_of(game)))})
    return {"taken_out": out}


def _judged_plan(plan, constraints, games, chosen, unfit: Sequence[Refusal] = ()) -> dict:
    """What _refusals says when the check does not fail."""
    said = {(role, unit.key, number): (unit.mod_display, comment)
            for role, units in plan.logs.items() for unit in units
            for _path, _lang, number, comment in unit.lines}

    copies = {tp2_key(tp2) for tp2, _number in chosen if choices.split_bg2ee(tp2)[1]}

    def picked(log: str, mod: str, number: int) -> list[list]:
        """The chosen pairs a component of that log is: of a mod on both games
        of an EET build, that game's copy alone (ADR-0091)."""
        pairs = _covered(mod, [number], False, chosen)
        return pairs if mod not in copies else [
            pair for pair in pairs if choices.split_bg2ee(pair[0])[1] == (log == EET_LOG)] or pairs

    def shown(items: Iterable[Refusal]) -> list[dict]:
        out = []
        for item in items:
            mod, comment = said[item.log, item.mod, item.component]
            out.append({"log": item.log, "mod": mod, "key": item.mod, "component": item.component,
                        "name": comment.rsplit(" : ", 1)[0].strip(), "reason": item.reason,
                        "where": "" if item.mod not in copies else
                        "BG2:EE" if item.log == EET_LOG else "BG:EE",
                        "chosen": picked(item.log, item.mod, item.component)})
        return out

    result = _simulated(plan, constraints, games)
    stops = [*result.stops, *result.no_such]
    known = {(r.log, r.mod, r.component) for r in result.refused}
    # what each button's components would take with them
    then = {name: shown(r for r in _simulated(plan, constraints, games, taken).refused
                        if (r.log, r.mod, r.component) not in known)
            for name, taken in (("stops", stops), ("advised", result.advised),
                                ("unfit", unfit)) if taken}
    unknown = [Refusal(log, mod, number, f"it asks for {asked}")
               for log, mod, number, asked in result.not_known]
    unsure = {(r.log, r.mod, r.component) for r in (*unknown, *result.advised, *result.no_such)}
    return {"unfit": shown(unfit), "stops": shown(stops), "refused": shown(result.refused),
            "advised": shown(result.advised), "not_known": shown(unknown),
            "not_checked": [pair for role, mod, number in result.unchecked
                            for pair in picked(role, mod, number)],
            "checked": len(said) - len({*result.unchecked, *unsure}), "then_refused": then}


INSTALL_PLAN_DIR = "install-plan"


def write_install_plan(game: str, chosen: Sequence[tuple[str, int]],
                       labels: dict | None = None, folder: str = ".",
                       target: str | None = None, data_dir: str | None = None,
                       rules: Sequence[str] = (), mod_db: str | None = None,
                       order_catalogue: str | None = None,
                       fetch_metadata: bool = False,
                       hidden: Sequence[str] | None = None) -> dict:
    """
    The planned WeiDU logs the install runs (GUI-AUDIT M4 item 22c): the
    order selection_plan shows - `folder`/install-order.txt, decisions.json -
    with the project's language preference applied, written to
    `folder`/install-plan/ as `--plan-order` writes them (WeiDU-BGEE.log
    before EET, WeiDU.log), and beside them why.txt, why the plan is so
    (ADR-0086); `hidden`: the mods the language preference hides from the
    list. Logs of an earlier plan there are replaced.

    Returns {"plan_dir", "logs": [paths], "languages": [notes], "violations":
    [the order rules the plan breaks, as selection_plan words them], "cycles":
    [[names]], "refusals": what WeiDU will leave out (selection_refusals),
    "names": [[mod's key, number, mod, component's name]] of all that is
    planned} - for the player to see before installing; ConfigError when
    nothing could be planned (no order data, or nothing chosen).
    """
    order_file = os.path.join(folder, INSTALL_ORDER_FILE)
    project = load_project(folder)
    target = target or project_settings(folder).target
    cached = datasync.data_paths(data_dir or datasync.default_data_dir())
    # a presumed tp2 name never reaches a log mod_installer reads (ADR-0096)
    _chosen, _labels, unsettled = _realigned(
        target, chosen, labels, _presumed_tp2s(mod_db or cached.mod_db,
                                               order_catalogue or cached.order_catalogue))
    if unsettled:
        raise ConfigError("; ".join(unsettled))
    # never the old name on a component that is now something else
    changed = changed_components(_chosen, _labels, target, mod_db or cached.mod_db)
    wrong = [check.said(*key) for key, check in changed.items() if not check.reworded]
    if wrong:
        raise ConfigError("; ".join(wrong) + " - choose again on the mods page")
    # a rewording is kept, under the mod's name for it: never the old one
    if changed:
        chosen = _chosen
        labels = dict(_labels)
        labels.update({key: check.now for key, check in changed.items()})
    with _selection_analysis(game, chosen, labels, target, data_dir, rules, mod_db,
                             order_catalogue, fetch_metadata, order_file if os.path.isfile(order_file)
                             else None, decided := load_decisions(folder)) as (
                                 settings, analysis, ruleset, plan):
        if plan is None or not plan.logs:
            raise ConfigError("no install order could be planned: refresh the community "
                              "data, and choose at least one component")
        notes: list[str] = []
        if project["language_preference"]:
            report = apply_language_preference(plan, os.path.abspath(target),
                                               project["language_preference"])
            notes = report.render().splitlines()
        plan_dir = os.path.join(folder, INSTALL_PLAN_DIR)
        for stale in (PRE_EET_LOG, EET_LOG):
            with contextlib.suppress(FileNotFoundError):
                os.remove(os.path.join(plan_dir, stale))
        logs = plan.write(plan_dir)
        # mod_installer's EET run is given both logs: with nothing for BG:EE,
        # its own is the header alone, as installer.py writes it
        if game.upper() == "EET" and EET_LOG in plan.logs and PRE_EET_LOG not in plan.logs:
            logs.insert(0, _write_whole(plan_dir, PRE_EET_LOG, HEADER))
        violations = _sentences(plan.residual) + plan.early
        cycles = [list(c) for c in plan.cycles]
        names = [[unit.key, number, unit.mod_display, comment.rsplit(" : ", 1)[0].strip()]
                 for units in plan.logs.values() for unit in units
                 for _path, _lang, number, comment in unit.lines]
        refusals = _refusals(plan, analysis, settings, chosen, folder)
        simulation = None
        if refusals["problem"] is None:
            simulation = _simulated(plan, analysis.constraints or ModConstraints(),
                                    _phase_games(settings, _log_roles(settings.weidu_log)))
        _write_why(plan_dir, plan, ruleset, analysis.context,
                   analysis.constraints or ModConstraints(), simulation,
                   decided, own_order=os.path.isfile(order_file),
                   languages=project["language_preference"], hidden=hidden,
                   patch=_patch_said(refusals))
    return {"plan_dir": plan_dir, "logs": logs, "languages": notes,
            "violations": violations, "cycles": cycles, "refusals": refusals, "names": names}


def install_games(folder: str) -> dict[str, str]:
    """The project's game folders as start_install takes them: {"BGEE",
    "EET"} for EET (the BG2:EE folder becomes EET), else the one game."""
    project = load_project(folder)
    game = project["game"]
    if game == "EET":
        return {"BGEE": project["bgee_dir"] or "", "EET": project["bg2ee_dir"] or ""}
    if game == "BGEE":
        return {"BGEE": project["bgee_dir"] or ""}
    if game == "BG2EE":
        return {"BG2EE": project["bg2ee_dir"] or ""}
    raise ConfigError("the project names no game: choose it on the first page")


def preview_install_order(game: str, chosen: Sequence[tuple[str, int]],
                          labels: dict | None = None, folder: str | None = None,
                          phases: Sequence[Sequence[dict]] | None = None,
                          target: str | None = None, data_dir: str | None = None,
                          rules: Sequence[str] = (), mod_db: str | None = None,
                          order_catalogue: str | None = None,
                          fetch_metadata: bool = False) -> dict:
    """
    What selection_plan would give for `chosen` with `phases` as the order
    set by hand (as save_install_order takes it; None: the computed order),
    writing nothing to `folder`: a fix on the order page, previewed (M5b item
    32). Beyond selection_plan's keys, "errors": the summaries of the
    blocking findings that are not about order - what dropping a component
    can add (a mod that needs it).
    """
    with tempfile.TemporaryDirectory(prefix="iemod-preview-") as work:
        order_file = None
        if phases is not None:
            order_file = os.path.join(work, INSTALL_ORDER_FILE)
            with open(order_file, "w", encoding="utf-8") as fh:
                fh.write(_install_order_text(phases))
        result, findings = _selection_plan(game, chosen, labels, folder, order_file,
                                           target, data_dir, rules, mod_db,
                                           order_catalogue, fetch_metadata)
    result["errors"] = sorted({f["summary"] for f in findings
                               if f["kind"] != ORDER and f["severity"] == "error"
                               and not (f.get("stale_risk") or f.get("suppressed"))})
    return result


def _selection_plan(game, chosen, labels, folder, order_file, target, data_dir, rules,
                    mod_db, order_catalogue, fetch_metadata) -> tuple[dict, list[dict]]:
    """selection_plan's result with `order_file` as the order set by hand,
    and the rule pass's findings."""
    custom = order_file is not None
    decided = load_decisions(folder) if folder else None   # "keep both" orders
    with _selection_analysis(game, chosen, labels, target, data_dir, rules, mod_db,
                             order_catalogue, fetch_metadata, order_file, decided) as (
                                 _settings, analysis, _ruleset, plan):
        if plan is None:
            return ({"phases": [], "cycles": [], "rule_cycles": [], "violations": [], "planned": False,
                     "custom": custom}, analysis.findings)
        # per unit, not per mod: a split mod's other parts are neither moved
        # nor wrong because one part is (review of #74)
        moved = {(move.key, move.display) for move in plan.moved}
        names = {u.node: u.display for units in plan.logs.values() for u in units}
        phases: list[dict] = []
        for role in (PRE_EET_LOG, EET_LOG):
            units = plan.logs.get(role)
            if not units:
                continue
            title = (_PHASE_TITLES[role] if game.upper() == "EET"
                     else game.upper())
            phases.append({"role": role, "title": title, "units": [{
                "node": unit.node, "name": unit.display, "tp2": unit.tp2_file,
                "key": unit.key, "part": unit.part, "split": unit.split,
                "category": unit.slot.category if unit.slot else "",
                "components": [[path.replace("\\", "/"), number, comment]
                               for path, _lang, number, comment in unit.lines],
                "constrained": unit.node in plan.constrained,
                # the units a rule puts before it, by node: what the page
                # re-checks at once after a drop (item 31)
                "after": sorted(plan.rule_edges.get(unit.node, ())),
                # BWS-NG's sequence or its kind placed it, krion64 having
                # no place for it (items 27, 27a)
                "placed_by": unit.placed_by,
                "placed_from": unit.placed_from,
                "no_place": unit.no_place,
                "moved": (unit.key, unit.display) in moved,
                # what an order rule still finds wrong; a cycle names every
                # unit left when it was broken, so it is reported, not marked
                "flagged": bool(_broken(unit, plan.residual)),
                # the rules it breaks, as the plan words them, and every
                # order rule on it - the page's panel (item 33)
                "broken": _broken(unit, plan.residual),
                "rules": _rules_on(unit, plan, names),
            } for unit in units]})
        ignored = decided["ignored_order"] if decided else {}
        for phase in phases:
            above = ""
            for entry in phase["units"]:
                held = ignored.get(entry["node"])
                # an ignore holds while the row stays where it was and breaks
                # nothing new (item 33)
                entry["ignored"] = (
                    {"why": held["why"], "after": held["after"]}
                    if held and IgnoredOrder(entry["node"], held["after"],
                                             tuple(held["rules"]), held["why"]).holds(
                                                 above, set(entry["broken"]))
                    else None)
                above = entry["node"]
        return {"phases": phases, "cycles": [list(c) for c in plan.cycles],
                "rule_cycles": [list(c) for c in plan.rule_cycles],
                "violations": _sentences(plan.residual) + plan.early,
                "planned": True, "custom": custom}, analysis.findings


def _sentences(violations) -> list[str]:
    """What the plan breaks, each sentence once: an error and a warning on one
    pair of mods are two findings, worded alike."""
    return list(dict.fromkeys(v.summary for v in violations))


def _broken(unit, violations) -> list[str]:
    """The order rules the plan could not keep that name this unit - its
    mod, and where the violation says which, one of its components - as the
    plan words them."""
    numbers = {line[2] for line in unit.lines}
    out = []
    for violation in violations:
        for at, key in enumerate(violation.mods[:2]):
            if key != unit.key:
                continue
            named = violation.left_components if at == 0 else violation.right_components
            if (not named or numbers & set(named)) and violation.summary not in out:
                out.append(violation.summary)
    return out


def _rules_on(unit, plan, names: dict) -> list[dict]:
    """
    The order rules on `unit` (not the player's own order): each with the
    unit it must come after or before, the rule as written, where it comes
    from, and whether it names a whole mod rather than components - the
    order page's panel (M5b item 33).
    """
    out = []
    for (second, first), rules in sorted(plan.edge_rules.items()):
        if unit.node not in (second, first):
            continue
        other, must = (first, "after") if second == unit.node else (second, "before")
        for rule in rules:
            out.append({
                "node": other, "name": names.get(other, other), "must": must,
                "rule": f"{rule.left} {rule.direction} "
                        + ", ".join(str(spec) for spec in rule.right),
                "source": rule.source or rule.origin, "severity": rule.severity,
                "whole": rule.left.components is None
                or any(spec.components is None for spec in rule.right)})
    return out


def order_breaks(order: Sequence[str], before: dict) -> set[tuple[str, str]]:
    """The rule pairs an order of a phase's units breaks: (unit, the one a
    rule puts before it). `before` is each unit's `after` from selection_plan,
    by node. The order page's full check after a drop (M5b item 31)."""
    return broken_pairs(order, before)


def order_breaks_after_move(previous: set, order: Sequence[str], before: dict,
                            moved: str, followers: dict | None = None) -> set:
    """`order_breaks` after one unit moved, looking only at its own pairs;
    `followers` is order_followers(before), made once per plan."""
    return broken_after_move(previous, order, before, moved, followers)


def order_fixes(order: Sequence[str], before: dict, node: str,
                followers: dict | None = None) -> list[dict]:
    """
    The moves of the unit `node` alone that mend a rule it breaks and break
    no other (M5b item 32): {"kind": "after" or "before", "anchor": the unit
    it goes just after or before, "order": the order with the move made,
    "fixed": the pairs it mends, "left": `node`'s pairs still broken}.
    """
    return [{"kind": fix.kind, "anchor": fix.anchor, "order": list(fix.order),
             "fixed": sorted(fix.fixed), "left": sorted(fix.breaks)}
            for fix in _order_fixes(order, before, node, followers)]


def order_followers(before: dict) -> dict:
    """unit -> the units a rule puts after it (the reverse of `before`)."""
    return reverse(before)


def save_install_order(folder: str, phases: Sequence[Sequence[dict]]) -> str:
    """
    Write the order the player set by hand, `phases` being each phase's units
    (as selection_plan gives them) in the order wanted, as
    `folder`/install-order.txt: a Project Infinity Sorting Order file, which
    the CLI reads with --sorting-order and PI itself can apply.
    """
    text = _install_order_text(phases)
    # The project's ini names it first, so the command line uses it too: if
    # the ini cannot be written, no order file is left for the wizard alone.
    project = os.path.join(folder, PROJECT_FILE)
    before = _config.read_section(project, _config.SECTION).get("sorting_order")
    if before != INSTALL_ORDER_FILE:
        _config.write_values(project, {"sorting_order": INSTALL_ORDER_FILE})
    try:
        return _write_whole(folder, INSTALL_ORDER_FILE, text)
    except BaseException:
        if before != INSTALL_ORDER_FILE:     # put back what was there, if anything
            _config.write_values(project, {"sorting_order": before})
        raise


def _install_order_text(phases: Sequence[Sequence[dict]]) -> str:
    """`phases` as a Sorting Order file, refused before anything is written."""
    lines = ["// Install order set in the iemod-fetch wizard (Project Infinity",
             "// Sorting Order format). Delete this file to use the computed order."]
    # A tp2 in both installs is written with its numbers in each: `*` would
    # name it whole in both (review of #74).
    seen: dict[str, set[int]] = {}
    for index, units in enumerate(phases):
        for unit in units:
            seen.setdefault(unit["tp2"].lower(), set()).add(index)
    for units in phases:
        for unit in units:
            # A tp2 name may hold spaces (`Setup-Unofficial Item Pack.tp2`); its
            # key ignores them, so the line drops them.
            name = "".join(premeta.tp2_name(unit["tp2"]).split())
            if not normalize_key(name):
                raise ConfigError(f"cannot write {unit['tp2']!r} as a sorting order line")
            numbers = " ".join(str(c[1]) for c in unit["components"])
            whole = not unit.get("split") and len(seen[unit["tp2"].lower()]) == 1
            lines.append(f"{name} *" if whole else f"{name} {numbers}")
    text = "\n".join(lines) + "\n"
    sortorder.parse(text, source="the wizard's install order")
    return text


def reset_install_order(folder: str) -> None:
    """Forget the order set by hand: the computed one applies again."""
    project = os.path.join(folder, PROJECT_FILE)
    # First, as above; and only the wizard's own file - a path the player
    # wrote there by hand is theirs.
    if _config.read_section(project, _config.SECTION).get("sorting_order") == INSTALL_ORDER_FILE:
        _config.write_values(project, {"sorting_order": None})
    path = os.path.join(folder, INSTALL_ORDER_FILE)
    if os.path.isfile(path):
        os.unlink(path)


# Settings that name a file, read relative to the project as the command line
# reads them when run in it (target is handled on its own: it has a default).
_PROJECT_PATH_KEYS = ("manifest", "aliases", "catalogue", "rules", "mod_db", "suppress",
                      "token_file", "trusted_owners", "owner_cache", "decisions",
                      "data_dir", "eet_sequence", "releases", "json_report", "events",
                      "emit_pinned_manifest")


def project_settings(folder: str) -> Settings:
    """
    The run `iemod-fetch --config FOLDER/iemod-fetch.ini` makes when started in
    FOLDER: the project ini's values over the defaults, the target and the
    manifest read relative to the project. With no manifest in the ini, the
    community catalogue is the only download source (ADR-0039).
    """
    path = os.path.join(folder, PROJECT_FILE)
    values = _config.load_config(explicit=path).values if os.path.isfile(path) else {}
    names = {f.name for f in fields(Settings)}

    def here(value):                    # a relative path, as read in FOLDER
        if isinstance(value, list):
            return [here(v) for v in value]
        if isinstance(value, str) and value and value != "-":
            return os.path.join(folder, value)
        return value
    settings = Settings(**{key: here(value) if key in _PROJECT_PATH_KEYS else value
                           for key, value in values.items() if key in names})
    settings.target = os.path.join(folder, values.get("target") or "Mods")
    if not values.get("manifest"):
        settings.manifest = None
    return settings


def download_selection(folder: str, on_event=None, cancel=None,
                       only: Sequence[str] = (), take_newer: Sequence[str] = (),
                       supplied: Mapping[str, str] | None = None) -> dict:
    """
    Phase 4 of the wizard (ADR-0039): download, verify and extract every mod of
    `folder`/selection.json into the project's target - the run
    `iemod-fetch --config FOLDER/iemod-fetch.ini --selection
    FOLDER/selection.json` makes in FOLDER. A mod already there and verified is
    skipped, so running again resumes; `only` (mod folders) retries those.
    `take_newer` (mod folders, or ["all"] for every one offered) installs the
    newer GitHub release a run offered for each, over the copy there
    (`--take-newer`, GUI-AUDIT item 59). `supplied` ({mod folder: path}):
    the file the player saved for a mod this tool cannot download, installed
    instead of a download (item 68, ADR-0052; see supply_download).
    `on_event` receives the run's progress events (from worker threads);
    setting `cancel` stops the downloads and the unpackings.

    Returns {"records": [{"folder", "status", "detail", "url", "version",
    "bytes", "error_code", "newer"}], "cancelled": bool, "counts": {...},
    "exit_code": int}; `newer` is the offer ({"version", "installed", "repo",
    "date", "url"}) or None.
    """
    for name, value in (("only", only), ("take_newer", take_newer)):
        if isinstance(value, str):      # a name, not a list: read letter by letter
            raise ConfigError(f"{name} is a list of mod folders, not {value!r}")
    settings = _download_settings(
        folder, selection=os.path.join(folder, SELECTION_FILE), only=list(only),
        take_newer=list(take_newer))
    return _downloaded(run(settings, on_event=on_event, cancel=cancel, supplied=supplied))


def _download_settings(folder: str, **more) -> Settings:
    """A project's settings for a run that only fetches."""
    return replace(
        project_settings(folder),
        # what is wanted is said by the caller, and this is a download
        weidu_log=[], pi_list=None, bio_code=None, quiet=True,
        check_only=False, dry_run=False, list_mods=None, describe_mods=None,
        emit_selection=None, emit_bio_code=None, update_data=False,
        all_manifest_entries=False,
        # what only a plan uses: the project's game folders and languages are
        # in its ini for every run, and this run fetches, it does not plan
        plan_order=None, language_preference=None, bgee_dir=None, bg2ee_dir=None,
        decisions=None, resolve_conflicts=False, emit_installer=False, simulate=False, **more)


def _downloaded(outcome: Outcome) -> dict:
    """download_selection's answer."""
    report = outcome.report
    if report is None:                  # not reached: a download run always reports
        raise ConfigError("the download run produced no report")
    records = [{"folder": r.folder, "status": r.status.value, "detail": r.detail,
                "url": r.url, "version": r.version, "bytes": r.bytes,
                "error_code": r.error_code, "newer": r.newer,
                # what a take changed of the components (review of #192)
                "components_changed": changed_components_of(r.detail) or None,
                # what the site says of the copy's file, if not "the same" (ADR-0083)
                "update_note": r.update_note}
               for r in report.records]
    # with no catalogue to fall back on, a mod the manifest lacks is not tried
    records += [{"folder": u["folder"], "status": "manual", "detail": u["detail"],
                 "url": None, "version": None, "bytes": 0, "error_code": "unresolved",
                 "newer": None}
                for u in report.unresolved]
    counts = report.counts()
    counts["manual"] = counts.get("manual", 0) + len(report.unresolved)
    return {"records": records, "cancelled": report.cancelled,
            "counts": counts, "exit_code": outcome.exit_code,
            "releases": report.releases}


def download_mod(folder: str, mod: str, on_event=None, cancel=None,
                 supplied: str | None = None) -> dict:
    """
    Download one mod into the project in `folder`, to see what it has
    (ADR-0097): as download_selection does, for a mod that no selection need
    name - `mod` is its entry's "tp2" - or from the file the player saved,
    `supplied`. selection.json is neither read nor written, and nothing is
    chosen by it: what is not in the selection is not installed.

    Returns that mod's record, as download_selection gives it, with "try_after":
    when to ask again, in words or as a local time, when the server's limit is
    what stopped it; else None.
    """
    if not can_download_mod(mod):
        raise ConfigError(f"{mod!r} is not the name of a mod's folder")
    if supplied is not None and not os.path.isfile(supplied):
        raise ConfigError(f"{supplied} is not a file")
    result = _downloaded(run(
        _download_settings(folder, selection=None, only=[], take_newer=[]),
        on_event=on_event, cancel=cancel, wanted=[mod],
        supplied={mod: os.path.abspath(supplied)} if supplied else None))
    if len(result["records"]) != 1:
        raise ConfigError(f"{mod}: the download said nothing of it")
    record: dict = result["records"][0]
    done = record["status"] in ("ok", "skipped")
    return {**record, "try_after": None if done else _try_after(record["detail"])}


def can_download_mod(mod: str) -> bool:
    """Whether `mod` can be a folder's name, as download_mod needs: a list has
    "Charmed, I'm Sure", and a comma cannot be in one here."""
    return is_safe_component(mod) and safe_component(mod) == mod


def _try_after(detail: str) -> str | None:
    """When a server's request limit ends, by what net.py says of it."""
    if TRY_LATER in detail:                                             # gitlab.com
        return detail.partition(TRY_LATER)[2].strip().partition(";")[0]
    if "GitHub's secondary rate limit: it asks to wait" in detail:
        return "a few minutes"
    if "GitHub API rate limit exhausted" not in detail:
        return None
    found = re.search(r"\(resets (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)\)", detail)
    if found is None:
        return "an hour"
    return datetime.fromisoformat(found[1]).astimezone().strftime("%H:%M")


def supply_download(folder: str, mod_folder: str, path: str, on_event=None) -> dict:
    """
    Install the file the player saved for one mod of `folder`'s selection, from
    a page this tool cannot download from - Gibberlings3, SHS, Nexus behind
    Cloudflare, a JavaScript button (GUI-AUDIT item 68, ADR-0052). The player
    opens the page (the record's `url`), saves the file and names it here;
    nothing else is read: no folder is scanned or watched. It is held to the
    manifest's pinned sha256 when there is one, and always to what a download
    is held to - an archive, under the byte ceiling, unpacking to this mod
    with its .tp2. A copy already there is replaced and kept in .backup/.

    Returns that mod's record, as download_selection gives it.
    """
    if not os.path.isfile(path):
        raise ConfigError(f"{path} is not a file")
    result = download_selection(folder, on_event=on_event, only=[mod_folder],
                                supplied={mod_folder: os.path.abspath(path)})
    wanted = mod_folder.lower()
    records: list[dict] = result["records"]
    for record in records:
        if record["folder"].lower() == wanted:
            return record
    # the archive's own name for the mod (a renamed mod) is the only record
    if len(records) == 1:
        return records[0]
    raise ConfigError(f"{mod_folder} is not in this project's selection")


def _covered(key: str, numbers: Sequence[int], whole_mod: bool,
             chosen: Sequence[tuple[str, int]]) -> list[list[Any]]:
    """
    The chosen (tp2, number) pairs a side or an option names: the tp2 the key
    names, as the plan keys its units - `eet` is EET.tp2, not EET_end.tp2 in
    the same folder - and only when no tp2 has that key, the folder's.
    """
    by_tp2, by_folder = _keyed(tuple(chosen))
    named = by_tp2.get(key) or by_folder.get(key) or ()
    return [[tp2, number] for tp2, number in named if whole_mod or number in numbers]


def _tp2s_of(root: str, key: str) -> list[str]:
    """The tp2 files in the folders of one mod."""
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [path for name in names if choices.folder_key(name) == key
            for path in find_tp2_files(os.path.join(root, name))]


@functools.lru_cache(maxsize=4)
def _keyed(chosen: tuple) -> tuple[dict, dict]:
    """`chosen` by the tp2 and by the folder each pair names: worked out once
    for a selection, not for every side of hundreds of findings."""
    by_tp2: dict[str, list] = {}
    by_folder: dict[str, list] = {}
    for pair in dict.fromkeys(chosen):
        by_tp2.setdefault(tp2_key(pair[0]), []).append(pair)
        by_folder.setdefault(choices.folder_key(pair[0]), []).append(pair)
    return by_tp2, by_folder


def _with_needs(target: str, described: list[dict]) -> list[dict]:
    """describe_mods' answer with what each staged component needs of its own
    tp2, for the mods page: not part of --describe-mods' document."""
    root = os.path.abspath(target)
    for mod in described:
        needs = own_needs(_text_under(root, mod["tp2"]) or "", mod["tp2"])
        for component in mod.get("components") or []:
            component["requires"] = needs.get(component["number"], [])
    return described


def describe_mods(target: str = "./Mods", preferences: Sequence[str] = (),
                  only: str | None = None) -> list[dict]:
    """
    Every staged mod's components, named as WeiDU would name them (M2e); of
    one mod, by its key, with `only`.

    `target` is the --target directory; WeiDU runs from it, so a tp2's paths
    are read relative to it. `preferences` are language codes in order.
    """
    root = os.path.abspath(target)
    preferences = parse_preferences(preferences) if preferences else []
    out = []
    for path in find_tp2_files(root) if only is None else _tp2s_of(root, only):
        relative = os.path.relpath(path, root).replace(os.sep, "/")
        text = _text_under(root, relative)
        if text is None:
            continue
        entry = {"tp2": relative}
        entry.update(tra.describe(text, lambda p: _text_under(root, p),
                                  preferences, weidu_os=_WEIDU_OS, path=relative))
        out.append(entry)
    return out


# --------------------------------------------------------------- internals
def load_bio_code(path: str) -> bio.BioModlist:
    """A BIO share code from a file (the code alone, as BIO copies it)."""
    with open(path, encoding="utf-8") as fh:
        return bio.decode_share_code(fh.read(bio.MAX_CODE_CHARS + 1))


def bio_code_of(selection: Selection, base: bio.BioModlist | None = None) -> str:
    """The BIO-MODLIST-V1 code for `selection`, keeping `base`'s other fields."""
    return bio.encode_share_code(bio.modlist_from_selection(selection, base, __version__))


def _use_selection(settings, workdir: str, stream) -> bio.BioModlist | None:
    """
    Turn --selection or --bio-code into the WeiDU.log inputs every planner
    already reads.

    A selection says what a log says (ADR-0030), so it is written out as one log
    per install and passed on as `-w PATH:GAME`. The logs live only for the run.
    Returns the imported BIO payload, so an export can keep its other fields.
    """
    given = [flag for flag, value in (("--selection", settings.selection),
                                      ("--bio-code", settings.bio_code),
                                      ("--pi-list", settings.pi_list),
                                      ("--weidu-log", settings.weidu_log)) if value]
    if len(given) > 1:
        raise ConfigError(f"{' and '.join(given)} each define what is wanted: "
                          f"give one of them")
    imported = None
    if settings.bio_code:
        imported = load_bio_code(settings.bio_code)
        selection = imported.to_selection()
        for note in imported.notes() if not settings.quiet else ():
            print(f"note: {note}", file=stream)
    elif settings.selection:
        with open(settings.selection, encoding="utf-8") as fh:
            selection = parse_selection(fh.read(), source=settings.selection)
    elif settings.pi_list:
        selection = _pi_selection(settings)
    else:
        return None
    for log in selection.weidu_logs():
        path = os.path.join(workdir, log.name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(log.text)
        settings.weidu_log.append(f"{path}:{log.game}")
        settings.selection_logs.append(path)
    return imported


_LOG_LINE = re.compile(r"^~(?P<tp2>[^~]+)~\s+#\d+\s+#(?P<number>\d+)(?:\s*//(?P<label>.*))?")


def _realign_selection_logs(settings) -> None:
    """The logs written from a selection, with each tp2 as the mods folder has
    it now: a presumed name (ADR-0096) never goes into an installer script."""
    if not settings.selection_logs:
        return
    presumed = _presumed_tp2s(settings.mod_db, settings.order_catalogue)
    settings.unsettled = []
    logs: dict[str, list[str]] = {}
    rows: list[tuple[str, int, str, str, int]] = []   # file, number, name, log, line
    for path in settings.selection_logs:
        with open(path, encoding="utf-8") as fh:
            lines = logs[path] = fh.read().splitlines(keepends=True)
        for at, line in enumerate(lines):
            match = _LOG_LINE.match(line)
            if not match:
                continue
            given = match["tp2"].replace("\\", "/")
            found, problem = _real_tp2(settings.target, given, presumed)
            if problem:
                # never planned under a presumed name (ADR-0096)
                settings.unsettled.append(problem)
                lines[at] = f"// not planned, {problem}\n"
                continue
            if found != given:
                lines[at] = line.replace(f"~{match['tp2']}~", f"~{found}~", 1)
            rows.append((found, int(match["number"]), (match["label"] or "").strip(), path, at))
    changed = changed_components([(tp2, n) for tp2, n, *_ in rows],
                                 {(tp2, n): label for tp2, n, label, *_ in rows},
                                 settings.target, settings.mod_db)
    for tp2, number, label, path, at in rows:
        check = changed.get((tp2, number))
        if check is None:
            continue
        said = check.said(tp2, number)
        if check.reworded:
            print(f"warning: {said}: kept", file=sys.stderr)   # "check it" if unsure
            entry, mark, comment = logs[path][at].partition("//")    # never the path
            logs[path][at] = entry + mark + comment.replace(label, check.now)
        else:
            settings.unsettled.append(f"{said}: choose it again")
            logs[path][at] = f"// not planned, {said}: choose it again\n"
    for path, lines in logs.items():
        write_text(path, "".join(lines))
    for problem in dict.fromkeys(settings.unsettled):
        print(f"warning: {problem}", file=sys.stderr)


def _pi_selection(settings) -> Selection:
    """--pi-list PATH:GAME, resolved through the staged tp2s, then krion64's records."""
    path, game = split_log_spec(settings.pi_list)
    if not game:
        raise ConfigError("--pi-list needs the game it installs: --pi-list list.txt:EET")
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = pi.parse_pi_list(fh.read())
    target = os.path.abspath(settings.target)
    index = pi.index_from_described(describe_mods(target) if os.path.isdir(target) else [])
    krion = os.path.join(settings.order_catalogue, "mods") if settings.order_catalogue else None
    if krion and os.path.isdir(krion):
        pi.add_krion(index, _json_records(krion))
    selection, notes = pi.selection_from_pi(lines, game, index)
    for note in notes if not settings.quiet else ():
        print(f"[note] {note}", file=sys.stderr)
    return selection


def _json_records(directory: str):
    for name in sorted(os.listdir(directory)):
        path = os.path.join(directory, name)
        if not name.endswith(".json"):
            continue
        try:
            if os.path.getsize(path) > _MAX_TEXT_BYTES:
                continue
            with open(path, encoding="utf-8") as fh:
                record = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(record, dict):
            yield record


def _emit_bio_code(settings, imported, stream) -> None:
    """Write the run's input as a BIO share code (--emit-bio-code)."""
    if not settings.emit_bio_code:
        return
    if not settings.weidu_log:
        raise ConfigError("--emit-bio-code converts what is wanted: give --weidu-log, "
                          "--selection or --bio-code")
    code = bio_code_of(selection_of_logs(settings.weidu_log), imported)
    if settings.emit_bio_code == "-":
        stream.write(code + "\n")
        return
    with open(settings.emit_bio_code, "w", encoding="utf-8") as fh:
        fh.write(code + "\n")
    if not settings.quiet:
        print(f"  bio code    : wrote {settings.emit_bio_code}", file=stream)


def _list_mods(settings, stream) -> int:
    """What a selection screen offers: every mod any given source knows."""
    document = mods_document(list_mods(settings.manifest, settings.catalogue,
                                       settings.mod_db, settings.allow_http,
                                       settings.releases, settings.weidu_log))
    if settings.list_mods == "-":
        stream.write(document)
    else:
        with open(settings.list_mods, "w", encoding="utf-8") as fh:
            fh.write(document)
        if not settings.quiet:
            print(f"  mods        : wrote {settings.list_mods}", file=stream)
    return 0


def backups_dir(game_dir: str) -> str:
    """
    Where a game folder's backups go unless told: beside it, never in it. In a
    Flatpak, in the app's own data (ADR-0042, amendment): beside the game is
    either refused (a folder chosen through the document portal) or the
    sandbox's memory, lost when it closes (a game folder given alone).
    """
    game_dir = os.path.abspath(game_dir)
    name = os.path.basename(game_dir) or "game"
    if sandbox():
        # every game's are in one place there: two called alike are told by their path
        return os.path.join(sandbox_data(), "backups",
                            f"{name}-{backup.path_digest(game_dir)[:8]}")
    return os.path.join(os.path.dirname(game_dir), name + backup.BESIDE)


def backups_note(games: Sequence[str]) -> str:
    """What to know of where `games`' backups go, in words; "" when they are
    beside the game."""
    if not games or not sandbox():
        return ""
    app = os.environ.get("FLATPAK_ID") or "<the app's ID>"
    return (f"In this Flatpak the backups are kept in the app's own data, "
            f"{os.path.dirname(backups_dir(games[0]))}, on your disk. "
            f"`flatpak uninstall --delete-data {app}` deletes them too: copy out the ones "
            f"you want to keep first.")


def backup_game(game_dir: str, backups: str | None = None, name: str | None = None,
                on_event=None, cancel=None) -> str:
    """Back a game folder up before installing (ADR-0042); the backup's path."""
    _not_half_restored([game_dir], backups)
    advice = ("In a sandbox, only its own data and the folders it was given are on the "
              "disk: keep the backup in one of those") if sandbox() else ""
    return backup.create(game_dir, backups or backups_dir(game_dir), name=name,
                         on_progress=on_event, cancel=cancel, advice=advice)


def verify_backup(path: str) -> dict:
    return backup.verify(path)


def plan_restore(path: str, game_dir: str | None = None) -> dict:
    """What restoring would do; changes nothing."""
    return backup.plan_restore(path, game_dir or backup.read_manifest(path)["game_dir"])


def restore_backup(path: str, game_dir: str | None = None, on_event=None,
                   cancel=None) -> dict:
    """Bring a game folder back to a backup; deletes nothing (ADR-0042).
    Naming game_dir is what allows restoring into another folder than the
    one backed up."""
    folder = game_dir or backup.read_manifest(path)["game_dir"]
    result = backup.restore(path, folder, on_progress=on_event, cancel=cancel,
                            other_folder=game_dir is not None)
    # a restore cut short from another backup is over too (ADR-0078)
    backup.supersede(folder, [os.path.dirname(os.path.abspath(path)), backups_dir(folder)])
    return result


def half_restored(folders: Sequence[str], backups: str | None = None) -> list[str]:
    """Which of these game folders a restore was cut short in (ADR-0078):
    neither to be played, nor installed into, nor backed up until finished."""
    return [folder for folder in folders if folder and backup.unfinished(
        folder, [backups_dir(folder)] + ([backups] if backups else []))]


def _not_half_restored(folders: Sequence[str], backups: str | None = None) -> None:
    half = half_restored(folders, backups)
    if half:
        raise ConfigError(f"a restore of {', '.join(half)} stopped half-way: "
                          f"restore the same backup again first, to finish it - or another, "
                          f"if it is damaged; \"Restore a backup...\" in the wizard can also "
                          f"forget it")


def list_backups(game_dir: str, backups: str | None = None) -> list[dict]:
    return backup.list_backups(backups or backups_dir(game_dir))


def backup_mods(path: str) -> dict:
    """What mods a backup holds: {"components": by its WeiDU.log, "traces":
    what WeiDU and mods left in it, whatever the log says}. With neither, it is
    of the game before any mod (restoring.mods_in)."""
    return restoring.mods_in(path)


def restore_choices(games: dict[str, str]) -> dict[str, dict]:
    """The backups each of `games` ({name: folder}, install_games') can go back
    to, and the one to offer first (restoring.choices, ADR-0078)."""
    return restoring.choices(games, backups_dir)


def plan_restores(games: dict[str, str], picks: dict[str, str], on_event=None,
                  cancel=None) -> dict:
    """What bringing `games` back to `picks` ({name: backup}) would do, and
    what stops it; changes nothing (restoring.plan_games)."""
    return restoring.plan_games(games, picks, on_event, cancel)


def restore_backups(games: dict[str, str], picks: dict[str, str], on_event=None, cancel=None,
                    confirmed_closed: bool = False, planned: dict | None = None) -> dict:
    """Do it, one game after the other, deleting nothing; refused while a game
    or an installation is running (restoring.restore_games)."""
    return restoring.restore_games(games, picks, on_event, cancel, confirmed_closed, planned)


def forget_restore(games: dict[str, str], name: str, even_whole: bool = False) -> None:
    """The way out when a restore of games[name] was cut short and will not be
    finished: the mark goes, the game stays as it is. `even_whole`: also when
    its backup could finish it (restoring.forget)."""
    restoring.forget(games[name], backups_dir(games[name]), even_whole)


# What starting over moves aside: all the wizard writes in a project but the
# settings in its ini
_STARTED = {SELECTION_FILE: "the mods and components chosen",
            INSTALL_ORDER_FILE: "the order set by hand, and the line of the ini that names it",
            DECISIONS_FILE: "the decisions on conflicts and ignored rules",
            NOTES_FILE: "what the program took out of the choice, and what you put back",
            INSTALL_ANSWERS_FILE: "the answers to the mods' questions",
            INSTALL_PLAN_DIR: "the install's plan, output and results"}


def start_over_look(folder: str, programs: dict[str, str] | None = None, cancel=None) -> dict:
    """What starting the project in `folder` over would move aside, which of
    its games have mods installed, and its downloaded mods (startover.look,
    ADR-0078). Changes nothing. `programs`: {name: path} of WeiDU and
    mod_installer where the player chose them; they must stay."""
    games = _games_or_none(folder)
    return {**startover.look(folder, _STARTED, project_settings(folder).target, games,
                             _staying(games, programs), cancel), "half_restored": _half(games)}


def _half(games: dict[str, str]) -> list[str]:
    """The games a restore stopped half-way in, by name (ADR-0078)."""
    return [name for name, path in games.items() if path and half_restored([path])]


def start_over(folder: str, mods_too: bool = False,
               programs: dict[str, str] | None = None, forget_games: bool = False) -> dict:
    """Move them, the downloaded mods too if asked; the game folders, the
    languages, every other setting, the backups and the presets stay. The
    ini's lines that name a file moved (`sorting_order`, `decisions`) go with
    it: the next run would look for it. `forget_games`: the game folders'
    lines go too (ADR-0098), once the ini as it was is safe beside what is
    moved: startover.begin's answer, with "forgot" when they went."""
    games, mods = _games_or_none(folder), project_settings(folder).target
    ini = os.path.join(folder, PROJECT_FILE)
    named = _naming_moved(folder, ini)
    folders = {key: value for key, value in _ini_lines(ini).items()
               if key in ("bgee_dir", "bg2ee_dir")} if forget_games else {}
    if folders:
        half = half_restored(list(games.values()))
        if half:
            raise ConfigError(f"nothing changed: a restore of {', '.join(half)} stopped half-way, and "
                              "without the game folders it could not be finished: finish it first")
    before, copy = b"", ""

    def first(aside: str) -> None:
        nonlocal before, copy
        if not (named or folders):
            return
        with open(ini, "rb") as fh:                     # line ends and comments as they are
            before = fh.read()
        if folders:
            copy = os.path.join(aside, PROJECT_FILE)
            _keep_copy(copy, before)
        try:
            _config.write_values(ini, dict.fromkeys([*named, *folders]))
        except (OSError, ConfigError):
            _drop(copy)
            raise
    try:
        done = startover.begin(folder, _STARTED, mods if mods_too else None, games,
                               _staying(games, programs), {"the downloaded mods": mods},
                               first=first, always=bool(folders))
    except BaseException as exc:
        with contextlib.suppress(OSError), open(ini, "rb") as fh:
            if fh.read() == before:             # it was never written: nothing to put back
                before = b""
        # what could not be moved back is not named again: a run would fail on it
        back = {key: value for key, value in named.items()
                if os.path.lexists(os.path.join(folder, value))}
        try:
            if before and len(back) == len(named):
                write_text(ini, before.decode("utf-8"), newline="")
            elif before and (back or folders):
                _config.write_values(ini, {**back, **folders})
        except OSError as second:
            lines = ", ".join(f"{key} = {value}" for key, value in {**back, **folders}.items())
            raise ConfigError(f"{exc}. And {ini} could not be put back ({second}): write in it "
                              f"again {lines}") from exc
        if len(back) == len(named):             # else it has what the ini lost: it stays
            _drop(copy)
        raise
    if folders:
        done["forgot"] = True
    last = lastuse.load(folder)
    if last["patches"]:                 # they were of the choices that went
        with contextlib.suppress(OSError):
            lastuse.save(folder, last["version"], {})
    return done


def _keep_copy(path: str, data: bytes) -> None:
    """Write `data` to a new file and read it back; OSError, and no file left,
    when it is not all there."""
    try:
        with open(path, "xb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        with open(path, "rb") as fh:
            if fh.read() != data:
                raise OSError(f"{path} is not what was written")
    except OSError:
        with contextlib.suppress(OSError):
            os.remove(path)
        raise


def _drop(copy: str) -> None:
    """The copy, and its folder when nothing else is in it: nothing changed."""
    if copy:
        with contextlib.suppress(OSError):
            os.remove(copy)
            os.rmdir(os.path.dirname(copy))


WIZARD_STATE_FILE = lastuse.FILE


def project_look(folder: str) -> dict:
    """
    What the wizard says of a project it opens (ADR-0098); nothing is written.
    {"choices": whether anything was chosen, ordered, answered or planned in it,
    "mods", "components": how many are chosen, or None when that cannot be read,
    "when": the day of it, "game", "folders": {game: folder}, "version": the
    wizard's that last used it, or None, "other_version": whether that is not
    this one, "missing": [games whose folder is not there], "patches": [[game,
    then, now]] of those another patch since, "installed": {game: components in
    it}, "half_restored": [games a restore stopped half-way in], "unfinished":
    [done, total] of an install that stopped, or None,
    "at_work": an installation that runs now, or None, "folders_in": the ini
    kept aside that has the game folders, when the project's has none, or None}.
    """
    project, games = load_project(folder), _games_or_none(folder)
    there = [os.path.join(folder, name) for name in _STARTED
             if os.path.lexists(os.path.join(folder, name))]
    last = lastuse.load(folder)
    out: dict = {
        "choices": bool(there), "mods": None, "components": None, "when": "",
        "game": project["game"], "folders": games, "version": last["version"],
        "other_version": last["version"] != __version__,
        "missing": [name for name, path in games.items() if path and not os.path.isdir(path)],
        "patches": [], "installed": {}, "half_restored": [], "unfinished": None, "at_work": None,
        "folders_in": None}
    with contextlib.suppress(OSError):
        out["half_restored"] = _half(games)
    if not any(games.values()):         # forgotten, or killed while they were
        out["folders_in"] = next((path for path in startover.kept_copies(folder, PROJECT_FILE)
                                  if _names_a_game(path)), None)
    if not there:
        return out
    chosen = os.path.join(folder, SELECTION_FILE)
    days = []
    for path in [chosen] if chosen in there else there:
        with contextlib.suppress(OSError):
            days.append(os.path.getmtime(path))
    with contextlib.suppress(OSError, ValueError, OverflowError):
        out["when"] = time.strftime("%Y-%m-%d", time.localtime(max(days)))
    with contextlib.suppress(ConfigError, OSError, ValueError):
        parts = [c for install in load_selection(chosen).installs for c in install.components]
        out.update(components=len(parts),
                   mods=len({c.tp2.replace("\\", "/").split("/")[0].lower() for c in parts}))
    for name, path in games.items():
        then, now = last["patches"].get(name), _patch(path)
        if then and now and then != now:
            out["patches"].append([name, then, now])
    out["installed"] = startover.installed(games)
    out["at_work"] = startover.at_work()
    with contextlib.suppress(ConfigError, OSError):
        progress = install_progress(os.path.join(folder, INSTALL_PLAN_DIR), games)
        if progress["state"] == "partial":
            out["unfinished"] = [progress["done"], progress["total"]]
    return out


def project_used(folder: str, chosen_now: bool = False) -> None:
    """
    Write down that this version uses the project, and the patch its games are
    at. One written before stays, so that what changed since the choices were
    made goes on being said - until they are made again: `chosen_now`. A game
    that is not there now keeps what is known of it. OSError when it cannot
    be written: it asks again the next time.
    """
    then = lastuse.load(folder)["patches"]
    now = {name: patch for name, path in _games_or_none(folder).items()
           if (patch := _patch(path))}
    lastuse.save(folder, __version__, {**then, **now} if chosen_now else {**now, **then})


def hold_project(folder: str):
    """Hold the project as open in this window; None when another has it
    (lastuse.hold)."""
    return lastuse.hold(folder, os.path.join(applog.folder(), "open"))


def _ini_lines(ini: str) -> dict[str, str]:
    return {key.replace("-", "_"): value
            for key, value in _config.read_section(ini, _config.SECTION).items()}


def _names_a_game(ini: str) -> bool:
    """Whether it can be read, and has a game's folder."""
    try:
        lines = _ini_lines(ini)
    except (OSError, ValueError, ConfigError):
        return False
    return any(lines.get(key) for key in ("bgee_dir", "bg2ee_dir"))


def _naming_moved(folder: str, ini: str) -> dict[str, str]:
    """The lines of the project's ini that name a file starting over moves,
    however they are written: `sorting-order`, a whole path, other letters
    where the disk takes them for the same."""
    def same(one: str, other: str) -> bool:
        if os.path.normcase(os.path.abspath(one)) == os.path.normcase(os.path.abspath(other)):
            return True
        try:
            return os.path.samefile(one, other)
        except OSError:
            return False
    lines = _ini_lines(ini)
    return {key: lines[key] for key in ("sorting_order", "decisions")
            if lines.get(key) and any(same(os.path.join(folder, lines[key]),
                                           os.path.join(folder, name)) for name in _STARTED)}


def _staying(games: dict[str, str], programs: dict[str, str] | None) -> dict[str, str]:
    # the log is open: its folder stays, whatever else moves (ADR-0080)
    return {**(programs or {}), "the downloaded programs": default_tools_dir(),
            "the program's log": applog.folder(),
            **{f"{name}'s backups": backups_dir(path) for name, path in games.items() if path}}


def _games_or_none(folder: str) -> dict[str, str]:
    try:
        return install_games(folder)
    except ConfigError:                     # no game chosen yet
        return {}


def _backup_action(settings, stream, on_event, cancel) -> int:
    def say(line: str) -> None:
        if not settings.quiet:
            print(line, file=stream)

    actions = [flag for flag, value in (("--backup", settings.backup),
                                        ("--verify-backup", settings.verify_backup),
                                        ("--restore-backup", settings.restore_backup)) if value]
    if len(actions) > 1:
        raise ConfigError(f"{' and '.join(actions)}: one at a time")
    try:
        return _backup_step(settings, say, on_event, cancel)
    except (InterruptedError, KeyboardInterrupt):
        say("    stopped: nothing is lost; run the same command again to finish")
        return 1
    except OSError as exc:            # a full disk, a file in use: said, not a traceback
        say(f"    failed: {exc}")
        return 1


def _backup_step(settings, say, on_event, cancel) -> int:
    if settings.backup:
        path = backup_game(settings.backup, settings.backup_to, on_event=on_event,
                           cancel=cancel)
        manifest = backup.read_manifest(path)
        say(f"  backup      : {path} ({len(manifest['copied'])} files copied, "
            f"{len(manifest['inventory'])} listed)")
        if manifest["links"]:
            say(f"    not backed up: {len(manifest['links'])} links, left as they are "
                f"(first: {manifest['links'][0]})")
        return 0
    if settings.verify_backup:
        result = verify_backup(settings.verify_backup)
        say(f"  backup      : {result['files']} files, "
            + ("all as copied" if result["ok"] else "DAMAGED"))
        for problem in result["problems"]:
            say(f"    {problem}")
        return 0 if result["ok"] else 1
    check = verify_backup(settings.restore_backup)
    if not check["ok"]:              # said now, not only once --apply is given
        say(f"  restore     : {settings.restore_backup} is DAMAGED, it cannot be restored")
        for problem in check["problems"]:
            say(f"    {problem}")
        return 1
    plan = plan_restore(settings.restore_backup, settings.restore_to)
    say(f"  restore     : {plan['game_dir']} from {plan['backup']}")
    if os.path.normcase(plan["game_dir"]) != os.path.normcase(plan["backed_up_from"]):
        say(f"    note: the backup was made of {plan['backed_up_from']}")
    say(f"    put back  : {len(plan['put_back'])} files")
    say(f"    move aside: {len(plan['displace'])} files added since")
    for line in plan["cannot_restore"]:
        say(f"    cannot    : {line}")
    if plan["links"] or plan["mounts"]:
        say(f"    left alone: {len(plan['links']) + len(plan['mounts'])} links, junctions or "
            f"other drives, never entered")
    for rel in plan["blocked"][:5]:
        say(f"    blocked   : {rel} (a junction, mount or another drive is on or inside it)")
    say("    folders   : only the ones the moves leave empty, and the backup did not have, "
        "are removed")
    if plan["blocked"]:
        say("    nothing changed: remove what blocks the restore first")
        return 1
    if not settings.apply:
        say("    nothing changed: run again with --apply to restore")
        # 1 when a restore could not bring everything back, shown or done
        return 1 if plan["cannot_restore"] else 0
    result = restore_backup(settings.restore_backup, settings.restore_to,
                            on_event=on_event, cancel=cancel)
    for aside in result["displaced"]:
        say(f"    moved aside to {aside} (nothing was deleted)")
    if result["removed_folders"]:
        say(f"    removed {len(result['removed_folders'])} folders left empty")
    return 1 if result["cannot_restore"] else 0


def _describe_mods(settings, stream) -> int:
    """What a component screen shows: the staged mods' components, by name."""
    document = json.dumps({"schema_version": SCHEMA_VERSION,
                           "mods": describe_mods(settings.target,
                                                 settings.language_preference or ())},
                          indent=2, ensure_ascii=False) + "\n"
    if settings.describe_mods == "-":
        stream.write(document)
    else:
        with open(settings.describe_mods, "w", encoding="utf-8") as fh:
            fh.write(document)
        if not settings.quiet:
            print(f"  components  : wrote {settings.describe_mods}", file=stream)
    return 0


def _render_updates(settings, stream) -> None:
    """
    The update notice: installed mods some source names a newer version of.
    Silent without --releases data or a WeiDU.log; a mod whose versions cannot
    be ranked is counted, never reported as an update.
    """
    if not (settings.releases and settings.weidu_log):
        return
    mods = [m for m in list_mods(settings.manifest, settings.catalogue, settings.mod_db,
                                 settings.allow_http, settings.releases, settings.weidu_log)
            if m.installed]
    newer = [m for m in mods if m.update_available]
    unknown = sum(1 for m in mods if m.update_available is None)
    print(f"  updates     : {len(newer)} of {len(mods)} installed mods with a version "
          f"have a newer one" + (f" ({unknown} not comparable)" if unknown else ""),
          file=stream)
    for mod in newer:
        latest = mod.latest
        if latest is None:
            continue
        where = ", ".join(x for x in (latest.origin, latest.date) if x)
        print(f"    {mod.tp2:<24} {mod.installed} -> {latest.version} ({where})", file=stream)


@contextlib.contextmanager
def _event_sink(path, stream, callback=None):
    """
    The events go to `callback` and, with --events, to a file as one JSON
    object per line, flushed so a reader sees each as it happens.
    """
    if not path:
        yield callback
        return
    with contextlib.ExitStack() as stack:
        out = (stream if path == "-"
               else stack.enter_context(open(path, "w", encoding="utf-8")))

        def write(event: dict) -> None:
            out.write(json.dumps(event, sort_keys=True) + "\n")
            out.flush()
            if callback is not None:
                callback(event)
        yield write


def _emit_selection(settings, stream) -> None:
    """Write the --weidu-log input as the selection.json a UI would save."""
    if not settings.emit_selection:
        return
    if not settings.weidu_log:
        raise ConfigError("--emit-selection converts --weidu-log input: give one")
    with open(settings.emit_selection, "w", encoding="utf-8") as fh:
        fh.write(selection_to_json(selection_of_logs(settings.weidu_log)))
    if not settings.quiet:
        print(f"  selection   : wrote {settings.emit_selection}", file=stream)


@dataclass
class RuleAnalysis:
    """
    What the rule pass produced, passed explicitly to whatever needs it next.

    This used to be stashed on `_check_rules.last`, a function attribute, so the
    order planner and the conflict report could reach it. That is global mutable
    state dressed as a cache: it makes the call order load-bearing and invisible,
    it cannot be constructed in a test without calling the CLI, and mypy is right
    to refuse it. An empty instance means "no rules were loaded", which every
    consumer already handles.
    """
    ruleset: RuleSet | None = None
    context: Context | None = None
    installs: Sequence[Install] = ()
    findings: list[dict] = field(default_factory=list)
    # The staged mods' own tp2 constraints (ADR-0025): part of `ruleset` as
    # rules, and kept whole for the install simulation.
    constraints: ModConstraints | None = None

    def __bool__(self) -> bool:
        return self.ruleset is not None


def _check_rules(settings, installed, stream) -> RuleAnalysis:
    """
    Check each WeiDU log against the rule set, separately.

    One log is one game install: a mod in the BGEE log neither conflicts with
    nor orders against a mod in the EET log, so the logs are never merged for
    this.
    """
    if not settings.weidu_log:
        return RuleAnalysis()
    # A staged mod's own tp2 is a rule source in its own right - checked even
    # when no community rule set is given.
    constraints = _staged_constraints(
        settings, [(split_log_spec(spec)[0], None) for spec in settings.weidu_log])
    if settings.fetch_metadata:
        _fetch_metadata(settings, installed, stream)
    authors = _authors_order(settings, installed)
    sorting = _sorting_rules(settings, installed)
    listed = _catalogue_conflicts(settings, installed)
    if not (settings.rules or constraints.by_mod or authors or sorting or listed):
        return RuleAnalysis(constraints=constraints)
    ruleset = RuleSet.load(settings.rules) if settings.rules else RuleSet()
    ruleset.portraits = frozenset(key for key, hint in _kind_hints(settings).items()
                                  if "portraits and sound" in hint.kinds)
    # The author's own Before/After, fetched before download (ADR-0037); a staged
    # mod's own ini is read in _rule_context instead, and wins.
    for name, meta in authors.items():
        ruleset.add_metadata_order(name, meta.before, meta.after, type_=meta.type,
                                   origin=f"{name}'s own ini ({meta.source})")
    ruleset.rules.extend(sorting)
    if not settings.quiet and (authors or sorting):
        print(f"  own inis    : {len(authors)} mod(s) not staged yet give their order"
              + (f"; sorting order: {len(sorting)} rule(s)" if sorting else ""),
              file=stream)
    if constraints.by_mod:
        ruleset.rules.extend(tp2_rules(constraints))
        if not settings.quiet:
            print(f"  own tp2s    : {constraints.summary()}", file=stream)
    context = _rule_context(settings, installed, ruleset, stream)
    _add_listed_conflicts(ruleset, listed)
    installs = []
    for spec in settings.weidu_log:
        path, game = split_log_spec(spec)
        names = [os.path.basename(split_log_spec(s)[0]) for s in settings.weidu_log]
        label = os.path.basename(path)
        installs.append(Install.from_log(parse_weidu_files([(path, game)]),
                                         label=path if names.count(label) > 1 else label))
    # `rule` is the Rule object the finding drilled down from - useful in
    # process, not serialisable, and the conflict report carries it properly.
    findings = [{"id": f.id, **{k: v for k, v in vars(f).items() if k != "rule"}}
                for f in check_all(installs, ruleset, context)]
    if not settings.quiet:
        age = ""
        if ruleset.updated:
            age = f", updated {ruleset.updated}"
            if (ruleset.age_days or 0) > 180:
                age += f" — {ruleset.age_days} days old, verify before acting"
        undirected = (f", {ruleset.undirected} order-sensitive pair(s) not "
                      f"evaluated (no direction recorded)"
                      if ruleset.undirected else "")
        print(f"  rules       : {len(ruleset)} loaded{age}; "
              f"{len(findings)} finding(s){undirected}", file=stream)
    for warning in ruleset.warnings[:5]:
        print(f"[warning] {warning}", file=sys.stderr)
    return RuleAnalysis(ruleset=ruleset, context=context, installs=installs,
                        findings=findings, constraints=constraints)


def _log_roles(specs):
    """
    Decide which input log is the EET install and which is the pre-EET BG1 one.

    An EET setup is two installs, and the plan has to keep them apart. The log
    that installs the EET core IS the merged-game log; the other is the BG1:EE
    phase. `-w PATH:EET` states it outright; otherwise it is inferred from the
    log's own contents, never from the filename - `WeiDUBGEE.log`,
    `weidu-bgee.log` and `bg1.log` are all names people actually use.
    """
    roles, eet_logs = [], []
    for spec in specs:
        path, game = split_log_spec(spec)
        parsed = parse_weidu_files([(path, game)])
        role = EET_LOG if (parsed.game or "").upper() == "EET" else PRE_EET_LOG
        if role == EET_LOG:
            eet_logs.append(path)
        roles.append((path, role))

    if len(eet_logs) > 1:
        raise ConfigError(
            "two logs both look like the EET install (" + ", ".join(eet_logs) +
            "). Name the pre-EET one explicitly, e.g. -w WeiDUBGEE.log:BGEE")
    others = [path for path, role in roles if role == PRE_EET_LOG]
    if len(others) > 1:
        # The plan has one pre-EET install; two logs would be merged into it.
        raise ConfigError(
            "more than one log is not the EET install (" + ", ".join(others) +
            "). An EET plan has one BG:EE phase: give one -w PATH:BGEE and one "
            "-w PATH:EET")
    if not eet_logs and len(roles) > 1:
        raise ConfigError(
            "no log installs the EET core, so which one is the merged game is a "
            "guess. Say so explicitly: -w WeiDU.log:EET")
    return roles


def _kind_hints(settings) -> dict[str, KindHint]:
    """What lcc-docs and BWS-NG say each mod is, for placing what krion64
    does not (ADR-0041 decision 2): the same merge --list-mods shows."""
    if not (settings.catalogue or settings.mod_db):
        return {}
    mods = available_mods(None, CatalogueSet.load(settings.catalogue),
                          ModDatabase.load(settings.mod_db) if settings.mod_db else None)
    return {mod.key: KindHint(mod.kinds, mod.games, tuple(mod.kinds_by_source))
            for mod in mods if mod.kinds}


def _plan_with_decided_order(plan_once, ruleset: RuleSet, context,
                             decisions: Decisions | None):
    """
    The plan, and the rule set it was planned with: where the player chose to
    keep both sides of a conflict, one installed last (decisions.json, item
    28), that order becomes a rule and the plan is made again with it - the
    conflict ids do not depend on the order, so they still match.
    """
    plan = plan_once(ruleset)
    if decisions is None or not decisions.choose:
        return plan, ruleset
    extra = keep_both_rules(build_conflict_report(plan.installs(), ruleset, context, plan),
                            decisions)
    if not extra:
        return plan, ruleset
    ruleset = replace(ruleset, rules=[*ruleset.rules, *extra])
    return plan_once(ruleset), ruleset


def _note_unsettled(settings, written: list[str]) -> list[str]:
    """What could not be planned, said in each planned log; a log that lost
    every line is written with the header, so the reason is there to read."""
    said = "".join(f"// not written, {p}\n" for p in dict.fromkeys(settings.unsettled))
    paths = list(written)
    for log in settings.selection_logs if not paths else ():
        path = os.path.join(settings.plan_order, os.path.basename(log))
        if path not in paths:
            write_text(path, HEADER)
            paths.append(path)
    for path in paths:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(said)
    return paths


def _plan_order(settings, analysis: RuleAnalysis, stream):
    """Build the rule-compliant install order, if asked for."""
    if not getattr(settings, "plan_order", None):
        return None
    if not settings.weidu_log:
        raise ConfigError("--plan-order needs at least one --weidu-log to order")
    if not settings.order_catalogue:
        raise ConfigError(
            "--plan-order needs --order-catalogue PATH: a krion64 data directory "
            "(categories.json + mods/*.json). Without it there is no reference "
            "order to sort towards, and the tool will not invent one")

    index = OrderIndex.load(settings.order_catalogue)
    # Reuse the ruleset the checker just built: it carries the per-mod ordering
    # metadata read from installed .iemod/.ini files on top of --rules. Planning
    # against a thinner ruleset than the check uses would emit a plan the very
    # next check rejects.
    ruleset, context = analysis.ruleset, analysis.context
    if ruleset is None:
        ruleset = RuleSet.load(settings.rules) if settings.rules else RuleSet()
    specs = _log_roles(settings.weidu_log)
    # What each staged mod's own tp2 enforces (ADR-0025) is already in the rule
    # set the check built; the simulation needs the constraints themselves.
    constraints = analysis.constraints or _staged_constraints(settings, specs)
    unread: list[str] = []
    sequence = bws_sequence(_eet_sequences(settings, unread))
    kinds = _kind_hints(settings)
    decisions = None
    if settings.decisions:
        with open(settings.decisions, encoding="utf-8") as fh:
            decisions = parse_decisions(fh.read(), source=settings.decisions)
    plan, ruleset = _plan_with_decided_order(
        lambda rules: plan_order(specs, index, rules, context,
                                 include_optional=settings.include_optional,
                                 reassign_phase=settings.reassign_phase,
                                 kinds=kinds, sequence=sequence),
        ruleset, context, decisions)
    plan.warnings.extend(unread)
    for warning in unread:
        print(f"warning: {warning}", file=stream)
    games = _phase_games(settings, specs)
    unfit = _unfit_warnings(plan, settings)
    for warning in unfit:
        print(f"warning: {warning}", file=stream)
    resolution = None
    if settings.decisions or settings.resolve_conflicts:
        resolution = ResolutionResult()
        decided: set = set()
        if decisions is not None:
            # The player's answers first: a choice they made is never second-
            # guessed by the automatic resolution that follows.
            report = build_conflict_report(plan.installs(), ruleset or RuleSet(),
                                           context, plan)
            resolution.extend(apply_decisions(plan, report, decisions, ruleset, context))
            decided = decisions.findings
    if settings.resolve_conflicts and resolution is not None:
        # Judged on the PLAN's own installs, so the report's log labels are the
        # plan's roles, and re-verified by the same rules afterwards.
        report = build_conflict_report(plan.installs(), ruleset or RuleSet(),
                                       context, plan)
        resolution.extend(resolve_conflicts(plan, report, ruleset, context, skip=decided))
        if constraints.by_mod:
            resolution.extend(resolve_refusals(plan, constraints, games, ruleset, context,
                                               before_core=_before_eet_core(settings)))
            drop_settled(plan, report, resolution)          # the refusals removed too
    plan.resolution = resolution
    languages = None
    if settings.language_preference:
        languages = apply_language_preference(plan, os.path.abspath(settings.target),
                                              settings.language_preference)
    written = plan.write(settings.plan_order)
    if settings.unsettled:
        written = _note_unsettled(settings, written)
    simulation = None
    try:
        simulation = _simulated(plan, constraints, games)
    except Exception as exc:
        if settings.simulate:                   # asked for: no answer is not a yes
            raise
        _LOG.exception("the check of what WeiDU will accept failed")
        print(f"[warning] which components WeiDU will accept could not be checked: "
              f"{type(exc).__name__}: {exc}", file=sys.stderr)
    path = _write_why(
        settings.plan_order, plan, ruleset, context, constraints, simulation,
        {"choose": dict(decisions.choose), "accept": dict(decisions.accept),
         "ignored_order": {unit: {"why": i.why} for unit, i in decisions.ignored_order.items()}}
        if decisions is not None else {"choose": {}, "accept": {}, "ignored_order": {}},
        own_order=plan.sorting_order, patch=[f"in the plan: {warning}" for warning in unfit])
    if path is not None:
        written.append(path)
    if resolution is not None:
        path = os.path.join(settings.plan_order, "RESOLUTION.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(resolution.as_dict(), fh, indent=2, sort_keys=True)
            fh.write("\n")
        written.append(path)
    if not settings.quiet:
        print(f"  order plan  : {index.origin} "
              f"({len(index)} mods, {len(index.categories)} categories); "
              f"{plan.edges} ordering constraint(s)", file=stream)
        for path in written:
            print(f"                wrote {path}", file=stream)
        if resolution is not None:
            print("\n" + resolution.render(), file=stream)
        if languages is not None:
            print("\n" + languages.render(), file=stream)
    if simulation is not None:
        if settings.simulate:
            plan.simulation = simulation        # what it refuses sets the exit status too
        if not settings.quiet and (settings.simulate or simulation.refused or simulation.advised
                                   or simulation.stops or simulation.no_such):
            print("\n" + simulation.render(), file=stream)      # always said (ADR-0092)
    if bool(settings.bgee_dir) != bool(settings.bg2ee_dir) and PRE_EET_LOG in plan.logs:
        print("[warning] the game folders are not checked: an EET install needs "
              "both bgee_dir and bg2ee_dir", file=sys.stderr)
    if settings.bgee_dir and settings.bg2ee_dir:      # an EET install's two games
        plan.game_report = verify_eet(
            settings.bgee_dir, settings.bg2ee_dir,
            plan_mods={unit.key for unit in plan.logs.get(PRE_EET_LOG, [])})
        print("\n" + plan.game_report.render(), file=stream)
    if settings.emit_installer:
        _emit_installer(settings, plan, stream)
    return plan


def _staged_constraints(settings, specs):
    """The tp2 constraints of every planned mod that is already staged."""
    mods = []
    for path, _role in specs:
        parsed = parse_weidu_files([(path, None)])
        for mod in parsed.mods.values():
            for component in mod.components:
                mods.append((tp2_key(component.tp2_file), mod.folder,
                             component.tp2_file))
    target = os.path.abspath(settings.target)
    if not os.path.isdir(target):
        return ModConstraints()
    return load_constraints(target, mods)


def _unfit_warnings(plan, settings) -> list[str]:
    """What cannot run on the patch of the games the project or --bgee-dir and
    --bg2ee-dir name. Said only: the command line takes nothing out (ADR-0093)."""
    games = {name: folder for name, folder in (
        ("BGEE", settings.bgee_dir),
        ("EET" if settings.bgee_dir else "BG2EE", settings.bg2ee_dir)) if folder}
    return [f"{refusal.mod} #{refusal.component} ({refusal.log}) {refusal.reason}. "
            f"Source: {more['source']}"
            for refusal, more in _unfit(plan, _role_folders(plan, games), settings.target)]


def _phase_games(settings, specs):
    """
    Which game each planned log installs on. The pre-EET log is BGEE and the
    EET log starts as BG2EE - unless a single non-EET log names its game
    (`-w WeiDU.log:BG2EE`), which then decides.
    """
    games = {}
    for spec, (_path, role) in zip(settings.weidu_log, specs, strict=False):
        _p, game = split_log_spec(spec)
        if role == PRE_EET_LOG and game and len(specs) == 1:
            games[role] = game
    return games


def _emit_installer(settings, plan, stream) -> None:
    """Write the scripts that hand the plan to mod_installer (ADR-0022)."""
    if settings.unsettled:      # said above; a script would install less than asked
        print(f"  !! no installer written: {len(set(settings.unsettled))} mod(s) could "
              f"not be planned (see the warnings)", file=stream)
        return
    target = os.path.abspath(settings.target)
    plan_dir = os.path.abspath(settings.plan_order)
    try:
        mods_ref = os.path.relpath(target, plan_dir)
    except ValueError:            # Windows: the mods and the plan on different drives
        mods_ref = target
    texts = _game_language(settings, plan)
    installer = build_installer(plan, mods_relpath=mods_ref.replace(os.sep, "/"),
                                mods_dir=target, language=texts.code)
    written = installer.write(plan_dir)
    if settings.quiet:
        return
    print(f"\nINSTALLER ({installer.mode}: mod_installer + WeiDU; review, then run)",
          file=stream)
    for path in written:
        print(f"  wrote {path}", file=stream)
    for problem in installer.problems:
        print(f"  !! {problem}", file=stream)
    for warning in [*installer.warnings, *texts.notes]:
        print(f"   ! {warning}", file=stream)
    if texts.offered is not None:
        print(f"  the mods' texts go to {gametext.name(texts.code)}: play the game in it",
              file=stream)
    games = ("BGEE_DIR=<BGEE game> BG2EE_DIR=<BG2EE game>"
             if installer.mode == "eet" else "GAME_DIR=<game>")
    script = "install-eet" if installer.mode == "eet" else "install"
    print(f"  run on a CLEAN copy of the game(s):\n"
          f"    Linux/macOS: {games} sh {os.path.join(plan_dir, script + '.sh')}\n"
          f"    Windows    : set the same variables, then "
          f"{os.path.join(plan_dir, script + '.cmd')}", file=stream)


def _conflict_report(settings, analysis: RuleAnalysis, plan):
    """
    The component-level view: what actually fights what, and the smallest fix.

    Ordering answers "in what sequence"; this answers "and what still clashes
    once the sequence is right". Findings the plan already resolves are marked
    as such instead of being reported twice.
    """
    if analysis.ruleset is None or not analysis.installs:
        return None
    judged = _judged_installs(settings, analysis, plan is not None)
    report = build_conflict_report(judged, analysis.ruleset, analysis.context, plan)
    files = {install.label: original.label
             for install, original in zip(judged, analysis.installs, strict=False)}
    for finding in report.findings:
        if files.get(finding.log, finding.log) != finding.log:
            finding.shown_log = files[finding.log]
    report.engine_limits = _engine_limits(settings)
    resolution = getattr(plan, "resolution", None)
    if resolution is not None:
        # What the plan settled is not outstanding work: an accepted finding is
        # withheld with the player's reason, a removed side is fixed in the plan.
        accepted = {a.finding_id: a.why for a in resolution.accepted}
        removed = {r.finding_id: r for r in resolution.removed if r.finding_id}
        for finding in report.findings:
            if (finding.id not in removed and finding.id not in accepted
                    and settled_by(plan, finding, resolution.removed)):
                finding.fixed_by_plan = True
                finding.remedy = "settled by another removal of this resolution"
            if finding.id in accepted:
                finding.suppressed = f"accepted in decisions.json: {accepted[finding.id]}"
            elif finding.id in removed:
                gone = removed[finding.id]
                finding.fixed_by_plan = True
                finding.remedy = (f"{gone.mod} " + ", ".join(f"#{n}" for n in gone.components)
                                  + (" removed by your decision" if gone.by == "decision"
                                     else " removed by --resolve-conflicts"))
    if settings.conflict_report:
        report.write_json(settings.conflict_report)
    return report


def _judged_installs(settings, analysis: RuleAnalysis, by_role: bool):
    """
    The installs the conflict report judges, named as --decisions names them.

    --decisions matches findings on the plan, whose installs are named by role
    (WeiDU.log for the EET game, WeiDU-BGEE.log otherwise), and a finding's id
    includes that name. A log named anything else - every log --selection
    writes, a BG2EE `WeiDU.log` - gave the report ids no decision could match.
    The report shows each log's own file name (Finding.shown_log).
    """
    if not by_role:
        return analysis.installs
    roles = [role for _path, role in _log_roles(settings.weidu_log)]
    return [replace(install, label=role)
            for install, role in zip(analysis.installs, roles, strict=False)]


def _metadata_cache(settings) -> premeta.MetadataCache:
    return premeta.MetadataCache(_data_dir(settings))


def _authors_order(settings, installed) -> dict:
    """
    Fetched metadata inis with an order, for the planned mods NOT staged, by
    tp2 name - what the plan's units and the rules are keyed by. Only an ini
    from the repository the catalogue names today counts; with
    --no-default-data, only when this run asked for them (--fetch-metadata).
    """
    if settings.no_default_data and not settings.fetch_metadata:
        return {}
    pairs = _not_staged(settings, installed)
    cache = _metadata_cache(settings)
    out = {}
    for wanted in _metadata_wanted(settings, pairs):
        meta = cache.get(wanted)
        if meta is not None:
            out[premeta.tp2_name(wanted.tp2_file)] = meta
    return out


def _not_staged(settings, installed) -> list:
    """
    (folder, tp2 path) of every tp2 planned from a mod not staged: its ini is
    not here yet. Per tp2, not per mod - EET's folder holds EET.tp2 and
    EET_end/EET_end.tp2, and each has its own ini.
    """
    target = os.path.abspath(settings.target)
    out: list = []
    seen: set = set()
    for mod in installed.mods.values():
        if os.path.isdir(os.path.join(target, mod.folder)):
            continue
        for component in mod.components:
            path = (component.path or f"{mod.folder}/{component.tp2_file}").replace("\\", "/")
            # Two logs may spell one tp2 differently (EET/EET.tp2, eet/EET.TP2).
            if (mod.folder.lower(), path.lower()) not in seen:
                seen.add((mod.folder.lower(), path.lower()))
                out.append((mod.folder, path))
    return out


def _sorting_rules(settings, installed) -> list:
    if not settings.sorting_order:
        return []
    chosen: dict = {}
    for mod in installed.mods.values():
        for component in mod.components:
            chosen.setdefault(tp2_key(component.tp2_file), set()).add(component.index)
    return sortorder.rules(sortorder.load(settings.sorting_order), chosen)


def _metadata_wanted(settings, folders_tp2s) -> list:
    """Where each mod's ini can be fetched: lcc-docs' repository, else krion64's."""
    catalogue = CatalogueSet.load(settings.catalogue) if settings.catalogue else None
    krion: dict = {}
    if settings.order_catalogue:
        mods_dir = os.path.join(settings.order_catalogue, "mods")
        if os.path.isdir(mods_dir):
            for record in _json_records(mods_dir):
                gh = record.get("gh") if isinstance(record, dict) else None
                if (isinstance(gh, dict) and isinstance(record.get("t"), str)
                        and isinstance(gh.get("o"), str) and isinstance(gh.get("r"), str)):
                    repo = repo_from_url(f"https://github.com/{gh['o']}/{gh['r']}")
                    if repo:
                        krion.setdefault(normalize_key(record["t"]), repo)
    wanted = []
    for folder, tp2_file in folders_tp2s:
        entry = catalogue.find(folder=folder) if catalogue else None
        repo = (entry.github if entry else None) or krion.get(normalize_key(folder))
        if repo:
            wanted.append(premeta.Wanted(folder, tp2_file, repo))
    return wanted


def _fetch_metadata(settings, installed, stream) -> dict:
    cache = _metadata_cache(settings)
    # One try, a short wait: an ini is a nicety, and the wizard checks after
    # every change - offline must cost seconds, not minutes (premeta backs off).
    quick = replace(settings, retries=1, timeout=min(settings.timeout, 15))
    found, missing, problems = premeta.fetch(
        _LazyClient(quick), cache, _metadata_wanted(settings, _not_staged(settings, installed)))
    cache.save()
    if not settings.quiet:
        print(f"  mod inis    : fetched {found}, none for {missing}"
              + (f", {len(problems)} not reachable" if problems else ""), file=stream)
    for problem in problems[:5]:
        print(f"[warning] metadata ini: {problem}", file=sys.stderr)
    return {"found": found, "missing": missing, "problems": problems}


def _rule_context(settings, installed, ruleset, stream):
    """
    Gather what is needed to judge whether a rule is still current: the version
    of each installed mod, the versions the rules were built against, mods that
    ship their own ordering metadata, and any verified suppressions.
    """
    target = os.path.abspath(settings.target)
    context = Context(suppressions=load_suppressions(settings.suppress),
                      include_optional=settings.include_optional)

    if settings.mod_db:
        context.baseline = ModDatabase.load(settings.mod_db)
        if not settings.quiet:
            print(f"  mod database: {len(context.baseline)} mods "
                  f"(the versions their source knows)", file=stream)

    state = State.load(target)
    for key, entry in state.mods.items():
        if entry.get("mod_version"):
            context.installed_versions[normalize_key(key)] = entry["mod_version"]

    # Anything already on disk can be read directly, which is better than the
    # state file: it reflects what is installed now, not what we last fetched.
    for mod in installed.mods.values():
        folder_key = normalize_key(mod.folder)
        mod_dir = os.path.join(target, mod.folder)
        if not os.path.isdir(mod_dir):
            continue
        info = read_mod_tp2(mod_dir, mod.tp2_file)
        if info and info.version:
            context.installed_versions[folder_key] = info.version
        meta = find_metadata(mod_dir, mod.folder)
        if meta and (meta.has_order_hints or meta.type):
            if meta.has_order_hints:
                context.mods_with_own_ini.add(folder_key)
            ruleset.add_metadata_order(mod.folder, meta.before, meta.after,
                                       type_=meta.type)
        forge = os.path.join(mod_dir, "mod-forge.json")
        if os.path.isfile(forge) and os.path.getsize(forge) <= _MAX_TEXT_BYTES:
            # The author's own conflicts and known issues (Infinity Mod Forge's
            # format). A broken file is the author's to fix, not a reason to stop.
            try:
                own = RuleSet.load_file(forge)
            except ConfigError as exc:
                print(f"[warning] {exc}", file=sys.stderr)
            else:
                ruleset.rules.extend(own.rules)
                ruleset.notes.extend(own.notes)
    return context


def _catalogue_conflicts(settings, installed) -> list[tuple]:
    """The pairs of installed mods a catalogue lists as not working together."""
    if not settings.catalogue:
        return []
    # tp2_key, as the catalogue's records are keyed: "foo/setup-bar.tp2" is bar
    present = {normalize_key(name) for mod in installed.mods.values()
               for name in (mod.folder, *(tp2_key(c.tp2_file) for c in mod.components))}
    return CatalogueSet.load(settings.catalogue).conflicting_pairs(present)


def _add_listed_conflicts(ruleset: RuleSet, listed: list[tuple]) -> None:
    """
    Each listed pair as a warning, never more: the catalogue names whole mods
    and no reason. A pair another source already calls incompatible is left to
    it - that rule names the components, and may clear the ones installed.
    """
    known = {frozenset((rule.left.mod, spec.mod)) for rule in ruleset.rules
             if rule.kind == INCOMPATIBLE for spec in rule.right}
    for source, (left, left_name), (right, right_name) in listed:
        if frozenset((left, right)) in known:
            continue
        ruleset.rules.append(Rule(
            INCOMPATIBLE, ModSpec(left, left_name), (ModSpec(right, right_name),),
            severity="warning", origin=source,
            message=(f"{source} lists {left_name} and {right_name} as not working "
                     f"together; it names no component and gives no reason")))


def _game_language(settings, plan) -> gametext.Choice:
    """--game-language, else the first preferred language the games have, where
    their folders are given; else the first preferred, else en_US (ADR-0100)."""
    games = {name: folder for name, folder in (("BGEE", settings.bgee_dir),
                                               ("BG2EE", settings.bg2ee_dir)) if folder}
    found = gametext.choose(games, [str(one) for one in settings.language_preference or ()],
                            settings.game_language or None, imported=(games["BGEE"], None) if (
                                "BGEE" in games and EET_LOG in plan.logs
                                and not plan.logs.get(PRE_EET_LOG)) else None)
    if found.problem:
        raise ConfigError(found.problem)
    return found


def game_texts(folder: str, games: dict[str, str] | None = None,
               preference: Sequence[str] | None = None, asked: str | None = None,
               planned: bool = False) -> dict:
    """
    Which language of the project's games the mods' texts go to (ADR-0100), the
    language to play it in: {"code", "name", "offered": [{"code", "name"}] (None:
    an older game, not known), "first": the name of the one it is when none is
    chosen, "begun": an installation goes on in it, "problem": why it cannot be,
    or None, "notes"}. `games`, `preference`,
    `asked`: what is on the page, else the project's. `planned`: the plan is written,
    so what EET imports from a BG:EE it installs nothing in is looked at too.
    """
    project = load_project(folder)
    games = install_games(folder) if games is None else games
    games = {name: path for name, path in games.items() if path}
    preference = project["language_preference"] if preference is None else preference
    asked = project["game_language"] if asked is None else asked
    plan_dir = os.path.join(folder, INSTALL_PLAN_DIR)
    found = gametext.choose(
        games, preference, asked or None, install_run.texts_begun_in(plan_dir, games),
        imported=install_run.only_imported(plan_dir, games, os.path.join(
            folder, project["target"] or "Mods")) if planned else None,
        modded=[name for name, path in games.items() if gamedir.installed_components(path)])
    return {"code": found.code, "name": gametext.name(found.code), "begun": found.begun,
            "first": gametext.name(found.first), "problem": found.problem, "notes": found.notes,
            "offered": None if found.offered is None else [
                {"code": code, "name": gametext.name(code)} for code in found.offered]}


def _require_plan(settings, from_file: dict | None = None) -> None:
    """
    Flags that act on an install plan are meaningless without one. A value the
    config file gives is not refused: the wizard's project ini holds the game
    folders and languages for every run in the project, a download included
    (ADR-0039), and a BG:EE or BG2:EE project names one folder. The same flag
    typed with another value still is.
    """
    ini = from_file or {}
    given = {name: getattr(settings, name) for name in (
        "resolve_conflicts", "decisions", "emit_installer", "simulate", "bgee_dir",
        "bg2ee_dir", "language_preference")}             # as typed, before parsing

    def typed(name: str) -> bool:
        return bool(given[name]) and ini.get(name) != given[name]
    if settings.language_preference:
        settings.language_preference = parse_preferences(settings.language_preference)
    if bool(settings.bgee_dir) != bool(settings.bg2ee_dir) and \
            (typed("bgee_dir") or typed("bg2ee_dir")):
        raise ConfigError("--bgee-dir and --bg2ee-dir go together: an EET install "
                          "needs both games")
    if settings.plan_order:
        return
    for name in given:
        if typed(name):
            flag = "--" + name.replace("_", "-")
            raise ConfigError(f"{flag} works on an install plan: add "
                              f"--plan-order DIR (and --order-catalogue)")


def _engine_limits(settings) -> list:
    """
    Kits, spell states and spell slots per install: measured in the game
    folder when the log sits in one (beside chitin.key), estimated from
    krion64's counts for what the game does not hold yet.
    """
    krion = os.path.join(settings.order_catalogue, "mods") if settings.order_catalogue else None
    if not settings.weidu_log:
        return []
    records = list(_json_records(krion)) if krion and os.path.isdir(krion) else []
    reports = []
    for spec in settings.weidu_log:
        path, game = split_log_spec(spec)
        parsed = parse_weidu_files([(path, game)])
        chosen = [(tp2_key(c.tp2_file), c.index)
                  for mod in parsed.mods.values() for c in mod.components]
        eeex = any(key == "eeex" for key, _number in chosen)
        iex = ("iex", 0) in chosen
        folder = os.path.dirname(os.path.abspath(path))
        measured, installed = _measure_game(folder)
        if not records and measured is None:
            continue
        reports.append(limits.engine_limits(
            game or parsed.game or os.path.basename(path), chosen, records, eeex=eeex, iex=iex,
            measured=measured, installed=installed,
            measured_from=folder if measured is not None else None))
    return reports


def _measure_game(folder: str):
    """(Measured, the components its WeiDU.log lists), or (None, ()) if not a game."""
    if not os.path.isfile(os.path.join(folder, "chitin.key")) and \
            not any(e.lower() == "chitin.key" for e in os.listdir(folder)):
        return None, ()

    def text(resource):
        try:
            data = gamedir.read_resource(folder, resource)
        except (OSError, ValueError, struct.error, MemoryError, OverflowError):
            # a damaged key or BIFF: that table is not measured
            return None
        return None if data is None else data.decode("latin-1")
    kitlist, spell_ids = text("kitlist.2da"), text("spell.ids")
    splstate = text("splstate.ids")
    try:
        files = gamedir.spell_files(folder)
    except OSError:
        files = set()
    measured = limits.Measured(
        kits=limits.kits_in_use(kitlist) if kitlist else None,
        spell_slots=(limits.spell_slots_taken(spell_ids, text("add_spell.ids"), files)
                     if spell_ids else None),
        spell_states=limits.spell_states_in_use(splstate) if splstate else None)
    log = next((os.path.join(folder, e) for e in os.listdir(folder)
                if e.lower() == "weidu.log"), None)
    installed = []
    if log is not None:
        try:
            installed = [(tp2_key(c.tp2_file), c.index)
                         for mod in parse_weidu_files([(log, None)]).mods.values()
                         for c in mod.components]
        except (ConfigError, OSError):
            installed = []
    return measured, installed


def _analyse(settings, installed, stream):
    """Rule check, order plan and conflict report, over what is staged now."""
    if settings.selection_logs:       # what was downloaded is on disk now
        _realign_selection_logs(settings)
        installed = parse_weidu_files([split_log_spec(spec) for spec in settings.weidu_log])
    analysis = _check_rules(settings, installed, stream)
    order_plan = _plan_order(settings, analysis, stream)
    return analysis.findings, order_plan, _conflict_report(settings, analysis, order_plan)


def _run(settings, stream, config=None, on_event=None, cancel=None,
         supplied=None, wanted: Sequence[str] = ()) -> Outcome:
    if settings.list_mods:
        _list_mods(settings, stream)
        return Outcome(exit_code=0)
    if settings.describe_mods:
        _describe_mods(settings, stream)
        return Outcome(exit_code=0)
    _require_plan(settings, config.values if config is not None else {})
    _emit_selection(settings, stream)
    target = os.path.abspath(settings.target)
    _refuse_a_game_folder(target)
    if settings.manifest == DEFAULT_MANIFEST and not os.path.exists(DEFAULT_MANIFEST) \
            and settings.catalogue:
        settings.manifest = None        # the default is optional; a named file is not
    if settings.manifest:
        manifest = load_manifest(settings.manifest, allow_http=settings.allow_http)
    elif settings.catalogue:
        # No manifest (the wizard, ADR-0039): every mod is found through the
        # community catalogue - lcc-docs, from the data cache - and must still
        # prove itself by the tp2 its archive contains.
        manifest = Manifest()
    else:
        raise ConfigError("no download source: no manifest, and no lcc-docs catalogue "
                          "in the data cache (run with --update-data, or give -m)")

    if settings.weidu_log:
        installed = parse_weidu_files([split_log_spec(spec) for spec in settings.weidu_log])
        for note in installed.notes if not settings.quiet else ():
            print(f"note: {note}", file=stream)
    elif wanted:
        mods = {name.lower(): InstalledMod(name, "") for name in wanted}
        installed = ParsedLog(mods=mods, order=list(mods))
    else:
        installed = ParsedLog()
        if not settings.all_manifest_entries:
            raise ConfigError(
                "no --weidu-log given. Pass at least one WeiDU.log to define which "
                "mods are wanted, or --all-manifest-entries to fetch the whole "
                "catalogue.")

    plan = build_plan(installed, manifest, aliases=load_aliases(settings.aliases),
                      include_manifest_only=settings.all_manifest_entries or not installed.order
                      and not settings.weidu_log,
                      accept_suggestions=settings.accept_suggestions)

    if settings.only:
        named = {name.lower() for name in settings.only}
        plan.items = [i for i in plan.items if i.folder.lower() in named]
        plan.unresolved = [i for i in plan.unresolved if i.folder.lower() in named]
    supplied = {folder.lower(): path for folder, path in (supplied or {}).items()}
    if supplied:
        # a mod no source names is installed from the file the player chose
        plan.items += [i for i in plan.unresolved if i.folder.lower() in supplied]
        plan.unresolved = [i for i in plan.unresolved if i.folder.lower() not in supplied]

    if settings.check_only:
        findings, order_plan, conflict_report = _analyse(settings, installed, stream)
        report = RunReport(findings=findings)
        if not settings.quiet:
            render_summary(report, target, stream=stream)
            if order_plan is not None:
                render_plan_summary(order_plan, settings.plan_order, stream)
            if conflict_report is not None:
                render_conflict_report(conflict_report, stream,
                                       show_notes=settings.show_advisories)
                if settings.conflict_report:
                    print(f"  full report written to {settings.conflict_report}",
                          file=stream)
            _render_updates(settings, stream)
        if settings.json_report:
            report.write_json(settings.json_report)
        refused = bool(order_plan is not None and (
            (order_plan.simulation and (order_plan.simulation.refused
                                        or order_plan.simulation.stops
                                        or order_plan.simulation.no_such))
            or (order_plan.game_report and order_plan.game_report.problems)))
        return Outcome(1 if report.blocking_findings or refused else 0,
                       report, order_plan, conflict_report)

    credential = resolve_credential(token_file=settings.token_file,
                                    use_gh=not settings.no_gh_cli,
                                    use_git_credential=not settings.no_git_credential,
                                    oauth_client_id=settings.oauth_client_id)
    client = HttpClient(token=credential.token, allow_http=settings.allow_http,
                        timeout=settings.timeout, max_bytes=settings.max_bytes,
                        retries=settings.retries)
    client.etags = ETagCache(_etag_dir(settings))

    for warning in (config.warnings if config else []):
        print(f"[warning] {warning}", file=sys.stderr)

    if not settings.quiet:
        print(f"iemod-fetch {__version__}", file=stream)
        if config is not None and config.path:
            print(f"  config      : {config.path} ({len(config.values)} setting(s))",
                  file=stream)
        print(f"  catalogue   : {settings.manifest or '(none: the community catalogue)'} "
              f"({len(manifest.sources)} entries)", file=stream)
        games = sorted({m.game for m in installed.mods.values() if m.game})
        print(f"  weidu logs  : {', '.join(settings.weidu_log) or '(none)'} "
              f"({len(installed.mods)} mods, {installed.component_count} components"
              f"{'; game: ' + ', '.join(games) if games else ''})", file=stream)
        print(f"  target      : {target}", file=stream)
        print(f"  credential  : {credential.describe()}", file=stream)
        print(f"  to process  : {len(plan.items)} resolved, "
              f"{len(plan.unresolved)} unresolved", file=stream)
        if settings.dry_run:
            print("  MODE        : dry run, nothing will be written", file=stream)
        print(file=stream)

    os.makedirs(target, exist_ok=True)
    options = Options(target_dir=target, workers=settings.workers, dry_run=settings.dry_run,
                      force=settings.force, allow_exe=settings.allow_exe,
                      accept_offsite=settings.accept_offsite, refresh=settings.refresh,
                      discovery_attempts=settings.discovery_attempts,
                      take_newer=frozenset(n.lower() for n in settings.take_newer),
                      supplied=supplied)

    catalogue = CatalogueSet.load(settings.catalogue)
    if catalogue and not settings.quiet:
        print(f"  catalogues  : {len(settings.catalogue)} file(s), {len(catalogue)} mods",
              file=stream)

    org_index = None
    if not settings.no_discovery:
        owners = load_trusted_owners(settings.trusted_owners, manifest=manifest,
                                     extra=settings.trusted_owner)
        org_index = OwnerIndex(
            client=client, owners=owners,
            cache_path=settings.owner_cache or os.path.join(target, ".owner-index.json"))
        if not settings.quiet:
            print(f"  discovery   : enabled over {len(owners)} trusted owner(s)",
                  file=stream)
    with _event_sink(settings.events, stream, on_event) as sink:
        runner = Runner(client, options, stream=None if settings.quiet else stream,
                        org_index=org_index, catalogue=catalogue or None,
                        on_event=sink, cancel=cancel,
                        releases=_github_releases(settings),
                        release_cache=_release_cache(settings),
                        components_of=lambda folder, tp2: _components_of(target, folder, tp2),
                        # the tags of a repository the scan lacks (ADR-0083)
                        tagscan=TagScan(client, target, cancel=cancel))
        report = runner.run(plan)
    report.releases = _releases_said(settings, runner.release_stats)
    # Checked and planned AFTER the fetch, so the mods' own tp2s are read from
    # what this run just staged: one run takes a selection from nothing to a
    # checked plan.
    order_plan = conflict_report = None
    if not wanted:
        report.findings, order_plan, conflict_report = _analyse(settings, installed, stream)

    if not settings.quiet:
        render_summary(report, target, stream=stream)
        if order_plan is not None:
            render_plan_summary(order_plan, settings.plan_order, stream)
        if conflict_report is not None:
            render_conflict_report(conflict_report, stream,
                                   show_notes=settings.show_advisories)
            if settings.conflict_report:
                print(f"  full report written to {settings.conflict_report}",
                      file=stream)
        _render_updates(settings, stream)
        print(f"  newer releases: {report.releases['line']}", file=stream)
    if settings.emit_pinned_manifest:
        payload = build_pinned_manifest(manifest, report.records,
                                        state=runner.state.mods)
        write_pinned_manifest(settings.emit_pinned_manifest, payload)
        if not settings.quiet:
            print(f"\nPinned manifest written to {settings.emit_pinned_manifest} "
                  f"({payload['pinned_entries']} of {len(payload['mods'])} entries "
                  f"carry a sha256)", file=stream)
            if settings.dry_run:
                print("  note: --dry-run downloads nothing, so only release_tag/asset "
                      "could be pinned. Re-run without --dry-run to pin sha256.",
                      file=stream)
    if settings.json_report:
        report.write_json(settings.json_report)
        if not settings.quiet:
            print(f"\nJSON report written to {settings.json_report}", file=stream)
    return Outcome(report.exit_code(allow_manual=settings.allow_manual),
                   report, order_plan, conflict_report)
