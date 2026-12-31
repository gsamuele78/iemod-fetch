"""
A catalogue's known issue that says what the installer would print (`pattern`)
is, before anything is installed, a possible problem: said whole, never counted
as a conflict, and never a reason offered to drop a mod. Nothing here reads an
installation's output, so it stays advice.
"""
import json
import os
from types import SimpleNamespace

import pytest

from iemod_fetch import api
from iemod_fetch.conflicts import (DESELECT, KNOWN_ISSUE, build_conflict_report,
                                   render_conflict_report)
from iemod_fetch.decisions import Decisions
from iemod_fetch.resolution import apply_decisions
from iemod_fetch.rules import Install, RuleSet

LONG = "the states of the engine are counted, " * 12 + "and that is the end of it"


def notes(tmp_path, mod, **note):
    """A krion64 record of one mod with one known issue (invented words)."""
    entry = {"severity": "error", "description": LONG, "workaround": "install less", **note}
    path = tmp_path / f"{mod}.json"
    path.write_text(json.dumps({"t": mod, "ord": 10, "ki": [entry]}), encoding="utf-8")
    return RuleSet.load([str(path)])


def found(tmp_path, mod, installed=(0,), **note):
    install = Install(components={mod.lower().replace("_", ""): set(installed)})
    report = build_conflict_report([install], notes(tmp_path, mod, **note))
    return report, report.of(KNOWN_ISSUE)[0]


@pytest.mark.parametrize("severity", ["critical", "error", "warning", "info"])
def test_a_note_with_a_pattern_is_advice_not_an_error(tmp_path, severity):
    _report, finding = found(tmp_path, "cdtweaks", severity=severity, pattern="x.*y")
    assert finding.advice and finding.severity != "error"
    assert finding.reason == LONG and finding.workaround == "install less"
    assert finding.options == []                        # the whole mod is not offered
    assert finding.as_dict()["advice"] is True


def test_a_note_without_a_pattern_is_as_before(tmp_path):
    _report, finding = found(tmp_path, "cdtweaks")
    assert not finding.advice and finding.severity == "error"
    assert [o.action for o in finding.options] == [DESELECT]


def test_advice_naming_components_offers_to_drop_those_alone(tmp_path):
    _report, finding = found(tmp_path, "cdtweaks", installed=(5, 260, 900),
                             pattern="slow", components=[260])
    assert [(o.action, o.components, o.whole_mod) for o in finding.options] == [
        (DESELECT, (260,), False)]


@pytest.mark.parametrize("mod", ["EET", "EET_end"])
def test_advice_never_offers_to_drop_eet(tmp_path, mod):
    _report, finding = found(tmp_path, mod, pattern="x", components=[0])
    assert finding.options == []


def test_the_id_is_the_one_the_same_note_had_as_an_error(tmp_path):
    _report, before = found(tmp_path, "cdtweaks")
    _report, after = found(tmp_path, "cdtweaks", pattern="x")
    assert before.id == after.id


def test_the_report_says_advice_whole_and_asks_nothing(tmp_path, capsys):
    report, finding = found(tmp_path, "cdtweaks", pattern="x")
    render_conflict_report(report, None)
    said = capsys.readouterr().out
    assert "0 outstanding of 1, 1 advice" in said
    assert "and that is the end of it" in said and "workaround: install less" in said
    assert "advice: not counted as a conflict, read it" in said
    assert "nothing to decide" not in said
    assert finding.id not in said                       # no options to choose from


class Plan:
    """What apply_decisions reads of a plan: one unit, the mod's."""
    residual: list = []

    def __init__(self, mod, log):
        key = mod.lower().replace("_", "")
        unit = SimpleNamespace(key=key, folder=mod, lines=[(f"{mod}/{mod}.tp2", 0, 0, "x")])
        self.logs = {log: [unit]}

    def reverify(self, *_args):
        pass


def saved(tmp_path, mod):
    """A decision taken when the note was an error: drop the whole mod."""
    report, before = found(tmp_path, mod)
    option, = before.options
    report, after = found(tmp_path, mod, pattern="x")
    decisions = Decisions({before.id: option.id(before.id)}, {})
    plan = Plan(mod, after.log)
    return apply_decisions(plan, report, decisions), plan


def test_a_saved_choice_to_drop_the_mod_is_still_followed(tmp_path):
    result, plan = saved(tmp_path, "cdtweaks")
    assert not any(plan.logs.values()) and result.removed
    assert not result.stale_decisions and not result.left_for_operator


def test_a_saved_choice_to_drop_eet_end_is_said_and_not_followed(tmp_path):
    result, plan = saved(tmp_path, "EET_end")
    assert any(plan.logs.values()) and not result.removed and not result.stale_decisions
    assert "no longer offered" in result.left_for_operator[0].why


def test_advice_its_source_grades_critical_says_so_and_comes_first(tmp_path, capsys):
    path = tmp_path / "cdtweaks.json"
    path.write_text(json.dumps({"t": "cdtweaks", "ord": 10, "ki": [
        {"severity": "warning", "pattern": "x", "description": "the lighter one"},
        {"severity": "critical", "pattern": "y", "description": "the graver one"}]}),
        encoding="utf-8")
    report = build_conflict_report([Install(components={"cdtweaks": {0}})],
                                   RuleSet.load([str(path)]))
    render_conflict_report(report, None)
    said = capsys.readouterr().out
    assert "advice, graded critical: not counted as a conflict, read it" in said
    assert said.index("the graver one") < said.index("the lighter one")
    assert said.count("graded critical") == 1


@pytest.mark.parametrize("mod, not_done", [("cdtweaks", False), ("EET_end", True)])
def test_a_saved_drop_that_is_no_longer_offered_is_named(tmp_path, mod, not_done):
    rules = tmp_path / "rules"
    rules.mkdir()
    record = {"t": mod, "ord": 10, "ki": [{"severity": "error", "description": "d"}]}
    (rules / f"{mod}.json").write_text(json.dumps(record), encoding="utf-8")

    def checked():
        result = api.selection_conflicts(
            "EET", [(f"{mod}/{mod}.tp2", 0)], folder=str(tmp_path), rules=[str(rules)],
            target=str(tmp_path / "Mods"), data_dir=str(tmp_path / "no-cache"))
        finding, = [f for f in result["findings"] if f["kind"] == KNOWN_ISSUE]
        return finding
    before = checked()                          # an error, as it was: drop the mod
    api.save_decisions(str(tmp_path), {before["id"]: before["options"][0]["id"]}, {})
    record["ki"][0]["pattern"] = "x"
    (rules / f"{mod}.json").write_text(json.dumps(record), encoding="utf-8")
    decision = checked()["decision"]
    assert decision["said"] == f"drop {mod} (whole mod)"
    assert bool(decision.get("not_done")) is not_done


def test_the_ready_preset_has_one_conflict_to_decide(tmp_path):
    """Its own components, against records of the shape krion64's have."""
    here = os.path.dirname(api.__file__)
    with open(os.path.join(here, "ready", "eet-infinity-ui-linux.json"),
              encoding="utf-8") as fh:
        installs = json.load(fh)["installs"]
    chosen = list(dict.fromkeys((c["tp2"], c["component"])
                                for i in installs for c in i["components"]))
    data = tmp_path / "rules"
    data.mkdir()
    for mod, extra in (("EET_end", {}), ("cdtweaks", {}), ("stratagems", {})):
        (data / f"{mod}.json").write_text(json.dumps({"t": mod, "ord": 10, "ki": [
            {"severity": "error", "pattern": "x", "description": f"about {mod}", **extra}]}),
            encoding="utf-8")
    (data / "infinityui.json").write_text(json.dumps({
        "t": "infinity_ui", "ord": 20, "conflicts": [
            {"with": "HiddenGameplayOptions", "severity": "hard", "reason": "both"}]}),
        encoding="utf-8")
    result = api.selection_conflicts("EET", chosen, folder=str(tmp_path), rules=[str(data)],
                                     target=str(tmp_path / "Mods"),
                                     data_dir=str(tmp_path / "no-cache"))
    errors = [f for f in result["findings"] if f["severity"] == "error"]
    assert [f["kind"] for f in errors] == ["incompatible"]
    advice = [f for f in result["findings"] if f.get("advice")]
    assert sorted({f["left"]["mod"].lower().replace("_", "") for f in advice}) == [
        "cdtweaks", "eetend", "stratagems"]
    assert not any(o["whole_mod"] for f in advice for o in f["options"])
