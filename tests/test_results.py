"""
What each component of an install came to (GUI-AUDIT M8 item 69, ADR-0053):
WeiDU's own verdicts in WSETUP.DEBUG, held to WeiDU.log before and after.
The debug text below is the shape the real mod_installer 16.0.0 and WeiDU
v251 write (measured; test_real_mod_installer.py checks it against them).
"""
import os

import pytest

from iemod_fetch import results as r

WEIDU = "/opt/weidu/weidu"


def block(tp2, numbers, body):
    return (f"WeiDU v 25100 Log\n\n {WEIDU} {tp2} --force-install-list {numbers} "
            f"--use-lang en_US --language 0 --no-exit-pause --logapp --autolog "
            f"--log-extern\n[./chitin.key] loaded, 24 bytes\n{body}\n\t\tWeiDU Timings\n"
            f"TOTAL                            0.072\n")


DEBUG = (block("good/good.tp2", "0", "Installing [One] [2]\nSaving This Log:\n"
               "GOOD/GOOD.TP2  0  0 Installed ~One~\n\nSUCCESSFULLY INSTALLED      One\n")
         + block("good/good.tp2", "1", "Installing [Warns] [2]\ncareful\nSaving This Log:\n"
                 "\nINSTALLED WITH WARNINGS     Warns\n")
         + block("bad/bad.tp2", "1", "Installing [Broken]\nFAILURE:\nbroken\n"
                 "ERROR Installing [Broken], rolling back to previous state\n"
                 "NOT INSTALLED DUE TO ERRORS Broken\n"))
LOG = ("// Log of Currently Installed WeiDU Mods\n"
       "~GOOD/GOOD.TP2~ #0 #0 // One: 2\n~GOOD/GOOD.TP2~ #0 #1 // Warns: 2\n")


def test_each_weidu_run_gives_its_components_verdicts():
    assert r.debug_verdicts(DEBUG) == {
        ("good.tp2", 0): (r.OK, "One"), ("good.tp2", 1): (r.WARNINGS, "Warns"),
        ("bad.tp2", 1): (r.ERRORS, "Broken")}


def test_a_batch_of_several_components_is_matched_in_its_order():
    text = block("Mod\\SETUP-MOD.TP2", "3 10 20",
                 "Installing [A]\nSUCCESSFULLY INSTALLED      A\nInstalling [B]\n"
                 "INSTALLED WITH WARNINGS     B\nInstalling [C]\n"
                 "NOT INSTALLED DUE TO ERRORS C\n")
    assert r.debug_verdicts(text) == {("setup-mod.tp2", 3): (r.OK, "A"),
                                      ("setup-mod.tp2", 10): (r.WARNINGS, "B"),
                                      ("setup-mod.tp2", 20): (r.ERRORS, "C")}


def test_a_run_cut_short_has_no_verdict_for_its_last_component():
    text = block("m/m.tp2", "0 1", "Installing [A]\nSUCCESSFULLY INSTALLED      A\n"
                                   "Installing [B]\n")
    assert r.debug_verdicts(text) == {("m.tp2", 0): (r.OK, "A")}


def test_a_verdict_out_of_step_with_its_installing_line_is_not_guessed():
    text = block("m/m.tp2", "0", "Installing [A]\nSUCCESSFULLY INSTALLED      Other\n")
    assert r.debug_verdicts(text) == {}


def test_the_log_decides_and_the_debug_file_says_why():
    planned = [("good.tp2", 0), ("good.tp2", 1), ("bad.tp2", 0), ("bad.tp2", 1)]
    after = LOG + "~BAD/BAD.TP2~ #0 #0 // Fine\n"
    found = {res.key: res for res in r.results(planned, "", after, DEBUG)}
    assert found[("good.tp2", 0)].status == r.OK and found[("good.tp2", 0)].name == "One"
    assert found[("good.tp2", 1)].status == r.WARNINGS
    # in the log, no word in the debug file: installed, said so
    assert found[("bad.tp2", 0)].status == r.OK
    assert "no word" in found[("bad.tp2", 0)].note
    assert found[("bad.tp2", 1)].status == r.ERRORS and found[("bad.tp2", 1)].note == ""


def test_where_the_two_disagree_the_log_wins():
    planned = [("good.tp2", 0), ("bad.tp2", 1)]
    # the debug file says One went in, the log does not list it
    found = r.results(planned, "", "~BAD/BAD.TP2~ #0 #1 // Broken\n", DEBUG)
    assert [(x.status, bool(x.note)) for x in found] == [(r.ERRORS, True), (r.OK, True)]
    assert "WeiDU.log does not list it" in found[0].note
    assert "debug file says it failed" in found[1].note


def test_not_reached_and_already_there():
    planned = [("good.tp2", 0), ("late.tp2", 5)]
    found = r.results(planned, LOG, LOG, "")
    assert [(x.status, x.note) for x in found] == [
        (r.OK, "already installed before this run"), (r.NOT_REACHED, "")]
    assert found[1].as_dict() == {"tp2": "late.tp2", "component": 5, "name": "",
                                  "status": r.NOT_REACHED, "note": ""}


def test_a_component_skipped_by_its_predicate_does_not_shift_the_others():
    """Review of #109, measured with the real WeiDU: a component whose
    REQUIRE_PREDICATE fails gets `SKIPPING: [Name]` and no verdict."""
    text = block("skip/skip.tp2", "0 1 2",
                 "Installing [First] [1]\nSKIPPING: [Middle]\nInstalling [Last] [1]\n"
                 "Saving This Log:\nSKIP/SKIP.TP2  0  0 Installed ~First~\n"
                 "SKIP/SKIP.TP2  0  2 Installed ~Last~\n\nSUCCESSFULLY INSTALLED      First\n"
                 "SUCCESSFULLY INSTALLED      Last\n")
    assert r.debug_verdicts(text) == {("skip.tp2", 0): (r.OK, "First"),
                                      ("skip.tp2", 2): (r.OK, "Last")}
    found = r.results([("skip.tp2", 0), ("skip.tp2", 1), ("skip.tp2", 2)], "",
                      "~SKIP/SKIP.TP2~ #0 #0 // First\n~SKIP/SKIP.TP2~ #0 #2 // Last\n", text)
    assert [(x.status, x.note) for x in found] == [(r.OK, ""), (r.SKIPPED, ""), (r.OK, "")]


def test_a_component_passed_over_without_a_word_keeps_only_exact_numbers():
    """The order cannot be trusted when WeiDU's saved lines contradict it:
    an install keeps its exact number, a failure is left to the log."""
    text = block("m/m.tp2", "0 1 2",
                 "Installing [B]\nInstalling [C]\nSaving This Log:\n"
                 "M/M.TP2  0  1 Installed ~B~\n\nSUCCESSFULLY INSTALLED      B\n"
                 "NOT INSTALLED DUE TO ERRORS C\n")
    assert r.debug_verdicts(text) == {("m.tp2", 1): (r.OK, "B")}


def test_a_component_nobody_planned_is_said():
    """What mod_installer's check after each component stopped at, before it was
    turned off (ADR-0053, amendment): WeiDU.log gained something else."""
    log = ("~UB/SETUP-UB.TP2~ #0 #0 // planned\n"
           "~OTHER/SETUP-OTHER.TP2~ #0 #3 // not planned\n")
    found = r.results([("setup-ub.tp2", 0), ("setup-ub.tp2", 1)], "", log, "")
    assert [(x.key, x.status) for x in found] == [
        (("setup-ub.tp2", 0), r.OK), (("setup-ub.tp2", 1), r.NOT_REACHED),
        (("setup-other.tp2", 3), r.OK)]
    assert found[-1].note == "installed, though the plan does not name it"


def test_a_component_there_before_the_run_is_not_called_unplanned():
    log = "~OTHER/SETUP-OTHER.TP2~ #0 #3 // from an earlier run\n"
    assert r.results([], log, log, "") == []


def test_capitals_in_the_log_are_the_planned_component():
    found = r.results([("setup-cdtweaks.tp2", 100)], "",
                            "~CDTWEAKS/SETUP-CDTWEAKS.TP2~ #0 #100 // x\n", "")
    assert [(x.status, x.key) for x in found] == [(r.OK, ("setup-cdtweaks.tp2", 100))]


# ------------------------------------ a mod installed in Italian (4.3.0, a real EET)
ITALIAN = os.path.join(os.path.dirname(__file__), "data", "italian_failure")


def _italian(name):
    with open(os.path.join(ITALIAN, name), encoding="utf-8") as fh:
        return fh.read()


PLAN = [("fail.tp2", 1), ("fail.tp2", 2), ("fail.tp2", 3)]   # skipped, fails, after


@pytest.mark.parametrize("words", [r.Words(), r.Words().with_tra([_italian("setup.tra")])],
                         ids=["no translation read", "the mod's own words"])
def test_a_failure_said_in_italian_is_a_failure(words):
    """WeiDU 252 speaks the words of the mod's .tra: "Installazione [...]",
    "NON INSTALLATO A CAUSA DI ERRORI" - never the English ones."""
    found = {x.key: x for x in r.results(PLAN, "", "", _italian("WSETUP.DEBUG"), words)}
    failed = found[("fail.tp2", 2)]
    assert failed.status == r.ERRORS
    assert "ERROR: error loading [fail/missing.file]" in failed.errors
    assert found[("fail.tp2", 3)].status == r.NOT_REACHED


def test_a_component_weidu_skipped_says_why_and_is_not_a_failure():
    words = r.Words().with_tra([_italian("setup.tra")])
    skipped = r.results(PLAN, "", "", _italian("WSETUP.DEBUG"), words)[0]
    assert (skipped.status, skipped.note) == (r.SKIPPED, "Language selection fix not needed.")
    assert skipped.name == "Selezione lingua" and not skipped.errors


def test_the_mods_words_are_read_from_its_tra_whatever_its_form():
    words = r.Words().with_tra(['@-1016 = "Installation"\n@-1019=~OK ~ [SND]\n',
                                "@ -1032 = ~~~~~KO~~~~~\n@5 = ~not ours~\n"])
    assert "Installation" in words.installing and "Installing" in words.installing
    assert "OK" in words.ok and "KO" in words.errors and "not ours" not in str(words)


@pytest.mark.parametrize(("line", "said"), [
    ("Resource [nofile.xyz] not found in KEY file:", "not in the game"),
    ("ERROR: error loading [fail/missing.file]", "of the mod is missing"),
    ('ERROR: Unix.Unix_error(Unix.EACCES, "open", "./x")', "cannot be written"),
    ('ERROR: Sys_error("No space left on device")', "disk is full"),
    ("ERROR: Failure(something else)", "")])
def test_a_known_cause_is_said(line, said):
    cause = r.known_cause([line])
    assert (said in cause) if said else cause == ""


def test_the_shell_line_before_the_error_is_part_of_what_failed():
    """A player's EET install: the cause was two lines before the first ERROR,
    one of them on standard error, which WeiDU's debug file does not hold."""
    shell = ["/bin/sh: riga 1: weidu_external/data/eet/weidu: File o directory non esistente",
             "Shell command failed to execute: weidu_external/data/eet/weidu x"]
    said = [shell[1], "ERROR: error loading [weidu_external/temp/EET/bgee.tra]"]
    failed = r.Result(("eet.tp2", 0), "EET core", r.ERRORS, errors=list(said))
    fine = r.Result(("x.tp2", 0), "", r.OK)
    r.with_shell([fine, failed], shell)
    assert failed.errors == [*shell, said[1]] and fine.errors == []
    assert "a program the mod runs" in r.known_cause(failed.errors)
    assert [line for line in shell if r.shell_line(line)] == shell
    assert r.shell_line("[2026-12-27T00:00:00Z INFO  mod_installer::parser] " + shell[0])
    assert not r.shell_line("Copying 1 file ...")


def test_a_skip_with_no_reason_and_a_quoted_name_is_a_skip():
    debug = ('WeiDU v 25200 Log\n'
             '/g/weidu eefixpack/eefixpack.tp2 --force-install-list 1 10\n'
             'SKIPPING: [Beta Core Fixes]\n'
             'SKIPPING: ["Siege of Dragonspear" language selection fix]\n'
             '\tLanguage selection fix not needed.\n')
    found = r.results([("eefixpack.tp2", 1), ("eefixpack.tp2", 10)], "", "", debug)
    assert [(x.status, x.note) for x in found] == [
        (r.SKIPPED, ""), (r.SKIPPED, "Language selection fix not needed.")]


def _debug(*lines):
    return "WeiDU v 25200 Log\n/g/weidu m/m.tp2 --force-install-list 0 1 2 3\n" + "".join(
        line + "\n" for line in lines)


def test_each_failed_component_of_a_batch_is_named_with_its_own_errors():
    debug = _debug("SKIPPING: [Zero]", "Installing [One] [v1]", "ERROR: one broke",
                   r.STOPPED, "ERROR Installing [One], rolling back to previous state",
                   "ERROR: Unix.Unix_error(ENOENT) while rolling back",
                   "Automatically Skipping [One] because of error.",
                   "Installing [Two] [v1]", "SUCCESSFULLY INSTALLED      Two",
                   "Installing [Three] [v1]", "ABORT: no",
                   "Automatically skipping [Three] because it was aborted.")
    found = r.results([("m.tp2", n) for n in range(4)], "",
                      "~M/M.TP2~ #0 #2 // Two\n", debug)
    assert [(x.status, x.errors) for x in found] == [
        (r.SKIPPED, []), (r.ERRORS, ["ERROR: one broke"]), (r.OK, []),
        (r.ERRORS, ["ABORT: no"])]


def test_the_last_errors_before_the_stop_are_the_ones_kept_and_shown():
    noise = [f"ERROR: caught {n}" for n in range(20)]
    debug = _debug("Installing [Zero] [v1]", *noise, "ERROR: the decisive one", r.STOPPED,
                   "Automatically Skipping [Zero] because of error.")
    failed = r.results([("m.tp2", 0)], "", "", debug)[0]
    assert failed.errors[-1] == "ERROR: the decisive one" and len(failed.errors) == r.MAX_ERRORS
    shell = ["/bin/sh: 1: a: not found", "Shell command failed to execute: a",
             "/bin/sh: 1: b: not found"]
    r.with_shell([failed], shell)
    shown = r.shown_errors(failed.errors)
    assert len(shown) == 3 and "ERROR: the decisive one" in shown
    assert shown[0] == shell[-2] or shown[0] == shell[0]
    assert r.shown_errors(shell) == shell[-3:] and r.shown_errors([]) == []


def test_the_real_outputs_aftermath_is_not_work_going_on():
    """mod_installer 16.0.0 with WeiDU 252 in Italian: every line after the
    stop is the failure's; the next component's is not."""
    from pathlib import Path
    italian = Path(ITALIAN)
    words = r.Words().with_tra([(italian / "setup.tra").read_text()])
    lines = (italian / "mod_installer_late_question.log").read_text().splitlines()
    start = next(n for n, line in enumerate(lines) if r.STOPPED in line)
    assert [line for line in lines[start:] if words.goes_on(line)] == []
    head = "[2026-12-27T00:00:00Z INFO  mod_installer::parser] "
    assert words.goes_on(head + "Installazione [Dopo]") and words.goes_on(head + "Copying 1 file ...")


@pytest.mark.parametrize("before", [
    [],                                                # FAIL at once
    ["Copying 1 file ...", "ERROR: error loading [f/none]", r.STOPPED],   # caught first
])
def test_a_mods_own_fail_is_said_though_weidu_prints_it_after_the_undoing(before):
    """WeiDU 252, measured: `FAILURE:`, the stop, the undoing, and only then
    `ERROR: Failure(..)`."""
    said = 'ERROR: Failure("you need mod X first")'
    debug = _debug("Installing [Zero] [v1]", *before, "FAILURE:", "you need mod X first",
                   r.STOPPED, "ERROR Installing [Zero], rolling back to previous state",
                   "Uninstalled      0 files for [m/m.tp2] component 0.", said,
                   "Automatically Skipping [Zero] because of error.")
    failed = r.results([("m.tp2", 0)], "", "", debug)[0]
    assert failed.errors[-1] == said and said in r.shown_errors(failed.errors)



def test_a_mod_weidu_cannot_read_failed_and_was_not_unreached():
    """Measured (WeiDU 251): it ends there with 0 and says nothing of the
    component, and mod_installer goes on (trial of 4.6.0)."""
    debug = ("WeiDU v 25100 Log\n\n /w/weidu ub/setup-ub.tp2 --force-install-list 0 --use-lang en_US\n"
             "[ub/setup-ub.tp2] PARSE ERROR at line 5 column 1-17\nNear Text: REQUIRE_PREDICATE\n"
             "\tGLR parse error\nERROR: parsing [ub/setup-ub.tp2]: Parsing.Parse_error\n\n"
             "FATAL ERROR: Parsing.Parse_error\n"
             "WeiDU v 25100 Log\n\n /w/weidu c/c.tp2 --force-install-list 0 --use-lang en_US\n"
             "Installing [C]\nSUCCESSFULLY INSTALLED      C\n")
    planned = [("setup-ub.tp2", 0), ("c.tp2", 0)]
    ub, c = r.results(planned, "", "~C/C.TP2~ #0 #0 // C\n", debug)
    assert ub.status == r.ERRORS and c.status == r.OK
    assert ub.errors == ["ERROR: parsing [ub/setup-ub.tp2]: Parsing.Parse_error"]


def test_what_is_not_in_the_games_is_counted_in_one_place():
    found = [r.Result(("a", 0), "", r.SKIPPED), r.Result(("b", 0), "", r.OK),
             r.Result(("c", 0), "", r.NOT_REACHED), r.Result(("d", 0), "", r.WARNINGS),
             r.Result(("e", 0), "", r.ERRORS), r.Result(("f", 0), "", r.OK, r.UNPLANNED)]
    failed, skipped = r.not_in(found)
    assert [x.key[0] for x in failed] == ["c", "e"] and [x.key[0] for x in skipped] == ["a"]


def test_the_component_weidu_was_in_when_it_was_killed_is_said():
    """Its debug file just ends; one that ends by itself writes its timings."""
    debug = ("WeiDU v 25100 Log\n\n /w/weidu a/a.tp2 --force-install-list 0 --x\n"
             "Installing [A] [1]\n\nworking\n")
    planned = [("a.tp2", 0), ("b.tp2", 0)]
    a, b = r.results(planned, "", "", debug)
    assert (a.status, a.note) == (r.NOT_REACHED, r.CUT_OFF) and b.note == ""
    assert r.results(planned, "", "", debug + "\t\tWeiDU Timings\n")[0].note == ""
    stopped = r.results(planned, "", "", debug + "ERROR: x\nStopping installation because of error.\n")[0]
    assert (stopped.status, stopped.note) == (r.ERRORS, "")            # it failed first
    assert r.results(planned, "", "~A/A.TP2~ #0 #0 // A\n", debug)[0].status == r.OK
