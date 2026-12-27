"""Engine of a miniscope setup: the widefield engine with one camera that starts its frames itself and carries its own light.

What comes on top:
  light, gain, focus   sent to the camera process, also while a recording runs; what was set is saved with every frame
  a table per file     <recording>_miniscope.csv in the records folder: for every frame its number in the DAQ, its time, the trigger input, the orientation of the
                       head as the sensor gave it and as angles, and the settings (engine/framevalues.py)
  head orientation     the last minutes of it for the window (new_poses)

Without an NI board (hardware.board: no-board) the computer's clock says when a recording ends; the frames are the camera's in any case."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import replace
from functools import partial

import numpy as np

from ..engine import Engine
from ..files import record_folder, records_folder
from ..journal import commands
from . import orientation

RATES = (2, 5, 10, 15, 20, 25, 30)
FILE = "miniscope.csv"


@commands(but=("poll", "plan", "expand_opto", "light_state", "new_poses", "rates", "gains", "angles", "focus_most"))
class MiniscopeEngine(Engine):
    def __init__(self, cfg: dict):
        cfg["board"]["frames_started_by"] = "camera"  # it has no trigger input for frames
        self._poses: deque = deque(maxlen=20000)  # (s since the start of the run, (w, x, y, z)) not yet fetched
        self.pose: tuple | None = None  # the last one that can be right
        super().__init__(cfg)

    top_count = 255  # the largest value of a pixel: 8 bits, in files of 16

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
        return float(self._scope.get("focus_most", 127))

    @property
    def head_orientation(self) -> bool:
        """This model has the sensor."""
        return bool(self._scope.get("head_orientation", True))

    def adjust(self, led_percent=None, gain=None, focus=None) -> None:
        """At once, also during a recording."""
        new = {k: v for k, v in (("led_percent", led_percent), ("gain", gain), ("focus", focus)) if v is not None}
        if not 0 <= float(new.get("led_percent", 0)) <= 100:
            raise ValueError(f"The light is 0 to 100 %, not {led_percent:g}.")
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
        return {"led_percent": float(np.clip(m["led_percent"], 0, 100)), "gain": gain, "focus": float(np.clip(m["focus"], -most, most))}

    # ------------------------------------------------------------------ timing
    def plan(self, params=None):
        """The camera exposes all the time, whole images, at one of its rates."""
        params = params or self.params()
        rate = min(self.rates(), key=lambda r: abs(math.log(r / max(params.fps, 0.1))))
        return super().plan(replace(params, mode="simultaneous", simultaneous_led="continuous", enforce="fps", fps=rate, binning=1, roi=None))

    # ------------------------------------------------------------------ runs
    def _job_common(self, params, sched, gen) -> dict:
        self._poses.clear()
        return {**super()._job_common(replace(params, roi=None, binning=1), sched, gen), "adjust": self._settings()}

    def _part_specs(self, job, part) -> dict:
        out = super()._part_specs(job, part)
        about, s = record_folder(records_folder(job["cfg"]), part["names"]["base"]), self._settings()
        held = list(self.cfg["miniscope"]["held_level"])
        for spec in out.values():
            for o in spec["outputs"]:
                o["values_csv"] = str(about / f"{part['names']['base']}_{FILE}")
                o["values_more"] = partial(orientation.columns, held)
                o["wii_extra"].update(Bits_per_pixel=8, LED_percent=f"{s['led_percent']:g}", Gain=s["gain"], Focus=f"{s['focus']:g}",
                                      Neuron_px=f"{self.cfg['miniscope']['neuron_px']:g}")
        return out

    def _handle(self, src, kind, data) -> None:
        if kind == "values" and src.startswith("cam"):
            for _, v in data:
                if "qw" in v:
                    q = (v["qw"], v["qx"], v["qy"], v["qz"]) if v.get("sound", 1) else (math.nan,) * 4
                    self._poses.append((v["time_s"], q))
                    if v.get("sound", 1):
                        self.pose = q
            return
        super()._handle(src, kind, data)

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
        return orientation.angles(orientation.level(q, held) if len(held) == 4 else q)

    def hold_level(self, on: bool = True) -> None:
        """The head is held level and straight now: count the angles from here. False: those of the sensor again. The files keep what the sensor gave."""
        if on and self.pose is None:
            raise RuntimeError("The head orientation is not known yet. Start Live first.")
        self.cfg["miniscope"]["held_level"] = [float(v) for v in self.pose] if on else []
