"""Holographic stimulation: a spatial light modulator (SLM) splits the beam of the stimulation laser into one spot for each target, so that all targets
of an event get their light at the same time.

  pattern     the targets of an event: places, depths and the power for each. solve() finds the phase that makes these spots, by the weighted
              Gerchberg-Saxton method (Di Leonardo, Ianni and Ruocco 2007, Optics Express 15, 1913), with a part of the pixels only (Pozzi et al.
              2019, Methods and Protocols 2, 2): it takes some hundredths of a second.
  places      pixels of the full two-photon field. A calibration (head.py) says which place of the hologram they are, in µm that follow from the
              optics: slm.focal_mm, pitch_um and the wavelength.
  power       a spot far from the middle gets less light, because the pixels of the SLM are not infinitely small. The weights make up for it, and the power of
              the laser is chosen so that no target gets more than what was entered.
  changes     only in the dark. The SLM has no part in the timing: the next pattern is written when the last pulse of the one before is over, and a
              pulse gets light only if the SLM has said that its pattern is there (Keeper). A pulse whose pattern is not there in time stays dark, and
              the recording says so.

What the SLM does not bend stays in the middle, the zero order. It has to be blocked in the light path; targets near it are refused.

Not tried with a real SLM."""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..device import Wire
from .devices import WORLD, Device

ITERATIONS, CALM, FEW = 25, 4, 40000  # pixels of the SLM with which the weights are found
MARGIN_S = 0.01  # after the last pulse of a pattern, until the next one may be written
RESERVE_S = 0.1  # on top of what a change takes
LOOK_S = 0.003  # so often the scan is looked at
CHUNK_S = 0.1  # the board of the pulses gets so much at a time
UNEVEN = 0.9  # a target that gets less than this share of its power is told


def _unknown(key):
    """Is it not in the file of this SLM in devices/?"""
    def ask(cfg):
        from ...drivers import devices  # which needs the engine itself
        d = devices().get(cfg["hardware"]["slm"])
        return d is None or key not in d.settings.get("slm", {})
    return ask


OPTICS = (  # what every SLM needs
    Wire("slm.pixels", "Pixels: width, height", "text", applies=_unknown("pixels"), hint="Of the SLM itself, also if the screen that drives it is larger"),
    Wire("slm.pitch_um", "Size of a pixel (µm)", "number", applies=_unknown("pitch_um")),
    Wire("slm.focal_mm", "Focal length of the objective / magnification (mm)", "number",
         hint="The magnification with which the SLM is imaged onto the back aperture of the objective: 2 if the image there is twice as large"),
    Wire("slm.correction_file", "Picture that makes the SLM flat (.bmp)", "file", needed=False, hint="Comes with most SLMs, for one wavelength"),
)


class Slm(Device):
    """show() returns when the pattern is written; the liquid crystal then needs slm.settle_ms."""

    size = None  # pixels as the device says them: width, height

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d = cfg["slm"]
        self.correction = 0.0
        self.shown = ""

    def ready(self, size=None) -> None:
        """Called by open(): settings and correction fit the device, and nothing is bent."""
        wanted = pixels(self.d)
        self.size = size or wanted
        if wanted and wanted != tuple(self.size):
            raise RuntimeError(f"it has {self.size[0]} x {self.size[1]} pixels, the settings say {wanted[0]} x {wanted[1]} (slm.pixels)")
        if len(self.size) != 2:
            raise RuntimeError("not entered in the rig file: slm.pixels")
        if not 1 <= float(self.d["two_pi_level"]) <= 256:
            raise RuntimeError("slm.two_pi_level has to be 1 to 256")
        if self.d["correction_file"]:
            image = read_bmp(self.d["correction_file"])
            if image.shape[0] < self.size[1] or image.shape[1] < self.size[0]:
                raise RuntimeError(f"the picture that makes it flat has only {image.shape[1]} x {image.shape[0]} pixels (slm.correction_file)")
            self.correction = image[:self.size[1], :self.size[0]].astype(np.float32)
        self.flat()

    def levels(self, phase_) -> np.ndarray:
        """Grey values for a phase [row, column]. The correction is in grey values of 0 to 255 for 0 to 2π."""
        turns_ = np.asarray(phase_, np.float32) / (2 * np.pi) + np.asarray(self.correction, np.float32) / 256
        grey = np.rint((turns_ % 1.0) * float(self.d["two_pi_level"]))
        return np.where(grey > 255, 0, grey).astype(np.uint8)

    def show(self, phase_) -> None:
        phase_ = np.asarray(phase_)
        if phase_.shape != (self.size[1], self.size[0]) or not np.all(np.isfinite(phase_)):
            raise ValueError(f"a pattern for this SLM has {self.size[0]} x {self.size[1]} pixels")
        self.shown = ""
        self._write(np.ascontiguousarray(self.levels(phase_)))
        self.shown = "pattern"

    def flat(self) -> None:
        """Nothing is bent: all light goes to the zero order, which is blocked."""
        self.show(np.zeros((self.size[1], self.size[0]), np.float32))
        self.shown = "flat"

    def _write(self, levels) -> None:
        raise NotImplementedError

    def status(self) -> dict:
        return {"shown": self.shown}

    def close(self) -> None:
        try:
            if self.connected:
                self.flat()
        finally:
            super().close()


def pixels(s: dict) -> tuple:
    """Width and height as they were entered: a list, or a text with a comma or x between them."""
    given = s["pixels"] or ()
    given = given.lower().replace("x", ",").split(",") if isinstance(given, str) else given
    try:
        out = tuple(int(v) for v in given)
    except ValueError:
        out = (0,)
    if out and (len(out) != 2 or min(out) < 16):
        raise ValueError(f"slm.pixels: {s['pixels']} is not a width and a height, for example 1024, 1024.")
    return out


def read_bmp(path) -> np.ndarray:
    """A grey picture [row, column] of 8 or 24 bits, not compressed: so the makers give the correction of an SLM."""
    data = Path(path).read_bytes()

    def number(at, n=4):
        return int.from_bytes(data[at:at + n], "little", signed=n == 4)
    if data[:2] != b"BM" or len(data) < 54:
        raise RuntimeError(f"{Path(path).name} is not a .bmp picture")
    start, width, height, bits, packed = number(10), number(18), number(22), number(28, 2), number(30)
    if bits not in (8, 24) or packed or width < 1 or not height:
        raise RuntimeError(f"{Path(path).name}: only pictures of 8 or 24 bits that are not compressed can be read")
    row = (width * bits // 8 + 3) // 4 * 4
    if start < 54 or len(data) < start + row * abs(height):
        raise RuntimeError(f"{Path(path).name} is cut off")
    out = np.frombuffer(data, np.uint8, row * abs(height), start).reshape(abs(height), row)
    out = out[:, 1:width * 3:3] if bits == 24 else _palette(data)[out[:, :width]]
    return out[::-1] if height > 0 else out


def _palette(data) -> np.ndarray:
    at = 14 + int.from_bytes(data[14:18], "little")
    n = int.from_bytes(data[46:50], "little") or 256
    colours, out = np.frombuffer(data, np.uint8, 4 * min(n, 256), at).reshape(-1, 4), np.zeros(256, np.uint8)
    out[:len(colours)] = colours[:, 1]
    return out


def present(cfg: dict) -> bool:
    return cfg["hardware"].get("slm", "none") != "none" and cfg["laser"].get("beam") != "imaging"


@dataclass(frozen=True)
class Optics:
    """What decides where a phase sends the light. All lengths in µm."""
    size: tuple  # pixels: width, height
    pitch: float
    focal: float  # of the objective, as seen from the SLM: divided by the magnification of the SLM on its back aperture
    wavelength: float
    index: float
    beam: float  # diameter (1/e²) on the SLM; 0: lit evenly
    curve: tuple = ()  # ((distance from the middle, relative power), ...) measured; empty: calculated

    @classmethod
    def of(cls, cfg: dict) -> "Optics":
        s, nm = cfg["slm"], float(cfg["laser"]["wavelength_nm"] or 0)
        missing = [f"slm.{k}" for k in ("pixels", "pitch_um", "focal_mm") if not s[k]] + ([] if nm > 0 else ["laser.wavelength_nm"])
        if missing:
            raise ValueError(f"Holograms need these settings: {', '.join(missing)}.")
        out = cls(pixels(s), float(s["pitch_um"]), float(s["focal_mm"]) * 1000, nm / 1000, float(s["index"]),
                  float(s["beam_mm"] or 0) * 1000, tuple((float(a), float(b)) for a, b in s["efficiency"] or ()))
        numbers = (*out.size, out.pitch, out.focal, out.index)
        if not all(math.isfinite(v) and v > 0 for v in numbers) or out.beam < 0:
            raise ValueError("The settings of the SLM (slm.pixels, pitch_um, focal_mm, index) have to be larger than 0.")
        if min(out.size) * out.pitch / 2 >= out.index * out.focal:
            raise ValueError("slm.focal_mm is too short for the size of the SLM. It is the focal length of the objective divided by the magnification with "
                             "which the SLM is imaged onto its back aperture.")
        if any(not 0 < b <= 1 for _, b in out.curve) or [a for a, _ in out.curve] != sorted({a for a, _ in out.curve}):
            raise ValueError("slm.efficiency: pairs of distance (µm, increasing) and relative power (0 to 1).")
        return out

    @property
    def reach(self) -> float:
        """Farthest from the middle in x and in y: beyond it two pixels are not enough for a period."""
        return self.wavelength * self.focal / (2 * self.pitch)

    def share(self, um) -> np.ndarray:
        """Of the light that arrives at these places, compared with one near the middle."""
        um = np.asarray(um, float).reshape(-1, 2)
        if self.curve:
            return np.interp(np.hypot(*um.T), *zip(*self.curve))
        return np.prod(np.sinc(um / (2 * self.reach)) ** 2, axis=1)

    def axes(self) -> tuple[np.ndarray, np.ndarray]:
        """Places of the columns and rows of the SLM."""
        return tuple((np.arange(n) - (n - 1) / 2) * self.pitch for n in self.size)

    def light(self, r2) -> np.ndarray:
        """Amplitude of the beam at this squared distance from the middle."""
        return np.ones_like(r2) if not self.beam else np.exp(-4 * r2 / self.beam ** 2)

    def bend(self, r2) -> np.ndarray:
        """Phase for each µm of depth. Corners of the SLM that lie outside any aperture get that of its edge."""
        return 2 * np.pi / self.wavelength * (np.sqrt(np.maximum(self.index ** 2 - r2 / self.focal ** 2, 0)) - self.index)


@dataclass(frozen=True)
class Pattern:
    """What the SLM shows for an event."""
    names: tuple
    px: tuple  # (x, y) in pixels of the full field
    um: tuple  # (x, y, z) of the hologram
    z_um: tuple  # as the user sees it: deeper than the imaging plane
    mw: tuple  # wanted at each target
    laser_mw: float  # what the laser has to give, as if all of it went into one spot near the middle
    got: tuple  # mW at each target
    weights: tuple  # complex, of each spot


@lru_cache(maxsize=512)
def solve(optics: Optics, um: tuple, goal: tuple) -> tuple[tuple, tuple]:
    """(weights, share of the light in each spot) for spots at um whose light shall be in the proportions of goal."""
    places, goal = np.array(um, float).reshape(-1, 3), np.array(goal, float)
    if len(places) == 1:
        return (1 + 0j,), (1.0,)
    chance = np.random.default_rng(1)  # always the same: the same targets give the same hologram
    x, y = optics.axes()
    few = min(FEW, len(x) * len(y))
    at = chance.choice(len(x) * len(y), few, replace=False)
    x, y = x[at % len(x)], y[at // len(x)]
    r2 = x ** 2 + y ** 2
    k = 2 * np.pi / (optics.wavelength * optics.focal)
    waves = np.exp(1j * (k * (np.outer(places[:, 0], x) + np.outer(places[:, 1], y)) + np.outer(places[:, 2], optics.bend(r2)))).astype(np.complex64)
    light = optics.light(r2).astype(np.float32)
    light /= light.sum()
    want = np.sqrt(goal / goal.sum())
    weight, turn, best = want.copy(), chance.uniform(0, 2 * np.pi, len(places)), None
    for k in range(ITERATIONS):
        weights = weight * np.exp(1j * turn)
        spots = _spots(waves, light, weights)
        size = np.maximum(np.abs(spots), 1e-6)
        ratio = want / size
        if best is None or ratio.max() / ratio.min() < best[0]:
            best = ratio.max() / ratio.min(), weights, np.abs(spots) ** 2
        turn = np.angle(spots)
        weight = weight * ratio ** (CALM / (CALM + k))  # smaller and smaller steps: with two or three spots whole ones go to and fro for ever
        weight /= np.linalg.norm(weight)
    return tuple(best[1].tolist()), tuple(best[2].tolist())


def _spots(waves, light, weights) -> np.ndarray:
    field = weights.astype(np.complex64) @ waves
    field = light * field / np.maximum(np.abs(field), 1e-12)
    return waves.conj() @ field


def phase(optics: Optics, um: tuple, weights: tuple) -> np.ndarray:
    """The phase of every pixel of the SLM [row, column], 0 to 2π."""
    places, weights = np.array(um, float).reshape(-1, 3), np.array(weights)
    x, y = optics.axes()
    k = 2 * np.pi / (optics.wavelength * optics.focal)
    field, bend = np.zeros((len(y), len(x)), np.complex64), None
    for z in np.unique(places[:, 2]):
        own = places[:, 2] == z
        rows = np.exp(1j * k * np.outer(y, places[own, 1])) * weights[own]
        plane = rows.astype(np.complex64) @ np.exp(1j * k * np.outer(places[own, 0], x)).astype(np.complex64)
        if z:
            bend = optics.bend(x[None] ** 2 + y[:, None] ** 2) if bend is None else bend
            plane *= np.exp(1j * z * bend).astype(np.complex64)
        field += plane
    return np.angle(field) % (2 * np.pi)


def spots_of(optics: Optics, shown: np.ndarray, um) -> np.ndarray:
    """Share of the light that a phase [row, column] sends to these places (tests, simulated SLM)."""
    x, y = optics.axes()
    r2 = x[None] ** 2 + y[:, None] ** 2
    light = optics.light(r2)
    k = 2 * np.pi / (optics.wavelength * optics.focal)
    field, out = light / light.sum() * np.exp(1j * shown), []
    for a, b, z in np.array(um, float).reshape(-1, 3):
        there = field * np.exp(-1j * z * optics.bend(r2)) if z else field
        out.append(abs(np.exp(-1j * k * b * y) @ there @ np.exp(-1j * k * a * x)) ** 2)
    return np.array(out)


def problem_at(cfg: dict, optics: Optics, um) -> str:
    """Why no spot may be sent to this place of the hologram (x, y in µm), or an empty text."""
    x, y = (float(v) for v in um[:2])
    far, near, reach = math.hypot(x, y), float(cfg["slm"]["zero_order_um"]), optics.reach
    if not math.isfinite(far):
        return "it has no place."
    if far < near:
        return f"it is {far:.0f} µm from the light that the SLM does not bend (allowed: {near:g} µm or more, slm.zero_order_um)."
    most = float(cfg["slm"]["field_um"] or math.inf)
    if max(abs(x), abs(y)) > reach or far > most:
        return f"it is {far:.0f} µm from the middle, and the SLM reaches {min(reach, most):.0f} µm."
    return ""


def make_pattern(cfg: dict, names, px, um, z_um, mw: float) -> Pattern:
    """mw: for each target. ValueError says what is not possible."""
    s, optics = cfg["slm"], Optics.of(cfg)
    most = float(s["max_mw_per_target"])
    if not 0 < mw <= most:
        raise ValueError(f"{mw:g} mW for each target is outside 0 to {most:g} mW (slm.max_mw_per_target).")
    scale = s["z_scale"]
    if any(z_um) and not scale:
        raise ValueError("targets at other depths need the measured scale of the depth (slm.z_scale).")
    places = []
    for name, (x, y), z in zip(names, um, z_um):
        wrong = problem_at(cfg, optics, (x, y))
        if wrong:
            raise ValueError(f"{name}: {wrong}")
        if not abs(z) <= float(s["max_z_um"]):
            raise ValueError(f"{name}: {z:g} µm from the imaging plane is more than ±{float(s['max_z_um']):g} µm (slm.max_z_um).")
        places.append((round(float(x), 3), round(float(y), 3), round(z / float(scale), 3) if z else 0.0))
    if len(set(places)) < len(places):
        raise ValueError("two targets of one event are at the same place.")
    share = optics.share([p[:2] for p in places])
    weights, light = solve(optics, tuple(places), tuple((mw / share).round(6).tolist()))
    each = np.array(light) * share  # at each target for each mW of the laser
    laser = float(mw / each.max())  # so that none gets more than was entered
    return Pattern(tuple(names), tuple((float(x), float(y)) for x, y in px), tuple(places), tuple(float(z) for z in z_um), (float(mw),) * len(places), laser,
                   tuple((laser * each).tolist()), weights)


def geometry(cfg: dict) -> dict:
    """What a calibration of the hologram depends on, besides the scan."""
    s = cfg["slm"]
    return {"slm_pitch_um": float(s["pitch_um"] or 0), "slm_focal_mm": float(s["focal_mm"] or 0), "nm": float(cfg["laser"]["wavelength_nm"] or 0)}


def change_s(cfg: dict) -> float:
    """From the last light of a pattern to the first light of the next one, at least."""
    s = cfg["slm"]
    return float(s["ahead_s"]) + CHUNK_S + MARGIN_S + (float(s["write_ms"]) + float(s["settle_ms"])) / 1000 + RESERVE_S


def simulated_field(cfg: dict, um) -> np.ndarray:
    """Where the simulated microscope has these places of the hologram, in pixels of the full field."""
    turn, scale, dx, dy = cfg["simulation"]["slm"]
    a, w, h = math.radians(turn), float(cfg["scan"]["pixels"]), float(cfg["scan"]["lines"])
    um = np.asarray(um, float).reshape(-1, np.shape(um)[-1])[:, :2] @ (scale * np.array([[math.cos(a), math.sin(a)], [-math.sin(a), math.cos(a)]]))
    return um / np.array(cfg["scan"]["um_per_px"], float) + (w / 2 + dx, h / 2 + dy)


# ---------------------------------------------------------------------------------- during a scan
def turns(which) -> np.ndarray:
    """For each pulse the number of its turn: pulses that follow each other with the same pattern are one."""
    which = np.asarray(which)
    return np.cumsum(np.append(0, np.diff(which) != 0))


class Keeper:
    """In the process of the scan. It asks for the pattern of the next turn when the light of the one before is over, and lets a pulse through only if the
    SLM has told that its pattern is there. What was let through once stays so until the end of the pulse."""

    def __init__(self, pulses, world):
        self.p, self.world, self.turn = pulses, world, turns(pulses.which)
        self._wanted, self._shown = WORLD.index("slm_wanted"), WORLD.index("slm_shown")
        last = np.append(np.flatnonzero(np.diff(self.turn)), len(self.turn) - 1)
        self.ends = pulses.off[last] + math.ceil(MARGIN_S * pulses.line_rate_hz)
        self.let: dict[int, bool] = {}
        self.dark: list[int] = []  # numbers of the pulses that got no light
        self._lock = threading.Lock()

    def played(self, line: int) -> None:
        """So many lines are over."""
        turn = int(np.searchsorted(self.ends, line, side="right"))
        if turn < len(self.ends) and self.world is not None:
            number = float(self.p.show_from + turn)
            if self.world[self._wanted] < number:
                self.world[self._wanted] = number

    def lit(self, first: int, end: int) -> np.ndarray:
        """For each of these lines, which are given to the board now: may there be light?"""
        out = np.zeros(end - first, bool)
        there = -1.0 if self.world is None else float(self.world[self._shown])
        a, b = np.searchsorted(self.p.off, first, side="right"), np.searchsorted(self.p.on, end, side="left")
        with self._lock:
            for k in range(int(a), int(b)):
                if k not in self.let:
                    self.let[k] = there == self.p.show_from + self.turn[k]
                    if not self.let[k]:
                        self.dark.append(k)
                if self.let[k]:
                    out[max(0, int(self.p.on[k]) - first):max(0, int(self.p.off[k]) - first)] = True
        return out


class Shower:
    """In the main process: writes the patterns to the SLM as the Keeper asks for them."""

    def __init__(self, link, world, optics: Optics, pulses, settle_s: float, on_problem):
        self.link, self.world, self.optics, self.p, self.settle_s, self.on_problem = link, world, optics, pulses, settle_s, on_problem
        self._wanted, self._shown = WORLD.index("slm_wanted"), WORLD.index("slm_shown")
        first = np.append(0, np.flatnonzero(np.diff(turns(pulses.which))) + 1)
        self.order = [int(pulses.which[k]) for k in first]
        self.slowest_s = 0.0
        self._next, self._end, self._thread = None, threading.Event(), None

    def _phase(self, turn: int) -> np.ndarray:
        p = self.p.patterns[self.order[turn]]
        return phase(self.optics, p.um, p.weights)

    def _show(self, turn: int, image) -> None:
        self.world[self._shown] = -1.0
        begin = time.perf_counter()
        self.link.do(lambda d: d.show(image), quiet=True).result(timeout=10)
        self.slowest_s = max(self.slowest_s, time.perf_counter() - begin)
        if self._end.wait(self.settle_s):
            return
        self.world[self._shown] = float(self.p.show_from + turn)

    def start(self) -> None:
        """Returns when the first pattern is there."""
        self.world[self._wanted] = float(self.p.show_from)
        self._show(0, self._phase(0))
        if len(self.order) > 1:
            self._thread = threading.Thread(target=self._go_on, name="patterns of the SLM", daemon=True)
            self._thread.start()

    def _go_on(self) -> None:
        try:
            for turn in range(1, len(self.order)):
                image = self._phase(turn)  # while the one before is on
                while self.world[self._wanted] < self.p.show_from + turn:
                    if self._end.wait(LOOK_S):
                        return
                self._show(turn, image)
        except Exception as error:
            if not self._end.is_set():
                self.on_problem(f"SLM: {str(error) or 'no answer'}. The pulses that follow stay dark.")

    def stop(self) -> None:
        """Called when the light is off. The SLM then bends nothing: all light would go to the block of the zero order."""
        self._end.set()
        self.world[self._shown] = -1.0
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)
        self.link.do(lambda d: d.flat(), "flat")
