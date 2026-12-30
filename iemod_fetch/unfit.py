"""
Which components a copy of a mod shows it cannot run on patch 2.7 (ADR-0093).

Two shapes, both read in the copy itself, never from its version or from what a
catalogue says of it:

* EEex is loaded by a program made for one version of the game: a copy whose
  `loader` folder has the files of 2.6 and none of 2.7 has nothing to load there.
* A script that writes to fixed addresses of the game's program: they are 2.6's,
  unless the script knows 2.7's too.

Only the mods of ROWS are looked at. What cannot be read shows nothing.

Pure: it is given the texts and the names.
"""
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

OLD, NEW = "2.6", "2.7"

_ADDRESS = re.compile(r"\b0x14[0-9a-f]{7}\b", re.IGNORECASE)     # where a 64-bit program is loaded
_KNOWS_NEW = re.compile(r"address27|RegisterEngineAddress|2\.7", re.IGNORECASE)
_LOADER = re.compile(r'\bCOPY\s+[~"]EEex[/\\]loader[~"]', re.IGNORECASE)


@dataclass(frozen=True)
class Row:
    works_from: str         # the first release that runs on 2.7
    why: str
    source: str             # who says so


_FIXED = "it writes to fixed addresses of patch 2.6's program, and this copy does not know 2.7's"
EEEX = "eeex.tp2"
# the mod's tp2 file name, lower case, without setup-
ROWS = {
    EEEX: Row("v1.1.0", "this copy has the loader for patch 2.6 and none for 2.7",
              "Bubb13/EEex, README, Game versions"),
    "stickluafunctions.tp2": Row("v0.11.0-Alpha", _FIXED,
                                 "xbigxiangx-dot/StickLuaFunctions, Changelog"),
    "stickmultikit.tp2": Row("v0.5.0-Alpha", _FIXED, "xbigxiangx-dot/StickMultiKit, Changelog"),
}


@dataclass(frozen=True)
class Copy:
    """What is read of a mod's folder."""
    key: str                            # as in ROWS
    parts: Mapping[int, str]            # each component's text in its tp2
    loader: Iterable[str] = ()          # the names in its `loader` folder
    scripts: Iterable[str] = ()         # its Lua files
    version: str | None = None          # as it declares it


def components(copy: Copy) -> set[int]:
    """The component numbers of the copy that cannot run on 2.7."""
    if copy.key == EEEX:
        if not _loads(copy, OLD) or _loads(copy, NEW):
            return set()
        return loading(copy)
    if copy.key in ROWS and _fixed(copy) and not _knows(copy):
        return set(copy.parts)
    return set()


def fits(copy: Copy | None, number: int, patch: str | None) -> bool:
    """Whether the copy shows that `number` runs on a game at `patch`: never on
    a patch that is not known, nor without the files that say so."""
    if copy is None or number not in copy.parts or patch not in (OLD, NEW):
        return False
    if copy.key == EEEX:
        return number in loading(copy) and _loads(copy, patch)
    return patch == OLD or _knows(copy)


def number_now(copy: Copy | None, number: int) -> int | None:
    """The component of this copy that does what `number`, taken out of an
    earlier one, did: EEex's own was 0 until v0.11, and from v1.0.0 it is 1,
    with a menu as 0. None when this copy has none; without a copy, `number`."""
    if copy is None:
        return number
    if copy.key != EEEX:
        return number if number in copy.parts else None
    own = loading(copy)
    return number if number in own else own.pop() if len(own) == 1 else None


def _loads(copy: Copy, patch: str) -> bool:
    return any(patch in name for name in copy.loader)


def loading(copy: Copy) -> set[int]:
    """The components that copy EEex's loader into the game."""
    return {number for number, text in copy.parts.items() if _LOADER.search(text)}


def _fixed(copy: Copy) -> bool:
    return any(map(_ADDRESS.search, copy.scripts))


def _knows(copy: Copy) -> bool:
    return any(map(_KNOWS_NEW.search, copy.scripts))
