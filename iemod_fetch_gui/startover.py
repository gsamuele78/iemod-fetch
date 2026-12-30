"""
"Start over..." (ADR-0078): the project as it was before anything was chosen.

This window is the question: what stays and what goes, by name, read from the
project as it is. What goes is moved into a dated folder of the project, never
deleted. The downloaded mods stay unless the box is ticked - they are gigabytes
to download again. A game that has mods in it is said, with *Restore a
backup...* here: starting over does not touch the game folders.
"""
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget)

from iemod_fetch import api

from . import room
from .pages.install import RESTORE, _plain, _size
from .pages.mods import _in_thread

START_OVER = "Start over..."
MAX_SHOWN = 10
KEPT = ("the game folders and the languages, and any other setting of iemod-fetch.ini",
        "where WeiDU and mod_installer are",
        "the backups of the games",
        "presets you saved, and any other file of yours in the project")

_LOG = logging.getLogger("iemod_fetch.page")


@dataclass
class StartOverServices:
    """What the window calls: the api, or a test's stand-ins."""
    look: Callable[..., dict] = api.start_over_look
    begin: Callable[..., dict] = api.start_over


class StartOverDialog(QDialog):
    started = Signal(dict)                  # start_over's answer: everything is moved aside
    restoreWanted = Signal()

    def __init__(self, parent: QWidget | None, project_dir: str,
                 services: StartOverServices | None = None,
                 programs: dict[str, str] | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Start over")
        self.setModal(True)
        self.project_dir = project_dir
        self.services = services or StartOverServices()
        self.what: dict = {}
        self.programs = programs or {}          # they stay where they are
        self._thread: QThread | None = None
        self._moving = False                    # the only part that cannot be cut
        self._cancel = threading.Event()

        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName("What stays and what is moved aside")
        self.mods_too = QCheckBox("Move the downloaded mods aside too")
        self.mods_too.toggled.connect(lambda _on: self._show())
        self.games_too = QCheckBox("Forget the game folders too")
        self.games_too.setToolTip("The first page asks for them again. Where they were is written "
                                  "in the copy of iemod-fetch.ini among what is moved aside.")
        self.games_too.toggled.connect(lambda _on: self._show())
        self.modded = _plain("")
        self.restore_button = QPushButton(RESTORE)
        self.restore_button.clicked.connect(self.restoreWanted)
        self.status = _plain("")
        self.start_button = QPushButton("Start over")
        self.cancel_button = QPushButton("Cancel")
        self.start_button.setAutoDefault(False)
        self.start_button.clicked.connect(self.begin)
        self.cancel_button.clicked.connect(self.close)
        game = QHBoxLayout()
        game.addWidget(self.modded, 1)
        game.addWidget(self.restore_button)
        self.text.setMinimumHeight(6 * self.fontMetrics().lineSpacing())
        self.inside = inside = QWidget()    # all but the buttons scrolls
        layout = QVBoxLayout(inside)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(_plain("Begins a new installation in this project: you choose the mods "
                                "again from the first page. Nothing is deleted."))
        layout.addWidget(self.text, 1)
        layout.addWidget(self.mods_too)
        layout.addWidget(self.games_too)
        layout.addLayout(game)
        layout.addWidget(self.status)
        whole = QVBoxLayout(self)
        area = room.scrolled(inside)
        room.Follow(area)
        whole.addWidget(area, 1)
        whole.addWidget(room.Buttons([self.start_button, self.cancel_button], last=2))
        self.cancel_button.setDefault(True)             # Enter changes nothing
        room.fit(self, 680, 480, self.inside)
        self.look()

    def look(self) -> None:
        """What there is now; again after a restore."""
        if self.working():
            return
        look, folder, programs = self.services.look, self.project_dir, self.programs
        self._cancel = cancel = threading.Event()
        self.status.setText("Looking at the project...")
        self._run(lambda: look(folder, programs=programs, cancel=cancel), self._looked)

    def _looked(self, what: dict) -> None:
        self.what = what
        blocked = what.get("blocked")
        if blocked:
            _LOG.warning("cannot start over: %s", blocked)
        self.status.setText("" if not blocked else f"It cannot start over: {blocked}.")
        self._show()

    def _show(self) -> None:
        if not self.what:
            return
        mods, reset = self.what["mods"], self.what["reset"]
        movable = mods["there"] and not mods["problem"]
        self.mods_too.setText(f"Move the downloaded mods aside too ({_size(mods['bytes'])}, to be "
                              "downloaded again)")
        self.mods_too.setVisible(mods["there"])
        self.mods_too.setEnabled(movable and not self.working())
        too = movable and self.mods_too.isChecked()
        if self.what.get("half_restored"):
            self.games_too.setChecked(False)
        self.games_too.setEnabled(not self.what.get("half_restored") and not self.working())
        forget = self.games_too.isChecked()
        lines = ["Stays:"] + [f"  - {kept}" for kept in (
            ("the languages, and any other setting of iemod-fetch.ini", *KEPT[1:])
            if forget else KEPT)]
        if mods["there"] and not too:
            lines.append(f"  - the downloaded mods, in {mods['path']} ({_size(mods['bytes'])})"
                         + (f" ({mods['problem']}: they cannot be moved from here)"
                            if mods["problem"] else ""))
        lines += ["", f"Moved into a folder \"before-start-over-<date>\" in {self.project_dir}:"]
        lines += [f"  - {name}: {what}" for name, what in reset.items()]
        if too:
            others = mods["others"]
            lines += ["", f"Moved from {mods['path']} to {mods['to']}:"]
            lines.append(f"  - the downloaded mods, {_size(mods['bytes'])} (delete them there "
                         "yourself to free the space)")
            if others:
                lines.append("  - with them, what is no mod: " + ", ".join(others[:MAX_SHOWN])
                             + (f" and {len(others) - MAX_SHOWN} more"
                                if len(others) > MAX_SHOWN else ""))
        if forget:
            lines += ["", ("Forgotten: the game folders. The games are not touched, and the "
                           "iemod-fetch.ini that names them is copied there.")]
        if not reset and not too and not forget:
            lines.append("  nothing: there is nothing chosen, planned or answered yet")
        self.text.setPlainText("\n".join(lines))
        installed = self.what["installed"]
        half = self.what.get("half_restored") or []
        said = [f"A restore of {name} stopped half-way: finish it first. Until then its folder "
                "cannot be forgotten." for name in half]
        if installed:
            said.append("; ".join(f"{name} has {count} component(s) installed"
                                  for name, count in installed.items())
                        + ". Starting over leaves the games as they are, and a new installation "
                          "needs them without mods: restore their backup"
                        + (" first. Once the folders are forgotten, it is not found from here."
                           if forget else ", before or after."))
        self.modded.setText("\n".join(said))
        self.modded.setVisible(bool(said))
        self.restore_button.setVisible(bool(said))
        self._buttons()
        room.fit(self, 680, 480, self.inside)          # what there is has come

    def begin(self) -> None:
        if self.working() or not self.start_button.isEnabled():
            return
        begin, folder, programs = self.services.begin, self.project_dir, self.programs
        mods = self.mods_too.isChecked() and self.mods_too.isEnabled()
        self.status.setText("Moving...")
        self._moving = True
        more = {"forget_games": True} if self.games_too.isChecked() else {}
        self._run(lambda: begin(folder, mods_too=mods, programs=programs, **more), self._begun)

    def _begun(self, done: dict) -> None:
        self._moving = False
        self._thread = None                     # moved: only the window is left to close
        self.started.emit(done)
        self.accept()

    def working(self) -> bool:
        return self._thread is not None

    def _run(self, call: Callable[[], Any], done: Callable[[Any], None]) -> None:
        self._thread = _in_thread(call, done, self._failed, self._finished, owner=self)
        self._buttons()

    def _failed(self, message: str) -> None:
        self.status.setText(message[:1].upper() + message[1:])

    def _finished(self) -> None:
        self._thread = None
        self._moving = False
        self._show()
        self._buttons()

    def _buttons(self) -> None:
        busy = self.working()
        something = bool(self.what) and not self.what.get("blocked") and bool(
            self.what["reset"] or self.games_too.isChecked() or (self.mods_too.isChecked() and self.mods_too.isEnabled()))
        self.start_button.setEnabled(not busy and something)
        self.restore_button.setEnabled(not busy)
        self.cancel_button.setEnabled(not self._moving)

    def reject(self) -> None:
        self.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._moving:                        # renames: over in a moment
            event.ignore()
            return
        self._cancel.set()                      # a look at a large folder stops
        event.accept()
        super().reject()
