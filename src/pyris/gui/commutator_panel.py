"""The motorised commutator that turns with the head (engine/commutator.py): follow or not, and by how much the cable is twisted. For every kind of miniscope."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from . import theme

MANY = 2.0  # turns of the cable from which on it is a warning
STEP = 0.25


class CommutatorPanel(theme.Panel):
    def __init__(self, commutator):
        super().__init__("Commutator")
        self.commutator = commutator
        self.body.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.state, self.twist = theme.Status(short=True), theme.Status(short=True)
        self.body.addWidget(self.state)
        self.body.addWidget(self.twist)
        self.follow_btn = QtWidgets.QPushButton("Follow the head")
        self.follow_btn.setCheckable(True)
        self.follow_btn.setToolTip("Turn the commutator with the animal, so that its cable does not twist. It turns while the images come, in Live and while recording.\n"
                                   "Try first without an animal: turn the miniscope by hand by one full turn to the left. The commutator has to make one full turn\n"
                                   "to the left, too. If it goes the other way, or not as far: Settings, Commutator.")
        self.follow_btn.clicked.connect(self._follow)
        self.left_btn = theme.icon_button("rotate-left", "Turn the commutator by a quarter turn to the left, seen from above", lambda: self._turn(-STEP))
        self.right_btn = theme.icon_button("rotate-right", "Turn the commutator by a quarter turn to the right, seen from above", lambda: self._turn(STEP))
        self.free_btn = QtWidgets.QPushButton("Cable is free now")
        self.free_btn.setToolTip("Press when you have seen that the cable is not twisted: its turns are counted from here")
        self.free_btn.clicked.connect(lambda _=False: self._free())
        self.body.addLayout(theme.side_by_side((self.follow_btn, 1), (self.left_btn, 0), (self.right_btn, 0), (self.free_btn, 0)))
        self.timer = QtCore.QTimer(self, interval=300)
        self.timer.timeout.connect(self.show_state)
        self.timer.start()
        self.show_state()

    def _follow(self, on: bool) -> None:
        self.commutator.follow(on)
        self.show_state()

    def _turn(self, turns: float) -> None:
        self.commutator.by_hand(turns)

    def _free(self) -> None:
        self.commutator.free()
        self.show_state()

    def show_state(self) -> None:
        c = self.commutator
        if c.error:
            self.state.set("error", f"{c.error[:1].upper()}{c.error[1:]}")
        elif not c.ready:
            self.state.set("active", "Connecting", busy=True)
        else:
            self.state.set("active" if c.following else "idle", "Follows the head" if c.following else "Stands still")
        for b in (self.follow_btn, self.left_btn, self.right_btn):
            b.setEnabled(c.ready)
        if self.follow_btn.isChecked() != c.following:  # it ended by itself
            self.follow_btn.setChecked(c.following)
        t = c.twist
        way = "" if abs(t) < 0.05 else " to the right" if t > 0 else " to the left"
        self.twist.set("warning" if abs(t) >= MANY else "idle", f"Cable twisted by {abs(t):.1f} turns{way}")
