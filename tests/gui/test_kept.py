"""
What is chosen and today's list of mods does not have (ADR-0095), and the
answers of the names' check (ADR-0096) that touch it: the review of ea22ee8.
"""
import json
import threading

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402

from iemod_fetch import api  # noqa: E402
from iemod_fetch_gui import text as qtext  # noqa: E402
from iemod_fetch_gui.pages.mods import ModsPage  # noqa: E402
from iemod_fetch_gui.window import MainWindow  # noqa: E402

from .test_download import Fake, run, states  # noqa: E402
from .test_mods import (FIXPACK, MODS, TP2, both_mods, check, component,  # noqa: E402
                        no_check, page)

GHOST = "Ghost/Ghost.tp2"
YES = qtext.QMessageBox.StandardButton.Yes


def write(folder, *installs):
    folder.mkdir(exist_ok=True)
    (folder / api.SELECTION_FILE).write_text(json.dumps({"schema_version": 1, "installs": [
        {"game": game, "components": [{"tp2": tp2, "component": n, "label": label}
                                      for tp2, n, label in chosen]}
        for game, chosen in installs]}), encoding="utf-8")


def saved(folder):
    return {(i.game, c.tp2, c.component): c.label for i in api.load_selection(
        str(folder / api.SELECTION_FILE)).installs for c in i.components}


@pytest.fixture(autouse=True)
def told(monkeypatch):
    """What the windows say, in order; every question is answered yes."""
    out = []
    monkeypatch.setattr(qtext, "information", lambda *a: out.append(a[2]))
    monkeypatch.setattr(qtext, "critical", lambda *a: out.append(a[2]))
    monkeypatch.setattr(qtext, "question", lambda *a: YES)
    monkeypatch.setattr(api, "changed_components", lambda *_: {})
    return out


class Lists:
    """The loader: each time the next of `lists`, the last one again; an
    exception is a list that could not be loaded."""

    def __init__(self, *lists):
        self.lists = list(lists)

    def __call__(self, _game, _project):
        now = self.lists.pop(0) if len(self.lists) > 1 else self.lists[0]
        if isinstance(now, Exception):
            raise now
        return json.loads(json.dumps(now))


def opened(qtbot, folder, lists, download=None):
    main = MainWindow(str(folder), load=lists, check=no_check,
                      plan=lambda *_a, **_k: {}, download=download or Fake(mods=("bg1ub", "Ghost"),
                                                                           failing=("Ghost",)))
    qtbot.addWidget(main)
    with qtbot.waitSignal(main.mods.loaded, timeout=5000):
        main.mods.start("EET")
    return main


def on_download(qtbot, main, monkeypatch):
    main.stack.setCurrentIndex(2)
    monkeypatch.setattr(main.order, "is_complete", lambda: True)
    main.go_next()
    run(qtbot, main.download)
    qtbot.waitUntil(lambda: main.mods._thread is None and not main.mods.settling(), timeout=5000)


# ------------------------------------------------------- 1. a list that failed
def test_a_list_that_failed_empties_no_selection(qtbot, tmp_path, monkeypatch):
    write(tmp_path, ("EET", [(TP2, 0, "R"), (GHOST, 3, "G")]))
    before = saved(tmp_path)
    main = opened(qtbot, tmp_path, Lists(MODS, OSError("offline")))
    on_download(qtbot, main, monkeypatch)
    assert main.mods.failed and not main.download.forget_button.isEnabled()
    main._forget_absent()
    main.mods.forget_absent()
    assert saved(tmp_path) == before and main.mods.forget.isHidden()


@pytest.mark.parametrize("way", [
    lambda main: main._turn_off([(TP2, 0)]), lambda main: main._save_and_plan(),
    lambda main: main._leave_out([(TP2, 0)]), lambda main: main._names_settled(),
    lambda main: main._resave_if_due(), lambda main: main._save_selection()])
def test_no_way_of_the_window_writes_an_empty_choice_after_it(qtbot, tmp_path, monkeypatch, way):
    write(tmp_path, ("EET", [(TP2, 0, "R"), (GHOST, 3, "G")]))
    before = saved(tmp_path)
    main = opened(qtbot, tmp_path, Lists(MODS, OSError("offline")))
    on_download(qtbot, main, monkeypatch)
    main._resave = True
    way(main)
    assert saved(tmp_path) == before
    with pytest.raises(api.ConfigError, match="could not be loaded"):
        main.mods.save()


def test_what_was_ticked_before_a_failed_list_comes_back_and_what_was_forgotten_not(
        qtbot, tmp_path):
    write(tmp_path, ("EET", [(GHOST, 3, "G")]))
    widget = ModsPage(str(tmp_path), load=Lists(MODS, OSError("offline"), MODS), check=no_check)
    qtbot.addWidget(widget)
    for turn in range(3):
        if turn == 1:
            check(widget, (TP2, 0))                 # not saved
            widget.forget.click()
        widget._stale = True
        with qtbot.waitSignal(widget.loaded, timeout=5000):
            widget.start("EET")
        assert widget.failed == (turn == 1)
    assert widget.chosen() == [(TP2, 0)] and widget.absent() == []


def test_what_is_ticked_while_a_list_that_fails_loads_is_not_lost(qtbot, tmp_path):
    go = threading.Event()
    lists = Lists(MODS, OSError("offline"), MODS)

    def load(*args):
        assert go.wait(10)
        return lists(*args)
    widget = ModsPage(str(tmp_path), load=load, check=no_check)
    qtbot.addWidget(widget)
    go.set()
    for turn in range(3):
        if turn == 1:
            go.clear()
        with qtbot.waitSignal(widget.loaded, timeout=5000):
            widget._stale = True
            widget.start("EET")
            if turn == 1:
                check(widget, (TP2, 0))
                go.set()
    assert widget.chosen() == [(TP2, 0)]


def test_what_is_ticked_is_saved_while_the_same_games_list_is_read_again(qtbot, tmp_path):
    """After a download: the list shown is still this game's, and is the choice."""
    go = threading.Event()
    go.set()

    def load(*_args):
        assert go.wait(10)
        return json.loads(json.dumps(MODS))
    widget = ModsPage(str(tmp_path), load=load, check=no_check)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    check(widget, (TP2, 0))
    go.clear()
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget._stale = True
        widget.start("EET")
        check(widget, (TP2, 10))
        widget.save()
        assert set(saved(tmp_path)) == {("EET", TP2, 0), ("EET", TP2, 10)}
        go.set()


@pytest.mark.parametrize("game", ["BGEE", "EET"])
def test_nothing_is_saved_while_there_is_no_list_of_this_game(qtbot, tmp_path, game):
    """Another game's list is on its way, the old one's still shown; or this
    game's again, after one that failed: nothing is shown."""
    go = threading.Event()
    lists = Lists(MODS, *([OSError("offline")] if game == "EET" else []), MODS)

    def load(*args):
        assert go.wait(10)
        return lists(*args)
    write(tmp_path, ("EET", [(TP2, 0, "R")]))
    before = saved(tmp_path)
    widget = ModsPage(str(tmp_path), load=load, check=no_check)
    qtbot.addWidget(widget)
    go.set()
    for _turn in range(len(lists.lists) - 1):
        with qtbot.waitSignal(widget.loaded, timeout=5000):
            widget._stale = True
            widget.start("EET")
    go.clear()
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget._stale = True
        widget.start(game)
        with pytest.raises(api.ConfigError):
            widget.save()
        go.set()
    assert saved(tmp_path) == before


def test_each_forget_stands_by_itself_after_a_list_that_failed(qtbot, tmp_path, monkeypatch):
    write(tmp_path, ("EET", [(TP2, 0, "R"), (GHOST, 3, "G")]))
    main = opened(qtbot, tmp_path, Lists(MODS, OSError("offline")))
    on_download(qtbot, main, monkeypatch)
    absent = set(main.mods._absent)
    main.mods.forget_absent()                               # the page's own
    assert absent and main.mods._absent == absent
    asked = []
    monkeypatch.setattr(main.mods, "forget_absent", lambda: asked.append(True))
    main._forget_absent()                                   # the window's
    assert asked == []


def test_the_page_named_is_the_one_that_loads_the_list_again(qtbot, tmp_path, monkeypatch):
    write(tmp_path, ("EET", [(TP2, 0, "R")]))
    main = opened(qtbot, tmp_path, Lists(MODS, OSError("offline"), MODS))
    main.mods._stale = True
    with qtbot.waitSignal(main.mods.loaded, timeout=5000):
        main.mods.start("EET")
    main.stack.setCurrentIndex(3)
    main._refresh()
    assert "first page" in main.status.text() and not main.next.isEnabled()
    main.stack.setCurrentIndex(0)
    monkeypatch.setattr(main.game, "check", lambda: {"ok": True})
    monkeypatch.setattr(main.game, "save", lambda: "x")
    monkeypatch.setattr(main.game, "game", lambda: "EET")
    with qtbot.waitSignal(main.mods.loaded, timeout=5000):
        main.go_next()
    assert main.mods.chosen() == [(TP2, 0)]


# ------------------------------------------------ 2. forgotten on the mods page
def test_forgotten_on_the_mods_page_the_failed_row_goes(qtbot, tmp_path, monkeypatch):
    write(tmp_path, ("EET", [(TP2, 0, "R"), (GHOST, 3, "G")]))
    main = opened(qtbot, tmp_path, Lists(MODS))
    on_download(qtbot, main, monkeypatch)
    assert not main.download.is_complete()
    main.mods.forget.click()
    assert states(main.download) == {"bg1ub": "Done"} and main.download.is_complete()
    assert main.download.absent.isHidden()


def test_a_mod_with_something_else_chosen_is_not_dropped(qtbot, tmp_path, monkeypatch):
    write(tmp_path, ("EET", [(TP2, 0, "R"), ("bg1ub/other.tp2", 3, "Lost")]))
    came = json.loads(json.dumps(MODS))
    came[0]["tp2s"][0]["origin"] = "tp2"
    main = opened(qtbot, tmp_path, Lists(came), Fake(mods=("bg1ub",)))
    on_download(qtbot, main, monkeypatch)
    assert main.mods.absent() == ["bg1ub/other.tp2 #3 (Lost)"] and main.mods.absent_mods() == []
    main.download.forget_button.click()
    assert states(main.download) == {"bg1ub": "Done"} and main.mods.absent() == []


def test_nothing_is_forgotten_while_the_choice_is_being_read(qtbot, tmp_path, monkeypatch):
    write(tmp_path, ("EET", [(TP2, 0, "R"), (GHOST, 3, "G")]))
    main = opened(qtbot, tmp_path, Lists(MODS))
    monkeypatch.setattr(main.mods, "settling", lambda: True)
    main._forget_absent()
    assert main.mods.absent()


def test_the_download_page_is_told_once_the_list_is_read_again(qtbot, tmp_path, monkeypatch):
    """The mod had come from a list; its own files have no such component."""
    came = json.loads(json.dumps(MODS))
    came[0]["tp2s"][0].update(origin="tp2", components=[component(10, "classic")])
    write(tmp_path, ("EET", [(TP2, 0, "R"), (TP2, 10, "classic")]))
    main = opened(qtbot, tmp_path, Lists(MODS, came), Fake(mods=("bg1ub",)))
    on_download(qtbot, main, monkeypatch)
    assert f"{TP2} #0 (Restoration)" in main.download.absent.text()


# --------------------------------------------------- 3. told, and then noted
def test_gone_is_noted_only_once_it_was_shown(qtbot, tmp_path, monkeypatch, told):
    mods = both_mods()
    mods[-1]["tp2s"][0]["origin"] = "tp2"
    write(tmp_path, ("EET", [(FIXPACK, 0, "Other"), (FIXPACK, 9, "Gone")]))
    started = []
    monkeypatch.setattr("iemod_fetch_gui.pages.mods._in_thread",
                        lambda *a, **k: started.append(a))
    widget = ModsPage(str(tmp_path), load=Lists(mods), check=no_check)
    qtbot.addWidget(widget)
    widget.game = "EET"
    widget._fill(json.loads(json.dumps(mods)))
    assert not told and api.gone_told(str(tmp_path)) == set()   # the names are being read
    widget._fill(json.loads(json.dumps(mods)))                  # and the list comes again
    names = [a for a in started if a[1] == widget._names_checked]
    widget._names_checked(names[-1][0]())
    assert "Gone (#9)" in told[0]
    assert api.gone_told(str(tmp_path)) == {(FIXPACK, 9)}


# ------------------------------------------------ 4. all of them, named somewhere
def test_all_the_names_can_be_read_from_each_page(qtbot, tmp_path, monkeypatch):
    write(tmp_path, ("EET", [(TP2, 0, "R"), *((GHOST, n, f"Ghost {n}") for n in range(30))]))
    main = opened(qtbot, tmp_path, Lists(MODS))
    main._tell_absent()
    main.install.tell_absent(main.mods.absent())
    lists = []
    monkeypatch.setattr(qtext, "information_with_details", lambda *a: lists.append(a[3]))
    for button in (main.mods.list_absent, main.download.list_button, main.install.list_absent):
        assert not button.isHidden()
        button.click()
    assert len(lists) == 3 and all(each.count("Ghost/Ghost.tp2") == 30 for each in lists)
    assert "Ghost 29" in main.install.absent_details()


def test_what_a_preset_asks_and_the_list_lacks_is_named_after_too(qtbot, tmp_path, monkeypatch,
                                                                  told):
    write(tmp_path / "other", ("EET", [(TP2, 0, "R"), (GHOST, 3, "G")]))
    widget = page(qtbot, tmp_path / "project", MODS)
    monkeypatch.setattr(qtext, "choose_file",
                        lambda *_: str(tmp_path / "other" / api.SELECTION_FILE))
    widget._load_preset()
    assert told[0].count("Ghost/Ghost.tp2 #3") == 1 and "will not be installed" in told[0]
    assert widget.absent() == [f"{GHOST} #3 (G)"] and "Ghost" in widget.status.text()
    widget.save()
    assert saved(tmp_path / "project") == {("EET", TP2, 0): "R", ("EET", GHOST, 3): "G"}


def test_a_list_for_another_game_leaves_what_is_not_of_this_one(qtbot, tmp_path, monkeypatch,
                                                                told):
    """An EET log in a BG:EE project: 85 mods were kept, and looked for."""
    mods = json.loads(json.dumps(MODS))
    write(tmp_path / "other", ("EET", [(TP2, 0, "R"), *((GHOST, n, "G") for n in range(4)),
                                       ("x/x.tp2", 1, "X")]))
    widget = ModsPage(str(tmp_path / "project"), load=Lists(mods), check=no_check)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("BGEE")
    monkeypatch.setattr(qtext, "choose_file",
                        lambda *_: str(tmp_path / "other" / api.SELECTION_FILE))
    widget._load_preset()
    assert widget.chosen() == [(TP2, 0)] and widget.absent() == []
    assert "5 component(s) of 2 mod(s) were left out" in told[0] and "for EET" in told[0]
    widget.save()
    assert saved(tmp_path / "project") == {("BGEE", TP2, 0): "R"}


# ------------------------------------------------ 5. the Fixpack's copy on BG2:EE
@pytest.mark.parametrize("bgee, bg2ee, after", [
    ([], [0], {("EET", 2)}),                                    # the copy alone
    ([0], [0], {("BGEE", 2), ("EET", 2)}),                      # as the ready preset asks
    ([0], [], {("BGEE", 2)}),
    ([0, 5], [0], {("BGEE", 2), ("BGEE", 5), ("EET", 2)})])
def test_a_number_that_moved_moves_on_both_games(qtbot, tmp_path, monkeypatch, told,
                                                 bgee, bg2ee, after):
    monkeypatch.setattr(api, "changed_components", lambda rows, labels, *_: {
        key: api.NameCheck(labels[key], "Another", 2) for key in rows if key[1] == 0})
    mods = both_mods()
    mods[-1]["tp2s"][0].update(origin="tp2", components=[
        component(0, "Another"), component(2, "Core fixes"), component(5, "Five")])
    chosen = {"BGEE": bgee, "EET": bg2ee}
    write(tmp_path, *((game, [(FIXPACK, n, "Core fixes" if n == 0 else "Five") for n in ns]
                       + ([(TP2, 0, "Restoration")] if game == "EET" else []))
                      for game, ns in chosen.items() if ns or game == "EET"))
    if not bgee:                        # an EET install alone: the box is ticked by hand
        text = (tmp_path / api.SELECTION_FILE).read_text()
        both = json.loads(text)
        both["installs"].insert(0, {"game": "BGEE", "components": [
            {"tp2": TP2, "component": 10, "label": "classic"}]})
        (tmp_path / api.SELECTION_FILE).write_text(json.dumps(both))
    widget = page(qtbot, tmp_path, mods)
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)
    got = {("EET" if api.split_bg2ee(tp2)[1] else "BGEE", number)
           for tp2, number in widget.chosen() if api.split_bg2ee(tp2)[0] == FIXPACK}
    assert got == after
    assert len(told) == 1 and "#2 ticked instead" in told[0]


def test_the_ready_presets_fixpack_moves_on_both_games(qtbot, tmp_path, monkeypatch):
    from iemod_fetch import readypresets

    from .test_readypresets import ready_mods
    monkeypatch.setattr(api, "changed_components", lambda rows, labels, *_: {
        key: api.NameCheck(labels[key], "Another", 7) for key in rows if key == (FIXPACK, 1)})
    mods = ready_mods()
    pack = next(m for m in mods if m["key"] == FIXPACK)
    pack["tp2s"][0].update(origin="tp2", components=[component(n, f"#{n}") for n in (0, 1, 7)])
    widget = page(qtbot, tmp_path, mods)
    widget._take(api.import_ready(readypresets.ready()[0]["id"], "EET", sorted(
        {tp2 for tp2, _n in widget.items})))
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)
    pack = {key for key in widget.chosen() if api.split_bg2ee(key[0])[0] == FIXPACK}
    assert pack == {(FIXPACK, 0), (FIXPACK, 7), (api.on_bg2ee(FIXPACK), 0),
                    (api.on_bg2ee(FIXPACK), 7)}


# ----------------------------------------------- 6. a name only said otherwise
def test_a_reworded_name_is_said_once(qtbot, tmp_path, monkeypatch, told):
    monkeypatch.setattr(api, "changed_components", lambda rows, labels, *_: {
        key: api.NameCheck(labels[key], "Core", reworded=True) for key in rows})
    mods = both_mods()
    mods[-1]["tp2s"][0]["origin"] = "tp2"
    write(tmp_path, ("EET", [("eefixpack/eefixpack.tp2", 0, "The core"), (GHOST, 3, "G")]))
    for _start in range(2):
        widget = page(qtbot, tmp_path, mods)
        qtbot.waitUntil(lambda w=widget: not w.settling(), timeout=5000)
        assert len(told) == 1 and "reads as the same" in told[0]
    # the name alone: nothing else of the file is touched unasked
    assert saved(tmp_path) == {("EET", "eefixpack/eefixpack.tp2", 0): "Core",
                               ("EET", GHOST, 3): "G"}


def test_a_reworded_name_stays_the_new_one_after_each_next(qtbot, tmp_path, monkeypatch, told):
    """Given by a preset before the download: the old name came back at Next."""
    monkeypatch.setattr(api, "changed_components", lambda rows, labels, *_: {
        key: api.NameCheck(labels[key], "Core", reworded=True) for key in rows})
    here = both_mods()
    here[-1]["tp2s"][0]["origin"] = "tp2"
    project = tmp_path / "project"
    write(tmp_path / "other", ("EET", [(FIXPACK, 0, "The core")]))
    monkeypatch.setattr(qtext, "choose_file",
                        lambda *_: str(tmp_path / "other" / api.SELECTION_FILE))
    widget = page(qtbot, project, both_mods())
    widget._load_preset()
    widget.save()
    assert saved(project) == {("EET", FIXPACK, 0): "The core"}
    widget.load = Lists(here)
    widget._stale = True
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)
    for _next in range(2):
        widget.save()
        assert saved(project) == {("EET", FIXPACK, 0): "Core"}
    again = page(qtbot, project, here)
    qtbot.waitUntil(lambda: not again.settling(), timeout=5000)
    assert len(told) == 1 and "reads as the same" in told[0]


# --------------------------------------------------------------- names carried
def test_a_presets_names_are_checked_for_the_bg2ee_copy_and_not_the_old_ones(
        qtbot, tmp_path, monkeypatch):
    """Rows added before the preset is ticked: the old choice is not checked then."""
    asked = []
    monkeypatch.setattr(api, "changed_components",
                        lambda rows, labels, *_: asked.append(dict(labels)) or {})
    mods = both_mods()
    mods[-1]["tp2s"][0]["origin"] = "tp2"
    project = tmp_path / "project"
    write(project, ("EET", [(FIXPACK, 2, "An old name")]))
    widget = page(qtbot, project, mods)
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)
    asked.clear()
    widget._pending = {(FIXPACK, 2): "An old name"}         # loaded while it is still asked
    write(tmp_path / "other", ("BGEE", [(TP2, 77, "New")]), ("EET", [(FIXPACK, 0, "A preset's")]))
    monkeypatch.setattr(qtext, "choose_file",
                        lambda *_: str(tmp_path / "other" / api.SELECTION_FILE))
    widget._load_preset()
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)
    assert asked == [{(FIXPACK, 0): "A preset's"}]


def test_the_names_kept_are_only_those_of_what_is_chosen(qtbot, tmp_path):
    write(tmp_path, ("EET", [(TP2, 0, "R"), (GHOST, 3, "G")]))
    widget = page(qtbot, tmp_path, MODS)
    check(widget, (TP2, 0), on=False)
    check(widget, (TP2, 10))
    api.save_project(str(tmp_path), "EET", language_preference=["it_IT"])
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    assert set(widget._names) == {(TP2, 10), (GHOST, 3)}
    assert widget.items[TP2, 10].checkState(0) == Qt.CheckState.Checked


def test_a_component_without_a_name_has_none(tmp_path):
    write(tmp_path, ("EET", [(TP2, 0, "R"), (TP2, 10, "")]))
    got = api.import_selection(str(tmp_path / api.SELECTION_FILE), "EET", [TP2])
    assert got["labels"] == {(TP2, 0): "R"} and len(got["chosen"]) == 2
