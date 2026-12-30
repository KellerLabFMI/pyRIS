"""The virtual reality of the mice for a participant, on the page Sensory stimuli (person_page.py): what moves it, and the options of each stimulus. Settings: engine/person/world.py."""

from __future__ import annotations

import copy
import math
import time

from PySide6 import QtCore, QtWidgets

from ...engine.person import world as w_
from ...engine.person.plan import dot_of, screen_values
from ...engine.person.settings import screen_of
from ...engine.person.walk import Loop, Someone, Walk, in_headset, on_screen, turned
from ...engine.vr.settings import IN_CONDITION
from .. import tables, theme
from .fields import Fields, Item

S = {"suffix": " s", "decimals": 2, "high": 3600.0}
U = {"suffix": " units", "decimals": 2}
LISTS = ("durations_s", "factors")
ORDERS = (("random", "Random"), ("blocks", "Each once, then again"))
WALLS = {"left": "left", "right": "right", "both": "both", "none": "none"}
WORDS = {"direction_deg": "Moves towards (°)", "spatial_frequency": "Stripes", "temporal_frequency_hz": "Cycles/s", "right_deg": "Right (°)", "up_deg": "Up (°)", "radius": "Radius", "wall": "Wall",
         "near": "From", "far": "To", "low": "Lower", "high": "Upper", "over_height": "Over height"}
IN_TURN = [Item("temporal_frequency_hz", "Moves by", low=-100, high=100, suffix=" cycles/s", decimals=2, tip="How many stripes pass in a second"),
           Item("stimulus_s 0", "Lasts from", low=0.05, tip="The duration is drawn between these two", **S), Item("stimulus_s 1", "to", low=0.05, tip="The longest duration", **S),
           Item("gap_s 0", "Between two from", tip="The time between two is drawn between these two", **S), Item("gap_s 1", "to", tip="The longest time between two", **S),
           Item("blank", "Grey between two", high=255, decimals=0, tip="0: black, 255: the brightest"), Item("standing_between", "Still between two", "tick", tip="The next one is there already and stands still, instead of the grey"),
           Item("order", "Order", "choice", options=ORDERS, tip="In which order the conditions come")]
FORMS = {
    "tunnel": [Item("half_width", "Middle to wall", low=0.01, high=10000, tip="The eye is 4 units above the floor", **U), Item("height", "Height", low=0.01, high=10000, tip="From the floor to the upper edge of the walls", **U),
               Item("period", "Length of a stripe", low=0.01, high=10000, tip="Black and white together", **U)],
    "tunnel_2d": [Item("length", "Length", low=3, high=1000, tip="From the start to the target. The eye is 1 unit above the floor, the walls are 4 units to each side", **U),
                  Item("pause_s", "Pause at the target", tip="Grey. Then the next run begins, in the direction in which the participant looks just then: they can turn round and walk back", **S),
                  Item("training on", "Longer when they are fast", "tick", tip="As for the mice: if targets are reached faster than wanted the tunnel becomes longer, by half at most, up to the next multiple of 4"),
                  Item("training interval_s", "Wanted: one every", low=0.1, tip="Time from one target to the next", **S), Item("training every", "Look after", "whole", 1, 1000, " runs", tip="Their mean time counts"),
                  Item("training longest", "At most", low=3, high=1000, tip="The greatest length", **U),
                  Item("perturbation on", "Turn the view at once", "tick", tip="Once in a run, to the left or right at random"), Item("perturbation degrees", "By", high=180, suffix="°", tip="How far the view is turned"),
                  Item("perturbation from", "From", high=1, decimals=2, tip="Where it can come at the earliest, as a part of the length"), Item("perturbation to", "To", high=1, decimals=2, tip="Where it can come at the latest, as a part of the length"),
                  Item("perturbation probability", "Part of the runs", high=1, decimals=2, tip="1: in every run")],
    "lfm": [Item("near", "Patch from", low=-100, high=1000, tip="Ahead of the participant; below 0: behind them", **U), Item("far", "to", low=-100, high=1000, tip="How far ahead the patch reaches", **U),
            Item("next_after", "Next patch after", high=10000, tip="Way from the beginning of a patch until the next one can come: the wall is whole again behind the participant", **U)],
    "gratings": [Item("spatial_frequency", "Stripes", high=200, decimals=2, tip="Over 270° around the participant when they are upright"), *IN_TURN],
    "patches": [Item("spatial_frequency", "Stripes", high=200, decimals=2, tip="In each unit of a plane 3 units away: 1 unit is 18°"), Item("right_deg", "To the right", low=-180, high=180, suffix="°", tip="Below 0: to the left"),
                Item("up_deg", "Up", low=-90, high=90, suffix="°", tip="Below 0: down"), Item("radius", "Radius", low=0.01, high=100, decimals=2, tip="1 is 18°"), *IN_TURN],
    "wall_patches": [Item("spatial_frequency", "Stripes along it", high=200, decimals=2, tip="Over the length of a patch"), Item("over_height", "Over its height", low=-200, high=200, decimals=2, tip="Not 0: the stripes lean"),
                     Item("near", "From", low=-100, high=1000, tip="Ahead of the participant; below 0: behind them. The walls are 3.5 units to each side", **U), Item("far", "to", low=-100, high=1000, tip="How far ahead it reaches", **U),
                     Item("low", "Lower edge", low=-20, high=20, tip="Above the floor. The eye is at 2", **U), Item("high", "Upper edge", low=-20, high=20, tip="Above the floor. The eye is at 2", **U), *IN_TURN],
    "sparse_noise": [Item("frame_s", "Each picture", low=0.05, tip="Then come other dots", **S), Item("total_s", "In all", low=0.05, high=86400, suffix=" s", decimals=0, tip="Then it ends"),
                     Item("size", "Size of a dot", "whole", 5, 60, tip="256 is the whole wall around the participant (270°), so 10 is about 10.5°"), Item("blank", "Grey", "whole", 0, 255, tip="Between the black and white dots")],
    "stripes": [Item("cm_per_m", "Way for each metre", low=-1000, high=1000, suffix=" cm", tip="How far the stripes go on the screen when the participant goes 1 m. Below 0: backwards"),
                Item("period_cm", "From stripe to stripe", low=0.01, high=1000, suffix=" cm", decimals=2, tip="On the screen, evenly spaced for a ruler and not for the eye")],
    "screen_gratings": [Item("spatial_frequency", "Stripes", high=200, decimals=2, tip="Over the width of the screen when they are upright, evenly spaced for a ruler and not for the eye"),
                        Item("same_over_height", "As many over the height", "tick", tip="Otherwise the stripes have the same distance in all directions"), *IN_TURN]}


def _get(part: dict, key: str):
    for name in key.split(" "):
        part = part[int(name)] if isinstance(part, list) else part[name]
    return part


def _put(part: dict, key: str, value) -> None:
    *way, last = key.split(" ")
    for name in way:
        part = part[name]
    if not isinstance(part, list):
        part[last] = value
        return
    part[int(last)] = value
    if part[0] > part[1]:
        part[1 - int(last)] = value  # the other end goes along


def _numbers(text: str) -> list[float]:
    return [float(x) for x in text.replace(";", ",").split(",") if x.strip()]


class WorldPanels(QtCore.QObject):
    """Two panels: `moving` for what holds for all stimuli, and `options` for the chosen one. set_(world) gives new settings, tell(problem) shows what was refused."""

    def __init__(self, person, set_, tell):
        super().__init__()
        self.person, self.set_, self.tell = person, set_, tell
        self.problem = ""  # why the chosen stimulus cannot be shown
        self._made = None  # (settings, plan, loop, when it began) of what is drawn while nothing is shown
        self._build_moving()
        self._build_options()

    @property
    def world(self) -> dict:
        return self.person.settings["world"]

    def _fields(self, items, changed, columns: int = 2) -> Fields:
        f = Fields(items, columns)
        f.changed.connect(changed)
        return f

    def _build_moving(self):
        p = self.moving = theme.TextPanel("Virtual reality")
        self.kind = self._fields([
            Item("stimulus", "Stimulus", "choice", options=tuple(w_.WORDS.items()), tip="Those of the mice, as they look from human eyes: every wall and stripe has the same angles in the visual field"),
            Item("minutes", "Lasts", low=0.05, high=w_.LONGEST_MIN, suffix=" min", tip="Then it ends")], self._changed)
        p.body.addWidget(self.kind)
        self.by = self._fields([
            Item("by", "What moves it", "choice", options=tuple(w_.MOVED_BY.items()), tip="In a headset the world follows the head of the participant at once: the closed loop. A flat screen does not know where the participant is"),
            Item("gain", "Gain of the visual flow", low=-20, high=20, decimals=2, tip="Flow for the way of the participant. 1: as in a real room, 2: twice as far, below 0: backwards. In a straight tunnel only for the way along it"),
            Item("speed_m_s", "Speed", high=10, suffix=" m/s", decimals=2, tip="By itself; with leaning and the thumbstick the fastest"),
            Item("lean_rest_cm", "Leaning: nothing until", high=50, suffix=" cm", tip="So far the head can be from where it was at the start without any movement of the world"),
            Item("lean_full_cm", "Fastest at", low=1, high=100, suffix=" cm", tip="So far from the start the world moves with the entered speed"),
            Item("room_m", "Free space around the start", low=0.2, high=50, suffix=" m", decimals=2, tip="Clear the room so far to all sides. Farther away the world becomes grey, until the participant comes back. The headset's own boundary stays on"),
            Item("eye_height_m", "Height of the eyes", low=0.3, high=2.5, suffix=" m", decimals=2, tip="Of this participant, as they sit or stand. It makes the world so large that its floor is at their feet"),
            Item("unit_m", "A unit is", high=100, suffix=" m", decimals=3, tip="Lengths are entered in units, as for the mice. A smaller unit makes the world smaller, so that walking moves it faster"),
            Item("look_deg", "The screen shows what is", low=-180, high=180, suffix="° to the right", tip="0: straight ahead. 60 or more shows the wall beside the participant, where a mouse sees most of the flow"),
            Item("background", "Grey without a stimulus", "whole", 0, 255, tip="Where a stimulus has nothing, for example behind the gratings. 0: black, 255: the brightest"),
            Item("panel_width_m", "Width of its screen", low=0.05, high=50, suffix=" m", decimals=2, tip="This stimulus is on a flat screen. In the headset one hangs at the distance entered below VR headset"),
            Item("panel_height_m", "Height of its screen", low=0.05, high=50, suffix=" m", decimals=2, tip="Of the screen that hangs in the headset")], self._changed)
        theme.word_at_lowest(self.by.inputs["unit_m"], "So that the floor fits")
        p.body.addWidget(self.by)
        self.file = QtWidgets.QPushButton("Choose the recorded walk")
        self.file.setToolTip("The file ..._walk.csv beside the raw data of a recording. The participant sees the same flow again, without moving it themselves")
        self.file.clicked.connect(self._choose)
        p.body.addWidget(self.file)
        self.mismatch = self._fields([
            Item("mismatch on", "Mismatches: the flow stops", "tick", tip="Although the participant moves on. In the LFM tunnel its patches come at these times"),
            Item("mismatch durations_s", "Last (s)", "text", tip="One duration, or several with commas between them: one is drawn each time"),
            Item("mismatch mean_interval_s", "One every", low=0.5, tip="Mean time from the end of one to the start of the next", **S), Item("mismatch range_s", "more or less by", tip="The time is drawn so far around the mean", **S),
            Item("mismatch flow_left", "Flow that is left", high=1000, suffix=" %", decimals=0, tip="0: it stops. 50: half as fast. Above 100: faster"),
            Item("mismatch turning", "Turning too", "tick", tip="Then turning the head moves nothing either. Many get dizzy from it"),
            Item("mismatch only_moving", "Only while they move", "tick", tip="One that is due waits until the participant moves"),
            Item("mismatch moving_m_s", "Moving means", low=0.01, high=5, suffix=" m/s", decimals=2, tip="Smoothed over 0.3 s. Walking is about 1 m/s"),
            Item("flow_gain on", "The gain changes", "tick", tip="At random times, for all of the flow"),
            Item("flow_gain factors", "Factors", "text", tip="Times the gain above, with commas between them. In random order, each once before the first comes again"),
            Item("flow_gain mean_interval_s", "One every", low=0.5, tip="Mean time from one change to the next", **S), Item("flow_gain range_s", "more or less by", tip="The time is drawn so far around the mean", **S)], self._changed)
        p.body.addWidget(self.mismatch)

    def _build_options(self):
        p = self.options = theme.Panel("Stimulus")
        self.forms = {}
        for kind, items in FORMS.items():
            self.forms[kind] = f = self._fields(items, lambda key, value: self._option(key, value), 4)
            p.body.addWidget(f)
        self.reward = self._fields([
            Item("reward tone_hz", "Sound at the target", high=20000, suffix=" Hz", decimals=0, tip="In the place of the reward of a mouse"), Item("reward tone_ms", "Lasts", low=10, high=5000, suffix=" ms", tip="With its rise and fall"),
            Item("reward level_db", "Level", low=-20, high=100, suffix=" dB SPL", tip="At the ear. Right only after the calibration below Sound")], self._changed, 4)
        theme.word_at_lowest(self.reward.inputs["reward tone_hz"], "None")
        p.body.addWidget(self.reward)
        self.hint = theme.label("", wrap=True)
        p.body.addWidget(self.hint)
        self.rest = QtWidgets.QWidget()  # in the place of the table where there is none
        p.body.addWidget(self.rest, 1)
        self.table = QtWidgets.QTableWidget()
        self.table.setMinimumHeight(110)
        self.table.setToolTip("Double-click a cell to change it. An empty one has the value above")
        self.table.setAccessibleName("Conditions of the virtual reality")
        self.table.itemChanged.connect(self._cell)
        p.body.addWidget(self.table, 1)
        self.add_btn, self.remove_btn = QtWidgets.QPushButton("Add"), QtWidgets.QPushButton("Remove")
        self.add_btn.setIcon(theme.own_icon("plus"))
        self.add_btn.setToolTip("Another condition, like the chosen one")
        self.remove_btn.setToolTip("Removes the chosen condition")
        self.add_btn.clicked.connect(self._add)
        self.remove_btn.clicked.connect(self._remove)
        p.body.addLayout(theme.side_by_side((self.add_btn, 0), (self.remove_btn, 0), (QtWidgets.QWidget(), 1)))

    # ------------------------------------------------------------------ what the user changes
    def _give(self, w: dict) -> None:
        try:
            self.set_(w)
        except (ValueError, RuntimeError) as error:
            self.tell(error)
            self.load()

    def _changed(self, key: str, value) -> None:
        w = copy.deepcopy(self.world)
        if key.split(" ")[-1] in LISTS:
            try:
                value = _numbers(value)
            except ValueError:
                self.tell("Enter numbers with commas between them.")
                self.load()
                return
        _put(w, key, value / 100 if key == "mismatch flow_left" else value)
        self._give(w)

    def _option(self, key: str, value) -> None:
        w = copy.deepcopy(self.world)
        _put(w[w["stimulus"]], key, value)
        self._give(w)

    def _choose(self) -> None:
        file, _ = QtWidgets.QFileDialog.getOpenFileName(self.options, "Recorded walk", "", "Recorded walk (*_walk.csv)")
        if file:
            self._changed("replay", file)

    def _columns(self) -> tuple:
        kind = self.world["stimulus"]
        return ("wall", "low", "high") if kind == "lfm" else tuple(k for k in IN_CONDITION.get(kind, ()) if k != "volts")

    def _cell(self, item) -> None:
        w, key, text = copy.deepcopy(self.world), self._columns()[item.column()], item.text().strip().replace(",", ".")
        c = w[w["stimulus"]]["conditions"][item.row()]
        try:
            if text:
                c[key] = WALLS[text.lower()] if key == "wall" else float(text)
            elif key in w[w["stimulus"]]:
                c.pop(key, None)
        except KeyError:
            self.tell("The wall is left, right or both. In the LFM tunnel it is left or right, or none: then everything stops.")
        except ValueError:
            self.tell("Enter a number.")
        self._give(w)

    def _row(self) -> int:
        return self.table.currentRow() if self.table.currentRow() >= 0 else self.table.rowCount() - 1

    def _add(self) -> None:
        w, k = copy.deepcopy(self.world), self._row()
        rows = w[w["stimulus"]]["conditions"]
        rows.insert(k + 1, copy.deepcopy(rows[k]))
        self._give(w)
        self.table.setCurrentCell(k + 1, 0)

    def _remove(self) -> None:
        w = copy.deepcopy(self.world)
        del w[w["stimulus"]]["conditions"][self._row()]
        self._give(w)

    # ------------------------------------------------------------------ what is shown
    def load(self) -> None:
        w, headset = self.world, self.person.headset
        kind, moves, by = w["stimulus"], w_.follows(w), w["by"]
        self.kind.show_values(w)
        self.kind.show_only(k for k in self.kind.items if k != "minutes" or kind != "sparse_noise")
        self.by.show_values(w)
        world = kind in w_.EYE
        self.by.show_only(k for k, there in (
            ("by", moves), ("gain", moves and by != w_.REPLAY), ("speed_m_s", moves and by in (w_.LEAN, w_.STICK, w_.STEADY)), ("lean_rest_cm", moves and by == w_.LEAN), ("lean_full_cm", moves and by == w_.LEAN),
            ("room_m", headset or self.simulated), ("eye_height_m", world), ("unit_m", world), ("look_deg", not headset and kind not in w_.ON_DISPLAYS), ("background", kind != "lfm"),
            ("panel_width_m", headset and kind in w_.ON_DISPLAYS), ("panel_height_m", headset and kind in w_.ON_DISPLAYS)) if there)
        self.file.setVisible(moves and by == w_.REPLAY)
        self.file.setText(f"Recorded walk: {w['replay'].replace(chr(92), '/').rsplit('/', 1)[-1]}" if w["replay"] else "Choose the recorded walk")
        values = {f"{part} {k}": ", ".join(f"{x:g}" for x in v) if k in LISTS else v for part in ("mismatch", "flow_gain", "reward") for k, v in w[part].items()}
        self.mismatch.show_values({**values, "mismatch flow_left": 100 * w["mismatch"]["flow_left"]})
        self.mismatch.show_only(k for k in self.mismatch.items if k.endswith(" on") or w[k.split(" ")[0]]["on"] and (k != "mismatch moving_m_s" or w["mismatch"]["only_moving"]))
        self.mismatch.setVisible(moves and by != w_.REPLAY)
        self.reward.show_values(values)
        self.reward.show_only(k for k in self.reward.items if k == "reward tone_hz" or w["reward"]["tone_hz"])
        self.reward.setVisible(kind == "tunnel_2d")
        for name, f in self.forms.items():
            f.setVisible(name == kind)
        f = self.forms[kind]
        f.show_values({k: _get(w[kind], k) for k in f.items})
        f.show_only(k for k in f.items if not (k.startswith("training ") and k != "training on" and not w[kind]["training"]["on"] or k.startswith("perturbation ") and k != "perturbation on" and not w[kind]["perturbation"]["on"]))
        self._fill(kind, w[kind])

    @property
    def simulated(self) -> bool:
        from ...drivers import is_simulated
        return is_simulated(self.person.cfg, "person_screen")

    def _fill(self, kind: str, cfg: dict) -> None:
        columns, t = self._columns(), self.table
        for x in (t, self.add_btn, self.remove_btn):
            x.setVisible(bool(columns))
        self.rest.setVisible(not columns)
        self.hint.setText("Patches of the walls that stand still for the participant while everything else moves with them. They come with Mismatches, on the left; none: everything stops. The eye is 2 units above the floor, the walls are "
                          "4 high." if kind == "lfm" else "")
        self.hint.setVisible(kind == "lfm")
        if not columns:
            return
        at, column = max(0, t.currentRow()), max(0, t.currentColumn())
        t.blockSignals(True)
        tables.set_up(t, tuple(WORDS[k] for k in columns), (), read_only=False)
        t.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        t.setRowCount(len(cfg["conditions"]))
        for r, c in enumerate(cfg["conditions"]):
            for n, k in enumerate(columns):
                t.setItem(r, n, QtWidgets.QTableWidgetItem("" if k not in c else str(c[k]) if k == "wall" else f"{c[k]:g}"))
        t.setCurrentCell(min(at, t.rowCount() - 1), min(column, len(columns) - 1))
        t.blockSignals(False)

    def lock(self, free: bool) -> None:
        for w in (self.kind, self.by, self.file, self.mismatch, self.reward, *self.forms.values(), self.table, self.add_btn):
            w.setEnabled(free)
        self.remove_btn.setEnabled(free and self.table.rowCount() > 1)

    def lasts(self) -> float:
        w = self.world
        return self.person.settings["first_after_s"] + (float(w["sparse_noise"]["total_s"]) if w["stimulus"] == "sparse_noise" else 60 * float(w["minutes"]))

    def rehearse(self) -> None:
        """While nothing is shown to the person: the chosen stimulus for the small picture, as if somebody moved."""
        try:
            self._rehearse()
            self.problem = ""
        except ValueError as error:
            self.problem = str(error)

    def _rehearse(self) -> None:
        s, now = self.person.settings, time.monotonic()
        if self._made is None or self._made[0] != s or now - self._made[3] > 180:
            short = copy.deepcopy(s)
            short["world"]["minutes"], short["world"]["sparse_noise"]["total_s"], short["seed"], short["first_after_s"] = 3.0, max(125.0, s["world"]["sparse_noise"]["frame_s"]), 1, 0.0
            plan = Walk(short)
            self._made = copy.deepcopy(s), plan, Loop(plan.plan), now, Someone(plan.plan)
        _, plan, loop, began, who = self._made
        t = min(now - began, plan.lasts - 0.01)
        picture = loop.step(t, who(t))
        loop.told.clear()
        if self.person.headset:
            angle = loop.heading() if plan.plan["follows"] else math.radians(float(who(t)[2]))
            self.person.replica.values.put(in_headset(plan, {**picture, "turned": turned(angle)}))
        else:
            self.person.replica.values.put({**on_screen(plan, loop, picture, screen_values(screen_of(s, True))), **dot_of(s)})
