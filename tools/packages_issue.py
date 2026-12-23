#!/usr/bin/env python3
"""
An issue when a release's packages fail on a player's system (ADR-0066,
amendment): the run that finds it is started by a schedule or by release.yml,
and nobody is looking at it.

    packages_issue.py JOBS.json TAG RUN_URL

One open issue for each release: the next failure is a comment on it. Nothing is
closed here. Every job counts, the informational ones too: a distribution that
breaks the packages is what the weekly run is for. The repository must have its
Issues on (Settings, General, Features): a fork starts with them off. When no issue
can be opened, exit 1 and an ::error say why.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import packages_gate as gate

BOT = "github-actions[bot]"
PAGE = 100
TRIES, WAIT = 3, 10.0
OFF = ("Issues are off in this repository, so this failure opened none: turn them on in "
       "Settings → General → Features")


def red(jobs: list[dict]) -> list[str]:
    """A line for each job that ended, and not well, the gate among them: it is
    red alone when a required job did not run. A skipped one is behind another
    that failed."""
    return [f"- {job['name']}: **{job['conclusion']}**"
            + (" (required)" if job["name"] in gate.REQUIRED else "")
            for job in jobs
            if job.get("conclusion") not in (None, "success", "skipped")]


def api(*args: str) -> object:
    done = subprocess.run(["gh", "api", *args], capture_output=True, text=True,
                          encoding="utf-8", check=False)
    if done.returncode != 0:
        raise OSError(f"gh api {args[0]}: {done.stderr.strip() or done.stdout.strip()}")
    return json.loads(done.stdout)


def opened(repository: str, title: str) -> int | None:
    """The number of the open issue with this title that this workflow made."""
    page = 1
    while True:
        issues = api(f"repos/{repository}/issues", "--method", "GET", "-f", "state=open",
                     "-f", f"creator={BOT}", "-F", f"per_page={PAGE}", "-F", f"page={page}")
        assert isinstance(issues, list)
        for issue in issues:
            if issue["title"] == title and "pull_request" not in issue:
                return int(issue["number"])
        if len(issues) < PAGE:
            return None
        page += 1


def tell(repository: str, tag: str, lines: list[str], run: str) -> str:
    """The issue opened, or the one commented on."""
    title = f"The published packages of {tag or 'the newest release'} fail on a player's system"
    body = "\n".join([
        f"[This run]({run}) used the published files as a player does (ADR-0066). Not well:", "",
        *lines, "",
        ("Read the cause in the job's log first. A distribution's mirror, Docker Hub or Flathub "
        "being down looks the same here, and is not a fault of the packages. The release stays "
        "as it is."), ""])
    number = opened(repository, title)
    if number is not None:
        api(f"repos/{repository}/issues/{number}/comments", "-f", f"body={body}")
        return f"commented on #{number}"
    made = api(f"repos/{repository}/issues", "-f", f"title={title}", "-f", f"body={body}")
    assert isinstance(made, dict)
    return f"opened #{made['number']}"


def told(repository: str, tag: str, lines: list[str], run: str) -> tuple[bool, str]:
    """Whether an issue says it, and what to print. Each try looks for the issue
    again: one opened whose answer was lost is not opened twice."""
    said = ""
    for attempt in range(TRIES):
        time.sleep(WAIT * attempt)
        try:
            about = api(f"repos/{repository}")
            assert isinstance(about, dict)
            if not about["has_issues"]:
                return False, OFF
            return True, tell(repository, tag, lines, run)
        except OSError as exc:
            said = " ".join(str(exc).split())
    return False, f"No issue was opened for this failure: {said}"


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    with open(argv[0], encoding="utf-8") as fh:
        lines = red(json.load(fh)["jobs"])
    if not lines:
        print("every job ended well: no issue")
        return 0
    well, said = told(os.environ["GITHUB_REPOSITORY"], argv[1], lines, argv[2])
    print("\n".join([*lines, "", said if well else f"::error title=No issue opened::{said}"]))
    return 0 if well else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
