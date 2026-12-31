"""
Turning a manifest entry into exactly one download URL - or into an honest
"I don't know, here is what I found".

ADR-0006: resolution never guesses. The legacy script mutated repository names
and, failing that, installed the first hit of a GitHub code search - a name
anyone can register. Both are removed. An unresolvable entry is reported for a
human to decide, which is slower and correct.
"""
import contextlib
import email.message
import email.utils
import logging
import fnmatch
import posixpath
import re
import sys
import urllib.error
import urllib.parse
from dataclasses import dataclass, field
from html.parser import HTMLParser

from .errors import TRY_LATER, InsecureURL, ModFetchError, NetworkError  # noqa: F401
from .manifest import ModSource
from .net import same_site
# Re-exported: these are URL facts, not networking, and live in `urls` so the
# catalogue layer can use them without importing anything that opens a socket.
from .urls import (ARCHIVE_EXT, has_archive_ext as _has_archive_ext,  # noqa: F401
                   commit_zipball, normalize_dropbox, repo_from_url, unwrap_redirect,
                   gitlab_archive, gitlab_archive_url, gitlab_named,
                   gitlab_project)
_COMMIT = re.compile(r"[0-9a-f]{40}")
_ASSET_TIERS = ((".iemod",), (".zip",), (".tar.gz", ".tgz", ".tar.bz2", ".tar.xz"),
                (".7z", ".rar"))
# The words an asset's name says its platform with: WeiDU's own convention puts
# one first (`lin-mod-v1.tar.gz`), others last (`Mod_linux.zip`) or between
# (`WeiDU-Linux-251.zip`). A name with none is platform-neutral.
_PLATFORM_WORDS = {"win": {"win", "win32", "win64", "windows", "wzp"},
                   "lin": {"lin", "linux", "linux32", "linux64"},
                   "mac": {"osx", "mac", "macos", "darwin"}}

_LOG = logging.getLogger("iemod_fetch.resolve")


def _platform_family(platform: str) -> str:
    if platform.startswith(("win", "cygwin", "msys")):
        return "win"
    if platform == "darwin":
        return "mac"
    return "lin"


def _asset_platforms(names) -> dict[str, str | None]:
    """
    Each asset name -> the platform family it says it is for, or None.

    A word at either end of the name decides. One in the middle does only when
    the release has packages for more than one platform: alone it may be the
    mod's own name (`Classic-gameplay-windows-for-BGEE.7z`).
    """
    def said(words):
        return next((family for word in words
                     for family, known in _PLATFORM_WORDS.items() if word in known), None)

    words = {name: re.split(r"[-_. +]+", re.sub(r"(\.tar)?\.\w+$", "", name.lower()))
             for name in names}
    anywhere = {name: said(w) for name, w in words.items()}
    several = len({family for family in anywhere.values() if family}) > 1
    return {name: anywhere[name] if several else said((w[0], w[-1]))
            for name, w in words.items()}


# what may stand around the words of a name without being any of them
_AROUND = re.compile(r"v?\d\w*|alpha\d*|beta\d*|rc\d*|main|master|final|release|stable")
_SYSTEMS = frozenset().union(*_PLATFORM_WORDS.values())
_SOURCE_WORDS = ("source", "sources", "src", "sourcecode")
# what a release brings beside the mod, never the mod
_BESIDE = {"manual", "manuals", "readme", "doc", "docs", "documentation", "changelog", "notes",
           "translation", "translations", "extra", "extras", "screenshot", "screenshots",
           "walkthrough", "guide"}


def _own_words(name: str) -> list[str]:
    return [word for word in re.split(r"[^a-z0-9]+", name.lower()) if word]


def _own_names(source: ModSource) -> list[str]:
    """The mod's names, without what parts their words: a repository
    `TheSource` publishes `The-Source-v1.zip`."""
    repo = (source.github or repo_from_url(source.url or "")
            or gitlab_project(source.url or "") or "").split("/")[-1]
    return [name for name in ("".join(_own_words(n or ""))
                              for n in (source.key, source.name, source.folder, repo)) if name]


def _asset_words(asset: str) -> list[str]:
    """An asset name's words, without the version or system around them."""
    words = _own_words(re.sub(r"(\.tar)?\.\w+$", "", asset.lower()))
    while words and (_AROUND.fullmatch(words[-1]) or words[-1] in _SYSTEMS):
        words.pop()
    while words and words[0] in _SYSTEMS:
        words.pop(0)
    return words


def _is_sources(asset: str, source: ModSource) -> bool:
    """
    Whether an asset is named as the mod's source code (`m-source.zip`,
    `m-src-v2.zip`, `Source code.zip`): the word ends the name, versions and
    systems aside. One that is the mod's own name (`dark-source`) is not.
    """
    words = _asset_words(asset)
    if words[-2:] == ["source", "code"]:
        words.pop()
    if not words or words[-1] not in _SOURCE_WORDS:
        return False
    name = "".join(words)
    return not any((len(words) > 1 and name in own)
                   or (own.endswith(_SOURCE_WORDS) and name.endswith(own))
                   for own in _own_names(source))


def _is_beside(asset: str, source: ModSource) -> bool:
    """Whether an asset is clearly not the mod but what goes with it: a
    manual, a translation. Not when it says it is both (`m-with-docs`), or
    the mod's own name has the word."""
    words = _asset_words(asset)
    return (not {"with", "and"} & set(words)
            and any(w in _BESIDE and not any(w in own for own in _own_names(source))
                    for w in (words[:1] + words[-1:])))


_ARCHIVE_CT = ("application/zip", "application/x-zip", "application/octet-stream",
               "application/x-7z", "application/x-rar", "application/gzip",
               "application/x-tar", "application/x-msdownload")

# A link must clear this to be downloaded unattended. A bare "/download/<slug>/"
# nav entry scores 20, which is deliberately below the bar: on a site that lists
# every mod in its sidebar, the alphabetically first one would otherwise win for
# every mod on the site.
_MIN_LINK_SCORE = 40
# A WordPress Download Manager package page (WeaselMods): the package is the
# post, and `?wpdmdl=<post id>` on the page's own URL is its file. The button
# that carries it is drawn by script, so the page's links never show it.
_WPDM_PACKAGE = re.compile(r'<body[^>]*class="[^"]*\bsingle-wpdmpro\b[^"]*\bpostid-(\d+)\b',
                           re.IGNORECASE)


def _page_slug(url: str) -> str:
    path = urllib.parse.urlsplit(url).path.rstrip("/")
    return posixpath.basename(path).lower()


def _is_sibling_page(link: str, page_url: str) -> bool:
    """
    True when `link` is another entry in the same listing as `page_url`.

    `/download/alabaster-sands/` reached from `/download/shades-of-the-sword-coast/`
    is a different mod's page, not this mod's download.
    """
    link_path = urllib.parse.urlsplit(link).path.rstrip("/")
    page_path = urllib.parse.urlsplit(page_url).path.rstrip("/")
    if not link_path or link_path == page_path:
        return False
    return (posixpath.dirname(link_path) == posixpath.dirname(page_path)
            and posixpath.basename(link_path) != posixpath.basename(page_path))


@dataclass
class Candidate:
    url: str
    filename: str
    # release-asset | source-snapshot (of a release's tag) | branch-snapshot (of a
    # commit) | branch-head (a moving branch, never pinned) | direct | page-link
    origin: str
    version: str | None = None
    sha256: str | None = None
    offsite: bool = False
    # the repository whose release tag this source snapshot is, when the
    # release had nothing to install (GUI-AUDIT M7 item 60)
    tag_of: str | None = None


@dataclass
class Resolution:
    candidate: Candidate | None = None
    reason: str = ""
    alternatives: list[Candidate] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # the GitHub repository a landing page redirected to, for the caller to
    # resolve as such (GUI-AUDIT M7 item 55)
    github: str | None = None

    @property
    def ok(self) -> bool:
        return self.candidate is not None




_TAG_ARCHIVE = (
    re.compile(r"^https://github\.com/([^/]+/[^/]+)/archive/refs/tags/(.+)\.zip$"),
    re.compile(r"^https://gitlab\.com/(.+?)/-/archive/([^/]+)/[^/]+\.zip$"))


def tag_archive(url: str) -> tuple[str, str] | None:
    """(repository, tag) of a tag's source archive address, or None."""
    for pattern in _TAG_ARCHIVE:
        found = pattern.match(url or "")
        if found:
            return found.group(1), urllib.parse.unquote(found.group(2))
    return None


def _pinned_tag(source: ModSource) -> Resolution | None:
    """A tag's archive named by its address - a tag with no release, as
    --emit-pinned-manifest writes it (ADR-0083): taken as named, never read
    back as its repository's latest release (review of #198). Only with its
    sha256, as that manifest writes it: a bare tag address is an ordinary
    link, and gives way to `github` and to the catalogue (#194)."""
    found = tag_archive(source.url or "") if source.sha256 else None
    if not found:
        return None
    repo, tag = found
    return Resolution(candidate=Candidate(
        source.url or "", posixpath.basename(urllib.parse.urlsplit(source.url or "").path),
        origin="tag-snapshot", version=tag, sha256=source.sha256))


def _pinned_commit(source: ModSource) -> Resolution | None:
    """A branch pin: the commit's archive, taken as named, no question asked."""
    named = commit_zipball(source.url or "")
    on_gitlab = gitlab_archive(source.url or "")
    if source.release_tag or not (named or on_gitlab):
        return None
    if named:
        repo, commit = named
        filename = f"{repo.replace('/', '-')}-{commit}.zip"
    else:
        repo, commit = on_gitlab  # type: ignore[misc]
        filename = f"{repo.rsplit('/', 1)[-1]}-{commit}.zip"
    return Resolution(candidate=Candidate(
        source.url or "", filename, origin="branch-snapshot", sha256=source.sha256))


def for_another_system(url: str, platform: str | None = None) -> bool:
    """A file link whose name says it is another system's (`Mod_WIN.zip`, or
    any `.exe` off Windows): taken only when nothing else gives the mod."""
    here = _platform_family(platform or sys.platform)
    name = posixpath.basename(urllib.parse.urlparse(url).path)
    if name.lower().endswith(".exe"):
        return here != "win"
    family = _asset_platforms([name]).get(name)
    words = re.split(r"[-_. +]+", re.sub(r"(\.tar)?\.\w+$", "", name.lower()))
    # a first word is a system's prefix (`osx-EET-v15.0`) when a version
    # follows: `mac_and_cheese` is the mod's own name. A prefix with no number
    # after it (`win-mymod.zip`) reads as this system's file too: it is taken
    # in the catalogue's order, never refused
    if (family and not any(words[-1] in known for known in _PLATFORM_WORDS.values())
            and not any(char.isdigit() for word in words[1:] for char in word)):
        return False
    return family is not None and family != here


def unpinnable_branch(candidate: Candidate) -> str:
    """What to say of a copy taken from a moving branch, "" for any other."""
    if candidate.origin != "branch-head":
        return ""
    return f"could not resolve the commit of branch {candidate.version}; not pinned"


class GitHubResolver:
    """Resolves a release asset via the REST API. No name guessing, no search."""

    def __init__(self, client, allow_exe: bool = False,
                 platform: str | None = None):
        self.client = client
        self.allow_exe = allow_exe
        self.platform = _platform_family(platform or sys.platform)

    def resolve(self, source: ModSource) -> Resolution:
        pinned = _pinned_commit(source) or _pinned_tag(source)
        if pinned:
            return pinned
        repo = source.github or repo_from_url(source.url or "")
        if not repo:
            return Resolution(reason=(
                f"no GitHub repository could be determined "
                f"({'url is a profile/organisation page' if source.url else 'no url'}: "
                f"{source.url!r})"))

        if source.release_tag:
            api = f"https://api.github.com/repos/{repo}/releases/tags/{urllib.parse.quote(source.release_tag)}"
        else:
            api = f"https://api.github.com/repos/{repo}/releases/latest"

        try:
            data = self.client.get_json(api)
        except ModFetchError as exc:
            if getattr(exc, "status", None) == 404 and not source.release_tag:
                # Plenty of Infinity Engine mods never cut a GitHub release; the
                # repository IS the mod. Falling back to its default branch is
                # deterministic - it is the repo the manifest already names, not
                # a guess - so try it before giving up.
                snapshot = self._default_branch_snapshot(repo, source)
                if snapshot:
                    return snapshot
            hint = ""
            status = getattr(exc, "status", None)
            if status == 404:
                hint = (f" - {repo} has no published release"
                        f"{' tagged ' + source.release_tag if source.release_tag else 's'}"
                        f" (or the repository was renamed)")
            elif status == 401:
                hint = " - the credential was rejected; check GH_TOKEN"
            elif status == 403 and "rate limit" not in str(exc):
                # The primary quota is named by net.py from its headers; a bare
                # 403 may be GitHub's secondary limit, or a refusal - a proxy,
                # a blocked repository - which a token does not cure
                hint = (" - refused with no quota header: GitHub's secondary rate "
                        "limit (wait), or a proxy or policy blocking this "
                        "repository")
            return Resolution(reason=f"GitHub API: {exc}{hint}")

        version = data.get("tag_name")
        assets = [a for a in data.get("assets", []) if a.get("browser_download_url")]
        res = self._pick_asset(source, assets, version)
        _LOG.info("%s: %s release %s offers %s (this system: %s); chosen %s%s", source.key,
                  repo, version, _asset_platforms([str(a.get("name")) for a in assets]),
                  self.platform,
                  res.candidate.filename if res.candidate else None,
                  "" if res.ok else f" ({res.reason})")
        if res.ok:
            self._say_another_file(source, res, version)
            return res

        for key, origin in (("zipball_url", "source-snapshot"),
                            ("tarball_url", "source-snapshot")):
            if data.get(key):
                res.candidate = Candidate(
                    url=data[key], filename=f"{repo.replace('/', '-')}-{version or 'src'}.zip",
                    origin=origin, version=version, sha256=source.sha256, tag_of=repo)
                res.warnings.append(
                    f"{source.key}: release {version or '?'} publishes no archive asset; "
                    f"falling back to a source snapshot, which for many mods is NOT a "
                    f"ready-to-install package")
                self._say_another_file(source, res, version)
                return res
        res.reason = res.reason or f"release {version or '?'} of {repo} has no usable asset"
        return res

    @staticmethod
    def _say_another_file(source: ModSource, res: Resolution, version) -> None:
        """A catalogue's old link to one file: the latest release is taken, and
        it is said when that is not the file named."""
        named = source.url or ""
        if (not res.candidate or "/releases/download/" not in named
                or source.release_tag or source.asset):
            return
        if named.split("?")[0].lower() == res.candidate.url.split("?")[0].lower():
            return
        res.warnings.append(f"{source.key}: the link names {named}; the latest release "
                            f"{version} is taken instead. Pin it with \"release_tag\" "
                            f"in the manifest to have that one.")

    def branch_snapshot(self, repo: str, source: ModSource) -> tuple[Candidate, str] | None:
        """(a snapshot of `repo`'s default branch, the branch), None if GitHub
        does not say which it is. Named by the branch's commit when GitHub
        gives it, so that a pin of it can be fetched again."""
        try:
            meta = self.client.get_json(f"https://api.github.com/repos/{repo}")
        except ModFetchError:
            return None
        branch = meta.get("default_branch")
        if not branch:
            return None
        ref = urllib.parse.quote(branch)
        try:
            sha = str(self.client.get_json(
                f"https://api.github.com/repos/{repo}/commits/{ref}").get("sha") or "")
        except ModFetchError:
            sha = ""
        origin = "branch-head"
        if _COMMIT.fullmatch(sha):
            ref, origin = sha, "branch-snapshot"
        url = f"https://api.github.com/repos/{repo}/zipball/{ref}"
        return Candidate(url=url, filename=f"{repo.replace('/', '-')}-{branch}.zip",
                         origin=origin, version=branch,
                         sha256=source.sha256), branch

    def _default_branch_snapshot(self, repo: str,
                                source: ModSource) -> Resolution | None:
        """Archive of the repository's default branch, for repos with no releases."""
        found = self.branch_snapshot(repo, source)
        if not found:
            return None
        candidate, branch = found
        res = Resolution(candidate=candidate)
        res.warnings.append(
            f"{source.key}: {repo} publishes no releases; using a snapshot of its "
            f"'{branch}' branch. That is whatever is committed today: once you have a "
            f"working copy, pin it with --emit-pinned-manifest (the commit's zipball "
            f"and sha256).")
        if unpinnable_branch(candidate):
            res.warnings.append(f"{source.key}: {unpinnable_branch(candidate)}")
        return res

    def _pick_asset(self, source: ModSource, assets, version) -> Resolution:
        res = Resolution()
        if not assets:
            return Resolution(reason="release has no assets")

        names = [a["name"] for a in assets]
        if source.asset:
            # the name itself first: "Mod [EE].zip" is no pattern
            wanted = source.asset.lower()
            matched = ([a for a in assets if a["name"].lower() == wanted]
                       or [a for a in assets if fnmatch.fnmatch(a["name"].lower(), wanted)])
            if not matched:
                return Resolution(reason=f"pinned asset {source.asset!r} not in release "
                                         f"(available: {names})")
            if len(matched) > 1:
                return Resolution(
                    reason=f"pinned asset pattern {source.asset!r} is ambiguous: "
                           f"{[a['name'] for a in matched]}")
            chosen = matched[0]
            return Resolution(candidate=self._to_candidate(chosen, version, source))

        # A .iemod is the mod alone, for every platform. Then what is built for
        # this one, whatever its archive format - some mods bring a
        # native library or program (randomrolls, drunkshaders) - then a neutral
        # package, and another platform's only when there is nothing else.
        platforms = _asset_platforms(names)
        archives = _ASSET_TIERS[1:]
        here: set[str | None] = {self.platform}
        elsewhere: set[str | None] = {f for f in _PLATFORM_WORDS if f != self.platform}
        order: list[tuple[tuple[tuple[str, ...], ...], set[str | None]]] = [
            ((_ASSET_TIERS[0],), {None, self.platform}), (archives, here),
            (archives, {None}), (_ASSET_TIERS, elsewhere)]
        if self.allow_exe:
            exe = ((".exe",),)
            order += [(exe, here), (exe, {None}), (exe, elsewhere)]
        # the mod's source code only when there is no package of the mod at all:
        # its manual is not one
        sources = [a for a in assets if _is_sources(a["name"], source)]
        beside = [a for a in assets if sources and a not in sources
                  and _is_beside(a["name"], source)]
        packages = [a for a in assets if a not in sources and a not in beside]
        for among, tier, families in ((g, tier, f) for g in (packages, sources, beside)
                                      for tiers, f in order for tier in tiers):
            tier_hits = sorted((a for a in among
                                if a["name"].lower().endswith(tuple(tier))
                                and platforms[a["name"]] in families),
                               key=lambda a: (len(a["name"]), a["name"]))
            if not tier_hits:
                continue
            if among is sources:
                res.warnings.append(
                    f"{source.key}: the release has no other package of the mod, and "
                    f"{tier_hits[0]['name']!r} is named as its source code, which may not be "
                    f"ready to install")
            elif sources:
                res.warnings.append(
                    f"{source.key}: {[a['name'] for a in sources]} passed over for "
                    f"{tier_hits[0]['name']!r}: named as the mod's source code. If it is the "
                    f"mod, pin it with \"asset\" in the manifest")
            if platforms[tier_hits[0]["name"]] not in (None, self.platform):
                res.warnings.append(
                    f"{source.key}: every package of this release is for another "
                    f"platform ({[a['name'] for a in tier_hits]}); the mod's data is "
                    f"usually the same, but a program or library it brings will not run here")
            if len(tier_hits) > 1:
                res.warnings.append(
                    f"{source.key}: release has {len(tier_hits)} {tier[0]} assets "
                    f"{[a['name'] for a in tier_hits]}; picked {tier_hits[0]['name']!r}. "
                    f"Pin it with \"asset\" in the manifest to make this deterministic.")
                res.alternatives = [self._to_candidate(a, version, source)
                                    for a in tier_hits[1:]]
            res.candidate = self._to_candidate(tier_hits[0], version, source)
            return res
        return Resolution(reason=f"no installable asset among {names}"
                                 + ("" if self.allow_exe else " (.exe ignored; --allow-exe)"))

    @staticmethod
    def _to_candidate(asset, version, source) -> Candidate:
        return Candidate(url=asset["browser_download_url"], filename=asset["name"],
                         origin="release-asset", version=version, sha256=source.sha256)


class GitLabResolver(GitHubResolver):
    """
    A project on gitlab.com, by its public API, with no account (ADR-0081):
    its latest release, else its newest tag, else its default branch. A
    package uploaded to the release is chosen as a GitHub asset is; else the
    source at the commit, whose address names the commit.
    """

    def resolve_project(self, project: str, source: ModSource,
                        link: str = "") -> Resolution:
        """What `link` asks for by name is not taken: as for GitHub the latest
        is, and it is said when the two differ."""
        found = self._latest(project, source)
        named = gitlab_named(link)
        if (found.candidate and named and not source.release_tag
                and named != found.candidate.version):
            # a branch is no tag: nothing to pin it with
            pin = ("" if "/tree/" in link else
                   ' Pin it with "release_tag" in the manifest to have that one.')
            found.warnings.append(
                f"{source.key}: the link names '{named}' of {project}; the latest is "
                f"taken instead ({found.candidate.version}).{pin}")
        return found

    def _latest(self, project: str, source: ModSource) -> Resolution:
        api = f"https://gitlab.com/api/v4/projects/{urllib.parse.quote(project, safe='')}"
        pin = source.release_tag
        missed = ""                       # said when something else is taken
        try:
            if pin:
                quoted = urllib.parse.quote(pin, safe="")
                try:
                    release = self.client.get_json(f"{api}/releases/{quoted}")
                except ModFetchError as exc:
                    # a tag with no release, or releases switched off
                    if getattr(exc, "status", None) not in (403, 404) or source.asset:
                        raise
                    tag = self.client.get_json(f"{api}/repository/tags/{quoted}")
                    found = self._source(project, source, str(tag["commit"]["id"]), pin,
                                         "source-snapshot")
                    found.warnings.append(f"{source.key}: {project} has no release {pin} to "
                                          f"be had ({exc}); taking that tag's source")
                    return found
            else:
                try:
                    listed = self.client.get_json(f"{api}/releases?per_page=20")
                except ModFetchError as exc:
                    # 403 is a project with releases switched off: its tags stay
                    if getattr(exc, "status", None) not in (403, 404):
                        raise
                    listed = []
                    missed = (f"{source.key}: {project}'s releases could not be had ({exc}); "
                              f"its tags and branch are looked at instead")
                release = next((r for r in listed if not r.get("upcoming_release")), None)
            if release:
                return self._release(project, source, release)
            found = self._without_release(project, source, api)
            if missed and found.candidate:
                found.warnings.insert(0, missed)
            return found
        except ModFetchError as exc:
            hint = ""
            if getattr(exc, "status", None) == 404:
                if pin:
                    hint = f" - {project} has no release tagged {pin}"
                elif self._gone(api):
                    hint = f" - {project} is removed or private"
            return Resolution(reason=f"GitLab API: {exc}{hint}")

    def _without_release(self, project: str, source: ModSource, api: str) -> Resolution:
        """The newest tag's source, else the default branch's."""
        tags = self.client.get_json(f"{api}/repository/tags?per_page=1")
        if tags:
            return self._source(project, source, str(tags[0]["commit"]["id"]),
                                str(tags[0]["name"]), "source-snapshot")
        branch = str(self.client.get_json(api).get("default_branch") or "")
        if not branch:
            return Resolution(reason=f"GitLab: {project} has nothing to download")
        head = self.client.get_json(
            f"{api}/repository/commits/{urllib.parse.quote(branch, safe='')}")
        found = self._source(project, source, str(head.get("id")), branch, "branch-snapshot")
        found.warnings.append(
            f"{source.key}: {project} publishes no releases and no tags; using its "
            f"'{branch}' branch as it is today. Once you have a working copy, pin it "
            f"with --emit-pinned-manifest.")
        return found

    def _gone(self, api: str) -> bool:
        try:
            self.client.get_json(api)
        except ModFetchError as exc:
            return getattr(exc, "status", None) == 404
        return False

    def _release(self, project: str, source: ModSource, release: dict) -> Resolution:
        version = str(release.get("tag_name"))
        links = (release.get("assets") or {}).get("links") or []
        assets = []
        for link in links:
            url = str(link.get("direct_asset_url") or link.get("url") or "")
            # the address a direct one leads to is held to the same
            behind = str(link.get("url") or url)
            if not url.startswith("https://") or not behind.startswith("https://"):
                continue
            name = posixpath.basename(urllib.parse.urlparse(url).path)
            if not _has_archive_ext(name) and not name.lower().endswith((".exe", ".iemod")):
                name = str(link.get("name") or name)
            assets.append({"name": name, "browser_download_url": url,
                           "label": str(link.get("name") or ""), "behind": behind})
        # two links to files of one name: the link's own name tells the system
        names = [a["name"] for a in assets]
        for asset in assets:
            if names.count(asset["name"]) > 1:
                # the label last but for the extension: "fa-Source code.zip" still
                # reads as source code, "mod-Windows.zip" as Windows'
                stem = re.sub(r"(\.tar)?\.\w+$", "", asset["name"])
                asset["name"] = f"{stem}-{asset['label']}{asset['name'][len(stem):]}"
        unused = ""
        if assets:
            res = self._pick_asset(source, assets, version)
            _LOG.info("%s: %s release %s offers %s; chosen %s", source.key, project, version,
                      [a["name"] for a in assets],
                      res.candidate.filename if res.candidate else res.reason)
            if res.candidate:
                behind = next((a["behind"] for a in assets
                               if a["browser_download_url"] == res.candidate.url), "")
                hosts = [urllib.parse.urlparse(u).hostname or ""
                         for u in (res.candidate.url, behind) if u]
                host = next((h for h in hosts if h not in ("gitlab.com", "www.gitlab.com")),
                            "")
                if host:
                    res.warnings.append(f"{source.key}: {project}'s release links a file on "
                                        f"{host}, not on gitlab.com")
            if res.ok or source.asset:
                return res
            unused = f"{res.reason}"
        elif source.asset:
            return Resolution(reason=f"pinned asset {source.asset!r}: release {version} of "
                                     f"{project} has no uploaded file that can be used "
                                     f"({len(links)} link(s))")
        elif links:
            unused = f"none of its {len(links)} link(s) is an https address"
        commit = str((release.get("commit") or {}).get("id") or "")
        found = self._source(project, source, commit, version, "source-snapshot")
        if unused and found.candidate:
            found.warnings.append(f"{source.key}: {project}'s release {version} attaches "
                                  f"nothing to install ({unused}); taking its source")
        return found

    @staticmethod
    def _source(project: str, source: ModSource, commit: str, version: str,
                origin: str) -> Resolution:
        if not _COMMIT.fullmatch(commit):
            return Resolution(reason=f"GitLab: no commit for {version} of {project}")
        _LOG.info("%s: %s %s at commit %s", source.key, project, version, commit)
        return Resolution(candidate=Candidate(
            gitlab_archive_url(project, commit),
            f"{project.rsplit('/', 1)[-1]}-{commit}.zip", origin=origin, version=version,
            sha256=source.sha256))


class _LinkExtractor(HTMLParser):
    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.links = []
        self._current = None

    def handle_starttag(self, tag, attrs):
        attrs = {k.lower(): (v or "") for k, v in attrs}
        if tag == "a":
            href = attrs.get("href") or attrs.get("data-downloadurl") or attrs.get("data-url")
            if href and not href.lower().startswith(("javascript:", "mailto:", "#")):
                self._current = urllib.parse.urljoin(self.base_url, href)
                self.links.append([self._current, ""])
        elif tag == "meta" and attrs.get("http-equiv", "").lower() == "refresh":
            match = re.search(r"url=([^;]+)$", attrs.get("content", ""), re.IGNORECASE)
            if match:
                self.links.append(
                    [urllib.parse.urljoin(self.base_url, match.group(1).strip("'\" ")), "refresh"])

    def handle_data(self, data):
        if self._current and self.links and data.strip():
            self.links[-1][1] = (self.links[-1][1] + " " + data.strip())[:120]

    def handle_endtag(self, tag):
        if tag == "a":
            self._current = None




def _same_page(link: str, page_url: str) -> bool:
    """The link is the page it is on (fragment and trailing slash aside)."""
    def key(url: str) -> tuple:
        parts = urllib.parse.urlsplit(url)
        return (parts.scheme.lower(), (parts.hostname or "").lower(),
                parts.path.rstrip("/") or "/", parts.query)
    return key(link) == key(page_url)


def _said_name(headers: email.message.Message) -> str:
    """Content-Disposition's file name, "" when it says none that can be read.
    filename* before filename, where a site gives both (RFC 6266, 4.3)."""
    try:
        params = headers.get_params([], "Content-Disposition")
    except ValueError:              # filename*N with an N of thousands of digits
        return ""
    given = [value for name, value in params if name.lower() == "filename"]
    given.sort(key=lambda value: not isinstance(value, tuple))      # a tuple: RFC 2231's
    for value in given:
        with contextlib.suppress(ValueError):       # an encoding that cannot decode it
            if said := email.utils.collapse_rfc2231_value(value):
                return said
    return ""


class LandingPageResolver:
    """
    Scrapes a mod's landing page for its download link.

    Two rules make this safe enough to automate:
      * the credential is never sent here (enforced in net.HttpClient), and
      * a link is only auto-selected if it is on the same site as the page, so
        an advert or a hijacked CDN link is surfaced for review, not fetched.
    """

    def __init__(self, client, accept_offsite: bool = False, allow_exe: bool = False,
                 platform: str | None = None):
        self.platform = platform              # None: the one this runs on
        self.client = client
        self.accept_offsite = accept_offsite
        self.allow_exe = allow_exe
        self.gitlab = GitLabResolver(client, allow_exe=allow_exe, platform=platform)

    def resolve(self, source: ModSource) -> Resolution:
        url = source.url
        if not url:
            return Resolution(reason="entry has no url")

        if ("." + (urllib.parse.urlparse(url).hostname or "")).endswith(".dropbox.com"):
            direct = normalize_dropbox(url)
            return Resolution(candidate=Candidate(direct, posixpath.basename(
                urllib.parse.urlparse(direct).path) or f"{source.key}.zip",
                origin="direct", sha256=source.sha256))

        pinned = _pinned_commit(source) or _pinned_tag(source)
        if pinned:
            return pinned

        project = gitlab_project(url)
        if project:
            return self.gitlab.resolve_project(project, source, url)

        if _has_archive_ext(urllib.parse.urlparse(url).path):
            return Resolution(candidate=Candidate(
                url, posixpath.basename(urllib.parse.urlparse(url).path),
                origin="direct", sha256=source.sha256))

        try:
            with self.client.open(url) as resp:
                content_type = (resp.headers.get("Content-Type") or "").lower()
                final_url = resp.geturl()
                _LOG.info("%s: page %s -> %s (%s)", source.key, url, final_url, content_type)
                if any(ct in content_type for ct in _ARCHIVE_CT):
                    name = self._filename(resp, final_url, source)
                    return Resolution(candidate=Candidate(final_url, name, "direct",
                                                          sha256=source.sha256))
                # the same for a page that sends to the mod's project on GitLab
                moved = gitlab_project(final_url) if final_url != url else None
                if moved:
                    return self.gitlab.resolve_project(moved, source, final_url)
                led = repo_from_url(final_url) if final_url != url else None
                if led:
                    # baldurs-gate.de's `/download` answers 301 to the mod's
                    # GitHub releases page: the author's repository, named by
                    # the site, whose release the caller can take
                    return Resolution(reason=f"{url} leads to {led} on GitHub", github=led)
                if "text/html" not in content_type and content_type:
                    return Resolution(reason=f"unexpected Content-Type {content_type!r}")
                body = resp.read(4 * 1024 * 1024).decode("utf-8", errors="replace")
        except (InsecureURL, NetworkError, ModFetchError) as exc:
            return Resolution(reason=str(exc))
        except OSError as exc:
            # a page is opened once, not through the retries: gitlab.com's limit
            # on it is one to try again, like the API's
            if isinstance(exc, urllib.error.HTTPError):
                exc.close()                     # it holds the response's socket
            if (getattr(exc, "code", None) == 429
                    and urllib.parse.urlparse(url).hostname in ("gitlab.com",
                                                                "www.gitlab.com")):
                return Resolution(reason=f"{url}: gitlab.com's {TRY_LATER} a few minutes")
            return Resolution(reason=f"cannot fetch landing page: {exc}")

        found = self._from_html(source, final_url, body)
        _LOG.info("%s: from %s chosen %s", source.key, final_url,
                  found.candidate.url if found.candidate else f"nothing ({found.reason})")
        return found

    @staticmethod
    def _filename(resp, url, source) -> str:
        # quoted names and RFC 2231's filename*=UTF-8''..., by the library's own rules
        said = posixpath.basename(_said_name(resp.headers).strip())
        if said:
            return said
        return posixpath.basename(urllib.parse.urlparse(url).path) or f"{source.key}.zip"

    def _from_html(self, source, page_url, body) -> Resolution:
        package = _WPDM_PACKAGE.search(body)
        if package:
            # Measured on downloads.weaselmods.net (download-sources.yml):
            # ?wpdmdl=593 on Alabaster Sands' page answers its zip directly.
            # Like any candidate, it is installed only if it holds the tp2.
            base = urllib.parse.urlsplit(page_url)._replace(query="", fragment="")
            link = f"{urllib.parse.urlunsplit(base)}?wpdmdl={package.group(1)}"
            return Resolution(candidate=Candidate(
                link, f"{_page_slug(page_url) or source.key}.zip", origin="page-link",
                sha256=source.sha256))
        parser = _LinkExtractor(page_url)
        try:
            parser.feed(body)
        except Exception as exc:                     # HTMLParser on malformed input
            return Resolution(reason=f"could not parse landing page: {exc}")

        slug = _page_slug(page_url)
        scored = []
        for raw_link, text in parser.links:
            link = unwrap_redirect(raw_link)
            if _same_page(link, page_url):
                continue          # the page itself: downloading it gives the page
            score = self._score(link, text)
            if score <= 0:
                continue
            if same_site(link, page_url) and _is_sibling_page(link, page_url):
                continue          # another mod's page in the same listing
            if slug and slug in link.lower():
                score += 30       # this page's own slug appears in the link
            if score < _MIN_LINK_SCORE:
                continue
            scored.append((score, Candidate(
                link, posixpath.basename(urllib.parse.urlparse(link).path) or source.key,
                origin="page-link", sha256=source.sha256,
                offsite=not same_site(link, page_url))))
        if not scored:
            return Resolution(
                reason="no download link on the landing page scored high enough to "
                       "use unattended (navigation links to other mods are ignored); "
                       "open the page and pin the real URL in the manifest")

        # another system's file (Mod_WIN.zip) after this system's, whatever it scores
        scored.sort(key=lambda pair: (for_another_system(pair[1].url, self.platform),
                                      -pair[0]))
        onsite = [c for _, c in scored if not c.offsite]
        offsite = [c for _, c in scored if c.offsite]

        if onsite:
            res = Resolution(candidate=onsite[0], alternatives=onsite[1:] + offsite)
            if offsite:
                res.warnings.append(
                    f"{source.key}: ignored {len(offsite)} off-site link(s) on the page")
            return res
        if self.accept_offsite:
            res = Resolution(candidate=offsite[0], alternatives=offsite[1:])
            res.warnings.append(
                f"{source.key}: using OFF-SITE link {offsite[0].url} (--accept-offsite)")
            return res
        return Resolution(
            reason="only off-site links found; review and pin one in the manifest",
            alternatives=offsite)

    def _score(self, link: str, text: str) -> int:
        parsed = urllib.parse.urlparse(link)
        path, query, blob = parsed.path.lower(), parsed.query.lower(), link.lower()
        if path.endswith(".exe") and not self.allow_exe:
            return 0
        score = 0
        if _has_archive_ext(path):
            score += 100
        if "wpdmdl=" in query:                     # WeaselMods / WP Download Manager
            score += 90
        if "do=download" in query:                 # Invision (Gibberlings3, SHS)
            score += 80
        if re.search(r"/(download|files?|attachment)s?/", path):
            score += 20
        if "download" in (text or "").lower():
            score += 10
        if any(bad in blob for bad in ("/login", "/register", "signin", "captcha",
                                       "advert", "sponsor", "doubleclick")):
            score -= 200
        return score
