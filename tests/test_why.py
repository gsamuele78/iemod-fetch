"""
install-plan/why.txt (ADR-0086): why the plan is as it is, for a person - what
was moved, left out or flagged, by which rule and from which source, what was
not used, and what the player had chosen.
"""
import json
import os
import re

import pytest

from iemod_fetch import api
from iemod_fetch.rules import RuleSet

HERE = os.path.dirname(__file__)
KRION, MOCK = os.path.join(HERE, "data", "krion"), os.path.join(HERE, "data", "eetmock")


def written(folder, chosen, game="EET", **extra):
    extra.setdefault("target", str(folder / "Mods"))
    extra.setdefault("rules", ())
    plan = api.write_install_plan(game, chosen, folder=str(folder), order_catalogue=KRION,
                                  data_dir=str(folder / "no-cache"), **extra)
    with open(os.path.join(plan["plan_dir"], "why.txt"), encoding="utf-8") as fh:
        return fh.read()


def section(text, title):
    """The lines under a title, up to the next one."""
    match = re.search(rf"^{title}[^\n]*\n(.*?)(?=^[A-Z][A-Z ,']{{6,}}|\Z)", text,
                      re.MULTILINE | re.DOTALL)
    assert match, (title, text)
    return match[0]


@pytest.fixture
def mods(tmp_path):
    for name, text in (("needy", "BEGIN ~x~\nREQUIRE_COMPONENT ~other.tp2~ 0 @1\n"),
                       ("other", "BEGIN ~x~\n"),
                       ("wrong", "BEGIN ~x~\nREQUIRE_PREDICATE GAME_IS ~pstee~ @1\n"),
                       ("asks", "BEGIN ~x~\nREQUIRE_PREDICATE DIRECTORY_EXISTS ~Android~ @1\n")):
        (tmp_path / "Mods" / name).mkdir(parents=True)
        (tmp_path / "Mods" / name / f"{name}.tp2").write_text(text)
    return tmp_path


CHOSEN = [("needy/needy.tp2", 0), ("other/other.tp2", 0), ("wrong/wrong.tp2", 0),
          ("asks/asks.tp2", 0), ("gone/gone.tp2", 0)]


def test_what_was_moved_says_the_rule_and_its_source(mods):
    text = written(mods, CHOSEN)
    moved = section(text, "MOVED")
    assert "needy" in moved or "other" in moved
    assert "needy" in moved and "other" in moved
    assert "the mod's own tp2" in moved and "requires other #0 to be installed first" in moved


def test_what_weidu_will_do_is_there_too(mods):
    text = written(mods, CHOSEN)
    assert "wrong #0: needs game PSTEE, but the game is" in section(text, "WEIDU WILL LEAVE OUT")
    assert "asks #0: it asks for the folder Android" in section(text, "WEIDU DECIDES WHEN IT GETS")
    assert "gone" in section(text, "NOT CHECKED")
    text = written(mods, [*CHOSEN, ("needy/needy.tp2", 9)])
    assert "needy #9: the mod's files here have no" in section(text, "THE INSTALL WILL STOP AT")


def test_each_source_is_named(tmp_path):
    """krion64, BWS-NG, Infinity Mod Forge, a rule file, a mod's ini and tp2."""
    krion = tmp_path / "k" / "one.json"
    krion.parent.mkdir()
    krion.write_text(json.dumps({"t": "one", "conflicts": [
        {"with": "two", "orderOnly": True, "before": True, "severity": "soft", "reason": "r"}]}))
    listed = tmp_path / "order.json"
    listed.write_text(json.dumps([{"rule": "a : b", "direction": "before"}]))
    bws = tmp_path / "bws"
    (bws / "rules").mkdir(parents=True)
    (bws / "mods").mkdir()
    (bws / "rules" / "incompatibilities.json").write_text(json.dumps([{"rule": "c : d"}]))
    (bws / "mods" / "e.json").write_text(json.dumps(
        {"tp2": "e.tp2", "rules": {"incompatibilities": [{"rule": "e(-):f(-)"}]}}))
    rules = RuleSet.load([str(krion), str(listed), str(bws / "rules")])
    assert {(r.left.mod, r.dataset) for r in rules.rules} == {
        ("one", "krion64"), ("a", "a rule file"), ("c", "BWS-NG"), ("e", "BWS-NG")}
    from iemod_fetch.why import source_of
    said = {r.left.mod: source_of(r) for r in rules.rules}
    assert said["one"] == "krion64, one.json" and said["c"] == "BWS-NG, incompatibilities.json"


def test_rules_that_were_not_used_are_counted_with_the_reason(tmp_path):
    rules = tmp_path / "rules"
    rules.mkdir()
    (rules / "order.json").write_text(json.dumps([
        {"rule": "other : needy", "direction": "before"}, {"rule": "broken"}]))
    text = written(tmp_path, CHOSEN[:2], rules=[str(rules)])
    unused = section(text, "RULES NOT USED")
    assert "skipped unparseable rule" in unused


def test_the_players_own_choices_are_there(mods):
    result = api.selection_conflicts("EET", CHOSEN, folder=str(mods), target=str(mods / "Mods"),
                                     order_catalogue=KRION, data_dir=str(mods / "no-cache"))
    assert result["planned"]
    api.save_install_order(str(mods), [[{"tp2": t, "components": [[t, n, ""]], "name": t,
                                         "key": t.split("/")[0], "node": t.split("/")[0]}
                                        for t, n in CHOSEN]])
    api.save_decisions(str(mods), {}, {"conflict-0000000000000001": "I know"})
    text = written(mods, CHOSEN)
    chosen = section(text, "WHAT YOU CHOSE")
    assert "your own order (install-order.txt) is used" in chosen
    assert "conflict-0000000000000001" in chosen and "I know" in chosen


def test_the_mods_a_language_hides_are_named_with_the_languages(mods):
    api.save_project(str(mods), "EET", language_preference=["it", "en"])
    text = written(mods, CHOSEN, hidden=["Mod Russe", "Mod\x1b[31m Polonais"])
    said = section(text, "HIDDEN FOR THEIR LANGUAGE")
    assert "2 mod(s) offer none of it_IT, en_US:" in said and "Mod Russe" in said
    assert "\x1b" not in text and all(line.isprintable() for line in text.splitlines())


def test_the_command_line_writes_it_too_and_the_zip_holds_it(mods):
    import io

    from iemod_fetch import cli
    log = mods / "in.log"
    log.write_text("".join(f"~{t.replace('/', chr(92))}~ #0 #{n} // x\n" for t, n in CHOSEN))
    code = cli.main(["--check-only", "-m", os.path.join(HERE, "data", "mod_downloads.json"),
                     "-w", f"{log}:EET", "--target", str(mods / "Mods"), "--order-catalogue",
                     KRION, "--plan-order", str(mods / "plan"), "--resolve-conflicts"],
                    stream=io.StringIO())
    assert code in (0, 1)
    text = (mods / "plan" / "why.txt").read_text(encoding="utf-8")
    assert "wrong #0" in section(text, "LEFT OUT OF THE PLAN")
    from iemod_fetch import diagnostics
    assert {"why.txt", "RESOLUTION.json", "timeline.log", "timeline.previous.log"} <= set(
        diagnostics.PLAN_FILES)


def test_a_file_that_cannot_be_written_does_not_stop_the_plan(mods, monkeypatch):
    (mods / "install-plan" / "why.txt").mkdir(parents=True)
    plan = api.write_install_plan("EET", CHOSEN, folder=str(mods), order_catalogue=KRION,
                                  target=str(mods / "Mods"), data_dir=str(mods / "no-cache"))
    assert plan["logs"]


def test_a_check_that_fails_is_said_and_the_rest_is_written(mods, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("odd tp2")
    monkeypatch.setattr(api, "simulate_install", broken)
    text = written(mods, CHOSEN)
    assert "could not be checked" in section(text, "WHAT WEIDU WILL ACCEPT")
    assert "needy" in section(text, "MOVED")


def test_an_earlier_plans_reasons_do_not_stay_beside_a_new_one(mods, monkeypatch):
    written(mods, CHOSEN)
    monkeypatch.setattr(api.reasons, "render", lambda *_a, **_k: 1 / 0)
    plan = api.write_install_plan("EET", CHOSEN, folder=str(mods), order_catalogue=KRION,
                                  target=str(mods / "Mods"), data_dir=str(mods / "no-cache"))
    assert plan["logs"] and not os.path.exists(os.path.join(plan["plan_dir"], "why.txt"))


# ----------------------------------------------- each part, from what the planner knows
def made(tmp_path, steps, rules=(), context=None, resolution=None, kinds=None,
         by_kind=(), **more):
    """why.txt of a plan of `steps`, with these rules."""
    from iemod_fetch.ordering import EET_LOG, OrderIndex, plan_order
    from iemod_fetch.simulate import SimulationResult
    from iemod_fetch.why import render
    log = tmp_path / "WeiDU.log"
    log.write_text("".join(f"~{mod}\\{mod}.tp2~ #0 #{number} // x\n" for mod, number in steps))
    ruleset = RuleSet()
    ruleset.rules.extend(rules)
    plan = plan_order([(str(log), EET_LOG)], OrderIndex.load(KRION), ruleset, context,
                      kinds=kinds)
    plan.resolution = resolution
    plan.by_kind.extend(by_kind)
    more.setdefault("simulation", SimulationResult())
    return render(plan, ruleset, context, when="now", **more), plan


def order(left, right, **more):
    from iemod_fetch.rules import ORDER, ModSpec, Rule
    more = {"direction": "after", "severity": "error", "origin": "x.json", "dataset": "krion64", **more}
    return Rule(ORDER, ModSpec(left, left), tuple(ModSpec(r, r) for r in right), **more)


def test_a_circle_and_a_rule_it_breaks_are_still_against_a_rule(tmp_path):
    text, plan = made(tmp_path, [("aa", 0), ("bb", 0)],
                      [order("aa", ["bb"]), order("bb", ["aa"], origin="y.json")])
    said = section(text, "STILL AGAINST A RULE")
    assert plan.cycles and "a circle of rules, broken at its first:" in said
    assert re.search(r"error: .*(aa|bb).* - krion64, [xy].json", said), said


def test_an_either_or_rule_is_said_as_one(tmp_path):
    text, _plan = made(tmp_path, [("aa", 0), ("bb", 0)], [order("aa", ["bb", "cc"], any_of=True)])
    assert "aa after bb or cc - krion64, x.json" in section(text, "MOVED")


def test_a_mod_with_no_rule_is_placed_by_krion64s_category(tmp_path):
    text, plan = made(tmp_path, [("stratagems", 0), ("cdtweaks", 0)])
    moved = section(text, "MOVED")
    assert plan.moved and re.search(r"krion64's place: category \S", moved), moved


def test_a_suggestion_an_own_ini_and_what_may_be_stale_are_not_used_and_say_why(tmp_path):
    from iemod_fetch.rules import Context
    context = Context(mods_with_own_ini={"cc"}, suppressions=[
        {"kind": "order", "mods": ["dd", "ee"], "reason": "tried, they coexist"}])
    circle = [order("dd", ["ee"]), order("ee", ["dd"])]
    text, _plan = made(tmp_path, [(m, 0) for m in ("aa", "bb", "cc", "dd", "ee")],
                       [order("aa", ["bb"], optional=True), order("cc", ["aa"]), *circle], context)
    said = section(text, "RULES NOT USED")
    assert "1 order rule(s) that are only a suggestion" in said
    assert "1 order rule(s) of others on cc: its own ini says its order" in said
    assert "not counted: tried, they coexist" in said
    assert "dd" not in section(text, "STILL AGAINST A RULE").split("a circle")[0]


def test_what_was_resolved_and_what_was_left_is_all_there(tmp_path):
    from iemod_fetch.resolution import Move, Removal, ResolutionResult, Unresolved
    done = ResolutionResult(
        removed=[Removal("WeiDU.log", "aa", (1, 2), ("", ""), "bb #0", "they overwrite", by="decision")],
        moved=[Move("WeiDU.log", "cc", (3,), "it needs dd #0 installed first", "after dd")],
        left_for_operator=[Unresolved("WeiDU.log", "ee #4", "neither side is wrong")])
    said = section(made(tmp_path, [("aa", 0)], resolution=done)[0], "LEFT OUT OF THE PLAN")
    assert "left out: aa #1, #2 [WeiDU.log], by your decision: bb #0 - they overwrite" in said
    assert "moved: cc #3 [WeiDU.log] after dd: it needs dd #0 installed first" in said
    assert "left for you: ee #4 [WeiDU.log]: neither side is wrong" in said


def test_a_long_list_is_cut_and_says_so_and_a_warning_is_there(tmp_path):
    from iemod_fetch.simulate import Refusal, SimulationResult
    found = SimulationResult(
        refused=[Refusal("WeiDU.log", "aa", n, "why") for n in range(70)],
        advised=[Refusal("WeiDU.log", "bb", 1, "its author does not offer it")])
    text, _plan = made(tmp_path, [("aa", 0)], simulation=found)
    said = section(text, "WEIDU WILL LEAVE OUT")
    assert "aa #59" in said and "aa #60" not in said and "... and 10 more lines" in said
    assert "bb #1: its author does not offer it" in section(text, "AGAINST THEIR AUTHOR'S WORD")


def test_a_mod_placed_by_its_kind_or_by_nothing_says_so(tmp_path):
    from iemod_fetch.kinds import KindHint
    text, plan = made(tmp_path, [("cdtweaks", 0), ("one", 0), ("two", 0)], kinds={
        "two": KindHint(("gameplay",), (), ("lcc-docs",))}, by_kind=[
            ("one", "INTERFACE", "placed by kind: interface")])
    said = section(text, "PLACED WITHOUT A RULE")
    assert plan.no_place
    assert "one: placed by kind: interface" in said and "two [WeiDU.log]: no place: its kind" in said
    assert said.count("  two") == 1 and "two" in plan.unranked


def test_a_decision_and_a_row_left_where_it_is_are_choices(mods):
    result = api.selection_conflicts("EET", CHOSEN, folder=str(mods), target=str(mods / "Mods"),
                                     order_catalogue=KRION, data_dir=str(mods / "no-cache"))
    assert result["planned"]
    api.save_decisions(str(mods), {"conflict-0000000000000002": "option-0000000000000002"}, {}, {
        "WeiDU.log|needy|0": {"after": "", "rules": ["aa after bb"], "why": "it works here"}})
    chosen = section(written(mods, CHOSEN), "WHAT YOU CHOSE")
    assert "decided: conflict-0000000000000002, which this plan no longer has: option-0000000000000002" in chosen
    assert "left where it is: WeiDU.log|needy|0: it works here" in chosen
