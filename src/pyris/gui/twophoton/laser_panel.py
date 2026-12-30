"""Light: laser power, shutter, PMTs, and the opto laser. Every value is the one that the device has: what is refused goes
back to it, with the reason under the controls.

What is chosen before an experiment stands in the settings (system_settings.py): `before` with the wavelength, and `single` with one button for each PMT."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE
from labstyle.widgets import SliderWithBox

from ...drivers import named
from ...engine.twophoton.devices import shutter_words
from ...engine.twophoton.settings import pmt_name
from .. import theme

DISPERSION_TIP = "Makes the pulses short again at the sample. Set it for the brightest image at the same laser power"


def show_value(slider: SliderWithBox, value: float) -> None:
    """Without telling the device."""
    slider.blockSignals(True)
    slider._box.setValue(value)
    slider.blockSignals(False)


def in_use(slider: SliderWithBox) -> bool:
    return slider._slider.isSliderDown() or slider._box.hasFocus()


def pmts_say(names: list[str], on: list[bool]) -> str:
    """For one button: PMT 1 and 2 on. Which one is on, if they differ. on: empty while they are not connected."""
    first = names[0].rpartition(" ")[0]
    short = [names[0], *(n.removeprefix(f"{first} ") if first else n for n in names[1:])]
    all_ = short[0] if len(short) == 1 else f"{', '.join(short[:-1])} and {short[-1]}"
    if len(set(on)) > 1:
        return ", ".join(f"{n} {'on' if x else 'off'}" for n, x in zip(names, on))
    return f"{all_} {'on' if on[0] else 'off'}" if on else f"{all_}: not connected"


class LaserPanel(theme.Panel):
    changed = QtCore.Signal()  # the plan of the scan is another one

    def __init__(self, engine):
        super().__init__("Light")
        self.engine = engine
        cfg = engine.cfg
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])

        # ---- power
        self.power_words = theme.ElidedLabel("Power at the sample")
        self.power = SliderWithBox(0, float(cfg["power"]["max_percent"]), 0, 0.5, "%")
        self.power.setToolTip("Power of the imaging laser, at once also during a recording. More than the limit in Settings is refused")
        self.power.value_changed.connect(self._power)

        # ---- imaging laser
        self.nm = QtWidgets.QSpinBox()
        self.nm.setSuffix(" nm")
        self.nm.setToolTip("Wavelength of the imaging laser. A new one takes the laser some seconds")
        self.nm.setKeyboardTracking(False)
        self.nm.setRange(100, 3000)
        self.nm.setAccessibleName("Wavelength")
        self.nm.editingFinished.connect(self._wavelength)
        self.shutter = self._toggle("Shutter", "The shutter of the laser itself. The one of the microscope opens and closes "
                                    "with Live and Record.", self.engine.set_laser_shutter, theme.LitButton())
        self.laser_state = theme.StateDot("idle", "Not connected")
        real = named(cfg, "imaging_laser")  # also when it is simulated
        self.typed = real.typed
        if self.typed:
            theme.word_at_lowest(self.nm, "Not entered")
        self.scan_shutter = None  # of a laser that is run by hand only this one matters here
        if not real.talks and not real.has_shutter(cfg["imaging_laser"]) and cfg["scanner"]["shutter_line"]:
            self.scan_shutter = theme.StateDot("idle", "Shutter not known")
            self.scan_shutter.setToolTip("The shutter of the microscope. pyRIS opens it with Live and Record, and closes it with Stop. The laser itself is run by hand")
        wavelength = theme.form_field("Laser wavelength" if self.typed else cfg["imaging_laser"]["name"], self.nm)
        self.before, self.single = QtWidgets.QWidget(), QtWidgets.QWidget()  # for the settings
        theme.set_aside(self, self.before, self.single)
        before = QtWidgets.QVBoxLayout(self.before)
        before.setContentsMargins(0, 0, 0, 0)
        before.setSpacing(SIZE["gap"])
        before.addLayout(theme.side_by_side((wavelength, 1), (QtWidgets.QWidget(), 1)))
        if self.typed:
            before.addWidget(theme.label("The wavelength is typed, because pyRIS is not connected to the laser. It is written into every file."))
        if self.scan_shutter is None:
            self.shutter.setFixedWidth(150)
            v.addLayout(theme.side_by_side((self.shutter, 0), (self.laser_state, 1)))
        else:
            v.addWidget(self.scan_shutter)
            for w in (self.shutter, self.laser_state):
                w.setParent(self)
                w.hide()
        v.addWidget(theme.form_field(self.power_words, self.power))

        # ---- the depth of the focus, for the energy of a pulse there
        self.surface = None
        if cfg["imaging_laser"].get("pulse_mhz") and cfg["imaging_laser"].get("attenuation_um"):
            self.surface = QtWidgets.QPushButton("Surface is here")
            self.surface.setToolTip("Click while the surface of the brain is in focus. pyRIS then knows how deep the focus is, and estimates the energy of a pulse there")
            self.surface.clicked.connect(lambda: self._try(self.engine.set_surface))
            self.surface.setFixedWidth(150)
            self.deep = theme.ElidedLabel()
            v.addLayout(theme.side_by_side((self.surface, 0), (self.deep, 1)))

        # ---- a second laser that takes turns with it
        self.second = None
        if cfg["second_laser"]["present"]:
            d = cfg["second_laser"]
            self.turns = QtWidgets.QCheckBox("Two lasers in turn")
            self.turns.setChecked(int(cfg["acquisition"]["lasers"]) == 2)
            self.turns.setToolTip(f"One frame with the {cfg['imaging_laser']['name']}, the next one with {d['name']}, and so on: each has half of the frames. "
                                  "Off: the second laser stays dark")
            self.turns.clicked.connect(self._turns)
            self.second_words = theme.ElidedLabel(d["name"])
            self.second = SliderWithBox(0, 100, 0, 0.5, "%")
            self.second.setToolTip("Power of the second laser. More than its limit in Settings is refused")
            self.second.value_changed.connect(self._second)
            field = theme.form_field(self.second_words, self.second)
            self.turns.setFixedWidth(150)
            v.addLayout(theme.side_by_side((self.turns, 0), (field, 1)))

        # ---- its dispersion compensation
        self.dispersion = None
        if cfg["imaging_laser"]["dispersion"]:
            self.dispersion = QtWidgets.QDoubleSpinBox()
            self.dispersion.setKeyboardTracking(False)
            self.dispersion.setToolTip(DISPERSION_TIP)
            self.dispersion.setAccessibleName("Dispersion compensation")
            self.dispersion.editingFinished.connect(self._dispersion)
            self.by_curve = QtWidgets.QCheckBox("By the laser's own curve")
            self.by_curve.setToolTip("The laser sets it by itself for each wavelength, from the curve that was made in its maker's program")
            self.by_curve.clicked.connect(lambda on: self._try(lambda: self.engine.set_dispersion(None if on else self.dispersion.value())))
            field = theme.form_field("Dispersion compensation", self.dispersion)
            before.addLayout(theme.side_by_side((field, 1), (self.by_curve, 1)))

        # ---- PMTs
        self.pmts = []  # of each: the button that switches it alone, in the settings, and its gain
        self.all_pmts = None  # one button for all of them
        single = QtWidgets.QHBoxLayout(self.single)
        single.setContentsMargins(0, 0, 0, 0)
        single.setSpacing(SIZE["gap"])
        if not engine.pmts_by_hand:
            self.all_pmts = self._toggle("PMTs off", "Switches all PMTs on whose channels are saved. Pressed again, all of them go off", self._all_pmts, theme.LitButton())
            v.addWidget(self.all_pmts)
        if engine.pmts_by_hand:
            words = theme.ElidedLabel()
            words.setText("Detectors: switched and set by hand", detail="pyRIS cannot see whether they are on. Switch them off by hand before the room light goes on")
            v.addWidget(words)
        for k in range(len(cfg["detectors"])) if not engine.pmts_by_hand else ():
            on = self._toggle(pmt_name(cfg, k), "Switches only this one on or off", lambda x, k=k: self.engine.set_pmt(k, x), theme.LitButton())
            gain = SliderWithBox(0, float(cfg["detector"]["max_percent"]), 0, 1.0, "%")
            gain.setToolTip("Gain: control voltage in % of its highest value")
            gain.value_changed.connect(lambda x, k=k: self._try(lambda: self.engine.set_gain(k, x)))
            v.addWidget(theme.form_field(f"Gain {pmt_name(cfg, k)}", gain))
            single.addWidget(on)
            self.pmts.append((on, gain))

        # ---- opto laser
        self.opto = None
        if engine.has_opto and not engine.same_beam:  # the imaging laser itself needs no switch of its own
            nm = float(cfg["laser"].get("wavelength_nm") or 0)
            self.opto = self._toggle("Opto laser", "Emission of the optogenetic laser. Light comes only with the pulses of the Stimulation page; a recording "
                                     "with pulses switches it on by itself. Off after Stop and when pyRIS closes", lambda on: self.engine.set_opto(on, self.opto_mw.value()),
                                     theme.LitButton())
            self.opto.setFixedWidth(150)
            self.opto_mw = QtWidgets.QDoubleSpinBox()
            self.opto_mw.setRange(0, float(cfg["laser"]["max_power_mw"]))
            self.opto_mw.setSuffix(" mW")
            self.opto_mw.setToolTip("Power of the optogenetic laser during a pulse")
            self.opto_mw.setKeyboardTracking(False)
            self.opto_mw.valueChanged.connect(self._opto_power)
            self.opto_state = theme.ElidedLabel()
            self.opto_name = f"{cfg['laser']['name']}" + (f", {nm:g} nm" if nm else "")
            v.addLayout(theme.side_by_side((self.opto, 0), (self.opto_mw, 1), (self.opto_state, 2)))
        self.status = theme.Status()
        self.status.hide()
        v.addWidget(self.status)
        self._hide = QtCore.QTimer(self, singleShot=True)
        self._hide.timeout.connect(self.status.hide)

    def _toggle(self, words, tip, do, button=None):
        b = button or QtWidgets.QPushButton()
        b.setText(words)
        b.setCheckable(True)
        b.setIcon(theme.own_icon("power"))
        b.setToolTip(tip)
        b.clicked.connect(lambda on: self._try(lambda: do(on)))
        return b

    def _try(self, do):
        try:
            do()
            self.status.hide()
        except Exception as error:
            self.status.set("error", str(error))
            self.status.show()
            self._hide.start(10000)

    def _all_pmts(self, _on: bool) -> None:
        """What the detectors say decides, not the button: while one of them is on, a press switches off."""
        on = [bool(x) for x in self.engine.links["detector"].state["on"]]
        saved = [k for k, c in enumerate(self.engine.channels) if c in self.engine.saved_channels] or range(len(on))
        for k in [k for k, x in enumerate(on) if x] if any(on) else saved:
            self.engine.set_pmt(k, not on[k])

    def _wavelength(self):
        if self.typed and self.nm.value() == self.nm.minimum():
            return
        if self.nm.value() != round(self.engine.wavelength_nm):
            self._try(lambda: self.engine.set_wavelength(float(self.nm.value())))

    def _dispersion(self):
        now = (self.engine.links["imaging_laser"].state.get("dispersion") or {}).get("value")
        if now is not None and self.dispersion.value() != round(now, self.dispersion.decimals()):
            self._try(lambda: self.engine.set_dispersion(self.dispersion.value()))

    def _show_dispersion(self, laser):
        d = laser.state.get("dispersion") if laser.connected else None
        free = d is not None and self.engine.state != "recording"
        self.dispersion.setEnabled(free)
        self.by_curve.setVisible(d is not None and d["can_follow"])
        self.by_curve.setEnabled(free)
        if d is None:
            self.dispersion.setToolTip("This laser has none that pyRIS can set" if laser.connected else DISPERSION_TIP)
            return
        self.by_curve.setChecked(d["curve"] is not None)
        if not self.dispersion.hasFocus():
            self.dispersion.blockSignals(True)
            self.dispersion.setDecimals(1 if d["unit"] == "%" else 0)
            self.dispersion.setSingleStep(0.5 if d["unit"] == "%" else 100)
            self.dispersion.setSuffix(f" {d['unit']}")
            self.dispersion.setRange(min(d["lo"], d["value"]), max(d["hi"], d["value"]))
            self.dispersion.setValue(d["value"])
            self.dispersion.blockSignals(False)
            self.dispersion.setToolTip(f"{d['lo']:g} to {d['hi']:g} {d['unit']} at this wavelength. Set it for the brightest image at the same laser power"
                                       + ("" if d["can_follow"] else ". When the wavelength changes, the laser goes to the value of its own table"))

    def _power(self, percent):
        self._try(lambda: self.engine.set_power(percent))
        if not self.status.isHidden():
            show_value(self.power, self.engine.links["power"].state.get("percent", 0.0))

    def _second(self, percent):
        self._try(lambda: self.engine.set_second_power(percent))
        if not self.status.isHidden():
            show_value(self.second, self.engine.links["power"].state.get("second", 0.0))

    def _turns(self, on):
        self._try(lambda: self.engine.set_lasers(2 if on else 1))
        self.turns.setChecked(int(self.engine.cfg["acquisition"]["lasers"]) == 2)
        self.changed.emit()

    def _opto_power(self, mw):
        if self.opto.isChecked():
            self._try(lambda: self.engine.set_opto(True, mw))

    def update_state(self):
        """What the devices say now."""
        links = self.engine.links
        laser, power, pmt = (links[k] for k in ("imaging_laser", "power", "detector"))
        s = laser.state
        for w in (self.nm, self.shutter):
            w.setEnabled(laser.connected)
        if self.scan_shutter is not None:
            is_open = self.engine.shutter_open
            self.scan_shutter.set_status(*(("idle", "Shutter not known") if is_open is None else ("active", "Shutter open") if is_open else ("idle", "Shutter closed")))
        if laser.connected:
            lo, hi = self.engine.nm_range
            lo = int(lo) - self.typed  # the lowest one stands for "Not entered"
            if (self.nm.minimum(), self.nm.maximum()) != (lo, int(hi)):
                self.nm.setRange(lo, int(hi))
                self.nm.setToolTip("Type the wavelength that is set at the laser, again after each change: pyRIS cannot ask it. It is written into the files"
                                   if self.typed else f"{lo:g} to {hi:g} nm")
            self.nm.setEnabled(self.engine.state != "recording")
            if not self.nm.hasFocus():
                self.nm.blockSignals(True)
                self.nm.setValue(round(s.get("wavelength_nm") or 0))
                self.nm.blockSignals(False)
            self.shutter.set_lit(bool(s.get("shutter")))
            self.shutter.setChecked(bool(s.get("shutter")))
            self.shutter.setText(f"Shutter {shutter_words(s)}")
            self.shutter.setEnabled(s.get("shutter", False) is not None)
            watts = f", {s['output_w']:.2f} W" if s.get("output_w") is not None else ""
            self._dot("ok" if s.get("ready") else "warning", f"{s.get('text') or 'Ready'}{watts}")
        else:
            self._dot("error" if laser.answered else "busy", "Not connected" if laser.answered else "Connecting")
        if self.dispersion is not None:
            self._show_dispersion(laser)
        percent = float(power.state.get("percent", 0.0))
        self.power.setEnabled(power.connected)
        if not in_use(self.power):
            show_value(self.power, percent)
        mw, nj = self.engine.power_mw(percent), self.engine.pulse_nj(percent)
        dark = power.driver.still_dark() if power.connected else ""
        self.power_words.setText("Laser power" + (", still dark" if dark else "") + (", mW at the sample not measured" if mw is None else f", {mw:.1f} mW at the sample" if nj is None else
                                                  f", {mw:.1f} mW, {nj:.3g} nJ per pulse"), detail=dark if dark or nj is None else "At the surface of the sample")
        if self.surface is not None:
            deep, there = self.engine.depth_um, self.engine.focus_nj(percent)
            self.deep.setText("Depth not known" if deep is None else f"{deep:.0f} µm deep" + (f", about {there:.2g} nJ at the focus" if there is not None else ""))
        if self.second is not None:
            d, now = self.engine.cfg["second_laser"], float(power.state.get("second", 0.0))
            self.turns.setEnabled(self.engine.state != "recording")
            self.second.setEnabled(power.connected)
            if not in_use(self.second):
                show_value(self.second, now)
            mw = self.engine.second_mw(now)
            self.second_words.setText(d["name"] + (f", {float(d['nm']):g} nm" if d["nm"] else "")
                                      + (f", {mw:.1f} mW at the sample" if mw is not None else ", mW at the sample not measured"))
        if self.all_pmts is not None:
            on = [bool(x) for x in pmt.state["on"]] if pmt.connected else []
            self.all_pmts.setEnabled(pmt.connected)
            self.all_pmts.set_lit(any(on))
            self.all_pmts.setChecked(any(on))
            self.all_pmts.setText(pmts_say([d["name"] for d in self.engine.cfg["detectors"]], on))
        for k, (on, gain) in enumerate(self.pmts):
            for w in (on, gain):
                w.setEnabled(pmt.connected)
            is_on = pmt.connected and bool(pmt.state["on"][k])
            on.set_lit(is_on)
            on.setChecked(is_on)
            on.setText(pmt_name(self.engine.cfg, k) + ((" on" if is_on else " off") if pmt.connected else ""))
            if pmt.connected:
                if not in_use(gain):
                    show_value(gain, pmt.state["gain"][k])
        if self.opto is not None and self.engine.has_opto:
            link = links["laser"]
            for w in (self.opto, self.opto_mw):
                w.setEnabled(link.connected)
            on = bool(link.state.get("emission"))
            self.opto.set_lit(link.connected and on)
            self.opto.setChecked(on)
            self.opto.setText("Opto on" if on else "Opto off")
            if on and not self.opto_mw.hasFocus():  # a recording with pulses sets it, too
                self.opto_mw.blockSignals(True)
                self.opto_mw.setValue(float(link.state.get("power_mw") or 0))
                self.opto_mw.blockSignals(False)
            self.opto_state.setText(self.opto_name if link.connected else "Not connected")

    def _dot(self, kind, words):
        if (kind, words) != getattr(self, "_shown", None):
            self._shown = (kind, words)
            self.laser_state.set_status(kind, words)
