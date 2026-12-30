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
import json
import os
import threading
import time
import urllib.error
import urllib.parse
from collections.abc import Callable

from .atomic import write_text
from .errors import ModFetchError
from .gittags import parse_refs, valid_tag

CACHE = ".iemod-fetch-tags.json"
DAY = 24 * 3600
_CAP = 1_000_000                       # 31,785 bytes was the largest answer measured


class TagScan:
    def __init__(self, client, target_dir: str, *, ttl: float = DAY, deadline: float = 120,
                 cancel: threading.Event | None = None,
                 now: Callable[[], float] = time.time) -> None:
        self.client, self.ttl, self.deadline = client, ttl, deadline
        self.cancel, self.now = cancel, now
        self.path = os.path.join(target_dir, CACHE)
        self._lock = threading.Lock()
        self._started = now()
        try:
            with open(self.path, encoding="utf-8") as fh:
                kept = json.load(fh)
            self._kept: dict = kept if isinstance(kept, dict) else {}
        except (OSError, ValueError):
            self._kept = {}

    # ------------------------------------------------------------ asking
    def _stopped(self) -> bool:
        return (bool(self.cancel and self.cancel.is_set())
                or self.now() - self._started > self.deadline)

    def _ask(self, url: str, cap: int) -> tuple[bytes | None, int | None]:
        """(body, None), or (None, HTTP status or 0 for no answer)."""
        try:
            with self.client.open(url) as resp:
                return resp.read(cap), None
        except urllib.error.HTTPError as exc:
            exc.close()
            return None, exc.code
        except (OSError, ValueError, ModFetchError):
            return None, 0                 # no answer, or a URL this client refuses

    def _cached(self, key: str) -> dict | None:
        with self._lock:
            entry = self._kept.get(key)
        if isinstance(entry, dict) and self.now() - float(entry.get("at") or 0) < self.ttl:
            return entry
        return None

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
        if kept is not None:
            return kept.get("tags"), kept.get("status", "ok")
        if self._stopped():
            return None, "unverified"
        path = urllib.parse.quote(repo, safe="/")
        url = (f"https://gitlab.com/{path}.git/info/refs?service=git-upload-pack"
               if host == "gitlab.com" else
               f"https://github.com/{path}/info/refs?service=git-upload-pack")
        body, status = self._ask(url, _CAP)
        if body is None:
            verdict = "unreachable" if status in (401, 404) else "unverified"
            if verdict == "unreachable":
                self._keep(key, {"tags": None, "status": verdict})
            return None, verdict
        tags = parse_refs(body)
        self._keep(key, {"tags": tags, "status": "ok"})
        return tags, "ok"

    def file(self, url: str) -> dict | None:
        """What the site answers now for a file a copy came from: "status",
        "etag", "last_modified", "content_length", "content_type" - by HEAD,
        or a one-byte GET where HEAD is refused; None for no answer. Asked of
        the URL the download started from (ADR-0083)."""
        key = f"file {url}"
        kept = self._cached(key)
        if kept is not None:
            return kept.get("seen")
        if self._stopped():
            return None
        seen = None
        for method, extra in (("HEAD", None), ("GET", {"Range": "bytes=0-0"})):
            try:
                with self.client.open(url, method=method, extra_headers=extra) as resp:
                    headers = resp.headers
                    length = headers.get("Content-Length")
                    if method == "GET":
                        length = (headers.get("Content-Range") or "").rpartition("/")[2] or None
                    seen = {"status": 200 if getattr(resp, "status", 200) == 206 else
                            getattr(resp, "status", 200),
                            "etag": headers.get("ETag"),
                            "last_modified": headers.get("Last-Modified"),
                            "content_length": int(length) if length and length.isdigit() else None,
                            "content_type": headers.get("Content-Type")}
                break
            except urllib.error.HTTPError as exc:
                exc.close()
                if method == "HEAD" and exc.code in (400, 403, 405, 501):
                    continue               # HEAD refused: a one-byte GET
                seen = {"status": exc.code}
                break
            except (OSError, ValueError, ModFetchError):
                return None
        self._keep(key, {"seen": seen})
        return seen

    def release(self, host: str, repo: str, tag: str) -> str:
        """Whether `tag` has a release: "release", "none" (a 404 alone) or
        "unverified" (a refusal, no answer, a name that could leave the URL's
        path)."""
        if not valid_tag(tag):
            return "unverified"
        key = f"release {host}/{repo.lower()}@{tag}"
        kept = self._cached(key)
        if kept is not None:
            return str(kept.get("status"))
        if self._stopped():
            return "unverified"
        quoted = urllib.parse.quote(tag, safe="")
        url = (f"https://gitlab.com/api/v4/projects/{urllib.parse.quote(repo, safe='')}"
               f"/releases/{quoted}" if host == "gitlab.com" else
               f"https://api.github.com/repos/{urllib.parse.quote(repo, safe='/')}"
               f"/releases/tags/{quoted}")
        body, status = self._ask(url, 8 * 1024 * 1024)
        verdict = "release" if body is not None else "none" if status == 404 else "unverified"
        if verdict != "unverified":
            self._keep(key, {"status": verdict})
        return verdict
