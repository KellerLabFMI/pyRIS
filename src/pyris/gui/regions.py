"""ROIs drawn with the mouse, the same on the Acquire page of the two-photon setups and on Playback."""

from __future__ import annotations

import numpy as np
from PySide6 import QtWidgets

from ..engine.playback import Region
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
        return Region.polygon(r.name, size, r.layer) if len(size) >= 3 else r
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
    """{shape: checkable button}. chosen(shape or None) is called on a click."""
    out = {}
    for shape, words in SHAPES.items():
        b = out[shape] = QtWidgets.QPushButton()
        b.setIcon(theme.shape_icon(shape))
        b.setCheckable(True)
        b.setAccessibleName(f"Draw {words.lower()}")
        b.setToolTip(f"Draw {words.lower()} ROIs. Stays on for several; click again to stop drawing.")
        b.clicked.connect(lambda on, s=shape: chosen(s if on else None))
    return out


def delete_button(one, all_) -> tuple:
    """The button with the two ways to delete ROIs, and the entry for the selected one."""
    b = QtWidgets.QPushButton()
    b.setIcon(icon("trash"))
    b.setAccessibleName("Delete ROI")
    menu = QtWidgets.QMenu(b)
    first = menu.addAction("Delete the selected ROI", one)
    menu.addAction("Delete all ROIs", all_)
    b.setMenu(menu)
    return b, first
