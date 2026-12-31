"""
Phase 4 - download and extraction (GUI-AUDIT item 18, ADR-0039).

The project's selection fetched by the run the command line makes in the
project (api.download_selection): each mod downloaded, its checksum checked,
its archive unpacked and checked for the tp2 it must contain, then staged in
the target. The two are one step per mod in the engine, so they are one page:
a row per mod says which it is at.

Nothing starts until the player asks: it is the network and the disk. Cancel
stops the downloads and the unpackings; what finished stays. Running again
resumes - a mod already there and verified is skipped - and "Retry the failed"
runs only those. A mod from somewhere else than GitHub whose GitHub release is
newer gets a box in "Newer release" (GUI-AUDIT item 59): nothing is replaced
until the player ticks it and asks, as --take-newer does on the command line.

A mod this tool cannot download - its page behind Cloudflare, a JavaScript
button, a login (GUI-AUDIT item 68, ADR-0052) - can be supplied by hand:
"Open the mod's page" opens the selected row's page in the browser, and
"Choose the saved file..." takes the file the player saved there, held to the
checks a download is held to (api.supply_download). Only the file chosen is
read; no folder is scanned or watched. The run's events come from its worker threads; they reach the
page through a queued signal, and a mod's byte count at most ten times a
second, so the window stays responsive however fast the network is.
"""
import threading
import time
import logging
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QThread, Qt, QUrl, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMessageBox, QPushButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from iemod_fetch import api
from iemod_fetch_gui import room
from iemod_fetch_gui import text as qtext
from iemod_fetch_gui.opening import open_outside


from .mods import LIST_THEM, _in_thread, show_absent

# (folder, on_event, cancel, only) - and take_newer=[...] when the player asks
Downloader = Callable[..., dict]
PROGRESS_EVERY_S = 0.1
DETAIL, NEWER = 3, 4                            # the table's columns
PAGE = Qt.ItemDataRole.UserRole + 1             # a row's page, on column 0
DONE = ("ok", "skipped")
# also after another choice, with every mod of it here from before
NOT_LOOKED = "Press Download: what is here already is checked, not downloaded again."
STATES = {"ok": "Done", "skipped": "Already there", "failed": "Failed",
          "manual": "No download found", "conflict": "Not installed (conflict)",
          "cancelled": "Cancelled", "planned": "Planned"}

_LOG = logging.getLogger("iemod_fetch.page")


def download_project(folder: str, on_event: Callable[[dict], None],
                     cancel: threading.Event, only: list[str],
                     take_newer: list[str] | None = None,
                     supplied: dict[str, str] | None = None) -> dict:
    """The real downloader: the run the command line makes in the project;
    `supplied` ({mod: path}) installs the files the player saved (item 68)."""
    return api.download_selection(folder, on_event=on_event, cancel=cancel, only=only,
                                  take_newer=take_newer or (), supplied=supplied)


def _choose_file(parent: QWidget, mod: str) -> str:
    """The file the player saved for `mod`, or '' when they cancel."""
    return qtext.choose_file(
        parent, f"The file you saved for {mod}", "",
        "Mod archives (*.zip *.7z *.rar *.tar *.tar.gz *.tgz *.tar.bz2 *.tbz2 *.iemod "
        "*.exe);;All files (*)", known=f"{mod} could not be downloaded")


def _open_url(url: str, parent: QWidget) -> None:
    open_outside(QUrl(url), parent, lambda: qtext.information(
        parent, "The mod's page", f"It could not be opened from here. It is:\n{url}"))


LEAST_ROWS = 6      # of the table, in the smallest window: the page scrolls instead
SHOWN = 10          # mods named in the question itself; all of them in its details


# the question's box, in text.py with every other window (ADR-0080)
confirmation_box = qtext.question_box


def _confirm(parent: QWidget, title: str, text: str, details: str) -> bool:
    answer = qtext.question_with_details(parent, title, text, details)
    return bool(answer == QMessageBox.StandardButton.Yes)


def _size(count: int) -> str:
    value = float(count)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:,.0f} {unit}" if unit == "B" else f"{value:,.1f} {unit}"
        value /= 1024
    return ""                                   # not reached


class _Bridge(QObject):
    """Carries an event from a worker thread to the page's own thread."""
    event = Signal(object)


class DownloadPage(QWidget):
    completeChanged = Signal(bool)
    finished = Signal()                         # a run has ended
    forgetWanted = Signal()     # what today's list of mods lacks: the window's to do

    def __init__(self, project_dir: str, download: Downloader = download_project,
                 choose_file: Callable[[QWidget, str], str] = _choose_file,
                 open_url: Callable[[str, QWidget], object] = _open_url,
                 confirm: Callable[[QWidget, str, str, str], bool] = _confirm) -> None:
        super().__init__()
        self.project_dir = project_dir
        self.download = download
        self.confirm = confirm
        self.choose_file, self.open_url = choose_file, open_url
        self.result: dict = {}
        self.rows: dict[str, QTreeWidgetItem] = {}
        self._thread: QThread | None = None
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._last: dict[str, float] = {}
        self._only: list[str] = []
        self._selection: object = None
        self._bridge = _Bridge()
        self._bridge.event.connect(self._on_event)

        self.summary = QLabel(NOT_LOOKED)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        self.start_button = QPushButton("Download")
        self.cancel_button = QPushButton("Cancel")
        self.retry_button = QPushButton("Retry the failed")
        self.newer_button = QPushButton("Install the ticked newer releases")
        self.start_button.clicked.connect(self._start_all)
        self.cancel_button.clicked.connect(self.stop)
        self.retry_button.clicked.connect(self.retry)
        self.newer_button.clicked.connect(self.take_newer)
        self.tick_all_button = QPushButton("Tick every newer release")
        self.tick_all_button.clicked.connect(self.tick_all)
        # item 68: a mod this tool cannot download, supplied by hand
        self.page_button = QPushButton("Open the mod's page")
        self.supply_button = QPushButton("Choose the saved file...")
        self.page_button.clicked.connect(self.open_page)
        self.supply_button.clicked.connect(self.supply)
        self.page_button.setToolTip(
            "Open the selected mod's page in your browser, to download it there "
            "when this tool cannot (a page behind Cloudflare or a button).")
        self.supply_button.setToolTip(
            "Install the selected mod from the file you saved: it is checked as a "
            "download is - an archive holding this mod, and the pinned checksum "
            "when there is one. Only the file you choose is read.")
        self.page_button.setEnabled(False)
        self.supply_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.retry_button.setEnabled(False)
        self.newer_button.setEnabled(False)
        self.tick_all_button.setEnabled(False)
        self.tick_all_button.setToolTip("Tick the box of every mod GitHub has a newer "
                                        "release of; nothing is installed until asked")
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels(["Mod", "State", "Downloaded", "Detail",
                                    "Newer release"])
        self.table.setColumnWidth(0, 200)
        self.table.setColumnWidth(1, 150)
        self.table.setColumnWidth(2, 140)
        self.table.setColumnWidth(DETAIL, 320)
        self.table.itemChanged.connect(lambda *_: self._buttons())
        self.table.currentItemChanged.connect(lambda *_: self._buttons())
        # the box sits in the last column, which the keyboard does not reach:
        # Space on a row with an offer ticks it
        self.table.installEventFilter(self)
        self.table.setAccessibleName("Mods of the selection")
        room.least_rows(self.table, LEAST_ROWS)
        self.newer_button.setAccessibleName("Install the ticked newer releases")
        self.newer_button.setToolTip(
            "Replace each ticked mod with its newer GitHub release or tag; the copy there "
            "is kept aside. Space ticks the selected row's offer.")
        self._taking: dict[str, tuple] = {}

        buttons = QHBoxLayout()
        buttons.addWidget(self.start_button)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.retry_button)
        buttons.addWidget(self.page_button)
        buttons.addWidget(self.supply_button)
        buttons.addStretch(1)
        # the newer releases on a row of their own: the page is no wider for them
        newer = QHBoxLayout()
        newer.addWidget(self.newer_button)
        newer.addWidget(self.tick_all_button)
        newer.addStretch(1)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h2>4. Download and extraction</h2>"))
        intro = QLabel(
            "Each mod of the selection is downloaded, its archive unpacked and "
            "checked for the mod it must contain, then put in the project's mod "
            "folder. A mod already there and verified is not downloaded again, so "
            "you can stop and carry on later - here or with the command line.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.absent = QLabel()
        self.absent.setTextFormat(Qt.TextFormat.PlainText)
        self.absent.setWordWrap(True)
        self.forget_button = QPushButton("Forget them")
        self.forget_button.setToolTip("Take them out of the saved selection")
        self.forget_button.clicked.connect(self.forgetWanted)
        kept = QHBoxLayout()
        kept.addWidget(self.absent, 1)
        self._absent: list[str] = []
        self._may_forget = True
        self.list_button = QPushButton(LIST_THEM)
        self.list_button.clicked.connect(lambda: show_absent(self, self._absent))
        kept.addWidget(self.list_button)
        kept.addWidget(self.forget_button)
        self.tell_absent([])
        layout.addLayout(kept)
        layout.addLayout(buttons)
        layout.addLayout(newer)
        layout.addWidget(self.summary)
        layout.addWidget(self.table, 1)

    def tell_absent(self, names: list[str], known: bool = True) -> None:
        """What is chosen and today's list of mods does not have, named; `known`:
        whether there is a list, without which nothing is forgotten."""
        self._absent, self._may_forget = list(names), known
        self.forget_button.setEnabled(known and not self.running())
        self.list_button.setVisible(len(names) > 5)
        self.absent.setText("" if not names else (
            f"{len(names)} chosen component(s) are not in today's list of mods: "
            + ", ".join(names[:5]) + (", ..." if len(names) > 5 else "")
            + ". Their mods are looked for all the same, but they will not be installed. A mod "
              "nothing can download stops here: forget them to go on without."))
        self.absent.setVisible(bool(names))
        self.forget_button.setVisible(bool(names))

    def drop(self, folders: list[str]) -> None:
        """These mods are chosen no more: their rows, a failed one too, go."""
        for folder in [name for name in self.rows if api.folder_key(name) in folders]:
            self.table.takeTopLevelItem(self.table.indexOfTopLevelItem(self.rows.pop(folder)))
        if self.result:                         # what was said of them goes too
            records, counts = [], dict(self.result["counts"])
            for record in self.result["records"]:
                if api.folder_key(record["folder"]) in folders:
                    counts[record["status"]] -= 1
                else:
                    records.append(record)
            self.result = {**self.result, "records": records, "counts": counts}
            self._sum_up(self.result)
        self._buttons()
        self.completeChanged.emit(self.is_complete())

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            room.least_rows(self.table, LEAST_ROWS)

    # ------------------------------------------------------------ running
    def prepare(self, selection: object) -> None:
        """
        Entered with `selection` (anything comparable): what an earlier run
        showed of another selection no longer holds - a new mod was never
        downloaded, a dropped one is no longer the player's to retry.
        """
        if selection == self._selection or self.running():
            return
        self._selection = selection
        self.rows.clear()
        self.table.clear()
        self.result = {}
        self.summary.setText(NOT_LOOKED)
        self._buttons()
        self.completeChanged.emit(False)

    def running(self) -> bool:
        return self._thread is not None

    def start(self, only: list[str] | None = None,
              take_newer: list[str] | None = None,
              supplied: dict[str, str] | None = None) -> None:
        """
        Download the selection (or only the mods `only` names) in a worker
        thread; `take_newer` names mods whose offered GitHub release replaces
        the copy there; `supplied` ({mod: path}) installs the files the player
        saved instead of downloading them.
        """
        if self.running():
            return
        self._cancel = threading.Event()
        self._last.clear()
        only = list(only or [])
        self._only = only
        if not only:
            self.rows.clear()
            self.table.clear()
        self.result = {}
        self.summary.setText("Downloading...")
        download, folder, cancel = self.download, self.project_dir, self._cancel
        forward = self._forward

        asked: dict = {"take_newer": list(take_newer)} if take_newer else {}
        if supplied:
            asked["supplied"] = dict(supplied)
        # what each row was, to come back to if its take does not happen
        self._taking = {folder: (item.data(0, Qt.ItemDataRole.UserRole), item.text(DETAIL),
                                 item.data(NEWER, Qt.ItemDataRole.UserRole))
                        for folder, item in self.rows.items() if folder in (take_newer or ())}

        def run():
            try:
                return download(folder, forward, cancel, only, **asked), ""
            except Exception as exc:        # shown on the page, never a crash
                _LOG.exception("shown to the player")
                return None, str(exc)
        self._thread = _in_thread(run, self._done, self._failed, self._finished)
        self._buttons()
        self.completeChanged.emit(False)    # running now: the window locks Back

    def _start_all(self) -> None:
        self.start()                    # clicked() passes a bool: not an `only`

    def retry(self) -> None:
        failed = [folder for folder, item in self.rows.items()
                  if item.data(0, Qt.ItemDataRole.UserRole) not in DONE]
        if failed:
            self.start(failed)

    def ticked(self) -> list[str]:
        """The mods whose newer GitHub release the player ticked."""
        return [folder for folder, item in self.rows.items()
                if item.data(NEWER, Qt.ItemDataRole.CheckStateRole) is not None
                and item.checkState(NEWER) == Qt.CheckState.Checked]

    def offered(self) -> list[str]:
        """The mods a newer GitHub release is offered for."""
        return [folder for folder, item in self.rows.items()
                if item.data(NEWER, Qt.ItemDataRole.CheckStateRole) is not None]

    def tick_all(self) -> None:
        for folder in self.offered():
            self.rows[folder].setCheckState(NEWER, Qt.CheckState.Checked)

    def take_newer(self) -> None:
        """Install the ticked mods' newer releases, over their copies (kept
        aside) - once the player has said yes to the list (ADR-0079)."""
        ticked = self.ticked()
        if not ticked:
            return
        lines = []
        for folder in ticked:
            newer = self.rows[folder].data(NEWER, Qt.ItemDataRole.UserRole) or {}
            kind = "tag, " if newer.get("kind") == "tag" else ""
            lines.append(f"- {folder}: {newer.get('installed') or '?'} -> "
                         f"{newer.get('version') or '?'} ({kind}{newer.get('repo') or 'GitHub'})")
        more = (f"\n... and {len(lines) - SHOWN} more (Show Details...)"
                if len(lines) > SHOWN else "")
        what = ("newer GitHub release or tag (a tag without a release: its source "
                "archive)" if any((self.rows[f].data(NEWER, Qt.ItemDataRole.UserRole) or {})
                                  .get("path") == "archive" for f in ticked)
                else "newer GitHub release")
        text = (f"Replace {len(ticked)} mod(s) in the project's mod folder with their "
                f"{what}?\n\n" + "\n".join(lines[:SHOWN]) + more
                + "\n\nEach copy there "
                "is kept aside. A game that already has a mod's folder keeps running its "
                "own copy: mod_installer does not copy a mod over its folder in the game. "
                "To use the new version there, restore the game's clean backup (Restore a "
                "backup...) and install again, or uninstall the mod with WeiDU and then "
                "remove its folder from the game. Each needs "
                "one request to GitHub's API: without a token GitHub allows 60 an hour, "
                "and a mod it refuses keeps its copy.")
        if self.confirm(self, "Install the newer releases?", text, "\n".join(lines)):
            self.start(ticked, take_newer=ticked)

    def _selected(self) -> str | None:
        """The selected row's mod, when it is not there yet (item 68)."""
        item = self.table.currentItem()
        if item is None or item.data(0, Qt.ItemDataRole.UserRole) in DONE:
            return None
        return next((folder for folder, row in self.rows.items() if row is item), None)

    def open_page(self) -> None:
        """Open the selected mod's page in the browser (item 68)."""
        mod = self._selected()
        url = self.rows[mod].data(0, PAGE) if mod else None
        if url and str(url).startswith(("https://", "http://")):
            self.open_url(str(url), self)

    def supply(self) -> None:
        """Install the selected mod from the file the player saved (item 68)."""
        mod = self._selected()
        if mod is None or self.running():
            return
        path = self.choose_file(self, mod)
        if path:
            self.start([mod], supplied={mod: path})

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt)
        if (watched is self.table and isinstance(event, QKeyEvent)
                and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space):
            item = self.table.currentItem()
            if item is not None and item.data(NEWER, Qt.ItemDataRole.CheckStateRole) is not None:
                ticked = item.checkState(NEWER) == Qt.CheckState.Checked
                item.setCheckState(NEWER, Qt.CheckState.Unchecked if ticked
                                   else Qt.CheckState.Checked)
                return True
        return bool(super().eventFilter(watched, event))

    def stop(self) -> None:
        """Cancel the run: the downloads and the unpackings stop."""
        self._cancel.set()
        if self.running():
            self.summary.setText("Stopping...")

    def _forward(self, event: dict) -> None:
        """Called from the run's threads: pass the event on, progress at most 10/s a mod."""
        if event.get("event") == "download_progress":
            now = time.monotonic()
            folder = event.get("folder", "")
            with self._lock:
                last = self._last.get(folder, 0.0)
                if now - last < PROGRESS_EVERY_S and event.get("bytes") != event.get("total"):
                    return
                self._last[folder] = now
        self._bridge.event.emit(dict(event))

    # ------------------------------------------------------------ results
    def _row(self, folder: str) -> QTreeWidgetItem:
        item = self.rows.get(folder)
        if item is None:
            item = QTreeWidgetItem([folder, "Waiting", "", "", ""])
            self.rows[folder] = item
            self.table.addTopLevelItem(item)
        return item

    def _on_event(self, event: dict) -> None:
        kind, folder = event.get("event"), event.get("folder")
        if kind == "run_started":
            self.summary.setText(f"Downloading {event.get('mods', 0)} mod(s)...")
        if not folder:
            return
        item = self._row(folder)
        if kind == "mod_started":
            item.setText(1, "Downloading")
            item.setData(0, Qt.ItemDataRole.UserRole, None)
        elif kind == "download_progress":
            total = event.get("total")
            done = _size(int(event.get("bytes") or 0))
            item.setText(2, f"{done} of {_size(int(total))}" if total else done)
        elif kind == "mod_extracting":
            item.setText(1, "Extracting")
        elif kind == "mod_finished":
            self._finish_row(item, event.get("status", ""), event.get("detail", ""))

    def _finish_row(self, item: QTreeWidgetItem, status: str, detail: str) -> None:
        item.setData(0, Qt.ItemDataRole.UserRole, status)
        item.setText(1, STATES.get(status, status))
        item.setText(DETAIL, detail)
        item.setToolTip(DETAIL, qtext.plain_tip(detail))

    def _offer(self, item: QTreeWidgetItem, newer: dict | None, note: str | None = None) -> None:
        """A box to tick for a newer GitHub release or tag, or none - and then
        what can be told of the copy's file on its site, as text with no box
        (ADR-0083): one line per mod, in the same column."""
        self.table.blockSignals(True)
        item.setData(NEWER, Qt.ItemDataRole.UserRole, newer)
        if newer:
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(NEWER, Qt.CheckState.Unchecked)
            copy = {"release": "is release", "tag": "is tag"}.get(
                newer.get("installed_from") or "", "declares")
            if newer.get("kind") == "tag":       # a tag is not a release: said so
                how = ("it has a release" if newer.get("path") == "release"
                       else "it has no release: its source archive is installed")
                item.setText(NEWER, f"{newer.get('version')} (tag, {newer.get('repo')})")
                item.setToolTip(NEWER, qtext.plain_tip(
                    f"{newer.get('repo')} has the tag {newer.get('version')}; {how}. This "
                    f"copy {copy} {newer.get('installed')}. Tick it and install to replace "
                    f"the copy, which is kept aside."))
            else:
                item.setText(NEWER, f"{newer.get('version')} ({newer.get('repo')})")
                item.setToolTip(NEWER, qtext.plain_tip(
                    f"GitHub has {newer.get('version')} ({newer.get('date') or 'no date'}); "
                    f"this copy {copy} {newer.get('installed')}. Tick it and install to "
                    f"replace the copy, which is kept aside."))
        else:
            item.setData(NEWER, Qt.ItemDataRole.CheckStateRole, None)
            item.setText(NEWER, note or "")
            item.setToolTip(NEWER, qtext.plain_tip(note or ""))
        self.table.blockSignals(False)

    def _done(self, outcome: tuple) -> None:
        result, problem = outcome
        if result is None:
            _LOG.error("the download could not start: %s", problem)
            self.summary.setText(f"The download could not start: {problem}")
            return
        reported = {record["folder"] for record in result["records"]}
        for folder in self._only:
            if folder not in reported and folder in self.rows:
                # retried but not in the selection's plan any more: not the player's
                self.table.takeTopLevelItem(self.table.indexOfTopLevelItem(self.rows[folder]))
                del self.rows[folder]
        taking, self._taking = self._taking, {}
        for record in result["records"]:            # the report is the authority
            item = self._row(record["folder"])
            before = taking.get(record["folder"])
            if before and record["status"] != "ok":
                # the take did not happen (GitHub out of reach, cancelled, the
                # archive refused): the copy there is untouched, and so is the row
                status, detail, offer = before
                self._finish_row(item, status, f"{detail} - the newer release was not "
                                               f"installed: {record['detail']}")
                self._offer(item, offer)
                continue
            self._finish_row(item, record["status"], record["detail"])
            item.setData(0, PAGE, record.get("url"))
            self._offer(item, record.get("newer"), record.get("update_note"))
            if record.get("bytes"):
                item.setText(2, _size(int(record["bytes"])))
        self.result = result
        self._sum_up(result)

    def _sum_up(self, result: dict) -> None:
        """What `result` came to, and what Next waits for now."""
        counts = {status: n for status, n in result["counts"].items() if n}
        parts = [f"{n} {STATES.get(status, status).lower()}"
                 for status, n in sorted(counts.items())]
        missing = [folder for folder, item in self.rows.items()
                   if item.data(0, Qt.ItemDataRole.UserRole) not in DONE]
        lacking = "" if not (missing and self._only) else (     # counted is what was asked for now
            f"Still missing: {', '.join(missing[:5])}"
            + (f" and {len(missing) - 5} more" if len(missing) > 5 else ""))
        text = ", ".join(parts) or lacking or (
            "Every mod chosen is here" if self.is_complete() else "nothing to download")
        if result.get("cancelled"):
            text = ("Cancelled: " if parts or text.islower() else "Cancelled. ") + text
        offers = [record["newer"] for record in result["records"] if record.get("newer")]
        # a tag without a release is taken by its archive; one with a release
        # is a release like any other (review of #198)
        tags = sum(1 for newer in offers
                   if newer.get("kind") == "tag" and newer.get("path") == "archive")
        if len(offers) > tags:
            text += (f". GitHub has a newer release of {len(offers) - tags} mod(s): tick it "
                     f"under \"Newer release\" to install it")
        if tags:
            text += (f". A newer tag, without a release, of {tags} mod(s): tick it under "
                     f"\"Newer release\" to install its source archive")
        changed = [(record["folder"], record["components_changed"])
                   for record in result["records"] if record.get("components_changed")]
        if changed:                 # it may install another thing (review of #192)
            text += (". The new release changed the components of "
                     + "; ".join(f"{folder} ({what})" for folder, what in changed[:5])
                     + (f" and {len(changed) - 5} more" if len(changed) > 5 else "")
                     + ": check what your selection installs before installing")
        said = (result.get("releases") or {}).get("line")
        if said:                    # no offer is not "up to date" (review of #192)
            text += f". Newer releases: {said}"
        if lacking and parts:
            text += f". {lacking}"
        if missing and not result.get("cancelled"):
            text += (". A mod this tool cannot download can be supplied by hand: select "
                     "it, open its page, save the file there and choose it. Next waits until "
                     "every mod is here, or is not chosen any more")
        self.summary.setText(text + ".")

    def _failed(self, message: str) -> None:
        self.summary.setText(f"The download could not start: {message}")

    def _finished(self) -> None:
        self._thread = None
        self._buttons()
        self.completeChanged.emit(self.is_complete())
        self.finished.emit()

    def _buttons(self) -> None:
        busy = self.running()
        self.start_button.setEnabled(not busy)
        self.forget_button.setEnabled(not busy and self._may_forget)
        self.cancel_button.setEnabled(busy)
        self.retry_button.setEnabled(not busy and any(
            item.data(0, Qt.ItemDataRole.UserRole) not in DONE for item in self.rows.values()))
        self.newer_button.setEnabled(not busy and bool(self.ticked()))
        self.tick_all_button.setEnabled(not busy and bool(self.offered()))
        mod = self._selected()
        self.supply_button.setEnabled(not busy and mod is not None)
        page = self.rows[mod].data(0, PAGE) if mod else None
        self.page_button.setEnabled(bool(page) and str(page).startswith(
            ("https://", "http://")))

    def is_complete(self) -> bool:
        """Every mod of the selection is there: downloaded now or before."""
        return (not self.running() and bool(self.rows) and all(
            item.data(0, Qt.ItemDataRole.UserRole) in DONE for item in self.rows.values()))
