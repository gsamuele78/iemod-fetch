"""
The components a player chooses from, before and after a mod is downloaded
(M3 phase 2, ADR-0035).

A choice has to be offered before anything is downloaded, but the only exact
list of a mod's components is its own tp2, read the way WeiDU reads it
(tra.describe, 9,889 of 9,889 names identical to WeiDU's). So there are three
sources, and every component says which one it came from:

* `tp2` - the staged mod's own tp2. Once a mod is staged, it alone decides.
* `krion64` - krion64's per-mod records, for a mod not downloaded yet. Measured
  against WeiDU 251's --list-components on 105 real mods (docs/TESTING.md):
  1,471 of 1,529 components present, 85 of 105 mods identical; the rest are
  components a mod added or dropped since the record was written. So a choice
  made from them is checked again against the tp2 once the mod is staged.

* `bws-ng` - BigWorldSetup-NG's per-mod records, for a mod neither of those
  has (ADR-0096). Its names are the tp2's own; its tp2 file name is presumed.

Exclusive choices are WeiDU's SUBCOMPONENTs: of the components that share
one, a player installs at most one. From a tp2 that is the subgroup; from
krion64 its `g` (mutex group) with `scn` as the subgroup's name. A component
removed from the mod (`gone`) or that WeiDU hides (DEPRECATED) is not offered.
"""
from dataclasses import dataclass, field
from collections.abc import Callable, Iterable, Mapping, Sequence

from .naming import normalize_key, where_shipped

TP2 = "tp2"
KRION = "krion64"
AWAITED = "known once downloaded"
BWS = "bws-ng"


@dataclass
class Component:
    number: int
    name: str
    subgroup: str = ""            # the SUBCOMPONENT's title, if any
    exclusive: str = ""           # components sharing a non-empty key exclude each other
    groups: list[str] = field(default_factory=list)
    requires: list[int] = field(default_factory=list)   # same-mod components it needs
    # krion64's word for it, from its list's positions, which go stale: said,
    # never ticked (the tp2 decides once the mod is staged)
    may_need: list[int] = field(default_factory=list)
    forced: bool = False          # FORCED_SUBCOMPONENT: one of the group must be chosen

    def as_dict(self) -> dict:
        return {"number": self.number, "name": self.name, "subgroup": self.subgroup,
                "exclusive": self.exclusive, "groups": list(self.groups),
                "requires": list(self.requires), "may_need": list(self.may_need),
                "forced": self.forced}


@dataclass
class ModTp2:
    """One tp2 of a mod folder (EET ships two) and what it offers."""
    tp2: str                      # folder/setup-mod.tp2, forward slashes
    origin: str                   # TP2 or KRION
    components: list[Component] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"tp2": self.tp2, "origin": self.origin,
                "components": [c.as_dict() for c in self.components]}


# ADR-0091: EET's readme allows the EE Fixpack on both games before the merge,
# BG2:EE before EET's core and BG:EE + SoD. A choice is (tp2, number); the copy
# for BG2:EE is the same pair with its tp2 marked, and only the two installs of
# selection.json hold it unmarked.
FIXPACK = "eefixpack"
_ON_BG2EE = "bg2ee:"


def on_bg2ee(tp2: str) -> str:
    """The tp2 of a choice's copy on BG2:EE."""
    return _ON_BG2EE + tp2


def split_bg2ee(tp2: str) -> tuple[str, bool]:
    """(the tp2, whether the choice is the BG2:EE copy)."""
    return (tp2[len(_ON_BG2EE):], True) if tp2.startswith(_ON_BG2EE) else (tp2, False)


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


def keep_awaited(mods: Iterable[dict], wanted: Iterable[tuple[str, int]],
                 labels: Mapping[tuple[str, int], str], key_of: Callable[[str], str]) -> dict:
    """
    What a list asks for and no source knows yet, added to the mods listed
    (api.mod_choices' entries, changed in place) as "known once downloaded"
    (ADR-0095): a component newer than krion64's record of its mod, or of a mod
    with no record at all.

    A tp2 is found by its path, else by its folder and name: a list may say
    `x/x.tp2` where the mod came with `x/setup-x.tp2`.

    Returns {"kept": [...], "gone": [...], "unlisted": [...], "moved": {...}}, of
    (tp2, number): `gone` is of a tp2 whose own files are here and have no such
    component, or that cannot be chosen from; `unlisted` of a mod in no source,
    which nothing could download; `moved` {as asked: as the mods have it}.
    """
    by_path: dict[str, dict] = {}
    by_name: dict[tuple[str, str], dict] = {}
    by_folder: dict[str, dict] = {}
    names = {(tp2.lower(), number): name for (tp2, number), name in labels.items()}
    for each in mods:
        by_folder.setdefault(folder_key(str(each.get("tp2") or each["key"])), each)
        for listed in each.get("tp2s") or ():
            by_path.setdefault(listed["tp2"].lower(), listed)
            by_name.setdefault((folder_key(listed["tp2"]), key_of(listed["tp2"])), listed)
            by_folder.setdefault(folder_key(listed["tp2"]), each)
    kept: list[tuple[str, int]] = []
    gone: list[tuple[str, int]] = []
    unlisted: list[tuple[str, int]] = []
    moved: dict[tuple[str, int], tuple[str, int]] = {}
    for tp2, number in dict.fromkeys(wanted):
        name = (folder_key(tp2), key_of(tp2))
        entry = by_path.get(tp2.lower()) or by_name.get(name)
        if entry is not None and entry["tp2"] != tp2:
            moved[tp2, number] = (entry["tp2"], number)
        mod = by_folder.get(folder_key(tp2))
        if entry is not None and any(c["number"] == number for c in entry["components"]):
            continue
        if mod is None:
            unlisted.append((tp2, number))
            continue
        here = [entry] if entry is not None else mod.get("tp2s") or []
        if any(t["origin"] == TP2 for t in here) or (entry or {}).get("refused"):
            gone.append((tp2, number))
            continue
        if entry is None:
            entry = {"tp2": tp2, "origin": AWAITED, "components": [], "refused": None,
                     "key": key_of(tp2)}
            mod["tp2s"] = [*(mod.get("tp2s") or []), entry]
            by_path[tp2.lower()] = by_name[name] = entry
        label = names.get((tp2.lower(), number), "")
        entry["components"].append(
            {**Component(number, f"{label} ({AWAITED})" if label else AWAITED).as_dict(),
             "awaited": True, "label": label, "finished_by": finishes(key_of(entry["tp2"]), number)})
        kept.append((entry["tp2"], number))
    return {"kept": kept, "gone": gone, "unlisted": unlisted, "moved": moved}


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
                groups=list(raw.get("groups") or []), forced=bool(raw.get("forced")),
                requires=[n for n in raw.get("requires") or [] if isinstance(n, int)]))
        out.setdefault(folder_key(mod["tp2"]), []).append(
            ModTp2(mod["tp2"].replace("\\", "/"), TP2, components))
    return out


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
            # `rd` is a position in co[]: in stratagems.json 67 of them had moved
            # eight along, from the AI's initialisation to "Ammo Removal"
            may_need = [numbers[i] for i in _indexes(raw.get("rd")) if i in numbers]
            name = _text(raw.get("n")) or f"#{numbers[index]}"
            tp2 = out.setdefault(folder_key(path), {}).setdefault(
                path.lower(), ModTp2(path, KRION))
            if any(c.number == numbers[index] for c in tp2.components):
                continue        # two records list this tp2, or one lists a number twice
            tp2.components.append(Component(
                numbers[index], name, subgroup=subgroup,
                exclusive=f"g:{group}" if group not in (None, "") else "",
                groups=[raw["grn"]] if isinstance(raw.get("grn"), str) else [],
                may_need=may_need))
    return {key: list(tp2s.values()) for key, tp2s in out.items()}


# the games a BWS-NG component's `games` must name for a build: it lists "eet"
# where a component goes in an EET one
_BWS_GAMES = {"BGEE": {"bgee", "sod"}}


def _bws_for(entry: dict, game: str | None) -> bool:
    games = entry.get("games")
    if not game or not isinstance(games, list) or not games:
        return True
    wanted = _BWS_GAMES.get(game.upper(), {game.lower()})
    return any(isinstance(g, str) and g.lower() in wanted for g in games)


def from_bws(records: Iterable[dict], preferences: Sequence[str] = (),
             game: str | None = None) -> dict[str, list[ModTp2]]:
    """
    BigWorldSetup-NG's per-mod records (ADR-0096): folder key -> its tp2. A
    record names the tp2, not its file: `x/x.tp2` is presumed until the mod is
    in Mods, where the real one is read. Names are the record's translations,
    the first of `preferences` it has, else English; its LABELs are no names.
    A "muc" entry is a SUBCOMPONENT group: its choices exclude each other.
    With `game`, a component BWS-NG does not offer for it is left out. What a
    record has in the wrong shape is passed over, never the rest of the list.
    """
    out: dict[str, list[ModTp2]] = {}
    for record in records:
        name = record.get("tp2") if isinstance(record, dict) else None
        listed = record.get("components") if isinstance(record, dict) else None
        if not isinstance(name, str) or not name or "/" in name or not isinstance(listed, dict):
            continue
        texts = _bws_texts(record.get("translations"), preferences)
        components: list[Component] = []
        for key, entry in listed.items():
            if (not isinstance(entry, dict) or entry.get("type") == "dwn"
                    or not _bws_for(entry, game)):
                continue                    # a download, not a WeiDU component
            if entry.get("type") == "muc":
                numbers = entry.get("components")
                raw = entry.get("labels")
                labels: dict = raw if isinstance(raw, dict) else {}
                group, exclusive = _text(texts.get(key)) or key, f"muc:{key}"
                wanted = [(n, labels.get(n)) for n in numbers if isinstance(n, str)] \
                    if isinstance(numbers, list) else []
            else:
                group, exclusive, wanted = "", "", [(key, entry.get("label"))]
            for number, label in wanted:
                if not (isinstance(number, str) and number.isascii() and number.isdigit()
                        and len(number) < 10):
                    continue
                said = _text(texts.get(number))
                if not said:
                    called = _text(label) or f"#{number}"
                    said = f"{called} (BWS-NG has no name for it)"
                components.append(Component(int(number), said, subgroup=group,
                                            exclusive=exclusive))
        if components:
            components.sort(key=lambda c: c.number)
            out.setdefault(folder_key(name), [ModTp2(f"{name}/{name}.tp2", BWS, components)])
    return out


def _bws_texts(translations, preferences: Sequence[str]) -> dict:
    """A record's component texts: English's, overlaid by the preferred language's."""
    found = translations if isinstance(translations, dict) else {}
    preferred = next((code for code in preferences if isinstance(found.get(code), dict)), None)
    out: dict = {}
    for code in ("en_US", preferred):
        entry = found.get(code)
        if isinstance(entry, dict) and isinstance(entry.get("components"), dict):
            out.update(entry["components"])
    return out


def merged(staged: dict[str, list[ModTp2]], krion: dict[str, list[ModTp2]],
           bws: dict[str, list[ModTp2]] | None = None) -> dict[str, list[ModTp2]]:
    """Per mod folder, the staged tp2s if the mod is staged, else krion64's,
    else BWS-NG's (ADR-0096)."""
    out = dict(bws or {})
    out.update(krion)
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
