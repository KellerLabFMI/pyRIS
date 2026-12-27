"""Calibration of the opto laser's scan head on the two-photon field, so that it hits the ROIs as they are marked.

An image of a scanning microscope does not show where a second laser stands: its light arrives during every pixel. So the opto
laser leaves marks that the imaging laser can see. On a slide with a thin, even fluorescent layer:

  calibrate   a grid of volts. At each point the light stays on for a moment and bleaches a spot; the mean images before and after
              it differ only there. Volts and places in the image are fitted in both directions (engine/calibration.py).
  check       marks at places that are given in pixels, with the calibration: how far from them do they come out? Done by itself
              after a calibration, at places between those of the grid, and by hand, for example at the targets.

With a light modulator (slm.py) the places are µm of the hologram in place of volts, and each mark is a pattern of its own.

Everything is one run of the scanner: moves, light and images are at known lines and frames (Pulses, Means), nothing is timed here.
The places are pixels of the full field, so they hold for every region and number of layers, but not for another amplitude of the scanners
(`geometry`), another objective or another wavelength of the opto laser.
"""

from __future__ import annotations

import math
import queue
from dataclasses import replace

import numpy as np

from ..calibration import GalvoCalibration, _box_blur, apply_map, calibrate, fit_map, grid_points
from ..journal import commands
from . import slm
from .opto import Pulses, hologram_pulses, turn_round
from .scan import RESONANT, pixel_time, plain_plan

START = 10  # frames before the first mean image
MIN_SNR = 8.0
MIN_MARKS = 6
EDGE_PX = 3


def seen(mark: dict) -> bool:
    return mark["whole"] and mark["snr"] >= MIN_SNR


def geometry(cfg: dict) -> dict:
    """What decides which place of the tissue a pixel is. After a change the calibration does not hold any more."""
    galvos = {} if cfg["scan"]["mirrors"] == RESONANT else {
        "mirrors": cfg["scan"]["mirrors"], "galvo_x_v": [float(v) for v in cfg["scanner"]["galvo_x_v"]], "pixel_us": pixel_time(cfg)}
    return {**galvos, **(slm.geometry(cfg) if slm.present(cfg) else {}), "pixels": int(cfg["scan"]["pixels"]), "lines": int(cfg["scan"]["lines"]),
            "resonance_hz": float(cfg["scan"]["resonance_hz"]),
            "resonant_amplitude_v": float(cfg["scanner"]["resonant_amplitude_v"]),
            "galvo_v": [float(v) for v in cfg["scanner"]["galvo_v"]],
            "start_delay": int(cfg["digitizer"]["start_delay"]), "samples_per_pixel": int(cfg["digitizer"]["samples_per_pixel"])}


def mark_plan(volts, cfg: dict, line_rate_hz: float, lines: int) -> tuple[Pulses, list]:
    """(pulses, windows): one mark after the other, and the frames [first, end) of the mean images: one before the first mark and
    one after each."""
    g, laser = cfg["galvo"], cfg["laser"]
    volts = np.asarray(volts, float).reshape(-1, 2)
    power, limit = float(g["mark_power_mw"]), float(g["limit_v"])
    if not 0 < power <= float(laser["max_power_mw"]):
        raise ValueError(f"The power for the marks has to be more than 0 and at most {float(laser['max_power_mw']):g} mW.")
    holograms = slm.present(cfg)
    if not holograms and not np.all(np.abs(volts) <= limit):
        raise ValueError(f"A mark would need more than ±{limit:g} V on the galvos of the scan head (galvo.limit_v).")
    settle = max(1, math.ceil(float(g["settle_us"]) * 1e-6 * line_rate_hz))
    burn, average = max(1, round(float(g["mark_ms"]) / 1000 * line_rate_hz)), max(2, int(g["mark_average"]))
    lit = math.ceil((settle + burn) / lines)  # frames with light
    dark = max(0, math.ceil(slm.change_s(cfg) * line_rate_hz / lines) - average) if holograms else 0  # more frames, for the change of the pattern
    first = START + average + np.arange(len(volts), dtype=np.int64) * (lit + 1 + average + dark)
    on = first * lines + settle
    n, zero = len(volts), np.zeros(len(volts), int)
    windows = [(START, START + average)] + [(int(f) + lit + 1, int(f) + lit + 1 + average) for f in first]
    park = tuple(float(v) for v in g["park_v"])
    alone = laser["power_control"] == "analog" and laser["gate"] == "modulator"  # it cannot be switched twice in a line
    turn = turn_round(cfg, line_rate_hz) if cfg["acquisition"]["opto_turn_round"] and not alone else None
    if holograms:  # volts are µm of the hologram here
        patterns = tuple(slm.make_pattern(cfg, ("",), ((math.nan, math.nan),), (p,), (0.0,), power) for p in volts.tolist())
        least = max(p.laser_mw for p in patterns)  # without a modulator one power serves all: a mark near the middle gets a little more
        if laser["power_control"] != "analog":
            patterns = tuple(replace(p, laser_mw=least) for p in patterns)
        pulses = hologram_pulses(cfg, [on, on + burn, zero, zero, np.arange(n)], ("mark",), line_rate_hz, turn, patterns, np.arange(n), laser["power_control"] == "analog", True)
        if isinstance(pulses, str):
            raise ValueError(pulses)
        return pulses, windows
    spots = tuple(("", math.nan, math.nan, float(x), float(y)) for x, y in volts)
    return Pulses(on, on + burn, zero, zero, np.arange(n), ("mark",), line_rate_hz, power, turn, spots,
                  np.append(first * lines, on[-1] + burn + 1), np.vstack([volts, park]), marks=True), windows


def find_mark(before: np.ndarray, after: np.ndarray, skip: int, blur_px: int = 4, window_px: int = 60) -> dict:
    """The place that lost light between two mean images [channel, line, pixel], from the channel that shows it best:
    {"sx", "sy", "snr", "whole"} in pixels of the frame. whole: the edge of the image does not cut it, which would shift its centre.
    The first `skip` lines show nothing."""
    best = {"sx": 0.0, "sy": 0.0, "snr": 0.0, "whole": False}
    for a, b in zip(before, after):
        lost = _box_blur((a[skip:].astype(float) - b[skip:]), blur_px)
        middle = float(np.median(lost))
        noise = 1.4826 * float(np.median(np.abs(lost - middle))) + 1e-9
        y, x = (float(v) for v in np.unravel_index(int(np.argmax(lost)), lost.shape))
        peak = float(lost[int(y), int(x)]) - middle
        if peak / noise <= best["snr"]:
            continue
        for _ in range(5):  # centre of what lost more than half as much as the peak
            y0, x0 = max(0, int(y) - window_px), max(0, int(x) - window_px)
            w = np.clip(lost[y0:int(y) + window_px + 1, x0:int(x) + window_px + 1] - middle - peak / 2, 0, None)
            if w.sum() <= 0:
                break
            y, x = float(w.sum(axis=1) @ np.arange(len(w)) / w.sum()) + y0, float(w.sum(axis=0) @ np.arange(w.shape[1]) / w.sum()) + x0
        rows, columns = np.flatnonzero(w.any(axis=1)) + y0, np.flatnonzero(w.any(axis=0)) + x0
        whole = len(rows) > 0 and min(rows[0], columns[0], lost.shape[0] - 1 - rows[-1], lost.shape[1] - 1 - columns[-1]) >= EDGE_PX
        best = {"sx": x, "sy": y + skip, "snr": peak / noise, "whole": whole}
    return best


def left_out(volts, places, model: str) -> np.ndarray:
    """How far each mark is from where the others predict it, in pixels x, y: an honest error, unlike that of the fit."""
    volts, places = np.asarray(volts, float), np.asarray(places, float)
    out = []
    for k in range(len(volts)):
        rest = np.arange(len(volts)) != k
        out.append(apply_map(fit_map(volts[rest], places[rest], model), volts[k])[0] - places[k])
    return np.array(out)


@commands(name="head", but=("poll",))
class HeadCalibration:
    """Runs in the steps of engine.poll(): no thread, because the marks come one by one with the images."""

    def __init__(self, engine):
        self.e = engine
        self.busy = ""  # what it is doing, in words
        self.error = ""
        self.result: dict | None = None  # {"what", "marks", "of", "mean_um", "max_um", "places": [(wanted, hit), ...]}
        self._job = None
        self._then_check = False

    @property
    def what(self) -> str:
        return "hologram" if self.e.holograms else "scan head"

    # ------------------------------------------------------------------ commands
    def calibrate(self) -> None:
        g, cfg = self.e.cfg["galvo"], self.e.cfg
        if self.e.holograms:
            optics, grid = slm.Optics.of(cfg), grid_points((0.0, 0.0), float(cfg["slm"]["half_range_um"]), int(g["grid"]))
            self._start("Calibrating", [p for p in grid if not slm.problem_at(cfg, optics, p)], None)  # none in the light that is not bent
            return
        self._start("Calibrating", grid_points(g["center_v"], float(g["half_range_v"]), int(g["grid"])), None)

    def check(self, places=None) -> None:
        """Marks at these places (pixels of the full field), else at five places of the field."""
        if self.e.calibration is None:
            raise RuntimeError(f"The {self.what} is not calibrated yet.")
        if places is None or not len(places):
            _, y0, w, h = self._scan().shown
            places = [((0.5 + a) * w, y0 + (0.5 + b) * h) for a, b in ((0, 0), (-0.3, -0.22), (0.22, -0.3), (0.3, 0.22), (-0.22, 0.3))]
            if self.e.holograms:  # as far out as it was calibrated, and not in the light that is not bent
                points = np.array(self.e.calibration.points)[:, 2:4]
                (x0, y0), (x1, y1) = points.min(axis=0), points.max(axis=0)
                places = [((x0 + x1) / 2 + a * (x1 - x0), (y0 + y1) / 2 + b * (y1 - y0)) for a, b in ((-0.3, -0.22), (0.22, -0.3), (0.3, 0.22), (-0.22, 0.3))]
        places = np.asarray(places, float).reshape(-1, 2)
        self._start("Checking", self.e.calibration.pixels_to_volts(places), places)

    def cancel(self) -> None:
        if self.busy:
            self.e.stop()

    def _scan(self):
        """The full field, one layer."""
        cfg = self.e.cfg
        return plain_plan(cfg)

    def _start(self, words, volts, places) -> None:
        if self.busy:
            raise RuntimeError(f"The {self.what} is being calibrated: wait, or press Stop.")
        if self.e.same_beam:
            raise RuntimeError("Nothing to calibrate: the imaging beam itself goes to the targets.")
        e, scan = self.e, self._scan()
        e._require_idle()
        e._require_light()
        e._not_finding()
        e._need("scanner", "digitizer", "laser", *(["slm"] if e.holograms else []))
        pulses, windows = mark_plan(volts, e.cfg, scan.line_rate_hz, scan.roi[3])
        while True:  # left over from an earlier run
            try:
                e._steps.get_nowait()
            except queue.Empty:
                break
        job = e._start_live(scan, pulses, windows)
        self.busy, self.error, self.result = words, "", None
        self._job = {"run": job, "words": words, "volts": np.asarray(volts, float).reshape(-1, 2), "places": places, "last": None, "marks": [], "scan": scan}

    # ------------------------------------------------------------------ steps
    def poll(self) -> None:
        j = self._job
        if j is None:
            if self._then_check and self.e.state == "idle":
                self._then_check = False
                self._try(self.check)
            return
        while len(j["marks"]) < len(j["volts"]):
            try:
                _, kind, data = self.e._steps.get_nowait()
            except queue.Empty:
                break
            if kind != "mean" or data["run"] != j["run"]["run"]:
                continue
            if j["last"] is not None:
                j["marks"].append(find_mark(j["last"], data["image"], j["scan"].flyback_lines))
                self.busy = f"{j['words']}, mark {len(j['marks'])} of {len(j['volts'])}"
            j["last"] = data["image"]
            return  # one per call: finding a mark takes a while
        ended = self.e.job is not j["run"]
        if len(j["marks"]) == len(j["volts"]):
            if not ended:
                if not j["run"]["stop"].is_set():
                    self.e.stop()
                return  # goes on when the scanner stands
            errors = j["run"]["errors"]
            self._end()
            if errors:
                self.error = "; ".join(errors)
            else:
                self._try(self._calibrated if j["places"] is None else self._checked, j)
        elif ended:
            self._end()
            self.error = "; ".join(j["run"]["errors"]) or "Stopped."

    def _end(self) -> None:
        self._job, self.busy = None, ""

    def _try(self, do, *args) -> None:
        try:
            do(*args)
        except Exception as error:
            self.error = str(error)
            self.e._msg(f"{self.what.capitalize()}: {error}", "ERROR")

    def _um(self, d) -> np.ndarray:
        """Lengths in µm of differences in pixels."""
        return np.hypot(*(np.asarray(d, float).reshape(-1, 2) * (self.e.finder.um_per_px() or self.e.cfg["scan"]["um_per_px"])).T)

    def _calibrated(self, j) -> None:
        clear = [k for k, m in enumerate(j["marks"]) if seen(m)]
        if len(clear) < MIN_MARKS:
            raise RuntimeError(f"Only {len(clear)} of {len(j['marks'])} marks were seen as a whole. Are the shutter of the imaging laser open and the PMTs "
                               "on, and is the bleachable layer in focus? If so: more power, longer marks, or a smaller range.")
        volts, places = j["volts"][clear], [(j["marks"][k]["sx"], j["marks"][k]["sy"]) for k in clear]
        model = "poly2" if len(clear) >= 12 else "affine"
        off, most = self._um(left_out(volts, places, model)), float(self.e.cfg["galvo"]["tolerance_um"])
        if np.sqrt(np.mean(off ** 2)) > most:
            raise RuntimeError(f"The marks do not fit together: each is on average {np.sqrt(np.mean(off ** 2)):.1f} µm from where the others predict it "
                               f"(allowed: {most:g} µm, galvo.tolerance_um). The calibration was not taken over.")
        cal = calibrate(j["volts"], [[m if seen(m) else None for m in j["marks"]]], 0, model, MIN_SNR)
        cal.note = f"{'hologram, µm in place of volts' if self.e.holograms else 'scan head of the opto laser'}, two-photon field; {len(clear)} of {len(j['marks'])} marks"
        cal.made_with = geometry(self.e.cfg)
        self.e.set_calibration(cal)
        self.result = self._sum_up("calibrated", len(clear), len(j["marks"]), off, [])
        self.e._msg(f"{self.what.capitalize()} calibrated with {len(clear)} marks, {self.result['mean_um']:.1f} µm from where the others predict them")
        self._then_check = True

    def _checked(self, j) -> None:
        pairs = [(tuple(p), (m["sx"], m["sy"])) for p, m in zip(j["places"].tolist(), j["marks"]) if seen(m)]
        if not pairs:
            raise RuntimeError("None of the marks was seen.")
        off = self._um([np.subtract(hit, wanted) for wanted, hit in pairs])
        self.result = self._sum_up("checked", len(pairs), len(j["marks"]), off, pairs)
        self.e._msg(f"{self.what.capitalize()} checked: {len(pairs)} of {len(j['marks'])} marks seen, {self.result['mean_um']:.1f} µm from their target on average, "
                    f"{self.result['max_um']:.1f} µm at most")

    @staticmethod
    def _sum_up(what, marks, of, off, places) -> dict:
        return {"what": what, "marks": marks, "of": of, "mean_um": float(np.mean(off)), "max_um": float(np.max(off)), "places": places}


def simulated_head(cfg: dict, volts) -> np.ndarray:
    """Where the simulated head really points, in pixels of the full field: turned, scaled, shifted and a little bent."""
    turn, scale, dx, dy = cfg["simulation"]["scan_head"]
    w, h = (float(cfg["scan"][k]) for k in ("pixels", "lines"))
    v = np.asarray(volts, float).reshape(-1, 2) / NOMINAL_V
    a = math.radians(turn)
    v = v @ (scale * np.array([[math.cos(a), math.sin(a)], [-math.sin(a), math.cos(a)]]))
    if turn:
        v = v + 0.01 * v[:, ::-1] ** 2
    return v * (w / 2, h / 2) + (w / 2 + dx, h / 2 + dy)


NOMINAL_V = 2.0  # of the simulated head at the edge of the field


def nominal_calibration(cfg: dict) -> GalvoCalibration:
    """As if the simulated head were mounted perfectly (tests)."""
    v = grid_points((0, 0), NOMINAL_V, 3)
    px = simulated_head({**cfg, "simulation": {**cfg["simulation"], "scan_head": [0, 1, 0, 0]}}, v)
    return GalvoCalibration(fit_map(v, px, "affine"), fit_map(px, v, "affine"), time="nominal", note="simulated scan head",
                            made_with=geometry(cfg))
