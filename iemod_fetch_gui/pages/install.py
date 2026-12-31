"""
Phase 5 - installation (GUI-AUDIT M4 item 22c, ADR-0045, ADR-0046).

Three steps, each the player's:

1. The programs. mod_installer and WeiDU, found as api.find_tools finds them
   (the player's file, the bundle's, PATH, a WeiDU downloaded here before);
   what is wrong with one is said in its own words. A program can be chosen
   by hand; WeiDU can be downloaded, after a confirmation that names what is
   fetched, from where, and under which licence.
2. A backup of every game folder the install changes (ADR-0042): one made
   here, or one there already. Without it nothing installs.
3. The install. After a last confirmation, the order the order page shows is
   written as the planned logs (api.write_install_plan) and mod_installer
   runs over them (api.start_install): its output is shown as it comes, a
   question no recorded answer covers is asked here, and Cancel stops it and
   everything it started. Nothing is undone by itself: the backup is how to
   start again.

Every slow step runs in a worker thread; what it says reaches the page
through a queued signal.
"""
import logging
import os
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from iemod_fetch import api
from iemod_fetch_gui import room
from iemod_fetch_gui import text as qtext
from iemod_fetch_gui.scroll import SteadyScrollArea

from .conflicts import back_number, refused_text, taken_out_text
from .mods import LIST_THEM, _in_thread, show_absent
from .order import RED

TOOLS = (("mod_installer", "mod_installer"), ("weidu", "WeiDU"))
PROGRESS_EVERY_S = 0.1
RESTORE = "Restore a backup..."                 # the button the messages name
LEFT_OUT_SHOWN = 5                              # above all the rest: the button lists all
OUTPUT_HEIGHT = 110                             # pixels, the least of mod_installer's output
AGAIN_MS = 3000               # an installation at work that is not this page's: looked at again
MAX_SHOWN = 10                                  # order breaks named in the confirmation

_LOG = logging.getLogger("iemod_fetch.page")


def _plan(game: str, chosen: list, labels: dict, folder: str,
          hidden: list | None = None) -> dict:
    """The real plan writer: the order page's planner, written to the project."""
    return api.write_install_plan(game, chosen, labels, folder=folder, fetch_metadata=True,
                                  hidden=hidden)


def _mods_dir(folder: str) -> str:
    return api.project_settings(folder).target


@dataclass
class Services:
    """What the page calls: the api, or a test's stand-ins."""
    find: Callable[..., dict] = api.find_tools
    pin: Callable[[str], Any] = api.tool_download
    download: Callable[..., Any] = api.download_tool
    backups: Callable[[str], list] = api.list_backups
    backup: Callable[..., str] = api.backup_game
    backup_mods: Callable[[str], dict] = api.backup_mods
    half_restored: Callable[[list], list] = api.half_restored  # ADR-0078
    backups_note: Callable[[list], str] = api.backups_note     # a Flatpak (ADR-0042)
    plan: Callable[..., dict] = _plan
    games: Callable[[str], dict] = api.install_games
    mods_dir: Callable[[str], str] = _mods_dir
    restore_plan: Callable[[str, str], dict] = api.plan_restore
    progress: Callable[[str, dict], dict] = api.install_progress
    known_issues: Callable[..., list] = api.install_known_issues
    patch_breaks: Callable[..., dict] = api.install_patch_breaks      # ADR-0087
    unseen: Callable[[], str | None] = api.games_unseen   # a sandbox (ADR-0063)
    # the mods lower-cased for mod_installer on Linux (ADR-0022)
    not_lowercase: Callable[[str], list] = api.mods_not_lowercase
    lowercase: Callable[[str], list] = api.lowercase_mods
    launch: Callable[[str], list] = api.install_launch_advice
    readiness: Callable[..., list] = api.install_readiness
    texts: Callable[..., dict] = api.game_texts           # ADR-0100
    preset_notes: Callable[..., list] = api.install_preset_notes     # ADR-0095
    start: Callable[..., Any] = api.start_install
    # which components WeiDU would refuse, or stop at, by the mods' files (ADR-0092)
    refusals: Callable[..., dict] = api.selection_refusals
    keep_unfit: Callable[[str, list], None] = api.keep_unfit        # ADR-0093
    # the phase-5 questionnaire (ADR-0049)
    questions: Callable[[str, str], dict] = api.install_questions
    load_answers: Callable[[str], dict] = api.load_install_answers
    save_answers: Callable[..., Any] = api.save_install_answers
    outdated_answers: Callable[[str, list], dict] = api.outdated_answers
    write_answers: Callable[..., dict] = api.write_install_answers
    # the diagnostic zip (ADR-0073)
    diagnostics: Callable[..., dict] = api.write_diagnostics
    has_diagnostics: Callable[[str], bool] = api.has_diagnostics
    timing: dict = field(default_factory=dict)    # start_install's quiet_s, grace_s...


def _size(count: int) -> str:
    value = float(count)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:,.0f} {unit}" if unit == "B" else f"{value:,.1f} {unit}"
        value /= 1024
    return ""                                   # not reached


class _Bridge(QObject):
    """Carries a message from a worker thread to the page's own thread."""
    line = Signal(str)
    status = Signal(str)
    question = Signal(object)
    progress = Signal(dict)


class _Question:
    """A question from the install's thread, answered on the page's."""

    def __init__(self, text: str, batch: tuple = ()) -> None:
        self.text, self.batch = text, batch
        self.answer: str | None = None
        self.ready = threading.Event()

    def give(self, answer: str | None) -> None:
        self.answer = answer
        self.ready.set()


def _before_mods(backup: dict, listed: list, mods_in: Callable[[str], dict]) -> dict:
    """Of `backup`, the newest of `listed`: "holds", what mods it has already,
    in words, "" for none, and "traces", the files of them; "clean": the newest
    of all with none, or None. By what each holds: a time says nothing of an
    install made in two goes."""
    traces: dict[str, list] = {}

    def holds(one: dict) -> str:
        try:
            found = mods_in(one["path"])
            traces[one["path"]] = found["traces"]
        except Exception:                           # unreadable: not to be relied on
            _LOG.exception("shown to the player")
            return "cannot be read"
        if found["components"]:
            return f"already holds {found['components']} component(s)"
        return "already holds what mods leave in a game" if found["traces"] else ""
    said = holds(backup)
    clean = backup if not said else next(
        (b for b in listed if b["path"] != backup["path"] and not holds(b)), None)
    return {"holds": said, "clean": clean, "traces": traces.get(backup["path"], [])}


def _despite(issues: list, unfit: list) -> str:
    """The known issues in a line, for where the question's text scrolls: what
    cannot run by name (ADR-0093), else how many. Short: with a large font on
    a small screen it takes the room of the question."""
    if not unfit:
        return f"{len(issues)} known issue(s), listed above." if issues else ""
    named = ", ".join(f"{item['mod']} #{item['component']}" for item in unfit[:2])
    more = f" and {len(unfit) - 2} more" if len(unfit) > 2 else ""
    return f"{named}{more} will not work on patch {unfit[0]['patch']}."


class InstallPage(QWidget):
    completeChanged = Signal(bool)
    finished = Signal()                         # a backup, download or install ended
    restoreWanted = Signal()                    # "Restore a backup...": the window's
    overWanted = Signal()                       # "Start over...": the window's too
    forgetWanted = Signal()                     # what no plan has, out of the selection
    endWanted = Signal()                        # add EET_end to the selection: the window's
    removeWanted = Signal(list)                 # [[tp2, number]] to untick: the window's
    takeOutWanted = Signal(list)                # what cannot run on the patch: the window's
    putBackWanted = Signal(list)                # what was taken out so, chosen again

    def __init__(self, project_dir: str, services: Services | None = None) -> None:
        super().__init__()
        self.project_dir = project_dir
        self.services = services or Services()
        self.wanted: tuple[str, list, dict] | None = None
        self.hidden: list | None = None
        self.given: dict[str, str | None] = {tool: None for tool, _name in TOOLS}
        self.found: dict[str, Any] = {}
        self.games: dict[str, str] = {}
        self.backed_up: dict[str, str] = {}     # game folder -> the backup to go back to
        self._backups_of: dict[str, list] = {}  # -> all of that folder, newest first
        self._held: dict[str, dict] = {}        # a backup's path -> what mods it has (_before_mods)
        self.restored: dict[str, str] = {}      # -> the one it was brought back to here
        self._again = QTimer(self)            # while an install that is not this page's goes on
        self._again.setSingleShot(True)
        self._again.setInterval(AGAIN_MS)
        self._again.timeout.connect(self._look_again)
        self.progress: dict = {"state": "fresh"}    # how far an earlier install went
        self.outcome: Any = None
        self.last_error: str | None = None      # what stopped an install, for the report
        self._reporting = False
        # the components a Cancel stopped inside: said again when resuming, a
        # net under the uninstall-record check (review of #89)
        self.cancelled_in: str | None = None
        self._running_batch: str | None = None
        self._thread: QThread | None = None
        self._cancel = threading.Event()
        self._why = ""                   # why the install is cancelled, for its record
        self._in_install = False         # the thread running is mod_installer's
        self._install: Any = None
        self._asking: _Question | None = None
        self._shown: dict | None = None       # the question's parts (ADR-0077)
        self._plan_written: dict | None = None
        self._installing: dict | None = None
        self._kept: dict = {}             # the questionnaire's answers, for start()
        self._checking: QThread | None = None
        self._check_round = 0
        self._last = 0.0
        self._bridge = _Bridge()
        self._bridge.line.connect(self._append)
        self._bridge.status.connect(self._say)
        self._bridge.question.connect(self._ask)

        # 0. what WeiDU will leave out, above all the rest
        self._judging: QThread | None = None
        self._hand_later = False                    # what cannot run, found while busy
        self._despite = ""                          # said in sight with the question
        self._asking_first = False                  # the questions before an install are open
        self._judge_round = 0
        self._heads: dict[str, QLabel] = {}
        self.refusals: dict = {}
        self.refused_note = _plain("")
        self.stops_box, self.stops_text, self.remove_stops = self._warning_box(
            "The install will stop", "stops")
        self.end_box, self.end_text, self.add_eet_end = self._warning_box(
            "The merged game will not be finished", "end", self.endWanted.emit)
        self.add_eet_end.setText("Add EET_end")
        self.absent: list[str] = []             # chosen, and in no plan
        self.absent_box, self.absent_text, self.forget_absent = self._warning_box(
            "Some of what was chosen will not be installed", "absent", self.forgetWanted.emit)
        self.forget_absent.setText("Forget them")
        self.list_absent = QPushButton(LIST_THEM)
        self.list_absent.clicked.connect(lambda: show_absent(self, self.absent))
        self.absent_box.layout().addWidget(self.list_absent)
        self.refused_box, self.refused_text, self.remove_refused = self._warning_box(
            "WeiDU will leave these out", "refused")
        self.advised_box, self.advised_text, self.remove_advised = self._warning_box(
            "Not meant for this install", "advised")
        self.unknown_box, self.unknown_text, self.list_unknown = self._warning_box(
            "WeiDU decides when it gets there", "not_known")
        self.unfit_box, self.unfit_text, self.remove_unfit = self._warning_box(
            "Will not work on the game's patch", "unfit")
        # what the program took out by itself, each with its way back (ADR-0093)
        self.out_box, self.out_rows = QGroupBox(), QVBoxLayout()
        self.out_box.setAccessibleName("Taken out by the program")
        self.out_box.setLayout(self.out_rows)
        self.out_box.hide()
        self.out_buttons: list[QPushButton] = []

        # 1. the programs
        self.tool_state: dict[str, QLabel] = {}
        self.choose: dict[str, QPushButton] = {}
        tools = QGridLayout()
        for row, (tool, name) in enumerate(TOOLS):
            state = _plain("")
            choose = QPushButton("Choose...")
            choose.setAccessibleName(f"Choose {name}")
            choose.clicked.connect(lambda _checked=False, t=tool: self._choose(t))
            self.tool_state[tool], self.choose[tool] = state, choose
            tools.addWidget(QLabel(f"<b>{name}</b>"), row, 0)
            tools.addWidget(state, row, 1)
            tools.addWidget(choose, row, 2)
        self.download_weidu = QPushButton("Download WeiDU...")
        self.download_weidu.clicked.connect(self.offer_weidu)
        tools.addWidget(self.download_weidu, 1, 3)
        tools.setColumnStretch(1, 1)
        programs = QGroupBox("1. The programs")
        programs.setLayout(tools)

        # 2. the backups
        self.backup_rows = QGridLayout()
        self.backup_rows.setColumnStretch(1, 1)
        self.backup_state: dict[str, QLabel] = {}
        self.backup_button: dict[str, QPushButton] = {}
        self.backups_note = _plain("")
        backups = QGroupBox("2. A backup of each game folder")
        kept = QVBoxLayout(backups)
        kept.addLayout(self.backup_rows)
        kept.addWidget(self.backups_note)
        self.restore_button = QPushButton(RESTORE)
        self.restore_button.setToolTip("Bring the game folders back to a backup: shows what "
                                       "changes first, and deletes nothing")
        self.restore_button.clicked.connect(self.restoreWanted)
        restoring = QHBoxLayout()
        restoring.addStretch(1)
        restoring.addWidget(self.restore_button)
        self.over_button = QPushButton("Start over...")
        self.over_button.setToolTip("A new installation in this project: shows what stays and "
                                    "what is moved aside first, and deletes nothing")
        self.over_button.clicked.connect(self.overWanted)
        restoring.addWidget(self.over_button)
        kept.addLayout(restoring)

        # 3. the install
        self.install_button = QPushButton("Install")
        self.cancel_button = QPushButton("Cancel")
        self.report_button = QPushButton("Save diagnostic report...")
        self.report_button.setToolTip("A zip to attach to a bug report, your names and "
                                      "folders replaced; nothing is sent")
        self.report_button.clicked.connect(self.save_report)
        self.install_button.clicked.connect(self.install)
        self.cancel_button.clicked.connect(self.stop)
        self.summary = _plain("")
        self.needs = _plain("")
        self.resume_state = _plain("")
        self.report_state = _plain("")         # beside what the install came to, not over it
        self.report_busy = QProgressBar()      # the report: how long is not known
        self.report_busy.setRange(0, 0)
        self.report_busy.setAccessibleName("Writing the diagnostic report")
        self.report_busy.hide()
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.output.setAccessibleName("mod_installer's output")
        self.output.setMaximumBlockCount(20000)
        self.output.setMinimumHeight(OUTPUT_HEIGHT)      # it takes the room there is
        self.output.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        buttons = QHBoxLayout()
        buttons.addWidget(self.install_button)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)
        buttons.addWidget(self.report_button)
        run = QVBoxLayout()
        run.addLayout(buttons)
        run.addWidget(self.report_busy)
        run.addWidget(self.resume_state)
        run.addWidget(self.needs)
        run.addWidget(self.summary)
        run.addWidget(self.report_state)
        run.addWidget(self.output, 1)
        installing = QGroupBox("3. The install")
        installing.setLayout(run)

        # the window scrolls the page as a whole: in a small one what is wrong
        # stays at the top at its full height, with its button (review of 2108050)
        self.view: SteadyScrollArea | None = None       # the window's, once in it
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h2>5. Installation</h2>"))
        for box in (self.end_box, self.absent_box, *self._boxes()):
            layout.addWidget(box)
        layout.addWidget(self.refused_note)
        layout.addWidget(_plain(
            "mod_installer installs the order planned on the order page, with WeiDU, "
            "into the game folders. It changes them: a backup of each comes first, "
            "and is how to start again if anything goes wrong."))
        layout.addWidget(programs)
        layout.addWidget(backups)
        layout.addWidget(installing, 1)
        self._buttons()

    def _boxes(self) -> tuple[QGroupBox, ...]:
        return (self.stops_box, self.out_box, self.unfit_box, self.refused_box, self.advised_box,
                self.unknown_box)

    def _warning_box(self, title: str, which: str, act: Callable[[], None] | None = None
                     ) -> tuple[QGroupBox, QLabel, QPushButton]:
        """A box of components with the reason of each and a button to take
        them out of the selection, or to do `act`; hidden until there are any."""
        text, button = _plain(""), QPushButton("")
        warns = which != "not_known"             # those are no fault, only not known yet
        head = _plain(f"Warning: {title}" if warns else title)
        head.setStyleSheet((f"color: {RED.name()}; " if warns else "") + "font-weight: bold")
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        button.clicked.connect(lambda: act() if act else self._remove(which) if warns
                               else self._list(which))
        box = QGroupBox()
        box.setAccessibleName(title)
        inside = QVBoxLayout(box)
        inside.addWidget(head)
        self._heads[which] = head
        inside.addWidget(text)
        row = QHBoxLayout()
        row.addWidget(button)
        row.addStretch(1)
        inside.addLayout(row)
        box.hide()
        return box, text, button

    # ------------------------------------------------------------ entering
    def prepare(self, game: str, chosen: list, labels: dict,
                hidden: list | None = None, absent: Sequence[str] = ()) -> None:
        """Entered with the selection to install: what it needs, looked at again.
        `absent` names what is in it and today's list of mods does not have."""
        if self.running():
            return
        self.wanted = (game, list(chosen), dict(labels))
        self.hidden = hidden                 # by the languages, for the plan's why.txt
        missing = api.install_unfinished(chosen)            # EET's core without its end
        self.end_text.setText(missing or "")
        self.end_box.setVisible(missing is not None)
        self.tell_absent(absent)
        self.refresh()
        self._judge()

    def tell_absent(self, names: Sequence[str]) -> None:
        self.absent = list(names)
        self.absent_text.setText("" if not names else _absent_text(self.absent, MAX_SHOWN))
        self.absent_box.setVisible(bool(names))
        self.list_absent.setVisible(len(names) > MAX_SHOWN)

    def absent_details(self) -> str:
        return "" if not self.absent else (
            "Chosen, and not going to be installed:\n" + "\n".join(self.absent))

    def _judge(self) -> None:
        """Which of the components WeiDU will leave out: planned and read on a
        thread, and shown above all when there are any (ADR-0092)."""
        self._judge_round += 1
        round_, services, folder = self._judge_round, self.services, self.project_dir
        game, chosen, labels = self.wanted or ("", [], {})
        self.refusals, self._hand_later = {}, False
        for box in self._boxes():
            box.hide()
        self.refused_note.show()
        self.refused_note.setText("Checking which components WeiDU will accept...")

        def done(found: dict) -> None:
            if round_ == self._judge_round:
                self._judging = None
                self._show_refusals(found)
                self._hand_over(found)

        def failed(message: str) -> None:
            if round_ == self._judge_round:
                self._judging = None
                self.refused_note.setText("Which components WeiDU will accept could not be "
                                          f"checked: {message}")
        self._judging = _in_thread(lambda: services.refusals(game, chosen, labels, folder),
                                   done, failed, lambda: None, owner=self)

    def _hand_over(self, found: dict) -> None:
        """What cannot run on the game's patch goes to the window, to be taken
        out: not what the player put back, nor what the game has already, nor
        anything when it could not be remembered (ADR-0093)."""
        new = [item for item in found.get("unfit") or [] if not item.get("kept")]
        held = self._in_the_games(new)
        new = [item for item in new if item not in held and item["chosen"]]
        self._hand_later = (bool(new) and not found.get("notes_problem")
                            and (self.running() or self._asking_first))
        if self._hand_later:
            self._show_refusals(found)              # said so; _finished comes back here
        elif new and not found.get("notes_problem"):
            self.takeOutWanted.emit(new)

    def not_taken_out(self, why: str) -> None:
        """The window could not write down what it would take out: it stays."""
        self._show_refusals({**self.refusals, "notes_problem": why})

    def _show_taken_out(self, items: list) -> None:
        while self.out_rows.count():
            row = self.out_rows.takeAt(0).widget()
            if row is not None:
                row.hide()
                row.deleteLater()
        self.out_buttons = []
        head = _plain(f"Taken out of the selection by the program: {len(items)} component(s)")
        head.setStyleSheet(f"color: {RED.name()}; font-weight: bold")
        self.out_rows.addWidget(head)
        for item in items:
            row = QWidget()
            inside = QHBoxLayout(row)
            inside.setContentsMargins(0, 0, 0, 0)
            inside.addWidget(_plain(taken_out_text(item)), 1)
            self.out_rows.addWidget(row)
            if back_number(item) is None:
                continue
            button = QPushButton("Put back")
            button.setAccessibleName(f"Put back {item['mod']} #{back_number(item)}")
            button.setEnabled(not self.running())
            button.clicked.connect(lambda _c=False, i=item: self.running()
                                   or self.putBackWanted.emit([i]))
            inside.addWidget(button)
            self.out_buttons.append(button)
        self.out_box.setVisible(bool(items))

    def _show_refusals(self, found: dict) -> None:
        self.refusals = found
        self._show_taken_out(found.get("taken_out") or [])
        unfit, problem = found.get("unfit") or [], found.get("notes_problem")
        stops, refused = found.get("stops") or [], found.get("refused") or []
        advised, unknown = found.get("advised") or [], found.get("not_known") or []
        # EET's own check, or a number the mod does not have: it may be both
        self._heads["stops"].setText("Warning: " + _stop_title(stops))
        for which, items, box, text, button, what in (
                ("stops", stops, self.stops_box, self.stops_text, self.remove_stops, _STOPS_TEXT),
                ("refused", refused, self.refused_box, self.refused_text, self.remove_refused,
                 (f"WeiDU will leave out {len(refused)} of the components you chose. The install "
                 "goes on without them, and does not stop for it:")),
                ("advised", advised, self.advised_box, self.advised_text, self.remove_advised,
                 ("The mod's author does not offer these with what you chose. WeiDU tries them "
                 "all the same: they may fail, and stop the install, or spoil something:")),
                ("unfit", unfit, self.unfit_box, self.unfit_text, self.remove_unfit,
                 self._why_unfit_stay(unfit, problem)),
                ("not_known", unknown, self.unknown_box, self.unknown_text, self.list_unknown,
                 (f"{len(unknown)} of the others ask for something this program cannot see from "
                 "here. If it is not there, WeiDU leaves them out:"))):
            lines = [f"  - {refused_text(item)}" for item in items[:LEFT_OUT_SHOWN]]
            if len(items) > LEFT_OUT_SHOWN:
                lines.append(f"  ... and {len(items) - LEFT_OUT_SHOWN} more (the button lists them)")
            held = [] if which == "not_known" else self._in_the_games(items)
            if held:
                lines.append(f"{len(held)} of these {'is' if len(held) == 1 else 'are'} in the game "
                             f"already: only \"{RESTORE}\" takes that back. Out of the plan alone, "
                             "the game would not match it, and an install could not resume.")
            text.setText("\n".join([what, *lines]))
            free = len(items) - len(held)
            button.setText(f"Remove these {free} components..." if free != 1
                           else "Remove this component...")
            button.setVisible(bool(free))
            box.setVisible(bool(items))
        self.list_unknown.setText(f"List all {len(unknown)}...")
        self.list_unknown.setVisible(len(unknown) > LEFT_OUT_SHOWN)
        said = [_not_checked_text(found)]
        if found.get("checked") and not refused and not stops:
            said.insert(0, f"Nothing refused among the {found['checked']} components that could "
                        "be checked: their requirements, games and conditions, not what a mod "
                        "does once it runs.")
        self.refused_note.setText(" ".join(filter(None, said)))
        self.refused_note.setVisible(bool(self.refused_note.text()))

    def _why_unfit_stay(self, items: list, problem: str | None) -> str:
        """Why what cannot run on the patch is still in the selection."""
        held = self._in_the_games(items)
        why = []
        if any(item.get("kept") for item in items):
            why.append("you put them back, chose them again or installed with them")
        if held:
            why.append("the game has them already")
        if problem:
            why.append(f"it could not write down that it takes them out ({problem})")
        elif self._hand_later and any(not item.get("kept") and item not in held
                                      for item in items):
            why.append("something is running: they are taken out when it ends")
        return ("This program takes such components out by itself"
                + (f". These stay because {'; or '.join(why)}:" if why else ":"))

    def _in_the_games(self, items: list) -> list:
        """Those of `items` that an install, ended or not, has put in already:
        out of the plan alone, the game would no longer match it."""
        there = {(phase["log"], *pair) for phase in self.progress.get("phases") or []
                 for pair in phase.get("in") or []}
        return [item for item in items
                if (item.get("log"), item.get("key"), item["component"]) in there]

    def _list(self, which: str) -> None:
        items = self.refusals.get(which) or []
        qtext.information_with_details(
            self, "WeiDU decides when it gets there",
            f"{len(items)} component(s) ask for a file or a variable that this program cannot "
            "see from here. Show Details... lists each.", "\n".join(map(refused_text, items)))

    def _remove(self, which: str) -> None:
        items = self.refusals.get(which) or []
        held = self._in_the_games(items)
        items = [item for item in items if item not in held]
        pairs = [pair for item in items for pair in item["chosen"]]
        if not pairs or self.running():
            return
        then = (self.refusals.get("then_refused") or {}).get(which) or []
        details = list(map(refused_text, items))
        if then:
            details += ["", "Left without what they need:", *map(refused_text, then)]
        if self.confirm("Remove from the selection", (
                f"Untick {len(pairs)} component(s) in the selection? Their mods stay "
                "downloaded, and they can be chosen again on the mods page."
                + (f"\n\n{len(then)} other component(s) need them, and WeiDU will leave those "
                   "out: Show Details... lists them." if then else "")),
                "\n".join(details)):
            self.removeWanted.emit(pairs)

    def refresh(self) -> None:
        self._refresh_tools()
        self._refresh_backups()
        self._refresh_progress()
        self._buttons()

    def programs(self) -> dict[str, str]:
        """Where WeiDU and mod_installer are, as far as this page knows."""
        out = {}
        for tool, name in TOOLS:
            found = self.found.get(tool)
            path = self.given[tool] or (found.path if found else None)
            if path:
                out[name] = path
        return out

    def after_restore(self, backups: dict[str, str]) -> None:
        """The games were brought back to these backups: an install starts from
        the beginning, and what the last one said no longer holds."""
        self.restored.update(backups)
        self.outcome = self.last_error = self.cancelled_in = self._running_batch = None
        self.output.clear()
        whole = set(filter(None, self.services.games(self.project_dir).values())) <= set(backups)
        self._say(("Restored: the game folders are as they were in the backup." if whole else
                   f"Restored: {', '.join(backups)} - as in the backup; no other game folder.")
                  + (" Install starts from the beginning." if whole and self.wanted is not None
                     else ""))
        if self.wanted is not None:
            self.refresh()
        self.completeChanged.emit(self.is_complete())

    def plan_dir(self) -> str:
        return os.path.join(self.project_dir, api.INSTALL_PLAN_DIR)

    def _refresh_progress(self) -> None:
        """How far the last install went (item 23): the games' WeiDU.logs
        against the plan last written here."""
        try:
            self.progress = (self.services.progress(self.plan_dir(), self.games)
                             if self.games else {"state": "fresh"})
        except Exception as exc:          # an unreadable log: said, not a crash
            _LOG.exception("shown to the player")
            self.progress = {"state": "mismatch", "problem": str(exc)}
        self.resume_state.setText(_progress_text(self.progress))
        if self.progress.get("state") == "working":
            self._again.start()
        if self.refusals:                 # which of them the games have by now
            self._show_refusals(self.refusals)

    def _look_again(self) -> None:
        if self.running() or self.progress.get("state") != "working":
            return
        self._refresh_progress()
        if self.progress.get("state") != "working":        # over: the games are other than they were
            self._refresh_backups()
        self._buttons()

    def _refresh_tools(self) -> None:
        self.found = self.services.find(self.given["mod_installer"], self.given["weidu"])
        for tool, _name in TOOLS:
            found = self.found[tool]
            if found.ok:
                text = f"{found.path} - version {found.version} ({found.source})"
                if found.note:
                    text += f"\n{found.note}"
            else:
                text = found.problem or "not found"
            self.tool_state[tool].setText(text)
        weidu = self.found["weidu"]
        self.download_weidu.setVisible(not weidu.ok and self.services.pin("weidu") is not None)

    def _refresh_backups(self) -> None:
        try:
            self.games = self.services.games(self.project_dir)
        except Exception as exc:          # no game chosen: said, not a crash
            _LOG.exception("shown to the player")
            self.games = {}
            self._say(str(exc))
        while self.backup_rows.count():
            item = self.backup_rows.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        self.backup_state.clear()
        self.backup_button.clear()
        self.backed_up.clear()
        note = self.services.backups_note([f for f in self.games.values() if f])
        self.backups_note.setText(note)
        self.backups_note.setVisible(bool(note))
        for row, (name, folder) in enumerate(self.games.items()):
            state = _plain(f"{folder}\n" + ("reading its backups..." if folder else "no backup yet"))
            button = QPushButton("Back up now")
            button.setAccessibleName(f"Back up {name}")
            button.clicked.connect(lambda _checked=False, f=folder: self.back_up(f))
            self.backup_state[folder], self.backup_button[folder] = state, button
            self.backup_rows.addWidget(QLabel(f"<b>{name}</b>"), row, 0)
            self.backup_rows.addWidget(state, row, 1)
            self.backup_rows.addWidget(button, row, 2)
        self._list_backups()

    def _list_backups(self) -> None:
        """Each backup has a list of every file of its game, read whole: 12 of
        a game of 40,000 files held the window for 0.4 to 0.9 s, so on a thread.
        Until they are shown and checked, no backup counts."""
        self._check_round += 1
        self._checking = None                     # of the round before: not waited for
        round_, backups, folders = self._check_round, self.services.backups, list(self.games.values())
        if not any(folders):
            return

        def read() -> dict[str, Any]:
            out: dict[str, Any] = {}
            for folder in filter(None, folders):
                try:
                    out[folder] = backups(folder)
                except Exception as exc:          # an unreadable backups folder
                    _LOG.exception("shown to the player")
                    out[folder] = exc
            return out

        def done(listed: dict[str, Any]) -> None:
            if round_ != self._check_round:
                return
            self._checking = None
            to_check = {folder: newest for folder, found in listed.items()
                        if (newest := self._show_backup(folder, found)) is not None}
            if to_check:
                self._check_backups(to_check)
            self._buttons()

        def failed(_message: str) -> None:
            if round_ == self._check_round:
                self._checking = None
                self._buttons()

        self._checking = _in_thread(read, done, failed, lambda: None, owner=self)

    def _show_backup(self, folder: str, listed: list[dict] | Exception) -> dict | None:
        """The newest backup of this very folder, said; None when there is none."""
        if isinstance(listed, Exception):
            self.backup_state[folder].setText(f"{folder}: {listed}")
            return None
        # only a backup of this very folder counts (review of #87): the
        # backups folder may hold another's, e.g. a game folder moved
        found = [b for b in listed if _same(b.get("game_dir", folder), folder)]
        if listed and not found:
            self.backup_state[folder].setText(
                f"{folder}\nthe backups in {os.path.dirname(listed[0]['path'])} are of another folder "
                f"({listed[0].get('game_dir')}): they do not count")
            return None
        if not found:
            self.backup_state[folder].setText(f"{folder}\nno backup yet")
            return None
        cut = next((b for b in found if b.get("interrupted")), None)
        if cut is not None:                 # neither as it was nor as it was then
            self.backup_state[folder].setText(
                f"{folder}\na restore of the backup of {cut['created']} stopped half-way: "
                f"finish it with \"{RESTORE}\" before installing")
            return None
        # the one it was just brought back to, though a later one may be there
        newest = next((b for b in found if b["path"] == self.restored.get(folder)), found[0])
        self._backups_of[folder] = found
        self.backup_state[folder].setText(
            f"{folder}\nbacked up {newest['created']}: {newest['path']} - checking that "
            f"the game is still as it was then...")
        return dict(newest)

    def _check_backups(self, newest: dict[str, dict]) -> None:
        """
        A backup counts only if restoring it would change nothing: the game is
        as it was when it was made (review of #87). plan_restore hashes the
        game's files against it, so it runs in a thread of its own.
        """
        self._check_round += 1
        round_, restore_plan = self._check_round, self.services.restore_plan
        listed, mods_in = {f: list(self._backups_of.get(f, [])) for f in newest}, self.services.backup_mods

        def check() -> dict:
            out: dict = {}
            for folder, backup in newest.items():
                try:
                    out[folder] = restore_plan(backup["path"], folder)
                    out[folder] = {**out[folder], **_before_mods(backup, listed[folder], mods_in)}
                except Exception as exc:  # unreadable: said, and not counted
                    _LOG.exception("shown to the player")
                    out[folder] = {"error": str(exc)}
            return out

        # the check has ended once its result is shown: the thread's finished
        # signal may arrive before its result does (it is not queued behind it)
        def done(results: dict) -> None:
            if round_ == self._check_round:
                self._checked(newest, results)
                self._checking = None
                self._buttons()

        def failed(_message: str) -> None:
            if round_ == self._check_round:
                self._checking = None
                self._buttons()

        self._checking = _in_thread(check, done, failed, lambda: None, owner=self)

    def _checked(self, newest: dict[str, dict], results: dict) -> None:
        for folder, result in results.items():
            backup = newest[folder]
            self._held[backup["path"]] = result
            label = self.backup_state.get(folder)
            if label is None:
                continue
            changed = (len(result.get("put_back", [])) + len(result.get("displace", []))
                       + len(result.get("cannot_restore", [])))
            if result.get("error"):
                label.setText(f"{folder}\nthe backup {backup['path']} cannot be checked: "
                              f"{result['error']}")
            elif changed and self._installed_here(folder):
                clean, before = result.get("clean"), self._what_came_before()
                if self.progress.get("state") == "partial":
                    # what changed is the install that stopped: any backup of
                    # before it, or of a part of it, is enough to go on
                    self.backed_up[folder] = (clean or backup)["path"]
                if clean:
                    label.setText(
                        f"{folder}\nbacked up {clean['created']}: {clean['path']} - before "
                        f"{before}; \"{RESTORE}\" goes back to before it, and what was put in "
                        f"the game since, by hand too, is gone from it"
                        + ("" if clean["path"] == backup["path"] else
                           f"\nthe backup of {backup['created']} {result['holds']}"))
                else:
                    label.setText(
                        f"{folder}\nbacked up {backup['created']}: {backup['path']} - it "
                        f"{result['holds']}: \"{RESTORE}\" goes back to how the game was "
                        f"then, with those mods")
            elif changed:
                # where the install cannot resume another backup would not help
                again = "" if self.progress.get("state") == "mismatch" else " - make a new backup"
                label.setText(
                    f"{folder}\nthe game changed after the backup of {backup['created']} "
                    f"({changed} file(s) differ): restoring it would lose that{again}")
            else:
                # made since something was installed, it may hold mods already
                clean, holds = ((result.get("clean"), result.get("holds"))
                                if self._installed_here(folder) else (None, ""))
                self.backed_up[folder] = (clean or backup)["path"]
                label.setText(f"{folder}\nbacked up {backup['created']}: {backup['path']} "
                              f"({backup['files']} files) - the game is as it was then"
                              + (f"; it {holds}" if holds else "")
                              + (f"\nto go back to before {self._what_came_before()}: the backup "
                                 f"of {clean['created']}, {clean['path']}" if clean and holds else ""))
        self._buttons()

    def _installed_here(self, folder: str) -> bool:
        """What changed in `folder` is this plan's install: one that stopped,
        or the last run, by its record - the game folders may be others now."""
        return self.progress.get("state") == "partial" or (
            self.progress.get("state") in ("mismatch", "finished")
            and any(_same(folder, one) for one in self.progress.get("ran_in") or []))

    def _ways_back(self) -> list[str]:
        """The backups to start again from, and of each whether it has mods."""
        said = [(path, self._held.get(path, {}).get("holds", "")) for path in self.backed_up.values()]
        return [f"{path} (it {holds})" if holds else path for path, holds in said]

    def _once_it_is_fixed(self, then: str, restore: str) -> str:
        """`then`, and which copy of the mod is read if it is the mod that is
        wrong: it may be the order, the disk or another mod."""
        copy = next((p.get("copy") for p in self.progress.get("phases") or [] if p.get("next")), "")
        if not copy:
            return f"Once it is fixed: {then}"
        # measured: mod_installer copies a mod only where the game does not have it
        game, name = os.path.split(copy)
        kept = next((path for folder, path in self.backed_up.items() if _same(folder, game)), "")
        out = ("" if not any(trace.lower().startswith(name.lower() + "/")
                             for trace in self._held.get(kept, {}).get("traces", [])) else
               ", take that folder out of the game, which the backup has too,")
        restore = restore.partition(" (")[0]            # the backups were just named
        return (f"Once it is fixed, {then} If it is the mod that has to be corrected, correct its "
                f"copy in the game, {copy}: a new download does not change it. For a new download "
                f"to be used, {restore}{out} and install again.")

    def _what_came_before(self) -> str:
        return ("the install that stopped" if self.progress.get("state") == "partial"
                else "the last install")

    # ------------------------------------------------------------ the programs
    def _choose(self, tool: str) -> None:
        path = qtext.choose_file(self, f"Where is {tool}?",
                                 known=f"found: {self.found.get(tool)}")
        if path:
            self.use(tool, path)

    def use(self, tool: str, path: str | None) -> None:
        """The program the player chose (None: find it again)."""
        self.given[tool] = path or None
        self.refresh()

    def confirm(self, title: str, text: str, details: str = "") -> bool:
        """Yes or no, asked of the player (a test answers instead). With
        `details`, the long list scrolls there and No is the default."""
        # known issues, readiness, mods' names and paths: shown as written
        answer = (qtext.question_with_details(self, title, text, details,
                                              self._despite) if details
                  else qtext.question(self, title, text))
        return bool(answer == QMessageBox.StandardButton.Yes)

    def offer_weidu(self) -> None:
        """Download WeiDU, once the player has read what and from where."""
        pin = self.services.pin("weidu")
        if pin is None or self.running():
            return
        text = (f"Download WeiDU {pin.version} for this system?\n\n"
                f"From: {pin.url}\n"
                f"Licence: {pin.licence} - {pin.home}\n"
                f"Checked against its sha256 before it is unpacked, then kept in "
                f"{api.default_tools_dir()} and used for the install.")
        if not self.confirm("Download WeiDU", text):
            return
        self._cancel = threading.Event()
        cancel, download, bridge = self._cancel, self.services.download, self._bridge

        def progress(done: int, total: int | None) -> None:
            now = time.monotonic()
            if now - self._last >= PROGRESS_EVERY_S or done == total:
                self._last = now
                bridge.status.emit(f"Downloading WeiDU: {_size(done)}"
                                   + (f" of {_size(total)}" if total else ""))

        self._say("Downloading WeiDU...")
        self._run(lambda: download("weidu", progress=progress, cancel=cancel),
                  self._downloaded)

    def _downloaded(self, found: Any) -> None:
        self._say(f"WeiDU downloaded: {found.path}" if found.ok
                  else f"WeiDU was downloaded but cannot be used: {found.problem}")

    # ------------------------------------------------------------ the backups
    def back_up(self, folder: str) -> None:
        if self.running():
            return
        self._cancel = threading.Event()
        cancel, backup, bridge = self._cancel, self.services.backup, self._bridge

        def on_event(event: dict) -> None:
            kind = event.get("event")
            now = time.monotonic()
            if kind == "backup_progress" and now - self._last < PROGRESS_EVERY_S:
                return
            self._last = now
            if kind == "backup_started":
                bridge.status.emit(f"Backing up {folder}: {event.get('files', 0)} files, "
                                   f"{_size(int(event.get('bytes') or 0))}")
            elif kind == "backup_progress":
                bridge.status.emit(f"Backing up {folder}: "
                                   f"{_size(int(event.get('bytes') or 0))} of "
                                   f"{_size(int(event.get('total') or 0))}")

        self.restored.pop(folder, None)         # the new one is what counts now
        self._say(f"Backing up {folder}...")
        self._run(lambda: backup(folder, on_event=on_event, cancel=cancel),
                  lambda path: self._say(f"Backed up {folder} to {path}"))

    # ------------------------------------------------------------ the install
    def ready(self) -> list[str]:
        """What still stops the install, in words; [] when nothing does."""
        if self.progress.get("state") == "working":      # nor a backup of a game that changes
            return ["an installation is at work on these games: wait for it to end"]
        missing = []
        if self.wanted is None:
            missing.append("no selection: go through the earlier phases first")
        for tool, name in TOOLS:
            found = self.found.get(tool)
            if found is None or not found.ok:
                missing.append(f"{name}: {found.problem if found else 'not looked for'}")
        if not self.games:
            missing.append("no game folders: set them on the first page")
        if self.progress.get("state") == "mismatch":
            missing.append(f"the install cannot resume: {self.progress.get('problem')}")
        for folder in self.games.values():
            if folder not in self.backed_up:
                missing.append(f"no backup of {folder or 'a game folder'} as it is now"
                               + (" (checking...)" if self._checking is not None else ""))
        return missing

    def install(self) -> None:
        """
        Write the plan from the selection as it is now (never an earlier
        one: review of #87), then ask - naming the folders, the backups and
        what the order still breaks - and only then run mod_installer.
        """
        if self.running() or self.ready() or self.wanted is None:
            return
        half = self.services.half_restored(list(self.games.values()))
        if half:                            # since the page was last looked at
            self.refresh()
            self._say(f"Not installed: a restore of {', '.join(half)} stopped half-way. "
                      f"Finish it, or forget it, with \"{RESTORE}\" first.")
            return
        game, chosen, labels = self.wanted
        services, folder = self.services, self.project_dir
        self._cancel = threading.Event()
        self.output.clear()
        self.outcome = None
        self.last_error = None
        self.report_state.setText("")
        self._say("Writing the install order and reading the mods (their questions, "
                  "the room they need)...")
        games = dict(self.games)
        weidu = self.found["weidu"].path if self.found.get("weidu") else None
        hidden = self.hidden
        self._run(lambda: _plan_and_questions(services, game, chosen, labels, folder,
                                              games, weidu, hidden),
                  self._planned)

    def _planned(self, plan: dict) -> None:
        """The plan is written: ask, then install (after _finished has run)."""
        self._plan_written = plan
        for note in plan.get("languages", []):
            self._append(note)

    def _confirm_and_run(self, plan: dict) -> None:
        self._installing = plan               # what the run installs (item 71)
        game, chosen, _labels = self.wanted or ("", [], {})
        progress = self.services.progress(plan["plan_dir"], self.games)
        state = progress.get("state")
        if state == "working":
            self._refresh_progress()
            self._say(f"Not installed: {_progress_text(progress)}")
            return
        if state == "mismatch":
            self._say(f"Not installed: {progress.get('problem')}. \"{RESTORE}\" to start "
                      f"again.")
            return
        if state == "finished":
            self._say("Nothing to install. " + _progress_text(progress))
            return
        resuming = state == "partial"
        texts = plan.get("texts") or {}
        if texts.get("problem"):
            self._say(f"Not installed: {texts['problem']}." + (
                "" if texts.get("begun") else " \"Play the game in\", on the first page, has the "
                "languages it can be."))
            return
        # asked of the plan just written, whatever the page showed before
        refusals = plan.get("refusals") or {}
        refused, stops = refusals.get("refused") or [], refusals.get("stops") or []
        if stops and not self.confirm(
                f"{_stop_title(stops)}", (
                f"The install will stop at an error, because of {len(stops)} of the "
                f"{len(chosen)} components you chose, and nothing after it will be installed. "
                "Show Details... has the reasons; with No they can be removed from the "
                "selection first.\n\nInstall as far as that all the same?"),
                "\n".join(map(refused_text, stops))):
            self._not_installed(refusals, "the install would stop at what is listed at the top of "
                                "this page")
            return
        if refused and not self.confirm(
                f"Install without {len(refused)} component{'s' if len(refused) > 1 else ''}", (
                f"WeiDU will not install {len(refused)} of the {len(chosen)} components you "
                f"chose. It leaves {'them' if len(refused) > 1 else 'it'} out, and the "
                "install goes on and ends as if all were well. Show Details... has the "
                "reasons; with No they can be removed from the selection first.\n\n"
                f"Install without {'them' if len(refused) > 1 else 'it'}?"),
                "\n".join(map(refused_text, refused))):
            self._not_installed(refusals, "WeiDU would leave out what is listed at the top of "
                                "this page")
            return
        missing = api.install_unfinished(chosen)
        if missing and not self.confirm("Install without EET_end", (
                "EET_end is not in the selection: the merged game will not be finished, and is "
                "not to be played yet. With No it can be added first, at the top of this page.\n\n"
                "Install without it, and do it later?"), missing):
            self._say("Not installed: EET_end is not in the selection. \"Add EET_end\", at the "
                      "top of this page, adds it.")
            return
        lowercase = self._lowercased(plan)
        if lowercase is None:
            return
        coverage = self._questionnaire(plan)
        if coverage is None:
            return
        folders = "\n".join(f"  {name}: {folder}" for name, folder in self.games.items())
        backups = "\n".join(f"  {path}" for path in self._ways_back())
        broken = list(plan.get("violations", [])) + [
            "a cycle: " + " -> ".join(cycle) for cycle in plan.get("cycles", [])]
        shown = [f"  - {b}" for b in broken[:MAX_SHOWN]]
        if len(broken) > MAX_SHOWN:
            shown.append(f"  ... and {len(broken) - MAX_SHOWN} more (install-plan/why.txt lists them)")
        warning = ("" if not broken else
                   f"The order still breaks {len(broken)} rule(s). Going on installs it "
                   f"as it is:\n" + "\n".join(shown) + "\n\n")
        skipped = progress.get("skipped") or 0
        what = (f"Resume the install that stopped: {progress['done'] - skipped} of "
                f"{progress['total']} component(s) are already in"
                + (f", {skipped} left out by WeiDU" if skipped else "") + "; the other "
                f"{progress['total'] - progress['done']} install now, into:"
                if resuming else f"Install {len(chosen)} component(s) into:")
        title = ("Resume anyway" if resuming else "Install anyway") if broken else \
            ("Resume" if resuming else "Install")
        try:                              # what is known to go wrong (item 65)
            issues = self.services.known_issues(dict(self.games),
                                                self.services.mods_dir(self.project_dir),
                                                plan["plan_dir"])
        except Exception:                 # a check that cannot run says nothing
            issues = []
        patch = plan.get("patch") or {}              # read on the plan's worker (ADR-0087)
        issues = [*map(refused_text, refusals.get("unfit") or []),
                  *map(refused_text, refusals.get("advised") or []), *issues,
                  *patch.get("issues", [])]
        # An issue's head goes in the question, the whole of it in its details
        # (a blank line parts them: the mods a game already has, each named,
        # install_run.said_in_game); with a known issue No is the default
        # (reviews of #192: 10 such lines made a 1392 px box, Yes the default).
        listed = [f"  - {issue.split(chr(10) * 2, 1)[0]}" for issue in issues[:MAX_SHOWN]]
        if len(issues) > MAX_SHOWN:
            listed.append(f"  ... and {len(issues) - MAX_SHOWN} more (Show Details...)")
        known = ("" if not issues else
                 "Known issue(s) this install will meet:\n" + "\n".join(listed) + "\n\n")
        details = "\n\n".join([*issues, *filter(None, [self.absent_details()])])
        room = [*([_absent_text(self.absent, 5)] if self.absent else []),
                *filter(None, [_not_checked_text(refusals)]), *(texts.get("notes") or []),
                *(plan.get("readiness") or []),
                *patch.get("notes", [])]             # item 49: warnings, never a refusal
        if room:
            known += ("Before installing, check:\n"
                      + "\n".join(f"  - {line}" for line in room) + "\n\n")
        if issues:
            title = ("Resume" if resuming else "Install") + (" anyway," if broken else "") \
                + " despite a known issue"
        asking = _questions_text(coverage)
        try:                              # the processes hidden from here (ADR-0063)
            unseen = self.services.unseen()
        except Exception:
            # cannot tell: asked all the same, so that the confirmation the
            # install's own check may need is given in this dialog
            unseen = "this program could not tell whether it can see the game running"
        closed = ("" if not unseen else
                  f"Make sure the game is closed: {unseen}. Going on confirms it is.\n\n")
        stopped = ("" if not (resuming and self.cancelled_in) else
                   f"The last run was cancelled while it installed {self.cancelled_in}: "
                   f"if that left files in the game, \"{RESTORE}\" is the safe "
                   f"way.\n\n")
        question = (f"{what}\n{folders}\n\n{_texts_text(texts, "EET" in self.games)}{closed}{stopped}{known}{warning}{asking}"
                    f"mod_installer and WeiDU change these folders. Nothing is undone by "
                    f"itself: to start again, use \"{RESTORE}\" -\n{backups}\n\nGo on?")
        self._despite = _despite(issues, refusals.get("unfit") or [])
        try:
            yes = (self.confirm(title, question, details) if details
                   else self.confirm(title, question))
        finally:
            self._despite = ""
        if not yes:
            self._say("Not installed: the plan is written in "
                      f"{plan['plan_dir']}, nothing else was done.")
            return
        self._said_yes(refusals)
        services, folder, games = self.services, self.project_dir, dict(self.games)
        tools = {tool: self.found[tool].path for tool, _name in TOOLS}
        cancel, bridge = self._cancel, self._bridge

        stalled = [False]                       # the status says "no output" (watchdog)

        def on_event(event: Any) -> None:
            text = event.text
            if stalled[0] and event.kind != "watchdog":
                stalled[0] = False                 # output again: the status says so
                bridge.status.emit("Installing...")
            if event.kind == "batch":
                names = ", ".join(f"{tp2} #{number}" for tp2, number in event.batch)
                self._running_batch, text = names, "== " + names
            elif event.kind == "answer":
                text = f"-> {text}"
            elif event.kind == "watchdog":         # ADR-0049 point 4: said, not acted on
                text = f"!! {text}"
                stalled[0] = True
                bridge.status.emit("Installing... (no output for a while - see below)")
            bridge.line.emit(text)

        def run() -> Any:
            if cancel.is_set():
                return "cancelled"
            if lowercase:                       # on the player's word, off the window's thread
                mods = services.mods_dir(folder)
                try:
                    done = services.lowercase(mods)
                except Exception as exc:
                    _LOG.exception("shown to the player")
                    raise RuntimeError(f"Not installed: {exc}") from exc
                bridge.line.emit(f"Lower-cased {len(done)} name(s) in {mods}.")
            install = services.start(plan["plan_dir"], games, services.mods_dir(folder),
                                     tools["mod_installer"], tools["weidu"],
                                     ask=self._from_install, on_event=on_event,
                                     language=texts.get("code"),
                                     resume=resuming, answers=self._kept,
                                     questions=coverage or None,
                                     confirmed_closed=bool(unseen),
                                     **services.timing)
            self._install = install
            if cancel.is_set():                 # Cancel while it was being set up
                install.cancel(self._why)
            bridge.status.emit("Installing...")
            return install.run()

        self._say("Resuming..." if resuming else "Installing...")
        self._why, self._in_install = "", True
        self._run(run, self._installed)
        if self.view is not None:               # the buttons and what is said changed
            self.view.ensure_laid_out(self.cancel_button, self.output)

    def _said_yes(self, refusals: dict) -> None:
        """Yes, with what cannot run named in the question: none of it is taken
        out behind that answer, now or when the page is entered again, though
        the install may not start."""
        self._hand_later = False
        self._judge_round += 1                 # an answer still to come is the older one
        self._judging = None
        unfit = refusals.get("unfit") or []
        new = [item for item in unfit if not item.get("kept") and item["chosen"]]
        if new:
            try:
                self.services.keep_unfit(self.project_dir, new)
            except Exception:                  # then nothing can be taken out either
                _LOG.exception("the yes to what cannot run could not be written down")
        if refusals:
            self._show_refusals({**refusals, "unfit": [{**item, "kept": True} for item in unfit]})

    def _not_installed(self, refusals: dict, why: str) -> None:
        """The player said no to what the plan just written would meet: shown."""
        self._judge_round += 1                 # an answer still to come is the older one
        self._judging = None
        self._hand_later = True                # _finished takes out what cannot run
        self._show_refusals(refusals)
        self._say(f"Not installed: {why}.")
        if self.view is not None:
            self.view.to_top()

    def _lowercased(self, plan: dict) -> bool | None:
        """On Linux, mod_installer hands WeiDU lower-cased paths: a mod
        extracted with upper-case names is not found partway through. Asked,
        not done by itself (ADR-0022), on what the plan's thread found:
        True to lower-case them before the install (its thread does it),
        False when there is nothing to do, None when the player said no."""
        mixed = plan.get("not_lowercase") or []
        if not mixed:
            return False
        mods = self.services.mods_dir(self.project_dir)
        shown = [f"  {name}" for name in mixed[:MAX_SHOWN]]
        if len(mixed) > MAX_SHOWN:
            shown.append(f"  ... and {len(mixed) - MAX_SHOWN} more")
        if not self.confirm("Lower-case the mod folders", (
                f"mod_installer hands WeiDU lower-cased paths, so on Linux these "
                f"{len(mixed)} name(s) in {mods} would not be found during the install:\n"
                + "\n".join(shown)
                + "\n\nLower-case every name in the mods folder now, then install? "
                  "Only the names change (hidden ones, such as .git, stay); the next "
                  "download finds the mods under them.")):
            self._say("Not installed: the mods are not lower-case, which mod_installer "
                      "needs on Linux. Lower-case them here, or by hand as "
                      "docs/GUIDE.md 10.1 shows.")
            return None
        return True

    def _questionnaire(self, plan: dict) -> dict | None:
        """
        The questions the install will meet, answered before it starts
        (ADR-0049): those that can be answered beforehand and have no answer
        kept yet are put to the player in one dialog; the answers are kept
        in the project and written into the planned logs. Returns what the
        install will still ask ({} when that could not be read); None when
        the player cancelled - nothing is installed.
        """
        services, folder = self.services, self.project_dir
        mods = services.mods_dir(folder)
        self._kept = {}
        coverage = plan.get("questions") or {}
        if not coverage:                  # could not be read: nothing to say
            return {}
        kept = services.load_answers(folder)
        # an answer to the question as it read then - in another language, in
        # another version of the mod - is not one to the question as it is now
        outdated = services.outdated_answers(folder, coverage["components"])
        # the questions shown, by component: only their text goes with an answer
        shown = [{**c, "questions": [q for q in c["questions"] if _offered(q)]}
                 for c in coverage["components"]]
        offered = {(api.answer_key(c), q["key"]) for c in shown for q in c["questions"]}
        aside: dict[str, dict] = {}       # not used, not lost: shown when it can be
        for name, given in outdated.items():
            for key, was in given.items():
                if was["text"] is not None:
                    answer = kept[name].pop(key)
                    if (name, key) not in offered:
                        aside.setdefault(name, {})[key] = answer
        for c in coverage["components"]:
            for q in c["questions"]:
                q["was"] = outdated.get(api.answer_key(c), {}).get(q["key"])
        open_ = [c for c in coverage["components"]
                 if any(_offered(q) and (q["was"] or
                                         q["key"] not in kept.get(api.answer_key(c), {}))
                        for q in c["questions"])]
        if open_:
            given = self.answer_questions(
                [c for c in coverage["components"]
                 if any(_offered(q) for q in c["questions"])], kept)
            if given is None:
                self._say("Not installed: the questions were not answered. The plan is "
                          f"written in {plan['plan_dir']}, nothing else was done.")
                return None
            kept = given
            try:
                services.save_answers(
                    folder, {name: {**aside.get(name, {}), **kept.get(name, {})}
                             for name in [*kept, *(n for n in aside if n not in kept)]}, shown)
            except OSError as exc:
                _LOG.exception("shown to the player")
                self._append(f"The answers could not be kept in the project: {exc}")
        self._kept = kept                 # answered by question during the install
        try:
            return services.write_answers(plan["plan_dir"], mods, kept, coverage=coverage)
        except (OSError, ValueError) as exc:
            _LOG.exception("shown to the player")
            self._say(f"Not installed: the answers could not be written - {exc}")
            return None

    def answer_questions(self, components: list, kept: dict) -> dict | None:
        """The player's answers to the questions that can be answered before
        the install, from those kept; None cancels (a test answers instead)."""
        dialog = _Questionnaire(self, components, kept)
        return dialog.answers() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def _from_install(self, question: str, batch: tuple) -> str | None:
        """Called on the install's thread: ask on the page's, wait for the answer."""
        asked = _Question(question, batch)
        cancel = self._cancel
        self._bridge.question.emit(asked)
        while not asked.ready.wait(0.1):
            if cancel.is_set():          # closing: the page's thread waits for this one
                return None
        return asked.answer

    def _ask(self, asked: _Question) -> None:
        if self._cancel.is_set():       # cancelled since it was asked: no dialog
            asked.give(None)
            return
        self._asking = asked
        self._append(asked.text)
        describe = getattr(self._install, "describe", None)
        self._shown = describe(asked.text, asked.batch) if describe else None
        answer = self.ask_player(asked.text)
        self._shown = None
        if self._asking is asked:               # not answered by Cancel meanwhile
            self._asking = None
            asked.give(answer)

    def ask_player(self, question: str) -> str | None:
        """The player's answer to WeiDU's question; None cancels the install,
        unless WeiDU failed while it was open (the window then goes)."""
        dialog = _Ask(self, question, self._shown,
                      getattr(self._install, "failed_meanwhile", None))
        try:
            ok = dialog.exec() == QDialog.DialogCode.Accepted
            return dialog.answer.text() if ok else None
        finally:
            dialog.deleteLater()

    def stop(self) -> None:
        """Cancel what runs: the install and everything it started."""
        self._cancel.set()
        if self._install is not None:
            self._install.cancel(self._why)
        if self._asking is not None:
            asked, self._asking = self._asking, None
            asked.give(None)
        if self.running():
            self._say("Stopping...")

    def installing(self) -> bool:
        """mod_installer is at work, or about to be: closing would cut it off."""
        return (self._thread is not None and self._in_install
                and not self._thread.isFinished())

    def cancelling(self) -> bool:
        """Cancel was asked for already: there is nothing left to confirm."""
        return self._cancel.is_set()

    def stop_to_close(self) -> None:
        """Cancel, as the button does, the run's record saying why - unless
        the button was pressed first."""
        if self.installing() and not self.cancelling():
            self._why = "at closing"
        self.stop()

    def shutdown(self, limit_s: float) -> bool:
        """The program is ending: cancel what runs and wait for its thread,
        `limit_s` at most. False when it is still running after that."""
        thread = self._thread
        if thread is None:
            return True
        self.stop_to_close()
        return bool(thread.wait(int(limit_s * 1000)))

    # ------------------------------------------------------------ the report
    def save_report(self) -> None:
        """The diagnostic zip (ADR-0073), where the player says."""
        if self.running():
            return
        dest = self.choose_report_path()
        if not dest:
            return
        write, folder, error = self.services.diagnostics, self.project_dir, self.last_error
        self._reporting = True
        self.report_busy.show()
        self._say_report("Writing the diagnostic report... (long logs can take more than a minute)")
        self._run(lambda: write(dest, folder, error=error), self._reported)

    def choose_report_path(self) -> str:
        """Where to write it; "" cancels (a test answers instead)."""
        dest = qtext.choose_save(
            self, "Save diagnostic report",
            os.path.join(os.path.expanduser("~"), "iemod-fetch-report.zip"),
            "Zip files (*.zip)")
        return dest if not dest or dest.lower().endswith(".zip") else dest + ".zip"

    def _reported(self, done: dict) -> None:
        self._append("In the report:\n" + "\n".join(
            f"  {name} ({_size(size)})" for name, size in done["files"]))
        for name, why in done["excluded"]:
            self._append(f"  left out: {name}: {why}")
        self._say_report(f"Diagnostic report written: {done['path']}. Check it before you attach "
                         "it; nothing was sent." + (f" {done['note']}." if done["note"] else ""))

    def _installed(self, outcome: Any) -> None:
        if outcome == "cancelled":
            self._say("Cancelled before mod_installer started: nothing was changed.")
            return
        self.outcome = outcome
        self.cancelled_in = self._running_batch if getattr(outcome, "cancelled", False) else None
        self._running_batch = None
        backups = ", ".join(self._ways_back())
        shown = self._show_results(getattr(outcome, "results", []) or [])
        left_out = self._left_out_text(outcome)
        missing, _skipped = api.not_in(getattr(outcome, "results", []) or [])
        if outcome.ok and not missing:
            start = self._launch_advice(getattr(outcome, "results", []) or [])
            self._say((f"Installed without {left_out}" if left_out else "Installed") + ". Each game's WeiDU.log lists what went in"
                      + (f"; {shown}" if shown else "") + "." + (f" {start}" if start else "")
                      + self._play_in())
            return
        # where it stopped decides what is said: a component stopped inside
        # cannot be resumed (resume.half_way), only restored
        self._refresh_progress()
        state, restore = self.progress.get("state"), f"use \"{RESTORE}\" ({backups})"
        if state == "mismatch":
            # why is said above: _progress_text
            then = fixed = f"It cannot resume: {restore} to start again."
        elif state == "partial":
            then = f"Install resumes from there, or {restore} to start again."
            fixed = self._once_it_is_fixed(then, restore)
        else:
            then = f"Install starts it again, or {restore} if the game changed."
            fixed = self._once_it_is_fixed(then, restore)      # the first mod is copied too
        if outcome.ok:
            self._say(self._what_is_missing(missing, fixed)
                      + (f"\nAlso without {left_out}." if left_out else "")
                      + (f"\nIn all: {shown}." if shown else ""))
            return
        if outcome.cancelled:
            said = f"Cancelled. What was installed until then stays. {then}"
        else:
            said = self._what_failed(outcome, fixed)
        self._say(said + (f"\nUntil then without {left_out}." if left_out else ""))

    def _named(self, result: Any) -> str:
        """`Mod: Component (#7)`, as the plan calls it."""
        key, number = api.tp2_key(result.key[0]), result.key[1]
        mod, name = next(((mod, name) for k, n, mod, name in (self._installing or {}).get("names", [])
                          if (k, n) == (key, number)), (result.key[0], ""))
        name = result.name or name
        return f"{mod}: {name} (#{number})" if name else f"{mod} #{number}"

    def _left_out_text(self, outcome: Any) -> str:
        """"2 component(s), which WeiDU left out: ..."; "" when it left out none."""
        left_out = [r for r in getattr(outcome, "results", []) or [] if r.status == "skipped"]
        names = [self._named(r) + (f" - {r.note}" if r.note else "") for r in left_out]
        if len(names) > MAX_SHOWN:
            names[MAX_SHOWN:] = [f"and {len(names) - MAX_SHOWN} more"]
        return (f"{len(left_out)} component(s), which WeiDU left out: {'; '.join(names)}"
                if names else "")

    def _where_it_is_all(self) -> str:
        plan_dir = (self._installing or {}).get("plan_dir", "")
        return ((f" All output: {os.path.join(plan_dir, 'output.log')}." if plan_dir else "")
                + f" Program log: {api.log_folder()} (Open the log folder).")

    @staticmethod
    def _what_weidu_said(result: Any, why: str = "") -> str:
        """Its own error lines, and what they usually mean; else what is known
        of it otherwise: the result's note, or `why`."""
        errors = list(getattr(result, "errors", []))
        said = "".join(f"\n    {line}" for line in api.shown_errors(errors))
        cause = api.known_cause(errors)
        if not said and (known := result.note or why):
            return f" {known[0].upper()}{known[1:]}" + ("" if known.endswith(".") else ".")
        return ((f" WeiDU said:{said}" if said else "")
                + (f"\nLikely cause: {cause}." if cause else ""))

    def _what_is_missing(self, missing: list, then: str) -> str:
        """mod_installer ended well, and components are not in: which, why, and
        the next step. Never "Installed": the player would start to play."""
        first, others = missing[0], [self._named(r) for r in missing[1:]]
        if len(others) > MAX_SHOWN:
            others[MAX_SHOWN:] = [f"and {len(others) - MAX_SHOWN} more"]
        return (f"Not everything is in: {len(missing)} planned component(s) did not install. "
                f"{self._named(first)}."
                + (self._what_weidu_said(first) or " WeiDU did not say why.")
                + (f"\nNor are: {'; '.join(others)}." if others else "")
                + f"\nmod_installer went on without and ended with exit status 0. {then}"
                  f"{self._where_it_is_all()}")

    def _what_failed(self, outcome: Any, then: str) -> str:
        """The component, WeiDU's own error lines, a known cause and the next
        step (ADR-0077)."""
        stopped = f"mod_installer stopped with exit status {outcome.returncode}"
        output = self._where_it_is_all()
        failed = [r for r in getattr(outcome, "results", []) or []
                  if r.status == "not installed (errors)"]
        first = getattr(outcome, "stopped", None) or (failed[0] if failed else None)
        if first is None:
            return f"{stopped}: the output above says where. {then}{output}"
        return (f"Not installed: {self._named(first)}."
                + self._what_weidu_said(first, getattr(outcome, "why", ""))
                + f"\n{stopped}. {then}{output}")

    def _show_results(self, results: list) -> str:
        """What each component came to (item 69, ADR-0053), in the output:
        the ones that need a look listed, all of them counted. Returns the
        count in words for the summary ("" when there is nothing)."""
        if not results:
            return ""
        counts: dict[str, int] = {}
        for result in results:
            # not among the planned ones that went in
            status = "not planned" if result.note == api.UNPLANNED else result.status
            counts[status] = counts.get(status, 0) + 1
        looks = [r for r in results if r.status != "installed" or r.note not in _QUIET_NOTES]
        if looks:
            self._append("== What each component came to (WeiDU.log and WeiDU's own word):")
            for r in looks[:MAX_SHOWN]:
                note = f" - {r.note}" if r.note else ""
                self._append(f"  {self._named(r)}: {r.status}{note}")
            if len(looks) > MAX_SHOWN:
                self._append(f"  ... and {len(looks) - MAX_SHOWN} more "
                             f"(install-plan/results.json lists them all)")
        order = ("installed", "installed with warnings", "skipped", "not installed (errors)",
                 "not reached", "not planned")
        return ", ".join(f"{counts[status]} {status}" for status in order if counts.get(status))

    def _play_in(self) -> str:
        texts = (self._installing or {}).get("texts") or {}
        return (f" Play the game in {texts['name']}: the mods' texts are in that language of it "
                f"alone." if texts.get("offered") else "")

    def _launch_advice(self, results: list | None = None) -> str:
        """How to start the game now (item 71, ADR-0054): for the game that
        is played - in EET, the EET game's log, not BG:EE's, which is not
        played - and only when this run did not leave the loader's component
        out (`results`: one it reports not installed or not reached says
        nothing; one it does not report, an earlier run's, is kept). A check
        that cannot run says nothing."""
        plan = self._installing or {}
        try:
            advice = self.services.launch(plan.get("plan_dir", "")) if plan else []
        except Exception:
            return ""
        if "EET" in self.games:
            advice = [a for a in advice if a.get("log") == "WeiDU.log"]
        came = {tuple(r.key): r.status for r in results or []}
        advice = [a for a in advice
                  if came.get((a.get("tp2"), a.get("component")), "installed")
                  in ("installed", "installed with warnings")]
        said = []
        for entry in advice:
            text = entry.get("why", "")
            if entry.get("platform_note"):
                text += " " + entry["platform_note"]
            if text and text not in said:
                said.append(text)
        return " ".join(said)

    # ------------------------------------------------------------ plumbing
    def running(self) -> bool:
        return self._thread is not None

    def _run(self, call: Callable[[], Any], done: Callable[[Any], None]) -> None:
        self._thread = _in_thread(call, done, self._failed, self._finished, owner=self)
        self._buttons()
        self.completeChanged.emit(False)

    def _failed(self, message: str) -> None:
        if self._reporting:
            self._say_report(message)
            return
        self.last_error = message
        self._say(message)

    def _finished(self) -> None:
        self._reporting = False
        self._in_install = False
        self.report_busy.hide()
        self._thread = None
        self._install = None
        self._asking = None
        plan, self._plan_written = self._plan_written, None
        if plan is not None and not self._cancel.is_set():
            # asked on what was checked before the plan was written: looking
            # again first would empty the backups until their check ends
            self._asking_first = True
            try:
                self._confirm_and_run(plan)     # its own run, or nothing if refused
            finally:
                self._asking_first = False
            if self.running():
                return
        self.refresh()
        self.completeChanged.emit(self.is_complete())
        self.finished.emit()
        if self._hand_later and not self.running():
            self._hand_over(self.refusals)

    def _append(self, text: str) -> None:
        self.output.appendPlainText(text)

    def _say(self, text: str) -> None:
        _LOG.info("%s says: %s", type(self).__name__, text)
        self.summary.setText(text)

    def _say_report(self, text: str) -> None:
        _LOG.info("%s says of the report: %s", type(self).__name__, text)
        self.report_state.setText(text)

    def _buttons(self) -> None:
        busy = self.running()
        missing = self.ready()
        self.install_button.setEnabled(not busy and not missing)
        # paths the player chose may hold "<": text, not markup
        self.install_button.setToolTip(qtext.plain_tip(
            "\n".join(missing) if missing else "Install the planned order into the game folders"))
        self.cancel_button.setEnabled(busy)
        self.download_weidu.setEnabled(not busy)
        self.report_button.setEnabled(not busy and
                                      self.services.has_diagnostics(self.project_dir))
        for button in (*self.choose.values(), *self.backup_button.values(), self.restore_button,
                       self.over_button, self.add_eet_end, self.forget_absent, self.remove_stops,
                       self.remove_refused, self.remove_advised, self.remove_unfit, *self.out_buttons):
            button.setEnabled(not busy)
        for button in self.backup_button.values():
            button.setEnabled(not busy and self.progress.get("state") != "working")
        # an install that cannot resume says so above, with the only way on
        shown = [] if busy or self.progress.get("state") == "mismatch" else missing
        over = self.progress.get("state") == "finished"
        self.needs.setText(f"Before installing{' anything more' if over else ''}:\n" + "\n".join(f"- {m}" for m in shown)
                           if shown else "")

    def is_complete(self) -> bool:
        """The install ran to its end without an error, and nothing failed."""
        return bool(self.outcome is not None and getattr(self.outcome, "ok", False)
                    and not api.not_in(getattr(self.outcome, "results", []) or [])[0])


def _absent_text(names: list[str], most: int) -> str:
    return (f"{len(names)} chosen component(s) are not in today's list of mods and will not be "
            "installed: " + ", ".join(names[:most])
            + (f" and {len(names) - most} more" if len(names) > most else ""))


def _texts_text(texts: dict, eet: bool) -> str:
    return ("" if not texts.get("offered") else
            f"The game's texts go to: {texts['name']}. Play it in this language: in another the "
            f"mods' texts are missing." + (" EET sets the game to it by itself." if eet else "")
            + "\n\n")


def _offered(question: dict) -> bool:
    """A question the window offers: answerable by its place in the log, or
    recognisable by its text during the install (ADR-0049)."""
    return bool(question["beforehand"] or question.get("by_question"))


def _plan_and_questions(services: Services, game: str, chosen: list, labels: dict,
                        folder: str, games: dict | None = None,
                        weidu: str | None = None, hidden: list | None = None) -> dict:
    """On a worker thread: write the plan, then read the questions its mods
    will ask - every mod's files, too slow for the window's thread (review
    of #107) - whether there is room and the right WeiDU (item 49: it
    walks every game and staged mod), and what the games' patch breaks. A reading that fails says nothing."""
    plan = (services.plan(game, chosen, labels, folder) if hidden is None
            else services.plan(game, chosen, labels, folder, hidden))
    try:
        mods = services.mods_dir(folder)
        plan["questions"] = services.questions(plan["plan_dir"], mods)
    except Exception:
        plan["questions"] = {}
    try:                                  # what cannot be read stops WeiDU, not this
        plan["texts"] = services.texts(folder, games, planned=True) if games else {}
    except Exception:
        _LOG.exception("the language of the game's texts is not known")
        plan["texts"] = {}
    try:                                  # three walks of an EET mods folder (review of #144)
        plan["not_lowercase"] = services.not_lowercase(services.mods_dir(folder))
    except Exception:                     # cannot tell: the install's own check says it
        plan["not_lowercase"] = []
    try:
        # the backups are made already (the page asks for them first): the
        # install's room and WeiDU are what is left to say
        # an estimate for the whole plan, also on a resume (which needs less)
        plan["readiness"] = (services.readiness(games or {}, services.mods_dir(folder), weidu)
                             if games else [])
    except Exception:
        plan["readiness"] = []
    try:
        plan["patch"] = (services.patch_breaks(games, services.mods_dir(folder), plan["plan_dir"])
                         if games else {})
    except Exception:
        plan["patch"] = {}
    try:
        plan["readiness"] = [*services.preset_notes(plan["plan_dir"], services.mods_dir(folder),
                                                    folder),
                             *plan["readiness"]]
    except Exception:
        _LOG.exception("the ready presets say nothing of this plan")
    return plan


class _Ask(QDialog):
    """One of WeiDU's questions, asked during the install (ADR-0077): the
    question first, who asks it and the choices, mod_installer's output
    folded away. `gone` says WeiDU has failed: it was no question."""

    def __init__(self, parent: QWidget, output: str, shown: dict | None,
                 gone: Callable[[], bool] | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("A mod asks a question")
        shown = shown or {}
        lines = [line for line in output.splitlines() if line.strip()]
        self.question = _plain(shown.get("question") or (lines[-1].strip() if lines else ""))
        font = self.question.font()
        font.setBold(True)
        self.question.setFont(font)
        layout = QVBoxLayout(self)
        asked = QWidget()               # as long as the mod's own words
        words = QVBoxLayout(asked)
        words.setContentsMargins(0, 0, 0, 0)
        words.addWidget(self.question)
        parts = []
        if shown.get("choices"):
            parts.append("\n".join(shown["choices"]))
        if shown.get("components"):
            parts.append("Asked while installing " + ", ".join(shown["components"]))
        if shown and not shown.get("recognised"):
            parts.append("This question was not recognised among the mod's own: if it "
                         "does not read as one, see mod_installer's output.")
        for part in parts:
            words.addWidget(_plain(part))
        words.addStretch(1)
        layout.addWidget(room.scrolled(asked), 1)
        self.answer = QLineEdit()
        self.answer.setAccessibleName("Your answer")
        layout.addWidget(self.answer)
        self.details = QPlainTextEdit(output)
        self.details.setReadOnly(True)
        self.details.setVisible(False)
        self.details.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.details.setAccessibleName("mod_installer's output around the question")
        self.toggle = QPushButton("Show mod_installer's output")
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self.details.setVisible)
        layout.addWidget(self.toggle)
        layout.addWidget(self.details, 1)
        # not recognised: what is above is a guess, so all of it is in sight
        self.toggle.setChecked(not shown.get("recognised"))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Answer")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Stop the install")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        room.fit(self, 560, 0)
        self.answer.setFocus()
        if gone is not None:
            timer = QTimer(self)
            timer.timeout.connect(lambda: gone() and self.reject())
            timer.start(200)


class _Questionnaire(QDialog):
    """Every question that can be answered before the install, one field
    each, under its component; what is kept is filled in (ADR-0049)."""

    def __init__(self, parent: QWidget, components: list, kept: dict) -> None:
        super().__init__(parent)
        self.setWindowTitle("Questions the mods will ask")
        self.kept = {name: dict(given) for name, given in kept.items()}
        self.fields: list[tuple[str, str, QLineEdit]] = []
        form = QFormLayout()
        for component in components:
            name = api.answer_key(component)
            form.addRow(_plain(f"{component['tp2']} #{component['number']}"))
            shown: set[str] = set()
            for question in component["questions"]:
                if not _offered(question) or question["key"] in shown:
                    continue
                shown.add(question["key"])        # one answer per question text
                edit = QLineEdit(self.kept.get(name, {}).get(question["key"]) or "")
                hint = (" (asked until the answer is valid)" if question["repeats"] else
                        " (asked only in some cases)" if question["conditional"] else "")
                # what led to a question asked in a loop, which may be all
                # that says what 1 and 2 mean (item 64)
                said = question.get("context") or ""
                label = f"{said}\n{question['text']}" if said else question["text"]
                was = question.get("was") or {}
                if was.get("text"):
                    label += f"\n(you answered \"{was['answer']}\" when it read: {was['text']})"
                elif was:
                    label += "\n(answered with an earlier version: check that it still fits)"
                edit.setAccessibleName(label)
                form.addRow(_plain(label + hint), edit)
                self.fields.append((name, question["key"], edit))
        inner = QWidget()
        inner.setLayout(form)
        scroll = SteadyScrollArea()
        scroll.setWidget(inner)
        self.problem = _plain("")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(_plain(
            "These questions come during the install. Answered here, the install "
            "gives the answer itself when the question comes - once; if the mod "
            "asks it again (the answer was refused), you are asked. A field left "
            "empty is asked during the install. A question marked \"asked only in "
            "some cases\" may not come at all."))
        layout.addWidget(scroll, 1)
        layout.addWidget(self.problem)
        layout.addWidget(buttons)
        room.fit(self, 640, 480)

    def _accept(self) -> None:
        bad = [edit.accessibleName() for _name, _key, edit in self.fields
               if not api.writable_answer(edit.text())]
        if bad:
            self.problem.setText("An answer cannot hold a comma or a line break: "
                                 + "; ".join(bad))
            return
        self.accept()

    def answers(self) -> dict:
        for name, key, edit in self.fields:
            # empty: asked during the install, and not offered here again
            self.kept.setdefault(name, {})[key] = edit.text().strip() or None
        return self.kept


# notes that say nothing went wrong (results.py): not listed as needing a look
_QUIET_NOTES = ("", "already installed before this run", "no word on it in the debug file")


def _questions_text(coverage: dict) -> str:
    """What the confirmation says of the questions still to come."""
    components = coverage.get("components", [])
    if not components:
        return ""
    still = [c for c in components if c["status"] not in ("none", "answered")]
    if not still:
        return ("Every question found is answered: the install should not stop to ask "
                "(read from the mods' files - what they decide while installing is not "
                "known before).\n\n")
    words = {"unknown": "could not be read in full - it may ask",
             "maybe": "may ask a question that depends on a condition",
             "partial": "will ask questions not answered beforehand",
             "unanswered": "will ask"}
    shown = [f"  - {c['tp2']} #{c['number']}: {words.get(c['status'], c['status'])}"
             for c in still[:MAX_SHOWN]]
    if len(still) > MAX_SHOWN:
        shown.append(f"  ... and {len(still) - MAX_SHOWN} more")
    return (f"{len(still)} component(s) may stop the install to ask - answer them in "
            f"this window when they do:\n" + "\n".join(shown) + "\n\n")


_STOPS_TEXT = ("mod_installer ends with an error when it gets to these, and installs nothing after "
               "that. Take them out before installing:")


def _stop_title(stops: list) -> str:
    """Whose word it is: EET's own check, or WeiDU's."""
    return ("EET will stop the install" if stops and all(item["reason"].startswith("EET ")
                                                         for item in stops)
            else "The install will stop")


def _not_checked_text(found: dict) -> str:
    """What the check of the selection could not look at; "" when nothing."""
    if found.get("problem"):
        return ("Which components WeiDU will accept could not be checked: "
                f"{found['problem']}. The install is possible all the same.")
    missing = found.get("not_checked") or []
    if not missing:
        return ""
    mods = list(dict.fromkeys(api.split_bg2ee(tp2)[0].split("/")[0] for tp2, _n in missing))
    named = ", ".join(mods[:MAX_SHOWN]) + (f" and {len(mods) - MAX_SHOWN} more"
                                           if len(mods) > MAX_SHOWN else "")
    return (f"{len(missing)} component(s) not checked, so WeiDU may leave them out: the files of "
            f"{named} are not in the mods folder (download them, then come back here).")


def _progress_text(progress: dict) -> str:
    state = progress.get("state")
    left_out = progress.get("skipped") or 0
    if state == "working":
        return (f"An installation is still at work on these games: {progress['at_work'][0]}. It was "
                f"begun before this program was closed, or by another. Wait for it to end: this "
                f"page looks again by itself, and then says how far it went. {api.NEVER_ENDS}")
    if state == "partial":
        nexts = [p["next"] for p in progress.get("phases", []) if p.get("next")]
        return (f"An install stopped here: {progress['done'] - left_out} of {progress['total']} "
                f"component(s) are in" + (f" ({left_out} left out by WeiDU)" if left_out else "")
                + (f", next {nexts[0]}" if nexts else "")
                + ". Install resumes from there; nothing in is installed again.")
    if state == "finished":
        if left_out:
            return (f"The install is over: {progress['total'] - left_out} of "
                    f"{progress['total']} planned component(s) are in the games, "
                    f"{left_out} left out by WeiDU.")
        return "Every planned component is in the games."
    if state == "mismatch":
        return (f"The install cannot resume - {progress.get('problem')}. Use "
                f"\"{RESTORE}\" to start again.")
    return ""


def _same(one: str, other: str) -> bool:
    return os.path.normcase(os.path.abspath(one)) == os.path.normcase(os.path.abspath(other))


def _plain(text: str) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label
