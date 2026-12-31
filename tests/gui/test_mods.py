"""
Phase 2, mod selection, driven like a player drives it (M3, GUI-AUDIT item 16).
The catalogue comes from a fixed loader - the page's loader is injected - so
the tests need no network and no community data.
"""
import json
import os
import threading

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QPoint, QThread, Qt  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from iemod_fetch import api  # noqa: E402
from iemod_fetch_gui import text as qtext  # noqa: E402
from iemod_fetch_gui.pages.order import _same_component  # noqa: E402
from iemod_fetch_gui.pages.mods import ROLE, ModsPage, _left_out  # noqa: E402
from iemod_fetch_gui.window import MainWindow  # noqa: E402
from test_project import bg2ee, bgee  # noqa: E402

TP2 = "bg1ub/setup-bg1ub.tp2"


def no_plan(*_args):
    return {"phases": [], "cycles": [], "violations": [], "planned": False, "custom": False}


def no_check(*_args):
    """No rules: these tests are about choosing (test_conflicts.py checks)."""
    return {"findings": [], "stale": [], "rules_checked": 0, "planned": False,
            "problem": None}


def component(number, name, exclusive="", subgroup="", requires=()):
    return {"number": number, "name": name, "subgroup": subgroup, "exclusive": exclusive,
            "groups": [], "requires": list(requires), "forced": False}


MODS = [
    {"key": "bg1ub", "name": "BG1 Unfinished Business", "games": ["BGEE", "EET"],
     "categories": ["Quests"], "status": [], "advisories": [], "version": "v17",
     "installed": "v16", "update_available": True, "latest": {"version": "v17"},
     "tp2s": [{"tp2": TP2, "origin": "krion64", "components": [
         component(0, "Restoration"),
         component(10, "classic", "g:7", "Portraits"),
         component(11, "new", "g:7", "Portraits"),
         component(20, "Needs the first", requires=[0])]}]},
    {"key": "unknown", "name": "A mod nobody describes", "games": ["EET"],
     "categories": ["Tweaks"], "status": [], "advisories": [], "tp2s": []},
]


def page(qtbot, folder, mods=MODS):
    widget = ModsPage(str(folder), load=lambda game, project: json.loads(json.dumps(mods)),
                      check=no_check)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    return widget


def check(widget, key, on=True):
    widget.items[key].setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)


def test_the_catalogue_loads_off_the_window_thread_with_its_categories(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    assert widget.tree.topLevelItemCount() == 2
    # A list from before item 26 has no kinds: its categories stand in.
    assert [widget.categories.item(i).text() for i in range(widget.categories.count())] == [
        "All kinds (2)", "Quests (1)", "Tweaks (1)"]
    assert not widget.is_complete()


def test_choosing_one_of_a_subcomponent_clears_the_others(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    check(widget, (TP2, 10))
    check(widget, (TP2, 11))
    assert widget.chosen() == [(TP2, 11)]


def test_a_component_brings_the_one_it_needs(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    check(widget, (TP2, 20))
    assert widget.chosen() == [(TP2, 0), (TP2, 20)] and widget.is_complete()


def test_a_mod_whose_components_are_unknown_cannot_be_chosen(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    unknown = widget.tree.topLevelItem(1)
    assert unknown.data(0, Qt.ItemDataRole.CheckStateRole) is None and "not known until it is downloaded" in unknown.toolTip(0)


def test_search_category_and_filters_hide_what_does_not_match(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    visible = lambda: [widget.tree.topLevelItem(i).text(0)  # noqa: E731
                       for i in range(widget.tree.topLevelItemCount())
                       if not widget.tree.topLevelItem(i).isHidden()]
    widget.search.setText("portraits")                 # a component's name finds its mod
    assert visible() == ["BG1 Unfinished Business"]
    widget.search.setText("")
    widget.categories.setCurrentRow(2)
    assert visible() == ["A mod nobody describes"]
    widget.categories.setCurrentRow(0)
    widget.filter.setCurrentText("Updates available")
    assert visible() == ["BG1 Unfinished Business"]
    widget.filter.setCurrentText("Chosen only")
    assert visible() == []
    check(widget, (TP2, 0))
    widget.apply_filter()
    assert visible() == ["BG1 Unfinished Business"]


def test_the_choice_is_saved_as_the_selection_the_cli_reads_and_comes_back(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    check(widget, (TP2, 10))
    path = widget.save()
    (install,) = api.load_selection(path).installs
    assert install.game == "EET"
    assert [(c.tp2, c.component, c.label) for c in install.components] == [(TP2, 10, "classic")]
    again = page(qtbot, tmp_path)
    assert again.chosen() == [(TP2, 10)]


def test_a_loader_that_fails_is_shown_not_raised(qtbot, tmp_path):
    def broken(game, project):
        raise OSError("no network")
    widget = ModsPage(str(tmp_path), load=broken, check=no_check)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    assert "could not be loaded: no network" in widget.status.text()


@pytest.mark.parametrize("fails", [False, True])
def test_a_list_on_its_way_shows_a_bar_that_moves(qtbot, tmp_path, fails):
    """The player's trial of 4.5.0: until the list came it looked stuck."""
    import threading
    go_on = threading.Event()

    def slow(game, project):
        go_on.wait(5)
        if fails:
            raise OSError("no network")
        return json.loads(json.dumps(MODS))
    widget = ModsPage(str(tmp_path), load=slow, check=no_check)
    qtbot.addWidget(widget)
    widget.show()
    assert not widget.busy.isVisible() and not widget.waiting.isVisible()
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
        assert widget.busy.isVisible() and widget.busy.maximum() == 0
        assert "Loading the mods for EET" in widget.waiting.text()
        go_on.set()
    assert not widget.busy.isVisible() and not widget.waiting.isVisible()


def test_a_list_that_failed_loads_when_the_game_is_chosen_again(qtbot, tmp_path):
    # Review of #41: after a failed switch the old game's tree stayed, so
    # choosing the game again found "a list" and loaded nothing, presets off
    offline = [True]

    def flaky(game, project):
        if game == "BGEE" and offline[0]:
            raise OSError("offline")
        return json.loads(json.dumps(MODS))
    widget = ModsPage(str(tmp_path), load=flaky, check=no_check)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("BGEE")
    assert "could not be loaded: offline" in widget.status.text()
    assert widget.tree.topLevelItemCount() == 0        # not EET's list
    offline[0] = False
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("BGEE")
    assert widget.tree.topLevelItemCount() == 2
    assert widget.load_preset.isEnabled() and widget.save_preset.isEnabled()


def test_the_wizard_goes_from_folders_to_mods_and_saves_both(qtbot, tmp_path):
    project = tmp_path / "project"
    planned = {"phases": [{"role": "WeiDU.log", "title": "EET", "units": [{
        "node": "n", "name": "bg1ub", "tp2": "setup-bg1ub.tp2", "key": "bg1ub", "part": 0,
        "split": False, "category": "", "components": [[TP2, 0, ""]],
        "constrained": False, "moved": False, "flagged": False}]}],
        "cycles": [], "violations": [], "planned": True, "custom": False}
    main = MainWindow(str(project), load=lambda game, proj: json.loads(json.dumps(MODS)),
                      check=no_check, plan=lambda *a: planned)
    qtbot.addWidget(main)
    main.game.bgee.edit.setText(bgee(tmp_path))
    main.game.bg2ee.edit.setText(bg2ee(tmp_path))
    main.game.check()
    with qtbot.waitSignal(main.mods.loaded, timeout=5000):
        qtbot.mouseClick(main.next, Qt.MouseButton.LeftButton)
    assert main.current == 1 and not main.next.isEnabled()
    check(main.mods, (TP2, 0))
    assert main.next.isEnabled()
    with qtbot.waitSignal(main.order.planned, timeout=5000):
        qtbot.mouseClick(main.next, Qt.MouseButton.LeftButton)
    assert main.current == 2 and (project / api.SELECTION_FILE).is_file()
    # once the order is planned, Next goes on (it stayed disabled: the page
    # said it was complete before its thread had ended)
    assert main.order.is_complete() and main.next.isEnabled()


def test_closing_the_page_while_the_list_loads_does_not_crash(qtbot, tmp_path):
    """A loader still on the network when the window closes: Qt aborts if a
    running QThread is destroyed, so the thread outlives the page."""
    import threading

    from iemod_fetch_gui.pages.mods import wait_for_loaders
    release = threading.Event()

    def slow(game, project):
        release.wait(5)
        return []
    widget = ModsPage(str(tmp_path), load=slow, check=no_check)
    widget.start("EET")
    widget.close()
    widget.deleteLater()
    qtbot.wait(50)                     # the page is gone; its thread is not
    release.set()
    wait_for_loaders(5000)


# ------------------------------------------- selection by kind (item 26)
KINDS = [
    dict(MODS[1], key="turnabout", name="Turnabout", kinds=["gameplay", "quest"],
         kinds_by_source={"lcc-docs": ["quest"], "BWS-NG": ["gameplay"]},
         kind_disagreement=True),
    dict(MODS[1], key="ascension", name="Ascension", kinds=["quest"],
         kinds_by_source={"lcc-docs": ["quest"], "BWS-NG": ["quest"]},
         kind_disagreement=False, install_category="QUEST MODS BG2", tags=["tob"]),
]


def test_the_list_is_chosen_by_kind_and_a_disagreement_is_shown(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, KINDS)
    visible = lambda: [widget.tree.topLevelItem(i).text(0)  # noqa: E731
                       for i in range(widget.tree.topLevelItemCount())
                       if not widget.tree.topLevelItem(i).isHidden()]
    assert [widget.categories.item(i).text() for i in range(widget.categories.count())] == [
        "All kinds (2)", "gameplay (1)", "quest (2)"]
    turnabout, ascension = (widget.tree.topLevelItem(i) for i in range(2))
    assert ascension.text(3) == "quest"
    assert turnabout.text(3).startswith("\u26a0") and "gameplay, quest" in turnabout.text(3)
    assert turnabout.toolTip(3) == qtext.plain_tip("lcc-docs: quest; BWS-NG: gameplay")
    widget.categories.setCurrentRow(1)
    assert visible() == ["Turnabout"]
    widget.categories.setCurrentRow(0)
    widget.filter.setCurrentText("Kinds disagree")
    assert visible() == ["Turnabout"]

    widget._show(turnabout)               # disabled rows: nothing to choose yet
    text = widget.details.toPlainText()
    assert "lcc-docs: quest; BWS-NG: gameplay" in text
    assert "disagree" in text
    widget._show(ascension)
    assert "krion64 install category: QUEST MODS BG2 (tags: tob)" in widget.details.toPlainText()


def test_a_chosen_mod_the_kind_filter_hides_stays_chosen(qtbot, tmp_path):
    mods = [dict(MODS[0], kinds=["quest"]), dict(KINDS[0])]
    widget = page(qtbot, tmp_path, mods)
    check(widget, (TP2, 0))
    widget.categories.setCurrentRow(1)                   # gameplay: Turnabout only
    assert widget.tree.topLevelItem(0).isHidden()
    assert widget.chosen() == [(TP2, 0)]


# --------------------------------------------- review follow-ups (#32)
EXCLUSIVE_NEEDED = [{
    "key": "fp", "name": "Faiths and Powers", "games": ["EET"], "categories": ["Kits"],
    "status": [], "advisories": [], "tp2s": [{"tp2": "fp/fp.tp2", "origin": "krion64",
                                              "refused": None, "components": [
        component(10, "kit a", "g:paladin"), component(11, "kit b", "g:paladin"),
        component(30, "needs kit a", requires=[10]),
        component(30, "listed twice")]}]}]


def test_a_needed_component_clears_the_rest_of_its_subcomponent(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, EXCLUSIVE_NEEDED)
    check(widget, ("fp/fp.tp2", 11))
    check(widget, ("fp/fp.tp2", 30))
    assert widget.chosen() == [("fp/fp.tp2", 10), ("fp/fp.tp2", 30)]


def test_a_component_listed_twice_has_one_box_that_works(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, EXCLUSIVE_NEEDED)
    rows = [widget.tree.topLevelItem(0).child(i).text(0)
            for i in range(widget.tree.topLevelItem(0).childCount())]
    assert sum(row.startswith("#30") for row in rows) == 1


def test_a_refused_tp2_cannot_be_chosen_and_says_why(qtbot, tmp_path):
    refused = [dict(EXCLUSIVE_NEEDED[0], tp2s=[dict(EXCLUSIVE_NEEDED[0]["tp2s"][0],
                                                    refused="tp2 path is unsafe")])]
    widget = page(qtbot, tmp_path, refused)
    assert widget.tree.topLevelItem(0).data(0, Qt.ItemDataRole.CheckStateRole) is None


def test_changing_the_game_while_the_list_loads_loads_the_new_game(qtbot, tmp_path):
    import threading
    gate = threading.Event()
    asked = []

    def load(game, project):
        asked.append(game)
        if game == "EET":
            gate.wait(5)
        return [dict(MODS[0], name=f"for {game}")]
    widget = ModsPage(str(tmp_path), load=load, check=no_check)
    qtbot.addWidget(widget)
    widget.start("EET")
    widget.start("BGEE")                       # Back, another game, Next
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        gate.set()
    assert asked == ["EET", "BGEE"] and widget.game == "BGEE"
    assert widget.tree.topLevelItem(0).text(0) == "for BGEE"


def test_catalogue_text_is_shown_as_text_not_html(qtbot, tmp_path):
    hostile = [dict(MODS[0], name="<a href='file:///etc/passwd'>click</a>",
                    advisories=["<img src='file:///x'>"])]
    widget = page(qtbot, tmp_path, hostile)
    widget._show(widget.tree.topLevelItem(0))
    assert "&lt;a href" in widget.details.toHtml() and "<img" not in widget.details.toHtml()


def test_a_selection_for_another_game_is_not_carried_over(qtbot, tmp_path):
    api.save_selection(str(tmp_path), "BGEE", [(TP2, 0)])
    widget = page(qtbot, tmp_path)                     # loads for EET
    assert widget.chosen() == []


def test_an_eet_build_saved_in_two_phases_is_chosen_again(qtbot, tmp_path):
    # bg1ub belongs to the BG:EE phase (krion64): selection.json holds it in a
    # BGEE install beside the EET one, and the EET page must find it there.
    krion = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "krion")
    api.save_selection(str(tmp_path), "EET", [(TP2, 0), ("eet/EET.tp2", 0)],
                       order_catalogue=krion)
    saved = api.load_selection(str(tmp_path / api.SELECTION_FILE))
    assert [i.game for i in saved.installs] == ["BGEE", "EET"]
    widget = page(qtbot, tmp_path)
    assert widget.chosen() == [(TP2, 0)]


# ----------------------------------- who needs it (GUI-AUDIT M5b item 34)
ADDON, OTHER = "addon/addon.tp2", "other/other.tp2"
WITH_ADDONS = MODS + [
    {"key": "addon", "name": "An addon", "games": ["EET"], "categories": ["Quests"],
     "status": [], "advisories": [],
     "tp2s": [{"tp2": ADDON, "origin": "krion64", "components": [component(0, "Addon")]}]},
    {"key": "other", "name": "Another mod", "games": ["EET"], "categories": ["Tweaks"],
     "status": [], "advisories": [],
     "tp2s": [{"tp2": OTHER, "origin": "krion64", "components": [component(0, "Other")]}]}]


def needing(*needs):
    """A check that finds no conflict and the dependencies `needs` satisfied."""
    def check(game, chosen, labels, folder):
        return dict(no_check(), needs=[
            {"chosen": [list(who)], "on": [[list(p) for p in alt] for alt in on], "rule": ""}
            for who, on in needs if who in chosen])
    return check


def guarded(qtbot, folder, check, chosen, answer, mods=WITH_ADDONS):
    widget = ModsPage(str(folder), load=lambda game, project: json.loads(json.dumps(
        mods)), check=check)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    for key in chosen:
        check_(widget, key)
    with qtbot.waitSignal(widget.checked, timeout=5000):    # checked as it now is
        widget.timer.stop()
        widget.check_conflicts()
    asked = []
    widget.ask_dependents = lambda removed, needs: asked.append((removed, needs)) or answer
    return widget, asked


check_ = check


def test_unticking_what_its_own_mod_needs_asks_and_can_untick_those_too(qtbot, tmp_path):
    widget, asked = guarded(qtbot, tmp_path, no_check, [(TP2, 20)], "all")
    assert widget.chosen() == [(TP2, 0), (TP2, 20)]           # #20 brought #0
    check_(widget, (TP2, 0), on=False)
    qtbot.waitUntil(lambda: bool(asked), timeout=2000)
    assert len(asked) == 1 and "#20" in asked[0][1][0]
    assert widget.chosen() == []


def test_keep_ticks_it_again_and_alone_leaves_the_others(qtbot, tmp_path):
    widget, asked = guarded(qtbot, tmp_path, no_check, [(TP2, 20)], "keep")
    check_(widget, (TP2, 0), on=False)
    qtbot.waitUntil(lambda: bool(asked), timeout=2000)
    assert widget.chosen() == [(TP2, 0), (TP2, 20)]
    widget.ask_dependents = lambda *_args: "only"
    check_(widget, (TP2, 0), on=False)
    qtbot.wait(50)
    assert widget.chosen() == [(TP2, 20)]


def test_a_rule_another_mod_needs_it_by_is_asked_about_and_followed(qtbot, tmp_path):
    # the other mod needs it, and the addon (listed first) needs the other mod
    check = needing(((OTHER, 0), [[(TP2, 0)]]), ((ADDON, 0), [[(OTHER, 0)]]))
    widget, asked = guarded(qtbot, tmp_path, check, [(TP2, 0), (ADDON, 0), (OTHER, 0)],
                            "all")
    check_(widget, (TP2, 0), on=False)
    qtbot.waitUntil(lambda: bool(asked), timeout=2000)
    assert [name.split(" #")[0] for name in asked[0][1]] == ["Another mod", "An addon"]
    assert widget.chosen() == []


def test_another_alternative_still_chosen_asks_nothing(qtbot, tmp_path):
    check = needing(((ADDON, 0), [[(TP2, 0)], [(TP2, 10)]]))     # any one of the two
    widget, asked = guarded(qtbot, tmp_path, check, [(TP2, 0), (TP2, 10), (ADDON, 0)],
                            "all")
    check_(widget, (TP2, 0), on=False)
    qtbot.wait(50)
    assert asked == [] and (ADDON, 0) in widget.chosen()


def test_a_mod_unticked_whole_asks_once(qtbot, tmp_path):
    check = needing(((ADDON, 0), [[(TP2, 0)]]))
    widget, asked = guarded(qtbot, tmp_path, check, [(TP2, 0), (TP2, 10), (ADDON, 0)],
                            "keep")
    mod = next(widget.tree.topLevelItem(r) for r in range(widget.tree.topLevelItemCount())
               if widget.tree.topLevelItem(r).data(0, ROLE)[1] == "bg1ub")
    mod.setCheckState(0, Qt.CheckState.Unchecked)
    qtbot.waitUntil(lambda: bool(asked), timeout=2000)
    qtbot.wait(50)
    assert len(asked) == 1 and len(asked[0][0]) == 2              # #0 and #10, once
    assert set(widget.chosen()) == {(TP2, 0), (TP2, 10), (ADDON, 0)}


def resolving(severity):
    """The addon needs bg1ub #0 (or #20) and clashes with the other mod."""
    def side(key, path, number):
        return {"mod": key, "components": [number], "whole_mod": False, "key": key,
                "chosen": [[path, number]]}

    def check(game, chosen, labels, folder):
        findings = []
        if (ADDON, 0) in chosen and (TP2, 0) not in chosen:
            findings.append({
                "id": "conflict-dep", "kind": "depends", "severity": "error",
                "left": side("addon", ADDON, 0),
                "right": {"mod": "bg1ub", "components": [0], "whole_mod": False,
                          "key": "bg1ub", "chosen": []},
                "fixed_by_plan": None, "decision": None, "reason": "", "remedy": "",
                "options": [{"id": "option-i", "action": "install", "key": "bg1ub",
                             "mod": "bg1ub", "components": [0], "whole_mod": False,
                             "applicable": True, "recommended": False, "cost": 0,
                             "description": "install bg1ub", "chosen": []}]})
        if (ADDON, 0) in chosen and (OTHER, 0) in chosen:
            findings.append({
                "id": "conflict-inc", "kind": "incompatible", "severity": severity,
                "left": side("addon", ADDON, 0), "right": side("other", OTHER, 0),
                "fixed_by_plan": None, "decision": None, "reason": "", "remedy": "",
                "options": []})
        return dict(no_check(), findings=findings, rules_checked=2)
    return check


def test_resolve_chooses_what_it_needs_then_keeps_it_against_an_error(qtbot, tmp_path):
    widget, _asked = guarded(qtbot, tmp_path, resolving("error"), [(ADDON, 0), (OTHER, 0)],
                             "only")
    widget.tree.setCurrentItem(widget.items[(ADDON, 0)])
    assert widget.resolve.isEnabled()
    shown = []
    widget.confirm_resolve = lambda *said: shown.append(said) or True
    with qtbot.waitSignal(widget.checked, timeout=5000):
        widget.resolve.click()
    said = ("To keep An addon #0, 1 component of BG1 Unfinished Business is chosen and 1 component of "
            "Another mod is deselected. Go on?")
    assert shown == [(said, ("Choose BG1 Unfinished Business #0  Restoration\n"
                             "Deselect Another mod #0  Other"))]
    # one alternative chosen, not every target; the other side deselected
    assert widget.chosen() == [(TP2, 0), (ADDON, 0)]


def test_resolve_leaves_a_warning_to_the_player_and_does_nothing_unconfirmed(
        qtbot, tmp_path):
    widget, _asked = guarded(qtbot, tmp_path, resolving("warning"),
                             [(ADDON, 0), (OTHER, 0)], "only")
    widget.tree.setCurrentItem(widget.items[(ADDON, 0)])
    shown = []
    widget.confirm_resolve = lambda *said: shown.append(said) or False
    widget.resolve.click()
    assert shown[0][0].endswith("1 conflict is left to you: see the details. Go on?")
    assert shown[0][1].splitlines() == [
        "Choose BG1 Unfinished Business #0  Restoration",
        "Left to you: warning: other - a warning is yours to decide"]
    assert widget.chosen() == [(ADDON, 0), (OTHER, 0)]           # not confirmed


def test_resolve_says_in_one_sentence_what_becomes_of_each_mod(qtbot, tmp_path, monkeypatch):
    """The trial of 4.6.0: for Infinity UI++ it was 24 lines of "Deselect...",
    nothing of what would happen, and Yes already chosen."""
    from PySide6.QtWidgets import QMessageBox
    widget, _asked = guarded(qtbot, tmp_path, no_check,
                             [(TP2, 0), (TP2, 10), (TP2, 20), (ADDON, 0), (OTHER, 0)], "only")
    before = widget.chosen()
    monkeypatch.setattr(widget, "resolution", lambda _key: (
        [], [[TP2, 0], [TP2, 10], [TP2, 20], [ADDON, 0]], ["one", "two"]))
    seen = []

    def answer(box):
        seen.append((box.text(), box.detailedText(), box.defaultButton().text().replace("&", "")))
        return QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, "exec", answer)
    widget.tree.setCurrentItem(widget.items[(OTHER, 0)])
    widget._resolve()
    (text, details, default), = seen
    assert text == ("To keep Another mod #0, 3 components of BG1 Unfinished Business and 1 component of "
                    "An addon are deselected. 2 conflicts are left to you: see the details. Go on?")
    assert len(details.splitlines()) == 6 and default == "No"
    assert widget.chosen() == before


PICKY = [dict(MODS[0], tp2s=[{"tp2": TP2, "origin": "krion64", "components": [
    component(0, "Restoration", "g:7", requires=[99]), component(10, "classic", "g:7"),
    component(11, "new", "g:8"), component(99, "Library", "g:8")]}]), *WITH_ADDONS[1:]]


@pytest.mark.parametrize("mods, before, add, remove, said", [
    # one more of its group cleared, one it needs brought, and that one's group cleared
    ("picky", [(TP2, 10), (TP2, 11)], [("bg1ub", [0])], [],
     ["Choose #0", "Choose #99", "Deselect #10", "Deselect #11"]),
    ("picky", [], [("bg1ub", [0]), ("bg1ub", [0])], [], ["Choose #0", "Choose #99"]),    # twice
    ("picky", [(TP2, 10)], [("bg1ub", [0])], [[TP2, 10], [TP2, 99]],
     ["Choose #0", "Deselect #10"]),
    # two in one go are not a mod ticked whole, which would keep #10
    ("picky", [(TP2, 10)], [("other", [0]), ("bg1ub", [0])], [],
     ["Choose #0", "Choose #99", "Choose #0", "Deselect #10"]),
    ("picky", [(TP2, 10)], [("bg1ub", [0, 11])], [],
     ["Choose #0", "Choose #11", "Deselect #10"]),
    # chosen and taken out in the same mod, in a group and in none
    ("picky", [(TP2, 10)], [("bg1ub", [0, 11])], [[TP2, 10], [TP2, 11]],
     ["Choose #0", "Deselect #10"]),
    ("both", [("F", 0)], [("eefixpack", [2, 4])], [["F", 0], ["F", 3]],
     ["Choose #2", "Choose #4", "Deselect #0"]),
    ("grey", [], [("bg1ub", [0])], [], ["Choose #0"]),              # what it needs cannot be chosen
    ("picky", [(TP2, 0)], [("bg1ub", [0])], [], []),                                # there already
    ("picky", [(TP2, 0), "alone"], [("bg1ub", [0])], [], []),       # without what it needs, by choice
    ("eet", [], [("eet", [0])], [], ["Choose #0", "Choose #0"]),                    # EET_end
    ("eet", [("EET_end/EET_end.tp2", 1)], [("eet", [0])], [], ["Choose #0"]),
    ("both", [], [("eefixpack", [0])], [], ["Choose #0"]),
    ("both", [("F", 0)], [("eefixpack", [0])], [], ["Choose #0 on BG2:EE"]),
    ("both", [("F", 0), ("F", 2), "box"], [], [["F", 0]], ["Deselect #0"]),
    ("both", [("F", 0), ("F", 2), "box"], [], [["bg2ee:F", 0]], ["Deselect #0 on BG2:EE"]),
    ("both", [("F", 0), "box"], [("eefixpack", [2])], [],
     ["Choose #2", "Choose #2 on BG2:EE"]),
    ("both", [("F", 0), "box", "own"], [("eefixpack", [0])], [], ["Choose #0 on BG2:EE"]),
    # its own copy, once like the ticks, follows them again
    ("both", [("F", 0), "box", "own"], [("eefixpack", [0]), ("eefixpack", [2]), ("eefixpack", [4])],
     [], ["Choose #2", "Choose #3", "Choose #4", "Choose #0 on BG2:EE", "Choose #3 on BG2:EE",
          "Choose #4 on BG2:EE"]),
])
def test_the_list_resolve_shows_is_what_changes(qtbot, tmp_path, monkeypatch, mods, before, add,
                                                remove, said):
    """Review of #262: a choice brings what it needs and clears the rest of its
    group, and the list said neither; a component two rules ask for was in it twice."""
    def real(key):
        return key[0].replace("F", FIXPACK) if key[0] in ("F", "bg2ee:F") else key[0], key[1]
    fixpack = both_mods()
    fixpack[-1]["tp2s"][0]["components"] += [component(3, "Library"), component(4, "Needs it", requires=[3])]
    widget, _asked = guarded(qtbot, tmp_path, no_check, [], "only", mods={
        "picky": PICKY, "grey": PICKY, "eet": EET_MODS, "both": fixpack}[mods])
    if mods == "grey":
        widget.items[(TP2, 99)].setDisabled(True)
    for key in before:
        if key == "box":
            widget.both.setChecked(True)
        elif key == "alone":
            widget.deselect([[TP2, 99]])
        elif key == "own":
            widget._set_copy([(FIXPACK, 2)])
        else:
            check_(widget, real(key))
    monkeypatch.setattr(widget, "resolution", lambda _key: (
        add, [list(real(pair)) for pair in remove], []))
    monkeypatch.setattr("iemod_fetch_gui.text.information", lambda *_args: None)
    shown = []
    widget.confirm_resolve = lambda _text, details: shown.extend(details.splitlines()) or True
    was = widget.chosen()
    widget.tree.setCurrentItem(next(iter(widget.items.values())))
    widget._resolve()
    now = widget.chosen()
    assert shown == ([f"Choose {widget._name(key)}" for key in now if key not in was]
                     + [f"Deselect {widget._name(key)}" for key in was if key not in now])
    assert [f"{line.split()[0]} #{line.split('#')[1].split()[0]}"
            + (" on BG2:EE" if line.endswith(" on BG2:EE") else "") for line in shown] == said


def test_resolve_waits_for_the_check_under_way(qtbot, tmp_path):
    widget, _asked = guarded(qtbot, tmp_path, resolving("error"), [(ADDON, 0), (OTHER, 0)], "only")
    widget.tree.setCurrentItem(widget.items[(ADDON, 0)])
    assert widget.resolve.isEnabled()
    check_(widget, (TP2, 20))
    assert not widget.resolve.isEnabled()           # what was found is of another choice
    with qtbot.waitSignal(widget.checked, timeout=5000):
        widget.check_conflicts()
        assert not widget.resolve.isEnabled()
    assert widget.resolve.isEnabled()
    check_(widget, (TP2, 20), on=False)
    check_(widget, (TP2, 20))
    assert not widget.resolve.isEnabled()
    widget.check_conflicts()                        # the same choice: answered at once
    assert widget.resolve.isEnabled()
    widget._answered = ""                           # as after *Accept...*: checked, nothing ticked
    with qtbot.waitSignal(widget.checked, timeout=5000):
        widget.check_conflicts()
        assert not widget.resolve.isEnabled()
    assert widget.resolve.isEnabled()


def test_a_choice_changed_while_resolve_asks_is_asked_about_again(qtbot, tmp_path):
    widget, _asked = guarded(qtbot, tmp_path, resolving("error"), [(ADDON, 0), (OTHER, 0)], "only")
    widget.tree.setCurrentItem(widget.items[(ADDON, 0)])
    shown = []

    def answer(_text, details):
        shown.append(details)
        if len(shown) == 1:
            widget.deselect([[OTHER, 0]])
        return True
    widget.confirm_resolve = answer
    widget._resolve()
    assert len(shown) == 2 and "Another mod" in shown[0] and "Another mod" not in shown[1]
    assert widget.chosen() == [(TP2, 0), (ADDON, 0)]


def test_resolve_says_what_it_leaves_when_it_can_do_nothing(qtbot, tmp_path, monkeypatch):
    """A warning alone: the button was on, and pressing it did nothing in silence."""
    widget, _asked = guarded(qtbot, tmp_path, resolving("warning"),
                             [(TP2, 0), (ADDON, 0), (OTHER, 0)], "only")
    widget.tree.setCurrentItem(widget.items[(ADDON, 0)])
    assert widget.resolve.isEnabled()
    said = []
    monkeypatch.setattr("iemod_fetch_gui.text.information", lambda *args: said.append(args[2]))
    widget.confirm_resolve = lambda *_said: pytest.fail("there is nothing to confirm")
    widget.resolve.click()
    assert said == ["Left to you: warning: other - a warning is yours to decide"]
    assert set(widget.chosen()) == {(TP2, 0), (ADDON, 0), (OTHER, 0)}


def test_resolve_says_that_one_of_two_is_to_be_chosen(qtbot, tmp_path, monkeypatch):
    """A "choose one" alone, graded an error: the button was on and did nothing."""
    def check(*args):
        result = resolving("error")(*args)
        for finding in result["findings"]:
            finding.update(choose_one=True, remedy="choose one of the two")
        return result

    widget, _asked = guarded(qtbot, tmp_path, check, [(TP2, 0), (ADDON, 0), (OTHER, 0)], "only")
    widget.tree.setCurrentItem(widget.items[(ADDON, 0)])
    assert widget.resolve.isEnabled()
    said = []
    monkeypatch.setattr("iemod_fetch_gui.text.information", lambda *args: said.append(args[2]))
    widget.confirm_resolve = lambda *_said: pytest.fail("there is nothing to confirm")
    widget.resolve.click()
    assert said == ["Left to you: other - choose one of the two"]
    assert set(widget.chosen()) == {(TP2, 0), (ADDON, 0), (OTHER, 0)}


def test_resolve_is_off_where_there_is_nothing_to_resolve(qtbot, tmp_path):
    widget, _asked = guarded(qtbot, tmp_path, resolving("error"), [(TP2, 10)], "only")
    widget.tree.setCurrentItem(widget.items[(TP2, 10)])
    assert not widget.resolve.isEnabled()


def test_a_cycle_of_requires_ends_and_unticks_both(qtbot, tmp_path):
    """Review of #81: two components that require each other, and a third
    that needs one of them - the walk ends, every one is named once."""
    cyclic = [dict(MODS[0], tp2s=[{"tp2": TP2, "origin": "krion64", "components": [
        component(0, "Restoration"), component(30, "One", requires=[31]),
        component(31, "Two", requires=[30]), component(32, "Three", requires=[31])]}])]
    widget, asked = guarded(qtbot, tmp_path, no_check, [(TP2, 30), (TP2, 32)], "all",
                            mods=cyclic)
    assert widget.chosen() == [(TP2, 30), (TP2, 31), (TP2, 32)]
    check_(widget, (TP2, 31), on=False)
    qtbot.waitUntil(lambda: bool(asked), timeout=2000)
    assert sorted(name.split("#")[1].split()[0] for name in asked[0][1]) == ["30", "32"]
    assert widget.chosen() == []


def test_the_real_check_names_what_a_mods_own_tp2_needs(qtbot, tmp_path):
    """Review of #81 (the real path): api.selection_conflicts on the mock EET
    install - EET_end's own tp2 requires the EET core - and the page asks
    before the core is unticked."""
    here = os.path.join(os.path.dirname(__file__), os.pardir)
    mock = os.path.join(here, "data", "eetmock")
    core, end = "eet/EET.tp2", "EET_end/EET_end.tp2"
    mods = [{"key": key, "name": name, "games": ["EET"], "categories": ["Core"],
             "status": [], "advisories": [],
             "tp2s": [{"tp2": tp2, "origin": "tp2", "components": [component(0, name)]}]}
            for key, name, tp2 in (("eet", "EET", core), ("eet_end", "EET end", end))]

    def real(game, chosen, labels, folder):
        return api.selection_conflicts(game, chosen, labels, folder=folder,
                                       rules=[os.path.join(mock, "rules")],
                                       target=os.path.join(mock, "Mods"),
                                       order_catalogue=os.path.join(here, "data", "krion"),
                                       data_dir=os.path.join(folder, "no-cache"))
    widget, asked = guarded(qtbot, tmp_path, real, [(core, 0), (end, 0)], "keep", mods=mods)
    assert {"chosen": [[end, 0]], "on": [[[core, 0]]],
            "rule": "eetend(0) needs eet(0)"} in widget.conflicts["needs"]
    check_(widget, (core, 0), on=False)
    qtbot.waitUntil(lambda: bool(asked), timeout=2000)
    assert asked[0][1] == ["EET end #0  EET end"]
    assert widget.chosen() == [(core, 0), (end, 0)]                  # kept


def test_a_deselect_the_player_chose_elsewhere_is_not_asked_about_again(qtbot, tmp_path):
    """Review of #81: the conflicts panel's Deselect, or the order page's
    "turn it off", is the player's answer already - no second question."""
    check = needing(((ADDON, 0), [[(TP2, 0)]]))
    widget, asked = guarded(qtbot, tmp_path, check, [(TP2, 0), (ADDON, 0)], "keep")
    widget.deselect([(TP2, 0)])
    qtbot.wait(50)
    assert asked == [] and widget.chosen() == [(ADDON, 0)]


# ------------------------- groups, forced options, no re-check (item 35)
def test_a_mod_ticked_whole_takes_each_groups_first_option(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    mod = widget.tree.topLevelItem(0)
    mod.setCheckState(0, Qt.CheckState.Checked)
    # #10 "classic", the first of the Portraits group - not Qt's last, #11
    assert widget.chosen() == [(TP2, 0), (TP2, 10), (TP2, 20)]


def test_a_mod_ticked_whole_keeps_the_option_already_chosen(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    check(widget, (TP2, 11))
    qtbot.wait(1)                                # two clicks: the event loop runs between
    widget.tree.topLevelItem(0).setCheckState(0, Qt.CheckState.Checked)
    assert widget.chosen() == [(TP2, 0), (TP2, 11), (TP2, 20)]


def click_box(widget, item):
    """The player's click on a row's box, by mouse."""
    from PySide6.QtWidgets import QStyle, QStyleOptionViewItem
    widget.show()
    widget.tree.scrollToItem(item)
    index = widget.tree.indexFromItem(item)
    option = QStyleOptionViewItem()
    widget.tree.itemDelegate().initStyleOption(option, index)
    option.rect = widget.tree.visualRect(index)
    box = widget.tree.style().subElementRect(
        QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, widget.tree)
    QTest.mouseClick(widget.tree.viewport(), Qt.MouseButton.LeftButton, pos=box.center())
    QTest.qWait(20)


def press_space(widget, item):
    widget.show()
    widget.tree.setCurrentItem(item)
    QTest.keyClick(widget.tree, Qt.Key.Key_Space)
    QTest.qWait(20)


@pytest.mark.parametrize("press", [click_box, press_space])
def test_a_mod_with_groups_is_ticked_and_unticked_by_its_box(qtbot, tmp_path, press):
    """4.5.0: the second click ticked every option of each group, and no
    click after it unticked the mod (Tweaks Anthology, the player's trial)."""
    widget = page(qtbot, tmp_path)
    mod = widget.tree.topLevelItem(0)
    for _again in range(3):
        press(widget, mod)
        assert widget.chosen() == [(TP2, 0), (TP2, 10), (TP2, 20)]
        press(widget, mod)
        assert widget.chosen() == []
        assert mod.checkState(0) == Qt.CheckState.Unchecked


def test_unticking_a_mod_counts_the_list_once(qtbot, tmp_path):
    """Each count reads every component of every mod: one per component made
    the window stand still for 8 seconds on Tweaks Anthology's 279."""
    widget = page(qtbot, tmp_path)
    mod = widget.tree.topLevelItem(0)
    press_space(widget, mod)
    assert len(widget.chosen()) == 3
    counts = []
    widget.completeChanged.connect(counts.append)
    press_space(widget, mod)
    assert widget.chosen() == [] and counts and len(counts) < 3
    assert widget.status.text().startswith("0 component(s)") and counts[-1] is False


def test_a_click_on_a_mod_partly_chosen_completes_it_and_keeps_the_option(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    check(widget, (TP2, 11))
    qtbot.wait(1)
    click_box(widget, widget.tree.topLevelItem(0))
    assert widget.chosen() == [(TP2, 0), (TP2, 11), (TP2, 20)]
    click_box(widget, widget.tree.topLevelItem(0))
    assert widget.chosen() == []


def test_a_click_beside_the_box_ticks_nothing(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    widget.show()
    rect = widget.tree.visualItemRect(widget.tree.topLevelItem(0))
    QTest.mouseClick(widget.tree.viewport(), Qt.MouseButton.LeftButton,
                     pos=QPoint(rect.right() - 5, rect.center().y()))
    assert widget.chosen() == []
    check(widget, (TP2, 0))                 # and a component's own box still counts
    assert widget.chosen() == [(TP2, 0)]


def test_a_mod_unticked_by_its_box_asks_once_about_those_that_need_it(qtbot, tmp_path):
    needs = needing(((ADDON, 0), [[(TP2, 0)]]))
    widget, asked = guarded(qtbot, tmp_path, needs,
                            [(TP2, 0), (TP2, 10), (TP2, 20), (ADDON, 0)], "keep")
    click_box(widget, widget.tree.topLevelItem(0))
    assert len(asked) == 1
    assert (TP2, 0) in widget.chosen()              # "keep"


FORCED = [dict(MODS[0], tp2s=[{"tp2": TP2, "origin": "tp2", "components": [
    component(0, "Restoration"),
    dict(component(10, "classic", "sub:Portraits", "Portraits"), forced=True),
    dict(component(11, "new", "sub:Portraits", "Portraits"), forced=True)]}])]


def test_the_only_option_of_a_forced_group_is_put_back(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, FORCED)
    check(widget, (TP2, 0))
    check(widget, (TP2, 10))
    check(widget, (TP2, 10), on=False)
    qtbot.waitUntil(lambda: (TP2, 10) in widget.chosen(), timeout=2000)
    assert "needs one option of this group" in widget.status.text()
    check(widget, (TP2, 11))                     # another option: allowed
    assert widget.chosen() == [(TP2, 0), (TP2, 11)]


def test_a_forced_group_goes_with_its_mod(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, FORCED)
    check(widget, (TP2, 0))
    check(widget, (TP2, 10))
    widget.tree.topLevelItem(0).setCheckState(0, Qt.CheckState.Unchecked)
    qtbot.wait(50)
    assert widget.chosen() == []


def test_a_check_is_not_run_again_when_nothing_it_reads_changed(qtbot, tmp_path):
    calls = []

    def counting(*args):
        calls.append(args[1])
        return dict(no_check(), rules_checked=1)
    widget = ModsPage(str(tmp_path), load=lambda game, project: json.loads(json.dumps(MODS)),
                      check=counting)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    check(widget, (TP2, 0))
    with qtbot.waitSignal(widget.checked, timeout=5000):
        widget.check_conflicts()
    ran = widget.checks
    check(widget, (TP2, 0), on=False)            # undone before the check
    check(widget, (TP2, 0))
    with qtbot.waitSignal(widget.checked, timeout=5000):
        widget.check_conflicts()
    assert widget.checks == ran                  # the same selection: not checked again
    api.save_decisions(str(tmp_path), {}, {"conflict-1": "fine"})   # a decision changed
    with qtbot.waitSignal(widget.checked, timeout=5000):
        widget.check_conflicts()
    assert widget.checks == ran + 1


MAYBE_MODS = [
    {"key": "tweaks", "name": "Tweak Anthology", "games": ["EET"], "categories": [],
     "status": ["stable"], "advisories": [], "version": "v16", "installed": None,
     "update_available": None, "latest": None, "last_update": "2025-08-25",
     "fetched": "2025-08-01", "maybe_updated": True, "page": "https://example.org/tweaks",
     "tp2s": [{"tp2": "tweaks/setup-tweaks.tp2", "origin": "tp2",
               "components": [component(0, "One")]}]},
    {"key": "other", "name": "Other", "games": ["EET"], "categories": [], "status": [],
     "advisories": [], "version": "1", "last_update": "2025-08-25", "fetched": None,
     "maybe_updated": False, "tp2s": [{"tp2": "other/setup-other.tp2", "origin": "tp2",
                                       "components": [component(0, "One")]}]},
]


def test_maybe_updated_is_shown_as_a_date_and_filtered(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, MAYBE_MODS)
    tweaks, other = widget.tree.topLevelItem(0), widget.tree.topLevelItem(1)
    assert tweaks.text(0) == "Tweak Anthology" and tweaks.text(1) == "v16 (maybe updated)"
    assert other.text(1) == "1"
    widget.filter.setCurrentText("Maybe updated")
    assert [widget.tree.topLevelItem(i).text(0) for i in range(2)
            if not widget.tree.topLevelItem(i).isHidden()] == ["Tweak Anthology"]
    widget.filter.setCurrentText("Updates available")   # a date is not an update
    assert all(widget.tree.topLevelItem(i).isHidden() for i in range(2))
    widget._show(tweaks)
    text = widget.details.toPlainText()
    assert "lcc-docs last update: 2025-08-25" in text
    assert "after your copy was fetched on 2025-08-01" in text and "not a version" in text


def test_a_release_update_and_a_date_both_show_and_a_plain_address_is_text(qtbot, tmp_path):
    """Review of #122: the column agrees with both filters; an http page is
    shown, never dropped and never a link."""
    both = dict(MAYBE_MODS[0], update_available=True, installed="v15",
                latest={"version": "v16"}, page="http://example.org/tweaks")
    widget = page(qtbot, tmp_path, [both])
    row = widget.tree.topLevelItem(0)
    assert row.text(1) == "v15 -> v16 (maybe updated)"
    widget._show(row)
    assert "http://example.org/tweaks" in widget.details.toPlainText()
    assert 'href="http://' not in widget.details.toHtml()


HOSTILE = ('<a href="https://evil.example">click</a> <img src="https://evil.example/x.png"> '
           'javascript:alert(1)')


def test_release_notes_and_krion64_notes_are_literal_text_with_source_and_day(qtbot, tmp_path):
    """Item 51: third-party text, escaped whole - no link, no image - and
    what krion64 saw is said with the day of its data."""
    mod = dict(MAYBE_MODS[1], krion_date="2026-10-22",
               krion_notes=[["Notes", HOSTILE]],
               release={"repo": "a/b", "tag": "v2", "date": "2026-07-03", "notes": HOSTILE,
                        "pushed": "2026-09-06", "archived": True, "checked": "2026-03-14"})
    widget = page(qtbot, tmp_path, [mod])
    widget._show(widget.tree.topLevelItem(0))
    text, markup = widget.details.toPlainText(), widget.details.toHtml()
    assert text.count(HOSTILE) == 2                       # shown as written, twice
    assert 'href="https://evil.example"' not in markup and "<img" not in markup
    # what the scan saw carries the day of its look, older than the data's
    assert "Archived on GitHub, according to krion64's scan of 2026-03-14 (a/b)" in text
    assert "Last push to a/b (krion64's scan of 2026-03-14): 2026-09-06" in text
    assert "Notes (krion64, data of 2026-10-22):" in text      # notes: the data's day


def test_what_krion64_says_may_be_needed_is_said_and_not_ticked(qtbot, tmp_path):
    """krion64's `rd` is a position in its own list: it went stale and picking
    SCS's AI also ticked "Ammo Removal"."""
    mods = json.loads(json.dumps(MODS))
    wanted = mods[0]["tp2s"][0]["components"][3]
    wanted["requires"], wanted["may_need"] = [], [0]
    widget = page(qtbot, tmp_path, mods)
    base, item = widget.items[(TP2, 0)], widget.items[(TP2, 20)]
    item.setCheckState(0, Qt.CheckState.Checked)
    assert base.checkState(0) == Qt.CheckState.Unchecked
    assert "may need" in item.toolTip(0) and "Restoration" in item.toolTip(0)


def test_a_need_ticked_for_you_can_be_taken_off_and_does_not_come_back(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    asked = []
    widget.ask_dependents = lambda removed, needing: asked.append(needing) or "only"
    base, item = widget.items[(TP2, 0)], widget.items[(TP2, 20)]
    item.setCheckState(0, Qt.CheckState.Checked)
    assert base.checkState(0) == Qt.CheckState.Checked
    base.setCheckState(0, Qt.CheckState.Unchecked)
    qtbot.waitUntil(lambda: bool(asked))        # said what needs it, and asked
    assert base.checkState(0) == Qt.CheckState.Unchecked
    widget.items[(TP2, 10)].setCheckState(0, Qt.CheckState.Checked)
    qtbot.wait(50)
    assert base.checkState(0) == Qt.CheckState.Unchecked


def test_without_the_day_of_krion64s_data_it_says_so(qtbot, tmp_path):
    mod = dict(MAYBE_MODS[1], krion_date=None, krion_notes=[["Notes", "x"]])
    widget = page(qtbot, tmp_path, [mod])
    widget._show(widget.tree.topLevelItem(0))
    assert "Notes (krion64, date of its data not known): x" in widget.details.toPlainText()


def test_a_scan_with_no_day_of_its_own_says_so(qtbot, tmp_path):
    mod = dict(MAYBE_MODS[1], krion_date="2026-10-22",
               release={"repo": "a/b", "tag": "v2", "pushed": "2026-09-06"})
    widget = page(qtbot, tmp_path, [mod])
    widget._show(widget.tree.topLevelItem(0))
    assert ("Last push to a/b (krion64, data of 2026-10-22, day of its scan not known)"
            in widget.details.toPlainText())


# ---------------------- the project's languages (the player's request) ----
def lang_mod(key, languages, name=None, text_free=False, languages_from=("lcc",)):
    return {"key": key, "name": name or key, "games": ["EET"], "categories": [],
            "status": [], "advisories": [], "languages": list(languages),
            "languages_from": list(languages_from) if languages else [],
            "text_free": text_free,
            "tp2s": [{"tp2": f"{key}/{key}.tp2", "origin": "krion64",
                      "components": [component(0, "Main")]}]}


LANG_MODS = [
    lang_mod("italiano", ["it_IT", "fr_FR"]),
    lang_mod("english", ["en_US"]),
    lang_mod("russian", ["ru_RU", "pl_PL"]),
    lang_mod("chinese", ["zh_CN"]),
    lang_mod("nobody", []),                                  # lcc-docs lists none
    lang_mod("quiet", [], text_free=True, languages_from=("tp2",)),
    lang_mod("eefixpack", ["ru_RU"]),                        # a core tool
]


def shown(widget):
    return sorted(widget.tree.topLevelItem(i).data(0, ROLE)[1]
                  for i in range(widget.tree.topLevelItemCount())
                  if not widget.tree.topLevelItem(i).isHidden())


def test_mods_in_none_of_the_projects_languages_are_hidden_and_counted(qtbot, tmp_path):
    """The player: "if I choose only Italian and English, do not propose mods
    that have none of them"."""
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT", "en_US"])
    widget = page(qtbot, tmp_path, LANG_MODS)
    assert shown(widget) == ["eefixpack", "english", "italiano", "nobody", "quiet"]
    note = widget.languages_note.text()
    assert "Italian, English" in note and "2 mods" in note
    assert widget.show_all_languages.text().endswith("(2)")
    widget.show_all_languages.setChecked(True)
    assert shown(widget) == sorted(m["key"] for m in LANG_MODS)


def test_unknown_and_text_free_are_said_in_their_row(qtbot, tmp_path):
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    widget = page(qtbot, tmp_path, LANG_MODS)
    rows = {widget.tree.topLevelItem(i).data(0, ROLE)[1]: widget.tree.topLevelItem(i)
            for i in range(widget.tree.topLevelItemCount())}
    column = widget.LANGUAGES_COLUMN
    assert rows["nobody"].text(column) == "languages unknown"
    assert rows["quiet"].text(column) == "no text"
    assert rows["italiano"].text(column) == "Italian, French"


def test_a_chosen_mod_is_never_dropped_silently(qtbot, tmp_path):
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    api.save_selection(str(tmp_path), "EET", [("russian/russian.tp2", 0)])
    widget = page(qtbot, tmp_path, LANG_MODS)
    assert "russian" in shown(widget)
    assert widget.chosen() == [("russian/russian.tp2", 0)]
    assert "russian" in widget.languages_note.text()       # said: kept although chosen


def test_without_a_preference_nothing_is_hidden_and_that_is_said(qtbot, tmp_path):
    api.save_project(str(tmp_path), "EET")
    widget = page(qtbot, tmp_path, LANG_MODS)
    assert shown(widget) == sorted(m["key"] for m in LANG_MODS)
    assert "No language preference" in widget.languages_note.text()
    assert not widget.show_all_languages.isEnabled()


def test_a_preference_changed_since_is_applied_when_the_page_is_shown_again(qtbot, tmp_path):
    """Review of #183: Next, Back, another language, Next kept the old one."""
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    widget = page(qtbot, tmp_path, LANG_MODS)
    assert "english" not in shown(widget)
    api.save_project(str(tmp_path), "EET", language_preference=["en_US"])
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    assert "english" in shown(widget) and "italiano" not in shown(widget)
    assert "Languages: English" in widget.languages_note.text()


def test_a_mod_chosen_by_a_preset_is_shown_and_named(qtbot, tmp_path):
    """Review of #183: a choice made by code (preset, Resolve, a conflict's
    option) left the mod hidden."""
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    widget = page(qtbot, tmp_path, LANG_MODS)
    assert "russian" not in shown(widget)
    widget.apply_preset([("russian/russian.tp2", 0)])
    qtbot.waitUntil(lambda: "russian" in shown(widget), timeout=2000)
    assert "russian" in widget.languages_note.text()


def test_a_mod_unchosen_keeps_its_row_but_is_no_longer_named(qtbot, tmp_path):
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    api.save_selection(str(tmp_path), "EET", [("russian/russian.tp2", 0)])
    widget = page(qtbot, tmp_path, LANG_MODS)
    check(widget, ("russian/russian.tp2", 0), on=False)
    widget.apply_filter()
    assert "russian" in shown(widget)
    assert "russian" not in widget.languages_note.text()


def test_many_chosen_mods_are_named_five_and_the_rest_counted(qtbot, tmp_path):
    """Review of #183: 60 names pushed the tree from 584 to 239 px."""
    many = [lang_mod(f"ru{n:02}", ["ru_RU"]) for n in range(12)]
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    api.save_selection(str(tmp_path), "EET", [(f"ru{n:02}/ru{n:02}.tp2", 0) for n in range(12)])
    widget = page(qtbot, tmp_path, many)
    note = widget.languages_note.text()
    assert "ru04" in note and "ru05" not in note and "and 7 more" in note
    assert "ru11" in widget.languages_note.toolTip()


def test_a_search_that_finds_only_hidden_mods_says_so(qtbot, tmp_path):
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    widget = page(qtbot, tmp_path, LANG_MODS)
    widget.search.setText("chinese")
    assert shown(widget) == []
    assert "1 mod matching the search is hidden" in widget.languages_note.text()


def test_a_list_that_fails_to_load_says_nothing_of_languages(qtbot, tmp_path):
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    widget = page(qtbot, tmp_path, LANG_MODS)
    widget._failed("no network")
    assert widget.languages_note.text() == ""


def test_ticks_not_saved_yet_survive_a_change_of_language(qtbot, tmp_path):
    """Second review of #183 (high): a mod ticked, Back, another language,
    Next - the ticks went, read again from selection.json."""
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT", "en_US"])
    widget = page(qtbot, tmp_path, LANG_MODS)
    check(widget, ("english/english.tp2", 0))
    api.save_project(str(tmp_path), "EET", language_preference=["en_US"])
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    assert widget.chosen() == [("english/english.tp2", 0)]


def test_unticking_under_chosen_only_never_hides_the_row_by_itself(qtbot, tmp_path):
    """Second review of #183: the 50 ms refresh hid the row, and no other
    component of it could be chosen."""
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT", "en_US"])
    widget = page(qtbot, tmp_path, LANG_MODS)
    check(widget, ("english/english.tp2", 0))
    widget.filter.setCurrentText("Chosen only")
    assert shown(widget) == ["english"]
    check(widget, ("english/english.tp2", 0), on=False)
    qtbot.wait(150)
    assert shown(widget) == ["english"]


def test_a_language_changed_while_the_list_loads_is_applied(qtbot, tmp_path):
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    loads = []

    def load(game, project):
        if not loads:
            api.save_project(str(tmp_path), "EET", language_preference=["en_US"])
        loads.append(project.get("language_preference"))
        return json.loads(json.dumps(LANG_MODS))
    widget = ModsPage(str(tmp_path), load=load, check=no_check)
    qtbot.addWidget(widget)
    widget.start("EET")
    qtbot.waitUntil(lambda: len(loads) == 2 and widget._thread is None, timeout=5000)
    assert widget.preference == ["en_US"] and "english" in shown(widget)


def test_after_a_failed_load_the_note_stays_empty(qtbot, tmp_path):
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    widget = page(qtbot, tmp_path, LANG_MODS)
    check(widget, ("italiano/italiano.tp2", 0))       # starts the 50 ms refresh
    widget._failed("no network")
    qtbot.wait(150)
    assert widget.languages_note.text() == ""


def test_a_mod_in_every_language_says_so(qtbot, tmp_path):
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    every = dict(lang_mod("anymod", []), any_language=True)
    widget = page(qtbot, tmp_path, [every])
    assert widget.tree.topLevelItem(0).text(widget.LANGUAGES_COLUMN) == "every language"


def test_a_tick_on_the_old_list_while_the_new_one_loads_is_kept(qtbot, tmp_path):
    """Third review of #183: the ticks were taken when the reload started,
    while the old tree stayed clickable - a tick put there was lost and one
    taken off came back, so selection.json could differ from chosen()."""
    import threading
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT", "en_US"])
    gate, loads = threading.Event(), []

    def load(game, project):
        if loads:
            gate.wait(5)
        loads.append(1)
        return json.loads(json.dumps(LANG_MODS))
    widget = ModsPage(str(tmp_path), load=load, check=no_check)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    check(widget, ("italiano/italiano.tp2", 0))
    api.save_project(str(tmp_path), "EET", language_preference=["en_US"])
    widget.start("EET")                                 # held: the old tree is still there
    check(widget, ("english/english.tp2", 0))
    check(widget, ("italiano/italiano.tp2", 0), on=False)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        gate.set()
    assert widget.chosen() == [("english/english.tp2", 0)]


def test_a_failed_load_leaves_nothing_chosen_and_next_off(qtbot, tmp_path):
    """Third review of #183: the tree was emptied but not the items, so Back
    raised "QTreeWidgetItem already deleted" and Next stayed on."""
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    widget = page(qtbot, tmp_path, LANG_MODS)
    check(widget, ("italiano/italiano.tp2", 0))
    with qtbot.waitSignal(widget.completeChanged, timeout=1000,
                          check_params_cb=lambda complete: complete is False):
        widget._failed("no network")
    assert widget.chosen() == [] and widget.labels() == {} and not widget.is_complete()


# --------------------------------------------- EET and its end (ADR-0075)
CORE, END = "eet/EET.tp2", "EET_end/EET_end.tp2"
EET_MODS = [
    {"key": "eet", "name": "EET", "games": ["EET"], "categories": [], "status": [],
     "advisories": [], "tp2s": [{"tp2": CORE, "key": "eet", "origin": "tp2", "components": [
         dict(component(0, "EET core"), finished_by="eetend"), component(1, "Shortcut")]}]},
    {"key": "eetend", "name": "EET end", "games": ["EET"], "categories": [], "status": [],
     "advisories": [], "tp2s": [{"tp2": END, "key": "eetend", "origin": "tp2", "components": [
         component(0, "Standard installation", "sub:x"),
         component(1, "And update saves", "sub:x")]}]},
]


def test_choosing_eets_core_chooses_eet_end_and_says_so(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, EET_MODS)
    check(widget, (CORE, 0))
    assert widget.chosen() == [(CORE, 0), (END, 0)]
    assert "EET needs it, after every other mod" in widget.status.text()
    check(widget, (END, 0), False)                         # the player may still say no
    assert widget.chosen() == [(CORE, 0)]


def test_eets_other_components_and_a_chosen_end_change_nothing(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, EET_MODS)
    check(widget, (CORE, 1))
    assert widget.chosen() == [(CORE, 1)]
    check(widget, (END, 1))
    check(widget, (CORE, 0))
    assert sorted(widget.chosen()) == [(END, 1), (CORE, 0), (CORE, 1)]


def test_without_the_core_eet_end_is_not_said_to_be_needed(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, EET_MODS)
    check(widget, (CORE, 0))
    widget.ask_dependents = lambda removed, needing: "only"
    check(widget, (CORE, 0), False)
    assert "EET needs it" not in widget.status.text()


def test_a_choice_saved_before_the_mods_were_lower_cased_is_kept(qtbot, tmp_path):
    """Review of #182: EET_end was unticked, silently, at the next start."""
    api.save_selection(str(tmp_path), "EET", [(CORE, 0), (END, 0)])
    lowered = json.loads(json.dumps(EET_MODS).replace(CORE, CORE.lower())
                         .replace(END, END.lower()))
    widget = page(qtbot, tmp_path, lowered)
    assert widget.chosen() == [(CORE.lower(), 0), (END.lower(), 0)]


# ------------------- a newer release for a downloaded copy (ADR-0079) ----
def test_a_downloaded_copy_with_a_newer_release_is_an_update_and_says_so(qtbot, tmp_path):
    newer = {"version": "v18", "installed": "v17", "repo": "Pocket-Plane-Group/bg1ub",
             "date": "2026-11-02", "url": None, "installed_from": "release"}
    mods = [dict(MODS[0], installed=None, latest={"version": "v19-beta"}, newer=newer),
            dict(MODS[1], update_available=None)]
    widget = page(qtbot, tmp_path, mods)
    row = next(widget.tree.topLevelItem(i) for i in range(widget.tree.topLevelItemCount())
               if widget.tree.topLevelItem(i).data(0, ROLE)[1] == "bg1ub")
    assert row.text(1) == "v17 -> v18"
    assert "Download" in row.toolTip(1) and "Newer release" in row.toolTip(1)
    widget.filter.setCurrentText("Updates available")
    hidden = {widget.tree.topLevelItem(i).data(0, ROLE)[1]: widget.tree.topLevelItem(i).isHidden()
              for i in range(widget.tree.topLevelItemCount())}
    assert hidden == {"bg1ub": False, "unknown": True}


@pytest.mark.parametrize("copy_from, said", [
    (None, None),                              # not downloaded: a download takes it there
    ("someone/questpack", None),               # came from that repository: offered
    ("", "offered only for a copy that came from this repository"),   # from elsewhere
    ("other/questpack", "offered only for a copy that came from this repository"),
])
def test_a_release_shown_only_says_only_what_is_true(copy_from, said):
    """Third review of #192: "a download never offers it" was false for a copy
    from that repository (the run compares a GitHub copy with its own), and
    misleading for a mod not downloaded yet."""
    from iemod_fetch_gui.pages.mods import _krion_lines
    release = {"repo": "someone/questpack", "tag": "v2.0", "offered": False}
    text = " ".join(_krion_lines({"release": release, "copy_from": copy_from}))
    assert "v2.0" in text and "never offers" not in text and "by hand" not in text
    assert (said in text) if said else ("offered only" not in text)


# ------------------------------------- EE Fixpack on both games (ADR-0091)
FIXPACK = "eefixpack/setup-eefixpack.tp2"


def both_mods():
    mods = json.loads(json.dumps(MODS))
    mods.append({"key": "eefixpack", "name": "EE Fixpack", "games": ["EET"], "categories": [],
                 "status": [], "advisories": [], "bg2ee_too": True,
                 "tp2s": [{"tp2": FIXPACK, "origin": "krion64",
                           "components": [component(0, "Core"), component(2, "Text")]}]})
    return mods


def test_the_fixpack_goes_on_bg2ee_only_when_asked(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, both_mods())
    assert widget.both.isVisibleTo(widget) and not widget.both.isChecked()
    widget.items[(FIXPACK, 0)].setCheckState(0, Qt.CheckState.Checked)
    assert widget.chosen() == [(FIXPACK, 0)]
    widget.both.setChecked(True)
    assert widget.chosen() == [(FIXPACK, 0), ("bg2ee:" + FIXPACK, 0)]
    assert "in 1 mod(s)" in widget.status.text()


def test_without_the_fixpack_there_is_no_box(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    assert not widget.both.isVisibleTo(widget)


def two_installs(folder, bgee, eet):
    def rows(numbers):
        return [{"tp2": FIXPACK, "component": n} for n in numbers]

    (folder / api.SELECTION_FILE).write_text(json.dumps({"schema_version": 1, "installs": [
        {"game": "BGEE", "components": rows(bgee)},
        {"game": "EET", "components": rows(eet)}]}))


@pytest.mark.parametrize("bgee, eet", [([0], [0]), ([0], [2]), ([], [0])])
def test_two_installs_saved_again_untouched_are_the_same(qtbot, tmp_path, bgee, eet):
    two_installs(tmp_path, bgee, eet)
    page(qtbot, tmp_path, both_mods()).save()
    again = api.load_selection(str(tmp_path / api.SELECTION_FILE))
    assert {i.game: [c.component for c in i.components] for i in again.installs} \
        == {"BGEE": bgee, "EET": eet}


def test_a_list_that_fails_to_load_keeps_no_copy(qtbot, tmp_path):
    two_installs(tmp_path, [], [0])
    widget = page(qtbot, tmp_path, both_mods())
    widget._failed("no network")
    assert widget.chosen() == [] and not widget.is_complete()
    assert not widget.both.isChecked() and not widget.both.isVisibleTo(widget)


def test_a_different_copy_is_said_and_follows_the_next_tick(qtbot, tmp_path):
    two_installs(tmp_path, [0], [2])
    widget = page(qtbot, tmp_path, both_mods())
    assert widget.both.text().endswith("(there: #2)")
    check(widget, (FIXPACK, 2))
    assert widget.chosen() == [(FIXPACK, 0), (FIXPACK, 2),
                               ("bg2ee:" + FIXPACK, 0), ("bg2ee:" + FIXPACK, 2)]
    assert "there" not in widget.both.text()


def test_a_copy_of_its_own_is_dropped_by_the_box_and_shown_by_chosen_only(qtbot, tmp_path):
    two_installs(tmp_path, [], [2])
    widget = page(qtbot, tmp_path, both_mods())
    widget.filter.setCurrentText("Chosen only")
    widget.apply_filter()
    row = next(widget.tree.topLevelItem(n) for n in range(widget.tree.topLevelItemCount())
               if widget.tree.topLevelItem(n).text(0).startswith("EE Fixpack"))
    assert not row.isHidden()
    widget.both.setChecked(False)
    widget.both.setChecked(True)
    assert widget.chosen() == []                 # nothing ticked: nothing copied


def test_deselect_takes_exactly_the_game_asked_for(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, both_mods())
    check(widget, (FIXPACK, 0))
    widget.both.setChecked(True)
    widget.deselect([("bg2ee:" + FIXPACK, 0)])
    assert widget.chosen() == [(FIXPACK, 0)] and not widget.both.isChecked()
    widget.both.setChecked(True)
    widget.deselect([(FIXPACK, 0)])
    assert widget.chosen() == [("bg2ee:" + FIXPACK, 0)]
    assert widget._name(("bg2ee:" + FIXPACK, 0)).endswith(" on BG2:EE")


def test_install_of_the_fixpack_already_ticked_asks_for_the_other_game(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, both_mods())
    check(widget, (FIXPACK, 0))
    widget._choose_in("eefixpack", [0])
    assert widget.both.isChecked()


def test_a_copy_component_the_list_lacks_is_said(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, both_mods())
    lacking = ("bg2ee:" + FIXPACK.upper(), 9)
    assert widget.apply_preset([("bg2ee:" + FIXPACK, 0), lacking]) == [lacking]


def test_a_preset_asking_for_both_ticks_the_box_and_keeps_its_own_components(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, both_mods())
    wanted = [(FIXPACK, 0), ("bg2ee:" + FIXPACK, 0), ("bg2ee:" + FIXPACK, 2)]
    assert widget.apply_preset([(FIXPACK, 0), (FIXPACK, 2), *wanted[1:]]) == []
    assert widget.both.isChecked() and len(widget.chosen()) == 4
    assert widget.apply_preset(wanted) == []
    assert widget.both.isChecked()
    assert widget.chosen() == wanted             # BG:EE is given nothing it did not ask


def test_a_saved_choice_of_both_shown_and_saved_again_keeps_both(qtbot, tmp_path):
    first = page(qtbot, tmp_path, both_mods())
    first.items[(FIXPACK, 0)].setCheckState(0, Qt.CheckState.Checked)
    first.both.setChecked(True)
    path = tmp_path / api.SELECTION_FILE
    path.write_text(json.dumps({"schema_version": 1, "installs": [
        {"game": "BGEE", "components": [{"tp2": FIXPACK, "component": 0}]},
        {"game": "EET", "components": [{"tp2": FIXPACK, "component": 0}]}]}))
    again = page(qtbot, tmp_path, both_mods())
    assert again.both.isChecked()
    assert again.chosen() == [(FIXPACK, 0), ("bg2ee:" + FIXPACK, 0)]


def test_a_conflict_on_the_copy_alone_still_shows_the_mod(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, both_mods())
    widget.conflicts = {"rules_checked": 1, "findings": [{
        "id": "x", "kind": "incompatible", "severity": "error", "options": [],
        "left": {"chosen": [["bg2ee:" + FIXPACK, 0]]}, "right": None}]}
    assert widget._in_conflict() == {"eefixpack"}


def test_the_order_pages_turn_off_takes_one_games_copy():
    unit = {"components": [[FIXPACK, 0, "Core"]]}
    keys = [(FIXPACK, 0), ("bg2ee:" + FIXPACK, 0)]
    for copy, expected in ((True, keys[1:]), (False, keys[:1]), (None, keys)):
        assert [k for k in keys if _same_component(unit, copy)(k)] == expected


def test_one_install_ticks_no_box_and_a_path_of_another_case_is_found(qtbot, tmp_path):
    (tmp_path / api.SELECTION_FILE).write_text(json.dumps({"schema_version": 1, "installs": [
        {"game": "EET", "components": [{"tp2": FIXPACK, "component": 0}]}]}))
    widget = page(qtbot, tmp_path, both_mods())
    assert widget.chosen() == [(FIXPACK, 0)] and not widget.both.isChecked()
    assert widget.apply_preset([("bg2ee:" + FIXPACK.upper(), 2)]) == []
    assert widget.chosen() == [("bg2ee:" + FIXPACK, 2)]


def test_chosen_only_asks_for_the_copy_once_whatever_the_list(qtbot, tmp_path, monkeypatch):
    two_installs(tmp_path, [], [0])
    widget = page(qtbot, tmp_path, both_mods())
    widget.filter.setCurrentText("Chosen only")
    calls = []
    real = widget._copied
    monkeypatch.setattr(widget, "_copied", lambda: calls.append(1) or real())
    widget.apply_filter()
    assert len(calls) == 1 and widget.tree.topLevelItemCount() > 1


def test_a_copy_written_in_capitals_is_found(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, both_mods())
    path = "eefixpack/SETUP-EEFIXPACK.TP2"
    assert widget.apply_preset([("bg2ee:" + path, 2)]) == []
    assert widget.chosen() == [("bg2ee:" + FIXPACK, 2)]


def test_install_keeps_a_copy_of_its_own_and_adds_to_it(qtbot, tmp_path):
    two_installs(tmp_path, [0], [2])
    widget = page(qtbot, tmp_path, both_mods())
    widget._choose_in("eefixpack", [0])
    assert widget.chosen() == [(FIXPACK, 0), ("bg2ee:" + FIXPACK, 0), ("bg2ee:" + FIXPACK, 2)]


def test_install_with_nothing_ticked_ticks_bgee_and_leaves_the_box(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, both_mods())
    widget._choose_in("eefixpack", [0])
    assert widget.chosen() == [(FIXPACK, 0)] and not widget.both.isChecked()


def test_keep_it_keeps_the_copy_of_its_own(qtbot, tmp_path, monkeypatch):
    two_installs(tmp_path, [0], [2])
    widget = page(qtbot, tmp_path, both_mods())
    monkeypatch.setattr(widget, "dependents", lambda removed: {(FIXPACK, 2)})
    monkeypatch.setattr(widget, "ask_dependents", lambda removed, needing: "keep")
    check(widget, (FIXPACK, 0), False)
    qtbot.waitUntil(lambda: widget.items[(FIXPACK, 0)].checkState(0)
                    == Qt.CheckState.Checked, timeout=2000)
    assert widget.chosen() == [(FIXPACK, 0), ("bg2ee:" + FIXPACK, 2)]


def test_a_box_ticked_first_stays_through_a_deselect_and_a_reload(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, both_mods())
    widget.both.setChecked(True)
    other = next(key for key in widget.items if key[0] != FIXPACK)
    widget.deselect([other])
    assert widget.both.isChecked()
    widget._carry = set()
    widget._fill(both_mods())
    assert widget.both.isChecked()


def test_what_a_preset_lacks_names_the_game():
    assert _left_out("bg2ee:" + FIXPACK, 9) == f"{FIXPACK} #9 on BG2:EE"
    assert _left_out(FIXPACK, 9) == f"{FIXPACK} #9"


def test_one_games_copy_refused_is_said_and_unticked_alone(qtbot, tmp_path):
    """ADR-0092 with ADR-0091: two rows, each with its game and its button."""
    widget = page(qtbot, tmp_path, both_mods())
    widget.items[(FIXPACK, 0)].setCheckState(0, Qt.CheckState.Checked)
    widget.both.setChecked(True)
    copy = "bg2ee:" + FIXPACK
    widget._set_conflicts({"rules_checked": 1, "planned": True, "findings": [], "refusals": {
        "refused": [{"mod": "EE Fixpack", "key": "eefixpack", "component": 0, "name": "Core",
                     "log": log, "where": where, "chosen": [[tp2, 0]], "reason": "needs a game"}
                    for log, where, tp2 in (("WeiDU-BGEE.log", "BG:EE", FIXPACK),
                                            ("WeiDU.log", "BG2:EE", copy))]}})
    from PySide6.QtWidgets import QLabel
    said = [label.text() for label in widget.panel.body.findChildren(QLabel)]
    assert "EE Fixpack: Core (#0) on BG2:EE - needs a game" in said
    assert "EE Fixpack: Core (#0) on BG:EE - needs a game" in said
    assert widget._in_conflict() == {mod["key"] for mod in widget.mods if mod.get("bg2ee_too")}
    widget.panel.buttons["refused:eefixpack#0@BG2:EE"].click()
    assert widget.chosen() == [(FIXPACK, 0)]


def test_a_preset_has_what_was_taken_out_judged_anew(qtbot, tmp_path, monkeypatch):
    """ADR-0093: chosen again by a list, not by the player's own word."""
    widget = page(qtbot, tmp_path)
    asked = []
    monkeypatch.setattr(api, "forget_taken_out", lambda *args: asked.append(args))
    widget.apply_preset([(TP2, 0)])
    assert asked == [(str(tmp_path), [(TP2, 0)])]


def test_one_ticked_again_by_hand_is_written_down_as_put_back(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    entry = api.notes.TakenOut(TP2.upper().replace(".TP2", ".tp2"), 0, "BG2EE", "patch", "2.7")
    (tmp_path / api.NOTES_FILE).write_text(api.notes.render(api.notes.take_out(
        api.notes.empty(), [entry])), encoding="utf-8")
    widget.items[(TP2, 0)].setCheckState(0, Qt.CheckState.Checked)
    widget.apply_preset([(TP2, 0)])
    entry, = api.notes.taken_out(api._load_notes(str(tmp_path)))
    assert entry.put_back


def test_put_back_does_not_look_at_the_case_of_a_path(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr("iemod_fetch_gui.text.critical", lambda *_args: None)
    widget = page(qtbot, tmp_path)
    widget.items[(TP2.upper(), 0)] = item = widget.items.pop((TP2, 0))
    assert widget.put_back([{"tp2": TP2, "component": 0, "game": "BG2EE", "mod": "x"}])
    assert item.checkState(0) == Qt.CheckState.Checked


def test_saving_writes_down_what_was_ticked_again(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    (tmp_path / api.NOTES_FILE).write_text(api.notes.render(api.notes.take_out(
        api.notes.empty(), [api.notes.TakenOut(TP2, 0, "BG2EE", "patch", "2.7")])), encoding="utf-8")
    widget.items[(TP2, 0)].setCheckState(0, Qt.CheckState.Checked)
    widget.save()
    entry, = api.notes.taken_out(api._load_notes(str(tmp_path)))
    assert entry.put_back


# ------------------------------------------------ the EET list (ADR-0084)
def eet_mods():
    mods = json.loads(json.dumps(MODS))
    mods[0]["eet_list"] = {"listed": True, "section": "native", "minimum": "18",
                           "copy": "older", "said": "v18 or above <CAUTION> both games"}
    mods[1]["eet_list"] = {"listed": False}
    return mods


def test_the_card_says_what_the_eet_list_says_and_the_filter_keeps_its_mods(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, eet_mods())
    widget.tree.setCurrentItem(widget.tree.topLevelItem(0))
    card = widget.details.toPlainText()
    assert "In the official EET list, from v18 up" in card and "older than v18" in card
    assert "\u201cv18 or above <CAUTION> both games\u201d" in card
    widget._show(widget.tree.topLevelItem(1))       # a row with no components
    card = widget.details.toPlainText()
    assert "Not found in the official EET list" in card and "under another name" in card
    widget.filter.setCurrentText("In the EET list")
    assert [widget.tree.topLevelItem(i).isHidden() for i in range(2)] == [False, True]


def test_with_no_list_there_is_no_filter_and_no_word_of_it(qtbot, tmp_path):
    widget = page(qtbot, tmp_path)
    assert widget.filter.findText("In the EET list") < 0
    widget.tree.setCurrentItem(widget.tree.topLevelItem(0))
    assert "EET list" not in widget.details.toPlainText()


def test_a_choice_made_before_the_download_ticks_the_file_that_came(qtbot, tmp_path):
    (tmp_path / api.SELECTION_FILE).write_text(json.dumps({"schema_version": 1, "installs": [
        {"game": "EET", "components": [{"tp2": "eefixpack/eefixpack.tp2", "component": 2}]}]}))
    widget = page(qtbot, tmp_path, both_mods())        # the list has setup-eefixpack.tp2
    assert widget.chosen() == [(FIXPACK, 2)]


def downloaded(tmp_path, *components):
    (tmp_path / api.SELECTION_FILE).write_text(json.dumps({"schema_version": 1, "installs": [
        {"game": "EET", "components": [
            {"tp2": FIXPACK, "component": n, "label": label} for n, label in components]}]}))
    mods = both_mods()
    mods[-1]["tp2s"][0]["origin"] = "tp2"          # it has been downloaded
    return mods


@pytest.mark.parametrize("to, answer, chosen", [
    (None, None, []),
    (2, QMessageBox.StandardButton.Yes, [(FIXPACK, 2)]),
    (2, QMessageBox.StandardButton.No, [])])
def test_a_number_that_changed_meaning_is_unticked_or_moved_and_said(
        qtbot, tmp_path, monkeypatch, to, answer, chosen):
    """Chosen from a list before the download: the mod now has something else
    at that number (ADR-0096)."""
    said = []
    monkeypatch.setattr(qtext, "information", lambda *args: said.append(args[2]))
    monkeypatch.setattr(qtext, "question", lambda *args: answer)
    threads = []

    def found(rows, labels, target, *_):
        threads.append(QThread.currentThread())     # cdtweaks' 451 took 10.7 s
        return {key: api.NameCheck(labels[key], "Missing icon frames", to) for key in rows}

    monkeypatch.setattr(api, "changed_components", found)
    mods = downloaded(tmp_path, (0, "Classic Icon Fix"), (9, "Gone"))
    widget = page(qtbot, tmp_path, mods)
    qtbot.waitUntil(lambda: bool(said), timeout=5000)
    assert widget.chosen() == chosen
    assert "Missing icon frames" in said[0] and "Gone (#9) is not in" in said[0]
    assert threads and widget.thread() not in threads


def test_the_name_goes_with_a_choice_that_finds_its_file(qtbot, tmp_path, monkeypatch):
    """Chosen as x/x.tp2, presumed; it came as x/setup-x.tp2, and its number is
    another thing there (review of the union with ADR-0096)."""
    asked = []
    monkeypatch.setattr(qtext, "information", lambda *args: None)
    monkeypatch.setattr(api, "changed_components", lambda rows, labels, *_: asked.append(
        dict(labels)) or {key: api.NameCheck(labels[key], "Another", None) for key in rows})
    (tmp_path / api.SELECTION_FILE).write_text(json.dumps({"schema_version": 1, "installs": [
        {"game": "EET", "components": [
            {"tp2": "eefixpack/eefixpack.tp2", "component": 0, "label": "Classic Icon Fix"}]}]}))
    mods = both_mods()
    mods[-1]["tp2s"][0]["origin"] = "tp2"
    widget = page(qtbot, tmp_path, mods)
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)
    assert asked == [{(FIXPACK, 0): "Classic Icon Fix"}] and widget.chosen() == []


def test_a_number_the_mod_no_longer_has_is_told_once_and_keeps_its_name(qtbot, tmp_path,
                                                                        monkeypatch):
    said = []
    monkeypatch.setattr(qtext, "information", lambda *args: said.append(args[2]))
    monkeypatch.setattr(api, "changed_components", lambda *_: {})
    mods = downloaded(tmp_path, (9, "Gone"))
    for _start in range(2):
        widget = page(qtbot, tmp_path, mods)
        assert len(said) == 1 and "Gone (#9) is not in the downloaded mod" in said[0]
        assert f"{FIXPACK} #9 (Gone)" in widget.status.text()
        assert "will not be installed" in widget.status.text()
        widget.save()
        (install,) = api.load_selection(str(tmp_path / api.SELECTION_FILE)).installs
        assert [(c.component, c.label) for c in install.components] == [(9, "Gone")]


def test_a_preset_with_a_number_the_mod_lacks_is_told_in_one_sentence(qtbot, tmp_path,
                                                                      monkeypatch):
    said = []
    monkeypatch.setattr(qtext, "information", lambda *args: said.append(args[2]))
    monkeypatch.setattr(api, "changed_components", lambda *_: {})
    mods = both_mods()
    mods[-1]["tp2s"][0]["origin"] = "tp2"
    widget = page(qtbot, tmp_path / "project", mods)
    downloaded(tmp_path, (0, "Core"), (9, "Gone"))
    monkeypatch.setattr(qtext, "choose_file", lambda *_: str(tmp_path / api.SELECTION_FILE))
    widget._load_preset()
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)
    assert len(said) == 1 and said[0].count("#9") == 1
    assert widget.chosen() == [(FIXPACK, 0)] and widget.absent() == [f"{FIXPACK} #9 (Gone)"]
    assert api.gone_told(str(tmp_path / "project")) == {(FIXPACK, 9)}     # not told again


def test_a_download_reads_the_list_again_for_what_it_lacked(qtbot, tmp_path, monkeypatch):
    """Its mod may have come: all else chosen is of mods already here."""
    monkeypatch.setattr(qtext, "information", lambda *args: None)
    monkeypatch.setattr(api, "changed_components", lambda *_: {})
    lists = [both_mods()[:-1], both_mods()]
    lists[1][-1]["tp2s"][0]["origin"] = "tp2"
    downloaded(tmp_path, (0, "Core"))
    widget = ModsPage(str(tmp_path), load=lambda *_: lists.pop(0), check=no_check)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    assert widget.chosen() == [] and widget.absent() == [f"{FIXPACK} #0 (Core)"]
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.reload()
    assert widget.chosen() == [(FIXPACK, 0)] and widget.absent() == []


def test_what_bg2ees_own_copy_lost_is_not_forgotten_either(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(qtext, "information", lambda *args: None)
    (tmp_path / api.SELECTION_FILE).write_text(json.dumps({"schema_version": 1, "installs": [
        {"game": game, "components": [{"tp2": FIXPACK, "component": n, "label": "x"} for n in ns]}
        for game, ns in (("BGEE", [0]), ("EET", [0, 7]))]}))
    mods = both_mods()
    mods[-1]["tp2s"][0]["origin"] = "tp2"
    widget = page(qtbot, tmp_path, mods)
    assert widget.absent() == [f"{FIXPACK} #7 (x) on BG2:EE"]
    widget.save()
    kept = {i.game: [c.component for c in i.components]
            for i in api.load_selection(str(tmp_path / api.SELECTION_FILE)).installs}
    assert kept == {"BGEE": [0], "EET": [0, 7]}


def test_a_preset_names_are_kept_for_what_the_list_only_guesses(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, both_mods())
    named = {(FIXPACK, 0): "The preset's word for it"}
    widget.apply_preset([(FIXPACK, 0)], named)
    assert widget.labels()[FIXPACK, 0] == "The preset's word for it"
    with qtbot.waitSignal(widget.loaded, timeout=5000):     # carried over a reload
        widget.reload()
    assert widget._carry_labels[FIXPACK, 0] == "The preset's word for it"
    check(widget, (FIXPACK, 0), False)
    check(widget, (FIXPACK, 0))                             # chosen from the list now
    assert widget.labels()[FIXPACK, 0] == "Core"


def test_a_presets_names_are_read_in_the_players_language(qtbot, tmp_path, monkeypatch):
    """The ready preset was made in Italian: who has English read its names in the
    conflicts, and after the download in the plan and the results too."""
    asked, shown = [], []
    monkeypatch.setattr(api, "changed_components",
                        lambda _rows, labels, *_: asked.append(dict(labels)) or {})
    named = {(FIXPACK, 0): "Correzioni di base"}
    widget = page(qtbot, tmp_path, both_mods())
    widget.check = lambda _game, _chosen, labels, _project: shown.append(dict(labels)) or {"findings": []}
    widget.apply_preset([(FIXPACK, 0)], named)
    with qtbot.waitSignal(widget.checked, timeout=5000):
        widget.check_conflicts()
    assert shown[-1][FIXPACK, 0] == "Core"                      # read, not kept:
    assert widget.labels()[FIXPACK, 0] == "Correzioni di base"  # what the check after goes by
    mods = both_mods()
    mods[-1]["tp2s"][0]["origin"] = "tp2"                       # it came
    widget.load = lambda *_args: mods
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.reload()
    qtbot.waitUntil(lambda: bool(asked) and not widget.settling(), timeout=5000)
    assert asked == [named] and widget.labels()[FIXPACK, 0] == "Core"


def test_a_name_the_mod_does_not_answer_to_is_kept_as_it_was_chosen(qtbot, tmp_path, monkeypatch):
    """Forgotten, the next check would have nothing to compare, and say nothing."""
    odd = api.NameCheck("Correzioni di base", "Something else", reworded=True, unsure=True)
    monkeypatch.setattr(api, "changed_components", lambda *_: {(FIXPACK, 0): odd})
    said = []
    monkeypatch.setattr("iemod_fetch_gui.text.information", lambda *args: said.append(args[2]))
    monkeypatch.setattr(ModsPage, "_say_changed", lambda _self, lines, _new: said.extend(lines))
    widget = page(qtbot, tmp_path, both_mods())
    widget.apply_preset([(FIXPACK, 0)], {(FIXPACK, 0): "Correzioni di base"})
    mods = both_mods()
    mods[-1]["tp2s"][0]["origin"] = "tp2"
    widget.load = lambda *_args: mods
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.reload()
    qtbot.waitUntil(lambda: bool(said) and not widget.settling(), timeout=5000)
    assert "check it" in said[0] and widget.labels()[FIXPACK, 0] == "Correzioni di base"


def test_what_is_known_once_downloaded_is_read_by_the_presets_name(qtbot, tmp_path, monkeypatch):
    """The list has only a stand-in for it."""
    monkeypatch.setattr("iemod_fetch_gui.text.information", lambda *_: None)
    widget = page(qtbot, tmp_path, both_mods())
    key = (FIXPACK, 77)
    widget._take({"chosen": [], "unknown": [key], "labels": {key: "Una voce"}, "notes": [],
                  "unmatched": [], "kind": "selection"})
    assert key in widget.chosen() and widget.shown_names()[key] == "Una voce"


def test_the_order_is_planned_with_the_names_that_are_read(qtbot, tmp_path, monkeypatch):
    """Before the download too: the plan is shown, and had the preset's Italian names."""
    window = MainWindow(str(tmp_path), load=lambda *_: both_mods(), check=lambda *_: {}, plan=lambda *_a, **_k: {})
    qtbot.addWidget(window)
    with qtbot.waitSignal(window.mods.loaded, timeout=5000):
        window.mods.start("EET")
    window.mods.apply_preset([(FIXPACK, 0)], {(FIXPACK, 0): "Correzioni di base"})
    named = []
    monkeypatch.setattr(window.order, "start", lambda _game, _chosen, labels, **_how: named.append(labels))
    window.stack.setCurrentIndex(1)
    window.go_next()
    assert named and named[0][FIXPACK, 0] == "Core"
    window.stack.setCurrentIndex(3)
    window._mods_arrived()                                  # and when it is planned again for the mods' own rules
    assert len(named) == 2 and named[1][FIXPACK, 0] == "Core"
    saved = api.load_selection(str(tmp_path / api.SELECTION_FILE))
    assert [c.label for i in saved.installs for c in i.components][0] == "Correzioni di base"    # kept to be checked


def test_the_window_reloads_the_list_after_a_download(qtbot, tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(ModsPage, "reload", lambda self: called.append(1))
    window = MainWindow(str(tmp_path))
    qtbot.addWidget(window)
    window.download.finished.emit()
    assert called == [1]


def test_a_download_reloads_a_list_that_something_was_chosen_from(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, both_mods())
    check(widget, (FIXPACK, 0))
    checks = widget._generation
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.reload()
    assert widget._generation > checks and widget.chosen() == [(FIXPACK, 0)]


def test_eeex_on_the_native_linux_game_is_said_at_the_choice(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(api, "loader_note", lambda *_: "needs EEex: native Linux game")
    widget = page(qtbot, tmp_path, both_mods())
    check(widget, (FIXPACK, 0))
    assert widget.loader.isVisibleTo(widget) and "native Linux" in widget.loader.text()


def test_one_that_cannot_be_chosen_is_not_put_back(qtbot, tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr("iemod_fetch_gui.text.critical", lambda _p, _t, text: said.append(text))
    widget = page(qtbot, tmp_path)
    item = widget.items[(TP2, 0)]
    item.setDisabled(True)
    assert not widget.put_back([{"tp2": TP2, "component": 0, "game": "BG2EE", "mod": "x"}])
    assert said and item.checkState(0) == Qt.CheckState.Unchecked


def later(widget_or_window):
    """The mods page's lists and the check of the names, held till `go` is set."""
    go, asked = threading.Event(), []

    def found(rows, labels, target, *_):
        asked.append(dict(labels))
        assert go.wait(10)
        return {key: api.NameCheck(labels[key], "Missing icon frames", 2) for key in rows
                if key == (FIXPACK, 0)}

    return go, asked, found


def test_next_waits_while_the_names_are_checked(qtbot, tmp_path, monkeypatch):
    """Pressed meanwhile, the install kept #0 while the dialog said #2."""
    go, asked, found = later(None)
    monkeypatch.setattr(api, "changed_components", found)
    monkeypatch.setattr(qtext, "question", lambda *_: QMessageBox.StandardButton.Yes)
    said = []
    monkeypatch.setattr(qtext, "information", lambda *args: said.append(args[2]))
    mods = downloaded(tmp_path, (0, "Classic Icon Fix"))
    window = MainWindow(str(tmp_path), load=lambda game, project: json.loads(json.dumps(mods)),
                        check=no_check, plan=no_plan)
    qtbot.addWidget(window)
    window.stack.setCurrentIndex(1)
    window.mods.start("EET")
    qtbot.waitUntil(lambda: bool(asked), timeout=5000)
    assert window.mods.labels()[FIXPACK, 0] == "Classic Icon Fix"
    window.go_next()                        # at once, before the answer
    assert window.current == 1 and not window.next.isEnabled()
    assert window.status.text().startswith("Waiting")
    window.mods.save()                      # does not wipe what it was chosen by
    assert '"Classic Icon Fix"' in (tmp_path / api.SELECTION_FILE).read_text()
    go.set()
    qtbot.waitUntil(lambda: bool(said), timeout=5000)
    assert window.mods.chosen() == [(FIXPACK, 2)] and window.next.isEnabled()
    assert window.status.text() == ""


def test_an_answer_about_ticks_since_changed_is_not_acted_on(qtbot, tmp_path, monkeypatch):
    go, asked, found = later(None)
    monkeypatch.setattr(api, "changed_components", found)
    said = []
    monkeypatch.setattr(qtext, "information", lambda *args: said.append(args[2]))
    widget = page(qtbot, tmp_path, downloaded(tmp_path, (0, "Classic Icon Fix")))
    qtbot.waitUntil(lambda: bool(asked), timeout=5000)
    widget.apply_preset([(FIXPACK, 0)])             # chosen anew, by no name
    assert widget.is_complete() and widget.labels()[FIXPACK, 0] == "Core"
    go.set()
    qtbot.wait(300)
    assert widget.chosen() == [(FIXPACK, 0)] and said == []


@pytest.mark.parametrize("named", [True, False])
def test_a_loaded_preset_is_checked_by_its_names_or_said_not_to_be(
        qtbot, tmp_path, monkeypatch, named):
    checked_rows, said = [], []
    monkeypatch.setattr(api, "changed_components",
                        lambda rows, labels, *_: checked_rows.append(dict(labels)) or {})
    monkeypatch.setattr(qtext, "information", lambda *args: said.append(args[2]))
    mods = both_mods()
    mods[-1]["tp2s"][0]["origin"] = "tp2"
    widget = page(qtbot, tmp_path, mods)
    monkeypatch.setattr(qtext, "choose_file", lambda *_: str(tmp_path / "p.json"))
    monkeypatch.setattr(api, "import_selection", lambda *_args, **_kw: {
        "chosen": [[FIXPACK, 0]], "notes": [], "unmatched": [],
        "unknown": [], "labels": {(FIXPACK, 0): "Classic Icon Fix"} if named else {}})
    widget._load_preset()
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)
    assert checked_rows == ([{(FIXPACK, 0): "Classic Icon Fix"}] if named else [])
    assert any("could not be checked" in text for text in said) is not named


def test_an_answer_that_comes_while_the_list_loads_again_is_not_acted_on(
        qtbot, tmp_path, monkeypatch):
    go, asked, found = later(None)
    monkeypatch.setattr(api, "changed_components", found)
    said = []
    monkeypatch.setattr(qtext, "information", lambda *args: said.append(args[2]))
    loading = threading.Event()
    loading.set()
    mods = downloaded(tmp_path, (0, "Classic Icon Fix"))

    def load(game, project):
        assert loading.wait(10)
        return json.loads(json.dumps(mods))

    widget = ModsPage(str(tmp_path), load=load, check=no_check)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    qtbot.waitUntil(lambda: bool(asked), timeout=5000)
    monkeypatch.setattr(qtext, "question", lambda *_: pytest.fail("acted on"))
    loading.clear()
    widget._stale = True
    widget.start("EET")
    go.set()
    qtbot.wait(300)
    assert said == [] and widget.chosen() == [(FIXPACK, 0)]
    assert widget.labels()[FIXPACK, 0] == "Classic Icon Fix"
    # the new list asks again, by the same name, and that answer counts
    monkeypatch.setattr(qtext, "question", lambda *_: QMessageBox.StandardButton.No)
    loading.set()
    qtbot.waitUntil(lambda: bool(said), timeout=5000)
    assert widget.chosen() == [] and asked[-1] == {(FIXPACK, 0): "Classic Icon Fix"}


def wizard(qtbot, tmp_path, load):
    window = MainWindow(str(tmp_path), load=load, check=no_check, plan=no_plan)
    qtbot.addWidget(window)
    window.stack.setCurrentIndex(1)
    with qtbot.waitSignal(window.mods.loaded, timeout=5000):
        window.mods.start("EET")
    return window


def held_load(mods):
    """A loader that waits for `loading` to be set."""
    loading = threading.Event()
    loading.set()

    def load(game, project):
        assert loading.wait(10)
        return json.loads(json.dumps(mods))

    return loading, load


def test_next_waits_while_the_list_is_read_again(qtbot, tmp_path):
    loading, load = held_load(both_mods())
    window = wizard(qtbot, tmp_path, load)
    check(window.mods, (FIXPACK, 0))
    loading.clear()
    window.mods.reload()
    window.go_next()
    assert window.current == 1 and not window.next.isEnabled()
    with qtbot.waitSignal(window.mods.loaded, timeout=5000):
        loading.set()
    assert window.next.isEnabled()


def test_a_download_that_ends_while_the_list_loads_is_not_lost(qtbot, tmp_path):
    loading, load = held_load(both_mods())
    window = wizard(qtbot, tmp_path, load)
    check(window.mods, (FIXPACK, 0))
    loading.clear()
    window.mods.reload()
    before = window.mods._generation
    window.mods.reload()                        # a second download ends
    loading.set()
    qtbot.waitUntil(lambda: window.mods._generation >= before + 3
                    and not window.mods.settling(), timeout=5000)


@pytest.mark.parametrize("downloading", [False, True])
def test_the_answer_saves_and_prepares_the_install_again(
        qtbot, tmp_path, monkeypatch, downloading):
    window = wizard(qtbot, tmp_path, lambda game, project: both_mods())
    check(window.mods, (FIXPACK, 0))
    planned, prepared, running = [], [], [downloading]
    monkeypatch.setattr(window.order, "start", lambda *args: planned.append(args[1]))
    monkeypatch.setattr(window.install, "prepare", lambda *args: prepared.append(args[1]))
    monkeypatch.setattr(window.download, "running", lambda: running[0])
    window.stack.setCurrentIndex(4)
    window.mods.namesSettled.emit()
    if downloading:                             # said when it has ended
        assert planned == [] and prepared == []
        running[0] = False
        window.download.finished.emit()
        qtbot.waitUntil(lambda: bool(prepared), timeout=5000)
    assert planned[-1] == [(FIXPACK, 0)] and prepared[-1] == [(FIXPACK, 0)]
    assert FIXPACK in (tmp_path / api.SELECTION_FILE).read_text()


def test_the_order_is_told_the_mods_came_when_their_names_differ_too(qtbot, tmp_path, monkeypatch):
    """The names' answer planned the order first, and what the mods brought was
    then never said."""
    window = wizard(qtbot, tmp_path, lambda game, project: both_mods())
    check(window.mods, (FIXPACK, 0))
    came = []
    monkeypatch.setattr(window.order, "start",
                        lambda _game, _chosen, _labels, brought=False: came.append(brought))
    monkeypatch.setattr(window.install, "prepare", lambda *_args: None)
    window.stack.setCurrentIndex(3)
    window._arrived = True                      # the download ended, the names being checked
    window.mods.namesSettled.emit()
    window.mods.namesSettled.emit()
    assert came == [True, False]                # said once


def test_a_list_that_fails_after_a_download_opens_no_empty_install(qtbot, tmp_path):
    fail = []

    def load(game, project):
        if fail:
            raise OSError("no list")
        return both_mods()

    window = wizard(qtbot, tmp_path, load)
    check(window.mods, (FIXPACK, 0))
    window.stack.setCurrentIndex(3)
    fail.append(True)
    with qtbot.waitSignal(window.mods.loaded, timeout=5000):
        window.mods.reload()
    window.go_next()
    assert window.current == 3 and not window.next.isEnabled()
    assert window.status.text().startswith("The mod list could not be loaded")


def test_a_check_that_fails_frees_next_and_keeps_the_names(qtbot, tmp_path, monkeypatch):
    def broken(*_args):
        raise OSError("unreadable")

    monkeypatch.setattr(api, "changed_components", broken)
    said = []
    monkeypatch.setattr(qtext, "information", lambda *args: said.append(args[2]))
    widget = page(qtbot, tmp_path, downloaded(tmp_path, (0, "Classic Icon Fix")))
    qtbot.waitUntil(lambda: bool(said), timeout=5000)
    assert widget.is_complete() and widget.labels()[FIXPACK, 0] == "Classic Icon Fix"
    assert "could not be checked" in said[0]


def test_a_tick_by_hand_gives_up_on_a_check_that_does_not_answer(
        qtbot, tmp_path, monkeypatch):
    go, asked, found = later(None)
    monkeypatch.setattr(api, "changed_components", found)
    said = []
    monkeypatch.setattr(qtext, "information", lambda *args: said.append(args[2]))
    monkeypatch.setattr(qtext, "question", lambda *_: pytest.fail("acted on"))
    widget = page(qtbot, tmp_path, downloaded(tmp_path, (0, "Classic Icon Fix")))
    qtbot.waitUntil(lambda: bool(asked), timeout=5000)
    assert not widget.is_complete()
    check(widget, (FIXPACK, 2))
    assert widget.is_complete()
    assert widget.labels()[FIXPACK, 0] == "Classic Icon Fix"
    go.set()
    qtbot.wait(300)
    assert said == [] and (FIXPACK, 0) in widget.chosen()


def test_what_to_check_is_said_first(qtbot, tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(qtext, "information", lambda *args: said.append(args[2]))
    monkeypatch.setattr(api, "changed_components", lambda rows, labels, *_: {
        key: api.NameCheck(labels[key], "Other", reworded=True, unsure=True)
        for key in rows})
    mods = downloaded(tmp_path, (0, "Classic Icon Fix"), *((n, "x") for n in range(100, 116)))
    page(qtbot, tmp_path, mods)
    qtbot.waitUntil(lambda: bool(said), timeout=5000)
    lines = said[0].split("\n\n")
    assert lines[0].startswith('EE Fixpack #0 was "Classic Icon Fix"') and "check it" in lines[0]
    # all of them: the box scrolls, and a name cut off is one nobody was told
    assert len(lines) == 17 and lines[-1] == "EE Fixpack: x (#115) is not in the downloaded mod."


def test_a_disagreement_of_the_lists_is_said_in_the_details_and_on_the_name(qtbot, tmp_path):
    mods = json.loads(json.dumps(MODS))
    mods[0]["tp2s"][0]["components"][0]["other_name"] = "Sells <b>arrows</b>"
    mods[0]["names_disputed"] = [0]
    widget = page(qtbot, tmp_path, mods)
    tip = widget.items[(TP2, 0)].toolTip(0)
    assert "disagree" in tip and "arrows" in tip and "<b>arrows" not in tip
    widget._show(widget.tree.topLevelItem(0))
    text = widget.details.toPlainText()
    assert "the lists disagree on 1 component name: read it again after the download" in text
    assert "#0 Restoration - krion64: Sells <b>arrows</b>" in text


@pytest.mark.parametrize("unticked", [(TP2, 0), (TP2, 10)])
def test_unticking_one_of_the_components_needed_together_asks(qtbot, tmp_path, unticked):
    """The needs as the program works them out, for a rule that wants both."""
    from iemod_fetch.rules import DEPENDS, Context, Install, ModSpec, Rule, RuleSet
    rules = RuleSet(rules=[Rule(DEPENDS, ModSpec("addon", "addon", frozenset({0})),
                                (ModSpec("bg1ub", "bg1ub", frozenset({0, 10}), every=True),))])

    def real(game, chosen, labels, folder):
        installed = {}
        for tp2, number in chosen:
            installed.setdefault(tp2.split("/")[0], set()).add(number)
        return dict(no_check(), needs=api._needs(
            [Install(components=installed)], rules, Context(), chosen))
    widget, asked = guarded(qtbot, tmp_path, real, [(TP2, 0), (TP2, 10), (ADDON, 0)], "all")
    check_(widget, unticked, on=False)
    qtbot.waitUntil(lambda: bool(asked), timeout=2000)
    assert [name.split(" #")[0] for name in asked[0][1]] == ["An addon"]
    assert (ADDON, 0) not in widget.chosen()


def test_a_saved_choice_keeps_its_name_where_the_list_renamed_it(qtbot, tmp_path):
    """Chosen under krion64's name, before BWS-NG's was shown: the name is what
    the check after the download finds a moved component by."""
    widget = page(qtbot, tmp_path)
    check(widget, (TP2, 0))
    widget.save()
    renamed = json.loads(json.dumps(MODS))
    renamed[0]["tp2s"][0]["components"][0].update(name="Another", krion64_name="Restoration")
    again = page(qtbot, tmp_path, renamed)
    assert again.labels()[(TP2, 0)] == "Restoration"
    again.save()
    saved, = api.load_selection(again.save()).installs
    assert [c.label for c in saved.components] == ["Restoration"]


def test_what_krion64_may_need_is_quoted_by_krion64s_names(qtbot, tmp_path):
    mods = json.loads(json.dumps(MODS))
    first, second = mods[0]["tp2s"][0]["components"][:2]
    first.update(name="BWS name", krion64_name="Its own name")
    second["may_need"] = [0]
    widget = page(qtbot, tmp_path, mods)
    tip = widget.items[(TP2, 10)].toolTip(0)
    assert "Its own name" in tip and "BWS name" not in tip


def test_a_very_long_other_name_is_cut(qtbot, tmp_path):
    mods = json.loads(json.dumps(MODS))
    mods[0]["tp2s"][0]["components"][0]["other_name"] = "word " * 500
    mods[0]["names_disputed"] = [0]
    widget = page(qtbot, tmp_path, mods)
    widget._show(widget.tree.topLevelItem(0))
    assert len(widget.items[(TP2, 0)].toolTip(0)) < 500
    assert widget.details.toPlainText().count("word") < 60
