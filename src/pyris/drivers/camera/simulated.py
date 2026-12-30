"""Simulated camera: a synthetic cortex, for trying everything without a rig."""

from __future__ import annotations

import datetime as _dt
import math
import queue
import time

import numpy as np

from ...engine.camera import Camera
from ...engine.config import exposure_inputs, light_places, line_time_us, top_count
from ...engine.registration import simulated_movement
from ...engine.widfile import encode_pco_timestamp


class SimulatedCamera(Camera):
    """Synthetic cortex with slow activity, LED-dependent brightness, a laser spot where
    the galvos point (through a hidden 'true' calibration), and pco-style time stamps.

    In external mode it waits for trigger events from the simulated board: one dict per
    frame with the light this camera saw: {'led': [fraction per LED], 'laser': fraction,
    'galvo': (x_v, y_v), 'tick': board tick}.
    In internal mode it times itself. If its exposure output is entered (board.camera_exposure_in), it tells the simulated
    board when its first exposure starts and its period, and gets such an event for each frame too.
    """

    driver, title, simulated = "simulated", "Simulated camera", True
    name = "simulated camera"

    def __init__(self, cfg: dict, index: int, trigger_queue=None, static_state=None):
        super().__init__(cfg, index)
        self.triggers = trigger_queue
        # shared array, see engine.static_state. Per camera: start of its first exposure, frame period
        self.static = static_state
        self._late = None  # a light that came for a later frame
        self.counter = 0
        self.running = False
        self._next = 0.0
        sim = cfg["simulation"]
        self.true_map = np.asarray(sim["true_volts_to_px"], dtype=float)
        # all but the first: slightly shifted, and every other one mirrored, as behind a dichroic splitter
        self.cam_shift = (6.0 * index, -4.0 * index)
        self.spot_sigma = float(sim["spot_sigma_px"])
        self.moves = float(sim.get("moves_px", 0))
        self._rng = np.random.default_rng(index + 1)
        self.fibers = None
        if sim.get("fibers"):
            from ...engine.fiber.simulation import FiberWorld
            self.fibers = FiberWorld(cfg)
        self.miniscope = None
        if sim.get("miniscope"):
            from ...engine.miniscope.simulation import MiniscopeWorld
            self.miniscope = MiniscopeWorld(cfg)
        self._stamps = self.fibers is None and self.miniscope is None  # the time in the first pixels, as pco cameras do
        self._fan, self._setpoint = "Medium", 0.0
        self.target_mode = False  # fluorescent slide instead of a brain

    def open(self) -> dict:
        if f"camera {self.index}" in (self.cfg["simulation"].get("not_connected") or []):
            raise RuntimeError("simulated: not connected")
        if self._stamps:
            self._make_world()
        return {"model": self.name, "sensor": (self.sensor_width, self.sensor_height),
                "line_time_s": line_time_us(self.cfg) * 1e-6, "serial": 1000 + self.index}

    def adjust(self, settings) -> None:
        if self.miniscope is not None:
            self.miniscope.adjust(settings)

    FANS = ["High", "Medium", "Low"]

    def cooling(self) -> dict:
        return {"fans": self.FANS, "fan": self._fan, "range_c": (-25.0, 25.0), "setpoint_c": self._setpoint, "sensor_c": self._setpoint}

    def set_fan(self, word) -> None:
        if word not in self.FANS:
            raise ValueError(f"choose {', '.join(self.FANS)}")
        self._fan = word

    def set_temperature(self, setpoint_c) -> None:
        if not -25 <= float(setpoint_c) <= 25:
            raise ValueError("possible are -25 to 25 °C")
        self._setpoint = float(setpoint_c)

    def _make_world(self) -> None:
        h, w = self.sensor_height // 4, self.sensor_width // 4
        rng = np.random.default_rng(42)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        cy, cx = h / 2, w / 2
        r = np.sqrt(((yy - cy) / (0.45 * h)) ** 2 + ((xx - cx) / (0.42 * w)) ** 2)
        brain = np.clip(1.2 - r, 0, 1) ** 0.5
        vessels = np.zeros((h, w), np.float32)
        for _ in range(18):
            x, y = rng.uniform(0, w), rng.uniform(0, h)
            ang = rng.uniform(0, 2 * math.pi)
            for step in range(260):
                ang += rng.normal(0, 0.08)
                x += math.cos(ang)
                y += math.sin(ang)
                if 0 <= x < w and 0 <= y < h:
                    vessels[int(y), int(x)] = 1
        k = np.ones(3, np.float32) / 3
        for _ in range(2):
            vessels = np.apply_along_axis(lambda m: np.convolve(m, k, "same"), 0, vessels)
            vessels = np.apply_along_axis(lambda m: np.convolve(m, k, "same"), 1, vessels)
        base = brain * (1 - 0.7 * np.clip(vessels * 3, 0, 1))
        self._world = np.kron(base, np.ones((4, 4), np.float32))  # full sensor
        # three activity blobs (sensor pixels)
        self._blobs = [(0.35, 0.4, 0.3), (0.65, 0.45, 0.7), (0.5, 0.7, 1.3)]

    def configure(self, roi, binning, exposure_s, mode, fps=20.0) -> None:
        self.roi = [int(v) for v in roi]
        self.binning = int(binning)
        self.exposure_s = float(exposure_s)
        self.mode = mode
        self.fps = float(fps)
        x0, y0, w, h = self.roi
        b = self.binning
        if self.fibers is not None:
            self.fibers.configure(self.roi, b, self.exposure_s)
        elif self.miniscope is None:
            self._configure_world(x0, y0, w, h, b)
        self._expose(0.0)
        wired = [i for i, term in enumerate(exposure_inputs(self.cfg)) if term]
        follows = bool(self.cfg["simulation"].get("board_clock", True))  # the simulated board can follow a camera
        self._followed = mode == "internal" and follows and self.index in wired and self.triggers is not None
        # simulation.camera_rate: how much faster than planned this camera runs, as no two clocks are the same (tests)
        self.period_s = 1.0 / (self.fps * float(self.cfg["simulation"].get("camera_rate", 1.0)))

    def _configure_world(self, x0, y0, w, h, b) -> None:
        cut = self._world[y0:y0 + h, x0:x0 + w]
        self._base = cut.reshape(h // b, b, w // b, b).mean(axis=(1, 3))
        hh, ww = self._base.shape
        yy, xx = np.mgrid[0:hh, 0:ww].astype(np.float32)
        self._sx = x0 + (xx + 0.5) * b - 0.5
        self._sy = y0 + (yy + 0.5) * b - 0.5
        self._blob_maps = [(self._base * np.exp(-(((self._sx / self.sensor_width - bx) ** 2
                                                   + (self._sy / self.sensor_height - by) ** 2) / (2 * 0.06 ** 2))))
                           .astype(np.float32) for bx, by, _ in self._blobs]
        # Precomputed shot noise for a typical brightness (cheap: no sqrt per frame).
        typical = 100.0 + 900.0 * self.exposure_s * 100.0 * self._base
        self._noise = [(self._rng.normal(0, 1, self._base.shape) * np.sqrt(typical) * 0.5).astype(np.float32)
                       for _ in range(4)]
        self._xs = self._sx[0]
        self._ys = self._sy[:, 0]

    def _expose(self, first: float) -> None:
        """Tell the board when the first exposure starts; 0: the camera is not running."""
        if self.static is not None and len(self.static) > 6 + 2 * self.index:
            self.static[6 + 2 * self.index] = self.period_s or 0.0
            self.static[5 + 2 * self.index] = first

    def _light_of(self, exposure: int) -> dict:
        """Light of one exposure of the free-running camera; dark if the board does not play (any more)."""
        end = time.perf_counter() + 0.5
        while True:
            light, self._late = self._late, None
            try:
                light = light or self.triggers.get(timeout=max(0.0, end - time.perf_counter()))
            except queue.Empty:
                return {}
            if light["exposure"] >= exposure:
                if light["exposure"] > exposure:
                    self._late = light
                    return {}
                return light

    def start(self) -> None:
        self.running = True
        self.counter = 0
        self._ready_frames = None
        if self.cfg["simulation"].get("prerendered"):
            # drawing a frame takes longer than a real camera's frame period: for tests at the full
            # data rate, draw a few frames now and hand out copies of them
            self._t0 = time.perf_counter()
            on = {"led": [1.0] * len(self.cfg["leds"]), "laser": 0, "galvo": (0, 0)}
            self._ready_frames = [self._render(on) for _ in range(8)]
        self._next = time.perf_counter()
        self._t0 = time.perf_counter()
        if self.triggers is not None:
            try:
                while True:
                    self.triggers.get_nowait()
            except queue.Empty:
                pass
        self._late = None
        if self._followed:
            self._next = time.perf_counter() + 0.005
            self._expose(self._next)

    def backlog(self) -> int:
        try:
            return self.triggers.qsize() if self.triggers is not None else 0
        except NotImplementedError:  # macOS
            return 0

    def _render(self, light: dict) -> np.ndarray:
        own = self.cam_cfg["led"]
        leds = light.get("led", [0, 0])
        exp_ms = self.exposure_s * 1e3
        t = time.perf_counter() - self._t0
        if self.fibers is not None:
            self.frame_time_s = self.counter * (self.period_s or 0.0)
            return np.minimum(self.fibers.render(light, t), np.uint16(top_count(self.cfg)))
        if self.miniscope is not None:
            t = self.frame_time_s = self.counter * (self.period_s or 0.0)
            self.values = self.miniscope.values(self.counter, t)
            return self.miniscope.render(t)
        scale = np.float32(900.0 * exp_ms / 10.0 * math.exp(-abs(light.get("focus_um", 0.0)) / 100.0))  # dimmer away from 0 µm
        if self.target_mode:
            img = np.full(self._base.shape, 100.0 + 0.02 * scale, np.float32)
        else:
            gain_own = 1.0 if self.index == 0 else 0.7
            others = sum(v for j, v in enumerate(leds) if j != own)
            own_l = np.float32(scale * (gain_own * leds[own] + 0.12 * others))
            img = self._base * own_l
            img += np.float32(100.0)
            for m, (_, _, f) in zip(self._blob_maps, self._blobs):
                img += m * np.float32(scale * gain_own * leds[own] * 0.08 * math.sin(2 * math.pi * f * t))
        if self.moves and not self.target_mode:
            img = np.roll(img, [round(v / self.binning) for v in simulated_movement(t, self.moves)], (0, 1))
        if light.get("laser", 0) > 0:
            vx, vy = light["galvo"]
            m = self.true_map
            px = m[0, 0] * vx + m[0, 1] * vy + m[0, 2] + 0.6 * vx * vx + self.cam_shift[0]  # a bit of lens distortion
            py = m[1, 0] * vx + m[1, 1] * vy + m[1, 2] + self.cam_shift[1]
            if self.index % 2:
                px = self.sensor_width - 1 - px  # mirrored channel
            amp = 3000.0 * light["laser"] * (1.0 if self.target_mode else 0.3)
            # draw only a small patch around the spot
            r = 4 * self.spot_sigma
            cols = np.flatnonzero(np.abs(self._xs - px) < r)
            rows = np.flatnonzero(np.abs(self._ys - py) < r)
            if len(cols) and len(rows):
                gx = np.exp(-((self._xs[cols] - px) ** 2) / (2 * self.spot_sigma ** 2))
                gy = np.exp(-((self._ys[rows] - py) ** 2) / (2 * self.spot_sigma ** 2))
                img[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1] += (amp * np.outer(gy, gx)).astype(np.float32)
        img += self._noise[self.counter % len(self._noise)]
        np.clip(img, 0, top_count(self.cfg), out=img)
        frame = img.astype(np.uint16)
        encode_pco_timestamp(frame, self.counter + 1, _dt.datetime.now())
        return frame

    def read(self, timeout_s=0.5):
        if not self.running:
            return None
        if self.mode == "external":
            try:
                light = self.triggers.get(timeout=timeout_s)
            except queue.Empty:
                return None
            if light is None:
                return None
        else:
            now = time.perf_counter()
            # followed by the board: a frame is there when its exposure has ended
            wait = self._next - now + (self.period_s if self._followed else 0.0)
            if wait > timeout_s:
                time.sleep(timeout_s)
                return None
            if wait > 0:
                time.sleep(wait)
            if self._followed:  # the exposures go on, however slow this program is
                self._next += self.period_s
                light = self._light_of(self.counter)
            else:
                self._next = max(self._next + self.period_s, time.perf_counter() - 0.5)
                st = list(self.static) if self.static is not None else [1, 1, 0, 0, 0]
                light = {"led": [st[k] for k in light_places(self.cfg)] if self.static is not None else [1] * len(self.cfg["leds"]), "laser": st[2], "galvo": (st[3], st[4])}
        if self._ready_frames:
            frame = self._ready_frames[self.counter % len(self._ready_frames)].copy()
            if self._stamps:
                encode_pco_timestamp(frame, self.counter + 1, _dt.datetime.now())
        else:
            frame = self._render(light)
        self.counter += 1
        if self.counter == (self.cfg["simulation"].get("fails_at") or {}).get(self.index):
            raise RuntimeError("simulated: the connection is lost")
        if self.counter in (self.cfg["simulation"].get("lose_frames") or ()):
            return None
        return frame, self.counter

    def stop(self) -> None:
        self.running = False
        self._expose(0.0)

    def close(self) -> None:
        self.running = False
