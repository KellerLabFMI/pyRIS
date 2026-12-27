"""Window of a miniscope setup: that of the widefield setups with one camera, whose light, gain and focus are set here, also while it records.

What is new: the panel Miniscope, the head orientation beside the image, and Background, which takes the uneven light from out of focus out of the image on screen.
"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SliderWithBox

from ...engine.miniscope.background import without
from .. import theme
from ..commutator_panel import CommutatorPanel
from ..head_panel import HeadPanel
from ..main_window import MainWindow
from . import settings

SEND_MS = 150  # after the last change of a slider: every step would be a command of its own


class MiniscopeWindow(MainWindow):
    LIVE_TIP = "Live view with the light on; nothing is saved"
    CHOOSE_SAVED = False
    BRAIN = False

    def __init__(self, engine):
        super().__init__(engine)
        self.thumb.hide()  # there is no region
        images = self.register_btn.images
        images.wide = float(self.cfg["miniscope"]["neuron_px"])
        self.background_btn = QtWidgets.QPushButton("Background")
        self.background_btn.setIcon(theme.own_icon("eye-slash"))
        self.background_btn.setCheckable(True)
        self.background_btn.setChecked(bool(self.cfg["display"]["background"]))
        self.background_btn.setToolTip("Take the uneven light from out of focus out of the image on screen, so that neurons stand out: what is much wider than a "
                                       "neuron\n(Settings, Miniscope) is subtracted. Display only: files and snapshots have the images as they come.")
        self.background_btn.toggled.connect(self._background_switched)
        self.show_row.addWidget(self.background_btn)
        self.register_btn.toggled.connect(self._what_to_do)
        self._what_to_do()
        self._show_light_state()

    # ------------------------------------------------------------------ building
    def _build_timing(self):
        a, m, e = self.cfg["acquisition"], self.cfg["miniscope"], self.engine
        v = self._group("Miniscope").body
        self._send_later = QtCore.QTimer(self, singleShot=True, interval=SEND_MS)
        self._send_later.timeout.connect(self._send)
        self.light = SliderWithBox(0, 100, float(m["led_percent"]), 1, "%")
        self.light.setToolTip("Light of the miniscope's LED, in percent of its highest current. Not proportional to the power at the sample: measure that.\n"
                              "It is on only in Live and while recording.")
        self.focus = SliderWithBox(-e.focus_most(), e.focus_most(), float(m["focus"]), 1)
        self.focus.setToolTip("Electric lens: steps of its driver, not micrometres. 0 is the middle.")
        self.light2 = SliderWithBox(0, 100, float(m["led2_percent"]), 1, "%")
        self.light2.setToolTip("Second LED, in percent of its highest current. Both are on at the same time: there is one image of both, not one of each.")
        for w in (self.light, self.light2, self.focus):
            w.value_changed.connect(lambda _: self._send_later.start())
        self.gain = theme.ShortCombo()
        for name in e.gains():
            self.gain.addItem(name, name)
        self.gain.setCurrentIndex(max(0, self.gain.findData(m["gain"])))
        self.gain.setToolTip("Gain of the sensor. More light is better than more gain, as long as the neurons do not bleach.")
        self.gain.currentIndexChanged.connect(self._send)
        self.fps = theme.ShortCombo()
        for rate in e.rates():
            self.fps.addItem(f"{rate:g} Hz", rate)
        self.fps.setCurrentIndex(min(range(self.fps.count()), key=lambda i: abs(self.fps.itemData(i) - float(a["fps"]))))
        self.fps.setToolTip("The rate that the miniscope is set to. It runs by its own clock: the true time of every frame is in the _miniscope.csv.")
        self.fps.currentIndexChanged.connect(self._rate_changed)
        v.addWidget(theme.form_field("Light" if e.lights() == 1 else "LED 1", self.light))
        for w, words, there in ((self.light2, "LED 2", e.lights() == 2), (self.focus, "Focus", e.focus_most() > 0)):
            if there:
                v.addWidget(theme.form_field(words, w))
            else:
                w.setParent(self)
                w.hide()
        v.addLayout(theme.side_by_side(theme.form_field("Gain", self.gain), theme.form_field("Frame rate", self.fps), (self._device_menu(), 0)))
        self.light_state = theme.Status(short=True)
        v.addWidget(self.light_state)
        self.timing_status = theme.StatusList(short=True)
        v.addWidget(self.timing_status)
        if e.commutator is not None:
            self.left.addWidget(CommutatorPanel(e.commutator))
        # the camera exposes all the time: there is no timing to draw or to say
        self.timing_text, self.diag = theme.ElidedLabel(), QtWidgets.QWidget(self)
        self.timing_text.setParent(self)
        self.timing_text.hide()

    def _build_channels(self):
        """There is one camera and one light."""

    def _build_roi(self):
        """Always the whole image."""
        self.roi_label, self.draw_btn = theme.ElidedLabel(), QtWidgets.QPushButton(self)
        self.draw_btn.setCheckable(True)
        self.roi_label.setParent(self)
        self.roi_label.hide()
        self.draw_btn.hide()
        self.brain_window, self._brain_overlays = None, []

    def _build_beside_images(self, images):
        self.head = HeadPanel()
        self._show_held()
        self.head.level_wanted.connect(self._hold_level)
        self.head.nose_wanted.connect(self._nose_is_down)
        if self.engine.head_orientation:
            images.add(self.head, 320)
        else:
            self.head.setParent(self)
            self.head.hide()

    def _settings_page(self):
        return super()._settings_page(sections=settings.sections(self.cfg), check=settings.check, on_applied=self._settings_applied)

    def _settings_applied(self, keys):
        if "miniscope" in keys:
            self.register_btn.images.wide = float(self.cfg["miniscope"]["neuron_px"])
            self.register_btn.images.forget()

    # ------------------------------------------------------------------ light, gain, focus
    def _send(self, *_):
        self._send_later.stop()
        try:
            self.engine.adjust(led_percent=self.light.value(), gain=self.gain.currentData(), focus=self.focus.value(),
                               led2_percent=self.light2.value() if self.engine.lights() == 2 else None)
        except Exception as error:
            self._problem(f"Miniscope: {error}")
        self._show_light_state()

    def _show_light_state(self):
        dark = self.light.value() == 0 and (self.engine.lights() == 1 or self.light2.value() == 0)
        self.light_state.set("warning" if dark else "idle", "The light is at 0 %: the images stay dark" if dark else "")
        self.light_state.setVisible(dark)

    def _live(self):
        self._send()  # what was moved in the last moment
        super()._live()

    def _rate_changed(self, *_):
        self._update_timing()
        self._restart_live_if_running()

    # ------------------------------------------------------------------ settings → params
    def _params(self):
        a = self.cfg["acquisition"]
        a["fps"], a["duration_s"], a["roi"], a["binning"] = self.fps.currentData(), self.duration.value(), None, 1
        self._folders_changed()
        return self.engine.params()

    def _fixed_while_recording(self) -> tuple:
        return self.fps, self.duration

    def _show_timing_fields(self, params, sched):
        """Nothing is computed."""

    def _draw_diagram(self, sched):
        self.diag.hide()

    # ------------------------------------------------------------------ images on screen
    def _what_to_do(self, *_):
        """Moving and background are done in the thread of the registration."""
        images = self.register_btn.images
        images.moves = self.register_btn.isChecked()
        images.after = self._without_background if self.background_btn.isChecked() else None

    def _without_background(self, image):
        return without(image, float(self.cfg["miniscope"]["neuron_px"]))

    def _background_switched(self, on: bool):
        self.cfg["display"]["background"] = on
        self._what_to_do()
        if not on and not self.register_btn.isChecked():
            super()._register_switched(False)

    def _register_switched(self, on: bool):
        if not on and not self.background_btn.isChecked():
            super()._register_switched(False)

    def _registers(self, i: int) -> bool:
        images = self.register_btn.images
        return ((self.register_btn.isChecked() or self.background_btn.isChecked()) and self.engine.state in ("live", "recording")
                and not images.error and images.ready())

    def _moved(self, got, binning: int) -> dict:
        return super()._moved(got, binning) if self.register_btn.isChecked() else {}

    def _show_registered(self):
        images = self.register_btn.images
        if images.error and not self.register_btn.isChecked():
            self._problem(f"The background could not be taken out, and the images are shown as they come: {images.error}. The files are not affected.")
            images.error = ""
            self.background_btn.setChecked(False)
        super()._show_registered()

    # ------------------------------------------------------------------ head
    def _hold_level(self, on: bool):
        try:
            self.engine.hold_level(on)
        except Exception as error:
            return self._problem(str(error))
        self._show_held()
        self.head.clear()

    def _nose_is_down(self):
        try:
            self.engine.nose_is_down()
        except Exception as error:
            return self._problem(str(error))
        self._show_held()
        self.head.clear()

    def _show_held(self):
        m = self.cfg["miniscope"]
        self.head.set_held(len(m["held_level"]) == 4, len(m["nose"]) == 3)

    def _draw_traces(self):
        super()._draw_traces()
        if self.engine.head_orientation:
            self.head.add(*self.engine.new_poses())
