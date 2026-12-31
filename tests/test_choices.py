"""
What a player chooses from (M3 phase 2, ADR-0035): each mod's components, from
its own tp2 once staged, else from krion64's records - which carry 1,471 of
the 1,529 components WeiDU lists for 105 real mods (docs/TESTING.md).
"""
import json
import os

import pytest

from iemod_fetch import api
from iemod_fetch.choices import (
    AWAITED,
    KRION,
    TP2,
    folder_key,
    from_described,
    from_krion,
    merged,
)
from iemod_fetch.errors import ConfigError

HERE = os.path.dirname(__file__)
LCC = os.path.join(HERE, "data", "lcc-sample.json")

BG1UB = {"t": "bg1ub", "co": [
    {"n": "Ice Island Level Two Restoration", "cn": 0, "wc": 0, "wp": "bg1ub\\setup-bg1ub.tp2"},
    {"n": "Portraits: classic", "cn": 1, "wc": 10, "wp": "bg1ub/setup-bg1ub.tp2", "g": 7,
     "scn": "Portraits"},
    {"n": "Portraits: new", "cn": 2, "wc": 11, "wp": "bg1ub/setup-bg1ub.tp2", "g": 7,
     "scn": "Portraits"},
    {"n": "Needs the first", "cn": 3, "wc": 20, "wp": "bg1ub/setup-bg1ub.tp2", "rd": 0},
    {"n": "Removed long ago", "cn": 4, "wc": 30, "wp": "bg1ub/setup-bg1ub.tp2", "gone": True},
    "not a component", {"n": "no number", "wp": "bg1ub/setup-bg1ub.tp2"},
]}


def test_krion64_records_give_numbers_exclusive_groups_and_needs():
    (tp2,) = from_krion([BG1UB])["bg1ub"]
    assert tp2.tp2 == "bg1ub/setup-bg1ub.tp2" and tp2.origin == KRION
    by = {c.number: c for c in tp2.components}
    assert sorted(by) == [0, 10, 11, 20]                     # gone and broken left out
    assert by[10].exclusive == by[11].exclusive == "g:7" and by[10].subgroup == "Portraits"
    # rd is an index into co[] that goes stale when the list grows: never a tick
    assert by[0].exclusive == "" and by[20].requires == [] and by[20].may_need == [0]


def test_a_staged_tp2_names_its_subgroups_and_hides_deprecated():
    described = [{"tp2": "bg1ub/setup-bg1ub.tp2", "components": [
        {"number": 0, "name": "Restoration", "title": "Restoration", "subgroup": None},
        {"number": 10, "name": "Portraits -> classic", "title": "classic",
         "subgroup": "Portraits", "forced": True},
        {"number": 30, "name": "Old", "title": "Old", "deprecated": True}]}]
    (tp2,) = from_described(described)["bg1ub"]
    assert tp2.origin == TP2 and [c.number for c in tp2.components] == [0, 10]
    assert tp2.components[1].exclusive == "sub:Portraits" and tp2.components[1].forced
    assert tp2.components[1].name == "classic"


def test_the_staged_tp2_replaces_krion64_for_its_mod_only():
    staged = from_described([{"tp2": "bg1ub/setup-bg1ub.tp2", "components": []}])
    krion = from_krion([BG1UB, {"co": [{"wc": 0, "n": "x", "wp": "other/other.tp2"}]}])
    both = merged(staged, krion)
    assert both["bg1ub"][0].origin == TP2 and both["other"][0].origin == KRION


def test_a_folder_key_is_the_catalogues_key():
    assert folder_key("BG1UB\\Setup-BG1UB.tp2") == folder_key("bg1ub/x.tp2")


# ------------------------------------------------------------------ the api
def krion_dir(tmp_path, *records):
    root = tmp_path / "krion"
    (root / "mods").mkdir(parents=True)
    for number, record in enumerate(records):
        (root / "mods" / f"{number}.json").write_text(json.dumps(record))
    return str(root)


def test_mod_choices_carry_their_components_and_where_they_come_from(tmp_path):
    mods = api.mod_choices("BGEE", catalogues=[LCC], krion=krion_dir(tmp_path, BG1UB),
                           data_dir=str(tmp_path / "no-cache"))
    by = {m["key"]: m for m in mods}
    assert "bg1ub" in by and "impasylum" not in by          # BG2/BGT only: not BGEE
    (tp2,) = by["bg1ub"]["tp2s"]
    assert tp2["origin"] == "krion64" and len(tp2["components"]) == 4
    assert all(m["tp2s"] == [] for k, m in by.items() if k != "bg1ub")


def test_a_staged_mod_offers_what_its_own_tp2_says(tmp_path):
    target = tmp_path / "Mods" / "bg1ub"
    target.mkdir(parents=True)
    (target / "setup-bg1ub.tp2").write_text("BEGIN ~Only this~ DESIGNATED 5\n")
    mods = api.mod_choices("BGEE", target=str(tmp_path / "Mods"), catalogues=[LCC],
                           krion=krion_dir(tmp_path, BG1UB), data_dir=str(tmp_path / "x"))
    (tp2,) = next(m for m in mods if m["key"] == "bg1ub")["tp2s"]
    assert tp2["origin"] == "tp2"
    assert [(c["number"], c["name"]) for c in tp2["components"]] == [(5, "Only this")]


def test_a_saved_selection_is_one_the_cli_reads(tmp_path):
    path = api.save_selection(str(tmp_path), "bgee",
                              [("bg1ub/setup-bg1ub.tp2", 0), ("bg1ub/setup-bg1ub.tp2", 10)],
                              labels={("bg1ub/setup-bg1ub.tp2", 0): "Restoration"})
    (install,) = api.load_selection(path).installs
    assert install.game == "BGEE"
    assert [(c.tp2, c.component, c.label) for c in install.components] == [
        ("bg1ub/setup-bg1ub.tp2", 0, "Restoration"), ("bg1ub/setup-bg1ub.tp2", 10, "")]


def test_a_selection_leaving_its_folder_is_refused_before_anything_is_written(tmp_path):
    with pytest.raises(ConfigError):
        api.save_selection(str(tmp_path), "EET", [("../../evil.tp2", 0)])
    assert not (tmp_path / api.SELECTION_FILE).exists()


# --------------------------------------------- review follow-ups (#32)
def test_a_component_listed_twice_is_offered_once():
    twice = {"co": [{"n": "a", "wc": 1, "wp": "m/m.tp2"}, {"n": "a again", "wc": 1,
                                                           "wp": "M/M.TP2"}]}
    (tp2,) = from_krion([twice, twice])["m"]
    assert [(c.number, c.name) for c in tp2.components] == [(1, "a")]


def test_a_name_with_a_tilde_or_a_line_break_is_saved_as_one_line(tmp_path):
    path = api.save_selection(str(tmp_path), "EET", [("bg1npc/setup-bg1npc.tp2", 110)],
                              labels={("bg1npc/setup-bg1npc.tp2", 110):
                                      "Banter Timing: Normal (~27 min)\nsecond line"})
    (install,) = api.load_selection(path).installs
    assert install.components[0].label == "Banter Timing: Normal (-27 min) second line"


def test_a_tp2_path_selection_json_refuses_is_marked_not_offered(tmp_path):
    record = {"co": [{"n": "x", "wc": 0, "wp": "OUT, BRIEF CANDLEKEEP!/setup~x.tp2"}]}
    catalogue = tmp_path / "lcc.json"
    catalogue.write_text(json.dumps({"mods": [{"name": "Odd", "tp2": "OUT, BRIEF CANDLEKEEP!",
                                               "games": ["EET"]}]}))
    mods = api.mod_choices("EET", catalogues=[str(catalogue)],
                           krion=krion_dir(tmp_path, record), data_dir=str(tmp_path / "x"))
    (tp2,) = mods[0]["tp2s"]
    assert "unsafe" in tp2["refused"]


def test_a_failed_write_leaves_no_temporary_file(tmp_path, monkeypatch):
    def broken(src, dst):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError):
        api.save_selection(str(tmp_path), "EET", [("m/m.tp2", 0)])
    assert os.listdir(tmp_path) == []


def test_a_copy_fetched_before_lcc_docs_date_is_maybe_updated(tmp_path):
    """ADR-0044: the day this tool fetched the copy (install.State), not the
    tp2's mtime - a zip unpacks with today's, a tar with the archive's."""
    mods_dir = tmp_path / "Mods"
    (mods_dir / "bg1ub").mkdir(parents=True)
    (mods_dir / "bg1ub" / "setup-bg1ub.tp2").write_text("BEGIN ~Only this~\n")
    state = {"version": 1, "mods": {"bg1ub": {"installed_at": "2025-08-01T09:00:00Z"}}}
    (mods_dir / ".iemod-fetch-state.json").write_text(json.dumps(state))
    mods = api.mod_choices("BGEE", target=str(mods_dir), catalogues=[LCC],
                           krion=krion_dir(tmp_path, BG1UB), data_dir=str(tmp_path / "x"))
    bg1ub = next(m for m in mods if m["key"] == "bg1ub")
    assert bg1ub["maybe_updated"] and bg1ub["fetched"] == "2025-08-01"
    assert bg1ub["last_update"] == "2025-08-25"
    assert bg1ub["page"] == "https://www.pocketplane.net/bg1-unfinished-business/"
    assert bg1ub["update_available"] is not True        # a date says no version


def test_a_copy_put_there_by_hand_has_no_day_and_no_mark(tmp_path):
    mods_dir = tmp_path / "Mods"
    (mods_dir / "bg1ub").mkdir(parents=True)
    (mods_dir / "bg1ub" / "setup-bg1ub.tp2").write_text("BEGIN ~Only this~\n")
    mods = api.mod_choices("BGEE", target=str(mods_dir), catalogues=[LCC],
                           krion=krion_dir(tmp_path, BG1UB), data_dir=str(tmp_path / "x"))
    bg1ub = next(m for m in mods if m["key"] == "bg1ub")
    assert bg1ub["fetched"] is None and not bg1ub["maybe_updated"]


def _fetched_state(mods_dir, **fields):
    entry = {"installed_at": "2025-08-01T09:00:00Z", **fields}
    (mods_dir / ".iemod-fetch-state.json").write_text(
        json.dumps({"version": 1, "mods": {"bg1ub": entry}}))


def _bg1ub(tmp_path, mods_dir):
    krion = tmp_path / "krion"
    if not krion.exists():
        krion = krion_dir(tmp_path, BG1UB)
    mods = api.mod_choices("BGEE", target=str(mods_dir), catalogues=[LCC],
                           krion=str(krion), data_dir=str(tmp_path / "x"))
    return next(m for m in mods if m["key"] == "bg1ub")


def test_a_record_whose_folder_is_gone_marks_nothing(tmp_path):
    """Review of #122: the record outlives a folder the player deleted."""
    mods_dir = tmp_path / "Mods"
    mods_dir.mkdir()
    _fetched_state(mods_dir)
    assert not _bg1ub(tmp_path, mods_dir)["maybe_updated"]


def test_a_copy_replaced_by_hand_with_another_version_marks_nothing(tmp_path):
    """Review of #122: a newer release unpacked over the folder keeps the old
    record (the runner skips it as installed); its tp2 VERSION tells."""
    mods_dir = tmp_path / "Mods"
    (mods_dir / "bg1ub").mkdir(parents=True)
    (mods_dir / "bg1ub" / "setup-bg1ub.tp2").write_text("VERSION ~v18~\nBEGIN ~One~\n")
    _fetched_state(mods_dir, mod_version="v17", tp2_file="setup-bg1ub.tp2")
    assert not _bg1ub(tmp_path, mods_dir)["maybe_updated"]
    (mods_dir / "bg1ub" / "setup-bg1ub.tp2").write_text("VERSION ~v17~\nBEGIN ~One~\n")
    assert _bg1ub(tmp_path, mods_dir)["maybe_updated"]       # the copy fetched, still there


def test_krion64s_day_comes_from_the_cache_record(tmp_path):
    data = tmp_path / "data"
    (data / "krion64" / "data").mkdir(parents=True)
    (data / "krion64" / "data" / "version_cache.json").write_text("{}")
    (data / "sources.json").write_text(json.dumps(
        {"krion64": {"commit": "abc", "date": "2026-10-22T20:41:00Z"}}))
    mods = api.mod_choices("BGEE", catalogues=[LCC], krion=krion_dir(tmp_path, BG1UB),
                           data_dir=str(data))
    assert {m["krion_date"] for m in mods} == {"2026-10-22"}
    (tmp_path / "elsewhere.json").write_text("{}")
    other = api.mod_choices("BGEE", catalogues=[LCC], data_dir=str(data),
                            releases=str(tmp_path / "elsewhere.json"))
    assert {m["krion_date"] for m in other} == {None}     # not the cache's: no day


# ---------------- a newer release for a downloaded copy, in the wizard (ADR-0079)
UB_ASSET = "https://github.com/Pocket-Plane-Group/bg1ub/releases/download/v17/bg1ub.zip"


def _with_release(tmp_path, mods_dir, tag="v18", archived=False, **fields):
    record = {"url": UB_ASSET, "origin": "release-asset", "version": "v17",
              "mod_version": "v17", "tp2_file": "setup-bg1ub.tp2"} | fields
    (mods_dir / "bg1ub").mkdir(parents=True, exist_ok=True)
    (mods_dir / "bg1ub" / "setup-bg1ub.tp2").write_text(
        f"VERSION ~{record['mod_version']}~\nBEGIN ~One~\n")
    _fetched_state(mods_dir, **record)
    releases = tmp_path / "vc.json"
    releases.write_text(json.dumps({"Pocket-Plane-Group/bg1ub": {
        "tag": tag, "release_date": "2026-11-02", "archived": archived}}))
    mods = api.mod_choices("BGEE", target=str(mods_dir), catalogues=[LCC],
                           krion=krion_dir(tmp_path, BG1UB), releases=str(releases),
                           data_dir=str(tmp_path / "x"))
    return next(m for m in mods if m["key"] == "bg1ub")


def test_a_downloaded_copy_with_a_newer_release_reads_as_an_update(tmp_path):
    """The wizard's "Updates available" stayed empty: it passes no WeiDU.log."""
    bg1ub = _with_release(tmp_path, tmp_path / "Mods")
    assert bg1ub["update_available"] is True
    assert bg1ub["newer"]["version"] == "v18" and bg1ub["newer"]["installed"] == "v17"


def test_a_downloaded_copy_of_the_latest_release_is_up_to_date(tmp_path):
    bg1ub = _with_release(tmp_path, tmp_path / "Mods", tag="v17")
    assert bg1ub["update_available"] is False and not bg1ub["newer"]


def test_versions_that_cannot_be_ranked_are_unknown_and_said(tmp_path):
    bg1ub = _with_release(tmp_path, tmp_path / "Mods", tag="v1_Beta260923",
                          url="https://forum/x.zip", origin="url", version=None,
                          mod_version="EAOB.9")
    assert bg1ub["update_available"] is None and not bg1ub["newer"]
    assert "cannot be compared" in bg1ub["newer_note"]


def test_a_copy_not_downloaded_by_this_tool_is_not_judged(tmp_path):
    mods_dir = tmp_path / "Mods"
    (mods_dir / "bg1ub").mkdir(parents=True)
    (mods_dir / "bg1ub" / "setup-bg1ub.tp2").write_text("VERSION ~v17~\nBEGIN ~One~\n")
    releases = tmp_path / "vc.json"
    releases.write_text(json.dumps({"Pocket-Plane-Group/bg1ub": {"tag": "v18"}}))
    mods = api.mod_choices("BGEE", target=str(mods_dir), catalogues=[LCC],
                           krion=krion_dir(tmp_path, BG1UB), releases=str(releases),
                           data_dir=str(tmp_path / "x"))
    bg1ub = next(m for m in mods if m["key"] == "bg1ub")
    assert bg1ub["update_available"] is None and not bg1ub.get("newer")


def test_a_staged_mods_own_tp2_says_its_languages_and_wins(tmp_path):
    """The catalogue may be out of date; the tp2 is exact (and a tp2 with no
    LANGUAGE has no text to translate)."""
    root = tmp_path / "Mods"
    (root / "bg1ub").mkdir(parents=True)
    (root / "bg1ub" / "setup-bg1ub.tp2").write_text(
        'BACKUP ~x~\nAUTHOR ~y~\nLANGUAGE ~Italiano~ ~italian~ ~bg1ub/tra/italian/setup.tra~\n'
        'LANGUAGE ~Polski~ ~polish~ ~bg1ub/tra/polish/setup.tra~\n'
        'BEGIN ~A~\n')
    (root / "quiet").mkdir()
    (root / "quiet" / "quiet.tp2").write_text("BACKUP ~x~\nAUTHOR ~y~\nBEGIN ~Only~\n")
    lcc = tmp_path / "lcc.json"
    lcc.write_text(json.dumps([
        {"tp2": "bg1ub", "name": "BG1UB", "games": ["BGEE"], "languages": ["en"]},
        {"tp2": "quiet", "name": "Quiet", "games": ["BGEE"], "languages": ["ru"]},
        {"tp2": "other", "name": "Other", "games": ["BGEE"], "languages": ["ru"]}]))
    mods = {m["key"]: m for m in api.mod_choices(
        "BGEE", target=str(root), catalogues=[str(lcc)], data_dir=str(tmp_path / "x"))}
    assert mods["bg1ub"]["languages"] == ["it_IT", "pl_PL"]
    assert mods["bg1ub"]["languages_from"] == ["tp2"] and not mods["bg1ub"]["text_free"]
    assert mods["quiet"]["languages"] == [] and mods["quiet"]["text_free"]
    assert mods["other"]["languages"] == ["ru_RU"] and not mods["other"]["text_free"]
    assert api.language_verdict(mods["quiet"]["languages"], ["it_IT"],
                                text_free=mods["quiet"]["text_free"]) == "no text"


def test_an_empty_tp2_is_not_a_mod_without_text(tmp_path):
    """Review of #183: no LANGUAGE because there is nothing at all is not
    "no text": its languages stay unknown."""
    root = tmp_path / "Mods"
    (root / "empty").mkdir(parents=True)
    (root / "empty" / "empty.tp2").write_text("")
    lcc = tmp_path / "lcc.json"
    lcc.write_text(json.dumps([{"tp2": "empty", "name": "Empty", "games": ["BGEE"]}]))
    (mod,) = [m for m in api.mod_choices("BGEE", target=str(root), catalogues=[str(lcc)],
                                         data_dir=str(tmp_path / "x")) if m["key"] == "empty"]
    assert not mod["text_free"]


def test_an_archived_repository_is_not_offered_in_the_wizard_as_in_the_run(tmp_path):
    """Review of #192: one lookup for both - the run never offers an archived one."""
    bg1ub = _with_release(tmp_path, tmp_path / "Mods", archived=True)
    assert not bg1ub["newer"] and bg1ub["update_available"] is not True


def test_a_manifest_entry_pinned_to_an_asset_is_never_offered(tmp_path):
    """Review of #192: available.py passed sha256 and release_tag, not asset."""
    mods_dir = tmp_path / "Mods"
    manifest = tmp_path / "mod_downloads.json"
    manifest.write_text(json.dumps({"mods": [{
        "name": "BG1UB", "tp2": "bg1ub", "github": "Pocket-Plane-Group/bg1ub",
        "asset": "bg1ub.zip"}]}))
    (mods_dir / "bg1ub").mkdir(parents=True)
    (mods_dir / "bg1ub" / "setup-bg1ub.tp2").write_text("VERSION ~v17~\nBEGIN ~One~\n")
    _fetched_state(mods_dir, url=UB_ASSET, origin="release-asset", version="v17",
                   mod_version="v17", tp2_file="setup-bg1ub.tp2")
    releases = tmp_path / "vc.json"
    releases.write_text(json.dumps({"Pocket-Plane-Group/bg1ub": {"tag": "v18"}}))
    mods = api.mod_choices("BGEE", manifest=str(manifest), target=str(mods_dir),
                           catalogues=[LCC], krion=krion_dir(tmp_path, BG1UB),
                           releases=str(releases), data_dir=str(tmp_path / "x"))
    bg1ub = next(m for m in mods if m["key"] == "bg1ub")
    assert not bg1ub["newer"] and bg1ub["update_available"] is not True
    assert {"origin": "manifest", "github": "Pocket-Plane-Group/bg1ub",
            "asset": "bg1ub.zip"} in bg1ub["sources"]


def test_where_the_copy_came_from_reaches_the_wizard(tmp_path):
    bg1ub = _with_release(tmp_path, tmp_path / "Mods")
    assert bg1ub["copy_from"] == "pocket-plane-group/bg1ub"
    (tmp_path / "b").mkdir()
    forum = _with_release(tmp_path / "b", tmp_path / "b" / "Mods", url="https://forum/x.zip",
                          origin="url")
    assert forum["copy_from"] == ""


# ------------------------------------ rd is a position, and positions move
def test_what_the_tp2_says_a_component_needs_is_required():
    """SCS writes its AI requirement with an OR; krion64's `rd` for it pointed,
    eight positions late, at "Ammo Removal"."""
    from iemod_fetch.tp2 import own_needs
    tp2 = '''
BEGIN ~init~ DESIGNATED 5900
BEGIN ~smarter~ DESIGNATED 6000
REQUIRE_PREDICATE MOD_IS_INSTALLED "setup-stratagems.tp2" 5900 || IS_AN_INT stratagems_component_5900_installed @16025
BEGIN ~plain~ DESIGNATED 6010
REQUIRE_COMPONENT ~stratagems/setup-stratagems.tp2~ ~5900~ @1
BEGIN ~predicate~ DESIGNATED 6020
REQUIRE_PREDICATE (MOD_IS_INSTALLED ~setup-stratagems.tp2~ ~5900~) @1
BEGIN ~either of two~ DESIGNATED 6030
REQUIRE_PREDICATE MOD_IS_INSTALLED ~setup-stratagems.tp2~ 5900 || MOD_IS_INSTALLED ~setup-stratagems.tp2~ 6000 @1
BEGIN ~another mod, or not installed~ DESIGNATED 6040
REQUIRE_COMPONENT ~other.tp2~ 0 @1
BEGIN ~SCS 6100: 5900, and 6000 or 6020~ DESIGNATED 6100
REQUIRE_PREDICATE (MOD_IS_INSTALLED "setup-stratagems.tp2" 5900 || IS_AN_INT stratagems_component_5900_installed) && (MOD_IS_INSTALLED "setup-stratagems.tp2" 6000 || MOD_IS_INSTALLED "setup-stratagems.tp2" 6020) @1
BEGIN ~the flag of another component is no need~ DESIGNATED 6110
REQUIRE_PREDICATE MOD_IS_INSTALLED "setup-stratagems.tp2" 5900 || IS_AN_INT stratagems_component_6000_installed @1
REQUIRE_PREDICATE !MOD_IS_INSTALLED ~setup-stratagems.tp2~ 5900 @1
'''
    assert own_needs(tp2, "stratagems/setup-stratagems.tp2") == {
        6000: [5900], 6010: [5900], 6020: [5900], 6100: [5900]}


def test_a_staged_mods_needs_reach_the_page(tmp_path):
    folder = tmp_path / "Mods" / "m"
    folder.mkdir(parents=True)
    (folder / "setup-m.tp2").write_text(
        "BACKUP ~x~\nAUTHOR ~a~\nBEGIN ~base~ DESIGNATED 0\n"
        "BEGIN ~on top~ DESIGNATED 1\nREQUIRE_COMPONENT ~setup-m.tp2~ 0 ~needs it~\n")
    catalogue = tmp_path / "mods.json"
    catalogue.write_text(json.dumps({"mods": [{"tp2": "m", "name": "m", "games": ["BGEE"]}]}))
    mods = api.mod_choices("BGEE", target=str(tmp_path / "Mods"), catalogues=[str(catalogue)],
                           data_dir=str(tmp_path / "x"))
    (tp2,) = next(m for m in mods if m["key"] == "m")["tp2s"]
    assert [c["requires"] for c in tp2["components"]] == [[], [0]]


# ------------------------------------------------ the EET list (ADR-0084)
def eet_catalogue(tmp_path):
    path = tmp_path / "eet-mods.json"
    path.write_text(json.dumps({"mods": [
        {"tp2": "bg1ub", "name": "BG1 Unfinished Business", "games": ["EET"], "urls": []},
        {"tp2": "elsewhere", "name": "Elsewhere", "games": ["EET"], "urls": []}]}))
    return str(path)


def eet_data(tmp_path, minimum):
    folder = tmp_path / "data" / "eet-list"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "EET-Compatibility-List.html").write_text(
        '<a id="bgee"></a><ul><li><a href="https://x.example/q">Other</a></li></ul>'
        '<a id="native"></a><ul><li><a href="https://x.example/u">BG1 Unfinished Business</a>'
        f' v{minimum} or above</li></ul>')
    return str(tmp_path / "data")


@pytest.mark.parametrize("on_disk, minimum, said", [
    ("v14", "16", "older"), ("v17", "16", "ok"), ("v16", "16", "ok"),
    ("final", "16", "unknown"), (None, "16", None),
])
def test_a_mod_says_whether_the_eet_list_has_it_and_from_which_version(
        tmp_path, on_disk, minimum, said):
    target = tmp_path / "Mods"
    target.mkdir()
    if on_disk:
        (target / "bg1ub").mkdir()
        (target / "bg1ub" / "setup-bg1ub.tp2").write_text(
            f"VERSION ~{on_disk}~\nBEGIN ~x~ DESIGNATED 0\n")
    mods = api.mod_choices("EET", target=str(target), catalogues=[eet_catalogue(tmp_path)],
                           data_dir=eet_data(tmp_path, minimum))
    by = {m["key"]: m for m in mods}
    assert by["bg1ub"]["eet_list"] == {"listed": True, "section": "native",
                                       "minimum": minimum, "copy": said,
                                    "said": f"v{minimum} or above"}
    others = [m["eet_list"] for k, m in by.items() if k != "bg1ub"]
    assert others and all(o == {"listed": False} for o in others)     # nothing hidden


def test_without_the_list_or_for_another_game_nothing_is_said(tmp_path):
    for game, data in (("BGEE", eet_data(tmp_path, "1")), ("EET", str(tmp_path / "none"))):
        mods = api.mod_choices(game, catalogues=[eet_catalogue(tmp_path)], data_dir=data)
        assert all(m["eet_list"] is None for m in mods)



def test_of_two_mods_one_entry_reaches_only_the_named_one_is_said(tmp_path):
    """Two mods of one repository: the list's entry is one of them, or unknown."""
    catalogue = tmp_path / "shared.json"
    repo = ["https://github.com/g/Magic"]
    catalogue.write_text(json.dumps({"mods": [
        {"tp2": tp2, "name": name, "games": ["EET"], "urls": repo}
        for tp2, name in (("magic", "Sara Magic"), ("magic2", "Sara Magic for BG2"))]}))
    folder = tmp_path / "data" / "eet-list"
    folder.mkdir(parents=True)
    for listed, said in (("Sara Magic", {"magic"}), ("Another name", set())):
        (folder / "EET-Compatibility-List.html").write_text(
            '<a id="bgee"></a><ul><li><a href="https://x.example/q">Q</a></li></ul>'
            f'<a id="native"></a><ul><li><a href="{repo[0]}">{listed}</a> v2 or above'
            "</li></ul>")
        mods = api.mod_choices("EET", catalogues=[str(catalogue)],
                               data_dir=str(tmp_path / "data"))
        assert {m["key"] for m in mods if (m["eet_list"] or {}).get("listed")} == said
        # the other may be the one listed: nothing is said, not "not found"
        assert all(m["eet_list"] is None for m in mods if m["key"] not in said)


def test_every_link_is_asked_of_the_list_and_unsure_says_nothing(tmp_path):
    data = tmp_path / "data" / "eet-list"
    data.mkdir(parents=True)
    (data / "EET-Compatibility-List.html").write_text(
        '<a id="bgee"></a><ul><li><a href="https://x.example/q">Other</a></li></ul>'
        '<a id="native"></a><ul>'
        '<li><a href="https://two.example/page">Listed Under Another Name</a> v1 or above'
        ' "both games"</li>'
        '<li><a href="https://x.example/one">First Of Two</a></li>'
        '<li><a href="https://x.example/two">Second Of Two</a></li></ul>')
    path = tmp_path / "mods.json"
    path.write_text(json.dumps({"mods": [
        {"tp2": "second", "name": "Second Link", "games": ["EET"],
         "urls": ["https://one.example/page", "https://two.example/page"]},
        {"tp2": "unsure", "name": "Second Of Two", "games": ["EET"],
         "urls": ["https://x.example/one"]}]}))
    mods = api.mod_choices("EET", catalogues=[str(path)], data_dir=str(tmp_path / "data"))
    by = {m["key"]: m["eet_list"] for m in mods}
    assert by["second"]["listed"] and by["second"]["said"] == 'v1 or above "both games"'
    assert by["unsure"] is None


def _listed(origin, *numbers):
    return {"key": "bg1ub", "tp2": "bg1ub/setup-bg1ub.tp2", "tp2s": [
        {"tp2": "bg1ub/setup-bg1ub.tp2", "origin": origin, "key": "bg1ub", "refused": None,
         "components": [{"number": n, "name": "x"} for n in numbers]}]}


def test_what_a_record_does_not_have_yet_is_kept_with_the_lists_name():
    mods = [_listed(KRION, 0)]
    new = ("BG1UB/setup-bg1ub.tp2", 40)
    found = api.keep_awaited(mods, [("bg1ub/setup-bg1ub.tp2", 0), new, new], {new: "New one"})
    assert found == {"kept": [("bg1ub/setup-bg1ub.tp2", 40)], "gone": [], "unlisted": [],
                     "moved": {new: ("bg1ub/setup-bg1ub.tp2", 40)}}
    known, awaited = mods[0]["tp2s"][0]["components"]
    assert known == {"number": 0, "name": "x"}                    # as it was
    assert awaited["awaited"] and awaited["label"] == "New one" and AWAITED in awaited["name"]
    assert not any(api.keep_awaited(mods, [new], {})[what] for what in ("kept", "gone", "unlisted"))


def test_a_mod_without_a_record_is_kept_and_one_in_no_source_is_not():
    mods = [{"key": "hps", "tp2": "hps/hps.tp2", "tp2s": []}]
    found = api.keep_awaited(mods, [("HPS/HPS.tp2", 0), ("HPS/HPS.tp2", 9), ("ghost/ghost.tp2", 1)])
    assert found["kept"] == [("HPS/HPS.tp2", 0), ("HPS/HPS.tp2", 9)]
    assert found["unlisted"] == [("ghost/ghost.tp2", 1)]
    (entry,) = mods[0]["tp2s"]
    assert entry["key"] == "hps" and entry["refused"] is None      # as mod_choices' own
    assert [c["name"] for c in entry["components"]] == [AWAITED, AWAITED]


def test_the_files_of_a_mod_that_is_here_are_not_added_to():
    mods = [_listed(TP2, 0)]
    found = api.keep_awaited(mods, [("bg1ub/setup-bg1ub.tp2", 40)])
    assert found["gone"] == [("bg1ub/setup-bg1ub.tp2", 40)] and not found["kept"]
    assert len(mods[0]["tp2s"][0]["components"]) == 1


def test_the_fixpacks_copy_on_bg2ee_is_the_same_mod():
    copy = api.on_bg2ee("bg1ub/setup-bg1ub.tp2")
    found = api.keep_awaited([_listed(KRION, 0)], [(copy, 0), (copy, 40)])
    assert found["kept"] == [("bg1ub/setup-bg1ub.tp2", 40)]
    assert not found["gone"] and not found["unlisted"]


def test_a_tp2_is_found_by_its_folder_and_name_too():
    """`x/x.tp2` asked for, `x/setup-x.tp2` here; another tp2 of the folder is not it."""
    asked, other = ("bg1ub/bg1ub.tp2", 0), ("bg1ub/tools.tp2", 0)
    found = api.keep_awaited([_listed(TP2, 0)], [asked, other])
    assert found["moved"] == {asked: ("bg1ub/setup-bg1ub.tp2", 0)} and found["gone"] == [other]


def test_nothing_is_added_to_a_tp2_that_cannot_be_chosen_from():
    mods = [_listed(KRION, 0)]
    mods[0]["tp2s"][0]["refused"] = "why"
    found = api.keep_awaited(mods, [("bg1ub/setup-bg1ub.tp2", 40)])
    assert found["gone"] and not found["kept"]


def test_eets_core_not_known_yet_still_asks_for_its_end():
    mods = [{"key": "eet", "tp2": "eet/eet.tp2", "tp2s": []}]
    api.keep_awaited(mods, [("EET/EET.tp2", 0)])
    assert mods[0]["tp2s"][0]["components"][0]["finished_by"] == "eetend"


def test_the_second_tp2_of_a_mod_is_found_by_its_own_folder():
    """EET's entry has EET_end's tp2 too, in a folder of its own."""
    mods = [{"key": "eet", "tp2": "eet/eet.tp2", "tp2s": [
        {"tp2": "EET_end/EET_end.tp2", "origin": KRION, "key": "eetend", "refused": None,
         "components": []}]}]
    assert api.keep_awaited(mods, [("EET_end/EET_end.tp2", 1)])["kept"] == [("EET_end/EET_end.tp2", 1)]
