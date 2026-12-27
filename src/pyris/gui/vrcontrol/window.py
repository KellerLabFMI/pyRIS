"""The window of the VR controller, laid out like those of the other setups (base_window.py).

Control: feedback, perturbations and playback on the left, the signals of the last seconds on the right. Then Devices and
Settings. Nothing is saved here, and the top bar says so.
"""

from __future__ import annotations

import threading
import time

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, plot_pen, set_kind

from ...engine.config import resolve_path
from ...engine.vrcontrol.engine import FEEDBACK, SHOWN
from ...engine.vrcontrol.settings import LONGEST_S, MOST_FACTOR, check
from ...engine.vrcontrol.signals import BOTH, INPUT, LIMIT_V, TIMER
from .. import pages_part, theme
from ..base_window import BaseWindow
from ..borders import SIDE, Borders
from ..detach import mark
from ..devices_page import _Card, where
from ..firstuse_window import TryButton
from ..settings_page import SettingsPage
from ..vr.page import problem_to_host, tell_host
from ..triggers import share
from .ball_dialog import BallDialog
from .settings import sections

PAGES, PAGE_ICONS = ("Control", "Devices", "Settings"), ("virtual-reality", "plug", "gear")
NAMES = {"running": "Running", "visual_flow": "Visual flow", "rotation": "Rotation", "perturbation": "Perturbation"}
STATES = {"": ("idle", "Idle, outputs at 0 V"), "feedback": ("active", "Feedback, not saving"),
          "armed": ("active", "Playback waits for the trigger, not saving"),
          "playback": ("active", "Playback, not saving"),
          "calibration": ("active", "Calibration of the ball, outputs at 0 V")}


STARTS = {TIMER: "Random timer", INPUT: "Signal at an input", BOTH: "Both"}
THRESHOLD = {True: "running_threshold_cm_s", False: "running_threshold"}  # with a calibrated ball, without


def _spin(low, high, value, suffix, step, decimals, tip):
    w = QtWidgets.QDoubleSpinBox()
    w.setDecimals(decimals)
    w.setRange(low, high)
    w.setSingleStep(step)
    w.setValue(value)
    w.setSuffix(suffix)
    w.setKeyboardTracking(False)
    w.setToolTip(tip)
    return w


class NumberList(QtWidgets.QLineEdit):
    """Numbers with commas between them. given: the list, when a usable one was entered; otherwise the last one stays in use."""

    given = QtCore.Signal(list)

    def __init__(self, values, low, high, unit, tip, but_zero=False):
        super().__init__(", ".join(f"{v:g}" for v in values))
        self.but_zero = but_zero
        self.low, self.high, self.tip = low, high, tip
        self.unit = unit
        self.setToolTip(tip)
        self.textEdited.connect(self._edited)

    def _edited(self, text):
        try:
            values = [float(x) for x in text.split(",") if x.strip()]
            ok = bool(values) and all(self.low <= v <= self.high and not (self.but_zero and abs(v) < 0.001) for v in values)
        except ValueError:
            ok = False
        theme.set_error(self, not ok)
        self.setToolTip(self.tip if ok else f"Not used: give numbers from {self.low:g} to {self.high:g}{self.unit}{', not 0' if self.but_zero else ''}, with commas "
                                            "between them.")
        if ok:
            self.given.emit(values)


class Signals(QtWidgets.QWidget):
    """One plot below the other for each signal, over the last seconds."""

    def __init__(self, engine, names=SHOWN):
        super().__init__()
        self.engine, self.rows = engine, [SHOWN.index(n) for n in names]
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.plots, self.lines = [], []
        for k, name in zip(self.rows, names):
            p = pg.PlotWidget()
            p.setLabel("left", f"{NAMES[name]} (V)")
            p.getPlotItem().getAxis("left").setWidth(62)
            p.setYRange(-LIMIT_V, LIMIT_V)
            p.setMouseEnabled(x=False, y=False)
            p.setMenuEnabled(False)
            p.hideButtons()
            lay.addWidget(p, 1)
            self.plots.append(p)
            self.lines.append(theme.add_trace(p, plot_pen(k)))
        self.plots[-1].setLabel("bottom", "Time (s), 0 is now")

    def draw(self):
        seconds = float(self.engine.cfg["display"]["seconds"])
        t, volts = self.engine.latest(seconds)
        for k, plot, line in zip(self.rows, self.plots, self.lines):
            v = volts[:, k].copy()
            v[1:][np.abs(np.diff(v)) > LIMIT_V] = np.nan  # from one end of the range to the other: no line across
            line.setData(t, v)
            plot.setXRange(-seconds, 0, padding=0)


class DevicesPage(QtWidgets.QWidget):
    def __init__(self, engine):
        super().__init__()
        self.engine, cfg = engine, engine.cfg
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns)
        p = theme.Panel("Devices")
        v = theme.body_layout(p)
        o = cfg["outputs"]
        lines = ", ".join(str(o[k]) for k in (*FEEDBACK, "running_playback", "light_playback") if o[k])
        self.cards = {}
        for name, kind, title, address in (("ball", "ball", "Sensor at the ball", cfg["ball"]["resource"] or cfg["ball"]["input"]),
                                           ("outputs", "analog_out", "Board", lines)):
            c = self.cards[name] = _Card(title, where(cfg, kind, address or "address not entered"))
            v.addWidget(c)
        self.connect_btn = QtWidgets.QPushButton("Connect all")
        self.connect_btn.setIcon(icon("plug"))
        self.connect_btn.setToolTip("Try again to connect what is not connected. Changed settings need a restart.")
        self.connect_btn.clicked.connect(engine.connect)
        self.try_btn = TryButton(engine)
        v.addLayout(theme.side_by_side((self.connect_btn, 0), (self.try_btn, 0), (QtWidgets.QWidget(), 1)))
        v.addStretch(1)
        columns.add(p, 520)
        p = theme.Panel("Log")
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        set_kind(self.log, "log")
        theme.body_layout(p).addWidget(self.log)
        columns.add(p, share=1)
        self._n = 0

    def update_status(self):
        e = self.engine
        for name, c in self.cards.items():
            if getattr(e, name) is not None:
                c.set("ok", "Connected", getattr(e, f"{name}_label"))
            elif e.starting:
                c.set("busy", "Starting")
            else:
                c.set("error", "Not found")
        self.connect_btn.setEnabled(bool(e.device_error) and not e.starting)
        for when, level, text in e.log[self._n:]:
            self.log.appendPlainText(f"{when}  {level:<5}  {text}")
            self._n += 1


class VRControlWindow(BaseWindow):
    IN_WORDS = "Ball"  # in the top bar of the window that this is a page of
    PAGES, PAGE_ICONS = PAGES, PAGE_ICONS

    def __init__(self, engine, host=None):
        super().__init__(engine, host)
        self._t0 = None  # when the outputs began
        self._loaded = None  # of a recording that is being read: {"data": ...} or {"error": ...} once it is done
        self.rec_btn.setText("Feedback")
        self.rec_btn.setIcon(icon("arrow-clockwise", "on_accent"))
        self.rec_btn.setToolTip("What the animal runs moves the virtual reality. Nothing is saved here; the auxiliary recorder "
                                "records the signals.")
        self.live_btn.setText("Arm playback")
        self.live_btn.setIcon(icon("play"))
        self.live_btn.setToolTip("Get the chosen recording ready. It is played when the trigger of the next recording comes, "
                                 "and feedback follows. Until the trigger the visual flow stands still.")
        self.stop_btn.setToolTip("All outputs go to 0 V")
        self.snap_btn.hide()

        page = Borders(SIDE, "columns")
        self.pages.addWidget(page)
        left = QtWidgets.QWidget()
        self.left = QtWidgets.QVBoxLayout(left)
        self.left.setContentsMargins(0, 0, 0, 0)
        self.left.setSpacing(SIZE["gap"])
        page.add(left, 440)
        self._build_feedback()
        self._build_perturbation()
        self._build_flow_gain()
        self._build_playback()
        self.left.addStretch(1)
        self.signals = mark(Signals(engine), "Signals")
        page.add(self.signals, share=1)

        self.devices = DevicesPage(engine)
        self.settings = SettingsPage(engine, sections=[*sections(self.cfg), *([share.section(), pages_part.SECTION] if host is None else [])], check=check,
                                     parts={"Pages": pages_part.PagesPart(self), "Triggers": share.State(self.link_state)} if host is None else None)
        self.pages.addWidget(self.devices)
        self.pages.addWidget(self.settings)
        self.page_list.opened.connect(self.pages.setCurrentIndex)
        self.outer.addWidget(self._build_footer())
        self._start()
        self._tick()  # the buttons are right from the start

    # ------------------------------------------------------------------ the panels. Changes count at once
    def _build_feedback(self):
        b, v = self.cfg["feedback"], self._group("Feedback").body
        self.speed = _spin(0, 40, float(b["speed_gain"]), " V", 0.1, 2,
                           "Volts per 256 counts of the sensor, for running and visual flow")
        self.turn = _spin(0, 40, float(b["rotation_gain"]), " V", 0.1, 2, "Volts per 256 counts of the sensor, for rotation")
        self.speed.valueChanged.connect(lambda x: self._set("feedback", speed_gain=x))
        self.turn.valueChanged.connect(lambda x: self._set("feedback", rotation_gain=x))
        v.addLayout(theme.side_by_side(theme.form_field("Speed gain (per 256 counts)", self.speed),
                                       theme.form_field("Rotation gain (per 256 counts)", self.turn)))
        self.no_turn = QtWidgets.QCheckBox("No rotation")
        self.no_turn.setToolTip("The rotation output stays where it is, whatever the animal does")
        self.no_turn.setChecked(bool(b["restrict_rotation"]))
        self.no_turn.toggled.connect(lambda on: self._set("feedback", restrict_rotation=on))
        v.addWidget(self.no_turn)
        self.threshold = _spin(0, 1000, 0, "", 0.5, 1, "")
        self._in_cm = None  # unit of the threshold: cm/s with a calibrated ball, otherwise counts
        self.threshold.valueChanged.connect(lambda x: self._set("feedback", **{THRESHOLD[self._in_cm]: x}))
        self.animal = theme.Status()
        v.addLayout(theme.side_by_side(theme.form_field("Counts as running above", self.threshold),
                                       theme.form_field("The animal", self.animal)))
        self.ball_words = theme.ElidedLabel()
        self.ball_btn = QtWidgets.QPushButton("Calibrate the ball")
        self.ball_btn.setIcon(icon("crosshair"))
        self.ball_btn.clicked.connect(self._calibrate)
        v.addLayout(theme.side_by_side((self.ball_words, 1), (self.ball_btn, 0)))

    def _show_ball(self):
        """What is known about the ball, and the threshold in the unit that goes with it."""
        c = self.engine.calibration
        if (in_cm := c is not None) != self._in_cm:
            self._in_cm = in_cm
            with QtCore.QSignalBlocker(self.threshold):
                self.threshold.setMaximum(1000 if in_cm else 127)
                self.threshold.setSuffix(" cm/s" if in_cm else " counts")
                self.threshold.setValue(float(self.cfg["feedback"][THRESHOLD[in_cm]]))
            self.threshold.setToolTip(("Speed of the ball" if in_cm else "Mean counts per report of the sensor") +
                                      ", over half a second. For the display only.")
        self.ball_words.setText(f"Ball calibrated on {c.date[:10]}" if c else "Ball not calibrated: speeds in counts",
                                f"{abs(1000 * c.cm_per_count):.4g} cm per 1000 counts, measured {c.measurements} times, at most "
                                f"{c.spread_percent:g} % from the mean" if c else "")

    def _calibrate(self):
        BallDialog(self.engine, self).exec()

    def _build_perturbation(self):
        p, v = self.cfg["perturbation"], self._group("Perturbations").body
        self.pert_on = QtWidgets.QCheckBox("Give perturbations during feedback")
        self.pert_on.setToolTip("Now and then the visual flow stops or changes for a short time, whatever the animal does")
        self.pert_on.setChecked(bool(p["on"]))
        self.pert_on.toggled.connect(lambda on: self._set("perturbation", on=on))
        v.addWidget(self.pert_on)
        self.started_by = QtWidgets.QComboBox()
        for value, words in STARTS.items():
            self.started_by.addItem(words, value)
        self.started_by.setCurrentIndex(self.started_by.findData(p["started_by"]))
        self.started_by.activated.connect(lambda _: (self._set("perturbation", started_by=self.started_by.currentData()), self._enable()))
        start = self.cfg["outputs"]["start"]
        self.started_by.setToolTip(f"Input: {start}. Its rising edge starts a perturbation, unless one runs. After it the random interval begins anew."
                                   if start else "This setup has no input for a signal that starts perturbations: see Settings, Board.")
        self.started_by.setEnabled(bool(start) or p["started_by"] != TIMER)
        self.flow_left = _spin(0, MOST_FACTOR, float(p["flow_left"]), " ×", 0.1, 2,
                               "What number 1 leaves of visual flow and rotation. 0 stops them, 0.5 halves them")
        self.flow_left.valueChanged.connect(lambda x: self._set("perturbation", flow_left=x))
        v.addLayout(theme.side_by_side(theme.form_field("Started by", self.started_by), theme.form_field("Flow left in number 1", self.flow_left)))
        mean = float(p["mean_interval_s"])
        self.interval = _spin(0, LONGEST_S, mean, " s", 1, 1, "From the end of one to the start of the next, on average")
        self.range = _spin(0, mean, float(p["range_s"]), " s", 1, 1,
                           "The interval is drawn between the mean minus this and the mean plus this")
        self.interval.valueChanged.connect(self._interval)
        self.range.valueChanged.connect(lambda x: self._set("perturbation", range_s=x))
        v.addLayout(theme.side_by_side(theme.form_field("Mean interval", self.interval), theme.form_field("Range (±)", self.range)))
        self.duration = _spin(0.001, LONGEST_S, float(p["duration_s"]), " s", 0.1, 3, "How long each perturbation lasts")
        self.duration.valueChanged.connect(lambda x: self._set("perturbation", duration_s=x))
        self.numbers = NumberList(p["numbers"], -LIMIT_V, LIMIT_V, " V",
                                  "One of them is drawn each time and given out in volts. 1 stops the visual flow; what others do "
                                  "is up to the virtual reality. The recorder marks only those above 0 V", but_zero=True)
        self.numbers.given.connect(lambda x: self._set("perturbation", numbers=x))
        v.addLayout(theme.side_by_side(theme.form_field("Duration", self.duration), theme.form_field("Numbers (V)", self.numbers)))
        self.random = QtWidgets.QCheckBox("Draw each duration from this list (s)")
        self.random.setToolTip("Each perturbation lasts as long as one value of the list, drawn by chance. Off: all last the same")
        self.random.setChecked(bool(p["random_duration"]))
        self.random.toggled.connect(lambda on: (self._set("perturbation", random_duration=on), self._enable()))
        self.durations = NumberList(p["durations_s"], 0.001, LONGEST_S, " s", "For example 0.5, 1, 2")
        self.durations.given.connect(lambda x: self._set("perturbation", durations_s=x))
        v.addWidget(self.random)
        v.addWidget(self.durations)
        self.gated = QtWidgets.QCheckBox("Only while the gate input is high")
        self.gated.setChecked(bool(p["external_gate"]))
        self.gated.toggled.connect(lambda on: self._set("perturbation", external_gate=on))
        gate = self.cfg["outputs"]["gate"]
        self.gated.setToolTip(f"Gate input: {gate}. A perturbation that is due while it is low is left out." if gate
                              else "This setup has no gate input: see Settings, Board.")
        self.gated.setEnabled(bool(gate))
        v.addWidget(self.gated)

    def _build_flow_gain(self):
        g, v = self.cfg["flow_gain"], self._group("Gain of the visual flow").body
        self.gain_on = QtWidgets.QCheckBox("Change it during feedback")
        self.gain_on.setToolTip("Visual flow follows running with a factor that changes at random intervals. Running and rotation keep their gain.")
        self.gain_on.setChecked(bool(g["on"]))
        self.gain_on.toggled.connect(lambda on: (self._set("flow_gain", on=on), self._enable()))
        v.addWidget(self.gain_on)
        mean = float(g["mean_interval_s"])
        self.factors = NumberList(g["factors"], 0, MOST_FACTOR, "", "Times the speed gain. In random order, each once before the first comes again. "
                                  "No change during a perturbation.")
        self.factors.given.connect(lambda x: self._set("flow_gain", factors=x))
        self.gain_interval = _spin(0.1, LONGEST_S, mean, " s", 5, 1, "From one change to the next, on average")
        self.gain_range = _spin(0, mean, float(g["range_s"]), " s", 5, 1, "The time is drawn between the mean minus this and the mean plus this")
        self.gain_interval.valueChanged.connect(self._gain_interval)
        self.gain_range.valueChanged.connect(lambda x: self._set("flow_gain", range_s=x))
        self.gain_fields = QtWidgets.QWidget()  # seen only while they count: the page has to fit on a small screen
        self.gain_fields.setLayout(theme.side_by_side(theme.form_field("Factors (×)", self.factors), theme.form_field("Mean interval", self.gain_interval),
                                                      theme.form_field("Range (±)", self.gain_range)))
        self.gain_fields.layout().setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.gain_fields)
        self._enable()

    def _build_playback(self):
        v = self._group("Playback").body
        self.file = theme.PathEdit(str(self.cfg["playback"]["file"]))
        self.file.explain("The recording whose visual flow is played back")
        self.file.setPlaceholderText("Recording of the auxiliary recorder (.lvd)")
        self.file.textChanged.connect(lambda x: self._set("playback", file=x.strip()))
        self.browse = theme.icon_button("folder-open", "Choose the recording to play", self._browse, own=False)
        v.addWidget(theme.label("Recording whose visual flow is shown again"))
        v.addLayout(theme.side_by_side((self.file, 1), (self.browse, 0)))
        self.play_words = theme.Status()
        v.addWidget(self.play_words)

    def _set(self, section, **values):
        self.cfg[section].update(values)

    def _interval(self, mean):
        self.range.setMaximum(mean)  # first: a range above the mean is never in use
        self._set("perturbation", mean_interval_s=mean, range_s=self.range.value())

    def _gain_interval(self, mean):
        self.gain_range.setMaximum(mean)
        self._set("flow_gain", mean_interval_s=mean, range_s=self.gain_range.value())

    def _enable(self):
        for w in (self.interval, self.range):
            w.setEnabled(self.started_by.currentData() != INPUT)
        on = self.random.isChecked()
        self.duration.setEnabled(not on)
        self.durations.setVisible(on)
        self.gain_fields.setVisible(self.gain_on.isChecked())

    def _browse(self):
        now = self.file.text()
        folder = str(resolve_path(self.cfg, now).parent) if now else ""
        name, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Recording to play", folder, "Auxiliary recordings (*.lvd);;All files (*)")
        if name:
            self.file.setText(name)

    # ------------------------------------------------------------------ what BaseWindow needs
    def _params(self):
        """The panels write every change into the settings at once."""

    def frames_saved(self) -> int:
        return 0

    def _snapshot(self):
        """There is nothing to take a picture of; the button is hidden."""

    def _record(self):
        self._loaded = None
        try:
            self.engine.start()
        except (ValueError, RuntimeError) as error:
            self._problem(error)

    def _live(self):
        """Read the recording beside the window: it may be on a slow drive."""
        loaded = self._loaded = {}

        def load():
            try:
                loaded["data"] = self.engine.load_playback()
            except Exception as error:
                loaded["error"] = str(error) or type(error).__name__
        threading.Thread(target=load, name="read the recording to play", daemon=True).start()

    def _stop(self):
        self._loaded = None  # what is still being read is not played
        try:
            self.engine.stop()
        except RuntimeError as error:
            self._problem(error)

    def _take_loaded(self):
        loaded = self._loaded
        if not loaded:
            return
        self._loaded = None
        if "error" in loaded:
            self._problem(loaded["error"])
            return
        try:
            self.engine.play(loaded["data"])
        except (ValueError, RuntimeError) as error:
            self._problem(error)

    def running_words(self):
        if self.engine.state == "live":
            return "VR controller", "The controller is running. Stop it? The virtual reality then stands still."

    def _show_state(self, kind: str, words: str) -> None:
        super()._show_state(kind, words)
        tell_host(self, kind, words)

    def _problem(self, message):
        super()._problem(message)
        problem_to_host(self, message)

    # ------------------------------------------------------------------ display
    def _build_footer(self):
        f = QtWidgets.QFrame()
        set_kind(f, "bar")
        lay = QtWidgets.QHBoxLayout(f)
        lay.setSpacing(2 * SIZE["gap"])
        self.f = {}
        for name, tip in (("Forward", "Mean over half a second"), ("Rotation", "Mean over half a second"),
                          ("Perturbations", "Since the start of feedback"),
                          ("Flow gain", "The present factor of the visual flow"),
                          ("Longest delay", "From a report of the sensor until the outputs are set, since the start. The time "
                                            "in the sensor, in Windows' USB driver and at the projector is not in it.")):
            lay.addWidget(theme.label(name))
            self.f[name] = theme.label("–", "numbers")
            self.f[name].setToolTip(tip)
            lay.addWidget(self.f[name])
        lay.addStretch(1)
        lay.addWidget(theme.label("Playback"))
        self.progress = QtWidgets.QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setMinimumWidth(240)
        self.progress.setRange(0, 1000)
        lay.addWidget(self.progress)
        self.f["Playback"] = theme.label("–", "numbers")
        lay.addWidget(self.f["Playback"])
        return f

    def animal_shown(self) -> tuple[str, str]:
        """(status kind, words)"""
        return ("idle", "Not measured") if not self.engine.mode else ("active", "Runs") if self.engine.runs else ("idle", "Stands")

    def _tick(self):
        self._take_loaded()
        e, mode = self.engine, self.engine.mode
        reading = self._loaded is not None
        ready = e.state != "starting" and not e.device_error
        self._show_state(*(("busy", "Starting") if e.state == "starting" else
                           ("error", "Devices missing") if not ready else STATES[mode]))
        self.rec_btn.setEnabled(ready and mode != "feedback")
        self.live_btn.setEnabled(ready and mode in ("", "feedback") and not reading)
        self.stop_btn.setEnabled(bool(mode) or reading)
        self.file.setEnabled(not reading)
        self.browse.setEnabled(not reading)
        self._new_log_entries()
        self._t0 = (self._t0 or time.monotonic()) if mode else None
        self._show_clock(time.monotonic() - self._t0 if mode else 0)
        if self.pages.currentIndex() == 0:
            self.signals.draw()
        self.devices.update_status()

        self._show_ball()
        self.ball_btn.setEnabled(ready and not mode and not reading)
        self.ball_btn.setToolTip("Turn it by hand a known number of times: speeds are then in cm/s, also in the files of the recorder"
                                 if ready and not mode else "Stop first" if ready else "The sensor is not connected")
        now, c = e.motion, e.calibration
        self.animal.set(*self.animal_shown())
        self.f["Forward"].setText("–" if not mode else f"{e.speed[0]:.1f} cm/s" if c else f"{now[0]:.1f} counts per report")
        self.f["Rotation"].setText("–" if not mode else f"{e.speed[1]:.0f} °/s" if c and c.deg_per_count else
                                   f"{now[1]:.1f} counts per report")
        self.f["Perturbations"].setText(str(e.perturbations))
        self.f["Flow gain"].setText(f"× {e.flow_gain:g}" if mode == "feedback" else "–")
        self.f["Longest delay"].setText(f"{e.slowest_ms:.1f} ms" if e.slowest_ms else "–")
        at, length = e.progress
        playing = mode in ("armed", "playback")
        self.progress.setValue(round(1000 * at / length) if playing and length else 0)
        self.f["Playback"].setText(f"{at:.0f} of {length:.0f} s" if playing else "–")
        self.play_words.set("busy" if reading else "", "Reading the recording" if reading else "Waits for the trigger" if mode == "armed" else
                                "Is played. Feedback follows." if mode == "playback" else "")
        self._show_profile()
