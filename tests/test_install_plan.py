"""
The planned logs the wizard's install runs (GUI-AUDIT M4 item 22c): the
order the order page shows, with the project's languages, written where
start_install reads them - the step the command line makes with --plan-order.
"""
import json
import os
import re

import pytest

from iemod_fetch import api
from iemod_fetch.errors import ConfigError
from test_selection_plan import CHOSEN, KRION, MOCK, chosen_of


def write(folder, chosen=CHOSEN, game="EET"):
    return api.write_install_plan(game, chosen, folder=str(folder),
                                  rules=[os.path.join(MOCK, "rules")],
                                  target=os.path.join(MOCK, "Mods"),
                                  data_dir=str(folder / "no-cache"), order_catalogue=KRION)


def components(path):
    """(tp2 file, component) of each line of a planned log, in order."""
    with open(path, encoding="utf-8") as fh:
        found = (re.match(r"~([^~]+)~\s+#\d+\s+#(\d+)", line) for line in fh)
        return [(m[1].replace("\\", "/").rsplit("/", 1)[-1].lower(), int(m[2]))
                for m in found if m]


def test_an_eet_build_is_written_as_its_two_logs_in_the_planned_order(tmp_path):
    shown = api.selection_plan("EET", CHOSEN, folder=str(tmp_path),
                               rules=[os.path.join(MOCK, "rules")],
                               target=os.path.join(MOCK, "Mods"),
                               data_dir=str(tmp_path / "no-cache"), order_catalogue=KRION)
    result = write(tmp_path)
    plan_dir = tmp_path / api.INSTALL_PLAN_DIR
    assert result["plan_dir"] == str(plan_dir)
    assert sorted(os.path.basename(p) for p in result["logs"]) == ["WeiDU-BGEE.log",
                                                                   "WeiDU.log"]
    # what the order page shows is what runs, line for line
    for phase, log in zip(shown["phases"], ("WeiDU-BGEE.log", "WeiDU.log"), strict=True):
        planned = [(tp2.rsplit("/", 1)[-1].lower(), number) for unit in phase["units"]
                   for tp2, number, _label in unit["components"]]
        assert components(plan_dir / log) == planned


def test_what_the_order_breaks_comes_with_the_plan(tmp_path):
    """Review of #87: the install page shows what the plan breaks before it
    runs - the same order rules selection_plan reports."""
    assert write(tmp_path)["violations"] == [] and write(tmp_path)["cycles"] == []
    rules = tmp_path / "rules"
    rules.mkdir()
    (rules / "order.json").write_text(json.dumps({"rules": [
        {"rule": "ub(-):ascension(-)", "direction": "before", "severity": "warning"}]}))
    kwargs = {"folder": str(tmp_path), "rules": [str(rules)],
              "target": os.path.join(MOCK, "Mods"), "data_dir": str(tmp_path / "no-cache"),
              "order_catalogue": KRION}
    phases = [p["units"] for p in api.selection_plan("EET", CHOSEN, **kwargs)["phases"]]
    ub = next(u for u in phases[1] if u["name"].lower() == "ub")
    phases[1].remove(ub)
    phases[1].append(ub)                                    # ub after ascension
    api.save_install_order(str(tmp_path), phases)
    shown = api.selection_plan("EET", CHOSEN, **kwargs)
    written = api.write_install_plan("EET", CHOSEN, **kwargs)
    assert written["violations"] and written["violations"] == shown["violations"]


def test_a_new_plan_replaces_the_last_ones_logs(tmp_path):
    """Nothing for BG:EE: its log holds the header alone. mod_installer is
    handed both, and without the file nothing was installed."""
    write(tmp_path)
    result = write(tmp_path, chosen_of(os.path.join(MOCK, "WeiDU.log")))
    assert [os.path.basename(p) for p in result["logs"]] == ["WeiDU-BGEE.log", "WeiDU.log"]
    bgee = tmp_path / api.INSTALL_PLAN_DIR / "WeiDU-BGEE.log"
    assert components(bgee) == []
    assert bgee.read_text().startswith("// Log of Currently Installed WeiDU Mods")


def test_nothing_planned_is_said(tmp_path):
    with pytest.raises(ConfigError, match="no install order could be planned"):
        api.write_install_plan("EET", CHOSEN, folder=str(tmp_path),
                               target=os.path.join(MOCK, "Mods"),
                               data_dir=str(tmp_path / "no-cache"))


@pytest.mark.parametrize("game,expected", [
    ("EET", {"BGEE": "/g/bgee", "EET": "/g/bg2ee"}), ("BGEE", {"BGEE": "/g/bgee"}),
    ("BG2EE", {"BG2EE": "/g/bg2ee"})])
def test_the_projects_games_as_the_install_takes_them(tmp_path, game, expected):
    api.save_project(str(tmp_path), game, "/g/bgee", "/g/bg2ee")
    assert api.install_games(str(tmp_path)) == expected


@pytest.mark.parametrize("game", ["BGEE", "BG2EE", "IWDEE"])
def test_one_game_alone_runs_the_log_its_plan_wrote(tmp_path, game):
    """BG2:EE alone: the plan was WeiDU-BGEE.log, the command opened WeiDU.log,
    and mod_installer stopped at once: "No such file or directory"."""
    from iemod_fetch import install_run
    planned = write(tmp_path, [("ub/setup-ub.tp2", 0)], game)
    games = {game: str(tmp_path / "game")}
    argv = install_run.command(planned["plan_dir"], games, "mods", "mi", "weidu")
    assert argv[argv.index("--log-file") + 1] in planned["logs"]
    assert [log for log, _folder in install_run.phases(planned["plan_dir"], games)] == planned["logs"]
    assert api.install_progress(planned["plan_dir"], games)["total"] == 1


def test_what_would_install_before_the_core_comes_with_the_written_plan(tmp_path):
    """Review of #205: the install page reads `violations`."""
    kwargs = {"folder": str(tmp_path), "rules": [os.path.join(MOCK, "rules")],
              "target": os.path.join(MOCK, "Mods"), "data_dir": str(tmp_path / "no-cache"),
              "order_catalogue": KRION}
    chosen = [("mystery/mystery.tp2", 0), ("eet/eet.tp2", 0)]
    units, = [p["units"] for p in api.selection_plan("EET", chosen, **kwargs)["phases"]]
    units.sort(key=lambda u: u["key"] != "mystery")
    api.save_install_order(str(tmp_path), [units])
    written = api.write_install_plan("EET", chosen, **kwargs)
    assert any("before the EET core" in line for line in written["violations"])
