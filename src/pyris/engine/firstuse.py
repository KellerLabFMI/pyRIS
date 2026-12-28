"""The first use of a device or driver that pyRIS has never run (`untested`, no `tried: true` in devices/): what has to be looked at, what came out, and
what is refused until then. The checks are in drivers/checks.yaml, the window is gui/firstuse_window.py.

The equipment comes first:
  - Nothing here moves, lights or switches anything. The person does that in the ordinary pages, with their limits.
  - A check with a risk is locked until everything before it was done and nothing has failed (Trial.locked).
  - Until the checks of a stage, a manipulator or a laser have worked, its driver refuses long moves and high power (Limit): drivers.connect() gives
    each untested device its limit, so it holds on every page, also for those who never open the checklist.
  - What was found out counts for this driver, wired like this. After a change of the driver or of its settings all of it is open again.

The answers are in data/first_use/ on this computer. No Qt in here.
"""

from __future__ import annotations

import copy
import ctypes
import ctypes.util
import hashlib
import importlib.metadata
import inspect
import json
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from . import added, journal
from .config import REPO_ROOT, YAML_LOADER, rig_name
from .savefile import read_bytes, write_text

FOLDER = REPO_ROOT / "data" / "first_use"
WORKS, FAILS, SKIPPED = "works", "fails", "skipped"
Z_ALONE = "z"  # Trial.beside of a controller that has only fine z
UNITS = {"um": "µm", "deg": "°", "percent": "% of the highest power"}


@dataclass(frozen=True)
class Check:
    id: str
    do: str
    see: str
    ask: str = ""
    risk: bool = False
    most: dict = field(default_factory=dict)


@lru_cache
def _file() -> dict:
    return yaml.load((REPO_ROOT / "src" / "pyris" / "drivers" / "checks.yaml").read_text(encoding="utf-8"), Loader=YAML_LOADER)


def _asked(kind: str, driver: str) -> tuple[tuple, tuple]:
    """(before, checks) of a driver: those of its kind and then its own, or only its own (instead). Its own with a limit come before those of the
    kind that need more than any limit allows."""
    about, own = _file()["kinds"].get(kind) or _file()["kinds"]["any"], _file()["drivers"].get(f"{kind}/{driver}") or {}
    of = [own] if own.get("instead") else [about, own]
    checks, more = list(of[0].get("checks") or ()), [c for x in of[1:] for c in x.get("checks") or ()]
    full = next((k for k, c in enumerate(checks) if c.get("risk") and not c.get("most")), len(checks))  # needs that no limit is left
    checks[full:full] = [c for c in more if c.get("most")]
    return tuple(b for x in of for b in x.get("before") or ()), tuple(checks + [c for c in more if not c.get("most")])


# ------------------------------------------------------------------ the answers
_lock = threading.Lock()
_writing = threading.Lock()  # one after the other, and the newest last. Not _lock: the window waits for that one
_answers: dict[Path, dict] = {}  # as in the files: check -> {"is", "text", "print", "day", "version"}


def _known(path: Path) -> dict:
    with _lock:
        if path not in _answers:
            try:
                kept = json.loads(read_bytes(path))
            except (OSError, ValueError):  # nobody has begun, or the file is broken: everything is open
                kept = {}
            _answers[path] = kept if isinstance(kept, dict) else {}
        return _answers[path]


def _write(path: Path) -> None:
    """In a thread of its own: a slow disk must not hold the window, which polls the engine."""
    def work():
        with _writing:
            with _lock:
                text = json.dumps(_answers[path], ensure_ascii=False, indent=1)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                write_text(path, text)
            except OSError as error:
                journal.write("ERROR", f"The answers of the checklist could not be saved: {error}")
    threading.Thread(target=work, name="first use", daemon=False).start()


# ------------------------------------------------------------------ one device
class Trial:
    """One untested device of a setup."""

    def __init__(self, cfg: dict, kind: str, driver: str, device=None, beside: str = ""):
        """device: the entry in devices/, if the setup names one. beside: the part that it has, where another device of this kind has the rest."""
        from .. import drivers
        self.kind, self.driver, self.device, self.beside = kind, driver, device, beside
        self.cfg = copy.deepcopy({k: v for k, v in cfg.items() if not k.startswith("_") or k == "_path"})  # as the driver gets it
        if device is not None:
            drivers.apply(self.cfg, device.id)
        self.name = (device.name if device is not None else drivers.title(kind, driver)) + (" for fine z" if beside == Z_ALONE else "")
        self.own = _file()["drivers"].get(f"{kind}/{driver}") or {}
        self.note = self.own.get("note", "")
        self.before, checks = _asked(kind, driver)
        self.checks = tuple(Check(**c) for c in checks)
        try:
            self.print = _print(self.cfg, kind, driver)
        except Exception as error:  # something is missing in the settings, which the driver says better. Until then no answer counts
            journal.write("DEBUG", f"Checklist of {kind}/{driver}: {type(error).__name__}: {error}")
            self.print = ""
        self.path = FOLDER / (rig_name(cfg) or "own settings") / f"{f'{kind} {beside}'.strip()} {re.sub(r'[^\w.-]', '_', device.id if device is not None else driver)}.json"

    # ---- what came out
    def answer(self, check: Check) -> str:
        """works, fails, skipped, or empty: not done, or done before the driver or its settings were changed."""
        kept = _known(self.path).get(check.id) or {}
        return str(kept.get("is") or "") if self.print and kept.get("print") == self.print else ""

    def text(self, check: Check) -> str:
        return str((_known(self.path).get(check.id) or {}).get("text") or "")

    def outdated(self) -> bool:
        """There are answers, but the driver or its settings have changed since."""
        return any(k.get("is") and k.get("print") != self.print for k in _known(self.path).values())

    def set(self, check: Check, answer: str, text: str = "") -> None:
        from .report import commit
        with _lock:
            kept = _answers.setdefault(self.path, {})
            _answers[self.path] = {**kept, check.id: {"is": answer, "text": text, "print": self.print, "day": time.strftime("%Y-%m-%d"), "version": commit()}}
        journal.write("INFO", f"Checklist of {self.kind}/{self.driver}, {check.id}: {answer or 'open'}")
        _write(self.path)

    def wired(self) -> list[str]:
        """What is entered for the device, for a report: lines, ports, scales. Not what could name a thing or a place (serial numbers, addresses, files)."""
        from ..drivers import catalogue
        if self.kind == "led":
            return []
        axes = {a.replace("_", " ") for a in (self.cfg.get(self.kind) or {}).get("axes") or {}}
        out: dict[str, list[str]] = {}  # one line for all axes
        for p in catalogue.places(self.cfg, self.kind):
            value = p.value(self.cfg)
            if p.wire.kind in ("serial", "visa", "file", "text") or value is None:
                continue
            axis, _, rest = p.label.partition(": ")
            what, name = (rest, axis) if axis in axes else (p.label, "")
            words = {True: "yes", False: "no"}[value] if isinstance(value, bool) else str(value)
            out.setdefault(what.rstrip("?"), []).append(f"{name} {words}".strip())
        return [f"{what}: {', '.join(values)}" for what, values in out.items()]

    @property
    def done(self) -> int:
        return sum(bool(self.answer(c)) for c in self.checks)

    @property
    def failed(self) -> list[Check]:
        return [c for c in self.checks if self.answer(c) == FAILS]

    @property
    def all_work(self) -> bool:
        """Nothing is open and nothing was left out."""
        return all(self.answer(c) == WORKS for c in self.checks)

    def most(self) -> dict:
        """What the driver may do at most now, {} for no limit but the ordinary ones. After a failure it is as at the beginning."""
        asked = [c for c in self.checks if c.most and (self.failed or self.answer(c) != WORKS)]
        return {unit: min(float(c.most[unit]) for c in asked if unit in c.most) for unit in {u for c in asked for u in c.most}}

    # ---- may this check be done now?
    def locked(self, check: Check, confirmed: bool, answers: bool, recording: bool) -> str:
        """Why not, in words. confirmed: everything of `before` is ticked. answers: the device is connected."""
        if not check.risk:
            return ""
        if recording:
            return "Something is recorded. Wait until it has ended."
        earlier = self.checks[:self.checks.index(check)]
        if any(self.answer(c) == FAILS for c in earlier):
            return "A check before this one has failed. Go no further: report it."
        if any(not self.answer(c) for c in earlier):
            return "Do the checks above first."
        if any(c.most and self.answer(c) != WORKS for c in earlier):
            return "A check of small moves or low power was left out. It has to work first."
        if missing := limits(self.cfg, self.kind)[1]:
            return f"Enter in Settings first: {missing}"
        if not answers:
            return "The device does not answer."
        return "" if confirmed else "Tick everything under Before you go on first."


def _print(cfg: dict, kind: str, driver: str) -> str:
    """Changes with the code of the driver and with how it is wired and scaled. The allowed travel may be made smaller or larger without it."""
    from ..drivers import catalogue
    parts = [_code(kind, driver)]
    if kind != "led":
        entered = {".".join(map(str, p.path)): p.value(cfg) for p in catalogue.places(cfg, kind) if p.path[-1] not in ("min", "max")}
        parts.append(json.dumps(entered, sort_keys=True, default=str))
    if kind in ("stage", "manipulator"):  # with the direction
        axes = {a: {k: v for k, v in x.items() if k not in ("min", "max")} for a, x in cfg[kind]["axes"].items()}
        parts.append(json.dumps(axes, sort_keys=True, default=str))
    if kind == "stage" and _is_lens(cfg):
        parts.append(json.dumps(cfg["lens"], sort_keys=True, default=str))
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


@lru_cache
def _sources(kind: str, driver: str) -> tuple[str, ...]:
    """The code of a driver, with what it shares with others in drivers/."""
    from ..drivers import load
    cls = load(kind, driver)
    own = {c.__module__ for c in (*cls.__mro__, *getattr(cls, "laser_class", object).__mro__) if c.__module__.startswith("pyris.drivers.")}
    used = {getattr(x, "__module__", None) or "" for m in own for x in vars(sys.modules[m]).values() if inspect.isclass(x) or inspect.isfunction(x)}
    files = {sys.modules[m].__file__ for m in own | {m for m in used if m.startswith("pyris.drivers.")}}
    return tuple(Path(f).read_text(encoding="utf-8") for f in sorted(files))


def _is_lens(cfg: dict) -> bool:
    return bool((cfg.get("lens") or {}).get("present"))


def _code(kind: str, driver: str) -> str:
    return "\n".join(_sources(kind, driver))


def trials(cfg: dict) -> list[Trial]:
    """The untested devices that this setup uses. Empty with simulated devices."""
    from .. import drivers
    from ..drivers import catalogue
    out, known = [], drivers.devices()
    for kind in drivers.untested(cfg):
        if kind == "led":
            tried = {d.driver for d in known.values() if d.kind == "led" and d.tried}
            out += [Trial(cfg, "led", name) for name in dict.fromkeys(led.get("driver") for led in cfg["leds"]) if name and name not in tried]
            continue
        if kind == "laser" and cfg.get("lights"):
            from .photometry.settings import laser_cfg
            lasers = {light["device"]: light for light in cfg["lights"] if light.get("device") in known}
            out += [Trial(laser_cfg(cfg, light), "laser", known[i].driver, known[i]) for i, light in lasers.items() if not known[i].tried]
            continue
        for one, beside in zip(drivers.each_stage(cfg) if kind == "stage" else [cfg], ("", Z_ALONE)):
            device = known.get(catalogue.in_use(one, kind))
            if device is not None and device.tried:
                continue
            driver = device.driver if device is not None else drivers._candidates(one, kind)[0][1]
            out.append(Trial(one, kind, driver, device, beside))
    return out


def changed(cfg: dict, trial: Trial) -> bool:
    """Another device has answered than the one of this checklist: with `auto` it is known only when it is connected."""
    from .. import drivers
    from ..drivers import catalogue
    if trial.kind == "led" or cfg.get("lights") or trial.beside:
        return False
    here = drivers.devices().get(catalogue.in_use(cfg, trial.kind))
    return here is not None and here.id != (trial.device.id if trial.device is not None else "")


# ------------------------------------------------------------------ what is refused meanwhile
class Limit:
    """For the base classes of the devices that can do damage. It is asked at each order, so it goes as soon as the checks have worked."""

    def __init__(self, *trials: Trial):
        self.trials = trials  # mostly one: a stage can have two controllers
        self.trial = trials[0]

    def _strictest(self, unit: str) -> tuple:
        """(what is allowed now, whose checklist says so)"""
        return min(((most, i, t) for i, t in enumerate(self.trials) if (most := t.most().get(unit)) is not None), default=(None, 0, None))[::2]

    def most(self, unit: str) -> float | None:
        return self._strictest(unit)[0]

    def check(self, what: str, value: float, unit: str) -> None:
        """ValueError if it is too much for now."""
        most = self.most(unit)
        if most is not None and not abs(value) <= most * (1 + 1e-6):
            raise ValueError(f"{what}: {abs(value):g} {UNITS[unit]} is refused. {self.why(unit)}")

    def why(self, unit: str) -> str:
        most, trial = self._strictest(unit)
        return "" if most is None else (f"pyRIS has never run a real {trial.name}, so at most {most:g} {UNITS[unit]} until its checklist has got further "
                                        "(page Devices, Try untested devices).")


def together(*limits) -> Limit | None:
    """Of devices that act as one: the strictest holds for all."""
    trials = [t for one in limits if one for t in one.trials]
    return Limit(*trials) if trials else None


def limit(cfg: dict, kind: str, driver: str, device) -> Limit | None:
    """For drivers.connect(). None: this device is known to work, or cannot do damage by a large value."""
    if device is not None and device.tried or not any(c.get("most") for c in _asked(kind, driver)[1]):
        return None
    return Limit(Trial(cfg, kind, driver, device))


def limits(cfg: dict, kind: str) -> tuple[str, str]:
    """(the limits that are entered, those that are missing), in words."""
    def number(v):
        return "?" if v is None else f"{float(v):,g}"
    if kind == "stage" and _is_lens(cfg):
        from .twophoton import lens
        try:
            low, high = lens.reach(cfg)
        except ValueError as error:
            return str(error).rstrip("."), "the curve of the lens"
        return f"The lens goes from {number(low)} to {number(high)} µm, with {number(cfg['lens']['lowest_v'])} to {number(cfg['lens']['highest_v'])} V", ""
    if kind == "stage":
        used = {a: x for a, x in cfg["stage"]["axes"].items() if x.get("motor") is not None or "motor" not in x}
        words = "; ".join(f"{a.replace('_', ' ')} {number(x.get('min'))} to {number(x.get('max'))} {'°' if a == 'rotation' else 'µm'}" for a, x in used.items())
        missing = ", ".join(f"travel of {a.replace('_', ' ')}" for a, x in used.items() if x.get("min") is None or x.get("max") is None)
        return f"Allowed travel: {words}", missing or ("" if used else "the axes of the stage")
    if kind == "manipulator":
        s = cfg["manipulator"]
        return f"Longest way {number(s['longest_um'])} µm, deepest {number(s['deepest_um'])} µm below the surface", ""
    if kind == "laser":
        return f"Highest power: {number(cfg['laser']['max_power_mw'])} mW", ""
    if kind == "slm":
        return (f"Highest power at each target: {number(cfg['slm']['max_mw_per_target'])} mW, of the laser for all together: "
                f"{number(cfg['laser']['max_power_mw'])} mW"), ""
    if kind == "power":
        pulse = cfg["power"].get("max_pulse_nj")
        one = cfg["power"].get("max_one_photon_mw")
        return (f"Highest power at the sample: {number(cfg['power']['max_power_mw'])} mW" + (f", with one photon {number(one)} mW" if one is not None else "") + (f" and {number(pulse)} nJ in a pulse" if pulse else "")
                + f", at most {number(cfg['power']['max_percent'])} %"), ""
    if kind == "scanner" and cfg["scan"]["mirrors"] == "mems":
        m = cfg["mems"]
        asked = {"min_hz": "lowest frequency", "max_hz": "highest frequency", "fast_limit_v": "limit of the fast axis", "slow_limit_v": "limit of the slow axis"}
        return (f"The mirror gets at most ±{number(m.get('fast_limit_v'))} V (fast axis) and ±{number(m.get('slow_limit_v'))} V (slow axis), at "
                f"{number(m.get('min_hz'))} to {number(m.get('max_hz'))} Hz", ", ".join(words for k, words in asked.items() if m.get(k) in (None, "")))
    if kind == "scanner":
        s = cfg["scanner"]
        return f"Mirror commands: at most ±{number(s['galvo_limit_v'])} V (galvo), {number(s['resonant_limit_v'])} V (resonant)", ""
    return "", ""


# ------------------------------------------------------------------ the driver itself
@dataclass(frozen=True)
class Found:
    name: str
    state: str  # ok | warning | error | idle, as the status dots
    text: str


def driver_state(trial: Trial) -> list[Found]:
    """The packages and programs that the driver needs. Only looks for files: loads nothing and opens no device. May take a moment, so in a thread."""
    out, makers = [], {}
    code = _code(trial.kind, trial.driver)
    for module, p in _file()["packages"].items():
        if module not in trial.own.get("needs", ()) and not re.search(rf"^\s*(?:from|import) {module}\b", code, re.MULTILINE):
            continue
        try:
            out.append(Found(f"Package {p['name']}", "ok", f"Version {importlib.metadata.version(p['name'])}"))
        except importlib.metadata.PackageNotFoundError:
            out.append(Found(f"Package {p['name']}", "error", "Not installed. " + added.how(module, f"In the pyRIS folder: {p['install']}")))
        if p.get("maker"):
            makers[p["maker"]] = p.get("library", "")
    if trial.own.get("maker"):
        makers[trial.own["maker"]] = trial.own.get("library", "")
    for maker, library in makers.items():
        out.append(Found(maker, *_look_for(library)))
    return out


def _look_for(library: str) -> tuple[str, str]:
    if not library or sys.platform != "win32":
        return "idle", "pyRIS cannot look for it: it is there if the device answers"
    file = ctypes.util.find_library(library)
    if not file:
        return "warning", "Not found. Install it if the device does not answer"
    version = file_version(file)
    return "ok", f"Version {version}" if version else "Installed"


def file_version(file: str) -> str:
    """Of a DLL, from its details. Windows only; empty if it tells none."""
    try:
        v = ctypes.WinDLL("version")
        size = v.GetFileVersionInfoSizeW(ctypes.c_wchar_p(file), None)
        data = ctypes.create_string_buffer(size)
        at, length = ctypes.c_void_p(), ctypes.c_uint()
        if not size or not v.GetFileVersionInfoW(ctypes.c_wchar_p(file), 0, size, data) or \
                not v.VerQueryValueW(data, ctypes.c_wchar_p("\\"), ctypes.byref(at), ctypes.byref(length)):
            return ""
        high, low = ctypes.cast(at, ctypes.POINTER(ctypes.c_uint32 * 4)).contents[2:4]  # dwFileVersionMS, dwFileVersionLS
        return f"{high >> 16}.{high & 0xFFFF}.{low >> 16}.{low & 0xFFFF}"
    except (AttributeError, OSError):
        return ""


def device_state(engine, kind: str) -> tuple[bool | None, str]:
    """(does it answer; None: not known yet, its name or the error), from what the engine knows already. Asks no device."""
    e = engine
    if hasattr(e, "device_state") and kind in getattr(e, "kinds", ()):  # two-photon
        s = e.device_state(kind)
        return s["connected"], str((s["label"] if s["connected"] else s["error"]) or "")
    if (beside := getattr(e, "confocal", None)) and kind in beside.kinds:  # disk, pulsed laser and its power at a camera setup
        link = beside.links[kind]
        return (True, link.label) if link.connected else (False, link.error) if link.answered else (None, "")
    if kind in ("exchange", "behaviour_board") and hasattr(e, "outside"):
        device = e.outside.exchange if kind == "exchange" else e.outside.board
        if device is None:
            return None, ""
        return (True, device.title) if device.connected else (False, "It is not connected")  # its own words can name computers
    if kind in ("manipulator", "amplifier") and getattr(e, kind, None) is not None:
        part = getattr(e, kind)
        there = part.connected if kind == "manipulator" else bool(part.told)
        return (True, part.label) if there else (None, "") if part.starting else (False, part.error)
    if kind == "commutator" and getattr(e, kind, None) is not None:
        return (True, e.commutator.label) if e.commutator.ready else (False, e.commutator.error) if e.commutator.error else (None, "")
    if kind == "camera" and hasattr(e, "cam_info"):
        here = list(e.installed)
        if all(e.cam_info[i] for i in here):
            return True, ", ".join(dict.fromkeys(str(e.cam_info[i].get("model") or "camera") for i in here))
        errors = "; ".join(e.cam_error[i] for i in here if e.cam_error.get(i))
        return (False, errors) if errors else (None, "")
    if kind in ("board", "led") and hasattr(e, "board_ok"):
        return (True, e.board_label) if e.board_ok else (None, "") if e.state == "starting" else (False, e.board_error)
    if kind in ("laser", "modulation") and hasattr(e, "lights"):  # photometry
        return (True, e.lights.label) if e.lights.ready else (None, "") if e.starting else (False, e.lights.error)
    if kind == "laser" and hasattr(getattr(e, "laser", None), "status"):
        s = e.laser.status()
        return (True, s["label"]) if s["connected"] else (None, "") if getattr(e, "state", "") == "starting" else (False, s["message"])
    if hasattr(e, "labels") and hasattr(e, "errors"):  # virtual reality
        return (True, e.labels[kind]) if kind in e.labels else (None, "") if e.starting else (False, e.errors.get(kind, ""))
    if getattr(e, "starting", False) or getattr(e, "state", "") == "starting":
        return None, ""
    error = str(getattr(e, "device_error", "") or getattr(e, "not_found", "") or "")
    return (False, error) if error else (True, str(getattr(e, "label", "") or ""))


def stopper(engine, kind: str):
    """What the Stop button of the checklist does, or None where only the pages have one."""
    if kind == "stage" and hasattr(engine, "stop_stage"):
        return engine.stop_stage
    if kind == "manipulator" and getattr(engine, "manipulator", None) is not None:
        return engine.manipulator.halt
    if kind == "commutator" and getattr(engine, "commutator", None) is not None:
        return lambda: engine.commutator.follow(False)
    if kind in ("laser", "modulation") and hasattr(engine, "lights_off"):
        return engine.lights_off
    if not (hasattr(engine, "stop") and hasattr(engine, "make_safe")):
        return None

    def dark():
        """Each also if another one failed."""
        links = {**getattr(engine, "links", {}), **getattr(getattr(engine, "confocal", None), "links", {})}
        steps = [engine.stop, engine.make_safe]
        if "imaging_laser" in links and links["imaging_laser"].connected:
            steps.append(lambda: links["imaging_laser"].do(lambda d: d.set_shutter(False), "shutter"))
        if "power" in links and links["power"].connected:
            steps.append(lambda: links["power"].do(lambda d: d.set_percent(0.0), "power"))
        errors = []
        for step in steps:
            try:
                step()
            except Exception as error:
                errors.append(str(error) or type(error).__name__)
        if errors:
            raise RuntimeError("; ".join(errors))
    return dark
