"""
BigWorldSetup-Next-Generation 1.0.0-beta keeps most rules in each mod's own
record, `data/mods/<id>.json` under `rules`, not in `data/rules/*.json`
(ADR-0016, amendment).

The notation is BWS-NG's (GPL-3.0, Selphira/BigWorldSetup-Next-Generation, read
at commit 473044d). The records below are invented: no upstream data is copied.
"""
import builtins
import json

import pytest

from iemod_fetch.conflicts import build_conflict_report
from iemod_fetch.kinds import BWS_NG, LCC_DOCS, kinds
from iemod_fetch.rules import DEPENDS, INCOMPATIBLE, ORDER, Install, RuleSet, check
from iemod_fetch.weidu import parse_weidu_log


def data(tmp_path, records, files=None):
    """A BWS-NG `data/` folder; returns its `rules` directory."""
    tmp_path.mkdir(exist_ok=True)
    for folder, content in (("rules", files or {"order.json": {"rules": []}}),
                            ("mods", records)):
        (tmp_path / folder).mkdir()
        for name, payload in content.items():
            (tmp_path / folder / name).write_text(json.dumps(payload), encoding="utf-8")
    return str(tmp_path / "rules")


def record(**sections):
    return {"tp2": "alpha", "rules": {k: list(v) for k, v in sections.items()}}


def load(tmp_path, **sections):
    return RuleSet.load([data(tmp_path, {"alpha.json": record(**sections)})])


def found(ruleset, *installed):
    """The findings for a log of (mod, component) pairs, in install order."""
    text = "".join(f"~{mod}\\{mod}.tp2~ #0 #{comp} // c\n" for mod, comp in installed)
    return check(Install.from_log(parse_weidu_log(text)), ruleset)


def test_the_rules_beside_the_rule_folder_are_loaded(tmp_path):
    ruleset = load(
        tmp_path,
        order=[{"rule": "alpha(-):beta(-)", "direction": "before", "severity": "warning"}],
        incompatibilities=[{"rule": "alpha(1):gamma(2)", "severity": "error"}],
        dependencies=[{"rule": "alpha(3):delta(0)", "severity": "error"}])
    assert sorted(r.kind for r in ruleset.rules) == sorted([ORDER, INCOMPATIBLE, DEPENDS])
    assert not ruleset.warnings
    assert all(r.message and r.origin == "alpha.json" for r in ruleset.rules)
    assert [f.kind for f in found(ruleset, ("alpha", 1), ("gamma", 2))] == [INCOMPATIBLE]


def test_a_mods_folder_given_as_rules_is_read_too(tmp_path):
    data(tmp_path, {"alpha.json": record(
        incompatibilities=[{"rule": "alpha(1):gamma(2)", "severity": "error"}])})
    assert len(RuleSet.load([str(tmp_path / "mods")])) == 1


def test_records_without_rules_add_nothing(tmp_path):
    assert len(RuleSet.load([data(tmp_path, {"alpha.json": {"tp2": "alpha"}})])) == 0


def test_an_incompatibility_of_three_sides_is_every_pair(tmp_path):
    ruleset = load(tmp_path, incompatibilities=[
        {"rule": "alpha(1):beta(2):gamma(3)", "severity": "error"}])
    assert len(ruleset) == 3
    assert len(found(ruleset, ("beta", 2), ("gamma", 3))) == 1


def test_a_conflict_both_records_declare_is_reported_once(tmp_path):
    rules = data(tmp_path, {
        "alpha.json": record(incompatibilities=[{"rule": "alpha(1):beta(2)"}]),
        "beta.json": record(incompatibilities=[{"rule": "beta(2):alpha(1)"}])})
    assert len(RuleSet.load([rules])) == 1


def test_a_component_does_not_conflict_with_itself(tmp_path):
    ruleset = load(tmp_path, incompatibilities=[
        {"rule": "alpha(1,2):alpha(2,3)", "severity": "error"}])
    assert found(ruleset, ("alpha", 2)) == []
    assert len(found(ruleset, ("alpha", 2), ("alpha", 3))) == 1
    assert len(found(ruleset, ("alpha", 1), ("alpha", 2))) == 1


def test_an_and_target_needs_each_mod(tmp_path):
    ruleset = load(tmp_path, dependencies=[
        {"rule": "alpha(0):beta(1)&gamma(2)", "severity": "error"}])
    assert len(found(ruleset, ("alpha", 0), ("beta", 1))) == 1
    assert found(ruleset, ("alpha", 0), ("beta", 1), ("gamma", 2)) == []


def test_mode_all_needs_every_component_and_any_needs_one(tmp_path):
    ruleset = load(tmp_path, dependencies=[
        {"rule": "alpha(0):beta(1,2)", "severity": "error", "mode": "all"},
        {"rule": "alpha(9):beta(1,2)", "severity": "error"}])
    assert [f.left_components for f in found(ruleset, ("beta", 1), ("alpha", 0),
                                             ("alpha", 9))] == [(0,)]
    assert found(ruleset, ("beta", 1), ("beta", 2), ("alpha", 0)) == []


def test_an_and_source_applies_only_with_each_of_them(tmp_path):
    ruleset = load(tmp_path, dependencies=[
        {"rule": "alpha(0)&beta(0):gamma(1)", "severity": "error"}])
    assert found(ruleset, ("alpha", 0)) == []
    assert len(found(ruleset, ("alpha", 0), ("beta", 0))) == 1


def test_an_or_source_is_each_of_them(tmp_path):
    ruleset = load(tmp_path, dependencies=[
        {"rule": "alpha(-)|beta(-):gamma(1)", "severity": "error"}])
    assert len(found(ruleset, ("beta", 7))) == 1


def test_an_optional_dependency_is_not_a_missing_one(tmp_path):
    ruleset = load(tmp_path, dependencies=[
        {"rule": "alpha(0):beta(1)", "severity": "warning", "optional": True}])
    assert ruleset.rules[0].optional
    assert found(ruleset, ("alpha", 0)) == []


def test_a_sub_component_number_names_its_component(tmp_path):
    ruleset = load(tmp_path, incompatibilities=[{"rule": "alpha(1):beta(3183.4.1)"}])
    assert ruleset.rules[0].right[0].components == frozenset({3183})


def test_a_rule_the_notation_cannot_say_is_a_warning(tmp_path):
    ruleset = load(tmp_path, order=[{"rule": "alpha(1):beta(1):gamma(1)"}],
                   dependencies=[{"rule": "alpha(1)"}],
                   incompatibilities=[{"rule": "alpha(1)&beta(1):gamma(1)"}])
    assert len(ruleset) == 0 and len(ruleset.warnings) == 3


def test_only_bws_ng_repeats_are_dropped(tmp_path):
    """krion64 states a conflict from both mods, each with its own reason."""
    def krion(me, other):
        return {"t": me, "conflicts": [{"with": other, "severity": "hard",
                                        "reason": f"{me}'s reason"}]}
    mods = tmp_path / "mods"
    mods.mkdir()
    for me, other in (("alpha", "beta"), ("beta", "alpha")):
        (mods / f"{me}.json").write_text(json.dumps(krion(me, other)), encoding="utf-8")
    bws = data(tmp_path / "bws", {})
    assert len(RuleSet.load([str(mods)])) == 2
    assert len(RuleSet.load([bws, str(mods)])) == 2


def test_the_categories_upstream_uses_since_december_are_kinds():
    assert kinds(["Sort"], LCC_DOCS) == kinds(["Objet"], LCC_DOCS) == ("spells and items",)
    assert kinds(["party"], BWS_NG) == ("party customisation",)


def test_two_records_with_different_component_lists_report_one_finding(tmp_path):
    """Each mod states the pair from its own end, so the rules are not equal."""
    rules = data(tmp_path, {
        "alpha.json": record(incompatibilities=[{"rule": "alpha(1):beta(2,3)"}]),
        "beta.json": record(incompatibilities=[{"rule": "beta(2):alpha(1,4)"}])})
    assert len(found(RuleSet.load([rules]), ("alpha", 1), ("beta", 2))) == 1


def test_a_curated_rule_keeps_its_sides_and_so_its_finding_id(tmp_path):
    """`Finding.id` hashes left and right: turned, a saved decision goes stale."""
    curated = {"rule": "zeta(1):alpha(2)", "severity": "error"}
    files = {"incompatibilities.json": {"rules": [curated]}}
    rules = data(tmp_path, {"alpha.json": record(
        incompatibilities=[{"rule": "alpha(2,3):zeta(1)"}])}, files)
    text = "".join(f"~{m}\\{m}.tp2~ #0 #{c} // c\n" for m, c in (("zeta", 1), ("alpha", 2)))
    installs = [Install.from_log(parse_weidu_log(text))]

    def ids(ruleset):
        return [f.id for f in build_conflict_report(installs, ruleset).findings]
    alone = RuleSet.from_mapping(files["incompatibilities.json"], INCOMPATIBLE,
                                 "incompatibilities.json")
    assert ids(RuleSet.load([rules])) == ids(alone)


@pytest.mark.parametrize("translations", [[], "text", 3, {"en_US": ["x"]}])
def test_translations_that_are_not_a_mapping_of_texts_do_not_crash(tmp_path, translations):
    entry = {"rule": "alpha(1):beta(2)", "translations": translations}
    ruleset = RuleSet.load([data(tmp_path, {"alpha.json": record(incompatibilities=[entry])},
                                 {"order.json": {"rules": [entry]}})])
    assert len(ruleset) == 2 and all(isinstance(r.message, str) for r in ruleset.rules)


def test_an_unknown_section_is_a_warning_and_the_rest_is_read(tmp_path):
    ruleset = load(tmp_path, incompatibilities=[{"rule": "alpha(1):beta(2)"}],
                   recommendations=[{"rule": "alpha(1):beta(2)"}])
    assert len(ruleset) == 1
    assert any("recommendations" in w for w in ruleset.warnings)


def test_an_and_source_of_an_order_rule_is_each_of_them(tmp_path):
    ruleset = load(tmp_path, order=[
        {"rule": "alpha(0)&beta(0):gamma(1)", "direction": "before"}])
    assert [(r.left.mod, r.also) for r in ruleset.rules] == [("alpha", ()), ("beta", ())]
    assert len(found(ruleset, ("gamma", 1), ("alpha", 0))) == 1


def test_a_quoted_mod_name_holds_the_delimiters(tmp_path):
    ruleset = load(tmp_path, incompatibilities=[{"rule": '"a:b&c (x)"(1):beta(2)'}])
    assert not ruleset.warnings
    assert ruleset.rules[0].left.display == "a:b&c (x)"
    assert ruleset.rules[0].left.components == frozenset({1})


def test_a_direction_that_is_neither_before_nor_after_is_a_warning(tmp_path):
    entry = {"rule": "alpha(1):beta(2)", "direction": "sideways"}
    ruleset = RuleSet.load([data(tmp_path, {"alpha.json": record(order=[entry])},
                                 {"order.json": {"rules": [entry]}})])
    assert len(ruleset) == 0 and len(ruleset.warnings) == 2


def test_an_unreadable_record_is_a_warning_and_each_is_read_once(tmp_path, monkeypatch):
    rules = data(tmp_path, {"alpha.json": record(
        incompatibilities=[{"rule": "alpha(1):beta(2)"}])})
    (tmp_path / "mods" / "broken.json").write_text("{", encoding="utf-8")
    opened = []
    real = builtins.open

    def counting(file, *args, **kwargs):
        opened.append(str(file))
        return real(file, *args, **kwargs)
    monkeypatch.setattr(builtins, "open", counting)
    ruleset = RuleSet.load([rules])
    assert len(ruleset) == 1 and any("broken.json" in w for w in ruleset.warnings)
    assert sum(f.endswith("alpha.json") for f in opened) == 1


def report_ids(tmp_path, records, *installed):
    ruleset = RuleSet.load([data(tmp_path, records)])
    text = "".join(f"~{m}\\{m}.tp2~ #0 #{c} // c\n" for m, c in installed)
    installs = [Install.from_log(parse_weidu_log(text))]
    return [f.id for f in build_conflict_report(installs, ruleset).findings]


@pytest.mark.parametrize("pair,installed", [
    (("alpha(1):beta(2)", "beta(2):alpha(1)"), (("alpha", 1), ("beta", 2))),
    (("alpha(1):alpha(2)", "alpha(2):alpha(1)"), (("alpha", 1), ("alpha", 2))),
])
def test_a_record_findings_id_does_not_depend_on_which_file_says_it(tmp_path, pair,
                                                                    installed):
    """A new record upstream must not make a saved decision stale."""
    mine, theirs = ({"alpha.json": record(incompatibilities=[{"rule": text}])}
                    for text in pair)
    before = report_ids(tmp_path / "1", mine, *installed)
    assert before == report_ids(tmp_path / "2", theirs, *installed)
    both = {"aaa.json": theirs["alpha.json"], **mine}
    assert before == report_ids(tmp_path / "3", both, *installed)


@pytest.mark.parametrize("severity", [["error"], 1, {"level": "error"}])
def test_a_severity_that_is_not_a_text_is_a_warning(tmp_path, severity):
    entry = {"rule": "alpha(1):beta(2)", "severity": severity}
    ruleset = RuleSet.load([data(tmp_path, {"alpha.json": record(incompatibilities=[entry])},
                                 {"order.json": {"rules": [entry]}})])
    assert sorted(r.severity for r in ruleset.rules) == ["error", "warning"]
    assert sum("severity" in w for w in ruleset.warnings) == 2


def test_both_readers_ignore_a_direction_outside_an_order_rule(tmp_path):
    entry = {"rule": "alpha(1):beta(2)", "direction": "sideways"}
    ruleset = RuleSet.load([data(
        tmp_path, {"alpha.json": record(incompatibilities=[entry])},
        {"incompatibilities.json": {"rules": [{**entry, "rule": "gamma(1):delta(2)"}]}})])
    assert len(ruleset) == 2 and not ruleset.warnings


def test_a_record_with_only_unknown_sections_and_no_tp2_is_a_warning(tmp_path):
    rules = data(tmp_path, {"alpha.json": {"rules": {"recommendations": []}}})
    assert any("alpha.json" in w for w in RuleSet.load([rules]).warnings)


def test_a_record_finding_still_shows_which_record_said_it(tmp_path):
    rules = data(tmp_path, {"alpha.json": record(
        incompatibilities=[{"rule": "alpha(1):beta(2)"}])})
    assert RuleSet.load([rules]).rules[0].origin == "alpha.json"


@pytest.mark.parametrize("sections,installed", [
    ({"order": [{"rule": "gamma(-):beta(-)", "direction": "before"}]},
     (("beta", 0), ("gamma", 0))),
    ({"dependencies": [{"rule": "beta(5):delta(-)"}]}, (("beta", 5),)),
])
def test_renaming_a_record_moves_no_order_or_dependency_id(tmp_path, sections, installed):
    before = report_ids(tmp_path / "1", {"beta.json": record(**sections)}, *installed)
    assert len(before) == 1
    assert before == report_ids(tmp_path / "2", {"zbeta.json": record(**sections)},
                                *installed)


def test_a_mirrored_order_rule_has_the_same_id(tmp_path):
    """`alpha before beta` and `beta after alpha` are one finding, one id."""
    def ids(where, rule, direction):
        entry = {"rule": rule, "direction": direction}
        return report_ids(tmp_path / where, {"alpha.json": record(order=[entry])},
                          ("beta", 0), ("alpha", 0))
    said = ids("1", "alpha(-):beta(-)", "before")
    assert len(said) == 1 and said == ids("2", "beta(-):alpha(-)", "after")
    # the opposite claim is another finding
    assert ids("3", "alpha(-):beta(-)", "after") == [] != said


def test_two_records_that_contradict_each_other_keep_two_ids(tmp_path):
    rules = data(tmp_path, {
        "alpha.json": record(order=[{"rule": "alpha(-):beta(-)", "direction": "before"}]),
        "beta.json": record(order=[{"rule": "beta(-):alpha(-)", "direction": "before"}])})
    text = "".join(f"~{m}\\{m}.tp2~ #0 #{c} // c\n"
                   for m, c in (("alpha", 0), ("beta", 0), ("alpha", 1)))
    report = build_conflict_report([Install.from_log(parse_weidu_log(text))],
                                   RuleSet.load([rules]))
    assert len({f.id for f in report.findings}) == len(report.findings) == 2


def same_mod_report(tmp_path, entries, *order):
    ruleset = RuleSet.load([data(tmp_path, {"alpha.json": record(order=entries)})])
    text = "".join(f"~alpha\\alpha.tp2~ #0 #{c} // c{c}\n" for c in order)
    return build_conflict_report([Install.from_log(parse_weidu_log(text))],
                                 ruleset).findings


def test_opposite_orders_within_one_mod_have_two_ids(tmp_path):
    """Both sides are one mod: its key alone cannot say which goes first."""
    (before,) = same_mod_report(tmp_path / "1", [
        {"rule": "alpha(1):alpha(3)", "direction": "before"}], 3, 1)
    (after,) = same_mod_report(tmp_path / "2", [
        {"rule": "alpha(1):alpha(3)", "direction": "after"}], 1, 3)
    (mirrored,) = same_mod_report(tmp_path / "3", [
        {"rule": "alpha(3):alpha(1)", "direction": "after"}], 3, 1)
    assert before.id != after.id
    assert before.id == mirrored.id


@pytest.mark.parametrize("rule,direction,order,first,second", [
    ("alpha(1):alpha(3)", "before", (3, 1), "#1", "#3"),
    ("alpha(1):alpha(3)", "after", (1, 3), "#3", "#1"),
])
def test_the_remedy_within_one_mod_names_the_components(tmp_path, rule, direction,
                                                        order, first, second):
    (finding,) = same_mod_report(tmp_path, [{"rule": rule, "direction": direction}],
                                 *order)
    wanted = f"install alpha: {first} c{first[1:]} before alpha: {second} c{second[1:]}"
    assert finding.remedy == wanted
    assert [o.description for o in finding.options] == [wanted]


def test_each_broken_order_within_one_mod_is_reported(tmp_path):
    found_ = same_mod_report(tmp_path, [
        {"rule": "alpha(1):alpha(2)", "direction": "before"},
        {"rule": "alpha(3):alpha(4)", "direction": "before"}], 2, 1, 4, 3)
    assert len(found_) == 2 and len({f.id for f in found_}) == 2


def test_a_cross_mod_order_id_is_what_4_2_0_wrote(tmp_path):
    """Saved decisions name it."""
    assert report_ids(tmp_path, {"alpha.json": record(order=[
        {"rule": "alpha(-):beta(-)", "direction": "before"}])},
        ("beta", 0), ("alpha", 0)) == ["conflict-18f8811cc255847e"]
