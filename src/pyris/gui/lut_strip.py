"""The strip with the histogram, its limits and the colours, for pictures that something else draws: the pages of Quests, a z series in 3D, a hologram."""

from __future__ import annotations

import numpy as np
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from .image_panel import ImagePanel

HIGH = 66  # pixels: height of the histogram with the bar of colours
WIDE = 302  # from here on the buttons have room for their whole words
MANY = 65_536  # values are enough for a histogram


class LutStrip(ImagePanel):
    """The contrast of an image panel alone, with the buttons in one row below it."""

    changed = QtCore.Signal()  # limits, gamma or colours
    detachable = False

    def __init__(self, kind: str):
        super().__init__("", (100, 100), kind=kind)
        self.title.hide()
        self.info.hide()
        self.sensor_rect.hide()
        self.hist.axis.hide()  # these values mean nothing to anybody
        self.hist_view.ci.layout.setContentsMargins(0, 0, 0, 0)
        self.hist_view.setBackground(None)  # as the window: it is not one more picture
        self.hist_view.setFixedHeight(HIGH)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        row.addWidget(self.auto)
        row.addStretch(1)
        for w in (self.color_btn, self.full_btn, self.zoom_btn):
            row.addWidget(w)
        self.layout().setSpacing(SIZE["gap"])
        self.layout().addWidget(self.hist_view)
        self.layout().addLayout(row)
        self.hist.sigLookupTableChanged.connect(lambda *_: self.changed.emit())

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        room = self.width() >= WIDE
        self.auto.setText("Auto contrast" if room else "Auto")
        self.full_btn.setText("Full range" if room else "Full")

    def best(self) -> tuple[float, float]:
        """The limits of Auto contrast: the pictures have been put on a common scale, on which these suit them."""
        raise NotImplementedError

    def _aim_at(self, _frame):
        self._follower.start(*self.best())
        self._set_levels(*self.best())

    def _set_levels(self, lo, hi, drawn=None):
        super()._set_levels(lo, hi, drawn)
        self.changed.emit()

    def _region_changed(self):
        super()._region_changed()
        self.changed.emit()


class SceneLut(LutStrip):
    """For the points of a stack in 3D, whose brightness goes from 0 to 255."""

    def __init__(self, words: str = "", limits: tuple[float, float] = (0.0, 255.0)):
        """words: what it is for, if there are several of them."""
        self.limits = limits
        super().__init__("bytes")
        self.glw.hide()
        self.title.setText(words)
        self.title.setVisible(bool(words))
        self.auto.setToolTip("Limits that suit most z series. Off: they stay where you put them")
        self.auto.setChecked(True)
        self.offer(limits)

    def best(self):
        return self.limits

    def offer(self, limits: tuple[float, float]) -> None:
        """What Auto contrast gives from now on."""
        self.limits = limits
        if self.auto.isChecked():
            self._aim_at(None)
            self._place_axis()

    def put(self, state: list | None) -> None:
        """As it was (state()), or as at first."""
        auto, low, high, gamma = state or (True, *self.limits, 1.0)
        self._follower.reset()
        self.auto.setChecked(bool(auto))
        self.set_gamma(gamma)
        self._set_levels(*(self.limits if auto else (float(low), float(high))))
        self._place_axis()

    def state(self) -> list | None:
        """None: as at first."""
        if self.auto.isChecked() and self.curve.gamma == 1:
            return None
        return [self.auto.isChecked(), *(round(v, 1) for v in self.levels()), round(self.curve.gamma, 3)]

    def show_values(self, values: np.ndarray) -> None:
        """uint8, any shape: what the histogram is made from."""
        values = values.ravel()[::max(1, values.size // MANY)]
        rows = max(1, len(values) // 256)
        self.show_frame(values[:len(values) // rows * rows].reshape(rows, -1) if len(values) else np.zeros((1, 1), np.uint8), (0, 0, 100, 100), 1)

    def colors(self, plain: bool = False) -> np.ndarray:
        """[256, 3] from the lower limit to the upper one, with the gamma. plain: in grey, how bright alone."""
        at = np.linspace(0, 1, 256)
        if plain:
            return np.repeat(np.rint(255 * at ** self.curve.gamma).astype(np.uint8)[:, None], 3, 1)
        table = np.asarray(self.hist.getLookupTable(None, 256, False))[:, :3]
        return table[np.rint(at * (len(table) - 1)).astype(int)].astype(np.uint8)

    def table(self) -> np.ndarray:
        """[256, 3]: the colour of each brightness from 0 to 255."""
        low, high = self.levels()
        share = np.clip((np.arange(256) - low) / max(high - low, 1), 0, 1)
        return self.colors()[np.rint(255 * share).astype(int)]
