"""Finds the field of view of a loaded reference image again: how far it is in x, y and z, and a button that goes there."""

from __future__ import annotations

import time

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from .. import theme
from ..image_panel import view_flip

AXES = (("x", "x"), ("y", "y"), ("z_fine", "Fine z"))


class Overlay(QtWidgets.QWidget):
    """The full field: reference in magenta, present image in green, white where they agree."""

    HEIGHT = 156

    def __init__(self):
        super().__init__()
        self.setFixedHeight(self.HEIGHT)
        self.setToolTip("Reference in magenta, present image in green. Where they agree it is white.")
        self.image, self.high = None, 1.0  # height / width
        self.flip = (False, False)

    @staticmethod
    def _part(image, roi, full) -> np.ndarray:
        """0 to 255 in the full field, every second pixel."""
        out = np.zeros((full[1], full[0]), np.float32)
        a = image.astype(np.float32)
        low, high = np.percentile(a[::4, ::4], (20, 99.7))
        x, y, w, h = roi
        out[y:y + h, x:x + w] = np.clip((a - low) / max(high - low, 1.0), 0, 1)
        return (255 * out[::2, ::2]).astype(np.uint8)

    def show_pair(self, reference, ref_roi, live, live_roi, full, first_line=0):
        """first_line: the field begins there, below the flyback."""
        r = self._part(reference, ref_roi, full)
        g = self._part(live, live_roi, full) if live is not None else np.zeros_like(r)
        a = np.ascontiguousarray(np.dstack([r, g, r])[first_line // 2:])
        self.image = QtGui.QImage(a.data, a.shape[1], a.shape[0], 3 * a.shape[1], QtGui.QImage.Format.Format_RGB888).copy()
        self.high = 1 - first_line / full[1]  # the field with the flyback is a square
        self.update()

    def paintEvent(self, _ev):
        if self.image is None:
            return
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        wide = min(self.width(), int(self.height() / self.high))
        p.drawImage(QtCore.QRect((self.width() - wide) // 2, 0, wide, round(wide * self.high)), self.image.mirrored(*self.flip))


class FindPanel(theme.Panel):
    """Shown while a file with reference images is loaded."""

    found = QtCore.Signal()  # the reference has a (new) place

    def __init__(self, engine, panels, problem):
        super().__init__("Find reference")
        self.engine, self.finder, self.panels, self.problem = engine, engine.finder, panels, problem
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.file = theme.ElidedLabel()
        v.addWidget(self.file)
        self.overlay = Overlay()
        v.addWidget(self.overlay)
        self.range = QtWidgets.QSpinBox()
        self.range.setRange(0, 200)
        self.range.setValue(30)
        self.range.setSingleStep(5)
        self.range.setPrefix("± ")
        self.range.setSuffix(" µm")
        self.range.setSpecialValueText("x and y only")
        self.range.setToolTip("How far above and below the present depth to look. The stage moves in fine z during this and "
                              "then returns.")
        self.measure = QtWidgets.QPushButton("Measure shift")
        self.measure.setToolTip("Compare the live image with the reference, also at other depths, and suggest a move. "
                                "The stage is in the end where it was.")
        self.measure.clicked.connect(lambda: self._try(self.finder.measure, self.range.value()))
        self.status = theme.Status(short=True)
        v.addWidget(self.status)
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(SIZE["gap"])
        grid.setVerticalSpacing(0)
        self.values = {}
        for c, (a, words) in enumerate(AXES):
            name = theme.label(words)
            name.setToolTip("From here to the reference")
            grid.addWidget(name, 0, c)
            self.values[a] = theme.label("–", "numbers")
            grid.addWidget(self.values[a], 1, c)
            grid.setColumnStretch(c, 1)
        v.addLayout(grid)
        self.move = QtWidgets.QPushButton("Move there")
        self.move.setIcon(theme.own_icon("go-to"))
        self.move.setToolTip("Make the suggested move, then measure x and y once more")
        self.move.clicked.connect(lambda: self._try(self.finder.move))
        self.here = QtWidgets.QPushButton("Here it is")
        self.here.setIcon(theme.own_icon("set-here"))
        self.here.setToolTip("Found by eye: take the present location as that of the reference. The other places of the file "
                             "are counted from here.")
        self.here.clicked.connect(self._here)
        self.calibrate = QtWidgets.QPushButton("Calibrate")
        self.calibrate.setToolTip("Measure how the image moves with the stage. It moves "
                                  f"{engine.cfg['stage']['calibration_um']:g} µm in x and y and returns. Needed once, and after the "
                                  "stage was rotated or the optics were changed.")
        self.calibrate.clicked.connect(lambda: self._try(self.finder.calibrate))
        v.addLayout(theme.side_by_side((self.range, 1), (self.calibrate, 1), (self.here, 1)))
        v.addLayout(theme.side_by_side((self.measure, 1), (self.move, 1)))
        self._anchor, self._t = None, 0.0
        self.setVisible(False)

    def _try(self, do, *args):
        try:
            do(*args)
        except Exception as error:
            self.problem(str(error))
        self.update_state()

    def _here(self):
        self._try(self.finder.here_it_is)
        self.finder.result = None
        self.update_state()

    def update_state(self):
        f, ref = self.finder, self.engine.reference
        self.setVisible(bool(ref and (ref["images"] or ref.get("place"))))
        if self.isHidden():
            return
        self.file.setText(ref["name"] if ref["images"] else f"{ref['name']}, saved without an image")
        self.overlay.setVisible(bool(ref["images"]))
        r, e = f.result, self.engine
        free = not f.busy and e.state in ("idle", "live") and e.links["stage"].connected
        calibrated = f.px_per_um is not None
        self.measure.setEnabled(free and calibrated)
        self.range.setEnabled(free)
        self.calibrate.setEnabled(free)
        self.here.setEnabled(free and bool(f.file and f.file["stage"].get("position")))
        self.move.setEnabled(free and r is not None and r.clear and bool(r.target))
        to_go = f.to_go()
        for a, _ in AXES:
            known = a in to_go
            self.values[a].setText(f"{to_go[a]:+,.1f} µm" if known else "–")
            self.values[a].setToolTip(f"± {r.error[a]:.2f} µm between two halves of the images" if known else "")
        if f.busy:
            self.status.set("active", f.busy)
        elif f.error:
            self.status.set("warning" if f.error == "Stopped." else "error", f.error)
        elif r is not None and not r.clear:
            self.status.set("warning", "Not found here. Go nearer, or look farther in z")
        elif r is not None and r.edge:
            self.status.set("warning", f"Probably farther {r.edge}: move, then measure again")
        elif r is not None:
            words = f"similarity {100 * r.score:.0f} %, turned {r.angle:+.1f}°"
            self.status.set("ok", f"{'Checked' if r.remaining else 'Found'}: {words}")
        elif not calibrated:
            self.status.set("warning", "First press Calibrate, once for this stage")
        elif f.anchor is not None:
            self.status.set("ok", "Place of the reference is known")
        else:
            self.status.set("idle", "Not measured yet")
        if f.anchor is not self._anchor:
            self._anchor = f.anchor
            self.found.emit()
        now = time.time()
        if now - self._t > 0.3:
            self._t = now
            p = next((x for x in self.panels if not x.isHidden() and ref["images"].get(x.channel)), None)
            if p is not None:
                stack = ref["images"][p.channel]
                live, roi = p.live or (None, None)
                self.overlay.flip = view_flip(e.cfg)
                self.overlay.show_pair(stack[min(e.layer, len(stack) - 1)], ref["roi"], live, roi, (e.sensor.width, e.sensor.height),
                                       int(e.cfg["scan"]["flyback_lines"]))
