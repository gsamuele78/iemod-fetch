"""
BigWorldSetup-Next-Generation 1.0.0-beta keeps most rules in each mod's own
record, `data/mods/<id>.json` under `rules`, not in `data/rules/*.json`
(ADR-0016, amendment).

The notation is BWS-NG's (GPL-3.0, Selphira/BigWorldSetup-Next-Generation, read
at commit 473044d). The records below are invented: no upstream data is copied.
"""
import json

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
