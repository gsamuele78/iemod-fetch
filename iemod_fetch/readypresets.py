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


def kind_of(names: Collection[str], windows: Collection[str],
            linux: Collection[str]) -> str | None:
    """Which system's game a folder with these names has; None if not one."""
    here = [kind for kind, programs in (("windows", windows), ("linux", linux))
            if set(names) & set(programs)]
    return here[0] if len(here) == 1 else None


def other_versions(preset: Mapping, have: Mapping[str, str]) -> list[str]:
    """The mods whose copy here ({tp2 key: its VERSION}) is not the one tried."""
    def plain(version: str) -> str:
        return version.strip().lower().removeprefix("v")
    return [f"{mod['name']} {mod['version']} (you have {have[mod['tp2']]})"
            for mod in preset["mods"]
            if have.get(mod["tp2"]) and plain(have[mod["tp2"]])
            != plain(mod.get("tp2_version", mod["version"]))]


def said(preset: Mapping, have: Mapping[str, str] | None = None) -> str:
    """How far it was tried, or why that does not hold for the copies here."""
    other = other_versions(preset, have or {})
    if other:
        return "Tried with other versions of the mods: " + ", ".join(other) + "."
    return WORDS[level(preset)]


def proven(preset: Mapping, have: Mapping[str, str] | None = None) -> bool:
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
    """What to say of a setting made by hand, from its file's text (None: not
    there); None when it is made. The last of two lines is the one that holds."""
    values = re.findall(rf"^[ \t]*{re.escape(hand['key'])}[ \t]*=[ \t]*([^\s;/]*)", text or "",
                        re.MULTILINE | re.IGNORECASE)
    if values and values[-1] == hand["value"]:
        return None
    now = f"It says {values[-1] or 'nothing'} now." if values else \
        "That file is not there, or has no such line."
    return f"in Mods/{hand['file']} write: {_setting(hand)}. {now} {hand['why']}"


def compared(preset: FromPreset, presets: Iterable[Mapping],
             same: Callable[[Mapping], bool]) -> str:
    """What to say of a choice begun from `preset`: `presets` are the program's
    own, `same` whether the choice is that one still."""
    own = next((each for each in presets if each["id"] == preset.id
                and each["revision"] == preset.revision), None)
    if own is None:
        return (f"Begun from the ready preset \"{preset.name}\", which this version of the "
                "program does not have as it was: what it was tried with is not known here.")
    if same(own):
        return f"The ready preset \"{own['name']}\", as it is."
    return (f"Begun from the ready preset \"{own['name']}\" and changed: what it was tried "
            "with no longer holds.")


def same_choice(preset: Mapping, chosen: Iterable[tuple[str, int, bool]]) -> bool:
    """Whether (tp2, number, on BG2:EE's own copy) are the preset's components,
    whatever game the others go to: the mods page does not know it."""
    lines = selected(preset)
    two = {game for game, _tp2, _number in lines} >= {"BGEE", "EET"}
    own = {(tp2_key(tp2), number, two and game == "EET" and folder_key(tp2) == FIXPACK)
           for game, tp2, number in lines}
    return own == {(tp2_key(tp2), number, copy) for tp2, number, copy in chosen}


def before_installing(presets: Sequence[Mapping], what: Sequence[Line],
                      read: Callable[[str], str | None], have: Mapping[str, str],
                      begun: FromPreset | None = None) -> list[str]:
    """
    What the ready presets offered have to say of a plan: that it is one of
    them and how far that one was tried, that its order is another, and the
    settings by hand not made yet - these for any plan with the mods they are
    for, a preset changed after among them. `read(file)` is a mod's file; `begun`
    the preset the selection was begun from, said when the plan is it no more.
    """
    out: list[str] = []
    mods = {tp2_key(tp2) for _game, tp2, _number in what}
    if begun is not None and list_print(what) not in {preset["list"] for preset in presets}:
        out.append(compared(begun, presets, lambda _own: False))
    for preset in presets:
        if preset["list"] == list_print(what):
            out.append(f"this is the ready preset \"{preset['name']}\". {said(preset, have)}")
            orders = {each["order"] for each in _own(preset) if each.get("order")}
            if orders and order_print(what) not in orders:
                out.append("the order is not the one that preset was tried in.")
        for hand in preset["by_hand"]:
            if set(hand["mods"]) <= mods:
                out.append(undone(hand, read(hand["file"])) or "")
    return [line for line in dict.fromkeys(out) if line]    # two kinds of game can say the same
