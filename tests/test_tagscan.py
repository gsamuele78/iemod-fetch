"""
Reading a repository's tags over the network (ADR-0083): cached for a day,
bounded in time, stopped by Cancel; a refusal is "unreachable" or "not
verified", never "up to date".
"""
import io
import threading
import urllib.error

from test_gittags import ANSWER

from iemod_fetch.tagscan import TagScan


class Client:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def open(self, url, method="GET", extra_headers=None):
        self.asked.append(url)
        got = self.answers.get(url, 404)
        if isinstance(got, int):
            raise urllib.error.HTTPError(url, got, "no", {}, io.BytesIO(b""))
        return io.BytesIO(got)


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
    clock = iter([0, 1000])                           # started, then past the limit
    assert TagScan(client, str(tmp_path / "t"), deadline=60, now=lambda: next(clock)).tags(
        "github.com", "someone/questpack") == (None, "unverified")
    assert client.asked == []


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
    assert scan.release("gitlab.com", "morpheus562/crucible", "v2.0") == "release"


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
        def open(self, url, method="GET", extra_headers=None):
            raise InsecureURL(url)
    assert TagScan(Refusing({}), str(tmp_path)).tags(
        "github.com", "someone/questpack") == (None, "unverified")
