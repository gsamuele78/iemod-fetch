"""
Presets in phase 2 (M3, GUI-AUDIT item 19), driven like a player drives them:
a choice saved to a file and loaded back, and a WeiDU.log loaded as a choice.
The file dialogs are answered by the test.
"""
import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QFileDialog, QMessageBox  # noqa: E402

from iemod_fetch import api  # noqa: E402
from iemod_fetch_gui import text as qtext  # noqa: E402

from .test_conflicts import NEED, TW, UB, choose, page  # noqa: E402
from iemod_fetch_gui.pages.mods import ModsPage  # noqa: E402

from .test_mods import MODS, TP2 as BG1UB, component, page as mods_page  # noqa: E402


def answer(monkeypatch, path):
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))


def test_a_saved_preset_loads_back_into_the_tree(qtbot, tmp_path, monkeypatch):
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (UB, 10), (TW, 100))
    preset = tmp_path / "my build"
    answer(monkeypatch, preset)
    widget.save_preset.click()
    assert (tmp_path / "my build.json").is_file()       # the extension is added
    assert "Preset saved" in widget.status.text()
    choose(qtbot, widget, (UB, 10), (TW, 100), on=False)
    assert widget.chosen() == []
    answer(monkeypatch, tmp_path / "my build.json")
    shown = []
    monkeypatch.setattr(qtext, "information", lambda *a: shown.append(a[2]))
    with qtbot.waitSignal(widget.checked, timeout=5000):
        widget.load_preset.click()
    assert sorted(widget.chosen()) == sorted([(UB, 10), (TW, 100)])
    assert shown == []                                   # nothing to report


def test_a_weidu_log_chooses_what_it_lists_and_names_what_it_cannot(qtbot, tmp_path,
                                                                    monkeypatch):
    widget, _checker = page(qtbot, tmp_path)
    log = tmp_path / "WeiDU.log"
    log.write_text("// Log of Currently Installed WeiDU Mods\n"
                   "~BG1UB\\SETUP-BG1UB.TP2~ #0 #10 // Restored\n"
                   "~NEEDED\\SETUP-NEEDED.TP2~ #0 #0 // Needed\n"
                   "~ghost\\setup-ghost.tp2~ #0 #1 // not in the list\n")
    answer(monkeypatch, log)
    shown = []
    monkeypatch.setattr(qtext, "information", lambda *a: shown.append(a[2]))
    with qtbot.waitSignal(widget.checked, timeout=5000):
        widget.load_preset.click()
    assert sorted(widget.chosen()) == sorted([(UB, 10), (NEED, 0)])
    assert len(shown) == 1 and "ghost/setup-ghost.tp2 #1" in shown[0]


def test_a_file_that_is_no_preset_changes_nothing(qtbot, tmp_path, monkeypatch):
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (UB, 10))
    bad = tmp_path / "bad.json"
    bad.write_text("{ not json")
    answer(monkeypatch, bad)
    errors = []
    monkeypatch.setattr(qtext, "critical", lambda *a: errors.append(a[1]))
    widget.load_preset.click()
    assert errors == ["Cannot load the preset"]
    assert widget.chosen() == [(UB, 10)]


def test_a_cancelled_dialog_does_nothing(qtbot, tmp_path, monkeypatch):
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (UB, 10))
    answer(monkeypatch, "")
    widget.load_preset.click()
    widget.save_preset.click()
    assert widget.chosen() == [(UB, 10)]
    assert not list(tmp_path.glob("*.json")) or \
        {p.name for p in tmp_path.glob("*.json")} <= {api.SELECTION_FILE,
                                                      api.DECISIONS_FILE}


def test_a_log_with_no_component_changes_nothing(qtbot, tmp_path, monkeypatch):
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (UB, 10))
    log = tmp_path / "WeiDU.log"
    log.write_text("// Log of Currently Installed WeiDU Mods\n")
    answer(monkeypatch, log)
    errors = []
    monkeypatch.setattr(qtext, "critical", lambda *a: errors.append(a[2]))
    widget.load_preset.click()
    assert errors and "chooses no component" in errors[0]
    assert widget.chosen() == [(UB, 10)]


def test_replacing_a_choice_asks_first(qtbot, tmp_path, monkeypatch):
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (UB, 10))
    log = tmp_path / "WeiDU.log"
    log.write_text("~CDTWEAKS\\SETUP-CDTWEAKS.TP2~ #0 #100 // x\n")
    answer(monkeypatch, log)
    monkeypatch.setattr(qtext, "question",
                        lambda *a, **k: QMessageBox.StandardButton.No)
    widget.load_preset.click()
    assert widget.chosen() == [(UB, 10)]                  # No keeps it
    monkeypatch.setattr(qtext, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    with qtbot.waitSignal(widget.checked, timeout=5000):
        widget.load_preset.click()
    assert widget.chosen() == [(TW, 100)]


@pytest.mark.parametrize("name", ["decisions", "selection.json", "install-order.txt"])
def test_a_preset_never_replaces_the_projects_own_files(qtbot, tmp_path, monkeypatch,
                                                         name):
    # Review of #41: "decisions" became decisions.json, replaced unasked
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (UB, 10))
    (tmp_path / api.DECISIONS_FILE).write_text('{"keep": "me"}')
    answer(monkeypatch, tmp_path / name)
    errors = []
    monkeypatch.setattr(qtext, "critical", lambda *a: errors.append(a[2]))
    monkeypatch.setattr(qtext, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    widget.save_preset.click()
    assert (tmp_path / api.DECISIONS_FILE).read_text() == '{"keep": "me"}'
    assert errors or name == "install-order.txt" and not (tmp_path / name).exists()


def test_a_name_completed_with_json_asks_before_replacing(qtbot, tmp_path, monkeypatch):
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (UB, 10))
    (tmp_path / "mine.json").write_text("old")
    answer(monkeypatch, tmp_path / "mine")
    monkeypatch.setattr(qtext, "question",
                        lambda *a, **k: QMessageBox.StandardButton.No)
    widget.save_preset.click()
    assert (tmp_path / "mine.json").read_text() == "old"


def test_presets_wait_for_the_list_being_loaded(qtbot, tmp_path):
    # Review of #41: a preset loaded while another game's list loaded went to
    # the old tree, then was thrown away
    widget, _checker = page(qtbot, tmp_path)
    assert widget.load_preset.isEnabled() and widget.save_preset.isEnabled()
    widget._presets(False)          # as start() does while a list loads
    assert not widget.load_preset.isEnabled() and not widget.save_preset.isEnabled()


def test_the_confirmation_counts_a_repeated_component_once():
    from iemod_fetch_gui.pages.mods import preset_size
    assert preset_size({"chosen": [["bg1ub/bg1ub.tp2", 0], ["BG1UB/BG1UB.TP2", 0],
                                   ["eet/EET.tp2", 0]],
                        "unmatched": ["ghost/setup-ghost.tp2 #1"] * 2}) == 3


def test_a_project_folder_named_another_way_is_the_same_folder(tmp_path):
    from iemod_fetch_gui.pages.mods import same_folder
    (tmp_path / "real").mkdir()
    try:
        (tmp_path / "link").symlink_to(tmp_path / "real", target_is_directory=True)
    except OSError:                 # Windows without the privilege to make links
        pytest.skip("cannot make a symbolic link here")
    assert same_folder(str(tmp_path / "link"), str(tmp_path / "real") + "/")
    assert not same_folder(str(tmp_path), str(tmp_path / "real"))


# ------------------------------------------- the list as it is (ADR-0095)
def listed(tmp_path, *components, game="EET"):
    """A preset's file: (tp2, number, name) each."""
    path = tmp_path / "preset.json"
    path.write_text(json.dumps({"schema_version": 1, "installs": [{"game": game, "components": [
        {"tp2": tp2, "component": number, "language": 0, "label": label}
        for tp2, number, label in components]}]}), encoding="utf-8")
    return path


def loaded(qtbot, folder, mods, preset, monkeypatch):
    """The page with `mods`, and `preset` loaded into it: (page, what was said)."""
    widget = mods_page(qtbot, folder, mods)
    answer(monkeypatch, preset)
    said = []
    monkeypatch.setattr(qtext, "information", lambda *a: said.append(a[2]))
    widget.load_preset.click()
    return widget, "\n".join(said)


def test_a_preset_ticks_its_components_and_no_other(qtbot, tmp_path, monkeypatch):
    """#20 needs #0, which the preset has not: said by the checks, not ticked."""
    preset = listed(tmp_path, (BG1UB, 20, "x"))
    widget, said = loaded(qtbot, tmp_path, MODS, preset, monkeypatch)
    assert widget.chosen() == [(BG1UB, 20)] and said == ""
    widget.apply_preset([(BG1UB, 10), (BG1UB, 11)])         # two of one group: the last
    assert widget.chosen() == [(BG1UB, 11)]


def test_what_is_not_known_yet_is_kept_until_the_download(qtbot, tmp_path, monkeypatch):
    """A component newer than krion64's record, one of a mod with no record,
    and one of a mod in no source, which nothing could download."""
    project = tmp_path / "project"
    project.mkdir()
    preset = listed(tmp_path, (BG1UB, 0, "Restoration"), (BG1UB, 77, "Brand new"),
                    ("Unknown/Setup-Unknown.tp2", 3, "Its third"), ("ghost/ghost.tp2", 1, "No"))
    mods = json.loads(json.dumps(MODS))
    widget, said = loaded(qtbot, project, mods, preset, monkeypatch)
    new, other = (BG1UB, 77), ("Unknown/Setup-Unknown.tp2", 3)
    assert set(widget.chosen()) == {(BG1UB, 0), new, other}
    assert "2 component(s) are not known yet, and are kept" in said
    assert "1 component(s) are not in the list" in said and "ghost/ghost.tp2 #1" in said
    assert "Brand new (known once downloaded)" in widget.items[new].text(0)
    # it can be unticked, and ticked again
    widget.items[other].setCheckState(0, Qt.CheckState.Unchecked)
    assert other not in widget.chosen()
    widget.items[other].setCheckState(0, Qt.CheckState.Checked)
    # saved under its own name and path, and back with the project
    widget.save()
    saved = {(c.tp2, c.component): c.label for i in
             api.load_selection(str(project / api.SELECTION_FILE)).installs for c in i.components}
    assert saved == {(BG1UB, 0): "Restoration", new: "Brand new", other: "Its third",
                     ("ghost/ghost.tp2", 1): "No"}         # in no plan, and named on each page
    again = mods_page(qtbot, project, MODS)
    assert set(again.chosen()) == {(BG1UB, 0), new, other}
    again.save()
    assert {(c.tp2, c.component) for i in api.load_selection(
        str(project / api.SELECTION_FILE)).installs for c in i.components} == set(saved)


def test_once_downloaded_the_mods_own_files_decide(qtbot, tmp_path, monkeypatch):
    preset = listed(tmp_path, (BG1UB, 77, "Brand new"), (BG1UB, 78, "Gone since"))
    widget, _said = loaded(qtbot, tmp_path, MODS, preset, monkeypatch)
    widget.save()
    here = json.loads(json.dumps(MODS))
    here[0]["tp2s"][0]["origin"] = "tp2"
    here[0]["tp2s"][0]["components"].append(component(77, "Its real name"))
    again = mods_page(qtbot, tmp_path, here)
    assert again.chosen() == [(BG1UB, 77)]
    assert "Its real name" in again.items[BG1UB, 77].text(0)
    assert "stay in the saved selection: " + BG1UB + " #78" in again.status.text()


def test_other_languages_keep_what_is_not_known_yet(qtbot, tmp_path, monkeypatch):
    """The list is loaded again for them, with what is ticked and not saved."""
    preset = listed(tmp_path, (BG1UB, 77, "Brand new"))
    widget, _said = loaded(qtbot, tmp_path, MODS, preset, monkeypatch)
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    assert widget.chosen() == [(BG1UB, 77)]


EET, END = ("EET/EET.tp2", 0), ("EET_end/EET_end.tp2", 0)


def eet_mods(end=True):
    ends = [{"tp2": END[0], "key": "eetend", "origin": "krion64",
             "components": [component(0, "end"), component(1, "end, saves too")]}]
    return [{"key": "eet", "name": "EET", "games": ["EET"], "categories": ["Core"], "tp2s": [
        {"tp2": EET[0], "key": "eet", "origin": "krion64",
         "components": [{**component(0, "core"), "finished_by": "eetend"}]},
        *(ends if end else [])]}]


@pytest.mark.parametrize("add", [True, False])
def test_a_preset_without_eet_end_is_said_and_one_click_adds_it(qtbot, tmp_path, monkeypatch,
                                                                add):
    """Never ticked unasked (ADR-0095), never passed over in silence."""
    asked = []
    monkeypatch.setattr(ModsPage, "ask_end", lambda self, lines: asked.append(lines) or add)
    preset = listed(tmp_path, (*EET, "core"), ("ghost/ghost.tp2", 1, "No"))
    widget, said = loaded(qtbot, tmp_path, eet_mods(), preset, monkeypatch)
    assert len(asked) == 1 and "ghost" in asked[0][0] and said == ""     # one box, not two
    assert set(widget.chosen()) == ({EET, END} if add else {EET})
    assert widget.add_eet_end.isHidden() == add
    assert ("EET is chosen and EET_end is not" in widget.status.text()) != add
    widget.add_eet_end.click()                          # later, on the page
    assert set(widget.chosen()) == {EET, END} and widget.add_eet_end.isHidden()


def test_the_question_about_eet_end_adds_it_unless_put_off(qtbot, tmp_path, monkeypatch):
    widget = mods_page(qtbot, tmp_path, eet_mods())
    seen = []

    def press(which):
        def exec_(box):
            seen.append(box.text())
            assert box.defaultButton().text() == "Add EET_end"
            assert box.escapeButton().text() == "I will do it later"
            monkeypatch.setattr(QMessageBox, "clickedButton", lambda _self: next(
                b for b in box.buttons() if b.text() == which))
            return 0
        monkeypatch.setattr(QMessageBox, "exec", exec_)
    press("Add EET_end")
    assert widget.ask_end(["Something else."]) is True
    press("I will do it later")
    assert widget.ask_end([]) is False
    assert "Something else." in seen[0] and "EET needs it" in seen[1]


def test_a_preset_with_eet_end_asks_nothing(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(ModsPage, "ask_end", lambda *_a: pytest.fail("asked"))
    preset = listed(tmp_path, (*EET, "core"), (*END, "end"))
    widget, said = loaded(qtbot, tmp_path, eet_mods(), preset, monkeypatch)
    assert set(widget.chosen()) == {EET, END} and said == ""


def test_an_eet_end_no_list_has_is_said(qtbot, tmp_path, monkeypatch):
    widget = mods_page(qtbot, tmp_path, eet_mods(end=False))
    widget.items[EET].setCheckState(0, Qt.CheckState.Checked)
    said = []
    monkeypatch.setattr(qtext, "critical", lambda *a: said.append(a[1]))
    assert widget.add_end() is False and said == ["Cannot add EET_end"]


# --------------------------------------- what today's list does not have
def saved_of(folder):
    return {(c.tp2, c.component): c.label for i in
            api.load_selection(str(folder / api.SELECTION_FILE)).installs for c in i.components}


def reload(qtbot, widget, language):
    """The same page, its list loaded again for another language."""
    api.save_project(widget.project_dir, "EET", language_preference=[language])
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")


def test_a_list_read_badly_once_loses_no_choice(qtbot, tmp_path):
    """Next writes selection.json: what the list lacks today stays in it."""
    other = {"key": "tod", "name": "Tod", "games": ["EET"], "categories": ["Quests"], "tp2s": [
        {"tp2": "ToD/ToD.tp2", "origin": "krion64", "components": [component(0, "Tower")]}]}
    widget = mods_page(qtbot, tmp_path, [*MODS, other])
    for key in ((BG1UB, 0), ("ToD/ToD.tp2", 0)):
        widget.items[key].setCheckState(0, Qt.CheckState.Checked)
    widget.save()
    before = saved_of(tmp_path)
    short = mods_page(qtbot, tmp_path, MODS)                # Tod is not in it today
    assert short.chosen() == [(BG1UB, 0)] and not short.forget.isHidden()
    assert "1 chosen component(s) are not in this list" in short.status.text()
    assert "ToD/ToD.tp2 #0" in short.status.text()
    reload(qtbot, short, "it_IT")                           # nor in the next
    short.save()
    assert saved_of(tmp_path) == before
    whole = mods_page(qtbot, tmp_path, [*MODS, other])
    assert set(whole.chosen()) == set(before) and whole.forget.isHidden()
    again = mods_page(qtbot, tmp_path, MODS)
    again.forget.click()                                    # the player's word
    assert again.forget.isHidden() and "not in this list" not in again.status.text()
    again.save()
    assert set(saved_of(tmp_path)) == {(BG1UB, 0)}


def test_a_preset_replaces_what_the_list_did_not_have_too(qtbot, tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    listed(tmp_path, ("ghost/ghost.tp2", 1, "No")).rename(project / api.SELECTION_FILE)
    widget = mods_page(qtbot, project, MODS)
    assert not widget.forget.isHidden()
    answer(monkeypatch, listed(tmp_path, (BG1UB, 0, "x"), (BG1UB, 77, "new")))
    asked = []
    monkeypatch.setattr(qtext, "question", lambda *a: asked.append(a[2]) or
                        QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(qtext, "information", lambda *a: None)
    widget.load_preset.click()
    assert "Replace the 1 component" in asked[0] and widget.forget.isHidden()
    widget.save()
    assert set(saved_of(project)) == {(BG1UB, 0), (BG1UB, 77)}


def test_a_mod_that_came_with_another_tp2_name_is_the_same(qtbot, tmp_path, monkeypatch):
    """Chosen as x/x.tp2, downloaded as x/setup-x.tp2."""
    preset = listed(tmp_path, ("Unknown/Unknown.tp2", 3, "Its third"))
    widget, _said = loaded(qtbot, tmp_path, MODS, preset, monkeypatch)
    widget.save()
    mods = json.loads(json.dumps(MODS))
    mods[1]["tp2s"] = [{"tp2": "Unknown/Setup-Unknown.tp2", "origin": "tp2",
                        "components": [component(3, "Third")]}]
    again = mods_page(qtbot, tmp_path, mods)
    assert again.chosen() == [("Unknown/Setup-Unknown.tp2", 3)] and again.forget.isHidden()
    again.save()
    assert set(saved_of(tmp_path)) == {("Unknown/Setup-Unknown.tp2", 3)}


def test_another_language_does_not_lose_a_name(qtbot, tmp_path, monkeypatch):
    """Not saved in between."""
    preset = listed(tmp_path, (BG1UB, 77, "Brand new"))
    widget, _said = loaded(qtbot, tmp_path, MODS, preset, monkeypatch)
    reload(qtbot, widget, "it_IT")
    assert "Brand new (known once downloaded)" in widget.items[BG1UB, 77].text(0)
    widget.save()
    assert saved_of(tmp_path) == {(BG1UB, 77): "Brand new"}


def test_a_tp2_that_cannot_be_chosen_from_is_only_left_out(qtbot, tmp_path, monkeypatch):
    mods = json.loads(json.dumps(MODS))
    mods[0]["tp2s"][0]["refused"] = "its path cannot be written"
    mods[0]["tp2s"].append({"tp2": "bg1ub/other.tp2", "origin": "krion64",
                            "components": [component(0, "Another")]})
    preset = listed(tmp_path, (BG1UB, 0, "x"), (BG1UB, 77, "new"))
    widget, said = loaded(qtbot, tmp_path, mods, preset, monkeypatch)
    assert "2 component(s) are not in the list" in said and "are kept" not in said
    assert widget.chosen() == []
