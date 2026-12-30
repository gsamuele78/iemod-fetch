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
    assert unfit.components(unfit.EEEX, parts, loader, []) == found


@pytest.mark.parametrize("scripts, found", [
    ([OLD_LUA], {0}), ([NEW_LUA], set()), (["x = 0x14\n"], set()), ([], set()),
    ([OLD_LUA, "-- for 2.7\nST_RegisterEngineAddress(1, 2)\n"], set())])
def test_fixed_addresses_of_the_games_program(scripts, found):
    assert unfit.components("stickluafunctions.tp2", {0: ""}, [], scripts) == found


def test_no_other_mod_is_looked_at():
    assert unfit.components("other.tp2", {0: ""}, ["v2.6.6.0"], [OLD_LUA]) == set()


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
    data = {"schema_version": 1, "taken_out": [{"tp2": "a", "component": 1, "source": "x\n" * 999}]}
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
    assert line.startswith("warning: ") and "v1.1.0 or later works" in line
    assert warned(tmp_path) == []                         # no game named: nothing to say


def test_a_tp2_with_no_component_has_none():
    assert tp2.component_texts("BACKUP ~a~\nAUTHOR ~b~\n") == []
    assert tp2.component_texts("") == [] and tp2.parse_components("BACKUP ~a~") == []


def test_the_loader_is_found_with_windows_slashes():
    """EEex v0.9.0 to v0.9.3 write it so."""
    parts = {0: "BEGIN ~EEex~\n\tCOPY ~EEex\\loader~ ~.~ IF_EXISTS\n"}
    assert unfit.components(unfit.EEEX, parts, ["LuaBindings-v2.6.6.0.dll"], []) == {0}
