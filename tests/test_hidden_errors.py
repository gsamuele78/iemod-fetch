"""
The report kept one rule per pair of mods, whatever its severity: the first in
the rule file. A warning stated before an error on the same pair hid it from the
player, and from --resolve-conflicts (4.5.0 too).
"""
import itertools
import json

import pytest

from iemod_fetch.conflicts import build_conflict_report
from iemod_fetch.ordering import EET_LOG, OrderIndex, plan_order
from iemod_fetch.resolution import resolve_conflicts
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
