"""
EE Fixpack on both games of an EET build (ADR-0091): EET's readme allows it on
BG2:EE before its core and on BG:EE + SoD; the wizard had one box for it, and
a preset asking for both lost one.
"""
import json
from pathlib import Path

import pytest

from iemod_fetch import api
from iemod_fetch.choices import on_bg2ee

FIX = "eefixpack/setup-eefixpack.tp2"
EET = "eet/eet.tp2"
MARKED = [(FIX, 0), (on_bg2ee(FIX), 0), (EET, 0)]
CATEGORIES = ("PRE EET BGEE MODS", "EET STARTS HERE", "EET FINALIZATION")


def data(tmp_path):
    krion = tmp_path / "krion"
    (krion / "mods").mkdir(parents=True)
    (krion / "categories.json").write_text(json.dumps(
        {"categories": {name: {} for name in CATEGORIES}}))
    for tp2, category, path in (("eefixpack", CATEGORIES[0], FIX), ("eet", CATEGORIES[1], EET)):
        (krion / "mods" / f"{tp2}.json").write_text(json.dumps(
            {"t": tp2, "c": category, "ord": 10,
             "co": [{"n": "Core", "cn": 0, "wc": 0, "wp": path}]}))
    catalogue = tmp_path / "lcc.json"
    catalogue.write_text(json.dumps({"mods": [
        {"tp2": "eefixpack", "name": "EE Fixpack", "games": ["BGEE", "BG2EE", "EET"]},
        {"tp2": "eet", "name": "EET", "games": ["EET"]}]}))
    return {"order_catalogue": str(krion), "catalogues": str(catalogue)}


def installs(path):
    return {i.game: [(c.tp2.lower(), c.component) for c in i.components]
            for i in api.load_selection(path).installs}


@pytest.mark.parametrize("chosen, bgee, eet", [
    (MARKED, [(FIX, 0)], [(FIX, 0), (EET, 0)]),
    ([(FIX, 0), (EET, 0)], [(FIX, 0)], [(EET, 0)]),          # not asked: as before
])
def test_the_copy_is_the_eet_installs_own(tmp_path, chosen, bgee, eet):
    path = api.save_selection(str(tmp_path), "EET", chosen,
                              order_catalogue=data(tmp_path)["order_catalogue"])
    assert installs(path) == {"BGEE": bgee, "EET": eet}


def test_a_preset_asking_for_both_keeps_both(tmp_path):
    order = data(tmp_path)["order_catalogue"]
    saved = api.save_selection(str(tmp_path), "EET", MARKED, order_catalogue=order)
    got = api.import_selection(saved, "EET", known_tp2s=[FIX, EET])
    assert sorted(map(tuple, got["chosen"])) == sorted(MARKED)


def test_one_install_with_it_is_as_before(tmp_path):
    preset = tmp_path / "p.json"
    preset.write_text(json.dumps({"schema_version": 1, "installs": [
        {"game": "EET", "components": [{"tp2": FIX, "component": 0},
                                       {"tp2": EET, "component": 0}]}]}))
    got = api.import_selection(str(preset), "EET", known_tp2s=[FIX, EET])
    assert sorted(map(tuple, got["chosen"])) == sorted([(FIX, 0), (EET, 0)])


def test_the_page_is_told_the_fixpack_can_go_on_both(tmp_path):
    given = data(tmp_path)
    for game, offered in (("EET", {"eefixpack"}), ("BG2EE", set())):
        mods = api.mod_choices(game, catalogues=[given["catalogues"]],
                               krion=given["order_catalogue"],
                               data_dir=str(tmp_path / "x"))
        assert {m["key"] for m in mods if m.get("bg2ee_too")} == offered


def test_both_logs_install_it_the_eet_one_before_the_core(tmp_path):
    result = api.write_install_plan(
        "EET", MARKED, folder=str(tmp_path), target=str(tmp_path / "Mods"),
        order_catalogue=data(tmp_path)["order_catalogue"], data_dir=str(tmp_path / "x"))
    logs = {Path(path).name: Path(path).read_text(encoding="utf-8").lower()
            for path in result["logs"]}
    assert "eefixpack" in logs["WeiDU-BGEE.log"]
    assert logs["WeiDU.log"].index("eefixpack") < logs["WeiDU.log"].index("eet.tp2")
    assert result["violations"] == []


def test_a_preset_of_both_resaved_untouched_keeps_the_bg2ee_copy(tmp_path):
    """The case that was lost: load it, save it, touch nothing."""
    order = data(tmp_path)["order_catalogue"]
    preset = tmp_path / "preset.json"
    preset.write_text(json.dumps({"schema_version": 1, "installs": [
        {"game": "BGEE", "components": [{"tp2": FIX, "component": 0}]},
        {"game": "EET", "components": [{"tp2": FIX, "component": 0},
                                       {"tp2": EET, "component": 0}]}]}))
    got = api.import_selection(str(preset), "EET", known_tp2s=[FIX, EET])
    saved = api.save_selection(str(tmp_path / "p"), "EET",
                               [tuple(pair) for pair in got["chosen"]], order_catalogue=order)
    assert installs(saved) == {"BGEE": [(FIX, 0)], "EET": [(FIX, 0), (EET, 0)]}


def test_a_copy_with_nothing_for_bgee_stays_two_installs(tmp_path):
    order = data(tmp_path)["order_catalogue"]
    path = api.save_selection(str(tmp_path), "EET", [(on_bg2ee(FIX), 0), (EET, 0)],
                              order_catalogue=order)
    assert installs(path) == {"BGEE": [], "EET": [(FIX, 0), (EET, 0)]}


def test_without_krion64s_data_the_two_copies_are_still_two(tmp_path):
    path = api.save_selection(str(tmp_path), "EET", MARKED,
                              data_dir=str(tmp_path / "nothing"))
    assert installs(path) == {"BGEE": [(FIX, 0)], "EET": [(FIX, 0), (EET, 0)]}


def test_without_krion64s_data_and_without_a_copy_it_is_one_install(tmp_path):
    path = api.save_selection(str(tmp_path), "EET", [(FIX, 0), (EET, 0)],
                              data_dir=str(tmp_path / "nothing"))
    assert installs(path) == {"EET": [(FIX, 0), (EET, 0)]}


BOTH = [(FIX, 0), (on_bg2ee(FIX), 0), (FIX, 1), (on_bg2ee(FIX), 1), (EET, 0)]


def judged(tmp_path, tp2):
    order = data(tmp_path)["order_catalogue"]
    if tp2:
        (tmp_path / "Mods" / "eefixpack").mkdir(parents=True)
        (tmp_path / "Mods" / FIX).write_text(tp2)
    return api.selection_refusals("EET", BOTH, target=str(tmp_path / "Mods"),
                                  order_catalogue=order, data_dir=str(tmp_path / "x"))


def test_what_weidu_leaves_out_is_the_copy_of_the_game_that_refuses_it(tmp_path):
    """ADR-0092: taking it out must not take the other game's."""
    found = judged(tmp_path, "BEGIN ~zero~\nREQUIRE_PREDICATE GAME_IS ~bgee~ @1\n"
                             "BEGIN ~one~\nREQUIRE_PREDICATE GAME_IS ~bg2ee~ @1\n")
    assert sorted((i["where"], i["log"], i["chosen"]) for i in found["refused"]) == [
        ("BG2:EE", "WeiDU.log", [[on_bg2ee(FIX), 0]]), ("BG:EE", "WeiDU-BGEE.log", [[FIX, 1]])]


def test_what_stops_or_is_not_checked_on_both_is_said_for_each(tmp_path):
    found = judged(tmp_path, "BEGIN ~zero~\n")
    assert [(i["where"], i["chosen"]) for i in found["stops"]] == [
        ("BG:EE", [[FIX, 1]]), ("BG2:EE", [[on_bg2ee(FIX), 1]])]
    (tmp_path / "none").mkdir()
    assert sorted(p for p in judged(tmp_path / "none", "")["not_checked"] if p[1] == 0) == sorted(
        [FIX, 0] if key == FIX else [key, 0] for key in (FIX, on_bg2ee(FIX), EET))


def test_an_error_on_one_game_does_not_hide_the_refusal_on_the_other(tmp_path):
    order = data(tmp_path)["order_catalogue"]
    (tmp_path / "Mods" / "eefixpack").mkdir(parents=True)
    # the EET log has what it needs; on BG:EE it is missing, which a finding says
    (tmp_path / "Mods" / FIX).write_text(
        "BEGIN ~zero~\nREQUIRE_COMPONENT ~setup-eefixpack.tp2~ ~1~ @1\n"
        "REQUIRE_PREDICATE GAME_IS ~bgee~ @2\nBEGIN ~one~\n")
    chosen = [(FIX, 0), (on_bg2ee(FIX), 0), (on_bg2ee(FIX), 1), (EET, 0)]
    result = api.selection_conflicts("EET", chosen, target=str(tmp_path / "Mods"),
                                     order_catalogue=order, data_dir=str(tmp_path / "x"))
    assert "depends" in [f["kind"] for f in result["findings"] if f["severity"] == "error"]
    assert [i["chosen"] for i in result["refusals"]["refused"]] == [[[on_bg2ee(FIX), 0]]]
