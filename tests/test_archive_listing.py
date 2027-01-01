"""
Archives only an external program reads, held to the zip rules before anything
is written, also where 7-Zip is not installed (audit of 2026-12-31): libarchive's
bsdtar lists them too - Windows' own tar.exe, macOS' tar.
"""
import base64
import io
import os
import subprocess
import sys
import tarfile
import threading
import time
import zipfile

import pytest

from iemod_fetch import archives
from iemod_fetch.archives import safe_extract
from iemod_fetch.errors import Cancelled, ExtractionError, UnsafeArchive
from iemod_fetch.install import install_from_archive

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


def nothing_left(tmp_path):
    """Neither in the destination nor in a folder beside it."""
    return os.listdir(tmp_path / "out") == [] and not list(tmp_path.glob(".unpack-*"))


@needs_bsdtar
@pytest.mark.parametrize("members", [
    [("mod/big.bif", bytes(30_000_000))],
    [("mod/big.bif", bytes(30_000_000)), ("mod/big.bif", b"x")]], ids=["plain", "the name used twice"])
def test_a_bomb_is_stopped_and_nothing_is_left(tmp_path, monkeypatch, no_7zip, members):
    """4.5 KB that unpack to 30 MB, the limit at 10."""
    monkeypatch.setattr(archives, "MAX_TOTAL_BYTES", 10_000_000)
    monkeypatch.setattr(archives, "_LOOK_EVERY", 0.001)
    bomb = packed(tmp_path, ("mod/mod.tp2", b"x"), *members)
    assert os.path.getsize(bomb) < 10_000
    out = tmp_path / "out"
    try:
        safe_extract(bomb, str(out))
    except UnsafeArchive as exc:
        assert "exceeds" in str(exc) and nothing_left(tmp_path)
    else:       # the second of a name takes the first's place: whole before a look, or not
        assert len(members) == 2 and (out / "mod" / "big.bif").read_bytes() == b"x"


@pytest.mark.skipif(not archives.find_tool("unar"), reason="no unar here")
def test_a_bomb_that_unar_opens_is_stopped_too(tmp_path, monkeypatch):
    """Nothing lists it: only what is written says what it is."""
    if not BSDTAR:
        pytest.skip("no bsdtar to make it")
    bomb = packed(tmp_path, ("mod/mod.tp2", b"x"), ("mod/big.bif", bytes(30_000_000)))
    real = archives.find_tool
    monkeypatch.setattr(archives, "find_tool", lambda name: real(name) if name == "unar" else None)
    monkeypatch.setattr(archives, "MAX_TOTAL_BYTES", 10_000_000)
    with pytest.raises(UnsafeArchive, match="exceeds"):
        safe_extract(bomb, str(tmp_path / "out"))
    assert nothing_left(tmp_path)


# ------------------------------------------------ what is written, while it is
SLOW = """
import os, sys, time
os.makedirs(os.path.join(sys.argv[1], "mod"))
how, end = sys.argv[2], time.monotonic() + 30
with open(os.path.join(sys.argv[1], "mod", "big.bif"), "wb") as fh:
    n = 0
    while time.monotonic() < end:
        n += 1
        if how == "one file":
            fh.write(bytes(100_000)); fh.flush()
        elif how == "many":
            open(os.path.join(sys.argv[1], "mod", str(n)), "w").close()
        time.sleep(0.01)
"""


def unpacker(monkeypatch, *args, tools=("bsdtar",)):
    """A program of ours in the place of each unpacker; which were started."""
    started = []
    monkeypatch.setattr(archives, "find_tool", lambda name: sys.executable if name in tools else None)
    monkeypatch.setattr(archives, "_names_by_bsdtar", lambda *_a: None)
    monkeypatch.setattr(archives, "_seven_zip_listing", lambda _path: None)
    monkeypatch.setattr(archives, "_COMMANDS", {
        name: lambda _path, out, name=name: started.append(name) or ["-c", *args[:1], out, *args[1:]]
        for name in tools})
    return started


@pytest.fixture
def seven(tmp_path):
    path = tmp_path / "m.7z"
    path.write_bytes(b"7z\xbc\xaf\x27\x1c" + bytes(600))
    return str(path)


@pytest.mark.parametrize("how, limit, said", [("one file", ("MAX_TOTAL_BYTES", 1_000_000), "exceeds"),
                                              ("many", ("MAX_ENTRIES", 20), "more entries")])
def test_an_unpacker_is_stopped_while_it_writes(tmp_path, monkeypatch, seven, how, limit, said):
    """One file that grows is seen before it is closed; no other tool is tried."""
    monkeypatch.setattr(archives, *limit)
    monkeypatch.setattr(archives, "_LOOK_EVERY", 0.02)
    started = unpacker(monkeypatch, SLOW, how, tools=("bsdtar", "unar"))
    children = []
    real = archives.childenv.popen
    monkeypatch.setattr(archives.childenv, "popen", lambda *a, **k: children.append(real(*a, **k)) or children[-1])
    began = time.monotonic()
    with pytest.raises(UnsafeArchive, match=said):
        safe_extract(seven, str(tmp_path / "out"))
    assert time.monotonic() - began < 15 and started == ["bsdtar"]
    assert children[0].returncode not in (None, 0) and nothing_left(tmp_path)


def test_many_files_do_not_buy_time_for_a_large_one(tmp_path, monkeypatch):
    """A look at 99,000 files took 0.3 s and the next came 3 s later: 9 GiB of
    zeros after them were stopped at 3.1 (review of #235)."""
    waits, real = [], archives._over_the_limits
    clock = [0.0]

    def slow(folder):
        clock[0] += 5.0                                 # a look takes that long
        real(folder)

    class Program:
        returncode = 0

        def __init__(self, *_args, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            pass

        def poll(self):
            return 0 if len(waits) == 3 else None

        def wait(self, timeout):
            waits.append(timeout)

        def kill(self):
            pass
    monkeypatch.setattr(archives, "_over_the_limits", slow)
    monkeypatch.setattr(archives.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(archives.childenv, "popen", Program)
    archives._watched(["x"], str(tmp_path))
    assert waits == [1.0] * 3


def test_a_link_to_a_folder_elsewhere_is_not_what_was_written(tmp_path, monkeypatch):
    """Its files are the player's: neither counted nor weighed."""
    away = tmp_path / "away"
    away.mkdir()
    for n in range(30):
        (away / f"{n}.bif").write_bytes(bytes(100_000))
    try:
        (tmp_path / "may").symlink_to(away, target_is_directory=True)
    except OSError:
        pytest.skip("no right to make a link here")
    monkeypatch.setattr(archives, "MAX_ENTRIES", 5)
    monkeypatch.setattr(archives, "MAX_TOTAL_BYTES", 1_000_000)
    work = tmp_path / "work"
    work.mkdir()
    script = "import os, sys; os.symlink(sys.argv[2], os.path.join(sys.argv[1], 'link'), True)"
    status, _said = archives._watched([sys.executable, "-c", script, str(work), str(away)], str(work))
    assert status == 0 and archives._written(str(work))[0] == 1
    assert archives._written(str(work))[1] < 1000        # the link itself


def test_a_link_seen_while_it_is_made_is_not_followed(tmp_path, monkeypatch):
    """Windows makes a folder, then makes it a link: seen as a folder, it was read as
    the link it had become (main's tests on Windows, 2026-12-31)."""
    away, work = tmp_path / "away", tmp_path / "work"
    away.mkdir()
    (work / "link").mkdir(parents=True)
    for n in range(30):
        (away / f"{n}.bif").write_bytes(bytes(1000))
    real = os.scandir

    def scandir(path):
        if str(path) == str(work / "link") and not os.path.islink(path):
            os.rmdir(path)
            try:
                os.symlink(away, path, target_is_directory=True)
            except OSError:
                pytest.skip("no right to make a link here")
        return real(path)
    (work / "real").mkdir()
    for n in range(3):
        (work / "real" / str(n)).write_bytes(bytes(10))
    monkeypatch.setattr(archives.os, "scandir", scandir)
    assert archives._written(str(work)) == (5, 30)          # both, and what is in the real one


@pytest.mark.skipif(os.name != "nt", reason="junctions are Windows'")
def test_a_junction_to_a_folder_elsewhere_is_not_either(tmp_path):
    import _winapi
    away, work = tmp_path / "away", tmp_path / "work"
    away.mkdir()
    work.mkdir()
    (away / "big.bif").write_bytes(bytes(100_000))
    _winapi.CreateJunction(str(away), str(work / "link"))
    count, total = archives._written(str(work))
    assert count == 1 and total < 100_000


def test_exactly_the_limits_are_no_bomb(tmp_path, monkeypatch, seven):
    """And one more of either is, though it was all written between two looks."""
    write = "import os,sys\nfor n in range(4): open(os.path.join(sys.argv[1], str(n)), 'wb').write(b'12345')\n"
    unpacker(monkeypatch, write)
    monkeypatch.setattr(archives, "MAX_ENTRIES", 4)
    monkeypatch.setattr(archives, "MAX_TOTAL_BYTES", 20)
    safe_extract(seven, str(tmp_path / "out"))
    assert len(os.listdir(tmp_path / "out")) == 4
    for limit, less in (("MAX_ENTRIES", 3), ("MAX_TOTAL_BYTES", 19)):
        with monkeypatch.context() as patched:
            patched.setattr(archives, limit, less)
            with pytest.raises(UnsafeArchive):
                safe_extract(seven, str(tmp_path / f"out {limit}"))


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no pipes in a folder here")
def test_a_pipe_among_the_files_is_refused(tmp_path, monkeypatch, seven):
    """Whoever reads it would wait for ever."""
    unpacker(monkeypatch, "import os, sys; os.mkfifo(os.path.join(sys.argv[1], 'mod.tp2'))")
    with pytest.raises(UnsafeArchive, match="special file"):
        safe_extract(seven, str(tmp_path / "out"))
    assert nothing_left(tmp_path)


def test_an_unpacker_that_never_ends_is_left_for_the_next(tmp_path, monkeypatch, seven):
    monkeypatch.setattr(archives, "_TOOL_TIMEOUT", 0.3)
    started = unpacker(monkeypatch, "import time; time.sleep(30)", tools=("bsdtar", "unar"))
    with pytest.raises(ExtractionError, match="timed out"):
        safe_extract(seven, str(tmp_path / "out"))
    assert started == ["bsdtar", "unar"] and nothing_left(tmp_path)


# ----------------------------------------------------------------- the names
@needs_bsdtar
def test_too_many_entries_are_refused_by_their_list(tmp_path, monkeypatch, no_7zip):
    nine = packed(tmp_path, *((f"mod/{n}.txt", b"x") for n in range(9)))
    monkeypatch.setattr(archives, "MAX_ENTRIES", 9)
    archives._preflight_external(nine)
    monkeypatch.setattr(archives, "MAX_ENTRIES", 8)
    with pytest.raises(UnsafeArchive, match="limit 8"):
        archives._preflight_external(nine)


@needs_bsdtar
@pytest.mark.parametrize("name", ["../evil.txt", "mod/../../evil.txt", "/evil.txt"])
def test_a_name_that_leaves_the_root_is_refused(tmp_path, no_7zip, name):
    with pytest.raises(UnsafeArchive):
        safe_extract(packed(tmp_path, ("mod/mod.tp2", b"x"), (name, b"y")), str(tmp_path / "out"))
    assert os.listdir(tmp_path / "out") == []


@needs_bsdtar
@pytest.mark.parametrize("target, inside", [("/etc/passwd", False), ("../../x", False), ("a.tp2", True)])
def test_a_link_out_of_the_root_is_not_let_through(tmp_path, no_7zip, target, inside):
    """After it is unpacked, as before: bsdtar writes nothing through one."""
    archive = packed(tmp_path, ("mod/a.tp2", b"x"), ("mod/link", None, target))
    if inside and os.name != "nt":                      # Windows asks a right for links
        safe_extract(archive, str(tmp_path / "out"))
        assert (tmp_path / "out" / "mod" / "link").read_bytes() == b"x"
    elif not inside:
        with pytest.raises((UnsafeArchive, ExtractionError)):
            safe_extract(archive, str(tmp_path / "out"))
        assert nothing_left(tmp_path)


# "My mod/citt\u00e0 \u00e8.tp2", "My mod/\u30e2\u30c3\u30c9.txt", "My mod/a#b=c.txt", a byte each. Made
# on Linux: Windows' tar.exe reads such names and cannot be told to write them
NAMED = (
    "N3q8ryccAAPTeDO+lgAAAAAAAAAiAAAAAAAAAMkVnUYAPGg9/////+AAAAAAAIEzB64PzpwGxQkqrtViZNtPpJt6"
    "1ji0cfD5ut3axF08iaz6tf/K0jFZe8ih5DyEGGCPIGqs8mTjNiICGumqGKg9WYFDIDK/zu3KjNilrk98PndzjdUa"
    "WXCJwHNwUOgsyO5F0sk/CnNFsopAJJsZX4bziUyMLOCw7Mr5sJ2QclLztZRD/9OvqAAXBgwBCYCKAAcLAQABIwMB"
    "AQVdAACAAAyAyQoB3lmJLAAA")


@needs_bsdtar
def test_names_in_any_script_and_with_spaces_are_no_reason_to_refuse(tmp_path, no_7zip, monkeypatch, capsys):
    """bsdtar writes them in escapes; and reads them only in a UTF-8 locale."""
    monkeypatch.setenv("LC_ALL", "C")
    archive = tmp_path / "m.7z"
    archive.write_bytes(base64.b64decode(NAMED))
    archives._preflight_external(str(archive))
    if os.name != "nt":
        monkeypatch.setattr(archives, "MAX_ENTRIES", 2)
        with pytest.raises(UnsafeArchive, match="limit 2"):             # they were counted
            archives._preflight_external(str(archive))
        return
    done = [subprocess.run([BSDTAR, *args], cwd=tmp_path, capture_output=True, check=False)
            for args in (["-tf", "m.7z"], ["-xf", "m.7z"])]
    with capsys.disabled():                 # what Windows' own does, for the record (ADR-0047)
        print(f"\ntar.exe on names out of the code page: list {done[0].returncode} {done[0].stdout!r}, "
              f"extract {done[1].returncode} {os.listdir(tmp_path)}")


@needs_bsdtar
def test_a_damaged_one_is_not_called_unsafe(tmp_path, no_7zip):
    whole = packed(tmp_path, ("mod/mod.tp2", os.urandom(5000)))
    with open(whole, "r+b") as fh:
        fh.truncate(2000)
    archives._preflight_external(whole)                 # the unpackers say what it is


# ------------------------------------------------------------ what it writes
def listing(monkeypatch, *lists):
    """What a program of ours writes as each list: (its lines, its exit
    status). Returns the locales it was asked in, and what was killed."""
    asked, killed, left = [], [], list(lists)

    class Program:
        def __init__(self, _args, env, **_kwargs):
            asked.append(env.get("LC_ALL"))
            text, self.returncode = left.pop(0) if len(left) > 1 else left[0]
            self.stdout = io.BytesIO(text)

        def kill(self):
            killed.append(True)

        def wait(self, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            pass
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.setattr(archives, "_LOCALES", ("C.UTF-8", ""))
    monkeypatch.setattr(archives.childenv, "popen", Program)
    monkeypatch.setattr(archives, "find_tool", lambda name: "/bsdtar" if name == "bsdtar" else None)
    return asked, killed


def test_a_list_without_end_is_not_read_to_its_end(monkeypatch):
    monkeypatch.setattr(archives, "MAX_ENTRIES", 10)
    _asked, killed = listing(monkeypatch, (b"a\n" * 10_000, 0))
    with pytest.raises(UnsafeArchive, match="limit 10") as _kept:       # and its frames with it
        archives._preflight_external("m.7z")
    assert killed
    listing(monkeypatch, (b"a" * 200_000 + b"\n", 0))
    with pytest.raises(UnsafeArchive, match="name too long"):
        archives._preflight_external("m.7z")


def test_a_list_cut_short_is_asked_again_in_the_players_locale(monkeypatch):
    """Half a list says nothing of the rest."""
    asked, _killed = listing(monkeypatch, (b"a\n", 1), (b"a\n../x\n", 0))
    with pytest.raises(UnsafeArchive):
        archives._preflight_external("m.7z")
    assert asked == ["C.UTF-8", None]
    listing(monkeypatch, (b"a\n", -11))                  # and where neither ends well
    archives._preflight_external("m.7z")


@pytest.mark.parametrize("script", ["import time; time.sleep(30)",
                                    "import os, time; os.close(1); time.sleep(30)"])
def test_a_list_that_takes_too_long_is_a_refusal(monkeypatch, script):
    """Not one more try, and not an archive nobody could list."""
    monkeypatch.setattr(archives, "_LIST_TIMEOUT", 0.5)
    began = time.monotonic()
    with pytest.raises(UnsafeArchive, match="took more than"):
        list(archives._lines(sys.executable, ["-c", script], ""))
    assert time.monotonic() - began < 10


@pytest.mark.parametrize("name", [b"../x", b"..\\\\..\\\\x.dll", b"C:\\\\Windows\\\\x.dll", b"/x",
                                  b"mod/../../x"])
def test_the_names_are_read_as_they_are_in_the_archive(monkeypatch, name):
    listing(monkeypatch, (b"mod/a.tp2\n" + name + b"\n", 0))
    with pytest.raises(UnsafeArchive):
        archives._preflight_external("m.7z")


def test_the_root_itself_is_no_bad_name(monkeypatch):
    listing(monkeypatch, (b".\n./\n./mod/\n/\n./mod/a.tp2\n", 0))
    archives._preflight_external("m.7z")


def test_the_escapes_of_a_name_are_undone():
    assert archives._unescaped(rb"./My\040mod/citt\303\240\134x\nb\\c") == "./My mod/citt\u00e0\\x\nb\\c"


# ---------------------------------------------------------------- cancelled, and links
def test_a_file_with_many_names_is_weighed_once(tmp_path):
    """Hard links, in a RAR or 7z: ten names of one file are not ten files on the disk."""
    (tmp_path / "a").write_bytes(bytes(1000))
    try:
        for n in range(9):
            os.link(tmp_path / "a", tmp_path / str(n))
    except OSError:
        pytest.skip("no hard links here")
    (tmp_path / "other").write_bytes(bytes(1000))
    assert archives._written(str(tmp_path)) == (11, 2000)


def big(path, kind, size=300_000_000):
    """An archive of one large member: between two of them is not soon enough."""
    if kind == "zip":
        with zipfile.ZipFile(path, "w") as zf, zf.open("m/big.bif", "w", force_zip64=True) as out:
            for _ in range(size // 1_000_000):
                out.write(bytes(1_000_000))
        return
    info = tarfile.TarInfo("m/big.bif")
    info.size = size
    with tarfile.open(path, "w") as tf, open(path + ".raw", "wb") as raw:
        raw.truncate(size)
        raw.close()
        with open(path + ".raw", "rb") as zeros:
            tf.addfile(info, zeros)


@pytest.mark.parametrize("kind", ["zip", "tar"])
def test_cancel_is_heeded_inside_one_large_member(tmp_path, monkeypatch, kind):
    path, cancel, reads = str(tmp_path / f"m.{kind}"), threading.Event(), []
    big(path, kind)
    real = archives._go_on

    def counted(event):
        reads.append(1)
        if (tmp_path / "out" / "m" / "big.bif").exists():      # it is being written
            cancel.set()
        real(event)
    monkeypatch.setattr(archives, "_go_on", counted)
    with pytest.raises(Cancelled):
        safe_extract(path, str(tmp_path / "out"), cancel=cancel)
    assert reads and os.path.getsize(tmp_path / "out" / "m" / "big.bif") < 100_000_000


def test_cancel_stops_an_unpacker_and_leaves_nothing(tmp_path, monkeypatch, seven):
    monkeypatch.setattr(archives, "_LOOK_EVERY", 0.02)
    started = unpacker(monkeypatch, SLOW, "one file", tools=("bsdtar", "unar"))
    cancel, children, real = threading.Event(), [], archives.childenv.popen
    monkeypatch.setattr(archives.childenv, "popen", lambda *a, **k: children.append(real(*a, **k)) or children[-1])
    threading.Timer(0.5, cancel.set).start()
    began = time.monotonic()
    with pytest.raises(Cancelled):
        install_from_archive(seven, str(tmp_path / "Mods"), "m", cancel=cancel)
    assert time.monotonic() - began < 10 and started == ["bsdtar"]          # and no other is tried
    assert children[0].returncode not in (None, 0)
    assert os.listdir(tmp_path / "Mods") == []


@pytest.mark.parametrize("kind", [tarfile.LNKTYPE, tarfile.SYMTYPE])
@pytest.mark.parametrize("links", [True, False])
def test_a_tars_links_are_weighed_where_the_disk_has_none(tmp_path, monkeypatch, kind, links):
    """exFAT, or Windows for a symbolic one: tarfile then copies the file for each link,
    and a small tar of many filled the disk (review of #265)."""
    def none(*_args, **_kw):
        raise OSError("no links on this disk")
    if not links:
        monkeypatch.setattr(os, "link", none)
        monkeypatch.setattr(os, "symlink", none)
    monkeypatch.setattr(archives, "MAX_TOTAL_BYTES", 5000)
    path = tmp_path / "m.tar"
    with tarfile.open(path, "w") as tf:
        info = tarfile.TarInfo("m/big.bif")
        info.size = 1000
        tf.addfile(info, io.BytesIO(bytes(1000)))
        for n in range(20):
            info = tarfile.TarInfo(f"m/{n}.bif")
            info.type, info.linkname = kind, "m/big.bif" if kind == tarfile.LNKTYPE else "big.bif"
            tf.addfile(info)
    if links:
        try:
            os.symlink("x", tmp_path / "x")
            os.link(path, tmp_path / "y")
        except OSError:
            pytest.skip("no links here")
        safe_extract(str(path), str(tmp_path / "out"))
        assert len(os.listdir(tmp_path / "out" / "m")) == 21
        return
    with pytest.raises(UnsafeArchive, match="exceeds"):
        safe_extract(str(path), str(tmp_path / "out"))
    assert len(os.listdir(tmp_path / "out" / "m")) <= 6              # stopped there, not at the end


def test_links_that_lead_to_each_other_are_refused_where_the_disk_has_none(tmp_path, monkeypatch):
    def none(*_args, **_kw):
        raise OSError("no links on this disk")
    monkeypatch.setattr(os, "symlink", none)
    path = tmp_path / "m.tar"
    with tarfile.open(path, "w") as tf:
        for name, to in (("a", "b"), ("b", "a")):
            info = tarfile.TarInfo(name)
            info.type, info.linkname = tarfile.SYMTYPE, to
            tf.addfile(info)
    with pytest.raises(UnsafeArchive, match="each other"):
        safe_extract(str(path), str(tmp_path / "out"))


@pytest.mark.parametrize("to", ["not there", "after", "itself"])
def test_a_hard_link_to_nothing_is_a_damaged_archive(tmp_path, to):
    path = tmp_path / "m.tar"
    with tarfile.open(path, "w") as tf:
        info = tarfile.TarInfo("itself")
        info.type, info.linkname = tarfile.LNKTYPE, to
        tf.addfile(info)
        tf.addfile(tarfile.TarInfo("after"))
    with pytest.raises(ExtractionError, match="damaged"):
        safe_extract(str(path), str(tmp_path / "out"))


def test_cancel_is_heeded_between_a_tars_links(tmp_path):
    """They read nothing of the archive, and thousands of copies took seconds (review of #270)."""
    cancel, out = threading.Event(), tmp_path / "out"
    out.mkdir()
    members = [tarfile.TarInfo(str(n)) for n in range(5)]
    given = archives._copies_weighed(members, str(out), 0, cancel)
    assert next(given) is members[0]
    cancel.set()
    with pytest.raises(Cancelled):
        next(given)
