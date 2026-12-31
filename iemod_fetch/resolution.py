"""
Automatic conflict resolution - opt-in, narrow, and re-verified (ADR-0021).

The conflict report already names the narrowest remedy for every finding:
"deselect stratagems #4115 (alternative: drop infinity_ui)". This module applies
that remedy to an install PLAN, for the one class of finding where the rules
themselves decide what goes:

* an incompatibility,
* graded `error` by the rule set,
* not marked speculative,
* between two different mods,
* where the rule pins at least one side to specific components.

Then the side the rule pinned (the cheaper one, by the same cost the report
uses) loses exactly those components - nothing the rule did not name.

Everything else is left for the operator and listed as such: a rule that
condemns two mods wholesale says "not both", not which one; a same-mod conflict
is a choice between two option groups; a missing dependency is fixed by adding,
never by removing; a warning or a speculative claim is not enough to delete
someone's chosen component. Which mod to lose in those cases stays a human
decision, exactly as ADR-0017 said.

Only the plan is edited. The operator's WeiDU logs are never touched, and the
plan is re-checked against the same rules afterwards rather than trusted.
"""
from dataclasses import dataclass, field, replace
from collections.abc import Callable, Sequence, Set
from typing import Any

from .contract import SCHEMA_VERSION
from .conflicts import (RULES_SHOWN, DESELECT, INSTALL, KEEP_BOTH, NEVER_DROPPED,
                        SUBCOMPONENT_ORIGIN,
                        ConflictReport, Finding, Option, Side, finding_options)
from .decisions import Decisions
from .errors import ConfigError
from .naming import normalize_key
from .rules import (DECIDED_ORDER, INCOMPATIBLE, ORDER, Context, ModSpec, Rule, RuleSet,
                    applicable, order_rules_for)
from .simulate import (EET_LOG, PRE_EET_LOG, SimulationResult, could_be_accepted, places_for,
                       simulate_install, steps_of)


@dataclass
class Removal:
    log: str
    mod: str
    components: tuple[int, ...]
    labels: tuple[str, ...]
    because: str            # the other side, as the report describes it
    reason: str = ""        # the rule's own explanation, if it gave one
    finding_id: str = ""    # the conflict-report finding this settles, if any
    by: str = "rules"       # "rules", or "decision": the player chose it
    # the mod's folder where `mod` is a tp2's name a rule may not use; not written out
    folder: str = ""


@dataclass
class Move:
    log: str
    mod: str
    components: tuple[int, ...]
    because: str
    where: str = "before the EET core"


@dataclass
class Unresolved:
    log: str
    finding: str
    why: str
    finding_id: str = ""    # the conflict-report finding, so a UI can answer it
    pair: str = ""          # "a and b", for the text; not in the document


@dataclass
class Accepted:
    log: str
    finding: str
    why: str
    finding_id: str


@dataclass
class ResolutionResult:
    removed: list[Removal] = field(default_factory=list)
    left_for_operator: list[Unresolved] = field(default_factory=list)
    moved: list[Move] = field(default_factory=list)
    accepted: list[Accepted] = field(default_factory=list)
    stale_decisions: list[str] = field(default_factory=list)   # finding ids not found

    def extend(self, other: ResolutionResult) -> None:
        self.removed.extend(other.removed)
        self.left_for_operator.extend(other.left_for_operator)
        self.moved.extend(other.moved)
        self.accepted.extend(other.accepted)
        self.stale_decisions.extend(other.stale_decisions)

    def render(self) -> str:
        lines = ["CONFLICT RESOLUTION (--resolve-conflicts; the plan only, never your logs)"]
        for move in self.moved:
            shown = ", ".join(f"#{n}" for n in move.components)
            lines.append(f"  moved {move.where}  [{move.log}] {move.mod}: {shown}")
            lines.append(f"           because {move.because}")
        if not self.removed:
            lines.append("  nothing removed")
        for item in self.removed:
            shown = ", ".join(f"#{n}" + (f" {label}" if label else "")
                              for n, label in zip(item.components, item.labels, strict=False))
            chosen = " (your decision)" if item.by == "decision" else ""
            lines.append(f"  removed  [{item.log}] {item.mod}: {shown}{chosen}")
            lines.append(f"           conflicts with {item.because}")
            if item.reason:
                lines.append(f"           why: {item.reason[:200]}")
        for accepted in self.accepted:
            lines.append(f"  accepted [{accepted.log}] {accepted.finding} - {accepted.why}")
        for finding_id in self.stale_decisions:
            lines.append(f"  stale decision: {finding_id} is no longer in the report "
                         f"(the selection changed); not applied")
        if self.left_for_operator:
            portraits = sum(u.why == PORTRAITS_LEFT for u in self.left_for_operator)
            among = f", {portraits} of them between portrait mods" if portraits else ""
            lines.append(f"  left for you to decide ({len(self.left_for_operator)}){among}:")
            pairs: dict[tuple, list[Unresolved]] = {}
            for n, still in enumerate(self.left_for_operator):
                pairs.setdefault((still.log, still.pair or n), []).append(still)
            for (log, pair), together in pairs.items():
                if len(together) > 1:
                    lines.append(f"    [{log}] {len(together)} rules on {pair}:")
                for still in together[:RULES_SHOWN]:
                    lines.append(f"    [{still.log}] {still.finding} - {still.why}")
                if len(together) > RULES_SHOWN:
                    lines.append(f"    ... {len(together) - RULES_SHOWN} more rules on this "
                                 f"pair, see RESOLUTION.json")
        return "\n".join(lines)

    def as_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "removed": [{k: v for k, v in vars(r).items() if k != "folder"}
                        for r in self.removed],
            "left_for_operator": [{k: v for k, v in vars(u).items() if k != "pair"}
                                  for u in self.left_for_operator],
            "moved": [vars(m) for m in self.moved],
            "accepted": [vars(a) for a in self.accepted],
            "stale_decisions": list(self.stale_decisions),
        }


PORTRAITS_LEFT = "portrait mods on both sides: nothing is taken out by itself"


def _why_not(finding: Finding) -> str | None:
    """None when the rules decide this finding; otherwise the reason they do not."""
    if finding.choose_one:
        return PORTRAITS_LEFT
    if finding.severity != "error":
        return f"graded {finding.severity}, not error"
    if finding.evidence == "speculative":
        return "the claim is speculative (unverified upstream)"
    if finding.right is None:
        return "the rule names only one side"
    if finding.left.whole_mod and finding.right.whole_mod:
        return "whole mod vs whole mod: the rules say 'not both', not which one"
    return None


def _cheaper(left: Side, right: Side) -> tuple[Side, Side] | None:
    """
    (side to remove, side to keep) by the conflict report's own cost - pinned
    is cheaper than wholesale, fewer components cheaper than more. None on a
    tie: then the rules do not say which to keep, and picking one is a guess.
    """
    def cost(side: Side) -> int:
        return 10 ** 6 if side.whole_mod else len(side.components)
    if cost(left) == cost(right):
        return None
    return (left, right) if cost(left) < cost(right) else (right, left)


def _units_for(plan, log: str, key: str) -> list:
    """The plan units a rule's mod key names: the tp2 identity first, else the folder."""
    units = plan.logs.get(log, [])
    exact = [u for u in units if u.key == key]
    if exact:
        return exact
    by_folder = [u for u in units if normalize_key(u.folder) == key]
    # A folder holding two tp2s (eet: EET and EET_end) is ambiguous; refuse.
    return by_folder if len(by_folder) == 1 else []


def _present(plan, log: str, side: Side) -> set[int]:
    wanted = set(side.numbers)
    found: set[int] = set()
    for unit in _units_for(plan, log, side.key):
        for _path, _lang, comp, _comment in unit.lines:
            if side.whole_mod or comp in wanted:
                found.add(comp)
    return found


def _withdrawn(finding: Finding, option_id: str, result: ResolutionResult) -> Option | None:
    """The option a saved choice names that is offered no more: followed, but
    for EET's, said and left (None). One that never was an option is an error."""
    finding_id = finding.id
    option = next((o for o in finding.withdrawn() if o.id(finding_id) == option_id), None)
    if option is None:
        raise ConfigError(f"decisions: {option_id} is not an option of {finding_id}; "
                          f"its options are "
                          f"{[o.id(finding_id) for o in finding.options]}")
    if option.key not in NEVER_DROPPED:
        return option
    result.left_for_operator.append(Unresolved(
        finding.log, _describe(finding),
        f"\"{option.description}\" is no longer offered: not done", finding_id=finding_id))
    return None


def apply_decisions(plan, report: ConflictReport, decisions: Decisions,
                    ruleset: RuleSet | None = None, context=None) -> ResolutionResult:
    """
    Apply the player's decisions.json to the plan, then re-check it.

    A chosen option removes exactly its components; a reorder is what the plan
    already does; adding a missing mod is outside a plan's reach and is listed,
    not faked. `report` must be built from `plan.installs()`.
    """
    result = ResolutionResult()
    by_id = {finding.id: finding for finding in report.findings}
    result.stale_decisions = sorted(decisions.findings - set(by_id))
    for finding_id, why in sorted(decisions.accept.items()):
        if finding_id in by_id:
            result.accepted.append(Accepted(by_id[finding_id].log,
                                            _describe(by_id[finding_id]), why, finding_id))
    for finding_id, option_id in sorted(decisions.choose.items()):
        if finding_id not in by_id:
            continue
        finding = by_id[finding_id]
        option = next((o for o in finding.options if o.id(finding_id) == option_id), None)
        if option is None and finding.last_blocked and any(
                o.id(finding_id) == option_id
                for o in finding_options(replace(finding, last_blocked=()))):
            # A "keep both" this way round is not offered: a rule says the
            # other side goes first, or must not coexist (review of #72).
            result.left_for_operator.append(Unresolved(
                finding.log, _describe(finding),
                "the \"keep both\" order you chose is not offered: a rule puts "
                + ", ".join(finding.last_blocked) + " first or forbids the pair",
                finding_id=finding_id))
            continue
        if option is None and (option := _withdrawn(finding, option_id, result)) is None:
            continue
        if option.action == KEEP_BOTH:
            # The order rule keep_both_rules made placed it - unless the plan
            # could not keep it (a cycle with other rules): then it is the
            # player's again, never recorded as settled (review of #72).
            pair = {finding.left.key, finding.right.key if finding.right else ""}
            broken = next((v for v in plan.residual if v.rule is not None
                           and v.rule.origin == DECIDED_ORDER and set(v.mods) == pair), None)
            if broken is not None:
                result.left_for_operator.append(Unresolved(
                    finding.log, _describe(finding),
                    f"you chose to {option.description}, but the plan could not keep "
                    f"that order: {broken.summary}", finding_id=finding_id))
            else:
                result.accepted.append(Accepted(finding.log, _describe(finding),
                                                option.description, finding_id))
            continue
        if option.action == INSTALL:
            result.left_for_operator.append(Unresolved(
                finding.log, _describe(finding),
                f"you chose to {option.description}: add it to the selection, "
                f"the plan cannot fetch it", finding_id=finding_id))
            continue
        if option.action != DESELECT:
            continue                  # REORDER: sorting the plan already does it
        side = Side(key=option.key, mod=option.mod,
                    components=tuple((n, "") for n in option.components),
                    whole_mod=option.whole_mod)
        targets = _present(plan, finding.log, side)
        units = _units_for(plan, finding.log, option.key)
        if not targets or not units:
            continue                  # an earlier decision already removed them
        labels = dict(finding.left.components
                      + (finding.right.components if finding.right else ()))
        for unit in units:
            unit.lines = [line for line in unit.lines if line[2] not in targets]
        numbers = tuple(sorted(targets))
        result.removed.append(Removal(
            log=finding.log, mod=option.mod, components=numbers,
            labels=tuple(labels.get(n, "") for n in numbers),
            because=option.description, reason=finding.reason,
            finding_id=finding_id, by="decision"))
    for log, units in list(plan.logs.items()):
        plan.logs[log] = [u for u in units if u.lines]
    if ruleset is not None:
        plan.reverify(ruleset, context)
    return result


def resolve_conflicts(plan, report: ConflictReport,
                      ruleset: RuleSet | None = None,
                      context=None, skip: Set[str] = frozenset()) -> ResolutionResult:
    """
    Apply the rules' own remedy to every incompatibility they decide.

    `plan` is an ordering.OrderPlan and is edited in place; `report` must have
    been built from `plan.installs()`, so its log labels are the plan's roles.
    """
    result = ResolutionResult()

    for finding in report.findings:
        if finding.kind != INCOMPATIBLE or finding.suppressed or finding.id in skip:
            continue
        why = _why_not(finding)
        if why is not None or finding.right is None:
            result.left_for_operator.append(Unresolved(
                finding.log, _describe(finding), why or "one-sided finding",
                finding_id=finding.id, pair=_pair_of(finding)))
            continue
        if finding.origin == SUBCOMPONENT_ORIGIN:
            # WeiDU's own semantics, not a cost: the last option installed wins.
            loser, winner = finding.left, finding.right
        else:
            choice = _cheaper(finding.left, finding.right)
            if choice is None:
                result.left_for_operator.append(Unresolved(
                    finding.log, _describe(finding),
                    f"both sides pin an equal number of components "
                    f"({len(finding.left.components)}): the rules do not say "
                    f"which to keep", finding_id=finding.id, pair=_pair_of(finding)))
                continue
            loser, winner = choice

        # An earlier removal may already have settled this pair.
        if not _present(plan, finding.log, winner) or not _present(
                plan, finding.log, loser):
            continue
        targets = _present(plan, finding.log, loser)
        units = _units_for(plan, finding.log, loser.key)
        if not units:
            result.left_for_operator.append(Unresolved(
                finding.log, _describe(finding),
                f"cannot tell which tp2 '{loser.mod}' means in this log",
                finding_id=finding.id))
            continue

        labels = dict(loser.components)
        for unit in units:
            unit.lines = [line for line in unit.lines if line[2] not in targets]
        numbers = tuple(sorted(targets))
        result.removed.append(Removal(
            log=finding.log, mod=loser.mod, components=numbers,
            labels=tuple(labels.get(n, "") for n in numbers),
            because=winner.describe(limit=3), reason=finding.reason,
            finding_id=finding.id))

    drop_settled(plan, report, result)
    for log, units in list(plan.logs.items()):
        plan.logs[log] = [u for u in units if u.lines]
    if ruleset is not None:
        plan.reverify(ruleset, context)
    return result


def side_gone(plan, log: str, side: Side) -> bool:
    """Nothing of `side` is in the plan any more, in any tp2 of its name or of
    its folder: where it is not certain which one is meant, it is not gone."""
    wanted = set(side.numbers)
    return not any(side.whole_mod or comp in wanted
                   for unit in plan.logs.get(log, [])
                   if side.key in (unit.key, normalize_key(unit.folder))
                   for _path, _lang, comp, _comment in unit.lines)


def settled(plan, finding: Finding) -> bool:
    """An incompatibility with a side no longer in the plan. Only that kind: what
    a "needs" asks for is missing by definition."""
    return (finding.kind == INCOMPATIBLE and finding.right is not None
            and (side_gone(plan, finding.log, finding.left)
                 or side_gone(plan, finding.log, finding.right)))


def settled_by(plan, finding: Finding, removed: Sequence[Removal]) -> bool:
    """`settled`, and by these removals: a side that only went to the other
    game's install is not in this log either, and nothing took it out. Removed
    there, after the move, it is: then no log of the plan has it."""
    if not settled(plan, finding):
        return False
    for side in filter(None, (finding.left, finding.right)):    # settled: two
        nowhere = all(side_gone(plan, log, side) for log in plan.logs)
        names = (side.key, normalize_key(side.mod))
        taken = {number for item in removed
                 if (item.log == finding.log or nowhere)
                 and (normalize_key(item.mod) in names
                      or normalize_key(item.folder) == side.key)
                 for number in item.components}
        if taken and set(side.numbers) <= taken and side_gone(plan, finding.log, side):
            return True
    return False


def drop_settled(plan, report: ConflictReport, result: ResolutionResult) -> None:
    """A tie listed before a later removal ended it is no longer the player's."""
    by_id = {finding.id: finding for finding in report.findings}
    result.left_for_operator = [
        item for item in result.left_for_operator
        if item.finding_id not in by_id or not settled(plan, by_id[item.finding_id])]


def _pair_of(finding: Finding) -> str:
    return f"{finding.left.mod} and {finding.right.mod}" if finding.right else ""


def _describe(finding: Finding) -> str:
    right = f" vs {finding.right.describe(limit=3)}" if finding.right else ""
    return f"{finding.left.describe(limit=3)}{right}"


# ------------------------------------------------- what WeiDU would refuse
_EET_CORE = ("eet", 0)


def _folder_of(plan, log: str, mod: str) -> str:
    """The folder of the plan's mod `mod`, asked before its lines are dropped."""
    return next((unit.folder for unit in plan.logs.get(log, []) if unit.key == mod), "")


def _drop(plan, log: str, mod: str, numbers) -> tuple[tuple[int, ...], tuple[str, ...]]:
    """Remove `numbers` of `mod` from one log of the plan; what was removed."""
    gone: list[tuple[int, str]] = []
    for unit in plan.logs.get(log, []):
        if unit.key != mod:
            continue
        keep = []
        for line in unit.lines:
            if line[2] in numbers:
                gone.append((line[2], line[3].rsplit(" : ", 1)[0].strip()))
            else:
                keep.append(line)
        unit.lines = keep
    plan.logs[log] = [u for u in plan.logs.get(log, []) if u.lines]
    gone.sort()
    return tuple(n for n, _l in gone), tuple(label for _n, label in gone)


# What may go on BG2:EE BEFORE the EET core, by EET's own readme ("Core EET
# component requires 'clean' BG2:EE installation with latest patch ... and
# (optionally) the Enhanced Edition Fixpack"), and BWS-NG's games/eet.json,
# whose bg2ee sequence orders eefixpack:0-2 before eet:0. Nothing else: EET
# warns that other mods before its core "may cause problems".
BEFORE_EET_CORE = {"eefixpack": "EET's readme allows the Enhanced Edition "
                                "Fixpack on BG2:EE before its core, and BWS-NG "
                                "orders it there (games/eet.json)"}
_FROM_BWS = ("BWS-NG's games/eet.json orders it on BG2:EE before the EET core "
             "(bg2ee sequence)")


def before_eet_core(eet_sequences: dict | None) -> dict[str, str]:
    """
    What may go on BG2:EE before the EET core, and why.

    BWS-NG's `games/eet.json` (`--eet-sequence`, cached by default) is the
    maintained list: its bg2ee sequence names everything installed before
    `eet:0`, and it contains what EET's readme allows. When it is not
    available, or not in the shape expected, the readme's rule stands alone.
    """
    allowed = dict(BEFORE_EET_CORE)
    sequences = eet_sequences.get("sequences") if isinstance(eet_sequences, dict) else None
    if not isinstance(sequences, list):
        return allowed
    for sequence in sequences:
        if not isinstance(sequence, dict) or str(sequence.get("game")).lower() != "bg2ee":
            continue
        for entry in sequence.get("order") or ():
            mod, _sep, number = str(entry).partition(":")
            key = normalize_key(mod)
            if key == "eet" and number.strip() == "0":
                break
            if key:
                allowed.setdefault(key, _FROM_BWS)
    return allowed


def _move_before_core(plan, log: str, mod: str, numbers) -> tuple[int, ...]:
    """Move `numbers` of `mod` to just before the EET core; what was moved."""
    units = plan.logs.get(log, [])
    core = next((i for i, unit in enumerate(units) if unit.key == _EET_CORE[0]
                 and any(line[2] == _EET_CORE[1] for line in unit.lines)), None)
    source = next((u for u in units if u.key == mod
                   and any(line[2] in numbers for line in u.lines)), None)
    if core is None or source is None or units.index(source) < core:
        return ()
    moved = [line for line in source.lines if line[2] in numbers]
    source.lines = [line for line in source.lines if line[2] not in numbers]
    part = max(u.part for u in units if u.key == mod) + 1
    units.insert(core, replace(source, lines=moved, part=part, split=True,
                               parts=part + 1))
    plan.logs[log] = [u for u in units if u.lines]
    return tuple(sorted(line[2] for line in moved))


def _move_after(plan, log: str, step: tuple[str, int], after) -> None:
    """One component's line, to just after the unit `after`; None: to the beginning."""
    units = plan.logs[log]
    source = next(u for u in units if u.key == step[0]
                  and any(line[2] == step[1] for line in u.lines))
    line = next(line for line in source.lines if line[2] == step[1])
    part = max(u.part for u in units if u.key == step[0]) + 1
    alone = len(source.lines) == 1
    moved = replace(source, lines=[line], part=source.part if alone else part,
                    split=source.split or not alone, parts=max(source.parts, part + 1))
    source.lines = [kept for kept in source.lines if kept is not line]
    units.insert(0 if after is None else units.index(after) + 1, moved)
    plan.logs[log] = [u for u in units if u.lines]


# Full simulations of the plan spent on one component, after places_for and
# the order rules have said where it may go: the best half, the rest spread
# over the others.
_MAX_TRIES = 40
_EET_END = "eetend"
Step = tuple[str, int]


def _copied(logs: dict) -> dict:
    return {role: [replace(u, lines=list(u.lines)) for u in units] for role, units in logs.items()}


def _order_pairs(plan, log: str, ruleset, context):
    """
    Every order rule on the log, by its lines, component by component: (rule,
    the component's line, the lines of those it goes after). One line is
    enough for an any_of rule; the others take each. A violation as reported
    names two mods, and one may stand behind another.
    """
    install = next(i for i in plan.installs() if i.label == log)
    for rule in (order_rules_for(applicable(ruleset, context or Context()), install.components)
                 if ruleset is not None else ()):
        if (rule.kind != ORDER or rule.direction not in ("before", "after")
                or install.matched(rule.left) is None
                or any(install.matched(also) is None for also in rule.also)):
            continue
        mine = install.lines_of(rule.left, install.matched(rule.left) or set())
        theirs = [install.lines_of(spec, install.matched(spec) or set()) for spec in rule.right]
        if rule.any_of:
            yield from ((rule, line, [at for lines in theirs for at in lines]) for line in mine if any(theirs))
        elif rule.direction == "after":
            yield from ((rule, line, lines) for lines in theirs if lines for line in mine)
        else:
            yield from ((rule, line, mine) for lines in theirs for line in lines)


def _broken_pairs(plan, log: str, ruleset, context) -> set[tuple[int, Step, Step | None]]:
    """The pairs of components an order rule finds the wrong way round."""
    steps = steps_of(plan.logs.get(log, []))
    out: set[tuple[int, Step, Step | None]] = set()
    for rule, line, firsts in _order_pairs(plan, log, ruleset, context) if steps else ():
        if rule.any_of:
            if min(firsts) > line:
                out.add((id(rule), steps[line], None))
        else:
            out.update((id(rule), steps[line], steps[first]) for first in firsts if first > line)
    return out


def _order_bounds(plan, log: str, step: Step, refused: Set[Step], ruleset, context
                  ) -> tuple[int, int, int]:
    """
    What the order rules say of a component that moves, by the log's lines:
    it breaks no rule it did not already break from the first and before the
    second, it breaks none at all from the third. One that is refused where it
    is does not hold it back: it is moved after it, or removed.
    """
    steps = steps_of(plan.logs[log])
    here = steps.index(step)
    since, before, after = -1, len(steps), -1
    for rule, line, firsts in _order_pairs(plan, log, ruleset, context):
        if line == here:                                # it goes after those
            enough = min(firsts) if rule.any_of else max(firsts)
            after = max(after, enough)
            since = max([since, *(at for at in ([enough] if rule.any_of else firsts)
                                  if at < here)])
        elif line > here and here in firsts:            # `line` goes after it
            if rule.any_of and any(at < line for at in firsts if at != here):
                continue
            if steps[line] not in refused:
                before = min(before, line)
    return since, before, after


@dataclass
class _Moving:
    """What resolve_refusals works with, and what its moves leave to respect."""
    plan: Any
    constraints: Any
    games: dict[str, str]
    simulate: Callable[[], SimulationResult]
    ruleset: RuleSet | None
    context: Any
    # False: nothing refused is passed either
    pass_refused: bool = True
    untried: set[tuple[str, Step]] = field(default_factory=set)    # places left out
    # where it would not be refused but something else breaks, "" when nowhere
    could: dict[tuple[str, Step], str] = field(default_factory=dict)

    def move(self, refusal, simulation: SimulationResult) -> tuple[str, str] | None:
        """
        A refused component goes where nothing else breaks: it is no longer
        refused, no other component is that was not, and no pair is put on
        the wrong side of an order rule. After what it needs, before what it
        refuses. On its own side of the EET core when a place there does -
        never from after it to before it; where it breaks no rule at all, if
        there is one; beside what it needs, else the nearest; never past
        EET_end, unless what it needs is there. Returns why, and where; None,
        and the plan as it was, when no such place is found.
        """
        plan, log, step = self.plan, refusal.log, (refusal.mod, refusal.component)
        units = plan.logs[log]
        order = steps_of(units)
        here = order.index(step)
        refused = {(r.log, r.mod, r.component) for r in simulation.refused}
        since, before, after = _order_bounds(
            plan, log, step, {(m, n) for role, m, n in refused if role == log}
            if self.pass_refused else set(), self.ruleset, self.context)
        met_at, first = places_for(step, log, order, self.constraints.by_mod,
                                     self.games[log], refused)
        first = max(first, since)
        game = self.games[log]
        core = next((i for i, one in enumerate(order) if one == _EET_CORE
                     and log == EET_LOG), None)
        if core is not None and core < here:           # EET wants a clean BG2:EE
            met_at, core, game = [at for at in met_at if at >= core], None, "EET"
        core = len(order) if core is None else core
        nearest = min(met_at, key=lambda at: (at < here, abs(at - here)), default=None)
        alone, _first = places_for(step, log, [step], self.constraints.by_mod, game, refused)
        self.could[log, step] = (("with what it refuses after it" if alone else "")
                                 if nearest is None else "at the beginning" if nearest < 0
                                 else f"after {order[nearest][0]} #{order[nearest][1]}")
        end = next((i for i, one in enumerate(order) if one[0] == _EET_END and i > here), None)
        if end is not None and step[0] != _EET_END and any(at < end for at in met_at):
            before = min(before, end)
        fits = {at for at in met_at if first <= at < before}
        later = {at for at, one in enumerate(order) if at > here and one in refusal.wanted}
        source = next(i for i, u in enumerate(units) if u.key == step[0]
                      and any(line[2] == step[1] for line in u.lines))
        places, line = [], -1                          # (its unit, the unit's last line)
        if -1 in fits:
            places.append((False, after > -1, True, source + 1, -1, -1))
        for i, unit in enumerate(units):
            start, line = line + 1, line + len(unit.lines)
            if line in fits:
                beside = any(start <= at <= line for at in later)
                places.append((line >= core, line < after, not beside, abs(i - source), i, line))
        places.sort()
        if len(places) > _MAX_TRIES:
            best, rest = places[:_MAX_TRIES // 2], places[_MAX_TRIES // 2:]
            step_by = (len(rest) - 1) / (_MAX_TRIES // 2 - 1)
            places = best + [rest[round(n * step_by)] for n in range(_MAX_TRIES // 2)]
            self.untried.add((log, step))
        for *_better, i, line in places:
            follows = f"after {units[i].key}" if i >= 0 else "to the beginning"
            plan.logs = {**plan.logs, log: _copied({log: units})[log]}
            _move_after(plan, log, step, plan.logs[log][i] if i >= 0 else None)
            now = {(r.log, r.mod, r.component) for r in self.simulate().refused}
            if (log, *step) not in now and now <= refused:
                met = max((at for at in later if at <= line), default=None)
                self.untried.discard((log, step))
                why = (f"it needs {order[met][0]} #{order[met][1]} installed first"
                       if met is not None else "it needs the game to be EET" if line >= core
                       else f"it would be refused where it was: {refusal.reason}")
                return why, follows
            plan.logs = {**plan.logs, log: units}
        return None


def resolve_refusals(plan, constraints, games=None, ruleset=None,
                     context=None, before_core: dict[str, str] | None = None
                     ) -> ResolutionResult:
    """
    Make the plan one WeiDU can finish (ADR-0025).

    The plan is simulated with every staged mod's own tp2 constraints. A
    component WeiDU would refuse - wrong game, a requirement not installed by
    then, a FORBID tripped - is removed, with WeiDU's reason: WeiDU would
    leave it out anyway, and the install go on. When EET would
    stop at the merge, the BG:EE mods its compatibility.tbl cannot import (and
    the wrong options it names) are removed from the BG:EE plan instead - EET's
    own table decides that, not this tool. The EET core itself is never
    removed: refused for any other reason, it is left for the operator.
    A mod `before_core` names (default: EET's readme rule; see
    `before_eet_core`) that refuses EET is moved before the core instead. Any
    other that would not be refused elsewhere is moved there when the place
    fits (`_Moving.move`). It is removed when WeiDU would take it in no order
    of what the plan has (`could_be_accepted`); else it is left for the operator, in the plan:
    with others moved too it may have a place, and this does not look for it.
    """
    start = _copied(plan.logs)
    result = _resolve_refusals(plan, constraints, games, ruleset, context, before_core, True)
    if ruleset is not None:
        after = {log: _broken_pairs(plan, log, ruleset, context) for log in plan.logs}
        end, plan.logs = plan.logs, start
        moved_on_purpose = {(m.log, m.mod) for m in result.moved if m.where == Move.where}
        new = any(pair[0] and (log, pair[1][0]) not in moved_on_purpose
                  and (pair[2] is None or (log, pair[2][0]) not in moved_on_purpose)
                  for log, pairs in after.items()
                  for pair in pairs - _broken_pairs(plan, log, ruleset, context))
        plan.logs = end
        if new:       # one that was passed could not follow: again, passing none
            plan.logs = start
            result = _resolve_refusals(plan, constraints, games, ruleset, context,
                                       before_core, False)
        plan.reverify(ruleset, context)
    return result


def _resolve_refusals(plan, constraints, games, ruleset, context,
                      before_core: dict[str, str] | None, pass_refused: bool) -> ResolutionResult:
    before = before_core if before_core is not None else BEFORE_EET_CORE

    def simulate():
        return simulate_install({role: steps_of(units) for role, units in plan.logs.items()},
                                constraints.by_mod, games=games, eet_rules=constraints.eet)

    moving = _Moving(plan, constraints, {PRE_EET_LOG: "BGEE", EET_LOG: "BG2EE", **(games or {})},
                     simulate, ruleset, context, pass_refused)
    result = ResolutionResult()
    moved_once: set[tuple[str, Step]] = set()       # each at most once: this ends
    core_said = False
    while True:             # each round removes something, or moves what it had not
        simulation = simulate()
        if simulation.stops:       # EET would end the install on these (ADR-0092)
            for fault in simulation.stops:
                folder = _folder_of(plan, fault.log, fault.mod)
                numbers, labels = _drop(plan, fault.log, fault.mod, {fault.component})
                if numbers:
                    result.removed.append(Removal(fault.log, fault.mod, numbers, labels,
                                                  because=fault.reason, folder=folder))
            continue
        moved = False
        # the last first: what it needs may be one of them, later on
        for judged in reversed(simulation.refused):
            step = (judged.mod, judged.component)
            here = (judged.log, step)
            if step == _EET_CORE and judged.log == EET_LOG:
                continue
            now = simulate() if moved else simulation         # it may be met by now
            refusal = next((r for r in now.refused
                            if (r.log, (r.mod, r.component)) == here), None)
            if refusal is None:
                continue
            if (refusal.log == EET_LOG and refusal.mod in before
                    and ("refuses game EET" in refusal.reason
                         or "the game is EET" in refusal.reason)):
                numbers = _move_before_core(plan, EET_LOG, refusal.mod,
                                            {refusal.component})
                if numbers:
                    moved = True
                    result.moved.append(Move(EET_LOG, refusal.mod, numbers,
                                             before[refusal.mod]))
                    continue
            if here in moved_once:
                continue
            follows = moving.move(refusal, now)
            if follows is None:
                continue
            moved_once.add(here)
            moved = True
            result.moved.append(Move(refusal.log, refusal.mod, (refusal.component,),
                                     follows[0], where=follows[1]))
        if moved:
            continue         # nothing is removed that a move may still have met
        changed = False
        # first those nothing in the plan can meet: without them, the others
        # may have a place
        hopeless = [r for r in simulation.refused
                    if (r.mod, r.component) == _EET_CORE and r.log == EET_LOG
                    or not could_be_accepted((r.mod, r.component), r.log,
                                             steps_of(plan.logs[r.log]), constraints.by_mod,
                                             moving.games[r.log])]
        for refusal in hopeless:
            step = (refusal.mod, refusal.component)
            if step == _EET_CORE and refusal.log == EET_LOG:
                if not core_said:
                    core_said = True
                    result.left_for_operator.append(Unresolved(
                        refusal.log, "eet #0",
                        f"the EET core would be refused: {refusal.reason}"))
                continue
            folder = _folder_of(plan, refusal.log, refusal.mod)
            numbers, labels = _drop(plan, refusal.log, refusal.mod,
                                    {refusal.component})
            if numbers:
                changed = True
                result.removed.append(Removal(refusal.log, refusal.mod, numbers,
                                              labels, because=refusal.reason,
                                              folder=folder))
        if not changed:
            break
    # what is left may have a place, with others moved too: said, never removed
    still = {(r.log, (r.mod, r.component)) for r in simulation.refused}
    for refusal in simulation.refused:
        step = (refusal.mod, refusal.component)
        if step == _EET_CORE and refusal.log == EET_LOG:
            continue
        where = moving.could.get((refusal.log, step))
        wanted = [one for one in refusal.wanted if one in steps_of(plan.logs[refusal.log])]
        lost = bool(wanted) and all((refusal.log, one) in still for one in wanted)
        result.left_for_operator.append(Unresolved(
            refusal.log, f"{refusal.mod} #{refusal.component}",
            f"WeiDU would refuse it: {refusal.reason}. "
            + (f"It would not be refused {where}, but there another component would be, or an "
               f"order rule would break" if where else "What it needs is refused too" if lost else
               "It may have a place with others moved too: that is not looked for")
            + (" (not every place was tried)" if (refusal.log, step) in moving.untried else "")))
    if ruleset is not None:
        plan.reverify(ruleset, context)
    return result


def keep_both_rules(report: ConflictReport, decisions: Decisions) -> list[Rule]:
    """
    The order rules the player's "keep both" choices make (GUI-AUDIT item 28,
    ADR-0033 amendment): the side chosen to win installs after the other,
    component for component as the finding names them. Plan with these on top
    of the rule set, then apply the decisions to the plan as before; a choice
    whose finding is gone makes no rule.
    """
    by_id = {finding.id: finding for finding in report.findings}
    rules = []
    for finding_id, option_id in sorted(decisions.choose.items()):
        finding = by_id.get(finding_id)
        if finding is None or finding.right is None:
            continue
        option = next((o for o in finding.options if o.id(finding_id) == option_id), None)
        if option is None or option.action != KEEP_BOTH:
            continue
        first, last = ((finding.left, finding.right) if finding.left.key == option.before
                       else (finding.right, finding.left))
        rules.append(Rule(kind=ORDER, left=_spec(last), right=(_spec(first),),
                          direction="after", origin=DECIDED_ORDER, severity="warning",
                          message=f"your decision: {option.description}"))
    return rules


def _spec(side: Side) -> ModSpec:
    numbers = frozenset(n for n, _label in side.components)
    return ModSpec(side.key, side.mod, None if side.whole_mod or not numbers else numbers)
