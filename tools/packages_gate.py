#!/usr/bin/env python3
"""
The one check of packages.yml a pull request can be made to wait for (ADR-0066).

    packages_gate.py touched BASE HEAD
    packages_gate.py verdict JOBS.json

`touched` prints run=true when the packages must be tried for what changed. The
workflow starts on every pull request and decides here, not with `paths:`: a
required check whose workflow never starts is waited for, for ever.

`verdict` reads the run's jobs, as GitHub's API lists them, and is 1 unless each
of REQUIRED ended well. By name, not by the workflow's own `needs`: that has one
result for the whole matrix, and only one of its distributions is required.
"""
from __future__ import annotations

import fnmatch
import json
import subprocess
import sys

# What the packages are made with, what the bench drives or reads. Not all of
# iemod_fetch: that is nearly every pull request, and some 25 minutes of runners
# each (ADR-0066, 8). `*` goes into subfolders too
PATHS = ("packaging/*", ".github/workflows/packages.yml",
         ".github/workflows/release.yml",                       # its apt list
         "pyproject.toml", "requirements/*", ".python-version",
         "iemod_fetch_gui/*",                                   # drive.py reads its words
         "iemod_fetch/install_run.py", "iemod_fetch/net.py",
         "tests/packages/*", "tools/packages_gate.py", "tools/packages_release.py",
         "tests/test_real_weidu.py", "tests/data/eetmock/*")    # world.py's mods
REQUIRED = ("AppImage libraries against the excludelist", "AppImage on debian:trixie",
            "Windows installer")
GATE = "Packages gate"


def touched(names: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, path) for name in names for path in PATHS)


def changed(base: str, head: str, repo: str = ".") -> list[str]:
    """The files that differ. A file moved is two of them, where it was and
    where it is: git's own rename detection names only the second, and a file
    moved out of packaging/ would touch nothing."""
    said = subprocess.run(["git", "-C", repo, "diff", "--name-only", "--no-renames", "-z",
                           base, head], capture_output=True, text=True, check=True).stdout
    return [name for name in said.split("\0") if name]


def verdict(jobs: list[dict]) -> tuple[bool, list[str]]:
    """Whether the required jobs ended well, and a line for each job."""
    ended = {job["name"]: job.get("conclusion") or job.get("status") or "unknown" for job in jobs}
    lines = [f"- {name}: **{ended.get(name, 'did not run')}** (required)" for name in REQUIRED]
    lines += [f"- {name}: {how} (informational)" for name, how in sorted(ended.items())
              if name not in REQUIRED and name != GATE]
    return all(ended.get(name) == "success" for name in REQUIRED), lines


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[0] == "touched":
        print(f"run={'true' if touched(changed(*argv[1:])) else 'false'}")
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
