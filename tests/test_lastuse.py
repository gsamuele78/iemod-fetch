"""
What the wizard says of a project it opens (ADR-0098): what is in it, which
version last used it, what changed since; and a new start that forgets the game
folders too. Nothing is ever deleted (ADR-0007).
"""
import json
import os
import subprocess
import sys

import pytest

from iemod_fetch import __version__, api, gamelock, lastuse
from iemod_fetch.errors import ConfigError
from test_gamedir import chitin_with


@pytest.fixture(autouse=True)
def nothing_running(monkeypatch):
    monkeypatch.setattr(gamelock, "running_executables", list)


def patched(game, level):
    (game / "chitin.key").write_bytes(chitin_with([], [f"data/PATCH{level}.bif"]))


@pytest.fixture
def project(tmp_path):
    folder, one, two = tmp_path / "project", tmp_path / "bgee", tmp_path / "bg2ee"
    for game in (one, two):
        game.mkdir()
        patched(game, 26)
    folder.mkdir()
    api.save_project(str(folder), "EET", str(one), str(two), ["it_IT"])
    api.save_selection(str(folder), "EET", [("ub/setup-ub.tp2", 0), ("ub/setup-ub.tp2", 1),
                                            ("tweaks/setup-tweaks.tp2", 3)], {})
    return folder


def look(folder):
    return api.project_look(str(folder))


def test_what_is_in_it_is_said(project):
    os.utime(project / "selection.json", (1_700_000_000, 1_700_000_000))
    before = sorted(os.listdir(project))
    seen = look(project)
    assert (seen["choices"], seen["mods"], seen["components"]) == (True, 2, 3)
    assert seen["when"] in ("2023-11-14", "2023-11-15") and seen["game"] == "EET"
    assert set(seen["folders"]) == {"BGEE", "EET"} and seen["missing"] == []
    # a project of 4.5.0: no version is written, and it is another one
    assert seen["version"] is None and seen["other_version"]
    assert sorted(os.listdir(project)) == before


def test_a_new_project_has_nothing_to_ask_about(tmp_path):
    seen = look(tmp_path)
    assert not seen["choices"] and os.listdir(tmp_path) == []
    api.save_project(str(tmp_path), "EET", "/none/a", "/none/b")
    assert not look(tmp_path)["choices"]                       # folders alone are no choice


def test_the_version_is_remembered_and_the_ini_is_not_written(project, monkeypatch):
    ini = project / api.PROJECT_FILE
    ini.write_text("# mine\n" + ini.read_text())
    before = ini.read_bytes()
    api.project_used(str(project))
    seen = look(project)
    assert seen["version"] == __version__ and not seen["other_version"]
    assert ini.read_bytes() == before
    monkeypatch.setattr(api, "__version__", "99.0")
    assert look(project)["other_version"] and look(project)["version"] == __version__


def test_a_game_that_changed_or_went_since_is_said(project, tmp_path):
    api.project_used(str(project))
    assert look(project)["patches"] == []
    patched(tmp_path / "bg2ee", 27)
    os.rename(tmp_path / "bgee", tmp_path / "elsewhere")
    seen = look(project)
    assert seen["patches"] == [["EET", "2.6", "2.7"]] and seen["missing"] == ["BGEE"]


def test_a_patch_that_was_not_written_is_not_said_to_have_changed(project):
    """A project of before: what the game was then is not known."""
    assert look(project)["patches"] == []


def test_the_day_is_the_choices_not_that_of_a_later_file(project):
    os.utime(project / "selection.json", (1_700_000_000, 1_700_000_000))
    (project / "install-order.txt").write_text("")
    assert look(project)["when"].startswith("2023-11")


def test_mods_in_the_game_and_an_install_that_stopped_are_said(project, tmp_path, monkeypatch):
    (tmp_path / "bg2ee" / "WeiDU.log").write_text("~UB/SETUP-UB.TP2~ #0 #0 // x\n")
    monkeypatch.setattr(api, "install_progress", lambda *_a: {"state": "partial", "done": 1, "total": 3})
    monkeypatch.setattr(api.startover, "at_work", lambda: "weidu")
    seen = look(project)
    assert seen["installed"] == {"EET": 1} and seen["unfinished"] == [1, 3]
    assert seen["at_work"] == "weidu"


@pytest.mark.parametrize("text", [
    b"{", b"[]", b'{"version": 7, "patches": []}', b'{"version": "' + b"9" * 5000 + b'"}', b"\xff",
    b'{"version": "a\\nb", "patches": {"EET": {"x": 1}}}', b"[" * 60_000])
def test_a_state_not_readable_says_nothing(project, text):
    (project / lastuse.FILE).write_bytes(text)
    assert lastuse.load(str(project)) == {"version": None, "patches": {}}
    assert look(project)["other_version"]


def test_a_selection_not_readable_is_still_a_choice(project):
    (project / "selection.json").write_text("{")
    seen = look(project)
    assert seen["choices"] and seen["mods"] is None and seen["components"] is None


# ------------------------------------------------------------- the folders forgotten too
def test_started_over_the_game_folders_go_too_when_asked(project):
    ini = project / api.PROJECT_FILE
    before = ini.read_bytes()
    done = api.start_over(str(project), forget_games=True)
    now = api.load_project(str(project))
    assert done["forgot"] and now["bgee_dir"] is None and now["bg2ee_dir"] is None
    assert now["game"] == "EET" and now["language_preference"] == ["it_IT"]
    aside = done["aside"]
    assert sorted(os.listdir(aside)) == [api.PROJECT_FILE, "selection.json"]
    with open(os.path.join(aside, api.PROJECT_FILE), "rb") as fh:
        assert fh.read() == before                          # the paths are not lost


def test_they_stay_unless_asked(project):
    done = api.start_over(str(project))
    assert not done.get("forgot") and api.load_project(str(project))["bg2ee_dir"]


def test_with_nothing_chosen_the_folders_alone_can_be_forgotten(project):
    (project / "selection.json").unlink()
    done = api.start_over(str(project), forget_games=True)
    assert os.listdir(done["aside"]) == [api.PROJECT_FILE]
    assert api.load_project(str(project))["bgee_dir"] is None


def test_when_nothing_can_be_moved_the_folders_are_not_forgotten(project, monkeypatch):
    before = (project / api.PROJECT_FILE).read_bytes()
    monkeypatch.setattr(api.startover.atomic, "rename",
                        lambda *_a: (_ for _ in ()).throw(OSError("in use")))
    with pytest.raises(ConfigError, match="nothing changed"):
        api.start_over(str(project), forget_games=True)
    assert (project / api.PROJECT_FILE).read_bytes() == before
    assert (project / "selection.json").is_file()


# ------------------------------------------------------------------- another window
def test_a_project_is_held_by_one_window(project, tmp_path):
    held = api.hold_project(str(project))
    assert held is not None and api.hold_project(str(tmp_path)) is not None    # another project
    code = ("import sys; from iemod_fetch import lastuse; "
            "print(lastuse.hold(sys.argv[1], sys.argv[2]) is None)")
    where = os.path.join(api.log_folder(), "open")

    def other():
        return subprocess.run([sys.executable, "-c", code, str(project), where], text=True,
                              capture_output=True, check=True).stdout.strip()
    assert other() == "True"
    held.release()
    assert other() == "False"
    assert not [name for name in os.listdir(project) if name.endswith(".lock")]


def test_where_no_lock_can_be_made_it_is_as_alone(project, tmp_path):
    (tmp_path / "file").write_text("")
    assert lastuse.hold(str(project), str(tmp_path / "file" / "x")) is not None


def test_the_state_goes_nowhere_else(project):
    """Not in the ini, not moved aside, and not a name a preset may take."""
    api.project_used(str(project))
    assert json.loads((project / lastuse.FILE).read_text())["patches"] == {"BGEE": "2.6", "EET": "2.6"}
    api.start_over(str(project))
    assert (project / lastuse.FILE).is_file()
