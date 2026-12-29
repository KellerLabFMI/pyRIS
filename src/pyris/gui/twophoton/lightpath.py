"""Light path of a two-photon setup, drawn like the widefield one (gui/lightpath.py): the tuneable laser, its power control
and shutter, the scan head, the primary dichroic, objective and sample; the emission to the PMTs; the opto laser."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from ...engine import optics as om
from ...engine.twophoton import optics as tp
from ...engine.twophoton.scan import GALVOS, MEMS
from .. import theme
from ..lightpath import LightPathView, _dedupe, _Node


def _corner(p, q, first):
    """From p to q around one corner; first: 'h' or 'v', the way it starts."""
    return _dedupe([p, (q[0], p[1]) if first == "h" else (p[0], q[1]), q])


class TwoPhotonLightPath(LightPathView):
    result = None  # evaluate() of the setup that is drawn

    def _draw(self):
        if self._args is None or self.result is None:
            return
        cfg, scope, sample, channels, dyes, state = self._args
        t, sc, res = theme.current(), self.scene(), self.result
        sc.clear()
        sc.setBackgroundBrush(QtGui.QColor(t.window))
        paths = res["paths"]
        comps = paths.components
        live, dim = state is not None, t.border
        nm = state["nm"] if live else res["nm"]  # a wavelength to plan with is not what is there now
        saved = scope.get("layout") or {}

        def place(key, x, y):
            v = saved.get(key)
            return (float(v[0]), float(v[1])) if isinstance(v, (list, tuple)) and len(v) == 2 else (x, y)

        def box(key, x, y, title, subtitle, curve=None, component=None, on=None, **kw):
            node = _Node(self, x, y, title, subtitle, curve, "T" if curve is not None else "", drag=key,
                         key=f"component:{component}" if component else kw.pop("click", None), **kw)
            if on:
                node.setPen(QtGui.QPen(QtGui.QColor(on), 2))
            sc.addItem(node)
            return node

        def part(name, missing):
            """(title, words, curve, component) of a filter."""
            c = comps.get(name or "")
            return (name, c.describe(), c.transmission(), name) if c else (missing, "", None, None)

        # ---- what is lit
        ir = om.wavelength_color(nm) if nm else t.text2
        out = not live or (state["laser_shutter"] and nm > 0)
        powered = out and (not live or state["percent"] != 0)  # None: not known
        scanning = powered and (not live or state["scanning"])
        glows = tp.reaches(res, nm) if scanning else {}
        opto_nm, opto_on = res["laser_nm"], live and state["opto"]

        # ---- places
        AX, Y_TOP, Y_D, Y_OBJ, Y_S = 640, 60, 250, 420, 500
        laser, power, head = place("laser_2p", 90, Y_TOP), place("power", 280, Y_TOP), place("scanner", AX, Y_TOP)
        D, O, S = place("dichroic", AX, Y_D), place("objective", AX, Y_OBJ), place("sample", AX, Y_S)
        B = place("blocker", AX + 160, Y_D)

        # ---- imaging laser: laser, power, shutter, scan head, primary dichroic, objective, sample
        words = f"{nm:.0f} nm" if nm else "wavelength not known"
        if live:
            words += f", shutter {state['laser_shutter_words']}"
        box("laser_2p", *laser, cfg["imaging_laser"]["name"], words, w=170, h=44, click="laser_2p",
            on=ir if live and out else None, tooltip="Imaging laser and its own shutter")
        mw = "not known" if live and state["percent"] is None else f"{state['percent']:g} %" + (f", {state['mw']:.1f} mW" if state["mw"] is not None else "") if live else ""
        box("power", *power, "Laser power", mw, w=130, h=44, tooltip="Rotation stage with polariser, or Pockels cell")
        khz = float(cfg["scan"]["resonance_hz"]) / 1000
        box("scanner", *head, "Scan head", {GALVOS: "two galvos", MEMS: "MEMS mirror"}.get(cfg["scan"]["mirrors"], f"resonant {khz:g} kHz, y galvo"), w=170, h=44)
        self._beam([(laser[0] + 85, laser[1]), (power[0] - 65, laser[1])], ir if out else dim, 3 if out else 1.5, dash=not out,
                   arrow=False)
        x_sh = (power[0] + 65 + head[0] - 85) / 2
        self._beam([(power[0] + 65, power[1]), (x_sh, power[1])], ir if powered else dim, 3 if powered else 1.5,
                   dash=not powered, arrow=False)
        self._beam(_corner((x_sh, power[1]), (head[0] - 85, head[1]), "v"), ir if scanning else dim, 3 if scanning else 1.5,
                   dash=not scanning, arrow=False)
        self._shutter(x_sh, power[1], "Shutter", {"open": scanning if live else True, "mode": "automatic"})
        down = _dedupe([*_corner((head[0], head[1] + 22), D, "h"), (D[0], O[1] - 18), (O[0], O[1] - 18)])
        self._beam(down, ir if scanning else dim, 3 if scanning else 1.5, dash=not scanning, offset=5)
        self._beam(_dedupe([(O[0], O[1] + 18), (S[0], S[1] - 22)]), ir if scanning else dim, 3 if scanning else 1.5,
                   dash=not scanning, offset=5, arrow=False)

        # ---- primary dichroic
        name = scope.get("main_dichroic")
        title, sub, curve, component = part(name, "no primary dichroic")
        off = (-160.0, 0.0)
        reflects = scope.get("main_use", "reflect") == "reflect"
        node = box("dichroic", D[0] + off[0], D[1] + off[1], title, sub, curve, component, w=190, anchor_offset=off,
                   tooltip="Primary dichroic: " + ("the laser goes through, the emission is reflected to the PMTs" if reflects
                                                   else "the laser is reflected, the emission goes through to the PMTs"))
        self._plate(node, -off[0], -off[1], "/")

        # ---- objective and sample
        node = _Node(self, *O, "", w=90, h=40, outline=False, drag="objective", tooltip="Objective")
        shape = QtWidgets.QGraphicsPolygonItem(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in (
            (-40, -18), (40, -18), (22, 18), (-22, 18))]), node)
        shape.setPen(QtGui.QPen(QtGui.QColor(t.border), 1))
        shape.setBrush(QtGui.QColor(t.control))
        sc.addItem(node)
        self._text(O[0] + 52, O[1] - 8, "objective")
        inside = [f"{s}: {n}" for s, n in (sample.get("fluorophores") or {}).items() if n]
        inside += [f"opsin: {sample['opsin']}"] if sample.get("opsin") else []
        box("sample", *S, "Sample", "; ".join(inside) or "no fluorophore chosen", w=360, h=44, tooltip="\n".join(inside) or "Sample")

        # ---- opto laser
        if opto_nm:
            Z = place("laser", AX - 460, Y_OBJ - 60)
            color = om.wavelength_color(opto_nm)
            words = f"{opto_nm:.0f} nm" + (f", on, {state['opto_mw']:g} mW" if opto_on else ", off" if live else "")
            box("laser", *Z, cfg["laser"].get("name") or "Opto laser", words, w=170, h=44, click="laser", on=color if opto_on else None,
                tooltip="Optogenetic laser. Where it is coupled in on this microscope is not entered: drawn above the objective.")
            C = (O[0], Z[1])
            path = _dedupe([(Z[0] + 85, Z[1]), C, (O[0], O[1] - 18)])
            shown = opto_on or not live
            for pts in (path, [(O[0], O[1] + 18), (S[0], S[1] - 22)]):
                self._beam(pts, color if shown else dim, 3 if opto_on else 1.5, dash=not opto_on, offset=-6, arrow=pts is path)
            holder = QtWidgets.QGraphicsRectItem(0, 0, 0, 0)
            sc.addItem(holder)
            self._plate(holder, *C, "\\", length=30, width=3)

        # ---- emission: sample, objective, primary dichroic, blocker, splitter, filters, PMTs
        cp = scope.get("camera_paths") or {}
        split = next((v.get("splitter") for v in cp.values() if v.get("splitter") in comps), None)
        shades = {}
        for c in channels:
            middle = om.band_center(paths.detection[c["camera"]])
            shades[c["camera"]] = om.wavelength_color(middle) if middle else t.text2
        Sp = place("splitter", AX + 340, Y_D)
        n = 0
        for k, glow in glows.items():
            if glow:
                up = _dedupe([(S[0], S[1] - 22), (O[0], O[1] - 18), (O[0], D[1]), D, (B[0] - 75, D[1]), (B[0] - 75, B[1])])
                self._beam(up, shades[k], 2.5, offset=11 + 5 * n, arrow=n == 0)
                n += 1
        if not n:
            self._beam(_dedupe([D, (B[0] - 75, D[1]), (B[0] - 75, B[1])]), dim, 1.5, dash=True, arrow=False)
        box("blocker", *B, *part(scope.get("blocker"), "no laser blocker" if res["photons"] == 1 else "no infrared blocker"), w=150,
            tooltip=f"{'Blocking' if res['photons'] == 1 else 'Infrared blocking'} filter: keeps the "
            "scattered laser light from the PMTs")
        if split:
            off = (0.0, -80.0)
            node = box("splitter", Sp[0] + off[0], Sp[1] + off[1], *part(split, ""), w=170, anchor_offset=off,
                       tooltip="Dichroic between the PMTs")
            self._plate(node, -off[0], -off[1], "\\")
        m = 0
        for k, glow in glows.items() or dict.fromkeys(paths.detection, False).items():
            if split and (glow or not n and k == 0):
                self._beam(_corner((B[0] + 75, B[1]), Sp, "h"), shades[k] if glow else dim, 2.5 if glow else 1.5, dash=not glow,
                           offset=5 * m, arrow=False)
                m += 1
        straight = 0
        for c in channels:
            k = c["camera"]
            own, glow = cp.get(str(k)) or {}, glows.get(k, False)
            color, width = (shades[k], 3) if glow else (dim, 1.5)
            turned = bool(split) and own.get("splitter") == split and own.get("splitter_use") == "reflect"
            start = Sp if split and own.get("splitter") == split else (B[0] + 75, B[1])
            if turned:
                F, P = place(f"emfilter:{k}", Sp[0], Y_D + 130), place(f"camera:{k}", Sp[0], Y_D + 240)
                self._beam(_corner(start, (F[0], F[1] - 35), "h"), color, width, dash=not glow)
                self._beam(_corner((F[0], F[1] + 35), (P[0], P[1] - 35), "h"), color, width, dash=not glow, arrow=False)
            else:
                y = Y_D + 100 * straight
                straight += 1
                F, P = place(f"emfilter:{k}", AX + 510, y), place(f"camera:{k}", AX + 700, y)
                self._beam(_dedupe([start, (F[0] - 70, start[1]), (F[0] - 70, F[1])]), color, width, dash=not glow)
                self._beam(_corner((F[0] + 70, F[1]), (P[0] - 75, P[1]), "h"), color, width, dash=not glow, arrow=False)
            box(f"emfilter:{k}", *F, *part(own.get("emission"), "no emission filter"), w=140, tooltip="Emission filter")
            on = live and state["pmts"][k]
            node = _Node(self, *P, c["name"], ("by hand" if state["pmts"][k] is None else "on" if on else "off") if live else "", paths.detection[k], "", key=f"camera:{k}",
                         w=150, drag=f"camera:{k}", tooltip="The curve is everything that this PMT can see")
            if on:
                node.setPen(QtGui.QPen(QtGui.QColor(t.accent), 2))
            sc.addItem(node)

        self._finish(("Live: coloured beams carry light now, grey dashed ones are dark. " if live else "Plan: as if everything were on. ")
                     + "Curves: transmission of each element, 380-750 nm. Click an element to open it in the spectrum "
                       "explorer; drag it to match your setup.", place("note", 0, Y_D - 60))
