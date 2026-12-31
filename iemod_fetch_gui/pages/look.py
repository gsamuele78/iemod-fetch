"""
Under a mod's details, when no list knows its components: download it to see
them (ADR-0097).

The download is the wizard's own, of that mod alone (api.download_mod): the same
checks, the same record. selection.json is not touched, and nothing is ticked: a
mod looked at and not chosen is not installed. When it cannot be downloaded,
why is said here, with its page and "Choose the saved file..." (ADR-0052).

One at a time; what was said of a mod is said again when its row is selected
again. The page makes the row again: this only hands it the new entry.
"""
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout,
                               QWidget)

from iemod_fetch import api

_LOG = logging.getLogger("iemod_fetch.page")
LONGEST = 400                   # letters of a reason shown here
EVERY_S = 0.1                   # how often the bytes are said
UNKNOWN = "What is in this mod is not known until it is downloaded."
NONE_FOR_GAME = "BWS-NG's list has no component of it for this game."
WAIT = "The list of mods is being read: this mod can be downloaded after."
NO_FOLDER = ("It cannot be downloaded from here: the lists give it no name a folder can have, and "
             "what its folder is called is not known.")
DONE = ("Downloaded: its components are in the list. Nothing is ticked, and what you do not tick "
        "is not installed.")

# (project folder, mod, on_event, cancel, supplied) -> its record
Downloader = Callable[..., dict]
# (game, mod key, project) -> its entry of the list, made again
Reader = Callable[[str, str, dict], dict | None]


def is_unknown(mod: dict) -> bool:
    """Whether no source has a component of this mod: one only a preset or a
    saved choice asks for is not known either (ADR-0095)."""
    return not any(not component.get("awaited") for tp2 in mod.get("tp2s") or []
                   for component in tp2["components"])


def can_look(mod: dict) -> bool:
    """Whether it can be downloaded to see them: by a name a folder can have."""
    return is_unknown(mod) and api.can_download_mod(_folder(mod))


def _folder(mod: dict) -> str:
    return str(mod.get("tp2") or mod.get("key") or "")


class _Bridge(QObject):
    """Carries what the worker thread says to the page's own."""
    said = Signal(str)


class LookPanel(QWidget):
    started = Signal()
    ended = Signal()                    # after `read`, when there was one
    read = Signal(str, dict)            # a mod's key and its new entry

    def __init__(self, project_dir: str, download: Downloader, reader: Reader,
                 run: Callable[..., QThread], choose_file: Callable[[QWidget, str], str],
                 open_url: Callable[[str, QWidget], object]) -> None:
        super().__init__()
        self.project_dir, self.download, self.reader = project_dir, download, reader
        self._in_thread, self.choose_file, self.open_url = run, choose_file, open_url
        self.game = ""
        self.mod: dict = {}             # the one shown
        self._works: dict = {}          # the one being downloaded
        self._told: dict[str, str] = {}         # by key: how its download ended
        self._thread: QThread | None = None
        self._held = False              # the list is being read: its rows are about to go
        self._cancel = threading.Event()
        self._bridge = _Bridge()
        self._bridge.said.connect(self._say_work)
        self.said = QLabel()
        self.said.setTextFormat(Qt.TextFormat.PlainText)        # sites' and catalogues' words
        self.said.setWordWrap(True)
        self.said.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)                 # a site need not say the size
        self.bar.setAccessibleName("Downloading the mod")
        self.download_button = QPushButton("Download it to see its components")
        self.page_button = QPushButton("Open the mod's page")
        self.supply_button = QPushButton("Choose the saved file...")
        self.supply_button.setToolTip("Take the mod from the file you saved from its page: it is "
                                      "checked as a download is. Only that file is read.")
        self.cancel_button = QPushButton("Cancel")
        self.download_button.clicked.connect(self._download)
        self.page_button.clicked.connect(lambda: self.open_url(self._page(), self))
        self.supply_button.clicked.connect(self._supply)
        self.cancel_button.clicked.connect(self.stop)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.said)
        layout.addWidget(self.bar)
        # one under the other: side by side they are wider than the details
        for button in (self.download_button, self.page_button, self.supply_button,
                       self.cancel_button):
            row = QHBoxLayout()
            row.addWidget(button)
            row.addStretch(1)
            layout.addLayout(row)
        self.show_mod({})

    # -------------------------------------------------------------- shown
    def show_mod(self, mod: dict) -> None:
        self.mod = mod
        self._show()

    def new_list(self) -> None:
        """Another list is shown, or none: what was said was of the old one."""
        self._told.clear()
        self.show_mod({})

    def hold(self, held: bool) -> None:
        """No download starts while the list is being read."""
        self._held = held
        self._show()

    def _page(self) -> str:
        page = str(self.mod.get("page") or "")
        return page if page.startswith(("https://", "http://")) else ""

    def _show(self) -> None:
        busy = self.running()
        unknown = bool(self.mod) and is_unknown(self.mod)
        told = self._told.get(self.mod.get("key", ""), "")
        possible = can_look(self.mod)
        if not busy:
            self.said.setText(
                told or (NO_FOLDER if unknown and not possible else WAIT if self._held
                         else f"{NONE_FOR_GAME} Its own files decide, once it is downloaded."
                         if self.mod.get("none_for_game") else UNKNOWN))
        self.bar.setVisible(busy)
        self.cancel_button.setVisible(busy)
        self.cancel_button.setEnabled(busy and not self._cancel.is_set())
        for button in (self.download_button, self.supply_button, self.page_button):
            button.setVisible(possible)
            button.setEnabled(not busy and not self._held)
        self.page_button.setVisible(unknown and bool(self._page()))
        self.page_button.setEnabled(not busy)
        self.setVisible(busy or unknown or bool(told))

    def _name(self) -> str:
        return str(self._works.get("name") or self._works.get("key") or "")

    def _say_work(self, what: str) -> None:
        if self.running():                      # else it is said how it ended
            self.said.setText(f"{self._name()}: {what}")

    # ------------------------------------------------------------ running
    def running(self) -> bool:
        return self._thread is not None

    def _download(self) -> None:
        self.start()                            # clicked() passes a bool: not a file

    def _supply(self) -> None:
        path = self.choose_file(self, str(self.mod.get("name") or self.mod.get("tp2") or ""))
        if path:
            self.start(path)

    def start(self, supplied: str | None = None) -> None:
        if self.running() or self._held or not self.mod or not can_look(self.mod):
            return
        self._works = self.mod
        self._cancel = threading.Event()
        cancel, folder, game = self._cancel, self.project_dir, self.game
        key, name = self._works["key"], _folder(self._works)
        download, reader, tell, last = self.download, self.reader, self._bridge.said.emit, [0.0]

        def on_event(event: dict) -> None:
            kind = event.get("event")
            if kind == "mod_extracting":
                tell("unpacking and checking...")
            elif kind == "download_progress":
                now, count, total = time.monotonic(), event.get("bytes"), event.get("total")
                if now - last[0] >= EVERY_S or count == total:
                    last[0] = now
                    done = size(int(count or 0))
                    tell(f"downloading, {done} of {size(int(total))}..." if total
                         else f"downloading, {done}...")

        def work() -> tuple[dict, dict | None]:
            record = download(folder, name, on_event=on_event, cancel=cancel, supplied=supplied)
            there = record["status"] in ("ok", "skipped")
            return record, reader(game, key, api.load_project(folder)) if there else None
        self._thread = self._in_thread(work, self._done, self._failed, self._finished, owner=self)
        self._say_work("asking where it is...")
        self._show()
        self.started.emit()

    def stop(self) -> None:
        """Stop at the next chunk."""
        self._cancel.set()
        self._say_work("stopping...")
        self.cancel_button.setEnabled(False)

    def _done(self, outcome: tuple[dict, dict | None]) -> None:
        record, entry = outcome
        key = self._works["key"]
        self._told[key] = self._ended_as(record, entry)
        _LOG.info("%s looked at: %s %s", key, record["status"], record["detail"])
        if entry is not None and not is_unknown(entry):
            self._thread = None                 # its row is made again as of one at rest
            self.read.emit(key, entry)

    def _ended_as(self, record: dict, entry: dict | None) -> str:
        if record["status"] == "cancelled":
            return "Stopped: the mod was not downloaded."
        if record["status"] in ("ok", "skipped"):
            if entry is not None and not is_unknown(entry):
                return DONE
            return (f"Downloaded as {record['folder']}, but no components were found for this "
                    "row: the lists may know the mod by another name.")
        detail, after = record["detail"], record.get("try_after")
        if len(detail) > LONGEST:               # each link tried, and why: the log has it all
            detail = detail[:LONGEST] + "... (the rest is in the log)"
        if after:
            return (f"Not downloaded: the site allows no more requests for now. Try again after "
                    f"{after}.\n{detail}")
        return (f"Not downloaded: {detail}\nIf you can get it from its page, save the "
                "file, then choose it here.")

    def _failed(self, message: str) -> None:
        self._told[self._works["key"]] = f"Not downloaded: {message}"

    def _finished(self) -> None:
        self._thread = None
        self._show()
        self.ended.emit()


def size(count: int) -> str:
    value: Any = float(count)
    for unit in ("B", "KiB", "MiB"):
        if value < 1024:
            return f"{value:,.0f} {unit}" if unit == "B" else f"{value:,.1f} {unit}"
        value /= 1024
    return f"{value:,.1f} GiB"
