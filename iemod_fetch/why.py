"""
install-plan/why.txt (ADR-0086): why a plan is as it is, for a person to read
beside the planned logs. What was moved, left out or flagged, by which rule and
from which source; the rules that were not used; what WeiDU will make of it; what
the player had chosen; the mods hidden for their language.

Pure: it is given what the planner knows, and returns a text.
"""
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from .ordering import OrderPlan, Unit
from .rules import DECIDED_ORDER, SORTING_ORDER, Context, Rule, RuleSet, applicable, check_all
from .simulate import SimulationResult

FILE = "why.txt"
RULES_SHOWN = 6                  # for one mod: a hub such as EET has hundreds
LINES_SHOWN = 60                 # of one section


def source_of(rule: Rule) -> str:
    """Who says a rule, in words: the data set and its file, or the mod itself."""
    if rule.origin == "mod tp2":
        return "the mod's own tp2"
    if rule.origin == "mod ini":
        return "the mod's own ini"
    if rule.origin == SORTING_ORDER:
        return "your own order"
    if rule.origin == DECIDED_ORDER:
        return "your decision"
    return ", ".join(filter(None, (rule.dataset, rule.origin)))


def _rule(rule: Rule) -> str:
    joined = (" or " if rule.any_of else ", ").join(map(str, rule.right))
    text = f"{rule.left} {rule.direction or rule.kind} {joined} - {source_of(rule)}"
    return text + (f": {rule.message}" if rule.message else "")


def _section(title: str, lines: Sequence[str], nothing: str = "none") -> list[str]:
    shown = list(lines[:LINES_SHOWN])
    if len(lines) > LINES_SHOWN:
        shown.append(f"  ... and {len(lines) - LINES_SHOWN} more lines")
    return ["", title, *(shown or [f"  {nothing}"])]


def _moved(plan: OrderPlan) -> list[str]:
    units = {(role, u.key, u.display): u for role, own in plan.logs.items() for u in own}
    names = {u.node: u.display for u in units.values()}
    out = []
    for move in plan.moved:
        unit = units.get((move.reason, move.key, move.display))
        out.append(f"  {move.display} [{move.reason}]: from place {move.frm} to {move.to}")
        out += [f"      {line}" for line in _reasons(plan, unit, names)] if unit else []
    return out


def _reasons(plan: OrderPlan, unit: Unit, names: Mapping[str, str]) -> list[str]:
    """What decides a unit's place: the rules on it, else its category."""
    held = [(names.get(first if second == unit.node else second, "?"),
             "after" if second == unit.node else "before", rule)
            for (second, first), rules in sorted(plan.edge_rules.items())
            if unit.node in (second, first) for rule in rules]
    out = [f"{way} {other}: {_rule(rule)}" for other, way, rule in held[:RULES_SHOWN]]
    if len(held) > RULES_SHOWN:
        out.append(f"... and {len(held) - RULES_SHOWN} more rules on it")
    if unit.placed_by:
        out.append(unit.placed_by)
    elif unit.slot is not None:
        out.append(f"krion64's place: category {unit.slot.category}")
    elif not held:
        out.append(unit.no_place or "no rule and no source places it: kept near where it was")
    return out


def _flagged(plan: OrderPlan, ruleset: RuleSet, context: Context) -> tuple[list[str], list[str]]:
    """What the plan still breaks; and what a rule says that is not counted."""
    counted, held_back = [], []
    for found in check_all(plan.installs(), ruleset, context):
        if found.rule is None:
            continue
        line = f"  {found.severity}: {found.summary} - {source_of(found.rule)}"
        why = found.suppressed or found.stale_risk
        if why:
            held_back.append(f"{line}\n      not counted: {why}")
        elif found.severity != "note":
            counted.append(line)
    counted += [f"  a circle of rules, broken at its first: {' -> '.join(cycle)}"
                for cycle in plan.cycles]
    return counted, held_back


def _not_used(plan: OrderPlan, ruleset: RuleSet, context: Context, constraints: str) -> list[str]:
    out = [f"  {warning}" for warning in ruleset.warnings]
    if ruleset.undirected:
        out.append(f"  {ruleset.undirected} pair(s) said to depend on the order, without saying "
                   f"which goes first")
    kept = {id(rule) for rule in applicable(ruleset, context)}
    dropped: dict[str, int] = {}
    for rule in ruleset.rules:
        if id(rule) not in kept:
            dropped[rule.left.display] = dropped.get(rule.left.display, 0) + 1
    out += [f"  {count} order rule(s) of others on {mod}: its own ini says its order"
            for mod, count in sorted(dropped.items())]
    optional = sum(1 for rule in ruleset.rules if rule.optional and rule.kind == "order")
    if optional:
        out.append(f"  {optional} order rule(s) that are only a suggestion")
    out += [f"  {warning}" for warning in plan.warnings]
    if constraints:
        out.append(f"  of the mods' own tp2s: {constraints}")
    return out


def _resolution(plan: OrderPlan) -> list[str]:
    done: Any = plan.resolution
    if done is None:
        return ["", "LEFT OUT OF THE PLAN, OR MOVED TO BE ACCEPTED",
                "  nothing: this plan was not asked to resolve anything"]
    out = []
    for item in done.removed:
        numbers = ", ".join(f"#{n}" for n in item.components)
        who = "your decision" if item.by == "decision" else "the rules"
        out.append(f"  left out: {item.mod} {numbers} [{item.log}], by {who}: {item.because}"
                   + (f" - {item.reason}" if item.reason else ""))
    out += [f"  moved: {item.mod} {', '.join(f'#{n}' for n in item.components)} [{item.log}] "
            f"{item.where}: {item.because}" for item in done.moved]
    out += [f"  left for you: {item.finding} [{item.log}]: {item.why}"
            for item in done.left_for_operator]
    return _section("LEFT OUT OF THE PLAN, OR MOVED TO BE ACCEPTED", out)


def _weidu(result: SimulationResult | None) -> list[str]:
    if result is None:
        return ["", "WHAT WEIDU WILL ACCEPT", "  could not be checked: see the program's log"]

    def listed(items) -> list[str]:
        return [f"  {item.mod} #{item.component}: {item.reason} [{item.log}]" for item in items]
    missing = sorted({mod for _log, mod, _number in result.unchecked})
    return [
        *_section("THE INSTALL WILL STOP AT", listed([*result.stops, *result.no_such])),
        *_section("WEIDU WILL LEAVE OUT", listed(result.refused)),
        *_section("AGAINST THEIR AUTHOR'S WORD, tried all the same", listed(result.advised)),
        *_section("WEIDU DECIDES WHEN IT GETS THERE", [
            f"  {mod} #{number}: it asks for {asked} [{log}]"
            for log, mod, number, asked in result.not_known]),
        *_section("NOT CHECKED, their files are not here", [f"  {mod}" for mod in missing])]


def render(plan: OrderPlan, ruleset: RuleSet, context: Context | None, *, when: str,
           simulation: SimulationResult | None, constraints: str = "", choices: Sequence[str] = (),
           languages: Sequence[str] = (), hidden: Sequence[str] | None = None,
           patch: Sequence[str] = (), plain: Callable[[str], str] = str) -> str:
    """
    The whole text. `choices`: what the player had chosen, a line each.
    `hidden`: the mods the language preference `languages` hides from the
    list; None where no list was shown (the command line). `patch`: what cannot
    run on the game's patch, a line each; said when there is any. `plain` cleans a
    line of what a mod's own text may hold.
    """
    context = context or Context()
    counted, held_back = _flagged(plan, ruleset, context)
    placed = [f"  {name}: {why}" for name, _category, why in (
        *plan.by_sequence, *plan.by_kind, *plan.by_other)]
    placed += [f"  {name} [{log}]: {why}" for log, name, why in plan.no_place]
    said_of = {row[0] for row in (*plan.by_sequence, *plan.by_kind, *plan.by_other)} | {
        name for _log, name, _why in plan.no_place}
    placed += [f"  {name}: no source places it: "
               + ("left where you put it" if name in plan.stayed else "moved, see above")
               for name in dict.fromkeys(plan.unranked) if name not in said_of]
    total = sum(len(u.lines) for units in plan.logs.values() for u in units)
    lines = [
        f"Why this plan is as it is - written {when}",
        (f"{total} component(s); {len(ruleset)} rule(s) read, {plan.edges} of them tie two "
        f"chosen mods."),
        *_section(f"MOVED from where they were: {len(plan.moved)}", _moved(plan)),
        *_resolution(plan),
        *_section("STILL AGAINST A RULE", counted),
        *_weidu(simulation),
        *(_section("MADE FOR ANOTHER PATCH OF THE GAME", [f"  {line}" for line in patch])
          if patch else []),
        *_section("PLACED WITHOUT A RULE, or with no place of their own", placed),
        *_section("RULES NOT USED", _not_used(plan, ruleset, context, constraints) + held_back),
        *_section("WHAT YOU CHOSE", [f"  {line}" for line in choices],
                  "no decision, no order of your own"),
    ]
    if hidden is None:
        said = ["  the command line shows no list, so it hides none"]
    elif not languages:
        said = ["  no language chosen: no mod is hidden"]
    else:
        said = [f"  {len(hidden)} mod(s) offer none of {', '.join(languages)}"
                + (":" if hidden else ""), *(f"    {name}" for name in hidden)]
    lines += _section("HIDDEN FOR THEIR LANGUAGE", said)
    return "\n".join(plain(part) for line in lines for part in line.split("\n")) + "\n"
