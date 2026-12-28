"""How far the present field of view is from the one of a reference image, in x, y and z, with a button that goes there.

A part of Saved locations: the reference is the image of the location that is chosen there. Two buttons show it in place of the live
images or over them."""

from __future__ import annotations

import numpy as np
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.twophoton.devices import LOCKED
from .. import theme
from ..image_panel import view_flip
from ..regions import go_on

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


def calibrate_button(engine) -> QtWidgets.QPushButton:
    b = QtWidgets.QPushButton("Calibrate")
    b.setToolTip(f"Measures how the image moves with the stage. It moves {engine.cfg['stage']['calibration_um']:g} µm in x and y and returns, while "
                 "the laser scans. Again after a turn of the stage or new optics")
    return b


def is_free(engine) -> bool:
    return not engine.finder.busy and engine.state in ("idle", "live") and engine.links["stage"].connected


class CalibrationPart(QtWidgets.QWidget):
    """Of the Settings page, section Stage: when it was last measured how the image moves with the stage, and the button for it."""

    def __init__(self, engine):
        super().__init__()
        self.engine, self._asked = engine, False
        self.button = calibrate_button(engine)
        self.button.clicked.connect(self._start)
        self.status = theme.Status()
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.status, 1)
        lay.addWidget(self.button)
        self.update_state()

    def _start(self):
        self._asked = True
        try:
            self.engine.finder.calibrate()
        except Exception as error:
            self.engine.finder.error = str(error)
        self.update_state()

    def update_state(self):
        e, f = self.engine, self.engine.finder
        self.button.setEnabled(is_free(e))
        theme.lock([self.button], LOCKED if e.stage_locked else "")
        c = e.map.calibration
        if self._asked and (f.busy or f.error):
            self.status.set("busy" if f.busy else "error", f.busy or f.error)
        elif "px_per_um" not in c:
            self.status.set("warning", "Not yet measured how the image moves with the stage. Find reference needs it")
        elif f.px_per_um is None:
            self.status.set("warning", f"Calibrated {c['measured']}, but at another rotation of the stage")
        else:
            x, y = f.um_per_px()
            self.status.set("ok", f"Calibrated {c['measured']}: a pixel is {x:.3f} x {y:.3f} µm")


class FindPanel(theme.Fold):
    found = QtCore.Signal()  # the reference has a (new) place
    alone_switched = QtCore.Signal(bool)  # the reference in place of the live images
    lay_over = QtCore.Signal(bool)  # the reference over the live images

    def __init__(self, engine, problem):
        super().__init__("Find reference")
        self.engine, self.finder, self.problem = engine, engine.finder, problem
        v = self.body
        self.caret.setChecked(True)
        self.alone = QtWidgets.QPushButton("Show saved image")
        self.alone.setCheckable(True)
        self.alone.setToolTip("Show the image that was saved with this location in place of the live one. Click again for the live image. Display only.")
        self.alone.toggled.connect(self.alone_switched)
        self.over = QtWidgets.QPushButton("Lay over live image")
        self.over.setCheckable(True)
        self.over.setIcon(theme.own_icon("overlay"))
        self.over.setToolTip("Show the reference over the live images, in the colour opposite to that of the channel: magenta over "
                             "green, cyan over red. Where they agree it is white. Display only.")
        self.over.toggled.connect(self.lay_over)
        v.addLayout(theme.side_by_side((self.alone, 1), (self.over, 1)))
        self.range = QtWidgets.QSpinBox()
        self.range.setRange(0, 200)
        self.range.setValue(30)
        self.range.setSingleStep(5)
        self.range.setPrefix("± ")
        self.range.setSuffix(" µm")
        theme.word_at_lowest(self.range, "x and y only")
        self.range.setToolTip("How far above and below the present depth to look. The stage moves in fine z during this and "
                              "then returns.")
        self.measure = QtWidgets.QPushButton("Measure shift")
        self.measure.setToolTip("Compares the live image with the reference, also at other depths, and suggests a move. The stage moves and ends "
                                "where it was. If the location is not where it was saved, it asks whether to update")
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
        self.here.setToolTip("Take the present location as that of the reference: found by eye, or after Move there. It asks before "
                             "saved locations change")
        self.here.clicked.connect(self._here)
        self.calibrate = calibrate_button(engine)  # only while there is none; later in Settings, Stage
        self.calibrate.clicked.connect(lambda: self._try(self.finder.calibrate))
        v.addLayout(theme.side_by_side((self.measure, 1), (self.move, 1)))
        v.addLayout(theme.side_by_side((self.range, 1), (self.calibrate, 1), (self.here, 1)))
        self._anchor, self._asking = None, False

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
        shift = self.finder.here()
        if shift:
            if not self._may_change(shift):
                return
            self._try(self.finder.change_places, shift)
        else:
            self._try(self.finder.here_it_is)
        self.finder.result = None
        self.update_state()

    def _measured(self):
        """Found clearly, but not where it was saved: the saved locations are outdated."""
        shift = self.finder.proposed
        self.finder.proposed = None
        try:
            if shift is not None and (not shift or self._may_change(shift)):
                self._try(self.finder.change_places, shift)
        finally:
            self._asking = False

    def _may_change(self, shift) -> bool:
        """First what pyRIS recommends, then why, then what each button does."""
        m, name, n = self.engine.mouse, shift.place.name, len(self.engine.map.locations)
        which = f"all {n} saved locations" if n > 1 else "the saved location"
        yes = "Update all" if n > 1 else "Update"
        off = ", ".join(f"{a} {signed(v)} µm" for a, v in shift.by.items()) + (f", turned {signed(shift.turn)}°" if abs(shift.turn) >= SMALL_UM else "")
        if shift.score is None:
            words = (f"pyRIS recommends: Cancel, and press Measure shift first.\n\nWhy: the stage is {shift.far:.0f} µm from where {name} was saved ({off}), "
                     f"and pyRIS has not compared the images here. It cannot tell whether this is {name}.")
        else:
            since = "The mouse was mounted again" if m.hold else "The tissue, the mouse or the stage has shifted"
            words = (f"pyRIS recommends: update {which}.\n\nWhy: the image of {name} matches clearly (similarity {100 * shift.score:.0f} %), but {shift.far:.0f} µm from "
                     f"where it was saved ({off}). {since}, so the saved positions are outdated.")
        words += f"\n\n{yes}: only the positions change, so that Go to fits again. The original reference images are kept. " + (
            "So are the files of earlier sessions." if m.mouse else "The old positions are replaced.")
        words += "\n\nCancel: nothing saved changes. " + (
            "Go to stays off until a location is found." if m.hold else f"Go to still leads to the old position of {name}.")
        words += f"\n\nTo replace the reference image too: update, go to {name}, then press Replace reference."
        return go_on(self, "Update saved locations?", words, yes)

    def update_state(self):
        f, ref = self.finder, self.engine.reference
        images = bool(ref and ref["images"])
        self.title.setText("Find reference" + (f": {ref['name']}" + ("" if images else ", saved without an image") if ref else ""))
        for b in (self.alone, self.over):
            b.setEnabled(images)
        r, e = f.result, self.engine
        free = is_free(e)
        calibrated = f.px_per_um is not None
        self.measure.setEnabled(free and calibrated and images)
        self.range.setEnabled(free)
        self.calibrate.setVisible(not calibrated)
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
            self.status.set("busy", f.busy)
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
            self.status.set("idle", "Not measured yet" if ref else "First choose a location")
        if f.proposed is not None and not f.busy and not self._asking:
            self._asking = True
            QtCore.QTimer.singleShot(0, self._measured)
        if f.anchor is not self._anchor:
            self._anchor = f.anchor
            self.found.emit()
