"""
Every window that asks or says something, in the application's log
(ADR-0080): its title, the text shown, what was entered and how it closed.
One filter on the application, so that no window has to remember to.
The log's formatter removes what names the player.
"""
import contextlib
import logging
import sys

from PySide6.QtCore import QEvent, QObject, QtMsgType, qInstallMessageHandler
from PySide6.QtWidgets import (QAbstractButton, QApplication, QDialog, QFileDialog, QLabel,
                               QLineEdit, QMessageBox)

_LOG = logging.getLogger("iemod_fetch.window")
_QT = logging.getLogger("iemod_fetch.qt")


def shown(dialog: QDialog) -> str:
    """The window in words: its title, texts and buttons."""
    if isinstance(dialog, QMessageBox):
        texts = [dialog.text(), dialog.informativeText()]
    else:
        texts = [label.text() for label in dialog.findChildren(QLabel)]
    if isinstance(dialog, QFileDialog):
        texts = [dialog.directory().absolutePath()]
    buttons = [b.text() for b in dialog.findChildren(QAbstractButton) if b.text()]
    return (f"{type(dialog).__name__} {dialog.windowTitle()!r}: "
            + " | ".join(t for t in texts if t) + f" [buttons: {', '.join(buttons)}]")


def answered(dialog: QDialog, result: int) -> str:
    """How it closed and what was in its fields (a password's never)."""
    if isinstance(dialog, QMessageBox):
        clicked = dialog.clickedButton()
        how = clicked.text() if clicked is not None else "closed"
    else:
        how = "accepted" if result == QDialog.DialogCode.Accepted else "cancelled"
    values = [field.text() for field in dialog.findChildren(QLineEdit)
              if field.echoMode() == QLineEdit.EchoMode.Normal and field.text()]
    if isinstance(dialog, QFileDialog) and how == "accepted":
        values = dialog.selectedFiles()
    return f"{dialog.windowTitle()!r}: {how}" + (f"; entered {values}" if values else "")


class _Windows(QObject):
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt's)
        try:
            if event.type() == QEvent.Type.Show and isinstance(watched, QDialog):
                _LOG.info("window shown: %s", shown(watched))
            # hidden itself, not only along with the window behind it
            elif (event.type() == QEvent.Type.Hide and isinstance(watched, QDialog)
                  and watched.isHidden()):
                _LOG.info("window closed: %s", answered(watched, watched.result()))
        except Exception:               # the log never breaks a window
            _LOG.exception("a window could not be described")
        return False


def _qt_message(kind: QtMsgType, _context, message: str) -> None:
    with contextlib.suppress(Exception):       # never into Qt's caller
        _say(kind, message)


def _say(kind: QtMsgType, message: str) -> None:
    level = {QtMsgType.QtDebugMsg: logging.DEBUG, QtMsgType.QtInfoMsg: logging.INFO,
             QtMsgType.QtWarningMsg: logging.WARNING}.get(kind, logging.ERROR)
    _QT.log(level, "%s", message)
    # as Qt itself would have said it; a windowed bundle has no stderr
    if level >= logging.WARNING and sys.stderr is not None:
        sys.stderr.write(message + "\n")


def keep(app: QApplication) -> None:
    qInstallMessageHandler(_qt_message)
    watcher = _Windows(app)
    app.installEventFilter(watcher)
