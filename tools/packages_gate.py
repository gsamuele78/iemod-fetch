#!/usr/bin/env python3
"""
The one check of packages.yml a pull request can be made to wait for (ADR-0066).

    git diff --name-only BASE HEAD | packages_gate.py touched
    packages_gate.py verdict JOBS.json

`touched` prints run=true when the packages must be tried for these files. The
workflow starts on every pull request and decides here, not with `paths:`: a
required check whose workflow never starts is waited for, for ever.

`verdict` reads the run's jobs, as GitHub's API lists them, and is 1 unless each
of REQUIRED ended well. By name, not by the workflow's own `needs`: that has one
result for the whole matrix, and only one of its distributions is required.
"""
from __future__ import annotations

import fnmatch
import json
import sys

PATHS = (".github/workflows/packages.yml", "packaging/*", "tests/packages/*",
         "tools/packages_gate.py", "iemod_fetch/install_run.py", "iemod_fetch/net.py")
REQUIRED = ("AppImage libraries against the excludelist", "AppImage on debian:trixie",
            "Windows installer")
GATE = "Packages gate"


def touched(names: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, path) for name in names for path in PATHS)


def verdict(jobs: list[dict]) -> tuple[bool, list[str]]:
    """Whether the required jobs ended well, and a line for each job."""
    ended = {job["name"]: job.get("conclusion") or job.get("status") or "unknown" for job in jobs}
    lines = [f"- {name}: **{ended.get(name, 'did not run')}** (required)" for name in REQUIRED]
    lines += [f"- {name}: {how} (informational)" for name, how in sorted(ended.items())
              if name not in REQUIRED and name != GATE]
    return all(ended.get(name) == "success" for name in REQUIRED), lines


def main(argv: list[str]) -> int:
    if argv == ["touched"]:
        print(f"run={'true' if touched(sys.stdin.read().split()) else 'false'}")
        return 0
    if len(argv) == 2 and argv[0] == "verdict":
        with open(argv[1], encoding="utf-8") as fh:
            well, lines = verdict(json.load(fh)["jobs"])
        print("\n".join(lines))
        return 0 if well else 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
