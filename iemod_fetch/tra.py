"""
Component names, the way WeiDU prints them (M2).

A component tree is useless as a list of numbers. The names live in the mod's
own files: the tp2 says `BEGIN @100`, a LANGUAGE block says which .tra files
hold language N, and the .tra file says `@100 = ~Smarter mages~`. WeiDU
resolves them and prints `Group -> Name: VERSION` for --list-components and in
WeiDU.log. This module does the same resolution, deterministically and without
running WeiDU, so a GUI can show names for a mod that is merely staged.

It is measured against WeiDU 251's own --list-components on real mods
(docs/TESTING.md, tools/tra_benchmark.py); what it cannot resolve - a name
built at install time, a .tra file loaded by code - it reports as unresolved
rather than guessing.

Pure: the caller supplies `read(path) -> Optional[str]` for the .tra files, so
the core never touches the filesystem.
"""
import re
from dataclasses import dataclass, field
from collections.abc import Callable, Sequence

from .languages import choose_language
from .tp2 import (_COMPONENT_START, _INLINED_FILE, _SUBCOMPONENT, _flags, component_number,
                  is_deprecated)
from .weidu_lex import (Language, _skip, _string, _strings_after, _strip, _token,  # noqa: F401
                        keyword_ends, languages)

Reader = Callable[[str], str | None]


# --------------------------------------------------------------- .tra files
_REF = re.compile(r"@(-?\d{1,18})")
_BARE = re.compile(r"[^\s~\"%@\[\]/]+")


def parse_tra(text: str) -> dict[int, str]:
    """`@N = ~text~ [~female text~] [[SOUND]]`, in order; later entries win."""
    out: dict[int, str] = {}
    i, n = 0, len(text)
    while i < n:
        i = _skip(text, i)
        match = _REF.match(text, i)
        equals = _skip(text, match.end()) if match else n      # comments may be between
        if not match or not text.startswith("=", equals):
            # Not an entry: resynchronise on the next @, as WeiDU's lexer would
            # fail here; better one lost entry than a whole file.
            j = text.find("@", i + 1)
            if j < 0:
                break
            i = j
            continue
        start = _skip(text, equals + 1)
        value, j = _string(text, start)
        if value is None:
            # WeiDU also takes a bare word: thepicturestandard's `@30=BG1NPC`.
            bare = _BARE.match(text, start)
            if not bare:
                i = start
                continue
            value, j = bare.group(0), bare.end()
        out[int(match.group(1))] = value
        j = _skip(text, j)
        female, k = _string(text, j)           # an optional second (female) string
        if female is not None:
            j = k
        j = _skip(text, j)
        if j < n and text[j] == "[":            # an optional [SOUND]
            close = text.find("]", j)
            j = n if close < 0 else close + 1
        i = j
    return out


# ---------------------------------------------------------- the tp2 itself
@dataclass
class ComponentName:
    """
    One component as WeiDU describes it. The field names follow WeiDU's own
    `--list-components-json`: `subgroup` is the SUBCOMPONENT, `groups` the
    GROUPs, `labels` the LABELs, `forced` a FORCED_SUBCOMPONENT.
    """
    number: int
    name: str                    # what WeiDU prints: "Subgroup -> Name: VERSION"
    title: str = ""              # the component's own name
    subgroup: str = ""           # its SUBCOMPONENT, resolved
    resolved: bool = True        # False when a reference had no text
    groups: list[str] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    forced: bool = False
    deprecated: bool = False     # WeiDU hides it from every list


_BACKUP = re.compile(r"^[ \t]*BACKUP\s+", re.IGNORECASE | re.MULTILINE)


# a string, to be left as it is, or the glued word
_GLUED_VERSION = re.compile(r'''(~~~~~[\s\S]*?~~~~~|~[^~]*~|"[^"]*"|%[^%\n]*%)|((?i:VERSION))@''')


def _preamble(body: str) -> str:
    """What stands before the first component; `body` has no comments and no
    inlined files. `VERSION@7` is two words to WeiDU."""
    first = _COMPONENT_START.search(body)
    head = body[:first.start()] if first else body
    return _GLUED_VERSION.sub(lambda m: m[1] or f"{m[2]} @", head)


def _version(body: str) -> str | None:
    """The preamble's VERSION as written - a string, a @reference or a bare
    word - or None without one. An empty string is one: WeiDU prints its ": "
    too. Only before the first component: the same word later is code or text."""
    head = _preamble(body)
    for end in keyword_ends(head, "VERSION"):
        if head[end - len("VERSION"):end] != "VERSION":
            continue                    # WeiDU's words are in capitals
        at = _skip(head, end)
        value, j = _string(head, at)
        if value is not None:
            return head[at:j]
        bare = re.compile(r"[^\s~\"%]+").match(head, at)
        return bare.group(0) if bare else None
    return None


# a value WeiDU might have taken for a version, unquoted: `v1`, `3.01`, `@7`
_UNQUOTED_VERSION = re.compile(r"@-?\d+|[vV]?\d[\w.]*")


def _miswritten(head: str, end: int) -> str | None:
    """The word ending at `end` when it is `version` not in capitals, opening
    its line, with a version after it."""
    word = head[end - len("VERSION"):end]
    line = head[head.rfind("\n", 0, end) + 1:end - len("VERSION")]
    if word == "VERSION" or line.strip():
        return None
    at = _skip(head, end)
    return word if (_string(head, at)[0] is not None
                    or _UNQUOTED_VERSION.match(head, at)) else None


def _refusal(body: str) -> str | None:
    """Why WeiDU would reject this tp2 whole, where that is known."""
    head = _preamble(body)
    # Judged where it can only be the directive: before the first ALWAYS, and
    # right after an ALWAYS or an END. Elsewhere the word may be another's:
    # `OUTER_SPRINT version ~3~` is accepted, on two lines too.
    code = next(iter(keyword_ends(head, "ALWAYS")), len(head))
    for end in keyword_ends(head, "VERSION"):
        word = _miswritten(head, end)
        before = head[:end - len("VERSION")].split()
        if word and (end <= code or before[-1:] in (["ALWAYS"], ["END"])):
            return (f"WeiDU rejects this mod's tp2: it writes `{word}` where WeiDU knows "
                    "only `VERSION`, so none of it installs")
    return None


def _strings(langs: Sequence, index: int, read: Reader, folder: str,
             weidu_os: str) -> dict[int, str]:
    """The .tra entries of language `index`."""
    strings: dict[int, str] = {}
    if 0 <= index < len(langs):
        for path in langs[index].tra_files:
            text = read(_variables(path, folder, langs[index], weidu_os))
            if text is not None:
                strings.update(parse_tra(text))
    return strings


def mod_folder(tp2: str, path: str = "") -> str:
    """
    What WeiDU calls %MOD_FOLDER% (tpstate.ml). The directory `path`, the
    tp2's, sits in when it is named like the tp2 (`x/x.tp2`, `x/setup-x.tp2`).
    Else the first directory of the BACKUP directive: LCA keeps `EE/LCA.tp2`
    with `BACKUP ~LCA/backup~`, so its `%MOD_FOLDER%/tra/...` points into LCA/.
    The order matters for `BACKUP ~weidu_external/backup/x~`, the form current
    mods use: read from BACKUP alone, none of their names was found.
    """
    parts = path.replace("\\", "/").split("/")
    if len(parts) > 1:
        stem = parts[-1].lower().rpartition(".")[0].removeprefix("setup-")
        if stem == parts[-2].lower():
            return parts[-2]
    clean = _strip(tp2)
    match = _BACKUP.search(clean)
    if not match:
        return ""
    value, _j = _string(clean, match.end())
    return value.replace("\\", "/").partition("/")[0] if value else ""


def _variables(path: str, folder: str, language: Language, weidu_os: str) -> str:
    """The variables WeiDU defines before it reads a LANGUAGE's .tra files."""
    for name, value in (("MOD_FOLDER", folder), ("LANGUAGE", language.directory),
                        ("WEIDU_OS", weidu_os)):
        path = re.sub(f"%{name}%", value.replace("\\", "/"), path, flags=re.IGNORECASE)
    return path


def _text(token: str, strings: dict[int, str]) -> tuple[str, bool]:
    token = token.strip()
    if token.startswith("@"):
        try:
            number = int(token[1:])
        except ValueError:
            return token, False
        if number in strings:
            return strings[number], True
        return f"UNDEFINED STRING:   @{number}", False     # what WeiDU prints
    value, _j = _string(token, 0)
    return (value, True) if value is not None else (token, False)


def _argument(chunk: str, at: int) -> str:
    """The string or @reference that follows position `at`."""
    i = _skip(chunk, at)
    if chunk.startswith("@", i):
        match = re.match(r"@-?\d+", chunk[i:])
        return match.group(0) if match else ""
    value, j = _string(chunk, i)
    return chunk[i:j] if value is not None else ""


def component_names(tp2: str, language_index: int, read: Reader,
                    folder: str | None = None, weidu_os: str = "win32",
                    path: str = "") -> list[ComponentName]:
    """
    Every component's name in language `language_index`, as WeiDU prints it.

    `read(path)` returns a .tra file's text (paths as the tp2 writes them,
    after %MOD_FOLDER%, %LANGUAGE% and %WEIDU_OS%), or None when it does not
    exist. `weidu_os` is what WeiDU calls the platform: win32, osx or unix;
    a few mods keep per-platform .tra files. `folder` overrides %MOD_FOLDER%,
    which otherwise is read from `path` (the tp2's) and BACKUP, as WeiDU does.
    """
    clean = _strip(tp2)
    if folder is None:
        folder = mod_folder(tp2, path)
    strings = _strings(languages(tp2), language_index, read, folder, weidu_os)
    body = _INLINED_FILE.sub("", clean)
    said = _version(body)
    version = None if said is None else _text(said, strings)[0]
    starts = list(_COMPONENT_START.finditer(body))
    out = []
    number = -1
    for position, match in enumerate(starts):
        end = starts[position + 1].start() if position + 1 < len(starts) else len(body)
        chunk = body[match.start():end]
        number = component_number(chunk, number)
        title, ok = _text(_argument(chunk, chunk.upper().find("BEGIN") + 5), strings)
        subgroup, sub_ok = "", True
        sub = _SUBCOMPONENT.search(chunk)
        if sub:
            subgroup, sub_ok = _text(sub.group(1), strings)
        name = f"{subgroup} -> {title}" if sub else title
        # WeiDU prints a component on one line: a line break in its text is a space.
        name = _one_line(name)
        if version is not None:
            name = f"{name}: {version}"
        flags = _flags(chunk)
        groups = [_joined(_text(g, strings)[0]) for g in _GROUP.findall(flags)]
        labels = [_text(label, strings)[0] for label in _LABEL.findall(flags)]
        out.append(ComponentName(
            number, name, _joined(title), _joined(subgroup), ok and sub_ok,
            groups=groups, labels=labels,
            forced=_FORCED.search(flags) is not None,
            deprecated=is_deprecated(flags)))
    return out


def _one_line(text: str) -> str:
    """As --list-components and WeiDU.log print it: a line break is a space."""
    return text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def _joined(text: str) -> str:
    """As --list-components-json gives it: line breaks are dropped."""
    return text.replace("\r", "").replace("\n", "")


_GROUP = re.compile(r"\bGROUP\s+(~[^~]*~|\"[^\"]*\"|@-?\d+)")
_LABEL = re.compile(r"\bLABEL\s+(~[^~]*~|\"[^\"]*\"|[^\s~\"]+)")
_FORCED = re.compile(r"\bFORCED_SUBCOMPONENT\b")


def describe(tp2: str, read: Reader, preferences: Sequence[str] = (),
             weidu_os: str = "win32", path: str = "") -> dict:
    """
    A mod's languages and its components' names, for a selection screen.

    The language is the first of `preferences` (codes such as it_IT) the mod
    offers, else its first, as WeiDU's own default. `components` keeps WeiDU's
    order; `resolved` is False where WeiDU too would print UNDEFINED STRING.
    """
    langs = languages(tp2)
    chosen = choose_language([(lang.name, lang.directory) for lang in langs], preferences)
    index = chosen[0] if chosen else 0
    names = component_names(tp2, index, read, weidu_os=weidu_os, path=path)
    body = _INLINED_FILE.sub("", _strip(tp2))
    said, refused = _version(body), _refusal(body)
    version = ""
    if said is not None:
        strings = _strings(langs, index, read, mod_folder(tp2, path), weidu_os)
        version, known = _text(said, strings)
        if said.startswith("@") and not known:
            version = ""            # a translation that is not there names no version
    return {
        **({"weidu_refuses": refused} if refused else {}),
        "version": version or None,
        "language": index if langs else None,
        "languages": [{"index": k, "name": lang.name, "directory": lang.directory}
                      for k, lang in enumerate(langs)],
        "components": [{"number": c.number, "name": c.name, "title": c.title,
                        "subgroup": c.subgroup or None, "groups": c.groups,
                        "labels": c.labels, "forced": c.forced,
                        "deprecated": c.deprecated, "resolved": c.resolved}
                       for c in names],
    }
