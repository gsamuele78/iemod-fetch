"""
The room the wizard's windows take on the screen.

- `Stack` in a scroll area shows a page that needs more room than the window
  has with scroll bars: a page never sets how small the window can be.
- `Body` holds the steps and the page: the steps give up their names first when
  the page needs the width.
- `open_at` and `keep_place` remember where the window was. The file is beside
  the log (`WINDOW_FILE`): it is of this machine's screens, not of a project,
  and holds sizes only.
- `fit` opens a dialog at the size it asks, never larger than the screen, and
  `scrolled` puts in a scroll area what may be longer than it.
- `hold` keeps a message on the screen without cutting it: a long one scrolls,
  its warning and its question below, always in sight.
"""
import base64
import binascii
import configparser
import io
import logging
import math
import os
from collections.abc import Callable, Sequence
from typing import cast

from PySide6.QtCore import QByteArray, QEvent, QObject, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QResizeEvent, QTextCursor, QWheelEvent
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDialog, QFrame,
                               QGridLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
                               QSplitter, QStackedWidget, QStyle, QTreeView, QVBoxLayout,
                               QWidget)

from iemod_fetch import api

from .scroll import SteadyScrollArea

_LOG = logging.getLogger("iemod_fetch.window")
WINDOW_FILE, SECTION = "window.ini", "window"
# the first time: this part of the screen, between these sizes
PART, LEAST, MOST = 0.8, QSize(960, 640), QSize(1600, 1000)
SANE = QSize(300, 200)              # a kept size below this is not one a player chose
DIALOG_SIDES, DIALOG_BELOW = 40, 70     # around what scrolls in a dialog: the buttons below
LARGEST = 100_000
FRAME = QSize(16, 40)               # a window's borders and title, not known before it shows
# a message: the width Qt gives a long one, what of the box is not text, and
# what the button of its details adds
MORE = "There is more above: scroll to read all of it."
AT_END = "The question is at the end of the text above."
BOX_GAP, BOX_ICON = 6, 90
BOX_WIDTH, BOX_SIDES, BOX_REST, BOX_DETAILS = 500, 110, 100, 130


def available(widget: QWidget | None = None) -> QRect:
    """What a window may take of the screen `widget` is on, else of the main one."""
    screen = widget.screen() if widget is not None else None
    screen = screen or QGuiApplication.primaryScreen()
    return screen.availableGeometry() if screen is not None else QRect(0, 0, 1024, 768)


def bounded(size: QSize, room: QRect) -> QSize:
    return size.boundedTo(room.size() - FRAME)


def first_size(room: QRect) -> QSize:
    """The window's size where none is remembered: a part of the screen's."""
    return bounded((room.size() * PART).boundedTo(MOST).expandedTo(LEAST), room)


# --------------------------------------------------------------- the window's place
def _kept() -> dict[str, str]:
    """What the file says; {} when there is none, or it cannot be read. Not
    QSettings: a lock another computer left beside it (a home on the network)
    held the start for 32 s."""
    ini = configparser.ConfigParser(interpolation=None)
    try:
        with open(os.path.join(api.log_folder(), WINDOW_FILE), encoding="utf-8") as fh:
            ini.read_file(fh)
        return dict(ini[SECTION])
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, configparser.Error) as exc:
        _LOG.info("the window's kept place cannot be read: %s", type(exc).__name__)
        return {}


def open_at(window: QWidget) -> None:
    """
    Where and how large the window was when last closed; the first time, a
    part of the screen. Qt brings back a window whose screen is gone, no larger
    than the screen it comes to - but none kept on a screen a quarter wider or
    narrower: its size and whether it was maximized are kept apart for that.
    """
    screen = available(window)
    window.resize(first_size(screen))
    kept = _kept()
    try:
        # as many digits as a file has would not go into Qt's sizes
        size = QSize(*(max(0, min(int(kept[side]), LARGEST)) for side in ("width", "height")))
        geometry = base64.b64decode(kept["geometry"], validate=True)
    except (KeyError, ValueError, binascii.Error, OverflowError):
        if kept:
            _LOG.info("the window's kept place is not whole: opened at the usual size")
        return
    if size.width() < SANE.width() or size.height() < SANE.height():
        _LOG.info("the window's kept size is too small: opened at the usual size")
        return
    if window.restoreGeometry(QByteArray(geometry)) and window.isMaximized() == (
            kept.get("maximized") == "yes") and _sane(window):
        return
    _LOG.info("the window was on another screen: its size is kept, not its place")
    window.setWindowState(Qt.WindowState.WindowNoState)
    window.resize(bounded(size, screen))
    if kept.get("maximized") == "yes":
        window.setWindowState(Qt.WindowState.WindowMaximized)


def _sane(window: QWidget) -> bool:
    size = window.normalGeometry().size() if window.isMaximized() else window.size()
    return bool(size.width() >= SANE.width() and size.height() >= SANE.height())


def keep_place(window: QWidget) -> None:
    size = window.normalGeometry().size() if window.isMaximized() else window.size()
    if not size.isValid():
        size = window.size()
    ini = configparser.ConfigParser(interpolation=None)
    ini[SECTION] = {
        "geometry": base64.b64encode(window.saveGeometry().data()).decode("ascii"),
        "width": str(size.width()), "height": str(size.height()),
        "maximized": "yes" if window.isMaximized() else "no"}
    text = io.StringIO()
    ini.write(text)
    try:
        api.write_beside_log(WINDOW_FILE, text.getvalue())
    except OSError as exc:              # a full or read-only disk
        _LOG.warning("the window's place could not be kept: %s", exc)


# --------------------------------------------------------------------- the pages
class Stack(QStackedWidget):
    """The pages, asking the room the one shown needs and not the largest's."""
    grown = Signal()                    # what it needs may have changed

    def __init__(self) -> None:
        super().__init__()
        self.currentChanged.connect(lambda _index: self.updateGeometry())

    def event(self, event: QEvent) -> bool:
        done = bool(super().event(event))
        if event.type() == QEvent.Type.LayoutRequest:
            self.grown.emit()
        return done

    def minimumSizeHint(self) -> QSize:
        page = self.currentWidget()
        return page.minimumSizeHint() if page is not None else super().minimumSizeHint()

    def sizeHint(self) -> QSize:
        return self.minimumSizeHint()       # it is given what the window has

    def heightForWidth(self, width: int) -> int:
        """The least height at `width`, wrapped text counted: a scroll area
        asks this, and the usual answer is the height a page would like."""
        page = self.currentWidget()
        layout = page.layout() if page is not None else None
        return layout.totalMinimumHeightForWidth(width) if layout is not None else -1


def scrolled(widget: QWidget) -> SteadyScrollArea:
    area = SteadyScrollArea()
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(widget)
    return area


class Body(QSplitter):
    """The steps on the left, the page on the right; `share` is asked again
    whenever the page is laid out: another one, a list that came, a larger font."""

    def __init__(self, steps: QWidget, right: QWidget,
                 widths: Callable[[], tuple[int, int, int]]) -> None:
        super().__init__(Qt.Orientation.Horizontal)
        self.addWidget(steps)
        self.addWidget(right)
        self.setStretchFactor(0, 0)
        self.setStretchFactor(1, 1)
        self.setCollapsible(1, False)
        self._widths = widths
        self._sharing = False
        self._dragged: int | None = None        # the player's width, from then on
        self.splitterMoved.connect(lambda at, _handle: self._moved(at))

    def _moved(self, at: int) -> None:
        self._dragged = at

    def share(self) -> None:
        """The steps as wide as their names, less when the page needs it."""
        if self._sharing:
            return
        least, full, page = self._widths()
        room = self.width() - self.handleWidth()
        steps = (self._dragged if self._dragged is not None
                 else max(least, min(full, room - page)))
        wanted = [steps, max(0, room - steps)]
        if self.sizes() == wanted:
            return
        self._sharing = True
        try:
            self.setSizes(wanted)
        finally:
            self._sharing = False

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.share()


class Follow(QObject):
    """Brings what the keyboard comes to into the area's sight, for as long as
    the area lives; the area itself is then no stop of Tab's, with nothing to
    show for it. Not after a click, where the player looks already; nor when
    the focus was in no window or another one - the player came back from
    another program, a dialog closed - or left a button just disabled: then
    nobody moved, and the page would jump by itself."""

    def __init__(self, area: SteadyScrollArea) -> None:
        super().__init__(area)
        self._area = area
        area.no_tab_stop()
        cast(QApplication, QApplication.instance()).focusChanged.connect(self._moved)

    def _moved(self, old: QWidget | None, new: QWidget | None) -> None:
        inside = self._area.widget() if self._area.alive() else None
        if (old is None or new is None or inside is None or not inside.isAncestorOf(new)
                or old.window() is not new.window() or not old.isEnabled()
                or not old.isVisible()
                or QApplication.mouseButtons() != Qt.MouseButton.NoButton):
            return
        self._area.ensure_whole(new)    # of a list taller than the area, Qt shows the row


def least_rows(view: QAbstractItemView, rows: int) -> None:
    """`view` never shorter than this many rows, its header and the bar below
    counted: with narrow columns out of sight it has one."""
    high = view.sizeHintForRow(0)
    if high <= 0:                       # no row yet: as high as its text
        high = view.fontMetrics().height() + 2
    header = view.header().sizeHint().height() if isinstance(view, QTreeView) else 0
    view.setMinimumHeight(rows * high + header + bar_width(view) + 2 * view.frameWidth())


# --------------------------------------------------------------------- choices
def short(box: QComboBox) -> QComboBox:
    """A list whose longest entry does not set its window's width."""
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(24)
    return box


class Choice(QComboBox):
    """A choice where the wheel scrolls: passing over it scrolls what is
    around, and changes the choice only once it was clicked or reached by Tab."""

    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


def bar_width(widget: QWidget) -> int:
    return int(widget.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent))


# --------------------------------------------------------------------- dialogs
class Buttons(QWidget):
    """A dialog's buttons, on as many rows as its width asks. With `shrink`
    one wider than that has the middle of its text cut, and the whole of it in
    its tooltip, before what that says of its own, and for a screen reader."""

    def __init__(self, buttons: Sequence[QPushButton], last: int = 1, shrink: bool = False) -> None:
        super().__init__()
        self._all, self._last = list(buttons), last     # the last ones go to the right
        self._whole = [b.text() for b in self._all] if shrink else []
        self._tips = [b.toolTip() for b in self._all]
        for button in self._all:
            button.setParent(self)
            button.installEventFilter(self)
        self._place()

    def eventFilter(self, _watched: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent,
                            QEvent.Type.FontChange):
            self._place()
        return False

    def minimumSizeHint(self) -> QSize:
        return QSize(0 if self._whole else max(b.sizeHint().width() for b in self._all),
                     self.minimumHeight())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._place()

    def _cut(self) -> None:
        """Each text whole where there is room for it, else its two ends."""
        from . import text as qtext         # which imports this module
        for button, whole, tip in zip(self._all, self._whole, self._tips, strict=False):
            button.setText(whole)
            button.setToolTip(qtext.plain_tip(tip))
            over = button.sizeHint().width() - self.width()
            if over > 0 and self.width() > 0:
                text = button.fontMetrics()
                button.setText(text.elidedText(whole, Qt.TextElideMode.ElideMiddle,
                                               max(0, text.horizontalAdvance(whole) - over)))
                button.setToolTip(qtext.plain_tip(f"{whole}\n\n{tip}" if tip else whole))
                button.setAccessibleName(button.accessibleName() or whole)

    def _place(self) -> None:
        self._cut()
        gap, x, y, high = 6, 0, 0, 0
        shown = [b for b in self._all if not b.isHidden()]
        right = [b for b in shown if b in self._all[len(self._all) - self._last:]]
        need = sum(b.sizeHint().width() + gap for b in right) - gap
        for button in shown:
            size = button.sizeHint()
            high = max(high, size.height())
            if right and button is right[0] and x + need <= self.width():
                x = self.width() - need
            if x and x + size.width() > self.width():
                x, y = 0, y + high + gap
                if right and button is right[0]:
                    x = max(0, self.width() - need)
            button.setGeometry(x, y, size.width(), size.height())
            x += size.width() + gap
        if self.minimumHeight() != y + high:
            self.setFixedHeight(y + high)


def fit(dialog: QDialog, width: int, height: int, inside: QWidget | None = None) -> None:
    """Open `dialog` at this size, or what it needs, within the screen. Asked
    again when what it shows has come, it only grows. `inside` is what of it
    scrolls: a scroll area asks no more than a part of it."""
    asked = QSize(width, height).expandedTo(dialog.sizeHint())
    layout = inside.layout() if inside is not None else None
    if layout is not None:
        layout.activate()
        need = max(layout.totalHeightForWidth(asked.width() - DIALOG_SIDES),
                   layout.totalSizeHint().height() if not layout.hasHeightForWidth() else 0)
        asked.setHeight(max(asked.height(), need + DIALOG_BELOW))
    if dialog.isVisible():
        asked = asked.expandedTo(dialog.size())
    dialog.resize(bounded(asked, available(dialog if dialog.isVisible()
                                           else dialog.parentWidget())))
    dialog.setSizeGripEnabled(True)


def _question(box: QMessageBox) -> tuple[str, str]:
    """The box's text and the question it ends with; one asked before its end
    stays there too. Not the title's: macOS never shows it."""
    text = box.text().rstrip()
    if text.endswith("?"):
        start = _sentence(text, len(text) - 1)
        return text[:start].rstrip(), text[start:].strip()
    paragraphs = text.split("\n\n")
    for paragraph in (paragraphs[-1], paragraphs[0]):
        end = paragraph.rfind("?")
        if end >= 0 and not paragraph[end + 1:end + 2].strip():     # not in a link
            return text, paragraph[_sentence(paragraph, end):end + 1].strip()
    return text, ""


def _sentence(text: str, end: int) -> int:
    """Where the sentence that ends at `end` begins. No regular expression: on
    one line of many screens it took minutes."""
    return max(text.rfind(mark, 0, end) for mark in ".:!?\n") + 1


def hold(box: QMessageBox, warning: str = "") -> QMessageBox:
    """
    `box` as it is when the screen holds it. Otherwise its text scrolls, all of
    it, and below, always in sight, are `warning` - what must not be missed -
    and the question; one too long for that stays in the text, which opens at
    its end. Called when the box has all it will have: Qt lays it out
    again for each thing added.
    """
    room = available(box.parentWidget()).size() - FRAME
    width = min(BOX_WIDTH, room.width() - BOX_SIDES)
    metrics = box.fontMetrics()

    rest = BOX_REST + metrics.height() * 2
    if box.detailedText():
        rest += BOX_DETAILS + metrics.height()
    # Qt makes the box, its icon counted, half the screen wide where that is less
    narrow = max(100, min(BOX_WIDTH, room.width() // 2) - BOX_ICON)
    needed = metrics.boundingRect(QRect(0, 0, narrow, 1 << 24),
                                  int(Qt.TextFlag.TextWordWrap), box.text()).height()
    if needed + rest <= room.height():
        return box
    label, grid = box.findChild(QLabel, "qt_msgbox_label"), box.layout()
    if label is None or not isinstance(grid, QGridLayout):      # another Qt's box: as it is
        _LOG.warning("a message could not be made to scroll")
        return box
    body, question = _question(box)
    least, space = 2 * metrics.lineSpacing() + 12, room.height() - rest
    # as wide as it is here it may be all in sight: then nothing is above
    whole = _laid_out(body, width, box)
    for need, lines in ((whole, (warning, question)), (least, (MORE, warning, question)),
                        (least, (warning, question)), (0, (warning, AT_END))):
        below = [_said(line, width, box) for line in lines if line]
        if need + _high(below) <= space or lines[-1] is AT_END:
            break
    at_end = lines[-1] is AT_END        # a question of many lines: read above
    if at_end and body != box.text().rstrip():
        body = f"{body}\n\n{question}"
    area = QPlainTextEdit(body)
    area.setReadOnly(True)
    area.setTabChangesFocus(True)
    area.setAccessibleName("The whole message")
    # two lines where there is room, one on the smallest screen with a large font
    area.setFixedHeight(max(metrics.lineSpacing() + 12, min(whole, space - _high(below))))
    if not at_end and whole <= space - _high(below):
        # shown for a moment, a bar takes its width from the text: a line that just
        # fits goes on two, and then the bar is needed
        area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    inside = QWidget()
    inside.setFixedWidth(width)
    column = QVBoxLayout(inside)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(BOX_GAP)
    for part in (area, *below):
        column.addWidget(part)
    grid.replaceWidget(label, inside)
    label.hide()
    if at_end:
        area.moveCursor(QTextCursor.MoveOperation.End)
        # moved to before the text is laid out, it would open at its beginning
        QTimer.singleShot(0, area, area.ensureCursorVisible)
    return box


def _laid_out(text: str, width: int, box: QMessageBox) -> int:
    """How high a text area this wide is with all of `text` in sight. Asked of
    one, not of the font: with a negative leading, as some have, the font's
    answer is a pixel short for each line."""
    area = QPlainTextEdit(text)
    area.setFont(box.font())
    area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)     # as in `hold`
    area.resize(width, area.height())
    # its width and font reach the text when it is shown, or drawn: until then each
    # paragraph is one line
    area.grab(QRect(0, 0, 1, 1))
    document = area.document()
    layout, block, high = document.documentLayout(), document.begin(), 0.0
    while block.isValid():
        high += layout.blockBoundingRect(block).height()
        block = block.next()
    whole: int = math.ceil(high + 2 * document.documentMargin()) + 2 * area.frameWidth()
    return whole


def _said(line: str, width: int, box: QMessageBox) -> QLabel:
    said = QLabel(line)
    said.setObjectName("always_seen")
    said.setTextFormat(Qt.TextFormat.PlainText)
    said.setWordWrap(True)
    font = box.font()
    font.setBold(True)
    said.setFont(font)
    said.setFixedWidth(width)
    said.setFixedHeight(said.heightForWidth(width))
    return said


def _high(lines: Sequence[QLabel]) -> int:
    return sum(line.height() + BOX_GAP for line in lines)
