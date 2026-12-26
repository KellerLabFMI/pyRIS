"""Where a recording was made, with a reference image to find it again (in records_folder); and the live traces of drawn ROIs.

<recording>_rois.json and one picture per channel and piezo layer, <recording>_ref_ch525.png (16 bit, the mean of the file;
negative values are 0). In the lab's words a ROI is such a place too. The ROIs drawn on the images are something else: a view for the
moment, in pixels of the full field, and never saved.
"""

from __future__ import annotations

import json
import time
from collections import deque
from dataclasses import replace
from pathlib import Path

import numpy as np

from ..files import write_png16
from ..playback import Region, divide_by_median

WINDOW_S = 60.0


def moved(region: Region, dx: float, dy: float) -> Region:
    """The same ROI counted from another corner: full field to frame, or back."""
    return replace(region, x=region.x + dx, y=region.y + dy, corners=tuple((x + dx, y + dy) for x, y in region.corners))


def mouse_doubt(name: str, saved: str, chosen: str) -> str:
    """Why it is not certain that a file with ROIs is of the chosen mouse; empty: it is."""
    if saved and saved == chosen:
        return ""
    if saved and chosen:
        return f"{name} was saved for mouse {saved}, but the mouse is {chosen}."
    if saved:
        return f"{name} was saved for mouse {saved}, but there is no mouse ID here to compare it with."
    return f"{name} does not say of which mouse it is" + (f". The mouse here is {chosen}." if chosen else ", and there is no mouse ID here.")


def save_rois(path, roi, full, images: dict | None = None, stage: dict | None = None, note: str = "") -> list[Path]:
    """Where it was recorded (stage: position, origin, saved locations) and what it looked like there, to find it again.
    images: {"ch525": [layer, line, pixel]} of the region `roi`. Nothing is written over. The ROIs drawn on the images are only for the
    screen and are not saved; "rois" stays, empty, for programs that expect it."""
    path = Path(path)
    base = path.name.removesuffix(".json").removesuffix("_rois")
    refs, out = {}, []
    for suffix, stack in (images or {}).items():
        refs[suffix] = []
        for k, image in enumerate(stack):
            p = path.with_name(f"{base}_ref_{suffix}" + (f"_layer{k + 1}" if len(stack) > 1 else "") + ".png")
            if p.exists():
                raise FileExistsError(f"{p.name} already exists.")
            write_png16(p, np.clip(image, 0, None).astype(np.uint16))
            refs[suffix].append(p.name)
            out.append(p)
    data = {"saved": time.strftime("%Y-%m-%d %H:%M:%S"), "coordinates": "pixels of the full field", "note": note,
            "full_field": list(full), "imaged_region": list(roi), "stage": stage or {}, "reference": refs,
            "rois": []}
    with open(path, "x", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    return [path, *out]


def load_rois(path, images: bool = True) -> dict:
    """{"roi", "full", "saved", "stage", "images": {suffix: [layer][line, pixel]}}. ValueError if it is no ROI file."""
    path = Path(path)
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        if "places" in d:
            raise ValueError(f"it holds all places of mouse {d.get('mouse')}. Enter the mouse ID on the Imaging page instead")
        roi, full = tuple(d["imaged_region"]), tuple(d["full_field"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"{path.name} is not the _rois.json file of a recording: {error}") from None
    found = {}
    for suffix, names in ((d.get("reference") or {}) if images else {}).items():
        try:
            found[suffix] = [read_png16(path.with_name(n)) for n in names]
        except (OSError, ValueError):
            pass  # the position can be used without it
    return {"roi": roi, "full": full, "saved": str(d.get("saved", "")), "stage": d.get("stage") or {},
            "images": found}


def read_png16(path) -> np.ndarray:
    """A picture that write_png16 made."""
    import struct
    import zlib
    data = Path(path).read_bytes()
    w, h, bits, colour = struct.unpack(">IIBB", data[16:26])
    if data[:4] != b"\x89PNG" or (bits, colour) != (16, 0):
        raise ValueError(f"{Path(path).name} is not a 16 bit grey picture")
    at, body = 8, b""
    while at < len(data):
        n, kind = struct.unpack(">I4s", data[at:at + 8])
        body += data[at + 8:at + 8 + n] if kind == b"IDAT" else b""
        at += n + 12
    rows = np.frombuffer(zlib.decompress(body), np.uint8).reshape(h, 1 + 2 * w)
    if rows[:, 0].any():
        raise ValueError(f"{Path(path).name} was changed by another program")
    return rows[:, 1:].copy().view(">u2").astype(np.uint16)


class LiveTraces:
    """The last minute of every ROI, from every frame: the acquisition process computes the means."""

    def __init__(self):
        self.key, self.regions = 0, []
        self.t, self.v = deque(), deque()
        self.newest: deque = deque(maxlen=50)  # (number, when the frame came, means): the last ones, for triggers (engine/triggers/sources.py)

    def set_regions(self, regions) -> int:
        self.regions = list(regions)
        self.key += 1
        self.clear()
        return self.key

    def clear(self) -> None:
        self.t.clear()
        self.v.clear()

    def add(self, key: int, rows, came=()) -> None:
        """rows: (s in the scan, means). came: when each frame was there (perf_counter)."""
        if key != self.key:
            return  # of the ROIs before the last change
        for at, (_, v) in zip(came, rows):
            self.newest.append((self.newest[-1][0] + 1 if self.newest else 1, at, v))
        for t, v in rows:
            if self.t and t < self.t[-1]:
                self.clear()
            self.t.append(t)
            self.v.append(v)
        while self.t and self.t[-1] - self.t[0] > WINDOW_S:
            self.t.popleft()
            self.v.popleft()

    def get(self, kind: str = "mean") -> tuple[np.ndarray, np.ndarray]:
        """(seconds, [channel, ROI, time]). dff: divided by the median of the minute that is shown, baseline 1."""
        if not self.t:
            return np.zeros(0), np.zeros((0, 0, 0))
        v = np.asarray(self.v, float).transpose(1, 2, 0)
        if kind == "dff":
            v = np.stack([np.stack([divide_by_median(x) for x in c]) if len(c) else c for c in v])
        return np.asarray(self.t), v
