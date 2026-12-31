"""
The wizard as app.main() runs it, installing with a stand-in mod_installer,
for test_close.py: `python close_child.py FOLDER close|signal`. FOLDER/ready
is written once mod_installer is at work; "close" then closes the window and
says yes to the question.
"""
import os
import pathlib
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE), os.path.dirname(os.path.dirname(HERE))]

import test_install as world_of  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402

import iemod_fetch_gui.app as app  # noqa: E402
import iemod_fetch_gui.window as window  # noqa: E402

folder, how = pathlib.Path(sys.argv[1]), sys.argv[2]
world = world_of.make_world(folder)
world_of.backed_up(world)


class Window(window.MainWindow):
    def __init__(self, project: str) -> None:
        super().__init__(project, load=lambda game, project: [], install=world["services"])
        self.install.confirm = lambda title, text: True
        self.confirm_close = lambda: True
        self.install.prepare("BG2EE", world_of.CHOSEN, {})
        self.stack.setCurrentIndex(4)
        QTimer.singleShot(0, self._start)

    def _start(self) -> None:
        if self.install._checking is not None:
            QTimer.singleShot(50, self._start)
            return
        self.install.install()
        self._watch()

    def _watch(self) -> None:
        if "Beginning normal" not in self.install.output.toPlainText():
            QTimer.singleShot(50, self._watch)
            return
        (folder / "ready").write_text("")
        if how == "close":
            self.close()


window.MainWindow = Window
sys.exit(app.main(["--project", str(folder)]))
