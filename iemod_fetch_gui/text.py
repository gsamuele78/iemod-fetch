"""
Text that is not ours, shown as text (review of #123).

Qt decides by itself whether a string is rich text (Qt::mightBeRichText): a
tooltip, a QLabel left at its default (AutoText) or a QMessageBox renders
catalogue text, a mod's name, a path or an error message as HTML when it
looks like HTML. Here:

- `plain_tip` makes a tooltip of any text, escaped whole: tooltips have no
  plain-text switch, so the text is escaped and handed over as rich text
  that holds no markup but line breaks;
- `critical`, `question` and `information` are QMessageBox's static
  functions with the same arguments, the text shown as plain text;
- a QLabel showing such text is set to Qt.TextFormat.PlainText where it is
  made.
"""
import html
import logging
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox, QTextEdit, QWidget

from iemod_fetch import api

from iemod_fetch_gui import room

_LOG = logging.getLogger("iemod_fetch.window")


def _chosen(title: str, proposed: str, known: str, answer: str, folder: bool) -> str:
    """A system's file chooser is no Qt dialog: logged here (ADR-0080)."""
    for path in (proposed, answer):      # typed in the field, or chosen
        # Windows calls "/x" relative since 3.13: rooted all the same
        if os.path.isabs(path) or path.startswith(("/", "\\")):
            api.note_folders({"FOLDER": path if folder else os.path.dirname(path)})
    _LOG.info("file chooser %r: proposed %r; known: %s; answered %r", title, proposed,
              known or "nothing", answer or "cancelled")
    return answer


def choose_folder(parent: QWidget | None, title: str, start: str, known: str = "") -> str:
    answer = str(QFileDialog.getExistingDirectory(parent, title, start) or "")
    return _chosen(title, start, known, answer, True)


def choose_file(parent: QWidget | None, title: str, start: str = "", filters: str = "",
                known: str = "") -> str:
    answer, _kind = QFileDialog.getOpenFileName(parent, title, start, filters)
    return _chosen(title, start, known, str(answer or ""), False)


def choose_save(parent: QWidget | None, title: str, start: str, filters: str,
                known: str = "") -> str:
    answer, _kind = QFileDialog.getSaveFileName(parent, title, start, filters)
    return _chosen(title, start, known, str(answer or ""), False)


def plain_tip(text: str) -> str:
    """A tooltip that shows `text` exactly as written, its spaces too."""
    if not text:
        return ""
    return ('<qt style="white-space:pre-wrap">' + html.escape(str(text)).replace("\n", "<br>")
            + "</qt>")


def _box(parent: QWidget | None, icon: QMessageBox.Icon, title: str, text: str,
         buttons: QMessageBox.StandardButton) -> QMessageBox.StandardButton:
    box = QMessageBox(icon, title, str(text), buttons, parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    return QMessageBox.StandardButton(room.hold(box).exec())


def critical(parent: QWidget | None, title: str, text: str) -> QMessageBox.StandardButton:
    return _box(parent, QMessageBox.Icon.Critical, title, text,
                QMessageBox.StandardButton.Ok)


def information(parent: QWidget | None, title: str, text: str) -> QMessageBox.StandardButton:
    return _box(parent, QMessageBox.Icon.Information, title, text,
                QMessageBox.StandardButton.Ok)


def question(parent: QWidget | None, title: str, text: str) -> QMessageBox.StandardButton:
    return _box(parent, QMessageBox.Icon.Question, title, text,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)


def question_box(parent: QWidget | None, title: str, text: str, details: str,
                 icon: QMessageBox.Icon = QMessageBox.Icon.Question,
                 buttons: QMessageBox.StandardButton = (QMessageBox.StandardButton.Yes
                                                        | QMessageBox.StandardButton.No),
                 warning: str = "") -> QMessageBox:
    """A Yes/No question whose long list is its scrolling details, so the box
    fits the screen (review of #192: 200 mods made it 3192 px high); No is
    the default. `warning` stays in sight where the text has to scroll."""
    box = QMessageBox(icon, title, str(text), buttons, parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setDetailedText(str(details))
    for area in box.findChildren(QTextEdit):    # Qt lets only the mouse in
        area.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        area.setTabChangesFocus(True)
        area.setAccessibleName("Details")
    if buttons & QMessageBox.StandardButton.No:
        box.setDefaultButton(QMessageBox.StandardButton.No)
    return room.hold(box, warning)


def information_with_details(parent: QWidget | None, title: str, text: str,
                             details: str) -> None:
    """A long list to read, scrolling in the box's details."""
    question_box(parent, title, text, details, QMessageBox.Icon.Information,
                 QMessageBox.StandardButton.Ok).exec()


def question_with_details(parent: QWidget | None, title: str, text: str,
                          details: str, warning: str = "") -> QMessageBox.StandardButton:
    return QMessageBox.StandardButton(
        question_box(parent, title, text, details, warning=warning).exec())
