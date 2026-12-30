"""
One archive for the mods that share it, and another system's direct link last
(ADR-0084): a player's run fetched EET's 205 MB twice, for EET and EET_end.
"""
import contextlib
import io
import json
import sys
import zipfile

import pytest

from iemod_fetch import runner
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
@pytest.mark.parametrize("name", ["m_WIN.zip", "m.exe"])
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
    assert not (tmp_path / "Mods" / ".staging" / "shared").exists()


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
    assert not (tmp_path / "Mods" / ".staging" / "shared").exists()
