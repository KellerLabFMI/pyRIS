"""Settings page: a side list of sections; each section is a form with Restore defaults, Cancel and
Apply. Applied sections are kept in settings.yaml of the setup (merged over its rig.yaml at start);
rig.yaml and its comments are not touched. Device settings take effect after a restart."""

from __future__ import annotations

import copy
import re

from PySide6 import QtCore, QtWidgets

from ..drivers import catalogue, choices, devices, drivers, fixed_settings, named
from ..engine import enforced, labformats, newrig, nwb
from ..engine.config import (START_OUT, camera_modes, complete, defaults, has_opto, installed_cameras, line_time_us, prefix_problem, save_overrides,
                             top_count, usual_mode)
from ..engine.endings import SETTINGS, raw_ending
from ..engine.profiles import not_kept, not_saved
from ..engine.splitter import LAYOUTS
from . import clean_up, lab_lock, settings_tips, tables, theme
from .ephys_traces import SETTING as EPHYS_FOLDERS
from .pages import Room

RESTART = "Takes effect after restarting the program (devices are opened at start)."
LIVE = "Takes effect when applied."
NO_LIMIT = ("No limit: a recording is one file, however long it is. A file that is larger than the memory of the analysis PC may not open "
            "there: the lab's MATLAB reader for .wid files refuses it. Lost frames are then only judged at the end of the recording. "
            "The free disk space is checked as before.")
GOES_ON = "A longer recording goes on in a new file with its own stack ID, without a gap."
WIDE = ("bool", "not", "modes")  # fields that take both columns
NO_LASER = {"name": "", "wavelength_nm": None, "com_port": ""}  # of one laser only
NO_CAMERA = {"serial": 0, "interface": "", "fan_speed": "", "temperature_c": ""}  # of one camera only
_FROM_NM = re.compile(r"LED \d+( \d+)?|led\d+(-\d+)?")  # a name that is only the wavelength, with a number if another LED has it too


def _get(cfg, path):
    v = cfg
    for k in path:
        v = v[k]
    return v


def _set(cfg, path, value):
    v = cfg
    for k in path[:-1]:
        v = v[k]
    v[path[-1]] = value



class _Field:
    """One input bound to a config path."""

    def __init__(self, path, label, kind="text", options=None, lo=None, hi=None, decimals=2, suffix="", tip="", warning="", off=None,
                 empty="not known"):
        """kind "not": a tick box for a setting that is off with the tick, and on while nothing was entered. warning: a line below a tick box.
        off: {value: why} of a choice: shown, but it cannot be chosen. empty: what a number means that is not entered."""
        self.path, self.label, self.kind = path, label, kind
        self.options = options or []
        self.tip, self.warning = tip or settings_tips.tip(path), warning
        self.new_row, self.box = kind == "light", None  # box: its cell on the page; hidden while it does not apply
        if kind in ("bool", "not"):
            w = QtWidgets.QCheckBox(label)
        elif kind in ("choice", "light"):  # light: the LED's device, which fills the fields of that LED
            w = QtWidgets.QComboBox()
            for opt in self.options:
                if isinstance(opt, tuple):
                    w.addItem(opt[1], opt[0])
                else:
                    w.addItem(str(opt), opt)
            for value, why in (off or {}).items():
                i = w.findData(value)
                w.model().item(i).setEnabled(False)
                w.setItemData(i, why, QtCore.Qt.ItemDataRole.ToolTipRole)
        elif kind == "int":
            w = QtWidgets.QSpinBox()
            w.setRange(int(lo if lo is not None else 0), int(hi if hi is not None else 2_000_000_000))
            if suffix:
                w.setSuffix(suffix)
        elif kind == "number":  # may be empty
            w = QtWidgets.QLineEdit()
            w.setPlaceholderText(empty)
        elif kind == "float":
            w = QtWidgets.QDoubleSpinBox()
            w.setRange(float(lo if lo is not None else 0), float(hi if hi is not None else 1e9))
            w.setDecimals(decimals)
            if suffix:
                w.setSuffix(suffix)
        else:  # text, list (comma separated), pair (two floats), points (pairs with ; between them)
            w = QtWidgets.QLineEdit()
        if self.tip:
            w.setToolTip(self.tip)
        self.widget = w

    def load(self, cfg):
        self.show(_get(cfg, self.path))

    def show(self, v):
        w = self.widget
        if self.kind == "bool":
            w.setChecked(bool(v))
        elif self.kind == "not":
            w.setChecked(v is False)
        elif self.kind == "light":
            w.setCurrentIndex(w.findData(catalogue.light(v)))
        elif self.kind == "choice":
            i = w.findData(v)
            w.setPlaceholderText("" if i >= 0 or v in (None, "") else f"{v}: not in this list")
            w.setCurrentIndex(i)  # -1: empty, never another choice than the one that counts
        elif self.kind == "int":
            w.setValue(int(v or 0))
        elif self.kind == "float":
            w.setValue(float(v or 0))
        elif self.kind == "points":
            w.setText("; ".join(f"{a:g} {b:g}" for a, b in v or []))
        elif self.kind in ("list", "pair"):
            w.setText(", ".join(str(x) for x in (v or [])))
        else:
            w.setText("" if v is None else str(v))

    def value(self):
        w = self.widget
        if self.kind == "bool":
            return w.isChecked()
        if self.kind == "not":
            return not w.isChecked()
        if self.kind in ("choice", "light"):
            return w.currentData()
        if self.kind in ("int", "float"):
            return w.value()
        if self.kind == "number":
            try:
                return float(w.text()) if w.text().strip() else None
            except ValueError:
                raise ValueError(f"{self.label}: {w.text()} is not a number") from None
        if self.kind == "list":
            return [x.strip() for x in w.text().split(",") if x.strip()]
        if self.kind == "points":
            try:
                points = [[float(x) for x in part.replace(",", " ").split()] for part in w.text().split(";") if part.strip()]
            except ValueError:
                points = [[]]
            if any(len(p) != 2 for p in points):
                raise ValueError(f"{self.label}: give pairs of numbers with ; between them, for example 0 240; 5 105; 10 0")
            return points
        if self.kind == "pair":
            parts = [float(x) for x in w.text().replace(";", ",").split(",") if x.strip()]
            if len(parts) != 2:
                raise ValueError(f"{self.label}: give two numbers, x, y")
            return parts
        return w.text().strip()

    def cell(self):
        if self.warning:
            box = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(box)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(self.widget)
            self.status = theme.Status("warning", self.warning)
            lay.addWidget(self.status)
            return box
        self.box = self.widget if self.kind in ("bool", "not") else theme.form_field(self.label, self.widget)
        return self.box

    def say(self, label: str) -> None:
        """Other words above it, for what is only known while the program runs. Of a field with a label above, once it is on its page."""
        self.box.layout().itemAt(0).widget().setText(label)


def file_limit(without: str = NO_LIMIT, longer: str = GOES_ON) -> list[_Field]:
    """The two fields of the longest file, the same for every kind of recording. SettingsPage says below the tick box what they do. without: what
    follows if there is no limit. longer: what happens to a recording that is longer."""
    box = _Field(("storage", "limit_file"), "Limit the length of a file", "bool", warning=" ",
                 tip="On: a long recording is divided into several files. Off: it is one file, however long it is.")
    box.without, box.longer = without, longer
    return [box, _Field(("storage", "max_file_min"), "Longest file", "float", lo=0.1, hi=1440, decimals=1, suffix=" min", tip=longer)]


def own_ending(cfg: dict, usual: str) -> list[_Field]:
    """The field for another ending of the raw files, beside that of the prefix. Only for setups that were made in the start window: the programs of the lab
    that read its recordings look for the usual endings, so its setups do not have it. A rig file can always say raw_ending."""
    if not (cfg.get("rig") or {}).get("made_in_pyris"):
        return []
    field = _Field(("raw_ending",), "Ending of the raw files",
                   tip=f"Letters and digits, for example raw. Empty: {usual[1:]}. Keep the settings file ({SETTINGS[usual]}) beside each file: by "
                       "it the data viewer finds them" + (". Images straight in NWB end in .nwb" if usual in (".wid", ".bin") else f". Other programs may need {usual}"))
    field.widget.setPlaceholderText(usual[1:])
    field.usual = usual
    return [field]


def nwb_file(cfg: dict) -> list[_Field]:
    """Not for a page or a Listener: there it depends on the program with the images. Hidden for now: only a profile that has it switched on shows it, so that
    it can be switched off."""
    return [] if not nwb.can(cfg) or not cfg["nwb"] else [_Field(("nwb",), "Make an NWB file of each recording, after it", "bool",
                  tip="One file with the whole recording, which programs of other laboratories can open. It is made after the recording; the raw "
                      "files stay, so it needs up to twice the space")]


def record_nwb(cfg: dict, raw: str) -> list[_Field]:
    """raw: the endings of the usual files. Hidden like nwb_file."""
    return [] if not cfg["storage"].get("record_nwb") else [_Field(("storage", "record_nwb"), "Record images straight into NWB", "bool",
                  tip=f"One file per channel, for example S1-T350001_ch525.nwb, with its settings inside, instead of {raw}. It is as fast.")]


class CameraModes(_Field):
    """What the maker of the camera lets one choose (sensor.modes in its file in devices/): a list or a number for each, and below them what the choice means.
    Made anew when the page is shown, because the camera that answers can be another one than the setup expects."""

    def __init__(self):
        super().__init__(("sensor", "chosen"), "Modes of the camera")
        self.kind = "modes"
        self.widget = QtWidgets.QWidget()
        self.lay = QtWidgets.QGridLayout(self.widget)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setHorizontalSpacing(10)
        self.lay.setVerticalSpacing(10)
        for k in (0, 1):
            self.lay.setColumnStretch(k, 1)
        self.boxes, self.modes, self.cfg = {}, {}, {"sensor": {}}
        self.status = theme.Status("idle", " ")

    def cell(self):
        self.box = self.widget
        return self.box

    def load(self, cfg):
        self.cfg = cfg
        modes, now = cfg["sensor"].get("modes") or {}, camera_modes(cfg)
        if modes != self.modes:
            self.modes = modes
            self.lay.removeWidget(self.status)
            while self.lay.count():
                self.lay.takeAt(0).widget().deleteLater()
            self.boxes = {}
            for k, (what, of) in enumerate(modes.items()):
                if "number" in of:
                    w = QtWidgets.QDoubleSpinBox()
                    w.setRange(of["lo"], of["hi"])
                    w.setDecimals(of.get("decimals", 1))
                    w.setSuffix(f" {of['unit']}" if of.get("unit") else "")
                    w.valueChanged.connect(self._say)
                else:
                    w = QtWidgets.QComboBox()
                    w.addItems(list(of))
                    w.currentIndexChanged.connect(self._say)
                w.setToolTip(f"{what}, as the maker of the camera calls it. What the choice means is said below")
                self.boxes[what] = w
                self.lay.addWidget(theme.form_field(what, w), k // 2, k % 2)
            self.lay.addWidget(self.status, len(modes), 0, 1, 2)
        for what, w in self.boxes.items():
            w.setCurrentText(now[what]) if isinstance(w, QtWidgets.QComboBox) else w.setValue(now[what])
        self._say()

    def _now(self) -> dict:
        return {what: w.currentText() if isinstance(w, QtWidgets.QComboBox) else w.value() for what, w in self.boxes.items()}

    def value(self) -> dict:
        """Also what is as usual if it was chosen before: a rig file may say something else."""
        before = self.cfg["sensor"].get("chosen") or {}
        return {**before, **{what: mode for what, mode in self._now().items() if what in before or mode != usual_mode(self.modes[what])}}

    def _say(self, *_):
        if not self.boxes:
            self.status.set("idle", "pyRIS knows only one mode of this camera.")
            return
        now = self._now()
        cfg = {**self.cfg, "sensor": {**self.cfg["sensor"], "chosen": now}}
        notes = [note for what, of in self.modes.items() if (note := of.get("note") if "number" in of else (of[now[what]] or {}).get("note"))]
        self.status.set("idle", " ".join([f"A row is read in {line_time_us(cfg):g} µs, and a pixel is full at {top_count(cfg):,} counts.", *notes]))


def volumes(cfg: dict) -> list[tuple]:
    """Focus steps and image splitter: for setups that were made with pyRIS, and wherever one is entered in the rig file. Others keep the settings that they had."""
    if not ((cfg.get("rig") or {}).get("made_in_pyris") or cfg["focus"]["analog_line"] or cfg["splitter"]["layout"] != "none"):
        return []
    return [
        ("Focus steps", ("focus",), RESTART, [
            _Field(("focus", "analog_line"), "Output of the board for a tunable lens or a piezo (e.g. ao2; empty: none)",
                   tip="It gives the controller a voltage for each plane of a volume. Without a run it has the voltage of 0 µm."),
            _Field(("focus", "name"), "Name"),
            _Field(("focus", "um_per_v"), "Movement of the focus for 1 V (µm)", "number", tip="Measured at the sample. With a minus sign if more volts focus less deep."),
            _Field(("focus", "zero_v"), "Voltage at 0 µm", "float", lo=-10, hi=10, decimals=3, suffix=" V",
                   tip="The output goes there when pyRIS starts. A board has 0 V before that: with another value a piezo then moves."),
            _Field(("focus", "min_v"), "Lowest voltage (refused below)", "float", lo=-10, hi=10, decimals=3, suffix=" V"),
            _Field(("focus", "max_v"), "Highest voltage (refused above)", "float", lo=-10, hi=10, decimals=3, suffix=" V",
                   tip="What the controller takes at most, and less if the objective could touch the preparation."),
            _Field(("focus", "settle_ms"), "Time to settle after a step", "float", lo=0.1, hi=1000, decimals=1, suffix=" ms",
                   tip="It has to be enough for the return from the last plane to the first, the largest step.")]),
        ("Image splitter", ("splitter",), RESTART, [
            _Field(("splitter", "layout"), "In front of the cameras", "choice", list(LAYOUTS.items()),
                   tip="Two colours beside each other on one sensor. The file holds the whole frame; the Data viewer shows two channels."),
            _Field(("splitter", "border_px"), "Where the second image begins, in sensor pixels (empty: the middle)", "number"),
            _Field(("splitter", "names"), "Names of the left or upper, and of the right or lower image", "list")])]


def where_the_laser_is(cfg) -> list:
    """The imaging laser: at a serial port, or behind a program of its maker in the network."""
    return [_Field(("imaging_laser", "serial"), "Serial number"),
            _Field(("imaging_laser", "address"), "Computer with its program", tip="Its address in the network. Empty: this computer"),
            _Field(("imaging_laser", "channel"), "Number of its output", "int", lo=1, hi=8)] if named(cfg, "imaging_laser").network else [
            _Field(("imaging_laser", "com_port"), "Serial port"), _Field(("imaging_laser", "baud"), "Baud rate", "int")]


def confocal(cfg) -> list:
    """Sections of a setup with a spinning disk or with a pulsed laser as the light."""
    has = {k for k in ("disk", "imaging_laser", "power") if cfg["hardware"].get(k, "none") != "none"}
    kind = {k: [("none", "None"), *(c for c in choices(k) if c[0] != "none")] for k in has}
    out = []
    if "disk" in has:
        out.append(("Spinning disk", ("disk", "hardware"), RESTART, [
            _Field(("hardware", "disk"), "Disk unit", "choice", kind["disk"]),
            _Field(("disk", "name"), "Name"), _Field(("disk", "com_port"), "Serial port"),
            _Field(("disk", "baud"), "Baud rate", "int", lo=300, hi=1000000),
            _Field(("disk", "min_rpm"), "Lowest speed (rpm)", "number"),
            _Field(("disk", "max_rpm"), "Highest speed (rpm)", "number", tip="What pyRIS knows of a unit (its file in devices/) counts before what stands here."),
            _Field(("disk", "images_per_turn"), "Images in one turn", "number",
                   tip="How often the pinholes cover the whole image in one turn, from the maker. Empty: the exposure is not compared with the disk. "
                       "What pyRIS knows of a unit (its file in devices/) counts before what stands here."),
            _Field(("disk", "rpm"), "Speed at the start, of a disk set by hand (rpm)", "number"),
            _Field(("disk", "tolerance_percent"), "At its speed when closer than", "float", lo=0.1, hi=20, suffix=" %")]))
    if has & {"imaging_laser", "power"}:
        fields = [_Field(("hardware", k), words, "choice", kind[k]) for k, words in (("imaging_laser", "Laser"), ("power", "Power control")) if k in has]
        if "imaging_laser" in has:
            fields += [_Field(("imaging_laser", "name"), "Name"), *where_the_laser_is(cfg),
                       _Field(("imaging_laser", "min_nm"), "Shortest wavelength (nm)", "number"),
                       _Field(("imaging_laser", "max_nm"), "Longest wavelength (nm)", "number"),
                       _Field(("imaging_laser", "fixed_nm"), "Wavelength of a laser that has only one (nm)", "number"),
                       _Field(("imaging_laser", "shutter_line"), "Shutter line (laser of one wavelength)")]
        if "power" in has:
            fields += [_Field(("power", "max_percent"), "Highest power (refused above)", "float", lo=0, hi=100, suffix=" %"),
                       _Field(("power", "max_power_mw"), "Highest power at the sample (refused above)", "float", lo=0, hi=2000, suffix=" mW",
                              tip="Of all foci of the disk together. It works once the power at the sample is measured (power.mw_at_full)."),
                       _Field(("power", "com_port"), "Rotation stage: serial port"),
                       _Field(("power", "zero_deg"), "Rotation stage: angle with the least light (°)", "number"),
                       _Field(("power", "counts_per_deg"), "Rotation stage: counts per degree", "number"),
                       _Field(("power", "analog_line"), "Pockels cell: output"),
                       _Field(("power", "zero_v"), "Pockels cell: volts with the least light", "number"),
                       _Field(("power", "full_v"), "Pockels cell: volts with the most light", "number")]
        out.append(("Pulsed laser", ("imaging_laser", "power", "hardware"), RESTART, fields))
    return out


def default_sections(cfg):
    """(name, top-level keys saved, note, [fields] or a custom builder name)."""
    engine = (cfg.get("rig") or {}).get("engine") or "widefield"
    cams = []
    for i, _ in enumerate(cfg["cameras"]):
        cams += [_Field(("cameras", i, "installed"), f"Camera {i} is on this rig", "bool"),
                 _Field(("cameras", i, "suffix"), f"Camera {i}: file suffix"),
                 _Field(("cameras", i, "serial"), f"Camera {i}: serial", "int"),
                 _Field(("cameras", i, "interface"), f"Camera {i}: interface"),
                 _Field(("board", "camera_trigger_lines"), "Trigger lines (board → cameras, in camera order)", "list")
                 if i == 0 else None]
    cams = [f for f in cams if f is not None]
    cams.insert(0, _Field(("board", "frames_started_by"), "Frames are started by", "choice",
                          [("board", "The board, with a trigger for every frame"), ("camera", "The camera, at its own rate")],
                          tip="The camera: for a camera without a trigger cable. Its exposure output, wired to the board, then "
                              "switches the LEDs."))
    cams.insert(1, _Field(("board", "leds_by"), "LEDs are switched by", "choice",
                          [("board", "The board of this computer"), ("listener", "The board of an Aux computer")],
                          tip="Of an Aux computer: if the board of this computer has no clock for its digital lines and two LEDs are to take turns. "
                              "The LEDs and the exposure output of the camera are then wired to that board."))
    cams += [CameraModes(),
             _Field(("sensor", "line_time_us"), "Line time (if not read from the camera)", "float", lo=1, hi=100,
                    decimals=3, suffix=" µs"),
             _Field(("sensor", "trigger_delay_us"), "Measured trigger delay", "float", lo=0, hi=10000, suffix=" µs"),
             _Field(("sensor", "frame_overhead_us"), "Extra time per frame", "float", lo=0, hi=10000, suffix=" µs"),
             _Field(("sensor", "fifo_frames"), "Driver buffer", "int", lo=10, hi=100000, suffix=" frames")]
    leds = []
    for j, _ in enumerate(cfg["leds"]):
        leds += [_Field(("leds", j), f"LED {j}: light source", "light", [(d.id, d.words) for d in devices("led").values()],
                        tip="From the devices that pyRIS knows. It fills in the fields below; the line and a file suffix of your own stay."),
                 _Field(("leds", j, "name"), f"LED {j}: name"),
                 _Field(("leds", j, "do_line"), f"LED {j}: TTL line"),
                 _Field(("leds", j, "suffix"), f"LED {j}: file suffix when multiplexed"),
                 _Field(("leds", j, "center_nm"), f"LED {j}: centre", "float", lo=200, hi=1700 if cfg["leds"][j].get("laser") else 1100, decimals=0,
                        suffix=" nm"),
                 _Field(("leds", j, "fwhm_nm"), f"LED {j}: width (FWHM)", "float", lo=1, hi=300, decimals=0,
                        suffix=" nm"),
                 _Field(("leds", j, "driver"), f"LED {j}: current source set by the program", "choice",
                        [("", "None, set by hand")] + [(n, n.upper()) for n in drivers("led") if n != "simulated"],
                        tip="It is put into TTL mode when the program starts."),
                 # only with a source that the program sets
                 _Field(("leds", j, "current_percent"), f"LED {j}: current", "float", lo=1, hi=100, decimals=0,
                        suffix=" % of the limit"),
                 _Field(("leds", j, "driver_serial"), f"LED {j}: serial number of the source (if several)")]
    limits = [_Field(("led_limits", "max_rate_hz"), "Maximum switching rate", "float", lo=1, hi=100000, decimals=0,
                    suffix=" Hz"),
             _Field(("led_limits", "min_on_us"), "Shortest on time", "float", lo=0, hi=100000, decimals=0, suffix=" µs"),
             _Field(("led_limits", "min_off_us"), "Shortest off time", "float", lo=0, hi=100000, decimals=0,
                    suffix=" µs")]
    limits[0].new_row = True
    inputs = catalogue.choices_of(cfg, "laser", "laser.input")
    sections = [
        ("General", ("file_prefix", "raw_ending", "nwb", "stack_id_folder", "records_folder", "ephys_folders", "min_free_disk_gb", "hardware"), RESTART, [
            _Field(("file_prefix",), "File name prefix"),
            *(own_ending(cfg, ".wid") if (cfg.get("rig") or {}).get("engine", "widefield") in ("widefield", "miniscope") else []),  # fibers: TIFF
            *nwb_file(cfg),
            _Field(("stack_id_folder",), "Folder with the lab's stack IDs",
                   tip="On the NAS, the same for all setups. Empty: test numbers of this computer."),
            _Field(("records_folder",), "Folder for the details of recordings",
                   tip="Frame lists of recordings that lost frames, stimulation, ROIs, snapshots. The save folder gets only the movies with their settings. "
                       "Recordings made before a change are then found only without these."),
            _Field(("ephys_folders",), EPHYS_FOLDERS,
                   tip="Only for save folders of other programs (ephys, auxiliary recorder, behaviour camera ...) that are not found by "
                       "themselves, with ; between them. The data viewer shows them with the images"),
            _Field(("min_free_disk_gb",), "Keep free on disk", "float", lo=0, hi=100000, decimals=0, suffix=" GB"),
            _Field(("hardware", "camera"), "Cameras", "choice", choices("camera", engine)),
            _Field(("hardware", "board"), "Board", "choice", choices("board", engine)),
            _Field(("hardware", "laser"), "Laser", "choice", choices("laser")),
            _Field(("hardware", "opto"), "Opto stimulation is on this rig (laser and galvos)", "bool",
                   tip="Off: the program works without laser and galvos, hides their pages, and does not use the "
                       "board's analog outputs."),
            _Field(("hardware", "opto_from"), "The opto stimulation line is on", "choice",
                   [("imaging", "Main: the board of the imaging"), ("aux", "Aux: the board of the auxiliary recorder")],
                   tip="On the Aux computer: pyRIS leaves the laser alone here, and only the Stimulation page says so."),
        ]),
        ("Subject folder", ("mouse_folder", "mouse_folder_local", "mouse_folder_keep_days"), RESTART, [
            _Field(("mouse_folder",), "Folder of the subjects on the server",
                   tip="It has a folder for each user, and in it one for each subject. The same for all setups. Empty: the image of the first day with the brain "
                       "areas stays on this computer."),
            _Field(("mouse_folder_local",), "Folder on this computer", tip="Everything is written here first and then copied to the server"),
            _Field(("mouse_folder_keep_days",), "Delete on this computer when not used for", "int", lo=1, hi=3650, suffix=" days",
                   tip="Only what is on the server with the same content")]),
        ("Cameras", ("cameras", "sensor", "board"), RESTART, cams),
        ("LEDs", ("leds", "led_limits"), RESTART, leds + limits),
        ("Laser", ("laser", "board"), RESTART, [
            _Field(("laser", "name"), "Name"),
            _Field(("laser", "wavelength_nm"), "Wavelength", "float", lo=0, hi=2000, decimals=0, suffix=" nm", tip="0: the number in its name"),
            _Field(("laser", "com_port"), "Serial port"),
            _Field(("laser", "max_power_mw"), "Maximum power (refused above)", "float", lo=0, hi=10000, suffix=" mW"),
            *([_Field(("laser", "input"), "Light follows", "choice", inputs, tip="The input of the laser at which the TTL line is plugged in")] if inputs else []),
            _Field(("laser", "power_control"), "Power is set by", "choice", [("usb", "The laser, before a recording"), ("analog", "A voltage of the board")],
                   tip="With a voltage each pulse can have its own power. It goes to the analog input of the laser."),
            _Field(("laser", "analog_line"), "Voltage for the power: output"),
            _Field(("laser", "analog_v_per_mw"), "Voltage for 1 mW", "float", lo=0, hi=10, decimals=4, suffix=" V", tip="0: 5 V at the maximum power"),
            _Field(("laser", "min_pulse_us"), "Shortest pulse", "float", lo=1, hi=1e6, decimals=0, suffix=" µs"),
            _Field(("laser", "shutter_open_ms"), "Shutter: opening time", "float", lo=0, hi=1000, suffix=" ms",
              tip="Only for a laser whose TTL line moves a shutter: from the edge of the TTL until the light is full"),
            _Field(("laser", "shutter_close_ms"), "Shutter: closing time", "float", lo=0, hi=1000, suffix=" ms",
              tip="From the edge of the TTL until the light is gone"),
            _Field(("board", "laser_line"), "TTL line"),
        ]),
        ("Galvo", ("galvo", "board"), RESTART, [
            _Field(("board", "galvo_x"), "X output"),
            _Field(("board", "galvo_y"), "Y output"),
            _Field(("galvo", "limit_v"), "Limit (±)", "float", lo=0, hi=10, suffix=" V"),
            _Field(("galvo", "park_v"), "Park position x, y (outside the field)", "pair"),
            _Field(("galvo", "settle_us"), "Settle time", "float", lo=0, hi=100000, decimals=0, suffix=" µs"),
            _Field(("galvo", "max_step_v"), "Largest step", "float", lo=0.5, hi=20, suffix=" V"),
        ]),
        ("Board", ("board",), RESTART, [
            _Field(("board", "device"), "Device"),
            _Field(("board", "sample_rate_hz"), "Sample rate (timing resolution)", "int", lo=1000, hi=10_000_000,
                   suffix=" Hz"),
            _Field(("board", "trigger_pulse_us"), "Camera trigger pulse", "float", lo=1, hi=100000, decimals=0,
                   suffix=" µs"),
            _Field(("board", "acquisition_active_line"), "Acquisition-active output (empty: none)"),
            _Field(("board", "acquisition_active_in_live"), "Acquisition-active also during live view", "bool"),
            _Field(("board", "recording_trigger_line"), f"{START_OUT} (empty: none)",
                   tip="To the auxiliary computer, which records along: high from the first camera trigger of a "
                       "recording to its end, with a short drop before each new file. Not during live view."),
            _Field(("board", "recording_trigger_gap_ms"), f"{START_OUT}: low before a new file", "float",
                   lo=0.01, hi=1000, suffix=" ms"),
            _Field(("board", "frame_marker_line"), "Frame marker output (empty: none)"),
            _Field(("board", "camera_exposure_in"), "Camera exposure outputs in (counter inputs, e.g. PFI0, PFI1)",
                   "list", tip="Each camera's 'Status Expos' output, wired to the board. Frames are then "
                   "matched to their triggers; empty: frames are placed in arrival order."),
            _Field(("board", "exposure_counters"), "Counters for them (two if the camera runs at its own rate)", "list"),
            _Field(("board", "buffer_s"), "Output buffer", "float", lo=0.1, hi=60, suffix=" s"),
            _Field(("board", "chunk_s"), "Write chunk", "float", lo=0.01, hi=10, decimals=3, suffix=" s"),
        ]),
        *confocal(cfg),
        *volumes(cfg),
        ("Shutters", ("shutters",), RESTART, "shutters"),
        ("Storage", ("storage",), LIVE, [
            *file_limit(), *record_nwb(cfg, ".wid and .wii"),
            _Field(("storage", "max_lost_percent"), "Stop at the next file if more frames than this were lost",
                   "float", lo=0, hi=100, decimals=2, suffix=" %"),
            _Field(("storage", "disk_mb_per_s"), "Speed of one drive", "int", lo=10, hi=100000, suffix=" MB/s",
                   tip="What the drive writes for minutes on end. A recording that is faster gets a warning, because "
                       "the difference waits in memory."),
            _Field(("storage", "save_details"), "Save all details of each recording in a file beside the movies (_acq.json)", "bool",
                   tip="A text file with everything pyRIS knows about a recording, such as notes, devices, timing and the frame check. Off: only "
                       "the movies and their .wii files are saved"),
            _Field(("storage", "frame_details"), "Save the details of each frame in a table (_framelog.csv)", "bool",
                   tip="One row for each frame: its time, the camera counter, saturated pixels, and how long the opto laser or another "
                       "stimulation was on. The NWB file has the same table."),
            _Field(("storage", "online_compression"), "Make a compressed copy while recording (lossless .h5 beside the .wid)", "bool",
                   tip="Only of .wid files, not of images that are recorded straight into NWB."),
            _Field(("storage", "codec"), "Codec of the compressed copy", "choice",
                   [("zstd", "zstd (fast, needs the HDF5 plugin in MATLAB)"), ("gzip", "gzip (plain MATLAB h5read)")]),
            _Field(("storage", "level"), "Compression level", "int", lo=1, hi=9),
            _Field(("storage", "delete_raw_after_verify"), "Delete raw .wid after a byte-for-byte verified copy",
                   "bool"),
        ]),
        ("Display", ("display",), LIVE, [
            _Field(("display", "session_details"), "Session details and notes", "bool",
              tip="Shows fields for experimenter, project, experiment, state and notes. Off: the user profile is the experimenter. They are saved "
                  "only in the _acq.json (Storage)"),
            _Field(("display", "playback_after_recording"), "Open the data viewer when a recording has ended", "bool"),
            _Field(("display", "live_during_recording"), "Update the images while recording (display copies only)",
                   "bool"),
            _Field(("display", "live_rate_hz"), "Live images while recording, at most", "int", lo=1, hi=30,
                   suffix=" per second"),
        ]),
    ]
    return [s for s in sections if s[0] not in ("Laser", "Galvo") or has_opto(cfg)]


def _check_leds(cfg):
    """Two channels must not write into one file."""
    suffixes = [led.get("suffix") or f"led{j}" for j, led in enumerate(cfg["leds"])]
    for j, suffix in enumerate(suffixes):
        if suffix in suffixes[:j]:
            raise ValueError(f"LED {j}: the file suffix {suffix} belongs to another LED already.")


def fields_grid(page: QtWidgets.QWidget, fields: list) -> tuple[QtWidgets.QGridLayout, int]:
    """Puts the fields on the page, two in a row. Gives the layout and its last row."""
    grid = QtWidgets.QGridLayout(page)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(10)
    grid.setVerticalSpacing(10)
    for k in (0, 1):
        grid.setColumnStretch(k, 1)
    r = c = 0
    for f in fields:
        if c == 1 and (f.new_row or f.kind in WIDE):
            r, c = r + 1, 0
        if f.kind in WIDE:
            grid.addWidget(f.cell(), r, 0, 1, 2)
            r += 1
            continue
        grid.addWidget(f.cell(), r, c)
        c += 1
        if c == 2:
            r, c = r + 1, 0
    return grid, r


class LiveFields(QtWidgets.QWidget):
    """Fields of one top-level setting that count as soon as they are changed. For those that need no restart, on the settings page of one system."""

    def __init__(self, cfg: dict, key: str, fields: list, changed, may_save=None):
        """changed(key): it was. may_save(old, new): as of SettingsPage. Fields that are ticked, or numbers."""
        super().__init__()
        self.cfg, self.key, self.fields, self.changed, self.may_save, self._loading = cfg, key, fields, changed, may_save, False
        grid, r = fields_grid(self, fields)
        self.msg = theme.Status()
        self.msg.hide()
        grid.addWidget(self.msg, r + 1, 0, 1, 2)
        for f in fields:
            locked = labformats.fixed(cfg, *f.path)
            f.widget.setEnabled(not locked)
            f.widget.setToolTip(lab_lock.WORDS if locked else lab_lock.limit(cfg, f.path, f.widget, f.tip) or f.tip)
            if f.kind == "bool":
                f.widget.toggled.connect(self._apply)
            else:
                f.widget.setKeyboardTracking(False)
                f.widget.valueChanged.connect(self._apply)
        self.load()

    def load(self) -> None:
        self._loading = True
        for f in self.fields:
            f.load(self.cfg)
        self._loading = False

    def showEvent(self, ev) -> None:
        self.load()
        super().showEvent(ev)

    def _apply(self, *_) -> None:
        if self._loading:
            return
        self.msg.hide()
        new = {**self.cfg, self.key: copy.deepcopy(self.cfg[self.key])}
        for f in self.fields:
            _set(new, f.path, f.value())
        if self.may_save is not None and not self.may_save(self.cfg, new):
            return self.load()
        try:
            save_overrides(self.cfg, {self.key: new[self.key]})
        except (OSError, ValueError) as error:
            self.msg.set("error", f"Could not save: {error}")
            self.msg.show()
            return self.load()
        self.cfg[self.key] = new[self.key]
        self.changed(self.key)


class SettingsPage(QtWidgets.QWidget):
    def __init__(self, engine, on_display=None, on_storage=None, parent=None, sections=None, check=None, before_save=None, parts=None,
                 on_applied=None):
        """check(cfg): raises ValueError with the reason when the settings cannot be used. before_save(old, new): False if they are not to be saved.
        parts: section -> a widget below its fields, which does something at once and is not a setting."""
        super().__init__(parent)
        self.check, self.before_save, self.on_applied = check, before_save, on_applied  # on_applied(changed top-level keys)
        self.engine = engine
        self.cfg = engine.cfg
        self.on_display = on_display
        self.on_storage = on_storage
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.nav = QtWidgets.QListWidget()
        self.nav.setProperty("kind", "sidelist")
        self.nav.setFixedWidth(240)
        self.nav.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay.addWidget(self.nav, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self.panel = theme.Panel("Settings")
        self.panel.setFixedWidth(900)
        pv = theme.body_layout(self.panel)
        self.stack = QtWidgets.QStackedWidget()
        pv.addWidget(Room(self.stack), 1)  # so that the buttons below stay in view
        self.note = theme.label("", wrap=True)
        pv.addWidget(self.note)
        row = QtWidgets.QHBoxLayout()
        self.msg = theme.Status()
        row.addWidget(self.msg, 1)
        self.defaults_btn = QtWidgets.QPushButton("Restore defaults")
        self.defaults_btn.setProperty("kind", "quiet")
        self.defaults_btn.setToolTip("Puts the values of the setup into the fields of this page. They count after Apply")
        self.cancel_btn = QtWidgets.QPushButton("Cancel")
        self.apply_btn = QtWidgets.QPushButton("Apply")
        self.cancel_btn.setToolTip(theme.CANCEL)
        self.apply_btn.setToolTip("Saves this page. Whether it counts at once or after a restart is said above")
        for b in (self.defaults_btn, self.cancel_btn, self.apply_btn):
            row.addWidget(b)
        pv.addLayout(row)
        col = QtWidgets.QVBoxLayout()
        col.addWidget(self.panel, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        col.addStretch(1)
        lay.addLayout(col)  # not wider than the panel: else Qt takes the lines that the note would have over the whole page
        lay.addStretch(1)

        self.sections = sections or default_sections(self.cfg)
        if "Pages" in (parts or {}):  # the settings of a whole program, not of a page in it
            self.sections, parts = [*self.sections, clean_up.SECTION], {**parts, clean_up.SECTION[0]: clean_up.CleanUp()}
        self.fields, self._loading = {}, True
        for name, _keys, _note, spec in self.sections:
            self.nav.addItem(name)
            page = QtWidgets.QWidget()
            if spec == "shutters":
                self._build_shutters(page)
            else:
                grid, r = fields_grid(page, spec)
                if name in (parts or {}):
                    grid.addWidget(parts[name], r + 1, 0, 1, 2)
                grid.setRowStretch(r + 2, 1)
                self.fields[name] = spec
            self.stack.addWidget(page)
        self._link_leds()
        self._link_file_limit()
        self.nav.currentRowChanged.connect(self._show)
        self.apply_btn.clicked.connect(self.apply)
        self.cancel_btn.clicked.connect(self.load)
        self.defaults_btn.clicked.connect(self.restore_defaults)
        self.nav.setCurrentRow(0)

    # ------------------------------------------------------------------ longest file
    def _link_file_limit(self):
        fields = {f.path[-1]: f for f in self.fields.get("Storage", ()) if f.path[0] == "storage"}
        self._limit = (fields["limit_file"], fields["max_file_min"]) if "limit_file" in fields else None
        if self._limit:
            self._limit[0].widget.toggled.connect(self._show_file_limit)
            self._limit[1].widget.valueChanged.connect(self._show_file_limit)

    def _show_file_limit(self, *_):
        """What the limit is, or what follows without one."""
        if not self._limit or self._loading:
            return
        on, minutes = (f.widget for f in self._limit)
        minutes.setEnabled(on.isEnabled() and on.isChecked() and not labformats.fixed(self.cfg, *self._limit[1].path))
        if not on.isChecked():
            self._limit[0].status.set("warning", self._limit[0].without)
            return
        try:
            size = self.engine.file_bytes_per_s * 60 * minutes.value()
        except (ValueError, ArithmeticError):  # the timing on Acquire cannot be used at the moment
            size = 0
        about = f" With the present settings, a file of {minutes.value():g} min has {size / 1e9:.2g} GB." if size else ""
        self._limit[0].status.set("idle", f"The limit is {minutes.value():g} min. {self._limit[0].longer}{about}")

    # ------------------------------------------------------------------ light sources
    def _link_leds(self):
        """Choosing a light source fills in the fields of its LED."""
        fields = {f.path: f for f in self.fields.get("LEDs", ()) if f.path[0] == "leds"}
        self._leds = [{p[2] if len(p) == 3 else "light": f for p, f in fields.items() if p[1] == j}
                      for j in range(len({p[1] for p in fields}))]
        for of in self._leds:
            of["light"].widget.activated.connect(lambda _i, of=of: self._light_chosen(of))
            of["center_nm"].widget.valueChanged.connect(lambda _nm, of=of: self._light_edited(of))
            of["driver"].widget.currentIndexChanged.connect(lambda _i, of=of: self._light_edited(of))
            self._light_edited(of)
        self._loading = False

    def _light_chosen(self, of):
        device, nm = devices()[of["light"].value()], max(300, int(of["center_nm"].value()))
        entry = newrig.new_entry(device, nm if newrig.asks_wavelength(device) else None)[1]
        newrig.tell_apart(entry, self._other_leds(of))
        known = {catalogue.entry(d)[1]["suffix"] for d in devices("led").values()}
        if re.sub(r"-\d+$", "", of["suffix"].value()) not in known and not _FROM_NM.fullmatch(of["suffix"].value()):
            del entry["suffix"]  # one of the setup's own stays
        self._loading = True
        for key, value in {"driver": "", "driver_serial": "", **entry}.items():
            if key in of and key != "do_line":  # the line belongs to the setup
                of[key].show(value)
        self._loading = False
        self._light_edited(of)

    def _light_edited(self, of):
        for key in ("current_percent", "driver_serial"):  # only for a source that the program sets
            of[key].box.setVisible(bool(of["driver"].value()))
        if self._loading:
            return
        nm = int(of["center_nm"].value())
        of["light"].show({"center_nm": nm, "driver": of["driver"].value()})
        entry = {"name": f"LED {nm}", "suffix": f"led{nm}"}
        newrig.tell_apart(entry, self._other_leds(of))
        for key, name in entry.items():
            if _FROM_NM.fullmatch(of[key].value()):
                of[key].show(name)

    def _other_leds(self, of) -> list[dict]:
        return [{k: other[k].value() for k in ("name", "suffix")} for other in self._leds if other is not of]

    # ------------------------------------------------------------------ shutters table
    def _build_shutters(self, page):
        v = QtWidgets.QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(theme.label("Each shutter is one board output line, high = open. Automatic: open during live "
                                "view, recording and calibration. Manual: opened from the Optics → Light path view. "
                                "Covers: led:0, led:1, laser.", wrap=True))
        self.sh_table = QtWidgets.QTableWidget()
        tables.set_up(self.sh_table, ("Name", "Line", "Mode", "Covers", "Opening time (ms)"), ("Opening time (ms)",))
        self.sh_table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for c, width in ((1, 120), (2, 120), (3, 160), (4, 150)):
            self.sh_table.setColumnWidth(c, width)
        self.sh_table.setMinimumHeight(180)
        v.addWidget(self.sh_table)
        row = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton("Add shutter")
        rem = QtWidgets.QPushButton("Remove")
        add.setToolTip("A new row for a shutter at a digital output")
        rem.setToolTip("Takes the chosen rows out. It counts after Apply")
        add.clicked.connect(lambda: self._sh_row({"name": f"Shutter {self.sh_table.rowCount() + 1}",
                                                  "line": "port0/line7", "mode": "auto", "covers": ["laser"],
                                                  "open_ms": 20}))
        rem.clicked.connect(lambda: [self.sh_table.removeRow(r) for r in
                                     sorted({i.row() for i in self.sh_table.selectedIndexes()}, reverse=True)])
        self.sh_inputs = self.sh_table, add, rem
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch(1)
        v.addLayout(row)

    def _sh_row(self, sh):
        r = self.sh_table.rowCount()
        self.sh_table.insertRow(r)
        self.sh_table.setItem(r, 0, QtWidgets.QTableWidgetItem(sh["name"]))
        self.sh_table.setItem(r, 1, QtWidgets.QTableWidgetItem(sh.get("line", "")))
        box = QtWidgets.QComboBox()
        box.setToolTip("Automatic: opens and closes with the light that it covers. Manual: only with its button")
        box.addItem("Automatic", "auto")
        box.addItem("Manual", "manual")
        box.setCurrentIndex(0 if sh.get("mode", "auto") == "auto" else 1)
        self.sh_table.setCellWidget(r, 2, box)
        self.sh_table.setItem(r, 3, QtWidgets.QTableWidgetItem(", ".join(sh.get("covers", []))))
        self.sh_table.setItem(r, 4, QtWidgets.QTableWidgetItem(f"{float(sh.get('open_ms', 20)):g}"))

    def _sh_values(self):
        out = []
        for r in range(self.sh_table.rowCount()):
            name = self.sh_table.item(r, 0).text().strip()
            if not name:
                continue
            covers = [c.strip() for c in self.sh_table.item(r, 3).text().split(",") if c.strip()]
            for c in covers:
                if not (c == "laser" or (c.startswith("led:") and c[4:].isdigit()
                                         and int(c[4:]) < len(self.cfg["leds"]))):
                    raise ValueError(f"Shutter {name}: covers {c}? Use led:0 … led:{len(self.cfg['leds']) - 1} "
                                     "or laser.")
            out.append({"name": name, "line": self.sh_table.item(r, 1).text().strip(),
                        "mode": self.sh_table.cellWidget(r, 2).currentData(), "covers": covers,
                        "open_ms": float(self.sh_table.item(r, 4).text() or 20)})
        return out

    # ------------------------------------------------------------------ load / apply
    def _current(self):
        return self.sections[self.nav.currentRow()]

    def _show(self, row):
        self.stack.setCurrentIndex(row)
        name, _keys, note, _spec = self.sections[row]
        self.note.setText(note)
        self.msg.clear()
        self.load()

    def show_field(self, path) -> None:
        """Opens the section of one setting, with the setting ready to be changed."""
        for row, (name, *_rest) in enumerate(self.sections):
            for f in self.fields.get(name, ()):
                if tuple(f.path) == tuple(path):
                    self.nav.setCurrentRow(row)
                    f.widget.setFocus()
                    return
        raise KeyError(path)

    def show_section(self, name: str) -> None:
        self.nav.setCurrentRow([s[0] for s in self.sections].index(name))

    def _wanted(self) -> dict:
        """The settings with the device settings that were applied but wait for a restart."""
        return {**self.cfg, **(self.cfg.get("_pending") or {})}

    @staticmethod
    def _seen(field):
        try:
            return field.value()
        except ValueError:
            return None

    def load(self, cfg=None):
        cfg = cfg or self._wanted()
        name, _keys, _note, spec = self._current()
        if spec == "shutters":
            self.sh_table.setRowCount(0)
            for sh in cfg.get("shutters") or []:
                self._sh_row(sh)
            theme.lock(self.sh_inputs, lab_lock.WORDS if labformats.fixed(self.cfg, "shutters") else "")
        else:
            fixed = fixed_settings(self.cfg)
            self._loading, self._as_loaded = True, {}
            for f in spec:
                device = fixed.get(tuple(f.path))
                lab = labformats.fixed(self.cfg, *f.path)
                f.widget.setEnabled(device is None and not lab)
                f.widget.setToolTip(f"Belongs to the device {device}: change it in its file in devices/" if device else
                                    lab_lock.WORDS if lab else lab_lock.limit(self.cfg, f.path, f.widget, f.tip) or f.tip)
                try:
                    f.load(cfg)
                    self._as_loaded[f] = None, _get(cfg, f.path)
                except (KeyError, IndexError, TypeError):
                    pass
            self._loading = False
            self._as_loaded = {f: (self._seen(f), value) for f, (_, value) in self._as_loaded.items()}  # some fields fill others
            if name == "Storage":
                self._show_file_limit()
        self.msg.clear()

    def restore_defaults(self):
        d = copy.deepcopy(defaults(self.cfg["rig"].get("engine", "widefield")))
        # keep the rig's lists the same length (cameras, LEDs) so the form stays valid
        for key in ("cameras", "leds") if "cameras" in d else ():
            while len(d[key]) < len(self.cfg[key]):
                d[key].append(copy.deepcopy(self.cfg[key][len(d[key])]))
        d.update({k: self.cfg[k] for k in self.cfg.get("_lab", ())})
        for setting in self.cfg.get("_lab_formats", ()):
            labformats.put(d, setting, copy.deepcopy(labformats.get(self.cfg, setting.split("."))))
        enforced.hold(d, self.cfg.get("_enforced") or {})
        self.load(complete(d))
        self.msg.setText("Defaults shown. Apply to keep them.")

    def _other_devices(self, old, new) -> list[str]:
        """Another camera, laser or LED: what was entered for the one before is taken out of `new`, because it does not describe this one
        (its own file in devices/ comes on top at the start). Returns what the user has to know."""
        def before(kind):
            running = old["hardware"][kind] == self.cfg["hardware"][kind]
            return catalogue.in_use(self.cfg if running else {**old, "_devices": {}}, kind)
        for kind, section in (("camera", "cameras"), ("laser", "laser")):
            if kind not in old["hardware"] or section not in new or new["hardware"][kind] == old["hardware"][kind] \
                    or catalogue.in_use({**new, "_devices": {}}, kind) == before(kind):
                continue
            if kind == "laser":
                new["laser"].update({k: v for k, v in NO_LASER.items() if k in new["laser"]})
                continue
            for camera in new["cameras"]:
                camera.update({k: v for k, v in NO_CAMERA.items() if k in camera})
            new["sensor"]["trigger_delay_us"] = 0  # was measured with the other one
            new["sensor"]["chosen"] = dict.fromkeys(new["sensor"].get("chosen") or {}, "")  # not {}: a choice in the rig file would come back
        notes = []
        for j, (led, other) in enumerate(zip(old.get("leds") or [], new.get("leds") or [])):
            for i, camera in enumerate(new["cameras"] if led["suffix"] != other["suffix"] else []):
                if camera["led"] == j and camera["suffix"] == led["suffix"] \
                        and other["suffix"] not in [c["suffix"] for c in new["cameras"]]:
                    camera["suffix"] = other["suffix"]
                    notes.append(f"Files of camera {i} now end in _{other['suffix']}.")
        if new.get("leds") != old.get("leds") or new["hardware"] != old["hardware"]:
            known = catalogue.missing(old) + catalogue.problems(old)
            open_ = [t for t in catalogue.missing(new) + catalogue.problems(new) if t not in known]
            if open_:
                notes.append(f"Still to be entered: {'; '.join(open_)}.")
        return notes

    def apply(self):
        name, keys, note, spec = self._current()
        old = self._wanted()
        new = copy.deepcopy(old)
        try:
            if spec == "shutters":
                new["shutters"] = self._sh_values()
            else:
                for f in spec:
                    if f.kind != "light" and not (f.box and f.box.isHidden()):
                        shown, value = self._as_loaded.get(f, (None, None))
                        now = f.value()
                        # a field may show less than the setting has (decimals, limits, a list): what nobody touched stays as it was
                        _set(new, f.path, copy.deepcopy(value) if f in self._as_loaded and now == shown else now)
                    if f.path == ("raw_ending",):
                        raw_ending(new, f.usual)
            if name == "LEDs":
                _check_leds(new)
            if new.get("file_prefix") != old.get("file_prefix") and (problem := prefix_problem(new["file_prefix"])):
                raise ValueError(problem)
            if self.check is not None:
                self.check(new)
        except Exception as error:
            self.msg.set("error", str(error))
            return
        if "cameras" in new and not installed_cameras(new):
            self.msg.set("error", "At least one camera has to be on this rig.")
            return
        if name == "Laser" and hasattr(self.engine, "laser") and float(new["laser"]["max_power_mw"]) < float(self.engine.laser.status()["power_mw"]):
            self.msg.set("error", "The laser is set above this maximum now; lower its power first.")
            return
        notes = self._other_devices(old, new)
        keys = {**dict.fromkeys(keys), **dict.fromkeys(k for k in ("cameras", "sensor", "laser") if k in new)}
        changed = {k: new[k] for k in keys if new.get(k) != old.get(k)}
        if not changed:
            self.msg.setText("Nothing changed.")
            return
        if self.engine.state in ("recording", "calibrating") and note == RESTART:
            self.msg.set("error", "Not during a recording or calibration.")
            return
        if self.before_save is not None and not self.before_save(old, new):
            self.load()
            self.msg.setText("Not changed.")
            return
        try:
            path = save_overrides(self.cfg, changed)
        except (OSError, ValueError) as error:
            self.msg.set("error", f"Could not save: {error}")
            return
        if note != RESTART:
            for k, v in changed.items():
                self.cfg[k] = v
            if "display" in changed and self.on_display:
                self.on_display()
            if "storage" in changed and self.on_storage:
                self.on_storage()
            if self.on_applied is not None:
                self.on_applied(set(changed))
            only = not_kept(self.cfg)
            self.msg.set("warning", f"Applied. {only}") if only else self.msg.set("ok", "Applied and saved.")
        else:
            # device settings: saved for the next start, the running program keeps what it opened
            self.cfg.setdefault("_pending", {}).update(copy.deepcopy(changed))
            self.msg.set("warning", " ".join([not_saved(self.cfg) or f"Saved to {path.name}. Restart the program to use them.", *notes]))
