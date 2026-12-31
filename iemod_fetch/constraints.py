"""
A staged mod's own install-time constraints, as rules (ADR-0025).

Community rule sets restate what a mod's tp2 already says - BWS-NG copies SCS's
`FORBID_COMPONENT ~setup-cdtweaks.tp2~ 2370` by hand into
`stratagems(4100):cdtweaks(2370,...)`. Once the mod is staged, the tp2 itself is
the better source: it travels with the version actually downloaded, and WeiDU
enforces it. Read here:

* `REQUIRE_COMPONENT` / `MOD_IS_INSTALLED`: the required component must be
  installed FIRST - an order rule, as the Infinity Orchestrator reads it - and
  must be present at all - a dependency;
* `FORBID_COMPONENT` / `NOT MOD_IS_INSTALLED`: the declaring component first,
  since WeiDU checks a FORBID only backwards, plus a warning that coexistence
  is not stated; a MUTUAL FORBID is an incompatibility;
* `REQUIRE_PREDICATE a OR b` (ADR-0082): a dependency on any of them, and an
  order rule after any one of those installed, not after each;
* EET's merge check, from the staged EET mod: the BG:EE mods it can import
  (`tbl/compatibility.tbl`) and the wrong options it fails on. A BG:EE mod not
  on that list makes the EET core refuse the merge - and with it every mod
  that needs EET.
"""
import os
import re
from dataclasses import dataclass, field
from collections.abc import Iterable

from .naming import normalize_key
from .predicates import PLANNED, Node, State, evaluate, leaves, reduce
from .rules import DEPENDS, INCOMPATIBLE, ORDER, ModSpec, Rule
from .tp2 import Tp2Component, parse_components, tp2_identity

ORIGIN = "mod tp2"
_MAX_TP2_BYTES = 8 * 1024 * 1024


@dataclass
class EetMergeRules:
    allowed: set[str] = field(default_factory=set)          # BG:EE mods EET imports
    wrong_components: set[tuple[str, int]] = field(default_factory=set)
    source: str = ""


@dataclass
class ModConstraints:
    by_mod: dict[str, dict[int, Tp2Component]] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)        # no staged tp2
    unread: int = 0                                         # predicates not understood
    undecided: int = 0                                      # what they ask is not in a plan
    eet: EetMergeRules | None = None

    def summary(self) -> str:
        count = sum(len(c) for c in self.by_mod.values())
        text = (f"{len(self.by_mod)} mod(s), {count} component(s) read from their "
                f"own tp2; {self.unread} predicate(s) not understood, "
                f"{self.undecided} that ask for a file or a variable")
        if self.missing:
            text += f"; {len(self.missing)} mod(s) not staged"
        if self.eet:
            text += f"; EET imports {len(self.eet.allowed)} BG:EE mod(s)"
        return text


def _find(root: str, name: str) -> str | None:
    """A file or directory under `root`, matched case-insensitively."""
    direct = os.path.join(root, name)
    if os.path.exists(direct):
        return direct
    try:
        for entry in os.listdir(root):
            if entry.lower() == name.lower():
                return os.path.join(root, entry)
    except OSError:
        return None
    return None


def _find_tp2(mod_dir: str, tp2_file: str) -> str | None:
    for dirpath, _dirnames, filenames in os.walk(mod_dir):
        for name in filenames:
            if name.lower() == tp2_file.lower():
                return os.path.join(dirpath, name)
    return None


def _read(path: str) -> str | None:
    try:
        if os.path.getsize(path) > _MAX_TP2_BYTES:
            return None
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def load_constraints(mods_dir: str,
                     mods: Iterable[tuple[str, str, str]]) -> ModConstraints:
    """`mods` is (key, folder, tp2 file) per planned mod; read each staged tp2."""
    result = ModConstraints()
    for key, folder, tp2_file in mods:
        if key in result.by_mod or key in result.missing:
            continue
        mod_dir = _find(mods_dir, folder)
        path = _find_tp2(mod_dir, tp2_file) if mod_dir else None
        text = _read(path) if path else None
        if text is None:
            result.missing.append(key)
            continue
        components = parse_components(text)
        result.by_mod[key] = {c.number: c for c in components}
        result.unread += sum(c.unread for c in components)
        result.undecided += sum(any(_not_known(leaf) for leaf in leaves(reduce(asked)))
                                for c in components for asked in c.conditions)
        if key == "eet" and path:
            result.eet = eet_merge_rules(os.path.dirname(path))
    return result


# What belongs at the end of an EET install: a FORBID naming one of these says
# "install me before it" and nothing else. BWS-NG classes both the same way
# (util/mod_sync/order_forbids.json); 27 of its mods carry one against EET_end.
_ORDER_ONLY = frozenset({"eetend", "bpbgtworldmap"})


def _not_known(leaf: Node) -> bool:
    return leaf.op == "unknown" or leaf.op in ("game", "not game") and any(
        evaluate(leaf, State(game)) is None for game in PLANNED)


def _any_of(condition: Node) -> tuple[list[tuple[str, int]], str] | None:
    """The components of which a condition asks for one, on whatever game, and
    what it takes instead that is not known here ("" when nothing). None when
    it asks for something else, or nothing on some game: a rule does not know
    the game it is checked on."""
    found = None
    for game in PLANNED:
        asked = reduce(condition, State(game, identity=tp2_identity))
        if asked == Node("number", (0,)):
            continue                                # never on this game
        parts = asked.args if asked.op == "any" else (asked,)
        wanted = [part.args for part in parts if part.op == "has"]
        other = [part for part in parts if part.op != "has"]
        if not wanted or any(part.op != "unknown" or part.args[0] != "variable"
                             for part in other):
            return None
        here = wanted, " or ".join(str(part.args[1]) for part in other)
        if found is not None and here != found:
            return None
        found = here
    return found


def tp2_rules(constraints: ModConstraints) -> list[Rule]:
    """
    The staged mods' own constraints as rules.

    A REQUIRE is an order rule (the required component first) plus a
    dependency. A FORBID is an ORDER rule - declaring component first - because
    WeiDU checks it only against what is already installed, and that is what
    one-sided FORBIDs mean in practice (EET: "EET should be installed BEFORE
    BP-BGT Worldmap"; Ascension forbids SCS #5900, which belongs after it).
    A MUTUAL FORBID - each side refusing the other - is an incompatibility: no
    order satisfies it. Any other one is also a coexistence warning, except
    against what closes the install (_ORDER_ONLY).
    """
    # what each component FORBIDs, its group's first's too - outside the group
    forbidding = {(mod, number, other, refused)
                  for mod, components in constraints.by_mod.items()
                  for number, component in components.items()
                  for one in (component, *((component.leader,) if component.leader else ()))
                  for other, refused in one.forbids
                  if one is component or components.get(refused, None) is None
                  or other != mod or components[refused].group != one.group}
    rules: list[Rule] = []
    for mod, components in constraints.by_mod.items():
        for number, component in components.items():
            me = ModSpec(mod, mod, frozenset({number}))
            rules += _own_rules(mod, number, me, component, f"{mod} #{number}'s own tp2",
                                forbidding)
            lead = component.leader
            if lead is not None:            # what WeiDU asks of the whole group: its order
                group = {(mod, n) for n, one in components.items() if one.group == lead.group}
                rules += _own_rules(mod, number, me, lead,
                                    f"{mod} #{number}'s group (option #{lead.number})",
                                    forbidding, order_only=True, skip=group)
    return rules


# EET's own check, EET/EET.tp2: each BG:EE log line must name a mod listed in
# tbl/compatibility.tbl, and two options are failed outright:
#   COUNT_REGEXP_INSTANCES "^~SOA[/\\]SETUP-SOA\.TP2~ #[0-9]+ #1 " num_matches
#   PATCH_IF (num_matches > 0) BEGIN PATCH_FAIL @900006 ...
_WRONG = re.compile(
    r'COUNT_REGEXP_INSTANCES\s+"\^~[^"]*?([\w-]+)\\\.TP2~ #\[0-9\]\+ #(\d+)', re.IGNORECASE)


def eet_merge_rules(eet_dir: str) -> EetMergeRules | None:
    """EET's merge check, read from a staged EET mod directory; None if absent."""
    table = _find(os.path.join(eet_dir, "tbl"), "compatibility.tbl") \
        if os.path.isdir(os.path.join(eet_dir, "tbl")) else None
    text = _read(table) if table else None
    if text is None:
        return None
    rules = EetMergeRules(source=table or "")
    for line in text.splitlines():
        first = line.split("//")[0].split()
        if first:
            rules.allowed.add(normalize_key(first[0]))
    tp2 = _find_tp2(eet_dir, "EET.tp2")
    body = _read(tp2) if tp2 else None
    if body:
        matches = list(_WRONG.finditer(body))
        for i, match in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
            if "PATCH_FAIL" in body[match.end():end].upper():
                rules.wrong_components.add(
                    (tp2_identity(match.group(1)), int(match.group(2))))
    return rules


def _own_rules(mod: str, number: int, me: ModSpec, source: Tp2Component, who: str,
               forbidding: set, order_only: bool = False,
               skip: set[tuple[str, int]] | frozenset = frozenset()) -> list[Rule]:
    """The rules of what `source` asks - the component's own tp2 flags, or
    the first of its group's, which WeiDU asks of it too (`order_only`: its
    order and its needs, not its warnings again; nothing of what it says of
    its own group, `skip`: one of a group is installed alone)."""
    rules: list[Rule] = []
    for other, wanted in source.requires:
        if (other, wanted) in skip:
            continue
        them = ModSpec(other, other, frozenset({wanted}))
        note = f"{who} requires {other} #{wanted} to be installed first"
        rules.append(Rule(ORDER, them, (me,), severity="error",
                          direction="before", message=note, origin=ORIGIN,
                          evidence="mechanism-verified"))
        rules.append(Rule(DEPENDS, me, (them,), severity="error",
                          message=note, origin=ORIGIN,
                          evidence="mechanism-verified"))
    for condition in source.conditions:
        asked = _any_of(condition)
        if asked is None:
            continue
        either, unless = asked
        either = [one for one in either if one not in skip]
        if not either:
            continue
        said = " or ".join(f"{other} #{wanted}" for other, wanted in either)
        rules.append(Rule(
            DEPENDS, me, tuple(ModSpec(other, other, frozenset({wanted}))
                               for other, wanted in either),
            # a variable the mod sets itself may stand for it: only said
            severity="note" if unless else "error", origin=ORIGIN,
            evidence="mechanism-verified",
            message=(note := f"{who} requires {said} to be "
                     f"installed first" + (f", unless {unless} (not verifiable from here)"
                                           if unless else ""))))
        if not unless:
            # after any one of them; a mod's together, or a rule for each
            # would cut the mod into as many parts
            mods = dict.fromkeys(other for other, _wanted in either)
            rules.append(Rule(
                ORDER, me, tuple(ModSpec(m, m, frozenset(n for o, n in either if o == m))
                                 for m in mods),
                severity="error", direction="after", message=note, origin=ORIGIN,
                evidence="mechanism-verified", any_of=True))
    for other, refused in source.forbids:
        if (other, refused) in skip:
            continue
        them = ModSpec(other, other, frozenset({refused}))
        if (other, refused, mod, number) in forbidding:
            if (other, refused) < (mod, number):
                continue                    # one rule per mutual pair
            rules.append(Rule(
                INCOMPATIBLE, me, (them,), severity="error", origin=ORIGIN,
                evidence="mechanism-verified",
                message=(f"{mod} #{number} and {other} #{refused} each "
                         f"FORBID the other in their own tp2s, or by the first option "
                         f"of their group: no order installs both")))
            continue
        if order_only:                      # the group's first's: it said its own warning
            rules.append(Rule(
                ORDER, me, (them,), severity="error", direction="before",
                origin=ORIGIN, evidence="mechanism-verified",
                message=f"{who} refuses to install after {other} #{refused} (FORBID): "
                        f"it goes first"))
            continue
        rules.append(Rule(
            ORDER, me, (them,), severity="error", direction="before",
            origin=ORIGIN, evidence="mechanism-verified",
            message=(f"{who} refuses to install after "
                     f"{other} #{refused} (FORBID): it goes first")))
        if other in _ORDER_ONLY:
            continue                        # nothing to choose: the order is it
        # One-sided FORBIDs mean either thing in practice: EET's means
        # "install me first", SCS #4100's against Tweaks #2370 means
        # "never together" (BWS-NG classes that pair incompatible). The
        # tp2 cannot tell them apart, so coexistence is a WARNING -
        # reported, never resolved automatically; a community rule
        # graded error is what decides.
        rules.append(Rule(
            INCOMPATIBLE, me, (them,), severity="warning", origin=ORIGIN,
            evidence="mechanism-verified",
            message=(f"{mod} #{number} FORBIDs {other} #{refused}: WeiDU "
                     f"accepts {mod} first, but its author did not say the "
                     f"two coexist - check the community rules")))
    return rules
