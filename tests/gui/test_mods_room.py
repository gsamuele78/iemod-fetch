"""
The room each part of the mods page has, relative to what it shows: the search
box had 38 pixels beside three buttons, and its hint needs 173.
"""
import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtGui import QFontInfo  # noqa: E402
from PySide6.QtWidgets import QSplitter  # noqa: E402

from iemod_fetch_gui.pages.mods import DETAILS_LETTERS, NAME_LETTERS  # noqa: E402
from iemod_fetch_gui.window import MainWindow  # noqa: E402
from .test_mods import MODS, no_check  # noqa: E402

WIDE_MODS = [dict(MODS[0], kinds=["portraits and sound", "recruitable NPC"],
                  languages=["en_US", "it_IT"]),
             dict(MODS[1], kinds=["party customisation"])]


MANY_MODS = [dict(MODS[0], key=f"mod{n}", name=f"A mod of the many {n}",
                  version="v10.2.3-beta.4" if n == 7 else "1", languages=["en_US", "it_IT"],
                  kinds=["party customisation"] if n == 7 else ["quest"]) for n in range(60)]


def opened(qtbot, folder, size=None, bigger=1.0, mods=WIDE_MODS):
    """The wizard on its mods page, at the size it opens at or another one;
    the list arrives once it is shown, as it does for a player."""
    window = MainWindow(str(folder), load=lambda game, project: json.loads(json.dumps(mods)),
                        check=no_check)
    qtbot.addWidget(window)
    if bigger != 1.0:
        font = window.font()
        font.setPointSizeF(font.pointSizeF() * bigger)
        window.setFont(font)
    widget = window.mods
    window.stack.setCurrentWidget(widget)
    window.show()
    if size:
        window.resize(*size)
    qtbot.waitUntil(lambda: widget.findChild(QSplitter).width() > 0)
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("EET")
    qtbot.wait(20)
    return window, widget


def pages(window):
    return [window.stack.widget(i) for i in range(window.stack.count())]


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
    font = QFontInfo(window.font())
    assert window.minimumSizeHint().width() <= 960, (
        f"{font.family()!r}, average letter {window.fontMetrics().averageCharWidth()}: "
        f"{[(type(page).__name__, page.minimumSizeHint().width()) for page in pages(window)]}")
    assert window.width() == 960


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


def widths(widget):
    """Every width the page chose: its three parts, and the columns but the
    last, which Qt stretches."""
    return (widget.findChild(QSplitter).sizes(),
            [widget.tree.columnWidth(i) for i in range(widget.tree.columnCount() - 1)])


def resized(qtbot, window, *size):
    window.resize(*size)
    qtbot.wait(20)


def test_the_widths_do_not_depend_on_what_is_searched(qtbot, tmp_path):
    window, widget = opened(qtbot, tmp_path, (1282, 720), mods=MANY_MODS)
    expected = widths(widget)
    resized(qtbot, window, 1280, 720)
    widget.search.setText("zzzz")
    resized(qtbot, window, 1282, 720)
    widget.search.clear()
    qtbot.wait(20)
    assert widths(widget) == expected


def test_a_font_changed_while_searching_is_measured_on_every_row(qtbot, tmp_path):
    window, widget = opened(qtbot, tmp_path, (1900, 900), mods=MANY_MODS)
    font = window.font()
    font.setPointSizeF(font.pointSizeF() * 1.5)
    small = widths(widget)[1][1:]
    window.setFont(font)
    qtbot.wait(20)
    expected = widths(widget)
    assert all(new > old for new, old in zip(expected[1][1:], small, strict=True))
    font.setPointSizeF(font.pointSizeF() / 1.5)
    window.setFont(font)
    widget.search.setText("zzzz")
    font.setPointSizeF(font.pointSizeF() * 1.5)
    window.setFont(font)
    qtbot.wait(20)
    assert widths(widget) == expected
    assert all(widget.tree.topLevelItem(row).isHidden() for row in range(len(MANY_MODS)))


def test_the_widths_come_back_with_the_window(qtbot, tmp_path):
    window, widget = opened(qtbot, tmp_path, (1280, 720), mods=MANY_MODS)
    before = widths(widget)
    resized(qtbot, window, 1900, 900)
    assert widths(widget) != before
    resized(qtbot, window, 1280, 720)
    assert widths(widget) == before


def test_the_name_and_the_details_keep_their_least(qtbot, tmp_path):
    window, widget = opened(qtbot, tmp_path)
    letter = widget.fontMetrics().averageCharWidth()
    assert widget.tree.columnWidth(0) >= NAME_LETTERS * letter
    assert widget.tabs.width() >= widget.tabs.minimumSizeHint().width()
    # room for the list's least and the details': the details have theirs
    split = widget.findChild(QSplitter)
    kinds, others = widget._shown
    listed = max(split.widget(1).minimumSizeHint().width(),
                 others[0] + NAME_LETTERS * letter + 40)
    room = kinds + listed + DETAILS_LETTERS * letter + 20
    resized(qtbot, window, max(window.width() - split.width() + room, 960), 640)
    assert widget.tabs.width() >= DETAILS_LETTERS * letter


def test_a_dragged_handle_keeps_its_side_and_the_list_takes_the_rest(qtbot, tmp_path):
    window, widget = opened(qtbot, tmp_path, (1400, 760), mods=MANY_MODS)
    split = widget.findChild(QSplitter)
    split.moveSplitter(split.width() - 300, 2)
    kinds, listed, details = split.sizes()
    name = widget.tree.columnWidth(0)
    resized(qtbot, window, 1900, 760)
    assert split.sizes() == [kinds, listed + 500, details]
    assert widget.tree.columnWidth(0) == name + 500


def test_a_drag_shares_the_columns_at_once(qtbot, tmp_path):
    _window, widget = opened(qtbot, tmp_path, (1400, 760), mods=MANY_MODS)
    name, split = widget.tree.columnWidth(0), widget.findChild(QSplitter)
    listed = split.sizes()[1]
    split.moveSplitter(split.width() - split.sizes()[2] - 40, 2)
    given = listed - split.sizes()[1]
    assert given > 0 and widget.tree.columnWidth(0) == max(
        name - given, NAME_LETTERS * widget.fontMetrics().averageCharWidth())


def test_a_list_loaded_after_a_drag_keeps_it_and_can_show_its_own_kinds(qtbot, tmp_path):
    window, widget = opened(qtbot, tmp_path, (1400, 760), mods=[dict(MODS[0], kinds=["ui"])])
    split = widget.findChild(QSplitter)
    split.moveSplitter(split.width() - 300, 2)
    details = split.sizes()[2]
    widget.load = lambda game, project: json.loads(json.dumps(WIDE_MODS))
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("BGEE")
    qtbot.wait(20)
    assert split.sizes()[2] == details
    assert widget.categories.viewport().width() >= widget.categories.sizeHintForColumn(0)


def test_a_dragged_width_comes_back_after_a_narrow_window(qtbot, tmp_path):
    window, widget = opened(qtbot, tmp_path, (1400, 760))
    split = widget.findChild(QSplitter)
    split.moveSplitter(split.widget(0).width() + 90, 1)
    split.moveSplitter(split.width() - 330, 2)
    expected = widths(widget)
    resized(qtbot, window, window.minimumSizeHint().width(), 760)
    assert split.sizes()[0] < expected[0][0] and split.sizes()[2] < expected[0][2]
    resized(qtbot, window, 1400, 760)
    assert widths(widget) == expected


def test_only_the_handle_dragged_is_the_players(qtbot, tmp_path):
    _window, widget = opened(qtbot, tmp_path, (1400, 760))
    split = widget.findChild(QSplitter)
    split.moveSplitter(split.width() - 300, 2)
    kinds, _listed, details = split.sizes()
    widget.load = lambda game, project: [dict(MODS[0], kinds=["ui"])]
    with qtbot.waitSignal(widget.loaded, timeout=5000):
        widget.start("BGEE")
    qtbot.wait(20)
    assert split.sizes()[0] < kinds and split.sizes()[2] == details


def test_a_long_kind_does_not_hold_the_window_wide(qtbot, tmp_path):
    long = [dict(MODS[0], kinds=["a kind with a name nobody would ever choose " * 3])]
    window, widget = opened(qtbot, tmp_path, mods=long)
    least = window.minimumSizeHint().width()
    resized(qtbot, window, 1900, 760)
    assert window.minimumSizeHint().width() == least
    split = widget.findChild(QSplitter)
    assert widget.categories.width() <= split.width() // 3
