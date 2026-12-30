"""A diagnostic report read as a stranger's file, and planned again (ADR-0089)."""
import json
import os
import pathlib
import sys
import zipfile

import pytest

from iemod_fetch import api

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import report_replay as replay  # noqa: E402

MOCK = ROOT / "tests" / "data" / "eetmock"
SOURCES = {"order_catalogue": str(ROOT / "tests" / "data" / "krion"),
           "rules": [str(MOCK / "rules")]}
MANIFEST = json.dumps({"v": 1, "versions": {"iemod-fetch": "4.5.0", "os": "Ubuntu 24.04"}})


def pack(path, files):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return str(path)


@pytest.fixture
def report(tmp_path):
    """A report of the mock EET, planned as the wizard plans it."""
    project = tmp_path / "project"
    project.mkdir()
    found = api.import_selection(str(MOCK / "WeiDU.log"), "EET")
    chosen = [(tp2, number) for tp2, number in found["chosen"]] or [
        tuple(name.rsplit(" #", 1)) for name in found["unmatched"]]
    chosen = [(tp2, int(number)) for tp2, number in chosen]
    api.save_selection(str(project), "EET", chosen, order_catalogue=SOURCES["order_catalogue"])
    api.write_install_plan("EET", chosen, folder=str(project), data_dir=str(tmp_path / "none"),
                           target=str(tmp_path / "Mods"), **SOURCES)
    plan = project / "install-plan"
    return {"manifest.json": MANIFEST,
            "selection.json": (project / "selection.json").read_text(encoding="utf-8"),
            **{f"plan/{name}": (plan / name).read_text(encoding="utf-8")
               for name in ("WeiDU-BGEE.log", "WeiDU.log") if (plan / name).is_file()}}


def test_the_same_data_plans_the_same_order(tmp_path, report):
    found = replay.read(pack(tmp_path / "r.zip", report))
    lines = replay.replay(found, str(tmp_path / "none"), **SOURCES)
    assert any("WeiDU.log: the same order" in line for line in lines), lines
    assert not any("not the same" in line for line in lines)


def test_where_the_order_differs_is_said(tmp_path, report):
    lines = report["plan/WeiDU.log"].splitlines(keepends=True)
    parts = [n for n, line in enumerate(lines) if line.startswith("~")]
    lines[parts[0]], lines[parts[-1]] = lines[parts[-1]], lines[parts[0]]
    report["plan/WeiDU.log"] = "".join(lines) + "~GONE/GONE.TP2~ #0 #3 // x\n"
    said = "\n".join(replay.replay(replay.read(pack(tmp_path / "r.zip", report)),
                                   str(tmp_path / "none"), **SOURCES))
    assert "not the same" in said and "only then: gone/gone.tp2 #3" in said
    assert "first difference at 1:" in said


def test_a_selection_that_cannot_be_read_is_said(tmp_path, report):
    report["selection.json"] = '{"schema_version": 99}'
    lines = replay.replay(replay.read(pack(tmp_path / "r.zip", report)), None)
    assert len(lines) == 1 and lines[0].startswith("could not be planned again")
    del report["selection.json"]
    assert "nothing to plan" in replay.replay(replay.read(pack(tmp_path / "s.zip", report)), None)[0]


# --------------------------------------------------------- a stranger's zip
def test_only_known_names_are_read_and_nothing_is_unpacked(tmp_path):
    files = {"manifest.json": MANIFEST, "../../evil.py": "x", "/etc/passwd": "x",
             "plan/../selection.json": "x", "selection.json": "{}"}
    before = sorted(os.listdir(tmp_path))
    assert set(replay.read(pack(tmp_path / "r.zip", files))) == {"manifest.json", "selection.json"}
    assert sorted(os.listdir(tmp_path)) == [*before, "r.zip"]


def test_a_file_that_unpacks_to_too_much_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "EACH", 1000)
    with pytest.raises(replay.NotAReport, match="over"):
        replay.read(pack(tmp_path / "r.zip", {"manifest.json": "0" * 10_000}))


def test_what_is_not_a_report_is_said(tmp_path, capsys):
    path = tmp_path / "r.zip"
    path.write_bytes(b"not a zip")
    assert replay.main([str(path)]) == 0            # said, and no "run failed" to the player
    assert replay.main([pack(tmp_path / "n.zip", {"x": "y"})]) == 0
    assert replay.main([pack(tmp_path / "m.zip", {"manifest.json": "", **{
        f"{n}": "" for n in range(70)}})]) == 0
    out = capsys.readouterr().out
    assert out.count("not read: ") == 3


def test_a_file_twice_or_encrypted_is_refused(tmp_path):
    path = tmp_path / "t.zip"
    with zipfile.ZipFile(path, "w") as archive, pytest.warns(UserWarning, match="Duplicate"):
        archive.writestr("manifest.json", MANIFEST)
        archive.writestr("manifest.json", "{}")
    with pytest.raises(replay.NotAReport, match="twice"):
        replay.read(str(path))
    data = bytearray(pathlib.Path(pack(tmp_path / "e.zip", {"manifest.json": MANIFEST})).read_bytes())
    data[data.index(b"PK\x01\x02") + 8] |= 1           # the flag of an encrypted file
    (tmp_path / "e.zip").write_bytes(data)
    with pytest.raises(replay.NotAReport, match="encrypted"):
        replay.read(str(tmp_path / "e.zip"))


def test_a_number_too_long_to_read_is_said(tmp_path, report):
    report["plan/WeiDU.log"] += f"~x/x.tp2~ #0 #{'9' * 5000} // x\n"
    lines = replay.replay(replay.read(pack(tmp_path / "r.zip", report)), None, **SOURCES)
    assert len(lines) == 1 and lines[0].startswith("could not be planned again")


def test_what_is_shown_has_an_end():
    components = [{"tp2": "x" * 999, "component": n, "status": f"s{n}" * 99} for n in range(9000)]
    components += [{**c, "status": "not installed (errors)", "errors": ["e" * 999] * 99}
                   for c in components]
    shown = replay.summary({"manifest.json": MANIFEST,
                            "plan/results.json": json.dumps({"components": components})})
    assert len("\n".join(shown)) < 30_000
    assert len(replay.compare([("x" * 999, n) for n in range(9000)], [])) < 50


def test_a_path_is_shown_whole():
    assert replay.said("eet/EET_end.tp2 #0: C:\\Games\\BG2 (x86)") == \
        "eet/EET_end.tp2 #0: C:\\Games\\BG2 (x86)"


def test_a_damaged_zip_is_said(tmp_path):
    path = pathlib.Path(pack(tmp_path / "r.zip", {"manifest.json": MANIFEST * 50}))
    data = bytearray(path.read_bytes())
    data[60:80] = bytes(20)
    path.write_bytes(data)
    with pytest.raises(replay.NotAReport):
        replay.read(str(path))


def test_what_a_page_obeys_is_not_printed(tmp_path, capsys):
    odd = "a\n```\n<img src=x> ${{ x }} \x1b[31m::error::y | [l](u)"
    files = {"manifest.json": json.dumps({"versions": {odd: odd}}),
             "plan/run.json": json.dumps({"state": odd, "returncode": [odd]}),
             "plan/results.json": json.dumps({"components": ["x", {
                 "tp2": odd, "component": odd, "name": odd, "status": "not installed (errors)",
                 "errors": [odd]}]})}
    assert replay.main([pack(tmp_path / "r.zip", files)]) == 0
    out = capsys.readouterr().out
    assert out.count("```") == 2 and out.startswith("```text\n") and out.endswith("```\n")
    assert not set("<>$[]|\x1b{}") & set(out)
    assert not any(line.lstrip().startswith("::") for line in out.splitlines())


ODD_LOG = "~a```<img>/x.tp2~ #0 #1 // x\n"


def test_what_a_page_obeys_is_not_printed_of_the_order_either(tmp_path, report):
    report["plan/WeiDU.log"] = ODD_LOG + report["plan/WeiDU.log"]
    shown = "\n".join(replay.replay(replay.read(pack(tmp_path / "r.zip", report)),
                                    str(tmp_path / "none"), **SOURCES))
    assert "only then: a" in shown and "first difference at 1: a" in shown
    assert not set("<>`") & set(shown)
    odd = [("a```<img>/x.tp2", 1)]
    assert not set("<>`") & set("\n".join(replay.compare([("b", 1)], odd)))      # only now


def test_what_a_page_obeys_is_not_printed_of_an_error(tmp_path, report, monkeypatch):
    def fails(*_args, **_kwargs):
        raise ValueError(ODD_LOG)
    monkeypatch.setattr(api, "write_install_plan", fails)
    shown, = replay.replay(replay.read(pack(tmp_path / "r.zip", report)), None, **SOURCES)
    assert shown.startswith("could not be planned again: ") and "img" in shown
    assert not set("<>`") & set(shown)


def test_more_ways_to_end_than_ours_are_said_to_be_there():
    def line(kinds):
        return next(line for line in replay.summary({
            "manifest.json": MANIFEST, "plan/results.json": json.dumps(
                {"components": [{"status": f"s{n}"} for n in range(kinds)]})})
            if line.startswith("components: "))
    assert line(13).endswith(", and others") and "others" not in line(12)


def test_json_that_is_not_what_it_should_be_does_not_stop_it():
    for text in ("[]", "null", "[" * 100_000, '{"versions": 3, "components": {"a": 1}}'):
        assert replay.summary({"manifest.json": text, "plan/run.json": text,
                               "plan/results.json": text})
