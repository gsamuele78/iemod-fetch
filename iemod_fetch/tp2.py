"""
Reading a mod's own .tp2 file.

The WeiDU logs record no version (all 796 component lines in the supplied logs
omit it) and `mod_downloads.json` pins nothing, so I previously reported that
this install could not be made reproducible. That was too pessimistic: the
authoritative answer is inside the mod itself. A .tp2 declares

    VERSION ~v4.2~
    AUTHOR ~someone@example.com~
    LANGUAGE ~English~ ~english~ ~english/setup.tra~
    ... GAME_IS ~bg2ee eet~ ...

so after installing we can read the real version, the games the mod itself says
it supports, and its languages - none of which any catalogue has to be trusted
for.

The parsing approach (strip comments first, then match quoted strings; ignore
`GAME_IS` guarded by NOT/! or followed by `? 1 : 0`) follows
scripts/manager/tp2.py in https://github.com/RiwsPy/lcc-docs (MIT,
(c) 2025 RiwsPy). Re-implemented here rather than vendored.
"""
import os
import re
from dataclasses import dataclass, field
from itertools import pairwise

from .predicates import PLANNED, Node, State, evaluate, leaves, parse, parse_group, reduce
from .weidu_lex import _skip, _string, _strip, keyword_ends, languages

_MAX_TP2_BYTES = 8 * 1024 * 1024

_COMMENT_LINE = re.compile(r"^//.*|\s//.*", re.MULTILINE)

# A WeiDU string closes on the mark that opened it: `~Use "smart" AI~` holds
# its quotes, and `~~~~~...~~~~~` holds tildes (checked against WeiDU 251's
# --list-components-json). Any of the three is one value: _first() takes it.
_QUOTED = r'(?:~~~~~(.*?)~~~~~|~([^~]*)~|"([^"]*)")'
_AUTHOR = re.compile(rf"\bAUTHOR\s*{_QUOTED}", re.IGNORECASE | re.DOTALL)
_BEGIN = re.compile(rf"\bBEGIN\s*{_QUOTED}", re.IGNORECASE | re.DOTALL)
# A positive game assertion: not negated, and not the `GAME_IS ~x~ ? 1 : 0`
# idiom, which yields a value rather than stating a requirement.
#
# The exclusion must look only at what immediately follows the closing quote.
# Anchoring it with `.*` under DOTALL (as the upstream regex does) lets a single
# `? 1 : 0` anywhere later in the file suppress every match in it.
_GAMES = re.compile(
    r"(?<!\bNOT\s)(?<!\!)(?:GAME_IS|ENGINE_IS|GAME_INCLUDES|GAME_SUPPORTS)"
    rf"\s+{_QUOTED}(?!\s*\?\s*1\s*:\s*0)",
    re.IGNORECASE)

# tp2 game tokens -> the identifiers used elsewhere in this tool
_GAME_ALIASES = {
    "bg1": "BG", "totsc": "BG", "tutu": "Tutu", "tutu_totsc": "Tutu", "bgt": "BGT",
    "soa": "BG2", "tob": "BG2", "bg2": "BG2",
    "bgee": "BGEE", "sod": "SoD", "bg2ee": "BG2EE", "eet": "EET",
    "iwd": "IWD", "how": "IWD", "totlm": "IWD", "iwd2": "IWD2",
    "iwdee": "IWDEE", "pst": "PST", "pstee": "PSTEE",
}


@dataclass
class Tp2Info:
    path: str
    version: str | None = None
    mod_name: str | None = None
    authors: list[str] = field(default_factory=list)
    games: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    # Every LANGUAGE declaration as (display name, language directory/code), in
    # order and WITH duplicates: WeiDU's `#lang` is the position in this list.
    language_decls: list[tuple[str, str]] = field(default_factory=list)

    @property
    def normalised_games(self) -> list[str]:
        """The declared games mapped onto this tool's identifiers."""
        out = []
        for token in self.games:
            mapped = _GAME_ALIASES.get(token.lower())
            if mapped and mapped not in out:
                out.append(mapped)
        return out

    def supports(self, game: str | None) -> bool | None:
        """
        True/False if the mod declares its games, None if it declares none.

        A tp2 that never calls GAME_IS installs anywhere, so silence means
        "no opinion", not "incompatible".
        """
        if not game or not self.normalised_games:
            return None
        return game in self.normalised_games


def strip_comments(content: str) -> str:
    return _COMMENT_LINE.sub("", _without_blocks(content))


def _without_blocks(content: str) -> str:
    """`/* ... */` out; one never closed stays. In one pass: a pattern looked
    for the end of each again, seconds for a file of them."""
    kept, at = [], 0
    while True:
        opened = content.find("/*", at)
        closed = content.find("*/", opened + 2) if opened >= 0 else -1
        if closed < 0:
            kept.append(content[at:])
            return "".join(kept)
        kept.append(content[at:opened])
        at = closed + 2


def parse_tp2(content: str, path: str = "<tp2>") -> Tp2Info:
    # comments out, strings whole: a `//` inside ~http://...~ or ~a // b~ is
    # text, so no field runs on past its closing mark (review of #57)
    clean = _strip(content)
    info = Tp2Info(path=path)

    # VERSION as a word of code, followed by its string: never `%VERSION%`
    # or a word inside a string (review of #57)
    for end in keyword_ends(clean, "VERSION"):
        value, _j = _string(clean, _skip(clean, end))
        if value is not None:
            info.version = value.strip() or None
            break
    match = _BEGIN.search(clean)
    if match:
        info.mod_name = _first(match.groups()).strip() or None

    info.authors = [a.strip() for a in map(_found, _AUTHOR.findall(clean)) if a.strip()]

    seen = set()
    for games in map(_found, _GAMES.findall(clean)):
        for raw_token in re.split(r"[\s,]+", games.strip()):
            token = raw_token.strip()
            if token and token.lower() not in seen:
                seen.add(token.lower())
                info.games.append(token)

    # (display name, directory): WeiDU's own reading, bare words included
    # (SCS's `LANGUAGE ~English~ ENGLISH ...`), never a LANGUAGE inside code
    for language in languages(content):
        name = language.name.strip()
        info.language_decls.append((name, language.directory.strip()))
        if name and name not in info.languages:
            info.languages.append(name)
    return info


def read_tp2(path: str) -> Tp2Info | None:
    """Parse a .tp2 from disk. Returns None rather than raising on any problem."""
    try:
        if os.path.getsize(path) > _MAX_TP2_BYTES:
            return None
        with open(path, encoding="utf-8", errors="replace") as fh:
            return parse_tp2(fh.read(), path=path)
    except OSError:
        return None


def read_mod_tp2(mod_dir: str, tp2_file: str) -> Tp2Info | None:
    """Read the tp2 that identifies an installed mod directory."""
    direct = os.path.join(mod_dir, tp2_file)
    if os.path.isfile(direct):
        return read_tp2(direct)
    for dirpath, _dirnames, filenames in os.walk(mod_dir):
        for name in filenames:
            if name.lower() == tp2_file.lower():
                return read_tp2(os.path.join(dirpath, name))
    return None


# ---------------------------------------------------- component constraints
# What WeiDU itself enforces when it installs a component (ADR-0025). Only the
# flag forms are read: REQUIRE_COMPONENT / FORBID_COMPONENT / REQUIRE_PREDICATE
# are legal ONLY as component flags, so finding them inside a component's text
# is unambiguous. A MOD_IS_INSTALLED inside an ACTION_IF is code, not a
# requirement, and is deliberately not read.
_STR = r'(?:~([^~]*)~|"([^"]*)"|%([^%]*)%|([^\s~"%()]+))'
# A component's BEGIN starts its own line, with its name on that line - or
# alone on it, the name on the next (LCA's `BEGIN` / `@800`). Mid-line BEGINs
# are code (`DEFINE_ASSOCIATIVE_ARRAY x BEGIN ~k~ => ~v~ END`, ACTION_IF
# blocks); EET's tp2 has 97 of those and 2 components. A block's BEGIN alone on
# its line is told from a component's by what follows: an assignment
# (`"a"="%a%"+1`, `"a" += 2`) or a list (`"a" , "b" => 1`, `~k~ ~l~`, `@1 @2`,
# `~only~ END`) is code. The name may
# be glued to BEGIN, lines below it, over several lines and of any length. The
# blanks are taken whole (`++`, `*+`): each text is passed over once.
_COMPONENT_START = re.compile(
    r'^[ \t]*BEGIN\b\s*+'
    r'(?>~~~~~[\s\S]*?~~~~~|~[^~]*~|"[^"]*"|%[^%\n]*%|@-?\d+|\w+(?=\s+DESIGNATED\b))'
    r'(?!\s*+(?:[-+*/&|^<>]*=|,|END\b|'
    # a second string is the name's feminine form; a third, or END, makes a list
    r'(?>~~~~~[\s\S]*?~~~~~|~[^~]*~|"[^"]*"|@-?\d+)\s*+(?:[~"%@]|END\b)))',
    re.IGNORECASE | re.MULTILINE)
_DESIGNATED = re.compile(r"\bDESIGNATED\s+(\d{1,18})\b", re.IGNORECASE)
# FORCED_SUBCOMPONENT is a SUBCOMPONENT that cannot be skipped: same group.
_SUBCOMPONENT = re.compile(r'(?:\b|(?<=FORCED_))SUBCOMPONENT\s+'
                           r'(~~~~~.*?~~~~~|~[^~]*~|"[^"]*"|@-?\d+)', re.IGNORECASE | re.DOTALL)


def _group_key(token: str) -> str:
    """A SUBCOMPONENT's group as WeiDU compares it: the string itself,
    however it is quoted (~G~, "G", ~~~~~G~~~~~), or the number of its
    translation (@1 and @01 are one)."""
    if token.startswith("@"):
        return f"@{int(token[1:])}"
    if token.startswith("~~~~~"):
        return token[5:-5]
    return token[1:-1]
_ARG = r'(?:~[^~]*~|"[^"]*"|%[^%]*%|[^\s~"%()@]+)'
_LABEL = re.compile(rf"\bLABEL\s+({_ARG})", re.IGNORECASE)
_REQUIRE_COMPONENT = re.compile(rf"\bREQUIRE_COMPONENT\s+{_STR}\s+{_STR}", re.IGNORECASE)
_FORBID_COMPONENT = re.compile(rf"\bFORBID_COMPONENT\s+{_STR}\s+{_STR}", re.IGNORECASE)
_REQUIRE_PREDICATE = re.compile(r"\bREQUIRE_PREDICATE\b", re.IGNORECASE)
_NEG = r"(?:NOT\s+|!\s*)"
_REQUIRE_FILE = re.compile(rf"\b(?P<kind>REQUIRE|FORBID)_FILE\s+{_QUOTED}", re.IGNORECASE)
# A component that refuses in its body rather than its header: DlcMerger's
# `ACTION_IF (NOT GAME_IS ~bgee~) BEGIN ABORT @50`.
_BODY_ABORT = re.compile(
    rf"\bACTION_IF\s*\(?\s*(?P<neg>{_NEG})?GAME_IS\s+(?P<game>{_ARG})\s*\)?\s*"
    r"BEGIN\s+(?:ABORT|FAIL)\b", re.IGNORECASE)

# What ENGINE_IS / GAME_INCLUDES hold on, in the games this tool plans for.
_ENGINE = {"bgee": ["BGEE"], "bg2ee": ["BG2EE", "EET"], "iwdee": ["IWDEE"],
           "pstee": ["PSTEE"]}
_INCLUDES = {"bg1": ["BGEE", "EET", "BG", "Tutu", "BGT"], "totsc": ["BGEE", "EET", "BG", "Tutu", "BGT"],
             "sod": ["BGEE", "EET"], "bg2": ["BG2EE", "EET", "BG2", "BGT"],
             "soa": ["BG2EE", "EET", "BG2", "BGT"], "tob": ["BG2EE", "EET", "BG2", "BGT"],
             "iwd": ["IWDEE", "IWD"], "how": ["IWDEE", "IWD"], "pst": ["PSTEE", "PST"]}


@dataclass
class Tp2Component:
    number: int
    requires: list[tuple[str, int]] = field(default_factory=list)
    forbids: list[tuple[str, int]] = field(default_factory=list)
    games: list[str] = field(default_factory=list)       # only on these (all hold)
    not_games: list[str] = field(default_factory=list)   # never on these
    group: str = ""                     # SUBCOMPONENT group, as WeiDU compares it
    unread: int = 0                                      # predicates not understood
    # what else its REQUIRE_PREDICATEs ask, as predicates.reduce gives it: "A
    # or B", and what depends on a file or a variable (ADR-0082); REQUIRE_FILE
    # and FORBID_FILE among them
    conditions: list[Node] = field(default_factory=list)
    # what its author offers it for, after SUBCOMPONENT: WeiDU looks at it in its
    # own menu alone, never in an install by mod_installer (ADR-0092)
    offered: Node | None = None
    label: str = ""
    deprecated: bool = False                             # WeiDU has it no more
    game_rules: int = 0                                  # game requirements read
    # the first of its SUBCOMPONENT group - the lowest DESIGNATED number, where
    # WeiDU starts looking (WeiDU 251, tpwork.ml) - when it is not that one:
    # WeiDU skips it "because it fails its requirements" when the first fails
    # its own
    leader: Tp2Component | None = field(default=None, compare=False, repr=False)
    # its games by its flags alone, before what its body ABORTs on: what WeiDU
    # asks of its group when it is the first
    flag_games: list[str] = field(default_factory=list, compare=False, repr=False)
    flag_not_games: list[str] = field(default_factory=list, compare=False, repr=False)


def _first(groups) -> str:
    return next((g for g in groups if g is not None), "")


def _found(groups: tuple[str, ...]) -> str:
    """The value of a findall() match of _QUOTED: its groups not taken are ''."""
    return next((g for g in groups if g), "")


def tp2_identity(name: str) -> str:
    """`cdtweaks/SETUP-CDTWEAKS.TP2` -> `cdtweaks`: how rules name a mod."""
    stem = os.path.splitext(os.path.basename(name.replace("\\", "/")))[0]
    if stem.lower().startswith("setup-"):
        stem = stem[6:]
    return re.sub(r"[^a-z0-9]", "", stem.lower())


def _unquote(text: str) -> str:
    text = text.strip()
    return text[1:-1] if text[:1] in "~\"%" and len(text) > 1 else text


# Games GAME_IS knows and no plan is for: named, so that a refusal says which
# (cdtweaks #1310 asks for iwd-in-bg2 and was said to need game "(none)").
_OTHER_GAMES = {"iwd-in-bg2": "IWD-in-BG2", "iwd_in_bg2": "IWD-in-BG2",
                "iwdinbg2": "IWD-in-BG2", "ca": "CA", "iwd1": "IWD", "tutu+totsc": "Tutu"}


def _games(text: str, keyword: str = "GAME_IS") -> list[str]:
    table = {"GAME_IS": None, "ENGINE_IS": _ENGINE, "GAME_INCLUDES": _INCLUDES}[
        keyword.upper()]
    out: list[str] = []
    for token in re.split(r"[\s,]+", _unquote(text).lower()):
        if not token:
            continue
        known = _GAME_ALIASES.get(token) or _OTHER_GAMES.get(token)
        names = table.get(token, []) if table is not None else [known] if known else []
        out.extend(n for n in names if n not in out)
    return out


def _require_games(component: Tp2Component, games: list[str]) -> None:
    """Every game requirement must hold, so they intersect."""
    if not games:
        return
    if component.game_rules == 0:
        component.games = list(games)
    else:
        component.games = [g for g in component.games if g in games] or ["(none)"]
    component.game_rules += 1


def _holds_on(test: Node) -> list[str]:
    """The games a game's test is true on: by its value on those this tool
    plans for, by name for the others (the classic ones)."""
    return [game for game in PLANNED if evaluate(test, State(game))] + [
        game for game in _games(test.args[1], test.args[0])
        if game not in PLANNED and game != "SoD"]


def _add_condition(component: Tp2Component, condition: Node) -> None:
    """What REQUIRE_PREDICATE asks for: each part that must hold by itself -
    a game, a component installed or not - goes with the flags of its kind;
    the rest ("A or B", a file) stays a condition, evaluated in the plan."""
    asked = reduce(condition, State("", identity=tp2_identity))
    for part in asked.args if asked.op == "all" else (asked,):
        if part.op in ("game", "not game") and any(
                evaluate(part, State(game)) is None for game in PLANNED):
            component.conditions.append(part)     # what a file says (GAME_INCLUDES ~sod~)
        elif part.op == "game":
            _require_games(component, _holds_on(part) or ["(none)"])
        elif part.op == "not game":
            component.not_games.extend(g for g in _holds_on(Node("game", part.args))
                                       if g not in component.not_games)
        elif part.op == "has":
            component.requires.append(part.args)
        elif part.op == "lacks":
            component.forbids.append(part.args)
        elif part != Node("number", (1,)):
            # a label's number, a sum: only the expression itself can be evaluated
            whole = any(leaf.args[:1] == ("computed",) for leaf in leaves(part))
            component.conditions.append(condition if whole else part)


def _number(text: str) -> int | None:
    text = text.strip()
    return int(text) if re.fullmatch(r"-?[0-9]{1,18}", text) else None


# WeiDU's inlined file, `<<<<<<<< name` ... `>>>>>>>>`: its text is file content,
# not tp2 code - EET_end.tp2 inlines a .d file that reads `BEGIN ~%file%~`.
_INLINED_FILE = re.compile(r"^[ \t]*<{8}.*?^[ \t]*>{8}", re.MULTILINE | re.DOTALL)


def component_number(chunk: str, previous: int) -> int:
    """
    WeiDU's numbering: DESIGNATED if given, else the previous component's
    number + 1 - not the position in the file. Measured: EEUITweaks' five
    undesignated components after DESIGNATED 5041 are 5042-5046.
    """
    designated = _DESIGNATED.search(chunk)
    return int(designated.group(1)) if designated else previous + 1


# Component flags: between BEGIN and the first action. LABEL, GROUP and
# DEPRECATED are legal only there, so the flags end at the first line that
# starts with something else (an action, a patch, ALWAYS-like code).
_FLAG_WORDS = ("BEGIN", "DESIGNATED", "SUBCOMPONENT", "FORCED_SUBCOMPONENT", "GROUP",
               "LABEL", "DEPRECATED", "REQUIRE_COMPONENT", "FORBID_COMPONENT",
               "REQUIRE_PREDICATE", "REQUIRE_FILE", "INSTALL_BY_DEFAULT", "NO_LOG_RECORD",
               "METADATA", "@", "~", '"')
# A REQUIRE_PREDICATE value can run over lines without parentheses: a line that
# starts like a predicate term continues it.
_PREDICATE_WORDS = frozenset(("OR", "AND", "NOT", "GAME_IS", "GAME_INCLUDES", "ENGINE_IS",
                              "MOD_IS_INSTALLED", "FILE_EXISTS", "FILE_EXISTS_IN_GAME",
                              "VARIABLE_IS_SET", "IS_AN_INT", "BIT_IS_SET"))
_DEPRECATED = re.compile(r"\bDEPRECATED\b")
_IN_QUOTES = re.compile(r'~[^~]*~|"[^"]*"')


def _flags(chunk: str) -> str:
    """The component's flag section: BEGIN up to its first action."""
    lines: list[str] = []
    for n, line in enumerate(chunk.split("\n")):
        word = line.strip().split(None, 1)[0].upper() if line.strip() else ""
        if n and word and not any(word.startswith(w) for w in _FLAG_WORDS) \
                and not _predicate_term(word) and not _lines_continue(lines):
            break
        lines.append(line)
    return "\n".join(lines)


def _predicate_term(word: str) -> bool:
    return word in _PREDICATE_WORDS or word[0] in "!(%" or word[0].isdigit()


def _lines_continue(lines: list[str]) -> bool:
    """True while a flag's argument is still open: an unclosed ~ string or (."""
    text = "\n".join(lines)
    return text.count("~") % 2 == 1 or text.count("(") > text.count(")")


def is_deprecated(flags: str) -> bool:
    """Whether a component's flag section has WeiDU treat it as not there:
    in no list, and "does not have a component N" when asked for."""
    return _DEPRECATED.search(_IN_QUOTES.sub("~~", flags)) is not None


def component_texts(content: str) -> list[tuple[int, str]]:
    """(number, its text) of every component of a tp2, comments left out."""
    clean = _INLINED_FILE.sub("", strip_comments(content))
    starts = [m.start() for m in _COMPONENT_START.finditer(clean)]
    out, previous = [], -1
    for start, end in pairwise([*starts, len(clean)]):
        previous = component_number(clean[start:end], previous)
        out.append((previous, clean[start:end]))
    return out


def parse_components(content: str) -> list[Tp2Component]:
    """Every component of a tp2 with the constraints WeiDU enforces on it."""
    components: list[Tp2Component] = []
    for designated, chunk in component_texts(content):
        component = Tp2Component(number=designated)
        group = _SUBCOMPONENT.search(chunk)
        component.deprecated = is_deprecated(_flags(chunk))
        component.group = _group_key(group.group(1)) if group else ""
        component.offered = parse_group(chunk, group.end()) if group else None
        label = _LABEL.search(chunk)
        component.label = _unquote(label.group(1)) if label else ""
        for match in _REQUIRE_COMPONENT.finditer(chunk):
            number = _number(_first(match.groups()[4:]))
            if number is not None:
                component.requires.append(
                    (tp2_identity(_first(match.groups()[:4])), number))
        for match in _FORBID_COMPONENT.finditer(chunk):
            number = _number(_first(match.groups()[4:]))
            if number is not None:
                component.forbids.append(
                    (tp2_identity(_first(match.groups()[:4])), number))
        for flag in _REQUIRE_PREDICATE.finditer(chunk):
            condition, _end = parse(chunk, flag.end())
            if condition is None:
                component.unread += 1
                continue
            _add_condition(component, condition)
        # a file on disk, relative to the game folder (not the game's resources:
        # one only in override does not count): a plan does not know it
        for match in _REQUIRE_FILE.finditer(chunk):
            test = "FILE_EXISTS" if match["kind"].upper() == "REQUIRE" else "NOT FILE_EXISTS"
            condition, _end = parse(f"{test} ~{_first(match.groups()[1:])}~ ~~", 0)   # its message
            if condition is not None:
                _add_condition(component, condition)
        component.flag_games = list(component.games)
        component.flag_not_games = list(component.not_games)
        for abort in _BODY_ABORT.finditer(chunk):
            games = _games(abort.group("game"))
            if abort.group("neg"):
                _require_games(component, games)        # aborts unless one of these
            else:
                component.not_games.extend(g for g in games
                                           if g not in component.not_games)
        components.append(component)
    # WeiDU looks a number up once, and takes the file's first component with it
    looked_up = sorted({one.number: one for one in reversed(components)}.values(),
                       key=lambda one: one.number)
    first: dict[str, Tp2Component] = {}
    for component in looked_up:
        if component.group:
            first.setdefault(component.group, component)
    for component in components:
        lead = first.get(component.group) if component.group else None
        component.leader = lead if lead is not None and lead is not component else None
    return components


def own_needs(content: str, tp2_file: str) -> dict[int, list[int]]:
    """
    {component: the components of its own tp2 it needs}, as the tp2 declares
    them: what it REQUIREs outright, and Sword Coast Stratagems' "installed
    before, or earlier in this run (a flag it sets)". Any other OR is a
    choice, not a need.
    """
    me = tp2_identity(tp2_file)
    out: dict[int, list[int]] = {}
    for component in parse_components(content):
        own = [component, *([component.leader] if component.leader else [])]
        needed = [number for one in own for tp2, number in one.requires if tp2 == me]
        for condition in (c for one in own for c in one.conditions):
            flagged = _needed_or_flagged(condition, me)
            if flagged is not None:
                needed.append(flagged)
        if needed:
            out[component.number] = list(dict.fromkeys(needed))
    return out


def _needed_or_flagged(node: Node, me: str) -> int | None:
    """N where `node` is "component N of this mod, or its flag is set"."""
    if node.op != "any" or len(node.args) != 2:
        return None
    by_op = {part.op: part.args for part in node.args}
    if set(by_op) != {"has", "unknown"} or by_op["has"][0] != me:
        return None
    number, (kind, said) = int(by_op["has"][1]), by_op["unknown"]
    flag = kind == "variable" and re.fullmatch(rf"IS_AN_INT\s+\S*component_{number}_installed",
                                               said)
    return number if flag else None
