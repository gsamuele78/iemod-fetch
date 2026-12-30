"""What the wizard opens outside itself starts as the player's own programs do."""
import os
import sys

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QObject, QUrl  # noqa: E402

from iemod_fetch_gui import opening  # noqa: E402

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="xdg-open")


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    """The Linux bundle's process, and an xdg-open that writes what it was given."""
    inside = tmp_path / "_internal"
    (inside / "plugins").mkdir(parents=True)
    tools = tmp_path / "bin"
    tools.mkdir()
    seen = tmp_path / "seen.txt"
    program = tools / "xdg-open"
    program.write_text(f"""#!/bin/sh
echo "$1|${{LD_LIBRARY_PATH-none}}|${{QT_PLUGIN_PATH-none}}" > "{seen}.part"
mv "{seen}.part" "{seen}"
exit ${{XDG_OPEN_ENDS:-0}}
""", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(inside), raising=False)
    monkeypatch.setattr(opening, "_FLATPAK", str(tmp_path / "no-flatpak"))
    monkeypatch.setenv("PATH", str(tools) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("LD_LIBRARY_PATH", str(inside))
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    monkeypatch.setenv("QT_PLUGIN_PATH", str(inside / "plugins"))
    return seen


@linux
def test_the_file_manager_does_not_get_the_bundles_libraries(qtbot, bundle, tmp_path):
    """4.5.0's AppImage under KDE: the button did nothing at all."""
    failed = []
    parent = QObject()
    folder = tmp_path / "log s"
    folder.mkdir()
    opening.open_outside(QUrl.fromLocalFile(str(folder)), parent, lambda: failed.append(1))
    qtbot.waitUntil(bundle.exists, timeout=5000)
    where, libraries, plugins = bundle.read_text(encoding="utf-8").strip().split("|")
    assert QUrl(where).toLocalFile() == str(folder)
    assert (libraries, plugins) == ("none", "none")
    qtbot.waitUntil(lambda: not parent.children(), timeout=5000)
    assert failed == []


@linux
def test_an_opener_that_fails_is_said(qtbot, bundle, monkeypatch):
    monkeypatch.setenv("XDG_OPEN_ENDS", "3")
    failed = []
    parent = QObject()
    opening.open_outside(QUrl("https://example.org/a%20b"), parent, lambda: failed.append(1))
    qtbot.waitUntil(lambda: failed == [1], timeout=5000)
    assert bundle.read_text(encoding="utf-8").startswith("https://example.org/a%20b|")


@linux
def test_a_browser_closed_later_is_not_a_failure(qtbot, bundle, monkeypatch):
    """Some xdg-open stay until the browser ends, and end with its code."""
    monkeypatch.setenv("XDG_OPEN_ENDS", "1")
    monkeypatch.setattr(opening, "_SOON", 0.0)
    failed = []
    parent = QObject()
    opening.open_outside(QUrl("https://example.org"), parent, lambda: failed.append(1))
    qtbot.waitUntil(lambda: bundle.exists() and not parent.children(), timeout=5000)
    assert failed == []


@linux
def test_without_xdg_open_it_is_said_and_qt_is_not_asked(qtbot, bundle, monkeypatch):
    monkeypatch.setattr(opening.shutil, "which", lambda _name: None)
    monkeypatch.setattr(opening.QDesktopServices, "openUrl", lambda _url: pytest.fail("Qt"))
    failed = []
    opening.open_outside(QUrl("https://example.org"), None, lambda: failed.append(1))
    assert failed == [1]


@linux
def test_in_a_flatpak_the_portal_is_asked(qtbot, bundle, tmp_path, monkeypatch):
    (tmp_path / "info").write_text("")
    monkeypatch.setattr(opening, "_FLATPAK", str(tmp_path / "info"))
    asked = []
    monkeypatch.setattr(opening.QDesktopServices, "openUrl", lambda url: asked.append(url) or True)
    opening.open_outside(QUrl("https://example.org"), None, lambda: None)
    assert len(asked) == 1 and not bundle.exists()
