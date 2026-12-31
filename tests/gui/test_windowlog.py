"""Every window goes into the application's log (ADR-0080)."""
import logging
import os

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit, QWidget  # noqa: E402

from iemod_fetch import api, applog  # noqa: E402
from iemod_fetch_gui import text as qtext  # noqa: E402
from iemod_fetch_gui.windowlog import _qt_message, _Windows  # noqa: E402


def test_a_window_its_text_and_its_answer_are_logged(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("IEMOD_FETCH_LOG_DIR", str(tmp_path))
    api.start_log("test")
    app = QApplication.instance()
    watcher = _Windows()
    app.installEventFilter(watcher)
    parent = QWidget()
    qtbot.addWidget(parent)

    def answer():
        dialog = app.activeModalWidget()
        assert isinstance(dialog, QInputDialog)
        dialog.findChild(QLineEdit).setText("42")
        dialog.accept()
    QTimer.singleShot(100, answer)
    try:
        assert QInputDialog.getText(parent, "Where is WeiDU?", "Give its folder") == ("42", True)
    finally:
        app.removeEventFilter(watcher)
    from PySide6.QtCore import QtMsgType
    _qt_message(QtMsgType.QtWarningMsg, None, "a warning of Qt")
    logging.getLogger("iemod_fetch").handlers[-1].flush()
    said = (tmp_path / applog.NAME).read_text(encoding="utf-8")
    assert "window shown: QInputDialog 'Where is WeiDU?': Give its folder" in said
    assert "'Where is WeiDU?': accepted; entered ['42']" in said
    assert "iemod_fetch.qt: a warning of Qt" in said


def test_the_log_folder_is_opened_or_said(qtbot, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QLabel

    from iemod_fetch_gui import opening, window
    logs = tmp_path / "logs"
    monkeypatch.setenv("IEMOD_FETCH_LOG_DIR", str(logs))
    opened, said = [], []
    monkeypatch.setattr(opening.QDesktopServices, "openUrl",
                        lambda url: opened.append(os.path.normpath(url.toLocalFile())) or True)
    monkeypatch.setattr(window.qtext, "information", lambda _p, _t, text: said.append(text))
    status = QLabel()
    qtbot.addWidget(status)
    page = SimpleNamespace(status=status)
    window.MainWindow.open_log_folder(page)
    assert opened == [str(logs)] and said == [] and logs.is_dir()
    assert status.text() == f"Log folder: {logs}"       # said even when Qt claims it opened
    monkeypatch.setattr(opening.QDesktopServices, "openUrl", lambda _url: False)
    window.MainWindow.open_log_folder(page)
    assert len(said) == 1 and str(logs) in said[0]


# ------------------------------------------------------- review of #191
def test_a_qt_warning_with_no_console_raises_nothing(monkeypatch):
    """The Windows bundle is --windowed: sys.stderr is None."""
    import sys

    from PySide6.QtCore import QtMsgType
    monkeypatch.setattr(sys, "stderr", None)
    _qt_message(QtMsgType.QtWarningMsg, None, "a warning")


def test_the_filter_never_raises(qtbot, monkeypatch):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QDialog
    from iemod_fetch_gui import windowlog
    monkeypatch.setattr(windowlog, "shown", lambda _d: 1 / 0)
    dialog = QDialog()
    qtbot.addWidget(dialog)
    assert windowlog._Windows().eventFilter(dialog, QEvent(QEvent.Type.Show)) is False


def test_a_workers_failure_is_logged_with_its_traceback(qtbot, caplog):
    from iemod_fetch_gui.pages.mods import _Worker
    worker = _Worker(lambda: 1 / 0)
    with caplog.at_level(logging.DEBUG, logger="iemod_fetch"):
        logging.getLogger("iemod_fetch").addHandler(caplog.handler)
        try:
            worker.run()
        finally:
            logging.getLogger("iemod_fetch").removeHandler(caplog.handler)
    assert "ZeroDivisionError" in caplog.text


def test_a_native_file_chooser_is_logged_with_what_was_known(qtbot, monkeypatch, caplog):
    from PySide6.QtWidgets import QFileDialog
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a: "/mnt/Anna/BG2")
    with caplog.at_level(logging.DEBUG, logger="iemod_fetch"):
        logging.getLogger("iemod_fetch").addHandler(caplog.handler)
        try:
            assert qtext.choose_folder(None, "Where is the game?", "/old",
                                       known="nothing found") == "/mnt/Anna/BG2"
        finally:
            logging.getLogger("iemod_fetch").removeHandler(caplog.handler)
    for part in ("Where is the game?", "/old", "nothing found", "/mnt/Anna/BG2"):
        assert part in caplog.text


# -------------------------------------------------- second review of #191
def test_the_folder_proposed_is_removed_too(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    monkeypatch.setenv("IEMOD_FETCH_LOG_DIR", str(tmp_path))
    api.start_log("test")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a: "")
    proposed = "/mnt/AnnaSmith/BG2"
    qtext.choose_folder(None, "Where?", proposed, known=f"the field holds {proposed!r}")
    logging.getLogger("iemod_fetch").handlers[-1].flush()
    said = (tmp_path / applog.NAME).read_text(encoding="utf-8")
    assert "Where?" in said and "AnnaSmith" not in said


def test_where_is_a_tool_says_what_had_been_found(qtbot, monkeypatch):
    from iemod_fetch_gui.pages import install
    seen = []
    monkeypatch.setattr(install.qtext, "choose_file",
                        lambda _p, _t, *a, **k: seen.append(k["known"]) or "")

    class Page:
        found = {"weidu": "Found(path='/x/weidu', version='249', problem='too old')"}
    install.InstallPage._choose(Page(), "weidu")
    assert "too old" in seen[0] and "249" in seen[0]


def test_no_failure_shown_on_a_page_is_left_out_of_the_log():
    """Every `except Exception` that turns into a message logs it."""
    import ast
    from pathlib import Path

    from iemod_fetch_gui import pages
    missing = []
    folder = Path(pages.__file__).parent
    for path in (*folder.glob("*.py"), folder.parent / "restore.py",
                 folder.parent / "startover.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.ExceptHandler) and isinstance(node.type, ast.Name)
                    and node.type.id == "Exception" and node.name
                    and "str(" + node.name in ast.unparse(node).replace("f'{", "str(")
                    and "_LOG." not in ast.unparse(node)):
                missing.append(f"{path.name}:{node.lineno}")
    assert missing == []


def test_a_rooted_folder_with_no_drive_is_removed_on_windows_too(qtbot, tmp_path,
                                                                  monkeypatch):
    """Windows, since Python 3.13: "/x" is not absolute, and abspath gives it
    the current drive - a text that holds it as typed must lose it all the same."""
    import ntpath
    import os

    from PySide6.QtWidgets import QFileDialog
    monkeypatch.setenv("IEMOD_FETCH_LOG_DIR", str(tmp_path))
    api.start_log("test")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a: "")
    monkeypatch.setattr(os.path, "isabs", ntpath.isabs)
    absolute = os.path.abspath
    monkeypatch.setattr(os.path, "abspath",
                        lambda p: "D:" + p if p.startswith("/mnt") else absolute(p))
    qtext.choose_folder(None, "Where?", "/mnt/AnnaDoe/BG2")
    monkeypatch.undo()
    logging.getLogger("iemod_fetch").handlers[-1].flush()
    said = (tmp_path / applog.NAME).read_text(encoding="utf-8")
    assert "Where?" in said and "AnnaDoe" not in said
