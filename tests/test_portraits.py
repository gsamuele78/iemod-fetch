"""
Two portrait packs on one character: the later one replaces the earlier where
they write the same picture. BWS-NG grades that an error, "choose one", and
--resolve-conflicts took components out for it (read in the tp2s of
da_portraits, PaintBG and bmpp: none refuses the other).
"""
import json
from dataclasses import replace

import pytest

from iemod_fetch import api
from iemod_fetch.conflicts import build_conflict_report, group_findings
from iemod_fetch.constraints import ORIGIN
from iemod_fetch.ordering import EET_LOG, OrderIndex, plan_order
from iemod_fetch.resolution import resolve_conflicts
from iemod_fetch.rules import Install, RuleSet, _bws_entry, _drop_repeated
from iemod_fetch.weidu import parse_weidu_files

KRION = __file__.replace("test_portraits.py", "data/krion")
MANIFEST = __file__.replace("test_portraits.py", "data/mod_downloads.json")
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


def again(log, ruleset):
    """The findings once the rules of `ruleset` have been changed."""
    install = Install.from_log(parse_weidu_files([(log, None)]), label="WeiDU.log")
    return build_conflict_report([install], ruleset).findings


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
    entry = {"rule": "faces(1):looks(1)"} | ({"origin": origin} if origin else {})
    [rule] = _bws_entry("incompatible", entry, "faces.json")
    assert rule.message == f"{said} faces"


def test_a_refusal_of_the_tp2_is_said_over_a_choose_one_of_the_same_components(tmp_path):
    """Both rules, in either order: no order installs both, so "a later one
    replaces the earlier" would be false."""
    for said_first in (True, False):
        _findings, log, ruleset = judged(tmp_path, {"faces", "looks"}, ("faces(1):looks(1)",))
        [community] = ruleset.rules
        refusal = replace(community, origin=ORIGIN, message="each FORBID the other")
        ruleset.rules = [refusal, community] if said_first else [community, refusal]
        [found] = again(log, ruleset)
        assert not found.choose_one and not found.remedy.startswith("choose one")


def test_a_record_that_says_its_tp2_says_so_is_not_choose_one(tmp_path):
    """hps_portraits_project #501-621 against #6-9, "you need to uninstall it
    first": BWS-NG records it with "origin": "tp2"."""
    _findings, log, ruleset = judged(tmp_path, {"faces", "looks"}, ())
    ruleset.rules = _bws_entry("incompatible", {"rule": "faces(1):looks(1)", "origin": "tp2"},
                               "faces.json")
    assert [f.choose_one for f in again(log, ruleset)] == [False]


def test_neither_portrait_side_is_recommended_for_removal(tmp_path):
    rules = ("looks(1|2):faces(1)",)         # two components against one: unequal
    [plain], _log, _rules = judged(tmp_path, set(), rules)
    assert any(o.recommended for o in plain.options)
    [chosen], _log, _rules = judged(tmp_path, {"faces", "looks"}, rules)
    assert not any(o.recommended for o in chosen.options)


def test_a_choose_one_and_an_error_of_one_pair_are_two_entries(tmp_path):
    _findings, log, ruleset = judged(tmp_path, {"faces", "looks"},
                                     ("faces(1):looks(1)", "faces(1):looks(2)"))
    ruleset.rules = [ruleset.rules[0], replace(ruleset.rules[1], origin=ORIGIN)]
    found = again(log, ruleset)
    assert len(group_findings([f.as_dict() for f in found])) == 2


def test_the_run_knows_portrait_mods_by_what_the_records_say(tmp_path):
    records = tmp_path / "records"
    records.mkdir()
    for name in ("faces", "looks"):
        (records / f"{name}.json").write_text(json.dumps(
            {"tp2": name, "name": name, "categories": ["portrait"]}), encoding="utf-8")
    log = tmp_path / "WeiDU.log"
    log.write_text("\n".join(LINES) + "\n", encoding="utf-8")
    (tmp_path / "incompatibilities.json").write_text(
        json.dumps([{"rule": "faces(1):looks(1)", "severity": "error"}]), encoding="utf-8")
    api.run(api.Settings(
        check_only=True, quiet=True, manifest=MANIFEST, weidu_log=[f"{log}:EET"],
        target=str(tmp_path / "Mods"), rules=[str(tmp_path / "incompatibilities.json")],
        mod_db=str(records), conflict_report=str(tmp_path / "out.json"),
        no_update_data=True, no_default_data=True))
    with open(tmp_path / "out.json", encoding="utf-8") as fh:
        assert [f.get("choose_one") for f in json.load(fh)["findings"]] == [True]


@pytest.mark.parametrize("curated", [0, 1])
def test_a_repeated_entry_keeps_that_the_tp2_says_it(curated):
    """The plain entry first, the one with "origin": "tp2" dropped as equal."""
    entry = {"rule": "faces(1):looks(1)"}
    stated = [*_bws_entry("incompatible", entry, "faces.json"),
              *_bws_entry("incompatible", entry | {"origin": "tp2"}, "looks.json")]
    assert [r.tp2_says for r in _drop_repeated(stated, curated)] == [True]
