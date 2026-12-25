"""The two tunnels in which more than the way along it counts, in place of automated_tunnel_2d.py and lfmVR.py (VR_core).

Tunnel2D: the mouse also turns, runs to a target and gets a reward there. LFM: patches of the walls stand still for the mouse for a moment while
everything else goes on moving with its running (local feedback mismatch). Everything here is computed, nothing is drawn (scene.frag).
Lengths are in the units of the old programs. The size of the walls belongs to the pictures on them (patterns.npz), so it is no setting.
"""

from __future__ import annotations

import math

import numpy as np

from .stimuli import GREY, LFM_TUNNEL, TUNNEL_2D, Position


class Tunnel2D:
    """Call it with the time and the voltages of every picture."""

    HALF_WIDTH, HEIGHT, EYE, PIECE = 4.0, 4.0, 1.0, 4.5  # PIECE: length of one picture on the wall
    BEHIND = PIECE / 2  # the tunnel begins this far behind the start
    ACROSS = 2.0  # so far from the middle the mouse can go
    NEAR = 2.0  # the target is reached so far before its middle

    def __init__(self, cfg: dict, noise: dict, rng=None):
        """cfg: settings `tunnel_2d`; noise: settings `position`."""
        self.cfg, self.noise = cfg, noise
        self.rng = rng or np.random.default_rng()
        self._along, self._turned = Position(), Position()
        self.runs = 0  # completed
        self.heading = 0.0  # degrees to the left, -180 to 180
        self.reward = False  # its output is on during this picture
        self.perturbed = 0  # in this picture: degrees by which the mouse was turned
        self.said: list[str] = []  # for the log
        self._reward_asked = False
        self._begin(None)

    def _begin(self, now) -> None:
        self.x = self.y = 0.0
        self._since, self._pause_ends = now, None
        p, self._turn_at = self.cfg["perturbation"], None
        if p["on"] and self.rng.random() < float(p["probability"]):
            self._turn_at = float(self.rng.uniform(float(p["from"]), float(p["to"]))) * float(self.cfg["length"])

    def begin_again(self, now) -> None:
        """At the start and straight ahead, without a reward."""
        self.heading = 0.0
        self._begin(now)

    def give_reward(self) -> None:
        """With the next picture."""
        self._reward_asked = True

    def _step(self, position: Position, volts: float, gain) -> float:
        before = position.units
        return position(volts, {**self.noise, "units_per_volt": gain}) - before

    def __call__(self, now: float, volts: float, turn_volts: float) -> None:
        if self._since is None:
            self._since = now
        way = self._step(self._along, volts, self.cfg["units_per_volt"])
        turn = -self._step(self._turned, turn_volts, self.cfg["right_deg_per_volt"])
        self.reward, self._reward_asked = self._reward_asked, False
        self.perturbed = 0
        if self._pause_ends is not None:
            if now < self._pause_ends:
                return
            self._begin(now)  # the heading stays, as in the old program
            way = turn = 0.0
        h = math.radians(self.heading)
        self.y = max(0.0, self.y + way * math.cos(h))
        self.x = min(max(self.x - way * math.sin(h), -self.ACROSS), self.ACROSS)
        if self._turn_at is not None and self.y > self._turn_at:
            self._turn_at = None
            self.perturbed = float(self.cfg["perturbation"]["degrees"]) * (1 if self.rng.integers(2) else -1)
            self.said.append(f"Turned by {abs(self.perturbed):g}° to the {'left' if self.perturbed > 0 else 'right'} at {self.y:.1f}")
        self.heading = (self.heading + turn + self.perturbed + 180) % 360 - 180
        if self.y > float(self.cfg["length"]) - self.NEAR:
            self.runs += 1
            self.reward = True
            self._pause_ends = now + float(self.cfg["pause_s"])
            self.said.append(f"Run {self.runs}: target reached after {now - self._since:.1f} s")

    @property
    def pausing(self) -> bool:
        return self._pause_ends is not None

    def volts(self) -> dict:
        """name of the output: voltage."""
        along = 1.0 if self.pausing else self.y / float(self.cfg["length"])
        return {"heading": 2.5 + self.heading / 180 * 2.5, "along": 5 * min(along, 1.0), "across": 2.5 + self.x / self.HALF_WIDTH * 5,
                "perturbation": 2.5 - 2.5 * float(np.sign(self.perturbed))}

    def picture(self, background: float) -> dict:
        if self.pausing:
            return {"scene": GREY, "blank": background}
        length = float(self.cfg["length"])
        return {"scene": TUNNEL_2D, "position": self.y, "pose": (self.x, math.radians(self.heading)),
                "tunnel": (self.HALF_WIDTH, self.HEIGHT, self.PIECE, self.EYE),
                # dots over about the first half, stripes far beyond the target
                "course": (-self.BEHIND, length // 9 * self.PIECE - self.BEHIND, length * self.PIECE - self.BEHIND, length)}


class LFMTunnel:
    """Call it with the voltages of every picture."""

    HALF_WIDTH, HEIGHT, EYE, PIECE = 3.0, 4.0, 2.0, 16.0
    PIECES = 90  # then the walls begin again

    def __init__(self, cfg: dict, noise: dict):
        """cfg: settings `lfm`; noise: settings `position`."""
        self.cfg, self.noise = cfg, noise
        self.position = Position()
        self.shown = 0
        self.condition: dict | None = None  # the one that was asked for last, until the next one can come
        self._at = 0.0  # where the mouse was when it began
        self._ended: float | None = None  # and when it ended
        self._asked = True  # a voltage that is already there at the start does not count
        self.said: list[str] = []

    @property
    def units(self) -> float:
        return self.position.units

    @property
    def ready(self) -> bool:
        """The next patch can come."""
        return self.condition is None

    def __call__(self, volts: float, trigger: float) -> None:
        units = self.position(volts, {**self.noise, "units_per_volt": self.cfg["units_per_volt"]})
        asked = next((c for c in self.cfg["conditions"] if abs(trigger - float(c["volts"])) < 0.5), None)
        if self.condition is not None and self._ended is not None:
            behind = self._ended + float(self.cfg["far"]) + self.HALF_WIDTH  # never while the mouse still sees it
            if units > max(self._at + float(self.cfg["next_after"]), behind):
                self.condition = None
        if asked is not None and not self._asked and self.ready:
            self.condition, self._at, self._ended = asked, units, None
            self.shown += 1
            self.said.append(f"Mismatch {self.shown}: {words(asked)}, at {units:.1f}")
        elif asked is None and self.condition is not None and self._ended is None:
            self._ended = units
        self._asked = asked is not None

    @property
    def on(self) -> bool:
        return self.condition is not None and self._ended is None

    def picture(self) -> dict:
        p, wall, along = self.position.units, (0.0,) * 4, (0.0,) * 3
        c = self.condition
        if c is not None and c["wall"] != "none":
            wall = (-1.0 if c["wall"] == "left" else 1.0, float(c["low"]), float(c["high"]), 0.0)
            now_at = p if self._ended is None else self._ended  # it goes with the mouse, and stays on the wall when it has ended
            along = (float(self.cfg["near"]) + now_at - p, float(self.cfg["far"]) + now_at - p, now_at - self._at)
        return {"scene": LFM_TUNNEL, "position": p % (self.PIECE * self.PIECES), "tunnel": (self.HALF_WIDTH, self.HEIGHT, self.PIECE, self.EYE),
                "patch_wall": wall, "patch_along": along}


def words(condition: dict) -> str:
    if condition["wall"] == "none":
        return "everywhere (made by the VR controller)"
    return f"{condition['wall']} wall, {condition['low']:g} to {condition['high']:g} above the floor"
