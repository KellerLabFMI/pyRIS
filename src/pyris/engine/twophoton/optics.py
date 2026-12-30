"""Light path of a two-photon setup: do wavelength, filters and dichroics suit the fluorophores and the opsin?

Spectra, filters and the file are those of engine/optics.py. Here the light goes another way:
  excitation of all channels = the imaging laser, one line at the wavelength it is set to; how well a fluorophore is excited
                 is read from its two-photon spectrum (relative to its own peak), or on a setup for three photons
                 (imaging_laser.photons) from a three-photon one, else from the wavelengths that papers have used; for one photon
                 from the usual excitation spectrum
  detection of PMT k = primary dichroic (which reflects or transmits the emission) x infrared blocking filter
                 x [splitter between the PMTs (transmit or reflect)] x emission filter of PMT k
  opto laser     = a line at laser.wavelength_nm, exciting with one photon

A setup uses the names of the widefield ones where the part is the same: `main_dichroic` (the primary dichroic) and
`camera_paths` (one per PMT). `main_use` says what the primary dichroic does with the emission, `blocker` is the infrared
blocking filter, `imaging_nm` a wavelength to plan with (None: the one the laser is set to).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass

import numpy as np

from ..config import has_opto
from ..optics import WL, Component, _collection, _od, all_dyes, laser_nm, microscope, of_signal
from .settings import many_photons, photons, pmt_name, with_pinhole

NOT_ENTERED = "Example, filters not entered"

EXAMPLE = {
    "name": NOT_ENTERED,
    "notes": "Not the filters of this microscope: enter those on the Optics page, then rename the setup.",
    "components": [
        {"name": "Primary dichroic 700 LP", "type": "dichroic", "edge": 700, "t_max": 0.95, "od": 2.0, "edge_nm": 10.0},
        {"name": "Infrared blocker 680 SP", "type": "shortpass", "edge": 680, "t_max": 0.95, "od": 6.0, "edge_nm": 8.0},
        {"name": "PMT splitter 565 LP", "type": "dichroic", "edge": 565, "t_max": 0.95, "od": 2.5, "edge_nm": 6.0},
        {"name": "525/50", "type": "bandpass", "bands": [[500, 550]]},
        {"name": "610/75", "type": "bandpass", "bands": [[572.5, 647.5]]},
    ],
    "main_dichroic": "Primary dichroic 700 LP",
    "main_use": "reflect",
    "blocker": "Infrared blocker 680 SP",
    "camera_paths": {"0": {"splitter": "PMT splitter 565 LP", "splitter_use": "reflect", "emission": "525/50"},
                     "1": {"splitter": "PMT splitter 565 LP", "splitter_use": "transmit", "emission": "610/75"}},
    "imaging_nm": None,
}


EXAMPLE_ONE = {  # one photon: the laser is reflected to the sample, and the emission is longer than it
    **EXAMPLE,
    "components": [{"name": "Primary dichroic 505 LP", "type": "dichroic", "edge": 505, "t_max": 0.95, "od": 2.0, "edge_nm": 6.0}, *EXAMPLE["components"][2:]],
    "main_dichroic": "Primary dichroic 505 LP",
    "main_use": "transmit",
    "blocker": None,
}


def example(cfg: dict) -> dict:
    """What the Optics page shows until the filters of the microscope are entered. Its name says that it is an example."""
    return {"current": NOT_ENTERED, "microscopes": [copy.deepcopy(EXAMPLE_ONE if photons(cfg) == 1 else EXAMPLE)],
            "sample": {"fluorophores": {c["suffix"]: d for c, d in zip(
                cfg["channels"], ("GCaMP6s / 6f (Ca-bound)", "jRGECO1a"))}, "opsin": "ChrimsonR" if has_opto(cfg) else None},
            "imported_spectra": []}


def channels(cfg: dict) -> list[dict]:
    return [{"camera": k, "suffix": c["suffix"], "name": pmt_name(cfg, k)} for k, c in enumerate(cfg["channels"])]


@dataclass
class Paths:
    laser: np.ndarray  # share of the light of the scan head that reaches the objective, over wavelength
    detection: dict  # PMT -> share of the light from the objective that reaches it
    components: dict


def light_paths(cfg: dict, scope: dict) -> Paths:
    comps = {c["name"]: Component.from_dict(c) for c in scope.get("components", [])}
    ones = np.ones_like(WL)
    main, blocker = comps.get(scope.get("main_dichroic") or ""), comps.get(scope.get("blocker") or "")
    reflects = scope.get("main_use", "reflect") == "reflect"
    through, back = (ones, ones) if main is None else (main.transmission(), main.reflection())
    laser, common = (through, back) if reflects else (back, through)
    if blocker is not None:
        common = common * blocker.transmission()
    det = {}
    for k in range(len(cfg["channels"])):
        t, path = common, scope.get("camera_paths", {}).get(str(k), {})
        splitter, emission = comps.get(path.get("splitter") or ""), comps.get(path.get("emission") or "")
        if splitter is not None:
            t = t * (splitter.reflection() if path.get("splitter_use", "transmit") == "reflect" else splitter.transmission())
        if emission is not None:
            t = t * emission.transmission()
        det[k] = t
    return Paths(laser, det, comps)


def at(curve: np.ndarray, nm: float) -> float | None:
    """Value of a curve at a wavelength, None outside of what the curves cover."""
    k = int(round(nm - WL[0]))
    return float(curve[k]) if 0 <= k < len(WL) else None


def _three_photons(dye, nm: float) -> tuple[str, str]:
    """Without a curve: whether papers have excited it at this wavelength."""
    if not dye.seen3p:
        return "idle", f"Three-photon excitation: no data of {dye.name} here. Import a CSV with a column 3p."
    where = ", ".join(f"{a:.0f} to {b:.0f}" for a, b in dye.seen3p)
    if any(a - 5 <= nm <= b + 5 for a, b in dye.seen3p):
        return "ok", f"Three-photon excitation: papers have used {nm:.0f} nm for it ({dye.source3p})"
    return "warning", f"Three-photon excitation: known from papers at {where} nm ({dye.source3p}), not at {nm:.0f} nm"


def _blocked(share: float) -> str:
    """Filters in a row do not add up to more than this in practice: light finds its way around them."""
    return f"OD {_od(share):.1f}" if share > 1e-8 else "OD 8 or more"


def _grade(value: float, good: float, fair: float) -> str:
    return "ok" if value >= good else "warning" if value >= fair else "error"


def evaluate(cfg: dict, optics: dict, nm: float) -> dict:
    """Score the setup with the imaging laser at nm (0: not known). Same form as the one of the widefield setups."""
    scope, dyes = microscope(optics), all_dyes(cfg, optics)
    paths = light_paths(cfg, scope)
    sample = optics.get("sample", {})
    chosen = sample.get("fluorophores") or {}
    chans = channels(cfg)
    present = {chosen.get(c["suffix"]): dyes[chosen[c["suffix"]]] for c in chans if chosen.get(c["suffix"]) in dyes}
    opsin, opto_nm = dyes.get(sample.get("opsin") or ""), laser_nm(cfg, scope)

    order, many = photons(cfg), many_photons(cfg)

    def excited(dye):
        curve = dye.excited_by(order)
        return at(curve, nm) if curve is not None and nm else None

    rows, notes, first = [], [], []
    if scope["name"].startswith(NOT_ENTERED):
        first.append(("warning", "These filters are an example, not those of this microscope: enter them on the left, then "
                                 "rename the setup."))
    if not nm:
        notes.append(("warning", "The wavelength of the imaging laser is not known: it is not connected. Enter one to plan with."))
    else:
        t, main = at(paths.laser, nm), paths.components.get(scope.get("main_dichroic") or "")
        if main is not None and not main.known_at(nm):
            notes.append(("warning", f"Primary dichroic: its measured data do not reach {nm:.0f} nm, so it is not known how much of the laser goes on "
                                     "to the sample"))
        elif t is not None and main is not None:
            notes.append((_grade(t, 0.85, 0.5), f"Primary dichroic: {100 * t:.0f} % of the {nm:.0f} nm light goes on to the "
                                                "sample"))
    for ch in chans:
        det, dye = paths.detection[ch["camera"]], dyes.get(chosen.get(ch["suffix"]) or "")
        row = {**ch, "dye": chosen.get(ch["suffix"]), "items": [], "crosstalk": {}}
        rows.append(row)
        if dye is None or dye.em is None:
            row["items"].append(("idle", "No fluorophore chosen for this channel."))
        else:
            exc, col = excited(dye), _collection(dye.em, det)
            row.update(excitation=exc, collection=col)
            if order == 3 and dye.ex3p is None:
                if nm:
                    row["items"].append(_three_photons(dye, nm))
            elif order == 2 and dye.ex2p is None:
                row["items"].append(("idle", f"Two-photon excitation: no spectrum of {dye.name} here. FPbase has some, or import "
                                             "a CSV with a column 2p."))
            elif exc is not None:
                row["items"].append((_grade(exc, 0.5, 0.2), f"{many} excitation {100 * exc:.0f} % of peak ({nm:.0f} nm, "
                                                            f"peak {WL[int(np.argmax(dye.excited_by(order)))]:.0f} nm)"))
            row["items"].append((_grade(col, 0.4, 0.15), f"Collection {100 * col:.0f} % of the emission that the objective "
                                                         f"collects (peak {dye.em_peak:.0f} nm)"))
            for other in present.values():
                if other.name == dye.name or other.em is None:
                    continue
                theirs = excited(other)
                if not exc or theirs is None:  # filters alone
                    x, how = _collection(other.em, det) / max(col, 1e-12), " if both are excited alike"
                else:
                    x, how = theirs * _collection(other.em, det) / max(exc * col, 1e-12), ""
                row["crosstalk"][other.name] = x
                row["items"].append(("ok" if x < 0.05 else "warning" if x < 0.2 else "error",
                                     f"Crosstalk from {other.name}: {of_signal(x)}{how}"))
        leak = at(det, nm) if nm else None
        if leak is not None:
            row["laser_leak_od"] = _od(leak)
            row["items"].append(("ok" if leak < 1e-6 else "warning" if leak < 1e-4 else "error",
                                 f"Imaging laser reaching this PMT: {_blocked(leak)}"
                                 + ("" if leak < 1e-6 else " (scattered laser light will add background)")))
        if order == 3 and nm and at(det, nm / 3) is not None:
            row["items"].append(("idle", f"Third harmonic light of the tissue, {nm / 3:.0f} nm: {100 * at(det, nm / 3):.0f} % of what the objective "
                                         "collects reaches this PMT"))
        if opto_nm:
            leak = at(det, opto_nm) or 0.0
            row["opto_leak_od"] = _od(leak)
            row["items"].append(("ok" if leak < 1e-6 else "warning" if leak < 1e-4 else "error",
                                 f"Opto laser {opto_nm:.0f} nm reaching this PMT: {_blocked(leak)}"
                                 + ("" if leak < 1e-6 else " (pulses will show in the images)")))
    if order == 1:
        notes.append(("idle", "With a pinhole: only light that comes back over the scan mirrors can go through it. The drawing does not show that way.") if with_pinhole(cfg)
                     else ("idle", "Without a pinhole: the PMTs get light from all depths that the laser passes, so the images have no optical sections. "
                                   "The PMTs can be on either side of the scan mirrors."))
    if opsin is not None:
        x = excited(opsin)
        if x is not None:
            notes.append(("ok" if x < 0.05 else "warning" if x < 0.2 else "error",
                          f"{opsin.name} {many.lower()} activation by the imaging laser: {100 * x:.0f} % of peak"))
        elif opsin.excited_by(order) is None:
            notes.append(("idle", f"Whether the imaging laser drives {opsin.name} cannot be said: there is no {many.lower()} "
                                  "spectrum of it here."))
        if opto_nm:
            a = at(opsin.ex, opto_nm) or 0.0
            notes.append((_grade(a, 0.5, 0.2), f"{opsin.name} activation by the {opto_nm:.0f} nm laser: {100 * a:.0f} % of peak "
                                               f"(peak {opsin.ex_peak:.0f} nm)"))
    if any(d.source.startswith("built-in") for d in (*present.values(), *([opsin] if opsin else []))):
        notes.append(("idle", "Built-in spectra are approximate: published peaks" + (", and for two-photon excitation a rough width. " if order == 2 else ". ")
                              + "Measured ones come from FPbase or a CSV."))
    return {"channels": rows, "notes": notes, "paths": paths, "dyes": dyes, "opsin": opsin, "laser_nm": opto_nm,
            "present": present, "nm": nm, "first": first, "photons": order}


def reaches(res: dict, nm: float) -> dict:
    """PMT -> True where fluorescence excited at nm arrives (for the drawing)."""
    dyes = [d for d in res["present"].values() if d.em is not None]
    out = {}
    for k, det in res["paths"].detection.items():
        curves = [d.excited_by(res["photons"]) for d in dyes]
        got = [(1.0 if curve is None or not nm else at(curve, nm) or 0.0) * _collection(d.em, det) for d, curve in zip(dyes, curves)]
        out[k] = max(got, default=1.0) > 0.02
    return out
