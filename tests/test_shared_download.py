"""
One archive for the mods that share it, and another system's direct link last
(ADR-0084): a player's run fetched EET's 205 MB twice, for EET and EET_end.
"""
import contextlib
import io
import json
import os
import sys
import threading
import zipfile

import pytest

from iemod_fetch import api, runner
from iemod_fetch.errors import Cancelled
from iemod_fetch.manifest import ModSource
from iemod_fetch.resolvers import LandingPageResolver, for_another_system
from test_discovery_end_to_end import DiscoveryStub, make, run

ASSET = "https://github.com/o/EET/releases/download/v1/EET.zip"


def zip_of(*folders):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for folder in folders:
            zf.writestr(f"{folder}/{folder}.tp2", "BACKUP ~x~")
    return buf.getvalue()


RELEASE = {"tag_name": "v1", "assets": [{"name": "EET.zip", "browser_download_url": ASSET}]}
ARGS = ["-w", "WeiDU.log", "-t", "Mods", "-c", "lcc.json", "--no-discovery",
        "--json-report", "r.json"]


def catalogue(tmp_path, *entries):
    (tmp_path / "lcc.json").write_text(json.dumps({"mods": [
        {"tp2": tp2, "name": tp2, "urls": urls} for tp2, urls in entries]}))


def records(tmp_path):
    return {r["folder"].lower(): r
            for r in json.loads((tmp_path / "r.json").read_text())["records"]}


def test_two_mods_of_one_release_download_it_once(tmp_path, monkeypatch):
    stub = DiscoveryStub({}, {"o/EET": RELEASE}, {ASSET: zip_of("EET", "EET_end")})
    make(tmp_path, monkeypatch, stub,
         "~EET\\EET.tp2~ #0 #0 // x\n~EET_end\\EET_end.tp2~ #0 #0 // y\n",
         {"mods": [{"tp2": "other", "name": "other", "url": "https://x.example/o.zip"}]})
    catalogue(tmp_path, ("EET", ["https://github.com/o/EET"]),
              ("EET_end", ["https://github.com/o/EET"]))
    code, out = run(ARGS)
    assert code == 0, out
    assert stub.downloaded == [ASSET]
    assert {r["status"] for r in records(tmp_path).values()} <= {"ok", "skipped"}
    assert (tmp_path / "Mods" / "EET_end" / "EET_end.tp2").exists()
    assert not (tmp_path / "Mods" / ".staging").exists()         # nothing kept


@pytest.mark.skipif(sys.platform == "win32", reason="the link is this system's own there")
@pytest.mark.parametrize("name", ["m_WIN.zip"])
def test_another_systems_direct_link_waits_for_the_others(tmp_path, monkeypatch, name):
    windows = f"https://x.example/{name}"
    stub = DiscoveryStub({}, {"o/m": {"tag_name": "v1", "assets": [
        {"name": "m.zip", "browser_download_url": ASSET}]}},
        {ASSET: zip_of("m"), windows: zip_of("m")})
    make(tmp_path, monkeypatch, stub, "~m\\m.tp2~ #0 #0 // x\n",
         {"mods": [{"tp2": "other", "name": "other", "url": "https://x.example/o.zip"}]})
    catalogue(tmp_path, ("m", [windows, "https://github.com/o/m"]))
    code, out = run(ARGS)
    assert code == 0, out
    assert stub.downloaded == [ASSET]


@pytest.mark.skipif(sys.platform == "win32", reason="the link is this system's own there")
def test_with_no_other_link_it_is_still_taken(tmp_path, monkeypatch):
    windows = "https://x.example/m_WIN.zip"
    stub = DiscoveryStub({}, {}, {windows: zip_of("m")})
    make(tmp_path, monkeypatch, stub, "~m\\m.tp2~ #0 #0 // x\n",
         {"mods": [{"tp2": "other", "name": "other", "url": "https://x.example/o.zip"}]})
    catalogue(tmp_path, ("m", [windows]))
    code, out = run(ARGS)
    assert code == 0, out
    assert stub.downloaded == [windows]


@pytest.mark.parametrize("stop", [KeyboardInterrupt, SystemExit])
def test_nothing_is_kept_when_the_run_is_broken_off(tmp_path, monkeypatch, stop):
    """Ctrl-C (or anything that ends the run) after the shared download: the
    205 MB must not stay in the mods folder."""
    stub = DiscoveryStub({}, {"o/EET": RELEASE}, {ASSET: zip_of("EET", "EET_end")})
    make(tmp_path, monkeypatch, stub,
         "~EET\\EET.tp2~ #0 #0 // x\n~EET_end\\EET_end.tp2~ #0 #0 // y\n",
         {"mods": [{"tp2": "other", "name": "other", "url": "https://x.example/o.zip"}]})
    catalogue(tmp_path, ("EET", ["https://github.com/o/EET"]),
              ("EET_end", ["https://github.com/o/EET"]))

    def broken(*args, **kwargs):
        raise stop

    monkeypatch.setattr(runner, "install_from_archive", broken)
    with contextlib.suppress(stop):
        run(ARGS)
    assert stub.downloaded == [ASSET]
    assert not list((tmp_path / "Mods").rglob("*.zip"))


def test_nothing_is_kept_after_a_cancel(tmp_path, monkeypatch):
    stub = DiscoveryStub({}, {"o/EET": RELEASE}, {ASSET: zip_of("EET", "EET_end")})
    make(tmp_path, monkeypatch, stub,
         "~EET\\EET.tp2~ #0 #0 // x\n~EET_end\\EET_end.tp2~ #0 #0 // y\n",
         {"mods": [{"tp2": "other", "name": "other", "url": "https://x.example/o.zip"}]})
    catalogue(tmp_path, ("EET", ["https://github.com/o/EET"]),
              ("EET_end", ["https://github.com/o/EET"]))
    real = runner.Runner._shared

    def then_cancel(self, *args, **kwargs):
        kept = real(self, *args, **kwargs)
        self.cancel.set()
        return kept

    monkeypatch.setattr(runner.Runner, "_shared", then_cancel)
    run(ARGS)
    assert not list((tmp_path / "Mods").rglob("*.zip"))


# ------------------------------------------------- review of #199
def two_releases(tmp_path, monkeypatch, urls, mods):
    """`mods`: (folder, address); `urls`: address -> archive bytes."""
    stub = DiscoveryStub({}, {}, urls)
    make(tmp_path, monkeypatch, stub,
         "".join(f"~{f}\\{f}.tp2~ #0 #0 // x\n" for f, _u in mods),
         {"mods": [{"tp2": "other", "name": "other", "url": "https://x.example/o.zip"}]})
    catalogue(tmp_path, *[(f, [u]) for f, u in mods])
    return stub


def test_two_archives_of_one_name_fetched_at_once_stay_apart(tmp_path, monkeypatch):
    """`mod.zip` from two places, downloading together: one path, mixed files."""
    one, two = "https://a.example/mod.zip", "https://b.example/mod.zip"
    stub = two_releases(tmp_path, monkeypatch, {one: zip_of("a", "b"), two: zip_of("c", "d")},
                        [("a", one), ("b", one), ("c", two), ("d", two)])
    both, paths = threading.Barrier(2, timeout=20), []
    real = stub.download

    def together(url, dest, **kwargs):
        paths.append(dest)
        both.wait()
        return real(url, dest, **kwargs)

    stub.download = together
    code, out = run(ARGS, ["--workers", "4"])
    assert code == 0, out
    assert len(set(paths)) == 2 and len(paths) == 2


def test_a_shared_archive_goes_when_its_last_mod_has_it(tmp_path, monkeypatch):
    one, two = "https://a.example/mod.zip", "https://b.example/mod.zip"
    stub = two_releases(tmp_path, monkeypatch, {one: zip_of("a", "b"), two: zip_of("c", "d")},
                        [("a", one), ("b", one), ("c", two), ("d", two)])
    real, seen = stub.download, []

    def look(url, dest, **kwargs):
        seen.append(len(list((tmp_path / "Mods" / ".staging").rglob("*-mod.zip")))
                    + len(list((tmp_path / "Mods" / ".staging").rglob("shared-*/*/*"))))
        return real(url, dest, **kwargs)

    stub.download = look
    code, out = run(ARGS, ["--workers", "1"])
    assert code == 0, out
    assert seen == [0, 0]


def test_the_repository_said_two_ways_is_one(tmp_path, monkeypatch):
    stub = DiscoveryStub({}, {"o/EET": RELEASE}, {ASSET: zip_of("EET", "EET_end")})
    make(tmp_path, monkeypatch, stub,
         "~EET\\EET.tp2~ #0 #0 // x\n~EET_end\\EET_end.tp2~ #0 #0 // y\n",
         {"mods": [{"tp2": "EET", "name": "EET", "github": "o/EET"},
                   {"tp2": "EET_end", "name": "EET_end", "url": "https://github.com/o/EET"}]})
    catalogue(tmp_path)
    code, out = run(ARGS)
    assert code == 0, out
    assert stub.downloaded == [ASSET]


def test_a_cancel_while_waiting_for_the_other_download_fetches_nothing(tmp_path):
    client = type("C", (), {"download": lambda *a, **k: pytest.fail("downloaded")})()
    run_ = runner.Runner.__new__(runner.Runner)
    run_.client, run_._lock, run_._url_locks, run_._kept = client, threading.Lock(), {}, {}
    run_.cancel = threading.Event()
    run_.cancel.set()
    run_._groups, run_._users = {"m": "k"}, {}
    run_.options = type("O", (), {"target_dir": str(tmp_path)})()
    candidate = type("Cd", (), {"url": "https://a.example/m.zip", "sha256": None})()
    with pytest.raises(Cancelled):
        run_._shared("m", candidate, "m.zip", {})


@pytest.mark.parametrize("name, other", [
    ("mac_and_cheese.zip", False), ("m.exe", True), ("Mod_WIN.zip", True), ("osx-EET-v15.0.zip", True),
])
def test_a_word_that_is_the_mods_own_is_no_system(name, other):
    assert for_another_system(f"https://x.example/{name}", "linux") is other


def test_a_pages_link_for_this_system_comes_before_another_systems():
    html = (b'<a href="/f/m_WIN.zip">download</a> <a href="/f/m.zip">download</a>')
    res = LandingPageResolver(None, platform="linux")._from_html(
        ModSource(key="m", name="m"), "https://x.example/p", html.decode())
    assert res.candidate.url == "https://x.example/f/m.zip"


# --------------------------------------------- review of the delta of #199
def test_an_archive_two_groups_use_stays_until_both_have_it(tmp_path):
    """Two sources' mods falling back to one address: the first group done
    removed the file the second was unpacking."""
    def download(url, dest, **_kwargs):
        with open(dest, "wb") as fh:
            fh.write(b"x")
        return type("R", (), {"sha256": "s"})()

    run_ = runner.Runner.__new__(runner.Runner)
    run_.client = type("C", (), {"download": staticmethod(download)})()
    run_._lock, run_._url_locks, run_._kept, run_._users = threading.Lock(), {}, {}, {}
    run_.cancel, run_._shared_dir = threading.Event(), ""
    run_._groups = {"p1": "p", "p2": "p", "q1": "q", "q2": "q"}
    run_._waiting = {"p": 2, "q": 2}
    run_.options = type("O", (), {"target_dir": str(tmp_path)})()
    x = type("Cd", (), {"url": "https://a.example/x.zip", "sha256": None})()
    run_._shared("p1", x, "x.zip", {})
    path, _result = run_._shared("q1", x, "x.zip", {})
    run_._done_with_shared("p1")
    run_._done_with_shared("p2")
    assert os.path.exists(path)
    run_._done_with_shared("q1")
    run_._done_with_shared("q2")
    assert not os.path.exists(path)


def test_one_broken_link_in_the_manifest_is_that_mods_failure(tmp_path, monkeypatch):
    stub = DiscoveryStub({}, {}, {"https://a.example/a.zip": zip_of("a")})
    make(tmp_path, monkeypatch, stub, "~a\\a.tp2~ #0 #0 // x\n~b\\b.tp2~ #0 #0 // y\n",
         {"mods": [{"tp2": "a", "name": "a", "url": "https://a.example/a.zip"},
                   {"tp2": "b", "name": "b", "url": "https://[bad/b.zip"}]})
    catalogue(tmp_path)
    code, out = run(ARGS)
    assert code == 1, out
    found = records(tmp_path)
    assert found["a"]["status"] == "ok" and found["b"]["status"] != "ok"


def test_a_broken_link_in_the_catalogue_does_not_close_the_mods_page(tmp_path):
    catalogue(tmp_path, ("a", ["https://[bad/x.zip", "https://a.example/a.zip"]))
    for game in ("EET", "BGEE"):
        mods = api.mod_choices(game, catalogues=[str(tmp_path / "lcc.json")],
                               data_dir=str(tmp_path / "data"))
        assert isinstance(mods, list)


@pytest.mark.skipif(sys.platform == "win32", reason="the link is this system's own there")
def test_on_a_forum_this_systems_file_comes_before_another_systems(tmp_path, monkeypatch):
    mine = "https://forums.example/uploads/m.zip"
    theirs = "https://forums.example/uploads/m_WIN.zip"
    stub = DiscoveryStub({}, {}, {mine: zip_of("m"), theirs: zip_of("m")})
    make(tmp_path, monkeypatch, stub, "~m\\m.tp2~ #0 #0 // x\n",
         {"mods": [{"tp2": "other", "name": "other", "url": "https://x.example/o.zip"}]})
    catalogue(tmp_path, ("m", [theirs, mine]))
    code, out = run(ARGS)
    assert code == 0, out
    assert stub.downloaded == [mine]


def test_an_old_runs_leftover_is_removed_and_a_fresh_one_left(tmp_path, monkeypatch):
    old, new = tmp_path / "Mods" / ".staging" / "shared-old", tmp_path / "Mods" / ".staging" / "shared-new"
    for folder in (old, new):
        folder.mkdir(parents=True)
        (folder / "m.zip").write_bytes(b"x")
    os.utime(old, (0, 0))
    stub = DiscoveryStub({}, {}, {"https://a.example/a.zip": zip_of("a")})
    make(tmp_path, monkeypatch, stub, "~a\\a.tp2~ #0 #0 // x\n",
         {"mods": [{"tp2": "a", "name": "a", "url": "https://a.example/a.zip"}]})
    catalogue(tmp_path)
    code, out = run(ARGS)
    assert code == 0, out
    assert not old.exists() and new.exists()
