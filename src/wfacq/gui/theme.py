"""Small helpers on top of the lab style (labstyle/, Keller lab GUI guidelines).

There are no colours, fonts or style sheets here: every value comes from labstyle's tokens.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pyqtgraph as pg
from PyQt6 import QtCore, QtGui, QtWidgets

from labstyle import COLOR, SIZE, Panel, StatusDot, icon, plot_pen, set_kind, set_state  # noqa: F401
from labstyle.tokens import IMAGE_COLORMAP_ALTERNATIVE, IMAGE_COLORMAP_DEFAULT, PLOT_LINES

# plot lines, opto targets, LED rows in the timing diagram: colours that carry no meaning
SET2 = PLOT_LINES
# Pseudocolours of the image channels: black to this colour. They are image data, not part of the look.
PSEUDOCOLORS = {"green": ("Green", (0, 255, 0)), "red": ("Red", (255, 0, 0)), "blue": ("Blue", (0, 0, 255)),
                "cyan": ("Cyan", (0, 255, 255)), "magenta": ("Magenta", (255, 0, 255)),
                "yellow": ("Yellow", (255, 255, 0)), IMAGE_COLORMAP_DEFAULT: ("Grey", None),
                IMAGE_COLORMAP_ALTERNATIVE: ("Magma", None)}
STATUS_KINDS = ("ok", "warning", "error", "idle", "active")


def current() -> SimpleNamespace:
    """The token colours by short name, for painted items (plots, the light path)."""
    return SimpleNamespace(window=COLOR["window"], panel=COLOR["panel"], control=COLOR["control"],
                           border=COLOR["border"], text=COLOR["text"], text2=COLOR["text_secondary"],
                           accent=COLOR["accent"], idle=COLOR["idle"])


def secondary(text: str) -> str:
    return f"<span style='color:{COLOR['text_secondary']}'>{text}</span>"


def label(text: str = "", kind: str = "secondary", wrap: bool = False) -> QtWidgets.QLabel:
    lab = QtWidgets.QLabel(text)
    set_kind(lab, kind)
    lab.setWordWrap(wrap)
    return lab


class Form(QtWidgets.QFormLayout):
    """A form with each field label above its field, in the secondary role."""

    def __init__(self):
        super().__init__()
        self.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapAllRows)
        self.setVerticalSpacing(SIZE["gap"])

    def addRow(self, *args):
        if len(args) == 2 and isinstance(args[0], str):
            return super().addRow(label(args[0]), args[1])
        return super().addRow(*args)


def body_layout(panel: Panel, kind=QtWidgets.QVBoxLayout):
    """The layout to fill inside a panel: the panel's own column, or a form or row put into it."""
    if kind is QtWidgets.QVBoxLayout:
        return panel.body
    lay = Form() if kind is QtWidgets.QFormLayout else kind()
    panel.body.addLayout(lay)
    return lay


def form_field(text: str, widget, error: QtWidgets.QLabel | None = None) -> QtWidgets.QWidget:
    """A field: secondary label above the input, and an optional message line below it."""
    w = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lay.addWidget(label(text))
    if isinstance(widget, QtWidgets.QLayout):
        lay.addLayout(widget)
    else:
        lay.addWidget(widget)
    if error is not None:
        lay.addWidget(error)
    return w


def set_error(widget: QtWidgets.QWidget, on: bool) -> None:
    set_state(widget, "error" if on else "")


class StatusList(QtWidgets.QWidget):
    """A column of statuses (dot plus words) and plain heading lines."""

    def __init__(self):
        super().__init__()
        self._lay = QtWidgets.QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(4)
        self._lay.addStretch(1)

    def set_rows(self, rows) -> None:
        """rows: (kind, text) with kind a status, or "" for a heading line (rich text allowed)."""
        while self._lay.count() > 1:
            w = self._lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        for kind, text in rows:
            w = Status(kind, text) if kind in STATUS_KINDS else QtWidgets.QLabel(text)
            self._lay.insertWidget(self._lay.count() - 1, w)

    def set_error(self, text: str) -> None:
        self.set_rows([("error", text)])


def default_color(suffix: str) -> str:
    """Pseudocolour of a channel named after its emission wavelength (ch525 green, ch610 red)."""
    m = re.search(r"[4-9]\d\d", suffix or "")
    if m is None:
        return IMAGE_COLORMAP_DEFAULT
    nm = int(m.group())
    return "blue" if nm < 490 else "green" if nm < 565 else "yellow" if nm < 590 else "red"


def channel_color(cfg: dict, suffix: str) -> str:
    """The colour chosen for this channel (display.channel_colors), or its default."""
    chosen = (cfg.get("display", {}).get("channel_colors") or {}).get(suffix)
    if chosen in PSEUDOCOLORS or QtGui.QColor.isValidColorName(str(chosen or "")):
        return chosen
    return default_color(suffix)


def color_name(name: str) -> str:
    return PSEUDOCOLORS[name][0] if name in PSEUDOCOLORS else f"Own colour {name}"


def colormap(name: str) -> pg.ColorMap:
    """Image colour map: a pseudocolour, an own colour ("#rrggbb"), grey or magma."""
    if name == IMAGE_COLORMAP_ALTERNATIVE:
        return pg.colormap.get("magma")
    if name == IMAGE_COLORMAP_DEFAULT:
        return pg.colormap.get("CET-L1")
    rgb = PSEUDOCOLORS[name][1] if name in PSEUDOCOLORS else QtGui.QColor(name).getRgb()[:3]
    return pg.ColorMap([0.0, 1.0], [(0, 0, 0), rgb])


def shape_icon(shape: str) -> QtGui.QIcon:
    """Outline of a rect, circle or polygon; filled in the accent colour while its button is on."""
    P = QtCore.QPointF
    out = QtGui.QIcon()
    for state, role, fill in ((QtGui.QIcon.State.Off, "text", False), (QtGui.QIcon.State.On, "accent", True)):
        pix = QtGui.QPixmap(64, 64)
        pix.fill(QtCore.Qt.GlobalColor.transparent)
        paint = QtGui.QPainter(pix)
        paint.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        paint.setPen(pg.mkPen(COLOR[role], width=6))
        paint.setBrush(pg.mkBrush(COLOR[role]) if fill else pg.mkBrush(None))
        if shape == "circle":
            paint.drawEllipse(P(32, 32), 24, 24)
        elif shape == "rect":
            paint.drawRect(8, 12, 48, 40)
        else:
            paint.drawPolygon(QtGui.QPolygonF([P(8, 26), P(30, 7), P(57, 20), P(48, 55), P(17, 53)]))
        paint.end()
        out.addPixmap(pix, QtGui.QIcon.Mode.Normal, state)
    return out


def swatch(name: str) -> QtGui.QIcon:
    """A small bar of the colour map, dark to bright."""
    pix = QtGui.QPixmap(16, 16)
    paint = QtGui.QPainter(pix)
    for x, c in enumerate(colormap(name).getLookupTable(0.25, 1.0, 16)):
        paint.fillRect(x, 0, 1, 16, QtGui.QColor(*(int(v) for v in c[:3])))
    paint.end()
    return QtGui.QIcon(pix)


class Status(QtWidgets.QWidget):
    """A status or message line that wraps: the lab StatusDot plus words.

    set(kind, text) with kind ok, warning, error, idle or active shows the dot; setText(text) shows
    a plain note without a dot.
    """

    def __init__(self, kind: str = "", text: str = ""):
        super().__init__()
        self._dot = StatusDot("idle", "")
        self._dot.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self._label = QtWidgets.QLabel()
        self._label.setWordWrap(True)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._dot)
        lay.addWidget(self._label, 1)
        self.set(kind, text)

    def set(self, kind: str, text: str) -> None:
        self._dot.setVisible(kind in STATUS_KINDS)
        if kind in STATUS_KINDS:
            self._dot.set_status(kind, "")
        set_kind(self._label, "" if kind in STATUS_KINDS else "secondary")
        self._label.setText(str(text))

    def setText(self, text: str) -> None:
        self.set("", text)

    def text(self) -> str:
        return self._label.text()

    def clear(self) -> None:
        self.set("", "")
