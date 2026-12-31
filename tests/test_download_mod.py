"""
A mod downloaded to see its components (ADR-0097): the wizard's own download,
of one mod that no selection names, and its row of the list made again.
"""
import io
import json
import os
import threading
import time
import zipfile

import pytest

from iemod_fetch import api
from iemod_fetch.errors import ConfigError, HttpStatusError

from test_cli_end_to_end import StubClient

ZIP = "https://github.com/o/new/releases/download/v2/new.zip"
TP2 = "BACKUP ~x~\nAUTHOR ~y~\nVERSION ~2.0~\nBEGIN ~First~\nBEGIN ~Second~\n"
KRION = os.path.join(os.path.dirname(__file__), "data", "krion")


def packed(folder):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(f"{folder}/setup-{folder}.tp2", TP2)
    return out.getvalue()


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project with one mod chosen, and `new`, which nobody describes."""
    lcc = tmp_path / "lcc.json"
    lcc.write_text(json.dumps({"mods": [
        {"id": 1, "name": "Chosen", "tp2": "ub", "urls": []},
        {"id": 2, "name": "New one", "tp2": "new", "games": ["bg2ee"],
         "urls": ["https://github.com/o/new"]},
        {"id": 3, "name": "By hand", "tp2": "gated", "urls": []}]}))
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / api.PROJECT_FILE).write_text(
        f"[iemod-fetch]\ncatalogue = {lcc}\nno_update_data = true\n"
        "no_default_data = true\nno_discovery = true\n")
    api.save_selection(str(folder), "BG2EE", [("ub/setup-ub.tp2", 0)],
                       data_dir=str(tmp_path / "no-cache"))
    stub = StubClient(
        releases={"o/new": {"tag_name": "v2", "assets": [
            {"name": "new.zip", "browser_download_url": ZIP}]}},
        blobs={ZIP: packed("new")})
    monkeypatch.setattr(api, "HttpClient", lambda **kw: stub)
    monkeypatch.setattr(api, "resolve_credential",
                        lambda **kw: type("C", (), {"token": None, "describe":
                                                    lambda self: "anonymous"})())
    monkeypatch.chdir(tmp_path)
    return folder, stub, str(lcc)


def state(folder):
    return json.loads((folder / "Mods" / ".iemod-fetch-state.json").read_text())["mods"]


def test_that_mod_alone_is_downloaded_and_the_selection_is_not_touched(project):
    folder, stub, _lcc = project
    before = (folder / api.SELECTION_FILE).read_bytes()
    events = []
    record = api.download_mod(str(folder), "new", on_event=events.append)
    assert (record["status"], record["folder"], record["try_after"]) == ("ok", "new", None)
    assert stub.downloaded == [ZIP] and (folder / "Mods/new/setup-new.tp2").is_file()
    assert {e["folder"] for e in events if e["event"] == "mod_started"} == {"new"}
    assert (folder / api.SELECTION_FILE).read_bytes() == before
    assert set(state(folder)) == {"new"}


def test_it_needs_no_selection(project):
    folder, _stub, _lcc = project
    (folder / api.SELECTION_FILE).unlink()
    assert api.download_mod(str(folder), "new")["status"] == "ok"
    assert not (folder / api.SELECTION_FILE).exists()


def test_chosen_afterwards_it_is_not_downloaded_again(project):
    folder, stub, _lcc = project
    api.download_mod(str(folder), "new")
    seen = state(folder)
    api.save_selection(str(folder), "BG2EE", [("new/setup-new.tp2", 1)])
    record, = api.download_selection(str(folder))["records"]
    assert record["status"] == "skipped" and stub.downloaded == [ZIP]
    assert state(folder) == seen


def test_its_record_is_the_one_a_download_of_the_selection_writes(project, tmp_path):
    folder, _stub, _lcc = project
    api.download_mod(str(folder), "new")
    one = state(folder)["new"]
    other = tmp_path / "other"
    other.mkdir()
    (other / api.PROJECT_FILE).write_bytes((folder / api.PROJECT_FILE).read_bytes())
    api.save_selection(str(other), "BG2EE", [("new/setup-new.tp2", 0)])
    api.download_selection(str(other))
    two = state(other)["new"]
    assert {**one, "installed_at": ""} == {**two, "installed_at": ""}


def test_a_file_saved_by_hand_is_taken_and_held_to_the_checks(project, tmp_path):
    folder, stub, _lcc = project
    assert api.download_mod(str(folder), "gated")["status"] == "manual"
    wrong, right = tmp_path / "wrong.zip", tmp_path / "right.zip"
    wrong.write_bytes(packed("tweaks"))
    right.write_bytes(packed("gated"))
    record = api.download_mod(str(folder), "gated", supplied=str(wrong))
    assert record["status"] == "failed" and not (folder / "Mods/gated").exists()
    assert api.download_mod(str(folder), "gated", supplied=str(right))["status"] == "ok"
    assert stub.downloaded == []
    with pytest.raises(ConfigError, match="is not a file"):
        api.download_mod(str(folder), "gated", supplied=str(tmp_path / "none.zip"))


def test_githubs_limit_says_when_to_try_again(project, monkeypatch):
    folder, stub, _lcc = project
    at = int(time.time()) + 1800
    when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))

    def refused(url):
        raise HttpStatusError(url, 403, f"GitHub API rate limit exhausted (resets {when}); a token "
                              "raises the limit from 60 to 5000 requests an hour")
    monkeypatch.setattr(stub, "get_json", refused)
    record = api.download_mod(str(folder), "new")
    assert record["status"] != "ok"
    assert record["try_after"] == time.strftime("%H:%M", time.localtime(at))


@pytest.mark.parametrize("detail, said", [
    ("x (resets unknown); y", None), ("gitlab.com's request limit: try again after 21:40", "21:40"),
    ("gitlab.com's request limit: try again after a few minutes", "a few minutes"),
    ("GitHub's secondary rate limit: it asks to wait 90 s; run again later", "a few minutes"),
    ("403 - refused with no quota header: GitHub's secondary rate limit (wait), or a proxy", None),               # it may be anything: not said
    ("404 not found", None), ("GitHub API rate limit exhausted (resets unknown); y", "an hour")])
def test_when_to_try_again_by_what_the_server_said(detail, said):
    assert api._try_after(detail) == said


def test_stopped_it_leaves_nothing(project):
    folder, stub, _lcc = project
    cancel = threading.Event()
    cancel.set()
    assert api.download_mod(str(folder), "new", cancel=cancel)["status"] == "cancelled"
    assert stub.downloaded == [] and not (folder / "Mods/new").exists()


@pytest.mark.parametrize("name", ["", "../out", "a/b"])
def test_a_name_that_is_no_folder_is_refused(project, name):
    with pytest.raises(ConfigError):
        api.download_mod(str(project[0]), name)


def test_its_row_alone_is_read_again(project, tmp_path, monkeypatch):
    folder, _stub, lcc = project
    target = str(folder / "Mods")
    asked = {"target": target, "catalogues": [lcc], "data_dir": str(tmp_path / "no")}
    listed = {m["key"]: m for m in api.mod_choices("BG2EE", **asked)}
    assert listed["new"]["tp2s"] == []
    api.download_mod(str(folder), "new")
    (folder / "Mods/ub").mkdir()
    (folder / "Mods/ub/setup-ub.tp2").write_text(TP2)
    read = []
    real = api._text_under
    monkeypatch.setattr(api, "_text_under", lambda root, path: read.append(path) or real(root, path))
    row = api.mod_choice("BG2EE", "new", **asked)
    assert read and not [path for path in read if path.startswith("ub")]
    assert [c["name"] for t in row["tp2s"] for c in t["components"]] == ["First", "Second"]
    assert row == next(m for m in api.mod_choices("BG2EE", **asked) if m["key"] == "new")
    assert api.mod_choice("BG2EE", "nobody", **asked) is None


def test_downloaded_and_not_chosen_it_is_in_no_plan(project, tmp_path):
    folder, _stub, _lcc = project
    api.download_mod(str(folder), "new")
    plan = api.selection_plan("BG2EE", [("ub/setup-ub.tp2", 0)], folder=str(folder),
                              order_catalogue=KRION, data_dir=str(tmp_path / "no"))
    assert "setup-ub" in json.dumps(plan) and "setup-new" not in json.dumps(plan)


def test_a_download_of_the_selection_is_still_checked_after(project, monkeypatch):
    """Of some of its mods too; one mod by name is not: nothing is chosen of it."""
    folder, _stub, _lcc = project
    seen = []
    monkeypatch.setattr(api, "_analyse", lambda *_args: seen.append(1) or ([], None, None))
    api.download_selection(str(folder), only=["ub"])
    assert seen == [1]
    api.download_mod(str(folder), "new")
    assert seen == [1]


@pytest.mark.parametrize("line", ["", "all_manifest_entries = true\n"])
def test_with_a_manifest_the_other_mods_in_it_are_not_downloaded(project, line):
    folder, stub, _lcc = project
    (folder / "mods.json").write_text(json.dumps({"mods": [
        {"name": n, "tp2": n, "github": "o/new", "url": "https://github.com/o/new"}
        for n in ("new", "another")]}))
    with open(folder / api.PROJECT_FILE, "a", encoding="utf-8") as fh:
        fh.write("manifest = mods.json\n" + line)
    assert api.download_mod(str(folder), "new")["status"] == "ok"
    assert stub.downloaded == [ZIP] and set(state(folder)) == {"new"}
