"""What the drivers of the ephys page have in common: boards for patch clamp (drivers/patch/), boards with headstages for electrodes
(drivers/electrodes/), and the digital lines of an NI board beside the latter (drivers/lines/)."""

from __future__ import annotations

import copy
import math

import numpy as np

from ... import drivers
from ..device import Driver
from ..sampling import InputLimits
from ..stim.precision import BoardLimits
from . import amplifier
from .settings import ELECTRODES, input_of

CATCH_UP_S = 0.02  # at most so much is read at once by a program that is late
SIMULATED_SCALE = {"mV": 100.0, "pA": 1000.0}  # units per V at the inputs
GROUND = "ground"  # in a shunt, in place of another electrode: the ground of the headstage, or the reference
OPEN_F = 30e-12  # farad: with nothing at an input only wires are left, a smaller capacitor. The chip itself has 12 pF (data sheet of the RHD2000)


def is_open(ohm: float, hz: float) -> bool:
    """Is this impedance as high as that of an input without an electrode?"""
    return 2 * math.pi * hz * OPEN_F * ohm > 1


class EphysBoard(Driver):
    """What is read: one stream of samples from one clock."""

    digital = 0  # number of digital inputs, up to 16. If there are any, read() gives one column more at the end: bit 0 is line 1
    source = stream = ""  # as Open Ephys calls them in the .oebin file; empty: the name of the board
    lost = 0  # samples that the board has left out since start(). They are filled with the last ones, so that the time stays right
    silent = False  # does the board say that its headstage does not answer? What it sends for the electrodes is then not measured
    rate = 0.0
    block = 1  # so many samples are read at once. May be changed while sampling
    sends = 0  # so many come at once from a board for which that has to be set before it starts

    def due(self, waiting: int) -> int:
        """How many samples to read now: a block, or all that wait if the program is late, so that it catches up."""
        return max(self.block, min(int(waiting), round(CATCH_UP_S * self.rate)))

    def open(self) -> str:
        """Find the board, outputs low. Returns its name."""
        raise NotImplementedError

    def limits(self) -> tuple[BoardLimits | None, InputLimits | None]:
        """What it can do for a command at an analog output, and at its analog inputs. None: there are none, or it is not open yet."""
        return None, None

    def per_bit(self, channel: dict) -> float:
        """Units of the channel for 1 in the file."""
        raise NotImplementedError

    def sample_at(self, seconds: float) -> int | None:
        """The sample that was taken at this time, by time.perf_counter(). None: this board does not know."""
        return None

    def place(self, channel: dict) -> dict:
        """What else the description of the raw data says about this channel: where on the probe its electrode is, if the board knows it."""
        return {}

    def start(self) -> None:
        """Start sampling."""
        raise NotImplementedError

    def read(self) -> np.ndarray:
        """The next samples [samples x channels], int16, or as settings.sample_type() says; waits for them."""
        raise NotImplementedError

    def markers(self) -> list[tuple[int, str, str]]:
        """What came with the samples since the last time: (sample, type, text). In a file as it came."""
        return []

    def now(self) -> int:
        """How many samples the board has taken since start()."""
        raise NotImplementedError

    def leader(self) -> dict | None:
        """Simulated only: in place of the main program's file on the NAS."""
        return None

    def stop(self) -> None:
        """Outputs off, no sampling. Every step is done, also after one that failed."""
        raise NotImplementedError

    def close(self) -> None:
        self.stop()


class Outputs:
    """Digital pulses that are prepared beforehand, and the start trigger for other programs."""

    def arm(self, output: str, delay_s: float, width_s: float, count: int, frequency_hz: float) -> None:
        """Prepare pulses, so that fire() is quick."""
        raise NotImplementedError

    def fire(self, output: str) -> int:
        """Give the pulses that were prepared. An error if the last ones are still running. Returns the sample at which the board was right
        after the start, if it is the one that samples."""
        raise NotImplementedError

    def ready(self) -> None:
        """Called again and again when nothing has to be answered at once: what was given is prepared for the next time."""

    def disarm(self) -> None:
        """All pulse outputs low, nothing prepared any more."""
        raise NotImplementedError

    def start_line(self, high: bool) -> None:
        """The start trigger for other programs."""
        raise NotImplementedError


class PatchBoard(EphysBoard, Outputs):
    """One board that samples the inputs, gives the command to the amplifier, and gives digital pulses.

    Everything runs on the clock of the board: a waveform for the command has one value for each sample of the inputs, or more of them, which then
    come from the same oscillator. Only the start of a waveform or of pulses is given by the program; both then say at which sample the
    board was. What was really given is recorded with the readback channel, and pulses with an input that they are wired to."""

    RANGE = 32000  # numbers for the range of the inputs: the rest up to 32767 is for the little more that a board measures

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        p = cfg["patch"]
        self.rate = float(p["sample_rate_hz"])  # start() puts the rate here that the board really has
        self.block = max(1, round(self.rate * float(p["block_ms"]) / 1000))
        self.step = float(p["range_v"]) / self.RANGE  # V for 1 in the file
        self.rest = float(cfg.get("_rest", 0.0))  # V of the command after open() and after stop(): not 0 if a cell is held while listening begins again
        self.label = self.title

    def units_per_volt(self, channel: dict) -> float:
        """At the input, without the gain. A simulated board does not need the sensitivity of the amplifier to be known."""
        value = channel.get("per_volt")
        if value is None:
            if not self.simulated:
                raise RuntimeError(f"Units per volt of the channel {channel['name']} are not entered.")
            value = SIMULATED_SCALE.get(channel["units"], 1.0)
        return float(value)

    def per_bit(self, channel: dict) -> float:
        return self.step * self.units_per_volt(channel) / float(channel["gain"])

    def hold(self, volts: float) -> None:
        """A constant command. Ends a waveform."""
        raise NotImplementedError

    def prepare(self, volts: np.ndarray, hz: float) -> None:
        """Make everything ready for play() of this very array, so that it starts at once. Until then the command stays as it is. Ends a waveform."""

    def play(self, volts: np.ndarray, hz: float, again: bool = False) -> int:
        """Start a waveform for the command, once or again and again, while sampling. hz: its values per second, `rate` or more. Ends one that is running.
        The last value of it stays. Returns the sample of the inputs at which the board was right after the start."""
        raise NotImplementedError

    def failed(self) -> str:
        """Why the board has given up a waveform before its end, empty if it has not. The command then stays at the value that it had."""
        return ""


class ElectrodeBoard(EphysBoard):
    """A board with headstages: amplifiers beside the electrodes that send numbers. What 1 in the file means is a property of the chip."""

    opens_s = 60  # it may take so long to open
    channels: tuple = ()  # that a new setup gets with this board; empty: those of the settings
    analog = 8  # how many analog inputs it has
    can_measure = False  # impedances
    finds_shunts = True  # when it measures them
    can_stimulate = False
    # What the stimulator says about the samples of the last read(), one bit for each site that was loaded: is the current on; did the voltage not
    # suffice for it. None: nothing is loaded
    current: np.ndarray | None = None
    weak: np.ndarray | None = None

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        e = cfg["electrodes"]
        self.rate = float(e["sample_rate_hz"])  # open() puts the rate here that the board really has
        self.block = max(1, round(self.rate * float(e["block_ms"]) / 1000))
        self.label = self.title
        self.inputs = [input_of(c) for c in cfg["channels"]]
        self.lines = None  # the LineBoard of this setup, if there is one: what is wired to a simulated board

    def about(self) -> dict:
        """What the board has set and found: {"headstages": [words], "low_hz", "high_hz", "dsp_hz"}, for the window and the settings file. What it does not
        tell is not in it. "electrodes": {headstage: how many}, for the button Usual channels, if not every headstage has the same."""
        raise NotImplementedError

    def no_lfp(self) -> None:
        """For the boards without a probe that gives its LFP band by itself."""
        self.only_usual()
        if any(kind == "lfp" for kind, _, _ in self.inputs):
            raise RuntimeError("This board has no LFP band of its own (lfp). It is in the signal of the electrode.")

    def only_usual(self) -> None:
        """For the boards that have electrodes and analog inputs only."""
        for c, (kind, _, number) in zip(self.cfg["channels"], self.inputs):
            if kind not in ("amp", "dc", "lfp", "adc"):
                raise RuntimeError(f"Channel {c['name']}: this board has no input {c['input']}. A SpikeGadgets unit has such ones.")
            if kind == "adc" and number > self.analog:
                raise RuntimeError(f"Channel {c['name']}: this board has the analog inputs ADC1 to ADC{self.analog}, not {c['input']}.")

    def impedances(self, hz: float) -> tuple[dict, list]:
        """{input: (ohm, degrees; None: the board does not tell)}, and the shunts: [(input, the other input or GROUND, how much of the voltage of one is also at the other, 0 to 1)].
        Only while not sampling."""
        raise RuntimeError("This board cannot measure impedances.")

    def load(self, programs: list) -> None:
        """Get the stimulator ready for these sites (electrical.Program), and only for these. Nothing runs before its trigger. Only while not
        sampling."""
        if programs:
            raise RuntimeError("This board cannot stimulate.")

    def switch(self, site: int, on: bool) -> None:
        """The trigger of the site with this number."""
        raise NotImplementedError

    def halt(self) -> None:
        """No current any more, at once, and all triggers off. What is loaded stays."""
        raise NotImplementedError


def usual_channels(name: str) -> list[dict]:
    """The channels of a new setup with this board: a device, a driver, or none yet."""
    device = drivers.devices("electrodes").get(name)
    if device and device.electrodes:
        return [{"name": n, "input": f"EEG{k}", "units": "uV"} for k, n in enumerate(device.electrodes, 1)]
    driver = device.driver if device else name
    return copy.deepcopy(list(driver in drivers.drivers("electrodes") and drivers.load("electrodes", driver).channels or ELECTRODES["channels"]))


class LineBoard(Driver, Outputs):
    """Digital lines of an NI board beside a board for electrodes: start trigger in and out, the pulse for aligning, prepared pulses."""

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.label = self.title
        self.device = None  # the board for electrodes, for the simulated lines

    def open(self) -> str:
        """Find the board, all outputs low. Returns its name."""
        raise NotImplementedError

    def start_in(self) -> bool:
        """Is "pyRIS start trigger in" high now?"""
        raise NotImplementedError

    def sync(self, high: bool) -> None:
        """The pulse that is recorded here and by the auxiliary recorder, to align the two."""
        raise NotImplementedError

    def stop(self) -> None:
        """Everything low. Every step is done, also after one that failed."""
        raise NotImplementedError

    def close(self) -> None:
        self.stop()


def pulse_output(cfg: dict, name: str) -> dict:
    return next(o for o in cfg["pulse_outputs"] if o["name"] == name)


def missing(cfg: dict) -> list[str]:
    """What has to be entered before a real board may be used. Never guessed."""
    p, tells = cfg["patch"], amplifier.has_one(cfg)
    out = [] if str(p["device"]).strip() else ["the name of the board"]
    out += [f"the input of the channel {c['name']}" for c in cfg["channels"] if not str(c.get("input") or "").strip()]
    out += [f"units per volt of the channel {c['name']}" for c in cfg["channels"]
            if c.get("per_volt") is None and not (tells and c["name"] in (p["vm"], p["im"]))]
    out += [f"units per volt of the command ({k})" for k in ("pa_per_v", "mv_per_v") if cfg["command"][k] is None and not tells]
    if not cfg["command"]["output"]:
        out.append("the output for the command")
    if tells and not all(str(cfg["amplifier"][k]).strip() for k in ("primary", "secondary")):
        out.append("the inputs that get the two outputs of the amplifier")
    return out
