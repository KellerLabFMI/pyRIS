"""Cameras: one interface, a pco.edge implementation and a simulator.

A camera runs either
  'external'  every frame is started by a trigger edge from the board (recording,
              live view, calibration), pco trigger mode 'external exposure start &
              software trigger', or
  'internal'  the camera times itself at a frame rate (quick focusing without the board).

read() returns (frame, counter) in arrival order, or None on timeout. frame has shape
(n_lines, line_length) uint16 exactly as the camera delivers it; the counter is the
camera's own image number (from the pco time stamp), so gaps mean lost frames.
"""

from __future__ import annotations

import datetime as _dt
import math
import queue
import time

import numpy as np

from .widfile import decode_pco_timestamp, encode_pco_timestamp


class Camera:
    name = "camera"

    def __init__(self, cfg: dict, index: int):
        self.cfg = cfg
        self.index = index
        self.cam_cfg = cfg["cameras"][index]
        self.sensor_width = int(cfg["sensor"]["width"])
        self.sensor_height = int(cfg["sensor"]["height"])
        self.roi = [0, 0, self.sensor_width, self.sensor_height]
        self.binning = 1
        self.exposure_s = 0.01
        self.mode = "internal"
        self.fps = 20.0

    # --- to implement -------------------------------------------------
    def open(self) -> dict:
        """Open the camera; returns facts: sensor size, line time, model."""
        raise NotImplementedError

    def configure(self, roi, binning: int, exposure_s: float, mode: str, fps: float = 20.0) -> None:
        raise NotImplementedError

    def start(self) -> None:
        raise NotImplementedError

    def read(self, timeout_s: float = 0.5):
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    @property
    def frame_shape(self) -> tuple[int, int]:
        return self.roi[3] // self.binning, self.roi[2] // self.binning


class SimulatedCamera(Camera):
    """Synthetic cortex with slow activity, LED-dependent brightness, a laser spot where
    the galvos point (through a hidden 'true' calibration), and pco-style time stamps.

    In external mode it waits for trigger events from the simulated board: one dict per
    frame with the light this camera saw: {'led': [fraction per LED], 'laser': fraction,
    'galvo': (x_v, y_v), 'tick': board tick}.
    """

    name = "simulated pco.edge"

    def __init__(self, cfg: dict, index: int, trigger_queue=None, static_state=None):
        super().__init__(cfg, index)
        self.triggers = trigger_queue
        self.static = static_state  # shared array [led0, led1, laser, gx, gy] for internal mode
        self.counter = 0
        self.running = False
        self._next = 0.0
        sim = cfg["simulation"]
        self.true_map = np.asarray(sim["true_volts_to_px"], dtype=float)
        if index == 1:  # second camera: mirrored and slightly shifted, like a dichroic splitter
            self.cam_shift = (6.0, -4.0)
        else:
            self.cam_shift = (0.0, 0.0)
        self.spot_sigma = float(sim["spot_sigma_px"])
        self._rng = np.random.default_rng(index + 1)
        self.target_mode = False  # fluorescent slide instead of a brain

    def open(self) -> dict:
        self._make_world()
        return {"model": self.name, "sensor": (self.sensor_width, self.sensor_height),
                "line_time_s": float(self.cfg["sensor"]["line_time_us"]) * 1e-6, "serial": 1000 + self.index}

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

    def start(self) -> None:
        self.running = True
        self.counter = 0
        self._next = time.perf_counter()
        self._t0 = time.perf_counter()
        if self.triggers is not None:
            try:
                while True:
                    self.triggers.get_nowait()
            except queue.Empty:
                pass

    def _render(self, light: dict) -> np.ndarray:
        own = self.cam_cfg["led"]
        leds = light.get("led", [0, 0])
        exp_ms = self.exposure_s * 1e3
        t = time.perf_counter() - self._t0
        scale = np.float32(900.0 * exp_ms / 10.0)
        if self.target_mode:
            img = np.full(self._base.shape, 100.0 + 0.02 * scale, np.float32)
        else:
            gain_own = 1.0 if self.index == 0 else 0.7
            own_l = np.float32(scale * (gain_own * leds[own] + 0.12 * leds[1 - own]))
            img = self._base * own_l
            img += np.float32(100.0)
            for m, (_, _, f) in zip(self._blob_maps, self._blobs):
                img += m * np.float32(scale * gain_own * leds[own] * 0.08 * math.sin(2 * math.pi * f * t))
        if light.get("laser", 0) > 0:
            vx, vy = light["galvo"]
            m = self.true_map
            px = m[0, 0] * vx + m[0, 1] * vy + m[0, 2] + 0.6 * vx * vx + self.cam_shift[0]  # a bit of lens distortion
            py = m[1, 0] * vx + m[1, 1] * vy + m[1, 2] + self.cam_shift[1]
            if self.index == 1:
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
        np.clip(img, 0, 65535, out=img)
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
            wait = self._next - now
            if wait > timeout_s:
                time.sleep(timeout_s)
                return None
            if wait > 0:
                time.sleep(wait)
            self._next = max(self._next + 1.0 / self.fps, time.perf_counter() - 0.5)
            st = list(self.static) if self.static is not None else [1, 1, 0, 0, 0]
            light = {"led": [st[0], st[1]], "laser": st[2], "galvo": (st[3], st[4])}
        frame = self._render(light)
        self.counter += 1
        return frame, self.counter

    def stop(self) -> None:
        self.running = False

    def close(self) -> None:
        self.running = False


class PcoCamera(Camera):
    """pco.edge 4.2 over Camera Link (ME4 frame grabber) with the official `pco` package.

    Not yet run on the rig. Points to check there are marked CHECK.
    """

    name = "pco.edge"

    def __init__(self, cfg: dict, index: int, **_):
        super().__init__(cfg, index)
        self.cam = None
        self.line_time_s = float(cfg["sensor"]["line_time_us"]) * 1e-6
        self._last_counter = None

    def open(self) -> dict:
        import pco  # needs the pco.sdk runtime and the Silicon Software ME4 runtime

        serial = int(self.cam_cfg.get("serial") or 0) or None
        self.cam = pco.Camera(interface=self.cam_cfg.get("interface") or None, serial=serial)
        desc = self.cam.description
        self.sensor_width = int(desc["max width"])
        self.sensor_height = int(desc["max height"])
        try:
            self.line_time_s = float(self.cam.sdk.get_cmos_line_timing()["line time"]) or self.line_time_s
        except Exception:
            pass  # CHECK: line timing may only be reported in lightsheet mode; config value is used then
        info = {"model": f"{self.cam.camera_name}", "sensor": (self.sensor_width, self.sensor_height),
                "line_time_s": self.line_time_s, "serial": self.cam.camera_serial,
                "roi_steps": desc.get("roi steps"), "roi_symmetric": desc.get("roi is vert symmetric")}
        ins = self.cfg["board"].get("camera_exposure_in") or []
        if self.index < len(ins) and ins[self.index]:
            info["exposure_output"] = self._set_exposure_output()
        return info

    def _set_exposure_output(self) -> str:
        """Status Expos on SMA output #4, timing 'first line', for the board's exposure log.

        pco.edge 4.2 Camera Link (user manual, 7.1 and A1.3): SMA #1 exposure trigger in, #2 acquire
        enable in, #3 status busy out, #4 status expos out, 3.3 V LVTTL. In rolling shutter the
        exposure signal can show the first line, all lines in common ('global'), the last line, or
        any line exposing. 'first line' rises at the exposure start of each frame, so it follows the
        trigger by the system delay (50-150 ns) plus at most one line time of jitter. 'global' would
        give no pulse at all when the exposure is shorter than the readout. Uses the pco.python
        configureHWIO_4_statusExpos call (pco.python manual 2.1.12)."""
        try:
            ok = self.cam.configureHWIO_4_statusExpos(True, "high level", "status expos", "first line")
            if not ok:
                return "this camera has no 'status expos' on SMA #4: check in Camware"
            return "SMA #4 = Status Expos, first line, high level"
        except Exception as error:
            return f"could not set SMA #4 ({error}): set Status Expos, first line, in Camware"

    def configure(self, roi, binning, exposure_s, mode, fps=20.0) -> None:
        self.roi = [int(v) for v in roi]
        self.binning = int(binning)
        self.exposure_s = float(exposure_s)
        self.mode = mode
        self.fps = float(fps)
        x0, y0, w, h = self.roi
        b = self.binning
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

    def start(self) -> None:
        self.running = True
        self.counter = 0
        self._next = time.perf_counter()
        self._t0 = time.perf_counter()
        if self.triggers is not None:
            try:
                while True:
                    self.triggers.get_nowait()
            except queue.Empty:
                pass

    def _render(self, light: dict) -> np.ndarray:
        own = self.cam_cfg["led"]
        leds = light.get("led", [0, 0])
        exp_ms = self.exposure_s * 1e3
        t = time.perf_counter() - self._t0
        scale = np.float32(900.0 * exp_ms / 10.0)
        if self.target_mode:
            img = np.full(self._base.shape, 100.0 + 0.02 * scale, np.float32)
        else:
            gain_own = 1.0 if self.index == 0 else 0.7
            own_l = np.float32(scale * (gain_own * leds[own] + 0.12 * leds[1 - own]))
            img = self._base * own_l
            img += np.float32(100.0)
            for m, (_, _, f) in zip(self._blob_maps, self._blobs):
                img += m * np.float32(scale * gain_own * leds[own] * 0.08 * math.sin(2 * math.pi * f * t))
        if light.get("laser", 0) > 0:
            vx, vy = light["galvo"]
            m = self.true_map
            px = m[0, 0] * vx + m[0, 1] * vy + m[0, 2] + 0.6 * vx * vx + self.cam_shift[0]  # a bit of lens distortion
            py = m[1, 0] * vx + m[1, 1] * vy + m[1, 2] + self.cam_shift[1]
            if self.index == 1:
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
        np.clip(img, 0, 65535, out=img)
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
            wait = self._next - now
            if wait > timeout_s:
                time.sleep(timeout_s)
                return None
            if wait > 0:
                time.sleep(wait)
            self._next = max(self._next + 1.0 / self.fps, time.perf_counter() - 0.5)
            st = list(self.static) if self.static is not None else [1, 1, 0, 0, 0]
            light = {"led": [st[0], st[1]], "laser": st[2], "galvo": (st[3], st[4])}
        frame = self._render(light)
        self.counter += 1
        return frame, self.counter

    def stop(self) -> None:
        self.running = False

    def close(self) -> None:
        self.running = False


class PcoCamera(Camera):
    """pco.edge 4.2 over Camera Link (ME4 frame grabber) with the official `pco` package.

    Not yet run on the rig. Points to check there are marked CHECK.
    """

    name = "pco.edge"

    def __init__(self, cfg: dict, index: int, **_):
        super().__init__(cfg, index)
        self.cam = None
        self.line_time_s = float(cfg["sensor"]["line_time_us"]) * 1e-6
        self._last_counter = None

    def open(self) -> dict:
        import pco  # needs the pco.sdk runtime and the Silicon Software ME4 runtime

        serial = int(self.cam_cfg.get("serial") or 0) or None
        self.cam = pco.Camera(interface=self.cam_cfg.get("interface") or None, serial=serial)
        desc = self.cam.description
        self.sensor_width = int(desc["max width"])
        self.sensor_height = int(desc["max height"])
        try:
            self.line_time_s = float(self.cam.sdk.get_cmos_line_timing()["line time"]) or self.line_time_s
        except Exception:
            pass  # CHECK: line timing may only be reported in lightsheet mode; config value is used then
        info = {"model": f"{self.cam.camera_name}", "sensor": (self.sensor_width, self.sensor_height),
                "line_time_s": self.line_time_s, "serial": self.cam.camera_serial,
                "roi_steps": desc.get("roi steps"), "roi_symmetric": desc.get("roi is vert symmetric")}
        ins = self.cfg["board"].get("camera_exposure_in") or []
        if self.index < len(ins) and ins[self.index]:
            info["exposure_output"] = self._set_exposure_output()
        return info

    def _set_exposure_output(self) -> str:
        """Put 'Status Expos' (high while exposing) on a status output, for the board's exposure log.
        CHECK on the rig: which connector carries it (Camware shows the same setting)."""
        sdk = self.cam.sdk
        try:
            n = sdk.get_hwio_signal_count()
            n = int(n.get("signal count", n.get("count", 0)) if isinstance(n, dict) else n)
            for i in range(n):
                names = sdk.get_hwio_signal_descriptor(i).get("signal name", [])
                for sel, name in enumerate(names):
                    if "expos" in name.lower() and "status" in name.lower():
                        cur = sdk.get_hwio_signal(i)
                        sdk.set_hwio_signal(i, "on", "TTL", "high level", "off", sel,
                                            cur.get("parameter", [0, 0, 0, 0]))
                        return f"signal {i} set to '{name}'"
            return "no 'Status Expos' signal found: set it in Camware"
        except Exception as error:
            return f"could not set the exposure output ({error}): set 'Status Expos' in Camware"

    def configure(self, roi, binning, exposure_s, mode, fps=20.0) -> None:
        self.roi = [int(v) for v in roi]
        self.binning = int(binning)
        self.exposure_s = float(exposure_s)
        self.mode = mode
        self.fps = float(fps)
        x0, y0, w, h = self.roi
        b = self.binning
        # pco ROI: 1-based, inclusive, in binned pixels. CHECK on the rig with binning 2 and 4.
        roi_pco = (x0 // b + 1, y0 // b + 1, (x0 + w) // b, (y0 + h) // b)
        trigger = "external exposure start & software trigger" if mode == "external" else "auto sequence"
        s = self.cfg["sensor"]
        conf = {
            "exposure time": self.exposure_s,
            "delay time": 0.0,
            "roi": roi_pco,
            "timestamp": s.get("timestamp", "binary"),
            "pixel rate": int(s["pixel_rate_hz"]),
            "trigger": trigger,
            "acquire": "auto",
            "binning": (b, b, "sum"),
        }
        self.cam.configuration = conf
        if mode == "external":
            # SMA #1 takes the board's trigger; a rising edge starts the exposure. A trigger that
            # arrives while the camera is busy is ignored (manual 7.1), see exposure_log.py.
            try:
                self.cam.configureHWIO_1_exposureTrigger(True, "rising edge")
            except Exception:
                pass  # CHECK on the rig: older firmware may not offer HWIO configuration
        if mode == "internal":
            # free running: delay sets the frame period when exposure is shorter than readout
            pass

    def start(self) -> None:
        self._last_counter = None
        self.cam.record(number_of_images=int(self.cfg["sensor"]["fifo_frames"]), mode="fifo")

    def read(self, timeout_s=0.5):
        t_end = time.perf_counter() + timeout_s
        rec = self.cam.rec
        while True:
            st = rec.get_status()
            if st.get("bFIFOOverflow"):
                raise RuntimeError("pco driver FIFO overflow: frames were lost.")
            if st["dwProcImgCount"] > 0:
                break
            if time.perf_counter() > t_end:
                return None
            time.sleep(0.0005)
        image, meta = self.cam.image(image_index=0)  # fifo: always the oldest image
        frame = np.asarray(image, dtype=np.uint16)
        ts = decode_pco_timestamp(frame)
        counter = ts["counter"] if ts else meta.get("recorder image number", 0)
        return frame, counter

    def stop(self) -> None:
        if self.cam is not None:
            try:
                self.cam.stop()
            except Exception:
                pass

    def close(self) -> None:
        if self.cam is not None:
            try:
                self.cam.close()
            finally:
                self.cam = None


def create_camera(cfg: dict, index: int, trigger_queue=None, static_state=None) -> Camera:
    kind = cfg["hardware"]["camera"]
    if kind == "pco":
        return PcoCamera(cfg, index)
    return SimulatedCamera(cfg, index, trigger_queue=trigger_queue, static_state=static_state)
