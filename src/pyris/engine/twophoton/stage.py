"""Origin and saved locations of the stage. They are kept in stage.yaml in the folder of the setup (not in git).

Everything is stored as the controller counts it, so a new origin does not move any saved location. z is depth: larger is
deeper. The depth of a location is z_fine + z_coarse, whichever of the two moved.
"""

from __future__ import annotations

import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

ABOVE, IN_PLANE, BELOW = -1, 0, 1


@dataclass
class Location:
    name: str
    at: dict  # axis: position of the controller
    saved: str = ""
    mouse: str = ""
    roi: list | None = None  # imaging region


def depth(at: dict) -> float:
    return float(at.get("z_fine", 0.0)) + float(at.get("z_coarse", 0.0))


@dataclass
class StageMap:
    path: Path | None = None
    origin: dict = field(default_factory=dict)
    locations: list = field(default_factory=list)

    @classmethod
    def load(cls, path) -> "StageMap":
        out = cls(Path(path))
        try:
            data = yaml.safe_load(out.path.read_text(encoding="utf-8")) or {}
        except FileNotFoundError:
            return out
        out.origin = {k: float(v) for k, v in (data.get("origin") or {}).items()}
        out.locations = [Location(**d) for d in data.get("locations") or []]
        return out

    def save(self) -> None:
        if self.path is None:
            return
        new = self.path.with_suffix(".tmp")
        new.write_text(yaml.safe_dump(self.to_dict(), sort_keys=False, allow_unicode=True), encoding="utf-8")
        os.replace(new, self.path)

    def to_dict(self) -> dict:
        return {"origin": dict(self.origin), "locations": [asdict(x) for x in self.locations]}

    def relative(self, at: dict) -> dict:
        """As it is shown: counted from the origin."""
        return {a: v - self.origin.get(a, 0.0) for a, v in at.items()}

    def absolute(self, shown: dict) -> dict:
        return {a: v + self.origin.get(a, 0.0) for a, v in shown.items()}

    def set_origin(self, at: dict) -> None:
        self.origin = {a: float(v) for a, v in at.items()}
        self.save()

    def add(self, at: dict, name: str = "", mouse: str = "", roi=None) -> Location:
        used = {x.name for x in self.locations}
        name = name.strip()
        if name in used:
            raise ValueError(f"There is already a location {name}.")
        n = 1
        while not name or name in used:
            name, n = f"L{n}", n + 1
        out = Location(name, {a: round(float(v), 3) for a, v in at.items()}, time.strftime("%Y-%m-%d %H:%M"), mouse,
                       list(roi) if roi else None)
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


def moves(now: dict, target: dict) -> list[dict]:
    """The order of the axes for a longer way: away from the tissue first, sideways, and down at the end."""
    z = {a: v for a, v in target.items() if a.startswith("z")}
    rest = {a: v for a, v in target.items() if a not in z}
    up = {a: v for a, v in z.items() if v < now.get(a, v)}
    down = {a: v for a, v in z.items() if a not in up}
    return [step for step in (up, rest, down) if step]
