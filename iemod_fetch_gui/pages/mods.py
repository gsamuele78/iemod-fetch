"""
Phase 2 - mod selection (GUI-AUDIT item 16, ADR-0031/0035).

BWS-NG's screen as an idea: kinds down the left, a search box and a
filter above a mod -> component tree, details on the right. A mod's kind is
what lcc-docs and BWS-NG say, mapped onto one vocabulary (iemod_fetch/kinds.py,
item 26): the details say which source says what, and where two disagree the
row is marked and "Kinds disagree" lists it - never settled for the player.
A mod's box is tri-state; components that share a SUBCOMPONENT exclude each other (choosing
one clears the others), and choosing a component also chooses the same-mod
components it needs. The catalogue loads in a worker thread, so the window
never waits on the network or the disk. Leaving the phase writes the
project's selection.json, which the CLI reads with --selection.

A mod whose components are not known yet - not staged, and no list
describes it - cannot be chosen here: a selection names components, and
guessing them is what this tool does not do. It has no box; under its details
it can be downloaded to see them (look.py, ADR-0097), and its row alone is then
made again.

The conflicts tab checks the selection against the rules a run uses, shortly
after each change and in a worker thread too (api.selection_conflicts, ADR-0033);
its buttons change the tree or write decisions.json. "Conflicts only" shows the
mods in a conflict still to decide.

Unticking a component that chosen ones need - its own mod's components that
require it, and the dependency rules the last check found satisfied - asks
first (GUI-AUDIT M5b item 34): untick those too (and what needs them), keep
it, or untick it alone. A mod unticked whole asks once for all its
components. "Resolve for this component" does what BWS-NG's auto-resolve
does, narrower: it chooses the selected component's missing prerequisites -
one alternative of an "any one of", never every one - then keeps it against
the error incompatibilities that name it, deselecting their other side; a
warning stays the player's. What it would do is shown first.

A mod ticked whole by its box is unticked by the next click on it (_Ticks). It
takes one option of each SUBCOMPONENT group - the one
already chosen, else the group's first - rather than Qt's last (M5b item 35);
unticking the only option of a FORCED_SUBCOMPONENT group while the mod keeps
other components puts it back, as WeiDU would ask for one. A check is not run
again when nothing it reads has changed (api.selection_digest).
"""
import html
import logging
import os
import time
from typing import Any
from collections import Counter
from collections.abc import Callable, Collection

from PySide6.QtCore import (QEvent, QModelIndex, QObject, Qt, QThread, QTimer, Signal,
                            Slot)
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QProgressBar,
                               QPushButton, QSplitter, QStyledItemDelegate, QTabWidget,
                               QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from iemod_fetch import api

from iemod_fetch_gui import room
from iemod_fetch_gui import text as qtext
from iemod_fetch_gui.readypresets import ReadyPresets

from .look import NO_FOLDER, NONE_FOR_GAME, LookPanel, can_look, is_unknown
from .conflicts import ConflictsPanel, back_number, open_findings, refused_everywhere

Loader = Callable[[str, dict], list[dict]]
Key = tuple[str, int]                     # (tp2, component number)
Checker = Callable[[str, list[Key], dict, str], dict]
ROLE = Qt.ItemDataRole.UserRole
ALL = "All kinds"
FILTERS = ["All mods", "Chosen only", "Conflicts only", "Updates available",
           "Maybe updated", "Kinds disagree", "Components not known"]
UNKNOWN_FILTER = FILTERS[-1]
# offered only while K4thos's EET list is here (ADR-0084)
EET_FILTER = "In the EET list"
# A date is not a version (ADR-0044): never "update available" from lcc-docs
MAYBE = "maybe updated"
KIND_COLUMN = 3
# the least of a name and of the details shown, in average letters
NAME_LETTERS, DETAILS_LETTERS = 24, 26
# as wide as a kind gets: a longer one may be cut, and does not hold the window wide
LEAST_ROWS = 6              # of the list, in the smallest window: the page scrolls instead
WIDEST_KIND = "portraits and sound (1000)"
LANGUAGES_COLUMN = 4
KEPT_NAMED = 5               # chosen mods named in the languages note; the rest counted
# what a language verdict says in the row (api.language_verdict)
_UNKNOWN_LANGUAGES = "languages unknown"
_NO_TEXT = "no text"
DISAGREE = "\u26a0 "        # the mark on a row whose sources disagree on its kind
CHECK_DELAY_MS = 700      # a burst of clicks is checked once, after it ends
BWS_NOTE = ("Components from BWS-NG's records: the mod is not downloaded yet. Its list "
            "can be older than the mod, and its tp2 file's name is presumed until then. A "
            "number it gives no name cannot be checked against the downloaded mod.")
KRION_NOTE = ("Components from krion64's records: the mod is not downloaded yet. "
              "Its own tp2 decides once it is, and the choice is checked again then.")

_LOG = logging.getLogger("iemod_fetch.page")

FIXPACK_BOX = "EE Fixpack on BG2:EE too, before EET"


LIST_THEM = "List them all..."


def show_absent(parent: QWidget, names: list[str]) -> None:
    """Every component chosen that today's list of mods does not have."""
    qtext.information_with_details(
        parent, "Not in today's list", f"{len(names)} chosen component(s) are not in today's "
        "list of mods. They stay in the saved selection, and will not be installed. Show "
        "Details... has them all.", "\n".join(names))


def _unmarked(key: Key) -> Key:
    """The key of the same component, not marked as BG2:EE's own copy."""
    return api.split_bg2ee(key[0])[0], key[1]


ADD_END = "Add EET_end"
END_MISSING = ("EET is chosen and EET_end is not: EET needs it, after every other mod, or the "
               "merged game is not finished. Leave it out only if you will install more mods "
               "later, and EET_end after them.")


def _left_out(tp2: str, number: int, name: str = "") -> str:
    """A (tp2, number) as a message names it: the BG2:EE copy says so."""
    path, copy = api.split_bg2ee(tp2)
    return f"{path} #{number}" + (f" ({name})" if name else "") + (" on BG2:EE" if copy else "")


def _disputed(other: str) -> str:
    return ("The lists disagree on its name: read it again after the download. "
            f"krion64 calls it: {_cut(other)}")


def _cut(name: str) -> str:
    """One of krion64's names, some of them a whole story (2,323 characters)."""
    return name if len(name) <= 200 else name[:200].rstrip() + "..."


def _disputed_lines(mod: dict) -> list[str]:
    """One warning for the mod, then each component with krion64's name."""
    numbers = mod.get("names_disputed") or []
    if not numbers:
        return []
    named = "1 component name: read it" if len(numbers) == 1 else \
        f"{len(numbers)} component names: read them"
    lines = [(f"<b>Warning:</b> the lists disagree on {named} again after the download. "
              "BWS-NG's name is shown:")]
    for tp2 in mod.get("tp2s") or []:
        lines += [f"#{c['number']} {_text(c['name'])} - krion64: {_text(_cut(c['other_name']))}"
                  for c in tp2["components"] if c.get("other_name")]
    return lines


def _text(value) -> str:
    """A third party's text (release notes, krion64's notes) for the details:
    escaped whole, newlines kept, never a link or markup (item 51)."""
    return html.escape(str(value)).replace("\n", "<br>")


def _krion_lines(mod: dict) -> list[str]:
    """What krion64 says of the mod and its repository, with the source and
    the day of its data: what it saw then, not a fact now (item 51)."""
    when = mod.get("krion_date")
    said = f"krion64, data of {when}" if when else "krion64, date of its data not known"
    lines = [f"<b>{_text(label)} ({_text(said)}):</b> {_text(text)}"
             for label, text in mod.get("krion_notes") or []]
    release = mod.get("release") or {}
    if release:
        # what the scan saw is as old as its look at that repository, which
        # can be months before the data's day (review of #123)
        if release.get("checked"):
            said = f"krion64's scan of {release['checked']}"
        elif when:
            said = f"krion64, data of {when}, day of its scan not known"
        repo = _text(release.get("repo", ""))
        if release.get("offered") is False and not release.get("archived"):
            # shown only (reviews of #192): a copy from that very repository is
            # compared with it, and a mod not downloaded yet is fetched from
            # it - only a copy from elsewhere is offered nothing
            came = mod.get("copy_from")
            elsewhere = (came is not None
                         and came.lower() != str(release.get("repo", "")).lower())
            lines.append(f"<b>Latest release of {repo}</b> ({_text(said)}): "
                         f"{_text(release.get('tag') or '?')}"
                         + (" - offered only for a copy that came from this repository"
                            if elsewhere else ""))
        if release.get("archived"):
            lines.append(f"<b>Archived</b> on GitHub, according to {_text(said)} ({repo})")
        if release.get("pushed"):
            lines.append(f"<b>Last push to {repo}</b> ({_text(said)}): "
                         f"{_text(release['pushed'])}")
        if release.get("notes"):
            title = release.get("name") or release.get("tag") or ""
            lines.append(f"<b>Release notes of {_text(title)}</b> "
                         f"({_text(release.get('date') or 'no date')}, from GitHub through "
                         f"{_text(said)}):<br>{_text(release['notes'])}")
    return lines


def _target(project: dict) -> str:
    """The CLI's --target, resolved as the CLI resolves it when run in the project."""
    folder = os.path.dirname(project["path"])
    return os.path.join(folder, project.get("target") or "Mods")


_NAMES: dict[str, str] = {str(entry["code"]): str(entry["name"])
                          for entry in api.languages()}


def _language_name(code: str) -> str:
    return _NAMES.get(code, code)


def _eet_lines(mod: dict) -> list[str]:
    """What the official EET list says of a mod (ADR-0084): advice, never a ban."""
    said = mod.get("eet_list")
    if said is None:
        return []
    if not said.get("listed"):
        return [("<b>Not found in the official EET list</b> (it may be there under "
                 "another name): that does not mean incompatible - it names fewer than a "
                 "third of the mods made for EET.")]
    e = html.escape
    minimum = said.get("minimum")
    where = (", installed on BG:EE before EET" if said.get("section") == "bgee" else "")
    lines = ["<b>In the official EET list</b>"
             + (f", from v{e(str(minimum))} up" if minimum else "") + where
             + ". The list is older than EET v15 and the 2.7 patch."]
    if said.get("said"):
        lines.append(f"The list says: \u201c{e(str(said['said']))}\u201d")
    if said.get("copy") == "older":
        lines.append(f"<b>Warning:</b> your copy is older than v{e(str(minimum))}, the "
                     "oldest the EET list gives for it.")
    elif said.get("copy") == "unknown":
        lines.append(f"<b>Note:</b> your copy's version cannot be compared with v"
                     f"{e(str(minimum))}, the oldest the EET list gives for it.")
    return lines


def _languages_text(mod: dict) -> str:
    """The row's Languages column: the names, or why there are none."""
    codes = mod.get("languages") or []
    if mod.get("any_language"):
        return "every language"
    if codes:
        return ", ".join(_language_name(code) for code in codes)
    return _NO_TEXT if mod.get("text_free") else _UNKNOWN_LANGUAGES


def _stale(item: QTreeWidgetItem) -> bool:
    """
    Whether `item`'s row still shows its state from before this change: Qt
    ticks a row's components before it changes the row itself, while a
    component ticked alone has its row brought up to date first (measured on
    Qt 6; item 35). A Python subclass of the row caught this before; it gave
    the collector a cycle to walk from worker threads (review of #82).
    """
    row = item.parent()
    if row is None or row.childCount() == 0:
        return False
    states = {row.child(n).checkState(0) for n in range(row.childCount())}
    shown = (Qt.CheckState.Checked if states == {Qt.CheckState.Checked}
             else Qt.CheckState.Unchecked if states == {Qt.CheckState.Unchecked}
             else Qt.CheckState.PartiallyChecked)
    return bool(row.checkState(0) != shown)


def _under(item: QTreeWidgetItem, row: QTreeWidgetItem) -> bool:
    """Whether `item` is `row` or below it."""
    current: QTreeWidgetItem | None = item
    while current is not None:
        if current is row:
            return True
        current = current.parent()
    return False


class _Ticks(QStyledItemDelegate):
    """
    Says when the player ticks a row that has rows under it, by mouse or key.
    Qt's own signals do not: a row it has already ticked once gives none the
    second time, so a mod's components came ticked one by one, every option of
    each group with them, and the mod could not be unticked again.
    """
    started = Signal(QModelIndex)
    ended = Signal(QModelIndex, bool)       # whether its box was ticked or unticked

    def editorEvent(self, event, model, option, index):  # noqa: N802 (Qt's name)
        if (event.type() not in (QEvent.Type.MouseButtonRelease, QEvent.Type.KeyPress)
                or index.column() != 0 or not model.hasChildren(index)):
            return super().editorEvent(event, model, option, index)
        self.started.emit(index)
        done = False
        try:
            done = super().editorEvent(event, model, option, index)
        finally:
            self.ended.emit(index, done)
        return done


def selection_digest(game: str, chosen: list[Key], labels: dict, project_dir: str) -> str:
    """What a check or a plan of the project's selection reads (item 35),
    with the mods staged in its target folder."""
    return api.selection_digest(game, chosen, labels, project_dir,
                                target=_target(api.load_project(project_dir)))


def kinds_of(mod: dict) -> list[str]:
    """A mod's kinds; a list from before item 26 has only its catalogue categories."""
    return mod.get("kinds") or mod.get("categories") or ["(none)"]


def _said(mod: dict) -> str:
    """Which source says what: "lcc-docs: quest; BWS-NG: gameplay"."""
    return "; ".join(f"{origin}: {', '.join(found)}"
                     for origin, found in (mod.get("kinds_by_source") or {}).items())


def preset_size(preset: dict) -> int:
    """The components a preset names, each once: a log or an EET code may repeat one."""
    return (len({(tp2.lower(), number) for tp2, number in preset["chosen"]})
            + len({name.lower() for name in preset["unmatched"]}))


def same_folder(a: str, b: str) -> bool:
    """Whether two paths are one folder: on Windows case differs, and links lead there too."""
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def find_conflicts(game: str, chosen: list[Key], labels: dict, project_dir: str) -> dict:
    """The real checker: the selection's conflicts and the project's decisions."""
    project = api.load_project(project_dir)
    # The authors' own install order is fetched for what is chosen (ADR-0037):
    # one small file per mod, once a week at most, kept in the data cache.
    # The order set by hand in phase 3 is part of what the run judges too.
    order = os.path.join(project_dir, api.INSTALL_ORDER_FILE)
    return api.selection_conflicts(game, chosen, labels, folder=project_dir,
                                   target=_target(project), fetch_metadata=True,
                                   sorting_order=order if os.path.isfile(order) else None)


def load_choices(game: str, project: dict) -> list[dict]:
    """The real loader: refresh the community data (offline keeps the last good
    copy), then every mod for `game` with its components."""
    api.update_data(api.Settings(quiet=True))
    return api.mod_choices(game, target=_target(project),
                           preferences=project.get("language_preference") or ())


def _top(item: QTreeWidgetItem) -> QTreeWidgetItem:
    """The mod's row this one is under, or itself."""
    while (above := item.parent()) is not None:
        item = above
    return item


def load_choice(game: str, key: str, project: dict) -> dict | None:
    """One mod's entry of load_choices, made again from its own files; nothing
    is asked of the network."""
    return api.mod_choice(game, key, target=_target(project),
                          preferences=project.get("language_preference") or ())


# Threads outlive the page that started them: closing the window while the
# catalogue loads must not destroy a running QThread (Qt aborts). Each is kept
# here until it has finished; the application waits for them on quit.
_RUNNING: set[QThread] = set()


def wait_for_loaders(timeout_ms: int = 60000) -> bool:
    """Let every job still running in a thread of its own end - a catalogue's
    load, a check, a plan, a download, an install - `timeout_ms` for all of
    them together (QApplication.aboutToQuit). False when one is still running:
    ending then would make Qt abort."""
    until = time.monotonic() + timeout_ms / 1000
    ended = [bool(thread.wait(max(0, int((until - time.monotonic()) * 1000))))
             for thread in list(_RUNNING)]
    return all(ended)


class _Worker(QObject):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, call: Callable[[], Any]) -> None:
        super().__init__()
        self.call = call

    def run(self) -> None:
        try:
            self.done.emit(self.call())
        except Exception as exc:          # shown on the page, never a crash
            _LOG.exception("a page's work failed: %s", exc)
            self.failed.emit(str(exc))


class _Relay(QObject):
    """
    Hands the worker's result and end to `done`/`failed`/`finished` in the
    thread that started it. A signal connected to a plain function runs it in
    the emitting thread (measured with PySide6: the worker's), so a page's widgets would
    be changed from the worker; a QObject's slot living here is queued, and
    its result arrives before the thread's finished signal. A child of the
    page whose callbacks these are: a page closed meanwhile takes its relay
    along, and Qt drops the result instead of handing it to deleted widgets.
    """

    def __init__(self, done: Callable, failed: Callable, finished: Callable,
                 owner: QObject | None) -> None:
        super().__init__(owner)
        self._done, self._failed, self._finished = done, failed, finished

    @Slot(object)
    def on_done(self, result: Any) -> None:
        self._done(result)

    @Slot(str)
    def on_failed(self, message: str) -> None:
        self._failed(message)

    @Slot()
    def on_finished(self) -> None:
        self._finished()


def _in_thread(call: Callable[[], Any], done: Callable, failed: Callable,
               finished: Callable, owner: QObject | None = None) -> QThread:
    """Run `call` in a worker thread kept in _RUNNING until it ends; `done`,
    `failed` and `finished` are called in the thread that called this, while
    `owner` (by default the object `done` is a method of) is alive."""
    thread = QThread()                          # no parent: see _RUNNING
    worker = _Worker(call)
    bound = getattr(done, "__self__", None)
    if owner is None and isinstance(bound, QObject):
        owner = bound
    relay = _Relay(done, failed, finished, owner)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.done.connect(relay.on_done)
    worker.failed.connect(relay.on_failed)
    # Direct: a QThread object lives in the thread that made it, so a queued quit
    # waits for that thread's events - and wait_for_loaders holds that thread,
    # waiting for this one. quit() may be called from any thread.
    for signal in (worker.done, worker.failed):
        signal.connect(thread.quit, Qt.ConnectionType.DirectConnection)
    thread.finished.connect(relay.on_finished)
    def ended(held: _Worker = worker, kept: _Relay | None = None if owner else relay) -> None:
        _RUNNING.discard(thread)                   # held to the end; an owned
        held.deleteLater()                         # relay goes with its owner
        if kept is not None:
            kept.deleteLater()

    thread.finished.connect(ended)
    _RUNNING.add(thread)
    thread.start()
    return thread


# The project's own files: a preset saved under one of these names would
# replace it (decisions.json holds the player's answers).
PROJECT_FILES = {name.lower() for name in (api.WIZARD_STATE_FILE, api.SELECTION_FILE, api.NOTES_FILE, api.DECISIONS_FILE,
                                           api.INSTALL_ORDER_FILE, api.PROJECT_FILE)}


class _Split(QSplitter):
    """A splitter that asks for its widths again when its own changes."""

    def __init__(self, share: Callable[[], None]) -> None:
        super().__init__()
        self._share = share

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._share()


def _of_each(mods: list[str]) -> str:
    """`mods`, one name for each component: "24 components of A and 1 component of B"."""
    said = [f"{n} component{'' if n == 1 else 's'} of {mod}" for mod, n in Counter(mods).items()]
    return " and ".join(filter(None, (", ".join(said[:-1]), said[-1])))


class ModsPage(QWidget):
    LANGUAGES_COLUMN = LANGUAGES_COLUMN
    completeChanged = Signal(bool)
    loaded = Signal()
    checked = Signal()
    forgotten = Signal(list)    # the folders of mods nothing chosen is of any more
    namesSettled = Signal()     # the names were checked: what is chosen may differ

    def __init__(self, project_dir: str, load: Loader = load_choices,
                 check: Checker = find_conflicts, look: Callable[..., dict] = api.download_mod,
                 read: Callable[[str, str, dict], dict | None] = load_choice) -> None:
        super().__init__()
        self.project_dir = project_dir
        self.load = load
        self.check = check
        self.conflicts: dict = {}
        self._checking: QThread | None = None
        self._recheck = False
        self._generation = 0      # a check's result is shown only for the list it checked
        self._loading = False     # a list is on its way: the one shown is not checked
        self.game = ""              # the game the shown list is for
        self.wanted = ""            # the game asked for last
        self.mods: list[dict] = []
        # the project's language preference, as codes; the mods it offers none
        # of are hidden unless chosen (the player's request, ADR-0024 amendment)
        self.preference: list[str] = []
        self._kept_once: set[str] = set()   # chosen once in this list: never hidden
        # the ticks of the list being replaced, for the same game (None: read
        # selection.json)
        self._carry: set[Key] | None = None
        self._carry_labels: dict[Key, str] = {}   # the names they were chosen by
        self._stale = False             # a download changed what the list is made of
        # the names a preset gave components the list only guesses: what the
        # downloaded mod is checked against
        self._given: dict[Key, str] = {}
        # while the downloaded mods are read: the names chosen by, which the
        # list shown no longer has, and the check they belong to
        self._pending: dict[Key, str] = {}
        self._naming = False
        self._name_round = 0
        self._asking = False        # their answer is being gone through, questions open
        self._later: tuple[set[Key], dict[Key, str]] | None = None      # to check after it
        self.failed = False         # the last list could not be loaded
        self.items: dict[Key, QTreeWidgetItem] = {}
        self.exclusive: dict[tuple[str, str], list[QTreeWidgetItem]] = {}
        # the names of what is chosen and not known yet, and the capitals of
        # selection.json's tp2s
        self._names: dict[Key, str] = {}
        self._saved_paths: dict[str, str] = {}
        # chosen before, and in this list no more: shown nowhere, and kept in
        # selection.json until the player says to forget them - a catalogue read
        # badly once must not lose a choice (review of cf3a1e0)
        self._absent: set[Key] = set()
        self.tp2_keys: dict[str, str] = {}      # tp2 -> the key rules name it by
        self._fixpack: set[str] = set()         # the tp2s that may go on BG2:EE too
        # the copy's own components where a preset gave others than BG:EE's
        self._copy: set[Key] | None = None
        self._dropped: set[Key] | None = None   # it, while an untick is asked about
        self.brought: tuple[Key, Key] | None = None     # EET's core, and the end it chose
        self._thread: QThread | None = None
        self._updating = False

        self.categories = QListWidget()
        self.categories.currentTextChanged.connect(lambda _text: self.apply_filter())
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search mods and components")
        self.search.textChanged.connect(lambda _text: self.apply_filter())
        self.filter = room.Choice()
        self.filter.addItems(FILTERS)
        self.filter.currentIndexChanged.connect(lambda _index: self.apply_filter())

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Mod / component", "Version", "Components from", "Kind",
                                   "Languages"])
        self.tree.itemChanged.connect(self._changed)
        ticks = _Ticks(self.tree)
        ticks.started.connect(self._row_started)
        ticks.ended.connect(self._row_ended)
        self.tree.setItemDelegate(ticks)
        # what was ticked, and the Fixpack's copy, before the row being ticked
        self._row_before: tuple[set[Key], set[Key] | None] | None = None
        self._counting = True
        self.tree.currentItemChanged.connect(lambda item, _old: self._show(item))
        self.tree.currentItemChanged.connect(lambda _item, _old: self._can_resolve())
        self.details = QTextBrowser()
        self.details.setOpenLinks(False)          # catalogue text is third-party
        # imported here: that page takes this one's threads
        from .download import _choose_file, _open_url
        self.look = LookPanel(project_dir, look, read, _in_thread, _choose_file, _open_url)
        self.look.read.connect(self._remake)
        self.look.started.connect(self._looking)
        self.look.ended.connect(self._looking)
        about = QWidget()
        about_layout = QVBoxLayout(about)
        about_layout.setContentsMargins(0, 0, 0, 0)
        about_layout.addWidget(self.details, 1)
        about_layout.addWidget(self.look)
        self.panel = ConflictsPanel()
        self.panel.can_choose = self._can_choose
        self.panel.name_of = self._component_name
        self.panel.mod_name = self._mod_name
        self.panel.deselect.connect(self.deselect)
        self.panel.put_back.connect(self.put_back)
        self.panel.choose.connect(self._choose_in)
        self.panel.whole = self._whole
        self.panel.find.connect(self._find)
        self.panel.decide.connect(self._decide)
        self.panel.undo.connect(self._undo)
        self.panel.forget.connect(self._forget)
        self.panel.check.connect(self.check_conflicts)
        self.tabs = QTabWidget()
        self.tabs.addTab(about, "Details")
        self.tabs.addTab(self.panel, "Conflicts")
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(CHECK_DELAY_MS)
        self.timer.timeout.connect(self.check_conflicts)
        self.status = QLabel("Loading the mod list...")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.languages_note = QLabel("")
        self.languages_note.setTextFormat(Qt.TextFormat.PlainText)
        self.languages_note.setWordWrap(True)
        self.show_all_languages = QCheckBox("Show them")
        self.show_all_languages.setToolTip("Show the mods that offer none of the project's "
                                           "languages too")
        self.show_all_languages.setEnabled(False)
        self.show_all_languages.toggled.connect(lambda _on: self.apply_filter())
        # a choice made by code (a preset, Resolve, a conflict's option) shows
        # its mod and names it, once the burst of ticks is over (review of #183)
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(50)
        self._filter_timer.timeout.connect(lambda: self.apply_filter(hide=False))

        self.ready_preset = QPushButton("Choose a ready preset...")
        self.ready_preset.setToolTip("Lists of mods that come with this program, each with "
                                     "what it was tried with")
        self.ready_preset.setVisible(False)     # until there is one for this game
        self.ready_preset.clicked.connect(self._choose_ready)
        self._ready: dict | None = None         # the one this choice was begun from
        self._ready_wrong = ""                  # what of the games it is not for
        self.load_preset = QPushButton("Load preset...")
        self.load_preset.setToolTip("Choose what a saved selection, a WeiDU.log, a BIO "
                                    "share code or a Project Infinity list chooses")
        self.load_preset.clicked.connect(self._load_preset)
        self.save_preset = QPushButton("Save preset...")
        self.save_preset.setToolTip("Save this choice as a selection.json, to load "
                                    "again or give to the command line (--selection)")
        self.save_preset.clicked.connect(self._save_preset)
        self._presets(False)                # until a list is shown
        self.resolve = QPushButton("Resolve for this component")
        self.resolve.setToolTip("Choose what the selected component needs, then keep it "
                                "against the errors that name it - shown before it is done")
        self.resolve.setEnabled(False)
        self.resolve.clicked.connect(self._resolve)
        self._unticked: set[Key] = set()    # unticked by the player, not yet asked about
        self._answered = ""                 # the digest the conflicts shown answer
        # components ticked since the event loop last ran, and what was chosen
        # before them: a mod's row ticking its components (item 35)
        self._burst: list[Key] = []
        self._burst_before: set[Key] = set()
        self.checks = 0                     # checks run, not skipped (item 35)
        bar = QHBoxLayout()
        bar.addWidget(self.search, 1)
        bar.addWidget(self.filter)
        # on a row of their own: beside them the search had 38 pixels
        actions = QHBoxLayout()
        actions.addWidget(self.load_preset)
        actions.addWidget(self.save_preset)
        actions.addWidget(self.resolve)
        actions.addStretch(1)
        ready = QHBoxLayout()           # a fourth beside them took it from the details
        ready.addWidget(self.ready_preset)
        ready.addStretch(1)
        middle = QWidget()
        middle_layout = QVBoxLayout(middle)
        middle_layout.setContentsMargins(0, 0, 0, 0)
        middle_layout.addLayout(bar)
        middle_layout.addLayout(ready)
        middle_layout.addLayout(actions)
        language_bar = QHBoxLayout()
        language_bar.addWidget(self.languages_note, 1)
        language_bar.addWidget(self.show_all_languages)
        middle_layout.addLayout(language_bar)
        middle_layout.addWidget(self.tree, 1)
        self.both = QCheckBox(FIXPACK_BOX)
        self.both.setToolTip(qtext.plain_tip(
            "EET's readme allows the Fixpack on both games before the merge: on the clean "
            "BG2:EE, before EET, and on BG:EE with Siege of Dragonspear. The components "
            "ticked for it are then installed on both. Off unless you tick it."))
        self.both.setVisible(False)
        self.both.toggled.connect(self._both_toggled)
        middle_layout.addWidget(self.both)
        room.least_rows(self.tree, LEAST_ROWS)
        split = _Split(self._share_room)
        split.addWidget(self.categories)
        split.addWidget(middle)
        split.addWidget(self.tabs)
        self._split = split
        self._sharing = False
        for part in range(3):       # the list takes what a wider window adds
            split.setStretchFactor(part, int(part == 1))
        self._shown: tuple[int, list[int]] | None = None    # what _measure found
        # the part beside each handle the player moved -> its width: theirs from then on
        self._dragged: dict[int, int] = {}
        self._sized = False         # the same, for the list's columns
        split.splitterMoved.connect(self._handle_moved)
        self.tree.header().sectionResized.connect(self._column_sized)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h2>2. Mod selection</h2>"))
        # over the empty list, where the player looks: the line at the bottom
        # alone left the program looking stuck
        self.waiting = QLabel()
        self.waiting.setTextFormat(Qt.TextFormat.PlainText)
        self.waiting.setWordWrap(True)
        self.busy = QProgressBar()              # how long is not known
        self.busy.setRange(0, 0)
        self.busy.setAccessibleName("Loading the mod list")
        self._wait("")
        layout.addWidget(self.waiting)
        layout.addWidget(self.busy)
        layout.addWidget(split, 1)
        self.loader = QLabel()
        self.loader.setTextFormat(Qt.TextFormat.PlainText)
        self.loader.setWordWrap(True)
        self.loader.setVisible(False)
        layout.addWidget(self.loader)
        self.forget = QPushButton("Forget them")
        self.forget.setToolTip("Take what this list does not have out of the selection")
        self.forget.setVisible(False)
        self.forget.clicked.connect(self.forget_absent)
        self.list_absent = QPushButton(LIST_THEM)
        self.list_absent.setVisible(False)
        self.list_absent.clicked.connect(lambda: show_absent(self, self.absent()))
        self.add_eet_end = QPushButton(ADD_END)
        self.add_eet_end.setVisible(False)
        self.add_eet_end.clicked.connect(self.add_end)
        self.status.setWordWrap(True)
        said = QHBoxLayout()
        said.addWidget(self.status, 1)
        said.addWidget(self.add_eet_end)
        said.addWidget(self.list_absent)
        said.addWidget(self.forget)
        layout.addLayout(said)

    def _wait(self, what: str) -> None:
        """Say that a list is on its way, with a bar that moves; "" when it is not."""
        self.waiting.setText(what)
        self.waiting.setVisible(bool(what))
        self.busy.setVisible(bool(what))

    # --------------------------------------------------------------- room
    def _column_sized(self, column: int, _old: int, _new: int) -> None:
        # the last one is stretched by Qt whenever the list grows: not the player
        if not self._sharing and column != self.tree.columnCount() - 1:
            self._sized = True

    def _handle_moved(self, _at: int, handle: int) -> None:
        now = self._split.sizes()       # one handle may have pushed the other
        for part in {*self._dragged, 0 if handle == 1 else 2}:
            self._dragged[part] = now[part]
        self._share_room()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and self._shown is not None:
            self._measure()
            self._share_room()

    def _measure(self) -> None:
        """
        What the kinds and the list's columns need, once for each list and
        font: of every row, as Qt measures only those not hidden, and the
        widths must not depend on what is searched when the window is resized.
        """
        letter = self.fontMetrics().averageCharWidth()
        bar = self.tree.verticalScrollBar().sizeHint().width()
        hidden = [item for item in self._top_items().values() if item.isHidden()]
        for item in hidden:
            item.setHidden(False)
        # the name takes what the others leave; a long cell is elided
        others = [max(self.tree.header().sectionSizeHint(i),
                      min(self.tree.sizeHintForColumn(i), most * letter))
                  for i, most in ((1, 24), (2, 16), (3, 17), (4, 17))]
        for item in hidden:
            item.setHidden(True)
        beside = bar + 2 * self.categories.frameWidth()
        kinds = self.categories.sizeHintForColumn(0) + beside
        self.categories.setMinimumWidth(min(
            kinds, self.categories.fontMetrics().horizontalAdvance(WIDEST_KIND)
            + 2 * letter + beside))
        room.least_rows(self.tree, LEAST_ROWS)
        self._shown = (kinds, others)

    def _share_room(self) -> None:
        """
        The width, by what each part has to show: the kinds their names, up to
        a third, the list its columns, and the details what is left, up to a
        third. A width the player dragged is kept, and comes back when the
        window is wide enough again.
        """
        total = self._split.width()
        if self._sharing or total <= 0:
            return
        self._sharing = True
        try:
            if self._shown is None:
                self._measure()
            assert self._shown is not None
            kinds, others = self._shown
            letter = self.fontMetrics().averageCharWidth()
            edges = (self.tree.verticalScrollBar().sizeHint().width()
                     + 2 * self.tree.frameWidth())
            least = NAME_LETTERS * letter
            # what was dragged, and not what a narrow window squeezed it to
            kinds = self._dragged.get(0, min(kinds, total // 3))
            left = total - kinds - 2 * self._split.handleWidth()
            rest = left - edges - least
            details = self._dragged.get(2, max(
                self.tabs.minimumSizeHint().width(),
                min(DETAILS_LETTERS * letter, rest - others[0]),
                min(rest - sum(others), total // 3)))
            self._split.setSizes([kinds, max(0, left - details), details])
            if not self._sized:
                for i, width in enumerate(others, start=1):
                    self.tree.setColumnWidth(i, width)
                self.tree.setColumnWidth(0, max(
                    least, self._split.sizes()[1] - edges - sum(others)))
        finally:
            self._sharing = False

    # ------------------------------------------------------------ loading
    def start(self, game: str) -> None:
        """Load the catalogue for `game` in a worker thread."""
        self.wanted = game
        if self._thread is not None:          # loading: _finished loads again if needed
            return
        if self.look.running():               # its row is about to be made again: after it
            self._stale = True
            return
        project = api.load_project(self.project_dir)
        preference = list(project.get("language_preference") or [])
        # the same game's list, unless the languages changed since (review of
        # #183): they decide what is hidden, and the components' names
        if game == self.game and self.mods and preference == self.preference \
                and not self._stale:
            self.ready_preset.setVisible(bool(self._ready_presets()))
            self._look_at_games()       # their folders may be others now
            self._count()
            return
        self._stale = False
        # The same game's list again, for other languages: what is ticked now,
        # saved or not, is what the new list ticks (second review of #183);
        # it is kept if this load fails, for the next.
        if game == self.game and self.mods:
            self._carry, self._carry_labels = self._held(), self.labels()
        elif game != self.game:
            self._carry = self._ready = None
        # What was checked was the old list: no result for it may land on the new one.
        self.timer.stop()
        self._filter_timer.stop()
        self._generation += 1
        self._loading, self.failed = True, False
        self.completeChanged.emit(False)     # Next waits for this list
        self._presets(False)            # the tree shown is not the new game's yet
        self.look.hold(True)
        self._set_conflicts({})
        self.game = game
        self.status.setText(f"Loading the mods for {game}...")
        self._wait(f"Loading the mods for {game}. The program is working: it looks for news "
                   "in the community's lists, then reads the mods you already have. The "
                   "first time, when it downloads the lists, takes longest.")
        self.preference = preference
        load = self.load
        self._thread = _in_thread(lambda: load(game, project), self._fill, self._failed,
                                  self._finished)

    def _finished(self) -> None:
        self._thread = None
        if self.wanted and (self.wanted != self.game or self._stale):
            self.start(self.wanted)     # the game, or a download, changed meanwhile
            return
        if self.mods and self.wanted and list(
                api.load_project(self.project_dir).get("language_preference") or []) \
                != self.preference:
            self.start(self.wanted)     # the languages changed while it loaded
            return
        self.loaded.emit()              # the thread has ended: safe to close the page

    def _failed(self, message: str) -> None:
        self._loading, self.failed = False, True
        self.look.new_list()            # it stays held: there is no row
        self._wait("")
        self._filter_timer.stop()
        # The tree shown is the old game's: drop it, so choosing this game again
        # loads its list instead of finding one already there (review of #41).
        if self._carry is not None and self.mods:
            self._carry, self._carry_labels = self._held(), self.labels()
        self.mods = []
        self._name_round += 1
        self._naming, self._pending = False, {}
        self.tree.clear()
        # its items went with the tree: nothing is chosen, Next waits (third
        # review of #183: Back raised "already deleted", Next stayed on)
        self.items.clear()
        self.exclusive.clear()
        # and the BG2:EE copy: kept, it was all a Next then saved (ADR-0091)
        self._fixpack = set()
        self._set_copy([])
        self.both.setVisible(False)
        self.completeChanged.emit(False)
        for button in (self.forget, self.list_absent, self.add_eet_end):
            button.setVisible(False)            # what is chosen is not known here
        self.languages_note.setText("")
        self.languages_note.setToolTip("")
        self.show_all_languages.setEnabled(False)
        self.status.setText(f"The mod list could not be loaded: {message}")

    def _offer_eet_filter(self, there: bool) -> None:
        """The filter exists only while the list does (ADR-0084)."""
        at = self.filter.findText(EET_FILTER)
        if there and at < 0:
            self.filter.addItem(EET_FILTER)
        elif not there and at >= 0:
            self.filter.removeItem(at)

    def _fill(self, mods: list, check_names: bool = True) -> None:
        self._loading = False
        self.look.new_list()
        self.look.hold(False)
        self._wait("")
        self._presets(True)
        self._generation += 1           # nothing checked before this list applies to it
        self._updating = True
        # The old tree stayed clickable while this list loaded: its ticks now,
        # not when the load started, are what the new list ticks (third review
        # of #183).
        if self._carry is not None and self.mods:
            self._carry, self._carry_labels = self._held(), self.labels()
        self._later = None              # its names are carried, and every one is checked below
        boxed = self._carry is not None and self.both.isChecked()   # a reload keeps it
        self.mods = mods
        self._offer_eet_filter(any(m.get("eet_list") for m in mods))
        self._kept_once = set()
        self.tree.clear()
        self.items.clear()
        self.exclusive.clear()
        chosen = self._carry if self._carry is not None else self._saved_selection()
        named = self._carry_labels if self._carry is not None else None
        if named is None:
            named = self._names         # selection.json's, just read
        self._carry = None
        # what no source knows yet is kept, to be known once downloaded (ADR-0095)
        self.ready_preset.setVisible(bool(self._ready_presets()))
        self._look_at_games()
        chosen = {(self._saved_paths.get(tp2, tp2), number) for tp2, number in chosen}
        # A choice saved under another name of the same file - BWS-NG's presumed
        # one, before the download - is that of the file the mod came with
        # (ADR-0096), and so is the name it was chosen by: they move together
        moved = api.keep_awaited(mods, sorted(chosen), named)["moved"]
        chosen = {self._moved(key, moved) for key in chosen}
        named = {self._moved(key, moved): label for key, label in named.items()}
        self._names = {key: named[key] for key in map(_unmarked, chosen) if key in named}
        # compared case-insensitively: a saved key may be lower-cased
        saved = {(tp2.lower(), number) for tp2, number in chosen}
        self._fixpack = {t["tp2"] for mod in mods if mod.get("bg2ee_too")
                         for t in mod.get("tp2s") or ()}
        self._copy = None
        counts: dict[str, int] = {}
        for mod in mods:
            for kind in kinds_of(mod):
                counts[kind] = counts.get(kind, 0) + 1
            self.tree.addTopLevelItem(self._mod_item(mod, saved))
        self.categories.clear()
        self.categories.addItem(QListWidgetItem(f"{ALL} ({len(mods)})"))
        for category in sorted(counts):
            item = QListWidgetItem(f"{category} ({counts[category]})")
            item.setData(ROLE, category)
            self.categories.addItem(item)
        self.categories.setCurrentRow(0)
        self.both.setVisible(bool(self._fixpack))
        self._set_copy([(api.split_bg2ee(tp2)[0], number) for tp2, number in chosen
                        if api.split_bg2ee(tp2)[1]])      # one the list lost: not there
        if boxed and self._fixpack and not self.both.isChecked():
            self.both.blockSignals(True)
            self.both.setChecked(True)                  # ticked before any component
            self.both.blockSignals(False)
        self._measure()                 # before a filter hides rows
        self._share_room()
        self._updating = False
        # chosen under krion64's name, where BWS-NG's is shown: that name stays
        # the choice's, or a moved component is not found after the download
        self._given |= {key: label for key, label in self._names.items()
                        if key in self.items
                        and label == self.items[key].data(0, ROLE)[2].get("krion64_name")}
        held = {(tp2.lower(), number) for tp2, number in self.chosen()}
        self._absent = {(tp2, number) for tp2, number in chosen
                        if (tp2.lower(), number) not in held}
        self.apply_filter()
        self._count()
        self.check_conflicts()
        if check_names:
            self._what_changed(chosen, named)

    @staticmethod
    def _moved(key: Key, moved: dict[Key, Key]) -> Key:
        """`key` as the list has it, the BG2:EE copy still marked."""
        tp2, copy = api.split_bg2ee(key[0])
        found, number = moved.get((tp2, key[1]), (tp2, key[1]))
        return (api.on_bg2ee(found) if copy else found), number

    def _held(self) -> set[Key]:
        """What is ticked, and what was chosen and this list does not have."""
        return set(self.chosen()) | self._absent

    def absent(self) -> list[str]:
        """What was chosen and today's list does not have, named: in the saved
        selection, and in no plan."""
        return [_left_out(*key, self._names.get(_unmarked(key), "")) for key in sorted(self._absent)]

    def absent_mods(self) -> list[str]:
        """The folders of mods with nothing chosen that will be installed."""
        there = {api.folder_key(tp2) for tp2, _number in map(_unmarked, self.chosen())}
        return sorted({api.folder_key(tp2) for tp2, _number in map(_unmarked, self._absent)}
                      - there)

    def forget_absent(self) -> None:
        """At the player's word. Not after a list that could not be loaded: what
        is chosen waits, whole, for the next one."""
        if self.failed or not self._absent:
            return
        self._replace_absent(set())
        self._count()

    def _replace_absent(self, absent: set[Key]) -> None:
        """Also what a mod's row on the download page hangs on: `forgotten`."""
        before, self._absent = self.absent_mods(), absent
        gone = sorted({*before} - {*self.absent_mods()})
        self.forgotten.emit(gone)

    def _mod_item(self, mod: dict, saved: set[Key]) -> QTreeWidgetItem:
        latest = mod.get("latest") or {}
        version = mod.get("version") or ""
        newer = mod.get("newer")                  # a copy downloaded here (ADR-0079)
        if newer:
            version = f"{newer.get('installed') or version} -> {newer.get('version', '?')}"
        elif mod.get("update_available"):
            version = f"{mod.get('installed') or version} -> {latest.get('version', '?')}"
        if mod.get("maybe_updated"):              # both, as the filters list it
            version = f"{version} ({MAYBE})" if version else MAYBE
        tp2s = mod.get("tp2s") or []
        origin = ", ".join(sorted({t["origin"] for t in tp2s})) or "not known yet"
        kind = ", ".join(kinds_of(mod))
        if mod.get("kind_disagreement"):
            kind = DISAGREE + kind
        item = QTreeWidgetItem([mod.get("name") or mod["key"], version, origin, kind,
                                _languages_text(mod)])
        item.setData(0, ROLE, ("mod", mod["key"]))
        if newer:
            item.setToolTip(1, qtext.plain_tip(
                f"The copy downloaded into the project is {newer.get('installed')}; "
                f"GitHub has {newer.get('version')} ({newer.get('repo')}). To install it, "
                "tick it under \"Newer release\" on the Download page: nothing is "
                "replaced unasked."))
        elif mod.get("newer_note"):
            item.setToolTip(1, qtext.plain_tip(str(mod["newer_note"])))
        item.setToolTip(KIND_COLUMN, qtext.plain_tip(_said(mod) or kind))
        if not any(t["components"] and not t.get("refused") for t in tp2s):
            # no box: there is nothing to tick; its details can be read (ADR-0097)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
            item.setToolTip(0, qtext.plain_tip(
                "It cannot be chosen: its details say why." if not is_unknown(mod) else
                NO_FOLDER if not can_look(mod) else
                NONE_FOR_GAME if mod.get("none_for_game") else
                "Its components are not known until it is downloaded: select it to do so."))
            return item
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable
                      | Qt.ItemFlag.ItemIsAutoTristate)
        for tp2 in tp2s:
            self.tp2_keys[tp2["tp2"]] = tp2.get("key") or ""
            parent = item
            if len(tp2s) > 1:                       # EET: EET.tp2 and EET_end.tp2
                parent = QTreeWidgetItem([tp2["tp2"].rsplit("/", 1)[-1], "", tp2["origin"]])
                parent.setFlags(parent.flags() | Qt.ItemFlag.ItemIsUserCheckable
                                | Qt.ItemFlag.ItemIsAutoTristate)
                item.addChild(parent)
            for component in tp2["components"]:
                key = (tp2["tp2"], component["number"])
                if key in self.items:               # listed twice: one box, not two
                    continue
                name = component["name"]
                if component["subgroup"]:
                    name = f"{component['subgroup']} -> {name}"
                child = QTreeWidgetItem([f"#{component['number']}  {name}", "", ""])
                child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                child.setData(0, ROLE, ("component", key, component))
                if tp2["origin"] == "bws-ng":
                    child.setToolTip(0, qtext.plain_tip(
                        "From BWS-NG's list, which can be older than the mod. Its tp2 file's "
                        "name is presumed until the mod is downloaded; then the mod's own "
                        "files decide."))
                if tp2.get("refused"):
                    child.setDisabled(True)
                    child.setToolTip(0, qtext.plain_tip(tp2["refused"]))
                    parent.addChild(child)
                    continue
                child.setCheckState(0, Qt.CheckState.Checked
                                    if (key[0].lower(), key[1]) in saved
                                    else Qt.CheckState.Unchecked)
                parent.addChild(child)
                other = component.get("other_name")
                if other:
                    child.setToolTip(0, qtext.plain_tip(_disputed(other)))
                if component.get("may_need"):
                    # krion64 says it: by its own names
                    names = {c["number"]: _cut(c.get("krion64_name") or c["name"])
                             for c in tp2["components"]}
                    needed = ", ".join(f"#{n} {names.get(n, '')}".strip()
                                       for n in component["may_need"])
                    child.setToolTip(0, qtext.plain_tip(
                        (f"{_disputed(other)}\n" if other else "")
                        + f"krion64 says it may need {needed}. Not ticked for you: its list "
                        "can be out of date. The mod's own files decide once it is "
                        "downloaded."))
                self.items[key] = child
                if component["exclusive"]:
                    self.exclusive.setdefault((tp2["tp2"], component["exclusive"]),
                                              []).append(child)
        return item

    def _remake(self, key: str, entry: dict) -> None:
        """The row of one mod made again, now that it was downloaded: the other
        rows, their ticks, what is open and the scroll stay (ADR-0097). What the
        old row had goes from the maps before it does, or they would name items
        Qt has deleted. What was chosen of it - a preset's too, not known until
        now (ADR-0095) - is ticked in the new one, or kept as not in the list."""
        old = self._top_items().get(key)
        if old is None:
            return
        labels = self.labels()
        under = {name: item for name, item in self.items.items() if _top(item) is old}
        folder = api.folder_key(str(entry.get("tp2") or key))
        lacked = {each for each in self._absent if api.folder_key(each[0]) == folder}
        held = lacked | {name for name, item in under.items()
                         if item.checkState(0) == Qt.CheckState.Checked}
        moved = api.keep_awaited([entry], sorted(held), labels)["moved"]
        chosen = {self._moved(each, moved) for each in held}
        named = {self._moved(each, moved): labels.get(each, "") for each in held}
        self._names.update(named)
        self.mods = [entry if mod["key"] == key else mod for mod in self.mods]
        for name in under:
            del self.items[name]
        for group in [g for g, items in self.exclusive.items() if any(_top(i) is old for i in items)]:
            del self.exclusive[group]
        bar, at = self.tree.verticalScrollBar(), self.tree.indexOfTopLevelItem(old)
        where = bar.value()
        self._updating = True
        try:
            new = self._mod_item(entry, {(tp2.lower(), number) for tp2, number in chosen})
            self.tree.insertTopLevelItem(at + 1, new)       # where Qt goes from the old one
            self.tree.takeTopLevelItem(at)
            new.setExpanded(True)
        finally:
            self._updating = False
        there = {(tp2.lower(), number) for tp2, number in self.chosen()}
        self._absent = (self._absent - lacked) | {
            each for each in chosen if (each[0].lower(), each[1]) not in there}
        bar.setValue(where)
        self._count()                           # a check reads the mod's own files now
        if held and self._asking:               # a question is open: these after it
            self._later = chosen, named
        elif held:                              # with those being checked: one round for all
            waiting = dict(self._pending)
            self._what_changed(chosen | set(waiting), {**waiting, **named})

    def _looking(self) -> None:
        """A mod is being downloaded to look at, or no longer: Next, Back and
        the presets wait for it, as for any download."""
        self._presets(bool(self.mods) and not self._loading)
        self.completeChanged.emit(self.is_complete())
        if self._stale and not self.look.running():     # a list was asked for meanwhile
            self.start(self.wanted)

    def reload(self) -> None:
        """The list again after a download, when something chosen came from a
        list: the mods' own files decide now (ADR-0096)."""
        if self._thread is not None:            # loading: _finished loads again
            self._stale = True
            return
        if not self.mods or not self.game:
            return
        listed = {t["tp2"] for mod in self.mods for t in mod.get("tp2s") or ()
                  if t.get("origin") != "tp2"}
        if self._absent or any(_unmarked(key)[0] in listed for key in self.chosen()):
            self._stale = True
            self.start(self.game)

    def _what_changed(self, chosen: set[Key], named: dict[Key, str],
                      said: Collection[Key] = ()) -> None:
        """What the downloaded mods no longer have, or use for something else
        than what was chosen: said, and unticked or moved to the number that
        has it. The mods' files are read off the window's thread."""
        labels = {(api.split_bg2ee(tp2)[0].lower(), number): label
                  for (tp2, number), label in named.items()}
        self._name_round += 1               # an answer on its way is about older ticks
        self._naming, self._pending = False, {}
        came = {api.same_mod_file(t["tp2"]): {c["number"] for c in t["components"]}
                for mod in self.mods for t in mod.get("tp2s") or ()
                if t.get("origin") == "tp2"}
        gone, asked = [], {}
        told = {*said, *api.gone_told(self.project_dir)}
        new: list[Key] = []             # said once: from then on the pages say it
        for given, number in sorted(chosen):
            tp2 = api.split_bg2ee(given)[0]
            label = labels.get((tp2.lower(), number), "")
            have = came.get(api.same_mod_file(tp2))
            if have is None:
                continue                      # not downloaded: as it was chosen
            if number not in have:
                if (given, number) not in told:
                    new.append((given, number))
                    gone.append(f"{self._called(tp2)}: {label or 'component'} (#{number}) is not in the "
                                "downloaded mod.")
                continue
            key = next((k for k in self.items if k[1] == number
                        and api.same_mod_file(k[0]) == api.same_mod_file(tp2)), None)
            if key is not None and label and label != self.items[key].data(0, ROLE)[2]["name"]:
                asked[key] = label
        if not asked:
            self.completeChanged.emit(self.is_complete())
            self._say_changed(gone, new)
            return
        target = _target(api.load_project(self.project_dir))
        generation, round_ = self._generation, self._name_round
        self._pending, self._naming = dict(asked), True
        self.completeChanged.emit(False)

        def run() -> tuple:
            try:
                found = api.changed_components(list(asked), asked, target)
            except Exception:               # a tp2 that cannot be read: nothing claimed
                _LOG.exception("the chosen names could not be checked")
                found = None
            return (generation, round_), found, gone, new
        _in_thread(run, self._names_checked, _LOG.error, lambda: None, owner=self)

    def _names_checked(self, outcome: tuple) -> None:
        (generation, round_), changed, lines, new = outcome
        if generation != self._generation or round_ != self._name_round:
            return                          # another list, or newer ticks
        if changed is None:                 # the names chosen by are kept
            self._naming = False
            self.completeChanged.emit(self.is_complete())
            unchecked = "The names chosen could not be checked against the downloaded mods."
            self._say_changed([*lines, unchecked], new)
            return
        self._asking = True
        try:
            self._go_through(changed, lines, new)
        finally:
            self._asking = False
        if self._later is not None:
            later, self._later = self._later, None
            self._what_changed(*later)

    def _go_through(self, changed: dict, lines: list[str], new: list[Key]) -> None:
        """What the check found, one by one, with the player's answers."""
        round_ = self._name_round
        moves: dict[Key, Key | None] = {}
        reworded: dict[Key, str] = {}
        # on BG:EE or EET, and on BG2:EE's own copy: a number has one meaning
        held = {_unmarked(key) for key in self.chosen()}
        unsure: list[str] = []          # said first: it is for the player to do
        for key, check in changed.items():
            if key not in self._pending or key not in held:
                continue                    # chosen again since it was asked
            said = (f'{self._called(key[0])} #{key[1]} was "{check.chosen}", and the downloaded mod '
                    f'has "{check.now}" there')
            if check.unsure:
                unsure.append(f"{said}: kept - check it, it may be another component.")
                continue
            if check.reworded:
                lines.append(f"{said}: kept, it reads as the same component.")
                reworded[key] = check.now
                self._given.pop(key, None)      # or each Next writes the old one again
                continue
            moves[key] = None
            there = (key[0], check.to)
            if check.to is not None and there in self.items and qtext.question(
                    self, "The downloaded mods differ",
                    f"{said}. #{check.to} has that name now.\n\nTick #{check.to} instead?") \
                    == QMessageBox.StandardButton.Yes:
                moves[key] = there
                lines.append(f"{said}: #{check.to} ticked instead.")
            else:
                lines.append(f"{said}: unticked.")
        if round_ != self._name_round:
            return                          # another list came under the question: it is checked whole
        for key in self._pending:               # the same component: by the mod's own name now,
            if key not in changed:              # not in the language the preset was made in
                self._given.pop(key, None)
        self._pending, self._naming = {}, False
        if moves:
            self._move(moves)
        self.completeChanged.emit(self.is_complete())
        self.namesSettled.emit()            # saved and looked at again before it is used
        self._say_changed(unsure + lines, new)
        if reworded:                        # said: not again at the next start
            api.rename_chosen(self.project_dir, reworded)

    def _move(self, moves: dict[Key, Key | None]) -> None:
        """Each component unticked, and the one it is now ticked instead (None:
        none), on whichever of the two games it was chosen for."""
        ticked, copied = self._checked(), self._copied()
        copy = {there for key in copied if (there := moves.get(key, key)) is not None}
        self.deselect([key for key in moves if key in ticked])
        for key, there in moves.items():
            if there is not None and key in ticked:
                self.items[there].setCheckState(0, Qt.CheckState.Checked)
        if any(key[0] in self._fixpack for key in moves):
            self._updating = True
            try:
                self._set_copy(sorted(copy))
            finally:
                self._updating = False
            self._count()

    def _say_changed(self, lines: list[str], gone: Collection[Key] = ()) -> None:
        """`gone`: what is told to be in its mod no more, noted once it was."""
        if lines:
            qtext.information(self, "The downloaded mods differ", "\n\n".join(lines))
        if gone:
            api.note_gone_told(self.project_dir, list(gone))

    def _saved_selection(self) -> set[Key]:
        path = os.path.join(self.project_dir, api.SELECTION_FILE)
        if not os.path.isfile(path):
            return set()
        try:
            selection = api.load_selection(path)
        except Exception:        # a hand-edited file the CLI would refuse: start empty
            return set()
        # An EET build is saved as two installs, the BG:EE phase and EET; a
        # BG:EE install alone is a BG:EE build, not EET's first phase.
        saved = {install.game.upper() for install in selection.installs}
        games = ({"EET", "BGEE"} if self.game.upper() == "EET" and "EET" in saved
                 else {self.game.upper()})
        out: set[Key] = set()
        self._names, self._saved_paths = {}, {}
        self._ready = self._noted_preset()
        for install in selection.installs:
            for c in install.components if install.game.upper() in games else ():
                tp2 = c.tp2.lower()
                # beside a BG:EE install, the EET one's Fixpack is BG2:EE's copy
                if (install.game.upper() == "EET" and "BGEE" in saved
                        and tp2.split("/")[0] == "eefixpack"):
                    tp2 = api.on_bg2ee(tp2)
                if c.label:
                    self._names[c.tp2, c.component] = c.label
                self._saved_paths[tp2] = api.on_bg2ee(c.tp2) if api.split_bg2ee(tp2)[1] else c.tp2
                out.add((tp2, c.component))
        return out

    # ---------------------------------------------------------- choosing
    def _changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._updating or column != 0 or self._row_before is not None:
            return                      # a row's components: settled when it is done
        data = item.data(0, ROLE)
        if not data or data[0] != "component":
            # A mod's (or an EET tp2's) row: Qt ticks its components first and
            # changes the row last. More than one ticked meanwhile is the row
            # ticking them all: one option per SUBCOMPONENT group (item 35).
            if len(self._burst) > 1 and item.checkState(0) != Qt.CheckState.Unchecked:
                self._settle(item, self._burst_before)
            self._count()
            return
        self._given.pop(data[1], None)  # chosen from this list, by its name
        self._pending.pop(data[1], None)
        if self._naming:                # the player goes on: the answer is not awaited
            self._naming = False
            self._name_round += 1       # the other names stay as chosen, for the plan
        if data[1][0] in self._fixpack:
            if item.checkState(0) != Qt.CheckState.Unchecked:
                self._dropped = None
            elif self._copy is not None:
                self._dropped = self._copy      # back if the untick is undone
            self._copy = None           # the copy follows what the player ticks now
        if item.checkState(0) == Qt.CheckState.Checked:
            if not self._burst:
                self._burst_before = self._checked() - {data[1]}
                QTimer.singleShot(0, self._burst.clear)
            self._burst.append(data[1])
            if _stale(item):
                return                  # its row is ticking it: settled by the row
            self._updating = True
            try:
                self._choose(item, set())
            finally:
                self._updating = False
        else:
            # a whole mod unticks its components one by one: asked once, after
            if not self._unticked:
                QTimer.singleShot(0, self._guard_untick)
            self._unticked.add(data[1])
        self._count()

    def _row_started(self, _index: QModelIndex) -> None:
        self._row_before = (self._checked(), self._copy)

    def _row_ended(self, index: QModelIndex, done: bool) -> None:
        """The player ticked a mod's row: all of it is chosen, one option per
        group (item 35); when it already was, all of it is unticked."""
        if self._row_before is None:
            return
        (before, copy), self._row_before = self._row_before, None
        row = self.tree.itemFromIndex(index)
        if not done or row is None:
            return
        mine = {key for key, item in self.items.items()
                if _under(item, row) and not item.isDisabled()}
        brought = self.brought
        self._tick_only(self._checked() | mine)
        self._settle(row, before)
        if self._checked() & mine != before & mine:
            if any(key[0] in self._fixpack for key in mine):
                self._copy = self._dropped = None       # it follows what is ticked now
                self._count()
            return
        self._tick_only(before)
        self._copy, self.brought = copy, brought
        self._counting = False          # each count reads the whole list: 8 s for 279 of them
        try:
            for key in self._checked_in_order():
                if key in mine:         # as the player would, one by one: asked about once
                    self.items[key].setCheckState(0, Qt.CheckState.Unchecked)
        finally:
            self._counting = True
        self._count()

    def _tick_only(self, wanted: set[Key]) -> None:
        self._updating = True
        try:
            for key in self._checked() ^ wanted:
                self.items[key].setCheckState(0, Qt.CheckState.Checked if key in wanted
                                              else Qt.CheckState.Unchecked)
        finally:
            self._updating = False

    def _choose(self, item: QTreeWidgetItem, seen: set[Key]) -> None:
        """Choose `item`: clear the rest of its SUBCOMPONENT, then choose - the
        same way - every component it needs."""
        _kind, (tp2, number), component = item.data(0, ROLE)
        if (tp2, number) in seen:
            return
        seen.add((tp2, number))
        item.setCheckState(0, Qt.CheckState.Checked)
        for other in self.exclusive.get((tp2, component["exclusive"]), []):
            if other is not item:
                other.setCheckState(0, Qt.CheckState.Unchecked)
        for needed in component["requires"]:
            needed_item = self.items.get((tp2, needed))
            if needed_item is not None and not needed_item.isDisabled():
                self._choose(needed_item, seen)
        self._choose_end((tp2, number), component.get("finished_by"), seen)

    def _choose_end(self, core: Key, key: str | None, seen: set[Key]) -> None:
        """EET's core chosen: EET_end's first component with it, unless one of
        EET_end's is chosen already (ADR-0075). It can be unticked again."""
        if not key:
            return
        ends = sorted(k for k in self.items if self.tp2_keys.get(k[0]) == key)
        if not ends or any(self.items[k].checkState(0) == Qt.CheckState.Checked
                           for k in ends):
            return
        self._choose(self.items[ends[0]], seen)
        self.brought = (core, ends[0])

    def _settle(self, row: QTreeWidgetItem, before: set[Key]) -> None:
        """
        After a mod's row ticked its components: one option per SUBCOMPONENT
        group - the one chosen before, else the group's first, or the one left
        when only one is - and what each chosen component needs (item 35).
        """
        mine = [item for key, item in self.items.items() if _under(item, row)]
        self._updating = True
        try:
            groups: dict[tuple, list[QTreeWidgetItem]] = {}
            for item in mine:
                _kind, (tp2, _number), component = item.data(0, ROLE)
                if component["exclusive"]:
                    groups.setdefault((tp2, component["exclusive"]), []).append(item)
            for options in groups.values():
                ticked = [o for o in options if o.checkState(0) == Qt.CheckState.Checked]
                if not ticked:
                    continue
                kept = next((o for o in options if o.data(0, ROLE)[1] in before),
                            ticked[0] if len(ticked) == 1 else options[0])
                for option in options:
                    option.setCheckState(0, Qt.CheckState.Checked if option is kept
                                         else Qt.CheckState.Unchecked)
            seen: set[Key] = set()
            for item in mine:
                if item.checkState(0) == Qt.CheckState.Checked:
                    self._choose(item, seen)
        finally:
            self._updating = False
        self._count()

    def _forced_back(self, removed: set[Key]) -> list[Key]:
        """
        The options of a FORCED_SUBCOMPONENT group unticked when no other of
        the group stays and the tp2 keeps other components: WeiDU asks for
        one of them, so they go back (M5b item 35).
        """
        chosen = self._checked()
        back: list[Key] = []
        for key in sorted(removed):
            _kind, (tp2, _number), component = self.items[key].data(0, ROLE)
            if not component["forced"] or not component["exclusive"]:
                continue
            group = [other for other in self.items.values()
                     if other.data(0, ROLE)[1][0] == tp2
                     and other.data(0, ROLE)[2]["exclusive"] == component["exclusive"]]
            if any(o.data(0, ROLE)[1] in chosen for o in group):
                continue
            if any(other[0] == tp2 for other in chosen) and not any(
                    b[0] == tp2 and self.items[b].data(0, ROLE)[2]["exclusive"]
                    == component["exclusive"] for b in back):
                back.append(key)
        return back

    # ------------------------------------- who needs it (M5b item 34)
    def _checked(self) -> set[Key]:
        return {key for key, item in self.items.items()
                if item.checkState(0) == Qt.CheckState.Checked}

    def dependents(self, removed: set[Key]) -> list[Key]:
        """
        The chosen components left without what they need once `removed` are
        unticked, and what needs those in turn: the same mod's components that
        require one, and the dependency rules the last check found satisfied
        whose every alternative goes.
        """
        chosen = self._checked() - removed
        gone, found = set(removed), []
        changed = True
        while changed:
            changed = False
            for key in sorted(chosen - gone):
                item = self.items[key]
                _kind, (tp2, _number), component = item.data(0, ROLE)
                lost = any((tp2, needed) in gone for needed in component["requires"])
                for need in (self.conflicts or {}).get("needs") or ():
                    if key not in {tuple(pair) for pair in need["chosen"]}:
                        continue
                    if not any(tuple(pair) not in gone and tuple(pair) in chosen
                               for alternative in need["on"] for pair in alternative):
                        lost = True
                if lost:
                    gone.add(key)
                    found.append(key)
                    changed = True
        return found

    def _guard_untick(self) -> None:
        removed = {key for key in self._unticked
                   if key in self.items
                   and self.items[key].checkState(0) == Qt.CheckState.Unchecked}
        self._unticked.clear()
        dropped, self._dropped = self._dropped, None
        if not removed:
            return
        back = self._forced_back(removed)
        if back:
            self._updating = True
            try:
                for key in back:
                    self.items[key].setCheckState(0, Qt.CheckState.Checked)
            finally:
                self._updating = False
            removed -= set(back)
            if not removed:
                self._copy = dropped            # nothing unticked after all
            self._count()
            self.status.setText(f"{self._name(back[0])}: its mod needs one option of "
                                "this group; choose another instead of none.")
            if not removed:
                return
        needing = self.dependents(removed)
        if not needing:
            return
        answer = self.ask_dependents([self._name(k) for k in sorted(removed)],
                                     [self._name(k) for k in needing])
        self._updating = True
        try:
            if answer == "all":
                for key in needing:
                    self.items[key].setCheckState(0, Qt.CheckState.Unchecked)
            elif answer == "keep":
                for key in removed:
                    self.items[key].setCheckState(0, Qt.CheckState.Checked)
                self._copy = dropped
        finally:
            self._updating = False
        self._count()

    def ask_dependents(self, removed: list[str], needing: list[str]) -> str:
        """"all" (untick those too), "keep" (tick it again) or "only"."""
        box = QMessageBox(self)
        box.setWindowTitle("Others need it")
        box.setIcon(QMessageBox.Icon.Question)
        box.setTextFormat(Qt.TextFormat.PlainText)                # components' names
        box.setText(f"{', '.join(removed)}: needed by {len(needing)} chosen "
                    f"component(s):\n\n" + "\n".join(needing[:20])
                    + ("\n..." if len(needing) > 20 else ""))
        everything = box.addButton("Untick those too", QMessageBox.ButtonRole.AcceptRole)
        keep = box.addButton("Keep it", QMessageBox.ButtonRole.RejectRole)
        box.addButton("Untick it alone", QMessageBox.ButtonRole.DestructiveRole)
        room.hold(box).exec()
        clicked = box.clickedButton()
        return "all" if clicked is everything else "keep" if clicked is keep else "only"

    def _name(self, key: Key) -> str:
        tp2, copy = api.split_bg2ee(key[0])
        if copy:
            return f"{self._name((tp2, key[1]))} on BG2:EE"
        item = self.items.get(key)
        return f"{self._mod_of(key)} {item.text(0) if item is not None else f'#{key[1]}'}"

    def _mod_of(self, key: Key) -> str:
        """The name of the component's mod, as the list has it."""
        tp2 = api.split_bg2ee(key[0])[0]
        item = self.items.get((tp2, key[1]))
        return _top(item).text(0) if item is not None else tp2

    def resolution(self, key: Key) -> tuple[list[tuple[str, list]], list[list], list[str]]:
        """
        What "Resolve for this component" would do for `key`: the prerequisites
        to choose (mod key, numbers), the pairs to deselect, and what it leaves
        to the player, with why.
        """
        add: list[tuple[str, list]] = []
        remove: list[list] = []
        left: list[str] = []
        for finding in open_findings(self.conflicts or {}):
            sides = [finding["left"], finding.get("right")]
            mine = [side for side in sides if side
                    and [key[0], key[1]] in [list(p) for p in side.get("chosen") or ()]]
            if not mine:
                continue
            if (finding["kind"] == "depends" and mine[0] is finding["left"]
                    and finding.get("alternatives")):
                left.append(f"{finding['left']['mod']} needs one of: "
                            + ", ".join(map(self.panel.named, finding["alternatives"]))
                            + " - choose it in Conflicts")
            elif finding["kind"] == "depends" and mine[0] is finding["left"]:
                install = next((o for o in finding["options"] if o["action"] == "install"),
                               None)
                if install and self._can_choose(install["key"], install["components"]):
                    add.append((install["key"], install["components"]))
                else:
                    left.append(f"{finding['left']['mod']} needs "
                                f"{(finding.get('right') or {}).get('mod', '?')}: "
                                "not in the list to choose")
            elif finding["kind"] == "incompatible" and finding.get("right"):
                # the elif checked "right": it is there, not None (mypy 2.5)
                other = finding["right"] if mine[0] is finding["left"] else finding["left"]
                if finding.get("choose_one"):
                    left.append(f"{other['mod']} - {finding['remedy']}")
                elif finding["severity"] == "error":
                    remove += [list(p) for p in other.get("chosen") or ()
                               if list(p) not in remove]
                else:
                    left.append(f"{finding['severity']}: {other['mod']} - a warning "
                                "is yours to decide")
        return add, remove, left

    def _can_resolve(self) -> None:
        item = self.tree.currentItem()
        data = item.data(0, ROLE) if item is not None else None
        settled = not self.timer.isActive() and self._checking is None
        self.resolve.setEnabled(bool(
            settled and data and data[0] == "component" and item.checkState(0) == Qt.CheckState.Checked
            and any(self.resolution(data[1]))))

    def _resolve(self) -> None:
        item = self.tree.currentItem()
        data = item.data(0, ROLE) if item is not None else None
        if not data or data[0] != "component":
            return
        asked = None
        while (now := (self.resolution(data[1]), self.chosen())) != asked:
            asked = now                 # changed while the question was open: asked again
            (add, remove, left), before = asked
            after = self._after(add, remove)
            chosen = [key for key in after if key not in before]
            gone = [key for key in before if key not in after]
            lines = [f"Choose {self._name(key)}" for key in chosen]
            lines += [f"Deselect {self._name(key)}" for key in gone]
            lines += [f"Left to you: {text}" for text in left]
            if not (chosen or gone):    # a button that does nothing says why
                if lines:
                    qtext.information(self, "Resolve for this component", "\n".join(lines))
                return
            if not self.confirm_resolve(self._resolve_said(data[1], chosen, gone, left),
                                        "\n".join(lines)):
                return
        for mod, numbers in add:
            self._choose_in(mod, numbers)
        self.deselect(remove)

    def _after(self, add: list[tuple[str, list]], remove: list[list]) -> list[Key]:
        """What `chosen` will say once `_choose_in` and `deselect` have done
        these, nothing touched: what a choice brings and clears is in it."""
        on, both, own = self._checked(), self.both.isChecked(), self._copy

        def ticked() -> set[Key]:
            return {key for key in on if key[0] in self._fixpack}
        for mod, numbers in add:
            asked = [item.data(0, ROLE)[1] for item in self._mod_items(mod, numbers).values()]
            there = {key for key in asked if key[0] in self._fixpack}
            already, copy = on.issuperset(asked), own
            for key in asked:
                if key not in on:
                    self._walk(key, on, set())
            if there and copy is not None:
                own = copy | there
                own = None if own == ticked() else own      # it follows the ticks again
            elif there and already:
                both = True
        copied = (ticked() if own is None else own) if both else set()
        pairs = [(api.split_bg2ee(tp2), number) for tp2, number in remove]
        copied = copied - {(tp2, number) for (tp2, copy_of), number in pairs if copy_of}
        on -= {(tp2, number) for (tp2, copy_of), number in pairs if not copy_of}
        return [key for key in self.items if key in on] + [
            (api.on_bg2ee(tp2), number) for tp2, number in sorted(copied)]

    def _walk(self, key: Key, on: set[Key], seen: set[Key]) -> None:
        """`_choose` on the keys `on`, not on the boxes."""
        if key in seen:
            return
        seen.add(key)
        component = self.items[key].data(0, ROLE)[2]
        on -= {other.data(0, ROLE)[1]
               for other in self.exclusive.get((key[0], component["exclusive"]), [])}
        on.add(key)
        for needed in component["requires"]:
            item = self.items.get((key[0], needed))
            if item is not None and not item.isDisabled():
                self._walk((key[0], needed), on, seen)
        end = component.get("finished_by")
        ends = sorted(k for k in self.items if end and self.tp2_keys.get(k[0]) == end)
        if ends and not on.intersection(ends):
            self._walk(ends[0], on, seen)

    def _resolve_said(self, key: Key, chosen: list[Key], gone: list[Key],
                      left: list[str]) -> str:
        """What becomes of each mod, in one sentence, and the question."""
        parts = [_of_each([self._mod_of(one) for one in keys])
                 + f" {'is' if len(keys) == 1 else 'are'} {what}"
                 for keys, what in ((chosen, "chosen"), (gone, "deselected")) if keys]
        said = f"To keep {self._mod_of(key)} #{key[1]}, {' and '.join(parts)}."
        if left:
            said += (f" {len(left)} conflict{' is' if len(left) == 1 else 's are'} left to you: "
                     "see the details.")
        return f"{said} Go on?"

    def confirm_resolve(self, text: str, details: str) -> bool:
        answer = qtext.question_with_details(self, "Resolve for this component", text, details)
        return bool(answer == QMessageBox.StandardButton.Yes)

    # ------------------------------------------------------------ presets
    def _presets(self, enabled: bool) -> None:
        enabled = enabled and not self.look.running()       # ADR-0097
        self.ready_preset.setEnabled(enabled)
        self.load_preset.setEnabled(enabled)
        self.save_preset.setEnabled(enabled)

    def _load_preset(self) -> None:
        path = qtext.choose_file(
            self, "Load a preset", self.project_dir,
            "Presets (*.json *.log *.txt *.csv *.bio);;All files (*)")
        if not path:
            return
        try:
            project = api.load_project(self.project_dir)
            preset = api.import_selection(path, self.game, sorted({k[0] for k in self.items}),
                                          target=_target(project))
        except Exception as exc:        # not a preset, unreadable: say so, change nothing
            _LOG.exception("shown to the player")
            qtext.critical(self, "Cannot load the preset", str(exc))
            return
        if self._replace(preset):
            self._take(preset)

    def _ready_presets(self) -> list[dict]:
        try:
            project = api.load_project(self.project_dir)
            return api.ready_presets(self.game, project.get("bg2ee_dir"), _target(project),
                                     project.get("bgee_dir"))
        except Exception:               # the page does without them
            _LOG.exception("the ready presets cannot be read")
            return []

    def _noted_preset(self) -> dict | None:
        try:
            return api.noted_preset(self.project_dir, self.game)
        except Exception:               # a file of the package: the page does without
            _LOG.exception("the ready preset noted cannot be read")
            return None

    def _look_at_games(self) -> None:
        """Once for each time the page is entered: it reads the game folders."""
        self._ready_wrong = ""
        if self._ready is not None:
            try:
                self._ready_wrong = api.preset_misfits(self._ready, self.project_dir)
            except Exception:
                _LOG.exception("the games were not compared with the ready preset's")

    def _ready_said(self, chosen: list[Key]) -> str:
        assert self._ready is not None
        try:
            said: str = api.preset_said(self._ready, chosen, self.items)
        except Exception:
            _LOG.exception("the ready presets cannot be read")
            return ""
        return f"{said} {self._ready_wrong}".rstrip()

    def _choose_ready(self) -> None:
        presets = self._ready_presets()     # again: mods may have come since
        if not presets:
            return
        window = ReadyPresets(self, presets)
        if window.exec() != QDialog.DialogCode.Accepted:
            return
        shown = window.chosen()
        if not shown["proven"] and not self.confirm_unproven(shown):
            return
        preset = api.import_ready(shown["id"], self.game, sorted({k[0] for k in self.items}))
        if self._replace(preset):
            self._take(preset)
            self._ready = shown
            self._look_at_games()
            self._count()

    def confirm_unproven(self, shown: dict) -> bool:
        """One nobody has installed is taken with open eyes: No by default."""
        untried: list[str] = next((lines for heading, lines in shown["sections"] if "NOT" in heading), [])
        return bool(qtext.question_with_details(
            self, "Not proven yet", "Not proven yet: back up both games first.\n\n"
            f"{shown['said']}\n\nFor: {shown['for']}. {' '.join(shown['game'])}\n\nThe installation page makes the backups, and installs nothing "
            "without them.\n\nUse this preset all the same?",
            "\n".join(f"- {line}" for line in untried)) == QMessageBox.StandardButton.Yes)

    def _replace(self, preset: dict) -> bool:
        """The player's yes to losing what is ticked now, if anything is."""
        return not self._held() or qtext.question(
            self, "Load the preset",
            "What is chosen now is lost, unless you press No and keep it with \"Save "
            f"preset...\" first.\n\nReplace the {len(self._held())} component(s) chosen now "
            f"with the preset's {preset_size(preset)}?") == QMessageBox.StandardButton.Yes

    def _take(self, preset: dict) -> None:
        self._ready = None
        wanted = [tuple(pair) for pair in preset["chosen"] + preset["unknown"]]
        found = api.keep_awaited(self.mods, wanted, preset["labels"])
        if found["kept"]:                   # rows of their own, before they are ticked
            self._carry, self._carry_labels = set(self.chosen()), self.labels()
            self._fill(self.mods, check_names=False)    # the preset's, once ticked
        skipped = self.apply_preset(wanted, preset["labels"])
        # the preset's choice replaces all of it: what of it this list lacks is
        # kept and named as what a saved choice has more - not another game's,
        # whose mods would be looked for and downloaded for nothing
        other = preset.get("other_game", False)
        self._names.update({key: label for key, label in preset["labels"].items()
                            if key in set(map(_unmarked, skipped))})
        self._replace_absent(set() if other else set(skipped))
        self._count()
        lines = list(preset["notes"])
        if not preset["labels"]:
            lines.append("The preset gives its components no names: whether their numbers "
                         "still mean what they did could not be checked.")
        if found["kept"]:
            names = [f"{tp2} #{number}" for tp2, number in found["kept"]]
            lines.append(f"{len(names)} component(s) are not known yet, and are kept: the "
                         "mods' own files say what they are once downloaded: "
                         + ", ".join(names[:10]) + (", ..." if len(names) > 10 else ""))
        missing = [_left_out(tp2, number) for tp2, number in skipped]
        if missing and other:
            mods = {api.folder_key(_unmarked(key)[0]) for key in skipped}
            lines.append(f"{len(missing)} component(s) of {len(mods)} mod(s) were left out: the "
                         f"preset is for {', '.join(preset['games'])}, and {self.game}'s list of "
                         "mods does not have them.")
        elif missing:
            lines.append(f"{len(missing)} component(s) are not in the list for "
                         f"{self.game}: they stay in the selection and will not be installed: "
                         + ", ".join(missing[:10])
                         + (f", ... (\"{LIST_THEM}\" has every name)" if len(missing) > 10 else ""))
        chosen = set(self.chosen())
        lost = [f"{tp2} #{number}" for tp2, number in wanted
                if (tp2, number) not in chosen and (tp2, number) not in skipped
                and not api.split_bg2ee(tp2)[1]]
        if lost:
            lines.append(f"{len(lost)} component(s) were replaced by another option of "
                         f"the same group, which the preset also chose: "
                         + ", ".join(lost[:10]) + (", ..." if len(lost) > 10 else ""))
        if self._end_missing():
            if self.ask_end(lines):
                self.add_end()
        elif lines:
            qtext.information(self, "Preset loaded", "\n\n".join(lines))
        if self._absent:                    # told, one by one or as a number of them
            api.note_gone_told(self.project_dir, sorted(self._absent))

    # ------------------------------------------------- EET's core and its end
    def _end_missing(self) -> str | None:
        """What to say when EET's core is chosen and EET_end is not (ADR-0075)."""
        said: str | None = api.install_unfinished(self.chosen())
        return said

    def end_is_here(self) -> bool:
        """Whether the chosen EET_end's own files are in the project."""
        ends = [tp2 for tp2, _number in self.chosen() if self.tp2_keys.get(tp2) == "eetend"]
        target = _target(api.load_project(self.project_dir))
        return bool(ends) and api.mod_is_staged(target, ends[0])

    def ask_end(self, lines: list[str]) -> bool:
        """A list without EET_end was loaded, `lines` what else there is to
        say: True to add it. It is never added unasked (ADR-0095)."""
        box = QMessageBox(QMessageBox.Icon.Warning, "Preset loaded", "\n\n".join(
            [*lines, f"{END_MISSING}\n\nAdd EET_end now?"]), parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        add = box.addButton(ADD_END, QMessageBox.ButtonRole.AcceptRole)
        later = box.addButton("I will do it later", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(add)
        box.setEscapeButton(later)
        room.hold(box).exec()
        return box.clickedButton() is add

    def add_end(self) -> bool:
        """EET_end's first component ticked, at the player's word; False, and
        said, when this list has none."""
        self._updating = True
        try:
            for tp2, number in self._checked_in_order():
                self._choose_end((tp2, number), self.items[tp2, number].data(0, ROLE)[2].get(
                    "finished_by"), set())
        finally:
            self._updating = False
        self._count()
        if self._end_missing():
            qtext.critical(self, "Cannot add EET_end", "EET_end is not in the list of mods. "
                           "Look for it on the mods page once the list has loaded again.")
            return False
        return True

    def apply_preset(self, chosen: list[Key],
                     named: dict[Key, str] | None = None) -> list[Key]:
        """Choose exactly `chosen`, and of two options of one SUBCOMPONENT the
        last. What they need besides is not ticked: the Conflicts tab and the
        installation page say it (ADR-0095). Returns what the list cannot."""
        api.note_chosen_again(self.project_dir, self.chosen())   # the player's word, before it goes
        api.forget_taken_out(self.project_dir, chosen)           # a list's choice is not
        by_lower = {(tp2.lower(), number): (tp2, number) for tp2, number in self.items}
        skipped: list[Key] = []
        wanted: dict[Key, bool] = {}
        for given in [key for key in chosen if not api.split_bg2ee(key[0])[1]]:
            key = by_lower.get((given[0].lower(), given[1]))
            if key is None:
                skipped.append(given)
                continue
            _kind, _key, component = self.items[key].data(0, ROLE)
            if component["exclusive"]:
                for other in self.exclusive[key[0], component["exclusive"]]:
                    wanted.pop(other.data(0, ROLE)[1], None)
            wanted[key] = True
        self._tick_only(set(wanted))
        self._updating = True
        try:
            skipped += self._set_copy([(api.split_bg2ee(tp2)[0], number) for tp2, number in chosen
                                       if api.split_bg2ee(tp2)[1]])
        finally:
            self._updating = False
        # the preset's names, where the list only guesses them; checked at once
        # where the mod is downloaded
        guessed = {t["tp2"] for mod in self.mods for t in mod.get("tp2s") or ()
                   if t.get("origin") != "tp2"}
        named = named or {}
        self._given = {key: label for key, label in named.items() if key[0] in guessed}
        self._count()
        self._what_changed({key for key in chosen if _unmarked(key) in named}, named,
                           said=chosen)     # what is not there was left out, and said
        return skipped

    def _save_preset(self) -> None:
        path = qtext.choose_save(
            self, "Save the choice as a preset", self.project_dir, "Selection (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
            # the dialog asked about the name typed, not this one
            if os.path.exists(path) and qtext.question(
                    self, "Save the preset", f"{path} exists. Replace it?") \
                    != QMessageBox.StandardButton.Yes:
                return
        if same_folder(os.path.dirname(os.path.abspath(path)), self.project_dir) \
                and os.path.basename(path).lower() in PROJECT_FILES:
            qtext.critical(self, "Cannot save the preset",
                                 f"{os.path.basename(path)} is the project's own file; "
                                 f"give the preset another name.")
            return
        if not self.chosen():
            qtext.critical(self, "Cannot save the preset", "Nothing is chosen.")
            return
        try:
            saved = api.export_selection(path, self.game, self.chosen(), self.labels())
        except Exception as exc:
            _LOG.exception("shown to the player")
            qtext.critical(self, "Cannot save the preset", str(exc))
            return
        self.status.setText(f"Preset saved: {saved}")

    def chosen(self) -> list[Key]:
        """(tp2, number) of every chosen component, in catalogue order; then
        the BG2:EE copy of the Fixpack's, when asked for (api.on_bg2ee)."""
        return self._checked_in_order() + [(api.on_bg2ee(tp2), number)
                                           for tp2, number in self._copied()]

    def _copied(self) -> list[Key]:
        """The components the BG2:EE copy has, unmarked; none with the box off."""
        if not self._fixpack or not self.both.isChecked():
            return []
        if self._copy is not None:
            return sorted(self._copy)
        return [key for key in self._checked_in_order() if key[0] in self._fixpack]

    def _checked_in_order(self) -> list[Key]:
        return [key for key, item in self.items.items()
                if item.checkState(0) == Qt.CheckState.Checked]

    def _set_copy(self, copy: list[Key]) -> list[Key]:
        """Tick the box for a BG2:EE copy of `copy`; its own components are
        kept only where they differ from the ones ticked. Returns, marked,
        what the list does not have."""
        by_lower = {(tp2.lower(), number): (tp2, number) for tp2, number in self.items}
        wanted = {by_lower[tp2.lower(), number] for tp2, number in copy
                  if (tp2.lower(), number) in by_lower}
        lacking = [(api.on_bg2ee(tp2), number) for tp2, number in copy
                   if (tp2.lower(), number) not in by_lower]
        ticked = {key for key in self._checked() if key[0] in self._fixpack}
        self.both.blockSignals(True)
        self.both.setChecked(bool(wanted))
        self.both.blockSignals(False)
        self._copy = wanted if wanted and wanted != ticked else None
        return lacking

    def _both_toggled(self, _on: bool) -> None:
        self._copy = None
        self._count()

    def _count(self) -> None:
        if not self._counting:
            return
        # a copy unlike the ticks is shown: nothing else in the tree says it
        theirs = ", ".join(f"#{number}" for _tp2, number in sorted(self._copy or ()))
        self.both.setText(FIXPACK_BOX + (f" (there: {theirs})" if theirs else ""))
        chosen = self.chosen()
        mods = {api.split_bg2ee(tp2)[0].split("/")[0].lower() for tp2, _number in chosen}
        ready = "" if self._ready is None or not chosen else \
            " " + self._ready_said(chosen)
        missing = self._end_missing() is not None
        absent = self.absent()
        self.status.setText(f"{len(chosen)} component(s) chosen in {len(mods)} mod(s), "
                            f"of {len(self.mods)} mods for {self.game}." + ready
                            + ("" if self.brought is None or not set(self.brought) <= set(chosen)
                               else f" {self._name(self.brought[1])} is among them: EET needs it, "
                               "after every other mod, to finish the merge.")
                            + (f" {END_MISSING}" if missing else "")
                            + ("" if not absent else
                               f" {len(absent)} chosen component(s) are not in this list: they will not "
                               "be installed, and stay in the saved selection: "
                               + ", ".join(absent[:3])
                               + (", ..." if len(absent) > 3 else "") + "."))
        self.add_eet_end.setVisible(missing)
        self.forget.setVisible(bool(absent))
        self.list_absent.setVisible(len(absent) > 3)
        self.completeChanged.emit(self.is_complete())
        self._say_loader()
        if self.mods:
            self.timer.start()                    # what was checked no longer holds
            self._can_resolve()
            self._filter_timer.start()

    def is_complete(self) -> bool:
        return bool(self.chosen()) and not self.settling() and not self.look.running()

    def settling(self) -> bool:
        """The list, or the names chosen, are still being read: what is ticked
        is not yet what would be installed."""
        return self._loading or self._naming

    def _say_loader(self) -> None:
        """EEex on the native Linux game, said at the choice."""
        said = api.loader_note(self.project_dir, self.chosen(),
                               (self.conflicts or {}).get("findings") or [],
                               None, self.labels())
        self.loader.setText(said)
        self.loader.setVisible(bool(said))

    def labels(self) -> dict[Key, str]:
        """The components' names: the one a component was chosen by while that is
        being checked, or while its own is not known; else the list's."""
        out = dict(self._names)         # of what this list does not have too
        checked = {**self._pending, **(self._later[1] if self._later else {})}
        for key, item in self.items.items():
            component = item.data(0, ROLE)[2]
            out[key] = checked.get(key) or (
                component["label"] if component.get("awaited")
                else self._given.get(key, component["name"]))
        return out

    def shown_names(self) -> dict[Key, str]:
        """labels(), each by the list's own name where it has one: what is only
        read by the player. A preset's may be in another language."""
        return {**self.labels(), **{
            key: component["name"] for key, item in self.items.items()
            if not (component := item.data(0, ROLE)[2]).get("awaited") and component["name"]}}

    def save(self) -> str:
        """selection.json written. ConfigError, and nothing written, when what is
        ticked is not the choice: a list that could not be loaded has nothing
        ticked, and one on its way is not this game's yet."""
        if self.failed or (self._loading and (self._carry is None or not self.mods)):
            raise api.ConfigError("nothing was saved: the list of mods could not be loaded, so "
                                  "what is chosen is not known here. The saved selection is as "
                                  "it was. Go back to the first page, and Next, to load it again.")
        api.note_chosen_again(self.project_dir, self.chosen())
        api.note_preset(self.project_dir, self._ready)
        return api.save_selection(self.project_dir, self.game,
                                  [*self.chosen(), *sorted(self._absent)], self.labels())

    # ---------------------------------------------------------- conflicts
    def check_conflicts(self) -> None:
        """Check the selection now, in a worker thread; a check asked for while
        one runs is made once that one ends."""
        self.timer.stop()
        if self._loading:
            return                      # the list arriving is checked when it is shown
        if self._checking is not None:
            self._recheck = True
            return
        self._recheck = False
        check, args = self.check, (self.game, self.chosen(), self.shown_names(),
                                   self.project_dir)
        generation = self._generation
        # nothing the check reads has changed since the last answer: keep it
        # (M5b item 35) - a tick undone, a filter changed, Next pressed again
        digest = f"{generation}:{selection_digest(*args)}"
        if digest == self._answered and self.conflicts:
            self._can_resolve()
            self.checked.emit()
            return
        self.checks += 1
        self.panel.busy()

        def run() -> tuple[int, dict | None, str, str]:
            # The generation travels with the result: the slots below are the
            # page's own methods, so Qt runs them on the window's thread (a
            # lambda slot would run on the worker's).
            try:
                return generation, check(*args), "", digest
            except Exception as exc:      # shown on the panel, never a crash
                _LOG.exception("shown to the player")
                return generation, None, str(exc), ""
        self._checking = _in_thread(run, self._check_done, self.panel.failed,
                                    self._check_finished)
        self._can_resolve()

    def _check_done(self, outcome: tuple) -> None:
        generation, result, problem, digest = outcome
        if generation != self._generation:
            return                      # checked a list this page no longer shows
        if result is None:
            self._answered = ""
            self._set_conflicts({}, problem)
            return
        self._answered = digest
        self._set_conflicts(result)

    def _set_conflicts(self, result: dict, problem: str | None = None) -> None:
        """Show `result` ({} for none, or for the `problem` that kept it from
        being made): the panel, the tab's count, the filter."""
        self.conflicts = result
        if result:
            self.panel.show_result(result)
        elif problem is not None:
            self.panel.failed(problem)
        else:
            self.panel.clear()
        self._say_loader()
        waiting = len(open_findings(result)) + len(refused_everywhere(result))
        self.tabs.setTabText(1, f"Conflicts ({waiting})" if waiting else "Conflicts")
        if self.filter.currentText() == "Conflicts only":
            self.apply_filter()
        self._can_resolve()

    def _check_finished(self) -> None:
        self._checking = None
        if self._recheck and not self._loading:
            self.check_conflicts()
            return
        self._can_resolve()
        self.checked.emit()

    def deselect(self, pairs: list) -> None:
        """Untick the chosen (tp2, number) `pairs` (a conflict option, a fix
        on the order page): asked for by the player, so not asked about again;
        a dependency it breaks is the next check's finding."""
        # the copy as it is: unticking BG:EE's alone must not take BG2:EE's
        gone = {(api.split_bg2ee(tp2)[0], number) for tp2, number in pairs
                if api.split_bg2ee(tp2)[1]}
        copy = [key for key in self._copied() if key not in gone]
        self._updating = True
        try:
            for tp2, number in pairs:
                item = self.items.get((tp2, number))
                if item is not None:
                    item.setCheckState(0, Qt.CheckState.Unchecked)
            # only when the Fixpack is touched: a box ticked before any
            # component would untick itself
            if any(api.split_bg2ee(tp2)[0] in self._fixpack for tp2, _number in pairs):
                self._set_copy(copy)
        finally:
            self._updating = False
        self._count()

    def put_back(self, items: list) -> bool:
        """Choose again what the program took out (ADR-0093), and have it
        remembered; if that cannot be written, being chosen says the same.
        False, said and nothing written, when a component is not on this page:
        its mod's files may have changed since. The case of a path is not
        looked at: the mods folder may have been lower-cased."""
        here: dict[tuple[str, int | None], QTreeWidgetItem] = {
            (tp2.lower(), number): item for (tp2, number), item in self.items.items()
            if not item.isDisabled()}
        found = [here.get((entry["tp2"].lower(), back_number(entry))) for entry in items]
        missing = [f"{entry['mod']} #{entry['component']}"
                   for entry, item in zip(items, found, strict=True) if item is None]
        if missing:
            qtext.critical(self, "Cannot put it back", (
                f"{', '.join(missing)}: not among the components that can be chosen now. "
                "Choose what you want of the mod on the mods page."))
            return False
        try:
            api.put_back(self.project_dir, items)
        except Exception:
            _LOG.exception("what was put back could not be written down")
        for item in filter(None, found):
            item.setCheckState(0, Qt.CheckState.Checked)
        self._count()
        return True

    def _mod_items(self, key: str, numbers: list[int] | None) -> dict[int, QTreeWidgetItem]:
        """
        The choosable components `numbers` (None: all) of the tp2 an option's key
        names, as the plan names it: `eet` is EET.tp2, not EET_end.tp2 in the same
        folder; a mod's own key only when no tp2 has that key.
        """
        tp2s = [t for m in self.mods for t in m.get("tp2s") or [] if t.get("key") == key]
        if not tp2s:
            mod = next((m for m in self.mods if m["key"] == key), None)
            tp2s = (mod or {}).get("tp2s") or []
            if len(tp2s) != 1:
                return {}               # which of its tp2s is meant is not known
        found: dict[int, QTreeWidgetItem] = {}
        for tp2 in tp2s:
            for number in (sorted(n for name, n in self.items if name == tp2["tp2"])
                           if numbers is None else numbers):
                item = self.items.get((tp2["tp2"], number))
                if item is not None and not item.isDisabled():
                    found.setdefault(number, item)
        return found

    def _can_choose(self, key: str, numbers: list[int]) -> bool:
        return bool(numbers) and set(numbers) <= set(self._mod_items(key, numbers))

    def _whole(self, key: str) -> list[int] | None:
        """What to choose where a rule asks for a mod and names no component:
        its only one, or the first of the mod that finishes another (EET_end,
        ADR-0075); [] when which is the player's to say, None when the list
        does not have it."""
        numbers = sorted(self._mod_items(key, None))
        if not numbers:
            return None
        finishes = any(item.data(0, ROLE)[2].get("finished_by") == key
                       for item in self.items.values())
        return numbers[:1] if finishes or len(numbers) == 1 else []

    def _find(self, key: str) -> None:
        """Show the mod a rule names in the list, whatever hides it now."""
        item = next(iter(self._mod_items(key, None).values()), None)
        if item is None:
            return
        self.search.clear()
        self.filter.setCurrentIndex(0)
        self.categories.setCurrentRow(0)
        self.apply_filter()
        row = item.parent()
        while row.parent() is not None:
            row = row.parent()
        self._kept_once.add(str(row.data(0, ROLE)[1]))      # its language does not hide it
        row.setHidden(False)
        item.parent().setExpanded(True)
        self.tree.setCurrentItem(item.parent())
        self.tree.scrollToItem(item.parent(), QTreeWidget.ScrollHint.PositionAtTop)
        self.tree.setFocus()

    def _component_name(self, key: str, number: int) -> str:
        item = self._mod_items(key, [number]).get(number)
        return str(item.data(0, ROLE)[2]["name"]) if item is not None else ""

    def _called(self, tp2: str) -> str:
        """The name of the mod a chosen tp2 is of; the tp2 where there is none."""
        same = api.same_mod_file(api.split_bg2ee(tp2)[0])
        return next((str(mod.get("name") or mod["key"]) for mod in self.mods
                     for t in mod.get("tp2s") or [] if api.same_mod_file(t["tp2"]) == same), tp2)

    def _mod_name(self, key: str) -> str:
        """The name of the mod whose tp2 a rule's key names."""
        return next((str(mod["name"]) for mod in self.mods for tp2 in mod.get("tp2s") or []
                     if tp2.get("key") == key), "")

    def _choose_in(self, key: str, numbers: list) -> None:
        items = list(self._mod_items(key, numbers).values())
        asked = [item.data(0, ROLE)[1] for item in items]
        asked = [key for key in asked if key[0] in self._fixpack]
        ticked = all(item.checkState(0) == Qt.CheckState.Checked for item in items)
        copy = self._copy               # one of its own, which ticking would drop
        for item in items:
            self._burst.clear()         # one by one, not a row ticked whole (_settle)
            item.setCheckState(0, Qt.CheckState.Checked)
        if asked and copy is not None:
            # the option does not say for which game: both get it
            self._set_copy(sorted(copy) + asked)
        elif asked and ticked and not self.both.isChecked():
            # "install eefixpack" with BG:EE's already ticked asks for BG2:EE's
            self.both.setChecked(True)
        self._count()

    def _decide(self, finding: str, option: str, why: str) -> None:
        def answer(choose: dict, accept: dict) -> None:
            # one answer to a conflict: the new one takes the old one's place
            choose.pop(finding, None)
            accept.pop(finding, None)
            if option:
                choose[finding] = option
            else:
                accept[finding] = why
        self._write_decisions(answer)

    def _undo(self, finding: str) -> None:
        self._write_decisions(lambda choose, accept: (choose.pop(finding, None),
                                                      accept.pop(finding, None)))

    def _forget(self, findings: list) -> None:
        # Only what the current, settled check calls stale: the selection may
        # have changed since the row was shown, or while the question was
        # open, and a decision it names may be live again.
        if self.timer.isActive() or self._checking is not None:
            return                      # the check under way shows the row again if it holds
        stale = set(self.conflicts.get("stale") or []) if \
            self.conflicts.get("rules_checked") else set()
        findings = [finding for finding in findings if finding in stale]
        if not findings:
            return

        def change(choose: dict, accept: dict) -> None:
            for finding in findings:
                choose.pop(finding, None)
                accept.pop(finding, None)
        self._write_decisions(change)

    def _write_decisions(self, change: Callable[[dict, dict], Any]) -> None:
        current = api.load_decisions(self.project_dir)
        if current["problem"]:
            # Never overwrite a file that could not be read: it may hold answers.
            qtext.critical(self, "decisions.json cannot be read",
                                 f"{current['problem']}\n\nFix or remove it first.")
            return
        change(current["choose"], current["accept"])
        try:
            api.save_decisions(self.project_dir, current["choose"], current["accept"])
        except Exception as exc:
            _LOG.exception("shown to the player")
            qtext.critical(self, "Cannot save the decision", str(exc))
            return
        self.check_conflicts()

    def _in_conflict(self) -> set[str]:
        """Keys of the mods the Conflicts tab counts: in a conflict still to
        decide, or that WeiDU will not take."""
        tp2s = {api.split_bg2ee(tp2)[0] for finding in open_findings(self.conflicts)
                for side in (finding["left"], finding.get("right")) if side
                for tp2, _number in side.get("chosen") or []}
        tp2s |= {api.split_bg2ee(tp2)[0] for item in refused_everywhere(self.conflicts or {})
                 for tp2, _number in item["chosen"]}
        return {mod["key"] for mod in self.mods
                if any(t["tp2"] in tp2s for t in mod.get("tp2s") or [])}

    # ---------------------------------------------------------- filtering
    def apply_filter(self, hide: bool = True) -> None:
        """Show the rows the filters keep and hide the others; with `hide`
        False only show (the refresh after a choice made by code: it never
        hides a row under the player, second review of #183)."""
        current = self.categories.currentItem()
        category = current.data(ROLE) if current is not None else None
        words = self.search.text().strip().lower().split()
        mode = self.filter.currentText()
        by_key = {m["key"]: m for m in self.mods}
        in_conflict = self._in_conflict() if mode == "Conflicts only" else set()
        verdicts = self._language_verdicts()
        # once, not per row: it walks every item (5 s with the real catalogue)
        copied = {tp2 for tp2, _number in self._copied()} if mode == "Chosen only" else set()
        found_hidden = 0                    # mods the search finds that a language hides
        for row in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(row)
            mod = by_key.get(item.data(0, ROLE)[1], {})
            text = " ".join([item.text(0), *(item.child(i).text(0)
                                              for i in range(item.childCount()))]).lower()
            visible = not category or category in kinds_of(mod)
            visible = visible and all(word in text for word in words)
            if mode == "Chosen only":
                # ticked here, or asked for BG2:EE alone (ADR-0091)
                visible = visible and (item.checkState(0) != Qt.CheckState.Unchecked or any(
                    t["tp2"] in copied for t in mod.get("tp2s") or ()))
            elif mode == "Conflicts only":
                visible = visible and mod.get("key") in in_conflict
            elif mode == "Updates available":
                visible = visible and bool(mod.get("update_available"))
            elif mode == "Maybe updated":
                visible = visible and bool(mod.get("maybe_updated"))
            elif mode == "Kinds disagree":
                visible = visible and bool(mod.get("kind_disagreement"))
            elif mode == UNKNOWN_FILTER:
                visible = visible and is_unknown(mod)
            elif mode == EET_FILTER:
                visible = visible and bool((mod.get("eet_list") or {}).get("listed"))
            verdict = verdicts.get(str(mod.get("key")))
            if (verdict == "hidden" and str(mod.get("key")) not in self._kept_once
                    and not self.show_all_languages.isChecked()):
                found_hidden += visible and bool(words)
                visible = False
            if hide or visible:
                item.setHidden(not visible)
        self._say_languages(verdicts, found_hidden)

    def _language_verdicts(self) -> dict[str, str]:
        """{mod key: api.language_verdict} for the list shown, a mod with a
        component ticked now being chosen. One chosen once in this list keeps
        its row, unticked or not: rows do not vanish under the player."""
        chosen = {key for key, item in self._top_items().items()
                  if item.checkState(0) != Qt.CheckState.Unchecked}
        self._kept_once |= chosen
        return {mod["key"]: api.language_verdict(
                    mod.get("languages") or [], self.preference,
                    text_free=bool(mod.get("text_free")),
                    any_language=bool(mod.get("any_language")),
                    chosen=mod["key"] in chosen, key=mod["key"])
                for mod in self.mods}

    def hidden_by_language(self) -> list[str]:
        """The mods the project's languages hide from the list, by name."""
        verdicts = self._language_verdicts()
        return sorted(str(mod.get("name") or mod["key"]) for mod in self.mods
                      if verdicts.get(mod["key"]) == "hidden"
                      and mod["key"] not in self._kept_once)

    def _top_items(self) -> dict[str, QTreeWidgetItem]:
        out = {}
        for row in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(row)
            role = item.data(0, ROLE)
            if role and role[0] == "mod":
                out[role[1]] = item
        return out

    def _say_languages(self, verdicts: dict[str, str], found_hidden: int = 0) -> None:
        """Which preference is applied, how many mods it hides, and the chosen
        ones shown although they offer none of it - five named, the rest
        counted and in the tooltip (review of #183)."""
        if not self.mods:                   # nothing loaded: nothing to say
            self.languages_note.setText("")
            self.languages_note.setToolTip("")
            self.show_all_languages.setEnabled(False)
            return
        if not self.preference:
            self.languages_note.setText(
                "No language preference: every mod is shown (the first page sets one).")
            self.languages_note.setToolTip("")
            self.show_all_languages.setText("Show them")
            self.show_all_languages.setEnabled(False)
            return
        names = ", ".join(_language_name(code) for code in self.preference)
        hidden = sum(1 for key, v in verdicts.items()
                     if v == "hidden" and key not in self._kept_once)
        kept = [m.get("name") or m["key"] for m in self.mods
                if verdicts.get(m["key"]) == "kept"]
        text = (f"Languages: {names} (the project's preference). "
                f"{hidden} mod{'s' if hidden != 1 else ''} offering none of them "
                f"{'are' if hidden != 1 else 'is'} "
                f"{'shown' if self.show_all_languages.isChecked() else 'hidden'}.")
        if kept:
            named = ", ".join(kept[:KEPT_NAMED])
            if len(kept) > KEPT_NAMED:
                named += f" and {len(kept) - KEPT_NAMED} more"
            text += (" Shown although they offer none of them, because they are "
                     f"chosen: {named}.")
        if found_hidden:
            text += (f" {found_hidden} mod{' matching the search is' if found_hidden == 1 else 's matching the search are'}"
                     " hidden for its languages.")
        self.languages_note.setText(text)
        if kept:
            self.languages_note.setToolTip(qtext.plain_tip("\n".join(kept)))
        else:
            self.languages_note.setToolTip("")
        self.show_all_languages.setText(f"Show them ({hidden})")
        self.show_all_languages.setEnabled(bool(hidden))

    def _show(self, item: QTreeWidgetItem | None) -> None:
        if item is None:
            return
        while item.parent() is not None:
            item = item.parent()
        mod = next((m for m in self.mods if m["key"] == item.data(0, ROLE)[1]), None)
        if mod is None:
            return
        self.look.game = self.game
        self.look.show_mod(mod)
        e = html.escape                       # every value here is catalogue text
        lines = [f"<h3>{e(str(mod.get('name') or mod['key']))}</h3>",
                 f"<b>Games:</b> {e(', '.join(mod.get('games') or []) or 'not stated')}",
                 f"<b>Kind:</b> {e(_said(mod) or ', '.join(mod.get('categories') or []) or '-')}"]
        if mod.get("kind_disagreement"):
            lines.append("<b>The sources disagree on its kind:</b> each is shown, "
                         "none is chosen for you.")
        if mod.get("install_category"):
            tags = ", ".join(mod.get("tags") or [])
            lines.append(f"<b>krion64 install category:</b> {e(mod['install_category'])}"
                         + (f" (tags: {e(tags)})" if tags else ""))
        lines.append(f"<b>Status:</b> {e(', '.join(mod.get('status') or []) or '-')}")
        latest = mod.get("latest") or {}
        if latest:
            lines.append(f"<b>Newest version:</b> {e(str(latest.get('version')))} "
                         f"({e(str(latest.get('origin')))}, "
                         f"{e(str(latest.get('date') or 'no date'))})")
        if mod.get("last_update"):
            lines.append(f"<b>lcc-docs last update:</b> {e(str(mod['last_update']))}")
        if mod.get("maybe_updated"):
            page = str(mod.get("page") or "")
            # an https page is a link; any other address is shown, not followed
            link = (f' - <a href="{e(page, quote=True)}">{e(page)}</a>'
                    if page.startswith("https://") else f" - {e(page)}" if page else "")
            lines.append(f"<b>Maybe updated:</b> lcc-docs lists a change on "
                         f"{e(str(mod.get('last_update')))}, after your copy was fetched "
                         f"on {e(str(mod.get('fetched')))}. A date, not a version: the "
                         f"page may only have been edited{link}")
        lines += _eet_lines(mod)
        lines += _krion_lines(mod)
        lines += [f"<b>Warning:</b> {e(str(text))}" for text in mod.get("advisories") or []]
        lines += _disputed_lines(mod)
        lines += [f"<b>Cannot be chosen:</b> {e(t['refused'])}"
                  for t in mod.get("tp2s") or [] if t.get("refused")]
        if any(t["origin"] == "krion64" for t in mod.get("tp2s") or []):
            lines.append(f"<i>{KRION_NOTE}</i>")
        if any(t["origin"] == "bws-ng" for t in mod.get("tp2s") or []):
            lines.append(f"<i>{BWS_NOTE}</i>")
        self.details.setHtml("<br>".join(lines))
