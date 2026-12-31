"""
The conflicts panel of phase 2 (GUI-AUDIT item 16, ADR-0033).

What fights what in the current selection, each with the ways to clear it as
buttons. A button does one of five things, never more:

* **deselect** - unchoose the components of that side in the tree;
* **install** - choose the missing prerequisite's components, when the
  catalogue knows them;
* **keep both** - for two components that touch the same thing, where no
  rule says they must not coexist: write to decisions.json which one is
  installed last; the planned order then puts it after the other (item 28);
* **put back** - choose again a component the program took out by itself, because
  its copy cannot run on the game's patch (ADR-0093); it is then left alone;
* **accept** - write the player's answer, with the reason, to decisions.json,
  which the command line applies with --decisions.

A **reorder** is shown, not offered: the planned order applies it by itself
where it can, and a finding listed here is one it could not settle, so
recording it would change nothing (ADR-0033).

A finding the planned install order already settles is counted, not listed as
work. Everything shown is third-party text (rules, mod names), so it is set as
plain text, never as markup.
"""
import re
from collections.abc import Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (QApplication, QFrame, QGroupBox, QHBoxLayout, QInputDialog, QLabel,
                               QMessageBox, QPushButton, QVBoxLayout,
                               QWidget)

from iemod_fetch import api
from iemod_fetch_gui import room
from iemod_fetch_gui import text as qtext
from iemod_fetch_gui.scroll import SteadyScrollArea

SEVERITY = {"error": "Error", "warning": "Warning", "note": "Note"}
VERBS = {"deselect": "Deselect", "install": "Choose", "reorder": "Reorder",
         "keep-both": "Keep both"}
KEPT_WHOLE = 500    # rules of a pair made again at each answer: 300 take 0.3 s, 3000 take 5
TITLE_SIDES = 20    # of a group's title: what Qt leaves around it
ACCEPT, UNDO = "accept:", "undo:"       # before a finding's id, the names of its buttons
SHORT = 40          # letters a row's buttons may have; more goes beside one, where it wraps


def plain(text: str) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class Box(QGroupBox):
    """A group no wider than what is in it: Qt gives it the width of its title,
    and with large text every button inside was laid out past the panel's edge."""

    def __init__(self, title: str) -> None:
        super().__init__(title)
        self._whole = title
        self.setAccessibleName(title)

    def minimumSizeHint(self) -> QSize:
        layout, size = self.layout(), super().minimumSizeHint()
        return size if layout is None else QSize(layout.totalMinimumSize().width(), size.height())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.setTitle(self.fontMetrics().elidedText(
            self._whole, Qt.TextElideMode.ElideRight, self.width() - TITLE_SIDES))
        self.setToolTip(qtext.plain_tip("" if self.title() == self._whole else self._whole))


def side_text(side: dict | None) -> str:
    if not side:
        return ""
    if side.get("whole_mod") or not side.get("components"):
        return f"{side['mod']} (whole mod)"
    shown = ", ".join(f"#{n}" for n in side["components"][:6])
    more = len(side["components"]) - 6
    return f"{side['mod']} {shown}" + (f", +{more} more" if more > 0 else "")


def _decided(finding: dict) -> bool:
    """Whether a saved decision answers it: one that is no longer done does not."""
    decision = finding.get("decision")
    return bool(decision and not decision.get("not_done"))


def open_findings(result: dict) -> list[dict]:
    """The findings that are still the player's: not settled by the plan, not decided."""
    return [f for f in result.get("findings") or []
            if not f.get("fixed_by_plan") and not _decided(f) and not only_said(f)
            and not f.get("advice")]


def refused(result: dict, which: str = "refused") -> list[dict]:
    """The chosen components WeiDU will leave out of the install (ADR-0092);
    "advised": those it tries though their author does not offer them;
    "stops": those that end the install with an error."""
    return list((result.get("refusals") or {}).get(which) or [])


def refused_everywhere(result: dict) -> list[dict]:
    """All of these the Conflicts tab lists: counted and filtered alike."""
    return [item for which in ("stops", "refused", "advised", "unfit")
            for item in refused(result, which)]


def refused_text(item: dict) -> str:
    """One of them on a line: its mod, name and number, and WeiDU's reason,
    without the tp2's own word for it."""
    why = re.sub(r" \((?:REQUIRE|FORBID|SUBCOMPONENT)[^()]*\)$", "", item["reason"])
    name = f"{item['name']} (#{item['component']})" if item.get("name") else f"#{item['component']}"
    where = f" on {item['where']}" if item.get("where") else ""
    return f"{item['mod']}: {name}{where} - {why}"


def back_number(item: dict) -> int | None:
    """The component "Put back" chooses: its number in the copy here."""
    number: int | None = item.get("back", item["component"])
    return number


def taken_out_text(item: dict) -> str:
    """A component the program took out: why, by which copy, and what works."""
    version = f", {item['version']}" if item.get("version") else ""
    number = back_number(item)
    works = item.get("note") or f"{item['works_from']} or later works."
    now = (" The copy here has no such component: choose what you want of it on the mods page."
           if number is None else f" In the copy here it is #{number}."
           if number != item["component"] else "")
    if item.get("fits_now"):
        now += " It would work now: the game or the mod's copy has changed."
    return (f"{item['mod']}: #{item['component']}{version} - will not work on patch {item['patch']}: "
            f"{item['why']}. {works}{now} Source: {item['source']}")


def only_said(finding: dict) -> bool:
    """What a mod's own tp2 asks for unless a variable says otherwise: not
    verifiable from here, so shown and never a conflict to decide (ADR-0082)."""
    return finding["severity"] == "note" and finding.get("rule_origin") == "mod tp2"


class ConflictsPanel(QWidget):
    deselect = Signal(list)          # [[tp2, number], ...] to unchoose
    put_back = Signal(list)          # what the program took out, chosen again
    choose = Signal(str, list)       # mod key, component numbers to choose
    find = Signal(str)               # mod key to show in the list
    decide = Signal(str, str, str)   # finding id, option id or "", why or ""
    undo = Signal(str)               # finding id
    forget = Signal(list)            # decided finding ids no finding has any more
    check = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.result: dict = {}
        # Set by the page: whether the list can choose these components of a mod.
        self.can_choose: Callable[[str, list[int]], bool] = lambda _key, _numbers: False
        # ... what to choose for a mod asked for whole: [] when that is the
        # player's to say, None when it is not in the list
        self.whole: Callable[[str], list[int] | None] = lambda _key: None
        # ... and what it calls one; "" when it is not in the list
        self.name_of: Callable[[str, int], str] = lambda _key, _number: ""
        self.mod_name: Callable[[str], str] = lambda _key: ""
        self.summary = plain("Not checked yet.")
        self.again = QPushButton("Check again")
        self.again.clicked.connect(self.check.emit)
        top = QHBoxLayout()
        top.addWidget(self.summary, 1)
        top.addWidget(self.again)
        self.body = QWidget()
        self.rows = QVBoxLayout(self.body)
        self.rows.addStretch(1)
        self.scroll = SteadyScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(self.body)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        layout.addWidget(self.scroll, 1)
        self.buttons: dict[str, QPushButton] = {}     # option id (or "accept:" id) -> button
        self._listed: set[tuple | None] = set()        # the pairs whose every rule was asked for

    def busy(self) -> None:
        self.summary.setText("Checking the selection against the rules...")

    def failed(self, message: str) -> None:
        had_focus = QApplication.focusWidget() in self.buttons.values()
        self._empty()                   # no button may act on a result that no longer holds
        if had_focus:
            self.again.setFocus()
        self.summary.setText(f"The conflicts could not be checked: {message}")

    def clear(self) -> None:
        """Another list of mods, or none: nothing asked of the old one stays."""
        self._listed.clear()
        self._empty()

    def _empty(self) -> None:
        self.result = {}
        self.buttons.clear()
        while self.rows.count() > 1:
            item = self.rows.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.summary.setText("Not checked yet.")

    def show_result(self, result: dict) -> None:
        """`result`, with the place and the focus where they were: an answer to
        one conflict makes every row again, and the next is close by."""
        names, focus = list(self.buttons), QApplication.focusWidget()
        at = next((n for n, name in enumerate(names) if self.buttons[name] is focus), None)
        # who scrolled on while it was checked is not taken back
        in_sight = at is not None and focus is not None and not focus.visibleRegion().isEmpty()
        self._show(result)
        for n in range(self.rows.count()):
            row = self.rows.itemAt(n).widget()
            if row is not None:
                row.show()                  # Qt would later, and give them no room until then
        if at is None:
            return
        # A key pressed twice must do nothing to another rule: the same button
        # while it is there, else an "Accept...", which asks before it acts. An
        # Undo's is of the rule it opened again
        near = [names[at]]
        if names[at].startswith(UNDO):
            near.append(ACCEPT + names[at].removeprefix(UNDO))
        else:
            near += [name for name in [*names[at:], *reversed(names[:at])]
                     if name.startswith(ACCEPT)]
        there = next((button for name in near
                      if (button := self.buttons.get(name)) and button.isEnabled()), None)
        (there or self.again).setFocus()
        if there and in_sight:
            self.scroll.ensure_laid_out(there)

    def _show(self, result: dict) -> None:
        self._empty()
        self.result = result
        findings = result.get("findings") or []
        settled = sum(1 for f in findings if f.get("fixed_by_plan"))
        decided = [f for f in findings if f.get("decision") and not f.get("fixed_by_plan")
                   and not f["decision"].get("not_done")]
        waiting = open_findings(result)
        notes = [f for f in findings if only_said(f) and not f.get("fixed_by_plan")
                 and not f.get("decision")]
        advised_of = sorted(
            (f for f in findings if f.get("advice") and not f.get("fixed_by_plan")
             and (not f.get("decision") or f["decision"].get("not_done"))),
            key=lambda f: f.get("raw_severity") != "critical")
        parts = [f"{len(waiting)} conflict(s) to decide"]
        left_out = refused(result)
        advised = refused(result, "advised")
        if advised:
            parts.insert(0, f"{len(advised)} component(s) their author does not offer here")
        if left_out:
            parts.insert(0, f"WeiDU will leave out {len(left_out)} of the chosen components")
        stops = refused(result, "stops")
        if stops:
            parts.insert(0, f"the install will stop because of {len(stops)} component(s)")
        unfit, out = refused(result, "unfit"), refused(result, "taken_out")
        if unfit:
            parts.insert(0, f"{len(unfit)} component(s) will not work on the game's patch")
        problem = (result.get("refusals") or {}).get("problem")
        if problem:
            parts.append(f"which components WeiDU will accept could not be checked ({problem})")
        if decided:
            parts.append(f"{len(decided)} decided")
        if settled:
            parts.append(f"{settled} settled by the install order")
        if notes:
            parts.append(f"{len(notes)} note(s)")
        if advised_of:
            parts.append(f"{len(advised_of)} piece(s) of advice to read")
        if not result.get("planned"):
            parts.append("no install order to judge by (no krion64 data)")
        if not result.get("rules_checked"):
            parts = ["No rules to check against: the community data is not here yet."]
        said = "; ".join(parts)
        self.summary.setText(said[:1].upper() + said[1:] + ".")
        if result.get("problem"):
            self.rows.insertWidget(self.rows.count() - 1, plain(
                f"decisions.json could not be read, and is not used: {result['problem']}"))
        elif result.get("stale") and result.get("rules_checked"):
            self.rows.insertWidget(self.rows.count() - 1, self._stale(list(result["stale"])))
        if stops:
            self.rows.insertWidget(self.rows.count() - 1, self._left_out(
                "stops", stops, f"Error: the install will stop because of {len(stops)} component(s)",
                "mod_installer ends with an error when it gets to these, and installs nothing "
                "after that."))
        if left_out:
            self.rows.insertWidget(self.rows.count() - 1, self._left_out(
                "refused", left_out, f"Error: WeiDU will leave out {len(left_out)} component(s)",
                "The install goes on without them and does not stop for it. What needs "
                "them is left out too, and is listed here."))
        if advised:
            self.rows.insertWidget(self.rows.count() - 1, self._left_out(
                "advised", advised, f"Warning: {len(advised)} component(s) not meant for this install",
                "Their author does not offer them with what you chose. WeiDU tries them all "
                "the same: they may fail, and stop the install, or spoil something."))
        patch = (result.get("refusals") or {}).get("patch")
        newer = ("" if all(item.get("note") for item in unfit) else
                 "Take a newer version first: on the download page when it is offered there, "
                 "else from the mod's own page. ")
        for kept, title, what in (
                (False, "", (newer + "Those still chosen at the installation page are taken out "
                             "there by the program, and you can put them back.")),
                (True, ", and you keep them", "The program does not take them out again.")):
            these = [item for item in unfit if bool(item.get("kept")) is kept]
            if these:
                heading = (f"Warning: {len(these)} component(s) will not work on patch "
                           f"{patch}{title}")
                self.rows.insertWidget(self.rows.count() - 1, self._left_out(
                    "kept" if kept else "unfit", these, heading, what))
        if out:
            self.rows.insertWidget(self.rows.count() - 1, self._taken_out(out))
        if patch:
            self.rows.insertWidget(self.rows.count() - 1, plain(
                f"The game is at patch {patch}: whether the other mods run on it is mostly not "
                "declared by their authors, and is not known here."))
        ranks = ("error", "warning", "note")
        order = sorted(waiting, key=lambda f: (
            ranks.index(f["severity"]) if f["severity"] in ranks else 3,
            bool(f.get("choose_one"))))     # what must be answered, first
        for found in api.group_findings(order + notes + advised_of + decided):
            self.rows.insertWidget(self.rows.count() - 1,
                                   self._row(found[0]) if len(found) == 1 else
                                   self._pair(found))

    def _left_out(self, which: str, items: list[dict], title: str, what: str) -> QGroupBox:
        """Components the mods' own files are against, above the conflicts:
        nothing to decide, but to untick."""
        box = Box(title)
        layout = QVBoxLayout(box)
        layout.addWidget(plain(what))
        for item in items:
            row = QHBoxLayout()
            row.addWidget(plain(refused_text(item)), 1)
            button = QPushButton("Deselect")
            where = item.get("where") or ""        # a mod on both games is two rows
            button.setAccessibleName(f"Deselect {item['mod']} #{item['component']}"
                                     + (f" on {where}" if where else ""))
            button.setEnabled(bool(item["chosen"]))
            button.clicked.connect(lambda _c=False, p=item["chosen"]: self.deselect.emit(p))
            self.buttons[f"refused:{item['key']}#{item['component']}"
                         + (f"@{where}" if where else "")] = button
            row.addWidget(button)
            layout.addLayout(row)
        ticked = [item for item in items if item["chosen"]]
        pairs = [pair for item in ticked for pair in item["chosen"]]
        if len(ticked) > 1:
            every = QPushButton(f"Deselect all {len(ticked)}")
            every.setAccessibleName(f"{every.text()}: {title}")
            every.clicked.connect(lambda _c=False: self.deselect.emit(pairs))
            self.buttons[f"every:{which}"] = every
            line = QHBoxLayout()
            line.addWidget(every)
            line.addStretch(1)
            layout.insertLayout(1, line)
        return box

    def _taken_out(self, items: list[dict]) -> QGroupBox:
        """What the program took out by itself, each with a way back."""
        box = Box(f"Taken out by the program: {len(items)} component(s)")
        layout = QVBoxLayout(box)
        for item in items:
            row = QHBoxLayout()
            row.addWidget(plain(taken_out_text(item)), 1)
            layout.addLayout(row)
            if back_number(item) is None:
                continue
            button = QPushButton("Put back")
            button.setAccessibleName(f"Put back {item['mod']} #{back_number(item)}")
            button.clicked.connect(lambda _c=False, i=item: self.put_back.emit([i]))
            self.buttons[f"back:{item['tp2']}#{item['component']}"] = button
            row.addWidget(button)
        return box

    def _stale(self, ids: list[str]) -> QWidget:
        """The decisions no finding of this selection has, and a way to drop them."""
        row = QWidget()
        layout = QVBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(plain(f"{len(ids)} decision(s) in decisions.json no longer match "
                               f"a conflict of this selection; they are not applied."))
        forget = QPushButton("Forget them...")
        forget.setToolTip("Remove them from decisions.json. A decision about a mod you "
                          "only unticked for now is removed too.")
        forget.clicked.connect(lambda _c=False, i=ids: self._forget(i))
        self.buttons["forget:"] = forget
        layout.addWidget(room.Buttons([forget], last=0, shrink=True))
        return row

    def _forget(self, ids: list[str]) -> None:
        answer = qtext.question(
            self, "Forget decisions",
            f"Remove {len(ids)} decision(s) from decisions.json?\n\n" + "\n".join(ids[:10])
            + ("\n..." if len(ids) > 10 else ""))
        if answer == QMessageBox.StandardButton.Yes:
            self.forget.emit(ids)

    def _pair(self, findings: list[dict]) -> QGroupBox:
        """Every rule on one pair of mods, in one box: each with its own
        components and buttons, the first few and then all on request: these
        stay after an answer, up to KEPT_WHOLE of them."""
        first = findings[0]
        title = SEVERITY.get(first["severity"], first["severity"].title())
        what = "choose one" if first.get("choose_one") else first["kind"]
        box = Box(f"{title}: {what} - {len(findings)} rules")
        layout = QVBoxLayout(box)
        sides = []
        for name in ("left", "right"):
            numbers = sorted({n for f in findings for n in f[name]["components"]})
            pairs = {tuple(p) for f in findings for p in f[name].get("chosen") or ()}
            sides.append({"mod": first[name]["mod"], "components": numbers,
                          "whole_mod": any(f[name].get("whole_mod") for f in findings),
                          "chosen": sorted(map(list, pairs))})
        layout.addWidget(plain(f"{side_text(sides[0])}  vs  {side_text(sides[1])}"))
        if (first["kind"] == "incompatible" and not first.get("fixed_by_plan")
                and sides[0]["mod"] != sides[1]["mod"]):    # one mod: which is which?
            line = []
            for side in sides:
                button = QPushButton(f"Deselect {side['mod']} ({len(side['chosen'])})")
                button.setToolTip("Every component of it that a rule below names. To "
                                  "lose fewer, take them one rule at a time.")
                button.setEnabled(bool(side["chosen"]))
                button.clicked.connect(lambda _c=False, p=side["chosen"]:
                                       self.deselect.emit(p))
                self.buttons[f"side:{side['mod']}:{first['id']}"] = button
                line.append(button)
            layout.addWidget(room.Buttons(line, last=0, shrink=True))
        which = api.group_key(first)
        whole = which in self._listed and len(findings) <= KEPT_WHOLE
        shown = len(findings) if whole else api.RULES_SHOWN
        for finding in findings[:shown]:
            layout.addWidget(self._row(finding))
        rest = findings[shown:]
        if rest:
            more = QPushButton(f"List them all ({len(findings)})...")

            def every(_checked: bool = False) -> None:
                self._listed.add(which)         # until the list of mods is another
                focused = more.hasFocus()
                box.hide()                      # laid out once, not at each row
                for finding in rest:            # built when asked for: there are hundreds
                    layout.addWidget(self._row(finding))
                box.show()
                # hidden with the focus, it hands it to whatever button comes next
                there = self.buttons.get(ACCEPT + rest[0]["id"]) if focused else None
                if there is not None:
                    there.setFocus()
                    self.scroll.ensure_laid_out(there)
                elif focused:
                    self.again.setFocus()
                more.hide()

            more.clicked.connect(every)
            self.buttons["all:" + first["id"]] = more
            layout.addWidget(room.Buttons([more], last=0, shrink=True))
        return box

    def _row(self, finding: dict) -> QGroupBox:
        title = SEVERITY.get(finding["severity"], finding["severity"].title())
        choose_one = bool(finding.get("choose_one"))
        advice = bool(finding.get("advice"))
        graded = ", graded critical" if finding.get("raw_severity") == "critical" else ""
        box = Box(f"Advice{graded}: {finding['left']['mod']}" if advice else
                  f"{title}: {'choose one' if choose_one else finding['kind']}")
        layout = QVBoxLayout(box)
        what = side_text(finding["left"])
        if finding["kind"] == "depends" and finding.get("alternatives"):
            what = (self.named(finding["left"]) + "  needs  "
                    + "  or  ".join(map(self.named, finding["alternatives"])))
        elif finding.get("right"):
            what += ("  needs  " if finding["kind"] == "depends" else "  vs  ") + \
                side_text(finding["right"])
        layout.addWidget(plain(what))
        if advice:
            layout.addWidget(plain(
                "A problem that may show up while installing or in the game. It is not "
                "counted as a conflict: read it, and judge whether it is about what you "
                "chose."))
        if choose_one:
            layout.addWidget(plain(finding["remedy"][:1].upper() + finding["remedy"][1:] + "."))
        for text in (finding.get("reason"), finding.get("workaround")):
            if text:
                layout.addWidget(plain(text))
        if finding.get("evidence") == "speculative":
            layout.addWidget(plain("Speculative: nobody has verified this. Judge it yourself."))
        buttons: list[QPushButton] = []         # on as many rows as the panel's width asks
        decision = finding.get("decision")
        if decision and decision.get("not_done") and not advice:
            layout.addWidget(plain(f"Your saved choice ({decision['said']}) is no longer "
                                   "offered, and is not done. Choose again."))
        if decision and (advice or not decision.get("not_done")):
            chosen = decision.get("choose")
            text = (decision.get("said") or
                    next((o["description"] for o in finding["options"]
                          if o["id"] == chosen), chosen) if chosen
                    else f"accepted: {decision.get('accept')}")
            layout.addWidget(plain(
                f"Your saved choice ({text}) is no longer offered, and is not done."
                if decision.get("not_done") else f"Your decision: {text}"))
            undo = QPushButton("Undo")
            undo.clicked.connect(lambda _c=False, f=finding["id"]: self.undo.emit(f))
            self.buttons[UNDO + finding["id"]] = undo
            buttons.append(undo)
        else:
            left = SHORT
            for option in finding["options"]:
                button = self._option(option, finding["id"])
                if decision and option["action"] == "deselect":
                    # answered another way: the choice not done does not stay
                    button.clicked.connect(lambda _c=False, f=finding["id"]: self.undo.emit(f))
                said = button.text()
                if len(said) <= left:
                    left -= len(said)
                    buttons.append(button)
                    continue
                # a button does not wrap: one per component name made the panel
                # three times its width, and hid every other button
                button.setText(VERBS.get(option["action"], "Do this"))
                button.setAccessibleName(said)
                line = QHBoxLayout()
                line.addWidget(button)
                line.addWidget(plain(said[:1].upper() + said[1:]), 1)
                layout.addLayout(line)
            if not advice:                              # nothing to accept
                accept = QPushButton("Accept...")
                accept.setToolTip("Keep both sides; you give the reason, and the report "
                                  "keeps it visible as accepted.")
                accept.clicked.connect(lambda _c=False, f=finding: self._accept(f))
                self.buttons[ACCEPT + finding["id"]] = accept
                buttons.append(accept)
        if buttons:
            layout.addWidget(room.Buttons(buttons, last=0, shrink=True))
        return box

    def named(self, side: dict) -> str:
        """A side with its components as the list calls them, where it knows."""
        key = side.get("key") or ""
        names = [(self.name_of(key, number), number) for number in side.get("components") or []]
        if side.get("whole_mod") or not names or not all(name for name, _number in names):
            return side_text(side)
        return f"{self.mod_name(key) or side['mod']}: " + ", ".join(f"{name} (#{number})" for name, number in names[:6]) \
            + (f", +{len(names) - 6} more" if len(names) > 6 else "")

    def _option(self, option: dict, finding: str) -> QPushButton:
        label = option["description"]
        key, numbers = option.get("key", ""), list(option["components"])
        whole = self.whole(key) if option["action"] == "install" and not numbers else None
        if whole:
            numbers = whole
            label = f"Choose {option['mod']}: {self.name_of(key, whole[0])}"
        elif whole is not None:
            label = f"Show {option['mod']} in the list"
        elif option["action"] == "install" and len(numbers) == 1:
            name = self.name_of(key, numbers[0])
            if name:
                mod = self.mod_name(key) or option["mod"]
                label = f"Choose {mod}: {name}"
        if option.get("recommended"):
            label += "  (recommended)"
        button = QPushButton(label)
        self.buttons[option["id"]] = button
        action = option["action"]
        if action == "deselect":
            pairs = option.get("chosen") or []
            button.setEnabled(bool(pairs))
            button.clicked.connect(lambda _c=False, p=pairs: self.deselect.emit(p))
        elif action == "keep-both":
            button.setToolTip("Keep both; this one is installed after the other, so "
                              "what they both change is left as it makes it. Saved in "
                              "decisions.json: the wizard's install order follows it, "
                              "and a command-line run with --decisions.")
            button.clicked.connect(lambda _c=False, f=finding, o=option["id"]:
                                   self.decide.emit(f, o, ""))
        elif action == "install":
            if whole == []:
                button.setToolTip("Which of its components, is yours to say.")
                button.clicked.connect(lambda _c=False, k=key: self.find.emit(k))
            elif self.can_choose(key, numbers):
                button.clicked.connect(lambda _c=False, k=key, n=numbers: self.choose.emit(k, n))
            else:
                button.setEnabled(False)
                button.setToolTip("Not in the list for this game with these components: "
                                  "it has to be added to the catalogue or fetched first.")
        else:
            # Reorder: sorting the plan is what applies it, and this finding is
            # one the planned order did not settle (a cycle, or no order data).
            # Recording it would change nothing, so it is not offered as a choice.
            button.setEnabled(False)
            button.setToolTip("The install order applies this by itself where it can; "
                              "here it could not (no krion64 order data, or the rules "
                              "contradict each other). Deselect a side or accept it.")
        return button

    def _accept(self, finding: dict) -> None:
        why, ok = QInputDialog.getText(self, "Accept this conflict",
                                       "Why is it acceptable? (kept in decisions.json)")
        if ok and why.strip():
            self.decide.emit(finding["id"], "", why.strip())
