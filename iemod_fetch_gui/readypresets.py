"""
"Choose a ready preset..." (ADR-0095): what each is for, and how far it was
tried, before anything is ticked.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QPushButton,
                               QVBoxLayout, QWidget)

from iemod_fetch import api

from . import room
from .pages.install import _plain

TITLE = "Choose a ready preset"


def _bold(text: str, larger: float = 0) -> QLabel:
    label = _plain(text)
    font = label.font()
    font.setBold(True)
    font.setPointSizeF(font.pointSizeF() + larger)
    label.setFont(font)
    return label


class ReadyPresets(QDialog):
    def __init__(self, parent: QWidget | None, presets: list[dict]) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.presets = presets
        self.list = QListWidget()
        self.list.setAccessibleName("Ready presets")
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.addItems([f"{api.preset_kind(preset)}\n{preset['name']}" for preset in presets])
        self.list.setFixedWidth(22 * self.fontMetrics().averageCharWidth())
        self.area = room.scrolled(QWidget())
        room.Follow(self.area)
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
        whole.addWidget(_plain("It ticks the preset's components and no other. You can change "
                               "everything after, and nothing is installed yet."))
        whole.addWidget(room.Buttons([self.use, self.cancel], last=2))
        self.list.currentRowChanged.connect(self._show)
        self.list.setCurrentRow(0)
        room.fit(self, 860, 640)

    def chosen(self) -> dict:
        preset: dict = self.presets[self.list.currentRow()]
        return preset

    def _show(self, row: int) -> None:
        preset = self.presets[row]
        inside = QWidget()
        layout = QVBoxLayout(inside)
        layout.addWidget(_bold(preset["name"], 2))
        layout.addWidget(_plain(preset["summary"]))
        layout.addWidget(_bold(api.preset_level(preset)))
        layout.addWidget(_plain(f"For: {preset['for']}."))
        for heading, lines in api.preset_sections(preset):
            layout.addSpacing(6)
            layout.addWidget(_bold(heading))
            for line in lines:
                layout.addWidget(_plain(f"\N{BULLET} {line}"))
        layout.addStretch(1)
        self.area.setWidget(inside)
