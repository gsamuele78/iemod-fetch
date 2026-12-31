"""
Automatic conflict resolution (ADR-0021) - opt-in, narrow, and re-verified.

The load-bearing claims:

* only an `error`-graded incompatibility whose rule names components is
  resolved, by removing the cheaper component-pinned side - exactly the remedy
  the conflict report already prints;
* a rule that condemns both mods wholesale, a same-mod conflict, a missing
  dependency, a speculative or a warning-level claim is NEVER resolved: those
  stay the operator's decision and are listed as such;
* nothing is removed that the rule did not name, and the plan is re-checked
  after the removal rather than trusted.
"""
import itertools
import json
import os
import pathlib
import random
import re
from dataclasses import replace

import pytest

from iemod_fetch.conflicts import build_conflict_report
from iemod_fetch.ordering import EET_LOG, PRE_EET_LOG, OrderIndex, plan_order
from iemod_fetch.resolution import resolve_conflicts
from iemod_fetch.rules import RuleSet

HERE = os.path.dirname(__file__)
KRION = os.path.join(HERE, "data", "krion")
MANIFEST = os.path.join(HERE, "data", "mod_downloads.json")
HEADER = "// Log of Currently Installed WeiDU Mods\n"


@pytest.fixture
def index():
    return OrderIndex.load(KRION)


def write_log(tmp_path, name, lines):
    path = tmp_path / name
    path.write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def ruleset(tmp_path, entries, name="incompatibilities.json"):
    path = tmp_path / name
    path.write_text(json.dumps(entries), encoding="utf-8")
    return RuleSet.load([str(path)])


def planned(tmp_path, index, rules, lines, role=EET_LOG):
    log = write_log(tmp_path, "WeiDU.log", lines)
    plan = plan_order([(log, role)], index, rules)
    report = build_conflict_report(plan.installs(), rules, plan=plan)
    return plan, report


def components(plan, role=EET_LOG):
    return [(unit.display, comp) for unit in plan.logs.get(role, ())
            for _path, _lang, comp, _comment in unit.lines]


SCS_VS_TWEAKS = [
    r"~stratagems\setup-stratagems.tp2~ #0 #4115 // Smarter mages",
    r"~stratagems\setup-stratagems.tp2~ #0 #5000 // Smarter priests",
    r"~cdtweaks\setup-cdtweaks.tp2~ #0 #1150 // Shapeshifter",
    r"~cdtweaks\setup-cdtweaks.tp2~ #0 #1151 // Shapeshifter 2",
    r"~cdtweaks\setup-cdtweaks.tp2~ #0 #2100 // Heavy armour thieving",
]


# ------------------------------------------------------------------- resolved
def test_the_cheaper_component_side_is_removed_and_nothing_else(tmp_path, index):
    rules = ruleset(tmp_path, [{"rule": "stratagems(4115):cdtweaks(1150,1151)",
                                "severity": "error"}])
    plan, report = planned(tmp_path, index, rules, SCS_VS_TWEAKS)

    result = resolve_conflicts(plan, report, rules)

    assert [(r.mod, r.components) for r in result.removed] == [("stratagems", (4115,))]
    kept = components(plan)
    assert ("stratagems", 4115) not in kept
    assert ("stratagems", 5000) in kept                 # not named by the rule
    assert ("cdtweaks", 1150) in kept and ("cdtweaks", 2100) in kept
    assert result.left_for_operator == []
    assert not plan.blockers                            # re-verified, now clean


def test_a_component_side_beats_a_whole_mod_side(tmp_path, index):
    rules = ruleset(tmp_path, [{"rule": "stratagems:cdtweaks(2100)",
                                "severity": "error"}])
    plan, report = planned(tmp_path, index, rules, SCS_VS_TWEAKS)
    result = resolve_conflicts(plan, report, rules)
    assert [(r.mod, r.components) for r in result.removed] == [("cdtweaks", (2100,))]
    assert ("stratagems", 4115) in components(plan)


def test_a_mod_left_with_no_components_leaves_the_plan(tmp_path, index):
    rules = ruleset(tmp_path, [{"rule": "stratagems:cdtweaks(1150,1151,2100)",
                                "severity": "error"}])
    plan, report = planned(tmp_path, index, rules, SCS_VS_TWEAKS)
    resolve_conflicts(plan, report, rules)
    assert [u.display for u in plan.logs[EET_LOG]] == ["stratagems"]


def test_two_findings_on_one_side_do_not_remove_twice(tmp_path, index):
    rules = ruleset(tmp_path, [
        {"rule": "stratagems(4115):cdtweaks(1150,1151)", "severity": "error"},
        {"rule": "stratagems(4115):cdtweaks(2100,1150,1151)", "severity": "error"},
    ])
    plan, report = planned(tmp_path, index, rules, SCS_VS_TWEAKS)
    result = resolve_conflicts(plan, report, rules)
    assert sum(len(r.components) for r in result.removed) == 1


# ----------------------------------------------------- left for the operator
@pytest.mark.parametrize("entry,why", [
    ({"rule": "stratagems:cdtweaks", "severity": "error"}, "whole mod"),
    ({"rule": "stratagems(4115):cdtweaks(1150)", "severity": "warning"}, "warning"),
    ({"rule": "stratagems(4115):cdtweaks(1150)", "severity": "error",
      "evidenceLevel": "speculative"}, "speculative"),
    ({"rule": "cdtweaks(1150):cdtweaks(2100)", "severity": "error"}, "equal"),
    ({"rule": "stratagems(4115):cdtweaks(2100)", "severity": "error"}, "equal"),
])
def test_what_the_rules_do_not_decide_is_left_to_the_operator(tmp_path, index,
                                                              entry, why):
    rules = ruleset(tmp_path, [entry])
    plan, report = planned(tmp_path, index, rules, SCS_VS_TWEAKS)
    before = components(plan)

    result = resolve_conflicts(plan, report, rules)

    assert result.removed == []
    assert components(plan) == before
    if entry["severity"] == "error":
        assert len(result.left_for_operator) == 1
        assert why in result.left_for_operator[0].why


def test_a_same_mod_conflict_drops_the_smaller_group(tmp_path, index):
    """cdtweaks #1150+#1151 vs cdtweaks #2100: the pinned group of one goes."""
    rules = ruleset(tmp_path, [{"rule": "cdtweaks(1150,1151):cdtweaks(2100)",
                                "severity": "error"}])
    plan, report = planned(tmp_path, index, rules, SCS_VS_TWEAKS)
    result = resolve_conflicts(plan, report, rules)
    assert [(r.mod, r.components) for r in result.removed] == [("cdtweaks", (2100,))]
    assert ("cdtweaks", 1150) in components(plan)


# WeiDU logs a SUBCOMPONENT choice as "Group -> Option". Two options of one
# group are mutually exclusive by the mod's own design: installing the second
# makes WeiDU uninstall the first. The plan keeps the one WeiDU would end with.
SUBCOMPONENTS = [
    r"~cdtweaks\setup-cdtweaks.tp2~ #0 #100 // Stack sizes -> 40",
    r"~cdtweaks\setup-cdtweaks.tp2~ #0 #2100 // Thieving in heavy armour",
    r"~cdtweaks\setup-cdtweaks.tp2~ #0 #101 // Stack sizes -> 80",
]


def test_two_options_of_one_subcomponent_group_are_a_conflict(tmp_path, index):
    plan, report = planned(tmp_path, index, RuleSet(), SUBCOMPONENTS)
    found = [f for f in report.findings if f.origin == "WeiDU SUBCOMPONENT"]
    assert len(found) == 1
    assert found[0].left.numbers == (100,) and found[0].right.numbers == (101,)


def test_the_last_option_of_a_subcomponent_group_is_kept(tmp_path, index):
    plan, report = planned(tmp_path, index, RuleSet(), SUBCOMPONENTS)
    result = resolve_conflicts(plan, report, RuleSet())
    assert [(r.mod, r.components) for r in result.removed] == [("cdtweaks", (100,))]
    assert ("cdtweaks", 101) in components(plan) and ("cdtweaks", 2100) in components(plan)


def test_one_option_per_group_is_not_a_conflict(tmp_path, index):
    lines = [SUBCOMPONENTS[0], SUBCOMPONENTS[1]]
    _plan, report = planned(tmp_path, index, RuleSet(), lines)
    assert not [f for f in report.findings if f.origin == "WeiDU SUBCOMPONENT"]


def test_a_missing_dependency_is_never_resolved_by_removal(tmp_path, index):
    rules = ruleset(tmp_path, [{"rule": "cdtweaks(2100):eefixpack",
                                "severity": "error"}], name="dependencies.json")
    plan, report = planned(tmp_path, index, rules, SCS_VS_TWEAKS)
    before = components(plan)
    result = resolve_conflicts(plan, report, rules)
    assert result.removed == [] and components(plan) == before


def test_the_pre_eet_log_is_resolved_in_its_own_right(tmp_path, index):
    rules = ruleset(tmp_path, [{"rule": "stratagems(4115):cdtweaks(1150,1151)",
                                "severity": "error"}])
    plan, report = planned(tmp_path, index, rules, SCS_VS_TWEAKS, role=PRE_EET_LOG)
    result = resolve_conflicts(plan, report, rules)
    assert result.removed[0].log == PRE_EET_LOG
    assert ("stratagems", 4115) not in components(plan, PRE_EET_LOG)


def test_resolution_is_described_for_a_human(tmp_path, index):
    rules = ruleset(tmp_path, [{"rule": "stratagems(4115):cdtweaks(1150,1151)",
                                "severity": "error", "description": "SCS vs Tweaks"}])
    plan, report = planned(tmp_path, index, rules, SCS_VS_TWEAKS)
    text = resolve_conflicts(plan, report, rules).render()
    assert "removed" in text and "stratagems" in text and "#4115" in text
    assert "cdtweaks" in text                       # what it conflicted with


# ----------------------------------------------------------------- the CLI
def _cli(argv):
    import io

    from iemod_fetch import cli
    stream = io.StringIO()
    code = cli.main(argv, stream=stream)
    return code, stream.getvalue()


def test_cli_resolves_into_the_plan_and_leaves_the_input_alone(tmp_path):
    rules = tmp_path / "incompatibilities.json"
    rules.write_text(json.dumps([{"rule": "stratagems(4115):cdtweaks(1150,1151)",
                                  "severity": "error"}]), encoding="utf-8")
    log = write_log(tmp_path, "WeiDU.log", SCS_VS_TWEAKS)
    original = pathlib.Path(log).read_text(encoding="utf-8")
    out = tmp_path / "plan"
    code, text = _cli(["--check-only", "-m", MANIFEST,
                       "-w", f"{log}:EET", "--rules", str(rules),
                       "--order-catalogue", KRION, "--plan-order", str(out),
                       "--resolve-conflicts"])
    planned_log = (out / "WeiDU.log").read_text()
    assert "#4115" not in planned_log and "#5000" in planned_log
    assert pathlib.Path(log).read_text(encoding="utf-8") == original   # untouched
    assert "CONFLICT RESOLUTION" in text and "removed" in text
    assert (out / "RESOLUTION.json").is_file()
    assert code == 1          # the INPUT still has the conflict; the check says so


def test_cli_refuses_to_resolve_without_a_plan(tmp_path, capsys):
    log = write_log(tmp_path, "WeiDU.log", SCS_VS_TWEAKS)
    code, _text = _cli(["--check-only", "-w", f"{log}:EET", "--resolve-conflicts"])
    assert code == 2
    assert "--plan-order" in capsys.readouterr().err


# --------------------------------------------- what WeiDU would refuse (ADR-0025)
from iemod_fetch.constraints import EetMergeRules, ModConstraints  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from iemod_fetch.conflicts import Side  # noqa: E402
from iemod_fetch.resolution import resolve_refusals, settled_by  # noqa: E402
from iemod_fetch.rules import INCOMPATIBLE  # noqa: E402
from iemod_fetch.tp2 import Tp2Component  # noqa: E402


def two_phase_plan(tmp_path, index, bgee_lines, eet_lines):
    pre = tmp_path / "bgee.log"
    pre.write_text(HEADER + "\n".join(bgee_lines) + "\n", encoding="utf-8")
    eet = tmp_path / "eet.log"
    eet.write_text(HEADER + "\n".join(eet_lines) + "\n", encoding="utf-8")
    return plan_order([(str(eet), EET_LOG), (str(pre), PRE_EET_LOG)], index)


BGEE = [r"~DlcMerger\DlcMerger.tp2~ #0 #1 // Merge SoD",
        r"~bg1aerie\setup-bg1aerie.tp2~ #0 #0 // Aerie for BG:EE (not in this table)"]
EET = [r"~eet\EET.tp2~ #0 #0 // EET core (resource importation)",
       r"~cdtweaks\setup-cdtweaks.tp2~ #0 #4000 // BG2EE-only tweak",
       r"~eet\EET_end\EET_end.tp2~ #0 #0 // Standard installation"]
CONSTRAINTS = ModConstraints(by_mod={
    "dlcmerger": {1: Tp2Component(1, games=["BGEE"])},
    "bg1aerie": {0: Tp2Component(0)},
    "eet": {0: Tp2Component(0)},
    "cdtweaks": {4000: Tp2Component(4000, games=["BG2EE"])},
    "eetend": {0: Tp2Component(0, requires=[("eet", 0)])},
}, eet=EetMergeRules(allowed={"dlcmerger"}))


def test_bgee_mods_eet_cannot_import_are_dropped_and_the_merge_proceeds(tmp_path, index):
    plan = two_phase_plan(tmp_path, index, BGEE, EET)
    result = resolve_refusals(plan, CONSTRAINTS)
    removed = {(r.log, r.mod): r.because for r in result.removed}
    assert "compatibility.tbl" in removed[(PRE_EET_LOG, "bg1aerie")]
    assert ("eet", 0) in components(plan) and ("EET_end", 0) in components(plan)


def test_a_component_weidu_would_refuse_is_dropped_with_its_reason(tmp_path, index):
    plan = two_phase_plan(tmp_path, index, BGEE[:1], EET)
    result = resolve_refusals(plan, CONSTRAINTS)
    assert [(r.mod, r.components) for r in result.removed] == [("cdtweaks", (4000,))]
    assert "game is EET" in result.removed[0].because


def test_what_needs_eeex_is_not_dropped_when_iex_is_there(tmp_path, index):
    """ADR-0088: IEX's core answers for EEex's component 0, not for its others."""
    constraints = ModConstraints(by_mod=dict(CONSTRAINTS.by_mod, iex={0: Tp2Component(0)}, highpower={
        0: Tp2Component(0, requires=[("eeex", 0)]), 1: Tp2Component(1, requires=[("eeex", 1)])}))
    plan = two_phase_plan(tmp_path, index, BGEE[:1], [
        EET[0], r"~IEX\IEX.tp2~ #0 #0 // IEX core", r"~high_power\high_power.tp2~ #0 #0 // a",
        r"~high_power\high_power.tp2~ #0 #1 // b", EET[2]])
    result = resolve_refusals(plan, constraints)
    assert [(r.mod, r.components) for r in result.removed] == [("highpower", (1,))]


def test_the_eet_core_is_never_dropped(tmp_path, index):
    """Refused for a reason other than its merge table: that is yours to fix."""
    constraints = ModConstraints(by_mod=dict(
        CONSTRAINTS.by_mod, eet={0: Tp2Component(0, requires=[("ghostmod", 9)])}))
    plan = two_phase_plan(tmp_path, index, BGEE[:1], EET)
    result = resolve_refusals(plan, constraints)
    assert ("eet", 0) in components(plan)
    assert any("EET core" in item.why for item in result.left_for_operator)


def test_what_is_left_for_the_operator_points_at_its_finding(tmp_path, index):
    """A UI shows the choice next to the conflict it belongs to (ADR-0030)."""
    rules = ruleset(tmp_path, [{"rule": "stratagems(4115):cdtweaks(1150)",
                                "severity": "warning"}])
    plan, report = planned(tmp_path, index, rules, SCS_VS_TWEAKS)
    result = resolve_conflicts(plan, report, rules)
    ids = {f.id for f in report.findings}
    assert result.left_for_operator
    assert all(u.finding_id in ids for u in result.left_for_operator)
    data = result.as_dict()
    assert data["schema_version"] == 1
    assert data["left_for_operator"][0]["finding_id"] in ids


# What may go on BG2:EE before the EET core: BWS-NG's games/eet.json, which is
# maintained (2026) and contains what EET's readme allows (the Fixpack), is the
# list when it is available; the readme's rule is the floor.
BWS_EET = {"sequences": [
    {"game": "sod", "order": ["dlcmerger:1", "eefixpack:0"]},
    {"game": "bg2ee", "order": ["weidu:0", "eefixpack:0", "eefixpack:1",
                                "correctfrbg2ee:10", "eet:0", "cdtweaks:4000"]}]}


def test_the_bws_ng_sequence_says_what_goes_before_the_eet_core():
    from iemod_fetch.resolution import before_eet_core
    allowed = before_eet_core(BWS_EET)
    assert {"eefixpack", "correctfrbg2ee"} <= set(allowed)
    assert "cdtweaks" not in allowed and "dlcmerger" not in allowed
    assert "games/eet.json" in allowed["correctfrbg2ee"]


def test_without_the_bws_ng_sequence_the_readme_rule_stands():
    from iemod_fetch.resolution import BEFORE_EET_CORE, before_eet_core
    assert before_eet_core(None) == BEFORE_EET_CORE
    assert before_eet_core({"sequences": "nonsense"}) == BEFORE_EET_CORE


def test_a_mod_bws_ng_orders_before_the_core_is_moved_there(tmp_path, index):
    eet = [r"~eet\EET.tp2~ #0 #0 // EET core (resource importation)",
           r"~correctfrbg2ee\correctfrbg2ee.tp2~ #0 #10 // Corrections"]
    constraints = ModConstraints(by_mod={
        "eet": {0: Tp2Component(0)},
        "correctfrbg2ee": {10: Tp2Component(10, not_games=["EET"])}})
    from iemod_fetch.resolution import before_eet_core
    plan = two_phase_plan(tmp_path, index, BGEE[:1], eet)
    result = resolve_refusals(plan, constraints, before_core=before_eet_core(BWS_EET))
    assert [(m.mod, m.components) for m in result.moved] == [("correctfrbg2ee", (10,))]
    order = [(display.split(" ")[0], number) for display, number in components(plan)]
    assert order.index(("correctfrbg2ee", 10)) < order.index(("eet", 0))


# ------------------------- "needs A or B", chosen but planned after (ADR-0082)
from iemod_fetch.constraints import tp2_rules  # noqa: E402
from iemod_fetch.tp2 import parse_components  # noqa: E402

EITHER = (r"BEGIN ~x~" "\nREQUIRE_PREDICATE MOD_IS_INSTALLED ~alpha.tp2~ 0 OR "
          "MOD_IS_INSTALLED ~beta.tp2~ 0 @1\n")


def in_order(tmp_path, index, names, **tp2s):
    """A plan with component 0 of each of `names`, in that order."""
    plan = plan_order([(write_log(tmp_path, "WeiDU.log", [
        rf"~{n}\{n}.tp2~ #0 #0 // {n}" for n in names]), EET_LOG)], index)
    units = {u.key: u for u in plan.logs[EET_LOG]}
    plan.logs[EET_LOG] = [units[n] for n in names]
    constraints = ModConstraints(by_mod={
        n: {0: parse_components(tp2s.get(n, "BEGIN ~x~\n"))[0]} for n in names})
    return plan, constraints


def order_of(plan):
    return [u.key for u in plan.logs[EET_LOG]]


def order_rules(tmp_path, *pairs):
    rules = RuleSet()
    from iemod_fetch.rules import ORDER, ModSpec, Rule
    rules.rules.extend(Rule(ORDER, ModSpec(a, a), (ModSpec(b, b),), direction="before",
                            severity="error") for a, b in pairs)
    return rules


def test_one_planned_before_both_it_could_use_goes_after_the_first(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["needy", "other", "beta", "alpha", "last"],
                                 needy=EITHER)
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert order_of(plan) == ["other", "beta", "needy", "alpha", "last"]
    assert result.removed == [] and [(m.mod, m.components) for m in result.moved] == [
        ("needy", (0,))]
    assert "beta #0" in result.moved[0].because and "after beta" in result.render()
    assert "before the EET core" not in result.render()


def test_what_needs_eeex_is_moved_after_iex_which_stands_for_it(tmp_path, index):
    """ADR-0088, where a refused component is moved to: IEX's core answers there too."""
    plan, constraints = in_order(tmp_path, index, ["hp", "iex", "z"], hp=needing(
        "MOD_IS_INSTALLED ~EEex.tp2~ ~0~"))
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert not result.removed and order_of(plan).index("iex") < order_of(plan).index("hp")


def test_the_first_place_that_breaks_a_rule_is_passed_over(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["needy", "beta", "mid", "alpha"], needy=EITHER)
    rules = order_rules(tmp_path, ("mid", "needy"))
    plan.reverify(rules)
    result = resolve_refusals(plan, constraints, ruleset=rules)
    assert order_of(plan) == ["beta", "mid", "alpha", "needy"] and result.removed == []


def test_with_no_place_it_is_left_and_told_why(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["needy", "user", "beta", "alpha"],
                                 needy=EITHER)
    rules = order_rules(tmp_path, ("needy", "user"))
    plan.reverify(rules)
    result = resolve_refusals(plan, constraints, ruleset=rules)
    assert order_of(plan) == ["needy", "user", "beta", "alpha"]
    assert result.moved == [] and result.removed == []
    left, = result.left_for_operator
    assert left.finding == "needy #0" and "needs alpha #0 or beta #0" in left.why
    assert "would not be refused after beta #0, but there" in left.why


def test_what_needs_the_one_moved_is_not_lost_for_it(tmp_path, index):
    plan, constraints = in_order(
        tmp_path, index, ["needy", "user", "beta"], needy=EITHER,
        user="BEGIN ~x~\nREQUIRE_COMPONENT ~needy.tp2~ 0 @1\n")
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    # user goes with it: moving needy alone would have user refused
    assert result.removed == [] and order_of(plan) == ["beta", "needy", "user"]


def test_one_whose_alternatives_are_not_chosen_is_removed_as_before(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["needy", "other"], needy=EITHER)
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert order_of(plan) == ["other"] and "planned after" not in result.removed[0].because


def test_a_requirement_a_variable_may_meet_is_a_note_and_removes_nothing(tmp_path, index):
    plan, constraints = in_order(
        tmp_path, index, ["needy", "other"],
        needy="BEGIN ~x~\nREQUIRE_PREDICATE MOD_IS_INSTALLED ~a.tp2~ 0 || IS_AN_INT a_in @1\n")
    rules = RuleSet()
    rules.rules.extend(tp2_rules(constraints))
    report = build_conflict_report(plan.installs(), rules, plan=plan)
    finding, = report.findings
    assert finding.severity == "note" and "not verifiable from here" in finding.reason
    resolve_conflicts(plan, report, rules)
    assert resolve_refusals(plan, constraints, ruleset=rules).removed == []
    assert order_of(plan) == ["needy", "other"]


def test_a_rule_already_broken_elsewhere_does_not_stop_the_move(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["needy", "beta", "one", "two"], needy=EITHER)
    rules = order_rules(tmp_path, ("two", "one"))
    plan.reverify(rules)
    assert plan.residual
    result = resolve_refusals(plan, constraints, ruleset=rules)
    assert order_of(plan) == ["beta", "needy", "one", "two"] and result.removed == []


def test_a_component_is_moved_alone_out_of_its_mod(tmp_path, index):
    plan = plan_order([(write_log(tmp_path, "WeiDU.log", [
        r"~needy\needy.tp2~ #0 #0 // zero", r"~needy\needy.tp2~ #0 #1 // one",
        r"~beta\beta.tp2~ #0 #0 // beta"]), EET_LOG)], index)
    units = {u.key: u for u in plan.logs[EET_LOG]}
    plan.logs[EET_LOG] = [units["needy"], units["beta"]]
    parsed = parse_components(EITHER + "BEGIN ~y~\n")
    constraints = ModConstraints(by_mod={"needy": {c.number: c for c in parsed}})
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert [(u.key, line[2]) for u in plan.logs[EET_LOG] for line in u.lines] == [
        ("needy", 1), ("beta", 0), ("needy", 0)]
    assert result.removed == [] and len({u.node for u in plan.logs[EET_LOG]}) == 3


def test_a_place_farther_on_is_found_when_the_nearest_breaks_something(tmp_path, index):
    """EET_end needs the core and is refused by what must come before it: its
    place is after those, not beside what it needs."""
    refuses = "BEGIN ~x~\nFORBID_COMPONENT ~needy.tp2~ 0 @1\n"
    plan, constraints = in_order(tmp_path, index, ["needy", "beta", "one", "two", "last"],
                                 needy=EITHER, one=refuses, two=refuses)
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert order_of(plan) == ["beta", "one", "two", "needy", "last"] and result.removed == []
    assert result.moved[0].where == "after two" and "beta #0" in result.moved[0].because


# ---------------------------------------------------- the review of #195
def needing(asked):
    asked = re.sub(r"\b([a-z]+)\b", r"MOD_IS_INSTALLED ~\1.tp2~ 0", asked)
    return f"BEGIN ~x~\nREQUIRE_PREDICATE {asked} @1\n"


FORBIDS_NEEDY = "BEGIN ~x~\nFORBID_COMPONENT ~needy.tp2~ 0 @1\n"


def test_a_chain_is_moved_whole_before_anything_is_removed(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["xmod", "ymod", "zmod"],
                                 xmod=needing("ymod OR qmod"), ymod=needing("zmod OR qmod"))
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert result.removed == [] and order_of(plan) == ["zmod", "ymod", "xmod"]


def test_two_that_must_both_come_first_are_waited_for(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["needy", "aa", "mid", "bb", "last"],
                                 needy=needing("(aa AND bb) OR (cc AND dd)"))
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert result.removed == [] and order_of(plan) == ["aa", "mid", "bb", "needy", "last"]


def test_what_is_computed_is_moved_for_too(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["needy", "aa", "last"],
                                 needy=needing("(aa + bb) = 1"))
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert result.removed == [] and order_of(plan) == ["aa", "needy", "last"]


def test_a_rule_broken_behind_one_that_reads_the_same_is_seen(tmp_path, index):
    """Both say "needy should be installed before one"; the first is broken
    already, the second would be by the move."""
    from iemod_fetch.rules import ORDER, ModSpec, Rule
    plan = plan_order([(write_log(tmp_path, "WeiDU.log", [
        r"~one\one.tp2~ #0 #0 // zero", r"~one\one.tp2~ #0 #1 // one",
        r"~needy\needy.tp2~ #0 #0 // needy", r"~beta\beta.tp2~ #0 #0 // beta"]), EET_LOG)], index)
    units = {u.key: u for u in plan.logs[EET_LOG]}
    zero, one = (replace(units["one"], lines=[line], part=line[2], split=True, parts=2)
                 for line in units["one"].lines)
    plan.logs[EET_LOG] = [zero, units["needy"], one, units["beta"]]
    rules = RuleSet()
    rules.rules.extend(Rule(ORDER, ModSpec("needy", "needy"), (ModSpec("one", "one", frozenset({n})),),
                            direction="before", severity="error") for n in (0, 1))
    constraints = ModConstraints(by_mod={"needy": {0: parse_components(EITHER)[0]}})
    result = resolve_refusals(plan, constraints, ruleset=rules)
    assert result.moved == [] and [r.finding for r in result.left_for_operator] == ["needy #0"]


def test_a_move_stops_before_eet_end(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["needy", "beta", "eetend", "one"],
                                 needy=EITHER, one=FORBIDS_NEEDY)
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert result.moved == [] and order_of(plan) == ["needy", "beta", "eetend", "one"]
    assert [r.finding for r in result.left_for_operator] == ["needy #0"]


def test_a_move_goes_past_eet_end_for_what_is_there_already(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["needy", "eetend", "beta"], needy=EITHER)
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert result.removed == [] and order_of(plan) == ["eetend", "beta", "needy"]


def test_a_component_with_no_place_does_not_cost_a_simulation_for_each(
        tmp_path, index, monkeypatch):
    from iemod_fetch import resolution
    calls = []
    real = resolution.simulate_install
    monkeypatch.setattr(resolution, "simulate_install",
                        lambda *a, **k: calls.append(1) or real(*a, **k))
    others = [f"m{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(200)]
    rules = order_rules(tmp_path, ("needy", "user"))
    for tp2s in ({}, {others[-1]: FORBIDS_NEEDY}):
        calls.clear()
        plan, constraints = in_order(tmp_path, index, ["needy", "user", "beta", *others],
                                     needy=EITHER, **tp2s)
        result = resolve_refusals(plan, constraints, ruleset=rules)
        assert order_of(plan)[0] == "needy" and len(result.left_for_operator) == 1
        assert len(calls) < 40, len(calls)


def test_a_place_is_found_whenever_there_is_one(tmp_path, index):
    """On random plans, against trying every place: a move is made exactly
    when one refuses no other component and puts no pair of components the
    wrong way round that was not."""
    from iemod_fetch.resolution import _move_after
    from iemod_fetch.rules import ORDER, ModSpec, Rule
    from iemod_fetch.simulate import simulate_install, steps_of
    pick = random.Random("ADR-0082 moves")
    names = ["needy", "aa", "bb", "cc", "dd", "ee", "ff"]
    met = without = 0
    for _ in range(250):
        order = pick.sample(names, len(names))
        tp2s = {"needy": needing(pick.choice(["aa OR bb", "(aa AND bb) OR cc", "(aa + bb) = 1",
                                              "aa AND (bb OR NOT cc)", "(aa ? bb : cc) AND 1"]))}
        for name in pick.sample(names[1:], 3):
            tp2s[name] = pick.choice([FORBIDS_NEEDY, "BEGIN ~x~\nREQUIRE_COMPONENT ~needy.tp2~ 0 @1\n",
                                      needing("NOT needy OR aa"), needing("needy OR ff")])
        plan, constraints = in_order(tmp_path, index, order, **tp2s)
        rules = RuleSet()
        rules.rules.extend(Rule(ORDER, ModSpec(a, a), (ModSpec(b, b),), severity="error",
                                direction=pick.choice(["before", "after"]))
                           for a, b in (pick.sample(names, 2) for _ in range(3)))

        def judged(logs, constraints=constraints, rules=rules):
            steps = steps_of(logs[EET_LOG])
            at = {mod: i for i, (mod, _n) in enumerate(steps)}
            result = simulate_install({EET_LOG: steps}, constraints.by_mod)
            return ({r.mod for r in result.refused},
                    {(r.left.mod, r.right[0].mod, r.direction) for r in rules.rules
                     if (at[r.left.mod] < at[r.right[0].mod]) != (r.direction == "before")})
        refused, broken = judged(plan.logs)
        if refused != {"needy"}:
            continue
        start, possible = plan.logs, False
        for i in range(-1, len(order)):
            plan.logs = {EET_LOG: [replace(u, lines=list(u.lines)) for u in start[EET_LOG]]}
            _move_after(plan, EET_LOG, ("needy", 0), plan.logs[EET_LOG][i] if i >= 0 else None)
            now, wrong = judged(plan.logs)
            possible |= not now and wrong <= broken
        plan.logs = start
        result = resolve_refusals(plan, constraints, ruleset=rules)
        assert bool(result.moved) == possible, (order, tp2s, rules.rules)
        assert (not result.moved) == bool(result.removed or result.left_for_operator)
        if possible:
            now, wrong = judged(plan.logs)
            assert not now and wrong <= broken
        met, without = met + possible, without + (not possible)
    assert met > 15 and without > 10, (met, without)


# --------------------------------------------- the second review of #195
CORE = "BEGIN ~x~\nREQUIRE_PREDICATE GAME_IS ~bg2ee~ @1\n"


@pytest.mark.parametrize("asked", [
    "GAME_IS ~eet~ OR MOD_IS_INSTALLED ~bmod.tp2~ 0",
    "(GAME_IS ~eet~ ? 1 : MOD_IS_INSTALLED ~bmod.tp2~ 0)",
    "NOT GAME_IS ~bg2ee~ OR MOD_IS_INSTALLED ~bmod.tp2~ 0"])
def test_one_met_by_the_game_itself_goes_after_the_core(tmp_path, index, asked):
    for names, pairs in ((["xmod", "eet", "eetend", "bmod"], ()),
                         (["xmod", "eet", "bmod"], (("xmod", "bmod"),))):
        plan, constraints = in_order(tmp_path, index, names, eet=CORE,
                                     xmod=f"BEGIN ~x~\nREQUIRE_PREDICATE {asked} @1\n")
        result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path, *pairs))
        assert result.removed == [] and order_of(plan) == ["eet", "xmod", *names[2:]]
        assert result.moved[0].because == "it needs the game to be EET"


def test_the_one_alternative_chosen_is_planned_first(tmp_path, index):
    asked = " OR ".join(f"MOD_IS_INSTALLED ~cdtweaks.tp2~ {n}" for n in range(3350, 3359))
    parsed = parse_components(f"BEGIN ~x~ DESIGNATED 38\nREQUIRE_PREDICATE {asked} @1\n")
    constraints = ModConstraints(by_mod={"hgo": {38: parsed[0]}})
    rules = RuleSet()
    rules.rules.extend(tp2_rules(constraints))

    def planned_with(*lines):
        return plan_order([(write_log(tmp_path, "WeiDU.log", lines), EET_LOG)], index, rules)
    hgo = r"~hgo\hgo.tp2~ #0 #38 // x"
    plan = planned_with(hgo, r"~cdtweaks\setup-cdtweaks.tp2~ #0 #3353 // y")
    assert order_of(plan) == ["cdtweaks", "hgo"] and plan.residual == []
    # several: one of them, and the others where they were
    plan = planned_with(r"~cdtweaks\setup-cdtweaks.tp2~ #0 #3353 // y", hgo,
                        r"~cdtweaks\setup-cdtweaks.tp2~ #0 #3354 // z")
    assert plan.residual == []


def test_what_needs_it_goes_after_it_and_neither_is_lost(tmp_path, index):
    plan, constraints = in_order(
        tmp_path, index, ["needy", "user", "beta"], needy=needing("beta OR qmod"),
        user="BEGIN ~x~\nREQUIRE_COMPONENT ~needy.tp2~ 0 @1\n")
    rules = RuleSet()
    rules.rules.extend(tp2_rules(constraints))
    result = resolve_refusals(plan, constraints, ruleset=rules)
    assert result.removed == [] and order_of(plan) == ["beta", "needy", "user"]


def test_a_place_before_the_core_comes_before_one_after_it(tmp_path, index):
    rules = order_rules(tmp_path, ("mid", "needy"))
    plan, constraints = in_order(tmp_path, index, ["needy", "beta", "eet", "mid", "alpha"],
                                 needy=EITHER, eet=CORE)
    resolve_refusals(plan, constraints, ruleset=rules)
    assert order_of(plan) == ["beta", "needy", "eet", "mid", "alpha"]


def test_a_long_chain_is_not_slow(tmp_path, index, monkeypatch):
    from iemod_fetch import resolution
    calls, real = [], resolution.simulate_install
    monkeypatch.setattr(resolution, "simulate_install",
                        lambda *a, **k: calls.append(1) or real(*a, **k))
    names = [f"m{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(50)]
    plan, constraints = in_order(tmp_path, index, names, **{
        a: needing(f"{b} OR qmod") for a, b in itertools.pairwise(names)})
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert result.removed == [] and order_of(plan) == names[::-1] and len(calls) < 160


def test_a_place_behind_many_that_do_not_do_is_found(tmp_path, index):
    """Each filler is harmed only by what the move changes farther on."""
    names = [f"f{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(70)]
    order = ["needy", "beta", *names, "last"]
    plan, constraints = in_order(
        tmp_path, index, order, needy=EITHER,
        **dict.fromkeys(names, FORBIDS_NEEDY))
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert result.removed == [] and order_of(plan)[-2:] == ["needy", "last"]


def test_one_that_refuses_what_is_before_it_goes_before_that(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["other", "beta", "mid", "needy", "last"],
                                 needy="BEGIN ~x~\nFORBID_COMPONENT ~beta.tp2~ 0 @1\n")
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert order_of(plan) == ["other", "needy", "beta", "mid", "last"] and result.removed == []
    assert "beta #0 is installed" in result.moved[0].because


def test_nothing_goes_from_after_the_core_to_before_it(tmp_path, index):
    """EET wants a clean BG2:EE."""
    plan, constraints = in_order(tmp_path, index, ["beta", "eet", "needy"], eet=CORE,
                                 needy="BEGIN ~x~\nFORBID_COMPONENT ~beta.tp2~ 0 @1\n")
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert order_of(plan) == ["beta", "eet", "needy"] and result.moved == []
    left, = result.left_for_operator
    assert "would not be refused with what it refuses after it" in left.why


def test_one_that_needs_eet_goes_after_the_core(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["needy", "eet", "last"], eet=CORE,
                                 needy="BEGIN ~x~\nREQUIRE_PREDICATE GAME_IS ~eet~ @1\n")
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert order_of(plan) == ["eet", "needy", "last"] and result.removed == []


def test_no_random_eet_plan_loses_what_may_have_a_place(tmp_path, index):
    """With the EET core and EET_end: nothing stops the program, no pair is
    newly on the wrong side of a rule, nothing that something in the plan
    could meet is removed, and what stays refused is said."""
    from iemod_fetch.rules import ORDER, ModSpec, Rule
    from iemod_fetch.simulate import simulate_install
    pick = random.Random("ADR-0082 EET")
    names = ["aa", "bb", "cc", "dd", "ee"]
    judged = placed = said = 0
    for _ in range(400):
        order = [*names, "eet"]
        pick.shuffle(order)
        order.insert(pick.choice([len(order), len(order), pick.randrange(len(order))]), "eetend")
        tp2s = {"eet": CORE, "eetend": "BEGIN ~x~\nREQUIRE_PREDICATE GAME_IS ~eet~ @1\n"}
        for name in pick.sample(names, pick.choice([1, 2, 3])):
            a, b, c = pick.sample([n for n in names if n != name], 3)
            game = pick.choice(["GAME_IS ~eet~", "NOT GAME_IS ~bg2ee~"])
            tp2s[name] = re.sub(r"\b([a-e]{2})\b(?!~)", r"MOD_IS_INSTALLED ~\1.tp2~ 0", pick.choice([
                f"{a}", f"{a} OR {b}", f"({a} AND {b}) OR {c}", f"{game} OR {a}",
                f"({game} ? {a} : {b})", f"NOT {a} OR {b}", f"NOT {a}", game, f"({a} + {b}) = 1"]))
            tp2s[name] = f"BEGIN ~x~\nREQUIRE_PREDICATE {tp2s[name]} @1\n"
        plan, constraints = in_order(tmp_path, index, order, **tp2s)
        rules = RuleSet()
        rules.rules.extend(tp2_rules(constraints))
        rules.rules.extend(Rule(ORDER, ModSpec(a, a), (ModSpec(b, b),), severity="error",
                                direction="before")
                           for a, b in (pick.sample(names, 2) for _ in range(pick.randrange(3))))

        def judge(rules=rules, constraints=constraints, plan=plan):
            at = {mod: i for i, mod in enumerate(order_of(plan))}
            wrong = set()
            for i, rule in enumerate(r for r in rules.rules if r.kind == ORDER and r.left.mod in at):
                rights = [s.mod for s in rule.right if s.mod in at]
                later = {m for m in rights if (at[rule.left.mod] < at[m]) != (rule.direction == "before")}
                if later and (not rule.any_of or len(later) == len(rights)):
                    wrong |= {(i, m) for m in ({"any"} if rule.any_of else later)}
            refused = simulate_install({EET_LOG: [(m, 0) for m in order_of(plan)]},
                                       constraints.by_mod).refused
            return {r.mod for r in refused}, wrong
        refused, wrong = judge()
        if not refused or refused & {"eet", "eetend"}:
            continue
        judged += 1
        result = resolve_refusals(plan, constraints, ruleset=rules)
        now, newly = judge()
        told = {item.finding.split(" #")[0] for item in result.left_for_operator}
        assert result.removed == [] and newly <= wrong and now <= told, (order, tp2s)
        placed, said = placed + (not now), said + bool(now)
    assert judged > 150 and placed > said > 10, (judged, placed, said)


# ------------------------------------------------- the third review of #195
def left_out(result):
    return [r.mod for r in result.removed], {u.finding.split(" #")[0]: u.why
                                             for u in result.left_for_operator}


@pytest.mark.parametrize("order, xmod, pairs, eet", [
    # what it needs comes after what it refuses, by a community rule
    (["cmod", "amod", "xmod"], "REQUIRE_COMPONENT ~amod.tp2~ 0 @1\nFORBID_COMPONENT ~cmod.tp2~ 0 @1",
     [("cmod", "amod")], False),
    # ... and by where they are: a, x, c would do
    (["cmod", "amod", "xmod"], ("REQUIRE_COMPONENT ~amod.tp2~ 0 @1\nREQUIRE_PREDICATE GAME_IS "
     "~bgee~ OR NOT MOD_IS_INSTALLED ~cmod.tp2~ 0 @1"), [], False),
    # it needs EET, which comes later, and refuses what comes first
    (["mmod", "xmod", "eet"], ("REQUIRE_PREDICATE GAME_IS ~eet~ @1\n"
     "FORBID_COMPONENT ~mmod.tp2~ 0 @1"), [], True)])
def test_one_some_order_would_accept_is_never_removed(tmp_path, index, order, xmod, pairs, eet):
    plan, constraints = in_order(tmp_path, index, order, xmod=f"BEGIN ~x~\n{xmod}\n",
                                 **({"eet": CORE} if eet else {}))
    removed, said = left_out(resolve_refusals(plan, constraints,
                                              ruleset=order_rules(tmp_path, *pairs)))
    assert removed == [] and set(order_of(plan)) == set(order)
    # what it needs is there and is not refused: not said to be
    assert "refused too" not in said.get("xmod", "")


@pytest.mark.parametrize("asked", [
    "REQUIRE_COMPONENT ~amod.tp2~ 0 @1\nREQUIRE_COMPONENT ~gone.tp2~ 0 @1",
    "REQUIRE_COMPONENT ~amod.tp2~ 0 @1\nFORBID_COMPONENT ~amod.tp2~ 0 @1",
    "REQUIRE_PREDICATE GAME_IS ~pstee~ @1\nREQUIRE_COMPONENT ~amod.tp2~ 0 @1"])
def test_one_no_order_would_accept_is_removed(tmp_path, index, asked):
    plan, constraints = in_order(tmp_path, index, ["xmod", "amod"], xmod=f"BEGIN ~x~\n{asked}\n")
    removed, _said = left_out(resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path)))
    assert removed == ["xmod"] and order_of(plan) == ["amod"]


def test_one_that_names_too_many_to_try_is_kept(tmp_path, index):
    names = [f"m{chr(97 + i)}{chr(97 + i)}" for i in range(12)]
    asked = " AND ".join(f"MOD_IS_INSTALLED ~{n}.tp2~ 0" for n in names) + " AND GAME_IS ~pstee~"
    plan, constraints = in_order(tmp_path, index, ["xmod", *names],
                                 xmod=f"BEGIN ~x~\nREQUIRE_PREDICATE ({asked}) OR 0 @1\n")
    removed, _said = left_out(resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path)))
    assert removed == []


def test_a_or_b_is_after_one_of_them_not_after_all(tmp_path, index):
    """Planned: a rule wants it before the second, which "after both" breaks."""
    constraints = ModConstraints(by_mod={"needy": {0: parse_components(EITHER)[0]}})
    rules = order_rules(tmp_path, ("needy", "beta"))
    rules.rules.extend(tp2_rules(constraints))
    plan = plan_order([(write_log(tmp_path, "WeiDU.log", [
        rf"~{n}\{n}.tp2~ #0 #0 // {n}" for n in ("needy", "beta", "alpha")]), EET_LOG)], index, rules)
    assert plan.residual == [] and plan.cycles == []
    assert order_of(plan) == ["alpha", "needy", "beta"]
    # behind another: beta follows needy only through mid
    rules = order_rules(tmp_path, ("needy", "mid"), ("mid", "alpha"))
    rules.rules.extend(tp2_rules(constraints))
    plan = plan_order([(write_log(tmp_path, "WeiDU.log", [
        rf"~{n}\{n}.tp2~ #0 #0 // {n}" for n in ("needy", "alpha", "mid", "beta")]), EET_LOG)],
        index, rules)
    assert plan.residual == [] and plan.cycles == [] and order_of(plan)[:2] == ["beta", "needy"]


def test_a_place_at_the_very_beginning_is_found(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["beta", "mid", "needy"],
                                 needy="BEGIN ~x~\nFORBID_COMPONENT ~beta.tp2~ 0 @1\n")
    result = resolve_refusals(plan, constraints, ruleset=order_rules(tmp_path))
    assert order_of(plan) == ["needy", "beta", "mid"]
    assert result.moved[0].where == "to the beginning"


def test_a_rule_met_by_another_alternative_does_not_hold_it_back(tmp_path, index):
    """user goes after needy or aux; aux is there already, so needy may pass it."""
    from iemod_fetch.rules import ORDER, ModSpec, Rule
    plan, constraints = in_order(tmp_path, index, ["aux", "needy", "user", "beta"], needy=EITHER)
    rules = RuleSet()
    rules.rules.append(Rule(ORDER, ModSpec("user", "user"),
                            (ModSpec("needy", "needy"), ModSpec("aux", "aux")),
                            direction="after", severity="error", any_of=True))
    result = resolve_refusals(plan, constraints, ruleset=rules)
    assert order_of(plan) == ["aux", "user", "beta", "needy"] and result.left_for_operator == []


def test_a_place_not_tried_is_said(tmp_path, index, monkeypatch):
    from iemod_fetch import resolution
    monkeypatch.setattr(resolution, "_MAX_TRIES", 4)
    names = [f"f{chr(97 + i)}{chr(97 + i)}" for i in range(12)]
    # wherever it goes before guard, wmod is taken too, and refuses last
    plan, constraints = in_order(
        tmp_path, index, ["needy", "beta", *names, "guard", "wmod", "last"], needy=EITHER,
        wmod="BEGIN ~x~\nREQUIRE_COMPONENT ~needy.tp2~ 0 @1\n",
        last="BEGIN ~x~\nFORBID_COMPONENT ~wmod.tp2~ 0 @1\n")
    rules = order_rules(tmp_path, ("needy", "guard"))
    removed, said = left_out(resolve_refusals(plan, constraints, ruleset=rules))
    assert removed == [] and "(not every place was tried)" in said["needy"]
    assert "What it needs is refused too" in said["wmod"]
    monkeypatch.setattr(resolution, "_MAX_TRIES", 40)
    _removed, said = left_out(resolve_refusals(plan, constraints, ruleset=rules))
    assert "would not be refused after" in said["needy"] and "every place" not in said["needy"]


def test_an_a_or_b_rule_does_not_forbid_keeping_both():
    """conflicts.py: only a rule the forbidding side breaks alone does."""
    from iemod_fetch.conflicts import INCOMPATIBLE, Finding, Side, _block_keep_both
    from iemod_fetch.rules import ORDER, ModSpec, Rule
    for any_of, more, blocked in ((True, (ModSpec("cc", "cc"),), ()), (False, (), ("bb",))):
        soft = Finding(kind=INCOMPATIBLE, severity="warning", log=EET_LOG,
                       left=Side("aa", "aa", ((0, "x"),), 1), right=Side("bb", "bb", ((0, "y"),), 1))
        rules = RuleSet()
        rules.rules.append(Rule(ORDER, ModSpec("bb", "bb"), (ModSpec("aa", "aa"), *more),
                                direction="before" if not any_of else "after", severity="error", any_of=any_of))
        _block_keep_both([soft], rules)
        assert soft.last_blocked == blocked, any_of


def test_a_component_is_moved_once_whatever_a_move_says(tmp_path, index, monkeypatch):
    """What makes the rounds end."""
    from iemod_fetch import resolution
    asked = []

    def move(_self, refusal, _simulation):
        asked.append(refusal.mod)
        assert len(asked) < 10
        return "x", "y"
    monkeypatch.setattr(resolution._Moving, "move", move)
    plan, constraints = in_order(tmp_path, index, ["needy", "beta"], needy=EITHER)
    resolve_refusals(plan, constraints, ruleset=RuleSet())
    assert asked == ["needy"]


def test_a_rule_on_eeex_holds_for_iex_when_a_component_is_moved(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["needy", "iex", "beta"], needy=EITHER)
    rules = order_rules(tmp_path, ("needy", "eeex"))
    result = resolve_refusals(plan, constraints, ruleset=rules)
    assert result.moved == [] and order_of(plan) == ["needy", "iex", "beta"]


def test_what_iex_stands_for_counts_when_it_is_said_that_no_order_would_do(tmp_path, index):
    plan, constraints = in_order(tmp_path, index, ["cmod", "iex", "needy"], needy=(
        "BEGIN ~x~\nREQUIRE_COMPONENT ~EEex.tp2~ 0 @1\nFORBID_COMPONENT ~cmod.tp2~ 0 @1\n"))
    rules = order_rules(tmp_path, ("cmod", "iex"))
    removed, said = left_out(resolve_refusals(plan, constraints, ruleset=rules))
    assert removed == [] and "needy" in said


def test_a_rule_naming_the_folder_is_settled_by_the_refusal_of_its_tp2(tmp_path, index):
    """The removal says "zed", the rule "bigfolder": bigfolder/setup-zed.tp2."""
    constraints = ModConstraints(by_mod=dict(CONSTRAINTS.by_mod,
                                             zed={0: Tp2Component(0, games=["BGEE"])}))
    plan = two_phase_plan(tmp_path, index, BGEE[:1], [
        EET[0], r"~bigfolder\setup-zed.tp2~ #0 #0 // z", EET[2]])
    result = resolve_refusals(plan, constraints)
    assert [(r.mod, r.components) for r in result.removed] == [("zed", (0,))]
    folder = Side(key="bigfolder", mod="bigfolder", components=((0, ""),), whole_mod=False)
    other = Side(key="eet", mod="eet", components=((0, ""),), whole_mod=False)
    finding = SimpleNamespace(kind=INCOMPATIBLE, log=EET_LOG, left=folder, right=other)
    assert settled_by(plan, finding, result.removed)
    assert "folder" not in result.as_dict()["removed"][0]
