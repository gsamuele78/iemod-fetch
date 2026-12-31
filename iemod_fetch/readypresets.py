"""
The presets in the package (ADR-0095): what each is for, what it was tried with
and what nobody has tried.

`ready/<id>.notes.json` has the facts of one, and names its selection.json. How
far it was tried is worked out here from its tries, each time, and is in no
file: a try counts only for the exact list whose fingerprint it has. Below
`OFFERED_FROM` a preset is not offered.
"""
import hashlib
import json
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from importlib import resources
from dataclasses import dataclass
from importlib.resources.abc import Traversable

from .choices import FIXPACK, folder_key
from .notes import FromPreset
from .ordering import tp2_key

SCHEMA_VERSION = 1
SIMULATION, WEIDU, PLAYED_BY = "simulation", "weidu", "played"      # a try's `kind`

NOTHING, CHECKED, PARTLY, ACCEPTED, PLAYED = range(5)
OFFERED_FROM = CHECKED          # the owner's word (ADR-0095, point 3). The one place.
PROVEN_FROM = PLAYED            # below it, taking one is asked about first
WORDS = {
    NOTHING: "Nothing of it was tried.",
    CHECKED: "Only checked. Never installed in a real game.",
    PARTLY: "Only checked, and partly installed on a made-up game. "
            "Never installed in a real one.",
    ACCEPTED: "WeiDU accepted all of it, with no game there. "
              "Never installed in a real one.",
    PLAYED: "Installed and played by a person.",
}
KINDS = {"linux": "Native Linux games", "windows": "Windows games"}
_LOG_LINE = re.compile(r"^\s*~(?P<tp2>[^~]+)~\s+#\d+\s+#(?P<number>\d+)", re.MULTILINE)

Line = tuple[str, str, int]     # game, tp2, component number


def _folder() -> Traversable:
    return resources.files(__package__) / "ready"


def ready() -> list[dict]:
    """The `preset` part of each one's notes, with its own `list` worked out."""
    found = []
    for each in sorted(_folder().iterdir(), key=lambda path: path.name):
        if each.name.endswith(".notes.json"):
            preset = json.loads(each.read_text(encoding="utf-8"))["preset"]
            found.append({**preset, "list": list_print(selected(preset))})
    return found


def selection_text(preset: Mapping) -> str:
    name: str = preset["selection"]
    return (_folder() / name).read_text(encoding="utf-8")


def selected(preset: Mapping) -> list[Line]:
    return [(install["game"], c["tp2"], c["component"])
            for install in json.loads(selection_text(preset))["installs"]
            for c in install["components"]]


def planned(logs: Mapping[str, str]) -> list[Line]:
    """What the logs of a plan install, {game: a WeiDU.log's text}, in order."""
    return [(game, match["tp2"], int(match["number"]))
            for game, text in logs.items() for match in _LOG_LINE.finditer(text)]


def _lines(what: Iterable[Line]) -> list[bytes]:
    return [f"{game.upper()} {tp2_key(tp2)} {number}\n".encode() for game, tp2, number in what]


def list_print(what: Iterable[Line]) -> str:
    """The sha256 of what is installed, whatever its order."""
    return hashlib.sha256(b"".join(sorted(set(_lines(what))))).hexdigest()


def order_print(what: Iterable[Line]) -> str:
    """The sha256 of what is installed, in this order."""
    return hashlib.sha256(b"".join(_lines(what))).hexdigest()


def _own(preset: Mapping) -> list[dict]:
    """The tries of this very list: another's say nothing of it."""
    return [each for each in preset["tries"] if each["list"] == preset["list"]]


def level(preset: Mapping) -> int:
    reached = NOTHING
    for each in _own(preset):
        whole = each["accepted"] == each["of"] > 0
        step = {SIMULATION: CHECKED if whole else NOTHING,
                WEIDU: ACCEPTED if whole else PARTLY if each["accepted"] else NOTHING,
                PLAYED_BY: PLAYED if whole else NOTHING}.get(each["kind"], NOTHING)
        reached = max(reached, step)
    # what WeiDU took says nothing of the order and the requirements we check
    checked = any(each["kind"] == SIMULATION and each["accepted"] == each["of"]
                  for each in _own(preset))
    return reached if checked else NOTHING


def offered(presets: Iterable[dict], game: str, kind: str | None) -> list[dict]:
    """Those a player is offered: for this game, of the kind of its folders
    (None: not known, so any), tried enough; the one tried most first."""
    out = [preset for preset in presets
           if preset["game"] == game.upper() and kind in (None, preset["kind"])
           and level(preset) >= OFFERED_FROM]
    return sorted(out, key=lambda preset: (-level(preset), preset["name"]))


@dataclass(frozen=True)
class Game:
    """What a game's folder is seen to be: "linux" or "windows", and "2.7";
    None for what is not known."""
    kind: str | None
    patch: str | None


def misfits(preset: Mapping, games: Mapping[str, Game]) -> list[str]:
    """What of the games in the project's folders, by name, the preset is not for."""
    return [line for name, game in games.items() for line in (
        f"{name} in your folder is one of the {KINDS[game.kind]}: this preset is not for it."
        if game.kind not in (None, preset["kind"]) else "",
        f"{name} is at patch {game.patch} in your folder: this preset is not for it."
        if game.patch not in (None, preset["patch"]) else "") if line]


def game_notes(preset: Mapping, games: Mapping[str, Game]) -> list[str]:
    """What is not as the preset asks, or not known, of those games."""
    out = misfits(preset, games)
    if not games or any(game.kind is None for game in games.values()):
        out.append("This program cannot tell from your folders whether the games are the native "
                   "Linux ones or the Windows ones: check it yourself.")
    unknown = [name for name, game in games.items() if game.patch is None]
    if unknown:
        out.append(f"The patch of {' and '.join(unknown)} is not known.")
    if any(game.patch == preset["patch"] for game in games.values()):
        out.append(f"This program sees patch {preset['patch']}, not which one of them: that it "
                   "is the one named here is for you to check.")
    return out


@dataclass(frozen=True)
class Copy:
    """A mod's copy in the project: the VERSION it says (None: none), and where
    it came from, when this program fetched it."""
    version: str | None
    source: str = ""


def other_versions(preset: Mapping, have: Mapping[str, Copy]) -> list[str]:
    """The mods whose copy here ({tp2 key: Copy}) is not known to be the one
    tried. One that says the same VERSION at every commit is told by those."""
    def plain(version: str) -> str:
        return version.strip().lower().removeprefix("v")

    def yours(mod: Mapping, copy: Copy) -> str | None:
        if copy.version is None:
            return "yours does not say its version"
        if plain(copy.version) != plain(mod.get("tp2_version", mod["version"])):
            return f"you have {copy.version}"
        if mod.get("commit"):
            named = re.findall(r"\b[0-9a-f]{7,40}\b", copy.source)      # not "master"
            if not any(commit.startswith(mod["commit"]) for commit in named):
                return "yours is another commit" if named else "which commit yours is, is not known"
        return None
    return [f"{mod['name']} {mod['version']} ({why})" for mod in preset["mods"]
            if mod["tp2"] in have and (why := yours(mod, have[mod["tp2"]]))]


def said(preset: Mapping, have: Mapping[str, Copy] | None = None) -> str:
    """How far it was tried, or why that does not hold for the copies here."""
    other = other_versions(preset, have or {})
    if other:
        return (f"{WORDS[level(preset)]} And not with the copies you have, or it is not known: it "
                f"was tried with {', '.join(other)}.")
    return WORDS[level(preset)]


def proven(preset: Mapping, have: Mapping[str, Copy] | None = None) -> bool:
    return level(preset) >= PROVEN_FROM and not other_versions(preset, have or {})


def sections(preset: Mapping) -> list[tuple[str, list[str]]]:
    """What the window says of one: headings, and the lines under each."""
    return [
        ("What was tried", [f"{each['date']}, {each['with']}. {each['text']}"
                            for each in _own(preset)]),
        ("What was NOT tried", list(preset["not_tried"])),
        ("To do by hand", [f"After the download, before installing, in Mods/{each['file']} "
                           f"write: {_setting(each)}\n{each['why']}"
                           for each in preset["by_hand"]]),
        ("Good to know", list(preset["warnings"])),
        ("Left out", list(preset["left_out"])),
        ("Languages and download", [preset["languages"], preset["download"]]),
        ("Mods, in the versions checked", [
            f"{each['name']} {each['version']}" + (f" ({each['note']})" if each.get("note") else "")
            for each in preset["mods"]]),
    ]


def _setting(hand: Mapping) -> str:
    return f"{hand['key']} = {hand['value']}"


def undone(hand: Mapping, text: str | None) -> str | None:
    """
    What to say of a setting made by hand, from its file's text (None: not
    there); None when it is made. Read as Sword Coast Stratagems 35.21 does
    (`ini_read` and `ini_check` of its sfo2e/lib_ini.tph, called on one file
    for each case with WeiDU 251): the name at the very start of a line, all that
    follows "=" as the value, the last such line; a file with a mark before
    the name, in UTF-16 or with old Mac line ends is not read, and a /* is
    nothing to it.
    """
    found = [line.rstrip("\r").partition("=") for line in (text or "").split("\n")]
    values = [value.strip(" \t") for name, equals, value in found
              if equals and name.rstrip(" \t").lower() == hand["key"].lower()]
    if values and values[-1] == hand["value"]:
        return None
    now = f"It says {values[-1] or 'nothing'} now." if values else \
        "That file is not there." if text is None else "It has no such line that the mod reads."
    return (f"in Mods/{hand['file']} write: {_setting(hand)} - from the start of the line, and "
            f"nothing after it. {now} {hand['why']}")


Part = tuple[str, int, bool]        # tp2 key, number, on BG2:EE's own copy (ADR-0091)


def parts(preset: Mapping) -> set[Part]:
    """The preset's components as the mods page has them: whatever game they go
    to, which it does not know, but for the Fixpack's copy on BG2:EE."""
    lines = selected(preset)
    two = {game for game, _tp2, _number in lines} >= {"BGEE", "EET"}
    return {(tp2_key(tp2), number, two and game == "EET" and folder_key(tp2) == FIXPACK)
            for game, tp2, number in lines}


def compared(preset: FromPreset, presets: Iterable[Mapping], chosen: Collection[Part] | None,
             listed: Collection[Part] = ()) -> str:
    """What to say of a choice begun from `preset`: `presets` are the program's
    own, `chosen` what is ticked (None: known to be another), `listed` what
    today's list of mods has. What the list lacks is not the player's change."""
    own = next((each for each in presets if each["id"] == preset.id
                and each["revision"] == preset.revision), None)
    if own is None:
        return (f"Begun from the ready preset \"{preset.name}\", which this version of the "
                "program does not have as it was: what it was tried with is not known here.")
    changed = (f"Begun from the ready preset \"{own['name']}\" and changed: what it was tried "
               "with no longer holds.")
    if chosen is None:
        return changed
    all_of_it = parts(own)
    away = all_of_it - set(listed) - set(chosen)
    if set(chosen) == all_of_it:
        return f"The ready preset \"{own['name']}\", as it is."
    if away and set(chosen) == all_of_it - away:
        return (f"The ready preset \"{own['name']}\", {len(all_of_it) - len(away)} of its "
                f"{len(all_of_it)} components: the others are not in today's list. What it was "
                "tried with does not hold without them.")
    return changed + (f" {len(away)} of its {len(all_of_it)} components are not in today's list."
                      if away else "")


def before_installing(presets: Sequence[Mapping], what: Sequence[Line],
                      read: Callable[[str], str | None], have: Mapping[str, Copy],
                      games: Mapping[str, Game], begun: FromPreset | None = None) -> list[str]:
    """
    What the ready presets, those for any kind of game, have to say of a plan:
    that it is one of them, and how far that one was tried or that it is not
    for these `games`; that its order is another; and the settings by hand not
    made yet - these for any plan with the mods they are for. `read(file)` is a
    mod's file; `begun` the preset the selection was begun from.
    """
    out: list[str] = []
    mods = {tp2_key(tp2) for _game, tp2, _number in what}
    same = [preset for preset in presets if preset["list"] == list_print(what)]
    for preset in [each for each in same if not misfits(each, games)] or same[:1]:
        wrong = misfits(preset, games)
        out.append(f"this is the ready preset \"{preset['name']}\". "
                   + (_not_for(preset, wrong) if wrong else said(preset, have)))
        orders = {each["order"] for each in _own(preset) if each.get("order")}
        if orders and order_print(what) not in orders:
            out.append("the order is not the one that preset was tried in.")
    if begun is not None and not same:
        out.append(compared(begun, presets, None))
        wrong = [line for each in presets if each["id"] == begun.id
                 for line in misfits(each, games)]
        if wrong:
            out[-1] += " " + " ".join(wrong)
    out += [undone(hand, read(hand["file"])) or "" for preset in presets
            for hand in preset["by_hand"] if set(hand["mods"]) <= mods]
    return [line for line in dict.fromkeys(out) if line]    # two kinds of game can say the same


def _not_for(preset: Mapping, wrong: Sequence[str]) -> str:
    return (f"It is for {preset['for']}. {' '.join(wrong)} What it was tried with does not hold "
            "for your games.")
