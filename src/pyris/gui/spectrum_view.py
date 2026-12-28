"""Spectrum explorer: overlay any fluorophore, opsin, LED, filter, dichroic, camera detection path or
the laser line, on a linear or logarithmic (optical density) scale, with a readout at the cursor."""

from __future__ import annotations

import html

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from ..engine import optics as om
from . import theme
from .reset_view import ResetView
from .legend import ToggleLegend

FLOOR = 1e-7
PEAKS = ("ex", "em", "2P", "3P", "activation")  # curves of a dye: their colour is that of the highest point
ROLE = QtCore.Qt.ItemDataRole.UserRole


class SpectrumExplorer(QtWidgets.QWidget):
    PLOT_NM = (350, 750)
    fpbase_wanted = QtCore.Signal(str)  # what was typed in the search field

    def __init__(self, parent=None):
        super().__init__(parent)
        self._curves = {}  # key -> list of (label, y)
        self._checked_order = []
        self._ctx = None

        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        left = QtWidgets.QVBoxLayout()
        left.setSpacing(6)
        self.search = QtWidgets.QLineEdit()
        self.search.setToolTip("Shows only names with these letters in the list")
        self.search.setPlaceholderText("Search spectra")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        left.addWidget(self.search)
        more = QtWidgets.QPushButton("Find on FPbase…")
        more.setToolTip("Search the proteins and dyes of fpbase.org and add their measured spectra to this list")
        more.clicked.connect(lambda: self.fpbase_wanted.emit(self.search.text().strip()))
        left.addWidget(more)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumWidth(250)
        self.tree.setMaximumWidth(320)
        self.tree.itemChanged.connect(self._item_changed)
        left.addWidget(self.tree, 1)
        self.show_ex = QtWidgets.QCheckBox("Excitation")
        self.show_ex.setToolTip("Draws at which wavelengths the ticked dyes are excited")
        self.show_em = QtWidgets.QCheckBox("Emission")
        self.show_em.setToolTip("Draws which light the ticked dyes give")
        self.log = QtWidgets.QCheckBox("Log scale (blocking)")
        self.log.setToolTip("Shows how well filters block: each step is ten times less light")
        for w in (self.show_ex, self.show_em):
            w.setChecked(True)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.show_ex)
        row.addWidget(self.show_em)
        left.addLayout(row)
        left.addWidget(self.log)
        for w in (self.show_ex, self.show_em, self.log):
            w.toggled.connect(self.redraw)
        clear = QtWidgets.QPushButton("Clear")
        clear.setToolTip("Takes all ticks away. The spectra stay in the list")
        clear.clicked.connect(self._clear)
        left.addWidget(clear)
        lay.addLayout(left)

        right = QtWidgets.QVBoxLayout()
        right.setSpacing(4)
        self.plot = pg.PlotWidget()
        self.plot.setLabel("bottom", "Wavelength (nm)")
        self.plot.setXRange(*self.PLOT_NM)
        self.legend = ToggleLegend(self.plot)
        self.reset = ResetView(self._whole)
        self.reset.add(self.plot)
        right.addWidget(self.plot, 1)
        self.readout = theme.label("Move the cursor over the plot to read values.", wrap=True)
        self.readout.setMinimumHeight(36)
        right.addWidget(self.readout)
        lay.addLayout(right, 1)

        self.cursor = pg.InfiniteLine(angle=90, movable=False)
        self._proxy = pg.SignalProxy(self.plot.scene().sigMouseMoved, rateLimit=30, slot=self._mouse)

    # ------------------------------------------------------------------ content
    def set_context(self, cfg, optics, scope, dyes, channels):
        """Rebuild the list from the current set-up; keep what was ticked."""
        self._ctx = (cfg, optics, scope, dyes, channels)
        keep = set(self._checked_order)
        paths = self._paths(cfg, scope)
        self._curves = {}
        self.tree.blockSignals(True)
        self.tree.clear()

        def group(title):
            g = QtWidgets.QTreeWidgetItem([title])
            g.setFlags(g.flags() & ~QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            self.tree.addTopLevelItem(g)
            return g

        def add(g, key, text, curves, tip="", color=None):
            it = QtWidgets.QTreeWidgetItem([text])
            it.setData(0, ROLE, key)
            it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, QtCore.Qt.CheckState.Checked if key in keep else QtCore.Qt.CheckState.Unchecked)
            if tip:
                it.setToolTip(0, tip)
            g.addChild(it)
            self._curves[key] = {"curves": curves, "color": color, "text": text}

        sample = optics.get("sample", {})
        chosen = set(v for v in (sample.get("fluorophores") or {}).values() if v)
        g = group("Fluorophores")
        for name, d in sorted(dyes.items(), key=lambda kv: (kv[0] not in chosen, kv[0].lower())):
            if d.kind != "fluorophore":
                continue
            curves, peak = self._dye_curves(d)
            if curves:
                add(g, f"dye:{name}", f"{name}{'  ✓' if name in chosen else ''}", curves, f"{peak}\n{d.source}")
        g = group("Opsins")
        for name, d in sorted(dyes.items()):
            if d.kind == "opsin":
                add(g, f"dye:{name}", name + ("  ✓" if name == sample.get("opsin") else ""),
                    [("activation", d.ex, "dot")], f"peak {d.ex_peak:.0f} nm\n{d.source}")
        self._add_sources(group, add, cfg, paths)
        g = group("Filters and dichroics")
        for name, comp in paths.components.items():
            curves = [("T", comp.transmission(), "solid")]
            if comp.type == "dichroic" or name == scope.get("main_dichroic"):
                curves.append(("R", comp.reflection(), "dash"))
            add(g, f"component:{name}", name, curves, comp.describe())
        self._add_detection(group, add, cfg, paths)
        lnm = om.laser_nm(cfg, scope)
        if lnm:
            g = group("Laser")
            add(g, "laser", om.laser_label({'laser': {**cfg['laser'], 'wavelength_nm': lnm}}), [("line", lnm, "line")],
                color=om.wavelength_color(lnm))
        self.tree.expandAll()
        self.tree.blockSignals(False)
        self._checked_order = [k for k in self._checked_order if k in self._curves]
        self._filter(self.search.text())
        self.redraw()

    # ---- what the explorer of another engine replaces
    def _paths(self, cfg, scope):
        return om.light_paths(cfg, scope)

    def _dye_curves(self, d):
        """[(label, curve, style)] of a fluorophore, and its peaks in words."""
        curves = [("ex", d.ex, "dash")]
        if d.em is not None:
            curves.append(("em", d.em, "solid"))
        return curves, f"ex {d.ex_peak:.0f}" + (f" / em {d.em_peak:.0f} nm" if d.em_peak else " nm")

    def _add_sources(self, group, add, cfg, paths):
        g = group("LEDs")
        for j, led in enumerate(cfg["leds"]):
            c = om.wavelength_color(float(led.get("center_nm") or 470))
            add(g, f"led:{j}", f"{led['name']} (bare)", [("", om.led_spectrum(led), "solid")], color=c)
            ex = paths.excitation[j]
            if ex.max() > 0:
                add(g, f"ledpath:{j}", f"{led['name']} at the sample", [("", ex / ex.max(), "fill")],
                    "After its excitation filter and the main dichroic (normalised)", color=c)

    def _add_detection(self, group, add, cfg, paths):
        g = group("Camera detection")
        for i, cam in enumerate(cfg["cameras"]):
            add(g, f"camera:{i}", f"Camera {i} ({cam['suffix']})", [("", paths.detection[i], "fill")],
                "Everything in front of this camera: main dichroic, splitter and emission filter")

    def select_defaults(self, channels, sample):
        """Tick the spectra that matter for the current channels."""
        keys = [f"ledpath:{c['led']}" for c in channels] + [f"camera:{c['camera']}" for c in channels]
        keys += [f"dye:{v}" for v in (sample.get("fluorophores") or {}).values() if v]
        if sample.get("opsin"):
            keys.append(f"dye:{sample['opsin']}")
        keys.append("laser")
        for k in keys:
            self.show_key(k, focus=False)

    def show_key(self, key, focus=True):
        it = self._find(key)
        if it is None:
            return
        it.setCheckState(0, QtCore.Qt.CheckState.Checked)
        if focus:
            self.tree.setCurrentItem(it)
            self.tree.scrollToItem(it)

    def _find(self, key):
        for g in range(self.tree.topLevelItemCount()):
            gr = self.tree.topLevelItem(g)
            for c in range(gr.childCount()):
                if gr.child(c).data(0, ROLE) == key:
                    return gr.child(c)
        return None

    def _filter(self, text):
        text = text.strip().lower()
        for g in range(self.tree.topLevelItemCount()):
            gr = self.tree.topLevelItem(g)
            vis = 0
            for c in range(gr.childCount()):
                ch = gr.child(c)
                hide = bool(text) and text not in ch.text(0).lower()
                ch.setHidden(hide)
                vis += not hide
            gr.setHidden(vis == 0)

    def _item_changed(self, item, _col):
        key = item.data(0, ROLE)
        if key is None:
            return
        on = item.checkState(0) == QtCore.Qt.CheckState.Checked
        if on and key not in self._checked_order:
            self._checked_order.append(key)
            # ticked again: with all its curves, also those hidden in the legend before
            self.legend.hidden -= {self._name(self._curves[key], c[0], c[2]) for c in self._curves[key]["curves"]}
        elif not on and key in self._checked_order:
            self._checked_order.remove(key)
        self.redraw()

    def _clear(self):
        self.tree.blockSignals(True)
        for key in list(self._checked_order):
            it = self._find(key)
            if it is not None:
                it.setCheckState(0, QtCore.Qt.CheckState.Unchecked)
        self.tree.blockSignals(False)
        self._checked_order = []
        self.redraw()

    @staticmethod
    def _name(entry, label, style) -> str:
        return entry["text"].replace("  ✓", "") + (f" {label}" if label and style != "line" else "")

    # ------------------------------------------------------------------ plot
    def redraw(self):
        t = theme.current()
        self.plot.clear()
        self.legend.clear()
        log = self.log.isChecked()
        self.plot.setXRange(*self.PLOT_NM, padding=0)
        self.tree.blockSignals(True)
        for key in self._curves:
            it = self._find(key)
            if it is not None:
                it.setForeground(0, QtGui.QBrush(QtGui.QColor(t.text)))
        self.tree.blockSignals(False)
        self.plot.setLogMode(False, log)
        self.plot.setLabel("left", "Relative / transmission" + (" (log)" if log else ""))
        if log:
            self.plot.setYRange(np.log10(FLOOR), 0.05)
        else:
            self.plot.setYRange(0, 1.05)
        self.cursor.setPen(pg.mkPen(t.text2, width=1))
        self.plot.addItem(self.cursor, ignoreBounds=True)
        self._visible = []
        for key in self._checked_order:
            entry = self._curves.get(key)
            if entry is None:
                continue
            colors = [entry["color"] or om.curve_color(y, peak=label in PEAKS) or t.text2 for label, y, _style in entry["curves"]]
            it = self._find(key)
            if it is not None:  # the list doubles as the legend
                self.tree.blockSignals(True)
                it.setForeground(0, QtGui.QBrush(QtGui.QColor(colors[-1 if key.startswith("dye:") else 0])))  # a dye: its emission
                self.tree.blockSignals(False)
            for (label, y, style), color in zip(entry["curves"], colors):
                name = self._name(entry, label, style)
                if style == "line":
                    line = pg.InfiniteLine(y, angle=90, pen=pg.mkPen(color, width=2))
                    self.plot.addItem(line)
                    self.legend.addItem(pg.PlotDataItem(pen=pg.mkPen(color, width=2)), name, also=[line])
                    continue
                if (label in ("ex", "2P", "3P") and not self.show_ex.isChecked()) or (label == "em" and not self.show_em.isChecked()):
                    continue
                yy = np.clip(y, FLOOR, None) if log else y
                pen = {"solid": pg.mkPen(color, width=2),
                       "fill": pg.mkPen(color, width=1.5),
                       "dash": pg.mkPen(color, width=1.5, style=QtCore.Qt.PenStyle.DashLine),
                       "dot": pg.mkPen(color, width=2, style=QtCore.Qt.PenStyle.DotLine)}[style]
                kw = {}
                if style == "fill":
                    b = pg.mkColor(color)
                    b.setAlpha(45)
                    kw = {"fillLevel": np.log10(FLOOR) if log else 0, "brush": b}
                self.plot.plot(om.WL, yy, pen=pen, name=name, **kw)
                self._visible.append((name, y, color))
        self.plot.getPlotItem().vb.disableAutoRange()
        self.reset.reset()
        if not self._checked_order:
            self.readout.setText("Tick spectra on the left to overlay them.")
        else:
            self.readout.setText("Drawn in the colour of its wavelength: excitation dashed, "
                                 "emission solid, opsins dotted, reflection of a dichroic dashed. "
                                 "Click a name in the legend to hide or show its curve. "
                                 "Move the cursor over the plot to read values.")

    def _whole(self):
        self.plot.setXRange(*self.PLOT_NM, padding=0)
        self.plot.setYRange(*((np.log10(FLOOR), 0.05) if self.log.isChecked() else (0, 1.05)), padding=0)

    def _mouse(self, evt):
        pos = evt[0]
        vb = self.plot.getPlotItem().vb
        if not self.plot.sceneBoundingRect().contains(pos) or not getattr(self, "_visible", None):
            return
        x = vb.mapSceneToView(pos).x()
        if not (om.WL[0] <= x <= om.WL[-1]):
            return
        self.cursor.setValue(x)
        i = int(round(x - om.WL[0]))
        parts = [f"<b>{om.WL[i]:.0f} nm</b>"]
        for name, y, color in self._visible:
            if name in self.legend.hidden:
                continue
            v = float(y[i])
            od = f" (OD {-np.log10(max(v, 1e-12)):.1f})" if v < 0.01 else ""
            parts.append(f"<span style='color:{color}'>{html.escape(name)}</span> {v:.3f}{od}")
        self.readout.setText(" · ".join(parts))
