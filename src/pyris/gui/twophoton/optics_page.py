"""Optics page of a two-photon setup: the widefield one with the light path, the two-photon spectra and the assessment of
this kind of microscope. All numbers come from engine/twophoton/optics.py."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from ...engine import optics as om
from ...engine import ray_start
from ...engine.twophoton import optics as tp
from ...engine.twophoton.settings import MANY, many_photons, photons
from .. import theme
from ..optics_tab import NONE, OpticsTab
from ..spectrum_view import SpectrumExplorer
from .lightpath import TwoPhotonLightPath


PLOT_NM = {1: (350, 800), 2: (450, 1280), 3: (400, 1750)}  # with one, two and three photons
LASER_NM = {1: (350, 800), 2: (600, 1800), 3: (600, 1800)}


class TwoPhotonExplorer(SpectrumExplorer):
    PLOT_NM = PLOT_NM[2]
    nm, photons = 0.0, 2  # imaging laser

    def _paths(self, cfg, scope):
        return tp.light_paths(cfg, scope)

    def _dye_curves(self, d):
        curves, words = [], []
        by = d.excited_by(self.photons)
        if by is not None:
            curves.append(("ex" if self.photons == 1 else f"{self.photons}P", by, "dash"))
            words.append(f"{MANY[self.photons].lower()} ex {om.WL[int(np.argmax(by))]:.0f} nm")
        if d.em is not None:
            curves.append(("em", d.em, "solid"))
            words.append(f"em {d.em_peak:.0f} nm")
        return curves, " / ".join(words)

    def _add_sources(self, group, add, cfg, paths):
        if self.nm:
            add(group("Imaging laser"), "laser_2p", f"{cfg['imaging_laser']['name']} {self.nm:.0f} nm", [("line", self.nm, "line")],
                color=om.wavelength_color(self.nm))

    def _add_detection(self, group, add, cfg, paths):
        g = group("Detection")
        for c in tp.channels(cfg):
            add(g, f"camera:{c['camera']}", c["name"], [("", paths.detection[c["camera"]], "fill")],
                "Everything in front of this PMT: primary dichroic, blocker of the laser light, splitter and emission filter")

    def select_defaults(self, channels, sample):
        keys = [f"camera:{c['camera']}" for c in channels]
        keys += [f"dye:{v}" for v in (sample.get("fluorophores") or {}).values() if v]
        for k in (*keys, "laser_2p", "laser"):
            self.show_key(k, focus=False)


class OpticsPage(OpticsTab):
    LIGHTPATH, EXPLORER = TwoPhotonLightPath, TwoPhotonExplorer
    LEFT = 580
    LIVE_TIP = "On: show what is lit and detecting right now. Off: show the light path as if everything were on."

    def __init__(self, engine, parent=None, optics=None):
        order = photons(engine.cfg)
        self.PLOT_NM = PLOT_NM[order]
        super().__init__(engine, parent, optics)
        self.explorer.PLOT_NM, self.explorer.photons = self.PLOT_NM, order

    # ---- wavelength
    def _add_laser_rows(self, form):
        self.follow = QtWidgets.QCheckBox("As it is set now")
        self.follow.setToolTip("Untick to try another wavelength here. The laser itself is set on the Imaging page only.")
        self.follow.toggled.connect(self._nm_edited)
        self.nm = QtWidgets.QSpinBox()
        self.nm.setToolTip("Wavelength of the imaging laser for the calculation. The laser itself is not changed")
        self.nm.setRange(*LASER_NM[photons(self.cfg)])
        self.nm.setSuffix(" nm")
        self.nm.setKeyboardTracking(False)
        self.nm.setAccessibleName("Imaging laser")
        self.nm.valueChanged.connect(self._nm_edited)
        form.addRow("Imaging laser", theme.side_by_side((self.nm, 1), (self.follow, 1)))

    def _nm_edited(self, *_):
        if self._busy:
            return
        self.scope["imaging_nm"] = None if self.follow.isChecked() else self.nm.value()
        self._save()
        self.refresh()

    def wavelength(self) -> float:
        """The one to plan with, else the one of the laser; 0 while that is not known."""
        return float(self.scope.get("imaging_nm") or (self._live_state or {}).get("nm") or 0)

    def _show_nm(self):
        busy, self._busy = self._busy, True
        planned = self.scope.get("imaging_nm")
        self.follow.setChecked(planned is None)
        self.nm.setEnabled(planned is not None)
        nm, least = round(self.wavelength()), LASER_NM[photons(self.cfg)][0]
        theme.word_at_lowest(self.nm, "" if nm else "Not known")  # shown for the smallest value, which is then one below the range
        self.nm.setMinimum(least if nm else least - 1)
        self.nm.setValue(nm)
        self._busy = busy

    # ---- light path
    def _shutters(self):
        return {}  # the shutter of the microscope follows the scan; the one of the laser is on the Acquire page

    def channels(self):
        return tp.channels(self.cfg)

    def _channel_words(self, ch):
        return ch["name"]

    def _heading(self, row):
        return f"<b>{row['name']}</b>"

    def _fill_paths(self):
        self._busy = True
        self._clear(self.paths_form)
        s, names = self.scope, self._comp_names()

        def use(value, tip):
            b = QtWidgets.QComboBox()
            b.addItems(["reflect", "transmit"])
            b.setCurrentText(value or "reflect")
            b.setToolTip(tip)
            b.currentTextChanged.connect(self._paths_edited)
            return b
        self.main_box = self._combo(s.get("main_dichroic"), names)
        self.main_use = use(s.get("main_use"), "What the primary dichroic does with the emission; the laser goes the other way")
        self.paths_form.addRow("Primary dichroic, emission", theme.side_by_side((self.main_box, 2), (self.main_use, 1)))
        self.blocker_box = self._combo(s.get("blocker"), names)
        self.paths_form.addRow("Laser blocker" if photons(self.cfg) == 1 else "Infrared blocker", self.blocker_box)
        self.cam_boxes = {}
        for ch in self.channels():
            k = ch["camera"]
            path = s.get("camera_paths", {}).get(str(k), {})
            splitter, emission = self._combo(path.get("splitter"), names), self._combo(path.get("emission"), names)
            way = use(path.get("splitter_use", "transmit"), "What the splitter does with the light for this PMT")
            self.paths_form.addRow(f"{ch['name']} splitter", theme.side_by_side((splitter, 2), (way, 1)))
            self.paths_form.addRow(f"{ch['name']} emission filter", emission)
            self.cam_boxes[k] = (splitter, way, emission)
        self._busy = False

    def _paths_edited(self, *_):
        if self._busy:
            return

        def name(box):
            return "" if box.currentText() == NONE else box.currentText()
        s = self.scope
        s.update(main_dichroic=name(self.main_box), main_use=self.main_use.currentText(), blocker=name(self.blocker_box),
                 camera_paths={str(k): {"splitter": name(sp), "splitter_use": way.currentText(), "emission": name(em)}
                               for k, (sp, way, em) in self.cam_boxes.items()})
        if self.engine.has_opto or self.engine.opto_on_aux:
            s["laser_nm"] = float(self.laser_nm.value()) or None
        self._save()
        self.refresh()

    def _ray_start(self):
        return ray_start.two_photon(self.cfg, self.optics, self.wavelength())

    # ---- curves and assessment
    def _evaluate(self):
        self._show_nm()
        res = tp.evaluate(self.cfg, self.optics, self.wavelength())
        self.lightpath.result, self.explorer.nm = res, res["nm"]
        return res

    def _draw_curves(self, res):
        wl = om.WL
        chosen = self.optics.get("sample", {}).get("fluorophores") or {}
        for ch in self.channels():
            det = res["paths"].detection[ch["camera"]]
            color = om.curve_color(det) or theme.current().text2
            fill = pg.mkColor(color)
            fill.setAlpha(40)
            self.plot.plot(wl, det, pen=pg.mkPen(color, width=1), fillLevel=0, brush=fill,
                           name=f"{ch['name']} detection")
            dye = res["dyes"].get(chosen.get(ch["suffix"]) or "")
            if dye is None:
                continue
            by = dye.excited_by(res["photons"])
            if by is not None:
                self.plot.plot(wl, by, pen=pg.mkPen(om.curve_color(by, peak=True), width=1.5, style=QtCore.Qt.PenStyle.DashLine),
                               name=f"{dye.name} {many_photons(self.cfg).lower()} excitation")
            if dye.em is not None:
                self.plot.plot(wl, dye.em, pen=pg.mkPen(om.curve_color(dye.em, peak=True), width=2.5), name=f"{dye.name} emission")
        if res["nm"]:
            pen = pg.mkPen(om.wavelength_color(res["nm"]), width=2)
            line = pg.InfiniteLine(res["nm"], angle=90, pen=pen)
            self.plot.addItem(line)
            self.legend.addItem(pg.PlotDataItem(np.array([0.0]), np.array([0.0]), pen=pen), f"imaging laser {res['nm']:.0f} nm",
                                also=[line])
        self._draw_opto(res)

    # ---- live state
    def update_live(self, state):
        before, self._live_state = self.wavelength(), state
        if self.wavelength() != before:
            self.refresh()
            if not before and self._seen:  # it was not known when the first spectra were chosen
                self.explorer.show_key("laser_2p", focus=False)
        self._apply_live()

    @staticmethod
    def _summary(state):
        return repr(sorted(state.items(), key=lambda kv: kv[0]))

    def _describe(self, state):
        if state["nm"]:
            words = f"laser at {state['nm']:.0f} nm, shutter {state['laser_shutter_words']}, " + ("power not known" if state["percent"] is None else f"{state['percent']:g} %")
        else:
            words = "wavelength of the imaging laser not known"
        on = [c["name"] for c, x in zip(self.channels(), state["pmts"]) if x]
        words += "; " + (", ".join(on) + " on" if on else "detectors switched by hand" if None in state["pmts"] else "PMTs off")
        if state["opto"]:
            words += f"; opto laser on, {state['opto_mw']:g} mW"
        head = {"live": "Live view", "recording": "Recording"}.get(state["state"], "Idle")
        return "active" if state["state"] == "recording" else "idle", f"{head}: {words}"
