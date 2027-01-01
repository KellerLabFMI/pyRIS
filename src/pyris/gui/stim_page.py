"""The Stim page: all stimulation of a setup, in every window that has some. A second one, with the modules that the animal sees or hears (Module.sensory),
is a view of the page Sensory stimuli (sensory_page.py); each draws the pulses of both.

On the left the modules (engine/stim/modules.py) that were added; "Add module" has the others and makes new ones. The button with the name only shows the module;
it is lit while the experiment uses it. The button beside it uses the module or leaves it out, the last one takes it off the list. On the right the shown one: its times,
its lines, arming, what starts it (triggers/), and below them the pulses of all modules that are used. A module that has a page of its own (opto on an
imaging computer) is shown with that. At the bottom is how exactly the shown module is timed (stim_timing.py). Of a module whose line is on another computer
there are no controls here, only where they are.
"""

from __future__ import annotations

import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ..engine.stim.modules import MODULES
from ..engine.stim.own import PREFIX
from ..engine.stim.rows import Row, line_name, source_nm
from . import theme
from .borders import SIDE, Borders
from .detach import seen
from .reset_view import ResetView
from .stim_generator import ArmRow, GeneratorView, number_box
from .stim_timing import TimingBar
from .stim_trace import draw
from .triggers.fields import TriggerFields

AXIS, LINE = 36, 18  # height of the time axis of the plot, and of one line in it
INFO = "Add module: the list has every module that this setup can have, and Make my own for an output with a function generator.\n" \
       "Press a name to look at a module. Lit: this experiment uses it. Leave out keeps it in the list, the cross takes it off; its settings stay in both cases.\n" \
       "Several modules can be used together, each with a start of its own."
LONGER = {"opto": "Optogenetics", "tms": "rTMS", "ttis": "Temporal interference"}  # on the auxiliary computer
ELSEWHERE = "The pulses are switched on in the viewer"
ELSEWHERE_INFO = "Which devices this list has is chosen on the page Devices.\nPress a name to look at its settings."
SENSORY_INFO = "Sound is always in the list. Add module, Make my own is for an output with a function generator, such as a masking light.\n" \
               "Press a name to look at a module. Lit: this experiment uses it. The cross takes a module of your own off the list; its settings stay.\n" \
               "The modules of the page Stimulation can be used together with these, and their pulses are drawn here too."


def title(module) -> str:
    """What the auxiliary computer calls it."""
    return LONGER.get(module.key, module.name)


class ModuleView(QtWidgets.QWidget):
    """Times, lines and arming of one module."""
    changed = QtCore.Signal()

    def __init__(self, stim, key: str):
        super().__init__()
        self.stim, self.key, self.module = stim, key, stim.modules[key]
        m = self.module
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])

        # ---- what it gives, or where it is controlled
        panel = self.panel = theme.Panel(m.name)
        lay.addWidget(panel, 3)
        self.elsewhere = theme.Status()
        panel.body.addWidget(self.elsewhere)
        self.controls = QtWidgets.QWidget()
        panel.body.addWidget(self.controls)
        panel.body.addStretch(1)
        v = QtWidgets.QVBoxLayout(self.controls)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(SIZE["gap"])
        about = theme.label(m.about, wrap=True)
        about.setMinimumHeight(2 * about.fontMetrics().lineSpacing())  # the page has to know its height, or the fields below are cut on a small screen
        v.addWidget(about)
        self.fields = grid = QtWidgets.QGridLayout()
        grid.setSpacing(SIZE["gap"])
        self.boxes, self.form = {}, {}
        self._needs = None
        for f in m.fields:
            box = self._choice(f) if f.choices else self._text(f) if f.text else number_box(f)
            if not f.choices and not f.text:
                box.valueChanged.connect(lambda value, k=f.key: self._changed(k, value))
            box.setMinimumHeight(SIZE["control_height"])  # on a small screen the page scrolls, and the fields are not cut
            self.boxes[f.key], self.form[f.key] = box, theme.form_field(f.name, box)
        for c in range(4):
            grid.setColumnStretch(c, 1)
        v.addLayout(grid)
        self.note = theme.label("", "", wrap=True)
        v.addWidget(self.note)
        self.arm = ArmRow(stim, self._do)
        self.status, self.arm_btn, self.disarm_btn, self.stop_btn = self.arm.status, self.arm.arm_btn, self.arm.disarm_btn, self.arm.stop_btn
        v.addWidget(self.arm)

        # ---- where its lines are
        self.wiring = theme.Panel("Lines")
        lay.addWidget(self.wiring, 2)
        b = self.wiring.body
        self.place = QtWidgets.QComboBox()
        for words, where, about in stim.places().choices(stim.place(key)):
            self.place.addItem(words, where)
            self.place.setItemData(self.place.count() - 1, about, QtCore.Qt.ItemDataRole.ToolTipRole)
        self.place.setToolTip("The computer of this setup whose board has the lines. Only pyRIS on that computer controls this stimulation")
        self.place_field = theme.form_field("The lines are on", self.place)
        b.addWidget(self.place_field)
        self.place_field.setVisible(key != "opto")
        self.edits = {}
        self.line_fields = QtWidgets.QWidget()
        fields = QtWidgets.QVBoxLayout(self.line_fields)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(SIZE["gap"])
        for signal, words in m.signals.items():
            e = self.edits[signal] = QtWidgets.QLineEdit()
            e.setToolTip("The output of the board to which this input of the device is connected")
            e.setPlaceholderText("not set, for example " + (m.example or ("port0/line8" if stim.here == "imaging" else "Dev4/ao14" if m.board == "sound_out" else "Dev1/port0/line8 or Dev1/ao3")))
            e.textEdited.connect(lambda _: self._edited())
            fields.addWidget(theme.form_field(words, e))
        self.connected = {f.key: number_box(f) for f in m.device}  # what is connected to them
        for f in m.device:
            self.connected[f.key].valueChanged.connect(lambda _: self._edited())
            fields.addWidget(theme.form_field(f.name, self.connected[f.key]))
        b.addWidget(self.line_fields)
        self.wiring_note = theme.Status()
        self.cancel_btn, self.apply_btn = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton("Apply")
        self.cancel_btn.setToolTip(theme.CANCEL)
        self.apply_btn.setToolTip(theme.APPLY)
        self.cancel_btn.clicked.connect(self.load)
        self.apply_btn.clicked.connect(self._apply)
        b.addLayout(theme.side_by_side((self.wiring_note, 1), (self.cancel_btn, 0), (self.apply_btn, 0)))
        b.addStretch(1)
        self.place.activated.connect(lambda _: self._moved())
        self.load()

    def _choice(self, f):
        box = QtWidgets.QComboBox()
        for value, words in f.choices.items():
            box.addItem(words, value)
        box.setToolTip(f.tip)
        box.activated.connect(lambda _: self._changed(f.key, box.currentData()))
        return box

    def _text(self, f):
        box = QtWidgets.QLineEdit()
        box.setToolTip(f.tip)
        box.setPlaceholderText("Not entered")
        box.editingFinished.connect(lambda: box.text() != str(self.stim.settings(self.key)[f.key]) and self._changed(f.key, box.text().strip()))
        return box

    def _show_fields(self, needs) -> None:
        """Only the settings that count, without gaps."""
        if needs != self._needs:
            self._needs = needs
            shown = [k for k in self.form if k in needs]
            for w in self.form.values():
                self.fields.removeWidget(w)
                w.hide()
            n = 0
            for k in shown:
                wide = 2 if isinstance(self.boxes[k], QtWidgets.QLineEdit) else 1
                n += n % 4 == 3 and wide == 2  # it does not fit into this row
                self.fields.addWidget(self.form[k], n // 4, n % 4, 1, wide)
                self.form[k].show()
                n += wide

    # ------------------------------------------------------------------ lines
    def load(self) -> None:
        """As they are set."""
        self.place.setCurrentIndex(self.place.findData(self.stim.place(self.key)))
        self._show_lines(self.stim.lines(self.key), self.stim.connected(self.key))
        self.wiring_note.clear()
        self._edited()

    def _moved(self):
        """A line of one computer means nothing on the other one."""
        back = self.place.currentData() == self.stim.place(self.key)
        self._show_lines(*(self.stim.lines(self.key), self.stim.connected(self.key)) if back else ({}, {}))
        self._edited()

    def _show_lines(self, lines, connected):
        for signal, e in self.edits.items():
            e.setText(lines.get(signal, ""))
        for k, box in self.connected.items():
            box.blockSignals(True)
            box.setValue(connected.get(k, 0.0))
            box.blockSignals(False)

    def _edited(self):
        place, lines, connected = self.place.currentData(), self.stim.lines(self.key), self.stim.connected(self.key)
        new = place != self.stim.place(self.key) or any(e.text().strip() != lines.get(s, "") for s, e in self.edits.items()) or \
            any(box.value() != connected[k] for k, box in self.connected.items())
        self.line_fields.setVisible(place == self.stim.here)
        for b in (self.cancel_btn, self.apply_btn):
            b.setVisible(new)

    def _apply(self):
        try:
            self.stim.set_lines(self.key, self.place.currentData(), **{s: e.text() for s, e in self.edits.items()}, **{k: box.value() for k, box in self.connected.items()})
        except Exception as error:
            self.wiring_note.set("error", str(error))
            return
        self.load()
        self.changed.emit()

    # ------------------------------------------------------------------ times and arming
    def _changed(self, key, value):
        self._do(self.stim.change, self.key, **{key: value})

    def _do(self, what, /, *args, **kw):
        try:
            what(*args, **kw)
            self._refused = ""
        except Exception as error:
            self._refused = str(error)
        self.changed.emit()

    _refused = ""

    def refresh(self) -> None:
        s, key = self.stim, self.key
        here, armed, busy = s.is_here(key), key in s.armed, s.busy()
        self.controls.setVisible(here)
        self.elsewhere.setVisible(not here)
        if not here:
            where, lines = s.where(key), s.lines(key)
            text = f"The {self.module.name} line is on {where}: control it there."
            if lines and s.here == "imaging":
                text += " " + ", ".join(f"{self.module.signals[k]} {line}" for k, line in lines.items()) + " of that computer."
            self.elsewhere.set("idle", text + (" To change this: Settings, General." if key == "opto" else ""))
        self.wiring.setVisible(here or key != "opto")
        self._show_fields(self.module.needs(s.settings(key), s.lines(key)))
        settings = s.settings(key)
        self.note.setText(self.module.note(settings))
        self.note.setVisible(bool(self.note.text()))
        for k, box in self.boxes.items():
            value = settings[k]
            box.blockSignals(True)
            if isinstance(box, QtWidgets.QComboBox):
                box.setCurrentIndex(box.findData(value))
            elif isinstance(box, QtWidgets.QLineEdit):
                if not box.hasFocus():
                    box.setText(str(value))
            else:
                box.setValue(int(value) if isinstance(box, QtWidgets.QSpinBox) else float(value))
            box.blockSignals(False)
            box.setEnabled(not armed and not busy)
        if self.apply_btn.isHidden():  # nothing half typed
            self.load()
        for w in (self.place, *self.edits.values(), *self.connected.values(), self.apply_btn):
            w.setEnabled(not busy)
        self.arm.refresh(key, self._refused)


class _Shown(QtWidgets.QWidget):
    """One module at a time. A stack of Qt would be as high as the highest of all; the rest of the page is for the pulses."""

    def __init__(self):
        super().__init__()
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Maximum)
        self.every = []
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

    def add(self, w: QtWidgets.QWidget) -> None:
        w.hide()
        self.every.append(w)
        self.layout().addWidget(w)

    def show_only(self, shown: QtWidgets.QWidget) -> None:
        for w in self.every:
            if w is not shown:
                w.hide()  # first, so that the window never needs room for two
        shown.show()


class StimPage(QtWidgets.QWidget):
    """Its contents are made when it is opened for the first time: most windows have this page, and it would make each of them open later."""
    parts_made = QtCore.Signal()
    chosen_elsewhere = False  # True: what is in the list, and what is on, is decided elsewhere (stim_system.py); here are only the settings
    has_all_own = False  # True: also the modules that a user has made as sensory stimuli, because the other page has those of another board

    def __init__(self, engine, views: dict | None = None, panels=(), stim=None, sensory: bool = False, beside: dict | None = None):
        """views: module -> widget that is shown for it when it is controlled by this program, in place of the common one.
        panels: (widget, modules): a device that belongs to these modules, such as a micromanipulator. It is on the right while one of them
        is shown, wherever their lines are, and also while they are not used: an electrode is placed before the experiment.
        stim: in place of engine.stim (engine/stim/joined.py).
        sensory: with the modules that the animal sees or hears, in place of all others. beside: the views of the other page, for their pulses."""
        super().__init__()
        self.engine, self.stim = engine, stim or engine.stim
        self.own = {k: w for k, w in (views or {}).items() if w is not None}
        self.sensory, self.beside = sensory, beside or {}
        self.shown = ""
        self._shown = None
        self.made = False
        self.keys = self._listed()
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.columns = Borders(SIDE, "columns")
        lay.addWidget(self.columns)
        self.stack = QtWidgets.QStackedWidget()
        for w in self.own.values():
            self.stack.addWidget(w)
        self.right = QtWidgets.QVBoxLayout(self.columns.add(QtWidgets.QWidget(), share=1))
        self.right.setContentsMargins(0, 0, 0, 0)
        self.right.setSpacing(SIZE["gap"])
        self.right.addWidget(self.stack, 1)
        self.panels = [(w, tuple(modules)) for w, modules in panels if w is not None]
        for w, modules in self.panels:
            unknown = set(modules) - set(self.stim.modules)
            if unknown:
                raise ValueError(f"There is no module {', '.join(sorted(unknown))}.")
            self.columns.add(w)

    def _belongs(self, key: str) -> bool:
        return self.stim.modules[key].sensory == self.sensory or self.has_all_own and key.startswith(PREFIX)

    def _listed(self) -> list[str]:
        """The modules in the list: those that were added. What pyRIS has for the page Sensory stimuli is always there."""
        always = [k for k in self.stim.keys() if self._fixed(k)] if self.sensory else []
        return [*always, *(k for k in self.stim.added() if self._belongs(k) and k not in always)]

    def _fixed(self, key: str) -> bool:
        return self.sensory and self._belongs(key) and not key.startswith(PREFIX)

    def setVisible(self, on: bool) -> None:
        if on:
            self.make()  # before it is on the screen
        super().setVisible(on)

    def make(self) -> None:
        """The list, the modules and the plot, if they are not there yet. Also called by the Detacher (gui/detach.py)."""
        if self.made:
            return
        self.made = True
        self.list_panel = theme.Panel("Devices" if self.chosen_elsewhere else "Modules")
        self.about = theme.label("Lit modules are used in this experiment" if not self.chosen_elsewhere else ELSEWHERE, wrap=True)
        self.list_panel.body.addLayout(theme.side_by_side((self.about, 1), (theme.info_sign(SENSORY_INFO if self.sensory else ELSEWHERE_INFO if self.chosen_elsewhere else INFO), 0)))
        grid = self.grid = QtWidgets.QGridLayout()
        grid.setVerticalSpacing(4)
        self._list_modules()
        self.list_panel.body.addLayout(grid)
        self.add_btn = QtWidgets.QPushButton("Add module")
        self.add_btn.setToolTip("Puts a stimulation device on the list, or makes a module of your own")
        self.add_btn.setIcon(theme.own_icon("plus"))
        self.add_menu = QtWidgets.QMenu(self.add_btn)
        self.add_menu.setToolTipsVisible(True)
        self.add_menu.aboutToShow.connect(self._fill_menu)
        self.add_btn.setMenu(self.add_menu)
        self.no_new = theme.label("", wrap=True)
        self.list_panel.body.addWidget(self.add_btn)
        self.list_panel.body.addWidget(self.no_new)
        self.add_btn.setVisible(not self.chosen_elsewhere)
        self.list_panel.body.addStretch(1)
        self.columns.add(self.list_panel, 300, at=0)

        common = QtWidgets.QWidget()
        right = QtWidgets.QVBoxLayout(common)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(SIZE["gap"])
        self.views: dict[str, ModuleView] = {}  # made when they are shown for the first time
        self.common = _Shown()
        self.generator = GeneratorView(self.stim)  # of all modules that were made here
        self.generator.arm.with_buttons = not self.chosen_elsewhere
        self.generator.changed.connect(self.refresh)
        self.generator.removed.connect(lambda _: self._modules_changed())
        self.common.add(self.generator)
        self.nothing = theme.Panel("No module")
        self.nothing.body.addWidget(theme.label("Press Add module at the left to begin.", "", wrap=True))
        self.common.add(self.nothing)
        right.addWidget(self.common)
        self.trigger = TriggerFields(self.engine, self._put_trigger, self.stim)
        self.trigger.changed.connect(self.refresh)
        right.addWidget(self.trigger)
        self.plan = theme.Panel("Pulses of all used modules")
        self.plot = pg.PlotWidget()
        self.plot.setLabel("bottom", "Time from the start of the recording (s)")
        self.plot.setMouseEnabled(x=True, y=False)
        self.plot.setMenuEnabled(False)
        self._end = 1.0
        self.reset = ResetView(lambda: self.plot.setXRange(0, self._end, padding=0))
        self.reset.add(self.plot)
        self.plan.body.addWidget(self.plot, 1)
        right.addWidget(self.plan, 1)
        self.space = QtWidgets.QWidget()  # in its place while no module is used
        right.addWidget(self.space, 1)
        self.stack.insertWidget(0, common)
        self.timing = TimingBar(self.stim)
        self.timing.changed.connect(self.refresh)
        self.right.addWidget(self.timing)
        self.select(self.keys[0] if self.keys else "")
        self.refresh()
        self.parts_made.emit()

    def view(self, key: str) -> QtWidgets.QWidget:
        """What shows this module in the common part."""
        if not key:
            return self.nothing
        if key not in MODULES:
            return self.generator
        if key not in self.views:
            v = self.views[key] = ModuleView(self.stim, key)
            v.arm.with_buttons = not self.chosen_elsewhere
            if self.chosen_elsewhere:
                v.panel.findChild(QtWidgets.QLabel).setText(title(v.module))
            v.changed.connect(self.refresh)
            self.common.add(v)
            v.refresh()
        return self.views[key]

    def _list_modules(self) -> None:
        """A button and the state of each module. Anew after one was added or taken off."""
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        self.keys = self._listed()
        self.buttons, self.use_btns, self.off_btns, self.states = {}, {}, {}, {}
        self.grid.setColumnStretch(0, 1)
        for r, key in enumerate(self.keys):
            button, use = QtWidgets.QPushButton(), QtWidgets.QPushButton()
            button.setToolTip("Shows the settings of this module at the right")
            use.setToolTip("Whether the module gives its pulses in recordings")
            button.clicked.connect(lambda _, k=key: self.select(k))
            use.clicked.connect(lambda _, k=key: self._use(k))
            self.buttons[key], self.use_btns[key], self.states[key] = button, use, theme.Status(short=True)
            self.grid.addWidget(button, 3 * r, 0)
            off = self.off_btns[key] = theme.icon_button("x", f"Take {self.stim.modules[key].name} off the list. Its settings and lines stay", lambda k=key: self._take_off(k), own=False)
            self.grid.addWidget(use, 3 * r, 1)
            self.grid.addWidget(off, 3 * r, 2)
            if self._fixed(key) or self.chosen_elsewhere:
                off.hide()
            self.grid.addWidget(self.states[key], 3 * r + 1, 0, 1, 3)
            self.grid.setRowMinimumHeight(3 * r + 2, SIZE["gap"])

    def _modules_changed(self, show: str = "") -> None:
        """show: this module; without it the one that was shown, if it is still there."""
        self._list_modules()
        self.shown = show or (self.shown if self.shown in self.keys else self.keys[0] if self.keys else "")
        self.refresh()
        self.select(self.shown)

    def _fill_menu(self) -> None:
        """All that this setup can have and that is not in the list yet."""
        s = self.stim
        self.add_menu.clear()
        for key in s.keys():
            if key not in self.keys and self._belongs(key):
                place = "" if s.is_here(key) else f" ({s.places().find(s.place(key)).words})"
                self.add_menu.addAction(s.modules[key].name + place, lambda k=key: self._add(k)).setToolTip(s.modules[key].about)
        if self.add_menu.actions():
            self.add_menu.addSeparator()
        own = self.add_menu.addAction("Make my own\u2026", self.new_module)
        own.setToolTip(s.own_refused() or "A name, a digital or analog output, and a function generator for its pulses")
        own.setEnabled(not s.own_refused())

    def _add(self, key: str) -> None:
        self._change_list(self.stim.add, key, show=key)

    def _take_off(self, key: str) -> None:
        self._change_list(self.stim.take_off, key)

    def _change_list(self, what, key, show: str = "") -> None:
        try:
            what(key)
            self._list_refused = ""
        except Exception as error:
            self._list_refused = str(error)
        self._modules_changed(show if show in self._listed() else "")

    _list_refused = ""

    def _put_trigger(self, **values) -> None:
        shown = self.view(self.shown)
        shown._do(self.stim.set_trigger, self.shown, **values)

    def new_module(self) -> None:
        self.make()
        try:
            key = self.stim.create(sensory=self.sensory)
            self._list_refused = ""
        except Exception as error:
            self._list_refused = str(error)
            self.refresh()
            return
        self._modules_changed(key)
        self.generator.name.setFocus()
        self.generator.name.selectAll()

    # ------------------------------------------------------------------ choice
    def select(self, key: str) -> None:
        """Show this module on the right. Nothing is used, left out or disarmed by looking at it."""
        self.make()
        self.shown = key
        self._mark()
        for w, modules in self.panels:
            w.setVisible(key in modules)
        if key in self.own:
            self.stack.setCurrentWidget(self.own[key])
        else:
            self.stack.setCurrentIndex(0)
            shown = self.view(key)
            if shown is self.generator:
                self.generator.show_module(key)
            self.common.show_only(shown)
            self._show_trigger()
            self._draw()
        if key:
            self.timing.refresh(key)
        else:
            self.timing.hide()

    def _show_trigger(self) -> None:
        s, key = self.stim, self.shown
        there = bool(key) and key not in self.own and s.is_here(key)
        self.trigger.setVisible(there)
        if there:
            m = s.modules[key]
            self.trigger.show_trigger(s.trigger(key), m.name, key not in s.armed and not s.busy(), s.only_recording(key), m.own_start)

    def _use(self, key: str) -> None:
        """Use this module, and show it to be set; or leave it out."""
        on = not self.stim.uses(key)
        try:
            self.stim.use(key, on)
        except Exception as error:
            self.refresh()
            self.states[key].set("error", str(error))
            return
        if on:
            self.select(key)
        self.refresh()

    def _mark(self):
        """Lit: used. The arrow points to the module that is shown."""
        s = self.stim
        for key, b in self.buttons.items():
            name, used, use = title(s.modules[key]) if self.chosen_elsewhere else s.modules[key].name, s.uses(key), self.use_btns[key]
            set_kind(b, "primary" if (key == self.shown if self.chosen_elsewhere else used) else "")
            b.setText(f"{name}  \u203a" if key == self.shown else name)
            b.setToolTip(f"Show {name}. This does not change whether the experiment uses it")
            use.setText("Leave out" if used else "Use")
            use.setToolTip(f"Leave {name} out of this experiment" if used else f"Use {name} in this experiment")
            use.setVisible(s.is_here(key) and not self.chosen_elsewhere)
            use.setEnabled(not s.busy())
            self.off_btns[key].setEnabled(not s.busy())

    # ------------------------------------------------------------------ display
    def update_state(self, outside: bool = False) -> None:
        """Called again and again; draws only after a change. outside: a part of it is in a window of its own."""
        if seen(self) or outside and self.made:
            s = self.stim
            s.look_around()
            now = repr((s.settings(self.shown) if self.shown else "", s.trigger(self.shown) if self.shown else "", self.engine.state, s.rate(), sorted(s.armed), s.busy(),
                        s.added(), [[(c["name"], c.get("description")) for c in s.traces(where)] for where in ("here", "link")],
                        [(p.cfg["stim"], p.cfg["stim_lines"]) for p in s.parts],
                        [s.state(k) for k in self.keys if k in s.armed or s.own_page(k)]))
            if now != self._shown:
                if self._listed() != self.keys:
                    self._modules_changed()
                self.refresh()
                self._shown = now
            elif self.shown in self.keys:
                self.timing.look()
                self.trigger.look()

    def refresh(self) -> None:
        if not self.made:
            return
        s = self.stim
        self._mark()
        for key in self.keys:
            self.states[key].set(*s.state(key))
        for key, w in self.own.items():
            w.setEnabled(s.uses(key))
        for v in self.views.values():
            v.refresh()
        if self.generator.key:
            self.generator.refresh()
        if self.shown in self.keys:
            self.timing.refresh(self.shown)
            if self.shown not in self.own:
                self._show_trigger()
        self.add_btn.setEnabled(not s.busy())
        self.no_new.setVisible(bool(self._list_refused))
        self.no_new.setText(self._list_refused)
        self._draw()

    def _pulses(self, key) -> list[Row]:
        m = self.stim.modules[key]
        if view := self.own.get(key) or self.beside.get(key):
            give = getattr(view, "pulses", None)
            return [Row(m.name, *give(), nm=source_nm(self.engine.cfg, key, m.name))] if give else []
        rate, lines, (edges, forms) = self.stim.rate(), self.stim.lines(key), self.stim.shapes(key)
        if m.device:  # the volts are not known before the device is; the plot shows the shape in any case
            forms = {signal: tuple((count, shape, volts or 1.0) for count, shape, volts in form) for signal, form in forms.items()}
        after = " after its trigger" if self.stim.waits(key) else ""
        return [Row(line_name(m, signal) + after, on / rate, off / rate, forms.get(signal, ()), source_nm(self.engine.cfg, key, m.name, signal))
                for signal, (on, off) in edges.items() if signal == "trigger" or signal in lines or m.device]

    def _draw(self) -> None:
        keys = self.stim.chosen()
        used = list(keys)
        if self.shown in self.keys and self.shown not in (*used, *self.own) and self.stim.is_here(self.shown):
            keys.append(self.shown)  # what is set is seen before it is used
        rows = [row if key in used else row._replace(name=f"{row.name} (not used)") for key in keys for row in self._pulses(key) if len(row.on)]
        waits = [k for k in keys if self.stim.waits(k)]
        self.plan.setVisible(bool(keys))
        self.space.setVisible(not keys)
        self.plot.setLabel("bottom", "Time from the start of the recording" + (", or from the trigger" if waits else "") + " (s)")
        axis = self.plot.getAxis("left")
        axis.setTicks([[(-k - 0.6, row.name) for k, row in enumerate(rows)]])
        self.plot.setMinimumHeight(AXIS + LINE * min(max(len(rows), 1), 6))  # so that the names are apart
        end = max([1.0, *(float(row.off[-1]) for row in rows)]) * 1.02
        draw(self.plot, rows, 0.0, end)
        self._end = end
        if not self.reset.changed:  # a zoom stays while the pulses are edited
            self.reset.reset()
