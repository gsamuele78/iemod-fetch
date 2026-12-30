"""A project taken back to its beginning (ADR-0078): what stays, what is moved
aside and never deleted, all of it or nothing."""
import os
from pathlib import Path

import pytest

from iemod_fetch import api, gamelock, startover
from iemod_fetch.errors import ConfigError


@pytest.fixture(autouse=True)
def nothing_running(monkeypatch):
    monkeypatch.setattr(gamelock, "running_executables", list)


FILES = ("selection.json", "install-order.txt", "decisions.json", "install-answers.json",
         "install-plan/WeiDU.log", "install-plan/output.log")
KEPT = ("iemod-fetch.ini", "my-preset.json", "mods.json", "Mods/ub/setup-ub.tp2")


@pytest.fixture
def project(tmp_path):
    folder, one, two = tmp_path / "project", tmp_path / "bgee", tmp_path / "bg2ee"
    for game in (one, two):
        game.mkdir()
        (game / "chitin.key").write_text("")
    (two / "WeiDU.log").write_text("~EET/EET.TP2~ #0 #0 // core\n~UB/UB.TP2~ #0 #1 // x\n")
    folder.mkdir()
    api.save_project(str(folder), "EET", str(one), str(two), ["it_IT"])
    for name in (*FILES, *KEPT[1:]):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(f"{name} as it was")
    return folder


def files(folder):
    return {str(p.relative_to(folder)).replace(os.sep, "/"): p.read_text()
            for p in Path(folder).rglob("*") if p.is_file()}


def test_what_it_would_do_is_told_and_nothing_changes(project):
    before = files(project)
    what = api.start_over_look(str(project))
    assert list(what["reset"]) == ["selection.json", "install-order.txt", "decisions.json",
                                   "install-answers.json", "install-plan"]
    assert what["installed"] == {"EET": 2}
    mods = what["mods"]
    assert mods["there"] and mods["bytes"] == len("Mods/ub/setup-ub.tp2 as it was")
    assert mods["problem"] is None and mods["path"] == str(project / "Mods")
    assert files(project) == before


def test_choices_are_moved_aside_and_the_settings_mods_and_presets_stay(project):
    before = files(project)
    done = api.start_over(str(project))
    aside = os.path.basename(done["aside"])
    assert aside.startswith("before-start-over-") and done["mods"] is None
    after = files(project)
    assert {name for name in after if not name.startswith(aside)} == set(KEPT)
    assert files(done["aside"]) == {name: before[name] for name in FILES}      # every byte
    kept = api.load_project(str(project))
    assert kept["game"] == "EET" and kept["language_preference"] == ["it_IT"]
    assert kept["bgee_dir"].endswith("bgee") and kept["bg2ee_dir"].endswith("bg2ee")


def test_the_downloaded_mods_go_too_only_when_asked(project):
    done = api.start_over(str(project), mods_too=True)
    assert not (project / "Mods").exists()
    assert files(done["mods"]) == {"ub/setup-ub.tp2": "Mods/ub/setup-ub.tp2 as it was"}
    assert done["mods"].startswith(done["aside"])


def test_mods_kept_outside_the_project_are_renamed_where_they_are(project, tmp_path):
    outside = tmp_path / "big-drive" / "mods"
    (outside / "ub").mkdir(parents=True)
    ini = project / "iemod-fetch.ini"
    ini.write_text(ini.read_text().replace("[iemod-fetch]\n", f"[iemod-fetch]\ntarget = {outside}\n", 1))
    done = api.start_over(str(project), mods_too=True)
    assert os.path.dirname(done["mods"]) == str(outside.parent)
    assert not outside.exists() and os.path.isdir(os.path.join(done["mods"], "ub"))


@pytest.mark.parametrize("where", ["project", "above", "game", "link"])
def test_a_mods_folder_that_holds_more_than_mods_is_never_moved(project, tmp_path, where):
    mods = {"project": project, "above": tmp_path, "game": tmp_path / "bg2ee" / "mods",
            "link": tmp_path / "link"}[where]
    if where == "link":
        try:
            mods.symlink_to(project / "Mods", target_is_directory=True)
        except OSError:
            pytest.skip("no links here")
    mods.mkdir(exist_ok=True)
    games, before = api.install_games(str(project)), files(tmp_path)
    assert startover.look(str(project), {}, str(mods), games)["mods"]["problem"]
    with pytest.raises(ConfigError, match="nothing changed"):
        startover.begin(str(project), {"selection.json": ""}, str(mods), games)
    assert files(tmp_path) == before


def test_a_move_that_fails_puts_everything_back(project, monkeypatch):
    before, real = files(project), startover.atomic.rename

    def rename(source, target):
        if source.endswith("install-plan"):
            raise PermissionError(13, "held by another program", source)
        real(source, target)
    monkeypatch.setattr(startover.atomic, "rename", rename)
    with pytest.raises(ConfigError, match="nothing changed.*held by another program"):
        api.start_over(str(project))
    assert files(project) == before
    assert not [n for n in os.listdir(project) if n.startswith("before-")]


def test_an_installation_at_work_stops_it(project, monkeypatch):
    monkeypatch.setattr(gamelock, "running_executables", lambda: [(9, "/opt/weidu")])
    before = files(project)
    with pytest.raises(ConfigError, match="pid 9"):
        api.start_over(str(project))
    assert files(project) == before


def test_twice_in_one_second_and_with_nothing_to_move(project, monkeypatch):
    monkeypatch.setattr(startover.time, "strftime", lambda _f: "20261230T100000")
    first = api.start_over(str(project))["aside"]
    assert api.start_over(str(project)) == {"aside": None, "moved": [], "mods": None}
    (project / "selection.json").write_text("new")
    second = api.start_over(str(project))["aside"]
    assert first != second and files(second) == {"selection.json": "new"}


def test_a_project_with_no_game_yet_can_start_over(tmp_path):
    (tmp_path / "selection.json").write_text("{}")
    assert api.start_over_look(str(tmp_path))["installed"] == {}
    assert api.start_over(str(tmp_path))["moved"] == ["selection.json"]
