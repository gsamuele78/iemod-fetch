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


# -------------------------------------------------------- the review of ADR-0098
def everything(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes()
            for path in folder.rglob("*") if path.is_file()}


def copies(project):
    """The game folders' lines, wherever in the project they are written."""
    return [name for name, data in everything(project).items() if b"bgee_dir" in data and b"# mine" in data]


@pytest.fixture
def commented(project):
    (project / "decisions.json").write_text("{}")
    ini = project / api.PROJECT_FILE
    ini.write_bytes(b"# mine\n" + ini.read_bytes())
    return project


def test_a_disk_that_is_full_at_the_copy_changes_nothing(commented, monkeypatch):
    before = everything(commented)

    def full(_fd):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(api.os, "fsync", full)
    with pytest.raises(ConfigError, match="nothing changed.*No space left"):
        api.start_over(str(commented), forget_games=True)
    assert everything(commented) == before
    assert not [name for name in os.listdir(commented) if name.startswith("before-")]


def test_a_copy_that_is_not_what_was_written_changes_nothing(commented, monkeypatch):
    before = everything(commented)
    real = open

    class Short:
        def __init__(self, path):
            self.fh = real(path, "xb")

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            self.fh.close()

        def write(self, data):
            self.fh.write(data[:5])

        def __getattr__(self, name):
            return getattr(self.fh, name)
    monkeypatch.setattr("builtins.open", lambda path, mode="r", *a, **k:
                        Short(path) if mode == "xb" else real(path, mode, *a, **k))
    with pytest.raises(ConfigError, match="nothing changed.*not what was written"):
        api.start_over(str(commented), forget_games=True)
    monkeypatch.undo()
    assert everything(commented) == before


@pytest.mark.parametrize("step", range(5))
def test_killed_at_any_step_the_folders_are_written_somewhere(commented, step):
    """A process that ends there and then, before its nth change on the disk."""
    code = f"""
import os, sys
from iemod_fetch import api, atomic, gamelock
gamelock.running_executables = list
left = [{step}]
def cut(real):
    def call(*args, **more):
        if left[0] == 0:
            os._exit(9)
        left[0] -= 1
        return real(*args, **more)
    return call
api._config.write_values, api._keep_copy = cut(api._config.write_values), cut(api._keep_copy)
atomic.rename, os.fsync = cut(atomic.rename), cut(os.fsync)
api.start_over(sys.argv[1], forget_games=True)
"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    done = subprocess.run([sys.executable, "-c", code, str(commented)], check=False, capture_output=True,
                   env={**os.environ, "PYTHONPATH": os.pathsep.join(
                       (os.environ["PYTHONPATH"], root))})
    assert done.returncode == 9                         # it was killed: the step is there
    assert copies(commented)
    assert [n for n in everything(commented) if n.endswith("selection.json")]
    seen = look(commented)                              # and it is said where they are
    assert any(seen["folders"].values()) or (seen["folders_in"] or "").endswith(api.PROJECT_FILE)


def test_an_ini_that_could_not_be_written_is_not_said_to_be_lost(commented, monkeypatch):
    before = everything(commented)

    def full(*_args, **_more):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(api._config, "write_text", full)
    monkeypatch.setattr(api, "write_text", full)
    with pytest.raises(ConfigError) as said:
        api.start_over(str(commented), forget_games=True)
    assert "nothing changed" in str(said.value) and "put back" not in str(said.value)
    assert everything(commented) == before


def test_the_newest_copy_that_has_the_folders_is_named(project):
    api.save_project(str(project), "EET", None, None)
    for day, holds in (("20260101", b"[iemod-fetch]\nbg2ee_dir = /old\n"),
                       ("20260301", b"[iemod-fetch]\nbgee-dir = /games/bgee\n"),
                       ("20260401", b"[iemod-fetch]\nbgee_dir =\n"), ("20260402", b"\xff\xfe\x00"),
                       ("20260403", b"bgee_dir = /cut short"), ("20260404", None)):
        aside = project / f"before-start-over-{day}T000000"
        aside.mkdir()
        if holds is not None:
            (aside / api.PROJECT_FILE).write_bytes(holds)
    assert "20260301" in look(project)["folders_in"]
    api.save_project(str(project), "EET", "/games/new", None)
    assert look(project)["folders_in"] is None              # there are folders: nothing to say


def test_forgotten_twice_the_first_copy_is_named(commented):
    first = api.start_over(str(commented), forget_games=True)["aside"]
    api.save_selection(str(commented), "EET", [("ub/setup-ub.tp2", 0)], {})
    second = api.start_over(str(commented), forget_games=True)["aside"]
    assert second and look(commented)["folders_in"] == os.path.join(first, api.PROJECT_FILE)


def test_no_copy_has_the_folders_nothing_is_said(tmp_path):
    api.save_project(str(tmp_path), "EET", None, None)
    (tmp_path / "before-start-over-20260101T000000").mkdir()
    (tmp_path / "before-start-over-20260101T000000" / api.PROJECT_FILE).write_text("")
    assert look(tmp_path)["folders_in"] is None



def test_a_move_that_fails_leaves_no_copy_behind(commented, monkeypatch):
    before = everything(commented)
    monkeypatch.setattr(api.startover.atomic, "rename",
                        lambda *_a: (_ for _ in ()).throw(OSError("in use")))
    with pytest.raises(ConfigError, match="nothing changed"):
        api.start_over(str(commented), forget_games=True)
    assert everything(commented) == before
    assert not [name for name in os.listdir(commented) if name.startswith("before-")]


def test_an_ini_that_cannot_be_put_back_names_the_folders(commented, monkeypatch):
    monkeypatch.setattr(api.startover.atomic, "rename",
                        lambda *_a: (_ for _ in ()).throw(OSError("in use")))
    monkeypatch.setattr(api, "write_text", lambda *_a, **_k: (_ for _ in ()).throw(OSError("read-only")))
    with pytest.raises(ConfigError, match="in use.*bgee_dir = .*bg2ee_dir = "):
        api.start_over(str(commented), forget_games=True)
    assert copies(commented)


def test_what_could_not_be_moved_back_is_not_named_and_the_folders_are(commented, monkeypatch):
    """The order's file is stuck in its new place: its line stays out, the games' come back."""
    (commented / "install-order.txt").write_text("")
    api._config.write_values(str(commented / api.PROJECT_FILE), {"sorting_order": "install-order.txt"})
    real = api.startover.atomic.rename
    done = []

    def rename(source, target):
        if done and (len(done) > 1 or "decisions" in source or "before-" in source):
            raise OSError("in use")
        done.append(source)
        return real(source, target)
    (commented / "decisions.json").write_text("{}")
    (commented / "selection.json").unlink()
    monkeypatch.setattr(api.startover.atomic, "rename", rename)
    with pytest.raises(ConfigError, match="half-way"):
        api.start_over(str(commented), forget_games=True)
    lines = api._ini_lines(str(commented / api.PROJECT_FILE))
    assert "sorting_order" not in lines and lines["bgee_dir"] and lines["bg2ee_dir"]


def test_a_restore_that_stopped_is_said_and_keeps_the_folders(project, tmp_path, monkeypatch):
    monkeypatch.setattr(api, "half_restored", lambda folders, *_a: [f for f in folders if "bg2ee" in f])
    assert look(project)["half_restored"] == ["EET"]
    assert api.start_over_look(str(project))["half_restored"] == ["EET"]
    before = everything(project)
    with pytest.raises(ConfigError, match="nothing changed.*finish it first"):
        api.start_over(str(project), forget_games=True)
    assert everything(project) == before
    (project / "selection.json").unlink()
    assert look(project)["half_restored"] == ["EET"]               # though nothing is chosen
    api.start_over(str(project))                                    # the folders stay: it can


def test_the_patch_of_the_choices_stays_until_they_are_made_again(project, tmp_path):
    api.project_used(str(project))
    patched(tmp_path / "bg2ee", 27)
    api.project_used(str(project))
    assert look(project)["patches"] == [["EET", "2.6", "2.7"]]
    os.rename(tmp_path / "bg2ee", tmp_path / "unplugged")
    api.project_used(str(project), chosen_now=True)                 # not there: still known
    os.rename(tmp_path / "unplugged", tmp_path / "bg2ee")
    assert look(project)["patches"] == [["EET", "2.6", "2.7"]]
    api.project_used(str(project), chosen_now=True)
    assert look(project)["patches"] == []


def test_a_new_start_forgets_the_patch_of_the_old_choices(project):
    api.project_used(str(project))
    api.start_over(str(project))
    assert lastuse.load(str(project)) == {"version": __version__, "patches": {}}


def test_an_install_that_ended_did_not_stop_half_way(project, monkeypatch):
    monkeypatch.setattr(api, "install_progress", lambda *_a: {"state": "finished", "done": 3, "total": 3})
    assert look(project)["unfinished"] is None


def test_a_folder_never_given_is_not_missing(tmp_path):
    api.save_project(str(tmp_path), "EET", None, None)
    assert look(tmp_path)["missing"] == []


def test_a_project_reached_by_a_link_is_the_same(project, tmp_path):
    try:
        os.symlink(project, tmp_path / "link", target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    held = api.hold_project(str(project))
    assert held is not None and api.hold_project(str(tmp_path / "link")) is None
    held.release()
