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

from PySide6.QtCore import QSize, QThread, QTimer, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from iemod_fetch import api

from . import room
from .pages.install import RESTORE, _plain
from .pages.mods import _in_thread

_LOG = logging.getLogger("iemod_fetch.page")
NAMES = {"BGEE": "BG:EE", "BG2EE": "BG2:EE", "EET": "BG2:EE (becomes EET)"}
ELSEWHERE = ("Another window of iemod-fetch has this project open. To begin a new installation "
             "here, close that one first.")
LOOK_AGAIN_MS = 2000        # while something else stands in the way of a new start
GOES_ON = "Nothing changes: the mods, the order and the answers are as you left them."
SAME = ("You choose the mods again. The game folders, the backups, the downloaded mods, WeiDU and "
        "mod_installer stay.")
OTHER = ("You choose the game folders and the mods again. The games themselves, the backups, the "
         "downloaded mods, WeiDU and mod_installer stay.")
ASIDE = ("Nothing is deleted: what a new installation takes away is moved into a dated folder of the "
         "project.")


@dataclass
class ResumeServices:
    """What is called: the api, or a test's stand-ins."""
    look: Callable[[str], dict] = api.project_look
    used: Callable[..., None] = api.project_used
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


def changes_text(seen: dict, resume: str = "go to the installation page to resume it") -> list[str]:
    """What is not as it was, or has to be known before beginning again.
    `resume`: how to go on with an install that stopped, from where this is said."""
    out = [f"A restore of {_name(name)} stopped half-way: the game is not whole. Finish it first, "
           f"with \"{RESTORE}\"." for name in seen.get("half_restored") or []]
    if seen.get("folders_in"):
        out.append(f"No game folder is set. Those used before are written in {seen['folders_in']}")
    if not seen.get("choices"):
        return out
    out += [f"The {_name(name)} folder is not there: {seen['folders'].get(name)}"
            for name in seen.get("missing") or []]
    out += [f"{_name(name)} was at patch {then}, and is at {now} now: the mods were chosen, and any "
            f"earlier backup was made, for {then}." for name, then, now in seen.get("patches") or []]
    if seen.get("unfinished"):
        done, total = seen["unfinished"]
        out.append(f"An installation stopped half-way, with {done} of {total} components done: "
                   f"{resume}.")
    out += [f"{_name(name)} has {count} component(s) installed. For a new installation, restore its "
            "backup first." for name, count in (seen.get("installed") or {}).items()]
    return out


def _name(game: str) -> str:
    return NAMES.get(game, game)


class ResumeDialog(QDialog):
    started = Signal(dict)              # start_over's answer: the project begins again
    restoreWanted = Signal()

    def __init__(self, parent: QWidget | None, project_dir: str, seen: dict,
                 services: ResumeServices, programs: dict[str, str],
                 alone: Callable[[], bool]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Go on, or begin again?")
        self.setModal(True)
        self.project_dir, self.services, self.programs = project_dir, services, programs
        self.alone, self.seen, self._alone = alone, seen, alone()
        self._thread: QThread | None = None
        self._looking: QThread | None = None
        self.what, self.changes, self.status = _plain(""), _plain(""), _plain("")
        self.restore_button = QPushButton(RESTORE)
        self.restore_button.clicked.connect(self.restoreWanted)
        self.go_on = QPushButton("Continue")
        self.same = QPushButton("New installation, same game folders")
        self.other = QPushButton("New installation, other game folders")
        self.go_on.clicked.connect(self._go_on)
        self.same.clicked.connect(lambda: self._begin(False))
        self.other.clicked.connect(lambda: self._begin(True))
        inside = QWidget()
        layout = QVBoxLayout(inside)
        layout.setContentsMargins(0, 0, 0, 0)
        restore = QHBoxLayout()
        restore.addWidget(self.restore_button)
        restore.addStretch(1)
        layout.addWidget(self.status)       # first: why a button is off, on a small screen too
        layout.addWidget(self.what)
        layout.addWidget(self.changes)
        layout.addLayout(restore)
        layout.addWidget(_plain(ASIDE))
        layout.addStretch(1)
        self.inside, self.area = inside, room.scrolled(inside)
        area = self.area
        area.setMinimumHeight(4 * self.fontMetrics().lineSpacing())
        room.Follow(area)
        question = _plain("What do you want to do?")
        font = question.font()
        font.setBold(True)
        question.setFont(font)
        whole = QVBoxLayout(self)
        whole.setSpacing(4)
        whole.addWidget(question)                       # first, and never scrolled away
        whole.addWidget(area, 1)
        for button, says in ((self.go_on, GOES_ON), (self.same, SAME), (self.other, OTHER)):
            button.setAutoDefault(False)
            button.setAccessibleDescription(says)
            row = QHBoxLayout()
            row.addWidget(button)
            row.addStretch(1)
            whole.addLayout(row)
            whole.addWidget(_plain(says))
        self.go_on.setDefault(True)                     # Enter changes nothing
        self.go_on.setFocus()
        # another window closed, an install ended: seen without being asked
        self.again = QTimer(self)
        self.again.setSingleShot(True)                  # the next when this one has answered
        self.again.setInterval(LOOK_AGAIN_MS)
        self.again.timeout.connect(self.look)
        self._show()

    def look(self) -> None:
        """What there is now: again after a restore, or while something else
        stands in the way. Not in the window's thread: a folder may be slow."""
        if self.working() or self._looking is not None:
            return
        look, folder, alone = self.services.look, self.project_dir, self.alone
        self._looking = _in_thread(lambda: (look(folder), alone()), self._looked, self._not_looked,
                                   self._look_ended, owner=self)

    def _looked(self, answer: tuple[dict, bool]) -> None:
        if not self.working() and answer != (self.seen, self._alone):
            self.seen, self._alone = answer
            self._show()

    def _not_looked(self, message: str) -> None:
        _LOG.error("what is in the project could not be looked at: %s", message)

    def _look_ended(self) -> None:
        self._looking = None
        if self._stopped and self.isVisible() and not self.working():
            self.again.start()

    def _show(self) -> None:
        seen, last = self.seen, self.seen["version"]
        by = f"version {last}" if last else "an earlier version"
        lines = [f"This project was last used by {by}; this is {api.__version__}.",
                 chosen_text(seen)]
        if seen["game"]:
            lines.append("Game: " + seen["game"] + "".join(
                f"\n  {_name(name)}: {path}" for name, path in seen["folders"].items() if path))
        self.what.setText("\n\n".join(filter(None, lines)))
        self.changes.setText("\n\n".join(changes_text(seen, "Continue, and resume it on the "
                                                       "installation page")))
        self.changes.setVisible(bool(self.changes.text()))
        self.restore_button.setVisible(bool(seen["installed"] or seen["half_restored"]))
        stopped = (f"An installation is at work ({seen['at_work']}): let it end before beginning "
                   f"another. {api.NEVER_ENDS}") if seen["at_work"] else "" if self._alone else ELSEWHERE
        self.status.setText(stopped)
        self.status.setVisible(bool(stopped))
        self._stopped = bool(stopped)
        if stopped:
            self.again.start()
        else:
            self.again.stop()
        self._buttons()
        self._fit()

    def _fit(self) -> None:
        """As high as what it says at this width: the text below the scroll
        area asks for more at the narrow width Qt would guess. It only grows."""
        whole, inside = self.layout(), self.inside.layout()
        if whole is None or inside is None:
            return
        whole.activate()
        inside.activate()
        sides = whole.contentsMargins()
        width = max(640, whole.totalMinimumSize().width())
        high = (whole.totalHeightForWidth(width) - self.area.sizeHint().height()
                + inside.totalHeightForWidth(width - sides.left() - sides.right()))
        asked = QSize(width, high)
        if self.isVisible():
            asked = asked.expandedTo(self.size())
        self.resize(room.bounded(asked, room.available(self if self.isVisible() else self.parentWidget())))
        self.setSizeGripEnabled(True)

    def working(self) -> bool:
        return self._thread is not None

    def _buttons(self) -> None:
        free = not self.working()
        self.go_on.setEnabled(free)
        self.restore_button.setEnabled(free)
        self.same.setEnabled(free and not self._stopped)
        # without the folders a restore cut short could not be finished
        self.other.setEnabled(free and not self._stopped and not self.seen["half_restored"])

    def _go_on(self) -> None:
        self._remember()
        self.accept()

    def _remember(self) -> None:
        try:
            self.services.used(self.project_dir)
        except Exception:                       # a folder that is read-only: asked again
            _LOG.exception("the version that uses the project could not be written down")

    def _begin(self, forget: bool) -> None:
        if self.working():
            return
        begin, folder, programs = self.services.begin, self.project_dir, self.programs
        self.again.stop()
        self._thread = _in_thread(
            lambda: begin(folder, programs=programs, forget_games=forget),
            self._begun, self._failed, self._finished, owner=self)
        self._buttons()

    def _begun(self, done: dict) -> None:
        self._thread = None                     # moved: only the window is left to close
        self._remember()
        self.started.emit(done)
        self.accept()

    def _failed(self, message: str) -> None:    # the choices are as they were
        self.status.setText(f"It cannot begin again: {message}")
        self.status.show()
        self.area.verticalScrollBar().setValue(0)

    def _finished(self) -> None:
        self._thread = None
        if self.isVisible():
            self._buttons()
            self._fit()

    def reject(self) -> None:
        if not self.working():                  # a few renames: over in a moment
            super().reject()
