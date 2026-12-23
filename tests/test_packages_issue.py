"""The issue a failed test of the published packages opens (ADR-0066, amendment)."""
import json
import pathlib
import re
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import packages_gate as gate  # noqa: E402
import packages_issue as report  # noqa: E402

RUN = "https://github.com/o/r/actions/runs/1"
TITLE = "The published packages of v9 fail on a player's system"


@pytest.fixture
def github(monkeypatch):
    """The repository: whether its Issues are on, the open ones by pages, how
    many calls fail first, and what was written."""
    state = {"on": True, "issues": [], "written": [], "fail": 0, "asked": 0}

    def api(*args):
        state["asked"] += 1
        if state["fail"]:
            state["fail"] -= 1
            raise OSError("gh api: HTTP 502\nbad gateway")
        if args == ("repos/o/r",):
            return {"has_issues": state["on"]}
        if "GET" in args:
            assert f"creator={report.BOT}" in args and "state=open" in args
            page = int(args[-1].removeprefix("page="))
            return state["issues"][(page - 1) * report.PAGE:page * report.PAGE]
        state["written"].append(args)
        return {"number": 7}
    monkeypatch.setattr(report, "api", api)
    monkeypatch.setattr(report, "WAIT", 0)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    return state


def ended(tmp_path, **changed):
    names = dict.fromkeys((*gate.REQUIRED, "AppImage on fedora:latest"), "success")
    names.update({"An issue when a release's packages fail": None, **changed})
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps({"jobs": [{"name": name, "conclusion": how}
                                         for name, how in names.items()]}))
    return str(path)


def test_nothing_is_said_when_all_is_well(github, tmp_path, capsys):
    path = ended(tmp_path, **{"AppImage on ubuntu:latest": "skipped"})
    assert report.main([path, "v9", RUN]) == 0
    assert not github["written"] and "no issue" in capsys.readouterr().out


def test_an_informational_job_opens_one_too(github, tmp_path):
    path = ended(tmp_path, **{"AppImage on fedora:latest": "failure", gate.GATE: "failure",
                              "Windows installer": "cancelled"})
    assert report.main([path, "v9", RUN]) == 0
    (where, _, title, _, body), = github["written"]
    assert where == "repos/o/r/issues" and title == f"title={TITLE}"
    assert RUN in body and "- AppImage on fedora:latest: **failure**\n" in body
    assert "- Windows installer: **cancelled** (required)\n" in body and f"- {gate.GATE}: **failure**\n" in body


def test_the_gate_alone_is_enough(github, tmp_path):
    """Red because a required job did not run at all."""
    report.main([ended(tmp_path, **{gate.GATE: "failure"}), "v9", RUN])
    assert len(github["written"]) == 1


def test_with_issues_off_it_is_red_and_says_what_to_do(github, tmp_path, capsys):
    """As in a fork until they are turned on, where the POST answers 410."""
    github["on"] = False
    assert report.main([ended(tmp_path, **{"Windows installer": "failure"}), "v9", RUN]) == 1
    out = capsys.readouterr().out
    assert re.search(r"(?m)^::error title=No issue opened::Issues are off .*Settings → General "
                     "→ Features$", out)
    assert "- Windows installer: **failure**" in out and not github["written"]
    assert report.main([ended(tmp_path), "v9", RUN]) == 0      # nothing to say: not red


def test_githubs_bad_moment_is_tried_again(github, tmp_path, capsys):
    failed = ended(tmp_path, **{"Windows installer": "failure"})
    github["fail"] = report.TRIES - 1
    assert report.main([failed, "v9", RUN]) == 0
    assert len(github["written"]) == 1
    github.update(fail=99, asked=0)
    assert report.main([failed, "v9", RUN]) == 1
    assert github["asked"] == report.TRIES
    out = capsys.readouterr().out
    assert "::error title=No issue opened::" in out and "gh api: HTTP 502 bad gateway\n" in out


def test_the_open_issue_is_found_past_the_first_page(github, tmp_path):
    github["issues"] = [{"number": n, "title": f"another {n}"} for n in range(report.PAGE)]
    github["issues"].append({"number": 500, "title": TITLE})
    report.main([ended(tmp_path, **{"Windows installer": "failure"}), "v9", RUN])
    (where, *_), = github["written"]
    assert where == "repos/o/r/issues/500/comments"


def test_it_says_to_read_the_cause_first_and_closes_nothing(github, tmp_path):
    """A mirror that is down is no fault of the packages: a person decides."""
    failed = ended(tmp_path, **{"Windows installer": "failure"})
    report.main([failed, "v9", RUN])
    github["issues"] = [{"number": 5, "title": TITLE}]
    report.main([failed, "v9", RUN])
    report.main([ended(tmp_path), "v9", RUN])             # well again: still open
    opened, commented = github["written"]
    for written in (opened, commented):
        assert "Read the cause in the job's log first." in written[-1]
        assert not any("state" in part or part in ("PATCH", "PUT", "DELETE")
                       for part in written[:-1])


def test_the_next_failure_is_a_comment_on_it(github, tmp_path, capsys):
    github["issues"] = [{"number": 3, "title": "another"},
                        {"number": 4, "title": TITLE, "pull_request": {}},
                        {"number": 5, "title": TITLE}]
    report.main([ended(tmp_path, **{"Windows installer": "failure"}), "v9", RUN])
    (where, *_), = github["written"]
    assert where == "repos/o/r/issues/5/comments"
    assert "commented on #5" in capsys.readouterr().out


def test_only_that_job_may_write_issues():
    text = (ROOT / ".github" / "workflows" / "packages.yml").read_text(encoding="utf-8")
    assert len(re.findall(r"(?m)^\s+issues: write$", text)) == 1
    job = text.split("\n  report:\n", 1)[1]
    assert "issues: write" in job
    # the tag asked for, when the job that chooses it is the one that failed
    assert "TAG: ${{ inputs.tag || needs.changes.outputs.tag }}" in job
    assert "if: ${{ !cancelled() && (github.event_name == 'schedule' || inputs.report) }}" in job
    # it waits for every other job: one left out would be read before it ends
    names = set(re.findall(r"(?m)^  ([a-z-]+):$", text.split("\njobs:\n", 1)[1])) - {"report"}
    assert set(re.search(r"needs: \[(.+)\]", job).group(1).split(", ")) == names
