"""
A mod whose components no list knows, downloaded to see them (ADR-0097): its
row, what is under its details, and what the rest of the page keeps.
"""
import json
import threading

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402

from iemod_fetch import api  # noqa: E402
from iemod_fetch_gui.pages.mods import UNKNOWN_FILTER, ModsPage  # noqa: E402
from iemod_fetch_gui.window import MainWindow  # noqa: E402
from gui.test_mods import MODS, TP2, component, no_check  # noqa: E402

NEW = "unknown/unknown.tp2"
KNOWN = {**MODS[1], "tp2": "unknown", "tp2s": [{
    "tp2": NEW, "origin": "tp2", "components": [component(0, "First"), component(5, "Second")]}]}
OK = {"status": "ok", "folder": "unknown", "detail": "", "url": None, "try_after": None}


class Looker:
    """The download and the reading, faked: what was asked, and a gate."""

    def __init__(self, record=OK, row=KNOWN, gate=None):
        self.record, self.row, self.gate = record, row, gate
        self.asked, self.cancel = [], None

    def __call__(self, _folder, mod, on_event=None, cancel=None, supplied=None):
        self.asked.append((mod, supplied))
        self.cancel = cancel
        on_event({"event": "mod_started", "folder": mod})
        on_event({"event": "download_progress", "folder": mod, "bytes": 2048, "total": 4096})
        if self.gate is not None:
            self.gate.wait(10)
        if cancel.is_set():
            return {**OK, "status": "cancelled", "detail": "the run was stopped"}
        if isinstance(self.record, Exception):
            raise self.record
        return dict(self.record)

    def read(self, _game, _key, _project):
        return json.loads(json.dumps(self.row))


def page(qtbot, folder, looker, extra=0, **more):
    mods = [MODS[0], {**MODS[1], "tp2": "unknown", "page": "https://example.org/mod", **more},
            *({**MODS[0], "key": f"m{i}", "name": f"Mod {i}", "tp2s": [
                {**MODS[0]["tp2s"][0], "tp2": f"m{i}/m{i}.tp2"}]} for i in range(extra))]
    widget = ModsPage(str(folder), load=lambda *_a: json.loads(json.dumps(mods)), check=no_check,
                      look=looker, read=looker.read)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    return widget


def select(widget, row=1):
    widget.tree.setCurrentItem(widget.tree.topLevelItem(row))
    return widget.tree.topLevelItem(row)


def looked(qtbot, widget):
    with qtbot.waitSignal(widget.look.ended, timeout=10000):
        widget.look.download_button.click()


def test_its_row_can_be_read_and_has_no_box(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, Looker())
    item = select(widget)
    assert not item.isDisabled() and item.data(0, Qt.ItemDataRole.CheckStateRole) is None
    assert not item.flags() & Qt.ItemFlag.ItemIsUserCheckable
    assert item.text(2) == "not known yet" and "A mod nobody describes" in widget.details.toPlainText()
    assert widget.look.isVisibleTo(widget) and widget.look.download_button.isEnabled()
    select(widget, 0)
    assert not widget.look.isVisibleTo(widget)                 # its components are known
    widget.filter.setCurrentText(UNKNOWN_FILTER)
    assert [widget.tree.topLevelItem(i).isHidden() for i in range(2)] == [True, False]


def test_downloaded_its_row_alone_is_made_again(qtbot, tmp_path):
    looker = Looker()
    widget = page(qtbot, tmp_path, looker, extra=80)
    widget.resize(900, 500)
    widget.show()
    widget.items[(TP2, 10)].setCheckState(0, Qt.CheckState.Checked)
    first = widget.tree.topLevelItem(0)
    first.setExpanded(True)
    select(widget)
    bar = widget.tree.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    at = bar.value()
    assert at > 0
    looked(qtbot, widget)
    assert looker.asked == [("unknown", None)]
    item = widget.tree.topLevelItem(1)
    assert [item.child(i).text(0) for i in range(item.childCount())] == ["#0  First", "#5  Second"]
    assert item.isExpanded() and widget.tree.currentItem() is item
    assert widget.tree.topLevelItem(0) is first and first.isExpanded() and bar.value() == at
    assert widget.chosen() == [(TP2, 10)]                       # nothing ticked by it
    assert "not installed" in widget.look.said.text() and widget.look.isVisibleTo(widget)
    assert not widget.look.download_button.isVisibleTo(widget)
    item.child(0).setCheckState(0, Qt.CheckState.Checked)
    assert widget.chosen() == [(TP2, 10), (NEW, 0)] and widget.labels()[(NEW, 0)] == "First"
    assert widget.tree.topLevelItemCount() == 82


def test_the_player_who_went_elsewhere_is_left_there(qtbot, tmp_path):
    gate = threading.Event()
    widget = page(qtbot, tmp_path, Looker(gate=gate))
    select(widget)
    with qtbot.waitSignal(widget.look.ended, timeout=10000):
        widget.look.download_button.click()
        select(widget, 0)
        assert widget.look.isVisibleTo(widget)                  # Cancel stays in reach
        assert "A mod nobody describes" in widget.look.said.text()
        gate.set()
    assert widget.tree.currentItem() is widget.tree.topLevelItem(0)
    assert not widget.look.isVisibleTo(widget) and widget.tree.topLevelItem(1).childCount() == 2


def test_a_filter_does_not_hide_the_row_just_looked_at(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, Looker())
    widget.filter.setCurrentText(UNKNOWN_FILTER)
    select(widget)
    looked(qtbot, widget)
    qtbot.wait(100)
    assert not widget.tree.topLevelItem(1).isHidden()


def test_while_it_works_there_is_a_bar_and_a_cancel(qtbot, tmp_path):
    gate, looker = threading.Event(), Looker()
    looker.gate = gate
    widget = page(qtbot, tmp_path, looker)
    widget.items[(TP2, 0)].setCheckState(0, Qt.CheckState.Checked)
    select(widget)
    assert widget.is_complete()
    widget.look.download_button.click()
    qtbot.waitUntil(lambda: "2.0 KiB of 4.0 KiB" in widget.look.said.text(), timeout=5000)
    assert widget.look.bar.isVisibleTo(widget) and widget.look.running()
    assert not widget.is_complete() and not widget.load_preset.isEnabled()     # Next waits
    assert not widget.look.download_button.isEnabled()
    with qtbot.waitSignal(widget.look.ended, timeout=10000):
        widget.look.cancel_button.click()
        assert looker.cancel.is_set()
        gate.set()
    assert "Stopped" in widget.look.said.text() and not widget.look.bar.isVisibleTo(widget)
    assert widget.tree.topLevelItem(1).childCount() == 0
    assert widget.is_complete() and widget.load_preset.isEnabled()
    assert widget.look.download_button.isEnabled()


@pytest.mark.parametrize("record, said, unsaid", [
    ({"status": "failed", "detail": "HTTP 404 <b>x</b>"}, "HTTP 404 <b>x</b>", "Try again"),
    ({"status": "manual", "detail": "GitHub's limit", "try_after": "21:40"}, "Try again after 21:40", None),
    ({"status": "manual", "detail": "no link"}, "save the file", "Try again")])
def test_when_it_cannot_be_downloaded_why_is_said(qtbot, tmp_path, record, said, unsaid):
    widget = page(qtbot, tmp_path, Looker({**OK, **record}))
    select(widget)
    looked(qtbot, widget)
    text = widget.look.said.text()
    assert said in text and (unsaid is None or unsaid not in text)
    assert widget.look.said.textFormat() == Qt.TextFormat.PlainText
    assert widget.tree.topLevelItem(1).childCount() == 0
    select(widget, 0)
    select(widget)
    assert widget.look.said.text() == text                      # still there on the way back


def test_an_error_is_said_and_no_crash(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, Looker(OSError("disk full")))
    select(widget)
    looked(qtbot, widget)
    assert "disk full" in widget.look.said.text() and not widget.look.running()


def test_the_page_and_the_saved_file(qtbot, tmp_path):
    looker = Looker()
    widget = page(qtbot, tmp_path, looker)
    opened = []
    widget.look.open_url = lambda url, _parent: opened.append(url)
    widget.look.choose_file = lambda _parent, _mod: ""
    select(widget)
    widget.look.page_button.click()
    widget.look.supply_button.click()                           # cancelled
    assert opened == ["https://example.org/mod"] and looker.asked == []
    widget.look.choose_file = lambda _parent, _mod: "/d/unknown.zip"
    with qtbot.waitSignal(widget.look.ended, timeout=10000):
        widget.look.supply_button.click()
    assert looker.asked == [("unknown", "/d/unknown.zip")]


@pytest.mark.parametrize("address", [None, "file:///etc/passwd", "javascript:x"])
def test_with_no_page_of_the_web_there_is_no_button_for_it(qtbot, tmp_path, address):
    widget = page(qtbot, tmp_path, Looker(), page=address)
    select(widget)
    assert not widget.look.page_button.isVisibleTo(widget)
    assert widget.look.supply_button.isVisibleTo(widget)


def test_downloaded_under_another_name_is_said(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, Looker({**OK, "folder": "other"}, row={**MODS[1], "tp2": "unknown"}))
    select(widget)
    looked(qtbot, widget)
    assert "other" in widget.look.said.text() and "no components" in widget.look.said.text()
    assert widget.tree.topLevelItem(1).childCount() == 0


def test_one_whose_path_is_refused_is_not_offered(qtbot, tmp_path):
    refused = [{**KNOWN["tp2s"][0], "refused": "tp2 path is unsafe"}]
    widget = page(qtbot, tmp_path, Looker(), tp2s=refused)
    item = select(widget)
    assert item.data(0, Qt.ItemDataRole.CheckStateRole) is None
    assert not widget.look.isVisibleTo(widget) and "unsafe" in widget.details.toPlainText()
    assert "its details say why" in widget.tree.topLevelItem(1).toolTip(0)


def test_the_window_waits_for_it(qtbot, tmp_path):
    """Back, a restore and a new start wait as during any download."""
    from gui.test_m3_end_to_end import EET, UB, check, load, plan
    api.save_project(str(tmp_path), "EET")
    main = MainWindow(str(tmp_path), load=load, check=check, plan=plan)
    qtbot.addWidget(main)
    with qtbot.waitSignal(main.mods.loaded, timeout=5000):
        main.mods.start("EET")
    for key in [(UB, 0), (EET, 0)]:
        main.mods.items[key].setCheckState(0, Qt.CheckState.Checked)
    main.stack.setCurrentIndex(1)
    main._refresh()
    assert main.back.isEnabled() and main.next.isEnabled()
    gate = threading.Event()
    looker = Looker({**OK, "status": "failed", "detail": "x"}, gate=gate)
    main.mods.look.download = looker
    main.mods.look.show_mod({**MODS[1], "tp2": "unknown"})
    main.mods.look.start()
    assert main.busy() and not (main.back.isEnabled() or main.next.isEnabled()
                                or main.restore_action.isEnabled())
    main.go_next()
    assert main.current == 1
    from iemod_fetch_gui.app import _end
    gate.set()
    assert _end(main) and looker.cancel.is_set()                # closing the window stops it
    qtbot.waitUntil(lambda: not main.busy(), timeout=5000)
    assert main.back.isEnabled() and main.next.isEnabled()


def test_a_long_reason_does_not_push_the_buttons_away(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, Looker({**OK, "status": "failed", "detail": "x" * 5000}))
    select(widget)
    looked(qtbot, widget)
    assert len(widget.look.said.text()) < 600 and "in the log" in widget.look.said.text()


def test_one_at_a_time_and_only_what_is_not_known(qtbot, tmp_path):
    gate = threading.Event()
    looker = Looker(gate=gate)
    widget = page(qtbot, tmp_path, looker)
    select(widget, 0)
    widget.look.start()                                          # its components are known
    assert looker.asked == [] and not widget.look.running()
    select(widget)
    with qtbot.waitSignal(widget.look.ended, timeout=10000):
        widget.look.start()
        widget.look.start()
        gate.set()
    assert len(looker.asked) == 1


# ------------------------------------------------- with BWS-NG's records (ADR-0096)
def test_a_mod_listed_for_another_game_can_be_looked_at_too(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, Looker(), none_for_game=True)
    item = select(widget)
    assert "no component of it for this game" in item.toolTip(0) and not item.isDisabled()
    assert "no component of it for this game" in widget.look.said.text()
    looked(qtbot, widget)
    assert widget.tree.topLevelItem(1).childCount() == 2


def holds(widget):
    """Every component the page has can be asked: none is of a row that went."""
    assert all(item.text(0) for item in widget.items.values())
    assert all(item.text(0) for items in widget.exclusive.values() for item in items)
    return widget.chosen()


def test_no_mod_is_downloaded_while_the_list_is_read(qtbot, tmp_path):
    """The list was filled between the download and the reading of its row: the
    row was then made twice, and the page held items Qt had deleted."""
    looker, gate = Looker(), threading.Event()
    widget = page(qtbot, tmp_path, looker)
    widget.items[(TP2, 10)].setCheckState(0, Qt.CheckState.Checked)
    select(widget)
    load = widget.load
    widget.load = lambda *a: gate.wait(10) and load(*a)
    widget._stale = True
    widget.start("EET")
    assert not widget.look.download_button.isEnabled() and "being read" in widget.look.said.text()
    assert not widget.look.supply_button.isEnabled() and widget.look.page_button.isEnabled()
    widget.look.start()
    assert looker.asked == [] and not widget.look.running()
    with qtbot.waitSignal(widget.loaded, timeout=10000):
        gate.set()
    select(widget)
    assert widget.look.download_button.isEnabled()
    looked(qtbot, widget)
    assert holds(widget) == [(TP2, 10)] and (NEW, 0) in widget.items


def test_a_list_asked_for_during_a_look_is_read_after_it(qtbot, tmp_path):
    """Read before the mod was there and shown after, it lost a tick just put."""
    looker, reads = Looker(gate=threading.Event()), []
    widget = page(qtbot, tmp_path, looker)
    widget.items[(TP2, 10)].setCheckState(0, Qt.CheckState.Checked)

    def load(*_a):
        reads.append(widget.look.running())
        return json.loads(json.dumps([MODS[0], KNOWN]))
    widget.load = load
    select(widget)
    widget.look.download_button.click()
    widget._stale = True
    widget.start("EET")
    assert reads == [] and not widget.settling() and not widget.save_preset.isEnabled()
    widget.look.read.connect(lambda *_a: widget.items[(NEW, 5)].setCheckState(0, Qt.CheckState.Checked))
    with qtbot.waitSignal(widget.loaded, timeout=10000):
        looker.gate.set()
    assert reads == [False] and holds(widget) == [(TP2, 10), (NEW, 5)]
    assert widget.save_preset.isEnabled()


def test_a_row_that_had_components_keeps_its_ticks(qtbot, tmp_path):
    """Whatever the row had - a preset's, a list's - goes from the page's maps
    with it; a tick finds the same number, in the file under its real name."""
    widget = page(qtbot, tmp_path, Looker())
    guess = {**component(5, "Second"), "exclusive": "g"}
    widget._remake(MODS[1]["key"], {**KNOWN, "tp2s": [{
        "tp2": "unknown/setup-unknown.tp2", "origin": "bws-ng",
        "components": [{**component(0, "First"), "exclusive": "g"}, guess]}]})
    widget.items[("unknown/setup-unknown.tp2", 5)].setCheckState(0, Qt.CheckState.Checked)
    widget._remake(MODS[1]["key"], KNOWN)
    assert holds(widget) == [(NEW, 5)] and widget.exclusive.keys() == {
        key for key in widget.exclusive if key[0] != "unknown/setup-unknown.tp2"}
    assert sorted(k for k in widget.items if k[0].startswith("unknown")) == [(NEW, 0), (NEW, 5)]


def test_a_tick_the_mod_no_longer_has_is_said(qtbot, tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr("iemod_fetch_gui.text.information", lambda _p, _t, text: said.append(text))
    widget = page(qtbot, tmp_path, Looker())
    widget._remake(MODS[1]["key"], {**KNOWN, "tp2s": [{**KNOWN["tp2s"][0], "origin": "bws-ng",
                                                       "components": [component(9, "Ninth")]}]})
    widget.items[(NEW, 9)].setCheckState(0, Qt.CheckState.Checked)
    widget._remake(MODS[1]["key"], KNOWN)
    assert holds(widget) == [] and "Ninth (#9) is not in the downloaded mod" in said[0]


@pytest.mark.parametrize("lost", [False, True])
def test_what_was_said_of_a_mod_goes_with_its_list(qtbot, tmp_path, lost):
    """"Downloaded: its components are in the list" stayed when the mod's folder
    had been taken away, or the list could not be loaded."""
    widget = page(qtbot, tmp_path, Looker())
    load = widget.load
    select(widget)
    looked(qtbot, widget)
    assert "in the list" in widget.look.said.text()

    def again(*a):
        if lost:
            raise RuntimeError("no list")
        return load(*a)
    widget.load, widget._stale = again, True
    with qtbot.waitSignal(widget.loaded, timeout=10000):
        widget.start("EET")
    assert not widget.look.isVisibleTo(widget)
    if not lost:
        select(widget)
        assert "in the list" not in widget.look.said.text()
        assert widget.look.download_button.isEnabled()


def test_a_name_that_is_no_folder_is_said_and_has_no_button(qtbot, tmp_path):
    looker = Looker()
    widget = page(qtbot, tmp_path, looker, tp2="Charmed, I'm Sure")
    assert "cannot be downloaded from here" in select(widget).toolTip(0)
    assert "cannot be downloaded from here" in widget.look.said.text()
    assert not widget.look.download_button.isVisibleTo(widget)
    assert not widget.look.supply_button.isVisibleTo(widget)
    assert widget.look.page_button.isVisibleTo(widget)
    widget.look.start()
    assert not widget.look.running() and looker.asked == []


def test_cancelled_it_can_be_tried_again(qtbot, tmp_path):
    looker = Looker(gate=threading.Event())
    widget = page(qtbot, tmp_path, looker)
    select(widget)
    widget.look.download_button.click()
    widget.look.cancel_button.click()
    with qtbot.waitSignal(widget.look.ended, timeout=10000):
        looker.gate.set()
    assert "Stopped" in widget.look.said.text() and (NEW, 0) not in widget.items
    looked(qtbot, widget)
    assert (NEW, 0) in widget.items


def test_the_row_is_read_for_the_game_shown_and_made_at_rest(qtbot, tmp_path):
    looker, games, running = Looker(), [], []
    widget = page(qtbot, tmp_path, looker)
    widget.look.reader = lambda game, key, project: games.append(game) or looker.read(game, key, project)
    widget.look.read.connect(lambda *_a: running.append(widget.look.running()))
    select(widget)
    looked(qtbot, widget)
    assert games == ["EET"] and running == [False]


def test_the_names_being_checked_and_a_look_both_hold_next(qtbot, tmp_path):
    looker = Looker(gate=threading.Event())
    widget = page(qtbot, tmp_path, looker)
    widget.items[(TP2, 10)].setCheckState(0, Qt.CheckState.Checked)
    select(widget)
    widget.look.download_button.click()
    widget._naming = False
    assert not widget.settling() and not widget.is_complete()
    widget._naming = True
    looker.gate.set()
    qtbot.waitUntil(lambda: not widget.look.running(), timeout=5000)
    assert not widget.is_complete()
    widget._naming = False
    assert widget.is_complete()


# ------------------------- with a preset's components, not known yet (ADR-0095)
def with_preset(qtbot, folder, monkeypatch, *components, looker=None, game="EET"):
    """The page with a preset loaded from its file: (page, what was said)."""
    from .test_presets import answer, listed
    said = []
    monkeypatch.setattr("iemod_fetch_gui.text.information", lambda _p, _t, text: said.append(text))
    widget = page(qtbot, folder, looker or Looker())
    outside = folder.parent / f"{folder.name}-preset"
    outside.mkdir()
    answer(monkeypatch, listed(outside, *components, game=game))
    widget.load_preset.click()
    return widget, said


def saved(folder):
    selection = api.load_selection(str(folder / api.SELECTION_FILE))
    return {(c.tp2, c.component): c.label for i in selection.installs for c in i.components}


def test_what_a_preset_asks_of_an_unknown_mod_is_kept_when_it_comes(qtbot, tmp_path, monkeypatch):
    """#5 is there under the file's real name, #9 is not: it stays in the saved
    selection, is said once, and is in no plan."""
    folder = tmp_path / "project"
    folder.mkdir()
    guess = "Unknown/Setup-Unknown.tp2"
    widget, said = with_preset(qtbot, folder, monkeypatch, (guess, 5, "Second"), (guess, 9, "Ninth"),
                               (TP2, 10, "x"), ("ghost/ghost.tp2", 1, "No"))
    assert set(widget.chosen()) == {(guess, 5), (guess, 9), (TP2, 10)}
    said.clear()
    select(widget)
    assert widget.look.download_button.isVisibleTo(widget)      # still not known: it can be seen
    widget.filter.setCurrentText(UNKNOWN_FILTER)
    assert not widget.tree.topLevelItem(1).isHidden()
    looked(qtbot, widget)
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)
    assert set(holds(widget)) == {(NEW, 5), (TP2, 10)}
    assert widget.absent() == ["ghost/ghost.tp2 #1 (No)", f"{NEW} #9 (Ninth)"] and "Ninth" in widget.status.text()
    assert len(said) == 1 and "Ninth (#9) is not in the downloaded mod" in said[0]
    assert widget.items[NEW, 5].text(0).split("  ")[1] == "Second"
    widget.save()
    assert {k: v for k, v in saved(folder).items() if k[0] != TP2} == {
        ("ghost/ghost.tp2", 1): "No", (NEW, 5): "Second", (NEW, 9): "Ninth"}
    widget.forget_absent()
    assert widget.absent() == [] and set(widget.chosen()) == {(NEW, 5), (TP2, 10)}


def test_a_look_that_fails_leaves_a_presets_ticks(qtbot, tmp_path, monkeypatch):
    folder = tmp_path / "project"
    folder.mkdir()
    looker = Looker({**OK, "status": "failed", "detail": "x"})
    widget, _said = with_preset(qtbot, folder, monkeypatch, (NEW, 5, "Second"), looker=looker)
    select(widget)
    looked(qtbot, widget)
    assert holds(widget) == [(NEW, 5)] and "Not downloaded: x" in widget.look.said.text()


def test_another_games_preset_leaves_nothing_behind(qtbot, tmp_path, monkeypatch):
    """What the list lacks of it is dropped, and does not come back by a look."""
    folder = tmp_path / "project"
    folder.mkdir()
    widget, _said = with_preset(qtbot, folder, monkeypatch, (NEW, 5, "Second"), ("ghost/ghost.tp2", 1, "No"),
                                game="BG2EE")
    assert widget.absent() == []
    before = set(widget.chosen())
    select(widget)
    looked(qtbot, widget)
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)
    assert set(holds(widget)) == before and widget.absent() == []


def test_a_list_lost_after_a_look_gives_the_choice_back_with_the_next(qtbot, tmp_path, monkeypatch):
    folder = tmp_path / "project"
    folder.mkdir()
    widget, _said = with_preset(qtbot, folder, monkeypatch, (NEW, 5, "Second"), (NEW, 9, "Ninth"))
    select(widget)
    looked(qtbot, widget)
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)

    def fails(*_a):
        raise RuntimeError("no list")
    for load in (fails, lambda *_a: json.loads(json.dumps([MODS[0], KNOWN]))):
        widget.load, widget._stale = load, True
        with qtbot.waitSignal(widget.loaded, timeout=10000):
            widget.start("EET")
        assert not widget.look.isVisibleTo(widget)
        if load is fails:
            assert widget.chosen() == []
            with pytest.raises(api.ConfigError):
                widget.save()                               # nothing is written of a lost list
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)
    assert holds(widget) == [(NEW, 5)] and widget.absent() == [f"{NEW} #9 (Ninth)"]


class Checks:
    """api.changed_components held back, answered from `moved`, and what the player was asked."""

    def __init__(self, monkeypatch, moved, answered=None):
        self.moved, self.gate, self.calls, self.asked = moved, threading.Event(), [], []
        monkeypatch.setattr(api, "changed_components", self.check)
        monkeypatch.setattr("iemod_fetch_gui.text.question", self.ask)
        self.answered = answered or (lambda: None)

    def check(self, chosen, labels, _target):
        self.calls.append(sorted(chosen))
        self.gate.wait(10)
        return {key: api.NameCheck(labels[key], "Something", to) for key, to in self.moved.items()
                if key in chosen}

    def ask(self, _parent, _title, text):
        from PySide6.QtWidgets import QMessageBox
        self.asked.append(text)
        self.answered()
        return QMessageBox.StandardButton.Yes


def chosen_elsewhere(qtbot, folder, monkeypatch, looker, moved=(), **more):
    """A mod that came with "Elsewhere title" at another number, being checked,
    and an unknown one a preset asks for, under the cursor."""
    monkeypatch.setattr("iemod_fetch_gui.text.information", lambda *_a: None)
    came = {**MODS[0], "tp2s": [{**MODS[0]["tp2s"][0], "origin": "tp2", "components": [
        component(0, "Something"), component(1, "Elsewhere title")]}]}
    asked = {**MODS[1], "tp2": "unknown", "tp2s": []}
    api.save_selection(str(folder), "EET", [(TP2, 0), (NEW, 5)],
                       {(TP2, 0): "Elsewhere title", (NEW, 5): "Second"})
    checks = Checks(monkeypatch, {(TP2, 0): 1, **dict(moved)}, **more)
    widget = ModsPage(str(folder), load=lambda *_a: json.loads(json.dumps(
                          [came, looker.row if looker.asked else asked])), check=no_check,
                      look=looker, read=looker.read)
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    qtbot.waitUntil(lambda: len(checks.calls) == 1, timeout=5000)
    select(widget)
    return widget, checks


def test_a_look_does_not_stop_the_names_being_checked(qtbot, tmp_path, monkeypatch):
    """The check that ran was dropped, and the wrong component stayed ticked
    under its new name: nothing would have found it again."""
    widget, checks = chosen_elsewhere(qtbot, tmp_path, monkeypatch, Looker())
    looked(qtbot, widget)
    assert widget.settling() and widget.labels()[TP2, 0] == "Elsewhere title"
    checks.gate.set()
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)
    assert set(holds(widget)) == {(TP2, 1), (NEW, 5)}
    assert len(checks.asked) == 1


def test_a_mod_that_comes_while_the_question_is_open_waits_for_it(qtbot, tmp_path, monkeypatch):
    """The question is asked once, and the names of what came are checked after."""
    looker, inside = Looker(row={**KNOWN, "tp2s": [{**KNOWN["tp2s"][0], "components": [
        component(5, "Renamed")]}]}, gate=threading.Event()), []

    def meanwhile():
        looker.gate.set()
        qtbot.waitUntil(lambda: not widget.look.running(), timeout=5000)
        inside.append((len(checks.calls), widget.labels()[NEW, 5]))
    widget, checks = chosen_elsewhere(qtbot, tmp_path, monkeypatch, looker, answered=meanwhile)
    widget.look.download_button.click()
    checks.gate.set()
    qtbot.waitUntil(lambda: len(checks.calls) == 2 and not widget.settling(), timeout=10000)
    assert inside == [(1, "Second")] and len(checks.asked) == 1
    assert checks.calls[1] == [(NEW, 5)] and set(holds(widget)) == {(TP2, 1), (NEW, 5)}
    assert not widget._asking and widget._later is None         # the next is not put off


def test_a_list_that_comes_while_the_question_is_open_is_checked_whole(qtbot, tmp_path, monkeypatch):
    """Asked for during the look, it is read when that ends, under the question."""
    row = {**KNOWN, "tp2s": [{**KNOWN["tp2s"][0], "components": [component(0, "Second"), component(5, "x")]}]}
    looker, asked = Looker(row=row, gate=threading.Event()), []

    def meanwhile():
        if not asked:
            asked.append(1)
            checks.gate.clear()                             # the next check answers after this question
            widget._stale = True
            widget.start("EET")
            before = widget._generation
            looker.gate.set()
            qtbot.waitUntil(lambda: widget._generation >= before + 2 and not widget._loading, timeout=5000)
    widget, checks = chosen_elsewhere(qtbot, tmp_path, monkeypatch, looker, answered=meanwhile,
                                      moved={(NEW, 5): 0})
    widget.look.download_button.click()
    checks.gate.set()
    qtbot.waitUntil(lambda: bool(asked) and not widget._asking, timeout=10000)
    checks.gate.set()
    qtbot.waitUntil(lambda: len(checks.calls) == 2 and not widget.settling(), timeout=10000)
    qtbot.wait(50)
    assert checks.calls[-1] == [(TP2, 0), (NEW, 5)]
    assert set(holds(widget)) == {(TP2, 1), (NEW, 0)}


def test_a_number_the_mod_has_again_is_ticked_again(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr("iemod_fetch_gui.text.information", lambda *_a: None)
    widget = page(qtbot, tmp_path, Looker())
    key, without = MODS[1]["key"], {**KNOWN, "tp2s": [{**KNOWN["tp2s"][0], "components": [component(0, "First")]}]}
    widget._remake(key, json.loads(json.dumps(KNOWN)))
    widget.items[NEW, 5].setCheckState(0, Qt.CheckState.Checked)
    widget._remake(key, without)
    assert widget.chosen() == [] and widget.absent() == [f"{NEW} #5 (Second)"]
    widget._remake(key, json.loads(json.dumps(KNOWN)))
    assert holds(widget) == [(NEW, 5)] and widget.absent() == []
