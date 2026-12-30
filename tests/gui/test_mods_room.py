"""
The room each part of the mods page has, relative to what it shows: the search
box had 38 pixels beside three buttons, and its hint needs 173.
"""
import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QSplitter  # noqa: E402

from iemod_fetch_gui.window import MainWindow  # noqa: E402
from .test_mods import MODS, no_check  # noqa: E402

WIDE_MODS = [dict(MODS[0], kinds=["portraits and sound", "recruitable NPC"],
                  languages=["en_US", "it_IT"]),
             dict(MODS[1], kinds=["party customisation"])]


def opened(qtbot, folder, size=None, bigger=1.0):
    """The wizard on its mods page, at the size it opens at or another one."""
    window = MainWindow(str(folder), load=lambda game, project: json.loads(json.dumps(WIDE_MODS)),
                        check=no_check)
    qtbot.addWidget(window)
    if bigger != 1.0:
        font = window.font()
        font.setPointSizeF(font.pointSizeF() * bigger)
        window.setFont(font)
    widget = window.mods
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    window.stack.setCurrentWidget(widget)
    window.show()
    if size:
        window.resize(*size)
    qtbot.waitUntil(lambda: widget.findChild(QSplitter).width() > 0)
    qtbot.wait(20)
    return window, widget


def shown_columns(tree):
    header = tree.header()
    return [i for i in range(tree.columnCount())
            if header.sectionViewportPosition(i) + header.sectionSize(i)
            <= tree.viewport().width()]


@pytest.mark.parametrize("size, bigger", [(None, 1.0), ((800, 600), 1.0), ((1280, 720), 1.0),
                                          (None, 1.5), (None, 2.0)])
def test_the_search_and_the_kinds_can_be_read(qtbot, tmp_path, size, bigger):
    _window, widget = opened(qtbot, tmp_path, size, bigger)
    search, kinds = widget.search, widget.categories
    assert search.width() > search.fontMetrics().horizontalAdvance(search.placeholderText())
    assert kinds.viewport().width() >= kinds.sizeHintForColumn(0)


def test_the_page_does_not_widen_the_window_it_opens_in(qtbot, tmp_path):
    window, _widget = opened(qtbot, tmp_path)
    assert window.width() == 960 and window.minimumSizeHint().width() <= 960


def test_the_details_give_room_first_and_every_column_shows_when_it_can(qtbot, tmp_path):
    window, widget = opened(qtbot, tmp_path)
    assert {0, 1} <= set(shown_columns(widget.tree))
    narrow = widget.tabs.width()
    assert narrow < widget.findChild(QSplitter).width() // 3
    name = widget.tree.columnWidth(0)
    window.resize(1280, 720)
    qtbot.waitUntil(lambda: shown_columns(widget.tree) == [0, 1, 2, 3, 4])
    assert widget.tabs.width() > narrow
    # the list grows on: the name takes the room, not the last column alone
    window.resize(1900, 900)
    qtbot.waitUntil(lambda: widget.tree.columnWidth(0) > name * 1.5)


def test_a_width_the_player_dragged_is_kept(qtbot, tmp_path):
    window, widget = opened(qtbot, tmp_path, (1280, 720))
    widget.findChild(QSplitter).moveSplitter(widget.findChild(QSplitter).widget(0).width() + 60, 1)
    wide = widget.categories.width()
    widget.tree.header().resizeSection(0, 333)
    window.resize(1400, 760)
    qtbot.wait(20)
    assert widget.categories.width() >= wide - 1
    assert widget.tree.columnWidth(0) == 333
