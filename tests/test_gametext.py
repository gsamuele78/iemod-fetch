"""
The language of the game the mods' texts go to (ADR-0100). WeiDU's own side of
it - one dialog.tlk of lang/, the fatal error with exit status 0 - is measured in
tests/test_real_mod_installer.py.
"""
import json
import os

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
        (plan / "run.json").write_text(json.dumps({"folders": list(games.values()), **record}))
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
    folder = game(tmp_path, "g", files=["LANG/it_it/Dialog.TLK", "LANG/EN_us/dialog.tlk", "LANG/fr_FR/x",
                                          "LANG/de/dialog.tlk"])
    assert gametext.languages(folder) == ["en_US", "it_IT"]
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
    ({"resumed": False}, None, "en_US")])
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


def test_a_mod_of_the_plan_put_in_by_hand_is_no_installation_begun(tmp_path):
    """DLC Merger, likely: in English, with no backup to send to. What is in is said."""
    games = pair(tmp_path)
    plan = planned(tmp_path, games, LOG.splitlines(True)[0])         # no run.json
    with open(f"{games['BGEE']}/weidu.conf", "w") as fh:
        fh.write("lang_dir = en_us\n")
    assert install_run.texts_begun_in(plan, games) == []
    texts = api.game_texts(str(tmp_path), games, ["it_IT"], "", planned=True)
    assert (texts["code"], texts["begun"], texts["problem"]) == ("it_IT", False, None)
    assert "among the game's English (en_US) ones" in texts["notes"][0]


def test_a_resume_goes_on_in_its_own_language_whatever_it_is_given(tmp_path, monkeypatch):
    games = pair(tmp_path)
    plan = planned(tmp_path, games, LOG.splitlines(True)[0], {"language": "it_IT"})
    monkeypatch.setattr(install_run, "preflight", lambda *_a, **_k: [])
    monkeypatch.setattr(install_run, "prepare_eet", lambda *_a: None)
    monkeypatch.setattr(install_run, "tell_eet", lambda *_a: None)
    for asked in ("en_US", None):
        install = install_run.start(plan, games, str(tmp_path), "mi", "weidu", lambda *_: None,
                                    language=asked, resume_install=True, confirmed_closed=True)
        assert install.argv[install.argv.index("--language") + 1] == "it_IT"


@pytest.mark.parametrize("conf,log,core,problem", [
    ("en_us", "", False, True),                       # mods by hand, nothing of the plan there
    ("it_it", "", False, False), (None, "", False, False),
    ("en_us", LOG, False, False),                     # the plan's own mods write it anew
    ("en_us", "", True, False),                       # EET has read it
    ("en_us", "in", False, True),                     # its one step is in, by hand: DLC Merger
    ("en_us", "in, and one more", False, False)])     # that one writes it anew
def test_what_eet_imports_from_a_bgee_nothing_is_installed_in(tmp_path, conf, log, core, problem):
    """EET reads BG:EE's texts in the language of its weidu.conf (lib/bgee_dir.tph): the
    window said Italian, and Baldur's Gate 1 came in in English (review of #253)."""
    games = pair(tmp_path)
    plan = planned(tmp_path, games)
    one = LOG.splitlines(True)[0]
    if log.startswith("in"):
        with open(f"{games['BGEE']}/WeiDU.log", "w") as fh:
            fh.write(one)
        log = one if log == "in" else LOG
    with open(f"{plan}/WeiDU-BGEE.log", "w") as fh:
        fh.write("// Log of Currently Installed WeiDU Mods\n" + log)
    if conf:
        with open(f"{games['BGEE']}/weidu.conf", "w") as fh:
            fh.write(f"lang_dir = {conf}\n")
    if core:
        with open(f"{games['EET']}/WeiDU.log", "w") as fh:
            fh.write("~EET/EET.TP2~ #0 #0 // core\n")
    api.save_project(str(tmp_path), "EET", games["BGEE"], games["EET"], ["it_IT"])
    assert api.game_texts(str(tmp_path))["problem"] is None          # the plan is not known yet
    said = api.game_texts(str(tmp_path), planned=True)["problem"]
    assert bool(said) == problem
    if problem:
        assert "take BG:EE's texts in English (en_US), and not in Italian" in said
        assert "play in English" in said and "bring BG:EE back" in said and "delete" in said
        with pytest.raises(ConfigError, match="EET would take BG:EE's texts in English"):
            install_run.start(plan, games, str(tmp_path), "none", "none", lambda *_: None,
                              language="it_IT", confirmed_closed=True, resume_install=bool(log))
        assert ("from mods put in it before" in said) == bool(log)
        assert api.game_texts(str(tmp_path), asked="en_US", planned=True)["problem"] is None


@pytest.mark.parametrize("code,number,said", [("en_US", 1, True), ("it_IT", 1, False), ("ko_KR", 0, True),
                                              ("it_IT", 7, False)])
def test_the_language_eet_is_installed_in_is_what_bgee_comes_in_in(tmp_path, code, number, said):
    """With no weidu.conf in BG:EE. EET has no Korean: it is installed in English."""
    games = pair(tmp_path, ("en_US", "it_IT", "ko_KR"), ("en_US", "it_IT", "ko_KR"))
    plan = planned(tmp_path, games)
    with open(f"{plan}/WeiDU-BGEE.log", "w") as fh:
        fh.write("")
    with open(f"{plan}/WeiDU.log", "w") as fh:
        fh.write(f"~EET/EET.TP2~ #{number} #0 // core\n")
    (tmp_path / "Mods" / "eet").mkdir(parents=True)
    (tmp_path / "Mods" / "eet" / "eet.tp2").write_text(
        "BACKUP ~x~\nAUTHOR ~x~\nLANGUAGE ~English~ ~en_US~ ~a.tra~\nLANGUAGE ~Italiano~ ~it_IT~ ~b.tra~\n")
    api.save_project(str(tmp_path), "EET", games["BGEE"], games["EET"], [code, "en_US"], code)
    texts = api.game_texts(str(tmp_path), planned=True)
    assert texts["problem"] is None
    assert any("EET itself is installed in" in note for note in texts["notes"]) == said


@pytest.mark.parametrize("codes", [("it_IT",), ("it_IT", "fr_FR")])
def test_without_the_english_texts_weidu_uses_no_others(tmp_path, codes):
    """Measured (251): "Unable to find DIALOG.TLK", exit status 0."""
    games = {"BG2EE": game(tmp_path, "g", [("OH6000", ARE)],
                           files=[f"lang/{code}/dialog.tlk" for code in codes])}
    assert "dialog.tlk in lang/en_US too" in gametext.choose(games, ["it_IT"]).problem


def test_an_enhanced_edition_without_texts_stops_and_so_does_a_lang_not_readable(tmp_path,
                                                                              monkeypatch):
    bare = {"BG2EE": game(tmp_path, "bare", [("OH6000", ARE)])}
    assert "none that WeiDU can use" in gametext.choose(bare, ["it_IT"]).problem
    games = {"BG2EE": game(tmp_path, "shut", [("OH6000", ARE)], files=["lang/it_IT/dialog.tlk",
                                                                   "lang/en_US/dialog.tlk"])}
    real = gametext.os.listdir

    def refused(folder):
        if os.path.basename(folder) == "lang":
            raise PermissionError(13, "Permission denied")
        return real(folder)
    monkeypatch.setattr(gametext.os, "listdir", refused)
    assert "none that WeiDU can use" in gametext.choose(games, ["it_IT"]).problem


def test_a_dialog_tlk_that_is_none_is_not_offered_and_weidu_conf_is_read_as_written(tmp_path):
    folder = game(tmp_path, "g", files=["lang/en_US/dialog.tlk", "lang/it_IT/dialog.tlk"])
    for spoilt in (b"", b"TLK V1  ", b"<html>not found, sorry</html>", b"TLK V10 " + bytes(10),
                   b"TLK V1\0\0" + bytes(10)):
        with open(f"{folder}/lang/it_IT/dialog.tlk", "wb") as fh:
            fh.write(spoilt)
        assert gametext.languages(folder) == ["en_US"], spoilt
    for text, code in (("\ufefflang_dir = it_it\r\n", "it_IT"), ("lang_dir=it_IT // mine", "it_IT"),
                       ("x = 1\nLang_Dir = de_de", "de_DE"), ("lang_dir = it_itx", None), ("", None)):
        with open(f"{folder}/weidu.conf", "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        assert gametext.kept(folder) == code, text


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
