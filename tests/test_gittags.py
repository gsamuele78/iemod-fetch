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
