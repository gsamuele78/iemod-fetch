"""
Archives only an external program reads, held to the zip rules before anything
is written, also where 7-Zip is not installed (audit of 2026-12-31): libarchive's
bsdtar lists them too - Windows' own tar.exe, macOS' tar.
"""
import base64
import io
import os
import subprocess
import tarfile

import pytest

from iemod_fetch import archives
from iemod_fetch.archives import safe_extract
from iemod_fetch.errors import UnsafeArchive

BSDTAR = archives.find_tool("bsdtar")
needs_bsdtar = pytest.mark.skipif(not BSDTAR, reason="no bsdtar here")


@pytest.fixture
def no_7zip(monkeypatch):
    real = archives.find_tool
    monkeypatch.setattr(archives, "find_tool", lambda name: real(name) if name == "bsdtar" else None)


def packed(tmp_path, *members):
    """A .7z of (name, content), or (name, None, link)."""
    plain, out = tmp_path / "plain.tar", tmp_path / "m.7z"
    with tarfile.open(plain, "w", format=tarfile.PAX_FORMAT) as tar:
        for name, content, *link in members:
            info = tarfile.TarInfo(name)
            if link:
                info.type, info.linkname = tarfile.SYMTYPE, link[0]
            info.size = len(content or b"")
            tar.addfile(info, io.BytesIO(content or b""))
    # -P: names as they are, "../" included
    subprocess.run([BSDTAR, "-P", "-cf", str(out), "--format=7zip", f"@{plain}"], check=True,
                   env={**os.environ, "LC_ALL": "en_US.UTF-8" if os.uname().sysname == "Darwin" else "C.UTF-8"}
                   if os.name != "nt" else None)
    return str(out)


@needs_bsdtar
def test_a_bomb_is_refused_before_anything_is_written(tmp_path, monkeypatch, no_7zip):
    """4.5 KB that unpack to 30 MB, the limit at 10."""
    monkeypatch.setattr(archives, "MAX_TOTAL_BYTES", 10_000_000)
    bomb = packed(tmp_path, ("mod/mod.tp2", b"x"), ("mod/big.bif", bytes(30_000_000)))
    assert os.path.getsize(bomb) < 10_000
    with pytest.raises(UnsafeArchive, match="exceeds"):
        safe_extract(bomb, str(tmp_path / "out"))
    assert os.listdir(tmp_path / "out") == []


@needs_bsdtar
def test_too_many_entries_are_refused(tmp_path, monkeypatch, no_7zip):
    monkeypatch.setattr(archives, "MAX_ENTRIES", 5)
    many = packed(tmp_path, *((f"mod/{n}.txt", b"x") for n in range(9)))
    with pytest.raises(UnsafeArchive, match="limit 5"):
        safe_extract(many, str(tmp_path / "out"))
    assert os.listdir(tmp_path / "out") == []


@needs_bsdtar
@pytest.mark.parametrize("name", ["../evil.txt", "mod/../../evil.txt", "/evil.txt"])
def test_a_name_that_leaves_the_root_is_refused(tmp_path, no_7zip, name):
    with pytest.raises(UnsafeArchive):
        safe_extract(packed(tmp_path, ("mod/mod.tp2", b"x"), (name, b"y")), str(tmp_path / "out"))
    assert os.listdir(tmp_path / "out") == []


@needs_bsdtar
@pytest.mark.parametrize("target, inside", [("/etc/passwd", False), ("../../x", False), ("../mod/a.tp2", True)])
def test_a_link_is_looked_at_before(tmp_path, no_7zip, target, inside):
    archive = packed(tmp_path, ("mod/a.tp2", b"x"), ("mod/link", None, target))
    if inside:
        archives._preflight_external(archive)
        return
    with pytest.raises(UnsafeArchive, match="link"):
        safe_extract(archive, str(tmp_path / "out"))
    assert os.listdir(tmp_path / "out") == []


# "My mod/citt\u00e0 \u00e8.tp2", "My mod/\u30e2\u30c3\u30c9.txt", "My mod/a#b=c.txt", a byte each. Made
# on Linux: Windows' tar.exe reads such names and cannot be told to write them
NAMED = (
    "N3q8ryccAAPTeDO+lgAAAAAAAAAiAAAAAAAAAMkVnUYAPGg9/////+AAAAAAAIEzB64PzpwGxQkqrtViZNtPpJt6"
    "1ji0cfD5ut3axF08iaz6tf/K0jFZe8ih5DyEGGCPIGqs8mTjNiICGumqGKg9WYFDIDK/zu3KjNilrk98PndzjdUa"
    "WXCJwHNwUOgsyO5F0sk/CnNFsopAJJsZX4bziUyMLOCw7Mr5sJ2QclLztZRD/9OvqAAXBgwBCYCKAAcLAQABIwMB"
    "AQVdAACAAAyAyQoB3lmJLAAA")


@needs_bsdtar
def test_names_in_any_script_and_with_spaces_are_no_reason_to_refuse(tmp_path, no_7zip, monkeypatch):
    """bsdtar writes them in escapes; and reads them only in a UTF-8 locale."""
    monkeypatch.setenv("LC_ALL", "C")
    archive = tmp_path / "m.7z"
    archive.write_bytes(base64.b64decode(NAMED))
    archives._preflight_external(str(archive))
    if os.name != "nt":                     # whether its tar.exe can list them is not known
        monkeypatch.setattr(archives, "MAX_TOTAL_BYTES", 2)
        with pytest.raises(UnsafeArchive, match="exceeds"):             # they were counted
            archives._preflight_external(str(archive))


@needs_bsdtar
def test_a_damaged_one_is_not_called_unsafe(tmp_path, no_7zip):
    whole = packed(tmp_path, ("mod/mod.tp2", os.urandom(5000)))
    with open(whole, "r+b") as fh:
        fh.truncate(2000)
    archives._preflight_external(whole)                 # the unpackers say what it is


# ------------------------------------------------------------ what it writes
def listing(monkeypatch, sizes, names=b"mod/mod.tp2\n", code=0):
    """The two lists as a program of ours writes them; returns what was killed."""
    killed = []

    class Program:
        returncode = None

        def __init__(self, args, **_kwargs):
            self.stdout = io.BytesIO(names if "-tf" in args else sizes)

        def kill(self):
            killed.append(True)

        def wait(self, timeout=None):
            self.returncode = code

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            self.wait()
    monkeypatch.setattr(archives.childenv, "popen", Program)
    monkeypatch.setattr(archives, "find_tool", lambda name: "/bsdtar" if name == "bsdtar" else None)
    return killed


def test_the_names_are_looked_at_though_the_sizes_could_not_be(monkeypatch):
    """Each list by itself: macOS' CI job went on past such a name."""
    listing(monkeypatch, b"", names=b"mod/../../evil.txt\n")
    with pytest.raises(UnsafeArchive, match="escapes"):
        archives._preflight_external("m.7z")


def test_a_list_without_end_is_not_read_to_its_end(monkeypatch):
    monkeypatch.setattr(archives, "MAX_ENTRIES", 10)
    killed = listing(monkeypatch, b"#mtree\n" + b"./a type=file size=1\n" * 10_000)
    with pytest.raises(UnsafeArchive, match="limit 10"):
        archives._preflight_external("m.7z")
    assert killed
    listing(monkeypatch, b"#mtree\n./" + b"a" * 200_000 + b" type=file size=1\n")
    with pytest.raises(UnsafeArchive, match="name too long"):
        archives._preflight_external("m.7z")


@pytest.mark.parametrize("line", [b"./dev type=char", b"./pipe type=fifo"])
def test_a_special_file_is_refused(monkeypatch, line):
    listing(monkeypatch, b"#mtree\n" + line + b"\n")
    with pytest.raises(UnsafeArchive, match="special file"):
        archives._preflight_external("m.7z")


@pytest.mark.parametrize("sizes, code", [
    (b"", 0), (b"#mtree\n", 0), (b"#mtree\n./a type=file size=1\n", 1), (b"#mtree\n./a size=x\n", 0),
    (b"#mtree\n. type=dir\n./\\303\\240\\040b type=file size=1\n", 0)])
def test_what_cannot_be_listed_is_not_refused_for_that(monkeypatch, sizes, code):
    """As before: what no program lists is unpacked, and looked at after."""
    listing(monkeypatch, sizes, code=code)
    archives._preflight_external("m.7z")


@pytest.mark.parametrize("name", [b"../x", b"..\\\\..\\\\x.dll", b"C:\\\\Windows\\\\x.dll", b"/x"])
def test_the_names_are_read_as_they_are_in_the_archive(monkeypatch, name):
    listing(monkeypatch, b"#mtree\n./x type=file size=1\n", names=b"mod/a.tp2\n" + name + b"\n")
    with pytest.raises(UnsafeArchive):
        archives._preflight_external("m.7z")


@pytest.mark.parametrize("link", [b"C:\\134Windows\\134x", b"/etc", b"..\\134..\\134x"])
def test_a_link_written_as_windows_does_is_looked_at_too(monkeypatch, link):
    listing(monkeypatch, b"#mtree\n./mod/l type=link link=" + link + b"\n")
    with pytest.raises(UnsafeArchive, match="link"):
        archives._preflight_external("m.7z")


def test_a_list_cut_short_is_asked_again_in_the_players_locale(monkeypatch):
    """Half a list says nothing of the rest."""
    asked = []
    monkeypatch.setattr(archives, "_LOCALES", ("C.UTF-8", ""))
    monkeypatch.setattr(archives, "MAX_TOTAL_BYTES", 100)

    class Program:
        def __init__(self, _args, env, **_kwargs):
            asked.append(env.get("LC_ALL"))
            first = len(asked) == 1
            self.returncode = 1 if first else 0
            self.stdout = io.BytesIO(b"#mtree\n./a type=file size=" + (b"1\n" if first else b"999\n"))

        def kill(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            pass
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.setattr(archives.childenv, "popen", Program)
    monkeypatch.setattr(archives, "find_tool", lambda name: "/bsdtar" if name == "bsdtar" else None)
    with pytest.raises(UnsafeArchive, match="exceeds"):
        archives._preflight_external("m.7z")
    assert asked == ["C.UTF-8", None]


def test_the_escapes_of_a_name_are_undone():
    assert archives._unescaped(rb"./My\040mod/citt\303\240\134x\nb\\c") == "./My mod/citt\u00e0\\x\nb\\c"
