"""
"Start over..." (ADR-0078) as a player meets it, over the real api: what stays
and what goes is named before anything, Cancel is the default, the downloaded
mods are left unless ticked, a game with mods is said and can be restored from
the same window, and the wizard is then at its first page with nothing chosen.
"""
import os
import threading
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402

from iemod_fetch import api, backup, gamelock  # noqa: E402
from iemod_fetch_gui.startover import StartOverServices  # noqa: E402
from iemod_fetch_gui.window import MainWindow  # noqa: E402
from test_backup import install, write  # noqa: E402
from test_project import bg2ee  # noqa: E402

MODS = [{"key": "ub", "name": "ub", "games": ["BG2EE"], "categories": ["Core"], "status": [],
         "advisories": [], "tp2s": [{"tp2": "ub/setup-ub.tp2", "origin": "krion64", "key": "ub",
                                     "components": [{"number": 0, "name": "UB", "subgroup": "",
                                                     "exclusive": "", "groups": [], "requires": [],
                                                     "forced": False}]}]}]
UB = ("ub/setup-ub.tp2", 0)


@pytest.fixture(autouse=True)
def nothing_running(monkeypatch):
    monkeypatch.setattr(gamelock, "running_executables", list)
    monkeypatch.setattr(gamelock, "sandbox", lambda: None)


@pytest.fixture
def project(tmp_path):
    folder = Path(bg2ee(tmp_path))                               # one the first page takes
    backup.create(str(folder), api.backups_dir(str(folder)), name="clean")
    write(folder / "movies" / "intro.wbm", b"movie")
    install(folder)                                              # the game has a mod in it
    made = tmp_path / "project"
    api.save_project(str(made), "BG2EE", None, str(folder), ["en_US"])
    api.save_selection(str(made), "BG2EE", [UB], {UB: "UB"})
    for name in ("install-answers.json", "install-plan/WeiDU.log", "preset.json",
                 "Mods/ub/setup-ub.tp2"):
        (made / name).parent.mkdir(parents=True, exist_ok=True)
        (made / name).write_text("{}")
    return made, folder


@pytest.fixture
def window(qtbot, project):
    made = MainWindow(str(project[0]), load=lambda game, project: MODS,
                      check=lambda *_a: {"findings": [], "stale": [], "rules_checked": 0,
                                         "planned": True, "problem": None})
    qtbot.addWidget(made)
    made.show()
    return made


def click(qtbot, button):
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)


def opened(qtbot, window):
    window.over_action.trigger()
    qtbot.waitUntil(lambda: not window.starting.working(), timeout=10000)
    return window.starting


def closed(qtbot, window):
    qtbot.waitUntil(lambda: window.starting is None, timeout=10000)


def chosen_again(qtbot, window):
    with qtbot.waitSignal(window.mods.loaded, timeout=10000):
        click(qtbot, window.next)
    return window.mods.chosen()


def test_it_says_what_stays_and_what_goes_and_cancel_is_the_default(qtbot, window, project):
    dialog = opened(qtbot, window)
    stays, goes = dialog.text.toPlainText().split("Moved into")
    for kept in ("game folders and the languages", "WeiDU and mod_installer", "backups",
                 "presets", "downloaded mods"):
        assert kept in stays
    for gone in ("selection.json", "install-answers.json", "install-plan"):
        assert gone in goes
    assert "install-order.txt" not in goes                       # there is none
    assert dialog.cancel_button.isDefault() and not dialog.mods_too.isChecked()
    qtbot.keyClick(dialog, Qt.Key.Key_Return)
    closed(qtbot, window)
    assert (project[0] / "selection.json").is_file()


def test_the_wizard_is_at_its_first_page_with_nothing_chosen(qtbot, window, project):
    made, folder = project
    assert chosen_again(qtbot, window) == [UB]                   # what the project had
    window.install.given["weidu"] = "/my/weidu"
    dialog = opened(qtbot, window)
    click(qtbot, dialog.start_button)
    closed(qtbot, window)
    assert window.current == 0 and window.isVisible()
    assert "Started over. What there was is in" in window.status.text()
    assert window.game.game() == "BG2EE" and window.game.bg2ee.edit.text() == str(folder)
    assert window.install.given["weidu"] == "/my/weidu"
    assert (made / "Mods" / "ub").is_dir() and (made / "preset.json").is_file()
    assert not (made / "selection.json").exists() and not (made / "install-plan").exists()
    aside, = made.glob("before-start-over-*")
    assert (aside / "selection.json").is_file() and (aside / "install-plan" / "WeiDU.log").is_file()
    assert chosen_again(qtbot, window) == []
    assert window.stack.count() == 5                             # the old pages are gone


def test_the_mods_go_too_when_ticked_and_the_list_says_so(qtbot, window, project):
    dialog = opened(qtbot, window)
    dialog.mods_too.setChecked(True)
    stays, goes = dialog.text.toPlainText().split("Moved into")
    assert "downloaded mods" not in stays and "downloaded mods" in goes
    click(qtbot, dialog.start_button)
    closed(qtbot, window)
    assert not (project[0] / "Mods").exists()
    aside, = project[0].glob("before-start-over-*")
    assert (aside / "Mods" / "ub" / "setup-ub.tp2").is_file()


def test_a_game_with_mods_is_said_and_restored_from_the_same_window(qtbot, window, project):
    dialog = opened(qtbot, window)
    assert "BG2EE has 1 component(s) installed" in dialog.modded.text()
    click(qtbot, dialog.restore_button)
    restoring = window.restoring
    qtbot.waitUntil(lambda: not restoring.working(), timeout=10000)
    restoring.confirm = lambda text: True
    restoring.show_plan()
    qtbot.waitUntil(lambda: not restoring.working(), timeout=10000)
    restoring.restore()
    qtbot.waitUntil(lambda: not restoring.working(), timeout=10000)
    assert not os.path.exists(os.path.join(project[1], "WeiDU.log"))
    restoring.close()
    qtbot.waitUntil(lambda: window.restoring is None and not dialog.working(), timeout=10000)
    assert dialog.isVisible() and dialog.modded.isHidden()       # looked at again
    click(qtbot, dialog.start_button)
    closed(qtbot, window)
    assert list(window.install.restored) == [str(project[1])]    # its backup still counts


def test_a_failure_is_said_and_the_wizard_is_left_as_it_was(qtbot, window, project):
    def fails(_folder, mods_too=False, programs=()):
        raise PermissionError("nothing changed: held by another program")
    window.over_services = StartOverServices(begin=fails)
    pages = list(window.pages)
    dialog = opened(qtbot, window)
    click(qtbot, dialog.start_button)
    qtbot.waitUntil(lambda: not dialog.working(), timeout=10000)
    assert dialog.status.text() == "Nothing changed: held by another program"
    assert dialog.isVisible() and window.pages == pages


def test_with_nothing_chosen_there_is_nothing_to_start_over(qtbot, tmp_path):
    made = MainWindow(str(Path(tmp_path) / "new"), load=lambda game, project: [])
    qtbot.addWidget(made)
    dialog = opened(qtbot, made)
    assert "nothing chosen" in dialog.text.toPlainText() and not dialog.start_button.isEnabled()
    assert dialog.mods_too.isHidden()


def test_it_is_off_while_an_install_runs_and_on_the_installation_page_too(qtbot, window):
    window.install._thread = object()
    window._refresh()
    window.install._buttons()
    assert not window.over_action.isEnabled() and not window.install.over_button.isEnabled()
    window.open_start_over()
    assert window.starting is None
    window.install._thread = None
    window.install._buttons()
    window.stack.setCurrentIndex(4)
    click(qtbot, window.install.over_button)
    assert window.starting is not None
    qtbot.waitUntil(lambda: not window.starting.working(), timeout=10000)


# ---------------------------------------------------- the review of #189
def test_it_can_be_closed_while_it_looks_and_the_look_stops(qtbot, window):
    seen = {}

    def look(_folder, programs=(), cancel=None):
        seen["stopped"] = cancel.wait(20)
        raise InterruptedError("cancelled")
    window.over_services = StartOverServices(look=look)
    window.over_action.trigger()
    assert window.starting.working() and window.starting.cancel_button.isEnabled()
    click(qtbot, window.starting.cancel_button)
    closed(qtbot, window)
    qtbot.waitUntil(lambda: seen.get("stopped") is True, timeout=10000)
    assert window.over_action.isEnabled()


def test_it_cannot_be_closed_while_it_moves(qtbot, window):
    go = threading.Event()
    window.over_services = StartOverServices(
        begin=lambda folder, mods_too=False, programs=(): go.wait(20) and api.start_over(folder))
    dialog = opened(qtbot, window)
    click(qtbot, dialog.start_button)
    assert not dialog.cancel_button.isEnabled()
    dialog.close()
    assert dialog.isVisible()
    go.set()
    closed(qtbot, window)
    assert window.current == 0


def test_the_list_says_where_the_mods_go_how_big_they_are_and_what_else_is_there(
        qtbot, window, project):
    (project[0] / "Mods" / "holiday.jpg").write_text("")
    dialog = opened(qtbot, window)
    stays = dialog.text.toPlainText().split("Moved into")[0]
    assert f"{project[0] / 'Mods'} (" in stays and " B)" in stays
    dialog.mods_too.setChecked(True)
    goes = dialog.text.toPlainText().split("Moved into")[1]
    assert str(project[0] / "before-start-over-<date>" / "Mods") in goes
    assert "holiday.jpg" in goes


def test_what_was_typed_on_the_first_page_and_not_saved_is_kept(qtbot, window, project):
    page = window.game
    page.radios["EET"].setChecked(True)
    page.bgee.edit.setText("/typed/bgee")
    page.bg2ee.edit.setText("/typed/bg2ee")
    page._select(page.preferred, "it_IT")
    page._select(page.fallback, "fr_FR")
    dialog = opened(qtbot, window)
    click(qtbot, dialog.start_button)
    closed(qtbot, window)
    assert window.game is not page and window.game.game() == "EET"
    assert (window.game.bgee.path(), window.game.bg2ee.path()) == ("/typed/bgee", "/typed/bg2ee")
    assert window.game.language_preference() == ["it_IT", "fr_FR"]


def test_a_program_chosen_in_the_mods_folder_keeps_the_mods_where_they_are(qtbot, window, project):
    write(project[0] / "Mods" / "weidu", b"")
    window.install.given["weidu"] = str(project[0] / "Mods" / "weidu")
    dialog = opened(qtbot, window)
    assert not dialog.mods_too.isEnabled() and "holds WeiDU" in dialog.text.toPlainText()


def test_what_would_be_moved_unasked_stops_it(qtbot, window, project):
    inside = project[0] / "install-plan" / "mods" / "ub"
    inside.mkdir(parents=True)
    (inside / "ub.tp2").write_text("")
    api._config.write_values(str(project[0] / "iemod-fetch.ini"), {"target": "install-plan/mods"})
    dialog = opened(qtbot, window)
    assert not dialog.start_button.isEnabled() and "install-plan" in dialog.status.text()
