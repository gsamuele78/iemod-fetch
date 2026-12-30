"""
A repository's tags, as git itself lists them (ADR-0083).

`GET https://HOST/OWNER/REPO/info/refs?service=git-upload-pack` is the first
answer of a `git clone` over HTTP: every branch and tag, in pkt-lines, with no
token and outside GitHub's API and its 60 requests an hour. Measured on
2026-12-30 for the 793 mods none of whose GitHub repositories krion64's scan
covers: 779 answered (14 with 401, the repository gone or private), 537 of them
with a tag; 569 bytes at the median, 31,785 at most; 95 ms at the median. On
GitLab, 9 of 9.

A tag is not a release: it is a name a maintainer gave a commit, and many are
not versions (`nightly`, `latest`, another mod's prefix in a shared
repository). The highest is chosen as compare_published ranks them, a stable
one before a pre-release; where they cannot all be ranked, that is said.

Pure: the network is the caller's.
"""
import re

from .versions import _is_prerelease, compare_published, newer_release, parse_version

# Words a tag can be that are no version at all.
_WORDS = re.compile(r"^(?:nightly|latest|current|stable|snapshot|dev(?:el)?|master|main|"
                    r"head|trunk|test(?:ing)?|wip|old|new|archive[ds]?)$", re.IGNORECASE)
_PREFIX = re.compile(r"^([A-Za-z][A-Za-z_-]*?)[-_ ]?[vV]?\d")
_UNSAFE = re.compile(r"[\x00-\x20\x7f\\~^:?*\[]")


def parse_refs(body: bytes) -> list[str]:
    """The tag names of a git-upload-pack advertisement, in its order, each
    once (an annotated tag is listed twice, its peeled `^{}` second); [] for
    anything that is not one (a login page, an empty body)."""
    out: list[str] = []
    seen: set[str] = set()
    at = 0
    while at + 4 <= len(body):
        head = body[at:at + 4]
        try:
            size = int(head, 16)
        except ValueError:
            return []
        if size == 0:                      # a flush-pkt
            at += 4
            continue
        if size < 4 or at + size > len(body):
            return out
        line = body[at + 4:at + size].decode("utf-8", "replace").rstrip("\n")
        at += size
        ref = line.split("\0", 1)[0].split(" ", 1)[1] if " " in line else ""
        if not ref.startswith("refs/tags/"):
            continue
        name = ref[len("refs/tags/"):]
        name = name.removesuffix("^{}")
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def valid_tag(name: str) -> bool:
    """A tag name that may go in a download URL: git's own rules for a ref
    name, and nothing that climbs out of the path (`..`, a leading `/`)."""
    if not name or len(name) > 200 or name.startswith(("/", "-", ".")):
        return False
    if _UNSAFE.search(name) or ".." in name or "//" in name or name.endswith((".", "/", ".lock")):
        return False
    return all(part and not part.startswith(".") for part in name.split("/"))


def highest(tags: list[str]) -> tuple[str | None, str | None]:
    """
    (the highest tag, a note): the highest as compare_published ranks them,
    a stable one before any pre-release; words that are no version set aside.
    (None, a note) when the tags cannot all be ranked against each other - two
    mods' prefixes in one repository, `v1_Beta260923` and `EAOB.9`, only words
    - and (None, None) for no tag at all.
    """
    if not tags:
        return None, None
    versions = [t for t in tags if valid_tag(t) and not _WORDS.match(t) and parse_version(t)
                and any(isinstance(p, int) for p in parse_version(t) or ())]
    note = (f"its tags ({', '.join(tags[:3])}{', ...' if len(tags) > 3 else ''}) cannot be "
            "compared as versions")
    if not versions:
        return None, note
    prefixes = {m.group(1).lower() for t in versions if (m := _PREFIX.match(t))}
    prefixes -= {"v", "ver", "version", "release", "rel"}
    if len(prefixes) > 1 or (prefixes and len(prefixes) < len(versions)
                             and any(not _PREFIX.match(t) for t in versions)):
        return None, note
    stable = [t for t in versions if not _is_prerelease(t)] or versions
    best = stable[0]
    for tag in stable[1:]:
        ranked = compare_published(tag, best)
        if ranked is None:
            return None, note
        if ranked > 0:
            best = tag
    for tag in versions:                  # pre-releases too: all must rank
        if tag != best and compare_published(best, tag) is None:
            return None, note
    return best, None


# What a newer tag means for the copy in the project (ADR-0083). A copy that
# came as a tag's source archive can be given the newer tag the same way; one
# from a release's asset is told of a tag without a release - likely a
# publication half done - and offered nothing; a branch's snapshot may be ahead
# of every tag, and is offered one only when its tp2's VERSION is plainly older.
_ARCHIVES = frozenset({"source-snapshot", "tag-snapshot"})
_BRANCHES = frozenset({"branch-snapshot", "branch-head"})


def tag_verdict(repo: str, best: str | None, *, origin: str | None, copy_tag: str | None,
                version: str | None, release: str) -> dict | None:
    """
    {"offer": an offer or None, "note": what is said or None}, or None when
    there is nothing to say. `best` is the repository's highest tag (highest);
    `release` what GitHub said of a release for it: "release", "none" (a 404)
    or "unverified" (403, 429, no answer - never read as "none").
    """
    if not best:
        return None
    if origin in _BRANCHES:
        installed, kind = version, "tp2"
        if not version or compare_published(best, version) is None:
            return {"offer": None,
                    "note": f"{repo} has tag {best}; this copy is a snapshot of branch "
                            f"{copy_tag or '?'}, which may be newer: not compared"}
    elif origin in _ARCHIVES or origin == "release-asset":
        installed, kind = copy_tag, "tag" if origin in _ARCHIVES else "release"
        if not copy_tag:
            return None
    else:
        return None
    ranked = compare_published(best, installed)
    if ranked is None:
        return {"offer": None,
                "note": f"{repo}'s tag {best} and this copy's {installed} cannot be compared"}
    if not newer_release(best, installed):
        return None
    if release == "unverified":         # "pending": asking would tell (TagScan.release)
        return {"offer": None, "pending": True,
                "note": f"{repo} has tag {best}, newer than this copy's {installed}; whether it "
                        "has a release was not verified (GitHub did not answer)"}
    if release != "release" and origin == "release-asset":
        return {"offer": None,
                "note": f"{repo} has tag {best}, without a release (this copy is release "
                        f"{installed}): not offered"}
    return {"offer": {"version": best, "installed": installed, "repo": repo, "date": None,
                      "url": None, "installed_from": kind, "kind": "tag",
                      "path": "release" if release == "release" else "archive"},
            "note": None}
