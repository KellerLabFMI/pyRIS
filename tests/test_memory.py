"""Unused objects are freed between two events, never while Qt makes a graphics item (that crashes PySide6)."""

import gc
import os
import time
import weakref


def test_unused_objects_are_freed_by_the_timer_only():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from pyris.gui.base_window import free_memory_between_events

    class Circle:
        def __init__(self):
            self.me = self
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    gc.enable()
    memory = free_memory_between_events()
    try:
        assert not gc.isenabled()
        unused = weakref.ref(Circle())
        kept = [[] for _ in range(3 * gc.get_threshold()[0])]  # more than enough for Python's own search
        assert unused() is not None and kept
        end = time.time() + 10
        while unused() is not None and time.time() < end:
            app.processEvents()
            time.sleep(0.01)
        assert unused() is None
    finally:
        memory.timer.stop()
