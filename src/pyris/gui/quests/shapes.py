"""Spine by me: is it a spine, and which shape has it? Four buttons with a drawing, all to one scale, below each the usual sizes
(engine/quests/shapes.py), and below them the answers without a shape."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ...engine.quests.files import NO, UNSURE, YES
from ...engine.quests.shapes import SIZES, SPINE_SHAPES
from .. import theme

ALWAYS = ("None (F)", "This is not a spine (F, or arrow to the left)"), ("Cannot tell (D)", "Cannot tell whether this is a spine (D, or arrow down)"), \
    ("Spine, shape unclear (→)", "It is a spine, but its shape is not clear (arrow to the right, or Enter)")
AT_END = ("", ""), ("Not sure (D)", "Cannot tell whether a spine is missing (D, or arrow down)"), ("None missing (F)", "Every spine has a mark (F, or arrow to the right)")
WIDE = 430  # pixels, with the names of the sizes
DRAWN = 64, 116  # width and height of a drawing in its own units: 40 of them are 1 µm
HIGH, LOW = 56, 40  # pixels: height of a drawing; in a low window
SHOWN_MS = 120  # so long a button looks pressed, if its key was pressed
SOURCE = ("Half of them: {more}\nMedian in the somatosensory cortex of a mouse, measured in the electron microscopy of Kasthuri et al. 2015.\n"
          "To compare with only: here a spine looks larger, because the microscope blurs it")


class SpineShapes(QtWidgets.QWidget):
    said = QtCore.Signal(int, int)  # NO | UNSURE | YES, and with YES the place in SPINE_SHAPES, or UNSURE

    def __init__(self):
        super().__init__()
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(SIZE["gap"])
        grid.setVerticalSpacing(0)
        middle = QtCore.Qt.AlignmentFlag.AlignHCenter
        self.hint = theme.ElidedLabel()
        grid.addWidget(self.hint, 0, 0, 1, len(SPINE_SHAPES) + 1, middle)
        self.buttons, self.names, self.drawings, self.sizes = [], [], [], []
        self._low = False
        for c, shape in enumerate(SPINE_SHAPES, 1):
            b = QtWidgets.QPushButton()
            b.setAccessibleName(shape.name)
            b.setToolTip(self._about(shape))
            b.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Expanding)  # as wide as the others, as high as its row
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # the keys of the keyboard stay with the page
            b.clicked.connect(lambda _on=False, k=c - 1: self.said.emit(YES, k))
            lay = QtWidgets.QGridLayout(b)
            lay.setContentsMargins(*4 * (SIZE["gap"] // 2,))
            lay.setSpacing(0)
            drawing = QtWidgets.QLabel()
            name = QtWidgets.QLabel(shape.name)
            self.names.append(name)
            key = theme.label(shape.key, "numbers")
            for w, row, where in ((drawing, 0, middle), (key, 0, QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop), (name, 1, middle)):
                w.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                lay.addWidget(w, row, 0, where)
            grid.addWidget(b, 1, c)
            grid.setColumnStretch(c, 1)
            self.buttons.append(b)
            b.installEventFilter(self)
            self.drawings.append(drawing)
        for r, size in enumerate(SIZES):
            self.sizes.append(theme.label(size))
            grid.addWidget(self.sizes[-1], r + 3, 0)
            for c, shape in enumerate(SPINE_SHAPES, 1):
                value = theme.label(shape.usual[r], "numbers")
                if shape.usual[r] != "–":
                    value.setToolTip(SOURCE.format(more=shape.more[r]))
                self.sizes.append(value)
                grid.addWidget(value, r + 3, c, middle)
        grid.setRowMinimumHeight(2, SIZE["gap"] // 2)
        self.scale = theme.label("Sizes in cortex")
        self.scale.setToolTip("The drawings are all to one scale")
        self.sizes.append(self.scale)
        grid.addWidget(self.scale, 1, 0, QtCore.Qt.AlignmentFlag.AlignBottom)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.others = {}
        for answer in (NO, UNSURE, YES):
            b = self.others[answer] = QtWidgets.QPushButton()
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _on=False, answer=answer: self.said.emit(answer, UNSURE))
            row.addWidget(b)
        set_kind(self.others[YES], "quiet")
        grid.setRowMinimumHeight(len(SIZES) + 3, SIZE["gap"])
        grid.addLayout(row, len(SIZES) + 4, 0, 1, len(SPINE_SHAPES) + 1, middle)
        self.set_low(False)
        self.show_sizes(False)
        self.ask()

    def ask(self, at_end: bool = False, clicked: bool = False, shape: int = UNSURE) -> None:
        """at_end: whether a spine is missing. The drawings then say which shape the one has that was `clicked` last."""
        for b, (words, tip) in zip(self.others.values(), AT_END if at_end else ALWAYS):
            b.setVisible(bool(words))
            b.setText(words)
            b.setToolTip(tip or "Your answer")
        for k, (b, name) in enumerate(zip(self.buttons, self.names)):
            b.setEnabled(clicked or not at_end)
            name.setText(f"<b>{SPINE_SHAPES[k].name}</b>" if at_end and clicked and k == shape else SPINE_SHAPES[k].name)

    @staticmethod
    def _about(shape) -> str:
        """What one reads with the mouse on a drawing: how it looks, and the usual sizes."""
        rows = "".join(f"<tr><td>{size}&nbsp;&nbsp;</td><td align='right'>{usual}</td></tr>" for size, usual in zip(SIZES, shape.usual) if usual != "–")
        return f"<p><b>{shape.name}</b> ({shape.key}): {shape.looks}</p><p>Usual sizes in the cortex of a mouse:</p><table>{rows}</table>"

    def eventFilter(self, b, ev) -> bool:
        """At once, and not only after a while: it is what one looks for with the mouse."""
        if ev.type() == QtCore.QEvent.Type.Enter and not self.sizes[0].isVisible():
            QtWidgets.QToolTip.showText(b.mapToGlobal(QtCore.QPoint(0, b.height())), b.toolTip(), b)
        return super().eventFilter(b, ev)

    def show_sizes(self, on: bool) -> None:
        """The table below the drawings."""
        for w in self.sizes:
            w.setVisible(on)

    def set_low(self, low: bool) -> None:
        """Smaller drawings and no hint, so that the pictures above keep their size."""
        high = LOW if low else HIGH
        wide, ratio = round(high * DRAWN[0] / DRAWN[1]), self.devicePixelRatioF()
        for shape, drawing in zip(SPINE_SHAPES, self.drawings):
            drawing.setPixmap(theme.own_icon(f"spine-{shape.name.lower()}").pixmap(QtCore.QSize(wide, high), ratio))
            drawing.setFixedSize(wide, high)
        self.hint.setVisible(not low)
        self.layout().setRowMinimumHeight(0, 0 if low else self.fontMetrics().lineSpacing() + SIZE["gap"] // 2)
        self.layout().setRowMinimumHeight(1, high + self.fontMetrics().lineSpacing() + SIZE["gap"] + 2)

    def press(self, answer: int, shape: int = UNSURE) -> None:
        """Its key was pressed on the keyboard."""
        b = self.others[answer] if shape == UNSURE else self.buttons[shape]
        b.setDown(True)
        QtCore.QTimer.singleShot(SHOWN_MS, b, lambda: b.setDown(False))
