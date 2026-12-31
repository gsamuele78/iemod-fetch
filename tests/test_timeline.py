"""
install-plan/timeline.log (ADR-0086): from it alone, which component, since
when, what was asked and what was answered, whatever language the mods speak.
"""
import json
import os
import re
import sys
import threading
import time

import pytest

from iemod_fetch import api, install_run, results, timeline
from iemod_fetch.install_run import Journal

FAKE = os.path.join(os.path.dirname(__file__), "data", "fake_mod_installer.py")
# @-1016, @-1019, @-1032 as a mod may translate them, and a question
SPOKEN = {
    "english": ("Installing", "SUCCESSFULLY INSTALLED", "NOT INSTALLED DUE TO ERRORS",
                "Which portraits do you want?"),
    "italian": ("Installazione di", "INSTALLATO CORRETTAMENTE", "NON INSTALLATO A CAUSA DI ERRORI",
                "Quali ritratti vuoi installare?"),
    "french": ("Installation de", "INSTALLÉ AVEC SUCCÈS", "NON INSTALLÉ À CAUSE D'ERREURS",
               "Quels portraits voulez-vous ?"),
    "german": ("Installiere", "ERFOLGREICH INSTALLIERT", "WEGEN FEHLERN NICHT INSTALLIERT",
               "Welche Porträts möchten Sie?"),
    "polish": ("Instalowanie", "ZAINSTALOWANO POMYŚLNIE", "NIE ZAINSTALOWANO Z POWODU BŁĘDÓW",
               "Które portrety chcesz zainstalować?"),
    "russian": ("Установка", "УСПЕШНО УСТАНОВЛЕНО", "НЕ УСТАНОВЛЕНО ИЗ-ЗА ОШИБОК",
                "Какие портреты вы хотите?"),
}
STAMP = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4}"


@pytest.fixture
def world(tmp_path, monkeypatch):
    game, mods, plan = tmp_path / "game", tmp_path / "Mods", tmp_path / "install-plan"
    for folder in (game, mods / "ub", mods / "one", plan):
        folder.mkdir(parents=True)
    (game / "chitin.key").write_text("")
    (tmp_path / "iemod-fetch.ini").write_text(
        f"[iemod-fetch]\nbg2ee_dir = {game}\ntarget = Mods\n[iemod-fetch-gui]\ngame = BG2EE\n",
        encoding="utf-8")
    (plan / "WeiDU.log").write_text(
        "~UB/UB.TP2~ #0 #0 // Zero: v1\n~UB/UB.TP2~ #0 #10 // Ten: v1\n"
        "~ONE/ONE.TP2~ #0 #0 // One: v1\n", encoding="utf-8")
    if os.name == "nt":
        program = tmp_path / "mod_installer.cmd"
        program.write_text(f'@"{sys.executable}" "{FAKE}" %*\r\n')
    else:
        program = tmp_path / "mod_installer"
        program.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
        program.chmod(0o755)
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8")

    class World:
        root, events = tmp_path, []
        log = plan / "timeline.log"

        def speak(self, language):
            installing, ok, errors, question = SPOKEN[language]
            monkeypatch.setenv("FAKE_WORDS", json.dumps(
                {"installing": installing, "ok": ok, "errors": errors}))
            for mod in ("ub", "one"):
                (mods / mod / "setup.tra").write_text(
                    f"@-1016 = ~{installing}~\n@-1019 = ~{ok}~\n@-1032 = ~{errors}~\n",
                    encoding="utf-8")
            return question

        def hush(self, component, seen=lambda _line: True):
            """That component is silent until the program has looked at a
            silence and `seen` says so of its timeline: in a time of its own, a
            reader held up meanwhile finds the next line and no silence. Any
            silence, one before it too, unless `seen` asks which."""
            until, real = tmp_path / "seen", timeline.Timeline.silent
            monkeypatch.setenv("FAKE_HUSH", component)
            monkeypatch.setenv("FAKE_HUSH_UNTIL", str(until))

            def silent(line, seconds):
                real(line, seconds)
                if seen(line):
                    until.touch()
            monkeypatch.setattr(timeline.Timeline, "silent", silent)

        def install(self, ask=lambda _q, _b: None, **extra):
            return api.start_install(str(plan), {"BG2EE": str(game)}, str(mods), str(program),
                                     str(program), ask=ask, on_event=self.events.append,
                                     quiet_s=0.3, **extra)

        def install_eet(self, bgee, **extra):
            return api.start_install(str(plan), {"BGEE": str(bgee), "EET": str(game)}, str(mods),
                                     str(program), str(program), ask=lambda _q, _b: None,
                                     on_event=self.events.append, quiet_s=0.3, **extra)

        def lines(self):
            return self.log.read_text(encoding="utf-8").splitlines()

        def report(self):
            import zipfile
            out = tmp_path / "report.zip"
            api.write_diagnostics(str(out), str(tmp_path))
            with zipfile.ZipFile(out) as archive:
                return {name: archive.read(name).decode() for name in archive.namelist()}
    return World()


def told(lines, kind):
    """What the lines of this kind say, without their time."""
    return [m[1].strip() for line in lines
            if (m := re.match(rf"{STAMP}  {kind}\s+(.*)$", line))]


@pytest.mark.parametrize("language", sorted(SPOKEN))
def test_each_component_has_its_time_and_outcome_in_every_language(world, monkeypatch, language):
    question = world.speak(language)
    monkeypatch.setenv("FAKE_FAIL", "one.tp2#0")
    monkeypatch.setenv("FAKE_QUESTIONS", json.dumps({"ub.tp2#10": [question]}))
    world.install(ask=lambda _q, _b: "2").run()
    lines = world.lines()
    assert re.fullmatch(rf"=== Install started {STAMP}; 3 component\(s\) planned", lines[0])
    assert told(lines, "start") == ["ub.tp2 #0 (Zero), 1 of 3", "ub.tp2 #10 (Ten), 2 of 3",
                                    "one.tp2 #0 (One), 3 of 3"]
    done = told(lines, "done")
    assert re.fullmatch(r"ub.tp2 #0 \(Zero\): installed, after \d+ s", done[0])
    assert re.fullmatch(r"ub.tp2 #10 \(Ten\): installed, after \d+ s", done[1])
    failed, = told(lines, "FAILED")
    assert failed.startswith("one.tp2 #0 (One): not installed (errors), after")
    assert failed.endswith("ERROR: error loading [fail/missing.file]")
    assert told(lines, "question") == [f"ub.tp2 #10 (Ten) asks, waiting for the player: {question}"]
    answered, = told(lines, "answer")
    assert re.fullmatch(r"'2', from the player, after \d+ s", answered)
    assert re.fullmatch(rf"=== Ended {STAMP}, exit status 1, after \S+: 2 installed, "
                        r"1 not (installed \(errors\)|reached)", lines[-2])   # the fake has no WSETUP.DEBUG
    assert "stopped at one.tp2 #0 (One)" in lines[-1] and "missing.file" in lines[-1]


def test_a_recorded_answer_says_where_it_comes_from(world, monkeypatch):
    question = world.speak("english")
    log = world.root / "install-plan" / "WeiDU.log"
    log.write_text(log.read_text().replace("Ten: v1", "Ten: v1 // @wlb-inputs: 7"))
    monkeypatch.setenv("FAKE_QUESTIONS", json.dumps({"ub.tp2#10": [question]}))
    world.install().run()
    assert told(world.lines(), "question") == [f"ub.tp2 #10 (Ten) asks: {question}"]
    assert told(world.lines(), "answer") == ["'7', recorded in the plan"]


def test_what_is_going_on_is_written_before_it_ends(world, monkeypatch):
    """A program killed leaves the file as it was: read it while the
    question waits, as a restarted program would."""
    question = world.speak("english")
    monkeypatch.setenv("FAKE_QUESTIONS", json.dumps({"ub.tp2#10": [question]}))
    seen = {}

    def ask(_question, _batch):
        seen["lines"], seen["zip"] = world.lines(), world.report()
        return
    world.install(ask=ask).run()
    assert told(seen["lines"], "question") and not told(seen["lines"], "answer")
    first = seen["zip"]["report.md"].split("# iemod-fetch diagnostic report")[1].strip()
    sentence = first.splitlines()[0]
    assert re.match(rf"\*\*The record stops while ub.tp2 #10 \(Ten\) was being installed, since {STAMP}",
                    sentence), sentence
    assert f"waiting for the player's answer to: {question}" in sentence
    assert "plan/timeline.log" in seen["zip"]
    assert told(world.lines(), "question")[-1].startswith("ub.tp2 #10")
    assert "cancelled" in world.lines()[-2] and "waiting" in world.lines()[-1]
    assert "**It was cancelled" in world.report()["report.md"]


def test_a_silence_is_said_a_few_times_and_not_more(tmp_path):
    now = [1_800_000_000.0]
    journal = Journal(str(tmp_path), clock=lambda: now[0])
    journal.start([(("a.tp2", 0), "A")])
    journal.batch((("a.tp2", 0),))
    journal.timeline.output("Working\x1b[31m for\u202e long " + "x" * 400)
    for second in range(8 * 3600):
        journal.timeline.silent(float(second))
    journal.timeline.output("and on it goes")
    journal.end("ended", returncode=0)
    lines = (tmp_path / "timeline.log").read_text(encoding="utf-8").splitlines()
    quiet = told(lines, "quiet")
    assert [re.search(r"no output for (.*?);", q)[1] for q in quiet[:4]] == [
        "1 min", "5 min", "10 min", "20 min"]
    assert len(quiet) == 49
    assert quiet[0].startswith("a.tp2 #0 (A): still at work or stuck, no output for 1 min; "
                               "the last line: Working [31m for long...")
    assert all(len(line) < 400 and line.isprintable() for line in lines)
    assert told(lines, "output") == ["again after 7 h 59 min"]


def test_a_real_silence_is_in_the_file(world, monkeypatch):
    world.speak("english")
    world.hush("ub.tp2#10", seen=lambda line: line._quiet and line._current == ("ub.tp2", 10))
    monkeypatch.setattr(timeline, "SAID_AT", (0.5, 1.0))
    world.install().run()
    # a slow start is a silence too, said before of mod_installer
    first = next(q for q in told(world.lines(), "quiet") if not q.startswith("mod_installer"))
    assert first.startswith("ub.tp2 #10 (Ten): still at work or stuck, no output for")
    assert first.endswith("the last line: Working [31m for long")


@pytest.mark.parametrize("slow_start", [False, True])
def test_a_silence_is_seen_however_late_the_reader_is(world, monkeypatch, slow_start):
    """Red on Windows once: held up at the batch while mod_installer went on, the
    reader found the next line where the silence had been, and nothing to say. And
    on a slow Mac: mod_installer took its time to start, and that was a silence too."""
    world.speak("english")
    world.hush("ub.tp2#10", seen=lambda line: line._current == ("ub.tp2", 10))
    install = world.install()
    if slow_start:
        install.journal.timeline.silent(0.2)            # looked at before any component
    started = install._game_started

    def late(batch):
        end = time.monotonic() + 20
        while batch[0] == ("ub.tp2", 0) and time.monotonic() < end and not any(
                "for long" in (line or "") for line in list(install._lines.queue)):
            time.sleep(0.01)
        time.sleep(1.2)                 # the silence lasted 1 s, whoever looked at it
        started(batch)
    monkeypatch.setattr(install, "_game_started", late)
    monkeypatch.setattr(timeline, "SAID_AT", (0.0, 60.0))
    assert install.run().ok
    assert any("ub.tp2 #10" in line for line in told(world.lines(), "quiet"))


def test_a_resume_goes_on_in_the_same_file_and_a_new_install_does_not(world, monkeypatch):
    world.speak("english")
    monkeypatch.setenv("FAKE_FAIL", "one.tp2#0")
    world.install().run()
    before = world.lines()
    monkeypatch.delenv("FAKE_FAIL")
    world.install(resume=True).run()
    lines = world.lines()
    assert lines[:len(before)] == before
    after = [line for line in lines[len(before):] if line]
    assert re.fullmatch(rf"=== Install resumed {STAMP}; 1 component\(s\) planned", after[0])
    assert told(after, "start") == ["one.tp2 #0 (One), 1 of 1"]
    assert after[-1] == "The install ran to its end."
    (world.root / "game" / "WeiDU.log").unlink()
    world.install().run()
    assert sum(line.startswith("===") for line in world.lines()) == 2
    kept = (world.root / "install-plan" / "timeline.previous.log").read_text(encoding="utf-8")
    assert kept.splitlines() == lines


def test_a_file_that_cannot_be_written_is_said_once_and_the_install_goes_on(world, monkeypatch):
    world.speak("english")

    class Full:
        def write(self, *_text):
            raise OSError(28, "No space left on device")
        flush = close = write
    monkeypatch.setattr(timeline, "open_file", lambda _path: Full())
    outcome = world.install().run()
    assert outcome.ok
    said = [e.text for e in world.events if "timeline.log" in e.text]
    assert said == [("warning: timeline.log cannot be written (No space left on device): the "
                     "install goes on without it")]


def test_one_that_never_started_is_said(world, monkeypatch):
    world.speak("english")

    def refused(*_args, **_kwargs):
        raise OSError(8, "Exec format error")
    monkeypatch.setattr(install_run.childenv, "popen", refused)
    with pytest.raises(OSError):
        world.install().run()
    assert world.lines()[-1] == ("mod_installer did not start, and nothing was installed: "
                                 "Exec format error")
    assert "**mod_installer did not start" in world.report()["report.md"]


def test_the_report_opens_with_where_it_stopped(world, monkeypatch):
    world.speak("polish")
    monkeypatch.setenv("FAKE_FAIL", "one.tp2#0")
    world.install().run()
    found = world.report()
    sentence = found["report.md"].split("# iemod-fetch diagnostic report")[1].strip().splitlines()[0]
    assert re.fullmatch(rf"\*\*It stopped at one.tp2 #0 \(One\), {STAMP}: "
                        r"ERROR: error loading \[fail/missing.file\]\*\*", sentence), sentence
    assert "ZAINSTALOWANO" not in sentence and str(world.root) not in found["plan/timeline.log"]


def test_a_failure_nothing_explains_says_so(world, monkeypatch):
    monkeypatch.setenv("FAKE_FAIL", "one.tp2#0")                   # in no words at all
    world.install().run()
    assert "why is not known (exit status 1)" in world.lines()[-1]


def test_a_program_stopped_during_a_long_work_says_since_when(world, monkeypatch):
    world.speak("english")
    monkeypatch.setenv("FAKE_HUSH", "ub.tp2#10")
    monkeypatch.setenv("FAKE_PAUSE", "30")                    # until it is cancelled
    install, seen = world.install(), {}
    thread = threading.Thread(target=install.run)
    thread.start()
    end = time.monotonic() + 20
    output = world.root / "install-plan" / "output.log"
    while "for long" not in (output.read_text("utf-8") if output.exists() else ""):
        assert time.monotonic() < end
        time.sleep(0.05)
    seen = world.report()                                     # what is on the disk now
    install.cancel()
    thread.join(20)
    sentence = seen["report.md"].split("# iemod-fetch diagnostic report")[1].strip().splitlines()[0]
    assert re.search(rf"was being installed, since {STAMP}; the last output came {STAMP}: "
                     r"Working \[31m for long", sentence), sentence
    assert "Why is not known" in sentence


# ------------------------------------------------ the timeline alone, word by word
A, B, C = ("a.tp2", 0), ("b.tp2", 1), ("c.tp2", 2)


class Alone:
    """A timeline with a clock moved by hand and a game that lists `listed`."""

    def __init__(self, folder, *planned):
        self.now, self.path = 1_800_000_000.0, folder / "timeline.log"
        self.line = timeline.Timeline(str(folder), lambda: self.now)
        self.listed, self.asked_of = {}, []
        self.line.in_game = self._in_game
        self.line.begin([(key, "") for key in planned])

    def _in_game(self, key, nth):
        self.asked_of.append((key, nth))
        return self.listed.get(key)

    def says(self, *texts, after=0):
        for text in texts:
            self.line.output(text)
        self.now += after

    def end(self, state="ended", **run):
        self.line.end({"state": state, "returncode": 0, **run}, [])
        return self.path.read_text(encoding="utf-8").splitlines()


def facts(lines):
    return [m[1] for line in lines if (m := re.match(rf"{STAMP}  (?!start)(\w.*)$", line))]


def test_the_games_log_has_the_last_word_when_weidus_is_not_understood(tmp_path):
    one = Alone(tmp_path, A, B, C)
    one.listed = {A: True, B: False}                   # C: not known
    for key in (A, B, C):
        one.line.batch((key,))
        one.says("Instalando ago", "algo termino", after=5)
    assert facts(one.end()) == ["done      a.tp2 #0: installed, after 5 s",
                                "FAILED    b.tp2 #1: not installed, after 5 s",
                                "end       c.tp2 #2, after 5 s"]


def test_an_error_said_and_a_log_that_lists_it_all_the_same(tmp_path):
    one = Alone(tmp_path, A, B)
    one.listed = {A: True, B: False}
    one.line.batch((A,))
    one.says("ERROR: a file a mod does without")
    one.line.batch((B,))
    one.says("ERROR: the one that stops it")
    said = facts(one.end())
    assert said[0] == "done      a.tp2 #0: installed, after 0 s"
    assert said[1] == ("FAILED    b.tp2 #1: not installed (errors), after 0 s: "
                       "ERROR: the one that stops it")


def test_several_in_one_run_of_weidu_are_told_apart_and_settled_at_its_end(tmp_path):
    one = Alone(tmp_path, A, B, C)
    one.listed = {A: True, B: True, C: True}
    one.line.batch((A, B, C))
    one.says("Installing [first]", "words not known", after=3)
    one.says("Installing [second]", "SUCCESSFULLY INSTALLED      second", after=2)
    lines = one.end()                                  # C went in without a word
    assert facts(lines) == ["end       a.tp2 #0, after 3 s",
                            "done      b.tp2 #1: installed, after 2 s",
                            "done      a.tp2 #0: installed", "done      c.tp2 #2: installed"]
    assert told(lines, "start") == ["a.tp2 #0, 1 of 3", "b.tp2 #1, 2 of 3"]
    assert one.asked_of[-1] == (C, 3)                  # in the game C goes into


def test_one_weidu_skips_is_not_a_failure(tmp_path):
    one = Alone(tmp_path, A)
    one.listed = {A: False}
    one.line.batch((A,))
    one.says("SKIPPING: [first]")
    assert facts(one.end()) == ["skipped   a.tp2 #0: skipped, after 0 s"]


@pytest.mark.parametrize("listed, said", [
    (False, "cut off   a.tp2 #0, after 7 s"), (True, "done      a.tp2 #0: installed, after 7 s")])
def test_a_cancel_says_what_it_cut(tmp_path, listed, said):
    one = Alone(tmp_path, A)
    one.listed = {A: listed}
    one.line.batch((A,))
    one.says("Installing [first]", after=7)
    assert facts(one.end("cancelled by the player")) == [said]


def test_a_question_answered_is_no_longer_going_on(tmp_path):
    one = Alone(tmp_path, A)
    one.line.batch((A,))
    one.line.asked(lambda: ("How many?", None), player=True)
    assert one.line.now["question"] == "How many?"
    one.now += 61
    one.line.answered("2", "player")
    assert set(one.line.now) == {"component", "since"}
    one.line.asked(lambda: ("Enter?", None), player=True)
    one.line.answered(None, "")
    assert facts(one.end())[1::2] == ["answer    '2', from the player, after 1 min",
                                      "answer    none: it was no question, WeiDU had failed"]


def test_each_silence_is_counted_from_its_own_start(tmp_path):
    one = Alone(tmp_path, A)
    one.line.batch((A,))
    for _ in range(2):
        one.line.silent(60)
        one.says("a word")
    assert len(told(one.end(), "quiet")) == 2


def test_a_components_game_is_the_one_its_place_is_in(tmp_path):
    from types import SimpleNamespace
    logs = []
    for name, text in (("one", "~A/A.TP2~ #0 #0 // x\n"), ("two", "")):
        (tmp_path / name).write_text(text)
        logs.append(SimpleNamespace(planned=[A], log=str(tmp_path / name)))
    run = SimpleNamespace(_phases=logs)
    assert [install_run.InstallRun._in_game(run, A, n) for n in (1, 2, 3)] == [True, False, None]


@pytest.mark.parametrize("name", ["begin", "batch", "output", "silent", "asked", "answered", "end"])
def test_a_fault_of_the_timeline_does_not_stop_an_install(world, monkeypatch, name):
    """Not only a full disk: whatever it is."""
    question = world.speak("english")
    monkeypatch.setenv("FAKE_QUESTIONS", json.dumps({"ub.tp2#10": [question]}))
    monkeypatch.setattr(timeline, "SAID_AT", (0.0, 0.1))
    if name == "silent":
        world.hush("ub.tp2#10")
    broken = {"begin": "_open", "batch": "_start_next", "output": "words", "silent": "_put",
              "asked": "label", "answered": "_put", "end": "_close_batch"}[name]

    def fault(*_args, **_kwargs):
        raise KeyError("a mistake of ours")
    real = getattr(timeline.Timeline, name)

    def with_fault(self, *args, **kwargs):
        if broken == "words":
            self.words = None
        else:
            setattr(self, broken, fault)
        return real(self, *args, **kwargs)
    monkeypatch.setattr(timeline.Timeline, name, with_fault)
    assert world.install(ask=lambda _q, _b: "2").run().ok
    said = [e.text for e in world.events if "timeline.log cannot" in e.text]
    assert len(said) == 1 and "the install goes on" in said[0]
    if name not in ("begin", "silent", "answered"):          # there the file is what fails
        assert world.lines()[-1].startswith("!!! This file stops here")
    run = json.loads((world.root / "install-plan" / "run.json").read_text(encoding="utf-8"))
    assert run["state"] == "ended" and not run.get("now")


# -------------------------------------------------- the independent review of #215
OK_, ERR, NOT = results.OK, results.ERRORS, results.NOT_REACHED


def ended(one, *found, returncode=1):
    from iemod_fetch.results import Result
    got = [Result(key, "", status, errors=list(errors)) for key, status, *errors in found]
    ended = one.line.end({"state": "ended", "returncode": returncode, "ended": one.now}, got)
    return ended["stopped_at"], one.path.read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("last", [ERR, NOT])        # WeiDU's debug file read, or not
def test_the_last_sentence_blames_the_one_that_failed(tmp_path, last):
    """One passed over without a word, one in, and the third fails."""
    one = Alone(tmp_path, A, B, C)
    one.listed = {A: False, B: True, C: False}
    for key in (A, B, C):
        one.line.batch((key,))
        if key == C:
            one.says("ERROR: real, of C")
    stopped, lines = ended(one, (A, NOT), (B, OK_), (C, last))
    assert stopped == {"component": "c.tp2 #2", "why": "ERROR: real, of C"}
    assert "It stopped at c.tp2 #2" in lines[-1]


def test_what_was_begun_last_is_where_it_stopped_not_one_passed_over_before(tmp_path):
    """No WSETUP.DEBUG to read: neither has an outcome."""
    one = Alone(tmp_path, A, B, C)
    for key in (A, B, C):
        one.line.batch((key,))
    assert ended(one, (A, OK_), (B, NOT), (C, NOT))[0]["component"] == "c.tp2 #2"


def test_of_two_that_failed_the_last_is_where_it_stopped(tmp_path):
    """The install went on after the first."""
    one = Alone(tmp_path, A, B, C)
    for key in (A, B):
        one.line.batch((key,))
    assert ended(one, (A, ERR, "ERROR: a"), (B, ERR, "ERROR: b"), (C, NOT))[0] == {
        "component": "b.tp2 #1", "why": "ERROR: b"}
    (tmp_path / "timeline.log").unlink()
    other = Alone(tmp_path, A, B, C)              # one WeiDU for all: the last went in
    for key in (A, B, C):
        other.line.batch((key,))
    assert ended(other, (A, ERR, "ERROR: a"), (B, ERR, "ERROR: b"), (C, OK_))[0]["why"] == "ERROR: b"


def test_a_last_word_is_not_put_down_to_the_next_component(tmp_path):
    one = Alone(tmp_path, A, B)
    one.line.batch((A,))
    one.says("WARNING: mod a/a.tp2 does not have a component 1")
    one.line.batch((B,))
    assert ended(one, (A, NOT), (B, NOT))[0] == {"component": "b.tp2 #1", "why": ""}


def test_a_stop_between_two_components_is_at_the_one_to_come(tmp_path):
    one = Alone(tmp_path, A, B, C)
    for key in (A, B):
        one.line.batch((key,))
    assert ended(one, (A, NOT), (B, OK_), (C, NOT))[0]["component"] == "c.tp2 #2"


def test_a_mod_installer_that_ends_before_any_weidu_stopped_at_no_component(tmp_path):
    lines = ended(Alone(tmp_path, A, B), (A, NOT), (B, NOT), returncode=2)[1]
    assert "It stopped at the start, before any component" in lines[-1]
    assert lines[-1].endswith("why is not known (exit status 2)")


def test_an_error_is_never_put_down_to_another_component(tmp_path):
    one = Alone(tmp_path, A, B)
    one.line.batch((A,))
    one.says("ERROR: of A, caught")
    assert ended(one, (A, OK_), (B, ERR))[0] == {"component": "b.tp2 #1", "why": ""}


def test_an_install_that_ended_well_did_not_stop(tmp_path):
    one = Alone(tmp_path, A, B)
    one.line.batch((A,))
    stopped, lines = ended(one, (A, NOT), (B, OK_), returncode=0)
    assert stopped is None
    assert lines[-1] == "The install ran to its end, but 1 planned component(s) are not in: first a.tp2 #0"


def test_the_cause_is_the_fatal_error_not_one_the_mod_caught(tmp_path):
    one = Alone(tmp_path, A)
    one.line.batch((A,))
    one.says("ERROR: [x.itm] is not there", *(f"ERROR: also {n}" for n in range(5)),
             "ERROR: No space left on device")
    stopped, lines = ended(one, (A, NOT))
    assert "No space left on device" in stopped["why"] and "x.itm" not in stopped["why"]
    ended_, = told(lines, "end")                       # the game's log is not known
    assert "No space left on device" in ended_ and "No space left on device" in lines[-1]


def test_a_cancel_keeps_the_error_that_came_before_it(tmp_path):
    one = Alone(tmp_path, A)
    one.listed = {A: False}
    one.line.batch((A,))
    one.says("ERROR: the reason")
    assert facts(one.end("cancelled by the player")) == ["cut off   a.tp2 #0, after 0 s: ERROR: the reason"]


def test_a_component_with_warnings_does_not_look_clean(tmp_path):
    one = Alone(tmp_path, A)
    one.listed = {A: True}
    one.line.batch((A,))
    one.says("Installing [first]", "INSTALLED WITH WARNINGS     first")
    assert facts(one.end()) == ["done      a.tp2 #0: installed with warnings, after 0 s"]


def test_what_a_run_of_weidu_never_got_to_is_not_said_to_be_in(tmp_path):
    one = Alone(tmp_path, A, B, C)
    one.listed = {A: False, B: False}                     # C: the log cannot be read
    one.line.batch((A, B, C))
    one.says("Installing [first]", "ERROR: x")
    assert not told(one.end(), "done")


def test_a_clock_put_back_gives_no_negative_time():
    assert timeline.lasted(-7200) == "0 s" and timeline.lasted(3700) == "1 h 1 min"


@pytest.mark.parametrize("text", [
    "cannot open {pad}/home/Zaphod Beeblebrox/games/EET/override/x.itm for writing",
    "cannot open {pad}[C:\\Users\\Zaphod Beeblebrox\\games\\x.itm] for writing",
    "copy of a/b.itm {pad}to ~D:/Zaphod Beeblebrox/x~", "said {pad} by Zaphod"])
def test_what_is_cut_leaves_no_half_of_a_path_or_a_name(text):
    """A piece of it is no longer known by what cleans the diagnostic zip."""
    for pad in range(150, 260):
        said = timeline.plain(text.format(pad="x" * (pad % 2) + "x " * (pad // 2)))
        assert len(said) <= timeline.LONGEST
        assert not re.search(r"Z(?!aphod( Beeblebrox\b|$))\w*|(home|Users|D:)\W*(\.\.\.|$)", said), said


def test_a_question_taken_back_is_said_so(world, monkeypatch):
    """WeiDU had failed: what was asked was no question."""
    opened = world.root / "asked"                       # the failure waits for it
    monkeypatch.setenv("FAKE_BEFORE_FAIL", "ub.tp2#10")
    monkeypatch.setenv("FAKE_FAIL_WHEN", str(opened))

    def ask(_question, _batch):
        opened.write_text("")
        deadline = time.monotonic() + 10
        while not install.failed_meanwhile() and time.monotonic() < deadline:
            time.sleep(0.05)
    install = world.install(ask=ask)
    install.run()
    assert "none: it was no question, WeiDU had failed" in told(world.lines(), "answer")


def test_the_words_weidu_says_and_its_log_does_not_bear_out(world, monkeypatch):
    """The install wired to the game's own log: the last word is the log's."""
    world.speak("english")
    monkeypatch.setattr(install_run.verdicts.Words, "step", lambda _self, _text: None)
    world.install().run()
    assert [d.split(",")[0] for d in told(world.lines(), "done")] == [
        "ub.tp2 #0 (Zero): installed", "ub.tp2 #10 (Ten): installed", "one.tp2 #0 (One): installed"]


def test_a_log_that_cannot_be_read_is_not_a_no(tmp_path):
    from types import SimpleNamespace
    run = SimpleNamespace(_phases=[SimpleNamespace(planned=[A], log=str(tmp_path / "gone"))])
    assert install_run.InstallRun._in_game(run, A, 1) is None
    one = Alone(tmp_path, A)
    one.line.in_game = lambda key, nth: install_run.InstallRun._in_game(run, key, nth)
    one.line.batch((A,))
    one.says("SUCCESSFULLY INSTALLED      first")
    assert facts(one.end()) == ["done      a.tp2 #0: installed, after 0 s"]


def test_a_plan_two_readers_count_differently_still_installs(world, monkeypatch):
    """The names are a help; a program started and then left alone is not."""
    real = install_run._Phase.__init__

    def one_more(self, *args, **kwargs):
        real(self, *args, **kwargs)
        self.planned = [*self.planned, ("more.tp2", 1)]
    monkeypatch.setattr(install_run._Phase, "__init__", one_more)
    assert world.install().run().returncode == 0
    assert told(world.lines(), "start")[0] == "ub.tp2 #0, 1 of 4"


def test_what_is_planned_is_read_before_anything_is_started(world, monkeypatch):
    """And if it cannot be, the install starts all the same."""
    order, popen = [], install_run.childenv.popen
    monkeypatch.setattr(install_run.childenv, "popen",
                        lambda *a, **k: order.append("started") or popen(*a, **k))
    monkeypatch.setattr(install_run._Phase, "named", lambda _self: order.append("read") or 1 / 0)
    assert world.install().run().ok
    assert order == ["read", "started"]
    lines = world.lines()
    assert lines[0].endswith("; what is planned is not known")
    assert told(lines, "start")[-1] == "one.tp2 #0, 3"


@pytest.mark.parametrize("where, broken", [
    (timeline, "plain"), (results, "weidu_text"), (install_run.InstallRun, "describe")])
def test_what_is_made_ready_for_the_timeline_does_not_stop_it_either(world, monkeypatch, where, broken):
    """A question comes meanwhile: with run() ended by an error nobody would
    answer it, and Cancel would not be read."""
    question = world.speak("english")
    monkeypatch.setenv("FAKE_QUESTIONS", json.dumps({"ub.tp2#10": [question]}))
    world.hush("ub.tp2#0")                                    # and a silence, warned of
    monkeypatch.setattr(where, broken, lambda *_a, **_k: 1 / 0)
    got = []
    install = world.install(ask=lambda _q, _b: "2", silent_s=0.0)
    thread = threading.Thread(target=lambda: got.append(install.run()), daemon=True)
    thread.start()
    thread.join(30)
    if not got:
        install.cancel()
        install._process.kill()
    assert got and got[0].ok and "watchdog" in [e.kind for e in world.events]
    assert json.loads((world.root / "install-plan" / "answers.json").read_text())


def test_the_undoing_is_not_the_cause(tmp_path):
    """Measured (WeiDU 251): it prints the exception again, without the file."""
    one = Alone(tmp_path, A, B)
    undoing = ("Stopping installation because of error.",
               "ERROR Installing [C0], rolling back to previous state",
               "Will uninstall   0 files for [a/a.tp2] component 0.", "ERROR: Parsing.Parse_error",
               "NOT INSTALLED DUE TO ERRORS C0")
    one.line.batch((A,))
    one.says("ERROR: parsing [a/bad.baf]: Parsing.Parse_error", *undoing)
    one.line.batch((B,))
    one.says("ERROR Installing [C1], rolling back to previous state", 'ERROR: Failure("my words")',
             "ERROR: later")
    first, second = told(ended(one, (A, ERR), (B, ERR))[1], "(?:FAILED|end)")
    assert first.endswith("after 0 s: ERROR: parsing [a/bad.baf]: Parsing.Parse_error")
    assert second.endswith('after 0 s: ERROR: Failure("my words")')


@pytest.mark.parametrize("listed", [{A: False, B: True}, {}])        # {}: no WeiDU.log to read
def test_an_install_that_ends_well_without_a_component_says_so(tmp_path, listed):
    """Measured: a tp2 WeiDU cannot read, and mod_installer goes on and exits 0."""
    one = Alone(tmp_path, A, B, C)
    one.listed = listed
    one.line.batch((A,))
    one.says("ERROR: parsing [a/a.tp2]: Parsing.Parse_error", "FATAL ERROR: Parsing.Parse_error")
    one.line.batch((B,))
    lines = ended(one, (A, NOT), (B, OK_), (C, results.SKIPPED), returncode=0)[1]
    assert lines[-1] == ("The install ran to its end, but 1 planned component(s) are not in: first "
                         "a.tp2 #0, ERROR: parsing [a/a.tp2]: Parsing.Parse_error; "
                         "WeiDU skipped 1 more")


@pytest.mark.parametrize("line", [
    "[2026-12-30T22:19:41Z ERROR mod_installer] Failed to find mod",
    "[2026-12-30T22:19:40Z INFO  mod_installer::parser] WARNING: mod a/a.tp2 does not have a component 1"])
def test_what_mod_installer_says_last_is_a_cause_where_there_is_no_other(tmp_path, line):
    one = Alone(tmp_path, A, B)
    one.line.batch((A,))
    one.line.line(line)
    one.line.line("[2026-12-30T22:19:41Z ERROR mod_installer::runner] Dumping log: x")
    one.line.line("[2026-12-30T22:19:41Z ERROR mod_installer] Weidu command failed with exit status: 6")
    assert ended(one, (A, NOT), (B, NOT))[1][-1].endswith(": " + line.partition("] ")[2])


def test_a_success_the_log_does_not_list_is_not_blamed_for_a_later_stop(tmp_path):
    from iemod_fetch.results import Result
    one = Alone(tmp_path, A, B, C)
    unlisted = Result(A, "", ERR, "the debug file says it went in, but WeiDU.log does not list it")
    for found, begun in (([unlisted, Result(B, "", NOT), Result(C, "", NOT)], 2),
                         ([unlisted, Result(B, "", NOT)], 1),
                         ([unlisted, Result(B, "", OK_)], 2)):
        blamed = timeline._stopped_at(found, begun).key
        assert blamed == (B if begun == 2 and len(found) == 3 else A)
    assert timeline._stopped_at([unlisted, Result(B, "", OK_), Result(C, "", NOT)], 2).key == C
    one.listed = {A: False}
    one.line.batch((A,))
    one.says("Installing [first]", "SUCCESSFULLY INSTALLED      first")
    assert facts(one.end()) == ["FAILED    a.tp2 #0: not installed, after 0 s"]


def test_batches_not_understood_are_not_a_stop_before_any(tmp_path):
    """mod_installer's lines read by nobody; the results still say."""
    one = Alone(tmp_path, A, B)
    assert ended(one, (A, OK_), (B, NOT))[0]["component"] == "b.tp2 #1"
    other = Alone(tmp_path, A, B)
    other.line.line("[2026-12-30T22:19:40Z INFO  mod_installer::parser] Installing [x] [1]")
    assert ended(other, (A, NOT), (B, NOT))[0]["component"] == "a.tp2 #0"


def test_eets_two_games_are_one_story(world, monkeypatch):
    """BG:EE's part, then EET's: a component of the second is looked for in
    the second game's log, though the first has one of the same name."""
    world.speak("italian")
    monkeypatch.setattr(install_run.verdicts.Words, "step", lambda _self, _text: None)
    plan, bgee = world.root / "install-plan", world.root / "bgee"
    bgee.mkdir()
    (bgee / "chitin.key").write_text("")
    (plan / "WeiDU-BGEE.log").write_text("~UB/UB.TP2~ #0 #0 // Zero: v1\n")
    (plan / "WeiDU.log").write_text("~UB/UB.TP2~ #0 #0 // Zero: v1\n~ONE/ONE.TP2~ #0 #0 // One: v1\n")
    monkeypatch.setenv("FAKE_FAIL", "one.tp2#0")
    outcome = world.install_eet(bgee).run()
    lines = world.lines()
    assert not outcome.ok
    assert told(lines, "start") == ["ub.tp2 #0 (Zero), 1 of 3", "ub.tp2 #0 (Zero), 2 of 3",
                                    "one.tp2 #0 (One), 3 of 3"]
    assert len(told(lines, "done")) == 2 and "one.tp2 #0" in told(lines, "FAILED")[0]
    assert "It stopped at one.tp2 #0 (One)" in lines[-1]


# ------------------------------------------- the follow-ups of the third review
def test_a_word_of_a_language_nobody_plays_in_does_not_hide_the_cause(tmp_path):
    """Every .tra of every mod is read: Item Randomizer's Hindi has `["` for
    WeiDU's "ERROR Installing [", a Chinese one the word for "Installing"."""
    one = Alone(tmp_path, A)
    one.line.words = results.Words().with_tra([
        '@-1017= "["', "@-1016 = ~\u5b89\u88c5~\n@-1017 = ~\u5b89\u88c5 [~"])
    assert "[" not in one.line.words.failing
    one.line.batch((A,))
    one.says("[weidu] WeiDU version 25100", "\u5b89\u88c5 [first] [1]", "ERROR: caught by the mod",
             "ERROR: No space left on device", "ERROR Installing [first], rolling back",
             "ERROR: End_of_file")
    assert ended(one, (A, NOT))[0]["why"].endswith("/ ERROR: No space left on device")


def test_the_same_words_do_not_hide_it_in_the_outcomes_either():
    words = results.Words().with_tra(['@-1017= "["', "@-1016 = ~\u5b89\u88c5~\n@-1017 = ~\u5b89\u88c5 [~"])
    debug = ("WeiDU v 25100 Log\n\n weidu a.tp2 --force-install-list 0 --x\n"
             "\u5b89\u88c5 [first] [1]\n[a.itm] loaded, 1 bytes\nERROR: No space left on device\n"
             "Stopping installation because of error.\nERROR Installing [first], rolling back\n"
             "ERROR: End_of_file\n")
    found, = results.results([A], "", "", debug, words)
    assert found.status == ERR and found.errors == ["ERROR: No space left on device"]
    line = "[2026-12-30T22:19:40Z INFO  mod_installer::parser] "
    assert words.goes_on(f"{line}\u5b89\u88c5 [second] [1]") and words.goes_on(f"{line}[a.itm] loaded")


@pytest.mark.parametrize("last, said", [
    (NOT, "but 1 planned component(s) are not in: first c.tp2 #2; WeiDU skipped 2 more"),
    (OK_, "but WeiDU skipped 2 planned component(s): first a.tp2 #0, not for this game")])
def test_one_weidu_passed_over_is_not_named_before_one_that_failed(tmp_path, last, said):
    from iemod_fetch.results import Result
    one = Alone(tmp_path, A, B, C)
    skipped = results.SKIPPED
    one.line.end({"state": "ended", "returncode": 0}, [
        Result(A, "", skipped, "not for this game"), Result(B, "", skipped), Result(C, "", last)])
    assert one.path.read_text(encoding="utf-8").splitlines()[-1] == f"The install ran to its end, {said}"


def test_one_passed_over_is_not_given_another_ones_error(tmp_path):
    """mod_installer looks for the next mod before anything of it begins."""
    one = Alone(tmp_path, A, B)
    one.line.batch((A,))
    one.says("SKIPPING: [first]")
    one.line.line("[2026-12-30T22:19:41Z ERROR mod_installer] Failed to find mod")
    stopped, lines = ended(one, (A, results.SKIPPED), (B, NOT))
    assert told(lines, "skipped") == ["a.tp2 #0: skipped, after 0 s"]
    assert stopped == {"component": "b.tp2 #1", "why": "Failed to find mod"}


def test_one_nobody_planned_does_not_move_where_it_stopped(tmp_path):
    from iemod_fetch.results import Result
    one = Alone(tmp_path, A, B)
    one.line.batch((A,))
    found = [Result(A, "", OK_), Result(B, "", NOT), Result(C, "", OK_, results.UNPLANNED)]
    end = one.line.end({"state": "ended", "returncode": 1}, found)
    assert end["stopped_at"]["component"] == "b.tp2 #1"


def test_how_far_an_install_went_says_which_games_it_was_for(world):
    plan, games = str(world.root / "install-plan"), {"BG2EE": str(world.root / "game")}
    record = world.root / "install-plan" / "run.json"
    assert api.install_progress(plan, games)["ran_in"] == []
    phase, = api.install_progress(plan, games)["phases"]
    assert phase["next"] and phase["copy"] == ""                # not copied there yet
    (world.root / "game" / "UB").mkdir()
    assert api.install_progress(plan, games)["phases"][0]["copy"] and os.path.samefile(
        api.install_progress(plan, games)["phases"][0]["copy"], world.root / "game" / "UB")
    (world.root / "game" / "UB").rmdir()
    (world.root / "game" / "UB").write_text("a file, no mod's folder")
    assert api.install_progress(plan, games)["phases"][0]["copy"] == ""
    (world.root / "game" / "UB").unlink()
    world.install().run()
    assert api.install_progress(plan, games)["ran_in"] == [str(world.root / "game")]
    for damaged in ("{", "[]", "{}", '{"games": 3}', '{"games": [3]}', '{"games": [{}]}', '{"folders": 3}'):
        record.write_text(damaged)
        assert api.install_progress(plan, games)["ran_in"] == []


def test_after_a_resume_the_first_game_is_still_one_it_was_for(world, monkeypatch):
    """EET's part alone is resumed, and BG:EE's backup is from before it too."""
    plan, bgee = world.root / "install-plan", world.root / "bgee"
    bgee.mkdir()
    (bgee / "chitin.key").write_text("")
    (plan / "WeiDU-BGEE.log").write_text("~UB/UB.TP2~ #0 #0 // Zero: v1\n")
    (plan / "WeiDU.log").write_text("~UB/UB.TP2~ #0 #10 // Ten: v1\n~ONE/ONE.TP2~ #0 #0 // One: v1\n")
    monkeypatch.setenv("FAKE_FAIL", "one.tp2#0")
    assert not world.install_eet(bgee).run().ok
    monkeypatch.delenv("FAKE_FAIL")
    assert world.install_eet(bgee, resume=True).run().ok
    run = json.loads((plan / "run.json").read_text(encoding="utf-8"))
    assert run["resumed"] and len(run["games"]) == 1
    games = {"BGEE": str(bgee), "EET": str(world.root / "game")}
    assert api.install_progress(str(plan), games)["ran_in"] == list(games.values())


def test_the_outcome_says_where_it_stopped_as_the_record_does(world, monkeypatch):
    world.speak("english")
    monkeypatch.setenv("FAKE_FAIL", "ub.tp2#10")
    outcome = world.install().run()
    record = json.loads((world.root / "install-plan" / "run.json").read_text(encoding="utf-8"))
    assert outcome.stopped.key == ("ub.tp2", 10) and outcome.stopped in outcome.results
    assert record["stopped_at"] == {"component": "ub.tp2 #10 (Ten)", "why": outcome.why}
    monkeypatch.setattr(timeline.Timeline, "_close_batch", lambda *_a, **_k: 1 / 0)    # a fault of its
    (world.root / "game" / "WeiDU.log").unlink()
    assert world.install().run().stopped is None


def test_a_weidu_ended_from_outside_gives_its_signal(tmp_path):
    one = Alone(tmp_path, A)
    one.line.batch((A,))
    one.line.line("[2026-12-31T01:20:43Z ERROR mod_installer] Weidu command failed with exit "
                  "status: signal: 9 (SIGKILL)")
    assert ended(one, (A, NOT))[0]["why"].endswith("signal: 9 (SIGKILL)")


def test_a_name_with_a_colon_is_whole_and_only_a_version_is_cut():
    """The trial of 4.6.0: "mock: a quest put back" was "mock"."""
    text = "".join(f"~A/A.TP2~ #0 #{n} // {said}\n" for n, said in enumerate((
        "Mages: smarter ones", "Mages: smarter ones: v35.21", "Zero: v1", "Plain",
        "Asks: one thing // @wlb-inputs: 42", "Margarita for BG: EE")))
    from types import SimpleNamespace
    phase = SimpleNamespace(plan_text=text, planned=[("a.tp2", n) for n in range(6)])
    assert [name for _key, name in install_run._Phase.named(phase)] == [
        "Mages: smarter ones", "Mages: smarter ones", "Zero", "Plain", "Asks: one thing",
        "Margarita for BG: EE"]


@pytest.mark.parametrize("went_in", [True, False])
def test_a_cancel_between_two_components_is_not_during_the_one_that_went_in(tmp_path, went_in):
    one = Alone(tmp_path, A, B)
    one.line.batch((A,))
    one.listed = {A: went_in}
    run = {"state": "cancelled", "returncode": -15, "ended": one.now, "now": one.line.now}
    one.line.changed = lambda: run.update(now=one.line.now)         # as the journal keeps it
    one.line.end(run, [])
    last = one.path.read_text(encoding="utf-8").splitlines()[-1]
    assert last.startswith("It was cancelled")
    assert ("while a.tp2 #0 was being installed" in last) is not went_in
    assert bool(run["now"]) is not went_in
