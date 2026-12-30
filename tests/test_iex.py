"""
IEX, the other engine extender (ADR-0088): how the game starts with it, its
stand-in for EEex in WeiDU.log, its archive for one system, and never both.
"""
import pytest

from iemod_fetch import api, install_run, launch, resume, results
from iemod_fetch.limits import engine_limits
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
    assert len(parsed.warnings) == 1 and "not EEex" in parsed.warnings[0]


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


def test_the_stand_in_is_not_eeex_there_either(tmp_path):
    assert len(world(tmp_path, IEX + NEXT, log=IEX + STAND_IN)) == 1
