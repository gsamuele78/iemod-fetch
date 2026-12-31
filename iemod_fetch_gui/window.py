"""
The main window: BWS-NG's layout - the phases down the left, the current one
on the right, Back and Next below. A phase is entered only when the one
before it is complete; leaving it saves what it decided.
"""

import contextlib
import logging
import os

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QCloseEvent
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMainWindow, QMessageBox, QPushButton,
                               QVBoxLayout, QWidget)

from iemod_fetch import api

from iemod_fetch_gui import room
from iemod_fetch_gui import text as qtext
from iemod_fetch_gui.opening import open_outside

from .pages.download import DownloadPage, Downloader, download_project
from .pages.game import GamePage
from .pages.mods import Checker, Loader, ModsPage, find_conflicts, load_choices
from .pages.install import RESTORE, InstallPage, Services
from .pages.order import OrderPage, Planner, Previewer, plan_selection, preview_selection
from .resume import ELSEWHERE, ResumeDialog, ResumeServices, changes_text, chosen_text
from .restore import RestoreDialog, RestoreServices
from .startover import START_OVER, StartOverDialog, StartOverServices

_LOG = logging.getLogger("iemod_fetch.window")

# BWS-NG's order (ADR-0031). Its download and extraction are one step per mod
# in the engine, so one page here (ADR-0039); installing is M4's (ADR-0045).
PHASES = ["Game and folders", "Mod selection", "Install order",
          "Download and extraction", "Installation"]
# mod_installer has its grace (10 s) before it is killed; after this long it is said
STOP_LIMIT_S = 60
CLOSE_TITLE = "Close during the installation?"
CLOSE_TEXT = ("An installation is running.\n\nCancelling it stops mod_installer and WeiDU "
              "now (a few seconds to end, then they are killed): the component being "
              "installed may be left half done in the game folder. To get the game back "
              f"as it was, use \"{RESTORE}\" on this page.\n\nThe window "
              "closes once they have stopped.\n\nCancel the install and close?")


WAITING = ("Waiting: the mods list and the names chosen are being read again, with what "
           "was downloaded.")
NOTHING = ("The mod list could not be loaded: the saved choice is as it was. "
           "Go back to the first page and press Next: it is loaded again.")

class MainWindow(QMainWindow):
    def __init__(self, project_dir: str, load: Loader = load_choices,
                 check: Checker = find_conflicts, plan: Planner = plan_selection,
                 download: Downloader = download_project,
                 preview: Previewer = preview_selection,
                 install: Services | None = None,
                 restore: RestoreServices | None = None,
                 over: StartOverServices | None = None,
                 resume: ResumeServices | None = None) -> None:
        super().__init__()
        # Before anything is drawn: the TLS context every download shares
        # reads Windows' certificate store holding the GIL (ADR-0048). Built
        # in a download's thread, it froze this window 50-240 ms.
        api.prepare_https()
        self.project_dir = project_dir
        self.setWindowTitle(f"iemod-fetch {api.__version__} - {project_dir}")
        self.resize(960, 640)
        self.quitting = False       # the system ends the program: nothing is asked
        self._closing = False       # the player said yes: waiting for the install
        self.restore_services = restore
        self.restoring: RestoreDialog | None = None      # its window, while it is open
        self.over_services = over
        self.resume_services = resume or ResumeServices()
        self.asking: ResumeDialog | None = None         # the question at the start
        self._held: object | None = None                # this project, as open here
        self.starting: StartOverDialog | None = None
        self._made = (load, check, plan, preview, download, install)    # for new pages

        self.phases = QListWidget()
        # the names may be cut in a narrow window: the numbers stay
        self.phases.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.phases.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.phases.setMinimumWidth(20)     # a list's own least is 70: `_widths` says it
        for number, name in enumerate(PHASES, start=1):
            step = QListWidgetItem(f"{number}  {name}")
            step.setToolTip(qtext.plain_tip(name))
            self.phases.addItem(step)
        self.phases.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.phases.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.stack = room.Stack()
        self._make_pages()
        self.page_area = room.scrolled(self.stack)
        room.Follow(self.page_area)
        self.install.view = self.page_area

        self.back = QPushButton("< Back")
        self.next = QPushButton("Next >")
        self.back.clicked.connect(self.go_back)
        self.next.clicked.connect(self.go_next)
        self.restore_action = QAction(RESTORE, self)
        self.restore_action.triggered.connect(self.open_restore)
        self.over_action = QAction(START_OVER, self)
        self.over_action.triggered.connect(self.open_start_over)
        self.report_action = QAction("Save diagnostic report...", self)
        self.report_action.triggered.connect(self.save_report)
        menu = self.menuBar().addMenu("&Game")
        for action in (self.restore_action, self.over_action, self.report_action):
            menu.addAction(action)

        self.log_button = QPushButton("Open the log folder")
        self.log_button.setToolTip(qtext.plain_tip(
            f"What the program did, names removed: {api.log_folder()}"))
        self.log_button.clicked.connect(self.open_log_folder)
        buttons = QHBoxLayout()
        buttons.addWidget(self.log_button)
        buttons.addStretch(1)
        buttons.addWidget(self.back)
        buttons.addWidget(self.next)
        side = QWidget()
        right = QVBoxLayout(side)
        right.setContentsMargins(0, 0, 0, 0)
        right.addWidget(self.page_area, 1)
        right.addLayout(buttons)        # outside what scrolls: always in sight
        self.body = room.Body(self.phases, side, self._widths)
        self.stack.currentChanged.connect(self._page_changed)
        self.stack.grown.connect(self.body.share)
        central = QWidget()
        QHBoxLayout(central).addWidget(self.body)
        self.setCentralWidget(central)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)      # paths
        self.statusBar().addWidget(self.status, 1)
        self._refresh()

    def _widths(self) -> tuple[int, int, int]:
        """For `room.Body`: the least of the steps, all of them, the page's need."""
        frame = 2 * self.phases.frameWidth()
        letter = self.phases.fontMetrics().averageCharWidth()
        return (4 * letter + frame, self.phases.sizeHintForColumn(0) + 2 * letter + frame,
                self.stack.minimumSizeHint().width() + room.bar_width(self))

    def _page_changed(self, _index: int) -> None:
        self.page_area.to_top()
        self.page_area.horizontalScrollBar().setValue(0)

    def open_log_folder(self) -> None:
        where = api.log_folder()
        with contextlib.suppress(OSError):
            os.makedirs(where, exist_ok=True)
        self.status.setText(f"Log folder: {where}")     # whatever the desktop does with it
        open_outside(QUrl.fromLocalFile(where), self, lambda: qtext.information(
            self, "The log folder", f"It could not be opened from here. It is:\n{where}"))

    def _make_pages(self) -> None:
        """The five pages, as the project's files make them."""
        load, check, plan, preview, download, install = self._made
        folder = self.project_dir
        self.game = GamePage(folder)
        self.mods = ModsPage(folder, load, check)
        self.order = OrderPage(folder, plan, preview)
        self.download = DownloadPage(folder, download)
        self.install = InstallPage(folder, install)
        self.pages: list[QWidget] = [self.game, self.mods, self.order, self.download,
                                     self.install]
        if hasattr(self, "page_area"):          # started over: the area is there already
            self.install.view = self.page_area
        for page in self.pages:
            self.stack.addWidget(page)
        self.download.finished.connect(self.mods.reload)     # ADR-0096
        self.mods.namesSettled.connect(self._names_settled)
        self._resave = False            # the names were checked while a download ran
        self.download.finished.connect(self._resave_if_due)     # after the reload
        self.mods.loaded.connect(self._resave_if_due)
        self._arrived = False           # mods came whose own rules the order has not read
        self.download.finished.connect(self._mods_arrived)
        self.mods.loaded.connect(self._plan_if_due)
        self.install.finished.connect(self._plan_if_due)       # it waited for what ran
        for signal in (self.game.completeChanged, self.mods.completeChanged,
                       self.order.completeChanged, self.download.completeChanged,
                       self.install.completeChanged):
            signal.connect(lambda _complete: self._refresh())
        self.game.startOver.connect(self.open_start_over)
        self.order.turn_off.connect(self._turn_off)
        self.install.restoreWanted.connect(self.open_restore)
        self.install.overWanted.connect(self.open_start_over)
        self.install.removeWanted.connect(self._leave_out)
        self.install.endWanted.connect(self._add_end)
        self.install.forgetWanted.connect(self._forget_absent)
        self.download.forgetWanted.connect(self._forget_absent)
        self.mods.forgotten.connect(self._forgotten)
        self.mods.loaded.connect(self._tell_absent)     # after a download too
        self.install.takeOutWanted.connect(self._take_out)
        self.install.putBackWanted.connect(self._put_back)

    def open_start_over(self) -> None:
        """A new installation in this project (ADR-0078), from any page."""
        if self.busy() or self.starting is not None or self.restoring is not None:
            return
        if not self.alone():
            qtext.information(self, "Start over", ELSEWHERE)
            return
        dialog = StartOverDialog(self, self.project_dir, self.over_services,
                                 self.install.programs())
        self.starting = dialog
        dialog.restoreWanted.connect(self.open_restore)
        dialog.started.connect(self._started_over)
        dialog.finished.connect(self._start_over_closed)
        dialog.open()

    def _start_over_closed(self, _result: int) -> None:
        if self.starting is not None:
            self.starting.deleteLater()
            self.starting = None

    def _started_over(self, done: dict) -> None:
        """New pages: what the old ones held in memory was of the old choice.
        Only the first page, typed on and maybe not saved, where the programs
        are and what a game was restored to go on."""
        old, given, restored = self.pages, self.install.given, self.install.restored
        first = self.game
        self._make_pages()
        self.game.take(first)
        if done.get("forgot"):
            self.game.forget_folders()
        self.install.given.update(given)
        self.install.restored.update(restored)
        for page in old:
            self.stack.removeWidget(page)
            page.deleteLater()
        self.stack.setCurrentIndex(0)
        where = [place for place in (done["aside"], done["mods"]) if place]
        self.status.setText("Started over. What there was is in " + " and ".join(where)
                            if where else "Started over.")
        self._say_before()
        self._refresh()

    def alone(self) -> bool:
        """Whether no other window has this project open; from then on it is
        held as open here, until the program ends."""
        if self._held is None:
            self._held = self.resume_services.hold(self.project_dir)
        return self._held is not None

    def ask_resume(self) -> None:
        """Once, when the program starts: a project with choices in it that
        another version used last is not gone on with in silence (ADR-0098)."""
        self.alone()                            # held as open here from now on
        seen = self._say_before()
        if not seen.get("choices") or not seen.get("other_version"):
            return
        self.asking = ResumeDialog(self, self.project_dir, seen, self.resume_services,
                                   self.install.programs(), self.alone)
        self.asking.started.connect(self._started_over)
        self.asking.restoreWanted.connect(self.open_restore)
        self.asking.finished.connect(self._asked)
        self.asking.open()

    def _asked(self, _result: int) -> None:
        if self.asking is not None:
            self.asking.deleteLater()
            self.asking = None

    def _say_before(self) -> dict:
        """On the first page, what was chosen before and what changed since."""
        try:
            seen = self.resume_services.look(self.project_dir)
        except Exception:                   # a check that fails stops nothing
            _LOG.exception("what is in the project could not be looked at")
            seen = {}
        self.game.say_before("\n".join(filter(None, [chosen_text(seen), *changes_text(seen)])))
        return seen

    @property
    def current(self) -> int:
        return int(self.stack.currentIndex())

    def go_next(self) -> None:
        if self._waiting() or self._list_lost() or self.mods.look.running():
            self._refresh()
            return
        if self.current == 0:
            if not self.game.check()["ok"]:      # what is typed now, not before
                self._refresh()
                return
            try:
                path = self.game.save()
            except Exception as exc:     # an unwritable folder, a bad value
                qtext.critical(self, "Cannot save the project", str(exc))
                return
            self.status.setText(f"saved {path}")
            with contextlib.suppress(Exception):     # it asks again the next time
                self.resume_services.used(self.project_dir)
            self.mods.start(self.game.game() or "EET")
        elif self.current == 1:
            if not self._save_selection():
                return
            self.order.start(self.mods.game, self.mods.chosen(), self.mods.shown_names())
        elif self.current == 2:
            self._prepare_download()
        elif self.current == 3:
            self._prepare_install()
        if self.current + 1 < len(self.pages):
            self.stack.setCurrentIndex(self.current + 1)
        self._refresh()

    def _waiting(self) -> bool:
        """Past the mods page, nothing goes on while it reads what was chosen."""
        return self.current >= 1 and self.mods.settling()

    def _list_lost(self) -> bool:
        """Past the mods page, the list could not be loaded again: nothing is
        chosen, and an install of nothing is not opened."""
        return self.current >= 2 and self.mods.failed

    def _resave_if_due(self) -> None:
        if self._resave and not self.mods.settling():
            self._names_settled()

    def _mods_arrived(self) -> None:
        self._arrived = True
        self._plan_if_due()

    def _plan_if_due(self) -> None:
        """The order was planned before the mods were here, and their own tp2s
        say what goes before what: planned again once the list is read, on the
        order page's thread, and not at all when they change nothing."""
        if self._arrived and self.current >= 2 and not (
                self.mods.settling() or self.mods.failed or self.busy()):
            self._arrived = False
            self.order.start(self.mods.game, self.mods.chosen(), self.mods.shown_names(), came=True)

    def _names_settled(self) -> None:
        """The downloaded mods' names were checked after the player went on:
        what was saved, planned and looked at is made again."""
        if self.current < 2:
            return                              # saved when the page is left
        self._resave = self.busy()
        if self._resave:
            return                              # saved when what runs has ended
        if not self.mods.chosen():
            self.stack.setCurrentIndex(1)
        elif self._save_and_plan(chosen=False) and self.pages[self.current] is self.install:
            self._prepare_install()
        self._refresh()

    def _save_selection(self, chosen: bool = True) -> bool:
        """`chosen`: by the player. What changed is then chosen for the games
        as they are now, and their earlier patch is said no more (ADR-0098)."""
        before = self._selection_text()
        try:
            path = self.mods.save()
        except Exception as exc:     # refused by selection.json's own checks
            qtext.critical(self, "Cannot save the selection", str(exc))
            return False
        self.status.setText(f"saved {path}")
        if chosen and self._selection_text() != before:
            with contextlib.suppress(Exception):
                self.resume_services.used(self.project_dir, chosen_now=True)
        return True

    def _selection_text(self) -> bytes:
        try:
            with open(os.path.join(self.project_dir, api.SELECTION_FILE), "rb") as fh:
                return fh.read()
        except OSError:
            return b""

    def _leave_out(self, keys: list, chosen: bool = True) -> None:
        """The components WeiDU would leave out, unticked from the install
        page: the selection saved, planned and looked at again."""
        if self._turn_off(keys, chosen):
            self._prepare_install()
            self._refresh()

    def _prepare_install(self) -> None:
        self.install.prepare(self.mods.game, self.mods.chosen(), self.mods.labels(),
                             self.mods.hidden_by_language(), self.mods.absent())

    def _prepare_download(self) -> None:
        self.download.prepare((self.mods.game, tuple(self.mods.chosen())))
        self._tell_absent()

    def _tell_absent(self) -> None:
        """What is kept in the selection and in no plan, on the pages past the
        mods one: it would be downloaded, and left out in silence."""
        self.download.tell_absent(self.mods.absent(), known=not self.mods.failed)

    def _forget_absent(self) -> None:
        """The player's word, on a page past the mods one."""
        if self.busy() or self.mods.settling() or self.mods.failed:
            return
        self.mods.forget_absent()               # _forgotten follows
        self._save_selection()

    def _forgotten(self, gone: list) -> None:
        """On whichever page it was said: the rows that failed for it go too."""
        self.download.drop(gone)
        self._tell_absent()
        self.install.tell_absent(self.mods.absent())
        self._refresh()

    def _add_end(self) -> None:
        """EET_end added from the install page: saved, planned and looked at
        again; back on the download page when its files are not here yet."""
        if self.busy() or not self.mods.add_end() or not self._save_and_plan():
            return
        if self.mods.end_is_here():
            self._prepare_install()
        else:
            self._prepare_download()
            self.stack.setCurrentIndex(self.pages.index(self.download))
            self.status.setText("EET_end was added, and is not downloaded yet: download it "
                                "here, then go on.")
        self._refresh()

    def _take_out(self, items: list) -> None:
        """Components whose copy cannot run on the game's patch, taken out by
        the program (ADR-0093): written down first. Where they cannot be, they
        stay: "put back" would be forgotten, and they would go each time. An
        answer that comes when the player has left the page, or while something
        runs, is not acted on: the page looks again when it is entered."""
        if self.busy() or self.pages[self.current] is not self.install:
            return
        try:
            api.take_out(self.project_dir, items)
        except Exception as exc:
            _LOG.exception("what is taken out could not be written down")
            self.install.not_taken_out(str(exc))
            return
        self._leave_out([pair for item in items for pair in item["chosen"]], chosen=False)

    def _put_back(self, items: list) -> None:
        if self.mods.put_back(items) and self._save_and_plan():
            self._prepare_install()
            self._refresh()

    def _turn_off(self, keys: list, chosen: bool = True) -> bool:
        """A fix on the order page turns components off (M5b item 32): they
        are unticked on the mods page, the selection saved and planned again."""
        self.mods.deselect([tuple(key) for key in keys])
        return self._save_and_plan(chosen)

    def _save_and_plan(self, chosen: bool = True) -> bool:
        if not self._save_selection(chosen):
            return False
        came, self._arrived = self._arrived, False
        self.order.start(self.mods.game, self.mods.chosen(), self.mods.shown_names(), came)
        return True

    def busy(self) -> bool:
        """A download, backup or install is running: the selection must not change."""
        return (self.download.running() or self.install.running()
                or self.mods.look.running())

    def open_restore(self) -> None:
        """The games brought back to a backup (ADR-0078), from any page."""
        if self.busy() or self.restoring is not None:
            return
        # over the window it was asked in: "Start over..." has its button too
        dialog = RestoreDialog(self.starting or self.asking or self, self.project_dir, self.restore_services)
        self.restoring = dialog
        dialog.restored.connect(self.install.after_restore)
        dialog.finished.connect(self._restore_closed)
        dialog.open()

    def save_report(self) -> None:
        """The last install's, from any page: what went wrong may be what keeps
        the installation page out of reach. It is said where the player is."""
        page = self.install

        def told() -> None:
            page.finished.disconnect(told)
            if self.pages[self.current] is not page:
                qtext.information(self, "Diagnostic report", page.report_state.text())
        if not self.busy():
            page.save_report()
            if page.running():
                page.finished.connect(told)

    def _restore_closed(self, _result: int) -> None:
        if self.restoring is not None:
            self.restoring.deleteLater()
            self.restoring = None
        if self.install.wanted is not None and not self.install.running() and not self.quitting:
            self.install.refresh()       # finished or not, what it said may no longer hold
        if self.starting is not None:           # the game may have no mods now
            self.starting.look()
        if self.asking is not None:
            self.asking.look()
        self.game.check()                       # a game with mods may be a clean one now
        if self.current == 0:
            self._say_before()
        self._refresh()

    def writing(self) -> bool:
        """The game folders are being changed: by an install or by a restore."""
        return self.install.installing() or (self.restoring is not None
                                             and self.restoring.writing())

    def go_back(self) -> None:
        if self.current > 0 and not self.busy():
            self.stack.setCurrentIndex(self.current - 1)
            if self.current == 0:
                self._say_before()
        self._refresh()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Closing during an install is asked first; the window goes only once
        mod_installer and WeiDU have ended (ADR-0074)."""
        if self.restoring is not None and self.restoring.working() and not self.quitting:
            event.ignore()               # its own window asks, stops and waits
            self.restoring.close()
            return
        if self.quitting or not self.install.installing():
            event.accept()
            return
        event.ignore()
        if self._closing:
            return
        if not self.install.cancelling() and not self.confirm_close():
            return
        if not self.install.installing():      # it ended while the question was up
            QTimer.singleShot(0, self.close)
            return
        self._closing = True
        self.status.setText("Stopping the installation: the window closes when "
                            "mod_installer and WeiDU have stopped...")
        self.install.finished.connect(self.close)
        self.install.stop_to_close()
        QTimer.singleShot(STOP_LIMIT_S * 1000, self._still_stopping)

    def confirm_close(self) -> bool:
        """True to cancel the install and close (a test answers instead)."""
        box = QMessageBox(QMessageBox.Icon.Warning, CLOSE_TITLE, CLOSE_TEXT, parent=self)
        cancel = box.addButton("Cancel the install and close",
                               QMessageBox.ButtonRole.DestructiveRole)
        keep = box.addButton("Keep installing", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(keep)
        room.hold(box, "The component being installed may be left half done in the "
                       "game folder.").exec()
        return box.clickedButton() is cancel

    def _still_stopping(self) -> None:
        if self.install.installing():
            self.status.setText(f"mod_installer or WeiDU has not stopped after "
                                f"{STOP_LIMIT_S} s. The window closes as soon as they "
                                "have: do not turn the computer off.")

    def _refresh(self) -> None:
        page = self.pages[self.current]
        complete = getattr(page, "is_complete", lambda: True)()
        # the selection must not change under a running download
        self.back.setEnabled(self.current > 0 and not self.busy())
        for action in (self.restore_action, self.over_action):
            action.setEnabled(not self.busy())
        self.report_action.setEnabled(
            not self.busy() and self.install.services.has_diagnostics(self.project_dir))
        if self._waiting():
            complete = False
            self.status.setText(WAITING)
        elif self._list_lost():
            complete = False
            self.status.setText(NOTHING)
        elif self.status.text() in (WAITING, NOTHING):
            self.status.setText("")
        self.next.setEnabled(complete and self.current + 1 < len(self.pages))
        for row in range(self.phases.count()):
            item = self.phases.item(row)
            reachable = row <= self.current
            item.setFlags(Qt.ItemFlag.ItemIsEnabled if reachable else Qt.ItemFlag.NoItemFlags)
            font = item.font()
            font.setBold(row == self.current)
            item.setFont(font)
