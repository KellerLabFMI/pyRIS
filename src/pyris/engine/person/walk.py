"""What a person sees of the virtual reality at a time, and how it moves with them. Settings: world.py. Nothing is drawn here.

    settings -> make() -> everything that is drawn by lot: when a mismatch comes and which, the gains, the order of the gratings, the dots of the noise
    that, and where the person is with each picture -> Loop -> values for the shader (engine/vr/scene.py), events, a row for the file

In a headset the same Loop runs as JavaScript (headset.html, class Loop): the picture follows the head at once, whatever the network does. Both are compared in the tests, so a change here needs the same there.

Places in the room: to the right and ahead in m from where the person was at the start, turned to the left in radians. The world can be turned against the room (swing): by a perturbation, by a mismatch that
stops the turning too, and at the start of each run in the 2D tunnel, which begins in the direction in which the person looks just then."""

from __future__ import annotations

import csv
import math
import secrets
from pathlib import Path

import numpy as np

from ..vr.noise import dots_of
from ..vr.stimuli import GREY, LFM_TUNNEL, STRIPES, TUNNEL, TUNNEL_2D, Sequence
from ..vr.tunnels import LFMTunnel, Training, Tunnel2D
from .world import EYE, LEAN, REPLAY, STEADY, STICK, WALK, WORDS, condition_name, follows, unit_m

HEAD = ("time_s", "right_m", "ahead_m", "eye_height_m", "turned_left_deg", "along", "across", "heading_left_deg", "flow_right_m", "flow_ahead_m", "mismatch", "gain")
REPLAY_S = 0.02
MOST_RUNS = 500
SMOOTH_S = 0.3  # of the speed that says whether the person moves
BACK_M = 0.2  # so much nearer than room_m the world comes back
JUMP_S = 0.25  # after a longer time without a picture the way in between does not count


class Walk:
    """The plan for one showing."""

    def __init__(self, settings: dict, least_before_s: float = 0.0):
        """settings: person_stimuli, checked."""
        w = self.world = settings["world"]
        self.settings, self.kind = settings, w["stimulus"]
        self.seed = int(settings["seed"]) or secrets.randbelow(10 ** 9 - 1) + 1
        rng = np.random.default_rng(self.seed)
        self.begins = max(least_before_s, float(settings["first_after_s"]))
        lasts = float(w["sparse_noise"]["total_s"]) if self.kind == "sparse_noise" else 60 * float(w["minutes"])
        self.lasts = self.begins + lasts
        moves, m, g = follows(w), w["mismatch"], w["flow_gain"]
        replay = moves and w["by"] == REPLAY
        plan = self.plan = {
            "kind": self.kind, "title": WORDS[self.kind], "lasts": lasts, "follows": moves, "by": w["by"], "gain": float(w["gain"]), "speed": float(w["speed_m_s"]), "unit": unit_m(w), "eye": EYE.get(self.kind, 0.0),
            "rest": w["lean_rest_cm"] / 100, "full": w["lean_full_cm"] / 100, "room": float(w["room_m"]), "background": w["background"] / 255, "section": w[self.kind],
            "halts": [], "patches": [], "gains": [], "runs": [], "replay": [], "pictures": [], "times": [], "noise": [], "left": float(m["flow_left"]), "turning": bool(m["turning"]),
            "moving": float(m["moving_m_s"]) if m["only_moving"] else 0.0}
        if moves and m["on"] and not replay:
            patches = w["lfm"]["conditions"] if self.kind == "lfm" else [{"wall": "none", "low": 0.0, "high": 0.0}]
            plan["patches"] = [{**c, "name": condition_name("lfm", c)} for c in patches]
            at = 0.0
            while at < lasts and len(plan["halts"]) < 20000:
                wait, long = max(0.1, m["mean_interval_s"] + m["range_s"] * rng.uniform(-1, 1)), float(rng.choice(m["durations_s"]))
                plan["halts"].append([round(wait, 4), long, int(rng.integers(len(patches)))])
                at += wait + long
        if moves and g["on"] and not replay:
            at, deck, last = 0.0, [], None
            while at < lasts and len(plan["gains"]) < 20000:
                if not deck:
                    deck = rng.permutation(np.unique(np.array(g["factors"], float))).tolist()
                    if deck[0] == last:
                        deck.append(deck.pop(0))
                last, wait = deck.pop(0), max(0.1, g["mean_interval_s"] + g["range_s"] * rng.uniform(-1, 1))
                plan["gains"].append([last, round(wait, 4), f"gain {last:g}"])
                at += wait
        if self.kind == "tunnel_2d":
            p = w["tunnel_2d"]["perturbation"]
            plan["runs"] = [[round(float(rng.uniform(p["from"], p["to"])), 4) if p["on"] and rng.random() < p["probability"] else -1.0, 1 if rng.integers(2) else -1] for _ in range(MOST_RUNS)]
        if replay:
            plan["replay"] = read(w["replay"])
            self.lasts = self.begins + min(lasts, REPLAY_S * (len(plan["replay"]) - 1))
            plan["lasts"] = self.lasts - self.begins
        if self.kind == "sparse_noise":
            n = w["sparse_noise"]
            plan["times"] = [round(k * n["frame_s"], 4) for k in range(math.ceil(lasts / n["frame_s"] - 1e-9))]
            plan["noise"] = [[list(d) for d in dots_of(rng, int(n["size"]))] for _ in plan["times"]]
        elif not moves:
            self._in_turn(w[self.kind], lasts)

    def _in_turn(self, cfg: dict, lasts: float) -> None:
        """Gratings and patches, one after the other: each has its picture and by how much its phase grows in a second."""
        s, at, known, plan = Sequence(self.kind, cfg, common=(self.seed, 0.0)), 0.0, {}, self.plan
        while at < lasts:
            s(at)
            c = s.condition
            name = condition_name(self.kind, cfg["conditions"][s.index]) if s.on else "grey"
            one = {"values": {k: list(v) if isinstance(v, tuple) else v for k, v in s.picture(at).items()}, "rate": 2 * math.pi * float(c["temporal_frequency_hz"]) if s.on else 0.0, "name": name}
            key = known.setdefault(repr(one), len(known))
            if key == len(plan["pictures"]):
                plan["pictures"].append(one)
            plan["times"].append([round(at, 4), key])
            at = s.ends

    def as_json(self) -> dict:
        return {"world": self.plan, "begins": self.begins, "lasts": self.lasts}


def read(file) -> list[list[float]]:
    """A recorded walk every REPLAY_S: [flow to the right, flow ahead (m, from the beginning), heading (radians), mismatch]. ValueError if there is none."""
    if not str(file).strip():
        raise ValueError("Choose the recorded walk that is to be shown again (a file ..._walk.csv).")
    try:
        with open(Path(file), encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        a = np.array([[float(r[k]) for k in ("time_s", "flow_right_m", "flow_ahead_m", "heading_left_deg", "mismatch")] for r in rows])
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ValueError(f"{Path(file).name} is not a recorded walk: {error}") from None
    if len(a) < 2 or not np.isfinite(a).all() or not (np.diff(a[:, 0]) >= 0).all():
        raise ValueError(f"{Path(file).name} has no walk in it.")
    t = np.arange(a[0, 0], a[-1, 0], REPLAY_S)
    near = np.searchsorted(a[:, 0], t, side="right") - 1
    heading = np.unwrap(np.radians(a[:, 3]))
    return np.stack([np.interp(t, a[:, 0], a[:, 1]) - a[0, 1], np.interp(t, a[:, 0], a[:, 2]) - a[0, 2], np.interp(t, a[:, 0], heading), a[near, 4]], 1).round(5).tolist()


def _turned(x: float, y: float, a: float) -> tuple[float, float]:
    """To the left by a."""
    return x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)


class Loop:
    """Call step() with every picture. The same as class Loop in headset.html, line by line."""

    def __init__(self, plan: dict):
        self.p = plan
        self.t = None
        self.room = [0.0, 0.0, 0.0]  # with the picture before
        self.along = self.across = 0.0  # units
        self.flow = [0.0, 0.0]  # way of the world until now, in m: to the right and ahead
        self.swing = self.speed = 0.0
        self.outside = False
        self.halts, self.halt, self.halt_ends = 0, 0, None  # so many until now; number of the present one among `patches`, 0: none
        self.halt_due = plan["halts"][0][0] if plan["halts"] else None
        self.patch, self.patch_at, self.patch_ended = None, 0.0, None
        self.gains, self.factor, self.gain_ends = 0, 1.0, 0.0
        self.k = -1  # of times
        self.run, self.pause_ends, self.length, self.turn_at, self.reward = 0, None, 0.0, -1.0, False
        self.training = Training(plan["section"]) if plan["kind"] == "tunnel_2d" else None
        self.replayed = 0
        self.told: list[str] = []  # events since they were taken

    # ------------------------------------------------------------------ the way
    def _way(self, t: float, dt: float, room) -> tuple[float, float]:
        """In m and in the axes of the world, before the gain."""
        p, by = self.p, self.p["by"]
        right, ahead, yaw = room[:3]
        if by == REPLAY:
            rows = p["replay"]
            a, b = (rows[min(len(rows) - 1, int(max(0.0, x) / REPLAY_S))] for x in (t - dt, t))
            if int(b[3]) != self.replayed:
                self.replayed = int(b[3])
                self.told.append("mismatch, shown again" if self.replayed else "mismatch ends")
            return b[0] - a[0], b[1] - a[1]
        if by == STEADY:
            return _turned(0.0, p["speed"] * dt, yaw + self.swing) if p["kind"] == "tunnel_2d" else (0.0, p["speed"] * dt)
        if by == WALK:
            way = right - self.room[0], ahead - self.room[1]
        elif by == LEAN:
            far = math.hypot(right, ahead)
            fast = p["speed"] * min(max((far - p["rest"]) / (p["full"] - p["rest"]), 0.0), 1.0) * dt / max(far, 1e-6)
            way = right * fast, ahead * fast
        else:
            way = _turned(room[3] * p["speed"] * dt, room[4] * p["speed"] * dt, yaw)
        return _turned(*way, self.swing)

    def step(self, t: float, room=(0.0, 0.0, 0.0, 0.0, 0.0)) -> dict:
        """t: s since the world began. room: to the right, ahead, turned to the left; thumbstick to the right, ahead (-1 to 1). Returns the values for the shader, for the middle of the head."""
        p, first = self.p, self.t is None
        dt = 0.0 if first else max(0.0, t - self.t)
        if dt > JUMP_S:
            dt = 0.0
        self.reward = False
        if first:
            self.told.append(f"{p['title']} begins")
            self.room = list(room[:3])
            if p["kind"] == "tunnel_2d":
                self.training.begin(t)
                self._begin(room[2])
        self.t = t
        far = math.hypot(room[0], room[1])
        outside = far > p["room"] - (BACK_M if self.outside else 0.0)
        if outside != self.outside:
            self.outside = outside
            self.told.append("too far from the start" if outside else "back")
        if not p["follows"]:
            self.room = list(room[:3])
            return self._grey() if outside else self._in_turn(t)
        x, y = self._way(t, dt, room)
        turned = room[2] - self.room[2]
        self.room = list(room[:3])
        if dt > 0.0:
            self.speed += (math.hypot(x, y) / dt - self.speed) * min(1.0, dt / SMOOTH_S)
        if outside:
            return self._grey()
        if self.pause_ends is None:
            self._mismatch(t)
            self._gain(t)
        left = p["left"] if self.halt and p["patches"][self.halt - 1]["wall"] == "none" else 1.0
        if p["turning"]:
            self.swing += (left - 1.0) * math.remainder(turned, 2 * math.pi)
        f = 1.0 if p["by"] == REPLAY else p["gain"] * self.factor * left
        aside = f if p["kind"] == "tunnel_2d" or p["by"] == REPLAY else left  # in a straight tunnel the gain is for the way along it only
        if self.pause_ends is not None:
            if t < self.pause_ends:
                return self._grey()
            self._begin(room[2])
            x = y = 0.0
        self.flow = [self.flow[0] + x * aside, self.flow[1] + y * f]
        self.across += x * aside / p["unit"]
        self.along += y * f / p["unit"]
        return {"tunnel": self._tunnel, "stripes": self._stripes, "tunnel_2d": self._tunnel_2d, "lfm": self._lfm}[p["kind"]](t)

    def _mismatch(self, t: float) -> None:
        p = self.p
        if self.halt and t >= self.halt_ends:
            self.halt = 0
            self.patch_ended = self.along
            self.halt_due = t + p["halts"][self.halts % len(p["halts"])][0]
            self.told.append("mismatch ends")
        if p["kind"] == "lfm" and self.patch is not None and self.patch_ended is not None:
            behind = self.patch_ended + p["section"]["far"] + LFMTunnel.HALF_WIDTH  # never while the person still sees it
            if self.along > max(self.patch_at + p["section"]["next_after"], behind) or self.patch["wall"] == "none":
                self.patch = None
        if self.halt or self.halt_due is None or t < self.halt_due or self.speed < p["moving"] or (p["kind"] == "lfm" and self.patch is not None):
            return
        _, long, which = p["halts"][self.halts % len(p["halts"])]
        self.halts += 1
        self.halt, self.halt_ends = which + 1, t + long
        self.patch, self.patch_at, self.patch_ended = p["patches"][which], self.along, None
        self.told.append(self.patch["name"])

    def _gain(self, t: float) -> None:
        gains = self.p["gains"]
        if gains and not self.halt and t >= self.gain_ends:
            self.factor, wait, name = gains[self.gains % len(gains)]
            self.gains += 1
            self.gain_ends = t + wait
            self.told.append(name)

    # ------------------------------------------------------------------ the pictures
    def _grey(self) -> dict:
        return {"scene": GREY, "blank": self.p["background"]}

    def _in_turn(self, t: float) -> dict:
        times, noise = self.p["times"], self.p["noise"]
        k = self.k
        while k + 1 < len(times) and (times[k + 1] if noise else times[k + 1][0]) <= t:
            k += 1
        new, self.k = k != self.k, k
        if noise:
            if new:
                self.told.append("dots")
            return {"noise": k}
        at, which = times[k]
        one = self.p["pictures"][which]
        if new:
            self.told.append(one["name"])
        out = dict(one["values"])
        if one["rate"]:
            g = out["grating"]
            out["grating"] = [g[0], g[1], (g[2] + one["rate"] * (t - at)) % (2 * math.pi), g[3]]
        return out

    def _held(self, most: float) -> None:
        """Not through the walls."""
        self.across = min(max(self.across, -most), most)

    def _tunnel(self, t: float) -> dict:
        c = self.p["section"]
        self._held(0.8 * c["half_width"])
        return {"scene": TUNNEL, "position": self.along % c["period"], "pose": [self.across, 0.0], "tunnel": [c["half_width"], c["height"], c["period"], self.p["eye"]]}

    def _stripes(self, t: float) -> dict:
        c = self.p["section"]
        return {"scene": STRIPES, "position": (self.flow[1] * c["cm_per_m"]) % c["period_cm"], "pose": [0.0, 0.0], "tunnel": [1.0, 1.0, c["period_cm"], 0.0]}

    def _lfm(self, t: float) -> dict:
        c, patch, wall, along = self.p["section"], self.patch, [0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
        self._held(0.8 * LFMTunnel.HALF_WIDTH)
        if patch is not None and patch["wall"] != "none":
            wall = [-1.0 if patch["wall"] == "left" else 1.0, patch["low"], patch["high"], 0.0]
            at = self.along if self.patch_ended is None else self.patch_ended  # it goes with the person, and stays on the wall when it has ended
            along = [c["near"] + at - self.along, c["far"] + at - self.along, at - self.patch_at]
        return {"scene": LFM_TUNNEL, "position": self.along % (LFMTunnel.PIECE * LFMTunnel.PIECES), "pose": [self.across, 0.0], "tunnel": [LFMTunnel.HALF_WIDTH, LFMTunnel.HEIGHT, LFMTunnel.PIECE, LFMTunnel.EYE],
                "patch_wall": wall, "patch_along": along}

    def _begin(self, yaw: float) -> None:
        """At the start of the 2D tunnel, which lies in the direction in which the person looks."""
        self.along = self.across = 0.0
        self.swing, self.pause_ends = -yaw, None
        self.length = self.training.length
        at = self.p["runs"][self.run % len(self.p["runs"])][0]
        self.turn_at = at * self.length if at >= 0 else -1.0

    def _tunnel_2d(self, t: float) -> dict:
        p, run, length = self.p, self.run, self.length
        self.along = max(0.0, self.along)
        self._held(Tunnel2D.ACROSS)
        if 0.0 <= self.turn_at < self.along:
            self.turn_at = -1.0
            sign = p["runs"][run % len(p["runs"])][1]
            self.swing += sign * math.radians(p["section"]["perturbation"]["degrees"])
            self.told.append("turned to the left" if sign > 0 else "turned to the right")
        if self.along > length - Tunnel2D.NEAR:
            self.run += 1
            self.pause_ends, self.reward = t + p["section"]["pause_s"], True
            self.training.rewarded(t)
            self.told.append("target reached")
            return self._grey()
        piece, behind = Tunnel2D.PIECE, Tunnel2D.BEHIND
        return {"scene": TUNNEL_2D, "position": self.along, "pose": [self.across, 0.0], "tunnel": [Tunnel2D.HALF_WIDTH, Tunnel2D.HEIGHT, piece, Tunnel2D.EYE],
                "course": [-behind, length // 9 * piece - behind, length * piece - behind, length]}

    def heading(self) -> float:
        """Radians to the left, in the world."""
        return math.remainder(self.room[2] + self.swing, 2 * math.pi)

    def row(self, eye_height: float) -> list:
        """What the file gets after the time (HEAD)."""
        halt = self.replayed if self.p["by"] == REPLAY else self.halt
        return [self.room[0], self.room[1], eye_height, math.degrees(self.room[2]), self.along, self.across, math.degrees(self.heading()), *self.flow, halt, self.p["gain"] * self.factor]


def eyed(picture: dict, right: float, ahead: float, up: float) -> dict:
    """The picture for an eye that is so far (units) from the middle of the head. As in headset.html."""
    if picture["scene"] not in (TUNNEL, TUNNEL_2D, LFM_TUNNEL, 8):
        return picture
    out = {**picture, "position": picture.get("position", 0.0) + ahead, "pose": [picture.get("pose", [0.0])[0] + right, 0.0], "tunnel": [*picture["tunnel"][:3], picture["tunnel"][3] + up]}
    if "patch_along" in picture:
        near, far, moved = picture["patch_along"]
        out["patch_along"] = [near - ahead, far - ahead, moved]
    if picture["scene"] == 8:
        out["course"] = [picture["course"][0] - ahead, picture["course"][1] - ahead, *picture["course"][2:]]
    return out


def turned(a: float) -> tuple:
    """The matrix `turned` of the shader for a screen that shows what is a to the left of straight ahead."""
    c, s = math.cos(a), math.sin(a)
    return (c, s, 0.0, -s, c, 0.0, 0.0, 0.0, 1.0)


def on_screen(plan: Walk, loop: Loop, picture: dict, screen: dict) -> dict:
    """All values of the shader, on a flat screen. screen: plan.screen_values."""
    p, angle = plan.plan, -math.radians(float(plan.world["look_deg"]))
    if p["follows"] and p["by"] == REPLAY:
        rows = p["replay"]
        angle += rows[min(len(rows) - 1, int(max(0.0, loop.t) / REPLAY_S))][2]
    elif p["follows"]:
        angle += loop.heading()
    size = screen["flat_screen"]
    if "noise" in picture:
        picture = noise_picture(plan, picture["noise"])
    return {"shape": 2, "background": p["background"], "display": (size[0], size[1], 0.0, 0.0), "turned": turned(angle), "away": 0.0, "flat_screen": size, "eye": screen["eye"], "sensor": screen["sensor"],
            "sensor_on": float(bool(loop.halt or p["pictures"] and p["pictures"][p["times"][loop.k][1]]["name"] != "grey" or p["noise"] and loop.k % 2 == 0)), "gamma": screen["gamma"],
            **{k: tuple(v) if isinstance(v, list) else v for k, v in picture.items()}}


SEEN = {"shape": 3, "tangents": (-1.0, 1.0, -0.5625, 0.5625), "eye": (0.0, 0.0, 0.0), "gamma": 2.2, "fixation": (0.0, 0.0, 0.0, 0.0)}  # 90 degrees of the view


def in_headset(plan: Walk, picture: dict) -> dict:
    """All values of the shader for the middle of the view in the headset, for the window. picture: with `turned`."""
    if "noise" in picture:
        picture = {**{k: v for k, v in picture.items() if k != "noise"}, **noise_picture(plan, min(int(picture["noise"]), len(plan.plan["noise"]) - 1))}
    w, grey = plan.world, plan.plan["background"]
    return {"background": grey, "blank": grey, **picture, **SEEN, "away": float(plan.settings["headset"]["distance_m"]) or 2.0, "display": (100.0 * w["panel_width_m"], 100.0 * w["panel_height_m"], 0.0, 0.0)}


def noise_picture(plan: Walk, k: int) -> dict:
    from ..vr.noise import packed
    from ..vr.stimuli import NOISE
    n = plan.world["sparse_noise"]
    return {"scene": NOISE, "spots": packed(plan.plan["noise"][k], int(n["size"]), n["blank"])}


class Someone:
    """A simulated person, for a simulated screen: walks to and fro, leans or pushes the thumbstick, with rests."""

    def __init__(self, plan: dict):
        self.p = plan

    def __call__(self, t: float) -> tuple:
        p, moves = self.p, t % 12 < 10
        sway, yaw = 0.02 * math.sin(5 * t), 0.1 * math.sin(0.7 * t)
        if p["by"] == LEAN:
            return sway, p["full"] if moves else 0.0, yaw, 0.0, 0.0
        if p["by"] == STICK:
            return sway, 0.0, yaw, 0.0, 1.0 if moves else 0.0
        far = 0.8 * p["room"]
        return sway, far * (1 - math.cos(p["speed"] / far * t)) / 2 if p["by"] == WALK else 0.0, yaw if p["by"] == WALK else 0.0, 0.0, 0.0
