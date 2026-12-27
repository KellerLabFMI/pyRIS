"""What the Harp Behavior board can do, and which settings of it fit together (cfg["harp"]; docs/harp.md). Used by the drivers and by the pages, so without the packages
for Harp. The limits are those of its maker: github.com/harp-tech/device.behavior, device.yml.
"""

from __future__ import annotations

import re

SETTINGS: dict = {
    "port": "",  # COM5
    # inputs (hardware.behaviour_board)
    "analog": False,  # True: its analog inputs too, up to 1000 times a second
    "encoder": "off",  # off | position | displacement: the encoder at its port 2
    "dio": False,  # True: the lines DIO0 to 2 of the ports are traces too
    "poke_ms": 1,  # after a change of an input the next one is only seen after so long; 0: at once
    "timestamp": False,  # True: the time of its clock as serial pulses at port 2, once a second
    **{f"camera{k}{key}": value for k in range(2) for key, value in {"": "off", "_hz": 30}.items()},  # off | recording | always: triggers at DO0, DO1
    **{f"copy_{what}{k}": "none" for what in ("ir", "valve") for k in range(3)},  # none | DIO0 to 2 | DO0 to 3: the board repeats this signal there by itself
    # outputs (hardware.valves)
    **{f"pwm{k}{key}": value for k in range(4) for key, value in {"_hz": 1000, "_duty": 50}.items()},
    "servo_shortest_us": 1000,  # what the motors can take: nothing beyond is ever sent
    "servo_longest_us": 2000,
    "servo_period_us": 20000,
    **{f"servo{k}_{key}_us": 1500 for k in (2, 3) for key in ("rest", "out")},
    **{f"led{k}{key}": value for k in range(2) for key, value in {"_ma": 10, "_most_ma": 30}.items()},
    "rgb0": "0, 255, 0",  # red, green, blue
    "rgb1": "0, 0, 255",
}
LIMITS = {"poke_ms": (0, 255), "camera_hz": (2, 600), "pwm_hz": (1, 10000), "pwm_duty": (1, 99), "servo_us": (6, 65530), "period_us": (2, 65534), "led_ma": (2, 100), "led_most_ma": (5, 100)}
SAME = re.compile(r"^harp/(?:pwm|servo)([0-3])$")  # these come out of DO0 to 3
COPIES = {**{f"copy_ir{k}": f"the beam of port {k}" for k in range(3)}, **{f"copy_valve{k}": f"the valve of port {k}" for k in range(3)}}


def bare(line: str) -> str:
    """The same text for two lines that are the same output."""
    line = str(line).strip().strip("/").lower() or "-"
    return SAME.sub(r"harp/do\1", line)


def rgb(text) -> tuple[int, int, int]:
    """(red, green, blue). ValueError if it is something else."""
    out = tuple(int(t) for t in str(text).replace(";", ",").split(","))
    if len(out) != 3 or not all(0 <= v <= 255 for v in out):
        raise ValueError(f"{text} is not a colour.")
    return out


def _outside(h: dict, key: str, limits: str, words: str, unit: str) -> str:
    low, high = LIMITS[limits]
    v = h[key]
    if float(v) == int(v) and low <= v <= high:
        return ""
    return f"{words}: the Harp board takes whole numbers from {low:,} to {high:,} {unit}, not {v:g}."


def taken(h: dict) -> dict[str, list[str]]:
    """Digital output -> what the board does there by itself."""
    out: dict[str, list[str]] = {}
    for k in range(2):
        if h[f"camera{k}"] != "off":
            out.setdefault(f"DO{k}", []).append(f"the triggers of camera {k}")
    for key, words in COPIES.items():
        if h[key] != "none":
            out.setdefault(h[key], []).append(f"the copy of {words}")
    return out


def problems(h: dict) -> list[str]:
    """What is wrong with what it does by itself, without a line of pyRIS."""
    out = [_outside(h, "poke_ms", "poke_ms", "Pause after a change of an input", "ms")]
    out += [_outside(h, f"camera{k}_hz", "camera_hz", f"Camera {k}", "Hz") for k in range(2) if h[f"camera{k}"] != "off"]
    out += [f"{output} has two uses: {' and '.join(who)}." for output, who in taken(h).items() if len(who) > 1]
    return [p for p in out if p]


def output_problem(output: str, h: dict) -> str:
    """Why this output (SupplyPort0, PWM1, ...) cannot be used with these settings, or an empty text."""
    kind, k = output[:-1], output[-1]
    if who := taken(h).get(f"DO{k}" if kind in ("DO", "PWM", "Servo") else output):
        return f"Harp/{output}: this output is used for {who[0]} (Settings, Harp board)."
    return _wrong(output, h)


def output_problems(h: dict) -> list[str]:
    """What is wrong with the settings of its lights, tones and motors."""
    return [p for p in (_wrong(o, h) for o in ("Servo2", "Servo3", "LED0", "LED1", "RGB0", "RGB1", "PWM0", "PWM1", "PWM2", "PWM3")) if p]


def _wrong(output: str, h: dict) -> str:
    kind, k = output[:-1], output[-1]
    if kind == "PWM":
        return _outside(h, f"pwm{k}_hz", "pwm_hz", f"PWM{k}", "Hz") or _outside(h, f"pwm{k}_duty", "pwm_duty", f"PWM{k}", "%")
    if kind == "LED":
        if why := _outside(h, f"led{k}_ma", "led_ma", f"LED{k}", "mA") or _outside(h, f"led{k}_most_ma", "led_most_ma", f"LED{k}, highest current", "mA"):
            return why
        return f"LED{k}: {h[f'led{k}_ma']} mA is more than the {h[f'led{k}_most_ma']} mA allowed for it." if h[f"led{k}_ma"] > h[f"led{k}_most_ma"] else ""
    if kind == "RGB":
        try:
            rgb(h[f"rgb{k}"])
        except ValueError:
            return f"RGB{k}: enter red, green and blue from 0 to 255, for example 0, 255, 0."
    if kind == "Servo":
        return _servo_problem(k, h)
    return ""


def _servo_problem(k: str, h: dict) -> str:
    keys = {"servo_shortest_us": "Shortest pulse of the servo motors", "servo_longest_us": "Longest pulse of the servo motors",
            f"servo{k}_rest_us": f"Servo{k} at rest", f"servo{k}_out_us": f"Servo{k} when given"}
    for key, words in keys.items():
        if why := _outside(h, key, "servo_us", words, "µs"):
            return why
    if why := _outside(h, "servo_period_us", "period_us", "Period of the servo motors", "µs"):
        return why
    for key, words in [*keys.items()][2:]:
        if h[key] % 2:
            return f"{words}: the Harp board counts in steps of 2 µs."
        if not h["servo_shortest_us"] <= h[key] <= h["servo_longest_us"]:
            return f"{words}: {h[key]:,} µs is not between the {h['servo_shortest_us']:,} and {h['servo_longest_us']:,} µs allowed for the servo motors."
    if h["servo_period_us"] % 2 or h["servo_period_us"] <= h["servo_longest_us"]:
        return "Period of the servo motors: enter an even number that is above their longest pulse."
    return ""
