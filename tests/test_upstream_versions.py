"""
The pinned WeiDU and mod_installer, compared with upstream (ADR-0028).

Dependabot cannot see them: WeiDU is a release zip with a sha256, mod_installer
a commit, both in ci.yml's `real-weidu` job. A weekly run compares them with
upstream and opens one issue per tool behind - never a pull request, because
a new digest must be checked by a person (the method of
Proxmox_biome_log_collector's upstream-versions.yml).
"""
import datetime as dt
import io
import json
import subprocess

import pytest

from tools import upstream_versions
from tools.upstream_versions import newest_weidu, pinned, verdicts

CI = """
    env:
      WEIDU_URL: https://github.com/WeiDUorg/weidu/releases/download/v251.00/WeiDU-Linux-251.zip
      WEIDU_SHA256: 3e1a34ec
      MOD_INSTALLER_REV: 3b6827a039db43e342be19f7610ecdd680fe0a62
      MOD_INSTALLER_VERSION: "16.0.0"
"""


def test_the_pins_are_read_from_ci_yml():
    assert pinned(CI) == {"weidu": "251.00", "mod_installer": "16.0.0"}


def test_nightlies_and_release_candidates_are_not_releases():
    tags = ["v249.00", "v251.00", "v251.06-rc5", "v252.01-nightly-5242d96", "v250.00"]
    assert newest_weidu(tags) == "251.00"
    assert newest_weidu(tags + ["v252.00"]) == "252.00"


def test_a_tool_behind_upstream_gets_an_issue_title():
    found = verdicts(pinned(CI), {"weidu": "252.00", "mod_installer": "16.0.0"})
    assert [(v.tool, v.latest) for v in found] == [("weidu", "252.00")]
    assert found[0].title == "WeiDU 252.00 is available (pinned 251.00)"


def test_nothing_is_reported_when_up_to_date_or_upstream_is_older():
    assert verdicts(pinned(CI), {"weidu": "251.00", "mod_installer": "15.2.0"}) == []


# ------------------------------------------------- Python (ADR-0043)
import os  # noqa: E402

from tools.upstream_versions import (  # noqa: E402
    newest_python, python_disagreements, python_issue, python_places)


def test_the_repository_names_one_python_everywhere():
    """.python-version, requires-python, ruff, mypy, the classifiers and
    iemod_fetch.PYTHON name one version, and no workflow names its own."""
    root = os.path.join(os.path.dirname(__file__), os.pardir)
    places = python_places(root)
    assert python_disagreements(places) == [], places
    assert not [p for p in places if p.endswith(" python-version")]


def test_a_workflow_that_names_its_own_python_is_a_disagreement(tmp_path):
    root = os.path.join(os.path.dirname(__file__), os.pardir)
    for name in (".python-version", "pyproject.toml", os.path.join("iemod_fetch", "__init__.py")):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(os.path.join(root, name), encoding="utf-8") as fh:
            target.write_text(fh.read(), encoding="utf-8")
    flows = tmp_path / ".github" / "workflows"
    flows.mkdir(parents=True)
    (flows / "x.yml").write_text('      - uses: actions/setup-python@v7\n'
                                 '        with: { python-version-file: .python-version }\n'
                                 '      - uses: actions/setup-python@v7\n'
                                 '        with:\n          python-version: "3.12"\n',
                                 encoding="utf-8")
    wrong = python_disagreements(python_places(str(tmp_path)))
    assert wrong == ["x.yml python-version: 3.12 (.python-version says 3.14)"]
    # the forms the repository used, and others (review of #50)
    for line, seen in (('with: { python-version: "3.12" }', "3.12"),
                       ("with: { python-version: '3.12', cache: pip }", "3.12"),
                       ('python-version: "3.12"   # pinned', "3.12"),
                       ('python-version: ["3.12"]', "3.12"),
                       ("python-version: 3.13", "3.13")):
        (flows / "x.yml").write_text(f"        {line}\n", encoding="utf-8")
        assert python_places(str(tmp_path))["x.yml python-version"] == seen, line
    (flows / "x.yml").write_text('python-version: "3.12"\npython-version: "3.14"\n',
                                 encoding="utf-8")
    assert python_places(str(tmp_path))["x.yml python-version"] == "several"


def test_the_newest_python_is_the_newest_stable_final_minor():
    manifest = [{"version": "3.16.0-alpha.1", "stable": False},
                {"version": "3.15.1", "stable": True},
                {"version": "3.15.0", "stable": True},
                {"version": "3.14.9", "stable": True},
                {"version": "3.9.25", "stable": True}]
    assert newest_python(manifest) == "3.15"
    assert newest_python([{"version": "3.15.0-rc.2", "stable": False}]) is None


LAST_DAY = dt.date(2027, 6, 30)
AFTER = dt.date(2027, 7, 1)


def test_a_newer_python_gets_an_issue_and_the_same_one_none():
    title, body = python_issue("3.15", "3.16", LAST_DAY)
    assert title == "Python 3.16 is available (pinned 3.15)"
    assert ".python-version" in body and "--check" in body
    assert "deferred" not in body                       # the move was made
    assert python_issue("3.14", "3.14", AFTER) is None
    assert python_issue("3.14", "", AFTER) is None


def test_a_deferred_python_is_quiet_up_to_its_date():
    assert upstream_versions.PYTHON_DEFERRED == ("3.15", "2027-06-30")
    assert python_issue("3.14", "3.15", dt.date(2026, 12, 23)) is None
    assert python_issue("3.14", "3.15", LAST_DAY) is None


def test_after_its_date_the_deferred_python_is_reported_again():
    title, body = python_issue("3.14", "3.15", AFTER)
    assert title == "Python 3.15 is available (pinned 3.14)"
    assert "deferred until 2027-06-30" in body and "has passed" in body


def test_a_later_python_is_reported_during_the_deferral():
    title, body = python_issue("3.14", "3.16", LAST_DAY)
    assert title == "Python 3.16 is available (pinned 3.14)"
    assert "3.15 was deferred until 2027-06-30" in body


@pytest.mark.parametrize("today, titles", [
    (LAST_DAY, []), (AFTER, ["Python 3.15 is available (pinned 3.14)"])])
def test_the_weekly_check_says_the_deferral(monkeypatch, capsys, today, titles):
    class Today(dt.date):
        @classmethod
        def today(cls):
            return today
    manifest = json.dumps([{"version": "3.15.3", "stable": True}]).encode()
    monkeypatch.setattr(upstream_versions.dt, "date", Today)
    monkeypatch.setattr(upstream_versions.urllib.request, "urlopen",
                        lambda *_a, **_k: io.BytesIO(manifest))
    monkeypatch.setattr(upstream_versions, "python_places",
                        lambda: {".python-version": "3.14"})
    assert [title for title, _ in upstream_versions._python_check()] == titles
    said = "Python: 3.15 is deferred until 2027-06-30 (ADR-0043)"
    assert (said in capsys.readouterr().out) == (not titles)


@pytest.fixture
def behind(monkeypatch):
    """WeiDU behind, a newer Python out; gh answers what each test says."""
    gh = {"has_issues": "true\n", "open": [], "created": [], "fail": None}

    def run(args, **_):
        if gh["fail"] and gh["fail"] in args:
            return subprocess.CompletedProcess(args, 1, "", "GraphQL: not\nfound\n")
        said = ""
        if args[1] == "api":
            assert args[2] == "repos/o/r"
            said = gh["has_issues"]
        elif args[1:3] == ["issue", "list"]:
            said = json.dumps([{"title": title} for title in gh["open"]])
        else:
            gh["created"].append(args[args.index("--title") + 1])
        return subprocess.CompletedProcess(args, 0, said, "")
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(upstream_versions.subprocess, "run", run)
    monkeypatch.setattr(upstream_versions, "_upstream",
                        lambda: {"weidu": "999.00", "mod_installer": "0.0.1"})
    monkeypatch.setattr(upstream_versions, "_python_check", lambda: [("Python 9.9", "body")])
    return gh


def test_an_issue_for_each_that_has_none_open(behind, capsys):
    behind["open"] = ["Python 9.9"]
    assert upstream_versions.main() == 1                # red until the pin moves
    created, = behind["created"]
    assert created.startswith("WeiDU 999.00 is available")
    assert f"opened: {created}" in capsys.readouterr().out


def test_with_issues_off_it_names_what_is_behind_and_where_to_turn_them_on(behind, capsys):
    behind["has_issues"] = "false\n"
    with pytest.raises(SystemExit) as stopped:
        upstream_versions.main()
    out = capsys.readouterr().out
    assert stopped.value.code == 1 and not behind["created"]
    assert "::error title=No issue opened::Issues are off" in out
    assert "WeiDU 999.00 is available" in out and "Python 9.9" in out
    assert "Settings → General → Features" in out


def test_what_gh_said_is_not_lost(behind, capsys):
    behind["fail"] = "list"
    with pytest.raises(SystemExit) as stopped:
        upstream_versions.main()
    assert stopped.value.code == 1
    assert "::error title=gh failed::gh issue list: GraphQL: not found\n" in capsys.readouterr().out
