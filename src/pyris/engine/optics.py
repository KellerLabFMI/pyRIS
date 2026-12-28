"""Spectra and filters: does a microscope set-up suit the fluorophores and opsin being used?

Model (all curves on a 1 nm grid, 300-1800 nm: lasers for two photons are beyond 900 nm, those for three at 1300 and 1700 nm):
  LED            Gaussian (centre, FWHM) from config `leds`
  filter         band-pass, long-pass, short-pass or multi-band: transmission `t_max` in the
                 bands with soft edges (`edge_nm` wide), `od` blocking outside; or measured
                 transmission imported from a CSV
  dichroic       long-pass edge: transmits above the edge, reflects below (or measured)
  fluorophore    excitation and emission spectra (approximate built-in ones, or measured
                 spectra imported from a CSV, for example exported from FPbase)
  opsin          activation spectrum

Light paths of one microscope:
  excitation of LED j  = LED_j x excitation filter_j x main dichroic (reflect)
  camera c detection   = main dichroic (transmit) x [camera splitter (transmit or reflect)]
                         x emission filter_c
  laser                = a line at laser.wavelength_nm

For each channel (camera + LED + fluorophore) the report gives:
  excitation   how well the delivered LED light matches the fluorophore's excitation
               (1 = all light at the excitation peak)
  collection   fraction of the emitted light that reaches the camera
  crosstalk    signal from every other fluorophore in this channel, relative to the
               channel's own signal (equal brightness and expression assumed)
  bleed-through of the excitation light and of the opto laser into the camera (as OD)
  opsin        activation of the opsin by the imaging light (should be low) and by the laser
               (should be high)

Two-photon setups have a light path of their own (twophoton/optics.py) and use the spectra, filters and files of this module.

The built-in spectra are approximations from published peak wavelengths and shapes; they are
good for choosing filters, not for quantitative unmixing. Import measured spectra for that.
No Qt here (engine rule).
"""

from __future__ import annotations

import copy
import csv
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml

from .config import has_opto
from .savefile import write_text

WL = np.arange(300.0, 1801.0, 1.0)

# ---------------------------------------------------------------------------- built-in spectra
# name: (kind, excitation peak, (ex sigma blue side, red side), emission peak, (em sigma blue, red),
#        extra excitation peaks [(nm, relative height, sigma)], note)
_LIB = {
    # green
    "EGFP": ("fluorophore", 488, (28, 12), 507, (10, 28), [(400, 0.08, 20)], "Patterson 2001"),
    "GCaMP6s / 6f (Ca-bound)": ("fluorophore", 497, (30, 12), 515, (10, 28), [(400, 0.15, 18)], "Chen 2013"),
    "jGCaMP7 / 8": ("fluorophore", 497, (30, 12), 515, (10, 28), [(400, 0.15, 18)], "Dana 2019, Zhang 2023"),
    "GCaMP isosbestic (405 nm)": ("fluorophore", 410, (20, 25), 515, (10, 28), [], "Ca-independent excitation"),
    "iGluSnFR": ("fluorophore", 493, (30, 12), 516, (10, 28), [], "Marvin 2013"),
    "GRAB-DA / GRAB-NE (GFP based)": ("fluorophore", 495, (30, 12), 515, (10, 28), [], "Sun 2018"),
    "Flavoprotein autofluorescence": ("fluorophore", 450, (35, 30), 530, (25, 45), [], "broad, weak"),
    "YFP / Venus": ("fluorophore", 515, (28, 12), 528, (10, 28), [], ""),
    # red
    "jRGECO1a": ("fluorophore", 562, (35, 14), 589, (12, 35), [(450, 0.12, 25)], "Dana 2016"),
    "jRCaMP1b": ("fluorophore", 570, (35, 14), 600, (12, 35), [], "Dana 2016"),
    "tdTomato": ("fluorophore", 554, (30, 14), 581, (12, 35), [(520, 0.6, 12)], "Shaner 2004"),
    "mCherry": ("fluorophore", 587, (35, 14), 610, (14, 40), [], "Shaner 2004"),
    "mScarlet": ("fluorophore", 569, (30, 14), 594, (12, 35), [], "Bindels 2017"),
    "jRGECO / R-CaMP isosbestic": ("fluorophore", 520, (30, 25), 590, (12, 35), [], ""),
    # opsins (activation spectra)
    "ChR2 (H134R)": ("opsin", 470, (40, 35), None, None, [], "Nagel 2003; activates 400-520 nm"),
    "Chronos": ("opsin", 500, (45, 35), None, None, [], "Klapoetke 2014"),
    "CoChR": ("opsin", 480, (45, 40), None, None, [], "Klapoetke 2014"),
    "ChrimsonR": ("opsin", 590, (55, 35), None, None, [(470, 0.3, 40)], "Klapoetke 2014; blue shoulder"),
    "ChRmine": ("opsin", 520, (50, 50), None, None, [], "Marshel 2019; broad"),
    "ReaChR": ("opsin", 590, (55, 35), None, None, [], "Lin 2013"),
    "GtACR1": ("opsin", 515, (45, 35), None, None, [], "Govorunova 2015 (inhibitory)"),
    "GtACR2 / stGtACR2": ("opsin", 470, (40, 30), None, None, [], "Govorunova 2015 (inhibitory)"),
    "eNpHR3.0": ("opsin", 590, (45, 30), None, None, [], "Gradinaru 2010 (inhibitory)"),
    "ArchT / eArch3.0": ("opsin", 566, (45, 30), None, None, [], "Han 2011 (inhibitory)"),
    "Jaws": ("opsin", 600, (50, 40), None, None, [], "Chuong 2014 (inhibitory)"),
}

# Two-photon excitation: peak of the long-wavelength band, source. Papers give the peak, not the width; the width here is a
# rough one (TWOPHOTON_SIGMA). What is not listed has no published value that was checked: it is not guessed.
_TWOPHOTON = {
    "EGFP": (927, "Drobizhev 2011"),
    "GCaMP6s / 6f (Ca-bound)": (940, "imaged at 940 nm, Chen 2013"),
    "YFP / Venus": (965, "Ricard 2018"),
    "jRGECO1a": (1040, "red calcium indicators, Dana 2016"),
    "jRCaMP1b": (1040, "red calcium indicators, Dana 2016"),
    "tdTomato": (1050, "Drobizhev 2011"),
    "mCherry": (1080, "Drobizhev 2011"),
}
TWOPHOTON_SIGMA = (45, 40)
# Three-photon excitation: at which wavelengths it was measured or used for images (nm), and by whom. No curves: the spectra do not follow those for one
# photon (red proteins are excited at 1300 nm into a higher state, Hontani 2021), so a peak with a guessed width would be wrong. Measured ones: a CSV.
_THREEPHOTON = {
    "EGFP": (((1300, 1340),), "Hontani 2021"),
    "GCaMP6s / 6f (Ca-bound)": (((1300, 1340),), "GCaMP6s: Ouzounov 2017, Hontani 2021"),
    "tdTomato": (((1300, 1360), (1650, 1700)), "Hontani 2021"),
    "mCherry": (((1650, 1700),), "Hontani 2021; about 7 times weaker at 1340 nm"),
    "mScarlet": (((1325, 1360),), "Thornton 2022"),
}


def _skew_gauss(peak, sig):
    left, right = sig
    s = np.where(WL < peak, left, right)
    return np.exp(-0.5 * ((WL - peak) / s) ** 2)


@dataclass
class Dye:
    name: str
    kind: str  # fluorophore | opsin
    ex: np.ndarray
    em: np.ndarray | None
    source: str = "built-in (approximate)"
    note: str = ""
    ex2p: np.ndarray | None = None  # two-photon excitation over the wavelength of the laser, 1 at its peak; None: not known
    ex3p: np.ndarray | None = None  # the same with three photons
    seen3p: tuple = ()  # without such a curve: ((lowest, highest nm) at which it was excited with three photons, ...)
    source3p: str = ""

    @property
    def ex2p_peak(self) -> float | None:
        return None if self.ex2p is None else float(WL[int(np.argmax(self.ex2p))])

    def excited_by(self, photons: int) -> np.ndarray | None:
        return {1: self.ex, 2: self.ex2p, 3: self.ex3p}[photons]

    @property
    def ex_peak(self) -> float:
        return float(WL[int(np.argmax(self.ex))])

    @property
    def em_peak(self) -> float | None:
        return None if self.em is None else float(WL[int(np.argmax(self.em))])


def builtin_dyes() -> dict[str, Dye]:
    out = {}
    for name, (kind, exp, exs, emp, ems, extra, note) in _LIB.items():
        ex = _skew_gauss(exp, exs)
        for nm, rel, sg in extra:
            ex = np.maximum(ex, rel * _skew_gauss(nm, (sg, sg)))
        em = _skew_gauss(emp, ems) if emp else None
        out[name] = Dye(name, kind, ex / ex.max(), None if em is None else em / em.max(), note=note)
        if name in _TWOPHOTON:
            peak, source = _TWOPHOTON[name]
            out[name].ex2p = _skew_gauss(peak, TWOPHOTON_SIGMA)
            out[name].note = f"{note}; two-photon peak {peak} nm ({source}), width approximate".lstrip("; ")
        if name in _THREEPHOTON:
            out[name].seen3p, out[name].source3p = _THREEPHOTON[name]
    return out


def _resample(wl, values) -> np.ndarray:
    wl = np.asarray(wl, float)
    v = np.asarray(values, float)
    order = np.argsort(wl)
    out = np.interp(WL, wl[order], v[order], left=0.0, right=0.0)
    if np.nanmax(out) > 1.5:  # given in percent
        out = out / 100.0
    return np.clip(np.nan_to_num(out), 0, None)


def read_spectrum_csv(path) -> dict[str, np.ndarray]:
    """Columns: wavelength, then one or more curves. Returns {column name: values on WL}.

    Works with the CSV the FPbase spectra viewer exports ("wavelength, X ex, X em, ...") and with
    filter transmission files from Chroma / Semrock (wavelength, transmission in 0-1 or %).
    """
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(4096)
        f.seek(0)
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t ") if sample else csv.excel
        for r in csv.reader(f, dialect):
            rows.append([c.strip() for c in r if c.strip() != ""])
    header = None
    data = []
    for r in rows:
        try:
            data.append([float(x) for x in r])
        except ValueError:
            if not data:
                header = r
    if not data:
        raise ValueError(f"{path}: no numbers found")
    width = min(len(r) for r in data)
    arr = np.array([r[:width] for r in data], float)
    names = (header or [])[:width]
    names = names + [f"col{i}" for i in range(len(names), width)]
    return {names[i] or f"col{i}": _resample(arr[:, 0], arr[:, i]) for i in range(1, width)}


def dye_from_csv(path, name: str | None = None, kind: str = "fluorophore") -> Dye:
    cols = read_spectrum_csv(path)
    more = {}
    for field_, words in (("ex2p", r"(?<![0-9a-z])2p(?![0-9a-z])|two.?photon"), ("ex3p", r"(?<![0-9a-z])3p(?![0-9a-z])|three.?photon")):
        found = next((c for c in cols if re.search(words, c.lower())), None)
        curve = cols.pop(found) if found else None
        if curve is not None and curve.max() > 0:
            more[field_] = curve / curve.max()
    if not cols:  # data for several photons alone
        return Dye(name or Path(path).stem, kind, np.zeros_like(WL), None, f"imported from {Path(path).name}", **more)
    ex = em = None
    for col, v in cols.items():
        low = col.lower()
        if re.search(r"\b(ex|exc|excitation|abs|absorption|action|activation)\b", low):
            ex = v if ex is None else ex
        elif re.search(r"\b(em|emission)\b", low):
            em = v if em is None else em
    vals = list(cols.values())
    if ex is None:
        ex = vals[0]
    if em is None and kind == "fluorophore" and len(vals) > 1:
        em = vals[1]
    ex = ex / max(ex.max(), 1e-12)
    if em is not None:
        em = em / max(em.max(), 1e-12)
    return Dye(name or Path(path).stem, kind, ex, em, source=f"imported from {Path(path).name}", **more)


# ---------------------------------------------------------------------------- filters
@dataclass
class Component:
    name: str
    type: str  # bandpass | longpass | shortpass | multiband | dichroic | measured
    bands: list = field(default_factory=list)  # [[lo, hi], ...] for bandpass / multiband
    edge: float | None = None  # long/short pass edge, dichroic edge (transmits above)
    t_max: float = 0.95
    od: float = 6.0
    edge_nm: float = 2.0  # 10-90 % edge width
    measured: list | None = None  # [[nm, T], ...] for type measured (or dichroic with data)

    def transmission(self) -> np.ndarray:
        floor = 10.0 ** (-self.od)
        k = max(self.edge_nm, 0.2) / 4.4  # logistic: 10-90 % over edge_nm

        def rise(at):
            return 1.0 / (1.0 + np.exp(np.clip(-(WL - at) / k, -60, 60)))

        if self.measured:
            m = np.asarray(self.measured, float)
            return np.clip(_resample(m[:, 0], m[:, 1]), floor, 1.0)
        if self.type in ("longpass", "dichroic"):
            t = rise(float(self.edge))
        elif self.type == "shortpass":
            t = 1.0 - rise(float(self.edge))
        else:
            t = np.zeros_like(WL)
            for lo, hi in self.bands:
                t = np.maximum(t, rise(float(lo)) * (1.0 - rise(float(hi))))
        return np.clip(self.t_max * t, floor, 1.0)

    def known_at(self, nm: float) -> bool:
        """Measured data end somewhere, often before 1300 nm: beyond, nothing is known. An edge or a band goes on."""
        return not self.measured or min(m[0] for m in self.measured) <= nm <= max(m[0] for m in self.measured)

    def reflection(self) -> np.ndarray:
        """Dichroics: what is not transmitted is reflected (losses ignored)."""
        t = self.transmission() / max(self.t_max, 1e-9)
        return np.clip(0.98 * (1.0 - t), 10.0 ** (-self.od) if self.type != "dichroic" else 1e-3, 1.0)

    def describe(self) -> str:
        if self.measured:
            return f"measured ({len(self.measured)} points)"
        if self.type in ("longpass", "shortpass", "dichroic"):
            return f"{self.type} {self.edge:g} nm"
        return f"{self.type} " + ", ".join(f"{lo:g}-{hi:g}" for lo, hi in self.bands)

    def to_dict(self) -> dict:
        d = {"name": self.name, "type": self.type, "t_max": self.t_max, "od": self.od, "edge_nm": self.edge_nm}
        if self.bands:
            d["bands"] = [[float(a), float(b)] for a, b in self.bands]
        if self.edge is not None:
            d["edge"] = float(self.edge)
        if self.measured:
            d["measured"] = [[float(a), round(float(b), 5)] for a, b in self.measured]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Component":
        return cls(name=d["name"], type=d.get("type", "bandpass"), bands=[list(b) for b in d.get("bands", [])],
                   edge=d.get("edge"), t_max=float(d.get("t_max", 0.95)), od=float(d.get("od", 6.0)),
                   edge_nm=float(d.get("edge_nm", 2.0)), measured=d.get("measured"))


def parse_bands(text: str) -> list:
    """'500-550, 600-650' or '525/50' (centre/width) -> [[lo, hi], ...]."""
    out = []
    for part in re.split(r"[,;]", text):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)$", part)
        if m:
            c, w = float(m.group(1)), float(m.group(2))
            out.append([c - w / 2, c + w / 2])
            continue
        m = re.match(r"^(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)$", part)
        if not m:
            raise ValueError(f"Cannot read band {part!r}: use 500-550 or 525/50.")
        lo, hi = sorted((float(m.group(1)), float(m.group(2))))
        out.append([lo, hi])
    return out


# ---------------------------------------------------------------------------- microscope set-up
DEFAULT_OPTICS = {
    "current": "Widefield dual camera",
    "microscopes": [{
        "name": "Widefield dual camera",
        "notes": "Example set-up: edit to match the rig (Optics tab).",
        "components": [
            {"name": "ET470/40x", "type": "bandpass", "bands": [[450, 490]]},
            {"name": "ET560/40x", "type": "bandpass", "bands": [[540, 580]]},
            {"name": "Dual-band dichroic 495/580", "type": "multiband", "bands": [[503, 548], [590, 800]],
             "t_max": 0.93, "od": 2.0, "edge_nm": 3.0},
            {"name": "Camera splitter 565 LP", "type": "dichroic", "edge": 565, "t_max": 0.95, "od": 2.5,
             "edge_nm": 4.0},
            {"name": "ET525/50m", "type": "bandpass", "bands": [[500, 550]]},
            {"name": "ET630/75m", "type": "bandpass", "bands": [[592.5, 667.5]]},
            {"name": "Dual-band emitter 525/50 + 630/75", "type": "multiband", "bands": [[500, 550], [592.5, 667.5]]},
        ],
        "led_filters": {"0": "ET470/40x", "1": "ET560/40x"},
        "main_dichroic": "Dual-band dichroic 495/580",
        "camera_paths": {
            "0": {"splitter": "Camera splitter 565 LP", "splitter_use": "reflect", "emission": "ET525/50m"},
            "1": {"splitter": "Camera splitter 565 LP", "splitter_use": "transmit", "emission": "ET630/75m"},
        },
        "laser_nm": 594,
    }],
    "sample": {"fluorophores": {"ch525": "GCaMP6s / 6f (Ca-bound)", "ch610": "jRGECO1a"}, "opsin": "ChrimsonR"},
    "imported_spectra": [],  # [{name, kind, file}] measured spectra, files under config/spectra/
}


def optics_path(cfg: dict) -> Path:
    from .config import resolve_path
    return resolve_path(cfg, cfg.get("optics_file", "config/optics.yaml"))


def example_optics(cfg: dict) -> dict:
    """The set-up shown until the filters are entered: the example without what this setup does not have."""
    from .config import has_opto, installed_cameras
    out = copy.deepcopy(DEFAULT_OPTICS)
    m, sample = out["microscopes"][0], out["sample"]
    cams, leds = installed_cameras(cfg), cfg["leds"]
    m["laser_nm"] = None  # that of its own laser, see laser_nm()
    if not has_opto(cfg):
        sample["opsin"] = None
    filters = {c["name"]: c for c in m["components"]}

    def for_led(j, led):
        nm = float(led.get("center_nm") or 0)
        return next((f for f in DEFAULT_OPTICS["microscopes"][0]["led_filters"].values()
                     if any(lo <= nm <= hi for lo, hi in filters[f]["bands"])), None)
    m["led_filters"] = {str(j): for_led(j, led) for j, led in enumerate(leds)}
    if len(cams) > 2:  # no example for the order of their splitters: that has to be entered
        out["current"] = m["name"] = "Filters not entered"
        m["camera_paths"] = {str(i): {"splitter": None, "splitter_use": "transmit", "emission": None} for i in cams}
        used = {cfg["cameras"][i]["suffix"] for i in cams}
        sample["fluorophores"] = {s: d for s, d in sample["fluorophores"].items() if s in used}
    elif len(cams) < 2:
        out["current"] = m["name"] = "Example, filters not entered"
        m["components"].remove(filters["Camera splitter 565 LP"])
        m["camera_paths"] = {str(i): {"splitter": None, "splitter_use": "transmit",
                                      "emission": m["camera_paths"].get(str(i), {}).get("emission")} for i in cams}
        used = {cfg["cameras"][i]["suffix"] for i in cams} | {led.get("suffix") for led in leds}
        sample["fluorophores"] = {s: d for s, d in sample["fluorophores"].items() if s in used}
    return out


def load_optics(cfg: dict) -> dict:
    """The microscope set-ups: of the open user profile, else (or if it has none) optics.yaml of the setup."""
    if "detectors" in cfg:
        from .twophoton.optics import example
        base = example(cfg)
    else:
        base = DEFAULT_OPTICS
    if cfg.get("_profile"):
        from .profiles import read
        own = read(cfg["_profile"], cfg.get("_path")).get("optics")
        if own:
            return {**copy.deepcopy(base), **own}
    p = optics_path(cfg)
    if p.exists():
        with open(p, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return {**copy.deepcopy(base), **data}
    return copy.deepcopy(base) if "detectors" in cfg else example_optics(cfg)


def save_optics(cfg: dict, optics: dict) -> None:
    if cfg.get("_profile"):
        from .profiles import update
        update(cfg, optics=optics)
        return
    p = optics_path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, "# Microscopes, filters and dichroics for the Optics tab (edited there; hand edits are fine too).\n"
               "# Bands in nm. type: bandpass | multiband | longpass | shortpass | dichroic (transmits above\n"
               "# 'edge', reflects below) | measured. od = blocking outside the bands.\n"
               + yaml.safe_dump(optics, sort_keys=False, allow_unicode=True))


def splitters(path: dict) -> list[tuple]:
    """[(name, transmit | reflect)] of the dichroics between the sample and this camera, in the order of the light. With more than two cameras the light
    meets one after the other: 'more' has those behind the first one."""
    steps = [path, *(path.get("more") or [])]
    return [(s["splitter"], s.get("splitter_use") or "transmit") for s in steps if s.get("splitter")]


def splitter_order(paths: dict) -> list[str]:
    """All splitters of these cameras, as the light meets them."""
    out = []
    for names in sorted(([n for n, _ in splitters(p)] for p in paths.values()), key=len, reverse=True):
        out += [n for n in names if n not in out]
    return out


def microscope(optics: dict, name: str | None = None) -> dict:
    name = name or optics.get("current")
    for m in optics["microscopes"]:
        if m["name"] == name:
            return m
    return optics["microscopes"][0]


def all_dyes(cfg: dict, optics: dict) -> dict[str, Dye]:
    from .config import resolve_path
    dyes = builtin_dyes()
    for item in optics.get("imported_spectra", []):
        try:
            d = dye_from_csv(resolve_path(cfg, item["file"]), item["name"], item.get("kind", "fluorophore"))
            d.source = item.get("source") or d.source
            dyes[d.name] = d
        except Exception:
            continue
    return dyes


def led_spectrum(led: dict) -> np.ndarray:
    c = float(led.get("center_nm") or _nm_from_name(led.get("name", "")) or 470)
    fwhm = float(led.get("fwhm_nm", 25))
    s = fwhm / 2.355
    return np.exp(-0.5 * ((WL - c) / s) ** 2)


def wavelength_color(nm: float) -> str:
    """The colour that the eye sees at this wavelength, for the screen (hex). The only place in pyRIS where a wavelength gets a
    colour. Infrared is a dimmed deep red, ultraviolet a dimmed violet."""
    w = min(max(float(nm), 400.0), 640.0)  # beyond, the hue stays the same

    def lobe(height, middle, below, above):
        return height * np.exp(-0.5 * ((w - middle) / (below if w < middle else above)) ** 2)
    # CIE 1931 colour matching functions, fitted by Wyman, Sloan and Shirley (JCGT 2013)
    xyz = np.array([lobe(1.056, 599.8, 37.9, 31.0) + lobe(0.362, 442.0, 16.0, 26.7) + lobe(-0.065, 501.1, 20.4, 26.2),
                    lobe(0.821, 568.8, 46.9, 40.5) + lobe(0.286, 530.9, 16.3, 31.1),
                    lobe(1.217, 437.0, 11.8, 36.0) + lobe(0.681, 459.0, 26.0, 13.8)])
    rgb = np.clip([[3.2406, -1.5372, -0.4986], [-0.9689, 1.8758, 0.0415], [0.0557, -0.2040, 1.0570]] @ xyz, 0, None)
    rgb /= rgb.max()  # as bright as the screen can
    rgb = np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - 0.055)
    dim = np.interp(float(nm), [380, 420, 700, 750], [0.35, 1, 1, 0.35])
    # lifted towards white a little, so that dark blues stay readable on a dark background
    return "#{:02X}{:02X}{:02X}".format(*(int(255 * (0.25 + 0.75 * c * dim)) for c in rgb))


def curve_color(y: np.ndarray, peak: bool = False) -> str | None:
    """The colour of a spectrum: of its highest point (peak: a fluorophore), or of the middle of what it lets through.
    None if that is nothing visible."""
    nm = float(WL[int(np.argmax(y))]) if peak else band_center(y)
    return wavelength_color(nm) if nm else None


def band_center(t: np.ndarray, lo: float = 380, hi: float = 760) -> float | None:
    """Transmission-weighted centre of a spectrum within the visible range (for colouring beams)."""
    m = (WL >= lo) & (WL <= hi)
    w = np.clip(t[m], 0, None) ** 2
    return float((WL[m] * w).sum() / w.sum()) if w.sum() > 1e-9 else None


def _nm_from_name(name: str) -> float | None:
    m = re.search(r"(\d{3})", str(name))
    return float(m.group(1)) if m else None


def laser_nm(cfg: dict, scope: dict) -> float | None:
    if not has_opto(cfg):
        return None
    v = scope.get("laser_nm") or cfg["laser"].get("wavelength_nm") or _nm_from_name(cfg["laser"].get("name", ""))
    return float(v) if v else None


def laser_label(cfg: dict) -> str:
    """The stimulation laser as shown to the user, always with its wavelength: 'Coherent OBIS 473 nm'."""
    name = str(cfg["laser"].get("name") or "Laser")
    nm = cfg["laser"].get("wavelength_nm") or _nm_from_name(name)
    if not nm:
        return name
    name = re.sub(rf"\s*\b{nm:.0f}(\s*nm)?\b", "", name).strip()
    return f"{name} {nm:.0f} nm"


@dataclass
class Paths:
    excitation: dict  # led -> delivered spectrum (unnormalised)
    detection: dict  # camera -> transmission to the camera
    components: dict


def light_paths(cfg: dict, scope: dict) -> Paths:
    comps = {c["name"]: Component.from_dict(c) for c in scope.get("components", [])}
    ones = np.ones_like(WL)
    main = comps.get(scope.get("main_dichroic") or "")
    exc = {}
    for j, led in enumerate(cfg["leds"]):
        s = led_spectrum(led)
        f = comps.get(scope.get("led_filters", {}).get(str(j)) or "")
        if f is not None:
            s = s * f.transmission()
        if main is not None:
            s = s * main.reflection()
        exc[j] = s
    det = {}
    for i in range(len(cfg["cameras"])):
        t = main.transmission() if main is not None else ones.copy()
        cp = scope.get("camera_paths", {}).get(str(i), {})
        for name, use in splitters(cp):
            if name in comps:
                t = t * (comps[name].reflection() if use == "reflect" else comps[name].transmission())
        em = comps.get(cp.get("emission") or "")
        if em is not None:
            t = t * em.transmission()
        det[i] = t
    return Paths(exc, det, comps)


# ---------------------------------------------------------------------------- evaluation
def _excitation(light: np.ndarray, ex: np.ndarray) -> float:
    tot = float(light.sum())
    return float((light * ex).sum() / tot) if tot > 0 else 0.0


def _collection(em: np.ndarray, det: np.ndarray) -> float:
    tot = float(em.sum())
    return float((em * det).sum() / tot) if tot > 0 else 0.0


TWO_PHOTON_NM = 700  # light sources above this excite with two photons: the spectra, which are for one, say nothing about them


def by_two_photons(led: dict) -> bool:
    return bool(led.get("laser")) and float(led.get("center_nm") or 0) > TWO_PHOTON_NM


def _od(x: float) -> float:
    return -math.log10(max(x, 1e-12))


def evaluate(cfg: dict, optics: dict, channels: list[dict], simultaneous: bool = False) -> dict:
    """Score the current set-up for the channels being recorded.

    channels: [{camera, led, suffix}] (timing.channels_from_config). simultaneous: all LEDs are on
    during every frame (simultaneous mode), otherwise each frame sees only its channel's LED.
    Returns {"channels": [...], "notes": [(kind, text)], "paths": Paths}.
    """
    scope = microscope(optics)
    dyes = all_dyes(cfg, optics)
    paths = light_paths(cfg, scope)
    sample = optics.get("sample", {})
    fl = sample.get("fluorophores", {})
    present = {}
    for ch in channels:
        name = fl.get(ch["suffix"])
        if name in dyes:
            present[name] = dyes[name]
    opsin = dyes.get(sample.get("opsin") or "")
    lnm = laser_nm(cfg, scope)
    notes: list[tuple[str, str]] = []
    out = []
    cams = [ch["camera"] for ch in channels]
    for ch in channels:
        c, j = ch["camera"], ch["led"]
        det = paths.detection[c]
        leds = list(paths.excitation) if simultaneous else [j]
        light = sum(paths.excitation[k] for k in leds)
        row = {"suffix": ch["suffix"], "camera": c, "led": j, "led_name": cfg["leds"][j]["name"],
               "dye": fl.get(ch["suffix"]), "items": []}
        dye = dyes.get(row["dye"] or "")
        if dye is None or dye.em is None:
            row["items"].append(("idle", "No fluorophore chosen for this channel."))
            out.append(row)
            continue
        col = _collection(dye.em, det)
        if any(by_two_photons(cfg["leds"][k]) for k in leds):
            row.update(collection=col, crosstalk={})
            row["items"].append(("idle", f"{row['led_name']} excites {dye.name} with two photons: excitation, crosstalk and the light that reaches the camera are not "
                                         "calculated. The filters must block the laser."))
            row["items"].append(("ok" if col >= 0.4 else "warning" if col >= 0.15 else "error",
                                 f"Collection {100 * col:.0f} % of the emission (peak {dye.em_peak:.0f} nm)"))
            out.append(row)
            continue
        exc = _excitation(light, dye.ex)
        sig = exc * col
        row.update(excitation=exc, collection=col, signal=sig)
        row["items"].append(("ok" if exc >= 0.5 else "warning" if exc >= 0.2 else "error",
                             f"Excitation {100 * exc:.0f} % of peak ({row['led_name']} on {dye.name}, "
                             f"peak {dye.ex_peak:.0f} nm)"))
        row["items"].append(("ok" if col >= 0.4 else "warning" if col >= 0.15 else "error",
                             f"Collection {100 * col:.0f} % of the emission (peak {dye.em_peak:.0f} nm)"))
        cross = {}
        for other in present.values():
            if other.name == dye.name or other.em is None:
                continue
            x = _excitation(light, other.ex) * _collection(other.em, det)
            cross[other.name] = x / sig if sig > 0 else float("inf")
        row["crosstalk"] = cross
        for name, x in cross.items():
            kind = "ok" if x < 0.05 else "warning" if x < 0.2 else "error"
            row["items"].append((kind, f"Crosstalk from {name}: {of_signal(x)}"))
        leak = float((light * det).sum() / max(light.sum(), 1e-12))
        row["excitation_leak_od"] = _od(leak)
        row["items"].append(("ok" if leak < 1e-5 else "warning" if leak < 1e-3 else "error",
                             f"Excitation light reaching the camera: OD {_od(leak):.1f}"
                             + (" (fine)" if leak < 1e-5 else " (scattered LED light will add background)")))
        if lnm:
            k = int(round(lnm - WL[0]))
            lk = float(det[k]) if 0 <= k < len(WL) else 0.0
            row["laser_leak_od"] = _od(lk)
            row["items"].append(("ok" if lk < 1e-4 else "warning" if lk < 1e-2 else "error",
                                 f"Opto laser {lnm:.0f} nm reaching this camera: OD {_od(lk):.1f}"
                                 + ("" if lk < 1e-4 else " (laser flashes will show in the frames)")))
        if cams.count(c) > 1:
            row["items"].append(("warning", "Multiplexed: this camera's emission filter is shared with "
                                            + ", ".join(o["suffix"] for o in channels
                                                        if o["camera"] == c and o is not ch)
                                            + "; it must pass both emissions."))
        out.append(row)
    if opsin is not None:
        for j in sorted({ch["led"] for ch in channels}):
            if by_two_photons(cfg["leds"][j]):
                continue
            a = _excitation(paths.excitation[j], opsin.ex)
            kind = "ok" if a < 0.05 else "warning" if a < 0.2 else "error"
            notes.append((kind, f"{opsin.name} activation by imaging {cfg['leds'][j]['name']}: "
                                f"{100 * a:.0f} % of peak"
                                + ("" if a < 0.05 else " (imaging light may drive the opsin)")))
        if lnm:
            k = int(round(lnm - WL[0]))
            a = float(opsin.ex[k]) if 0 <= k < len(WL) else 0.0
            notes.append(("ok" if a >= 0.5 else "warning" if a >= 0.2 else "error",
                          f"{opsin.name} activation by the {lnm:.0f} nm laser: {100 * a:.0f} % of peak "
                          f"(peak {opsin.ex_peak:.0f} nm)"))
        for d in present.values():
            k = int(round((lnm or 0) - WL[0]))
            if lnm and 0 <= k < len(WL) and d.ex[k] > 0.2:
                notes.append(("warning", f"The {lnm:.0f} nm laser also excites {d.name} ({100 * d.ex[k]:.0f} % of "
                                         f"peak): stimulation will show as fluorescence."))
    if any(d.source.startswith("built-in") for d in present.values()) or (opsin and opsin.source.startswith("built-in")):
        notes.append(("idle", "Built-in spectra are approximate (from published peaks). Import measured "
                              "spectra (CSV, for example from the FPbase spectra viewer) for exact numbers."))
    return {"channels": out, "notes": notes, "paths": paths, "dyes": dyes, "opsin": opsin, "laser_nm": lnm,
            "present": present}


def of_signal(x: float) -> str:
    """Crosstalk x times as large as the signal of the channel, in words."""
    return f"{100 * x:.1f} % of this channel's signal" if x < 1 else f"{x:.3g} times this channel's signal" if x < 1000 else "far more than this channel's signal"


def emission_at_cameras(cfg: dict, scope: dict, dyes: list, lit_leds: list, laser_lit: bool) -> dict:
    """Relative fluorescence each camera receives from the given light sources (for the live light
    path): max over dyes of excitation fraction x collected fraction. dyes: Dye objects; without
    dyes, any light counts as 1."""
    paths = light_paths(cfg, scope)
    lights = [paths.excitation[j] for j in lit_leds if paths.excitation[j].max() > 1e-6]
    lnm = laser_nm(cfg, scope)
    if laser_lit and lnm:
        lights.append(np.where(np.abs(WL - lnm) < 0.5, 1.0, 0.0))
    out = {}
    for i in range(len(cfg["cameras"])):
        if not lights:
            out[i] = 0.0
        elif not dyes:
            out[i] = 1.0
        else:
            out[i] = max(_excitation(lt, d.ex) * _collection(d.em, paths.detection[i])
                         for lt in lights for d in dyes if d.em is not None) if any(
                d.em is not None for d in dyes) else 1.0
    return out
