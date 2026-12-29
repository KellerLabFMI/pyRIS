"""The lab's two-photon files: one .bin per channel with an .ini beside it.

.bin, as the lab's MATLAB function load_bin reads it (little endian):
  int16 number of lines, int16 pixels per line, then the frames: int16 pixels, line after line. With piezo layers the
  frames of the layers follow each other (layer 1, 2, ... n, 1, 2, ...).
.ini, as readini reads it: lines `key = "value"` with the names of the present program (CRS.*, FPGA.*, piezo.*). What is
  new has names that begin with pyris.; load_bin only needs piezo.nbrlayers. The settings of the scan are a block of their own
  at the end, pyris.scan.* (`ini.pyris.scan` after readini). readini stops at every line without "=", so there is no
  [section] line, no empty line and no comment; and it drops a name that is also the beginning of another (a and a.b).
_frames.csv: only for a recording that lost frames, in records_folder. While it runs they are noted in a temporary file, see ../lostframes.py.
"""

from __future__ import annotations

import datetime
import os
import struct
from pathlib import Path

import numpy as np

from ..growing import GrowingFile, NewText
from .scan import MEMS, RESONANT

HEADER = struct.Struct("<hh")


class BinWriter:
    """Every frame is written whole, so the file can be read when a recording ends early. Never writes over a file. A write that failed
    (OSError) counts as not done: the same frame can be given again."""

    can_go_on = True  # for growing.Insist

    def __init__(self, path, shape: tuple[int, int]):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.shape, self.frames = tuple(shape), 0
        self._f, self._open = GrowingFile(self.path), True
        self._head = HEADER.pack(*self.shape)
        try:
            self._append()
        except OSError:  # it goes in front of the first frame
            pass

    def _append(self, *pieces) -> None:
        self._f.append(self._head, *pieces)
        self._head = b""

    def write(self, frame: np.ndarray) -> None:
        if frame.dtype != np.int16 or frame.shape != self.shape:
            raise ValueError(f"a frame of {self.shape} int16 pixels is needed, not {frame.shape} {frame.dtype}")
        self._append(np.ascontiguousarray(frame, dtype="<i2"))
        self.frames += 1

    def close(self) -> None:
        if self._open:
            if self._head:
                self._append()
            self._f.close(sync=False)
            self._open = False


class BinReader:
    """Frames of one file, read-only. layer: only the frames of this piezo layer (from 0)."""

    def __init__(self, path, layers: int = 1, layer: int = 0):
        self.path, self.layers, self.layer = Path(path), int(layers), int(layer)
        size = os.path.getsize(self.path)
        with open(self.path, "rb") as f:
            head = f.read(HEADER.size)
        if len(head) < HEADER.size:
            raise ValueError(f"{self.path.name} is empty.")
        self.shape = HEADER.unpack(head)
        if min(self.shape) < 1:
            raise ValueError(f"{self.path.name} is not a two-photon recording.")
        self.record = 2 * self.shape[0] * self.shape[1]
        self.total, self.left_over = divmod(size - HEADER.size, self.record)
        if not 0 <= self.layer < self.layers:
            raise ValueError(f"{self.path.name} has {self.layers} layers.")
        self.n = self.total // self.layers  # whole rounds only, as in load_bin

    def rows(self, indices, y0: int, y1: int):
        """Lines y0 to y1 of these frames, one array at a time."""
        w = self.shape[1]
        size = 2 * w * (y1 - y0)
        with open(self.path, "rb", buffering=0) as f:
            for i in indices:
                f.seek(HEADER.size + (int(i) * self.layers + self.layer) * self.record + 2 * w * y0)
                buf = f.read(size)
                if len(buf) < size:
                    raise ValueError(f"{self.path.name} ends inside frame {i}.")
                yield np.frombuffer(buf, dtype="<i2").reshape(y1 - y0, w)

    def frame(self, i: int) -> np.ndarray:
        return next(self.rows([i], 0, self.shape[0]))


def ini_texts(values: dict) -> dict:
    """The values of an .ini as it has them, also for a file that has them inside (../nwbmovie.py)."""
    def text(v):
        if isinstance(v, bool):
            return str(int(v))
        if isinstance(v, (list, tuple)):
            return " ".join(text(x) for x in v)
        if isinstance(v, float):
            return f"{v:.10g}"
        return str(v).replace('"', "'").replace("\n", " ").replace("=", ":")  # readini divides the line at "="
    return {k: text(v) for k, v in values.items()}


def write_ini(path, values: dict, insist=lambda do: do()) -> None:
    """Values that are numbers are written plainly: readini takes them as numbers although they are in quotes."""
    text = "".join(f'{k}="{v}"\n' for k, v in ini_texts(values).items())
    insist(NewText(path, text, encoding="latin-1", errors="replace", newline="\r\n"))


def read_ini(path) -> dict:
    out = {}
    with open(path, encoding="latin-1") as f:
        for line in f:
            k, sep, v = line.partition("=")
            if sep:
                out[k.strip()] = v.strip().strip('"')
    return out


def ini_time(seconds: float) -> str:
    when = datetime.datetime.fromtimestamp(seconds)
    return when.strftime("%Y-%m-%d %H:%M:%S.") + f"{when.microsecond // 1000:03d}"


def ini_values(cfg: dict, scan, suffix: str, started: float, extra: dict | None = None) -> dict:
    """The keys of the present program that have the same meaning here, then those of pyRIS."""
    z = cfg["zseries"]
    stack = cfg["acquisition"]["type"] != "time"
    um = cfg["scan"]["um_per_px"]
    return {
        "name": suffix.removeprefix("ch"),
        "time": ini_time(started),
        "CRS.amplitude": float(cfg["scanner"]["resonant_amplitude_v"]) if scan.mirrors == RESONANT else 0.0,
        "CRS.noScanLines": scan.roi[3],
        "CRS.startdelay": int(cfg["digitizer"]["start_delay"]) + int(cfg["acquisition"]["line_offset"]),
        "FPGA.framesperzstep": int(z["frames"]) if stack else 0,
        # frames of the file at one depth: calliope takes framesperzstep > 0 as z series and then divides the file by this one, as if it had 1 layer
        "FPGA.framesperlayer": int(z["frames"]) * scan.layers if stack else 0,
        "FPGA.zstep": float(z["step_um"]) if stack else 0,
        "piezo.nbrlayers": scan.layers,
        "piezo.amplitude": float(cfg["acquisition"]["piezo_amplitude_v"]) if scan.depths > 1 else 0.0,
        "piezo.retracesamples": int(cfg["piezo"]["retrace_lines"]),
        "pyris.framerate_hz": round(scan.frame_rate_hz, 6),
        "pyris.framerate_per_layer_hz": round(scan.rate_hz, 6),
        "pyris.resonance_hz": float(cfg["scan"]["resonance_hz"]) if scan.mirrors == RESONANT else 0.0,
        "pyris.piezo_movement": scan.piezo_movement if scan.depths > 1 else "none",
        "pyris.piezo_offset_v": float(cfg["acquisition"]["piezo_offset_v"]),
        "pyris.line_offset": int(cfg["acquisition"]["line_offset"]),
        "pyris.layer_distance_um": scan.layer_um if scan.layer_um or scan.depths == 1 else "not measured",
        "pyris.flyback_lines": scan.flyback_lines,  # first lines of every frame, not part of the image
        # how the images were shown; the pixels in the file are always in the order of the scan
        **{f"pyris.view_only_{k}": int(bool(cfg["display"].get(k))) for k in ("flip_x", "flip_y")},
        "pyris.roi_x0": scan.roi[0], "pyris.roi_y0": scan.roi[1],
        "pyris.roi_width": scan.roi[2], "pyris.roi_height": scan.roi[3],
        "pyris.full_width": scan.full[0], "pyris.full_height": scan.full[1],
        "pyris.um_per_px_x": float(um[0]), "pyris.um_per_px_y": float(um[1]),
        **{f"pyris.{k}": v for k, v in (extra or {}).items()},
    }


def scan_block(cfg: dict, scan, plan, saved, now: dict, um_per_px) -> dict:
    """The settings of the scan as they are in _acq.json, for the end of the .ini. saved: the channels that have a file.
    now: engine._settings_now()."""
    a, z, flicker, first = cfg["acquisition"], cfg["zseries"], now["monitor_flicker"], plan.segments[0]
    gains = first.gains or now["detector"].get("gain") or []
    out = {
        "acquisition": plan.kind,  # time | z | time_z
        "frames_per_layer": plan.rounds,  # of the whole recording, all its files
        "files": len(plan.files),
        "full_field_px": scan.full,  # width, height
        "region_px": scan.roi,  # x0, y0, width, height
        "flyback_lines": scan.flyback_lines,
        "um_per_px": [float(v) for v in um_per_px],  # x, y
        "resonance_hz": float(cfg["scan"]["resonance_hz"]) if scan.mirrors == RESONANT else 0.0,
        "line_rate_hz": float(scan.line_rate_hz),
        "frame_rate_hz": float(scan.frame_rate_hz),
        "frame_rate_per_layer_hz": float(scan.rate_hz),
        "line_offset": int(a["line_offset"]),
        "layers": scan.layers,
        "piezo_movement": scan.piezo_movement if scan.depths > 1 else "none",
        "layer_piezo_v": [float(v) for v in scan.piezo_v],
        "layer_distance_um": scan.layer_um if scan.layer_um or scan.depths == 1 else "not measured",
        "channels": [c["suffix"] for c in cfg["channels"]],
        "saved_channels": list(saved),
        "pmt_gain_percent": [float(v) for v in gains],  # in the order of the channels; z series: at its first depth, like the power
        **({"pmt_by_hand": [d.get("by_hand") or "not entered" for d in cfg["detectors"]]} if now["detector"] and not gains else {}),  # pyRIS does not set them
        "pmt_on": [bool(v) for v in now["detector"].get("on") or []],
        "wavelength_nm": now["imaging_laser"].get("wavelength_nm", 0),
        "laser_power_percent": "not known" if first.power is None and "steps" in now["power"] and "percent" not in now["power"] else
        float(now["power"].get("percent", 0) if first.power is None else first.power),
        "monitor_flicker": flicker["mode"],
        "monitor_flicker_us": flicker["lit_dark_lit_dark_us"],
    }
    details = cfg["storage"]["frame_details"]
    if (scan.line_average, scan.frame_average) != (1, 1) or details:  # a file that does not say it has nothing averaged
        out.update(line_average=scan.line_average, frame_average=scan.frame_average, scan_rate_hz=float(scan.scan_rate_hz))
    if scan.lasers > 1:  # frame by frame in turn, so each depth is there twice in `layers`: first with the imaging laser
        d = cfg["second_laser"]
        out.update(lasers=scan.lasers, second_laser=d["name"], second_wavelength_nm=float(d["nm"] or 0), second_power_percent=float(now["power"].get("second", 0)),
                   second_power_mw="not measured" if d["mw_at_full"] is None else round(float(now["power"].get("second", 0)) / 100 * float(d["mw_at_full"]), 3))
    if cfg["power"]["timed"]:
        out.update(laser_dark_in_turns=bool(cfg["power"]["dark_return"]))
    if scan.mirrors != RESONANT:  # a file that does not say it is from a resonant and a galvo mirror
        out.update(mirrors=scan.mirrors, pixel_us=scan.pixel_us)
        out.update({"mems_hz": scan.line_rate_hz / 2, "mems_fill": scan.fill, "mems_phase_us": float(cfg["mems"]["phase_us"])} if scan.mirrors == MEMS else
                   {"turn_us": (scan.turn_px + 2 * scan.edge_px) * scan.pixel_us, "mirror_lag_us": float(cfg["scan"]["mirror_lag_us"])})
        if scan.edge_px:  # the mirror slows down there, so the outer pixels had more time than pixel_us
            out["turn_recorded_us"] = 2 * scan.edge_px * scan.pixel_us
    elif details:  # the same for all pixels: what differs along a line is the way that the mirror makes meanwhile
        out["dwell_us"] = int(cfg["digitizer"]["samples_per_pixel"]) / float(cfg["digitizer"]["sample_rate_mhz"])
    if scan.planes_um:
        out["lens_planes_um"] = [float(v) for v in scan.planes_um]  # each layer below the focus, which is the z of the stage
    if not plan.uses_z:
        out["duration_s"] = plan.rounds / scan.rate_hz
    else:
        stack = [s for s in plan.segments if s.stack == 0]  # the others are the same
        out.update({
            "z_order": z["order"] if plan.kind == "time_z" else "stacks",
            "z_step_um": float(z["step_um"]),
            "z_depths_um": [float(s.z_um) for s in stack],  # fine + coarse
            "z_frames_per_depth": stack[0].rounds,  # and layer
            "z_settle_frames": int(z["settle_frames"]),
            "z_stacks": plan.segments[-1].stack + 1,
            "z_interval_s": float(z["interval_s"]) if plan.segments[-1].stack else 0.0,
        })
        if stack[0].power is not None:
            out["z_laser_power_percent"] = [float(s.power) for s in stack]
        if stack[0].gains is not None:
            for k, c in enumerate(cfg["channels"]):
                out[f"z_pmt_gain_percent_{c['suffix'].replace('-', '_')}"] = [float(s.gains[k]) for s in stack]
    out["opto_pulses"] = 0
    if plan.pulses is not None:
        p = plan.pulses
        out.update({"opto_pulses": len(p.on), "opto_power_mw": float(p.power_mw), "opto_wavelength_nm": cfg["laser"]["wavelength_nm"],
                    "opto_only_in_turn_round": p.turn_us is not None})
    return {f"pyris.scan.{k}": v for k, v in out.items()}


def write_frames_csv(movies, lost: list[int], frames: int, folder, insist=lambda do: do()) -> None:
    """<movie>_frames.csv in folder with every frame of the file. Nothing is written if none was lost."""
    lost = {k for k in lost if k < frames}
    for movie in map(Path, movies) if lost else ():
        text = "frame,status\n" + "".join(f"{k},{'blank' if k in lost else 'ok'}\n" for k in range(frames))
        insist(NewText(Path(folder) / f"{movie.stem}_frames.csv", text, encoding="utf-8", newline=""))
