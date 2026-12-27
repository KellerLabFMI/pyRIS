"""What is seen when the program closes: the checklist of every engine (engine/shutdown.py), step by step.

If a step failed the panel stays until somebody closes it, and so does the program.
"""

from __future__ import annotations

import threading
import traceback

from PySide6 import QtCore, QtWidgets

from ..engine import journal
from .checklist_panel import ChecklistPanel


class ShutdownPanel(ChecklistPanel):
    TITLE = "pyRIS: shutting down"
    WORKING = "Shutting down. Leave the hardware switched on until this is finished."
    ALL_GREEN = "Everything is shut down."
    LOOK = "Check what is marked red before you leave the setup, then close this window."

    open_panels: set = set()

    def __init__(self, checklists, threads, near: QtWidgets.QWidget | None = None):
        super().__init__(checklists, threads, near)
        self.button.setEnabled(False)

    def end_of_steps(self, failed: int) -> None:
        self.button.setEnabled(True)

    def closeEvent(self, ev) -> None:
        if not self.done:
            ev.ignore()
            return
        super().closeEvent(ev)


def _work(engine, checklist) -> None:
    try:
        engine.shutdown(checklist)
    except Exception as error:  # an error in the program; the steps themselves never raise
        checklist.add_failure("Program", f"{type(error).__name__}: {error}. Check that everything is off, and report this.")
        journal.ended_by(traceback.format_exc())  # the next start offers to report it


def shut_down(windows, main: QtWidgets.QWidget | None = None) -> ShutdownPanel:
    """End the engines of these windows and show it. Returns when all steps are done; the panel closes later. main: the
    window that they are pages of."""
    main = main or windows[0]
    checklists = [w.begin_end() for w in windows]
    threads = [threading.Thread(target=_work, args=(w.engine, c), name="shutdown", daemon=True) for w, c in zip(windows, checklists)]
    for t in threads:
        t.start()
    panel = ShutdownPanel(checklists, threads, main)
    panel.show()
    if main.isWindow():
        main.hide()
    loop = QtCore.QEventLoop()
    panel.finished.connect(loop.quit)
    loop.exec()
    for t in threads:  # the program was told to quit meanwhile
        t.join()
    for w in windows:
        w.ended = True
    return panel
