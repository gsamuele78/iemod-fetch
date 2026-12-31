"""
"Choose a ready preset..." (ADR-0095), driven as a player drives it.
"""
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QDialog, QLabel  # noqa: E402

from iemod_fetch import api, readypresets  # noqa: E402
from iemod_fetch_gui import text as qtext  # noqa: E402
from iemod_fetch_gui.pages.install import Services, _plan_and_questions  # noqa: E402
from iemod_fetch_gui.pages.mods import ModsPage  # noqa: E402
from iemod_fetch_gui.readypresets import ReadyPresets  # noqa: E402

from .test_mods import MODS, TP2, check, component, page  # noqa: E402


@pytest.fixture(autouse=True)
def _on_linux(monkeypatch):
    """The one preset is for the native Linux games: on Windows it is not offered."""
    monkeypatch.setattr(api, "_PLATFORM", "linux")
    monkeypatch.setattr(qtext, "information", lambda *a: None)


def shown(kind, name="EET with Infinity UI++", ident="a"):
    return {"id": ident, "name": name, "kind": kind, "summary": "S.", "for": "a game", "game": ["Not told."], "proven": False,
            "said": f"Said of {ident}.", "sections": [("What was NOT tried", ["Much."])]}


def texts(window):
    return [label.text() for label in window.area.widget().findChildren(QLabel)]


def test_each_is_under_its_kind_of_game_and_a_heading_is_not_chosen(qtbot):
    window = ReadyPresets(None, [shown("Native Linux games"),
                                 shown("Windows games", ident="b")])
    qtbot.addWidget(window)
    assert [window.list.item(i).text().replace("\u2060", "") for i in range(4)] == [
        "Native Linux games", "EET with Infinity UI++", "Windows games",
        "EET with Infinity UI++"]
    assert window.chosen()["id"] == "a" and "Said of a." in texts(window)
    window.show()
    qtbot.keyClick(window.list, Qt.Key.Key_Down)
    assert window.chosen()["id"] == "b" and "Said of b." in texts(window)
    for _ in range(3):
        qtbot.keyClick(window.list, Qt.Key.Key_Up)
    assert window.chosen()["id"] == "a"
    assert window.cancel.isDefault() and not window.use.isDefault()


def test_the_text_is_reached_and_scrolled_from_the_keyboard(qtbot):
    long = shown("Native Linux games")
    long["sections"] = [("What was NOT tried", [f"Line {n}." for n in range(60)])]
    window = ReadyPresets(None, [long])
    qtbot.addWidget(window)
    window.resize(500, 300)
    window.show()
    window.list.setFocus()
    qtbot.keyClick(window.list, Qt.Key.Key_Tab)
    here = window.focusWidget()
    assert window.area.isAncestorOf(here)
    bar = window.area.verticalScrollBar()
    qtbot.keyClick(here, Qt.Key.Key_PageDown)
    qtbot.waitUntil(lambda: bar.value() > 0, timeout=2000)
    assert "Not told." in texts(window)


def test_ui_plus_plus_is_never_cut_at_the_end_of_a_line(qtbot):
    window = ReadyPresets(None, [shown("Native Linux games")])
    qtbot.addWidget(window)
    assert window.list.item(1).text().endswith("UI\u2060+\u2060+")


def test_with_none_tried_enough_there_is_no_button(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(readypresets, "OFFERED_FROM", readypresets.PLAYED)
    widget = page(qtbot, tmp_path)
    assert widget.ready_preset.isHidden() and not widget.load_preset.isHidden()


def test_one_is_taken_as_it_is_and_a_change_is_said(qtbot, tmp_path, monkeypatch):
    widget = page(qtbot, tmp_path)
    assert not widget.ready_preset.isHidden()
    check(widget, (TP2, 10))
    asked = []
    monkeypatch.setattr(qtext, "question", lambda *a: asked.append(a[2]) or
                        qtext.QMessageBox.StandardButton.No)
    monkeypatch.setattr(qtext, "information", lambda *a: None)
    monkeypatch.setattr(ReadyPresets, "exec", lambda self: QDialog.DialogCode.Rejected)
    widget.ready_preset.click()
    assert not asked and widget.chosen() == [(TP2, 10)]
    monkeypatch.setattr(ReadyPresets, "exec", lambda self: QDialog.DialogCode.Accepted)
    warned = []
    monkeypatch.setattr(qtext, "question_with_details", lambda *a: warned.append(a[2:]) or
                        qtext.QMessageBox.StandardButton.No)
    widget.ready_preset.click()
    text, details = warned[0]
    assert text.startswith("Not proven yet: back up both games first.")
    assert "Never installed in a real one." in text and "Nobody has installed" in details
    assert "For: BG:EE and BG2:EE" in text and "cannot tell from your folders" in text
    assert not asked and widget.chosen() == [(TP2, 10)]                 # No
    monkeypatch.setattr(qtext, "question_with_details",
                        lambda *a: qtext.QMessageBox.StandardButton.Yes)
    widget.ready_preset.click()
    assert len(asked) == 1 and widget.chosen() == [(TP2, 10)]           # No
    monkeypatch.setattr(qtext, "question", lambda *a: qtext.QMessageBox.StandardButton.Yes)
    widget.ready_preset.click()
    # the mods here are not the preset's: none of it can be ticked
    assert widget.chosen() == []


def ready_mods():
    """A list that has the ready preset's components, and one more mod."""
    mods = {}
    for _game, tp2, number in readypresets.selected(readypresets.ready()[0]):
        mods.setdefault(tp2, set()).add(number)
    return [*MODS, *({"key": tp2, "name": tp2, "games": ["EET"], "categories": ["Core"],
                      "bg2ee_too": tp2.startswith("eefixpack"), "tp2s": [
                          {"tp2": tp2, "origin": "krion64",
                           "components": [component(n, f"#{n}") for n in sorted(numbers)]}]}
                     for tp2, numbers in mods.items())]


def test_the_project_remembers_the_preset_it_was_begun_from(qtbot, tmp_path, monkeypatch):
    yes = qtext.QMessageBox.StandardButton.Yes
    monkeypatch.setattr(ReadyPresets, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(qtext, "question_with_details", lambda *a: yes)
    monkeypatch.setattr(qtext, "question", lambda *a: yes)
    widget = page(qtbot, tmp_path, ready_mods())
    widget.ready_preset.click()
    assert len(widget.chosen()) == 79 and "as it is." in widget.status.text()
    assert not (tmp_path / api.NOTES_FILE).exists()             # with the selection, not before
    widget.save()
    again = page(qtbot, tmp_path, ready_mods())
    assert "as it is." in again.status.text()
    check(again, (TP2, 0))
    assert "and changed" in again.status.text()
    again.save()
    again = page(qtbot, tmp_path, ready_mods())
    assert "and changed" in again.status.text()
    check(again, (TP2, 0), on=False)
    assert "as it is." in again.status.text()
    preset = tmp_path / "other.json"                            # another list: from none
    api.export_selection(str(preset), "EET", [(TP2, 0)])
    monkeypatch.setattr(qtext, "choose_file", lambda *a, **k: str(preset))
    again.load_preset.click()
    assert "ready preset" not in again.status.text()
    again.save()
    assert api.noted_preset(str(tmp_path), "EET") is None


def begun(qtbot, tmp_path, monkeypatch):
    """The page with the ready preset taken and saved."""
    yes = qtext.QMessageBox.StandardButton.Yes
    monkeypatch.setattr(ReadyPresets, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(qtext, "question_with_details", lambda *a: yes)
    widget = page(qtbot, tmp_path, ready_mods())
    widget.ready_preset.click()
    widget.save()
    return widget


def test_folders_changed_since_are_said_beside_as_it_is(qtbot, tmp_path, monkeypatch):
    widget = begun(qtbot, tmp_path, monkeypatch)
    assert "not for it" not in widget.status.text()
    game = tmp_path / "windows game"
    game.mkdir()
    (game / "Baldur.exe").write_bytes(b"")
    api.save_project(str(tmp_path), "EET", bg2ee_dir=str(game))
    widget.start("EET")                                     # Next on the first page, again
    assert "BG2:EE in your folder is one of the Windows games: this preset is not for it" in \
        widget.status.text()
    assert widget.ready_preset.isHidden()


@pytest.mark.parametrize("saved", [True, False])
def test_another_game_is_not_begun_from_it(qtbot, tmp_path, monkeypatch, saved):
    widget = begun(qtbot, tmp_path, monkeypatch)
    if not saved:                       # taken, and the game changed before Next
        (tmp_path / api.SELECTION_FILE).unlink()
        (tmp_path / api.NOTES_FILE).unlink()
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("BGEE")
    assert "ready preset" not in widget.status.text() and widget._ready is None
    check(widget, (TP2, 0))
    widget.save()
    assert api.noted_preset(str(tmp_path), "EET") is None


def test_a_broken_file_of_the_package_leaves_the_page_as_it_was(qtbot, tmp_path, monkeypatch):
    begun(qtbot, tmp_path, monkeypatch)
    mods = ready_mods()

    def broken():
        raise ValueError("not JSON")
    monkeypatch.setattr(api, "_ready_all", broken)
    monkeypatch.setattr(readypresets, "ready", broken)
    again = page(qtbot, tmp_path, mods)
    assert len(again.chosen()) == 79 and "79 component(s) chosen" in again.status.text()
    again._ready = {"id": "a", "revision": 1, "name": "A"}
    again._look_at_games()
    again._count()
    assert "79 component(s) chosen" in again.status.text()


def test_a_component_of_it_that_moved_in_the_mod_is_moved_and_said(qtbot, tmp_path, monkeypatch):
    """The names it was tried by go with it (ADR-0096): a number that is
    another thing now is not installed as if it were the one tried."""
    yes = qtext.QMessageBox.StandardButton.Yes
    monkeypatch.setattr(ReadyPresets, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(qtext, "question_with_details", lambda *a: yes)
    monkeypatch.setattr(qtext, "question", lambda *a: yes)
    mods = ready_mods()
    tod = next(m for m in mods if m["key"].startswith("tod/"))
    tod["tp2s"][0].update(origin="tp2", components=[component(0, "A map"), component(5, "The tower")])
    tp2, asked = tod["key"], []

    def found(rows, labels, *_a):
        asked.append(dict(labels))
        return {(tp2, 0): api.NameCheck(labels[tp2, 0], "A map", 5)} if (tp2, 0) in rows else {}
    monkeypatch.setattr(api, "changed_components", found)
    widget = page(qtbot, tmp_path, mods)
    widget.ready_preset.click()
    qtbot.waitUntil(lambda: not widget.settling(), timeout=5000)
    assert "Torre" in asked[-1][tp2, 0]                 # the preset's own name for it
    assert (tp2, 5) in widget.chosen() and (tp2, 0) not in widget.chosen()
    assert "and changed" in widget.status.text() and "as it is" not in widget.status.text()


def test_a_new_installation_has_no_preset(qtbot, tmp_path, monkeypatch):
    """Start over, and the question when another version opens the project (ADR-0098)."""
    widget = begun(qtbot, tmp_path, monkeypatch)
    assert "ready preset" in widget.status.text()
    api.start_over(str(tmp_path))
    fresh = page(qtbot, tmp_path, ready_mods())
    assert fresh._ready is None and "ready preset" not in fresh.status.text()
    assert api.noted_preset(str(tmp_path), "EET") is None


@pytest.mark.parametrize("away,said", [("stratagems/", "65 of its 79"), ("EET_end/", "78 of its 79")])
def test_what_todays_list_lacks_is_not_called_the_preset_as_it_is(qtbot, tmp_path, monkeypatch,
                                                                  away, said):
    yes = qtext.QMessageBox.StandardButton.Yes
    monkeypatch.setattr(ReadyPresets, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(qtext, "question_with_details", lambda *a: yes)
    monkeypatch.setattr(qtext, "information", lambda *a: None)
    monkeypatch.setattr(ModsPage, "ask_end", lambda *_a: False)
    widget = page(qtbot, tmp_path, [m for m in ready_mods() if not m["key"].startswith(away)])
    widget.ready_preset.click()
    text = widget.status.text()
    assert f"{said} components: the others are not in today's list" in text
    assert "as it is" not in text


def test_the_page_asks_with_the_projects_folders_and_does_without_what_fails(qtbot, tmp_path,
                                                                              monkeypatch):
    widget = page(qtbot, tmp_path)
    api.save_project(str(tmp_path), "EET", bgee_dir="/one", bg2ee_dir="/two")
    asked = []
    monkeypatch.setattr(api, "ready_presets", lambda *a: asked.append(a) or [])
    assert widget._ready_presets() == []
    assert asked == [("EET", "/two", str(tmp_path / "Mods"), "/one")]

    def broken(*_a):
        raise ValueError("a file of the package is broken")
    monkeypatch.setattr(api, "ready_presets", broken)
    widget._fill(widget.mods)
    assert widget.ready_preset.isHidden() and widget.mods


def test_what_the_preset_asks_by_hand_is_said_before_installing(tmp_path):
    services = Services(plan=lambda *a: {"plan_dir": str(tmp_path)},
                        preset_notes=lambda plan, mods, folder: ["in Mods/x.ini write: y"])
    plan = _plan_and_questions(services, "EET", [], {}, str(tmp_path))
    assert "in Mods/x.ini write: y" in plan["readiness"]
