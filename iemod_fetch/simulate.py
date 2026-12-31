"""
Walk an install plan the way WeiDU will run it (ADR-0025).

No game data is needed. Each component's own tp2 constraints - the flags WeiDU
enforces at install time - are checked in plan order against what is installed
by then, on the game the component lands on:

* the pre-EET log installs on BGEE; the EET log on BG2EE, which BECOMES EET the
  moment the EET core (`eet #0`) is in, so `GAME_IS ~bg2ee~` stops holding;
* `REQUIRE_COMPONENT` / `MOD_IS_INSTALLED` must already be satisfied;
* `FORBID_COMPONENT` / `NOT MOD_IS_INSTALLED` must not be - WeiDU checks only
  what is already installed, so a forbidden component installed LATER does not
  refuse this one (the later one's own flags decide whether it installs);
* any other REQUIRE_PREDICATE ("A or B", or by game) is evaluated then and
  there (predicates.py, ADR-0082); one that depends on a file or a variable is
  not known, and not a refusal;
* the EET core checks the BG:EE mods it is about to import, and that is not a
  refusal but an error: mod_installer STOPS there (ADR-0092). What is said of
  the components after it is what holds once the ones at fault are out;
* a refused component is not installed, so whatever requires it is refused too.

WeiDU leaves a refused component out and says it in one line; mod_installer
16.0.0, as this program starts it, goes on and ends with 0 (measured). The
point is to say it before the first file is copied.
"""
import re
from dataclasses import dataclass, field, replace
from collections.abc import Iterable, Mapping, Sequence
from itertools import combinations

from .naming import normalize_key
from .predicates import Node, State, evaluate, leaves, named, reduce
from .tp2 import Tp2Component, tp2_identity
from .weidu import IEX_CORE, STOOD_FOR

EET_LOG = "WeiDU.log"            # mirrors ordering.EET_LOG without importing it
PRE_EET_LOG = "WeiDU-BGEE.log"
EET_CORE = ("eet", 0)
SHOWN = 40                       # of a list that may be long

Constraints = dict[str, dict[int, Tp2Component]]
Step = tuple[str, int]


@dataclass
class Refusal:
    log: str
    mod: str
    component: int
    reason: str
    # the components of which one, installed before, would have been enough
    wanted: tuple[Step, ...] = ()


@dataclass
class SimulationResult:
    installed: dict[str, list[Step]] = field(default_factory=dict)
    refused: list[Refusal] = field(default_factory=list)
    unchecked: list[tuple[str, str, int]] = field(default_factory=list)
    # (log, mod, component, what it asks) that a plan cannot tell: a file, a
    # variable. Not refused
    not_known: list[tuple[str, str, int, str]] = field(default_factory=list)
    # what ends the install with an error, and why: BG:EE components the EET
    # core does not import, found when it installs ...
    stops: list[Refusal] = field(default_factory=list)
    # ... and numbers the mod's tp2 does not have, or marks DEPRECATED
    no_such: list[Refusal] = field(default_factory=list)
    # tried though their author does not offer them there: WeiDU does not
    # look at that, and they may fail or spoil something (ADR-0092)
    advised: list[Refusal] = field(default_factory=list)

    def render(self) -> str:
        total = sum(len(v) for v in self.installed.values())
        lines = [("INSTALL SIMULATION (each component's own tp2 constraints, "
                 "in plan order)"),
                 (f"  {total} component(s) would install, {len(self.refused)} "
                  f"would be refused"),
                 (f"  read: the requirements, games and conditions in the tp2s of "
                  f"{total + len(self.refused) - len(self.unchecked) - len(self.no_such)} of "
                  f"them - not what a mod does once it runs")]
        for items, title in (
                (self.stops, ("EET WILL STOP THE INSTALL - it checks the BG:EE mods it imports, and "
                             "ends with an error on these; nothing after it is installed. Take "
                             "them out of the BG:EE log. The rest is said as it is without them:")),
                (self.no_such, ("THE INSTALL WILL STOP - WeiDU ends with an error on a component "
                               "the mod does not have:"))):
            if items:
                lines += [f"  {title}", *(f"    [{item.log}] {item.mod} #{item.component}: "
                                          f"{item.reason}" for item in items)]
        if self.unchecked:
            missing = sorted({mod for _log, mod, _number in self.unchecked})
            shown = ", ".join(missing[:20]) + (f" and {len(missing) - 20} more"
                                               if len(missing) > 20 else "")
            lines.append(f"  NOT CHECKED - {len(missing)} mod(s) whose files are not here: {shown}")
        if self.refused:
            lines.append("  WOULD REFUSE - WeiDU leaves these out, and the install goes on without them:")
            for item in self.refused:
                lines.append(f"    [{item.log}] {item.mod} #{item.component}: "
                             f"{item.reason}")
        if self.advised:
            lines.append("  AGAINST THEIR AUTHOR'S WORD - WeiDU tries these all the same, and they may fail:")
            lines += [f"    [{item.log}] {item.mod} #{item.component}: {item.reason}"
                      for item in self.advised]
        if self.not_known:
            lines.append(f"  WEIDU DECIDES WHEN IT GETS THERE - {len(self.not_known)} of those that "
                         f"would install ask for what is not known from here:")
            lines += [f"    [{log}] {mod} #{number}: it asks for {asked}"
                      for log, mod, number, asked in self.not_known[:SHOWN]]
            if len(self.not_known) > SHOWN:
                lines.append(f"    ... and {len(self.not_known) - SHOWN} more")
        return "\n".join(lines)


def _games_of(game: str) -> set[str]:
    """What GAME_IS answers on this game, as far as the constraints use it."""
    if game == "BGEE":
        return {"BGEE", "SoD"}      # SoD content is merged into BGEE (DlcMerger)
    return {game}


def asks(node: Node) -> str:
    """A reduced condition in words: `alora #0 or alora #1`."""
    op, args = node.op, node.args
    if op in ("all", "any"):
        parts = [f"({asks(part)})" if part.op in ("all", "any") else asks(part) for part in args]
        return (" and " if op == "all" else " or ").join(parts)
    if op == "has":
        return f"{args[0]} #{args[1]}"
    if op == "lacks":
        return f"no {args[0]} #{args[1]}"
    if op in ("game", "not game"):
        return f"{'not ' if op == 'not game' else ''}{args[0]} {args[1]}"
    return str(args[1]) if op == "unknown" and args[1] else "what this program cannot read"


_IN_WORDS = (("FILE_EXISTS_IN_GAME", "the game's file"), ("FILE_EXISTS", "the file"),
             ("DIRECTORY_EXISTS", "the folder"))


def in_words(node: Node) -> str:
    """A reduced condition for a person: `the folder BGGO-Android`."""
    if node.op in ("all", "any"):
        parts = list(dict.fromkeys(f"({in_words(part)})" if part.op in ("all", "any")
                                   else in_words(part) for part in node.args))
        return (" and " if node.op == "all" else " or ").join(parts)
    if node.op in ("game", "not game") and node.args[1].upper() == "SOD":
        return ("no " if node.op == "not game" else "") + "Siege of Dragonspear in campaign.2da"
    said = asks(node)
    if node.op != "unknown":
        return said
    kind, text = node.args
    if kind == "computed" or not text:
        return "what this program cannot work out"
    no, text = ("no ", text[4:]) if text.startswith("NOT ") else ("", text)
    for word, name in _IN_WORDS:
        match = re.fullmatch(rf"{word}\s+(?:~([^~]*)~|\"([^\"]*)\"|(\S+))", text)
        if match:
            what = next(group for group in match.groups() if group is not None)
            return f"{no}{name.removeprefix('the ') if no else name} {what}"
    return f"{'not ' if no else ''}`{text}`"


def _unmet(node: Node, state: State) -> tuple[str, tuple[Step, ...]]:
    """Why a condition that is not met refuses the component, and what would
    have met it."""
    while node.op in ("AND", "all"):            # the part that is not met alone
        node = next(part for part in node.args if evaluate(part, state) == 0)
    anywhere = State("", labels=state.labels, identity=state.identity)
    asked = reduce(node, state)
    if asked.op == "all":
        asked = next((part for part in asked.args if evaluate(part, state) == 0), asked)
    if evaluate(asked, state) != 0:             # reduced, it no longer says so: a sum
        about = named(node, state)
        what = "what it asks" + (" of " + ", ".join(f"{m} #{n}" for m, n in about) if about else "")
        return f"{what} is not so by then (REQUIRE_PREDICATE)", tuple(about)
    if asked.op not in ("any", "has", "lacks"):
        return (f"needs {asks(reduce(node, anywhere))}, but the game is {state.game} "
                f"(REQUIRE_PREDICATE)"), ()
    wanted = tuple(leaf.args for leaf in leaves(asked) if leaf.op == "has")
    on = f" and the game is {state.game}" if asked != reduce(node, anywhere) else ""
    if asked.op == "has" or asked.op == "any" and all(part.op == "has" for part in asked.args):
        none = "none of which is" if asked.op == "any" else "which is not"
        return f"needs {asks(asked)}, {none} installed by then{on} (REQUIRE_PREDICATE)", wanted
    return f"needs {asks(asked)}, which is not so by then{on} (REQUIRE_PREDICATE)", wanted


def _check(component: Tp2Component, game: str, installed: set[Step],
           labels: Mapping[tuple[str, str], int]) -> tuple[str, tuple[Step, ...]] | None:
    answers = _games_of(game)
    if component.games and not answers & set(component.games):
        return (f"needs game {'/'.join(component.games)}, but the game is "
                f"{game} (REQUIRE_PREDICATE GAME_IS)"), ()
    if answers & set(component.not_games):
        return f"refuses game {game} (REQUIRE_PREDICATE NOT GAME_IS)", ()
    for mod, number in component.requires:
        if (mod, number) not in installed:
            return (f"needs {mod} #{number}, which is not installed by then "
                    f"(REQUIRE_COMPONENT)"), ((mod, number),)
    for mod, number in component.forbids:
        if (mod, number) in installed:
            return f"{mod} #{number} is installed and this component FORBIDs it", ()
    state = State(game, installed, labels, tp2_identity)
    for condition in component.conditions:
        if evaluate(condition, state) == 0:
            return _unmet(condition, state)
    lead = component.leader
    if lead is not None:
        # its requirements, not what its body ABORTs on (WeiDU 251,
        # fails_requirements: the flags and REQUIRE_FILE)
        flags = replace(lead, games=lead.flag_games, not_games=lead.flag_not_games, leader=None)
        first = (("is no longer offered", ()) if lead.deprecated
                 else _check(flags, game, installed, labels))
        if first is not None:
            said = first[0]
            forbid = re.fullmatch(r"(.+ #-?\d+) is installed and this component FORBIDs it", said)
            if forbid:
                said = f"cannot go in after {forbid.group(1)}, which is installed"
            return (f"WeiDU also asks this of every option in the group: option "
                    f"#{lead.number} {said}"), first[1]
    return None


def _merge_faults(eet_rules, bgee: Sequence[Step]) -> list[Refusal]:
    """The components EET.tp2's own check of the BG:EE install fails on."""
    faults = []
    for mod, number in bgee:
        if normalize_key(mod) not in eet_rules.allowed:
            why = ("EET does not import this mod: it is not in its compatibility.tbl (EET's M "
                   "flag overrides this, at your own risk)")
        elif (mod, number) in eet_rules.wrong_components:
            why = "EET does not take this option of the mod, only another one"
        else:
            continue
        faults.append(Refusal(PRE_EET_LOG, mod, number, why))
    return faults


def _as_installed(step: Step) -> set[Step]:
    """What WeiDU finds once a component is in: with IEX's core, its stand-in
    for EEex too (ADR-0088)."""
    return {step, STOOD_FOR} if step == IEX_CORE else {step}


def simulate_install(logs: Mapping[str, Sequence[Step]], constraints: Constraints,
                     games: dict[str, str] | None = None,
                     eet_imports_bgee: bool = False,
                     eet_rules=None) -> SimulationResult:
    """
    `logs` maps a plan role to its ordered (mod, component) steps.

    `games` overrides which game a role installs on; by default the pre-EET log
    is BGEE and the EET log starts as BG2EE.

    `eet_imports_bgee` is False because that is what EET does: EET.tp2 copies
    the BG:EE log to `WeiDU-BGEE.log`, not into `WeiDU.log`, and
    MOD_IS_INSTALLED reads `WeiDU.log`. `eet_rules` (constraints.EetMergeRules)
    is EET's own merge check, applied when the EET core installs.
    """
    games = dict({PRE_EET_LOG: "BGEE", EET_LOG: "BG2EE"}, **(games or {}))
    result = SimulationResult()
    labels = {(mod, component.label.lower()): number for mod, components in constraints.items()
              for number, component in components.items() if component.label}
    installed_on: dict[str, set[Step]] = {}
    for role in (PRE_EET_LOG, EET_LOG):
        if role not in logs:
            continue
        game = games[role]
        installed: set[Step] = installed_on.setdefault(role, set())
        done: list[Step] = result.installed.setdefault(role, [])
        where: dict[Step, str] = {}                       # the game each one met
        for mod, number in logs[role]:
            component = constraints.get(mod, {}).get(number)
            if component is None or component.deprecated:
                if constraints.get(mod):
                    result.no_such.append(Refusal(role, mod, number, (
                        f"the mod's files here have no component #{number}: another version?"
                        if component is None else "the mod no longer offers this component")))
                    component = None
                else:
                    result.unchecked.append((role, mod, number))
                refusal = None
            else:
                refusal = _check(component, game, installed, labels)
            reason, wanted = refusal or (None, ())
            if (reason is None and (mod, number) == EET_CORE and role == EET_LOG
                    and eet_rules is not None):
                result.stops += _merge_faults(eet_rules, result.installed.get(PRE_EET_LOG, []))
            if component is not None and not reason:
                state = State(game, installed, labels, tp2_identity)
                lead = component.leader
                asking = [(asked, "") for asked in component.conditions]
                if lead is not None:
                    whose = (f" (WeiDU asks it of every option in the group, for option "
                             f"#{lead.number})")
                    asking += [(asked, whose) for asked in lead.conditions]
                result.not_known += [(role, mod, number, in_words(reduce(asked, state)) + whose)
                                     for asked, whose in asking
                                     if evaluate(asked, state) is None][:1]
            if reason:
                result.refused.append(Refusal(role, mod, number, reason, wanted))
                continue
            installed |= _as_installed((mod, number))
            done.append((mod, number))
            where[mod, number] = game
            if (mod, number) == EET_CORE and role == EET_LOG:
                game = "EET"
                if eet_imports_bgee:
                    installed |= installed_on.get(PRE_EET_LOG, set())
        for (mod, number), game in where.items():
            component = constraints.get(mod, {}).get(number)
            why = component and not component.deprecated and _against_the_author(
                component, State(game, installed, labels, tp2_identity))
            if why:
                result.advised.append(Refusal(role, mod, number, why))
    return result


def places_for(step: Step, role: str, order: Sequence[Step], constraints: Constraints,
               game: str, refused: set[tuple[str, str, int]]) -> tuple[list[int], int]:
    """
    Where a component refused in `order` would not be: (the positions it could
    follow, -1 for the beginning, the first of them where no other component
    is refused for coming after it). One walk of the log without the
    component, as far as the first that is refused for want of it. What the
    move changes farther on is simulate_install's to say.
    """
    labels = {(mod, component.label.lower()): number for mod, components in constraints.items()
              for number, component in components.items() if component.label}
    mine = constraints[step[0]][step[1]]
    installed: set[Step] = set()
    first, at = -1, order.index(step)
    places = [-1] if _check(mine, game, installed, labels) is None else []
    for i, one in enumerate(order):
        if i == at:
            continue
        component = constraints.get(one[0], {}).get(one[1])
        if (role, *one) not in refused:
            if component is not None:
                if i > at and _check(component, game, installed, labels):
                    break
                if _check(component, game, installed | _as_installed(step), labels):
                    first = i
            installed |= _as_installed(one)
            if one == EET_CORE and role == EET_LOG:
                game = "EET"
        if _check(mine, game, installed, labels) is None:
            places.append(i)
    return places, first


_MAX_NAMED = 10                  # every subset of more would be too many to try


def could_be_accepted(step: Step, role: str, order: Sequence[Step], constraints: Constraints,
                      game: str) -> bool:
    """
    Whether WeiDU would take a component of `order` in some other order, on its
    side of the EET core or after it: with some of what it names in before it
    and the rest after, or not yet. Only
    what the component itself asks is looked at - whether the others would then
    be taken, and the order rules kept, is not. True when it names too many.
    """
    labels = {(mod, component.label.lower()): number for mod, components in constraints.items()
              for number, component in components.items() if component.label}
    mine = constraints[step[0]][step[1]]
    there = {found for one in order if one != step for found in _as_installed(one)}
    # and what the first of its group asks, which WeiDU asks of it too
    asking = [mine, *([mine.leader] if mine.leader is not None else [])]
    names = {wanted for one in asking for wanted in one.requires}
    for condition in (c for one in asking for c in one.conditions):
        names.update(named(condition, State(game, labels=labels, identity=tp2_identity)))
    may = sorted((names & there) - {refused for one in asking for refused in one.forbids})
    if len(may) > _MAX_NAMED:
        return True
    # the EET core turns the game; what comes after it is not moved before it
    games = [game]
    if role == EET_LOG and EET_CORE in order:
        games = ["EET"] if order.index(EET_CORE) < order.index(step) else [game, "EET"]
    return any(_check(mine, on, set(before), labels) is None for on in games
               for size in range(len(may) + 1) for before in combinations(may, size))


_NOT_OFFERED = ("its author does not offer it {}; WeiDU tries it all the same, and it may fail or "
                "spoil something (SUBCOMPONENT)")


def _against_the_author(component: Tp2Component, state: State) -> str | None:
    """Why the component's author does not offer it with what the log installs
    in all: "it is not offered with leui #0"."""
    if component.offered is None or evaluate(component.offered, state) != 0:
        return None
    asked = reduce(component.offered, state)
    present: list[Step] = []
    absent: list[str] = []
    for part in asked.args if asked.op == "all" else (asked,):
        if evaluate(part, state) != 0:
            continue
        tests = {leaf.op for leaf in leaves(part)}
        if tests == {"lacks"}:
            present += [leaf.args for leaf in leaves(part) if evaluate(leaf, state) == 0]
        elif tests == {"has"}:
            absent.append(asks(part))
        elif part.op != "number":                 # a number: the game alone decides
            return _NOT_OFFERED.format("with what you chose")
    said = [f"{word} {' and '.join(items)}" for word, items in (
        ("with", [f"{mod} #{number}" for mod, number in dict.fromkeys(present)]),
        ("without", absent)) if items]
    return _NOT_OFFERED.format(" and ".join(said) or f"on {state.game}")


def steps_of(units: Iterable) -> list[Step]:
    """(mod, component) in plan order, from ordering.Unit-like objects."""
    return [(unit.key, comp) for unit in units
            for _path, _lang, comp, _comment in unit.lines]
