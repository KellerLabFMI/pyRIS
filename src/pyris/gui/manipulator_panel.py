"""The micromanipulator that holds the pipette or the electrodes: where the tip is, how deep, and moving it (engine/manipulator.py).

A panel of its own, for the page of the stimulation: Panel(engine.manipulator, problem), and update_state() again and again.
"""

from __future__ import annotations

import threading
import time

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ..engine.follows import SHORT
from ..engine.manipulator import NAMES, NotDone
from . import theme

NOT_TAKEN = "The hand control has the manipulator. Press Take control first"


def number(v: float | None) -> str:
    return "–" if v is None else f"{v:,.1f} µm"


class ManipulatorPanel(theme.Panel):
    """problem(text) is called with what was refused. What the buttons ask for is done in a thread, one after the other: the control box may take
    seconds to answer, and the window has other things to stop meanwhile."""

    WIDTH = 300
    PATIENCE_S = 0.5  # an order that takes longer is seen

    def __init__(self, manipulator, problem):
        super().__init__("Micromanipulator")
        self.m, self.problem = manipulator, problem
        self.setMinimumWidth(self.WIDTH)
        self._orders: list = []  # (function, is it one step), the first one is being done
        self._refused: list[str] = []
        self._since, self._lock = 0.0, threading.Lock()
        m, v, s = self.m, self.body, manipulator.s
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.axes = [a for a in NAMES if a in m.used_axes()]
        self.state = theme.Status()
        self.unseen = theme.ElidedLabel()
        self.unseen.hide()
        v.addWidget(self.state)
        v.addWidget(self.unseen)

        # ---- where it is
        self.values = {a: theme.label("–", "numbers") for a in self.axes}
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(SIZE["gap"])
        for n, (a, w) in enumerate(self.values.items()):
            grid.addWidget(theme.form_field(NAMES[a], w), n // 2, n % 2)
        for c in range(2):
            grid.setColumnStretch(c, 1)
        v.addLayout(grid)
        self.depth = theme.label("–", "numbers")
        self.surface = QtWidgets.QPushButton("Surface is here")
        self.surface.setIcon(theme.own_icon("set-here"))
        self.surface.setToolTip("Press when the tip touches the brain: depths are counted from here. Below it nothing moves sideways. "
                                "It is forgotten when the tip is out, because the next pipette has another length")
        self.surface.clicked.connect(lambda: self._try(m.set_surface))
        field = theme.form_field("Depth in the brain", self.depth)
        v.addLayout(theme.side_by_side((field, 1), (self.surface, 0)))

        # ---- one step
        self.into = QtWidgets.QComboBox()
        for a in ("approach", "z"):
            if a in self.axes:
                self.into.addItem(NAMES[a], a)
        self.into.setCurrentIndex(self.into.findData(m.axis))
        self.into.setToolTip("Which axis brings the tip into the brain: along the pipette, or straight down")
        self.into.activated.connect(lambda _: self._change_axis())
        self.step = QtWidgets.QComboBox()
        self.step.setToolTip("How far one press of an arrow moves the electrode")
        for um in s["steps_um"]:
            self.step.addItem(f"{um:g} µm", float(um))
        self.step.setCurrentIndex(max(0, self.step.findData(float(s["step_um"]))))
        self.step.setAccessibleName("Step")
        v.addLayout(theme.side_by_side(theme.form_field("Goes in with", self.into), theme.form_field("Step", self.step)))
        keys = QtWidgets.QGridLayout()
        keys.setHorizontalSpacing(4)
        keys.setVerticalSpacing(4)
        self.keys = {}  # (axis, sign): button
        for name, axis, sign, r, c in (("arrow-up", "y", 1, 1, 1), ("arrow-left", "x", -1, 2, 0), ("arrow-down", "y", -1, 2, 1),
                                       ("arrow-right", "x", 1, 2, 2), ("arrow-up", "z", -1, 1, 4), ("arrow-down", "z", 1, 2, 4),
                                       ("arrow-up", "approach", -1, 1, 6), ("arrow-down", "approach", 1, 2, 6)):
            if axis not in self.axes:
                continue
            if axis in ("x", "y"):
                words, do = f"{axis}, count {'up' if sign > 0 else 'down'}", m.step
            elif m.deeper(axis) is None:
                words, do = f"{NAMES[axis]}, count {'up' if sign > 0 else 'down'}. Which way is deeper is not entered in the settings", m.step
            else:
                words, do = f"{NAMES[axis]}, {'deeper' if sign > 0 else 'back'}", self._deeper
            b = self.keys[axis, sign] = theme.icon_button(name, f"{words}. One step", lambda a=axis, k=sign, do=do: self._step(do, a, k))
            keys.addWidget(b, r, c, QtCore.Qt.AlignmentFlag.AlignHCenter)
        for words, c, span, there in (("x, y", 0, 3, {"x", "y"}), ("z", 4, 1, {"z"}), ("Approach", 6, 1, {"approach"})):
            if there & set(self.axes):
                keys.addWidget(theme.label(words), 0, c, 1, span, QtCore.Qt.AlignmentFlag.AlignHCenter)
        for c in (3, 5):
            keys.setColumnMinimumWidth(c, SIZE["gap"])
            keys.setColumnStretch(c, 1)
        v.addLayout(keys)

        # ---- a longer way
        self.to = QtWidgets.QDoubleSpinBox()
        self.to.setToolTip("How far, or to which depth, the button beside it moves the electrode")
        self.to.setDecimals(0)
        self.to.setRange(0, max(float(s["deepest_um"]), float(s["longest_um"])))
        self.to.setValue(100)
        self.to.setSuffix(" µm")
        self.speed = QtWidgets.QDoubleSpinBox()
        self.speed.setDecimals(0)
        self.speed.setRange(1, float(s["fastest_um_s"]))
        self.speed.setValue(float(s["speed_um_s"]))
        self.speed.setSuffix(" µm/s")
        self.speed.setAccessibleName("Speed")
        self.speed.setToolTip(f"At most {float(s['fastest_in_um_s']):g} µm/s inwards and {float(s['fastest_um_s']):g} µm/s back. "
                              "A Luigs & Neumann never goes faster than the slow speed that is set at its control box")
        self.to_field, self.to_words = QtWidgets.QWidget(), theme.label("Go in by")
        cell = QtWidgets.QVBoxLayout(self.to_field)
        cell.setContentsMargins(0, 0, 0, 0)
        cell.setSpacing(4)
        cell.addWidget(self.to_words)
        cell.addWidget(self.to)
        v.addLayout(theme.side_by_side(self.to_field, theme.form_field("Speed", self.speed)))
        self.go = QtWidgets.QPushButton("Go in")
        self.go.clicked.connect(self._go)
        self.out = QtWidgets.QPushButton("Take out")
        self.out.setToolTip(f"Back along the same way until the tip is {float(s['out_um']):g} µm above the brain, at the speed above")
        self.out.clicked.connect(lambda: self._way(m.take_out))
        v.addLayout(theme.side_by_side(self.go, self.out))

        # ---- always in view
        self.stop = theme.stop_motion_button("Stop", "Stop every axis now")
        self.stop.clicked.connect(self._stop)
        self.control = QtWidgets.QPushButton("Take control")
        self.control.clicked.connect(self._change_control)
        v.addLayout(theme.side_by_side(self.stop, self.control))
        v.addStretch(1)
        self.update_state()

    # ------------------------------------------------------------------ what the user does
    @property
    def waiting(self) -> bool:
        """Something that was pressed is not answered yet."""
        return bool(self._orders)

    def _try(self, do, step: bool = False):
        with self._lock:
            self._orders.append((do, step))
            if len(self._orders) == 1:
                self._since = time.monotonic()
                threading.Thread(target=self._work, name="manipulator", daemon=True).start()
        self.update_state()

    def _work(self):
        while True:
            try:
                self._orders[0][0]()
            except NotDone:
                pass
            except Exception as error:
                self._refused.append(str(error))
            with self._lock:
                self._orders.pop(0)
                self._since = time.monotonic()
                if not self._orders:
                    return

    def _stop(self):
        self.m.halt()  # now: it does not wait for its turn. Then whether it stands still
        self._try(self.m.stop)

    def _step(self, do, axis, sign):
        um = sign * self.step.currentData()
        self._try(lambda: do(axis, um), step=True)

    def _deeper(self, axis, um):
        self.m.step_in(um, axis)

    def _go(self):
        do, um, speed = self.m.move_in if self.m.surface is None else self.m.go_to_depth, self.to.value(), self.speed.value()
        self._try(lambda: do(um, speed))

    def _way(self, do):
        speed = self.speed.value()
        self._try(lambda: do(speed))

    def _change_axis(self):
        axis = self.into.currentData()
        self._try(lambda: self.m.set_axis(axis))

    def _change_control(self):
        m = self.m
        if m.taken:
            m.halt()
        self._try(m.leave if m.taken else m.take if m.connected else m.connect)

    # ------------------------------------------------------------------ display
    def update_state(self) -> None:
        m = self.m
        waits, steps = self.waiting, all(step for _, step in tuple(self._orders))
        while self._refused:
            self.problem(self._refused.pop(0))
        self.unseen.setVisible(bool(m.unseen))
        self.unseen.setText(SHORT if m.unseen else "", detail=m.unseen)
        at, depth, (busy, stepping) = m.at, m.depth, m.doing
        for a, w in self.values.items():
            text = number(at.get(a))
            if w.text() != text:
                w.setText(text)
        self.depth.setText(number(depth))
        if not m.connected:
            self.state.set(*(("busy", "Connecting") if m.starting else ("error", f"Not connected: {m.error}")))
        elif waits and time.monotonic() - self._since > self.PATIENCE_S:
            self.state.set("busy", "Waiting for the control box")
        elif busy:
            self.state.set("busy", busy)
        elif m.ended and m.ended != "Stopped.":
            self.state.set("error", m.ended)
        elif m.taken:
            self.state.set("ok", "Moved by pyRIS" + (". Stopped" if m.ended else ""))
        else:
            self.state.set("idle", "Moved by the hand control")
        inside = depth is not None and depth > 1
        known = m.surface is not None
        self.to_words.setText("Go to a depth of" if known else "Go in by")
        self.go.setText("Go to depth" if known else "Go in")
        self.go.setToolTip("To this depth below the surface of the brain, deeper or back" if known else
                           "So far inwards from here. For the way down to the brain, with the finger on Stop")
        free = m.taken and not busy and not waits
        theme.lock([*self.keys.values(), self.surface, self.go, self.out], "" if m.taken else NOT_TAKEN)
        if m.taken:
            for (axis, _), b in self.keys.items():
                b.setEnabled((free or steps and (stepping or not busy)) and (not inside or axis == m.axis))
            self.surface.setEnabled(free and m.deeper(m.axis) is not None)
            self.go.setEnabled(free and m.deeper(m.axis) is not None)
            self.out.setEnabled(free and known)
        self.into.setEnabled(not busy and not inside and not waits)
        if not waits and self.into.currentData() != m.axis:  # it was refused
            self.into.setCurrentIndex(self.into.findData(m.axis))
        self.stop.setEnabled(m.may_move or waits)
        self.control.setText("Leave to the hand" if m.taken else "Take control" if m.connected else "Connect")
        self.control.setToolTip("Stop, and leave it to the hand control: pyRIS moves nothing until you take control again" if m.taken else
                                "Let pyRIS move it. Look at the tip first" if m.connected else "Look for the control box again")
        self.control.setEnabled(not m.starting and (not waits or steps))
