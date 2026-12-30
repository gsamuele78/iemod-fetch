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
        assert qtext.get_text(parent, "Where is WeiDU?", "Give its folder") == ("42", True)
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
    from iemod_fetch_gui import window
    monkeypatch.setenv("IEMOD_FETCH_LOG_DIR", str(tmp_path / "logs"))
    opened, said = [], []
    monkeypatch.setattr(window.QDesktopServices, "openUrl",
                        lambda url: opened.append(os.path.normpath(url.toLocalFile())) or not said)
    monkeypatch.setattr(window.qtext, "information", lambda _p, _t, text: said.append(text))
    window.MainWindow.open_log_folder(None)
    assert opened == [str(tmp_path / "logs")] and said == [] and (tmp_path / "logs").is_dir()
    monkeypatch.setattr(window.QDesktopServices, "openUrl", lambda _url: False)
    window.MainWindow.open_log_folder(None)
    assert said == [str(tmp_path / "logs")]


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
