"""
Removing what names the player from text that leaves the computer in the
diagnostic zip (GUI-AUDIT M8 item 53a, ADR-0073). Pure: the identity is given.

Known folders become <HOME>, <MODS>, <GAME_BG2EE>...; anyone's home folder
<USER>; then the user, full and computer names, as whole words. `residue`
looks again, its own way, for anything left: the zip is not written then.

What cannot be known is not removed: a person's name in a folder that is none
of these, or in a mod's own text. The report says so.
"""
import re
import unicodedata
import urllib.parse
from collections import Counter
from dataclasses import dataclass

MIN_BARE = 3          # a shorter name is removed from paths only: it is in every text
_SEP = r"(?:\\+|/+|%2F|%5C)"
_PLACEHOLDER = re.compile(r"<(?:[A-Z][A-Z0-9_]*|removed)>")
_END = r"(?![\w-])(?!\.\w)"      # a path ends here: /home/anna is not in /home/anna-b

_URL_USER = re.compile(r"(?i)\b((?:https?|ftp)://)[^/\s\"'<>@]+@")
_URL_QUERY = re.compile(r"(?i)(\b(?:https?|ftp)://[^\s\"'<>?]+)\?(?!<removed>)[^\s\"'<>]+")
_TOKEN = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")
# anyone's home: a name with spaces only when the path goes on after it
_ANY_HOME = re.compile(
    r"(?i)((?:\b[A-Z]:)?(?:{s}var)?{s}(?:home|Users|run{s}media|media){s})"
    r"(?!<)(?:[^\\/\r\n\"'<>|:*?]+(?=[\\/])|[^\\/\s\"'<>|:*?%]+)".replace("{s}", _SEP))
_UID = re.compile(r"(?i)({s}run{s}user{s})\d+".replace("{s}", _SEP))
_MOUNT = re.compile(r"(?i){s}tmp{s}\.mount_[^\\/\s\"']+".replace("{s}", _SEP))
# code pages whose bytes, read as cp1252, give the other form of a name
_CODE_PAGES = ("utf-8", "cp1250", "cp1251", "cp1253", "cp866", "cp850", "cp437")


@dataclass(frozen=True)
class Identity:
    """What names the player on this computer. `roots`: (folder, label)."""
    roots: tuple[tuple[str, str], ...] = ()
    users: tuple[str, ...] = ()
    hosts: tuple[str, ...] = ()
    names: tuple[str, ...] = ()       # full names


def _forms(name: str) -> set[str]:
    """`name` as text may hold it: composed or not, %-encoded, and as its
    bytes in another code page read."""
    forms = {name, unicodedata.normalize("NFC", name), unicodedata.normalize("NFD", name)}
    forms |= {urllib.parse.quote(f) for f in tuple(forms)}
    if not name.isascii():
        for page in _CODE_PAGES:
            try:
                forms.add(name.encode(page).decode("cp1252"))
            except UnicodeError:
                continue
    return forms


def _alternatives(name: str) -> str:
    return "(?:" + "|".join(re.escape(f) for f in sorted(_forms(name), key=len,
                                                           reverse=True)) + ")"


def _short_name(part: str) -> str | None:
    """The pattern of the Windows 8.3 name a long folder name gets."""
    letters = re.sub(r"[^A-Za-z0-9]", "", part)
    if len(part) <= 8 and " " not in part:
        return None
    return re.escape(letters[:6]) + r"~\d" if letters else None


def _parts(path: str) -> tuple[str, list[str]]:
    """(drive letter or "", folder names)."""
    drive = ""
    if len(path) > 1 and path[1] == ":":
        drive, path = path[0], path[2:]
    return drive, [p for p in re.split(r"[\\/]+", path) if p]


def _root_pattern(path: str) -> re.Pattern | None:
    drive, parts = _parts(path)
    if not parts:
        return None                              # the root of a disk names nobody
    named = []
    for part in parts:
        short = _short_name(part)
        named.append(f"(?:{_alternatives(part)}|{short})" if short else _alternatives(part))
    # C:\x also as /c/x and /mnt/c/x; /home/x also as Wine's Z:\home\x
    start = (rf"(?:\b{drive}(?::|%3A)|(?:/mnt)?/{drive}(?=/))?" if drive
             else r"(?:\b[A-Z]:)?")
    return re.compile(start + _SEP + _SEP.join(named) + _END, re.IGNORECASE)


def _word(name: str) -> re.Pattern:
    """`name` not inside a longer word; `_` and `-` part words."""
    return re.compile(rf"(?<![^\W_]){_alternatives(name)}(?![^\W_])", re.IGNORECASE)


def _bare(identity: Identity) -> list[tuple[str, str]]:
    """(name, label), the longest first; the computer's name without its
    domain too."""
    hosts = set(identity.hosts) | {h.split(".")[0] for h in identity.hosts}
    found = [(n, "USER") for n in (*identity.names, *identity.users)]
    found += [(h, "HOST") for h in hosts]
    return sorted({(n.strip(), label) for n, label in found if len(n.strip()) >= MIN_BARE},
                  key=lambda item: (-len(item[0]), item))


class Redactor:
    def __init__(self, identity: Identity) -> None:
        roots = sorted(identity.roots, key=lambda item: -len(_parts(item[0])[1]))
        self._roots = [(pattern, label, path) for path, label in roots
                       if (pattern := _root_pattern(path)) is not None]
        self._names = [(_word(name), label, name) for name, label in _bare(identity)]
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

    def text(self, text: str) -> str:
        text = self._sub("url-credential", _URL_USER, r"\1", text)
        text = self._sub("url-query", _URL_QUERY, r"\1?<removed>", text)
        text = self._sub("token", _TOKEN, "<TOKEN>", text)
        for pattern, label, _path in self._roots:
            text = self._sub(f"path:{label}", pattern, f"<{label}>", text)
        text = self._sub("path:APP", _MOUNT, "<APP>", text)
        text = self._sub("path:USER", _ANY_HOME, r"\1<USER>", text)
        text = self._sub("path:UID", _UID, r"\1<UID>", text)
        for pattern, label, _name in self._names:
            text = self._outside_placeholders(f"name:{label}", pattern, f"<{label}>", text)
        return text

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
        found = set()
        for _pattern, label, path in self._roots:
            needle = "/" + "/".join(_parts(path)[1])
            if _holds(flat, _flat(needle), path=True):
                found.add(f"path:{label}")
        for _pattern, label, name in self._names:
            if _holds(flat, _flat(name), path=False):
                found.add(f"name:{label}")
        return sorted(found)


def _flat(text: str) -> str:
    text = unicodedata.normalize("NFC", urllib.parse.unquote(text)).casefold()
    return re.sub(r"[\\/]+", "/", text)


def _holds(text: str, needle: str, path: bool) -> bool:
    """`needle` in `text`, not inside a longer word; a path also not inside a
    longer folder name (BG2 is not in BG2_backup)."""
    at = text.find(needle)
    while at >= 0:
        before = text[at - 1] if at else " "
        after = text[at + len(needle):at + len(needle) + 2] or " "
        inside = after[0].isalnum() or (path and (
            after[0] in "-_" or (after[0] == "." and after[1:2].isalnum())))
        if not inside and (path or not before.isalnum()):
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


def decode(data: bytes, encoding: str | None = None) -> str | None:
    """A log's or a setting's text; None when it is not text."""
    encoding = encoding or encoding_of(data)
    if encoding.startswith("utf-16"):
        return data.decode(encoding, "replace").removeprefix("\ufeff")
    data = data.removeprefix(b"\xef\xbb\xbf").replace(b"\0", b"")  # utf-16 pasted in
    control = sum(1 for byte in data[:65536] if byte < 32 and byte not in (9, 10, 12, 13, 27))
    if control > len(data[:65536]) * 0.05:
        return None
    lines = []
    for line in data.split(b"\n"):
        try:
            lines.append(line.decode("utf-8"))
        except UnicodeDecodeError:
            lines.append(line.decode("cp1252", "replace"))
    return "\n".join(lines)
