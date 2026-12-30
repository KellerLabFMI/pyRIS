"""The window of the auxiliary recorder: the signals of all channels, and whether they are being saved. Its pages are systems (../system.py).

It listens as soon as the board is there. A recording starts and ends with the start trigger, never with a button.
"""

from __future__ import annotations

import copy
import time
from html import escape

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from ...drivers import choices
from ...engine.auxrec.outside import there
from ...engine.auxrec.settings import LONGEST_S, START_IN, saves
from ...engine.licks import mcu
from ...engine.licks.harpboard import COPIES, LIMITS, output_problems, problems
from ...engine.sampling import SHORT_US, n_channels, what_to_know, whole
from .. import computers, pages_part, shared_part, theme
from ..behaviour.page import BehaviourPage
from ..borders import SIDE, Borders
from ..detach import seen
from ..limit_tip import LimitTip
from ..listening import ListeningWindow
from ..log_panel import LogPanel
from ..plots import TimedGraphs, name_beside
from ..settings_page import RESTART, SettingsPage, _Field as F, nwb_file, own_ending
from ..stim_page import StimPage
from ..stim_system import StimSystem
from ..system import System, SystemSettings, ViewSwitch, group
from ..triggers import share
from ..vr.system import VRSystem
from .channels_page import ChannelsPage
from .display import Limits, LiveBox, fixed
from .page import as_page
from .training_page import TrainingPage

PAGES = ("Acquire", "Ephys", "Record", "Behaviour", "Stim", "VR", "Training", "Channels", "Log", "Settings")
PAGE_ICONS = ("camera", "ephys", "channels", "mouse", "lightning", "virtual-reality", "drop", "bnc", "log", "gear")
OF_PROGRAM = ("Acquire", "Ephys", "Behaviour", "VR", "Training", "Channels")  # not there when the window is itself a page of an imaging program, which shows
# Training and Channels as pages of its own (all_pages.py)


BONSAI, HARP, HARP_OUT, MICRO, OTHER = "Bonsai", "Harp board", "Harp outputs", "Microcontroller", "Other boards"  # in the settings
ENCODER = [("off", "Not used"), ("position", "All counts together"), ("displacement", "Counts since the last value")]
CAMERA = [("off", "None"), ("recording", "In each recording"), ("always", "All the time")]
COPY = [("none", "Nowhere"), *((o, o) for o in ("DIO0", "DIO1", "DIO2", "DO0", "DO1", "DO2", "DO3"))]
RATE = ("analog_in", "sample_rate_hz")
NAMES_PX, TWO_LINES = 130, 12  # room for the names of the signals; with more of them each has one line
FILES_FOLLOW = ("No limit of its own for the length of a file: a new one begins with each file of the main program. The limit is set there "
                "(Settings, Storage, Limit the length of a file).")


class RateTip(LimitTip):
    """In the settings of the recorder: the highest rate, in the words above the field of the rate, and below the fields what to know above
    10,000 Hz. Both are worked out for the connected board and the channels that are read."""

    def __init__(self, engine, field):
        super().__init__()
        self.engine, self.field, self.rate = engine, field, field.widget
        self.rate.valueChanged.connect(self.work_out)

    def work_out(self, *_) -> None:
        """Again whenever the page is opened: the board may have been connected since."""
        hz, limits, n = self.rate.value(), self.engine.limits, len(self.engine.cfg["channels"])
        self.field.say(self.field.label + (f" (up to {whole(limits.fastest(n))} with {n_channels(n)})" if limits else ""))
        self.set(what_to_know(n, hz, limits) if hz > 1e6 / SHORT_US or self.engine.rate_problem(n, hz) else ())


def harp_inputs(cfg: dict) -> bool:
    return there(cfg, "behaviour_board") and not mcu.chosen(cfg, "behaviour_board")


def outside_sections(cfg: dict) -> list[tuple]:
    """What a setup can have beside the recorder (engine/auxrec/outside.py), only where it has it."""
    out, hardware = [], cfg["hardware"]
    if there(cfg, "exchange"):
        out.append((BONSAI, ("hardware", "bonsai"), RESTART, [
            F(("hardware", "exchange"), "Exchange with another program", "choice", choices("exchange")),
            F(("bonsai", "from"), "Computers that may connect",
              tip="Names in the network, with ; between them. localhost: Bonsai on this computer. All others are refused."),
            F(("bonsai", "port"), "Port", "int", lo=1024, hi=65535, tip="The same as in CreateTcpClient in Bonsai. The firewall has to let it through."),
            F(("bonsai", "sends"), "Traces that Bonsai gets",
              tip="Their names as in the list Trace, with ; between them. all: every one. Start, stop and triggers are always told."),
            F(("bonsai", "every_ms"), "At least between two values of a trace", "float", lo=5, hi=60000, decimals=0, suffix=" ms"),
            F(("bonsai", "values"), "Values that Bonsai will send",
              tip="Names with ; between them, so that you can choose them as a trigger before Bonsai is open. Others are added as they come."),
            F(("bonsai", "events"), "Events that Bonsai will send", tip="Names with ; between them. An event is a pulse of 5 for 20 ms in its trace.")]))
    if harp_inputs(cfg) or str(hardware.get("valves")).startswith("harp"):
        out.append((HARP, ("hardware", "harp"), RESTART, [
            F(("hardware", "behaviour_board"), "Inputs of the board", "choice", choices("behaviour_board")),
            F(("harp", "port"), "Serial port", tip="As in the device manager, for example COM5. Its valves (Settings, Training) are at the same port."),
            F(("harp", "analog"), "Read its analog inputs", "bool", tip="Up to 1000 values a second, each of them in the file."),
            F(("harp", "encoder"), "Encoder at port 2", "choice", ENCODER),
            F(("harp", "poke_ms"), "Pause after a change of an input", "int", hi=LIMITS["poke_ms"][1], suffix=" ms", tip="A beam that flickers then gives one change, not many. 0: none."),
            F(("harp", "dio"), "Read the lines DIO0 to DIO2 of the ports", "bool"),
            *(f for k in range(2) for f in (
                F(("harp", f"camera{k}"), f"Triggers for camera {k}, at DO{k}", "choice", CAMERA, tip="The board gives them and tells the time of each one. In a recording they begin some ms after its start."),
                F(("harp", f"camera{k}_hz"), f"Rate of camera {k}", "int", lo=LIMITS["camera_hz"][0], hi=LIMITS["camera_hz"][1], suffix=" Hz",
                  tip="Triggers per second. The camera has to be able to follow"))),
            *(F(("harp", key), f"Copy of {words}", "choice", COPY, tip="The board gives the same signal at this output by itself, without the computer in between.") for key, words in COPIES.items()),
            F(("harp", "timestamp"), "Tell the time of its clock at port 2", "bool", tip="Serial pulses once a second, for a device that is not from Harp.")]))
    if str(hardware.get("valves")).startswith("harp"):
        out.append((HARP_OUT, ("harp",), RESTART, harp_outputs()))
    if mcu.chosen(cfg, "behaviour_board") or mcu.chosen(cfg, "valves"):
        out.append((MICRO, ("hardware", "microcontroller"), RESTART, micro_fields()))
    if others := [F(path, words, kind, tip=tip) for name, path, words, tip, kind in (
            ("labjack", ("labjack", "device"), "LabJack", "Serial number, IP address or name. Empty: the only one that is connected.", "text"),
            ("mcc", ("mcc", "device"), "Measurement Computing board", "Serial number. Empty: the only one that is connected.", "text"),
            ("ced", ("ced", "number"), "CED 1401", "Its number, if there are several. 0: the first one that is found.", "int"),
            ("ced", ("ced", "input_range_v"), "CED 1401: range of its inputs (± V)", "As set in the 1401 with the program Try1401 of CED: 5 or 10. A wrong one gives wrong volts.", "number"),
            ("ced", ("ced", "inputs"), "CED 1401: number of its inputs", "Only with an expansion. Empty: 16 of a Power1401, 4 of a Micro1401.", "number"),
            ("ced", ("ced", "clock_mhz"), "CED 1401: its clock H (MHz)", "Only for a 1401 that pyRIS does not know.", "number"),
            ("ced", ("ced", "library"), "CED 1401: library", "Path of use1401's library, if it is not where the software of CED puts it.", "text"),
            ("bpod", ("bpod", "port"), "Serial port of the Bpod", "As in the device manager, for example COM6. Close the Bpod software first.", "text")
    ) if any(str(hardware.get(kind)).startswith(name) for kind in ("valves", "analog_in"))]:
        out.append((OTHER, tuple(dict.fromkeys(f.path[0] for f in others)), RESTART, others))
    return out


def micro_fields() -> list:
    """An Arduino, Teensy, Pico or ESP32 with the firmware of pyRIS."""
    def field(key, words, kind, limits="", suffix="", tip="", **more):
        lo, hi = mcu.LIMITS[limits or key]
        return F(("microcontroller", key), words, kind, lo=lo, hi=hi, suffix=suffix, tip=tip, **more)

    return [
        F(("hardware", "behaviour_board"), "Inputs of the board", "choice", choices("behaviour_board")),
        F(("microcontroller", "port"), "Serial port", tip="As in the device manager, for example COM5. Its outputs (Settings, Training) are at the same port."),
        field("silence_s", "Without a word from pyRIS, all outputs off after", "float", suffix=" s", decimals=1, tip="The board does this by itself, for example if the computer stands still."),
        field("pause_ms", "Pause after each opening of an output", "float", suffix=" ms", decimals=1, tip="The board refuses an opening that comes sooner."),
        F(("microcontroller", "patterns"), "Outputs that go on and off while they are given",
          tip="For a tone, a dimmed light or a train of pulses: pin, how often and for how long, with ; between them, for example 5: 1000 Hz 50 %; 6: 20 Hz 5 ms."),
        F(("microcontroller", "inputs"), "Digital inputs", tip="Name and pin, with ; between them, for example Lick = 7; Beam = 8 pullup. pullup: with the resistor of the chip to its supply."),
        field("quiet_ms", "Pause after a change of an input", "int", suffix=" ms", tip="A beam that flickers then gives one change, not many. 0: none."),
        field("analog", "Number of analog inputs", "int", tip="From the first one on. Which pins these are is in docs/microcontrollers.md."),
        field("analog_hz", "Values of each analog input", "int", suffix=" a second"),
        F(("microcontroller", "encoder"), "Pins of an encoder", tip="Those of its signals A and B, for example 2, 3. Empty: none."),
        field("encoder_hz", "Values of the encoder", "int", suffix=" a second"),
        *(f for k in range(mcu.CAMERAS) for f in (
            F(("microcontroller", f"camera{k}"), f"Triggers for camera {k}", "choice", CAMERA, tip="The board gives them and tells the time of each one. In a recording they begin some ms after its start."),
            field(f"camera{k}_pin", f"Pin for camera {k}", "int", "pin"),
            field(f"camera{k}_hz", f"Rate of camera {k}", "float", "camera_hz", " Hz"),
            field(f"camera{k}_us", f"Length of a trigger of camera {k}", "int", "camera_us", " µs")))]


def harp_outputs() -> list:
    """How its lights, tones and motors are. When they come is set like for a valve, with their lines (Training page)."""
    def field(key, words, limits, suffix, tip="", **more):
        lo, hi = LIMITS[limits]
        return F(("harp", key), words, "int", lo=lo, hi=hi, suffix=suffix, tip=tip, **more)

    servo = "What the motor can take, from its data sheet. pyRIS refuses everything beyond. A servo motor gives no position back, so pyRIS cannot notice that it is blocked."
    out = [field("servo_shortest_us", "Servo motors, shortest pulse allowed", "servo_us", " µs", servo), field("servo_longest_us", "Servo motors, longest pulse allowed", "servo_us", " µs", servo)]
    for k in (2, 3):
        out += [field(f"servo{k}_rest_us", f"Servo{k} at rest", "servo_us", " µs", "Even numbers. It goes there when it is armed, after each time and with Stop."),
                field(f"servo{k}_out_us", f"Servo{k} when given", "servo_us", " µs", "Even numbers.")]
    for k in range(2):
        out += [field(f"led{k}_most_ma", f"LED{k}, highest current allowed", "led_most_ma", " mA", "What the LED can take, from its data sheet."), field(f"led{k}_ma", f"LED{k}, current", "led_ma", " mA")]
    out += [F(("harp", f"rgb{k}"), f"RGB{k}, colour", tip="Red, green and blue from 0 to 255, for example 0, 255, 0.") for k in range(2)]
    for k in range(4):
        out += [field(f"pwm{k}_hz", f"PWM{k}, frequency", "pwm_hz", " Hz"), field(f"pwm{k}_duty", f"PWM{k}, share of the time that it is high", "pwm_duty", " %")]
    out.append(field("servo_period_us", "Servo motors, period", "period_us", " µs", "20,000 µs for most motors."))
    return out


def sections(cfg: dict) -> list[tuple]:
    return [
        ("General", ("file_prefix", "raw_ending", "nwb", "vr_controller_file", "vr_stimulus_file", "min_free_disk_gb"), RESTART, [
             F(("vr_controller_file",), "File with the settings of the VR controller",
               tip="The VR controller on this computer writes it. The settings go into the .ach file. Empty: there is none."),
            F(("vr_stimulus_file",), "File with what the virtual reality shows",
              tip="The virtual reality on this computer writes it. A recording of the 2D tunnel or of sparse noise then gets a .vrd file. Empty: there is none."),
            F(("file_prefix",), "File name prefix"),
            *own_ending(cfg, ".lvd"),
            *nwb_file(cfg),
            F(("min_free_disk_gb",), "Tell when less is free on disk", "float", lo=0, hi=100000, decimals=0, suffix=" GB")]),
        ("Stimulation", ("hardware", "pulse_out", "sound_out"), RESTART, [
            F(("hardware", "pulse_out"), "Board with the stimulation lines", "choice", choices("pulse_out")),
            F(("pulse_out", "start_in"), "Input of the start trigger",
              tip=f"The same signal as {START_IN}, on a PFI input of the board with the stimulation lines, for example /Dev1/PFI0."),
            F(("hardware", "sound_out"), "Sound card", "choice", choices("sound_out")),
            F(("sound_out", "start_in"), "Input of the start trigger at the sound card", tip="A PFI input of the sound card, for example /Dev4/PFI0."),
            F(("sound_out", "highest_v"), "Highest voltage of a sound", "float", lo=0, hi=10, suffix=" V",
              tip="More is refused. It has to be what the amplifier and the speaker can take."),
            F(("hardware", "opto"), "The line of the opto laser is on this computer", "bool")]),
        ("Training", ("hardware",), RESTART, [
            F(("hardware", "valves"), "Board with the timed outputs", "choice", choices("valves"),
              tip="It times each pulse itself: for valves, lights or anything else. Lines, times and rules are on the Training page.")]),
        ("Triggers", ("traces",), RESTART, [
            F(("traces", "from"), "Computers whose data can start something here",
              tip="Their names in the network, with ; between them. There, Give the data has to be on (Settings, Triggers). localhost: other pyRIS programs on this computer. "
                  "Empty: only what this program records."),
            *share.fields()]),
        *outside_sections(cfg),
        ("Board", ("hardware", "analog_in"), RESTART, [
            F(("hardware", "analog_in"), "Board", "choice", choices("analog_in")),
            F(("analog_in", "device"), "Name in NI MAX"),
            F(RATE, "Sampling rate per channel", "float", lo=1, hi=1e6, suffix=" Hz", tip="Values per second of each channel. The board divides its highest rate among the channels"),
            F(("analog_in", "range_v"), "Input range (plus and minus)", "float", lo=0.1, hi=10, suffix=" V"),
            F(("analog_in", "terminal"), "Wiring of the inputs", "choice",
              [("RSE", "Against ground (RSE)"), ("NRSE", "Against AI SENSE (NRSE)"), ("DIFF", "Differential"),
               ("DEFAULT", "Default of the board")]),
            F(("analog_in", "buffer_s"), "Memory of the driver", "float", lo=1, hi=600, decimals=0, suffix=" s")])]


class AuxRecWindow(ListeningWindow):
    HERE = "aux"
    PAGES, PAGE_ICONS = PAGES, PAGE_ICONS
    TITLES = {"Record": "AuxRec", "VR": "VR", "Behaviour": "Behaviour cameras", "Settings": "Program settings"}
    FIRST_PAGE = "Record"
    DRAWN_S = 0.1
    DRAWING = 0.25  # of the time at most: on a slow computer the signals are drawn less often, and the window stays quick

    def __init__(self, engine, host=None):
        """host: the window with the page Auxiliary recorder (page.py) that shows this one."""
        leave_out = ("Log",) if host is None else OF_PROGRAM  # the log is on the page Devices
        self.PAGES, self.PAGE_ICONS = zip(*((p, i) for p, i in zip(PAGES, PAGE_ICONS) if p not in leave_out))
        super().__init__(engine, host)
        self.resize(1400, 900)
        self._auto = True  # listen as soon as the board is connected
        self._drawn = self._next_signals = 0.0
        page, self.system = Borders(SIDE, "columns"), SystemSettings("AuxRec")
        self.record_page = System(page, self.system)
        side = QtWidgets.QWidget()
        self.left = QtWidgets.QVBoxLayout(side)
        self.left.setContentsMargins(0, 0, 0, 0)
        self.left.setSpacing(SIZE["gap"])
        self._build_recording()
        self.left.addWidget(self._recordings_panel(), 1)
        page.add(side, 440)
        page.add(self._build_signals(), share=1)
        self.log = LogPanel(engine)
        self.stim = self.ephys.stim_page() if host is None else StimPage(engine)
        self.stim.parts_made.connect(self.detach.restore)
        self.stim_page = StimSystem(self, self.stim) if host is None else self.stim  # self.stim: its settings
        self.training = TrainingPage(engine)
        parts = self._sections()
        self.rate_tip = RateTip(engine, next(f for _, _, _, fields in parts for f in fields if f.path == RATE))
        below = {"Board": self.rate_tip, "General": theme.Status("idle", FILES_FOLLOW), "Triggers": share.State(engine.link_state)}
        self.traces_tip = below["Triggers"]
        self.outside_tips = {}
        for name, kind in ((BONSAI, "exchange"), (MICRO if mcu.chosen(self.cfg, "behaviour_board") else HARP, "behaviour_board")):
            if there(self.cfg, kind):
                below[name] = self.outside_tips[name] = share.State(lambda kind=kind: engine.outside.state(kind))
        if host is None:
            parts = [*parts, shared_part.SECTION, computers.SECTION, pages_part.SECTION]
            below[shared_part.NAME] = shared_part.SharedPart(self.cfg)
            below["Pages"] = pages_part.PagesPart(self)
            below["Computers"] = computers.ComputersPart(self.cfg, self.HERE)
        self.settings = SettingsPage(engine, sections=parts, check=self._check, parts=below)
        for changed in (self.settings.nav.currentRowChanged, self.page_list.opened):
            changed.connect(self.rate_tip.work_out)
            changed.connect(self.traces_tip.look)
        before = (QtWidgets.QWidget(), self.ephys) if host is None else ()  # images: never on this computer, so the page is empty and locked
        self.behaviour, self.sensory = (BehaviourPage(self), VRSystem(self, self.stim)) if host is None else (None, None)
        self.vr = self.sensory and self.sensory.vr
        self.channels = ChannelsPage(engine, self._channels_changed, own_page=host is None)
        own = (self.behaviour, self.stim_page, self.sensory, self.training, self.channels) if host is None else (self.stim, self.log)
        for w in (*before, self.record_page, *own, self.settings):
            self.pages.addWidget(w)
        self.page_list.opened.connect(self._page_changed)
        self.outer.addWidget(self._build_footer())
        if host is None:
            self.show_what_there_is()
        self._start()

    def show_what_there_is(self) -> None:
        """Without a device its page is not in the list; which ones there are is chosen on the page Devices."""
        self.page_list.hide_page("Stim", not self.stim._listed(), "devices")

    def done_share(self) -> None:
        """Nobody knows: a recording lasts as long as the start trigger."""

    def as_page(self) -> None:
        """Into the page Auxiliary recorder of another window."""
        as_page(self)

    # ------------------------------------------------------------------ parts of the window
    @property
    def words(self) -> tuple[str, str]:
        return "Aux", "Auxiliary recorder"

    def _sections(self) -> list[tuple]:
        return sections(self.cfg)

    def _build_toolbar(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.listen_btn = QtWidgets.QPushButton("Listen")
        set_kind(self.listen_btn, "primary")
        self.listen_btn.setIcon(icon("play", "on_accent"))
        self.listen_btn.setToolTip(f"Watch {START_IN} and record whenever it is high")
        self.listen_btn.clicked.connect(self._listen)
        self.stop_btn = QtWidgets.QPushButton("Stop listening")
        self.stop_btn.setIcon(icon("stop"))
        self.stop_btn.setToolTip(theme.STOP_LISTENING)
        self.stop_btn.clicked.connect(self._stop)
        lay.addWidget(self.listen_btn)
        lay.addWidget(self.stop_btn)
        self.state_label = theme.label("")
        lay.addWidget(self.state_label, 1)
        self.view_switch = ViewSwitch(self)
        lay.addWidget(self.view_switch)
        return w

    def _build_recording(self):
        g, r = self._group("This recording"), self.cfg["recorder"]
        self.trigger_state = theme.Status("idle", "")
        self.leader_state = theme.Status("idle", "")
        g.body.addWidget(self.trigger_state)
        g.body.addWidget(self.leader_state)
        self.signals_label = theme.label("", wrap=True)
        g.body.addWidget(self.signals_label)
        cells = []
        for key, words, tip in (("pre_s", "Before the signal", "So much from before the start trigger is saved too"),
                                ("post_s", "After the signal", "So long the recording goes on after the trigger has ended")):
            box = QtWidgets.QDoubleSpinBox()
            box.setToolTip(tip)
            box.setRange(0, LONGEST_S)
            box.setSingleStep(0.5)
            box.setSuffix(" s")
            box.setValue(float(r[key]))
            box.valueChanged.connect(lambda v, key=key: r.update({key: v}))
            setattr(self, key, box)
            cells.append(theme.form_field(words, box))
        before = group("Recording", theme.side_by_side(*cells))
        self._add_folder(before.body, str(self.cfg["save_folder"]), g.body)
        self.system.add("Recording", before)
        self._build_display()

    def _build_display(self):
        shown = self.cfg["display"]
        self.seconds = QtWidgets.QDoubleSpinBox()
        self.seconds.setToolTip(theme.LIVE_SECONDS)
        self.seconds.setRange(1, 60)
        self.seconds.setDecimals(0)
        self.seconds.setSuffix(" s")
        self.seconds.setValue(float(shown["seconds"]))
        self.seconds.valueChanged.connect(self._seconds_changed)
        self.live_boxes = [LiveBox(self.cfg, self._live_changed) for _ in range(2)]  # in the settings, and above the signals
        self.limits = Limits(self.cfg)
        self.system.add("Display", group("Display", theme.side_by_side(theme.form_field("Duration to show", self.seconds), self.live_boxes[0])),
                        group("Limits of each signal", self.limits))

    def _build_signals(self):
        g = theme.Panel("Signals")
        top = QtWidgets.QHBoxLayout()
        self.shown_label = theme.label("")
        top.addWidget(self.live_boxes[1])
        top.addStretch(1)
        top.addWidget(self.shown_label)
        g.body.addLayout(top)
        self.graphs = TimedGraphs()
        self.none_shown = theme.label("No channel is ticked to be shown. Tick Show on the Channels page.")
        self.not_live = theme.label("Live traces are off. The signals are recorded all the same.")
        g.body.addWidget(self.none_shown)
        g.body.addWidget(self.not_live)
        g.body.addWidget(self.graphs, 1)
        g.body.addStretch(0)
        self._make_plots()
        return g

    @property
    def live(self) -> bool:
        return bool(self.cfg["display"].get("live_traces", True))

    def _live_changed(self, on: bool) -> None:
        self.cfg["display"]["live_traces"] = on
        for box in self.live_boxes:
            box.setChecked(on)
        self._next_signals = 0.0
        self._show_graphs()

    def _seconds_changed(self, seconds: float) -> None:
        self.cfg["display"]["seconds"] = seconds
        self._show_graphs()

    def _show_graphs(self) -> None:
        """The plots, or why there are none."""
        self.none_shown.setVisible(not self.shown)
        self.not_live.setVisible(bool(self.shown) and not self.live)
        self.graphs.setVisible(bool(self.shown) and self.live)
        self.shown_label.setText(f"Last {self.seconds.value():g} s, volts")

    def _make_plots(self):
        """One for each channel that is ticked to be shown."""
        self.graphs.clear()
        self.lines = []
        self.shown = [k for k, c in enumerate(self.cfg["channels"]) if c.get("show", True)]  # the channel of each plot
        self.limits.show_channels([self.cfg["channels"][k] for k in self.shown])
        self._show_graphs()
        for row, k in enumerate(self.shown):
            c = self.cfg["channels"][k]
            p = self.graphs.addPlot(row=row, col=1)
            words = [START_IN, c["name"]] if c["name"] == self.cfg["trigger"]["channel"] else [c["name"]]
            if not saves(self.cfg, c):
                words.append("not saved")
            self._name(self.graphs, row, words, len(self.shown) <= TWO_LINES)
            p.setMouseEnabled(x=False, y=False)
            p.setMenuEnabled(False)
            p.hideButtons()
            p.getAxis("left").setWidth(48)
            p.getAxis("left").setStyle(maxTickLevel=0)
            if k != self.shown[-1]:
                p.hideAxis("bottom")
            else:
                p.setLabel("bottom", "Time (s)")
            line = p.plot(pen=theme.signal_pen(k), skipFiniteCheck=True)  # a wider one takes a second with noisy signals
            line.setDownsampling(auto=True, method="peak")
            self.lines.append((p, line))
        self._room_for_names(self.graphs)

    def _name(self, graphs, row: int, words: list, two_lines: bool = True) -> None:
        """What is drawn, beside its plot: the height is for the signal. two_lines: the first of the words, and below it the others."""
        lines = [words[0], ", ".join(words[1:])] if two_lines and len(words) > 1 else [", ".join(words)]
        short = self.fontMetrics().elidedText
        name_beside(graphs, row, "<br>".join(escape(short(w, QtCore.Qt.TextElideMode.ElideRight, NAMES_PX)) for w in lines), ", ".join(words))

    @staticmethod
    def _room_for_names(graphs) -> None:
        lay = graphs.ci.layout
        lay.setColumnFixedWidth(0, NAMES_PX)
        lay.setHorizontalSpacing(4)
        lay.setVerticalSpacing(4)

    def _check(self, cfg: dict) -> None:
        """Of the settings, before they are saved. What another board can do is only known once it is connected."""
        self.engine.check(cfg)
        same = all(cfg[a].get(b) == self.cfg[a].get(b) for a, b in (("hardware", "analog_in"), ("analog_in", "device")))
        if same and (problem := self.engine.rate_problem(len(self.cfg["channels"]), float(cfg["analog_in"]["sample_rate_hz"]))):
            raise ValueError(problem)
        wrong = problems(cfg["harp"]) if harp_inputs(cfg) else []
        if mcu.chosen(cfg, "behaviour_board") or mcu.chosen(cfg, "valves"):
            wrong += mcu.problems(cfg["microcontroller"])
        if str(cfg["hardware"].get("valves")).startswith("harp"):
            wrong += output_problems(cfg["harp"])
        if wrong:
            raise ValueError(wrong[0])

    def _channels_changed(self, sections: dict | None):
        """The engine uses other channels now. sections: what was saved of them, None if that failed."""
        self._make_plots()
        self.training.refresh()
        if sections and self.cfg.get("_profile"):  # they are in the profile already
            self._kept.update(copy.deepcopy(sections))
        self._show_profile()

    def _build_footer(self):
        self.f_board, self.f_rate, self.f_disk = (theme.label("–", "numbers") for _ in range(3))
        return self._numbers_bar({"Board": self.f_board, "Rate per channel": self.f_rate, "Disk free": self.f_disk})[0]

    def _system(self):
        """The open page, if it has a viewer and settings."""
        i = self.pages.currentIndex()
        page = self.detach.page_parts[i] if i < len(self.detach.page_parts) else self.pages.widget(i)
        return page if isinstance(page, System) else getattr(page, "system_shown", None)

    # ------------------------------------------------------------------ what the user does
    def _params(self):
        """Every input writes its setting at once."""

    def _listen(self):
        if self.engine.device is None:
            self._auto = True
            self.engine.connect()
            return
        try:
            self.engine.listen()
        except Exception as error:
            self._problem(error)

    # ------------------------------------------------------------------ display
    def _tick(self):
        e, now = self.engine, time.monotonic()
        state = e.state
        if self._auto and not e.starting:
            self._auto = False
            if e.device is not None:
                self._listen()
        busy = state in ("live", "recording")
        self.listen_btn.setEnabled(state == "idle")
        self.listen_btn.setText("Listen" if e.device is not None or e.starting else "Connect")
        self.stop_btn.setEnabled(busy)
        for w in (self.folder_edit, self.folder_edit.browse):
            w.setEnabled(state != "recording")
        if self._new_log_entries():
            self.log.refresh()
        self._show_list()
        self.view_switch.follow(self._system())
        words = {"starting": ("busy", "Connecting"), "live": ("idle", "Listening, not saving"),
                 "recording": ("active", "Recording")}
        self._show_state(*words.get(state, ("error", "Board not connected") if e.device is None else ("idle", "Not listening")))
        last = e.recordings[-1] if e.recordings else None
        if state == "recording":
            number, name, saved = e.current_stack_id(), e.current_name(), f"{e.saved_s:.1f} s saved"
        elif last:
            number, name, saved = last["stack_id"], f"Last: {last['base']}", f"{last['seconds']:.1f} s"
        else:
            number, name, saved = None, "", ""
        self.rec_name.set(name, () if number is None else (number,))
        self.counter.setText(saved)
        self._show_clock(e.saved_s if state == "recording" else 0)
        if now - self._drawn > self.DRAWN_S:
            self._drawn = now
            self._draw(busy)
            self.stim_page.update_state()
            if self.sensory is not None:
                self.sensory.update_state()
            self.training.update_state()
            if seen(self.channels) and self.live_view.due("channels"):
                self.channels.update_state()
        if now - self._disk_t > 2:
            self._disk_t = now
            self._show_slow()

    def _draw(self, busy):
        name, limit = self.cfg["trigger"]["channel"], float(self.cfg["trigger"]["threshold_v"])
        draws = self.live and seen(self.record_page) and (self.record_page.viewer.isVisible() or getattr(self.record_page, "parts_out", 0) > 0)
        t, v = self.engine.latest(self.seconds.value() if draws else 1.0) if busy else ((), ())
        if not len(t):
            self.trigger_state.set("idle", f"{START_IN}: not watched")
            return
        k = [c["name"] for c in self.cfg["channels"]].index(name)
        high = v[-1, k] > limit
        self.trigger_state.set("active" if high else "idle", f"{START_IN}: {'high' if high else 'low'}")
        began = time.perf_counter()
        if not draws or began < self._next_signals:
            return
        for c, (plot, line) in zip(self.shown, self.lines):
            line.setData(t, v[:, c])
            if (held := fixed(self.cfg, self.cfg["channels"][c])) is None:
                self._fit(plot, float(v[:, c].min()), float(v[:, c].max()))
            else:
                plot.setXRange(-self.seconds.value(), 0, padding=0)
                plot.setYRange(*held, padding=0)
        done = time.perf_counter()
        self._next_signals = done + (done - began + self.graphs.took) * (1 / self.DRAWING - 1)

    def _fit(self, plot, low: float, top: float, least: float = 0.05):
        """least: noise of a signal that stands still is not blown up."""
        room = max(0.05 * (top - low), least)
        plot.setXRange(-self.seconds.value(), 0, padding=0)
        plot.setYRange(low - room, top + room, padding=0)

    def _show_slow(self):
        e = self.engine
        self.leader_state.set(*e.leader_state())
        n = sum(saves(self.cfg, c) for c in self.cfg["channels"])
        self.signals_label.setText(f"{n_channels(n)} saved at {e.rate:,.0f} Hz")
        self.f_board.setText(e.label or "–")
        self.f_rate.setText(f"{e.rate:,.0f} Hz")
        self._show_room(bool(self.cfg["save_folder"]))
        self._show_profile()
