"""Optics tab: filters and dichroics of a microscope, fluorophore / opsin spectra, and a check of
whether the current channels suit them. All numbers come from engine/optics.py."""

from __future__ import annotations

import copy
import itertools
import shutil
from pathlib import Path

import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from ..engine import optics as om
from ..engine import ray_start
from ..engine.config import has_opto, installed_cameras, resolve_path
from ..engine.timing import channels_from_config
from . import tables, theme
from .borders import SIDE, UP, Borders
from .detach import mark
from .legend import ToggleLegend
from .lightpath import LightPathView
from .ray_view import RayDiagram
from .reset_view import ResetView
from .spectrum_view import SpectrumExplorer

TYPES = ["bandpass", "multiband", "longpass", "shortpass", "dichroic", "measured"]
NONE = "(none)"


class OpticsTab(QtWidgets.QWidget):
    """The widefield page. twophoton/optics_page.py replaces what differs there: light path, curves and assessment."""

    LIGHTPATH, EXPLORER = LightPathView, SpectrumExplorer
    LEFT = 460  # narrowest width of the settings
    PLOT_NM = (380, 720)  # shown by the channels plot
    LIVE_TIP = "On: show what is lit and acquiring right now. Off: show what the planned channels would use."

    def __init__(self, engine, parent=None, optics: dict | None = None):
        """optics: what om.load_optics gave earlier."""
        super().__init__(parent)
        self.engine = engine
        self.cfg = engine.cfg
        self.optics = om.load_optics(self.cfg) if optics is None else optics
        self._kept = copy.deepcopy(self.optics)  # as in the file, or the example while there is none
        self._busy = False
        self._not_saved = ""  # why the last change is not in the file
        self._seen = False  # nothing is drawn before the page is opened: the window is there sooner

        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        holder = QtWidgets.QWidget()
        scroll.setWidget(holder)
        left = QtWidgets.QVBoxLayout(holder)
        left.setContentsMargins(0, 0, 4, 0)
        left.setSpacing(8)
        columns.add(scroll, self.LEFT)

        # --- microscope
        p = theme.Panel("Microscope")
        f = theme.body_layout(p, QtWidgets.QFormLayout)
        row = QtWidgets.QHBoxLayout()
        self.scope_box = QtWidgets.QComboBox()
        self.scope_box.setToolTip("The light path that is shown and calculated. A setup can have several")
        self.scope_box.currentIndexChanged.connect(self._scope_changed)
        row.addWidget(self.scope_box, 1)
        for text, fn in (("Copy", self._copy_scope), ("Rename", self._rename_scope), ("Delete", self._delete_scope)):
            b = QtWidgets.QPushButton(text)
            b.setToolTip({"Copy": "Another light path that starts as a copy of this one", "Rename": "Another name for this light path",
                          "Delete": "Deletes this light path. The microscope itself is not changed"}[text])
            b.clicked.connect(fn)
            row.addWidget(b)
        f.addRow("Setup", row)
        self._add_laser_rows(f)
        self.laser_nm = QtWidgets.QDoubleSpinBox()
        self.laser_nm.setToolTip("Wavelength of the stimulation laser, for the opsin and for light that leaks into the cameras")
        self.laser_nm.setRange(0, 1100)
        self.laser_nm.setDecimals(0)
        self.laser_nm.setSuffix(" nm")
        theme.word_at_lowest(self.laser_nm, "Not entered")
        self.laser_nm.editingFinished.connect(self._paths_edited)
        if has_opto(self.cfg):
            f.addRow("Opto laser", self.laser_nm)
        left.addWidget(p)

        # --- components
        p = theme.Panel("Filters and dichroics")
        v = theme.body_layout(p)
        v.addWidget(theme.label("Bands as 500-550 or 525/50, several separated by commas. A dichroic transmits "
                                "above its edge and reflects below. OD is the blocking outside the bands.", wrap=True))
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, ("Name", "Type", "Bands (nm)", "T max", "OD"), ("T max", "OD"), count=True)
        self.table.horizontalHeaderItem(2).setToolTip("What it lets through. Of a dichroic, longpass or shortpass: its edge")
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for col, w in ((0, 116), (1, 106), (3, 50), (4, 38)):
            self.table.setColumnWidth(col, w)
        self.table.setMinimumHeight(220)
        self.table.itemChanged.connect(self._table_edited)
        v.addWidget(self.table)
        row = QtWidgets.QHBoxLayout()
        for text, fn in (("Add", self._add_component), ("Delete", self._delete_component),
                         ("Import measured CSV…", self._import_component)):
            b = QtWidgets.QPushButton(text)
            b.setToolTip({"Add": "A new row for a filter or dichroic", "Delete": "Deletes the chosen filter or dichroic"}.get(
                text, "A measured curve from a file with two columns: wavelength in nm and transmission"))
            b.clicked.connect(fn)
            row.addWidget(b)
        v.addLayout(row)
        left.addWidget(p)

        # --- light paths
        p = theme.Panel("Light paths")
        self.paths_form = theme.body_layout(p, QtWidgets.QFormLayout)
        left.addWidget(p)

        # --- sample
        p = theme.Panel("Sample")
        self.sample_form = theme.body_layout(p, QtWidgets.QFormLayout)
        left.addWidget(p)
        left.addStretch(1)

        # --- right: spectra and assessment
        rows = columns.add(Borders(UP, "rows"), share=1)
        upper = rows.add(mark(QtWidgets.QWidget(), "Light path and spectra"), share=2)
        rl = QtWidgets.QVBoxLayout(upper)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        self.plot = pg.PlotWidget()
        self.plot.setLabel("bottom", "Wavelength (nm)")
        self.plot.setLabel("left", "Relative")
        self.plot.setMouseEnabled(y=False)
        self.reset = ResetView(self._whole)
        self.reset.add(self.plot)
        self._whole()
        self.legend = ToggleLegend(self.plot)
        self.view_bar = theme.Tabs()
        for name in ("Channels", "Light path", "Ray diagram", "Spectrum explorer"):
            self.view_bar.addTab(name)
        self.view_stack = QtWidgets.QStackedWidget()
        self.view_stack.addWidget(self.plot)
        lp_page = QtWidgets.QWidget()
        lpl = QtWidgets.QVBoxLayout(lp_page)
        lpl.setContentsMargins(0, 0, 0, 0)
        lpl.setSpacing(4)
        row = QtWidgets.QHBoxLayout()
        self.live_box = QtWidgets.QCheckBox("Live state")
        self.live_box.setChecked(True)
        self.live_box.setToolTip(self.LIVE_TIP)
        self.live_box.toggled.connect(lambda _on: self._apply_live(force=True))
        row.addWidget(self.live_box)
        self.live_label = theme.Status()
        row.addWidget(self.live_label, 1)
        self.shutter_row = QtWidgets.QHBoxLayout()
        row.addLayout(self.shutter_row)
        lpl.addLayout(row)
        self.reset_layout = QtWidgets.QPushButton("Reset layout")
        self.reset_layout.setToolTip("Put every element of this microscope's diagram back where it started")
        self.reset_layout.clicked.connect(self._reset_layout)
        row.addWidget(self.reset_layout)
        self.lightpath = self.LIGHTPATH()
        self.lightpath.element_clicked.connect(self._element_clicked)
        self.lightpath.layout_moved.connect(self._layout_moved)
        lpl.addWidget(self.lightpath, 1)
        self.view_stack.addWidget(lp_page)
        self._live_state = None
        self._live_key = None
        self._shutter_buttons = {}
        self._build_shutter_buttons()
        self.rays = RayDiagram()
        self.rays.changed.connect(self._rays_changed)
        self.view_stack.addWidget(self.rays)
        self.explorer = self.EXPLORER()
        self.explorer.fpbase_wanted.connect(self._find_on_fpbase)
        self._fpbase = None  # the search window, once it was opened
        self.view_stack.addWidget(self.explorer)
        self.view_bar.currentChanged.connect(self.view_stack.setCurrentIndex)
        self._explorer_seeded = False
        rl.addWidget(self.view_bar)
        rl.addWidget(self.view_stack, 1)
        p = theme.Panel("Assessment of the current channels")
        av = theme.body_layout(p)
        self.report = theme.StatusList()
        rs = QtWidgets.QScrollArea()
        rs.setWidgetResizable(True)
        rs.setWidget(self.report)
        av.addWidget(rs)
        rows.add(p, share=1)

        self._fill_scopes()

    # ------------------------------------------------------------------ what a page of another engine replaces
    def _add_laser_rows(self, form):
        """More rows of the microscope panel."""

    def _shutters(self) -> dict:
        return self.engine.shutters()

    def _evaluate(self) -> dict:
        simultaneous = self.cfg["acquisition"].get("mode") == "simultaneous"
        return om.evaluate(self.cfg, self.optics, self.channels(), simultaneous=simultaneous)

    def _channel_words(self, ch) -> str:
        return f"{ch['suffix']} (camera {ch['camera']}, {self.cfg['leds'][ch['led']]['name']})"

    def _heading(self, row) -> str:
        where = f"camera {row['camera']}, {row['led_name']}"
        return f"<b>{row['suffix']}</b> " + theme.secondary(where)

    # ------------------------------------------------------------------ data helpers
    @property
    def scope(self) -> dict:
        return om.microscope(self.optics)

    def _comp_names(self):
        return [c["name"] for c in self.scope.get("components", [])]

    def _save(self):
        if self.optics == self._kept:  # looking at the page makes no file
            self._not_saved = ""
            return
        try:
            om.save_optics(self.cfg, self.optics)
            self._kept = copy.deepcopy(self.optics)
            self._not_saved = ""
        except OSError as error:
            self._not_saved = f"Could not save optics settings: {error}"

    def channels(self):
        return channels_from_config(self.cfg)

    # ------------------------------------------------------------------ microscope list
    def _fill_scopes(self):
        self._busy = True
        self.scope_box.clear()
        for m in self.optics["microscopes"]:
            self.scope_box.addItem(m["name"])
        self.scope_box.setCurrentText(self.scope["name"])
        self._busy = False
        self._scope_changed()

    def _scope_changed(self):
        if self._busy:
            return
        name = self.scope_box.currentText()
        if name:
            self.optics["current"] = name
        self.laser_nm.setValue(float(om.laser_nm(self.cfg, self.scope) or 0))
        self._fill_table()
        self._fill_paths()
        self._fill_sample()
        self._save()
        self.refresh()

    def _copy_scope(self):
        m = copy.deepcopy(self.scope)
        names = {x["name"] for x in self.optics["microscopes"]}
        base = m["name"] + " copy"
        m["name"] = base
        i = 2
        while m["name"] in names:
            m["name"] = f"{base} {i}"
            i += 1
        self.optics["microscopes"].append(m)
        self.optics["current"] = m["name"]
        self._fill_scopes()

    def _rename_scope(self):
        name, ok = QtWidgets.QInputDialog.getText(self, "Rename setup", "Name", text=self.scope["name"])
        name = name.strip()
        if ok and name and name not in {x["name"] for x in self.optics["microscopes"]}:
            self.scope["name"] = name
            self.optics["current"] = name
            self._fill_scopes()

    def _delete_scope(self):
        if len(self.optics["microscopes"]) < 2:
            return
        self.optics["microscopes"].remove(self.scope)
        self.optics["current"] = self.optics["microscopes"][0]["name"]
        self._fill_scopes()

    # ------------------------------------------------------------------ components table
    def _fill_table(self):
        self._busy = True
        comps = self.scope.setdefault("components", [])
        self.table.setRowCount(len(comps))
        for r, c in enumerate(comps):
            comp = om.Component.from_dict(c)
            name = QtWidgets.QTableWidgetItem(comp.name)
            name.setToolTip(comp.name)
            self.table.setItem(r, 0, name)
            box = QtWidgets.QComboBox()
            box.setToolTip("What kind of filter it is. It decides how Bands or edge is read")
            box.addItems(TYPES)
            box.setCurrentText(comp.type if not comp.measured else "measured")
            box.currentTextChanged.connect(lambda _t, r=r: self._table_edited(None))
            self.table.setCellWidget(r, 1, box)
            if comp.measured:
                spec = f"measured, {len(comp.measured)} points"
            elif comp.type in ("longpass", "shortpass", "dichroic"):
                spec = f"{comp.edge:g}" if comp.edge is not None else ""
            else:
                spec = ", ".join(f"{a:g}-{b:g}" for a, b in comp.bands)
            item = QtWidgets.QTableWidgetItem(spec)
            item.setToolTip(spec)
            if comp.measured:
                item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(r, 2, item)
            self.table.setItem(r, 3, QtWidgets.QTableWidgetItem(f"{comp.t_max:g}"))
            self.table.setItem(r, 4, QtWidgets.QTableWidgetItem(f"{comp.od:g}"))
        self._busy = False

    def _table_edited(self, _item):
        if self._busy:
            return
        comps = self.scope["components"]
        errors = []
        renamed = {}
        for r, c in enumerate(comps):
            try:
                name = self.table.item(r, 0).text().strip() or c["name"]
                typ = self.table.cellWidget(r, 1).currentText()
                spec = self.table.item(r, 2).text().strip()
                new = dict(c)
                if name != c["name"] and any(name == o["name"] for o in comps if o is not c):
                    raise ValueError(f"there is another filter named {name}")
                new["name"] = name
                new["t_max"] = float(self.table.item(r, 3).text())
                new["od"] = float(self.table.item(r, 4).text())
                if typ == "measured":
                    if not c.get("measured"):
                        raise ValueError("import a CSV for a measured filter")
                else:
                    new["type"] = typ
                    if new.pop("measured", None):
                        spec = ""  # it says how many points were measured
                    if typ in ("longpass", "shortpass", "dichroic"):
                        new["edge"] = float(spec.split("-")[0].split("/")[0]) if spec else 500.0
                        new.pop("bands", None)
                    else:
                        new["bands"] = om.parse_bands(spec) if spec else [[500, 550]]
                        new.pop("edge", None)
                comps[r] = new
                if name != c["name"]:
                    renamed[c["name"]] = name
            except (ValueError, AttributeError) as error:
                errors.append(f"row {r + 1}: {error}")
        for old, new in renamed.items():
            self._rename_refs(old, new)
        self._save()
        self._fill_table()
        self._fill_paths()
        self.refresh(errors)

    def _rename_refs(self, old, new):
        s = self.scope
        for k, v in list(s.get("led_filters", {}).items()):
            if v == old:
                s["led_filters"][k] = new
        for key in ("main_dichroic", "blocker"):
            if s.get(key) == old:
                s[key] = new
        for cp in [step for p in s.get("camera_paths", {}).values() for step in (p, *(p.get("more") or []))]:
            for key in ("splitter", "emission"):
                if cp.get(key) == old:
                    cp[key] = new

    def _add_component(self):
        names = set(self._comp_names())
        i = 1
        while f"Filter {i}" in names:
            i += 1
        self.scope["components"].append({"name": f"Filter {i}", "type": "bandpass", "bands": [[500, 550]],
                                         "t_max": 0.95, "od": 6.0})
        self._save()
        self._fill_table()
        self._fill_paths()

    def _delete_component(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            name = self.scope["components"][r]["name"]
            del self.scope["components"][r]
            self._rename_refs(name, "")
        self._save()
        self._fill_table()
        self._fill_paths()
        self.refresh()

    def _import_component(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Filter or dichroic transmission (CSV)", "",
                                                        "CSV or text (*.csv *.txt *.tsv);;All files (*)")
        if not path:
            return
        try:
            cols = om.read_spectrum_csv(path)
            t = next(iter(cols.values()))
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Import", str(error))
            return
        kind, ok = QtWidgets.QInputDialog.getItem(self, "Import", "This is a", ["filter", "dichroic"], 0, False)
        if not ok:
            return
        keep = t > 0
        pts = [[float(w), float(v)] for w, v in zip(om.WL[keep], t[keep])][::1]
        name = Path(path).stem
        self.scope["components"].append({"name": name, "type": "dichroic" if kind == "dichroic" else "measured",
                                         "measured": pts, "t_max": 1.0, "od": 6.0})
        self._save()
        self._fill_table()
        self._fill_paths()
        self.refresh()

    # ------------------------------------------------------------------ light paths
    def _combo(self, current, items, tip="The part at this place in the light path, from the table of filters and dichroics"):
        box = QtWidgets.QComboBox()
        box.setToolTip(tip)
        box.addItems([NONE] + items)
        box.setCurrentText(current if current in items else NONE)
        box.currentTextChanged.connect(self._paths_edited)
        return box

    @staticmethod
    def _clear(form):
        while form.rowCount():
            form.removeRow(0)

    def _fill_paths(self):
        self._busy = True
        self._clear(self.paths_form)
        s = self.scope
        names = self._comp_names()
        self.led_boxes = {}
        for j, led in enumerate(self.cfg["leds"]):
            b = self._combo(s.get("led_filters", {}).get(str(j)), names)
            self.led_boxes[j] = b
            self.paths_form.addRow(f"{led['name']} excitation filter", b)
        self.main_box = self._combo(s.get("main_dichroic"), names)
        self.paths_form.addRow("Primary dichroic", self.main_box)
        self.cam_boxes = {}
        n = max(1, len(installed_cameras(self.cfg)) - 1, *(1 + len(p.get("more") or []) for p in (s.get("camera_paths") or {}).values()))
        for i in installed_cameras(self.cfg):
            cam = self.cfg["cameras"][i]
            cp = s.get("camera_paths", {}).get(str(i), {})
            steps = []
            for k, step in enumerate([cp, *(cp.get("more") or []), *[{}] * n][:n]):  # one after the other, as the light meets them
                sp = self._combo(step.get("splitter"), names)
                use = QtWidgets.QComboBox()
                use.setToolTip("Whether the light for this camera goes through the splitter or is reflected by it")
                use.addItems(["transmit", "reflect"])
                use.setCurrentText(step.get("splitter_use") or "transmit")
                use.currentTextChanged.connect(self._paths_edited)
                row = QtWidgets.QHBoxLayout()
                row.addWidget(sp, 2)
                row.addWidget(use, 1)
                self.paths_form.addRow(f"Camera {i} ({cam['suffix']}) splitter" + f" {k + 1}" * (n > 1), row)
                steps.append((sp, use))
            em = self._combo(cp.get("emission"), names)
            self.paths_form.addRow(f"Camera {i} emission filter", em)
            self.cam_boxes[i] = (*steps[0], em, steps[1:])
        self._busy = False

    def _paths_edited(self, *_):
        if self._busy:
            return
        s = self.scope

        def val(box):
            t = box.currentText()
            return "" if t == NONE else t

        s["led_filters"] = {str(j): val(b) for j, b in self.led_boxes.items()}
        s["main_dichroic"] = val(self.main_box)
        # the path of a camera that is not on this rig is kept as it was
        s["camera_paths"] = {**(s.get("camera_paths") or {}),
                             **{str(i): {"splitter": val(sp), "splitter_use": use.currentText(), "emission": val(em),
                                         **({"more": [{"splitter": val(a), "splitter_use": b.currentText()} for a, b in more]} if more else {})}
                                for i, (sp, use, em, more) in self.cam_boxes.items()}}
        if has_opto(self.cfg):
            s["laser_nm"] = float(self.laser_nm.value()) or None
        self._save()
        self.refresh()

    # ------------------------------------------------------------------ sample
    def _fill_sample(self):
        self._busy = True
        self._clear(self.sample_form)
        dyes = om.all_dyes(self.cfg, self.optics)
        fl = sorted(n for n, d in dyes.items() if d.kind == "fluorophore")
        ops = sorted(n for n, d in dyes.items() if d.kind == "opsin")
        sample = self.optics.setdefault("sample", {})
        chosen = sample.setdefault("fluorophores", {})
        self.dye_boxes = {}
        for ch in self.channels():
            b = QtWidgets.QComboBox()
            b.setToolTip("The indicator or dye that this channel shows. Its spectra give the signal and the crosstalk")
            b.addItems([NONE] + fl)
            b.setCurrentText(chosen.get(ch["suffix"]) or NONE)
            b.currentTextChanged.connect(self._sample_edited)
            self.dye_boxes[ch["suffix"]] = b
            self.sample_form.addRow(self._channel_words(ch), b)
        self.opsin_box = QtWidgets.QComboBox()
        self.opsin_box.setToolTip("The opsin in the sample: how much the imaging light excites it is calculated")
        self.opsin_box.addItems([NONE] + ops)
        self.opsin_box.setCurrentText(sample.get("opsin") or NONE)
        self.opsin_box.currentTextChanged.connect(self._sample_edited)
        self.sample_form.addRow("Opsin", self.opsin_box)
        imp = QtWidgets.QPushButton("Import spectrum (CSV)…")
        imp.setToolTip("Measured spectra, for example from the FPbase spectra viewer (Download CSV).")
        imp.clicked.connect(self._import_dye)
        find = QtWidgets.QPushButton("Find on FPbase…")
        find.setToolTip("Search the proteins and dyes of fpbase.org and add their measured spectra")
        find.clicked.connect(lambda: self._find_on_fpbase(""))
        self.sample_form.addRow(theme.side_by_side((imp, 1), (find, 1)))
        self._busy = False

    def _sample_edited(self, *_):
        if self._busy:
            return
        sample = self.optics.setdefault("sample", {})
        fl = sample.setdefault("fluorophores", {})
        for suffix, b in self.dye_boxes.items():
            fl[suffix] = None if b.currentText() == NONE else b.currentText()
        sample["opsin"] = None if self.opsin_box.currentText() == NONE else self.opsin_box.currentText()
        self._save()
        self.refresh()

    def _find_on_fpbase(self, text):
        if self._fpbase is None:
            from .fpbase_dialog import FPbaseDialog
            self._fpbase = FPbaseDialog(resolve_path(self.cfg, "config/spectra"), self)
            self._fpbase.added.connect(self._fpbase_added)
        self._fpbase.open_with(text)

    def _fpbase_added(self, entry, file):
        self._keep_spectrum(entry.label, "opsin" if entry.is_opsin else "fluorophore", Path(file).name,
                            f"from FPbase: {entry.page}")
        self.explorer.search.clear()
        self.explorer.show_key(f"dye:{entry.label}")
        self.view_bar.setCurrentIndex(self.view_stack.indexOf(self.explorer))

    def _keep_spectrum(self, name, kind, file, source=""):
        items = [x for x in self.optics.setdefault("imported_spectra", []) if x["name"] != name]
        items.append({"name": name, "kind": kind, "file": f"config/spectra/{file}", **({"source": source} if source else {})})
        self.optics["imported_spectra"] = items
        self._save()
        self._fill_sample()
        self.refresh()

    def _place_for(self, folder: Path, path: Path, name: str) -> Path:
        """Its own name, or with a number behind it if that file belongs to another spectrum."""
        others = {Path(x["file"]).name.lower() for x in self.optics.get("imported_spectra", []) if x["name"] != name}
        for k in itertools.count(1):
            dest = folder / (path.name if k == 1 else f"{path.stem}_{k}{path.suffix}")
            if dest.name.lower() not in others or dest.is_file() and dest.read_bytes() == path.read_bytes():
                return dest

    def _import_dye(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Spectrum (CSV: wavelength, excitation, emission)", "",
                                                        "CSV or text (*.csv *.txt *.tsv);;All files (*)")
        if not path:
            return
        kind, ok = QtWidgets.QInputDialog.getItem(self, "Import spectrum", "This is a", ["fluorophore", "opsin"], 0,
                                                  False)
        if not ok:
            return
        name, ok = QtWidgets.QInputDialog.getText(self, "Import spectrum", "Name", text=Path(path).stem)
        if not ok or not name.strip():
            return
        try:
            om.dye_from_csv(path, name.strip(), kind)
            dest_dir = resolve_path(self.cfg, "config/spectra")
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = self._place_for(dest_dir, Path(path), name.strip())
            if Path(path).resolve() != dest.resolve():
                shutil.copyfile(path, dest)
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Import spectrum", str(error))
            return
        self._keep_spectrum(name.strip(), kind, dest.name)

    # ------------------------------------------------------------------ plot and report
    def showEvent(self, ev):
        super().showEvent(ev)
        if not self._seen:
            self._seen = True
            self.refresh()
            self._apply_live(force=True)

    def channels_changed(self):
        """Called by the main window when the channel setup changes."""
        self._fill_sample()
        self.refresh()

    # ------------------------------------------------------------------ live state
    def _build_shutter_buttons(self):
        for b in self._shutter_buttons.values():
            b.deleteLater()
        self._shutter_buttons = {}
        for name, sh in self._shutters().items():
            if sh["mode"] != "manual":
                continue
            b = QtWidgets.QPushButton(name)
            b.setToolTip(f"Manual shutter on {', '.join(sh['covers'])}: ticked = open")
            b.clicked.connect(lambda on, n=name: self._set_shutter(n, on))
            self.shutter_row.addWidget(b)
            self._shutter_buttons[name] = b

    def _set_shutter(self, name, is_open):
        try:
            self.engine.set_shutter(name, is_open)
        except Exception as error:
            self.live_label.set("error", str(error))

    def update_live(self, state):
        """Called by the main window on every tick with engine.light_state()."""
        self._live_state = state
        self._apply_live()

    @staticmethod
    def _summary(state):
        leds = [f"{j}:{d['status']}:{d['blocked']}" for j, d in enumerate(state["leds"])]
        sh = [f"{n}:{v['open']}" for n, v in state["shutters"].items()]
        cams = [f"{i}:{v}" for i, v in sorted(state["cameras"].items())]
        ch = [f"{c['camera']}{c['suffix']}" for c in state.get("channels", [])]
        return "|".join(leds + sh + cams + ch + [state["laser"]["status"], str(state["laser"]["blocked"]),
                                                  state["state"]])

    def _apply_live(self, force=False):
        if not self._seen:
            return
        state = self._live_state if self.live_box.isChecked() else None
        key = self._summary(state) if state is not None else "plan"
        for name, b in self._shutter_buttons.items():
            o = bool(((self._live_state or {}).get("shutters") or {}).get(name, {}).get("open"))
            if b.isChecked() != o:
                b.setChecked(o)
            b.setText(f"{name}: {'open' if o else 'closed'}")
        if key == self._live_key and not force:
            return
        self._live_key = key
        if state is None:
            self.live_label.setText("Showing the planned channels.")
        else:
            self.live_label.set(*self._describe(state))
        self.lightpath.set_state(state)

    def _layout_moved(self, key, x, y):
        """An element was dragged in the light-path diagram: keep its place for this microscope."""
        self.scope.setdefault("layout", {})[key] = [round(x, 1), round(y, 1)]
        self._save()
        if self._not_saved:
            self.refresh()
        QtCore.QTimer.singleShot(0, lambda: self.lightpath.set_state(
            self._live_state if self.live_box.isChecked() else None))

    def _reset_layout(self):
        if self.scope.pop("layout", None) is not None:
            self._save()
        self.lightpath.set_state(self._live_state if self.live_box.isChecked() else None)

    def _describe(self, state):
        names = [led["name"] for led in self.cfg["leds"]]
        lit = [f"{names[j]} {d['status']}" + (" (blocked)" if d["blocked"] else "")
               for j, d in enumerate(state["leds"]) if d["status"] != "off"]
        if state["laser"]["status"] != "off":
            lit.append(f"laser {state['laser']['status']}" + (" (blocked)" if state["laser"]["blocked"] else ""))
        cams = [f"camera {i} {v}" for i, v in sorted(state["cameras"].items()) if v != "idle"]
        head = {"idle": "Idle", "live": "Live view", "recording": "Recording", "calibrating": "Calibrating",
                "starting": "Starting"}.get(state["state"], state["state"])
        body = ", ".join(lit) if lit else "all light sources off"
        if cams:
            body += "; " + ", ".join(cams)
        kind = "active" if state["state"] in ("recording", "live", "calibrating") else "idle"
        return kind, f"{head}: {body}"

    def _element_clicked(self, key):
        if key.startswith("shutter:"):
            name = key.split(":", 1)[1]
            sh = (self._live_state or {}).get("shutters", {}).get(name)
            if sh is not None:
                self._set_shutter(name, not sh["open"])
            return
        self.explorer.show_key(key)
        self.view_bar.setCurrentIndex(self.view_stack.indexOf(self.explorer))

    def _ray_start(self) -> tuple[list[dict], list[str]]:
        """The ray diagram until the user changes it, and what is missing there: made from the light path of this setup."""
        return ray_start.widefield(self.cfg, self.optics, self.channels())

    def _rays_changed(self, elements):
        """The user changed the ray diagram: keep it for this microscope."""
        if elements is None:
            self.scope.pop("rays", None)
        else:
            self.scope["rays"] = elements
        self._save()
        if self._not_saved:
            self.refresh()

    def show_view(self, index):
        self.view_bar.setCurrentIndex(index)

    def _whole(self):
        """All wavelengths of the plot of the channels."""
        self.plot.setXRange(*self.PLOT_NM)
        self.plot.setYRange(0, 1.05)

    def refresh(self, errors=()):
        """errors: of what was just typed; they are shown above the assessment."""
        if not self._seen:
            return
        try:
            res = self._evaluate()
        except Exception as error:
            self.report.set_error(f"Cannot assess this setup: {error}")
            return
        self.plot.clear()
        self.legend.clear()
        self._draw_curves(res)

        sample = self.optics.get("sample", {})
        try:
            self.lightpath.show_setup(self.cfg, self.scope, sample, self.channels(), res["dyes"],
                                      self._live_state if self.live_box.isChecked() else None)
        except Exception as error:  # a drawing problem must not hide the assessment
            self.lightpath.scene().clear()
            self.lightpath.scene().addSimpleText(f"Cannot draw the light path: {error}")
        try:
            self.rays.show_setup(self.scope.get("rays"), *self._ray_start())
        except Exception as error:  # nor must this one
            self.rays.show_setup(self.scope.get("rays"), [], [f"Cannot make a ray diagram from this light path: {error}"])
        self.explorer.set_context(self.cfg, self.optics, self.scope, res["dyes"], self.channels())
        if not self._explorer_seeded:
            self.explorer.select_defaults(self.channels(), sample)
            self._explorer_seeded = True

        rows = [("error", text) for text in (*errors, self._not_saved) if text] + list(res.get("first", []))
        for row in res["channels"]:
            rows.append(("", self._heading(row) + (f" · {row['dye']}" if row.get("dye") else "")))
            rows += [(kind, text) for kind, text in row["items"]]
        rows += [(kind, text) for kind, text in res["notes"]]
        self.report.set_rows(rows)

    def _draw_curves(self, res):
        """The channels plot."""
        wl = om.WL
        paths = res["paths"]
        for ch in self.channels():
            det = paths.detection[ch["camera"]]
            color = om.curve_color(det) or theme.current().text2
            fill = pg.mkColor(color)
            fill.setAlpha(40)
            self.plot.plot(wl, det, pen=pg.mkPen(color, width=1), fillLevel=0, brush=fill,
                                  name=f"{ch['suffix']} detection")
            led = paths.excitation[ch["led"]]
            if led.max() > 0:
                lit = om.wavelength_color(float(self.cfg["leds"][ch["led"]].get("center_nm") or 470))
                c2 = pg.mkColor(lit)
                c2.setAlpha(140)
                self.plot.plot(wl, led / led.max(), pen=pg.mkPen(lit, width=2), fillLevel=0,
                               brush=c2, name=f"{self.cfg['leds'][ch['led']]['name']} delivered")
            dye = res["dyes"].get((self.optics.get("sample", {}).get("fluorophores", {}) or {}).get(ch["suffix"]) or "")
            if dye is not None:
                self.plot.plot(wl, dye.ex, pen=pg.mkPen(om.curve_color(dye.ex, peak=True), width=1.5, style=QtCore.Qt.PenStyle.DashLine),
                               name=f"{dye.name} excitation")
                if dye.em is not None:
                    self.plot.plot(wl, dye.em, pen=pg.mkPen(om.curve_color(dye.em, peak=True), width=2.5), name=f"{dye.name} emission")
        self._draw_opto(res)

    def _draw_opto(self, res):
        wl = om.WL
        op = res["opsin"]
        if op is not None:
            self.plot.plot(wl, op.ex, pen=pg.mkPen(om.curve_color(op.ex, peak=True), width=2, style=QtCore.Qt.PenStyle.DotLine),
                           name=f"{op.name} activation")
        if res["laser_nm"]:
            pen = pg.mkPen(om.wavelength_color(res["laser_nm"]), width=2)
            line = pg.InfiniteLine(res["laser_nm"], angle=90, pen=pen)
            self.plot.addItem(line)
            self.legend.addItem(pg.PlotDataItem(pen=pen), f"laser {res['laser_nm']:.0f} nm",
                                also=[line])
