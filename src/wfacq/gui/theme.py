"""Carbon and Graphite themes (from the lab's Scope Control style sheets).

One Theme holds the colours; apply() styles the whole Qt application with a style sheet and
re-colours every registered pyqtgraph widget, so the theme can be switched while running.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import pyqtgraph as pg
from PyQt6 import QtCore, QtGui, QtWidgets

# ColorBrewer Set2: lines in plots, opto targets, LED rows in the timing diagram
SET2 = ["#66C2A5", "#FC8D62", "#8DA0CB", "#E78AC3", "#A6D854", "#FFD92F", "#E5C494", "#B3B3B3"]
COLORMAPS = {"grey": "Grey", "magma": "magma"}

SANS = ["Source Sans 3", "Source Sans Pro", "Segoe UI", "Arial"]
MONO = ["JetBrains Mono", "Cascadia Mono", "Consolas", "Courier New"]


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    window: str
    panel: str
    control: str
    border: str
    text: str
    text2: str
    accent: str
    accent_hover: str
    accent_pressed: str
    on_accent: str
    disabled_bg: str
    disabled_fg: str
    ok: str
    warning: str
    error: str
    on_error: str = "#2B0A07"
    idle: str = ""
    extra: dict = field(default_factory=dict)

    def status(self, kind: str) -> str:
        return {"ok": self.ok, "warning": self.warning, "error": self.error, "idle": self.idle or self.disabled_fg,
                "accent": self.accent}.get(kind, self.text)


THEMES = {
    "carbon": Theme("carbon", "Carbon", window="#0B0B0C", panel="#141415", control="#1D1D1F", border="#303033",
                    text="#B4B4B8", text2="#8E8E94", accent="#9A86E0", accent_hover="#B3A3EC",
                    accent_pressed="#806BCB", on_accent="#120A2A", disabled_bg="#161617", disabled_fg="#58585C",
                    ok="#5FB887", warning="#D9B54A", error="#E57373", idle="#58585C"),
    # colours as rendered in the Scope Control screenshots (Graphite style)
    "graphite": Theme("graphite", "Graphite", window="#141518", panel="#1F2126", control="#2C2E34", border="#3F424A",
                      text="#E9EAED", text2="#A6ABB5", accent="#95CFF2", accent_hover="#B0DEF7",
                      accent_pressed="#7BB1D3", on_accent="#0F1F2A", disabled_bg="#24262B", disabled_fg="#666B74",
                      ok="#A9CE95", warning="#DAB647", error="#D68E7D", on_error="#2A0F0A", idle="#80848C"),
}
DEFAULT = "graphite"

# Phosphor icons (regular weight, 256 x 256 view box)
ICONS = {
    "record": "M128,24A104,104,0,1,0,232,128,104.11,104.11,0,0,0,128,24Zm0,192a88,88,0,1,1,88-88A88.1,88.1,0,0,1,"
              "128,216Zm0-160a72,72,0,1,0,72,72A72.08,72.08,0,0,0,128,56Zm0,128a56,56,0,1,1,56-56A56.06,56.06,0,0,1,"
              "128,184Z",
    "stop": "M200,40H56A16,16,0,0,0,40,56V200a16,16,0,0,0,16,16H200a16,16,0,0,0,16-16V56A16,16,0,0,0,200,40Zm0,"
            "160H56V56H200V200Z",
    "play": "M232.4,114.49,88.32,26.35a16,16,0,0,0-16.2-.3A15.86,15.86,0,0,0,64,39.87V216.13A15.94,15.94,0,0,0,80,"
            "232a16.07,16.07,0,0,0,8.36-2.35L232.4,141.51a15.81,15.81,0,0,0,0-27ZM80,215.94V40l143.83,88Z",
    "crosshair": "M232,120h-8.34A96.14,96.14,0,0,0,136,32.34V24a8,8,0,0,0-16,0v8.34A96.14,96.14,0,0,0,32.34,120H24a8,"
                 "8,0,0,0,0,16h8.34A96.14,96.14,0,0,0,120,223.66V232a8,8,0,0,0,16,0v-8.34A96.14,96.14,0,0,0,223.66,"
                 "136H232a8,8,0,0,0,0-16Zm-96,87.6V200a8,8,0,0,0-16,0v7.6A80.15,80.15,0,0,1,48.4,136H56a8,8,0,0,0,"
                 "0-16H48.4A80.15,80.15,0,0,1,120,48.4V56a8,8,0,0,0,16,0V48.4A80.15,80.15,0,0,1,207.6,120H200a8,8,0,"
                 "0,0,0,16h7.6A80.15,80.15,0,0,1,136,207.6ZM128,88a40,40,0,1,0,40,40A40,40,0,0,0,128,88Zm0,64a24,24,"
                 "0,1,1,24-24A24,24,0,0,1,128,152Z",
    "camera": "M208,56H180.28L166.65,35.56A8,8,0,0,0,160,32H96a8,8,0,0,0-6.65,3.56L75.71,56H48A24,24,0,0,0,24,80V192"
              "a24,24,0,0,0,24,24H208a24,24,0,0,0,24-24V80A24,24,0,0,0,208,56Zm8,136a8,8,0,0,1-8,8H48a8,8,0,0,1-8-8V80"
              "a8,8,0,0,1,8-8H80a8,8,0,0,0,6.66-3.56L100.28,48h55.43l13.63,20.44A8,8,0,0,0,176,72h32a8,8,0,0,1,8,8Z"
              "M128,88a44,44,0,1,0,44,44A44.05,44.05,0,0,0,128,88Zm0,72a28,28,0,1,1,28-28A28,28,0,0,1,128,160Z",
    "warning": "M236.8,188.09,149.35,36.22h0a24.76,24.76,0,0,0-42.7,0L19.2,188.09a23.51,23.51,0,0,0,0,23.72A24.35,"
               "24.35,0,0,0,40.55,224h174.9a24.35,24.35,0,0,0,21.33-12.19A23.51,23.51,0,0,0,236.8,188.09ZM222.93,"
               "203.8a8.5,8.5,0,0,1-7.48,4.2H40.55a8.5,8.5,0,0,1-7.48-4.2,7.59,7.59,0,0,1,0-7.72L120.52,44.21a8.75,"
               "8.75,0,0,1,15,0l87.45,151.87A7.59,7.59,0,0,1,222.93,203.8ZM120,144V104a8,8,0,0,1,16,0v40a8,8,0,0,1-16,"
               "0Zm20,36a12,12,0,1,1-12-12A12,12,0,0,1,140,180Z",
    "floppy": "M219.31,72,184,36.69A15.86,15.86,0,0,0,172.69,32H48A16,16,0,0,0,32,48V208a16,16,0,0,0,16,16H208a16,"
              "16,0,0,0,16-16V83.31A15.86,15.86,0,0,0,219.31,72ZM168,208H88V152h80Zm40,0H184V152a16,16,0,0,0-16-16H88"
              "a16,16,0,0,0-16,16v56H48V48H172.69L208,83.31ZM160,72a8,8,0,0,1-8,8H96a8,8,0,0,1,0-16h56A8,8,0,0,1,"
              "160,72Z",
    "plug": "M184,72V48a8,8,0,0,0-16,0V72H88V48a8,8,0,0,0-16,0V72H56a8,8,0,0,0-8,8v32a80.11,80.11,0,0,0,72,79.6V232a8,"
            "8,0,0,0,16,0V191.6A80.11,80.11,0,0,0,208,112V80a8,8,0,0,0-8-8Zm8,40a64,64,0,0,1-128,0V88H192Z",
    "folder": "M245,110.64A16,16,0,0,0,232,104H216V88a16,16,0,0,0-16-16H130.67L102.94,51.2a16.14,16.14,0,0,0-9.6-3.2H40A"
              "16,16,0,0,0,24,64V208h0a8,8,0,0,0,8,8H211.1a8,8,0,0,0,7.59-5.47l28.49-85.47A16.05,16.05,0,0,0,245,"
              "110.64ZM93.34,64,123.2,86.4A8,8,0,0,0,128,88h72v16H69.77a16,16,0,0,0-15.18,10.94L40,158.7V64Zm112,136"
              "H43.1l26.67-80H232Z",
}

_current: Theme = THEMES[DEFAULT]
_plots: list = []          # weakly tracked pyqtgraph widgets to recolour
_listeners: list = []      # callables run after a theme change
_icon_dir = Path(tempfile.gettempdir()) / "wfacq_theme"


def current() -> Theme:
    return _current


def color(kind: str) -> str:
    return _current.status(kind)


def span(kind: str, text: str) -> str:
    """Rich-text snippet in a status colour (ok, warning, error, accent, idle)."""
    return f"<span style='color:{color(kind)}'>{text}</span>"


def secondary(text: str) -> str:
    return f"<span style='color:{_current.text2}'>{text}</span>"


def dot(kind: str, word: str) -> str:
    """Status as a coloured dot plus a word."""
    return f"<span style='color:{color(kind)}'>&#9679;</span>&nbsp;{word}"


def icon(name: str, fill: str) -> QtGui.QIcon:
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 256 256' width='16' height='16'>"
           f"<path fill='{fill}' d='{ICONS[name]}'/></svg>")
    pm = QtGui.QPixmap()
    pm.loadFromData(svg.encode(), "SVG")
    return QtGui.QIcon(pm)


def mono_font(size: int = 13) -> QtGui.QFont:
    f = QtGui.QFont()
    f.setFamilies(MONO)
    f.setPixelSize(size)
    f.setStyleHint(QtGui.QFont.StyleHint.Monospace)
    return f


def _indicator_files(t: Theme) -> dict:
    """Checkbox tick and radio dot images for the style sheet (Qt needs files)."""
    d = _icon_dir / t.key
    d.mkdir(parents=True, exist_ok=True)
    files = {
        "check": f"<svg xmlns='http://www.w3.org/2000/svg' width='16' height='16'><rect x='0.5' y='0.5' width='15' "
                 f"height='15' rx='2' fill='{t.accent}' stroke='{t.accent}'/><path d='M4 8l3 3 5-6' fill='none' "
                 f"stroke='{t.on_accent}' stroke-width='2'/></svg>",
        "check_off": f"<svg xmlns='http://www.w3.org/2000/svg' width='16' height='16'><rect x='0.5' y='0.5' "
                     f"width='15' height='15' rx='2' fill='{t.control}' stroke='{t.border}'/></svg>",
        "check_dis": f"<svg xmlns='http://www.w3.org/2000/svg' width='16' height='16'><rect x='0.5' y='0.5' "
                     f"width='15' height='15' rx='2' fill='{t.disabled_bg}' stroke='{t.border}'/></svg>",
        "radio": f"<svg xmlns='http://www.w3.org/2000/svg' width='16' height='16'><circle cx='8' cy='8' r='7.5' "
                 f"fill='{t.accent}'/><circle cx='8' cy='8' r='3' fill='{t.on_accent}'/></svg>",
        "radio_off": f"<svg xmlns='http://www.w3.org/2000/svg' width='16' height='16'><circle cx='8' cy='8' r='7' "
                     f"fill='{t.control}' stroke='{t.border}'/></svg>",
        "arrow": f"<svg xmlns='http://www.w3.org/2000/svg' width='10' height='6'><path d='M1 1l4 4 4-4' fill='none' "
                 f"stroke='{t.text2}' stroke-width='1.6'/></svg>",
        "up": f"<svg xmlns='http://www.w3.org/2000/svg' width='8' height='5'><path d='M1 4l3-3 3 3' fill='none' "
              f"stroke='{t.text2}' stroke-width='1.4'/></svg>",
        "down": f"<svg xmlns='http://www.w3.org/2000/svg' width='8' height='5'><path d='M1 1l3 3 3-3' fill='none' "
                f"stroke='{t.text2}' stroke-width='1.4'/></svg>",
    }
    out = {}
    for k, svg in files.items():
        p = d / f"{k}.svg"
        p.write_text(svg, encoding="utf-8")
        out[k] = p.as_posix()
    return out


def stylesheet(t: Theme) -> str:
    i = _indicator_files(t)
    sans = ", ".join(f'"{f}"' for f in SANS)
    mono = ", ".join(f'"{f}"' for f in MONO)
    return f"""
* {{ font-family: {sans}; font-size: 13px; }}
QWidget {{ background: {t.window}; color: {t.text}; }}
QToolTip {{ background: {t.control}; color: {t.text}; border: 1px solid {t.border}; padding: 4px; }}
QLabel {{ background: transparent; }}
QLabel[role="secondary"] {{ color: {t.text2}; }}
QLabel[role="mono"] {{ font-family: {mono}; }}
QLabel[role="title"] {{ font-size: 14px; font-weight: 600; }}

/* header and footer strips */
QWidget#header, QWidget#footer {{ background: {t.panel}; }}
QWidget#header {{ border-bottom: 1px solid {t.border}; }}
QWidget#footer {{ border-top: 1px solid {t.border}; }}
QWidget#header QLabel, QWidget#footer QLabel {{ background: transparent; }}
QWidget#footer QLabel {{ font-size: 12px; color: {t.text2}; }}
QWidget#footer QLabel[role="value"] {{ font-family: {mono}; font-size: 12px; color: {t.text}; }}
QLabel#appTitle {{ font-size: 14px; font-weight: 600; padding-right: 8px; }}
QLabel#clock {{ font-family: {mono}; }}

/* underline tabs in the header */
QTabBar {{ background: transparent; qproperty-drawBase: 0; }}
QTabBar::tab {{ background: transparent; color: {t.text2}; padding: 0 12px; height: 40px; font-weight: 500;
               border: none; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {t.text}; font-weight: 600; border-bottom: 2px solid {t.accent}; }}
QTabBar::tab:hover:!selected {{ color: {t.text}; }}

/* panels: filled, with the title in its own strip */
QFrame#panel {{ background: {t.panel}; border: none; border-radius: 4px; }}
QLabel#panelTitle {{ background: {t.control}; color: {t.text}; font-size: 14px; font-weight: 600; padding: 6px 12px;
                     border-top-left-radius: 4px; border-top-right-radius: 4px; }}
QWidget#panelBody, QFrame#panel QLabel, QFrame#panel QCheckBox, QFrame#panel QRadioButton {{
    background: transparent; }}
QFrame#panel QLabel#panelTitle {{ background: {t.control}; }}
QFrame#panel QStackedWidget, QFrame#panel QStackedWidget > QWidget {{ background: transparent; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: {t.window}; border: none; }}
QSplitter::handle {{ background: {t.window}; width: 8px; }}

/* buttons */
QPushButton, QToolButton {{ min-height: 30px; padding: 0 12px; border-radius: 4px; font-weight: 600;
    background: {t.control}; color: {t.text}; border: 1px solid {t.border}; }}
QPushButton:hover, QToolButton:hover {{ border-color: {t.text2}; }}
QPushButton:pressed, QPushButton:checked {{ background: {t.border}; }}
QPushButton:disabled, QToolButton:disabled {{ background: {t.disabled_bg}; color: {t.disabled_fg};
    border-color: {t.disabled_bg}; }}
QPushButton[kind="primary"] {{ background: {t.accent}; color: {t.on_accent}; border-color: {t.accent}; }}
QPushButton[kind="primary"]:hover {{ background: {t.accent_hover}; border-color: {t.accent_hover}; }}
QPushButton[kind="primary"]:pressed {{ background: {t.accent_pressed}; border-color: {t.accent_pressed}; }}
QPushButton[kind="danger"] {{ background: {t.error}; color: {t.on_error}; border-color: {t.error}; }}
QPushButton[kind="quiet"] {{ background: transparent; border-color: transparent; }}
QPushButton[kind="primary"]:disabled, QPushButton[kind="danger"]:disabled {{ background: {t.disabled_bg};
    color: {t.disabled_fg}; border-color: {t.disabled_bg}; }}

/* inputs: numbers in the monospaced font */
QLineEdit, QAbstractSpinBox, QComboBox {{ min-height: 30px; padding: 0 8px; background: {t.control}; color: {t.text};
    border: 1px solid {t.border}; border-radius: 4px; selection-background-color: {t.accent};
    selection-color: {t.on_accent}; }}
QLineEdit, QAbstractSpinBox {{ font-family: {mono}; }}
QLineEdit:focus, QAbstractSpinBox:focus, QComboBox:focus {{ border: 2px solid {t.accent}; padding: 0 7px; }}
QLineEdit:read-only, QAbstractSpinBox[readOnly="true"] {{ color: {t.text2}; background: {t.panel}; }}
QLineEdit:disabled, QAbstractSpinBox:disabled, QComboBox:disabled {{ background: {t.disabled_bg};
    color: {t.disabled_fg}; border-color: {t.disabled_bg}; }}
QLineEdit[error="true"], QAbstractSpinBox[error="true"] {{ border: 2px solid {t.error}; padding: 0 7px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 16px; border: none; background: transparent; }}
QAbstractSpinBox::up-arrow {{ image: url({i['up']}); width: 8px; height: 5px; }}
QAbstractSpinBox::down-arrow {{ image: url({i['down']}); width: 8px; height: 5px; }}
QAbstractSpinBox[readOnly="true"]::up-arrow, QAbstractSpinBox[readOnly="true"]::down-arrow {{ image: none; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: url({i['arrow']}); width: 10px; height: 6px; }}
QComboBox QAbstractItemView {{ background: {t.control}; color: {t.text}; border: 1px solid {t.border};
    selection-background-color: {t.border}; selection-color: {t.text}; outline: none; }}

/* checkboxes and radios */
QCheckBox, QRadioButton {{ background: transparent; spacing: 8px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; }}
QCheckBox::indicator:unchecked {{ image: url({i['check_off']}); }}
QCheckBox::indicator:checked {{ image: url({i['check']}); }}
QCheckBox::indicator:disabled {{ image: url({i['check_dis']}); }}
QRadioButton::indicator:unchecked {{ image: url({i['radio_off']}); }}
QRadioButton::indicator:checked {{ image: url({i['radio']}); }}
QCheckBox:disabled, QRadioButton:disabled {{ color: {t.disabled_fg}; }}

/* progress is a thin bar */
QProgressBar {{ background: {t.control}; border: none; border-radius: 2px; max-height: 4px; min-height: 4px; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 2px; }}

/* tables, text, scroll bars */
QTableWidget, QTableView, QPlainTextEdit, QTextEdit, QListWidget {{ background: {t.window}; color: {t.text};
    border: 1px solid {t.border}; border-radius: 4px; gridline-color: {t.border};
    selection-background-color: {t.control}; selection-color: {t.text}; }}
QTableView::item:selected {{ background: {t.control}; color: {t.text}; }}
QPlainTextEdit {{ font-family: {mono}; font-size: 12px; }}
QHeaderView::section {{ background: {t.control}; color: {t.text2}; border: none; border-right: 1px solid {t.border};
    border-bottom: 1px solid {t.border}; padding: 4px 8px; font-weight: 600; font-size: 12px; }}
QTableCornerButton::section {{ background: {t.control}; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle {{ background: {t.border}; border-radius: 4px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {t.text2}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none;
    border: none; width: 0; height: 0; }}
QMenu {{ background: {t.control}; border: 1px solid {t.border}; }}
QMenu::item:selected {{ background: {t.border}; }}
QDialog, QMessageBox {{ background: {t.panel}; }}
QFrame#dialogCard {{ background: {t.panel}; border: 1px solid {t.border}; border-radius: 4px; }}
QLabel[role="field"] {{ color: {t.text2}; font-size: 12px; }}
QLabel[role="fieldError"] {{ color: {t.error}; font-size: 12px; font-weight: 600; }}
QLabel[role="cardTitle"] {{ font-weight: 600; }}
QFrame#card {{ background: {t.control}; border-radius: 4px; }}
QFrame#card QLabel {{ background: transparent; }}

/* side list where there are many sections */
QListWidget#sideNav {{ background: {t.panel}; border: none; border-radius: 4px; padding: 6px; outline: none; }}
QListWidget#sideNav::item {{ padding: 8px 12px; border-radius: 4px; color: {t.text2}; border-left: 3px solid transparent; }}
QListWidget#sideNav::item:selected {{ background: {t.control}; color: {t.text}; font-weight: 600;
    border-left: 3px solid {t.accent}; }}
QListWidget#sideNav::item:hover:!selected {{ color: {t.text}; }}
QStatusBar {{ background: {t.panel}; color: {t.text2}; }}
"""


class Panel(QtWidgets.QFrame):
    """A filled panel with its title in a strip; put the content layout on .body."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.title = QtWidgets.QLabel(title, objectName="panelTitle")
        lay.addWidget(self.title)
        self.body = QtWidgets.QWidget(objectName="panelBody")
        lay.addWidget(self.body, 1)

    def setTitle(self, title: str) -> None:
        self.title.setText(title)


def body_layout(panel: Panel, kind=QtWidgets.QVBoxLayout):
    lay = kind(panel.body)
    lay.setContentsMargins(12, 12, 12, 12)
    lay.setSpacing(8)
    return lay


def register_plot(widget, background: str | None = None) -> None:
    """Remember a pyqtgraph PlotWidget or GraphicsLayoutWidget so a theme switch recolours it.

    background: fixed background (images sit on black), otherwise the theme's window colour.
    """
    widget._wf_background = background
    _plots.append(widget)
    _style_plot(widget, _current)


def on_change(fn) -> None:
    _listeners.append(fn)


def _style_plot(w, t: Theme) -> None:
    try:
        w.setBackground(getattr(w, "_wf_background", None) or t.window)
    except RuntimeError:  # widget deleted
        return
    items = []
    if isinstance(w, pg.PlotWidget):
        items = [w.getPlotItem()]
    elif isinstance(w, pg.GraphicsLayoutWidget):
        items = [i for i in w.ci.items if isinstance(i, (pg.PlotItem, pg.HistogramLUTItem))]
    for it in items:
        if isinstance(it, pg.PlotItem):
            for name in ("left", "bottom", "right", "top"):
                ax = it.getAxis(name)
                ax.setPen(pg.mkPen(t.border))
                ax.setTextPen(pg.mkPen(t.text2))
            it.titleLabel.setAttr("color", t.text2)
            it.titleLabel.setText(it.titleLabel.text)
        elif isinstance(it, pg.HistogramLUTItem):
            it.axis.setPen(pg.mkPen(t.border))
            it.axis.setTextPen(pg.mkPen(t.text2))
            it.plot.setPen(pg.mkPen(t.text2))
            it.plot.setBrush(pg.mkBrush(QtGui.QColor(t.accent).red(), QtGui.QColor(t.accent).green(),
                                        QtGui.QColor(t.accent).blue(), 60))
            it.region.setBrush(pg.mkBrush(QtGui.QColor(t.accent).red(), QtGui.QColor(t.accent).green(),
                                          QtGui.QColor(t.accent).blue(), 40))
            for line in it.region.lines:
                line.setPen(pg.mkPen(t.accent, width=1))


def apply(key: str, app: QtWidgets.QApplication | None = None) -> Theme:
    """Switch the whole application to a theme ("carbon" or "graphite")."""
    global _current
    _current = THEMES.get(key, THEMES[DEFAULT])
    t = _current
    app = app or QtWidgets.QApplication.instance()
    pg.setConfigOptions(background=t.window, foreground=t.text2)
    if app is not None:
        app.setStyle("Fusion")
        pal = QtGui.QPalette()
        for role, c in ((QtGui.QPalette.ColorRole.Window, t.window), (QtGui.QPalette.ColorRole.Base, t.control),
                        (QtGui.QPalette.ColorRole.AlternateBase, t.panel), (QtGui.QPalette.ColorRole.Text, t.text),
                        (QtGui.QPalette.ColorRole.WindowText, t.text), (QtGui.QPalette.ColorRole.Button, t.control),
                        (QtGui.QPalette.ColorRole.ButtonText, t.text), (QtGui.QPalette.ColorRole.Highlight, t.accent),
                        (QtGui.QPalette.ColorRole.HighlightedText, t.on_accent),
                        (QtGui.QPalette.ColorRole.ToolTipBase, t.control),
                        (QtGui.QPalette.ColorRole.ToolTipText, t.text),
                        (QtGui.QPalette.ColorRole.PlaceholderText, t.disabled_fg)):
            pal.setColor(role, QtGui.QColor(c))
        app.setPalette(pal)
        f = QtGui.QFont()
        f.setFamilies(SANS)
        f.setPixelSize(13)
        app.setFont(f)
        app.setStyleSheet(stylesheet(t))
    alive = []
    for w in _plots:
        try:
            _style_plot(w, t)
            alive.append(w)
        except RuntimeError:
            pass
    _plots[:] = alive
    for fn in list(_listeners):
        fn(t)
    return t


def colormap(name: str):
    if name == "magma":
        return pg.colormap.get("magma")
    return pg.ColorMap([0.0, 1.0], [(0, 0, 0), (255, 255, 255)])


def repolish(w: QtWidgets.QWidget) -> None:
    """Re-apply the style sheet after changing a dynamic property."""
    w.style().unpolish(w)
    w.style().polish(w)


def form_field(label: str, widget, error: QtWidgets.QLabel | None = None) -> QtWidgets.QWidget:
    """A form field: small secondary label above the input (and an optional error line below)."""
    w = QtWidgets.QWidget()
    w.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
    w.setStyleSheet("background: transparent;")
    lay = QtWidgets.QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lab = QtWidgets.QLabel(label)
    lab.setProperty("role", "field")
    lay.addWidget(lab)
    if isinstance(widget, QtWidgets.QLayout):
        lay.addLayout(widget)
    else:
        lay.addWidget(widget)
    if error is not None:
        error.setProperty("role", "fieldError")
        lay.addWidget(error)
    return w


def set_error(widget: QtWidgets.QWidget, on: bool) -> None:
    widget.setProperty("error", "true" if on else "false")
    repolish(widget)


def status_html(kind: str, word: str) -> str:
    """Coloured dot plus a word in the normal text colour (Scope Control status style)."""
    return f"<span style='color:{color(kind)}'>&#9679;</span>&nbsp;<b>{word}</b>"
