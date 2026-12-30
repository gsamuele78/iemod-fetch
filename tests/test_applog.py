"""The application's log (ADR-0080): local, rotating, names removed."""
import logging
import sys
import threading

import pytest

from iemod_fetch import api, applog, redact


@pytest.fixture
def log(tmp_path, monkeypatch):
    monkeypatch.setenv("IEMOD_FETCH_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("USER", "zaphodbeeb")
    monkeypatch.setattr(sys, "excepthook", lambda *_a: None)
    monkeypatch.setattr(threading, "excepthook", lambda _a: None)
    assert applog.start("test", ["--x"]) == str(tmp_path / "logs")
    yield lambda: (tmp_path / "logs" / applog.NAME).read_text(encoding="utf-8")
    applog.stop()


def test_it_says_the_versions_and_removes_who_the_player_is(log):
    logging.getLogger("iemod_fetch.net").info("zaphodbeeb asked https://x.test/a?sig=abc")
    text = log()
    assert f"iemod-fetch {api.__version__}" in text and "arguments ['--x']" in text
    assert "zaphodbeeb" not in text and "<USER> asked" in text and "sig=abc" not in text


def test_what_nothing_caught_is_logged_with_its_traceback(log):
    try:
        raise ValueError("boom for zaphodbeeb")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    worker = threading.Thread(target=lambda: 1 / 0, name="worker")
    worker.start()
    worker.join()
    text = log()
    assert "Traceback" in text and "ValueError: boom for <USER>" in text
    assert "unhandled exception in thread worker" in text and "ZeroDivisionError" in text


def test_it_rotates_and_a_folder_that_cannot_be_written_stops_nothing(log, tmp_path,
                                                                     monkeypatch):
    monkeypatch.setattr(applog, "MAX_BYTES", 2000)
    applog.start("test")
    for _ in range(100):
        logging.getLogger("iemod_fetch").info("x" * 100)
    assert 1 < len(applog.files()) <= applog.BACKUPS + 1
    (tmp_path / "file").write_text("")
    monkeypatch.setenv("IEMOD_FETCH_LOG_DIR", str(tmp_path / "file" / "under"))
    assert applog.start("test") == ""


def test_every_command_and_its_exit_is_logged(log):
    from iemod_fetch import childenv
    childenv.run([sys.executable, "-c", "raise SystemExit(3)"], check=False)
    assert "SystemExit(3)" in log() and "exit status 3" in log()


@pytest.mark.parametrize("name", ["ﾀﾛｳﾔﾏﾀﾞ", "\u1100\u1161\u11a8\u1102\u1161",
                                  "\u3131\u314f\u3134\u3150"])
def test_a_name_written_without_spaces_is_found_inside_a_word(name):
    """Half-width katakana and Hangul Jamo, as the other such scripts."""
    who = redact.Identity(users=(name,))
    assert redact.Redactor(who).text(f"abc{name}def") == "abc<USER>def"


# ------------------------------------------------------- review of #191
def test_a_rename_that_fails_loses_no_line(log, monkeypatch):
    """Windows, a second program holding the file: keep appending."""
    import os
    monkeypatch.setattr(applog, "MAX_BYTES", 500)
    applog.start("test")
    monkeypatch.setattr(os, "replace", lambda *_a: (_ for _ in ()).throw(PermissionError()))
    monkeypatch.setattr(os, "rename", lambda *_a: (_ for _ in ()).throw(PermissionError()))
    for n in range(60):
        logging.getLogger("iemod_fetch").info("line %d.", n)
    text = log()
    assert all(f"line {n}." in text for n in range(60))


def test_a_deleted_working_folder_does_not_stop_a_command(monkeypatch):
    import os
    from iemod_fetch import childenv
    monkeypatch.setattr(os, "getcwd", lambda: (_ for _ in ()).throw(FileNotFoundError()))
    with childenv.popen([sys.executable, "-c", ""]) as process:
        assert process.wait() == 0


def test_the_games_mods_and_projects_folders_are_removed_wherever_they_are(log):
    api.note_folders({"GAME_BG2EE": "/mnt/games/AnnaSmith/BG2", "PROJECT": "/srv/AnnaSmith/p"})
    logging.getLogger("iemod_fetch").info("at /mnt/games/AnnaSmith/BG2/x and /srv/AnnaSmith/p")
    assert "AnnaSmith" not in log() and "<GAME_BG2EE>" in log()


def test_folders_given_at_the_start_are_removed_from_the_arguments(log):
    api.start_log("test", ["--bg2ee-dir", "/mnt/AnnaSmith/BG2"],
                  {"GAME_BG2EE": "/mnt/AnnaSmith/BG2"})
    assert "AnnaSmith" not in log()


def test_a_line_break_in_a_name_cannot_forge_a_record(log):
    logging.getLogger("iemod_fetch").info("mod %s", "a\n2026-01-01 00:00:00 ERROR forged")
    assert not [line for line in log().splitlines() if line.startswith("2026-01-01")]


@pytest.mark.parametrize("url", [
    "https://x.test/it's?sig=SECRET", "https://x.test/a?n=o'k&amp;sig=SECRET",
    "https://x.test/cb#access_token=SECRET&x=1"])
def test_a_secret_in_a_urls_query_or_fragment_is_removed(url):
    assert "SECRET" not in redact.Redactor(redact.Identity()).text(f"got {url} now")
