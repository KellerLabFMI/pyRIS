"""A part of the Settings page, below the values of the axes: finds them while the user moves the stage by hand. Engine: stagevalues.py."""

from __future__ import annotations

from PySide6 import QtWidgets

from ...engine.twophoton.devices import zero_too_near
from ...engine.twophoton.stagevalues import GOOD, HANDS_OFF
from .. import theme
from .settings import AXES

BEGIN = "You move one axis with the control box, pyRIS reads what the motors count. It moves nothing."
LEAVE = "On the Stage panel press Leave to box first. Otherwise pyRIS stops a stage that moves without its order."


def asked(course, wanted: str) -> str:
    """What the user does next, in words."""
    name, up = AXES[course.axis], course.axis.startswith("z")
    return {"start": f"Wait until the stage stands still, then read the start of {name}",
            "away": f"Move only {name}, " + ("up, away from the sample" if up else "to either side") + ". Enter how far, then press Read",
            "back": f"Go back to the start of {name}, then press Read",
            "one end": f"Move {name} to one end that is safe, where nothing touches, then press Read",
            "other end": f"Move {name} to the other end that is safe, then press Read",
            "before": "Read what the motors count before the controller is switched off",
            "after": "Raise the objective. Switch the controller off and on, then press Read"}[wanted]


def found(course, f) -> tuple[str, str]:
    """(kind, words) of the result."""
    name, per = AXES[course.axis], "degree" if course.axis == "rotation" else "µm"
    if f.low is not None:
        words, near = f"{name} may go from {f.low:,.1f} to {f.high:,.1f} {'degrees' if per == 'degree' else per}", zero_too_near(course.axis, f.low, f.high)
        return ("warning", f"{words}. {near}") if near else ("ok", words)
    words = f"{name} is motor {f.motor}, {f.counts:g} counts" + (f" and {f.steps:g} steps" if f.steps else "") + f" per {per}"
    if course.axis.startswith("z"):
        words += ", other direction" if f.invert else ""
    if f.confirms:
        words += ", as entered"
    if f.error > GOOD:
        return "warning", f"{words}. There and back differ by {100 * f.error:.0f} %: measure again, and arrive from the same side"
    return "ok", f"{words} (there and back within {100 * f.error:.1f} %)"


class StageValuesPart(theme.Fold):
    def __init__(self, engine, axes, entered):
        """entered(): called when the settings have changed."""
        super().__init__("Measure by moving it by hand")
        self.engine, self.job, self.entered = engine, engine.stage_values, entered
        self.refused = ""
        v = self.body
        self.status = theme.Status()
        v.addWidget(self.status)
        self.axis = QtWidgets.QComboBox()
        self.axis.setToolTip("The axis that you move by hand to find its values")
        for a in axes:
            if a in engine.cfg["stage"]["axes"]:
                self.axis.addItem(AXES[a], a)
        self.by = QtWidgets.QDoubleSpinBox()
        self.by.setRange(0, 100000)
        self.by.setDecimals(2)
        theme.word_at_lowest(self.by, "enter it")
        self.by.setToolTip("Measured at the stage: with a dial gauge, a caliper, or the scale of the rotation. The counts are only as exact as this.")
        self.axis_field, self.by_field = theme.form_field("Axis", self.axis), theme.form_field("Moved by", self.by)
        v.addWidget(self.axis_field)
        v.addWidget(self.by_field)
        self.sole = QtWidgets.QCheckBox("Nobody touches the control box now, and Iris is closed")
        self.sole.setToolTip(HANDS_OFF)
        self.sole.toggled.connect(lambda _on: self.update_state())
        v.addWidget(self.sole)
        self.starts = {}
        for kind, words, tip in (("counts", "Measure counts", "Which motor this axis is, and how many counts and steps it has per µm or degree"),
                                 ("travel", "Measure travel", "How far this axis may go. Needs its counts"),
                                 ("zero", "Check the zero", "Whether the controller still counts from the same zero after it was off. For all motors")):
            b = self.starts[kind] = QtWidgets.QPushButton(words)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, kind=kind: self._try(self.job.begin, self.axis.currentData(), kind, self.sole.isChecked()))
        v.addLayout(theme.side_by_side(*((b, 1) for b in self.starts.values())))
        self.go, self.end, self.use = (QtWidgets.QPushButton(t) for t in ("Read", "Cancel", "Enter in the settings"))
        self.go.setToolTip("Read what the motors count. Nothing moves")
        self.go.clicked.connect(lambda: self._try(self.job.read, self.by.value(), self.sole.isChecked()))
        self.end.setToolTip("End this measurement. The settings stay as they are.")
        self.end.clicked.connect(lambda: self._try(self.job.give_up))
        self.use.setToolTip("For the next start of the program. New counts take out a travel that was measured with others")
        self.use.clicked.connect(self._use)
        v.addLayout(theme.side_by_side((self.use, 1), (self.go, 1), (self.end, 1)))
        self.update_state()

    def _try(self, do, *args) -> bool:
        self.refused = ""
        try:
            do(*args)
        except Exception as error:
            self.refused = str(error)
        if not self.refused:
            self.sole.setChecked(False)  # holds for one reading, also one that is over already
        self.update_state()
        return not self.refused

    def _use(self):
        if self._try(self.job.use):
            self.entered()

    def update_state(self):
        if not self.caret.isChecked():
            return
        j, e = self.job, self.engine
        c, wanted = j.course, j.wanted
        mine = c is None or self.axis.findData(c.axis) >= 0
        running = bool(c is not None and (wanted or j.busy))
        if j.busy:
            self.status.set("busy", j.busy)
        elif self.refused or j.error:
            self.status.set("warning", self.refused or j.error)
        elif not mine:
            self.status.set("active", f"{AXES[c.axis]} is being measured" if wanted else BEGIN)
        elif wanted:
            self.status.set("active", asked(c, wanted))
        elif c is not None and c.kind == "zero" and j.zero:
            self.status.set(*(("ok", "The controller still counts from the same zero") if j.zero == "same" else
                              ("warning", "The controller counts from another zero now, or z has sunk. Then the travel and all saved places are wrong after it was off")))
        elif c is not None and j.found is not None:
            kind, words = found(c, j.found)
            self.status.set(kind, words + (". Entered for the next start" if j.used else ""))
        else:
            self.status.set("idle", BEGIN if e.stage_locked or e.stage_released else f"{BEGIN} {LEAVE}")
        self.axis_field.setVisible(not running)
        away = running and mine and wanted == "away"
        self.by_field.setVisible(away)
        if away:
            self.by.setSuffix("°" if c.axis == "rotation" else " µm")
        elif not wanted:
            self.by.setValue(0)
        self.sole.setVisible(e.stage_locked and (mine or not running))
        free = not e.busy_with and e.state == "idle"
        may = free and (self.sole.isChecked() or not e.stage_locked)
        for kind, b in self.starts.items():
            b.setVisible(not running)
            b.setEnabled(may if kind != "travel" else free and j.travel(self.axis.currentData()) is not None)
        self.go.setVisible(running and mine)
        self.go.setEnabled(may)
        self.end.setVisible(running and mine)
        self.end.setEnabled(not j.busy)
        self.use.setVisible(mine and not running and j.found is not None)
        self.use.setEnabled(not j.used and free)
