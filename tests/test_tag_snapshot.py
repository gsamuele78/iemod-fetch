"""
A release with nothing to install and a tag that predates the mod (GUI-AUDIT M7
item 60). Measured on 2026-12-22: Spellhold-Studios/Improved-Asylum's only
release asset is an NSIS `.exe` (ignored without --allow-exe), and its tag
v1.0.1 is the "Initial commit", a README; the mod is on the default branch.
Otherwisely/BG2-Romance-Expanded's releases have no asset at all, and neither
the latest tag nor the default branch holds the mod (the folder was deleted).
"""
import io
import json
import zipfile

from iemod_fetch.errors import NetworkError
from test_discovery_end_to_end import DiscoveryStub, make, run, zip_bytes

REPO = "Spellhold-Studios/Improved-Asylum"
TAG_ZIP = f"https://api.github.com/repos/{REPO}/zipball/v1.0.1"
COMMIT = "eb4d43ef59b745dfb520c258340d7d654c4d5e10"
BRANCH_ZIP = f"https://api.github.com/repos/{REPO}/zipball/{COMMIT}"
EXE = f"https://github.com/{REPO}/releases/download/v1.0.1/ImpAsylumV101.exe"
WEIDU = "~impasylum\\SETUP-IMPASYLUM.TP2~ #0 #0 // Improved Asylum Mod\n"
ARGS = ["-w", "WeiDU.log", "-t", "Mods", "--no-discovery", "--json-report", "r.json"]


def readme_only():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("x-1234/README.md", "not yet")
    return buf.getvalue()


class Stub(DiscoveryStub):
    """GitHub as measured: a release with only an .exe, and a default branch."""

    def get_json(self, url):
        self.calls.append(url)
        if url.endswith(f"/repos/{REPO}/releases/latest"):
            return {"tag_name": "v1.0.1", "zipball_url": TAG_ZIP, "assets": [
                {"name": "ImpAsylumV101.exe", "browser_download_url": EXE}]}
        if url.endswith(f"/repos/{REPO}"):
            return {"default_branch": "master"}
        if url.endswith(f"/repos/{REPO}/commits/master"):
            return {"sha": COMMIT}
        raise NetworkError(f"404 {url}")


def setup(tmp_path, monkeypatch, blobs, **pin):
    stub = Stub(owners={}, releases={}, blobs=blobs)
    make(tmp_path, monkeypatch, stub, WEIDU,
         {"mods": [{"name": "Improved Asylum", "tp2": "impasylum", "github": REPO, **pin}]})
    return stub


def records(tmp_path):
    return json.loads((tmp_path / "r.json").read_text())


def test_a_tag_without_the_mod_falls_back_to_the_default_branch(tmp_path, monkeypatch):
    stub = setup(tmp_path, monkeypatch,
                 {TAG_ZIP: readme_only(), BRANCH_ZIP: zip_bytes("impasylum")})

    code, out = run(ARGS)

    assert code == 0, out
    assert (tmp_path / "Mods" / "impasylum" / "impasylum.tp2").exists()
    assert stub.downloaded == [TAG_ZIP, BRANCH_ZIP]
    assert any("default branch 'master'" in w for w in records(tmp_path)["warnings"])


def test_a_mod_on_no_branch_says_what_was_tried(tmp_path, monkeypatch):
    stub = setup(tmp_path, monkeypatch,
                 {TAG_ZIP: readme_only(), BRANCH_ZIP: readme_only()})

    code, out = run(ARGS)

    assert code == 1
    assert stub.downloaded == [TAG_ZIP, BRANCH_ZIP]
    assert not (tmp_path / "Mods" / "impasylum").exists()
    detail = records(tmp_path)["records"][0]["detail"]
    assert "default branch 'master'" in detail and "release v1.0.1" in detail


def test_a_pinned_entry_is_not_moved_to_a_branch(tmp_path, monkeypatch):
    for pin in ({"release_tag": "v1.0.1"}, {"sha256": "0" * 64}):
        stub = setup(tmp_path, monkeypatch, {TAG_ZIP: readme_only()}, **pin)
        stub.get_json = lambda url, s=stub: (
            {"tag_name": "v1.0.1", "zipball_url": TAG_ZIP, "assets": []}
            if "releases" in url else {"default_branch": "master"})

        code, out = run(ARGS)

        assert code == 1, out
        assert BRANCH_ZIP not in stub.downloaded


def test_the_pin_of_a_branch_fallback_can_be_fetched_again(tmp_path, monkeypatch):
    """The pin once said `release_tag: master`, which is no release: the next
    run got a 404. It names the commit's snapshot and its sha256."""
    class Versioned(Stub):
        pass
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("impasylum/impasylum.tp2", "BACKUP ~x~\nVERSION ~v101~\n")
    blobs = {TAG_ZIP: readme_only(), BRANCH_ZIP: buf.getvalue()}
    setup(tmp_path, monkeypatch, blobs)
    code, out = run(ARGS, ["--emit-pinned-manifest", "pinned.json"])
    assert code == 0, out
    [entry] = json.loads((tmp_path / "pinned.json").read_text())["mods"]
    assert "release_tag" not in entry and entry["github"] == REPO
    assert entry["url"] == BRANCH_ZIP and entry["sha256"]

    # run again from the pin alone, and again over the installed copy
    stub = Versioned(owners={}, releases={}, blobs=blobs)
    make(tmp_path, monkeypatch, stub, WEIDU, {"mods": [entry]})
    code, out = run(["-w", "WeiDU.log", "-t", "Again", "--no-discovery"])
    assert code == 0, out
    assert stub.downloaded == [BRANCH_ZIP]
    code, out = run(ARGS, ["--emit-pinned-manifest", "pinned2.json"])
    assert code == 0, out
    [again] = json.loads((tmp_path / "pinned2.json").read_text())["mods"]
    assert again["url"] == BRANCH_ZIP and "release_tag" not in again


def mod_zip(folder="impasylum"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{folder}/{folder}.tp2", "BACKUP ~x~\nVERSION ~v101~\n")
    return buf.getvalue()


def pinned_entry(tmp_path, name="pinned.json"):
    [entry] = json.loads((tmp_path / name).read_text())["mods"]
    return entry


def test_a_tagged_releases_snapshot_is_pinned_by_its_tag(tmp_path, monkeypatch):
    """The tag's own source holds the mod: github + release_tag + sha256, and
    the tag is the release's, not the tp2's VERSION."""
    stub = setup(tmp_path, monkeypatch, {TAG_ZIP: mod_zip()})
    code, out = run(ARGS, ["--emit-pinned-manifest", "pinned.json"])
    assert code == 0, out
    assert stub.downloaded == [TAG_ZIP]
    entry = pinned_entry(tmp_path)
    assert (entry["github"], entry["release_tag"]) == (REPO, "v1.0.1")
    assert entry["sha256"] and "url" not in entry


def test_a_branch_pin_keeps_the_repository_and_the_page(tmp_path, monkeypatch):
    """Pinning adds: the repository stays (trusted owners, the mod's link), and
    a page that is not the repository's is noted."""
    page = "https://www.example.org/improved-asylum"
    blobs = {TAG_ZIP: readme_only(), BRANCH_ZIP: mod_zip()}
    setup(tmp_path, monkeypatch, blobs, url=page)
    code, out = run(ARGS, ["--emit-pinned-manifest", "pinned.json"])
    assert code == 0, out
    entry = pinned_entry(tmp_path)
    assert entry["github"] == REPO and entry["url"] == BRANCH_ZIP
    assert page in entry["notes"] and "release_tag" not in entry

    stub = Stub(owners={}, releases={}, blobs=blobs)
    make(tmp_path, monkeypatch, stub, WEIDU, {"mods": [entry]})
    code, out = run(["-w", "WeiDU.log", "-t", "Again", "--no-discovery"])
    assert code == 0, out
    assert stub.downloaded == [BRANCH_ZIP]
    assert not stub.calls                 # the commit's snapshot, no API question


def test_a_branch_whose_commit_is_unknown_is_not_pinned(tmp_path, monkeypatch):
    """commits/{branch} refused (quota, 403): a pin of the moving branch would
    fail on its sha256 at the next push, so none is written."""
    moving = f"https://api.github.com/repos/{REPO}/zipball/master"

    class NoCommits(Stub):
        def get_json(self, url):
            if url.endswith("/commits/master"):
                raise NetworkError("403 rate limit")
            return super().get_json(url)

    stub = NoCommits(owners={}, releases={},
                     blobs={TAG_ZIP: readme_only(), moving: mod_zip()})
    make(tmp_path, monkeypatch, stub, WEIDU,
         {"mods": [{"name": "Improved Asylum", "tp2": "impasylum", "github": REPO}]})
    for name in ("pinned.json", "pinned2.json"):        # the second: already installed
        code, out = run(ARGS, ["--emit-pinned-manifest", name])
        assert code == 0, out
        entry = pinned_entry(tmp_path, name)
        assert not {"sha256", "release_tag", "url"} & set(entry)
        assert "could not resolve the commit of branch master" in entry["notes"]
    stub = NoCommits(owners={}, releases={},
                     blobs={TAG_ZIP: readme_only(), moving: mod_zip()})
    make(tmp_path, monkeypatch, stub, WEIDU,
         {"mods": [{"name": "Improved Asylum", "tp2": "impasylum", "github": REPO}]})
    code, out = run([*ARGS[:3], "Fresh", *ARGS[4:]])
    assert code == 0, out
    assert any("could not resolve the commit of branch master; not pinned" in w
               for w in records(tmp_path)["warnings"])
