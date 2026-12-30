"""
Reading a repository's tags over the network (ADR-0083): cached for a day,
bounded in time, stopped by Cancel; a refusal is "unreachable" or "not
verified", never "up to date".
"""
import io
import threading
import urllib.error

import pytest

from test_gittags import ANSWER

from iemod_fetch.tagscan import TagScan


class Resp(io.BytesIO):
    def __init__(self, body=b"", status=200, headers=None):
        super().__init__(body)
        self.status, self.headers = status, headers or {}


class Client:
    def __init__(self, answers):
        self.answers, self.asked, self.how = answers, [], []

    def open(self, url, method="GET", extra_headers=None, *, credentials=True, timeout=None):
        self.asked.append(url)
        self.how.append({"method": method, "headers": extra_headers,
                         "credentials": credentials, "timeout": timeout})
        got = self.answers.get(url, 404)
        if isinstance(got, BaseException):
            raise got
        if isinstance(got, int):
            raise urllib.error.HTTPError(url, got, "no", {}, io.BytesIO(b""))
        return got if isinstance(got, Resp) else Resp(got)


REFS = "https://github.com/someone/questpack/info/refs?service=git-upload-pack"
RELEASE = "https://api.github.com/repos/someone/questpack/releases/tags/v2.0"


def test_tags_are_read_once_a_day(tmp_path):
    client = Client({REFS: ANSWER})
    scan = TagScan(client, str(tmp_path))
    assert scan.tags("github.com", "someone/questpack") == (["v1.0", "v2.0"], "ok")
    again = TagScan(client, str(tmp_path))               # the next run, the same day
    assert again.tags("github.com", "someone/questpack") == (["v1.0", "v2.0"], "ok")
    assert client.asked == [REFS]


def test_a_day_later_they_are_read_again(tmp_path):
    client = Client({REFS: ANSWER})
    TagScan(client, str(tmp_path), now=lambda: 0).tags("github.com", "someone/questpack")
    TagScan(client, str(tmp_path), now=lambda: 25 * 3600).tags("github.com", "someone/questpack")
    assert client.asked == [REFS, REFS]


def test_a_401_is_unreachable_and_a_403_not_verified(tmp_path):
    assert TagScan(Client({REFS: 401}), str(tmp_path / "a")).tags(
        "github.com", "someone/questpack") == (None, "unreachable")
    assert TagScan(Client({REFS: 403}), str(tmp_path / "b")).tags(
        "github.com", "someone/questpack") == (None, "unverified")


def test_cancel_and_the_time_limit_ask_nothing(tmp_path):
    cancel = threading.Event()
    cancel.set()
    client = Client({REFS: ANSWER})
    assert TagScan(client, str(tmp_path), cancel=cancel).tags(
        "github.com", "someone/questpack") == (None, "unverified")
    assert client.asked == []


def test_the_time_limit_counts_only_the_checks_own_time(tmp_path):
    """The review of #198 (M3): a run's downloads before the checks do not
    spend their limit - only the time the checks themselves take, by a
    monotonic clock."""
    clock = [0.0]
    client = Client({REFS: ANSWER})
    scan = TagScan(client, str(tmp_path), deadline=60, clock=lambda: clock[0])
    clock[0] = 1000.0                                  # an hour of downloads first
    assert scan.tags("github.com", "someone/questpack")[1] == "ok"

    class Slow(Client):
        def open(self, url, *args, **kwargs):
            clock[0] += 100                            # one check past the limit
            return super().open(url, *args, **kwargs)
    slow = Slow({REFS: ANSWER, RELEASE: b"{}"})
    scan = TagScan(slow, str(tmp_path / "s"), deadline=60, clock=lambda: clock[0])
    assert scan.tags("github.com", "someone/questpack")[1] == "ok"
    assert scan.release("github.com", "someone/questpack", "v2.0") == "unverified"
    assert len(slow.asked) == 1


def test_tags_are_asked_without_a_token_and_with_a_short_timeout(tmp_path):
    """The review of #198 (M1, M4): git's answer is public - the docs say "no
    token", so none is sent - and a check never waits a download's timeout."""
    client = Client({REFS: ANSWER, RELEASE: b"{}"})
    scan = TagScan(client, str(tmp_path))
    scan.tags("github.com", "someone/questpack")
    scan.release("github.com", "someone/questpack", "v2.0")
    assert client.how[0]["credentials"] is False
    assert all(h["timeout"] and h["timeout"] <= 15 for h in client.how)


def test_cancel_during_a_long_answer_stops_reading_it(tmp_path):
    """M4: the answer is read in pieces, Cancel looked at between them."""
    cancel = threading.Event()

    class Long(Resp):
        """A whole, valid answer - Cancel pressed while its first piece came."""

        def __init__(self):
            super().__init__(ANSWER)

        def read1(self, n=-1):
            cancel.set()
            return super().read(min(n, 16))

        read = read1
    scan = TagScan(Client({REFS: Long()}), str(tmp_path), cancel=cancel)
    assert scan.tags("github.com", "someone/questpack") == (None, "unverified")


def test_an_answer_cut_short_is_not_taken_as_whole(tmp_path):
    """L1: git's answer ends with a flush-pkt; one cut at the cap, or by the
    connection, is "unverified", never a shorter list of tags - nor kept."""
    cut = ANSWER[:-4]                                  # the closing flush-pkt lost
    client = Client({REFS: cut})
    scan = TagScan(client, str(tmp_path))
    assert scan.tags("github.com", "someone/questpack") == (None, "unverified")
    big = Client({REFS: b"0" * 2_000_000})
    assert TagScan(big, str(tmp_path / "b")).tags(
        "github.com", "someone/questpack") == (None, "unverified")
    client.answers[REFS] = ANSWER                      # not kept: asked again
    assert scan.tags("github.com", "someone/questpack")[1] == "ok"


def test_a_broken_answer_of_http_itself_is_not_verified(tmp_path):
    """L4: http.client's own errors are not OSError."""
    import http.client
    client = Client({REFS: http.client.IncompleteRead(b"x"),
                     RELEASE: http.client.BadStatusLine("x")})
    scan = TagScan(client, str(tmp_path))
    assert scan.tags("github.com", "someone/questpack") == (None, "unverified")
    assert scan.release("github.com", "someone/questpack", "v2.0") == "unverified"


@pytest.mark.parametrize("kept", [
    "[" * 100_000,                                                      # RecursionError
    '{"tags github.com/someone/questpack": {"tags": "v9.0", "status": "ok", "at": 0}}',
    '{"tags github.com/someone/questpack": {"tags": ["v9.0"], "status": "ok", "at": 1e12}}',
    '{"tags github.com/someone/questpack": {"tags": ["v9.0"], "status": "ok", "at": "x"}}',
    '{"tags github.com/someone/questpack": {"tags": [1, 2], "status": "ok", "at": 0}}',
    '{"tags github.com/someone/questpack": {"tags": null, "status": "fine", "at": 0}}',
])
def test_a_malformed_cache_is_asked_again(tmp_path, kept):
    """L5: a cache file is the user's disk - anything in it is read as no
    cache: nested past recursion, tags as a string, a time in the future."""
    (tmp_path / ".iemod-fetch-tags.json").write_text(kept)
    client = Client({REFS: ANSWER})
    got = TagScan(client, str(tmp_path), now=lambda: 10).tags("github.com", "someone/questpack")
    assert got[1] == "ok" and "v9.0" not in got[0] and client.asked == [REFS]


def test_a_release_is_asked_by_its_tag_and_a_404_alone_is_none(tmp_path):
    scan = TagScan(Client({RELEASE: b"{}"}), str(tmp_path))
    assert scan.release("github.com", "someone/questpack", "v2.0") == "release"
    assert TagScan(Client({}), str(tmp_path / "n")).release(
        "github.com", "someone/questpack", "v2.0") == "none"
    assert TagScan(Client({RELEASE: 429}), str(tmp_path / "u")).release(
        "github.com", "someone/questpack", "v2.0") == "unverified"


def test_gitlab_is_read_at_its_own_addresses(tmp_path):
    refs = "https://gitlab.com/morpheus562/crucible.git/info/refs?service=git-upload-pack"
    release = "https://gitlab.com/api/v4/projects/morpheus562%2Fcrucible/releases/v2.0"
    client = Client({refs: ANSWER, release: b"{}"})
    scan = TagScan(client, str(tmp_path))
    assert scan.tags("gitlab.com", "morpheus562/crucible")[1] == "ok"
    assert client.asked == [refs]


def test_a_tag_that_could_leave_the_path_is_never_asked(tmp_path):
    client = Client({})
    assert TagScan(client, str(tmp_path)).release(
        "github.com", "someone/questpack", "../x") == "unverified"
    assert client.asked == []


def test_an_error_of_the_tools_own_is_not_verified_not_a_crash(tmp_path):
    """A URL the client refuses raises the tool's own error, not OSError: it
    failed the whole mod with "internal error"."""
    from iemod_fetch.errors import InsecureURL

    class Refusing(Client):
        def open(self, url, *args, **kwargs):
            raise InsecureURL(url)
    assert TagScan(Refusing({}), str(tmp_path)).tags(
        "github.com", "someone/questpack") == (None, "unverified")


FILE = "https://forums.beamdog.com/uploads/FileUpload/2c/93c3.zip"


def test_a_site_that_ignores_the_range_keeps_its_length(tmp_path):
    """L3: HEAD refused, the one-byte GET answered 200 with the whole file:
    its Content-Length is the file's."""
    whole = Resp(b"", 200, {"Content-Length": "1000", "ETag": '"abc"'})

    class HeadRefused(Client):
        def open(self, url, method="GET", *args, **kwargs):
            if method == "HEAD":
                self.asked.append(url)
                raise urllib.error.HTTPError(url, 405, "no", {}, io.BytesIO(b""))
            return super().open(url, method, *args, **kwargs)
    client = HeadRefused({FILE: whole})
    seen = TagScan(client, str(tmp_path)).file(FILE)
    assert seen["content_length"] == 1000 and seen["etag"] == '"abc"'
    assert client.how[-1]["headers"] == {"Range": "bytes=0-0"}


def test_a_ranged_answer_reads_the_whole_length(tmp_path):
    part = Resp(b"x", 206, {"Content-Range": "bytes 0-0/1000", "Content-Length": "1"})

    class HeadRefused(Client):
        def open(self, url, method="GET", *args, **kwargs):
            if method == "HEAD":
                raise urllib.error.HTTPError(url, 403, "no", {}, io.BytesIO(b""))
            return super().open(url, method, *args, **kwargs)
    seen = TagScan(HeadRefused({FILE: part}), str(tmp_path)).file(FILE)
    assert seen["status"] == 200 and seen["content_length"] == 1000


@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_a_site_busy_or_failing_is_not_kept(tmp_path, status):
    """L2: a 429 or a 5xx is the site's moment, not the file's answer: not
    kept a day, asked again; a 404 is kept."""
    client = Client({FILE: status})
    scan = TagScan(client, str(tmp_path))
    assert scan.file(FILE) == {"status": status}
    client.answers[FILE] = Resp(b"", 200, {"ETag": '"abc"'})
    assert scan.file(FILE)["status"] == 200
    gone = Client({})
    scan = TagScan(gone, str(tmp_path / "g"))
    scan.file(FILE)
    asked = len(gone.asked)                            # HEAD, then GET (a HEAD 404)
    scan.file(FILE)
    assert len(gone.asked) == asked == 2


def test_what_the_site_said_before_the_copy_was_downloaded_is_not_used(tmp_path):
    """M2: an answer kept from before the copy was downloaded (an earlier
    copy, the same day) says nothing of this one: asked again."""
    client = Client({FILE: Resp(b"", 200, {"ETag": '"old"'})})
    scan = TagScan(client, str(tmp_path), now=lambda: 100)
    assert scan.file(FILE, since=50)["etag"] == '"old"'
    client.answers[FILE] = Resp(b"", 200, {"ETag": '"new"'})
    assert scan.file(FILE, since=50)["etag"] == '"old"'           # kept after it
    assert scan.file(FILE, since=150)["etag"] == '"new"'          # kept before it


def test_the_client_sends_no_token_where_told_and_waits_less():
    """M1/M4 at the transport: credentials=False drops the token GitHub's
    hosts would get; timeout replaces a download's."""
    from iemod_fetch.net import HttpClient
    sent = []

    class Opener:
        def open(self, req, timeout=None):
            sent.append((dict(req.header_items()), timeout))
            return Resp(b"0000")
    client = HttpClient(retries=1, token="ghp_secret")
    client._opener = Opener()
    client.open(REFS, credentials=False, timeout=10)
    client.open(RELEASE)
    anonymous, api = sent
    assert "Authorization" not in anonymous[0] and anonymous[1] == 10
    assert api[0]["Authorization"] == "Bearer ghp_secret" and api[1] == client.timeout


# ------------------------------------------ the second review of #198 (N4)
def test_an_answer_trickling_in_stops_at_the_requests_own_limit(tmp_path, monkeypatch):
    """N4: read(65536) waited for the whole piece - one byte each 0.5 s kept
    timeout, limit and Cancel waiting past 25 s."""
    import time

    from iemod_fetch import tagscan
    monkeypatch.setattr(tagscan, "_PER_REQUEST", 0.5)

    class Trickle(Resp):
        def read1(self, n=-1):
            time.sleep(0.05)
            return b"0"

        read = read1
    started = time.monotonic()
    got = TagScan(Client({REFS: Trickle()}), str(tmp_path)).tags("github.com", "someone/questpack")
    assert got == (None, "unverified") and time.monotonic() - started < 2


def test_slow_headers_stop_at_the_requests_own_limit_and_at_cancel(tmp_path, monkeypatch):
    import time

    from iemod_fetch import tagscan
    monkeypatch.setattr(tagscan, "_PER_REQUEST", 0.5)

    class Slow(Client):
        def open(self, url, *args, **kwargs):
            time.sleep(3)                                  # the headers, one by one
            return super().open(url, *args, **kwargs)
    started = time.monotonic()
    assert TagScan(Slow({REFS: ANSWER}), str(tmp_path)).tags(
        "github.com", "someone/questpack") == (None, "unverified")
    assert TagScan(Slow({FILE: Resp()}), str(tmp_path / "f")).file(FILE) is None
    assert time.monotonic() - started < 2.5
    monkeypatch.setattr(tagscan, "_PER_REQUEST", 30)
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    started = time.monotonic()
    assert TagScan(Slow({REFS: ANSWER}), str(tmp_path / "c"), cancel=cancel).tags(
        "github.com", "someone/questpack") == (None, "unverified")
    assert time.monotonic() - started < 1.5


def test_each_check_is_given_the_short_timeout(tmp_path):
    """A test that stayed green without it: the site's HEAD has the timeout."""
    client = Client({FILE: Resp(b"", 200, {"ETag": '"a"'})})
    TagScan(client, str(tmp_path)).file(FILE)
    assert client.how[0]["timeout"] and client.how[0]["timeout"] <= 15


# ------------------------------------------ the second review of #198 (N6, N12)
def test_a_prerelease_is_read_from_the_release_itself(tmp_path):
    """N6: GitHub's `prerelease: true` was not read - any 200 was "release"."""
    import json as _json
    assert TagScan(Client({RELEASE: _json.dumps({"prerelease": True}).encode()}),
                   str(tmp_path / "p")).release("github.com", "someone/questpack",
                                                "v2.0") == "prerelease"
    assert TagScan(Client({RELEASE: _json.dumps({"prerelease": False}).encode()}),
                   str(tmp_path / "r")).release("github.com", "someone/questpack",
                                                "v2.0") == "release"
    assert TagScan(Client({RELEASE: b"<html>"}), str(tmp_path / "u")).release(
        "github.com", "someone/questpack", "v2.0") == "unverified"


def test_after_the_api_refuses_once_it_is_not_asked_again_in_the_run(tmp_path):
    """N12: a 403 or 429 is GitHub's limit - each later ask spends nothing but
    time and says the same."""
    other = "https://api.github.com/repos/someone/other/releases/tags/v2.0"
    client = Client({RELEASE: 429, other: b"{}"})
    scan = TagScan(client, str(tmp_path))
    assert scan.release("github.com", "someone/questpack", "v2.0") == "unverified"
    assert scan.release("github.com", "someone/other", "v2.0") == "unverified"
    assert client.asked == [RELEASE]


def test_gitlab_is_not_asked_for_a_release(tmp_path):
    """N12: a GitLab copy is taken by its tag's archive whatever its release."""
    client = Client({})
    assert TagScan(client, str(tmp_path)).release(
        "gitlab.com", "morpheus562/crucible", "v2.0") == "none"
    assert client.asked == []


def test_a_head_404_is_asked_again_by_get(tmp_path):
    """N9: some sites answer HEAD with 404 and GET with the file."""
    whole = Resp(b"x", 206, {"Content-Range": "bytes 0-0/1000", "ETag": '"abc"'})

    class HeadMissing(Client):
        def open(self, url, method="GET", *args, **kwargs):
            if method == "HEAD":
                raise urllib.error.HTTPError(url, 404, "no", {}, io.BytesIO(b""))
            return super().open(url, method, *args, **kwargs)
    seen = TagScan(HeadMissing({FILE: whole}), str(tmp_path)).file(FILE)
    assert seen["status"] == 200 and seen["etag"] == '"abc"'


# ------------------------------------------- the third review of #198 (F, tests)
def test_cancel_between_head_and_get_asks_no_get(tmp_path):
    """F: HEAD refused, Cancel pressed meanwhile - the GET was asked anyway."""
    cancel = threading.Event()

    class HeadRefused(Client):
        def open(self, url, method="GET", *args, **kwargs):
            self.asked.append(method)
            if method == "HEAD":
                cancel.set()
                raise urllib.error.HTTPError(url, 405, "no", {}, io.BytesIO(b""))
            return super().open(url, method, *args, **kwargs)
    client = HeadRefused({FILE: Resp(b"x", 206, {"Content-Range": "bytes 0-0/1"})})
    assert TagScan(client, str(tmp_path), cancel=cancel).file(FILE) is None
    assert "GET" not in client.asked


def test_the_body_is_read_by_read1_what_has_arrived(tmp_path):
    """A test that stayed green with read1 replaced by read: here read()
    would wait for a whole piece that never comes."""
    class OnlyRead1(Resp):
        def __init__(self):
            super().__init__(ANSWER)

        def read(self, n=-1):
            raise AssertionError("read() waits for the whole piece")

        def read1(self, n=-1):
            return super().read(min(n, 64))
    assert TagScan(Client({REFS: OnlyRead1()}), str(tmp_path)).tags(
        "github.com", "someone/questpack")[1] == "ok"
