"""
The scroll area every page uses in place of QScrollArea (ADR-0092, amendment).

Qt 6.12.1's accessible interface of a QScrollArea has as many children as it
has scroll bars in sight, plus one, and gives the nth without looking whether
there is one. A screen reader that counts two and asks for the second after the
bar, or the whole page, is gone reads past the end, and the program crashes.
Here Qt's own bars are never shown: the area has one child, shown or hidden,
whatever is in it. The bars seen are beside it, moved with it.
"""
from PySide6.QtCore import QEvent, QRect, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFrame, QGridLayout, QScrollArea, QScrollBar, QWidget
from shiboken6 import isValid

ROUNDS = 10         # up to four were needed by a text grown on the installation page


class SteadyScrollArea(QWidget):
    """A QScrollArea whose widget is resized with it, by the names Qt gives."""

    def __init__(self) -> None:
        super().__init__()
        self._area = QScrollArea()
        self._area.setWidgetResizable(True)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._area, 0, 0)
        off = Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        self._area.setVerticalScrollBarPolicy(off)
        self._area.setHorizontalScrollBarPolicy(off)
        self._bars: list[QScrollBar] = []
        # not as they change: showing a bar lays the area out again, from within
        # the change that asked for it
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.setInterval(0)
        self._later.timeout.connect(self._follow)
        for inner, way, at in (
                (self._area.verticalScrollBar(), Qt.Orientation.Vertical, (0, 1)),
                (self._area.horizontalScrollBar(), Qt.Orientation.Horizontal, (1, 0))):
            bar = QScrollBar(way)
            bar.setRange(0, 0)                    # Qt begins with 99, for a page that fits too
            bar.hide()
            layout.addWidget(bar, *at)
            inner.rangeChanged.connect(lambda _low, _high: self._later.start())
            inner.valueChanged.connect(lambda value, i=inner, b=bar: self._moved(value, i, b))
            bar.valueChanged.connect(inner.setValue)
            self._bars.append(bar)

    def _moved(self, value: int, inner: QScrollBar, bar: QScrollBar) -> None:
        """A bar with another end would stop short, and take the area back there."""
        if bar.maximum() == inner.maximum():
            bar.setValue(value)
        else:
            self._later.start()

    def _follow(self) -> None:
        """Each bar as Qt's own, never shown, is by now."""
        size = self._area.viewport().size()
        for bar, inner, page in (
                (self._bars[0], self._area.verticalScrollBar(), size.height()),
                (self._bars[1], self._area.horizontalScrollBar(), size.width())):
            bar.setPageStep(page)
            bar.setSingleStep(inner.singleStep())
            value = inner.value()                 # before the range, which may move it
            bar.setRange(inner.minimum(), inner.maximum())
            bar.setValue(value)
            bar.setVisible(inner.maximum() > inner.minimum())

    def setWidget(self, widget: QWidget) -> None:  # noqa: N802 (Qt's name, as those below)
        self._area.setWidget(widget)

    def widget(self) -> QWidget | None:
        return self._area.widget()

    def viewport(self) -> QWidget:
        return self._area.viewport()

    def verticalScrollBar(self) -> QScrollBar:  # noqa: N802
        return self._bars[0]

    def horizontalScrollBar(self) -> QScrollBar:  # noqa: N802
        return self._bars[1]

    def ensureWidgetVisible(self, widget: QWidget) -> None:  # noqa: N802
        self._area.ensureWidgetVisible(widget)

    def ensure_visible(self, widget: QWidget, part: QRect) -> None:
        """`part` of `widget`, where all of it may be taller than the area."""
        inside = self._area.widget()
        if inside is not None:
            at = part.translated(widget.mapTo(inside, part.topLeft()) - part.topLeft()).center()
            self._area.ensureVisible(at.x(), at.y(), min(part.width() // 2 + 1, 50),
                                     part.height() // 2 + 4)

    def alive(self) -> bool:
        """Not while its window is being destroyed: the focus still moves then."""
        return bool(isValid(self) and isValid(self._area))

    def ensure_whole(self, widget: QWidget) -> None:
        """All of `widget` where it fits: of a text, Qt's own shows no more
        than its cursor."""
        if widget.height() <= self._area.viewport().height():
            self.ensure_visible(widget, widget.rect())
        else:
            self._area.ensureWidgetVisible(widget)

    def ensure_laid_out(self, *widgets: QWidget) -> None:
        """What was just changed on the page is laid out first: by the sizes
        of before, the area would stop short."""
        for _round in range(ROUNDS):            # each layout asks the one around it
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        for widget in widgets:
            self.ensure_whole(widget)

    def no_tab_stop(self) -> None:
        """Reached by Tab it showed nothing: its widgets are reached instead."""
        self._area.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def tab_stop(self, name: str) -> None:
        """For text alone, with nothing in it to reach: Tab stops here, the
        arrows scroll it, and a line around it says so."""
        self._area.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._area.setAccessibleName(name)
        self._area.setStyleSheet("QScrollArea { border: 2px solid transparent; }"
                                 "QScrollArea:focus { border: 2px solid palette(highlight); }")

    def to_top(self) -> None:
        """Qt's own: the bar shown may not have followed yet."""
        self._area.verticalScrollBar().setValue(0)

    def place(self) -> int:
        """How far down it is: Qt's own, as in to_top."""
        value: int = self._area.verticalScrollBar().value()
        return value

    def to(self, place: int) -> None:
        self.ensure_laid_out()
        self._area.verticalScrollBar().setValue(place)

    def setFrameShape(self, shape: QFrame.Shape) -> None:  # noqa: N802
        self._area.setFrameShape(shape)

    def frameWidth(self) -> int:  # noqa: N802
        width: int = self._area.frameWidth()
        return width
