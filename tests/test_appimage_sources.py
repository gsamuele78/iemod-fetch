"""
The source of the AppImage's runtime, attached to a release (ADR-0072): for the
runtime that is packed, in the pinned bytes, and in the release's files. The
downloads themselves are the release's rehearsal on a pull request.
"""
import hashlib
import http.client
import io
import os
import re
import sys
import subprocess
import tarfile
import urllib.error

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "packaging"))
import appimage  # noqa: E402
import appimage_sources as sources  # noqa: E402


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(sources, "WAIT", 0)


def a_tar(name, text):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        info = tarfile.TarInfo(name)
        info.size = len(text)
        tar.addfile(info, io.BytesIO(text.encode()))
    return out.getvalue()


def recipes(kind):
    """The runtime's build script (64) or an Alpine recipe (128), naming the archives."""
    return "\n".join(f"{digest}  {name.removeprefix('squashfuse-')}"
                     for name, digest, _ in sources.ARCHIVES if len(digest) == kind)


SCRIPT = a_tar("scripts/common/install-dependencies.sh", recipes(64))
APKBUILD = a_tar("main/all/APKBUILD", recipes(128))


def test_the_sources_are_for_the_runtime_that_is_packed():
    """A new runtime with the old sources beside it stops here, before a release."""
    assert appimage.RUNTIME[1] == sources.RUNTIME_SHA256


def test_another_runtime_stops_the_build(monkeypatch):
    with pytest.raises(SystemExit, match="these sources are for"):
        sources.read_runtime(b"another")
    # the pinned digest, but a program that does not say libfuse's version
    said = b"".join(text for name, text in sources.SAYS.items() if name != "libfuse")
    monkeypatch.setattr(sources, "RUNTIME_SHA256", hashlib.sha256(said).hexdigest())
    with pytest.raises(SystemExit, match="libfuse"):
        sources.read_runtime(said)


def test_an_archive_is_taken_only_in_the_pinned_bytes(monkeypatch):
    """The first address is down, the second breaks off, the third gives other
    bytes, the fourth is right."""
    good = b"the archive"
    answers = {"https://a/": urllib.error.URLError("down"),
               "https://b/": http.client.IncompleteRead(b"the"),
               "https://c/": b"other", "https://d/": good}

    def urlopen(url, timeout):
        if isinstance(answers[url], Exception):
            raise answers[url]
        return io.BytesIO(answers[url])

    monkeypatch.setattr(sources.urllib.request, "urlopen", urlopen)
    for kind in (hashlib.sha256, hashlib.sha512):
        digest = kind(good).hexdigest()
        assert sources.download("x", digest, tuple(answers)) == good
        with pytest.raises(SystemExit) as stopped:
            sources.download("x", digest, ("https://a/", "https://b/", "https://c/"))
        for said in ("down", "IncompleteRead", "not the pinned bytes"):
            assert str(stopped.value).count(said) == sources.TRIES


def test_git_has_the_same_tries(tmp_path, monkeypatch):
    asked = []

    def archive(*args):
        asked.append(args)
        if len(asked) < fails + 1:
            raise subprocess.CalledProcessError(128, "git fetch")
        return b"tar"

    monkeypatch.setattr(sources, "archive", archive)
    fails = sources.TRIES - 1
    assert sources.from_git("https://a/", "rev", (), str(tmp_path)) == b"tar"
    asked.clear()
    fails = sources.TRIES
    with pytest.raises(SystemExit, match="no source from https://a/ at rev"):
        sources.from_git("https://a/", "rev", (), str(tmp_path))


def test_recipes_of_other_versions_stop_the_build():
    """APORTS_REV moved and an archive not, or the other way round."""
    sources.agree(SCRIPT, APKBUILD)
    musl = next(digest for name, digest, _ in sources.ARCHIVES if name.startswith("musl"))
    moved = a_tar("main/all/APKBUILD", recipes(128).replace(musl, "0" * 128))
    with pytest.raises(SystemExit, match="musl"):
        sources.agree(SCRIPT, moved)
    with pytest.raises(SystemExit, match="squashfuse"):
        sources.agree(a_tar("scripts/common/install-dependencies.sh", ""), APKBUILD)


def test_what_is_attached_says_what_it_is(tmp_path, monkeypatch):
    runtime = b"".join(sources.SAYS.values())
    monkeypatch.setattr(sources, "RUNTIME_SHA256", hashlib.sha256(runtime).hexdigest())
    monkeypatch.setattr(sources, "download", lambda name, *_: (
        runtime if name == "the runtime" else name.encode()))
    monkeypatch.setattr(sources, "from_git", lambda repository, *_: (
        SCRIPT if repository == sources.RUNTIME_REPOSITORY else APKBUILD))
    for dist in ("one", "two"):
        assert sources.main(["--dist", str(tmp_path / dist)]) == 0
    made = tmp_path / "one" / sources.SOURCE
    assert made.read_bytes() == (tmp_path / "two" / sources.SOURCE).read_bytes()
    folder = sources.SOURCE.removesuffix(".tar.gz")
    with tarfile.open(made) as tar:
        held = {name.removeprefix(folder + "/"): tar.extractfile(name).read()
                for name in tar.getnames()}
    assert set(held) == {"README.txt", "SHA256SUMS", "type2-runtime.tar", "alpine-recipes.tar",
                         *(f"archives/{name}" for name, *_ in sources.ARCHIVES)}
    readme = held["README.txt"].decode()
    for name, *_ in sources.ARCHIVES:
        library, version = re.match(r"(\w+)-([\d.]+)\.tar", name).groups()
        assert re.search(rf"{library} {re.escape(version)}\b", readme), name
    for line in held["SHA256SUMS"].decode().splitlines():
        digest, name = line.split("  ")
        assert hashlib.sha256(held[name]).hexdigest() == digest


def test_the_notice_names_the_attached_file_and_every_library():
    assert sources.SOURCE in appimage.RUNTIME_NOTICE
    for library in ("musl", "libfuse", "squashfuse", "zstd", "zlib", "mimalloc"):
        assert library in appimage.RUNTIME_NOTICE


def test_a_release_attaches_sums_and_attests_the_sources():
    with open(os.path.join(ROOT, ".github", "workflows", "release.yml"), encoding="utf-8") as fh:
        text = fh.read()
    assert "python packaging/appimage_sources.py --dist runtime-source" in text
    assert "name: appimage-runtime-source" in text and "name: mod_installer-source" in text
    # provenance and publish-github both take every *-source artifact
    assert text.count('pattern: "*-source", path: dist') == 2
    assert "for source in mod_installer appimage-runtime; do" in text
    assert "dist/*.tar.gz" in text          # what is attested
