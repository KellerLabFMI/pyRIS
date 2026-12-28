"""Setups as one zip file, for a laboratory with the same hardware: without what is private here, and brought in there under names of its own. No Qt.

  pyris-setups.yaml                     that it is such a file, and which setups are in it
  lab.yaml                              only if all setups are shared: the devices and the standard file formats of the lab
  <setup>/rig.yaml                      devices, wiring and start values, as in rigs/
  <setup>/<part or unit>/rig.yaml       the same for what else belongs to the setup
  <setup>/optics.yaml                   filters and dyes

A section of the settings is only shared if it is named in SHARED, so one that a later version adds stays here until somebody has decided about it
(tests/test_setupzip.py asks). Inside these sections clean() leaves out what is PRIVATE or MEASURED, every text that looks like a path, an address or a mail
address, and puts "(private)" in place of the names of the computers, servers and users that this pyRIS knows. Comments, notes and to-do lists are never read.

The file may come from a stranger. So clean() is used again for what comes in, a value needs the form of the setting here, and nothing is unpacked to the disk.
What was brought in is a setup of the start window (newrig.py) that nobody has confirmed: simulated devices only, until its own ports and measured values are
entered and somebody at the setup has said that the wiring was checked. A limit is only taken if it is stricter than that of a new setup.
"""

from __future__ import annotations

import copy
import getpass
import io
import math
import re
import shutil
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .. import rigs as rigs_mod
from ..drivers import AUTO, NONE, SIMULATED, catalogue, devices, drivers
from . import config, lab_shared, labformats, lightpath, machines, newrig, users
from .config import REPO_ROOT, _merge, complete, defaults, kind_of, load_config, read_yaml, setup_id
from .savefile import read_bytes, write_bytes, write_text
from .twophoton.settings import with_piezo
from .userzip import LONG, MANY, _parse

ABOUT, LAB = "pyris-setups.yaml", "lab.yaml"
MOST_FILES, MOST_FILE, MOST_ALL = 500, 1_000_000, 20_000_000  # bytes, unpacked
HIDDEN = "(private)"

# what a setup is made of: devices, how they are wired, which machine has them, and values to start with
SHARED = frozenset("""
rig hardware auxrec vr ephys behaviour follows started_by file_ending
cameras sensor leds led_limits board shutters extra_outputs stim_lines splitter disk focus imaging_laser power galvo laser
scan scanner mems lens flicker digitizer alazar pinhole slm detector detectors second_laser stage piezo averaging drift lifetime power_meter
analog_in channels events trigger valves pulse_out sound_out led_switch harp microcontroller bpod ced
ball outputs screen position marker
patch amplifier command manipulator pulse_outputs electrodes neuropixels spikegadgets intan blackrock onix brainflow lsl lines sync stimulator tetrode_drive reference
commutator modulation lights photometry camera genicam exposures stimulation exposure_ms
acquisition stim""".split())
# what belongs to a user, an experiment or this laboratory
STAYS = frozenset("""
save_folder camera_folders save_folders records_folder stack_id_folder test_stack_id_folder stack_id_first current_stack_id_file mouse_folder mouse_folder_local
mouse_folder_keep_days test_mouse_folder ephys_folders lost_frames_folder file_prefix raw_ending nwb min_free_disk_gb optics_file vr_controller_file vr_stimulus_file
stimulus_file session_info display simulation storage save saved_lifetimes traces calibration brain psf zseries cells stack3d hologram iris focus_finder frap fret
stim_modules own_events own_signals behaviour_events lick_training recorder bonsai labjack mcc brainvision person person_stimuli
feedback flow_gain perturbation playback protocol seal closed_loop event_detectors
fiber miniscope tracking training stimulus stripes gratings own_gratings screen_gratings patches wall_patches sparse_noise lfm tunnel tunnel_2d""".split())

_RIG = ("title", "engine", "room", "setup", "machines", "machine", "beside", "page", "called", "computers_of")  # of the section rig
_ONLY = {"stim": ("added",)}  # of these sections only this
# never leaves this computer, wherever it stands
PRIVATE = re.compile(r"(^|_)(serial|serials|address|folder|folders|library|bitfile|signature|network|password|token|computers?|aliases|notes)(_|$)"
                     r"|(^|_)(file|path|com_port|serial_port|ip_port|usb_path)$|^(stream|source_id|other_info|markers)$")
_PRIVATE_AT = ("harp.port", "microcontroller.port", "bpod.port", "ball.resource", "lens.resource", "camera.name", "brainflow.commands",
               "neuropixels.basestation", "neuropixels.calibration")  # the serial number of a OneBox, the folder of a probe
_OF_CAMERA = re.compile(r"Address|Serial|IP|MAC|Mac|ID|Name|Password|Subnet|Gateway|User")  # in the names of genicam.settings, as in GevPersistentIPAddress=167772161
# found out at the devices of this laboratory: wrong at any other one
MEASURED = ("power.zero_deg", "power.zero_v", "power.full_v", "power.mw_at_full", "power.counts_per_deg", "second_laser.zero_v", "second_laser.full_v", "second_laser.mw_at_full",
            "laser.zero_v", "laser.full_v", "laser.mw_at_full", "laser.analog_v_per_mw", "piezo.um_per_v", "piezo.um_per_v_estimate", "piezo.more_volts", "focus.um_per_v", "focus.zero_v",
            "acquisition.piezo_amplitude_v", "acquisition.piezo_offset_v", "scanner.resonant_amplitude_v", "scanner.galvo_delay_lines", "lens.curve", "lens.lowest_v", "lens.highest_v",
            "stage.axes.*.min", "stage.axes.*.max", "slm.efficiency", "slm.z_scale", "slm.two_pi_level", "detectors.*.by_hand", "detectors.*.lowest_v", "detectors.*.highest_v",
            "digitizer.cosine", "digitizer.sine", "digitizer.data_scaling", "digitizer.startup_delay", "lifetime.calibration", "lifetime.shift_us", "manipulator.approach_deg",
            "manipulator.approach_x", "mems.*", "stim_lines.tdcs.ma_per_v",
            "stimulator.limit_ua", "stimulator.limit_nc", "power.max_one_photon_mw", "power_meter.sensor_max_mw", "disk.max_rpm")  # limits without which nothing goes on: said anew
_ADDRESS = re.compile(r"\\\\|//|\b[A-Za-z]:[\\/]|^~|(^|\s)/(home|Users|mnt|media|srv|data|opt|var|tmp|etc|Volumes)\b|\b\d{1,3}(\.\d{1,3}){3}\b|\S@\S+\.\w"
                      r"|\b([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b|\bUSB\d*::|^COM\d+$|(\b[0-9a-f]{1,4}:){4}|\b[0-9a-f]{1,4}::[0-9a-f]|\b[\w-]+\.(ch|com|org|net|edu|gov|eu|de|fr|it|at|uk|us|cn|jp)\b|\bwww\.|\.(local|lan)\b", re.IGNORECASE)
_MOST = re.compile(r"(^|_)(max|limit|limits|most|highest|longest|deepest|fastest)(_|$)|^volts_at_100$")
_UNIT = re.compile(r"_(nm|um|mm|cm|mw|mv|v|ma|ua|ms|us|s|hz|c|deg|percent)$")
_LEAST = re.compile(r"^min_")
WHY = {"private": "Private", "measured": "Measured at your devices", "stays": "Belongs to a user, an experiment or your lab"}


@dataclass(frozen=True)
class Group:
    """A setup as somebody would give it away: its Main with everything that belongs to it."""
    id: str
    title: str
    room: str
    rigs: tuple  # names of the folders in rigs/, the Main first
    own: bool  # entered in this lab: made in the start window, or with private settings here
    elsewhere: tuple = ()  # machines whose settings are only on their own computer


@dataclass
class Bundle:
    files: dict = field(default_factory=dict)  # "<setup>/vrcontrol/rig.yaml" -> its settings
    lab: dict = field(default_factory=dict)
    left: list = field(default_factory=list)  # (kind of WHY, where, what), in words
    missing: dict = field(default_factory=dict)  # "<setup>/vrcontrol" -> settings in words that the other lab enters or measures itself

    @property
    def setups(self) -> list[str]:
        return list(dict.fromkeys(name.split("/")[0] for name in self.files))

    def main_of(self, setup: str) -> dict:
        return self.files.get(f"{setup}/rig.yaml") or {}

    def text(self, name: str) -> str:
        return yaml.dump(self.lab if name == LAB else self.files[name], Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=130)


class _Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


# ------------------------------------------------------------------ what there is
def groups(known: dict | None = None) -> list[Group]:
    """All setups on this computer. Something that two setups have in common, such as electrodes that are carried around, belongs to both."""
    known, out, placed = known or rigs_mod.rigs(), [], set()

    def all_of(names: list) -> tuple:
        for name in names:  # grows meanwhile
            names += [n for n in known[name].linked if n in known and not known[n].is_part and n not in names]
        return tuple(names)

    def own(names) -> bool:
        return any(known[n].made or not known[n].missing for n in names)
    for s in rigs_mod.setups().values():
        names = all_of([m.opens for m in s.machines if m.opens in known])
        if names:
            out.append(Group(s.id, s.title, s.room, names, own(names), tuple(m.words for m in s.machines if m.opens not in known)))
            placed.update(names)
    for r in known.values():
        if r.id not in placed and not r.is_part:
            names = all_of([r.id])
            out.append(Group(r.id, r.title or r.id, "", names, own(names)))
    return out


def files_of(rig) -> list[Path]:
    """The rig files in the folder of a setup, that of the setup first."""
    folder = rig.path.parent
    return [rig.path, *config.rig_files(folder), *config.rig_files(folder, "*/*/rig.yaml")]


# ------------------------------------------------------------------ what is taken out
def _is(path: tuple, patterns) -> bool:
    return any(len(parts := p.split(".")) == len(path) and all(a in ("*", str(b)) for a, b in zip(parts, path)) for p in patterns)


def names_here(known: dict | None = None) -> set[str]:
    """Names that say who this laboratory is: computers, servers, users, serial numbers. No text that is shared may have one of them."""
    known = known or rigs_mod.rigs()
    out = {newrig.host(), *(c for r in known.values() for c in r.computers)}
    try:
        out.add(getpass.getuser())
    except (OSError, KeyError, ImportError):
        pass
    out.update(users.names(users.folder()))
    private = config.private_folder() / "rigs"
    texts = [read_yaml(_lab_file()), *(read_yaml(p) for p in sorted(private.glob("*/rig.yaml")))] + [load_config(f, session=False) for r in known.values() if not r.is_part for f in files_of(r)]

    def look(at, key: str = "") -> None:
        for k, v in at.items() if isinstance(at, dict) else enumerate(at) if isinstance(at, list) else ():
            if isinstance(v, (dict, list)):
                look(v, k if isinstance(k, str) else key)
            elif v and re.search(r"(^|_)serials?(_|$)|serial_number", k if isinstance(k, str) else key):
                out.add(str(v))
            elif isinstance(v, str) and (server := re.match(r"[\\/]{2}([^\\/]+)", v)):
                out.update((server[1], server[1].split(".")[0]))
            elif isinstance(v, str) and k in ("experimenter", "experimenters"):
                out.add(v)
    for text in texts:
        look(text)
    return {w for n in out if len(w := str(n).strip()) >= 3}


def _hide(names):
    """A function that takes these names out of a text."""
    found = re.compile("|".join(rf"(?<![^\W_]){re.escape(n)}(?![^\W_])" for n in sorted(names, key=len, reverse=True)), re.IGNORECASE) if names else None
    usual = {v for engine in rigs_mod.ENGINES for _, v in _leaves(defaults(engine)) if isinstance(v, str)} | {"aux", "imaging", "main"}  # words of the program, also if a user is called so
    return (lambda text: text if text in usual else found.sub(HIDDEN, text)) if found else (lambda text: text)


_GONE = object()


def clean(cfg: dict, hide=lambda text: text) -> tuple[dict, list]:
    """(what of these settings may be shared, [(kind of WHY, setting, its value)] of what is left out). hide: takes private names out of a text."""
    left = []

    def gone(why: str, path: tuple, value):
        left.append((why, path, value))
        return _GONE

    def take(value, path: tuple):
        key = next((str(p) for p in reversed(path) if isinstance(p, str)), "")
        if (PRIVATE.search(key) or _is(path, _PRIVATE_AT)) and path != ("rig", "computers_of"):
            return gone("private", path, value)
        if _is(path, MEASURED):
            return gone("measured", path, value)
        if isinstance(value, dict):
            if path in (("rig",), ("stim",)):
                value = {k: v for k, v in value.items() if k in (_RIG if path == ("rig",) else _ONLY["stim"])}
            return {hide(k) if isinstance(k, str) else k: new for k, v in value.items()
                    if (new := take(v, (*path, k))) is not _GONE and not (isinstance(k, str) and _ADDRESS.search(k)) and (new != {} or v == {})}
        if isinstance(value, list):  # the other entries keep their places
            blank = {k: 0 if k == "serial" else None if isinstance(v, (int, float)) or v is None else "" for e in value if isinstance(e, dict) for k, v in e.items()}
            out = []
            for i, v in enumerate(value):
                new = take(v, (*path, i))
                if path == ("genicam", "settings") and _OF_CAMERA.search(str(v).split("=")[0]):
                    gone("private", path, v)
                    continue
                if isinstance(v, dict) and new is not _GONE:
                    new = {k: new.get(k, blank[k]) if k in v and not isinstance(v[k], (dict, list)) else new.get(k) for k in v if k in new or not isinstance(v[k], (dict, list))}
                out.append("" if new is _GONE else new)
            return out
        if isinstance(value, str):
            if _ADDRESS.search(value):
                return gone("private", path, value)
            if path[0] == "hardware" or path == ("rig", "engine"):
                return value
            if (new := hide(value)) != value:
                gone("private", path, value)
            return new
        return value
    out = {}
    for section, value in cfg.items():
        if str(section).startswith("_"):
            continue
        if section not in SHARED:
            gone("stays", (section,), value)
        elif (new := take(value, (section,))) is not _GONE and (new != {} or section == "rig"):
            out[section] = new
    return out, left


# ------------------------------------------------------------------ writing
def _entered(path: Path) -> dict:
    """The settings of a rig file with those of the Settings page and the lab, as a setup of the start window: a line that nobody has entered, and that belongs to
    no device of this setup, is empty."""
    cfg = load_config(path, session=False)
    out = copy.deepcopy({k: v for k, v in cfg.items() if not k.startswith("_") or k == "_lab_formats"})
    catalogue.blank(out)
    said = {}
    for file in (config.whole_setup(path), path):
        if file is not None:
            said = _merge(_merge(said, read_yaml(file)), config.read_private(file))
    said = _merge(said, read_yaml(path.with_name("settings.yaml")))
    _enter(out, {k: v for k, v in said.items() if k in SHARED and k in cfg})
    for p in catalogue.places(cfg):
        if (value := p.value(cfg)) is not None:
            newrig._put(out, p.path, value)
    for kind, name in out["hardware"].items():  # a rig file that was written by hand can name a driver instead of the device
        if name not in devices() and len(those := [d.id for d in devices(kind).values() if d.driver == name]) == 1:
            out["hardware"][kind] = those[0]
    if "piezo" in out["hardware"] and with_piezo(cfg) and not cfg["rig"].get("made_in_pyris"):  # there its output says that there is one, in a new setup the device
        out["hardware"]["piezo"] = "voltage-piezo"
    rig = newrig.rig_file(out)  # what differs from the program, and here also from a new setup
    rig = _merge({k: v for k, v in newrig._difference(out, newrig.empty(cfg["rig"].get("engine", "widefield"))).items() if k in SHARED and v != {}}, rig)
    for key in ("ready", "computers", "made_in_pyris"):  # said anew where it is brought in
        rig["rig"].pop(key, None)
    return {k: rig[k] for k in ("rig", "hardware")} | rig


def collect(chosen: list[Group], known: dict | None = None, whole: bool = False, more=()) -> Bundle:
    """What would be in the file, and what not. whole: all setups of the lab are shared, so what holds for all of them goes along. more: other words that
    stay here, such as the name of the lab. ValueError if a file is damaged."""
    known = known or rigs_mod.rigs()
    out, hide = Bundle(), _hide(names_here(known) | {w for m in more if (w := m.strip())})
    names = list(dict.fromkeys(n for g in chosen for n in g.rigs))
    called = {n: n if hide(n) == n else f"setup-{i + 1}" for i, n in enumerate(names)}
    links = {link for n in names for link in known[n].linked if link not in called and link in known and not known[link].is_part}
    for name in names:
        for file in files_of(known[name]):
            inside = file.parent.relative_to(known[name].path.parent).as_posix()
            place = "/".join(p for p in (called[name], "" if inside == "." else inside) if p)
            cfg, left = clean(_rename(_entered(file), called), hide)
            if config.whole_setup(file):  # its room and machines are said once, in the file above
                cfg["rig"] = {k: v for k, v in cfg["rig"].items() if k in ("title", "engine")}
            usual = newrig.empty(cfg["rig"].get("engine", "widefield"))
            for why, path, value in left:
                if _said(value) and value != _at(usual, path):
                    out.left.append((why, place, _words(path)))
                    if why != "stays" and hide(words := _words(path)) == words and _PLAIN.fullmatch(words):
                        out.missing.setdefault(place, []).append(words)
            out.files[f"{place}/rig.yaml"] = cfg
            if config.shipped(optics := file.with_name("optics.yaml")).exists():
                data, less = _optics(read_yaml(optics), hide)
                out.files[f"{place}/optics.yaml"] = data
                out.left += [("private" if what == "notes" else "stays", place, what) for what in less]
    out.left += [("stays", g.id, f"{words} of {g.title}: its settings are on its own computer. Share them there") for g in chosen for words in g.elsewhere]
    out.left += [("stays", "", f"the connection to {n}, which is not chosen") for n in sorted(links)]
    if whole:
        lab = read_yaml(_lab_file())
        out.lab = {k: v for k in ("devices", "formats") if (v := lab.get(k))}
    out.left = list(dict.fromkeys(out.left))
    return out


def _enter(at, said) -> None:
    """said in the place of what is there, entry by entry also in lists."""
    for k, v in said.items() if isinstance(said, dict) else enumerate(said):
        if isinstance(v, dict) and isinstance(there := at.get(k) if isinstance(at, dict) else at[k], dict) or \
                isinstance(v, list) and isinstance(there := at.get(k) if isinstance(at, dict) else at[k], list) and len(v) == len(there):
            _enter(there, v)
        else:
            at[k] = copy.deepcopy(v)


def _said(value) -> bool:
    """Somebody has entered something."""
    return value not in ("", None, 0, [], {})


def _at(cfg, path: tuple):
    try:
        for key in path:
            cfg = cfg[key]
    except (KeyError, IndexError, TypeError):
        return None
    return cfg


def _leaves(at, path: tuple = ()):
    """(path, value) of everything in these sections but what is in lists."""
    for k, v in at.items():
        yield from _leaves(v, (*path, k)) if isinstance(v, dict) and v else [((*path, k), v)]


def _words(path: tuple) -> str:
    return " ".join(str(p + 1) if isinstance(p, int) else str(p) for p in path).replace("_", " ")


def _optics(data: dict, hide) -> tuple[dict, list]:
    """The microscopes with their filters. Notes and spectra that somebody has read in stay here."""
    left, out = [], {}

    def take(value):
        if isinstance(value, dict):
            if value.get("notes"):
                left.append("notes")
            return {k: take(v) for k, v in value.items() if k != "notes"} | ({"notes": ""} if "notes" in value else {})
        if isinstance(value, list):
            return [take(v) for v in value]
        return ("" if _ADDRESS.search(value) else hide(value)) if isinstance(value, str) else value
    for key, value in data.items():
        if key in ("microscopes", "current"):
            out[key] = take(value)
        elif value and key != "sample":  # the sample is that of the example, or of the experiment
            left.append(f"optics: {str(key).replace('_', ' ')}")
    return out, left


def write_zip(bundle: Bundle, file: Path) -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(ABOUT, "# Setups for pyRIS, https://github.com/KellerLabFMI/pyRIS. To use them: start window, Share setups, Import setups.\n"
                   + yaml.safe_dump({"pyris_setups": 1, "setups": bundle.setups, "to_enter": bundle.missing}, sort_keys=False))
        for name in (*([LAB] if bundle.lab else []), *bundle.files):
            z.writestr(name, bundle.text(name))
    write_bytes(file, out.getvalue())


# ------------------------------------------------------------------ reading
def _plain(value):
    """ValueError if there is anything in it but plain values of a sensible size."""
    if isinstance(value, dict) and len(value) <= MANY:
        return {_plain(k) if isinstance(k, (str, int)) else _no(): _plain(v) for k, v in value.items()}
    if isinstance(value, list) and len(value) <= MANY:
        return [_plain(v) for v in value]
    if value is None or isinstance(value, bool) or isinstance(value, str) and len(value) <= LONG or \
            isinstance(value, (int, float)) and math.isfinite(value) and abs(value) <= 1e12:
        return value
    return _no()


def _no():
    raise ValueError("It is no plain setting.")


_PLAIN = re.compile(r"[\w .-]{1,100}")  # the name of a setting in words
_PLACE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*(?:/[A-Za-z0-9-]{1,40}){0,2}/(?:rig|optics)\.yaml")


def read(file: Path) -> Bundle:
    """ValueError, in words, if it is not such a file. Everything in it is looked at again, as if it had never been cleaned."""
    out, total, damaged, told = Bundle(), 0, [], None
    try:
        with zipfile.ZipFile(file) as z:
            entries = {e.filename: e for e in z.infolist()}
            if ABOUT not in entries or len(z.infolist()) > MOST_FILES:
                raise ValueError("There are no setups for pyRIS in this file.")
            for name, entry in sorted(entries.items(), key=lambda e: (e[0] != ABOUT, e[0].count("/"), not e[0].endswith("rig.yaml"), e[0].split("/"))):
                if name not in (ABOUT, LAB) and not _PLACE.fullmatch(name) or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    out.left.append(("stays", "", f"{name[:80]}: not part of a setup"))
                    continue
                with z.open(entry) as f:
                    text = f.read(MOST_FILE + 1)  # what the zip says about the size may be wrong
                total += len(text)
                if len(text) > MOST_FILE or total > MOST_ALL:
                    raise ValueError("The files in it are too large for setups.")
                try:
                    data = _parse(text)
                    if name == ABOUT:
                        if data.get("pyris_setups") != 1:
                            raise ValueError
                        told = data.get("to_enter")
                    elif name == LAB:
                        out.lab = _lab(data)
                    elif name.endswith("/optics.yaml"):
                        out.files[name] = _filters(_optics(_plain(data), lambda t: t)[0])
                    else:
                        out.files[name] = _checked(data, name, out.left)
                        to_enter(out, name.removesuffix("/rig.yaml"))  # the window asks for it
                except (ValueError, yaml.YAMLError, RecursionError, KeyError, TypeError, AttributeError, IndexError):
                    if name == ABOUT:
                        raise ValueError("This file has no setups for this pyRIS, or was made by a newer one. Update pyRIS here first.") from None
                    damaged.append(name)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, RuntimeError, EOFError, zlib.error) as error:
        raise ValueError(f"The zip file cannot be read: {error}") from None
    for name in damaged:
        if name.endswith("rig.yaml"):
            out.files = {n: d for n, d in out.files.items() if not n.startswith(name.removesuffix("rig.yaml"))}
        else:
            out.files.pop(name, None)
        out.left.append(("stays", name, "this pyRIS cannot use it"))
    for name in list(out.files):  # a part without its setup, or in one that has no such parts
        above = name.split("/")[:-1]
        if any(f"{'/'.join(above[:i])}/rig.yaml" not in out.files for i in range(1, len(above) + 1)):
            del out.files[name]
            out.left.append(("stays", name, "its setup is not in this file, or has no such part"))
    for place, words in told.items() if isinstance(told, dict) else ():
        if f"{place}/rig.yaml" in out.files and isinstance(words, list):
            out.missing[place] = [w for w in words[:200] if isinstance(w, str) and _PLAIN.fullmatch(w)]
    if not out.files:
        raise ValueError("There is no setup in this file that this pyRIS can use.")
    return out


def _filters(data: dict) -> dict:
    """The microscopes of an optics.yaml. ValueError if the Optics page could not show them."""
    found = data["microscopes"]
    if not isinstance(found, list) or not found or data.get("current") not in [m["name"] for m in found]:
        raise ValueError
    for m in found:
        for c in m.get("components") or []:
            if not isinstance(c["name"], str) or not all(isinstance(v, (int, float)) for band in c.get("bands") or [] for v in (band[0], band[1])):
                raise ValueError
        if not all(isinstance(p, dict) for p in (m.get("camera_paths") or {}).values()) or not isinstance(m.get("led_filters") or {}, dict):
            raise ValueError
    return {k: data[k] for k in ("current", "microscopes")}


def _lab(data: dict) -> dict:
    out, known = {}, devices()
    if isinstance(data.get("devices"), list) and (names := [d for d in data["devices"] if isinstance(d, str) and d in known]):
        out["devices"] = names
    if isinstance(data.get("formats"), dict):
        labformats.settings({"formats": data["formats"]})  # ValueError
        out["formats"] = _plain(data["formats"])
    return out


def _checked(data: dict, name: str, left: list) -> dict:
    """The settings of one file, as far as they have the form of those here."""
    place, (data, less) = name.removesuffix("/rig.yaml"), clean(_plain(data))
    left += [(why, place, _words(path)) for why, path, value in less if _said(value)]
    rig = data["rig"]
    engine = rig.get("engine", "widefield")
    if engine not in rigs_mod.ENGINES or not all(isinstance(rig.get(k, ""), (str, type(None))) for k in _RIG if k not in ("machines", "machine")):
        raise ValueError
    if rig.get("beside") not in (None, lightpath.SHARED, lightpath.SEPARATE):
        raise ValueError
    here = newrig.empty(engine)
    for path, usual in _leaves(defaults(engine)):  # what is entered there is a list, or a number, also while it is empty
        if (now := _at(here, path)) in (None, "") and usual not in (None, "") and type(usual) is not type(now):
            newrig._put(here, path, [] if isinstance(usual, list) else None)
    out = {k: v if k == catalogue.EXTRA else _fit(v, here.get(k), (k,), place, left) for k, v in data.items() if (k in here or k == catalogue.EXTRA) and k not in ("rig", "hardware")}
    own = out.get(catalogue.EXTRA) or {}
    if not isinstance(own, dict) or not all(v is None or isinstance(v, dict) and all(isinstance(v.get(k), str) for k in ("name", "line")) for v in own.values()):
        raise ValueError
    for key in ("cameras", "leds", "detectors", "channels", "lights", "shutters"):
        if not all(isinstance(e, dict) for e in out.get(key, [])):
            raise ValueError
    known, chosen = devices(), {}
    for kind, value in (data.get("hardware") or {}).items():
        now = here["hardware"].get(kind)
        if kind not in here["hardware"] and kind not in catalogue.engine_kinds(engine):
            continue
        if isinstance(now, bool) or kind == "opto_from":
            chosen[kind] = value if type(value) is type(now) and (isinstance(now, bool) or value in config.STIM_FROM) else now
        elif value in (AUTO, NONE, SIMULATED) or value == "" == now or value in known or kind in catalogue.engine_kinds(engine) and value in drivers(kind):
            chosen[kind] = value
        else:
            left.append(("stays", place, f"{catalogue.kind_name(kind)} {value}: this pyRIS does not have this device. Choose one with Change setup"))
    for led in out.get("leds", []):
        if led.get("driver") and led["driver"] not in drivers("led"):
            led["driver"] = ""
    return {"rig": {k: v for k, v in rig.items() if v is not None}, "hardware": chosen, **out}


_NUMBERS = ("channels.*.per_volt", "command.pa_per_v", "command.mv_per_v")  # empty: the amplifier says it


def _fit(new, here, path: tuple, place: str, left: list):
    """new in the form of here; what has another one stays as here. Of a limit the stricter one counts."""
    if isinstance(here, dict) and here:
        if not isinstance(new, dict):
            return here
        more = {k: v for k, v in new.items() if k not in here and isinstance(v, dict) and all(isinstance(line, str) for line in v.values())} if path == ("stim_lines",) else {}  # own modules of the stimulation
        return {k: _fit(new[k], v, (*path, k), place, left) if k in new else v for k, v in here.items()} | more
    number = isinstance(here, (int, float)) and not isinstance(here, bool)
    if new is None and (here is None or number and _is(path, _NUMBERS)):
        return new
    if here is None:  # nothing entered, and the program does not say what it expects
        kinds = (int, float) if _UNIT.search(str(path[-1])) else (str, int, float)
        return new if all(isinstance(v, kinds) for v in (new if isinstance(new, list) else [new])) else here
    if not isinstance(new, (int, float) if number else type(here)) or isinstance(new, bool) != isinstance(here, bool):
        return here
    key = str(path[-1])
    if isinstance(here, list) and here and isinstance(here[0], dict) and isinstance(new, list):
        return [{**e, **{k: _fit(e[k], here[0][k], (*path, i, k), place, left) for k in e if k in here[0]}} if isinstance(e, dict) else e for i, e in enumerate(new)]
    strict = new
    if _MOST.search(key) and not key.endswith("_nm"):
        if number:
            strict = min(new, here)
        elif isinstance(here, list) and len(here) == 2 == len(new) and all(isinstance(v, (int, float)) for v in (*here, *new)):
            strict = [max(new[0], here[0]), min(new[1], here[1])]
    elif _LEAST.search(key) and number and not key.endswith("_nm"):
        strict = max(new, here)
    if strict != new:
        left.append(("stays", place, f"{_words(path)}: {new} in the file, {strict} is used. It is a limit, and only a stricter one is taken over"))
    return strict


# ------------------------------------------------------------------ other names
def _rename(cfg: dict, names: dict) -> dict:
    """The setups that this file names, under their new names. One that is not among them is taken out: here it could be another setup."""
    cfg = copy.deepcopy(cfg)
    for key in rigs_mod.LINKS + ("follows",):
        if isinstance(cfg.get(key), dict):
            cfg[key] = {names[n]: v if key != "follows" else names.get(v, v) for n, v in cfg[key].items() if n in names and isinstance(v, str)}
    if cfg.get("started_by") not in (None, "", "here"):
        cfg["started_by"] = names.get(cfg["started_by"], "")
    rig = cfg["rig"]

    def opens(entries) -> dict:
        return {k: {**e, "opens": names.get(e.get("opens"), "")} if isinstance(e, dict) else e for k, e in entries.items()}
    if isinstance(rig.get("machines"), dict):
        rig["machines"] = opens(rig["machines"])
    if isinstance(own := rig.get("machine"), dict):
        if own.get("of") in names:
            own["of"] = names[own["of"]]
            own["others"] = opens(own["others"] if isinstance(own.get("others"), dict) else {})
        else:
            del rig["machine"]
    if "computers_of" in rig:
        if rig["computers_of"] in names:
            rig["computers_of"] = names[rig["computers_of"]]
        else:
            del rig["computers_of"]
    return cfg


def free_names(bundle: Bundle, folder: Path | None = None) -> dict:
    """setup in the file -> a name that is free here: its own, or with a number."""
    folder, out = Path(folder or rigs_mod.RIG_FOLDER), {}
    for name in bundle.setups:
        out[name] = next(n for n in (name, *(f"{name[:36]}-{i}" for i in range(2, 1000))) if n not in out.values() and not config.shipped(folder / n).exists())
    return out


def names_problem(names: dict, folder: Path | None = None) -> str:
    """Why the setups cannot get these names, or an empty text."""
    wanted = [n for n in names.values() if n]
    if not wanted:
        return "Choose at least one setup."
    if twice := next((n for n in wanted if wanted.count(n) > 1), ""):
        return f"Two setups would be called {twice}. Give each its own name."
    return next(filter(None, (newrig.check_name(n, Path(folder or rigs_mod.RIG_FOLDER)) for n in wanted)), "")


# ------------------------------------------------------------------ bringing it in
def to_enter(bundle: Bundle, place: str) -> list[str]:
    """The one list of what this setup, or part of one, still needs here: its own ports and serial numbers, and what is measured at its devices."""
    data = bundle.files[f"{place}/rig.yaml"]
    cfg = complete(_merge(newrig.empty(data["rig"].get("engine", "widefield")), data))
    empty = [p for p in catalogue.places(cfg) if p.value(cfg) is None and (p.needed or p.wire.kind in ("com", "visa", "serial", "file"))]
    said = {_words(p.path) for p in empty}
    return list(dict.fromkeys([p.label + ("" if p.needed else " (if there is one)") for p in empty] + [w for w in bundle.missing.get(place, []) if w not in said]))


def bring(bundle: Bundle, names: dict, rooms: dict | None = None) -> list[str]:
    """Makes the setups. names: setup in the file -> its name here, empty: left out. rooms: setup in the file -> its room here. Gives the names here. If one
    cannot be used, ValueError, and none is made."""
    if problem := names_problem(names):
        raise ValueError(problem)
    names, folder, done = {k: v for k, v in names.items() if v}, rigs_mod.RIG_FOLDER, []
    try:
        for file, data in bundle.files.items():
            setup, *inside, kind = file.split("/")
            if setup not in names:
                continue
            path = folder.joinpath(names[setup], *inside, kind)
            if not inside and kind == "rig.yaml":
                path.parent.mkdir()  # never into one that is there
                done.append(path.parent)
            if kind == "optics.yaml":
                write_text(path, bundle.text(file))
                continue
            data = _rename(data, names)
            rig = data["rig"]
            if not inside and rooms and rooms.get(setup) and "room" in rig:
                rig["room"] = rooms[setup]
            if isinstance(rig.get("machine"), dict) and rooms and rooms.get(setup):
                rig["machine"]["room"] = rooms[setup]
            cfg = complete(_merge(newrig.empty(rig.get("engine", "widefield")), data))
            cfg["rig"].update(computers=[], ready=False, made_in_pyris=True)
            newrig.write(path, cfg)
            _tell_todo(path.with_name("TODO.md"), to_enter(bundle, "/".join((setup, *inside))))
        for d in done:
            for path in (d / "rig.yaml", *sorted(d.glob("*/rig.yaml")), *sorted(d.glob("*/*/rig.yaml"))):
                newrig.not_ready(load_config(path))
        rigs_mod.rigs(), rigs_mod.setups()  # as the start window reads them
    except Exception as error:  # a file from elsewhere: whatever is wrong with it, nothing of it stays
        for d in done:
            shutil.rmtree(d, ignore_errors=True)
        if isinstance(error, OSError):
            raise
        raise ValueError(f"These setups cannot be used here: {error}") from error
    return [d.name for d in done]


def _tell_todo(file: Path, left: list[str]) -> None:
    lines = ["", "## From another laboratory", "", "The lines, ports and start values above are those of that laboratory. Check each of them at your setup before the hardware is used."]
    if left:
        lines += ["", "Private to that laboratory, so to be entered or measured here if it is needed:", "", *(f"- [ ] {what}" for what in dict.fromkeys(left))]
    write_text(file, file.read_text(encoding="utf-8").rstrip("\n") + "\n" + "\n".join([*lines, ""]))


# ------------------------------------------------------------------ what holds for the whole laboratory
def _lab_file() -> Path:
    return config.private_folder() / "rigs" / "lab.yaml"


def lab_new(bundle: Bundle) -> list[str]:
    """What of the lab.yaml in the file can be taken over: only what the lab-config here does not say yet. Empty without a lab-config."""
    if not config.private_folder().is_dir():
        return []
    here = read_yaml(_lab_file())
    return [k for k in bundle.lab if k not in here]


def bring_lab(bundle: Bundle) -> None:
    """Adds this at the end of lab.yaml in the lab-config, whose comments stay. OSError or ValueError if it cannot be written."""
    if not (new := {k: bundle.lab[k] for k in lab_new(bundle)}):
        return
    file = _lab_file()
    there = lab_shared.original_file(file)
    before = lab_shared.within(lab_shared.PRESSED_S, lambda: read_bytes(there) if there.exists() else None)
    text = (before or b"").decode("utf-8")
    if set(new) & set(yaml.safe_load(text) or {}):
        raise ValueError(f"{there} has these entries by now. Look at it, and add by hand what is missing.")
    text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + "# From the setups of another laboratory\n" + yaml.dump(new, Dumper=_Dumper, sort_keys=False, allow_unicode=True)
    lab_shared.write(file, text, before)
