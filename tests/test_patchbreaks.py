"""
What a game's patch breaks among the mods of a plan (ADR-0087). The mods'
files here are written for the tests, a line or two each, with what was
counted in the real ones (docs/ADR.md, ADR-0087, Measured).
"""
import os
import threading

import pytest

from iemod_fetch import api, install_run, patchbreaks
from iemod_fetch.patchbreaks import Texts, breaks, count
from test_gamedir import chitin_with

T_CALL = '''text lua "t('SAVE_BUTTON')"\n'''
GET_CALL = '''text lua "getUiString('SAVE_BUTTON')"\n'''
HANDS_ON = "function t(p)\n\treturn getUiString(p)\nend\n"
BOTH_WAYS = "if t == nil then\n t = getUiString\nelseif getUiString == nil then\n getUiString = t\nend\n"
APPENDED = "APPEND ~util.lua~ ~%WNL%-- for UI mods%WNL%t = getUiString~\n"
LEUI, IUI, HGO = "leui.tp2", "infinity_ui.tp2", "hiddengameplayoptions.tp2"


# ------------------------------------------------------------ what is counted
def test_calls_and_definitions_are_counted_apart():
    assert count([T_CALL * 3, GET_CALL]) == Texts(3, 1)
    assert count([HANDS_ON]).makes_t and count([APPENDED]).makes_t
    assert count([BOTH_WAYS]) == Texts(makes_t=True, makes_get=True)


def test_what_only_looks_like_a_call_is_not_counted():
    assert count(["print('x') Get('y') self.t('z') don't('w') format(\"a\") t()"]) == Texts()


def test_a_t_that_keeps_the_games_own_for_itself_is_not_the_remedy():
    """Dragonspear UI++ 22.01.3 wraps the game's t: on 2.7 there is none."""
    wrapper = "__t = t\nfunction t(...)\n\tif not uiStrings then return __t(...) end\nend\n"
    assert not count([wrapper]).makes_t


# --------------------------------------------------------------- what is said
def test_a_mod_that_calls_t_on_27_is_said_with_the_remedy():
    said = breaks("2.7", {LEUI: {0}}, {LEUI: Texts(299)}, {})
    assert len(said.issues) == 1 and not said.notes
    assert "Some labels and buttons of LeUI are likely to be empty" in said.issues[0]
    assert "Hidden Gameplay Options v5.1" in said.issues[0] and "EE Fixpack" in said.issues[0]
    assert "for Windows' game only" in said.issues[0]                       # EEex


@pytest.mark.parametrize("provider, component", [
    (HGO, 100), ("eefixpack.tp2", 0), ("eeex.tp2", 1), ("iex.tp2", 0)])
def test_nothing_is_said_when_the_plan_has_a_provider(provider, component):
    planned = {LEUI: {0}, provider: {component}}
    assert breaks("2.7", planned, {LEUI: Texts(299), provider: Texts(makes_t=True)}, {}).issues == []


@pytest.mark.parametrize("provider, component", [
    ("eefixpack.tp2", 2),       # its texts only: the alias is in the core fixes
    ("eeex.tp2", 0)])           # the quick menu alone; also IEX's stand-in for EEex
def test_a_component_without_the_alias_is_no_provider(provider, component):
    planned = {LEUI: {0}, provider: {component}}
    assert breaks("2.7", planned, {LEUI: Texts(1), provider: Texts(makes_t=True)}, {}).issues


def test_a_provider_too_old_is_named():
    said = breaks("2.7", {LEUI: {0}, HGO: {0}}, {LEUI: Texts(1), HGO: Texts()}, {}).issues[0]
    assert "The plan has Hidden Gameplay Options, in a version without the remedy" in said


def test_infinity_ui_between_two_patches_is_said_in_part():
    """v1.24-v1.26: some calls changed name, the others not."""
    assert "Infinity UI++ (in part) are" in breaks(
        "2.7", {IUI: {0}}, {IUI: Texts(246, 274)}, {}).issues[0]


def test_infinity_ui_that_makes_its_own_t_serves_the_others_too():
    planned = {IUI: {0}, "eeuitweaks.tp2": {3000}}
    texts = {IUI: Texts(36, 507, makes_t=True), "eeuitweaks.tp2": Texts(449)}
    assert breaks("2.7", planned, texts, {}).issues == []


def test_only_the_component_that_makes_it_serves_the_others():
    """Infinity UI++'s #1 is its tooltips: its menu, with the t of its own, is #0's."""
    texts = {IUI: Texts(15, 451, makes_t=True), LEUI: Texts(299)}
    assert breaks("2.7", {LEUI: {0}, IUI: {1}}, texts, {}).issues
    assert breaks("2.7", {LEUI: {0}, IUI: {0}}, texts, {}).issues == []


def test_a_mod_made_for_27_is_said_on_26_and_eeex_answers():
    texts = {IUI: Texts(1, 521, makes_t=True), "eeex.tp2": Texts(makes_t=True, makes_get=True),
             HGO: Texts(makes_t=True)}
    said = breaks("2.6", {IUI: {0}}, texts, {}).issues
    assert len(said) == 1 and "only patch 2.7 has" in said[0] and "Hidden" not in said[0]
    assert breaks("2.6", {IUI: {0}, HGO: {0}}, texts, {}).issues       # 2.7's way only
    assert breaks("2.6", {IUI: {0}, "eeex.tp2": {1}}, texts, {}).issues == []


def test_a_mod_of_its_own_patch_is_not_said():
    assert breaks("2.6", {LEUI: {0}}, {LEUI: Texts(299)}, {}).issues == []
    assert breaks("2.7", {IUI: {0}}, {IUI: Texts(0, 9)}, {}).issues == []


@pytest.mark.parametrize("level", [None, "3.2"])
def test_a_patch_not_known_says_nothing(level):
    said = breaks(level, {LEUI: {0}, "eet.tp2": {0}, "stratagems.tp2": {1}},
                  {LEUI: Texts(299)}, {"eet.tp2": "v14.0"})
    assert (said.issues, said.notes) == ([], [])


def test_a_copy_not_read_says_nothing():
    assert breaks("2.7", {LEUI: {0}, "eet.tp2": {0}}, {}, {"eet.tp2": None}).issues == []


# ------------------------------------------------------------------------ EET
@pytest.mark.parametrize("level, version, said", [
    ("2.7", "v14.0", True),          # what the tp2 of the tag v14.1 declares
    ("2.7", "V13.4", True), ("2.7", "v15.0", False), ("2.7", "v15.1", False),
    ("2.6", "v14.0", False)])
def test_eet_before_v15_on_27(level, version, said):
    found = breaks(level, {"eet.tp2": {0}}, {}, {"eet.tp2": version}).issues
    assert bool(found) is said
    assert not said or "EET v15.0 or later" in found[0]


@pytest.mark.parametrize("level, version, said", [
    ("2.6", "v15.0", True), ("2.6", "v14.0", False), ("2.7", "v15.0", False)])
def test_eet_v15_on_26_is_a_note(level, version, said):
    found = breaks(level, {"eet.tp2": {0}}, {}, {"eet.tp2": version}).notes
    assert bool(found) is said and (not said or "2.7.3.0" in found[0])


def test_nothing_is_said_of_the_specialists_line():
    """It was, of every component of three mods: two of them never touch it
    (review of #200)."""
    planned = {"stratagems.tp2": {6000}, "iwdification.tp2": {10}, "dw_talents.tp2": {2000}}
    said = breaks("2.7", planned, {}, {})
    assert (said.issues, said.notes) == ([], [])


# ---------------------------------------------------------- component by component
@pytest.mark.parametrize("key, component, said", [
    ("eeuitweaks.tp2", 1070, True), ("eeuitweaks.tp2", 4040, True), ("eeuitweaks.tp2", 3050, True),
    ("eeuitweaks.tp2", 2130, False), ("eeuitweaks.tp2", 5020, False),
    (LEUI, 0, True), (LEUI, 2, False),                      # its styles only
    ("leui-sod.tp2", 0, True), ("leui-bg1ee.tp2", 0, True), ("tipun_gui.tp2", 10, True), ("tipun_gui.tp2", 20, False),
    (IUI, 0, True), (IUI, 1, False),
    ("pocket_play_ui.tp2", 0, True),
    ("dragonspear_ui++.tp2", 1, True), ("dragonspear_ui++.tp2", 4, False),
    (HGO, 29, True), (HGO, 200, True), (HGO, 11, False)])
def test_only_the_components_that_call_it_are_said(key, component, said):
    assert bool(breaks("2.7", {key: {component}}, {key: Texts(9)}, {}).issues) is said


def test_hidden_gameplay_options_before_the_remedy_needs_it_itself():
    said, = breaks("2.7", {HGO: {0}}, {HGO: Texts(80)}, {}).issues
    assert said.startswith("Some labels and buttons of Hidden Gameplay Options are likely")
    assert "in a version without the remedy" in said
    assert breaks("2.7", {HGO: {0}}, {HGO: Texts(80, makes_t=True)}, {}).issues == []


IWDUI, BWS = "iwdee-ui-bgee.tp2", "bws-fr-fixpack.tp2"


def test_iwdee_uis_own_remedy_is_one_of_its_components():
    texts = {IWDUI: Texts(400, makes_t=True)}            # its tp2 has the line, whatever is chosen
    said, = breaks("2.7", {IWDUI: {0}}, texts, {}).issues
    assert "IWDEE-UI-BGEE" in said and "its component 4" in said
    assert breaks("2.7", {IWDUI: {0, 4}, LEUI: {0}}, {**texts, LEUI: Texts(9)}, {}).issues == []


@pytest.mark.parametrize("level, mod, texts", [("2.7", LEUI, Texts(9)), ("2.6", IUI, Texts(0, 9))])
def test_bws_frs_component_28_puts_either_name_back(level, mod, texts):
    line = 'SPRINT alias "%WNL%-- x%WNL%if %missing% == nil then%WNL%%TAB%%missing% = %known%%WNL%end"'
    remedy = count([line])
    assert remedy.makes_t and remedy.makes_get
    assert breaks(level, {mod: {0}, BWS: {28}}, {mod: texts, BWS: remedy}, {}).issues == []
    assert breaks(level, {mod: {0}, BWS: {27}}, {mod: texts, BWS: remedy}, {}).issues


def test_a_provider_that_was_not_read_is_not_called_old():
    said, = breaks("2.7", {LEUI: {0}, HGO: {100}}, {LEUI: Texts(1)}, {}).issues
    assert "without the remedy" not in said
    assert "Hidden Gameplay Options, which could not be read here" in said


@pytest.mark.parametrize("comment", [
    "-- t = getUiString\n", "\t// t = getUiString\n", "x = 1 -- function t(a) return getUiString(a) end\n"])
def test_a_comment_is_no_remedy_and_no_call(comment):
    assert count([comment]) == Texts()
    assert count(["-- tooltip lua \"t('X')\"\n"]) == Texts()


# --------------------------------------------------- on disk: the copy that runs
def put(root, relative, text):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def world(tmp_path, *lines):
    for name in ("bgee", "bg2ee", "mods", "plan"):
        (tmp_path / name).mkdir()
    log = "".join(f"~{path}~ #0 #{number} // x\n" for path, number in lines)
    (tmp_path / "plan" / install_run.PRE_EET_LOG).write_text("", encoding="utf-8")
    (tmp_path / "plan" / install_run.EET_LOG).write_text(log, encoding="utf-8")

    def look(level="2.7"):
        return install_run.patch_breaks(
            {"BGEE": str(tmp_path / "bgee"), "EET": str(tmp_path / "bg2ee")},
            str(tmp_path / "mods"), str(tmp_path / "plan"), lambda folder: level)
    return look


def test_every_source_of_the_mod_is_counted_and_nothing_else(tmp_path):
    look = world(tmp_path, ("LeUI/LeUI.tp2", 0))
    put(tmp_path / "mods", "LeUI/readme.txt", T_CALL)
    assert look().issues == []
    put(tmp_path / "mods", "LeUI/copy/UI.MENU", T_CALL)
    assert "LeUI" in look().issues[0]
    assert look(None).issues == []


def test_infinity_uis_menus_of_older_patches_are_not_counted(tmp_path):
    look = world(tmp_path, ("infinity_ui/infinity_ui.tp2", 0))
    put(tmp_path / "mods", "infinity_ui/content/UI-backup2.6.MENU", T_CALL)
    put(tmp_path / "mods", "infinity_ui/content/UI.MENU", GET_CALL)
    assert look().issues == []


def test_the_games_own_copy_is_the_one_that_runs(tmp_path):
    look = world(tmp_path, ("LeUI/LeUI.tp2", 0), ("HiddenGameplayOptions/x.tp2", 0),
                 ("HiddenGameplayOptions/HiddenGameplayOptions.tp2", 0))
    put(tmp_path / "mods", "LeUI/copy/UI.MENU", T_CALL)
    put(tmp_path / "mods", "HiddenGameplayOptions/HiddenGameplayOptions.tp2", APPENDED)
    assert look().issues == []
    put(tmp_path / "bg2ee", "hiddengameplayoptions/hiddengameplayoptions.tp2", "// v5.0\n")
    assert "without the remedy" in look().issues[0]


def test_a_provider_the_game_already_has_counts(tmp_path):
    look = world(tmp_path, ("LeUI/LeUI.tp2", 0))
    put(tmp_path / "mods", "LeUI/copy/UI.MENU", T_CALL)
    put(tmp_path / "bg2ee", "EEex/copy/EEex_scripts/EEex_Fix.lua", BOTH_WAYS)
    assert look().issues
    put(tmp_path / "bg2ee", "WeiDU.log", "~EEEX\\EEEX.TP2~ #0 #1 // EEex\n")
    assert look().issues == []


def test_ee_fixpacks_release_and_master_are_told_apart_by_their_files(tmp_path):
    look = world(tmp_path, ("eefixpack/setup-eefixpack.tp2", 0), ("LeUI/LeUI.tp2", 0))
    put(tmp_path / "mods", "LeUI/copy/UI.MENU", T_CALL)
    put(tmp_path / "mods", "eefixpack/setup-eefixpack.tp2", "VERSION ~Beta 2~\n")
    assert "The plan has EE Fixpack" in look().issues[0]
    put(tmp_path / "mods", "eefixpack/files/tph/function_t.tph",
        'APPEND "util.lua" "if t == nil then\n  t = getUiString\nend"\n')
    assert look().issues == []


def test_a_provider_on_bgee_does_not_reach_the_eet_game(tmp_path):
    """EET reads no util.lua of BG:EE's (EET.tp2 L449 at 76b77e1), and the
    wizard puts EE Fixpack there alone."""
    look = world(tmp_path, ("LeUI/LeUI.tp2", 0))
    put(tmp_path / "mods", "LeUI/copy/UI.MENU", T_CALL)
    put(tmp_path / "mods", "eefixpack/setup-eefixpack.tp2", "VERSION ~x~\n")
    put(tmp_path / "mods", "eefixpack/files/tph/function_t.tph", "  t = getUiString\n")
    line = "~eefixpack/setup-eefixpack.tp2~ #0 #0 // x\n"
    (tmp_path / "plan" / install_run.PRE_EET_LOG).write_text(line, encoding="utf-8")
    said, = look().issues
    assert "on BG:EE alone it does not reach the EET game" in said
    with open(tmp_path / "plan" / install_run.EET_LOG, "a", encoding="utf-8") as fh:
        fh.write(line)
    assert look().issues == []


def test_eets_version_is_read_from_its_copy(tmp_path):
    look = world(tmp_path, ("EET/EET.TP2", 0))
    put(tmp_path / "mods", "EET/EET.tp2", "VERSION ~v14.0~\n")
    assert look().issues[0].startswith("EET v14.0 on a game at patch 2.7")


def test_the_tables_keys_are_what_a_tp2_path_gives():
    assert patchbreaks.tp2_name("EEFIXPACK\\SETUP-EEFIXPACK.TP2") in patchbreaks.PROVIDERS
    assert all(key == patchbreaks.tp2_name("X/" + key.upper())
               for key in (*patchbreaks.USERS, *patchbreaks.PROVIDERS))


@pytest.mark.parametrize("bif, said", [("data/PATCH27.bif", True), ("data/PATCH26.bif", False),
                                       ("data/PATCH28.bif", False)])
def test_the_api_reads_the_patch_in_the_games_own_key(tmp_path, bif, said):
    """The page's way in: nothing of the patch is given to it (#194 reads it)."""
    world(tmp_path, ("LeUI/LeUI.tp2", 0), ("LeUI/x.tp2", 0))
    put(tmp_path / "mods", "LeUI/copy/UI.MENU", T_CALL)
    games = {"BGEE": str(tmp_path / "bgee"), "EET": str(tmp_path / "bg2ee")}
    (tmp_path / "bg2ee" / "chitin.key").write_bytes(chitin_with([], [bif]))
    found = api.install_patch_breaks(games, str(tmp_path / "mods"), str(tmp_path / "plan"))
    assert [("LeUI" in issue) for issue in found["issues"]] == [True] * said
    assert found["notes"] == []


# ------------------------------------------------------- files that are not sources
def test_what_the_games_own_interface_already_has_counts(tmp_path):
    """Whatever mod put it there: BWS-FR-Fixpack does, and has no row."""
    look = world(tmp_path, ("LeUI/LeUI.tp2", 0))
    put(tmp_path / "mods", "LeUI/copy/UI.MENU", T_CALL)
    put(tmp_path / "bg2ee", "override/UTIL.LUA", "-- t = getUiString\n")
    assert look().issues
    put(tmp_path / "bg2ee", "override/UTIL.LUA", "if t == nil then\n\tt = getUiString\nend\n")
    assert look().issues == []


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes here")
def test_a_pipe_named_like_a_source_does_not_stop_it(tmp_path):
    look = world(tmp_path, ("LeUI/LeUI.tp2", 0))
    put(tmp_path / "mods", "LeUI/copy/UI.MENU", T_CALL)
    os.mkfifo(tmp_path / "mods" / "LeUI" / "x.lua")
    done = []
    thread = threading.Thread(target=lambda: done.append(look()), daemon=True)
    thread.start()
    thread.join(5)
    assert done and done[0].issues


def test_neither_a_huge_file_nor_one_outside_the_mod_is_read(tmp_path, monkeypatch):
    look = world(tmp_path, ("LeUI/LeUI.tp2", 0))
    monkeypatch.setattr(install_run, "_MAX_SOURCE_BYTES", 1000)
    put(tmp_path / "mods", "LeUI/copy/UI.MENU", T_CALL * 100)
    assert look().issues == []
    put(tmp_path, "elsewhere.menu", T_CALL)
    try:
        (tmp_path / "mods" / "LeUI" / "link.menu").symlink_to(tmp_path / "elsewhere.menu")
    except OSError:
        pytest.skip("no symbolic links here")
    assert look().issues == []


def test_a_folder_that_cannot_be_read_silences_only_its_own_mod(tmp_path, monkeypatch):
    look = world(tmp_path, ("LeUI/LeUI.tp2", 0), ("tipun_gui/tipun_gui.tp2", 10))
    for mod in ("LeUI", "tipun_gui"):
        put(tmp_path / "mods", f"{mod}/lua/UI.MENU", T_CALL)
    real = install_run._in_folder

    def refused(base, relative):
        if relative.lower() == "leui":
            raise PermissionError("no")
        return real(base, relative)
    monkeypatch.setattr(install_run, "_in_folder", refused)
    said, = look().issues
    assert "Tipun" in said and "LeUI" not in said
