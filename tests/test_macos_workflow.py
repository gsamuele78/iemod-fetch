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

INTEL, TESTS, GUI = (macos_ran.JOBS[key] for key in ("intel", "tests", "gui"))
MACS = {"intel": "intel", "test": "tests", "gui": "gui"}      # the job: its output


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
    # over its timeout-minutes, which GitHub calls "cancelled": the runner stopped,
    # since a test that hangs ends as a failure; and still going
    ([job(TESTS, "cancelled"), job(GUI, None)], True, True),
    ([job(TESTS, "cancelled", 0), job(TESTS), job(GUI, "skipped", 0)], False, True)])
def test_a_job_is_run_until_a_runner_took_it_to_its_end(jobs, tests, gui):
    assert macos_ran.missing(jobs) == {"intel": True, "tests": tests, "gui": gui}


def test_each_architecture_is_counted_by_itself():
    assert macos_ran.missing([job(INTEL, "failure")]) == {"intel": False, "tests": True, "gui": True}
    assert macos_ran.missing([job(TESTS), job(GUI)])["intel"] is True


def test_a_runner_that_always_stops_is_let_go_after_three():
    stopped = job(INTEL, "cancelled")
    assert macos_ran.missing([stopped] * 2)["intel"] is True
    assert macos_ran.missing([stopped] * 3) == {"intel": False, "tests": True, "gui": True}
    # one that never had a runner cost nothing, and is asked for as before
    assert macos_ran.missing([job(INTEL, "cancelled", 0)] * 9)["intel"] is True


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
    assert capsys.readouterr().out.splitlines() == ["intel=true", "tests=false", "gui=true"]
    assert "head_sha=abc&branch=main" in asked[0] and len(asked) == 3


def test_every_page_is_read_and_too_many_is_said(monkeypatch):
    pages = {1: [{"id": 1, "event": "pull_request"}] * 100, 2: [{"id": 9, "event": "push"}]}

    def api(path, **_kwargs):
        page = int(path.rsplit("&page=", 1)[1])
        if "/workflows/" in path:
            return {"workflow_runs": pages.get(page, [])}
        return {"jobs": [job("another")] * 100 if page == 1 else [job(TESTS)]}
    monkeypatch.setattr(macos_ran, "api", api)
    assert macos_ran.missing(macos_ran.jobs_of("o/r", "abc")) == {
        "intel": True, "tests": False, "gui": True}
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
    assert {MACS[name]: mac["name"] for name, mac in workflow["jobs"].items()
            if name != "left"} == macos_ran.JOBS


def test_one_job_on_intel_for_all_and_two_on_arm64_for_main(workflow):
    """One on Intel: of two at once a runner stopped, three times of three."""
    jobs = workflow["jobs"]
    assert {name: jobs[name]["runs-on"] for name in MACS} == {
        "intel": "macos-26-intel", "test": "macos-latest", "gui": "macos-latest"}
    assert "pull_request" not in jobs["intel"]["if"]
    for name in ("test", "gui"):
        assert "!cancelled() && github.event_name != 'pull_request' && (" in jobs[name]["if"]


def test_intel_runs_what_the_two_on_arm64_do_and_the_wizards_whatever_the_suite_found(workflow):
    def pytests(name):
        return [step for step in workflow["jobs"][name]["steps"] if "pytest" in step.get("run", "")]
    suite, gui = pytests("intel")
    assert [suite["run"], gui["run"]] == [pytests(name)[0]["run"] for name in ("test", "gui")]
    assert gui["env"] == workflow["jobs"]["gui"]["env"]
    steps = workflow["jobs"]["intel"]["steps"]
    assert all(step["if"] == "${{ !cancelled() }}" for step in steps[steps.index(suite) + 1:])


def test_only_a_pull_requests_run_is_cancelled_by_the_next(workflow):
    rule = workflow["concurrency"]
    assert rule["group"] == "macos-${{ github.event_name == 'pull_request' && github.ref || github.sha }}"
    assert rule["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"


def test_the_schedule_asks_every_two_hours_and_off_the_hour(workflow):
    """More than is wanted: GitHub starts about 2 of 4 a day here (ADR-0067)."""
    (when,) = workflow[True]["schedule"]                # yaml 1.1 reads `on` as true
    minute, hours, *rest = when["cron"].split()
    assert hours == "*/2"
    assert int(minute) not in (0, 30) and rest == ["*", "*", "*"]


@pytest.mark.parametrize(("name", "output"), MACS.items())
def test_only_the_schedule_asks_what_is_left(workflow, name, output):
    left, mac = workflow["jobs"]["left"], workflow["jobs"][name]
    assert left["if"] == "github.event_name == 'schedule'" and mac["needs"] == ["left"]
    # !cancelled(): without a status function a skipped `left` would skip it too
    said = re.sub(r"\s+", " ", mac["if"])
    assert said.startswith("${{ !cancelled() && ")
    assert said.endswith("(github.event_name != 'schedule' || needs.left.result == 'success' && "
                         f"needs.left.outputs.{output} == 'true') }}}}")
    assert output in left["outputs"]


def test_reading_the_runs_is_the_one_permission_added(workflow):
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["jobs"]["left"]["permissions"] == {"contents": "read", "actions": "read"}
    assert not any("permissions" in workflow["jobs"][name] for name in MACS)


@pytest.mark.parametrize("name", MACS)
def test_a_test_that_hangs_says_where_before_the_job_is_stopped(workflow, name):
    """Three jobs stopped at their timeout on 2026-12-24 left no log."""
    mac = workflow["jobs"][name]
    runs = [step["run"] for step in mac["steps"] if "pytest" in step.get("run", "")]
    for run in runs:
        held = int(re.search(r"-o faulthandler_timeout=(\d+)", run)[1])
        assert "-o faulthandler_exit_on_timeout=true" in run
        assert held * 2 < mac["timeout-minutes"] * 60
