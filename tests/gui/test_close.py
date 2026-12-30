"""
The wizard closed while it installs (ADR-0074): asked first; then the install
is cancelled, waited for, and only then does the program end - never Qt's
abort, never WeiDU left writing into the game on its own.
"""
import json
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from iemod_fetch_gui import app  # noqa: E402
from iemod_fetch_gui.pages.mods import _in_thread, wait_for_loaders  # noqa: E402
from iemod_fetch_gui.window import MainWindow  # noqa: E402

from .test_install import CHOSEN, backed_up, settled, world  # noqa: E402, F401

CHILD = os.path.join(os.path.dirname(__file__), "close_child.py")


@pytest.fixture
def installing(qtbot, world, monkeypatch):  # noqa: F811
    """The window in the middle of an install."""
    backed_up(world)
    monkeypatch.setenv("FAKE_SLOW", "30")
    main = MainWindow(str(world["tmp"]), load=lambda game, project: [],
                      install=world["services"])

    def end(window) -> None:          # before pytest-qt closes and deletes it
        window.install.stop()
        qtbot.waitUntil(lambda: not window.install.running(), timeout=30000)
    qtbot.addWidget(main, before_close_func=end)
    main.install.confirm = lambda title, text: True
    main.install.prepare("BG2EE", CHOSEN, {})
    settled(qtbot, main.install)
    main.stack.setCurrentIndex(4)
    main.show()
    main.install.install()
    qtbot.waitUntil(lambda: "Beginning normal" in main.install.output.toPlainText(),
                    timeout=10000)
    return main


def test_closing_asks_and_keep_installing_keeps_the_window(qtbot, installing):
    asked = []
    installing.confirm_close = lambda: asked.append(True) and False
    installing.close()
    assert asked and installing.isVisible() and installing.install.installing()
    assert installing.install.outcome is None


def test_closing_cancels_the_install_and_waits_for_it(qtbot, installing, world):  # noqa: F811
    installing.confirm_close = lambda: True
    installing.close()
    assert installing.isVisible()                    # not before the install has ended
    assert "closes when" in installing.status.text()
    qtbot.waitUntil(lambda: not installing.isVisible(), timeout=30000)
    assert installing.install.outcome.cancelled
    plan = world["tmp"] / "install-plan"
    assert json.loads((plan / "run.json").read_text())["state"] == "cancelled at closing"
    assert "cancelled at closing" in (plan / "output.log").read_text()


def test_a_window_with_nothing_installing_closes_at_once(qtbot, world):  # noqa: F811
    main = MainWindow(str(world["tmp"]), load=lambda game, project: [],
                      install=world["services"])
    qtbot.addWidget(main)
    main.confirm_close = lambda: pytest.fail("asked with nothing installing")
    main.show()
    main.close()
    assert not main.isVisible()


def alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


@pytest.mark.skipif(not sys.platform.startswith("linux"),
                    reason="signals and /proc: Linux's")
@pytest.mark.parametrize("how, sent", [("close", ""), ("signal", "SIGTERM"),
                                       ("signal", "SIGINT"), ("signal", "SIGHUP")])
def test_the_program_ends_cleanly_and_takes_weidu_with_it(tmp_path, how, sent):
    """The whole program: before, closing aborted after a minute (Qt, "Destroyed
    while thread is still running") and SIGTERM left WeiDU running."""
    pidfile = tmp_path / "weidu.pid"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", FAKE_SLOW="120",
               FAKE_GRANDCHILD=str(pidfile))
    program = subprocess.Popen([sys.executable, CHILD, str(tmp_path), how], env=env,
                               stderr=subprocess.PIPE, text=True)
    weidu = 0
    try:
        deadline = time.monotonic() + 60
        while not (tmp_path / "ready").exists() and program.poll() is None:
            assert time.monotonic() < deadline, "the install never started"
            time.sleep(0.05)
        if sent:
            program.send_signal(getattr(signal, sent))       # Windows has no SIGHUP
        _out, errors = program.communicate(timeout=45)
        weidu = int(pidfile.read_text())
        # a signal is said in the exit code, as a shell reads it
        assert program.returncode == (128 + getattr(signal, sent) if sent else 0), \
            errors[-2000:]
        assert "Destroyed while thread" not in errors
        time.sleep(0.5)
        assert not alive(weidu), "WeiDU left running"
    finally:
        if program.poll() is None:
            program.kill()
            program.communicate()
        if weidu and alive(weidu):
            os.kill(weidu, signal.SIGKILL)


def test_a_question_waiting_when_the_program_ends_does_not_hold_it(qtbot, world,  # noqa: F811
                                                                  monkeypatch):
    """The install's thread asks and the window's thread is waiting for it to
    end: neither may wait for the other."""
    backed_up(world)
    monkeypatch.setenv("FAKE_QUESTIONS", json.dumps({"setup-ub.tp2#0": ["Which?"]}))
    main = MainWindow(str(world["tmp"]), load=lambda game, project: [],
                      install=world["services"])
    qtbot.addWidget(main)
    main.install.confirm = lambda title, text: True
    shown = []
    main.install.ask_player = lambda question: shown.append(question)
    main.install.prepare("BG2EE", CHOSEN, {})
    settled(qtbot, main.install)
    main.install.install()
    qtbot.waitUntil(lambda: main.install.installing(), timeout=10000)
    time.sleep(2)               # asked, and nothing runs the window's events
    start = time.monotonic()
    assert main.install.shutdown(30) and time.monotonic() - start < 20
    qtbot.waitUntil(lambda: not main.install.running(), timeout=30000)
    assert not shown                 # the question it was waiting on is never put up


def test_a_thread_that_will_not_end_is_said_not_waited_for_forever(qtbot):
    release = threading.Event()
    thread = _in_thread(release.wait, lambda _r: None, lambda _m: None, lambda: None)
    assert wait_for_loaders(100) is False
    release.set()
    assert thread.wait(10000) and wait_for_loaders(100) is True


# ------------------------------------------------ the independent review of #178
class Session:
    """A QSessionManager as commitDataRequest hands it over: at a logout, and
    at a checkpoint or a logout another program then calls off."""

    def __init__(self, interaction: bool) -> None:
        self.interaction, self.cancelled, self.released = interaction, False, False

    def allowsInteraction(self) -> bool:
        return self.interaction

    def cancel(self) -> None:
        self.cancelled = True

    def release(self) -> None:
        self.released = True


def test_a_session_that_lets_us_ask_is_called_off_by_keep_installing(installing):
    session = Session(True)
    installing.confirm_close = lambda: False
    app._end_session(installing, session)
    assert session.cancelled and session.released
    assert installing.install.installing() and not installing.quitting
    asked = []
    installing.confirm_close = lambda: asked.append(True) and False
    installing.close()
    assert asked and installing.isVisible()              # and it still asks later


def test_a_session_that_lets_us_ask_ends_the_install_on_a_yes(qtbot, installing):
    session = Session(True)
    installing.confirm_close = lambda: True
    app._end_session(installing, session)
    assert not session.cancelled and session.released and not installing.quitting
    qtbot.waitUntil(lambda: not installing.install.running(), timeout=30000)
    assert installing.install.outcome.cancelled


def test_a_session_that_cannot_ask_stops_the_install(qtbot, installing):
    installing.confirm_close = lambda: pytest.fail("no interaction was allowed")
    app._end_session(installing, Session(False))
    assert not installing.quitting
    qtbot.waitUntil(lambda: not installing.install.running(), timeout=30000)
    assert installing.install.outcome.cancelled


def test_closing_after_cancel_does_not_ask_again_and_the_record_says_cancel(
        qtbot, installing, world):  # noqa: F811
    installing.confirm_close = lambda: pytest.fail("Cancel was already pressed")
    installing.install.stop()
    installing.close()
    qtbot.waitUntil(lambda: not installing.isVisible(), timeout=30000)
    run = json.loads((world["tmp"] / "install-plan" / "run.json").read_text())
    assert run["state"] == "cancelled"


def test_leaving_with_a_thread_still_running_is_said_in_the_output(tmp_path, capsys):
    (tmp_path / "install-plan").mkdir()
    (tmp_path / "install-plan" / "output.log").write_text("so far\n")
    app._say_left(str(tmp_path))
    assert "still running" in capsys.readouterr().err
    text = (tmp_path / "install-plan" / "output.log").read_text()
    assert text.startswith("so far\n") and "still running" in text
    app._say_left(str(tmp_path / "none"))                # no plan: said, no crash


def test_the_wait_on_quitting_is_one_limit_for_all_threads(monkeypatch):
    """By a clock of its own: how long each is waited for, not how fast the
    machine is."""
    from iemod_fetch_gui.pages import mods
    now, given = [100.0], []

    class Stuck:
        def wait(self, limit_ms):
            given.append(limit_ms)
            now[0] += min(limit_ms, 250) / 1000              # the first two give up early
            return False

    class Clock:
        monotonic = staticmethod(lambda: now[0])
    monkeypatch.setattr(mods, "time", Clock)
    monkeypatch.setattr(mods, "_RUNNING", [Stuck(), Stuck(), Stuck(), Stuck()])
    assert wait_for_loaders(600) is False
    assert [round(limit, -1) for limit in given] == [600, 350, 100, 0]
