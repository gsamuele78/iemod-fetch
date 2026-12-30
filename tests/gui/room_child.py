"""
The wizard started as app.main starts it, on the screens the test describes:
does the steps it is given, says where the window is, and quits.
"""
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), os.path.dirname(HERE)]

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from iemod_fetch_gui import app  # noqa: E402


def main() -> int:
    project, steps = sys.argv[1], sys.argv[2:]
    os.makedirs(project, exist_ok=True)
    qt = QApplication([])

    def act() -> None:
        from iemod_fetch_gui import room
        from iemod_fetch_gui.window import MainWindow
        window = next(w for w in qt.topLevelWidgets() if isinstance(w, MainWindow))
        said = {}
        for step in steps:
            name, _, value = step.partition(":")
            if name in ("move", "resize"):
                getattr(window, name)(*map(int, value.split(",")))
            elif name == "maximize":
                window.showMaximized()
            elif name == "normal":
                window.showNormal()
            elif name == "dialogs":
                from gui.test_room import dialogs
                said["dialogs"] = {}
                for title, dialog in dialogs(project).items():
                    dialog.show()
                    qt.processEvents()
                    said["dialogs"][title] = [dialog.width(), dialog.height()]
                    dialog.close()
            qt.processEvents()
        frame, screen = window.frameGeometry(), room.available(window)
        said.update(size=[window.width(), window.height()], at=[window.x(), window.y()],
                    frame=[frame.x(), frame.y(), frame.width(), frame.height()],
                    maximized=window.isMaximized(), screen=[screen.width(), screen.height()])
        print(json.dumps(said), flush=True)
        window.close()

    def tried() -> None:
        try:
            act()
        except Exception:           # said to the test, which would wait for a minute
            traceback.print_exc()
            os._exit(1)

    QTimer.singleShot(50, tried)
    return app.main(["--project", project])


if __name__ == "__main__":
    sys.exit(main())
