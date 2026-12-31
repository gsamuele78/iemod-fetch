"""
Where a mod goes that krion64 does not place (ADR-0085).

A player's HPS Portraits Project, whose readme says to install it after
EET_end, was planned first of all, before the EET core: nothing placed it, so
it took the place of its line in the selection.
"""
import io
import json

import pytest

from iemod_fetch.kinds import KindHint
from iemod_fetch.ordering import (
    EET_LOG,
    PRE_EET_LOG,
    OrderIndex,
    plan_order,
    render_plan_summary,
)
from iemod_fetch.rules import ORDER, ModSpec, Rule, RuleSet

CATEGORIES = ("PRE EET BGEE MODS", "EET STARTS HERE", "QUEST MODS BG2", "NEW NPC MODS",
              "PRE-TACTICAL TWEAKS", "TACTICAL MODS", "PORTRAITS", "EET FINALIZATION",
              "POST EET")
PLACED = {"eet": "EET STARTS HERE", "quest": "QUEST MODS BG2", "npcmod": "NEW NPC MODS",
          "quest2": "QUEST MODS BG2",
          "cdtweaks": "PRE-TACTICAL TWEAKS", "scs": "TACTICAL MODS",
          "eetend": "EET FINALIZATION", "karatur": "PRE EET BGEE MODS"}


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


# ------------------------------------------------- review of #205
def sorting(*mods):
    """The player's Sorting Order, as the run reads it: each before the next."""
    from iemod_fetch.rules import ORDER, SORTING_ORDER, ModSpec, Rule
    ruleset = RuleSet()
    for first, then in zip(mods, mods[1:], strict=False):
        ruleset.rules.append(Rule(ORDER, ModSpec(first, first, None),
                                  (ModSpec(then, then, None),), severity="warning",
                                  direction="before", origin=SORTING_ORDER))
    return ruleset


@pytest.mark.parametrize("ruleset", [
    sorting("mystery", "eet", "scs", "eetend"),              # a saved install-order.txt
    authored("mystery", before=("eet",)),
    authored("mystery", "Portraits", before=("eet",)),
    sorting("mystery", "eet"),                               # a partial Sorting Order
], ids=["saved order", "ini Before", "ini Before and Type", "partial order"])
def test_what_must_precede_the_core_does_not_drag_it_late(tmp_path, index, ruleset):
    plan, order = planned(tmp_path, index,
                          ["mystery", "quest", "npcmod", "eet", "scs", "eetend"], ruleset)
    assert order[:2] == ["mystery", "eet"], order
    assert not plan.verified
    assert any("mystery" in line and "before the EET core" in line for line in plan.early)
    assert "position not known" not in reason(plan, "mystery")


def test_what_belongs_before_the_core_is_no_finding(tmp_path, index):
    plan, _order = planned(tmp_path, index, ["eet", "quest", "eetend"])
    assert plan.verified and plan.early == []


@pytest.mark.parametrize("after, expected", [
    (("questmods",), "npcmod"), (("tweaksmods",), "scs"),
])
def test_after_a_family_of_categories_is_after_its_last(tmp_path, after, expected):
    from iemod_fetch.kinds import ini_categories
    named = ini_categories("", after)
    assert named[-1] == {"questmods": "QUEST MODS ToB",      # the caller takes the last
                         "tweaksmods": "POST-TACTICAL TWEAKS"}[after[0]]


@pytest.mark.parametrize("word, category", [
    ("Tweak_late", "POST-TACTICAL TWEAKS"), ("Stories", "QUEST MODS BG2"),
    ("Class", "KIT & CLASS MODS"), ("Spells", "SPELL MODS"),
])
def test_the_other_words_authors_write(word, category):
    from iemod_fetch.kinds import ini_categories
    assert ini_categories(word, ()) == [category]


def test_a_quest_for_bgee_goes_with_bg1s(tmp_path, index):
    from iemod_fetch.kinds import ini_categories
    assert ini_categories("Quest", (), games=("BGEE",)) == ["QUEST MODS BG1"]


def test_a_mod_in_the_plan_wins_over_a_category_of_its_name(tmp_path, index):
    _plan, order = planned(tmp_path, index, ["eet", "items", "mystery", "eetend"],
                           authored("mystery", after=("items",)))
    assert order.index("items") < order.index("mystery")


def test_without_the_core_in_the_plan_nothing_is_said_of_it(tmp_path, index):
    plan, order = planned(tmp_path, index, ["mystery", "quest"])
    assert order[0] == "mystery" and "EET core" not in reason(plan, "mystery")


def test_listed_after_the_core_it_is_not_said_to_have_been_before(tmp_path, index):
    plan, order = planned(tmp_path, index, ["eet", "mystery", "quest", "eetend"])
    assert order[:2] == ["eet", "mystery"]
    assert "was before" not in reason(plan, "mystery")
    assert reason(plan, "mystery").startswith("position not known")


def test_an_ini_with_only_a_type_is_kept_before_the_download(tmp_path):
    from iemod_fetch.premeta import MetadataCache, Wanted
    wanted = Wanted("m", "m/m.tp2", "o/m")
    cache = MetadataCache(str(tmp_path))
    cache.entries["m:m"] = {"repo": "o/m", "path": "m/m.ini",
                            "text": "[Metadata]\nType = Portraits\n"}
    assert cache.get(wanted).type == "Portraits"


# ------------------------------------------------- review of the delta of #205
def also_after(ruleset, mod, first):
    ruleset.add_metadata_order(mod, (), (first,))
    return ruleset


def test_a_core_in_a_contradiction_does_not_wait_for_its_members(tmp_path, index):
    """An ini says `Before = EET`, something else after it: almost the whole
    install came before the EET core, a hundred lines of findings for one mod."""
    ruleset = also_after(authored("alora", before=("eet",)), "alora", "eet")
    plan, order = planned(tmp_path, index,
                          ["alora", "eet", "quest", "npcmod", "cdtweaks", "scs", "eetend"],
                          ruleset)
    assert order[0] == "eet" and order.index("eetend") > order.index("quest"), order
    assert plan.early == [] and len(plan.residual) == 1
    assert any("alora" in name for cycle in plan.cycles for name in cycle), plan.cycles


def test_a_rule_that_does_not_fix_the_place_leaves_the_label(tmp_path, index):
    ruleset = authored("mystery", before=("eetend",))
    plan, _order = planned(tmp_path, index, ["mystery", "eet", "quest", "eetend"], ruleset)
    assert reason(plan, "mystery").startswith("position not known")


def test_a_rule_that_does_move_it_is_not_called_unknown(tmp_path, index):
    ruleset = authored("mystery", after=("scs",))
    plan, order = planned(tmp_path, index, ["mystery", "eet", "scs", "eetend"], ruleset)
    assert order.index("mystery") > order.index("scs")
    assert "position not known" not in reason(plan, "mystery")


def test_a_split_mod_is_listed_once(tmp_path, index):
    log = tmp_path / EET_LOG
    log.write_text("".join(f"~{m}\\{m}.tp2~ #0 #{n} // {m}\n" for m, n in
                           (("mystery", 0), ("mystery", 1), ("eet", 0), ("eetend", 0))))
    from iemod_fetch.rules import ORDER, ModSpec, Rule
    ruleset = RuleSet()
    ruleset.rules.append(Rule(ORDER, ModSpec("mystery", "mystery", frozenset({1})),
                              (ModSpec("eetend", "eetend", None),), direction="before"))
    plan = plan_order([(str(log), EET_LOG)], index, ruleset)
    assert [name for name, _c, _w in plan.by_other] == ["mystery"]
    assert not any("mystery" in name for name in plan.unranked), plan.unranked


def test_a_placed_mod_moved_before_the_core_loses_the_reason_it_no_longer_has(tmp_path, index):
    plan, order = planned(tmp_path, index, ["mystery", "eet", "eetend"],
                          authored("mystery", "Portraits", before=("eet",)))
    assert order[0] == "mystery"
    assert reason(plan, "mystery") == "" and plan.by_other == []


def test_the_fixpack_may_precede_the_core(tmp_path, index):
    plan, order = planned(tmp_path, index, ["eefixpack", "eet", "eetend"])
    assert order[0] == "eefixpack" and plan.early == [] and plan.verified


def test_the_latest_of_what_an_ini_names_counts(tmp_path, index):
    _plan, order = planned(tmp_path, index, ["mystery", "eet", "quest", "cdtweaks", "eetend"],
                           authored("mystery", "Quest", ("tweaksmods",)))
    assert order.index("cdtweaks") < order.index("mystery")


def test_a_finding_reaches_the_installer_scripts(tmp_path, index):
    from iemod_fetch.installer import build_installer
    plan, _order = planned(tmp_path, index, ["mystery", "eet", "eetend"],
                           authored("mystery", before=("eet",)))
    assert plan.early and not plan.residual
    clean, _o = planned(tmp_path, index, ["eet", "eetend"])
    assert (build_installer(plan, "Mods").scripts["install-eet.sh"]
            != build_installer(clean, "Mods").scripts["install-eet.sh"])


# ------------------------------------------------- the third review of #205
def before_and_after(mod, other, ruleset):
    ruleset.add_metadata_order(mod, (other,), (other,))
    return ruleset


FREE = ["quest", "npcmod", "cdtweaks", "scs"]


def free_after_the_core(order):
    assert not set(FREE) & set(order[:order.index("eet")]), order


def test_a_contradiction_among_what_the_core_waits_for_does_not_hold_it(tmp_path, index):
    ruleset = before_and_after("alora", "mystery", authored("alora", before=("eet",)))
    plan, order = planned(tmp_path, index, ["alora", "mystery", "eet", *FREE, "eetend"],
                          ruleset)
    free_after_the_core(order)
    assert set(order[:2]) == {"alora", "mystery"} and order[2] == "eet", order
    assert plan.residual and plan.cycles


def test_a_pre_eet_mod_in_the_cores_contradiction_does_not_hold_it(tmp_path, index):
    ruleset = before_and_after("karatur", "eet", RuleSet())
    _plan, order = planned(tmp_path, index, ["karatur", "eet", *FREE, "eetend"], ruleset)
    free_after_the_core(order)


def test_the_core_still_waits_for_what_is_only_before_it(tmp_path, index):
    """alora before and after EET, mystery before it: mystery stays first."""
    ruleset = before_and_after("alora", "eet", authored("mystery", before=("eet",)))
    _plan, order = planned(tmp_path, index, ["alora", "mystery", "eet", *FREE, "eetend"],
                           ruleset)
    assert order[:2] == ["mystery", "eet"], order


def test_a_contradiction_is_reported_once(tmp_path, index):
    ruleset = before_and_after("alora", "mystery", authored("alora", before=("eet",)))
    plan, _order = planned(tmp_path, index, ["alora", "mystery", "eet", "eetend"], ruleset)
    assert len(plan.cycles) == 1, plan.cycles


def test_a_rule_that_places_it_through_a_chain_leaves_no_unknown(tmp_path, index):
    # `other` listed first: the direct edge holds nothing back, the chain does
    ruleset = authored("mystery", after=("other",))
    ruleset.add_metadata_order("other", (), ("scs",))
    plan, order = planned(tmp_path, index, ["other", "mystery", "eet", "scs", "eetend"],
                          ruleset)
    assert order.index("mystery") > order.index("scs")
    assert "position not known" not in reason(plan, "mystery")


def test_a_rule_that_only_holds_another_back_does_not_place_it(tmp_path, index):
    """It was moved: not "left where you put them", and still of unknown position
    (review of #205)."""
    ruleset = authored("mystery", before=("quest",))
    plan, order = planned(tmp_path, index, ["mystery", "eet", "quest", "scs", "eetend"],
                          ruleset)
    assert order == ["eet", "mystery", "quest", "scs", "eetend"]
    assert reason(plan, "mystery").startswith("position not known")
    assert plan.unranked == []


def test_a_part_that_keeps_its_place_keeps_its_row(tmp_path, index):
    from iemod_fetch.rules import ORDER, ModSpec, Rule
    log = tmp_path / EET_LOG
    log.write_text("".join(f"~{m}\\{m}.tp2~ #0 #{n} // {m}\n" for m, n in
                           (("mystery", 0), ("mystery", 1), ("eet", 0), ("eetend", 0))))
    ruleset = RuleSet()
    ruleset.rules.append(Rule(ORDER, ModSpec("mystery", "mystery", frozenset({0})),
                              (ModSpec("eet", "eet", None),), direction="before"))
    plan = plan_order([(str(log), EET_LOG)], index, ruleset)
    assert [name for name, _c, _w in plan.by_other] == ["mystery"], plan.by_other


def test_placed_by_kind_and_moved_before_the_core_it_leaves_that_list(tmp_path, index):
    log = tmp_path / EET_LOG
    log.write_text("".join(f"~{m}\\{m}.tp2~ #0 #0 // {m}\n" for m in
                           ("mystery", "eet", "eetend")))
    plan = plan_order([(str(log), EET_LOG)], index, authored("mystery", before=("eet",)),
                      kinds={"mystery": KindHint(("kit",), ("EET",), ("lcc-docs",))})
    plain = plan_order([(str(log), EET_LOG)], index,
                       kinds={"mystery": KindHint(("quest",), ("EET",), ("lcc-docs",))})
    assert plain.by_kind and plan.by_kind == []


def test_a_bgee_log_has_no_core_to_keep_early(tmp_path, index):
    ruleset = before_and_after("alora", "eet", RuleSet())
    plan, order = planned(tmp_path, index, ["quest", "alora", "eet"], ruleset,
                          role=PRE_EET_LOG)
    assert plan.early == [] and order.index("quest") == 0


def either(left, *rights):
    """`left` goes after any one of `rights` (ADR-0082's "A or B")."""
    ruleset = RuleSet()
    ruleset.rules.append(Rule(ORDER, ModSpec(left, left),
                              tuple(ModSpec(r, r) for r in rights),
                              direction="after", severity="error", any_of=True))
    return ruleset


# `quest` is placed early, `scs` late; "mystery" is placed by nothing, so it is
# moved from where it was chosen (before the core) to before the tweaks
@pytest.mark.parametrize("left, rights", [
    ("quest", ("mystery",)),                 # the only alternative chosen
    ("quest", ("mystery", "absent")),
    ("npcmod", ("mystery", "scs")),          # picked by its place before the move
    ("scs", ("mystery", "quest")),
    ("eetend", ("mystery", "quest")),
])
def test_an_unplaced_alternative_is_still_before_what_needs_one_of_them(
        tmp_path, index, left, rights):
    mods = ["mystery", "eet", "quest", "npcmod", "cdtweaks", "scs", "eetend"]
    plan, order = planned(tmp_path, index, mods, either(left, *rights))
    assert plan.residual == [] and plan.cycles == []
    assert any(order.index(r) < order.index(left) for r in rights if r in order)
    assert order.index("eet") < order.index("mystery") and order[-1] == "eetend"
    assert sorted(order) == sorted(mods)


def test_an_alternative_is_picked_by_the_place_it_will_have(tmp_path, index):
    """Listed before the core, "mystery" is moved before the tweaks: picked as if
    it stayed first, it dragged what needs one of the two there with it."""
    plan, order = planned(tmp_path, index,
                          ["mystery", "eet", "quest", "quest2", "npcmod", "cdtweaks",
                           "scs", "eetend"], either("quest2", "mystery", "quest"))
    assert order == ["eet", "quest", "quest2", "npcmod", "mystery", "cdtweaks",
                     "scs", "eetend"]
    assert plan.residual == []


def test_an_alternative_that_stayed_after_the_core_keeps_its_place(tmp_path, index):
    _plan, order = planned(tmp_path, index, ["eet", "quest", "mystery", "npcmod", "scs",
                                            "eetend"], either("npcmod", "mystery", "scs"))
    assert order == ["eet", "quest", "mystery", "npcmod", "scs", "eetend"]


def test_a_mod_a_rule_wants_before_the_core_is_placed_by_it(tmp_path, index):
    ruleset = RuleSet()
    ruleset.rules.append(Rule(ORDER, ModSpec("mystery", "mystery"), (ModSpec("eet", "eet"),),
                              direction="before", severity="error"))
    plan, order = planned(tmp_path, index, ["mystery", "eet", "quest", "eetend"], ruleset)
    assert order.index("mystery") < order.index("eet")
    assert "position not known" not in reason(plan, "mystery")
    # where it was chosen, and said so: without that clause it left every list
    assert plan.unranked == ["mystery"]


def test_the_players_own_order_is_not_called_unknown(tmp_path, index):
    from iemod_fetch.rules import SORTING_ORDER
    ruleset = RuleSet()
    ruleset.rules.append(Rule(ORDER, ModSpec("quest", "quest"), (ModSpec("scs", "scs"),),
                              direction="before", origin=SORTING_ORDER))
    plan, _order = planned(tmp_path, index, ["mystery", "eet", "quest", "scs", "eetend"],
                           ruleset)
    assert "position not known" not in reason(plan, "mystery")


def test_a_choice_another_rule_already_meets_adds_nothing(tmp_path, index):
    """"mystery" is before the core by a rule, so the core is after one of its
    two already: tying it after the other as well left the next rule broken."""
    ruleset = RuleSet()
    for left, direction, rights in (
            ("scs", "before", ("third",)), ("mystery", "before", ("eet",)),
            ("eet", "after", ("mystery", "third")), ("scs", "after", ("eet", "third"))):
        ruleset.rules.append(Rule(ORDER, ModSpec(left, left),
                                  tuple(ModSpec(r, r) for r in rights), direction=direction,
                                  severity="error", any_of=len(rights) > 1))
    plan, order = planned(tmp_path, index, ["mystery", "scs", "eet", "third"], ruleset)
    assert plan.residual == [] and order == ["mystery", "eet", "scs", "third"]


def test_what_the_core_waits_for_in_a_contradiction_is_still_taken_first(tmp_path, index):
    """karatur, cdtweaks and the core each before the next: the cycle is broken
    by what belongs before EET, never by a quest that came ready meanwhile."""
    ruleset = RuleSet()
    for first, then in (("cdtweaks", "eet"), ("karatur", "cdtweaks"), ("eet", "karatur")):
        ruleset.rules.append(Rule(ORDER, ModSpec(first, first), (ModSpec(then, then),),
                                  direction="before", severity="error"))
    plan, order = planned(tmp_path, index, ["karatur", "eet", "quest", "cdtweaks"], ruleset)
    assert order == ["karatur", "cdtweaks", "eet", "quest"] and plan.cycles


def test_a_mod_a_rule_moved_is_not_said_to_be_left_where_it_was(tmp_path, index):
    plan, order = planned(tmp_path, index,
                          ["mystery", "eet", "quest", "quest2", "npcmod", "cdtweaks",
                           "scs", "eetend"], authored("mystery", after=("scs",)))
    assert order.index("mystery") > order.index("scs")
    assert plan.unranked == ["mystery"] and plan.stayed == []


def test_a_choice_met_through_a_chain_adds_nothing(tmp_path, index):
    ruleset = RuleSet()
    for left, direction, rights in (
            ("scs", "before", ("third",)), ("mystery", "before", ("npcmod",)),
            ("npcmod", "before", ("eet",)), ("eet", "after", ("mystery", "third")),
            ("scs", "after", ("eet", "third"))):
        ruleset.rules.append(Rule(ORDER, ModSpec(left, left),
                                  tuple(ModSpec(r, r) for r in rights), direction=direction,
                                  severity="error", any_of=len(rights) > 1))
    plan, order = planned(tmp_path, index, ["mystery", "npcmod", "scs", "eet", "third"], ruleset)
    assert plan.residual == [] and order == ["mystery", "npcmod", "eet", "scs", "third"]


def test_a_row_is_not_marked_for_an_alternative_the_players_order_did_not_use(
        tmp_path, index):
    """"npcmod after quest or scs", and the player put scs first: the plan is
    right, and no row is to be red for the tie to quest."""
    from iemod_fetch import api
    from iemod_fetch.rules import SORTING_ORDER
    ruleset = either("npcmod", "quest", "scs")
    wanted = ["eet", "scs", "npcmod", "quest"]
    for first, then in zip(wanted, wanted[1:], strict=False):
        ruleset.rules.append(Rule(ORDER, ModSpec(first, first), (ModSpec(then, then),),
                                  direction="before", severity="error", origin=SORTING_ORDER))
    plan, order = planned(tmp_path, index, ["eet", "quest", "scs", "npcmod"], ruleset)
    assert order == wanted and plan.residual == []
    units = plan.logs[EET_LOG]
    before = {u.node: sorted(plan.rule_edges.get(u.node, ())) for u in units}
    assert api.order_breaks([u.node for u in units], before) == set()


def test_a_moved_mod_is_still_to_be_verified_and_keeps_its_reason(tmp_path, index):
    """Dropped from the list once moved, it lost "verify by hand" and why
    nothing places it (review of the follow-ups of #205)."""
    log = tmp_path / EET_LOG
    log.write_text("".join(f"~{m}\\{m}.tp2~ #0 #0 // {m}\n" for m in
                           ("eet", "mystery", "quest", "npcmod", "scs", "eetend")))
    plan = plan_order([(str(log), EET_LOG)], index, authored("mystery", after=("scs",)),
                      kinds={"mystery": KindHint(("gameplay",), ("EET",), ("lcc-docs",))})
    order = [u.key for u in plan.logs[EET_LOG]]
    assert order.index("mystery") > order.index("scs")
    said = io.StringIO()
    render_plan_summary(plan, str(tmp_path), said)
    text = said.getvalue()
    assert "not in the catalogue (1) — verify by hand: mystery" in text
    assert "no place: its kind does not decide one (gameplay)" in text
    assert "left where you put them" not in text


def test_a_mod_moved_in_one_log_only_stayed_in_the_other(tmp_path, index):
    logs = []
    for role, mods in ((PRE_EET_LOG, ["mystery", "quest"]),
                       (EET_LOG, ["eet", "mystery", "scs", "eetend"])):
        log = tmp_path / role
        log.write_text("".join(f"~{m}\\{m}.tp2~ #0 #0 // {m}\n" for m in mods))
        logs.append((str(log), role))
    plan = plan_order(logs, index, authored("mystery", after=("scs",)))
    assert [m.reason for m in plan.moved if m.display == "mystery"] == [EET_LOG]
    assert plan.unranked == ["mystery", "mystery"] and plan.stayed == ["mystery"]


def test_the_report_counts_those_that_stayed_and_names_eight(tmp_path, index):
    mods = [f"mystery{n}" for n in range(1, 10)]
    plan, order = planned(tmp_path, index, ["eet", "scs", *mods, "eetend"])
    assert order == ["eet", "scs", *mods, "eetend"]
    said = io.StringIO()
    render_plan_summary(plan, str(tmp_path), said)
    eight = ", ".join(mods[:8]) + " (+1 more)"
    assert f"not in the catalogue (9) — verify by hand: {eight}\n" in said.getvalue()
    assert f"    left where you put them (9): {eight}\n" in said.getvalue()


def test_a_mod_nobody_knows_with_one_part_moved_did_not_stay(tmp_path, index):
    log = tmp_path / EET_LOG
    log.write_text("".join(f"~{m}\\{m}.tp2~ #0 #{n} // {m}\n" for m, n in
                           (("eet", 0), ("mystery", 0), ("mystery", 1), ("scs", 0),
                            ("eetend", 0))))
    ruleset = RuleSet()
    ruleset.rules.append(Rule(ORDER, ModSpec("mystery", "mystery", frozenset({0})),
                              (ModSpec("scs", "scs", None),), direction="after"))
    plan = plan_order([(str(log), EET_LOG)], index, ruleset)
    assert [u.key for u in plan.logs[EET_LOG]] == ["eet", "mystery", "scs", "mystery",
                                                   "eetend"]
    assert plan.unranked == ["mystery"] and plan.stayed == []


def test_one_of_unknown_position_is_in_neither_list(tmp_path, index):
    plan, _order = planned(tmp_path, index, ["mystery", "eet", "quest", "cdtweaks",
                                             "scs", "eetend"])
    assert reason(plan, "mystery").startswith("position not known")
    assert plan.unranked == [] and plan.stayed == []


def test_why_txt_names_each_mod_no_rule_placed_though_it_did_not_move(tmp_path, index):
    """ADR-0086: by its readme, by its ini, nobody knowing, or left where it was."""
    from iemod_fetch import why
    log = tmp_path / EET_LOG

    def said(*mods, ruleset=None):
        log.write_text("".join(f"~{m}\\{m}.tp2~ #0 #{n} // {m}\n" for m, n in mods))
        plan = plan_order([(str(log), EET_LOG)], index, ruleset)
        text = why.render(plan, ruleset or RuleSet(), None, when="now", simulation=None)
        return text.split("PLACED WITHOUT A RULE")[1].split("RULES NOT USED")[0]
    core, end = ("eet", 0), ("eetend", 0)
    hps = "hpsportraitsproject"
    split = RuleSet()                              # planned in two parts, said once
    split.rules.append(Rule(ORDER, ModSpec(hps, hps, frozenset({1})),
                            (ModSpec("scs", "scs", None),), direction="after"))
    assert said(core, (hps, 0), ("scs", 0), end, (hps, 1), ruleset=split).count(
        f"  {hps}: its readme (v1.3.2)") == 1
    assert "  mystery: its own ini: Type = Portraits\n" in said(
        core, ("mystery", 0), end, ruleset=authored("mystery", "Portraits"))
    assert "  mystery: position not known (" in said(("mystery", 0), core, end)
    left = said(core, ("scs", 0), ("mystery", 0), end)
    assert left.count("  mystery: no source places it: left where you put it\n") == 1
    assert "scs" not in left
    after = said(core, ("mystery", 0), ("scs", 0), end, ruleset=authored("mystery", after=("scs",)))
    assert "  mystery: no source places it: moved, see above\n" in after
