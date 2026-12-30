"""
The pages' scroll area (iemod_fetch_gui.scroll): what a screen reader counts in
it never changes, so that Qt is never asked for a child that is gone.
"""
import os
import re
import subprocess
import sys

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget  # noqa: E402

from iemod_fetch_gui.scroll import SteadyScrollArea  # noqa: E402

GUI = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "iemod_fetch_gui")
# a client counts the children, the window changes, the client asks for each
READER = """
import sys
from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QApplication, QScrollArea, QVBoxLayout, QWidget
from iemod_fetch_gui.scroll import SteadyScrollArea
app = QApplication([])
window, area, content = QWidget(), globals()[sys.argv[1]](), QWidget()
QVBoxLayout(window).addWidget(area)
area.setWidget(content)
getattr(area, "setWidgetResizable", lambda _on: None)(True)
window.resize(300, 300)
real = area if isinstance(area, QScrollArea) else area.findChild(QScrollArea)
reader = QAccessible.queryAccessibleInterface(real)
counts = []
def after(change):
    change(); app.processEvents()
    counts.append(reader.childCount())
after(window.show)
after(lambda: content.setMinimumSize(10, 900))
after(lambda: content.setMinimumSize(900, 900))
most = counts[-1]
for change in (lambda: content.setMinimumSize(10, 10), lambda: area.setVisible(False),
               lambda: area.setVisible(True), window.hide):
    after(change)
    print(counts, flush=True)
    for n in range(most):
        reader.child(n)
print("alive", flush=True)
"""


def read(area):
    # memory just freed or never written is not zero, as with newer systems' malloc
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "MALLOC_PERTURB_": "165",
           "GLIBC_TUNABLES": "glibc.malloc.tcache_count=0",
           "PYTHONPATH": os.pathsep.join([os.path.dirname(GUI), os.environ.get("PYTHONPATH", "")])}
    return subprocess.run([sys.executable, "-c", READER, area], env=env, capture_output=True,
                          text=True, timeout=60, check=False)


def test_a_screen_reader_that_counted_before_a_change_does_not_crash_it():
    """Qt 6.12.1, with the plain QScrollArea: a segfault (exit 139 on Linux)."""
    ended = read("SteadyScrollArea")
    assert ended.returncode == 0 and "alive" in ended.stdout, ended.stderr
    counts = re.findall(r"\[([\d, ]+)\]", ended.stdout)[-1].split(", ")
    assert len(counts) == 7 and set(counts) == {"1"}     # short, tall, wide, hidden


def test_no_page_uses_qts_own():
    for folder, _dirs, names in os.walk(GUI):
        for name in names:
            if name.endswith(".py") and name != "scroll.py":
                with open(os.path.join(folder, name), encoding="utf-8") as fh:
                    assert not re.search(r"\bQScrollArea\b", fh.read()), name


@pytest.fixture
def area(qtbot):
    window, area, content = QWidget(), SteadyScrollArea(), QWidget()
    QVBoxLayout(window).addWidget(area)
    first, last = QLabel("first"), QLabel("last")
    inside = QVBoxLayout(content)
    inside.addWidget(first)
    inside.addStretch(1)
    inside.addWidget(last, alignment=Qt.AlignmentFlag.AlignRight)
    area.setWidget(content)
    window.resize(300, 300)
    qtbot.addWidget(window)
    window.show()
    area.window_, area.last = window, last
    return area


def in_sight(area, widget):
    at = widget.mapTo(area.viewport(), QPoint(0, 0))
    return area.viewport().rect().contains(widget.rect().translated(at))


def test_its_bars_are_there_only_when_needed_and_reach_all_of_it(qtbot, area):
    across, down = area.horizontalScrollBar(), area.verticalScrollBar()
    qtbot.wait(20)
    assert not across.isVisible() and not down.isVisible()
    area.widget().setMinimumSize(900, 900)
    qtbot.waitUntil(lambda: across.isVisible() and down.isVisible(), timeout=2000)
    assert not in_sight(area, area.last)
    qtbot.wait(20)                                       # each bar narrows the other's view
    across.setValue(across.maximum())
    down.setValue(down.maximum())
    assert in_sight(area, area.last)                     # nothing is cut off
    assert down.pageStep() == area.viewport().height()
    area.widget().setMinimumSize(10, 10)
    qtbot.waitUntil(lambda: not across.isVisible() and not down.isVisible(), timeout=2000)


def test_the_bar_follows_the_wheel_and_the_widget_shown(qtbot, area):
    area.widget().setMinimumHeight(900)
    down = area.verticalScrollBar()
    qtbot.waitUntil(down.isVisible, timeout=2000)
    middle = QPointF(area.viewport().rect().center())
    QApplication.sendEvent(area.viewport(), QWheelEvent(
        middle, area.viewport().mapToGlobal(middle), QPoint(0, 0), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase,
        False))
    assert 0 < down.value() < down.maximum()
    area.ensureWidgetVisible(area.last)
    assert in_sight(area, area.last) and down.value() > 500
    area.to_top()
    assert down.value() == 0 and not in_sight(area, area.last)


@pytest.mark.parametrize("start", [0, 50, 100])
def test_what_is_shown_and_asked_for_at_once_is_reached(qtbot, area, start):
    """The bar has not followed yet: its old end must not hold the area back."""
    down, added = area.verticalScrollBar(), QLabel("added")
    added.setFixedHeight(700)
    added.hide()
    area.widget().layout().insertWidget(1, added)
    filler = QLabel("filler")                  # a little more than what is in sight
    filler.setFixedHeight(area.viewport().height() + 60)
    area.widget().layout().insertWidget(1, filler)
    qtbot.waitUntil(down.isVisible, timeout=2000)
    down.setValue(start)
    added.show()
    # laid out again, the area's own bar too; the one shown waits for its timer
    QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
    inner = area._area.verticalScrollBar()
    assert inner.maximum() > 500 > down.maximum()
    area.ensureWidgetVisible(area.last)
    qtbot.wait(50)
    assert in_sight(area, area.last) and down.value() == inner.value() > 500
    assert down.maximum() == inner.maximum()
