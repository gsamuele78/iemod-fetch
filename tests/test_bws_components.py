"""
BWS-NG's per-mod records as the third source of components (ADR-0096): 435 of
1,151 EET mods could not be chosen, having none before they were downloaded.
"""
import io
import json
import os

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
    (["lantern/setup-lantern.tp2", "lantern/Setup-Lantern.tp2"], GUESS, "two tp2 files"),
])
def test_a_presumed_name_is_the_file_that_came_or_is_said(tmp_path, files, found, said):
    real, problem = api._real_tp2(mods_folder(tmp_path, *files), GUESS, {GUESS})
    assert real == found
    assert (problem is None) if said is None else (said in problem)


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
    assert (found == {(GUESS, 10): (label, now)}) if changed else found == {}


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
    command_line(tmp_path, given, emit_installer=str(tmp_path / "installer"))
    assert not (tmp_path / "installer" / "install.sh").exists()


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
