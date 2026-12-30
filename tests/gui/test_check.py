"""
`iemod-fetch-gui --check` (GUI-AUDIT item 20, ADR-0040): the release build
starts the program once this way before zipping it. Run as a player's shell
would, in a process of its own.
"""
import os
import subprocess
import sys

import pytest

pytest.importorskip("PySide6")


def test_check_opens_the_window_and_says_ok(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
               IEMOD_DATA_DIR=str(tmp_path / "data"),
               IEMOD_FETCH_LOG_DIR=str(tmp_path / "logs"))
    done = subprocess.run([sys.executable, "-m", "iemod_fetch_gui", "--check",
                           "--project", str(tmp_path)],
                          env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().splitlines()[-1] == "ok"
    # a crash would have been written here (ADR-0080, amendment)
    assert (tmp_path / "logs" / "iemod-fetch-gui-crash.log").read_bytes() == b""


def test_check_https_opens_no_window_and_touches_no_project(monkeypatch, capsys):
    from iemod_fetch import api
    from iemod_fetch_gui import app
    monkeypatch.setattr(app, "default_project", lambda: pytest.fail("no project is needed"))
    monkeypatch.setattr(api, "check_https", lambda: (True, "https ok"))
    assert app.main(["--check-https"]) == 0
    assert capsys.readouterr().out == "https ok\n"
    monkeypatch.setattr(api, "check_https", lambda: (False, "no certificates"))
    assert app.main(["--check-https"]) == 1
    assert capsys.readouterr().out == "no certificates\n"
