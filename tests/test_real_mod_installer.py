"""
The install the wizard runs, with the REAL mod_installer driving the REAL
WeiDU (ADR-0045): a synthetic BG2:EE folder (test_real_weidu.make_game), a
test mod whose tp2 asks two questions, and the planned log recording their
answers as `// @wlb-inputs:`. The claim: mod_installer's question reaches
this program, the recorded answers go back in order, and WeiDU installs the
component with them.

Opt-in: IEMOD_MOD_INSTALLER=/path/to/mod_installer (16.0.0, built from
source) and IEMOD_WEIDU=/path/to/weidu.
"""
import os

import pytest

from iemod_fetch import api
from iemod_fetch.errors import ConfigError

MOD_INSTALLER = os.environ.get("IEMOD_MOD_INSTALLER", "")
WEIDU = os.environ.get("IEMOD_WEIDU", "")
if os.environ.get("IEMOD_REQUIRE_REAL") and not (os.path.isfile(MOD_INSTALLER)
                                                  and os.path.isfile(WEIDU)):
    raise RuntimeError("IEMOD_REQUIRE_REAL is set but IEMOD_MOD_INSTALLER or IEMOD_WEIDU "
                       "is not a file")
pytestmark = pytest.mark.skipif(
    not (os.path.isfile(MOD_INSTALLER) and os.path.isfile(WEIDU)),
    reason="real mod_installer and WeiDU not given (IEMOD_MOD_INSTALLER, IEMOD_WEIDU)")

ASKER = """BACKUP ~asker/backup~
AUTHOR ~iemod-fetch test~
VERSION ~1~

BEGIN ~Asks two things~
PRINT ~Please enter the first answer:~
ACTION_READLN first
PRINT ~Please enter the second answer:~
ACTION_READLN second
APPEND_OUTER ~asker-answers.txt~ ~%first% %second%~
"""


def test_the_real_mod_installer_asks_and_gets_the_recorded_answers(tmp_path):
    from test_real_weidu import make_game
    game = tmp_path / "bg2ee"
    make_game(str(game), "BG2EE")
    mods = tmp_path / "mods"
    (mods / "asker").mkdir(parents=True)
    (mods / "asker" / "asker.tp2").write_text(ASKER)
    (game / "asker-answers.txt").write_text("")              # APPEND_OUTER needs it there
    plan = tmp_path / "plan"
    plan.mkdir()
    (plan / "WeiDU.log").write_text(
        "// Log of Currently Installed WeiDU Mods\n"
        "// The top of the file is the 'oldest' mod\n"
        "// ~TP2_File~ #language_number #component_number // [Subcomponent Name -> ] "
        "Component Name [ : Version]\n"
        "~asker/asker.tp2~ #0 #0 // Asks two things: 1 // @wlb-inputs: hello,world\n")
    lines, asked = [], []
    install = api.start_install(str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER,
                                WEIDU, ask=lambda q, b: asked.append(q) or None,
                                on_event=lambda e: lines.append(e.text))
    outcome = install.run()
    transcript = "\n".join(lines)
    assert outcome.ok, transcript
    assert asked == [], transcript
    assert [a.source for a in outcome.answered] == ["recorded", "recorded"], transcript
    assert (game / "asker-answers.txt").read_text().split() == ["hello", "world"]
    installed = (game / "WeiDU.log").read_text()
    assert "ASKER" in installed.upper()


ASKPATH = """BACKUP ~askpath/backup~
AUTHOR ~iemod-fetch test~
VERSION ~1~

BEGIN ~Asks a folder~
PRINT ~Please enter the full path to the folder:~
ACTION_READLN folder
ACTION_IF FILE_EXISTS ~%folder%/marker.txt~ THEN BEGIN
  APPEND_OUTER ~askpath-result.txt~ ~found~
END ELSE BEGIN
  APPEND_OUTER ~askpath-result.txt~ ~missing~
END
"""


# "città – über" fits Windows' ANSI code page (cp1252); "Игры ゲーム" does
# not: a program opening paths with the ANSI API would fail only that one
# (review of #86). Both tell WeiDU's wide-API use apart from cp1252 luck.
@pytest.mark.parametrize("name", ["plain folder", "città – über", "Игры ゲーム"],
                         ids=["ascii", "cp1252", "beyond-cp1252"])
def test_a_folder_answered_through_mod_installer_reaches_weidu(tmp_path, name):
    """
    The measurement ADR-0046 records (review of #83): a folder given as an
    answer travels as UTF-8 through mod_installer (its read_line takes
    nothing else) to WeiDU, which opens it. EET's BG:EE folder travels so
    on Windows and macOS. ASCII is the control: when it fails, the setup
    does, not the encoding.
    """
    from test_real_weidu import make_game
    game = tmp_path / "bg2ee"
    make_game(str(game), "BG2EE")
    mods = tmp_path / "mods"
    (mods / "askpath").mkdir(parents=True)
    (mods / "askpath" / "askpath.tp2").write_text(ASKPATH)
    (game / "askpath-result.txt").write_text("")
    folder = tmp_path / name
    folder.mkdir()
    (folder / "marker.txt").write_text("here")
    plan = tmp_path / "plan"
    plan.mkdir()
    (plan / "WeiDU.log").write_text(
        "// Log of Currently Installed WeiDU Mods\n"
        f"~askpath/askpath.tp2~ #0 #0 // Asks a folder: 1 // @wlb-inputs: {folder}\n",
        encoding="utf-8")
    lines = []
    install = api.start_install(str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER,
                                WEIDU, ask=lambda q, b: None,
                                on_event=lambda e: lines.append(e.text))
    outcome = install.run()
    transcript = "\n".join(lines)
    assert outcome.ok, transcript
    assert [a.source for a in outcome.answered] == ["recorded"], transcript
    assert (game / "askpath-result.txt").read_text().split() == ["found"], transcript


LOWER = """BACKUP ~{mod}/backup~
AUTHOR ~iemod-fetch test~
VERSION ~1~

BEGIN ~Only one~
COPY ~{mod}/f.txt~ ~override/{mod}.txt~
"""


def test_mods_whose_tp2_is_not_in_capitals_install_to_the_last(tmp_path):
    """
    Found by driving the installed wizard on Windows (ADR-0045, amendment):
    WeiDU.log names each tp2 in capitals, the plan as the mod's author did, and
    mod_installer 16.0.0's own check after each component (get_last_installed,
    component.rs) tells the two apart by case: it stopped after the first. It
    opens `weidu.log`, which a case-sensitive file system does not have, so there
    it skipped that check; a link by that name makes this test the same there.
    """
    from test_real_weidu import make_game
    game = tmp_path / "bg2ee"
    make_game(str(game), "BG2EE")
    (game / "CaseProbe").write_text("")
    if not (game / "caseprobe").exists():       # a file system that tells them apart
        os.symlink("WeiDU.log", game / "weidu.log")
    mods, plan = tmp_path / "mods", tmp_path / "plan"
    plan.mkdir()
    names = ("asker", "setup-cdtweaks")
    for name in names:
        mod = name.replace("setup-", "")
        (mods / mod).mkdir(parents=True)
        (mods / mod / f"{name}.tp2").write_text(LOWER.replace("{mod}", mod))
        (mods / mod / "f.txt").write_text("f\n")
    (plan / "WeiDU.log").write_text(
        "// Log of Currently Installed WeiDU Mods\n"
        "~asker\\asker.tp2~ #0 #0 // Only one\n"
        "~cdtweaks\\setup-cdtweaks.tp2~ #0 #0 // Only one\n")
    lines = []
    outcome = api.start_install(str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER,
                                WEIDU, ask=lambda q, b: None,
                                on_event=lambda e: lines.append(e.text)).run()
    transcript = "\n".join(lines)
    assert outcome.ok, transcript
    assert [(r.key, r.status) for r in outcome.results] == [
        (("asker.tp2", 0), "installed"), (("setup-cdtweaks.tp2", 0), "installed")], transcript
    assert "ASKER.TP2" in (game / "WeiDU.log").read_text()        # as WeiDU writes it


TWO = """BACKUP ~two/backup~
AUTHOR ~iemod-fetch test~
VERSION ~1~

BEGIN ~First~
PRINT ~first~

BEGIN ~Second~
PRINT ~second~
"""


def test_a_resumed_install_installs_only_what_is_left(tmp_path):
    """Item 23, against the real programs: mod_installer's own skip reads
    `weidu.log` and, on Linux, would install the first component again
    (measured), so it is turned off; the resume hands it only the second."""
    from test_real_weidu import make_game
    game = tmp_path / "bg2ee"
    make_game(str(game), "BG2EE")
    mods = tmp_path / "mods"
    (mods / "two").mkdir(parents=True)
    (mods / "two" / "two.tp2").write_text(TWO)
    plan = tmp_path / "plan"
    plan.mkdir()

    def install(components, **extra):
        (plan / "WeiDU.log").write_text(
            "// Log of Currently Installed WeiDU Mods\n"
            + "".join(f"~two/two.tp2~ #0 #{n} // x\n" for n in components))
        lines = []
        outcome = api.start_install(str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER,
                                    WEIDU, ask=lambda q, b: None,
                                    on_event=lambda e: lines.append(e.text), **extra).run()
        return outcome, "\n".join(lines)

    outcome, transcript = install([0])                       # stopped after the first
    assert outcome.ok, transcript
    (plan / "WeiDU.log").write_text(
        "// Log of Currently Installed WeiDU Mods\n"
        "~two/two.tp2~ #0 #0 // x\n~two/two.tp2~ #0 #1 // x\n")
    assert api.install_progress(str(plan), {"BG2EE": str(game)})["done"] == 1
    outcome, transcript = install([0, 1], resume=True)
    assert outcome.ok, transcript
    assert "Installing [Second]" in transcript, transcript
    assert "Installing [First]" not in transcript, transcript       # not again
    installed = [line for line in (game / "WeiDU.log").read_text().splitlines()
                 if line.startswith("~")]
    assert [line.split("#")[-1].split()[0] for line in installed] == ["0", "1"]


SLOW = """BACKUP ~slow/backup~
AUTHOR ~iemod-fetch test~
VERSION ~1~

BEGIN ~Quick~
COPY ~slow/a.txt~ ~override/quick.txt~

BEGIN ~Slow~
COPY ~slow/a.txt~ ~override/marker.txt~
OUTER_SET n = 0
OUTER_WHILE n < 300000000 BEGIN OUTER_SET n = n + 1 END
"""


def test_a_component_cancelled_inside_is_not_resumed(tmp_path):
    """Item 23, review: a Cancel inside a component leaves its files in the
    game (marker.txt is the mod's now) and its uninstall record, not its
    WeiDU.log line. The resume refuses it rather than let WeiDU back up the
    mod's marker.txt as the game's."""
    import threading
    import time

    from test_real_weidu import make_game
    game = tmp_path / "bg2ee"
    make_game(str(game), "BG2EE")
    (game / "override" / "marker.txt").write_text("original\n")
    mods = tmp_path / "mods"
    (mods / "slow").mkdir(parents=True)
    (mods / "slow" / "slow.tp2").write_text(SLOW)
    (mods / "slow" / "a.txt").write_text("mod\n")
    plan = tmp_path / "plan"
    plan.mkdir()
    (plan / "WeiDU.log").write_text("// Log of Currently Installed WeiDU Mods\n"
                                    "~slow/slow.tp2~ #0 #0 // Quick\n"
                                    "~slow/slow.tp2~ #0 #1 // Slow\n")
    lines: list[str] = []
    install = api.start_install(str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER,
                                WEIDU, ask=lambda q, b: None,
                                on_event=lambda e: lines.append(e.text))

    def cancel_inside():
        deadline = time.monotonic() + 60
        while not any("marker.txt" in line for line in lines) and time.monotonic() < deadline:
            time.sleep(0.05)
        install.cancel()
    threading.Thread(target=cancel_inside, daemon=True).start()
    assert not install.run().ok
    assert (game / "override" / "marker.txt").read_text() == "mod\n"     # left there
    progress = api.install_progress(str(plan), {"BG2EE": str(game)})
    assert progress["state"] == "mismatch", "\n".join(lines)
    assert "slow/slow.tp2 #1 stopped half-way" in progress["problem"]


BAD = """BACKUP ~bad/backup~
AUTHOR ~iemod-fetch test~

BEGIN ~Fine~
COPY ~bad/a.txt~ ~override/fine.txt~

BEGIN ~Broken~
COPY ~bad/a.txt~ ~override/marker.txt~
COPY ~bad/a.txt~ ~override/new.txt~
FAIL ~broken~
"""


def test_a_component_that_fails_is_undone_by_weidu_and_resumes(tmp_path):
    """The other way an install stops: WeiDU's own error. It undoes the
    component it was in - the game's file back, the new one gone, no
    uninstall record left - so the resume goes on from it."""
    from test_real_weidu import make_game
    game = tmp_path / "bg2ee"
    make_game(str(game), "BG2EE")
    (game / "override" / "marker.txt").write_text("original\n")
    mods = tmp_path / "mods"
    (mods / "bad").mkdir(parents=True)
    (mods / "bad" / "bad.tp2").write_text(BAD)
    (mods / "bad" / "a.txt").write_text("mod\n")
    plan = tmp_path / "plan"
    plan.mkdir()
    (plan / "WeiDU.log").write_text("// Log of Currently Installed WeiDU Mods\n"
                                    "~bad/bad.tp2~ #0 #0 // Fine\n"
                                    "~bad/bad.tp2~ #0 #1 // Broken\n")
    outcome = api.start_install(str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER,
                                WEIDU, ask=lambda q, b: None).run()
    assert not outcome.ok
    assert (game / "override" / "marker.txt").read_text() == "original\n"
    assert not (game / "override" / "new.txt").exists()
    progress = api.install_progress(str(plan), {"BG2EE": str(game)})
    assert progress["state"] == "partial" and progress["phases"][0]["next"] == "bad/bad.tp2 #1"


TWO_QUESTIONS = """BACKUP ~twoq/backup~
AUTHOR ~iemod-fetch test~
VERSION ~v30~

BEGIN ~Asks a yes or no, then a number~
PRINT ~Restore the tavern? [y]es or [n]o~
ACTION_READLN first
PRINT ~Please select 1 or 2 and press Enter.~
ACTION_READLN second
APPEND_OUTER ~twoq-answers.txt~ ~%first% %second%~
"""


def test_recorded_answers_fit_the_real_window(tmp_path):
    """Item 63, review of #98: mod_installer sends each question with WeiDU's
    lines before it - here the yes/no before "select 1 or 2". The recorded
    answers both go in, nobody is asked, and what was answered is recorded."""
    import json

    from test_real_weidu import make_game
    game = tmp_path / "bg2ee"
    make_game(str(game), "BG2EE")
    (game / "twoq-answers.txt").write_text("")
    mods = tmp_path / "mods"
    (mods / "twoq").mkdir(parents=True)
    (mods / "twoq" / "twoq.tp2").write_text(TWO_QUESTIONS)
    plan = tmp_path / "plan"
    plan.mkdir()
    (plan / "WeiDU.log").write_text(
        "// Log of Currently Installed WeiDU Mods\n"
        "~twoq/twoq.tp2~ #0 #0 // Asks a yes or no, then a number // @wlb-inputs: y,2\n")
    lines, asked = [], []
    outcome = api.start_install(str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER,
                                WEIDU, ask=lambda q, b: asked.append(q) or None,
                                on_event=lambda e: lines.append(e.text)).run()
    transcript = "\n".join(lines)
    assert outcome.ok and asked == [], transcript
    assert [a.source for a in outcome.answered] == ["recorded", "recorded"], transcript
    assert (game / "twoq-answers.txt").read_text().split() == ["y", "2"]
    assert any("Installing [" in a.question for a in outcome.answered), transcript
    kept = json.loads((plan / "answers.json").read_text())["answered"]
    assert [(k["question"], k["answer"]) for k in kept] == [
        ("Restore the tavern? [y]es or [n]o", "y"),
        ("Please select 1 or 2 and press Enter.", "2")]


MENU_AFTER = """BACKUP ~menu/backup~
AUTHOR ~iemod-fetch test~
VERSION ~v30~

BEGIN ~Asks with its menu after the question~
PRINT ~Which portraits?~
PRINT ~1] Original~
PRINT ~2] Select 5 or 10 random ones~
ACTION_READLN choice
APPEND_OUTER ~menu-answer.txt~ ~%choice%~
"""


def test_a_menu_after_the_question_does_not_limit_its_answer(tmp_path):
    """Second review of #98: mod_installer fires on "2] Select 5 or 10 random
    ones" (its choice words); the recorded "1" still goes in."""
    import json

    from test_real_weidu import make_game
    game = tmp_path / "bg2ee"
    make_game(str(game), "BG2EE")
    (game / "menu-answer.txt").write_text("")
    mods = tmp_path / "mods"
    (mods / "menu").mkdir(parents=True)
    (mods / "menu" / "menu.tp2").write_text(MENU_AFTER)
    plan = tmp_path / "plan"
    plan.mkdir()
    (plan / "WeiDU.log").write_text(
        "// Log of Currently Installed WeiDU Mods\n"
        "~menu/menu.tp2~ #0 #0 // Asks with its menu after the question // @wlb-inputs: 1\n")
    lines, asked = [], []
    outcome = api.start_install(str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER,
                                WEIDU, ask=lambda q, b: asked.append(q) or None,
                                on_event=lambda e: lines.append(e.text)).run()
    transcript = "\n".join(lines)
    assert outcome.ok and asked == [], transcript
    assert (game / "menu-answer.txt").read_text().split() == ["1"]
    kept = json.loads((plan / "answers.json").read_text())["answered"]
    assert [(k["answer"], k["source"]) for k in kept] == [("1", "recorded")], kept


WARNS = """BACKUP ~warns/backup~
AUTHOR ~iemod-fetch test~
VERSION ~2~

BEGIN ~One~
COPY ~warns/f.txt~ ~override/one.txt~

BEGIN ~Careful~
COPY ~warns/f.txt~ ~override/careful.txt~
WARN ~careful~
"""


def test_each_component_gets_weidus_own_verdict(tmp_path):
    """Item 69 (ADR-0053): mod_installer starts WeiDU with --logapp --autolog,
    so every run appends to the game's WSETUP.DEBUG; each component's
    verdict is read from what this install appended, and held to WeiDU.log."""
    import json

    from test_real_weidu import make_game
    game = tmp_path / "bg2ee"
    make_game(str(game), "BG2EE")
    # an earlier install's debug file, with a verdict on a component this
    # install never reaches: not read, only what this install appends is
    (game / "WSETUP.DEBUG").write_text(
        f"WeiDU v 25100 Log\n\n {WEIDU} bad/bad.tp2 --force-install-list 2 --logapp\n"
        "Installing [Later]\nSUCCESSFULLY INSTALLED      Later\n")
    mods = tmp_path / "mods"
    for name, tp2 in (("warns", WARNS), ("bad", BAD)):
        (mods / name).mkdir(parents=True)
        (mods / name / f"{name}.tp2").write_text(tp2)
    (mods / "warns" / "f.txt").write_text("f\n")
    (mods / "bad" / "a.txt").write_text("mod\n")
    with open(mods / "bad" / "bad.tp2", "a") as fh:
        fh.write("\nBEGIN ~Later~\nCOPY ~bad/a.txt~ ~override/later.txt~\n")
    plan = tmp_path / "plan"
    plan.mkdir()
    (plan / "WeiDU.log").write_text("// Log of Currently Installed WeiDU Mods\n"
                                    "~warns/warns.tp2~ #0 #0 // One\n"
                                    "~warns/warns.tp2~ #0 #1 // Careful\n"
                                    "~bad/bad.tp2~ #0 #0 // Fine\n"
                                    "~bad/bad.tp2~ #0 #1 // Broken\n"
                                    "~bad/bad.tp2~ #0 #2 // Later\n")
    outcome = api.start_install(str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER,
                                WEIDU, ask=lambda q, b: None).run()
    assert not outcome.ok                                   # the exit code: something failed
    got = [(x.key, x.status, x.name) for x in outcome.results]
    assert got[:4] == [(("warns.tp2", 0), "installed", "One"),
                       (("warns.tp2", 1), "installed with warnings", "Careful"),
                       (("bad.tp2", 0), "installed", "Fine"),
                       (("bad.tp2", 1), "not installed (errors)", "Broken")], got
    assert all(not x.note for x in outcome.results[:4])
    assert (got[4][0], got[4][1]) == (("bad.tp2", 2), "not reached")     # stopped before
    written = json.loads((plan / "results.json").read_text())["components"]
    assert [c["status"] for c in written[:4]] == [x[1] for x in got[:4]]


SKIPS = """BACKUP ~skips/backup~
AUTHOR ~iemod-fetch test~
VERSION ~1~

BEGIN ~First~
COPY ~skips/f.txt~ ~override/first.txt~

BEGIN ~Middle~
REQUIRE_PREDICATE (0 == 1) ~not for this game~
COPY ~skips/f.txt~ ~override/middle.txt~

BEGIN ~Last~
COPY ~skips/f.txt~ ~override/last.txt~
"""


def test_weidus_debug_file_for_a_skipped_component_in_a_batch(tmp_path):
    """Review of #109: WeiDU itself, given three components with the middle
    one's REQUIRE_PREDICATE false, as a batch would give them - measured,
    not assumed: `SKIPPING: [Middle]`, no verdict, the others where they are."""
    import subprocess

    from test_real_weidu import make_game

    from iemod_fetch import results
    game = tmp_path / "bg2ee"
    make_game(str(game), "BG2EE")
    (game / "skips").mkdir()
    (game / "skips" / "skips.tp2").write_text(SKIPS)
    (game / "skips" / "f.txt").write_text("f\n")
    subprocess.run([WEIDU, "skips/skips.tp2", "--force-install-list", "0", "1", "2",  # noqa: S603
                    "--use-lang", "en_US", "--language", "0", "--no-exit-pause",
                    "--logapp", "--autolog", "--log-extern"], cwd=game,
                   stdin=subprocess.DEVNULL, capture_output=True, timeout=120, check=False)
    debug = (game / "WSETUP.DEBUG").read_text(errors="replace")
    assert "SKIPPING: [Middle]" in debug
    assert results.debug_verdicts(debug) == {("skips.tp2", 0): (results.OK, "First"),
                                             ("skips.tp2", 2): (results.OK, "Last")}
    found = results.results([("skips.tp2", n) for n in (0, 1, 2)], "",
                            (game / "WeiDU.log").read_text(), debug)
    assert [x.status for x in found] == [results.OK, results.SKIPPED, results.OK]


UNDER_A_CONDITION = """BACKUP ~cond/backup~
AUTHOR ~iemod-fetch test~
VERSION ~v30~

BEGIN ~Asks under a condition, then always~
ACTION_IF NOT FILE_EXISTS ~cond/prefs.txt~ BEGIN
  PRINT ~Which portraits do you want, old or new?~
  ACTION_READLN portraits
END ELSE BEGIN
  OUTER_SPRINT portraits ~preset~
END
PRINT ~Please enter how many extra kits should be installed:~
ACTION_READLN kits
APPEND_OUTER ~cond-answers.txt~ ~%portraits% %kits%~
"""


@pytest.mark.parametrize("asked_first", [True, False])
def test_the_real_window_is_recognised_and_answered_by_question(tmp_path, asked_first):
    """ADR-0049: a question under a condition, which the log's order cannot
    answer, is recognised by its text in the real mod_installer's window and
    answered by its key - and when the condition skips it (prefs.txt there),
    the next question still gets its own answer. Measured: mod_installer
    16.0.0 flags a question only when its window holds one of its choice
    words or phrases (parser_config.rs: "enter", "please enter", "do you
    want"...); a question with none ("How many kits?" alone) is never put
    to anyone and WeiDU waits until mod_installer's timeout, 3 hours - so
    the second question says "Please enter"."""
    from test_real_weidu import make_game
    game = tmp_path / "bg2ee"
    make_game(str(game), "BG2EE")
    (game / "cond-answers.txt").write_text("")
    mods = tmp_path / "mods"
    (mods / "cond").mkdir(parents=True)
    (mods / "cond" / "cond.tp2").write_text(UNDER_A_CONDITION)
    if not asked_first:
        (mods / "cond" / "prefs.txt").write_text("")      # copied into the game with the mod
    plan = tmp_path / "plan"
    plan.mkdir()
    (plan / "WeiDU.log").write_text(
        "// Log of Currently Installed WeiDU Mods\n"
        "~cond/cond.tp2~ #0 #0 // Asks under a condition, then always\n")
    answers = {"cond.tp2#0": {"Which portraits do you want, old or new?": "new",
                              "Please enter how many extra kits should be installed:": "3"}}
    lines, asked = [], []
    outcome = api.start_install(str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER,
                                WEIDU, ask=lambda q, b: asked.append(q) or None,
                                on_event=lambda e: lines.append(e.text),
                                answers=answers).run()
    transcript = "\n".join(lines)
    assert outcome.ok and asked == [], transcript
    expected = ["new", "3"] if asked_first else ["preset", "3"]
    assert (game / "cond-answers.txt").read_text().split() == expected, transcript
    assert {a.source for a in outcome.answered} == {"by question"}, transcript


ASKED_UNTIL_VALID = """BACKUP ~rep/backup~
AUTHOR ~iemod-fetch test~
VERSION ~v30~

BEGIN ~Asks until the answer is valid~
OUTER_SET n = 0
OUTER_WHILE (n < 1 OR n > 5) BEGIN
  PRINT ~Please enter a number between 1 and 5:~
  ACTION_READLN n
END
APPEND_OUTER ~rep-answer.txt~ ~%n%~
"""


def test_a_stored_answer_the_mod_refuses_is_given_once_then_the_player_answers(tmp_path):
    """Review of #111, reproduced with the real binaries: a loop asking until
    valid got the same refused stored answer forever (16 in 40 s). Given
    once; asked again, the player answers."""
    from test_real_weidu import make_game
    game = tmp_path / "bg2ee"
    make_game(str(game), "BG2EE")
    (game / "rep-answer.txt").write_text("")
    mods = tmp_path / "mods"
    (mods / "rep").mkdir(parents=True)
    (mods / "rep" / "rep.tp2").write_text(ASKED_UNTIL_VALID)
    plan = tmp_path / "plan"
    plan.mkdir()
    (plan / "WeiDU.log").write_text("// Log of Currently Installed WeiDU Mods\n"
                                    "~rep/rep.tp2~ #0 #0 // Asks until the answer is valid\n")
    asked, lines = [], []
    outcome = api.start_install(
        str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER, WEIDU,
        ask=lambda q, b: asked.append(q) or "3", on_event=lambda e: lines.append(e.text),
        answers={"rep.tp2#0": {"Please enter a number between 1 and 5:": "9"}}).run()
    transcript = "\n".join(lines)
    assert outcome.ok and len(asked) == 1, transcript
    assert [a.source for a in outcome.answered] == ["by question", "player"], transcript
    assert (game / "rep-answer.txt").read_text().split() == ["3"]


NO_CHOICE_WORD = """BACKUP ~plain/backup~
AUTHOR ~iemod-fetch test~
VERSION ~v30~

BEGIN ~Asks with no choice word~
PRINT ~{PRINTED}~
ACTION_READLN kits
APPEND_OUTER ~plain-answer.txt~ ~%kits%~
"""


@pytest.mark.parametrize(("printed", "phrase"), [
    ("How many extra kits should be installed?", "how many extra kits should be installed?"),
    # review of #120: the question's text read with its spaces collapsed
    # gave a phrase no line WeiDU prints holds - two lines, two spaces
    ("Kits menu\nHow many extra kits should be installed?",
     "how many extra kits should be installed?"),
    ("How many extra  kits should be installed?", "how many extra  kits should be installed?"),
])
def test_a_question_without_choice_words_is_asked_through_the_parser_config(tmp_path, printed,
                                                                            phrase):
    """ADR-0057: mod_installer 16.0.0 never puts "How many extra kits should
    be installed?" to anyone (no choice word or phrase): WeiDU would wait for
    its 3-hour timeout. Its expected text, added to mod_installer's parser
    config for this install, makes it a question, answered by its key. The
    run is cancelled after 120 s, so a regression fails instead of hanging."""
    import threading
    from test_real_weidu import make_game
    game = tmp_path / "bg2ee"
    make_game(str(game), "BG2EE")
    (game / "plain-answer.txt").write_text("")
    mods = tmp_path / "mods"
    (mods / "plain").mkdir(parents=True)
    (mods / "plain" / "plain.tp2").write_text(NO_CHOICE_WORD.replace("{PRINTED}", printed))
    plan = tmp_path / "plan"
    plan.mkdir()
    (plan / "WeiDU.log").write_text("// Log of Currently Installed WeiDU Mods\n"
                                    "~plain/plain.tp2~ #0 #0 // Asks with no choice word\n")
    lines: list[str] = []
    install = api.start_install(
        str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER, WEIDU,
        ask=lambda q, b: None, on_event=lambda e: lines.append(e.text),
        answers={"plain.tp2#0": {" ".join(printed.split()): "4"}})
    timer = threading.Timer(120, install.cancel)
    timer.start()
    try:
        outcome = install.run()
    finally:
        timer.cancel()
    transcript = "\n".join(lines)
    assert outcome.ok, transcript
    assert install.parser_phrases == [phrase], transcript
    assert (plan / "mod_installer-config").is_dir()
    assert (game / "plain-answer.txt").read_text().split() == ["4"], transcript
    assert [a.source for a in outcome.answered] == ["by question"], transcript


EMPTY_BGEE = """// Log of Currently Installed WeiDU Mods
// The top of the file is the 'oldest' mod
// ~TP2_File~ #language_number #component_number // [Subcomponent Name -> ] Component Name [ : Version]
"""


def test_an_eet_plan_with_nothing_for_bgee_installs(tmp_path):
    """mod_installer's eet run is always given BG:EE's log: one that holds the
    header alone is taken, and the EET game gets its part."""
    from test_real_weidu import make_game
    games = {}
    for name in ("BGEE", "BG2EE"):
        make_game(str(tmp_path / name.lower()), name)
        games[name] = str(tmp_path / name.lower())
    mods = tmp_path / "mods"
    (mods / "two").mkdir(parents=True)
    (mods / "two" / "two.tp2").write_text(TWO)
    plan = tmp_path / "plan"
    plan.mkdir()
    (plan / "WeiDU-BGEE.log").write_text(EMPTY_BGEE)
    (plan / "WeiDU.log").write_text(EMPTY_BGEE + "~two/two.tp2~ #0 #0 // First: 1\n")
    lines = []
    outcome = api.start_install(str(plan), {"BGEE": games["BGEE"], "EET": games["BG2EE"]},
                                str(mods), MOD_INSTALLER, WEIDU, ask=lambda q, b: None,
                                on_event=lambda e: lines.append(e.text)).run()
    transcript = "\n".join(lines)
    assert outcome.ok, transcript
    assert [(r.key, r.status) for r in outcome.results] == [(("two.tp2", 0), "installed")], \
        transcript


REFUSED = """BACKUP ~{mod}/backup~
AUTHOR ~iemod-fetch test~
VERSION ~1~

BEGIN ~Not here~
REQUIRE_PREDICATE GAME_IS ~pstee~ ~This component needs PSTEE~
PRINT ~x~
BEGIN ~Not offered here~
SUBCOMPONENT ~Choice~ (GAME_IS ~pstee~)
PRINT ~y~
BEGIN ~Goes in~
PRINT ~z~
"""


def test_a_refused_component_is_left_out_and_the_exit_status_does_not_say_it(tmp_path):
    """ADR-0092: what the wizard warns of, as it happens. The one after
    SUBCOMPONENT goes in, whatever its condition says."""
    from test_real_weidu import make_game
    game, mods, plan = tmp_path / "bg2ee", tmp_path / "mods", tmp_path / "plan"
    make_game(str(game), "BG2EE")
    (mods / "left").mkdir(parents=True)
    (mods / "left" / "left.tp2").write_text(REFUSED.replace("{mod}", "left"))
    plan.mkdir()
    (plan / "WeiDU.log").write_text("".join(
        f"~left\\left.tp2~ #0 #{n} // x\n" for n in range(3)))
    outcome = api.start_install(str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER,
                                WEIDU, ask=lambda q, b: None).run()
    assert outcome.ok and outcome.returncode == 0
    assert [(r.key[1], r.status, r.note) for r in outcome.results] == [
        (0, "skipped", "This component needs PSTEE"), (1, "installed", ""), (2, "installed", "")]


def test_a_component_that_fails_stops_the_install_and_is_named(tmp_path):
    """ADR-0092: an error is not a refusal. What comes after is not tried."""
    from test_real_weidu import make_game
    game, mods, plan = tmp_path / "bg2ee", tmp_path / "mods", tmp_path / "plan"
    make_game(str(game), "BG2EE")
    (mods / "fails").mkdir(parents=True)
    (mods / "fails" / "fails.tp2").write_text(
        LOWER.split("BEGIN")[0].replace("{mod}", "fails")
        + "BEGIN ~Before~\nPRINT ~x~\nBEGIN ~Fails~\nCOPY ~fails/missing.bam~ ~override~\n"
          "BEGIN ~After~\nPRINT ~z~\n")
    plan.mkdir()
    (plan / "WeiDU.log").write_text("".join(
        f"~fails\\fails.tp2~ #0 #{n} // x\n" for n in range(3)))
    outcome = api.start_install(str(plan), {"BG2EE": str(game)}, str(mods), MOD_INSTALLER,
                                WEIDU, ask=lambda q, b: None).run()
    assert not outcome.ok and outcome.returncode == 1
    assert [(r.key[1], r.name, r.status) for r in outcome.results] == [
        (0, "Before", "installed"), (1, "Fails", "not installed (errors)"), (2, "", "not reached")]
    assert "missing.bam" in outcome.results[1].errors[0]


def installed_eet(tmp_path, bgee, eet, core):
    """An EET install of made-up mods on made-up games, as the wizard runs it."""
    from test_real_weidu import make_game
    games, mods, plan = {}, tmp_path / "mods", tmp_path / "plan"
    for name, kind in (("BGEE", "BGEE"), ("EET", "BG2EE")):
        games[name] = str(tmp_path / name)
        make_game(games[name], kind)
    head = LOWER.split("BEGIN")[0]
    for name, body in (("eet", core.replace("{bgee}", games["BGEE"])),
                       ("drizztsaga", "BEGIN ~As it was~\nPRINT ~x~\nBEGIN ~Harder~\nPRINT ~y~\n"),
                       ("after", ("BEGIN ~After~\nPRINT ~z~\n"
                                 "BEGIN ~Gone~ DEPRECATED ~no more~\nPRINT ~w~\n"))):
        (mods / name).mkdir(parents=True)
        (mods / name / f"{name}.tp2").write_text(head.replace("{mod}", name) + body)
    plan.mkdir()
    for log, steps in (("WeiDU-BGEE.log", bgee), ("WeiDU.log", eet)):
        (plan / log).write_text("".join(
            f"~{mod}\\{mod}.tp2~ #0 #{number} // x\n" for mod, number in steps))
    outcome = api.start_install(str(plan), games, str(mods), MOD_INSTALLER, WEIDU,
                                ask=lambda q, b: None).run()
    return outcome, [(r.key[0], r.key[1], r.status) for r in outcome.results]


def timeline_of(tmp_path):
    """timeline.log's starts, ends and last sentence (ADR-0086)."""
    lines = (tmp_path / "plan" / "timeline.log").read_text(encoding="utf-8").splitlines()
    facts = [line[27:].split(None, 1) for line in lines if line[:2] == "20"]
    return ([text for kind, text in facts if kind == "start"],
            [(kind, text.split(" (")[0]) for kind, text in facts if kind in ("done", "FAILED", "end")],
            lines[-1])


# EET.tp2's own check of the BG:EE log, in its shape: PATCH_FAIL, not a requirement
MERGE_CHECK = """BEGIN ~core~
COPY + ~{bgee}/WeiDU.log~ ~%TEMP_FOLDER%~
  COUNT_REGEXP_INSTANCES "^~DRIZZTSAGA[/\\\\]DRIZZTSAGA\\.TP2~ #[0-9]+ #1 " n
  PATCH_IF (n > 0) BEGIN
    PATCH_FAIL ~wrong Drizzt Saga component~
  END
"""


def test_what_eet_does_not_import_stops_the_install_at_its_core(tmp_path):
    """ADR-0092: not one of those the install goes on without."""
    outcome, came_to = installed_eet(tmp_path, [("drizztsaga", 1)], [("eet", 0), ("after", 0)],
                                     MERGE_CHECK)
    assert not outcome.ok and outcome.returncode == 1
    assert came_to == [("drizztsaga.tp2", 1, "installed"), ("eet.tp2", 0, "not installed (errors)"),
                       ("after.tp2", 0, "not reached")]
    started, ended, last = timeline_of(tmp_path)
    assert started == ["drizztsaga.tp2 #1 (x), 1 of 3", "eet.tp2 #0 (x), 2 of 3"]
    assert ended == [("done", "drizztsaga.tp2 #1"), ("FAILED", "eet.tp2 #0")]
    assert last.startswith("It stopped at eet.tp2 #0") and "wrong Drizzt Saga component" in last
    (tmp_path / "ok").mkdir()
    assert installed_eet(tmp_path / "ok", [("drizztsaga", 0)], [("eet", 0), ("after", 0)],
                         MERGE_CHECK)[0].ok
    started, ended, last = timeline_of(tmp_path / "ok")
    assert len(started) == 3 and last == "The install ran to its end."
    assert ended == [("done", "drizztsaga.tp2 #0"), ("done", "eet.tp2 #0"), ("done", "after.tp2 #0")]


@pytest.mark.parametrize("number", [77, 1])
def test_a_number_the_mod_does_not_have_or_offer_stops_the_install(tmp_path, number):
    outcome, came_to = installed_eet(tmp_path, [("drizztsaga", 0)],
                                     [("eet", 0), ("after", number), ("after", 0)], MERGE_CHECK)
    assert not outcome.ok and outcome.returncode == 1
    assert came_to[-2:] == [("after.tp2", number, "not reached"), ("after.tp2", 0, "not reached")]
    assert f"It stopped at after.tp2 #{number} (x)" in timeline_of(tmp_path)[2]


def test_a_mod_looked_at_and_not_chosen_is_not_installed(tmp_path, monkeypatch):
    """ADR-0097: downloaded into the project's Mods by download_mod, beside the
    one that is chosen; the plan is the wizard's own."""
    import json

    from test_download_mod import packed
    from test_real_weidu import make_game
    game, project, krion = tmp_path / "bg2ee", tmp_path / "project", os.path.join(
        os.path.dirname(__file__), "data", "krion")
    make_game(str(game), "BG2EE")
    project.mkdir()
    lcc = tmp_path / "lcc.json"
    lcc.write_text(json.dumps({"mods": [{"id": n, "name": name, "tp2": name, "urls": []}
                                        for n, name in enumerate(("seen", "two"))]}))
    (project / api.PROJECT_FILE).write_text(
        f"[iemod-fetch]\ncatalogue = {lcc}\nno_update_data = true\nno_default_data = true\n"
        f"no_discovery = true\norder_catalogue = {krion}\n")
    monkeypatch.chdir(project)
    for name in ("seen", "two"):
        (tmp_path / f"{name}.zip").write_bytes(packed(name))
        assert api.download_mod(str(project), name,
                                supplied=str(tmp_path / f"{name}.zip"))["status"] == "ok"
    for name in ("seen", "two"):
        tp2 = project / "Mods" / name / f"setup-{name}.tp2"
        tp2.write_text(TWO.replace("two/", f"{name}/"))
    chosen = [("two/setup-two.tp2", 0)]
    api.save_selection(str(project), "BG2EE", chosen)
    api.write_install_plan("BG2EE", chosen, folder=str(project), order_catalogue=krion,
                           data_dir=str(tmp_path / "no"))
    outcome = api.start_install(str(project / api.INSTALL_PLAN_DIR), {"BG2EE": str(game)},
                                str(project / "Mods"), MOD_INSTALLER, WEIDU,
                                ask=lambda q, b: None).run()
    assert outcome.ok and [r.key for r in outcome.results] == [("setup-two.tp2", 0)]
    assert "SEEN" not in (game / "WeiDU.log").read_text().upper()
    assert not (game / "seen").exists() and (project / "Mods/seen").is_dir()


def test_a_mod_weidu_cannot_read_is_a_failure_though_mod_installer_ends_with_0(tmp_path):
    """The trial of 4.6.0: what the wizard, results.json and the timeline say of it."""
    outcome, came_to = installed_eet(tmp_path, [("drizztsaga", 0)], [("eet", 0), ("after", 0)],
                                     "THIS IS NOT A TP2 {{{\n")
    assert outcome.ok
    assert came_to == [("drizztsaga.tp2", 0, "installed"), ("eet.tp2", 0, "not installed (errors)"),
                       ("after.tp2", 0, "installed")]
    (failed,), skipped = api.not_in(outcome.results)
    assert skipped == []                            # WeiDU writes eet\\eet.tp2 on Windows
    assert "ERROR: parsing [eet/eet.tp2]" in failed.errors[-1].replace("\\", "/")
    assert timeline_of(tmp_path)[2].startswith("The install ran to its end, but 1 planned component(s) "
                                               "are not in: first eet.tp2 #0 (x), ERROR: parsing")


def test_a_mod_corrected_is_read_from_the_games_copy(tmp_path):
    """What the page advises after a failure: mod_installer 16.0.0 does not copy
    a mod the game has already."""
    broken = "BEGIN ~core~\nCOPY ~eet/lost.itm~ ~override~\n"
    outcome, _came_to = installed_eet(tmp_path, [("drizztsaga", 0)], [("eet", 0), ("after", 0)], broken)
    assert not outcome.ok
    plan, games = str(tmp_path / "plan"), {n: str(tmp_path / n) for n in ("BGEE", "EET")}
    copy = next(p["copy"] for p in api.install_progress(plan, games)["phases"] if p["next"])
    assert copy == os.path.join(games["EET"], "eet")

    def resume():
        return api.start_install(plan, games, str(tmp_path / "mods"), MOD_INSTALLER, WEIDU,
                                 ask=lambda q, b: None, resume=True).run().ok
    for where, goes_on in ((str(tmp_path / "mods" / "eet"), False), (copy, True)):
        path = os.path.join(where, "eet.tp2")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace("COPY ~eet/lost.itm~ ~override~", "PRINT ~mended~"))
        assert resume() is goes_on


TEXTS = """BACKUP ~{mod}/backup~
AUTHOR ~iemod-fetch test~
VERSION ~1~
LANGUAGE ~English~ ~en_US~ ~{mod}/en.tra~
LANGUAGE ~Italiano~ ~it_IT~ ~{mod}/it.tra~

BEGIN ~A text~
OUTER_SET ref = RESOLVE_STR_REF(@1)

BEGIN ~Only in the game's own language~
REQUIRE_PREDICATE (~%EE_LANGUAGE%~ STRING_EQUAL_CASE ~%LANGUAGE%~) ~not the game's~
OUTER_SET ref = RESOLVE_STR_REF(@2)
"""


@pytest.mark.parametrize("folder,asked,preferred,went,second", [
    ("it_IT", None, ["it_IT"], "it_IT", True), ("it_it", None, ["it_IT"], "it_it", True),
    ("it_IT", "en_US", ["it_IT"], "en_US", False), (None, None, ["it_IT"], "en_US", False)],
    ids=["italian", "lower-case folder", "english chosen", "no italian in the game"])
def test_the_texts_go_to_the_language_the_game_is_played_in(tmp_path, folder, asked, preferred,
                                                            went, second):
    """
    ADR-0100, on games WeiDU takes for BG:EE and BG2:EE (their area in chitin.key:
    without it --use-lang means nothing). The second component is EEFixpack #2's
    condition: a mod in Italian on a game in English is left out, and no error.
    """
    from test_gamedir import ARE, game
    from test_real_weidu import make_game
    make_game(str(tmp_path / "tlk"), "BG2EE")
    tlk = (tmp_path / "tlk" / "dialog.tlk").read_bytes()
    games, there = {}, [one for one in ("en_US", folder) if one]
    for name, area in (("BGEE", "OH1000"), ("EET", "OH6000")):
        root = games[name] = game(tmp_path, name, [(area, ARE)],
                                  files=[f"lang/{one}/dialog.tlk" for one in there])
        for one in there:
            with open(f"{root}/lang/{one}/dialog.tlk", "wb") as fh:
                fh.write(tlk)
    mods, plan = tmp_path / "Mods", tmp_path / api.INSTALL_PLAN_DIR
    plan.mkdir()
    for mod, log in (("one", "WeiDU-BGEE.log"), ("two", "WeiDU.log")):
        (mods / mod).mkdir(parents=True)
        (mods / mod / f"{mod}.tp2").write_text(TEXTS.format(mod=mod))
        for code, text in (("en", "Hello"), ("it", "Salve")):
            (mods / mod / f"{code}.tra").write_text(f"@1 = ~{text} {mod}~ @2 = ~{text} again {mod}~\n")
        (plan / log).write_text(f"~{mod}/{mod}.tp2~ #1 #0 // A text\n"
                                f"~{mod}/{mod}.tp2~ #1 #1 // Only in the game's own language\n")
    api.save_project(str(tmp_path), "EET", games["BGEE"], games["EET"], preferred, asked)
    texts = api.game_texts(str(tmp_path))
    assert texts["problem"] is None and not texts["begun"]
    lines = []
    install = api.start_install(str(plan), games, str(mods), MOD_INSTALLER, WEIDU,
                                ask=lambda q, b: None, on_event=lambda e: lines.append(e.text),
                                language=texts["code"], confirmed_closed=True)
    outcome = install.run()
    transcript = "\n".join(lines)
    assert outcome.ok, transcript
    for name, mod in (("BGEE", "one"), ("EET", "two")):
        for one in there:
            with open(f"{games[name]}/lang/{one}/dialog.tlk", "rb") as fh:
                held = fh.read()
            assert (f"Salve {mod}".encode() in held) == (one == went), transcript
            assert (f"Salve again {mod}".encode() in held) == (one == went and second), transcript
    assert api.game_texts(str(tmp_path))["begun"]


def test_a_language_the_game_has_not_is_no_install_though_all_ends_well(tmp_path, monkeypatch):
    """What the check before it is for: WeiDU stops with a fatal error and exit status 0,
    mod_installer says Installed. Were one to pass, what came of it says it all the same."""
    from iemod_fetch import gametext
    from test_real_weidu import make_game
    make_game(str(tmp_path / "game"), "BG2EE")
    (tmp_path / "Mods" / "one").mkdir(parents=True)
    (tmp_path / "Mods" / "one" / "one.tp2").write_text(LOWER.format(mod="one"))
    (tmp_path / "Mods" / "one" / "f.txt").write_text("x")
    (tmp_path / "plan").mkdir()
    (tmp_path / "plan" / "WeiDU.log").write_text("~one/one.tp2~ #0 #0 // Only one\n")
    given = (str(tmp_path / "plan"), {"BG2EE": str(tmp_path / "game")}, str(tmp_path / "Mods"),
             MOD_INSTALLER, WEIDU)
    with pytest.raises(ConfigError, match="cannot go to Japanese"):
        api.start_install(*given, ask=lambda q, b: None, language="ja_JP", confirmed_closed=True)
    monkeypatch.setattr(gametext, "common", lambda _games: None)
    outcome = api.start_install(*given, ask=lambda q, b: None, language="ja_JP",
                                confirmed_closed=True).run()
    ((left,), _skipped) = api.not_in(outcome.results)
    assert left.status == "not installed (errors)"
    assert "None of the dialog paths were a match" in left.errors[0]
