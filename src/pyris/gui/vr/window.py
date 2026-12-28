"""The window of the virtual reality, laid out like those of the other setups (base_window.py).

Stimulus: what is shown and its settings on the left; on the right a replica of what the mouse sees and of what goes to the projector, and beside it on
which screen of the computer the picture is, turned and flipped as it has to be. Then Devices and Settings.
Nothing is saved here, and the top bar says so.
"""

from __future__ import annotations

import copy
import math
import time

import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from ...drivers import is_simulated
from ...engine.vr import tunnels
from ...engine.vr.replica import LOOKS
from ...engine.vr.settings import FLAT, FOLLOWS, LEAST, LONGEST_S, MOST, ON_DISPLAYS, ON_RING, analog_lines, check, digital_lines, flat_of, inputs, sees
from .. import pages_part, tables, theme
from ..base_window import BaseWindow
from ..borders import SIDE, UP, Borders
from ..devices_page import _Card, where
from ..firstuse_window import TryButton
from ..settings_page import SettingsPage
from ..triggers import share
from .page import problem_to_host, tell_host
from .settings import sections

PAGES, PAGE_ICONS = ("Stimulus", "Devices", "Settings"), ("virtual-reality", "plug", "gear")
KINDS = {"tunnel": "Tunnel", "tunnel_2d": "2D tunnel, with turning and reward", "lfm": "LFM tunnel (local feedback mismatch)",
         "gratings": "Gratings all around", "patches": "Grating patches",
         "wall_patches": "Grating patches on the walls", "sparse_noise": "Sparse noise (black and white dots)",
         "stripes": "Stripes on the displays", "screen_gratings": "Gratings on the displays"}
STATES = {"": ("idle", "Idle, grey screen"), "tunnel": ("active", "Tunnel, not saving"),
          "tunnel_2d": ("active", "2D tunnel, not saving"), "lfm": ("active", "LFM tunnel, not saving"),
          "gratings": ("active", "Gratings, not saving"), "patches": ("active", "Patches, not saving"),
          "wall_patches": ("active", "Patches on the walls, not saving"), "sparse_noise": ("active", "Sparse noise, not saving"),
          "stripes": ("active", "Stripes, not saving"), "screen_gratings": ("active", "Gratings, not saving")}
PER = {"gratings": "Stripes over the 270° of the wall, when they are upright", "patches": "Stripes per unit; the patch is 3 units away",
       "wall_patches": "Stripes over the length of a patch",
       "screen_gratings": "Stripes over the width of one display, when they are upright"}
# condition: heading, unit of the columns
COLUMNS = {"direction_deg": "Direction (°)", "volts": "Marker (V)", "right_deg": "Right (°)", "up_deg": "Up (°)", "radius": "Radius"}


def _spin(low, high, value, suffix="", step=1.0, decimals=1, tip=""):
    w = QtWidgets.QDoubleSpinBox()
    w.setDecimals(decimals)
    w.setRange(low, high)
    w.setSingleStep(step)
    w.setValue(float(value))
    w.setSuffix(suffix)
    w.setKeyboardTracking(False)
    w.setToolTip(tip)
    return w


class Conditions(QtWidgets.QTableWidget):
    """The conditions of gratings or patches, one in a row. An empty cell: the value above the table."""

    def __init__(self, settings: dict, names: tuple):
        super().__init__()
        self.settings, self.names = settings, names
        headings = [COLUMNS[n] for n in names]
        tables.set_up(self, headings, headings)
        self.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.setMinimumHeight(220)
        self.setAccessibleName("Conditions")
        self.fill()
        self.cellChanged.connect(self._changed)

    def fill(self):
        self.blockSignals(True)
        self.setRowCount(len(self.settings["conditions"]))
        for r, c in enumerate(self.settings["conditions"]):
            for k, name in enumerate(self.names):
                v = c.get(name, "")
                text = ", ".join(f"{x:g}" for x in v) if isinstance(v, list) else f"{v:g}" if v != "" else ""
                self.setItem(r, k, QtWidgets.QTableWidgetItem(text))
        self.blockSignals(False)

    def _changed(self, r, k):
        name, text = self.names[k], self.item(r, k).text().strip()
        c = self.settings["conditions"][r]
        try:
            values = [float(x) for x in text.split(",")] if text else []
            if len(values) > 1 and name != "volts" or not values and name in ("direction_deg", "volts") or not all(map(math.isfinite, values)):
                raise ValueError
        except ValueError:
            self.fill()  # not a number: the old value comes back
            return
        if values:
            c[name] = values if len(values) > 1 else values[0]
        else:
            c.pop(name, None)
        self.fill()

    def add(self):
        rows = self.settings["conditions"]
        rows.append(dict(rows[max(0, self.currentRow())]))
        self.fill()
        self.setCurrentCell(len(rows) - 1, 0)

    def remove(self):
        if len(self.settings["conditions"]) > 1 and self.currentRow() >= 0:
            del self.settings["conditions"][self.currentRow()]
            self.fill()


class Range(QtWidgets.QWidget):
    """Shortest and longest."""

    def __init__(self, settings: dict, key: str, least: float, words: str):
        super().__init__()
        self.settings, self.key = settings, key
        low, high = settings[key]
        self.low = _spin(least, high, low, " s", 0.5, 2, f"{words}: at least")
        self.high = _spin(low, LONGEST_S, high, " s", 0.5, 2, f"{words}: at most. Each time a value between the two is drawn.")
        lay = theme.side_by_side(self.low, self.high)
        lay.setContentsMargins(0, 0, 0, 0)
        self.setLayout(lay)
        self.low.valueChanged.connect(self._changed)
        self.high.valueChanged.connect(self._changed)

    def _changed(self):
        self.high.setMinimum(self.low.value())
        self.low.setMaximum(self.high.value())
        self.settings[self.key] = [self.low.value(), self.high.value()]


class GratingSettings(QtWidgets.QWidget):
    """Gratings or patches. Every change goes into the settings at once, and to the screen with the next start."""

    def __init__(self, cfg: dict, kind: str):
        super().__init__()
        g = self.settings = cfg[kind]
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(SIZE["gap"])
        self.sf = self._value("spatial_frequency", 0, 200, "", 1, 1, PER[kind])
        self.tf = self._value("temporal_frequency_hz", -100, 100, " Hz", 0.5, 2, "Stripes per second that pass a point; negative: the other way")
        v.addLayout(theme.side_by_side(theme.form_field("Spatial frequency", self.sf), theme.form_field("Temporal frequency", self.tf)))
        if kind == "patches":
            v.addLayout(theme.side_by_side(
                theme.form_field("Right", self._value("right_deg", -180, 180, "°", 5, 1, "Negative: to the left of the animal")),
                theme.form_field("Up", self._value("up_deg", -90, 90, "°", 5, 1, "Negative: below the eye")),
                theme.form_field("Radius", self._value("radius", 0.01, 100, "", 0.1, 2, "1 is 18°"))))
        v.addLayout(theme.side_by_side(theme.form_field("Duration", Range(g, "stimulus_s", 0.05, "Duration")),
                                       theme.form_field("Between two", Range(g, "gap_s", 0.0, "Time between two"))))
        order = QtWidgets.QComboBox()
        order.setToolTip("Random: any condition at any time. Each once, then again: all are shown before one comes back")
        order.addItem("Random", "random")
        order.addItem("Each once, then again", "blocks")
        order.setCurrentIndex(order.findData(g["order"]))
        order.currentIndexChanged.connect(lambda i: g.update(order=order.itemData(i)))
        blank = self._value("blank", 0, 255, "", 1, 0, "0 is black, 255 is white")
        v.addLayout(theme.side_by_side(theme.form_field("Order", order), theme.form_field("Grey between two", blank)))
        standing = QtWidgets.QCheckBox("Next grating stands still between two")
        standing.setToolTip("It is shown standing still between two gratings, instead of the grey.")
        standing.setChecked(bool(g["standing_between"]))
        standing.toggled.connect(lambda on: g.update(standing_between=on))
        v.addWidget(standing)
        if kind == "screen_gratings":
            same = QtWidgets.QCheckBox("As many stripes in height as in width")
            same.setToolTip("As in the program VR_HAS. Oblique gratings are then at 45° only on a square display.\n"
                            "Off: stripes have the same distance in all directions; the height of the displays has to be entered.")
            same.setChecked(bool(g["same_over_height"]))
            same.toggled.connect(lambda on: g.update(same_over_height=on))
            v.addWidget(same)
        if kind == "wall_patches":
            v.addWidget(theme.label("Marker voltage and patch, one is shown each time:\n" + "\n".join(
                f"{x['volts']:g} V: " + tunnels.words({**g, **x}) for x in g["conditions"])))
            return
        v.addWidget(theme.label("Conditions: one is shown each time" + (
            ". 0° moves down, 90° left, 180° up, 270° right" if kind == "screen_gratings" else ""), wrap=True))
        names = ("direction_deg", "volts", "right_deg", "up_deg", "radius") if kind == "patches" else ("direction_deg", "volts")
        self.table = Conditions(g, names)
        if kind == "patches":
            self.table.setToolTip("An empty cell: the value above")
        v.addWidget(self.table)
        add, remove = QtWidgets.QPushButton("Add"), QtWidgets.QPushButton("Remove")
        add.setToolTip("A copy of the chosen condition")
        remove.setToolTip("Takes the chosen condition out of the list")
        add.clicked.connect(self.table.add)
        remove.clicked.connect(self.table.remove)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        v.addLayout(row)

    def _value(self, key, *a):
        w = _spin(a[0], a[1], self.settings[key], *a[2:])
        w.valueChanged.connect(lambda x: self.settings.update({key: x}))
        return w


class Picture(pg.GraphicsLayoutWidget):
    """The replica of what goes to the projector, or of what the animal sees (view "animal")."""

    def __init__(self, engine, view: str = "projector"):
        super().__init__()
        self.engine, self.view = engine, view
        self.box = self.addViewBox(lockAspect=True, invertY=True, enableMouse=False, enableMenu=False)
        self.image = pg.ImageItem(axisOrder="row-major")
        self.image.setLevels((0, 255))
        self.box.addItem(self.image)
        self._shape = None

    def _size(self, picture) -> tuple:
        """Width and height as they really are: the displays may be of another shape than the picture in memory."""
        h, w = picture.shape
        if self.view == "projector" and self.engine.cfg["screen"]["shape"] == "flat":
            try:
                f = flat_of(self.engine.cfg)
                w = h * 2 * f["width_cm"] / f["height_cm"]
            except (ValueError, TypeError):
                pass  # not all is entered yet
        return w, h

    def draw(self):
        picture = self.engine.picture(self.view)
        if picture is None:
            return
        self.image.setImage(picture, autoLevels=False)
        w, h = self._size(picture)
        if (w, h) != self._shape:
            self._shape = (w, h)
            self.image.setRect(QtCore.QRectF(0, 0, w, h))
            self.box.autoRange(padding=0.02)


class ScreenPanel(theme.TextPanel):
    """On which screen of the computer the picture is, and how it is turned."""

    TURNS = (("Rotate left", "left", "By 90°, counterclockwise"), ("Rotate right", "right", "By 90°, clockwise"),
             ("Flip horizontal", "across", "Exchange left and right"), ("Flip vertical", "over", "Exchange top and bottom"))

    def __init__(self, engine, flash):
        self.flat = engine.cfg["screen"]["shape"] == "flat"
        super().__init__("Displays" if self.flat else "Projector")
        self.engine, self.flash = engine, flash
        self._screens = None
        v = theme.body_layout(self)
        self.choice = {}
        for key, words in (("left_monitor", "Left display"), ("right_monitor", "Right display")) if self.flat else (("monitor", "Screen of this computer"),):
            c = self.choice[key] = theme.ShortCombo()
            c.setAccessibleName(words)
            c.setToolTip("The picture fills the chosen screen. It cannot be changed while a stimulus is shown.")
            c.activated.connect(self._chosen)
            v.addWidget(theme.form_field(words, c))
        self.turns = {}
        for pair in (self.TURNS[:2], self.TURNS[2:]):
            row = QtWidgets.QHBoxLayout()
            for words, how, tip in pair:
                b = self.turns[how] = QtWidgets.QPushButton(words)
                b.setToolTip(tip + (", on each display" if self.flat else "") + ". At once, also while a stimulus is shown")
                b.clicked.connect(lambda _=False, how=how: self._turn(how))
                row.addWidget(b, 1)
            v.addLayout(row)
        self.words = theme.label(wrap=True)
        v.addWidget(self.words)
        v.addStretch(1)

    def update_status(self, ready: bool) -> None:
        e, screens = self.engine, self.engine.screens()
        now = (screens, e.on_screens())
        if now != self._screens:
            self._screens = now
            for key, c in self.choice.items():
                c.clear()
                c.addItem("None: one wide screen" if key == "right_monitor" else "Not chosen", 0)
                for n, m in enumerate(screens, 1):
                    c.addItem(f"{n}: {m['name']}, {m['width']} x {m['height']}, {m['hz']} Hz", n)
                if now[1][key] > len(screens):  # entered, but not there now
                    c.addItem(f"{now[1][key]}: not connected", now[1][key])
                c.setCurrentIndex(c.findData(now[1][key]))
        for w in self.choice.values():
            w.setEnabled(not e.showing and not e.starting and not e.ended)
        for w in self.turns.values():
            w.setEnabled(ready)
        s = e.cfg["screen"]
        turned = [f"rotated by {s['rotate_deg']}° clockwise"] if s["rotate_deg"] else []
        turned = (["flipped horizontally"] if s["mirrored"] else []) + turned
        text = f"The picture is {' and then '.join(turned)}." if turned else "The picture is neither rotated nor flipped."
        if is_simulated(e.cfg, "vr_screen"):
            text += " The devices are simulated: a screen that is chosen here is only for trying and is not kept."
        self.words.setText(text)

    def _turn(self, how: str) -> None:
        try:
            self.engine.turn(how)
        except (ValueError, RuntimeError) as error:
            self.flash(str(error))

    def _chosen(self) -> None:
        numbers = {key: c.currentData() for key, c in self.choice.items()}
        before = self.engine.on_screens()
        if numbers == before:
            return
        self._screens = None  # the lists show again what is true
        if self.flat and numbers["left_monitor"] and numbers["left_monitor"] == numbers["right_monitor"]:
            self.flash("Both displays cannot be the same screen.")
            return
        own = self.window().screen().geometry().topLeft()
        for key, n in numbers.items():
            if n and n != before[key] and self.engine.screens()[n - 1:n] and tuple(self.engine.screens()[n - 1]["at"]) == (own.x(), own.y()):
                self.flash("The window of pyRIS is on this screen and would be covered. Move the window to another screen first.")
                return
        try:
            self.engine.move_to(numbers)
        except (ValueError, RuntimeError) as error:
            self.flash(str(error))


class DevicesPage(QtWidgets.QWidget):
    def __init__(self, engine):
        super().__init__()
        self.engine, cfg = engine, engine.cfg
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns)
        p = theme.Panel("Devices")
        v = theme.body_layout(p)
        s, flat = cfg["screen"], cfg["screen"]["shape"] == "flat"
        number = " and ".join(str(n) for n in ((s["left_monitor"], s["right_monitor"]) if flat else (s["monitor"],)) if n)
        self.cards = {}
        for kind, title, address in (("vr_screen", "Displays" if flat else "Projector", f"screen {number}" if number else ""),
                                     ("vr_position", "Input for the position", ", ".join(x for x in inputs(cfg).values() if x)),
                                     ("vr_marker", "Marker outputs", ", ".join((*analog_lines(cfg), *digital_lines(cfg))))):
            c = self.cards[kind] = _Card(title, where(cfg, kind, address or "not entered"))
            v.addWidget(c)
        self.connect_btn = QtWidgets.QPushButton("Connect all")
        self.connect_btn.setIcon(icon("plug"))
        self.connect_btn.setToolTip("Try again to connect what is not connected. Changed settings need a restart.")
        self.connect_btn.clicked.connect(engine.connect)
        self.try_btn = TryButton(engine)
        v.addLayout(theme.side_by_side((self.connect_btn, 0), (self.try_btn, 0), (QtWidgets.QWidget(), 1)))
        v.addStretch(1)
        columns.add(p, 520)
        p = theme.Panel("Log")
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        set_kind(self.log, "log")
        theme.body_layout(p).addWidget(self.log)
        columns.add(p, share=1)
        self._n = 0

    def update_status(self):
        e = self.engine
        for kind, c in self.cards.items():
            if e.ended:
                c.set("error", "Ended")
            elif kind in e.labels:
                c.set("ok", "Connected", e.labels[kind])
            elif e.starting:
                c.set("busy", "Starting")
            else:
                c.set("error", "Not found", e.errors.get(kind, ""))
        self.connect_btn.setEnabled(bool(e.errors) and not e.starting and not e.ended)
        for when, level, text in e.log[self._n:]:
            self.log.appendPlainText(f"{when}  {level:<5}  {text}")
            self._n += 1


class VRWindow(BaseWindow):
    IN_WORDS = "VR"  # in the top bar of the window that this is a page of
    PAGES, PAGE_ICONS = PAGES, PAGE_ICONS

    def __init__(self, engine, host=None):
        super().__init__(engine, host)
        self._t0 = None
        self.rec_btn.setText("Show")
        self.rec_btn.setIcon(icon("play", "on_accent"))
        self.rec_btn.setToolTip("Show the chosen stimulus to the animal. While one is shown: start again with the present settings.\n"
                                "Nothing is saved here; the auxiliary recorder records the signals.")
        self.stop_btn.setToolTip("Grey screen, marker outputs at 0 V")
        self.live_btn.hide()
        self.snap_btn.hide()

        page = Borders(SIDE, "columns")
        self.pages.addWidget(page)
        left = QtWidgets.QWidget()
        self.left = QtWidgets.QVBoxLayout(left)
        self.left.setContentsMargins(0, 0, 0, 0)
        self.left.setSpacing(SIZE["gap"])
        page.add(left, 480)
        self._build_stimulus()
        self.flat = self.cfg["screen"]["shape"] == "flat"
        (self._build_flat if self.flat else self._build_ring)()
        self.left.addStretch(1)
        page.add(self._build_picture(), share=1)

        self.devices = DevicesPage(engine)
        self.settings = SettingsPage(engine, sections=[*sections(self.cfg), *([share.section(), pages_part.SECTION] if host is None else [])], check=check,
                                     parts={"Pages": pages_part.PagesPart(self), "Triggers": share.State(self.link_state)} if host is None else None)
        self.pages.addWidget(self.devices)
        self.pages.addWidget(self.settings)
        self.page_list.opened.connect(self.pages.setCurrentIndex)
        self.outer.addWidget(self._build_footer())
        self._start()
        self._tick()  # the buttons are right from the start

    # ------------------------------------------------------------------ the panels
    def _build_stimulus(self):
        v = self._group("Stimulus").body
        self.kind = QtWidgets.QComboBox()
        self.kind.setToolTip("What the animal sees. The settings below belong to it")
        self.kind.setAccessibleName("Stimulus")
        kinds = [k for k in KINDS if k not in (ON_RING if self.cfg["screen"]["shape"] == "flat" else ON_DISPLAYS)]
        for key in kinds:
            self.kind.addItem(KINDS[key], key)
        v.addWidget(self.kind)
        self.forms = QtWidgets.QStackedWidget()
        v.addWidget(self.forms)
        tunnel = QtWidgets.QWidget()
        t = QtWidgets.QVBoxLayout(tunnel)
        t.setContentsMargins(0, 0, 0, 0)
        p, c = self.cfg["position"], self.cfg["tunnel"]
        self.gain = _spin(-1000, 1000, p["units_per_volt"], " units", 0.05, 3,
                          "How far the animal moves for each volt of the visual flow signal. Negative: backwards")
        self.gain.valueChanged.connect(lambda x: p.update(units_per_volt=x))
        self.period = _spin(0.01, 1000, c["period"], " units", 0.5, 2, "From one stripe to the next. The tunnel is 12 units wide")
        self.period.valueChanged.connect(lambda x: c.update(period=x))
        t.addLayout(theme.side_by_side(theme.form_field("Distance per volt", self.gain), theme.form_field("Length of a stripe", self.period)))
        t.addStretch(1)
        self.forms.addWidget(tunnel)
        if "lfm" in kinds:
            self.forms.addWidget(self._tunnel_2d_form())
            self.forms.addWidget(self._lfm_form())
        self.gratings, self.patches = GratingSettings(self.cfg, "gratings"), GratingSettings(self.cfg, "patches")
        self.forms.addWidget(self.gratings)
        self.forms.addWidget(self.patches)
        if "lfm" in kinds:
            self.wall_patches = GratingSettings(self.cfg, "wall_patches")
            self.forms.addWidget(self.wall_patches)
            self.forms.addWidget(self._noise_form())
        if "stripes" in kinds:
            self.forms.addWidget(self._stripes_form())
            self.screen_gratings = GratingSettings(self.cfg, "screen_gratings")
            self.forms.addWidget(self.screen_gratings)
        self.slow = QtWidgets.QCheckBox("Slow running moves the picture too")
        self.slow.setToolTip("On: small changes of the voltage are kept until they add up to the noise of the input. Off: they are dropped, so the "
                             "picture stands still while the animal runs very slowly")
        self.slow.setChecked(bool(p["keep_small_changes"]))
        self.slow.toggled.connect(lambda on: p.update(keep_small_changes=on))
        self.kind.setCurrentIndex(self.kind.findData(self.cfg["stimulus"]))
        self.kind.currentIndexChanged.connect(self._choose)
        v.addWidget(self.slow)
        self._choose(self.kind.currentIndex())
        self.note = theme.Status()
        v.addWidget(self.note)

    def take_gratings(self, kind: str, settings: dict) -> None:
        """Those of another setup, into the settings and the form."""
        self.cfg[kind].clear()
        self.cfg[kind].update(copy.deepcopy(settings))
        old = getattr(self, kind, None)
        if old is not None:
            at = self.forms.indexOf(old)
            self.forms.removeWidget(old)
            old.deleteLater()
            setattr(self, kind, GratingSettings(self.cfg, kind))
            self.forms.insertWidget(at, getattr(self, kind))
            self._choose(self.kind.currentIndex())

    def _tunnel_2d_form(self):
        c, form = self.cfg["tunnel_2d"], QtWidgets.QWidget()
        t = QtWidgets.QVBoxLayout(form)
        t.setContentsMargins(0, 0, 0, 0)

        def value(settings, key, *a):
            w = _spin(a[0], a[1], settings[key], *a[2:])
            w.valueChanged.connect(lambda x: settings.update({key: x}))
            return w
        self.length = _spin(3, 1000, c["length"], " units", 1, 0, "From the start to the target, from the next run on. The tunnel is 8 units wide. "
                            "Enter it for each mouse: the last length stays here")
        self.length.valueChanged.connect(self.engine.set_length)
        t.addLayout(theme.side_by_side(theme.form_field("Length", self.length),
                                       theme.form_field("Pause after a reward", value(c, "pause_s", 0, LONGEST_S, " s", 0.5, 1, "Grey screen, then the next run begins"))))
        t.addLayout(theme.side_by_side(
            theme.form_field("Distance per volt", value(c, "units_per_volt", -1000, 1000, " units", 0.05, 3, "For each volt of the visual flow. Negative: a falling voltage is forward")),
            theme.form_field("Turning per volt", value(c, "right_deg_per_volt", -1000, 1000, "°", 0.05, 3, "To the right for each volt of the turning. Negative: to the left"))))
        r = c["training"]
        self.training = QtWidgets.QCheckBox("Longer when rewards come too fast")
        self.training.setToolTip("Makes the tunnel longer when rewards come faster than wanted: by the same factor, by half at most, up to the "
                                 "next multiple of 4. It never becomes shorter by itself")
        self.training.setChecked(bool(r["on"]))
        self.training.toggled.connect(lambda on: r.update(on=on))
        t.addWidget(self.training)
        every = value(r, "every", 1, 1000, " rewards", 1, 0, "Their mean interval counts")
        every.valueChanged.connect(lambda x: r.update(every=int(x)))
        t.addLayout(theme.side_by_side(
            theme.form_field("Wanted: one every", value(r, "interval_s", 0.1, LONGEST_S, " s", 1, 1, "Rewards given by hand count too")),
            theme.form_field("Look after", every), theme.form_field("At most", value(r, "longest", 3, 1000, " units", 1, 0, "The greatest length"))))
        self.length_now = theme.label("", "numbers")
        t.addWidget(self.length_now)
        p = c["perturbation"]
        self.perturb = QtWidgets.QCheckBox("Turn the view once in a run")
        self.perturb.setToolTip("To the left or to the right, at random.")
        self.perturb.setChecked(bool(p["on"]))
        self.perturb.toggled.connect(lambda on: p.update(on=on))
        t.addWidget(self.perturb)
        percent = [_spin(0, 100, 100 * float(p[key]), " %", 5, 0, tip) for key, tip in (
            ("from", "Of the length: not before this place"), ("to", "Of the length: not after this place"), ("probability", "In how many of the runs"))]
        for key, w in zip(("from", "to", "probability"), percent):
            w.valueChanged.connect(lambda x, key=key: p.update({key: x / 100}))
        cells = theme.side_by_side(*(theme.form_field(words, w) for words, w in zip(
            ("By", "From", "To", "Runs"), (value(p, "degrees", 0, 180, "°", 5, 1, "At once, not slowly"), *percent))))
        t.addLayout(cells)
        self.reward_btn, self.again_btn = QtWidgets.QPushButton("Give a reward"), QtWidgets.QPushButton("Back to the start")
        self.reward_btn.setToolTip("Gives one reward now, wherever the mouse is")
        self.again_btn.setToolTip("Straight ahead, without a reward")
        self.reward_btn.clicked.connect(lambda: self._to_engine(self.engine.reward))
        self.again_btn.clicked.connect(lambda: self._to_engine(self.engine.begin_again))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.reward_btn)
        row.addWidget(self.again_btn)
        row.addStretch(1)
        t.addLayout(row)
        t.addStretch(1)
        return form

    def _noise_form(self):
        c, form = self.cfg["sparse_noise"], QtWidgets.QWidget()
        t = QtWidgets.QVBoxLayout(form)
        t.setContentsMargins(0, 0, 0, 0)
        cells = {}
        for key, low, high, unit, step, decimals, tip in (
                ("frame_s", 0.05, LONGEST_S, " s", 0.05, 2, "Then come other dots"), ("total_s", 1, 24 * LONGEST_S, " s", 10, 0, "Then the screen is grey"),
                ("size", LEAST, MOST, "", 1, 0, "256 is the whole wall around the animal, 270°"), ("blank", 0, 255, "", 1, 0, "0 is black, 255 is white")):
            w = cells[key] = _spin(low, high, c[key], unit, step, decimals, tip)
            w.valueChanged.connect(lambda x, key=key: c.update({key: int(x) if key == "size" else x}))
        t.addLayout(theme.side_by_side(theme.form_field("Each picture", cells["frame_s"]), theme.form_field("In all", cells["total_s"])))
        t.addLayout(theme.side_by_side(theme.form_field("Size of a dot", cells["size"]), theme.form_field("Grey", cells["blank"])))
        t.addWidget(theme.label("The places of the dots go into the .vrd file of the recording."))
        t.addStretch(1)
        return form

    def _to_engine(self, command) -> None:
        try:
            command()
        except RuntimeError as error:
            self._flash(str(error))

    def _lfm_form(self):
        c, form = self.cfg["lfm"], QtWidgets.QWidget()
        t = QtWidgets.QVBoxLayout(form)
        t.setContentsMargins(0, 0, 0, 0)
        gain = _spin(-1000, 1000, c["units_per_volt"], " units", 0.05, 3, "How far the mouse moves for each volt of the visual flow. Negative: backwards")
        gain.valueChanged.connect(lambda x: c.update(units_per_volt=x))
        after = _spin(0, 10000, c["next_after"], " units", 1, 0, "From the beginning of one patch. By then the mouse has passed it")
        after.valueChanged.connect(lambda x: c.update(next_after=x))
        t.addLayout(theme.side_by_side(theme.form_field("Distance per volt", gain), theme.form_field("Next patch after", after)))
        lines = "\n".join(f"{x['volts']:g} V: {tunnels.words(x)}" for x in c["conditions"])
        t.addWidget(theme.label("A patch of the wall stands still for the mouse as long as\nthe VR controller asks for it. Voltage of its input:\n" + lines))
        t.addStretch(1)
        return form

    def _stripes_form(self):
        s, form = self.cfg["stripes"], QtWidgets.QWidget()
        t = QtWidgets.QVBoxLayout(form)
        t.setContentsMargins(0, 0, 0, 0)
        self.way = _spin(-1000, 1000, s["cm_per_volt"], " cm", 0.05, 3,
                         "How far the stripes move on the glass for each volt of the visual flow signal. Negative: backwards")
        self.way.valueChanged.connect(lambda x: s.update(cm_per_volt=x))
        self.apart = _spin(0.01, 1000, s["period_cm"], " cm", 0.1, 2, "From one stripe to the next, on the glass")
        self.apart.valueChanged.connect(lambda x: s.update(period_cm=x))
        t.addLayout(theme.side_by_side(theme.form_field("Distance per volt", self.way), theme.form_field("From stripe to stripe", self.apart)))
        t.addStretch(1)
        return form

    def _choose(self, i):
        self.cfg["stimulus"] = self.kind.itemData(i)
        self.forms.setCurrentIndex(i)
        self.slow.setVisible(self.cfg["stimulus"] in FOLLOWS)
        for k in range(self.forms.count()):  # the panel is only as high as the form that is open
            policy = QtWidgets.QSizePolicy.Policy.Preferred if k == i else QtWidgets.QSizePolicy.Policy.Ignored
            self.forms.widget(k).setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, policy)
        self.forms.adjustSize()

    def _build_ring(self):
        s, v = self.cfg["screen"], self._group("Ring on the projector").body
        self.ring = {}
        for keys in ((("inner_radius", "Inner radius", 0, 3), ("outer_radius", "Outer radius", 0.02, 4)),
                     (("centre_x", "To the right", -2, 2), ("centre_y", "Up", -2, 2), ("turn_deg", "Turned", -360, 360))):
            cells = []
            for key, words, low, high in keys:
                deg = key == "turn_deg"
                w = self.ring[key] = _spin(low, high, s[key], "°" if deg else "", 0.5 if deg else 0.005, 1 if deg else 3,
                                           "Counterclockwise" if deg else "In halves of the picture's height")
                w.valueChanged.connect(lambda x, key=key: self._ring_changed(key, x))
                cells.append(theme.form_field(words, w))
            v.addLayout(theme.side_by_side(*cells))

    def _build_flat(self):
        s, v = self.cfg["screen"]["flat"], self._group("Two flat displays in a V").body
        self.place = {}
        tips = {"width_cm": "Of the visible part of one display", "height_cm": "Of the visible part of one display",
                "angle_deg": "Between the two displays; 180° is one flat wall",
                "distance_cm": "From the eye of the animal straight ahead to the edge where the displays meet",
                "eye_height_cm": "Above the lower edge of the visible part", "gap_cm": "Not visible where they meet: both frames together"}
        for keys in ((("width_cm", "Width of one"), ("height_cm", "Height of one"), ("angle_deg", "Angle")),
                     (("distance_cm", "Eye to edge"), ("eye_height_cm", "Eye above edge"), ("gap_cm", "Gap"))):
            cells = []
            for key, words in keys:
                low, high = FLAT[key][1:]
                step = 1.0 if key == "angle_deg" else 0.5
                w = self.place[key] = _spin(low - step, high, low - step if s[key] is None else s[key], "°" if key == "angle_deg" else " cm", step, 1, tips[key])
                theme.word_at_lowest(w, "not entered")
                w.valueChanged.connect(lambda x, key=key, low=low: self._flat_changed(key, None if x < low else x))
                cells.append(theme.form_field(words, w))
            v.addLayout(theme.side_by_side(*cells))

    def _flat_changed(self, key, value):
        self.cfg["screen"]["flat"][key] = value
        try:
            self.engine.move_ring()
        except ValueError as error:
            self._flash(str(error))

    def _ring_changed(self, key, value):
        before, self.cfg["screen"][key] = self.cfg["screen"][key], value
        try:
            self.engine.move_ring()
        except ValueError as error:
            self.cfg["screen"][key] = before
            w = self.ring[key]
            w.blockSignals(True)
            w.setValue(before)
            w.blockSignals(False)
            self._flash(str(error))

    def _build_picture(self):
        rows = Borders(UP, "rows")
        p = theme.Panel("What the mouse sees")
        self.seen = Picture(self.engine, "animal")
        body = theme.body_layout(p)
        body.addWidget(self.seen, 1)
        self.seen_words = theme.label(wrap=True)
        body.addWidget(self.seen_words)
        rows.add(p, share=3)
        p = theme.Panel("On the displays" if self.flat else "On the projector")
        self.picture = Picture(self.engine)
        body = theme.body_layout(p)
        body.addWidget(self.picture, 1)
        body.addWidget(theme.label("Left half: left display, right half: right display. They meet in the middle, ahead of the mouse." if self.flat else
                                   "Ahead of the mouse is at the bottom of the ring, up is outside, unless the picture is turned.", wrap=True))
        self.screen_panel = ScreenPanel(self.engine, self._flash)
        below = rows.add(Borders(SIDE, "picture and screen"), share=2)
        below.add(p, share=1)
        below.add(self.screen_panel, 330)
        return rows

    def _show_replica(self):
        """Drawn by a process of its own (engine/vr/replica.py), never by the one that draws for the mouse."""
        side, low, high = LOOKS["flat" if self.flat else "ring"]
        seen, problem = sees(self.cfg), self.engine.replica.problem
        self.seen.setVisible(seen and not problem)
        self.picture.setVisible(not problem)
        missing = ", ".join(FLAT[k][0] for k, x in self.cfg["screen"]["flat"].items() if x is None) if self.flat else ""
        words = f"Left to right: {side}° to the left to {side}° to the right of the mouse. Bottom to top: {-low}° down to {high}° up."
        if not seen:
            words = f"Can be worked out once the place of the displays is entered: {missing}."
        elif missing:
            words += f" Simulated displays: made-up values stand for what is not entered ({missing})."
        self.seen_words.setText(problem or words)
        if not problem:
            self.picture.draw()
            if seen:
                self.seen.draw()

    # ------------------------------------------------------------------ what BaseWindow needs
    def _params(self):
        """The panels write every change into the settings at once."""

    def frames_saved(self) -> int:
        return 0

    def _snapshot(self):
        """The button is hidden."""

    def _live(self):
        """The button is hidden."""

    def _record(self):
        try:
            self.engine.start()
            self._t0 = time.monotonic()
        except (ValueError, RuntimeError) as error:
            self._problem(error)

    def running_words(self):
        return ("Virtual reality", "A stimulus is on the screen. Stop it?") if self.engine.state == "live" else None

    def _show_state(self, kind: str, words: str) -> None:
        super()._show_state(kind, words)
        tell_host(self, kind, words)

    def _problem(self, message):
        super()._problem(message)
        problem_to_host(self, message)

    # ------------------------------------------------------------------ display
    def _build_footer(self):
        f = QtWidgets.QFrame()
        set_kind(f, "bar")
        lay = QtWidgets.QHBoxLayout(f)
        lay.setSpacing(2 * SIZE["gap"])
        self.f = {}
        for name, tip in (("Pictures", "Rate at which the screen takes them"),
                          ("Late", "Since the stimulus was started: the picture before stayed on the screen instead"),
                          ("Longest delay", "From reading the position until the screen took the picture, since the start. The time in the "
                                            "projector or display itself is not in it."),
                          ("Position", "Of the animal in the tunnel, or of the stripes on the displays, since the start"), ("Input", "Voltage of the visual flow, and how much it varied in the last 5 s. While the ball stands still that is "
                                    "the noise: compare it with the noise on the Settings page, Tunnel."),
                          ("Shown", "Since the start: gratings, patches, pictures of the sparse noise, or completed runs of the 2D tunnel")):
            lay.addWidget(theme.label(name))
            self.f[name] = theme.label("–", "numbers")
            self.f[name].setToolTip(tip)
            lay.addWidget(self.f[name])
        lay.addStretch(1)
        return f

    def _needs_the_cores(self) -> bool:
        return bool(self.engine.showing)  # the picture follows the animal

    def _tick(self):
        e, showing = self.engine, self.engine.showing
        ready = not e.starting and not e.ended and "vr_screen" in e.labels
        self._show_state(*(("busy", "Starting") if e.starting else ("error", "Stopped working") if e.ended else
                           ("error", "Devices missing") if not ready else STATES[showing]))
        self.rec_btn.setText("Show again" if showing else "Show")
        self.rec_btn.setEnabled(ready)
        self.stop_btn.setEnabled(bool(showing))
        self._new_log_entries()
        self._show_clock(time.monotonic() - self._t0 if showing and self._t0 else 0)
        self.note.setText("Changes are shown after Show again" if showing else "")
        self.devices.update_status()
        n = e.numbers()
        if self.pages.currentIndex() == 0:
            self._show_replica()
            self.screen_panel.update_status(ready)
        self.f["Pictures"].setText(f"{n['rate_hz']:.1f} Hz" if ready else "–")
        self.f["Late"].setText(f"{n['late']:.0f}" if showing else "–")
        self.f["Longest delay"].setText(f"{n['slowest_ms']:.1f} ms" if showing else "–")
        turned = f", {abs(n['heading_deg']):.0f}° {'left' if n['heading_deg'] > 0 else 'right'}" if showing == "tunnel_2d" else ""
        self.f["Position"].setText(f"{n['units']:.1f} {'cm' if showing == 'stripes' else 'units'}{turned}" if showing in FOLLOWS else "–")
        self.f["Input"].setText(f"{n['volts']:.3f} V, varied by {n['spread_v']:.3f} V" if showing in FOLLOWS else "–")
        self.f["Shown"].setText(f"{n['shown']:.0f}" if showing and (showing not in FOLLOWS or showing in ON_RING) else "–")
        if not self.flat:
            self.reward_btn.setEnabled(showing == "tunnel_2d")
            self.again_btn.setEnabled(showing == "tunnel_2d")
            now = f"Next run: {n['length']:g} units" + (f", a reward every {n['interval_s']:.1f} s" if n["interval_s"] else "")
            self.length_now.setText(now if showing == "tunnel_2d" and n["length"] else "")
            if not self.length.hasFocus() and self.length.value() != self.cfg["tunnel_2d"]["length"]:
                self.length.blockSignals(True)  # it is the engine's own value
                self.length.setValue(self.cfg["tunnel_2d"]["length"])
                self.length.blockSignals(False)
        self._show_profile()
