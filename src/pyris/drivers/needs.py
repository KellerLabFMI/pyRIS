"""What a device needs from the other devices, settings and rates of a setup, for the window for a new setup. It says what is missing; it refuses nothing.

Told in three places, and a new device brings its own:
  OF_KIND    here: what every device of this kind needs. A new kind of device needs an entry, also if it is empty
  needs      of the driver class: a tuple of engine.device.Need, for all devices of this driver
  needs      in the file of the device in devices/: what only this model needs, as a list of {words, kind, any}: any of these devices or drivers is enough
For NI boards of a known model also what ni_models.py says about the task."""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..engine.config import has_opto
from ..engine.device import Need
from ..engine.ephys.settings import of_person
from ..engine.laser import shortest_pulse_us
from ..engine.twophoton import beam
from ..engine.twophoton.opto import turn_round
from ..engine.twophoton.settings import VISIBLE_NM, photons
from ..engine.twophoton.scan import GALVOS, LASER, MEMS, RESONANT, by_laser, make_plan
from . import NONE, SIMULATED, as_chosen, catalogue, devices, load, ni_models


@dataclass(frozen=True)
class Missing:
    kind: str  # of the device that needs something
    device: str  # its file in devices/, or its driver
    title: str
    words: str  # what is necessary
    where: str = ""  # kind of device that would bring it
    fix: tuple = ()  # see Need
    board: str = ""  # model of the NI board that does not fit; the words then say why


# ------------------------------------------------------------------ what is there
def is_there(cfg: dict, kind: str) -> bool:
    """A device of this kind is chosen."""
    return cfg["hardware"].get(kind) not in (None, "", SIMULATED, NONE, False)


def driver_of(cfg: dict, kind: str) -> type | None:
    """The class of the chosen driver. None: not chosen, or found automatically."""
    name = cfg["hardware"].get(kind) if is_there(cfg, kind) else None
    if name in devices():
        name = devices()[name].driver
    try:
        return load(kind, name) if name else None
    except ModuleNotFoundError:  # auto
        return None


def value(cfg: dict, kind: str, section: str, key: str):
    """A setting as the chosen device of this kind brings it, else as it is entered."""
    device = devices().get(cfg["hardware"].get(kind) or "")
    return ((device.settings.get(section) or {}) if device else {}).get(key, cfg[section].get(key))


def chosen(kind: str):
    return lambda cfg, beside: is_there(cfg, kind)


def _records_person(cfg, beside=()) -> bool:
    return of_person(cfg)


def moved_by(*mirrors):
    """The scanner has mirrors of one of these kinds."""
    return lambda cfg, beside: (scanner := driver_of(cfg, "scanner")) is not None and bool(set(scanner.mirrors) & set(mirrors))


def wired(*ways: str):
    """The analog inputs are measured in one of these ways."""
    return lambda cfg, beside: cfg["analog_in"]["terminal"] in ways


def program(engine: str):
    """This computer has such a program too."""
    return lambda cfg, beside: any(other["rig"]["engine"] == engine for other in beside)


def _same_mirrors(cfg, beside) -> bool:
    scanner, digitizer = driver_of(cfg, "scanner"), driver_of(cfg, "digitizer")
    return scanner is not None and digitizer is not None and bool(set(scanner.mirrors) & set(digitizer.mirrors))


def free_output(cfg, beside=()) -> bool:
    """The board that moves the mirrors has an output beside theirs, as far as its model is known."""
    digitizer = devices().get(cfg["hardware"].get("digitizer") or "")
    board = ni_models.of_device(digitizer, cfg) or ni_models.of_device(devices().get(cfg["hardware"].get("scanner") or ""), cfg)
    return board is None or board.ao is None or board.ao > 2


def shutter(cfg, beside=()) -> bool:
    """pyRIS can close a shutter: that of the chosen laser, or one at the scanner. True without a laser, which is said by itself."""
    if cfg["rig"]["engine"] != "twophoton" or not is_there(cfg, "imaging_laser") or cfg["scanner"]["shutter_line"]:
        return True
    laser = driver_of(cfg, "imaging_laser")
    return laser is None or laser.has_shutter(as_chosen(cfg)["imaging_laser"])


SHUTTER = Need("A shutter that pyRIS can close: the plate lets all the light through while it finds its zero. This laser gives none, so enter the shutter line of the scanner "
               "on the next page.", shutter)


def one_photon(cfg, beside=()) -> bool:
    """The imaging laser has a wavelength below 750 nm, or it is not known."""
    if not is_there(cfg, "imaging_laser"):
        return True
    laser = as_chosen(cfg)["imaging_laser"]
    alone = laser.get("fixed_nm") or laser.get("nm")
    if not getattr(driver_of(cfg, "imaging_laser"), "talks", True):
        return not alone or float(alone) <= 750
    return float(laser["max_nm"]) <= 750


def dims_with_mirrors(cfg, beside=()) -> bool:
    """The power control follows a voltage, so a board can play it together with the mirrors."""
    return bool(getattr(driver_of(cfg, "power"), "with_mirrors", False))


def beam_words(cfg) -> str:
    """Why the modulator of the imaging laser cannot be switched together with the mirrors, or an empty text. Only of what is chosen and entered by now."""
    cfg = as_chosen(cfg)
    if not is_there(cfg, "scanner") or not is_there(cfg, "power") or not cfg["scanner"]["device"] and cfg["scan"]["mirrors"] != MEMS:
        return ""
    if _same_beam(cfg) and cfg["scan"]["mirrors"] != GALVOS:  # said for the laser
        return ""
    return beam.why_not(cfg)


def switches_beam(cfg, beside=()) -> bool:
    return not beam_words(cfg)


def _same_beam(cfg) -> bool:
    """The stimulation is done with the imaging laser itself."""
    return beam.same_beam(as_chosen(cfg))


def _own_laser(cfg, beside=()) -> bool:
    return is_there(cfg, "laser") and not _same_beam(cfg)


def _is(engine: str):
    return lambda cfg: cfg["rig"]["engine"] == engine


def _between_lines(cfg) -> tuple[float, float]:
    """µs: (light for the opto laser between two lines, the shortest that the laser can do). (inf, 0) if its light is not cut like that."""
    cfg = as_chosen(cfg)
    if not is_there(cfg, "scanner") or not cfg["acquisition"]["opto_turn_round"] or cfg["scan"]["mirrors"] == MEMS or cfg["laser"].get("gate") == "modulator":
        return math.inf, 0.0
    line_hz = make_plan(cfg).line_rate_hz
    try:
        return turn_round(cfg, line_hz)[1], shortest_pulse_us(cfg["laser"])
    except ValueError:
        return 0.0, shortest_pulse_us(cfg["laser"])


def _three_photons(cfg) -> bool:
    return _is("twophoton")(cfg) and is_there(cfg, "scanner") and is_there(cfg, "digitizer") and photons(as_chosen(cfg)) == 3


def _visible(cfg) -> bool:
    """A laser of one wavelength whose light excites with one photon."""
    if not _is("twophoton")(cfg) or not is_there(cfg, "imaging_laser") or getattr(driver_of(cfg, "imaging_laser"), "talks", True):
        return False
    return 0 < float(as_chosen(cfg)["imaging_laser"].get("fixed_nm") or 0) < VISIBLE_NM


def _visible_words(cfg) -> str:
    return f"Excitation with one photon: light of {float(as_chosen(cfg)['imaging_laser']['fixed_nm']):g} nm does that. A pinhole is possible, but not necessary."


def _reads_pulses(cfg, beside=()) -> bool:
    """The detectors are read once for each pulse of the laser."""
    return _clock_could(cfg) and by_laser(as_chosen(cfg))


def _clock_could(cfg) -> bool:
    cfg, digitizer = as_chosen(cfg), driver_of(cfg, "digitizer")
    return cfg["scan"]["mirrors"] == GALVOS and digitizer is not None and digitizer.reads_pulses


def _pulse_words(cfg) -> str:
    return ("Detectors that are read once for each pulse of this laser: with only a few pulses in a pixel, inputs that run on their own miss most of the light."
            + ("" if _clock_could(cfg) else " That takes two galvos, and the detectors on the NI board that moves them or on a card of AlazarTech that reads each pulse."))


def _light_fits(cfg, beside=()) -> bool:
    light, least = _between_lines(cfg)
    return light >= least


def _light_words(cfg) -> str:
    light, least = _between_lines(cfg)
    return (f"More time between the lines: this laser needs {least:g} µs of light at once, and between two lines of this scanner there are {light:.0f} µs. Take a laser that switches "
            "faster, or let it shine also while lines are recorded, which gives stripes in the images (Stim page).")


def _head_tells(cfg, beside) -> bool:
    camera = devices().get(cfg["hardware"].get("camera") or "")
    return camera is not None and bool(camera.settings.get("camera", {}).get("scope", {}).get("head_orientation"))


def _with_camera(cfg) -> bool:
    return "leds" in cfg and "camera" in cfg["hardware"]


def _laser_light(cfg, beside=()) -> bool:
    """One of the light sources is a laser. It is a device of its own beside its entry in the list."""
    return any(led.get("laser") for led in cfg.get("leds") or [])


DIGITIZER = {RESONANT: "an FPGA digitizer or a card of AlazarTech", MEMS: "detectors on the analog inputs of the NI board that moves the mirrors"}
DIGITIZER[GALVOS] = f"{DIGITIZER[MEMS]}, or for a laser with few pulses a card of AlazarTech that reads each pulse"
SCANNER = {RESONANT: "a resonant scanner", GALVOS: "two galvos", MEMS: "a MEMS mirror"}


def _digitizer_words(cfg) -> str:
    return f"A digitizer that fits these mirrors: {DIGITIZER[driver_of(cfg, 'scanner').mirrors[0]]}."


def _scanner_words(cfg) -> str:
    return f"A scanner that fits this digitizer: {' or '.join(SCANNER[m] for m in driver_of(cfg, 'digitizer').mirrors)}."


# ------------------------------------------------------------------ what every device of a kind needs
OF_KIND = {
    "camera": (Need("A board that starts its frames, or follows them, and switches the lights.", chosen("board"), "board", applies=lambda cfg: not _is("miniscope")(cfg)),
               Need("A board that follows its frames, or No board if nothing else records along.", chosen("board"), "board", applies=_is("miniscope"))),
    "board": (Need("A camera whose frames it starts or follows.", chosen("camera"), "camera"),),
    "laser": (Need("A board that gives its pulses and moves its galvos.", chosen("board"), "board", applies=lambda cfg: "board" in cfg["hardware"]),
              Need("A resonant scanner or two galvos: with a MEMS mirror pyRIS gives no opto pulses yet.", moved_by(RESONANT, GALVOS), "scanner",
                   applies=lambda cfg: _is("twophoton")(cfg) and not _same_beam(cfg)),
              Need(_light_words, _light_fits, "laser", applies=lambda cfg: _is("twophoton")(cfg) and not _same_beam(cfg))),
    "slm": (Need("A stimulation laser of its own, whose beam it splits: the beam of the imaging laser cannot go over it.", _own_laser, "laser"),),
    "led": (Need("An imaging laser, whose light it is.", chosen("imaging_laser"), "imaging_laser", applies=lambda cfg: _laser_light(cfg)),
            Need("A board that switches it.", chosen("board"), "board", applies=lambda cfg: "board" in cfg["hardware"] and not _is("miniscope")(cfg)),),  # its own LED
    "signal": (Need("A board with analog inputs that records it.", lambda cfg, beside: any(is_there(cfg, k) for k in ("analog_in", "patch")), "analog_in",
                    applies=lambda cfg: "analog_in" in cfg["hardware"]),),
    "scanner": (Need(_digitizer_words, _same_mirrors, "digitizer", applies=lambda cfg: driver_of(cfg, "scanner") is not None),),
    "digitizer": (Need(_scanner_words, _same_mirrors, "scanner", applies=lambda cfg: driver_of(cfg, "digitizer") is not None),
                  Need("Detectors, whose signals it takes.", chosen("detector"), "detector")),
    "detector": (Need("A digitizer that takes its signals.", chosen("digitizer"), "digitizer"),),
    "imaging_laser": (Need("A power control: pyRIS keeps the power at the sample below its limit with it.", chosen("power"), "power", applies=_is("twophoton")),
                      Need("A scanner: its shutter line keeps the light away from the sample.", chosen("scanner"), "scanner", applies=_is("twophoton")),
                      Need(_visible_words, lambda cfg, beside: photons(as_chosen(cfg)) == 1, "imaging_laser", applies=_visible,
                           fix=(("imaging_laser", "photons"), 1, "Set one photon")),
                      Need(_pulse_words, _reads_pulses, "digitizer", applies=lambda cfg: _three_photons(cfg) and not _clock_could(cfg)),
                      Need(_pulse_words, _reads_pulses, "digitizer", applies=lambda cfg: _three_photons(cfg) and _clock_could(cfg),
                           fix=(("digitizer", "clock"), LASER, "Read them with the pulses")),
                      Need("The light source \"Laser as the light of a camera\": pyRIS opens the shutter only for a run with this light.", _laser_light, "led", applies=_with_camera)),
    "power": (Need("An imaging laser, whose light it dims.", chosen("imaging_laser"), "imaging_laser"),),
    "stage": (),
    "piezo": (Need("A resonant scanner or two galvos, whose board gives its voltage: a head with a MEMS mirror has a focus lens instead.", moved_by(RESONANT, GALVOS), "scanner"),
              Need("A third analog output on the board that moves the mirrors, for its voltage: this model has only two.", free_output, "digitizer")),
    "lifetime": (Need("A resonant scanner: pyRIS measures lifetimes only with one.", moved_by(RESONANT), "scanner"),
                 Need("Detectors that count single photons.", chosen("detector"), "detector"),
                 Need("A pulsed laser, whose pulses start its clock.", chosen("imaging_laser"), "imaging_laser")),
    "pinhole": (Need("A scanner: a pinhole works only for light that came back over the mirrors.", chosen("scanner"), "scanner"),
                Need("Detectors behind it.", chosen("detector"), "detector")),
    "disk": (Need("A camera that takes the image behind the disk.", chosen("camera"), "camera"),
             Need("A light source.", lambda cfg, beside: bool(cfg.get("leds")), "led")),
    "power_meter": (),
    "analog_in": (Need("A board that switches the lights in turn: without it the signal of each light cannot be told.", chosen("modulation"), "modulation",
                       applies=_is("photometry")),),
    "modulation": (Need("A board that records the detector.", chosen("analog_in"), "analog_in"),),
    "ball": (Need("Outputs for the speed: from there it goes to the auxiliary recorder and the virtual reality.", chosen("analog_out"), "analog_out"),),
    "analog_out": (Need("A running sensor, whose speed it gives.", chosen("ball"), "ball"),),
    "pulse_out": (Need("The board with the recorded inputs: the auxiliary recorder does not run without it.", chosen("analog_in"), "analog_in"),),
    "sound_out": (Need("The board with the recorded inputs: the auxiliary recorder does not run without it.", chosen("analog_in"), "analog_in"),),
    "valves": (Need("The board with the recorded inputs: the auxiliary recorder does not run without it.", chosen("analog_in"), "analog_in"),),
    "led_switch": (),
    "exchange": (Need("The board with the recorded inputs: the auxiliary recorder does not run without it.", chosen("analog_in"), "analog_in"),),
    "behaviour_board": (Need("The board with the recorded inputs: the auxiliary recorder does not run without it.", chosen("analog_in"), "analog_in"),),
    "patch": (),
    "amplifier": (Need("A board that records its signals and gives its command.", chosen("patch"), "patch"),),
    "electrodes": (),
    "lines": (Need("A board for electrodes, beside which it reads the start trigger.", chosen("electrodes"), "electrodes"),),
    "manipulator": (),
    "person_screen": (Need("An amplifier for the EEG of a person: the stimuli go along with its recordings.", _records_person, "electrodes"),),
    "person_sound": (Need("An amplifier for the EEG of a person: the stimuli go along with its recordings.", _records_person, "electrodes"),),
    "vr_screen": (Need("The position from the VR controller: without it the picture stands still.", chosen("vr_position"), "vr_position"),),
    "vr_position": (Need("A screen that shows the virtual reality.", chosen("vr_screen"), "vr_screen"),),
    "vr_marker": (Need("A screen, whose pictures it marks.", chosen("vr_screen"), "vr_screen"),),
    "behaviour_camera": (Need("A start signal: images are saved while it is high.", chosen("trigger_in"), "trigger_in"),),
    "trigger_in": (Need("A camera that it starts.", chosen("behaviour_camera"), "behaviour_camera"),),
    "pulse_in": (Need("A camera, beside whose images it is saved.", chosen("behaviour_camera"), "behaviour_camera"),),
    "commutator": (Need("A miniscope with a sensor for the orientation of the head, which the commutator follows.", _head_tells, "camera"),),
}


# ------------------------------------------------------------------ what is missing
def _picked(cfg: dict):
    """(kind, name in the rig file, Device or None, driver) of what is chosen."""
    for kind in catalogue.present(cfg):
        if is_there(cfg, kind):
            name = cfg["hardware"][kind]
            d = devices().get(name)
            yield kind, name, d, d.driver if d else name
    for led in cfg.get("leds") or []:
        name = catalogue.light(led)
        yield "led", str(led.get("name") or name), devices().get(name), led.get("driver") or ""
    if "analog_in" in cfg["hardware"] and cfg.get("channels"):
        yield "signal", "Signals", None, ""


def needs_of(kind: str, driver: str, device=None) -> list[Need]:
    try:
        own = load(kind, driver).needs if driver else ()
    except ModuleNotFoundError:  # auto
        own = ()
    model = [Need(n["words"], _any_of(n["kind"], n["any"]), n["kind"]) for n in (device.needs if device else ())]
    return [*OF_KIND[kind], *own, *model]


def _any_of(kind: str, names):
    def met(cfg, beside):
        name = cfg["hardware"].get(kind)
        return name in names or name in devices() and devices()[name].driver in names
    return met


def missing(cfg: dict, beside=()) -> list[Missing]:
    """What the chosen devices need and do not have. beside: the settings of the other programs on this computer."""
    out = []
    for kind, name, device, driver in _picked(cfg):
        title = device.name if device and kind != "led" else name
        for need in needs_of(kind, driver, device):
            if (need.applies is None or need.applies(cfg)) and not need.met(cfg, beside):
                out.append(Missing(kind, name, title, need.words(cfg) if callable(need.words) else need.words, need.kind, need.fix))
        board = ni_models.of_device(device, cfg)
        if board and has_all(cfg, kind):
            out += [Missing(kind, name, title, words, board=board.model) for words in ni_models.against(board, kind, driver, cfg).cannot]
    return list(dict.fromkeys(out))


def has_all(cfg: dict, kind: str) -> bool:
    """Whether a camera has triggers, for example, only counts once there is one."""
    return kind != "board" or is_there(cfg, "camera") or has_opto(cfg)
