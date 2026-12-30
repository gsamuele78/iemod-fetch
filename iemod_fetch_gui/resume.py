"""
A project opened with choices in it (ADR-0098): what there is, said once when
another version opens it, and three ways on - go on, or a new installation with
the same game folders or with others. The wizard goes on from where a project was
on purpose; that was not to be seen, nor how to begin again.

A new installation is "Start over..." (ADR-0078), with the downloaded mods left
where they are: all it takes away is moved into a dated folder of the project.
Closing the window goes on for now, and the question comes again.
"""
import logging
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDialog, QPushButton, QVBoxLayout, QWidget

from iemod_fetch import api

from . import room
from .pages.install import RESTORE, _plain

_LOG = logging.getLogger("iemod_fetch.page")
NAMES = {"BGEE": "BG:EE", "BG2EE": "BG2:EE", "EET": "BG2:EE (becomes EET)"}
ELSEWHERE = ("Another window of iemod-fetch has this project open. To begin a new installation "
             "here, close that one first.")
KEEPS = ("A new installation deletes nothing: what was chosen, ordered and answered is moved into "
         "a dated folder of the project. The backups, the downloaded mods, WeiDU and mod_installer "
         "stay where they are.")


@dataclass
class ResumeServices:
    """What is called: the api, or a test's stand-ins."""
    look: Callable[[str], dict] = api.project_look
    used: Callable[[str], None] = api.project_used
    begin: Callable[..., dict] = api.start_over
    hold: Callable[[str], object | None] = api.hold_project


def chosen_text(seen: dict) -> str:
    """"Choices from <day>: 12 mods, 45 components."; "" when there are none."""
    if not seen.get("choices"):
        return ""
    when = f"Choices from {seen['when']}" if seen["when"] else "Choices made before"
    if seen["mods"] is None:
        return f"{when}."
    return f"{when}: {seen['mods']} mod(s), {seen['components']} component(s)."


def changes_text(seen: dict) -> list[str]:
    """What is not as it was, or has to be known before beginning again."""
    out = [f"The {NAMES.get(name, name)} folder is not there: {seen['folders'].get(name)}"
           for name in seen.get("missing") or []]
    out += [f"{NAMES.get(name, name)} was at patch {then}, and is at {now} now."
            for name, then, now in seen.get("patches") or []]
    if seen.get("unfinished"):
        done, total = seen["unfinished"]
        out.append(f"An installation stopped half-way: {done} of {total} components are done. "
                   "Continue to resume it.")
    if seen.get("installed"):
        games = ", ".join(f"{NAMES.get(name, name)} ({count})"
                          for name, count in seen["installed"].items())
        out.append(f"Components are installed in: {games}. A new installation needs the games "
                   f"without mods: \"{RESTORE}\", in the Game menu, before or after.")
    return out


class ResumeDialog(QDialog):
    started = Signal(dict)              # start_over's answer: the project begins again

    def __init__(self, parent: QWidget | None, project_dir: str, seen: dict, alone: bool,
                 services: ResumeServices, programs: dict[str, str]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Go on, or begin again?")
        self.setModal(True)
        self.project_dir, self.services, self.programs = project_dir, services, programs
        last = seen["version"]
        by = f"version {last}" if last else "an earlier version"
        lines = [f"This project was last used by {by}; this is {api.__version__}.",
                 chosen_text(seen)]
        if seen["game"]:
            lines.append("Game: " + seen["game"] + "".join(
                f"\n  {NAMES.get(name, name)}: {path}" for name, path in seen["folders"].items() if path))
        self.what = _plain("\n\n".join(lines))
        self.changes = _plain("\n\n".join(changes_text(seen)))
        self.changes.setVisible(bool(self.changes.text()))
        stopped = (f"An installation is at work ({seen['at_work']}): let it end before beginning "
                   "another.") if seen["at_work"] else "" if alone else ELSEWHERE
        self.status = _plain(stopped)
        self.go_on = QPushButton("Continue")
        self.same = QPushButton("New installation, same game folders")
        self.other = QPushButton("New installation, other game folders")
        self.go_on.setToolTip("Nothing changes: the choices are as you left them.")
        self.go_on.clicked.connect(self._go_on)
        self.same.clicked.connect(lambda: self._begin(False))
        self.other.clicked.connect(lambda: self._begin(True))
        for button in (self.same, self.other):
            button.setAutoDefault(False)
            button.setEnabled(not stopped)
        inside = QWidget()
        layout = QVBoxLayout(inside)
        layout.setContentsMargins(0, 0, 0, 0)
        for part in (self.what, self.changes, _plain(KEEPS), self.status):
            layout.addWidget(part)
        layout.addStretch(1)
        area = room.scrolled(inside)
        room.Follow(area)
        whole = QVBoxLayout(self)
        whole.addWidget(area, 1)
        whole.addWidget(room.Buttons([self.same, self.other, self.go_on]))
        self.go_on.setDefault(True)                     # Enter changes nothing
        self.go_on.setFocus()
        room.fit(self, 640, 0, inside)

    def _go_on(self) -> None:
        self._remember()
        self.accept()

    def _remember(self) -> None:
        try:
            self.services.used(self.project_dir)
        except Exception:                       # a folder that is read-only: asked again
            _LOG.exception("the version that uses the project could not be written down")

    def _begin(self, forget: bool) -> None:
        try:
            done = self.services.begin(self.project_dir, programs=self.programs,
                                       forget_games=forget)
        except Exception as exc:                # said, and the choices are as they were
            _LOG.exception("shown to the player")
            self.status.setText(f"It cannot begin again: {exc}")
            return
        self._remember()
        self.started.emit(done)
        self.accept()
