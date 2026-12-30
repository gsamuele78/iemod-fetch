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

NEW = "2.7"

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


def components(key: str, parts: Mapping[int, str], loader: Iterable[str],
               scripts: Iterable[str]) -> set[int]:
    """The component numbers of `key` that cannot run on 2.7. `parts`: each
    component's text in the copy's tp2; `loader`: the names in its `loader`
    folder; `scripts`: its Lua files."""
    if key == EEEX:
        names = list(loader)
        if not any("2.6" in name for name in names) or any(NEW in name for name in names):
            return set()
        return {number for number, text in parts.items() if _LOADER.search(text)}
    if key in ROWS:
        texts = list(scripts)
        if any(map(_ADDRESS.search, texts)) and not any(map(_KNOWS_NEW.search, texts)):
            return set(parts)
    return set()
