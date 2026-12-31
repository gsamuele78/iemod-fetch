"""
The diagnostic zip (GUI-AUDIT M8 item 53a, ADR-0073), after an install played
by tests/data/fake_mod_installer.py on a computer with an invented user,
computer name and home folder: none of them is left in it, in any file or
name; what the player would have attached by hand holds them all.
"""
import io
import json
import logging
import os
import shutil
import sys
import zipfile

import pytest

from iemod_fetch import api, applog, cli, diagnostics, redact
from iemod_fetch.install_run import Journal

HERE = os.path.dirname(__file__)
FAKE = os.path.join(HERE, "data", "fake_mod_installer.py")
USER, HOST = "zaphodx", "trillian-pc"


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A project in the player's home: a game with an older debug log, mods, a
    plan, and a mod_installer that prints the player's paths."""
    home = tmp_path / "home" / USER
    project, game, mods = home / "project", home / "games" / "bg2ee", home / "project" / "Mods"
    plan = project / "install-plan"
    for folder in (game, mods / "ub", plan):
        folder.mkdir(parents=True)
    for name, value in (("HOME", str(home)), ("USERPROFILE", str(home)), ("USER", USER),
                        ("LOGNAME", USER), ("USERNAME", USER), ("COMPUTERNAME", HOST),
                        ("HOSTNAME", HOST)):
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(diagnostics.socket, "gethostname", lambda: HOST)
    monkeypatch.setattr(diagnostics.platform, "node", lambda: HOST)
    (game / "chitin.key").write_text("")
    (game / "WSETUP.DEBUG").write_text(f"AN EARLIER RUN in {home}\n" * 50)
    (project / "iemod-fetch.ini").write_text(
        f"[iemod-fetch]\nbg2ee_dir = {game}\ntarget = Mods\n"
        "[iemod-fetch-gui]\ngame = BG2EE\n", encoding="utf-8")
    (project / "selection.json").write_text(
        json.dumps({"note": f"by {USER}", "path": str(mods)}), encoding="utf-8")
    (plan / "WeiDU.log").write_text("~UB/SETUP-UB.TP2~ #0 #0 // Restorations: v30\n")
    if os.name == "nt":
        program = tmp_path / "mod_installer.cmd"
        program.write_text(f'@"{sys.executable}" "{FAKE}" %*\r\n')
    else:
        program = tmp_path / "mod_installer"
        program.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
        program.chmod(0o755)
    monkeypatch.setenv("FAKE_ECHO_ENV", "LEAKY")
    monkeypatch.setenv("LEAKY", f"reading {home}{os.sep}x of {USER}@{HOST}")
    return {"home": home, "project": project, "game": game, "mods": mods, "plan": plan,
            "program": str(program), "out": tmp_path / "report.zip"}


def install(world):
    run = api.start_install(str(world["plan"]), {"BG2EE": str(world["game"])},
                            str(world["mods"]), world["program"], weidu=world["program"],
                            ask=lambda _q, _b: None, quiet_s=0.3)
    outcome = run.run()
    # what WeiDU adds, as Windows programs may write it too
    with open(world["game"] / "WSETUP.DEBUG", "ab") as fh:
        fh.write(f"THIS RUN Z:{world['home']}\\y C:\\Users\\{USER.upper()}\\z\n".encode())
        fh.write(f"wide {world['home']} on {HOST.upper()}\n".encode("utf-16-le"))
    return outcome


def leaks(data: bytes, home) -> list[str]:
    text = data.decode("utf-8", "replace").replace("\0", "").casefold()
    return [word for word in (USER, HOST, str(home).casefold()) if word in text]


def entries(path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_nothing_that_names_the_player_is_in_the_zip(world):
    assert install(world).ok
    # the measurement: what the real-test guide's script collects names the player
    raw = b"".join(path.read_bytes() for path in
                   (world["plan"] / "output.log", world["game"] / "WSETUP.DEBUG",
                    world["project"] / "selection.json", world["plan"] / "run.json"))
    assert leaks(raw, world["home"]) == [USER, HOST, str(world["home"]).casefold()]

    done = api.write_diagnostics(str(world["out"]), str(world["project"]))
    found = entries(world["out"])
    assert {name: leaks(name.encode() + data, world["home"])
            for name, data in found.items() if leaks(name.encode() + data, world["home"])} == {}
    assert {"report.md", "manifest.json", "output.log", "plan/run.json", "plan/results.json",
            "plan/WeiDU.log", "selection.json", "games/BG2EE/WeiDU.log",
            "games/BG2EE/WSETUP.DEBUG"} <= set(found)
    assert done["redactions"] > 0 and done["bytes"] == os.path.getsize(world["out"])
    debug = found["games/BG2EE/WSETUP.DEBUG"].decode()
    assert "THIS RUN" in debug and "AN EARLIER RUN" not in debug      # this run's part
    assert "<HOME>" in found["output.log"].decode() or "<PROJECT>" in debug + str(found)


def test_the_report_says_to_check_it_and_what_happened(world):
    install(world)
    api.write_diagnostics(str(world["out"]), str(world["project"]))
    found = entries(world["out"])
    report = found["report.md"].decode()
    assert report.index("Check the zip before you attach it") < report.index("## Versions")
    assert "- state: ended" in report and "- exit code: 0" in report
    assert "1 installed" in report
    assert "| setup-ub.tp2 #0 " in report
    assert "None" not in report.split("## Components")[1]
    versions = json.loads(found["manifest.json"])["versions"]
    assert versions["iemod-fetch"] and versions["os"] and versions["packaging"]
    run = json.loads(found["plan/run.json"])
    assert run["seconds"] >= 0 and run["batches"][0]["batch"] == ["setup-ub.tp2 #0"]


def test_with_nothing_hidden_no_file_that_names_the_player_is_in_the_zip(
        world, monkeypatch):
    install(world)
    monkeypatch.setattr(redact.Redactor, "text", lambda _self, text: text)
    done = api.write_diagnostics(str(world["out"]), str(world["project"]))
    said = dict(done["excluded"])
    assert "name:USER" in said["output.log"] and "path:HOME" in said["output.log"]
    assert "were left out" in done["note"]
    for name, data in entries(world["out"]).items():
        assert leaks(data, world["home"]) == [], name


def test_one_file_with_a_name_left_stays_out_and_the_rest_is_written(world, monkeypatch):
    """One line of a mod refused the whole report, and there was none to send (review of #266)."""
    install(world)
    real = redact.Redactor.text
    with open(world["plan"] / "output.log", "a", encoding="utf-8") as fh:
        fh.write(f"a line that is missed: {USER}\n")
    monkeypatch.setattr(redact.Redactor, "text", lambda self, text: (
        text if "that is missed" in text else real(self, text)))
    done = api.write_diagnostics(str(world["out"]), str(world["project"]))
    found = entries(world["out"])
    assert "plan/run.json" in found and "output.log" not in found
    assert [n for n, why in done["excluded"] if "names you" in why] == ["output.log"]
    report = found["report.md"].decode()
    assert "## Left out" in report and "- `output.log`: something that names you was still in it (" in report
    assert "name:USER" in report
    assert "output.log" in str(json.loads(found["manifest.json"])["excluded"])
    for name, data in found.items():
        assert leaks(data, world["home"]) == [], name


def test_a_computer_named_like_the_system_keeps_the_systems_name(world, monkeypatch):
    monkeypatch.setattr(diagnostics, "system_name", lambda: "Fedora Linux 44, Linux 6.18")
    install(world)
    monkeypatch.setattr(diagnostics.socket, "gethostname", lambda: "fedora")
    with open(world["plan"] / "output.log", "a") as fh:
        fh.write("on fedora\n")
    api.write_diagnostics(str(world["out"]), str(world["project"]))
    found = entries(world["out"])
    assert b"on <HOST>" in found["output.log"]
    assert "Fedora Linux 44" in found["report.md"].decode()


def test_an_install_run_by_the_scripts_is_reported_from_weidu_log(world):
    """No run.json, no output: a --plan-order folder and the games."""
    folder = world["home"] / "order"
    folder.mkdir()
    (folder / "WeiDU.log").write_text("~UB/SETUP-UB.TP2~ #0 #0 // Restorations: v30\n")
    (world["game"] / "WeiDU.log").write_text(
        "~UB/SETUP-UB.TP2~ #0 #0 // Restorations: v30\n")
    out = io.StringIO()
    code = cli.main(["--diagnostics", str(world["out"]), "--project", str(folder),
                     "--bg2ee-dir", str(world["game"])], stream=out)
    assert code == 0 and "nothing was sent" in out.getvalue()
    report = entries(world["out"])["report.md"].decode()
    assert "No record of a run" in report and "WeiDU.log only" in report
    assert "1 installed" in report and "| setup-ub.tp2 #0 " in report


def test_with_no_plan_there_is_nothing_to_report(tmp_path, capsys):
    assert cli.main(["--diagnostics", str(tmp_path / "r.zip"),
                     "--project", str(tmp_path)]) == 2
    assert "nothing to report" in capsys.readouterr().err
    assert not (tmp_path / "r.zip").exists()


@pytest.mark.parametrize("end", ["\n", "\r\n"])
def test_a_long_log_keeps_its_start_and_end_at_whole_lines(tmp_path, end):
    path = tmp_path / "long.log"
    path.write_bytes("".join(f"line {n:05d} /home/{USER}/x{end}"
                             for n in range(2000)).encode())
    text, cut = diagnostics._read(diagnostics.Source("long.log", str(path), head=300,
                                                     tail=300), lambda text: text)
    assert cut > 0 and text.startswith("line 00000")
    assert text.endswith(f"01999 /home/{USER}/x{end}")
    assert all(line.startswith(("line ", "[... ")) and line.endswith(("/x", "...]"))
               for line in text.splitlines())


def test_the_run_record_stays_bounded(tmp_path):
    """output.log never grows past its limit, and one earlier run is kept."""
    for run in range(4):
        journal = Journal(str(tmp_path), limit=2000)
        journal.start()
        for n in range(500):
            journal.line(f"run {run} line {n}")
        journal.end("ended", returncode=0)
    assert sorted(os.listdir(tmp_path)) == ["output.log", "output.previous.log", "run.json",
                                             "timeline.log", "timeline.previous.log"]
    for name, run in (("output.log", 3), ("output.previous.log", 2)):
        text = (tmp_path / name).read_text()
        assert len(text) <= 2100 and f"run {run} line 499" in text
        assert f"run {run - 1}" not in text


def test_a_record_that_cannot_be_written_stops_nothing(tmp_path):
    journal = Journal(str(tmp_path / "no" / "such"))
    journal.start()
    journal.line("x")
    journal.batch((("a.tp2", 0),))
    journal.end("ended")


# ------------------------------------------- the independent review of #171
def test_a_turkish_name_in_weidus_code_page_is_not_in_the_zip(world, monkeypatch):
    monkeypatch.setenv("USER", "Şükrü")
    monkeypatch.setenv("LOGNAME", "Şükrü")
    install(world)
    with open(world["game"] / "WSETUP.DEBUG", "ab") as fh:
        fh.write(f"Copying {world['home'].parent}/Oyunlar Şükrü/x for Şükrü Yılmaz\n"
                 .encode("cp1254"))
    api.write_diagnostics(str(world["out"]), str(world["project"]))
    debug = entries(world["out"])["games/BG2EE/WSETUP.DEBUG"].decode()
    assert not [form for form in ("Şükrü", "Þükrü") if form in debug], debug


def test_a_kernel_named_after_the_user_is_cleaned_in_the_versions(world, monkeypatch):
    monkeypatch.setattr(diagnostics, "system_name",
                        lambda: f"Fedora Linux 44, Linux 6.12.1-{USER}-custom")
    install(world)
    api.write_diagnostics(str(world["out"]), str(world["project"]))
    found = entries(world["out"])
    assert not [name for name, data in found.items() if USER.encode() in data.lower()]
    assert "6.12.1-<USER>-custom" in json.loads(found["manifest.json"])["versions"]["os"]


@pytest.mark.skipif(sys.platform == "win32", reason="links need a privilege")
def test_a_link_leading_elsewhere_is_not_followed(world, tmp_path):
    install(world)
    key = tmp_path / "id_rsa"
    key.write_text("-----BEGIN PRIVATE KEY-----\nsecret\n")
    for victim in (world["project"] / "decisions.json", world["game"] / "WeiDU.log"):
        victim.unlink(missing_ok=True)
        victim.symlink_to(key)
    done = api.write_diagnostics(str(world["out"]), str(world["project"]))
    assert not [n for n, data in entries(world["out"]).items() if b"PRIVATE KEY" in data]
    assert {n for n, why in done["excluded"] if "link" in why} == {
        "decisions.json", "games/BG2EE/WeiDU.log"}


def test_one_very_long_line_keeps_its_end(tmp_path):
    path = tmp_path / "one.log"
    path.write_text("x " * 4000 + f"/home/{USER}/end")
    text, cut = diagnostics._read(diagnostics.Source("one.log", str(path), tail=300),
                                  redact.Redactor(redact.Identity(users=(USER,))).text)
    assert text.endswith("/home/<USER>/<ELSEWHERE>") and cut > 7000


def test_a_folder_that_takes_no_second_file_gets_the_zip_in_place(world, monkeypatch):
    install(world)

    def refuse(*_a, **_k):
        raise PermissionError(1, "not here")
    monkeypatch.setattr(diagnostics, "replace", refuse)
    api.write_diagnostics(str(world["out"]), str(world["project"]))
    assert "report.md" in entries(world["out"])
    assert list(world["out"].parent.glob("*.zip")) == [world["out"]]


def test_a_user_called_like_a_file_keeps_the_zips_names(world, monkeypatch):
    for name in ("USER", "LOGNAME", "USERNAME"):
        monkeypatch.setenv(name, "plan")
    install(world)
    api.write_diagnostics(str(world["out"]), str(world["project"]))
    assert "plan/run.json" in entries(world["out"])


def test_the_report_opens_with_the_warning_and_eet_is_bg2ee(world):
    install(world)
    api.write_diagnostics(str(world["out"]), str(world["project"]))
    assert entries(world["out"])["report.md"].startswith(b"**Check the zip")
    assert diagnostics.LABELS["EET"] == diagnostics.LABELS["BG2EE"] == "GAME_BG2EE"


@pytest.mark.parametrize("extra, said", [
    (["--check-only"], "--check-only"), (["-w", "WeiDU.log"], "--weidu-log")])
def test_diagnostics_goes_alone(world, capsys, extra, said):
    assert cli.main(["--diagnostics", str(world["out"]), "--project",
                     str(world["project"]), *extra]) == 2
    assert said in capsys.readouterr().err and not world["out"].exists()


def test_the_zip_is_not_overwritten_without_force(world, capsys):
    install(world)
    world["out"].write_text("mine")
    argv = ["--diagnostics", str(world["out"]), "--project", str(world["project"])]
    assert cli.main(argv, stream=io.StringIO()) == 2
    assert "--force" in capsys.readouterr().err and world["out"].read_text() == "mine"
    assert cli.main([*argv, "--force"], stream=io.StringIO()) == 0


def test_project_without_diagnostics_is_refused(capsys):
    assert cli.main(["--project", "x"]) == 2
    assert "--diagnostics" in capsys.readouterr().err


def test_a_run_that_never_starts_keeps_the_previous_output(tmp_path):
    (tmp_path / "output.log").write_text("last run")
    (tmp_path / "output.previous.log").write_text("the one before")
    Journal(str(tmp_path)).not_started()
    assert (tmp_path / "output.log").read_text() == "last run"
    assert (tmp_path / "output.previous.log").read_text() == "the one before"
    assert json.loads((tmp_path / "run.json").read_text())["state"] == "not started"


# ------------------------------------------- the second review of #171
def test_the_computers_code_page_reaches_the_redaction(world, monkeypatch):
    for name in ("USER", "LOGNAME", "USERNAME"):
        monkeypatch.setenv(name, "Борис")
    monkeypatch.setattr(diagnostics.locale, "getencoding", lambda: "cp1251")
    install(world)
    with open(world["game"] / "WSETUP.DEBUG", "ab") as fh:
        fh.write("made by Борис\n".encode("cp866"))          # the console's page
    api.write_diagnostics(str(world["out"]), str(world["project"]))
    debug = entries(world["out"])["games/BG2EE/WSETUP.DEBUG"].decode()
    assert "made by <USER>" in debug, debug


def test_a_version_left_uncleaned_is_caught(world, monkeypatch):
    monkeypatch.setattr(diagnostics, "system_name", lambda: f"Linux 6.12-{USER}")
    install(world)
    monkeypatch.setattr(redact.Redactor, "text", lambda _self, text: text)
    with pytest.raises(diagnostics.LeftOver, match="the versions: name:USER"):
        api.write_diagnostics(str(world["out"]), str(world["project"]))


@pytest.mark.skipif(sys.platform == "win32", reason="os.link needs NTFS rights there")
def test_a_hard_link_to_a_file_elsewhere_is_left_out(world, tmp_path):
    install(world)
    key = tmp_path / "id_rsa"
    key.write_text("-----BEGIN PRIVATE KEY-----\n")
    victim = world["project"] / "decisions.json"
    os.link(key, victim)
    done = api.write_diagnostics(str(world["out"]), str(world["project"]))
    assert not [n for n, data in entries(world["out"]).items() if b"PRIVATE KEY" in data]
    assert [n for n, why in done["excluded"] if "link" in why] == ["decisions.json"]


def test_no_project_has_nothing_to_report(world, monkeypatch):
    monkeypatch.chdir(world["project"])          # a plan in the current folder
    assert api.has_diagnostics(str(world["project"])) and not api.has_diagnostics("")


def test_the_applications_log_goes_in_without_the_players_names(world):
    """ADR-0080: the log, redacted as it was written and looked at again."""
    import logging
    api.start_log("test")
    logging.getLogger("iemod_fetch.net").info("%s asked from %s", USER, world["home"])
    assert install(world).ok
    api.write_diagnostics(str(world["out"]), str(world["project"]))
    said = entries(world["out"])["app/iemod-fetch.log"]
    assert b"iemod_fetch.command" in said and b"<USER> asked" in said
    assert b"question" in said or b"install: " in said
    assert leaks(said, world["home"]) == []


def test_no_folder_of_this_computer_is_in_the_report_wherever_it_is(world, monkeypatch, tmp_path):
    """The trial of 4.6.0: the game was <GAME_BG2EE>, and beside it its backup's
    whole path. Each folder of a real install on another disk, of a person's
    name: none of the zip's files has any, nor any path of this test."""
    disk = tmp_path / "media" / "Slartibartfast"
    game, cache, tools = disk / "bg2ee", disk / "cache", disk / "tools"
    shutil.copytree(world["game"], game)
    tools.mkdir()
    program = shutil.copy(world["program"], tools)
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    monkeypatch.setenv("XDG_STATE_HOME", str(disk / "state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(disk / "share"))
    monkeypatch.setenv("IEMOD_FETCH_LOG_DIR", str(disk / "state" / "logs"))
    (world["project"] / "iemod-fetch.ini").write_text(
        f"[iemod-fetch]\nbg2ee_dir = {game}\ntarget = {disk / 'my mods'}\n"
        "[iemod-fetch-gui]\ngame = BG2EE\n",
        encoding="utf-8")
    api.start_log("test", [], {})
    api.note_folders({"FOLDER": "/x"})                  # chosen once in a file dialog
    api.load_project(str(world["project"]))             # as the first page does
    try:
        kept = api.backup_game(str(game))
        log = logging.getLogger("iemod_fetch.test")
        log.info("Backed up %s to %s", game, kept)
        log.info("kept in %s", cache / "iemod-fetch" / "tools")
        log.info("%s, %s, %s", disk / "state" / "x", disk / "share" / "x", disk / "my mods")
        api.find_tools(program, program, str(cache / "iemod-fetch" / "tools"))
        monkeypatch.setenv("LEAKY", f"[{tools}{os.sep}weidu] in {game} and {kept}")
        assert api.start_install(str(world["plan"]), {"BG2EE": str(game)}, str(world["mods"]), program,
                                 weidu=program, ask=lambda *_: None, quiet_s=0.3).run().ok
    finally:
        applog.stop()
    applog._folders.clear()                             # the program was closed since
    api.write_diagnostics(str(world["out"]), str(world["project"]))
    found = {name: data.decode("utf-8") for name, data in entries(world["out"]).items()}
    assert "app/iemod-fetch.log" in found
    for name, text in found.items():
        flat = text.replace("\\\\", "\\").casefold()
        assert "slartibartfast" not in flat, name
        assert str(tmp_path).casefold() not in flat, name
        assert USER not in flat and HOST not in flat, name
    assert "<BACKUPS_BG2EE>" in found["app/iemod-fetch.log"] and "<CACHE>" in found["app/iemod-fetch.log"]
    assert "<PROGRAMS>" in found["output.log"] and "<BACKUPS_BG2EE>" in found["output.log"]
    said = found["app/iemod-fetch.log"].replace("\\", "/")
    assert "<STATE>/x, <DATA>/x, <MODS>" in said


def test_the_programs_of_a_run_are_named_for_what_they_are_when_it_is_told_at_once(world, tmp_path):
    """Known since the program began, whatever run.json keeps."""
    api.find_tools(world["program"], world["program"], str(tmp_path / "Slartibartfast"))
    try:
        install(world)
        with open(world["plan"] / "output.log", "a") as fh:
            fh.write(f"old {tmp_path / 'Slartibartfast' / 'weidu'}\n")
        api.write_diagnostics(str(world["out"]), str(world["project"]))
        said = entries(world["out"])["output.log"].replace(b"\\", b"/")
        assert b"old <PROGRAMS>/weidu" in said
    finally:
        applog._folders.clear()


def test_folders_of_another_time_and_ones_nobody_knows_are_hidden(world, tmp_path, monkeypatch):
    """The game chosen anew since, what 7-Zip was given, the command line's files, a
    temporary folder, a mod's own words (review of #254): not one is told."""
    spy = tmp_path / "mnt" / "Ford Prefect Slartibartfast"
    old, tools = spy / "old bg2ee", spy / "my tools"
    shutil.copytree(world["game"], old)
    tools.mkdir()
    program = shutil.copy(world["program"], tools)
    lines = [f"7z x '-o{spy}/my mods/.staging/a b' -y", f"--manifest={spy}/m.json, '--log={spy}/a b'",
             f"PermissionError: [Errno 13] Permission denied: '{spy}/tmp x/y z'",
             f"cannot open {spy}/x.itm to override/x.itm", f"~{spy}/a.tp2~", f"file://{spy}/z",
             json.dumps({"p": f"D:\\Slartibartfast it\\{USER}\\x y"}), r"\\\\nas-slartibartfast\bg\x"]
    monkeypatch.setenv("LEAKY", " | ".join(lines))
    games = {"BG2EE": str(old)}
    for _run in range(2):                               # the one before is in the zip too
        with open(old / "WeiDU.log", "w") as fh:
            fh.write("")
        assert api.start_install(str(world["plan"]), games, str(world["mods"]), program, weidu=program,
                                 ask=lambda *_: None, quiet_s=0.3).run().ok
    logs = tmp_path / "logs"
    logs.mkdir()
    monkeypatch.setenv("IEMOD_FETCH_LOG_DIR", str(logs))
    (logs / "iemod-fetch.log").write_text("\n".join(["started: arguments ['-m', '" + str(spy)
                                                    + "/Ford x.json']", *lines]))
    applog._folders.clear()
    api.write_diagnostics(str(world["out"]), str(world["project"]))     # the project's game is another
    found = {name: data.decode("utf-8") for name, data in entries(world["out"]).items()}
    assert {"output.log", "output.previous.log", "plan/run.json", "app/iemod-fetch.log"} <= set(found)
    for name, text in found.items():
        for word in ("slartibartfast", "prefect", "my tools", "old bg2ee", "staging", USER):
            assert word not in text.casefold(), (name, word)
    assert "<GAME>" in found["plan/run.json"] and "<ELSEWHERE>" in found["output.log"]
    assert "override/x.itm" in found["output.log"]                      # a game's own stays
    assert "`<ELSEWHERE>`" in found["report.md"]


def test_the_report_names_what_weidu_left_out(world):
    """mod_installer ends with 0 all the same (measured)."""
    install(world)
    path = world["plan"] / "results.json"
    data = json.loads(path.read_text())
    data["components"].append({"tp2": "b.tp2", "component": 7, "name": "B", "status": "skipped",
                               "note": "needs a gui"})
    path.write_text(json.dumps(data))
    api.write_diagnostics(str(world["out"]), str(world["project"]))
    report = entries(world["out"])["report.md"].decode()
    assert "WeiDU left out 1 planned component(s)" in report
    assert "- b.tp2 #7 B: needs a gui" in report


def test_the_reports_first_sentence_names_no_one(world):
    """It comes from run.json, before the body: redacted on its own (ADR-0086)."""
    install(world)
    path = world["plan"] / "run.json"
    run = json.loads(path.read_text())
    run.update(state="not started", why=f"{world['home']}/mod_installer: no such file, {USER}")
    path.write_text(json.dumps(run))
    api.write_diagnostics(str(world["out"]), str(world["project"]))
    report = entries(world["out"])["report.md"]
    assert b"**mod_installer did not start" in report and leaks(report, world["home"]) == []


def test_the_second_look_reads_the_reports_first_sentence(world, monkeypatch):
    install(world)
    real = redact.Redactor.text
    monkeypatch.setattr(diagnostics, "_where", lambda _run, _plan: f"It stopped, {USER}")
    monkeypatch.setattr(redact.Redactor, "text", lambda self, text: (
        text if text.startswith("It stopped") else real(self, text)))
    api.write_diagnostics(str(world["out"]), str(world["project"]))
    report = entries(world["out"])["report.md"]
    assert b"**left out: (name:USER)**" in report and leaks(report, world["home"]) == []


def missed(monkeypatch):
    """Texts with these words are not cleaned: what a rule of redact.py does not know."""
    real = redact.Redactor.text
    monkeypatch.setattr(redact.Redactor, "text", lambda self, text: (
        text if "that is missed" in text else real(self, text)))


@pytest.mark.parametrize("where", ["error", "name", "note"])
def test_a_text_of_the_report_that_names_the_player_is_left_out_alone(world, monkeypatch, where):
    """The error of an install that failed is when the report is needed (review of #270)."""
    install(world)
    path = world["plan"] / "results.json"
    data = json.loads(path.read_text())
    data["components"].append({"tp2": "b.tp2", "component": 7, "name": "B", "status": "skipped", "note": "gui"})
    line = f"one that is missed: {USER}"
    if where != "error":
        data["components"][-1][where] = line
    path.write_text(json.dumps(data))
    missed(monkeypatch)
    done = api.write_diagnostics(str(world["out"]), str(world["project"]),
                                 error=line if where == "error" else "it ended with 2")
    found = entries(world["out"])
    report = found["report.md"].decode()
    assert report.count("left out: (name:USER)") == {"error": 1, "name": 2, "note": 1}[where]
    assert "| setup-ub.tp2 #0 " in report and "- b.tp2 #7 " in report and "were left out" in done["note"]
    assert ("it ended with 2" in report) == (where != "error")
    assert ("plan/results.json" in dict(done["excluded"])) == (where != "error")
    for name, text in found.items():
        assert leaks(text, world["home"]) == [], name


def test_a_short_windows_name_in_the_error_does_not_cost_the_report(world):
    """Nothing is made to be missed here: the first look does not know it alone."""
    install(world)
    who = redact.Identity(roots=((r"D:\\Giochi Slarti\\bg2", "GAME"),), users=(USER,))
    error = r"ERROR: cannot open GIOCHI~1\bg2\x"
    done = diagnostics.write(str(world["out"]), str(world["project"]), {}, who=who, error=error)
    report = entries(world["out"])["report.md"].decode()
    assert "left out: (path:GAME)" in report and "GIOCHI" not in report and done["note"]


def test_the_last_look_is_at_the_whole_report_and_says_every_file(world, monkeypatch):
    """What is not one of the texts looked at alone; and the files left out are said too."""
    install(world)
    path = world["plan"] / "run.json"
    run = json.loads(path.read_text())
    run["state"] = f"one that is missed: {USER}"
    path.write_text(json.dumps(run))
    with open(world["plan"] / "output.log", "a", encoding="utf-8") as fh:
        fh.write(f"one that is missed: {USER}\n")
    missed(monkeypatch)
    monkeypatch.setattr(diagnostics, "_where", lambda _run, _plan: "It ended.")
    with pytest.raises(diagnostics.LeftOver) as stopped:
        api.write_diagnostics(str(world["out"]), str(world["project"]))
    said = str(stopped.value)
    assert "report.md: " in said and "; output.log: " in said and "name:USER" in said, said
    assert not leaks(said.encode(), world["home"])
    assert not world["out"].exists() and not list(world["out"].parent.glob("*.zip"))


def test_the_last_look_is_at_why_a_file_was_left_out(world, monkeypatch):
    install(world)
    real = diagnostics._read

    def read(source, clean):
        if source.name == "output.log":
            raise diagnostics.Outside(f"one that is missed: {USER}")
        return real(source, clean)
    monkeypatch.setattr(diagnostics, "_read", read)
    missed(monkeypatch)
    with pytest.raises(diagnostics.LeftOver, match="manifest.json: name:USER"):
        api.write_diagnostics(str(world["out"]), str(world["project"]))
    assert not world["out"].exists()
