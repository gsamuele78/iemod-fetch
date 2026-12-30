"""Games brought back to their backups (ADR-0078): what is offered, what stops
it, both games of an EET install in one go, and one cut short finished."""
import os
import threading
from pathlib import Path
from collections import namedtuple

import pytest

from iemod_fetch import api, backup, gamelock, restoring
from iemod_fetch.errors import ConfigError
from test_backup import game, install, write

LOG = b"// Log of Currently Installed WeiDU Mods\n~EET/EET.TP2~ #0 #0 // core\n"


@pytest.fixture(autouse=True)
def nothing_running(monkeypatch):
    monkeypatch.setattr(gamelock, "running_executables", list)
    monkeypatch.setattr(gamelock, "sandbox", lambda: None)


@pytest.fixture
def eet(tmp_path):
    """Both games of an EET install, backed up clean, then installed into."""
    games = {"BGEE": str(game(tmp_path / "one")), "EET": str(game(tmp_path / "two"))}
    for folder in games.values():
        backup.create(folder, api.backups_dir(folder), name="clean")
    for folder in games.values():
        install(Path(folder))
    return games


def picks_of(games):
    return {name: offered["backups"][offered["best"]]["path"]
            for name, offered in api.restore_choices(games).items()}


def tree(folder):
    found = {}
    for here, _dirs, names in os.walk(folder):
        for name in names:
            path = os.path.join(here, name)
            with open(path, "rb") as fh:
                found[os.path.relpath(path, folder)] = fh.read()
    return found


def test_the_backup_from_before_any_mod_is_offered_first(tmp_path, monkeypatch):
    folder = game(tmp_path)
    where = api.backups_dir(str(folder))
    clean = backup.create(str(folder), where, name="clean")
    write(folder / "WeiDU.log", LOG)
    modded = backup.create(str(folder), where, name="modded")
    for path, day in ((clean, "2026-12-01"), (modded, "2026-12-20")):    # the newest has mods
        manifest = os.path.join(path, backup.MANIFEST)
        text = Path(manifest).read_text(encoding="utf-8")
        made = backup.read_manifest(path)["created"]
        Path(manifest).write_text(text.replace(made, f"{day}T10:00:00+0000"), encoding="utf-8")
    offered = api.restore_choices({"EET": str(folder)})["EET"]
    assert [(b["name"], b["components"]) for b in offered["backups"]] == [("modded", 1), ("clean", 0)]
    assert offered["best"] == 1
    assert all(b["bytes"] > 0 and not b["interrupted"] for b in offered["backups"])


def test_a_game_with_no_backup_and_a_backup_of_another_folder_offer_nothing(tmp_path):
    folder, other = game(tmp_path), game(tmp_path / "moved")
    backup.create(str(other), api.backups_dir(str(folder)), name="of-another")
    offered = api.restore_choices({"BGEE": str(folder), "EET": ""})
    assert offered["BGEE"]["backups"] == [] and offered["BGEE"]["best"] is None
    assert offered["EET"]["backups"] == []


def test_both_games_of_an_eet_install_go_back_in_one_go_and_nothing_is_deleted(eet):
    modded = {name: tree(folder) for name, folder in eet.items()}
    picks, events = picks_of(eet), []
    plan = api.plan_restores(eet, picks)
    assert plan["problems"] == [] and set(plan["games"]) == {"BGEE", "EET"}
    assert {name: tree(folder) for name, folder in eet.items()} == modded     # a plan changes nothing
    done = api.restore_backups(eet, picks, on_event=events.append, planned=plan)
    for name, folder in eet.items():
        assert not os.path.exists(os.path.join(folder, "WeiDU.log"))
        aside = tree(done["games"][name]["displaced_to"])
        gone = {rel: data for rel, data in modded[name].items() if tree(folder).get(rel) != data}
        assert gone == aside                                     # every byte of it is there
    steps = [e for e in events if e["event"] == "restoring"]
    assert [e["done"] for e in steps] == list(range(1, plan["steps"] + 1))
    assert {e["total"] for e in steps} == {plan["steps"]}
    checking = [e for e in events if e["event"] == "checking"]
    assert checking and checking[-1]["bytes"] == checking[-1]["total"]


def test_a_game_left_out_is_left_as_it_is(eet):
    before = tree(eet["BGEE"])
    api.restore_backups(eet, {"EET": picks_of(eet)["EET"]})
    assert tree(eet["BGEE"]) == before
    assert not os.path.exists(os.path.join(eet["EET"], "WeiDU.log"))


@pytest.mark.parametrize("path", ["{game}/Baldur.exe", "/opt/weidu/weidu", r"C:\tools\mod_installer.exe"])
def test_a_running_game_or_installation_stops_it_before_anything(eet, monkeypatch, path):
    monkeypatch.setattr(gamelock, "running_executables",
                        lambda: [(4242, path.format(game=eet["EET"]))])
    before, picks = tree(eet["EET"]), picks_of(eet)
    plan = api.plan_restores(eet, picks)
    assert len(plan["problems"]) == 1 and "pid 4242" in plan["problems"][0]
    with pytest.raises(ConfigError, match="nothing restored.*pid 4242"):
        api.restore_backups(eet, picks, planned=plan)
    assert tree(eet["EET"]) == before


def test_in_a_sandbox_the_players_word_is_needed(eet, monkeypatch):
    monkeypatch.setattr(gamelock, "running_executables",
                        lambda: gamelock.Unverifiable("a Flatpak hides them"))
    picks = picks_of(eet)
    plan = api.plan_restores(eet, picks)
    assert plan["problems"] == []                               # asked, not a refusal
    with pytest.raises(ConfigError, match="a Flatpak hides them"):
        api.restore_backups(eet, picks, planned=plan)
    api.restore_backups(eet, picks, planned=plan, confirmed_closed=True)
    assert not os.path.exists(os.path.join(eet["EET"], "WeiDU.log"))


def test_no_room_is_said_before_anything_and_again_if_the_drive_fills_up(eet, monkeypatch):
    before, picks = tree(eet["EET"]), picks_of(eet)
    fine = api.plan_restores(eet, picks)
    monkeypatch.setattr(restoring.shutil, "disk_usage",
                        lambda _p: namedtuple("U", "total used free")(10**9, 0, 1000))
    plan = api.plan_restores(eet, picks)
    assert [p for p in plan["problems"] if "not enough room" in p and "MiB" in p] == plan["problems"]
    assert len(plan["problems"]) == 1                           # one drive, said once
    with pytest.raises(ConfigError, match="not enough room"):
        api.restore_backups(eet, picks, planned=fine)
    assert tree(eet["EET"]) == before


def test_what_is_moved_to_another_drive_is_counted_there(tmp_path, monkeypatch):
    here, there = str(tmp_path / "game"), str(tmp_path / "backup")
    device = {here: 1, there: 2}
    real = os.stat
    monkeypatch.setattr(restoring.os, "stat", lambda p, **k: namedtuple("S", "st_dev")(device[p])
                        if p in device else real(p, **k))
    monkeypatch.setattr(restoring.shutil, "disk_usage",
                        lambda _p: namedtuple("U", "total used free")(0, 0, 0))
    plan = {"game_dir": here, "backup": there, "bytes": {"put_back": 100, "aside": 300}}
    assert [there in line for line in restoring._room({"EET": plan})] == [True]
    plan["bytes"] = {"put_back": 300, "aside": 100}
    assert len(restoring._room({"EET": plan})) == 2
    device[there] = 1
    assert [here in line for line in restoring._room({"EET": plan})] == [True]


def test_a_damaged_backup_is_said_by_the_plan_and_the_other_game_too(eet):
    picks = picks_of(eet)
    write(Path(picks["EET"]) / "files" / "chitin.key", b"broken")
    plan = api.plan_restores(eet, picks)
    assert set(plan["games"]) == {"BGEE"} and plan["damaged"] == [picks["EET"]]
    assert plan["problems"][0].startswith("EET: the backup") and "damaged" in plan["problems"][0]


def test_one_cancelled_is_marked_offered_first_and_finished_by_running_it_again(eet):
    picks, cancel = picks_of(eet), threading.Event()

    def stop(event):
        if event["event"] == "restoring" and event["game"] == "EET":
            cancel.set()
    with pytest.raises(InterruptedError):
        api.restore_backups(eet, picks, on_event=stop, cancel=cancel)
    backup.create(eet["EET"], api.backups_dir(eet["EET"]), name="made-in-between")
    offered = api.restore_choices(eet)
    assert not offered["BGEE"]["backups"][0]["interrupted"]       # that game had finished
    eet_best = offered["EET"]["backups"][offered["EET"]["best"]]
    assert eet_best["interrupted"] and eet_best["name"] == "clean"
    api.restore_backups(eet, picks_of(eet))
    assert not any(b["interrupted"] for b in api.restore_choices(eet)["EET"]["backups"])
    left = backup.plan_restore(picks["EET"], eet["EET"])
    assert left["put_back"] == left["displace"] == []


def test_one_cut_short_is_ended_by_the_restore_of_another_backup(tmp_path):
    folder = game(tmp_path)
    where = api.backups_dir(str(folder))
    first = backup.create(str(folder), where, name="first")
    second = backup.create(str(folder), where, name="second")
    install(folder)
    cancel, games = threading.Event(), {"BG2EE": str(folder)}
    with pytest.raises(InterruptedError):
        api.restore_backups(games, {"BG2EE": first}, cancel=cancel,
                            on_event=lambda e: e["event"] == "restoring" and cancel.set())
    assert backup.interrupted(first, str(folder))
    moved = [name for name in os.listdir(first) if name.startswith("displaced-")]
    api.restore_backups(games, {"BG2EE": second})
    assert not backup.interrupted(first, str(folder))
    assert [name for name in os.listdir(first) if name.startswith("displaced-")] == moved


def test_a_check_can_be_cancelled(eet):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        api.plan_restores(eet, picks_of(eet), cancel=cancel)


def test_no_pick_is_an_error():
    with pytest.raises(ConfigError, match="no backup chosen"):
        api.restore_backups({}, {})
