"""GUI tests: PySide6 and pytest-qt, with no screen (QT_QPA_PLATFORM=offscreen).
They are skipped where the GUI extra is not installed - except in CI's GUI job,
which sets IEMOD_REQUIRE_GUI so a missing Qt fails instead of skipping."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    # Offscreen, Qt finds no font on Windows (0 families, measured) and draws
    # every letter as a 12-pixel square: the wizard was 1490 wide in a test,
    # and is 960 on the desktop. These are the fonts the desktop has.
    os.environ.setdefault("QT_QPA_FONTDIR",
                          os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
if os.environ.get("IEMOD_REQUIRE_GUI"):
    import PySide6  # noqa: F401
    import pytestqt  # noqa: F401


try:
    import pytest
    from iemod_fetch_gui.collector import Collector
    from iemod_fetch_gui.pages.mods import wait_for_loaders
except ImportError:                     # no Qt here: the GUI tests skip themselves
    wait_for_loaders = None


if wait_for_loaders is not None:
    @pytest.fixture(autouse=True, scope="session")
    def _collected_as_in_the_program(qapp):
        """Never in a worker's thread: it destroyed a closed dialog there, and a
        later test ended in a segmentation fault (ADR-0097)."""
        collector = Collector()
        yield
        collector.stop()

    @pytest.fixture(autouse=True)
    def _threads_end_with_their_test():
        """A loader or a conflict check a test left running must not outlive it:
        the application waits for them on quit, and so does each test."""
        yield
        wait_for_loaders(10000)


def pytest_terminal_summary(terminalreporter):
    """The event loop's figures, a passed run's too: pytest keeps what a passed
    test prints to itself."""
    import loop_limit
    loop_limit.report(terminalreporter.write_line)
