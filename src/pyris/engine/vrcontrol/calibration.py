"""From counts of the sensor at the ball to centimetres and degrees.

Somebody puts a mark on the ball and turns it a known number of times by hand. The way of its surface is then known
(turns x circumference), whatever the sensor's resolution, its distance and its place at the ball are. The same with turns
about the vertical axis gives degrees for the rotation.

The outputs stay in volts as in VR_controller.vi, so nothing changes for the virtual reality and for old analysis. What is new
is cm per volt, which goes into the .ach file of each recording (status.py).

The result belongs to the setup, not to a user: `ball.calibration_file`. It holds for one sensor; with another one, or
another byte of its report, it is not used.
"""

from __future__ import annotations

import datetime
import math
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from ..savefile import write_text
from .signals import COUNTS_PER_V

FORWARD, ROTATION = "forward", "rotation"
FEWEST_COUNTS = 200  # less than this in all turns is not a measurement
CROSSTALK = 0.2  # so much of the other direction means that the ball was turned askew, or that the sensor is
SPREAD_PERCENT = 3.0  # measurements that differ by more are worth a repetition


class Turned:
    """What the sensor has reported since the start of a measurement, without any correction."""

    WINDOW_S = 0.25

    def __init__(self):
        self.forward = self.rotation = 0.0
        self.largest = 0.0  # size of the largest single value
        self.per_s = 0.0  # reports per second while it moved
        self._times: deque = deque()

    def add(self, now: float, forward: float, rotation: float) -> None:
        self.forward += forward
        self.rotation += rotation
        self.largest = max(self.largest, abs(forward), abs(rotation))
        self._times.append(now)
        while self._times[0] <= now - self.WINDOW_S:
            self._times.popleft()
        self.per_s = max(self.per_s, len(self._times) / self.WINDOW_S)


@dataclass(frozen=True)
class Measurement:
    value: float  # cm or degrees per count, with the sign that makes forward (or the direction of the turns) positive
    crosstalk: float  # counts of the other direction / counts of this one
    fastest: float  # cm/s or degrees/s up to which the sensor's reports are right; 0: no limit known


def measure(what: str, turned: Turned, turns: float, circumference_cm: float, limit: float = 0) -> Measurement:
    """ValueError with the reason when these turns cannot be used.

    what: FORWARD or ROTATION. limit: the largest value that one report of the sensor can hold, 0 for none."""
    if not turns > 0:
        raise ValueError("Enter how many turns you make.")
    if what == FORWARD and not circumference_cm > 0:
        raise ValueError("Enter the diameter of the ball.")
    counts, other = (turned.forward, turned.rotation) if what == FORWARD else (turned.rotation, turned.forward)
    if limit and turned.largest >= 0.95 * limit:
        raise ValueError(f"The ball was turned too fast: one report had {turned.largest:.0f} counts, and it cannot hold more than "
                         f"{limit:.0f}. Turn it more slowly.")
    if abs(counts) < FEWEST_COUNTS:
        raise ValueError(f"The sensor saw only {abs(counts):.0f} counts in this direction. Is it in front of the ball, and are the "
                         "bytes of its report right (Settings, Sensor)?")
    if abs(other) > abs(counts):
        raise ValueError("The sensor saw more of the other direction. Was the ball turned the right way? Otherwise the two bytes of its "
                         "report are swapped (Settings, Sensor).")
    value = (turns * circumference_cm if what == FORWARD else 360.0 * turns) / counts
    return Measurement(value, abs(other / counts), abs(value) * limit * turned.per_s)


def together(measured: list[Measurement]) -> tuple[float, float]:
    """(mean, largest difference from it in %). ValueError if the ball was turned in both directions."""
    values = [m.value for m in measured]
    if min(values) < 0 < max(values):
        raise ValueError("The ball was turned in different directions. Remove the wrong measurement.")
    mean = sum(values) / len(values)
    return mean, 100 * max(abs(v / mean - 1) for v in values)


@dataclass(frozen=True)
class BallCalibration:
    cm_per_count: float
    deg_per_count: float = 0.0  # 0: rotation is not calibrated
    diameter_cm: float = 0.0
    measurements: int = 1
    spread_percent: float = 0.0
    fastest_cm_s: float = 0.0  # 0: not known
    date: str = ""
    sensor: dict = field(default_factory=dict)  # sensor_of() at that time

    def __post_init__(self):
        for name in ("cm_per_count", "deg_per_count"):
            if not math.isfinite(float(getattr(self, name))):
                raise ValueError(f"{name} is not a number")
        if not self.cm_per_count:
            raise ValueError("cm_per_count is 0")

    def cm_per_v(self, speed_gain: float) -> float:
        """Way of the ball per volt of the running output (signals.advance); 0 if there is none at this gain."""
        return -COUNTS_PER_V * self.cm_per_count / speed_gain if speed_gain else 0.0

    def deg_per_v(self, rotation_gain: float) -> float:
        return -COUNTS_PER_V * self.deg_per_count / rotation_gain if rotation_gain else 0.0


def calibration(forward: list[Measurement], rotation: list[Measurement], diameter_cm: float, sensor: dict,
                before: BallCalibration | None = None) -> BallCalibration:
    """before: rotation is taken from it when it was not measured now."""
    if not forward:
        raise ValueError("Measure forward first.")
    cm, spread = together(forward)
    degrees = together(rotation)[0] if rotation else before.deg_per_count if before else 0.0
    return BallCalibration(cm, degrees, float(diameter_cm), len(forward), round(spread, 2), min(m.fastest for m in forward),
                           datetime.datetime.now().astimezone().isoformat(timespec="seconds"), dict(sensor))


def sensor_of(cfg: dict, driver: str) -> dict:
    """What a calibration depends on. A sensor in another place, or at another ball, is not seen here."""
    b = cfg["ball"]
    if driver == "quadrature_encoder":
        e = b["encoder"]
        return {"driver": driver, "address": str(e["counter"]), "decoding": str(e["decoding"]), "reversed": bool(e["reversed"])}
    return {"driver": driver, "address": str(b["input"] if driver == "rotary_encoder" else b["resource"]),
            "forward_byte": int(b["forward_byte"]), "rotation_byte": int(b["rotation_byte"])}


def save(file, c: BallCalibration) -> None:
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    write_text(file, "# Written by pyRIS (VR controller, Calibrate the ball)\n" + yaml.safe_dump(asdict(c), sort_keys=False))


def load(file, sensor: dict) -> BallCalibration | None:
    """None if there is none. ValueError with the reason if it cannot be used."""
    try:
        text = Path(file).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as error:
        raise ValueError(f"The calibration of the ball cannot be read: {error.strerror}. Speeds are shown in counts.") from None
    try:
        c = BallCalibration(**yaml.safe_load(text))
    except (yaml.YAMLError, TypeError, ValueError) as error:
        raise ValueError(f"The calibration of the ball cannot be read: {error}. Speeds are shown in counts.") from None
    if c.sensor != sensor:
        raise ValueError("The calibration of the ball was made with another sensor or other settings of it. Calibrate it again; "
                         "until then speeds are shown in counts.")
    return c
