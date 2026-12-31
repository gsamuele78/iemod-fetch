"""
How long tests/packages/appimage.sh waits for what is not ours: a registry and
a distribution's mirrors. One that stopped answering kept the job silent for
951 s of its 25 minutes; it is given up, said, and asked once more.
"""
import os
import subprocess
import sys

import pytest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "packages", "appimage.sh")
pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="the script runs on Linux")

# `pull` and `run` hang, fail or succeed as told, one word a time; `commit`, the
# first command after them, ends the script: the rest needs a display.
DOCKER = """#!/bin/bash
echo "$*" >> "$FAKE/calls"
case "$1" in
  image) exit 1 ;;
  commit) echo "WENT ON"; exit 9 ;;
  pull | run)
    n=$(grep -c "^$1 " "$FAKE/calls")
    case "$(cut -d' ' -f"$n" "$FAKE/$1")" in
      ok) exit 0 ;;
      fail) exit 5 ;;
      *) trap '' TERM; for _ in $(seq 600); do sleep 0.1; done ;;
    esac ;;
esac
"""


def run(tmp_path, pull, system):
    (tmp_path / "docker").write_text(DOCKER)
    (tmp_path / "docker").chmod(0o755)
    (tmp_path / "pull").write_text(pull)
    (tmp_path / "run").write_text(system)
    # `timeout` waits 10 s before it kills what ignores it: not here
    (tmp_path / "timeout").write_text('#!/bin/sh\nshift\nexec /usr/bin/timeout -k 0.2 "$@"\n')
    (tmp_path / "timeout").chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", FAKE=str(tmp_path),
               PULL_LIMIT_S="1", SYSTEM_LIMIT_S="1")
    done = subprocess.run(["bash", SCRIPT, "x.AppImage", "fedora:latest", "x11", "mount",
                           str(tmp_path / "out")], env=env, capture_output=True, text=True,
                          timeout=60, check=False)
    calls = (tmp_path / "calls").read_text().splitlines()
    return done, [line.split()[0] for line in calls]


def test_what_answers_is_asked_once_and_said(tmp_path):
    done, calls = run(tmp_path, "ok", "ok")
    assert calls[:4] == ["image", "pull", "run", "commit"] and "WENT ON" not in done.stderr
    assert "waiting for the image fedora:latest (at most 1 s)" in done.stdout
    assert "waiting for the packages of fedora:latest from its mirrors, first try" in done.stdout
    assert "::" not in done.stdout


@pytest.mark.parametrize("first, said", [("hang", "no end in 1 s, given up"),
                                         ("fail", "failed (5) after")])
def test_a_mirror_that_does_not_answer_is_asked_once_more(tmp_path, first, said):
    done, calls = run(tmp_path, "ok", f"{first} ok")
    # the first container goes before another takes its name
    assert calls[:6] == ["image", "pull", "run", "rm", "run", "commit"]
    assert f"::warning::the packages of fedora:latest from its mirrors, first try: {said}" \
        in done.stdout and "second try: done in" in done.stdout


def test_a_registry_that_does_not_answer_gives_way_to_the_next(tmp_path):
    done, calls = run(tmp_path, "hang fail ok", "ok")
    assert calls[:6] == ["image", "pull", "pull", "pull", "run", "commit"]
    assert "::warning::the image fedora:latest: no end in 1 s, given up" in done.stdout


@pytest.mark.parametrize("pull, system, said", [
    ("fail fail fail", "ok", "::error::no registry gave fedora:latest"),
    ("ok", "hang hang", "::error::the packages of fedora:latest could not be installed")])
def test_after_the_last_try_the_job_fails_and_says_what_of(tmp_path, pull, system, said):
    done, calls = run(tmp_path, pull, system)
    assert done.returncode == 1 and said in done.stdout and "commit" not in calls
