"""Origin and saved locations of the stage. They are kept in stage.yaml in the folder of the setup (not in git), or, once
a mouse is chosen, in the folder of the mouse (mouse.py).

Everything is stored as the controller counts it, so a new origin does not move any saved location. z is depth: larger is
deeper. The depth of a location is z_fine + z_coarse, whichever of the two moved.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from ..journal import commands
from ..savefile import write_text

ABOVE, IN_PLANE, BELOW = -1, 0, 1


@dataclass
class Location:
    name: str
    at: dict  # axis: position of the controller
    saved: str = ""
    mouse: str = ""
    roi: list | None = None  # imaging region
    record: dict = field(default_factory=dict)  # what is recorded here when several locations are, see tour.py
    kept: dict = field(default_factory=dict)  # its reference image: see mouse.py; without a mouse "file", the _rois.json with it


def depth(at: dict) -> float:
    return float(at.get("z_fine", 0.0)) + float(at.get("z_coarse", 0.0))


@commands(name="map", but=("relative", "absolute", "to_dict"))
@dataclass
class StageMap:
    path: Path | None = None
    origin: dict = field(default_factory=dict)
    locations: list = field(default_factory=list)
    kept_z: float | None = None  # fine + coarse, to come back to
    zero_z: float | None = None  # fine + coarse: where the relative z is 0; has nothing to do with the origin
    calibration: dict = field(default_factory=dict)  # {"px_per_um": 2 x 2, "rotation", "measured"}, see finder.py; "um_per_px" if only the size was measured (pixelsize.py)

    @classmethod
    def load(cls, path) -> "StageMap":
        out = cls(Path(path))
        try:
            data = yaml.safe_load(out.path.read_text(encoding="utf-8")) or {}
        except FileNotFoundError:
            return out
        out.origin = {k: float(v) for k, v in (data.get("origin") or {}).items()}
        out.locations = [Location(**d) for d in data.get("locations") or []]
        out.kept_z = None if data.get("kept_z") is None else float(data["kept_z"])
        out.zero_z = None if data.get("zero_z") is None else float(data["zero_z"])
        out.calibration = data.get("calibration") or {}
        return out

    def save(self) -> None:
        if self.path is None:
            return
        write_text(self.path, yaml.safe_dump(self.to_dict(), sort_keys=False, allow_unicode=True))

    def to_dict(self) -> dict:
        locations = [{k: v for k, v in asdict(x).items() if k != "kept"} for x in self.locations]
        for d, x in zip(locations, self.locations):
            if x.kept.get("file"):
                d["kept"] = {"file": str(x.kept["file"]), "turned": float(x.kept.get("turned", 0.0))}
        return {"origin": dict(self.origin), "locations": locations,
                "kept_z": self.kept_z, "zero_z": self.zero_z, "calibration": dict(self.calibration)}

    def relative(self, at: dict) -> dict:
        """As it is shown: counted from the origin."""
        return {a: v - self.origin.get(a, 0.0) for a, v in at.items()}

    def absolute(self, shown: dict) -> dict:
        return {a: v + self.origin.get(a, 0.0) for a, v in shown.items()}

    def set_origin(self, at: dict) -> None:
        self.origin = {a: float(v) for a, v in at.items()}
        self.save()

    def set_calibration(self, px_per_um, rotation: float) -> None:
        self.calibration = {"px_per_um": [[round(float(v), 6) for v in row] for row in px_per_um],
                            "rotation": float(rotation), "measured": time.strftime("%Y-%m-%d %H:%M"),
                            **{k: v for k, v in self.calibration.items() if k == "sideways"}}
        self.save()

    def set_sideways(self, um_per_um) -> None:
        """How far the image goes in x and y for 1 µm deeper, see pixelsize.py. It stays until it is measured again."""
        self.calibration = {**self.calibration, "sideways": [round(float(v), 4) for v in um_per_um]}
        self.save()

    def set_pixel_size(self, um_per_px, entered: bool = False) -> None:
        """x, y in µm, entered by the user or measured without knowing which way the stage went: the matrix for Find reference stays as it is."""
        kept = {k: v for k, v in self.calibration.items() if k not in ("size_measured", "size_entered")}
        self.calibration = {**kept, "um_per_px": [round(float(v), 5) for v in um_per_px],
                            "size_entered" if entered else "size_measured": time.strftime("%Y-%m-%d %H:%M")}
        self.save()

    def set_zero_z(self, z: float) -> None:
        self.zero_z = round(float(z), 3)
        self.save()

    def keep_z(self, z: float) -> None:
        self.kept_z = round(float(z), 3)
        self.save()

    def add(self, at: dict, name: str = "", mouse: str = "", roi=None, record=None) -> Location:
        used = {x.name for x in self.locations}
        name = name.strip()
        if name in used:
            raise ValueError(f"There is already a location {name}.")
        n = 1
        while not name or name in used:
            name, n = f"L{n}", n + 1
        out = Location(name, {a: round(float(v), 3) for a, v in at.items()}, time.strftime("%Y-%m-%d %H:%M"), mouse,
                       list(roi) if roi else None, dict(record or {}))
        self.locations.append(out)
        self.save()
        return out

    def rename(self, i: int, name: str) -> None:
        name = name.strip()
        if not name or any(x.name == name for k, x in enumerate(self.locations) if k != i):
            raise ValueError("Give each location a name of its own.")
        self.locations[i].name = name
        self.save()

    def remove(self, i: int) -> None:
        del self.locations[i]
        self.save()

    @staticmethod
    def direction(location: Location, now: dict, plane_um: float) -> int:
        """Is it above (nearer to the surface), in, or below the plane in focus?"""
        d = depth(location.at) - depth(now)
        return IN_PLANE if abs(d) <= plane_um else BELOW if d > 0 else ABOVE


def moves(now: dict, at: dict, play: float = 0.0) -> list[dict]:
    """The way to a saved location. Its depth is reached with fine z alone: coarse z and the rotation are only ever moved by hand.
    Away from the tissue first, then sideways, then down; the last `play` µm always downwards, so that the same depth is the same place."""
    sideways = {a: float(v) for a, v in at.items() if a in ("x", "y") and a in now and v != now[a]}
    if "z_fine" not in now or not any(a in at for a in ("z_fine", "z_coarse")):
        return [sideways] if sideways else []
    z = depth(at) - float(now.get("z_coarse", 0.0))
    above = z - play
    up = [{"z_fine": above}] if now["z_fine"] > above else []
    return [*up, *([sideways] if sideways else []), {"z_fine": z}]
