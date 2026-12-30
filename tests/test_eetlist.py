"""
K4thos's EET compatibility list (ADR-0084): read from its HTML, matched to
mods, never a reason to hide or refuse one. The snippets keep the list's own
markup; the list itself is fetched at run time and is not in this repository.
"""
import pytest

from iemod_fetch import eetlist
from iemod_fetch.errors import ConfigError


def page(bgee="", native=""):
    return f"""<html><body><ul><li><a href="#bgee">contents, not an entry</a></li></ul>
    <a id="bgee" name="bgee"></a><h2>Before</h2><ul>{bgee}</ul>
    <a id="native" name="native"></a><h2>After</h2><ul>{native}</ul></body></html>"""


def item(tail, name="Some Mod", url="https://github.com/o/some-mod/releases"):
    return f'<li><a href="{url}">{name}</a>{tail}</li>'


@pytest.mark.parametrize("tail, minimum", [
    (" v1.1 or above", "1.1"), (" V4.0 or above", "4.0"), (" v14 [BETA] or above", "14"),
    (" v2.3 beta or above", "2.3"), (" v.8 or above", "8"), (" 1.5 or above", "1.5"),
    (" Pre-Release 1.1 or above", "1.1"), (" v3.0 or later", "3.0"), (" v2.1 and above", "2.1"),
    (" (since v1.2)", "1.2"), (" v5.2.1-alpha or above (can be installed last)", "5.2.1-alpha"),
    (" v7 (experimental) or above", "7"), (" v1.07", None), (" vBeta or above", None),
    (" vEAOB or above", None), ("", None),
])
def test_a_minimum_is_only_what_the_list_says_is_one(tail, minimum):
    entry, = eetlist.parse(page(native=item(tail)))
    assert entry.minimum == minimum and entry.said == tail.strip()


def test_sections_links_and_struck_versions():
    got = eetlist.parse(page(
        bgee='<li><span style="text-decoration:line-through;">Drake NPC v0.1 BETA</span> '
             '&nbsp;Updated to be EET compatible in v1.6 (see below)</li>'
             + item(" v14 or above", "BG1 Unfinished Business"),
        native=item("", "Zelink (Zelda &amp; Link)")))
    assert [(e.section, e.name, e.superseded) for e in got] == [
        ("bgee", "Drake NPC v0.1 BETA", True), ("bgee", "BG1 Unfinished Business", False),
        ("native", "Zelink (Zelda & Link)", False)]
    assert got[0].url == "" and "see below" in got[0].said and got[0].minimum is None


@pytest.mark.parametrize("text", [
    "", "<html>not the list</html>", page(native=item("")).replace('id="native"', 'id="x"'),
])
def test_what_is_not_the_list_is_refused(text):
    with pytest.raises(ConfigError):
        eetlist.parse(text)


def test_a_page_too_big_is_refused():
    with pytest.raises(ConfigError):
        eetlist.parse(page(native=item("") * 3) + " " * eetlist.MAX_BYTES)


def test_a_mod_is_found_by_its_repository_its_page_or_its_name():
    listed = eetlist.parse(page(native=
        item(" v2 or above", "Ascension", "https://github.com/InfinityMods/Ascension/releases")
        + item(" v1 or above", "Adalon's Blood",
               "https://www.baldurs-gate.de/index.php?resources/adalons-blood.5/")
        + item(" v9 or above", "The Calling", "https://example.org/x")))
    found = eetlist.Listed(listed)
    assert found.find(urls=["https://github.com/infinitymods/ascension"]).minimum == "2"
    assert found.find(urls=["http://baldurs-gate.de/index.php?resources/adalons-blood.5"]
                      ).minimum == "1"
    assert found.find(names=["Calling (mod)"]).minimum == "9"
    assert found.find(urls=["https://github.com/o/other"], names=["Other"]) is None
    assert found.find() is None


def test_a_name_two_entries_share_matches_neither():
    found = eetlist.Listed(eetlist.parse(page(native=
        item(" v1 or above", "Tweaks", "https://a.example/1")
        + item(" v2 or above", "Tweaks", "https://a.example/2"))))
    assert found.find(names=["Tweaks"]) is None
