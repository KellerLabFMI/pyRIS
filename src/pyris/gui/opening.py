"""What is seen between the choice of the setup and its window: a small window that says what is being opened, with a progress bar.

The windows are made in the thread that also draws, so nothing moves by itself meanwhile. The bar goes on with each step, and the
loading symbol turns as long as modules are waited for.
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from . import theme


class Opening(QtWidgets.QWidget):
    def __init__(self, name: str, steps: int):
        """steps: how often step() will be called."""
        super().__init__(None, QtCore.Qt.WindowType.SplashScreen | QtCore.Qt.WindowType.FramelessWindowHint)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_QuitOnClose, False)  # the program goes on after it
        self.setWindowTitle("pyRIS")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*[2 * SIZE["padding"]] * 4)
        lay.setSpacing(SIZE["padding"])
        lay.addWidget(QtWidgets.QLabel(f"Opening {name}"))
        self.bar = QtWidgets.QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, steps + 1)
        self.bar.setValue(0)
        lay.addWidget(self.bar)
        self.status = theme.Status("busy", "Loading the program")
        lay.addWidget(self.status)
        self.setFixedWidth(360)
        self.adjustSize()
        screen = QtGui.QGuiApplication.screenAt(QtGui.QCursor.pos()) or QtGui.QGuiApplication.primaryScreen()
        self.move(screen.availableGeometry().center() - self.rect().center())
        self.show()
        self.repaint()

    def wait(self, ready) -> None:
        """Until ready() is true; the symbol turns meanwhile."""
        loop, look = QtCore.QEventLoop(), QtCore.QTimer()
        look.timeout.connect(lambda: ready() and loop.quit())
        look.start(5)
        if not ready():
            loop.exec()
        look.stop()

    def step(self, words: str) -> None:
        """What begins now. Drawn at once, without letting anything else happen: half a window may be there already."""
        self.bar.setValue(self.bar.value() + 1)
        self.status.set("busy", words)
        self.repaint()

    def end(self) -> None:
        """As soon as the window that was opened has been drawn."""
        QtCore.QTimer.singleShot(0, self, self._end)

    def _end(self) -> None:
        self.hide()
        self.deleteLater()
