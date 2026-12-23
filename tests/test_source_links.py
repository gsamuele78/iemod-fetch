"""
The check on the addresses in the published notices (ADR-0072): it reads them
as they are written, tries again, and is red when one does not answer.
"""
import http.client
import io
import json
import os
import sys
import tarfile
import urllib.error
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import source_links as links  # noqa: E402

GOOD, DEAD = "https://good.example/a+b/1:2~x", "https://dead.example/src"
OWN = "https://own.example/tree/of-that-release"
API = f"https://api.github.com/repos/{links.REPOSITORY}/releases/latest"
TREE = f"https://github.com/{links.REPOSITORY}/archive/refs/tags/v1.tar.gz"


def a_tree(modules):
    """The release's source, as GitHub packs a tag."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, text in {"README.md": "", **modules}.items():
            info = tarfile.TarInfo(f"iemod-fetch-1/{name}")
            info.size = len(text)
            tar.addfile(info, io.BytesIO(text.encode()))
    return out.getvalue()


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
    with_token: list = []

    def urlopen(request, timeout):
        url = request.full_url
        asked.append(url)
        if request.has_header("Authorization"):
            with_token.append(url)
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
    monkeypatch.setenv("GITHUB_TOKEN", "a-token")
    name = "iemod-fetch-gui-linux-x86_64.zip"
    pages[API] = [json.dumps(
        {"tag_name": "v1", "assets": [{"name": name, "browser_download_url": "https://dl/"},
                                      {"name": "iemod-fetch.pyz"}]}).encode()]
    pages["https://dl/"] = [a_bundle(f"Source:\n  {GOOD}\n(see {DEAD}).\n")]
    pages[GOOD] = [b"page"]
    pages[DEAD] = [b"page"]
    pages[OWN] = [b"page"]
    pages[TREE] = [a_tree({"packaging/appimage.py": f"RUNTIME_NOTICE = 'see {OWN}.'\n"})]
    pages["asked"], pages["with_token"] = asked, with_token
    return pages


def test_the_addresses_are_read_as_they_are_written():
    assert links.addresses("(https://a.example/x, https://b.example/y/#files).") == \
        ["https://a.example/x", "https://b.example/y/"]


def test_green_when_all_answer(web, capsys):
    assert links.main([]) == 0
    assert "3 of 3 addresses answer" in capsys.readouterr().out


def test_a_dead_one_is_red_and_says_where_it_is_given(web, capsys):
    web[DEAD] = [404]
    assert links.main([]) == 1
    out = capsys.readouterr().out
    assert f"- {DEAD}: gone (HTTP 404)" in out
    assert "iemod-fetch-gui-linux-x86_64.zip: NOTICE-Qt.txt" in out
    assert GOOD not in out


def test_the_appimages_notice_is_the_releases_own(web, capsys):
    """Not this tree's: the newest release may have another runtime. The
    installer's, which that release does not have, is not asked of it."""
    web[OWN] = [410]
    assert links.main([]) == 1
    out = capsys.readouterr().out
    assert f"- {OWN}: gone (HTTP 410)\n  - the AppImage's own notice" in out


def test_a_notice_that_cannot_be_read_is_not_green(web):
    web[TREE] = [a_tree({"packaging/windows_installer.py": "import no_such_module\n"})]
    with pytest.raises(SystemExit, match="Windows installer's notice was not read"):
        links.main([])


def test_the_token_goes_to_the_api_alone(web):
    links.main([])
    assert web["with_token"] == [API]


def test_a_bad_moment_is_not_a_dead_address(web):
    web[DEAD] = [503, TimeoutError("slow"), http.client.BadStatusLine("?"), b"page"]
    assert links.main([]) == 0
    assert web["asked"].count(DEAD) == 4


@pytest.mark.parametrize("breaks", [urllib.error.URLError("no route"),
                                    http.client.IncompleteRead(b"")])
def test_a_host_that_never_answers_is_red_too(web, capsys, breaks):
    web[DEAD] = [breaks]
    assert links.main([]) == 1
    assert f"- {DEAD}: no answer ({type(breaks).__name__}" in capsys.readouterr().out


def test_nothing_read_is_not_green(web):
    web["https://dl/"] = [a_bundle("no address")]
    with pytest.raises(SystemExit, match="nothing was checked"):
        links.main([])
