#!/usr/bin/env python3
"""
What a player's report lacks, said once (ADR-0089).

    issue_check.py EVENT.json            an issue opened or edited

Reads the event GitHub wrote to a file, and the comments of the issue's own
author. Everything in them is a stranger's: it is only searched with the fixed
patterns below. None of it is run, given to a shell, or written back: the
comment is made of this file's own sentences, and the one thing that goes on to
the next job is an address that ATTACHED matched whole.

One comment for an issue, changed as the report is completed; `needs-info` and
`has-report` beside it. Nothing is closed, assigned or fixed here.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

FORM = "player-report"                 # the form whose gaps are said
WORKED = "it-worked"                   # nothing is asked of it: its zip is read too
NEEDS, REPORT = "needs-info", "has-report"
BOT = "github-actions[bot]"
MARK = "<!-- iemod-fetch:issue-check -->"
MOST = 200_000                         # characters looked at; GitHub allows 65,536 a post
PAGES = 5                              # of 100 comments
NOTHING = "_No response_"              # what GitHub writes for a field left empty
# An attachment dropped on the page, whole; nothing else is ever downloaded
ATTACHED = re.compile(r"https://github\.com/user-attachments/files/[0-9]{1,12}/"
                      r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.zip(?![A-Za-z0-9._/%-])")
_VERSION = re.compile(r"(?<![\d.])\d{1,3}\.\d{1,3}\.\d{1,3}(?!\.?\d)")

# the forms' own headings (tests/test_issue_check.py keeps them the same)
HAPPENED, VERSION, SYSTEM, ZIP, NO_ZIP = (
    "What happened", "Version of iemod-fetch", "Your system",
    "The diagnostic report", "If there is no diagnostic report, why")
HEADINGS = (HAPPENED, ZIP, NO_ZIP, "Where", "Game", "Where the game comes from", VERSION,
            "Which download", SYSTEM)
# These only: a player may write a heading of their own inside an answer
_HEADING = re.compile("^### (" + "|".join(map(re.escape, HEADINGS)) + ")[ \t]*$", re.MULTILINE)

HOW = "https://github.com/gsamuele78/iemod-fetch/blob/main/docs/TRY-IT.md"
SENTENCES = {
    HAPPENED: ("**What happened**: what you did, what you saw, on which page. | "
               "**Che cosa è successo**: che cosa hai fatto, che cosa hai visto, in quale pagina."),
    ZIP: ("**The diagnostic report**: *Save diagnostic report...* on the installation page "
          "makes a zip; look inside it, then drop it here. If there is none, say why. | "
          "**Il rapporto diagnostico**: *Save diagnostic report...* nella pagina "
          "dell'installazione crea uno zip; guardaci dentro, poi trascinalo qui. Se non c'è, "
          "scrivi perché."),
    VERSION: ("**The version**, from the window's title (for example 4.4.0). | "
              "**La versione**, dal titolo della finestra (per esempio 4.4.0)."),
    SYSTEM: ("**Your system**: Windows 11, Ubuntu 24.04... | "
             "**Il tuo sistema**: Windows 11, Ubuntu 24.04..."),
}


def fields(body: str) -> dict[str, str]:
    """{heading: what was written under it} of an issue form's text; under a
    heading that comes twice, both."""
    parts = _HEADING.split(body[:MOST].replace("\r\n", "\n"))
    found: dict[str, str] = {}
    for name, text in zip(parts[1::2], parts[2::2], strict=True):
        given = "" if text.strip() == NOTHING else text.strip()
        found[name] = "\n".join(filter(None, (found.get(name), given)))
    return found


def attached(texts: list[str]) -> str:
    """The newest report attached, "" when there is none: GitHub numbers the
    attachments as they come, wherever in the text they are."""
    found = [address for text in texts for address in ATTACHED.findall(text[:MOST])]
    return max(found, key=lambda address: int(address.split("/")[5]), default="")


def missing(body: str, comments: list[str]) -> list[str]:
    """The headings still to fill in. The zip says the version and the system
    itself; what is written in a comment afterwards counts too."""
    given = fields(body)
    later = "\n".join(comments)
    lacks = []
    if not (given.get(HAPPENED) or later.strip()):      # "It does not start." is enough
        lacks.append(HAPPENED)
    if attached([body, *comments]):
        return lacks
    if len(given.get(NO_ZIP, "")) < 5:
        lacks.append(ZIP)
    if not _VERSION.search(given.get(VERSION, "") + "\n" + later):
        lacks.append(VERSION)
    if len(given.get(SYSTEM, "")) < 3:
        lacks.append(SYSTEM)
    return lacks


def words(lacks: list[str], report: bool = False) -> str:
    """The comment: this file's own sentences, nothing of the issue's."""
    if not lacks:
        english, italian = ((" A zip is attached.", " È allegato uno zip.") if report
                            else ("", ""))
        return (f"{MARK}\nThank you, this has what is needed to look into it.{english} | "
                f"Grazie, c'è tutto quello che serve per guardarci.{italian}\n")
    pairs = [SENTENCES[name].split(" | ") for name in lacks]
    english = "\n".join(f"- {pair[0]}" for pair in pairs)
    italian = "\n".join(f"- {pair[1]}" for pair in pairs)
    drop, trascina = (("drop the zip there", "trascina lì lo zip") if ZIP in lacks
                      else ("add it there", "aggiungilo lì"))
    return (f"{MARK}\nThank you for trying it. To look into this, something is still "
            f"needed:\n\n{english}\n\n**Edit the issue (its ... menu, Edit) and {drop}**: "
            f"it is then checked again by itself. An answer below is not seen by it. "
            f"How: {HOW}\n\n---\n\nGrazie per averlo provato. Per guardarci serve "
            f"ancora:\n\n{italian}\n\n**Modifica la segnalazione (menu ..., Edit) e {trascina}**: "
            f"il controllo si ripete da solo. Una risposta qui sotto non la vede.\n\n_An automatic check: it reads only whether these are there._\n")


def api(*args: str) -> object:
    """gh, with its arguments as a list: no shell sees any of them."""
    done = subprocess.run(["gh", "api", *args], capture_output=True, text=True,
                          encoding="utf-8", check=False)
    if done.returncode != 0:
        raise OSError(f"gh api {args[0]}: {done.stderr.strip() or done.stdout.strip()}")
    return json.loads(done.stdout) if done.stdout.strip() else None


def _comments(issue: str) -> tuple[list[dict], bool]:
    """The comments, and whether they are all of them."""
    found: list[dict] = []
    for page in range(1, PAGES + 1):
        got = api(f"{issue}/comments", "--method", "GET", "-F", "per_page=100", "-F", f"page={page}")
        assert isinstance(got, list)
        found += got
        if len(got) < 100:
            return found, True
    return found, False


def check(event: dict, repository: str) -> str:
    """Say what is missing, or that nothing is; the attached report's address."""
    number = int(event["issue"]["number"])
    issue = f"repos/{repository}/issues/{number}"
    now = api(issue)                       # as it is now, not when the event was sent
    assert isinstance(now, dict)
    labels = {label["name"] for label in now["labels"]}
    if not labels & {FORM, WORKED} or "pull_request" in now or now["state"] != "open":
        return ""
    comments, all_of_them = _comments(issue)
    author = now["user"]["id"]
    body = now["body"] or ""
    theirs = [c["body"] or "" for c in comments if c["user"]["id"] == author]
    report = attached([body, *theirs])
    lacks = missing(body, theirs) if FORM in labels else []

    mine = next((c for c in comments if c["user"]["login"] == BOT
                 and (c["body"] or "").startswith(MARK)), None)
    text = words(lacks, bool(report))
    if mine is not None:
        if mine["body"].strip() != text.strip():
            api(f"repos/{repository}/issues/comments/{int(mine['id'])}", "--method", "PATCH",
                "-f", f"body={text}")
    elif lacks and all_of_them:            # else ours may be further on: not a second one
        api(f"{issue}/comments", "--method", "POST", "-f", f"body={text}")
    for label, wanted in ((NEEDS, bool(lacks)), (REPORT, bool(report))):
        if wanted and label not in labels:
            api(f"{issue}/labels", "--method", "POST", "-f", f"labels[]={label}")
        elif label in labels and not wanted:
            api(f"{issue}/labels/{label}", "--method", "DELETE")
    return report


def main(argv: list[str]) -> int:
    with open(argv[0], encoding="utf-8") as fh:
        event = json.load(fh)
    report = check(event, os.environ["GITHUB_REPOSITORY"])
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as fh:
            fh.write(f"report={report}\n")          # ATTACHED's characters only: one line
    print("a report is attached" if report else "no report is attached")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
