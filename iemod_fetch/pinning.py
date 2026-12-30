"""
Turn a completed run into a reproducible manifest.

ADR-0004 said the tool cannot invent trust it does not have, but it CAN record
what it actually fetched. This module promotes those observations - resolved
release tag, exact asset filename, sha256 of the bytes that were verified and
installed - back into the manifest, producing a lockfile you commit.

A pinned manifest is not a different format: it is the same
`mod_downloads.json` schema with the three optional integrity fields filled in,
so it stays readable by anything that reads the original.
"""
import json
import posixpath
import re
import time
import urllib.parse
from urllib.parse import unquote

from .atomic import write_text
from .errors import ManifestError
from .manifest import KNOWN_FIELDS, Manifest
from .report import Record, Status
from .urls import commit_zipball, gitlab_archive, repo_from_url

# api.github.com/repos/O/R/zipball/v1 (or tarball, refs/tags/ or not)
_SNAPSHOT_TAG = re.compile(r"/(?:zip|tar)ball/(?:refs/tags/)?([^?#]+)$")
PINNABLE = (Status.OK, Status.PLANNED, Status.SKIPPED)


def _asset_name(record: Record) -> str | None:
    """Only a real release asset has a stable filename worth pinning."""
    if record.origin != "release-asset" or not record.url:
        return None
    if record.asset:
        return record.asset
    name = posixpath.basename(urllib.parse.urlparse(record.url).path)
    return name or None


def build_pinned_manifest(manifest: Manifest, records: list[Record],
                          state: dict[str, dict] | None = None) -> dict:
    """
    Return a manifest dict with `release_tag`, `asset` and `sha256` filled in
    from this run, plus a per-entry note when nothing could be pinned.

    Entries the run did not touch are copied through unchanged - pinning is
    additive and never drops information.
    """
    state = state or {}
    by_key: dict[str, Record] = {}
    for record in records:
        if record.status not in PINNABLE or not record.source_key:
            continue
        key = record.source_key.lower()
        # Prefer a record that actually carries a digest.
        if key not in by_key or (record.sha256 and not by_key[key].sha256):
            by_key[key] = record

    mods, pinned, partial = [], 0, 0
    for key in manifest.order:
        source = manifest.sources[key]
        entry = {"name": source.name, "tp2": source.key}
        if source.url:
            entry["url"] = source.url
        if source.github:
            entry["github"] = source.github
        if source.folder:
            entry["folder"] = source.folder
        if source.notes:
            entry["notes"] = source.notes

        pinned_from = by_key.get(key)
        # the tag it came as, not the VERSION the mod's tp2 declares
        # A file that is no release has no tag. A record with nothing fetched
        # (skipped) leaves the manifest's own pin: the copy on disk may be older.
        came_as = None
        if pinned_from and pinned_from.origin not in ("supplied", "direct", "page-link"):
            came_as = pinned_from.tag or pinned_from.version
        tag = came_as or source.release_tag
        sha = (pinned_from.sha256 if pinned_from else None) or source.sha256
        asset = (_asset_name(pinned_from) if pinned_from else None) or source.asset
        if not sha and key in state:
            # one copy's digest, tag and name together
            stored = state[key]
            sha, tag = stored.get("sha256", sha), stored.get("version", tag)
            # a state from before the name was kept: the copy's address has it,
            # and the manifest's name is for the manifest's tag only
            from_url = (posixpath.basename(urllib.parse.urlparse(stored.get("url") or "").path)
                        if stored.get("origin") == "release-asset" else "")
            asset = (stored.get("asset") or from_url
                     or (asset if tag == source.release_tag else None))
            if stored.get("origin") in ("supplied", "direct", "page-link"):
                tag = source.release_tag

        # What was fetched: this run's record, else what the state kept of it.
        fetched: dict = state.get(key, {})
        if pinned_from and (pinned_from.sha256 or not fetched):
            origin, url = pinned_from.origin, pinned_from.url
        else:
            origin, url = fetched.get("origin"), fetched.get("url")
        moving = ""
        if origin == "branch-head" and url:
            # a moving branch: its sha256 would refuse it at the next push
            tag, sha, asset = source.release_tag, source.sha256, source.asset
            moving = unquote(url.partition("/zipball/")[2])
        elif origin in ("branch-snapshot", "source-snapshot") and url and gitlab_archive(url):
            # GitLab (ADR-0081): the commit's address says all a pin needs
            project = gitlab_archive(url)[0]  # type: ignore[index]
            # pinned once already: the address is the archive, and says nothing
            where = (f"https://gitlab.com/{project}"
                     if not source.url or gitlab_archive(source.url) else source.url)
            note = f"source page: {where}"
            if "source page: " not in (entry.get("notes") or ""):
                entry["notes"] = " | ".join(filter(None, [entry.get("notes"), note]))
            entry["url"] = url
            tag = asset = None
        elif origin == "branch-snapshot" and url:
            # no release to name: the commit's own address, beside what was there
            found = commit_zipball(url)
            if found:
                entry.setdefault("github", found[0])
                page = source.url
                if page and page != url and repo_from_url(page) != found[0]:
                    entry["notes"] = " | ".join(filter(None, [
                        entry.get("notes"), f"source page: {page}"]))
            entry["url"] = url
            tag = asset = None
        elif origin == "tag-snapshot" and url:
            # a tag's archive, a tag with no release (ADR-0083): its address,
            # never a release_tag the resolver would ask a release for
            entry["url"] = url
            entry.pop("github", None)
            tag = asset = None
        elif origin == "source-snapshot" and url:
            # the release's tag as GitHub named it - the record's version is the
            # tp2's VERSION when it declares one, which is no tag
            named = _SNAPSHOT_TAG.search(url)
            if named:
                tag = unquote(named.group(1))

        if tag:
            entry["release_tag"] = tag
        if asset:
            entry["asset"] = asset
        if sha:
            entry["sha256"] = sha
            pinned += 1
        else:
            partial += 1
            why = (f"could not resolve the commit of branch {moving}" if moving
                   else "no sha256 observed for this entry")
            entry["notes"] = " | ".join(filter(None, [
                entry.get("notes"), f"NOT PINNED: {why}"]))

        # Not an assert: `python -O` strips those, and this is the one check
        # that stops the generator emitting a manifest the loader will reject.
        unknown = set(entry) - KNOWN_FIELDS
        if unknown:
            raise ManifestError(
                f"pinned entry for {entry.get('tp2', '?')} has unknown field(s) "
                f"{sorted(unknown)}; the generator and manifest.KNOWN_FIELDS "
                f"have drifted apart")
        mods.append(entry)

    return {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "description": (
            f"Pinned mod catalogue produced by iemod-fetch from an actual run. "
            f"{pinned} of {len(mods)} entries carry a sha256 and will be verified "
            f"byte-for-byte on future runs; {partial} could not be pinned and will "
            f"still resolve to 'latest'."),
        "pinned_entries": pinned,
        "unpinned_entries": partial,
        "mods": mods,
    }


def write_pinned_manifest(path: str, payload: dict) -> None:
    write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
