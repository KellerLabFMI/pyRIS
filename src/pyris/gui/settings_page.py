"""Settings page: a side list of sections; each section is a form with Restore defaults, Cancel and
Apply. Applied sections are kept in settings.yaml of the setup (merged over its rig.yaml at start);
rig.yaml and its comments are not touched. Device settings take effect after a restart."""

from __future__ import annotations

import copy

from PySide6 import QtCore, QtWidgets

from ..drivers import choices, drivers, fixed_settings
from ..engine.config import LAB_REPO, START_OUT, complete, defaults, has_opto, installed_cameras, save_overrides
from . import tables, theme

RESTART = "Takes effect after restarting the program (devices are opened at start)."
LIVE = "Takes effect when applied."
NO_LASER = {"name": "", "wavelength_nm": None, "com_port": ""}  # of one laser only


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

    def __init__(self, path, label, kind="text", options=None, lo=None, hi=None, decimals=2, suffix="", tip="", warning=""):
        """kind "not": a tick box for a setting that is off with the tick, and on while nothing was entered. warning: a line below a tick box."""
        self.path, self.label, self.kind = path, label, kind
        self.options = options or []
        self.tip, self.warning = tip, warning
        if kind in ("bool", "not"):
            w = QtWidgets.QCheckBox(label)
        elif kind == "choice":
            w = QtWidgets.QComboBox()
            for opt in self.options:
                if isinstance(opt, tuple):
                    w.addItem(opt[1], opt[0])
                else:
                    w.addItem(str(opt), opt)
        elif kind == "int":
            w = QtWidgets.QSpinBox()
            w.setRange(int(lo if lo is not None else 0), int(hi if hi is not None else 2_000_000_000))
            if suffix:
                w.setSuffix(suffix)
        elif kind == "number":  # may be empty: not known
            w = QtWidgets.QLineEdit()
            w.setPlaceholderText("not known")
        elif kind == "float":
            w = QtWidgets.QDoubleSpinBox()
            w.setRange(float(lo if lo is not None else 0), float(hi if hi is not None else 1e9))
            w.setDecimals(decimals)
            if suffix:
                w.setSuffix(suffix)
        else:  # text, list (comma separated), pair (two floats)
            w = QtWidgets.QLineEdit()
        if tip:
            w.setToolTip(tip)
        self.widget = w

    def load(self, cfg):
        v = _get(cfg, self.path)
        w = self.widget
        if self.kind == "bool":
            w.setChecked(bool(v))
        elif self.kind == "not":
            w.setChecked(v is False)
        elif self.kind == "choice":
            i = w.findData(v)
            w.setCurrentIndex(max(0, i))
        elif self.kind == "int":
            w.setValue(int(v or 0))
        elif self.kind == "float":
            w.setValue(float(v or 0))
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
        if self.kind == "choice":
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
            lay.addWidget(theme.Status("warning", self.warning))
            return box
        if self.kind in ("bool", "not"):
            return self.widget
        return theme.form_field(self.label, self.widget)


def _sections(cfg):
    """(name, top-level keys saved, note, [fields] or a custom builder name)."""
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
    cams += [_Field(("sensor", "line_time_us"), "Line time (if not read from the camera)", "float", lo=1, hi=100,
                    decimals=3, suffix=" µs"),
             _Field(("sensor", "trigger_delay_us"), "Measured trigger delay", "float", lo=0, hi=10000, suffix=" µs"),
             _Field(("sensor", "frame_overhead_us"), "Extra time per frame", "float", lo=0, hi=10000, suffix=" µs"),
             _Field(("sensor", "fifo_frames"), "Driver buffer", "int", lo=10, hi=100000, suffix=" frames")]
    leds = []
    for j, _ in enumerate(cfg["leds"]):
        leds += [_Field(("leds", j, "name"), f"LED {j}: name"),
                 _Field(("leds", j, "do_line"), f"LED {j}: TTL line"),
                 _Field(("leds", j, "suffix"), f"LED {j}: file suffix when multiplexed"),
                 _Field(("leds", j, "center_nm"), f"LED {j}: centre", "float", lo=200, hi=1100, decimals=0,
                        suffix=" nm"),
                 _Field(("leds", j, "fwhm_nm"), f"LED {j}: width (FWHM)", "float", lo=1, hi=300, decimals=0,
                        suffix=" nm"),
                 _Field(("leds", j, "driver"), f"LED {j}: current source set by the program", "choice",
                        [("", "None, set by hand")] + [(n, n.upper()) for n in drivers("led") if n != "simulated"],
                        tip="It is put into TTL mode when the program starts.")]
        if cfg["leds"][j].get("driver"):
            leds += [_Field(("leds", j, "current_percent"), f"LED {j}: current", "float", lo=1, hi=100, decimals=0,
                            suffix=" % of the limit"),
                     _Field(("leds", j, "driver_serial"), f"LED {j}: serial number of the source (if several)")]
    leds += [_Field(("led_limits", "max_rate_hz"), "Maximum switching rate", "float", lo=1, hi=100000, decimals=0,
                    suffix=" Hz"),
             _Field(("led_limits", "min_on_us"), "Shortest on time", "float", lo=0, hi=100000, decimals=0, suffix=" µs"),
             _Field(("led_limits", "min_off_us"), "Shortest off time", "float", lo=0, hi=100000, decimals=0,
                    suffix=" µs")]
    sections = [
        ("General", ("file_prefix", "stack_id_folder", "current_stack_id_file", "records_folder", "min_free_disk_gb", "hardware"), RESTART, [
            _Field(("file_prefix",), "File name prefix"),
            _Field(("stack_id_folder",), "Folder with the lab's stack IDs",
                   tip="On the NAS, the same for all setups. Empty: test numbers of this computer."),
            _Field(("current_stack_id_file",), "File with the running stack ID",
                   tip="Written before each recording starts, for an auxiliary program that records along."),
            _Field(("records_folder",), "Folder for the details of recordings",
                   tip="Frame lists of recordings that lost frames, stimulation, ROIs, snapshots. The save folder gets only the movies with their settings. "
                       "Recordings made before a change are then found only without these."),
            _Field(("min_free_disk_gb",), "Keep free on disk", "float", lo=0, hi=100000, decimals=0, suffix=" GB"),
            _Field(("hardware", "camera"), "Cameras", "choice", choices("camera")),
            _Field(("hardware", "board"), "Board", "choice", choices("board")),
            _Field(("hardware", "laser"), "Laser", "choice", choices("laser")),
            _Field(("hardware", "opto"), "Opto stimulation is on this rig (laser and galvos)", "bool",
                   tip="Off: the program works without laser and galvos, hides their pages, and does not use the "
                       "board's analog outputs."),
            _Field(("hardware", "opto_from"), "The opto stimulation line is on", "choice",
                   [("imaging", "Imaging board, controlled by pyRIS"), ("aux", "Auxiliary board, controlled by the auxiliary computer")],
                   tip="On the auxiliary board: pyRIS leaves the laser alone, and its opto pages are grey."),
        ]),
        ("Cameras", ("cameras", "sensor", "board"), RESTART, cams),
        ("LEDs", ("leds", "led_limits"), RESTART, leds),
        ("Laser", ("laser", "board"), RESTART, [
            _Field(("laser", "name"), "Name"),
            _Field(("laser", "com_port"), "Serial port"),
            _Field(("laser", "max_power_mw"), "Maximum power (refused above)", "float", lo=0, hi=10000, suffix=" mW"),
            _Field(("laser", "min_pulse_us"), "Shortest pulse", "float", lo=1, hi=1e6, decimals=0, suffix=" µs"),
            _Field(("board", "laser_line"), "TTL line"),
        ]),
        ("Galvo", ("galvo", "board"), RESTART, [
            _Field(("board", "galvo_x"), "X output"),
            _Field(("board", "galvo_y"), "Y output"),
            _Field(("galvo", "limit_v"), "Limit (±)", "float", lo=0, hi=10, suffix=" V"),
            _Field(("galvo", "park_v"), "Park position x, y (outside the field)", "pair"),
            _Field(("galvo", "settle_us"), "Settle time", "float", lo=0, hi=100000, decimals=0, suffix=" µs"),
            _Field(("galvo", "max_step_v"), "Largest step", "float", lo=0, hi=20, suffix=" V"),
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
        ("Shutters", ("shutters",), RESTART, "shutters"),
        ("Storage", ("storage",), LIVE, [
            _Field(("storage", "max_file_min"), "Longest file (longer recordings continue in a new file and stack ID)",
                   "float", lo=0.1, hi=1440, decimals=1, suffix=" min"),
            _Field(("storage", "max_lost_percent"), "Stop at the next file if more frames than this were lost",
                   "float", lo=0, hi=100, decimals=2, suffix=" %"),
            _Field(("storage", "disk_mb_per_s"), "Speed of one drive", "int", lo=10, hi=100000, suffix=" MB/s",
                   tip="What the drive writes for minutes on end. A recording that is faster gets a warning, because "
                       "the difference waits in memory."),
            _Field(("storage", "save_details"), "Save all details of each recording in a file beside the movies (_acq.json)", "bool",
                   tip="A text file with everything pyRIS knows about a recording. Only in this file: session details and notes, devices, "
                       "start time, timing of cameras and LEDs, calibration, and the full result of the frame check.\n"
                       "Off: only the movies and their .wii files are saved."),
            _Field(("storage", "online_compression"), "Make a compressed copy while recording (lossless .h5 beside the .wid)", "bool"),
            _Field(("storage", "codec"), "Codec of the compressed copy", "choice",
                   [("zstd", "zstd (fast, needs the HDF5 plugin in MATLAB)"), ("gzip", "gzip (plain MATLAB h5read)")]),
            _Field(("storage", "level"), "Compression level", "int", lo=1, hi=9),
            _Field(("storage", "delete_raw_after_verify"), "Delete raw .wid after a byte-for-byte verified copy",
                   "bool"),
        ]),
        ("Display", ("display",), LIVE, [
            _Field(("display", "session_details"), "Session details and notes", "bool",
              tip="Experimenter, project, experiment, state and notes on the Recordings page, and a note for each recording on the "
                  "Acquire page. Off: the user profile is saved as the experimenter. What was entered before is kept.\n"
                  "They are saved in the _acq.json of a recording, which is switched on in Storage."),
            _Field(("display", "playback_after_recording"), "Show playback when a recording has ended", "bool"),
            _Field(("display", "live_during_recording"), "Update the images while recording (display copies only)",
                   "bool"),
            _Field(("display", "live_rate_hz"), "Live images while recording, at most", "int", lo=1, hi=30,
                   suffix=" per second"),
        ]),
    ]
    return [s for s in sections if s[0] not in ("Laser", "Galvo") or has_opto(cfg)]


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
        lay.addWidget(self.nav, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self.panel = theme.Panel("Settings")
        self.panel.setFixedWidth(900)
        pv = theme.body_layout(self.panel)
        self.stack = QtWidgets.QStackedWidget()
        pv.addWidget(self.stack)
        self.note = QtWidgets.QLabel("")
        self.note.setProperty("kind", "secondary")
        self.note.setWordWrap(True)
        pv.addWidget(self.note)
        row = QtWidgets.QHBoxLayout()
        self.msg = theme.Status()
        row.addWidget(self.msg, 1)
        self.defaults_btn = QtWidgets.QPushButton("Restore defaults")
        self.defaults_btn.setProperty("kind", "quiet")
        self.cancel_btn = QtWidgets.QPushButton("Cancel")
        self.apply_btn = QtWidgets.QPushButton("Apply")
        for b in (self.defaults_btn, self.cancel_btn, self.apply_btn):
            row.addWidget(b)
        pv.addLayout(row)
        col = QtWidgets.QVBoxLayout()
        col.addWidget(self.panel, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        col.addStretch(1)
        lay.addLayout(col, 1)

        self.sections = sections or _sections(self.cfg)
        self.fields = {}
        for name, _keys, _note, spec in self.sections:
            self.nav.addItem(name)
            page = QtWidgets.QWidget()
            if spec == "shutters":
                self._build_shutters(page)
            else:
                grid = QtWidgets.QGridLayout(page)
                grid.setContentsMargins(0, 0, 0, 0)
                grid.setHorizontalSpacing(10)
                grid.setVerticalSpacing(10)
                for k in (0, 1):
                    grid.setColumnStretch(k, 1)
                r = c = 0
                for f in spec:
                    if f.kind in ("bool", "not"):
                        if c == 1:
                            r, c = r + 1, 0
                        grid.addWidget(f.cell(), r, 0, 1, 2)
                        r += 1
                        continue
                    grid.addWidget(f.cell(), r, c)
                    c += 1
                    if c == 2:
                        r, c = r + 1, 0
                if name in (parts or {}):
                    grid.addWidget(parts[name], r + 1, 0, 1, 2)
                grid.setRowStretch(r + 2, 1)
                self.fields[name] = spec
            self.stack.addWidget(page)
        self.nav.currentRowChanged.connect(self._show)
        self.apply_btn.clicked.connect(self.apply)
        self.cancel_btn.clicked.connect(self.load)
        self.defaults_btn.clicked.connect(self.restore_defaults)
        self.nav.setCurrentRow(0)

    # ------------------------------------------------------------------ shutters table
    def _build_shutters(self, page):
        v = QtWidgets.QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        hint = QtWidgets.QLabel("Each shutter is one board output line, high = open. Automatic: open during live "
                                "view, recording and calibration. Manual: opened from the Optics → Light path view. "
                                "Covers: led:0, led:1, laser.")
        hint.setWordWrap(True)
        hint.setProperty("kind", "secondary")
        v.addWidget(hint)
        self.sh_table = QtWidgets.QTableWidget()
        tables.set_up(self.sh_table, ("Name", "Line", "Mode", "Covers", "Opening time (ms)"), ("Opening time (ms)",))
        self.sh_table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.sh_table.setMinimumHeight(180)
        v.addWidget(self.sh_table)
        row = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton("Add shutter")
        rem = QtWidgets.QPushButton("Remove")
        add.clicked.connect(lambda: self._sh_row({"name": f"Shutter {self.sh_table.rowCount() + 1}",
                                                  "line": "port0/line7", "mode": "auto", "covers": ["laser"],
                                                  "open_ms": 20}))
        rem.clicked.connect(lambda: [self.sh_table.removeRow(r) for r in
                                     sorted({i.row() for i in self.sh_table.selectedIndexes()}, reverse=True)])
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

    def _wanted(self) -> dict:
        """The settings with the device settings that were applied but wait for a restart."""
        return {**self.cfg, **(self.cfg.get("_pending") or {})}

    def load(self, cfg=None):
        cfg = cfg or self._wanted()
        name, _keys, _note, spec = self._current()
        if spec == "shutters":
            self.sh_table.setRowCount(0)
            for sh in cfg.get("shutters") or []:
                self._sh_row(sh)
        else:
            fixed = fixed_settings(self.cfg)
            for f in spec:
                device = fixed.get(tuple(f.path))
                lab = f.path[0] in self.cfg.get("_lab", ())
                f.widget.setEnabled(device is None and not lab)
                f.widget.setToolTip(f"Belongs to the device {device}: change it in its file in devices/" if device else
                                    f"Set for the lab in {LAB_REPO}: change it there." if lab else f.tip)
                try:
                    f.load(cfg)
                except (KeyError, IndexError, TypeError):
                    pass
        self.msg.clear()

    def restore_defaults(self):
        d = copy.deepcopy(defaults(self.cfg["rig"].get("engine", "widefield")))
        # keep the rig's lists the same length (cameras, LEDs) so the form stays valid
        for key in ("cameras", "leds") if "cameras" in d else ():
            while len(d[key]) < len(self.cfg[key]):
                d[key].append(copy.deepcopy(self.cfg[key][len(d[key])]))
        d.update({k: self.cfg[k] for k in self.cfg.get("_lab", ())})
        self.load(complete(d))
        self.msg.setText("Defaults shown. Apply to keep them.")

    def apply(self):
        name, keys, note, spec = self._current()
        old = self._wanted()
        new = copy.deepcopy(old)
        try:
            if spec == "shutters":
                new["shutters"] = self._sh_values()
            else:
                for f in spec:
                    _set(new, f.path, f.value())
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
        changed = {k: new[k] for k in keys if new.get(k) != old.get(k)}
        if "laser" in new and new["hardware"].get("laser") != old["hardware"].get("laser"):
            # what was entered for the laser before does not describe this one; its own file in devices/ comes on top at the start
            changed["laser"] = {**new["laser"], **{k: v for k, v in NO_LASER.items() if k in new["laser"]}}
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
        except OSError as error:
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
            self.msg.set("ok", "Applied and saved.")
        else:
            # device settings: saved for the next start, the running program keeps what it opened
            self.cfg.setdefault("_pending", {}).update(copy.deepcopy(changed))
            self.msg.set("warning", f"Saved to {path.name}. Restart the program to use them.")
