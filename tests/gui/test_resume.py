"""
A project with choices in it, opened by another version (ADR-0098): asked once
what to do, over the real api; and the line on the first page that says what was
chosen before, with "Start over..." beside it.
"""
import os
import subprocess
import sys
import threading

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402

from iemod_fetch import __version__, api, lastuse  # noqa: E402
from iemod_fetch_gui.resume import ResumeServices  # noqa: E402
from iemod_fetch_gui.window import MainWindow  # noqa: E402
from gui.test_startover import MODS, UB, click, nothing_running, opened, project  # noqa: E402, F401


def made(qtbot, folder, **services):
    window = MainWindow(str(folder), load=lambda _game, _project: MODS,
                        check=lambda *_a: {"findings": [], "stale": [], "rules_checked": 0,
                                           "planned": True, "problem": None},
                        resume=ResumeServices(**services))
    qtbot.addWidget(window)
    window.show()
    window.ask_resume()
    return window


def begun(qtbot, window, button):
    button.click()
    qtbot.waitUntil(lambda: window.asking is None or not window.asking.working(), timeout=10000)


def asks(window):
    return window.asking is not None and window.asking.isVisible()


def test_another_version_asks_once_and_enter_goes_on(qtbot, project):  # noqa: F811
    folder, game = project
    before = {name: (folder / name).read_bytes() for name in (api.SELECTION_FILE, api.PROJECT_FILE)}
    window = made(qtbot, folder)
    assert asks(window)
    said = window.asking.what.text()
    assert "an earlier version" in said and __version__ in said and str(game) in said
    assert "1 mod(s), 1 component(s)" in said and "Choices from 20" in said
    # the game has a mod: what to do of it, and the button for it
    assert "restore its backup first" in window.asking.changes.text()
    assert window.asking.restore_button.isVisibleTo(window.asking)
    assert window.asking.go_on.isDefault()
    qtbot.keyClick(window.asking, Qt.Key.Key_Return)
    assert not asks(window) and window.current == 0
    assert {name: (folder / name).read_bytes() for name in before} == before
    assert not asks(made(qtbot, folder))                            # the same version: no more


def test_the_first_page_says_what_was_chosen_with_start_over_beside(qtbot, project):  # noqa: F811
    folder, _game = project
    api.project_used(str(folder))
    window = made(qtbot, folder)
    assert not asks(window) and window.game.before.isVisibleTo(window.game)
    assert "1 mod(s), 1 component(s)" in window.game.before_text.text()
    click(qtbot, window.game.over_button)
    assert window.starting is not None
    qtbot.waitUntil(lambda: not window.starting.working(), timeout=10000)


def test_a_new_installation_with_the_same_folders(qtbot, project):  # noqa: F811
    folder, game = project
    window = made(qtbot, folder)
    begun(qtbot, window, window.asking.same)
    assert not asks(window) and not (folder / api.SELECTION_FILE).exists()
    aside, = [name for name in os.listdir(folder) if name.startswith("before-start-over-")]
    assert (folder / aside / api.SELECTION_FILE).is_file() and aside in window.status.text()
    assert window.game.bg2ee.path() == str(game) and not window.game.before.isVisibleTo(window.game)
    assert (folder / "Mods/ub/setup-ub.tp2").is_file() and (folder / "preset.json").is_file()
    assert lastuse.load(str(folder))["version"] == __version__
    with qtbot.waitSignal(window.mods.loaded, timeout=10000):
        click(qtbot, window.next)
    assert window.mods.chosen() == []


def test_a_new_installation_with_other_folders(qtbot, project):  # noqa: F811
    folder, game = project
    window = made(qtbot, folder)
    begun(qtbot, window, window.asking.other)
    assert window.game.bg2ee.path() is None and window.game.game() == "BG2EE"
    assert not window.next.isEnabled() and game.is_dir()
    assert api.load_project(str(folder))["bg2ee_dir"] is None


def test_closed_it_goes_on_for_now_and_asks_again(qtbot, project):  # noqa: F811
    folder, _game = project
    window = made(qtbot, folder)
    qtbot.keyClick(window.asking, Qt.Key.Key_Escape)
    assert not asks(window) and (folder / api.SELECTION_FILE).is_file()
    assert asks(made(qtbot, folder))


def test_a_new_project_is_not_asked_about(qtbot, tmp_path):
    window = made(qtbot, tmp_path)
    assert not asks(window) and not window.game.before.isVisibleTo(window.game)
    assert os.listdir(tmp_path) == []


def test_what_changed_and_what_stopped_is_said(qtbot, project):  # noqa: F811
    def look(folder):
        return {**api.project_look(folder), "version": "4.5.0", "missing": ["BG2EE"],
                "patches": [["BG2EE", "2.6", "2.7"]], "unfinished": [3, 9]}
    window = made(qtbot, project[0], look=look)
    said = window.asking.changes.text()
    assert "version 4.5.0" in window.asking.what.text()
    assert "is not there" in said and "at patch 2.6, and is at 2.7 now" in said
    assert "mods were chosen, and any earlier backup was made, for 2.6" in said
    assert "3 of 9" in said and "Continue, and resume it" in said
    first = window.game.before_text.text()
    assert "2.7 now" in first and "go to the installation page to resume it" in first
    assert "Continue" not in first                          # there is no such button there


@pytest.mark.parametrize("more", [{"hold": lambda _f: None},
                                  {"look": lambda f: {**api.project_look(f), "at_work": "weidu"}}])
def test_no_new_start_under_another_window_or_an_install(qtbot, project, monkeypatch, more):  # noqa: F811
    said = []
    monkeypatch.setattr("iemod_fetch_gui.text.information", lambda _p, _t, text: said.append(text))
    window = made(qtbot, project[0], **more)
    assert window.asking.go_on.isEnabled() and window.asking.status.text()
    assert not window.asking.same.isEnabled() and not window.asking.other.isEnabled()
    assert window.asking.again.isActive()
    window.asking.go_on.click()
    if "hold" in more:
        window.open_start_over()
        assert window.starting is None and "Another window" in said[0]


def test_a_start_that_fails_is_said_and_nothing_changed(qtbot, project):  # noqa: F811
    def fails(*_args, **_more):
        raise api.ConfigError("nothing changed: in use")
    window = made(qtbot, project[0], begin=fails)
    begun(qtbot, window, window.asking.same)
    qtbot.waitUntil(lambda: bool(window.asking.status.text()), timeout=5000)
    assert asks(window) and "in use" in window.asking.status.text()
    assert (project[0] / api.SELECTION_FILE).is_file() and window.asking.go_on.isEnabled()


def test_a_look_that_fails_does_not_stop_the_start(qtbot, project):  # noqa: F811
    def fails(_folder):
        raise OSError("gone")
    window = made(qtbot, project[0], look=fails)
    assert not asks(window) and window.isVisible()


def test_a_folder_that_is_read_only_is_asked_again(qtbot, project):  # noqa: F811
    def refused(_folder, **_more):
        raise PermissionError("read-only")
    window = made(qtbot, project[0], used=refused)
    window.asking.go_on.click()
    assert not asks(window) and asks(made(qtbot, project[0]))


def test_coming_back_to_the_first_page_it_is_said_again(qtbot, project):  # noqa: F811
    folder, _game = project
    window = made(qtbot, folder)
    begun(qtbot, window, window.asking.same)
    with qtbot.waitSignal(window.mods.loaded, timeout=10000):
        click(qtbot, window.next)
    window.mods.items[UB].setCheckState(0, Qt.CheckState.Checked)
    window.mods.save()
    click(qtbot, window.back)
    assert "1 mod(s)" in window.game.before_text.text() and window.game.before.isVisibleTo(window.game)


def test_start_over_has_a_box_for_the_folders_off(qtbot, project):  # noqa: F811
    folder, game = project
    api.project_used(str(folder))
    window = made(qtbot, folder)
    dialog = opened(qtbot, window)
    assert not dialog.games_too.isChecked() and "the game folders and the languages" in dialog.text.toPlainText()
    dialog.games_too.setChecked(True)
    text = dialog.text.toPlainText()
    assert "Forgotten: the game folders" in text and "the game folders and the languages" not in text
    dialog.start_button.click()
    qtbot.waitUntil(lambda: window.starting is None, timeout=10000)
    assert window.game.bg2ee.path() is None and game.is_dir()


@pytest.mark.parametrize("screen, bigger", [((640, 420), 1.0), ((800, 600), 1.5), ((1366, 768), 1.0)])
def test_the_question_fits_the_screen_with_its_buttons_in_sight(
        qtbot, project, monkeypatch, qapp, screen, bigger):  # noqa: F811
    from PySide6.QtCore import QRect

    from iemod_fetch_gui import room
    monkeypatch.setattr(room, "available", lambda _w=None: QRect(0, 0, *screen))
    usual, font = qapp.font(), qapp.font()
    font.setPointSizeF(font.pointSizeF() * bigger)
    qapp.setFont(font)
    try:
        dialog = made(qtbot, project[0], hold=lambda _f: None).asking
        qtbot.wait(50)
    finally:
        qapp.setFont(usual)
    assert dialog.width() <= screen[0] and dialog.height() <= screen[1]
    for button in (dialog.go_on, dialog.same, dialog.other):
        assert dialog.rect().contains(button.rect().translated(
            button.mapTo(dialog, button.rect().topLeft())))
    # why two of them are off is seen without scrolling, and no room is left empty
    top = dialog.status.mapTo(dialog.area.viewport(), dialog.status.rect().topLeft()).y()
    assert "Another window" in dialog.status.text() and top >= 0
    assert top + dialog.status.fontMetrics().height() <= dialog.area.viewport().height()
    if screen[0] > 1000:
        assert dialog.area.verticalScrollBar().maximum() == 0
        assert dialog.area.viewport().height() - dialog.inside.layout().totalHeightForWidth(
            dialog.inside.width()) <= 8


# -------------------------------------------------------- the review of ADR-0098
def words(dialog):
    from PySide6.QtWidgets import QLabel
    return " ".join(label.text() for label in dialog.findChildren(QLabel) if label.isVisibleTo(dialog))


def test_it_asks_and_says_what_each_way_does(qtbot, project):  # noqa: F811
    said = words(made(qtbot, project[0]).asking)
    assert "What do you want to do?" in said and "Nothing changes: the mods" in said
    assert said.count("stay.") == 2 and "The games themselves" in said and "Nothing is deleted" in said


def test_the_games_are_restored_from_the_question(qtbot, project):  # noqa: F811
    window = made(qtbot, project[0])
    window.asking.restore_button.click()
    assert window.restoring is not None and window.restoring.parent() is window.asking
    (project[1] / "WeiDU.log").unlink()                     # as after the restore
    window.restoring.close()
    qtbot.waitUntil(lambda: window.restoring is None, timeout=10000)
    assert "installed" not in window.game.before_text.text()        # the first page too
    qtbot.waitUntil(lambda: "installed" not in window.asking.changes.text(), timeout=5000)
    assert not window.asking.restore_button.isVisibleTo(window.asking)


def test_a_restore_that_stopped_is_said_and_keeps_the_folders(qtbot, project):  # noqa: F811
    def look(folder):
        return {**api.project_look(folder), "half_restored": ["BG2EE"]}
    window = made(qtbot, project[0], look=look)
    assert "stopped half-way" in window.asking.changes.text()
    assert window.asking.same.isEnabled() and not window.asking.other.isEnabled()
    assert window.asking.restore_button.isVisibleTo(window.asking)
    assert "stopped half-way" in window.game.before_text.text()


def test_start_over_says_it_too(qtbot, project, monkeypatch):  # noqa: F811
    api.project_used(str(project[0]))
    window = made(qtbot, project[0])
    dialog = opened(qtbot, window)
    assert "before or after" in dialog.modded.text()
    dialog.games_too.setChecked(True)
    assert "backup first" in dialog.modded.text() and "before or after" not in dialog.modded.text()
    dialog.what["half_restored"] = ["BG2EE"]
    dialog._show()
    assert not dialog.games_too.isEnabled() and not dialog.games_too.isChecked()
    assert "stopped half-way" in dialog.modded.text() and "before or after" in dialog.modded.text()


def test_the_window_answers_while_it_begins_again(qtbot, project):  # noqa: F811
    release, where = threading.Event(), []

    def begin(folder, **more):
        where.append((threading.current_thread() is threading.main_thread(), more))
        release.wait(10)
        return api.start_over(folder, **more)
    window = made(qtbot, project[0], begin=begin)
    window.install.given.update(weidu="/tools/weidu", mod_installer="/tools/mi")
    window.asking.programs = window.install.programs()
    window.asking.same.click()
    qtbot.waitUntil(lambda: bool(where), timeout=5000)
    assert where[0][0] is False and not window.asking.go_on.isEnabled()
    qtbot.keyClick(window.asking, Qt.Key.Key_Escape)
    assert asks(window)                                     # not left half done
    release.set()
    qtbot.waitUntil(lambda: window.asking is None, timeout=10000)
    assert where[0][1] == {"programs": {"WeiDU": "/tools/weidu", "mod_installer": "/tools/mi"},
                           "forget_games": False}


def test_nothing_is_looked_at_while_it_begins_again(qtbot, project, monkeypatch):  # noqa: F811
    from iemod_fetch_gui import resume
    monkeypatch.setattr(resume, "LOOK_AGAIN_MS", 20)
    release, looks, slow = threading.Event(), [], threading.Event()

    def look(folder):
        looks.append(1)
        if len(looks) == 2:                                 # asked before, answers during
            slow.wait(10)
            return {**api.project_look(folder), "mods": 987654}
        return api.project_look(folder)

    def begin(folder, **more):
        release.wait(10)
        return api.start_over(folder, **more)
    window = made(qtbot, project[0], look=look, begin=begin)
    dialog = window.asking
    dialog.look()
    qtbot.waitUntil(lambda: len(looks) == 2, timeout=5000)
    dialog.same.click()
    slow.set()
    qtbot.waitUntil(lambda: dialog._looking is None, timeout=5000)
    dialog.look()
    qtbot.wait(100)
    assert len(looks) == 2 and "987654" not in dialog.what.text() and not dialog.go_on.isEnabled()
    release.set()
    qtbot.waitUntil(lambda: window.asking is None, timeout=10000)


@pytest.mark.parametrize("by_player", [True, False])
def test_taken_out_on_a_later_page_is_a_choice_unless_the_program_did_it(
        qtbot, project, monkeypatch, by_player):  # noqa: F811
    folder, _game = project
    api.project_used(str(folder))
    lastuse.save(str(folder), __version__, {"BG2EE": "2.6"})
    monkeypatch.setattr(api, "_patch", lambda _path: "2.7")
    window = made(qtbot, folder)
    with qtbot.waitSignal(window.mods.loaded, timeout=10000):
        click(qtbot, window.next)
    window._leave_out([UB], chosen=by_player)
    assert lastuse.load(str(folder))["patches"] == {"BG2EE": "2.7" if by_player else "2.6"}


def test_where_forgotten_folders_are_is_said(qtbot, project):  # noqa: F811
    window = made(qtbot, project[0])
    begun(qtbot, window, window.asking.other)
    said = window.game.before_text.text()
    kept = next(project[0].glob("before-start-over-*")) / api.PROJECT_FILE
    assert "No game folder is set" in said and str(kept) in said


def test_the_programs_are_handed_over(qtbot, project):  # noqa: F811
    window = made(qtbot, project[0])
    window.asking.close()
    window.install.given["weidu"] = "/tools/weidu"
    window.ask_resume()
    assert window.asking.programs == {"WeiDU": "/tools/weidu"}


def test_once_the_other_window_is_closed_it_can_begin_again(qtbot, project, monkeypatch):  # noqa: F811
    from iemod_fetch_gui import resume
    monkeypatch.setattr(resume, "LOOK_AGAIN_MS", 50)
    there, threads, shown = [True], [], []

    def look(folder):
        threads.append(threading.current_thread() is threading.main_thread())
        return api.project_look(folder)
    window = made(qtbot, project[0], look=look, hold=lambda _f: None if there[0] else object())
    assert not window.asking.same.isEnabled()
    monkeypatch.setattr(window.asking, "_fit", lambda: shown.append(1))
    qtbot.waitUntil(lambda: len(threads) > 5, timeout=5000)
    assert not any(threads[2:]) and not shown       # apart, and the window keeps its size
    there[0] = False
    qtbot.waitUntil(window.asking.same.isEnabled, timeout=5000)
    assert window.asking.other.isEnabled() and not window.asking.again.isActive()


def test_next_writes_the_version_down(qtbot, project):  # noqa: F811
    folder, _game = project
    window = made(qtbot, folder)
    qtbot.keyClick(window.asking, Qt.Key.Key_Escape)
    assert lastuse.load(str(folder))["version"] is None
    with qtbot.waitSignal(window.mods.loaded, timeout=10000):
        click(qtbot, window.next)
    assert lastuse.load(str(folder))["version"] == __version__


def test_a_patch_is_said_until_the_mods_are_chosen_again(qtbot, project, monkeypatch):  # noqa: F811
    folder, _game = project
    lastuse.save(str(folder), "4.6.0", {"BG2EE": "2.6"})
    monkeypatch.setattr(api, "_patch", lambda _path: "2.7")
    for _time in range(2):                                  # not once only
        window = made(qtbot, folder)
        if asks(window):
            window.asking.go_on.click()
        assert "patch 2.6" in window.game.before_text.text()
    with qtbot.waitSignal(window.mods.loaded, timeout=10000):
        click(qtbot, window.next)
    click(qtbot, window.next)                               # the same choice as before
    assert lastuse.load(str(folder))["patches"] == {"BG2EE": "2.6"}
    click(qtbot, window.back)
    window.mods.items[UB].setCheckState(0, Qt.CheckState.Unchecked)
    window.mods.save()
    window.mods.items[UB].setCheckState(0, Qt.CheckState.Checked)
    click(qtbot, window.next)
    assert lastuse.load(str(folder))["patches"] == {"BG2EE": "2.7"}


def test_a_preset_cannot_take_the_name_of_the_state(qtbot, project, monkeypatch):  # noqa: F811
    said = []
    monkeypatch.setattr("iemod_fetch_gui.text.critical", lambda _p, _t, text: said.append(text))
    monkeypatch.setattr("iemod_fetch_gui.text.choose_save",
                        lambda *_a: str(project[0] / api.WIZARD_STATE_FILE))
    window = made(qtbot, project[0])
    window.asking.go_on.click()
    with qtbot.waitSignal(window.mods.loaded, timeout=10000):
        click(qtbot, window.next)
    window.mods._save_preset()
    assert "the project's own file" in said[0]


ASKED = """
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from iemod_fetch_gui import app
qt = QApplication([])
def look():
    window = next(w for w in qt.topLevelWidgets() if type(w).__name__ == "MainWindow")
    print("asked" if window.asking is not None and window.asking.isVisible() else "not asked", flush=True)
    window.close()
    qt.quit()
if "--check" not in sys.argv:       # it ends by itself: a slow start is longer than any wait here
    QTimer.singleShot(0, look)      # in the event loop, so after the program has asked
sys.exit(app.main(sys.argv[1:]))
"""


@pytest.mark.parametrize("more, said", [((), "asked"), (("--check",), "ok")])
def test_the_program_itself_asks_but_not_to_check_a_build(project, tmp_path, more, said):  # noqa: F811
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": os.pathsep.join(
                       (os.environ["PYTHONPATH"], root)),
           "IEMOD_FETCH_LOG_DIR": str(tmp_path / "state")}
    done = subprocess.run([sys.executable, "-c", ASKED, "--project", str(project[0]), *more], env=env,
                          capture_output=True, text=True, timeout=60, check=False)
    assert done.stdout.split() == said.split(), done.stderr
    assert (tmp_path / "state" / "open").exists() is (not more)     # looked at only when it asks
