"""Where the head points, from the quaternion of an orientation sensor in a miniscope (BNO055, or any that gives w, x, y, z).

  heading   turns to the left or right, 0 to 360 degrees. From where 0 is depends on the sensor: with a compass it is north, disturbed by iron nearby.
  pitch     nose up (+) or down (-), -90 to 90 degrees
  roll      to its right side (+) or left side (-), -180 to 180 degrees

These are the angles of the sensor's own axes, turned in the order heading, pitch, roll. How the miniscope sits on the head is not known here: a pose of the head
that is held level can be taken as zero (level()). The files keep the quaternions as they came. No Qt."""

from __future__ import annotations

import numpy as np

NAMES = ("heading", "pitch", "roll")


def angles(q) -> np.ndarray:
    """(n, 3): heading, pitch, roll in degrees, of quaternions (n, 4) as w, x, y, z. NaN where there is none."""
    q = np.atleast_2d(np.asarray(q, float))
    length = np.linalg.norm(q, axis=1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        w, x, y, z = (q / np.where(length > 0, length, np.nan)).T
    heading = np.degrees(np.arctan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))) % 360
    pitch = np.degrees(np.arcsin(np.clip(2 * (w * y - z * x), -1, 1)))
    roll = np.degrees(np.arctan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y)))
    return np.stack([heading, pitch, roll], axis=1)


def from_angles(heading: float, pitch: float, roll: float) -> tuple[float, float, float, float]:
    """The quaternion for these angles in degrees."""
    (cy, sy), (cp, sp), (cr, sr) = ((np.cos(a), np.sin(a)) for a in np.radians([heading / 2, pitch / 2, roll / 2]))
    return (float(cr * cp * cy + sr * sp * sy), float(sr * cp * cy - cr * sp * sy), float(cr * sp * cy + sr * cp * sy), float(cr * cp * sy - sr * sp * cy))


def _times(a, b) -> np.ndarray:
    aw, ax, ay, az = np.moveaxis(np.asarray(a, float), -1, 0)
    bw, bx, by, bz = np.moveaxis(np.asarray(b, float), -1, 0)
    return np.stack([aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
                     aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw], axis=-1)


def level(q, held) -> np.ndarray:
    """The quaternions as if the sensor sat level on the head. held: the one that it gave while the head was held level; the heading counts from there. A tilt of
    the sensor is taken out. That it points along the nose cannot be seen in one quaternion, and is taken as given."""
    turn = np.radians(angles(held)[0, 0]) / 2
    z, back = (np.cos(turn), 0, 0, np.sin(turn)), (np.cos(turn), 0, 0, -np.sin(turn))
    w, x, y, k = held
    return _times(_times(_times(back, q), (w, -x, -y, -k)), z)


def columns(held, values: dict) -> dict:
    """heading, pitch and roll of one frame, for its line in the table (engine/framevalues.py). Empty where the sensor said nothing that can be right."""
    if "qw" not in values:
        return {}
    q = [[values["qw"], values["qx"], values["qy"], values["qz"]]]
    if not values.get("sound", 1):
        return dict.fromkeys(NAMES, "")
    return dict(zip(NAMES, map(float, angles(level(q, held) if held else q)[0])))


def unwrapped(heading) -> np.ndarray:
    """A heading that goes on beyond 360 degrees instead of jumping, for a line in a graph. Missing values stay missing."""
    out = np.array(heading, float)
    there = np.isfinite(out)
    out[there] = np.degrees(np.unwrap(np.radians(out[there])))
    return out
