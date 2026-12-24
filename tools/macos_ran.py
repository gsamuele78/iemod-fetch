#!/usr/bin/env python3
"""
Which of macos.yml's jobs still have to run on a commit of main, and on which
runner (ADR-0067).

    macos_ran.py OWNER/REPO SHA        needs gh, and GH_TOKEN with actions: read

Prints `tests=` and `gui=`, each with the runner labels on which no runner ever
took that job to its end on that commit, as JSON: `tests=["macos-latest"]`, or
`[]`. One that did is an answer whatever it found: a red test asked again would
not change. A job stopped before its end is not one, until
three were. The two labels are counted apart: Intel's answer says nothing of
arm64's.

Read from the jobs, not from the run: GitHub calls a run "failure" also when it
gave none of its jobs a runner (31 of 400 runs, measured), and a run may have
had one runner out of two (30 of 400).
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from collections import Counter

# The runner that is had, Intel, and the one that is what players have, arm64:
# macos.yml's matrix, in its order
LABELS = ("macos-26-intel", "macos-latest")
JOBS = {"tests": "tests on {label} (informational)",
        "gui": "GUI (PySide6, offscreen) on {label} (informational)"}
# "cancelled" is no answer, on a runner either: a test that hangs ends its own run
# as a failure (macos.yml's faulthandler), so a job over its timeout-minutes is a
# runner that stopped, as two of the first twelve on Intel did (ADR-0067)
ANSWERS = ("success", "failure", "timed_out")
STOPPED = 3                     # runners that stopped on one job: it is let go
PAGES = 20                      # of 100: far more than one commit can have


def missing(jobs: list[dict]) -> dict[str, list[str]]:
    """{output: the labels that job is still to be run on}."""
    had = [job for job in jobs if job.get("runner_id")]
    ran = {job["name"] for job in had if job.get("conclusion") in ANSWERS}
    stopped = Counter(job["name"] for job in had if job.get("conclusion") == "cancelled")
    ran |= {name for name, times in stopped.items() if times >= STOPPED}
    return {key: [label for label in LABELS if name.format(label=label) not in ran]
            for key, name in JOBS.items()}


def api(path: str, pause: float = 10) -> dict:
    for attempt in range(1, 4):
        done = subprocess.run(["gh", "api", path], capture_output=True, text=True, check=False)
        if done.returncode == 0:
            return dict(json.loads(done.stdout))
        print(f"{path}: attempt {attempt} of 3: {done.stderr.strip()}", file=sys.stderr)
        if attempt < 3:
            time.sleep(pause)
    raise SystemExit(f"GitHub does not answer: {path}")


def listed(path: str, what: str) -> list[dict]:
    """Every page of a list."""
    found: list[dict] = []
    for page in range(1, PAGES + 1):
        more = api(f"{path}&per_page=100&page={page}")[what]
        found += more
        if len(more) < 100:
            return found
    raise SystemExit(f"more than {PAGES} pages: {path}")


def jobs_of(repo: str, sha: str) -> list[dict]:
    """The jobs of every macos.yml run on `sha` of main, earlier attempts too. A
    pull request's run is left out: it tests the merge, not the commit."""
    runs = listed(f"repos/{repo}/actions/workflows/macos.yml/runs"
                  f"?head_sha={sha}&branch=main", "workflow_runs")
    return [job for run in runs if run["event"] != "pull_request"
            for job in listed(f"repos/{repo}/actions/runs/{run['id']}/jobs?filter=all", "jobs")]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    for key, still in missing(jobs_of(*argv)).items():
        print(f"{key}={json.dumps(still)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
