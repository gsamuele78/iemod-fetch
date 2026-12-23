"""packages.yml's gate: what it runs for, and what it lets through (ADR-0066)."""
import json
import pathlib
import re
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import packages_gate as gate  # noqa: E402

WORKFLOW = (ROOT / ".github" / "workflows" / "packages.yml").read_text(encoding="utf-8")


def jobs(**changed):
    names = dict.fromkeys((*gate.REQUIRED, "AppImage on fedora:latest"), "success")
    names.update(changed)
    return [{"name": name, "conclusion": how} for name, how in names.items() if how != "gone"]


@pytest.mark.parametrize(("names", "run"), [
    (["packaging/appimage/excludelist"], True), (["README.md", "iemod_fetch/net.py"], True),
    (["iemod_fetch_gui/pages/game.py"], True), (["tests/data/eetmock/EET/EET.tp2"], True),
    ([".github/workflows/release.yml"], True), (["requirements/runtime.txt"], True),
    (["README.md", "iemod_fetch/api.py"], False), ([], False)])
def test_it_runs_for_what_the_packages_are_made_of(names, run):
    assert gate.touched(names) is run


@pytest.mark.parametrize(("change", "run"), [
    (["mv", "packaging/x y.py", "other.py"], "true"), (["rm", "packaging/x y.py"], "true"),
    (["mv", "README.md", "READ.md"], "false")])
def test_a_file_moved_away_or_removed_is_touched(tmp_path, capsys, monkeypatch, change, run):
    """`git diff --name-only` names a moved file by its new place alone."""
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", *args], cwd=tmp_path, check=True,
                       capture_output=True)
    git("init", "-q")
    (tmp_path / "packaging").mkdir()
    (tmp_path / "packaging" / "x y.py").write_text("a line\n" * 20)
    (tmp_path / "README.md").write_text("another line\n" * 20)
    git("add", "-A")
    git("commit", "-qm", "one")
    git(*change)
    git("commit", "-qm", "two")
    monkeypatch.chdir(tmp_path)
    assert gate.main(["touched", "HEAD^1", "HEAD"]) == 0
    assert capsys.readouterr().out == f"run={run}\n"


def test_every_path_named_is_there():
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                             check=False).stdout.split("\n")
    if tracked == [""]:
        pytest.skip("not a git checkout")
    for path in gate.PATHS:
        assert any(gate.fnmatch.fnmatchcase(name, path) for name in tracked), path


def test_an_informational_job_may_fail():
    well, lines = gate.verdict(jobs(**{"AppImage on fedora:latest": "failure"}))
    assert well and "- AppImage on fedora:latest: failure (informational)" in lines


@pytest.mark.parametrize("name", gate.REQUIRED)
@pytest.mark.parametrize("how", ["failure", "cancelled", "skipped", None, "gone"])
def test_a_required_job_that_did_not_end_well_stops_it(name, how):
    assert not gate.verdict(jobs(**{name: how}))[0]


def test_its_exit_status_is_the_verdict(tmp_path, capsys):
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps({"jobs": jobs()}))
    assert gate.main(["verdict", str(path)]) == 0
    path.write_text(json.dumps({"jobs": jobs(**{"Windows installer": "failure"})}))
    assert gate.main(["verdict", str(path)]) == 1
    assert "Windows installer: **failure** (required)" in capsys.readouterr().out


def test_the_workflow_has_the_jobs_by_these_names():
    """A job renamed there would be "did not run" here, on every pull request."""
    names = re.findall(r"(?m)^    name: (.+)$", WORKFLOW)
    images = re.findall(r'"([a-z/]+:[a-z0-9.]+)"', WORKFLOW)
    made = {name for name in names if "${{" not in name} | {f"AppImage on {i}" for i in images}
    assert {*gate.REQUIRED, gate.GATE} <= made
    assert "    paths:" not in WORKFLOW                 # see tools/packages_gate.py
