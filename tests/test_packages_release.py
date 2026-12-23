"""
What packages.yml tests on a release, and who starts it (ADR-0066, amendment):
the newest release every week, the one just published from release.yml, each
with its own bench.
"""
import json
import pathlib
import re
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import packages_release as release  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"
PACKAGES = (WORKFLOWS / "packages.yml").read_text(encoding="utf-8")
RELEASE = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")


def job(text, name):
    """A job's own lines."""
    return re.split(r"(?m)^  (?=[a-z#])", text.split(f"\n  {name}:\n", 1)[1])[0]


@pytest.fixture
def repository(tmp_path, monkeypatch):
    """A clone whose origin has v1.0.0, from before the bench, and v2.0.0, with it."""
    def git(*args, cwd=tmp_path / "origin"):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                              cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()
    (tmp_path / "origin").mkdir()
    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "one")
    git("tag", "v1.0.0")
    bench = tmp_path / "origin" / release.BENCH
    bench.parent.mkdir(parents=True)
    bench.write_text("the driver\n")
    git("add", "-A")
    git("commit", "-qm", "two")
    git("tag", "v2.0.0")
    git("clone", "-q", "--no-tags", str(tmp_path / "origin"), str(tmp_path / "here"), cwd=tmp_path)
    monkeypatch.chdir(tmp_path / "here")
    monkeypatch.setenv("GITHUB_SHA", "this-commit")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(release, "newest", lambda repository: "v2.0.0")


@pytest.mark.parametrize(("event", "tag", "said"), [
    ("schedule", "", ("v2.0.0", "refs/tags/v2.0.0")),                 # the newest release
    ("workflow_dispatch", "v2.0.0", ("v2.0.0", "refs/tags/v2.0.0")),
    ("workflow_dispatch", "v1.0.0", ("v1.0.0", "this-commit")),       # no bench of its own
    ("workflow_dispatch", "", ("", "this-commit")),           # built from the branch
    ("pull_request", "", ("", "this-commit"))])
def test_which_files_and_whose_bench(repository, event, tag, said):
    assert release.which(event, tag) == said


def test_a_tag_that_is_not_there_is_not_tested_with_another_bench(repository):
    with pytest.raises(subprocess.CalledProcessError):
        release.which("workflow_dispatch", "v3.0.0")


@pytest.mark.parametrize("tag", ["main", "2.0.0", "v2.0", "v2.0.0-rc1", "v2.0.0\nref=x",
                                 "--upload-pack=x"])
def test_what_is_no_releases_tag_is_refused(repository, tag):
    with pytest.raises(SystemExit, match="not a release's tag"):
        release.which("workflow_dispatch", tag)


def test_the_newest_release_is_asked_of_github(monkeypatch):
    asked = []

    def run(*args):
        asked.append(args)
        return json.dumps({"tag_name": "v9.0.0"})
    monkeypatch.setattr(release, "run", run)
    assert release.newest("o/r") == "v9.0.0"
    assert asked == [("gh", "api", "repos/o/r/releases/latest")]


def test_it_prints_what_the_workflow_reads(repository, capsys):
    assert release.main(["schedule", ""]) == 0
    assert capsys.readouterr().out == "tag=v2.0.0\nref=refs/tags/v2.0.0\n"
    for output in ("tag", "ref"):
        assert f"{output}: ${{{{ steps.files.outputs.{output} }}}}" in job(PACKAGES, "changes")


def test_every_job_takes_the_files_and_the_bench_that_were_chosen():
    """`inputs.tag` is empty in the weekly run: a job that read it would build."""
    for name in ("linux-build", "libraries", "appimage", "windows", "flatpak"):
        text = job(PACKAGES, name)
        assert "inputs.tag" not in text, name
        assert "ref: \"${{ needs.changes.outputs.ref }}\"" in text, name
        assert re.search(r"needs: \[changes\b", text), name


def test_the_weekly_run_and_a_releases_do_not_meet():
    assert re.search(r"(?m)^  schedule:\n    - cron: \"\d+ \d+ \* \* \d\"$", PACKAGES)
    assert ("group: packages-${{ github.event_name == 'schedule' && 'weekly' || "
            "inputs.tag || github.ref }}") in PACKAGES
    assert "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in PACKAGES


def test_a_release_starts_it_once_it_is_out():
    text = job(RELEASE, "packages")
    assert "needs: [decide, publish-github]" in text
    for part in ("needs.decide.outputs.release == 'true'", "needs.decide.outputs.latest == 'true'",
                 "!inputs.dry_run", "github.event_name != 'pull_request'"):
        assert part in text
    assert re.findall(r"(?m)^      ([a-z-]+: \w+)", text.split("permissions:")[1]) == [
        "actions: write"]
    assert "gh workflow run packages.yml" in text and '-f tag="$TAG" -f report=true' in text
    # nothing of the release waits for it
    assert not re.search(r"needs: \[[^\]]*\bpackages\b", RELEASE)
