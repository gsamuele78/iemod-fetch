"""
Where a mod goes that krion64 does not place (ADR-0085).

A player's HPS Portraits Project, whose readme says to install it after
EET_end, was planned first of all, before the EET core: nothing placed it, so
it took the place of its line in the selection.
"""
import json

import pytest

from iemod_fetch.ordering import EET_LOG, PRE_EET_LOG, OrderIndex, plan_order
from iemod_fetch.rules import RuleSet

CATEGORIES = ("PRE EET BGEE MODS", "EET STARTS HERE", "QUEST MODS BG2", "NEW NPC MODS",
              "PRE-TACTICAL TWEAKS", "TACTICAL MODS", "PORTRAITS", "EET FINALIZATION",
              "POST EET")
PLACED = {"eet": "EET STARTS HERE", "quest": "QUEST MODS BG2", "npcmod": "NEW NPC MODS",
          "cdtweaks": "PRE-TACTICAL TWEAKS", "scs": "TACTICAL MODS",
          "eetend": "EET FINALIZATION"}


@pytest.fixture
def index(tmp_path):
    root = tmp_path / "krion"
    (root / "mods").mkdir(parents=True)
    (root / "categories.json").write_text(json.dumps(
        {"categories": {name: {} for name in CATEGORIES}}))
    for tp2, category in PLACED.items():
        (root / "mods" / f"{tp2}.json").write_text(json.dumps(
            {"t": tp2, "c": category, "ord": 10}))
    return OrderIndex.load(str(root))


def planned(tmp_path, index, mods, ruleset=None, role=EET_LOG):
    log = tmp_path / role
    log.write_text("".join(f"~{m}\\{m}.tp2~ #0 #0 // {m}\n" for m in mods))
    plan = plan_order([(str(log), role)], index, ruleset)
    return plan, [u.key for u in plan.logs[role]]


def authored(folder, type_=None, after=(), before=()):
    ruleset = RuleSet()
    ruleset.add_metadata_order(folder, before, after, type_=type_)
    return ruleset


def reason(plan, key):
    return next(u.placed_by for units in plan.logs.values() for u in units if u.key == key)


def test_a_mod_nothing_places_does_not_go_before_the_eet_core(tmp_path, index):
    plan, order = planned(tmp_path, index, ["mystery", "eet", "quest", "cdtweaks",
                                            "scs", "eetend"])
    assert order == ["eet", "quest", "mystery", "cdtweaks", "scs", "eetend"]
    assert reason(plan, "mystery").startswith("position not known")
    assert plan.unranked == []


def test_one_chosen_after_the_core_stays_where_it_was(tmp_path, index):
    plan, order = planned(tmp_path, index, ["eet", "scs", "mystery", "eetend"])
    assert order == ["eet", "scs", "mystery", "eetend"]
    assert plan.unranked == ["mystery"]


def test_the_bgee_phase_is_left_alone(tmp_path, index):
    _plan, order = planned(tmp_path, index, ["mystery", "quest"], role=PRE_EET_LOG)
    assert order[0] == "mystery"


@pytest.mark.parametrize("type_, after, expected", [
    ("Portraits", (), ["eet", "quest", "scs", "mystery", "eetend"]),
    # category names as HPS's ini writes them, spaces folded by the parser
    (None, ("questmods", "npcmods", "tweaksmods"),
     ["eet", "quest", "mystery", "scs", "eetend"]),
    ("Quest", (), ["eet", "quest", "mystery", "scs", "eetend"]),
    ("Story, Quest", (), ["eet", "quest", "mystery", "scs", "eetend"]),
])
def test_its_own_ini_places_it_by_type_and_categories(tmp_path, index, type_, after,
                                                      expected):
    plan, order = planned(tmp_path, index, ["mystery", "eet", "quest", "scs", "eetend"],
                          authored("mystery", type_, after))
    assert order == expected
    assert "ini" in reason(plan, "mystery")


def test_after_eet_end_in_its_ini_puts_it_there(tmp_path, index):
    _plan, order = planned(tmp_path, index, ["mystery", "eet", "eetend"],
                           authored("mystery", after=("eet_end",)))
    assert order == ["eet", "eetend", "mystery"]


def test_hps_goes_after_eet_end_as_its_readme_says(tmp_path, index):
    """Whether or not its ini, shipped only inside the release, is there."""
    for ruleset in (None, authored("hps_portraits_project", "Portraits",
                                   ("questmods", "npcmods"))):
        plan, order = planned(tmp_path, index,
                              ["hps_portraits_project", "eet", "quest", "scs", "eetend"],
                              ruleset)
        assert order == ["eet", "quest", "scs", "eetend", "hpsportraitsproject"]
        assert "readme" in reason(plan, "hpsportraitsproject")


def test_a_rule_still_decides_over_the_ini(tmp_path, index):
    ruleset = authored("mystery", "Portraits")
    ruleset.add_metadata_order("mystery", ("scs",), ())
    _plan, order = planned(tmp_path, index, ["mystery", "eet", "scs", "eetend"], ruleset)
    assert order == ["eet", "mystery", "scs", "eetend"]


def test_what_krion_places_does_not_move_for_its_ini(tmp_path, index):
    _plan, order = planned(tmp_path, index, ["eet", "quest", "scs", "eetend"],
                           authored("quest", "Portraits"))
    assert order == ["eet", "quest", "scs", "eetend"]
