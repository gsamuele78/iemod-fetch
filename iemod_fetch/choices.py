"""
The components a player chooses from, before and after a mod is downloaded
(M3 phase 2, ADR-0035).

A choice has to be offered before anything is downloaded, but the only exact
list of a mod's components is its own tp2, read the way WeiDU reads it
(tra.describe, 9,889 of 9,889 names identical to WeiDU's). So there are two
sources, and every component says which one it came from:

* `tp2` - the staged mod's own tp2. Once a mod is staged, it alone decides.
* `krion64` - krion64's per-mod records, for a mod not downloaded yet. Measured
  against WeiDU 251's --list-components on 105 real mods (docs/TESTING.md):
  1,471 of 1,529 components present, 85 of 105 mods identical; the rest are
  components a mod added or dropped since the record was written. So a choice
  made from them is checked again against the tp2 once the mod is staged.

Exclusive choices are WeiDU's SUBCOMPONENTs: of the components that share
one, a player installs at most one. From a tp2 that is the subgroup; from
krion64 its `g` (mutex group) with `scn` as the subgroup's name. A component
removed from the mod (`gone`) or that WeiDU hides (DEPRECATED) is not offered.
"""
from dataclasses import dataclass, field
from collections.abc import Iterable

from .naming import normalize_key, where_shipped

TP2 = "tp2"
KRION = "krion64"


@dataclass
class Component:
    number: int
    name: str
    subgroup: str = ""            # the SUBCOMPONENT's title, if any
    exclusive: str = ""           # components sharing a non-empty key exclude each other
    groups: list[str] = field(default_factory=list)
    requires: list[int] = field(default_factory=list)   # same-mod components it needs
    forced: bool = False          # FORCED_SUBCOMPONENT: one of the group must be chosen

    def as_dict(self) -> dict:
        return {"number": self.number, "name": self.name, "subgroup": self.subgroup,
                "exclusive": self.exclusive, "groups": list(self.groups),
                "requires": list(self.requires), "forced": self.forced}


@dataclass
class ModTp2:
    """One tp2 of a mod folder (EET ships two) and what it offers."""
    tp2: str                      # folder/setup-mod.tp2, forward slashes
    origin: str                   # TP2 or KRION
    components: list[Component] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"tp2": self.tp2, "origin": self.origin,
                "components": [c.as_dict() for c in self.components]}


# What EET_end.tp2 has (v13.0 to v15.0): one way to finish, or the same with the
# saves updated.
EET_END_COMPONENTS = frozenset({0, 1})
_EET_CORE, _EET_END = ("eet", 0), "eetend"


def finishes(key: str, number: int) -> str | None:
    """
    The tp2 key of the mod that must end an install holding this component,
    None for nearly all: EET's readme says EET_end is REQUIRED, after every
    other mod - without it the merged game is not finished (ADR-0075).
    """
    return _EET_END if (key, number) == _EET_CORE else None


def unfinished(pairs: Iterable[tuple[str, int]]) -> str | None:
    """What to say of (tp2 key, component) pairs that hold EET's core and not
    EET_end; None when nothing is missing."""
    chosen = set(pairs)
    if _EET_CORE not in chosen or any(key == _EET_END for key, _number in chosen):
        return None
    return ("EET's core is in the install and EET_end is not: EET asks for it, after "
            "every other mod, or the merged game is not finished. Choose EET_end's "
            "Standard installation, unless you will install more mods later and "
            "EET_end after them")


# EET's own tools for mod authors, under its folder: tp2s, but not mods to
# install in a game.
_EET_TOOLS = "eet/other/"


def folder_key(tp2: str) -> str:
    """The mod folder a tp2 path names, as a catalogue key."""
    return normalize_key(tp2.replace("\\", "/").split("/")[0])


def from_described(described: Iterable[dict]) -> dict[str, list[ModTp2]]:
    """api.describe_mods' output: folder key -> its tp2s, exact."""
    out: dict[str, list[ModTp2]] = {}
    for mod in described:
        if not isinstance(mod, dict) or not isinstance(mod.get("tp2"), str):
            continue
        if mod["tp2"].replace("\\", "/").lower().startswith(_EET_TOOLS):
            continue
        components = []
        for raw in mod.get("components") or []:
            if raw.get("deprecated"):
                continue
            subgroup = raw.get("subgroup") or ""
            components.append(Component(
                int(raw["number"]), raw.get("title") or raw.get("name") or "",
                subgroup=subgroup, exclusive=f"sub:{subgroup}" if subgroup else "",
                groups=list(raw.get("groups") or []), forced=bool(raw.get("forced"))))
        out.setdefault(folder_key(mod["tp2"]), []).append(
            ModTp2(mod["tp2"].replace("\\", "/"), TP2, components))
    return out


# (folder, what krion64 says is needed) -> what the mod's own tp2 asks for.
# krion64's index for every AI component of Sword Coast Stratagems is eight
# short (932d204): it names "Ammo Removal: Up to +2" where each of them has
# REQUIRE_PREDICATE MOD_IS_INSTALLED "setup-stratagems.tp2" 5900 (SCS 35.21).
CORRECTED_NEEDS = {("stratagems", 4217): 5900}


def from_krion(records: Iterable[dict]) -> dict[str, list[ModTp2]]:
    """krion64's per-mod records: folder key -> its tp2s, as krion64 lists them."""
    out: dict[str, dict[str, ModTp2]] = {}
    for record in records:
        listed = record.get("co") if isinstance(record, dict) else None
        if not isinstance(listed, list):
            continue
        numbers = {}                  # index in co[] -> component number (for rd/x)
        for index, raw in enumerate(listed):
            if isinstance(raw, dict):
                number = _number(raw)
                if number is not None:
                    numbers[index] = number
        for index, raw in enumerate(listed):
            if not isinstance(raw, dict) or raw.get("gone") or index not in numbers:
                continue
            path = raw.get("wp")
            if not isinstance(path, str) or "/" not in path.replace("\\", "/"):
                continue
            shipped = where_shipped(path)
            if shipped != path and numbers[index] not in EET_END_COMPONENTS:
                continue        # krion64 gives EET_end the core's #100 as well
            path = shipped.replace("\\", "/")
            group = raw.get("g")
            subgroup = _text(raw.get("scn"))
            requires = [numbers[i] for i in _indexes(raw.get("rd")) if i in numbers]
            known = set(numbers.values())
            requires = [right if (right := CORRECTED_NEEDS.get((folder_key(path), n))) in known
                        else n for n in requires]
            name = _text(raw.get("n")) or f"#{numbers[index]}"
            tp2 = out.setdefault(folder_key(path), {}).setdefault(
                path.lower(), ModTp2(path, KRION))
            if any(c.number == numbers[index] for c in tp2.components):
                continue        # two records list this tp2, or one lists a number twice
            tp2.components.append(Component(
                numbers[index], name, subgroup=subgroup,
                exclusive=f"g:{group}" if group not in (None, "") else "",
                groups=[raw["grn"]] if isinstance(raw.get("grn"), str) else [],
                requires=requires))
    return {key: list(tp2s.values()) for key, tp2s in out.items()}


def merged(staged: dict[str, list[ModTp2]],
           krion: dict[str, list[ModTp2]]) -> dict[str, list[ModTp2]]:
    """Per mod folder, the staged tp2s if the mod is staged, else krion64's."""
    out = dict(krion)
    out.update(staged)
    return out


def _number(raw: dict) -> int | None:
    number = raw.get("wc", raw.get("cn"))
    return number if isinstance(number, int) and not isinstance(number, bool) else None


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _indexes(value) -> list[int]:
    items = value if isinstance(value, list) else [value]
    return [i for i in items if isinstance(i, int) and not isinstance(i, bool)]
