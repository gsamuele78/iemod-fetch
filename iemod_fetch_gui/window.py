"""
The main window: BWS-NG's layout - the phases down the left, the current one
on the right, Back and Next below. A phase is entered only when the one
before it is complete; leaving it saves what it decided.
"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMainWindow, QMessageBox, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from iemod_fetch import api

from iemod_fetch_gui import text as qtext

from .pages.download import DownloadPage, Downloader, download_project
from .pages.game import GamePage
from .pages.mods import Checker, Loader, ModsPage, find_conflicts, load_choices
from .pages.install import RESTORE, InstallPage, Services
from .pages.order import OrderPage, Planner, Previewer, plan_selection, preview_selection
from .restore import RestoreDialog, RestoreServices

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
              "closes once they have stopped.")


class MainWindow(QMainWindow):
    def __init__(self, project_dir: str, load: Loader = load_choices,
                 check: Checker = find_conflicts, plan: Planner = plan_selection,
                 download: Downloader = download_project,
                 preview: Previewer = preview_selection,
                 install: Services | None = None,
                 restore: RestoreServices | None = None) -> None:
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

        self.phases = QListWidget()
        self.phases.setFixedWidth(200)
        for number, name in enumerate(PHASES, start=1):
            self.phases.addItem(QListWidgetItem(f"{number}  {name}"))
        self.phases.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.phases.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.game = GamePage(project_dir)
        self.mods = ModsPage(project_dir, load, check)
        self.order = OrderPage(project_dir, plan, preview)
        self.download = DownloadPage(project_dir, download)
        self.install = InstallPage(project_dir, install)
        self.pages: list[QWidget] = [self.game, self.mods, self.order, self.download,
                                     self.install]
        self.stack = QStackedWidget()
        for page in self.pages:
            self.stack.addWidget(page)

        self.back = QPushButton("< Back")
        self.next = QPushButton("Next >")
        self.back.clicked.connect(self.go_back)
        self.next.clicked.connect(self.go_next)
        self.game.completeChanged.connect(lambda _complete: self._refresh())
        self.mods.completeChanged.connect(lambda _complete: self._refresh())
        self.order.completeChanged.connect(lambda _complete: self._refresh())
        self.order.turn_off.connect(self._turn_off)
        self.download.completeChanged.connect(lambda _complete: self._refresh())
        self.install.completeChanged.connect(lambda _complete: self._refresh())
        self.install.restoreWanted.connect(self.open_restore)
        self.restore_action = QAction(RESTORE, self)
        self.restore_action.triggered.connect(self.open_restore)
        self.menuBar().addMenu("&Game").addAction(self.restore_action)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.back)
        buttons.addWidget(self.next)
        right = QVBoxLayout()
        right.addWidget(self.stack, 1)
        right.addLayout(buttons)
        body = QHBoxLayout()
        body.addWidget(self.phases)
        body.addLayout(right, 1)
        central = QWidget()
        central.setLayout(body)
        self.setCentralWidget(central)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)      # paths
        self.statusBar().addWidget(self.status, 1)
        self._refresh()

    @property
    def current(self) -> int:
        return int(self.stack.currentIndex())

    def go_next(self) -> None:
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
            self.mods.start(self.game.game() or "EET")
        elif self.current == 1:
            try:
                path = self.mods.save()
            except Exception as exc:     # refused by selection.json's own checks
                qtext.critical(self, "Cannot save the selection", str(exc))
                return
            self.status.setText(f"saved {path}")
            self.order.start(self.mods.game, self.mods.chosen(), self.mods.labels())
        elif self.current == 2:
            self.download.prepare((self.mods.game, tuple(self.mods.chosen())))
        elif self.current == 3:
            self.install.prepare(self.mods.game, self.mods.chosen(), self.mods.labels())
        if self.current + 1 < len(self.pages):
            self.stack.setCurrentIndex(self.current + 1)
        self._refresh()

    def _turn_off(self, keys: list) -> None:
        """A fix on the order page turns components off (M5b item 32): they
        are unticked on the mods page, the selection saved and planned again."""
        self.mods.deselect([tuple(key) for key in keys])
        try:
            path = self.mods.save()
        except Exception as exc:     # refused by selection.json's own checks
            qtext.critical(self, "Cannot save the selection", str(exc))
            return
        self.status.setText(f"saved {path}")
        self.order.start(self.mods.game, self.mods.chosen(), self.mods.labels())

    def busy(self) -> bool:
        """A download, backup or install is running: the selection must not change."""
        return self.download.running() or self.install.running()

    def open_restore(self) -> None:
        """The games brought back to a backup (ADR-0078), from any page."""
        if self.busy() or self.restoring is not None:
            return
        dialog = RestoreDialog(self, self.project_dir, self.restore_services)
        self.restoring = dialog
        dialog.restored.connect(self.install.after_restore)
        dialog.finished.connect(self._restore_closed)
        dialog.open()

    def _restore_closed(self, _result: int) -> None:
        if self.restoring is not None:
            self.restoring.deleteLater()
            self.restoring = None
        if self.install.wanted is not None and not self.install.running() and not self.quitting:
            self.install.refresh()       # finished or not, what it said may no longer hold
        self._refresh()

    def writing(self) -> bool:
        """The game folders are being changed: by an install or by a restore."""
        return self.install.installing() or (self.restoring is not None
                                             and self.restoring.writing())

    def go_back(self) -> None:
        if self.current > 0 and not self.busy():
            self.stack.setCurrentIndex(self.current - 1)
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
        box.exec()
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
        self.restore_action.setEnabled(not self.busy())
        self.next.setEnabled(complete and self.current + 1 < len(self.pages))
        for row in range(self.phases.count()):
            item = self.phases.item(row)
            reachable = row <= self.current
            item.setFlags(Qt.ItemFlag.ItemIsEnabled if reachable else Qt.ItemFlag.NoItemFlags)
            font = item.font()
            font.setBold(row == self.current)
            item.setFont(font)
