"""Engine of a miniscope setup: the widefield engine with one camera that starts its frames itself and carries its own light.

What comes on top:
  light, gain, focus   sent to the camera process, also while a recording runs; what was set is saved with every frame
  a table per file     <recording>_miniscope.csv in the records folder: for every frame its number in the DAQ, its time, the trigger input, the orientation of the
                       head as the sensor gave it and as angles, and the settings (engine/framevalues.py)
  head orientation     the last minutes of it for the window (new_poses)

Without an NI board (hardware.board: no-board) the computer's clock says when a recording ends; the frames are the camera's in any case."""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import replace
from functools import partial

import numpy as np

from ... import drivers
from ..commutator import Commutator
from ..engine import Engine
from ..files import record_folder, records_folder
from ..journal import commands
from . import orientation

RATES = (5, 10, 15, 20, 25, 30)
FILE = "miniscope.csv"


@commands(but=("poll", "plan", "expand_opto", "light_state", "new_poses", "rates", "gains", "angles", "focus_most", "lights", "start_signal"))
class MiniscopeEngine(Engine):
    def __init__(self, cfg: dict):
        cfg["board"]["frames_started_by"] = "camera"  # it has no trigger input for frames
        self._poses: deque = deque(maxlen=20000)  # (s since the start of the run, (w, x, y, z)) not yet fetched
        self.pose: tuple | None = None  # the last one that can be right
        self._edges: list[tuple[float, bool]] = []  # see start_signal
        self._polled = self._armed = 0.0  # times: of the last look at the messages, and since when images count
        self._file = -1  # of the running recording, to which the last image belongs
        self._last_image = 0.0
        super().__init__(cfg)
        self.commutator = Commutator(cfg, self._msg, self.alarms.append) if "commutator" in drivers.kinds(cfg) and self.head_orientation else None


    # ------------------------------------------------------------------ what can be set
    @property
    def _scope(self) -> dict:
        return self.cfg["cameras"][0].get("scope") or {}

    def rates(self) -> list[float]:
        """Frame rates that this model has."""
        return sorted(float(r) for r in self._scope.get("rates") or RATES)

    def gains(self) -> list[str]:
        return list(self._scope.get("gains") or ("Low", "Medium", "High"))

    def focus_most(self) -> float:
        """0: the lens is moved by hand."""
        return float(self._scope.get("focus_most", 127))

    def lights(self) -> int:
        """How many LEDs can be set."""
        return 2 if self._scope.get("led2") else 1

    @property
    def head_orientation(self) -> bool:
        """This model has the sensor."""
        return bool(self._scope.get("head_orientation", True))

    def adjust(self, led_percent=None, gain=None, focus=None, led2_percent=None) -> None:
        """At once, also during a recording."""
        new = {k: v for k, v in (("led_percent", led_percent), ("gain", gain), ("focus", focus), ("led2_percent", led2_percent)) if v is not None}
        for percent in (led_percent, led2_percent):
            if percent is not None and not 0 <= float(percent) <= 100:
                raise ValueError(f"The light is 0 to 100 %, not {percent:g}.")
        if "gain" in new and gain not in self.gains():
            raise ValueError(f"The gain is one of {', '.join(self.gains())}, not {gain}.")
        if abs(float(new.get("focus", 0))) > self.focus_most():
            raise ValueError(f"The focus is -{self.focus_most():g} to {self.focus_most():g}, not {focus:g}.")
        self.cfg["miniscope"].update(new)
        self.cam_cmd[0].put(("adjust", self._settings()))

    def _settings(self) -> dict:
        m = self.cfg["miniscope"]
        gain = m["gain"] if m["gain"] in self.gains() else self.gains()[0]
        most = self.focus_most()
        out = {"led_percent": float(np.clip(m["led_percent"], 0, 100)), "gain": gain, "focus": float(np.clip(m["focus"], -most, most))}
        if self.lights() == 2:
            out["led2_percent"] = float(np.clip(m["led2_percent"], 0, 100))
        return out

    # ------------------------------------------------------------------ timing
    def plan(self, params=None):
        """The camera exposes all the time, whole images, at one of its rates."""
        params = params or self.params()
        rate = min(self.rates(), key=lambda r: abs(math.log(r / max(params.fps, 0.1))))
        return super().plan(replace(params, mode="simultaneous", simultaneous_led="continuous", enforce="fps", fps=rate, binning=1, roi=None))

    # ------------------------------------------------------------------ runs
    def _job_common(self, params, sched, gen) -> dict:
        self._poses.clear()
        self._armed, self._file = time.perf_counter(), -1
        return {**super()._job_common(replace(params, roi=None, binning=1), sched, gen), "adjust": self._settings()}

    def _part_specs(self, job, part) -> dict:
        out = super()._part_specs(job, part)
        about, s = record_folder(records_folder(job["cfg"]), part["names"]["base"]), self._settings()
        held, nose = list(self.cfg["miniscope"]["held_level"]), list(self.cfg["miniscope"]["nose"])
        for spec in out.values():
            for o in spec["outputs"]:
                o["values_csv"] = str(about / f"{part['names']['base']}_{FILE}")
                o["values_more"] = partial(orientation.columns, held, nose)
                o["wii_extra"].update(LED_percent=f"{s['led_percent']:g}", Gain=s["gain"], Focus=f"{s['focus']:g}",
                                      Neuron_px=f"{self.cfg['miniscope']['neuron_px']:g}")
                if "led2_percent" in s:
                    o["wii_extra"]["LED2_percent"] = f"{s['led2_percent']:g}"
        return out

    def _handle(self, src, kind, data) -> None:
        if kind == "values" and src.startswith("cam"):
            if self.commutator is not None:
                self.commutator.look([(v["qw"], v["qx"], v["qy"], v["qz"]) for _, v in data if "qw" in v and v.get("sound", 1)])
            for number, v in data:
                self._image_came(number - 1, v["clock_s"])
                if "qw" in v:
                    q = (v["qw"], v["qx"], v["qy"], v["qz"]) if v.get("sound", 1) else (math.nan,) * 4
                    self._poses.append((v["time_s"], q))
                    if v.get("sound", 1):
                        self.pose = q
            return
        super()._handle(src, kind, data)

    # ------------------------------------------------------------------ for a camera that records along
    LAG_S = 0.3  # what a camera process says about an image is here after this time
    GAP_S = 0.01  # between two files, as in the signal of a board

    def poll(self):
        began = time.perf_counter()
        out = super().poll()
        if self._edges and self._edges[-1][1] and self.state != "recording":
            self._edges.append((self._last_image + 1 / self.job_fps, False))
        self._polled = began
        return out

    def _image_came(self, k: int, at: float) -> None:
        """k: number of the image in this run, from 0."""
        if self.job is None or self.job["kind"] != "record" or at < self._armed:  # the last ones of the run before
            return
        self._last_image = max(self._last_image, at)
        file = k // self.job["per_file"]
        if file > self._file:
            if self._file >= 0:
                self._edges.append((at - self.GAP_S, False))
            self._edges.append((at, True))
            self._file, self.job_fps = file, float(self.job["params"].fps)

    job_fps = 20.0

    def _check_job(self) -> None:
        there = self.cam_info[0]
        super()._check_job()
        if there and not self.cam_info[0]:  # its process ended by itself: nobody has told the miniscope anything
            self._msg("The light of the miniscope may still be on. Unplug the miniscope, or press Connect all on the Devices page, which switches it off.", "ERROR")

    def start_signal(self, after: int = 0) -> tuple[list[tuple[float, bool]], int, float]:
        """In place of a wire, for a camera on this computer (drivers/trigger_in/program.py): (changes from number `after` on, how many there are, known).
        A change is (time, high), by time.perf_counter(): high with the first image of each file. known: there are no others up to this time."""
        polled, edges = self._polled, self._edges
        n, known = len(edges), polled - self.LAG_S
        if n and edges[n - 1][1]:  # its end is known only when the engine has saved everything: until then nothing is said about the time after the last image
            known = min(known, self._last_image + 0.5 / self.job_fps)
        return edges[after:n], n, known

    # ------------------------------------------------------------------ head orientation
    def new_poses(self) -> tuple[np.ndarray, np.ndarray]:
        """(times in s since the start of the run, heading, pitch and roll (n, 3)) since the last call; NaN where the sensor said nothing that can be right."""
        got = [self._poses.popleft() for _ in range(len(self._poses))]
        return np.array([t for t, _ in got]), self.angles([q for _, q in got])

    def angles(self, q) -> np.ndarray:
        """As the user wants them: from the pose that was held level, if there is one."""
        if not len(q):
            return np.zeros((0, 3))
        held = self.cfg["miniscope"]["held_level"]
        return orientation.angles(orientation.level(q, held, self.cfg["miniscope"]["nose"]) if len(held) == 4 else q)

    def hold_level(self, on: bool = True) -> None:
        """The head is held level and straight now: count the angles from here. False: those of the sensor again. The files keep what the sensor gave."""
        if on and self.pose is None:
            raise RuntimeError("The head orientation is not known yet. Start Live first.")
        self.cfg["miniscope"]["held_level"] = [float(v) for v in self.pose] if on else []
        if not on:
            self.cfg["miniscope"]["nose"] = []
        if self.commutator is not None:
            self.commutator.level_changed()

    def nose_is_down(self) -> None:
        """The head is held with its nose down now: from this and the pose that was held level follows what is pitch and what is roll."""
        held = self.cfg["miniscope"]["held_level"]
        if len(held) != 4 or self.pose is None:
            raise RuntimeError("Hold the head level first and press Head is level now.")
        self.cfg["miniscope"]["nose"] = list(orientation.nose(held, self.pose))
        if self.commutator is not None:
            self.commutator.level_changed()

    def shutdown(self, *args, **kw):
        out = super().shutdown(*args, **kw)
        if self.commutator is not None:
            self.commutator.close()
        return out
