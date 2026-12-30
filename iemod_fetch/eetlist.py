"""
K4thos's EET compatibility list (ADR-0084), read from its HTML page: which
mods its author knows to work with EET, from which version, before EET on
BG:EE or after it. Pure.

It is advice. It is older than EET v15 and the 2.7 patch, and names fewer than
a third of the mods lcc-docs marks for EET: a mod not in it is not
incompatible, and nothing is hidden or refused for it.
"""
import re
import urllib.parse
from collections.abc import Iterable
from dataclasses import dataclass
from html.parser import HTMLParser

from .errors import ConfigError
from .urls import repo_from_url

MAX_BYTES = 2 * 1024 * 1024            # the page is 59 KB
MAX_ENTRIES, MAX_TEXT = 5000, 400
BEFORE, AFTER = "bgee", "native"       # the page's own names for its two lists
_MARKS = ("a", "span", "s", "strike", "del")

# "v1.1 or above", "1.5 or above", "(since v1.2)": read only where the whole of
# what follows the name is understood. A bare "v1.07" is the version listed.
# A pre-release word ("v4 Beta", "v1.5 BETA", "RC8", "(experimental)") or
# "v.90" (0.90, not 90) gives no minimum: compared, they called newer copies
# older. The list's own words are shown instead.
_MINIMUM = re.compile(
    r"v?(?P<version>\d+(?:\.\d+)*[a-z]?)\s*(?:or above|or later|and above)"
    r"\s*(?:\([^)]*\))?|\(since\s+v?(?P<since>\d+(?:\.\d+)*)\)", re.IGNORECASE)


@dataclass(frozen=True)
class Entry:
    section: str                  # BEFORE | AFTER
    name: str
    url: str                      # "" for a struck line with no link
    said: str                     # the words after the name, as written
    minimum: str | None = None    # the version "or above"
    superseded: bool = False      # struck through: an old version, no ban


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.section = ""
        self.entries: list[Entry] = []
        self.sections: set[str] = set()
        self._item: dict | None = None
        self._inside: list[tuple[str, str]] = []   # (tag, "a"/"struck"/""), innermost last

    def handle_starttag(self, tag, attrs):
        given = dict(attrs)
        if tag == "a" and given.get("id") in (BEFORE, AFTER):
            self.section = str(given["id"])
            self.sections.add(self.section)
        if tag == "li" and self.section:
            self._finish()                  # the one before may not be closed
            self._item = {"url": "", "name": "", "struck": "", "said": ""}
        if self._item is None:
            return
        if tag == "a":
            self._item["url"] = self._item["url"] or str(given.get("href") or "")
        if tag in _MARKS:
            struck = tag in ("s", "strike", "del") or "line-through" in str(
                given.get("style") or "")
            self._inside.append((tag, "struck" if struck else "a" if tag == "a" else ""))

    def handle_endtag(self, tag):
        if tag in _MARKS:
            for at in range(len(self._inside) - 1, -1, -1):
                if self._inside[at][0] == tag:      # its own tag, not another's
                    del self._inside[at]
                    break
        if tag in ("li", "ul", "ol"):
            self._finish()

    def _finish(self):
        if self._item is not None:
            self._close(self._item)
        self._item, self._inside = None, []

    def close(self):
        super().close()
        self._finish()

    def handle_data(self, data):
        if self._item is None:
            return
        kinds = {kind for _tag, kind in self._inside}
        where = "struck" if "struck" in kinds else "name" if "a" in kinds else "said"
        if len(self._item[where]) < MAX_TEXT:
            self._item[where] += data

    def _close(self, item: dict) -> None:
        struck = " ".join(item["struck"].split())
        name = struck or " ".join(item["name"].split())
        said = " ".join((item["said"] + (item["name"] if struck else "")).split())
        if not name or len(self.entries) >= MAX_ENTRIES:
            return
        found = None if struck else _MINIMUM.fullmatch(said)
        url = item["url"] if item["url"].startswith(("https://", "http://")) else ""
        self.entries.append(Entry(
            self.section, name[:MAX_TEXT], url, said[:MAX_TEXT],
            (found["version"] or found["since"]).rstrip(".") if found else None,
            bool(struck)))


def parse(text: str) -> list[Entry]:
    """The page's entries. ConfigError when it is not the list: the cache
    then keeps the copy it had."""
    if len(text) > MAX_BYTES:
        raise ConfigError("the EET compatibility list is larger than it can be")
    page = _Page()
    page.feed(text)
    page.close()
    if page.sections != {BEFORE, AFTER} or not page.entries:
        raise ConfigError("not the EET compatibility list: its two sections are not there")
    return page.entries


_THREAD = re.compile(r"((?:^|/)(?:discussion|topic)/\d+).*")


def _page_of(url: str) -> str:
    """A link without what varies between two ways of writing it."""
    try:
        parts = urllib.parse.urlsplit(url or "")
    except ValueError:                  # "https://[bad/x": no link at all
        return ""
    host = (parts.hostname or "").removeprefix("www.")
    path = parts.path.rstrip("/").removesuffix("/releases").lower()
    query = parts.query.rstrip("/").lower()
    # a forum's thread is its number: the words after it change, and the page
    path, query = _THREAD.sub(r"\1", path), _THREAD.sub(r"\1", query)
    if _THREAD.search(path):
        query = ""                      # "?tab=comments": the number says it
    return f"{host}{path}?{query}" if host and (path or query) else ""


_COMING_AND_GOING = ("the", "mod", "a", "an")
_DESCRIBING = frozenset(("mod", "item", "items", "bg", "bg1", "bg2", "bgee", "bg2ee",
                         "sod", "soa", "tob", "eet", "ee", "and"))


def _parenthesis(found: re.Match) -> str:
    """"(SoD Mod)" and "(Kenshei, Amazon)" describe; "(thief)" tells two mods
    apart ("Warlock Kit"), and stays."""
    said = found[1]
    words = re.findall(r"[a-z0-9]+", said)
    return " " if "," in said or all(w in _DESCRIBING for w in words) else f" {said} "


def _plain(name: str) -> str:
    """A mod's name without case, punctuation and the words that come and go."""
    bare = re.sub(r"\((.*?)\)", _parenthesis, name.lower().replace("'", "").replace("’", ""))
    words = re.findall(r"[a-z0-9]+", bare)
    short = "".join(w for w in words if w not in _COMING_AND_GOING)
    # too little left to tell mods apart ("Mod NPC", "NPC_EE"): every word
    return short if len(short) >= 6 else "".join(words)


class Listed:
    """The list, looked up by a mod's links and names."""

    def __init__(self, entries: Iterable[Entry]) -> None:
        self.entries = list(entries)
        self._by: dict[str, set[int]] = {}
        for index, entry in enumerate(self.entries):
            if entry.superseded:
                continue
            for key in self._keys([entry.url], [entry.name]):
                self._by.setdefault(key, set()).add(index)

    @staticmethod
    def _keys(urls: Iterable[str], names: Iterable[str]) -> list[str]:
        found = []
        for url in urls:
            repo = repo_from_url(url)
            found.append(f"repo:{repo.lower()}" if repo else f"page:{_page_of(url)}")
        found += [f"name:{_plain(name)}" for name in names if len(_plain(name)) > 2]
        return [key for key in found if not key.endswith(":")]

    def _one(self, keys: list[str]) -> set[int]:
        return {next(iter(hits)) for key in keys
                if len(hits := self._by.get(key, set())) == 1}

    def match(self, urls: Iterable[str] = (),
              names: Iterable[str] = ()) -> tuple[Entry, bool] | None:
        """(the one entry a mod's links or names reach, whether a name did).
        None where none does, or where they reach two: no claim about what
        may be another mod."""
        urls = list(urls)
        linked = self._one(self._keys(urls, []))
        named = self._one(self._keys([], names))
        reached = linked | named
        if len(reached) > 1:            # the repository and the name agreeing win
            agreed = named & self._one([key for key in self._keys(urls, [])
                                        if key.startswith("repo:")])
            if len(agreed) == 1:
                reached = agreed
        if len(reached) != 1:
            return None
        return self.entries[next(iter(reached))], bool(named)

    def reaches(self, urls: Iterable[str] = (), names: Iterable[str] = ()) -> bool:
        """Whether any key is in the list at all: with no one `match`, the mod
        may be one of them, and nothing is to be said."""
        return any(key in self._by for key in
                   self._keys(urls, []) + self._keys([], names))

    def find(self, urls: Iterable[str] = (), names: Iterable[str] = ()) -> Entry | None:
        found = self.match(urls, names)
        return found[0] if found else None
