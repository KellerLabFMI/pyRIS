"""A wave plate in front of a polariser that is turned in steps, as the lab's LabVIEW program does it: nobody has told how many counts a degree has, or where the
least light is.

At first pyRIS only turns it by a number of counts and tells the counter. How much light it lets through is then not known, and is not guessed: there is no
percentage, on the screen or in the files. Two marks change that, the counts with the least and with the most light. They come from the power meter
(find(), page Laser power) or from the user, who looks at one. Between them lie 45 degrees of a half-wave plate, or 90 of a quarter-wave plate between
polarisers: the light follows the same squared sine. From then on it takes its power in %, with all limits.

The marks hold as long as the controller counts on from the same zero. They are kept beside the rig file with the count of the last order. If the counter is
somewhere else when pyRIS connects, or where it begins anew (0, or 200000 by the LabVIEW program), they are thrown away: a wrong percentage could be far too much light.

A lab may write down its powers by these counts and use them in its LabVIEW program for months. So pyRIS never gives the present place another number, except at 0,
where the controller could not turn back. It then takes the number that the LabVIEW program takes."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import yaml

from ..savefile import write_text
from .devices import Power

BEGINS_AT = 200000  # counts, instead of 0: as in the LabVIEW program. The controller goes nowhere below 0
SPAN_DEG = 45.0
NEAREST = 50  # counts: marks that are nearer cannot be right, or are too coarse
UNKNOWN = "How much light the wave plate lets through is not known: measure it on the Laser power page first, or mark the places with the least and the most light."


class StepPlate(Power):
    """For the drivers: _counts() asks the counter, still() says whether it stood then, _step(n) turns by n counts, _goto(counts) to a place, _number(n) calls the
    present place n without turning."""

    by_steps = True
    FILE = "waveplate_marks{}.yaml"

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.percent = None
        self.marks = None  # (counts with the least, with the most light)
        self.dark = self.bright = None  # marked by hand, until both are there
        self.wanted, self.room, self.moved = 0, 0, False  # the last order, how far off counts as there, has an order arrived since pyRIS connected?
        self.lost = ""  # why there are no marks any more
        path = cfg.get("_path")
        self.file = Path(path).parent / self.FILE.format("_simulated" if self.simulated else "") if path else None

    # ---- the marks
    def begin(self) -> None:
        """Once connected. The plate turns only if the marks still hold: then to the least light."""
        count, kept = self._counts(), self._kept()
        if count in (0, BEGINS_AT):  # its power was off, and the LabVIEW program may have begun anew since
            if count == 0:
                self._number(BEGINS_AT)
                if self._counts() != BEGINS_AT:
                    raise RuntimeError("the controller of the wave plate did not take a new number for its position")
            self._forget("its controller has begun to count anew (its power was off)" if kept else "")
        elif kept is not None:
            dark, bright, last = kept
            if abs(count - last) <= 0.2 * abs(bright - dark) / SPAN_DEG:
                self.marks = (dark, bright)
            else:
                self._forget(f"it stands at {count}, and pyRIS left it at {last}: something else has turned it")
        self.wanted = count or BEGINS_AT
        if self.marks:
            self.set_percent(0.0)

    def _kept(self) -> tuple | None:
        try:
            d = yaml.safe_load(self.file.read_text(encoding="utf-8"))
            dark, bright, last = (int(d[k]) for k in ("least_light", "most_light", "last"))
        except (AttributeError, OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
            return None
        return (dark, bright, last) if abs(bright - dark) >= NEAREST and min(dark, bright) >= 1 else None

    def _keep(self) -> None:
        if self.file is None or self.marks is None:
            return
        try:
            write_text(self.file, "# Counts of the wave plate, written by pyRIS. They hold only while its controller counts on from the same zero.\n"
                       + yaml.safe_dump({"least_light": self.marks[0], "most_light": self.marks[1], "last": self.wanted}, sort_keys=False), safe=False)
        except OSError:
            pass  # the light goes first. With an old count in it the file is not believed the next time

    def _forget(self, why: str = "") -> None:
        self.marks = self.dark = self.bright = self.percent = None
        self.lost = f"The places with the least and the most light do not hold any more: {why}." if why else ""
        self.watch.forget("power")
        if self.file is not None:
            try:
                self.file.unlink(missing_ok=True)
            except OSError:
                pass

    def forget(self) -> None:
        """The plate stays where it is."""
        self._forget()

    def set_marks(self, dark: int, bright: int) -> None:
        """Goes to the least light."""
        dark, bright = int(dark), int(bright)
        if min(dark, bright) < 1:
            raise ValueError("The marks lie beyond the end of the counter.")
        if abs(bright - dark) < NEAREST:
            raise ValueError(f"The places with the least and the most light are only {abs(bright - dark)} counts apart: that cannot be right.")
        self.marks, self.lost = (dark, bright), ""
        self.set_percent(0.0)

    def mark(self, most: bool) -> None:
        """The light is the most, or the least, where the plate is now."""
        self._free()
        count = self._counts()
        if not self.still():
            raise RuntimeError("The wave plate is still turning: wait until it stands.")
        if not self.arrived(count):
            raise RuntimeError(f"The wave plate stands at {count} and was sent to {self.wanted}: its counter does not count what it is told to turn, so nothing can be "
                               "marked with it.")
        other = self.dark if most else self.bright
        if other is not None:
            if not self.moved:
                raise RuntimeError("Turn the wave plate with pyRIS between the two marks.")
            self.set_marks(*((other, count) if most else (count, other)))
        elif most:
            self.bright = count
        else:
            self.dark = count

    # ---- in steps
    def _free(self) -> None:
        if self.marks:
            raise RuntimeError("The wave plate takes its power in % now. To turn it in steps again, press Mark again.")

    def turn(self, n: int) -> None:
        """By n counts, back if negative."""
        self._free()
        n, most = int(n), int(self.d["max_step_counts"])
        if not 1 <= abs(n) <= most:  # 0 means to these controllers: turn without an end
            raise ValueError(f"A step of {abs(n)} counts is refused: 1 to {most} are allowed (power.max_step_counts).")
        count = self._counts()
        if not self.still():
            raise RuntimeError("The wave plate is still turning: wait until it stands.")
        if count + n < 1:
            raise ValueError(f"The wave plate is at {count} and cannot go back by {abs(n)} counts: its counter ends at 0.")
        self._step(n)
        self._ordered(count + n, n)

    def back_to(self, count: int) -> None:
        """A place where it has been."""
        self._free()
        if count < 1:
            raise ValueError("Its counter ends at 0.")
        far = int(count) - self._counts()
        if far:
            self._goto(int(count))
        self._ordered(int(count), far)

    def _ordered(self, count: int, n: int) -> None:
        self.wanted, self.room, self.moved = count, max(5, round(0.02 * abs(n))), True
        self.watch.order("power", True, self.ARRIVE_S, f"The wave plate was sent to {count}, but its counter did not get there. How much light there is now is not "
                         "known. Close the shutter if it could be too much, and look whether the motor is blocked.")

    # ---- in %
    def check(self, percent):
        if self.marks is None:
            raise ValueError(UNKNOWN)
        super().check(percent)

    def _write(self, fraction):
        dark, bright = self.marks
        target = round(dark + (bright - dark) * self.phase(fraction))
        self._goto(target)
        self.wanted = target
        self._keep()

    def off(self, count=None):
        """Degrees of a half-wave plate, with the marks."""
        dark, bright = self.marks
        return abs((self._counts() if count is None else count) - self.wanted) * SPAN_DEG / abs(bright - dark)

    def arrived(self, count=None):
        if self.marks:
            return self.off(count) <= 0.2
        return abs((self._counts() if count is None else count) - self.wanted) <= self.room

    def follow_up(self, status):
        if self.marks:
            return super().follow_up(status)
        self.watch.look("power", bool(status.get("arrived")))  # where it is left it may be turned by hand: nothing is claimed of its light
        late = self.watch.late()
        if late:
            try:
                self._halt()
            except Exception as error:
                late.append(f"Stop of the motor was not confirmed ({error}).")
        return late

    def status(self):
        count = self._counts()
        out = {"arrived": self.arrived(count), "second": self.second,
               "steps": {"count": count, "still": self.still(), "marked": self.marks is not None, "dark": self.dark, "bright": self.bright, "lost": self.lost}}
        if self.marks:
            out["percent"] = self.percent
        return out

    def leave(self):
        """Without marks nobody knows where it is dark, so it stays where it is."""
        if self.marks:
            super().leave()


def find(counts, mw, step: int) -> tuple[int, int, float] | None:
    """(counts with the least light, with the most light next to it, share that the readings are off the curve). None: these readings do not say it yet.

    A squared sine over the counts, that is a constant and one wave. The readings have to go over more than a whole wave, each with at least 8 steps."""
    x, y = np.asarray(counts, float), np.asarray(mw, float)
    if len(x) < 10:
        return None
    x0, span, high = x.min(), np.ptp(x), y.max()
    height = np.ptp(y)
    if height < 0.2 or height < 0.3 * high or span <= 8.8 * abs(step):
        return None

    def fit(period):
        w = 2 * math.pi * (x - x0) / period
        a = np.column_stack([np.ones_like(x), np.cos(w), np.sin(w)])
        c = np.linalg.lstsq(a, y, rcond=None)[0]
        return float(np.sqrt(np.mean((a @ c - y) ** 2))), c
    lowest, highest = 8 * abs(step), span / 1.1
    tried = np.geomspace(lowest, highest, 200)
    for _ in range(3):
        best = min(tried, key=lambda t: fit(t)[0])
        near = tried[1] / tried[0]
        tried = np.geomspace(max(lowest, best / near), min(highest, best * near), 60)
    rest, (_, c, s) = fit(best)
    if rest > 0.04 * height or best >= 0.999 * highest:  # the wave is longer than what was seen
        return None
    peak = x0 + (math.atan2(s, c) / (2 * math.pi) % 1) * best
    brights = [peak + k * best for k in range(-1, 3)]
    pairs = [(b + side * best / 2, b) for b in brights for side in (-1, 1)]
    seen = [p for p in pairs if x.min() <= min(p) and max(p) <= x.max()]
    if not seen:
        return None
    dark, bright = seen[0]
    return round(dark), round(bright), rest / height


def share(count: float, dark: int, bright: int) -> float:
    """Of the most light, at a place."""
    return math.sin(math.pi / 2 * (count - dark) / (bright - dark)) ** 2
