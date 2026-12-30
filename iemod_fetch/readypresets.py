"""
The presets in the package (ADR-0095): what each is for, what it was tried with
and what nobody has tried. `<id>.json` is a selection.json, `<id>.notes.json`
has the facts; the words shown for how far it was tried come from here, from
the kinds of its tries, and are in no file.
"""
import json
from importlib import resources

SIMULATED = "simulation"
ACCEPTED = "weidu"              # every component, by the real WeiDU, on a made-up game
PLAYED = "played"               # by a person, in a real game
LEVELS = (
    (PLAYED, "Installed and played by a person."),
    (ACCEPTED, "Accepted by WeiDU on a made-up game. Never installed in a real one."),
    (SIMULATED, ("Only its order and requirements were checked. "
                "Never installed in a real game.")),
)
KINDS = {"linux": "Native Linux games", "windows": "Windows games"}
UNTRIED = "Nothing of it was tried."


def ready() -> list[dict]:
    """The `preset` part of each one's notes, by name."""
    folder = resources.files(__package__) / "ready"
    found = [json.loads(each.read_text(encoding="utf-8"))["preset"]
             for each in folder.iterdir() if each.name.endswith(".notes.json")]
    return sorted(found, key=lambda preset: str(preset["name"]))


def level(preset: dict) -> str:
    kinds = {each["kind"] for each in preset["tries"]}
    return next((words for kind, words in LEVELS if kind in kinds), UNTRIED)


def sections(preset: dict) -> list[tuple[str, list[str]]]:
    """What the window says of one: headings, and the lines under each."""
    return [
        ("What was tried", [f"{each['date']}, {each['with']}. {each['text']}"
                            for each in preset["tries"]]),
        ("What was NOT tried", list(preset["not_tried"])),
        ("To do by hand", [f"{each['when'].capitalize()}, in {each['file']} write: "
                           f"{each['line']}\n{each['why']}" for each in preset["by_hand"]]),
        ("Good to know", list(preset["warnings"])),
        ("Left out", list(preset["left_out"])),
        ("Languages and download", [preset["languages"], preset["download"]]),
        ("Mods, in the versions checked", [
            f"{each['name']} {each['version']}" + (f" ({each['note']})" if each.get("note") else "")
            for each in preset["mods"]]),
    ]
