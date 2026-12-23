#!/usr/bin/env python3
"""
An issue when a release's packages fail on a player's system (ADR-0066,
amendment): the run that finds it is started by a schedule or by release.yml,
and nobody is looking at it.

    packages_issue.py JOBS.json TAG RUN_URL

One open issue for each release: the next failure is a comment on it. Nothing is
closed here. Every job counts, the informational ones too: a distribution that
breaks the packages is what the weekly run is for.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import packages_gate as gate

BOT = "github-actions[bot]"


def red(jobs: list[dict]) -> list[str]:
    """A line for each job that ended, and not well. A skipped one is behind
    another that failed; the gate repeats the others."""
    return [f"- {job['name']}: **{job['conclusion']}**"
            + (" (required)" if job["name"] in gate.REQUIRED else "")
            for job in jobs
            if job.get("conclusion") not in (None, "success", "skipped")
            and job["name"] != gate.GATE]


def api(*args: str) -> object:
    said = subprocess.run(["gh", "api", *args], check=True, stdout=subprocess.PIPE, text=True,
                          encoding="utf-8").stdout
    return json.loads(said)


def tell(repository: str, tag: str, lines: list[str], run: str) -> str:
    """The issue opened, or the one commented on."""
    title = f"The published packages of {tag or 'the newest release'} fail on a player's system"
    body = "\n".join([
        f"[This run]({run}) used the published files as a player does (ADR-0066). Not well:", "",
        *lines, "",
        ("Read the cause in the job's log first. A distribution's mirror, Docker Hub or Flathub "
        "being down looks the same here, and is not a fault of the packages. The release stays "
        "as it is."), ""])
    issues = api("--method", "GET", f"repos/{repository}/issues", "-f", "state=open",
                 "-f", f"creator={BOT}", "-F", "per_page=100")
    assert isinstance(issues, list)
    for issue in issues:
        if issue["title"] == title and "pull_request" not in issue:
            api(f"repos/{repository}/issues/{issue['number']}/comments", "-f", f"body={body}")
            return f"commented on #{issue['number']}"
    made = api(f"repos/{repository}/issues", "-f", f"title={title}", "-f", f"body={body}")
    assert isinstance(made, dict)
    return f"opened #{made['number']}"


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    with open(argv[0], encoding="utf-8") as fh:
        lines = red(json.load(fh)["jobs"])
    if not lines:
        print("every job ended well: no issue")
        return 0
    print("\n".join([*lines, tell(os.environ["GITHUB_REPOSITORY"], argv[1], lines, argv[2])]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
