"""Windows signs out, shuts down or restarts, for example after an update, while pyRIS is open.

It would end all programs after a few seconds, in the middle of a recording and with devices that nobody switched off. So it is asked to wait: while
something is recorded until the user has decided, otherwise until the window is closed in the usual way with its checklist. Windows then shows
"This app is preventing shutdown" with the reason. Whoever presses "Shut down anyway" there ends pyRIS all the same.
"""

from __future__ import annotations

import sys

from PySide6 import QtCore

from ..engine import journal
from .base_window import BaseWindow

RECORDS = "A recording is running. Stop it in pyRIS first."
CLOSES = "pyRIS switches its devices off."


def wait_for_us(app) -> None:
    """To be called once, before the first window."""
    app.commitDataRequest.connect(_asked)


def _asked(manager) -> None:
    windows = [w for w in list(BaseWindow.open_windows) if not w.ended]
    if not windows:
        return
    manager.cancel()
    records = any(w.engine.state == "recording" for w in windows)
    text = RECORDS if records else CLOSES
    tops = {w.window() for w in windows}
    for top in tops:
        _reason(top, text)
    journal.write("WARN", f"Windows wants to end the session. It is asked to wait: {text}")
    if records:
        for w in windows:
            w.engine._msg("Windows wants to sign out or restart. It waits, because a recording is running.", "WARN")
        return
    for top in tops:
        QtCore.QTimer.singleShot(0, top, top.close)


def _reason(window, text: str) -> None:
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    ctypes.windll.user32.ShutdownBlockReasonCreate(wintypes.HWND(int(window.winId())), ctypes.c_wchar_p(text))
