"""
A page or a folder opened in the player's own program (ADR-0058, amendment).

Qt does it, except from the Linux bundle. There Qt starts `xdg-open` with this
process's environment, so the player's file manager or browser loads the
bundle's Qt in place of the system's and dies without a word (seen on 4.5.0's
AppImage under KDE); and `openUrl` answers True before anything has started.
So there the program is started from here, with the environment the player's
own has, and one that ends with an error is said. In a Flatpak Qt asks the
desktop's portal, which starts it outside.
"""
import os
import shutil
import sys
from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtGui import QDesktopServices

from iemod_fetch import api

_LOOK_MS = 500
_FLATPAK = "/.flatpak-info"


def _own_opener() -> str | None:
    """The program that opens things on this desktop, when Qt must not start it."""
    if (not sys.platform.startswith("linux") or not getattr(sys, "frozen", False)
            or os.path.exists(_FLATPAK)):
        return None
    return shutil.which("xdg-open")


def open_outside(url: QUrl, parent: QObject | None, failed: Callable[[], None]) -> None:
    """Open `url`; `failed` is called when it could not be: at once, or when
    the program started says so."""
    opener = _own_opener()
    if opener is None:
        with api.starting_program():      # not the bundle's DLL folder (ADR-0058)
            opened = QDesktopServices.openUrl(url)
        if not opened:
            failed()
        return
    try:
        process = api.start_apart([opener, url.toString(QUrl.ComponentFormattingOption.FullyEncoded)])
    except OSError:
        failed()
        return
    timer = QTimer(parent)

    def look() -> None:
        code = process.poll()
        if code is None:
            return                        # some stay until what they opened is closed
        timer.stop()
        timer.deleteLater()
        if code:
            failed()
    timer.timeout.connect(look)
    timer.start(_LOOK_MS)
