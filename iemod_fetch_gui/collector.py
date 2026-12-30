"""
Python's cycle collector, in the window's thread only (ADR-0097).

Python runs it in whatever thread has just made enough objects. A closed
dialog is often in a cycle (a lambda connected to its own signal), so a plan, a
download or an install running in the background could destroy its widgets from
there while the event loop was using them: a segmentation fault, with nothing
in the log.
"""
import gc

from PySide6.QtCore import QObject, QTimer

EVERY_MS = 500


class Collector(QObject):
    """Collects from a timer of the thread that makes it, by Python's own
    thresholds; the automatic one is off until `stop`."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._was_on = gc.isenabled()
        gc.disable()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.collect)
        self._timer.start(EVERY_MS)

    def collect(self) -> None:
        """The oldest generation that is due, which takes the younger along."""
        for generation in (2, 1, 0):
            if gc.get_count()[generation] > gc.get_threshold()[generation] > 0:
                gc.collect(generation)
                return

    def stop(self) -> None:
        self._timer.stop()
        if self._was_on:
            gc.enable()
