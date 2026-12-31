"""
The presets in the package (ADR-0095): what is said of how far each was tried
comes from its tries, and only from those of its own list.
"""
import json
import os
import re

import pytest

from iemod_fetch import api, readypresets
from iemod_fetch.notes import FromPreset, from_preset
from iemod_fetch.launch import game_kind
from iemod_fetch.readypresets import Copy, Game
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
            "list": readypresets.list_print(PLAN), "by_hand": [HAND],
            "patch": "2.7", "for": "some games", "mods": [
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
    assert readypresets.proven(whole) and readypresets.proven(whole, {"stratagems": Copy("35.21")})
    assert not readypresets.proven(whole, {"stratagems": Copy("35.22")})


def test_only_those_for_the_game_in_the_folder_are_offered():
    linux, windows = preset(CHECK, WEIDU), preset(CHECK, WEIDU, kind="windows")
    assert readypresets.offered([linux, windows], "EET", "windows") == [windows]
    assert readypresets.offered([linux, windows], "EET", "linux") == [linux]
    assert game_kind(["chitin.key", "BaldursGateII"]) == game_kind(["BaldursGate64"]) == "linux"
    assert game_kind(["Baldur.exe"]) == game_kind(["baldur.EXE"]) == "windows"
    assert game_kind(["chitin.key"]) is None and game_kind(["BaldursGateII", "baldur.exe"]) is None


def test_what_is_not_known_of_the_games_or_not_as_asked_is_said():
    one = preset(CHECK)
    good = Game("linux", "2.7")
    (line,) = readypresets.game_notes(one, {"BG:EE": good, "BG2:EE": good})
    assert "sees patch 2.7, not which one" in line
    assert "cannot tell from your folders" in readypresets.game_notes(one, {})[0]
    said = readypresets.game_notes(one, {"BG:EE": Game("windows", "2.6"),
                                         "BG2:EE": Game(None, None)})
    assert [part in line for part, line in zip(
        ("BG:EE in your folder is one of the Windows", "BG:EE is at patch 2.6", "cannot tell",
         "BG2:EE is not known"), said, strict=True)] == [True] * 4
    assert readypresets.misfits(one, {"BG:EE": good, "BG2:EE": Game(None, None)}) == []


def test_another_version_of_a_mod_takes_the_words_away():
    one = preset(CHECK, WEIDU)
    assert readypresets.said(one, {"stratagems": Copy("v35.21")}) == \
        readypresets.WORDS[readypresets.ACCEPTED] == readypresets.said(one)
    assert readypresets.said(one, {"stratagems": Copy("35.22")}) == \
        (readypresets.WORDS[readypresets.ACCEPTED] + " And not with the copies you have, or it is "
         "not known: it was tried with SCS 35.21 (you have 35.22).")
    assert "does not say its version" in readypresets.said(one, {"stratagems": Copy(None)})


def test_a_mod_that_says_one_version_at_every_commit_is_told_by_the_commit():
    mod = {"name": "Fix", "version": "Beta 2, 6616176", "tp2": "eefixpack",
           "tp2_version": "Beta 2", "commit": "6616176"}
    one = preset(CHECK, mods=[mod])
    said = lambda source: readypresets.said(one, {"eefixpack": Copy("Beta 2", source)})  # noqa: E731
    assert said("https://x/archive/6616176a3e77.zip") == readypresets.said(one)
    assert "yours is another commit" in said("https://x/archive/" + "a" * 40 + ".zip")
    assert "is not known" in said("")
    assert "is not known" in said("master https://api.github.com/repos/x/y/zipball/master")


@pytest.mark.parametrize("text,made", [
    ("Force_Difficulty_Widget = 1\r\nother=0", True), ("[a]\nforce_difficulty_widget=1\t", True),
    # each as SCS 35.21 takes it, measured with WeiDU 251
    ("Force_Difficulty_Widget = 1 ; yes", False), ('Force_Difficulty_Widget = "1"', False),
    (" Force_Difficulty_Widget = 1", False), ("\ufeffForce_Difficulty_Widget = 1", False),
    ("\ufeff[a]\r\nForce_Difficulty_Widget = 1", True), ("[a]\rForce_Difficulty_Widget = 1\r", False),
    ("/*\nForce_Difficulty_Widget = 1\n*/", True),
    ("Force_Difficulty_Widget = 1".encode("utf-16").decode("latin-1"), False),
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
    assert len(say([one, {**one, "kind": "windows"}], PLAN, done, {}, {})) == 1
    assert "\"X\"" in say([one], PLAN, done, {}, {})[0]
    assert ["order" in line for line in say([one], PLAN[::-1], done, {}, {})] == [False, True]
    assert "stratagems.ini write" in say([one], PLAN, left, {}, {})[-1]
    # changed after: no preset any more, and the setting is still needed
    assert len(say([one], PLAN[1:], left, {}, {})) == 1
    # the one for the player's own kind of game speaks, where two have the list
    yours = {"BG2:EE": Game("windows", "2.7")}
    (line,) = say([one, {**one, "kind": "windows", "name": "Y"}], PLAN, done, {}, yours)
    assert '"Y"' in line and "not for it" not in line
    (line,) = say([one], PLAN, done, {}, yours)
    assert "one of the Windows games" in line and readypresets.WORDS[readypresets.ACCEPTED] not in line
    assert say([one], EXAMPLE, left, {}, {}) == []              # without the mod it is for


def test_what_a_choice_was_begun_from_is_compared_with_the_programs_own_copy():
    ours = OURS[0]
    begun = FromPreset(ours["id"], ours["revision"], "A name of their own")
    whole = readypresets.parts(ours)
    assert ("eefixpack", 0, True) in whole and ("eefixpack", 0, False) in whole
    scs = {part for part in whole if part[0] == "stratagems"}
    say = lambda what, listed=whole: readypresets.compared(begun, OURS, what, listed)  # noqa: E731
    assert say(whole) == f'The ready preset "{ours["name"]}", as it is.'
    # not in today's list: not the player's change, and not "as it is" either
    said = say(whole - scs, whole - scs)
    assert "65 of its 79 components: the others are not in today's list" in said
    assert "and changed" not in said and "as it is" not in said
    said = say(whole - scs - {("eet", 100, False)}, whole - scs)
    assert "and changed" in said and "14 of its 79" in said
    assert "and changed" in say(whole - scs)                    # unticked
    assert "and changed" in say(whole | {("x", 1, False)})
    assert "and changed" in say({(key, number, False) for key, number, _copy in whole})
    for other in (FromPreset(ours["id"], 99, "N"), FromPreset("gone", 1, "N")):
        said = readypresets.compared(other, OURS, whole, whole)
        assert '"N"' in said and "not known here" in said
    one = preset(CHECK, id=ours["id"], revision=1)
    said = readypresets.before_installing([one], EXAMPLE, lambda _n: None, {}, {},
                                          FromPreset(one["id"], 1, "X"))
    assert len(said) == 1 and "and changed" in said[0]


def test_it_is_noted_beside_the_selection_and_keeps_what_else_is_there(tmp_path):
    folder, path = str(tmp_path), tmp_path / api.NOTES_FILE
    api.note_preset(folder, None)
    assert not path.exists() and api.noted_preset(folder, "EET") is None      # no file for nothing
    path.write_text(json.dumps({"schema_version": 1, "taken_out": [], "later": 5}))
    one = {"id": "a", "revision": 2, "name": "A", "said": "not written"}
    api.note_preset(folder, one)
    kept = json.loads(path.read_text())
    assert kept["later"] == 5 and kept["preset"] == {"id": "a", "revision": 2, "name": "A"}
    assert api.noted_preset(folder, "EET") == kept["preset"]
    api.note_preset(folder, {**one, "id": OURS[0]["id"]})
    assert api.noted_preset(folder, "eet") and api.noted_preset(folder, "BGEE") is None
    api.note_preset(folder, None)
    assert "preset" not in json.loads(path.read_text())
    newer = json.dumps({"schema_version": 2})
    path.write_text(newer)
    api.note_preset(folder, one)                    # a newer version's: left as it is
    assert path.read_text() == newer and api.noted_preset(folder, "EET") is None


@pytest.mark.parametrize("raw", [5, [], {}, {"id": "a", "revision": True, "name": "A"},
                                 {"id": "a", "revision": 1, "name": None},
                                 {"id": "\ud800", "revision": 1, "name": "A"}])
def test_a_note_that_is_not_one_is_passed_over(raw):
    assert from_preset({"preset": raw}) is None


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


def test_the_error_a_player_will_see_is_said_with_the_button_not_to_press():
    """BWS-NG's rule on these two marks as recommended what empties the second."""
    both = [each for each in OURS if {"infinityui", "hiddengameplayoptions"}
            <= {mod["tp2"] for mod in each["mods"]}]
    assert both
    for each in both:
        said = next(line for line in each["warnings"] if "infinity_ui and HiddenGameplayOptions" in line)
        assert "press Accept..." in said and "Do NOT press Deselect" in said
        # what is known is what the mod's own installer says, not when the rule was written
        assert "own installer" in said and "older" not in said
        # the author's word, said as that
        assert "the author's word" in said and "fully compatible" in said and "In a real game nobody has tried" in said


def test_the_presets_of_the_documents_are_read_and_name_each_component_once():
    """C2 gave EEex #0 the name of #1: the check of the names then left it out,
    and SadoEE with it."""
    folder = os.path.join(os.path.dirname(__file__), "..", "docs", "presets")
    names = sorted(os.listdir(folder))
    assert names
    for name in names:
        with open(os.path.join(folder, name), encoding="utf-8") as fh:
            text = fh.read()
        assert parse_selection(text).installs
        for install in json.loads(text)["installs"]:
            said = [(each["tp2"], each["label"]) for each in install["components"]]
            assert all(label for _tp2, label in said)
            assert len(set(said)) == len(said), name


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
    (one,) = api.ready_presets("EET", platform="linux")
    assert "cannot tell" in one["game"][0]
    assert api.ready_presets("EET", platform="win32") == []         # no native Linux game there
    assert one["kind"] == "Native Linux games" and one["proven"] is False
    assert "Never installed in a real one." in one["said"]
    game, mods, plan = tmp_path / "game", tmp_path / "Mods", tmp_path / "plan"
    for folder in (game, mods / "stratagems", plan):
        folder.mkdir(parents=True)
    (game / "BaldursGateII").write_bytes(b"")
    (mods / "stratagems" / "setup-stratagems.tp2").write_text(
        "BACKUP ~x~\nAUTHOR ~x~\nVERSION ~35.22~\nBEGIN ~A~\n")
    (one,) = api.ready_presets("EET", str(game), str(mods), platform="linux")
    assert one["kind"] == "Native Linux games" and "you have 35.22" in one["said"]
    for name, which in (("WeiDU-BGEE.log", "BGEE"), ("WeiDU.log", "EET")):
        (plan / name).write_text("".join(
            f"~{tp2}~ #0 #{number} // x\n" for on, tp2, number in readypresets.selected(ours)
            if on == which))
    monkeypatch.setattr(api, "_PLATFORM", "linux")
    said = api.install_preset_notes(str(plan), str(mods))
    assert said[0].startswith("this is the ready preset") and "stratagems.ini" in said[-1]
    # the folders may change after the choice
    project = tmp_path / "project"
    other = tmp_path / "bg1"
    other.mkdir()
    levels = {str(game): "2.7", str(other): "2.7"}
    monkeypatch.setattr(api.gamedir, "patch_level", lambda folder: levels[folder])
    api.save_project(str(project), "EET", bgee_dir=str(other), bg2ee_dir=str(game))
    begun = {"id": ours["id"], "revision": ours["revision"], "name": ours["name"]}
    look = lambda: api.install_preset_notes(str(plan), str(mods), str(project))  # noqa: E731
    fits = look()
    assert "Never installed in a real one." in fits[0] and api.preset_misfits(begun, str(project)) == ""
    for folder, name in ((str(game), "BG2:EE"), (str(other), "BG:EE")):
        levels[folder] = "2.6"
        said = look()
        assert f"{name} is at patch 2.6" in said[0] and "real one" not in said[0]
        assert said[1:] == fits[1:]                              # the setting is said all the same
        assert f"{name} is at patch 2.6" in api.preset_misfits(begun, str(project))
        levels[folder] = "2.7"
    for where, name in ((game, "BG2:EE"), (other, "BG:EE")):
        (where / "BaldursGateII").unlink(missing_ok=True)
        (where / "baldur.exe").write_bytes(b"")
        said = look()
        assert f"{name} in your folder is one of the Windows games" in said[0]
        assert "real one" not in said[0] and "stratagems.ini" in said[-1]
        assert f"{name} in your folder" in api.preset_misfits(begun, str(project))
        (where / "baldur.exe").unlink()
        (where / "BaldursGateII").write_bytes(b"")
    # begun from it and changed since: from the project's own note
    api.note_preset(str(project), begun)
    log = plan / "WeiDU.log"
    log.write_text(log.read_text().replace("#6570", "#6571"))
    levels[str(game)] = "2.6"
    said = look()
    assert "and changed" in said[0] and "BG2:EE is at patch 2.6" in said[0]
    (game / "BaldursGateII").rename(game / "Baldur.exe")
    assert api.ready_presets("EET", str(game), platform="linux") == []     # none for Windows yet
    monkeypatch.setattr(readypresets, "OFFERED_FROM", readypresets.PLAYED)
    assert look() == [] and api.ready_presets("EET") == []


def test_where_a_copy_came_from_is_read_from_what_was_downloaded(tmp_path, monkeypatch):
    folder = tmp_path / "eefixpack"
    folder.mkdir()
    (folder / "setup-eefixpack.tp2").write_text(
        "BACKUP ~x~\nAUTHOR ~x~\nVERSION ~Beta 2 - Working Master~\nBEGIN ~A~\n")
    url = "https://github.com/x/y/archive/6616176a3e772c15546e5cf582999f1ec085b055.zip"
    monkeypatch.setattr(api, "_fetched_copies", lambda _t: {"eefixpack": {"url": url, "version": None}})
    assert api._copies_of(OURS, str(tmp_path)) == {
        "eefixpack": Copy("Beta 2 - Working Master", url)}
