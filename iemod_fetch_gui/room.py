"""
The room the wizard's windows take on the screen.

- `Stack` in a `QScrollArea` shows a page that needs more room than the window
  has with scroll bars: a page never sets how small the window can be.
- `Body` holds the steps and the page: the steps give up their names first when
  the page needs the width.
- `open_at` and `keep_place` remember where the window was. The file is beside
  the log (`WINDOW_FILE`): it is of this machine's screens, not of a project,
  and holds sizes only.
- `fit` opens a dialog at the size it asks, never larger than the screen, and
  `scrolled` puts in a scroll area what may be longer than it.
"""
import logging
import os
from collections.abc import Callable

from PySide6.QtCore import QByteArray, QRect, QSettings, QSize, Qt
from PySide6.QtGui import QGuiApplication, QResizeEvent, QWheelEvent
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QMessageBox, QScrollArea, QSplitter,
                               QStackedWidget, QStyle, QWidget)

from iemod_fetch import api

_LOG = logging.getLogger("iemod_fetch.window")
WINDOW_FILE = "window.ini"
GEOMETRY = "geometry"
# the first time: this part of the screen, between these sizes
PART, LEAST, MOST = 0.8, QSize(960, 640), QSize(1600, 1000)
# a message's text is at least this wide, and this much of the box is not text
BOX_WIDTH, BOX_REST = 300, 260
FRAME = QSize(16, 40)               # a window's borders and title, not known before it shows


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


def _settings() -> QSettings:
    return QSettings(os.path.join(api.log_folder(), WINDOW_FILE), QSettings.Format.IniFormat)


def open_at(window: QWidget) -> None:
    """Where and how large the window was when last closed; the first time, a
    part of the screen. Qt brings back onto a screen one that is not there."""
    window.resize(first_size(available(window)))
    kept = _settings().value(GEOMETRY)
    if isinstance(kept, QByteArray) and not window.restoreGeometry(kept):
        _LOG.info("the window's kept place cannot be read: opened at the usual size")
    if not window.isMaximized():        # the screen may be a smaller one now
        window.resize(bounded(window.size(), available(window)))


def keep_place(window: QWidget) -> None:
    settings = _settings()
    settings.setValue(GEOMETRY, window.saveGeometry())
    settings.sync()
    if settings.status() != QSettings.Status.NoError:       # a full or read-only disk
        _LOG.warning("the window's place could not be kept in %s", settings.fileName())


class Stack(QStackedWidget):
    """The pages, asking the room the one shown needs and not the largest's."""

    def __init__(self) -> None:
        super().__init__()
        self.currentChanged.connect(lambda _index: self.updateGeometry())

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


def scrolled(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(widget)
    return area


class Body(QSplitter):
    """The steps on the left, the page on the right."""

    def __init__(self, steps: QWidget, right: QWidget,
                 widths: Callable[[], tuple[int, int, int]]) -> None:
        super().__init__(Qt.Orientation.Horizontal)
        self.addWidget(steps)
        self.addWidget(right)
        self.setStretchFactor(0, 0)
        self.setStretchFactor(1, 1)
        self.setCollapsible(1, False)
        self._widths = widths
        self._dragged: int | None = None        # the player's width, from then on
        self.splitterMoved.connect(lambda at, _handle: self._moved(at))

    def _moved(self, at: int) -> None:
        self._dragged = at

    def share(self) -> None:
        """The steps as wide as their names, less when the page needs it."""
        least, full, page = self._widths()
        room = self.width() - self.handleWidth()
        steps = (self._dragged if self._dragged is not None
                 else max(least, min(full, room - page)))
        self.setSizes([steps, max(0, room - steps)])

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.share()


def short(box: QComboBox) -> QComboBox:
    """A list whose longest entry does not set its window's width."""
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(24)
    return box


class Choice(QComboBox):
    """A choice on a page that scrolls: the wheel passing over it scrolls the
    page, and changes the choice only once it was clicked or reached by Tab."""

    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


def bar_width(widget: QWidget) -> int:
    return widget.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)


def fit(dialog: QDialog, width: int, height: int) -> None:
    """Open `dialog` at this size, or what it needs, within the screen."""
    asked = QSize(width, height).expandedTo(dialog.sizeHint())
    dialog.resize(bounded(asked, available(dialog.parentWidget())))
    dialog.setSizeGripEnabled(True)


def fit_box(box: QMessageBox) -> QMessageBox:
    """A message too long for the screen shows its beginning, and all of it in
    its scrolling details. Measured on the text: the box is not laid out yet."""
    budget = max(100, available(box.parentWidget()).height() - BOX_REST)

    def tall(text: str) -> bool:
        return box.fontMetrics().boundingRect(
            QRect(0, 0, BOX_WIDTH, 1 << 24), int(Qt.TextFlag.TextWordWrap), text
        ).height() > budget

    text, details = box.text(), box.detailedText()
    if not tall(text):
        return box
    lines = text.splitlines()
    while len(lines) > 1 and tall("\n".join([*lines, "..."])):
        lines = lines[:len(lines) * 3 // 4]
    shown = "\n".join(lines)
    while tall(shown + "\n..."):            # one line, of many screens
        shown = shown[:len(shown) * 3 // 4]
    box.setText(shown + "\n...")
    box.setDetailedText(text + (f"\n\n{details}" if details else ""))
    return box
