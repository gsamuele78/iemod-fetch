"""
How to start the game once the plan is installed (GUI-AUDIT M8 item 71,
ADR-0054): a mod that replaces how the game starts is told to the player,
with the program to start and why.

Two do. EEex: its main component (`EEex.tp2` #1, LABEL
`B3-EEex-Main`) copies its loader into the game folder (`COPY ~EEex/loader~
~.~`), and its README says the game must then be started with
InfinityLoader.exe (EEex.exe before v0.9) - "any attempt to start the game
using the vanilla executable will result in a crash". It runs natively on
Windows, through Proton or Wine on Linux and through CrossOver on macOS
(its README's support table). Read at Bubb13/EEex a6d21ab, v1.3.1
(no licence file there: facts only); Chriz Easy BG's `docs/curation/components/EEEX.md` L28-29 says the
same. Its quick-menu core, #0, installs no loader and asks for nothing.

IEX (ADR-0088): its core (`IEX.tp2` #0) copies IEXLauncher.exe into a Windows
game and iex-launch.sh into a Linux one, and its docs/INSTALL.md says to start
the game with that. Read at sad0/IEX-releases v0.6.13 (GPL-3.0; facts only).

Pure: it reads planned logs' texts.
"""
import re
from collections.abc import Collection
from dataclasses import dataclass

_LINE = re.compile(r"^\s*~(?P<path>[^~]+)~\s+#\d+\s+#(?P<number>\d+)")

@dataclass(frozen=True)
class Loader:
    """A mod that changes how the game starts: the `components` that do, the
    `program` to start for each sys.platform prefix ("" for any other), `why`
    ({program} is the program), and what it says of systems (`notes`)."""
    components: frozenset[int]
    program: dict[str, str]
    why: str
    notes: dict[str, str]


# tp2 file name (lower case) -> what it changes
LOADERS = {
    "eeex.tp2": Loader(
        frozenset({1}), {"": "InfinityLoader.exe"},
        "EEex is installed: start the game with {program} in the game folder (EEex.exe for "
        "EEex before v0.9), never with the game's own program, which crashes once EEex is in.",
        {"linux": "On Linux EEex runs only with the Windows game, through Proton or Wine: "
                  "the native Linux game cannot start it.",
         "darwin": "On macOS EEex runs only with the Windows game, through CrossOver: the "
                   "native macOS game cannot start it."}),
    "iex.tp2": Loader(
        frozenset({0}), {"": "IEXLauncher.exe", "linux": "./iex-launch.sh"},
        "IEX is installed: start the game with {program} in the game folder. The game's own "
        "program starts it without IEX, and the mods that need it do nothing.",
        {"linux": "If the game is the Windows one, through Proton or Wine, start "
                  "IEXLauncher.exe instead.",
         "darwin": "IEX is for Windows and Linux, not for macOS: only the Windows game, "
                   "through something like CrossOver, could start it, and that is not tried."}),
}


def _tp2(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1].lower()


def _for(choices: dict[str, str], platform: str) -> str:
    return next((text for prefix, text in choices.items()
                 if prefix and platform.startswith(prefix)), choices.get("", ""))


def eeex_never(names: Collection[str]) -> str:
    """Why EEex, and what needs it, starts with no version in a game folder with
    these `names`: it has the native Linux program and not the Windows one.
    "" when that is not so, or not known."""
    lower = {name.lower() for name in names}
    if lower & {name.lower() for name in WINDOWS_GAME} or not any(map(_NATIVE.fullmatch, lower)):
        return ""
    return LOADERS["eeex.tp2"].notes["linux"]


def game_kind(names: Collection[str]) -> str | None:
    """"windows" or "linux": which system's game a folder with these names has,
    whatever their capitals; None when that is not known, or it has both."""
    lower = {name.lower() for name in names}
    windows = bool(lower & {name.lower() for name in WINDOWS_GAME})
    native = any(map(_NATIVE.fullmatch, lower))
    return None if windows == native else "windows" if windows else "linux"


def launch_advice(logs: dict[str, str], platform: str) -> list[dict]:
    """
    For each planned log ({label: text}) that installs a component which
    changes how the game starts: {"log", "tp2", "component", "program",
    "why", "platform_note"}. `platform` is sys.platform's value; a note is
    added off Windows.
    """
    out = []
    for label, text in logs.items():
        seen = set()
        for line in text.splitlines():
            match = _LINE.match(line)
            if not match:
                continue
            tp2, number = _tp2(match["path"]), int(match["number"])
            loader = LOADERS.get(tp2)
            if loader is None or number not in loader.components or tp2 in seen:
                continue
            seen.add(tp2)
            program = _for(loader.program, platform)
            out.append({"log": label, "tp2": tp2, "component": number, "program": program,
                        "why": loader.why.format(program=program),
                        "platform_note": _for(loader.notes, platform)})
    return out


# What only the archive for one system holds, and the programs of a game of
# that system (IEX.tp2 v0.6.13 L676-689, which copies one or the other)
IEX_WINDOWS, IEX_LINUX = "bin/win64/IEXLauncher.exe", "bin/linux64/iex-launch.sh"
WINDOWS_GAME = ("Baldur.exe", "BaldurII.exe", "SiegeOfDragonspear.exe")
LINUX_GAME = ("BaldursGateII",)
_NATIVE = re.compile(r"baldursgate(ii)?(64)?", re.IGNORECASE)      # BG:EE's and BG2:EE's
_PRE_RELEASE = ("IEX is a pre-release: its author asks for a copy of the game or a save you can "
                "lose, and wrote of several versions that they were not tested with EET. It is for "
                "BG2:EE and EET at patch 2.7.3 only.")


def iex_issues(planned: Collection[tuple[str, int]], present: Collection[tuple[str, int]],
               copy: Collection[str], game: Collection[str],
               where: str = "the mods folder", capitals: bool = False) -> list[str]:
    """
    What to say before installing IEX (ADR-0088). `planned` and `present`: the
    (tp2 file name, number) of the plan and of the game; `copy`: which of
    IEX_WINDOWS and IEX_LINUX the copy to install has; `game`: which of the
    programs above the game folder has; `where` the copy is; `capitals`: the
    mods are lower-cased for a file system that tells capitals apart. What is
    not known is not said, nor of a core that is in the game already.
    """
    core = ("iex.tp2", 0)
    out = []
    if core in planned and core not in present:
        out += _before_iex(copy, game, where, capitals)
    if core in (*planned, *present) and any(tp2 == "eeex.tp2"
                                            for tp2, _number in (*planned, *present)):
        out.append("EEex and IEX are both there, and each replaces the other: keep one of the "
                   "two. IEX's installer refuses a game with EEex in it.")
    return out


def _before_iex(copy: Collection[str], game: Collection[str], where: str,
                capitals: bool) -> list[str]:
    out = [_PRE_RELEASE]
    windows, linux = set(game) & set(WINDOWS_GAME), set(game) & set(LINUX_GAME)
    wanted = ("windows-x64" if windows and IEX_WINDOWS not in copy and IEX_LINUX in copy else
              "linux-x64" if linux and not windows and IEX_LINUX not in copy
              and IEX_WINDOWS in copy else "")
    if wanted:
        out.append(f"The copy of IEX in {where} is for the other system: the game's "
                   f"program is {min(windows or linux)}, so it needs the archive "
                   f"IEX-...-{wanted}.zip of the same release. The game decides which, not the "
                   f"computer. With this one IEX's installer finds no program to copy.")
    if capitals:
        out.append("On Linux the mods are lower-cased for mod_installer, and IEX's installer "
                   "looks for some of its own files with their capitals: it does not make the "
                   "stand-in for EEex, WeiDU says that all went well, and the mods that need it "
                   "are then refused. This program cannot mend that yet: take IEX, and "
                   "every mod that needs it, out of this plan, and install them by hand with "
                   "WeiDU afterwards, as IEX's docs/INSTALL.md says.")
    return out
