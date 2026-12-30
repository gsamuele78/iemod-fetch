"""
What a copy shows it cannot run on patch 2.7, and what is said of a selection
beside it (ADR-0093). The mods' files are made up here, in the shapes of the
real ones: EEex v0.11, v1.0.0 and v1.1.0; StickLuaFunctions v0.10 and v0.11.
"""
import io
import json
import os

import pytest

from iemod_fetch import api, cli, notes, tp2, unfit
from iemod_fetch.catalogues import SupplementaryCatalogue
from iemod_fetch.errors import ConfigError
from test_gamedir import chitin_with

MANIFEST = os.path.join(os.path.dirname(__file__), "data", "mod_downloads.json")
KRION = os.path.join(os.path.dirname(__file__), "data", "krion")
EEEX, STICK = "EEex/EEex.tp2", "StickLuaFunctions/Setup-StickLuaFunctions.tp2"
NEEDS = "needs/needs.tp2"
EEEX_TP2 = ("VERSION ~v1.0.0~\nBEGIN ~Menu core~\nBEGIN ~Main~ DESIGNATED 1\n"
            "\tCOPY ~EEex/loader~ ~.~\n\tCOPY ~EEex/loader/Lua52~ ~.~\nBEGIN ~Module~ DESIGNATED 2\n")
OLD_LUA = 'EEex_DefineAssemblyLabel("ST_X", 0x14039D840)\n'
NEW_LUA = OLD_LUA + "st_EngineAddress27 = { [0x14039D840] = 0x14039DE80 }\n"


# ---------------------------------------------------------------- the copy's own word
@pytest.mark.parametrize("loader, found", [
    (["EEex.dll", "LuaBindings-v2.6.6.0.dll"], {1}),
    (["v2.6.6.0", "v2.7.3.0"], set()),                    # v1.1.0 on
    (["LuaBindings-v2.7.3.0.dll"], set()),
    (["EEex.dll"], set()), ([], set())])                  # it shows nothing
def test_an_eeex_with_a_loader_for_26_alone(loader, found):
    parts = {0: "BEGIN ~Menu core~", 1: "BEGIN ~Main~\nCOPY ~EEex/loader~ ~.~",
             2: "BEGIN ~JIT~\nCOPY ~EEex/loader/LuaJIT~ ~.~"}
    assert unfit.components(unfit.Copy(unfit.EEEX, parts, loader)) == found


@pytest.mark.parametrize("scripts, found", [
    ([OLD_LUA], {0}), ([NEW_LUA], set()), (["x = 0x14\n"], set()), ([], set()),
    ([OLD_LUA, "-- for 2.7\nST_RegisterEngineAddress(1, 2)\n"], set())])
def test_fixed_addresses_of_the_games_program(scripts, found):
    assert unfit.components(unfit.Copy("stickluafunctions.tp2", {0: ""}, [], scripts)) == found


def test_no_other_mod_is_looked_at():
    assert unfit.components(unfit.Copy("other.tp2", {0: ""}, ["v2.6.6.0"], [OLD_LUA])) == set()


# ------------------------------------------------------------------- the file beside
ENTRY = notes.TakenOut(EEEX, 1, "BG2EE", notes.PATCH, "2.7", "v1.0.0", "a page")


def test_what_is_not_known_is_kept():
    data = {"schema_version": 1, "preset": {"name": "x"}, "later": [1],
            "taken_out": ["odd", {"tp2": "a/a.tp2", "component": 3, "install": "EET", "new": 5}]}
    after = notes.put_back(notes.take_out(data, [ENTRY]), {("a/a.tp2", 3, "EET")})
    assert after["preset"] == {"name": "x"} and after["later"] == [1]
    assert after["taken_out"][0] == "odd" and after["taken_out"][1]["new"] == 5
    assert [(e.component, e.put_back) for e in notes.taken_out(after)] == [(3, True), (1, False)]
    assert notes.parse(notes.render(after)) == after


def test_put_back_is_not_forgotten_and_taken_out_is():
    data = notes.take_out(notes.empty(), [ENTRY])
    assert notes.taken_out(notes.forget(data, {ENTRY.key})) == []
    back = notes.put_back(data, {ENTRY.key})
    assert notes.taken_out(notes.forget(back, {ENTRY.key}))[0].put_back


@pytest.mark.parametrize("text", ["", "[]", "{", '{"schema_version": 2}', "{}", "[" * 100_000,
                                  '{"schema_version": true}', '{"schema_version": 1, "taken_out": 3}'])
def test_a_file_that_is_not_ours_to_read_is_refused(text):
    with pytest.raises(ConfigError):
        notes.parse(text)


def test_a_text_is_shown_on_one_line_and_has_an_end():
    data = {"schema_version": 1, "taken_out": [{"tp2": "a/a.tp2", "component": 1, "source": "x\n" * 999}]}
    entry, = notes.taken_out(data)
    assert len(entry.source) == 200 and "\n" not in entry.source


# -------------------------------------------------------------------- in a project
@pytest.fixture
def project(tmp_path):
    game = tmp_path / "BG2EE"
    game.mkdir()
    folder = tmp_path / "project"
    folder.mkdir()
    api.save_project(str(folder), "BG2EE", bg2ee_dir=str(game))
    ini = folder / api.PROJECT_FILE
    ini.write_text(ini.read_text(encoding="utf-8").replace(
        "[iemod-fetch]\n", f"[iemod-fetch]\ntarget = {tmp_path / 'Mods'}\n"), encoding="utf-8")

    def put(relative, text, base="Mods"):
        path = tmp_path / base / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def patch(level):
        (game / "chitin.key").write_bytes(chitin_with([], [f"data/PATCH{level}.bif"]))

    def look(chosen):
        return api.selection_refusals("BG2EE", chosen, folder=str(folder), order_catalogue=KRION,
                                      target=str(tmp_path / "Mods"), data_dir=str(tmp_path / "no"))
    put(EEEX, EEEX_TP2)
    put("EEex/loader/LuaBindings-v2.6.6.0.dll", "")
    put(NEEDS, "BEGIN ~n~\nREQUIRE_COMPONENT ~EEex.tp2~ ~1~ ~first~\n")
    patch(27)
    look.folder, look.put, look.patch = str(folder), put, patch
    return look


CHOSEN = [(EEEX, 0), (EEEX, 1), (NEEDS, 0)]


def test_an_old_eeex_is_found_with_what_needs_it(project):
    found = project(CHOSEN)
    item, = found["unfit"]
    assert (item["component"], item["chosen"], item["kept"]) == (1, [[EEEX, 1]], False)
    assert "none for 2.7" in item["reason"] and item["works_from"] == "v1.1.0"
    assert item["version"] == "v1.0.0" and "EEex" in item["source"]
    assert [i["key"] for i in found["then_refused"]["unfit"]] == ["needs"]
    assert found["refused"] == [] and found["taken_out"] == []


@pytest.mark.parametrize("level", [26, 28, 25])
def test_nothing_is_found_on_another_patch(project, level):
    project.patch(level)
    assert project(CHOSEN)["unfit"] == []


def test_nothing_is_found_without_a_copy_or_with_a_good_one(project, tmp_path):
    project.put("EEex/loader/v2.7.3.0/x.dll", "")
    assert project(CHOSEN)["unfit"] == []
    # the game's own copy is the one that runs
    project.put(EEEX, EEEX_TP2, base="BG2EE")
    project.put("EEex/loader/LuaBindings-v2.6.6.0.dll", "", base="BG2EE")
    assert project(CHOSEN)["unfit"]
    assert project([("absent/absent.tp2", 0)])["unfit"] == []


def test_taken_out_then_put_back_then_left_alone(project):
    item, = project(CHOSEN)["unfit"]
    api.take_out(project.folder, [item])
    without = [(EEEX, 0), (NEEDS, 0)]
    out, = project(without)["taken_out"]
    assert (out["tp2"], out["component"], out["works_from"]) == (EEEX, 1, "v1.1.0")
    assert not out["fits_now"]
    api.put_back(project.folder, [out])
    found = project(CHOSEN)
    assert found["unfit"][0]["kept"] and found["taken_out"] == []
    assert project(without)["taken_out"] == []


def test_one_chosen_again_by_hand_is_as_put_back(project):
    api.take_out(project.folder, project(CHOSEN)["unfit"])
    assert project(CHOSEN)["unfit"][0]["kept"]


def test_a_list_loaded_anew_is_judged_anew(project):
    api.take_out(project.folder, project(CHOSEN)["unfit"])
    api.forget_taken_out(project.folder, CHOSEN)
    assert not project(CHOSEN)["unfit"][0]["kept"]


def test_a_copy_that_fits_now_is_said(project):
    api.take_out(project.folder, project(CHOSEN)["unfit"])
    project.put("EEex/loader/v2.7.3.0/x.dll", "")
    assert project([(EEEX, 0)])["taken_out"][0]["fits_now"]


# ------------------------------------- where it cannot be remembered, nothing is taken out
@pytest.mark.parametrize("text", ["{", '{"schema_version": 7, "taken_out": []}'])
def test_a_file_not_read_is_not_written_over(project, text):
    path = os.path.join(project.folder, api.NOTES_FILE)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    found = project(CHOSEN)
    assert found["unfit"] and api.NOTES_FILE in found["notes_problem"]
    with pytest.raises(ConfigError):
        api.take_out(project.folder, found["unfit"])
    api.forget_taken_out(project.folder, CHOSEN)                    # nor by a preset
    with open(path, encoding="utf-8") as fh:
        assert fh.read() == text


def test_a_missing_file_is_made(project):
    assert project(CHOSEN)["notes_problem"] is None
    api.forget_taken_out(project.folder, CHOSEN)
    assert not os.path.exists(os.path.join(project.folder, api.NOTES_FILE))
    api.take_out(project.folder, project(CHOSEN)["unfit"])
    with open(os.path.join(project.folder, api.NOTES_FILE), encoding="utf-8") as fh:
        data = json.load(fh)
    assert data["schema_version"] == 1 and data["taken_out"][0]["put_back"] is False
    assert os.path.dirname(project.folder) not in json.dumps(data)   # no path of the computer


def test_it_goes_with_the_project(project):
    """Started over with it, in the report, and a check made before it is old."""
    before = api.selection_digest("BG2EE", CHOSEN, folder=project.folder)
    api.take_out(project.folder, project(CHOSEN)["unfit"])
    assert api.selection_digest("BG2EE", CHOSEN, folder=project.folder) != before
    from iemod_fetch import diagnostics
    assert api.NOTES_FILE in diagnostics.PROJECT_FILES
    assert api.NOTES_FILE in api.start_over_look(project.folder)["reset"]


def test_lcc_docs_word_on_27_is_said_to_be_perhaps_old():
    mods = [{"id": n, "name": f"M{n}", "tp2": f"m{n}", "compatibilities": c} for n, c in enumerate((
        {"requires": ["EE version == 2.6"]}, {"conflicts": ["EE version == 2.7"]},
        {"requires": ["EE version >= 2.6"]}, {}))]
    catalogue = SupplementaryCatalogue.from_entries(mods, "lcc-docs")
    said = [[a for a in entry.advisories() if "2.7" in a]
            for entry in map(catalogue.lookup, ("m0", "m1", "m2", "m3"))]
    assert [len(a) for a in said] == [1, 1, 0, 0] and "may be out of date" in said[0][0]


def test_the_command_line_says_it_and_takes_nothing_out(project, tmp_path, monkeypatch):
    """--plan-order in the project's folder: a warning, and the plan is whole."""
    log = tmp_path / "WeiDU.log"
    log.write_text(f"~{EEEX}~ #0 #1 // Main: v1.0.0\n", encoding="utf-8")

    def warned(folder):
        monkeypatch.chdir(folder)
        out = io.StringIO()
        cli.main(["-m", MANIFEST, "-t", str(tmp_path / "Mods"), "--check-only", "-w", f"{log}:BG2EE",
                  "--plan-order", str(tmp_path / "plan"), "--order-catalogue", KRION], out)
        assert "#0 #1" in (tmp_path / "plan" / "WeiDU-BGEE.log").read_text(encoding="utf-8")
        return [line for line in out.getvalue().splitlines() if "will not work on patch 2.7" in line]
    line, *_ = warned(project.folder)
    why = (tmp_path / "plan" / "why.txt").read_text(encoding="utf-8")
    assert "MADE FOR ANOTHER PATCH OF THE GAME\n  in the plan: " in why
    assert "patch 2.7" not in why.partition("RULES NOT USED")[2]
    assert line.startswith("warning: ") and "v1.1.0 or later works. Source: " in line
    assert warned(tmp_path) == []                         # no game named: nothing to say
    project.put("BaldursGateII", "", base="BG2EE")
    line, *_ = warned(project.folder)
    assert "the native Linux game cannot start it. Source: " in line


def test_a_tp2_with_no_component_has_none():
    assert tp2.component_texts("BACKUP ~a~\nAUTHOR ~b~\n") == []
    assert tp2.component_texts("") == [] and tp2.parse_components("BACKUP ~a~") == []


def test_the_loader_is_found_with_windows_slashes():
    """EEex v0.9.0 to v0.9.3 write it so."""
    parts = {0: "BEGIN ~EEex~\n\tCOPY ~EEex\\loader~ ~.~ IF_EXISTS\n"}
    assert unfit.components(unfit.Copy(unfit.EEEX, parts, ["LuaBindings-v2.6.6.0.dll"])) == {0}


# ---------------------------------------------------- the way back (review of ADR-0093)
MAIN0 = {0: "BEGIN ~Main~\nCOPY ~EEex/loader~ ~.~", 1: "BEGIN ~LuaJIT~"}
MAIN1 = {0: "BEGIN ~Menu core~", 1: "BEGIN ~Main~\nCOPY ~EEex/loader~ ~.~"}


def test_the_main_component_of_eeex_is_found_under_its_new_number():
    """0 until v0.11, 1 from v1.0.0, where 0 is a menu."""
    assert unfit.number_now(unfit.Copy(unfit.EEEX, MAIN0), 0) == 0
    assert unfit.number_now(unfit.Copy(unfit.EEEX, MAIN1), 0) == 1
    assert unfit.number_now(unfit.Copy(unfit.EEEX, MAIN1), 1) == 1
    assert unfit.number_now(unfit.Copy(unfit.EEEX, {0: "BEGIN ~x~"}), 0) is None
    assert unfit.number_now(None, 0) == 0
    stick = unfit.Copy("stickmultikit.tp2", {0: ""})
    assert (unfit.number_now(stick, 0), unfit.number_now(stick, 4)) == (0, None)


@pytest.mark.parametrize("loader, patch, found", [
    (["v2.6.6.0", "v2.7.3.0"], "2.7", True), (["LuaBindings-v2.6.6.0.dll"], "2.7", False),
    (["LuaBindings-v2.6.6.0.dll"], "2.6", True), (["v2.7.3.0"], "2.6", False),
    ([], "2.7", False), ([], "2.6", False), (["v2.7.3.0"], None, False)])
def test_eeex_fits_only_where_its_files_say_so(loader, patch, found):
    assert unfit.fits(unfit.Copy(unfit.EEEX, MAIN1, loader), 1, patch) is found
    assert not unfit.fits(unfit.Copy(unfit.EEEX, MAIN1, loader), 0, patch)
    assert not unfit.fits(None, 1, patch)


@pytest.mark.parametrize("scripts, patch, found", [
    ([OLD_LUA], "2.6", True), ([OLD_LUA], "2.7", False), ([NEW_LUA], "2.7", True),
    ([], "2.7", False), ([NEW_LUA], None, False)])
def test_a_stick_mod_fits_only_where_its_files_say_so(scripts, patch, found):
    assert unfit.fits(unfit.Copy("stickmultikit.tp2", {0: ""}, [], scripts), 0, patch) is found


def test_an_old_main_component_comes_back_as_the_new_one(project):
    project.put(EEEX, "VERSION ~v0.11~\nBEGIN ~Main~\nCOPY ~EEex/loader~ ~.~\nBEGIN ~LuaJIT~\n")
    api.take_out(project.folder, project([(EEEX, 0)])["unfit"])
    project.put(EEEX, EEEX_TP2)                                  # a newer copy, 2.7 in it
    project.put("EEex/loader/v2.7.3.0/x.dll", "")
    out, = project([(NEEDS, 0)])["taken_out"]
    assert (out["component"], out["back"], out["fits_now"]) == (0, 1, True)
    out, = project([(EEEX, 0)])["taken_out"]                     # the menu is not the way back
    assert out["back"] == 1
    assert project([(EEEX, 1)])["taken_out"] == []
    api.put_back(project.folder, [out])
    entry, = notes.taken_out(api._load_notes(project.folder))
    assert (entry.component, entry.put_back) == (0, True)


def test_put_back_is_known_in_a_lower_cased_folder(project, tmp_path):
    """api.lowercase_mods, on Linux: the selection's paths are lower-cased after."""
    api.take_out(project.folder, project(CHOSEN)["unfit"])
    os.rename(tmp_path / "Mods/EEex", tmp_path / "Mods/eeex")
    os.rename(tmp_path / "Mods/eeex/EEex.tp2", tmp_path / "Mods/eeex/eeex.tp2")
    small = [(EEEX.lower(), 0), (EEEX.lower(), 1)]
    out, = project(small[:1])["taken_out"]
    assert out["tp2"] == EEEX
    api.put_back(project.folder, [out])
    assert project(small)["unfit"][0]["kept"]


def test_put_back_for_one_patch_is_not_for_another(project):
    item, = project(CHOSEN)["unfit"]
    api.take_out(project.folder, [{**item, "patch": "2.6"}])
    api.put_back(project.folder, [{"tp2": EEEX, "component": 1, "game": "BG2EE"}])
    assert not project(CHOSEN)["unfit"][0]["kept"]


@pytest.mark.parametrize("level, fits", [(26, True), (27, False), (28, False)])
def test_it_would_work_now_only_on_a_patch_that_is_known(project, level, fits):
    api.take_out(project.folder, project(CHOSEN)["unfit"])
    project.patch(level)
    assert project([(EEEX, 0)])["taken_out"][0]["fits_now"] is fits


def test_each_game_of_an_eet_build_is_looked_at_by_its_own_patch(tmp_path):
    from types import SimpleNamespace
    games = {"BGEE": str(tmp_path / "one"), "EET": str(tmp_path / "two")}
    unit = SimpleNamespace(key="eeex", lines=[(EEEX, 0, 1, "")])
    for folder, level in zip(games.values(), (26, 27), strict=True):
        os.mkdir(folder)
        with open(os.path.join(folder, "chitin.key"), "wb") as fh:
            fh.write(chitin_with([], [f"data/PATCH{level}.bif"]))
    (tmp_path / "Mods/EEex/loader").mkdir(parents=True)
    (tmp_path / "Mods/EEex/loader/LuaBindings-v2.6.6.0.dll").write_text("")
    (tmp_path / "Mods" / EEEX).write_text(EEEX_TP2)
    plan = SimpleNamespace(logs={api.PRE_EET_LOG: [unit], api.EET_LOG: [unit]})
    found = api._unfit(plan, api._role_folders(plan, games), str(tmp_path / "Mods"))
    assert [(refusal.log, more["game"]) for refusal, more in found] == [(api.EET_LOG, "EET")]


def test_a_game_that_cannot_be_read_leaves_the_rest_of_the_check(project, monkeypatch):
    def refused(_game):
        raise PermissionError("chitin.key")
    api.take_out(project.folder, project(CHOSEN)["unfit"])
    monkeypatch.setattr(api.gamedir, "patch_level", refused)
    found = project([(NEEDS, 0)])
    assert found["problem"] is None and found["unfit"] == [] and found["patch"] is None
    assert [item["key"] for item in found["refused"]] == ["needs"]          # ADR-0092's answer
    assert not found["taken_out"][0]["fits_now"]


def test_chosen_by_hand_then_a_list_loaded_is_still_put_back(project):
    api.take_out(project.folder, project(CHOSEN)["unfit"])
    api.note_chosen_again(project.folder, CHOSEN)
    api.forget_taken_out(project.folder, CHOSEN)
    assert project(CHOSEN)["unfit"][0]["kept"]


def test_stopped_between_the_two_writes_it_stays_and_is_said(project):
    """Written in the notes, still in the selection: nothing is lost."""
    api.take_out(project.folder, project(CHOSEN)["unfit"])
    api.save_selection(project.folder, "BG2EE", CHOSEN, {})
    found = project(CHOSEN)
    assert found["unfit"][0]["kept"] and found["taken_out"] == []


def test_a_file_made_to_hurt(project):
    path = os.path.join(project.folder, api.NOTES_FILE)
    entry = {"tp2": EEEX, "component": 1, "install": "BG2EE", "why": "patch", "patch": "2.7"}

    def write(**more):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 1, **more}, fh)
    write(**{"\ud800": 1}, taken_out=[entry, {**entry, "source": "\udfff"}, {**entry, "component": -1},
                                      {**entry, "tp2": "../../EEex.tp2"}])
    assert len(notes.taken_out(api._load_notes(project.folder))) == 1
    api.forget_taken_out(project.folder, CHOSEN)                 # half a character is no crash
    data = api._load_notes(project.folder)
    assert data["\ud800"] == 1 and len(data["taken_out"]) == 3
    write(taken_out=[entry] * 10_000)
    assert "more than" in project(CHOSEN)["notes_problem"]


def test_scripts_too_many_to_read_prove_nothing(project, tmp_path, monkeypatch):
    project.put(STICK, "BEGIN ~x~\n")
    project.put("StickLuaFunctions/a.lua", OLD_LUA)
    look = lambda: api.install_run.unfit_copy("", str(tmp_path / "Mods"), STICK)  # noqa: E731
    assert unfit.components(look()) == {0}
    monkeypatch.setattr(api.install_run, "_MAX_SCRIPT_BYTES", 10)
    assert look() is None


# ------------------------------------------------ second review of ADR-0093
@pytest.fixture
def stick(project, tmp_path):
    """StickLuaFunctions with 2.6's addresses in a.lua and 2.7's in b.lua: a good copy."""
    project.put(STICK, "BEGIN ~x~\n")
    project.put("StickLuaFunctions/a.lua", OLD_LUA)
    project.put("StickLuaFunctions/b.lua", NEW_LUA)
    folder = tmp_path / "Mods/StickLuaFunctions"
    return folder, lambda: api.install_run.unfit_copy("", str(tmp_path / "Mods"), STICK)


def test_a_script_too_large_to_read_makes_the_copy_not_read(stick, monkeypatch):
    folder, look = stick
    assert unfit.components(look()) == set()
    monkeypatch.setattr(api.install_run, "_MAX_SOURCE_BYTES", 60)
    assert look() is None


def test_a_script_that_cannot_be_opened_makes_the_copy_not_read(stick, monkeypatch):
    _folder, look = stick
    real = open

    def refused(path, *args, **more):
        if str(path).endswith("b.lua"):
            raise PermissionError(path)
        return real(path, *args, **more)
    monkeypatch.setattr("builtins.open", refused)
    assert look() is None


@pytest.mark.parametrize("folder_too", [False, True])
def test_a_script_behind_a_link_makes_the_copy_not_read(stick, tmp_path, folder_too):
    folder, look = stick
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    os.replace(folder / "b.lua", elsewhere / "b.lua")
    try:
        if folder_too:
            os.symlink(elsewhere, folder / "more", target_is_directory=True)
        else:
            os.symlink(elsewhere / "b.lua", folder / "b.lua")
    except OSError:
        pytest.skip("no links here")
    assert look() is None


def renumbered(project):
    """EEex v0.11's Main, 0, taken out; then the copy is v1.0.0's, where it is 1."""
    project.put(EEEX, "VERSION ~v0.11~\nBEGIN ~Main~\nCOPY ~EEex/loader~ ~.~\n")
    api.take_out(project.folder, project([(EEEX, 0)])["unfit"])
    out, = project([])["taken_out"]
    return out, lambda: project.put(EEEX, EEEX_TP2)


def test_put_back_holds_when_the_number_changes_after(project):
    out, newer = renumbered(project)
    api.put_back(project.folder, [out])
    newer()
    found = project([(EEEX, 1)])
    assert [(i["component"], i["kept"]) for i in found["unfit"]] == [(1, True)]


def test_chosen_by_hand_under_its_new_number_is_put_back(project):
    _out, newer = renumbered(project)
    newer()
    assert project([(EEEX, 1)])["unfit"][0]["kept"]
    api.note_chosen_again(project.folder, [(EEEX, 0)])            # the menu: another component
    assert project([(EEEX, 0)])["taken_out"][0]["back"] == 1
    api.note_chosen_again(project.folder, [(EEEX, 1)])
    api.forget_taken_out(project.folder, [(EEEX, 1)])
    assert project([(EEEX, 1)])["unfit"][0]["kept"]


def test_a_list_with_its_new_number_is_judged_anew(project):
    _out, newer = renumbered(project)
    newer()
    api.forget_taken_out(project.folder, [(EEEX, 1)])
    assert not project([(EEEX, 1)])["unfit"][0]["kept"]


def test_two_components_that_copy_the_loader_are_not_told_apart():
    parts = dict.fromkeys((1, 2), "BEGIN ~x~\nCOPY ~EEex/loader~ ~.~")
    assert unfit.number_now(unfit.Copy(unfit.EEEX, parts), 0) is None


@pytest.mark.parametrize("programs, native", [
    (["BaldursGateII"], True), (["BaldursGate"], True), (["BaldursGateII64"], True), ([], False),
    (["Baldur.exe"], False), (["BaldursGateII", "Baldur.exe"], False)])
def test_no_promise_for_the_native_linux_game(project, tmp_path, programs, native):
    """The game's own Linux program cannot start EEex, whatever its version."""
    for name in programs:
        project.put(name, "", base="BG2EE")
    item, = project(CHOSEN)["unfit"]
    assert ("the native Linux game cannot start it" in item["reason"]) is native
    assert ("or later works" in item["reason"]) is not native
    api.take_out(project.folder, [item])
    project.put("EEex/loader/v2.7.3.0/x.dll", "")
    out, = project([(EEEX, 0)])["taken_out"]
    assert out["fits_now"] is not native and bool(out["note"]) is native


def test_two_spaces_in_a_path_stay_two(project, tmp_path):
    odd = "EEex  old/EEex.tp2"
    os.rename(tmp_path / "Mods/EEex", tmp_path / "Mods/EEex  old")
    chosen = [(odd, 1)]
    # selection.json takes such a path: so must this
    api.save_selection(project.folder, "BG2EE", chosen, {})
    api.take_out(project.folder, project(chosen)["unfit"])
    assert project([])["taken_out"][0]["tp2"] == odd
    assert project(chosen)["unfit"][0]["kept"]


def test_a_yes_to_the_install_is_written_down_as_put_back(project):
    items = project(CHOSEN)["unfit"]
    api.keep_unfit(project.folder, items)
    entry, = notes.taken_out(api._load_notes(project.folder))
    assert entry.key == (EEEX.lower(), 1, "BG2EE") and entry.put_back
    api.forget_taken_out(project.folder, CHOSEN)
    assert project(CHOSEN)["unfit"][0]["kept"]


def test_why_txt_says_what_became_of_it(project):
    """ADR-0086's file, which the diagnostic zip carries: no folder of the player's."""
    def why(chosen):
        plan = api.write_install_plan("BG2EE", chosen, folder=project.folder, order_catalogue=KRION,
                                      data_dir=os.path.join(project.folder, "no"))
        with open(os.path.join(plan["plan_dir"], "why.txt"), encoding="utf-8") as fh:
            text = fh.read()
        assert os.path.dirname(project.folder) not in text
        return next((line.strip() for line in text.splitlines() if "patch 2.7" in line), "")
    assert why([(EEEX, 0)]) == ""
    assert why(CHOSEN).startswith("in the plan; installing it asks you first: ")
    api.take_out(project.folder, project(CHOSEN)["unfit"])
    line = why([(EEEX, 0)])
    assert line.startswith("taken out by this program: EEex #1, v1.0.0 [BG2EE]: ") and "Source: " in line
    api.put_back(project.folder, project([(EEEX, 0)])["taken_out"])
    assert why(CHOSEN).startswith("kept by your choice: ")
