"""
A repository's tags and releases, asked over the network (ADR-0083), for the
mods downloaded into a project - never for the whole catalogue.

The tags come from git's own answer (gittags), outside GitHub's API and its 60
requests an hour; whether a tag has a release is one API request, asked only
for a tag newer than the copy. Each answer is kept a day in the mods folder
(`.iemod-fetch-tags.json`). No retry and no wait: a refusal is said - a 401 or
404 "unreachable" (the repository gone or private), anything else "unverified"
- never read as "up to date". A run's checks stop at `deadline` seconds and at
Cancel.
"""
import contextlib
import http.client
import json
import logging
import math
import os
import threading
import time
import urllib.error
import urllib.parse
from collections.abc import Callable
from typing import TypeVar

from .atomic import write_text
from .errors import ModFetchError
from .gittags import parse_refs, valid_tag

_LOG = logging.getLogger(__name__)
CACHE = ".iemod-fetch-tags.json"
DAY = 24 * 3600
_CAP = 1_000_000                       # 31,785 bytes was the largest answer measured
_TIMEOUT = 10                          # a check never waits a download's timeout
# a request's whole time, headers and body: a site answering a byte at a time
# keeps each socket read under _TIMEOUT forever (review of #198)
_PER_REQUEST = 15.0
_PIECE = 64 * 1024
# what a site says for a moment, not of the file: never kept a day
_PASSING = frozenset({408, 425, 429})
# no answer, a URL this client refuses, http.client's own (not OSError)
_NO_ANSWER = (OSError, ValueError, ModFetchError, http.client.HTTPException)
_T = TypeVar("_T")


class TagScan:
    def __init__(self, client, target_dir: str, *, ttl: float = DAY, deadline: float = 120,
                 cancel: threading.Event | None = None,
                 now: Callable[[], float] = time.time,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.client, self.ttl, self.deadline = client, ttl, deadline
        self.cancel, self.now, self.clock = cancel, now, clock
        self.path = os.path.join(target_dir, CACHE)
        self._lock = threading.Lock()
        # the time the checks themselves took: a run's downloads before them
        # spend none of it (review of #198)
        self._spent = 0.0
        self._api_refused = False
        try:
            with open(self.path, encoding="utf-8") as fh:
                kept = json.load(fh)
            self._kept: dict = kept if isinstance(kept, dict) else {}
        except (OSError, ValueError, RecursionError):
            self._kept = {}

    # ------------------------------------------------------------ asking
    def _stopped(self) -> bool:
        return bool(self.cancel and self.cancel.is_set()) or self._spent > self.deadline

    def _given_up(self, until: float) -> bool:
        return bool(self.cancel and self.cancel.is_set()) or time.monotonic() > until

    def _bounded(self, work: Callable[[float], _T], failed: _T) -> _T:
        """`work(until)` in a thread of its own, waited for until Cancel or
        _PER_REQUEST: slow headers block inside urllib, where nothing else
        can stop them. A request given up on ends at its socket's timeout."""
        until = time.monotonic() + _PER_REQUEST
        done: list[_T] = []
        def run() -> None:
            try:
                done.append(work(until))
            except Exception:              # a check never fails the run: logged
                _LOG.exception("a check of a mod's tags or site failed")
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        while worker.is_alive():
            worker.join(0.05)
            if worker.is_alive() and self._given_up(until):
                return failed
        return done[0] if done else failed

    def _read(self, resp, cap: int, until: float) -> bytes | None:
        """The whole body in pieces - read1, what has arrived, not a piece's
        worth - Cancel and the request's time looked at between them; None
        when given up or past `cap`: a part is never taken as the whole."""
        read = getattr(resp, "read1", None) or resp.read
        pieces: list[bytes] = []
        size = 0
        while True:
            if self._given_up(until):
                return None
            piece = read(min(_PIECE, cap + 1 - size))
            if not piece:
                return b"".join(pieces)
            pieces.append(piece)
            size += len(piece)
            if size > cap:
                return None

    def _timed(self, action: Callable[[], _T]) -> _T:
        started = self.clock()
        try:
            return action()
        finally:
            with self._lock:
                self._spent += max(0.0, self.clock() - started)

    def _ask(self, url: str, cap: int, *, credentials: bool = True) -> tuple[bytes | None, int | None]:
        """(body, None), or (None, HTTP status or 0 for no answer, or a body
        cut short)."""
        def asked(until: float) -> tuple[bytes | None, int | None]:
            try:
                with self.client.open(url, credentials=credentials, timeout=_TIMEOUT) as resp:
                    body = self._read(resp, cap, until)
                    return (body, None) if body is not None else (None, 0)
            except urllib.error.HTTPError as exc:
                exc.close()
                return None, exc.code
            except _NO_ANSWER:
                return None, 0
        failed: tuple[bytes | None, int | None] = (None, 0)
        return self._timed(lambda: self._bounded(asked, failed))

    def _cached(self, key: str, since: float | None = None) -> dict | None:
        """A kept answer still good: younger than a day, not from the future,
        not from before `since` - anything malformed is no answer."""
        with self._lock:
            entry = self._kept.get(key)
        if not isinstance(entry, dict):
            return None
        at = entry.get("at")
        if not isinstance(at, (int, float)) or isinstance(at, bool) or not math.isfinite(at):
            return None
        age = self.now() - at
        if not 0 <= age < self.ttl or (since is not None and at < since):
            return None
        return entry

    def _keep(self, key: str, entry: dict) -> None:
        with self._lock:
            self._kept[key] = dict(entry, at=self.now())
            # a cache that cannot be written is no cache
            with contextlib.suppress(OSError):
                write_text(self.path, json.dumps(self._kept, indent=1, sort_keys=True))

    # ------------------------------------------------------------ answers
    def tags(self, host: str, repo: str) -> tuple[list[str] | None, str]:
        """(tags, "ok"), or (None, "unreachable" / "unverified")."""
        key = f"tags {host}/{repo.lower()}"
        kept = self._cached(key)
        if kept is not None and _good_tags(kept):
            return kept["tags"], kept["status"]
        if self._stopped():
            return None, "unverified"
        path = urllib.parse.quote(repo, safe="/")
        url = (f"https://gitlab.com/{path}.git/info/refs?service=git-upload-pack"
               if host == "gitlab.com" else
               f"https://github.com/{path}/info/refs?service=git-upload-pack")
        # git's answer is public: no token sent (the docs say so)
        body, status = self._ask(url, _CAP, credentials=False)
        if body is not None and not body.endswith(b"0000"):
            body, status = None, 0         # cut short, or not git's answer: no flush-pkt
        if body is None:
            verdict = "unreachable" if status in (401, 404) else "unverified"
            if verdict == "unreachable":
                self._keep(key, {"tags": None, "status": verdict})
            return None, verdict
        tags = parse_refs(body)
        self._keep(key, {"tags": tags, "status": "ok"})
        return tags, "ok"

    def file(self, url: str, since: float | None = None) -> dict | None:
        """What the site answers now for a file a copy came from: "status",
        "etag", "last_modified", "content_length", "content_type" - by HEAD,
        or a one-byte GET where HEAD is refused; None for no answer. Asked of
        the URL the download started from (ADR-0083). An answer kept from
        before `since` (the copy's download) says nothing of this copy."""
        key = f"file {url}"
        kept = self._cached(key, since)
        if kept is not None and (kept.get("seen") is None or isinstance(kept.get("seen"), dict)):
            return kept.get("seen")
        if self._stopped():
            return None
        seen = self._timed(lambda: self._bounded(lambda until: self._seen(url, until), None))
        if seen is None:
            return None
        if not (seen["status"] in _PASSING or seen["status"] >= 500):
            self._keep(key, {"seen": seen})
        return seen

    def _seen(self, url: str, until: float) -> dict | None:
        for method, extra in (("HEAD", None), ("GET", {"Range": "bytes=0-0"})):
            if self._given_up(until):      # Cancel, or the time, between the two
                return None
            try:
                with self.client.open(url, method=method, extra_headers=extra,
                                      timeout=_TIMEOUT) as resp:
                    headers, status = resp.headers, getattr(resp, "status", 200)
                    length = headers.get("Content-Length")
                    if status == 206:      # the whole file's length is after the slash
                        length = (headers.get("Content-Range") or "").rpartition("/")[2] or None
                    return {"status": 200 if status == 206 else status,
                            "etag": headers.get("ETag"),
                            "last_modified": headers.get("Last-Modified"),
                            "content_length": int(length) if length and length.isdigit() else None,
                            "content_type": headers.get("Content-Type")}
            except urllib.error.HTTPError as exc:
                exc.close()
                if method == "HEAD" and exc.code in (400, 403, 404, 405, 501):
                    continue               # HEAD refused: a one-byte GET
                return {"status": exc.code}
            except _NO_ANSWER:
                return None
        return None

    def release(self, host: str, repo: str, tag: str) -> str:
        """Whether `tag` has a release: "release", "prerelease" (GitHub says
        so), "none" (a 404 alone) or "unverified" (a refusal, no answer, an
        answer that is not GitHub's JSON, a name that could leave the URL's
        path). GitLab is not asked: its copy is taken by the tag's archive
        whatever its release (review of #198). After one 403 or 429 the API
        is not asked again in this run - it would say the same."""
        if host == "gitlab.com":
            return "none"
        if not valid_tag(tag):
            return "unverified"
        key = f"release {host}/{repo.lower()}@{tag}"
        kept = self._cached(key)
        if kept is not None and kept.get("status") in ("release", "prerelease", "none"):
            return str(kept["status"])
        if self._stopped() or self._api_refused:
            return "unverified"
        quoted = urllib.parse.quote(tag, safe="")
        url = (f"https://api.github.com/repos/{urllib.parse.quote(repo, safe='/')}"
               f"/releases/tags/{quoted}")
        body, status = self._ask(url, 8 * 1024 * 1024)
        if status in (403, 429):
            self._api_refused = True
        verdict = "none" if status == 404 else "unverified"
        if body is not None:
            try:
                said = json.loads(body)
            except (ValueError, RecursionError):
                said = None
            if isinstance(said, dict):
                verdict = "prerelease" if said.get("prerelease") is True else "release"
        if verdict != "unverified":
            self._keep(key, {"status": verdict})
        return verdict


def _good_tags(entry: dict) -> bool:
    """A kept answer for tags as this module writes it - else asked again."""
    tags, status = entry.get("tags"), entry.get("status")
    if status == "unreachable":
        return tags is None
    return (status == "ok" and isinstance(tags, list)
            and all(isinstance(t, str) for t in tags))
