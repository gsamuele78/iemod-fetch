"""What a player's report lacks (ADR-0089): a stranger's text, only searched."""
import json
import pathlib
import re
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import issue_check as check  # noqa: E402

FORM = (ROOT / ".github/ISSUE_TEMPLATE/player-report.yml").read_text(encoding="utf-8")
WORKFLOW = (ROOT / ".github/workflows/player-report.yml").read_text(encoding="utf-8")
ZIP = "https://github.com/user-attachments/files/123456/report.zip"
HAPPENED = "It stopped while installing EET, at the language question."


def body(**given):
    names = {"what": check.HAPPENED, "zip": check.ZIP, "why": check.NO_ZIP,
             "version": check.VERSION, "system": check.SYSTEM}
    return "\r\n\r\n".join(f"### {heading}\r\n\r\n{given.get(name) or check.NOTHING}"
                           for name, heading in names.items())


# ---------------------------------------------------------------- what is missing
def test_the_zip_and_what_happened_are_enough():
    assert check.missing(body(what=HAPPENED, zip=f"[report.zip]({ZIP})"), []) == []


def test_without_the_zip_the_rest_is_asked():
    assert check.missing(body(what=HAPPENED), []) == [check.ZIP, check.VERSION, check.SYSTEM]


def test_a_reason_the_version_and_the_system_do_without_it():
    assert check.missing(body(what=HAPPENED, why="it does not start", version="v4.4.0",
                              system="Windows 11"), []) == []


def test_what_is_answered_in_a_comment_counts():
    text = body(what="broken", system="Bazzite")
    assert check.missing(text, []) == [check.HAPPENED, check.ZIP, check.VERSION]
    assert check.missing(text, ["Here it is, sorry: it stopped at EET", f"[r.zip]({ZIP})"]) == []


@pytest.mark.parametrize("written", ["", "no form at all", "### \n\nx", "### What happened"])
def test_a_text_that_is_not_the_form_lacks_everything(written):
    assert check.missing(written, []) == [check.HAPPENED, check.ZIP, check.VERSION, check.SYSTEM]


# -------------------------------------------------- the only thing that goes on
@pytest.mark.parametrize("address", [
    "https://github.com/user-attachments/files/1/r.zip$(id)",
    "https://github.com/user-attachments/files/1/a/../../x.zip",
    "https://github.com/user-attachments/files/1/-o.zip",
    "https://github.com.evil.example/user-attachments/files/1/r.zip",
    "http://github.com/user-attachments/files/1/r.zip",
    "https://github.com/user-attachments/files/1/r.zip.exe",
    "https://github.com/user-attachments/files/1/r.zip%0Ax",
    "https://github.com/o/r/releases/download/v1/r.zip",
    "https://github.com/user-attachments/files/1/r\n.zip"])
def test_no_other_address_is_downloaded(address):
    found = check.attached([address])
    assert found in ("", "https://github.com/user-attachments/files/1/r.zip")
    assert found == "" or address.endswith("$(id)")        # cut before what is not an address


def test_the_newest_report_is_the_one_read():
    assert check.attached([f"({ZIP})", ZIP.replace("123456", "7")]).endswith("/7/report.zip")


# ----------------------------------------------------- what is said, and to whom
@pytest.fixture
def github(monkeypatch, tmp_path):
    state = {"written": [], "comments": [], "issue": {
        "number": 5, "state": "open", "user": {"id": 1, "login": "ann"},
        "labels": [{"name": check.FORM}], "body": body(what=HAPPENED)}}

    def api(*args):
        if "GET" in args:
            return state["comments"]
        if "--method" not in args:
            return state["issue"]
        state["written"].append(args)
        return {}
    monkeypatch.setattr(check, "api", api)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))

    def run():
        path = tmp_path / "event.json"
        path.write_text(json.dumps({"issue": {"number": 5}}), encoding="utf-8")
        assert check.main([str(path)]) == 0
        return (tmp_path / "out").read_text(encoding="utf-8")
    state["run"] = run
    return state


def test_what_is_missing_is_said_once_in_both_languages(github):
    assert github["run"]() == "report=\n"
    post, label = github["written"]
    assert "POST" in post and "**The version**" in post[-1] and "**La versione**" in post[-1]
    assert label[-1] == f"labels[]={check.NEEDS}"
    assert "**Edit the issue" in post[-1] and "**Modifica la segnalazione" in post[-1]
    github["comments"] = [{"id": 9, "user": {"id": 2, "login": check.BOT},
                           "body": post[-1].removeprefix("body=")}]
    github["issue"]["labels"].append({"name": check.NEEDS})
    github["written"].clear()
    github["run"]()
    assert github["written"] == []                    # nothing changed: nothing said


def test_a_completed_report_changes_the_comment_and_the_labels(github):
    github["comments"] = [
        {"id": 9, "user": {"id": 2, "login": check.BOT}, "body": check.words([check.ZIP])},
        {"id": 10, "user": {"id": 1, "login": "ann"}, "body": f"[r.zip]({ZIP})"}]
    github["issue"]["labels"].append({"name": check.NEEDS})
    assert github["run"]() == f"report={ZIP}\n"
    patch, away, there = github["written"]
    assert "PATCH" in patch and "issues/comments/9" in patch[0] and "Thank you" in patch[-1]
    assert away[0].endswith(f"/labels/{check.NEEDS}") and "DELETE" in away
    assert there[-1] == f"labels[]={check.REPORT}"


def test_another_persons_file_is_not_the_report(github):
    github["comments"] = [{"id": 10, "user": {"id": 3, "login": "eve"}, "body": ZIP}]
    assert github["run"]() == "report=\n"


def test_another_persons_copy_of_the_mark_is_not_edited(github):
    github["comments"] = [{"id": 10, "user": {"id": 3, "login": "eve"}, "body": check.MARK}]
    github["run"]()
    assert "POST" in github["written"][0]


@pytest.mark.parametrize("change", [
    {"labels": [{"name": "enhancement"}]}, {"state": "closed"}, {"pull_request": {}}])
def test_no_other_issue_is_touched(github, change):
    github["issue"].update(change)
    assert github["run"]() == "report=\n" and github["written"] == []


def test_nothing_of_the_issue_is_written_back(github):
    odd = "@everyone $(rm -rf /) `id` [x](http://evil.example)"
    github["issue"]["body"] = body(what=odd, version=odd, system=odd, why=odd)
    github["run"]()
    assert not any(word in " ".join(args) for args in github["written"]
                   for word in ("everyone", "rm -rf", "evil.example"))


# ----------------------------------------------- the form, the workflow and this
def test_the_forms_headings_are_the_ones_looked_for():
    for heading in (check.HAPPENED, check.ZIP, check.NO_ZIP, check.VERSION, check.SYSTEM):
        assert f"label: {heading}\n" in FORM
    assert check.FORM in re.search(r"^labels: \[(.*)\]$", FORM, re.MULTILINE)[1]
    assert (ROOT / "docs/TRY-IT.md").is_file() and check.HOW.endswith("docs/TRY-IT.md")


def test_the_workflow_puts_no_strangers_text_in_a_script():
    """`${{ }}` in a `run:` is pasted into the script before the shell reads it."""
    scripts = re.findall(r"^ +run: (?:\|\n((?: {10,}.*\n)+)|(.*)\n)", WORKFLOW, re.MULTILINE)
    assert len(scripts) >= 4 and not any("${{" in part for pair in scripts for part in pair)
    for name in ("issue.title", "issue.body", "comment.body", "user.login"):
        assert name not in WORKFLOW


def test_the_job_that_downloads_can_write_nothing():
    check_job, read_job = WORKFLOW.split("\n  read:\n")
    assert "\npermissions: {}\n" in WORKFLOW and "secrets." not in WORKFLOW
    assert "issues: write" in check_job and "curl" not in check_job
    assert "write" not in re.search(r"permissions:\n((?: {6}.*\n)+)", read_job)[1]
    assert not re.search(r"git push|gh pr|pulls|merge", WORKFLOW.split("name: Player", 1)[1])
