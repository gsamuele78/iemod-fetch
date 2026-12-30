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
import unicodedata

from .versions import _is_prerelease, compare_published, newer_release

# Words a tag can be that are no version at all.
_WORDS = re.compile(r"^(?:nightly|latest|current|stable|snapshot|dev(?:el)?|master|main|"
                    r"head|trunk|test(?:ing)?|wip|old|new|archive[ds]?)$", re.IGNORECASE)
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
    # nothing that would rewrite a terminal or the wizard: C1 controls, bidi
    # overrides, zero-width marks (review of #198)
    if any(unicodedata.category(c) in ("Cc", "Cf") for c in name):
        return False
    if _UNSAFE.search(name) or ".." in name or "//" in name or name.endswith((".", "/", ".lock")):
        return False
    return all(part and not part.startswith(".") for part in name.split("/"))


# A tag split as PREFIX VERSION SUFFIX: the version a number with its dots and
# one revision letter (1.7a), after the start, a separator or a `v`; the
# prefix everything before it, digits included (bg1-, iwd2-), the suffix
# everything after it (-linux, _backup, b1, -rc1).
_SPLIT = re.compile(r"^(?P<pre>(?:.*?[^A-Za-z0-9])??(?:[A-Za-z]*?))(?P<ver>[vV]?\.?\d+(?:\.\d+)*"
                    r"(?:[A-Za-z](?![A-Za-z0-9]))?)"
                    # no later version in the suffix: bg1-v3.0's is v3.0, not 1
                    r"(?P<suf>(?:(?![^A-Za-z0-9][vV]?\d).)*)$")
_DATE = re.compile(r"^(?:19|20)\d\d[-._]?(?:0[1-9]|1[0-2])[-._]?(?:0[1-9]|[12]\d|3[01])$")


def _split(tag: str) -> tuple[str, str, str] | None:
    found = _SPLIT.match(tag)
    if not found:
        return None
    pre = found.group("pre")
    if pre.lower().rstrip("-_. ") in ("v", "ver", "version", "release", "rel"):
        pre = ""                             # a word that only says "version"
    return pre.lower(), found.group("ver"), found.group("suf")


def highest(tags: list[str]) -> tuple[str | None, str | None]:
    """
    (the highest tag, a note), the same whatever order the tags come in:
    words that are no version set aside; dates set aside when there are
    versions; a plain tag before one with a word after its number (v2.0
    before v2.0-linux, -test, b1); and the winner must rank at or above every
    other - else (None, a note), as for two mods' prefixes in one repository
    (bg1-v3.0 against bg2-v1.0). (None, None) for no tag at all (review of
    #198: the order was not transitive, and a worded tag won).
    """
    if not tags:
        return None, None
    note = (f"its tags ({', '.join(sorted(tags)[:3])}{', ...' if len(tags) > 3 else ''}) "
            "cannot be compared as versions")
    parts: dict[str, tuple[str, str, str]] = {}
    for t in sorted(set(tags)):
        split = _split(t) if valid_tag(t) and not _WORDS.match(t) else None
        if split is not None:
            parts[t] = split
    if not parts:
        return None, note
    dated = {t for t, p in parts.items() if _DATE.match(p[1].lstrip("vV"))}
    if dated and len(dated) < len(parts):
        parts = {t: p for t, p in parts.items() if t not in dated}
    if len({p[0] for p in parts.values()}) > 1:
        return None, note                    # two prefixes: two mods, or not versions
    plain = [t for t, p in parts.items() if not p[2]]
    pool = plain or list(parts)
    stable = [t for t in pool if not _is_prerelease(t)] or pool
    winners = [t for t in stable
               if all(t == o or (compare_published(t, o) or -2) >= 0 for o in stable)]
    if not winners:
        return None, note
    return min(winners), None


# What a newer tag means for the copy in the project (ADR-0083). A copy that
# came as a tag's source archive can be given the newer tag the same way; one
# from a release's asset is told of a tag without a release - likely a
# publication half done - and offered nothing; a branch's snapshot may be ahead
# of every tag: told, never offered.
_ARCHIVES = frozenset({"source-snapshot", "tag-snapshot"})
_BRANCHES = frozenset({"branch-snapshot", "branch-head"})


def rankable(origin: str | None, copy_tag: str | None) -> bool:
    """Whether a copy can be told anything by its repository's tags: one
    from a branch (told), or one that came as a known tag or release
    (compared). Any other - a "direct" link, GitLab's as resolvers give it
    today, a copy whose tag is unknown - is not compared, and nothing is
    asked for it (review of #198)."""
    return origin in _BRANCHES or (
        (origin in _ARCHIVES or origin == "release-asset") and bool(copy_tag))


def tag_verdict(repo: str, best: str | None, *, origin: str | None, copy_tag: str | None,
                release: str) -> dict | None:
    """
    {"offer": an offer or None, "note": what is said or None}, or None when
    there is nothing to say. `best` is the repository's highest tag (highest);
    `release` what GitHub said of a release for it: "release", "none" (a 404)
    or "unverified" (403, 429, no answer - never read as "none").
    """
    if not best:
        return None
    if origin in _BRANCHES:
        # a branch may be ahead of every tag: told, never offered (the
        # owner's call in the review of #198)
        return {"offer": None,
                "note": f"{repo} has tag {best}; this copy is a snapshot of branch "
                        f"{copy_tag or '?'}, which may be newer: not offered"}
    if origin in _ARCHIVES or origin == "release-asset":
        installed, kind = copy_tag, "tag" if origin in _ARCHIVES else "release"
        if not copy_tag:
            return None
    else:
        return None
    ranked = compare_published(best, installed)
    if ranked is None:
        return {"offer": None,
                "note": f"{repo}'s tag {best} and this copy's {installed} cannot be compared"}
    if ranked == 1 and _is_prerelease(best):    # as a GitHub prerelease: never taken
        return {"offer": None,                  # (review of #198)
                "note": f"{repo} has tag {best}, a prerelease, newer than this copy's "
                        f"{installed}: not offered"}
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
