"""How far the present field of view is from the one of a reference image, in x, y and z, with a button that goes there.

The reference is that of a loaded file or of any saved location (Compare). It is shown beside the live image and laid over it, here
and, with the button, in the large images."""

from __future__ import annotations

import time

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from ...engine.twophoton.devices import LOCKED
from .. import theme
from ..image_panel import view_flip

AXES = (("x", "x", ("right", "left")), ("y", "y", ("down", "up")), ("z_fine", "Fine z", ("deeper", "higher")))
SMALL_UM = 0.05  # shown as 0.0: no direction


def direction(axis: str, by: float, flip=(False, False)) -> str:
    """Which arrow of the Stage panel moves the stage by this. For x and y these follow the view, also if it is flipped."""
    words = next(w for a, _, w in AXES if a == axis)
    if abs(by) < SMALL_UM:
        return ""
    return words[(by < 0) != {"x": flip[0], "y": flip[1]}.get(axis, False)]


def signed(v: float) -> str:
    """With one decimal; never -0.0."""
    return f"{v:+,.1f}" if abs(v) >= SMALL_UM else "0.0"


def field_part(image, roi, full) -> np.ndarray:
    """0 to 255 in the full field, every second pixel."""
    out = np.zeros((full[1], full[0]), np.float32)
    a = image.astype(np.float32)
    low, high = np.percentile(a[::4, ::4], (20, 99.7))
    x, y, w, h = roi
    out[y:y + h, x:x + w] = np.clip((a - low) / max(high - low, 1.0), 0, 1)
    return (255 * out[::2, ::2]).astype(np.uint8)


class Overlay(QtWidgets.QWidget):
    """The full field twice: the reference alone, and with the present image laid over it."""

    HEIGHT = 156

    def __init__(self):
        super().__init__()
        self.setFixedHeight(self.HEIGHT)
        self.setToolTip("Left: the reference image. Right: the live image in the colour of its channel and the reference in the opposite "
                        "colour. Where they agree it is white.")
        self.images, self.high = None, 1.0  # height / width
        self.flip = (False, False)

    def show_pair(self, reference, ref_roi, live, live_roi, full, color, first_line=0):
        """color: of the channel. first_line: the field begins there, below the flyback."""
        r = field_part(reference, ref_roi, full)[first_line // 2:]
        both = np.zeros((*r.shape, 3), np.float32)
        for image, name in zip((live, reference), theme.over_colors(color)):
            if image is not None:
                part = r if image is reference else field_part(live, live_roi, full)[first_line // 2:]
                both += part[..., None] * (np.array(theme.rgb(name), np.float32) / 255)
        self.images = []
        for a in (np.dstack([r, r, r]), np.clip(both, 0, 255).astype(np.uint8)):
            self.images.append(QtGui.QImage(a.data, a.shape[1], a.shape[0], 3 * a.shape[1], QtGui.QImage.Format.Format_RGB888).copy())
        self.high = 1 - first_line / full[1]  # the field with the flyback is a square
        self.update()

    def paintEvent(self, _ev):
        if not self.images:
            return
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        gap = SIZE["gap"]
        wide = min((self.width() - gap) // 2, int(self.height() / self.high))
        left = (self.width() - 2 * wide - gap) // 2
        for k, image in enumerate(self.images):
            p.drawImage(QtCore.QRect(left + k * (wide + gap), 0, wide, round(wide * self.high)), image.mirrored(*self.flip))


class FindPanel(theme.Panel):
    """Shown while there is a reference: of a loaded file, or of a saved location."""

    found = QtCore.Signal()  # the reference has a (new) place
    lay_over = QtCore.Signal(bool)  # the reference over the large live images

    def __init__(self, engine, panels, problem):
        super().__init__("Find reference")
        self.engine, self.finder, self.panels, self.problem = engine, engine.finder, panels, problem
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.file = theme.ElidedLabel()
        self.overlay = Overlay()
        self.over = QtWidgets.QPushButton("Lay over live image")
        self.over.setCheckable(True)
        self.over.setIcon(theme.own_icon("overlay"))
        self.over.setToolTip("Show the reference over the large live images, in the colour opposite to that of the channel: magenta over "
                             "green, cyan over red. Where they agree it is white. Display only.")
        self.over.toggled.connect(self.lay_over)
        v.addLayout(theme.side_by_side((self.file, 1), (self.over, 0)))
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
                                "The stage is in the end where it was. The saved locations of a mouse move with it only while "
                                "they are not found yet; later this is a check that changes nothing.")
        self.measure.clicked.connect(self.check)
        self.status = theme.Status(short=True)
        v.addWidget(self.status)
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(SIZE["gap"])
        grid.setVerticalSpacing(0)
        self.values, self.names = {}, {}
        for c, (a, words, _) in enumerate(AXES):
            name = self.names[a] = theme.label(words)
            name.setToolTip("How far the stage has to move from where it is now, to be where the images agree best. The word says which "
                            "arrow of the Stage panel does it")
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
        self.here.setToolTip("Take the present location as that of the reference: found by eye, or after Move there. The other places of "
                             "the file, or all saved locations of the mouse, move with it.")
        self.here.clicked.connect(self._here)
        self.calibrate = QtWidgets.QPushButton("Calibrate")
        self.calibrate.setToolTip("Measure how the image moves with the stage. It moves "
                                  f"{engine.cfg['stage']['calibration_um']:g} µm in x and y and returns. Needed once, and after the "
                                  "stage was rotated or the optics were changed.")
        self.calibrate.clicked.connect(lambda: self._try(self.finder.calibrate))
        v.addLayout(theme.side_by_side((self.measure, 1), (self.move, 1)))
        v.addLayout(theme.side_by_side((self.range, 1), (self.calibrate, 1), (self.here, 1)))
        self._anchor, self._t = None, 0.0
        self.setVisible(False)

    def _try(self, do, *args):
        try:
            do(*args)
        except Exception as error:
            self.problem(str(error))
        self.update_state()

    @staticmethod
    def _far(way) -> str:
        far = float(np.linalg.norm(list(way.values()))) if way else 0.0
        return f"{far:,.1f} µm from here" if far >= SMALL_UM else "here"

    def check(self):
        """Compares: Measure shift, and after a go-to. In x and y only while pyRIS may not move the stage."""
        self._try(self.finder.measure, 0 if self.engine.stage_locked else self.range.value())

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
        self.over.setVisible(bool(ref["images"]))
        self.overlay.setVisible(bool(ref["images"]) and not self.over.isChecked())  # else it is there, larger
        r, e = f.result, self.engine
        free = not f.busy and e.state in ("idle", "live") and e.links["stage"].connected
        calibrated = f.px_per_um is not None
        self.measure.setEnabled(free and calibrated)
        self.range.setEnabled(free)
        self.calibrate.setEnabled(free)
        self.here.setEnabled(free and bool(f.file and f.file["stage"].get("position")))
        self.move.setEnabled(free and r is not None and r.clear and bool(r.target))
        locked = e.stage_locked
        theme.lock([self.move, self.calibrate], LOCKED if locked else "")
        theme.lock([self.range], f"Compared in x and y only, at the present depth. {LOCKED}" if locked else "")
        to_go = f.to_go()
        flip = view_flip(e.cfg)
        for a, name, _ in AXES:
            known = a in to_go
            where = direction(a, to_go[a], flip) if known else ""
            self.names[a].setText(f"{name}, {where}" if where else name)
            self.values[a].setText(f"{signed(to_go[a])} µm" if known else "–")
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
            self.status.set("ok", f"{'Checked in x and y' if r.remaining else 'Found'}: {self._far(to_go)}, similarity {100 * r.score:.0f} %, "
                                  f"turned {signed(r.angle)}°")
        elif not calibrated:
            self.status.set("warning", "Never calibrated, and that moves the stage: locked" if locked else
                            "First press Calibrate, once for this stage")
        elif f.anchor is not None or (f.file and f.file.get("place") is not None and not e.mouse.hold):
            self.status.set("idle", f"Not measured. Saved {self._far(f.away())}")
        else:
            self.status.set("idle", "Not measured yet")
        if f.anchor is not self._anchor:
            self._anchor = f.anchor
            self.found.emit()
        now = time.time()
        if now - self._t > 0.3 and not self.overlay.isHidden():
            self._t = now
            p = next((x for x in self.panels if not x.isHidden() and ref["images"].get(x.channel)), None)
            if p is not None:
                stack = ref["images"][p.channel]
                live, roi = p.live or (None, None)
                self.overlay.flip = flip
                self.overlay.show_pair(stack[min(e.layer, len(stack) - 1)], ref["roi"], live, roi, (e.sensor.width, e.sensor.height),
                                       theme.channel_color(e.cfg, p.channel), int(e.cfg["scan"]["flyback_lines"]))
