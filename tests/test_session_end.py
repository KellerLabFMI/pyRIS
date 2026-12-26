"""Windows wants to sign out while pyRIS is open."""

import os
import types

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6 import QtWidgets

from pyris.gui import session_end


class Window(QtWidgets.QWidget):
    ended = False

    def __init__(self, state):
        super().__init__()
        self.said, self.closed = [], 0
        self.engine = types.SimpleNamespace(state=state, _msg=lambda text, level: self.said.append(text))

    def closeEvent(self, ev):
        self.closed += 1


@pytest.mark.parametrize(("state", "closes"), [("recording", 0), ("idle", 1), ("live", 1)])
def test_windows_is_asked_to_wait(state, closes, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = Window(state)
    window.show()
    monkeypatch.setattr(session_end, "BaseWindow", types.SimpleNamespace(open_windows=[window]))
    asked = []
    session_end._asked(types.SimpleNamespace(cancel=lambda: asked.append(1)))
    app.processEvents()
    assert asked and window.closed == closes and bool(window.said) == (state == "recording")
    window.deleteLater()


def test_nothing_is_open(monkeypatch):
    monkeypatch.setattr(session_end, "BaseWindow", types.SimpleNamespace(open_windows=[]))
    session_end._asked(types.SimpleNamespace(cancel=lambda: pytest.fail("there is nothing to wait for")))
