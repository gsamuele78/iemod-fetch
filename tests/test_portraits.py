"""
Two portrait packs on one character: the later one replaces the earlier where
they write the same picture. BWS-NG grades that an error, "choose one", and
--resolve-conflicts took components out for it (read in the tp2s of
da_portraits, PaintBG and bmpp: none refuses the other).
"""
import json

import pytest

from iemod_fetch.conflicts import build_conflict_report, group_findings
from iemod_fetch.ordering import EET_LOG, OrderIndex, plan_order
from iemod_fetch.resolution import resolve_conflicts
from iemod_fetch.rules import Install, RuleSet
from iemod_fetch.weidu import parse_weidu_files

KRION = __file__.replace("test_portraits.py", "data/krion")
LINES = ["~faces/faces.tp2~ #0 #1 // a", "~looks/looks.tp2~ #0 #1 // b",
         "~looks/looks.tp2~ #0 #2 // c", "~story/story.tp2~ #0 #1 // d",
         "~other/other.tp2~ #0 #1 // e"]


def judged(tmp_path, portraits, rules=("faces(1):looks(1|2)", "story(1):other(1)")):
    log = tmp_path / "WeiDU.log"
    log.write_text("\n".join(LINES) + "\n", encoding="utf-8")
    path = tmp_path / "incompatibilities.json"
    path.write_text(json.dumps([{"rule": r, "severity": "error"} for r in rules]),
                    encoding="utf-8")
    ruleset = RuleSet.load([str(path)])
    ruleset.portraits = frozenset(portraits)
    install = Install.from_log(parse_weidu_files([(str(log), None)]), label="WeiDU.log")
    return build_conflict_report([install], ruleset).findings, str(log), ruleset


def test_two_portrait_mods_are_choose_one_listed_after_the_other_errors(tmp_path):
    rules = ("faces(1):looks(1)", "story(1):other(1)")
    findings, _log, _rules = judged(tmp_path, {"faces", "looks"}, rules)
    assert [(f.left.key, f.severity, f.choose_one) for f in findings] == [
        ("story", "error", False), ("faces", "error", True)]
    chosen = findings[1]
    assert chosen.remedy.startswith("choose one:")
    assert not any(o.recommended for o in chosen.options)
    assert chosen.as_dict()["choose_one"] is True
    assert len(group_findings([f.as_dict() for f in findings])) == 2


@pytest.mark.parametrize("portraits", [set(), {"faces"}, {"looks"}])
def test_with_one_side_of_another_or_no_known_kind_it_stays_an_error(tmp_path, portraits):
    findings, _log, _rules = judged(tmp_path, portraits, ("faces(1):looks(1)",))
    assert [f.choose_one for f in findings] == [False]


def test_nothing_is_taken_out_of_portrait_mods_by_itself(tmp_path):
    _findings, log, ruleset = judged(tmp_path, {"faces", "looks"},
                                     ("faces(1):looks(1)", "looks(1):looks(2)",
                                      "story(1):other(1)"))
    plan = plan_order([(log, EET_LOG)], OrderIndex.load(KRION), ruleset)
    report = build_conflict_report(plan.installs(), ruleset, None, plan)
    result = resolve_conflicts(plan, report, ruleset)
    assert result.removed == []
    assert "left for you to decide (3), 2 of them between portrait mods" in result.render()


def test_the_mods_own_tp2_forbidding_stays_an_error(tmp_path):
    from iemod_fetch.constraints import ORIGIN
    findings, _log, ruleset = judged(tmp_path, {"faces", "looks"}, ("faces(1):looks(1)",))
    ruleset.rules = [type(r)(**{**r.__dict__, "origin": ORIGIN}) for r in ruleset.rules]
    log = tmp_path / "WeiDU.log"
    install = Install.from_log(parse_weidu_files([(str(log), None)]), label="WeiDU.log")
    assert [f.choose_one for f in build_conflict_report([install], ruleset).findings] == [False]


@pytest.mark.parametrize("origin, said", [
    ("ini", "declared in the INI of"), ("tp2", "declared in the TP2 of"),
    ("infinity_insanity", "from infinity_insanity, in the record of"),
    (None, "in the record of")])
def test_who_says_a_rule_with_no_words_is_named(origin, said):
    from iemod_fetch.rules import _bws_entry
    entry = {"rule": "faces(1):looks(1)"} | ({"origin": origin} if origin else {})
    [rule] = _bws_entry("incompatible", entry, "faces.json")
    assert rule.message == f"{said} faces"
