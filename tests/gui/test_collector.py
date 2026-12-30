"""What is left of a closed dialog is destroyed in the window's thread
(ADR-0097): in a worker's, the event loop's next step was a segmentation fault."""
import gc
import os
import subprocess
import sys
import threading

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QWidget  # noqa: E402

from iemod_fetch_gui import collector  # noqa: E402
from iemod_fetch_gui.pages.mods import _in_thread  # noqa: E402


def test_a_worker_never_destroys_what_a_closed_dialog_left(qtbot):
    ended = []

    class Closed(QWidget):
        def __del__(self):
            ended.append(threading.get_ident())

    def work():
        """More than enough objects for Python to collect, here, by itself."""
        return [[n] for n in range(20 * gc.get_threshold()[0])]

    gc.collect()
    dialog = Closed()
    dialog.itself = dialog                  # as a lambda on its own signal does
    del dialog
    done = []
    thread = _in_thread(work, done.append, done.append, lambda: None)
    assert thread.wait(10000)               # the event loop is not run: only the worker is
    assert ended == []
    qtbot.waitUntil(lambda: bool(ended), timeout=5000)
    assert ended == [threading.get_ident()] and done


def test_each_generation_is_collected_when_it_is_due(qtbot, monkeypatch):
    asked = []
    guard = collector.Collector()
    monkeypatch.setattr(gc, "get_threshold", lambda: (2000, 10, 10))
    monkeypatch.setattr(gc, "collect", asked.append)
    for count in ((2000, 10, 10), (2001, 10, 10), (5000, 11, 0), (0, 0, 11)):
        monkeypatch.setattr(gc, "get_count", lambda count=count: count)
        guard.collect()
    monkeypatch.undo()
    guard.stop()
    assert asked == [0, 1, 2]


def test_the_automatic_collection_comes_back_only_if_it_was_on():
    assert not gc.isenabled()               # the tests' own, for the whole run
    collector.Collector().stop()
    assert not gc.isenabled()
    gc.enable()
    try:
        guard = collector.Collector()
        assert not gc.isenabled()
        guard.stop()
        assert gc.isenabled()
    finally:
        gc.disable()


PROGRAM = """
import gc, sys
from iemod_fetch_gui import app
code = app.main(["--check", "--project", sys.argv[1]])
print("automatic:", gc.isenabled())
sys.exit(code)
"""


def test_the_program_starts_it(tmp_path):
    """In a process of its own: main() leaves the application quitting."""
    said = subprocess.run(
        [sys.executable, "-c", PROGRAM, str(tmp_path)],
        env=dict(os.environ, IEMOD_DATA_DIR=str(tmp_path / "data")),
        capture_output=True, text=True, timeout=60)
    assert said.returncode == 0, said.stderr
    assert "automatic: False" in said.stdout
