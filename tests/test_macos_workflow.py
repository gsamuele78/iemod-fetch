"""macos.yml: no commit of main cancelled by the next, what got no runner run
later (ADR-0067), and the tool that says what that is."""
import json
import pathlib
import re
import subprocess
import sys

import pytest

yaml = pytest.importorskip("yaml")
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import macos_ran  # noqa: E402

TESTS, GUI = macos_ran.JOBS["tests"], macos_ran.JOBS["gui"]


@pytest.fixture(scope="module")
def workflow():
    text = (ROOT / ".github" / "workflows" / "macos.yml").read_text(encoding="utf-8")
    return yaml.safe_load(text)


def job(name, conclusion="success", runner=7):
    return {"name": name, "conclusion": conclusion, "runner_id": runner}


@pytest.mark.parametrize(("jobs", "tests", "gui"), [
    ([], True, True),
    ([job(TESTS), job(GUI)], False, False),
    ([job(TESTS, "failure"), job(GUI, "timed_out")], False, False),     # an answer all the same
    # run 51248174257, "failure" with no runner for either
    ([job(TESTS, "cancelled", 0), job(GUI, "cancelled", 0)], True, True),
    ([job(TESTS), job(GUI, "cancelled", 0)], False, True),              # one out of two
    # over its timeout-minutes, which GitHub calls "cancelled"; and still going
    ([job(TESTS, "cancelled"), job(GUI, None)], False, True),
    ([job(TESTS, "cancelled", 0), job(TESTS), job(GUI, "skipped", 0)], False, True)])
def test_a_job_is_run_until_a_runner_took_it_to_its_end(jobs, tests, gui):
    assert macos_ran.missing(jobs) == {"tests": tests, "gui": gui}


def test_it_asks_for_every_run_of_the_commit_but_a_pull_requests(monkeypatch, capsys):
    asked = []

    def gh(command, **_kwargs):
        path = command[-1]
        asked.append(path)
        if "/workflows/macos.yml/runs" in path:
            said = {"workflow_runs": [{"id": 1, "event": "push"}, {"id": 2, "event": "schedule"},
                                      {"id": 3, "event": "pull_request"}]}
        else:
            said = {"jobs": [job(TESTS)] if "/runs/2/" in path else [job(TESTS, "cancelled", 0)]}
        return subprocess.CompletedProcess(command, 0, json.dumps(said), "")
    monkeypatch.setattr(macos_ran.subprocess, "run", gh)
    assert macos_ran.main(["o/r", "abc"]) == 0
    assert capsys.readouterr().out == "tests=false\ngui=true\n"
    assert "head_sha=abc&branch=main" in asked[0] and len(asked) == 3


def test_every_page_is_read_and_too_many_is_said(monkeypatch):
    pages = {1: [{"id": 1, "event": "pull_request"}] * 100, 2: [{"id": 9, "event": "push"}]}

    def api(path, **_kwargs):
        page = int(path.rsplit("&page=", 1)[1])
        if "/workflows/" in path:
            return {"workflow_runs": pages.get(page, [])}
        return {"jobs": [job("another")] * 100 if page == 1 else [job(TESTS)]}
    monkeypatch.setattr(macos_ran, "api", api)
    assert macos_ran.missing(macos_ran.jobs_of("o/r", "abc")) == {"tests": False, "gui": True}
    monkeypatch.setattr(macos_ran, "api", lambda _path: {"jobs": [job(TESTS)] * 100})
    with pytest.raises(SystemExit, match="more than 20 pages"):
        macos_ran.listed("runs?x=y", "jobs")


def test_no_answer_from_github_is_not_taken_for_nothing_left(monkeypatch):
    monkeypatch.setattr(macos_ran.time, "sleep", lambda _s: None)
    monkeypatch.setattr(macos_ran.subprocess, "run",
                        lambda command, **_k: subprocess.CompletedProcess(command, 1, "", "502"))
    with pytest.raises(SystemExit, match="does not answer"):
        macos_ran.main(["o/r", "abc"])


def test_the_jobs_are_called_as_the_tool_looks_for_them(workflow):
    assert {workflow["jobs"]["test"]["name"], workflow["jobs"]["gui"]["name"]} == {TESTS, GUI}


def test_only_a_pull_requests_run_is_cancelled_by_the_next(workflow):
    rule = workflow["concurrency"]
    assert rule["group"] == "macos-${{ github.event_name == 'pull_request' && github.ref || github.sha }}"
    assert rule["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"


def test_the_schedule_is_spread_over_the_day_and_off_the_hour(workflow):
    (when,) = workflow[True]["schedule"]                # yaml 1.1 reads `on` as true
    minute, hours, *rest = when["cron"].split()
    hours = [int(h) for h in hours.split(",")]
    assert len(hours) == 4 and {b - a for a, b in zip(hours, hours[1:], strict=False)} == {6}
    assert int(minute) not in (0, 30) and rest == ["*", "*", "*"]


@pytest.mark.parametrize(("name", "output"), [("test", "tests"), ("gui", "gui")])
def test_only_the_schedule_asks_what_is_left(workflow, name, output):
    left, mac = workflow["jobs"]["left"], workflow["jobs"][name]
    assert left["if"] == "github.event_name == 'schedule'" and mac["needs"] == ["left"]
    # !cancelled(): without a status function a skipped `left` would skip it too
    assert re.sub(r"\s+", " ", mac["if"]) == (
        "${{ !cancelled() && (github.event_name != 'schedule' || "
        f"needs.left.outputs.{output} == 'true') }}}}")
    assert output in left["outputs"]


def test_reading_the_runs_is_the_one_permission_added(workflow):
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["jobs"]["left"]["permissions"] == {"contents": "read", "actions": "read"}
    assert not any("permissions" in workflow["jobs"][name] for name in ("test", "gui"))
