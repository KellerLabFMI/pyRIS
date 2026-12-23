"""The lab's two-photon files: one .bin per channel with an .ini beside it.

.bin, as the lab's MATLAB function load_bin reads it (little endian):
  int16 number of lines, int16 pixels per line, then the frames: int16 pixels, line after line. With piezo layers the
  frames of the layers follow each other (layer 1, 2, ... n, 1, 2, ...).
.ini, as readini reads it: lines `key = "value"` with the names of the present program (CRS.*, FPGA.*, piezo.*). What is
  new has names that begin with pyris.; load_bin only needs piezo.nbrlayers.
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
