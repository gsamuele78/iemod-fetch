"""
"Restore a backup..." (ADR-0078), driven as a player drives it, over the real
api on small games: what is offered, what is shown before anything, the
confirmation, both of EET's games in one go, what stops it, a cancel and its
end, closing the window meanwhile, and the installation page afterwards.
"""
import json
import os
import shutil
import threading
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from iemod_fetch import api, backup, gamelock  # noqa: E402
from iemod_fetch_gui import app as gui_app  # noqa: E402
from iemod_fetch_gui.restore import LEAVE, RestoreDialog, RestoreServices  # noqa: E402
from iemod_fetch_gui.window import MainWindow  # noqa: E402
from test_backup import game, install, write  # noqa: E402


@pytest.fixture(autouse=True)
def nothing_running(monkeypatch):
    monkeypatch.setattr(gamelock, "running_executables", list)
    monkeypatch.setattr(gamelock, "sandbox", lambda: None)


@pytest.fixture
def eet(tmp_path):
    """Both games of an EET install, backed up clean, then installed into."""
    games = {"BGEE": str(game(tmp_path / "one")), "EET": str(game(tmp_path / "two"))}
    for folder in games.values():
        backup.create(folder, api.backups_dir(folder), name="clean")
        install(Path(folder))
    return games


def open_on(qtbot, games, **services):
    dialog = RestoreDialog(None, "project", RestoreServices(games=lambda _p: games, **services))
    qtbot.addWidget(dialog)
    dialog.asked = []
    dialog.confirm = lambda text, *_yes: dialog.asked.append(text) or True
    dialog.show()
    idle(qtbot, dialog)
    return dialog


def idle(qtbot, dialog):
    qtbot.waitUntil(lambda: not dialog.working(), timeout=20000)


def click(qtbot, button):
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)


def modded(folder):
    return os.path.exists(os.path.join(folder, "WeiDU.log"))


def test_both_games_are_shown_what_changes_then_restored_after_a_yes(qtbot, eet):
    dialog = open_on(qtbot, eet)
    assert set(dialog.pick) == {"BGEE", "EET"}
    assert "before any mod - not checked yet" in dialog.pick["EET"].currentText()
    assert not dialog.restore_button.isEnabled()                # not before it is shown
    click(qtbot, dialog.plan_button)
    idle(qtbot, dialog)
    shown = dialog.details.toPlainText()
    assert "checked, whole" in dialog.pick["EET"].currentText()
    assert "file(s) come back" in shown and "moved aside, none deleted" in shown
    assert "CANNOT come back" in shown and "data/AREA000A.bif" in shown
    assert all(modded(folder) for folder in eet.values())       # nothing done yet
    got = []
    dialog.restored.connect(got.append)
    click(qtbot, dialog.restore_button)
    idle(qtbot, dialog)
    assert "4 file(s) cannot come back" in dialog.asked[0]
    assert eet["BGEE"] in dialog.asked[0] and eet["EET"] in dialog.asked[0]
    assert not any(modded(folder) for folder in eet.values())
    assert dialog.status.text().startswith("Restored. 4 file(s) could not come back")
    assert "moved aside to" in dialog.details.toPlainText()
    assert set(got[0]) == set(eet.values())
    assert not dialog.restore_button.isEnabled()


def test_cancel_is_the_default_of_the_real_confirmation(qtbot, eet, monkeypatch):
    dialog = open_on(qtbot, eet)
    del dialog.confirm
    click(qtbot, dialog.plan_button)
    idle(qtbot, dialog)
    seen = []

    def exec_(box):
        seen.append(box.defaultButton().text())
        qtbot.keyClick(box, Qt.Key.Key_Return)
        return 0
    monkeypatch.setattr(QMessageBox, "exec", exec_)
    click(qtbot, dialog.restore_button)
    assert "Cancel" in seen[0].replace("&", "")
    assert not dialog.working() and all(modded(folder) for folder in eet.values())
    assert dialog.status.text() == "Not restored: nothing was changed."


def test_one_game_left_as_it_is_is_said_and_left(qtbot, eet):
    dialog = open_on(qtbot, eet)
    dialog.pick["BGEE"].setCurrentIndex(dialog.pick["BGEE"].findText(LEAVE))
    click(qtbot, dialog.plan_button)
    idle(qtbot, dialog)
    click(qtbot, dialog.restore_button)
    idle(qtbot, dialog)
    assert "both normally go back together" in dialog.asked[0]
    assert modded(eet["BGEE"]) and not modded(eet["EET"])


def test_another_choice_needs_to_be_shown_again(qtbot, eet):
    dialog = open_on(qtbot, eet)
    click(qtbot, dialog.plan_button)
    idle(qtbot, dialog)
    assert dialog.restore_button.isEnabled()
    dialog.pick["BGEE"].setCurrentIndex(1)
    assert not dialog.restore_button.isEnabled() and dialog.details.toPlainText() == ""


def test_the_running_game_is_said_and_nothing_can_be_restored(qtbot, eet, monkeypatch):
    monkeypatch.setattr(gamelock, "running_executables",
                        lambda: [(77, os.path.join(eet["EET"], "Baldur.exe"))])
    dialog = open_on(qtbot, eet)
    click(qtbot, dialog.plan_button)
    idle(qtbot, dialog)
    assert "pid 77" in dialog.details.toPlainText()
    assert not dialog.restore_button.isEnabled()


def test_one_started_after_the_plan_stops_it_and_nothing_is_called_half_done(qtbot, eet, monkeypatch):
    dialog = open_on(qtbot, eet)
    click(qtbot, dialog.plan_button)
    idle(qtbot, dialog)
    monkeypatch.setattr(gamelock, "running_executables",
                        lambda: [(77, os.path.join(eet["EET"], "Baldur.exe"))])
    click(qtbot, dialog.restore_button)
    idle(qtbot, dialog)
    assert dialog.status.text().startswith("Nothing restored: ") and "pid 77" in dialog.status.text()
    assert all(modded(folder) for folder in eet.values())


def test_in_a_sandbox_the_confirmation_asks_that_the_game_is_closed(qtbot, eet, monkeypatch):
    monkeypatch.setattr(gamelock, "running_executables",
                        lambda: gamelock.Unverifiable("a Flatpak hides them"))
    dialog = open_on(qtbot, eet)
    click(qtbot, dialog.plan_button)
    idle(qtbot, dialog)
    click(qtbot, dialog.restore_button)
    idle(qtbot, dialog)
    assert "a Flatpak hides them. Going on confirms it is" in dialog.asked[0]
    assert not modded(eet["EET"])


def test_a_damaged_backup_is_marked_and_cannot_be_restored(qtbot, eet):
    dialog = open_on(qtbot, eet)
    write(Path(dialog.picks()["EET"]) / "files" / "chitin.key", b"broken")
    click(qtbot, dialog.plan_button)
    idle(qtbot, dialog)
    assert "DAMAGED" in dialog.pick["EET"].currentText()
    assert "checked, whole" in dialog.pick["BGEE"].currentText()
    assert not dialog.restore_button.isEnabled()


def test_no_backup_and_no_game_are_said(qtbot, tmp_path):
    dialog = open_on(qtbot, {"BG2EE": str(game(tmp_path))})
    assert "nothing to restore" in dialog.status.text() and not dialog.plan_button.isEnabled()

    def none(_project):
        raise ValueError("the project names no game: choose it on the first page")
    dialog = RestoreDialog(None, "project", RestoreServices(games=none))
    qtbot.addWidget(dialog)
    idle(qtbot, dialog)
    assert "choose it on the first page" in dialog.status.text()


def held_restore(gate):
    """The real restore, held at its first move until `gate` is set."""
    def restore(games, picks, on_event=None, cancel=None, **more):
        def told(event):
            on_event(event)
            if event["event"] == "restoring" and event["done"] == 1:
                gate["at_work"].set()
                gate["go"].wait(20)
        return api.restore_backups(games, picks, on_event=told, cancel=cancel, **more)
    return restore


@pytest.fixture
def held(qtbot, eet):
    gate = {"at_work": threading.Event(), "go": threading.Event()}
    dialog = open_on(qtbot, eet, restore=held_restore(gate))
    click(qtbot, dialog.plan_button)
    idle(qtbot, dialog)
    click(qtbot, dialog.restore_button)
    qtbot.waitUntil(gate["at_work"].is_set, timeout=20000)
    yield dialog, gate
    gate["go"].set()                 # pytest-qt has closed the window already


def test_one_cancelled_is_said_half_done_offered_first_and_finished(qtbot, eet, held):
    dialog, gate = held
    assert dialog.writing() and not dialog.plan_button.isEnabled()
    click(qtbot, dialog.cancel_button)
    gate["go"].set()
    idle(qtbot, dialog)
    assert "half restored" in dialog.status.text() and "again to finish" in dialog.status.text()
    again = open_on(qtbot, eet)
    assert "INTERRUPTED" in again.pick["BGEE"].currentText()
    click(qtbot, again.plan_button)
    idle(qtbot, again)
    click(qtbot, again.restore_button)
    idle(qtbot, again)
    assert not any(modded(folder) for folder in eet.values())
    assert not os.path.isdir(os.path.join(eet["BGEE"], "mymod"))     # its emptied folders too


def test_closing_meanwhile_asks_keep_restoring_keeps_it(qtbot, eet, held):
    dialog, gate = held
    dialog.confirm_close = lambda: False
    dialog.close()
    assert dialog.isVisible() and dialog.working() and not dialog._cancel.is_set()
    gate["go"].set()
    idle(qtbot, dialog)
    assert dialog.isVisible() and not any(modded(folder) for folder in eet.values())


def test_closing_meanwhile_stops_it_and_waits(qtbot, held):
    dialog, gate = held
    dialog.confirm_close = lambda: True
    qtbot.keyClick(dialog, Qt.Key.Key_Escape)                    # as the window's own X
    assert dialog.isVisible() and dialog._cancel.is_set()        # not gone before it ends
    gate["go"].set()
    qtbot.waitUntil(lambda: not dialog.isVisible(), timeout=20000)


# ------------------------------------------------------------ in the main window
@pytest.fixture
def window(qtbot, tmp_path, eet):
    made = MainWindow(str(tmp_path / "project"), load=lambda game, project: [],
                      restore=RestoreServices(games=lambda _p: eet))
    qtbot.addWidget(made)
    made.show()
    return made


def test_it_opens_from_the_first_page_and_from_the_installation_page(qtbot, window):
    assert window.current == 0
    window.restore_action.trigger()
    idle(qtbot, window.restoring)
    assert set(window.restoring.pick) == {"BGEE", "EET"}
    window.restoring.close()
    qtbot.waitUntil(lambda: window.restoring is None, timeout=5000)
    window.stack.setCurrentIndex(4)
    click(qtbot, window.install.restore_button)
    assert window.restoring is not None
    idle(qtbot, window.restoring)
    window.restoring.close()


def test_the_program_ending_meanwhile_stops_it_and_waits(qtbot, window, eet):
    gate = {"at_work": threading.Event(), "go": threading.Event()}
    window.restore_services.restore = held_restore(gate)
    window.open_restore()
    dialog = window.restoring
    dialog.confirm = lambda text: True
    idle(qtbot, dialog)
    dialog.show_plan()
    idle(qtbot, dialog)
    dialog.restore()
    qtbot.waitUntil(gate["at_work"].is_set, timeout=20000)
    assert window.writing()
    asked = []
    dialog.confirm_close = lambda: asked.append(True) or False
    window.close()                                             # asked in its own window
    assert asked == [True] and window.isVisible()
    threading.Timer(0.2, gate["go"].set).start()               # what it writes ends later
    assert gui_app._end(window) is True
    assert dialog._thread is None or dialog._thread.isFinished()
    assert backup.interrupted(dialog.picks()["BGEE"], eet["BGEE"])   # to be finished
    QApplication.processEvents()


def test_the_installation_page_starts_from_a_clean_game_afterwards(qtbot, tmp_path):
    """An install that stopped, then the backup restored: the page counts the
    backup it was brought back to - not the newer one with mods - and nothing
    of the stopped install is left to resume."""
    from iemod_fetch_gui.pages.install import InstallPage, Services
    from .test_install import CHOSEN, make_world
    world = make_world(tmp_path)
    folder = str(world["game"])
    where = api.backups_dir(folder)
    clean = backup.create(folder, where, name="clean")
    line = "~UB/SETUP-UB.TP2~ #0 #0 // x"
    write(world["game"] / "WeiDU.log", (line + "\n").encode())
    backup.create(folder, where, name="with-mods")
    world["services"].plan("BG2EE", CHOSEN, {}, "")
    log = tmp_path / "install-plan" / "WeiDU.log"
    log.write_text(log.read_text() + "~UB/SETUP-UB.TP2~ #0 #1 // y\n")
    services = Services(find=world["services"].find, games=lambda _p: {"BG2EE": folder},
                        mods_dir=world["services"].mods_dir)
    page = InstallPage(str(tmp_path), services)
    qtbot.addWidget(page)
    page.cancelled_in = "ub/setup-ub.tp2 #1"
    page.prepare("BG2EE", CHOSEN, {})
    qtbot.waitUntil(lambda: page._checking is None, timeout=20000)
    assert page.progress["state"] == "partial"
    api.restore_backups({"BG2EE": folder}, {"BG2EE": clean})
    page.after_restore({folder: clean})
    qtbot.waitUntil(lambda: page._checking is None, timeout=20000)
    assert page.progress["state"] == "fresh" and page.cancelled_in is None
    assert page.backed_up == {folder: clean} and page.install_button.isEnabled()
    assert "Install starts from the beginning" in page.summary.text()


def test_the_installation_page_does_not_install_over_a_half_restored_game(qtbot, tmp_path):
    from .test_install import make_world, page_of
    world = make_world(tmp_path)
    world["state"]["backups"] = [{"path": "b", "created": "2026-12-01", "files": 1,
                                  "game_dir": str(world["game"]), "interrupted": True}]
    page = page_of(qtbot, world)
    said = page.backup_state[str(world["game"])].text()
    assert "stopped half-way" in said and '"Restore a backup..."' in said
    assert not page.install_button.isEnabled()


# ---------------------------------------------------- the review of #187
@pytest.fixture
def stopped_world(tmp_path):
    """An install that stopped after a component: Install would resume it."""
    from .test_install import make_world
    world = make_world(tmp_path)
    folder = world["game"]
    write(folder / "Baldur.exe", b"MZ")
    clean = backup.create(str(folder), api.backups_dir(str(folder)), name="clean")
    write(folder / "Baldur.exe", b"MZ patched")
    write(folder / "WeiDU.log", b"~UB/SETUP-UB.TP2~ #0 #0 // x\n")
    world["state"]["plan_lines"] = ["~UB/SETUP-UB.TP2~ #0 #0 // x", "~UB/SETUP-UB.TP2~ #0 #1 // y"]
    world["services"].plan("BG2EE", [], {}, "")
    world["services"].backups = api.list_backups
    world["services"].restore_plan = api.plan_restore
    return world, str(folder), clean


def test_install_is_off_once_a_cancelled_restores_window_is_closed(qtbot, stopped_world):
    from .test_install import CHOSEN
    world, folder, clean = stopped_world
    gate = {"at_work": threading.Event(), "go": threading.Event()}
    made = MainWindow(str(world["tmp"]), load=lambda game, project: [], install=world["services"],
                      restore=RestoreServices(games=lambda _p: {"BG2EE": folder},
                                              restore=held_restore(gate)))
    qtbot.addWidget(made)
    page = made.install
    page.prepare("BG2EE", CHOSEN, {})
    qtbot.waitUntil(lambda: page._checking is None, timeout=20000)
    assert page.install_button.isEnabled()                       # it would resume
    made.open_restore()
    dialog = made.restoring
    dialog.confirm = lambda text: True
    idle(qtbot, dialog)
    dialog.show_plan()
    idle(qtbot, dialog)
    dialog.restore()
    qtbot.waitUntil(gate["at_work"].is_set, timeout=20000)
    dialog.stop()
    gate["go"].set()
    idle(qtbot, dialog)
    assert backup.interrupted(clean, folder)
    page.install()                                               # before it is even closed
    assert not page.running() and "stopped half-way" in page.summary.text()
    dialog.close()
    qtbot.waitUntil(lambda: made.restoring is None and page._checking is None, timeout=20000)
    assert not page.install_button.isEnabled()
    assert "stopped half-way" in page.backup_state[folder].text()


def test_a_mark_with_nothing_left_to_do_has_a_finish_button(qtbot, eet):
    path = os.path.join(api.backups_dir(eet["EET"]), "clean")
    api.restore_backups(eet, {"EET": path})
    Path(backup._journal_path(path, eet["EET"])).write_text(
        json.dumps({"game": os.path.realpath(eet["EET"])}) + "\n", encoding="utf-8")
    dialog = open_on(qtbot, {"EET": eet["EET"]})
    click(qtbot, dialog.plan_button)
    idle(qtbot, dialog)
    assert dialog.restore_button.isEnabled() and dialog.restore_button.text() == "Finish"
    click(qtbot, dialog.restore_button)
    idle(qtbot, dialog)
    assert not backup.interrupted(path, eet["EET"]) and dialog.asked == []    # nothing changes


def test_a_marked_backup_that_is_damaged_offers_the_way_out(qtbot, eet, held):
    dialog, gate = held
    click(qtbot, dialog.cancel_button)
    gate["go"].set()
    idle(qtbot, dialog)
    path = os.path.join(api.backups_dir(eet["BGEE"]), "clean")
    write(Path(path) / "files" / "chitin.key", b"broken")
    again = open_on(qtbot, {"BGEE": eet["BGEE"]})
    click(qtbot, again.plan_button)
    idle(qtbot, again)
    assert not again.forget_button.isHidden()
    click(qtbot, again.forget_button)
    idle(qtbot, again)
    assert "is damaged" in again.asked[0] and "repair the game" in again.asked[0] and not backup.interrupted(path, eet["BGEE"])


def test_a_backup_with_traces_of_mods_says_so_in_the_list():
    from iemod_fetch_gui.restore import describe
    one = {"created": "2026-12-01T10:00", "bytes": 5, "components": 0, "traces": ["WSETUP.DEBUG"],
           "unlike": None}
    assert "NOT CLEAN" in describe(one) and "WSETUP.DEBUG" in describe(one)
    other = {**one, "traces": [], "unlike": {"created": "2026-11-01T10:00", "files": 3}}
    assert "3 file(s) unlike the older one of 2026-11-01" in describe(other)
    assert "before any mod" not in describe(one)


def test_the_games_that_were_finished_are_said_and_passed_on_when_the_next_stops(qtbot, eet):
    def restore(games, picks, **_more):
        return {"games": {"BGEE": api.restore_backups(games, {"BGEE": picks["BGEE"]})["games"]["BGEE"]},
                "stopped": {"game": "EET", "why": "cancelled", "cancelled": True, "half": False},
                "left": []}
    dialog = open_on(qtbot, eet, restore=restore)
    got = []
    dialog.restored.connect(got.append)
    click(qtbot, dialog.plan_button)
    idle(qtbot, dialog)
    click(qtbot, dialog.restore_button)
    idle(qtbot, dialog)
    assert list(got[0]) == [eet["BGEE"]]
    said = dialog.status.text()
    assert "EET was not touched" in said and "half" not in said
    assert "BGEE" in dialog.details.toPlainText()


def test_a_mark_in_a_backup_that_cannot_be_read_can_be_forgotten_too(qtbot, eet, held):
    dialog, gate = held
    click(qtbot, dialog.cancel_button)
    gate["go"].set()
    idle(qtbot, dialog)
    path = os.path.join(api.backups_dir(eet["BGEE"]), "clean")
    write(Path(path) / backup.MANIFEST, b"{")
    again = open_on(qtbot, {"BGEE": eet["BGEE"]})
    assert not again.pick and "cannot be read any more" in again.status.text()
    assert api.half_restored([eet["BGEE"]]) == [eet["BGEE"]]
    click(qtbot, again.forget_button)
    idle(qtbot, again)
    assert api.half_restored([eet["BGEE"]]) == [] and again.forget_button.isHidden()


# ---------------------------------------------------- the second review of #187
def test_an_interrupted_restore_can_be_forgotten_though_its_backup_is_whole(qtbot, eet, held):
    dialog, gate = held
    assert dialog.forget_button.isHidden()
    click(qtbot, dialog.cancel_button)
    gate["go"].set()
    idle(qtbot, dialog)
    assert not dialog.forget_button.isHidden()                   # at once, in this window
    dialog.confirm = lambda text, *_yes: False
    click(qtbot, dialog.forget_button)
    assert api.half_restored([eet["BGEE"]])
    dialog.confirm = lambda text, *_yes: dialog.asked.append(text) or True
    click(qtbot, dialog.forget_button)
    idle(qtbot, dialog)
    said = dialog.asked[-1]
    assert "may be incomplete" in said and "installed again" in said and "damaged" not in said
    assert not api.half_restored([eet["BGEE"]]) and dialog.forget_button.isHidden()


def test_a_mark_in_the_backup_of_another_folder_is_told_and_can_be_forgotten(qtbot, eet, tmp_path):
    (tmp_path / "one").rename(tmp_path / "moved")
    folder = str(tmp_path / "moved" / os.path.basename(eet["BGEE"]))
    path, cancel = os.path.join(api.backups_dir(folder), "clean"), threading.Event()
    with pytest.raises(InterruptedError):
        api.restore_backup(path, folder, cancel=cancel,
                           on_event=lambda e: e["event"] == "restore_displaced" and cancel.set())
    dialog = open_on(qtbot, {"BGEE": folder})
    said = dialog.status.text()
    assert "of another folder" in said and "cannot be read" not in said and eet["BGEE"] in said
    click(qtbot, dialog.forget_button)
    idle(qtbot, dialog)
    assert api.half_restored([folder]) == []


def test_the_way_out_stays_after_a_check_that_finds_the_other_backup_damaged(qtbot, eet, held):
    dialog, gate = held
    click(qtbot, dialog.cancel_button)
    gate["go"].set()
    idle(qtbot, dialog)
    clean = Path(api.backups_dir(eet["BGEE"])) / "clean"
    shutil.copytree(clean, clean.parent / "other")
    os.remove(backup._journal_path(str(clean.parent / "other"), eet["BGEE"]))
    write(clean.parent / "other" / "files" / "chitin.key", b"broken")
    write(clean / backup.MANIFEST, b"{")
    again = open_on(qtbot, {"BGEE": eet["BGEE"]})
    click(qtbot, again.plan_button)
    idle(qtbot, again)
    assert not again.forget_button.isHidden()


def test_finish_does_not_say_every_file_is_back_when_some_cannot_be(qtbot, eet):
    path = os.path.join(api.backups_dir(eet["EET"]), "clean")
    lost = api.restore_backups(eet, {"EET": path})["games"]["EET"]["cannot_restore"]
    assert lost
    backup._journal_start(backup._journal_path(path, eet["EET"]), eet["EET"])
    dialog = open_on(qtbot, {"EET": eet["EET"]})
    click(qtbot, dialog.plan_button)
    idle(qtbot, dialog)
    said = dialog.status.text()
    assert dialog.restore_button.text() == "Finish"
    assert "Every file is back" not in said and f"{len(lost)} file(s) cannot" in said
