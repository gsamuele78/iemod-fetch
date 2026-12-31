"""
Phase 1 - game and folders (GUI-AUDIT item 15).

Which game is being built (EET, BGEE or BG2EE), where its folders are, and the
languages to install in. The folders are checked as WeiDU's GAME_IS sees them
(api.check_game_folders) while they are typed, and Next stays disabled until
they are what the game needs. Leaving the phase saves the project's
iemod-fetch.ini, which the command line reads too.
"""
import html

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QRadioButton, QVBoxLayout, QWidget)

from iemod_fetch import api
from iemod_fetch_gui import room
from iemod_fetch_gui import text as qtext

GAMES = {
    "EET": "Enhanced Edition Trilogy: BG:EE with Siege of Dragonspear, merged into BG2:EE",
    "BGEE": "Baldur's Gate: Enhanced Edition",
    "BG2EE": "Baldur's Gate II: Enhanced Edition",
}
NEEDS = {"EET": ("bgee", "bg2ee"), "BGEE": ("bgee",), "BG2EE": ("bg2ee",)}
CHECK_DELAY_MS = 250      # typing a path re-checks once the typing stops


class FolderRow(QWidget):
    """A path field with a Browse button."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.title = title
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("the folder that holds chitin.key")
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.edit, 1)
        layout.addWidget(browse)

    def _browse(self) -> None:
        folder = qtext.choose_folder(self, self.title, self.edit.text(),
                                     known=f"the field holds {self.edit.text()!r}")
        if folder:
            self.edit.setText(folder)

    def path(self) -> str | None:
        return self.edit.text().strip() or None


class GamePage(QWidget):
    completeChanged = Signal(bool)
    startOver = Signal()                    # asked for beside what was chosen before

    def __init__(self, project_dir: str) -> None:
        super().__init__()
        self.project_dir = project_dir
        self.result: dict = {"ok": False, "problems": [], "notes": []}
        self.load_problem: str | None = None

        self.game_buttons = QButtonGroup(self)
        games = QGroupBox("Game")
        games_layout = QVBoxLayout(games)
        self.radios: dict[str, QRadioButton] = {}
        for code, text in GAMES.items():
            radio = QRadioButton(f"{code} - {text}")
            self.radios[code] = radio
            self.game_buttons.addButton(radio)
            games_layout.addWidget(radio)
            radio.toggled.connect(self._game_changed)

        self.bgee = FolderRow("The BG:EE game folder")
        self.bg2ee = FolderRow("The BG2:EE game folder")
        self.folders = QGroupBox("Game folders")
        self.folder_form = QFormLayout(self.folders)
        self.folder_form.addRow("BG:EE folder", self.bgee)
        self.folder_form.addRow("BG2:EE folder", self.bg2ee)
        for row in (self.bgee, self.bg2ee):
            row.edit.textChanged.connect(self._schedule_check)

        self.preferred = room.Choice()
        self.fallback = room.Choice()
        self.fallback.addItem("(none)", None)
        for language in api.languages():
            label = f"{language['name']} ({language['code']})"
            self.preferred.addItem(label, language["code"])
            self.fallback.addItem(label, language["code"])
        for combo in (self.preferred, self.fallback):       # the game's follows them
            combo.activated.connect(lambda _index: self.check())
        languages = QGroupBox("Languages")
        languages_form = QFormLayout(languages)
        languages_form.addRow("Install in", self.preferred)
        languages_form.addRow("else in", self.fallback)
        # which dialog.tlk of the game they go to: the one it is then played in (ADR-0100)
        self.texts = room.Choice()
        self.texts.activated.connect(self._texts_chosen)
        self._speechless = False                    # not every game has the one asked for
        self._asked: str | None = None              # None: as the mods, where the game has it
        languages_form.addRow("Play the game in", self.texts)
        hint = QLabel("The first two choose which translation of each mod is installed; a mod that "
                      "offers neither keeps the language its list names, and is reported. The last "
                      "is the game's own language: the mods' texts are added to that one alone, and "
                      "are missing when the game is played in another.")
        hint.setWordWrap(True)
        languages_form.addRow(hint)

        self.findings = QLabel()
        self.findings.setWordWrap(True)
        # what it says can be copied: a folder's path, the Flatpak's override
        # command (review of #135)
        self.findings.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        # a project goes on from where it was: seen here, with the way back (ADR-0098)
        self.before = QWidget()
        self.before_text = QLabel()
        self.before_text.setTextFormat(Qt.TextFormat.PlainText)
        self.before_text.setWordWrap(True)
        self.over_button = QPushButton("Start over...")
        self.over_button.clicked.connect(self.startOver)
        before = QHBoxLayout(self.before)
        before.setContentsMargins(0, 0, 0, 0)
        before.addWidget(self.before_text, 1)
        before.addWidget(self.over_button)
        self.before.hide()

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h2>1. Game and folders</h2>"))
        layout.addWidget(self.before)
        layout.addWidget(games)
        layout.addWidget(self.folders)
        layout.addWidget(languages)
        layout.addWidget(self.findings)
        layout.addStretch(1)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(CHECK_DELAY_MS)
        self.timer.timeout.connect(self.check)
        self._load()

    # ------------------------------------------------------------ state
    def game(self) -> str | None:
        return next((code for code, radio in self.radios.items() if radio.isChecked()),
                    None)

    def language_preference(self) -> list[str]:
        out = [self.preferred.currentData()]
        if self.fallback.currentData() and self.fallback.currentData() not in out:
            out.append(self.fallback.currentData())
        return out

    def is_complete(self) -> bool:
        return bool(self.game()) and bool(self.result.get("ok")) and not self._speechless

    def _load(self) -> None:
        project = api.load_project(self.project_dir)
        self.load_problem = project.get("problem")
        self.radios[project["game"] or "EET"].setChecked(True)
        self.bgee.edit.setText(project["bgee_dir"] or "")
        self.bg2ee.edit.setText(project["bg2ee_dir"] or "")
        wanted = project["language_preference"] or ["en_US"]
        self._select(self.preferred, wanted[0])
        self._select(self.fallback, wanted[1] if len(wanted) > 1 else
                     ("en_US" if wanted[0] != "en_US" else None))
        self._asked = project["game_language"]
        self.check()

    def say_before(self, text: str) -> None:
        """What was chosen in this project before; "" when nothing was."""
        self.before_text.setText(text)
        self.before.setVisible(bool(text))

    def forget_folders(self) -> None:
        for row in (self.bgee, self.bg2ee):
            row.edit.clear()
        self.check()

    def take(self, other: GamePage) -> None:
        """What is on another page of the same project, saved or not."""
        self.radios[other.game() or "EET"].setChecked(True)
        for mine, theirs in ((self.bgee, other.bgee), (self.bg2ee, other.bg2ee)):
            mine.edit.setText(theirs.edit.text())
        for combo, their in ((self.preferred, other.preferred), (self.fallback, other.fallback)):
            combo.setCurrentIndex(their.currentIndex())
        self._asked = other._asked
        self.check()

    @staticmethod
    def _select(combo: QComboBox, code: str | None) -> None:
        index = combo.findData(code)
        combo.setCurrentIndex(max(index, 0))

    def save(self) -> str:
        game = self.game() or "EET"
        return api.save_project(self.project_dir, game, self.bgee.path(),
                                self.bg2ee.path(), self.language_preference(), self._asked)

    # ----------------------------------------------------------- checks
    def _game_changed(self, checked: bool) -> None:
        if not checked:
            return
        needs = NEEDS[self.game() or "EET"]
        self.folder_form.setRowVisible(self.bgee, "bgee" in needs)
        self.folder_form.setRowVisible(self.bg2ee, "bg2ee" in needs)
        self._schedule_check()

    def _texts_chosen(self) -> None:
        self._asked = self.texts.currentData()
        self.check()

    def _look_at_texts(self) -> dict:
        """The language of the game the mods' texts go to, by what is on the page."""
        game = self.game() or "EET"
        folders = {"bgee": self.bgee.path() or "", "bg2ee": self.bg2ee.path() or ""}
        texts = api.game_texts(
            self.project_dir, {{"bgee": "BGEE"}.get(need, game): folders[need]
                               for need in NEEDS[game]}, self.language_preference(),
            self._asked or "")
        self._show_texts(texts)
        self._speechless = bool(texts["problem"])
        return texts

    def _show_texts(self, found: dict) -> None:
        """The languages every game has; the one an installation goes on in alone."""
        self.texts.clear()
        if found["begun"]:
            self.texts.addItem(found["name"], self._asked)
        else:
            known = found["offered"] is not None
            self.texts.addItem("Automatic" + (f": {found['first']}" if known else ""), None)
            for one in found["offered"] or ():
                self.texts.addItem(one["name"], one["code"])
            if self._asked and self.texts.findData(self._asked) < 0:
                self.texts.addItem(found["name"] + (" - not in the game" if known else ""),
                                   self._asked)
            self._select(self.texts, self._asked)
        self.texts.setEnabled(not found["begun"])

    def _schedule_check(self) -> None:
        # What was checked no longer holds: Next waits for the new check.
        self.result = {"ok": False, "problems": [], "notes": []}
        self.completeChanged.emit(False)
        self.timer.start()

    def check(self) -> dict:
        """Check the folders now; the result decides whether Next is enabled."""
        self.timer.stop()
        texts = self._look_at_texts()
        game = self.game() or "EET"
        self.result = api.check_game_folders(game, self.bgee.path(), self.bg2ee.path(),
                                              self.project_dir)
        e = html.escape                       # paths and the folders' own names
        lines = [f"<b>Problem:</b> {e(problem)}" for problem in self.result["problems"]]
        lines += [f"<b>Warning:</b> {e(warning)}" for warning in self.result.get("warnings", [])]
        if self.result["ok"] and not self.result.get("begun"):
            lines.insert(0, f"<b>The folders are what {game} needs.</b>")
        if self.load_problem:
            lines.append(f"<b>The project's {api.PROJECT_FILE} could not be read</b> "
                         f"({e(self.load_problem)}). The command line reads the same file: "
                         f"fix it there.")
        lines += [f"Not checked: {e(note)}" if note.startswith(("the patch", "whether"))
                  else f"Note: {e(note)}" for note in self.result["notes"]]
        if self.result["ok"]:                       # the folders first
            lines += [f"Note: {e(note)}" for note in texts["notes"]]
            if texts["problem"]:
                lines.append(f"<b>Problem:</b> {e(texts['problem'])}." + (
                    "" if texts["begun"] else " Choose another in \"Play the game in\", or add it "
                    "to the game."))
        self.findings.setText("<br>".join(lines))
        self.completeChanged.emit(self.is_complete())
        return self.result
