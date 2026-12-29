"""Origin, saved locations and reference images of a mouse, in its folder (../mousefolder.py).

  <date>_<time>_<setup>_rois.json   all places of the mouse. The origin is one of them, the first. One file for each session: a later
                                    session writes a new one, so nothing of an earlier day is lost. The newest one counts.
  stage_<setup>.yaml                what only this setup can know: where its controller had the origin, its calibration, the kept z
  images/...png                     reference images, one for each channel and layer; never written over

In the _rois.json file a place is so many µm from the origin, so it is the same for every setup and after the mouse was mounted again.
While a mouse is chosen, engine.map is a MouseMap. Its places are positions of the controller, like those of the setup:
position of the origin + distance from it. After the mouse was mounted again these are all wrong by the same shift and turn. So
they are held back (`hold`) until one of the places was found by its reference image, which moves all of them with it.

Every place keeps in `turned` by how much the tissue in its image is turned, compared with how the mouse is mounted now.
"""

from __future__ import annotations

import copy
import datetime
import json
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml

from ...drivers import is_simulated
from ..config import resolve_path, rig_name
from ..files import write_png16
from ..journal import commands
from ..mousefolder import SUB, Found, MouseFolders
from ..savefile import write_text
from . import irislist
from .finder import Anchor, deeper
from .placeimage import check_place
from .rois import load_rois, read_png16
from .stage import Location, StageMap, depth
from .stagejob import pixel_um

ORIGIN = "Origin"
SAME_PLACE_UM = 5.0  # saving here changes the place that is there, instead of making a new one
HOLD = "First find one of the places: choose it, go there by hand, then Measure shift or Here it is"


@commands(name="map", but=("save",))
class MouseMap(StageMap):
    """Saves into the folder of the mouse."""

    def __init__(self, owner: "MousePlaces", calibration: dict):
        super().__init__(calibration=copy.deepcopy(calibration))
        self.owner = owner

    def save(self) -> None:
        self.owner.save()

    def set_origin(self, at: dict) -> None:
        raise RuntimeError("The origin of a subject is set with its image: MousePlaces.set_origin")

    def set_calibration(self, px_per_um, rotation: float) -> None:
        for p in self.locations:  # images from before it was calibrated: without the size of their pixels no other setup could compare them
            if p.kept.get("rig") == self.owner.rig and p.kept.get("reference") and not p.kept.get("px_per_um"):
                p.kept["px_per_um"] = np.asarray(px_per_um, float).tolist()
        super().set_calibration(px_per_um, rotation)
        self.owner.calibrated()

    def set_pixel_size(self, um_per_px, entered: bool = False) -> None:
        super().set_pixel_size(um_per_px, entered)
        self._also_own()

    def set_sideways(self, um_per_um) -> None:
        super().set_sideways(um_per_um)
        self._also_own()

    def _also_own(self) -> None:
        self.owner.own.calibration = copy.deepcopy(self.calibration)
        self.owner.own.save()

    def rename(self, i: int, name: str) -> None:
        if self.locations[i].kept.get("origin") or name.strip().lower() == ORIGIN.lower():
            raise ValueError("The origin keeps its name.")
        super().rename(i, name)

    def remove(self, i: int) -> None:
        if self.locations[i].kept.get("origin"):
            raise ValueError("The origin cannot be deleted. Set origin at another place moves it there.")
        super().remove(i)


@dataclass
class Opened:
    """What was read from the folder of a mouse."""
    mouse: str
    user: str
    data: dict | None  # of the newest _rois.json file
    stage: dict  # of this setup
    iris: list = field(default_factory=list)  # lists of the program Iris, the newest first
    server: bool = True


@commands(name="mouse", but=("look", "before", "check", "not_moved", "here", "shown", "to_dict", "save"))
class MousePlaces:
    def __init__(self, engine, own: StageMap):
        self.e, cfg = engine, engine.cfg
        self.own = own  # of the setup: used without a mouse
        self.mouse = self.user = ""
        self.hold = ""  # why the positions cannot be used yet
        self.note = ""  # for the user, about the files
        self.at: Location | None = None  # whose image is the reference
        self._file: Path | None = None  # of this session, once something was saved
        self._came_from = ""
        self._data: dict = {}  # as it was read
        self._stage: dict = {}
        self._convert_first = False  # places of another setup, and this one is not calibrated: no position is known at all
        self._lock = threading.RLock()
        self.rig = re.sub(r"[^A-Za-z0-9-]+", "-", rig_name(cfg) or "setup")
        test = engine.simulated or is_simulated(cfg, "stage")
        if test:  # never beside real mice
            folder = resolve_path(cfg, cfg["test_mouse_folder"])
            server, local = folder / "server", folder / "this_computer"
        else:
            server = resolve_path(cfg, cfg["mouse_folder"]) if str(cfg["mouse_folder"]).strip() else None
            local = resolve_path(cfg, str(cfg["mouse_folder_local"]).strip() or "data/mice")
        # a relative path is a folder of pyRIS: a dummy until the one of the server is known. The files here are all there is: none is deleted
        self.dummy = not test and server is not None and not Path(str(cfg["mouse_folder"]).strip()).is_absolute()
        keep = float("inf") if self.dummy else cfg["mouse_folder_keep_days"]
        self.test, self.folders = test, MouseFolders(server, local, keep, engine._msg)
        if not test and (not self.dummy or server.is_dir()):
            self.folders.start()  # what could not be copied last time

    @property
    def map(self) -> StageMap:
        return self.e.map

    @property
    def origin(self) -> Location | None:
        return next((x for x in self.map.locations if x.kept.get("origin")), None) if self.mouse else None

    # ------------------------------------------------------------------ choosing a mouse. look and read can take seconds
    def look(self, text: str) -> Found:
        if self.test or self.dummy:
            self.folders.server.mkdir(parents=True, exist_ok=True)
            self.folders.start()
        return self.folders.look(text)

    def read(self, found: Found, user: str) -> Opened:
        """Everything that is known about the mouse, with its images copied to this computer in the background."""
        f, mouse, there = self.folders, found.mouse, True
        try:
            names = set.union(*f.names(user, mouse))
        except (OSError, RuntimeError):
            names, there = {p.name for p in f.folder(user, mouse).glob("*")}, False
        rel, files, data = f"{user}/{mouse}/{SUB}", sorted((n for n in names if n.endswith("_rois.json")), reverse=True), None
        for name in files:
            try:
                data = json.loads(f.fetch(f"{rel}/{name}", newest=True).read_text(encoding="utf-8"))
                data["file"] = name
                data["places"][0]["name"]  # noqa: B018 - it is what it should be
                break
            except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
                data = None
                self.e._msg(f"{name} of {mouse} cannot be read, the one before it is used: {error}", "ERROR")
        stage, name = {}, f"stage_{self.rig}.yaml"
        if name in names:
            try:
                stage = yaml.safe_load(f.fetch(f"{rel}/{name}", newest=True).read_text(encoding="utf-8")) or {}
            except (OSError, yaml.YAMLError) as error:
                self.e._msg(f"{name} of {mouse} cannot be read: {error}", "ERROR")
        iris = []
        if data is None and f.server is not None and there:
            iris = f._answer(lambda: irislist.lists(f.server / user / mouse))
        if data is not None:
            images = [n for p in data["places"] for stack in p.get("reference", {}).values() for n in stack]
            threading.Thread(target=self._fetch_all, args=([f"{rel}/{n}" for n in images],), name="images of the subject", daemon=True).start()
        return Opened(mouse, user, data, stage, iris, there)

    def _fetch_all(self, rels) -> None:
        for rel in rels:
            try:
                self.folders.fetch(rel)
            except (OSError, RuntimeError):
                return  # tried again when it is shown

    def _free(self) -> None:
        self.e._not_recording("The subject")
        self.e._not_finding()

    def use(self, opened: Opened, keep_places: bool = False) -> None:
        """keep_places: those that were saved without a mouse, or for this one, before it was chosen."""
        self._free()
        e = self.e
        with self._lock:
            self.leave()
            self.mouse, self.user = opened.mouse, opened.user
            self.folders.open = (self.user, self.mouse)
            e.session["subject_id"] = self.mouse
            if not self.own.calibration and opened.stage.get("calibration"):  # lost on this computer
                self.own.calibration = copy.deepcopy(opened.stage["calibration"])
                self.own.save()
            m = MouseMap(self, self.own.calibration)
            self._data, self._came_from, e.map = opened.data or {}, (opened.data or {}).get("file", ""), m
            if opened.data:
                self._stage = opened.stage
                self.note = "" if opened.server else "The server does not answer: these are the files of this computer"
                self._place_all()
            elif keep_places:
                for p in self.before(self.mouse):
                    self.own.locations.remove(p)
                    m.locations.append(Location(p.name, dict(p.at), p.saved, self.mouse, p.roi, p.record,
                                                {"rig": self.rig, **self._image_of(p)}))
                m.origin, m.kept_z, m.zero_z = dict(self.own.origin), self.own.kept_z, self.own.zero_z
                if m.origin:
                    m.locations.insert(0, Location(ORIGIN, dict(m.origin), time.strftime("%Y-%m-%d %H:%M"), self.mouse, None, {},
                                                   {"origin": True, "rig": self.rig}))
                self.own.save()
                self.save()
        self.e._msg(f"Subject {self.mouse} ({self.user}): {len(e.map.locations)} places")

    def _image_of(self, p: Location) -> dict:
        """The reference image that a place got before the mouse was chosen, now in the folder of the mouse."""
        try:
            found = load_rois(p.kept["file"]) if p.kept.get("file") else {"images": {}}
        except ValueError as error:
            self.e._msg(f"The reference image of {p.name} cannot be read: {error}", "WARN")
            return {}
        if not found["images"]:
            return {}
        return {"reference": self._write_images(p.name, time.strftime("%Y%m%d_%H%M%S"), found["images"]), "imaged_region": list(found["roi"]),
                "full_field": list(found["full"]), "px_per_um": self.own.calibration.get("px_per_um"), "turned": p.kept.get("turned", 0.0)}

    def leave(self) -> None:
        """No mouse: the places of the setup again."""
        self._free()
        self.mouse = self.user = self.hold = self.note = self._came_from = ""
        self._file, self.at, self._data, self._stage, self._convert_first = None, None, {}, {}, False
        self.folders.open = None
        self.e.session["subject_id"] = ""
        self.e.map = self.own

    def before(self, mouse: str) -> list[Location]:
        """Places of the setup that may be of this mouse: saved for it, or today without a mouse."""
        today = time.strftime("%Y-%m-%d")
        return [x for x in self.own.locations if x.mouse == mouse or (not x.mouse and x.saved[:10] == today)]

    # ------------------------------------------------------------------ from the file to positions of this controller
    def _place_all(self) -> None:
        d, m, stage = self._data, self.map, self._stage
        base = {a: float(v) for a, v in (stage.get("origin") or {}).items()} or \
            {a: v for a, v in self.e.position().items()} or dict.fromkeys(("x", "y", "z_fine"), 0.0)
        other = d.get("rig") != self.rig
        own = m.calibration.get("px_per_um")
        turn, wrong = np.eye(2), ""
        if other and d.get("px_per_um") and own:
            turn = between(d["px_per_um"], own)
        elif other:
            wrong = (f"Saved on {d.get('rig') or 'another setup'}, which was not calibrated: go to every place by eye" if own else
                     f"Saved on {d.get('rig') or 'another setup'}: first press Calibrate, to know how the image moves with this stage")
        m.locations = []
        for p in d["places"]:
            x, y = turn @ [float(p["x_um"]), float(p["y_um"])]
            at = {**base, "x": base.get("x", 0.0) + float(x), "y": base.get("y", 0.0) + float(y)}
            at["z_fine"] = base.get("z_fine", 0.0) + float(p["z_um"])
            if "rotation" in base:
                at["rotation"] = base["rotation"] + float(p.get("rotation_deg", 0.0))
            same = p.get("rig") == self.rig
            record = deeper(p.get("record") or {}, depth(base)) if same else {}  # power and gain are those of a setup
            kept = {k: v for k, v in p.items() if k not in ("name", "saved", "x_um", "y_um", "z_um", "rotation_deg", "record")}
            m.locations.append(Location(p["name"], {a: round(v, 3) for a, v in at.items()}, p.get("saved", ""), self.mouse,
                                        p.get("region") if same else None, record, kept))
        first = m.locations[0]
        m.origin = dict(first.at) if first.kept.get("origin") else {}
        by = depth(base)
        m.kept_z, m.zero_z = (None if stage.get(k) is None else float(stage[k]) + by for k in ("kept_z_um", "zero_z_um"))
        self.hold, self._convert_first = wrong or HOLD, bool(wrong and not own)

    def calibrated(self) -> None:
        """How the image moves with the stage belongs to the setup, whatever mouse is there."""
        self.own.calibration = copy.deepcopy(self.map.calibration)
        self.own.save()
        if self._convert_first and self.hold:
            self._place_all()  # now they can be converted
            shown = self.at
            self.at = next((x for x in self.map.locations if shown and x.name == shown.name), None)
            if self.at is not None and self.e.finder.file and self.e.finder.file.get("place") is shown:
                self.e.finder.file.update(place=self.at, stage={"position": dict(self.at.at), "mouse": self.mouse})

    # ------------------------------------------------------------------ the mouse is mounted
    def check(self) -> None:
        """Before the positions are used."""
        if self.mouse and self.hold:
            raise RuntimeError(f"The places of {self.mouse} are not known yet. {self.hold}.")

    def not_moved(self) -> None:
        """The mouse is mounted as when its places were saved last, for example after the program was restarted."""
        self._free()
        if self.hold and not self._stage.get("origin"):
            raise RuntimeError(f"The places of {self.mouse} were never used on this setup: find one of them first.")
        if self.hold and self.hold != HOLD:
            raise RuntimeError(f"{self.hold}.")
        self.hold = ""

    def found(self, place: Location, now: dict, angle: float | None) -> None:
        """This place is at `now`, and its image turned by this angle: all others move with it. None: not measured."""
        if self._convert_first:
            raise RuntimeError(f"{self.hold}.")
        with self._lock:
            m, before = self.map, dict(place.at)
            turn = 0.0 if angle is None else float(angle) - float(place.kept.get("turned", 0.0))
            a, dz = Anchor(before, dict(now), turn, ()), depth(now) - depth(before)
            by = float(now.get("rotation", 0.0)) - float(before.get("rotation", now.get("rotation", 0.0)))
            for p in m.locations:
                at = {**p.at, **a.present(p.at)}
                if "rotation" in now:
                    at["rotation"] = p.at.get("rotation", 0.0) + by if p is not place else now["rotation"]
                p.at = {k: round(float(v), 3) for k, v in at.items() if k in now}
                p.record = deeper(p.record, dz)
                p.kept["turned"] = round(float(p.kept.get("turned", 0.0)) + turn, 3)
            if self.origin is not None:
                m.origin = dict(self.origin.at)
            elif not self.mouse and m.origin:
                m.origin = {**m.origin, **{k: round(float(v), 3) for k, v in a.present(m.origin).items()}}
            m.kept_z, m.zero_z = (None if z is None else round(z + dz, 3) for z in (m.kept_z, m.zero_z))
            if self.hold and self.hold != HOLD:  # it is not known how that setup counts: only this place is right
                self.note = self.hold
            self.hold = ""
            m.save()

    # ------------------------------------------------------------------ saving a place
    def here(self) -> Location | None:
        """The saved place at which the stage is."""
        now = self.e.position()
        near = [(d, i) for i, p in enumerate(self.map.locations) for d in [self._away(p, now)] if d <= SAME_PLACE_UM]
        return self.map.locations[min(near)[1]] if near else None

    @staticmethod
    def _away(p: Location, now: dict) -> float:
        if abs(p.at.get("rotation", 0.0) - now.get("rotation", p.at.get("rotation", 0.0))) > 0.5:
            return np.inf
        return max(abs(p.at.get("x", 0.0) - now.get("x", 0.0)), abs(p.at.get("y", 0.0) - now.get("y", 0.0)), abs(depth(p.at) - depth(now)))

    def store(self, place: Location, images: dict | None) -> None:
        """These images belong to this place from now on. Does not write the list."""
        e, stamp = self.e, time.strftime("%Y%m%d_%H%M%S")
        scan, _ = e.plan()
        roi, full = (scan.shown, scan.full) if scan else ((0, 0, 0, 0), (0, 0))
        kept = {"rig": self.rig, "turned": 0.0}
        if images:
            m = e.finder.px_per_um
            kept.update(reference=self._write_images(place.name, stamp, images), imaged_region=list(roi), full_field=list(full),
                        px_per_um=None if m is None else m.tolist())
        elif place.kept.get("reference"):
            del kept["turned"], kept["rig"]  # those of the image that stays
        place.kept = {**place.kept, **kept}
        self.at = place

    def _write_images(self, name: str, stamp: str, images: dict) -> dict:
        folder = self.folders.folder(self.user, self.mouse) / "images"
        folder.mkdir(parents=True, exist_ok=True)
        base, n, refs = f"{stamp}_{self.rig}_{re.sub(r'[^A-Za-z0-9-]+', '-', name)}", 1, {}
        while any(folder.glob(f"{base}{f'_{n}' if n > 1 else ''}_ch*")) or any(folder.glob(f"{base}{f'_{n}' if n > 1 else ''}_layer*")):
            n += 1
        base += f"_{n}" if n > 1 else ""
        for suffix, stack in images.items():
            refs[suffix] = []
            for k, image in enumerate(stack):
                p = folder / (f"{base}_{suffix}" + (f"_layer{k + 1}" if len(stack) > 1 else "") + ".png")
                write_png16(p, np.clip(image, 0, None).astype(np.uint16))
                refs[suffix].append(f"images/{p.name}")
        return refs

    def set_origin(self, images: dict | None = None) -> None:
        """At the present place, with its image. The other places stay where they are."""
        self.check()
        self._free()
        at = {a: round(float(v), 3) for a, v in self.e.position().items()}
        if not at:
            raise RuntimeError("The stage gives no position.")
        check_place(images, at)
        with self._lock:
            m, o = self.map, self.origin
            if o is None:
                o = Location(ORIGIN, at, mouse=self.mouse, kept={"origin": True})
                m.locations.insert(0, o)
            else:
                o.kept = {"origin": True}
            o.at, o.saved, o.record = at, time.strftime("%Y-%m-%d %H:%M"), {}
            m.origin = dict(at)
            self.store(o, images)
            self.save()

    def start_again(self, images: dict | None = None) -> None:
        """A new origin while the old places are not found: they are not known from there, so the list begins anew. The file with the
        old ones stays."""
        self._free()
        check_place(images, self.e.position())
        with self._lock:
            self._file, self.hold, self.note, self.map.locations = None, "", "", []
            self.map.kept_z = self.map.zero_z = None
            self.set_origin(images)

    def origin_as_before(self) -> None:
        """The stage is at the old origin: all places move with it."""
        if self.origin is None:
            raise RuntimeError("This subject has no origin yet.")
        self._free()
        self.found(self.origin, self.e.position(), None)

    def recorded(self, position: dict, first_stack_id) -> None:
        """The first stack ID recorded at a place is its site ID."""
        if not self.mouse or self.hold or not position:
            return
        with self._lock:
            near = [p for p in self.map.locations if self._away(p, position) <= SAME_PLACE_UM and not p.kept.get("site_id")]
            for p in near:
                p.kept["site_id"] = first_stack_id
            if near:
                self.save()

    # ------------------------------------------------------------------ the image of a place, as if the file of a recording had been loaded
    def shown(self, place: Location) -> dict:
        """The reference images of a place, like rois.load_rois gives them. Those of another setup in pixels of this one."""
        k = place.kept
        full = (self.e.sensor.width, self.e.sensor.height)
        images = {}
        for suffix, names in (k.get("reference") or {}).items():
            try:
                images[suffix] = [read_png16(self.folders.fetch(f"{self.user}/{self.mouse}/{SUB}/{n}")) for n in names]
            except (OSError, ValueError, RuntimeError) as error:
                self.e._msg(f"The reference image of {place.name} cannot be read: {error}", "WARN")
        out = {"roi": tuple(k.get("imaged_region") or (0, 0, *full)),
               "full": tuple(k.get("full_field") or full), "saved": place.saved, "images": images, "place": place,
               "stage": {"position": dict(place.at), "mouse": self.mouse}}
        own = self.map.calibration.get("px_per_um")
        if k.get("rig") != self.rig and k.get("px_per_um") and own:
            factor = np.array(pixel_um(k["px_per_um"])) / pixel_um(own)
            return rescaled(out, factor, full)
        if k.get("rig") and k["rig"] != self.rig and not k.get("px_per_um"):
            out["not_comparable"] = (f"{place.name} was saved on {k['rig']} before that was calibrated, so the size of its pixels is not known. "
                                     "Find it by eye, then press Here it is")
        if out["full"] != full:
            raise ValueError(f"{place.name} was saved with a field of {out['full'][0]} x {out['full'][1]} pixels, this setup has "
                             f"{full[0]} x {full[1]}" + ("" if own else ": first press Calibrate") + ".")
        return out

    # ------------------------------------------------------------------ files
    def to_dict(self) -> dict:
        m = self.map
        base = m.origin or (m.locations[0].at if m.locations else {})
        places = []
        for p in m.locations:
            d = {"name": p.name, "x_um": round(p.at.get("x", 0.0) - base.get("x", 0.0), 3),
                 "y_um": round(p.at.get("y", 0.0) - base.get("y", 0.0), 3), "z_um": round(depth(p.at) - depth(base), 3),
                 "rotation_deg": round(p.at.get("rotation", 0.0) - base.get("rotation", 0.0), 3), "saved": p.saved, "region": p.roi,
                 **{k: v for k, v in p.kept.items() if v is not None}, "record": deeper(p.record, -depth(base))}
            places.append(d)
        return {"mouse": self.mouse, "user": self.user, "rig": self.rig, "saved": time.strftime("%Y-%m-%d %H:%M:%S"),
                "simulated": self.test, "before": self._came_from,
                "positions": "µm from the first place, as the stage of this rig counts; z = fine + coarse, larger is deeper",
                "px_per_um": m.calibration.get("px_per_um"), "places": places}

    def save(self) -> None:
        with self._lock:
            if not self.mouse:
                return
            folder, m = self.folders.folder(self.user, self.mouse), self.map
            folder.mkdir(parents=True, exist_ok=True)
            base = m.origin or (m.locations[0].at if m.locations else {})
            if m.locations and not self.hold:  # what is held back is still as it was read
                if self._file is None:
                    self._file = folder / self._next_name(folder)
                write_text(self._file, json.dumps(self.to_dict(), indent=1))
                stage = {"rig": self.rig, "mouse": self.mouse, "saved": time.strftime("%Y-%m-%d %H:%M:%S"), "rois_file": self._file.name,
                         "origin": {a: float(v) for a, v in base.items()},  # where the controller had the first place
                         "kept_z_um": None if m.kept_z is None else round(m.kept_z - depth(base), 3),
                         "zero_z_um": None if m.zero_z is None else round(m.zero_z - depth(base), 3), "calibration": copy.deepcopy(m.calibration)}
                write_text(folder / f"stage_{self.rig}.yaml", yaml.safe_dump(stage, sort_keys=False, allow_unicode=True))
                self._stage = stage
            self.folders.changed()

    def _next_name(self, folder: Path) -> str:
        """Newer than that of the file it follows, whatever the clocks of the setups say."""
        when = datetime.datetime.now().replace(microsecond=0)
        try:
            when = max(when, datetime.datetime.strptime(self._came_from[:15], "%Y%m%d_%H%M%S") + datetime.timedelta(seconds=1))
        except ValueError:
            pass  # there was none
        while (folder / f"{when:%Y%m%d_%H%M%S}_{self.rig}_rois.json").exists():
            when += datetime.timedelta(seconds=1)
        return f"{when:%Y%m%d_%H%M%S}_{self.rig}_rois.json"

    def look_for_newer(self) -> None:
        """Was the mouse changed on another setup meanwhile? Takes a while: not in the thread of the window."""
        mouse, last = (self.user, self.mouse), self._file.name if self._file else self._came_from
        if not self.mouse or self.folders.server is None:
            return
        try:
            there, _ = self.folders.names(*mouse)
        except (OSError, RuntimeError):
            return
        newer = [n for n in there if n.endswith("_rois.json") and n[:15] > last[:15]]
        with self._lock:
            if newer and mouse == (self.user, self.mouse) and max(newer) > (self._file.name if self._file else self._came_from):
                self.note = f"Changed on another setup meanwhile ({max(newer)}): press Enter in the subject field to read it"
                self._came_from, self._file = max(newer), None  # what is saved here from now on is a new file; both stay

    # ------------------------------------------------------------------ Iris
    def read_iris(self, path) -> list:
        """A list of the program Iris and its images. Takes a while. Its files are only read."""
        signs = dict(self.e.cfg["iris"])
        return self.folders._answer(lambda: irislist.read(path, signs))

    def take_iris(self, rows, name: str) -> None:
        """These rows become the places of this mouse."""
        self._free()
        if self.map.locations:
            raise RuntimeError("This subject has places already.")
        with self._lock:
            now = self.e.position()
            for r in rows:
                images = {} if r.image is None or r.image.shape != (self.e.sensor.height, self.e.sensor.width) else \
                    {self.e.channels[0]: [r.image[int(self.e.cfg["scan"]["flyback_lines"]):]]}
                at = {**now, "x": now.get("x", 0.0) + r.x, "y": now.get("y", 0.0) + r.y, "z_fine": now.get("z_fine", 0.0) + r.z}
                kept = {"rig": self.rig, "turned": 0.0, "from_iris": name, "note": r.note}
                if r.number == 0:
                    kept["origin"] = True
                if images:
                    w, h, skip = self.e.sensor.width, self.e.sensor.height, int(self.e.cfg["scan"]["flyback_lines"])
                    kept.update(reference=self._write_images(f"iris-{r.number}", time.strftime("%Y%m%d_%H%M%S"), images),
                                imaged_region=[0, skip, w, h - skip], full_field=[w, h])
                self.map.locations.append(Location(ORIGIN if r.number == 0 else r.name, at, r.saved, self.mouse, None, {}, kept))
            self.map.origin = dict(self.map.locations[0].at)
            self._stage = {}
            self.save()
            self.hold, self._convert_first = HOLD, False

    # ------------------------------------------------------------------ end
    def close(self) -> str:
        n = self.folders.close()
        return "Files on the server" if not n else f"{n} files are still only on this computer; they are copied at the next start"


def between(theirs, own) -> np.ndarray:
    """Turns a way of another stage (x, y in µm) into the one of this stage that moves the image by the same µm."""
    a, b = np.array(theirs, float), np.array(own, float)
    return np.linalg.inv(np.diag(pixel_um(b)) @ b) @ np.diag(pixel_um(a)) @ a


def rescaled(found: dict, factor, full) -> dict:
    """Images of another setup in pixels of this one: the middles of both fields are the same point."""
    fx, fy = (float(v) for v in factor)
    c0, c1 = (np.array(found["full"], float) - 1) / 2, (np.array(full, float) - 1) / 2

    def to(x, y):
        return c1[0] + (x - c0[0]) * fx, c1[1] + (y - c0[1]) * fy
    x, y, w, h = found["roi"]
    (left, top), (right, bottom) = to(x, y), to(x + w - 1, y + h - 1)
    left, top = max(0, int(np.ceil(left))), max(0, int(np.ceil(top)))
    right, bottom = min(full[0] - 1, int(np.floor(right))), min(full[1] - 1, int(np.floor(bottom)))
    xs = c0[0] + (np.arange(left, right + 1) - c1[0]) / fx - x
    ys = c0[1] + (np.arange(top, bottom + 1) - c1[1]) / fy - y

    def sampled(image):
        a = np.stack([np.interp(xs, np.arange(w), line) for line in image.astype(float)])
        k = np.clip(np.floor(ys).astype(int), 0, h - 2)
        f = (ys - k)[:, None]
        return np.round(a[k] * (1 - f) + a[k + 1] * f).astype(np.uint16)
    images = {s: [sampled(i) for i in stack] for s, stack in found["images"].items()}
    return {**found, "images": images, "roi": (left, top, right - left + 1, bottom - top + 1), "full": tuple(full)}
