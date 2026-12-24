"""The lab's two-photon files: one .bin per channel with an .ini beside it.

.bin, as the lab's MATLAB function load_bin reads it (little endian):
  int16 number of lines, int16 pixels per line, then the frames: int16 pixels, line after line. With piezo layers the
  frames of the layers follow each other (layer 1, 2, ... n, 1, 2, ...).
.ini, as readini reads it: lines `key = "value"` with the names of the present program (CRS.*, FPGA.*, piezo.*). What is
  new has names that begin with pyris.; load_bin only needs piezo.nbrlayers. The settings of the scan are a block of their own
  at the end, pyris.scan.* (`ini.pyris.scan` after readini). readini stops at every line without "=", so there is no
  [section] line, no empty line and no comment; and it drops a name that is also the beginning of another (a and a.b).
_frames.csv: only beside a recording that lost frames. While it runs they are noted in a temporary file, see LostFrames.
"""

from __future__ import annotations

import datetime
import os
import struct
from pathlib import Path

import numpy as np

HEADER = struct.Struct("<hh")


class BinWriter:
    """Every frame is written whole, so the file can be read when a recording ends early. Never writes over a file."""

    def __init__(self, path, shape: tuple[int, int]):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.shape, self.frames = tuple(shape), 0
        self._f = open(self.path, "xb", buffering=0)
        self._f.write(HEADER.pack(*self.shape))

    def write(self, frame: np.ndarray) -> None:
        if frame.dtype != np.int16 or frame.shape != self.shape:
            raise ValueError(f"a frame of {self.shape} int16 pixels is needed, not {frame.shape} {frame.dtype}")
        data = memoryview(np.ascontiguousarray(frame, dtype="<i2")).cast("B")
        while data:  # an unbuffered file may take only a part
            data = data[self._f.write(data):]
        self.frames += 1

    def close(self) -> None:
        if not self._f.closed:
            self._f.close()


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


def write_ini(path, values: dict) -> None:
    """Values that are numbers are written plainly: readini takes them as numbers although they are in quotes."""
    def text(v):
        if isinstance(v, bool):
            return str(int(v))
        if isinstance(v, (list, tuple)):
            return " ".join(text(x) for x in v)
        if isinstance(v, float):
            return f"{v:.10g}"
        return str(v).replace('"', "'").replace("\n", " ").replace("=", ":")  # readini divides the line at "="
    with open(path, "x", encoding="latin-1", errors="replace", newline="\r\n") as f:
        for k, v in values.items():
            f.write(f'{k}="{text(v)}"\n')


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
        "CRS.amplitude": float(cfg["scanner"]["resonant_amplitude_v"]),
        "CRS.noScanLines": scan.roi[3],
        "CRS.startdelay": int(cfg["digitizer"]["start_delay"]) + int(cfg["acquisition"]["line_offset"]),
        "FPGA.framesperzstep": int(z["frames"]) if stack else 0,
        "FPGA.zstep": float(z["step_um"]) if stack else 0,
        "piezo.nbrlayers": scan.layers,
        "piezo.amplitude": float(cfg["acquisition"]["piezo_amplitude_v"]) if scan.layers > 1 else 0.0,
        "piezo.retracesamples": int(cfg["piezo"]["retrace_lines"]),
        "pyris.framerate_hz": round(scan.frame_rate_hz, 6),
        "pyris.framerate_per_layer_hz": round(scan.rate_hz, 6),
        "pyris.resonance_hz": float(cfg["scan"]["resonance_hz"]),
        "pyris.piezo_offset_v": float(cfg["acquisition"]["piezo_offset_v"]),
        "pyris.line_offset": int(cfg["acquisition"]["line_offset"]),
        "pyris.layer_distance_um": scan.layer_um if scan.layer_um or scan.layers == 1 else "not measured",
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
        "resonance_hz": float(cfg["scan"]["resonance_hz"]),
        "line_rate_hz": float(scan.line_rate_hz),
        "frame_rate_hz": float(scan.frame_rate_hz),
        "frame_rate_per_layer_hz": float(scan.rate_hz),
        "line_offset": int(a["line_offset"]),
        "layers": scan.layers,
        "layer_piezo_v": [float(v) for v in scan.piezo_v],
        "layer_distance_um": scan.layer_um if scan.layer_um or scan.layers == 1 else "not measured",
        "channels": [c["suffix"] for c in cfg["channels"]],
        "saved_channels": list(saved),
        "pmt_gain_percent": [float(v) for v in gains],  # in the order of the channels; z series: at its first depth, like the power
        "pmt_on": [bool(v) for v in now["detector"].get("on") or []],
        "wavelength_nm": now["imaging_laser"].get("wavelength_nm", 0),
        "laser_power_percent": float(now["power"].get("percent", 0) if first.power is None else first.power),
        "monitor_flicker": flicker["mode"],
        "monitor_flicker_us": flicker["lit_dark_lit_dark_us"],
    }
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


class LostFrames:
    """The numbers of the frames that one file of a recording lost, in a temporary file: each is on the disk at once, so
    they are known even if the process ends. A recording never fails because of this file."""

    def __init__(self, path):
        self.path, self.numbers, self._f = Path(path), [], None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._f = open(self.path, "w", encoding="utf-8", newline="")
        except OSError:
            pass

    def add(self, number: int) -> None:
        self.numbers.append(number)
        try:
            if self._f is not None:
                self._f.write(f"{number}\n")
                self._f.flush()
        except OSError:
            self._f = None

    def finish(self, movies, frames: int) -> None:
        """Lists them beside the movies, if there are any. If that fails, the temporary file stays."""
        if self._f is not None:
            self._f.close()
        write_frames_csv(movies, self.numbers, frames)
        remove(self.path)

    @staticmethod
    def read(path) -> list[int]:
        try:
            lines = Path(path).read_text(encoding="utf-8").split("\n")[:-1]  # what follows the last end of line is not complete
        except OSError:
            return []
        return [int(x) for x in lines if x.isdecimal()]


def remove(path) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass  # only a leftover


def write_frames_csv(movies, lost: list[int], frames: int) -> None:
    """<movie>_frames.csv with every frame of the file. Nothing is written if none was lost."""
    lost = {k for k in lost if k < frames}
    for movie in map(Path, movies) if lost else ():
        with open(movie.with_name(movie.stem + "_frames.csv"), "x", encoding="utf-8", newline="") as csv:
            csv.write("frame,status\n" + "".join(f"{k},{'blank' if k in lost else 'ok'}\n" for k in range(frames)))
