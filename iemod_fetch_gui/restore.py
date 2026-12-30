"""
"Restore a backup..." (ADR-0078): the games brought back to how they were when
they were backed up, from any page and at any time, not only after a failure.

One window, three steps:

1. What there is: each game's own backups - when, how big, whether the game
   had mods then - with the one from before any mod already chosen; for EET
   both games, restored in one go, or one of them left as it is.
2. *Check and show what changes*: every copy checked against its sha256, then
   how many files come back, how many are moved aside, and what stops it: no
   room, the game or an installation running.
3. *Restore*, after a confirmation whose default is Cancel. Nothing is
   deleted (ADR-0042). Cancelling, or a failure, leaves it half done and says
   so: the same backup, offered first and marked, finishes it.

Everything slow runs in a worker thread. Closing the window while it writes
asks first, then stops it and waits (as ADR-0074 does for an install).
"""
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (QComboBox, QDialog, QGridLayout, QGroupBox, QLabel,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

from iemod_fetch import api

from . import room
from .pages.install import _Bridge, _plain, _size
from .pages.mods import _in_thread

TITLE = "Restore a backup"
LEAVE = "Leave this game as it is"
PROGRESS_EVERY_S = 0.1
MAX_SHOWN = 10

_LOG = logging.getLogger("iemod_fetch.page")


@dataclass
class RestoreServices:
    """What the window calls: the api, or a test's stand-ins."""
    games: Callable[[str], dict] = api.install_games
    choices: Callable[[dict], dict] = api.restore_choices
    plan: Callable[..., dict] = api.plan_restores
    restore: Callable[..., dict] = api.restore_backups
    unseen: Callable[[], str | None] = api.games_unseen
    half: Callable[[list], list] = api.half_restored
    forget: Callable[..., None] = api.forget_restore


def describe(backup: dict, checked: str = "not checked yet") -> str:
    """One backup, in the list."""
    count = backup.get("components", 0)
    when = str(backup["created"])[:16].replace("T", " ")
    traces, unlike = backup.get("traces"), backup.get("unlike")
    if count:
        what = f"with {count} component(s) installed"
    elif traces:
        what = (f"NOT CLEAN: no mod in its log, but {traces[0]}"
                + (f" and {len(traces) - 1} more" if len(traces) > 1 else "") + " in the game")
    else:
        what = "before any mod" + ("" if not unlike else
                                   f", but {unlike['files']} file(s) unlike the older one of "
                                   f"{str(unlike['created'])[:10]}")
    text = f"{when}, {_size(int(backup['bytes']))} - {what} - {checked}"
    return text + (" - A RESTORE OF IT WAS INTERRUPTED: choose it to finish"
                   if backup.get("interrupted") else "")


# below the question's text, always in sight, by the button that says yes
WARNINGS = {"Restore": "Every mod installed since that backup will be gone from the game.",
            "Forget it": "Forgetting repairs nothing: the game may be incomplete."}


class RestoreDialog(QDialog):
    restored = Signal(dict)              # {game folder: the backup it was brought back to}

    def __init__(self, parent: QWidget | None, project_dir: str,
                 services: RestoreServices | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.services = services or RestoreServices()
        self.games: dict[str, str] = {}
        self.offered: dict[str, dict] = {}
        self.pick: dict[str, QComboBox] = {}
        self.planned: dict | None = None
        self._thread: QThread | None = None
        self._cancel = threading.Event()
        self._writing = False            # files are being moved: closing would cut it
        self._closing = self._again = False
        self._closed = ""                # said with the question, when it could not be seen
        self._last = 0.0
        self._bridge = _Bridge()
        self._bridge.progress.connect(self._show_progress)

        self.rows = QGridLayout()
        self.rows.setColumnStretch(1, 1)
        chosen = QGroupBox("Backups")
        chosen.setLayout(self.rows)
        self.plan_button = QPushButton("Check and show what changes")
        self.restore_button = QPushButton("Restore...")
        self.forget_button = QPushButton("Forget the interrupted restore...")
        self.forget_button.hide()                 # only when there is one
        self.cancel_button = QPushButton("Cancel")
        self.close_button = QPushButton("Close")
        self.plan_button.clicked.connect(self.show_plan)
        self.restore_button.clicked.connect(self.restore)
        self.forget_button.clicked.connect(self.forget)
        self.cancel_button.clicked.connect(self.stop)
        self.close_button.clicked.connect(self.close)
        for button in (self.plan_button, self.restore_button, self.forget_button,
                       self.cancel_button):
            button.setAutoDefault(False)          # Enter in the list restores nothing
        self.status = _plain("")
        self.bar = QProgressBar()
        self.bar.setAccessibleName("Progress of the restore")
        self.bar.hide()
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("What the restore changes")
        self.details.setMinimumHeight(6 * self.fontMetrics().lineSpacing())
        self.inside = inside = QWidget()    # all but the buttons scrolls
        layout = QVBoxLayout(inside)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(_plain(
            "Brings a game folder back to how it was when it was backed up. Nothing is "
            "deleted: what was added or changed since is moved into the backup's folder. "
            "Close the game first."))
        layout.addWidget(chosen)
        layout.addWidget(self.status)
        layout.addWidget(self.bar)
        layout.addWidget(self.details, 1)
        whole = QVBoxLayout(self)
        area = room.scrolled(inside)
        room.Follow(area)
        whole.addWidget(area, 1)
        whole.addWidget(room.Buttons([self.plan_button, self.restore_button, self.forget_button,
                                      self.cancel_button, self.close_button]))
        room.fit(self, 720, 520, self.inside)

        self.project_dir = project_dir
        self.damaged: set[str] = set()   # the backups a check found to be
        self._look()

    # ------------------------------------------------------------ 1. what there is
    def _look(self) -> None:
        games, choices, project = self.services.games, self.services.choices, self.project_dir
        self._run("Looking for backups...",
                  lambda: (lambda found: (found, choices(found)))(games(project)), self._offer)

    def _offer(self, found: tuple) -> None:
        self.games, self.offered = found
        while self.rows.count():
            item = self.rows.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        self.pick.clear()
        for row, (name, offered) in enumerate(self.offered.items()):
            self.rows.addWidget(QLabel(f"<b>{name}</b>"), row * 2, 0)
            self.rows.addWidget(_plain(offered["folder"] or "no folder set"), row * 2, 1)
            if not offered["backups"]:
                self.rows.addWidget(_plain("no backup of this folder"), row * 2 + 1, 1)
                continue
            box = room.short(room.Choice())
            box.setAccessibleName(f"Backup of {name} to restore")
            for backup in offered["backups"]:
                box.addItem(describe(backup), backup["path"])
                box.setItemData(box.count() - 1, backup["path"], Qt.ItemDataRole.ToolTipRole)
            box.addItem(LEAVE, None)
            box.setCurrentIndex(offered["best"] or 0)
            box.currentIndexChanged.connect(self._changed)
            self.pick[name] = box
            self.rows.addWidget(box, row * 2 + 1, 1)
        if self.pick and self.focusWidget() in (None, self.details):    # not moved by the player
            next(iter(self.pick.values())).setFocus()
        self._say("Choose what to go back to." if self.pick else
                  "No backup of these game folders: there is nothing to restore. Backups are "
                  "made on the installation page, before installing.")
        stuck = [(name, one) for name, offered in self.offered.items()
                 for one in offered.get("stuck", [])]
        if stuck:
            self._say("\n".join(
                f"A restore of {name} was interrupted. Its backup, {one['path']}, "
                + (f"is of another folder, {one['of']}: the command line can finish it "
                   "(--restore-backup with --restore-to)." if one["of"] else
                   "cannot be read any more.") for name, one in stuck)
                + "\nRestore another one, or forget it.")
        room.fit(self, 720, 520, self.inside)          # what there is has come

    def _changed(self, _index: int) -> None:
        self.planned = None                       # it was of another choice
        self.details.clear()
        self._say("Choose what to go back to.")
        self._buttons()

    def picks(self) -> dict[str, str]:
        return {name: str(box.currentData()) for name, box in self.pick.items()
                if box.currentData() is not None}

    # ------------------------------------------------------------ 2. what it would do
    def show_plan(self) -> None:
        picks = self.picks()
        if self.working() or not picks:
            return
        plan, games, self._cancel = self.services.plan, dict(self.games), threading.Event()
        cancel = self._cancel
        self.planned = None
        self._run("Checking the backups and the games...",
                  lambda: plan(games, picks, on_event=self._told, cancel=cancel), self._show)

    def _mark(self, path: str, checked: str) -> None:
        for name, box in self.pick.items():
            for index, backup in enumerate(self.offered[name]["backups"]):
                if backup["path"] == path:
                    box.setItemText(index, describe(backup, checked))

    def _show(self, plan: dict) -> None:
        for game in plan["games"].values():
            self._mark(game["backup"], "checked, whole")
        for path in plan["damaged"]:
            self._mark(path, "DAMAGED")
        self.damaged.update(plan["damaged"])
        lines = []
        for name, game in plan["games"].items():
            lines += [f"{name}: {game['game_dir']}",
                      f"  from {game['backup']}, whole: every copy in it was checked",
                      f"  {len(game['put_back'])} file(s) come back",
                      f"  {game['aside']} file(s) are moved aside, none deleted"]
            left = len(game["links"]) + len(game["mounts"])
            if left:
                lines.append(f"  {left} link(s), junction(s) or other drives are left alone")
            missing = game["cannot_restore"]
            if missing:
                lines.append(f"  {len(missing)} file(s) CANNOT come back - the backup only lists "
                             "them:")
                lines += [f"    {line}" for line in missing[:MAX_SHOWN]]
                if len(missing) > MAX_SHOWN:
                    lines.append(f"    ... and {len(missing) - MAX_SHOWN} more")
        if plan["problems"]:
            lines += ["", "In the way:"] + [f"  - {line}" for line in plan["problems"]]
            _LOG.warning("a restore cannot go on: %s", plan["problems"])
            self._say("It cannot be restored now: see below. Once that is put right, check again."
                      + ("" if not (plan["damaged"] and self.unfinished()) else
                         " A damaged backup cannot finish the "
                         "interrupted restore: choose another, or forget it."))
        elif not plan["steps"] and plan.get("unfinished"):
            self.planned = plan
            lost = sum(len(game["cannot_restore"]) for game in plan["games"].values())
            self._say(("Every file is back already" if not lost else
                       f"Every file the backup has is back already ({lost} file(s) cannot come "
                       "back, see below)")
                      + ": only the end of an interrupted restore is missing. \"Finish\" ends "
                      "it, and changes no file.")
        elif not plan["steps"]:
            self._say("Nothing to do: the game is already as it was then.")
        else:
            self.planned = plan
            self._say("Nothing was changed yet. \"Restore...\" does this:")
        self.details.setPlainText("\n".join(lines))
        room.fit(self, 720, 520, self.inside)

    # ------------------------------------------------------------ 3. the restore
    def confirm(self, text: str, yes_text: str = "Restore") -> bool:
        """Yes or no; Cancel is the default (a test answers instead)."""
        box = QMessageBox(QMessageBox.Icon.Warning, TITLE, text, parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        yes = box.addButton(yes_text, QMessageBox.ButtonRole.DestructiveRole)
        no = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
        room.hold(box, WARNINGS.get(yes_text, "") + self._closed).exec()
        return box.clickedButton() is yes

    def restore(self) -> None:
        plan, picks = self.planned, self.picks()
        if self.working() or plan is None or not picks:
            return
        try:
            unseen = self.services.unseen()
        except Exception:
            _LOG.exception("whether the game runs could not be seen")
            unseen = "this program could not tell whether it can see the game running"
        self._closed = " Going on confirms that the game is closed." if unseen else ""
        folders = "\n".join(f"  {name}: {self.games[name]}" for name in picks)
        both = ("" if not (len(self.pick) > len(picks)) else
                "The other game is left as it is: for EET, both normally go back together.\n\n")
        closed = "" if not unseen else (
            f"Make sure the game is closed: {unseen}. Going on confirms it is.\n\n")
        back = sum(len(game["put_back"]) for game in plan["games"].values())
        aside = sum(game["aside"] for game in plan["games"].values())
        lost = sum(len(game["cannot_restore"]) for game in plan["games"].values())
        missing = "" if not lost else (
            f"{lost} file(s) cannot come back: the backup only lists them. They are named in "
            f"the window; your store's launcher can repair them.\n\n")
        if plan["steps"] and not self.confirm(      # "Finish" changes no file
                f"Bring back to the backup:\n{folders}\n\n{back} file(s) come back and {aside} "
                f"are moved into the backup's folder: every mod installed since is gone from "
                f"the game. Saved games are not in the game folder and are not touched.\n\n"
                f"{missing}{both}{closed}Go on?"):
            self._say("Not restored: nothing was changed.")
            return
        do, games, self._cancel = self.services.restore, dict(self.games), threading.Event()
        cancel = self._cancel
        self._writing = True
        self._run("Checking once more, then restoring...",
                  lambda: do(games, picks, on_event=self._told, cancel=cancel,
                             confirmed_closed=bool(unseen), planned=plan),
                  lambda result: self._restored(result, picks))

    def unfinished(self) -> list[str]:
        """The games a restore was cut short in, as the disk says now."""
        half = self.services.half(list(self.games.values()))
        return [name for name, folder in self.games.items() if folder in half]

    def _hopeless(self, name: str) -> bool:
        """Every backup that could finish it is known not to be whole."""
        offered = self.offered[name]
        if any(one["of"] for one in offered.get("stuck", [])):
            return False
        cut = [b["path"] for b in offered["backups"] if b["interrupted"]]
        return set(cut) <= self.damaged and bool(cut or offered.get("stuck"))

    def forget(self) -> None:
        """The mark can go, on the player's word: a stronger one while a backup
        could still finish it."""
        if self.working():
            return
        games, names, forget = dict(self.games), self.unfinished(), self.services.forget
        self._closed = ""
        sure = all(self._hopeless(name) for name in names)
        what = ", ".join(names)
        why = (f"The restore of {what} was interrupted and its backup is damaged: it cannot be "
               "finished. If another backup is listed, restore that one instead.\n\nOtherwise "
               "repair the game first, in your store's launcher: it stays half restored, and "
               "forgetting only stops this program from saying so." if sure else
               f"The restore of {what} was interrupted, and its backup may still finish it: "
               "restoring it again is the safe way.\n\nForget it only if the game was installed "
               "again, or repaired in your store's launcher, since then. Otherwise the game "
               "may be incomplete, even if it starts, and this program will "
               "install mods into it and back it up as if it were whole.")
        if not names or not self.confirm(why + "\n\nForget it?", "Forget it"):
            return
        self._run("Forgetting the interrupted restore...",
                  lambda: [forget(games, name, even_whole=not sure) for name in names],
                  lambda _done: self._forgotten())

    def _forgotten(self) -> None:
        self._again = True                       # look again, once this has ended

    def _restored(self, result: dict, picks: dict[str, str]) -> None:
        lines, left, stopped = [], 0, result.get("stopped")
        for name, game in result["games"].items():
            lines.append(f"{name}: {game['game_dir']} is as it was then.")
            lines += [f"  moved aside to {folder}" for folder in game["displaced"]]
            left += len(game["cannot_restore"])
            lines += [f"  could not come back: {line}" for line in game["cannot_restore"]]
        self.details.setPlainText("\n".join(lines))
        self.planned = None
        lost = "" if not left else (f" {left} file(s) could not come back: they are named below. "
                                    "Verify the game's files in your store's launcher.")
        if stopped is None:
            self._say("Restored." + lost)
        else:
            self._say(self._stopped(stopped, list(result["games"]), result["left"]) + lost)
        finished = {self.games[name]: picks[name] for name in result["games"]}
        if finished:
            self.restored.emit(finished)

    def _stopped(self, stopped: dict, finished: list[str], left: list[str]) -> str:
        _LOG.warning("a restore stopped: %s", stopped)
        said = "Stopped." if stopped["cancelled"] else f"It stopped: {stopped['why']}."
        if stopped["half"]:
            said += (f" {stopped['game']} is half restored: do not play or install. Nothing is "
                     "lost - restore the same backup again to finish it.")
        untouched = ([] if stopped["half"] else [stopped["game"]]) + left
        if untouched:
            said += f" {' and '.join(untouched)} {'was' if len(untouched) == 1 else 'were'} not touched."
        return said + (f" {' and '.join(finished)} is restored." if finished else "")

    # ------------------------------------------------------------ plumbing
    def _told(self, event: dict) -> None:
        """Called on the worker's thread."""
        now = time.monotonic()
        ends = event.get("done") is not None and event["done"] == event["total"]
        if now - self._last >= PROGRESS_EVERY_S or ends:
            self._last = now
            self._bridge.progress.emit(dict(event))

    def _show_progress(self, event: dict) -> None:
        if not self.working():
            return
        if event["event"] == "checking":
            done, total = event["bytes"], event["total"]
            self._say(f"Checking: {_size(done)} of {_size(total)}")
        else:
            done, total = event["done"], event["total"]
            self._say(f"Restoring {event['game']}: {done} of {total} file(s)")
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(1000 * done / total) if total else 0)

    def working(self) -> bool:
        return self._thread is not None

    def writing(self) -> bool:
        """The game folders are being changed: closing would cut that off."""
        return self.working() and self._writing

    def _run(self, saying: str, call: Callable[[], Any], done: Callable[[Any], None]) -> None:
        def held() -> Any:
            try:
                return "ok", call()
            except InterruptedError:
                return "cancelled", None
        self._say(saying)
        self.bar.setRange(0, 0)
        self.bar.show()
        self._thread = _in_thread(held, lambda said: self._came(said, done), self._failed,
                                  self._finished, owner=self)
        self._buttons()

    def _came(self, said: tuple, done: Callable[[Any], None]) -> None:
        how, result = said
        if how == "ok":
            done(result)
        else:                                # before any game was begun
            self._say("Stopped: nothing was changed.")

    def _failed(self, message: str) -> None:
        self._say(message[:1].upper() + message[1:])     # raised before any change

    def _finished(self) -> None:
        self._thread = None
        self._writing = False
        self.bar.hide()
        self._buttons()
        if self._closing:
            self.close()
        elif self._again:
            self._again = False
            self._look()

    def stop(self) -> None:
        self._cancel.set()
        if self.working():
            self._say("Stopping...")

    def shutdown(self, limit_s: float) -> bool:
        """The program is ending: stop and wait, `limit_s` at most."""
        thread = self._thread
        self.stop()
        return thread is None or bool(thread.wait(int(limit_s * 1000)))

    def confirm_close(self) -> bool:
        box = QMessageBox(QMessageBox.Icon.Warning, "Stop the restore?",
                          "The game is being restored. Stopping leaves it half done: not to be "
                          "played or installed into until the same backup is restored again, "
                          "which finishes it.\n\nStop the restore?", parent=self)
        stop = box.addButton("Stop and close", QMessageBox.ButtonRole.DestructiveRole)
        keep = box.addButton("Keep restoring", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(keep)
        room.hold(box, "Stopped, the game is half restored: not to be played or installed "
                       "into.").exec()
        return box.clickedButton() is stop

    def reject(self) -> None:
        self.close()                        # Escape: as the window's own close

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self.working():
            event.accept()
            super().reject()               # hides it and says it is finished
            return
        event.ignore()
        if self._closing or (self.writing() and not self._cancel.is_set()
                             and not self.confirm_close()):
            return
        self._closing = True
        self.stop()
        if not self.working():              # it ended while the question was up
            self.close()

    def _say(self, text: str) -> None:
        self.status.setText(text)

    def _buttons(self) -> None:
        busy = self.working()
        for box in self.pick.values():
            box.setEnabled(not busy)
        self.plan_button.setEnabled(not busy and bool(self.picks()))
        self.restore_button.setEnabled(not busy and self.planned is not None)
        ends = self.planned is not None and not self.planned["steps"]
        self.restore_button.setText("Finish" if ends else "Restore...")
        self.forget_button.setVisible(not busy and bool(self.unfinished()))
        self.cancel_button.setEnabled(busy)
        self.close_button.setEnabled(True)
