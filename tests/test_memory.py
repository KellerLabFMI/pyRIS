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


def test_a_recording_is_not_held_by_the_search_through_all_objects(monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from pyris.engine import helpers
    from pyris.gui.base_window import free_memory_between_events
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841
    gc.enable()
    memory, looked = free_memory_between_events(), []
    memory.timer.stop()
    monkeypatch.setattr(gc, "get_count", lambda: (10_000, 100, 100))
    monkeypatch.setattr(gc, "collect", lambda generation: looked.append(generation) or 0)
    monkeypatch.setattr(helpers, "recording", lambda: True)
    memory.check()
    assert looked == [0, 1]
    monkeypatch.setattr(helpers, "recording", lambda: False)
    memory.check()
    assert looked == [0, 1, 0, 1, 2]


def test_the_menus_of_the_plots_do_not_keep_a_deleted_window():
    """pyqtgraph's menus belong to no window. With "Detach" in them they kept every window, and the tests took more than twice as long."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import pyqtgraph as pg
    from PySide6 import QtCore, QtWidgets

    from pyris.gui.detach import Detacher
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    class Window(QtWidgets.QWidget):
        PAGES = ["Acquire"]

        def __init__(self):
            super().__init__()
            self.pages = QtWidgets.QStackedWidget(self)
            self.pages.addWidget(QtWidgets.QWidget())
            self.plot = pg.PlotWidget(self.pages.widget(0))
            self.detach = Detacher(self)
            self.detach.find()
    w = Window()
    menu = w.plot.getPlotItem().getViewBox().menu
    assert menu.actions()[0].text() == "Detach"
    kept = weakref.ref(w), weakref.ref(w.plot), weakref.ref(menu)
    w.deleteLater()
    del w, menu
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    gc.collect()
    assert [k() for k in kept] == [None, None, None]
