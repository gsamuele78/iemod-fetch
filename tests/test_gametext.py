"""
The language of the game the mods' texts go to (ADR-0100). WeiDU's own side of
it - one dialog.tlk of lang/, the fatal error with exit status 0 - is measured in
tests/test_real_mod_installer.py.
"""
import json

import pytest

from iemod_fetch import api, gametext, install_run
from iemod_fetch.errors import ConfigError
from test_gamedir import ARE, game

LOG = "~UB/SETUP-UB.TP2~ #0 #0 // x\n~B/B.TP2~ #0 #0 // y\n"


def pair(tmp_path, first=("en_US", "it_IT"), second=("en_US", "it_IT")):
    return {name: game(tmp_path, name, [(area, ARE)],
                       files=[f"lang/{code}/dialog.tlk" for code in codes])
            for name, area, codes in (("BGEE", "OH1000", first), ("EET", "OH6000", second))}


def planned(tmp_path, games, installed="", record=None):
    plan = tmp_path / api.INSTALL_PLAN_DIR
    plan.mkdir()
    (plan / "WeiDU-BGEE.log").write_text(LOG)
    (plan / "WeiDU.log").write_text(LOG)
    if installed:
        with open(f"{games['BGEE']}/WeiDU.log", "w") as fh:
            fh.write(installed)
    if record is not None:
        (plan / "run.json").write_text(json.dumps(record))
    return str(plan)


def test_the_first_preference_every_game_has(tmp_path):
    games = pair(tmp_path, ("en_US", "it_IT", "fr_FR"), ("en_US", "fr_FR"))
    assert gametext.common(list(games.values())) == ["en_US", "fr_FR"]
    found = gametext.choose(games, ["it_IT", "fr_FR"])
    assert (found.code, found.problem) == ("fr_FR", None)
    assert "no Italian (it_IT): the mods' texts go to French (fr_FR)" in found.notes[0]
    assert gametext.choose(games, ["it_IT"]).code == "en_US"          # the last resort
    assert gametext.choose(pair(tmp_path / "b"), ["it_IT"]).notes == []


def test_one_asked_for_that_a_game_has_not_is_a_problem(tmp_path):
    games = pair(tmp_path, second=("en_US",))
    found = gametext.choose(games, ["en_US"], asked="it")
    assert "cannot go to Italian (it_IT)" in found.problem
    assert "BG2:EE has English (en_US)" in found.problem
    none = pair(tmp_path / "b", ("fr_FR",), ("de_DE",))               # nothing in common
    assert gametext.choose(none, ["fr_FR"]).problem


def test_a_folder_in_any_case_counts_and_one_without_texts_does_not(tmp_path):
    folder = game(tmp_path, "g", files=["LANG/it_it/Dialog.TLK", "LANG/fr_FR/x", "LANG/de/dialog.tlk"])
    assert gametext.languages(folder) == ["it_IT"]
    assert gametext.languages(game(tmp_path, "old")) is None
    old = gametext.choose({"BG2EE": game(tmp_path, "older")}, ["it_IT"])
    assert (old.code, old.offered, old.problem) == ("it_IT", None, None)


def test_mods_already_in_another_language_are_said(tmp_path):
    games = pair(tmp_path)
    with open(f"{games['BGEE']}/weidu.conf", "w") as fh:
        fh.write("lang_dir = en_us\n")
    assert gametext.kept(games["BGEE"]) == "en_US"
    found = gametext.choose(games, ["it_IT"], modded=["BGEE"])
    assert found.code == "it_IT"
    assert "already in BG:EE have their texts among the game's English (en_US) ones" in found.notes[0]


@pytest.mark.parametrize("record,conf,code", [
    ({"language": "it_IT"}, "it_it", "it_IT"), ({"language": "it_IT"}, None, "it_IT"),
    ({"resumed": False}, "en_us", "en_US"),                 # begun by 4.5.0
    ({"resumed": False}, None, "en_US"), (None, "it_it", "it_IT")])
def test_an_installation_goes_on_in_the_language_it_was_begun_in(tmp_path, record, conf, code):
    games = pair(tmp_path)
    plan = planned(tmp_path, games, LOG.splitlines(True)[0], record)
    if conf:
        with open(f"{games['BGEE']}/weidu.conf", "w") as fh:
            fh.write(f"lang_dir = {conf}\n")
    assert install_run.texts_begun_in(plan, games) == [code]
    api.save_project(str(tmp_path), "EET", games["BGEE"], games["EET"], ["it_IT"])
    texts = api.game_texts(str(tmp_path))
    assert (texts["code"], texts["begun"], texts["problem"]) == (code, True, None)
    assert bool(texts["notes"]) == (code == "en_US")         # said: not what was preferred


def test_texts_in_two_languages_stop_it(tmp_path):
    """One text's number is another text in the other language (measured): resumed in
    a second language, no language of the game has them all."""
    games = pair(tmp_path)
    plan = planned(tmp_path, games, LOG.splitlines(True)[0], {"language": "it_IT"})
    with open(f"{games['EET']}/WeiDU.log", "w") as fh:
        fh.write(LOG.splitlines(True)[0])
    for conf, clash in (({"BGEE": "it_it", "EET": "en_us"}, True), ({"BGEE": "en_us"}, True),
                        ({"BGEE": "it_it", "EET": "it_it"}, False)):
        for name, folder in games.items():
            with open(f"{folder}/weidu.conf", "w") as fh:
                fh.write(f"lang_dir = {conf[name]}\n" if name in conf else "")
        texts = api.game_texts(str(tmp_path), games, ["it_IT"], "")
        assert texts["begun"] and bool(texts["problem"]) == clash, conf
        if clash:
            assert "more than one language" in texts["problem"] and "restore" in texts["problem"]
            with open(f"{games['EET']}/WeiDU.log") as fh:
                assert fh.read()
            with pytest.raises(ConfigError, match="more than one language"):
                install_run.start(plan, games, str(tmp_path), "none", "none", lambda *_: None,
                                  resume_install=True, confirmed_closed=True)


def test_nothing_of_the_plan_in_the_games_is_not_begun(tmp_path):
    games = pair(tmp_path)
    plan = planned(tmp_path, games, "~OTHER/OTHER.TP2~ #0 #0 // x\n", {"language": "en_US"})
    assert install_run.texts_begun_in(plan, games) == []
    assert install_run.texts_begun_in(str(tmp_path / "none"), games) == []


def test_no_install_starts_in_a_language_a_game_has_not(tmp_path):
    games = pair(tmp_path, second=("en_US",))
    plan = planned(tmp_path, games)
    with pytest.raises(ConfigError, match="cannot go to Italian"):
        install_run.start(plan, games, str(tmp_path), "none", "none", lambda *_: None,
                          language="it_IT", confirmed_closed=True)


def test_the_choice_is_kept_in_the_project(tmp_path):
    games = pair(tmp_path)
    api.save_project(str(tmp_path), "EET", games["BGEE"], games["EET"], ["it_IT"], "en_US")
    texts = api.game_texts(str(tmp_path))
    assert (texts["code"], texts["first"]) == ("en_US", "Italian (it_IT)")
    assert [one["code"] for one in texts["offered"]] == ["en_US", "it_IT"]
    api.save_project(str(tmp_path), "EET", games["BGEE"], games["EET"], ["it_IT"])
    assert api.game_texts(str(tmp_path))["code"] == "it_IT"
