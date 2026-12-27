"""Defaults of a setup with fibre photometry on a point detector, and what makes settings unusable.

It is an auxiliary recorder (../auxrec/settings.py) with lights. Wiring of the lights is in `lights`, how they are used in `photometry`.
"""

from __future__ import annotations

import copy
import math

from ... import drivers
from ..auxrec import settings as auxrec
from ..config import DEFAULTS
from ..laser import shutter_ms

PHOTOMETRY: dict = {
    **copy.deepcopy(auxrec.AUXREC),
    "hardware": {"analog_in": "simulated", "modulation": "simulated"},  # ni | simulated, both or none
    # In the order in which they are lit. As many as the board has outputs.
    "lights": [
        {"name": "405 nm",
         "wavelength_nm": 405,
         "control": True,  # does not follow the activity: the others are corrected with it. One at most
         "output": "ao0",  # to the modulation input of the light
         "channel": "Laser405",  # the recorded copy of this output, one of the channels
         "device": "",  # a laser in devices/ whose power pyRIS sets. Empty: its power is set by hand
         "com_port": "",
         "max_power_mw": 50.0,  # more is refused
         # Only if a shutter in its beam switches it, not the light itself: from the edge of the output until the light is full, or gone.
         # Measured at the setup. Needed for a `device` that is switched by a shutter (Cobolt 561).
         "shutter_open_ms": 0.0, "shutter_close_ms": 0.0},
        {"name": "561 nm", "wavelength_nm": 561, "control": False, "output": "ao1", "channel": "Laser561", "device": "", "com_port": "",
         "max_power_mw": 50.0},
    ],
    "modulation": {
        "device": "Dev1",
        "sample_rate_hz": 10000.0,  # of the outputs: steps of 0.1 ms
        "high_v": 5.0,  # the light is on
    },
    "photometry": {
        "detector": "FiberPhotometry",  # the channel of the detector
        "on_ms": 10.0,  # each light, once in a round
        "gap_ms": 5.0,  # all dark, after each light
        "settle_ms": 2.0,  # left out after each change, for the detector
        "threshold_v": 2.5,  # a copy above it: its light is on
        "power_mw": {},  # name of the light -> power, for those with a `device`
    },
    "channels": [
        copy.deepcopy(auxrec.AUXREC["channels"][0]),
        {"name": "FiberPhotometry", "input": "ai1", "values": "[-10:0.1:10]", "key": "analog",
         "description": "Fiber photometry detector output; demultiplex with Laser405/Laser561"},
        {"name": "Laser405", "input": "ai2", "values": "[0 5]", "key": "[off,on]", "description": "405 nm digital modulation command (control)"},
        {"name": "Laser561", "input": "ai3", "values": "[0 5]", "key": "[off,on]", "description": "561 nm digital modulation command (excitation)"},
    ],
}
LIGHT = {"shutter_open_ms": 0.0, "shutter_close_ms": 0.0, "name": "", "wavelength_nm": 0, "control": False, "output": "", "channel": "", "device": "", "com_port": "", "max_power_mw": 50.0}
USED = 1  # sample that has to be left of each pulse and gap in the worst case, usually it is one more
HIGHEST_V = 5.0  # what a digital modulation input takes


def settle_samples(cfg: dict, rate: float) -> int:
    return max(1, math.ceil(float(cfg["photometry"]["settle_ms"]) * rate / 1000 - 1e-9))


def laser_settings(light: dict) -> dict:
    """The `laser` section for this light, as the drivers of lasers want it, with what its device says."""
    laser = {**copy.deepcopy(DEFAULTS["laser"]), **{k: light.get(k, LIGHT[k]) for k in
                                                   ("name", "com_port", "max_power_mw", "shutter_open_ms", "shutter_close_ms")}}
    cfg = {"laser": laser, "hardware": {"laser": light.get("device")}}
    drivers.apply(cfg, str(light.get("device") or ""))
    return {**cfg["laser"], "name": light.get("name") or laser["name"]}


def laser_cfg(cfg: dict, light: dict) -> dict:
    """The settings of a setup that has this light as its laser, for drivers.connect() and for the checklist of an untested one."""
    return {"laser": laser_settings(light), "hardware": {"laser": light["device"]}, "_simulate": drivers.is_simulated(cfg, "modulation"),
            "_path": cfg.get("_path")}


def lags_ms(light: dict) -> tuple[float, float]:
    """How long after its output the light is full, and gone. (0, 0) without a shutter; ValueError if one was not measured."""
    laser = laser_settings(light)
    if laser["shutter_open_ms"] or laser["shutter_close_ms"]:
        laser["switched_by"] = "shutter"
    return shutter_ms(laser)


def lags(cfg: dict, rate: float) -> list[tuple[int, int]]:
    """lags_ms of each light in samples."""
    return [tuple(math.ceil(ms * rate / 1000 - 1e-9) for ms in lags_ms(light)) for light in cfg["lights"]]


def least_ms(cfg: dict, rate: float) -> dict:
    """Shortest time on and dark that every light can do."""
    least, times = shortest_ms(cfg, rate), [lags_ms(light) for light in cfg["lights"]]
    own = [laser_settings(light)["min_pulse_us"] / 1000 for light in cfg["lights"] if light.get("device")]
    return {"on_ms": max(least + max(t[0] for t in times), *own, 0.0), "gap_ms": least + max(t[1] for t in times)}


def shortest_ms(cfg: dict, rate: float) -> float:
    """Of a pulse and of a gap, so that enough samples are left: the last one is not used, and the clocks of the two boards can cost one more."""
    return (settle_samples(cfg, rate) + 2 + USED) * 1000 / rate


def places(cfg: dict) -> tuple[int, list[int]]:
    """Number of the detector's channel, and of the copy of each light."""
    names = [c["name"] for c in cfg["channels"]]
    return names.index(cfg["photometry"]["detector"]), [names.index(light["channel"]) for light in cfg["lights"]]


def check(cfg: dict, simulated: bool = False) -> None:
    """ValueError with the reason when these settings cannot be used. simulated: see auxrec.check."""
    auxrec.check(cfg, simulated)
    lights, p, m = cfg["lights"], cfg["photometry"], cfg["modulation"]
    names = [c["name"] for c in cfg["channels"]]
    if (cfg["hardware"]["analog_in"] == "simulated") != (cfg["hardware"]["modulation"] == "simulated"):
        raise ValueError("The board of the inputs and the board of the lights have to be both real or both simulated.")
    if not lights:
        raise ValueError("There is no light.")
    for what, words in (("name", "name"), ("output", "output"), ("channel", "recorded copy")):
        values = [str(light.get(what) or "").strip().lower() for light in lights]
        if what == "output" and simulated:  # an output that nobody has entered yet does not matter
            values = [v for v in values if v]
        elif "" in values:
            raise ValueError(f"A light has no {words}.")
        if len(set(values)) < len(values):
            raise ValueError(f"Two lights have the same {words}.")
    if sum(bool(light.get("control")) for light in lights) > 1:
        raise ValueError("Only one light can be the control.")
    for name in (p["detector"], *(light["channel"] for light in lights)):
        if name not in names:
            raise ValueError(f"{name} is not one of the channels.")
    if p["detector"] in [light["channel"] for light in lights]:
        raise ValueError("The detector and a light have the same channel.")
    if not 0 < float(m["high_v"]) <= HIGHEST_V:
        raise ValueError(f"The voltage for a light that is on has to be above 0 and at most {HIGHEST_V:g} V.")
    if not 0 < float(p["threshold_v"]) < float(m["high_v"]):
        raise ValueError("The threshold of the copies has to be between 0 V and the voltage for a light that is on.")
    if float(m["sample_rate_hz"]) <= 0 or float(p["settle_ms"]) < 0:
        raise ValueError("The sampling rate of the lights has to be above 0, and the time to settle not below 0.")
    rate = float(cfg["analog_in"]["sample_rate_hz"])
    least = least_ms(cfg, rate)
    for key, words in (("on_ms", "Light on"), ("gap_ms", "Dark gap")):
        if float(p[key]) < least[key]:
            raise ValueError(f"{words}: at least {least[key]:g} ms, so that the lights can switch, the detector can settle and enough samples are "
                             f"left at {rate:g} Hz.")
