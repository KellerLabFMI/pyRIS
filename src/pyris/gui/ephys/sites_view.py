"""DBS or transcranial stimulation by the headstage, on the page Stim: a list of electrodes and pairs, each with its own current and times, and
the pulses of all of them."""

from __future__ import annotations

import copy

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, plot_pen

from ...engine.ephys.electrical import FIELDS, SITES, in_words, program, site_defaults
from ...engine.ephys.settings import input_of
from ...engine.stim.rows import Row
from .. import tables, theme
from ..legend import ToggleLegend
from ..reset_view import ResetView
from ..stim_generator import ArmRow
from ..stim_trace import draw
from .fields import Fields, Item

HEAD = ("Electrode", "Back through", "Current", "Frequency", "Given")
GROUND = "Ground"


def _item(f) -> Item:
    return Item(f.key, f.name, "number" if f.decimals else "whole", f.lo, f.hi, f.suffix, f.decimals, tip=f.tip)


def _frequency(s: dict) -> str:
    n = int(s["pulses_per_burst"])
    return f"{s['inter_hz']:g} Hz" if n == 1 else f"{n} at {s['intra_hz']:g} Hz, {s['inter_hz']:g} per s"


class SitesView(QtWidgets.QWidget):
    """key: dbs or transcranial."""

    def __init__(self, engine, key: str):
        super().__init__()
        self.engine, self.stim, self.key = engine, engine.stim, key
        self._shown = self._refused = None
        lay = QtWidgets.QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        module = self.stim.modules[key]

        p = theme.Panel(module.name)
        lay.addWidget(p, 0, 0)
        p.body.addWidget(theme.label(module.about, wrap=True))
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, HEAD, read_only=True)
        self.table.setMinimumHeight(170)
        self.table.horizontalHeader().setStretchLastSection(True)
        for c, width in enumerate((76, 96, 76, 160, 90)):
            self.table.setColumnWidth(c, width)
        self.table.itemSelectionChanged.connect(self._chosen)
        p.body.addWidget(self.table, 1)
        self.add_btn, self.remove_btn = QtWidgets.QPushButton("Add electrode"), QtWidgets.QPushButton("Remove")
        self.add_btn.setToolTip(f"Up to {SITES} electrodes or pairs can be used at the same time")
        self.add_btn.clicked.connect(self._add)
        self.remove_btn.clicked.connect(self._remove)
        row = theme.side_by_side((self.add_btn, 0), (self.remove_btn, 0))
        row.addStretch(1)
        p.body.addLayout(row)
        self.arm = ArmRow(self.stim, self._do)
        p.body.addWidget(self.arm)

        self.form = theme.Panel("Chosen electrode")
        lay.addWidget(self.form, 0, 1)
        electrodes = [(c["input"], c["input"] if c["name"] == c["input"] else f"{c['name']} ({c['input']})") for c in engine.cfg["channels"]
                      if input_of(c)[0] == "amp"]
        self.where = Fields([
            Item("electrode", "Electrode", "choice", options=electrodes, tip="It gets the first phase as it is set"),
            Item("back", "Back through", "choice", options=[("", GROUND), *electrodes],
                 tip="Ground: unipolar. Another electrode: bipolar, it gets the same current the other way round. Both have to be at one headstage chip"),
            Item("first", "First phase", "choice", options=(("negative", "Negative (cathodic)"), ("positive", "Positive (anodic)"))),
            Item("start", "Starts", "choice", options=(("recording", "With the recording"), ("event", "At events (closed loop)")),
                 tip="At events: a rule of the closed loop starts all pulses that are set here, again and again. The rule has the delay")], 2)
        self.numbers = Fields([_item(f) for f in FIELDS], 3)
        for f in (self.where, self.numbers):
            f.changed.connect(self._changed)
            self.form.body.addWidget(f)
        self.words = theme.Status()
        self.form.body.addWidget(self.words)
        self.form.body.addStretch(1)

        self.shape = pg.PlotWidget()
        self.shape.setLabel("bottom", "Time in a pulse (µs)")
        self.shape.setLabel("left", "Current (µA)")
        self.legend = ToggleLegend(self.shape)
        self.plan = pg.PlotWidget()
        self.plan.setLabel("bottom", "Time from the start of the recording, or from the event (s)")
        for plot, zoom in ((self.shape, False), (self.plan, True)):
            plot.getPlotItem().getAxis("bottom").enableAutoSIPrefix(False)
            plot.getPlotItem().getAxis("left").enableAutoSIPrefix(False)
            plot.setMouseEnabled(x=zoom, y=False)
            plot.setMenuEnabled(False)
            plot.hideButtons()
        self._end = 1.0
        self.reset = ResetView(lambda: self.plan.setXRange(0, self._end, padding=0))
        self.reset.add(self.plan)
        self.plan.setToolTip("Turn the mouse wheel to look closer")
        self.plan.getPlotItem().getViewBox().sigXRangeChanged.connect(self._draw)
        self.plan_panel, self.shape_panel = theme.Panel("Pulses of all electrodes that are used"), theme.Panel("One pulse")
        self.plan_panel.body.addWidget(self.plan)
        self.shape_panel.body.addWidget(self.shape)
        lay.addWidget(self.plan_panel, 1, 0)
        lay.addWidget(self.shape_panel, 1, 1)
        lay.setColumnStretch(0, 6)
        lay.setColumnStretch(1, 5)
        lay.setRowStretch(1, 1)
        self.rows: list[Row] = []
        self.fill(0)
        self.update_state()

    # ------------------------------------------------------------------ the list
    def sites(self) -> list[dict]:
        return [{**site_defaults(self.key), **s} for s in self.stim.settings(self.key)["sites"]]

    @property
    def at(self) -> int:
        return self.table.currentRow()

    def _do(self, what, *args, **kw) -> bool:
        try:
            what(*args, **kw)
            self._refused = ""
        except Exception as error:
            self._refused = str(error)
        self._shown = None
        self.update_state()
        return not self._refused

    def _store(self, sites, choose: int) -> None:
        self._do(self.stim.change, self.key, sites=sites)
        QtCore.QTimer.singleShot(0, self, lambda: self.fill(choose))  # not while the input that has changed is still at it

    def _add(self) -> None:
        sites = self.sites()
        used = {s[k] for s in sites for k in ("electrode", "back")}
        combo = self.where.inputs["electrode"]
        free = next((combo.itemData(i) for i in range(combo.count()) if combo.itemData(i) not in used), "")
        new = {**(copy.deepcopy(sites[self.at]) if 0 <= self.at < len(sites) else site_defaults(self.key)), "electrode": free, "back": ""}
        self._store([*sites, new], len(sites))

    def _remove(self) -> None:
        sites = self.sites()
        del sites[self.at]
        self._store(sites, max(0, self.at - 1))

    def _changed(self, key, value) -> None:
        sites = self.sites()
        sites[self.at][key] = value
        self._store(sites, self.at)

    def fill(self, choose: int) -> None:
        sites = self.sites()
        self.table.blockSignals(True)
        self.table.setRowCount(len(sites))
        for r, s in enumerate(sites):
            for c, text in enumerate((s["electrode"], s["back"] or GROUND, f"{s['current_ua']:g} µA", _frequency(s), "")):
                self.table.setItem(r, c, QtWidgets.QTableWidgetItem(text))
        self.table.blockSignals(False)
        self.table.selectRow(min(choose, len(sites) - 1))
        self._shown = None
        self._chosen()
        self.update_state()

    def _chosen(self) -> None:
        sites = self.sites()
        some = 0 <= self.at < len(sites)
        for w in (self.where, self.numbers, self.shape_panel, self.words):
            w.setVisible(some)
        self.remove_btn.setEnabled(some and not self.stim.busy())
        self.shape.clear()
        if not some:
            return
        s = sites[self.at]
        self.where.show_values(s)
        self.numbers.show_values(s)
        self.numbers.cells["start_delay_s"].setEnabled(s["start"] == "recording")
        burst = int(s["pulses_per_burst"]) > 1
        self.numbers.cells["intra_hz"].setEnabled(burst)
        self.numbers.cells["inter_hz"].findChild(QtWidgets.QLabel).setText("Bursts per second" if burst else "Frequency")
        self.numbers.cells["train_off_s"].setEnabled(int(s["trains"]) > 1)
        self._say()
        try:
            p = program(self.key, s, self.stim.rate(), self.engine.cfg["stimulator"])
        except ValueError:
            return
        at = np.array([-p.phase, 0, p.phase, p.phase + p.gap, p.width, p.width + p.phase]) * 1e6 / p.rate
        for k, name in enumerate(filter(None, (p.electrode, p.back))):
            self.shape.plot(at, (-1) ** k * np.array([0, p.ua, 0, -p.ua, 0]), stepMode="center", pen=plot_pen(k), name=name)
        self.shape.enableAutoRange()

    def _say(self) -> None:
        """What the chosen site really gets, or why that is not possible."""
        sites = self.sites()
        if not 0 <= self.at < len(sites):
            return
        s = sites[self.at]
        try:
            words = in_words(program(self.key, s, self.stim.rate(), self.engine.cfg["stimulator"]), int(s["pulses_per_burst"]))
        except ValueError as error:
            self.words.set("error", str(error))
            return
        if s["start"] == "recording":
            self.words.set("", words)
            return
        rule, where = self.stim.rule_of(self.key, s), "(page Electrophysiology, Closed loop)"
        off = "" if rule is None else "The rule" if not rule["on"] else "The closed loop" if not self.engine.cfg["closed_loop"]["on"] else ""
        by = f"No rule starts it yet. Choose it as the output of a rule {where}." if rule is None else \
            f"The rule {rule['name']} starts it." + f" {off} is off now {where}." * bool(off)
        self.words.set("warning" if rule is None or off else "", f"{words}\n{by}")

    # ------------------------------------------------------------------ display
    def update_state(self) -> None:
        """Called again and again; draws only after a change."""
        s, given = self.stim, self._given()
        now = repr((s.uses(self.key), sorted(s.armed), s.busy(), self.engine.cfg["stim"], self.engine.cfg["stimulator"], s.rate(), given, self._refused,
                    self.engine.cfg["closed_loop"]))
        if now == self._shown:
            return
        self._shown = now
        busy = s.busy()
        self.form.setEnabled(not busy)
        self.add_btn.setEnabled(not busy and self.table.rowCount() < SITES)
        self.remove_btn.setEnabled(not busy and self.at >= 0)
        for r in range(self.table.rowCount()):
            count, planned, _ = given[r] if r < len(given) else (0, 0, False)
            self.table.item(r, len(HEAD) - 1).setText(f"{count:,} of {planned:,}" if planned else "")
        self.arm.refresh(self.key, self._refused or "")
        self._say()
        rows = self._pulses()
        if repr(rows) != repr(self.rows):
            self.rows = rows
            axis = self.plan.getAxis("left")
            axis.setWidth(110)
            axis.setTicks([[(-k - 0.6, r.name) for k, r in enumerate(rows)]])
            self._end = 1.02 * max([1.0, *(float(r.off[-1]) for r in rows)])
            if not self.reset.changed:  # a zoom stays while the pulses are edited
                self.reset.reset()
            self._draw()

    def _given(self) -> list:
        """Of the sites of this module, in the recording that runs or the last one."""
        s, first = self.stim, 0
        given = s.given()
        if self.key not in s.armed:
            return []
        for key in s.keys():
            count = len(s.settings(key)["sites"]) if key in s.armed else 0
            if key == self.key:
                return given[first:first + count]
            first += count
        return []

    def _pulses(self) -> list[Row]:
        s, out = self.stim, []
        for key in s.keys():
            if s.uses(key):
                for site in s.settings(key)["sites"]:
                    try:
                        p = program(key, site, s.rate(), self.engine.cfg["stimulator"])
                    except ValueError:
                        continue
                    on = p.onsets()
                    out.append(Row(f"{p.name}{', event' * p.at_events}", on / p.rate, (on + p.width) / p.rate, ((p.count, "biphasic", p.ua),)))
        return out

    def _draw(self, *_) -> None:
        first, last = self.plan.getPlotItem().getViewBox().viewRange()[0]
        draw(self.plan, self.rows, max(0.0, first), last)
