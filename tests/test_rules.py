"""
Install-order, incompatibility and dependency checking against a WeiDU log.

Fixtures use the real rule shapes from BigWorldSetup-Next-Generation.
"""
import json
import time

import pytest

from iemod_fetch.conflicts import build_conflict_report
from iemod_fetch.errors import ConfigError
from iemod_fetch.rules import (DEPENDS, INCOMPATIBLE, ORDER, Install, RuleSet,
                               check, check_all, parse_rule, parse_spec)
from iemod_fetch.weidu import parse_weidu_files, parse_weidu_log


def log(*lines):
    return parse_weidu_log("".join(lines))


def line(folder, comp, tp2=None):
    return f"~{folder}\\{tp2 or folder}.tp2~ #0 #{comp} // c{comp}\n"


def rules(kind, *entries):
    return RuleSet.from_mapping({"rules": list(entries)}, kind, "test")


# ------------------------------------------------------------------ parsing
@pytest.mark.parametrize("text,mod,components", [
    ("stratagems(-)", "stratagems", None),
    ("5E_spellcasting(100)", "5espellcasting", {100}),
    ("A7-ConvenientEENPCs(1,101)", "a7convenienteenpcs", {1, 101}),
    ("cdtweaks(  1 , 2 )", "cdtweaks", {1, 2}),
])
def test_spec_parsing(text, mod, components):
    spec = parse_spec(text)
    assert spec.mod == mod
    assert spec.components == (frozenset(components) if components else None)


def test_an_unparseable_component_list_widens_rather_than_drops():
    """`(3183.4.1)` appears once in the real data; never silently skip a rule.
    It is a choice inside component 3183: #4 and #1 are other components."""
    assert parse_spec("mod(3183.4.1)").components == frozenset({3183})
    assert parse_spec("mod(nonsense)").components is None      # widened to "any"


def test_a_rule_without_a_colon_is_skipped_with_a_warning():
    ruleset = rules(ORDER, {"rule": "nonsense", "severity": "warning"})
    assert len(ruleset) == 0 and ruleset.warnings


def test_the_english_translation_becomes_the_message():
    ruleset = rules(ORDER, {"rule": "a(-):b(-)", "direction": "before",
                            "translations": {"en_US": "because reasons",
                                             "fr_FR": "raisons"}})
    assert ruleset.rules[0].message == "because reasons"


# -------------------------------------------------------------------- order
def test_an_order_violation_is_reported():
    install = Install.from_log(log(line("cdtweaks", 1), line("stratagems", 0)))
    found = check(install, rules(ORDER, {"rule": "stratagems(-):cdtweaks(-)",
                                         "direction": "before",
                                         "severity": "warning"}))
    assert len(found) == 1
    assert found[0].kind == ORDER
    assert "stratagems should be installed before cdtweaks" in found[0].summary


def test_the_right_order_reports_nothing():
    install = Install.from_log(log(line("stratagems", 0), line("cdtweaks", 1)))
    assert check(install, rules(ORDER, {"rule": "stratagems(-):cdtweaks(-)",
                                        "direction": "before"})) == []


def test_after_is_the_mirror_of_before():
    install = Install.from_log(log(line("a", 0), line("b", 0)))
    found = check(install, rules(ORDER, {"rule": "a(-):b(-)", "direction": "after"}))
    assert found and "b should be installed before a" in found[0].summary


def test_a_rule_about_a_mod_you_do_not_have_is_silent():
    install = Install.from_log(log(line("a", 0)))
    assert check(install, rules(ORDER, {"rule": "a(-):notinstalled(-)",
                                        "direction": "before"})) == []


# ----------------------------------------------------------- incompatibility
def test_two_incompatible_mods_are_reported():
    install = Install.from_log(log(line("ascension", 40), line("ub", 19)))
    found = check(install, rules(INCOMPATIBLE, {"rule": "ascension(40):ub(19)",
                                                "severity": "error"}))
    assert found and found[0].blocking
    assert "ascension and ub are incompatible" in found[0].summary


def test_components_that_do_not_overlap_are_not_a_conflict():
    install = Install.from_log(log(line("ascension", 10), line("ub", 19)))
    assert check(install, rules(INCOMPATIBLE,
                                {"rule": "ascension(40):ub(19)"})) == []


def test_an_internal_conflict_reads_as_one():
    install = Install.from_log(log(line("cdtweaks", 1251), line("cdtweaks", 1257)))
    found = check(install, rules(INCOMPATIBLE,
                                 {"rule": "cdtweaks(1251):cdtweaks(1257)",
                                  "severity": "error"}))
    assert "conflict with each other" in found[0].summary


# ------------------------------------------------------------- dependencies
def test_a_missing_prerequisite_is_reported():
    install = Install.from_log(log(line("TDDz", 0)))
    found = check(install, rules(DEPENDS, {"rule": "TDDz(-):TDD(0)",
                                           "severity": "error",
                                           "description": "TDD is required"}))
    assert found and found[0].kind == DEPENDS and found[0].blocking
    assert "needs TDD(0)" in found[0].summary


def test_a_satisfied_prerequisite_is_silent():
    install = Install.from_log(log(line("TDD", 0), line("TDDz", 0)))
    assert check(install, rules(DEPENDS, {"rule": "TDDz(-):TDD(0)"})) == []


def test_any_one_alternative_satisfies_a_dependency():
    install = Install.from_log(log(line("a", 0), line("c", 5)))
    assert check(install, rules(DEPENDS, {"rule": "a(-):b(1)|c(5)"})) == []


# ------------------------------------------------- one log is one game install
def test_two_logs_are_never_ordered_against_each_other():
    """
    Regression: merging an EET log and a BGEE log compared positions across two
    separate installs and invented order violations that cannot exist.
    """
    eet = Install.from_log(log(line("eefixpack", 0)), label="WeiDU.log")
    bgee = Install.from_log(log(line("DlcMerger", 3)), label="WeiDUBGEE.log")
    ruleset = rules(ORDER, {"rule": "DlcMerger(-):eefixpack(-)",
                            "direction": "before"})
    assert check_all([eet, bgee], ruleset) == []


def test_findings_are_labelled_when_several_logs_are_checked():
    a = Install.from_log(log(line("x", 1), line("y", 0)), label="A.log")
    b = Install.from_log(log(line("p", 0)), label="B.log")
    found = check_all([a, b], rules(ORDER, {"rule": "y(-):x(-)",
                                            "direction": "before"}))
    assert found and found[0].summary.startswith("[A.log]")


# ------------------------------------------------------- the mod's own ini
def test_a_mods_own_before_list_becomes_a_rule():
    ruleset = RuleSet()
    ruleset.add_metadata_order("stratagems", before=["cdtweaks"], after=[])
    install = Install.from_log(log(line("cdtweaks", 1), line("stratagems", 0)))
    found = check(install, ruleset)
    assert found and "own metadata" in found[0].detail


# ------------------------------------------------------------------- loading
def test_loading_a_directory_of_rule_files(tmp_path):
    (tmp_path / "order.json").write_text(json.dumps(
        {"rules": [{"rule": "a(-):b(-)", "direction": "before"}]}))
    (tmp_path / "incompatibilities.json").write_text(json.dumps(
        {"rules": [{"rule": "c(-):d(-)", "severity": "error"}]}))
    ruleset = RuleSet.load([str(tmp_path)])
    assert len(ruleset) == 2
    assert {r.kind for r in ruleset.rules} == {ORDER, INCOMPATIBLE}


def test_the_kind_is_taken_from_the_filename(tmp_path):
    path = tmp_path / "dependencies.json"
    path.write_text(json.dumps({"rules": [{"rule": "a(-):b(-)"}]}))
    assert RuleSet.load_file(str(path)).rules[0].kind == DEPENDS


def test_invalid_json_is_a_configuration_error(tmp_path):
    path = tmp_path / "order.json"
    path.write_text("{oops")
    with pytest.raises(ConfigError, match="not valid JSON"):
        RuleSet.load_file(str(path))


def test_a_missing_rules_file_is_a_configuration_error(tmp_path):
    with pytest.raises(ConfigError, match="cannot read"):
        RuleSet.load_file(str(tmp_path / "nope.json"))


def test_findings_are_deduplicated_and_errors_come_first():
    install = Install.from_log(log(line("a", 0), line("b", 0)))
    ruleset = rules(ORDER, {"rule": "b(-):a(-)", "direction": "before",
                            "severity": "warning"})
    ruleset.rules.extend(rules(INCOMPATIBLE, {"rule": "a(-):b(-)",
                                              "severity": "error"}).rules)
    found = check(install, ruleset)
    assert [f.severity for f in found] == ["error", "warning"]


# =========================== rule staleness ===========================
from iemod_fetch.rules import Context, load_suppressions        # noqa: E402


class FakeDB:
    def __init__(self, versions):
        self.versions = {k.lower(): v for k, v in versions.items()}

    def get(self, key):
        value = self.versions.get(key.lower())
        return type("R", (), {"version": value}) if value else None


def install_ab():
    return Install.from_log(log(line("infinity_ui", 0), line("hgo", 17)))


def incompat_rule():
    return rules(INCOMPATIBLE, {"rule": "infinity_ui(-):hgo(-)", "severity": "error"})


def test_a_rule_older_than_the_installed_mod_is_flagged_and_not_counted():
    """
    A rule carries no version qualifier. The only way to notice it predates a
    fix is to compare the installed version against the one the rules were
    built from.
    """
    context = Context(installed_versions={"hgo": "v5.2"},
                      baseline=FakeDB({"hgo": "5.0"}))
    found = check(install_ab(), incompat_rule(), context)
    assert len(found) == 1
    assert found[0].stale_risk
    assert "v5.2 installed, the rules' source knows 5.0" in found[0].stale_risk
    assert found[0].blocking is False           # reported, but does not gate


def test_the_same_version_is_not_stale():
    context = Context(installed_versions={"hgo": "v5.0"},
                      baseline=FakeDB({"hgo": "5.0"}))
    assert check(install_ab(), incompat_rule(), context)[0].stale_risk == ""


def test_an_older_installed_version_is_not_stale():
    context = Context(installed_versions={"hgo": "v4.9"},
                      baseline=FakeDB({"hgo": "5.0"}))
    found = check(install_ab(), incompat_rule(), context)
    assert found[0].stale_risk == "" and found[0].blocking


def test_unrankable_versions_do_not_claim_staleness():
    context = Context(installed_versions={"hgo": "vEAOB.9"},
                      baseline=FakeDB({"hgo": "Alpha 3"}))
    assert check(install_ab(), incompat_rule(), context)[0].stale_risk == ""


@pytest.mark.parametrize("recorded", [
    "35.21 (master@a083ec2)", "35.21 (devel@264611a)", "35.21 (releases@ac14fbf)",
    "master@bee2427", "main@17087c0"])
def test_the_branch_a_record_was_read_in_does_not_make_it_older(recorded):
    """
    BWS-NG writes the branch and commit after the version, or alone. `master`
    was ranked as a pre-release: the very release named was "newer" than its
    record, and an error of the rules did not count.
    """
    context = Context(installed_versions={"hgo": "v35.21"},
                      baseline=FakeDB({"hgo": recorded}))
    found = check(install_ab(), incompat_rule(), context)
    assert found[0].stale_risk == "" and found[0].blocking


def test_a_newer_copy_than_such_a_record_is_still_flagged():
    context = Context(installed_versions={"hgo": "v36"},
                      baseline=FakeDB({"hgo": "35.21 (master@a083ec2)"}))
    found = check(install_ab(), incompat_rule(), context)
    assert "the rules' source knows 35.21." in found[0].stale_risk


def test_without_a_baseline_nothing_is_claimed():
    context = Context(installed_versions={"hgo": "v5.2"})
    assert check(install_ab(), incompat_rule(), context)[0].stale_risk == ""


# ------------------------------------------------------------- suppressions
def test_a_verified_suppression_withholds_the_finding():
    context = Context(suppressions=[{
        "mods": ["infinity_ui", "hgo"], "kind": INCOMPATIBLE,
        "reason": "fixed upstream", "verified_on": "2026-09-09"}])
    found = check(install_ab(), incompat_rule(), context)
    assert found[0].suppressed.startswith("fixed upstream")
    assert found[0].blocking is False


def test_a_suppression_for_other_mods_does_not_apply():
    context = Context(suppressions=[{"mods": ["a", "b"], "reason": "x"}])
    assert check(install_ab(), incompat_rule(), context)[0].suppressed == ""


def test_a_version_gated_suppression_waits_for_that_version():
    entry = {"mods": ["infinity_ui", "hgo"], "reason": "fixed in 6.0",
             "verified_version": {"hgo": "6.0"}}
    old = Context(installed_versions={"hgo": "v5.2"}, suppressions=[entry])
    assert check(install_ab(), incompat_rule(), old)[0].suppressed == ""

    new = Context(installed_versions={"hgo": "v6.1"}, suppressions=[entry])
    assert check(install_ab(), incompat_rule(), new)[0].suppressed


def test_loading_suppressions(tmp_path):
    path = tmp_path / "suppress.json"
    path.write_text(json.dumps({"suppressions": [{"mods": ["a"], "reason": "r"}]}))
    assert load_suppressions(str(path))[0]["reason"] == "r"


def test_a_malformed_suppression_file_is_a_configuration_error(tmp_path):
    path = tmp_path / "s.json"
    path.write_text("{nope")
    with pytest.raises(ConfigError):
        load_suppressions(str(path))


# ------------------------------------------- the mod's own ini wins on ordering
def test_a_mod_shipping_its_own_ini_overrides_community_ordering():
    """
    The ini travels with the version you downloaded, so it cannot be stale about
    itself. This is the only channel that updates when a developer fixes things.
    """
    install = Install.from_log(log(line("cdtweaks", 1), line("stratagems", 0)))
    ruleset = rules(ORDER, {"rule": "stratagems(-):cdtweaks(-)",
                            "direction": "before", "severity": "warning"})
    assert check(install, ruleset) != []          # community rule fires

    context = Context(mods_with_own_ini={"stratagems"})
    assert check(install, ruleset, context) == []  # the mod's own ini governs


def test_ini_precedence_does_not_touch_incompatibility_rules():
    """Mod inis only express ordering, so they cannot retire a conflict rule."""
    context = Context(mods_with_own_ini={"infinity_ui"})
    assert check(install_ab(), incompat_rule(), context) != []


# ======================= the krion64 per-mod rule format =======================
def krion(**overrides):
    record = {"t": "stratagems", "n": "Sword Coast Stratagems", "v": "35.21",
              "ord": 10, "conflicts": [], "dependencies": []}
    record.update(overrides)
    return record


def krion_ruleset(tmp_path, record, name="stratagems.json"):
    (tmp_path / name).write_text(json.dumps(record))
    return RuleSet.load([str(tmp_path)])


def test_the_krion_format_is_detected_and_loaded(tmp_path):
    ruleset = krion_ruleset(tmp_path, krion(conflicts=[
        {"with": "d5_refinements", "severity": "hard", "reason": "clash",
         "myComps": "#1500 #1510 spells", "theirComps": "#10 revised HLAs"}]))
    assert len(ruleset) == 1
    rule = ruleset.rules[0]
    assert rule.kind == INCOMPATIBLE and rule.severity == "error"
    assert rule.left.components == frozenset({1500, 1510})
    assert rule.right[0].components == frozenset({10})


def test_component_numbers_are_read_out_of_the_free_text(tmp_path):
    ruleset = krion_ruleset(tmp_path, krion(conflicts=[
        {"with": "bg1re", "severity": "soft", "reason": "overlap",
         "myComps": "#2 Ramazith, #48 Ender Sai, #51 Mini-Quest",
         "theirComps": "#2 Ramazith"}]))
    assert ruleset.rules[0].left.components == frozenset({2, 48, 51})


def test_a_conflict_with_no_component_text_applies_to_any_component(tmp_path):
    ruleset = krion_ruleset(tmp_path, krion(conflicts=[
        {"with": "cdtweaks", "severity": "hard", "reason": "whole mod"}]))
    assert ruleset.rules[0].left.components is None


@pytest.mark.parametrize("severity,expected", [
    ("hard", "error"), ("partial", "warning"), ("soft", "warning"), (None, "warning"),
])
def test_krion_conflict_severity_mapping(tmp_path, severity, expected):
    ruleset = krion_ruleset(tmp_path, krion(conflicts=[
        {"with": "x", "severity": severity, "reason": "r"}]))
    assert ruleset.rules[0].severity == expected


def test_the_evidence_level_is_carried_into_the_message(tmp_path):
    ruleset = krion_ruleset(tmp_path, krion(conflicts=[
        {"with": "x", "severity": "hard", "reason": "they clash",
         "evidenceLevel": "mechanism-verified"}]))
    assert "mechanism-verified" in ruleset.rules[0].message


def test_an_order_sensitive_pair_with_no_direction_is_counted_not_invented(tmp_path):
    """
    375 real entries say "these two are order-sensitive" without saying which
    way round. Inventing a direction would manufacture violations.
    """
    ruleset = krion_ruleset(tmp_path, krion(conflicts=[
        {"with": "x", "severity": "soft", "reason": "r", "orderOnly": True}]))
    assert len(ruleset) == 0 and ruleset.undirected == 1


def test_an_order_sensitive_pair_with_a_direction_becomes_an_order_rule(tmp_path):
    ruleset = krion_ruleset(tmp_path, krion(conflicts=[
        {"with": "x", "severity": "soft", "reason": "r",
         "orderOnly": True, "before": True}]))
    assert ruleset.rules[0].kind == ORDER and ruleset.rules[0].direction == "before"


# ------------------------------------------------- hard vs optional dependencies
def test_a_hard_dependency_is_a_requirement(tmp_path):
    ruleset = krion_ruleset(tmp_path, krion(dependencies=[
        {"requires": "ascension", "type": "hard", "reason": "needed"}]))
    install = Install.from_log(log(line("stratagems", 0)))
    found = check(install, ruleset)
    assert found and found[0].blocking and "needs" in found[0].summary


def test_optional_integrations_are_not_reported_by_default(tmp_path):
    """
    "Alternate portraits for X" is an enhancement. Eleven of those buried the
    one real missing prerequisite in the first run against real data.
    """
    ruleset = krion_ruleset(tmp_path, krion(dependencies=[
        {"requires": "BG1NPC", "type": "soft", "reason": "Alternate Portraits"}]))
    install = Install.from_log(log(line("stratagems", 0)))
    assert check(install, ruleset) == []


def test_optional_integrations_can_be_asked_for(tmp_path):
    ruleset = krion_ruleset(tmp_path, krion(dependencies=[
        {"requires": "BG1NPC", "type": "soft", "reason": "Alternate Portraits"}]))
    install = Install.from_log(log(line("stratagems", 0)))
    found = check(install, ruleset, Context(include_optional=True))
    assert found and "can also integrate with" in found[0].summary
    assert not found[0].blocking or found[0].severity == "warning"


def test_both_rule_formats_can_be_loaded_together(tmp_path):
    bws = tmp_path / "bws"
    bws.mkdir()
    (bws / "order.json").write_text(json.dumps(
        {"rules": [{"rule": "a(-):b(-)", "direction": "before"}]}))
    krion_dir = tmp_path / "krion"
    krion_dir.mkdir()
    (krion_dir / "stratagems.json").write_text(json.dumps(krion(conflicts=[
        {"with": "x", "severity": "hard", "reason": "r"}])))
    ruleset = RuleSet.load([str(bws), str(krion_dir)])
    assert len(ruleset) == 2


def test_catalog_and_index_files_are_not_read_as_mods(tmp_path):
    (tmp_path / "_catalog.json").write_text(json.dumps({"3": "DlcMerger.json"}))
    (tmp_path / "stratagems.json").write_text(json.dumps(krion()))
    assert len(RuleSet.load([str(tmp_path)])) == 0      # neither yields a rule


@pytest.mark.parametrize("text, right", [
    ("x(1):y(0|1)", [("y", {0, 1})]),
    ("x(1):y(0|1)|z(2|3)", [("y", {0, 1}), ("z", {2, 3})]),
    ("x(1):y|z(2)", [("y", None), ("z", {2})]),
])
def test_a_bar_within_parentheses_is_not_another_mod(text, right):
    """`x(1):y(0|1)` in a rule file was cut into "y(0" and "1)": the rule named
    no mod there is, and was lost without a word."""
    rule = parse_rule({"rule": text}, INCOMPATIBLE, "mine.json")
    assert [(spec.mod, spec.components and set(spec.components))
            for spec in rule.right] == right


def test_spaces_and_a_bar_both_outside_and_within_parentheses():
    rule = parse_rule({"rule": " x (1|2) : y ( 0 | 1 ) | z | w(3) "}, INCOMPATIBLE, "mine.json")
    assert rule.left.components == {1, 2}
    assert [(s.mod, s.components and set(s.components)) for s in rule.right] == [
        ("y", {0, 1}), ("z", None), ("w", {3})]


@pytest.mark.parametrize("text", [
    "x(1):y(0|1",             # not closed
    "x(1):y0|1)",             # not opened
    "x(1):y((0|1))",          # nested: which numbers it means is not said
    "x(1):y((0|1)|2)",
    "x(1):y(1|(2))",
    "x(1:y(2)",
    "x(1)|w(2):y",            # several mods are written each with its numbers
    "x:y(1):z(2)",            # and so are several sides
    "x(1)&y(2)|z(3):w(1)",    # "all of" and "any of" in one side
    "x(" + "1" * 5000 + "):y(1)",     # no component has such a number
    "x:y(1)z",
])
def test_a_badly_written_rule_is_said_with_its_file_and_place(tmp_path, text):
    """It named a mod there is not, and never matched, without a word."""
    path = tmp_path / "mine.json"
    path.write_text(json.dumps([{"rule": "a:b"}, {"rule": text}]), encoding="utf-8")
    ruleset = RuleSet.load_file(str(path), INCOMPATIBLE)
    assert len(ruleset.rules) == 1
    [warning] = ruleset.warnings
    assert warning.startswith("mine.json: skipped unparseable rule 2: ")
    assert text[:60] in warning


def read(tmp_path, entries, name="incompatibilities.json"):
    path = tmp_path / name
    path.write_text(json.dumps(entries), encoding="utf-8")
    return RuleSet.load_file(str(path))


def pairs(ruleset):
    return [(r.left.mod, r.left.components and set(r.left.components),
             r.right[0].mod, r.right[0].components and set(r.right[0].components))
            for r in ruleset.rules]


def test_bws_ng_rule_files_several_sides_are_every_pair(tmp_path):
    """85 rules of BWS-NG e96985e were read as mods there are not: several
    sides, `|` on the left, `&`."""
    ruleset = read(tmp_path, [{"rule": "a(1):b(2):c(-)", "severity": "error",
                               "translations": {"en_US": "one of the three"}}])
    assert pairs(ruleset) == [("a", {1}, "b", {2}), ("a", {1}, "c", None),
                              ("b", {2}, "c", None)]
    assert {(r.severity, r.message, r.origin, r.id_origin) for r in ruleset.rules} == {
        ("error", "one of the three", "incompatibilities.json", "BWS-NG mod records")}
    assert ruleset.warnings == []


def test_bws_ng_rule_files_a_bar_on_either_side_and_a_choice_within_a_component(tmp_path):
    ruleset = read(tmp_path, [{"rule": "a(-)|b(-):c(3183.4.1,7)"}])
    assert pairs(ruleset) == [("a", None, "c", {3183, 7}), ("b", None, "c", {3183, 7})]
    assert {r.severity for r in ruleset.rules} == {"warning"}   # as any rule file's


def test_bws_ng_rule_files_all_of_them_and_quoted_names(tmp_path):
    ruleset = read(tmp_path, [{"rule": 'a(1)&b(2):"x & y"(0)'}], "dependencies.json")
    assert [(r.kind, r.left.mod, [s.mod for s in r.right] + [s.mod for s in r.also])
            for r in ruleset.rules] == [(DEPENDS, "a", ["xy", "b"])]
    assert ruleset.warnings == []


@pytest.mark.parametrize("text", [
    "x" + " " * 100_000 + "y(",
    "x(1):y" + " " * 100_000,
    "x(1):" + "|(" * 100_000,
    "x(1):" + "|" * 100_000,
    " " * 100_000 + "(:y",
    "x(1):" + "|(" * 400_000,      # one pass: four times the text, four times the time
])
def test_a_hostile_rule_is_read_at_once(tmp_path, text):
    """Rule data comes from the network: overlapping `\\s*` took hours."""
    started = time.monotonic()
    read(tmp_path, [{"rule": text}])
    assert time.monotonic() - started < 2


def bws_data(tmp_path, files, records):
    """A BWS-NG data folder: the rule file beside the mods' records."""
    (tmp_path / "rules").mkdir(parents=True)
    (tmp_path / "mods").mkdir()
    (tmp_path / "rules" / "incompatibilities.json").write_text(json.dumps(files))
    for name, entry in records.items():
        (tmp_path / "mods" / f"{name}.json").write_text(json.dumps(
            {"tp2": name, "rules": {"incompatibilities": [entry]}}))
    return RuleSet.load([str(tmp_path / "rules")])


def found(tmp_path, ruleset):
    log = tmp_path / "WeiDU.log"
    log.write_text("~alpha/alpha.tp2~ #0 #1 // a\n~leui/leui.tp2~ #0 #0 // l\n",
                   encoding="utf-8")
    install = Install.from_log(parse_weidu_files([(str(log), None)]), label="WeiDU.log")
    return build_conflict_report([install], ruleset).findings


RECORD = {"rule": "leui(0):alpha(1)", "severity": "error",
          "translations": {"en_US": "the record's words"}}
SEVERAL = {"rule": "alpha(1)|other(0):leui(0)", "severity": "error",
           "translations": {"en_US": "the file's words"}}


def test_a_file_rule_of_several_mods_keeps_the_id_and_words_the_record_had(tmp_path):
    """273 findings changed id: a saved "accept" was called stale, and
    --resolve-conflicts took the component out."""
    left = {"rule": "leui(0)|x(0):alpha(1)", "severity": "error"}
    [was] = found(tmp_path, bws_data(tmp_path / "a", [], {"leui": RECORD}))
    for n, entry in enumerate((SEVERAL, left)):
        [now] = found(tmp_path, bws_data(tmp_path / f"b{n}", [entry], {"leui": RECORD}))
        assert (now.id, now.left.key, now.reason) == (was.id, was.left.key, "the record's words")


def test_the_repeated_statement_gives_the_one_kept_what_the_tp2_says(tmp_path):
    other = {"rule": "alpha(1)|third(0):leui(0)", "severity": "error"}
    ruleset = bws_data(tmp_path, [SEVERAL, other], {"leui": RECORD | {"origin": "tp2"}})
    same = [r for r in ruleset.rules if {r.left.mod, r.right[0].mod} == {"alpha", "leui"}]
    assert [r.tp2_says for r in same] == [True, False]


def test_a_rule_of_several_mods_keeps_its_evidence_and_english_words(tmp_path):
    entry = {"rule": "a(1):b(2):c(3)", "evidenceLevel": "speculative",
             "description": "en francais", "translations": {"en_US": "in English"}}
    rules = read(tmp_path, [entry]).rules
    assert {(r.evidence, r.message) for r in rules} == {("speculative", "in English")}


@pytest.mark.parametrize("text", [
    "x(1):y(1),z(2)", "x(1) y(2):z(3)", "x(1);y(2):z(3)", '"x(1):y(2)'])
def test_two_mods_run_together_are_not_read_as_a_name(tmp_path, text):
    """Read as one mod there is not, they were lost without a word."""
    ruleset = read(tmp_path, [{"rule": text}])
    assert ruleset.rules == [] and len(ruleset.warnings) == 1


def test_a_file_rule_repeated_by_two_records_takes_the_first_ones_words(tmp_path):
    """The first record's words are what was shown for the pair; a second one
    repeating it does not replace them."""
    ruleset = bws_data(tmp_path, [{"rule": "alpha(1)|other(0):leui(0)"}], {
        "alpha": {"rule": "alpha(1):leui(0)", "translations": {"en_US": "the first"}},
        "leui": {"rule": "leui(0):alpha(1)", "translations": {"en_US": "the second"}}})
    [kept] = [r for r in ruleset.rules if {r.left.mod, r.right[0].mod} == {"alpha", "leui"}]
    assert kept.message == "the first"


@pytest.mark.parametrize("have, missing", [("10", True), ("200", True), ("10 200", False)])
def test_mode_all_of_a_plain_rule_needs_every_component(tmp_path, have, missing):
    """garrick-tt(0):bg1npc(10,200), "mode": "all": one of the two was enough."""
    ruleset = read(tmp_path, [{"rule": "tt(0):npc(10,200)", "mode": "all", "severity": "error"}],
                   "dependencies.json")
    log = tmp_path / "WeiDU.log"
    lines = [f"~npc/npc.tp2~ #0 #{n} // x" for n in have.split()] + ["~tt/tt.tp2~ #0 #0 // t"]
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    install = Install.from_log(parse_weidu_files([(str(log), None)]), label="WeiDU.log")
    assert bool(check(install, ruleset)) is missing


@pytest.mark.parametrize("entry, every", [
    ({"rule": "a(0):b(1,2)", "mode": "all"}, [True]),
    ({"rule": "a(0):b(1,2)"}, [False]),
    ({"rule": "a(0):b|c(2)", "mode": "all"}, [False, False]),       # any of the mods
    ({"rule": "a(0):b", "mode": "all"}, [False])])                  # no components
def test_mode_all_is_of_the_components_of_one_mod(entry, every):
    assert [s.every for s in parse_rule(entry, DEPENDS, "mine.json").right] == every


def test_mode_all_says_nothing_of_an_incompatibility():
    rule = parse_rule({"rule": "a(0):b(1,2)", "mode": "all"}, INCOMPATIBLE, "mine.json")
    assert [s.every for s in rule.right] == [False]
