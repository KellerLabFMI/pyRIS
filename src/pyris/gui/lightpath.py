"""Light-path diagram of the current microscope (upright: cameras on top, the objective looking
down at the sample below): LEDs and their excitation filters, the main dichroic, objective and
sample, the opto laser, the camera splitter and emission filters.

Every element can be dragged to match the real set-up; positions are kept per microscope in
optics.yaml (`layout`), and the beams follow. "Reset layout" goes back to the default.

Beams are drawn in the colour of the light they carry. Each optical element shows a small curve of
the transmission (or reflection) that the beam actually uses; click an element to show it in the
spectrum explorer. Everything is computed from engine/optics.py, nothing here is a model.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..engine import optics as om
from ..engine.config import installed_cameras
from labstyle import SIZE

from . import theme

SPARK_LO, SPARK_HI = 380.0, 750.0


def _font(small=True, bold=False):
    """The application font in a labstyle size. This view is painted by hand (guidelines 3.8), so its
    items need their font set; sizes come from labstyle's SIZE, colours from its COLOR tokens.
    Beam and spectrum colours are the colour of the light's wavelength: data, not style."""
    f = QtWidgets.QApplication.font()
    f.setPixelSize(SIZE["font_small"] if small else SIZE["font"])
    if bold:
        f.setWeight(f.Weight.DemiBold)
    return f
BOX_W, BOX_H = 160, 70


class _Node(QtWidgets.QGraphicsRectItem):
    """A box with a title, a subtitle and an optional transmission sparkline."""

    def __init__(self, view, x, y, title, subtitle="", curve=None, curve_label="", key=None, w=BOX_W, h=BOX_H,
                 tooltip="", drag=None, anchor_offset=(0.0, 0.0), outline=True):
        """drag: layout key; the box can then be dragged, and its anchor (pos - anchor_offset) is
        reported to the view on release. key: what a click opens in the spectrum explorer."""
        super().__init__(-w / 2, -h / 2, w, h)
        t = theme.current()
        self.view = view
        self.key = key
        self.drag = drag
        self.anchor_offset = anchor_offset
        self._press = None
        self.setPos(x, y)
        if drag:
            self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
            self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
            self.setAcceptHoverEvents(True)
            tip = "Drag to match your set-up"
            tooltip = f"{tooltip}\n{tip}" if tooltip else tip
        if not outline:
            self.setBrush(QtGui.QBrush(QtCore.Qt.BrushStyle.NoBrush))
            self.setPen(QtGui.QPen(QtCore.Qt.PenStyle.NoPen))
        if outline:
            self.setBrush(QtGui.QColor(t.control))
            self.setPen(QtGui.QPen(QtGui.QColor(t.border), 1))
        self.outline = outline
        self.setZValue(2)
        if tooltip:
            self.setToolTip(tooltip)
        if key and not drag:
            self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            self.setAcceptHoverEvents(True)
        if not title:
            return
        f = _font(small=False, bold=True)
        txt = QtWidgets.QGraphicsSimpleTextItem(_elide(title, f, w - 10), self)
        txt.setFont(f)
        txt.setBrush(QtGui.QColor(t.text))
        txt.setPos(-w / 2 + 6, -h / 2 + 3)
        if subtitle:
            f2 = _font()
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
            f = _font()
            lab = QtWidgets.QGraphicsSimpleTextItem(label, self)
            lab.setFont(f)
            lab.setBrush(QtGui.QColor(t.text2))
            lab.setPos(x1 - lab.boundingRect().width(), -h / 2 + 3)

    def hoverEnterEvent(self, e):
        if self.outline:
            self._pen = self.pen()
            self.setPen(QtGui.QPen(QtGui.QColor(theme.current().accent), 1.5))
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        if self.outline:
            self.setPen(getattr(self, "_pen", QtGui.QPen(QtGui.QColor(theme.current().border), 1)))
        super().hoverLeaveEvent(e)

    def mousePressEvent(self, e):
        self._press = QtCore.QPointF(self.pos())
        if self.drag:
            self.setZValue(10)
        super().mousePressEvent(e)
        if self.key or self.drag:
            e.accept()  # so the release (click or end of drag) comes here

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        moved = self._press is not None and (self.pos() - self._press).manhattanLength() > 3
        if moved and self.drag:
            ax, ay = self.anchor_offset
            self.view.layout_moved.emit(self.drag, float(self.pos().x() - ax), float(self.pos().y() - ay))
        elif self.key:
            self.view.element_clicked.emit(self.key)


def _elide(text, font, width):
    return QtGui.QFontMetricsF(font).elidedText(str(text), QtCore.Qt.TextElideMode.ElideRight, width)


class LightPathView(QtWidgets.QGraphicsView):
    element_clicked = QtCore.Signal(str)  # "component:<name>", "led:<j>", "camera:<i>", "laser", "dye:<name>"
    layout_moved = QtCore.Signal(str, float, float)  # layout key, new anchor position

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

    def _plate(self, parent, x, y, slant, length=46, width=4):
        """A dichroic plate at local (x, y) of parent. slant '\\': top-left to bottom-right (turns light
        coming from the left down, light going up to the left); '/': the other way."""
        t = theme.current()
        d = length / 2 / math.sqrt(2)
        if slant == "\\":
            line = QtWidgets.QGraphicsLineItem(x - d, y - d, x + d, y + d, parent)
        else:
            line = QtWidgets.QGraphicsLineItem(x - d, y + d, x + d, y - d, parent)
        line.setPen(QtGui.QPen(QtGui.QColor(t.text2), width))
        line.setZValue(3)
        return line

    def _text(self, x, y, text, color=None, size=8.0, bold=False, anchor="left"):
        t = theme.current()
        f = _font(small=size < 9.5, bold=bold)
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
        lab = self._text(x, y + 22, f"{name}\n{state}", color=t.text2, size=7.5,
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
        cams = installed_cameras(cfg)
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
            cam_st = {i: state["cameras"].get(i, "idle") for i in cams}
            chans = state.get("channels") or []
        else:
            used = {c["led"] for c in channels}
            led_st = ["planned" if j in used else "unused" for j in range(n_led)]
            led_blk = [False] * n_led
            led_lit = [j in used for j in range(n_led)]
            laser_lit, laser_armed = False, True
            cam_st = {i: ("planned" if any(c["camera"] == i for c in channels) else "unused") for i in cams}
            chans = channels
        cam_on = {i: cam_st[i] not in ("idle", "unused") for i in cams}

        # --- layout: default positions (upright microscope), overridden by dragged positions
        AX = 470
        Y_CAM, Y_EM, Y_SPLIT, Y_DICH, Y_LASER, Y_OBJ, Y_SAMPLE = 40, 150, 265, 380, 470, 545, 615
        saved = scope.get("layout") or {}

        def P(key, x, y):
            v = saved.get(key)
            return (float(v[0]), float(v[1])) if isinstance(v, (list, tuple)) and len(v) == 2 else (x, y)

        # --- sample and objective (objective looks down at the sample)
        fl = [f"{s}: {n}" for s, n in (sample.get("fluorophores") or {}).items() if n]
        if sample.get("opsin"):
            fl.append(f"opsin: {sample['opsin']}")
        S = P("sample", AX, Y_SAMPLE)
        sc.addItem(_Node(self, *S, "Sample", "; ".join(fl) or "no fluorophore chosen", w=360, h=44,
                         tooltip="\n".join(fl) or "Sample", drag="sample"))
        S_top = (S[0], S[1] - 22)
        O = P("objective", AX, Y_OBJ)
        on = _Node(self, *O, "", w=90, h=40, outline=False, drag="objective", tooltip="Objective")
        poly = QtWidgets.QGraphicsPolygonItem(QtGui.QPolygonF([
            QtCore.QPointF(-40, -18), QtCore.QPointF(40, -18), QtCore.QPointF(22, 18), QtCore.QPointF(-22, 18)]), on)
        poly.setPen(QtGui.QPen(QtGui.QColor(t.border), 1))
        poly.setBrush(QtGui.QColor(t.control))
        sc.addItem(on)
        self._text(O[0] - 52, O[1] - 8, "objective", anchor="right")
        D = P("dichroic", AX, Y_DICH)  # main dichroic plate (on the axis)
        C = (O[0], (D[1] + O[1]) / 2 + 15) if (D[1] + O[1]) / 2 + 15 < O[1] - 25 else (O[0], O[1] - 30)

        def route_v(p, q):
            if abs(p[0] - q[0]) < 0.5:
                return [p, q]
            m = (p[1] + q[1]) / 2
            return [p, (p[0], m), (q[0], m), q]

        def route_h(p, q):
            if abs(p[1] - q[1]) < 0.5:
                return [p, q]
            m = (p[0] + q[0]) / 2
            return [p, (m, p[1]), (m, q[1]), q]

        def join(*parts):
            out = list(parts[0])
            for prt in parts[1:]:
                out += list(prt[1:]) if out and prt and math.dist(out[-1], prt[0]) < 0.5 else list(prt)
            return _dedupe(out)

        down_to_sample_from_D = join(route_v(D, (O[0], O[1] - 18)), [(O[0], O[1] - 18), (O[0], O[1] + 18)],
                                     route_v((O[0], O[1] + 18), S_top))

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

        # --- excitation: LEDs -> (shutter) -> filters -> combine -> (shutter) -> main dichroic -> down to sample
        all_open = all(sh["open"] for _, sh in sh_all)
        x_in = D[0] - 62  # where the combined LED beam enters (shutter for all LEDs here)
        filt_right = []
        for j, led in enumerate(cfg["leds"]):
            y0 = Y_DICH + (j - min(1, n_led - 1) / 2) * 82  # more than two go on below, the splitters are above
            Lp = P(f"led:{j}", 60, y0)
            Fp = P(f"exfilter:{j}", 255, y0)
            filt_right.append(Fp[0] + 65)
        x_join = max(filt_right + [0]) + 35
        x_join = min(x_join, x_in - 10) if x_in - 10 > max(filt_right + [0]) else x_join
        for j, led in enumerate(cfg["leds"]):
            y0 = Y_DICH + (j - min(1, n_led - 1) / 2) * 82  # more than two go on below, the splitters are above
            Lp = P(f"led:{j}", 60, y0)
            Fp = P(f"exfilter:{j}", 255, y0)
            col = om.wavelength_color(float(led.get("center_nm") or 470))
            src_on = led_st[j] in ("on", "pulsed", "planned")
            status = {"pulsed": "pulsed by the board", "on": "on", "off": "off", "planned": "used by the plan",
                      "unused": "not used by the plan"}[led_st[j]]
            if live and led_blk[j] and src_on:
                status += ", blocked by a shutter"
            node = _Node(self, *Lp, led["name"], status, om.led_spectrum(led), "", key=f"led:{j}", w=120,
                         tooltip=f"{led.get('center_nm', '?')} nm, FWHM {led.get('fwhm_nm', '?')} nm",
                         drag=f"led:{j}")
            if live and src_on:
                node.setPen(QtGui.QPen(QtGui.QColor(col), 2))
            sc.addItem(node)
            fname = scope.get("led_filters", {}).get(str(j)) or ""
            fc = comps.get(fname)
            sc.addItem(_Node(self, *Fp, fname or "no excitation filter", fc.describe() if fc else "",
                             fc.transmission() if fc else None, "T", key=f"component:{fname}" if fc else None,
                             w=130, tooltip="Excitation filter", drag=f"exfilter:{j}"))
            own = sh_led.get(j, [])
            through_own = src_on and all(sh["open"] for _, sh in own)
            a, b = (Lp[0] + 60, Lp[1]), (Fp[0] - 65, Fp[1])
            seg = route_h(a, b)
            if own:
                mid = ((a[0] + b[0]) / 2, a[1])
                self._beam(route_h(a, mid), col if src_on else dim, 3 if src_on else 1.5, dash=not src_on,
                           arrow=False)
                for name, sh in own:
                    self._shutter(mid[0], mid[1], name, sh)
                self._beam(route_h(mid, b), col if through_own else dim, 3 if through_own else 1.5,
                           dash=not through_own, arrow=False)
            else:
                self._beam(seg, col if src_on else dim, 3 if src_on else 1.5, dash=not src_on, arrow=False)
            lit_here = through_own and paths.excitation[j].max() > 1e-3
            end = (x_in if sh_all else D[0], D[1])
            self._beam(_dedupe([(Fp[0] + 65, Fp[1]), (x_join, Fp[1]), (x_join, D[1]), end]),
                       col if lit_here else dim, 3 if lit_here else 1.5, dash=not lit_here,
                       offset=(j - (n_led - 1) / 2) * 4)
            to_sample = lit_here and all_open
            if sh_all:
                self._beam([(x_in, D[1]), D], col if to_sample else dim,
                           3 if to_sample else 1.5, dash=not to_sample, arrow=False, offset=(j - (n_led - 1) / 2) * 4)
            if to_sample:
                self._beam(down_to_sample_from_D, col, 3, offset=(14 + j * 5), arrow=j == 0)
        for name, sh in sh_all:
            self._shutter(x_in, D[1], name, sh)
        if n_led > 1:
            self._text(x_join - 6, D[1] + 8, "combiner", size=8, anchor="right")

        # --- main dichroic: plate on the axis, label box beside it (drag the box to move both)
        off = (150.0, 15.0)
        dn = _Node(self, D[0] + off[0], D[1] + off[1], scope.get("main_dichroic") or "no main dichroic",
                   main.describe() if main else "", main.transmission() if main else None, "T",
                   key=f"component:{scope.get('main_dichroic')}" if main else None, w=175, drag="dichroic",
                   anchor_offset=off,
                   tooltip="Primary dichroic: excitation is reflected down to the sample, emission goes up through it")
        self._plate(dn, -off[0], -off[1], "\\")
        sc.addItem(dn)

        # --- opto laser: laser -> (shutter) -> galvos -> coupling dichroic -> objective -> sample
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
            Lz = P("laser", AX + 360, Y_LASER)
            G = P("galvo", AX + 165, Y_LASER)
            node = _Node(self, *Lz, cfg["laser"].get("name") or "Opto laser", f"{lnm:.0f} nm, {lstat}",
                         key="laser", w=150, h=44, tooltip="Opto-stimulation laser", drag="laser")
            if live and state["laser"]["status"] != "off":
                node.setPen(QtGui.QPen(QtGui.QColor(lcol), 2))
            sc.addItem(node)
            sc.addItem(_Node(self, *G, "Galvo scan head", "targets ROIs", w=120, h=40, drag="galvo"))
            src = live and state["laser"]["status"] != "off" or not live
            a, b = (Lz[0] - 75, Lz[1]), (G[0] + 60, G[1])
            mid = ((a[0] + b[0]) / 2, a[1])
            self._beam(route_h(a, mid if sh_laser else b), lcol if src else dim,
                       2.5 if src else 1.5, dash=not (live and src and laser_lit), arrow=False)
            for name, sh in sh_laser:
                self._shutter(mid[0], mid[1], name, sh)
            through = src and all(sh["open"] for _, sh in sh_laser)
            if sh_laser:
                self._beam(route_h(mid, b), lcol if through else dim,
                           2.5 if through else 1.5, dash=not (through and laser_lit), arrow=False)
            beam_lit = through and (laser_lit or laser_armed)
            path = join(route_h((G[0] - 60, G[1]), C), [C, (O[0], O[1] - 18)],
                        route_v((O[0], O[1] + 18), S_top))
            self._beam(path, lcol if beam_lit else dim,
                       3 if (through and laser_lit) else 2 if beam_lit else 1.5, dash=not (through and laser_lit))
            cpl = QtWidgets.QGraphicsRectItem(0, 0, 0, 0)
            sc.addItem(cpl)
            self._plate(cpl, C[0], C[1], "/", length=30, width=3)
            self._text(C[0] + 10, C[1] + 6, "laser coupling", size=8)

        # --- emission: sample -> objective -> main dichroic -> splitter -> filters -> cameras (up)
        cps = scope.get("camera_paths", {})
        chain = [n for n in om.splitter_order({i: cps.get(str(i), {}) for i in cams}) if n in comps]
        way = {i: [(n, use) for n, use in om.splitters(cps.get(str(i), {})) if n in comps] for i in cams}
        det_col = {}
        for i in cams:
            c = om.band_center(paths.detection[i])
            det_col[i] = om.wavelength_color(c) if c else t.text2
        if live:
            chosen = [dyes[n] for n in (sample.get("fluorophores") or {}).values() if n and n in dyes]
            lit_leds = [j for j in range(n_led) if led_lit[j]]
            reach = om.emission_at_cameras(cfg, scope, chosen, lit_leds, laser_lit)
            em_on = {i: reach.get(i, 0.0) > 0.02 for i in cams}
        else:
            em_on = {i: cam_on[i] for i in cams}

        up_to_D = join(route_v(S_top, (O[0], O[1] + 18)), [(O[0], O[1] + 18), (O[0], O[1] - 18)],
                       route_v((O[0], O[1] - 18), D))
        k = 0
        for i in cams:
            if em_on[i]:
                self._beam(up_to_D, det_col[i], 2.5, offset=14 + k * 5, arrow=k == 0)
                k += 1
        # one splitter above the other: each sends a part to the side, the rest goes on
        STEP = Y_SPLIT - Y_EM
        at = {n: P("splitter" if k == 0 else f"splitter:{k}", AX, Y_SPLIT - k * STEP) for k, n in enumerate(chain)}
        for m_, name in enumerate(chain):
            Sp, before = at[name], at[chain[m_ - 1]] if m_ else D
            soff = (-150.0, 0.0)
            snode = _Node(self, Sp[0] + soff[0], Sp[1] + soff[1], name, comps[name].describe(),
                          comps[name].transmission(), "T", key=f"component:{name}", w=170,
                          tooltip="Camera splitter dichroic", drag="splitter" if m_ == 0 else f"splitter:{m_}", anchor_offset=soff)
            self._plate(snode, -soff[0], -soff[1], "/")
            sc.addItem(snode)
            k = 0
            for i in cams:
                if em_on[i] and name in [n for n, _ in way[i]]:
                    self._beam(route_v(before, Sp), det_col[i], 2.5, offset=k * 5, arrow=k == 0)
                    k += 1
            if k == 0:
                self._beam(route_v(before, Sp), dim, 1.5, dash=True, arrow=False)

        n_direct = 0
        up = Y_SPLIT - max(0, len(chain) - 1) * STEP
        for i in cams:
            cp = cps.get(str(i), {})
            em = comps.get(cp.get("emission") or "")
            on_ = em_on[i]
            col = det_col[i] if on_ else dim
            w_ = 3 if on_ else 1.5
            last, use = way[i][-1] if way[i] else ("", "")
            if use == "reflect":
                Sp = at[last]
                y = Y_SPLIT - chain.index(last) * STEP
                Fp = P(f"emfilter:{i}", AX + 175, y)
                Cp = P(f"camera:{i}", AX + 360, y)
                self._beam(route_h(Sp, (Fp[0] - 70, Fp[1])), col, w_, dash=not on_)
                self._beam(route_h((Fp[0] + 70, Fp[1]), (Cp[0] - 75, Cp[1])), col, w_, dash=not on_, arrow=False)
            else:
                xd = AX if last else AX + 200 * n_direct
                n_direct += not last
                Fp = P(f"emfilter:{i}", xd, (up if last else Y_SPLIT) - STEP)
                Cp = P(f"camera:{i}", xd, (up if last else Y_SPLIT) - (Y_SPLIT - Y_CAM))
                start = at[last] if last else D
                self._beam(route_v(start, (Fp[0], Fp[1] + 35)), col, w_, dash=not on_)
                self._beam(route_v((Fp[0], Fp[1] - 35), (Cp[0], Cp[1] + 35)), col, w_, dash=not on_, arrow=False)
            sc.addItem(_Node(self, *Fp, cp.get("emission") or "no emission filter", em.describe() if em else "",
                             em.transmission() if em else None, "T",
                             key=f"component:{cp.get('emission')}" if em else None, w=140,
                             tooltip="Emission filter", drag=f"emfilter:{i}"))
            cam_ch = [c["suffix"] for c in chans if c["camera"] == i]
            st = cam_st[i]
            sub = {"idle": "idle", "unused": "not used by the plan"}.get(st, st)
            if cam_ch:
                sub += ": " + ", ".join(cam_ch) + (" (multiplexed)" if len(cam_ch) > 1 else "")
            node = _Node(self, *Cp, f"Camera {i} · {cfg['cameras'][i]['suffix']}", sub, paths.detection[i], "",
                         key=f"camera:{i}", w=150, drag=f"camera:{i}",
                         tooltip="Camera; curve = everything this camera can see (all filters in its path)")
            if cam_on[i] and live:
                node.setPen(QtGui.QPen(QtGui.QColor(t.accent), 2))
            sc.addItem(node)

        self._finish(
            ("Live: coloured beams carry light now; grey dashed paths are dark. Pulsed LEDs alternate faster than "
             "the display, so both show while they run. Click a manual shutter to open or close it. "
             if live else "Plan: coloured beams are used by the chosen channels. ")
            + "Curves: transmission (T) of each element, 380-750 nm. Click an element to open it in the "
              "spectrum explorer; drag it to match your set-up.", P("note", 0, Y_CAM - 20))

    def _finish(self, words, where):
        """The note beside the drawing, then the whole of it in view."""
        t, sc = theme.current(), self.scene()
        note = QtWidgets.QGraphicsTextItem(words)
        note.setFont(_font())
        note.setDefaultTextColor(QtGui.QColor(t.text2))
        note.setTextWidth(250)
        note.setPos(*where)
        sc.addItem(note)
        r = sc.itemsBoundingRect().adjusted(-20, -20, 20, 20)
        if getattr(self, "_keep_rect", None) is not None:
            r = r.united(self._keep_rect)  # while dragging, the view does not jump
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


def _dedupe(pts):
    out = []
    for p in pts:
        if not out or math.dist(out[-1], p) > 0.5:
            out.append(p)
    return out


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
