"""
Which language of a game the mods' texts go to (ADR-0100).

An Enhanced Edition has a dialog.tlk for each language, in lang/. WeiDU puts the
texts a mod adds into one of them alone: that of --use-lang, which it keeps in
the game's weidu.conf (measured, WeiDU 251). Played in another language, the
game has none of them. A language with no folder in lang/ ends WeiDU with a fatal
error and exit status 0. It is not the language each mod is installed in (ADR-0024).
"""
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from .gamedir import identify
from .langcodes import LANGUAGES, canonical

ENGLISH = "en_US"
_FOLDER = re.compile(r"([a-z]{2})_([a-z]{2})", re.IGNORECASE)
_KEPT = re.compile(r"^\ufeff?\s*lang_dir\s*=\s*([a-z]{2})_([a-z]{2})(?!\w)",
                   re.IGNORECASE | re.MULTILINE)
NAMES = dict(LANGUAGES)
_GAMES = {"BGEE": "BG:EE", "BG2EE": "BG2:EE", "EET": "BG2:EE"}


def _code(match: re.Match) -> str:
    return f"{match[1].lower()}_{match[2].upper()}"


def name(code: str) -> str:
    return f"{NAMES[code]} ({code})" if code in NAMES else code


def _entry(folder: str, wanted: str) -> str | None:
    """`wanted` in `folder`, whatever its capitals."""
    try:
        return next((os.path.join(folder, one) for one in sorted(os.listdir(folder))
                     if one.lower() == wanted), None)
    except OSError:
        return None


def languages(game: str) -> list[str] | None:
    """Those `game` has texts of that WeiDU can read; None where that is no matter: no
    lang/, and no Enhanced Edition either. One without its lang/ stops WeiDU too, and so
    does one without lang/en_US, whatever the language (measured): it has none."""
    lang = _entry(game, "lang")
    if lang is None:
        return [] if identify(game) else None
    try:
        names = sorted(os.listdir(lang))
    except OSError:
        return []
    found = [_code(match) for one in names if (match := _FOLDER.fullmatch(one))
             and _readable(_entry(os.path.join(lang, one), "dialog.tlk"))]
    return found if ENGLISH in found else []


def _readable(tlk: str | None) -> bool:
    """A TLK file by its head: an empty one, half downloaded, stops WeiDU."""
    if tlk is None:
        return False
    try:
        with open(tlk, "rb") as fh:
            head = fh.read(18)
    except OSError:
        return False
    return len(head) == 18 and head.startswith(b"TLK V1  ")


def kept(game: str) -> str | None:
    """The one WeiDU last put texts in, by the game's weidu.conf."""
    path = _entry(game, "weidu.conf")
    if path is None:
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            match = _KEPT.search(fh.read())
    except OSError:
        return None
    return _code(match) if match else None


def common(games: Sequence[str]) -> list[str] | None:
    """The languages every one of `games` has; None when none of them tells."""
    known = [found for game in games if (found := languages(game)) is not None]
    if not known:
        return None
    order = {code: n for n, (code, _name) in enumerate(LANGUAGES)}
    return sorted(set(known[0]).intersection(*known[1:]), key=lambda c: (order.get(c, 99), c))


@dataclass
class Choice:
    code: str
    offered: list[str] | None           # None: not known, an older game
    first: str                          # what it is with nothing `asked`
    begun: bool = False                 # an installation goes on in it
    problem: str | None = None          # WeiDU would not start
    notes: list[str] = field(default_factory=list)


def choose(games: Mapping[str, str], preferences: Sequence[str] = (), asked: str | None = None,
           begun: Sequence[str] = (), modded: Sequence[str] = (),
           imported: tuple[str, str | None] | None = None) -> Choice:
    """
    The language of `games` ({name: folder}) the texts go to: the one an
    installation was `begun` in (more than one: it cannot go on), else the one `asked` for, else the first of
    `preferences` that all of them have, else English, else the first they have.
    `modded`: the names of the games with mods in them already. `imported`: the folder of
    a BG:EE that EET takes the texts of with nothing left to install in it, and the
    language EET is installed in, None if not known.
    """
    preferences = [canonical(code) or code for code in preferences]
    asked = (canonical(asked) or asked) if asked else None
    offered = common(list(games.values()))
    there = offered if offered is not None else [*preferences, ENGLISH]
    first = next((code for code in (*preferences, ENGLISH, *there) if code in there), ENGLISH)
    choice = Choice(begun[0] if begun else asked or first, offered, first, bool(begun))
    if offered is not None and choice.code not in offered:
        has = "; ".join(f"{_GAMES.get(game, game)} has "
                        + (", ".join(map(name, found)) or "none that WeiDU can use: it wants a good "
                           "dialog.tlk in lang/en_US too, whatever the language")
                        for game, folder in games.items()
                        if (found := languages(folder)) is not None)
        choice.problem = (f"the mods' texts cannot go to {name(choice.code)}: it is not in lang/ "
                          f"of {'the game' if len(games) == 1 else 'both games'} ({has})")
    if len(begun) > 1:
        choice.problem = (f"what is installed so far has its texts in more than one language of the "
                          f"game, {' and '.join(map(name, begun))}: restore the backup and install "
                          f"from the beginning")
    elif begun and begun[0] != (asked or first):
        choice.notes.append(
            f"the installation was begun in the game's {name(begun[0])} texts, and goes on in "
            f"them: play the game in that language. For {name(asked or first)}, restore the "
            f"backup and install from the beginning")
    elif not begun:
        for game in modded:
            was = kept(games[game])
            if was and was != choice.code:
                choice.notes.append(
                    f"the mods already in {_GAMES.get(game, game)} have their texts among "
                    f"the game's {name(was)} ones, and not the {name(choice.code)}")
        if not asked and preferences and choice.code != preferences[0]:
            choice.notes.append(f"{'the game has' if len(games) == 1 else 'the games have'} no "
                                f"{name(preferences[0])}: the mods' texts go to {name(choice.code)}")
    if imported and not choice.problem:
        _what_eet_imports(choice, *imported)
    return choice


def _what_eet_imports(choice: Choice, bgee: str, eet: str | None) -> None:
    """EET reads BG:EE's texts in the language of BG:EE's weidu.conf; without one in
    that EET itself is installed in, where BG:EE has it (its lib/bgee_dir.tph, 15.0). What
    the plan installs there writes it; here there is nothing left to install."""
    was = kept(bgee)
    log = _entry(bgee, "weidu.log")
    if was and was != choice.code:
        choice.problem = (
            f"EET would take BG:EE's texts in {name(was)}, and not in {name(choice.code)}: "
            f"weidu.conf in {bgee} says so, "
            + ("from mods put in it before" if log and os.path.getsize(log) else "from before")
            + f", and nothing is left to install there that would change it. Three ways: play in {name(was)}; bring BG:EE back to how "
            f"it was before those mods; or, if they add no texts (DLC Merger adds none), delete "
            f"that weidu.conf")
    elif not was and eet and eet != choice.code and eet in (languages(bgee) or ()):
        choice.notes.append(
            f"EET takes BG:EE's texts in the language EET itself is installed in, for nothing "
            f"else is installed in BG:EE: {name(eet)}, and not {name(choice.code)}")
