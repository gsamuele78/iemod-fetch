"""
A repository's tags, read from git's own answer (ADR-0083): parsed, the
highest chosen as compare_published ranks them, and what cannot be ranked
said so - never guessed.
"""
import pytest

from iemod_fetch.gittags import highest, parse_refs, valid_tag


def pkt(*lines):
    out = b""
    for line in lines:
        data = line.encode() + b"\n"
        out += f"{len(data) + 4:04x}".encode() + data
    return out


ANSWER = (pkt("# service=git-upload-pack") + b"0000"
          + pkt("a" * 40 + " HEAD\0multi_ack thin-pack side-band agent=git/github-g1",
                "a" * 40 + " refs/heads/master",
                "b" * 40 + " refs/tags/v1.0",
                "c" * 40 + " refs/tags/v1.0^{}",
                "d" * 40 + " refs/tags/v2.0",
                "e" * 40 + " refs/pull/3/head")
          + b"0000")


def test_the_tags_of_an_answer_once_each_peeled_or_not():
    assert parse_refs(ANSWER) == ["v1.0", "v2.0"]


def test_an_answer_that_is_not_git_gives_nothing():
    assert parse_refs(b"<html>login</html>") == []
    assert parse_refs(b"") == []


@pytest.mark.parametrize("tags, best", [
    (["v1.0", "v2.0", "v1.5"], "v2.0"),          # the highest, not the last listed
    (["v2.0", "v2.1-rc1"], "v2.0"),              # a stable one before a pre-release
    (["v3.0-beta"], "v3.0-beta"),                # only pre-releases: the highest of them
    (["v1.7", "v1.7a"], "v1.7a"),
])
def test_the_highest_tag_as_compare_published_ranks_them(tags, best):
    assert highest(tags) == (best, None)


@pytest.mark.parametrize("tags", [
    ["nightly", "latest"],                       # words, not versions
    ["modA-v1.0", "modB-v2.0"],                  # two mods in one repository
    ["v1_Beta260923", "EAOB.9"],                 # cannot be ranked
])
def test_tags_that_cannot_be_ranked_are_said(tags):
    best, note = highest(tags)
    assert best is None and "cannot be compared" in note


def test_words_are_set_aside_when_versions_are_there():
    assert highest(["latest", "nightly", "v1.2", "v1.10"]) == ("v1.10", None)


def test_no_tag_is_no_answer_and_no_note():
    assert highest([]) == (None, None)


@pytest.mark.parametrize("name, ok", [
    ("v1.0", True), ("release/1.0", True), ("v1.0-rc.1", True),
    ("../etc", False), ("a/../b", False), ("/abs", False), ("-x", False),
    ("a b", False), ("a\\b", False), ("x" * 300, False), ("", False), ("a\x00b", False),
])
def test_a_tag_name_is_checked_before_it_goes_in_a_url(name, ok):
    assert valid_tag(name) is ok


# ------------------------------------------- what a newer tag means for a copy
from iemod_fetch.gittags import tag_verdict  # noqa: E402

REPO = "someone/questpack"


def verdict(origin, release, copy_tag="v1.0", best="v2.0"):
    return tag_verdict(REPO, best, origin=origin, copy_tag=copy_tag, release=release)


def test_a_snapshot_of_a_tag_is_offered_the_newer_tag_by_its_archive():
    """A copy that came as a tag's source archive: a newer tag with no release
    is taken the same way (the release, when there is one, first)."""
    got = verdict("source-snapshot", "none")
    assert got["offer"] == {"version": "v2.0", "installed": "v1.0", "repo": REPO,
                            "date": None, "url": None, "installed_from": "tag",
                            "kind": "tag", "path": "archive"}
    assert verdict("source-snapshot", "release")["offer"]["path"] == "release"


def test_a_copy_from_a_release_is_told_of_a_tag_without_one_but_offered_nothing():
    got = verdict("release-asset", "none")
    assert got["offer"] is None and "tag v2.0" in got["note"] and "without a release" in got["note"]
    assert verdict("release-asset", "release")["offer"]["path"] == "release"   # the scan missed it


def test_github_not_answering_is_not_no_release():
    """403, 429 or no network is not "no release": nothing offered, said so."""
    got = verdict("source-snapshot", "unverified")
    assert got["offer"] is None and "not verified" in got["note"]


def test_a_branch_snapshot_is_told_never_offered():
    """The review of #198 (H4, the owner's call): a branch may be ahead of
    every tag - told, never offered, whatever its tp2 says."""
    for origin, release in (("branch-snapshot", "none"), ("branch-head", "release"),
                            ("branch-snapshot", "unverified")):
        got = verdict(origin, release, copy_tag="master")
        assert got["offer"] is None and "tag v2.0" in got["note"] and "branch" in got["note"]


def test_nothing_when_the_tag_is_not_newer_or_cannot_be_ranked():
    assert verdict("source-snapshot", "none", copy_tag="v2.0") is None
    assert verdict("source-snapshot", "none", copy_tag="EAOB.9", best="v1_Beta260923") == {
        "offer": None, "note": verdict("source-snapshot", "none", copy_tag="EAOB.9",
                                       best="v1_Beta260923")["note"]}
    assert "cannot be compared" in verdict("source-snapshot", "none", copy_tag="EAOB.9",
                                           best="v1_Beta260923")["note"]


# ------------------------------------------------- the review of #198 (H3)
import itertools  # noqa: E402
import random  # noqa: E402


@pytest.mark.parametrize("tags, best", [
    (["v2.0", "v2.0-linux", "v2.0-fr", "v2.0-old"], "v2.0"),   # the plain tag first
    (["v2.0", "V20_backup"], "v2.0"),
    (["v1.0", "v2.0-test", "v2.0b1"], "v1.0"),                  # a worded or beta one is no stable
    (["v2.0", "20180101"], "v2.0"),                             # a date set aside for versions
    (["20180101", "20190505"], "20190505"),                     # only dates: the dates
])
def test_the_highest_tag_is_the_plain_one(tags, best):
    assert highest(tags)[0] == best


@pytest.mark.parametrize("tags", [
    ["bg1-v3.0", "bg2-v1.0"],                                   # two mods, one repository
    ["iwd1-v5", "iwd2-v1"],
])
def test_two_mods_prefixes_with_digits_cannot_be_compared(tags):
    assert highest(tags)[0] is None


SETS = [
    ["v1.0", "v2.0", "v1.5", "v2.0-linux", "20180101", "latest"],
    ["CotSCV1.3", "CotSCV1.4", "CotSCV1.5", "EET", "v.1.6", "v1.2"],
    ["Release3.1", "v4.0", "v5.0"],
    ["Wip3", "Wip3.1", "v1", "v2", "wip2.0", "wip2.1"],
    ["v1.7", "v1.7a", "v1.7b", "v1.8-rc1", "v1.6"],
    ["Alpha_1", "Alpha_2", "Beta_1", "docs_031525"],
    ["v0.1.0", "v0.1hotfix"],
]


@pytest.mark.parametrize("tags", SETS)
def test_the_highest_does_not_depend_on_the_order_the_tags_come_in(tags):
    """The review of #198: the order was not transitive - 543 sets in 5000
    gave another answer in another order."""
    first = highest(tags)
    orders = (itertools.permutations(tags) if len(tags) <= 6
              else (random.Random(n).sample(tags, len(tags)) for n in range(200)))
    assert all(highest(list(order)) == first for order in orders)


def test_a_prerelease_tag_is_told_never_offered():
    """The review of #198 (M5): when a repository's highest tag is a
    prerelease (v2.0-rc1, v2.0-beta), it is said, never offered - as a GitHub
    prerelease is never taken. A bare letter is a revision (v2.0b), not one."""
    assert verdict("tag-snapshot", "release", best="v2.0b")["offer"]
    for best in ("v2.0-rc1", "v2.0-alpha2", "v2.0-beta"):
        for origin in ("source-snapshot", "tag-snapshot", "release-asset"):
            got = verdict(origin, "release", best=best)
            assert got["offer"] is None and best in got["note"] and "prerelease" in got["note"]


@pytest.mark.parametrize("name", ["v2.0\x1b[31m", "v2.0\u202egnp", "v2.0\x85", "v2.0\u2066",
                                  "v2.0\u200b"])
def test_a_tag_that_could_rewrite_the_screen_is_no_tag(name):
    """The review of #198 (L8): an escape, a bidi override or a C1 control
    in a tag would reach the terminal and the wizard as it is."""
    assert not valid_tag(name)
    assert highest([name, "v1.0"]) == ("v1.0", None)


# ------------------------------------------ the second review of #198 (N2, N5)
def test_two_spellings_of_one_version_are_one_version():
    """N2: v1.4.3 and 1.4.3 tie (0), which counted as "cannot be compared"."""
    assert highest(["v1.4.3", "1.4.3"])[0] in ("v1.4.3", "1.4.3")
    assert highest(["v1.4.2", "v1.4.3", "1.4.3"])[0] in ("v1.4.3", "1.4.3")


def test_a_number_without_its_dots_is_a_typo_not_a_higher_version():
    """N2: Deratiseur/Interplan has v81 beside v8.1 - with the tie counted,
    v81 beat v10.2. A dotless tag spelling a dotted one's digits is set aside."""
    interplan = ["9.1.0", "V8.1.0", "v10", "v10.1", "v10.2", "v7.99", "v8", "v8.0", "v8.1",
                 "v8.1.0", "v8.1.1", "v81", "v9", "v9.1", "v9.5", "v9.5.1"]
    assert highest(interplan) == ("v10.2", None)
    assert highest(["v15", "v16", "v1.5"])[0] == "v16"           # 16 spells no dotted tag


@pytest.mark.parametrize("tags, best", [
    (["beta-1.0", "v0.9"], "v0.9"),
    (["rc1.2", "alpha2.0", "alfa3.0", "v1.0"], "v1.0"),
    (["beta-1.0", "beta-2.0"], "beta-2.0"),                       # prereleases only: theirs
])
def test_a_prerelease_word_before_the_number_is_no_other_mod(tags, best):
    """N2: beta-1.0 was a prefix "beta-": another mod, so nothing compared."""
    assert highest(tags)[0] == best


def test_the_winner_must_rank_above_every_other():
    """Release3.1 cannot be ranked against v4.0 (region-of-terror): no winner,
    where a sort would have given one."""
    assert highest(["Release3.1", "v4.0", "v5.0"])[0] is None


def test_a_stable_tag_comes_before_a_newer_prerelease():
    assert highest(["v1.0-final", "v2.0-rc1"])[0] == "v1.0-final"


def test_many_tags_are_ranked_in_time_and_too_many_are_said():
    """N5: highest() compared every tag with every other - 2000 tags took
    22 s, outside the checks' limit and Cancel."""
    import time
    tags = [f"v{a}.{b}.{c}" for a in range(5) for b in range(20) for c in range(20)]
    started = time.monotonic()
    assert highest(tags)[0] == "v4.19.19"
    assert time.monotonic() - started < 2
    best, note = highest([f"v1.{n}" for n in range(5000)])
    assert best is None and "too many tags" in note


def test_a_copy_tag_with_no_number_is_no_version_to_rank():
    """The second review of #198 (N3): GitLab's /-/archive/master/ read as
    tag "master" - and offered v2.0, against H4's call."""
    for origin in ("tag-snapshot", "source-snapshot", "release-asset"):
        got = verdict(origin, "release", copy_tag="master")
        assert got["offer"] is None and "master" in got["note"]


def test_a_tag_whose_release_is_a_prerelease_is_told_never_offered():
    """N6: GitHub says the release of v2.0 is a prerelease."""
    for origin in ("source-snapshot", "tag-snapshot", "release-asset"):
        got = verdict(origin, "prerelease")
        assert got["offer"] is None and "prerelease" in got["note"]


# ------------------------------------------- the third review of #198 (A, E)
@pytest.mark.parametrize("tags, best", [
    (["v1.0", "v9", "v10"], "v10"),                 # v10 follows v9: no typo of v1.0
    (["v1.1", "v2", "v10", "v11"], "v11"),
    (["v2.0", "v19", "v20"], "v20"),
])
def test_a_number_in_its_series_is_no_typo(tags, best):
    """A: the typo rule set aside v10 for v1.0's digits - and the copy at v9
    was said up to date. A dotless tag is a typo only far from the series:
    no tag with a major just below it (Interplan's v81 has none; v10 has v9)."""
    assert highest(tags)[0] == best


def test_alfa_is_a_prerelease_word():
    from iemod_fetch.versions import _is_prerelease
    assert _is_prerelease("v2.0-alfa1") and _is_prerelease("v2.0-alfa")
