"""The function generator of the Stim page, for modules that a user has made (engine/stim/own.py).

A module plays a list of steps. The table gives all of them; the fields below it set the chosen one; the plot beside it shows its first burst
large, where the shape can be seen. The pulses of the whole module are in the plot below, with those of all other modules.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ..engine.optics import wavelength_color
from ..engine.stim.current import block_of
from ..engine.stim.own import BOARD_V, BOTH_SIDES, FIELDS, OUTPUTS, SHAPES, STEP, wave
from ..engine.stim.rows import source_nm
from . import tables, theme

POINTS = 60  # of one pulse in a plot
HEADERS = ("Step", "Begin", "Shape", "Volts", "Pulses", "End")


class ShortNumber(QtWidgets.QDoubleSpinBox):
    """Takes 10 µs of a time in seconds, but shows a third zero at most: 2.000 s, 2.00015 s."""

    def textFromValue(self, value: float) -> str:
        text = super().textFromValue(value)
        return text[:len(text) - max(0, self.decimals() - 3)] + text[len(text) - max(0, self.decimals() - 3):].rstrip("0")


def number_box(f):
    """The box for a Field of engine/stim/base.py that is a number."""
    box = QtWidgets.QSpinBox() if f.decimals == 0 else ShortNumber()
    if f.decimals:
        box.setDecimals(5 if f.suffix == " s" else f.decimals)
    box.setRange(int(f.lo) if f.decimals == 0 else f.lo, int(f.hi) if f.decimals == 0 else f.hi)
    box.setSuffix(f.suffix)
    box.setToolTip(f.tip)
    theme.word_at_lowest(box, f.empty)
    box.setKeyboardTracking(False)
    return box


def outline(shape: str, volts: float) -> tuple[np.ndarray, np.ndarray]:
    """One pulse for a plot: (0 to 1 of its length, volts), with the edges. Of a block of current what encloses its wave."""
    if (block := block_of(shape)) is not None:
        ramp = block.ramp_s / block.seconds
        x, y = np.array([0, ramp, 1 - ramp, 1]), np.array([0, volts, volts, 0.0])
        return (x, y) if block.hz is None else (np.concatenate([x, x[::-1], [0, 1]]), np.concatenate([y, -y[::-1], [0, 0]]))
    if shape == "square" or shape not in SHAPES:  # a sound: as its height
        return np.array([0.0, 0, 1, 1]), np.array([0, volts, volts, 0.0])
    if shape == "biphasic":
        return np.array([0, 0, 0.5, 0.5, 1, 1.0]), np.array([0, volts, volts, -volts, -volts, 0.0])
    y = wave(shape, volts, POINTS)
    return np.concatenate([[0], (np.arange(POINTS) + 0.5) / POINTS, [1]]), np.concatenate([[0], y, [0]])


class ArmRow(QtWidgets.QWidget):
    """State of a module, and the buttons that arm and stop it. do(function, *arguments) of its view calls the engine and keeps a refusal."""

    with_buttons = True  # False: they are on another view, and here is only what is wrong with the settings

    def __init__(self, stim, do):
        super().__init__()
        self.stim, self.key = stim, ""
        self.status = theme.Status()
        self.arm_btn = QtWidgets.QPushButton("Arm")
        self.arm_btn.setToolTip("Gives these pulses with the next recording")
        set_kind(self.arm_btn, "primary")
        self.arm_btn.clicked.connect(lambda: do(stim.arm, self.key))
        self.disarm_btn = QtWidgets.QPushButton("Disarm")
        self.disarm_btn.setToolTip("The next recordings go without these pulses. The settings stay")
        self.disarm_btn.clicked.connect(lambda: do(stim.disarm, self.key))
        imaging = stim.here == "imaging"
        self.stop_btn = QtWidgets.QPushButton("Stop recording" if imaging else "Stop stimulation")
        set_kind(self.stop_btn, "danger")
        self.stop_btn.setToolTip("End the pulses of all modules at once" + (", and the recording with them" if imaging else "; the recording goes on"))
        self.stop_btn.clicked.connect(lambda: do(stim.abort))
        row = theme.side_by_side((self.status, 1), (self.arm_btn, 0), (self.disarm_btn, 0), (self.stop_btn, 0))
        row.setContentsMargins(0, 0, 0, 0)
        self.setLayout(row)

    def refresh(self, key: str, refused: str) -> None:
        s, self.key = self.stim, key
        armed, used, busy = key in s.armed, s.uses(key), s.busy()
        self.arm_btn.setToolTip("Give these pulses with the next recording" + (" only" if s.modules[key].once else
                                                                               ", and with each one after it until disarmed"))
        self.arm_btn.setVisible(not armed and self.with_buttons)
        self.arm_btn.setEnabled(used and not busy)
        self.disarm_btn.setVisible(armed and not busy and self.with_buttons)
        self.stop_btn.setVisible(armed and busy and self.with_buttons)
        if not s.is_here(key):
            return
        problems = s.problems(key)
        if refused:
            self.status.set("error", refused)
        elif problems and not armed and (used or not self.with_buttons or s.modules[key].fields == ()):
            self.status.set("warning", " ".join(problems))
        elif not self.with_buttons:
            self.status.set(*("ok", "These settings can be given") if not armed else ("active", "The pulses are on. Switch them off to change the settings"))
        elif not used:
            self.status.set("idle", "Not used in this experiment. To add it, press Use on the left.")
        elif not armed:
            self.status.set("warning", "Not armed" + (": recordings are refused until it is armed or no longer used" if s.here == "imaging" else
                                                      ": recordings get no pulses"))
        else:
            self.status.set(*s.state(key))


class GeneratorView(QtWidgets.QWidget):
    """One view for all modules that were made here: show(key) gives it another one."""
    changed = QtCore.Signal()
    removed = QtCore.Signal(str)

    def __init__(self, stim):
        super().__init__()
        self.stim, self.key = stim, ""
        self._refused = ""
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])

        # ---- steps
        panel = theme.Panel("Function generator")
        lay.addWidget(panel, 11)
        b = panel.body
        self.add_btn, self.copy_btn, self.delete_btn = (QtWidgets.QPushButton(t) for t in ("Add step", "Copy step", "Delete step"))
        self.up_btn = theme.icon_button("arrow-up", "Move the step up", lambda: self._move(-1))
        self.down_btn = theme.icon_button("arrow-down", "Move the step down", lambda: self._move(1))
        self.add_btn.setToolTip("A new step after the last one")
        self.delete_btn.setToolTip("Takes this step out of the protocol")
        self.copy_btn.setToolTip("The same step once more, after this one")
        self.add_btn.clicked.connect(lambda: self._insert(len(self.steps()), dict(STEP) if self.module.analog else {**STEP, "shape": "square"}))
        self.copy_btn.clicked.connect(lambda: self._insert(self.at + 1, dict(self.steps()[self.at])))
        self.delete_btn.clicked.connect(self._delete)
        row = theme.side_by_side((self.add_btn, 0), (self.copy_btn, 0), (self.delete_btn, 0), (self.up_btn, 0), (self.down_btn, 0))
        row.addStretch(1)
        b.addLayout(row)
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, HEADERS, [h for h in HEADERS if h != "Shape"], read_only=True)
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        for h in ("Step", "Shape"):
            self.table.horizontalHeader().setSectionResizeMode(HEADERS.index(h), QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.table.setFixedHeight(170)
        self.table.itemSelectionChanged.connect(self._chosen)
        both = QtWidgets.QHBoxLayout()
        both.setSpacing(SIZE["gap"])
        both.addWidget(self.table, 3)
        b.addLayout(both)

        # ---- the chosen step
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(SIZE["gap"])
        self.shape = QtWidgets.QComboBox()
        self.shape.setToolTip("The course of the voltage in each pulse, as drawn at the right")
        for key, (words, _) in SHAPES.items():
            self.shape.addItem(words, key)
        self.shape.activated.connect(lambda _: self._set("shape", self.shape.currentData()))
        self.volts = QtWidgets.QDoubleSpinBox()
        self.volts.setToolTip("Voltage of a pulse. It has to be within the limits of the output")
        self.volts.setRange(-BOARD_V, BOARD_V)
        self.volts.setDecimals(3)
        self.volts.setSuffix(" V")
        self.volts.setKeyboardTracking(False)
        self.volts.valueChanged.connect(lambda v: self._set("volts", v))
        self.shape_field, self.volts_field = theme.form_field("Shape of a pulse", self.shape), theme.form_field("Height", self.volts)
        self.boxes = {}
        cells = [self.shape_field, self.volts_field]
        for f in FIELDS:
            box = self.boxes[f.key] = number_box(f)
            box.valueChanged.connect(lambda v, k=f.key: self._set(k, v))
            cells.append(theme.form_field(f.name, box))
        for n, cell in enumerate(cells):
            grid.addWidget(cell, n // 5, n % 5)
        self.burst = pg.PlotWidget()
        self.burst.setLabel("bottom", "First burst of this step (ms)")
        self.burst.setLabel("left", "V")
        self.burst.setMouseEnabled(x=False, y=False)
        self.burst.setMenuEnabled(False)
        self.burst.hideButtons()
        for column in range(5):
            grid.setColumnStretch(column, 1)
            grid.setColumnMinimumWidth(column, 1)
        self.burst.setFixedHeight(170)
        both.addWidget(self.burst, 2)
        b.addLayout(grid)
        self.arm = ArmRow(stim, self._do)
        b.addWidget(self.arm)

        # ---- what the module is
        self.output_panel = theme.Panel("Module and output")
        lay.addWidget(self.output_panel, 5)
        b = self.output_panel.body
        self.name = QtWidgets.QLineEdit()
        self.name.setToolTip("What the module is called on the list and in the files")
        self.name.setMaxLength(30)
        b.addWidget(theme.form_field("Name", self.name))
        self.output = QtWidgets.QComboBox()
        self.output.setToolTip("A digital line is only on or off; an analog output gives any voltage")
        for key, words in OUTPUTS.items():
            self.output.addItem(words, key)
        b.addWidget(theme.form_field("Output", self.output))
        self.line = QtWidgets.QLineEdit()
        self.line.setToolTip("The output of the board to which the device is connected, for example Dev1/ao3")
        b.addWidget(theme.form_field("Line", self.line))
        self.lowest, self.highest = QtWidgets.QDoubleSpinBox(), QtWidgets.QDoubleSpinBox()
        for box, words, ends in ((self.lowest, "Lowest", (-BOARD_V, 0)), (self.highest, "Highest", (0, BOARD_V))):
            box.setRange(*ends)
            box.setSuffix(" V")
            box.setToolTip("What the device at this line can take. A step that goes beyond is refused")
        self.limits = QtWidgets.QWidget()
        limits = theme.side_by_side((theme.form_field("Lowest voltage allowed", self.lowest), 1),
                                    (theme.form_field("Highest voltage allowed", self.highest), 1))
        limits.setContentsMargins(0, 0, 0, 0)
        self.limits.setLayout(limits)
        b.addWidget(self.limits)
        self.note = theme.Status()
        self.cancel_btn, self.apply_btn = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton("Apply")
        self.cancel_btn.setToolTip(theme.CANCEL)
        self.apply_btn.setToolTip(theme.APPLY)
        self.cancel_btn.clicked.connect(self.load)
        self.apply_btn.clicked.connect(self._apply)
        b.addLayout(theme.side_by_side((self.note, 1), (self.cancel_btn, 0), (self.apply_btn, 0)))
        b.addStretch(1)
        self.remove_btn = QtWidgets.QPushButton("Delete module…")
        self.remove_btn.setToolTip("Deletes this module and its settings. pyRIS asks first")
        self.remove_btn.clicked.connect(self._remove)
        b.addLayout(theme.side_by_side((QtWidgets.QWidget(), 1), (self.remove_btn, 0)))
        for e in (self.name, self.line):
            e.textEdited.connect(lambda _: self._edited())
        self.output.activated.connect(lambda _: self._edited())
        for box in (self.lowest, self.highest):
            box.valueChanged.connect(lambda _: self._edited())

    # ------------------------------------------------------------------ which module
    @property
    def module(self):
        return self.stim.modules[self.key]

    def steps(self) -> list[dict]:
        return self.module.steps(self.stim.settings(self.key))

    @property
    def at(self) -> int:
        return max(0, self.table.currentRow())

    def show_module(self, key: str) -> None:
        if key != self.key:
            self.key, self._refused = key, ""
            self.table.setCurrentCell(-1, -1)
            self.load()
        self.refresh()

    # ------------------------------------------------------------------ name, output, limits
    def load(self) -> None:
        """As the module is."""
        m = self.module
        boxes = (self.lowest, self.highest)
        for box in boxes:
            box.blockSignals(True)
        self.name.setText(m.name)
        self.output.setCurrentIndex(self.output.findData(m.output))
        self.line.setText(self.stim.lines(self.key).get("trigger", ""))
        self.lowest.setValue(m.lowest)
        self.highest.setValue(m.highest)
        for box in boxes:
            box.blockSignals(False)
        self.note.clear()
        self._edited()

    def _typed(self) -> tuple:
        return (self.name.text().strip(), self.output.currentData(), self.lowest.value(), self.highest.value(), self.line.text().strip())

    def _edited(self) -> None:
        m = self.module
        analog = self.output.currentData() == "analog"
        self.limits.setVisible(analog)
        self.line.setPlaceholderText("not set, for example " + ("port0/line8" if self.stim.here == "imaging" else
                                                                "Dev1/ao0" if analog else "Dev1/port0/line8"))
        new = self._typed() != (m.name, m.output, m.lowest, m.highest, self.stim.lines(self.key).get("trigger", ""))
        for b in (self.cancel_btn, self.apply_btn):
            b.setVisible(new)

    def _apply(self) -> None:
        name, output, lowest, highest, line = self._typed()
        try:
            m = self.module
            if (name, output, lowest, highest) != (m.name, m.output, m.lowest, m.highest):
                self.stim.edit(self.key, name, output, lowest, highest)
            if line != self.stim.lines(self.key).get("trigger", ""):
                self.stim.set_lines(self.key, self.stim.here, trigger=line)
        except Exception as error:
            self.note.set("error", str(error))
            self.changed.emit()
            return
        self.load()
        self.changed.emit()

    def _remove(self) -> None:
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "Delete module", f"Delete {self.module.name} with its steps?", parent=self)
        yes = box.addButton("Delete", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        set_kind(yes, "danger")
        box.addButton("Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is yes:
            self.delete_module()

    def delete_module(self) -> None:
        key = self.key
        try:
            self.stim.remove(key)
        except Exception as error:
            self.note.set("error", str(error))
            return
        self.removed.emit(key)

    # ------------------------------------------------------------------ steps
    def _do(self, what, *args, **kw) -> None:
        try:
            what(*args, **kw)
            self._refused = ""
        except Exception as error:
            self._refused = str(error)
        self.changed.emit()

    def _set(self, name, value) -> None:
        steps = self.steps()
        steps[self.at][name] = value
        self._do(self.stim.change, self.key, steps=steps)

    def _insert(self, at, step) -> None:
        steps = self.steps()
        steps.insert(at, step)
        self._put(steps, at)

    def _delete(self) -> None:
        steps, at = self.steps(), self.at
        del steps[at]
        self._put(steps, min(at, len(steps) - 1))

    def _move(self, by) -> None:
        steps, at = self.steps(), self.at
        steps.insert(at + by, steps.pop(at))
        self._put(steps, at + by)

    def _put(self, steps, at) -> None:
        self._do(self.stim.change, self.key, steps=steps)
        self.table.setCurrentCell(at, 0)

    def _chosen(self) -> None:
        if self.key in self.stim.modules:
            self._show_step()

    # ------------------------------------------------------------------ display
    def refresh(self) -> None:
        if self.key not in self.stim.modules:
            return
        s, m, steps = self.stim, self.module, self.steps()
        free = self.key not in s.armed and not s.busy()
        at = min(self.at, len(steps) - 1)
        self.table.blockSignals(True)
        self.table.setRowCount(len(steps))
        for r, (step, (first, end)) in enumerate(zip(steps, m.begins(s.settings(self.key)))):
            count = m._count(m.step_timing(step)) if step["inter_hz"] > 0 else 0
            for c, text in enumerate((r + 1, f"{first:g} s", SHAPES[step["shape"]][0], f"{step['volts']:g}" if m.analog else "TTL", count, f"{end:g} s")):
                self.table.setItem(r, c, QtWidgets.QTableWidgetItem(str(text)))
        self.table.setCurrentCell(at, 0)
        self.table.blockSignals(False)
        for w in (self.shape, self.volts, *self.boxes.values(), self.add_btn, self.copy_btn):
            w.setEnabled(free)
        self.delete_btn.setEnabled(free and len(steps) > 1)
        for w in (self.name, self.output, self.line, self.lowest, self.highest, self.apply_btn, self.remove_btn):
            w.setEnabled(not s.busy())
        self.shape_field.setVisible(m.analog)  # a digital line is high or low
        self.volts_field.setVisible(m.analog)
        if self.apply_btn.isHidden():  # nothing half typed
            self.load()
        self._show_step()
        self.arm.refresh(self.key, self._refused)

    def _show_step(self) -> None:
        steps, at = self.steps(), self.at
        step = steps[min(at, len(steps) - 1)]
        free = self.key not in self.stim.armed and not self.stim.busy()
        self.up_btn.setEnabled(free and at > 0)
        self.down_btn.setEnabled(free and at < len(steps) - 1)
        self.shape.setCurrentIndex(self.shape.findData(step["shape"]))
        for k, box in (("volts", self.volts), *self.boxes.items()):
            box.blockSignals(True)
            box.setValue(int(step[k]) if isinstance(box, QtWidgets.QSpinBox) else float(step[k]))
            box.blockSignals(False)
        self.burst.clear()
        if self.module.step_problems(step, self.stim.rate()):
            return
        volts = step["volts"] if self.module.analog else 5.0
        x, y = outline(step["shape"], volts)
        width, every = step["pulse_ms"], 1000 / step["intra_hz"]
        n = min(int(step["pulses_per_burst"]), 200)
        whole = (n - 1) * every + width
        edge = 0.1 * whole
        nm = source_nm(self.stim.cfg, self.key, self.module.name)
        self.burst.plot(np.concatenate([[-edge], *(k * every + x * width for k in range(n)), [whole + edge]]),
                        np.concatenate([[0], np.tile(y, n), [0]]), pen=pg.mkPen(wavelength_color(nm) if nm else theme.SET2[0], width=1.5))
        low = -abs(volts) if step["shape"] in BOTH_SIDES else min(0.0, volts)
        self.burst.setYRange(low, abs(volts) if step["shape"] in BOTH_SIDES else max(0.0, volts), padding=0.1)
        self.burst.setXRange(-edge, whole + edge, padding=0)
