"""The application's log (ADR-0080): local, rotating, names removed."""
import logging
import sys
import threading

import pytest

from iemod_fetch import api, applog, redact
from iemod_fetch.errors import ConfigError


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


# -------------------------------------------------- second review of #191
def test_a_blocked_rotation_is_not_tried_again_at_every_line(log, monkeypatch):
    import os
    monkeypatch.setattr(applog, "MAX_BYTES", 300)
    applog.start("test")
    tried = []

    def held(*_a):
        tried.append(1)
        raise PermissionError(13, "held")
    monkeypatch.setattr(os, "replace", held)
    for n in range(20):
        logging.getLogger("iemod_fetch").info("line %d.", n)
        if n == 9:
            first = len(tried)
    assert first and len(tried) == first and "line 19." in log()


def test_a_text_of_many_urls_is_redacted_quickly():
    import time
    text = "https://" * 4096                    # 32 KiB
    started = time.monotonic()
    redact.Redactor(redact.Identity()).text(text)
    assert time.monotonic() - started < 2


@pytest.mark.parametrize("url", ["https://x.test/a?t=a'.X&amp;sig=SECRET",
                                 "('https://x.test/a?sig=SECRET')",
                                 "https://x.test/a?k=<TOKEN>&sig=SECRET"])
def test_no_quote_hides_the_rest_of_a_query(url):
    assert "SECRET" not in redact.Redactor(redact.Identity()).text(url)


def test_a_relative_folder_with_no_working_folder_stops_nothing(log, tmp_path,
                                                              monkeypatch):
    import os
    monkeypatch.chdir(tmp_path)                  # nothing lands anywhere else
    absolute = os.path.abspath

    def gone(path):                              # Windows' abspath asks no getcwd
        if not os.path.isabs(path):
            raise FileNotFoundError(2, "the working folder is gone")
        return absolute(path)
    monkeypatch.setattr(os.path, "abspath", gone)
    monkeypatch.setattr(os, "getcwd", lambda: (_ for _ in ()).throw(FileNotFoundError()))
    api.note_folders({"MODS": "Mods"})
    monkeypatch.setenv("IEMOD_FETCH_LOG_DIR", "logs")
    assert api.start_log("test", [], {"MODS": "./Mods"}) == ""


def test_the_platform_each_offered_file_says_is_logged(caplog):
    from iemod_fetch.manifest import ModSource
    from iemod_fetch.resolvers import GitHubResolver

    class Client:
        def get_json(self, _url):
            return {"tag_name": "v1", "assets": [
                {"name": n, "browser_download_url": f"https://x.test/{n}"}
                for n in ("lin-m.zip", "win-m.zip")]}
    logger = logging.getLogger("iemod_fetch")
    logger.addHandler(caplog.handler)
    try:
        with caplog.at_level(logging.DEBUG, logger="iemod_fetch"):
            GitHubResolver(Client(), platform="linux").resolve(
                ModSource(key="m", name="m", github="a/m"))
    finally:
        logger.removeHandler(caplog.handler)
    assert "'lin-m.zip': 'lin'" in caplog.text and "'win-m.zip': 'win'" in caplog.text


def test_start_over_never_moves_the_folder_the_log_is_in(tmp_path, monkeypatch):
    """"Start over..." moves the mods folder whole: a log kept inside it stays
    open and where it is (Windows would not even rename it)."""
    mods = tmp_path / "project" / "Mods"
    (mods / "logs").mkdir(parents=True)
    (tmp_path / "project" / "selection.json").write_text("{}")
    monkeypatch.setenv("IEMOD_FETCH_LOG_DIR", str(mods / "logs"))
    monkeypatch.setattr(api.gamelock, "running_executables", list)   # not this machine's
    api.start_log("test")
    try:
        with pytest.raises(ConfigError, match="the program's log"):
            api.start_over(str(tmp_path / "project"), mods_too=True)
        logging.getLogger("iemod_fetch").info("still writing")
        assert "still writing" in (mods / "logs" / applog.NAME).read_text(encoding="utf-8")
        assert (tmp_path / "project" / "selection.json").exists()
        assert api.start_over(str(tmp_path / "project"))["moved"] == ["selection.json"]
    finally:
        applog.stop()


# --------------------------------------------------------- a crash (amendment)
def crashed(tmp_path, how="faulthandler._sigsegv()"):
    import os
    import subprocess
    code = ("import faulthandler, sys, threading\nfrom iemod_fetch import api\n"
            "api.start_log('test'); api.catch_crashes()\n"
            "def zaphodbeeb_was_here():\n    " + how + "\nzaphodbeeb_was_here()\n")
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False,
                          env={**os.environ, "IEMOD_FETCH_LOG_DIR": str(tmp_path / "logs"),
                               "USER": "zaphodbeeb"}, timeout=60)


def test_a_crash_leaves_its_trace_and_the_next_start_tells_it(tmp_path, monkeypatch):
    ended = crashed(tmp_path)
    assert ended.returncode != 0
    left = tmp_path / "logs" / applog.CRASH
    assert "zaphodbeeb_was_here" in left.read_text(encoding="utf-8")
    monkeypatch.setenv("IEMOD_FETCH_LOG_DIR", str(tmp_path / "logs"))
    assert applog.files()[-1] == str(left)                  # the zip takes it, redacted there
    assert crashed(tmp_path, "pass").returncode == 0
    log = (tmp_path / "logs" / applog.NAME).read_text(encoding="utf-8")
    assert "an earlier run left the trace of a crash, 2" in log and "fatal" in log.lower()
    assert "<USER>_was_here" in log and "zaphodbeeb_was" not in log
    assert left.read_bytes() == b"" and str(left) not in applog.files()
    crashed(tmp_path, "pass")                                # told once
    assert (tmp_path / "logs" / applog.NAME).read_text(encoding="utf-8").count("earlier run") == 1


def test_where_no_trace_can_be_kept_the_program_starts_and_uses_stderr(tmp_path):
    (tmp_path / "logs").write_text("")
    assert crashed(tmp_path, "pass").returncode == 0
    assert "zaphodbeeb_was_here" in crashed(tmp_path).stderr
    ended = crashed(tmp_path, "sys.stderr = None; api.catch_crashes()")
    assert ended.returncode == 0
