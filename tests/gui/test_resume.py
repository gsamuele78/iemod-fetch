"""
A project with choices in it, opened by another version (ADR-0098): asked once
what to do, over the real api; and the line on the first page that says what was
chosen before, with "Start over..." beside it.
"""
import os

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
    assert "Components are installed in" in window.asking.changes.text()     # the game has a mod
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
    window.asking.same.click()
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
    window.asking.other.click()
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
    assert "3 of 9" in said and "Continue to resume" in said
    assert "2.7 now" in window.game.before_text.text()


@pytest.mark.parametrize("more", [{"hold": lambda _f: None},
                                  {"look": lambda f: {**api.project_look(f), "at_work": "weidu"}}])
def test_no_new_start_under_another_window_or_an_install(qtbot, project, monkeypatch, more):  # noqa: F811
    said = []
    monkeypatch.setattr("iemod_fetch_gui.text.information", lambda _p, _t, text: said.append(text))
    window = made(qtbot, project[0], **more)
    assert window.asking.go_on.isEnabled() and window.asking.status.text()
    assert not window.asking.same.isEnabled() and not window.asking.other.isEnabled()
    window.asking.go_on.click()
    if "hold" in more:
        window.open_start_over()
        assert window.starting is None and "Another window" in said[0]


def test_a_start_that_fails_is_said_and_nothing_changed(qtbot, project):  # noqa: F811
    def fails(*_args, **_more):
        raise api.ConfigError("nothing changed: in use")
    window = made(qtbot, project[0], begin=fails)
    window.asking.same.click()
    assert asks(window) and "in use" in window.asking.status.text()
    assert (project[0] / api.SELECTION_FILE).is_file() and window.asking.go_on.isEnabled()


def test_a_look_that_fails_does_not_stop_the_start(qtbot, project):  # noqa: F811
    def fails(_folder):
        raise OSError("gone")
    window = made(qtbot, project[0], look=fails)
    assert not asks(window) and window.isVisible()


def test_a_folder_that_is_read_only_is_asked_again(qtbot, project):  # noqa: F811
    def refused(_folder):
        raise PermissionError("read-only")
    window = made(qtbot, project[0], used=refused)
    window.asking.go_on.click()
    assert not asks(window) and asks(made(qtbot, project[0]))


def test_coming_back_to_the_first_page_it_is_said_again(qtbot, project):  # noqa: F811
    folder, _game = project
    window = made(qtbot, folder)
    window.asking.same.click()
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


@pytest.mark.parametrize("screen", [(640, 420), (1366, 768)])
def test_the_question_fits_the_screen_with_its_buttons_in_sight(
        qtbot, project, monkeypatch, screen):  # noqa: F811
    from PySide6.QtCore import QRect

    from iemod_fetch_gui import room
    monkeypatch.setattr(room, "available", lambda _w=None: QRect(0, 0, *screen))
    dialog = made(qtbot, project[0]).asking
    qtbot.wait(50)
    assert dialog.width() <= screen[0] and dialog.height() <= screen[1]
    for button in (dialog.go_on, dialog.same, dialog.other):
        assert dialog.rect().contains(button.rect().translated(
            button.mapTo(dialog, button.rect().topLeft())))
