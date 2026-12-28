"""ROIs drawn on the images to see their activity, the same on the Acquire page of the two-photon setups and in the data viewer. They are a
view for the moment and are not saved."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..engine.playback import Region
from ..engine.twophoton.rois import moved
from labstyle import icon

from . import theme

SHAPES = {"rect": "Rectangle", "circle": "Circle", "polygon": "Polygon"}


def go_on(parent, title: str, words: str, yes: str) -> bool:
    """A warning that the user can pass over. Cancel is the default."""
    box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, title, words, parent=parent)
    go = box.addButton(yes, QtWidgets.QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel))
    box.exec()
    return box.clickedButton() is go


def dragged(name: str, shape: str, x0, y0, x1, y1, layer: int = 0, aspect: float = 1.0) -> Region:
    """From a drag: a rectangle from corner to corner, a circle from its centre outwards. aspect: of the panel."""
    if shape == "circle":
        return Region(name, shape, x0, y0, radius=float(np.hypot(x1 - x0, (y1 - y0) / aspect)), layer=layer, aspect=aspect)
    return Region(name, shape, (x0 + x1) / 2, (y0 + y1) / 2, width=abs(x1 - x0), height=abs(y1 - y0), layer=layer)


def reshaped(r: Region, x, y, size) -> Region:
    """After its item was moved or changed on an image (ImagePanel.set_targets)."""
    if r.shape == "polygon":
        return replace(Region.polygon(r.name, size, r.layer), moved=r.moved) if len(size) >= 3 else r
    if r.shape == "circle":
        return Region(r.name, r.shape, float(x), float(y), radius=abs(float(size[0])) / 2, layer=r.layer, aspect=r.aspect)
    return Region(r.name, r.shape, float(x), float(y), width=abs(float(size[0])), height=abs(float(size[1])), layer=r.layer)


def next_name(regions) -> str:
    used = {r.name for r in regions}
    n = len(used) + 1
    while f"R{n}" in used:
        n += 1
    return f"R{n}"


def shape_buttons(chosen) -> dict:
    """{shape: checkable button}, and as None the one to move ROIs, which is on while nothing is drawn. chosen(shape or None) is called on a click."""
    move = QtWidgets.QPushButton()
    move.setIcon(theme.own_icon("arrows-out-cardinal", on="text"))  # it is on nearly always: only a shape that is drawn has the accent colour
    move.setCheckable(True)
    move.setChecked(True)
    move.setAccessibleName("Move ROIs")
    move.setToolTip("Move: drag an ROI, or one of its handles to change its size. Also ends drawing.")
    move.clicked.connect(lambda: chosen(None))
    out = {None: move}
    for shape, words in SHAPES.items():
        b = out[shape] = QtWidgets.QPushButton()
        b.setIcon(theme.shape_icon(shape))
        b.setCheckable(True)
        b.setAccessibleName(f"Draw {words.lower()}")
        b.setToolTip(f"Draw {words.lower()} ROIs. Stays on for several, until you choose Move.")
        b.clicked.connect(lambda on, s=shape: chosen(s if on else None))
    return out


def delete_buttons(one, all_) -> tuple:
    """For the selected ROI, and for all of them."""
    b = QtWidgets.QPushButton()
    b.setIcon(icon("trash"))
    b.setAccessibleName("Delete ROI")
    b.setToolTip("Delete the selected ROI (Delete key)")
    b.clicked.connect(lambda: one())
    every = QtWidgets.QPushButton("Delete all")
    every.setToolTip("Delete all ROIs")
    every.clicked.connect(lambda: all_())
    return b, every


def at_point(regions, x: float, y: float, near: float = 3.0, frame: int | None = 0) -> int | None:
    """Number of the ROI at this point of the image; the smallest if there are several. near: so many pixels beside it count too. frame: that is shown."""
    found, at = [], (x, y)
    for i, r in enumerate(regions):
        down, across = r.beside(frame)
        x, y = at[0] - across, at[1] - down
        if r.shape == "polygon":
            shape = QtGui.QPolygonF([QtCore.QPointF(*c) for c in r.corners])
            hit, size = shape.containsPoint(QtCore.QPointF(x, y), QtCore.Qt.FillRule.OddEvenFill), r.width * r.height
        elif r.shape == "circle":
            high = r.radius * r.aspect
            hit, size = np.hypot((x - r.x) / (r.radius + near), (y - r.y) / (high + near)) <= 1, 4 * r.radius * high
        else:
            hit, size = abs(x - r.x) <= r.width / 2 + near and abs(y - r.y) <= r.height / 2 + near, r.width * r.height
        if hit:
            found.append((size, i))
    return min(found)[1] if found else None


class RoiHands(QtCore.QObject):
    """A click on an ROI selects it, one beside it none. The arrow keys move the selected one by a pixel, with Shift by ten, and the
    Delete key deletes it. The keys belong to the image that was clicked last, so they do nothing while something is typed.
    What a double click does is up to the page."""

    WAYS = {QtCore.Qt.Key.Key_Left: (-1, 0), QtCore.Qt.Key.Key_Right: (1, 0), QtCore.Qt.Key.Key_Up: (0, -1), QtCore.Qt.Key.Key_Down: (0, 1)}

    def __init__(self, parent, shown, selected, select, change, delete, twice=None, there=None):
        """shown(): the ROIs on the images. selected(): number of the selected one among them, or None. select(number or None).
        change(number, region). delete(): the selected one. twice(number or None): for the second click of a double click, in place of select.
        there(panel, x, y): where this place of the image is in the coordinates of the ROIs, if that is another place."""
        super().__init__(parent)
        self.shown, self.selected, self.select, self.change, self.delete, self.twice = shown, selected, select, change, delete, twice or select
        self.there = there or (lambda _panel, x, y: (x, y))
        self.panels = {}

    def add(self, panel) -> None:
        self.panels[panel.glw] = panel
        panel.clicked.connect(lambda x, y, p=panel: self._clicked(p, x, y))
        panel.glw.installEventFilter(self)

    def _clicked(self, panel, x, y):
        if panel.vb.shape_to_draw is None:
            panel.glw.setFocus()
            said = self.twice if panel.twice else self.select
            # after the mouse handler has returned: the items are replaced
            QtCore.QTimer.singleShot(0, lambda: said(at_point(self.shown(), *self.there(panel, x, y), frame=panel.followed)))

    def eventFilter(self, view, ev):
        if ev.type() not in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.ShortcutOverride):
            return False
        i, way = self.selected(), self.WAYS.get(ev.key())
        delete = ev.key() == QtCore.Qt.Key.Key_Delete
        if i is None or not (way or delete):
            return False
        ev.accept()
        if ev.type() == QtCore.QEvent.Type.KeyPress:
            if delete:
                self.delete()
            else:
                step = 10 if ev.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier else 1
                panel = self.panels[view]
                way = [-step * d if f else step * d for d, f in zip(way, panel.flip)]  # to where it goes on the screen
                (x, y), (x0, y0) = self.there(panel, *way), self.there(panel, 0, 0)
                self.change(i, moved(self.shown()[i], x - x0, y - y0))
        return True
