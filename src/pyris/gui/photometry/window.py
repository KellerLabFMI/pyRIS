"""The window of the fibre photometry with a point detector: that of the auxiliary recorder, with the lights and one trace for each."""

from __future__ import annotations

import pyqtgraph as pg
from PySide6 import QtWidgets

from labstyle import SIZE, plot_pen

from ...drivers import choices, devices
from ...engine import optics as om
from ...engine.photometry.demultiplex import corrected
from ...engine.photometry.settings import HIGHEST_V, least_ms
from ...engine.playback import divide_by_median
from .. import theme
from ..auxrec import window as auxrec
from ..borders import UP, Borders
from ..detach import seen
from ..settings_page import RESTART, _Field as F


def sections(cfg: dict) -> list[tuple]:
    lasers = [("", "None: its power is set by hand")] + [(d.id, d.words) for d in devices("laser").values()]
    lights = []
    for k, light in enumerate(cfg["lights"]):
        name = light["name"]
        for key, value in (("device", ""), ("com_port", ""), ("max_power_mw", 50.0), ("shutter_open_ms", 0.0), ("shutter_close_ms", 0.0)):
            light.setdefault(key, value)
        lights += [F(("lights", k, "output"), f"{name}: output to its modulation input"),
                   F(("lights", k, "channel"), f"{name}: channel of its recorded copy"),
                   F(("lights", k, "device"), f"{name}: laser whose power pyRIS sets", "choice", lasers),
                   F(("lights", k, "com_port"), f"{name}: COM port of this laser"),
                   F(("lights", k, "max_power_mw"), f"{name}: highest power", "float", lo=0, hi=500, decimals=1, suffix=" mW"),
                   F(("lights", k, "shutter_open_ms"), f"{name}: opening time of its shutter", "float", lo=0, hi=1000, suffix=" ms",
                     tip="Only if a shutter switches this light: from the edge of the output until the light is full"),
                   F(("lights", k, "shutter_close_ms"), f"{name}: closing time of its shutter", "float", lo=0, hi=1000, suffix=" ms",
                     tip="From the edge of the output until the light is gone")]
    *others, (name, keys, note, fields) = auxrec.sections(cfg)
    # both boards on one page: they can only be changed together from simulated to real
    board = name, (*keys, "modulation"), note, [
        *fields, F(("hardware", "modulation"), "Board of the lights", "choice", choices("modulation")),
        F(("modulation", "device"), "Board of the lights: name in NI MAX")]
    return [*others, board, ("Lights", ("lights", "modulation", "photometry"), RESTART, [
        F(("modulation", "high_v"), "Voltage while a light is on", "float", lo=0.1, hi=HIGHEST_V, suffix=" V"),
        F(("photometry", "detector"), "Channel of the detector"),
        F(("photometry", "settle_ms"), "Left out after each change of the light", "float", lo=0, hi=1000, suffix=" ms",
          tip="The time the detector needs until it shows the new light"),
        F(("photometry", "threshold_v"), "A light is on if its copy is above", "float", lo=0.01, hi=HIGHEST_V, suffix=" V"), *lights])]


class PhotometryWindow(auxrec.AuxRecWindow):
    def _sections(self) -> list[tuple]:
        return sections(self.cfg)

    # ------------------------------------------------------------------ parts of the window
    def _build_recording(self):
        self._build_lights()
        super()._build_recording()

    def _build_lights(self):
        g = self._group("Lights")
        p = self.cfg["photometry"]
        self.light_state = theme.Status("idle", "")
        g.body.addWidget(self.light_state)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.on_btn, self.off_btn = QtWidgets.QPushButton("Lights on"), QtWidgets.QPushButton("Lights off")
        self.on_btn.setToolTip("The lights go on in turn, also between recordings, until Lights off or Stop listening")
        self.off_btn.setToolTip("Both lights go off at once")
        self.on_btn.clicked.connect(self._lights_on)
        self.off_btn.clicked.connect(self._lights_off)
        for b in (self.on_btn, self.off_btn):
            b.setEnabled(False)
        row.addWidget(self.on_btn, 1)
        row.addWidget(self.off_btn, 1)
        g.body.addLayout(row)
        self.light_inputs = []
        cells = []
        try:
            least = least_ms(self.cfg, float(self.cfg["analog_in"]["sample_rate_hz"]))
        except ValueError:  # a shutter that is not measured: the engine says so and refuses the lights
            least = {"on_ms": 0.1, "gap_ms": 0.1}
        for key, words, tip in (("on_ms", "Each light on", "Longer is less noisy, but the lights take turns more slowly"),
                                ("gap_ms", "Dark after each", "No light is on for so long, so that the detector does not mix two lights")):
            box = QtWidgets.QDoubleSpinBox()
            box.setToolTip(tip)
            box.setRange(least[key], 1000)
            box.setSuffix(" ms")
            box.setValue(float(p[key]))
            box.valueChanged.connect(lambda v, key=key: self._timing(key, v))
            setattr(self, key, box)
            self.light_inputs.append(box)
            cells.append(theme.form_field(words, box))
        g.body.addLayout(theme.side_by_side(*cells))
        self.round_label = theme.label("", wrap=True)
        g.body.addWidget(self.round_label)
        self.powers, cells, by_hand = {}, [], []
        for light in self.engine.lights.entries():
            name, limit = light["name"], self.engine.lights.limit(light["name"])
            if limit is None:
                by_hand.append(name)
                continue
            box = self.powers[name] = QtWidgets.QDoubleSpinBox()
            box.setToolTip("Power of this light while it is on. pyRIS sets it at the laser")
            box.setRange(0, limit)
            box.setSuffix(" mW")
            box.setValue(float(p["power_mw"].get(name) or 0))
            box.valueChanged.connect(lambda v, name=name: p["power_mw"].update({name: v}))
            self.light_inputs.append(box)
            cells.append(theme.form_field(f"Power {name}", box))
        if cells:
            g.body.addLayout(theme.side_by_side(*cells))
        if by_hand:
            g.body.addWidget(theme.label(f"Power set by hand: {', '.join(by_hand)}", wrap=True))
        self._show_round()

    def _build_signals(self):
        both = Borders(UP, "rows")
        signals = super()._build_signals()
        g = theme.Panel("Photometry")
        self.trace_graphs = pg.GraphicsLayoutWidget()
        lights = self.engine.lights.entries()
        self.control = next((k for k, light in enumerate(lights) if light["control"]), None)
        pens = [pg.mkPen(om.wavelength_color(light["wavelength_nm"]), width=plot_pen(0).widthF()) if light["wavelength_nm"] else plot_pen(k)
                for k, light in enumerate(lights)]
        self.traces = []  # (plot, line, light, is it ΔF/F)
        shown = [(k, False) for k in range(len(lights))] + [(k, True) for k in range(len(lights)) if k != self.control]
        for row, (k, dff) in enumerate(shown):
            words = f"{lights[k]['name']}, volts without the dark value" + (" (control)" if k == self.control else "")
            if dff:
                words = f"{lights[k]['name']}, ΔF/F (baseline 1)" + (
                    "" if self.control is None else f", corrected with {lights[self.control]['name']}")
            self.trace_graphs.addLabel(words, row=2 * row, col=0, justify="left")
            plot = self.trace_graphs.addPlot(row=2 * row + 1, col=0)
            plot.setMouseEnabled(x=False, y=False)
            plot.setMenuEnabled(False)
            plot.hideButtons()
            plot.getAxis("left").setWidth(48)
            plot.getAxis("left").setStyle(maxTickLevel=0)
            if row < len(shown) - 1:
                plot.hideAxis("bottom")
            else:
                plot.setLabel("bottom", "Time (s)")
            self.traces.append((plot, plot.plot(pen=pens[k]), k, dff))
        g.body.addWidget(self.trace_graphs, 1)
        both.add(g, share=2)
        both.add(signals, share=3)
        return both

    # ------------------------------------------------------------------ what the user does
    def _timing(self, key, value):
        self.cfg["photometry"][key] = value
        self._show_round()

    def _show_round(self):
        p, n = self.cfg["photometry"], len(self.cfg["lights"])
        ms = n * (float(p["on_ms"]) + float(p["gap_ms"]))
        self.round_label.setText(f"One round takes {ms:g} ms: {1000 / ms:.1f} values per second for each light")

    def _lights_on(self):
        if not self.engine.lights.ready:
            self.engine.connect()
            return
        try:
            self.engine.lights_on()
        except Exception as error:
            self._problem(error)

    def _lights_off(self):
        try:
            self.engine.lights_off()
        except Exception as error:
            self._problem(error)

    # ------------------------------------------------------------------ display
    def _tick(self):
        super()._tick()
        e = self.engine
        lights, listening = e.lights, e.state in ("live", "recording")
        self.on_btn.setText("Lights on" if lights.ready or e.starting else "Connect the lights")
        self.on_btn.setEnabled(not lights.is_on and not e.starting and (listening or not lights.ready))
        self.off_btn.setEnabled(lights.is_on)
        for w in self.light_inputs:
            w.setEnabled(not lights.is_on)
        if e.starting:
            state = "busy", "Connecting"
        elif not lights.ready:
            state = "error", f"Lights cannot be used: {lights.error}"
        elif lights.is_on:
            state = ("warning", "On. The detector is at the end of its range") if e.clipped() else ("active", "On, in turn")
        else:
            state = "idle", "All off" if listening else "All off. Listen first"
        if state != getattr(self, "_light_words", None):
            self._light_words = state
            self.light_state.set(*state)

    def _draw(self, busy):
        super()._draw(busy)
        if not busy or not seen(self.record_page):
            return
        traces = self.engine.traces(self.seconds.value())
        for plot, line, k, dff in self.traces:
            t, v = traces[k]
            if dff:
                v = divide_by_median(v) if self.control is None else corrected(t, v, *traces[self.control])
            line.setData(t, v, connect="finite")
            if len(v) and v[0] == v[0]:
                self._fit(plot, float(v.min()), float(v.max()), 0.02)
