"""Device drivers: one file per kind of hardware, found by themselves.

  drivers/camera/   classes of engine.camera.Camera
  drivers/board/    classes of engine.board.Board
  drivers/laser/    classes of engine.laser.Laser
  drivers/led/      classes of engine.led.LedSource, only for LEDs that name a `driver` in the rig file
  drivers/scanner/, digitizer/, detector/, imaging_laser/, power/, stage/, power_meter/
                    of the two-photon setups: classes of engine.twophoton.devices
  drivers/lifetime/  photon timing units for lifetime imaging: classes of engine.twophoton.flim.device
  drivers/analog_in/  of the auxiliary recorder: classes of engine.auxrec.device.AnalogIn
  drivers/pulse_out/  its stimulation lines: classes of engine.auxrec.pulse_out.PulseOut
  drivers/sound_out/  its sound card: classes of engine.auxrec.sound_out.SoundOut
  drivers/valves/     water and air puffs of its training: classes of engine.licks.valves.Valves
  drivers/ball/, analog_out/  of the VR controller: classes of engine.vrcontrol.device
  drivers/modulation/  of the fibre photometry with a detector: classes of engine.photometry.device.Modulation
  drivers/behaviour_camera/, trigger_in/, pulse_in/
                    of the behaviour camera: classes of engine.behaviour.device
  drivers/led_switch/  LEDs of a Main that a Listener switches: classes of engine.ledswitch.LedSwitch
  drivers/exchange/, behaviour_board/
                    another program such as Bonsai, and a board with a clock of its own: classes of engine.triggers.outside
  drivers/patch/, electrodes/, lines/
                    of the ephys page: classes of engine.ephys.device
  drivers/amplifier/  amplifiers for patch clamp that tell their settings: classes of engine.ephys.amplifier.AmplifierDevice
  drivers/manipulator/  micromanipulators for pipettes and electrodes: classes of engine.manipulator.ManipulatorDevice
  drivers/piezo/     of a scan head: only what has to be entered, the scanner plays its voltage
  drivers/disk/      spinning disk units in front of a camera: classes of engine.confocal.device.Disk
  drivers/pinhole/   pinholes of a scan head: classes of engine.confocal.pinhole.Pinhole
  drivers/vr_screen/, vr_position/, vr_marker/  of the virtual reality: classes of engine.vr.device
  drivers/person_screen/, person_sound/  of the stimuli for a participant: classes of engine.person.device

A new driver is a new file here, called like the `driver` name of the one class in it. Nothing else has to be changed. Its `wiring` lists
what has to be entered for it at a setup (engine.device.Wire); catalogue.py and the window for a new setup go by that.
Only the files of the drivers that a setup needs are loaded, and each loads its maker's package when it opens a device.

The hardware of the lab is defined in devices/*.yaml: which driver a device needs and the settings that belong to
the device itself (sensor, line time, highest power). What has no program of its own (an LED, a sensor on an analog input) is
also a file there, with an `entry` that a setup gets in a list of its rig file. A rig file says under `hardware` for each kind:

  auto          the first defined device that answers (never a simulated one)
  <device>      this one, by the name of its file in devices/
  <driver>      this driver, with the settings of the rig file
  simulated     no hardware
  none          this setup has no such device. Only for the kinds in OPTIONAL

`hardware.usual_camera` names the camera that a setup with `camera: auto` normally has: it is tried first, and its
sensor is the one that is simulated and planned with until a camera has answered.

No Qt in here.
"""

from __future__ import annotations

import copy
import importlib
import pkgutil
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from ..engine import enforced, firstuse
from ..engine.config import DEFAULTS, OWN_SETUPS, REPO_ROOT, YAML_LOADER, private_folder

WIDEFIELD = ("camera", "board", "laser")
KINDS = ("camera", "board", "laser", "scanner", "digitizer", "detector", "imaging_laser", "power", "stage", "piezo", "power_meter", "lifetime",
         "analog_in", "ball", "analog_out", "modulation", "pulse_out", "sound_out", "valves", "patch", "amplifier", "electrodes", "lines", "manipulator",
         "vr_screen", "vr_position", "vr_marker", "behaviour_camera", "trigger_in", "pulse_in", "led_switch", "exchange", "behaviour_board", "commutator",
         "disk", "pinhole", "slm", "person_screen", "person_sound")
ENTRY_KINDS = ("led", "signal")  # not under `hardware`: they are an entry in a list of the rig file, led with or without a driver
KIND_NAMES = {"camera": "Camera", "board": "Board for triggers and lights", "laser": "Opto laser", "scanner": "Scanner",
              "digitizer": "Digitizer", "detector": "Detectors", "imaging_laser": "Imaging laser", "power": "Laser power control", "stage": "Stage", "piezo": "Piezo for the focus",
              "power_meter": "Power meter", "lifetime": "Photon timing unit (lifetimes)", "analog_in": "Board for the inputs", "ball": "Running sensor (ball or wheel)",
              "analog_out": "Board for the outputs", "modulation": "Board for lights in turn", "pulse_out": "Board for the stimulation",
              "sound_out": "Sound card for the stimulation", "valves": "Timed outputs", "patch": "Board for the patch clamp",
              "amplifier": "Patch clamp amplifier", "electrodes": "Board for the electrodes", "lines": "Board for the sync pulses",
              "manipulator": "Micromanipulator", "vr_screen": "Screen of the virtual reality",
              "vr_position": "Input for the position", "vr_marker": "Marker outputs",
              "behaviour_camera": "Behaviour camera", "trigger_in": "Input for the start signal",
              "pulse_in": "Inputs for copies of the stimulation", "led_switch": "Board that switches the LEDs of the Main",
              "exchange": "Exchange with another program", "behaviour_board": "Behaviour board with inputs", "commutator": "Commutator that turns with the head", "disk": "Spinning disk", "pinhole": "Pinhole of the scan head", "person_screen": "Screen or headset for a participant", "person_sound": "Sound for a participant", "slm": "Light modulator for holograms",
              "led": "Light source", "signal": "Signal"}
OPTIONAL = ("piezo", "lifetime", "pulse_out", "sound_out", "valves", "amplifier", "lines", "manipulator", "pulse_in", "led_switch", "exchange", "behaviour_board", "commutator", "disk", "pinhole", "slm", "person_screen", "person_sound")  # a setup is complete without them
OF_ONE_CAMERA = ("speed", "shutter", "start_delay_rows", "min_exposure_rows", "max_exposure_ms", "raw_columns", "frame_overhead_rows", "modes")  # not in every camera's file
DEVICE_FOLDER = REPO_ROOT / "devices"
SIMULATED = "simulated"
AUTO = "auto"
NONE = "none"


@dataclass(frozen=True)
class Device:
    """One file in devices/."""
    id: str
    name: str
    kind: str
    driver: str = ""  # may be empty for ENTRY_KINDS
    match: str = ""  # the device's own name must contain this
    automatic: bool = True  # False: cannot be recognised, only used when a rig file names it
    settings: dict = field(default_factory=dict)  # section -> values; 'camera' is the entry of this camera
    what: str = ""  # what it is for, in one sentence
    module: str = ""  # of a signal: the part of the setup that it comes from, for the filter of the page Channels
    tried: bool = False  # has pyRIS been used with a real one?
    electrodes: list = field(default_factory=list)  # of an amplifier for people: their places in the 10-20 system, in the order of its inputs
    entry: dict = field(default_factory=dict)  # of ENTRY_KINDS: {list of the rig file: the entry for it}
    details: dict = field(default_factory=dict)  # name -> value, from the maker's data sheet. Not what `settings` say already (drivers/details.py)
    limits: list = field(default_factory=list)  # in sentences: what it cannot do, or not with pyRIS
    source: str = ""  # address of the data sheet
    needs: list = field(default_factory=list)  # {words, kind, any: [devices or drivers]}: what only this model needs of the setup (drivers/needs.py)
    engines: list = field(default_factory=list)  # only for setups with one of these engines; empty: for all that have this kind

    @property
    def words(self) -> str:
        """Its name, as it is shown where a device is chosen."""
        return self.name if self.tried or not self.driver else f"{self.name} (untested)"


def optional(engine_hardware: dict, kind: str) -> bool:
    """Is a setup with these default devices complete without this kind? A pulsed laser is needed by a scan head, not by a camera."""
    return kind in OPTIONAL or engine_hardware.get(kind) == NONE


def kinds(cfg: dict) -> tuple:
    """The kinds of devices that this setup has."""
    return tuple(k for k in KINDS if cfg["hardware"].get(k, NONE) != NONE)


@lru_cache
def drivers(kind: str) -> tuple:
    """Names of the drivers in drivers/<kind>/. Nothing is loaded."""
    if kind not in (*KINDS, "led"):
        raise ValueError(f"There is no kind of device called {kind!r}.")
    return tuple(m.name for m in pkgutil.iter_modules([str(Path(__file__).parent / kind)]))


def load(kind: str, name: str) -> type:
    """The class of one driver."""
    module = importlib.import_module(f"{__name__}.{kind}.{name}")
    return next(c for c in vars(module).values() if isinstance(c, type) and c.__dict__.get("driver") == name)


@lru_cache
def title(kind: str, name: str) -> str:
    """What the driver calls its device, without loading it."""
    text = (Path(__file__).parent / kind / f"{name}.py").read_text(encoding="utf-8")
    found = re.search(rf'driver, title(?:, simulated)? = "{re.escape(name)}", "([^"]+)"', text)
    return found[1] if found else name


def devices(kind: str | None = None, folder: Path | None = None) -> dict:
    """Device id -> Device, sorted by id. folder: only what is in this one; else those of pyRIS, the signals of the Keller lab and those of the lab (own_devices)."""
    known = _read(Path(folder)) if folder else _with_own(DEVICE_FOLDER, DEVICE_FOLDER.parent / OWN_SETUPS / "devices", *own_folder())
    return {i: d for i, d in known.items() if kind in (None, d.kind)}


def own_folder() -> tuple[Path, int]:
    """Where a lab has devices and signals of its own, in files like those in devices/: pyris/devices in its lab-config. And when a file came or went there."""
    folder = private_folder() / "devices"
    try:
        return folder, folder.stat().st_mtime_ns
    except OSError:  # as in most labs
        return folder, 0


@lru_cache
def own_devices(folder: Path, changed: int) -> tuple[dict, list]:
    """(id -> Device, what is wrong in words) of own_folder(). A file that cannot be used is left out and told: it must not keep pyRIS from starting."""
    out, wrong = {}, []
    for p in sorted(folder.glob("*.yaml")) if changed else ():
        try:
            out[p.stem] = _device(p)
        except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError) as error:
            wrong.append(f"{p}: not used. {error}")
    return out, wrong


@lru_cache
def _with_own(folder: Path, keller: Path, own: Path, changed: int) -> dict:
    """The lab's file comes in place of the one of the same name in pyRIS."""
    return dict(sorted({**_read(folder), **_read(keller), **own_devices(own, changed)[0]}.items()))


@lru_cache
def _read(folder: Path) -> dict:
    """The files are read once: the program asks for the devices all the time."""
    return {p.stem: _device(p) for p in sorted(folder.glob("*.yaml"))}


def _device(p: Path) -> Device:
    data = yaml.load(p.read_text(encoding="utf-8"), Loader=YAML_LOADER)
    try:
        d = Device(id=p.stem, **data)
    except TypeError as error:
        raise ValueError(f"devices/{p.name}: {error}") from None
    if d.kind in ENTRY_KINDS:
        if len(d.entry) != 1 or d.kind == "signal" and d.driver:
            raise ValueError(f"devices/{p.name}: a {d.kind} has one entry for a list of the rig file"
                             f"{', and no driver' if d.kind == 'signal' else ''}.")
    elif d.kind not in KINDS:
        raise ValueError(f"devices/{p.name}: there is no kind of device called {d.kind!r}.")
    if (d.driver or d.kind in KINDS) and d.driver not in drivers(d.kind):
        raise ValueError(f"devices/{p.name}: there is no {d.kind} driver {d.driver!r}.")
    return d


def choices(kind: str, engine: str = "") -> list[tuple[str, str]]:
    """(value, words) for the settings. engine: of the setup; without it, devices for one engine only are left out."""
    from .catalogue import fits
    out = [(NONE, "None") if kind in OPTIONAL else (AUTO, "Found automatically"), (SIMULATED, "Simulated")]
    known = devices(kind).values()
    here = [d for d in known if (fits(d, engine) if engine else not d.engines)]
    elsewhere = {d.driver for d in known} - {d.driver for d in here}
    out += [(d.id, d.words) for d in here]
    return out + [(n, f"{n} (driver only, untested)") for n in drivers(kind) if n != SIMULATED and n not in elsewhere]


def is_simulated(cfg: dict, kind: str) -> bool:
    """With simulated devices everything is, but for another program: a workflow can be tried without any hardware."""
    return bool(cfg.get("_simulate")) and kind != "exchange" or cfg["hardware"][kind] == SIMULATED


def named(cfg: dict, kind: str) -> type:
    """The driver class of the device that the rig file names, also while it is simulated. What it can do is then the same."""
    return load(kind, _candidates({**cfg, "_simulate": False}, kind)[0][1])


def expected(cfg: dict, kind: str) -> str:
    """The device that is named, or usually there with 'auto', as far as the rig file says."""
    choice = cfg["hardware"][kind]
    return choice if choice != AUTO else cfg["hardware"].get(f"usual_{kind}", "")


def _candidates(cfg: dict, kind: str) -> list[tuple]:
    """(Device or None, driver name) to try, in this order."""
    choice, known = cfg["hardware"][kind], drivers(kind)
    defined, first = devices(kind), expected(cfg, kind)
    if choice == AUTO and first and first not in defined:
        raise ValueError(f"hardware.usual_{kind}: there is no device called {first!r}.")
    if is_simulated(cfg, kind):  # with the settings of the device it stands for, if the rig names one
        return [(defined.get(first), SIMULATED)]
    if choice == AUTO:
        return [(d, d.driver) for d in sorted(defined.values(), key=lambda d: d.id != first)
                if d.automatic or d.id == first]
    if choice in defined:
        return [(defined[choice], defined[choice].driver)]
    if choice in known:
        return [(None, choice)]
    raise ValueError(f"hardware.{kind}: there is no device or driver called {choice!r}.")


def possible(cfg: dict, kind: str) -> set[str]:
    """Names of the drivers that this setup may use for it. Empty: it has no such device, or the rig file is wrong."""
    try:
        return {driver for _, driver in _candidates(cfg, kind)}
    except ValueError:
        return set()


def each_stage(cfg: dict) -> list[dict]:
    """The settings of each controller that moves the stage, as if it were the only one: one, or with one for fine z alone (stage.z_device) two."""
    z = (cfg.get("stage") or {}).get("z_device")
    if not z or is_simulated(cfg, "stage"):
        return [cfg]
    first, second = copy.deepcopy(cfg), copy.deepcopy(cfg)
    for c, own in ((first, lambda a: a != "z_fine"), (second, lambda a: a == "z_fine")):
        c["stage"].update(z_device="", z_com_port="", axes={a: x if own(a) else {**x, "motor": None} for a, x in c["stage"]["axes"].items()})
    second["stage"]["com_port"] = cfg["stage"]["z_com_port"]
    second["hardware"]["stage"] = z
    second["_devices"] = {k: v for k, v in (cfg.get("_devices") or {}).items() if k != "stage"}
    return [first, second]


def untested(cfg: dict) -> dict:
    """Kind -> name of the devices that this setup uses and pyRIS has never run (no `tried: true` in their file). Not the simulated ones."""
    out = {}
    for kind in kinds(cfg):
        if is_simulated(cfg, kind) or kind == "laser" and not cfg["hardware"].get("opto", True):
            continue
        try:
            here = _candidates(cfg, kind)
        except ValueError:
            continue  # it says so itself when it is connected
        if not any(d is not None and d.tried for d, _ in here):
            d, driver = here[0] if here else (None, "")
            chosen = cfg["hardware"][kind] != AUTO or expected(cfg, kind) not in ("", AUTO)
            out[kind] = KIND_NAMES[kind].lower() if not (chosen and here) else d.name if d is not None else title(kind, driver)
    if cfg.get("lights") and not is_simulated(cfg, "modulation"):  # of the photometry, some with a laser that pyRIS sets
        lasers = [devices()[i] for light in cfg["lights"] if (i := light.get("device")) in devices()]
        if new := list(dict.fromkeys(d.name for d in lasers if not d.tried)):
            out["laser"] = ", ".join(new)
    for z in each_stage(cfg)[1:] if "stage" in kinds(cfg) else ():
        if name := untested(z).get("stage"):
            out["stage"] = ", ".join(dict.fromkeys((*filter(None, [out.get("stage")]), name)))
    used = {led["driver"] for led in cfg.get("leds") or [] if led.get("driver") and "board" in kinds(cfg) and not is_simulated(cfg, "board")}
    used -= {d.driver for d in devices("led").values() if d.tried}
    if used:
        out["led"] = ", ".join(title("led", name) for name in sorted(used))
    return out


def apply(cfg: dict, device_id: str, index: int = 0) -> None:
    """Put the settings that belong to a device into cfg. They win over the rig file, because they change with the
    device; only laser.max_power_mw is the lower one of the two."""
    d = devices().get(device_id)
    if d is None:
        return
    if d.kind == "camera" and "sensor" in d.settings:  # what a file does not name is as with most cameras, not as with the camera before
        cfg["sensor"].update(copy.deepcopy({key: DEFAULTS["sensor"][key] for key in OF_ONE_CAMERA}))
    for section, values in copy.deepcopy(d.settings).items():
        if section == "camera":
            cfg["cameras"][index].update(values)
            continue
        if section == "laser" and "max_power_mw" in values:
            values["max_power_mw"] = min(float(values["max_power_mw"]), float(cfg["laser"]["max_power_mw"]))
        cfg[section].update(values)
    enforced.hold(cfg, cfg.get("_enforced") or {})
    cfg.setdefault("_devices", {})[f"{d.kind} {index}" if d.kind == "camera" else d.kind] = d.id


def as_chosen(cfg: dict) -> dict:
    """A copy with the settings of all devices that are chosen, as the setup will have them. In the window for a new setup they are not in cfg yet."""
    cfg = copy.deepcopy(cfg)
    for kind, name in list(cfg["hardware"].items()):
        if isinstance(name, str) and name in devices() and devices()[name].kind == kind:
            apply(cfg, name)
    return cfg


def led_source(cfg: dict, j: int):
    """The current source of LED j, not yet opened, or None if it is set by hand. Simulated together with the board."""
    name = cfg["leds"][j].get("driver")
    if not name:
        return None
    if name not in drivers("led"):
        raise ValueError(f"there is no LED driver called {name!r}")
    return load("led", SIMULATED if is_simulated(cfg, "board") else name)(cfg["leds"][j])


def fixed_settings(cfg: dict) -> dict:
    """(section, key) or ("cameras", index, key) -> name of the device in use that sets it."""
    out, known = {}, devices()
    for slot, device_id in (cfg.get("_devices") or {}).items():
        d = known.get(device_id)
        for section, values in (d.settings if d else {}).items():
            for key in values:
                if (section, key) == ("laser", "max_power_mw"):
                    continue  # the rig may set a lower one
                path = ("cameras", int(slot.split()[1]), key) if section == "camera" else (section, key)
                out[path] = d.name
    return out


def _copy(value):
    """A copy of settings that other threads may change now: the devices of a setup are opened at the same time, while the engine still enters what
    it works out. deepcopy() fails when a key is added meanwhile; dict() and list() of these copy in one piece."""
    if type(value) is dict:
        return {key: _copy(v) for key, v in dict(value).items()}
    if type(value) is list:
        return [_copy(v) for v in list(value)]
    return copy.deepcopy(value)


def connect(cfg: dict, kind: str, index: int = 0, **links):
    """Open the device that the rig file asks for. Returns (driver object, what its open() gave, device id or "").
    With 'auto' the defined devices are tried one after the other. RuntimeError with the reasons if none opens."""
    if kind == "stage" and len(each_stage(cfg)) > 1:
        from .two_stages import TwoStages
        dev = TwoStages(cfg, **links)
        return dev, dev.open(), dev.first
    problems = []
    for d, driver in _candidates(cfg, kind):
        cls = load(kind, driver)
        own = _copy(cfg)
        if d is not None:
            apply(own, d.id, index)
        dev = cls(own, index, **links) if kind == "camera" else cls(own, **links)
        if d is not None and not cls.simulated:
            dev.match = d.match
        if not cls.simulated:
            dev.first_use = firstuse.limit(own, kind, driver, d)
        try:
            return dev, dev.open(), d.id if d is not None else ""
        except Exception as error:
            problems.append((d.name if d is not None else cls.title, str(error)))
            try:
                dev.close()
            except Exception:
                pass
    if len(problems) == 1:
        raise RuntimeError(problems[0][1])
    raise RuntimeError(f"no {kind} found. " + "; ".join(f"{n}: {e}" for n, e in problems) if problems
                       else f"no {kind} is defined in devices/")
