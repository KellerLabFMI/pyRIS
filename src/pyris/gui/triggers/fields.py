"""The panel "Starts with": what starts the pulses of a module, or a behaviour event."""

from __future__ import annotations

import time

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.triggers.script import TEMPLATE, look_at, names_in_script
from ...engine.triggers.live import hub
from ...engine.triggers.settings import BETWEEN, FIELDS, HERE, LIMITS, LINK, RECORDING, SCRIPT, STARTS, TRACE, highest_level, needs
from .. import theme
from ..detach import seen
from ..stim_generator import number_box

SOURCES = {HERE: "This computer", LINK: "Another computer"}
SHOWN_S, DRAWN_S = 5.0, 0.2
COLUMNS = 4
INFO = "The start of the recording is exact: the board starts itself.\nEverything else is found by pyRIS in the traces of the auxiliary recorder, a few ms after it happened, and in the newest values of imaging, "\
       "electrophysiology, behaviour camera and virtual reality, which come later. How late is measured and shown.\nRunning onset, visual onset and mismatch need the inputs that this setup names for them.\n" \
       "Make my own: a short Python script that decides with all recorded data."


class TraceView(pg.PlotWidget):
    """The last seconds of the chosen trace, with the level."""

    def __init__(self):
        super().__init__()
        self.setMouseEnabled(x=False, y=False)
        self.setMenuEnabled(False)
        self.hideButtons()
        self.setFixedHeight(110)
        self.setMinimumWidth(260)
        self.getAxis("bottom").setStyle(showValues=False)
        self.getAxis("left").setWidth(44)
        self._unit = "V"
        self.setLabel("left", "V")
        self.line = theme.add_trace(self, theme.signal_pen(0))
        self.levels = [pg.InfiniteLine(angle=0, pen=pg.mkPen(theme.COLOR["accent"], width=1.5)) for _ in range(2)]
        for w in self.levels:
            self.addItem(w)

    def show_trace(self, t, v, levels, unit: str = "V") -> None:
        if unit != self._unit:
            self._unit = unit
            self.setLabel("left", unit)
        self.line.setData(t, v)
        for k, w in enumerate(self.levels):
            w.setVisible(k < len(levels))
            if k < len(levels):
                w.setValue(levels[k])
        have = [*levels, *((float(np.nanmin(v)), float(np.nanmax(v))) if np.isfinite(v).any() else ())]
        self.setXRange(-SHOWN_S, 0, padding=0)
        self.setYRange(min(have), max(have) if max(have) > min(have) else min(have) + 1, padding=0.1)


class TriggerFields(theme.Panel):
    """put(**values) keeps new settings and may refuse them. stim: AuxStim of this program, which knows what can give a trigger; one without it offers no trigger."""
    changed = QtCore.Signal()

    def __init__(self, engine, put, stim, title: str = "Starts with", starts: dict = STARTS):
        """starts: the choices with their words. If the first one is not the start of the recording but fixed times in it, its limits count as well."""
        super().__init__(title)
        self._timed = starts[RECORDING] != STARTS[RECORDING]
        self.engine, self.put, self.stim, self.traces = engine, put, stim, stim.traces
        self.t: dict = {}
        self.name = ""  # of what it starts, for the window of the script
        self.window_of_script = None
        self._shown, self._names, self._drawn = None, None, 0.0
        self.grid = QtWidgets.QGridLayout()
        self.grid.setSpacing(SIZE["gap"])
        for c in range(COLUMNS):
            self.grid.setColumnStretch(c, 1)
        self.starts, self.source, self.channel = QtWidgets.QComboBox(), QtWidgets.QComboBox(), theme.ShortCombo(14)  # the names of some sources are long
        self.starts.setToolTip("When it is given: at a fixed time, or whenever a trace or your script says so")
        self.source.setToolTip("The program whose traces can start it")
        for box, items in ((self.starts, starts), (self.source, SOURCES)):
            for value, words in items.items():
                box.addItem(words + ("…" if value == SCRIPT else ""), value)
        self.starts.activated.connect(lambda _: self._start_chosen())
        self.source.activated.connect(lambda _: self._put(source=self.source.currentData()))
        self.channel.activated.connect(lambda _: self._put(channel=self.channel.currentData()))
        self.channel.help = "Any trace of the auxiliary recorder (Channels page), or a value of another source: imaging, electrophysiology, behaviour camera, VR"
        self.boxes, self.form = {}, {"starts": theme.form_field("What starts it", self.starts), "source": theme.form_field("Traces of", self.source),
                                     "channel": theme.form_field("Trace", self.channel)}
        for f in (*FIELDS, *LIMITS):
            if f.choices:
                box = QtWidgets.QComboBox()
                for value, words in f.choices.items():
                    box.addItem(words, value)
                box.activated.connect(lambda _, b=box, k=f.key: self._put(**{k: b.currentData()}))
            else:
                box = number_box(f)
                box.valueChanged.connect(lambda v, k=f.key: self._put(**{k: v}))
            box.setToolTip(f.tip)
            self.boxes[f.key], self.form[f.key] = box, theme.form_field(f.name, box)
        self.script_words = theme.Status()
        self.edit_btn = QtWidgets.QPushButton("Open script…")
        self.edit_btn.setToolTip("Write or load the script, see all data that it can use, and try it")
        self.edit_btn.clicked.connect(self.open_script)
        self.script_row = QtWidgets.QWidget()
        row = theme.side_by_side((self.script_words, 1), (self.edit_btn, 0))
        row.setContentsMargins(0, 0, 0, 0)
        self.script_row.setLayout(row)
        self.plot = TraceView()
        self.why = theme.label("", wrap=True)
        left = QtWidgets.QVBoxLayout()
        left.setSpacing(SIZE["gap"])
        left.addLayout(self.grid)
        left.addWidget(self.script_row)
        left.addWidget(self.why)
        left.addStretch(1)
        both = QtWidgets.QHBoxLayout()
        both.setSpacing(SIZE["gap"])
        both.addLayout(left, 3)
        both.addWidget(self.plot, 1)
        both.addWidget(theme.info_sign(INFO), 0, QtCore.Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(both)

    # ------------------------------------------------------------------ settings
    def _put(self, **values) -> None:
        self.put(**values)
        self.changed.emit()

    def _start_chosen(self) -> None:
        starts = self.starts.currentData()
        values = {"starts": starts}
        if starts == SCRIPT and not self.t["script"].strip():
            values["script"] = TEMPLATE.format(trace=self._first())
        self._put(**values)
        if starts == SCRIPT and self.t["starts"] == SCRIPT:
            self.open_script()

    def _first(self) -> str:
        """A trace for the example: not the start signal."""
        start = (self.engine.cfg.get("trigger") or {}).get("channel")
        names = {name: trace for name, trace in names_in_script([c["name"] for c in self.traces(HERE)]).items()}
        return next((name for name, trace in names.items() if trace != start), next(iter(names), "Running"))

    def _does_not_come(self) -> str:
        """Why the chosen value cannot give a trigger now."""
        found = hub.of(self.t["channel"]) if self.t["starts"] == TRACE else None
        return f"The computer {found[0].place} does not answer: no trigger comes from this value now." if found is not None and not found[0].there else ""

    def open_script(self) -> None:
        from .script_window import ScriptWindow  # only for those who write one
        if self.window_of_script is None:
            self.window_of_script = ScriptWindow(self)
        self.window_of_script.load()
        self.window_of_script.show()
        self.window_of_script.raise_()
        self.window_of_script.activateWindow()

    def show_trigger(self, t: dict, name: str, free: bool, only_recording: str = "", own_start: bool = False) -> None:
        """only_recording: why there is no choice. own_start: another field says what starts it; only the trace or the script is asked for here."""
        if self.window_of_script is not None and self.window_of_script.isVisible() and name != self.name:
            self.window_of_script.close()  # it was for something else
        self.t, self.name = t, name
        shown = {"starts", *needs(t), *((f.key for f in LIMITS) if self._timed else ())}
        if own_start:
            shown &= {"channel", *(f.key for f in FIELDS if t["starts"] == TRACE)}
        if t["starts"] in (TRACE, SCRIPT) and any(not c.get("group") for c in self.traces(LINK)):
            shown.add("source")
        if only_recording:
            shown = {"starts"}
        self._arrange(shown)
        self.setVisible(not own_start or t["starts"] in (TRACE, SCRIPT))
        why = only_recording or self._does_not_come()
        self.why.setText(why)
        self.why.setVisible(bool(why))
        all_of_them = [(c["name"], c.get("group", ""), c.get("description", "")) for c in self.traces(t["source"])]
        names = [n for n, _, _ in all_of_them]
        if t["channel"] and t["channel"] not in names:
            all_of_them.append((t["channel"], "", ""))
        if all_of_them != self._names:
            self._names = all_of_them
            self.channel.clear()
            self.channel.addItem("Choose a trace", "")
            last = ""
            for n, group, about in all_of_them:
                if group != last:  # one source after the other
                    self.channel.insertSeparator(self.channel.count())
                    last = group
                self.channel.addItem(n, n)
                self.channel.setItemData(self.channel.count() - 1, about, QtCore.Qt.ItemDataRole.ToolTipRole)
        for key in ("level_v", "to_v"):
            box, most = self.boxes[key], highest_level(t["unit"])
            box.blockSignals(True)
            box.setRange(-most, most)
            box.setSuffix(f" {t['unit']}" if t["unit"] else "")
            box.blockSignals(False)
        self.form["gap_s"].layout().itemAt(0).widget().setText("One every" if t["starts"] == RECORDING else "At least between two")
        self.form["after_s"].layout().itemAt(0).widget().setText("First one after" if t["starts"] == RECORDING else "Not before")
        self.form["level_v"].layout().itemAt(0).widget().setText("Between" if t["goes"] == BETWEEN else "Level")
        for key, box in (("starts", self.starts), ("source", self.source), ("channel", self.channel), *self.boxes.items()):
            box.blockSignals(True)
            if isinstance(box, QtWidgets.QComboBox):
                box.setCurrentIndex(box.findData(RECORDING if key == "starts" and only_recording else t[key]))
            else:
                box.setValue(int(t[key]) if isinstance(box, QtWidgets.QSpinBox) else float(t[key]))
            box.blockSignals(False)
            box.setEnabled(free and not only_recording)
        script = t["starts"] == SCRIPT and not only_recording
        self.script_row.setVisible(script)
        if script:
            look = look_at(t["script"], tuple(names))
            self.script_words.set("error" if look.problems else "ok", " ".join(look.problems) or f"Uses {', '.join(look.uses) or 'none of the data'}")
        self.edit_btn.setText("Open script…" if free else "Show script…")
        self.plot.setVisible(t["starts"] == TRACE and not only_recording)
        self.look(at_once=True)

    def _arrange(self, shown: set) -> None:
        """Only what counts, without gaps."""
        keys = [k for k in self.form if k in shown]
        if keys != self._shown:
            self._shown = keys
            for w in self.form.values():
                self.grid.removeWidget(w)
                w.hide()
            for n, k in enumerate(keys):
                self.grid.addWidget(self.form[k], n // COLUMNS, n % COLUMNS)
                self.form[k].show()

    # ------------------------------------------------------------------ display
    def look(self, at_once: bool = False) -> None:
        """Called again and again: the trace goes on."""
        if self.plot.isHidden() or not at_once and (time.monotonic() - self._drawn < DRAWN_S or not seen(self)):
            return
        self._drawn = time.monotonic()
        t, v = np.zeros(0), np.zeros((0, 1))
        if self.t["channel"]:
            t, v = self.stim.latest([self.t["channel"]], SHOWN_S, self.t["source"])
        levels = [float(self.t["level_v"]), *([float(self.t["to_v"])] if self.t["goes"] == BETWEEN else [])]
        self.plot.show_trace(t, v[:, 0], levels, self.t["unit"])
