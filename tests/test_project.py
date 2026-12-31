"""
The wizard's first phase without a window (M3, GUI-AUDIT item 15): checking
game folders as WeiDU's GAME_IS sees them, and the project file the GUI saves
and the command line reads.
"""
import json
import os

import pytest

from iemod_fetch import api, gamedir, install_run, results
from iemod_fetch.config import load_config, read_section, write_values
from iemod_fetch.errors import ConfigError
from test_gamedir import game


def bgee(tmp_path, sod=True):
    return game(tmp_path, "bgee", override=["oh1000.are"],
                files=["lang/en_US/dialog.tlk", *(["movies/sodcin05.wbm"] if sod else [])])


def bg2ee(tmp_path):
    return game(tmp_path, "bg2ee", override=["oh6000.are"], files=["lang/en_US/dialog.tlk"])


# ------------------------------------------------------------ the folders
def test_eet_needs_a_bgee_with_sod_and_a_clean_bg2ee(tmp_path):
    result = api.check_game_folders("EET", bgee(tmp_path), bg2ee(tmp_path))
    assert result["ok"] and result["games"] == {"bgee": "BGEE", "bg2ee": "BG2EE"}
    assert result["sod"] == "merged"


def begun(tmp_path, folders, log=1, eet=True, more="", record=None, results=(), core=True):
    """The games as an install of this project left them, and its records."""
    plan = tmp_path / "project" / "install-plan"
    plan.mkdir(parents=True, exist_ok=True)
    (plan / "WeiDU.log").write_text("~EET/EET.TP2~ #0 #0 // x\n" + "".join(
        f"~a\\A.TP2~ #0 #{n} // x\n" for n in range(9)))
    (plan / "run.json").write_text(record if record is not None else json.dumps(
        {"batches": [{"batch": ["old.tp2 #3"]}], "games": [{"folder": f} for f in folders]}))
    (plan / "results.json").write_text(json.dumps({"components": list(results)}))
    two = folders[-1]
    with open(os.path.join(two, "WeiDU.log"), "w", encoding="utf-8") as fh:
        fh.write("~EET\\EET.TP2~ #0 #0 // x\n" if eet and core else "")
        fh.writelines(f"~A/A.TP2~ #0 #{n} // x\n" for n in range(log))
        fh.write(more)
    if eet:
        open(os.path.join(two, "override", "EET.flag"), "w").close()
    return str(tmp_path / "project")


both = pytest.mark.parametrize("eet", [True, False])


@both
def test_the_games_this_projects_install_was_begun_in_are_let_through(tmp_path, eet):
    """Closed half-way, or ended: opened again, the first page refused them, and
    the installation page, the one that goes on or saves the report, was past it."""
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    project = begun(tmp_path, [one, two], eet=eet)
    result = api.check_game_folders("EET", one, two, project)
    assert result["ok"] and result["begun"], result["problems"]
    assert any("this project's own installation" in note for note in result["notes"])
    # a resume of 4.5.0 recorded the second game alone
    project = begun(tmp_path, [two], eet=eet)
    assert api.check_game_folders("EET", one, two + os.sep, project)["ok"]
    # what the last run did counts, though another choice was planned since
    for n, more in enumerate(("~OLD/OLD.TP2~ #0 #3 // x\n", "~B/B.TP2~ #0 #1 // x\n")):
        project = begun(tmp_path, [one, two], eet=eet, more=more, results=[
            {"tp2": "b.tp2", "component": 1, "note": ""}] if n else ())
        assert api.check_game_folders("EET", one, two, project)["ok"], more


@both
def test_the_games_folder_is_the_same_by_another_name(tmp_path, eet):
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    project = begun(tmp_path, [one, two], eet=eet)
    try:
        (tmp_path / "link").symlink_to(two, target_is_directory=True)
    except OSError:
        pytest.skip("no right to make a link here")
    assert api.check_game_folders("EET", one, str(tmp_path / "link"), project)["ok"]
    capitals = os.path.join(os.path.dirname(two), os.path.basename(two).upper())
    if os.path.isdir(capitals):                         # Windows, macOS
        assert api.check_game_folders("EET", one, capitals, project)["ok"]


@both
def test_one_component_more_in_the_game_is_somebody_elses(tmp_path, eet):
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    by_hand = "~HAND/HAND.TP2~ #0 #7 // x\n"
    unplanned = [{"tp2": "hand.tp2", "component": 7, "note": results.UNPLANNED}]
    for found in ((), unplanned):
        project = begun(tmp_path, [one, two], eet=eet, more=by_hand, results=found)
        (problem,) = api.check_game_folders("EET", one, two, project)["problems"]
        assert "hand/hand.tp2 #7 is not of it" in problem and "Restore a backup..." in problem


@both
@pytest.mark.parametrize("record", ["{", "[]", "{}", '{"games": 3}', None])
def test_without_a_record_it_is_refused_and_what_to_do_is_said(tmp_path, eet, record):
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    project = begun(tmp_path, [one, two], eet=eet, record=record)
    if record is None:
        os.remove(os.path.join(project, "install-plan", "run.json"))
    (problem,) = api.check_game_folders("EET", one, two, project)["problems"]
    assert "run.json" in problem and "missing or cannot be read" in problem
    assert "Restore a backup..." in problem


@both
def test_a_folder_renamed_half_way_is_told_to_be_named_back(tmp_path, eet):
    """It sent to the backup, which is beside the old name and not found either; with
    its name back all goes on (the trial of 4.6.0)."""
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    project = begun(tmp_path, [one, two], eet=eet)
    os.rename(two, two + " old")
    (problem,) = api.check_game_folders("EET", one, two + " old", project)["problems"]
    assert f"this project installed in {two}, which is not there now" in problem
    assert "put it back there under that name" in problem and "backup" not in problem
    # with something else in it, it is another game; nor is one when the first is still there
    begun(tmp_path, [one, two + " old"], eet=eet, more="~HAND/HAND.TP2~ #0 #7 // x\n",
          record=json.dumps({"folders": [one, two]}))
    (problem,) = api.check_game_folders("EET", one, two + " old", project)["problems"]
    assert "under that name" not in problem and "Restore a backup..." in problem
    os.mkdir(two)
    begun(tmp_path, [one, two + " old"], eet=eet, record=json.dumps({"folders": [one, two]}))
    (problem,) = api.check_game_folders("EET", one, two + " old", project)["problems"]
    assert "under that name" not in problem


@pytest.mark.parametrize("log", ["gone", "empty", "without EET"])
def test_a_half_copy_whose_log_is_gone_is_not_told_to_be_put_back(tmp_path, log):
    """Nothing in its log was somebody else's, for there was nothing (review of #264)."""
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    project = begun(tmp_path, [one, two], core=False, log=int(log == "without EET"))
    os.rename(two, two + " old")
    if log == "gone":
        os.remove(os.path.join(two + " old", "WeiDU.log"))
    (problem,) = api.check_game_folders("EET", one, two + " old", project)["problems"]
    assert "under that name" not in problem and "Restore a backup..." in problem


@both
@pytest.mark.parametrize("ran_in,told", [("WeiDU-BGEE.log", False), ("WeiDU.log", True), (None, False)])
def test_only_bg2ees_own_old_folder_is_told(tmp_path, eet, ran_in, told):
    """The last run was in BG:EE alone, renamed since: BG2:EE does not go there (review of #264)."""
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    was = str(tmp_path / "was")
    project = begun(tmp_path, [two], eet=eet, record=json.dumps(
        {"games": [{"folder": was, **({"log": ran_in} if ran_in else {})}]}))
    (problem,) = api.check_game_folders("EET", one, two, project)["problems"]
    assert ("under that name" in problem) == told and ("Restore a backup..." in problem) != told


@both
def test_mods_of_anything_else_are_refused_as_before(tmp_path, eet):
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    begun(tmp_path, [one, two], eet=eet)
    for project in (None, str(tmp_path)):               # none; one that installed nothing
        (problem,) = api.check_game_folders("EET", one, two, project)["problems"]
        assert "clean BG2:EE" in problem and "Restore" not in problem
    other = begun(tmp_path / "b", [one, one], eet=False)
    os.remove(os.path.join(one, "WeiDU.log"))
    assert not api.check_game_folders("EET", one, two, other)["ok"]             # elsewhere
    # EET where BG:EE goes is no BG:EE, whoever made it
    project = begun(tmp_path, [one, two])
    assert not api.check_game_folders("EET", two, two, project)["ok"]


def test_eet_without_its_core_in_the_log_is_refused(tmp_path):
    """A WeiDU.log deleted by hand: the core would be installed over itself."""
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    for log in (0, 2):                                  # no component at all; not that one
        project = begun(tmp_path, [one, two], log=log, core=False)
        (problem,) = api.check_game_folders("EET", one, two, project)["problems"]
        assert "does not list EET itself" in problem and "Restore a backup..." in problem


def test_eet_where_bgee_goes_is_no_bgee_though_the_project_made_it(tmp_path):
    two = bg2ee(tmp_path)
    begun(tmp_path, [two])
    clean = bg2ee(tmp_path / "b")
    problems = gamedir.verify_eet(two, clean, {"dlcmerger"}, begun=True).problems
    assert any("is already EET" in problem for problem in problems)


@both
def test_another_number_of_our_mod_is_not_ours(tmp_path, eet):
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    project = begun(tmp_path, [one, two], eet=eet, more="~A/A.TP2~ #0 #99 // x\n")
    (problem,) = api.check_game_folders("EET", one, two, project)["problems"]
    assert "a/a.tp2 #99 is not of it" in problem


@both
def test_what_the_runs_before_the_last_put_in_is_ours(tmp_path, eet):
    """Two resumes on, run.json and results.json are of the last alone."""
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    project = begun(tmp_path, [one, two], eet=eet, more="~FIRST/FIRST.TP2~ #0 #5 // x\n",
                    record=json.dumps({"batches": [{"batch": ["late.tp2 #1"]}],
                                       "before": ["first.tp2 #5"], "folders": [one, two]}))
    assert api.check_game_folders("EET", one, two, project)["ok"]
    plan = os.path.join(project, "install-plan")
    assert install_run._put_in_before(plan, [one, two]) == ["first.tp2 #5", "late.tp2 #1"]
    assert install_run._put_in_before(plan, [one]) == []               # other games


def test_an_install_that_stopped_in_bgee_leaves_a_clean_bg2ee(tmp_path):
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    project = begun(tmp_path, [two, one], eet=False)    # its log is BG:EE's
    result = api.check_game_folders("EET", one, two, project)
    assert result["ok"] and not result["begun"]


def test_the_same_games_restored_are_clean_and_nothing_is_said(tmp_path):
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    project = begun(tmp_path, [one, two], log=0, eet=False)
    result = api.check_game_folders("EET", one, two, project)
    assert result["ok"] and not result["begun"]


def test_folders_not_chosen_are_named_not_called_missing(tmp_path):
    result = api.check_game_folders("EET", None, bg2ee(tmp_path))
    assert not result["ok"] and result["problems"] == ["BGEE_DIR: no folder chosen"]


def test_the_folders_swapped_are_refused(tmp_path):
    result = api.check_game_folders("EET", bg2ee(tmp_path), bgee(tmp_path))
    assert not result["ok"]
    assert any("is BG2EE, not BGEE" in p for p in result["problems"])


def test_sod_as_a_dlc_archive_is_a_note_at_this_phase(tmp_path):
    folder = game(tmp_path, "bgee", override=["oh1000.are"], files=["sod-dlc.zip"])
    result = api.check_game_folders("EET", folder, bg2ee(tmp_path))
    assert result["ok"] and result["sod"] == "dlc"
    assert "DlcMerger #1 will be needed first" in result["notes"][0]


@pytest.mark.parametrize("name, make, other", [("BGEE", bgee, bg2ee), ("BG2EE", bg2ee, bgee)])
def test_one_game_needs_one_folder_of_that_game(tmp_path, name, make, other):
    right = make(tmp_path)
    args = (right, None) if name == "BGEE" else (None, right)
    assert api.check_game_folders(name, *args)["ok"]
    wrong = other(tmp_path / "x")
    args = (wrong, None) if name == "BGEE" else (None, wrong)
    assert not api.check_game_folders(name, *args)["ok"]


def test_a_folder_without_chitin_key_is_not_a_game(tmp_path):
    result = api.check_game_folders("BG2EE", None, str(tmp_path))
    assert result["problems"] == [f"BG2EE_DIR {tmp_path} has no chitin.key: not a game folder"]


def test_an_eet_folder_is_not_a_bg2ee(tmp_path):
    folder = game(tmp_path, "eet", override=["oh6000.are", "EET.flag"])
    assert "is EET" in api.check_game_folders("BG2EE", None, folder)["problems"][0]


# ------------------------------------------------------------ the project
def test_a_saved_project_is_what_the_cli_reads(tmp_path):
    first, second = bgee(tmp_path), bg2ee(tmp_path)
    path = api.save_project(str(tmp_path), "EET", first, second, ["it_IT", "en_US"])
    assert path == str(tmp_path / "iemod-fetch.ini")
    values = load_config(explicit=path).values
    assert values == {"bgee_dir": first, "bg2ee_dir": second,
                      "language_preference": "it_IT,en_US"}
    assert api.load_project(str(tmp_path)) == {
        "path": path, "game": "EET", "bgee_dir": first, "bg2ee_dir": second,
        "language_preference": ["it_IT", "en_US"], "target": None, "problem": None,
        "game_language": None}


def test_saving_keeps_the_rest_of_the_file_and_drops_an_unused_folder(tmp_path):
    ini = tmp_path / "iemod-fetch.ini"
    ini.write_text("[iemod-fetch]\nworkers = 3\nbgee_dir = /old\n\n[other]\nx = 1\n")
    api.save_project(str(tmp_path), "BG2EE", "/ignored", "/games/bg2ee", ["en_US"])
    values = load_config(explicit=str(ini)).values
    assert values == {"workers": 3, "bg2ee_dir": "/games/bg2ee", "language_preference": "en_US"}
    assert read_section(str(ini), "other") == {"x": "1"}
    assert api.load_project(str(tmp_path))["game"] == "BG2EE"


def test_an_empty_project_folder_loads_as_nothing_chosen(tmp_path):
    assert api.load_project(str(tmp_path))["game"] is None


def test_a_bad_game_or_language_is_refused(tmp_path):
    with pytest.raises(ConfigError, match="unknown game"):
        api.save_project(str(tmp_path), "IWD", None, None)
    with pytest.raises(ConfigError, match="unknown language"):
        api.save_project(str(tmp_path), "EET", None, None, ["klingon"])
    assert not (tmp_path / "iemod-fetch.ini").exists()


def test_only_known_options_are_written(tmp_path):
    with pytest.raises(ConfigError, match="unknown option"):
        write_values(str(tmp_path / "x.ini"), {"not_an_option": 1})


def test_languages_name_every_code_the_preference_accepts():
    codes = [language["code"] for language in api.languages()]
    assert "it_IT" in codes and "en_US" in codes and len(codes) == len(set(codes))


def test_the_gui_contract_forbids_every_module_but_the_api():
    """.importlinter lists the modules the GUI may not import; a new module
    must be added there, or the GUI could reach past the api unnoticed."""
    root = os.path.join(os.path.dirname(__file__), os.pardir)
    with open(os.path.join(root, ".importlinter"), encoding="utf-8") as fh:
        text = fh.read()
    section = text.split("[importlinter:contract:gui-only-through-api]")[1]
    listed = {line.strip() for line in section.splitlines()
              if line.strip().startswith("iemod_fetch.")}
    modules = {f"iemod_fetch.{name[:-3]}" for name in os.listdir(os.path.join(root, "iemod_fetch"))
               if name.endswith(".py") and name not in ("__init__.py", "__main__.py", "api.py")}
    assert listed == modules


# ------------------------------------------------- review follow-ups (#31)
@pytest.mark.parametrize("text", [
    "[iemod-fetch]\nworkers = many\n",
    "[iemod-fetch]\nlanguage_preference = klingon\n",
    "no section header\n",
    "[iemod-fetch]\nbgee_dir = C:/100%BG\n",
])
def test_an_unreadable_project_file_is_a_problem_not_a_crash(tmp_path, text):
    (tmp_path / "iemod-fetch.ini").write_text(text)
    project = api.load_project(str(tmp_path))
    assert project["problem"] and project["game"] is None


def test_a_foreign_gui_section_with_a_percent_is_ignored(tmp_path):
    (tmp_path / "iemod-fetch.ini").write_text("[iemod-fetch-gui]\ngame = 50%\n")
    assert read_section(str(tmp_path / "iemod-fetch.ini"), "iemod-fetch-gui") == {}


def test_a_path_with_a_percent_is_saved_and_read_back_by_the_cli(tmp_path):
    path = api.save_project(str(tmp_path), "BGEE", "C:/Games/100%BG", None)
    assert "100%%BG" in (tmp_path / "iemod-fetch.ini").read_text()
    assert load_config(explicit=path).values["bgee_dir"] == "C:/Games/100%BG"
    assert api.load_project(str(tmp_path))["bgee_dir"] == "C:/Games/100%BG"


def test_the_hyphenated_spelling_the_cli_accepts_is_replaced_too(tmp_path):
    ini = tmp_path / "iemod-fetch.ini"
    ini.write_text("[iemod-fetch]\nbgee-dir = C:/old\n")
    api.save_project(str(tmp_path), "BG2EE", None, "C:/bg2")
    assert load_config(explicit=str(ini)).values == {"bg2ee_dir": "C:/bg2"}


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_saving_keeps_the_files_permissions(tmp_path):
    ini = tmp_path / "iemod-fetch.ini"
    ini.write_text("[iemod-fetch]\n")
    os.chmod(ini, 0o400)          # read-only for its owner: not what mkstemp would give
    api.save_project(str(tmp_path), "EET", None, None)
    assert oct(os.stat(ini).st_mode & 0o777) == "0o400"
    (tmp_path / "new").mkdir()
    api.save_project(str(tmp_path / "new"), "EET", None, None)    # a new file: owner only
    assert os.stat(tmp_path / "new" / "iemod-fetch.ini").st_mode & 0o077 == 0
