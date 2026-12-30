"""
What a game's patch breaks among the mods of a plan (ADR-0087).

Patch 2.7 renamed the function the interface asks its texts with: t() in
util.lua is getUiString() now. A mod that still calls t() shows empty labels
there, unless something defines t() again; one that calls only getUiString()
shows them on 2.6. That rename is what four authors wrote while fixing it
(the sources in USERS and PROVIDERS), not a measurement of the game made here.

What a mod calls and what it defines is counted in the copy that will be
installed, never taken from its VERSION: Infinity UI++ v1.23 declares v1.15
and v1.25 declares v1.24, and EE Fixpack's master, which has the alias, says
Beta 2 as the release without it does. The tables say only which mods to
count in, where, and who says so.

Where a provider stands in the order is not looked at: the alias is in
util.lua, or made while the game runs, and no mod in USERS replaces util.lua.
That is deduced from their sources; nothing here was tried in a game.

Pure: it is given the texts, the versions and the patch level.
"""
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from .versions import compare

NEW, OLD = "2.7", "2.6"
SOURCES = (".menu", ".lua", ".tp2", ".tph", ".tpa")    # what may hold a call

_T = re.compile(r"(?<![\w.:'%])t\(\s*['\"\w]")
_GET = re.compile(r"(?<![\w.:])getUiString\(\s*['\"\w]")
# An alias, or a t() that only hands on: not any `function t(`. Dragonspear
# UI++ 22.01.3 defines one that keeps the game's own t for itself.
_MAKES_T = re.compile(r"(?<![\w.])t[ \t]*=[ \t]*getUiString\b"
                      r"|\bfunction[ \t]+t[ \t]*\(\s*\w+\s*\)\s*return\s+getUiString\b"
                      r"|%missing%[ \t]*=[ \t]*%known%")          # BWS-FR-Fixpack: either name
# Lua's comments and WeiDU's: a remedy, or a call, that is only written about.
# A tp2 writes Lua's line ends as %WNL%, on one line of its own.
_COMMENT = re.compile(r"--(?:(?!%WNL%|%LNL%).)*|(?<!:)//.*")
_MAKES_GET = re.compile(r"(?<![\w.])getUiString[ \t]*=[ \t]*t\b"
                        r"|%missing%[ \t]*=[ \t]*%known%")


@dataclass(frozen=True)
class Texts:
    """How a copy of a mod asks the interface's texts: its calls of each
    name, and whether it defines the one the game may lack."""
    t: int = 0
    get: int = 0
    makes_t: bool = False
    makes_get: bool = False


def count(texts: Iterable[str]) -> Texts:
    t = get = 0
    makes_t = makes_get = False
    for raw in texts:
        text = _COMMENT.sub("", raw)
        t += len(_T.findall(text))
        get += len(_GET.findall(text))
        makes_t = makes_t or _MAKES_T.search(text) is not None
        makes_get = makes_get or _MAKES_GET.search(text) is not None
    return Texts(t, get, makes_t, makes_get)


@dataclass(frozen=True)
class Mod:
    """A row: `look` is the one file to count in, from the mod's folder, or
    None for every source of it; `components` those that matter, None for any."""
    name: str
    source: str
    look: str | None = None
    components: frozenset[int] | None = None


IWDUI = "iwdee-ui-bgee.tp2"
# tp2 file name (lower case, without setup-) -> the mod. `source`: where the
# calls, or the alias, were read.
USERS = {
    # its content folder keeps menus of older patches beside the one used
    "infinity_ui.tp2": Mod("Infinity UI++", "Renegade0/InfinityUI v1.23-v1.42, content/UI.MENU",
                           look="content/UI.MENU", components=frozenset({0})),
    "leui.tp2": Mod("LeUI", "r-e-d/LeUI v4.9.1; its pull request 10",
                    components=frozenset({0})),
    "leui-bg1ee.tp2": Mod("LeUI-BG1EE", "r-e-d/LeUI-BG1EE 8df393e", components=frozenset({0})),
    "leui-sod.tp2": Mod("LeUI-SoD", "r-e-d/LeUI-SoD 98dd3bf", components=frozenset({0})),
    # those whose includes name a file that calls it, of its 67
    "eeuitweaks.tp2": Mod("EEUITweaks", "r-e-d/EEUITweaks v4.0.7", components=frozenset({
        1000, 1010, 1040, 1041, 1070, 1090, 1091, 2010, 2050, 2070, 2900, 3000, 3010, 3020,
        3028, 3050, 3051, 4005, 4006, 4030, 4040})),
    "dragonspear_ui++.tp2": Mod("Dragonspear UI++", "anongit/DragonspearUI 22.01.3; "
                                                    "Renegade0/DragonspearUI issue 3",
                                components=frozenset({1})),
    "tipun_gui.tp2": Mod("Tipun's User Interface", "tipun81/tipun_gui_mod 7e030bf",
                         components=frozenset({10})),
    "pocket_play_ui.tp2": Mod("Pocket-play UI++", "Renegade0/PocketPlayUI 59ae27d",
                              look="override/UI.MENU", components=frozenset({0})),
    IWDUI: Mod("IWDEE-UI-BGEE", "AedrianRansom/IWDEE-UI-BGEE v1.9, each UI.MENU",
               components=frozenset({0, 1})),
    # what puts t() back since v5.1 calls it too: everything, two sliders, the cheat menu
    "hiddengameplayoptions.tp2": Mod(
        "Hidden Gameplay Options", "Argent77/A7-HiddenGameplayOptions v5.1, menu/ui-*.menu, "
        "lib/ui_slider_*.tph", components=frozenset({0, 29, 30, 200})),
}
PROVIDERS = {
    "hiddengameplayoptions.tp2": Mod(
        "Hidden Gameplay Options", "Argent77/A7-HiddenGameplayOptions v5.1, tp2 L41-43 (ALWAYS)"),
    "eefixpack.tp2": Mod(
        "EE Fixpack", "Gibberlings3/EE_Fixpack 215d3aa (master; in no release)",
        look="files/tph/function_t.tph", components=frozenset({0})),
    "eeex.tp2": Mod(
        "EEex", "Bubb13/EEex v1.1.0, EEex_Fix.lua L299-311 (both ways)",
        look="copy/EEex_scripts/EEex_Fix.lua", components=frozenset({1})),
    "iex.tp2": Mod(
        "IEX", "sad0/IEX-releases v0.6.13, docs/FEATURES.md, \"UI text function alias\"",
        look="IEX_GameFixes.lua", components=frozenset({0})),
    IWDUI: Mod("IWDEE-UI-BGEE", "AedrianRansom/IWDEE-UI-BGEE v1.9, its component patch27",
               components=frozenset({4})),
    "bws-fr-fixpack.tp2": Mod(
        "BWS-FR-Fixpack", "Selphira/BWS-FR-Fixpack 1e2f059 (both ways)",
        look="lib/fix_ui_functions.tph", components=frozenset({28})),
}
EET = "eet.tp2"


@dataclass
class Breaks:
    issues: list[str] = field(default_factory=list)      # what will be broken in the game
    notes: list[str] = field(default_factory=list)       # small, or not known for sure


def tp2_name(path: str) -> str:
    """The key of the tables, from a WeiDU.log's or a plan's tp2 path."""
    return path.replace("\\", "/").rsplit("/", 1)[-1].lower().removeprefix("setup-")


def _chosen(row: Mod, numbers: Iterable[int] | None) -> bool:
    return numbers is not None and (row.components is None
                                    or not row.components.isdisjoint(numbers))


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def breaks(level: str | None, planned: Mapping[str, Iterable[int]],
           texts: Mapping[str, Texts], versions: Mapping[str, str | None],
           game: Texts | None = None) -> Breaks:
    """
    What patch `level` breaks in one game: `planned` is {tp2_name: components}
    of all that will be in it, `texts` and `versions` those of each copy that
    will be installed, `game` those of the util.lua its override/ has. A patch
    that is not known, or a copy that was not read, is said nothing of.
    """
    out = Breaks()
    there = [key for key, row in PROVIDERS.items() if _chosen(row, planned.get(key))]
    # a mod of USERS that defines it (Infinity UI++ v1.27 on) does so for all,
    # unless it is a component of its own that does (PROVIDERS)
    makers = [*there, *(key for key, row in USERS.items()
                        if key not in PROVIDERS and _chosen(row, planned.get(key)))]
    given = any(texts[key].makes_t if level == NEW else texts[key].makes_get
                for key in makers if key in texts)
    if game is not None:
        given = given or (game.makes_t if level == NEW else game.makes_get)
    empty = []
    for key, row in USERS.items():
        uses = texts.get(key)
        if uses is None or not _chosen(row, planned.get(key)):
            continue
        if level == NEW and uses.t:
            empty.append(row.name + (" (in part)" if uses.get else ""))
        elif level == OLD and uses.get:
            empty.append(row.name + (" (in part)" if uses.t and not uses.makes_t else ""))
    if level and empty and not given:
        out.issues.append(_empty_labels(
            level, empty, [PROVIDERS[k].name for k in there if k in texts],
            [PROVIDERS[k].name for k in there if k not in texts]))
    if level == NEW and 0 in planned.get(EET, ()) and compare(versions.get(EET), "15") == -1:
        out.issues.append(
            f"EET {versions[EET]} on a game at patch 2.7: take EET v15.0 or later. EET "
            f"v14.1's readme asks for patch 2.6.6.0, and on 2.7.3.0 a game with it and "
            f"EET_gui stopped at its start (EET's issue 209, where one of its developers "
            f"answers that 14.1 is not fully compatible with patch 2.7).")
    if level == OLD and 0 in planned.get(EET, ()) and compare(versions.get(EET), "15") in (0, 1):
        out.notes.append(
            f"EET {versions[EET]} on a game at patch 2.6: its readme asks for 2.7.3.0 of both "
            f"games. One of its functions, a hint on the campaign's buttons, uses a name only "
            f"patch 2.7 has; what else would go wrong is not known.")
    return out


def _empty_labels(level: str, mods: list[str], outdated: list[str], unread: list[str]) -> str:
    if level == OLD:
        return (f"Some labels and buttons of {_join(mods)} are likely to be empty: the game "
                f"is at patch 2.6, and this version asks its texts with a function that only patch 2.7 has. "
                f"Add EEex v1.1.0 or later (Windows' game only), or take a version of the mod "
                f"made for 2.6.")
    old = (f" The plan has {_join(outdated)}, in a version without the remedy." if outdated else "")
    old += (f" The plan has {_join(unread)}, which could not be read here: it may do it."
            if unread else "")
    if USERS[IWDUI].name in mods:
        old += " IWDEE-UI-BGEE has the remedy as its component 4."
    return (f"Some labels and buttons of {_join(mods)} are likely to be empty: patch 2.7 renamed "
            f"the function that gives them their texts, t(), and nothing found in this plan puts "
            f"it back.{old} "
            f"Add Hidden Gameplay Options v5.1 or later (any of its components does it). "
            f"EEex v1.1.0 or later does it too, for Windows' game only; so does EE Fixpack's "
            f"current master from GitHub, not its Beta 2 release, but not for EET: it would have "
            f"to be on BG2:EE before EET, which this program does not do, and on BG:EE alone it "
            f"does not reach the EET game.")
