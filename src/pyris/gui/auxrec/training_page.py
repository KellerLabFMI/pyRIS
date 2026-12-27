"""The page Training of the auxiliary recorder: water and air puffs for licks (engine/licks/). Its second view has the behaviour events (events_view.py).

On the left the training that runs, its counts, and valves opened by hand. On the right the rules, the lick detectors and the outputs, which cannot be changed meanwhile.
"""

from __future__ import annotations

import copy

import numpy as np
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from ...engine.licks.control import FLUSH_S
from ...engine.licks.settings import DECIDES, GIVES, KIND, LICKS, LONGEST_WINDOW_S, OUTPUTS, SPOUTS, STARTS
from ...engine.stim.base import Field
from .. import tables, theme
from ..borders import SIDE, Borders
from ..detach import seen
from ..stim_generator import number_box
from .events_view import EventsView

OUTCOMES = {"a": "Lick A", "b": "Lick B", "none": "No lick"}
VIEWS = ("Training with licks", "Behaviour events")
KINDS = ("Name", "Begins with", *OUTCOMES.values())
COUNTS = ("Kind", "Trials", *OUTCOMES.values(), "Other")
CHANCE = Field("", "Probability", " %", hi=100, decimals=1, tip="In how many of these cases it is given, drawn at random. 100 %: always")
SECONDS = Field("", "", " s", hi=LONGEST_WINDOW_S)
VOLTS = Field("", "", " V", lo=-10, hi=10)
LATE = "Water comes up to about 0.1 s after the lick: the inputs are read in blocks. How long a valve is open, the board times itself."


def _choice(items, tip: str = "") -> QtWidgets.QComboBox:
    box = QtWidgets.QComboBox()
    for value, words in dict(items).items():
        box.addItem(words, value)
    box.setToolTip(tip)
    return box


def _grid(cells, columns: int) -> QtWidgets.QGridLayout:
    grid = QtWidgets.QGridLayout()
    grid.setSpacing(SIZE["gap"])
    for n, w in enumerate(cells):
        grid.addWidget(w, n // columns, n % columns, QtCore.Qt.AlignmentFlag.AlignBottom)
    for c in range(columns):
        grid.setColumnStretch(c, 1)
    return grid


def _scrolled(*panels) -> QtWidgets.QScrollArea:
    inner = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(inner)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(SIZE["gap"])
    for p in panels:
        lay.addWidget(p)
    lay.addStretch(1)
    area = QtWidgets.QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(inner)
    return area


class TrainingPage(QtWidgets.QWidget):
    def __init__(self, engine):
        super().__init__()
        self.engine, self.training = engine, engine.training
        self.at = 0  # the kind of trial that is chosen
        self._refused = ""
        self._boxes: list = []  # (widget, path in the settings, factor of the number that is shown)
        self._counted = None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.views = QtWidgets.QTabBar()
        for words in VIEWS:
            self.views.addTab(words)
        self.views.currentChanged.connect(self._view_chosen)
        lay.addWidget(self.views)
        self.stack = QtWidgets.QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.events: EventsView | None = None  # made when it is opened for the first time
        columns = Borders(SIDE, "training")
        self.stack.addWidget(columns)
        self.locked = [self._trials(), self._gets(), self._detectors(), self._outputs()]  # while it runs
        columns.add(_scrolled(self._run_panel(), self._hand_panel()), 440)
        columns.add(_scrolled(*self.locked), share=1)
        self.refresh()

    def _view_chosen(self, k: int) -> None:
        if k == 1 and self.events is None:
            self.events = EventsView(self.engine)
            self.stack.addWidget(self.events)
        self.stack.setCurrentIndex(k)

    # ------------------------------------------------------------------ fields
    def _bind(self, widget, *path, factor: float = 1.0):
        """The widget shows this setting and writes it at once. "kind" in the path stands for the kind that is chosen."""
        self._boxes.append((widget, path, factor))
        if isinstance(widget, QtWidgets.QComboBox):
            widget.activated.connect(lambda _: self._set(path, widget.currentData()))
        elif isinstance(widget, QtWidgets.QAbstractButton):
            widget.toggled.connect(lambda on: self._set(path, on))
        elif isinstance(widget, QtWidgets.QLineEdit):
            widget.editingFinished.connect(lambda: widget.text().strip() != str(self._get(path)) and self._set(path, widget.text().strip()))
        else:
            widget.valueChanged.connect(lambda v: self._set(path, v / factor))
        return widget

    def _path(self, path) -> list:
        return [part for p in path for part in (("kinds", self.at) if p == "kind" else (p,))]

    def _get(self, path):
        out = self.training.settings
        for p in self._path(path):
            out = out[p]
        return out

    def _set(self, path, value) -> None:
        top, *rest = self._path(path)
        new = copy.deepcopy(self.training.settings[top])
        if rest:
            at = new
            for p in rest[:-1]:
                at = at[p]
            at[rest[-1]] = value
        else:
            new = value
        self._do(self.training.change, **{top: new})

    def _do(self, what, /, *args, **kw) -> None:
        try:
            what(*args, **kw)
            self._refused = ""
        except Exception as error:
            self._refused = str(error)
        self.refresh()

    def _number(self, f: Field, *path, factor: float = 1.0, tip: str = ""):
        box = number_box(f)
        if tip:
            box.setToolTip(tip)
        return self._bind(box, *path, factor=factor)

    # ------------------------------------------------------------------ left: the training that runs
    def _run_panel(self):
        g = theme.Panel("Training")
        self.status = theme.Status()
        g.body.addWidget(self.status)
        self.start_btn = QtWidgets.QPushButton("Start training")
        set_kind(self.start_btn, "primary")
        self.start_btn.setToolTip("From now on the rules at the right open the valves. The recorder has to listen")
        self.start_btn.setIcon(icon("play", "on_accent"))
        self.start_btn.clicked.connect(lambda: self._do(self.training.start))
        self.stop_btn = QtWidgets.QPushButton("Stop training")
        self.stop_btn.setIcon(icon("stop"))
        self.stop_btn.setToolTip("Closes all valves at once. A recording goes on")
        self.stop_btn.clicked.connect(lambda: self._do(self.training.stop))
        g.body.addLayout(theme.side_by_side(self.start_btn, self.stop_btn))
        self.why_not = theme.StatusList()
        g.body.addWidget(self.why_not)
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, COUNTS, COUNTS[1:], read_only=True)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.setFixedHeight(180)
        g.body.addWidget(self.table)
        self.totals = theme.label("", "", wrap=True)
        g.body.addWidget(self.totals)
        self.file = theme.label("", wrap=True)
        g.body.addWidget(self.file)
        return g

    def _hand_panel(self):
        g = theme.Panel("By hand")
        self.which = _choice(OUTPUTS, "The valve that the buttons of this panel open")
        self.which.activated.connect(lambda _: self.refresh())
        self.times = number_box(Field("", "", lo=1, hi=1000, decimals=0, tip="How many times Test opens the valve"))
        self.every = number_box(Field("", "", " s", lo=0.05, hi=60, decimals=2, tip="Time from one opening of the test to the next"))
        self.every.setValue(1.0)
        self.flush_s = number_box(Field("", "", " s", lo=1, hi=FLUSH_S, decimals=0, tip="How long Open keeps the valve open"))
        self.flush_s.setValue(5)
        self.give_btn, self.test_btn, self.flush_btn, self.close_btn = (QtWidgets.QPushButton(t) for t in ("Give once", "Test", "Open", "Close"))
        self.give_btn.clicked.connect(lambda: self._do(self.training.give, self.which.currentData()))
        self.test_btn.clicked.connect(lambda: self._do(self.training.give, self.which.currentData(), self.times.value(), self.every.value()))
        self.flush_btn.clicked.connect(lambda: self._do(self.training.flush, self.which.currentData(), self.flush_s.value()))
        self.close_btn.clicked.connect(lambda: self._do(self.training.stop))
        self.give_btn.setToolTip("Opens the valve once now, for the length that is set at Water and air puffs")
        self.test_btn.setToolTip("Many openings of the length that is set, to weigh the water of all of them")
        self.flush_btn.setToolTip("Stays open for so long, to fill or clean the tube")
        self.close_btn.setToolTip("Closes the valve at once")
        g.body.addLayout(theme.side_by_side((theme.form_field("Output", self.which), 1), (self.give_btn, 0), (self.close_btn, 0)))
        self.tests = QtWidgets.QWidget()
        rows = QtWidgets.QVBoxLayout(self.tests)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(SIZE["gap"])
        rows.addLayout(theme.side_by_side((theme.form_field("Test: openings", self.times), 1), (theme.form_field("One every", self.every), 1), (self.test_btn, 0)))
        rows.addLayout(theme.side_by_side((theme.form_field("Flush: open for", self.flush_s), 1), (self.flush_btn, 0)))
        g.body.addWidget(self.tests)
        return g

    # ------------------------------------------------------------------ right: the rules
    def _trials(self):
        g = theme.Panel("Trials")
        self.fields = {
            "starts": ("A trial begins with", self._bind(_choice(STARTS, "What tells pyRIS that a trial begins. The fields below show what counts then"), "starts")),
            "decides": ("What the mouse gets", self._bind(_choice(DECIDES, "Whether the licks of the mouse decide what it gets, or every trial gives the same"), "decides")),
            "low": ("Shortest pause", self._number(SECONDS, "pause_s", 0, tip="After a trial. Signals that come sooner are left out")),
            "high": ("Longest pause", self._number(SECONDS, "pause_s", 1, tip="Each pause is drawn at random between the two")),
            "delay_s": ("Licks count after", self._number(SECONDS, "delay_s", tip="From the start of the trial")),
            "window_s": ("Time to lick", self._number(Field("", "", " s", hi=LONGEST_WINDOW_S, empty="No limit"), "window_s",
                                                      tip="No limit: the trial lasts until the mouse licks where it gets something")),
            "free_chance": ("Free water in", self._number(CHANCE, "free_chance", factor=100, tip="Trials in which the water comes at once, without a lick")),
            "more_after_s": ("More after (s)", self._bind(QtWidgets.QLineEdit(), "more_after_s")),
        }
        self.fields["more_after_s"][1].setPlaceholderText("for example 2, 2")
        self.fields["more_after_s"][1].setToolTip("More of the same in one trial: 2, 2 is once 2 s after the first, and once more 2 s later")
        self.cells = {k: theme.form_field(words, w) for k, (words, w) in self.fields.items()}
        g.body.addLayout(theme.side_by_side(self.cells["starts"], self.cells["decides"]))
        g.body.addLayout(theme.side_by_side(*(w for k, w in self.cells.items() if k not in ("starts", "decides"))))
        self.while_on = self._bind(QtWidgets.QCheckBox("The trial ends when its signal ends"), "while_on")
        self.while_on.setToolTip("For a reward zone: nothing is given once the mouse has left it")
        g.body.addWidget(self.while_on)
        return g

    def _gets(self):
        g = self.kinds_panel = theme.Panel("Kinds of trials")
        self.kinds = QtWidgets.QTableWidget()
        tables.set_up(self.kinds, KINDS, read_only=True)
        self.kinds.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.kinds.setFixedHeight(150)
        self.kinds.itemSelectionChanged.connect(self._chosen)
        g.body.addWidget(self.kinds)
        self.add_btn, self.delete_btn = QtWidgets.QPushButton("Add kind"), QtWidgets.QPushButton("Delete kind")
        self.add_btn.setToolTip("Another kind of trial, for example a second grating with rules of its own")
        self.delete_btn.setToolTip("Deletes the chosen kind of trial")
        self.add_btn.clicked.connect(self._add)
        self.delete_btn.clicked.connect(self._delete)
        row = theme.side_by_side((self.add_btn, 0), (self.delete_btn, 0))
        row.addStretch(1)
        g.body.addLayout(row)
        self.name = self._bind(QtWidgets.QLineEdit(), "kind", "name")
        self.name.setPlaceholderText("for example grating 90")
        self.name.setToolTip("What this kind of trial is called, here and in the files")
        self.signal = self._bind(QtWidgets.QComboBox(), "kind", "channel")
        self.signal.setToolTip("The input that says which stimulus is shown. All inputs are on the Channels page")
        self.kind_cells = {
            "name": theme.form_field("Name", self.name),
            "channel": theme.form_field("Input of its signal", self.signal),
            "from_v": theme.form_field("From", self._number(VOLTS, "kind", "from_v", tip="The trial begins when the input comes between these two voltages and stays there for 5 ms")),
            "to_v": theme.form_field("To", self._number(VOLTS, "kind", "to_v", tip="Upper end of the voltages that mean this kind of trial")),
            "share": theme.form_field("Share of the trials", self._number(Field("", "", hi=1000), "kind", "share", tip="Compared with the other kinds: 1 and 1 is one half each"))}
        g.body.addLayout(theme.side_by_side((self.kind_cells["name"], 2), (self.kind_cells["channel"], 2), (self.kind_cells["from_v"], 1), (self.kind_cells["to_v"], 1),
                                            (self.kind_cells["share"], 1)))
        self.outcomes = {k: self._outcome(words, "kind", k) for k, words in OUTCOMES.items()}
        g.body.addLayout(theme.side_by_side(*self.outcomes.values()))
        return g

    def _outcome(self, words, *path):
        """What is given, and with which probability."""
        w = QtWidgets.QWidget()
        w.title = theme.ElidedLabel(words)
        *before, key = path
        row = theme.side_by_side((theme.form_field(w.title, self._bind(_choice(GIVES, "What the mouse gets then"), *path)), 3),
                                 (theme.form_field("Probability", self._number(CHANCE, *before, f"{key}_chance", factor=100)), 2))
        row.setContentsMargins(0, 0, 0, 0)
        w.setLayout(row)
        return w

    def _detectors(self):
        g = theme.Panel("Lick detectors")
        self.channels, self.levels, self.spouts, self.outside = [self.signal], {}, {}, {}
        for p, words in SPOUTS.items():
            box = self._bind(QtWidgets.QComboBox(), "licks", p, "channel")
            box.setToolTip("The recorded channel with the signal of this lick detector")
            self.channels.append(box)
            counts = self._bind(_choice(LICKS, "Which change of the signal is a lick, or that there is no detector"), "licks", p, "counts")
            level = self._number(VOLTS, "licks", p, "threshold_v", tip="A lick is counted when the signal crosses this voltage. Compare it with the last second")
            self.levels[p] = theme.label("", "numbers")
            self.levels[p].setToolTip("Lowest and highest voltage of the last second")
            self.spouts[p] = [theme.form_field("Input", box), theme.form_field("Threshold", level), theme.form_field("Last second", self.levels[p])]
            g.body.addLayout(theme.side_by_side((theme.form_field(f"{words}: a lick is", counts), 3), (self.spouts[p][0], 2), (self.spouts[p][1], 1), (self.spouts[p][2], 2)))
            self.outside[p] = self._outcome(f"{words}: a lick outside of the trials gives", "outside", p)
        self.drink = theme.form_field("No puff after water for", self._number(SECONDS, "drink_s", tip="The licks with which the mouse takes its water are not punished"))
        g.body.addLayout(theme.side_by_side((self.outside["a"], 3), (self.outside["b"], 3), (self.drink, 2)))
        return g

    def _outputs(self):
        g = theme.Panel("Water and air puffs")
        self.lines, cells = {}, []
        for o, words in OUTPUTS.items():
            e = self.lines[o] = QtWidgets.QLineEdit()
            e.setPlaceholderText("Not set")
            e.setToolTip("Line of the board that opens it: a counter, for example Dev1/ctr0, or port0 of an X Series board, for example Dev1/port0/line8. Kept for this setup")
            e.editingFinished.connect(lambda o=o, e=e: e.text().strip() != self.engine.cfg["valves"][o]["line"] and self._do(self.training.set_line, o, e.text()))
            most = float(self.engine.cfg["valves"][o]["longest_ms"])
            cells += [theme.form_field(f"{words}: line", e),
                      theme.form_field("Open for", self._number(Field("", "", " ms", hi=most, decimals=1, empty="Not entered"), "outputs", o, "ms", tip="Longer gives more. Weigh the water of a Test to know how much one opening is")),
                      theme.form_field("At least between two", self._number(SECONDS, "outputs", o, "gap_s", tip="Whatever would come sooner is left out"))]
        g.body.addLayout(_grid(cells, 6))
        most = self._number(Field("", "", hi=100000, decimals=0, empty="No limit"), "most_water", tip="The training ends by itself after so many")
        g.body.addLayout(_grid([theme.form_field("Highest number of rewards", most)], 6))
        g.body.addWidget(theme.label("The cue is a pulse at the start of each trial that begins after a pause. " + LATE, wrap=True))
        return g

    # ------------------------------------------------------------------ kinds of trials
    def _chosen(self) -> None:
        row = self.kinds.currentRow()
        if 0 <= row != self.at:
            self.at = row
            self.refresh()

    def _add(self) -> None:
        kinds = copy.deepcopy(self.training.settings["kinds"])
        taken = {k["name"] for k in kinds}
        name = next(n for i in range(len(kinds) + 1, 10000) if (n := f"Kind {i}") not in taken)
        kinds.append({**copy.deepcopy(KIND), "name": name, "channel": kinds[-1]["channel"] if kinds else ""})
        self.at = len(kinds) - 1
        self._do(self.training.change, kinds=kinds)

    def _delete(self) -> None:
        kinds = copy.deepcopy(self.training.settings["kinds"])
        del kinds[self.at]
        self.at = max(0, self.at - 1)
        self._do(self.training.change, kinds=kinds)

    # ------------------------------------------------------------------ display
    def refresh(self) -> None:
        """The settings, after each change."""
        s, names = self.training.settings, [c["name"] for c in self.engine.cfg["channels"]]
        self.at = min(self.at, len(s["kinds"]) - 1)
        for box in self.channels:
            if [box.itemData(i) for i in range(1, box.count())] != names:
                box.clear()
                box.addItem("Not chosen", "")
                for n in names:
                    box.addItem(n, n)
        for w, path, factor in self._boxes:
            value = self._get(path)
            w.blockSignals(True)
            if isinstance(w, QtWidgets.QComboBox):
                if (i := w.findData(value)) < 0:  # a channel that is not there any more
                    w.addItem(f"{value} (missing)", value)
                    i = w.count() - 1
                w.setCurrentIndex(i)
            elif isinstance(w, QtWidgets.QAbstractButton):
                w.setChecked(bool(value))
            elif isinstance(w, QtWidgets.QLineEdit):
                if not w.hasFocus():
                    w.setText(str(value))
            else:
                w.setValue(round(value * factor) if isinstance(w, QtWidgets.QSpinBox) else float(value) * factor)
            w.blockSignals(False)
        for o, e in self.lines.items():
            if not e.hasFocus():
                e.setText(self.engine.cfg["valves"][o]["line"])
        self._show_what_counts(s)
        self._show_kinds(s)
        self._wired = self._lines_now()
        self.update_state(anew=True)

    def _lines_now(self) -> list:
        return [self.engine.cfg["valves"][o]["line"] for o in OUTPUTS]

    def _show_what_counts(self, s) -> None:
        """Only the fields that count with these rules."""
        trials, always, timed = s["starts"] != "none", s["decides"] == "always", s["starts"] == "time"
        for k, on in {"decides": trials, "low": trials, "high": timed, "delay_s": trials, "window_s": trials and not always,
                      "free_chance": trials and not always, "more_after_s": trials and always}.items():
            self.cells[k].setVisible(on)
        self.while_on.setVisible(s["starts"] == "signal")
        self.kinds_panel.setVisible(trials)
        used = {p: s["licks"][p]["counts"] != "off" for p in SPOUTS}
        for p, cells in self.spouts.items():
            for w in cells:
                w.setVisible(used[p])
            self.outside[p].setVisible(used[p])
        self.drink.setVisible("puff" in [s["outside"][p] for p in SPOUTS if used[p]])
        for k in ("channel", "from_v", "to_v"):
            self.kind_cells[k].setVisible(not timed)
        self.kind_cells["share"].setVisible(timed)
        for k, w in self.outcomes.items():
            w.setVisible(k == "none" or (used[k] and not always))
        self.outcomes["none"].title.setText("Every trial gives" if always else "No lick")

    def _show_kinds(self, s) -> None:
        t, timed = self.kinds, s["starts"] == "time"
        t.blockSignals(True)
        t.setRowCount(len(s["kinds"]))
        for r, k in enumerate(s["kinds"]):
            begins = f"Share {float(k['share']):g}" if timed else f"{k['channel']} {float(k['from_v']):g} to {float(k['to_v']):g} V" if k["channel"] else "Not entered"
            gives = [GIVES[k[p]] + (f", {100 * float(k[p + '_chance']):g} %" if k[p] and float(k[p + "_chance"]) < 1 else "")
                     if p == "none" or (s["decides"] != "always" and s["licks"][p]["counts"] != "off") else "–" for p in OUTCOMES]
            for c, words in enumerate((k["name"], begins, *gives)):
                t.setItem(r, c, QtWidgets.QTableWidgetItem(words))
        if self.at >= 0:
            t.selectRow(self.at)
        t.blockSignals(False)
        self.delete_btn.setEnabled(len(s["kinds"]) > 1)

    def update_state(self, anew: bool = False) -> None:
        """Whatever changes by itself. Called about ten times per second."""
        t = self.training
        if not anew and not seen(self):
            return
        if not anew and self._wired != self._lines_now():  # entered in a view of the behaviour events
            self.refresh()
            return
        if self.views.currentIndex() == 1:
            self.events.update_state()
            return
        running, hand, listening = t.running, t.by_hand, self.engine.listening
        problems = [] if running else t.problems()
        if self._refused:
            self.status.set("error", self._refused)
        elif running:
            self.status.set("active", "Training runs")
        elif hand:
            self.status.set("busy", "A valve is opened by hand")
        elif problems:
            self.status.set("idle", "Not ready")
        elif not listening:
            self.status.set("idle", "Ready, but the recorder does not listen (Record page)")
        else:
            self.status.set("idle", "Ready")
        if problems != self._told:
            self._told = problems
            self.why_not.set_rows([("warning", p) for p in problems])
            self.why_not.setVisible(bool(problems))
        self.start_btn.setEnabled(not running and not hand and not problems and listening)
        self.stop_btn.setEnabled(running)
        for w in self.locked:
            w.setEnabled(not running and not hand)
        self.give_btn.setEnabled(not hand)
        self.close_btn.setEnabled(hand)
        self.tests.setEnabled(not running and not hand)
        self._show_levels(listening)
        self._show_counts()

    _told = None

    def _show_levels(self, listening) -> None:
        v = self.engine.latest(1.0)[1] if listening else np.zeros((0, 0))
        names = [c["name"] for c in self.engine.cfg["channels"]]
        for p, w in self.levels.items():
            name = self.training.settings["licks"][p]["channel"]
            k = names.index(name) if name in names else -1
            w.setText(f"{v[:, k].min():.2f} to {v[:, k].max():.2f} V" if len(v) and 0 <= k < v.shape[1] else "–")

    def _show_counts(self) -> None:
        run = self.training.run or self.training.last
        if run is None:
            if self._counted is None:
                self._counted = ()
                self.totals.setText("Nothing was counted yet.")
            return
        now = (id(run), run.trials, run.left_out, run.stopped, *run.licks.values(), *run.given.values(), sum(sum(c.values()) for c in run.kinds.values()))
        if now == self._counted:
            return
        self._counted = now
        self.table.setRowCount(len(run.kinds))
        for r, (name, counts) in enumerate(run.kinds.items()):
            shown = [counts["trials"], *(counts.get(w.lower() if w == "No lick" else f"lick {w[-1]}", 0) for w in OUTCOMES.values())]
            other = sum(n for how, n in counts.items() if how not in ("trials", "lick A", "lick B", "no lick"))
            for c, words in enumerate((name, *shown, other)):
                self.table.setItem(r, c, QtWidgets.QTableWidgetItem(str(words)))
        self.table.setVisible(bool(run.kinds))
        parts = [f"Licks: {' and '.join(f'{n} at {SPOUTS[p].lower()[:-1]}{SPOUTS[p][-1]}' for p, n in run.licks.items() if run.s['licks'][p]['counts'] != 'off') or 'not used'}",
                 ", ".join(f"{OUTPUTS[o]}: {n}" for o, n in run.given.items() if n) or "Nothing given yet"]
        if run.left_out:
            parts.append(f"Left out by chance, or too soon after the last: {run.left_out}")
        self.totals.setText("\n".join(parts) + (f"\nOver: {run.stopped}" if run.stopped else ""))
        self.file.setText(f"File: {run.path.name}" if run.path else "")
