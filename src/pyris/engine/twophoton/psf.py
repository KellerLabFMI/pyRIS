"""Measures the point spread function (PSF) of the microscope with fluorescent beads, and keeps all measurements with a log.

  show        live view of a small field (psf.zoom), because beads need smaller pixels than the full field has
  measure     size of a pixel (the stage moves a little in x and y), then a stack in fine z, then beads.py; the stage returns

Everything is stored at once, in a folder of its own for each measurement (<psf.folder>/<date>_<time>):

  psf.json            all numbers: widths, beads, laser, objective, zoom, depths
  psf_measured.tif    average of the beads: x, y, z; its sum is 1. The size of the beads is still in it
  psf_fitted.tif      the Gaussian that was fitted, without the size of the beads and without noise
                      both also as .bin with an .ini, one frame for each depth, times pyris.scale
  stack_<channel>.tif the mean images of every depth, to evaluate them in another way

psf_log.csv in <psf.folder> has one line for each measurement. It is written anew from the psf.json files each time.
"""

from __future__ import annotations

import csv
import json
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import tifffile

from ... import drivers
from ..config import REPO_ROOT, resolve_path, rig_name
from ..files import check_disks
from ..journal import commands
from ..savefile import replace as replace_file, write_text
from . import beads
from .binfile import BinWriter, write_ini
from .register import Picture
from .scan import zoomed_plan
from .settings import TWOPHOTON, pmt_name
from .stagejob import Cancelled, StageJob, pixel_um

MAX_DEPTHS = 201
SAME_NM = 20.0  # the PSF gets wider with the wavelength: a measurement at another one is named, but not preferred
LOG = ("id", "measured", "usable", "fwhm_x_um", "fwhm_y_um", "fwhm_z_um", "beads", "bead_um", "bead_name", "objective", "wavelength_nm",
       "power_percent", "power_mw", "channel", "zoom", "um_per_px_x", "um_per_px_y", "um_per_px_from", "z_step_um", "experimenter", "note", "why_not")


def write_stack(path, stack: np.ndarray, um_zyx) -> None:
    """[z, y, x] as a TIFF that ImageJ opens with its size in µm."""
    dz, dy, dx = um_zyx
    tifffile.imwrite(path, stack.astype(np.float32), imagej=True, resolution=(1 / dx, 1 / dy),
                     metadata={"axes": "ZYX", "spacing": float(dz), "unit": "um"})


def write_bin(path, stack: np.ndarray, um_zyx) -> None:
    """The same as a .bin with its .ini, as the recordings are: one frame for each depth. A .bin has whole numbers only, so the
    values are multiplied: divided by pyris.scale they are those of the TIFF again, to 0.002 % of the highest."""
    scale = 32000 / float(np.abs(stack).max())
    out = BinWriter(path, stack.shape[1:])
    try:
        for a in stack:
            out.write(np.rint(a * scale).astype(np.int16))
    finally:
        out.close()
    dz, dy, dx = um_zyx
    write_ini(Path(path).with_suffix(".ini"), {"name": Path(path).stem, "piezo.nbrlayers": 1, "pyris.scale": float(scale), "pyris.depths": len(stack),
              "pyris.z_step_um": float(dz), "pyris.um_per_px_y": float(dy), "pyris.um_per_px_x": float(dx)})


@commands(name="psf.log", but=("read", "new_folder", "last", "for_recording"))
class PsfLog:
    """All stored measurements of one setup, the newest first."""

    def __init__(self, folder: Path, rig: str = ""):
        self.folder, self.rig, self.unreadable = Path(folder), rig, []
        self.entries: list[dict] = []
        self.read()

    def read(self) -> None:
        self.entries, self.unreadable = [], []
        for p in self.folder.glob("*/psf.json"):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                datetime.fromisoformat(d["measured"])
                if d["rig"] == self.rig:
                    self.entries.append({**d, "id": p.parent.name})
            except (OSError, ValueError, KeyError, TypeError):
                self.unreadable.append(p.parent.name)
        self.entries.sort(key=lambda d: d["measured"], reverse=True)

    def new_folder(self) -> Path:
        name = time.strftime("%Y%m%d_%H%M%S")
        for n in range(100):
            path = self.folder / (name + (f"_{n}" if n else ""))
            try:
                path.mkdir(parents=True)
                return path
            except FileExistsError:
                continue
        raise RuntimeError(f"no new folder in {self.folder}")

    def save(self, entry: dict) -> None:
        write_text(self.folder / entry["id"] / "psf.json", json.dumps(entry, indent=2, default=float))
        self.read()
        self._write_csv()

    def set_usable(self, name: str, usable: bool, why: str = "") -> None:
        """A measurement that went wrong stays in the log, but recordings do not name it."""
        entry = next(d for d in self.entries if d["id"] == name)
        if usable and not entry["fwhm_um"]:
            raise ValueError("No bead was measured there.")
        self.save({**entry, "usable": usable, "why_not": "" if usable else why})

    def _write_csv(self) -> None:
        new = self.folder / "psf_log.tmp"
        with open(new, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, LOG, extrasaction="ignore")
            w.writeheader()
            for d in reversed(self.entries):
                size = dict(zip(("fwhm_x_um", "fwhm_y_um", "fwhm_z_um"), (round(v, 3) for v in d["fwhm_um"] or ())))
                w.writerow({**d, **size, "beads": len(d["beads"]), "um_per_px_x": d["um_per_px"][0], "um_per_px_y": d["um_per_px"][1]})
        replace_file(new, self.folder / "psf_log.csv")  # fails while Excel has it open

    def last(self, nm: float | None = None) -> dict | None:
        """The newest one that can be used; with nm the newest one at about this wavelength, if there is one."""
        usable = [d for d in self.entries if d["usable"]]
        same = [d for d in usable if nm and d["wavelength_nm"] and abs(d["wavelength_nm"] - nm) <= SAME_NM]
        return next(iter(same or usable), None)

    def for_recording(self, nm: float | None) -> dict | None:
        """What a recording says about it in its _acq.json."""
        d = self.last(nm)
        if d is None:
            return None
        days = (datetime.now() - datetime.fromisoformat(d["measured"])).total_seconds() / 86400
        return {"id": d["id"], "folder": str((self.folder / d["id"]).resolve()), "measured": d["measured"], "days_before": round(days, 1),
                "fwhm_um": d["fwhm_um"], "wavelength_nm": d["wavelength_nm"], "objective": d["objective"], "bead_um": d["bead_um"],
                "simulated": d["simulated"]}


def log_for(engine, rec) -> PsfLog | None:
    """The measurements that can be of a recording: those of the setup that is open, or in a program without a PSF page those on this computer of the setup that the recording
    names. If it names none: of the only setup that has some here."""
    own = getattr(getattr(engine, "psf", None), "log", None)
    if own is not None:
        return own
    folder = REPO_ROOT / str(TWOPHOTON["psf"]["folder"])
    rigs = set()
    for p in folder.glob("*/psf.json"):
        try:
            rigs.add(str(json.loads(p.read_text(encoding="utf-8"))["rig"]))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    rig = str(rec.meta.get("setup") or "") or (rigs.pop() if len(rigs) == 1 else "")
    return PsfLog(folder, rig) if rig else None


def offered(log: PsfLog | None, rec) -> list[dict]:
    """The measurements for the images of a recording (playback.Recording), the best first: the one that it names, then those of this setup that can be used, at about
    its wavelength before others, and of these the newest one before the recording first."""
    own, started = rec.meta.get("psf") or None, rec.meta.get("started")
    usable = [d for d in log.entries if d["usable"] and d["fwhm_um"] and (not own or d["id"] != own.get("id"))] if log is not None else []
    if usable:
        at = str(started or datetime.fromtimestamp(rec.movies[0].path.stat().st_mtime))
        usable.sort(key=lambda d: d["measured"] > at)  # those after the recording at the end
        nm = recorded_nm(rec)
        usable.sort(key=lambda d: bool(nm and d["wavelength_nm"]) and abs(d["wavelength_nm"] - nm) > SAME_NM)
    return ([own] if own and own.get("fwhm_um") else []) + usable


def recorded_nm(rec) -> float | None:
    """Wavelength of the imaging laser in a recording, if its files say it."""
    return ((rec.meta.get("at_start") or {}).get("imaging_laser") or {}).get("wavelength_nm")


def remarks(d: dict, rec) -> list[str]:
    """What to know when a measurement is used for a recording."""
    nm, out = recorded_nm(rec), []
    if nm and d["wavelength_nm"] and abs(nm - d["wavelength_nm"]) > SAME_NM:
        out.append(f"The PSF was measured at {d['wavelength_nm']:.0f} nm, this was recorded at {nm:.0f} nm.")
    if d.get("simulated"):
        out.append("This PSF was measured with simulated devices.")
    return out


@commands(name="psf", but=("depths", "pixel_size", "problems", "warnings"))
class PsfMeasurement(StageJob):
    TITLE = "Measuring the PSF"

    def __init__(self, engine):
        super().__init__(engine)
        self._log = None
        self.progress = (0, 0)  # depths
        self.result: dict | None = None  # entry of the log
        self.images: dict | None = None  # of the result: {"measured", "fitted", "grid_um", "projection"}
        self._pixels = None  # (zoom, turn, [x, y] µm): measured at this zoom

    @property
    def log(self) -> PsfLog:
        """In the folder that is set now. Measurements with simulated devices are kept apart."""
        cfg = self.e.cfg
        folder = resolve_path(cfg, cfg["psf"]["folder"])
        folder = folder / "simulated" if self.e.simulated else folder
        if self._log is None or self._log.folder != folder:
            self._log = PsfLog(folder, rig_name(cfg))
            for name in self._log.unreadable:
                self.e._msg(f"The PSF measurement {name} cannot be read", "WARN")
        return self._log

    # ------------------------------------------------------------------ settings
    @property
    def shown(self) -> bool:
        """The small field is on screen."""
        job = self.e.job
        return job is not None and job["scan"].zoom != 1

    def depths(self) -> np.ndarray:
        s = self.e.cfg["psf"]
        n = int(round(float(s["range_um"]) / float(s["step_um"])))
        return np.arange(-n, n + 1) * float(s["step_um"])

    def pixel_size(self) -> tuple[list[float], str]:
        """([x, y] in µm at this zoom, where that comes from)."""
        e, zoom = self.e, float(self.e.cfg["psf"]["zoom"])
        if self._pixels and self._pixels[0] == zoom and abs(self._pixels[1] - e.position().get("rotation", 0.0)) <= 0.5:
            return self._pixels[2], "measured at this zoom"
        full = e.finder.um_per_px()
        return ([round(v / zoom, 5) for v in full or e.cfg["scan"]["um_per_px"]],
                "calculated from the full field" if full else "calculated from the settings")

    def problems(self) -> list[str]:
        """Why it cannot be measured with these settings."""
        s, out = self.e.cfg["psf"], []
        if not s["bead_um"] or float(s["bead_um"]) <= 0:
            out.append("Enter the diameter of the beads.")
        if not 7 <= len(self.depths()) <= MAX_DEPTHS:
            out.append(f"{len(self.depths())} depths: 7 to {MAX_DEPTHS} are possible. Change range or step.")
        return out

    def warnings(self) -> list[str]:
        s, out = self.e.cfg["psf"], []
        (x, y), _ = self.pixel_size()
        if max(x, y) > 0.2:
            out.append(f"A pixel is {x:.2f} x {y:.2f} µm: zoom in more, or the width in x and y is not exact.")
        if s["bead_um"] and float(s["bead_um"]) > 0.5:
            out.append("Beads of 0.1 to 0.2 µm are better: the larger the bead, the less its image depends on the PSF.")
        return out

    # ------------------------------------------------------------------ live view and measurement
    def show(self) -> None:
        """Live view of the small field."""
        e = self.e
        e._require_idle()
        e._not_calibrating()
        e._need("scanner", "digitizer")
        e._start_live(zoomed_plan(e.cfg, float(e.cfg["psf"]["zoom"])))

    def measure(self, note: str = "") -> None:
        """In live view of the small field, with the beads in focus."""
        self._possible()
        wrong = self.problems()
        if wrong:
            raise ValueError(" ".join(wrong))
        e, s = self.e, self.e.cfg["psf"]
        at, zs = e.position(), self.depths()
        if "z_fine" not in at:
            raise RuntimeError("The stage has no fine z axis.")
        if s["measure_pixels"] and not {"x", "y"} <= set(at):
            raise RuntimeError("The stage has no x and y axis: switch off the measurement of the pixel size.")
        for z in (zs[0], zs[-1]):
            e.links["stage"].driver.check({"z_fine": at["z_fine"] + z})
        if e.state == "live" and (not self.shown or e.job["scan"].zoom != float(s["zoom"])):
            raise RuntimeError("Live view shows another field: press Show beads first.")
        scan = zoomed_plan(e.cfg, float(s["zoom"]))
        problem = check_disks([(self.log.folder, 4 * len(zs) * scan.channels * scan.shape[0] * scan.shape[1])], 1.0)
        if problem:
            raise RuntimeError(problem)
        if e.state == "idle":
            self.show()
        self.result = self.images = None
        self.progress = (0, len(zs))
        self._start("Measuring the PSF", self._measure, dict(s), zs, note)

    def _measure(self, s: dict, zs, note: str) -> None:
        e, scan = self.e, self._job["scan"]
        now, home = e._settings_now(), e.position()
        if s["measure_pixels"]:
            self.busy = "Measuring the size of a pixel"
            self._measure_pixels(s, scan)
        (ux, uy), source = self.pixel_size()
        at, planes = [], []
        try:
            for i, z in enumerate(zs):
                self.busy = f"Measuring the PSF, depth {i + 1} of {len(zs)}"
                self.progress = (i, len(zs))
                at.append(self._to({"z_fine": home["z_fine"] + z}, from_side=i == 0)["z_fine"])
                planes.append(self._grab_halves(max(2, int(s["average"]))).mean(0)[:, scan.flyback_lines:])
        finally:
            if not self._cancelled():
                self._to({"z_fine": home["z_fine"]})
        self.progress = (len(zs), len(zs))
        steps, step = np.diff(at), float(s["step_um"])
        if (steps < 0.3 * step).any() or (steps > 2 * step).any():
            raise RuntimeError(f"the stage did not make even steps of {step:g} µm: they were {steps.min():.2f} to {steps.max():.2f} µm. "
                               "Choose a larger step.")
        self.busy = "Finding the beads"
        stack = np.stack(planes, 1)  # channel, depth, line, pixel
        channel = min(int(s["channel"]), len(stack) - 1)
        found = beads.find(stack[channel], at, (uy, ux), float(s["bead_um"]), float(s["middle"]), cancelled=self._cancelled)
        if self._cancelled():
            raise Cancelled
        self._store(s, note, now, stack, channel, np.array(at) + float(home.get("z_coarse", 0.0)), found, (ux, uy), source)

    def _measure_pixels(self, s, scan) -> None:
        """Around the middle of the lines, where the beads are measured: a resonant scanner is slower near the ends."""
        full = self.e.finder.um_per_px() or self.e.cfg["scan"]["um_per_px"]
        by = tuple(0.08 * n * float(u) / scan.zoom for n, u in zip(scan.full, full))
        wide = scan.roi[2]
        cut = int(wide * (1 - float(s["middle"])) / 2)

        def part(p):
            return Picture(p.images[:, :, cut:wide - cut], p.x0 + cut, p.y0)
        turn = self.e.position().get("rotation", 0.0)
        m = self._px_per_um(by, max(2, int(s["average"])), part)
        self._pixels = (scan.zoom, turn, pixel_um(m))

    def _store(self, s, note, now, stack, channel, z, found, um, source) -> None:
        e, folder = self.e, self.log.new_folder()
        step = float(np.diff(z).mean())
        files = {}
        for k, suffix in enumerate(e.channels):
            files[f"stack_{suffix}"] = f"stack_{suffix}.tif"
            write_stack(folder / files[f"stack_{suffix}"], stack[k], (step, um[1], um[0]))
        if found.psf is not None:
            for name, a in (("psf_measured", found.psf), ("psf_fitted", found.fitted)):
                files[name] = f"{name}.tif"
                write_stack(folder / files[name], a, found.grid_um)
                files[f"{name}_bin"] = f"{name}.bin"
                write_bin(folder / files[f"{name}_bin"], a, found.grid_um)
        laser, power, gains = now["imaging_laser"], now["power"], now["detector"].get("gain") or []
        entry = {
            "id": folder.name, "measured": time.strftime("%Y-%m-%d %H:%M:%S"), "rig": rig_name(e.cfg),
            "simulated": [k for k in e.kinds if drivers.is_simulated(e.cfg, k)],
            "usable": bool(found.beads), "why_not": "" if found.beads else "no single bead was found",
            "fwhm_um": [round(v, 4) for v in found.fwhm] if found.fwhm else None,  # x, y, z
            "spread_um": [round(v, 4) for v in found.spread] if found.spread else None,
            "bead_um": float(s["bead_um"]), "bead_name": s["bead_name"], "objective": s["objective"], "note": note,
            "experimenter": e.session.get("experimenter", ""), "wavelength_nm": laser.get("wavelength_nm"),
            "power_percent": power.get("percent"), "power_mw": now["power_mw"], "channel": e.channels[channel],
            "gain_percent": gains[channel] if channel < len(gains) else None, "zoom": self._job["scan"].zoom,
            "um_per_px": list(um), "um_per_px_from": source, "psf_grid_um": found.grid_um, "z_step_um": round(step, 4),
            "z_um": [round(float(v), 3) for v in z], "average": int(s["average"]), "line_offset": e.cfg["acquisition"]["line_offset"],
            "resonance_hz": e.cfg["scan"]["resonance_hz"], "stage": now["stage"]["position"],
            "beads": [{"z_um": b.at[0], "line": b.at[1], "pixel": b.at[2], "fwhm_um": b.fwhm, "peak": b.peak, "background": b.background,
                       "explained": b.explained} for b in found.beads],
            "left_out": found.left_out, "files": files}
        self.images = {"measured": found.psf, "fitted": found.fitted, "grid_um": found.grid_um, "projection": stack[channel].max(0)}
        self.result = entry
        try:
            self.log.save(entry)
        except OSError as error:
            if not any(d["id"] == entry["id"] for d in self.log.entries):
                raise RuntimeError(f"the measurement could not be stored in {folder}: {error}") from None
            e._msg(f"psf_log.csv could not be written (is it open in another program?): {error}", "WARN")
        if found.beads:
            e._msg(f"PSF measured with {len(found.beads)} beads ({pmt_name(e.cfg, channel)}): " + " x ".join(f"{v:.2f}" for v in found.fwhm)
                   + f" µm (x, y, z), stored in {folder}")
        else:
            why = ", ".join(f"{n} {w}" for w, n in found.left_out.items()) or "nothing bright in the image"
            e._msg(f"No single bead was found ({why}). The images are stored in {folder}", "WARN")

    def load(self, name: str) -> dict:
        """The images of a stored measurement."""
        d = next(x for x in self.log.entries if x["id"] == name)
        out = {k: tifffile.imread(self.log.folder / name / d["files"][f"psf_{k}"]) if f"psf_{k}" in d["files"] else None
               for k in ("measured", "fitted")}
        return {**out, "grid_um": d["psf_grid_um"], "projection": None}
