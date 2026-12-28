"""Where the ray diagram starts: the light path of a setup, as entered on the Optics page, laid out in space.

Known are the lights, filters, dichroics, splitters, cameras or PMTs, and the pixels of a camera in devices/. Distances, focal lengths, diameters
and the objective are not: usual ones are assumed, so that everything is in focus, and each element names them in `assumed` until somebody types in
the real ones.
"""

from __future__ import annotations

import numpy as np

from . import optics as om
from . import rays
from .config import has_opto, installed_cameras
from .rays import free_name, new, unit

UP, DOWN, RIGHT, LEFT, AWAY = (0, 0, 1), (0, 0, -1), (1, 0, 0), (-1, 0, 0), (0, 1, 0)


class _Bench:
    """The elements so far. add() marks what is not known about each."""

    def __init__(self, scope: dict):
        self.elements, self.notes, self.own = [], [], []  # own: names of the filters and dichroics of the Optics page
        self.not_entered = still_example(scope)

    def add(self, kind, pos, towards, name="", known=(), **fields) -> dict:
        e = new(kind, pos, towards, free_name(self.elements, kind, name), **fields)
        self.elements.append(assume(e, known))
        return e

    def part(self, kind, pos, towards, component, size) -> dict:
        """A filter or dichroic of the Optics page."""
        bands = passes(component)
        self.own.append(component.name)
        keys = ("bands", "low", "high", "edge")
        e = self.add(kind, pos, towards, component.name, () if component.name in self.not_entered else keys, size=size)
        rays.set_bands(e, bands)
        return e

    def filter_note(self) -> list[str]:
        own = dict.fromkeys(self.own)  # each once, in their order
        example = [name for name in own if name in self.not_entered]
        if not example:
            return []
        if len(example) == len(own):
            return ["Its filters and dichroics are still those of the example."]
        return [f"Still those of the example: {', '.join(example)}."]


def assume(e: dict, known=()) -> dict:
    """Marks what is not known about an element."""
    e["assumed"] = [k for k in ("pos", *rays.KINDS[e["kind"]][1]) if k not in known]
    return e


def passes(component: om.Component) -> list[list[float]]:
    """[[from, to]] in nm where it lets more than half of its best through."""
    t = component.transmission()
    on = np.concatenate([[False], t >= t.max() / 2, [False]])
    starts, ends = np.flatnonzero(on[1:] & ~on[:-1]), np.flatnonzero(on[:-1] & ~on[1:]) - 1
    lowest, highest = 200.0, 2000.0  # beyond the curves it goes on as at their end
    return [[lowest if a == 0 else float(om.WL[a]), highest if b == len(om.WL) - 1 else float(om.WL[b])] for a, b in zip(starts, ends)]


def fold(light, out) -> np.ndarray:
    """Where a mirror looks that sends light from one direction into another."""
    return unit(np.asarray(out, float) - np.asarray(light, float))


def emission_nm(suffix: str, dye, shares, light_nm: float = 0.0) -> float | None:
    """The wavelength that stands for the light of a channel: the middle of what reaches its detector. shares: what arrives there over wavelength,
    and what arrives behind the main dichroic, for a channel whose light the filters stop."""
    if dye is not None and dye.em is not None:
        for share in shares:
            arrives = dye.em * share
            if arrives.sum() < 0.01 * dye.em.sum():
                continue
            middle = round(float((om.WL * arrives).sum() / arrives.sum()))
            return float(middle) if share[int(middle - om.WL[0])] >= share.max() / 2 else float(om.WL[int(np.argmax(arrives))])
        return dye.em_peak
    digits = "".join(c for c in suffix if c.isdigit())
    nm = float(digits) if len(digits) == 3 else 0.0
    return nm if 400 <= nm <= 900 and nm > light_nm + 10 else None  # ch405 is named after its light


def _samples(bench: _Bench, channels, dyes, chosen, detection, common, light_nm, size):
    """One for each colour that it sends out, all at the same place: they move together."""
    colors = []
    for c in channels:
        nm = emission_nm(c["suffix"], dyes.get(chosen.get(c["suffix"]) or ""), [detection[c["camera"]], common], light_nm(c))
        if nm and all(abs(nm - other) > 5 for other, _ in colors):
            colors.append((nm, c["suffix"]))
    colors = colors or [(525.0, "")]
    group = 1 + max((e.get("group", 0) for e in bench.elements), default=0)
    for nm, suffix in colors:
        e = bench.add("sample", (0, 0, 0), UP, f"Sample {suffix}" if len(colors) > 1 else "Sample", ("nm", "pos"), nm=nm, size=size)
        if len(colors) > 1:
            e["group"] = group


def _split(bench: _Bench, comps, at, way, left, step, branches, end, turned):
    """Splitters one after the other from here on, and at the end of each branch its emission filter and its camera or PMT. left: from here to the
    image. branches: [(number, [(splitter, use)], emission filter)]. end(number, place, direction of the light) puts the last element down."""
    way = np.array(way, float)
    chain = max((b[1] for b in branches), key=len)
    if not chain:
        number, _, emission = branches[0]
        if emission in comps:
            bench.part("filter", at + left / 2 * way, way, comps[emission], 30)
        end(number, at + left * way, way)
        for other in branches[1:]:
            bench.notes.append(f"How the light is split between {end.name(number)} and {end.name(other[0])} is not entered.")
        return
    name = chain[0][0]
    out = np.array(turned if abs(way @ np.array(turned, float)) < 0.5 else UP, float)
    bench.part("dichroic", at, fold(way, out), comps[name], 40)
    through = [(n, c[1:] if c and c[0][0] == name else c, f) for n, c, f in branches if not (c and c[0] == (name, "reflect"))]
    aside = [(n, c[1:], f) for n, c, f in branches if c and c[0] == (name, "reflect")]
    for group, direction in ((through, way), (aside, out)):
        if group:
            more = any(c for _, c, _ in group)
            ahead = step if more else 0.0
            _split(bench, comps, at + ahead * direction, direction, left - ahead, step, group, end, turned)


def _splitters(path: dict, comps) -> list[tuple[str, str]]:
    """[(name, transmit or reflect)] in the order of the light; 'more' has those behind the first one."""
    steps = [path, *(path.get("more") or [])]
    return [(s["splitter"], s.get("splitter_use") or "transmit") for s in steps if s.get("splitter") in comps]


def still_example(scope: dict) -> set[str]:
    """Filters and dichroics that nobody has entered for this microscope yet: those of the example, unchanged."""
    def data(c):
        return c.get("type"), c.get("bands"), c.get("edge")
    own = scope.get("components") or []
    if "not entered" in scope["name"].lower():
        return {c["name"] for c in own}
    example = {c["name"]: data(c) for c in om.DEFAULT_OPTICS["microscopes"][0]["components"]}
    return {c["name"] for c in own if example.get(c["name"]) == data(c)}


def camera_pixels(cfg: dict) -> tuple[float, float | None]:
    """(sensor width in pixels, size of a pixel in µm or None if not known) of the camera in use, else of the one that the setup usually has."""
    sensor = cfg.get("sensor") or {}
    if not sensor.get("pixel_um"):
        from ..drivers import devices
        usual = devices("camera").get(cfg["hardware"].get("usual_camera") or "")
        sensor = {**sensor, **(usual.settings.get("sensor", {}) if usual else {})}
    return float(sensor.get("width") or 2048), sensor.get("pixel_um")


# ---------------------------------------------------------------------------- widefield
def widefield(cfg: dict, optics: dict, channels: list[dict]) -> tuple[list[dict], list[str]]:
    """(elements, what is missing in words)"""
    scope, dyes = om.microscope(optics), om.all_dyes(cfg, optics)
    paths = om.light_paths(cfg, scope)
    comps, leds, cams = paths.components, cfg["leds"], installed_cameras(cfg)
    bench = _Bench(scope)
    ways = scope.get("camera_paths") or {}
    branches = [(i, _splitters(ways.get(str(i)) or {}, comps), (ways.get(str(i)) or {}).get("emission")) for i in cams]
    several = max((len(b[1]) for b in branches), default=0) > 1
    f_tube = 200 if several else 100
    width, pixel = camera_pixels(cfg)
    sensor = width * (pixel or 6.5) / 1000

    _lights(bench, scope, comps, leds)
    main = comps.get(scope.get("main_dichroic") or "")
    if main is not None:
        bench.part("dichroic", (0, 0, 75), fold(RIGHT, DOWN), main, 40)
    else:
        shortest = max((float(led.get("center_nm") or 470) for led in leds), default=470)
        bench.add("dichroic", (0, 0, 75), fold(RIGHT, DOWN), "Main dichroic", edge=shortest + 15)
        bench.notes.append("No main dichroic is chosen.")
    bench.add("objective", (0, 0, 20), DOWN, mag=10, na=0.5)
    chosen = (optics.get("sample") or {}).get("fluorophores") or {}
    common = np.ones_like(om.WL) if main is None else main.transmission()

    def light_nm(c):
        return float(leds[c["led"]].get("center_nm") or 0) if c["led"] < len(leds) else 0.0
    _samples(bench, channels, dyes, chosen, paths.detection, common, light_nm, round(min(2.4, 0.9 * sensor * 20 / f_tube), 2))
    bench.add("lens", (0, 0, 140), UP, "Tube lens", f=f_tube, size=40)

    def camera(i, at, way):
        bench.add("camera", at, -way, camera.name(i), ("size", "pixel") if pixel else (), size=round(sensor, 2), pixel=pixel or 6.5)
    camera.name = lambda i: "Camera" if len(cams) == 1 else f"Camera {i} ({cfg['cameras'][i]['suffix']})"
    if branches and any(b[1] for b in branches):
        _split(bench, comps, np.array((0, 0, 180.0)), UP, f_tube - 40.0, 45.0, branches, camera, LEFT)
    elif branches:
        i, _, emission = branches[0]
        if emission in comps:
            bench.part("filter", (0, 0, 110), UP, comps[emission], 36)
        camera(i, (0, 0, 140 + f_tube), np.array(UP, float))
        bench.notes += [f"How the light is split between {camera.name(i)} and {camera.name(b[0])} is not entered." for b in branches[1:]]
    if has_opto(cfg):
        bench.notes.append("Where the opto laser joins the light path is not known, so it is left out.")
    return bench.elements, bench.filter_note() + bench.notes


def _lights(bench, scope, comps, leds):
    """The LEDs onto one axis: the longest wavelength goes straight, each shorter one joins at a dichroic. All are parallel between their collector
    and the condenser lens, which images them onto the pupil of the objective."""
    z = 75.0
    order = sorted(range(len(leds)), key=lambda j: float(leds[j].get("center_nm") or 470))
    kept = []
    for j in order:
        nm = float(leds[j].get("center_nm") or 470)
        if kept and nm - kept[-1][1] < 2:
            bench.notes.append(f"{leds[j].get('name')} has the wavelength of another light and is left out.")
        else:
            kept.append((j, nm))

    def light(j, nm, at, way, alone=False):
        """at: where its light comes to the common axis."""
        led, filt = leds[j], comps.get((scope.get("led_filters") or {}).get(str(j)) or "")
        known = ("nm",) if led.get("center_nm") else ()
        far = 60.0 if alone else 65.0
        at, way = np.array(at, float), np.array(way, float)
        bench.add("led", at - far * way, way, str(led.get("name") or "LED"), known, nm=nm)
        bench.add("lens", at - (far - 20) * way, way, "Collector" if alone else f"Collector {led.get('name')}", f=20, size=25)
        if filt is not None:
            bench.part("filter", np.array((-78, 0, z)) if alone else at - 22 * way, way, filt, 25)
    joins = [-150.0 - 50 * k for k in range(len(kept) - 1)]
    for (j, nm), (_, longer), x in zip(kept, kept[1:], joins):
        light(j, nm, (x, 0, z), DOWN)
        bench.add("dichroic", (x, 0, z), fold(DOWN, RIGHT), "LED combiner", edge=round((nm + longer) / 2))
    if kept:
        light(*kept[-1], (joins[-1] if joins else -115, 0, z), RIGHT, alone=not joins)
    if joins:
        bench.notes.append("How the LEDs are combined is not known: dichroics between them are assumed.")
    bench.add("iris", (-115, 0, z), RIGHT, "Field iris", size=8)
    bench.add("lens", (-40, 0, z), RIGHT, "Condenser lens", f=75, size=30)


# ---------------------------------------------------------------------------- two-photon
def two_photon(cfg: dict, optics: dict, nm: float) -> tuple[list[dict], list[str]]:
    """nm: of the imaging laser, 0 if not known."""
    from .twophoton import optics as tp
    from .twophoton.settings import photons, with_pinhole
    scope, dyes = om.microscope(optics), om.all_dyes(cfg, optics)
    paths = tp.light_paths(cfg, scope)
    comps, channels = paths.components, tp.channels(cfg)
    bench = _Bench(scope)
    reflects = scope.get("main_use", "reflect") == "reflect"  # what the primary dichroic does with the emission
    d = np.zeros(3) if reflects else np.array((-65.0, 0, -65.0))  # the way from tube lens to pupil keeps its length without the mirror
    light = cfg.get("imaging_laser") or {}
    order = photons(cfg)
    usual = {1: 488, 2: 930, 3: 1300}[order]
    source = bench.add("laser", (-289, -80, 118) + d, AWAY, str(light.get("name") or "Imaging laser"), ("nm",) if nm else (),
                       nm=nm or usual, size=4)
    if order != 2:
        source["photons"] = order
    if order == 1:
        source["pinhole"] = with_pinhole(cfg)
    head = rays.scan_head(bench.elements, (-289, 0, 118) + d, AWAY)
    if (cfg.get("scan") or {}).get("mirrors", "resonant_galvo") == "resonant_galvo":
        head[0]["name"], head[1]["name"] = "Resonant scanner", "Galvo"
        bench.notes.append("Which scan mirror comes first is not known.")
    elif cfg["scan"]["mirrors"] == "mems":
        bench.notes.append("One MEMS mirror tilts around both axes. It is drawn as two mirrors.")
    bench.elements += [assume(e) for e in head]
    bench.add("lens", (-255, 0, 130) + d, RIGHT, "Scan lens", f=40, size=30)
    bench.add("lens", (-55, 0, 130) + d, RIGHT, "Tube lens", f=160, size=40)
    if reflects:
        bench.add("mirror", (0, 0, 130), fold(RIGHT, DOWN), size=50)
    main = comps.get(scope.get("main_dichroic") or "")
    towards = fold(UP, RIGHT) if reflects else fold(RIGHT, DOWN)
    if main is not None:
        bench.part("dichroic", (0, 0, 65), towards, main, 45)
    else:
        e = bench.add("dichroic", (0, 0, 65), towards, "Primary dichroic", size=45, edge=700)
        if order == 1:  # the emission is longer than the laser
            edge = round(nm or usual) + 15
            rays.set_bands(e, [[200, edge]] if reflects else [[edge, 1800]])
        elif not reflects:
            rays.set_bands(e, [[200, 700]])
        bench.notes.append("No primary dichroic is chosen.")
    bench.add("objective", (0, 0, 12.5), DOWN, mag=16, na=0.8)
    chosen = (optics.get("sample") or {}).get("fluorophores") or {}
    common = np.ones_like(om.WL) if main is None else main.reflection() if reflects else main.transmission()
    _samples(bench, channels, dyes, chosen, paths.detection, common, lambda c: 0.0, 0.6)

    way = np.array(RIGHT if reflects else UP, float)
    ways = scope.get("camera_paths") or {}
    branches = [(k, _splitters(ways.get(str(k)) or {}, comps), (ways.get(str(k)) or {}).get("emission")) for k in range(len(channels))]
    f = 50
    behind = 1 / (1 / f - 1 / 100)  # the pupil is 100 mm in front of the lens and is imaged onto the PMTs
    start = np.array((0, 0, 65.0)) + 60 * way
    bench.add("lens", start, way, "Collection lens", f=f, size=30)
    blocker = comps.get(scope.get("blocker") or "")
    if blocker is not None:
        bench.part("filter", start + 8 * way, way, blocker, 30)

    def pmt(k, at, light):
        bench.add("detector", at, -light, pmt.name(k), size=24)
    pmt.name = lambda k: channels[k]["name"]
    _split(bench, comps, start + 36 * way, way, behind - 36, 28.0, branches, pmt, UP if reflects else RIGHT)
    if has_opto(cfg):
        bench.notes.append("Where the opto laser joins the light path is not known, so it is left out.")
    return bench.elements, bench.filter_note() + bench.notes
