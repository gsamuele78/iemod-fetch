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
