"""
BWS-NG's per-mod records as the third source of components (ADR-0096): 435 of
1,151 EET mods could not be chosen, having none before they were downloaded.
"""
import io
import json
import os
from pathlib import Path

import pytest

from iemod_fetch import api, choices
from iemod_fetch.errors import ConfigError

RECORD = {
    "name": "Lantern Camp", "tp2": "lantern",
    "components": {
        "choice_1": {"type": "muc", "components": ["0", "4"],
                     "labels": {"0": "LC-PLAIN", "4": "LC-BRIGHT"}},
        "10": {"type": "std", "label": "LC-CAMP"},
        "11": {"type": "std", "label": "LC-MERCHANT"},
        "99": {"type": "dwn"},
    },
    "translations": {
        "en_US": {"components": {"choice_1": "Lamp", "0": "Plain lamp", "4": "Bright lamp",
                                 "10": "Camp"}},
        "it_IT": {"components": {"10": "Accampamento"}},
    },
}
GUESS = "lantern/lantern.tp2"


def test_the_record_gives_numbers_names_and_groups():
    [tp2] = choices.from_bws([RECORD])["lantern"]
    assert (tp2.tp2, tp2.origin) == (GUESS, "bws-ng")
    assert [(c.number, c.name, c.subgroup, c.exclusive) for c in tp2.components] == [
        (0, "Plain lamp", "Lamp", "muc:choice_1"),
        (4, "Bright lamp", "Lamp", "muc:choice_1"),
        (10, "Camp", "", ""),
        (11, "LC-MERCHANT (BWS-NG has no name for it)", "", "")]
    [italian] = choices.from_bws([RECORD], ["it_IT"])["lantern"]
    assert [c.name for c in italian.components][2:3] == ["Accampamento"]


def test_the_mods_own_tp2_then_krion64_come_first():
    other = {"lantern": [choices.ModTp2("lantern/setup-lantern.tp2", "krion64", [])]}
    bws = choices.from_bws([RECORD])
    assert choices.merged({}, {}, bws)["lantern"][0].origin == "bws-ng"
    assert choices.merged({}, other, bws)["lantern"][0].origin == "krion64"
    assert choices.merged(other, {}, bws)["lantern"][0].tp2 == "lantern/setup-lantern.tp2"


def mods_folder(tmp_path, *files):
    for name in files:
        path = tmp_path / "Mods" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("BACKUP ~x~\n")
    (tmp_path / "Mods").mkdir(exist_ok=True)
    return str(tmp_path / "Mods")


@pytest.mark.parametrize("files, found, said", [
    (["Lantern/Setup-Lantern.tp2"], "Lantern/Setup-Lantern.tp2", None),
    (["lantern/lantern.tp2"], "lantern/lantern.tp2", None),
    ([], GUESS, "download it first"),
    (["lantern/lantern.tp2", "lantern/setup-lantern.tp2"], GUESS, None),
])
def test_a_presumed_name_is_the_file_that_came_or_is_said(tmp_path, files, found, said):
    real, problem = api._real_tp2(mods_folder(tmp_path, *files), GUESS, {GUESS})
    assert real == found
    assert (problem is None) if said is None else (said in problem)


def test_two_files_that_could_be_it_are_said(tmp_path):
    """Two names apart by their capitals are two files on Linux, and one on
    Windows and macOS, which then is the file that came."""
    target = mods_folder(tmp_path, "lantern/setup-lantern.tp2", "lantern/Setup-Lantern.tp2")
    there = os.listdir(tmp_path / "Mods" / "lantern")
    real, said = api._real_tp2(target, GUESS, {GUESS})
    if len(there) == 2:
        assert real == GUESS and "two tp2 files" in said
    else:
        assert (real, said) == (f"lantern/{there[0]}", None)


def test_a_name_that_was_read_is_left_alone_when_the_mod_is_not_there(tmp_path):
    assert api._real_tp2(mods_folder(tmp_path), "ub/setup-ub.tp2", set()) \
        == ("ub/setup-ub.tp2", None)


def project(tmp_path):
    records = tmp_path / "bws" / "mods"
    records.mkdir(parents=True)
    (records / "lantern.json").write_text(json.dumps(RECORD))
    krion = tmp_path / "krion"
    (krion / "mods").mkdir(parents=True)
    (krion / "categories.json").write_text(json.dumps({"categories": {"QUESTS": {}}}))
    return {"folder": str(tmp_path), "mod_db": str(records), "order_catalogue": str(krion),
            "data_dir": str(tmp_path / "no-cache"), "target": str(tmp_path / "Mods")}


def test_a_presumed_name_never_reaches_an_install_log(tmp_path):
    given = project(tmp_path)
    mods_folder(tmp_path)
    with pytest.raises(ConfigError, match="download it first"):
        api.write_install_plan("BG2EE", [(GUESS, 10)], **given)
    mods_folder(tmp_path, "lantern/setup-lantern.tp2")
    result = api.write_install_plan("BG2EE", [(GUESS, 10)], **given)
    [log] = result["logs"]
    with open(log, encoding="utf-8") as fh:
        text = fh.read().lower()
    assert "~lantern\\setup-lantern.tp2~" in text.replace("/", "\\")
    assert os.path.basename(log).startswith("WeiDU")


def test_a_mod_with_only_a_bws_record_can_be_chosen(tmp_path):
    given = project(tmp_path)
    mods = api.mod_choices("BG2EE", catalogues=[], mod_db=given["mod_db"],
                           krion=given["order_catalogue"], data_dir=given["data_dir"])
    [lantern] = [m for m in mods if m["key"] == "lantern"]
    assert [(t["origin"], t["tp2"], len(t["components"])) for t in lantern["tp2s"]] \
        == [("bws-ng", GUESS, 4)]


def test_a_number_the_downloaded_mod_no_longer_has_is_said(tmp_path):
    given = project(tmp_path)
    mods_folder(tmp_path)
    (tmp_path / "Mods" / "lantern").mkdir()
    (tmp_path / "Mods" / "lantern" / "setup-lantern.tp2").write_text(
        "BACKUP ~lantern/backup~\nAUTHOR ~a~\nBEGIN ~Camp~ DESIGNATED 10\n")
    found = api.selection_refusals("BG2EE", [(GUESS, 10), (GUESS, 11)], **given)
    assert "#11" in json.dumps(found) and "no component" in json.dumps(found)


# ----------------------------------------------- the review of 3432d6c
def staged(tmp_path, ten="Camp", extra=""):
    mods_folder(tmp_path)
    (tmp_path / "Mods" / "lantern").mkdir(exist_ok=True)
    (tmp_path / "Mods" / "lantern" / "setup-lantern.tp2").write_text(
        f"BACKUP ~lantern/backup~\nAUTHOR ~a~\nBEGIN ~{ten}~ DESIGNATED 10\n{extra}")


@pytest.mark.parametrize("label, now, changed", [
    ("Camp", "Camp", False),
    ("Camp", "Missing icon frames", True),           # the number means something else
    ("Accampamento", "Camp", False),                 # another language, the same component
    ("A shorter word for the camp", "Camp", False),  # krion64's own wording
])
def test_a_number_that_now_means_something_else_is_found(tmp_path, label, now, changed):
    given = project(tmp_path)
    staged(tmp_path, now)
    found = api.changed_components([(GUESS, 10)], {(GUESS, 10): label}, given["target"],
                                   given["mod_db"])
    assert (found == {(GUESS, 10): api.NameCheck(label, now)}) if changed else found == {}


def test_the_plan_never_writes_the_old_name_on_the_new_component(tmp_path):
    given = project(tmp_path)
    staged(tmp_path, "Missing icon frames")
    with pytest.raises(ConfigError, match="Missing icon frames"):
        api.write_install_plan("BG2EE", [(GUESS, 10)], {(GUESS, 10): "Camp"}, **given)


def command_line(tmp_path, given, **more):
    catalogue = tmp_path / "lcc.json"
    catalogue.write_text(json.dumps({"mods": [{"tp2": "lantern", "name": "Lantern Camp"}]}))
    selection = tmp_path / "selection.json"
    selection.write_text(json.dumps({"schema_version": 1, "installs": [
        {"game": "BG2EE", "components": [{"tp2": GUESS, "component": 10, "label": "Camp"}]}]}))
    out = io.StringIO()
    settings = api.Settings(selection=str(selection), manifest=None, catalogue=[str(catalogue)], mod_db=given["mod_db"],
                            order_catalogue=given["order_catalogue"], target=given["target"],
                            data_dir=given["data_dir"], check_only=True, no_update_data=True,
                            no_discovery=True, plan_order=str(tmp_path / "plan"), **more)
    return api.run(settings, out), out.getvalue()


def test_the_command_line_plans_and_says_what_is_not_downloaded(tmp_path, capsys):
    given = project(tmp_path)
    mods_folder(tmp_path)
    outcome, _out = command_line(tmp_path, given)
    assert "download it first" in capsys.readouterr().err
    [log] = (tmp_path / "plan").glob("WeiDU*.log")
    lines = log.read_text().splitlines()
    assert not any(line.startswith("~lantern") for line in lines)     # never presumed
    assert any("download it first" in line for line in lines if line.startswith("//"))
    assert outcome is not None


def test_the_command_line_realigns_what_was_downloaded(tmp_path, capsys):
    given = project(tmp_path)
    staged(tmp_path)
    command_line(tmp_path, given)
    [log] = (tmp_path / "plan").glob("WeiDU*.log")
    assert "~lantern/setup-lantern.tp2~" in log.read_text().lower()


def test_no_installer_is_written_while_a_name_is_presumed(tmp_path):
    given = project(tmp_path)
    mods_folder(tmp_path)
    command_line(tmp_path, given, emit_installer=True)
    assert not list((tmp_path / "plan").glob("install*.sh"))


@pytest.mark.parametrize("bad", [
    {"choice_1": {"type": "muc", "components": [{}]}},
    {"choice_1": {"type": "muc", "components": 7, "labels": []}},
    {"10": "text"},
])
def test_a_bad_record_is_passed_over(bad):
    found = choices.from_bws([{"tp2": "broken", "components": bad}, RECORD])
    assert "lantern" in found and "broken" not in found


@pytest.mark.parametrize("game, numbers", [
    ("BGEE", [10]), ("BG2EE", [11]), ("EET", [10, 11]), (None, [10, 11])])
def test_a_component_not_for_the_game_is_not_offered(game, numbers):
    record = {"tp2": "lantern", "components": {
        "10": {"type": "std", "games": ["bgee", "eet"]},
        "11": {"type": "std", "games": ["bg2ee", "eet"]}}}
    [tp2] = choices.from_bws([record], game=game)["lantern"]
    assert [c.number for c in tp2.components] == numbers


def test_a_chosen_file_that_is_there_is_not_refused(tmp_path):
    target = mods_folder(tmp_path, "lantern/lantern.tp2", "lantern/setup-lantern.tp2")
    assert api._real_tp2(target, GUESS, {GUESS}) == (GUESS, None)


def test_a_mod_there_under_another_file_name_says_what_was_found(tmp_path):
    target = mods_folder(tmp_path, "lantern/px_lantern.TP2")
    _path, said = api._real_tp2(target, GUESS, {GUESS})
    assert "px_lantern.TP2" in said


def test_eeex_and_a_native_linux_game_are_said_when_chosen(tmp_path):
    game = tmp_path / "game"
    game.mkdir()
    (game / "BaldursGateII").write_bytes(b"")
    api.save_project(str(tmp_path), "BG2EE", None, str(game))
    assert "native Linux" in api.loader_note(str(tmp_path), [("EEex/EEex.tp2", 1)], [])
    needs = [{"kind": "depends", "right": {"mod": "EEex", "chosen": []}}]
    assert "native Linux" in api.loader_note(str(tmp_path), [(GUESS, 10)], needs)
    assert api.loader_note(str(tmp_path), [(GUESS, 10)], []) == ""
    (game / "Baldur.exe").write_bytes(b"")              # the Windows game, through Proton
    assert api.loader_note(str(tmp_path), [("EEex/EEex.tp2", 1)], []) == ""


def test_a_mod_krion64_lists_is_not_presumed(tmp_path):
    given = project(tmp_path)
    assert api._presumed_tp2s(given["mod_db"], given["order_catalogue"]) == {GUESS}
    (tmp_path / "krion" / "mods" / "lantern.json").write_text(json.dumps(
        {"t": "lantern", "co": [{"n": "Camp", "cn": 10, "wc": 10,
                                 "wp": "lantern/setup-lantern.tp2"}]}))
    assert api._presumed_tp2s(given["mod_db"], given["order_catalogue"]) == set()


def test_a_tp2_in_capitals_is_found_and_keeps_its_name(tmp_path):
    target = mods_folder(tmp_path, "Lantern/SETUP-LANTERN.TP2")
    assert api._real_tp2(target, GUESS, {GUESS}) == ("Lantern/SETUP-LANTERN.TP2", None)


def test_the_labels_follow_the_realigned_file(tmp_path):
    target = mods_folder(tmp_path, "lantern/setup-lantern.tp2")
    chosen, labels, unsettled = api._realigned(target, [(GUESS, 10)], {(GUESS, 10): "Camp"},
                                               {GUESS})
    assert chosen == [("lantern/setup-lantern.tp2", 10)] and unsettled == []
    assert labels == {("lantern/setup-lantern.tp2", 10): "Camp"}


def test_the_mod_list_takes_the_players_language_from_the_record(tmp_path):
    given = project(tmp_path)
    mods = api.mod_choices("BG2EE", catalogues=[], mod_db=given["mod_db"],
                           krion=given["order_catalogue"], data_dir=given["data_dir"],
                           preferences=["it_IT"])
    names = [c["name"] for m in mods if m["key"] == "lantern" for c in m["tp2s"][0]["components"]]
    assert "Accampamento" in names


# ----------------------------------------------- the review of 644b50c
def tp2_of(tmp_path, *names, languages=""):
    """A staged lantern mod whose component n + 10 is called names[n]."""
    given = project(tmp_path)
    mods_folder(tmp_path)
    folder = tmp_path / "Mods" / "lantern"
    folder.mkdir(exist_ok=True)
    (folder / "setup-lantern.tp2").write_text(
        "BACKUP ~lantern/backup~\nAUTHOR ~a~\n" + languages
        + "".join(f"BEGIN ~{n}~ DESIGNATED {10 + i}\n" for i, n in enumerate(names)))
    return given


def checked(given, chosen):
    return api.changed_components([(GUESS, n) for n in chosen],
                                  {(GUESS, n): label for n, label in chosen.items()},
                                  given["target"], given["mod_db"])


def test_two_numbers_swapped_are_seen_whatever_bws_says(tmp_path):
    """krion64 lists #10 and #11 the other way round; BWS-NG agrees with the tp2."""
    given = tp2_of(tmp_path, "Camp", "Quick menu")
    found = checked(given, {10: "Quick menu", 11: "Camp"})
    assert {(n, c.to) for (_tp2, n), c in found.items()} == {(10, 11), (11, 10)}


def test_a_name_several_numbers_share_moves_nothing(tmp_path):
    given = tp2_of(tmp_path, "Camp", "Install", "Install")
    # no move can be told from it, and BWS-NG's name for #10 is the tp2's
    assert checked(given, {10: "Install"}) == {}


@pytest.mark.parametrize("label", ["Camp", "  camp ", "Camp!", "C-a-m-p",
                                   "LC-CAMP (BWS-NG has no name for it)"])
def test_spacing_punctuation_and_no_name_raise_nothing(tmp_path, label):
    given = tp2_of(tmp_path, "Camp" if "BWS" not in label else "Other")
    assert checked(given, {10: label}) == {}


def test_a_rewording_is_kept_under_the_mods_name(tmp_path):
    record = json.loads(json.dumps(RECORD))
    record["translations"] = {"en_US": {"components": {"10": "The old camp of Imoen"}}}
    given = tp2_of(tmp_path, "The camp of Imoen")
    (tmp_path / "bws" / "mods" / "lantern.json").write_text(json.dumps(record))
    assert checked(given, {10: "The old camp of Imoen"})[GUESS, 10].reworded
    result = api.write_install_plan("BG2EE", [(GUESS, 10)],
                                    {(GUESS, 10): "The old camp of Imoen"}, **given)
    text = Path(result["logs"][0]).read_text(encoding="utf-8")
    assert "The camp of Imoen" in text and "old camp" not in text


def test_the_command_line_does_not_plan_a_number_that_changed(tmp_path, capsys):
    given = tp2_of(tmp_path, "Missing icon frames")
    command_line(tmp_path, given)                   # chosen as "Camp"
    [log] = (tmp_path / "plan").glob("WeiDU*.log")
    lines = log.read_text().splitlines()
    assert not any("lantern" in line.lower() for line in lines if line.startswith("~"))
    assert any(line.startswith("//") and "choose it again" in line for line in lines)
    assert len(list((tmp_path / "plan").glob("WeiDU*.log"))) == 1


def test_eeex_quick_menu_alone_says_nothing(tmp_path):
    """Unless the list it was chosen from names #0 "EEex", as krion64 does."""
    game = tmp_path / "game"
    game.mkdir()
    (game / "BaldursGateII").write_bytes(b"")
    api.save_project(str(tmp_path), "BG2EE", None, str(game))
    assert api.loader_note(str(tmp_path), [("EEex/EEex.tp2", 0)], []) == ""
    old = api.loader_note(str(tmp_path), [("EEex/EEex.tp2", 0)], [], None,
                          {("EEex/EEex.tp2", 0): "EEex"})
    assert "needs EEex" in old


def test_a_mod_with_nothing_for_the_game_says_so(tmp_path):
    given = project(tmp_path)
    (tmp_path / "bws" / "mods" / "lantern.json").write_text(json.dumps(
        {"tp2": "lantern", "components": {"10": {"type": "std", "games": ["bg2ee"]}}}))
    [mod] = [m for m in api.mod_choices("BGEE", catalogues=[], mod_db=given["mod_db"],
                                        krion=given["order_catalogue"],
                                        data_dir=given["data_dir"]) if m["key"] == "lantern"]
    assert mod["none_for_game"] and mod["tp2s"] == []


def test_a_long_choice_reads_each_file_once(tmp_path, monkeypatch):
    """Row by row it took 14.6 s for 60 lines of a selection log."""
    titles = [f"Camp {n}" for n in range(60)]
    given = tp2_of(tmp_path, *titles)
    real, read = api._text_under, []
    monkeypatch.setattr(api, "_text_under",
                        lambda folder, path: read.append(path) or real(folder, path))
    assert checked(given, {10 + i: title for i, title in enumerate(titles)}) == {}
    assert len(read) == len(set(read)) <= 2


def native(tmp_path):
    game = tmp_path / "game"
    game.mkdir(exist_ok=True)
    (game / "BaldursGateII64").write_bytes(b"")
    api.save_project(str(tmp_path), "BG2EE", None, str(game))
    return game


def test_eeex_own_number_is_read_from_the_copy_that_came(tmp_path):
    """#0 was EEex itself until v0.11; from v1.0.0 it is a menu."""
    native(tmp_path)
    assert api.loader_note(str(tmp_path), [("EEex/EEex.tp2", 0)], []) == ""
    folder = Path(api.project_settings(str(tmp_path)).target) / "EEex"
    folder.mkdir(parents=True)
    (folder / "EEex.tp2").write_text(
        "BACKUP ~EEex/backup~\nAUTHOR ~a~\nBEGIN ~EEex~ DESIGNATED 0\n"
        "COPY ~EEex/loader~ ~.~\n")
    assert "needs EEex" in api.loader_note(str(tmp_path), [("EEex/EEex.tp2", 0)], [])
    assert api.loader_note(str(tmp_path), [("EEex/EEex.tp2", 1)], []) == ""


@pytest.mark.parametrize("rule, optional, number, said", [
    ("lantern(10):eeex(0)", True, 10, True),
    ("lantern(-):eeex(1)", True, 11, True),
    ("lantern(10):eeex(0)", True, 11, False),       # another component
    ("lantern(10):other(0)", True, 10, False),
    ("lantern(10):eeex(0)", False, 10, False),      # needed: the findings say it
])
def test_a_mod_that_can_use_eeex_is_said_on_native_linux(tmp_path, rule, optional, number,
                                                         said):
    """plaguewielder and poisoned_pathways, which BWS-NG only advises."""
    native(tmp_path)
    records = tmp_path / "mods-db"
    records.mkdir()
    (records / "lantern.json").write_text(json.dumps(
        {"tp2": "lantern", "rules": {"dependencies": [{"rule": rule, "optional": optional}]}}))
    note = api.loader_note(str(tmp_path), [(GUESS, number)], [], str(records))
    assert ("lantern can also use EEex" in note) == said and bool(note) == said


# ----------------------------------------------- the review of 44a9cb5
def test_the_mod_list_reads_bws_records_once(tmp_path, monkeypatch):
    """Once per mod of the EET list, it took 15 s and not 0.6."""
    given = project(tmp_path)
    catalogue = tmp_path / "lcc.json"
    catalogue.write_text(json.dumps(
        {"mods": [{"tp2": f"other{n}", "name": f"Other {n}"} for n in range(20)]}))
    real, read = api._json_records, []
    monkeypatch.setattr(api, "_json_records",
                        lambda folder: read.append(folder) or real(folder))
    api.mod_choices("EET", catalogues=[str(catalogue)], mod_db=given["mod_db"],
                    krion=given["order_catalogue"], data_dir=given["data_dir"])
    assert read.count(given["mod_db"]) == 1


@pytest.mark.parametrize("label, now, unsure", [
    ("Merchant", "Something else entirely", True),
    ("Completely gone", "Alpha portrait", True),
    ("The merchant's wares", "New wares for merchants", False),     # a word of it is there
    ("One merchant", "Many things a camp has: food, beds, and also a merchant of rare goods", False),
    ("Mercante", "Marchand", False),                # none is, and they are much alike
    ("An elf", "Something else entirely", False),   # no word to compare
    ("Merchant", "", False),                        # nor a name in the mod
    ("part 0", "@910000", False),                   # a string's number is no name
    ("Merchant", "@-7", False)])
def test_a_number_bws_gives_no_name_is_said_when_nothing_is_alike(tmp_path, label, now, unsure):
    """Kept, and never said to be another: nothing here can tell."""
    given = tp2_of(tmp_path, "Camp", now)      # #11: LABEL only
    (tmp_path / "bws" / "mods" / "lantern.json").write_text(json.dumps(
        {"tp2": "lantern", "components": {"11": {"type": "std", "label": "LC-MERCHANT"}}}))
    assert checked(given, {11: label}) == ({(GUESS, 11): api.NameCheck(
        label, now, reworded=True, unsure=True)} if unsure else {})


@pytest.mark.parametrize("group, title", [("@910000", "@910002"), ("Tweaks", "@1"), ("@0", "Wares")])
def test_a_name_that_is_in_part_a_strings_number_is_not_compared(tmp_path, group, title):
    """Said by the packages' tests: "the downloaded mod has "@0 -> @1" there"."""
    given = tp2_of(tmp_path, "Camp", f"{title}~ SUBCOMPONENT ~{group}")
    assert checked(given, {11: "Merchant"}) == {}


def test_a_word_of_the_name_is_looked_for_in_every_language(tmp_path):
    titles = {api._name_key("Something else entirely"), api._name_key("Le marchand du camp")}
    assert api._nothing_alike("Wares of the inn", titles)
    assert not api._nothing_alike("Marchands et auberges", titles)


@pytest.mark.parametrize("swapped, unsure", [(True, {10}), (False, set())])
def test_a_different_name_bws_agrees_with_is_said_where_a_number_moved(
        tmp_path, swapped, unsure):
    """mih_ip: krion64 had another component at #5, BWS-NG the tp2's: silent."""
    given = tp2_of(tmp_path, "Camp", "Quick menu", "Planescape Torment items")
    record = json.loads(json.dumps(RECORD))
    record["translations"] = {"en_US": {"components": {"10": "Camp"}}}
    (tmp_path / "bws" / "mods" / "lantern.json").write_text(json.dumps(record))
    chosen = {10: "Healing potions work as in Pen and Paper"}
    if swapped:
        chosen[11] = "Planescape Torment items"     # it is #12's
    found = checked(given, chosen)
    assert {n for (_tp2, n), c in found.items() if c.unsure} == unsure
    assert all(c.reworded and "check it" in c.said(GUESS, n)
               for (_tp2, n), c in found.items() if c.unsure)


@pytest.mark.parametrize("label, now, reworded", [
    ("Party 1", "Party 2", False),
    ("Party of 6 members", "Party of 6 member", True),
    # 0.6 alike and not 0.9: the same component, said otherwise
    ("A camp with a fire", "The camp and its fire", True),
    ("Camp with a fire", "Camp of the merchant", False),            # about half alike
])
def test_names_apart_by_their_figures_are_two_components(label, now, reworded):
    assert (api._alike(label, now) >= api._REWORDED) is reworded


def by_reference(tmp_path, text):
    """`BEGIN ~@1~` is the text "@1"; unquoted, it is the reference."""
    path = tmp_path / "Mods" / "lantern" / "setup-lantern.tp2"
    path.write_text(path.read_text().replace(f"~{text}~", text))


def test_a_name_in_a_later_language_is_the_same_component(tmp_path):
    given = tp2_of(tmp_path, "@1", languages=(
        "LANGUAGE ~English~ ~english~ ~lantern/en.tra~\n"
        "LANGUAGE ~Deutsch~ ~german~ ~lantern/de.tra~\n"))
    by_reference(tmp_path, "@1")
    (tmp_path / "Mods" / "lantern" / "en.tra").write_text("@1 = ~Camp~\n")
    (tmp_path / "Mods" / "lantern" / "de.tra").write_text("@1 = ~Lagerplatz~\n")
    # BWS-NG's name is an older one: only the German title says it is the same
    (tmp_path / "bws" / "mods" / "lantern.json").write_text(json.dumps(
        {"tp2": "lantern", "translations": {"en_US": {"components": {"10": "Old name"}}}}))
    assert checked(given, {10: "Lagerplatz"}) == {}
    assert (GUESS, 10) in checked(given, {10: "Missing icon frames"})


def test_a_number_with_no_text_in_the_mod_claims_nothing(tmp_path):
    given = tp2_of(tmp_path, "@7")
    by_reference(tmp_path, "@7")
    assert checked(given, {10: "Missing icon frames"}) == {}


def test_the_new_name_replaces_the_comment_never_the_path(tmp_path, capsys):
    record = json.loads(json.dumps(RECORD))
    record["translations"] = {"en_US": {"components": {"10": "lantern camps"}}}
    given = tp2_of(tmp_path, "Lantern camp")
    (tmp_path / "bws" / "mods" / "lantern.json").write_text(json.dumps(record))
    log = tmp_path / "WeiDU.log"
    log.write_text("~lantern/setup-lantern.tp2~ #0 #10 // lantern\n")
    settings = api.Settings(selection=None, manifest=None, catalogue=[],
                            target=given["target"], mod_db=given["mod_db"],
                            order_catalogue=given["order_catalogue"])
    settings.selection_logs = [str(log)]
    api._realign_selection_logs(settings)
    assert log.read_text() == "~lantern/setup-lantern.tp2~ #0 #10 // Lantern camp\n"
    assert "kept" in capsys.readouterr().err


def test_no_installer_is_written_when_a_number_changed(tmp_path):
    given = tp2_of(tmp_path, "Missing icon frames")
    command_line(tmp_path, given, emit_installer=True)
    assert not list((tmp_path / "plan").glob("install*.sh"))


def test_a_component_for_sod_is_offered_for_bgee():
    record = {"tp2": "lantern", "components": {"10": {"type": "std", "games": ["sod"]}}}
    [tp2] = choices.from_bws([record], game="BGEE")["lantern"]
    assert [c.number for c in tp2.components] == [10]


def test_the_rules_are_checked_on_the_logs_as_rewritten(tmp_path, monkeypatch):
    given = tp2_of(tmp_path, "Missing icon frames")         # chosen as "Camp"
    real, seen = api._check_rules, []
    monkeypatch.setattr(api, "_check_rules", lambda settings, installed, stream:
                        seen.append(installed) or real(settings, installed, stream))
    command_line(tmp_path, given)
    assert seen and "lantern" not in str(seen[-1]).lower()


def test_an_installer_is_written_when_nothing_changed(tmp_path):
    """The control of the two refusals: without it they could pass for nothing."""
    given = tp2_of(tmp_path, "Camp")
    command_line(tmp_path, given, emit_installer=True)
    assert list((tmp_path / "plan").glob("install*.sh"))


# ------------------------------------------ the caches of the records' folder
def as_before(path, then):
    """The same times as `then`, whatever the clock did meanwhile."""
    os.utime(path, ns=(then.st_atime_ns, then.st_mtime_ns))


def rewritten(records, name, record):
    """`record` written as `records`/`name`, every time left as it was."""
    path = records / name
    folder, file = os.stat(records), os.stat(path if path.exists() else records)
    path.write_text(json.dumps(record))
    as_before(path, file)
    as_before(records, folder)


@pytest.mark.parametrize("name", ["other.json", "lantern.json"])    # added, changed
def test_a_record_written_without_a_new_folder_time_is_read(tmp_path, name):
    """Windows gave two writes one time: the answer of before was kept."""
    given = project(tmp_path)
    assert api._presumed_tp2s(given["mod_db"], given["order_catalogue"]) == {GUESS}
    rewritten(tmp_path / "bws" / "mods", name,
              {"tp2": "other", "components": {"0": {"type": "std", "label": "A-LONG-LABEL"}}})
    assert "other/other.tp2" in api._presumed_tp2s(given["mod_db"], given["order_catalogue"])


@pytest.mark.parametrize("name", ["other.json", "lantern.json"])
def test_an_optional_use_of_eeex_written_the_same_way_is_read(tmp_path, name):
    given = project(tmp_path)
    assert api._optional_eeex(given["mod_db"]) == frozenset()
    rewritten(tmp_path / "bws" / "mods", name, {"tp2": "other", "rules": {"dependencies": [
        {"rule": "other(0):eeex(0)", "optional": True}]}})
    assert api._optional_eeex(given["mod_db"]) == {("other", 0)}


def both_lists(tmp_path, names):
    """The project with a krion64 record of the same mod, naming `names`."""
    given = project(tmp_path)
    record = {"t": "lantern", "co": [{"cn": number, "n": name, "wp": "lantern/setup-lantern.tp2"}
                                     for number, name in names.items()]}
    (tmp_path / "krion" / "mods" / "lantern.json").write_text(json.dumps(record))
    return given


def listed(given, **more):
    mods = api.mod_choices("BG2EE", catalogues=[], mod_db=given["mod_db"],
                           krion=given["order_catalogue"], data_dir=given["data_dir"], **more)
    [lantern] = [m for m in mods if m["key"] == "lantern"]
    [tp2] = lantern["tp2s"]
    return lantern, {c["number"]: (c["name"], c.get("other_name")) for c in tp2["components"]}


def test_where_the_lists_disagree_bws_ng_names_it_and_the_other_name_is_kept(tmp_path):
    lantern, names = listed(both_lists(tmp_path, {
        0: "Plain lamp!",                        # the same, in other letters
        4: "Merchants sell more arrows",         # another component altogether
        11: "Sells potions"}))                   # BWS-NG has no name: nothing to say
    assert names == {0: ("Plain lamp!", None),
                     4: ("Bright lamp", "Merchants sell more arrows"),
                     11: ("Sells potions", None)}
    assert lantern["names_disputed"] == [4]


def test_a_name_that_is_bws_ngs_own_in_another_language_is_no_disagreement(tmp_path):
    lantern, names = listed(both_lists(tmp_path, {10: "Accampamento"}))
    assert names == {10: ("Camp", None)}
    assert lantern["names_disputed"] == []


@pytest.mark.parametrize("krion, warned", [
    ("Camp", False), ("The camp of the lantern bearers", False), ("Party 2", True)])
def test_a_name_within_the_other_is_no_disagreement(tmp_path, krion, warned):
    lantern, _names = listed(both_lists(tmp_path, {10: krion}))
    assert bool(lantern["names_disputed"]) is warned


def test_the_players_language_is_shown_and_english_is_judged(tmp_path):
    lantern, names = listed(both_lists(tmp_path, {10: "Camp"}), preferences=["it_IT"])
    assert names == {10: ("Camp", None)} and lantern["names_disputed"] == []
    lantern, names = listed(both_lists(tmp_path / "b", {10: "Sells arrows"}),
                            preferences=["it_IT"])
    assert names == {10: ("Accampamento", "Sells arrows")}


def test_a_downloaded_mod_has_no_disagreement(tmp_path):
    given = both_lists(tmp_path, {4: "Merchants sell more arrows"})
    path = tmp_path / "Mods" / "lantern" / "setup-lantern.tp2"
    path.parent.mkdir(parents=True)
    path.write_text('BACKUP ~lantern/backup~\nBEGIN ~Bright~ DESIGNATED 4\n')
    lantern, names = listed(given, target=given["target"])
    assert names == {4: ("Bright", None)} and not lantern["names_disputed"]


def test_the_check_after_a_download_reads_names_beside_a_tp2_backing_up_elsewhere(tmp_path):
    """`BACKUP ~weidu_external/backup/x~`: the .tra files were not found, and no
    number could be said to mean something else."""
    given = project(tmp_path)
    mods_folder(tmp_path)
    folder = tmp_path / "Mods" / "lantern"
    (folder / "tra").mkdir(parents=True)
    (folder / "tra" / "s.tra").write_text("@0 = ~Missing icon frames~\n")
    (folder / "setup-lantern.tp2").write_text(
        "BACKUP ~weidu_external/backup/lantern~\nAUTHOR ~a~\n"
        "LANGUAGE ~en~ ~en~ ~%MOD_FOLDER%/tra/s.tra~\nBEGIN @0 DESIGNATED 10\n")
    found = api.changed_components([(GUESS, 10)], {(GUESS, 10): "Camp"}, given["target"],
                                   given["mod_db"])
    assert found == {(GUESS, 10): api.NameCheck("Camp", "Missing icon frames")}


def test_a_downloaded_mod_weidu_would_reject_is_warned_about(tmp_path):
    given = project(tmp_path)
    mods_folder(tmp_path)
    folder = tmp_path / "Mods" / "lantern"
    folder.mkdir()
    (folder / "setup-lantern.tp2").write_text(
        "BACKUP ~lantern/backup~\nAUTHOR ~a~\nVersion ~1~\nBEGIN ~Camp~ DESIGNATED 10\n")
    mods = api.mod_choices("BG2EE", catalogues=[], mod_db=given["mod_db"],
                           krion=given["order_catalogue"], data_dir=given["data_dir"],
                           target=given["target"])
    [lantern] = [m for m in mods if m["key"] == "lantern"]
    assert any("WeiDU rejects" in text for text in lantern["advisories"])


# ----------------------------------------------- the review of the names (part A)
def renamed(tmp_path, bws_names, krion_co, **languages):
    """The project with these names in BWS-NG's record of lantern (number to
    name, and by language) and these entries in krion64's."""
    given = project(tmp_path)
    record = {"name": "Lantern Camp", "tp2": "lantern",
              "components": {str(n): {"type": "std"} for n in bws_names},
              "translations": {lang: {"components": {str(n): text for n, text in names.items()}}
                               for lang, names in {"en_US": bws_names, **languages}.items()}}
    (tmp_path / "bws" / "mods" / "lantern.json").write_text(json.dumps(record))
    co = [{"wp": "lantern/setup-lantern.tp2", **entry} for entry in krion_co]
    (tmp_path / "krion" / "mods" / "lantern.json").write_text(
        json.dumps({"t": "lantern", "co": co}))
    return given


def test_a_name_bws_ng_gives_another_number_is_a_disagreement_however_alike(tmp_path):
    """Two components swapped (cdtweaks #1101): the names are much alike."""
    healing, heroism = "Sells potions of healing", "Sells potions of heroism"
    lantern, names = listed(renamed(tmp_path, {1: healing, 2: heroism},
                                    [{"cn": 1, "n": heroism}, {"cn": 2, "n": healing}]))
    assert names == {1: (healing, heroism), 2: (heroism, healing)}
    assert lantern["names_disputed"] == [1, 2]


@pytest.mark.parametrize("placeholder", ["@50000", "BG2 Portrait 7", "Portrait 12", ""])
def test_a_placeholder_is_no_name_to_disagree_with(tmp_path, placeholder):
    lantern, names = listed(renamed(tmp_path, {7: "Cernd"}, [{"cn": 7, "n": placeholder}]))
    assert names == {7: ("Cernd", None)} and lantern["names_disputed"] == []


@pytest.mark.parametrize("language, said, warned", [
    ("ru_RU", "Revised Golems", True),          # English left in a Russian file
    ("zh_CN", "灯笼营地", False), ("fr_FR", "Camp de la lanterne", False)])
def test_another_languages_name_excuses_only_what_is_in_that_language(tmp_path, language,
                                                                      said, warned):
    lantern, names = listed(renamed(tmp_path, {2: "Hunted or Hunter?"}, [{"cn": 2, "n": said}],
                                    **{language: {2: said}}))
    assert names[2][0] == "Hunted or Hunter?"
    assert bool(lantern["names_disputed"]) is warned


def test_krion64s_name_is_kept_for_every_name_replaced(tmp_path):
    """What a selection saved before knows the component by."""
    given = renamed(tmp_path, {7: "Cernd", 8: "Edwin"},
                    [{"cn": 7, "n": "BG2 Portrait 7"}, {"cn": 8, "n": "Sells arrows"}])
    mods = api.mod_choices("BG2EE", catalogues=[], mod_db=given["mod_db"],
                           krion=given["order_catalogue"], data_dir=given["data_dir"])
    [tp2] = next(m for m in mods if m["key"] == "lantern")["tp2s"]
    assert [c["krion64_name"] for c in tp2["components"]] == ["BG2 Portrait 7", "Sells arrows"]


def test_a_group_of_krion64s_keeps_krion64s_heading(tmp_path):
    """Which options exclude each other is krion64's: so is what the group is
    called."""
    given = renamed(tmp_path, {1: "Red lamp"},
                    [{"cn": 1, "n": "Sells arrows", "g": 3, "scn": "Colour"}])
    mods = api.mod_choices("BG2EE", catalogues=[], mod_db=given["mod_db"],
                           krion=given["order_catalogue"], data_dir=given["data_dir"])
    [tp2] = next(m for m in mods if m["key"] == "lantern")["tp2s"]
    [component] = tp2["components"]
    assert (component["subgroup"], component["name"]) == ("Colour", "Red lamp")


def test_a_number_bws_ng_lists_for_another_game_is_judged_too(tmp_path):
    """krion64 has it for every game: its name is compared all the same."""
    given = renamed(tmp_path, {9: "Hunted or Hunter?"}, [{"cn": 9, "n": "Sells arrows"}])
    path = tmp_path / "bws" / "mods" / "lantern.json"
    record = json.loads(path.read_text())
    record["components"]["9"]["games"] = ["bgee"]
    path.write_text(json.dumps(record))
    lantern, names = listed(given)                       # of BG2:EE
    assert names == {9: ("Hunted or Hunter?", "Sells arrows")}
    assert lantern["names_disputed"] == [9]


def test_a_name_bws_ng_gives_two_numbers_is_no_swap(tmp_path):
    """krion64's is this number's own too, so it is left as krion64 writes it."""
    given = renamed(tmp_path, {1: "Sells arrows", 2: "Sells arrows"},
                    [{"cn": 1, "n": "Sells arrows!"}])
    mods = api.mod_choices("BG2EE", catalogues=[], mod_db=given["mod_db"],
                           krion=given["order_catalogue"], data_dir=given["data_dir"])
    [tp2] = next(m for m in mods if m["key"] == "lantern")["tp2s"]
    [component] = tp2["components"]
    assert component["name"] == "Sells arrows!" and "krion64_name" not in component
