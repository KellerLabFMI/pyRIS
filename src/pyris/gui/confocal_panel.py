"""Spinning disk, pulsed laser and its power on a setup with cameras. Shows what the devices say, not what was clicked."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle.widgets import SliderWithBox

from ..engine.confocal import match
from ..engine.confocal.device import PART_NAMES
from . import theme
from .twophoton.laser_panel import in_use, show_value


class ConfocalPanel(theme.Panel):
    changed = QtCore.Signal()  # the exposure has to be compared with the disk again
    exposure_wanted = QtCore.Signal(float)  # in ms

    def __init__(self, engine):
        confocal = engine.confocal
        super().__init__("Spinning disk" if "disk" in confocal.kinds else "Laser")
        self.engine, self.confocal = engine, confocal
        self._built = self._then = self._fix = None
        self.parts: dict[str, QtWidgets.QComboBox] = {}
        v = self.body
        if "disk" in confocal.kinds:
            self.rpm = QtWidgets.QDoubleSpinBox()
            self.rpm.setDecimals(0)
            self.rpm.setToolTip("Turns of the disk per minute")
            self.rpm.setRange(0, 100000)
            self.rpm.setSuffix(" rpm")
            self.rpm.setKeyboardTracking(False)
            self.rpm.editingFinished.connect(self._speed)
            self.spin = self._toggle("Light on one place of a standing disk can damage it. Start is refused while it stands.", confocal.spin)
            self.disk_state = theme.StateDot("busy", "Connecting")
            v.addLayout(theme.side_by_side((theme.form_field("Speed", self.rpm), 1), (self.spin, 1)))
            v.addWidget(self.disk_state)
            self.scans = theme.ElidedLabel()
            self.fix = QtWidgets.QPushButton()
            self.fix.setToolTip("Sets the disk or the exposure so that the pinholes cover the image a whole number of times. Then there are no stripes")
            self.fix.clicked.connect(self._take_fitting)
            v.addLayout(theme.side_by_side((self.scans, 1), (self.fix, 1)))
            self.shutter = self._toggle("The shutter of the disk unit", confocal.set_disk_shutter)
            self.beam = self._toggle("Out of the light path: an image of the whole field, without sections", confocal.set_in_beam)
            v.addLayout(theme.side_by_side(self.shutter, self.beam))
            self.part_grid = QtWidgets.QGridLayout()
            v.addLayout(self.part_grid)
        if "imaging_laser" in confocal.kinds:
            self.nm = QtWidgets.QSpinBox()
            self.nm.setSuffix(" nm")
            self.nm.setToolTip("Wavelength of the laser. A new one takes the laser some seconds")
            self.nm.setRange(100, 3000)
            self.nm.setKeyboardTracking(False)
            self.nm.setAccessibleName("Wavelength")
            self.nm.editingFinished.connect(self._wavelength)
            self.laser_state = theme.StateDot("busy", "Connecting")
            v.addLayout(theme.side_by_side((theme.form_field(engine.cfg["imaging_laser"]["name"], self.nm), 1), (self.laser_state, 2)))
        if "power" in confocal.kinds:
            self.power_words = theme.ElidedLabel("Laser power")
            self.power = SliderWithBox(0, float(engine.cfg["power"]["max_percent"]), 0, 0.5, "%")
            self.power.setToolTip("Power of the laser. More than the limit in Settings cannot be chosen")
            self.power.value_changed.connect(self._power)
            v.addWidget(theme.form_field(self.power_words, self.power))
        self.status = theme.Status()
        self.status.hide()
        v.addWidget(self.status)
        self._hide = QtCore.QTimer(self, singleShot=True)
        self._hide.timeout.connect(self.status.hide)
        self.update_state(None)

    def _toggle(self, tip, do):
        b = theme.LitButton()
        b.setCheckable(True)
        b.setIcon(theme.own_icon("power"))
        b.setToolTip(tip)
        b.clicked.connect(lambda on: self._try(lambda: do(on)))
        return b

    def _try(self, do) -> bool:
        try:
            do()
            self.status.hide()
            return True
        except Exception as error:
            self.status.set("error", str(error))
            self.status.show()
            self._hide.start(10000)
            return False

    def _speed(self):
        wanted = self.confocal.state("disk").get("wanted")
        if wanted is not None and self.rpm.value() != round(wanted):
            self._try(lambda: self.confocal.set_speed(self.rpm.value()))

    def _wavelength(self):
        if self.nm.value() != round(self.confocal.wavelength_nm):
            self._try(lambda: self.confocal.set_wavelength(float(self.nm.value())))

    def _power(self, percent):
        if not self._try(lambda: self.confocal.set_power(percent)):
            show_value(self.power, self.confocal.state("power").get("percent", 0.0))

    def _take_fitting(self):
        if self._fix is None:
            return
        what, value = self._fix
        if what == "rpm":
            self._try(lambda: self.confocal.set_speed(value))
        else:
            self.exposure_wanted.emit(value * 1e3)

    # ------------------------------------------------------------------ what the devices say now
    def update_state(self, sched) -> None:
        kinds, free = self.confocal.kinds, self.engine.state != "recording"
        if "disk" in kinds:
            self._show_disk(free)
            self._show_scans(sched, free)
        if "imaging_laser" in kinds:
            self._show_laser(free)
        if "power" in kinds:
            link, percent = self.confocal.links["power"], float(self.confocal.state("power").get("percent") or 0)
            self.power.setEnabled(link.connected)
            if not in_use(self.power):
                show_value(self.power, percent)
            mw = self.confocal.power_mw(percent)
            self.power_words.setText("Laser power, " + ("mW at the sample not measured" if mw is None else f"{mw:.1f} mW at the sample"))

    def _show_link(self, dot, link) -> bool:
        if not link.connected:
            dot.set_status("error" if link.answered else "busy", "Not connected" if link.answered else "Connecting")
        return link.connected

    def _show_disk(self, free):
        link, s = self.confocal.links["disk"], self.confocal.state("disk")
        there, d = self._show_link(self.disk_state, link), link.driver
        can = d.can if there and d is not None else ()
        self.rpm.setEnabled("speed" in can and free)
        if there and d is not None:
            if d.highest is not None:
                self.rpm.setRange(d.lowest, d.highest)
                self.rpm.setToolTip(f"Turns of the disk per minute, {d.lowest:g} to {d.highest:g}")
            if not self.rpm.hasFocus() and s.get("wanted"):
                self.rpm.setValue(s["wanted"])
            if tuple(d.parts.items()) != self._built:
                self._build_parts(d.parts)
            off = self.confocal._off_speed()
            now = "Speed not told by the unit" if s.get("rpm") is None else f"{s['rpm']:g} rpm"
            self.disk_state.set_status("busy" if off and s.get("spinning") is not False else "warning" if s.get("spinning") is False else "ok",
                                       "Disk stands" if s.get("spinning") is False else now)
        for button, key, what, words in ((self.spin, "spinning", "spin", ("Disk turns", "Disk stands")),
                                         (self.shutter, "shutter", "shutter", ("Shutter open", "Shutter closed")),
                                         (self.beam, "in_beam", "in_beam", ("Disk in light path", "Disk out of light path"))):
            button.setVisible(not there or what in can)
            button.setEnabled(what in can and free)
            on = bool(s.get(key))
            button.setChecked(on)
            button.set_lit(on)
            button.setText(words[0] if on else words[1])
        for name, box in self.parts.items():
            box.setEnabled(there and free)
            at = (s.get("parts") or {}).get(name)
            if not box.view().isVisible():
                box.setCurrentIndex(at - 1 if at else -1)
        if (then := (self.confocal.turning_rpm, there)) != self._then:
            self._then = then
            self.changed.emit()

    def _build_parts(self, parts):
        self._built = tuple(parts.items())
        while self.part_grid.count():
            self.part_grid.takeAt(0).widget().deleteLater()
        self.parts = {}
        for k, (name, n) in enumerate(parts.items()):
            box = self.parts[name] = theme.ShortCombo()
            box.help = f"{PART_NAMES[name]} of the disk unit: the number of its position"
            box.addItems([str(i) for i in range(1, n + 1)])
            box.activated.connect(lambda i, name=name: self._try(lambda: self.confocal.set_part(name, i + 1)))
            self.part_grid.addWidget(theme.form_field(PART_NAMES[name], box), k // 3, k % 3)

    def _show_scans(self, sched, free):
        n = self.confocal.scans(sched) if sched is not None and sched.ok else None
        self._fix = self.confocal.fitting(sched) if n is not None else None
        self.scans.setText("Scans per exposure not known" if n is None else f"{n:.2f} scans per exposure")
        self.scans.setToolTip("How often the pinholes cover the image while one is taken. A whole number, or very many, gives no stripes. It needs the speed "
                              f"and the images in one turn of the disk. Stripes below {100 * match.STRIPES:g} % are not told.")
        self.fix.setVisible(self._fix is not None)
        self.fix.setEnabled(free)
        if self._fix is not None:
            what, value = self._fix
            self.fix.setText(f"Take {value:g} rpm" if what == "rpm" else f"Take {value * 1e3:.3f} ms")

    def _show_laser(self, free):
        link, s = self.confocal.links["imaging_laser"], self.confocal.state("imaging_laser")
        there = self._show_link(self.laser_state, link)
        lo, hi = (float(self.confocal.known("imaging_laser")[k] or 0) for k in ("min_nm", "max_nm"))
        self.nm.setEnabled(there and free and hi > lo)
        if there:
            if hi:
                self.nm.setRange(int(lo), int(hi))
            if not self.nm.hasFocus():
                self.nm.setValue(round(s.get("wavelength_nm") or 0))
            shutter = {True: ", shutter open", False: ", shutter closed"}.get(s.get("shutter"), "")
            self.laser_state.set_status("ok" if s.get("ready") else "warning", f"{s.get('text') or 'Connected'}{shutter}")
