"""
The check on the addresses in the published notices (ADR-0072): it reads them
as they are written, tries again, and is red when one does not answer.
"""
import io
import json
import os
import sys
import urllib.error
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import source_links as links  # noqa: E402

GOOD, DEAD = "https://good.example/a+b/1:2~x", "https://dead.example/src"


def a_bundle(notice):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("app/NOTICE-Qt.txt", notice)
        zf.writestr("app/other.txt", "https://not-a-notice.example/")
    return out.getvalue()


@pytest.fixture
def web(monkeypatch):
    """The hosts: {address: the answers it gives, the last one for good}."""
    pages: dict = {}
    asked: list = []

    def urlopen(request, timeout):
        url = request.full_url
        asked.append(url)
        answers = pages[url]
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, int):
            raise urllib.error.HTTPError(url, answer, "no", None, io.BytesIO())
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer)

    monkeypatch.setattr(links.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(links, "WAIT", 0)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(links.appimage, "RUNTIME_NOTICE", "no address")
    monkeypatch.setattr(links.windows_installer, "INSTALLER_NOTICE", "no address")
    name = "iemod-fetch-gui-linux-x86_64.zip"
    pages[f"https://api.github.com/repos/{links.REPOSITORY}/releases/latest"] = [json.dumps(
        {"tag_name": "v1", "assets": [{"name": name, "browser_download_url": "https://dl/"},
                                      {"name": "iemod-fetch.pyz"}]}).encode()]
    pages["https://dl/"] = [a_bundle(f"Source:\n  {GOOD}\n(see {DEAD}).\n")]
    pages[GOOD] = [b"page"]
    pages[DEAD] = [b"page"]
    pages["asked"] = asked
    return pages


def test_the_addresses_are_read_as_they_are_written():
    assert links.addresses("(https://a.example/x, https://b.example/y/#files).") == \
        ["https://a.example/x", "https://b.example/y/"]


def test_green_when_all_answer(web, capsys):
    assert links.main([]) == 0
    assert "2 of 2 addresses answer" in capsys.readouterr().out


def test_a_dead_one_is_red_and_says_where_it_is_given(web, capsys):
    web[DEAD] = [404]
    assert links.main([]) == 1
    out = capsys.readouterr().out
    assert f"- {DEAD}: gone (HTTP 404)" in out
    assert "iemod-fetch-gui-linux-x86_64.zip: NOTICE-Qt.txt" in out
    assert GOOD not in out


def test_a_bad_moment_is_not_a_dead_address(web):
    web[DEAD] = [503, TimeoutError("slow"), b"page"]
    assert links.main([]) == 0
    assert web["asked"].count(DEAD) == 3


def test_a_host_that_never_answers_is_red_too(web, capsys):
    web[DEAD] = [urllib.error.URLError("no route")]
    assert links.main([]) == 1
    assert "no answer" in capsys.readouterr().out


def test_nothing_read_is_not_green(web):
    web["https://dl/"] = [a_bundle("no address")]
    with pytest.raises(SystemExit, match="nothing was checked"):
        links.main([])
