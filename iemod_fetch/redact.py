"""
Removing what names the player from text that leaves the computer in the
diagnostic zip (GUI-AUDIT M8 item 53a, ADR-0073). Pure: the identity is given.

Known folders become <HOME>, <MODS>, <GAME_BG2EE>...; anyone's home folder
<USER>; then the user, full and computer names, as whole words. `residue`
looks again, its own way, for anything left: the zip is not written then.

Last, any other absolute path becomes <ELSEWHERE>: a folder nobody thought of is
hidden, not told. Not the system's own (/usr, C:\\Windows), nor a URL.

What cannot be known is not removed: a person's name in a mod's own text, or in a
folder inside one of these. The report says so.
"""
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

MIN_BARE = 3          # utf-8 bytes; a shorter name is removed from paths only
# A name is kept only when an ASCII letter or digit continues it: any other
# neighbour may be the misreading of a quote. An ASCII one after a non-ASCII
# one is a byte pair's second half ("“" in cp932 is 0x81 0x67, "g").
_BEFORE = r"(?:(?<![A-Za-z0-9])|(?<=[^\x00-\x7f][A-Za-z0-9]))"
_AFTER = r"(?![A-Za-z0-9])"
# scripts written against Latin letters and digits with no space: no edge at all
_SPACELESS = re.compile("[\u0e00-\u0eff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af"
                        "\u1100-\u11ff\u3130-\u318f\uff66-\uff9f]")
ROUNDS = 3                      # an escape of an escape: read until nothing changes
_SEP = r"(?:(?:\\|/|%2F|%5C)+)"            # JSON's \/ and doubled ones too
_FIRST = r"(?<![\\/])"         # tried once in a row of them: at each it took minutes
# only the ones written here: "<ZAPHODX>" in a log is a name, not one of them
_LABELS = ("HOME", "PROJECT", "MODS", "GAME", "GAME_BGEE", "GAME_BG2EE", "BACKUPS", "BACKUPS_BGEE",
           "BACKUPS_BG2EE", "CACHE", "STATE", "DATA", "PROGRAMS", "APP", "USER", "HOST", "FOLDER",
           "ELSEWHERE", "UID", "TOKEN", "removed")
_PLACEHOLDER = re.compile(f"<(?:{'|'.join(_LABELS)})>")
_END = r"(?![\w-])(?!\.\w)"      # a path ends here: /home/anna is not in /home/anna-b

# not further down one that is hidden already: "<GAME>/x" is not /x; "ECHO>/x" is
_INSIDE = "(?:(?<!>)|" + "".join(f"(?<!(?-i:<{label}>))" for label in _LABELS) + ")"
# a path right after an option's letter: 7-Zip's -o/home/anna
_OPTION = r"(?:(?<=[^\w./\\-]-[A-Za-z])|(?<=^-[A-Za-z]))"

# a word that begins as a person's name does, not one all in capitals; a letter with no case too;
# nor the letter of another path's disk
_CAPITAL = r"(?-i:(?![A-Za-z]:)[^\W\d_a-z\u00df-\u00ff\u03ac-\u03ce\u0430-\u045f](?![A-Z]))"
# ---- any absolute path. A name in it: no more than six words when it goes on; an
# apostrophe inside, a ~ only of a short name (~ closes WeiDU's strings), a placeholder
_CHAR = r"(?:[^\\/\s\"'<>|:*?~%]|%(?!0[9AaDd])|'(?=\w)|~(?=\d)|<(?:USER|HOST|UID)>)"
_NAMED = rf"{_CHAR}{{1,255}}"
# with no quotes the last name goes on to a word that begins as a person's name does: "/mnt/disk/Mario Rossi:"
# (not after a bracket or a full stop: "[/mnt/x] WeiDU version 25100")
_SURNAME = rf"(?<![\]),;.])(?: {_CAPITAL}[\w'\u2019.-]{{0,40}}+){{0,2}}"
# a file's name ends it: "from /mnt/x/a.itm to override/a.itm", "/mnt/x/weidu ub/ub.tp2"
_ENDED = r"(?<!\.\w{2})(?<!\.\w{3})(?<!\.\w{4})(?<![\\/]weidu)(?<![\\/]mod_installer)"
_FURTHER = rf"(?:{_NAMED}(?:{_ENDED} {_NAMED}){{0,6}}[\\/]+)"
_STARTS = (rf"(?:(?:(?<![\w.%/\\-]){_INSIDE}|{_OPTION})(?=/)(?!/+[A-Za-z]:[\\/])"   # /mnt/anna, not file:///D:/
           rf"|(?:(?<![A-Za-z])|{_OPTION})[A-Za-z]:(?=[\\/])"                    # D:\anna
           rf"|(?<![\w.:/\\-]){_INSIDE}(?=\\{{2,}}[\w.$-]+\\))")                          # \\server\anna
_ABSOLUTE = re.compile(rf"(?:{_STARTS}|(?<=<FOLDER>))[\\/]+{_FURTHER}*(?:{_CHAR}{{1,255}}+(?:{_ENDED}{_SURNAME})?)?")
# between quotes it goes on to the closing one, its last name's spaces too
# (++: a row of slashes is taken once, or one with no closing quote took 19 s)
_QUOTED = re.compile(r"""(?<=(['"]))(?:-[A-Za-z]|--[\w-]{1,40}=|<FOLDER>)?((?:[A-Za-z]:)?[\\/]++"""
                     r"""(?:(?!\1)[^\n<>|:*?]|<(?:USER|HOST|UID)>){1,4000})(?=\1)""")
_SYSTEM = re.compile(
    r"(?i)(?:/+(?:usr|etc|lib|lib32|lib64|bin|sbin|proc|sys|dev|System(?![\\/]+Volumes)|Library)(?=[\\/]|$)"
    r"|[A-Z]:[\\/]+(?:Windows|Program Files(?: \(x86\))?|PROGRA~\d|ProgramData)(?=[\\/]|$))")
# somebody's home, the name gone already: whose it is not, and nothing of what is in it
_SOMEBODYS = re.compile(r"(?i)(?:[A-Z]:)?[\\/]+(?:var[\\/]+)?(?:home|Users)[\\/]+<USER>(?:[\\/]+|$)")
# a file's own name is told where it is of a game, a mod or a program
# (a log only by a name programs give), and one of Python's from its package on, for a traceback
_TOLD = re.compile(r"(?i)[^\\/]+\.(?:tp2|tpa|tph|tra|exe|dll|so|key|tlk|bif|2da|ids)$"
                   r"|(?<=[\\/])(?:(?:weidu(?:-(?:bgee|bg2ee|eet))?|wsetup|output|output\.previous|timeline|iemod-fetch|mod_installer)\.log"
                   r"|(?:wsetup|setup-[\w-]+)\.debug|weidu|mod_installer|iemod-fetch-report[\d-]*\.zip)$"
                   r"|(?<=[\\/])(?:iemod_fetch|site-packages|python3\.\d+)(?:[\\/]+[\w.-]+){1,12}\.py$")
# the short names every Windows has, which tell nobody's folder
_STANDARD = {"program files", "program files (x86)", "programdata", "documents and settings",
             "documents", "my documents", "downloads", "local settings", "application data"}

_URL_USER = re.compile(r"(?i)\b((?:https?|ftp)://)[^/\s\"'<>@]+@")
# A URL whole, to the next space, quote mark or bracket: its query and fragment
# are cut inside it, once. A pattern that looked for "?" from every "https://"
# took seconds on a line of many, and a "'" could end it before the secret.
_URL = re.compile(r"""(?i)\b(?:https?|ftp)://(?:<TOKEN>|[^\s"<>])+""")
_CLOSING = "')]},.;:"           # what may only close the sentence around it
_TOKEN = re.compile(r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")
_BEARER = re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}")
# a classic token is 40 hex like a commit id: only one said to be a credential
_HEX_TOKEN = re.compile(r"(?i)((?:token|authorization|password)[\"'=:\s]{1,4})[0-9a-f]{40}\b")
_ESCAPED = re.compile(r"\\u([dD][89abAB][0-9a-fA-F]{2})\\u([dD][c-fC-F][0-9a-fA-F]{2})"
                      r"|\\u([0-9a-fA-F]{4})")
_PERCENT = re.compile(r"(?:%[0-9a-fA-F]{2})+")
# anyone's home: under Users a name of up to three words when the path goes on;
# a name ends before a whole %XX left, not at any "%"
_NAME = r"(?:(?!%[0-9A-Fa-f]{2})[^\\/\s\"'<>|:*?])+"
_USERS_HOME = re.compile(
    rf"(?i)((?:\b[A-Z]:|{_FIRST}){_SEP}Users{_SEP})(?!<){_NAME}(?: {_NAME}){{0,2}}(?={_SEP})")
_ANY_HOME = re.compile(
    rf"(?i)((?:\b[A-Z]:|{_FIRST})(?:(?:{_SEP}var)?{_SEP}home|{_SEP}run{_SEP}media|{_SEP}media|"
    rf"{_SEP}Users){_SEP})(?!<){_NAME}(?: {_CAPITAL}(?:{_NAME})?){{0,2}}")
_UID = re.compile(r"(?i)({f}{s}run{s}user{s})\d+".replace("{f}", _FIRST).replace("{s}", _SEP))
_MOUNT = re.compile(r"(?i){f}{s}tmp{s}\.mount_[^\\/\s\"']+".replace("{f}", _FIRST).replace("{s}", _SEP))
# the code pages a program here may write a name in: Windows' ANSI and OEM
_CODE_PAGES = ("utf-8", "cp874", "cp932", "cp936", "cp949", "cp950", "cp1250", "cp1251",
               "cp1253", "cp1254", "cp1255", "cp1256", "cp1257", "cp1258", "cp437", "cp737",
               "cp775", "cp850", "cp852", "cp855", "cp857", "cp862", "cp866")


@dataclass(frozen=True)
class Identity:
    """What names the player on this computer. `roots`: (folder, label)."""
    roots: tuple[tuple[str, str], ...] = ()
    users: tuple[str, ...] = ()
    hosts: tuple[str, ...] = ()
    names: tuple[str, ...] = ()       # full names


def _misread(text: str, reader: str) -> set[str]:
    """`text` as decode() gives it after a program wrote it in another code
    page, or the console's: by decode() itself, and whole in either page, as
    on a line that is otherwise one of them."""
    forms = set()
    for page in _CODE_PAGES:
        try:
            data = text.encode(page)
        except UnicodeError:
            continue
        forms.add(decode(data, "utf-8", reader))
        for read in {"cp1252", reader}:
            try:
                forms.add(data.decode(read, "replace"))
            except LookupError:
                continue
    return {form for form in forms if form}


def _forms(name: str, reader: str) -> set[str]:
    """`name` as text may hold it: composed or not, with + for its spaces (a
    form's encoding), and as its bytes in another code page read."""
    forms = {name, unicodedata.normalize("NFC", name), unicodedata.normalize("NFD", name)}
    if not name.isascii():
        for written in (name, name.upper(), name.lower()):
            forms |= _misread(written, reader)
    forms |= {f.replace(" ", "+") for f in tuple(forms)}
    return forms


def _alternatives(name: str, reader: str) -> str:
    return "(?:" + "|".join(re.escape(f) for f in sorted(_forms(name, reader), key=len,
                                                           reverse=True)) + ")"


def _short_names(part: str) -> set[str]:
    """The starts of the Windows 8.3 name a long folder name gets: accents
    taken off, or their letters dropped."""
    if len(part) <= 8 and " " not in part and part.isascii():
        return set()
    plain = unicodedata.normalize("NFKD", part)
    stems = {re.sub(r"[^A-Za-z0-9]", "", text)[:6] for text in
             ("".join(c for c in plain if not unicodedata.combining(c)), part)}
    return {stem for stem in stems if len(stem) >= 3}


def _parts(path: str) -> tuple[str, list[str]]:
    """(drive letter or "", folder names)."""
    drive = ""
    if len(path) > 1 and path[1] == ":":
        drive, path = path[0], path[2:]
    return drive, [p for p in re.split(r"[\\/]+", path) if p]


def _root_pattern(path: str, reader: str) -> re.Pattern | None:
    drive, parts = _parts(path)
    if not parts:
        return None                              # the root of a disk names nobody
    named = []
    for part in parts:
        short = [rf"{stem}~\d+" for stem in _short_names(part)]
        named.append("(?:" + "|".join([_alternatives(part, reader), *short]) + ")")
    # two of its folders in a row are its own with no letter too, whatever is before them
    # but Wine's drive_c, whose users\x is another home than C:\Users\x
    alone = _FIRST + "(?<!drive_[a-z])" if len(parts) > 1 else r"(?<![\w.\\/-])"
    # C:\x also as /c/x and /mnt/c/x; /home/x also as Wine's Z:\home\x
    start = (rf"(?:\b{drive}(?::|%3A)|{_INSIDE}(?:/mnt)?/{drive}(?=/)|{alone}{_INSIDE}|{_OPTION})" if drive
             # not inside another folder: .../drive_c/users/x is not /Users/x
             else rf"(?:(?<![\w.\\/-]){_INSIDE}|{_OPTION})(?:\b[A-Z]:)?")
    return re.compile(start + _SEP + _SEP.join(named) + _END, re.IGNORECASE)


def _word(name: str, reader: str) -> re.Pattern:
    """`name` not inside a longer word of ASCII letters; one in a script without
    spaces wherever it is."""
    named = _alternatives(name, reader)
    if _SPACELESS.search(name):
        return re.compile(named, re.IGNORECASE)
    return re.compile(_BEFORE + named + _AFTER, re.IGNORECASE)


def _bare(identity: Identity) -> list[tuple[str, str]]:
    """(name, label), the longest first; the computer's name without its
    domain too."""
    hosts = set(identity.hosts) | {h.split(".")[0] for h in identity.hosts}
    found = [(n, "USER") for n in (*identity.names, *identity.users)]
    found += [(h, "HOST") for h in hosts]
    return sorted({(n.strip(), label) for n, label in found
                   if len(n.strip().encode("utf-8", "replace")) >= MIN_BARE},
                  key=lambda item: (-len(item[0]), item))


class Redactor:
    def __init__(self, identity: Identity, reader: str = "cp1252") -> None:
        """`reader`: the code page decode() falls back on, the computer's."""
        self.reader = reader
        roots = sorted(identity.roots, key=lambda item: -len(_parts(item[0])[1]))
        self._roots = [(pattern, label, path) for path, label in roots
                       if (pattern := _root_pattern(path, reader)) is not None]
        self._names = [(_word(name, reader), label, name) for name, label in _bare(identity)]
        # how often each rule acted, for the manifest
        self.counts: Counter[str] = Counter()

    def _sub(self, rule: str, pattern: re.Pattern, to: str, text: str) -> str:
        text, n = pattern.subn(to, text)
        if n:
            self.counts[rule] += n
        return text

    def _outside_placeholders(self, rule: str, pattern: re.Pattern, to: str,
                              text: str) -> str:
        """A name must not be found in a placeholder's own word."""
        out, last = [], 0
        for match in _PLACEHOLDER.finditer(text):
            out += [self._sub(rule, pattern, to, text[last:match.start()]), match[0]]
            last = match.end()
        out.append(self._sub(rule, pattern, to, text[last:]))
        return "".join(out)

    def _cut_url(self, match: re.Match[str]) -> str:
        """The URL without its query, and its fragment where that holds "="."""
        url = match[0].rstrip(_CLOSING)
        end = match[0][len(url):]
        base, query, rest = url.partition("?")
        if query and rest:
            self.counts["url-query"] += 1
            return f"{base}?<removed>{end}"
        base, mark, rest = url.partition("#")
        if mark and "=" in rest:
            self.counts["url-query"] += 1
            return f"{base}#<removed>{end}"
        return match[0]

    def _secrets(self, text: str) -> str:
        text = self._sub("token", _BEARER, r"\1<TOKEN>", text)
        text = self._sub("token", _HEX_TOKEN, r"\1<TOKEN>", text)
        text = self._sub("url-credential", _URL_USER, r"\1", text)
        text = _URL.sub(self._cut_url, text)
        return self._sub("token", _TOKEN, "<TOKEN>", text)

    def text(self, text: str) -> str:
        # before the escapes are read (a %20 would end the URL) and after
        text = self._secrets(_unescaped(self._secrets(text)))
        for pattern, label, _path in self._roots:
            text = self._sub(f"path:{label}", pattern, f"<{label}>", text)
        text = self._sub("path:APP", _MOUNT, "<APP>", text)
        for pattern, label, _name in self._names:     # before anyone's home: a name
            text = self._outside_placeholders(        # misread may hold a backslash
                f"name:{label}", pattern, f"<{label}>", text)
        text = self._sub("path:USER", _USERS_HOME, r"\1<USER>", text)
        text = self._sub("path:USER", _ANY_HOME, r"\1<USER>", text)
        text = self._sub("path:UID", _UID, r"\1<UID>", text)
        return self._elsewhere(text)

    def _elsewhere(self, text: str) -> str:
        """Every absolute path that is left, but the system's; a URL stays."""
        def hidden(path: str) -> str:
            if _SYSTEM.match(path) or not path.strip("\\/ "):
                return path
            end = path[len(path.rstrip(")],.;")):]
            told = _TOLD.search(path.rstrip(")],.;"))
            home = _SOMEBODYS.match(path)
            if home and home.end() == len(path):
                return path
            self.counts["path:ELSEWHERE"] += 1
            return (home[0] if home else "") + "<ELSEWHERE>" + (f"/{told[0]}" if told else "") + end

        def chosen(match: re.Match[str], group: int) -> str:
            """The slash after a folder chosen once: what is in it anybody may have named."""
            inside = match.string.endswith("<FOLDER>", 0, match.start(group))
            return "/" if inside and match[group].strip("\\/ ") else ""

        def quoted(match: re.Match[str]) -> str:
            whole, path = match[0], match[2]
            shown = hidden(path)
            return whole[:len(whole) - len(path)] + (chosen(match, 2) if shown != path else "") + shown

        def bare(match: re.Match[str]) -> str:
            path = match[0]
            if slash := chosen(match, 0):
                shown = hidden(path)
                return slash + shown if shown != path else path
            names = [part for part in re.split(r"[\\/]+", path) if part]
            # "/i", "/help": an option, a lone word after a slash
            return path if len(names) < 2 and path[:1] == "/" else hidden(path)
        out, last = [], 0
        for url in _URL.finditer(text):
            out += [_ABSOLUTE.sub(bare, _QUOTED.sub(quoted, text[last:url.start()])), url[0]]
            last = url.end()
        out.append(_ABSOLUTE.sub(bare, _QUOTED.sub(quoted, text[last:])))
        return "".join(out)

    def data(self, value):
        """JSON data with every string redacted; the keys as they are."""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {key: self.data(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.data(item) for item in value]
        return value

    def residue(self, text: str) -> list[str]:
        """The rules something in `text` still falls under; never the value.
        Looked for by plain comparison, not with the patterns that redact."""
        plain = _PLACEHOLDER.sub("\0", text)
        flat = _flat(plain)
        read = _unescaped(plain)
        found = {"token" for pattern in (_TOKEN, _BEARER, _HEX_TOKEN) if pattern.search(read)}
        for _pattern, label, path in self._roots:
            drive, parts = _parts(path)
            needle = "/" + "/".join(parts)
            written = {needle, needle.replace(" ", "+")}
            if not needle.isascii():
                written |= _misread(needle, self.reader)
            deep = bool(drive) and len(parts) > 1
            if any(_holds(flat, _flat(form), path=True, deep=deep) for form in written):
                found.add(f"path:{label}")
            if any(re.search(rf"{re.escape(stem.casefold())}~\d", flat)
                   for part in parts if part.casefold() not in _STANDARD
                   for stem in _short_names(part)):
                found.add(f"path:{label}")
        for _pattern, label, name in self._names:
            written = {name, name.replace(" ", "+")}
            if not name.isascii():
                written |= _misread(name, self.reader) | _misread(name.upper(), self.reader)
            bounded = not _SPACELESS.search(name)
            if any(_holds(flat, _flat(form), False, bounded) for form in written):
                found.add(f"name:{label}")
        return sorted(found)


def _unescaped(text: str) -> str:
    """\\u00e9 and %c3%a9 as the letters they are: a cut JSON keeps the first."""
    def letter(match: re.Match) -> str:
        high, low, single = match.groups()
        if single:
            code = int(single, 16)
            return match[0] if code < 32 or 0xD800 <= code <= 0xDFFF else chr(code)
        return chr(0x10000 + ((int(high, 16) - 0xD800) << 10) + int(low, 16) - 0xDC00)

    def percent(match: re.Match) -> str:
        data = bytes.fromhex(match[0].replace("%", ""))
        try:
            read = data.decode("utf-8")
        except UnicodeDecodeError:
            read = data.decode("cp1252", "replace")
        return "".join(c if c >= " " else f"%{ord(c):02X}" for c in read)
    # the whole run at once: half of a name decoded would match neither form
    for _round in range(ROUNDS):
        read = _PERCENT.sub(percent, _ESCAPED.sub(letter, text))
        if read == text:
            break
        text = read
    return text


def _flat(text: str) -> str:
    # "ß" folds to two ASCII letters, which would look like a longer word
    text = unicodedata.normalize("NFC", _unescaped(text)).replace("ß", "\ue000")
    text = text.replace("\u1e9e", "\ue000").casefold()
    return re.sub(r"[\\/]+", "/", text)


def _holds(text: str, needle: str, path: bool, bounded: bool = True, deep: bool = False) -> bool:
    """`needle` in `text`, not continued by an ASCII letter or digit; a path
    also not inside a longer folder name (BG2 is not in BG2_backup)."""
    def plain(char: str) -> bool:
        return char.isascii() and char.isalnum()
    at = text.find(needle)
    while at >= 0:
        before = text[at - 1] if at else " "
        after = text[at + len(needle):at + len(needle) + 2] or " "
        if path:
            inside = plain(after[0]) or after[0] in "-_" or (
                after[0] == "." and plain(after[1:2] or " "))
            # not one folder further down: drive_c/users/x is not /users/x,
            # nor is <USER>/x (a placeholder is \0 here); -o/home/x is
            option = at > 1 and text[at - 2] == "-" and before.isalpha() and (
                at == 2 or not (text[at - 3].isalnum() or text[at - 3] in "_./-\0"))
            # (two of a Windows disk's, `deep`, are those wherever they are)
            own = deep and not re.fullmatch("drive_[a-z]", text[max(at - 7, 0):at])
            inside = inside or before == "\0" or (not option and not own and (
                plain(before) or before in "._-"))
        else:
            paired = at > 1 and not text[at - 2].isascii()
            inside = plain(after[0]) or (plain(before) and not paired)
        if not inside or not bounded:
            return True
        at = text.find(needle, at + 1)
    return False


def encoding_of(head: bytes) -> str:
    """The encoding of a file beginning with `head`: utf-16 by its mark or
    its zero bytes, else utf-8 (cp1252 line by line where it is not)."""
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16-le" if head[0] == 0xFF else "utf-16-be"
    sample = head[:4000]
    half = len(sample) // 2
    if half >= 4:
        odd, even = sample[1::2].count(0), sample[0::2].count(0)
        if odd > half * 0.6 and even < half * 0.1:
            return "utf-16-le"
        if even > half * 0.6 and odd < half * 0.1:
            return "utf-16-be"
    return "utf-8"


# a stretch between bytes that are never the second of a pair: space, quotes,
# digits, punctuation up to "?"
_STRETCH = re.compile(rb"([\x00-\x3f]+)")


def _stretch(data: bytes, fallback: str) -> str:
    try:
        return data.decode(fallback)
    except (UnicodeDecodeError, LookupError):
        return data.decode("cp1252", "replace")


_UTF_8 = re.compile(rb"[\xc2-\xdf][\x80-\xbf]|[\xe0-\xef][\x80-\xbf]{2}"
                    rb"|[\xf0-\xf4][\x80-\xbf]{3}")


def _line(data: bytes, fallback: str) -> str:
    """One line. All of one page where it holds no utf-8 (a byte pair split at
    a stretch's edge would take a letter with it); else stretch by stretch."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        if not _UTF_8.search(data):              # none to keep: no splitting
            return _stretch(data, fallback)
    parts: list[tuple[bytes, str | None]] = []
    for part in _STRETCH.split(data):
        try:
            parts.append((part, part.decode("utf-8")))
        except UnicodeDecodeError:
            parts.append((part, None))
    if all(read is None or read.isascii() for _part, read in parts):
        return _stretch(data, fallback)
    return "".join(_stretch(part, fallback) if read is None else read
                   for part, read in parts)


def decode(data: bytes, encoding: str | None = None,
           fallback: str = "cp1252") -> str | None:
    """A log's or a setting's text; None when it is not text. What is utf-8
    stays utf-8; a stretch that is not is read in `fallback` (the computer's
    code page), else cp1252: a line holds both."""
    encoding = encoding or encoding_of(data)
    if encoding.startswith("utf-16"):
        return data.decode(encoding, "replace").removeprefix("\ufeff")
    data = data.removeprefix(b"\xef\xbb\xbf").replace(b"\0", b"")  # utf-16 pasted in
    control = sum(1 for byte in data[:65536] if byte < 32 and byte not in (9, 10, 12, 13, 27))
    if control > len(data[:65536]) * 0.05:
        return None
    return "\n".join(_line(line, fallback) for line in data.split(b"\n"))
