"""The lockfile path: promote what a run observed back into the manifest."""
import json

from iemod_fetch.manifest import parse_manifest
from iemod_fetch.pinning import build_pinned_manifest
from iemod_fetch.report import Record, Status


def manifest():
    return parse_manifest({"mods": [
        {"name": "DLC Merger", "tp2": "DlcMerger", "github": "Argent77/A7-DlcMerger",
         "url": "https://github.com/Argent77/A7-DlcMerger/releases"},
        {"name": "Southern Edge", "tp2": "SouthernEdge",
         "url": "https://downloads.weaselmods.net/download/southern-edge/"}]})


def test_a_completed_run_pins_tag_asset_and_digest():
    records = [Record("DlcMerger", Status.OK, "installed", source_key="DlcMerger",
                      url="https://github.com/o/r/releases/download/v1.4/DlcMerger.iemod",
                      sha256="ab" * 32, version="v1.4", origin="release-asset")]
    payload = build_pinned_manifest(manifest(), records)
    entry = payload["mods"][0]
    assert entry["release_tag"] == "v1.4"
    assert entry["asset"] == "DlcMerger.iemod"
    assert entry["sha256"] == "ab" * 32
    assert payload["pinned_entries"] == 1


def test_the_pinned_output_is_still_a_valid_manifest():
    """A lockfile that the tool cannot read back would be useless."""
    records = [Record("DlcMerger", Status.OK, "", source_key="DlcMerger",
                      url="https://github.com/o/r/releases/download/v1/DlcMerger.iemod",
                      sha256="cd" * 32, version="v1", origin="release-asset")]
    payload = build_pinned_manifest(manifest(), records)
    reparsed = parse_manifest(json.loads(json.dumps(payload)))
    assert reparsed.sources["dlcmerger"].sha256 == "cd" * 32
    assert reparsed.sources["dlcmerger"].release_tag == "v1"


def test_unpinned_entries_are_marked_not_silently_dropped():
    payload = build_pinned_manifest(manifest(), [])
    assert len(payload["mods"]) == 2
    assert payload["pinned_entries"] == 0 and payload["unpinned_entries"] == 2
    assert all("NOT PINNED" in m["notes"] for m in payload["mods"])


def test_a_source_snapshot_is_not_pinned_as_an_asset():
    records = [Record("DlcMerger", Status.OK, "", source_key="DlcMerger",
                      url="https://api.github.com/repos/o/r/zipball/v1",
                      sha256="ef" * 32, version="v1", origin="source-snapshot")]
    entry = build_pinned_manifest(manifest(), records)["mods"][0]
    assert "asset" not in entry            # zipball basename is not a stable filename
    assert entry["sha256"] == "ef" * 32


def test_a_tags_archive_is_pinned_by_its_address_not_by_a_release_tag():
    """ADR-0083: a tag with no release - pinned as `release_tag` the resolver
    would ask for a release that is not there."""
    url = "https://github.com/o/r/archive/refs/tags/v2.0.zip"
    records = [Record("DlcMerger", Status.OK, "", source_key="DlcMerger", url=url,
                      sha256="ab" * 32, version="v2.0", origin="tag-snapshot")]
    entry = build_pinned_manifest(manifest(), records)["mods"][0]
    assert entry["url"] == url and entry["sha256"] == "ab" * 32
    assert "release_tag" not in entry and "asset" not in entry
    # the mod's `github` is not this copy's: never asked for its latest release
    assert "github" not in entry


def test_a_dry_run_pins_the_tag_but_not_the_digest():
    records = [Record("DlcMerger", Status.PLANNED, "", source_key="DlcMerger",
                      url="https://github.com/o/r/releases/download/v2/DlcMerger.iemod",
                      version="v2", origin="release-asset")]
    entry = build_pinned_manifest(manifest(), records)["mods"][0]
    assert entry["release_tag"] == "v2" and entry["asset"] == "DlcMerger.iemod"
    assert "sha256" not in entry and "NOT PINNED" in entry["notes"]


def test_state_file_fills_in_mods_that_were_skipped_this_run():
    records = [Record("DlcMerger", Status.SKIPPED, "already installed",
                      source_key="DlcMerger")]
    state = {"dlcmerger": {"sha256": "12" * 32, "version": "v9"}}
    entry = build_pinned_manifest(manifest(), records, state=state)["mods"][0]
    assert entry["sha256"] == "12" * 32 and entry["release_tag"] == "v9"


def test_existing_manifest_pins_survive_a_run_that_pinned_nothing():
    base = parse_manifest({"mods": [{"name": "X", "tp2": "x", "github": "o/r",
                                     "sha256": "aa" * 32, "release_tag": "v1",
                                     "asset": "x.iemod"}]})
    entry = build_pinned_manifest(base, [])["mods"][0]
    assert entry["sha256"] == "aa" * 32 and entry["asset"] == "x.iemod"


def test_a_run_pins_the_tag_it_came_as_not_the_tp2s_version(tmp_path, monkeypatch):
    """Review of #197, on main for GitHub too: tag `v8.0`, tp2 VERSION "8.0"
    - a manifest pinned to "8.0" did not resolve again."""
    import io
    import json
    import zipfile

    from test_discovery_end_to_end import DiscoveryStub, make, run

    url = "https://github.com/o/fa/releases/download/v8.0/fa.zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("fa/fa.tp2", 'BACKUP ~x~\nAUTHOR ~a~\nVERSION ~8.0~\nBEGIN ~c~\n')
    stub = DiscoveryStub({}, {"o/fa": {"tag_name": "v8.0", "assets": [
        {"name": "fa.zip", "browser_download_url": url}]}}, {url: buf.getvalue()})
    make(tmp_path, monkeypatch, stub, "~fa\\fa.tp2~ #0 #0 // x\n",
         {"mods": [{"tp2": "fa", "name": "fa", "github": "o/fa"}]})
    args = ["-w", "WeiDU.log", "-t", "Mods", "--no-discovery",
            "--emit-pinned-manifest", "pinned.json"]
    for _again in range(2):                  # installed, then found on disk
        code, out = run(args)
        assert code == 0, out
        entry = json.loads((tmp_path / "pinned.json").read_text())["mods"][0]
        assert (entry["release_tag"], entry["asset"]) == ("v8.0", "fa.zip")
