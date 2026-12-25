"""Spine by me: which shape a spine has. Four buttons with a drawing, all to one scale, and below each the usual sizes (engine/quests/shapes.py)."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.quests.shapes import SIZES, SPINE_SHAPES
from .. import theme

WIDE = 430  # pixels, with the names of the sizes
DRAWN = 64, 116  # width and height of a drawing in its own units: 40 of them are 1 µm
HIGH, LOW = 116, 56  # pixels: height of a drawing; in a low window
SHOWN_MS = 120  # so long a button looks pressed, if its key was pressed
SOURCE = ("{more}\nMean and spread, mostly electron microscopy of the hippocampus of rats: Harris et al. 1992, from table 1 of Alimohamadi et al. 2021.\n"
          "To compare with only: here a spine looks larger, because the microscope blurs it")


class SpineShapes(QtWidgets.QWidget):
    said = QtCore.Signal(int)  # place in SPINE_SHAPES

    def __init__(self):
        super().__init__()
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(SIZE["gap"])
        grid.setVerticalSpacing(0)
        middle = QtCore.Qt.AlignmentFlag.AlignHCenter
        self.buttons, self.drawings = [], []
        for c, shape in enumerate(SPINE_SHAPES, 1):
            b = QtWidgets.QPushButton()
            b.setAccessibleName(shape.name)
            b.setToolTip(f"{shape.looks} ({shape.key})")
            b.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Expanding)  # as wide as the others, as high as its row
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # the keys of the keyboard stay with the page
            b.clicked.connect(lambda _on=False, k=c - 1: self.said.emit(k))
            lay = QtWidgets.QGridLayout(b)
            lay.setContentsMargins(*4 * (SIZE["gap"] // 2,))
            lay.setSpacing(0)
            drawing = QtWidgets.QLabel()
            name = QtWidgets.QLabel(shape.name)
            key = theme.label(shape.key, "numbers")
            for w, row, where in ((drawing, 0, middle), (key, 0, QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop), (name, 1, middle)):
                w.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                lay.addWidget(w, row, 0, where)
            grid.addWidget(b, 0, c)
            grid.setColumnStretch(c, 1)
            self.buttons.append(b)
            self.drawings.append(drawing)
        for r, size in enumerate(SIZES):
            grid.addWidget(theme.label(size), r + 2, 0)
            for c, shape in enumerate(SPINE_SHAPES, 1):
                value = theme.label(shape.usual[r], "numbers")
                if shape.usual[r] != "–":
                    value.setToolTip(SOURCE.format(more=shape.more[r]))
                grid.addWidget(value, r + 2, c, middle)
        grid.setRowMinimumHeight(1, SIZE["gap"] // 2)
        self.scale = theme.label("Usual sizes")
        self.scale.setToolTip("The drawings are all to one scale")
        grid.addWidget(self.scale, 0, 0, QtCore.Qt.AlignmentFlag.AlignBottom)
        self.set_low(False)

    def set_low(self, low: bool) -> None:
        """Smaller drawings, so that the pictures above keep their size."""
        high = LOW if low else HIGH
        wide, ratio = round(high * DRAWN[0] / DRAWN[1]), self.devicePixelRatioF()
        for shape, drawing in zip(SPINE_SHAPES, self.drawings):
            drawing.setPixmap(theme.own_icon(f"spine-{shape.name.lower()}").pixmap(QtCore.QSize(wide, high), ratio))
            drawing.setFixedSize(wide, high)
        self.layout().setRowMinimumHeight(0, high + self.fontMetrics().lineSpacing() + SIZE["gap"] + 2)

    def press(self, number: int) -> None:
        """Its key was pressed on the keyboard."""
        b = self.buttons[number]
        b.setDown(True)
        QtCore.QTimer.singleShot(SHOWN_MS, b, lambda: b.setDown(False))
