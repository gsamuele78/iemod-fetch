#!/usr/bin/env python3
"""
Which files packages.yml tests, and with which bench (ADR-0066, amendment).

    packages_release.py EVENT [TAG]

Prints for $GITHUB_OUTPUT:

* tag=  the release whose files are tested. TAG when one is given; the newest
  release for the weekly run, which has no inputs; empty otherwise, which means
  the packages are built from this commit.
* ref=  the commit whose bench tests them. A release is tested by its own: the
  driver reads the window's words, and a button renamed on main since would be
  a fault of nobody's. A release from before the bench (4.2.0) is tested by this
  commit's, and so is what is built from it.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

BENCH = "tests/packages/drive.py"
TAG = re.compile(r"v\d+\.\d+\.\d+")


def run(*args: str) -> str:
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, text=True,
                          encoding="utf-8").stdout


def newest(repository: str) -> str:
    return str(json.loads(run("gh", "api", f"repos/{repository}/releases/latest"))["tag_name"])


def has_bench(tag: str) -> bool:
    """Fetched, so that only a tag without the file says no: a network's fault
    or a tag that is not there stops the run."""
    run("git", "fetch", "-q", "--depth", "1", "origin", f"refs/tags/{tag}")
    return bool(run("git", "ls-tree", "--name-only", "FETCH_HEAD", BENCH).strip())


def which(event: str, tag: str) -> tuple[str, str]:
    if event == "schedule" and not tag:
        tag = newest(os.environ["GITHUB_REPOSITORY"])
    if tag and not TAG.fullmatch(tag):
        raise SystemExit(f"not a release's tag, vX.Y.Z: {tag!r}")
    ref = f"refs/tags/{tag}" if tag and has_bench(tag) else os.environ["GITHUB_SHA"]
    return tag, ref


def main(argv: list[str]) -> int:
    if len(argv) not in (1, 2):
        print(__doc__, file=sys.stderr)
        return 2
    tag, ref = which(argv[0], argv[1] if len(argv) == 2 else "")
    print(f"tag={tag}\nref={ref}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
