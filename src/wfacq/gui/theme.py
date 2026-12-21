"""Small helpers on top of the lab style (labstyle/, Keller lab GUI guidelines).

There are no colours, fonts or style sheets here: every value comes from labstyle's tokens.
"""

from __future__ import annotations

from types import SimpleNamespace

import pyqtgraph as pg
from PyQt6 import QtWidgets

from labstyle import COLOR, SIZE, Panel, StatusDot, icon, plot_pen, set_kind, set_state  # noqa: F401
from labstyle.tokens import IMAGE_COLORMAP_ALTERNATIVE, IMAGE_COLORMAP_DEFAULT, PLOT_LINES

# plot lines, opto targets, LED rows in the timing diagram: colours that carry no meaning
SET2 = PLOT_LINES
COLORMAPS = {IMAGE_COLORMAP_DEFAULT: "Grey", IMAGE_COLORMAP_ALTERNATIVE: "Magma"}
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


def colormap(name: str):
    """Image colour map by token name: grey (linear, default) or magma."""
    return pg.colormap.get("magma" if name == IMAGE_COLORMAP_ALTERNATIVE else "CET-L1")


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
