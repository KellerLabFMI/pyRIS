"""The Stim page: all stimulation of a setup, in every window that has some.

On the left the modules (engine/stim/modules.py), each a button that is lit while the experiment uses it, and its state. On the right the shown one: its
times, its lines, arming, and below them the pulses of all modules that are used. A module that has a page of its own (opto on an
imaging computer) is shown with that. Of a module whose line is on another computer there are no controls here, only where they are.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ..engine.stim.control import PLACES
from ..engine.stim.modules import MODULES
from . import theme
from .detach import seen

DRAWN = 5000  # pulses of one line in the plot


class ModuleView(QtWidgets.QWidget):
    """Times, lines and arming of one module."""
    changed = QtCore.Signal()

    def __init__(self, stim, key: str):
        super().__init__()
        self.stim, self.key, self.module = stim, key, MODULES[key]
        m = self.module
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])

        # ---- what it gives, or where it is controlled
        panel = theme.Panel(m.name)
        lay.addWidget(panel, 3)
        self.elsewhere = theme.Status()
        panel.body.addWidget(self.elsewhere)
        self.controls = QtWidgets.QWidget()
        panel.body.addWidget(self.controls)
        panel.body.addStretch(1)
        v = QtWidgets.QVBoxLayout(self.controls)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(SIZE["gap"])
        v.addWidget(theme.label(m.about, wrap=True))
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(SIZE["gap"])
        self.boxes = {}
        for n, f in enumerate(m.fields):
            box = QtWidgets.QSpinBox() if f.decimals == 0 else QtWidgets.QDoubleSpinBox()
            if f.decimals:
                box.setDecimals(f.decimals)
            box.setRange(int(f.lo) if f.decimals == 0 else f.lo, int(f.hi) if f.decimals == 0 else f.hi)
            box.setSuffix(f.suffix)
            box.setToolTip(f.tip)
            box.setKeyboardTracking(False)
            if f.key == "pulse_ms":
                box.setSpecialValueText("Not entered")
            box.valueChanged.connect(lambda value, k=f.key: self._changed(k, value))
            self.boxes[f.key] = box
            grid.addWidget(theme.form_field(f.name, box), n // 4, n % 4)
        for c in range(4):
            grid.setColumnStretch(c, 1)
        v.addLayout(grid)
        self.status = theme.Status()
        self.arm_btn = QtWidgets.QPushButton("Arm")
        set_kind(self.arm_btn, "primary")
        self.arm_btn.setToolTip("Give these pulses with the next recording" + (" only" if m.once else ", and with each one after it until disarmed"))
        self.arm_btn.clicked.connect(lambda: self._do(stim.arm, key))
        self.disarm_btn = QtWidgets.QPushButton("Disarm")
        self.disarm_btn.clicked.connect(lambda: self._do(stim.disarm, key))
        self.stop_btn = QtWidgets.QPushButton("Stop recording" if stim.here == "imaging" else "Stop stimulation")
        set_kind(self.stop_btn, "danger")
        self.stop_btn.setToolTip("End the pulses of all modules at once" + (", and the recording with them" if stim.here == "imaging" else
                                                                            "; the recording goes on"))
        self.stop_btn.clicked.connect(lambda: self._do(stim.abort))
        v.addLayout(theme.side_by_side((self.status, 1), (self.arm_btn, 0), (self.disarm_btn, 0), (self.stop_btn, 0)))

        # ---- where its lines are
        self.wiring = theme.Panel("Lines")
        lay.addWidget(self.wiring, 2)
        b = self.wiring.body
        self.place = QtWidgets.QComboBox()
        for where, words in PLACES.items():
            self.place.addItem(words[4].upper() + words[5:] + (" (this one)" if where == stim.here else ""), where)
        self.place.setToolTip("The computer whose board has the lines. Only the program on that computer controls this stimulation")
        self.place_field = theme.form_field("The lines are on", self.place)
        self.place_field.setVisible(key != "opto")
        b.addWidget(self.place_field)
        self.edits = {}
        self.line_fields = QtWidgets.QWidget()
        fields = QtWidgets.QVBoxLayout(self.line_fields)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(SIZE["gap"])
        for signal, words in m.signals.items():
            e = self.edits[signal] = QtWidgets.QLineEdit()
            e.setPlaceholderText("not set, for example " + ("port0/line8" if stim.here == "imaging" else "Dev1/port0/line8 or Dev1/ao3"))
            e.textEdited.connect(lambda _: self._edited())
            fields.addWidget(theme.form_field(words, e))
        b.addWidget(self.line_fields)
        self.wiring_note = theme.Status()
        self.cancel_btn, self.apply_btn = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton("Apply")
        self.cancel_btn.clicked.connect(self.load)
        self.apply_btn.clicked.connect(self._apply)
        b.addLayout(theme.side_by_side((self.wiring_note, 1), (self.cancel_btn, 0), (self.apply_btn, 0)))
        b.addStretch(1)
        self.place.activated.connect(lambda _: self._moved())
        self.load()

    # ------------------------------------------------------------------ lines
    def load(self) -> None:
        """As they are set."""
        self.place.setCurrentIndex(self.place.findData(self.stim.place(self.key)))
        lines = self.stim.lines(self.key)
        for signal, e in self.edits.items():
            e.setText(lines.get(signal, ""))
        self.wiring_note.clear()
        self._edited()

    def _moved(self):
        """A line of one computer means nothing on the other one."""
        back = self.place.currentData() == self.stim.place(self.key)
        lines = self.stim.lines(self.key) if back else {}
        for signal, e in self.edits.items():
            e.setText(lines.get(signal, ""))
        self._edited()

    def _edited(self):
        place, lines = self.place.currentData(), self.stim.lines(self.key)
        new = place != self.stim.place(self.key) or any(e.text().strip() != lines.get(s, "") for s, e in self.edits.items())
        self.line_fields.setVisible(place == self.stim.here)
        for b in (self.cancel_btn, self.apply_btn):
            b.setVisible(new)

    def _apply(self):
        try:
            self.stim.set_lines(self.key, self.place.currentData(), **{s: e.text() for s, e in self.edits.items()})
        except Exception as error:
            self.wiring_note.set("error", str(error))
            return
        self.load()
        self.changed.emit()

    # ------------------------------------------------------------------ times and arming
    def _changed(self, key, value):
        self._do(self.stim.change, self.key, **{key: value})

    def _do(self, what, *args, **kw):
        try:
            what(*args, **kw)
            self._refused = ""
        except Exception as error:
            self._refused = str(error)
        self.changed.emit()

    _refused = ""

    def refresh(self) -> None:
        s, key = self.stim, self.key
        here, armed, used, busy = s.is_here(key), key in s.armed, s.uses(key), s.busy()
        self.controls.setVisible(here)
        self.elsewhere.setVisible(not here)
        if not here:
            where, lines = PLACES[s.place(key)], s.lines(key)
            text = f"The {self.module.name} line is on {where}: control it there."
            if lines and s.here == "imaging":
                text += " " + ", ".join(f"{self.module.signals[k]} {line}" for k, line in lines.items()) + " of that computer."
            self.elsewhere.set("idle", text + (" To change this: Settings, General." if key == "opto" else ""))
        self.wiring.setVisible(here or key != "opto")
        for k, value in s.settings(key).items():
            box = self.boxes[k]
            box.blockSignals(True)
            box.setValue(int(value) if isinstance(box, QtWidgets.QSpinBox) else float(value))
            box.blockSignals(False)
            box.setEnabled(not armed and not busy)
        if self.apply_btn.isHidden():  # nothing half typed
            self.load()
        for w in (self.place, *self.edits.values(), self.apply_btn):
            w.setEnabled(not busy)
        self.arm_btn.setVisible(not armed)
        self.arm_btn.setEnabled(used and not busy)
        self.disarm_btn.setVisible(armed and not busy)
        self.stop_btn.setVisible(armed and busy)
        if not here:
            return
        problems = s.problems(key)
        if self._refused:
            self.status.set("error", self._refused)
        elif not used:
            self.status.set("idle", "Not used in this experiment. Press its button on the left to use it.")
        elif problems and not armed:
            self.status.set("warning", " ".join(problems))
        elif not armed:
            self.status.set("warning", "Not armed" + (": recordings are refused until it is armed or no longer used" if s.here == "imaging" else
                                                      ": recordings get no pulses"))
        else:
            self.status.set(*s.state(key))


class StimPage(QtWidgets.QWidget):
    def __init__(self, engine, views: dict | None = None, panels=()):
        """views: module -> widget that is shown for it when it is controlled by this program, in place of the common one.
        panels: (widget, modules): a device that belongs to these modules, such as a micromanipulator. It is on the right while one of them
        is shown, wherever their lines are, and also while they are not used: an electrode is placed before the experiment."""
        super().__init__()
        self.engine, self.stim = engine, engine.stim
        self.own = {k: w for k, w in (views or {}).items() if w is not None}
        self.keys = self.stim.keys()
        self._shown = None
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])

        self.list_panel = theme.Panel("Modules")
        self.list_panel.setFixedWidth(300)
        self.about = theme.label("Press what this experiment uses, one or several. Press again to leave it out.", wrap=True)
        self.list_panel.body.addWidget(self.about)
        self.buttons, self.states = {}, {}
        grid = QtWidgets.QGridLayout()
        grid.setVerticalSpacing(4)
        for r, key in enumerate(self.keys):
            name = MODULES[key].name
            button = QtWidgets.QPushButton(name)
            button.clicked.connect(lambda _, k=key: self._clicked(k))
            self.buttons[key], self.states[key] = button, theme.Status(short=True)
            grid.addWidget(button, 3 * r, 0)
            grid.addWidget(self.states[key], 3 * r + 1, 0)
            grid.setRowMinimumHeight(3 * r + 2, SIZE["gap"])
        self.list_panel.body.addLayout(grid)
        self.list_panel.body.addStretch(1)
        lay.addWidget(self.list_panel)

        self.stack = QtWidgets.QStackedWidget()
        common = QtWidgets.QWidget()
        right = QtWidgets.QVBoxLayout(common)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(SIZE["gap"])
        self.views = {k: ModuleView(self.stim, k) for k in self.keys if k not in self.own}
        self.common_stack = QtWidgets.QStackedWidget()
        self.common_stack.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Maximum)
        for v in self.views.values():
            v.changed.connect(self.refresh)
            self.common_stack.addWidget(v)
        right.addWidget(self.common_stack)
        self.plan = theme.Panel("Pulses of all used modules")
        self.plot = pg.PlotWidget()
        self.plot.setLabel("bottom", "Time from the start of the recording (s)")
        self.plot.setMouseEnabled(x=True, y=False)
        self.plot.setMenuEnabled(False)
        self.plot.hideButtons()
        self.plan.body.addWidget(self.plot, 1)
        right.addWidget(self.plan, 1)
        self.space = QtWidgets.QWidget()  # in its place while no module is used
        right.addWidget(self.space, 1)
        self.stack.addWidget(common)
        for w in self.own.values():
            self.stack.addWidget(w)
        lay.addWidget(self.stack, 1)
        self.panels = [(w, tuple(modules)) for w, modules in panels if w is not None]
        for w, modules in self.panels:
            unknown = set(modules) - set(MODULES)
            if unknown:
                raise ValueError(f"There is no module {', '.join(sorted(unknown))}.")
            lay.addWidget(w)

        self.shown = self.keys[0]
        self.select(self.shown)
        self.refresh()

    # ------------------------------------------------------------------ choice
    def select(self, key: str) -> None:
        """Show this module on the right."""
        self.shown = key
        self._mark()
        for w, modules in self.panels:
            w.setVisible(key in modules)
        if key in self.own:
            self.stack.setCurrentWidget(self.own[key])
        else:
            self.stack.setCurrentIndex(0)
            self.common_stack.setCurrentWidget(self.views[key])
            for v in self.views.values():  # the page is as high as the module that is shown
                ignored = QtWidgets.QSizePolicy.Policy.Preferred if v is self.views[key] else QtWidgets.QSizePolicy.Policy.Ignored
                v.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, ignored)
            self._draw()

    def _clicked(self, key):
        """Use this module and show it. A module that is used but not shown is only shown: nothing is disarmed by looking at it."""
        s, shown = self.stim, self.shown == key
        on = not s.uses(key)
        self.select(key)
        if s.is_here(key) and not s.busy() and (on or shown):
            try:
                s.use(key, on)
            except Exception as error:
                self.refresh()
                self.states[key].set("error", str(error))
                return
        self.refresh()

    def _mark(self):
        """Lit: used. The arrow points to the module that is shown."""
        s = self.stim
        for key, b in self.buttons.items():
            name, used = MODULES[key].name, s.uses(key)
            set_kind(b, "primary" if used else "")
            b.setText(f"{name}  \u203a" if key == self.shown else name)
            b.setToolTip(f"Show {name}" if not s.is_here(key) or s.busy() or used and key != self.shown else
                         f"Leave {name} out of this experiment" if used else f"Use {name} in this experiment")

    # ------------------------------------------------------------------ display
    def update_state(self) -> None:
        """Called again and again; draws only after a change."""
        if seen(self):
            s = self.stim
            now = repr((self.engine.state, sorted(s.armed), s.busy(), self.engine.cfg["stim"], self.engine.cfg["stim_lines"],
                        [s.state(k) for k in self.keys if k in s.armed or s.own_page(k)]))
            if now != self._shown:
                self.refresh()
                self._shown = now

    def refresh(self) -> None:
        s = self.stim
        self._mark()
        for key in self.keys:
            self.states[key].set(*s.state(key))
        self.about.setVisible(any(map(s.is_here, self.keys)))
        for key, w in self.own.items():
            w.setEnabled(s.uses(key))
        for v in self.views.values():
            v.refresh()
        self._draw()

    def _pulses(self, key) -> dict:
        """Words -> (on, off) in s."""
        if key in self.own:
            give = getattr(self.own[key], "pulses", None)
            return {MODULES[key].name: give()} if give else {}
        rate, m, lines = self.stim.rate(), MODULES[key], self.stim.lines(key)
        return {m.name if signal == "trigger" else f"{m.name}, {m.signals[signal].removesuffix(' line')}": (on / rate, off / rate)
                for signal, (on, off) in self.stim.edges(key).items() if signal == "trigger" or signal in lines}

    def _draw(self) -> None:
        rows = [(words, on, off) for key in self.stim.chosen() for words, (on, off) in self._pulses(key).items() if len(on)]
        self.plot.clear()
        used = bool(self.stim.chosen())
        self.plan.setVisible(used)
        self.space.setVisible(not used)
        axis = self.plot.getAxis("left")
        axis.setTicks([[(-k - 0.6, words) for k, (words, _, _) in enumerate(rows)]])
        self.plot.setYRange(-max(1, len(rows)), 0.1, padding=0)
        end = 1.0
        for k, (_, on, off) in enumerate(rows):
            on, off = np.asarray(on, float)[:DRAWN], np.asarray(off, float)[:DRAWN]
            low = np.full(len(on), -k - 1.0)
            x = np.column_stack([on, on, off, off]).ravel()
            y = np.column_stack([low, low + 0.8, low + 0.8, low]).ravel()
            self.plot.plot(np.concatenate([[0], x]), np.concatenate([[-k - 1.0], y]), pen=pg.mkPen(theme.SET2[k % len(theme.SET2)], width=1.5))
            end = max(end, float(off[-1]))
        self.plot.setXRange(0, end * 1.02, padding=0)
