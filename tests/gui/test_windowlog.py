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
