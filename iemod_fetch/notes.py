"""
selection-notes.json: what is said of a selection, beside it (ADR-0093).

    {"schema_version": 1,
     "taken_out": [{"tp2": "EEex/EEex.tp2", "component": 1, "install": "EET",
                    "why": "patch", "patch": "2.7", "version": "v1.0.0",
                    "source": "...", "put_back": false}],
     "preset": {"id": "eet-infinity-ui-linux", "revision": 1, "name": "..."}}

`preset` is the ready preset the selection was begun from (ADR-0095), and
`gone_told` ([tp2, number] each) the choices whose downloaded mod has no such
component, once that was said.

What to install is only in selection.json, which refuses a key it does not know:
an older version could not open a project that had these in it. Here a key, or an
entry, that is not understood is passed over in reading and kept in writing, so
that the parts do not lose each other.

Pure: texts and dicts. The file is api's to read and write.
"""
import json
from collections.abc import Collection, Iterable
from dataclasses import asdict, dataclass

from .errors import ConfigError, UnsafeName
from .naming import safe_component

SCHEMA_VERSION = 1
PATCH = "patch"                 # the one `why` there is
_LONGEST = 200                  # of a text shown from here
_MOST = 200                     # entries: three mods, few components, three games


@dataclass(frozen=True)
class TakenOut:
    """A component this program took out of the selection by itself."""
    tp2: str
    component: int
    install: str                # the game it was for: "BGEE", "BG2EE", "EET"
    why: str
    patch: str
    version: str = ""
    source: str = ""
    put_back: bool = False

    @property
    def key(self) -> tuple[str, int, str]:
        return self.tp2.lower(), self.component, self.install


def parse(text: str, source: str = "selection-notes.json") -> dict:
    """The file's own dict. ConfigError when it is not one, or is a newer
    version's: the caller then neither uses it nor writes over it."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ConfigError(f"{source}: not readable: {exc}") from exc
    if not isinstance(data, dict):
        data = {}
    version = data.get("schema_version")
    if version != SCHEMA_VERSION or isinstance(version, bool):
        raise ConfigError(f"{source}: schema_version {str(version)[:20]} is not one this "
                          f"version reads ({SCHEMA_VERSION})")
    if not isinstance(data.get("taken_out", []), list):
        raise ConfigError(f"{source}: taken_out is not a list")
    if len(data.get("taken_out", [])) > _MOST:
        raise ConfigError(f"{source}: more than {_MOST} entries in taken_out")
    return data


def empty() -> dict:
    return {"schema_version": SCHEMA_VERSION}


def taken_out(data: dict) -> list[TakenOut]:
    return [entry for entry in map(_entry, data.get("taken_out", [])) if entry is not None]


@dataclass(frozen=True)
class FromPreset:
    """The ready preset a selection was begun from. What it was tried with is
    not here: that is read from the program's own copy of it."""
    id: str
    revision: int
    name: str


def from_preset(data: dict) -> FromPreset | None:
    raw = data.get("preset")
    if not isinstance(raw, dict):
        return None
    ident, revision, name = raw.get("id"), raw.get("revision"), raw.get("name")
    if (not isinstance(ident, str) or not isinstance(name, str) or not _is_text(ident + name)
            or not isinstance(revision, int) or isinstance(revision, bool)):
        return None
    return FromPreset(ident, revision, " ".join(name.split())[:_LONGEST])


def with_preset(data: dict, preset: FromPreset | None) -> dict:
    rest = {key: value for key, value in data.items() if key != "preset"}
    return rest if preset is None else {**rest, "preset": asdict(preset)}


def gone_told(data: dict) -> set[tuple[str, int]]:
    raw = data.get("gone_told")
    return {(each[0], each[1]) for each in (raw if isinstance(raw, list) else [])
            if isinstance(each, list) and len(each) == 2 and isinstance(each[0], str)
            and isinstance(each[1], int)}


def with_gone_told(data: dict, keys: Iterable[tuple[str, int]]) -> dict:
    all_of_them = sorted(gone_told(data) | set(keys))[-_MOST:]
    return {**data, "gone_told": [list(key) for key in all_of_them]}


def _entry(raw: object) -> TakenOut | None:
    if not isinstance(raw, dict):
        return None
    number = raw.get("component")
    texts = {name: raw.get(name) or "" for name in ("tp2", "install", "why", "patch",
                                                    "version", "source")}
    if (not isinstance(number, int) or isinstance(number, bool) or not 0 <= number < 10 ** 7
            or not all(isinstance(value, str) and _is_text(value) for value in texts.values())
            or not _is_tp2(texts["tp2"])):
        return None
    return TakenOut(component=number, put_back=raw.get("put_back") is True,
                    # a path is compared, letter by letter; the rest is only shown
                    **{name: value if name == "tp2" else " ".join(value.split())[:_LONGEST]
                       for name, value in texts.items()})


def _is_tp2(path: str) -> bool:
    """A mod's tp2 as selection.json has it: names below the mods folder."""
    try:
        for part in path.replace("\\", "/").split("/"):
            safe_component(part)
    except UnsafeName:
        return False
    return path.lower().endswith(".tp2")


def take_out(data: dict, entries: Iterable[TakenOut]) -> dict:
    """`data` with these taken out, each in the place of an older word on it."""
    new = {entry.key: entry for entry in entries}
    return {**data, "taken_out": [*_without(data, new), *map(asdict, new.values())]}


def put_back(data: dict, keys: Collection[tuple[str, int, str]]) -> dict:
    """`data` with these put back by the player: not to be taken out again."""
    return {**data, "taken_out": [
        {**raw, "put_back": True} if (entry := _entry(raw)) and entry.key in keys else raw
        for raw in data.get("taken_out", [])]}


def forget(data: dict, keys: Collection[tuple[str, int, str]]) -> dict:
    """`data` without a word on these, unless the player put them back."""
    return {**data, "taken_out": [
        raw for raw in data.get("taken_out", [])
        if not ((entry := _entry(raw)) and entry.key in keys and not entry.put_back)]}


def _without(data: dict, keys: Collection[tuple[str, int, str]]) -> list:
    return [raw for raw in data.get("taken_out", [])
            if not ((entry := _entry(raw)) and entry.key in keys)]


def render(data: dict) -> str:
    text = json.dumps(data, indent=2, ensure_ascii=False)
    # half a character (\\ud800), in a key kept as it was, has no UTF-8
    return (text if _is_text(text) else json.dumps(data, indent=2)) + "\n"


def _is_text(value: str) -> bool:
    return not any("\ud800" <= char <= "\udfff" for char in value)
