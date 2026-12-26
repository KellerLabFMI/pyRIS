"""A part of the Stage panel: how many µm a pixel is, measured with moves of the stage, by pyRIS or by the user. It says which move comes next, how far the
stage has gone, and what came out. Who knows the size enters it: x and y, each in a field of its own. The heading says what is in use, also while the
part is closed. Engine: pixelsize.py."""

from __future__ import annotations

from PySide6 import QtWidgets

from ...engine.twophoton.devices import LOCKED
from ...engine.twophoton.pixelsize import ENTERED, MEASURED, SETUP
from .. import theme

FROM = {MEASURED: ("ok", "measured"), ENTERED: ("ok", "entered"), SETUP: ("warning", "estimate")}
FROM_TIP = {MEASURED: "Measured with moves of the stage", ENTERED: "Entered by hand",
            SETUP: "From the settings of the setup: it may be an estimate. Enter or measure it here"}
BEGIN = ("Choose a place with much to see. The stage goes along x and back, then along y and back, and pyRIS takes an image at each place. "
         "pyRIS can make the moves if it has control of the stage, or you make them.")
RELEASED = "The control box has the stage: press Take control first."
SAME_SIDE = "Arrive from the same side each time: on the way back go a little too far, then return. Then the play of the stage does not count."
NO_POSITION = "The stage gives no position here. Move it by a distance that you know, and enter it."


def asked(job) -> str:
    """The next move, in words."""
    c, move = job.course, job.wanted
    number = f"Move {len(c.shots)} of {5 if c.z_um else 4}: "
    if move == "z":
        return f"{number}move {c.z_um:g} µm in z, best up, away from the tissue"
    if "back" in move:
        return f"{number}go back to the start in {move[0]}"
    return f"{number}move the stage {c.by_um[move]:g} µm along {move}, to either side"


def found(r) -> str:
    x, y = r.um_per_px
    return f"A pixel is {x:.3f} µm wide and {y:.3f} µm high (± {100 * r.error:.0f} %)"


def details(r) -> list[str]:
    out = [f"Back at the start, image and stage agreed within {max(0.1, r.apart_um):.1f} µm." if r.px_per_um is not None else
           f"After the way back, the image was {r.apart_um:.1f} µm beside the start."]
    if not r.good:
        out[0] += " This makes the size uncertain. The stage has play, or the tissue moved: measure again, and arrive from the same side each time."
    return out


def aside(x: float, y: float, deeper: bool) -> str:
    return f"Sideways shift: x {10 * x:+.1f}, y {10 * y:+.1f} µm per 10 µm {'deeper' if deeper else 'in z'}"


class PixelSizePart(theme.Fold):
    """problem(text) is called with what is refused at once. What fails later stands in the status."""

    def __init__(self, engine, problem):
        super().__init__("Size of a pixel")
        self.engine, self.job, self.problem = engine, engine.pixel_size, problem
        v = self.body
        self.source = theme.Status()  # in the heading: where the size comes from
        self.head.layout().insertWidget(2, self.source)
        self.known = QtWidgets.QWidget()  # to type the size in
        known = QtWidgets.QVBoxLayout(self.known)
        known.setContentsMargins(0, 0, 0, 0)
        self.size = {}
        for axis, words in (("x", "Pixel width (x)"), ("y", "Pixel height (y)")):
            w = self.size[axis] = QtWidgets.QDoubleSpinBox()
            w.setRange(0.0001, 100)
            w.setDecimals(4)
            w.setSingleStep(0.01)
            w.setSuffix(" µm")
            w.setAccessibleName(words)
            w.setToolTip(f"One number: µm of one pixel along {axis}, of the full field. x and y can differ")
            w.valueChanged.connect(lambda _v: self.update_state())
        self.save = QtWidgets.QPushButton("Save")
        self.save.setToolTip("Use this width and height from now on, for all recordings and the map of the locations, and for files of Iris at the same zoom. "
                             "Recordings that exist are not changed.")
        self.save.clicked.connect(lambda: self._try(self.job.enter, *(w.value() for w in self.size.values())))
        known.addWidget(theme.label("If you know the size, enter it:"))
        known.addLayout(theme.side_by_side((theme.form_field("Pixel width (x)", self.size["x"]), 2), (theme.form_field("Pixel height (y)", self.size["y"]), 2),
                                           (self.save, 1)))
        known.addWidget(theme.label("Or measure it with moves of the stage:"))
        self._size = self._head = None  # in use when the fields, and when the heading were filled
        v.addWidget(self.known)
        self.status = theme.Status()
        v.addWidget(self.status)
        self.moved = theme.label("", "numbers")
        self.moved.setToolTip("How far the stage is from the first image")
        v.addWidget(self.moved)
        self.aside = theme.label("", "")
        self.aside.setToolTip("How far the image slides sideways as the focus goes deeper, from the move in z: for example because the objective is tilted against "
                              "the stage. z has no pixels: there the position of the stage is the measure.")
        self.more = theme.label("", wrap=True)
        v.addWidget(self.aside)
        v.addWidget(self.more)
        self.x, self.y, self.z, self.far = (QtWidgets.QDoubleSpinBox() for _ in range(4))
        for w, low, high, value, step in ((self.x, 5, 500, 50, 10), (self.y, 5, 500, 50, 10), (self.z, 0, 100, 10, 5), (self.far, 0, 500, 0, 10)):
            w.setRange(low, high)
            w.setDecimals(1)
            w.setSingleStep(step)
            w.setSuffix(" µm")
            w.setValue(value)
        theme.word_at_lowest(self.z, "not in z")
        theme.word_at_lowest(self.far, "enter it")
        for w, axis in ((self.x, "x"), (self.y, "y")):
            w.setToolTip(f"How far the stage goes along {axis}, not the size of a pixel: a tenth to a third of the image. If you move it by hand, it need not be "
                         "exact as long as the stage gives its position, because that is read.")
        self.z.setToolTip("After x and y, one move in z shows how far the image slides sideways with depth. The size of a pixel does not need it.")
        self.fields = QtWidgets.QWidget()
        row = theme.side_by_side(*(theme.form_field(f"Move in {a}", w) for a, w in (("x", self.x), ("y", self.y), ("z", self.z))))
        row.setContentsMargins(0, 0, 0, 0)
        self.fields.setLayout(row)
        v.addWidget(self.fields)
        self.far_field = theme.form_field("Moved by", self.far)
        v.addWidget(self.far_field)
        self.alone = QtWidgets.QPushButton("Let pyRIS move")
        self.alone.setToolTip("pyRIS moves the stage by these distances and back: x and y to larger numbers, fine z up, away from the tissue. The laser scans meanwhile.")
        self.alone.clicked.connect(lambda: self._try(self.job.alone, *self._moves()))
        self.go = QtWidgets.QPushButton("Move by hand")
        self.go.setToolTip("You move the stage, with the control box or the arrows. pyRIS says which move comes next")
        self.go.clicked.connect(self._go)
        self.end = QtWidgets.QPushButton("Cancel")
        self.end.setToolTip("End this measurement. The size of a pixel that is in use stays.")
        self.end.clicked.connect(lambda: self._try(self.job.give_up))
        self.use = QtWidgets.QPushButton("Use this size")
        self.use.setToolTip("From now on for all recordings and the map of the locations, and for files of Iris at the same zoom. Recordings that exist are not changed.")
        self.use.clicked.connect(lambda: self._try(self.job.use))
        v.addLayout(theme.side_by_side((self.alone, 1), (self.go, 1), (self.end, 1)))
        v.addWidget(self.use)
        self._asked = None  # the move that was shown last
        self.update_state()

    def _try(self, do, *args):
        try:
            do(*args)
        except Exception as error:
            self.problem(str(error))
        self.update_state()

    def _moves(self):
        return self.x.value(), self.y.value(), self.z.value()

    def _go(self):
        if self.job.wanted:
            self._try(self.job.image, None if self.job.reads else self.far.value())
        else:
            self._try(self.job.begin, *self._moves())

    def update_state(self):
        now = (x, y), source = self.job.in_use()
        if now != self._head:
            self._head = now
            self.title.setText(f"Size of a pixel: x {x:.3f}, y {y:.3f} µm")
            self.source.set(*FROM[source])
            self.head.setToolTip(f"1 pixel of the full field is {x:.3f} µm wide (x) and {y:.3f} µm high (y). {FROM_TIP[source]}.")
        if not self.caret.isChecked():
            return
        j, e = self.job, self.engine
        wanted, r = j.wanted, j.result
        running = bool(j.busy or wanted)
        if (x, y) != self._size:  # otherwise what is being typed stays
            self._size = x, y
            for w, um in zip(self.size.values(), (x, y)):
                w.blockSignals(True)
                w.setValue(um)
                w.blockSignals(False)
        self.known.setVisible(not running)
        same = all(abs(w.value() - um) < 1e-4 for w, um in zip(self.size.values(), (x, y)))
        self.save.setEnabled(e.state != "recording" and (not same or source == SETUP))
        if j.busy:
            self.status.set("busy", j.busy)
        elif j.error:
            self.status.set("warning", j.error + (f" {asked(j)}." if wanted else ""))
        elif wanted:
            self.status.set("active", asked(j) + ", then press Take image.")
        elif r is not None:
            self.status.set("ok" if r.good else "warning", found(r) + (". In use." if j.used else "."))
        self.status.setVisible(bool(running or j.error or r is not None))  # what is in use says the heading
        d = j.moved() if wanted else {}
        self.moved.setVisible(bool(d))
        self.moved.setText("From the start: " + ", ".join(f"{a} {v:+.1f}" for a, v in d.items()) + " µm")
        if wanted and r is None:
            words = [SAME_SIDE] if j.reads else [NO_POSITION, SAME_SIDE]
        elif r is not None:
            words = ([found(r) + "."] if wanted else []) + details(r)
        else:
            words = [] if j.busy else [BEGIN]
        shift = None if running else j.sideways()
        self.aside.setVisible(shift is not None)
        if shift is not None:
            self.aside.setText(aside(*shift))
        self.more.setText("\n".join(words))
        self.more.setVisible(bool(words))
        self.fields.setVisible(not running)
        by_hand = bool(wanted) and not j.reads and "back" not in wanted
        self.far_field.setVisible(by_hand)
        if wanted != self._asked:
            self._asked = wanted
            self.far.setValue(0 if not wanted else j.course.z_um if wanted == "z" else j.course.by_um[wanted[0]])
        self.alone.setVisible(not running)
        self.alone.setEnabled(not e.busy_with and e.state in ("idle", "live") and e.links["stage"].connected)
        theme.lock([self.alone], LOCKED if e.stage_locked else RELEASED if e.stage_released else "")
        self.go.setVisible(bool(wanted) or not running or not j.course.alone)
        self.go.setText("Take image" if running else "Move by hand")
        self.go.setEnabled(not e.busy_with and e.state in ("idle", "live"))
        self.end.setVisible(running)
        self.use.setVisible(r is not None)
        self.use.setEnabled(r is not None and not j.used and not j.busy and e.state != "recording")
