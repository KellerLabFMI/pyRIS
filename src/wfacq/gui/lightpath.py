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
    def show_setup(self, cfg, scope, sample, channels, dyes):
        self._args = (cfg, scope, sample, channels, dyes)
        self._draw()

    def _draw(self):
        if self._args is None:
            return
        cfg, scope, sample, channels, dyes = self._args
        t = theme.current()
        sc = self.scene()
        sc.clear()
        sc.setBackgroundBrush(QtGui.QColor(t.window))
        paths = om.light_paths(cfg, scope)
        comps = paths.components
        main = comps.get(scope.get("main_dichroic") or "")
        used_leds = sorted({c["led"] for c in channels})
        used_cams = sorted({c["camera"] for c in channels})

        AX = 470  # optical axis x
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

        # --- excitation: LEDs -> filters -> combine -> main dichroic -> objective -> sample
        n = max(1, len(cfg["leds"]))
        x_led, x_filt, x_join = 70, 225, 340
        for j, led in enumerate(cfg["leds"]):
            y = Y_DICH + (j - (n - 1) / 2) * 82
            col = om.wavelength_color(float(led.get("center_nm") or 470))
            active = j in used_leds
            spec = om.led_spectrum(led)
            sc.addItem(_Node(self, x_led, y, led["name"], f"{led.get('center_nm', '?')} nm, FWHM "
                                                           f"{led.get('fwhm_nm', '?')} nm" +
                             ("" if active else " (unused)"), spec, "", key=f"led:{j}", w=120,
                             tooltip="LED spectrum (Gaussian from centre and FWHM)"))
            fname = scope.get("led_filters", {}).get(str(j)) or ""
            fc = comps.get(fname)
            sc.addItem(_Node(self, x_filt, y, fname or "no excitation filter", fc.describe() if fc else "",
                             fc.transmission() if fc else None, "T", key=f"component:{fname}" if fc else None,
                             w=130, tooltip="Excitation filter"))
            delivered = paths.excitation[j]
            self._beam([(x_led + 60, y), (x_filt - 65, y)], col, 3 if active else 1.5, dash=not active, arrow=False)
            if delivered.max() > 1e-3:
                self._beam([(x_filt + 65, y), (x_join, y), (x_join, Y_DICH), (AX, Y_DICH)], col,
                           3 if active else 1.5, dash=not active, offset=(j - (n - 1) / 2) * 4)
                # after the dichroic, up to the sample
                self._beam([(AX, Y_DICH), (AX, Y_SAMPLE + 20)], col, 3 if active else 1.5, dash=not active,
                           offset=-(14 + j * 5), arrow=j == 0)
        if n > 1:
            self._text(x_join - 6, Y_DICH + 8, "combiner", size=8, anchor="right")

        # --- main dichroic
        curve, _ = self._mirror(AX, Y_DICH, "", main, "R", None, angle=45)
        sc.addItem(_Node(self, AX + 150, Y_DICH + 15, scope.get("main_dichroic") or "no main dichroic",
                         main.describe() if main else "",
                         main.transmission() if main else None, "T", key=(
                             f"component:{scope.get('main_dichroic')}" if main else None), w=175,
                         tooltip="Main dichroic: excitation is reflected up to the sample, emission transmitted down"))

        # --- opto laser
        lnm = om.laser_nm(cfg, scope)
        if lnm:
            lcol = om.wavelength_color(lnm)
            sc.addItem(_Node(self, AX + 330, Y_LASER, cfg["laser"].get("name", "Opto laser"), f"{lnm:.0f} nm",
                             key="laser", w=130, h=40, tooltip="Opto-stimulation laser"))
            sc.addItem(_Node(self, AX + 165, Y_LASER, "Galvo scan head", "targets ROIs", w=120, h=40))
            self._beam([(AX + 265, Y_LASER), (AX + 225, Y_LASER)], lcol, 2.5, arrow=False)
            self._beam([(AX + 105, Y_LASER), (AX, Y_LASER), (AX, Y_SAMPLE + 20)], lcol, 2.5, dash=True,
                       offset=0, arrow=True)
            self._text(AX + 8, Y_LASER + 4, "laser coupling", size=8)

        # --- emission: sample -> objective -> main dichroic -> splitter -> filters -> cameras
        cps = scope.get("camera_paths", {})
        split_name = next((cps.get(str(i), {}).get("splitter") for i in range(len(cfg["cameras"]))
                           if cps.get(str(i), {}).get("splitter")), "")
        split = comps.get(split_name or "")
        cams = list(range(len(cfg["cameras"])))
        branch = {}
        for i in cams:
            cp = cps.get(str(i), {})
            if split is not None and cp.get("splitter") == split_name:
                branch[i] = "reflect" if cp.get("splitter_use") == "reflect" else "transmit"
            else:
                branch[i] = "direct"
        det_col = {}
        for i in cams:
            c = om.band_center(paths.detection[i])
            det_col[i] = om.wavelength_color(c) if c else t.text2

        # beam from sample to the dichroic: all emission colours, side by side
        k = 0
        for i in cams:
            if i in used_cams:
                self._beam([(AX, Y_SAMPLE + 20), (AX, Y_DICH)], det_col[i], 2.5, offset=14 + k * 5, arrow=k == 0)
                k += 1

        if split is not None:
            yb = Y_SPLIT
            self._mirror(AX, yb, "", split, "T", None, angle=45)
            sc.addItem(_Node(self, AX - 150, yb, split_name, split.describe(), split.transmission(), "T",
                             key=f"component:{split_name}", w=170, tooltip="Camera splitter dichroic"))
            k = 0
            for i in cams:
                if i in used_cams:
                    self._beam([(AX, Y_DICH), (AX, yb)], det_col[i], 2.5, offset=k * 5, arrow=k == 0)
                    k += 1

        # position of each camera branch
        pos = {}
        x_direct = AX
        for i in cams:
            if branch[i] == "reflect":
                pos[i] = ("h", AX + 200, Y_SPLIT)
            elif branch[i] == "transmit":
                pos[i] = ("v", AX, Y_CAM)
            else:
                pos[i] = ("v", x_direct, Y_CAM)
                x_direct += 200
        for i in cams:
            cp = cps.get(str(i), {})
            em = comps.get(cp.get("emission") or "")
            used = i in used_cams
            col = det_col[i]
            cam_ch = [c["suffix"] for c in channels if c["camera"] == i]
            mode, x, y = pos[i]
            w_ = 3 if used else 1.5
            if mode == "h":
                xf, xc = AX + 175, AX + 360
                self._beam([(AX, Y_SPLIT), (xf - 70, Y_SPLIT)], col, w_, dash=not used)
                self._beam([(xf + 70, Y_SPLIT), (xc - 70, Y_SPLIT)], col, w_, dash=not used, arrow=False)
                fpos, cpos = (xf, Y_SPLIT), (xc, Y_SPLIT)
            else:
                ystart = Y_SPLIT if branch[i] == "transmit" else Y_DICH
                if branch[i] == "direct" and x != AX:
                    self._beam([(AX, ystart), (AX, ystart + 40), (x, ystart + 40), (x, Y_EM - 32)], col, w_,
                               dash=not used)
                else:
                    self._beam([(AX, ystart), (AX, Y_EM - 32)], col, w_, dash=not used)
                self._beam([(x, Y_EM + 32), (x, Y_CAM - 32)], col, w_, dash=not used, arrow=False)
                fpos, cpos = (x, Y_EM), (x, Y_CAM)
            sc.addItem(_Node(self, *fpos, cp.get("emission") or "no emission filter", em.describe() if em else "",
                             em.transmission() if em else None, "T",
                             key=f"component:{cp.get('emission')}" if em else None, w=140,
                             tooltip="Emission filter"))
            sub = ", ".join(cam_ch) if cam_ch else "not recording"
            if len(cam_ch) > 1:
                sub += " (multiplexed)"
            sc.addItem(_Node(self, *cpos, f"Camera {i} · {cfg['cameras'][i]['suffix']}", sub, paths.detection[i],
                             "", key=f"camera:{i}", w=140,
                             tooltip="Camera; curve = everything this camera can see (all filters in its path)"))

        # legend
        note = QtWidgets.QGraphicsTextItem("Solid beams: light used by the current channels; dashed: unused "
                                           "path or the opto laser. Curves: transmission (T) of each element, "
                                           "380-750 nm, coloured by wavelength. Click an element to open it in "
                                           "the spectrum explorer.")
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
