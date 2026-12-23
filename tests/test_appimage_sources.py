"""
The source of the AppImage's runtime, attached to a release (ADR-0072): for the
runtime that is packed, in the pinned bytes, and in the release's files. The
downloads themselves are the release's rehearsal on a pull request.
"""
import hashlib
import io
import os
import re
import sys
import tarfile
import urllib.error

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "packaging"))
import appimage  # noqa: E402
import appimage_sources as sources  # noqa: E402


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
    """The first address is down, the second gives other bytes, the third is right."""
    good = b"the archive"
    answers = {"https://a/": None, "https://b/": b"other", "https://c/": good}

    def urlopen(url, timeout):
        if answers[url] is None:
            raise urllib.error.URLError("down")
        return io.BytesIO(answers[url])

    monkeypatch.setattr(sources.urllib.request, "urlopen", urlopen)
    for kind in (hashlib.sha256, hashlib.sha512):
        digest = kind(good).hexdigest()
        assert sources.download("x", digest, tuple(answers), wait=0) == good
        with pytest.raises(SystemExit) as stopped:
            sources.download("x", digest, ("https://a/", "https://b/"), wait=0)
        assert "down" in str(stopped.value) and "not the pinned bytes" in str(stopped.value)


def test_what_is_attached_says_what_it_is(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.write_bytes(b"".join(sources.SAYS.values()))
    monkeypatch.setattr(sources, "RUNTIME_SHA256",
                        hashlib.sha256(runtime.read_bytes()).hexdigest())
    monkeypatch.setattr(appimage, "fetch", lambda *_: str(runtime))
    monkeypatch.setattr(sources, "download", lambda name, *_: name.encode())
    monkeypatch.setattr(sources, "from_git", lambda repository, *_: repository.encode())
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
