"""
Phase 5, installation, driven like a player drives it (GUI-AUDIT M4 item 22c,
ADR-0045, ADR-0046): the programs found or not - said in their own words -
WeiDU downloaded only after a confirmation naming its licence, a backup of
each game folder first, then the install: the real api.start_install over a
stand-in mod_installer (tests/data/fake_mod_installer.py), its output shown,
its question asked on the page, Cancel honoured.
"""
import json
import os
import sys
import threading
import time

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from test_gamedir import TLK  # noqa: E402
from PySide6.QtCore import Qt, QTimer  # noqa: E402
from iemod_fetch import api  # noqa: E402
from iemod_fetch.errors import ConfigError  # noqa: E402
from iemod_fetch.toolchain import Found, Pin  # noqa: E402
from iemod_fetch_gui.pages.install import RESTORE, InstallPage, Services  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
FAKE = os.path.join(DATA, "fake_mod_installer.py")
CHOSEN = [("ub/setup-ub.tp2", 0)]
PIN = Pin("weidu", "25100", "https://github.com/WeiDUorg/weidu/releases/download/v251.00/x.zip",
          "0" * 64, "x/weidu", "0" * 64)


@pytest.fixture
def world(tmp_path):
    """A BG2:EE game, its mods, a stand-in mod_installer and the page's services."""
    return make_world(tmp_path)


def make_world(tmp_path):
    """The same, for a test that runs the wizard in a process of its own."""
    game = tmp_path / "bg2ee"
    game.mkdir()
    (game / "chitin.key").write_text("")
    mods = tmp_path / "mods"
    (mods / "ub").mkdir(parents=True)
    if os.name == "nt":
        program = tmp_path / "mod_installer.cmd"
        program.write_text(f'@"{sys.executable}" "{FAKE}" %*\r\n')
    else:
        program = tmp_path / "mod_installer"
        program.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
        program.chmod(0o755)
    state = {"backups": [], "downloads": [], "plans": [], "find": [], "weidu": True,
             "changed": [], "violations": [], "plan_lines": ["~UB/SETUP-UB.TP2~ #0 #0 // x"]}

    def find(mod_installer=None, weidu=None):
        state["find"].append((mod_installer, weidu))
        tools = {"mod_installer": Found("mod_installer", str(program), "16.0.0", "bundled")}
        tools["weidu"] = (Found("weidu", str(program), "25100", "downloaded") if state["weidu"]
                          else Found("weidu", problem="no weidu given, none on PATH"))
        return tools

    def download(tool, progress=None, cancel=None):
        state["downloads"].append(tool)
        progress(500, 1000)
        state["weidu"] = True
        return Found("weidu", str(program), "25100", "downloaded")

    def backup(folder, on_event=None, cancel=None):
        on_event({"event": "backup_started", "files": 1, "bytes": 10})
        state["backups"].insert(0, {"path": f"{folder}-backup", "created": "2026-10-24T09:00",
                                    "files": 1, "game_dir": folder})
        state["changed"] = []                    # a fresh backup: the game is as it is
        return f"{folder}-backup"

    def plan(game_name, chosen, labels, folder):
        state["plans"].append((game_name, list(chosen)))
        plan_dir = tmp_path / "install-plan"
        plan_dir.mkdir(exist_ok=True)
        (plan_dir / "WeiDU.log").write_text(
            "// Log of Currently Installed WeiDU Mods\n"
            + "".join(line + "\n" for line in state["plan_lines"]))
        return {"plan_dir": str(plan_dir), "logs": [], "languages": ["languages: en_US"],
                "violations": list(state["violations"]), "cycles": []}

    def restore_plan(backup_path, folder):
        return {"put_back": list(state["changed"]), "displace": [], "cannot_restore": [],
                "backed_up_from": folder}

    services = Services(find=find, pin=lambda tool: PIN, download=download,
                        backups=lambda folder: list(state["backups"]), backup=backup,
                        plan=plan, games=lambda project: {"BG2EE": str(game)},
                        restore_plan=restore_plan,
                        backup_mods=lambda path: {"components": state.get("holds", {}).get(path, 0),
                                                  "traces": []},
                        mods_dir=lambda project: str(mods),
                        timing={"quiet_s": 0.3, "grace_s": 1.0})
    return {"services": services, "state": state, "game": game, "tmp": tmp_path}


def page_of(qtbot, world, answers=()):
    page = InstallPage(str(world["tmp"]), world["services"])
    qtbot.addWidget(page)
    asked = []
    details = []

    def confirm(title, text, more=""):
        asked.append((title, text))
        details.append(more)
        return answers[len(asked) - 1] if len(asked) <= len(answers) else True
    page.confirm = confirm
    page.confirmed = asked
    page.details = details
    page.handed = handed(page)                  # from the start: what it hands over comes once
    page.prepare("BG2EE", CHOSEN, {})
    settled(qtbot, page)
    return page


def settled(qtbot, page):
    """The backups' check (a thread of its own) has ended."""
    qtbot.waitUntil(lambda: page._checking is None, timeout=10000)


def run_to_end(qtbot, page):
    with qtbot.waitSignal(page.finished, timeout=30000):
        page.install()


# ------------------------------------------------------------ the programs
def test_a_missing_program_is_said_in_its_own_words_and_stops_the_install(qtbot, world):
    world["state"]["weidu"] = False
    page = page_of(qtbot, world)
    assert page.tool_state["weidu"].text() == "no weidu given, none on PATH"
    assert "16.0.0 (bundled)" in page.tool_state["mod_installer"].text()
    assert not page.install_button.isEnabled()
    assert "WeiDU: no weidu given, none on PATH" in page.needs.text()
    assert not page.download_weidu.isHidden()             # offered, since it is missing


def test_weidu_is_downloaded_only_once_its_licence_and_source_were_shown(qtbot, world):
    world["state"]["weidu"] = False
    page = page_of(qtbot, world, answers=(False,))
    page.offer_weidu()                                   # the player says no
    assert world["state"]["downloads"] == []
    title, text = page.confirmed[0]
    assert title == "Download WeiDU"
    assert PIN.url in text and "GPL-2.0" in text and "github.com/WeiDUorg/weidu" in text
    with qtbot.waitSignal(page.finished, timeout=10000):
        page.offer_weidu()                               # and now yes
    assert world["state"]["downloads"] == ["weidu"]
    assert page.found["weidu"].ok and "WeiDU downloaded" in page.summary.text()


def test_a_program_chosen_by_hand_is_the_one_looked_at(qtbot, world):
    page = page_of(qtbot, world)
    assert page.download_weidu.isHidden()                 # WeiDU found: nothing to offer
    page.use("weidu", "/my/weidu")
    assert world["state"]["find"][-1] == (None, "/my/weidu")


# ------------------------------------------- the language of the game (ADR-0100)
def in_languages(world, preferred, codes=("en_US", "it_IT")):
    """The world's game with those texts; what each install was started with."""
    backed_up(world)
    for code in codes:
        (world["game"] / "lang" / code).mkdir(parents=True)
        (world["game"] / "lang" / code / "dialog.tlk").write_bytes(TLK)
    api.save_project(str(world["tmp"]), "BG2EE", None, str(world["game"]), preferred)
    started, real = [], world["services"].start

    def start(*args, **kwargs):
        install = real(*args, **kwargs)
        started.append(install.argv[install.argv.index("--language") + 1])
        return install
    world["services"].start = start
    return started


def test_the_games_texts_go_to_the_players_language_and_it_is_said(qtbot, world):
    """Until 4.5.0 the window always installed them in English: a player with the
    game in Italian saw none of the mods' texts."""
    started = in_languages(world, ["it_IT", "en_US"])
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    assert started == ["it_IT"]
    assert "The game's texts go to: Italian (it_IT). Play it in this language" in page.confirmed[0][1]
    assert "Play the game in Italian (it_IT)" in page.summary.text()
    with open(world["tmp"] / "install-plan" / "run.json", encoding="utf-8") as fh:
        assert json.load(fh)["language"] == "it_IT"


def test_a_language_the_game_has_not_is_said_before_installing(qtbot, world):
    started = in_languages(world, ["it_IT"], ("en_US",))
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    assert started == ["en_US"]
    assert "no Italian (it_IT): the mods' texts go to English (en_US)" in page.confirmed[0][1]


def test_an_install_begun_by_4_5_0_goes_on_in_english_and_says_so(qtbot, world):
    started = in_languages(world, ["it_IT"])
    world["state"]["plan_lines"].append("~UB/SETUP-UB.TP2~ #0 #1 // y")
    (world["game"] / "WeiDU.log").write_text("~UB/SETUP-UB.TP2~ #0 #0 // x\n")
    (world["game"] / "weidu.conf").write_text("lang_dir = en_us\n")
    (world["tmp"] / "install-plan").mkdir()
    (world["tmp"] / "install-plan" / "run.json").write_text(
        json.dumps({"games": [{"folder": str(world["game"])}]}))
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    assert started == ["en_US"]
    assert "begun in the game's English (en_US) texts, and goes on in them" \
        in page.confirmed[0][1]


def test_the_page_asks_of_the_plan_it_has_just_written(qtbot, world):
    """What EET imports is known only then."""
    asked, real = [], world["services"].texts
    world["services"].texts = lambda *a, **more: asked.append(more) or real(*a, **more)
    in_languages(world, ["it_IT"])
    run_to_end(qtbot, page_of(qtbot, world))
    assert asked == [{"planned": True}]


def test_nothing_is_installed_in_a_chosen_language_the_game_lost(qtbot, world):
    started = in_languages(world, ["it_IT"], ("en_US",))
    api.save_project(str(world["tmp"]), "BG2EE", None, str(world["game"]), ["it_IT"], "it_IT")
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    assert started == [] and page.confirmed == []
    assert "Not installed: the mods' texts cannot go to Italian (it_IT)" in page.summary.text()


# ------------------------------------------------------------ the backups
def test_no_backup_no_install_and_one_made_here_counts(qtbot, world):
    page = page_of(qtbot, world)
    folder = str(world["game"])
    assert "no backup yet" in page.backup_state[folder].text()
    assert not page.install_button.isEnabled()
    assert f"no backup of {folder} as it is now" in page.needs.text()
    with qtbot.waitSignal(page.finished, timeout=10000):
        page.back_up(folder)
    settled(qtbot, page)
    assert page.backed_up[folder] == f"{folder}-backup"
    assert "backed up 2026-10-24T09:00" in page.backup_state[folder].text()
    assert "the game is as it was then" in page.backup_state[folder].text()
    assert page.install_button.isEnabled() and page.needs.text() == ""


# ------------------------------------------------------------ the install
def backed_up(world):
    folder = str(world["game"])
    world["state"]["backups"].append({"path": f"{folder}-backup",
                                      "created": "2026-10-24T08:00", "files": 1,
                                      "game_dir": folder})


def test_the_install_asks_first_then_runs_and_shows_mod_installer(qtbot, world):
    backed_up(world)
    page = page_of(qtbot, world, answers=(False,))
    run_to_end(qtbot, page)                              # the player says no
    assert page.outcome is None and not page.running()
    assert "Not installed" in page.summary.text()
    assert not (world["game"] / "WeiDU.log").exists()
    title, text = page.confirmed[0]
    assert title == "Install" and str(world["game"]) in text and "-backup" in text
    settled(qtbot, page)                                 # the backups looked at again
    run_to_end(qtbot, page)
    # written from the selection each time, just before it is confirmed
    assert world["state"]["plans"] == [("BG2EE", CHOSEN)] * 2
    assert page.outcome.ok and page.is_complete()
    shown = page.output.toPlainText()
    assert "Beginning normal install process" in shown and "== setup-ub.tp2 #0" in shown
    assert "languages: en_US" in shown
    assert "Installed." in page.summary.text()
    assert "SETUP-UB.TP2" in (world["game"] / "WeiDU.log").read_text()


def test_the_diagnostic_report_is_saved_where_the_player_says(qtbot, world):
    """ADR-0073: after a run, a zip; nothing without a place to write it."""
    written = []

    def write(dest, project, error=None):
        written.append((dest, project, error))
        return {"path": dest, "files": [("report.md", 10)], "excluded": [], "note": None}
    world["services"].diagnostics = write
    world["services"].has_diagnostics = lambda _project: True
    backed_up(world)
    page = page_of(qtbot, world)
    page.choose_report_path = lambda: ""
    page.save_report()
    assert not written and not page.running()
    dest = str(world["tmp"] / "r.zip")
    page.choose_report_path = lambda: dest
    with qtbot.waitSignal(page.finished, timeout=30000):
        page.save_report()
    assert written == [(dest, str(world["tmp"]), None)]
    assert "report.md" in page.output.toPlainText() and "nothing was sent" in page.report_state.text()


def test_the_reports_path_ends_in_zip_and_the_bar_shows_while_it_is_written(
        qtbot, world, monkeypatch):
    from iemod_fetch_gui import text
    asked, answers, seen = [], ["", "/x/report", "/x/r.ZIP"], []
    monkeypatch.setattr(text.QFileDialog, "getSaveFileName",
                        lambda _parent, _title, start, _filter:
                        (asked.append(start), (answers.pop(0), ""))[1])
    release = threading.Event()

    def write(dest, project, error=None):
        release.wait(10)
        return {"path": dest, "files": [], "excluded": [], "note": None}
    world["services"].diagnostics = write
    page = page_of(qtbot, world)
    assert [page.choose_report_path() for _ in range(3)] == ["", "/x/report.zip", "/x/r.ZIP"]
    assert os.path.isabs(asked[0]) and asked[0].endswith("iemod-fetch-report.zip")
    page.choose_report_path = lambda: str(world["tmp"] / "r.zip")
    assert page.report_busy.isHidden()
    with qtbot.waitSignal(page.finished, timeout=30000):
        page.save_report()
        seen.append(page.report_busy.isHidden())
        release.set()
    assert seen == [False] and page.report_busy.isHidden()


def test_a_question_is_asked_on_the_page_and_its_answer_goes_back(qtbot, world, monkeypatch):
    backed_up(world)
    monkeypatch.setenv("FAKE_QUESTIONS", json.dumps({"setup-ub.tp2#0": ["Which portraits?"]}))
    monkeypatch.setenv("FAKE_TRANSCRIPT", str(world["tmp"] / "answers.txt"))
    page = page_of(qtbot, world)
    questions = []
    page.ask_player = lambda question: questions.append(question) or "2"
    run_to_end(qtbot, page)
    # shown whole, WeiDU's lines before it as context, as mod_installer sends it
    assert len(questions) == 1 and questions[0].endswith("Which portraits?")
    assert "Installing [SETUP-UB.TP2 component 0]" in questions[0] and page.outcome.ok
    assert (world["tmp"] / "answers.txt").read_text().split() == ["2"]
    assert "-> 2  (player)" in page.output.toPlainText()


def test_cancelling_a_question_stops_the_install_and_says_how_to_start_again(qtbot, world,
                                                                            monkeypatch):
    backed_up(world)
    monkeypatch.setenv("FAKE_QUESTIONS", json.dumps({"setup-ub.tp2#0": ["Which portraits?"]}))
    page = page_of(qtbot, world)
    page.ask_player = lambda question: None
    run_to_end(qtbot, page)
    assert page.outcome.cancelled and not page.is_complete()
    assert 'use "Restore a backup..."' in page.summary.text()


def test_cancel_while_it_runs(qtbot, world, monkeypatch):
    backed_up(world)
    monkeypatch.setenv("FAKE_SLOW", "20")
    page = page_of(qtbot, world)
    with qtbot.waitSignal(page.finished, timeout=30000):
        page.install()
        qtbot.waitUntil(lambda: "Beginning normal" in page.output.toPlainText(),
                        timeout=10000)
        assert page.running() and page.cancel_button.isEnabled()
        assert not page.install_button.isEnabled()
        page.stop()
    assert page.outcome.cancelled


def test_what_stops_it_before_it_starts_is_said(qtbot, world):
    backed_up(world)

    def refuse(*_args, **_kwargs):
        raise ConfigError("BG2EE: /x already has mods installed (WeiDU.log)")
    world["services"].start = refuse
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    assert page.summary.text() == "BG2EE: /x already has mods installed (WeiDU.log)"
    assert page.outcome is None


def test_the_window_installs_last_and_keeps_back_locked_while_it_runs(qtbot, world,
                                                                     monkeypatch):
    from iemod_fetch_gui.window import MainWindow
    backed_up(world)
    monkeypatch.setenv("FAKE_SLOW", "20")
    main = MainWindow(str(world["tmp"]), load=lambda game, project: [],
                      install=world["services"])
    qtbot.addWidget(main)
    main.install.confirm = lambda title, text: True
    main.install.prepare("BG2EE", CHOSEN, {})
    settled(qtbot, main.install)
    main.stack.setCurrentIndex(4)
    main._refresh()
    with qtbot.waitSignal(main.install.finished, timeout=30000):
        main.install.install()
        qtbot.waitUntil(lambda: not main.back.isEnabled(), timeout=5000)
        main.go_back()
        assert main.current == 4                         # Back does nothing meanwhile
        main.install.stop()
    qtbot.waitUntil(lambda: main.back.isEnabled(), timeout=5000)


def test_the_real_plan_writer_names_the_project_folder(tmp_path, monkeypatch):
    """Services' default plan writer is the api's, over the project folder."""
    from iemod_fetch_gui.pages import install
    seen = {}
    monkeypatch.setattr(api, "write_install_plan",
                        lambda *args, **kwargs: seen.update(args=args, kwargs=kwargs) or {})
    install._plan("EET", CHOSEN, {}, str(tmp_path))
    assert seen["kwargs"]["folder"] == str(tmp_path) and seen["kwargs"]["fetch_metadata"]


# ------------------------------------------------------------ review of #87
def test_the_plan_is_always_the_selection_as_it_is_now(qtbot, world):
    """(1) Entering again with another selection: that one is planned."""
    backed_up(world)
    page = page_of(qtbot, world, answers=(False,))
    other = [("ub/setup-ub.tp2", 0), ("ub/setup-ub.tp2", 10)]
    page.prepare("BG2EE", other, {})
    settled(qtbot, page)
    run_to_end(qtbot, page)
    assert world["state"]["plans"] == [("BG2EE", other)]


def test_what_the_order_breaks_is_named_and_needs_a_yes(qtbot, world):
    """(2) Order rules the plan breaks: listed (ten, then a count), and the
    install happens only on "Install anyway"."""
    backed_up(world)
    world["state"]["violations"] = [f"ub before mod{n}" for n in range(12)]
    page = page_of(qtbot, world, answers=(False,))
    run_to_end(qtbot, page)
    title, text = page.confirmed[0]
    assert title == "Install anyway"
    assert "breaks 12 rule(s)" in text and "ub before mod9" in text
    assert "ub before mod10" not in text and "and 2 more" in text
    assert page.outcome is None and not (world["game"] / "WeiDU.log").exists()


def test_a_backup_of_a_game_changed_since_does_not_count(qtbot, world):
    """(3) Restoring it would lose what changed: it is said, and it is not
    the backup the install relies on."""
    backed_up(world)
    world["state"]["changed"] = ["override/x.itm", "WeiDU.log"]
    page = page_of(qtbot, world)
    folder = str(world["game"])
    assert folder not in page.backed_up and not page.install_button.isEnabled()
    assert "changed after the backup" in page.backup_state[folder].text()
    assert "2 file(s) differ" in page.backup_state[folder].text()
    assert f"no backup of {folder} as it is now" in page.needs.text()


def test_the_backups_are_read_off_the_windows_thread(qtbot, world):
    """12 backups of a game of 40,000 files held the window for 0.4 to 0.9 s,
    each time the page was looked at again. Until they are read none counts;
    and one round's list is not shown once another was asked for."""
    backed_up(world)
    page = page_of(qtbot, world)
    assert page.ready() == [] and page.install_button.isEnabled()
    game, listed = str(world["game"]), world["services"].backups
    gates = [threading.Event(), threading.Event()]
    asked = []

    def slow(folder):
        asked.append(threading.current_thread() is threading.main_thread())
        nth = len(asked)
        gates[nth - 1].wait(20)
        return [{**found, "created": f"round {nth}"} for found in listed(folder)]
    page.services.backups = slow
    try:
        page.refresh()
        assert "reading its backups" in page.backup_state[game].text()
        assert not page.install_button.isEnabled() and "(checking...)" in page.ready()[0]
        qtbot.waitUntil(lambda: len(asked) == 1, timeout=5000)
        page.refresh()
        qtbot.waitUntil(lambda: len(asked) == 2, timeout=5000)
        gates[0].set()                                   # too late: another was asked for
        qtbot.wait(200)
        assert "reading its backups" in page.backup_state[game].text() and page._checking is not None
    finally:
        for gate in gates:
            gate.set()
    settled(qtbot, page)
    assert "backed up round 2" in page.backup_state[game].text() and page.install_button.isEnabled()
    assert asked == [False, False]


def test_a_backups_folder_that_cannot_be_read_is_said(qtbot, world):
    def unreadable(_folder):
        raise PermissionError("not yours to read")
    world["services"].backups = unreadable
    page = page_of(qtbot, world)
    assert "not yours to read" in page.backup_state[str(world["game"])].text()
    assert not page.install_button.isEnabled() and "checking" not in page.ready()[0]


def test_a_backup_of_another_folder_does_not_count(qtbot, world):
    world["state"]["backups"].append({"path": "/elsewhere-backup", "created": "x",
                                      "files": 1, "game_dir": "/another/game"})
    page = page_of(qtbot, world)
    folder = str(world["game"])
    assert folder not in page.backed_up
    assert "of another folder (/another/game)" in page.backup_state[folder].text()


def test_a_real_backup_then_a_changed_game_file_is_seen(qtbot, world, tmp_path):
    """(3) with the real backup and plan_restore: a file changed after the
    backup is found, and the backup stops counting."""
    services = world["services"]
    services.backup, services.backups = api.backup_game, api.list_backups
    services.restore_plan = api.plan_restore
    page = page_of(qtbot, world)
    folder = str(world["game"])
    with qtbot.waitSignal(page.finished, timeout=20000):
        page.back_up(folder)
    settled(qtbot, page)
    assert folder in page.backed_up
    (world["game"] / "chitin.key").write_text("changed")
    page.refresh()
    settled(qtbot, page)
    assert folder not in page.backed_up
    assert "changed after the backup" in page.backup_state[folder].text()


# ------------------------------------------------------------ resuming (item 23)
def game_lines(world):
    path = world["game"] / "WeiDU.log"
    return [line for line in path.read_text().splitlines() if line.startswith("~")] \
        if path.exists() else []


def test_a_stopped_install_resumes_with_only_what_is_left(qtbot, world, monkeypatch):
    backed_up(world)
    world["state"]["plan_lines"] = ["~UB/SETUP-UB.TP2~ #0 #0 // x",
                                    "~UB/SETUP-UB.TP2~ #0 #10 // y"]
    monkeypatch.setenv("FAKE_FAIL", "setup-ub.tp2#10")
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    assert not page.outcome.ok and "Install resumes from there" in page.summary.text()
    settled(qtbot, page)
    assert page.progress["state"] == "partial"
    assert "1 of 2 component(s) are in, next ub/setup-ub.tp2 #10" in page.resume_state.text()
    assert page.install_button.isEnabled()          # the backup from before still counts

    monkeypatch.delenv("FAKE_FAIL")
    run_to_end(qtbot, page)
    title, text = page.confirmed[-1]
    assert title == "Resume" and "1 of 2 component(s) are already in" in text
    assert page.outcome.ok
    assert [line.split("#")[-1].split()[0] for line in game_lines(world)] == ["0", "10"]
    settled(qtbot, page)
    assert page.resume_state.text() == "Every planned component is in the games."
    page.backed_up.clear()                              # the game is not as it was then
    page._buttons()
    assert page.needs.text().startswith("Before installing anything more:\n- no backup of")


def test_before_the_first_install_it_is_not_said_that_one_is_over(qtbot, world):
    page = page_of(qtbot, world)
    settled(qtbot, page)
    assert page.needs.text().startswith("Before installing:\n- no backup of")


def test_games_that_are_not_the_plans_install_are_not_installed_into(qtbot, world):
    backed_up(world)
    plan_dir = world["tmp"] / "install-plan"
    plan_dir.mkdir()
    (plan_dir / "WeiDU.log").write_text("~UB/SETUP-UB.TP2~ #0 #0 // x\n")
    (world["game"] / "WeiDU.log").write_text("~OTHER/OTHER.TP2~ #0 #0 // x\n")
    page = page_of(qtbot, world)
    assert page.progress["state"] == "mismatch" and not page.install_button.isEnabled()
    assert "not this plan's install" in page.resume_state.text() and page.needs.text() == ""
    assert '"Restore a backup..." to start again' in page.resume_state.text()


def test_while_resuming_the_backup_from_before_counts_though_the_game_changed(qtbot, world):
    backed_up(world)
    world["state"]["changed"] = ["override/ub.itm"]
    plan_dir = world["tmp"] / "install-plan"
    plan_dir.mkdir()
    (plan_dir / "WeiDU.log").write_text("~UB/SETUP-UB.TP2~ #0 #0 // x\n"
                                        "~UB/SETUP-UB.TP2~ #0 #10 // y\n")
    (world["game"] / "WeiDU.log").write_text("~UB/SETUP-UB.TP2~ #0 #0 // x\n")
    page = page_of(qtbot, world)
    folder = str(world["game"])
    assert page.progress["state"] == "partial" and folder in page.backed_up
    assert "before the install that stopped" in page.backup_state[folder].text()


def test_a_component_stopped_half_way_is_said_and_not_installed_into(qtbot, world):
    """Review of item 23: WeiDU's uninstall record of the next component is in
    the game, its log line is not - restoring the backup is the way."""
    backed_up(world)
    plan_dir = world["tmp"] / "install-plan"
    plan_dir.mkdir()
    (plan_dir / "WeiDU.log").write_text("~UB/SETUP-UB.TP2~ #0 #0 // x\n"
                                        "~UB/SETUP-UB.TP2~ #0 #10 // y\n")
    (world["game"] / "WeiDU.log").write_text("~UB/SETUP-UB.TP2~ #0 #0 // x\n")
    (world["game"] / "UB" / "backup" / "10").mkdir(parents=True)
    (world["game"] / "UB" / "backup" / "10" / "UNINSTALL.10").write_text("override/x\n")
    page = page_of(qtbot, world)
    assert page.progress["state"] == "mismatch" and not page.install_button.isEnabled()
    assert "ub/setup-ub.tp2 #10 stopped half-way" in page.resume_state.text()
    assert '"Restore a backup..." to start again' in page.resume_state.text()


def test_resuming_after_a_cancel_inside_a_component_says_so(qtbot, world):
    """A net under the uninstall-record check (review of #89): the page knows
    which components the cancelled run was in, and says so before resuming."""
    backed_up(world)
    world["state"]["plan_lines"] = ["~UB/SETUP-UB.TP2~ #0 #0 // x",
                                    "~UB/SETUP-UB.TP2~ #0 #10 // y"]
    (world["game"] / "WeiDU.log").write_text("~UB/SETUP-UB.TP2~ #0 #0 // x\n")
    page = page_of(qtbot, world, answers=(False,))
    page.cancelled_in = "setup-ub.tp2 #10"
    run_to_end(qtbot, page)
    title, text = page.confirmed[-1]
    assert title == "Resume"
    assert "cancelled while it installed setup-ub.tp2 #10" in text
    assert '"Restore a backup..." is the safe way' in text


def test_a_known_issue_is_said_before_installing_and_the_player_decides(qtbot, world):
    """Item 65: EET's Documents-path bug, as the api says it - in the
    confirmation, not a refusal; no stops, yes installs."""
    backed_up(world)
    world["services"].known_issues = lambda games, mods, plan=None: [
        "EET's core will write the game's settings to a folder the game never reads"]
    page = page_of(qtbot, world, answers=(False, True))
    assert page.install_button.isEnabled()                 # not a refusal
    run_to_end(qtbot, page)
    title, text = page.confirmed[-1]
    assert title == "Install despite a known issue"
    assert "Known issue(s) this install will meet:" in text and "never reads" in text
    assert page.outcome is None                            # the player said no
    settled(qtbot, page)
    run_to_end(qtbot, page)
    assert page.confirmed[-1][0] == "Install despite a known issue" and page.outcome.ok


def test_a_known_issue_while_resuming_says_resume(qtbot, world, monkeypatch):
    backed_up(world)
    world["state"]["plan_lines"] = ["~UB/SETUP-UB.TP2~ #0 #0 // x",
                                    "~UB/SETUP-UB.TP2~ #0 #10 // y"]
    (world["game"] / "WeiDU.log").write_text("~UB/SETUP-UB.TP2~ #0 #0 // x\n")
    world["services"].known_issues = lambda games, mods, plan=None: ["a known fault"]
    page = page_of(qtbot, world, answers=(False,))
    run_to_end(qtbot, page)
    assert page.confirmed[-1][0] == "Resume despite a known issue"


def test_a_known_issue_and_broken_rules_say_both_in_the_title(qtbot, world):
    backed_up(world)
    world["state"]["violations"] = ["UB before EET"]
    world["services"].known_issues = lambda games, mods, plan=None: ["a known fault"]
    page = page_of(qtbot, world, answers=(False,))
    run_to_end(qtbot, page)
    assert page.confirmed[-1][0] == "Install anyway, despite a known issue"


# ------------------------------------------------- the questionnaire (ADR-0049)
UB_TP2 = ("BACKUP ~ub/backup~\nLANGUAGE ~English~ ~english~\n"
          "BEGIN ~Portraits~ DESIGNATED 0\n  PRINT ~Which portraits?~\n"
          "  ACTION_READLN portraits\n")


def asking_mod(world, monkeypatch):
    (world["tmp"] / "mods" / "ub" / "setup-ub.tp2").write_text(UB_TP2)
    monkeypatch.setenv("FAKE_QUESTIONS", json.dumps({"setup-ub.tp2#0": ["Which portraits?"]}))
    monkeypatch.setenv("FAKE_TRANSCRIPT", str(world["tmp"] / "answers.txt"))


def test_questions_are_answered_before_the_install_and_never_asked_during_it(
        qtbot, world, monkeypatch):
    backed_up(world)
    asking_mod(world, monkeypatch)
    page = page_of(qtbot, world)
    shown, asked_live = [], []

    def answer(components, kept):
        shown.append([(c["tp2"], [q["text"] for q in c["questions"]]) for c in components])
        return {"setup-ub.tp2#0": {"Which portraits?": "2"}}
    page.answer_questions = answer
    page.ask_player = lambda question: asked_live.append(question) or "9"
    run_to_end(qtbot, page)
    assert shown == [[("UB/SETUP-UB.TP2", ["Which portraits?"])]]
    assert asked_live == [] and page.outcome.ok            # given from the log
    assert (world["tmp"] / "answers.txt").read_text().split() == ["2"]
    assert "Every question found is answered" in page.confirmed[-1][1]
    # kept in the project: the next install does not ask again
    assert api.load_install_answers(str(world["tmp"])) == {
        "setup-ub.tp2#0": {"Which portraits?": "2"}}
    (world["game"] / "WeiDU.log").unlink()
    shown.clear()
    settled(qtbot, page)
    run_to_end(qtbot, page)
    assert shown == [] and asked_live == []


def test_cancelling_the_questionnaire_installs_nothing(qtbot, world, monkeypatch):
    backed_up(world)
    asking_mod(world, monkeypatch)
    page = page_of(qtbot, world)
    page.answer_questions = lambda components, kept: None
    run_to_end(qtbot, page)
    assert page.outcome is None and page.confirmed == []
    assert "the questions were not answered" in page.summary.text()
    assert not (world["game"] / "WeiDU.log").exists()


def test_a_component_that_cannot_be_read_is_said_in_the_confirmation(qtbot, world):
    backed_up(world)                    # ub has no tp2 here: its questions are unknown
    page = page_of(qtbot, world, answers=(False,))
    run_to_end(qtbot, page)
    text = page.confirmed[-1][1]
    assert "1 component(s) may stop the install to ask" in text
    assert "UB/SETUP-UB.TP2 #0: could not be read in full" in text


def test_the_questionnaire_dialog_fills_what_is_kept_and_refuses_a_comma(qtbot):
    from iemod_fetch_gui.pages.install import _Questionnaire
    components = [{"tp2": "UB/SETUP-UB.TP2", "number": 0, "questions": [
        {"key": "@1", "text": "Which portraits?", "beforehand": True, "repeats": False,
         "known": True, "conditional": False},
        {"key": "@2", "text": "Do you want it sometimes?", "beforehand": False,
         "repeats": False, "known": True, "conditional": True, "by_question": True},
        {"key": "@2", "text": "Do you want it sometimes?", "beforehand": False,
         "repeats": False, "known": True, "conditional": True, "by_question": True},  # once
        {"key": "@3", "text": "How many?", "beforehand": False, "repeats": False,
         "known": True, "conditional": True, "by_question": False},  # not recognisable
        {"key": "x.tp2:9:v#0", "text": "", "beforehand": False, "repeats": False,
         "known": False, "conditional": False}]}]                  # unknown: not offered
    QWidget = pytest.importorskip("PySide6.QtWidgets").QWidget
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = _Questionnaire(parent, components, {"setup-ub.tp2#0": {"@1": "3"}})
    assert [(key, field.text()) for _name, key, field in dialog.fields] == [("@1", "3"),
                                                                            ("@2", "")]
    dialog.fields[0][2].setText("1,2")
    dialog._accept()
    assert "cannot hold a comma or a line break: Which portraits?" in dialog.problem.text()
    dialog.problem.setText("")
    dialog.fields[0][2].setText("a\nb")              # pasted: a QLineEdit keeps it
    dialog._accept()
    assert "line break" in dialog.problem.text()
    assert dialog.result() != dialog.DialogCode.Accepted
    dialog.fields[0][2].setText(" 4 ")
    # left empty: asked during the install (None), not an Enter
    assert dialog.answers() == {"setup-ub.tp2#0": {"@1": "4", "@2": None}}


CONDITIONAL_TP2 = ("BACKUP ~ub/backup~\nLANGUAGE ~English~ ~english~\n"
                   "BEGIN ~Portraits~ DESIGNATED 0\n"
                   "  ACTION_IF NOT FILE_EXISTS ~ub/prefs.txt~ BEGIN\n"
                   "    PRINT ~Which portraits do you want, old or new?~\n"
                   "    ACTION_READLN portraits\n  END\n"
                   "  PRINT ~Please enter how many extra kits should be installed:~\n"
                   "  ACTION_READLN kits\n")


def test_a_question_under_a_condition_is_answered_by_its_text(qtbot, world, monkeypatch):
    """ADR-0049: the log's order cannot answer a question under a condition;
    recognised by its text when it comes, it is answered by its key."""
    backed_up(world)
    (world["tmp"] / "mods" / "ub" / "setup-ub.tp2").write_text(CONDITIONAL_TP2)
    monkeypatch.setenv("FAKE_QUESTIONS", json.dumps({"setup-ub.tp2#0": [
        "Which portraits do you want, old or new?", "Please enter how many extra kits should be installed:"]}))
    monkeypatch.setenv("FAKE_TRANSCRIPT", str(world["tmp"] / "answers.txt"))
    page = page_of(qtbot, world)
    shown, live = [], []

    def answer(components, kept):
        shown.extend(q["text"] for c in components for q in c["questions"])
        return {"setup-ub.tp2#0": {"Which portraits do you want, old or new?": "new",
                                   "Please enter how many extra kits should be installed:": "3"}}
    page.answer_questions = answer
    page.ask_player = lambda question: live.append(question) or "9"
    run_to_end(qtbot, page)
    assert shown == ["Which portraits do you want, old or new?",
                     "Please enter how many extra kits should be installed:"]
    assert live == [] and page.outcome.ok
    assert (world["tmp"] / "answers.txt").read_text().split() == ["new", "3"]
    assert "-> new  (by question)" in page.output.toPlainText()
    assert "Every question found is answered" in page.confirmed[-1][1]


def test_a_question_under_a_condition_that_is_not_asked_shifts_nothing(qtbot, world,
                                                                     monkeypatch):
    """The condition is false (prefs.txt answers it): only the second question
    comes, and it gets its own answer, not the first one's."""
    backed_up(world)
    (world["tmp"] / "mods" / "ub" / "setup-ub.tp2").write_text(CONDITIONAL_TP2)
    monkeypatch.setenv("FAKE_QUESTIONS", json.dumps({"setup-ub.tp2#0": [
        "Please enter how many extra kits should be installed:"]}))
    monkeypatch.setenv("FAKE_TRANSCRIPT", str(world["tmp"] / "answers.txt"))
    page = page_of(qtbot, world)
    page.answer_questions = lambda components, kept: {"setup-ub.tp2#0": {
        "Which portraits do you want, old or new?": "new",
        "Please enter how many extra kits should be installed:": "3"}}
    page.ask_player = lambda question: "9"
    run_to_end(qtbot, page)
    assert (world["tmp"] / "answers.txt").read_text().split() == ["3"]


def test_after_the_install_each_component_and_how_to_start_the_game_are_said(qtbot, world):
    """Items 69 and 71: what each component came to, in the output and the
    summary, and EEex's advice - for the game that is played."""
    backed_up(world)
    world["services"].launch = lambda plan_dir: [
        {"log": "WeiDU.log", "tp2": "eeex.tp2", "component": 1, "program": "InfinityLoader.exe",
         "why": "EEex is installed: start the game with InfinityLoader.exe.",
         "platform_note": ""}]
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    assert page.outcome.ok
    summary = page.summary.text()
    assert "1 installed" in summary and "InfinityLoader.exe" in summary


def test_eeex_in_bgee_s_log_of_an_eet_install_is_not_said(qtbot, world):
    """EET: BG:EE's folder is not the game played - its log's advice is not
    said; the EET game's is."""
    page = InstallPage(str(world["tmp"]), world["services"])
    qtbot.addWidget(page)
    page.games = {"BGEE": "/b", "EET": "/e"}
    page._installing = {"plan_dir": "/p"}
    page.services.launch = lambda plan_dir: [
        {"log": "WeiDU-BGEE.log", "why": "start BG:EE with it", "platform_note": ""}]
    assert page._launch_advice() == ""
    page.services.launch = lambda plan_dir: [
        {"log": "WeiDU-BGEE.log", "why": "start BG:EE with it", "platform_note": ""},
        {"log": "WeiDU.log", "why": "start EET with it", "platform_note": "Through Proton."}]
    assert page._launch_advice() == "start EET with it Through Proton."


def test_a_component_nobody_planned_is_counted_apart(qtbot, world):
    from types import SimpleNamespace
    page = page_of(qtbot, world)
    said = page._show_results([
        SimpleNamespace(key=("a.tp2", 0), name="A", status="installed", note=""),
        SimpleNamespace(key=("other.tp2", 3), name="", status="installed",
                        note=api.UNPLANNED)])
    assert said == "1 installed, 1 not planned"
    assert "other.tp2 #3: installed - installed, though the plan" in page.output.toPlainText()


def test_a_component_that_needs_a_look_is_listed(qtbot, world):
    from types import SimpleNamespace
    page = InstallPage(str(world["tmp"]), world["services"])
    qtbot.addWidget(page)
    results = [SimpleNamespace(key=("a.tp2", 0), name="A", status="installed", note=""),
               SimpleNamespace(key=("a.tp2", 1), name="B", status="installed with warnings",
                               note=""),
               SimpleNamespace(key=("b.tp2", 0), name="", status="not reached", note="")]
    said = page._show_results(results)
    assert said == "1 installed, 1 installed with warnings, 1 not reached"
    out = page.output.toPlainText()
    assert "a.tp2: B (#1): installed with warnings" in out and "b.tp2 #0: not reached" in out
    assert "a.tp2 #0" not in out


def test_eeex_left_out_by_this_run_is_not_advised_and_quiet_notes_are_not_listed(qtbot, world):
    """Review of #113: the advice follows what was installed, not only the
    plan; an earlier run's EEex (not in this run's results) still counts.
    A note that says nothing went wrong is not a look."""
    from types import SimpleNamespace
    page = InstallPage(str(world["tmp"]), world["services"])
    qtbot.addWidget(page)
    page.games = {"BG2EE": "/g"}
    page._installing = {"plan_dir": "/p"}
    page.services.launch = lambda plan_dir: [
        {"log": "WeiDU.log", "tp2": "eeex.tp2", "component": 1, "why": "use the loader",
         "platform_note": ""}]
    skipped = [SimpleNamespace(key=("eeex.tp2", 1), name="", status="not reached", note="")]
    assert page._launch_advice(skipped) == ""
    assert page._launch_advice([]) == "use the loader"           # an earlier run's
    quiet = [SimpleNamespace(key=("a.tp2", 0), name="A", status="installed",
                             note="no word on it in the debug file")]
    assert page._show_results(quiet) == "1 installed"
    assert "a.tp2 #0" not in page.output.toPlainText()


def test_room_and_weidu_are_said_in_the_confirmation_never_refused(qtbot, world):
    """Item 49: install_readiness's warnings, read on the plan's worker, are
    in the confirmation; the install still goes on when the player says yes."""
    backed_up(world)
    seen = []

    def readiness(games, mods, weidu):
        seen.append((dict(games), weidu))
        return ["BG2EE: the install may need up to 3.0 GiB; 1.0 GiB is free there"]
    world["services"].readiness = readiness
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    assert seen and seen[0][1]                                   # WeiDU's path given
    text = page.confirmed[-1][1]
    assert "Before installing, check:" in text and "1.0 GiB is free" in text
    assert page.outcome.ok


def test_a_readiness_check_that_fails_says_nothing_and_none_adds_nothing(qtbot, world):
    backed_up(world)

    def broken(games, mods, weidu):
        raise OSError("drive gone")
    world["services"].readiness = broken
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    assert "Before installing, check" not in page.confirmed[-1][1] and page.outcome.ok


def test_what_the_patch_breaks_is_an_issue_and_what_it_may_is_to_check(qtbot, world):
    """ADR-0087: read on the plan's worker, since it reads the mods' sources."""
    backed_up(world)
    seen = []

    def breaks(games, mods, plan_dir):
        seen.append((dict(games), plan_dir, threading.current_thread()))
        return {"issues": ["Some labels of LeUI will be empty"], "notes": ["Only words"]}
    world["services"].patch_breaks = breaks
    world["services"].known_issues = lambda games, mods, plan=None: ["another fault"]
    world["services"].readiness = lambda games, mods, weidu: ["room is short"]
    page = page_of(qtbot, world, answers=(False,))
    run_to_end(qtbot, page)
    title, text = page.confirmed[-1]
    assert title == "Install despite a known issue"
    known, check = text.split("Known issue(s)", 1)[1].split("Before installing, check:", 1)
    assert "another fault" in known and "LeUI will be empty" in known
    assert "room is short" in check and "Only words" in check
    (games, plan_dir, thread), = seen
    assert games and plan_dir and thread is not threading.main_thread()


def test_a_patch_check_that_fails_says_nothing(qtbot, world):
    backed_up(world)

    def broken(games, mods, plan_dir):
        raise OSError("gone")
    world["services"].patch_breaks = broken
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    assert page.confirmed[-1][0] == "Install" and page.outcome.ok


def test_in_a_sandbox_the_confirmation_says_the_game_is_unseen_and_confirms_it(
        qtbot, world, tmp_path, monkeypatch):
    """ADR-0063: in a Flatpak the running game cannot be seen; the
    confirmation says so, and going on is the player's confirmation that it
    is closed - without it the install's own check refuses."""
    from iemod_fetch import gamelock
    info = tmp_path / ".flatpak-info"
    info.write_text("[Application]\n")
    monkeypatch.setattr(gamelock, "FLATPAK_INFO", str(info))
    backed_up(world)
    passed = []
    real = world["services"].start

    def start(*args, **kwargs):
        passed.append(kwargs.get("confirmed_closed"))
        return real(*args, **kwargs)
    world["services"].start = start
    page = page_of(qtbot, world, answers=(False, True))
    run_to_end(qtbot, page)                               # the player says no
    title, text = page.confirmed[0]
    assert "Make sure the game is closed:" in text and "Flatpak" in text
    assert page.outcome is None and passed == []
    settled(qtbot, page)
    run_to_end(qtbot, page)                               # yes: confirmed, installed
    assert passed == [True] and page.outcome.ok



def test_outside_a_sandbox_the_confirmation_is_not_passed(qtbot, world):
    backed_up(world)
    passed = []
    real = world["services"].start

    def start(*args, **kwargs):
        passed.append(kwargs.get("confirmed_closed"))
        return real(*args, **kwargs)
    world["services"].start = start
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    assert "Make sure the game is closed" not in page.confirmed[0][1]
    assert passed == [False] and page.outcome.ok


def test_the_questionnaire_says_what_a_loops_question_asks(qtbot):
    """`Please select 1 or 2` alone cannot be answered (item 64)."""
    from iemod_fetch_gui.pages.install import _Questionnaire
    from PySide6.QtWidgets import QLabel, QWidget
    components = [{"tp2": "a.tp2", "number": 0, "questions": [
        {"key": "Please select 1 or 2", "text": "Please select 1 or 2",
         "context": "Make Somebody a Troubadour?\n[1] Yes\n[2] No", "beforehand": True,
         "repeats": True, "conditional": True}]}]
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = _Questionnaire(parent, components, {})
    shown = [label.text() for label in dialog.findChildren(QLabel)]
    assert any("Make Somebody a Troubadour?" in t and "[2] No" in t
               and "Please select 1 or 2" in t for t in shown)


def test_the_field_of_a_loops_question_is_named_with_what_led_to_it(qtbot):
    """A screen reader must not hear only `Please select 1 or 2`."""
    from iemod_fetch_gui.pages.install import _Questionnaire
    from PySide6.QtWidgets import QWidget
    components = [{"tp2": "a.tp2", "number": 0, "questions": [
        {"key": "k", "text": "Please select 1 or 2", "context": "Make a Troubadour?",
         "beforehand": True, "repeats": True, "conditional": False}]}]
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = _Questionnaire(parent, components, {})
    assert dialog.fields[0][2].accessibleName() == "Make a Troubadour?\nPlease select 1 or 2"


def test_mods_not_lower_case_are_lower_cased_on_the_players_word(qtbot, world):
    """ADR-0022 amendment: on Linux mod_installer cannot find a mod with
    upper-case names; the page asks before the install, and lower-cases them
    only on a yes."""
    backed_up(world)
    calls = []
    world["services"].not_lowercase = lambda mods: [] if calls else ["EET", "EET/EET.TP2"]
    world["services"].lowercase = lambda mods: calls.append(mods) or [("EET", "eet")]
    page = page_of(qtbot, world, answers=(False,))
    run_to_end(qtbot, page)                               # no: nothing renamed
    title, text = page.confirmed[0]
    assert title == "Lower-case the mod folders" and "EET/EET.TP2" in text
    assert calls == [] and page.outcome is None
    assert "docs/GUIDE.md 10.1" in page.summary.text()
    settled(qtbot, page)
    page.confirm = lambda title, text: page.confirmed.append((title, text)) or True
    run_to_end(qtbot, page)                               # yes: renamed, then installed
    assert calls == [world["services"].mods_dir(str(world["tmp"]))]
    assert "Lower-cased 1 name(s)" in page.output.toPlainText()
    assert page.outcome.ok


def test_names_that_would_become_one_stop_the_install_and_are_said(qtbot, world):
    backed_up(world)
    world["services"].not_lowercase = lambda mods: ["EET/EET.tp2", "EET/eet.tp2"]

    def clash(mods):
        raise ValueError("cannot lower-case the mods: EET/EET.tp2 and EET/eet.tp2")
    world["services"].lowercase = clash
    page = page_of(qtbot, world, answers=(True,))
    run_to_end(qtbot, page)
    assert page.outcome is None
    assert "EET/EET.tp2 and EET/eet.tp2" in page.summary.text()


def test_lower_case_mods_are_not_asked_about(qtbot, world):
    backed_up(world)
    world["services"].not_lowercase = lambda mods: []
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    assert all(title != "Lower-case the mod folders" for title, _ in page.confirmed)
    assert page.outcome.ok


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="lower-casing is for Linux")
def test_the_real_check_and_rename_run_off_the_window_thread(qtbot, world):
    """Review of #144: through the real api (not stubs), the names found by
    the plan's thread are renamed by the install's thread, on a yes; a
    mod's .git is left as it is."""
    import threading
    backed_up(world)
    mods = world["tmp"] / "mods"
    (mods / "Extra" / ".git").mkdir(parents=True)
    (mods / "Extra" / "README.TXT").write_text("x")
    (mods / "Extra" / ".git" / "HEAD").write_text("ref")
    threads = []
    world["services"].not_lowercase = lambda path: (
        threads.append(threading.current_thread()) or api.mods_not_lowercase(path))
    world["services"].lowercase = lambda path: (
        threads.append(threading.current_thread()) or api.lowercase_mods(path))
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    title, text = page.confirmed[0]
    assert title == "Lower-case the mod folders" and "Extra" in text and "HEAD" not in text
    assert sorted(p.name for p in mods.iterdir()) == [".iemod-fetch-lowercase", "extra", "ub"]
    assert (mods / "extra" / "readme.txt").is_file()
    assert (mods / "extra" / ".git" / "HEAD").is_file()
    assert "Lower-cased 2 name(s)" in page.output.toPlainText()
    assert len(threads) == 2 and threading.main_thread() not in threads
    assert page.outcome.ok


def test_where_a_flatpak_keeps_the_backups_is_said_and_elsewhere_nothing_is(qtbot, world):
    page = page_of(qtbot, world)
    assert page.backups_note.isHidden()
    world["services"].backups_note = lambda folders: "kept in the app's data: " + ", ".join(folders)
    page.refresh()
    assert not page.backups_note.isHidden() and str(world["game"]) in page.backups_note.text()


def test_a_backup_refused_is_said_and_nothing_can_be_installed(qtbot, world):
    def refused(folder, on_event=None, cancel=None):
        raise ConfigError(f"no backup made: {folder} is in memory")
    world["services"].backup = refused
    page = page_of(qtbot, world)
    with qtbot.waitSignal(page.finished, timeout=10000):
        page.back_up(str(world["game"]))
    assert "no backup made" in page.summary.text()
    assert not page.install_button.isEnabled()


# ------------------------------------------ what a failure says (4.3.0, ADR-0077)
def test_a_failed_install_names_the_component_weidus_words_and_the_next_step(qtbot, world):
    from types import SimpleNamespace
    backed_up(world)
    page = page_of(qtbot, world)
    page._installing = {"plan_dir": str(world["tmp"] / "install-plan")}
    failed = SimpleNamespace(key=("eet.tp2", 0), name="EET core", note="",
                             status="not installed (errors)",
                             errors=["ERROR: [x.2da] -> [override] Patching Failed",
                                     "ERROR: resource not found in KEY file: [X.2DA]"])
    page._installed(SimpleNamespace(ok=False, cancelled=False, returncode=2,
                                    results=[failed]))
    said = page.summary.text()
    assert "eet.tp2: EET core (#0)" in said and "Patching Failed" in said
    assert "Likely cause" in said and "Install starts it again" in said
    assert "output.log" in said and "exit status 2" in said


def test_the_question_window_shows_the_question_first_and_folds_the_output(qtbot):
    from PySide6.QtWidgets import QLabel
    from iemod_fetch_gui.pages.install import _Ask
    from PySide6.QtWidgets import QWidget
    parent = QWidget()
    qtbot.addWidget(parent)
    output = "Copying 1 file ...\nWhich portraits?\n1] classic\n2] new"
    dialog = _Ask(parent, output, {"question": "Which portraits?", "recognised": True,
                                   "choices": ["1] classic", "2] new"],
                                   "components": ["setup-ub.tp2 #0"]})
    texts = [label.text() for label in dialog.findChildren(QLabel)]
    assert texts[0] == "Which portraits?" and "1] classic\n2] new" in texts
    assert "Asked while installing setup-ub.tp2 #0" in texts
    assert dialog.details.isHidden() and "Copying 1 file" in dialog.details.toPlainText()
    dialog.toggle.setChecked(True)
    assert not dialog.details.isHidden()


def test_the_question_window_goes_when_weidu_has_failed(qtbot):
    from PySide6.QtWidgets import QDialog, QWidget
    from iemod_fetch_gui.pages.install import _Ask
    parent = QWidget()
    qtbot.addWidget(parent)
    failed = []
    dialog = _Ask(parent, "choose", None, lambda: bool(failed))
    QTimer.singleShot(300, lambda: failed.append(True))
    QTimer.singleShot(10000, dialog.accept)                 # never, if it works
    assert dialog.exec() == QDialog.DialogCode.Rejected


def test_an_unrecognised_question_shows_the_output_open(qtbot):
    from PySide6.QtWidgets import QWidget
    from iemod_fetch_gui.pages.install import _Ask
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = _Ask(parent, "a\nb?", {"question": "b?", "recognised": False, "choices": [],
                                    "components": []})
    assert not dialog.details.isHidden() and dialog.toggle.isChecked()


TWO_LANGUAGES = ("BACKUP ~ub/backup~\nLANGUAGE ~English~ ~english~ ~ub/en.tra~\n"
                 "BEGIN ~Portraits~ DESIGNATED 0\n  PRINT @1\n  ACTION_READLN portraits\n")


def test_an_answer_given_to_the_question_in_another_language_is_asked_again(
        qtbot, world, monkeypatch):
    """`s` for an Italian [s]i/[n]o is no answer to [y]es or [n]o."""
    from iemod_fetch_gui.pages.install import _Questionnaire
    backed_up(world)
    text = "Do you want portraits? yes or no?"
    folder = world["tmp"] / "mods" / "ub"
    (folder / "setup-ub.tp2").write_text(TWO_LANGUAGES)
    (folder / "en.tra").write_text(f"@1 = ~{text}~\n")
    monkeypatch.setenv("FAKE_QUESTIONS", json.dumps({"setup-ub.tp2#0": [text]}))
    monkeypatch.setenv("FAKE_TRANSCRIPT", str(world["tmp"] / "answers.txt"))
    api.save_install_answers(str(world["tmp"]), {"setup-ub.tp2#0": {"@1": "s"}}, [
        {"tp2": "UB/SETUP-UB.TP2", "number": 0,
         "questions": [{"key": "@1", "text": "Vuoi i ritratti?", "context": ""}]}])
    page = page_of(qtbot, world)
    shown = []

    def answer(components, kept):
        dialog = _Questionnaire(page, components, kept)
        qtbot.addWidget(dialog)
        shown.append((dialog.fields[0][2].text(), dialog.fields[0][2].accessibleName()))
        dialog.fields[0][2].setText("y")
        return dialog.answers()
    page.answer_questions = answer
    run_to_end(qtbot, page)
    (field, label), = shown
    assert field == "" and "\"s\"" in label and "Vuoi i ritratti?" in label
    assert (world["tmp"] / "answers.txt").read_text().split() == ["y"]
    (world["game"] / "WeiDU.log").unlink()
    settled(qtbot, page)
    run_to_end(qtbot, page)
    assert len(shown) == 1                                     # answered to this one now


def test_an_answer_of_an_earlier_version_is_shown_once_to_confirm(qtbot, world, monkeypatch):
    backed_up(world)
    folder = world["tmp"] / "mods" / "ub"
    (folder / "setup-ub.tp2").write_text(TWO_LANGUAGES)
    (folder / "en.tra").write_text("@1 = ~Which portraits do you want?~\n")
    api.save_install_answers(str(world["tmp"]), {"setup-ub.tp2#0": {"@1": "2"}})
    page = page_of(qtbot, world, answers=(False, False))
    shown = []
    page.answer_questions = lambda components, kept: shown.append(kept) or kept
    run_to_end(qtbot, page)
    settled(qtbot, page)
    run_to_end(qtbot, page)
    assert shown == [{"setup-ub.tp2#0": {"@1": "2"}}]


@pytest.mark.parametrize("count", [1, 10, 200])
def test_the_game_already_has_is_one_warning_and_the_box_fits(qtbot, world, count):
    """Third review of #192: each "already has" line is ~370 characters - 10
    made the whole box 1392 px high, with Yes the default. One warning per
    game, 5 mods named, the rest in the details; No the default."""
    from iemod_fetch import install_run
    from iemod_fetch_gui import text as qtext
    backed_up(world)
    found = [("cdtweaks" if n == 0 else f"mod{n:03}", "v16", "v17") for n in range(count)]
    world["services"].known_issues = lambda games, mods, plan=None: [
        install_run.said_in_game("/games/bg2ee", found)]
    page = page_of(qtbot, world, answers=(False,))
    run_to_end(qtbot, page)
    title, text = page.confirmed[-1]
    assert text.count("mods folder v17") <= 5 and "cdtweaks (v16, mods folder v17)" in text
    assert page.details[-1]                            # asked with details: No the default
    assert all(name in page.details[-1] for name, _a, _b in found)
    box = qtext.question_box(page, title, text, page.details[-1])
    qtbot.addWidget(box)
    box.show()
    qtbot.waitExposed(box)
    assert box.height() < 700, box.height()
    assert box.defaultButton() is box.button(box.StandardButton.No)


def test_two_hundred_known_issues_fit_the_confirmation(qtbot, world):
    """Second review of #192: one line per mod the game already has - 200
    made the box 21102 px high, with the focus on Yes."""
    backed_up(world)
    plans = []

    def issues(games, mods, plan=None):
        plans.append(plan)
        return [f"the game already has mod{n:03}'s folder, at v1" for n in range(200)]
    world["services"].known_issues = issues
    page = page_of(qtbot, world, answers=(False,))
    run_to_end(qtbot, page)
    _title, text = page.confirmed[-1]
    assert text.count("already has") <= 10 and "and 190 more" in text
    assert all(f"mod{n:03}" in page.details[-1] for n in range(200))
    assert plans[-1]                              # the plan's own folder: its mods only


# ---------------------------------------------------- the review of #194
SAME_TWICE = ("BACKUP ~ub/backup~\nLANGUAGE ~English~ ~english~ ~ub/en.tra~\n"
              "BEGIN ~A~ DESIGNATED 0\n  PRINT @1\n  ACTION_READLN a\n"
              "BEGIN ~B~ DESIGNATED 10\n  ACTION_IF FILE_EXISTS ~x~ BEGIN\n    PRINT @1\n"
              "    ACTION_READLN b\n  END\n")


def test_an_answer_never_shown_does_not_pass_for_one_to_todays_question(
        qtbot, world, monkeypatch):
    """#0 and #10 ask the same; only #0's can be offered. Answering it says
    nothing of #10's `s`, given to it in Italian."""
    backed_up(world)
    folder = world["tmp"] / "mods" / "ub"
    (folder / "setup-ub.tp2").write_text(SAME_TWICE)
    (folder / "en.tra").write_text("@1 = ~Do you want portraits? yes or no?~\n")
    world["state"]["plan_lines"] = ["~UB/SETUP-UB.TP2~ #0 #0 // A", "~UB/SETUP-UB.TP2~ #0 #10 // B"]
    kept = {"setup-ub.tp2#0": {"@1": "s"}, "setup-ub.tp2#10": {"@1": "s"}}
    api.save_install_answers(str(world["tmp"]), kept)                # as 4.4.0 wrote it
    page = page_of(qtbot, world, answers=(False,))
    page.answer_questions = lambda components, kept: {
        **kept, "setup-ub.tp2#0": {"@1": "y"}}
    run_to_end(qtbot, page)
    components = api.install_questions(str(world["tmp"] / "install-plan"),
                                       str(world["tmp"] / "mods"))["components"]
    left = api.outdated_answers(str(world["tmp"]), components)
    assert "setup-ub.tp2#0" not in left
    assert left["setup-ub.tp2#10"]["@1"] == {"answer": "s", "text": None}


def test_an_outdated_answer_that_cannot_be_offered_is_not_used_and_not_lost(
        qtbot, world, monkeypatch):
    backed_up(world)
    folder = world["tmp"] / "mods" / "ub"
    (folder / "setup-ub.tp2").write_text(SAME_TWICE)
    (folder / "en.tra").write_text("@1 = ~Do you want portraits? yes or no?~\n")
    world["state"]["plan_lines"] = ["~UB/SETUP-UB.TP2~ #0 #0 // A", "~UB/SETUP-UB.TP2~ #0 #10 // B"]
    api.save_install_answers(str(world["tmp"]), {"setup-ub.tp2#10": {"@1": "s"}}, [
        {"tp2": "UB/SETUP-UB.TP2", "number": 10,
         "questions": [{"key": "@1", "text": "Vuoi i ritratti?", "context": ""}]}])
    page = page_of(qtbot, world, answers=(False,))
    page.answer_questions = lambda components, kept: {**kept, "setup-ub.tp2#0": {"@1": "y"}}
    run_to_end(qtbot, page)
    assert "setup-ub.tp2#10" not in {k for k, v in page._kept.items() if v}        # not used
    assert api.load_install_answers(str(world["tmp"])) == {
        "setup-ub.tp2#0": {"@1": "y"}, "setup-ub.tp2#10": {"@1": "s"}}
    components = api.install_questions(str(world["tmp"] / "install-plan"),
                                       str(world["tmp"] / "mods"))["components"]
    assert api.outdated_answers(str(world["tmp"]), components) == {
        "setup-ub.tp2#10": {"@1": {"answer": "s", "text": "Vuoi i ritratti?"}}}


# ------------------------------------------- what WeiDU will leave out (ADR-0092)
UI = "eeuitweaks/eeuitweaks.tp2"


def unknown(count):
    return [{"mod": "BGGO", "component": n, "name": "", "chosen": [["bggo/bggo.tp2", n]],
             "log": "WeiDU.log", "reason": "it asks for the folder BGGO-Android"}
            for n in range(1, count + 1)]


def refusals(*numbers, not_checked=(), not_known=()):
    return {"refused": [{"mod": "EEUITweaks", "component": n, "name": f"Tweak {n}",
                         "chosen": [[UI, n]], "log": "WeiDU.log",
                         "reason": "needs game BGEE, but the game is EET"} for n in numbers],
            "not_checked": [list(p) for p in not_checked], "not_known": list(not_known),
            "checked": len(numbers) + 3}


def refusing(world, found, then=None):
    """The services with `found` said of every selection (`then`: of the next)."""
    answers = [found, *([then] if then is not None else [])]
    services = world["services"]
    services.refusals = lambda *_args: answers.pop(0) if len(answers) > 1 else answers[0]
    plan = services.plan
    services.plan = lambda *args: {**plan(*args), "refusals": found}


def shown(page):
    return page.refused_box.isVisibleTo(page), page.refused_text.text()


def test_the_page_opens_with_what_weidu_will_leave_out(qtbot, world):
    refusing(world, refusals(1060, 2080, not_checked=[("absent/absent.tp2", 0)], not_known=unknown(2)))
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: shown(page)[0], timeout=5000)
    text = shown(page)[1]
    assert "WeiDU will leave out 2 of the components you chose" in text
    assert "EEUITweaks: Tweak 2080 (#2080) - needs game BGEE, but the game is EET" in text
    note = page.refused_note.text()
    assert "1 component(s) not checked" in note and "the files of absent are not in" in note
    assert "Nothing refused" not in note
    assert page.unknown_box.isVisibleTo(page) and not page.list_unknown.isVisibleTo(page)
    said = page.unknown_text.text()
    assert "2 of the others ask for something" in said
    assert "BGGO: #1 - it asks for the folder BGGO-Android" in said
    assert page.remove_refused.text() == "Remove these 2 components..."
    many = {**refusals(*range(60)), "advised": refusals(*range(60, 90))["refused"]}
    page._show_refusals(many)
    assert "and 55 more" in page.refused_text.text()


@pytest.mark.parametrize("size", [(960, 640), (800, 600)])
def test_what_weidu_will_leave_out_is_in_sight_after_next(qtbot, world, tmp_path, size):
    """In the wizard itself, entered with Next: the page scrolls in a small
    window, and this has to be at its top and stay there."""
    from iemod_fetch_gui.window import MainWindow
    refusing(world, {**refusals(*range(60)), "advised": refusals(*range(60, 90))["refused"]})
    main = MainWindow(str(tmp_path), install=world["services"])
    qtbot.addWidget(main)
    main.mods.game = "BG2EE"
    main.mods.chosen = lambda: CHOSEN
    main.mods.labels = dict
    main.download.is_complete = lambda: True
    main.stack.setCurrentIndex(3)
    main.resize(*size)
    main.show()
    main._refresh()
    main.next.setFocus()
    qtbot.mouseClick(main.next, Qt.MouseButton.LeftButton)
    page = main.install
    assert main.current == 4
    settled(qtbot, page)
    qtbot.waitUntil(lambda: page.refused_box.isVisible(), timeout=10000)
    qtbot.wait(50)
    view = main.page_area.viewport()
    at = page.refused_box.mapTo(view, page.refused_box.rect().topLeft())
    assert view.rect().contains(page.refused_box.rect().translated(at))


def test_nothing_refused_is_one_line_and_no_box(qtbot, world):
    refusing(world, refusals())
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: "Nothing refused among the 3" in page.refused_note.text(), timeout=5000)
    assert not page.refused_box.isVisibleTo(page)


def test_removing_them_asks_and_hands_them_to_the_window(qtbot, world):
    refusing(world, refusals(1060, 2080))
    page = page_of(qtbot, world, answers=(False, True))
    qtbot.waitUntil(lambda: shown(page)[0], timeout=5000)
    asked = []
    page.removeWanted.connect(asked.append)
    page.remove_refused.click()
    assert asked == [] and "Tweak 1060" in page.details[0]
    page.remove_refused.click()
    assert asked == [[[UI, 1060], [UI, 2080]]]


def test_installing_without_them_is_asked_first_and_no_is_the_default(qtbot, world):
    refusing(world, refusals(1060))
    page = page_of(qtbot, world, answers=(False,))
    backed_up(world)
    page.refresh()
    settled(qtbot, page)
    run_to_end(qtbot, page)
    title, text = page.confirmed[0]
    assert title == "Install without 1 component" and "leaves it out" in text
    assert "Tweak 1060" in page.details[0]                 # with details, No is the default
    assert "Not installed" in page.summary.text() and page.outcome is None
    settled(qtbot, page)
    run_to_end(qtbot, page)
    assert len(page.confirmed) == 3 and page.outcome.ok        # the usual question follows


def test_a_check_that_fails_is_said_and_stops_nothing(qtbot, world):
    def broken(*_args):
        raise OSError("unreadable")
    world["services"].refusals = broken
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: "could not be checked" in page.refused_note.text(), timeout=5000)
    assert not page.refused_box.isVisibleTo(page)


def test_what_its_author_does_not_offer_is_a_warning_of_its_own(qtbot, world):
    found = {**refusals(), "advised": [{
        "mod": "EEUITweaks", "component": 4030, "name": "Spellbooks", "chosen": [[UI, 4030]],
        "log": "WeiDU.log", "reason": "its author does not offer it with leui #0; WeiDU tries it all the same, and it may fail or spoil something (SUBCOMPONENT)"}]}
    refusing(world, found)
    backed_up(world)
    page = page_of(qtbot, world, answers=(True, False))
    qtbot.waitUntil(lambda: page.advised_box.isVisibleTo(page), timeout=5000)
    assert not page.refused_box.isVisibleTo(page) and "Nothing refused among the 3" in page.refused_note.text()
    assert page.advised_text.text().splitlines()[-1].strip(" -") == \
        "EEUITweaks: Spellbooks (#4030) - its author does not offer it with leui #0; WeiDU tries it all the same, and it may fail or spoil something"
    asked = []
    page.removeWanted.connect(asked.append)
    page.remove_advised.click()
    assert asked == [[[UI, 4030]]]
    run_to_end(qtbot, page)                       # and before installing, among the known issues
    title, text = page.confirmed[1]
    assert "despite a known issue" in title and "leui #0" in text and page.details[1]


def test_an_install_that_left_components_out_is_not_said_to_be_whole(qtbot, world):
    from types import SimpleNamespace
    page = page_of(qtbot, world)
    page._installed(SimpleNamespace(ok=True, cancelled=False, returncode=0, results=[
        SimpleNamespace(key=("a.tp2", 0), name="A", status="installed", note="", errors=[]),
        SimpleNamespace(key=("b.tp2", 7), name="B", status="skipped", note="needs a gui",
                        errors=[])]))
    assert page.summary.text().startswith(
        "Installed without 1 component(s), which WeiDU left out: b.tp2: B (#7) - needs a gui. Each")


def test_the_page_looks_again_each_time_it_is_entered(qtbot, world):
    """After the download, the mods are here: what was not checked is refused."""
    refusing(world, refusals(not_checked=[("hgo/hgo.tp2", 15)]), then=refusals(2080))
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: "the files of hgo are not" in page.refused_note.text(), timeout=5000)
    page.prepare("BG2EE", CHOSEN, {})
    qtbot.waitUntil(lambda: page.refused_box.isVisibleTo(page), timeout=5000)
    assert not page.refused_note.isVisibleTo(page) and "hgo" not in page.refused_note.text()


def test_what_weidu_decides_later_asks_nothing_and_can_be_listed(qtbot, world, monkeypatch):
    """No fault of the choice: said, not red, no question before installing."""
    refusing(world, refusals(not_known=unknown(70)))
    backed_up(world)
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: page.unknown_box.isVisibleTo(page), timeout=5000)
    assert "and 65 more" in page.unknown_text.text()
    listed = []
    monkeypatch.setattr("iemod_fetch_gui.text.information_with_details",
                        lambda _parent, _title, _text, details: listed.append(details))
    assert page.list_unknown.text() == "List all 70..."
    page.list_unknown.click()
    assert len(listed[0].splitlines()) == 70
    run_to_end(qtbot, page)
    assert [title for title, _text in page.confirmed] == ["Install"]


def test_install_pressed_while_the_page_still_looks_asks_all_the_same(qtbot, world):
    """The question is asked of the plan the install writes, never of what the
    page has, or has not yet, on show."""
    refusing(world, refusals(1060))
    release = threading.Event()
    world["services"].refusals = lambda *_args: release.wait(20) and refusals()
    backed_up(world)
    page = page_of(qtbot, world, answers=(False,))
    try:
        assert page._judging is not None and page.install_button.isEnabled()
        run_to_end(qtbot, page)
        assert [title for title, _text in page.confirmed] == ["Install without 1 component"]
        assert page.outcome is None
        # shown at once, not when the page's own answer comes
        assert page.refused_box.isVisibleTo(page) and "Tweak 1060" in page.refused_text.text()
    finally:
        release.set()
    qtbot.wait(300)                                 # the older answer comes, and is dropped
    assert page.refused_box.isVisibleTo(page) and "Tweak 1060" in page.refused_text.text()


EET_STOPS = {**refusals(), "stops": [
    {"mod": "Drizzt Saga", "key": "drizztsaga", "component": 1, "name": "Harder", "chosen": [["d/d.tp2", 1]],
     "log": "WeiDU-BGEE.log", "reason": "EET does not take this option of the mod, only another one"}],
    "then_refused": {"stops": refusals(1060)["refused"]}}


def test_what_stops_the_install_is_said_first_and_asked_with_no_as_the_default(qtbot, world):
    """Review of 2108050, H1: it was among the ones the install goes on without."""
    refusing(world, EET_STOPS)
    backed_up(world)
    page = page_of(qtbot, world, answers=(True, False))
    qtbot.waitUntil(lambda: page.stops_box.isVisibleTo(page), timeout=5000)
    assert page._heads["stops"].text() == "Warning: EET will stop the install"
    assert "installs nothing after" in page.stops_text.text() and "Drizzt Saga: Harder (#1) - EET" \
        in page.stops_text.text()
    assert not page.refused_box.isVisibleTo(page) and "Nothing refused" not in page.refused_note.text()
    asked = []
    page.removeWanted.connect(asked.append)
    page.remove_stops.click()
    assert asked == [[["d/d.tp2", 1]]]
    # what depends on it goes too, and is named
    assert "1 other component(s) need them" in page.confirmed[0][1]
    assert "Left without what they need:\nEEUITweaks: Tweak 1060" in page.details[0]
    run_to_end(qtbot, page)
    title, text = page.confirmed[1]
    assert title == "EET will stop the install" and "nothing after it will be installed" in text
    assert page.details[1] and page.outcome is None and "Not installed" in page.summary.text()
    other = [{**EET_STOPS["stops"][0], "reason": "the mod's files here have no component #1"}]
    page._show_refusals({**EET_STOPS, "stops": other})
    assert page._heads["stops"].text() == "Warning: The install will stop"


def test_the_buttons_are_in_sight_in_the_smallest_window(qtbot, world, tmp_path):
    """Review of 2108050, H2: at 960x640 the list had 68 pixels, and its button
    was at 117. EET, with its two backups, takes the most room."""
    from iemod_fetch_gui.window import MainWindow
    second = tmp_path / "bgee"
    second.mkdir()
    services = world["services"]
    services.games = lambda _project: {"BGEE": str(second), "EET": str(world["game"])}
    services.backups = lambda folder: [{"path": f"{folder}-backup", "game_dir": folder,
                                        "created": "2026-10-24T09:00", "files": 1}]
    main = MainWindow(str(tmp_path), install=services)
    qtbot.addWidget(main)
    main.stack.setCurrentIndex(4)
    main.resize(960, 640)
    main.show()
    page = main.install
    page.prepare("EET", CHOSEN, {})
    settled(qtbot, page)
    qtbot.waitUntil(lambda: page._judging is None, timeout=10000)

    def in_sight(widget):
        view = page.view.viewport()
        top = widget.mapTo(view, widget.rect().topLeft())
        return widget.isVisible() and view.rect().contains(widget.rect().translated(top))

    for which, head, button in (("stops", "stops", page.remove_stops),
                                ("refused", "refused", page.remove_refused),
                                ("advised", "advised", page.remove_advised)):
        page._show_refusals({**refusals(), which: refusals(*range(60))["refused"]})
        qtbot.waitUntil(lambda b=button: in_sight(b), timeout=2000)
        assert in_sight(page._heads[head]), which
    assert main.height() == 640                                    # not made taller for it
    assert page.view.horizontalScrollBar().maximum() == 0
    page.view.ensureWidgetVisible(page.install_button)           # the rest is reached
    assert in_sight(page.install_button)
    page._show_refusals(refusals())                                # nothing wrong: no scrolling
    page.view.verticalScrollBar().setValue(0)
    qtbot.waitUntil(lambda: in_sight(page.install_button), timeout=2000)


def test_what_a_stopped_install_put_in_is_not_taken_out(qtbot, world):
    """Review of 2108050, M2: without it in the plan the game no longer
    matches, and the install cannot resume."""
    ui = {"mod": "EEUITweaks", "key": "eeuitweaks", "log": "WeiDU.log", "name": "",
          "reason": "its author does not offer it on EET"}
    advised = [{**ui, "component": n, "chosen": [[UI, n]]} for n in (1, 2)]
    refusing(world, {**refusals(), "advised": advised})
    state = {"state": "partial", "done": 1, "total": 2, "skipped": 0, "problem": None, "phases": [
        {"log": "WeiDU.log", "done": 1, "total": 2, "next": "x", "in": [["eeuitweaks", 1]]}]}
    world["services"].progress = lambda *_args: state
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: page.advised_box.isVisibleTo(page), timeout=5000)
    assert "1 of these is in the game already" in page.advised_text.text()
    assert page.remove_advised.text() == "Remove this component..."
    asked = []
    page.removeWanted.connect(asked.append)
    page.remove_advised.click()
    assert asked == [[[UI, 2]]]
    state["phases"][0]["in"].append(["eeuitweaks", 2])
    page._show_refusals(page.refusals)
    assert not page.remove_advised.isVisibleTo(page) and "2 of these are" in page.advised_text.text()
    page._remove("advised")
    assert len(asked) == 1
    # an install that ended, or a game that is not the plan's, has them as well
    for other in ("finished", "mismatch"):
        state["state"] = other
        page.refresh()
        assert not page.remove_advised.isVisibleTo(page), other
    # brought back: they can be taken out again, and nothing says otherwise
    state.update(state="fresh", phases=[])
    page.after_restore({str(world["game"]): "b"})
    assert page.remove_advised.isVisibleTo(page) and "already" not in page.advised_text.text()
    # and an install that stops with the page open
    state.update(state="partial", phases=[{"log": "WeiDU.log", "in": [["eeuitweaks", 1]]}])
    page._refresh_progress()
    assert page.remove_advised.text() == "Remove this component..."


def test_the_end_does_not_say_that_all_is_in_when_some_was_left_out(qtbot, world):
    """Review of 2108050, M3."""
    world["services"].progress = lambda *_args: {
        "state": "finished", "done": 5, "total": 5, "skipped": 2, "problem": None, "phases": []}
    page = page_of(qtbot, world)
    said = page.resume_state.text()
    assert "3 of 5 planned component(s) are in the games, 2 left out" in said
    assert "Every planned" not in said


def test_what_could_not_be_checked_is_in_the_confirmation(qtbot, world):
    """Review of 2108050, M4 and M5: a failed check stops nothing, and is said."""
    refusing(world, refusals(not_checked=[("absent/absent.tp2", 0)]))
    backed_up(world)
    page = page_of(qtbot, world, answers=(False,))
    run_to_end(qtbot, page)
    title, text = page.confirmed[-1]
    assert title == "Install" and "the files of absent are not in the mods folder" in text
    refusing(world, {**refusals(), "checked": 0, "problem": "RuntimeError: odd tp2"})
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: "odd tp2" in page.refused_note.text(), timeout=5000)
    run_to_end(qtbot, page)
    assert "could not be checked: RuntimeError: odd tp2" in page.confirmed[-1][1]
    assert page.outcome.ok


def test_what_was_left_out_is_named_after_a_stop_too(qtbot, world):
    from types import SimpleNamespace
    page = page_of(qtbot, world)
    page._installing = {"plan_dir": "p", "names": [["b", 7, "The B Mod", "From the plan"],
                                                   ["c", 0, "C", "Fails"]]}
    page._installed(SimpleNamespace(ok=False, cancelled=False, returncode=1, results=[
        SimpleNamespace(key=("setup-b.tp2", 7), name="", status="skipped", note="needs a gui",
                        errors=[]),
        *(SimpleNamespace(key=("x.tp2", n), name="", status="skipped", note="", errors=[])
          for n in range(12)),
        SimpleNamespace(key=("c.tp2", 0), name="Fails", status="not installed (errors)", note="",
                        errors=["ERROR: x"])]))
    said = page.summary.text()
    assert said.startswith("Not installed: C: Fails (#0). WeiDU said:")
    assert "without 13 component(s), which WeiDU left out: The B Mod: From the plan (#7)" in said
    assert "(#7) - needs a gui; x.tp2 #0;" in said and said.endswith("and 3 more.")


def test_an_answer_about_an_older_choice_is_dropped(qtbot, world):
    older, newer = [("a/a.tp2", 1)], [("a/a.tp2", 2)]
    release = {1: threading.Event(), 2: threading.Event()}

    def answer(_game, chosen, *_args):         # by what is asked: the threads race
        release[chosen[0][1]].wait(20)
        return refusals(chosen[0][1])
    world["services"].refusals = answer
    page = page_of(qtbot, world)
    page.prepare("BG2EE", older, {})
    first = page._judging
    page.prepare("BG2EE", newer, {})
    settled(qtbot, page)
    release[2].set()
    qtbot.waitUntil(lambda: page._judging is None, timeout=10000)
    assert "Tweak 2 " in page.refused_text.text()
    release[1].set()
    qtbot.waitUntil(first.isFinished, timeout=10000)
    qtbot.wait(100)
    assert "Tweak 2 " in page.refused_text.text()


def test_nothing_is_taken_out_while_the_page_works(qtbot, world):
    refusing(world, refusals(1060))
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: shown(page)[0], timeout=5000)
    asked, release = [], threading.Event()
    page.removeWanted.connect(asked.append)
    page._run(lambda: release.wait(20), lambda _done: None)
    try:
        assert not any(b.isEnabled() for b in (page.remove_stops, page.remove_refused,
                                               page.remove_advised))
        page._remove("refused")
        assert asked == [] and page.confirmed == []
    finally:
        with qtbot.waitSignal(page.finished, timeout=5000):
            release.set()
    assert page.remove_refused.isEnabled()


def test_a_mod_on_both_games_is_named_without_the_mark(qtbot, world):
    page = page_of(qtbot, world)
    page._show_refusals(refusals(not_checked=[("bg2ee:fix/fix.tp2", 0), ("fix/fix.tp2", 0)]))
    assert "the files of fix are not" in page.refused_note.text()


# ------------------------------------------------- what cannot run on patch 2.7 (ADR-0093)
EEEX = "EEex/EEex.tp2"


def unfit(kept=False, **more):
    return {**refusals(), "patch": "2.7", "unfit": [{
        "mod": "EEex", "key": "eeex", "component": 1, "name": "Main", "log": "WeiDU.log",
        "chosen": [[EEEX, 1]], "game": "EET", "patch": "2.7", "version": "v1.0.0",
        "source": "EEex's page", "works_from": "v1.1.0", "kept": kept,
        "reason": "will not work on patch 2.7: it has no loader. v1.1.0 or later works"}], **more}


OUT = {"tp2": EEEX, "component": 1, "game": "EET", "mod": "EEex", "patch": "2.7", "version": "v1.0.0",
       "why": "it has no loader for 2.7", "source": "EEex's page", "works_from": "v1.1.0",
       "fits_now": False}


def handed(page):
    got = []
    page.takeOutWanted.connect(got.append)
    return got


def test_what_cannot_run_is_handed_to_the_window_to_take_out(qtbot, world):
    refusing(world, unfit())
    page = page_of(qtbot, world)
    got = page.handed
    qtbot.waitUntil(lambda: bool(got), timeout=5000)
    assert [item["chosen"] for item in got[0]] == [[[EEEX, 1]]] and len(got) == 1


@pytest.mark.parametrize("found, why", [
    (unfit(kept=True), "you put them back"),
    (unfit(notes_problem="selection-notes.json: not readable"), "not readable")])
def test_one_put_back_or_that_cannot_be_remembered_is_only_said(qtbot, world, found, why):
    refusing(world, found)
    page = page_of(qtbot, world, answers=(False,))
    got = page.handed
    qtbot.waitUntil(lambda: page.unfit_box.isVisibleTo(page), timeout=5000)
    assert got == [] and why in page.unfit_text.text() and "v1.1.0" in page.unfit_text.text()
    backed_up(world)
    page.refresh()
    settled(qtbot, page)
    run_to_end(qtbot, page)
    title, text = page.confirmed[-1]
    assert "despite a known issue" in title and "will not work on patch 2.7" in text


def test_one_the_game_has_already_is_not_taken_out(qtbot, world):
    refusing(world, unfit())
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: page._judging is None, timeout=5000)
    got = handed(page)
    page.progress = {"phases": [{"log": "WeiDU.log", "in": [("eeex", 1)]}]}
    page._judge()
    qtbot.waitUntil(lambda: page._judging is None, timeout=5000)
    assert got == [] and "in the game already" in page.unfit_text.text()
    assert "because the game has them already" in page.unfit_text.text()


def test_what_was_taken_out_is_listed_with_a_way_back(qtbot, world):
    refusing(world, {**refusals(), "taken_out": [OUT, {**OUT, "component": 2, "fits_now": True}]})
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: page.out_box.isVisibleTo(page), timeout=5000)
    said = "\n".join(label.text() for label in page.out_box.findChildren(type(page.unfit_text)))
    assert "it has no loader for 2.7" in said and "v1.1.0" in said and "EEex's page" in said
    assert said.count("It would work now") == 1
    back = []
    page.putBackWanted.connect(back.append)
    first = page.out_buttons[0]
    assert first.accessibleName() == "Put back EEex #1"
    first.click()
    assert back == [[OUT]]
    page._show_refusals(refusals())
    assert not page.out_box.isVisibleTo(page)


def test_a_backup_that_runs_meanwhile_only_delays_it(qtbot, world):
    """Review of ADR-0093: dropped, it was never tried again."""
    refusing(world, refusals())
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: page._judging is None, timeout=5000)
    got, release = handed(page), threading.Event()
    page._run(lambda: release.wait(20), lambda _done: None)
    page._show_refusals(unfit())
    page._hand_over(unfit())
    try:
        assert got == [] and "taken out when it ends" in page.unfit_text.text()
        assert "put them back" not in page.unfit_text.text() and not page.remove_unfit.isEnabled()
    finally:
        with qtbot.waitSignal(page.finished, timeout=5000):
            release.set()
    qtbot.waitUntil(lambda: bool(got), timeout=5000)
    assert len(got) == 1 and [item["chosen"] for item in got[0]] == [[[EEEX, 1]]]


def test_put_back_names_the_number_it_has_now(qtbot, world):
    refusing(world, refusals())
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: page._judging is None, timeout=5000)
    page._show_refusals({**refusals(), "taken_out": [{**OUT, "component": 0, "back": 1},
                                                     {**OUT, "component": 3, "back": None}]})
    said = "\n".join(label.text() for label in page.out_box.findChildren(type(page.unfit_text)))
    assert "In the copy here it is #1." in said and "has no such component" in said
    assert [button.accessibleName() for button in page.out_buttons] == ["Put back EEex #1"]


def test_after_a_no_to_the_question_what_cannot_run_is_taken_out(qtbot, world):
    """Install pressed before the page's own check had said it."""
    refusing(world, refusals())
    page = page_of(qtbot, world, answers=(False,))
    qtbot.waitUntil(lambda: page._judging is None, timeout=5000)
    backed_up(world)
    page.refresh()
    settled(qtbot, page)
    got = handed(page)
    refusing(world, {**refusals(1060), "unfit": unfit()["unfit"]})
    run_to_end(qtbot, page)
    qtbot.waitUntil(lambda: bool(got), timeout=5000)
    assert page.outcome is None and [item["chosen"] for item in got[0]] == [[[EEEX, 1]]]


@pytest.mark.parametrize("late", [False, True])
def test_after_a_yes_nothing_is_taken_out_though_the_install_fails(qtbot, world, late):
    """Second review of ADR-0093. `late`: the page's check ends after the yes."""
    refusing(world, refusals())
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: page._judging is None, timeout=5000)
    backed_up(world)
    page.refresh()
    settled(qtbot, page)
    got, release, during = handed(page), threading.Event(), []
    refusing(world, unfit())
    answer = page.services.refusals
    page.services.refusals = lambda *args: release.wait(20) and answer(*args)

    def fails(*_args, **_more):
        during.append(page.unfit_text.text())
        release.set()
        time.sleep(0.3)
        raise OSError("it does not start")
    page.services.start = fails
    page._judge()
    if not late:
        ask = page.confirm

        def confirm(*args):
            release.set()
            qtbot.wait(300)                          # the check ends before the answer
            return ask(*args)
        page.confirm = confirm
    run_to_end(qtbot, page)
    qtbot.wait(300)
    assert any("despite a known issue" in title for title, _text in page.confirmed)
    assert got == [] and page._judging is None and not page.running()
    assert "taken out when it ends" not in during[0] and "installed with them" in during[0]
    # the yes is remembered: the page entered again takes nothing out
    entry, = api.notes.taken_out(api._load_notes(page.project_dir))
    assert (entry.tp2, entry.component, entry.put_back) == (EEEX, 1, True)


def test_after_a_no_one_that_is_kept_is_not_said_to_wait(qtbot, world):
    refusing(world, refusals())
    page = page_of(qtbot, world, answers=(False,))
    qtbot.waitUntil(lambda: page._judging is None, timeout=5000)
    backed_up(world)
    page.refresh()
    settled(qtbot, page)
    refusing(world, {**refusals(1060), "unfit": unfit(kept=True)["unfit"]})
    run_to_end(qtbot, page)
    said = page.unfit_text.text()
    assert "you put them back" in said and "taken out when it ends" not in said


def test_on_the_native_linux_game_no_release_is_promised(qtbot, world):
    refusing(world, refusals())
    page = page_of(qtbot, world)
    qtbot.waitUntil(lambda: page._judging is None, timeout=5000)
    page._show_refusals({**refusals(), "taken_out": [{**OUT, "note": "It cannot start here."}]})
    said = "\n".join(label.text() for label in page.out_box.findChildren(type(page.unfit_text)))
    assert "It cannot start here." in said and "or later works" not in said


def test_the_output_is_in_sight_while_it_installs_in_a_low_window(qtbot, world, tmp_path):
    """Asked for before the page was laid out again, the area stopped short."""
    from iemod_fetch_gui.window import MainWindow
    backed_up(world)
    main = MainWindow(str(tmp_path), install=world["services"])
    qtbot.addWidget(main)
    main.stack.setCurrentIndex(4)
    main.show()
    main.resize(800, 420)
    page = main.install
    page.confirm = lambda *_a: True
    page.prepare("BG2EE", CHOSEN, {})
    settled(qtbot, page)
    qtbot.wait(20)
    page.view.to_top()

    def in_sight(widget):
        view = page.view.viewport()
        return view.rect().contains(widget.rect().translated(
            widget.mapTo(view, widget.rect().topLeft())))
    assert not in_sight(page.output)
    with qtbot.waitSignal(page.finished, timeout=30000):
        page.install()
        qtbot.waitUntil(lambda: page.running() and in_sight(page.output), timeout=10000)


@pytest.mark.parametrize("bigger", [1.0, 1.5])
def test_what_cannot_run_is_in_sight_in_the_question_on_a_small_screen(
        qtbot, world, monkeypatch, qapp, bigger):
    """The text scrolls there (room.hold): "Go on?" alone was in sight, with no
    word of what it was asked despite; macOS shows no title either."""
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QLabel, QMessageBox, QPlainTextEdit

    from iemod_fetch_gui import room
    usual, font = qapp.font(), qapp.font()
    font.setPointSizeF(font.pointSizeF() * bigger)
    qapp.setFont(font)
    try:
        monkeypatch.setattr(room, "available", lambda _w=None: QRect(0, 0, 640, 420))
        refusing(world, unfit(kept=True))
        page = page_of(qtbot, world)
        qtbot.waitUntil(lambda: page._judging is None, timeout=5000)
        backed_up(world)
        page.refresh()
        settled(qtbot, page)
        del page.confirm                             # the page's own
        seen = []

        def shown_box(box):
            box.show()
            qapp.processEvents()
            qapp.processEvents()
            seen.append((box, box.findChildren(QLabel, "always_seen")))
            return QMessageBox.StandardButton.No
        monkeypatch.setattr(QMessageBox, "exec", shown_box)
        run_to_end(qtbot, page)
        box, below = seen[-1]
        said = [line.text() for line in below]
        assert "EEex #1 will not work on patch 2.7" in " ".join(said)
        if said[-1] != "Go on?":                     # no room below: the text opens at it
            qtbot.wait(20)
            text = box.findChild(QPlainTextEdit)
            assert bigger > 1 and said[-1] == room.AT_END
            assert text.toPlainText().endswith("Go on?")
            assert text.viewport().rect().intersects(text.cursorRect())
        assert all(box.rect().contains(line.rect().translated(line.mapTo(box, line.rect().topLeft())))
                   for line in below)
        assert box.width() <= 640 and box.height() <= 420 - room.FRAME.height()
        box.close()
    finally:
        qapp.setFont(usual)


# ------------------------------------------------- the trial of 4.6.0 as a whole
UNREAD = "ERROR: parsing [ub/setup-ub.tp2]: Parsing.Parse_error"


def ended_with_0(*results):
    from types import SimpleNamespace
    return SimpleNamespace(ok=True, cancelled=False, returncode=0, results=[
        SimpleNamespace(key=(tp2, 0), name=name, status=status, note="", errors=errors)
        for tp2, name, status, errors in results])


@pytest.mark.parametrize("status, errors", [("not installed (errors)", [UNREAD]), ("not reached", [])])
def test_an_install_that_ends_with_0_without_a_mod_is_not_called_installed(qtbot, world, status, errors):
    """mod_installer goes on past a mod WeiDU cannot read, and ends with 0."""
    page = page_of(qtbot, world)
    page.services.launch = lambda *_a: pytest.fail("no advice on starting a game that lacks a mod")
    page._installed(ended_with_0(("s.tp2", "S", "skipped", []), ("ub.tp2", "UB", status, errors),
                                 ("c.tp2", "C", "installed", [])))
    said = page.summary.text()
    assert said.startswith("Not everything is in: 1 planned component(s) did not install. ub.tp2: UB (#0).")
    assert "Installed" not in said and (UNREAD in said) == bool(errors)
    assert ("WeiDU did not say why" in said) != bool(errors)
    assert "exit status 0" in said and "without 1 component(s), which WeiDU left out: s.tp2: S (#0)" in said
    assert "1 installed, 1 skipped" in said and not page.is_complete()
    assert "Once it is fixed: Install" in said and "It cannot resume" not in said
    noted = ended_with_0(("ub.tp2", "UB", "not installed (errors)", []))
    noted.results[0].note = "the debug file says it went in, but WeiDU.log does not list it"
    page._installed(noted)
    assert "The debug file says it went in" in page.summary.text()
    assert "did not say why" not in page.summary.text()
    page.services.progress = lambda *_a: {"state": "mismatch", "problem": "p", "phases": []}
    page._installed(ended_with_0(("ub.tp2", "UB", status, errors)))
    assert "It cannot resume: use" in page.summary.text() and "Once it is fixed" not in page.summary.text()


def test_the_page_the_record_and_the_timeline_name_the_same_component(qtbot, world, tmp_path):
    from iemod_fetch.results import Result
    from iemod_fetch.timeline import Timeline
    found = [Result(("s.tp2", 0), "S", "skipped", "why"), Result(("x.tp2", 0), "X", "not reached"),
             Result(("ub.tp2", 0), "UB", "not installed (errors)", errors=[UNREAD])]
    line = Timeline(str(tmp_path), lambda: 1e9)
    line.begin([(f.key, f.name) for f in found])
    record = line.end({"state": "ended", "returncode": 0}, found)["not_in"]
    page = page_of(qtbot, world)
    outcome = ended_with_0()
    outcome.results = found
    page._installed(outcome)
    said = page.summary.text()
    assert (record["count"], record["skipped"]) == (2, 1) and record["first"].startswith("x.tp2 #0")
    assert "2 planned component(s) did not install. x.tp2: X (#0)" in said and "ub.tp2: UB (#0)" in said


def test_the_report_does_not_take_the_place_of_what_the_install_came_to(qtbot, world):
    page = page_of(qtbot, world)
    page._installed(ended_with_0(("ub.tp2", "UB", "not installed (errors)", [UNREAD])))
    page.services.has_diagnostics = lambda _folder: True
    page.choose_report_path = lambda: "r.zip"
    page.services.diagnostics = lambda dest, *_a, **_k: {"path": dest, "files": [], "excluded": [],
                                                         "note": ""}
    with qtbot.waitSignal(page.finished, timeout=10000):
        page.save_report()
    assert UNREAD in page.summary.text()
    assert "Diagnostic report written: r.zip" in page.report_state.text()

    def refused(*_a, **_k):
        raise OSError("read-only")
    page.services.diagnostics = refused
    with qtbot.waitSignal(page.finished, timeout=10000):
        page.save_report()
    assert UNREAD in page.summary.text() and "read-only" in page.report_state.text()
    backed_up(world)
    page.refresh()
    settled(qtbot, page)
    run_to_end(qtbot, page)                          # another install: of the one before
    assert page.report_state.text() == ""


def made(world, name, created, holds=0):
    """A backup of the world's game, newer than those there."""
    path = f"{world['game']}-{name}"
    world["state"]["backups"].insert(0, {"path": path, "created": created, "files": 1,
                                         "game_dir": str(world["game"])})
    world["state"].setdefault("holds", {})[path] = holds
    return path


def after_an_install(world, state, **more):
    world["state"]["changed"] = ["one"]
    world["services"].progress = lambda *_a: {
        "state": state, "done": 1, "total": 2, "skipped": 0, "problem": "the game has x", "phases": [],
        "ran_in": [str(world["game"])], **more}


@pytest.mark.parametrize("state", ["partial", "mismatch", "finished"])
def test_the_backup_to_go_back_to_is_the_one_without_mods(qtbot, world, state):
    """One made between an install that stopped and its resume holds mods."""
    before = made(world, "before", "2026-10-24T08:00")
    made(world, "first stop", "2026-10-24T08:30", holds=1)
    between = made(world, "between", "2026-10-24T09:00", holds=3)
    after_an_install(world, state)
    page = page_of(qtbot, world)
    text = page.backup_state[str(world["game"])].text()
    assert f"{before} - before the" in text and "goes back to before it" in text
    assert "by hand too, is gone" in text and "make a new backup" not in text
    assert "the backup of 2026-10-24T09:00 already holds 3 component(s)" in text and between not in text
    assert page.backed_up == ({str(world["game"]): before} if state == "partial" else {})
    if state == "mismatch":                          # said once, and nothing else would help
        shown = page.resume_state.text() + page.needs.text()
        assert shown.count("the game has x") == 1 and "no backup of" not in shown
        assert not page.install_button.isEnabled() and "the game has x" in page.install_button.toolTip()


@pytest.mark.parametrize("state", ["partial", "finished"])
def test_a_backup_with_mods_is_not_said_to_be_from_before(qtbot, world, state):
    only = made(world, "between", "2026-10-24T09:00", holds=3)
    after_an_install(world, state)
    page = page_of(qtbot, world)
    text = page.backup_state[str(world["game"])].text()
    assert f"{only} - it already holds 3 component(s)" in text
    assert "goes back to how the game was then, with those mods" in text and "before the" not in text
    assert "make a new backup" not in text
    world["services"].backup_mods = lambda _path: {"components": 0, "traces": ["setup-x.tp2"]}
    page.refresh()                                   # no log, and still not from before any mod
    settled(qtbot, page)
    assert "it already holds what mods leave" in page.backup_state[str(world["game"])].text()
    world["services"].backup_mods = lambda _path: 1 / 0
    page.refresh()
    settled(qtbot, page)
    assert "it cannot be read" in page.backup_state[str(world["game"])].text()


def test_a_backup_just_made_of_a_game_with_mods_names_the_one_from_before(qtbot, world):
    before = made(world, "before", "2026-10-24T08:00")
    made(world, "between", "2026-10-24T09:00", holds=3)
    after_an_install(world, "partial")
    world["state"]["changed"] = []
    page = page_of(qtbot, world)
    text = page.backup_state[str(world["game"])].text()
    assert "the game is as it was then; it already holds 3 component(s)" in text
    assert f"to go back to before the install that stopped: the backup of 2026-10-24T08:00, {before}" in text
    assert page.backed_up == {str(world["game"]): before}


def test_another_game_folder_than_the_last_runs_is_not_said_installed(qtbot, world):
    made(world, "before", "2026-10-24T08:00")
    after_an_install(world, "finished", ran_in=["/elsewhere"])
    text = page_of(qtbot, world).backup_state[str(world["game"])].text()
    assert "the last install" not in text and "make a new backup" in text


def test_the_copy_the_game_has_is_the_one_to_correct(qtbot, world, monkeypatch):
    """Measured: mod_installer does not copy a mod the game has already."""
    backed_up(world)
    monkeypatch.setenv("FAKE_FAIL", "setup-ub.tp2#0")
    page = page_of(qtbot, world)
    run_to_end(qtbot, page)
    assert "Once it is fixed: Install" in page.summary.text()        # the fake copies nothing
    settled(qtbot, page)
    (world["game"] / "UB").mkdir()
    (world["game"] / "WeiDU.log").unlink(missing_ok=True)
    run_to_end(qtbot, page)                          # nothing in yet, and copied all the same
    said = page.summary.text()
    assert "Once it is fixed, Install starts it again" in said and "correct its copy in the game" in said
    settled(qtbot, page)
    world["state"]["plan_lines"] = ["~UB/SETUP-UB.TP2~ #0 #10 // y", "~UB/SETUP-UB.TP2~ #0 #0 // x"]
    run_to_end(qtbot, page)
    said = page.summary.text()
    assert page.progress["state"] == "partial"
    assert "Once it is fixed, Install resumes from there" in said    # whatever the cause is
    told = said.split("correct its copy in the game, ")[1].split(": a new download does not change it")[0]
    assert os.path.normcase(told) == os.path.normcase(str(world["game"] / "UB")) or \
        os.path.samefile(told, world["game"] / "UB")
    assert "If it is the mod that has to be corrected" in said and "take that folder out" not in said
    settled(qtbot, page)
    page._held = {path: {"holds": "already holds 1 component(s)", "traces": ["ub/setup-ub.tp2"]}
                  for path in page.backed_up.values()}                # the backup has the folder too
    page._installed(page.outcome)
    said = page.summary.text()
    assert "take that folder out of the game, which the backup has too, and install again" in said
    way_back = said.split("For a new download to be used, ")[1]
    assert way_back.startswith(f'use "{RESTORE}", take that folder'), way_back    # named once, above
    assert f"{world['game']}-backup (it already holds 1 component(s))" in said


def test_where_it_stopped_is_named_though_weidu_said_no_error(qtbot, world):
    from types import SimpleNamespace
    page = page_of(qtbot, world)
    killed = SimpleNamespace(key=("b.tp2", 0), name="B", status="not reached",
                             note="WeiDU ended while it was installing it", errors=[])
    page._installed(SimpleNamespace(ok=False, cancelled=False, returncode=1, results=[killed],
                                    stopped=killed, why="exit"))
    assert page.summary.text().startswith("Not installed: b.tp2: B (#0). WeiDU ended while it was installing it.")
    killed.note = ""
    page._installed(SimpleNamespace(ok=False, cancelled=False, returncode=1, results=[killed],
                                    stopped=killed, why="Failed to find mod"))
    assert page.summary.text().startswith("Not installed: b.tp2: B (#0). Failed to find mod.")


# ------------------------------------------------- EET without its end
CORE, END = ("EET/EET.tp2", 0), ("EET_end/EET_end.tp2", 0)


def test_eet_without_its_end_is_said_above_all_and_asked_apart(qtbot, world):
    """The question is its own, and No is its default (it has details)."""
    backed_up(world)
    page = page_of(qtbot, world, answers=(False,))
    assert page.end_box.isHidden()
    asked = []
    page.endWanted.connect(lambda: asked.append(True))
    page.prepare("BG2EE", [CORE], {})
    settled(qtbot, page)
    assert not page.end_box.isHidden() and "EET_end" in page.end_text.text()
    assert page.layout().indexOf(page.end_box) < page.layout().indexOf(page.stops_box)
    page.add_eet_end.click()
    assert asked == [True] and page.confirmed == []
    run_to_end(qtbot, page)                             # No: nothing was installed
    assert [title for title, _text in page.confirmed] == ["Install without EET_end"]
    assert page.details[0] and page.outcome is None and "Add EET_end" in page.summary.text()
    settled(qtbot, page)
    run_to_end(qtbot, page)                             # Yes: "I do it later"
    assert [title for title, _text in page.confirmed[1:]] == ["Install without EET_end",
                                                             "Install"]
    assert "EET_end" not in page.confirmed[2][1]        # said once
    page.prepare("BG2EE", [CORE, END], {})
    assert page.end_box.isHidden()


@pytest.mark.parametrize("here", [True, False])
def test_the_window_adds_eet_end_from_the_install_page(qtbot, world, monkeypatch, here):
    from iemod_fetch_gui.window import MainWindow

    from .test_presets import eet_mods
    main = MainWindow(str(world["tmp"]), load=lambda game, project: [],
                      check=lambda *a: {}, install=world["services"])
    qtbot.addWidget(main)
    main.mods.game = "EET"
    main.mods._fill(eet_mods())
    main.mods._tick_only({CORE})
    main.mods._count()
    planned, prepared = [], []
    monkeypatch.setattr(main.order, "start", lambda game, chosen, labels, _came: planned.append(chosen))
    monkeypatch.setattr(main.download, "prepare", prepared.append)
    if here:
        (world["tmp"] / "Mods" / "EET_end").mkdir(parents=True)
        (world["tmp"] / "Mods" / "EET_end" / "EET_end.tp2").write_text("BEGIN ~x~")
    main.install.prepare("EET", main.mods.chosen(), {})
    main.stack.setCurrentIndex(4)
    main.install.add_eet_end.click()
    assert sorted(planned[0]) == [CORE, END]
    saved = api.load_selection(str(world["tmp"] / api.SELECTION_FILE))
    assert {(c.tp2, c.component) for i in saved.installs for c in i.components} == {CORE, END}
    # what is not downloaded yet is downloaded first
    assert main.current == (4 if here else 3) and len(prepared) == (0 if here else 1)
    assert main.install.end_box.isHidden() == here
    settled(qtbot, main.install)


def test_what_is_kept_and_not_planned_is_said_before_installing(qtbot, world):
    """Its mod may even have been downloaded: the install went on without a word."""
    backed_up(world)
    page = page_of(qtbot, world, answers=(False,))
    assert page.absent_box.isHidden()
    page.prepare("BG2EE", CHOSEN, {}, None, ["x/x.tp2 #3 (Its name)"])
    settled(qtbot, page)
    assert not page.absent_box.isHidden() and "x/x.tp2 #3 (Its name)" in page.absent_text.text()
    run_to_end(qtbot, page)
    question = page.confirmed[-1][1]
    assert "will not be installed: x/x.tp2 #3 (Its name)" in question and "1 chosen component(s)" in question
    assert "going to be installed:\nx/x.tp2 #3 (Its name)" in page.details[-1]
    asked = []
    page.forgetWanted.connect(lambda: asked.append(True))
    page.forget_absent.click()
    assert asked == [True]
    page.tell_absent([])
    assert page.absent_box.isHidden()


def test_a_list_read_badly_once_is_said_on_the_page_of_the_install(qtbot, world, monkeypatch):
    from iemod_fetch_gui.window import MainWindow

    from .test_mods import MODS, TP2
    (world["tmp"] / api.SELECTION_FILE).write_text(json.dumps({"schema_version": 1, "installs": [
        {"game": "EET", "components": [{"tp2": TP2, "component": 0, "label": "R"},
                                       {"tp2": "ToD/ToD.tp2", "component": 0, "label": "Tower"}]}]}))
    main = MainWindow(str(world["tmp"]), load=lambda *_: json.loads(json.dumps(MODS)),
                      check=lambda *a: {}, install=world["services"])
    qtbot.addWidget(main)
    monkeypatch.setattr(main.order, "start", lambda *a: None)
    with qtbot.waitSignal(main.mods.loaded, timeout=5000):
        main.mods.start("EET")
    main.stack.setCurrentIndex(3)
    monkeypatch.setattr(main.download, "is_complete", lambda: True)
    main.go_next()
    assert main.current == 4 and "ToD/ToD.tp2 #0 (Tower)" in main.install.absent_text.text()
    settled(qtbot, main.install)
    main.install.forget_absent.click()
    assert main.install.absent_box.isHidden() and main.mods.absent() == []
    assert "ToD" not in (world["tmp"] / api.SELECTION_FILE).read_text()


def test_an_installation_left_at_work_is_waited_for_and_then_gone_on_with(qtbot, world, monkeypatch):
    """The program was killed, mod_installer goes on alone: not "stopped half-way,
    restore", and no second one beside it (review of #247)."""
    from iemod_fetch_gui.pages import install as module
    monkeypatch.setattr(module, "AGAIN_MS", 20)
    backed_up(world)
    done = {"state": "partial", "done": 1, "total": 2, "phases": [], "problem": None}
    said = [{"state": "working", "at_work": ["/x/mod_installer (pid 7)"], "phases": []}] * 3
    world["services"].progress = lambda _plan, _games: said.pop() if said else done
    looked, real = [], world["services"].backups
    world["services"].backups = lambda folder: looked.append(len(said)) or real(folder)
    page = page_of(qtbot, world)
    assert "still at work on these games: /x/mod_installer (pid 7)" in page.resume_state.text()
    assert "Restore" not in page.resume_state.text()
    assert "waiting for an answer nobody can give now: restart" in page.resume_state.text()
    assert not page.install_button.isEnabled() and "wait for it to end" in page.needs.text()
    assert "backup" not in page.needs.text()            # a copy of a game that is changing
    assert not any(button.isEnabled() for button in page.backup_button.values())
    qtbot.waitUntil(lambda: "An install stopped here: 1 of 2" in page.resume_state.text(),
                    timeout=5000)
    settled(qtbot, page)
    assert page.install_button.isEnabled() and not page._again.isActive()
    assert all(button.isEnabled() for button in page.backup_button.values())
    assert looked[-1] == 0                  # the game is another now: its backup looked at anew
