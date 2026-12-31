"""The application: arguments, the QApplication and the main window."""
import argparse
import contextlib
import os
import signal
import sys
import time
from typing import cast

from iemod_fetch import api


def default_project() -> str:
    """The current folder; in a Flatpak, a folder in the app's own data
    (~/.var/app/<id>/data/project), which the sandbox keeps: its home and
    the folder it was started from are not kept, and the mods downloaded
    into a project would vanish with the sandbox (review of #135)."""
    if api.sandbox():
        folder = os.path.join(api.sandbox_data(), "project")
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as error:
            raise SystemExit(f"iemod-fetch-gui: no project folder {folder}: {error}; "
                             f"give one with --project") from error
        return folder
    return os.getcwd()


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="iemod-fetch-gui",
        description="The iemod-fetch wizard. Its project folder holds the "
                    f"{api.PROJECT_FILE} the command line reads too.")
    parser.add_argument("--project", default=None,
                        help="project folder (default: the current folder; in a "
                             "Flatpak, ~/.var/app/<id>/data/project)")
    parser.add_argument("--version", action="version",
                        version=f"iemod-fetch-gui {api.__version__}")
    parser.add_argument("--check", action="store_true",
                        help="open the window and close it at once: proves a build "
                             "starts, Qt included (exit 0, prints 'ok')")
    parser.add_argument("--check-https", action="store_true",
                        help="make one verified https request, with no window: says whether "
                             "this system's certificates are found (exit 0, prints 'https ok')")
    args = parser.parse_args(argv)
    if args.check_https:
        return args                              # no project is touched
    if args.project is None:
        args.project = default_project()
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.check_https:                         # before Qt: it needs no library of its
        ok, said = api.check_https()
        sys.stdout.write(said + "\n")
        return 0 if ok else 1
    from PySide6.QtWidgets import QApplication

    from . import room
    from .window import MainWindow
    from .windowlog import keep
    api.start_log("iemod-fetch-gui", sys.argv[1:] if argv is None else argv,
                  {"PROJECT": args.project})
    api.catch_crashes()
    # instance() is typed as the core application, which has no session signals
    app = cast(QApplication, QApplication.instance() or QApplication(sys.argv[:1]))
    keep(app)
    window = MainWindow(os.path.abspath(args.project))
    room.open_at(window)
    ended = [True]
    if not args.check:
        app.aboutToQuit.connect(lambda: room.keep_place(window))
    app.aboutToQuit.connect(lambda: ended.__setitem__(0, _end(window)))
    app.commitDataRequest.connect(lambda manager: _end_session(window, manager))
    window.show()
    if args.check:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, app.quit)
        code = int(app.exec())
        sys.stdout.write("ok\n" if code == 0 else f"exit {code}\n")
        return code
    window.ask_resume()                 # whichever way the project was named
    with _signals_quit(app, window):
        code = int(app.exec())
    if not ended[0]:            # a thread that will not end: leave without Qt's abort
        _say_left(window.project_dir)
        os._exit(1)
    return code


def _end(window) -> bool:
    """aboutToQuit: everything cancelled and waited for, the install first
    (its mod_installer and WeiDU stopped, as by Cancel)."""
    from .pages.mods import wait_for_loaders
    from .window import STOP_LIMIT_S
    until = time.monotonic() + STOP_LIMIT_S     # one limit, for all of it
    window.download.stop()                  # cancelled first: the wait is short
    window.mods.look.stop()
    installed = window.install.shutdown(STOP_LIMIT_S)
    if window.restoring is not None:        # nothing is lost: it can be finished later
        installed = window.restoring.shutdown(max(0.0, until - time.monotonic())) and installed
    return wait_for_loaders(int(max(0.0, until - time.monotonic()) * 1000)) and installed


def _say_left(project_dir: str) -> None:
    """A thread that would not end is left: said where a report will find it."""
    line = "iemod-fetch-gui: something is still running; ending all the same\n"
    sys.stderr.write(line)
    sys.stderr.flush()
    path = os.path.join(project_dir, api.INSTALL_PLAN_DIR, "output.log")
    with contextlib.suppress(OSError), open(path, "a", encoding="utf-8") as fh:
        fh.write(line)


def _end_session(window, manager) -> None:
    """commitDataRequest: a logout, but also a checkpoint of the session, or a
    logout another program then calls off. Asked when the session lets us;
    "Keep installing" calls it off. Nothing is marked as quitting: it may not."""
    from .window import STOP_LIMIT_S
    if not window.writing():
        return
    restoring = window.restoring if not window.install.installing() else None
    if manager.allowsInteraction():
        keep = not (restoring or window).confirm_close()
        manager.release()
        if keep:
            manager.cancel()
            return
    (restoring or window.install).shutdown(STOP_LIMIT_S)


@contextlib.contextmanager
def _signals_quit(app, window):
    """SIGTERM, Ctrl-C and a closed terminal end the program as quitting does,
    the install stopped: by default they kill it and leave WeiDU writing."""
    from PySide6.QtCore import QTimer

    def quit_(number, _frame) -> None:
        window.quitting = True
        app.exit(128 + number)            # as a shell says a signal's end
    before = {}
    for name in ("SIGTERM", "SIGINT", "SIGHUP", "SIGBREAK"):
        if hasattr(signal, name):
            number = getattr(signal, name)
            before[number] = signal.signal(number, quit_)
    awake = QTimer()            # Python runs a signal's handler only between its
    awake.timeout.connect(lambda: None)        # own instructions: give it some
    awake.start(200)
    try:
        yield
    finally:
        awake.stop()
        for number, handler in before.items():
            signal.signal(number, handler)
