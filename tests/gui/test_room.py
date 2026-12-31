"""
The wizard's windows and the screen: how small they get, what they remember,
and that none is larger than the screen. Real screens are played by Qt's
offscreen platform in a program of its own (room_child.py).
"""
import math
import base64
import configparser
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import replace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QRect, QSize, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (QApplication, QComboBox, QLabel, QLineEdit, QMessageBox,  # noqa: E402
                               QPlainTextEdit, QWidget)

from iemod_fetch import api  # noqa: E402
from iemod_fetch_gui import room  # noqa: E402
from iemod_fetch_gui import text as qtext  # noqa: E402
from iemod_fetch_gui.pages.install import _Ask, _Questionnaire  # noqa: E402
from iemod_fetch_gui.pages.mods import wait_for_loaders  # noqa: E402
from iemod_fetch_gui.pages.order import FixDialog, MoveDialog  # noqa: E402
from iemod_fetch_gui.restore import RestoreDialog, RestoreServices  # noqa: E402
from iemod_fetch_gui.scroll import SteadyScrollArea  # noqa: E402
from iemod_fetch_gui.startover import StartOverDialog, StartOverServices  # noqa: E402
from iemod_fetch_gui.window import PHASES, MainWindow  # noqa: E402
from .test_mods import no_check  # noqa: E402
from .test_mods_room import MANY_MODS  # noqa: E402

CHILD = os.path.join(os.path.dirname(__file__), "room_child.py")


def window(qtbot, folder, size=(960, 640), bigger=1.0):
    main = MainWindow(str(folder), load=lambda game, project: [])
    qtbot.addWidget(main)
    if bigger != 1.0:
        font = main.font()
        font.setPointSizeF(font.pointSizeF() * bigger)
        main.setFont(font)
    main.show()
    main.resize(*size)
    qtbot.wait(20)
    return main


def in_sight(main, widget):
    """Wholly inside the window, and not under a scrolled part."""
    at = widget.mapTo(main, widget.rect().topLeft())
    return main.rect().contains(QRect(at, widget.size())) and widget.isVisible()


@pytest.mark.parametrize("bigger", [1.0, 1.5, 2.0])
@pytest.mark.parametrize("page", range(len(PHASES)))
def test_every_page_fits_a_small_window_with_its_buttons_in_sight(qtbot, tmp_path, page, bigger):
    main = window(qtbot, tmp_path, (800, 600), bigger)
    main.stack.setCurrentIndex(page)
    qtbot.wait(20)
    assert (main.width(), main.height()) == (800, 600)
    for button in (main.back, main.next, main.log_button):
        assert in_sight(main, button)
    # what does not fit can be scrolled to: the page has at least what it needs
    needs = main.stack.currentWidget().minimumSizeHint()
    assert main.stack.width() >= needs.width() and main.stack.height() >= needs.height()


def test_no_page_scrolls_at_the_usual_size_nor_sideways_at_800(qtbot, tmp_path):
    main = window(qtbot, tmp_path)
    for size in ((960, 640), (800, 600)):
        main.resize(*size)
        for page in range(len(PHASES)):
            main.stack.setCurrentIndex(page)
            qtbot.wait(20)
            assert main.page_area.horizontalScrollBar().maximum() == 0, (size, PHASES[page])
            if size == (960, 640) and page != 4:    # five boxes of text; the least a page needs, not what it would like
                assert main.page_area.verticalScrollBar().maximum() == 0, PHASES[page]


def test_the_steps_give_up_their_names_before_the_page_scrolls(qtbot, tmp_path):
    main = window(qtbot, tmp_path, (1200, 800))
    main.stack.setCurrentIndex(1)
    qtbot.wait(20)
    full = main.phases.width()
    assert main.phases.viewport().width() >= main.phases.sizeHintForColumn(0)
    main.resize(main.minimumSizeHint().width(), 600)
    qtbot.wait(20)
    assert 0 < main.phases.width() < full
    main.resize(1200, 800)
    qtbot.wait(20)
    assert main.phases.width() == full
    assert all(name in main.phases.item(i).toolTip() for i, name in enumerate(PHASES))


def test_the_width_the_player_gave_the_steps_stays(qtbot, tmp_path):
    main = window(qtbot, tmp_path, (1200, 800))
    main.body.moveSplitter(90, 1)
    main.resize(1300, 800)
    main.stack.setCurrentIndex(1)
    qtbot.wait(20)
    assert main.phases.width() == 90


def test_another_page_is_shown_from_its_top(qtbot, tmp_path):
    main = window(qtbot, tmp_path, (800, 400))
    main.stack.setCurrentIndex(4)
    qtbot.wait(20)
    bar = main.page_area.verticalScrollBar()
    assert bar.maximum() > 0
    bar.setValue(bar.maximum())
    main.stack.setCurrentIndex(0)
    main.stack.setCurrentIndex(4)
    assert bar.value() == 0


def test_the_wheel_over_a_language_scrolls_the_page_and_does_not_change_it(qtbot, tmp_path):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication
    main = window(qtbot, tmp_path, (800, 300))
    choice = main.game.preferred
    main.next.setFocus()

    def wheel():
        where = QPointF(choice.rect().center())
        QApplication.sendEvent(choice, QWheelEvent(
            where, choice.mapToGlobal(where), QPoint(), QPoint(0, -120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False))
    before = choice.currentIndex()
    wheel()
    assert choice.currentIndex() == before
    main.activateWindow()
    choice.setFocus()
    qtbot.waitUntil(choice.hasFocus)
    wheel()
    assert choice.currentIndex() != before


# ------------------------------------------------------------- the first size
@pytest.mark.parametrize("screen, size", [
    ((1920, 1040), (1536, 832)), ((3840, 2100), (1600, 1000)), ((1366, 728), (1093, 640)),
    ((960, 500), (944, 460)), ((800, 600), (784, 560))])
def test_the_first_size_is_a_part_of_the_screen(screen, size):
    assert room.first_size(QRect(0, 0, *screen)) == QSize(*size)


# ---------------------------------------------------- remembered, on real screens
def child(tmp_path, *steps, screens=((0, 0, 1600, 900),), scale="1"):
    config = tmp_path / "screens.json"
    config.write_text(json.dumps({"screens": [
        {"name": f"screen{n}", "x": x, "y": y, "width": w, "height": h, "logicalDpi": 96,
         "logicalBaseDpi": 96, "dpr": 1} for n, (x, y, w, h) in enumerate(screens)]}),
        encoding="utf-8")
    # relative: the platform's arguments are split at ":", as in C:\\
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen:configfile=screens.json",
           "QT_SCALE_FACTOR": scale, "IEMOD_FETCH_LOG_DIR": str(tmp_path / "state")}
    done = subprocess.run([sys.executable, CHILD, str(tmp_path / "project"), *steps],
                          cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60,
                          check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


def test_the_window_opens_where_it_was_closed(tmp_path):
    first = child(tmp_path, "move:200,100", "resize:1100,700")
    again = child(tmp_path)
    assert again["size"] == first["size"] == [1100, 700]
    assert again["at"] == first["at"] == [200, 100]
    assert again["maximized"] is False
    assert os.listdir(tmp_path / "project") == []        # nothing in the project


def test_a_maximized_window_opens_maximized_and_keeps_its_other_size(tmp_path):
    child(tmp_path, "resize:1100,700", "maximize")
    again = child(tmp_path)
    assert again["maximized"] is True
    assert child(tmp_path, "normal")["size"] == [1100, 700]


def test_a_screen_that_is_gone_or_smaller_does_not_hide_the_window(tmp_path):
    both = ((0, 0, 1600, 900), (1600, 0, 1600, 900))
    second = child(tmp_path, "move:1900,100", "resize:1200,700", screens=both)
    assert second["at"] == [1900, 100]
    assert child(tmp_path, screens=both)["at"] == [1900, 100]
    one = child(tmp_path, screens=((0, 0, 1024, 700),))
    x, y, width, height = one["frame"]
    assert x >= 0 and y >= 0 and x + width <= 1024 and y + height <= 700


@pytest.mark.parametrize("scale", ["1.25", "1.5", "2"])
def test_a_scaled_screen_holds_the_window_and_every_dialog(tmp_path, scale):
    said = child(tmp_path, "dialogs", screens=((0, 0, 1920, 1080),), scale=scale)
    wide, high = said["screen"]
    assert abs(wide * float(scale) - 1920) < 2            # the scale was really used
    for name, (width, height) in {"window": said["size"], **said["dialogs"]}.items():
        assert width <= wide and height <= high, name


def place(tmp_path, **changed):
    """window.ini as the program wrote it, with something changed."""
    ini = configparser.ConfigParser(interpolation=None)
    path = tmp_path / "state" / room.WINDOW_FILE
    ini.read(path, encoding="utf-8")
    ini[room.SECTION].update(changed)
    with open(path, "w", encoding="utf-8") as fh:
        ini.write(fh)
    return dict(ini[room.SECTION])


def test_a_much_narrower_screen_keeps_the_size_and_maximized(tmp_path):
    """Qt keeps nothing of a place on a screen a quarter wider: a laptop
    taken off its dock opened at the usual size, and no longer maximized."""
    wide, laptop = ((0, 0, 2560, 1400),), ((0, 0, 1366, 728),)
    child(tmp_path, "resize:1100,600", screens=wide)
    there = child(tmp_path, screens=laptop)
    assert there["size"] == [1100, 600] and there["maximized"] is False
    child(tmp_path, "resize:1100,600", "maximize", screens=wide)
    assert child(tmp_path, screens=laptop)["maximized"] is True
    assert child(tmp_path, "normal", screens=laptop)["size"] == [1100, 600]


@pytest.mark.parametrize("broken", [
    {"geometry": "AdnQ"}, {"geometry": "not base64!"}, {"geometry": ""}, {"width": "3"},
    {"height": "-700"}, {"width": "9" * 40}, {"width": "9" * 5000}, {"width": "wide"}])
def test_a_kept_place_that_is_not_whole_opens_a_usable_window(tmp_path, broken):
    child(tmp_path, "resize:1100,700")
    place(tmp_path, **broken)
    assert child(tmp_path)["size"] in ([1100, 700], [1280, 720])


def test_a_size_too_small_to_use_is_not_taken_to_another_screen(tmp_path):
    child(tmp_path, "resize:1100,600", screens=((0, 0, 2560, 1400),))
    place(tmp_path, width="3", height="4")
    assert child(tmp_path, screens=((0, 0, 1366, 728),))["size"] == [1093, 640]


def test_a_number_beyond_qts_is_no_size(tmp_path):
    child(tmp_path, "resize:1100,700")
    place(tmp_path, width="9" * 40)
    assert child(tmp_path)["size"] == [1100, 700]          # Qt's own record is whole


def test_a_place_cut_short_opens_a_usable_window(tmp_path):
    """Qt takes 58 of its 66 bytes for a window of 0 by 0."""
    child(tmp_path, "resize:1100,700")
    whole = base64.b64decode(place(tmp_path)["geometry"])
    for length in (30, 52, 58, len(whole) - 1):
        place(tmp_path, geometry=base64.b64encode(whole[:length]).decode())
        assert child(tmp_path)["size"] == [1100, 700], length
        place(tmp_path, width="1100", height="700", maximized="no")


def test_a_place_that_cannot_be_read_or_kept_is_no_error(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    (state / room.WINDOW_FILE).write_bytes(b"\xff\xfe no section")
    assert child(tmp_path)["size"] == [1280, 720]
    (state / room.WINDOW_FILE).unlink()
    (state / room.WINDOW_FILE).mkdir()
    assert child(tmp_path)["size"] == [1280, 720]
    assert set(os.listdir(state)) <= {room.WINDOW_FILE, "iemod-fetch.log", "iemod-fetch-gui-crash.log",
                                       "open"}          # the projects' locks (ADR-0098)


def test_a_lock_another_computer_left_does_not_hold_the_start(tmp_path):
    child(tmp_path, "resize:1100,700")
    (tmp_path / "state" / f"{room.WINDOW_FILE}.lock").write_text("1\nx\nanother-host\n")
    began = time.monotonic()
    assert child(tmp_path)["size"] == [1100, 700]
    assert time.monotonic() - began < 20                       # it was 32 s with QSettings


def test_checking_a_build_keeps_no_place(tmp_path):
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen",
           "IEMOD_FETCH_LOG_DIR": str(tmp_path / "state")}
    done = subprocess.run([sys.executable, "-m", "iemod_fetch_gui", "--check", "--project",
                           str(tmp_path)], env=env, capture_output=True, text=True, timeout=60,
                          check=False, cwd=os.path.dirname(os.path.dirname(os.path.dirname(CHILD))))
    assert done.returncode == 0 and not (tmp_path / "state" / room.WINDOW_FILE).exists()


# -------------------------------------------- pages with something in them, small
def loaded(qtbot, folder, size=(800, 600), bigger=1.0):
    """The wizard shown first, as a player has it, and its list after."""
    mods = [dict(MANY_MODS[n % len(MANY_MODS)], key=f"k{n}", kinds=["party customisation"])
            for n in range(80)]
    main = MainWindow(str(folder), load=lambda game, project: json.loads(json.dumps(mods)),
                      check=no_check)
    qtbot.addWidget(main)
    if bigger != 1.0:
        font = main.font()
        font.setPointSizeF(font.pointSizeF() * bigger)
        main.setFont(font)
    main.show()
    main.stack.setCurrentIndex(1)
    main.resize(*size)
    qtbot.wait(20)
    with qtbot.waitSignal(main.mods.loaded, timeout=5000):
        main.mods.start("EET")
    qtbot.wait(20)
    return main


def test_a_list_that_comes_takes_its_room_from_the_steps(qtbot, tmp_path):
    """The page grew while it was shown: 88 pixels were out of sight. With a
    wide font the page may ask more than there is: then the steps have given
    all they can."""
    main = loaded(qtbot, tmp_path)

    def shared():
        least, _full, page = main._widths()
        steps, right = main.body.sizes()
        return steps == least if page > right else main.page_area.horizontalScrollBar().maximum() == 0
    # laid out some turns of the event loop later: 20 ms were not enough on a slow Mac
    qtbot.waitUntil(lambda: shared() and main.phases.width() < main._widths()[1], timeout=5000)
    asked = main._widths()[2]
    main.install.report_button.setText("Save")
    main.mods.resolve.setText("Resolve for this component...")
    qtbot.waitUntil(lambda: main._widths()[2] > asked and shared(), timeout=5000)


def test_a_bigger_font_gives_the_steps_their_names(qtbot, tmp_path):
    main = window(qtbot, tmp_path, (1500, 800))
    font = main.font()
    font.setPointSizeF(font.pointSizeF() * 1.5)
    main.setFont(font)
    qtbot.wait(20)
    assert main.phases.viewport().width() >= main.phases.sizeHintForColumn(0)


@pytest.mark.parametrize("bigger", [1.0, 2.0])
def test_the_lists_keep_some_rows_in_a_low_window(qtbot, tmp_path, bigger):
    main = loaded(qtbot, tmp_path, (800, 420), bigger)
    tree = main.mods.tree
    bar = tree.horizontalScrollBar()
    high = tree.viewport().height() + (bar.height() if bar.isVisible() else 0)
    assert high >= 6 * tree.sizeHintForRow(0)
    main.stack.setCurrentIndex(3)
    qtbot.wait(20)
    table = main.download.table
    assert table.viewport().height() >= 6 * table.fontMetrics().height()


def shown_part(main, widget):
    """How much of `widget` the page's area shows."""
    view = main.page_area.viewport()
    at = QRect(widget.mapTo(view, widget.rect().topLeft()), widget.size())
    seen = at.intersected(view.rect())
    return seen.width() * seen.height() / (at.width() * at.height())


@pytest.mark.parametrize("page", range(len(PHASES)))
def test_tab_from_the_buttons_below_goes_to_what_is_in_sight(qtbot, tmp_path, page):
    main = loaded(qtbot, tmp_path, (640, 420))
    main.stack.setCurrentIndex(page)
    qtbot.wait(20)
    for start, back in ((main.log_button, True), (main.next, False), (main.back, False),
                        (main.next, True)):
        # from the end the page is not showing
        bar = main.page_area.verticalScrollBar()
        bar.setValue(0 if back else bar.maximum())
        start.setEnabled(True)
        start.setFocus()
        for _step in range(12):
            QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier
                           if back else Qt.KeyboardModifier.NoModifier)
            now = QApplication.focusWidget()
            assert now is not main.page_area._area             # a stop with nothing to see
            if main.stack.isAncestorOf(now) and not now.size().isEmpty():     # one tab: no tab bar
                assert shown_part(main, now) > 0.3, (type(now).__name__, now.accessibleName())


def test_the_current_row_of_a_list_is_in_sight_when_tab_comes_to_it(qtbot, tmp_path):
    main = loaded(qtbot, tmp_path, (800, 170))          # less than the list's six rows
    tree = main.mods.tree
    assert tree.height() > main.page_area.viewport().height()
    tree.setCurrentItem(tree.topLevelItem(5))
    main.page_area.to_top()
    main.log_button.setFocus()
    tree.setFocus()
    row = tree.visualRect(tree.currentIndex())
    at = tree.viewport().mapTo(main.page_area.viewport(), row.center())
    assert main.page_area.viewport().rect().contains(at)


def test_coming_back_to_the_window_moves_nothing(qtbot, tmp_path):
    """Qt gives the focus back to its widget: the page jumped to it, and what
    WeiDU will leave out was not in sight any more."""
    main = loaded(qtbot, tmp_path, (640, 420))
    main.stack.setCurrentIndex(4)
    qtbot.wait(20)
    page = main.install
    page.report_button.setEnabled(True)
    main.log_button.setFocus()
    page.report_button.setFocus()
    main.page_area.to_top()
    other = QWidget()
    edit = QLineEdit(other)
    qtbot.addWidget(other)
    other.show()
    other.activateWindow()
    edit.setFocus()
    qtbot.waitUntil(lambda: QApplication.focusWidget() is edit, timeout=2000)
    main.activateWindow()
    qtbot.waitUntil(lambda: QApplication.focusWidget() is page.report_button, timeout=2000)
    assert main.page_area._area.verticalScrollBar().value() == 0
    dialog = QMessageBox(QMessageBox.Icon.Warning, "T", "t", parent=main)
    dialog.open()
    qtbot.waitUntil(lambda: QApplication.focusWidget() is not page.report_button, timeout=2000)
    dialog.close()
    main.activateWindow()                       # as a desktop does
    qtbot.waitUntil(lambda: QApplication.focusWidget() is page.report_button, timeout=2000)
    assert main.page_area._area.verticalScrollBar().value() == 0


def test_a_button_disabled_under_the_focus_moves_nothing(qtbot, tmp_path):
    main = loaded(qtbot, tmp_path, (640, 420))
    main.stack.setCurrentIndex(4)
    qtbot.wait(20)
    main.install.report_button.setEnabled(True)
    bar = main.page_area._area.verticalScrollBar()
    for start in (0, bar.maximum()):            # what comes next is at one end
        bar.setValue(start)
        main.next.setEnabled(True)
        main.next.setFocus()
        main.next.setEnabled(False)             # Next, on the last page
        assert main.page_area.widget().isAncestorOf(QApplication.focusWidget())
        assert bar.value() == start
        main.next.setEnabled(True)
        main.next.setFocus()
        main.next.hide()                        # the same for one that goes away
        assert bar.value() == start
        main.next.show()


@pytest.mark.parametrize("which", ["restore", "start over"])
def test_tab_in_a_dialog_that_scrolls_goes_to_what_is_in_sight(qtbot, tmp_path, which):
    dialog = dialogs(str(tmp_path))[which]
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.resize(560, 300)
    dialog.activateWindow()
    qtbot.wait(20)
    area = dialog.findChild(SteadyScrollArea)
    reached = set()
    for back in (False, True):
        for _step in range(12):
            QTest.keyClick(QApplication.focusWidget() or dialog, Qt.Key.Key_Tab,
                           Qt.KeyboardModifier.ShiftModifier if back
                           else Qt.KeyboardModifier.NoModifier)
            now = QApplication.focusWidget()
            assert now is not area._area
            if area.widget().isAncestorOf(now):
                reached.add(now)
                view = area.viewport()
                at = QRect(now.mapTo(view, now.rect().topLeft()), now.size())
                assert at.intersected(view.rect()).height() > 0.6 * min(at.height(), view.height())
    assert len(reached) > 1


def test_a_page_made_again_scrolls_too(qtbot, tmp_path):
    """After Start over the installation page is a new one."""
    main = window(qtbot, tmp_path, (800, 420))
    main._started_over({"aside": "", "mods": ""})
    assert main.install.view is main.page_area


def test_a_click_moves_nothing(qtbot, tmp_path, monkeypatch):
    main = loaded(qtbot, tmp_path, (800, 330))
    main.page_area.to_top()
    monkeypatch.setattr(QApplication, "mouseButtons", lambda: Qt.MouseButton.LeftButton)
    main.mods.tree.setFocus()
    assert main.page_area.verticalScrollBar().value() == 0


def test_the_area_shows_what_was_asked_once_it_is_laid_out(qtbot, tmp_path):
    """What the install's start changes on the page was not laid out yet when
    the output was asked for: the area stopped short of it."""
    main = window(qtbot, tmp_path, (800, 420))
    main.stack.setCurrentIndex(4)
    qtbot.wait(20)
    page = main.install
    page.needs.setText("\n".join(["a line"] * 60))
    page.view.ensure_laid_out(page.cancel_button, page.output)
    qtbot.wait(30)                      # what was not laid out then is by now
    assert shown_part(main, page.output) > 0.95


# ------------------------------------------------------------------- dialogs
LONG = "\n".join(f"  {n}. a choice the mod describes with a good many words" for n in range(300))
BACKUPS = {name: {"folder": "/games/" + name * 20, "best": 0, "stuck": [], "backups": [
    {"path": f"/b/{n}", "created": "2026-10-24T09:00", "components": 300, "bytes": 1 << 30, "game_dir": "/g",
     "interrupted": False} for n in range(20)]} for name in ("BGEE", "EET")}
STUCK = {name: {**one, "stuck": [{"path": "/b/" + "long name " * 9, "of": ""}] * 8}
         for name, one in BACKUPS.items()}


def dialogs(folder):
    """Every window of the wizard's own, with far more to say than a screen holds."""
    questions = [{"tp2": f"mod{n}/mod{n}.tp2", "number": n, "label": "", "questions": [
        {"key": f"q{n}", "text": "Which one? " * 30, "repeats": False, "conditional": False,
         "beforehand": True, "context": LONG}]} for n in range(30)]
    fixes = [{"kind": "replan", "label": f"fix {n}", "preview": LONG, "ok": True}
             for n in range(60)]
    restore = RestoreDialog(None, folder, RestoreServices(
        games=lambda _p: {name: one["folder"] for name, one in STUCK.items()},
        choices=lambda _g: STUCK, half=lambda _f: ["x"]))
    over = StartOverDialog(None, folder, StartOverServices(look=lambda *_a, **_k: {
        "mods": {"there": True, "problem": "", "bytes": 1 << 40, "path": "/m" * 60, "to": "/n",
                 "others": []},
        "reset": {f"file{n}": "what it is" for n in range(40)}, "blocked": "",
        "installed": {f"/games/{n}": 300 for n in range(30)}}))
    wait_for_loaders()
    QApplication.processEvents()
    return {
        "ask": _Ask(None, LONG, {"question": "Which? " * 200, "choices": LONG.splitlines(),
                                 "components": ["a mod"] * 50}),
        "ask, not recognised": _Ask(None, LONG, None),
        "questionnaire": _Questionnaire(None, questions, {}),
        "fix": FixDialog(None, {"name": "A mod"}, fixes),
        "move": MoveDialog(None, 3, [("A mod " * 40, "a")], 400),
        "restore": restore,
        "start over": over,
        "message": room.hold(QMessageBox(QMessageBox.Icon.Critical, "Failed", LONG)),
        "message of one line": room.hold(
            QMessageBox(QMessageBox.Icon.Critical, "Failed", "word " * 20000)),
        "question with details": qtext.question_box(None, "Install", LONG + "\n\nInstall?", LONG),
    }


def test_no_dialog_is_larger_than_the_screen_and_each_can_be_resized(qtbot, tmp_path):
    screen = room.available()
    for name, dialog in dialogs(str(tmp_path)).items():
        qtbot.addWidget(dialog)
        dialog.show()
        qtbot.wait(50)
        assert dialog.width() <= screen.width() and dialog.height() <= screen.height(), name
        if not isinstance(dialog, QMessageBox):
            dialog.resize(560, 420)
            assert dialog.width() <= 560 and dialog.height() <= 420, name
        dialog.close()


def test_the_restore_opens_on_the_list_of_backups(qtbot, tmp_path):
    """It opened on what the restore changes, out of sight in a small window."""
    dialog = dialogs(str(tmp_path))["restore"]
    qtbot.addWidget(dialog)
    assert dialog.focusWidget() is dialog.pick["BGEE"]


def test_the_buttons_of_a_narrow_dialog_go_on_more_rows(qtbot, tmp_path):
    dialog = dialogs(str(tmp_path))["restore"]
    qtbot.addWidget(dialog)
    font = dialog.font()
    font.setPointSizeF(font.pointSizeF() * 2)
    dialog.setFont(font)
    dialog.forget_button.show()
    dialog.show()
    dialog.resize(560, 420)
    qtbot.wait(20)
    assert dialog.width() == 560
    shown = [b for b in (dialog.plan_button, dialog.restore_button, dialog.forget_button,
                         dialog.cancel_button, dialog.close_button) if b.isVisible()]
    places = [QRect(b.mapTo(dialog, b.rect().topLeft()), b.size()) for b in shown]
    assert len({place.y() for place in places}) > 1
    for n, place in enumerate(places):
        assert dialog.rect().contains(place)
        assert not any(place.intersects(other) for other in places[n + 1:])


def test_the_restores_window_grows_for_the_backups_it_finds(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(room, "available", lambda _w=None: QRect(0, 0, 1600, 1400))
    dialog = dialogs(str(tmp_path))["restore"]
    qtbot.addWidget(dialog)
    assert dialog.height() > 520


def test_a_dialog_grows_for_what_comes_and_stays_as_large_as_it_was_made(qtbot, tmp_path):
    dialog = dialogs(str(tmp_path))["start over"]
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.resize(730, 610)
    dialog._show()
    assert dialog.width() == 730 and dialog.height() >= 610
    grown = StartOverDialog(None, str(tmp_path), StartOverServices(look=lambda *_a, **_k: {}))
    qtbot.addWidget(grown)
    wait_for_loaders()
    QApplication.processEvents()
    before = grown.height()
    grown.what = {**dialog.what, "blocked": ""}
    grown._show()
    assert grown.height() > before


# ---------------------------------------------- a question is never cut
def held(monkeypatch, ask):
    """The box `ask` would show, laid out and in sight, as (box, said below)."""
    seen = []

    def run(box):
        box.show()
        QApplication.processEvents()
        QApplication.processEvents()
        seen.append(box)
        return QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, "exec", run)
    ask()
    return seen[0], seen[0].findChildren(QLabel, "always_seen")


def asked(folder):
    """The questions before what cannot be taken back, as the wizard asks them."""
    restore = RestoreDialog(None, folder, RestoreServices(
        games=lambda _p: {}, choices=lambda _g: {}))
    wait_for_loaders()
    QApplication.processEvents()
    main = MainWindow(folder, load=lambda game, project: [])
    text = ("Bring back to the backup:\n  EET: /games/eet\n  BGEE: /games/bgee\n\n30000 file(s) "
            "come back and 9000 are moved into the backup's folder: every mod installed since "
            "is gone from the game. Saved games are not in the game folder and are not "
            "touched.\n\n5 file(s) cannot come back: the backup only lists them. They are named "
            "in the window; your store's launcher can repair them.\n\nMake sure the game is "
            "closed: this program could not tell. Going on confirms it is.\n\nGo on?")
    return {"restore": (lambda: restore.confirm(text), "Go on?", "gone from the game"),
            "forget": (lambda: restore.confirm(text.replace("Go on?", "Forget it?"), "Forget it"),
                       "Forget it?", "may be incomplete"),
            "stop the restore": (restore.confirm_close, "Stop the restore?", "half restored"),
            "close": (main.confirm_close, "Cancel the install and close?", "half done"),
            "question": (lambda: qtext.question(None, "T", text), "Go on?", ""),
            "details": (lambda: qtext.question_with_details(None, "T", text, LONG), "Go on?", ""),
            "dependents": (lambda: main.mods.ask_dependents(["a"], ["b " * 90] * 20), "", "")}


@pytest.mark.parametrize("screen, bigger", [((911, 485), 1.0), ((960, 500), 1.0), ((640, 420), 1.0),
                                            ((800, 600), 2.0), ((911, 485), 1.5),
                                            ((640, 420), 2.0)])
@pytest.mark.parametrize("which", ["restore", "forget", "stop the restore", "close", "question",
                                   "details", "dependents"])
def test_a_question_keeps_its_warning_and_its_end_in_sight(qtbot, tmp_path, monkeypatch, qapp,
                                                           screen, bigger, which):
    monkeypatch.setattr(room, "available", lambda _w=None: QRect(0, 0, *screen))
    usual = qapp.font()
    font = qapp.font()
    font.setPointSizeF(font.pointSizeF() * bigger)
    qapp.setFont(font)
    try:
        ask, question, warning = asked(str(tmp_path))[which]
        box, below = held(monkeypatch, ask)
        qtbot.addWidget(box)
        assert box.width() <= screen[0] and box.height() <= screen[1]
        if not below:                       # short enough: the box as Qt has it
            label = box.findChild(QLabel, "qt_msgbox_label")
            assert label.isVisible() and question in label.text()     # macOS shows no title
            assert label.height() >= label.heightForWidth(label.width())
            return
        said = " ".join(label.text() for label in below)
        assert warning in said
        area = box.findChild(QPlainTextEdit)
        read_above = room.AT_END in said
        assert question in (area.toPlainText() if read_above else said)
        for label in (*below, *box.buttons()):
            at = QRect(label.mapTo(box, label.rect().topLeft()), label.size())
            assert label.isVisible() and box.rect().contains(at), label.text()
            if isinstance(label, QLabel):
                assert label.height() >= label.heightForWidth(label.width())
        if read_above:                      # it opens there
            assert area.toPlainText().endswith(question)
            assert area.cursorForPosition(area.viewport().rect().bottomRight()).atEnd()
            question = ""
        whole = area.toPlainText() + "\n\n" + question
        assert whole.replace("\n", "").strip().startswith(box.text().replace("\n", "").strip()[:200])
        text = box.text() if read_above else box.text().removesuffix(question)
        assert area.toPlainText().split() == text.split()
        area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
        assert area.cursorForPosition(area.viewport().rect().bottomRight()).atEnd()
    finally:
        qapp.setFont(usual)


def test_what_is_asked_while_an_install_runs_scrolls_too(qtbot, tmp_path, monkeypatch):
    """Short enough for most screens: here on one that is not."""
    monkeypatch.setattr(room, "available", lambda _w=None: QRect(0, 0, 500, 290))
    ask, question, warning = asked(str(tmp_path))["close"]
    box, below = held(monkeypatch, ask)
    qtbot.addWidget(box)
    assert box.height() <= 290 and question in below[-1].text() and warning in below[-2].text()


def test_stopping_a_restore_is_asked_the_same_way(qtbot, tmp_path, monkeypatch):
    """Its text fits every screen tried: what is handed over is looked at."""
    given = []
    monkeypatch.setattr(room, "hold", lambda box, warning="": given.append(warning) or box)
    box, _below = held(monkeypatch, asked(str(tmp_path))["stop the restore"][0])
    qtbot.addWidget(box)
    assert len(given) == 1 and "half restored" in given[0]


@pytest.mark.parametrize("screen, bigger", [((640, 420), 1.0), ((640, 420), 2.0),
                                            ((800, 600), 1.5), ((800, 600), 2.0)])
@pytest.mark.parametrize("words", [10, 120, 400])
@pytest.mark.parametrize("details", ["", LONG])
def test_no_message_is_larger_than_the_screen_whatever_it_asks(
        qtbot, monkeypatch, qapp, screen, bigger, words, details):
    """A question of many lines too, and the details unfolded."""
    monkeypatch.setattr(room, "available", lambda _w=None: QRect(0, 0, *screen))
    usual, font = qapp.font(), qapp.font()
    font.setPointSizeF(font.pointSizeF() * bigger)
    qapp.setFont(font)
    try:
        for before in (0, 30, 45, 60, 80, 300):
            box = QMessageBox(QMessageBox.Icon.Warning, "T", "some " * before + "\n\n"
                              + "word " * words + "?", QMessageBox.StandardButton.Yes
                              | QMessageBox.StandardButton.No)
            qtbot.addWidget(box)
            if details:
                box.setDetailedText(details)
            room.hold(box, "A warning.").show()
            for button in box.buttons():
                if box.buttonRole(button) == QMessageBox.ButtonRole.ActionRole:
                    button.click()
            QApplication.processEvents()
            QApplication.processEvents()
            assert box.width() <= screen[0] and box.height() <= screen[1] - room.FRAME.height()
            box.close()
    finally:
        qapp.setFont(usual)


def test_a_restore_that_cannot_see_the_game_says_so_with_its_question(
        qtbot, tmp_path, monkeypatch):
    from iemod_fetch_gui.restore import WARNINGS
    dialog = RestoreDialog(None, str(tmp_path), RestoreServices(
        games=lambda _p: {}, choices=lambda _g: {}, unseen=lambda: "it cannot be seen"))
    qtbot.addWidget(dialog)
    wait_for_loaders()
    QApplication.processEvents()
    dialog.games = {"EET": "/g"}
    dialog.pick = {"EET": QComboBox()}
    dialog.pick["EET"].addItem("one", "/b")
    dialog.planned = {"steps": [1], "games": {"EET": {"put_back": [], "aside": 0,
                                                      "cannot_restore": []}}}
    given = []
    monkeypatch.setattr(room, "hold", lambda box, warning="": given.append(warning) or box)
    box, _below = held(monkeypatch, dialog.restore)
    qtbot.addWidget(box)
    assert given[0].startswith(WARNINGS["Restore"]) and "game is closed" in given[0]
    # not said with another question after it
    dialog.services = replace(dialog.services, half=lambda _f: ["/g"])
    dialog.offered = {"EET": {"backups": [], "stuck": []}}
    held(monkeypatch, dialog.forget)
    assert given[1] == WARNINGS["Forget it"]


@pytest.mark.parametrize("text, question", [
    ("Replace 3 mod(s) with their newer release?\n\n" + "a line\n" * 90, "Replace 3 mod(s) with"),
    ("a line\n" * 90 + "\n\nLower-case every name now, then install? Only the names change.",
     "Lower-case every name now")])
def test_a_question_that_is_not_the_last_thing_said_is_in_sight(qtbot, text, question):
    box = room.hold(QMessageBox(QMessageBox.Icon.Question, "T", text))
    qtbot.addWidget(box)
    below = box.findChildren(QLabel, "always_seen")
    assert below[-1].text().startswith(question) and below[-1].text().endswith("?")
    assert box.findChild(QPlainTextEdit).toPlainText().split() == text.split()


@pytest.mark.parametrize("bigger", [1.0, 1.5])
@pytest.mark.parametrize("negative", [False, True])
@pytest.mark.parametrize("wide", [440, 478])
def test_more_above_is_said_only_where_the_text_scrolls(qtbot, monkeypatch, qapp, bigger,
                                                        negative, wide):
    """The trial of 4.6.0: said over a list that was all in sight. A box Qt would
    make too high fits once its text is as wide as ours. With a font whose leading is
    negative, as Windows's was in CI, Qt's measure of a text is a pixel short for each
    line; where none is installed that half is the usual font again."""
    from PySide6.QtGui import QFont, QFontDatabase, QFontMetrics
    monkeypatch.setattr(room, "available", lambda _w=None: QRect(0, 0, 1024, 600))
    usual, font = qapp.font(), qapp.font()
    font.setPointSizeF(font.pointSizeF() * bigger)
    if negative:
        font.setFamily(next((family for family in QFontDatabase.families()
                             if QFontMetrics(QFont(family, 9)).leading() < 0), font.family()))
    qapp.setFont(font)
    seen = set()
    try:
        # on two lines where Qt would put it (410), on one as wide as ours (490); at 478
        # only with no scroll bar beside it. In steps of an "i": by whole words the
        # line was too long with some fonts, macOS's among them
        measure, line = QFontMetrics(font).horizontalAdvance, "word"
        while measure(line + " word") <= wide:
            line += " word"
        while measure(line) < wide:
            line += "i"
        assert measure(line) <= 490
        for lines in range(4, 40):
            text = f"{line}\n" * lines + "\nGo on?"
            box = room.hold(QMessageBox(QMessageBox.Icon.Question, "T", text))
            qtbot.addWidget(box)
            box.show()
            QApplication.processEvents()
            QApplication.processEvents()
            below = [label.text() for label in box.findChildren(QLabel, "always_seen")]
            area = box.findChild(QPlainTextEdit)
            if area is not None:
                scrolls = area.verticalScrollBar().maximum() > 0
                assert (room.MORE in below) is scrolls, lines
                assert area.verticalScrollBar().isVisible() is scrolls, lines
                assert area.height() <= room._laid_out(area.toPlainText(), area.width(), box)
                assert box.height() <= 600 - room.FRAME.height()
                seen.add(scrolls)
            box.close()
    finally:
        qapp.setFont(usual)
    assert seen == {True, False}


def test_a_question_too_long_to_stay_below_has_a_bar_to_reach_it(qtbot, monkeypatch):
    """The text alone would fit: with the question put after it, it scrolls."""
    monkeypatch.setattr(room, "available", lambda _w=None: QRect(0, 0, 1024, 600))
    box = room.hold(QMessageBox(QMessageBox.Icon.Question, "T", "Short.\n\n" + "word " * 600 + "?"))
    qtbot.addWidget(box)
    box.show()
    qtbot.wait(20)
    bar = box.findChild(QPlainTextEdit).verticalScrollBar()
    assert room.AT_END in [label.text() for label in box.findChildren(QLabel, "always_seen")]
    assert bar.maximum() > 0 and bar.isVisible()


def test_a_text_is_measured_as_the_area_shows_it(qtbot):
    """In the message's font, and at its width: a hidden area has neither."""
    from PySide6.QtWidgets import QVBoxLayout
    box = QMessageBox()
    qtbot.addWidget(box)
    font = box.font()
    font.setPointSizeF(font.pointSizeF() * 2)
    box.setFont(font)
    text = "word " * 300
    high = room._laid_out(text, 400, box)
    for less, scrolls in ((0, False), (box.fontMetrics().height() + 1, True)):
        window = QWidget()
        qtbot.addWidget(window)
        area = QPlainTextEdit(text)
        area.setFont(font)
        area.setFixedSize(400, high - less)
        QVBoxLayout(window).addWidget(area)
        window.show()
        QApplication.processEvents()
        assert (area.verticalScrollBar().maximum() > 0) is scrolls
        if not scrolls:                 # and no higher than that
            text_high = area.document().documentLayout().blockBoundingRect(
                area.document().begin()).height()
            assert area.viewport().height() == math.ceil(
                text_high + 2 * area.document().documentMargin())


def test_one_line_of_many_screens_does_not_hold_the_window(qtbot):
    box = QMessageBox(QMessageBox.Icon.Critical, "T", "word " * 200000)
    qtbot.addWidget(box)
    began = time.monotonic()
    assert room._question(box)[1] == "" and time.monotonic() - began < 1


def test_a_short_message_is_qts_own(qtbot):
    box = room.hold(QMessageBox(QMessageBox.Icon.Critical, "Failed", "No such file"))
    qtbot.addWidget(box)
    assert not box.findChildren(QLabel, "always_seen")


def test_a_long_message_is_logged_whole(qtbot):
    from iemod_fetch_gui.windowlog import shown
    box = room.hold(QMessageBox(QMessageBox.Icon.Critical, "Failed", LONG))
    qtbot.addWidget(box)
    assert box.findChildren(QLabel, "always_seen")
    assert "299. a choice the mod describes" in shown(box)


@pytest.mark.parametrize("which", ["filter", "backup", "where", "row"])
def test_the_wheel_changes_no_choice_that_was_not_reached(qtbot, tmp_path, which):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    if which == "filter":
        holder = loaded(qtbot, tmp_path)
        box = holder.mods.filter
    elif which == "backup":
        holder = dialogs(str(tmp_path))["restore"]
        qtbot.waitUntil(lambda: bool(holder.pick), timeout=5000)
        box = holder.pick["EET"]
    else:
        holder = MoveDialog(None, 1, [("a", "a"), ("b", "b"), ("c", "c")], 3)
        box = holder.kind if which == "where" else holder.row
    qtbot.addWidget(holder)
    before, where = box.currentIndex(), QPointF(box.rect().center())
    box.clearFocus()
    QApplication.sendEvent(box, QWheelEvent(
        where, box.mapToGlobal(where), QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
    assert box.currentIndex() == before


def test_the_place_is_kept_beside_the_log_with_no_path_in_it(qtbot, tmp_path):
    main = window(qtbot, tmp_path)
    room.keep_place(main)
    with open(os.path.join(api.log_folder(), room.WINDOW_FILE), encoding="utf-8") as fh:
        text = fh.read()
    assert set(re.findall(r"^(\w+) =", text, re.MULTILINE)) == {"geometry", "width", "height", "maximized"}
    assert tmp_path.name not in text


def test_the_details_of_a_question_are_read_with_the_keyboard(qtbot):
    """Qt gives them no focus: a list longer than its area was the mouse's alone."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QTextEdit
    box = qtext.question_box(None, "T", "Go on?", "\n".join(f"line {n}" for n in range(200)))
    qtbot.addWidget(box)
    box.show()
    show = next(b for b in box.buttons() if b.text().startswith("Show"))
    show.click()
    QApplication.processEvents()
    area = box.findChild(QTextEdit)
    assert area.isVisible() and area.accessibleName() == "Details"
    assert box.defaultButton() is box.button(QMessageBox.StandardButton.No)
    for _press in range(6):
        if box.focusWidget() is area:
            break
        QTest.keyClick(box.focusWidget() or box, Qt.Key.Key_Tab)
    assert box.focusWidget() is area
    QTest.keyClick(area, Qt.Key.Key_End)
    assert area.verticalScrollBar().value() == area.verticalScrollBar().maximum() > 0
    QTest.keyClick(area, Qt.Key.Key_Tab)
    assert box.focusWidget() is not area            # and Tab goes on
