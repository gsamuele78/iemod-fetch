"""
Install-order, incompatibility and dependency checking.

`WeiDU.log` records exactly what is installed and in what order, so the two
questions a 148-mod build actually needs answering can be answered offline:

  * is anything installed in an order the community says breaks it?
  * are two components installed that are known to conflict?
  * is a component installed whose prerequisite is missing?

Rules come from two places, both optional:

  * **The mods themselves.** A Project Infinity `[Metadata]` ini carries
    `Before=` / `After=` lists (see modmeta.py). A mod that ships one needs no
    external data.
  * **Community rule sets** in the BigWorldSetup-Next-Generation shape
    (`data/rules/order.json`, `incompatibilities.json`, `dependencies.json`),
    ~850 rules harvested from those same ini files and from BWS.

Rule syntax, as used by those files:

    "modA(-):modB(100)|modC(1,2)"      direction: before|after   severity: error|warning

`(-)` means any component of that mod; `(100)` one; `(1,2)` a list; `|`
separates alternatives on the right-hand side. Nothing here installs, uninstalls
or reorders anything: it reports.
"""
import json
import os
import re
from dataclasses import dataclass, field, replace
from itertools import chain
from typing import (Any, Protocol)
from collections.abc import Collection, Mapping, Sequence

from .contract import stable_id
from .errors import ConfigError
from .naming import normalize_key
from .versions import is_newer, without_commit
from .weidu import IEX_CORE, STOOD_FOR

ORDER, INCOMPATIBLE, DEPENDS = "order", "incompatible", "depends"


class ModDatabaseLike(Protocol):
    """
    The only thing `Context` needs of a mod database: look a key up.

    A Protocol rather than an import, so `rules` keeps no dependency on `moddb`
    and the layering contract in .importlinter stays true.
    """

    def get(self, *names: str) -> Any: ...


@dataclass(frozen=True)
class ModSpec:
    mod: str                                   # normalised tp2 key
    display: str                               # as written in the rule
    components: frozenset | None = None     # None = any component
    every: bool = False     # all the listed components are needed, not any one

    def __str__(self) -> str:
        if self.components is None:
            return self.display
        return f"{self.display}({','.join(str(c) for c in sorted(self.components))})"


@dataclass(frozen=True)
class Rule:
    kind: str
    left: ModSpec
    right: tuple[ModSpec, ...]
    severity: str = "warning"
    direction: str | None = None            # order only: before | after
    message: str = ""
    origin: str = "rules"
    optional: bool = False      # a soft/suggested dependency, not a requirement
    # Provenance, kept structured rather than flattened into `message`, because
    # a component-level report has to show WHY a claim is believed: krion64
    # records `source` (what was read) and `evidenceLevel` (mechanism-verified
    # vs speculative), and a speculative claim must not read like a verified one.
    evidence: str = ""
    source: str = ""
    workaround: str = ""
    raw_severity: str = ""      # the upstream's own word: hard / partial / soft
    also: tuple[ModSpec, ...] = ()      # applies only if these are installed too
    # what a finding's id takes for `origin`, where the file may change
    id_origin: str = ""
    # ORDER, direction "after": after any one of `right` that is installed,
    # not after each (a tp2's "A or B", ADR-0082)
    any_of: bool = False
    # which data set states it, for a person: "krion64", "BWS-NG", "a rule file".
    # Not part of what the rule is (ADR-0086)
    dataset: str = field(default="", compare=False)
    # a record's entry that says the mod's own tp2 states it ("origin": "tp2")
    tp2_says: bool = field(default=False, compare=False)


@dataclass
class Violation:
    kind: str
    severity: str
    summary: str
    detail: str = ""
    origin: str = ""
    mods: tuple = ()          # normalised keys the finding involves
    stale_risk: str = ""      # why this finding may no longer apply
    suppressed: str = ""      # why it was withheld
    rule: Rule | None = None      # the rule that fired, for drill-down
    left_components: tuple = ()        # installed components on the left side
    right_components: tuple = ()       # installed components on the right side
    log: str = ""                      # which install this was found in

    @property
    def blocking(self) -> bool:
        return self.severity == "error" and not (self.stale_risk or self.suppressed)

    @property
    def id(self) -> str:
        """The same finding, the same id, run after run (ADR-0030)."""
        return stable_id("rule", self.kind, self.log, sorted(self.mods),
                         self.left_components, self.right_components, self.detail)


# Rule data comes from the network: no expression here may take more than one
# pass over a text, however it is written
def _other_mods(text: str) -> list[str]:
    """`text` cut at each `|` between two mods, not at one between the numbers
    of a mod's parentheses."""
    parts, end, inside = [], len(text), False
    for at in range(len(text) - 1, -1, -1):
        character = text[at]
        if character in "()":
            inside = character == ")"
        elif character == "|" and not inside:
            parts.append(text[at + 1:end])
            end = at
    return [text[:end], *reversed(parts)]


def _named(text: str) -> tuple[str, str] | None:
    """`mod(numbers)` as (mod, numbers); None when it is not written so."""
    text = text.strip()
    if not text.endswith(")"):
        return None
    body = text[:-1]
    opened = body.find("(", max(body.rfind(")") + 1, 1))
    if opened < 0:
        return None
    return body[:opened].strip(), body[opened + 1:].strip()


def _one_mod(text: str) -> bool:
    """One mod as a rule file writes it: a name, and maybe its numbers in
    parentheses."""
    text = text.strip()
    name, opened, rest = text.partition("(")
    if opened and (not rest.endswith(")") or "(" in rest or ")" in rest[:-1]):
        return False
    return (bool(name.strip()) and not any(character in name for character in "):|&")
            and not name.count('"') % 2)


def _numbers(raw: str) -> frozenset[int] | None:
    """The component numbers listed; None when one is too long to be a number.
    `3183.4.1` is a choice inside component 3183: the log records 3183."""
    found = re.findall(r"(?<![\d.])\d+", raw)
    if any(len(number) > 9 for number in found):
        return None
    return frozenset(map(int, found))


def parse_spec(text: str) -> ModSpec | None:
    match = _named(text)
    if not match:
        text = text.strip()
        return ModSpec(normalize_key(text), text) if text else None
    mod, raw = match
    if not mod:
        return None
    if raw in ("-", "*", ""):
        return ModSpec(normalize_key(mod), mod, None)
    numbers = _numbers(raw)
    if numbers is None:
        return None
    # An unparseable component list is treated as "any", which can only make
    # the rule broader - never silently drop it.
    return ModSpec(normalize_key(mod), mod, numbers or None)


_DIRECTIONS = (None, "", "before", "after")


def _severity(entry: dict, default: str) -> str:
    value = entry.get("severity")
    return value if isinstance(value, str) and value else default


def _severity_warning(entry: dict, default: str, origin: str) -> list[str]:
    value = entry.get("severity")
    if value is None or isinstance(value, str):
        return []
    return [f"{origin}: severity {value!r:.40} is not a text, read as {default}"]


def _translations(entry: dict) -> dict[str, str]:
    """An entry's texts by language; anything else in their place is no text."""
    value = entry.get("translations")
    if not isinstance(value, dict):
        return {}
    return {key: text for key, text in value.items() if isinstance(text, str)}


def parse_rule(entry: dict, kind: str, origin: str) -> Rule | None:
    entry = entry if isinstance(entry, dict) else {}
    raw = entry.get("rule")
    if not isinstance(raw, str) or ":" not in raw:
        return None
    left_text, _, right_text = raw.partition(":")
    others = [p for p in _other_mods(right_text) if p.strip()]
    if not all(map(_one_mod, (left_text, *others))):
        return None             # read as a name, it would be of a mod there is not
    left = parse_spec(left_text)
    right = tuple(s for s in map(parse_spec, others) if s)
    if not left or not right:
        return None
    # BWS-NG is a French project: `description` is usually French and an English
    # `translations.en_US` sits beside it. Preferring `description` produced a
    # report that explained conflicts in a language the operator may not read.
    if kind == ORDER and entry.get("direction") not in _DIRECTIONS:
        return None
    # `mode` speaks of the components of one mod; among `|` alternatives, any does
    if kind == DEPENDS and entry.get("mode") == "all" and len(right) == 1:
        right = (replace(right[0], every=right[0].components is not None),)
    translations = _translations(entry)
    message = (translations.get("en_US") or translations.get("en")
               or entry.get("description") or "")
    if not message and translations:
        message = next(iter(translations.values()), "")
    return Rule(kind=kind, left=left, right=right,
                severity=_severity(entry, "warning"),
                direction=entry.get("direction"), message=message, origin=origin,
                # BWS-NG rarely grades its claims, but an entry that does must
                # keep the grade: automatic resolution refuses a speculative one.
                evidence=str(entry.get("evidenceLevel") or ""),
                source=str(entry.get("source") or ""),
                optional=bool(entry.get("optional")))


def _listed_rules(entry: Any, kind: str, origin: str) -> list[Rule] | None:
    """The rules one entry of a rule file states; None if it cannot be read.

    BWS-NG's rule files use the notation of its mod records - several sides,
    `&`, `|` on either side, quoted names - so what the plain form does not
    read is read as a record's entry is, graded and named as a rule file's."""
    plain = parse_rule(entry, kind, origin)
    if plain:
        return [plain]
    if not isinstance(entry, dict):
        return None
    rules = _bws_entry(kind, {**entry, "severity": _severity(entry, "warning")}, origin)
    if rules is None:
        return None
    translations = _translations(entry)
    message = (translations.get("en_US") or translations.get("en")
               or str(entry.get("description") or "") or next(iter(translations.values()), ""))
    # the id stays the records' "BWS-NG mod records": what 4.5.0 showed for these
    # pairs came from there, and a saved decision names it
    return [replace(rule, message=message,
                    evidence=str(entry.get("evidenceLevel") or ""),
                    source=str(entry.get("source") or "")) for rule in rules]


@dataclass(frozen=True)
class ComponentNote:
    """
    A known issue a catalogue records against a mod, not against a pair.

    krion64's `ki` entries hold things no pairwise rule can express: a global
    engine limit, a component that tanks performance, a namespace clash that
    only shows up in a log. 58 of them across 38 mods, 18 pinned to specific
    component numbers. They are advice, never a blocker.
    """
    mod: str
    display: str
    components: frozenset | None
    severity: str
    summary: str
    workaround: str = ""
    evidence: str = ""
    forum: str = ""
    origin: str = ""
    # what the installer would print if the problem showed up: nothing reads an
    # installation's output, so such a note is a possible problem, not a finding
    pattern: str = ""
    graded: str = ""                # the source's own word: "critical" is said


@dataclass
class RuleSet:
    rules: list[Rule] = field(default_factory=list)
    notes: list[ComponentNote] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    updated: str | None = None          # newest mtime of the rule files
    age_days: int | None = None
    undirected: int = 0                    # order-sensitive pairs with no direction
    _newest: float | None = None
    # a mod's own ini: (Type, After), by folder - where to put a mod that no
    # catalogue places (ADR-0085)
    ini_places: dict[str, tuple[str, tuple[str, ...]]] = field(default_factory=dict)
    # the keys of the mods whose kind is portraits (kinds.py), where known
    portraits: frozenset[str] = frozenset()

    def __len__(self) -> int:
        return len(self.rules)

    @classmethod
    def from_mapping(cls, payload, kind: str, origin: str) -> RuleSet:
        entries = payload.get("rules", payload) if isinstance(payload, dict) else payload
        if not isinstance(entries, list):
            raise ConfigError(f"{origin}: expected a list of rules")
        out = cls()
        for place, entry in enumerate(entries, 1):
            rules = _listed_rules(entry, kind, origin)
            if rules is not None:
                out.rules.extend(rules)
                out.warnings.extend(_severity_warning(entry, "warning", origin))
            else:
                out.warnings.append(
                    f"{origin}: skipped unparseable rule {place}: {entry!r:.120}")
        return out

    @classmethod
    def load_file(cls, path: str, kind: str | None = None) -> RuleSet:
        try:
            with open(path, encoding="utf-8") as fh:
                payload = json.load(fh)
        except OSError as exc:
            raise ConfigError(f"cannot read rules {path}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ConfigError(f"{path} is not valid JSON: {exc}") from exc

        origin = os.path.basename(path)
        if _bws_sections(payload) is not None:
            return _bws_record_rules(payload, origin)._said_by("BWS-NG")
        forge = mod_forge_record(payload) if origin.lower() == "mod-forge.json" else None
        if forge is not None:
            rules, skipped, notes = _krion_rules(forge, f"{forge['t']}/mod-forge.json")
            return cls(rules=rules, notes=notes, undirected=skipped)._said_by(
                "Infinity Mod Forge")
        if looks_like_krion(payload):
            rules, skipped, notes = _krion_rules(payload, origin)
            return cls(rules=rules, notes=notes, undirected=skipped)._said_by("krion64")
        return cls.from_mapping(payload, kind or _kind_from_filename(path), origin)._said_by(
            "a rule file")

    def _said_by(self, dataset: str) -> RuleSet:
        self.rules = [replace(rule, dataset=dataset) for rule in self.rules]
        return self

    @classmethod
    def load(cls, paths: Sequence[str]) -> RuleSet:
        """
        Load rule data, auto-detecting the shape.

        Two community formats are understood: rule-list files
        (BigWorldSetup-Next-Generation `data/rules/*.json`) and per-mod records
        with inline conflicts (krion64 `data/mods/*.json`).

        BWS-NG also keeps rules in each mod's record, `data/mods/*.json` under
        `rules`: a `rules` directory with a `mods` directory beside it is read
        with those, as BWS-NG itself reads them.
        """
        combined = cls()
        for path in paths or ():
            targets = [path]
            if os.path.isdir(path):
                targets = [os.path.join(path, n) for n in sorted(os.listdir(path))
                           if n.lower().endswith(".json") and not n.startswith("_")]
            records, unreadable = _bws_records_beside(path)
            combined.warnings.extend(unreadable)
            start = curated = len(combined.rules)
            parts = chain(
                ((target, cls.load_file(target)) for target in targets),
                ((target, _bws_record_rules(payload, os.path.basename(target)))
                 for target, payload in records))
            for index, (target, part) in enumerate(parts):
                combined.rules.extend(part.rules)
                combined.notes.extend(part.notes)
                combined.warnings.extend(part.warnings)
                combined.undirected += part.undirected
                if index < len(targets):
                    curated = len(combined.rules)
                try:
                    stamp = os.path.getmtime(target)
                except OSError:
                    continue
                if combined._newest is None or stamp > combined._newest:
                    combined._newest = stamp
            if records:
                combined.rules[start:] = [replace(rule, dataset="BWS-NG")
                                          for rule in combined.rules[start:]]
                # BWS-NG's own set only: another source's two statements of a
                # pair each carry their own severity and reason.
                combined.rules[start:] = _drop_repeated(combined.rules[start:],
                                                        curated - start)
        if combined._newest:
            import time
            combined.updated = time.strftime("%Y-%m-%d", time.gmtime(combined._newest))
            combined.age_days = int((time.time() - combined._newest) // 86400)
        return combined

    def add_metadata_order(self, folder: str, before, after,
                           origin: str = "mod ini", type_: str | None = None) -> None:
        """Fold a mod's own Before/After lists into the rule set."""
        self.ini_places[normalize_key(folder)] = (type_ or "", tuple(after or ()))
        me = ModSpec(normalize_key(folder), folder, None)
        for other in before or ():
            self.rules.append(Rule(
                ORDER, me, (ModSpec(normalize_key(other), other, None),),
                severity="warning", direction="before",
                message=f"{folder}'s own metadata requires it before {other}",
                origin=origin))
        for other in after or ():
            self.rules.append(Rule(
                ORDER, me, (ModSpec(normalize_key(other), other, None),),
                severity="warning", direction="after",
                message=f"{folder}'s own metadata requires it after {other}",
                origin=origin))


# ---------------------------------------------------------------- krion64
# A second community data set (krion64.github.io) keeps one JSON per mod with
# `conflicts` and `dependencies` inline, using short field names: `t` is the tp2
# name, `n` the display name, `v` the version, `ord` the install-order category.
_KRION_CONFLICT_SEVERITY = {"hard": "error", "partial": "warning", "soft": "warning"}
_KRION_DEPENDENCY_SEVERITY = {"hard": "error", "soft": "warning"}
_COMPONENT_NUMBERS = re.compile(r"#(\d+)")


def _krion_spec(name, comps_text) -> ModSpec | None:
    # Community JSON is not schema-checked upstream: a `with` field can be null,
    # a number, or a list. Anything that is not a usable name is not a rule.
    if not isinstance(name, str) or not name:
        return None
    text = comps_text if isinstance(comps_text, str) else ""
    numbers = {int(n) for n in _COMPONENT_NUMBERS.findall(text)}
    return ModSpec(normalize_key(name), name, frozenset(numbers) if numbers else None)


# krion64 splits its pairwise claims in two. `conflicts` are things it stands
# behind; `advisories` are "these two touch the same thing, look at it". Reading
# only the first loses ~2,000 component-level observations; reading the second at
# the same weight would drown the real findings. They are loaded at note level.
_KRION_ADVISORY_SEVERITY = {"hard": "warning", "partial": "note", "soft": "note"}


def _krion_conflict_entries(record: dict):
    for entry in record.get("conflicts") or []:
        yield entry, _KRION_CONFLICT_SEVERITY, "warning"
    for entry in record.get("advisories") or []:
        yield entry, _KRION_ADVISORY_SEVERITY, "note"


_KRION_NOTE_SEVERITY = {"critical": "error", "error": "error",
                        "warning": "warning", "info": "note"}


# krion64's note on EEex was written before patch 2.7 came out, and tells the
# player to stay on 2.6.6: EEex's own README lists 2.7 since v1.1.0 (read on
# 2026-12-30, ADR-0084). Only that note is put right.
# the note's own sentence, whole: a later note that says "until EEex is
# updated" of another patch is left as it is
_EEEX_BEFORE_2_7 = ("Until EEex is updated, ALL EEex-dependent mods will be non-functional "
                    "on v2.7")
_EEEX_SINCE_2_7 = ("EEex 1.1.0 or newer works on patch 2.7, older ones do not (EEex's own "
                   "README). krion64 still records the warning written before the patch.")


def _krion_notes(record: dict, origin: str) -> list[ComponentNote]:
    me = record.get("t")
    if not isinstance(me, str) or not me:
        return []
    out = []
    for entry in record.get("ki") or []:
        if not isinstance(entry, dict):
            continue
        summary = entry.get("description") or ""
        if not summary:
            continue
        numbers = entry.get("components")
        components = (frozenset(int(n) for n in numbers)
                      if isinstance(numbers, list) and numbers else None)
        said = entry
        if normalize_key(me) == "eeex" and _EEEX_BEFORE_2_7 in summary:
            said = {**entry, "severity": "info", "workaround": "", "evidenceLevel": ""}
            summary = _EEEX_SINCE_2_7
        out.append(ComponentNote(
            mod=normalize_key(me), display=me, components=components,
            severity=_KRION_NOTE_SEVERITY.get(
                str(said.get("severity") or ""), "warning"),
            summary=summary, workaround=said.get("workaround") or "",
            evidence=said.get("evidenceLevel") or "",
            forum=said.get("forum") or "", origin=origin,
            pattern=str(said.get("pattern") or ""),
            graded=str(said.get("severity") or "")))
    return out


def _krion_rules(record: dict, origin: str) -> tuple[list[Rule], int, list[ComponentNote]]:
    """Turn one krion64 mod record into rules. Returns (rules, skipped, notes)."""
    me = record.get("t")
    if not me:
        return [], 0, []
    out, skipped = [], 0

    for entry, severities, default_severity in _krion_conflict_entries(record):
        if not isinstance(entry, dict):
            continue
        left = _krion_spec(me, entry.get("myComps"))
        right = _krion_spec(entry.get("with"), entry.get("theirComps"))
        if not left or not right:
            continue
        severity = severities.get(str(entry.get("severity") or ""),
                                  default_severity)
        message = entry.get("reason") or ""
        evidence = entry.get("evidenceLevel") or ""
        provenance = {"evidence": str(evidence),
                      "source": str(entry.get("source") or ""),
                      "workaround": str(entry.get("workaround") or ""),
                      "raw_severity": str(entry.get("severity") or "")}
        if evidence:
            message = f"{message} [{evidence}]".strip()

        if entry.get("orderOnly"):
            direction = ("before" if entry.get("before") else
                         "after" if entry.get("after") else None)
            if not direction:
                # "these two are order-sensitive" without saying which way round
                # cannot be checked. Counting them beats inventing a direction.
                skipped += 1
                continue
            out.append(Rule(
                ORDER, left, (right,), severity="warning", direction=direction,
                message=message, origin=origin,
                evidence=provenance["evidence"], source=provenance["source"],
                workaround=provenance["workaround"],
                raw_severity=provenance["raw_severity"]))
        else:
            out.append(Rule(
                INCOMPATIBLE, left, (right,), severity=severity,
                message=message, origin=origin,
                evidence=provenance["evidence"], source=provenance["source"],
                workaround=provenance["workaround"],
                raw_severity=provenance["raw_severity"]))

    for entry in record.get("dependencies") or []:
        if not isinstance(entry, dict):
            continue
        left = _krion_spec(me, entry.get("myComps"))
        right = _krion_spec(entry.get("requires"), entry.get("requiresComps"))
        if not left or not right:
            continue
        soft = entry.get("type") != "hard"
        out.append(Rule(
            DEPENDS, left, (right,),
            severity=_KRION_DEPENDENCY_SEVERITY.get(
                str(entry.get("type") or ""), "warning"),
            message=entry.get("reason") or "", origin=origin, optional=soft))
    return out, skipped, _krion_notes(record, origin)


def mod_forge_record(payload) -> dict | None:
    """
    An author's own `mod-forge.json` (Infinity Mod Forge's per-mod format, in
    the mod's repository root), as the krion64 record it is a public form of:
    `tp2`, `conflicts` (mod, severity, myComponents, theirComponents),
    `dependencies` (mod, type) and `knownIssues`. None if it is not one.
    """
    if not (isinstance(payload, dict) and isinstance(payload.get("tp2"), str)
            and isinstance(payload.get("components"), list)):
        return None

    def entries(key):
        value = payload.get(key)
        return [e for e in value if isinstance(e, dict)] if isinstance(value, list) else []
    return {
        "t": payload["tp2"],
        "conflicts": [{"with": e.get("mod"), "severity": e.get("severity"),
                       "reason": e.get("reason") or "", "myComps": _forge_components(e.get("myComponents")),
                       "theirComps": _forge_components(e.get("theirComponents")),
                       "source": "the mod's own mod-forge.json"}
                      for e in entries("conflicts")],
        "dependencies": [{"requires": e.get("mod"), "type": e.get("type"),
                          "reason": e.get("reason") or "",
                          "myComps": _forge_components(e.get("myComponents")),
                          "requiresComps": _forge_components(e.get("theirComponents"))}
                         for e in entries("dependencies")],
        "ki": [{"description": e.get("description"), "severity": e.get("severity"),
                "workaround": e.get("workaround"), "components": e.get("components"),
                "forum": e.get("forum")} for e in entries("knownIssues")],
    }


def _forge_components(value) -> str | None:
    """krion64's "#0 #1" from what an author writes: that text, a number or a list."""
    if isinstance(value, str):
        return value
    items = value if isinstance(value, list) else [value]
    numbers = [f"#{v}" for v in items
               if (isinstance(v, int) and not isinstance(v, bool) and v >= 0)
               or (isinstance(v, str) and v.isdigit())]
    return " ".join(numbers) or None


def looks_like_krion(payload) -> bool:
    return (isinstance(payload, dict) and "t" in payload
            and ("conflicts" in payload or "dependencies" in payload
                 or "ord" in payload))


# ---------------------------------------------------- BWS-NG's per-mod rules
# Since BWS-NG 1.0.0-beta a mod record carries its own rules, made from the
# mod's tp2 and ini. The notation is read as BWS-NG reads it: `:` between sides,
# `|` any of, `&` all of, `mode: all` every listed component.
_BWS_SECTIONS = {"order": ORDER, "incompatibilities": INCOMPATIBLE,
                 "dependencies": DEPENDS}


def _bws_sections(payload) -> dict | None:
    """A BWS-NG mod record's `rules`, or None if `payload` is not such a record."""
    if not isinstance(payload, dict):
        return None
    sections = payload.get("rules")
    if isinstance(sections, dict) and ("tp2" in payload
                                       or set(sections) & set(_BWS_SECTIONS)):
        return sections
    return None


def _bws_records_beside(path: str) -> tuple[list[tuple[str, dict]], list[str]]:
    """
    The mod records that carry rules, next to a BWS-NG `rules` directory, and
    a warning for each file there that cannot be read.
    """
    folder = os.path.normpath(path)
    mods = os.path.join(os.path.dirname(folder), "mods")
    records: list[tuple[str, dict]] = []
    warnings: list[str] = []
    if os.path.basename(folder) != "rules" or not os.path.isdir(mods):
        return records, warnings
    for name in sorted(os.listdir(mods)):
        if not name.lower().endswith(".json") or name.startswith("_"):
            continue
        target = os.path.join(mods, name)
        try:
            with open(target, encoding="utf-8") as fh:
                payload = json.load(fh)
        except (OSError, ValueError) as exc:
            warnings.append(f"cannot read rules {target}: {exc}")
            continue
        if _bws_sections(payload) is not None:
            records.append((target, payload))
        elif (isinstance(payload, dict) and isinstance(payload.get("rules"), dict)
              and payload["rules"]):
            warnings.append(f"{name}: skipped, no known rules section and no tp2")
    return records, warnings


def _split_unquoted(text: str, delimiter: str) -> list[str]:
    """`text` cut at each `delimiter` outside a quoted mod name."""
    parts, start, quoted = [], 0, False
    for at, character in enumerate(text):
        if character == '"':
            quoted = not quoted
        if character == delimiter and not quoted:
            parts.append(text[start:at])    # a slice: adding to a text copies it
            start = at + 1
    parts.append(text[start:])
    return parts


def _bws_spec(text: str) -> ModSpec | None:
    text = text.strip()
    if text.startswith('"'):
        mod, _, rest = text[1:].partition('"')
        rest = rest.strip()
        if not (rest.startswith("(") and rest.endswith(")")):
            return None
        raw = rest[1:-1].strip()
    else:
        match = _named(text)
        if not match:
            return None
        mod, raw = match
        if any(character in mod for character in '()"'):
            return None         # `y(1),z(2)`: two mods run together, not a name
    numbers = _numbers(raw)
    if numbers is None or not mod or (raw not in ("-", "*", "") and not numbers):
        return None
    return ModSpec(normalize_key(mod), mod, numbers or None)


def _bws_side(text: str) -> tuple[list[ModSpec], bool] | None:
    """One side's mods, and whether all of them are meant (`&`)."""
    alls, anys = _split_unquoted(text, "&"), _split_unquoted(text, "|")
    if len(alls) > 1 and len(anys) > 1:
        return None
    every = len(alls) > 1
    specs = [_bws_spec(part) for part in (alls if every else anys)]
    out = [spec for spec in specs if spec is not None]
    return (out, every) if len(out) == len(specs) else None


def _without_self(left: ModSpec, right: ModSpec) -> list[tuple[ModSpec, ModSpec]]:
    """A component listed on both sides does not conflict with, or need, itself."""
    if left.mod != right.mod or not left.components or not right.components:
        return [(left, right)]
    both = left.components & right.components
    parts = [(left.components - both, right.components)]
    parts += [(frozenset({n}), right.components - {n}) for n in sorted(both)]
    return [(replace(left, components=a), replace(right, components=b))
            for a, b in parts if a and b]


def _bws_entry(kind: str, entry: dict, origin: str) -> list[Rule] | None:
    """The rules one entry states, or None if it cannot be read."""
    text = entry.get("rule") if isinstance(entry, dict) else None
    if not isinstance(text, str):
        return None
    read = [_bws_side(part) for part in _split_unquoted(text, ":")]
    sides = [side for side in read if side is not None]
    if len(sides) != len(read) or len(sides) < 2:
        return None
    translations = _translations(entry)
    # who says it, where the entry has no words of its own
    named = {"ini": "declared in the INI of", "tp2": "declared in the TP2 of"}
    source = entry.get("origin")
    declared = named.get(str(source)) or (f"from {source}, in the record of" if source
                                     else "in the record of")
    common: dict = {
        "kind": kind, "severity": _severity(entry, "error"),
        "origin": origin, "tp2_says": source == "tp2",
        # a record may be renamed, and either mod's may state a pair: a
        # finding's id names no file (the report still does)
        "id_origin": "BWS-NG mod records",
        "message": (translations.get("en_US") or str(entry.get("description") or "")
                    or f"{declared} {origin.removesuffix('.json')}")}

    if kind == INCOMPATIBLE:
        if any(every for _specs, every in sides):
            return None
        return [Rule(left=a, right=(b,), **common)
                for i, (lefts, _) in enumerate(sides)
                for rights, _ in sides[i + 1:]
                for one in lefts for other in rights
                for a, b in _without_self(one, other)]

    if len(sides) != 2 or (kind == ORDER and entry.get("direction") not in _DIRECTIONS):
        return None
    (sources, all_sources), (targets, all_targets) = sides
    if kind == ORDER:
        # An order places each component: `&` sources are each a source.
        return [Rule(left=source, right=tuple(targets),
                     direction=entry.get("direction") or "before", **common)
                for source in sources]
    lefts = ([(sources[0], tuple(sources[1:]))] if all_sources
             else [(source, ()) for source in sources])

    # `mode` speaks of the components of a mod; among `|` alternatives, any does.
    if entry.get("mode") == "all" and (all_targets or len(targets) == 1):
        targets = [replace(t, every=t.components is not None) for t in targets]
    needed = [(t,) for t in targets] if all_targets else [tuple(targets)]
    common["optional"] = bool(entry.get("optional"))
    out = []
    for left, also in lefts:
        for right in needed:
            if len(right) == 1:
                out += [Rule(left=a, right=(b,), also=also, **common)
                        for a, b in _without_self(left, right[0])]
            else:
                out.append(Rule(left=left, right=right, also=also, **common))
    return out


def _bws_record_rules(record: dict, origin: str) -> RuleSet:
    out = RuleSet()
    for section, entries in (_bws_sections(record) or {}).items():
        if section not in _BWS_SECTIONS:
            out.warnings.append(f"{origin}: skipped unknown rules section {section!r}")
            continue
        for entry in entries if isinstance(entries, list) else [entries]:
            rules = _bws_entry(_BWS_SECTIONS[section], entry, origin)
            if rules is None:
                out.warnings.append(f"{origin}: skipped unparseable rule {entry!r:.80}")
            else:
                out.rules.extend(rules)
                out.warnings.extend(_severity_warning(entry, "error", origin))
    return out


def _side_key(spec: ModSpec) -> tuple[str, list[int]]:
    return spec.mod, sorted(spec.components or ())


def _sides_as_stated(files: list[Rule]) -> dict:
    """{two mods: the one a rule file names first}, of the plain statements."""
    out: dict = {}
    for rule in files:
        if rule.kind == INCOMPATIBLE and len(rule.right) == 1 and not rule.id_origin:
            out.setdefault(frozenset({rule.left.mod, rule.right[0].mod}), rule.left.mod)
    return out


def _keep_who_says(kept: list[Rule], at: int, dropped: Rule) -> None:
    """That the mod's own tp2 states it stays with the statement kept."""
    if dropped.tp2_says:
        kept[at] = replace(kept[at], tp2_says=True)


def _keep_words(kept: list[Rule], at: int, dropped: Rule) -> None:
    """A file's statement in the records' notation takes the words of the first
    record that repeats it: what was shown for the pair before it was read."""
    if kept[at].id_origin:
        kept[at] = replace(kept[at], message=dropped.message)


def _drop_repeated(rules: list[Rule], curated: int) -> list[Rule]:
    """
    Both mods' records may state one conflict, from either end, and a rule file
    may state it too. `Finding.id` hashes the two sides and a saved decision
    names it, so their order must not move:

    * the first `curated` rules, the files', are kept as written;
    * a record's rule is turned by its sides alone (or as a file states the
      same two mods), never by which record was read first, and an equal
      statement is dropped.
    """
    seen: dict = {}                 # the two sides: where the one kept stands
    curated_left = _sides_as_stated(rules[:curated])
    kept: list[Rule] = []
    worded: set = set()
    for index, stated in enumerate(rules):
        rule = stated
        if rule.kind == INCOMPATIBLE and len(rule.right) == 1:
            left, right = rule.left, rule.right[0]
            mods = frozenset({left.mod, right.mod})
            key = frozenset({(left.mod, left.components), (right.mod, right.components)})
            if index >= curated and key in seen:
                _keep_who_says(kept, seen[key], stated)
                if seen[key] < curated and stated.id_origin and key not in worded:
                    worded.add(key)
                    _keep_words(kept, seen[key], stated)
                continue
            # a file's statement in the records' notation is turned as a
            # record's is, and kept
            if index >= curated or stated.id_origin:
                first = curated_left.get(mods)
                turn = (left.mod != first if first and left.mod != right.mod
                        else _side_key(right) < _side_key(left))
                if turn:
                    rule = replace(stated, left=right, right=(left,))
            seen.setdefault(key, len(kept))
        kept.append(rule)
    return kept


def _kind_from_filename(path: str) -> str:
    name = os.path.basename(path).lower()
    if "incompat" in name:
        return INCOMPATIBLE
    if "depend" in name:
        return DEPENDS
    return ORDER


def _tp2_stem(tp2_file: str) -> str:
    """`SETUP-EEFIXPACK.TP2` -> `EEFIXPACK`; `EET_end.tp2` -> `EET_end`."""
    import os
    stem = os.path.splitext(os.path.basename(tp2_file.replace("\\", "/")))[0]
    return stem[6:] if stem.lower().startswith("setup-") else stem


# ----------------------------------------------------------------- the install
@dataclass
class Install:
    """
    What ONE WeiDU log says is installed, and in what order.

    One log is one game install. Two logs (an EET game and a BGEE game) are two
    separate installs: a mod in one neither conflicts with nor orders against a
    mod in the other, so they must never be merged before checking.
    """
    label: str = "WeiDU.log"
    components: dict[str, set] = field(default_factory=dict)      # key -> {index}
    positions: dict[str, dict[int, int]] = field(default_factory=dict)  # key -> {comp: line}
    display: dict[str, str] = field(default_factory=dict)         # key -> folder name
    labels: dict[str, dict[int, str]] = field(default_factory=dict)  # key -> {comp: name}

    @classmethod
    def from_log(cls, parsed, label: str = "WeiDU.log") -> Install:
        install = cls(label=label)
        line = 0
        for key in parsed.order:
            mod = parsed.mods[key]
            folder_key = normalize_key(mod.folder)
            install.display.setdefault(folder_key, mod.folder)
            for component in mod.components:
                # Rules name a mod by its tp2, not by its folder, and the two
                # part company where one folder ships several tp2s: EET_end
                # lives in `eet\`, so keyed by folder alone every EET_end rule
                # silently matched nothing. Register both keys.
                keys = [folder_key]
                stem = normalize_key(_tp2_stem(component.tp2_file))
                if stem and stem != folder_key:
                    keys.append(stem)
                    install.display.setdefault(
                        stem, _tp2_stem(component.tp2_file))
                # The log already names every component the operator installed
                # ("// Allow Thieving in Heavy Armor"). That is a better source
                # than any catalogue: it is their install, not a description of
                # some version of the mod.
                label = (component.comment or "").split(" : ")[0].strip()
                # The log's own line, not a counter over the parser's per-mod
                # grouping: grouped, every component of a mod looked adjacent,
                # and a mod split across the order could never be judged.
                at = component.line or line
                for target in keys:
                    install.components.setdefault(target, set()).add(component.index)
                    install.positions.setdefault(target, {}).setdefault(
                        component.index, at)
                    if label:
                        install.labels.setdefault(target, {}).setdefault(
                            component.index, label)
                line += 1
        return install

    def matched(self, spec: ModSpec) -> set | None:
        installed = self.components.get(spec.mod)
        if not installed:
            return None
        if spec.components is None:
            return set(installed)
        if spec.every and not spec.components <= installed:
            return None
        overlap = installed & set(spec.components)
        return overlap or None

    def met(self, spec: ModSpec) -> tuple[str, set] | None:
        """What satisfies a need of `spec`: (mod, components). IEX's core does
        for EEex's component 0, or for EEex as a whole (ADR-0088)."""
        found = self.matched(spec)
        if found:
            return spec.mod, found
        mod, number = IEX_CORE
        if number in self.components.get(mod, ()) and _stands(spec):
            return mod, {number}
        return None

    def lines_of(self, spec: ModSpec, components: set) -> list[int]:
        """The log lines the given components of `spec` were installed at."""
        table = self.positions.get(spec.mod, {})
        return [table[c] for c in components if c in table]

    def position(self, spec: ModSpec, components: set) -> int:
        table = self.positions.get(spec.mod, {})
        return min((table[c] for c in components if c in table), default=0)

    def name(self, spec: ModSpec) -> str:
        return self.display.get(spec.mod, spec.display)

    def component_label(self, key: str, component: int) -> str:
        """What the log called this component, or '' if it did not say."""
        return self.labels.get(key, {}).get(component, "")


@dataclass
class Context:
    """
    What is known about the install beyond the log, used to judge whether a rule
    is still current.

    `installed_versions` comes from each mod's own .tp2; `baseline` is the mod
    database the rule set was built from. A rule carries no version qualifier,
    so this is the only way to notice that it predates what you have.
    """
    installed_versions: dict[str, str] = field(default_factory=dict)
    baseline: ModDatabaseLike | None = None  # moddb.ModDatabase or None
    suppressions: list[dict] = field(default_factory=list)
    mods_with_own_ini: set = field(default_factory=set)
    include_optional: bool = False                # report soft dependencies too

    def baseline_version(self, key: str) -> str | None:
        if self.baseline is None:
            return None
        record = self.baseline.get(key)
        return without_commit(getattr(record, "version", None) or "") or None

    def stale_note(self, keys) -> str:
        """A rule is suspect when a mod it names is newer than the rules' baseline."""
        notes = []
        for key in keys:
            installed = self.installed_versions.get(key)
            recorded = self.baseline_version(key)
            if installed and recorded and is_newer(installed, recorded):
                notes.append(f"{key} {installed} installed, the rules' source knows "
                             f"{recorded}")
        if not notes:
            return ""
        return ("this rule may be out of date - " + "; ".join(notes)
                + ". Check the mod's changelog before acting on it.")

    def suppression(self, kind: str, keys) -> str:
        wanted = set(keys)
        for entry in self.suppressions:
            if entry.get("kind") and entry["kind"] != kind:
                continue
            mods = {normalize_key(m) for m in entry.get("mods", [])}
            if mods and mods != wanted:
                continue
            versions = entry.get("verified_version") or {}
            for mod, minimum in versions.items():
                have = self.installed_versions.get(normalize_key(mod))
                if not have or is_newer(have, minimum) is False:
                    break                        # not yet on the fixed version
            else:
                reason = entry.get("reason") or "suppressed by your overrides file"
                when = entry.get("verified_on")
                return f"{reason}" + (f" (verified {when})" if when else "")
        return ""


def load_suppressions(path: str | None) -> list[dict]:
    """User-recorded 'this rule no longer applies' decisions."""
    if not path:
        return []
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except OSError as exc:
        raise ConfigError(f"cannot read suppressions {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from exc
    entries = raw.get("suppressions", raw) if isinstance(raw, dict) else raw
    if not isinstance(entries, list):
        raise ConfigError(f"{path}: expected a list of suppressions")
    return [e for e in entries if isinstance(e, dict)]


def check_all(installs: Sequence[Install], ruleset: RuleSet,
              context: Context | None = None, every: bool = False) -> list[Violation]:
    """Check each install separately and label findings by the log they came from.
    `every`: one violation for each rule broken, for the conflict report."""
    out = []
    multiple = len(installs) > 1
    for install in installs:
        for violation in check(install, ruleset, context, every):
            if multiple:
                violation.origin = f"{install.label} / {violation.origin}"
                violation.summary = f"[{install.label}] {violation.summary}"
            out.append(violation)
    return _dedupe(out, every)


def _stands(spec: ModSpec) -> bool:
    """Whether IEX's core answers for what `spec` names (ADR-0088)."""
    wanted = spec.components
    return spec.mod == STOOD_FOR[0] and (
        wanted is None or wanted == {STOOD_FOR[1]}
        or (STOOD_FOR[1] in wanted and not spec.every))


def order_rules_for(rules: list[Rule], components: Mapping[str, Collection[int]],
                    whole: bool = False) -> list[Rule]:
    """
    `rules` as they hold where IEX's core is and EEex is not: an order rule on
    EEex is one on IEX, which has to be there as early (ADR-0088). `components`:
    what there is, {mod: numbers}.

    It is a rule on IEX's core: that is what stands for EEex. With `whole` it is
    one on all of IEX: for what decides where a mod is cut in parts, since
    standing for EEex is no reason to cut it. Between IEX and EEex it says
    nothing once one is the other.
    """
    mod, number = IEX_CORE
    if number not in components.get(mod, ()) or components.get(STOOD_FOR[0]):
        return rules
    iex = ModSpec(mod, "IEX, for EEex", None if whole else frozenset({number}))
    out = []
    for rule in rules:
        if rule.kind == ORDER:
            left = iex if _stands(rule.left) else rule.left
            right = tuple(iex if _stands(spec) else spec for spec in rule.right)
            if left.mod == mod:
                right = tuple(spec for spec in right if spec is not iex
                              and not (left is iex and spec.mod == mod))
                if not right:
                    continue
            out.append(replace(rule, left=left, right=right))
        else:
            out.append(rule)
    return out


def core_first(components: Mapping[str, Collection[int]]) -> list[Rule]:
    """IEX's other components need its core: its tp2 may not be here to say so."""
    mod, number = IEX_CORE
    rest = frozenset(components.get(mod, ())) - {number}
    return [Rule(ORDER, ModSpec(mod, "IEX", frozenset({number})), (ModSpec(mod, "IEX", rest),),
                 "error", "before", "IEX's other components need its core",
                 "IEX")] if rest else []


def check(install: Install, ruleset: RuleSet,
          context: Context | None = None, every: bool = False) -> list[Violation]:
    """Evaluate every rule against the install. Reports; never changes anything."""
    context = context or Context()
    violations: list[Violation] = []
    for rule in order_rules_for(applicable(ruleset, context), install.components):
        left_hit = install.matched(rule.left)
        if left_hit is None or any(install.matched(spec) is None for spec in rule.also):
            continue
        rights = rule.right
        if rule.any_of:
            # broken when all of them come later: said of the nearest
            lines = {spec: install.lines_of(spec, install.matched(spec) or set())
                     for spec in rights}
            found = [spec for spec in rights if lines[spec]]
            mine = min(install.lines_of(rule.left, left_hit), default=0)
            if not found or min(min(lines[spec]) for spec in found) < mine:
                continue
            rights = (min(found, key=lambda spec: min(lines[spec])),)
        for right in rights:
            right_hit = install.matched(right)

            if rule.kind == DEPENDS:
                continue                    # handled below, across alternatives
            if right_hit is None:
                continue

            if rule.kind == INCOMPATIBLE:
                if rule.left.mod == right.mod:
                    summary = (f"{install.name(rule.left)} has components that "
                               f"conflict with each other")
                else:
                    summary = (f"{install.name(rule.left)} and "
                               f"{install.name(right)} are incompatible")
                violations.append(Violation(
                    INCOMPATIBLE, rule.severity, summary,
                    _pair_detail(install, rule.left, left_hit, right, right_hit,
                                 rule.message),
                    rule.origin, mods=(rule.left.mod, right.mod), rule=rule,
                    left_components=tuple(sorted(left_hit)),
                    right_components=tuple(sorted(right_hit)),
                    log=install.label))
            elif rule.kind == ORDER and rule.direction:
                # Every named component, not just the first: a mod split
                # across the order can have one part on each side of the other
                # mod, and comparing first lines hid the part on the wrong side.
                left_lines = install.lines_of(rule.left, left_hit)
                right_lines = install.lines_of(right, right_hit)
                if not left_lines or not right_lines:
                    continue
                if rule.direction == "before":
                    left_at, right_at = max(left_lines), min(right_lines)
                    wrong = left_at > right_at
                else:
                    left_at, right_at = min(left_lines), max(right_lines)
                    wrong = left_at < right_at
                if wrong:
                    violations.append(Violation(
                        ORDER, rule.severity,
                        _order_summary(install, rule, right, left_hit, right_hit),
                        _order_detail(install, rule, left_at, right_at, right),
                        rule.origin, mods=(rule.left.mod, right.mod), rule=rule,
                        left_components=tuple(sorted(left_hit)),
                        right_components=tuple(sorted(right_hit)),
                        log=install.label))

        if rule.kind == DEPENDS:
            if rule.optional and not context.include_optional:
                # "Alternate portraits for X" is an enhancement, not a
                # requirement. Reporting 11 of those buries the one real
                # missing prerequisite.
                continue
            if not any(install.met(right) for right in rule.right):
                wanted = " or ".join(str(r) for r in rule.right)
                phrase = ("can also integrate with" if rule.optional else "needs")
                # of components wanted together, some may be there
                partly = any(spec.every and install.components.get(spec.mod, set())
                             & (spec.components or frozenset()) for spec in rule.right)
                violations.append(Violation(
                    DEPENDS, rule.severity,
                    f"{install.name(rule.left)} {phrase} {wanted}, "
                    + ("not all installed" if partly else "which is not installed"),
                    rule.message, rule.origin, mods=(rule.left.mod,), rule=rule,
                    left_components=tuple(sorted(left_hit)),
                    log=install.label))
    for violation in violations:
        violation.stale_risk = context.stale_note(violation.mods)
        violation.suppressed = context.suppression(violation.kind, violation.mods)
    return _dedupe(violations, every)


# The player's own Sorting Order file (sortorder.py): outranks every other order.
SORTING_ORDER = "SortingOrder"
# The order rules the player's "keep both" decisions make (resolution.py, item 28).
DECIDED_ORDER = "decisions.json"


def applicable(ruleset: RuleSet, context: Context) -> list[Rule]:
    """
    Drop community ordering rules for mods that ship their own.

    A mod's `[Metadata]` ini travels with the version you downloaded, so it
    cannot be stale about itself. When a developer fixes an ordering problem and
    updates the ini, that correction arrives with the next download - which is
    the only self-updating channel available here. The player's own Sorting
    Order and "keep both" decisions are not community rules: they stay, and a
    contradiction is reported (review of #72).
    """
    if not context.mods_with_own_ini:
        return ruleset.rules
    return [rule for rule in ruleset.rules
            if not (rule.kind == ORDER
                    and rule.origin not in ("mod ini", SORTING_ORDER, DECIDED_ORDER)
                    and rule.left.mod in context.mods_with_own_ini)]


def _pair_detail(install, left, left_hit, right, right_hit, message):
    parts = [(f"installed: {install.name(left)} "
             f"#{sorted(left_hit)[:6]} and {install.name(right)} #{sorted(right_hit)[:6]}")]
    if message:
        parts.append(message)
    return " - ".join(parts)


def _order_summary(install, rule, right, left_hit, right_hit) -> str:
    ends = [(rule.left, left_hit), (right, right_hit)]
    if rule.direction != "before":
        ends.reverse()
    first, second = (install.name(spec) for spec, _hit in ends)
    if rule.left.mod == right.mod:
        # within one mod only the components tell the two ends apart, and
        # `_dedupe` keeps one violation per summary and severity
        first, second = (f"{name} " + ", ".join(f"#{n}" for n in sorted(hit))
                         for name, (_spec, hit) in zip((first, second), ends,
                                                        strict=True))
    return f"{first} should be installed before {second}"


def _order_detail(install, rule, left_at, right_at, right):
    order = (f"{install.name(rule.left)} is at position {left_at}, "
             f"{install.name(right)} at {right_at}")
    return f"{order} - {rule.message}" if rule.message else order


def _dedupe(violations: list[Violation], every: bool = False) -> list[Violation]:
    """One violation per summary, severity and whether it counts: the first in
    the rules' order. By summary alone, a warning on a pair of mods hid an error
    on it, and one held back hid one that counts. With `every`, only what says
    the same of the same components is left out."""
    seen, out = set(), []
    rank = {"error": 0, "warning": 1}
    for violation in violations:
        key: tuple = (violation.kind, violation.summary, violation.severity,
                      violation.blocking)
        if every:
            key += (violation.left_components, violation.right_components, violation.detail)
        if key in seen:
            continue
        seen.add(key)
        out.append(violation)
    out.sort(key=lambda v: (rank.get(v.severity, 2), v.kind, v.summary, not v.blocking))
    return out
