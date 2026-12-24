"""The micromanipulator that holds the pipette or the electrodes: where the tip is, how deep, and moving it (engine/manipulator.py).

A panel of its own, for the page of the stimulation: Panel(engine.manipulator, problem), and update_state() again and again.
"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from ..engine.manipulator import NAMES
from . import theme

NOT_TAKEN = "The hand control has the manipulator. Press Take control first"


def number(v: float | None) -> str:
    return "–" if v is None else f"{v:,.1f} µm"


class ManipulatorPanel(theme.Panel):
    """problem(text) is called with what was refused."""

    WIDTH = 300

    def __init__(self, manipulator, problem):
        super().__init__("Micromanipulator")
        self.m, self.problem = manipulator, problem
        self.setMinimumWidth(self.WIDTH)
        self._stop_kind = ""
        m, v, s = self.m, self.body, manipulator.s
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.axes = [a for a in NAMES if a in m.used_axes()]
        self.state = theme.Status()
        v.addWidget(self.state)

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
                              "Never faster than the slow speed that is set at the control box")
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
        self.out.clicked.connect(lambda: self._try(lambda: m.take_out(self.speed.value())))
        v.addLayout(theme.side_by_side(self.go, self.out))

        # ---- always in view
        self.stop = QtWidgets.QPushButton("Stop")
        self.stop.setIcon(icon("stop"))
        self.stop.setToolTip("Stop every axis now")
        self.stop.clicked.connect(lambda: self._try(m.stop))
        self.control = QtWidgets.QPushButton("Take control")
        self.control.clicked.connect(self._change_control)
        v.addLayout(theme.side_by_side(self.stop, self.control))
        v.addStretch(1)
        self.update_state()

    # ------------------------------------------------------------------ what the user does
    def _try(self, do):
        try:
            do()
        except Exception as error:
            self.problem(str(error))
        self.update_state()

    def _step(self, do, axis, sign):
        self._try(lambda: do(axis, sign * self.step.currentData()))

    def _deeper(self, axis, um):
        self.m.step_in(um, axis)

    def _go(self):
        do = self.m.move_in if self.m.surface is None else self.m.go_to_depth
        self._try(lambda: do(self.to.value(), self.speed.value()))

    def _change_axis(self):
        self._try(lambda: self.m.set_axis(self.into.currentData()))
        self.into.setCurrentIndex(self.into.findData(self.m.axis))

    def _change_control(self):
        m = self.m
        self._try(m.leave if m.taken else m.take if m.connected else m.connect)

    # ------------------------------------------------------------------ display
    def update_state(self) -> None:
        m = self.m
        at, depth, busy = m.at, m.depth, m.busy
        for a, w in self.values.items():
            text = number(at.get(a))
            if w.text() != text:
                w.setText(text)
        self.depth.setText(number(depth))
        if not m.connected:
            self.state.set(*(("idle", "Connecting") if m.starting else ("error", f"Not connected: {m.error}")))
        elif busy:
            self.state.set("active", busy)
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
        free = m.taken and not busy
        theme.lock([*self.keys.values(), self.surface, self.go, self.out], "" if m.taken else NOT_TAKEN)
        if m.taken:
            for (axis, _), b in self.keys.items():
                b.setEnabled((free or m.stepping) and (not inside or axis == m.axis))
            self.surface.setEnabled(free and m.deeper(m.axis) is not None)
            self.go.setEnabled(free and m.deeper(m.axis) is not None)
            self.out.setEnabled(free and known)
        self.into.setEnabled(not busy and not inside)
        self.stop.setEnabled(m.taken)
        if (kind := "danger" if busy else "") != self._stop_kind:
            self._stop_kind = kind
            set_kind(self.stop, kind)
        self.control.setText("Leave to the hand" if m.taken else "Take control" if m.connected else "Connect")
        self.control.setToolTip("Stop, and leave it to the hand control: pyRIS moves nothing until you take control again" if m.taken else
                                "Let pyRIS move it. Look at the tip first" if m.connected else "Look for the control box again")
        self.control.setEnabled(not m.starting)
