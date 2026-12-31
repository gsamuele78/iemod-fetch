"""
"Choose a ready preset..." (ADR-0095): what each is for, and how far it was
tried, before anything is ticked.
"""
from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QVBoxLayout, QWidget)

from . import room

TITLE = "Choose a ready preset"
_WHICH = Qt.ItemDataRole.UserRole


def _whole(text: str) -> str:
    """No line ends inside "UI++": a word joiner on each side of a plus."""
    return text.replace("++", "\N{WORD JOINER}+\N{WORD JOINER}+")


def _label(text: str, bold: bool = False, larger: float = 0) -> QLabel:
    label = QLabel(_whole(text))
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    font = label.font()
    font.setBold(bold)
    if larger:
        font.setPointSizeF(font.pointSizeF() + larger)
    label.setFont(font)
    return label


class ReadyPresets(QDialog):
    """`presets` as api.ready_presets gives them, at least one."""

    def __init__(self, parent: QWidget | None, presets: Sequence[dict]) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.presets = list(presets)
        self.list = QListWidget()
        self.list.setAccessibleName("Ready presets")
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setFixedWidth(26 * self.fontMetrics().averageCharWidth())
        self._list()
        self.area = room.scrolled(QWidget())
        self.area.tab_stop("The preset, what it was tried with and what not")  # text alone
        self.use = QPushButton("Use this preset")
        self.use.setAutoDefault(False)
        self.use.clicked.connect(self.accept)
        self.cancel = QPushButton("Cancel")
        self.cancel.setDefault(True)            # Enter changes nothing
        self.cancel.clicked.connect(self.reject)
        both = QHBoxLayout()
        both.addWidget(self.list)
        both.addWidget(self.area, 1)
        whole = QVBoxLayout(self)
        whole.addLayout(both, 1)
        whole.addWidget(_label("It ticks the preset's components and no other. You can change "
                               "everything after, and nothing is installed yet."))
        whole.addWidget(room.Buttons([self.use, self.cancel], last=2))
        self.list.currentItemChanged.connect(lambda _now, _before: self._show())
        self.list.setCurrentRow(1)              # under its heading
        room.fit(self, 860, 640)

    def _list(self) -> None:
        """Each kind of game a heading, its presets under it."""
        kinds = dict.fromkeys(preset["kind"] for preset in self.presets)
        for kind in kinds:
            heading = QListWidgetItem(kind)
            heading.setFlags(Qt.ItemFlag.NoItemFlags)       # the arrows pass over it
            heading.setForeground(self.list.palette().text())
            font = self.list.font()
            font.setBold(True)
            font.setPointSizeF(font.pointSizeF() - 1)
            heading.setFont(font)
            self.list.addItem(heading)
            for at, preset in enumerate(self.presets):
                if preset["kind"] == kind:
                    item = QListWidgetItem(_whole(preset["name"]))
                    item.setData(_WHICH, at)
                    # one name can be under both headings
                    item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{preset['name']}, {kind}")
                    self.list.addItem(item)

    def chosen(self) -> dict:
        item = self.list.currentItem()
        preset: dict = self.presets[item.data(_WHICH)]
        return preset

    def _show(self) -> None:
        preset = self.chosen()
        inside = QWidget()
        layout = QVBoxLayout(inside)
        layout.addWidget(_label(preset["name"], bold=True, larger=2))
        layout.addWidget(_label(preset["summary"]))
        layout.addWidget(_label(preset["said"], bold=True))
        layout.addWidget(_label(f"For: {preset['for']}."))
        for line in preset["game"]:
            layout.addWidget(_label(line))
        for heading, lines in preset["sections"]:
            layout.addSpacing(6)
            layout.addWidget(_label(heading, bold=True))
            for line in lines:
                layout.addWidget(_label(f"\N{BULLET} {line}"))
        layout.addStretch(1)
        self.area.setWidget(inside)
