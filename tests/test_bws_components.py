"""
BWS-NG's per-mod records as the third source of components (ADR-0096): 435 of
1,151 EET mods could not be chosen, having none before they were downloaded.
"""
import json
import os

import pytest

from iemod_fetch import api, choices
from iemod_fetch.errors import ConfigError

RECORD = {
    "name": "SadoEE", "tp2": "sadoee",
    "components": {
        "choice_1": {"type": "muc", "components": ["0", "4"],
                     "labels": {"0": "SADOEE-MAIN", "4": "SADOEE-BG2-LOOK"}},
        "10": {"type": "std", "label": "SADOEE-CAMP"},
        "11": {"type": "std", "label": "SADOEE-CAMP-MERCHANT"},
        "99": {"type": "dwn"},
    },
    "translations": {
        "en_US": {"components": {"choice_1": "Party stash", "0": "BG1 look", "4": "BG2 look",
                                 "10": "Camp"}},
        "it_IT": {"components": {"10": "Accampamento"}},
    },
}
GUESS = "sadoee/sadoee.tp2"


def test_the_record_gives_numbers_names_and_groups():
    [tp2] = choices.from_bws([RECORD])["sadoee"]
    assert (tp2.tp2, tp2.origin) == (GUESS, "bws-ng")
    assert [(c.number, c.name, c.subgroup, c.exclusive) for c in tp2.components] == [
        (0, "BG1 look", "Party stash", "muc:choice_1"),
        (4, "BG2 look", "Party stash", "muc:choice_1"),
        (10, "Camp", "", ""),
        (11, "SADOEE-CAMP-MERCHANT (BWS-NG has no name for it)", "", "")]
    [italian] = choices.from_bws([RECORD], ["it_IT"])["sadoee"]
    assert [c.name for c in italian.components][2:3] == ["Accampamento"]


def test_the_mods_own_tp2_then_krion64_come_first():
    other = {"sadoee": [choices.ModTp2("sadoee/setup-sadoee.tp2", "krion64", [])]}
    bws = choices.from_bws([RECORD])
    assert choices.merged({}, {}, bws)["sadoee"][0].origin == "bws-ng"
    assert choices.merged({}, other, bws)["sadoee"][0].origin == "krion64"
    assert choices.merged(other, {}, bws)["sadoee"][0].tp2 == "sadoee/setup-sadoee.tp2"


def mods_folder(tmp_path, *files):
    for name in files:
        path = tmp_path / "Mods" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("BACKUP ~x~\n")
    (tmp_path / "Mods").mkdir(exist_ok=True)
    return str(tmp_path / "Mods")


@pytest.mark.parametrize("files, found, said", [
    (["SadoEE/Setup-SadoEE.tp2"], "SadoEE/Setup-SadoEE.tp2", None),
    (["sadoee/sadoee.tp2"], "sadoee/sadoee.tp2", None),
    ([], GUESS, "download it first"),
    (["sadoee/sadoee.tp2", "sadoee/setup-sadoee.tp2"], GUESS, "two tp2 files"),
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
    (records / "sadoee.json").write_text(json.dumps(RECORD))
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
    mods_folder(tmp_path, "sadoee/setup-sadoee.tp2")
    result = api.write_install_plan("BG2EE", [(GUESS, 10)], **given)
    [log] = result["logs"]
    with open(log, encoding="utf-8") as fh:
        text = fh.read().lower()
    assert "~sadoee\\setup-sadoee.tp2~" in text.replace("/", "\\")
    assert os.path.basename(log).startswith("WeiDU")


def test_a_mod_with_only_a_bws_record_can_be_chosen(tmp_path):
    given = project(tmp_path)
    mods = api.mod_choices("BG2EE", catalogues=[], mod_db=given["mod_db"],
                           krion=given["order_catalogue"], data_dir=given["data_dir"])
    [sadoee] = [m for m in mods if m["key"] == "sadoee"]
    assert [(t["origin"], t["tp2"], len(t["components"])) for t in sadoee["tp2s"]] \
        == [("bws-ng", GUESS, 4)]


def test_the_command_line_writes_no_presumed_name_either(tmp_path):
    given = project(tmp_path)
    log = tmp_path / "WeiDU.log"
    log.write_text(f"~{GUESS}~ #0 #10\n")
    settings = api.Settings(weidu_log=[str(log)], selection_logs=[str(log)],
                            mod_db=given["mod_db"], order_catalogue=given["order_catalogue"],
                            target=mods_folder(tmp_path), plan_order=str(tmp_path / "plan"))
    with pytest.raises(ConfigError, match="download it first"):
        api._realign_selection_logs(settings)
    mods_folder(tmp_path, "sadoee/setup-sadoee.tp2")
    api._realign_selection_logs(settings)
    assert log.read_text() == "~sadoee/setup-sadoee.tp2~ #0 #10\n"


def test_a_number_the_downloaded_mod_no_longer_has_is_said(tmp_path):
    given = project(tmp_path)
    mods_folder(tmp_path)
    (tmp_path / "Mods" / "sadoee").mkdir()
    (tmp_path / "Mods" / "sadoee" / "setup-sadoee.tp2").write_text(
        "BACKUP ~sadoee/backup~\nAUTHOR ~a~\nBEGIN ~Camp~ DESIGNATED 10\n")
    found = api.selection_refusals("BG2EE", [(GUESS, 10), (GUESS, 11)], **given)
    assert "#11" in json.dumps(found) and "no component" in json.dumps(found)
