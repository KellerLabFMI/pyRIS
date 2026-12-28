"""What is seen when a setup and a profile have been opened: the check of every engine (engine/startup.py), step by step.

The main windows are open behind it and take no clicks until the check is over. If a step failed the panel stays, and the main
window can be used beside it.
"""

from __future__ import annotations

import sys
import threading

from PySide6 import QtCore, QtWidgets

from ..engine.config import rig_name
from ..engine.shutdown import Checklist
from . import theme
from .checklist_panel import ChecklistPanel


class StartupPanel(ChecklistPanel):
    TITLE = "pyRIS: startup check"
    WORKING = "Looking for the devices and setting all outputs to their start state."
    ALL_GREEN = "Everything is ready."
    LOOK = "Check what is marked red. To connect a device again, press Connect all on the Devices page of the main window."

    open_panels: set = set()

    def __init__(self, windows, checklists, threads, main: QtWidgets.QWidget):
        super().__init__(checklists, threads, main, parent=main)
        self.windows = set(windows)
        if not any("Devices" in w.PAGES for w in windows):  # the auxiliary recorder has one board and no such page
            self.LOOK = "Check what is marked red. To connect the board again, press Connect in the main window."
        self.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        self.button.setText("Stop checking")
        self.button.setToolTip("Go on without waiting for the rest")

    def end_of_steps(self, failed: int) -> None:
        self.button.setText("Close")
        self.button.setToolTip(theme.CLOSE)
        if failed and self.isVisible():  # Qt changes this only while the window is hidden
            self.hide()
            self.setWindowModality(QtCore.Qt.WindowModality.NonModal)
            self.show()

    def leave(self, window) -> None:
        """This window is closing. The panel goes with the last one."""
        self.windows.discard(window)
        if not self.windows:
            self.close()

    def closeEvent(self, ev) -> None:
        for rows in self.lists:
            rows.checklist.stopped.set()
        for w in self.windows:
            w.startup_panel = None
        super().closeEvent(ev)


def _work(engine, checklist) -> None:
    try:
        engine.startup(checklist, poll=lambda: None)  # the window polls the engine
    except Exception as error:  # an error in the program; the steps themselves never raise
        checklist.add_failure("Program", f"{type(error).__name__}: {error}. Check that everything is off, and report this.")
        sys.excepthook(*sys.exc_info())  # to the log, and to the problem strip, where it can be reported


def opened(window: QtWidgets.QWidget, steps) -> None:
    """Notes (engine/pace.py) when the window has been drawn for the first time."""
    def drawn():
        steps("window drawn")
        steps.end()
    QtCore.QTimer.singleShot(0, window, drawn)


def start_up(windows, main: QtWidgets.QWidget | None = None) -> StartupPanel:
    """Check the engines of these windows and show it. Returns at once. main: the window that they are pages of."""
    windows = list(windows)
    main = main or windows[0]
    checklists = [Checklist(rig_name(w.cfg)) for w in windows]
    threads = [threading.Thread(target=_work, args=(w.engine, c), name="startup", daemon=True) for w, c in zip(windows, checklists)]
    panel = StartupPanel(windows, checklists, threads, main)
    for w in windows:
        w.startup_panel = panel
    for t in threads:
        t.start()
    panel.show()
    return panel
