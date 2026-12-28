"""The map of the cortex on the widefield image, and regions at known places of the brain, the same on every day.

Places on the brain are in mm seen from above: ml to the right of the midline, ap to the front of lambda. Two points that the user marks on the
image, lambda and bregma or the inferior cerebral vein (ICV), say where they are on the sensor (`Placement`). A second day's image is compared with
that of the first day (brainalign.py), and the points of the first day move with it.

What pyRIS does not have in its public repository is in the folder brain-map of the lab's private settings:
  cortex_outlines.csv    the lines between the areas: an image of 528 x 456 numbers, 25 µm each, 0 on a line. From the Allen Mouse Brain Common
                         Coordinate Framework, whose terms allow research only and so do not fit the licence of pyRIS
  regions_<name>.csv     more sets of regions: name, ml_mm, ap_mm, size_mm, shape (circle or square)

In the folder of a mouse (mousefolder.py):
  <date>_<time>_<setup>_brain.json       the first day: the points on the image, and its imaging region. The newest one of this setup counts
  images/<date>_<time>_<setup>_brain.png the image; never written over
Beside each recording: <base>_brain.json, with every region in pixels of the sensor.
"""

from __future__ import annotations

import csv
import datetime
import json
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .. import drivers
from .brainalign import Fit, Shot, Stopped, align
from .config import private_folder, resolve_path, rig_name
from .files import write_png16
from .helpers import recording
from .journal import commands
from .mousefolder import SUB, Found, MouseFolders
from .savefile import write_text

MM_PER_PIXEL = 0.025  # of the outlines
OUTLINE_SHAPE = (528, 456)
LAMBDA_AT = (371, 228)  # line and pixel of the outlines. Measured by the lab, as in calliopy (calliopy.widefield)
SECOND = {"bregma": ("Bregma", 4.2), "icv": ("ICV", 7.35)}  # name, mm to the front of lambda
MIN_APART_PX = 20
ENDING = "_brain.json"
REGION_MM = 0.2

# The lab's 14 regions: ml, ap in mm
FOURTEEN = "14 regions"
REGIONS = {"leftV1": (-3.44, 0.02), "rightV1": (2.91, 0.04), "leftV2am": (-2.17, 0.82), "rightV2am": (1.97, 0.78),
           "leftRSC": (-0.49, 0.43), "rightRSC": (0.54, 0.43), "leftS1": (-2.19, 2.97), "rightS1": (1.95, 2.97),
           "leftM1": (-2.11, 4.57), "rightM1": (1.99, 4.49), "leftACC": (-0.61, 4.65), "rightACC": (0.41, 4.63),
           "leftM2": (-0.51, 6.37), "rightM2": (0.45, 6.37)}


@dataclass(frozen=True)
class Place:
    """A region on the brain."""
    name: str
    ml: float
    ap: float
    size: float  # mm: diameter of a circle, side of a square
    shape: str = "circle"


@dataclass(frozen=True)
class Placement:
    """Where the brain is on the sensor. Points are complex numbers, x + iy in pixels."""
    lam: complex
    other: complex
    second: str = "bregma"  # or icv: which point `other` is
    mirrored: bool = False  # on the sensor the right side of the brain is where the left one would be when seen from above

    def __post_init__(self):
        if self.second not in SECOND:
            raise ValueError(f"The second point is {' or '.join(SECOND)}, not {self.second}.")
        if not abs(self.other - self.lam) >= MIN_APART_PX:  # also not a number
            raise ValueError(f"Lambda and {SECOND[self.second][0]} are at the same place.")

    @property
    def per_mm(self) -> complex:
        """What 1 mm to the right on the brain is on the sensor, if it is not mirrored."""
        return 1j * (self.other - self.lam) / SECOND[self.second][1]

    @property
    def px_per_mm(self) -> float:
        return abs(self.per_mm)

    def on_sensor(self, ml, ap) -> tuple[np.ndarray, np.ndarray]:
        """x, y in sensor pixels."""
        ml = np.asarray(ml, float) * (-1 if self.mirrored else 1)
        z = self.per_mm * (ml - 1j * np.asarray(ap, float)) + self.lam
        return z.real, z.imag

    def on_brain(self, x, y) -> tuple[np.ndarray, np.ndarray]:
        """ml, ap in mm."""
        w = (np.asarray(x, float) + 1j * np.asarray(y, float) - self.lam) / self.per_mm
        return w.real * (-1 if self.mirrored else 1), -w.imag

    def moved(self, fit: Fit) -> "Placement":
        return Placement(fit.a * self.lam + fit.b, fit.a * self.other + fit.b, self.second, self.mirrored)

    def to_dict(self) -> dict:
        return {"lambda_px": [round(self.lam.real, 2), round(self.lam.imag, 2)],
                f"{self.second}_px": [round(self.other.real, 2), round(self.other.imag, 2)],
                "mirrored": self.mirrored, "px_per_mm": round(self.px_per_mm, 3)}

    @classmethod
    def from_dict(cls, d: dict) -> "Placement":
        second = next((k for k in SECOND if f"{k}_px" in d), "")
        return cls(complex(*d["lambda_px"]), complex(*d.get(f"{second}_px", (0, 0))), second, bool(d["mirrored"]))


# ---------------------------------------------------------------------- the map
def map_folder() -> Path:
    return private_folder() / "brain-map"


@lru_cache(maxsize=2)
def _label(path: Path, changed: int) -> np.ndarray:
    lines = np.loadtxt(path, delimiter=",")
    if lines.shape != OUTLINE_SHAPE or not (lines == 0).any():
        raise ValueError(f"{path.name} is not a map of {OUTLINE_SHAPE[0]} x {OUTLINE_SHAPE[1]} numbers with 0 on the lines")
    return areas(lines > 0)


@lru_cache(maxsize=4)
def _outlines(path: Path, changed: int) -> tuple:
    out = []
    for line in borders(_label(path, changed)):
        out.append((((line[:, 0] - 0.5) - LAMBDA_AT[1]) * MM_PER_PIXEL, (LAMBDA_AT[0] - (line[:, 1] - 0.5)) * MM_PER_PIXEL))
    return tuple(out)


def outlines() -> tuple:
    """The lines between the areas, each (ml, ap) in mm. FileNotFoundError if this computer does not have the map."""
    path = map_folder() / "cortex_outlines.csv"
    return _outlines(path, path.stat().st_mtime_ns)


def areas(free: np.ndarray, least: int = 20) -> np.ndarray:
    """A number for each area that the lines (False) enclose; the pixels of the lines get that of the nearest one."""
    from scipy import ndimage
    label, _ = ndimage.label(free)
    label[np.bincount(label.ravel())[label] < least] = 0  # specks between the lines
    nearest = ndimage.distance_transform_edt(label == 0, return_distances=False, return_indices=True)
    return label[tuple(nearest)]


def borders(label: np.ndarray, smooth: int = 5) -> list[np.ndarray]:
    """The lines between areas, each [point, (x, y)] on the corners of the pixels: from one corner where three areas meet to the next, or closed."""
    beside = defaultdict(list)

    def edge(a, b):
        beside[a].append(b)
        beside[b].append(a)
    for i, j in zip(*map(np.ndarray.tolist, np.nonzero(label[:, 1:] != label[:, :-1]))):
        edge((j + 1, i), (j + 1, i + 1))
    for i, j in zip(*map(np.ndarray.tolist, np.nonzero(label[1:] != label[:-1]))):
        edge((j, i + 1), (j + 1, i + 1))
    used, out = set(), []

    def follow(a, b):
        line = [a, b]
        used.add(frozenset((a, b)))
        while len(beside[line[-1]]) == 2 and line[-1] != a:
            here = line[-1]
            following = next((n for n in beside[here] if frozenset((here, n)) not in used), None)
            if following is None:
                break
            used.add(frozenset((here, following)))
            line.append(following)
        out.append(_smoothed(np.array(line, float), smooth))
    meet = [p for p, n in beside.items() if len(n) != 2]
    for p in meet + list(beside):  # the second time what is left: the closed ones
        for n in beside[p]:
            if frozenset((p, n)) not in used:
                follow(p, n)
    return out


def _smoothed(line: np.ndarray, n: int) -> np.ndarray:
    """Without the steps of the pixels; the ends stay."""
    if len(line) <= n:
        return line[[0, -1]]
    padded = np.pad(line, ((n // 2, n // 2), (0, 0)), mode="edge")
    mean = np.stack([np.convolve(padded[:, k], np.ones(n) / n, "valid") for k in (0, 1)], 1)
    keep = np.r_[np.arange(0, len(line) - 1, 3), len(line) - 1]
    mean[0], mean[-1] = line[0], line[-1]
    return mean[keep]


@dataclass(frozen=True)
class Areas:
    """The areas of the outlines with the names that the lab's squares have (regions_grid.csv). An area in which there is no square has no name, and is left out."""
    label: np.ndarray  # as areas() gives it
    names: dict  # {number: name}
    squares: tuple  # (ml + i ap, names) of the squares themselves

    def name_at(self, ml, ap) -> list[str]:
        """The area at each of these places and its side: "V1 L". Empty: none with a name."""
        z = np.asarray(ml, float) + 1j * np.asarray(ap, float)
        near = np.abs(z[:, None] - self.squares[0][None])
        square = near.argmin(1)
        line, pixel = (np.floor(v + 0.5).astype(int) for v in (LAMBDA_AT[0] - z.imag / MM_PER_PIXEL, LAMBDA_AT[1] + z.real / MM_PER_PIXEL))
        there = (line >= 0) & (line < self.label.shape[0]) & (pixel >= 0) & (pixel < self.label.shape[1])
        number = np.where(there, self.label[np.clip(line, 0, self.label.shape[0] - 1), np.clip(pixel, 0, self.label.shape[1] - 1)], 0)
        out = []
        for k, (n, s) in enumerate(zip(number, square)):
            name = self.squares[1][s] if near[k, s] < SAME_MM else self.names.get(int(n), "")  # the lab's own name counts where it has one
            out.append(f"{name} {'L' if z[k].real < 0 else 'R'}" if name else "")
        return out

    def rois(self) -> list:
        """[(name, [corner, (ml, ap)])], those that reach over the midline once for each side."""
        out, left = [], np.arange(self.label.shape[1]) < LAMBDA_AT[1]
        for number, name in self.names.items():
            for side, there in (("L", left), ("R", ~left)):
                whole = self.label == number
                mask = np.pad(whole & there, 1)
                if mask.sum() < LEAST_SIDE * whole.sum():
                    continue
                line = max(borders(mask), key=len)
                out.append((f"{name} {side}", np.stack([(line[:, 0] - 1.5 - LAMBDA_AT[1]) * MM_PER_PIXEL, (LAMBDA_AT[0] - (line[:, 1] - 1.5)) * MM_PER_PIXEL], 1)))
        return sorted(out, key=lambda r: r[0])


SAME_MM = 0.03  # a place that is so near to the middle of a square of the lab is this square
LEAST_SIDE = 0.1  # of an area is on a side, or it is not there: only the line at the midline


@lru_cache(maxsize=2)
def _named(outlines_: Path, squares: Path, outlines_changed: int, _squares_changed: int) -> Areas:
    label, there = _label(outlines_, outlines_changed), places_of("grid")
    names = tuple(p.name.split()[0] for p in there)
    votes = defaultdict(Counter)
    for p, name in zip(there, names):
        line, pixel = LAMBDA_AT[0] - p.ap / MM_PER_PIXEL + 0.5, LAMBDA_AT[1] + p.ml / MM_PER_PIXEL + 0.5
        if 0 <= line < label.shape[0] and 0 <= pixel < label.shape[1]:
            votes[int(label[int(line), int(pixel)])][name] += 1
    votes.pop(int(label[0, 0]), None)  # what is around the brain
    return Areas(label, {number: v.most_common(1)[0][0] for number, v in sorted(votes.items())}, (np.array([complex(p.ml, p.ap) for p in there]), names))


def named_areas() -> Areas:
    """OSError: this computer does not have the map, or not the names. ValueError: they cannot be read."""
    paths = map_folder() / "cortex_outlines.csv", map_folder() / "regions_grid.csv"
    return _named(*paths, *(p.stat().st_mtime_ns for p in paths))


def region_sets() -> list[str]:
    """The names of the sets of regions that this computer has."""
    own = sorted(p.stem.removeprefix("regions_") for p in map_folder().glob("regions_*.csv"))
    return [FOURTEEN, *(name for name in own if name != FOURTEEN)]


def places_of(name: str, size: float = REGION_MM) -> list[Place]:
    """The regions of a set. size: of those that have none of their own, as the 14 regions. A file of the lab with that name comes in their place."""
    file = map_folder() / f"regions_{name}.csv"
    if name == FOURTEEN and not file.is_file():
        return [Place(n, ml, ap, size) for n, (ml, ap) in REGIONS.items()]
    if name not in region_sets():
        raise ValueError(f"There is no set of regions with the name {name}.")
    out = []
    with open(file, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            try:
                out.append(Place(row["name"], float(row["ml_mm"]), float(row["ap_mm"]), float(row["size_mm"].strip() or size), row["shape"]))
            except (KeyError, TypeError, AttributeError, ValueError):
                raise ValueError(f"regions_{name}.csv: not a region: {dict(row)}") from None
            if out[-1].shape not in ("circle", "square"):
                raise ValueError(f"regions_{name}.csv: {out[-1].name} is neither a circle nor a square")
    return out


def has_sizes(name: str) -> bool:
    """Does each region of the set have its size? If not, it is chosen in the window."""
    return places_of(name, 1) == places_of(name, 2)


def on_sensor(places, at: Placement) -> list[dict]:
    """The regions in sensor pixels, as they are saved: circles with x, y, radius, squares with their corners."""
    out = []
    for p in places:
        x, y = at.on_sensor(p.ml, p.ap)
        d = {"name": p.name, "shape": "circle" if p.shape == "circle" else "polygon", "x": round(float(x), 2), "y": round(float(y), 2)}
        if p.shape == "circle":
            d["radius"] = round(p.size / 2 * at.px_per_mm, 2)
        else:
            h = p.size / 2
            cx, cy = at.on_sensor(p.ml + np.array([-h, h, h, -h]), p.ap + np.array([-h, -h, h, h]))
            d["corners"] = [[round(float(a), 2), round(float(b), 2)] for a, b in zip(cx, cy)]
        out.append(d)
    return out


def regions_of_file(path, roi, binning: int) -> list:
    """The regions of a _brain.json file in pixels of the frames of a recording, for the data viewer. roi: x0, y0, width, height on the sensor."""
    from .playback import Region
    d, out = json.loads(Path(path).read_text(encoding="utf-8")), []
    for r in d["regions"]:
        if r["shape"] == "circle":
            out.append(Region(r["name"], "circle", (r["x"] - roi[0]) / binning, (r["y"] - roi[1]) / binning, radius=r["radius"] / binning))
        else:
            out.append(Region.polygon(r["name"], [((x - roi[0]) / binning, (y - roi[1]) / binning) for x, y in r["corners"]]))
    return out


# ---------------------------------------------------------------------- of an engine
@dataclass
class FirstDay:
    """What was read from the folder of a mouse. name: empty if it has no first day on this setup."""
    mouse: str
    user: str
    name: str = ""
    saved: str = ""
    channel: str = ""
    placement: Placement | None = None
    shot: Shot | None = None
    server: bool = True


@commands(name="brain", but=("record", "read", "look", "compare", "sensor_regions", "close", "write"))
class BrainMap:
    """The map on the images of an engine, and what each recording gets of it. Nothing here holds up a recording: what is saved with it is made
    when the map changes, and written in a thread."""

    def __init__(self, engine):
        self.e, cfg = engine, engine.cfg
        self.placement: Placement | None = None
        self.mouse = ""  # whose brain it is; empty: not said yet, then it is that of the next recording
        self.channel = ""  # on whose image the points are
        self.set, self.size = FOURTEEN, REGION_MM
        self.fit: Fit | None = None  # how it was found from the first day; None: marked by hand
        self.first = ""  # file of the first day
        self._record: dict | None = None
        self.rig = re.sub(r"[^A-Za-z0-9-]+", "-", rig_name(cfg) or "setup")
        self.test = drivers.is_simulated(cfg, "camera")
        self._folders = None

    @property
    def folders(self) -> MouseFolders:
        if self._folders is None:
            cfg = self.e.cfg
            if self.test:  # never beside real mice
                folder = resolve_path(cfg, cfg["test_mouse_folder"])
                server, local = folder / "server", folder / "this_computer"
                server.mkdir(parents=True, exist_ok=True)
            else:
                named = str(cfg["mouse_folder"]).strip()
                server, local = resolve_path(cfg, named) if named else None, resolve_path(cfg, cfg["mouse_folder_local"])
            self._folders = MouseFolders(server, local, cfg["mouse_folder_keep_days"], self.e._msg)
            self._folders.start()
        return self._folders

    @property
    def on_server(self) -> bool:
        """There is a folder of the mice on a server; otherwise the first day stays on this computer."""
        return self.test or bool(str(self.e.cfg["mouse_folder"]).strip())

    @property
    def has_folders(self) -> bool:
        """They were used in this run of the program."""
        return self._folders is not None

    def close(self) -> str:
        left = self._folders.close(2)
        return f"{left} files are only on this computer; they are copied at the next start" if left else "All files are in place"

    # ------------------------------------------------------------------ the map
    @property
    def applies(self) -> bool:
        """It is of the mouse that is there now, as far as is known."""
        return self.placement is not None and (not self.mouse or self.mouse.lower() == self.e.session.get("subject_id", "").lower())

    def place(self, placement: Placement, mouse: str = "", channel: str = "") -> None:
        """Marked by hand."""
        self._set(placement, mouse, channel, None, "")

    def found(self, day: FirstDay, fit: Fit, channel: str = "") -> None:
        """The points of the first day, where they are now."""
        self._set(day.placement.moved(fit), day.mouse, channel, fit, day.name)

    def _set(self, placement, mouse, channel, fit, first) -> None:
        self.placement, self.mouse, self.channel, self.fit, self.first = placement, mouse, channel, fit, first
        self._make()

    def choose(self, name: str, size: float = REGION_MM) -> None:
        """Which regions."""
        places_of(name, size)  # or it says why not
        self.set, self.size = name, float(size)
        self._make()

    def clear(self) -> None:
        self._set(None, "", "", None, "")

    def sensor_regions(self) -> list[dict]:
        return [] if self._record is None else self._record["regions"]

    def _make(self) -> None:
        if self.placement is None:
            self._record = None
            return
        self._record = {"channel": self.channel, "brain": self.placement.to_dict(), "set": self.set, "regions": on_sensor(places_of(self.set, self.size), self.placement),
                        "first_day": {"file": self.first, **self.fit.to_dict()} if self.fit else None,
                        "pixels": "of the sensor, x to the right and y down, from the corner of its first pixel"}

    def record(self) -> dict | None:
        """What the recording that starts now gets. None: there is no map, or it is that of another mouse."""
        if self._record is None:
            return None
        mouse = self.e.session.get("subject_id", "")
        if self.applies:
            self.mouse = mouse
        else:
            self.e._msg(f"The brain areas on the image are those of {self.mouse}: they are not saved with this recording", "WARN")
            return None
        return {"mouse": mouse, **self._record}

    def write(self, path: Path, record: dict) -> None:
        """In a thread: a recording does not wait for it, and does not end if it fails."""
        def run():
            try:
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                write_text(path, json.dumps(record, indent=1), safe=False)
            except OSError as error:
                self.e._msg(f"The regions on the brain could not be saved with the recording: {error}", "WARN")
        threading.Thread(target=run, name="brain regions", daemon=True).start()

    # ------------------------------------------------------------------ the first day. Can take seconds: called in a thread
    def look(self, text: str) -> Found:
        return self.folders.look(text)

    def read(self, found: Found, user: str) -> FirstDay:
        """The newest first day of this mouse on this setup."""
        f, mouse, there = self.folders, found.mouse, True
        ending = f"_{self.rig}{ENDING}"
        try:
            names = set.union(*f.names(user, mouse))
        except (OSError, RuntimeError):
            names, there = {p.name for p in f.folder(user, mouse).glob(f"*{ending}")}, False
        for name in sorted((n for n in names if n.endswith(ending)), reverse=True):
            d = json.loads(f.fetch(f"{user}/{mouse}/{SUB}/{name}").read_text(encoding="utf-8"))
            from .twophoton.rois import read_png16
            image = read_png16(f.fetch(f"{user}/{mouse}/{SUB}/images/{d['image']}"))
            return FirstDay(mouse, user, name, d["saved"], d.get("channel", ""), Placement.from_dict(d["brain"]),
                            Shot(image, tuple(d["roi_sensor"]), int(d["binning"])), there)
        return FirstDay(mouse, user, server=there)

    def save_first(self, found: Found, user: str, placement: Placement, shot: Shot, channel: str = "") -> FirstDay:
        """This image, with these points on it, is what later days are compared with. An earlier one stays in the folder, but does not count any more."""
        f = self.folders
        if not found.owners:
            f.make(found, user)
            user = found.owners[0]
        now = datetime.datetime.now()
        name = f"{now:%Y%m%d_%H%M%S}_{self.rig}{ENDING}"
        folder = f.folder(user, found.mouse)
        (folder / "images").mkdir(parents=True, exist_ok=True)
        if (folder / name).exists():
            raise RuntimeError("Saved a moment ago. Try again.")
        image = Path(name).with_suffix(".png").name
        write_png16(folder / "images" / image, np.asarray(shot.image).clip(0, 65535).astype(np.uint16))
        day = FirstDay(found.mouse, user, name, f"{now:%Y-%m-%d %H:%M}", channel, placement, shot)
        write_text(folder / name, json.dumps({"mouse": found.mouse, "saved": day.saved, "rig": self.rig, "channel": channel, "image": image,
                                              "roi_sensor": [int(v) for v in shot.roi], "binning": shot.binning,
                                              "brain": placement.to_dict()}, indent=1))
        f.changed()
        return day

    def compare(self, day: FirstDay, shot: Shot) -> Fit:
        if recording():
            raise Stopped("Not while something is recorded.")
        return align(day.shot, shot, recording)
