"""The logo as the program icon."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_every_window_gets_the_logo_in_all_icon_sizes():
    from PySide6 import QtCore, QtWidgets

    from pyris.gui.theme import set_program_icon
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    set_program_icon(app)
    window = QtWidgets.QWidget()
    detached = QtWidgets.QWidget(window, QtCore.Qt.WindowType.Window)  # as detach.PartWindow
    sizes = [{s.width() for s in w.windowIcon().availableSizes()} for w in (window, detached)]
    window.deleteLater()
    assert all({16, 24, 32, 48, 256} <= s for s in sizes), sizes
