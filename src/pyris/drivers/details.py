"""Details and limits of a device, for the person who chooses it (gui/device_details.py). They come from its file in devices/ (`details`, `limits`, `source`), from its
`settings`, which are not written twice, from the `note` of its driver, and for NI boards from ni_models.py. Nothing is opened."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from functools import lru_cache

from ..engine.config import complete, defaults
from ..engine.follows import unseen
from ..engine.timing import SensorModel
from . import Device, apply, catalogue, devices, load, ni_models

SHUTTERS = {"rolling": "rolling: one row after the other", "global": "global: all rows together",
            "reset": "global reset: all rows start together"}


@dataclass(frozen=True)
class About:
    title: str
    what: str = ""
    facts: tuple = ()  # (name, value)
    limits: tuple = ()  # sentences
    before: str = ""  # what has to be known before it is plugged in
    source: str = ""
    boards: tuple = ()  # for a device that stands for any NI board: (NiBoard, Verdict) of the known models


def of(device_id: str, cfg: dict | None = None) -> About | None:
    """cfg: of the setup it is chosen for. None: there is no such file in devices/."""
    d = devices().get(device_id)
    if d is None:
        return None
    facts, limits = _from_settings(d)
    note, source, boards = "", d.source, ()
    if d.driver:
        driver = load(d.kind, d.driver)
        note = driver.note
        limits = [*limits, *filter(None, [unseen(driver.position_is)])]
        if (d.kind, d.driver) in ni_models.TASKS:
            board = ni_models.of_device(d, cfg)
            known = [b for b in ni_models.MODELS.values() if d.match.lower() in b.model.lower()]
            if board:
                verdict = ni_models.against(board, d.kind, d.driver, cfg) if cfg else ni_models.Verdict()
                facts = [*([] if d.match else [("Model", f"NI {board.model}")]), *ni_models.facts(board), *facts]
                limits = [*verdict.cannot, *verdict.know, *ni_models.limits(board), *limits]
                source = source or board.source
            elif cfg:
                boards = tuple((b, ni_models.against(b, d.kind, d.driver, cfg)) for b in known)
    return About(d.words, _sentence(d.what), (*facts, *_own(d)), tuple(dict.fromkeys((*d.limits, *limits))), note, source, boards)


def _own(d: Device) -> list:
    return [(str(k), str(v)) for k, v in d.details.items()]


def _sentence(text: str) -> str:
    return text if not text or text.endswith(".") else text + "."


def _from_settings(d: Device) -> tuple[list, list]:
    if d.kind == "camera" and "sensor" in d.settings:
        return _camera(d.id)
    facts, limits, s = [], [], d.settings
    if d.kind == "laser":
        own = s.get("laser", {})
        if own.get("wavelength_nm"):
            facts.append(("Wavelength", f"{own['wavelength_nm']:g} nm"))
        if own.get("max_power_mw"):
            facts.append(("Highest power", f"{own['max_power_mw']:g} mW. The setup can have a lower limit"))
        if own.get("min_pulse_us"):
            facts.append(("Shortest pulse", _time(own["min_pulse_us"])))
    elif d.kind == "imaging_laser":
        own = s.get("imaging_laser", {})
        if own.get("min_nm") and own.get("max_nm"):
            facts.append(("Wavelengths", f"{own['min_nm']:g} to {own['max_nm']:g} nm. The laser's own limits hold if they are narrower"))
    elif d.kind == "scanner" and s.get("mems", {}).get("min_hz"):
        facts.append(("Allowed frequency of the fast axis", f"{s['mems']['min_hz']:,} to {s['mems']['max_hz']:,} Hz"))
    elif d.kind == "manipulator" and s.get("manipulator", {}).get("travel_um"):
        facts.append(("Travel of each axis", f"{s['manipulator']['travel_um'] / 1000:g} mm"))
    elif d.kind == "led":
        led, = d.entry.values()
        if led.get("center_nm"):
            facts.append(("Wavelength", f"{led['center_nm']:g} nm, {led['fwhm_nm']:g} nm wide"))
    return facts, limits


def _time(us: float) -> str:
    return f"{us / 1000:g} ms" if us >= 1000 else f"{us:g} µs"


@lru_cache
def _camera(device_id: str) -> tuple[list, list]:
    d = devices()[device_id]
    cfg = complete(copy.deepcopy(defaults(d.engines[0] if d.engines else "widefield")))
    cfg["hardware"]["camera"] = d.id
    apply(cfg, d.id)
    s, own, sensor = cfg["sensor"], d.settings["sensor"], SensorModel.from_config(cfg)
    scope = d.settings.get("camera", {}).get("scope", {})
    bits = 8 if scope else int(own.get("bits", 16))
    facts = [("Image", f"{sensor.width} x {sensor.height} pixels" + (f" of {own['pixel_um']:g} µm" if own.get("pixel_um") else "")),
             ("Values", f"{bits} bit: a pixel is full at {2 ** bits - 1:,}")]
    limits = []
    if scope:  # its frames have the rates of its makers, and nothing is known of its rows
        rates = sorted(map(float, scope.get("rates", {})))
        if rates:
            facts.append(("Images per second", ", ".join(f"{r:g}" for r in rates)))
        limits.append("It takes whole images only: no smaller region, which would be faster.")
        return facts, limits
    facts.append(("Shutter", SHUTTERS[sensor.shutter]))
    facts.append(("Reading all rows takes", f"{1000 * sensor.readout_s(sensor.height):.3g} ms. Fewer rows are faster"))
    for name, choices in (s.get("modes") or {}).items():
        if "number" in choices:
            facts.append((str(name), f"{choices['lo']:g} to {choices['hi']:g} {choices.get('unit', '')}".strip()))
        else:
            facts.append((str(name), "; ".join(map(str, choices))))
    if sensor.max_exposure_s:
        facts.append(("Longest exposure", f"{sensor.max_exposure_s:g} s"))
    if not sensor.readout_overlap:
        limits.append("The next exposure starts only after the readout: an image takes the exposure and the readout together.")
    region = f"A region has a width in steps of {sensor.roi_x_step} pixels and a height in steps of {sensor.roi_y_step}"
    limits.append(region + (", and lies around the middle row of the sensor." if sensor.roi_symmetric_vertical else "."))
    return facts, limits


def boards_of(cfg: dict, kind: str) -> dict[str, list]:
    """The NI boards that are entered for the devices of this kind: name in NI MAX -> [(kind, driver), ...] that need something of it."""
    drivers = [driver for k, driver in catalogue.drivers_of(cfg) if k == kind]
    out: dict = {}
    for p in catalogue.places(cfg):
        value = str(p.value(cfg) or "").strip("/ ")
        if p.kind != kind or not value or not (p.wire.kind == "board" or "/" in value and (p.wire.full or p.wire.kind == "text")):
            continue
        uses = out.setdefault(value if p.wire.kind == "board" else value.split("/")[0], [])
        if p.wire.path.startswith("galvo."):  # the board that aims the opto laser is not the one that scans
            use = ("laser", ni_models.AIM)
            uses += [use] if use not in uses else []
        elif kind != "analog_out" or p.wire.kind == "ao":  # a digital input of the VR controller can be on any board
            uses += [(kind, driver) for driver in drivers if (kind, driver) not in uses]
    return out


def of_board(about, name: str, uses: list, cfg: dict) -> tuple[list[str], list[str], tuple]:
    """(what it cannot do, what to know, its facts) for a board of this computer. about: from found.here(). uses: (kind, driver) that have it here."""
    if about is None:
        return [], [], ()
    if isinstance(about, str):
        return [f"{name}: {about}."], [], ()
    cannot, know = [], []
    for kind, driver in uses:
        verdict = ni_models.against(about, kind, driver, cfg)
        cannot += verdict.cannot
        know += verdict.know
    return list(dict.fromkeys(cannot)), list(dict.fromkeys(know)), (("Model", f"NI {about.model}"), *ni_models.facts(about))
