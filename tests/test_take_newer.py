"""
A copy from elsewhere, a newer GitHub release: offered, and taken only when
asked (--take-newer; ADR-0039 amendment, ADR-0005).

Measured on 2026-10-23: with GitHub out of reach Ascension came from a Beamdog
thread as v1.5 BETA while krion64's daily scan names its release 2.1.0.
"""
import io
import sys
import json
import zipfile

import pytest

from test_discovery_end_to_end import WEIDU, CATALOGUE, DiscoveryStub, make, run

FORUM = "https://forums.beamdog.com/uploads/FileUpload/2c/93c3.zip"
ASSET = "https://github.com/Gibberlings3/EndlessBG1/releases/download/v2.0/m.zip"
RELEASE = {"Gibberlings3/EndlessBG1": {
    "tag": "v2.0", "release_date": "2026-05-18",
    "release_url": "https://github.com/Gibberlings3/EndlessBG1/releases/tag/v2.0"}}


def mod_zip(version, folder="EndlessBG1"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{folder}/{folder}.tp2", f"BACKUP ~x~\nVERSION ~{version}~\n")
    return buf.getvalue()


def setup(tmp_path, monkeypatch, stub, cache=RELEASE,
          repo="https://github.com/Gibberlings3/EndlessBG1"):
    make(tmp_path, monkeypatch, stub, WEIDU, CATALOGUE)
    (tmp_path / "lcc.json").write_text(json.dumps({"mods": [
        {"tp2": "EndlessBG1", "name": "Endless BG1", "urls": [FORUM, repo]}]}))
    (tmp_path / "vc.json").write_text(json.dumps(cache))


ARGS = ["-w", "WeiDU.log", "-t", "Mods", "-c", "lcc.json", "--releases", "vc.json",
        "--no-discovery", "--json-report", "r.json"]


def record(tmp_path):
    return json.loads((tmp_path / "r.json").read_text())["records"][0]


def installed_version(tmp_path):
    return (tmp_path / "Mods" / "EndlessBG1" / "EndlessBG1.tp2").read_text()


def test_a_newer_github_release_is_offered_not_taken(tmp_path, monkeypatch):
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("v1.5 BETA")})
    setup(tmp_path, monkeypatch, stub)

    code, out = run(ARGS)

    assert code == 0, out
    assert "v1.5 BETA" in installed_version(tmp_path)
    rec = record(tmp_path)
    assert rec["newer"]["version"] == "v2.0"
    assert rec["newer"]["installed"] == "v1.5 BETA"
    assert rec["newer"]["repo"] == "Gibberlings3/EndlessBG1"
    assert "--take-newer EndlessBG1" in out
    assert stub.downloaded == [FORUM]                  # nothing taken unasked


def test_take_newer_replaces_the_copy_and_keeps_the_old_one(tmp_path, monkeypatch):
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("v1.5 BETA")})
    setup(tmp_path, monkeypatch, stub)
    assert run(ARGS)[0] == 0

    # GitHub answers on the second run, the one the player asked for
    stub.releases = {"Gibberlings3/EndlessBG1": {"tag_name": "v2.0", "assets": [
        {"name": "m.zip", "browser_download_url": ASSET}]}}
    stub.blobs[ASSET] = mod_zip("v2.0")
    code, out = run([*ARGS, "--take-newer", "EndlessBG1"])

    assert code == 0, out
    assert "VERSION ~v2.0~" in installed_version(tmp_path)
    assert stub.downloaded == [FORUM, ASSET]
    rec = record(tmp_path)
    assert rec["status"] == "ok" and "as asked" in rec["detail"]
    assert "previous copy kept" in rec["detail"]
    assert not rec["newer"]


def test_take_newer_all_takes_what_was_offered(tmp_path, monkeypatch):
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("v1.5 BETA")})
    setup(tmp_path, monkeypatch, stub)
    assert run(ARGS)[0] == 0
    stub.releases = {"Gibberlings3/EndlessBG1": {"tag_name": "v2.0", "assets": [
        {"name": "m.zip", "browser_download_url": ASSET}]}}
    stub.blobs[ASSET] = mod_zip("v2.0")

    code, out = run([*ARGS, "--take-newer", "all"])

    assert code == 0, out
    assert "VERSION ~v2.0~" in installed_version(tmp_path)


def test_without_github_the_copy_on_disk_is_kept(tmp_path, monkeypatch):
    """Asked for, unreachable: nothing changes, and never the forum copy again."""
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("v1.5 BETA")})
    setup(tmp_path, monkeypatch, stub)
    assert run(ARGS)[0] == 0

    code, out = run([*ARGS, "--take-newer", "EndlessBG1", "--allow-manual"])

    assert code == 0, out
    assert "v1.5 BETA" in installed_version(tmp_path)
    assert stub.downloaded == [FORUM]
    rec = record(tmp_path)
    assert rec["status"] == "manual" and "copy on disk is kept" in rec["detail"]


def test_the_take_still_passes_the_tp2_check(tmp_path, monkeypatch):
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("v1.5 BETA")})
    setup(tmp_path, monkeypatch, stub)
    assert run(ARGS)[0] == 0
    stub.releases = {"Gibberlings3/EndlessBG1": {"tag_name": "v2.0", "assets": [
        {"name": "m.zip", "browser_download_url": ASSET}]}}
    stub.blobs[ASSET] = mod_zip("v2.0", folder="SomeOtherMod")

    code, out = run([*ARGS, "--take-newer", "EndlessBG1"])

    assert code == 1
    assert "v1.5 BETA" in installed_version(tmp_path)


def test_no_offer_when_the_versions_cannot_be_ranked(tmp_path, monkeypatch):
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("EAOB.9")})
    setup(tmp_path, monkeypatch, stub, cache={"Gibberlings3/EndlessBG1": {
        "tag": "v1_Beta260923"}})

    code, out = run(ARGS)

    assert code == 0, out
    assert not record(tmp_path)["newer"]
    assert "--take-newer" not in out
    assert "cannot be compared" in out          # said, not silently dropped (ADR-0079)


def test_no_offer_from_a_repository_named_otherwise(tmp_path, monkeypatch):
    """
    Measured: finchnpc's sources name Pocket-Plane-Group/Finch_NPC and
    RoxanneSHS/Finch, and only the second is in the release scan (v53). A
    repository not named like the mod is not offered.
    """
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("v4.0")})
    setup(tmp_path, monkeypatch, stub, repo="https://github.com/RoxanneSHS/Endless",
          cache={"RoxanneSHS/Endless": {"tag": "v53"}})

    code, out = run(ARGS)

    assert code == 0, out
    assert not record(tmp_path)["newer"]


OLD = "https://github.com/Gibberlings3/EndlessBG1/releases/download/v1.0/m.zip"


def github_copy(tmp_path, monkeypatch, tag="v1.0"):
    stub = DiscoveryStub(
        owners={},
        releases={"Gibberlings3/EndlessBG1": {"tag_name": tag, "assets": [
            {"name": "m.zip", "browser_download_url": OLD}]}},
        blobs={OLD: mod_zip(tag)})
    setup(tmp_path, monkeypatch, stub)
    return stub


def test_a_copy_from_github_is_offered_a_newer_release_of_its_repository(
        tmp_path, monkeypatch):
    """ADR-0079, measured before it: EndlessBG1 v1.0 from GitHub, the scan at
    v2.0 - "skipped" on the next run, never offered, and --take-newer could
    not take it either."""
    stub = github_copy(tmp_path, monkeypatch)

    code, out = run(ARGS)

    assert code == 0, out
    assert stub.downloaded == [OLD]                    # nothing taken unasked
    newer = record(tmp_path)["newer"]
    assert newer["version"] == "v2.0" and newer["installed"] == "v1.0"
    assert newer["installed_from"] == "release"
    assert "this copy is release v1.0" in out and "--take-newer EndlessBG1" in out
    assert "its folder in the game" in out           # the game keeps its own copy
    assert record(tmp_path)["newer"] == newer
    code, out = run(ARGS)                            # skipped, and still offered
    assert record(tmp_path)["status"] == "skipped" and record(tmp_path)["newer"]


def test_take_newer_replaces_a_github_copy_with_the_release_offered(tmp_path, monkeypatch):
    stub = github_copy(tmp_path, monkeypatch)
    assert run(ARGS)[0] == 0
    stub.releases = {"Gibberlings3/EndlessBG1": {"tag_name": "v2.0", "assets": [
        {"name": "m.zip", "browser_download_url": ASSET}]}}
    stub.blobs[ASSET] = mod_zip("v2.0")

    code, out = run([*ARGS, "--take-newer", "EndlessBG1"])

    assert code == 0, out
    assert "VERSION ~v2.0~" in installed_version(tmp_path)
    assert stub.downloaded == [OLD, ASSET]
    assert not record(tmp_path)["newer"]


def test_a_copy_of_the_latest_release_is_not_offered_it_again(tmp_path, monkeypatch):
    github_copy(tmp_path, monkeypatch, tag="v2.0")

    code, out = run(ARGS)

    assert code == 0, out
    assert not record(tmp_path)["newer"] and "--take-newer" not in out


def test_a_pinned_github_copy_is_never_offered(tmp_path, monkeypatch):
    """A manifest entry pinned to a tag is that file: no newer one is offered."""
    stub = DiscoveryStub(
        owners={},
        releases={"Gibberlings3/EndlessBG1": {"tag_name": "v1.0", "assets": [
            {"name": "m.zip", "browser_download_url": OLD}]}},
        blobs={OLD: mod_zip("v1.0")})
    make(tmp_path, monkeypatch, stub, WEIDU, {"mods": [
        {"name": "Endless BG1", "tp2": "EndlessBG1", "github": "Gibberlings3/EndlessBG1",
         "release_tag": "v1.0"}]})
    (tmp_path / "vc.json").write_text(json.dumps(RELEASE))
    args = [a for a in ARGS if a not in ("-c", "lcc.json")]

    code, out = run(args)

    assert code == 0, out
    assert not record(tmp_path)["newer"] and "--take-newer" not in out
    assert run([*args, "--take-newer", "EndlessBG1"])[0] == 0
    assert stub.downloaded == [OLD]


def test_asking_by_name_never_takes_an_older_release(tmp_path, monkeypatch):
    """Review of #52: the name alone took the release with no offer - v2.0 over v3.0."""
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("v3.0")})
    setup(tmp_path, monkeypatch, stub)
    assert run(ARGS)[0] == 0
    stub.releases = {"Gibberlings3/EndlessBG1": {"tag_name": "v2.0", "assets": [
        {"name": "m.zip", "browser_download_url": ASSET}]}}
    stub.blobs[ASSET] = mod_zip("v2.0")

    code, out = run([*ARGS, "--take-newer", "EndlessBG1"])

    assert code == 0, out
    assert "VERSION ~v3.0~" in installed_version(tmp_path)
    assert stub.downloaded == [FORUM]


def test_a_release_taken_is_not_taken_again_on_the_next_run(tmp_path, monkeypatch):
    """Review of #52: take_newer kept in the ini replaced the mod on every run."""
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("v1.5 BETA")})
    setup(tmp_path, monkeypatch, stub)
    assert run(ARGS)[0] == 0
    stub.releases = {"Gibberlings3/EndlessBG1": {"tag_name": "v2.0", "assets": [
        {"name": "m.zip", "browser_download_url": ASSET}]}}
    stub.blobs[ASSET] = mod_zip("v2.0")
    assert run([*ARGS, "--take-newer", "EndlessBG1"])[0] == 0

    code, out = run([*ARGS, "--take-newer", "EndlessBG1"])

    assert code == 0, out
    assert stub.downloaded == [FORUM, ASSET]
    assert record(tmp_path)["status"] == "skipped"


def test_the_take_asks_github_for_the_release_offered(tmp_path, monkeypatch):
    """Review of #52: it asked for /releases/latest, which may be older than the offer."""
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("v1.5 BETA")})
    setup(tmp_path, monkeypatch, stub)
    assert run(ARGS)[0] == 0
    stub.releases = {"Gibberlings3/EndlessBG1": {"tag_name": "v2.0", "assets": [
        {"name": "m.zip", "browser_download_url": ASSET}]}}
    stub.blobs[ASSET] = mod_zip("v2.0")
    stub.calls.clear()

    assert run([*ARGS, "--take-newer", "EndlessBG1"])[0] == 0

    asked = [u for u in stub.calls if "/repos/Gibberlings3/EndlessBG1/releases" in u]
    assert asked and all(u.endswith("/releases/tags/v2.0") for u in asked), asked


def test_a_release_candidate_is_not_offered_over_a_release(tmp_path, monkeypatch):
    """Follow-up (b): `v4.1.0-rc1` ranks above `4.0`, but is not the newer version."""
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("4.0")})
    setup(tmp_path, monkeypatch, stub, cache={"Gibberlings3/EndlessBG1": {
        "tag": "v4.1.0-rc1"}})

    code, out = run(ARGS)

    assert code == 0, out
    assert not record(tmp_path)["newer"]


def test_without_a_release_url_the_repo_is_spelled_as_its_source_spells_it(
        tmp_path, monkeypatch):
    """Follow-up (c): the scan's keys are lowercased."""
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("v1.5 BETA")})
    setup(tmp_path, monkeypatch, stub, cache={"Gibberlings3/EndlessBG1": {"tag": "v2.0"}})

    assert run(ARGS)[0] == 0

    assert record(tmp_path)["newer"]["repo"] == "Gibberlings3/EndlessBG1"


def test_a_repository_named_exactly_like_the_mod_comes_first(tmp_path, monkeypatch):
    """Follow-up (d): a name that only holds the mod's is the second choice."""
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("v1.5 BETA")})
    # the manifest names the other one, so it is listed first
    make(tmp_path, monkeypatch, stub, WEIDU, {"mods": [
        {"name": "Endless BG1", "tp2": "EndlessBG1",
         "github": "someone/EndlessBG1-Tweaks"}]})
    (tmp_path / "lcc.json").write_text(json.dumps({"mods": [
        {"tp2": "EndlessBG1", "name": "Endless BG1",
         "urls": [FORUM, "https://github.com/Gibberlings3/EndlessBG1"]}]}))
    (tmp_path / "vc.json").write_text(json.dumps({
        "someone/EndlessBG1-Tweaks": {"tag": "v9.0"},
        **RELEASE}))

    assert run(ARGS)[0] == 0

    newer = record(tmp_path)["newer"]
    assert newer["repo"] == "Gibberlings3/EndlessBG1" and newer["version"] == "v2.0"


def test_the_take_reads_the_new_copys_own_game_requirement(tmp_path, monkeypatch):
    """Follow-up (e): a release taken is checked against the game as any download."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("EndlessBG1/EndlessBG1.tp2",
                    "BACKUP ~x~\nVERSION ~v2.0~\nBEGIN ~c~\n"
                    "REQUIRE_PREDICATE GAME_IS ~bg2ee~ ~no~\n")
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("v1.5 BETA")})
    setup(tmp_path, monkeypatch, stub)
    args = [a if a != "WeiDU.log" else "WeiDU.log:EET" for a in ARGS]
    assert run(args)[0] == 0
    stub.releases = {"Gibberlings3/EndlessBG1": {"tag_name": "v2.0", "assets": [
        {"name": "m.zip", "browser_download_url": ASSET}]}}
    stub.blobs[ASSET] = buf.getvalue()

    code, out = run([*args, "--take-newer", "EndlessBG1"])

    assert code == 0, out
    rec = record(tmp_path)
    assert rec["status"] == "ok"
    assert any("declares support for" in a for a in rec["advisories"]), rec["advisories"]


def test_a_github_snapshot_is_not_offered_its_own_release(tmp_path, monkeypatch):
    """
    Measured on 2026-10-23 (download-sources, real=all): EET came as GitHub's
    source snapshot of v14.1, whose tp2 still says v14.0, and was offered
    v14.1 - the API's zipball URL did not read as GitHub.
    """
    snapshot = "https://api.github.com/repos/Gibberlings3/EndlessBG1/zipball/v2.0"
    stub = DiscoveryStub(
        owners={},
        releases={"Gibberlings3/EndlessBG1": {"tag_name": "v2.0", "assets": [],
                                               "zipball_url": snapshot}},
        blobs={snapshot: mod_zip("v1.0")})
    setup(tmp_path, monkeypatch, stub)

    code, out = run(ARGS)

    assert code == 0, out
    assert stub.downloaded == [snapshot]
    assert not record(tmp_path)["newer"]
    assert "--take-newer" not in out


@pytest.mark.parametrize("url,origin,github", [
    ("https://codeload.github.com/o/r/zip/refs/tags/v2.0", None, True),
    ("https://api.github.com/repos/o/r/zipball/v2.0", None, True),   # a state saved without origin
    ("https://www.shsforums.net/files/file/1-mod/", None, False),
    ("https://example.org/mod.zip", "release-asset", True),
])
def test_a_copy_reads_as_from_github_by_its_host_or_its_origin(url, origin, github):
    """Review of #63: a page that is not GitHub keeps its offer (`v3.1fr`
    over `v3.0` is still newer: test_versions)."""
    from iemod_fetch.runner import _from_github
    assert _from_github(url, origin) is github


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="lower-casing is for Linux")
def test_take_newer_replaces_a_lower_cased_copy(tmp_path, monkeypatch):
    """Review of #144: the copy lower-cased for mod_installer is the one
    replaced, not left beside the new one."""
    from iemod_fetch import api
    stub = DiscoveryStub(owners={}, releases={}, blobs={FORUM: mod_zip("v1.5 BETA")})
    setup(tmp_path, monkeypatch, stub)
    assert run(ARGS)[0] == 0
    api.lowercase_mods(str(tmp_path / "Mods"))   # the player's yes, kept
    stub.releases = {"Gibberlings3/EndlessBG1": {"tag_name": "v2.0", "assets": [
        {"name": "m.zip", "browser_download_url": ASSET}]}}
    stub.blobs[ASSET] = mod_zip("v2.0")

    code, out = run([*ARGS, "--take-newer", "EndlessBG1"])

    assert code == 0, out
    mods = tmp_path / "Mods"
    assert [p.name for p in mods.iterdir() if not p.name.startswith(".")] == ["endlessbg1"]
    assert "VERSION ~v2.0~" in (mods / "endlessbg1" / "endlessbg1.tp2").read_text()
    assert "previous copy kept" in record(tmp_path)["detail"]


def test_a_github_copy_is_compared_with_its_own_repository(tmp_path, monkeypatch):
    """Review of #192: for a copy from GitHub the repository it came from is
    the one compared - here another repository of the same name comes first
    in the catalogue, while the copy came from Gibberlings3/EndlessBG1."""
    stub = github_copy(tmp_path, monkeypatch)
    assert run(ARGS)[0] == 0                         # fetched from Gibberlings3/EndlessBG1
    (tmp_path / "lcc.json").write_text(json.dumps({"mods": [
        {"tp2": "EndlessBG1", "name": "Endless BG1",
         "urls": ["https://github.com/someone/EndlessBG1",
                  "https://github.com/Gibberlings3/EndlessBG1"]}]}))
    (tmp_path / "vc.json").write_text(json.dumps({
        "someone/EndlessBG1": {"tag": "v9.0"}, **RELEASE}))

    code, out = run(ARGS)
    assert code == 0, out

    newer = record(tmp_path)["newer"]
    assert stub.downloaded == [OLD]
    assert newer["repo"].lower() == "gibberlings3/endlessbg1" and newer["version"] == "v2.0"


def test_a_copy_updated_by_hand_is_judged_by_what_is_on_disk(tmp_path, monkeypatch):
    """Review of #192: the record says v1.0, the player unpacked v3.0 over it -
    --take-newer all brought it back to v2.0. As in the wizard (ADR-0044's
    check), a record the tp2 no longer matches is not this copy's."""
    stub = github_copy(tmp_path, monkeypatch)
    assert run(ARGS)[0] == 0
    (tmp_path / "Mods" / "EndlessBG1" / "EndlessBG1.tp2").write_text(
        "BACKUP ~x~\nVERSION ~v3.0~\n")
    stub.releases = {"Gibberlings3/EndlessBG1": {"tag_name": "v2.0", "assets": [
        {"name": "m.zip", "browser_download_url": ASSET}]}}
    stub.blobs[ASSET] = mod_zip("v2.0")

    code, out = run([*ARGS, "--take-newer", "all"])

    assert code == 0, out
    assert "VERSION ~v3.0~" in installed_version(tmp_path)
    assert stub.downloaded == [OLD] and not record(tmp_path)["newer"]


def test_the_run_says_what_it_compared_so_silence_is_not_up_to_date(tmp_path, monkeypatch):
    """Review of #192: no offer read as "up to date", even for a mod the scan
    has no release of, or with no scan at all."""
    github_copy(tmp_path, monkeypatch, tag="v2.0")
    code, out = run(ARGS)
    assert code == 0, out
    assert "newer releases" in out and "1 compared" in out and "0 offered" in out
    (tmp_path / "vc.json").write_text("{}")
    code, out = run(ARGS)
    assert "1 not compared" in out
    code, out = run([a for a in ARGS if a not in ("--releases", "vc.json")])
    assert "no release scan" in out


@pytest.mark.parametrize("name", ["chitin.key", "CHITIN.KEY"])
def test_a_game_folder_is_refused_as_the_mods_folder(tmp_path, monkeypatch, capsys, name):
    """Review of #192: -t set to the game folder - a take moves the mod's
    folder aside, WeiDU's backups in it included."""
    github_copy(tmp_path, monkeypatch)
    (tmp_path / "Mods").mkdir()
    (tmp_path / "Mods" / name).write_bytes(b"KEY V1  ")

    code, out = run(ARGS)
    out += capsys.readouterr().err

    assert code != 0
    assert "chitin.key" in out.lower() and "game folder" in out.lower()
    assert not (tmp_path / "Mods" / "EndlessBG1").exists()


def mod_with(version, *components):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("EndlessBG1/EndlessBG1.tp2", f"BACKUP ~x~\nVERSION ~{version}~\n"
                    + "".join(f"BEGIN ~{name}~\n" for name in components))
    return buf.getvalue()


def test_components_changed_by_the_take_are_said(tmp_path, monkeypatch):
    """Review of #192: after an update component 0 may be another thing
    ("Portraits" becomes "Delete all NPCs") - the selection would install it."""
    stub = DiscoveryStub(owners={}, releases={}, blobs={
        FORUM: mod_with("v1.5 BETA", "Portraits", "Banters")})
    setup(tmp_path, monkeypatch, stub)
    assert run(ARGS)[0] == 0
    stub.releases = {"Gibberlings3/EndlessBG1": {"tag_name": "v2.0", "assets": [
        {"name": "m.zip", "browser_download_url": ASSET}]}}
    stub.blobs[ASSET] = mod_with("v2.0", "Delete all NPCs")

    code, out = run([*ARGS, "--take-newer", "EndlessBG1"])

    assert code == 0, out
    detail = record(tmp_path)["detail"]
    assert 'component 0 was "Portraits", is now "Delete all NPCs"' in detail
    assert 'component 1 ("Banters") is gone' in detail


def test_the_components_changed_reach_the_wizards_record(tmp_path, monkeypatch):
    stub = DiscoveryStub(owners={}, releases={}, blobs={
        FORUM: mod_with("v1.5 BETA", "Portraits")})
    setup(tmp_path, monkeypatch, stub)
    assert run(ARGS)[0] == 0
    stub.releases = {"Gibberlings3/EndlessBG1": {"tag_name": "v2.0", "assets": [
        {"name": "m.zip", "browser_download_url": ASSET}]}}
    stub.blobs[ASSET] = mod_with("v2.0", "Delete all NPCs")
    assert run([*ARGS, "--take-newer", "EndlessBG1"])[0] == 0
    from iemod_fetch.runner import changed_components_of
    assert "Delete all NPCs" in changed_components_of(record(tmp_path)["detail"])


@pytest.mark.parametrize("before, after", [
    ({0: "Portraits v1.5"}, {0: "Portraits v2.0"}),        # its version in the title
    ({0: "Café tweaks"}, {0: "CAFE Tweaks"}),               # accents and capitals
])
def test_a_title_spelled_otherwise_is_not_a_changed_component(before, after):
    from iemod_fetch.runner import _changed_components
    assert _changed_components(before, after) == ""


# ----------------------------------- a newer tag, for a repository the scan lacks (ADR-0083)
import urllib.error  # noqa: E402

from test_gittags import pkt  # noqa: E402

REFS = "https://github.com/Gibberlings3/EndlessBG1/info/refs?service=git-upload-pack"
TAG_API = "https://api.github.com/repos/Gibberlings3/EndlessBG1/releases/tags/v2.0"
TAG_ZIP = "https://github.com/Gibberlings3/EndlessBG1/archive/refs/tags/v2.0.zip"
SNAPSHOT = "https://api.github.com/repos/Gibberlings3/EndlessBG1/zipball/v1.0"


class TagStub(DiscoveryStub):
    """GitHub's API for the first download; git's answer and the release by
    its tag through open(), as TagScan asks them."""

    def __init__(self, releases, blobs, pages):
        super().__init__(owners={}, releases=releases, blobs=blobs)
        self.pages, self.opened = pages, []

    def open(self, url, method="GET", extra_headers=None, **kw):
        self.opened.append(url)
        got = self.pages.get(url, 404)
        if isinstance(got, int):
            raise urllib.error.HTTPError(url, got, "no", {}, io.BytesIO(b""))
        return io.BytesIO(got)


def tags_answer(*tags):
    return (pkt("# service=git-upload-pack") + b"0000"
            + pkt(*("a" * 40 + f" refs/tags/{t}" for t in tags)) + b"0000")


def snapshot_copy(tmp_path, monkeypatch, release_of_v2=404):
    stub = TagStub(
        releases={"Gibberlings3/EndlessBG1": {"tag_name": "v1.0", "assets": [],
                                               "zipball_url": SNAPSHOT}},
        blobs={SNAPSHOT: mod_zip("v1.0"), TAG_ZIP: mod_zip("v2.0")},
        pages={REFS: tags_answer("v1.0", "v2.0"), TAG_API: release_of_v2})
    setup(tmp_path, monkeypatch, stub, cache={})          # the scan has no release of it
    return stub


def test_a_newer_tag_is_offered_for_a_copy_that_came_as_a_tags_archive(tmp_path, monkeypatch):
    stub = snapshot_copy(tmp_path, monkeypatch)

    code, out = run(ARGS)

    assert code == 0, out
    newer = record(tmp_path)["newer"]
    assert newer["version"] == "v2.0" and newer["kind"] == "tag" and newer["path"] == "archive"
    assert "has a newer tag: v2.0, with no release" in out
    assert "GitHub has a newer release" not in out       # a tag, not a release
    assert "1 by its repository's tags" in out
    assert stub.downloaded == [SNAPSHOT]                  # nothing taken unasked


def test_take_newer_takes_the_tags_archive_when_it_has_no_release(tmp_path, monkeypatch):
    stub = snapshot_copy(tmp_path, monkeypatch)
    assert run(ARGS)[0] == 0

    code, out = run([*ARGS, "--take-newer", "EndlessBG1"])

    assert code == 0, out
    assert "VERSION ~v2.0~" in installed_version(tmp_path)
    assert stub.downloaded == [SNAPSHOT, TAG_ZIP]
    state = json.loads((tmp_path / "Mods" / ".iemod-fetch-state.json").read_text())
    entry = {k.lower(): v for k, v in state["mods"].items()}["endlessbg1"]
    assert entry["origin"] == "tag-snapshot" and entry["version"] == "v2.0"


def test_a_copy_from_a_release_is_told_of_a_tag_without_one(tmp_path, monkeypatch):
    stub = TagStub(
        releases={"Gibberlings3/EndlessBG1": {"tag_name": "v1.0", "assets": [
            {"name": "m.zip", "browser_download_url": OLD}]}},
        blobs={OLD: mod_zip("v1.0")},
        pages={REFS: tags_answer("v1.0", "v2.0")})
    setup(tmp_path, monkeypatch, stub, cache={})

    code, out = run(ARGS)

    assert code == 0, out
    assert not record(tmp_path)["newer"]
    assert "tag v2.0, without a release" in out
    # the wizard's column reads it from the record (review of #198, M7)
    assert "tag v2.0, without a release" in record(tmp_path)["update_note"]
    assert run(ARGS)[0] == 0                                # skipped, said again
    assert "tag v2.0, without a release" in record(tmp_path)["update_note"]


def test_github_not_answering_for_the_release_is_not_verified(tmp_path, monkeypatch):
    snapshot_copy(tmp_path, monkeypatch, release_of_v2=403)

    code, out = run(ARGS)

    assert code == 0, out
    assert not record(tmp_path)["newer"] and "not verified" in out


# ----------------------------- a file off GitHub, changed on its site (ADR-0083, part B)
from iemod_fetch.net import DownloadResult, Kind  # noqa: E402


class Headers(io.BytesIO):
    def __init__(self, status, headers):
        super().__init__(b"")
        self.status, self.headers = status, headers

    def geturl(self):
        return FORUM


class SiteStub(DiscoveryStub):
    """A forum file: its validators at the download, then what HEAD says."""

    def __init__(self, at_download, now):
        super().__init__(owners={}, releases={}, blobs={FORUM: mod_zip("v1.5 BETA")})
        self.at_download, self.now, self.heads = at_download, now, []

    def download(self, url, dest_path, **kw):
        got = super().download(url, dest_path, **kw)
        return DownloadResult(got.path, got.sha256, got.size, Kind.ZIP, url, **self.at_download)

    def open(self, url, method="GET", extra_headers=None, **kw):
        self.heads.append((method, url))
        if url != FORUM:
            raise urllib.error.HTTPError(url, 404, "no", {}, io.BytesIO(b""))
        return Headers(200, self.now)


def forum_copy(tmp_path, monkeypatch, now):
    stub = SiteStub({"etag": '"abc"', "last_modified": "Mon, 01 Dec 2026 10:00:00 GMT"},
                    now)
    setup(tmp_path, monkeypatch, stub, cache={})
    assert run(ARGS)[0] == 0
    return stub


def test_a_file_changed_on_its_site_is_said_never_as_a_new_version(tmp_path, monkeypatch):
    stub = forum_copy(tmp_path, monkeypatch, {"ETag": '"xyz"', "Content-Type": "application/zip"})
    state = json.loads((tmp_path / "Mods" / ".iemod-fetch-state.json").read_text())
    entry = {k.lower(): v for k, v in state["mods"].items()}["endlessbg1"]
    assert entry["etag"] == '"abc"' and entry["content_length"] > 0

    code, out = run(ARGS)                                   # skipped, and checked

    assert code == 0, out
    assert ("HEAD", FORUM) in stub.heads
    rec = record(tmp_path)
    assert rec["status"] == "skipped" and not rec["newer"]
    assert "has changed since your download" in out and "new version" not in out
    assert "has changed since your download" in rec["update_note"]


def test_what_the_site_said_before_this_download_is_not_used(tmp_path, monkeypatch):
    """The review of #198 (M2): an answer kept the same day for an earlier
    copy said "changed" of the copy downloaded since."""
    import time
    mods = tmp_path / "Mods"
    mods.mkdir(parents=True, exist_ok=True)
    (mods / ".iemod-fetch-tags.json").write_text(json.dumps({f"file {FORUM}": {
        "seen": {"status": 200, "etag": '"older"'}, "at": time.time() - 3600}}))
    stub = forum_copy(tmp_path, monkeypatch, {"ETag": '"abc"', "Content-Type": "application/zip"})

    code, out = run(ARGS)

    assert code == 0, out
    assert ("HEAD", FORUM) in stub.heads
    assert not record(tmp_path).get("update_note") and "has changed" not in out


def test_the_same_file_on_its_site_says_nothing_new(tmp_path, monkeypatch):
    forum_copy(tmp_path, monkeypatch, {"ETag": '"abc"', "Content-Type": "application/zip"})
    run(ARGS)
    assert not record(tmp_path).get("update_note")


@pytest.mark.parametrize("url, repo", [
    ("https://gitlab.com/api/v4/projects/morpheus562%2Fcrucible/repository/archive.zip?sha="
     + "a" * 40, "morpheus562/crucible"),                       # the GitLab branch's snapshots
    ("https://gitlab.com/morpheus562/crucible/-/archive/v2.0/crucible-v2.0.zip",
     "morpheus562/crucible"),
    ("https://gitlab.com/morpheus562/crucible", "morpheus562/crucible"),
    ("https://example.org/crucible.zip", None),
])
def test_a_gitlab_copys_project_is_read_from_its_url(url, repo):
    from iemod_fetch.runner import _gitlab_repo
    assert _gitlab_repo(url) == repo


def test_a_pinned_tag_archive_is_downloaded_again_as_pinned(tmp_path, monkeypatch):
    """Review of #198 (H1): the pinned archive's address came back as o/r and
    asked releases/latest - v1.0 with v2.0's sha256, or "manual"."""
    stub = snapshot_copy(tmp_path, monkeypatch)
    assert run(ARGS)[0] == 0
    assert run([*ARGS, "--take-newer", "EndlessBG1"])[0] == 0
    assert run([*ARGS, "--emit-pinned-manifest", "pinned.json"])[0] == 0
    pinned = json.loads((tmp_path / "pinned.json").read_text())["mods"][0]
    assert pinned["url"] == TAG_ZIP and pinned.get("sha256")

    import shutil
    shutil.rmtree(tmp_path / "Mods")
    stub.downloaded.clear()
    stub.calls.clear()
    (tmp_path / "mod_downloads.json").write_text(json.dumps({"mods": [pinned]}))
    code, out = run([a for a in ARGS if a not in ("-c", "lcc.json")])

    assert code == 0, out
    assert stub.downloaded == [TAG_ZIP]
    assert "VERSION ~v2.0~" in installed_version(tmp_path)
    assert not any("releases/latest" in c for c in stub.calls)


def test_a_tag_archive_address_resolves_to_itself():
    from iemod_fetch.manifest import ModSource
    from iemod_fetch.resolvers import GitHubResolver, LandingPageResolver
    source = ModSource(key="m", name="m", url=TAG_ZIP, sha256="ab" * 32,
                       github="Gibberlings3/EndlessBG1")
    for resolver in (GitHubResolver(None), LandingPageResolver(None)):
        candidate = resolver.resolve(source).candidate
        assert candidate.url == TAG_ZIP and candidate.origin == "tag-snapshot"
        assert candidate.version == "v2.0" and candidate.sha256 == "ab" * 32


def test_a_tag_archive_without_a_sha256_is_no_pin():
    """The second review of #198 (N1): a tag's address with no sha256 is not
    what --emit-pinned-manifest writes - it won over `github` (the old tag
    installed) and over #194's fallback to the catalogue (a 404 "failed")."""
    from iemod_fetch.manifest import ModSource
    from iemod_fetch.resolvers import LandingPageResolver, _pinned_tag

    class Asked:
        def __init__(self):
            self.calls = []

        def get_json(self, url, *a, **kw):
            self.calls.append(url)
            return {"tag_name": "v3.0", "assets": [
                {"name": "EndlessBG1-v3.0.zip", "browser_download_url": OLD}]}
    source = ModSource(key="m", name="m", url=TAG_ZIP, github="Gibberlings3/EndlessBG1")
    assert _pinned_tag(source) is None
    from iemod_fetch.resolvers import GitHubResolver
    asked = Asked()
    got = GitHubResolver(asked).resolve(source)
    assert got.candidate is None or got.candidate.origin != "tag-snapshot"
    assert asked.calls                                   # the repository was asked
    direct = LandingPageResolver(None).resolve(ModSource(key="m", name="m", url=TAG_ZIP))
    assert direct.candidate.origin == "direct"


def test_a_gitlab_tag_is_never_asked_of_github(tmp_path):
    """Review of #198 (H2): an offer from gitlab.com with a release went to
    the GitHub resolver - group/project there may be someone else's."""
    from iemod_fetch.plan import WorkItem
    from iemod_fetch.runner import Options, Runner
    archive = "https://gitlab.com/morpheus562/crucible/-/archive/v2.0/crucible-v2.0.zip"
    stub = DiscoveryStub(owners={}, releases={"morpheus562/crucible": {"tag_name": "v9"}},
                         blobs={archive: mod_zip("v2.0", folder="crucible")})
    runner = Runner(stub, Options(target_dir=str(tmp_path)))
    item = WorkItem(folder="crucible", source=None, origin="weidu", match="exact")
    record = runner._take_newer(item, {"repo": "morpheus562/crucible", "version": "v2.0",
                                       "path": "release", "host": "gitlab.com"}, None, [])
    assert stub.calls == []                                # GitHub's API never asked
    assert stub.downloaded == [archive] and record.status.value == "ok", record.detail


class FakeTags:
    """TagScan's answers, counted."""

    def __init__(self, tags):
        self.tags_of, self.asked = tags, []

    def tags(self, host, repo):
        self.asked.append((host, repo))
        return self.tags_of, "ok"

    def release(self, host, repo, tag):
        return "none"


@pytest.mark.parametrize("kept", [
    # a GitLab link as resolvers give it today: "direct" (the review of #198, M6)
    {"url": "https://gitlab.com/morpheus562/crucible/-/archive/v2.0/crucible-v2.0.zip",
     "origin": "direct", "version": None},
    # a copy whose tag is unknown cannot be ranked against one (L7)
    {"url": "https://github.com/someone/questpack/archive/refs/tags/v1.0.zip",
     "origin": "tag-snapshot", "version": None},
])
def test_a_copy_the_tags_cannot_rank_is_not_compared(tmp_path, kept):
    """The review of #198 (M6, L7): read and said nothing, it was counted
    "1 compared" - it is "not compared", and nothing is asked for it."""
    from iemod_fetch.runner import Options, Runner
    tags = FakeTags(["v1.0", "v2.0"])
    runner = Runner(DiscoveryStub(owners={}, releases={}, blobs={}),
                    Options(target_dir=str(tmp_path)), tagscan=tags)
    assert runner._compared("crucible", kept, None) == (None, None)
    assert runner.release_stats["compared"] == 0 and runner.release_stats["by_tags"] == 0
    assert runner.release_stats["not_compared"] == 1 and tags.asked == []


def test_a_copy_up_to_date_by_its_tags_is_compared(tmp_path):
    from iemod_fetch.runner import Options, Runner
    runner = Runner(DiscoveryStub(owners={}, releases={}, blobs={}),
                    Options(target_dir=str(tmp_path)), tagscan=FakeTags(["v1.0", "v2.0"]))
    kept = {"url": "https://github.com/someone/questpack/archive/refs/tags/v2.0.zip",
            "origin": "tag-snapshot", "version": "v2.0"}
    assert runner._compared("questpack", kept, None) == (None, None)
    assert runner.release_stats["compared"] == 1 and runner.release_stats["by_tags"] == 1


def test_an_archived_repository_is_not_read_by_its_tags(tmp_path):
    """The review of #198 (L6): the scan knows it archived - its tags are not
    asked, and it is said."""
    from iemod_fetch.runner import Options, Runner

    class Archived:
        archived, tag, date, url = True, "v1.0", None, None
    tags = FakeTags(["v1.0", "v2.0"])
    runner = Runner(DiscoveryStub(owners={}, releases={}, blobs={}),
                    Options(target_dir=str(tmp_path)), tagscan=tags,
                    release_cache={"someone/questpack": Archived()})
    kept = {"url": "https://github.com/someone/questpack/archive/refs/tags/v1.0.zip",
            "origin": "tag-snapshot", "version": "v1.0"}
    newer, note = runner._compared("questpack", kept, None)
    assert newer is None and "archived" in note and tags.asked == []
    assert runner.release_stats["not_compared"] == 1


def test_tags_that_cannot_be_ranked_name_their_repository(tmp_path):
    """L8: "its tags (...) cannot be compared" said whose."""
    from iemod_fetch.runner import Options, Runner
    runner = Runner(DiscoveryStub(owners={}, releases={}, blobs={}),
                    Options(target_dir=str(tmp_path)),
                    tagscan=FakeTags(["bg1-v3.0", "bg2-v1.0"]))
    kept = {"url": "https://github.com/someone/questpack/archive/refs/tags/bg1-v3.0.zip",
            "origin": "tag-snapshot", "version": "bg1-v3.0"}
    assert "someone/questpack" in runner._compared("questpack", kept, None)[1]


# --------------------------------- what the review of #198 found untested
def test_the_run_gives_the_checks_its_cancel(tmp_path, monkeypatch):
    """M4: the wizard's Cancel reaches the tags' and the site's checks."""
    import threading

    from iemod_fetch import api, cli
    given = {}
    real = api.TagScan

    def recording(client, target, **kw):
        given.update(kw)
        return real(client, target, **kw)
    monkeypatch.setattr(api, "TagScan", recording)
    setup(tmp_path, monkeypatch, snapshot_copy(tmp_path, monkeypatch), cache={})
    cancel = threading.Event()
    args = cli.build_parser().parse_args(ARGS)
    api.run(api.Settings.from_namespace(args), io.StringIO(), cancel=cancel)
    assert given["cancel"] is cancel


def test_a_gitlab_tags_archive_is_gitlabs_own_address():
    from iemod_fetch.runner import _tag_archive
    got = _tag_archive("gitlab.com", "morpheus562/crucible", "v2.0")
    assert got.url == "https://gitlab.com/morpheus562/crucible/-/archive/v2.0/crucible-v2.0.zip"
    assert got.origin == "tag-snapshot" and got.version == "v2.0"
    assert _tag_archive("github.com", "o/r", "a/b").url == \
        "https://github.com/o/r/archive/refs/tags/a%2Fb.zip"
    assert _tag_archive("github.com", "o/r", "../x") is None


def test_an_offer_by_tags_names_its_host(tmp_path):
    from iemod_fetch.runner import Options, Runner

    class Released(FakeTags):
        def release(self, host, repo, tag):
            return "unverified" if tag != "v2.0" else "release"
    runner = Runner(DiscoveryStub(owners={}, releases={}, blobs={}),
                    Options(target_dir=str(tmp_path)), tagscan=Released(["v1.0", "v2.0"]))
    kept = {"url": "https://github.com/someone/questpack/archive/refs/tags/v1.0.zip",
            "origin": "tag-snapshot", "version": "v1.0"}
    newer, _ = runner._compared("questpack", kept, None)
    assert newer["host"] == "github.com" and newer["path"] == "release"


def test_a_repository_gone_is_said_so_and_not_compared(tmp_path):
    from iemod_fetch.runner import Options, Runner

    class Gone(FakeTags):
        def tags(self, host, repo):
            return None, "unreachable"
    runner = Runner(DiscoveryStub(owners={}, releases={}, blobs={}),
                    Options(target_dir=str(tmp_path)), tagscan=Gone([]))
    kept = {"url": "https://github.com/someone/questpack/archive/refs/tags/v1.0.zip",
            "origin": "tag-snapshot", "version": "v1.0"}
    newer, note = runner._compared("questpack", kept, None)
    assert newer is None and "someone/questpack does not answer" in note
    assert runner.release_stats["not_compared"] == 1


def test_a_tag_archive_of_a_name_the_repository_has_no_tag_of_is_a_branch(tmp_path):
    """N3: a tag-snapshot is a tag only when it is one of the repository's
    tags - GitLab's archive address is the same for a branch."""
    from iemod_fetch.runner import Options, Runner
    runner = Runner(DiscoveryStub(owners={}, releases={}, blobs={}),
                    Options(target_dir=str(tmp_path)), tagscan=FakeTags(["v1.0", "v2.0"]))
    kept = {"url": "https://gitlab.com/morpheus562/crucible/-/archive/v1.5/crucible-v1.5.zip",
            "origin": "tag-snapshot", "version": "v1.5"}
    newer, note = runner._compared("crucible", kept, None)
    assert newer is None and "branch" in note


# ------------------------------------------ the second review of #198 (N8)
class Scanned:
    archived, tag, date, url = False, "v1.0", None, None


@pytest.mark.parametrize("kept, host", [
    # from a fork the scan does not have: its own tags, not the mod's release
    ({"url": "https://github.com/forker/questpack/archive/refs/tags/v1.0.zip",
      "origin": "tag-snapshot", "version": "v1.0"}, "github.com"),
    # from GitLab, a mod the scan knows on GitHub
    ({"url": "https://gitlab.com/someone/questpack/-/archive/v1.0/questpack-v1.0.zip",
      "origin": "tag-snapshot", "version": "v1.0"}, "gitlab.com"),
])
def test_a_copy_from_another_repository_is_read_by_its_own_tags(tmp_path, kept, host):
    """N8: counted "compared" against the mod's release, whose repository it
    did not come from - nothing was compared."""
    from iemod_fetch.runner import Options, Runner
    tags = FakeTags(["v1.0", "v2.0"])
    runner = Runner(DiscoveryStub(owners={}, releases={}, blobs={}),
                    Options(target_dir=str(tmp_path)), tagscan=tags,
                    releases={"questpack": ("someone/questpack", Scanned())},
                    release_cache={"someone/questpack": Scanned()})
    newer, note = runner._compared("questpack", kept, None)
    assert tags.asked and tags.asked[0][0] == host
    assert newer and newer["version"] == "v2.0" and newer["host"] == host
    assert runner.release_stats["by_tags"] == 1


def test_a_copy_from_another_repository_without_tags_to_read_is_not_compared(tmp_path):
    from iemod_fetch.runner import Options, Runner
    runner = Runner(DiscoveryStub(owners={}, releases={}, blobs={}),
                    Options(target_dir=str(tmp_path)),
                    releases={"questpack": ("someone/questpack", Scanned())})
    kept = {"url": "https://github.com/forker/questpack/releases/download/v1.0/q.zip",
            "origin": "release-asset", "version": "v1.0"}
    assert runner._compared("questpack", kept, None) == (None, None)
    assert runner.release_stats["compared"] == 0
    assert runner.release_stats["not_compared"] == 1


# ------------------------------- the coordinator's scripts for the second review
@pytest.mark.parametrize("url", [
    "https://github.com/old/EndlessBG1/archive/refs/tags/v1.0.zip",
    "https://github.com/old/EndlessBG1/archive/v1.0.zip",
    "https://example.org/dead.zip",
])
def test_a_dead_manifest_link_gives_way_to_the_catalogues_repository(tmp_path, monkeypatch,
                                                                    url):
    """N1: the catalogue's repository was tried with the manifest's dead url
    kept in the source - _pinned_tag read it again and nothing else was tried
    (main: ok, v2.0; the branch: failed 404)."""
    asset = "https://github.com/Gibberlings3/EndlessBG1/releases/download/v2.0/m.zip"
    stub = DiscoveryStub(owners={}, releases={"Gibberlings3/EndlessBG1": {
        "tag_name": "v2.0", "assets": [{"name": "m.zip", "browser_download_url": asset}]}},
        blobs={asset: mod_zip("v2.0")})
    setup(tmp_path, monkeypatch, stub, cache={})
    (tmp_path / "lcc.json").write_text(json.dumps({"mods": [
        {"tp2": "EndlessBG1", "name": "E", "urls": ["https://github.com/Gibberlings3/EndlessBG1"]}]}))
    (tmp_path / "mod_downloads.json").write_text(json.dumps({"mods": [
        {"name": "E", "tp2": "EndlessBG1", "url": url}]}))
    code, out = run(ARGS)
    assert record(tmp_path)["status"] == "ok", out
    assert "VERSION ~v2.0~" in installed_version(tmp_path)


def test_a_dead_commit_link_gives_way_to_the_catalogues_repository(tmp_path, monkeypatch):
    """N1 ("url=None"): the catalogue's repository was tried with the
    manifest's dead url still in the source - a commit's archive is read as
    its pin, the same dead address comes back, and the repository is never
    tried. A pin by sha256 never gives way: that file or nothing."""
    asset = "https://github.com/Gibberlings3/EndlessBG1/releases/download/v2.0/m.zip"
    stub = DiscoveryStub(owners={}, releases={"Gibberlings3/EndlessBG1": {
        "tag_name": "v2.0", "assets": [{"name": "m.zip", "browser_download_url": asset}]}},
        blobs={asset: mod_zip("v2.0")})
    setup(tmp_path, monkeypatch, stub, cache={})
    (tmp_path / "lcc.json").write_text(json.dumps({"mods": [
        {"tp2": "EndlessBG1", "name": "E", "urls": ["https://github.com/Gibberlings3/EndlessBG1"]}]}))
    (tmp_path / "mod_downloads.json").write_text(json.dumps({"mods": [
        {"name": "E", "tp2": "EndlessBG1",
         "url": "https://github.com/old/EndlessBG1/archive/" + "a" * 40 + ".zip"}]}))
    code, out = run(ARGS)
    assert record(tmp_path)["status"] == "ok", out
    assert "VERSION ~v2.0~" in installed_version(tmp_path)


def test_a_bare_tag_address_beside_github_takes_the_latest_release(tmp_path, monkeypatch):
    """N1, second case: no sha256 - not a pin; main downloads v2.0."""
    asset = "https://github.com/Gibberlings3/EndlessBG1/releases/download/v2.0/m.zip"
    stub = DiscoveryStub(owners={}, releases={"Gibberlings3/EndlessBG1": {
        "tag_name": "v2.0", "assets": [{"name": "m.zip", "browser_download_url": asset}]}},
        blobs={asset: mod_zip("v2.0"), TAG_ZIP.replace("v2.0", "v1.0"): mod_zip("v1.0")})
    setup(tmp_path, monkeypatch, stub, cache={})
    (tmp_path / "mod_downloads.json").write_text(json.dumps({"mods": [
        {"name": "E", "tp2": "EndlessBG1", "github": "Gibberlings3/EndlessBG1",
         "url": TAG_ZIP.replace("v2.0", "v1.0")}]}))
    code, out = run(ARGS)
    assert code == 0, out
    assert "VERSION ~v2.0~" in installed_version(tmp_path)


@pytest.mark.parametrize("ref", ["master", "main", "develop", "a" * 40])
def test_a_gitlab_branch_archive_is_never_offered_a_tag(tmp_path, ref):
    """N3, by the coordinator's script: resolved and then compared."""
    from iemod_fetch.manifest import ModSource
    from iemod_fetch.resolvers import LandingPageResolver
    from iemod_fetch.runner import Options, Runner
    url = f"https://gitlab.com/g/p/-/archive/{ref}/p-{ref}.zip"
    got = LandingPageResolver(None).resolve(ModSource(key="p", name="p", url=url)).candidate
    runner = Runner(DiscoveryStub(owners={}, releases={}, blobs={}),
                    Options(target_dir=str(tmp_path)), tagscan=FakeTags(["v1.0", "v2.0"]))
    newer, _ = runner._compared("p", {"url": got.url, "origin": got.origin,
                                      "version": got.version}, None)
    assert newer is None


def test_a_release_github_calls_a_prerelease_is_not_offered(tmp_path):
    """N6, by the coordinator's script, through the runner."""
    from iemod_fetch.runner import Options, Runner

    class Pre(FakeTags):
        def release(self, host, repo, tag):
            return "prerelease"
    runner = Runner(DiscoveryStub(owners={}, releases={}, blobs={}),
                    Options(target_dir=str(tmp_path)), tagscan=Pre(["v1.0", "v2.0"]))
    kept = {"url": "https://github.com/someone/questpack/archive/refs/tags/v1.0.zip",
            "origin": "tag-snapshot", "version": "v1.0"}
    newer, note = runner._compared("questpack", kept, None)
    assert newer is None and "prerelease" in note


# ------------------------------------------- the third review of #198 (B, C)
class ScannedV3:
    archived, tag, date, url = False, "v3.0", None, None


@pytest.mark.parametrize("origin", ["direct", "supplied"])
def test_a_plain_gitlab_copy_keeps_its_github_release_offer(tmp_path, origin):
    """B, a regression from main: any gitlab.com copy came "elsewhere" - a
    direct or supplied one lost the GitHub release by its tp2's VERSION."""
    from iemod_fetch.runner import Options, Runner
    runner = Runner(DiscoveryStub(owners={}, releases={}, blobs={}),
                    Options(target_dir=str(tmp_path)), tagscan=FakeTags(["v1.0"]),
                    releases={"questpack": ("someone/questpack", ScannedV3())})
    kept = {"url": "https://gitlab.com/someone/questpack/-/raw/main/questpack.zip",
            "origin": origin, "version": None, "mod_version": "v2.0"}
    newer, _ = runner._compared("questpack", kept, None)
    assert newer and newer["version"] == "v3.0"


def test_a_copy_tag_missing_from_cached_tags_is_said_not_among_them(tmp_path):
    """C: tags kept since this morning lack the tag a newer copy came as - on
    GitHub that is no branch: said "not among its tags", nothing offered."""
    from iemod_fetch.runner import Options, Runner
    runner = Runner(DiscoveryStub(owners={}, releases={}, blobs={}),
                    Options(target_dir=str(tmp_path)), tagscan=FakeTags(["v1.0", "v2.0"]))
    kept = {"url": "https://github.com/someone/questpack/archive/refs/tags/v3.0.zip",
            "origin": "tag-snapshot", "version": "v3.0"}
    newer, note = runner._compared("questpack", kept, None)
    assert newer is None and "not among its tags" in note and "branch" not in note


def test_a_site_that_did_not_answer_is_said(tmp_path, monkeypatch):
    """D: README and CHANGELOG promise "the site did not answer"; the run
    dropped every "not compared"."""
    stub = forum_copy(tmp_path, monkeypatch, {"ETag": '"abc"'})

    def busy(url, method="GET", extra_headers=None, **kw):
        raise urllib.error.HTTPError(url, 503, "busy", {}, io.BytesIO(b""))
    stub.open = busy
    code, out = run(ARGS)
    assert code == 0, out
    assert "the site did not answer" in out
    assert "did not answer" in record(tmp_path)["update_note"]
