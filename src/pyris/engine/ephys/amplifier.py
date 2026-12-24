"""An amplifier for patch clamp that tells its settings: the mode, which signal is at which output with which gain, and what 1 V at the input for the
command gives. No Qt in here.

Without it all of this is entered by hand, and a gain that was turned but not entered gives wrong numbers without anybody noticing. pyRIS only
listens: the amplifier is set where it always is, in the maker's program or at its front.

    primary output ----> input of the board named by amplifier.primary     In voltage clamp usually the current, in current clamp the potential:
    secondary output --> input of the board named by amplifier.secondary   the two channels of the cell find their signal by themselves
"""

from __future__ import annotations

import threading
from typing import NamedTuple

from ... import drivers
from ..device import Driver

AMPLIFIER: dict = {
    "primary": "ai0",  # inputs of the board to which the two outputs are wired
    "secondary": "ai1",
    "channel": 1,  # of an amplifier with several headstages
    "serial": "",  # only needed if there are several amplifiers
}
# of cfg["patch"]: units of the channel, and the names of the signals that it can be, best first
SIGNALS = {"vm": ("mV", ("Membrane Potential", "Pipette Potential")), "im": ("pA", ("Membrane Current", "Command Current"))}
PER_V = {"current": ("pA", "pa_per_v"), "voltage": ("mV", "mv_per_v")}


class Output(NamedTuple):
    signal: str
    units: str  # mV or pA; as the amplifier says for anything else
    per_volt: float  # units for 1 V at a gain of 1
    gain: float
    filter_hz: float  # low-pass


class Told(NamedTuple):
    mode: str  # current | voltage
    zero: bool  # I = 0: current clamp without any command
    primary: Output
    secondary: Output
    command: float  # pA or mV for 1 V at the input for the command. 0: it is off


class AmplifierDevice(Driver):
    """All methods are called in the thread of the Amplifier."""

    def __init__(self, cfg: dict, **_):
        self.cfg, self.a = cfg, cfg["amplifier"]

    def open(self) -> str:
        """Find the amplifier. Changes nothing at it. Returns its name."""
        raise NotImplementedError

    def told(self) -> Told:
        """As it is now. RuntimeError with the reason if that is not known."""
        raise NotImplementedError

    def close(self) -> None:
        pass


def has_one(cfg: dict) -> bool:
    return "amplifier" in drivers.kinds(cfg)


def check(cfg: dict) -> None:
    """ValueError with the reason when these settings cannot be used."""
    if not has_one(cfg):
        return
    a, p = cfg["amplifier"], cfg["patch"]
    wired = {str(a[k]).strip() for k in ("primary", "secondary")}
    used = {str(c["input"]).strip() for c in cfg["channels"] if c["name"] in (p["vm"], p["im"])}
    entered = "" not in wired | used  # if not, a real board is not opened (device.missing)
    if entered and len(wired) < 2:
        raise ValueError("The primary and the secondary output of the amplifier need an input of the board each.")
    if entered and used != wired:
        raise ValueError(f"The channels {p['vm']} and {p['im']} need the two inputs to which the amplifier is wired: {' and '.join(sorted(wired))}.")
    if not isinstance(a["channel"], int) or not 1 <= a["channel"] <= 15:
        raise ValueError("The channel of the amplifier is a whole number from 1 on.")


def fit(cfg: dict, told: Told) -> tuple[list, dict, list]:
    """(channels, command, what is wrong): the settings with what the amplifier tells."""
    entered = all(str(cfg["amplifier"][k]).strip() for k in ("primary", "secondary"))
    outputs = {str(cfg["amplifier"][k]).strip() if entered else k: getattr(told, k) for k in ("primary", "secondary")}
    at, wrong = {}, []
    for key, (units, signals) in SIGNALS.items():
        at[key] = next((i for s in signals for i, o in outputs.items() if o.signal == s and o.units == units), None)
    rest = [i for i in outputs if i not in at.values()]
    new = {}
    for key in SIGNALS:
        name, i = cfg["patch"][key], at[key]
        if i is None:
            i = rest.pop(0)
            wrong.append(f"The amplifier gives {outputs[i].signal} and not the signal for {name}")
            new[name] = {"input": i}
        else:
            new[name] = {"input": i, "per_volt": outputs[i].per_volt, "gain": outputs[i].gain}
    for n in new.values():
        if not entered:
            n["input"] = ""
    channels = [{**c, **new.get(c["name"], {})} for c in cfg["channels"]]
    return channels, {**cfg["command"], "mode": told.mode, PER_V[told.mode][1]: told.command}, wrong


def words(told: Told) -> str:
    """In short, for the window, the log and the events."""
    units = PER_V[told.mode][0]
    mode = "I = 0" if told.zero else "Current clamp" if told.mode == "current" else "Voltage clamp"
    gains = ", ".join(f"{o.signal} x{o.gain:g}" for o in (told.primary, told.secondary))
    return f"{mode}, {gains}, command {f'{told.command:g} {units}/V' if told.command else 'off'}"


class Amplifier:
    """Asks the driver all the time, in a thread of its own. told: what the amplifier said last, None while it does not answer (error: why)."""

    LOOK_S = 0.05
    AGAIN_S = 2.0  # until it is looked for again

    def __init__(self, cfg: dict, said, tell):
        """said(told): something is different now; False: cannot be used yet, it is told again. tell(text, level): for the log."""
        self.cfg, self._said, self._tell = cfg, said, tell
        self.simulated = drivers.is_simulated(cfg, "amplifier")
        self.told: Told | None = None
        self.label = self.error = ""
        self.device = None
        self._over = threading.Event()
        self._thread = threading.Thread(target=self._run, name="amplifier", daemon=True)
        self._thread.start()

    @property
    def starting(self) -> bool:
        return self.told is None and not self.error

    def _run(self):
        wait = 0.0
        while not self._over.wait(wait):
            wait = self.LOOK_S
            try:
                if self.device is None:
                    self.device, self.label, _ = drivers.connect(self.cfg, "amplifier")
                told = self.device.told()
                if told != self.told and self._said(told):
                    self.told, self.error = told, ""
            except Exception as error:
                self.told, wait = None, self.AGAIN_S
                if str(error) != self.error:
                    self.error = str(error) or type(error).__name__
                    self._tell(f"Amplifier: {self.error}", "ERROR")
                self._drop()
        self._drop()

    def _drop(self):
        device, self.device = self.device, None
        if device is not None:
            try:
                device.close()
            except Exception as error:
                self._tell(f"Amplifier: {error}", "WARN")

    def close(self) -> None:
        self._over.set()
        self._thread.join(timeout=5)
