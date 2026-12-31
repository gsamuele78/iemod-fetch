"""Games brought back to their backups (ADR-0078): what is offered, what stops
it, both games of an EET install in one go, and one cut short finished."""
import os
import shutil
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
    said = api.restore_backups(eet, picks, on_event=stop, cancel=cancel)
    assert set(said["games"]) == {"BGEE"} and said["left"] == []
    assert said["stopped"] == {"game": "EET", "why": "cancelled", "cancelled": True, "half": True}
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
    assert api.restore_backups(games, {"BG2EE": first}, cancel=cancel,
                               on_event=lambda e: e["event"] == "restoring" and cancel.set()
                               )["stopped"]["half"]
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


# ---------------------------------------------------- the review of #187
def cut(folder, name="clean"):
    """A restore of `name` into `folder` stopped after its first move."""
    path, cancel = os.path.join(api.backups_dir(str(folder)), name), threading.Event()
    said = api.restore_backups({"G": str(folder)}, {"G": path}, cancel=cancel,
                               on_event=lambda e: e["event"] == "restoring" and cancel.set())
    assert said["stopped"]["half"]
    return path


@pytest.fixture
def modded(tmp_path):
    folder = game(tmp_path)
    backup.create(str(folder), api.backups_dir(str(folder)), name="clean")
    install(folder)
    return folder


def test_no_install_starts_into_a_half_restored_game(modded, tmp_path):
    cut(modded)
    with pytest.raises(ConfigError, match="half-way.*[Rr]estore"):
        api.start_install(str(tmp_path), {"BG2EE": str(modded)}, str(tmp_path), "mi", "weidu",
                          ask=lambda _q, _b: None)


def test_no_backup_is_made_of_a_half_restored_game(modded, tmp_path):
    cut(modded)
    for where in (None, str(tmp_path / "elsewhere")):
        with pytest.raises(ConfigError, match="half-way"):
            api.backup_game(str(modded), where)


def test_a_mark_with_nothing_left_to_do_can_be_finished(modded):
    path = cut(modded)
    games, picks = {"G": str(modded)}, {"G": path}
    journal = backup._journal_path(path, str(modded))
    kept = Path(journal).read_text(encoding="utf-8")
    api.restore_backups(games, picks)
    Path(journal).write_text(kept, encoding="utf-8")            # killed after its last copy
    plan = api.plan_restores(games, picks)
    assert plan["steps"] == 0 and plan["unfinished"] == ["G"]
    api.restore_backups(games, picks, planned=plan)
    assert not backup.interrupted(path, str(modded))
    assert api.plan_restores(games, picks)["unfinished"] == []


def test_the_command_lines_restore_ends_another_backups_mark_too(modded):
    first = cut(modded)
    second = os.path.join(os.path.dirname(first), "second")
    shutil.copytree(first, second)
    os.remove(backup._journal_path(second, str(modded)))
    settings = api.Settings(restore_backup=second, apply=True, quiet=True)
    api.run(settings)
    assert not backup.interrupted(first, str(modded))


def test_a_mark_of_a_damaged_backup_can_be_dropped_only_then(modded):
    path = cut(modded)
    games, picks = {"G": str(modded)}, {"G": path}
    with pytest.raises(ConfigError, match="can still finish it"):
        api.forget_restore(games, "G")
    write(Path(path) / "files" / "chitin.key", b"broken")
    assert api.plan_restores(games, picks)["damaged"] == [path]
    api.forget_restore(games, "G")
    assert not backup.interrupted(path, str(modded))


@pytest.mark.parametrize("trace", ["WSETUP.DEBUG", "SETUP-MYMOD.DEBUG", "mymod/setup-mymod.tp2",
                                   "mymod/mymod.tp2"])
def test_a_backup_with_traces_of_mods_and_no_log_is_not_offered_as_clean(tmp_path, trace):
    folder = game(tmp_path)
    where = api.backups_dir(str(folder))
    backup.create(str(folder), where, name="1-clean")
    write(folder / trace, b"x")
    write(folder / "override" / "half.itm", b"left by an install that stopped")
    backup.create(str(folder), where, name="2-dirty")
    offered = api.restore_choices({"G": str(folder)})["G"]
    by_name = {b["name"]: b for b in offered["backups"]}
    assert by_name["2-dirty"]["traces"] == [trace] and by_name["2-dirty"]["components"] == 0
    assert by_name["1-clean"]["traces"] == []
    assert offered["backups"][offered["best"]]["name"] == "1-clean"


def test_a_clean_looking_backup_unlike_an_older_one_says_so(tmp_path):
    folder = game(tmp_path)
    where = api.backups_dir(str(folder))
    old = backup.create(str(folder), where, name="old")
    backup.create(str(folder), where, name="same")
    write(folder / "override" / "stray.itm", b"nothing says who put it there")
    backup.create(str(folder), where, name="unlike")
    for path, day in (("old", 1), ("same", 2), ("unlike", 3)):
        manifest = Path(where) / path / backup.MANIFEST
        made = backup.read_manifest(str(Path(where) / path))["created"]
        manifest.write_text(manifest.read_text(encoding="utf-8").replace(
            made, f"2026-12-0{day}T10:00:00+0000"), encoding="utf-8")
    by_name = {b["name"]: b for b in api.restore_choices({"G": str(folder)})["G"]["backups"]}
    assert by_name["old"]["unlike"] is None and by_name["same"]["unlike"] is None
    assert by_name["unlike"]["unlike"] == {"created": "2026-12-01T10:00:00+0000", "files": 1}
    assert os.path.isdir(old)


def test_cancelled_between_two_games_the_first_is_told_and_the_second_untouched(eet):
    before, picks, cancel = tree(eet["EET"]), picks_of(eet), threading.Event()
    plan = api.plan_restores(eet, picks)
    last = len(plan["games"]["BGEE"]["put_back"]) + plan["games"]["BGEE"]["aside"]

    def stop(event):
        if event["event"] == "restoring" and event["done"] == last:
            cancel.set()
    said = api.restore_backups(eet, picks, on_event=stop, cancel=cancel, planned=plan)
    assert set(said["games"]) == {"BGEE"}
    assert said["stopped"]["game"] == "EET" and not said["stopped"]["half"]
    assert tree(eet["EET"]) == before and not backup.interrupted(picks["EET"], eet["EET"])


def test_what_runs_is_looked_at_again_before_each_game(eet, monkeypatch):
    picks, before = picks_of(eet), tree(eet["EET"])
    plan = api.plan_restores(eet, picks)

    def started_meanwhile(event):
        if event["event"] == "restoring" and event["game"] == "BGEE":
            monkeypatch.setattr(gamelock, "running_executables",
                                lambda: [(5, os.path.join(eet["EET"], "Baldur.exe"))])
    said = api.restore_backups(eet, picks, on_event=started_meanwhile, planned=plan)
    assert set(said["games"]) == {"BGEE"} and "pid 5" in said["stopped"]["why"]
    assert tree(eet["EET"]) == before


def test_one_that_only_put_files_back_so_far_is_marked_too(tmp_path):
    folder = game(tmp_path)
    path = backup.create(str(folder), api.backups_dir(str(folder)), name="clean")
    for gone in ("Baldur.exe", "override/spwi101.spl"):          # nothing to move aside
        os.remove(folder / gone)
    cancel = threading.Event()
    said = api.restore_backups({"G": str(folder)}, {"G": path}, cancel=cancel,
                               on_event=lambda e: e["event"] == "restoring" and cancel.set())
    assert said["stopped"]["half"] and backup.interrupted(path, str(folder))


def test_one_that_fails_before_any_change_is_not_called_half_done(modded):
    games = {"G": str(modded)}
    picks = picks_of(games)
    plan, before = api.plan_restores(games, picks), tree(modded)
    os.rename(picks["G"], picks["G"] + "-moved")                  # gone since the plan
    said = api.restore_backups(games, picks, planned=plan)
    assert said["games"] == {} and said["stopped"]["half"] is False
    assert tree(modded) == before


def test_a_link_there_when_backed_up_stays_and_one_gone_since_is_said(tmp_path):
    """EET's data/eet, a link: listed, never entered, never moved."""
    folder, elsewhere = game(tmp_path), tmp_path / "elsewhere"
    write(elsewhere / "eet.bif", b"BIFF")
    try:
        (folder / "data" / "eet").symlink_to(elsewhere, target_is_directory=True)
        (folder / "data" / "gone").symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    path = backup.create(str(folder), api.backups_dir(str(folder)), name="clean")
    install(folder)
    (folder / "data" / "gone").unlink()
    games, picks = {"G": str(folder)}, {"G": path}
    plan = api.plan_restores(games, picks)
    assert plan["games"]["G"]["links"] == ["data/eet"] and plan["problems"] == []
    assert any(line.startswith("data/gone: a link") for line in plan["games"]["G"]["cannot_restore"])
    api.restore_backups(games, picks, planned=plan)
    assert (folder / "data" / "eet").is_symlink()
    assert (elsewhere / "eet.bif").read_bytes() == b"BIFF"
    assert not (folder / "WeiDU.log").exists()


def test_finishing_changes_no_file_even_if_the_game_changed_since(modded):
    path = cut(modded)
    games, picks = {"G": str(modded)}, {"G": path}
    kept = Path(backup._journal_path(path, str(modded))).read_text(encoding="utf-8")
    api.restore_backups(games, picks)
    Path(backup._journal_path(path, str(modded))).write_text(kept, encoding="utf-8")
    plan = api.plan_restores(games, picks)
    write(modded / "override" / "new.itm", b"since the check")
    said = api.restore_backups(games, picks, planned=plan)
    assert "changed since it was checked" in said["stopped"]["why"]
    assert (modded / "override" / "new.itm").exists() and backup.interrupted(path, str(modded))


def test_one_killed_while_it_wrote_its_first_line_still_counts_and_finishes(modded):
    path = os.path.join(api.backups_dir(str(modded)), "clean")
    Path(backup._journal_path(path, str(modded))).touch()
    assert api.half_restored([str(modded)]) == [str(modded)]
    api.restore_backups({"G": str(modded)}, {"G": path})
    assert api.half_restored([str(modded)]) == [] and not (modded / "mymod").exists()


# ---------------------------------------------------- the second review of #187
def test_a_mark_of_a_whole_backup_goes_only_on_a_stronger_word(modded):
    """The game was deleted and installed again since: the mark is the path's."""
    path = cut(modded)
    games = {"G": str(modded)}
    with pytest.raises(ConfigError, match="can still finish it"):
        api.forget_restore(games, "G")
    api.forget_restore(games, "G", even_whole=True)
    assert api.half_restored([str(modded)]) == [] and api.verify_backup(path)["ok"]


def test_a_mark_in_a_backup_of_the_folder_before_it_moved_is_told_as_such(tmp_path):
    old = game(tmp_path / "old")
    backup.create(str(old), api.backups_dir(str(old)), name="clean")
    install(old)
    (tmp_path / "old").rename(tmp_path / "new")
    folder = str(tmp_path / "new" / old.name)
    path, cancel = os.path.join(api.backups_dir(folder), "clean"), threading.Event()
    with pytest.raises(InterruptedError):
        api.restore_backup(path, folder, cancel=cancel,
                           on_event=lambda e: e["event"] == "restore_displaced" and cancel.set())
    offered = api.restore_choices({"G": folder})["G"]
    assert offered["backups"] == []
    assert offered["stuck"] == [{"path": path, "of": str(old)}]


def test_one_whose_first_move_fails_left_the_game_as_it_was(modded, monkeypatch):
    games = {"G": str(modded)}
    picks, before = picks_of(games), tree(modded)

    def held(source, _target):
        raise PermissionError(13, "held", source)
    monkeypatch.setattr(backup, "_move", held)
    assert api.restore_backups(games, picks)["stopped"]["half"] is False
    assert tree(modded) == before and api.half_restored([str(modded)]) == []


def test_a_failed_move_does_not_remove_an_earlier_restores_mark(modded, monkeypatch):
    path = cut(modded)

    def held(source, _target):
        raise PermissionError(13, "held", source)
    monkeypatch.setattr(backup, "_move", held)
    assert api.restore_backups({"G": str(modded)}, {"G": path})["stopped"]["half"]


def test_the_refusal_does_not_send_to_a_damaged_backup_alone(modded):
    cut(modded)
    with pytest.raises(ConfigError, match="if it is damaged"):
        api.backup_game(str(modded))


def test_what_mods_a_backup_holds_is_read_from_it(tmp_path):
    """By its WeiDU.log, and by what mods leave where there is none."""
    from iemod_fetch import api
    game = tmp_path / "game"
    (game / "ub").mkdir(parents=True)
    (game / "chitin.key").write_text("k")
    held = {}
    for name, path, text in (("clean", None, ""), ("no log", "ub/setup-ub.tp2", "BEGIN"),
                             ("log", "WeiDU.log", "~UB/SETUP-UB.TP2~ #0 #0 // x\n~UB/SETUP-UB.TP2~ #0 #1 // y\n")):
        if path:
            (game / path).write_text(text)
        made = api.backup_game(str(game), str(tmp_path / f"backups {name}"))
        held[name] = api.backup_mods(made)
    assert held == {"clean": {"components": 0, "traces": []},
                    "no log": {"components": 0, "traces": ["ub/setup-ub.tp2"]},
                    "log": {"components": 2, "traces": ["ub/setup-ub.tp2"]}}
