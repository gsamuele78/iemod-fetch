"""
The report kept one rule per pair of mods, whatever its severity: the first in
the rule file. A warning stated before an error on the same pair hid it from the
player, and from --resolve-conflicts (4.5.0 too).
"""
import io
import itertools
import json
from dataclasses import replace

import pytest

from iemod_fetch.conflicts import (
    build_conflict_report,
    group_findings,
    render_conflict_report,
)
from iemod_fetch.decisions import parse_decisions
from iemod_fetch.ordering import EET_LOG, OrderIndex, plan_order
from iemod_fetch.resolution import apply_decisions, resolve_conflicts
from iemod_fetch.rules import (
    INCOMPATIBLE,
    ORDER,
    Install,
    ModSpec,
    Rule,
    RuleSet,
    Violation,
    _dedupe,
    check,
    check_all,
)
from iemod_fetch.weidu import parse_weidu_files

LINES = ["~alpha/alpha.tp2~ #0 #1 // a1", "~alpha/alpha.tp2~ #0 #2 // a2",
         "~alpha/alpha.tp2~ #0 #3 // a3", "~beta/beta.tp2~ #0 #1 // b1",
         "~beta/beta.tp2~ #0 #2 // b2", "~beta/beta.tp2~ #0 #3 // b3"]


def rule(severity, left, right):
    return {"rule": f"alpha({left}):beta({right})", "severity": severity,
            "translations": {"en_US": f"{severity} {left}-{right}"}}


WARNING, ERROR = rule("warning", "1", "1"), rule("error", "2|3", "2")
KRION = __file__.replace("test_hidden_errors.py", "data/krion")


def judged(tmp_path, rules):
    log = tmp_path / "WeiDU.log"
    log.write_text("\n".join(LINES) + "\n", encoding="utf-8")
    path = tmp_path / "incompatibilities.json"
    path.write_text(json.dumps(rules), encoding="utf-8")
    ruleset = RuleSet.load([str(path)])
    install = Install.from_log(parse_weidu_files([(str(log), None)]), label="WeiDU.log")
    return build_conflict_report([install], ruleset).findings, str(log), ruleset


def shown(findings):
    return {(f.severity, f.left.numbers, f.right.numbers) for f in findings}


@pytest.mark.parametrize("order", list(itertools.permutations([WARNING, ERROR])))
def test_an_error_is_never_hidden_behind_a_warning(tmp_path, order):
    findings, _log, _rules = judged(tmp_path, list(order))
    assert shown(findings) == {("warning", (1,), (1,)), ("error", (2, 3), (2,))}


def test_the_ids_saved_today_stay(tmp_path):
    """A decision names a finding by its id: the one shown before keeps it."""
    [alone], _log, _rules = judged(tmp_path, [WARNING])
    findings, _log, _rules = judged(tmp_path, [WARNING, ERROR])
    assert alone.id in {f.id for f in findings}
    [error], _log, _rules = judged(tmp_path, [ERROR])
    assert error.id in {f.id for f in findings}


def test_the_same_components_said_twice_are_one_finding_the_error(tmp_path):
    findings, _log, _rules = judged(tmp_path, [rule("warning", "2", "2"),
                                               rule("error", "2", "2")])
    assert [f.severity for f in findings] == ["error"]


def test_resolve_conflicts_sees_the_error(tmp_path):
    _findings, log, ruleset = judged(tmp_path, [WARNING, ERROR])
    plan = plan_order([(log, EET_LOG)], OrderIndex.load(KRION), ruleset)
    report = build_conflict_report(plan.installs(), ruleset, None, plan)
    [removed] = resolve_conflicts(plan, report, ruleset).removed
    assert (removed.mod, removed.components) == ("beta", (2,))


@pytest.mark.parametrize("held", ["suppressed", "stale_risk"])
def test_one_held_back_does_not_hide_one_that_counts(held):
    said = Violation(INCOMPATIBLE, "error", "A and B are incompatible")
    setattr(said, held, "not counted")
    counts = Violation(INCOMPATIBLE, "error", "A and B are incompatible")
    assert any(v.blocking for v in _dedupe([said, counts]))


def test_the_order_page_gets_each_broken_sentence_once():
    from iemod_fetch import api
    said = [Violation(ORDER, severity, "A should be installed before B")
            for severity in ("error", "warning")]
    assert api._sentences(said) == ["A should be installed before B"]


@pytest.mark.parametrize("warned_first", [True, False])
def test_an_order_error_is_never_hidden_behind_an_order_warning(tmp_path, warned_first):
    """A real preset: the mod's ini says "tweaks before options" as a warning,
    and its tp2 requires two tweaks there as errors. Only the warning came out."""
    log = tmp_path / "WeiDU.log"
    log.write_text("~options/options.tp2~ #0 #38 // a\n~options/options.tp2~ #0 #40 // b\n"
                   "~tweaks/tweaks.tp2~ #0 #3350 // c\n~tweaks/tweaks.tp2~ #0 #3400 // d\n",
                   encoding="utf-8")
    install = Install.from_log(parse_weidu_files([(str(log), None)]), label="WeiDU.log")
    ruleset = RuleSet()
    tweaks = ModSpec("tweaks", "tweaks")
    said = Rule(ORDER, tweaks, (ModSpec("options", "options"),), severity="warning",
                direction="before", origin="mod ini")
    required = [Rule(ORDER, ModSpec("tweaks", "tweaks", frozenset({needed})),
                     (ModSpec("options", "options", frozenset({number})),),
                     severity="error", direction="before", origin="tp2")
                for number, needed in ((38, 3350), (40, 3400))]
    ruleset.rules.extend([said, *required] if warned_first else [*required, said])
    for found in (check(install, ruleset), check_all([install], ruleset)):   # both callers
        assert sorted(v.severity for v in found if v.kind == ORDER) == ["error", "warning"]


# ------------------------------------------------ every rule of a pair is said
MANY = [ERROR, WARNING, rule("error", "1", "3"), rule("error", "1", "1")]


def test_every_rule_of_a_pair_is_a_finding_with_its_own_components(tmp_path):
    findings, _log, _rules = judged(tmp_path, MANY)
    # the warning names the same components as an error: one finding, the graver
    assert shown(findings) == {("error", (2, 3), (2,)), ("error", (1,), (3,)),
                               ("error", (1,), (1,))}
    [same] = [f for f in findings if f.right.numbers == (1,)]
    assert same.reason == "error 1-1; also as a warning: warning 1-1"
    groups = group_findings([f.as_dict() for f in findings])
    assert [len(g) for g in groups] == [3]


def test_two_reasons_for_the_same_components_are_both_said(tmp_path):
    other = dict(rule("error", "2", "2"), translations={"en_US": "another reason"})
    [found], _log, _rules = judged(tmp_path, [rule("error", "2", "2"), other])
    assert found.reason == "error 2-2; another reason"


def test_resolution_goes_rule_by_rule_and_leaves_ties_as_errors(tmp_path):
    """One entry on screen, but never the union of its components taken out."""
    rules = [rule("error", "2|3", "3"), rule("error", "1", "3")]
    _findings, log, ruleset = judged(tmp_path, rules)
    plan = plan_order([(log, EET_LOG)], OrderIndex.load(KRION), ruleset)
    report = build_conflict_report(plan.installs(), ruleset, None, plan)
    result = resolve_conflicts(plan, report, ruleset)
    # beta #3 is the cheaper side of the first; the second is then settled
    assert [(r.mod, r.components) for r in result.removed] == [("beta", (3,))]
    _findings, log, ruleset = judged(tmp_path, [rule("error", "1", "1"), ERROR])
    plan = plan_order([(log, EET_LOG)], OrderIndex.load(KRION), ruleset)
    report = build_conflict_report(plan.installs(), ruleset, None, plan)
    result = resolve_conflicts(plan, report, ruleset)
    assert [r.components for r in result.removed] == [(2,)]
    assert len(result.left_for_operator) == 1        # 1 against 1: a tie, still an error
    assert "equal number" in result.left_for_operator[0].why


def test_the_text_report_says_each_rule_of_a_pair(tmp_path):
    log = tmp_path / "WeiDU.log"
    findings, _log, ruleset = judged(tmp_path, MANY + [rule("error", "3", "1"),
                                                       rule("error", "3", "3")])
    install = Install.from_log(parse_weidu_files([(str(log), None)]), label="WeiDU.log")
    out = io.StringIO()
    render_conflict_report(build_conflict_report([install], ruleset), out)
    text = out.getvalue()
    assert "5 rules on alpha and beta" in text
    assert "... 2 more rules on this pair" in text and text.count("why: error") == 3


def test_a_decision_is_about_its_rule_alone(tmp_path):
    """"Keep both" said of one rule of a pair accepts no other in silence."""
    findings, log, ruleset = judged(tmp_path, [rule("error", "1", "1"), ERROR])
    plan = plan_order([(log, EET_LOG)], OrderIndex.load(KRION), ruleset)
    report = build_conflict_report(plan.installs(), ruleset, None, plan)
    one, other = [f.id for f in report.findings]
    decisions = parse_decisions(json.dumps(
        {"schema_version": 1, "decisions": [{"finding": one, "accept": "I want both"}]}), source="d")
    result = apply_decisions(plan, report, decisions, ruleset)
    assert [a.finding_id for a in result.accepted] == [one]
    result = resolve_conflicts(plan, report, ruleset, skip=decisions.findings)
    named = {u.finding_id for u in result.left_for_operator} | {
        r.finding_id for r in result.removed}
    assert other in named and one not in named


# ------------------------------------------------------ the review of 360602e
def resolved(tmp_path, rules):
    _findings, log, ruleset = judged(tmp_path, rules)
    plan = plan_order([(log, EET_LOG)], OrderIndex.load(KRION), ruleset)
    report = build_conflict_report(plan.installs(), ruleset, None, plan)
    return plan, report, resolve_conflicts(plan, report, ruleset)


def test_a_tie_a_later_removal_ended_is_not_left_to_anyone(tmp_path):
    _plan, _report, result = resolved(tmp_path, [rule("error", "1", "1"),
                                                 rule("error", "2|3", "1")])
    assert [(r.mod, r.components) for r in result.removed] == [("beta", (1,))]
    assert result.left_for_operator == []


def test_the_open_ties_of_one_pair_are_said_together(tmp_path):
    _plan, _report, result = resolved(tmp_path, [rule("error", str(n), str(m))
                                                 for n in (1, 2) for m in (1, 2)])
    text = result.render()
    assert "4 rules on alpha and beta" in text and "... 1 more rules on this pair" in text
    assert "pair" not in json.dumps(result.as_dict()["left_for_operator"][0])


def both_ways(first, second):
    a = {"rule": "alpha(1):beta(1)", "severity": "error", "translations": {"en_US": "a"}}
    b = {"rule": "beta(1):alpha(1)", "severity": "error", "translations": {"en_US": "b"}}
    return [a | first, b | second]


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_the_stronger_proof_stands_when_said_from_both_ends(tmp_path, order):
    rules = both_ways({"evidenceLevel": "speculative"}, {})
    findings, _log, ruleset = judged(tmp_path, [rules[i] for i in order])
    ruleset.rules = [replace(r, evidence="speculative" if r.message == "a" else "")
                     for r in ruleset.rules]
    install = Install.from_log(parse_weidu_files([(str(tmp_path / "WeiDU.log"), None)]),
                               label="WeiDU.log")
    [found] = build_conflict_report([install], ruleset).findings
    assert found.evidence == "" and "a" in found.reason and "b" in found.reason


def test_an_answer_to_a_warning_is_not_one_to_the_error_it_hid(tmp_path):
    """imoen_forever and ImoenRomance: 4.5.0 showed the warning, said first."""
    warned = rule("warning", "1", "1") | {"translations": {"en_US": "only a warning"}}
    [alone], _log, _rules = judged(tmp_path, [warned])
    [hid], log, ruleset = judged(tmp_path, [warned, rule("error", "1", "1")])
    assert hid.severity == "error" and hid.id != alone.id
    assert "also as a warning: only a warning" in hid.reason
    decisions = parse_decisions(json.dumps({"schema_version": 1, "decisions": [
        {"finding": alone.id, "accept": "I saw the warning"}]}), source="d")
    plan = plan_order([(log, EET_LOG)], OrderIndex.load(KRION), ruleset)
    report = build_conflict_report(plan.installs(), ruleset, None, plan)
    result = apply_decisions(plan, report, decisions, ruleset)
    assert result.stale_decisions == [alone.id] and result.accepted == []
    # said after the error, 4.5.0 showed the error: its id stays
    [error], _log, _rules = judged(tmp_path, [rule("error", "1", "1")])
    [after], _log, _rules = judged(tmp_path, [rule("error", "1", "1"), warned])
    assert after.id == error.id


def entry(**changed):
    base = {"id": "conflict-1", "kind": "incompatible", "severity": "error", "log": "a",
            "left": {"mod": "x", "whole_mod": False}, "right": {"mod": "y", "whole_mod": False},
            "options": [{"description": "install x before y"}]}
    return base | changed


@pytest.mark.parametrize("changed", [
    {"severity": "warning"}, {"log": "b"}, {"suppressed": "held"}, {"stale_risk": "old"},
    {"fixed_by_plan": True}, {"choose": None, "decision": {"accept": "yes"}},
    {"left": {"mod": "x", "whole_mod": True}}, {"right": {"mod": "z", "whole_mod": False}},
    {"kind": "order"}])
def test_what_differs_in_one_of_these_is_not_put_together(changed):
    assert len(group_findings([entry(), entry(**changed)])) == 2
    assert len(group_findings([entry(), entry()])) == 1


def test_two_opposite_orders_are_two_entries():
    orders = [entry(kind="order"),
              entry(kind="order", options=[{"description": "install y before x"}])]
    assert len(group_findings(orders)) == 2
