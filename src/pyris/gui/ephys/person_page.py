"""The page Sensory stimuli of a setup for human EEG: what the person sees and hears, when, and how far away it is. Engine: engine/person/."""

from __future__ import annotations

import copy
import math
import time

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from ...drivers import NONE, is_simulated
from ...engine.person import plan as plans
from ...engine.person import settings as s_
from ...engine.person import world as w_
from ...engine.person.settings import CONDITION, GRATING, LISTED, NOTHING, ODDBALL, PATTERNS, PROTOCOLS, STILL, WORLD_, cautions, check, screen_of, with_protocol
from .. import tables, theme
from ..borders import SIDE, UP, Borders
from ..twophoton.headset_window import CABLE_TIP, FIREWALL
from .fields import Fields, Item
from .person_world import WorldPanels

DEG = {"suffix": "°", "decimals": 2}
SECONDS = {"suffix": " s", "decimals": 3, "high": 3600.0}
HEAD = ("Name", "Picture", "Contrast", "Size", "Place", "Sound")
STEPS = ("Connect the headset: to the same network as this computer, or by a USB cable with the button below.",
         "Open the address in the browser of the headset. It warns that it does not know this computer: choose Advanced, then Proceed. It asks only the first time.",
         "Enter the code, put the headset on the participant, and let them press Begin. Start the stimuli here.")
SEEN_DEG = 90.0  # this much of the view in the headset is drawn here
DRAWN = (480, 270)  # pixels of the picture


def _options(words: dict) -> tuple:
    return tuple(words.items())


def _duration(seconds: float) -> str:
    return f"{seconds:.0f} s" if seconds < 120 else f"{seconds / 60:.1f} min"


class Picture(QtWidgets.QWidget):
    """What the person sees, drawn small, with its proportions."""

    def __init__(self):
        super().__init__()
        self.image = None
        self.setMinimumSize(240, 135)
        self.setAccessibleName("What the participant sees")

    def show_picture(self, pixels: np.ndarray) -> None:
        h, w = pixels.shape[:2]
        self.image = QtGui.QImage(pixels.tobytes(), w, h, 3 * w, QtGui.QImage.Format.Format_RGB888)
        self.update()

    def paintEvent(self, _ev):
        if self.image is None:
            return
        size = self.image.size().scaled(self.size(), QtCore.Qt.AspectRatioMode.KeepAspectRatio)
        r = QtCore.QRect(QtCore.QPoint(0, 0), size)
        r.moveCenter(self.rect().center())
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(r, self.image)


class PersonPage(QtWidgets.QWidget):
    """change(sections) gives new settings to the engine, tell(problem) shows what was refused."""

    def __init__(self, engine, change, tell):
        super().__init__()
        self.engine, self.person, self.cfg, self.change, self.tell = engine, engine.person, engine.cfg, change, tell
        hardware = self.cfg["hardware"]
        self.has_screen, self.has_sound = hardware["person_screen"] != NONE, hardware["person_sound"] != NONE
        self.simulated = is_simulated(self.cfg, "person_screen")
        self.at = 0  # the chosen condition
        self._since = time.monotonic()  # it has been drawn
        self._loaded = self._drawn = None
        self._one = None  # a plan of the chosen condition alone
        self._headset = None  # does the page know already whether it is one?
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns)
        self.world = WorldPanels(self.person, lambda w: self._set(world=w), tell)
        columns.add(self._scrolled([self._build_protocol(), self.world.moving, self._build_times()]), 480)
        middle = columns.add(Borders(UP, "rows"), share=1)
        middle.add(self._build_view(), share=3)
        below = QtWidgets.QWidget()  # the one or the other
        lay = QtWidgets.QVBoxLayout(below)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._build_conditions(), 1)
        lay.addWidget(self.world.options, 1)
        middle.add(below, share=4)
        columns.add(self._scrolled([self._build_headset(), self._build_screen(), self._build_sound()]), 420)
        self.groups = [self.show_, self.protocol, self.times, self.order, self.look, self.rest, self.fields, self.lines, self.tone, self.screen, self.in_headset, self.sound, self.add_btn, self.remove_btn]
        self.load()

    def _scrolled(self, panels) -> QtWidgets.QScrollArea:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        for p in panels:
            lay.addWidget(p)
        lay.addStretch(1)
        area = QtWidgets.QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(w)
        return area

    # ------------------------------------------------------------------ parts of the page
    def _fields(self, items, changed, columns: int = 2) -> Fields:
        f = Fields(items, columns)
        f.changed.connect(changed)
        return f

    def _build_protocol(self):
        p = theme.TextPanel("Protocol")
        self.show_ = self._fields([Item("show", "Shown", "choice", options=_options(s_.SHOWN), tip="Trials with pictures and sounds, or the stimuli of the virtual reality of the mice, moved by the participant")],
                                  lambda k, v: self._set(**{k: v}), 1)
        p.body.addWidget(self.show_)
        self.protocol = theme.ShortCombo()
        for name in PROTOCOLS:
            self.protocol.addItem(name, name)
        self.protocol.setToolTip("Replaces the conditions, their order and their times by those of a usual protocol. The screen and the sound stay as they are")
        self.protocol.setAccessibleName("Protocol")
        self.protocol.activated.connect(lambda _: self._set(**with_protocol(self.person.settings, self.protocol.currentData())))
        p.body.addWidget(self.protocol)
        self.start_btn, self.stop_btn = QtWidgets.QPushButton("Start stimuli"), QtWidgets.QPushButton("Stop stimuli")
        self.start_btn.setToolTip("Shows them now. Without a recording nothing is saved")
        self.stop_btn.setToolTip("Grey and silence at once. A recording goes on")
        self.start_btn.clicked.connect(lambda: self._do(self.person.start))
        self.stop_btn.clicked.connect(lambda: self._do(self.person.stop))
        theme.show_icon(self.start_btn, "play")
        theme.show_icon(self.stop_btn, "stop")
        p.body.addLayout(theme.side_by_side((self.start_btn, 1), (self.stop_btn, 1)))
        self.state = theme.Status()
        p.body.addWidget(self.state)
        self.caution = theme.Status()
        p.body.addWidget(self.caution)
        self.rest = self._fields([
            Item("with_recording", "Start with a recording", "tick", tip="Otherwise they start with the button above"),
            Item("ends_recording", "End it after the last trial", "tick", tip="Only a recording that the stimuli have started with"),
            Item("stream", "Markers for other programs", "text", tip="Name of a stream of the Lab Streaming Layer in which pyRIS gives each event to other programs. Empty: none. "
                 "pyRIS writes the events into its own files in any case")], lambda k, v: self._set(**{k: v}))
        p.body.addWidget(self.rest)
        return p

    def _build_times(self):
        p = theme.TextPanel("Order and times")
        self.order = self._fields([
            Item("trials", "Trials", "whole", 1, s_.MOST_TRIALS, tip="In all, of all conditions together"),
            Item("order", "Order", "choice", options=_options(s_.ORDERS), tip="In which order the conditions come"),
            Item("rare", "Share of the rare ones", low=0, high=50, suffix=" %", tip="Of all trials"),
            Item("standards_between", "Standards before a rare one", "whole", 0, 100, tip="At least so many"),
            Item("block", "Break after", "whole", 0, s_.MOST_TRIALS, " trials", tip="0: no breaks"),
            Item("break_s", "Break", high=3600, suffix=" s", tip="How long a break is"),
            Item("seed", "Number of the order", "whole", 0, 10 ** 9, tip="The same number gives the same order and the same times. 0: another one each time. The one that was used is in the files")],
            self._order_changed)
        theme.word_at_lowest(self.order.inputs["seed"], "New each time")
        theme.word_at_lowest(self.order.inputs["block"], "None")
        self.times = self._fields([
            Item("trial_s 0", "Trial from", low=0.02, tip="How long a trial lasts. Between the two values its duration is drawn by lot, so that nobody can expect the next one", **SECONDS),
            Item("trial_s 1", "to", low=0.02, tip="The longest trial", **SECONDS),
            Item("gap_s 0", "Between trials from", tip="Time from the end of a trial to the next one, also drawn by lot", **SECONDS),
            Item("gap_s 1", "to", tip="The longest time between two trials", **SECONDS),
            Item("first_after_s", "Begins after", tip="From the start of the stimuli", **SECONDS),
            Item("between", "Between two trials", "choice", options=_options(s_.BETWEEN), tip="What is seen between them")], self._time_changed)
        self.look = self._fields([
            Item("grey", "Grey", low=0, high=100, suffix=" %", tip="Luminance of the grey, of the brightest that the screen can give. Contrasts are around it"),
            Item("turn_over", "Black and white change with each trial", "tick", tip="Without time between the trials this is a reversing checkerboard"),
            Item("dot", "Fixation dot", "choice", options=tuple((k, k.capitalize()) for k in s_.DOTS), tip="The participant looks at it. Places of the pictures are measured from it"),
            Item("dot_deg", "Its size", low=0.02, high=10, tip="Diameter in degrees of the visual field", **DEG)], self._look_changed)
        for f in (self.order, self.times, self.look):
            p.body.addWidget(f)
        return p

    def _build_view(self):
        p = theme.Panel("What the participant sees")
        self.view_words = theme.label("", wrap=True)
        p.body.addWidget(self.view_words)
        self.picture = Picture()
        p.body.addWidget(self.picture, 1)
        return p

    def _build_conditions(self):
        p = self.conditions_panel = theme.Panel("Conditions")
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, HEAD, ("Contrast", "Size"), read_only=True)
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(110)
        self.table.itemSelectionChanged.connect(self._chosen)
        p.body.addWidget(self.table, 1)
        self.add_btn, self.remove_btn = QtWidgets.QPushButton("Add"), QtWidgets.QPushButton("Remove")
        self.add_btn.setIcon(theme.own_icon("plus"))
        self.add_btn.setToolTip("Another condition, like the chosen one")
        self.remove_btn.setToolTip("Removes the chosen condition")
        self.add_btn.clicked.connect(self._add)
        self.remove_btn.clicked.connect(self._remove)
        p.body.addLayout(theme.side_by_side((self.add_btn, 0), (self.remove_btn, 0), (QtWidgets.QWidget(), 1)))
        self.fields = self._fields([
            Item("name", "Name in the files", "text", tip="Written into the events with each trial"),
            Item("pattern", "Picture", "choice", options=_options(PATTERNS), tip="What is shown"),
            Item("share", "Share", high=1000, decimals=2, tip="How often it comes compared with the others: with the random order, and among the rare ones of an oddball")], self._condition_changed, 4)
        self.lines = self._fields([
            Item("contrast", "Contrast", low=0, high=100, suffix=" %", tip="Between the brightest and the darkest places, around the grey (Michelson)"),
            Item("check_deg", "Side of a check", low=0.02, high=90, tip="In degrees of the visual field. 1° is 60 minutes of arc", **DEG),
            Item("cycles_per_deg", "Cycles per degree", high=60, decimals=3, tip="How fine the grating is"),
            Item("direction_deg", "Moves towards", low=-360, high=360, tip="0: to the right, 90: up. The stripes stand across it", **DEG),
            Item("drift_hz", "Moves by", low=-100, high=100, suffix=" cycles/s", decimals=2, tip="0: it stands still"),
            Item("reversal_hz", "Reversals per second", high=100, decimals=2, tip="Black and white change places so often within a trial. 0: not"),
            Item("shape", "Shape", "choice", options=_options(s_.SHAPES), tip="Outline of the picture"),
            Item("size_deg", "Size", low=0.05, high=180, tip="Diameter, or side of the square, in degrees of the visual field", **DEG),
            Item("inner_deg", "Hole in the middle", high=180, tip="Diameter of a grey hole, for a ring. 0: none", **DEG),
            Item("right_deg", "To the right", low=-90, high=90, tip="Place of its middle, from the fixation dot. Below 0: to the left", **DEG),
            Item("up_deg", "Up", low=-90, high=90, tip="Place of its middle, from the fixation dot. Below 0: down", **DEG)], self._condition_changed, 4)
        self.tone = self._fields([
            Item("tone_hz", "Tone", high=20000, suffix=" Hz", decimals=0, tip="A tone at the start of the trial"),
            Item("tone_ms", "Lasts", low=1, high=60000, suffix=" ms", tip="With its rise and fall"),
            Item("level_db", "Level", low=-20, high=s_.LOUDEST_DB, suffix=" dB SPL", tip="At the ear. Right only after the calibration below Sound")], self._condition_changed, 4)
        theme.word_at_lowest(self.tone.inputs["tone_hz"], "None")
        for f in (self.fields, self.lines, self.tone):
            p.body.addWidget(f)
        return p

    def _build_screen(self):
        p = self.screen_panel = theme.TextPanel("Screen or projector")
        p.body.addWidget(theme.label("Sizes in degrees are right only with these measures. Measure the picture itself, not its frame.", wrap=True))
        cm = {"suffix": " cm", "high": 5000.0}
        self.screen = self._fields([
            Item("distance_cm", "Viewing distance", tip="From the eyes of the participant to the middle of the picture", **cm),
            Item("gamma", "Gamma", low=0.5, high=4, decimals=2, tip="Luminance follows the value to this power. 2.2 is usual, 1 for a projector that is linear by itself. Measure it with a luminance meter"),
            Item("width_cm", "Width of the picture", tip="Measured on the screen", **cm),
            Item("height_cm", "Height of the picture", tip="Measured on the screen", **cm),
            Item("eye_right_cm", "Eyes to the right", low=-1000, high=1000, suffix=" cm", tip="Place straight ahead of the eyes, from the middle of the picture. The fixation dot is there"),
            Item("eye_up_cm", "Eyes above the middle", low=-1000, high=1000, suffix=" cm", tip="Place straight ahead of the eyes, from the middle of the picture. The fixation dot is there"),
            Item("brightest_cd_m2", "White", high=100000, suffix=" cd/m²", tip="As measured. pyRIS only writes it into the files"),
            Item("sensor", "Field for a light sensor", "choice", options=_options(s_.CORNERS), tip="A corner that is white during a trial and black otherwise. A light sensor on it, at an input of the "
                 "amplifier, shows when the picture was really there: the delay of a screen is not known to the computer"),
            Item("sensor_cm", "Its side", low=0.1, high=50, suffix=" cm", tip="Cover it, so that the participant does not see it")], lambda k, v: self._part_changed("screen", k, v))
        for k in ("distance_cm", "width_cm", "height_cm"):
            theme.word_at_lowest(self.screen.inputs[k], "Not entered")
        theme.word_at_lowest(self.screen.inputs["brightest_cd_m2"], "Not measured")
        p.body.addWidget(self.screen)
        return p

    def _build_headset(self):
        p = self.headset_panel = theme.TextPanel("VR headset")
        self.there = theme.Status()
        p.body.addWidget(self.there)
        form = theme.body_layout(p, QtWidgets.QFormLayout)
        self.address, self.code = theme.label("", "numbers"), theme.label("", "numbers")
        for w, name in ((self.address, "Address"), (self.code, "Code")):
            w.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            w.setAccessibleName(name)
            form.addRow(name, w)
        self.cable_btn, self.code_btn = QtWidgets.QPushButton("Connect by USB cable"), QtWidgets.QPushButton("New code")
        self.cable_btn.setToolTip(CABLE_TIP)
        self.code_btn.setToolTip("The present one no longer works, and a headset that is there has to enter the new one")
        self.cable_btn.clicked.connect(lambda: self.person.do("cable"))
        self.code_btn.clicked.connect(lambda: self.person.do("code"))
        p.body.addLayout(theme.side_by_side((self.cable_btn, 1), (self.code_btn, 1)))
        how = theme.Fold("How to")
        for k, words in enumerate(STEPS):
            how.body.addWidget(theme.label(f"{k + 1}. {words}", wrap=True, whole=True))
        how.body.addWidget(theme.label(FIREWALL, wrap=True, whole=True))
        p.body.addWidget(how)
        self.in_headset = self._fields([
            Item("distance_m", "Distance of the picture", high=100, suffix=" m", tip="So far away it seems. A participant sees it most easily at 1 to 2 m"),
            Item("gamma", "Gamma", low=0.5, high=4, decimals=2, tip="Luminance follows the value to this power"),
            Item("fixed", "The picture is held", "choice", options=_options(s_.FIXED), tip="To the head for the usual visual stimuli: they then stay at the same place of the retina while the eyes look at the dot"),
            Item("eyes", "Eyes", "choice", options=_options(s_.EYES), tip="The other eye sees the grey")], lambda k, v: self._part_changed("headset", k, v))
        theme.word_at_lowest(self.in_headset.inputs["distance_m"], "Without end")
        p.body.addWidget(self.in_headset)
        return p

    def _build_sound(self):
        p = self.sound_panel = theme.TextPanel("Sound")
        self.sound = self._fields([
            Item("full_scale_db", "Level at full scale", high=160, suffix=" dB SPL", tip="What a tone at the largest value would have at the ear, with the volume of the computer as it stays. Measure a quiet "
                 "tone with a sound level meter at the ear and add what it was below full scale. Nothing sounds before this is entered"),
            Item("limit_db", "Not louder than", high=s_.LOUDEST_DB, suffix=" dB SPL", tip="Louder sounds are refused. 85 dB for 8 hours a day is the usual limit at work"),
            Item("ramp_ms", "Rise and fall", high=1000, suffix=" ms", tip="Against clicks at the start and the end of a tone"),
            Item("pulse", "Pulse for the amplifier", "choice", options=_options(s_.PULSES), tip="The right channel then goes to an auxiliary input of the amplifier, not to the participant: it shows when the sound was really there"),
            Item("pulse_ms", "Its length", low=1, high=1000, suffix=" ms", tip="Of the pulse")], lambda k, v: self._part_changed("sound", k, v))
        theme.word_at_lowest(self.sound.inputs["full_scale_db"], "Not entered")
        p.body.addWidget(self.sound)
        return p

    # ------------------------------------------------------------------ what the user changes
    def _do(self, what):
        try:
            what()
        except (ValueError, RuntimeError) as error:
            self.tell(error)
        self.update_state()

    def _set(self, **values):
        self.change({"person_stimuli": {**copy.deepcopy(self.person.settings), **values}})
        self.load()

    def _order_changed(self, key, value):
        self._set(**{key: value / 100 if key == "rare" else value})

    def _time_changed(self, key, value):
        name, _, end = key.partition(" ")
        if not end:
            return self._set(**{key: value})
        both = list(self.person.settings[name])
        both[int(end)] = value
        if both[0] > both[1]:
            both[1 - int(end)] = value  # the other end goes along
        self._set(**{name: both})

    def _look_changed(self, key, value):
        self._set(**{key: value / 100 if key == "grey" else value})

    def _part_changed(self, part, key, value):
        if key in ("distance_cm", "width_cm", "height_cm", "full_scale_db") and not value:
            value = None
        self._set(**{part: {**self.person.settings[part], key: value}})

    def _condition_changed(self, key, value):
        rows = copy.deepcopy(self.person.settings["conditions"])
        rows[self.at][key] = value / 100 if key == "contrast" else value
        self._set(conditions=rows)

    def _add(self):
        rows = copy.deepcopy(self.person.settings["conditions"])
        new, names = copy.deepcopy(rows[self.at]), {c["name"] for c in rows}
        new["name"] = next(n for k in range(2, len(rows) + 3) if (n := f"{rows[self.at]['name']} {k}") not in names)
        rows.insert(self.at + 1, new)
        self.at += 1
        self._set(conditions=rows)

    def _remove(self):
        rows = copy.deepcopy(self.person.settings["conditions"])
        del rows[self.at]
        self.at = max(0, self.at - 1)
        self._set(conditions=rows)

    def _chosen(self):
        rows = self.table.selectionModel().selectedRows()
        if rows and rows[0].row() != self.at:
            self.at = rows[0].row()
            self.load()

    # ------------------------------------------------------------------ what is shown
    def load(self) -> None:
        """The settings into the fields."""
        s = self.person.settings
        self._loaded, self._one, self._drawn, self._since = copy.deepcopy(s), None, None, time.monotonic()
        rows = [{**CONDITION, **c} for c in s["conditions"]]
        self.at = min(self.at, len(rows) - 1)
        c, odd = rows[self.at], s["order"] == ODDBALL
        self.protocol.setCurrentIndex(self.protocol.findData(s["protocol"]))
        world = s["show"] == WORLD_
        self.show_.show_values(s)
        for w, there in ((self.protocol, not world), (self.conditions_panel, not world), (self.world.moving, world), (self.world.options, world)):
            w.setVisible(there)
        if world:
            self.world.load()
        self.rest.show_values(s)
        self.rest.inputs["ends_recording"].setText("End it with the virtual reality" if world else "End it after the last trial")
        self.order.show_values({**s, "rare": 100 * s["rare"]})
        self.times.show_values({**s, **{f"{k} {n}": s[k][n] for k in ("trial_s", "gap_s") for n in (0, 1)}})
        self.look.show_values({**s, "grey": 100 * s["grey"]})
        self.screen.show_values({k: 0.0 if v is None else v for k, v in s["screen"].items()})
        self.in_headset.show_values(s["headset"])
        self.sound.show_values({k: 0.0 if v is None else v for k, v in s["sound"].items()})
        for f in (self.fields, self.lines, self.tone):
            f.show_values({**c, "contrast": 100 * c["contrast"]})
        grating, whole = c["pattern"] == GRATING, c["shape"] == s_.FULL
        for f, hidden in (
                (self.order, {"rare": not odd, "standards_between": not odd, "break_s": not s["block"]}),
                (self.times, {}), (self.in_headset, {"fixed": world and w_.follows(s["world"]), "distance_m": world and s["world"]["stimulus"] in w_.EYE}),
                (self.fields, {"share": s["order"] not in (s_.RANDOM, ODDBALL)}),
                (self.lines, {**dict.fromkeys(("cycles_per_deg", "direction_deg", "drift_hz"), not grating), "check_deg": grating,
                              **dict.fromkeys(("size_deg", "inner_deg", "right_deg", "up_deg"), whole)}),
                (self.look, {"dot_deg": s["dot"] == "none"}),
                (self.screen, {"sensor_cm": s["screen"]["sensor"] == "none"}),
                (self.sound, {"pulse": self.person.headset, "pulse_ms": self.person.headset or s["sound"]["pulse"] == "none"}),
                (self.tone, dict.fromkeys(("tone_ms", "level_db"), not c["tone_hz"]))):
            f.show_only(k for k in f.items if not hidden.get(k) and (not world or f not in (self.order, self.times, self.look) or k in ("seed", "first_after_s", "dot", "dot_deg")))
        self.lines.setVisible(c["pattern"] != NOTHING)
        self._fill(rows)
        told = cautions(s)
        self.caution.set("warning" if told else "", " ".join(told))
        self.caution.setVisible(bool(told))
        self.update_state()

    def _fill(self, rows):
        t = self.table
        t.blockSignals(True)
        t.setRowCount(len(rows))
        for r, c in enumerate(rows):
            seen = c["pattern"] != NOTHING
            whole = c["shape"] == s_.FULL
            cells = (c["name"], PATTERNS[c["pattern"]], f"{c['contrast']:.0%}" if seen else "", "whole" if seen and whole else f"{c['size_deg']:g}°" if seen else "",
                     f"{c['right_deg']:g}°, {c['up_deg']:g}°" if seen and not whole else "", f"{c['tone_hz']:g} Hz, {c['level_db']:g} dB" if c["tone_hz"] else "None")
            for k, words in enumerate(cells):
                t.setItem(r, k, QtWidgets.QTableWidgetItem(words))
        t.selectRow(self.at)
        t.blockSignals(False)

    def _say(self) -> tuple[str, str]:
        """The state of the stimuli in words."""
        p = self.person
        if p.ended:
            return "error", f"The program that shows the stimuli has ended: {p.problem}. Restart pyRIS."
        if p.starting:
            return "busy", "Connecting"
        if p.errors:
            return "error", p.device_error
        if p.showing and p.plan and "title" in p.plan:
            late = f". {p.numbers[1]:.0f} pictures came late" if p.numbers[1] else ""
            last = p.shown[-1][2] if p.shown else "waits for its start"
            words = last if last.startswith(p.plan["title"]) else f"{p.plan['title']}: {last}"
            return "warning" if late else "active", f"{words}. {_duration(max(0.0, p.plan['lasts_s'] - p.now()))} to go{late}"
        if p.showing and p.plan:
            done, n = len({k for k, *_ in p.shown}), p.plan["trials"]
            words = f"Trial {done} of {n}"
            if p.shown:
                words += f": {p.shown[-1][2]}"
            late = f". {p.numbers[1]:.0f} pictures came late" if p.numbers[1] else ""
            return "warning" if late else "active", f"{words}. {_duration(max(0.0, p.plan['lasts_s'] - p.now()))} to go{late}"
        if p.problem:
            return "error", p.problem
        try:
            check(p.settings)
            if self.has_screen and not p.headset:
                screen_of(p.settings, self.simulated)
            if p.world and (why := w_.refused(p.settings["world"], p.headset or self.simulated)):
                return "warning", why
            if p.world and self.world.problem:
                return "warning", self.world.problem
            lasts = self.world.lasts() if p.world else self._lasts()
        except ValueError as error:
            return "warning", str(error)
        if p.world:
            return "idle", f"Ready. {w_.WORDS[p.settings['world']['stimulus']]}, about {_duration(lasts)}"
        return "idle", f"Ready. {p.settings['trials']} trials, about {_duration(lasts)}"

    def _lasts(self) -> float:
        s = self.person.settings
        breaks = (s["trials"] - 1) // s["block"] if s["block"] else 0
        return s["first_after_s"] + s["trials"] * (sum(s["trial_s"]) + sum(s["gap_s"])) / 2 + breaks * s["break_s"]

    def update_state(self) -> None:
        p = self.person
        if p.settings != self._loaded:
            self.load()
            return
        self.state.set(*self._say())
        self.start_btn.setEnabled(not (p.showing or p.starting or p.errors or p.ended))
        self.stop_btn.setEnabled(p.showing and not p.ended)
        for w in self.groups:
            w.setEnabled(not p.showing)  # the files have one set of settings for each recording
        self.world.lock(not p.showing)
        self.remove_btn.setEnabled(not p.showing and len(p.settings["conditions"]) > 1)
        if self._headset != p.headset:
            self._headset = p.headset
            self.headset_panel.setVisible(p.headset)
            self.screen_panel.setVisible(self.has_screen and not p.headset)
            self.sound_panel.setVisible(self.has_sound or p.headset)
            self.load()
            return
        if p.headset:
            self.there.set(*p.words)
            self.address.setText("\n".join(p.address["addresses"]) or "This computer is in no network. Use the cable")
            self.code.setText(str(p.address["code"]))
        self._draw()

    def _view(self) -> dict:
        s = self.person.settings
        if self.person.headset:
            d = 100.0
            wide = 2 * d * math.tan(math.radians(SEEN_DEG / 2))
            screen = {**s["screen"], "width_cm": wide, "height_cm": wide * 9 / 16, "distance_cm": d, "eye_right_cm": 0.0, "eye_up_cm": 0.0, "sensor": "none", "gamma": s["headset"]["gamma"]}
        else:
            screen = screen_of(s, True)
        return {**plans.screen_values(screen), **plans.dot_of(s)}

    def _draw(self) -> None:
        """While stimuli run, what is shown just now; otherwise the chosen condition. Only what has changed is drawn."""
        p, s = self.person, self.person.settings
        if p.world:
            self._draw_world()
            return
        try:
            view = self._view()
            if p.showing and p.shown:
                k = p.shown[-1][0]
                names = [c["name"] for c in s["conditions"]]
                on = p.now() < p.plan["ends"][k]
                one, t = self._plan_of(names.index(p.shown[-1][2])), p.now() - p.plan["begins"][k]
                words = "Now, as pyRIS works it out: not a picture from the screen"
                picture = plans.picture_of(one, 0, on, t)
                picture["over"] *= p.plan["over"][k]
            elif p.showing:
                words, picture = "Waits for the first trial", {"grey": float(s["grey"]), "sensor_on": 0.0, **plans.EMPTY}
            else:
                words = f"The chosen condition, {s['conditions'][self.at]['name']}" + (f". {SEEN_DEG:g}° of the view" if p.headset else "")
                one = self._one = self._one or self._plan_of(self.at)
                picture = plans.picture_of(one, 0, True, (time.monotonic() - self._since) % 3000)
        except ValueError:
            return  # the state says what is wrong
        self.view_words.setText(words)
        now = repr((picture, view))
        if now != self._drawn:
            self._drawn = now
            wide, high, _ = view["flat_screen"]
            w = DRAWN[0]
            self.picture.show_picture(plans.look({**view, **picture}, (w, max(16, min(2 * w, round(w * high / wide))))))

    def _draw_world(self) -> None:
        """A process of its own draws it, from the same numbers as the screen or as the headset tells."""
        p = self.person
        if not p.showing:
            self.world.rehearse()
        words = "Now, drawn once more from the same numbers: not a picture from the screen" if p.showing else "The chosen stimulus, as if somebody moved"
        self.view_words.setText(p.replica.problem or words + (f". {SEEN_DEG:g}° of the view" if p.headset else ""))
        pixels = p.replica.picture("person")
        if pixels is not None:
            if not p.headset and (screen := screen_of(p.settings, True)):  # the replica has one shape, the screen has its own
                high = max(16, round(pixels.shape[1] * screen["height_cm"] / screen["width_cm"]))
                pixels = pixels[np.minimum(np.arange(high) * pixels.shape[0] // high, pixels.shape[0] - 1)]
            self._drawn = None
            self.picture.show_picture(np.repeat(pixels[..., None], 3, axis=2))

    def _plan_of(self, k: int) -> plans.Plan:
        s = self.person.settings
        return plans.make({**s, "conditions": [s["conditions"][k]], "trials": 1, "order": LISTED, "trial_s": [3600.0, 3600.0], "gap_s": [0.0, 0.0], "first_after_s": 0.0, "between": STILL, "turn_over": False,
                           "block": 0, "seed": 1})
