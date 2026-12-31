"""
Phase 2's conflicts panel, driven like a player drives it (M3, GUI-AUDIT
item 16, ADR-0033). The checker is injected: it answers the way
api.selection_conflicts answers, from the selection it is given, so the tests
need no rules and no community data (test_selection_conflicts.py checks the
real one against the command line).
"""
import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import (QApplication, QGroupBox, QInputDialog, QLabel,  # noqa: E402
                             QMessageBox, QPushButton)

from iemod_fetch import api  # noqa: E402
from iemod_fetch_gui import room  # noqa: E402
from iemod_fetch_gui import text as qtext  # noqa: E402
from iemod_fetch_gui.pages.conflicts import ConflictsPanel  # noqa: E402
from iemod_fetch_gui.pages.mods import CHECK_DELAY_MS, ModsPage  # noqa: E402

CHECK_WAIT_MS = CHECK_DELAY_MS + 300

UB = "bg1ub/setup-bg1ub.tp2"
TW = "cdtweaks/setup-cdtweaks.tp2"
NEED = "needed/setup-needed.tp2"


def component(number, name):
    return {"number": number, "name": name, "subgroup": "", "exclusive": "",
            "groups": [], "requires": [], "forced": False}


def tp2(path, numbers, name):
    key = path.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower().replace("setup-", "")
    return {"tp2": path, "origin": "krion64", "key": key.replace("_", ""),
            "components": [component(n, f"{name} {n}") for n in numbers]}


def mod(key, path, numbers, category="Tweaks"):
    return {"key": key, "name": key, "games": ["EET"], "categories": [category],
            "status": [], "advisories": [], "tp2s": [tp2(path, numbers, key)]}


EET, EET_END = "eet/EET.tp2", "eet/EET_end/EET_end.tp2"
MODS = [mod("bg1ub", UB, [0, 10]), mod("cdtweaks", TW, [100, 200]),
        mod("needed", NEED, [0]), mod("bystander", "bystander/b.tp2", [1]),
        {**mod("eet", EET, [0]), "tp2s": [tp2(EET, [0], "EET"), tp2(EET_END, [0], "EET_end")]}]


def option(oid, action, key, components, chosen=(), text=""):
    return {"id": oid, "action": action, "mod": key, "key": key,
            "components": list(components), "whole_mod": False, "cost": len(components),
            "applicable": action != "install", "recommended": False,
            "description": text or f"{action} {key}", "chosen": [list(c) for c in chosen]}


def side(key, numbers, chosen):
    return {"mod": key, "components": list(numbers), "whole_mod": False, "key": key,
            "chosen": [list(c) for c in chosen]}


class Checker:
    """api.selection_conflicts' answers for this little catalogue."""

    def __init__(self):
        self.calls = 0

    def __call__(self, game, chosen, labels, project_dir):
        self.calls += 1
        decided = api.load_decisions(project_dir)
        findings = []
        if (UB, 10) in chosen and (TW, 200) in chosen:
            findings.append({
                "id": "conflict-0000000000000001", "kind": "incompatible",
                "severity": "error", "fixed_by_plan": None, "evidence": "",
                "reason": "<b>both</b> patch the same file", "workaround": "",
                "left": side("bg1ub", [10], [(UB, 10)]),
                "right": side("cdtweaks", [200], [(TW, 200)]),
                "options": [option("option-000000000000000a", "deselect", "cdtweaks",
                                   [200], [(TW, 200)]),
                            option("option-000000000000000b", "deselect", "bg1ub",
                                   [10], [(UB, 10)])]})
        if (TW, 100) in chosen:
            findings.append({
                "id": "conflict-0000000000000002", "kind": "depends",
                "severity": "error", "fixed_by_plan": None, "evidence": "",
                "reason": "needs it", "workaround": "",
                "left": side("cdtweaks", [100], [(TW, 100)]),
                "right": side("needed", [0], []),
                "options": [option("option-000000000000000c", "install", "needed", [0]),
                            option("option-000000000000000d", "install", "absent", [5]),
                            option("option-000000000000000e", "reorder", "cdtweaks", [],
                                   text="install needed before cdtweaks")]})
        for finding in findings:
            fid = finding["id"]
            finding["decision"] = ({"choose": decided["choose"][fid]}
                                   if fid in decided["choose"] else
                                   {"accept": decided["accept"][fid]}
                                   if fid in decided["accept"] else None)
        known = {f["id"] for f in findings}
        stale = sorted((set(decided["choose"]) | set(decided["accept"])) - known)
        return {"findings": findings, "stale": stale, "rules_checked": 2, "planned": True,
                "problem": decided["problem"]}


def page(qtbot, folder, checker=None):
    checker = checker or Checker()
    widget = ModsPage(str(folder), load=lambda game, project: json.loads(json.dumps(MODS)),
                      check=checker)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.checked, timeout=5000):
        widget.start("EET")
    return widget, checker


def choose(qtbot, widget, *keys, on=True):
    with qtbot.waitSignal(widget.checked, timeout=5000):
        for key in keys:
            widget.items[key].setCheckState(
                0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)


def click(qtbot, widget, button_id):
    button = widget.panel.buttons[button_id]
    assert button.isEnabled()
    with qtbot.waitSignal(widget.checked, timeout=5000):
        button.click()


def open_ids(widget):
    return [f["id"] for f in widget.conflicts["findings"] if not f["decision"]]


def test_a_burst_of_choices_is_checked_once_after_it_ends(qtbot, tmp_path):
    widget, checker = page(qtbot, tmp_path)
    before = checker.calls
    choose(qtbot, widget, (UB, 10), (TW, 200))
    assert checker.calls == before + 1
    assert open_ids(widget) == ["conflict-0000000000000001"]
    assert widget.tabs.tabText(1) == "Conflicts (1)"


def test_deselecting_a_side_unchooses_it_and_clears_the_conflict(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (UB, 10), (TW, 200))
    click(qtbot, widget, "option-000000000000000a")
    assert widget.chosen() == [(UB, 10)] and open_ids(widget) == []
    assert widget.tabs.tabText(1) == "Conflicts"


def test_a_missing_prerequisite_is_chosen_when_the_list_knows_it(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (TW, 100))
    assert not widget.panel.buttons["option-000000000000000d"].isEnabled()   # not listed
    click(qtbot, widget, "option-000000000000000c")
    assert (NEED, 0) in widget.chosen()


def test_an_order_the_plan_could_not_settle_is_not_offered_as_a_choice(qtbot, tmp_path):
    # --decisions applies a reorder by sorting the plan, which already failed
    # for this finding: recording it would mark it settled and change nothing.
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (TW, 100))
    button = widget.panel.buttons["option-000000000000000e"]
    assert not button.isEnabled() and "could not" in button.toolTip()


class Overlap(Checker):
    """Finding 1 as a warning - two components touching one thing - with
    the "keep both" options a run gives such a finding (item 28)."""

    def __call__(self, *args):
        result = super().__call__(*args)
        for finding in result["findings"]:
            if finding["id"] == "conflict-0000000000000001":
                finding["severity"] = "warning"
                finding["options"].append(
                    option("option-00000000000000f1", "keep-both", "cdtweaks", [200],
                           text="keep both, cdtweaks installed last (its changes win)"))
        return result


def test_keeping_both_records_which_is_installed_last(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path, Overlap())
    choose(qtbot, widget, (UB, 10), (TW, 200))
    button = widget.panel.buttons["option-00000000000000f1"]
    assert "installed after the other" in button.toolTip()
    click(qtbot, widget, "option-00000000000000f1")
    assert api.load_decisions(str(tmp_path))["choose"] == {
        "conflict-0000000000000001": "option-00000000000000f1"}
    assert open_ids(widget) == []
    assert all(widget.items[key].checkState(0) == Qt.CheckState.Checked
               for key in ((UB, 10), (TW, 200)))          # both kept


def test_an_acceptance_is_shown_as_decided_and_can_be_undone(qtbot, tmp_path, monkeypatch):
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (TW, 100))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("known", True))
    click(qtbot, widget, "accept:conflict-0000000000000002")
    assert open_ids(widget) == []
    assert "1 decided" in widget.panel.summary.text()
    undo = next(b for b in widget.panel.findChildren(type(widget.panel.again))
                if b.text() == "Undo")
    with qtbot.waitSignal(widget.checked, timeout=5000):
        undo.click()
    assert api.load_decisions(str(tmp_path))["accept"] == {}
    assert open_ids(widget) == ["conflict-0000000000000002"]


def test_accepting_asks_why_and_keeps_the_reason(qtbot, tmp_path, monkeypatch):
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (TW, 100))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("tested it", True))
    click(qtbot, widget, "accept:conflict-0000000000000002")
    assert api.load_decisions(str(tmp_path))["accept"] == {
        "conflict-0000000000000002": "tested it"}


def test_an_unreadable_decisions_file_is_never_overwritten(qtbot, tmp_path, monkeypatch):
    (tmp_path / api.DECISIONS_FILE).write_text("{ hand-edited")
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (TW, 100))
    assert "could not be read" in " ".join(
        label.text() for label in widget.panel.findChildren(QLabel))
    shown = []
    monkeypatch.setattr(qtext, "critical", lambda *a: shown.append(a[1]))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("known", True))
    widget.panel.buttons["accept:conflict-0000000000000002"].click()
    assert shown == ["decisions.json cannot be read"]
    assert (tmp_path / api.DECISIONS_FILE).read_text() == "{ hand-edited"


def test_conflicts_only_shows_the_mods_still_to_decide(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (UB, 10), (TW, 200))
    widget.filter.setCurrentText("Conflicts only")
    shown = [widget.tree.topLevelItem(i).text(0) for i in range(widget.tree.topLevelItemCount())
             if not widget.tree.topLevelItem(i).isHidden()]
    assert shown == ["bg1ub", "cdtweaks"]


def test_rule_text_is_shown_as_text_never_as_markup(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (UB, 10), (TW, 200))
    labels = [label for label in widget.panel.findChildren(QLabel)
              if "patch the same file" in label.text()]
    assert labels and labels[0].textFormat() == Qt.TextFormat.PlainText
    assert labels[0].text() == "<b>both</b> patch the same file"


def test_a_failing_check_is_said_on_the_panel(qtbot, tmp_path):
    def broken(*_args):
        raise RuntimeError("rules unreadable")
    widget, _checker = page(qtbot, tmp_path, checker=broken)
    assert "rules unreadable" in widget.panel.summary.text()


def test_an_option_naming_eet_acts_on_eet_tp2_not_on_eet_end(qtbot, tmp_path):
    # Two tp2s in one folder, both with #0: the plan keys them `eet` and `eetend`.
    widget, _checker = page(qtbot, tmp_path)
    assert widget._can_choose("eet", [0]) and not widget._can_choose("eet", [0, 5])
    widget._choose_in("eet", [0])
    assert (EET, 0) in widget.chosen() and (EET_END, 0) not in widget.chosen()
    assert widget._can_choose("eetend", [0])


def whole(mod, key):
    """The finding of 4.5.0's trial: a mod asked for, no component named."""
    return {"id": "conflict-0000000000000009", "kind": "depends", "severity": "error",
            "left": side("eet", [], [(EET, 0)]), "right": None, "reason": "in 2 parts",
            "options": [dict(option("o-in", "install", key, [], text=f"install {mod}"), mod=mod),
                        option("o-out", "deselect", "eet", [], [(EET, 0)], "drop eet")]}


def asks_for(mod, key, **more):
    return lambda *_a: {"findings": [whole(mod, key)], "rules_checked": True,
                        "planned": True, "stale": [], "problem": None, **more}


def test_eet_end_asked_for_whole_is_chosen_by_the_button(qtbot, tmp_path, monkeypatch):
    """A choice saved by 4.4.0 has EET and no EET_end: "install EET_end" was
    greyed out, and nothing else said what to do."""
    end = [dict(m, tp2s=[dict(t, components=[dict(c, finished_by="eetend") if t["tp2"] == EET
                                             else c for c in t["components"]])
                         for t in m["tp2s"]]) for m in MODS]
    end[-1]["tp2s"][1]["components"].append(component(1, "with the saves"))
    monkeypatch.setitem(globals(), "MODS", end)
    widget, _checker = page(qtbot, tmp_path, checker=asks_for("EET_end", "eetend"))
    button = widget.panel.buttons["o-in"]
    assert button.isEnabled() and button.text() == "Choose EET_end: EET_end 0"
    button.click()
    assert (EET_END, 0) in widget.chosen() and (EET_END, 1) not in widget.chosen()


def test_a_mod_of_several_components_asked_for_whole_is_shown(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path, checker=asks_for("cdtweaks", "cdtweaks"))
    widget.search.setText("bystander")
    button = widget.panel.buttons["o-in"]
    assert button.isEnabled() and button.text() == "Show cdtweaks in the list"
    button.click()
    row = widget.tree.currentItem()
    assert row.text(0) == "cdtweaks" and not row.isHidden() and row.isExpanded()
    assert widget.chosen() == [] and widget.search.text() == ""


def test_a_mod_not_in_the_list_cannot_be_asked_for(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path, checker=asks_for("elsewhere", "elsewhere"))
    assert not widget.panel.buttons["o-in"].isEnabled()


def test_a_long_option_wraps_beside_its_button(qtbot, tmp_path):
    """4.5.0: one button per component's name, 1389 pixels wide, pushed every
    Deselect out of the panel."""
    from PySide6.QtWidgets import QApplication
    from iemod_fetch_gui.pages.conflicts import ConflictsPanel
    said = "deselect cdtweaks: " + "#1340 Make the planar sphere available to all, " * 5
    finding = whole("cdtweaks", "cdtweaks")
    finding["options"] = [option("o-long", "deselect", "cdtweaks", [100], [(TW, 100)], said)]
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    panel.resize(500, 400)
    panel.show()
    panel.show_result({"findings": [finding], "rules_checked": True, "planned": True})
    QApplication.processEvents()
    button = panel.buttons["o-long"]
    assert button.text() == "Deselect" and button.accessibleName() == said
    assert panel.body.width() <= panel.width()
    assert any(label.text() == "D" + said[1:] for label in panel.findChildren(QLabel))
    asked = []
    panel.deselect.connect(asked.append)
    button.click()
    assert asked == [[[TW, 100]]]


def test_all_the_refused_are_deselected_at_once(qtbot, tmp_path):
    items = [{"mod": "cdtweaks", "key": "cdtweaks", "component": n, "name": f"c{n}",
              "reason": "needs game BG", "chosen": [[TW, n]]} for n in (100, 200)]
    widget, _checker = page(qtbot, tmp_path, checker=lambda *_a: {
        "findings": [], "rules_checked": True, "planned": True, "stale": [], "problem": None,
        "refusals": {"refused": items}})
    items.append(dict(items[0], component=300, name="c300", chosen=[]))     # nothing to untick
    choose(qtbot, widget, (UB, 10), (TW, 100), (TW, 200))
    button = widget.panel.buttons["every:refused"]
    assert button.text() == "Deselect all 2"
    button.click()
    assert widget.chosen() == [(UB, 10)]


def test_a_check_of_the_previous_game_never_lands_on_the_next(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (UB, 10), (TW, 200))
    old = widget.conflicts
    widget.start("BG2EE")                     # the list for another game is loading
    assert widget.conflicts == {} and widget.panel.buttons == {}
    widget._check_done((widget._generation - 1, old, "", ""))
    assert widget.conflicts == {} and widget.panel.buttons == {}
    qtbot.waitUntil(lambda: widget._thread is None and widget._checking is None,
                    timeout=5000)


def test_a_failed_check_leaves_no_button_to_press(qtbot, tmp_path):
    calls = {"n": 0}
    good = Checker()

    def flaky(*args):
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("rules unreadable")
        return good(*args)
    widget, _checker = page(qtbot, tmp_path, checker=flaky)
    choose(qtbot, widget, (UB, 10), (TW, 200))
    assert widget.panel.buttons == {} and "rules unreadable" in widget.panel.summary.text()


def test_the_result_is_shown_on_the_window_thread(qtbot, tmp_path):
    # A widget made on the worker's thread is the classic Qt crash; slots that
    # are not the page's own methods would run there.
    from PySide6.QtWidgets import QGroupBox
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (UB, 10), (TW, 200))
    rows = widget.panel.findChildren(QGroupBox)
    assert rows and all(row.thread() is widget.thread() for row in rows)


def test_no_check_runs_while_the_next_games_list_loads(qtbot, tmp_path):
    # The old list is still shown while the new one loads: checking it as the
    # new game would put the old list's buttons under the new game's name.
    import threading
    gate = threading.Event()
    checker = Checker()

    def load(game, project):
        if game == "BG2EE":
            gate.wait(5)
        return json.loads(json.dumps(MODS))
    widget = ModsPage(str(tmp_path), load=load, check=checker)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.checked, timeout=5000):
        widget.start("EET")
    choose(qtbot, widget, (UB, 10), (TW, 200))
    calls = checker.calls
    widget.start("BG2EE")
    widget.panel.again.click()
    widget.items[(UB, 0)].setCheckState(0, Qt.CheckState.Checked)
    qtbot.wait(CHECK_WAIT_MS)
    assert checker.calls == calls and widget.panel.buttons == {}
    assert widget.tabs.tabText(1) == "Conflicts"
    with qtbot.waitSignal(widget.checked, timeout=5000):
        gate.set()
    assert checker.calls == calls + 1       # the new list, once it is shown


def test_a_failed_check_resets_the_count_and_the_filter(qtbot, tmp_path):
    calls = {"n": 0}
    good = Checker()

    def flaky(*args):
        calls["n"] += 1
        if calls["n"] > 2:
            raise RuntimeError("rules unreadable")
        return good(*args)
    widget, _checker = page(qtbot, tmp_path, checker=flaky)
    choose(qtbot, widget, (UB, 10), (TW, 200))
    widget.filter.setCurrentText("Conflicts only")
    assert widget.tabs.tabText(1) == "Conflicts (1)"
    choose(qtbot, widget, (TW, 100))
    assert widget.tabs.tabText(1) == "Conflicts"
    assert all(widget.tree.topLevelItem(i).isHidden()
               for i in range(widget.tree.topLevelItemCount()))


def test_decisions_no_conflict_has_any_more_can_be_forgotten(qtbot, tmp_path, monkeypatch):
    # e.g. ids saved by an earlier build, or a conflict whose mod is gone
    api.save_decisions(str(tmp_path), {"conflict-00000000000000ff": "option-0000000000000001"},
                       {"conflict-0000000000000002": "known", "conflict-00000000000000fe": "old"})
    widget, _checker = page(qtbot, tmp_path)
    choose(qtbot, widget, (TW, 100))
    assert widget.conflicts["stale"] == ["conflict-00000000000000fe",
                                         "conflict-00000000000000ff"]
    asked = []
    monkeypatch.setattr(qtext, "question",
                        lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.No)
    widget.panel.buttons["forget:"].click()
    assert asked and "conflict-00000000000000ff" in asked[0]
    assert len(api.load_decisions(str(tmp_path))["accept"]) == 2     # No keeps them
    monkeypatch.setattr(qtext, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    click(qtbot, widget, "forget:")
    decided = api.load_decisions(str(tmp_path))
    assert decided["choose"] == {}
    assert decided["accept"] == {"conflict-0000000000000002": "known"}    # live one kept
    assert widget.conflicts["stale"] == [] and "forget:" not in widget.panel.buttons


def test_no_forget_button_while_decisions_json_cannot_be_read(qtbot, tmp_path):
    (tmp_path / api.DECISIONS_FILE).write_text("{ hand-edited")
    widget, _checker = page(qtbot, tmp_path)
    assert "forget:" not in widget.panel.buttons


def yes(monkeypatch):
    monkeypatch.setattr(qtext, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)


def test_a_decision_live_again_is_not_forgotten_by_the_old_button(qtbot, tmp_path,
                                                                  monkeypatch):
    api.save_decisions(str(tmp_path), accept={"conflict-0000000000000002": "known"})
    widget, _checker = page(qtbot, tmp_path)
    assert widget.conflicts["stale"] == ["conflict-0000000000000002"]   # cdtweaks unticked
    forget = widget.panel.buttons["forget:"]
    yes(monkeypatch)
    with qtbot.waitSignal(widget.checked, timeout=5000):
        widget.items[(TW, 100)].setCheckState(0, Qt.CheckState.Checked)  # live again
        forget.click()                  # the old result's button, before the check
    assert widget.conflicts["stale"] == []
    assert api.load_decisions(str(tmp_path))["accept"] == {"conflict-0000000000000002": "known"}


def test_a_check_ending_while_the_question_is_open_is_obeyed(qtbot, tmp_path, monkeypatch):
    api.save_decisions(str(tmp_path), accept={"conflict-0000000000000002": "known"})
    widget, _checker = page(qtbot, tmp_path)

    def question(*_args, **_kwargs):
        with qtbot.waitSignal(widget.checked, timeout=5000):
            widget.items[(TW, 100)].setCheckState(0, Qt.CheckState.Checked)
        return QMessageBox.StandardButton.Yes
    monkeypatch.setattr(qtext, "question", question)
    widget.panel.buttons["forget:"].click()
    assert api.load_decisions(str(tmp_path))["accept"] == {"conflict-0000000000000002": "known"}


def test_with_no_rules_nothing_is_offered_to_forget(qtbot, tmp_path):
    api.save_decisions(str(tmp_path), accept={"conflict-0000000000000002": "known"})

    def no_rules(game, chosen, labels, project_dir):
        decided = api.load_decisions(project_dir)     # as an older api might answer
        return {"findings": [], "stale": sorted(decided["accept"]), "rules_checked": 0,
                "planned": False, "problem": None}
    widget, _checker = page(qtbot, tmp_path, checker=no_rules)
    assert "forget:" not in widget.panel.buttons


# --------------------------------------------------- one of several (ADR-0082)
class Either(Checker):
    """cdtweaks #100 needs bg1ub #0 or needed #0; nothing is said once one is in."""

    severity = "error"

    def __call__(self, game, chosen, labels, project_dir):
        result = super().__call__(game, [c for c in chosen if c != (TW, 100)], labels, project_dir)
        if (TW, 100) in chosen and (UB, 0) not in chosen and (NEED, 0) not in chosen:
            result["findings"].append({
                "id": "conflict-0000000000000009", "kind": "depends", "severity": self.severity,
                "origin": "WeiDU.log / mod tp2", "rule_origin": "mod tp2", "fixed_by_plan": None, "evidence": "", "decision": None,
                "reason": "either", "workaround": "",
                "left": side("cdtweaks", [100], [(TW, 100)]), "right": side("bg1ub", [0], []),
                "alternatives": [side("bg1ub", [0], []), side("needed", [0], []),
                                 side("absent", [7], [])],
                "options": [option("o1", "install", "bg1ub", [0]),
                            option("o2", "install", "needed", [0]),
                            option("o3", "install", "absent", [7]),
                            option("o4", "deselect", "cdtweaks", [100], [(TW, 100)])]})
        return result


def said(widget):
    return "\n".join(label.text() for label in widget.panel.body.findChildren(QLabel))


def test_one_of_several_is_told_by_name_and_one_is_chosen_by_the_player(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path, Either())
    next(m for m in widget.mods if m["key"] == "needed")["name"] = "The Needed Mod"
    choose(qtbot, widget, (TW, 100))
    text = said(widget)
    assert "cdtweaks: cdtweaks 100 (#100)" in text
    assert "bg1ub: bg1ub 0 (#0)  or  The Needed Mod: needed 0 (#0)  or  absent #7" in text
    assert widget.panel.buttons["o1"].text() == "Choose bg1ub: bg1ub 0"
    assert not widget.panel.buttons["o3"].isEnabled()              # not in the list
    assert set(widget.chosen()) == {(TW, 100)}                     # nothing by itself
    click(qtbot, widget, "o2")
    assert set(widget.chosen()) == {(TW, 100), (NEED, 0)}
    assert open_ids(widget) == []
    qtbot.waitUntil(lambda: "either" not in said(widget), timeout=5000)


def test_resolve_for_this_component_leaves_the_choice_among_several(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path, Either())
    choose(qtbot, widget, (TW, 100))
    add, remove, left = widget.resolution((TW, 100))
    assert add == [] and remove == []
    assert left == [("cdtweaks needs one of: bg1ub: bg1ub 0 (#0), needed: needed 0 (#0), "
                    "absent #7 - choose it in Conflicts")]


def test_what_cannot_be_verified_is_shown_and_not_counted(qtbot, tmp_path):
    checker = Either()
    checker.severity = "note"
    widget, _checker = page(qtbot, tmp_path, checker)
    choose(qtbot, widget, (TW, 100))
    assert "either" in said(widget) and "Note: depends" in [
        box.title() for box in widget.panel.body.findChildren(QGroupBox)]
    assert widget.tabs.tabText(1) == "Conflicts"
    assert widget.panel.summary.text() == "0 conflict(s) to decide; 1 note(s)."


# ------------------------------------------- what WeiDU will leave out (ADR-0092)
class Refusing(Checker):
    def __call__(self, game, chosen, labels, project_dir):
        result = super().__call__(game, chosen, labels, project_dir)
        result["refusals"] = {"refused": [
            {"mod": "cdtweaks", "key": "cdtweaks", "component": n, "name": f"cdtweaks {n}",
             "log": "WeiDU.log", "chosen": [[TW, n]], "reason": "needs game BGEE"}
            for tp2_, n in chosen if tp2_ == TW], "not_checked": [], "not_known": [], "checked": 2}
        return result


def test_what_weidu_will_leave_out_is_above_the_conflicts_and_can_be_unticked(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path, Refusing())
    choose(qtbot, widget, (TW, 200))
    assert widget.panel.summary.text().startswith("WeiDU will leave out 1 of the chosen")
    assert widget.tabs.tabText(1) == "Conflicts (1)"
    box = widget.panel.rows.itemAt(0).widget()
    assert box.title() == "Error: WeiDU will leave out 1 component(s)"
    assert "cdtweaks: cdtweaks 200 (#200) - needs game BGEE" in said(widget)
    click(qtbot, widget, "refused:cdtweaks#200")
    assert set(widget.chosen()) == set() and "leave out" not in widget.panel.summary.text()


class Warning_(Checker):
    """One stops the install, one its author does not offer here, one that is
    not in the list (nothing to untick)."""
    def __call__(self, game, chosen, labels, project_dir):
        result = super().__call__(game, chosen, labels, project_dir)

        def item(n, reason, pairs):
            return {"mod": "cdtweaks", "key": "cdtweaks", "component": n, "name": "", "log": "WeiDU.log",
                    "chosen": pairs, "reason": reason}
        result["refusals"] = {
            "stops": [item(100, "EET does not import this mod", [[TW, 100]])], "refused": [],
            "advised": [item(200, "its author does not offer it", [[TW, 200]]),
                        item(9, "its author does not offer it", [])], "problem": "RuntimeError: x"}
        return result


def test_what_stops_the_install_and_what_is_not_offered_are_listed_and_counted(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path, Warning_())
    choose(qtbot, widget, (TW, 100), (TW, 200))
    waiting = len([f for f in widget.conflicts["findings"] if not f["decision"]])
    text = widget.panel.summary.text()
    assert text.startswith("The install will stop because of 1 component(s); 2 component(s) their")
    assert "could not be checked (RuntimeError: x)" in text
    assert widget.tabs.tabText(1) == f"Conflicts ({waiting + 3})"
    titles = [box.title() for box in widget.panel.body.findChildren(QGroupBox)]
    assert "Error: the install will stop because of 1 component(s)" in titles
    assert "Warning: 2 component(s) not meant for this install" in titles
    assert not widget.panel.buttons["refused:cdtweaks#9"].isEnabled()
    assert widget.panel.buttons["refused:cdtweaks#200"].isEnabled()


def test_the_conflicts_filter_shows_the_mods_the_tab_counts(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path, Refusing())
    choose(qtbot, widget, (TW, 200))
    assert widget.tabs.tabText(1) == "Conflicts (1)" and widget._in_conflict() == {"cdtweaks"}


# ------------------------------------------- what cannot run on patch 2.7 (ADR-0093)
class Unfit(Checker):
    def __call__(self, game, chosen, labels, project_dir):
        result = super().__call__(game, chosen, labels, project_dir)

        def item(n, kept):
            return {"mod": "cdtweaks", "key": "cdtweaks", "component": n, "name": "", "log": "WeiDU.log",
                    "chosen": [[TW, n]], "reason": "will not work on patch 2.7. v2 or later works",
                    "kept": kept, "source": "its page"}
        result["refusals"] = {
            "patch": "2.7", "unfit": [item(n, n == 200) for tp2_, n in chosen if tp2_ == TW],
            "taken_out": [{"tp2": TW, "component": 100, "game": "EET", "mod": "cdtweaks", "patch": "2.7",
                           "version": "v1", "why": "no loader", "source": "its page",
                           "works_from": "v2", "fits_now": False}] if (TW, 100) not in chosen else []}
        return result


def test_what_cannot_run_is_said_with_the_update_first(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path, Unfit())
    choose(qtbot, widget, (TW, 100), (TW, 200))
    titles = [box.title() for box in widget.panel.body.findChildren(QGroupBox)]
    assert "Warning: 1 component(s) will not work on patch 2.7" in titles
    assert "Warning: 1 component(s) will not work on patch 2.7, and you keep them" in titles
    text = said(widget)
    assert "Take a newer version first" in text and "v2 or later works" in text
    assert "whether the other mods run on it is mostly not declared" in text
    assert set(widget.chosen()) == {(TW, 100), (TW, 200)}          # nothing by itself, here


def test_what_was_taken_out_is_put_back_from_the_tab(qtbot, tmp_path, monkeypatch):
    back = []
    monkeypatch.setattr(api, "put_back", lambda folder, items: back.append((folder, items)))
    widget, _checker = page(qtbot, tmp_path, Unfit())
    choose(qtbot, widget, (TW, 200))
    assert "Taken out by the program: 1 component(s)" in [
        box.title() for box in widget.panel.body.findChildren(QGroupBox)]
    click(qtbot, widget, "back:cdtweaks/setup-cdtweaks.tp2#100" if "back:cdtweaks/setup-cdtweaks.tp2#100"
          in widget.panel.buttons else next(k for k in widget.panel.buttons if k.startswith("back:")))
    assert (TW, 100) in widget.chosen() and back[0][0] == str(tmp_path)


def test_no_newer_version_is_proposed_where_none_works(qtbot, tmp_path):
    """The native Linux game: EEex cannot start there."""
    class Native(Unfit):
        def __call__(self, *args):
            result = super().__call__(*args)
            for item in result["refusals"]["unfit"]:
                item["note"] = "the native Linux game cannot start it."
            return result
    widget, _checker = page(qtbot, tmp_path, Native())
    choose(qtbot, widget, (TW, 100))
    assert "taken out there by the program" in said(widget)
    assert "Take a newer version first" not in said(widget)


def in_sight(qtbot, panel, names):
    """Each of these buttons, whole and within what is seen of the panel, once
    laid out: a row just shown is still as narrow as the panel."""
    qtbot.wait(100)
    edge = panel.scroll.viewport().width()
    for name in names:
        button = panel.buttons[name]
        left = button.mapTo(panel.scroll.viewport(), button.rect().topLeft()).x()
        assert button.isVisible() and left >= 0 and left + button.width() <= edge, (name, left, button.width(), edge)
        assert button.sizeHint().width() <= button.width() + 1, (name, button.text())


@pytest.mark.parametrize("width, points", [(210, 0), (320, 0), (700, 0), (210, 18), (320, 18), (700, 18)])
def test_every_button_of_a_conflict_is_in_sight_however_narrow(qtbot, width, points):
    """The trial of 4.6.0, on 1280x720: "Accept...", which the ready preset says
    to press, was past the panel's right edge; "Deselect" was not."""
    from iemod_fetch_gui.pages.conflicts import ConflictsPanel
    finding = whole("infinity_ui", "infinity_ui")
    finding["options"] = [
        option("o-long", "deselect", "cdtweaks", [100], [(TW, 100)], "deselect cdtweaks: " + "#1340 a name, " * 9),
        option("o-drop", "deselect", "infinity_ui", [], [(TW, 100)], "drop infinity_ui (whole mod)")]
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    if points:                                          # a player who needs large text
        font = panel.font()
        font.setPointSize(points)
        panel.setFont(font)
    panel.resize(width, 600)
    panel.show()
    panel.show_result({"findings": [finding], "rules_checked": True, "planned": True})
    in_sight(qtbot, panel, ["o-long", "o-drop", "accept:" + finding["id"]])
    panel.show_result({"findings": [finding], "rules_checked": True, "planned": True, "stale": ["conflict-old"]})
    in_sight(qtbot, panel, ["forget:", "o-long", "o-drop"])
    first = panel.buttons["o-drop"]
    assert first.x() == 0                               # from the left, where the text begins
    whole_name = "drop infinity_ui (whole mod)"
    assert first.text() == whole_name or (first.accessibleName() == whole_name and whole_name in first.toolTip())
    panel.resize(1000, 600)
    qtbot.wait(100)
    assert first.text() == whole_name                   # there is room again
    panel.resize(width, 600)
    findings = many(2)                                  # one box for all of a pair's rules
    panel.show_result({"findings": findings, "rules_checked": True, "planned": True})
    in_sight(qtbot, panel, [name + findings[0]["id"] for name in ("side:bg1ub:", "side:cdtweaks:", "accept:")])
    findings = many(120)                                # a longer title, and one more button
    panel.show_result({"findings": findings, "rules_checked": True, "planned": True})
    in_sight(qtbot, panel, [name + findings[0]["id"]
                            for name in ("side:bg1ub:", "side:cdtweaks:", "accept:", "all:")])
    assert panel.body.width() <= panel.scroll.viewport().width()        # nothing to scroll sideways
    box = panel.body.findChildren(QGroupBox)[0]
    title = "Error: incompatible - 120 rules"
    assert box.accessibleName() == title
    if width == 700:
        assert box.title() == title and not box.toolTip()
    elif points:
        assert box.title().endswith("\u2026") and title in box.toolTip()


def test_a_button_cut_short_says_all_of_itself_before_its_own_tooltip(qtbot):
    """"Deselect <mod> (n)" has a tooltip already: the name cut was nowhere."""
    from PySide6.QtWidgets import QPushButton
    button = QPushButton("Deselect a mod of a very long name & more (12)")
    button.setToolTip("Every component of it.")
    row = room.Buttons([button], last=0, shrink=True)
    qtbot.addWidget(row)
    row.resize(120, 40)
    row.show()
    assert button.text() != "Deselect a mod of a very long name & more (12)"
    assert button.toolTip() == qtext.plain_tip(
        "Deselect a mod of a very long name & more (12)\n\nEvery component of it.")
    row.resize(110, 40)                                 # said once, however often it is cut
    assert button.toolTip().count("very long") == 1
    row.resize(900, 40)
    assert button.toolTip() == qtext.plain_tip("Every component of it.")


def undoing(qtbot):
    """Thirty conflicts, those from the 20th answered."""
    panel, bar, show = rows_of_conflicts(qtbot)
    show(answered=range(20, 30))
    return panel, bar, show


def test_after_undo_the_focus_is_on_the_rule_opened_again(qtbot):
    """"Undo" pressed with the keyboard: the focus was lost. Not on the next
    "Undo": a second press would have undone another answer."""
    panel, _bar, show = undoing(qtbot)
    undo = panel.buttons[f"undo:conflict-{24:016x}"]
    undo.setFocus()
    panel.scroll.ensureWidgetVisible(undo)
    qtbot.wait(50)
    show(answered=[n for n in range(20, 30) if n != 24])
    there = panel.buttons[f"accept:conflict-{24:016x}"]
    assert there.hasFocus() and not there.visibleRegion().isEmpty()
    panel.buttons[f"undo:conflict-{25:016x}"].setFocus()
    show(answered=[26], gone=[25])                              # it is no conflict now
    assert panel.again.hasFocus()


def test_a_second_press_never_acts_on_another_rule(qtbot):
    """After an answer the focus is on what asks first, or on "Check again"."""
    panel, _bar, show = undoing(qtbot)
    panel.buttons["o-7"].setFocus()                             # "Deselect", which asks nothing
    show(answered=range(20, 30), gone=[7])
    assert panel.buttons[f"accept:conflict-{8:016x}"].hasFocus()
    panel.buttons["o-12"].setFocus()
    show(answered=range(20, 30), gone=[7])                      # checked again, nothing answered
    assert panel.buttons["o-12"].hasFocus()
    panel.buttons[f"accept:conflict-{19:016x}"].setFocus()
    show(answered=range(19, 30))
    assert panel.buttons[f"accept:conflict-{18:016x}"].hasFocus()
    show(answered=range(30))
    assert panel.again.hasFocus()


@pytest.mark.parametrize("others", [2, 0])      # with another pair below, Qt scrolled there by itself
def test_list_them_all_leaves_the_focus_on_the_first_it_lists(qtbot, others):
    """Hidden with the focus, the button gave it to "Deselect" of another pair,
    out of sight: a second Space took a component out."""
    from PySide6.QtTest import QTest
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    panel.resize(500, 260)
    panel.show()
    panel.activateWindow()
    findings = many(20)
    other = [{**one, "id": "other-" + one["id"], "left": side("zz", [n], [(UB, n)])}
             for n, one in enumerate(many(others))]
    panel.show_result({"findings": findings + other, "rules_checked": True, "planned": True})
    qtbot.wait(50)
    removed = []
    panel.deselect.connect(removed.append)
    more = panel.buttons["all:" + findings[0]["id"]]
    more.setFocus()
    bar = panel.scroll.verticalScrollBar()          # the button on the last line in sight
    bar.setValue(more.mapTo(panel.body, more.rect().bottomLeft()).y() + 1 - panel.scroll.viewport().height())
    qtbot.wait(20)
    QTest.keyClick(more, Qt.Key.Key_Space)
    qtbot.wait(50)
    there = panel.buttons["accept:" + findings[3]["id"]]
    assert there.hasFocus() and more.isHidden()
    assert there.visibleRegion().boundingRect() == there.rect()         # brought into sight
    assert removed == []
    panel.clear()
    panel.show_result({"findings": findings, "rules_checked": True, "planned": True})
    panel.again.setFocus()
    panel.buttons["all:" + findings[0]["id"]].click()           # with the mouse: the focus stays
    assert panel.again.hasFocus()


def test_a_list_asked_for_whole_stays_whole_after_an_answer(qtbot):
    """"List them all", one answered, and it was three again."""
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    findings = many(20)

    def show(some):
        panel.show_result({"findings": some, "rules_checked": True, "planned": True})
        return len(panel.rows.itemAt(0).widget().findChildren(QGroupBox))
    assert show(findings) == 3
    panel.buttons["all:" + findings[0]["id"]].click()
    qtbot.wait(20)
    assert show(findings[1:]) == 19             # the first answered: the same pair
    qtbot.wait(20)
    panel.failed("no network")
    assert show(findings[1:]) == 19             # a check that failed is not another list
    qtbot.wait(20)
    panel.clear()
    assert show(findings) == 3                  # another list of mods


def test_a_list_asked_for_whole_outlives_a_check_that_fails_on_the_page(qtbot, tmp_path):
    """The page emptied the panel before it said so: 20 rules were 3 again, and
    the focus was nowhere."""
    problems = []

    def check(*_args):
        if problems:
            raise OSError(problems.pop())
        return {"findings": many(20), "rules_checked": True, "planned": True, "stale": [], "problem": None}
    widget, _checker = page(qtbot, tmp_path, check)
    widget.show()
    widget.activateWindow()
    widget.tabs.setCurrentIndex(1)
    choose(qtbot, widget, (TW, 100))
    panel = widget.panel

    def again():
        widget._answered = ""
        with qtbot.waitSignal(widget.checked, timeout=5000):
            widget.check_conflicts()
        qtbot.wait(20)
    panel.buttons[f"all:conflict-{0:016x}"].click()
    panel.buttons[f"accept:conflict-{9:016x}"].setFocus()
    problems.append("no network")
    again()
    assert "no network" in panel.summary.text() and not panel.buttons
    assert panel.again.hasFocus()
    again()
    assert len(panel.rows.itemAt(0).widget().findChildren(QGroupBox)) == 20
    widget._set_conflicts({})                   # another game's list
    again()
    assert len(panel.rows.itemAt(0).widget().findChildren(QGroupBox)) == 3


def test_one_pair_listed_whole_does_not_open_another_box_of_the_same_mods(qtbot):
    """The same two mods in the other game's install, or by a rule on the whole mod."""
    for change in ({"log": "BG2.log"}, {"choose_one": True, "remedy": "choose one"}):
        panel = ConflictsPanel()
        qtbot.addWidget(panel)
        result = {"rules_checked": True, "planned": True, "findings": many(8) + [
            {**one, "id": "b" + one["id"], **change} for one in many(8)]}
        panel.show_result(result)
        panel.buttons[f"all:conflict-{0:016x}"].click()
        panel.show_result(result)
        assert sorted(len(panel.rows.itemAt(n).widget().findChildren(QGroupBox)) for n in (0, 1)) == [3, 8]


def test_a_list_too_long_to_be_made_again_at_each_answer_folds(qtbot, monkeypatch):
    """3000 rules held the window for 5 seconds after each answer."""
    monkeypatch.setattr("iemod_fetch_gui.pages.conflicts.KEPT_WHOLE", 10)
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    for count, rows in ((12, 3), (10, 10)):
        panel.show_result({"findings": many(12), "rules_checked": True, "planned": True})
        panel.buttons[f"all:conflict-{0:016x}"].click()
        panel.show_result({"findings": many(count), "rules_checked": True, "planned": True})
        assert len(panel.rows.itemAt(0).widget().findChildren(QGroupBox)) == rows


def test_after_an_answer_the_place_and_the_focus_are_kept(qtbot):
    """It went back to the top, and the keyboard had to come down again."""
    from iemod_fetch_gui.pages.conflicts import ConflictsPanel
    findings = [{**whole(f"mod{n}", f"mod{n}"), "id": f"conflict-{n:016x}"} for n in range(30)]
    for n, finding in enumerate(findings):
        finding["options"] = [option(f"o-{n}", "deselect", "cdtweaks", [100], [(TW, 100)], "deselect it")]
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    panel.resize(500, 400)
    panel.show()
    panel.activateWindow()
    panel.show_result({"findings": findings, "rules_checked": True, "planned": True})
    qtbot.wait(100)
    accept = panel.buttons["accept:" + findings[20]["id"]]
    accept.setFocus()
    panel.scroll.ensureWidgetVisible(accept)
    bar = panel.scroll.verticalScrollBar()
    bar.setValue(bar.value() + 150)                         # not at the edge it came in by
    qtbot.wait(50)
    where = bar.value()
    assert where > 150
    findings[20] = {**findings[20], "decision": {"accept": "known"}}
    panel.show_result({"findings": findings, "rules_checked": True, "planned": True})
    qtbot.wait(100)
    assert panel.buttons["accept:" + findings[21]["id"]].hasFocus()     # the next one, by what asks first
    assert abs(bar.value() - where) <= 5
    panel.again.setFocus()                                  # the focus elsewhere: the place alone
    bar.setValue(where)
    panel.show_result({"findings": findings, "rules_checked": True, "planned": True})
    qtbot.wait(100)
    assert panel.again.hasFocus() and panel.scroll.verticalScrollBar().value() == where
    panel.buttons["o-21"].setFocus()
    panel.show_result({"findings": [], "rules_checked": True, "planned": True})
    qtbot.wait(50)
    assert panel.again.hasFocus()                           # nothing left to answer
    panel.show_result({"findings": findings, "rules_checked": True, "planned": True})
    qtbot.wait(50)
    assert panel.again.hasFocus() and panel.scroll.verticalScrollBar().value() == 0


def test_the_keyboards_answer_keeps_the_place_on_the_page(qtbot, tmp_path, monkeypatch):
    """In the whole page, where Qt hands the focus on: 4822 became 0."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QScrollArea
    findings = [{**whole(f"m{n}", f"m{n}"), "id": f"conflict-{n:016x}"} for n in range(60)]
    for n, one in enumerate(findings):
        one["options"] = [option(f"o-{n}", "deselect", "cdtweaks", [100], [(TW, 100)], "deselect it")]

    def check(_game, _chosen, _labels, folder):
        accepted = api.load_decisions(folder)["accept"]
        return {"findings": [{**one, "decision": {"accept": accepted[one["id"]]} if one["id"] in accepted
                              else None} for one in findings],
                "rules_checked": True, "planned": True, "stale": [], "problem": None}
    widget, _checker = page(qtbot, tmp_path, check)
    widget.resize(900, 600)
    widget.show()
    widget.activateWindow()
    widget.tabs.setCurrentIndex(1)
    choose(qtbot, widget, (TW, 100))
    qtbot.waitUntil(lambda: widget.panel.scroll.verticalScrollBar().maximum() > 3000,
                    timeout=5000)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("known", True))
    inner = widget.panel.findChild(QScrollArea)
    button = widget.panel.buttons["accept:" + findings[40]["id"]]
    button.setFocus()
    inner.ensureWidgetVisible(button)
    inner.verticalScrollBar().setValue(inner.verticalScrollBar().value() + 150)
    qtbot.wait(50)
    where = inner.verticalScrollBar().value()
    with qtbot.waitSignal(widget.checked, timeout=5000):
        QTest.keyClick(button, Qt.Key.Key_Space)
    qtbot.wait(200)
    assert abs(inner.verticalScrollBar().value() - where) <= 5
    assert widget.panel.buttons["accept:" + findings[41]["id"]].hasFocus()


def rows_of_conflicts(qtbot, count=30):
    """The panel with `count` conflicts, its bar, and how to show them again
    with some answered: `off`, those whose first button cannot be pressed."""
    from iemod_fetch_gui.pages.conflicts import ConflictsPanel
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    panel.resize(500, 400)
    panel.show()
    panel.activateWindow()

    def show(answered=(), off=(), gone=()):
        panel.show_result({"rules_checked": True, "planned": True, "findings": [
            {**whole(f"mod{n}", f"mod{n}"), "id": f"conflict-{n:016x}",
             "decision": {"accept": "known"} if n in answered else None,
             "options": [option(f"o-{n}", "deselect", "cdtweaks", [100], [] if n in off else [(TW, 100)],
                                "deselect it")]} for n in range(count) if n not in gone]})
        qtbot.wait(100)
    show()
    return panel, panel.scroll.verticalScrollBar(), show


def test_who_scrolled_on_while_it_was_checked_is_not_taken_back(qtbot):
    """Accept on the third, and on down the list: the end of the check went back up."""
    panel, bar, show = rows_of_conflicts(qtbot)
    panel.buttons[f"accept:conflict-{3:016x}"].setFocus()
    bar.setValue(bar.maximum() - 400)
    qtbot.wait(50)
    where = bar.value()
    show(answered=[3])
    assert abs(bar.value() - where) <= 5
    assert panel.buttons[f"accept:conflict-{4:016x}"].hasFocus()      # Tab goes on from there all the same


def test_the_next_one_is_brought_into_sight_when_many_go_at_once(qtbot):
    """One component unticked may end ten conflicts: the next is far above."""
    panel, bar, show = rows_of_conflicts(qtbot)
    button = panel.buttons["o-12"]
    button.setFocus()
    panel.scroll.ensureWidgetVisible(button)
    qtbot.wait(50)
    show(gone=range(3, 13))
    there = panel.buttons[f"accept:conflict-{13:016x}"]
    assert there.hasFocus() and not there.visibleRegion().isEmpty()


def test_the_focus_is_not_handed_down_the_rows_taken_away(qtbot):
    panel, _bar, show = rows_of_conflicts(qtbot)
    had = []
    for n in range(10, 30):
        for name in (f"o-{n}", f"accept:conflict-{n:016x}"):
            button = panel.buttons[name]
            QApplication.instance().focusChanged.connect(
                lambda _old, new, b=button: had.append(b) if new is b else None)
    panel.buttons[f"accept:conflict-{9:016x}"].setFocus()
    show(answered=[9])
    assert had == []                                        # none of the old ones
    assert panel.buttons[f"accept:conflict-{10:016x}"].hasFocus()


def test_a_button_that_cannot_be_pressed_is_not_given_the_focus(qtbot):
    panel, _bar, show = rows_of_conflicts(qtbot)
    panel.buttons[f"accept:conflict-{9:016x}"].setFocus()
    show(answered=[9], off=[10])
    assert not panel.buttons["o-10"].isEnabled()
    assert panel.buttons[f"accept:conflict-{10:016x}"].hasFocus()


def many(count):
    """`count` rules on one pair of mods, each about its own component."""
    return [{"id": f"conflict-{n:016x}", "kind": "incompatible", "severity": "error",
             "log": "WeiDU.log", "fixed_by_plan": None, "evidence": "", "workaround": "",
             "reason": f"Choose a portrait {n}", "decision": None,
             "left": side("bg1ub", [n], [(UB, n)]), "right": side("cdtweaks", [200], [(TW, 200)]),
             "options": [{"id": f"option-{n:016x}", "action": "deselect", "key": "bg1ub",
                          "mod": "bg1ub", "components": [n], "whole_mod": False,
                          "applicable": True, "recommended": False, "cost": 1,
                          "description": f"deselect bg1ub #{n}", "chosen": [[UB, n]]}]}
            for n in range(count)]


def test_the_rules_of_one_pair_are_one_box_the_first_three_then_all(qtbot):
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    panel.show_result({"findings": many(120), "rules_checked": True, "planned": True})
    boxes = panel.body.findChildren(QGroupBox)
    assert boxes[0].title() == "Error: incompatible - 120 rules" and len(boxes) == 1 + 3
    said = [label.text() for label in panel.body.findChildren(QLabel)]
    # each rule says its own components, not only the pair's together
    assert "bg1ub #1  vs  cdtweaks #200" in said and "Choose a portrait 1" in said
    assert "Choose a portrait 3" not in said
    removed = []
    panel.deselect.connect(removed.append)
    panel.buttons[f"side:bg1ub:conflict-{0:016x}"].click()
    assert len(removed[0]) == 120
    panel.buttons[f"all:conflict-{0:016x}"].click()
    assert len(panel.body.findChildren(QGroupBox)) == 1 + 120
    assert "Choose a portrait 119" in [x.text() for x in panel.body.findChildren(QLabel)]
    assert panel.summary.text().startswith("120 conflict(s) to decide")


def test_a_pair_within_one_mod_has_no_button_for_a_side(qtbot):
    """Two buttons with one name would not say which of the two they take out."""
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    findings = [f | {"right": f["right"] | {"mod": "bg1ub"}} for f in many(2)]
    panel.show_result({"findings": findings, "rules_checked": True, "planned": True})
    assert not [key for key in panel.buttons if key.startswith("side:")]


class Portraits(Checker):
    """A "choose one" said first, and a plain error: two portrait mods."""

    def __call__(self, game, chosen, labels, project_dir):
        result = super().__call__(game, chosen, labels, project_dir)
        for finding in result["findings"]:
            if finding["id"].endswith("1"):
                result["findings"].insert(0, {
                    **finding, "id": "conflict-0000000000000007", "choose_one": True,
                    "remedy": "choose one: a later one replaces the earlier",
                    "left": side("bg1ub", [0], [(UB, 0)]),
                    "right": side("needed", [0], [(NEED, 0)])})
                break
        return result


def test_a_choose_one_is_listed_last_and_left_to_the_player(qtbot, tmp_path):
    widget, _checker = page(qtbot, tmp_path, Portraits())
    choose(qtbot, widget, (UB, 0), (UB, 10), (NEED, 0), (TW, 200))
    titles = [box.title() for box in widget.panel.body.findChildren(QGroupBox)]
    assert titles == ["Error: incompatible", "Error: choose one"]
    add, remove, left = widget.resolution((UB, 0))
    assert add == [] and remove == []
    assert left == ["needed - choose one: a later one replaces the earlier"]


def test_the_box_of_a_pair_of_portrait_mods_says_choose_one(qtbot):
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    findings = [f | {"choose_one": True, "remedy": "choose one: either"} for f in many(5)]
    panel.show_result({"findings": findings, "rules_checked": True, "planned": True})
    assert panel.body.findChildren(QGroupBox)[0].title() == "Error: choose one - 5 rules"


def test_advice_is_shown_whole_and_is_no_conflict_to_decide(qtbot):
    """A catalogue's possible problem (`advice`): its words, no count, no button."""
    from iemod_fetch_gui.pages.conflicts import ConflictsPanel, open_findings
    advice = {"id": "conflict-a", "kind": "known-issue", "severity": "warning",
              "advice": True, "options": [], "decision": None, "fixed_by_plan": None,
              "left": {"mod": "stratagems", "components": [], "whole_mod": True,
                       "key": "stratagems", "chosen": []},
              "right": None, "reason": "the engine counts the states", "evidence": "",
              "workaround": "install fewer kits"}
    result = {"findings": [advice], "stale": [], "rules_checked": 1, "planned": True,
              "problem": None}
    assert open_findings(result) == []
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    panel.show_result(result)
    said = " ".join(label.text() for label in panel.findChildren(QLabel))
    assert "0 conflict(s) to decide" in said and "1 piece(s) of advice to read" in said
    assert "judge whether it is about what you chose" in said and "nothing to decide" not in said
    assert "the engine counts the states" in said and "install fewer kits" in said
    assert [box.title() for box in panel.findChildren(QGroupBox)] == ["Advice: stratagems"]
    assert not any(button.text() == "Accept..." for button in panel.findChildren(QPushButton))


def test_critical_advice_comes_first_and_an_undone_drop_is_not_called_decided(qtbot):
    from iemod_fetch_gui.pages.conflicts import ConflictsPanel

    def advice(mod, graded, **more):
        return {"id": f"conflict-{mod}", "kind": "known-issue", "severity": "warning",
                "raw_severity": graded, "advice": True, "options": [], "decision": None,
                "fixed_by_plan": None, "right": None, "reason": mod, "evidence": "",
                "workaround": "", **more,
                "left": {"mod": mod, "components": [], "whole_mod": True, "key": mod,
                         "chosen": []}}
    kept = advice("EET_end", "error", decision={
        "choose": "option-x", "said": "drop EET_end (whole mod)", "not_done": True})
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    panel.show_result({"findings": [advice("light", "warning"), advice("grave", "critical"), kept],
                       "stale": [], "rules_checked": 1, "planned": True, "problem": None})
    titles = [box.title() for box in panel.findChildren(QGroupBox)]
    assert titles[0] == "Advice, graded critical: grave"
    assert sorted(titles[1:]) == ["Advice: EET_end", "Advice: light"]
    said = " ".join(label.text() for label in panel.findChildren(QLabel))
    assert "decided" not in said.split(".")[0] and "3 piece(s) of advice" in said
    assert "drop EET_end (whole mod)" in said and "is not done" in said
    assert any(button.text() == "Undo" for button in panel.findChildren(QPushButton))


def test_the_keyboard_passes_over_advice_and_stops_after_its_undo(qtbot):
    """Advice has no "Accept...": the focus goes to the next rule that has one,
    and after "Undo" on advice, which leaves no button, to "Check again"."""
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    panel.resize(260, 400)
    panel.show()
    panel.activateWindow()
    rules = [{**whole(f"mod{n}", f"mod{n}"), "id": f"conflict-{n}"} for n in range(2)]
    advice = {**whole("a_mod_of_a_very_long_name", "long"), "id": "conflict-a", "advice": True, "options": [],
              "raw_severity": "critical", "right": None, "kind": "known-issue",
              "left": side("a_mod_of_a_very_long_name", [], [])}
    kept = {"choose": "option-x", "said": "drop it", "not_done": True}

    def show(*findings):
        panel.show_result({"findings": list(findings), "rules_checked": True, "planned": True})
        qtbot.wait(50)
    show(*rules, {**advice, "decision": kept})
    box = next(b for b in panel.body.findChildren(QGroupBox) if b.accessibleName().startswith("Advice"))
    assert box.accessibleName() == "Advice, graded critical: a_mod_of_a_very_long_name"
    assert box.title().endswith("\u2026") and panel.body.width() <= panel.scroll.viewport().width()
    panel.buttons["accept:conflict-1"].setFocus()
    show(rules[0], {**advice, "decision": kept})
    assert panel.buttons["accept:conflict-0"].hasFocus()        # not the advice's Undo
    panel.buttons["undo:conflict-a"].setFocus()
    show(rules[0], advice)
    assert panel.again.hasFocus()


def test_a_keep_both_that_is_not_done_leaves_the_conflict_to_decide(qtbot):
    """The warning it was taken for is now an error: shown, counted, its options."""
    from iemod_fetch_gui.pages.conflicts import ConflictsPanel, open_findings
    finding = {"id": "conflict-a", "kind": "incompatible", "severity": "error",
               "decision": {"choose": "option-x", "said": "keep both, b installed last",
                            "not_done": True},
               "fixed_by_plan": None, "reason": "they clash", "workaround": "", "evidence": "",
               "left": {"mod": "a", "components": [0], "whole_mod": False, "key": "a",
                        "chosen": [["a/a.tp2", 0]]},
               "right": {"mod": "b", "components": [0], "whole_mod": False, "key": "b",
                         "chosen": [["b/b.tp2", 0]]},
               "options": [{"id": "option-d", "action": "deselect", "key": "a", "mod": "a",
                            "components": [0], "whole_mod": False, "recommended": False,
                            "description": "deselect a: #0", "chosen": [["a/a.tp2", 0]]}]}
    result = {"findings": [finding], "stale": [], "rules_checked": 1, "planned": True,
              "problem": None}
    assert open_findings(result) == [finding]
    panel = ConflictsPanel()
    qtbot.addWidget(panel)
    panel.show_result(result)
    said = " ".join(label.text() for label in panel.findChildren(QLabel))
    assert "1 conflict(s) to decide" in said and "is not done. Choose again." in said
    buttons = [button.text() for button in panel.findChildren(QPushButton)]
    assert any("eselect" in text for text in buttons) and "Accept..." in buttons


def keep_both_turned_error(qtbot, folder):
    """The real page and the real check: a "keep both" saved while the rule was
    a warning, and the rule data now calls it an error. (widget, finding id)."""
    rules = folder / "rules"
    rules.mkdir()

    def graded(severity):
        (rules / "incompatibilities.json").write_text(json.dumps(
            [{"rule": "bg1ub(10):cdtweaks(100)", "severity": severity}]))

    def real(game, chosen, labels, project):
        return api.selection_conflicts(game, chosen, labels, folder=project,
                                       rules=[str(rules)], target=str(folder / "Mods"),
                                       data_dir=str(folder / "no-cache"))
    graded("warning")
    before, = real("EET", [(UB, 10), (TW, 100)], {}, str(folder))["findings"]
    keep = next(o for o in before["options"] if o["action"] == "keep-both")
    api.save_decisions(str(folder), {before["id"]: keep["id"]}, {})
    graded("error")
    widget, _checker = page(qtbot, folder, real)
    choose(qtbot, widget, (UB, 10), (TW, 100))
    assert [f["id"] for f in widget.conflicts["findings"]] == [before["id"]]
    return widget, before["id"]


def test_accepting_over_a_keep_both_that_is_not_done_replaces_it(qtbot, tmp_path,
                                                                 monkeypatch):
    widget, finding = keep_both_turned_error(qtbot, tmp_path)
    failed = []
    monkeypatch.setattr(qtext, "critical", lambda *a: failed.append(a[1:]))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("tried it", True))
    click(qtbot, widget, f"accept:{finding}")
    saved = api.load_decisions(str(tmp_path))
    assert failed == []
    assert (saved["choose"], saved["accept"]) == ({}, {finding: "tried it"})


def test_deselecting_over_a_keep_both_that_is_not_done_leaves_no_entry(qtbot, tmp_path):
    widget, finding = keep_both_turned_error(qtbot, tmp_path)
    option = next(o for o in widget.conflicts["findings"][0]["options"]
                  if o["action"] == "deselect")
    click(qtbot, widget, option["id"])
    saved = api.load_decisions(str(tmp_path))
    assert (saved["choose"], saved["accept"]) == ({}, {})
    assert widget.conflicts["findings"] == []
