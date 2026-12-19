"""Light-path diagram of the current microscope: LEDs and their excitation filters, the main
dichroic, objective and sample, the opto laser, the camera splitter and emission filters.

Beams are drawn in the colour of the light they carry. Each optical element shows a small curve of
the transmission (or reflection) that the beam actually uses; click an element to show it in the
spectrum explorer. Everything is computed from engine/optics.py, nothing here is a model.
"""

from __future__ import annotations

import math

import numpy as np
from PyQt6 import QtCore, QtGui, QtWidgets

from ..engine import optics as om
from . import theme

SPARK_LO, SPARK_HI = 380.0, 750.0
BOX_W, BOX_H = 160, 70


class _Node(QtWidgets.QGraphicsRectItem):
    """A box with a title, a subtitle and an optional transmission sparkline."""

    def __init__(self, view, x, y, title, subtitle="", curve=None, curve_label="", key=None, w=BOX_W, h=BOX_H,
                 tooltip=""):
        super().__init__(-w / 2, -h / 2, w, h)
        t = theme.current()
        self.view = view
        self.key = key
        self.setPos(x, y)
        self.setBrush(QtGui.QColor(t.control))
        self.setPen(QtGui.QPen(QtGui.QColor(t.border), 1))
        self.setZValue(2)
        if tooltip:
            self.setToolTip(tooltip)
        if key:
            self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            self.setAcceptHoverEvents(True)
        f = QtGui.QFont()
        f.setPointSizeF(10)
        f.setWeight(QtGui.QFont.Weight.DemiBold)
        txt = QtWidgets.QGraphicsSimpleTextItem(_elide(title, f, w - 10), self)
        txt.setFont(f)
        txt.setBrush(QtGui.QColor(t.text))
        txt.setPos(-w / 2 + 6, -h / 2 + 3)
        if subtitle:
            f2 = QtGui.QFont()
            f2.setPointSizeF(8.5)
            sub = QtWidgets.QGraphicsSimpleTextItem(_elide(subtitle, f2, w - 10), self)
            sub.setFont(f2)
            sub.setBrush(QtGui.QColor(t.text2))
            sub.setPos(-w / 2 + 6, -h / 2 + 19)
        if curve is not None:
            self._spark(curve, curve_label, w, h, t)

    def _spark(self, curve, label, w, h, t):
        x0, x1 = -w / 2 + 6, w / 2 - 6
        y0, y1 = h / 2 - 5, -h / 2 + 37  # bottom, top
        m = (om.WL >= SPARK_LO) & (om.WL <= SPARK_HI)
        wl, v = om.WL[m], np.clip(curve[m], 0, 1)
        sx = x0 + (wl - SPARK_LO) / (SPARK_HI - SPARK_LO) * (x1 - x0)
        sy = y0 + v * (y1 - y0)
        # coloured fill: one thin bar per 5 nm, in the colour of that wavelength
        for i in range(0, len(wl) - 5, 5):
            hgt = float(v[i:i + 5].mean())
            if hgt < 0.02:
                continue
            r = QtWidgets.QGraphicsRectItem(float(sx[i]), y0 + hgt * (y1 - y0), float(sx[i + 5] - sx[i]) + 0.3,
                                            -hgt * (y1 - y0), self)
            c = QtGui.QColor(om.wavelength_color(wl[i] + 2))
            c.setAlpha(150)
            r.setBrush(c)
            r.setPen(QtGui.QPen(QtCore.Qt.PenStyle.NoPen))
        path = QtGui.QPainterPath(QtCore.QPointF(float(sx[0]), float(sy[0])))
        for a, b in zip(sx[1:], sy[1:]):
            path.lineTo(float(a), float(b))
        line = QtWidgets.QGraphicsPathItem(path, self)
        line.setPen(QtGui.QPen(QtGui.QColor(t.text), 1))
        base = QtWidgets.QGraphicsLineItem(x0, y0, x1, y0, self)
        base.setPen(QtGui.QPen(QtGui.QColor(t.border), 1))
        if label:
            f = QtGui.QFont()
            f.setPointSizeF(8)
            lab = QtWidgets.QGraphicsSimpleTextItem(label, self)
            lab.setFont(f)
            lab.setBrush(QtGui.QColor(t.text2))
            lab.setPos(x1 - lab.boundingRect().width(), -h / 2 + 3)

    def hoverEnterEvent(self, e):
        self.setPen(QtGui.QPen(QtGui.QColor(theme.current().accent), 1.5))
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self.setPen(QtGui.QPen(QtGui.QColor(theme.current().border), 1))
        super().hoverLeaveEvent(e)

    def mousePressEvent(self, e):
        if self.key:
            self.view.element_clicked.emit(self.key)
        super().mousePressEvent(e)


def _elide(text, font, width):
    return QtGui.QFontMetricsF(font).elidedText(str(text), QtCore.Qt.TextElideMode.ElideRight, width)


class LightPathView(QtWidgets.QGraphicsView):
    element_clicked = QtCore.pyqtSignal(str)  # "component:<name>", "led:<j>", "camera:<i>", "laser", "dye:<name>"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QtWidgets.QGraphicsScene(self))
        self.setRenderHints(QtGui.QPainter.RenderHint.Antialiasing | QtGui.QPainter.RenderHint.TextAntialiasing)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self._args = None

    # ------------------------------------------------------------------ drawing helpers
    def _beam(self, pts, color, width=3.0, dash=False, arrow=True, offset=0.0):
        """Polyline through pts, shifted sideways by offset (parallel beams of several colours)."""
        if offset:
            pts = _offset(pts, offset)
        path = QtGui.QPainterPath(QtCore.QPointF(*pts[0]))
        for p in pts[1:]:
            path.lineTo(QtCore.QPointF(*p))
        it = self.scene().addPath(path, _pen(color, width, dash))
        it.setZValue(1)
        if arrow:
            for a, b in zip(pts, pts[1:]):
                if math.dist(a, b) > 70:
                    self._arrow(a, b, color)

    def _arrow(self, a, b, color):
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        s = 6
        poly = QtGui.QPolygonF([QtCore.QPointF(mx + s * math.cos(ang), my + s * math.sin(ang)),
                                QtCore.QPointF(mx + s * math.cos(ang + 2.5), my + s * math.sin(ang + 2.5)),
                                QtCore.QPointF(mx + s * math.cos(ang - 2.5), my + s * math.sin(ang - 2.5))])
        it = self.scene().addPolygon(poly, QtGui.QPen(QtCore.Qt.PenStyle.NoPen), QtGui.QColor(color))
        it.setZValue(1.5)

    def _mirror(self, x, y, label, comp, used, key, angle=45, sub=""):
        """A dichroic drawn as a slanted plate plus a label box beside it."""
        t = theme.current()
        L = 46
        dx, dy = L / 2 * math.cos(math.radians(angle)), L / 2 * math.sin(math.radians(angle))
        plate = self.scene().addLine(x - dx, y + dy, x + dx, y - dy, QtGui.QPen(QtGui.QColor(t.text2), 4))
        plate.setZValue(3)
        curve = None
        if comp is not None:
            curve = comp.transmission() if used == "T" else comp.reflection()
        return curve, plate

    def _text(self, x, y, text, color=None, size=8.0, bold=False, anchor="left"):
        t = theme.current()
        f = QtGui.QFont()
        f.setPointSizeF(size)
        if bold:
            f.setWeight(QtGui.QFont.Weight.DemiBold)
        it = self.scene().addSimpleText(text, f)
        it.setBrush(QtGui.QColor(color or t.text2))
        w = it.boundingRect().width()
        it.setPos(x - (w if anchor == "right" else w / 2 if anchor == "center" else 0), y)
        it.setZValue(4)
        return it

    # ------------------------------------------------------------------ main
    def show_setup(self, cfg, scope, sample, channels, dyes, state=None):
        """channels: the planned channels. state: engine.light_state() to show what is lit right now,
        or None to show the plan (what the planned channels would use)."""
        self._args = (cfg, scope, sample, channels, dyes, state)
        self._draw()

    def set_state(self, state):
        if self._args is not None:
            self._args = (*self._args[:5], state)
            self._draw()

    def _shutter(self, x, y, name, sh, vertical_beam=False):
        """A shutter blade across the beam at (x, y): solid when closed, swung aside when open."""
        t = theme.current()
        sc = self.scene()
        col = QtGui.QColor(t.text if not sh["open"] else t.text2)
        if sh["open"]:
            # blade swung aside, parallel to the beam
            r = QtCore.QRectF(x - 14, y - 22, 28, 6) if not vertical_beam else QtCore.QRectF(x + 16, y - 14, 6, 28)
            blade = sc.addRect(r, QtGui.QPen(col, 1), QtGui.QBrush(QtCore.Qt.BrushStyle.NoBrush))
        else:
            r = QtCore.QRectF(x - 4, y - 17, 8, 34) if not vertical_beam else QtCore.QRectF(x - 17, y - 4, 34, 8)
            blade = sc.addRect(r, QtGui.QPen(col, 1), QtGui.QBrush(col))
        blade.setZValue(3.5)
        state = "open" if sh["open"] else "closed"
        tip = f"{name}: {state} ({sh['mode']}" + (", click to toggle)" if sh["mode"] == "manual" else
                                                   ", open during acquisition)")
        hit = sc.addRect(QtCore.QRectF(x - 22, y - 30, 44, 60), QtGui.QPen(QtCore.Qt.PenStyle.NoPen))
        hit.setZValue(5)
        hit.setToolTip(tip)
        hit.setData(0, f"shutter:{name}" if sh["mode"] == "manual" else None)
        if sh["mode"] == "manual":
            hit.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        lab = self._text(x, y + 22, f"{name}\n{state}", color=t.warning if not sh["open"] else t.text2, size=7.5,
                         anchor="center")
        lab.setData(0, hit.data(0))

    def mousePressEvent(self, e):
        for it in self.items(e.position().toPoint()):
            key = it.data(0)
            if isinstance(key, str) and key.startswith("shutter:"):
                self.element_clicked.emit(key)
                return
        super().mousePressEvent(e)

    def _draw(self):
        if self._args is None:
            return
        cfg, scope, sample, channels, dyes, state = self._args
        t = theme.current()
        sc = self.scene()
        sc.clear()
        sc.setBackgroundBrush(QtGui.QColor(t.window))
        paths = om.light_paths(cfg, scope)
        comps = paths.components
        main = comps.get(scope.get("main_dichroic") or "")
        n_led = len(cfg["leds"])
        n_cam = len(cfg["cameras"])
        live = state is not None
        dim = t.border
        shutters = (state or {}).get("shutters") or {}

        # --- what is lit / acquiring
        if live:
            led_st = [state["leds"][j]["status"] if j < len(state["leds"]) else "off" for j in range(n_led)]
            led_blk = [state["leds"][j]["blocked"] if j < len(state["leds"]) else False for j in range(n_led)]
            led_lit = [led_st[j] in ("on", "pulsed") and not led_blk[j] for j in range(n_led)]
            las = state["laser"]
            laser_lit = las["status"] in ("on", "firing") and not las["blocked"]
            laser_armed = las["status"] == "armed" and not las["blocked"]
            cam_st = {i: state["cameras"].get(i, "idle") for i in range(n_cam)}
            chans = state.get("channels") or []
        else:
            used = {c["led"] for c in channels}
            led_st = ["planned" if j in used else "unused" for j in range(n_led)]
            led_blk = [False] * n_led
            led_lit = [j in used for j in range(n_led)]
            laser_lit, laser_armed = False, True
            cam_st = {i: ("planned" if any(c["camera"] == i for c in channels) else "unused") for i in range(n_cam)}
            chans = channels
        cam_on = {i: cam_st[i] not in ("idle", "unused") for i in range(n_cam)}
        any_light = any(led_lit) or laser_lit

        AX = 470
        Y_SAMPLE, Y_OBJ, Y_LASER, Y_DICH = 30, 105, 180, 290
        Y_SPLIT, Y_EM, Y_CAM = 405, 500, 595

        # --- sample and objective
        fl = [f"{s}: {n}" for s, n in (sample.get("fluorophores") or {}).items() if n]
        if sample.get("opsin"):
            fl.append(f"opsin: {sample['opsin']}")
        sc.addItem(_Node(self, AX, Y_SAMPLE, "Sample", "; ".join(fl) or "no fluorophore chosen", w=360, h=44,
                         tooltip="\n".join(fl)))
        obj = QtGui.QPolygonF([QtCore.QPointF(AX - 40, Y_OBJ - 18), QtCore.QPointF(AX + 40, Y_OBJ - 18),
                               QtCore.QPointF(AX + 22, Y_OBJ + 18), QtCore.QPointF(AX - 22, Y_OBJ + 18)])
        o = sc.addPolygon(obj, QtGui.QPen(QtGui.QColor(t.border), 1), QtGui.QColor(t.control))
        o.setZValue(2)
        self._text(AX - 52, Y_OBJ - 8, "objective", anchor="right")

        # shutters by position
        sh_led = {}  # led j -> [(name, sh)] on that LED's own beam
        sh_all = []  # on the combined LED beam
        sh_laser = []
        for name, sh in shutters.items():
            led_cov = sorted(int(c.split(":")[1]) for c in sh["covers"] if c.startswith("led:"))
            if "laser" in sh["covers"]:
                sh_laser.append((name, sh))
            if len(led_cov) > 1 and len(led_cov) == n_led:
                sh_all.append((name, sh))
            else:
                for j in led_cov:
                    sh_led.setdefault(j, []).append((name, sh))

        # --- excitation: LEDs -> (shutter) -> filters -> combine -> (shutter) -> main dichroic -> sample
        x_led, x_filt, x_join = 60, 255, 360
        all_open = all(sh["open"] for _, sh in sh_all)
        for j, led in enumerate(cfg["leds"]):
            y = Y_DICH + (j - (n_led - 1) / 2) * 82
            col = om.wavelength_color(float(led.get("center_nm") or 470))
            src_on = led_st[j] in ("on", "pulsed", "planned")
            status = {"pulsed": "pulsed by the board", "on": "on", "off": "off", "planned": "used by the plan",
                      "unused": "not used by the plan"}[led_st[j]]
            if live and led_blk[j] and src_on:
                status += ", blocked by a shutter"
            node = _Node(self, x_led, y, led["name"], status, om.led_spectrum(led), "", key=f"led:{j}", w=120,
                         tooltip=f"{led.get('center_nm', '?')} nm, FWHM {led.get('fwhm_nm', '?')} nm")
            if live and src_on:
                node.setPen(QtGui.QPen(QtGui.QColor(col), 2))
            sc.addItem(node)
            fname = scope.get("led_filters", {}).get(str(j)) or ""
            fc = comps.get(fname)
            sc.addItem(_Node(self, x_filt, y, fname or "no excitation filter", fc.describe() if fc else "",
                             fc.transmission() if fc else None, "T", key=f"component:{fname}" if fc else None,
                             w=130, tooltip="Excitation filter"))
            own = sh_led.get(j, [])
            through_own = src_on and all(sh["open"] for _, sh in own)
            x_sh = (x_led + 60 + x_filt - 65) / 2
            self._beam([(x_led + 60, y), (x_sh if own else x_filt - 65, y)], col if src_on else dim,
                       3 if src_on else 1.5, dash=not src_on, arrow=False)
            for name, sh in own:
                self._shutter(x_sh, y, name, sh)
            if own:
                self._beam([(x_sh, y), (x_filt - 65, y)], col if through_own else dim, 3 if through_own else 1.5,
                           dash=not through_own, arrow=False)
            lit_here = through_own and paths.excitation[j].max() > 1e-3
            self._beam([(x_filt + 65, y), (x_join, y), (x_join, Y_DICH), (AX - 60 if sh_all else AX, Y_DICH)],
                       col if lit_here else dim, 3 if lit_here else 1.5, dash=not lit_here,
                       offset=(j - (n_led - 1) / 2) * 4)
            to_sample = lit_here and all_open
            if sh_all:
                self._beam([(AX - 60, Y_DICH), (AX, Y_DICH)], col if to_sample else dim,
                           3 if to_sample else 1.5, dash=not to_sample, arrow=False, offset=(j - (n_led - 1) / 2) * 4)
            if to_sample:
                self._beam([(AX, Y_DICH), (AX, Y_SAMPLE + 22)], col, 3, offset=-(14 + j * 5), arrow=j == 0)
        for name, sh in sh_all:
            self._shutter(AX - 62, Y_DICH, name, sh)
        if n_led > 1:
            self._text(x_join - 6, Y_DICH + 8, "combiner", size=8, anchor="right")

        # --- main dichroic
        self._mirror(AX, Y_DICH, "", main, "R", None, angle=45)
        sc.addItem(_Node(self, AX + 150, Y_DICH + 15, scope.get("main_dichroic") or "no main dichroic",
                         main.describe() if main else "", main.transmission() if main else None, "T",
                         key=f"component:{scope.get('main_dichroic')}" if main else None, w=175,
                         tooltip="Main dichroic: excitation is reflected up to the sample, emission transmitted down"))

        # --- opto laser
        lnm = om.laser_nm(cfg, scope)
        if lnm:
            lcol = om.wavelength_color(lnm)
            if live:
                lstat = {"off": "off", "on": "on (static)", "armed": "armed: plan will fire",
                         "firing": "firing (stimulation)"}[state["laser"]["status"]]
                if state["laser"]["blocked"] and state["laser"]["status"] != "off":
                    lstat += ", blocked"
            else:
                lstat = "fires during planned stimulation"
            node = _Node(self, AX + 360, Y_LASER, cfg["laser"].get("name", "Opto laser"), f"{lnm:.0f} nm, {lstat}",
                         key="laser", w=150, h=44, tooltip="Opto-stimulation laser")
            if live and state["laser"]["status"] != "off":
                node.setPen(QtGui.QPen(QtGui.QColor(lcol), 2))
            sc.addItem(node)
            sc.addItem(_Node(self, AX + 165, Y_LASER, "Galvo scan head", "targets ROIs", w=120, h=40))
            src = live and state["laser"]["status"] != "off" or not live
            x_sh = AX + 260
            self._beam([(AX + 285, Y_LASER), (x_sh if sh_laser else AX + 225, Y_LASER)], lcol if src else dim,
                       2.5 if src else 1.5, dash=not (live and src and laser_lit), arrow=False)
            for name, sh in sh_laser:
                self._shutter(x_sh, Y_LASER, name, sh)
            through = src and all(sh["open"] for _, sh in sh_laser)
            if sh_laser:
                self._beam([(x_sh, Y_LASER), (AX + 225, Y_LASER)], lcol if through else dim,
                           2.5 if through else 1.5, dash=not (through and laser_lit), arrow=False)
            beam_lit = through and (laser_lit or laser_armed)
            self._beam([(AX + 105, Y_LASER), (AX, Y_LASER), (AX, Y_SAMPLE + 22)], lcol if beam_lit else dim,
                       3 if (through and laser_lit) else 2 if beam_lit else 1.5, dash=not (through and laser_lit))
            self._text(AX + 8, Y_LASER + 4, "laser coupling", size=8)

        # --- emission: sample -> objective -> main dichroic -> splitter -> filters -> cameras
        cps = scope.get("camera_paths", {})
        split_name = next((cps.get(str(i), {}).get("splitter") for i in range(n_cam)
                           if cps.get(str(i), {}).get("splitter")), "")
        split = comps.get(split_name or "")
        branch = {}
        for i in range(n_cam):
            cp = cps.get(str(i), {})
            if split is not None and cp.get("splitter") == split_name:
                branch[i] = "reflect" if cp.get("splitter_use") == "reflect" else "transmit"
            else:
                branch[i] = "direct"
        det_col = {}
        for i in range(n_cam):
            c = om.band_center(paths.detection[i])
            det_col[i] = om.wavelength_color(c) if c else t.text2
        # live: fluorescence of the chosen fluorophores excited by what is lit now and reaching each camera;
        # plan: towards the planned cameras
        if live:
            chosen = [dyes[n] for n in (sample.get("fluorophores") or {}).values() if n and n in dyes]
            lit_leds = [j for j in range(n_led) if led_lit[j]]
            reach = om.emission_at_cameras(cfg, scope, chosen, lit_leds, laser_lit)
            em_on = {i: reach.get(i, 0.0) > 0.02 for i in range(n_cam)}
        else:
            em_on = {i: cam_on[i] for i in range(n_cam)}

        k = 0
        for i in range(n_cam):
            if em_on[i]:
                self._beam([(AX, Y_SAMPLE + 22), (AX, Y_DICH)], det_col[i], 2.5, offset=14 + k * 5, arrow=k == 0)
                k += 1
        if split is not None:
            self._mirror(AX, Y_SPLIT, "", split, "T", None, angle=45)
            sc.addItem(_Node(self, AX - 150, Y_SPLIT, split_name, split.describe(), split.transmission(), "T",
                             key=f"component:{split_name}", w=170, tooltip="Camera splitter dichroic"))
            k = 0
            for i in range(n_cam):
                if em_on[i]:
                    self._beam([(AX, Y_DICH), (AX, Y_SPLIT)], det_col[i], 2.5, offset=k * 5, arrow=k == 0)
                    k += 1
            if k == 0:
                self._beam([(AX, Y_DICH), (AX, Y_SPLIT)], dim, 1.5, dash=True, arrow=False)

        x_direct = AX
        pos = {}
        for i in range(n_cam):
            if branch[i] == "reflect":
                pos[i] = ("h", AX + 200, Y_SPLIT)
            elif branch[i] == "transmit":
                pos[i] = ("v", AX, Y_CAM)
            else:
                pos[i] = ("v", x_direct, Y_CAM)
                x_direct += 200
        for i in range(n_cam):
            cp = cps.get(str(i), {})
            em = comps.get(cp.get("emission") or "")
            on = em_on[i]
            col = det_col[i] if on else dim
            w_ = 3 if on else 1.5
            mode, x, _y = pos[i]
            if mode == "h":
                xf, xc = AX + 175, AX + 360
                self._beam([(AX, Y_SPLIT), (xf - 70, Y_SPLIT)], col, w_, dash=not on)
                self._beam([(xf + 70, Y_SPLIT), (xc - 70, Y_SPLIT)], col, w_, dash=not on, arrow=False)
                fpos, cpos = (xf, Y_SPLIT), (xc, Y_SPLIT)
            else:
                ystart = Y_SPLIT if branch[i] == "transmit" else Y_DICH
                if branch[i] == "direct" and x != AX:
                    self._beam([(AX, ystart), (AX, ystart + 40), (x, ystart + 40), (x, Y_EM - 35)], col, w_,
                               dash=not on)
                else:
                    self._beam([(AX, ystart), (AX, Y_EM - 35)], col, w_, dash=not on)
                self._beam([(x, Y_EM + 35), (x, Y_CAM - 35)], col, w_, dash=not on, arrow=False)
                fpos, cpos = (x, Y_EM), (x, Y_CAM)
            sc.addItem(_Node(self, *fpos, cp.get("emission") or "no emission filter", em.describe() if em else "",
                             em.transmission() if em else None, "T",
                             key=f"component:{cp.get('emission')}" if em else None, w=140,
                             tooltip="Emission filter"))
            cam_ch = [c["suffix"] for c in chans if c["camera"] == i]
            st = cam_st[i]
            sub = {"idle": "idle", "unused": "not used by the plan"}.get(st, st)
            if cam_ch:
                sub += ": " + ", ".join(cam_ch) + (" (multiplexed)" if len(cam_ch) > 1 else "")
            node = _Node(self, *cpos, f"Camera {i} · {cfg['cameras'][i]['suffix']}", sub, paths.detection[i], "",
                         key=f"camera:{i}", w=150,
                         tooltip="Camera; curve = everything this camera can see (all filters in its path)")
            if cam_on[i] and live:
                node.setPen(QtGui.QPen(QtGui.QColor(t.error if st == "recording" else t.accent), 2))
            sc.addItem(node)

        note = QtWidgets.QGraphicsTextItem(
            ("Live: coloured beams carry light now; grey dashed paths are dark. Pulsed LEDs alternate faster than "
             "the display, so both show while they run. Click a manual shutter to open or close it. "
             if live else "Plan: coloured beams are used by the chosen channels. ")
            + "Curves: transmission (T) of each element, 380-750 nm. Click an element to open it in the "
              "spectrum explorer.")
        fnote = QtGui.QFont()
        fnote.setPointSizeF(9)
        note.setFont(fnote)
        note.setDefaultTextColor(QtGui.QColor(t.text2))
        note.setTextWidth(250)
        note.setPos(0, Y_EM - 20)
        sc.addItem(note)
        r = sc.itemsBoundingRect().adjusted(-20, -20, 20, 20)
        sc.setSceneRect(r)
        self.fitInView(r, QtCore.Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fitInView(self.scene().sceneRect(), QtCore.Qt.AspectRatioMode.KeepAspectRatio)


def _pen(color, width, dash):
    p = QtGui.QPen(QtGui.QColor(color), width)
    p.setCapStyle(QtCore.Qt.PenCapStyle.FlatCap)
    p.setJoinStyle(QtCore.Qt.PenJoinStyle.MiterJoin)
    if dash:
        p.setStyle(QtCore.Qt.PenStyle.DashLine)
    return p


def _offset(pts, d):
    """Shift a polyline of axis-aligned segments sideways by d (to the left of the direction of travel)."""
    normals = []
    for a, b in zip(pts, pts[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy) or 1.0
        normals.append((-dy / L, dx / L))
    out = []
    for k, (x, y) in enumerate(pts):
        near = [normals[j] for j in (k - 1, k) if 0 <= j < len(normals)]
        nx = next((n[0] for n in near if abs(n[0]) > 1e-9), 0.0)
        ny = next((n[1] for n in near if abs(n[1]) > 1e-9), 0.0)
        out.append((x + nx * d, y + ny * d))
    return out
