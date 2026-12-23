"""The logo as the program icon."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_every_window_gets_the_logo_in_all_icon_sizes():
    from PySide6 import QtWidgets

    from pyris.gui.theme import set_program_icon
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    set_program_icon(app)
    window = QtWidgets.QWidget()
    sizes = {s.width() for s in window.windowIcon().availableSizes()}
    window.deleteLater()
    assert {16, 24, 32, 48, 256} <= sizes
