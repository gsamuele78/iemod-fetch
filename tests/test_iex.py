"""
IEX, the other engine extender (ADR-0088): how the game starts with it, its
stand-in for EEex in WeiDU.log, its archive for one system, and never both.
"""
import io
import os

import pytest

from iemod_fetch import api, bio, casing, install_run, launch, resume, results, sortorder
from iemod_fetch.limits import engine_limits
from iemod_fetch.constraints import ModConstraints, tp2_rules
from iemod_fetch.ordering import EET_LOG, PRE_EET_LOG, OrderIndex, plan_order, tp2_key
from iemod_fetch.rules import DEPENDS, ORDER, Install, RuleSet, check
from iemod_fetch.simulate import simulate_install, steps_of
from iemod_fetch.tp2 import Tp2Component
from iemod_fetch.weidu import parse_weidu_log

HEADER = "// Log of Currently Installed WeiDU Mods\n"
IEX = "~IEX/IEX.TP2~ #0 #0 // IEX core (EEex-compatible engine extender): v0.6.13\n"
STAND_IN = "~EEEX/EEEX.TP2~ #0 #0 // IEX compatibility alias (not EEex: IEX answers mods): IEX\n"
EEEX = "~EEEX/EEEX.TP2~ #0 #0 // Quick Menu Core: v1.3.1\n~EEEX/EEEX.TP2~ #0 #1 // EEex: v1.3.1\n"
NEXT = "~HIGH_POWER/HIGH_POWER.TP2~ #0 #0 // High Power\n"


# ---------------------------------------------------------- how the game starts
@pytest.mark.parametrize("platform, program", [
    ("win32", "IEXLauncher.exe"), ("linux", "./iex-launch.sh")])
def test_iex_says_what_to_start(platform, program):
    advice, = launch.launch_advice({"WeiDU.log": HEADER + IEX}, platform)
    assert (advice["tp2"], advice["component"], advice["program"]) == ("iex.tp2", 0, program)
    assert program in advice["why"]
    assert "InfinityLoader" not in advice["why"] + advice["platform_note"]


def test_on_linux_the_windows_game_starts_otherwise():
    advice, = launch.launch_advice({"WeiDU.log": IEX}, "linux")
    assert "IEXLauncher.exe" in advice["platform_note"]


def test_there_is_no_iex_for_macos():
    advice, = launch.launch_advice({"WeiDU.log": IEX}, "darwin")
    assert "not for macOS" in advice["platform_note"]


def test_iexs_other_components_start_nothing():
    text = "".join(f"~IEX/IEX.TP2~ #0 #{n} // x\n" for n in range(1, 17))
    assert launch.launch_advice({"WeiDU.log": text}, "linux") == []


# ------------------------------------------------------------ its stand-in line
def test_a_log_with_the_stand_in_has_no_eeex():
    parsed = parse_weidu_log(HEADER + IEX + STAND_IN + NEXT)
    assert parsed.order == ["iex", "high_power"] and parsed.component_count == 2
    assert not parsed.warnings                 # nothing is wrong with the log
    assert len(parsed.notes) == 1 and "not EEex" in parsed.notes[0]


def test_a_share_code_of_a_game_with_iex_is_read():
    """A warning of the parser refuses a code: this line is none (review of #201)."""
    code = bio.BioModlist({"game_install": "BG2EE", "weidu_logs": {"bg2ee": HEADER + IEX + STAND_IN + NEXT}})
    install, = code.to_selection().installs
    assert [c.tp2.lower() for c in install.components] == ["iex/iex.tp2", "high_power/high_power.tp2"]


def test_a_log_read_as_a_list_says_what_it_left_out(tmp_path):
    path = tmp_path / "WeiDU.log"
    path.write_text(HEADER + IEX + STAND_IN + NEXT, encoding="utf-8")
    assert any("not EEex" in note for note in api.import_selection(str(path), "BG2EE")["notes"])


def test_the_command_line_says_it_too(tmp_path):
    """From -w and from a share code (review of #201)."""
    path = tmp_path / "WeiDU.log"
    path.write_text(HEADER + IEX + STAND_IN, encoding="utf-8")
    out = io.StringIO()
    settings = api.Settings(weidu_log=[str(path)], check_only=True, no_default_data=True,
                            manifest=os.path.join(os.path.dirname(__file__), "data",
                                                  "mod_downloads.json"),
                            target=str(tmp_path / "Mods"))
    api.run(settings, stream=out)
    assert "not EEex" in out.getvalue()
    settings.quiet, quiet = True, io.StringIO()
    api.run(settings, stream=quiet)
    assert "not EEex" not in quiet.getvalue()
    code = tmp_path / "code.txt"
    code.write_text(bio.encode_share_code(bio.BioModlist({
        "format_version": 1, "game_install": "BG2EE",
        "weidu_logs": {"bg2ee": HEADER + IEX + STAND_IN}})), encoding="utf-8")
    assert any("not EEex" in note for note in api.load_bio_code(str(code)).notes())


def test_a_share_codes_note_is_not_said_when_quiet(tmp_path):
    code = tmp_path / "code.txt"
    code.write_text(bio.encode_share_code(bio.BioModlist({
        "format_version": 1, "game_install": "BG2EE",
        "weidu_logs": {"bg2ee": HEADER + IEX + STAND_IN}})), encoding="utf-8")
    for quiet in (False, True):
        out = io.StringIO()
        api._use_selection(api.Settings(bio_code=str(code), quiet=quiet),
                                   str(tmp_path), out)
        assert ("not EEex" in out.getvalue()) is not quiet


def test_a_line_without_its_name_is_taken_for_eeex():
    """Known: nothing else tells the two apart (EEex v0.11 was #0 too)."""
    assert "eeex" in parse_weidu_log(IEX + "~EEEX/EEEX.TP2~ #0 #0\n").mods


# ------------------------------------------------- what needs EEex, with IEX there
def needing(what, text):
    ruleset = RuleSet.from_mapping({"rules": [
        {"rule": f"high_power(-):{what}", "severity": "error"}]}, DEPENDS, "test")
    return check(Install.from_log(parse_weidu_log(text)), ruleset)


@pytest.mark.parametrize("what", ["eeex(-)", "eeex(0)", "eeex(0,1)"])
def test_iex_is_what_a_mod_needing_eeex_needs(what):
    """Told to install EEex, the player would break both (review of #201)."""
    assert needing(what, NEXT)                          # neither: said
    assert needing(what, IEX + STAND_IN + NEXT) == []
    assert needing(what, IEX + NEXT) == []              # a plan has no stand-in yet


def test_iex_is_not_eeexs_other_components():
    """REQUIRE_COMPONENT ~EEex.tp2~ 1 fails with it (its MODDERS.md)."""
    assert needing("eeex(1)", IEX + NEXT)
    assert needing("eeex(-)", "~IEX/IEX.TP2~ #0 #4 // Multiclasses\n" + NEXT)


# IEX logged last, as a player may tick it (review of #201: "VERIFIED", and left there)
LATE = [("buffbot", 0), ("bubb_spell_menu_extended", 0), ("high_power", 0)]


def planned(tmp_path, extender, rules, other=""):
    path = tmp_path / "in.log"
    path.write_text(HEADER + "".join(f"~{m}/{m}.tp2~ #0 #{n} // x\n" for m, n in LATE)
                    + other + f"~{extender}/{extender}.tp2~ #0 #0 // x\n", encoding="utf-8")
    index = OrderIndex.load(os.path.join(os.path.dirname(__file__), "data", "krion"))
    plan = plan_order([(str(path), EET_LOG)], index, rules)
    return plan, [u.key for u in plan.logs[EET_LOG]]


BY_RULE = [{"rule": f"{mod}(-):eeex(-)", "direction": "after", "severity": "error"} for mod, _n in LATE]


@pytest.mark.parametrize("extender", ["eeex", "iex"])
def test_iex_takes_eeexs_place_in_the_order(tmp_path, extender):
    rules = RuleSet.from_mapping({"rules": BY_RULE}, ORDER, "test")
    plan, order = planned(tmp_path, extender, rules)
    assert order[0] == extender and plan.verified


def test_with_no_rule_it_is_where_krion64_puts_eeex(tmp_path):
    tweak = "~cdtweaks/setup-cdtweaks.tp2~ #0 #2370 // x\n"      # krion64 places it later
    for extender in ("eeex", "iex"):
        _plan, order = planned(tmp_path, extender, None, other=tweak)
        assert order.index(extender) < order.index("cdtweaks")


@pytest.mark.parametrize("extender", ["eeex", "iex"])
def test_what_each_tp2_requires_puts_iex_first_too(tmp_path, extender):
    known = ModConstraints(by_mod={tp2_key(mod): {0: Tp2Component(0, requires=[("eeex", 0)])}
                                   for mod, _number in LATE})
    rules = RuleSet()
    rules.rules = tp2_rules(known)
    plan, order = planned(tmp_path, extender, rules)
    assert order[0] == extender
    ran = simulate_install({EET_LOG: steps_of(plan.logs[EET_LOG])}, known.by_mod)
    assert ran.refused == []


def test_a_log_with_iex_too_late_is_said():
    rules = RuleSet.from_mapping({"rules": BY_RULE}, ORDER, "test")
    late, early = parse_weidu_log(NEXT + IEX), parse_weidu_log(IEX + NEXT)
    said, = check(Install.from_log(late), rules)
    assert said.kind == ORDER and "IEX" in said.summary
    assert check(Install.from_log(early), rules) == []


def test_with_eeex_there_its_rules_are_its_own(tmp_path):
    rules = RuleSet.from_mapping({"rules": BY_RULE}, ORDER, "test")
    _plan, order = planned(tmp_path, "iex", rules, other="~eeex/eeex.tp2~ #0 #0 // x\n")
    assert order.index("eeex") < order.index("buffbot")
    both = parse_weidu_log(EEEX + NEXT + IEX)
    assert check(Install.from_log(both), rules) == []


# IEX with other components: WeiDU refuses #4 and #6 before #0 (second review of #201)
MORE = "".join(f"~iex/iex.tp2~ #0 #{n} // x\n" for n in (4, 6))
ZZZ = "~zzz/zzz.tp2~ #0 #0 // x\n"


def arranged(tmp_path, text, ruled, role=EET_LOG, extra=()):
    """[(mod, component)] of the plan of `text`, with the rules given."""
    path = tmp_path / "in.log"
    path.write_text(HEADER + text, encoding="utf-8")
    rules = RuleSet.from_mapping({"rules": [
        {"rule": rule, "direction": way, "severity": "error"} for rule, way in ruled]},
        ORDER, "test")
    index = OrderIndex.load(os.path.join(os.path.dirname(__file__), "data", "krion"))
    plan = plan_order([(str(path), role), *extra], index, rules)
    assert plan.verified and not plan.cycles
    return {log: [(u.key, line[2]) for u in units for line in u.lines]
            for log, units in plan.logs.items()}


@pytest.mark.parametrize("named", ["eeex(-)", "eeex(0)"])
@pytest.mark.parametrize("way", ["before", "after"])
@pytest.mark.parametrize("text", [
    "~iex/iex.tp2~ #0 #0 // x\n" + MORE + ZZZ, ZZZ + "~iex/iex.tp2~ #0 #0 // x\n" + MORE])
def test_an_order_rule_on_eeex_does_not_cut_iex_up(tmp_path, named, way, text):
    tweak = "~cdtweaks/setup-cdtweaks.tp2~ #0 #2370 // x\n"
    order = arranged(tmp_path, text + tweak, [(f"zzz(-):{named}", way)])[EET_LOG]
    core = order.index(("iex", 0))
    assert order[core:core + 3] == [("iex", 0), ("iex", 4), ("iex", 6)]
    assert (order.index(("zzz", 0)) < core) is (way == "before")


def test_what_needs_the_core_may_come_before_the_rest_of_iex(tmp_path):
    """The player's own order, which is possible: it was said to contradict
    itself (third review of #201)."""
    text = "~iex/iex.tp2~ #0 #0 // x\n~iex/iex.tp2~ #0 #4 // x\n" + ZZZ
    path = tmp_path / "in.log"
    path.write_text(HEADER + text, encoding="utf-8")
    rules = RuleSet()
    rules.rules = tp2_rules(ModConstraints(by_mod={
        "zzz": {0: Tp2Component(0, requires=[("eeex", 0)])}}))
    rules.rules += sortorder.rules(sortorder.parse("iex 0\nzzz *\niex 4\n"),
                                   {"iex": {0, 4}, "zzz": {0}})
    index = OrderIndex.load(os.path.join(os.path.dirname(__file__), "data", "krion"))
    plan = plan_order([(str(path), EET_LOG)], index, rules)
    assert plan.verified and not plan.cycles
    assert [(u.key, line[2]) for u in plan.logs[EET_LOG] for line in u.lines] == [
        ("iex", 0), ("zzz", 0), ("iex", 4)]


@pytest.mark.parametrize("first", [ZZZ, ""])
def test_a_rule_on_another_component_of_iex_is_kept(tmp_path, first):
    iex = "~iex/iex.tp2~ #0 #0 // x\n" + MORE
    order = arranged(tmp_path, first + iex + ("" if first else ZZZ),
                     [("zzz(-):eeex(-)", "after"), ("zzz(-):iex(4)", "before")])[EET_LOG]
    assert order.index(("iex", 0)) < order.index(("zzz", 0)) < order.index(("iex", 4))
    assert order[0] == ("iex", 0)


def test_iexs_core_is_before_its_rest_when_a_rule_cuts_it(tmp_path):
    """Nothing else says so: `zzz` only has to follow #0 and #4."""
    iex = "~iex/iex.tp2~ #0 #4 // x\n~iex/iex.tp2~ #0 #0 // x\n"
    order = arranged(tmp_path, iex + ZZZ, [("zzz(-):iex(4)", "after")])[EET_LOG]
    assert order[0] == ("iex", 0)


@pytest.mark.parametrize("rule", ["iex(-):eeex(-)", "eeex(-):iex(-)", "iex(4):eeex(0)"])
@pytest.mark.parametrize("way", ["before", "after"])
def test_a_rule_between_iex_and_eeex_is_none_on_iex_alone(tmp_path, rule, way):
    text = "~iex/iex.tp2~ #0 #0 // x\n" + MORE
    order = arranged(tmp_path, text, [(rule, way)])[EET_LOG]
    assert order == [("iex", 0), ("iex", 4), ("iex", 6)]
    rules = RuleSet.from_mapping({"rules": [
        {"rule": rule, "direction": way, "severity": "error"}]}, ORDER, "test")
    assert check(Install.from_log(parse_weidu_log(text)), rules) == []


def test_a_late_component_of_iex_does_not_make_its_core_late():
    """What needs EEex needs the core: it is there."""
    rules = RuleSet.from_mapping({"rules": BY_RULE}, ORDER, "test")
    log = parse_weidu_log(IEX + NEXT + "~IEX/IEX.TP2~ #0 #4 // x\n")
    assert check(Install.from_log(log), rules) == []


def test_eeex_in_the_other_log_is_not_in_this_one(tmp_path):
    """EEex on BG:EE, before EET, and IEX on the merged game."""
    first = tmp_path / "first.log"
    first.write_text(HEADER + "~eeex/eeex.tp2~ #0 #0 // x\n", encoding="utf-8")
    found = arranged(tmp_path, ZZZ + "~iex/iex.tp2~ #0 #0 // x\n" + MORE,
                     [("zzz(-):eeex(-)", "after")], extra=[(str(first), PRE_EET_LOG)])
    assert found[EET_LOG][0] == ("iex", 0) and found[EET_LOG][-1] == ("zzz", 0)
    assert found[PRE_EET_LOG] == [("eeex", 0)]


def test_the_simulator_and_the_plan_keep_what_needs_eeex():
    needs = {number: Tp2Component(number=number, requires=[("eeex", number)], forbids=[],
                                  games=[], not_games=[]) for number in (0, 1)}
    known = {"highpower": needs}
    ran = simulate_install({EET_LOG: [("iex", 0), ("highpower", 0), ("highpower", 1)]}, known)
    assert ran.installed[EET_LOG] == [("iex", 0), ("highpower", 0)]
    assert [r.component for r in ran.refused] == [1]
    before = simulate_install({EET_LOG: [("highpower", 0), ("iex", 0)]}, known)
    assert before.refused                               # IEX has to be there by then


def test_eeexs_own_lines_stay():
    assert parse_weidu_log(EEEX).mods["eeex"].components[1].index == 1
    old = "~EEEX/EEEX.TP2~ #0 #0 // EEex: v0.10.3-alpha\n"         # its main was 0 then
    assert "eeex" in parse_weidu_log(old).mods


def test_an_install_goes_on_past_the_stand_in():
    """WeiDU logs a line no plan has: it is not another install."""
    plan = HEADER + IEX + NEXT
    assert resume.progress(plan, HEADER + IEX + STAND_IN).done == 1
    assert resume.progress(plan, HEADER + IEX + STAND_IN + NEXT).finished
    assert resume.progress(plan, HEADER + IEX + EEEX).problem


def test_the_stand_in_is_no_unplanned_component():
    planned = [("iex.tp2", 0)]
    came = results.results(planned, "", IEX + STAND_IN, "")
    assert [r.key for r in came] == planned


# ----------------------------------------------------------------- the limits
def test_whether_iex_lifts_the_spell_states_is_not_known(tmp_path):
    report = engine_limits("EET", [], [], iex=True)
    states = report.tallies[1]
    assert states.cap == 256 and "IEX" in states.note and "not known" in states.note
    assert "EEex is installed" in engine_limits("EET", [], [], eeex=True, iex=True).tallies[1].note


def test_the_stand_in_lifts_no_limit(tmp_path):
    """Before, any line of EEex.tp2 made the spell states unlimited."""
    log = tmp_path / "WeiDU.log"
    log.write_text(IEX + STAND_IN, encoding="utf-8")
    catalogue = tmp_path / "krion" / "mods"
    catalogue.mkdir(parents=True)
    (catalogue / "x.json").write_text('{"id": "x", "tp2": "x"}', encoding="utf-8")
    settings = api.Settings(weidu_log=[f"{log}:EET"], order_catalogue=str(tmp_path / "krion"))
    report, = api._engine_limits(settings)
    assert not report.eeex and report.tallies[1].cap == 256


# ------------------------------------------------------------ before installing
@pytest.fixture(autouse=True)
def _not_linux(monkeypatch):
    """Where names' case is as WeiDU's: Linux has its own tests below."""
    monkeypatch.setattr(install_run.sys, "platform", "win32")


def world(tmp_path, planned, copy=(), game=(), log=""):
    for name in ("game", "mods", "plan"):
        (tmp_path / name).mkdir()
    (tmp_path / "plan" / install_run.EET_LOG).write_text(planned, encoding="utf-8")
    if log:
        (tmp_path / "game" / "WeiDU.log").write_text(log, encoding="utf-8")
    for base, names in ((tmp_path / "mods", copy), (tmp_path / "game", game)):
        for name in names:
            path = base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")
    return install_run.known_issues({"BG2EE": str(tmp_path / "game")}, str(tmp_path / "mods"),
                                    documents=lambda: None, plan_dir=str(tmp_path / "plan"))


WINDOWS, LINUX = "IEX/bin/win64/IEXLauncher.exe", "IEX/bin/linux64/iex-launch.sh"


def test_iex_is_said_to_be_a_pre_release(tmp_path):
    said, = world(tmp_path, IEX, [LINUX], ["BaldursGateII"])
    assert "pre-release" in said and "EET" in said and "copy of the game" in said


def test_nothing_is_said_without_iex(tmp_path):
    assert world(tmp_path, EEEX, game=["Baldur.exe"]) == []


@pytest.mark.parametrize("copy, game, wanted", [
    (LINUX, "Baldur.exe", "windows-x64"), (LINUX, "BaldurII.exe", "windows-x64"),
    (WINDOWS, "BaldursGateII", "linux-x64")])
def test_the_archive_is_the_games_not_the_computers(tmp_path, copy, game, wanted):
    said = world(tmp_path, IEX, [copy], [game])
    assert len(said) == 2 and wanted in said[1]


@pytest.mark.parametrize("copy, game", [
    ([WINDOWS], ["Baldur.exe"]), ([LINUX], ["BaldursGateII"]),
    ([WINDOWS, LINUX], ["Baldur.exe"]),
    ([LINUX], [])])                       # not known what the game is: nothing said
def test_the_right_archive_is_not_said(tmp_path, copy, game):
    assert len(world(tmp_path, IEX, copy, game)) == 1


@pytest.mark.parametrize("planned, log", [(IEX + EEEX, ""), (EEEX + IEX, ""), (IEX, EEEX)])
def test_eeex_and_iex_together_are_said(tmp_path, planned, log):
    said = world(tmp_path, planned, log=log)
    assert any("EEex and IEX" in issue and "one of the two" in issue for issue in said)


def test_eeex_planned_for_a_game_with_iex_is_said(tmp_path):
    said, = world(tmp_path, EEEX, log=IEX + STAND_IN)
    assert "EEex and IEX" in said


def test_a_resumed_install_is_not_told_again_of_an_iex_that_is_in(tmp_path):
    """The stand-in is not EEex there either."""
    assert world(tmp_path, IEX + NEXT, [LINUX], ["Baldur.exe"], log=IEX + STAND_IN) == []


def test_the_copy_that_is_wrong_is_named_where_it_is(tmp_path):
    said = world(tmp_path, IEX, [WINDOWS], ["Baldur.exe", LINUX])
    assert "in the game folder" in said[1] and "mods folder" not in said[1]


def test_on_linux_its_names_need_their_capitals(tmp_path, monkeypatch):
    """Reproduced with the real WeiDU in the review of #201: lower-cased for
    mod_installer, IEX makes no stand-in, and WeiDU says it is installed."""
    monkeypatch.setattr(install_run.sys, "platform", "linux")
    monkeypatch.setattr(install_run, "_case", lambda _folder: "case-sensitive")
    said = world(tmp_path, IEX, [LINUX], ["BaldursGateII"])
    assert len(said) == 2 and "capitals" in said[1] and "by hand" in said[1]
    assert "take IEX, and every mod that needs it, out of this plan" in said[1]


def test_not_where_the_file_system_minds_no_case(tmp_path, monkeypatch):
    monkeypatch.setattr(install_run.sys, "platform", "linux")
    monkeypatch.setattr(install_run, "_case", lambda _folder: "case-insensitive")
    assert len(world(tmp_path, IEX, [LINUX], ["BaldursGateII"])) == 1


def test_the_name_iex_looks_for_is_one_lower_casing_changes():
    assert casing.lower("alias/EEex.tp2") != "alias/EEex.tp2"
