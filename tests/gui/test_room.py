"""
The wizard's windows and the screen: how small they get, what they remember,
and that none is larger than the screen. Real screens are played by Qt's
offscreen platform in a program of its own (room_child.py).
"""
import json
import os
import subprocess
import sys

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QRect, QSize, Qt  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402

from iemod_fetch import api  # noqa: E402
from iemod_fetch_gui import room  # noqa: E402
from iemod_fetch_gui.pages.install import _Ask, _Questionnaire  # noqa: E402
from iemod_fetch_gui.pages.order import FixDialog, MoveDialog  # noqa: E402
from iemod_fetch_gui.restore import RestoreDialog  # noqa: E402
from iemod_fetch_gui.startover import StartOverDialog  # noqa: E402
from iemod_fetch_gui.window import PHASES, MainWindow  # noqa: E402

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
            if size == (960, 640):          # the least a page needs, not what it would like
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


def test_a_place_that_cannot_be_read_or_kept_is_no_error(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    (state / room.WINDOW_FILE).write_bytes(b"[General]\ngeometry=@ByteArray(nonsense)\n")
    assert child(tmp_path)["size"] == [1280, 720]
    (state / room.WINDOW_FILE).unlink()
    (state / room.WINDOW_FILE).mkdir()
    assert child(tmp_path)["size"] == [1280, 720]


# ------------------------------------------------------------------- dialogs
LONG = "\n".join(f"  {n}. a choice the mod describes with a good many words" for n in range(300))


def dialogs(folder):
    """Every window of the wizard's own, with far more to say than a screen holds."""
    questions = [{"tp2": f"mod{n}/mod{n}.tp2", "number": n, "label": "", "questions": [
        {"key": f"q{n}", "text": "Which one? " * 30, "repeats": False, "conditional": False,
         "beforehand": True, "context": LONG}]} for n in range(30)]
    fixes = [{"kind": "replan", "label": f"fix {n}", "preview": LONG, "ok": True}
             for n in range(60)]
    return {
        "ask": _Ask(None, LONG, {"question": "Which? " * 200, "choices": LONG.splitlines(),
                                 "components": ["a mod"] * 50}),
        "ask, not recognised": _Ask(None, LONG, None),
        "questionnaire": _Questionnaire(None, questions, {}),
        "fix": FixDialog(None, {"name": "A mod"}, fixes),
        "move": MoveDialog(None, 3, [("A mod " * 40, "a")], 400),
        "restore": RestoreDialog(None, folder),
        "start over": StartOverDialog(None, folder),
        "message": room.fit_box(QMessageBox(QMessageBox.Icon.Critical, "Failed", LONG)),
        "message of one line": room.fit_box(
            QMessageBox(QMessageBox.Icon.Critical, "Failed", "word " * 20000)),
    }


def test_no_dialog_is_larger_than_the_screen_and_each_can_be_resized(qtbot, tmp_path):
    screen = room.available()
    for name, dialog in dialogs(str(tmp_path)).items():
        qtbot.addWidget(dialog)
        dialog.show()
        qtbot.wait(20)
        assert dialog.width() <= screen.width() and dialog.height() <= screen.height(), name
        if not isinstance(dialog, QMessageBox):
            dialog.resize(560, 420)
            assert dialog.width() <= 560 and dialog.height() <= 420, name
        dialog.close()


def test_a_message_too_long_is_all_in_its_details(qtbot):
    box = room.fit_box(QMessageBox(QMessageBox.Icon.Critical, "Failed", LONG))
    qtbot.addWidget(box)
    assert box.text().startswith(LONG.splitlines()[0]) and box.text().endswith("\n...")
    assert box.detailedText() == LONG
    short = room.fit_box(QMessageBox(QMessageBox.Icon.Critical, "Failed", "No such file"))
    qtbot.addWidget(short)
    assert (short.text(), short.detailedText()) == ("No such file", "")


def test_the_place_is_kept_beside_the_log_with_no_path_in_it(qtbot, tmp_path):
    main = window(qtbot, tmp_path)
    room.keep_place(main)
    with open(os.path.join(api.log_folder(), room.WINDOW_FILE), encoding="utf-8") as fh:
        text = fh.read()
    assert "geometry" in text and tmp_path.name not in text
    assert main.windowState() == Qt.WindowState.WindowNoState
