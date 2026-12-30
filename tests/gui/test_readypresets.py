"""
"Choose a ready preset..." (ADR-0095), driven as a player drives it.
"""
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QDialog, QLabel  # noqa: E402

from iemod_fetch import readypresets  # noqa: E402
from iemod_fetch_gui import text as qtext  # noqa: E402
from iemod_fetch_gui.pages.install import Services, _plan_and_questions  # noqa: E402
from iemod_fetch_gui.readypresets import ReadyPresets  # noqa: E402

from .test_mods import TP2, check, page  # noqa: E402


def shown(kind, name="EET with Infinity UI++", ident="a"):
    return {"id": ident, "name": name, "kind": kind, "summary": "S.", "for": "a game",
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
    assert not asked and widget.chosen() == [(TP2, 10)]                 # No
    monkeypatch.setattr(qtext, "question_with_details",
                        lambda *a: qtext.QMessageBox.StandardButton.Yes)
    widget.ready_preset.click()
    assert len(asked) == 1 and widget.chosen() == [(TP2, 10)]           # No
    monkeypatch.setattr(qtext, "question", lambda *a: qtext.QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(widget, "_take", lambda preset: widget._tick_only({(TP2, 11)}))
    widget.ready_preset.click()
    assert widget.chosen() == [(TP2, 11)] and "as it is" in widget.status.text()
    check(widget, (TP2, 10))
    assert "no longer holds" in widget.status.text()
    check(widget, (TP2, 11))
    assert "as it is" in widget.status.text()


def test_what_the_preset_asks_by_hand_is_said_before_installing(tmp_path):
    services = Services(plan=lambda *a: {"plan_dir": str(tmp_path)},
                        preset_notes=lambda plan, mods: ["in Mods/x.ini write: y"])
    plan = _plan_and_questions(services, "EET", [], {}, str(tmp_path))
    assert "in Mods/x.ini write: y" in plan["readiness"]
