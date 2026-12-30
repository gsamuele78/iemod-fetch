"""
Is there a newer version of a mod than the one installed? (M2d)

Three sources say what the latest version of a mod is, and none is right
alone:

* krion64's `version_cache.json`: each GitHub repository's latest release tag,
  checked about once a week (its git history: a new scan each
  week, not each day). Authoritative for what was released, blind to mods that ship
  from master without tagging (UB: tag v28, while 29 is out);
* the BWS-NG mod database: the version its installer downloads;
* krion64's per-mod records: the version its site lists.

Measured against the VERSION in the tp2 at HEAD of 95 mod repositories
(docs/TESTING.md), each source alone agrees for 43-68 mods; the newest of all
three, compared with `versions.compare_published`, for 81. That is the rule
here: the latest is the newest any source names, and which source named it is
kept, so a front end can say "v14.1, GitHub release of 2026-09-10".

Where two versions cannot be ranked (`EAOB.9` against `v1_Beta260923`) the
answer is "unknown", never a guess: `update_available` is then None.
"""
import re
import urllib.parse
from dataclasses import dataclass
from collections.abc import Iterable

from .naming import plain_text
from .versions import compare_published, newer_release

_GITHUB = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", re.IGNORECASE)

# Source order: on a tie the first wins, so a GitHub release - with a date and
# a page - is what a tie is reported as.
RELEASE = "github release"


@dataclass(frozen=True)
class Release:
    tag: str
    date: str | None = None
    url: str | None = None
    archived: bool = False
    # what the scan saw of the repository (GUI-AUDIT item 51): third-party
    # text, kept as text - control characters out, cut at NOTES_MAX
    name: str | None = None
    notes: str | None = None
    pushed: str | None = None
    checked: str | None = None         # the day the scan last looked at it


NOTES_MAX = 1500                       # characters of a release's notes kept


@dataclass(frozen=True)
class Candidate:
    version: str
    origin: str
    date: str | None = None
    url: str | None = None

    def as_dict(self) -> dict:
        return {k: v for k, v in (("version", self.version), ("origin", self.origin),
                                  ("date", self.date), ("url", self.url)) if v}


def github_repo(url: str | None) -> str | None:
    """`owner/repo`, lowercased, of a GitHub URL; None for anything else."""
    match = _GITHUB.search(url or "")
    if not match:
        return None
    repo = match.group(2)
    repo = repo[:-4] if repo.lower().endswith(".git") else repo
    return f"{match.group(1)}/{repo}".lower()


def parse_release_cache(raw) -> dict[str, Release]:
    """krion64's version_cache.json: {"owner/repo": {"tag", "release_date", ...}}."""
    out: dict[str, Release] = {}
    if not isinstance(raw, dict):
        return out
    for repo, entry in raw.items():
        if not isinstance(repo, str) or not isinstance(entry, dict):
            continue
        tag = plain_text(entry.get("tag"), 100)
        if not tag:
            continue                 # a repository with no release says nothing
        out[repo.lower()] = Release(
            tag=tag,
            date=plain_text(entry.get("release_date"), 40),
            url=entry.get("release_url") or None,
            archived=entry.get("archived") is True,
            name=plain_text(entry.get("release_name"), 200),
            notes=plain_text(entry.get("body")),
            pushed=plain_text(entry.get("pushed"), 40),
            checked=plain_text(entry.get("checked"), 40))
    return out


def latest(candidates: Iterable[Candidate]) -> Candidate | None:
    """The newest candidate; on a tie or an unrankable pair, the earlier one."""
    best: Candidate | None = None
    for candidate in candidates:
        if not candidate.version:
            continue
        if best is None or compare_published(candidate.version, best.version) == 1:
            best = candidate
    return best


def update_available(installed: str | None, newest: Candidate | None) -> bool | None:
    """True / False when the versions rank; None when either is unknown."""
    if not installed or newest is None:
        return None
    result = compare_published(newest.version, installed)
    return None if result is None else result > 0


# ------------------------------------------- a newer release, offered (ADR-0079)
# Where a copy fetched from GitHub came from: a release's asset or source
# snapshot; a branch's snapshot or head is no release, compared with none.
_RELEASE_ORIGINS = frozenset({"release-asset", "source-snapshot", "tag-snapshot"})
_GITHUB_ORIGINS = _RELEASE_ORIGINS | {"branch-snapshot", "branch-head"}
_GITHUB_HOSTS = frozenset({"github.com", "www.github.com", "api.github.com",
                           "codeload.github.com", "objects.githubusercontent.com",
                           "release-assets.githubusercontent.com"})


def from_github(url: str | None, origin: str | None) -> bool:
    """Whether a copy came from GitHub, by how it was fetched or its host. The
    API's zipball URL is GitHub too (EET came as the snapshot of v14.1, whose
    tp2 still says v14.0, and was offered v14.1)."""
    if origin in _GITHUB_ORIGINS:
        return True
    return (urllib.parse.urlsplit(url or "").hostname or "").lower() in _GITHUB_HOSTS


def repo_of(url: str | None) -> str | None:
    """`owner/repo`, lowercased, of a GitHub download URL - the API's
    /repos/owner/repo/... included; None where the URL does not say
    (a release asset's storage host)."""
    parts = urllib.parse.urlsplit(url or "")
    path = [p for p in parts.path.split("/") if p]
    if (parts.hostname or "").lower() == "api.github.com":
        return (f"{path[1]}/{path[2]}".lower()
                if len(path) >= 3 and path[0] == "repos" else None)
    return github_repo(url)


_ASSET = re.compile(r"^/[^/]+/[^/]+/releases/download/([^/]+)/", re.IGNORECASE)


def _asset_tag(url: str | None) -> str | None:
    """The tag of a github.com release asset's URL, or None."""
    parts = urllib.parse.urlsplit(url or "")
    if (parts.hostname or "").lower() not in ("github.com", "www.github.com"):
        return None
    match = _ASSET.match(parts.path)
    return urllib.parse.unquote(match.group(1)) if match else None


def release_offer(repo: str, tag: str, date: str | None, url: str | None, *,
                  copy_url: str | None = None, origin: str | None = None,
                  copy_tag: str | None = None, version: str | None = None,
                  pinned: str = "") -> tuple[dict | None, str | None]:
    """
    The GitHub release `repo` `tag` to offer instead of a copy, and what is
    said when it cannot be told: (offer or None, a note or None). Offered,
    never taken unasked (ADR-0005, ADR-0039 amendment, ADR-0079).

    * A copy pinned to a file (a sha256, a tag, an asset) is that file: no
      offer, nothing said.
    * A copy fetched from a GitHub release is compared by the tag it came from,
      not by its tp2's VERSION, which may lag it (EET v14.1 says v14.0); only
      with a release of the repository it came from - a fork's is not its
      newer version - and never for a branch's snapshot, which is no release.
    * Any other copy is compared by its tp2's VERSION.
    * Where the two cannot be ranked, that is said and nothing is offered.
    """
    if pinned or not tag:
        return None, None
    if from_github(copy_url, origin):
        came = repo_of(copy_url)
        if origin in _GITHUB_ORIGINS - _RELEASE_ORIGINS:
            return None, None                     # a branch: no release to compare
        if origin not in _RELEASE_ORIGINS and origin is not None:
            # a link of the catalogue's own, to a release's asset: the tag is
            # in the URL; to anything else on GitHub (a branch's archive), none
            copy_tag = _asset_tag(copy_url)
        else:                                     # a record without its tag
            copy_tag = copy_tag or _asset_tag(copy_url)
        if not copy_tag or not came or came != repo.lower():
            return None, None
        installed, kind = copy_tag, "release"
    else:
        if not version:
            return None, None
        installed, kind = version, "tp2"
    if tag.strip().lower() == installed.strip().lower():
        return None, None
    if compare_published(tag, installed) is None:
        return None, (f"GitHub's latest release of {repo} is {tag}; this copy "
                      f"{'is release' if kind == 'release' else 'declares'} {installed}: "
                      "they cannot be compared, so no newer release is offered")
    if not newer_release(tag, installed):
        return None, None
    return {"version": tag, "installed": installed, "repo": repo, "date": date,
            "url": url, "installed_from": kind}, None


# ------------------------------- a file off GitHub, changed on its site (ADR-0083)
# A link whose address is minted for each download - a Mediafire mirror, a
# signed URL - answers for another file each time: nothing to compare.
_MINTED_HOST = re.compile(r"^download\d+\.mediafire\.com$", re.IGNORECASE)
_SIGNED = re.compile(r"(?:^|&)(?:x-amz-signature|signature|expires|token|sig)=",
                     re.IGNORECASE)


def file_verdict(kept: dict, seen: dict | None) -> tuple[str, str]:
    """
    (verdict, what to say) of the file a copy was downloaded from, by what the
    download recorded (`kept`: "url", "etag", "last_modified",
    "content_length") and what the site answers now (`seen`: "status" and the
    same headers, or None for no answer). One of "unchanged", "changed",
    "might have changed", "no longer answers", "no answer" (busy, refusing,
    silent: said, as nothing is known), "not compared" (nothing to compare
    by: said nowhere). Never "a new
    version": that is not known, only that the file is not the same.
    """
    url = str(kept.get("url") or "")
    parts = urllib.parse.urlsplit(url)
    if _MINTED_HOST.match(parts.hostname or "") or _SIGNED.search(parts.query):
        return "not compared", "its link is made anew for each download: not compared"
    etag, length, modified = (kept.get("etag"), kept.get("content_length"),
                              kept.get("last_modified"))
    if not (etag or length or modified):
        return "not compared", "downloaded before this was recorded: not compared"
    if seen is None:
        return "no answer", "the site did not answer: not compared"
    status = seen.get("status")
    if status in (404, 410):
        return "no longer answers", ("the link no longer answers with the file (gone from "
                                     "the site): not compared")
    if status not in (200, 206):           # busy, refusing, failing: nothing of the file
        return "no answer", f"the site did not answer (HTTP {status}): not compared"
    changed = "the file on the site has changed since your download"
    strong = (etag and seen.get("etag") and not str(etag).startswith("W/")
              and not str(seen["etag"]).startswith("W/"))
    if strong and etag == seen["etag"]:    # the same file, whatever type the site says
        return "unchanged", "the file on the site is the one you downloaded"
    if "html" in str(seen.get("content_type") or ""):
        return "no longer answers", ("the link no longer answers with the file (a page now): "
                                     "not compared")
    now_length = seen.get("content_length")
    sized = bool(length and now_length)
    if length and now_length and int(length) != int(now_length):
        return "changed", changed
    dated = bool(modified and seen.get("last_modified"))
    if strong:
        # another ETag: changed, unless size and date both say the same - a
        # server's nodes each give their own ETag for one file (review of #198)
        if dated and modified != seen["last_modified"] or not (sized and dated):
            return "changed", changed
        return "might have changed", ("the file on the site might have changed since your "
                                      "download (only its ETag differs)")
    if dated and modified != seen["last_modified"]:
        return "might have changed", ("the file on the site might have changed since your "
                                      "download (only its date differs)")
    return "unchanged", "the file on the site is the one you downloaded, as far as it tells"
