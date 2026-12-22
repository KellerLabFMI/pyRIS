"""The lab .wid movie format and its .wii settings file.

Layout, checked against the existing recordings in D:\\RawData\\mirashre (SM_*, MH_*):

  - no file header; the file is a sequence of frame records
  - one record: uint16 line_length, uint16 n_lines, then line_length * n_lines uint16 pixels
  - little endian; the pixels follow the camera readout: line after line
    (a 1200 x 1107 pco ROI gives records starting 1200, 1107 and a record size of
    4 + 2 * 1200 * 1107 = 2,656,804 bytes)
  - pco 'binary' time stamp mode puts a BCD time stamp into the first 14 pixels of every
    frame: image counter (4 BCD bytes), year (2), month, day, hour, minute, second and
    microseconds (3). The lower byte of each pixel holds one BCD byte.

In numpy terms, for a frame of shape (n_lines, line_length) as the camera returns it:
    header = struct.pack('<HH', line_length, n_lines); body = frame.astype('<u2').tobytes()
MATLAB load_wid_data reads it unchanged (it sees the transposed frame, as before).

The .wii file is plain text: a '[widefield config]' line and 'name = value' lines, with
CRLF line ends. The first keys are the ones already in use; the extra keys describe the
new acquisition settings.
"""

from __future__ import annotations

import datetime as _dt
import os
import struct
from pathlib import Path

import numpy as np

MAX_COUNTS = 65535  # largest pixel value of the 16-bit camera (a pixel at this value is saturated)
HEADER = struct.Struct("<HH")


class WidWriter:
    """Append frames to a .wid file. Each frame is written whole, so the file stays
    readable if the recording stops early."""

    # a small buffer: larger frames go to the system directly, without a copy (1.5 -> 2.2 GB/s for full frames)
    def __init__(self, path, buffering: int = 64 * 1024):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._f = open(self.path, "wb", buffering=buffering)
        self.frames = 0
        self.shape = None

    def write(self, frame: np.ndarray) -> None:
        if frame.dtype != np.uint16:
            frame = frame.astype(np.uint16)
        n_lines, line_length = frame.shape
        if self.shape is None:
            self.shape = frame.shape
        self._f.write(HEADER.pack(line_length, n_lines))
        self._f.write(memoryview(np.ascontiguousarray(frame)).cast("B"))
        self.frames += 1

    def flush(self) -> None:
        self._f.flush()

    def close(self, wait_for_disk: bool = True) -> None:
        """wait_for_disk=False: the system writes its cache out by itself (while a recording goes on, forcing
        many GB out at once would only delay the next file)."""
        if self._f and not self._f.closed:
            self._f.flush()
            if wait_for_disk:
                os.fsync(self._f.fileno())
            self._f.close()


class WidReader:
    """Random access to the frames of a .wid file (all frames must have one size)."""

    def __init__(self, path):
        self.path = Path(path)
        with open(self.path, "rb") as f:
            head = f.read(4)
        if len(head) < 4:
            raise ValueError(f"{self.path} has no frames.")
        self.line_length, self.n_lines = HEADER.unpack(head)
        self.record = 4 + 2 * self.line_length * self.n_lines

    @property
    def shape(self) -> tuple[int, int]:
        return self.n_lines, self.line_length

    def __len__(self) -> int:
        return os.path.getsize(self.path) // self.record

    def frame(self, i: int) -> np.ndarray:
        with open(self.path, "rb") as f:
            f.seek(i * self.record)
            return self._decode(f.read(self.record))

    def _decode(self, rec: bytes) -> np.ndarray:
        w, h = HEADER.unpack_from(rec)
        if (w, h) != (self.line_length, self.n_lines):
            raise ValueError(f"Frame size changed inside {self.path}.")
        return np.frombuffer(rec, dtype="<u2", offset=4).reshape(h, w)

    def iter_frames(self, start: int = 0, stop: int | None = None):
        stop = len(self) if stop is None else stop
        with open(self.path, "rb", buffering=8 * 1024 * 1024) as f:
            f.seek(start * self.record)
            for _ in range(start, stop):
                rec = f.read(self.record)
                if len(rec) < self.record:
                    return
                yield self._decode(rec)

    def memmap(self) -> np.ndarray:
        """All frames as a read-only (n, n_lines, line_length) view, without the headers."""
        n = len(self)
        mm = np.memmap(self.path, dtype="<u2", mode="r", shape=(n, self.record // 2))
        return mm[:, 2:].reshape(n, self.n_lines, self.line_length)


def _bcd(v: int) -> int:
    v &= 0xFF
    return (v >> 4) * 10 + (v & 0x0F)


def decode_pco_timestamp(frame: np.ndarray) -> dict | None:
    """Read the pco BCD time stamp from the first 14 pixels (None if it does not parse)."""
    px = np.asarray(frame).reshape(-1)[:14].astype(np.int64)
    d = [_bcd(int(p)) for p in px]
    try:
        counter = d[0] * 1000000 + d[1] * 10000 + d[2] * 100 + d[3]
        t = _dt.datetime(d[4] * 100 + d[5], d[6], d[7], d[8], d[9], d[10], d[11] * 10000 + d[12] * 100 + d[13])
    except ValueError:
        return None
    return {"counter": counter, "time": t}


def encode_pco_timestamp(frame: np.ndarray, counter: int, when: _dt.datetime) -> None:
    """Write a pco-style BCD time stamp into the first 14 pixels (used by the simulator)."""
    def b(x):
        return ((x // 10) << 4) | (x % 10)
    c = counter % 100000000
    us = when.microsecond
    vals = [c // 1000000, (c // 10000) % 100, (c // 100) % 100, c % 100, when.year // 100, when.year % 100,
            when.month, when.day, when.hour, when.minute, when.second, us // 10000, (us // 100) % 100, us % 100]
    flat = frame.reshape(-1)
    flat[:14] = [b(v) for v in vals]


def write_wii(path, fps: float, exposure_ms: float, roi, frame_shape, extra: dict | None = None) -> None:
    """roi: [x0, y0, width, height] in sensor pixels; frame_shape: (n_lines, line_length)."""
    lines = [
        "[widefield config]",
        f"FrameRate = {fps:g}",
        f"ExpTime (90% duty cycle) = {exposure_ms:g}",
        # The three ROI_* keys are written as in the existing files (meaning not known);
        # the real frame size and region follow under new names.
        "ROI_Constant = 0",
        "ROI_height = 0",
        "ROI_width = 0",
        f"Frame_lines = {frame_shape[0]}",
        f"Frame_line_length = {frame_shape[1]}",
        f"ROI_x0 = {roi[0]}",
        f"ROI_y0 = {roi[1]}",
        f"ROI_sensor_width = {roi[2]}",
        f"ROI_sensor_height = {roi[3]}",
    ]
    for k, v in (extra or {}).items():
        lines.append(f"{k} = {v}")
    with open(path, "w", encoding="ascii", errors="replace", newline="\r\n") as f:
        f.write("\n".join(lines) + "\n")


def read_wii(path) -> dict:
    out = {}
    with open(path, "r", encoding="ascii", errors="replace") as f:
        for line in f:
            if "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def check_counters(counters: list[int]) -> dict:
    """Gaps in the pco image counter = frames the camera made but we did not receive."""
    c = np.asarray(counters, dtype=np.int64)
    if len(c) < 2:
        return {"gaps": 0, "missing": 0}
    d = np.diff(c)
    bad = d != 1
    return {"gaps": int(bad.sum()), "missing": int(np.clip(d[bad] - 1, 0, None).sum()),
            "first_bad": int(np.argmax(bad)) + 1 if bad.any() else None}
