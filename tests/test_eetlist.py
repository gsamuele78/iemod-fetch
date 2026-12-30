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
    (" v1.1 or above", "1.1"), (" V4.0 or above", "4.0"), (" v14 [BETA] or above", None),
    (" v2.3 beta or above", None), (" v.8 or above", None),
    (" v.90 or above", None), (" v1.5 BETA or above", None), (" v4 Beta or above", None),
    (" v4b10 or above", None), (" v5.1 (experimental) or above", None), (" 1.5 or above", "1.5"),
    (" Pre-Release 1.1 or above", None), (" v3.0 or later", "3.0"), (" v2.1 and above", "2.1"),
    (" (since v1.2)", "1.2"), (" v5.2.1-alpha or above (can be installed last)", None),
    (" v5.2.1 or above (can be installed last)", "5.2.1"),
    (" v7 (experimental) or above", None),
    (" v7 dated 17020 or above", None), (" v4 RC8 or above", None),
    (" v2 for BG1, v3 or above", None), (" v1.07", None), (" vBeta or above", None),
    (" vEAOB or above", None), ("", None),
])
def test_a_minimum_is_only_what_the_list_says_is_one(tail, minimum):
    entry, = eetlist.parse(page(native=item(tail)))
    assert entry.minimum == minimum and entry.said == tail.strip()


def test_sections_links_and_struck_versions():
    got = eetlist.parse(page(
        bgee='<li><span style="text-decoration:line-through;">Drake NPC v0.1 BETA</span> '
             '&nbsp;A later release took its place (see below)</li>'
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


# ------------------------------- no claim about the wrong mod (measured on lcc-docs)
def test_a_link_and_a_name_that_disagree_say_nothing():
    """lcc-docs' Isra: the link is the BG1 entry's, the name the BG2 one's."""
    found = eetlist.Listed(eetlist.parse(page(native=
        item(" v1 or above", "Isra NPC Mod (BG1)", "https://a.example/isra-bg1")
        + item(" v2 or above", "Isra BG2", "https://a.example/isra-bg2"))))
    assert found.find(urls=["https://a.example/isra-bg1"], names=["Isra BG2"]) is None


def test_short_words_left_over_do_not_make_two_mods_one():
    """"Mod NPC" is not "NPC_EE"."""
    found = eetlist.Listed(eetlist.parse(page(native=item("", "NPC_EE"))))
    assert found.find(names=["Mod NPC"]) is None
    assert found.find(names=["NPC EE"]) is not None


def test_a_match_says_whether_the_name_agreed():
    found = eetlist.Listed(eetlist.parse(page(native=
        item(" v1 or above", "Saradas Magic", "https://github.com/g/Saradas_Magic"))))
    link = ["https://github.com/g/Saradas_Magic"]
    assert found.match(link, ["Saradas Magic"])[1] is True
    assert found.match(link, ["Saradas Magic for BG2"])[1] is False


def test_krion64s_note_that_eeex_does_not_work_on_2_7_is_put_right(tmp_path):
    """Written before the patch; EEex's own README: 2.7 since v1.1.0."""
    import json

    from iemod_fetch.rules import RuleSet
    (tmp_path / "eeex.json").write_text(json.dumps({"t": "EEex", "co": [], "conflicts": [], "ki": [{
        "severity": "critical",
        "description": "EEex uses binary patching. Until EEex is updated, ALL "
                       "EEex-dependent mods will be non-functional on v2.7",
        "workaround": "Stay on v2.6.6 until EEex is updated for v2.7."},
        {"severity": "warning", "description": "Another thing", "workaround": "x"}]}))
    notes = {n.summary[:13]: n for n in RuleSet.load([str(tmp_path)]).notes}
    put_right = notes["EEex 1.1.0 or"]
    assert put_right.severity == "note" and "2.6.6" not in put_right.workaround
    assert "README" in put_right.summary and notes["Another thing"].severity == "warning"


# ------------------------------------------------- review of #199
def test_a_broken_link_is_no_link(tmp_path):
    """One bad address in the list, or in lcc-docs, closed the mods page."""
    bad = "https://[bad/x"
    listed = eetlist.Listed(eetlist.parse(page(native=item("", "Broken", bad) + item(""))))
    assert listed.find(urls=[bad], names=[]) is None
    assert listed.find(names=["Some Mod"]) is not None
    from iemod_fetch.datasync import EET_LIST, check_eet_list
    (tmp_path / EET_LIST).write_text(page(native=item("", "Broken", bad)))
    assert check_eet_list(str(tmp_path))[0] == {"mods": 1}


def test_parentheses_that_differ_are_two_mods():
    listed = eetlist.Listed(eetlist.parse(page(native=item("", "Warlock Kit (thief)"))))
    assert listed.find(names=["Warlock Kit"]) is None
    assert listed.find(names=["Warlock Kit (Thief)"]) is not None


def test_struck_tags_spans_in_links_and_open_items():
    got = eetlist.parse(page(native=
        '<li><s>Old v1</s> <a href="https://a.example/1">One <span>two</span> three</a>'
        ' v2 or above'
        '<li><a href="https://a.example/2">Next</a></ul><ul>'))
    assert [(e.name, e.superseded) for e in got] == [("Old v1", True), ("Next", False)]
    got = eetlist.parse(page(native=
        '<li><a href="https://a.example/1">One <span>two</span> three</a> v2 or above'
        '<li><del>x</del><a href="https://a.example/2">Next</a></li>'))
    assert (got[0].name, got[0].minimum) == ("One two three", "2")


def test_an_entry_two_keys_disagree_on_is_unsure_not_absent():
    listed = eetlist.Listed(eetlist.parse(page(native=
        item("", "IWD One", "https://a.example/1") + item("", "IWD Two", "https://a.example/2"))))
    assert listed.reaches(urls=["https://a.example/1"], names=["IWD Two"])
    assert not listed.reaches(names=["Nothing like it"])


def test_only_the_note_known_to_be_old_is_put_right(tmp_path):
    """A new note that says "Until EEex is updated" about 2.8 stays a warning."""
    import json

    from iemod_fetch.rules import RuleSet
    new = "Patch 2.8 breaks EEex. Until EEex is updated, do not install it."
    (tmp_path / "eeex.json").write_text(json.dumps({"t": "EEex", "co": [], "conflicts": [],
                                                    "ki": [{"severity": "critical",
                                                            "description": new}]}))
    note, = RuleSet.load([str(tmp_path)]).notes
    assert note.summary == new and note.severity != "note"


@pytest.mark.parametrize("listed, ours", [
    ("https://forums.example/discussion/15867/mod-npc-name/p1",
     "https://forums.example/discussion/15867"),
    ("https://forums.example/topic/61629-a-mod/", "https://forums.example/topic/61629"),
    ("https://forums.example/index.php?/topic/12-a-mod/", "https://forums.example/index.php?/topic/12"),
])
def test_a_forum_thread_is_its_number(listed, ours):
    found = eetlist.Listed(eetlist.parse(page(native=item("", "Name", listed))))
    assert found.find(urls=[ours]) is not None


def test_a_threads_query_is_no_part_of_it():
    found = eetlist.Listed(eetlist.parse(page(native=item(
        "", "Name", "https://forums.example/topic/61629-a-mod/?tab=comments"))))
    assert found.find(urls=["https://forums.example/topic/61629"]) is not None


def test_the_repository_and_the_name_agreeing_win_over_a_shared_thread():
    """PPE: lcc-docs also links the thread the list gives its RELOADED."""
    thread = "https://forums.example/topic/38490-ppe-reloaded"
    found = eetlist.Listed(eetlist.parse(page(native=
        item(" v1.01 or above", "Portraits Portraits Everywhere", "https://github.com/d/PPE/")
        + item("", "Portraits Portraits Everywhere RELOADED", thread))))
    got = found.find(urls=["https://github.com/d/PPE", thread],
                     names=["Portraits Portraits Everywhere"])
    assert got is not None and got.minimum == "1.01"
    assert found.find(urls=["https://github.com/d/PPE", thread]) is None
