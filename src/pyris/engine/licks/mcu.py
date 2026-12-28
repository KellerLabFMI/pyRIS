"""A microcontroller with the firmware of pyRIS (firmware/, docs/microcontrollers.md): its settings, and which of them fit together (cfg["microcontroller"]). Used by the drivers and by
the pages, so without the packages for Harp. Which pins a chip has, and how short its pulses can be, the chip says itself when it is connected.
"""

from __future__ import annotations

import re

SETTINGS: dict = {
    "port": "",  # COM5
    "silence_s": 3.0,  # without a word from pyRIS for so long the board sets all outputs low
    # outputs (hardware.valves)
    "pause_ms": 0.0,  # after each opening of an output it stays low for at least so long. The board keeps to it
    "patterns": "",  # 5: 1000 Hz 50 %; 6: 20 Hz 5 ms    outputs that go on and off while they are given: a tone, a dimmed light, a train of pulses
    # inputs (hardware.behaviour_board)
    "inputs": "",  # Lick = 7; Beam = 8 pullup
    "quiet_ms": 1,  # after a change of an input the next one is only seen after so long
    "analog": 0,  # so many analog inputs, from the first one on
    "analog_hz": 100,
    "encoder": "",  # 2, 3: the pins of its two signals
    "encoder_hz": 100,
    **{f"camera{k}{key}": value for k in range(2) for key, value in {"": "off", "_pin": 0, "_hz": 30.0, "_us": 1000}.items()},  # off | recording | always; high for so long
}
OUTPUTS, INPUTS, CAMERAS, ANALOGS = 8, 8, 2, 4  # as in firmware/pyris_io/core.h
LONGEST_MS = 600_000
LIMITS = {"silence_s": (0.5, 60), "pause_ms": (0, LONGEST_MS), "quiet_ms": (0, 255), "analog": (0, ANALOGS), "analog_hz": (1, 1000), "encoder_hz": (1, 1000),
          "camera_hz": (0.01, 1000), "camera_us": (10, 1_000_000), "pin": (0, 54)}
_PATTERN = re.compile(r"^(?:pin)?\s*(\d+)\s*[:=]\s*([\d.]+)\s*Hz,?\s+([\d.]+)\s*(%|ms|us|µs)$", re.I)
_INPUT = re.compile(r"^([^=:;]+?)\s*[=:]\s*(?:pin)?\s*(\d+)(\s+pull-?up)?$", re.I)


def chosen(cfg: dict, kind: str) -> bool:
    """Does the setup have a microcontroller for this kind of device, also while it is simulated?"""
    return str(cfg["hardware"].get(kind)).startswith("microcontroller")


def _parts(text) -> list[str]:
    return [p for p in map(str.strip, re.split(r"[;\n]", str(text or ""))) if p]


def patterns(text) -> dict[int, tuple[int, int]]:
    """Pin -> (period, time high), in µs. ValueError if it is something else."""
    out = {}
    for part in _parts(text):
        m = _PATTERN.match(part)
        try:
            pin, period = int(m[1]), 1e6 / float(m[2])
            high = period * float(m[3]) / 100 if m[4] == "%" else float(m[3]) * (1000 if m[4].lower() == "ms" else 1)
        except (TypeError, ValueError, ZeroDivisionError):
            raise ValueError(f"{part}: enter the pin, how often and for how long, for example 5: 1000 Hz 50 % or 6: 20 Hz 5 ms.") from None
        if pin in out:
            raise ValueError(f"Pin {pin} has two patterns.")
        if not 0 < high < period:
            raise ValueError(f"{part}: it would never go low, or never high.")
        out[pin] = round(period), round(high)
    return out


def inputs(text) -> dict[str, tuple[int, bool]]:
    """Name -> (pin, with the resistor of the chip to its supply). ValueError if it is something else."""
    out = {}
    for part in _parts(text):
        if not (m := _INPUT.match(part)):
            raise ValueError(f"{part}: enter a name and a pin, for example Lick = 7, or Beam = 8 pullup.")
        if m[1] in out or m[1] in own_names():
            raise ValueError(f"The name {m[1]} is taken. Give each input a name of its own.")
        out[m[1]] = int(m[2]), bool(m[3])
    if len(out) > INPUTS:
        raise ValueError(f"The board takes {INPUTS} inputs, not {len(out)}.")
    return out


def own_names() -> set[str]:
    return {"Encoder", *(f"Analog {k}" for k in range(ANALOGS)), *(f"Camera {k}" for k in range(CAMERAS))}


def encoder(text) -> tuple[int, int] | None:
    if not str(text or "").strip():
        return None
    pins = re.findall(r"\d+", str(text))
    if len(pins) != 2 or pins[0] == pins[1] or not re.fullmatch(r"[\s\d,;]+", str(text)):
        raise ValueError(f"Encoder: enter its two pins, for example 2, 3, not {text}.")
    return int(pins[0]), int(pins[1])


def _outside(s: dict, key: str, words: str, unit: str, limits: str = "") -> str:
    low, high = LIMITS[limits or key]
    return "" if low <= float(s[key]) <= high else f"{words}: enter {low:,g} to {high:,g} {unit}, not {float(s[key]):g}.".replace(" ,", ",")


def cameras(s: dict) -> list[int]:
    return [k for k in range(CAMERAS) if s[f"camera{k}"] != "off"]


def pins(s: dict) -> dict[int, list[str]]:
    """Pin -> what uses it beside the outputs of pyRIS."""
    out: dict[int, list[str]] = {}
    for name, (pin, _) in inputs(s["inputs"]).items():
        out.setdefault(pin, []).append(f"the input {name}")
    for pin in encoder(s["encoder"]) or ():
        out.setdefault(pin, []).append("the encoder")
    for k in cameras(s):
        out.setdefault(int(s[f"camera{k}_pin"]), []).append(f"camera {k}")
    return out


def problems(s: dict) -> list[str]:
    """What is wrong with the settings, without a line of pyRIS."""
    out = [_outside(s, "silence_s", "Time without a word from pyRIS", "s"), _outside(s, "pause_ms", "Pause after each opening", "ms"),
           _outside(s, "quiet_ms", "Pause after a change of an input", "ms"), _outside(s, "analog", "Number of analog inputs", "inputs"),
           _outside(s, "analog_hz", "Analog inputs", "times a second"), _outside(s, "encoder_hz", "Encoder", "times a second")]
    for k in cameras(s):
        hz, us = f"camera{k}_hz", f"camera{k}_us"
        why = _outside(s, hz, f"Camera {k}", "Hz", "camera_hz") or _outside(s, us, f"Trigger of camera {k}", "µs", "camera_us")
        out.append(why or (f"Camera {k}: a trigger of {s[us]:,} µs does not fit into {s[hz]:g} Hz." if s[us] >= 1e6 / s[hz] else ""))
    try:
        patterns(s["patterns"])
        out += [f"Pin {pin} has two uses: {' and '.join(who)}." for pin, who in pins(s).items() if len(who) > 1]
    except ValueError as error:
        out.append(str(error))
    return [p for p in out if p]


def output_problem(output: str, ms: float, s: dict) -> str:
    """Why this output (pin5) cannot be given for so long with these settings, or an empty text."""
    pin = int(output.removeprefix("pin"))
    try:
        if who := pins(s).get(pin):
            return f"Pin {pin} of the microcontroller is used for {who[0]} (Settings, Microcontroller)."
        patterns(s["patterns"])
    except ValueError as error:
        return str(error)
    if float(ms) > LONGEST_MS:
        return f"The microcontroller opens for at most {LONGEST_MS / 1000:g} s, not for {float(ms):g} ms."
    if ms and abs(float(ms) * 1000 - round(float(ms) * 1000)) > 1e-6:
        return f"The microcontroller counts whole µs, not {float(ms):g} ms."
    return ""
