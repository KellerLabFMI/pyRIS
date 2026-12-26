"""pco cameras (pco.edge 4.2, pco.panda 4.2) through the official `pco` package."""

from __future__ import annotations

import time

import numpy as np

from ...engine.camera import Camera
from ...engine.config import installed_cameras
from ...engine.device import Wire
from ...engine.resources import share_of_memory
from ...engine.widfile import decode_pco_timestamp


class PcoCamera(Camera):
    """pco.edge 4.2 over Camera Link (ME4 frame grabber) or pco.panda over USB, with the official `pco` package.

    Not yet run on the rig. Points to check there are marked CHECK.
    """

    driver, title = "pco", "pco camera"
    wiring = (Wire("cameras.*.serial", "Serial number", "serial", needed=lambda cfg: len(installed_cameras(cfg)) > 1,
                   hint="With two cameras it tells which one sees which channel"),)
    name = "pco"

    def __init__(self, cfg: dict, index: int, **_):
        super().__init__(cfg, index)
        self.cam = None
        self.line_time_s = float(cfg["sensor"]["line_time_us"]) * 1e-6
        self._last_counter = None
        self._waiting = 0
        self._pixel_rates = []

    def open(self) -> dict:
        import pco  # needs the pco.sdk runtime and the Silicon Software ME4 runtime

        serial = int(self.cam_cfg.get("serial") or 0) or None
        self.cam = pco.Camera(interface=self.cam_cfg.get("interface") or None, serial=serial)
        self.check_identity(f"{self.cam.camera_name}")
        desc = self.cam.description
        self.sensor_width = int(desc["max width"])
        self.sensor_height = int(desc["max height"])
        self._pixel_rates = list(desc.get("pixelrates") or [])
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

    def _pixel_rate(self) -> int:
        """The camera's own value next to the one in the settings; another one would change the readout time."""
        want = int(self.cfg["sensor"]["pixel_rate_hz"])
        if not self._pixel_rates:
            return want
        if not want:
            return int(self._pixel_rates[0])  # the camera's default
        near = min(self._pixel_rates, key=lambda r: abs(r - want))
        if abs(near - want) > 0.02 * want:
            raise RuntimeError(f"the camera has no pixel rate near {want / 1e6:.1f} MHz, only "
                               f"{', '.join(f'{r / 1e6:.1f}' for r in self._pixel_rates)} MHz")
        return int(near)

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
            "pixel rate": self._pixel_rate(),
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
        self.period_s = self._set_period(1.0 / self.fps) if mode == "internal" else None

    def _set_period(self, wanted_s: float) -> float:
        """Free running (auto sequence): the camera starts the next frame as soon as it can, after a delay that is set
        here so that the planned rate comes out. Returns the period that the camera says it has.
        CHECK on the rig: that it is the one between two edges of the exposure output."""
        def period():
            return float(self.cam.sdk.get_coc_runtime()["coc runtime"])
        delay = max(0.0, wanted_s - self.exposure_s)  # a part of it can vanish in the readout, so what it gives is looked at
        for _ in range(4):
            self.cam.delay_time = delay
            self.cam.sdk.arm_camera()
            missing = wanted_s - period()
            if abs(missing) < 2e-6 or delay + missing <= 0:
                break
            delay += missing
        return period()

    FANS = {"Automatic": ("auto", 100), "100 %": ("user", 100), "75 %": ("user", 75), "50 %": ("user", 50)}

    def cooling(self) -> dict:
        """What the camera's own description offers: a range or a list of setpoints, and a fan that can be set. Models without
        it say so (all limits 0). CHECK on the rig for each model."""
        sdk = self.cam.sdk

        def fan():
            now = sdk.get_fan_control_parameters()
            return "Automatic" if now["mode"] == "auto" else f"{now['value']} %"
        out = self._asked(fan=fan, setpoint_c=lambda: sdk.get_cooling_setpoint_temperature()["cooling setpoint temperature"],
                          sensor_c=lambda: sdk.get_temperature()["sensor temperature"])
        if "fan" in out:
            out["fans"] = list(self.FANS)
        told = self._asked(d=sdk.get_camera_description).get("d", {})
        limits = float(told.get("Min Cool Set DESC", 0)), float(told.get("Max Cool Set DESC", 0))
        n = int(told.get("Num Cooling Setpoints", 0) or 0)
        if n:
            out["setpoints_c"] = [float(v) for v in list(told.get("cooling setpoints", []))[:n]]
        elif limits[0] < limits[1]:
            out["range_c"] = limits
        else:
            out.pop("setpoint_c", None)
        return out

    def set_fan(self, word) -> None:
        if word not in self.FANS:
            raise ValueError(f"choose {', '.join(self.FANS)}")
        self.cam.sdk.set_fan_control_parameters(*self.FANS[word])

    def set_temperature(self, setpoint_c) -> None:
        can, wanted = self.cooling(), float(setpoint_c)
        lo, hi = can.get("range_c", (0, 0))
        if wanted not in can.get("setpoints_c", ()) and not (lo <= wanted <= hi and "range_c" in can):
            raise ValueError(f"possible are {', '.join(f'{v:g}' for v in can['setpoints_c'])} °C" if can.get("setpoints_c") else
                             f"possible are {lo:g} to {hi:g} °C" if "range_c" in can else "this camera has no setpoint")
        self.cam.sdk.set_cooling_setpoint_temperature(round(wanted))

    def start(self) -> None:
        self._last_counter = None
        self.cam.record(number_of_images=self._fifo_frames(), mode="fifo")

    def _fifo_frames(self) -> int:
        """The images that wait in the driver. pco.recorder takes the memory for all of them at once, and if there is less, all that is free: nothing would
        be left for the other cameras, the file writing and Windows."""
        rows, columns = self.frame_shape
        fits = share_of_memory() / (2 * rows * columns)
        return int(max(16, min(int(self.cfg["sensor"]["fifo_frames"]), fits)))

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
        self._waiting = int(st["dwProcImgCount"]) - 1
        image, meta = self.cam.image(image_index=0)  # fifo: always the oldest image
        frame = np.asarray(image, dtype=np.uint16)
        ts = decode_pco_timestamp(frame)
        counter = ts["counter"] if ts else meta.get("recorder image number", 0)
        return frame, counter

    def backlog(self) -> int:
        return self._waiting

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
