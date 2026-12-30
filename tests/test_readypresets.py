"""
The presets in the package (ADR-0095): what is said of how far each was tried
comes from its tries, and only from those of its own list.
"""
import json
import os
import re

import pytest

from iemod_fetch import api, readypresets
from iemod_fetch.launch import LINUX_GAME, WINDOWS_GAME
from iemod_fetch.selection import parse_selection

# the example written in ADR-0095, in the order tried
EXAMPLE = [("BGEE", "DlcMerger/DlcMerger.tp2", 1), ("EET", "EET/EET.tp2", 0),
           ("EET", "stratagems/setup-stratagems.tp2", 6000),
           ("EET", "stratagems\\SETUP-STRATAGEMS.TP2", 5900), ("EET", "EET_end/EET_end.tp2", 0)]
HAND = {"file": "stratagems/stratagems.ini", "key": "Force_Difficulty_Widget", "value": "1",
        "mods": ["infinityui", "stratagems"], "why": "Why."}
PLAN = [*EXAMPLE, ("EET", "infinity_ui/infinity_ui.tp2", 0)]
OURS = readypresets.ready()


def tried(kind, accepted=6, of=6, what=PLAN, **more):
    return {"kind": kind, "accepted": accepted, "of": of, "date": "2026-12-30", "with": "it",
            "list": readypresets.list_print(what), "text": "Said.", **more}


def preset(*tries, **more):
    return {"id": "x", "name": "X", "game": "EET", "kind": "linux", "tries": list(tries),
            "list": readypresets.list_print(PLAN), "by_hand": [HAND], "mods": [
                {"name": "SCS", "version": "35.21", "tp2": "stratagems"}], **more}


CHECK, WEIDU = tried("simulation"), tried("weidu")


def test_the_fingerprints_are_the_adrs():
    assert readypresets.order_print(EXAMPLE) == \
        "9b24e4176feed088981a995ee1ff2afa21b4f985b5a0e4242d3b4e4beadc347e"
    shown = [*EXAMPLE[:2], EXAMPLE[4], EXAMPLE[3], EXAMPLE[2], EXAMPLE[2]]
    assert readypresets.list_print(shown) == readypresets.list_print(EXAMPLE) == \
        "a5a8b44c02313e99f8dedff7c9fbb3f5f87bab8901dab297ff25214f1585d25c"


@pytest.mark.parametrize("tries,level", [
    ((), readypresets.NOTHING),
    ((CHECK,), readypresets.CHECKED),
    ((tried("simulation", accepted=5),), readypresets.NOTHING),
    ((CHECK, tried("weidu", accepted=2)), readypresets.PARTLY),
    ((CHECK, tried("weidu", accepted=0)), readypresets.CHECKED),
    ((CHECK, WEIDU), readypresets.ACCEPTED),
    ((WEIDU,), readypresets.NOTHING),                           # not checked by us
    ((CHECK, tried("weidu", what=EXAMPLE)), readypresets.CHECKED),   # another list's
    ((CHECK, tried("weidu", accepted=0, of=0)), readypresets.CHECKED),
    ((CHECK, tried("played")), readypresets.PLAYED),
    ((CHECK, tried("hearsay")), readypresets.CHECKED)])
def test_the_level_comes_from_the_tries_of_that_very_list(tries, level):
    assert readypresets.level(preset(*tries)) == level


def test_below_the_owners_threshold_a_preset_is_not_offered():
    """From the first level: the owner's word of 2026-12-30 (ADR-0095, point 3)."""
    assert readypresets.OFFERED_FROM == readypresets.CHECKED
    assert readypresets.offered([preset(CHECK)], "EET", None)
    partly = preset(tried("simulation", accepted=5), tried("weidu", accepted=5))
    assert readypresets.offered([partly], "EET", None) == []
    whole, played = preset(CHECK, WEIDU, name="A"), preset(CHECK, tried("played"), name="B")
    assert readypresets.offered([partly, whole, played], "eet", None) == [played, whole]
    assert readypresets.offered([whole], "BGEE", None) == []


def test_one_is_proven_once_a_person_has_installed_it_in_these_versions():
    """WeiDU's yes, with no game there, is no install without errors."""
    assert not readypresets.proven(preset(CHECK))
    assert not readypresets.proven(preset(CHECK, tried("weidu", accepted=5)))
    assert not readypresets.proven(preset(CHECK, WEIDU))
    whole = preset(CHECK, WEIDU, tried("played"))
    assert readypresets.proven(whole) and readypresets.proven(whole, {"stratagems": "35.21"})
    assert not readypresets.proven(whole, {"stratagems": "35.22"})


def test_only_those_for_the_game_in_the_folder_are_offered():
    linux, windows = preset(CHECK, WEIDU), preset(CHECK, WEIDU, kind="windows")
    assert readypresets.offered([linux, windows], "EET", "windows") == [windows]
    assert readypresets.offered([linux, windows], "EET", "linux") == [linux]
    kind = lambda *names: readypresets.kind_of(names, WINDOWS_GAME, LINUX_GAME)  # noqa: E731
    assert kind("chitin.key", "BaldursGateII") == "linux" and kind("Baldur.exe") == "windows"
    assert kind("chitin.key") is None and kind("BaldursGateII", "Baldur.exe") is None


def test_another_version_of_a_mod_takes_the_words_away():
    one = preset(CHECK, WEIDU)
    assert readypresets.said(one, {"stratagems": "v35.21"}) == \
        readypresets.WORDS[readypresets.ACCEPTED] == readypresets.said(one)
    assert readypresets.said(one, {"stratagems": "35.22"}) == \
        "Tried with other versions of the mods: SCS 35.21 (you have 35.22)."


@pytest.mark.parametrize("text,made", [
    ("Force_Difficulty_Widget = 1\r\nother=0", True), ("force_difficulty_widget=1 ; yes", True),
    ("Force_Difficulty_Widget = 0", False), ("Force_Difficulty_Widget = 10", False),
    ("; Force_Difficulty_Widget = 1", False), (("Force_Difficulty_Widget = 1\n"
                                               "Force_Difficulty_Widget = 0"), False),
    ("Force_Difficulty_Widget =", False), ("", False), (None, False)])
def test_a_setting_made_by_hand_is_read(text, made):
    assert (readypresets.undone(HAND, text) is None) == made


def test_before_installing_a_ready_preset_says_what_it_is_and_what_is_left():
    order = readypresets.order_print(PLAN)
    one = preset(tried("simulation", order=order), WEIDU)
    done, left = lambda _name: "Force_Difficulty_Widget = 1", lambda _name: None
    say = readypresets.before_installing
    assert len(say([one, {**one, "kind": "windows"}], PLAN, done, {})) == 1
    assert "\"X\"" in say([one], PLAN, done, {})[0]
    assert ["order" in line for line in say([one], PLAN[::-1], done, {})] == [False, True]
    assert "stratagems.ini write" in say([one], PLAN, left, {})[-1]
    # changed after: no preset any more, and the setting is still needed
    assert len(say([one], PLAN[1:], left, {})) == 1
    assert say([one], EXAMPLE, left, {}) == []              # without the mod it is for


# --------------------------------------------------------- those in the package
def test_each_has_all_the_window_shows_and_its_own_tries():
    assert OURS and {each["kind"] for each in OURS} <= set(readypresets.KINDS)
    assert len({each["id"] for each in OURS}) == len(OURS)
    for each in OURS:
        assert parse_selection(readypresets.selection_text(each)).installs
        assert each["selection"] == f"{each['id']}.json"         # where the nightly run looks
        assert each["tries"] and all(t["list"] == each["list"] for t in each["tries"])
        assert all(lines for _heading, lines in readypresets.sections(each))
        keys = {readypresets.tp2_key(tp2) for _g, tp2, _n in readypresets.selected(each)}
        assert {mod["tp2"] for mod in each["mods"]} == keys - {"eetend"}
        assert not keys & {"bggo", "iex"}
        assert "eeex" not in keys or each["kind"] == "windows"
        assert all(set(hand["mods"]) <= keys for hand in each["by_hand"])


def test_none_says_that_it_works_or_was_tested():
    folder = os.path.join(os.path.dirname(readypresets.__file__), "ready")
    for name in os.listdir(folder):
        if name.endswith(".notes.json"):
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                text = json.dumps(json.load(fh)["preset"])
            assert not re.search(r"\b(works?|tested|working)\b",
                                 text.replace("Working Master", ""), re.IGNORECASE)
    assert not re.search(r"\b(works?|tested)\b", " ".join(readypresets.WORDS.values()))


def test_one_is_loaded_and_recognised_in_its_plan(tmp_path, monkeypatch):
    ours = OURS[0]
    loaded = api.import_ready(ours["id"], "EET")
    assert len(loaded["chosen"]) == len(readypresets.selected(ours)) and not loaded["unmatched"]
    (one,) = api.ready_presets("EET")
    assert one["kind"] == "Native Linux games" and one["proven"] is False
    assert "Never installed in a real one." in one["said"]
    game, mods, plan = tmp_path / "game", tmp_path / "Mods", tmp_path / "plan"
    for folder in (game, mods / "stratagems", plan):
        folder.mkdir(parents=True)
    (game / "BaldursGateII").write_bytes(b"")
    (mods / "stratagems" / "setup-stratagems.tp2").write_text(
        "BACKUP ~x~\nAUTHOR ~x~\nVERSION ~35.22~\nBEGIN ~A~\n")
    (one,) = api.ready_presets("EET", str(game), str(mods))
    assert one["kind"] == "Native Linux games" and "you have 35.22" in one["said"]
    for name, which in (("WeiDU-BGEE.log", "BGEE"), ("WeiDU.log", "EET")):
        (plan / name).write_text("".join(
            f"~{tp2}~ #0 #{number} // x\n" for on, tp2, number in readypresets.selected(ours)
            if on == which))
    said = api.install_preset_notes(str(plan), str(mods))
    assert said[0].startswith("this is the ready preset") and "stratagems.ini" in said[-1]
    (game / "BaldursGateII").rename(game / "Baldur.exe")
    assert api.ready_presets("EET", str(game)) == []        # none for a Windows game yet
    monkeypatch.setattr(readypresets, "OFFERED_FROM", readypresets.PLAYED)
    assert api.install_preset_notes(str(plan), str(mods)) == []
    assert api.ready_presets("EET") == []
