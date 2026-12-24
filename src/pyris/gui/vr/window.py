"""The window of the virtual reality, laid out like those of the other setups (base_window.py).

Stimulus: what is shown and its settings on the left, a small copy of the picture on the right. Then Devices and Settings.
Nothing is saved here, and the top bar says so.
"""

from __future__ import annotations

import copy
import time

import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from ...drivers import is_simulated
from ...engine.vr.settings import FLAT, FOLLOWS, LONGEST_S, ON_DISPLAYS, check, flat_of
from .. import theme
from ..base_window import BaseWindow
from ..devices_page import _Card
from ..settings_page import SettingsPage
from .settings import sections

PAGES, PAGE_ICONS = ("Stimulus", "Devices", "Settings"), ("play", "plug", "gear")
KINDS = {"tunnel": "Tunnel", "gratings": "Gratings all around", "patches": "Grating patches",
         "stripes": "Stripes on the displays", "screen_gratings": "Gratings on the displays"}
STATES = {"": ("idle", "Idle, grey screen"), "tunnel": ("active", "Tunnel, not saving"),
          "gratings": ("active", "Gratings, not saving"), "patches": ("active", "Patches, not saving"),
          "stripes": ("active", "Stripes, not saving"), "screen_gratings": ("active", "Gratings, not saving")}
PER = {"gratings": "Stripes over the 270° of the wall, when they are upright", "patches": "Stripes per unit; the patch is 3 units away",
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
        super().__init__(0, len(names))
        self.settings, self.names = settings, names
        self.setHorizontalHeaderLabels([COLUMNS[n] for n in names])
        self.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.verticalHeader().hide()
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
            if len(values) > 1 and name != "volts" or not values and name in ("direction_deg", "volts"):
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
        order.addItem("Random", "random")
        order.addItem("Each once, then again", "blocks")
        order.setCurrentIndex(order.findData(g["order"]))
        order.currentIndexChanged.connect(lambda i: g.update(order=order.itemData(i)))
        blank = self._value("blank", 0, 255, "", 1, 0, "0 is black, 255 is white")
        v.addLayout(theme.side_by_side(theme.form_field("Order", order), theme.form_field("Grey between two", blank)))
        standing = QtWidgets.QCheckBox("Show the next grating standing still between two, instead of the grey")
        standing.setChecked(bool(g["standing_between"]))
        standing.toggled.connect(lambda on: g.update(standing_between=on))
        v.addWidget(standing)
        if kind == "screen_gratings":
            same = QtWidgets.QCheckBox("As many stripes over the height as over the width")
            same.setToolTip("As in the program VR_HAS. Oblique gratings are then at 45° only on a square display.\n"
                            "Off: stripes have the same distance in all directions; the height of the displays has to be entered.")
            same.setChecked(bool(g["same_over_height"]))
            same.toggled.connect(lambda on: g.update(same_over_height=on))
            v.addWidget(same)
        v.addWidget(theme.label("Conditions: one is shown each time" + (
            ". 0° moves down, 90° left, 180° up, 270° right" if kind == "screen_gratings" else ""), wrap=True))
        names = ("direction_deg", "volts", "right_deg", "up_deg", "radius") if kind == "patches" else ("direction_deg", "volts")
        self.table = Conditions(g, names)
        if kind == "patches":
            self.table.setToolTip("An empty cell: the value above")
        v.addWidget(self.table)
        add, remove = QtWidgets.QPushButton("Add"), QtWidgets.QPushButton("Remove")
        add.setToolTip("A copy of the chosen condition")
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
    """The small copy of what is on the screen."""

    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self.box = self.addViewBox(lockAspect=True, invertY=True, enableMouse=False, enableMenu=False)
        self.image = pg.ImageItem(axisOrder="row-major")
        self.image.setLevels((0, 255))
        self.box.addItem(self.image)
        self._shape = None

    def draw(self):
        picture = self.engine.picture()
        if picture is None:
            return
        self.image.setImage(picture, autoLevels=False)
        h, w = picture.shape
        if self.engine.cfg["screen"]["shape"] == "flat":  # the copy has the size of the ring's picture; the displays are wider
            try:
                f = flat_of(self.engine.cfg)
                w = h * 2 * f["width_cm"] / f["height_cm"]
            except (ValueError, TypeError):
                pass  # not all is entered yet
        if (w, h) != self._shape:
            self._shape = (w, h)
            self.image.setRect(QtCore.QRectF(0, 0, w, h))
            self.box.autoRange(padding=0.02)


class DevicesPage(QtWidgets.QWidget):
    def __init__(self, engine):
        super().__init__()
        self.engine, cfg = engine, engine.cfg
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        p = theme.Panel("Devices")
        p.setFixedWidth(520)
        v = theme.body_layout(p)
        s, flat = cfg["screen"], cfg["screen"]["shape"] == "flat"
        number = " and ".join(str(n) for n in ((s["left_monitor"], s["right_monitor"]) if flat else (s["monitor"],)) if n)
        self.cards = {}
        for kind, title, address in (("vr_screen", "Displays" if flat else "Projector", f"screen {number}" if number else ""),
                                     ("vr_position", "Input for the position", cfg["position"]["input"]),
                                     ("vr_marker", "Marker outputs", ", ".join(map(str, cfg["marker"]["lines"])))):
            c = self.cards[kind] = _Card(title, "simulated" if is_simulated(cfg, kind) else address or "not entered")
            v.addWidget(c)
        self.connect_btn = QtWidgets.QPushButton("Connect all")
        self.connect_btn.setIcon(icon("plug"))
        self.connect_btn.setToolTip("Try again to connect what is not connected. Changed settings need a restart.")
        self.connect_btn.clicked.connect(engine.connect)
        v.addWidget(self.connect_btn, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        v.addStretch(1)
        lay.addWidget(p)
        p = theme.Panel("Log")
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        set_kind(self.log, "log")
        theme.body_layout(p).addWidget(self.log)
        lay.addWidget(p, 1)
        self._n = 0

    def update_status(self):
        e = self.engine
        for kind, c in self.cards.items():
            if e.ended:
                c.set("error", "Ended")
            elif kind in e.labels:
                c.set("ok", "Connected", e.labels[kind])
            elif e.starting:
                c.set("idle", "Starting")
            else:
                c.set("error", "Not found", e.errors.get(kind, ""))
        self.connect_btn.setEnabled(bool(e.errors) and not e.starting and not e.ended)
        for when, level, text in e.log[self._n:]:
            self.log.appendPlainText(f"{when}  {level:<5}  {text}")
            self._n += 1


class VRWindow(BaseWindow):
    PAGES, PAGE_ICONS = PAGES, PAGE_ICONS

    def __init__(self, engine):
        super().__init__(engine)
        self._t0 = None
        self.rec_btn.setText("Show")
        self.rec_btn.setIcon(icon("play", "on_accent"))
        self.rec_btn.setToolTip("Show the chosen stimulus to the animal. While one is shown: start again with the present settings.\n"
                                "Nothing is saved here; the auxiliary recorder records the signals.")
        self.stop_btn.setToolTip("Grey screen, marker outputs at 0 V")
        self.live_btn.hide()
        self.snap_btn.hide()

        page = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        self.pages.addWidget(page)
        left = QtWidgets.QWidget()
        left.setFixedWidth(480)
        self.left = QtWidgets.QVBoxLayout(left)
        self.left.setContentsMargins(0, 0, 0, 0)
        self.left.setSpacing(SIZE["gap"])
        row.addWidget(left)
        self._build_stimulus()
        self.flat = self.cfg["screen"]["shape"] == "flat"
        (self._build_flat if self.flat else self._build_ring)()
        self.left.addStretch(1)
        row.addWidget(self._build_picture(), 1)

        self.devices = DevicesPage(engine)
        self.settings = SettingsPage(engine, sections=sections(self.cfg), check=check)
        self.pages.addWidget(self.devices)
        self.pages.addWidget(self.settings)
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.outer.addWidget(self._build_footer())
        self._start()
        self._tick()  # the buttons are right from the start

    # ------------------------------------------------------------------ the panels
    def _build_stimulus(self):
        v = self._group("Stimulus").body
        self.kind = QtWidgets.QComboBox()
        self.kind.setAccessibleName("Stimulus")
        kinds = [k for k in KINDS if k not in ON_DISPLAYS or self.cfg["screen"]["shape"] == "flat"]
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
        self.gratings, self.patches = GratingSettings(self.cfg, "gratings"), GratingSettings(self.cfg, "patches")
        self.forms.addWidget(self.gratings)
        self.forms.addWidget(self.patches)
        if "stripes" in kinds:
            self.forms.addWidget(self._stripes_form())
            self.screen_gratings = GratingSettings(self.cfg, "screen_gratings")
            self.forms.addWidget(self.screen_gratings)
        self.slow = QtWidgets.QCheckBox("Slow running moves the picture too")
        self.slow.setToolTip("On: small changes of the voltage are kept until they have added up to the noise of the input (Settings, Tunnel).\n"
                             "Off: a change from picture to picture that is smaller than the noise is dropped, so the picture stands still\n"
                             "while the animal runs very slowly. The programs VR_HAS and VR_core do that.")
        self.slow.setChecked(bool(p["keep_small_changes"]))
        self.slow.toggled.connect(lambda on: p.update(keep_small_changes=on))
        self.kind.currentIndexChanged.connect(self._choose)
        self.kind.setCurrentIndex(self.kind.findData(self.cfg["stimulus"]))
        self._choose(self.kind.currentIndex())
        v.addWidget(self.slow)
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

    def _stripes_form(self):
        s, form = self.cfg["stripes"], QtWidgets.QWidget()
        t = QtWidgets.QVBoxLayout(form)
        t.setContentsMargins(0, 0, 0, 0)
        self.way = _spin(-1000, 1000, s["cm_per_volt"], " cm", 0.05, 3,
                         "How far the stripes move on the glass for each volt of the visual flow signal. Negative: backwards")
        self.way.valueChanged.connect(lambda x: s.update(cm_per_volt=x))
        self.apart = _spin(0.01, 1000, s["period_cm"], " cm", 0.1, 2, "From one stripe to the next, on the glass")
        self.apart.valueChanged.connect(lambda x: s.update(period_cm=x))
        t.addLayout(theme.side_by_side(theme.form_field("Way per volt", self.way), theme.form_field("From stripe to stripe", self.apart)))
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
                w.setSpecialValueText("not entered")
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
        p = theme.Panel("On the displays" if self.flat else "On the projector")
        self.picture = Picture(self.engine)
        v = theme.body_layout(p)
        v.addWidget(self.picture, 1)
        self.picture_words = theme.label("Small copy, ten times a second. " + (
            "Left half: left display, right half: right display. They meet in the middle, ahead of the animal." if self.flat else
            "Ahead of the animal is at the bottom of the ring, up is outside."))
        v.addWidget(self.picture_words)
        return p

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

    def may_close(self, recording_asked=False) -> bool:
        if self.engine.state == "live" and not recording_asked:
            if QtWidgets.QMessageBox.question(self, "Virtual reality", "A stimulus is on the screen. Stop it and quit?"
                                              ) != QtWidgets.QMessageBox.StandardButton.Yes:
                return False
        return super().may_close(recording_asked)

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
                          ("Shown", "Gratings since the start")):
            lay.addWidget(theme.label(name))
            self.f[name] = theme.label("–", "numbers")
            self.f[name].setToolTip(tip)
            lay.addWidget(self.f[name])
        lay.addStretch(1)
        return f

    def _tick(self):
        e, showing = self.engine, self.engine.showing
        ready = not e.starting and not e.ended and "vr_screen" in e.labels
        self._show_state(*(("idle", "Starting") if e.starting else ("error", "Stopped working") if e.ended else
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
            self.picture.draw()
        self.f["Pictures"].setText(f"{n['rate_hz']:.1f} Hz" if ready else "–")
        self.f["Late"].setText(f"{n['late']:.0f}" if showing else "–")
        self.f["Longest delay"].setText(f"{n['slowest_ms']:.1f} ms" if showing else "–")
        self.f["Position"].setText(f"{n['units']:.1f} {'units' if showing == 'tunnel' else 'cm'}" if showing in FOLLOWS else "–")
        self.f["Input"].setText(f"{n['volts']:.3f} V, varied by {n['spread_v']:.3f} V" if showing in FOLLOWS else "–")
        self.f["Shown"].setText(f"{n['shown']:.0f}" if showing and showing not in FOLLOWS else "–")
        self._show_profile()
