"""The VR controllers of several setups on one computer in one window (rigs/<setup>/A, B, ...): an overview to start and stop them
together, and for each setup its own page, which is the whole usual window.

Each controller runs in a process of its own (engine/vrcontrol/process.py), so that none can disturb another one.
"""

from __future__ import annotations

import math

from PySide6 import QtWidgets

from labstyle import SIZE, ProblemStrip, StatusDot, icon, set_kind

from ...engine.vrcontrol.process import VRControlProcess
from .. import theme
from ..units_window import UnitsWindow
from .window import Signals, VRControlWindow

SIGNALS = ("running", "visual_flow", "perturbation")


class _Tile(QtWidgets.QFrame):
    """One setup in the overview: chosen or not, its state in words, what the animal does, its signals."""

    def __init__(self, name: str):
        super().__init__()
        self.name = name
        set_kind(self, "panel")
        self.lay = QtWidgets.QVBoxLayout(self)
        self.lay.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.lay.setSpacing(SIZE["gap"])
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2 * SIZE["gap"])
        self.box = QtWidgets.QCheckBox(f"Setup {name}")
        self.box.setChecked(True)
        self.box.setToolTip("Included when Feedback, Arm playback or Stop is pressed here")
        self.dot = StatusDot("idle", "Starting")
        self.animal = theme.Status()
        row.addWidget(self.box)
        row.addWidget(self.dot)
        row.addStretch(1)
        row.addWidget(self.animal)
        self.lay.addLayout(row)
        self.signals = None
        self.problem = theme.Status(short=True)
        self.lay.addWidget(self.problem)
        row = QtWidgets.QHBoxLayout()  # the footer of the setup's own page in one line
        row.setSpacing(2 * SIZE["gap"])
        self.numbers = {}
        for key in ("Forward", "Perturbations", "Longest delay", "Playback"):
            row.addWidget(theme.label(key))
            self.numbers[key] = theme.label("–", "numbers")
            row.addWidget(self.numbers[key])
        row.addStretch(1)
        self.lay.addLayout(row)

    def show_signals_of(self, engine) -> None:
        """Of the engine that this setup has now."""
        if self.signals is not None:
            self.lay.removeWidget(self.signals)
            self.signals.deleteLater()
        self.signals = Signals(engine, SIGNALS)
        self.lay.insertWidget(1, self.signals, 1)

    def update_from(self, win: VRControlWindow) -> None:
        self.dot.set_status(*win.state_shown())
        self.animal.set(*win.animal_shown())
        for key, w in self.numbers.items():
            w.setText(win.f[key].text())
            w.setToolTip(win.f[key].toolTip())
        text = win.problem_text()
        self.problem.setVisible(bool(text))
        if text and text != self.problem.text():
            self.problem.set("error", text)
        self.signals.draw()


class VRUnitsWindow(UnitsWindow):
    TILE = _Tile

    def new_page(self, name: str, cfg: dict) -> VRControlWindow:
        return VRControlWindow(VRControlProcess(cfg))

    def page_made(self, name: str, win) -> None:
        self.tiles[name].show_signals_of(win.engine)

    def _build_overview(self):
        w = QtWidgets.QWidget()
        gap = SIZE["gap"]
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(gap, gap, gap, gap)
        lay.setSpacing(gap)
        self.problems = ProblemStrip()
        lay.addWidget(self.problems)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(gap)
        self.rec_btn = QtWidgets.QPushButton("Feedback")
        set_kind(self.rec_btn, "primary")
        self.rec_btn.setIcon(icon("arrow-clockwise", "on_accent"))
        self.rec_btn.setToolTip("In every ticked setup that is idle, what its animal runs moves its virtual reality.\nEach has its own settings, "
                                "on its page. Nothing is saved here.")
        self.live_btn = QtWidgets.QPushButton("Arm playback")
        self.live_btn.setIcon(icon("play"))
        self.live_btn.setToolTip("Get the recording that is chosen on the page of each ticked setup ready. Each waits for its own trigger")
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.stop_btn.setIcon(icon("stop"))
        self.stop_btn.setToolTip("The outputs of every ticked setup go to 0 V")
        for b, do in ((self.rec_btn, self._record), (self.live_btn, self._live), (self.stop_btn, self._stop)):
            b.clicked.connect(do)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(gap)
        columns = math.ceil(math.sqrt(len(self.tiles)))
        for i, tile in enumerate(self.tiles.values()):
            grid.addWidget(tile, i // columns, i % columns)
        lay.addLayout(grid, 1)
        return w

    def _tab_changed(self, i: int) -> None:
        self.pages.setCurrentIndex(i)

    def _regions_done(self, live_again: bool = True) -> None:
        """There are no images."""

    # ------------------------------------------------------------------ together: what each page does by itself
    def _press(self, button: str) -> None:
        """The button of each ticked page that can be pressed there. What one of them refuses is said on its tile."""
        for w in self.chosen().values():
            getattr(w, button).click()  # does nothing while it is grey

    def _record(self) -> None:
        for w in self.chosen().values():
            if w.engine.state == "idle":  # a playback that runs is not ended by this
                w.rec_btn.click()

    def _live(self) -> None:
        self._press("live_btn")

    def _stop(self) -> None:
        self._press("stop_btn")

    # ------------------------------------------------------------------ timer, end
    def _tick(self) -> None:
        if self.pages.currentIndex() == 0:
            for name, w in self.wins.items():
                self.tiles[name].update_from(w)
        self._show_states()
        wins = self.chosen().values()
        self.rec_btn.setEnabled(any(w.rec_btn.isEnabled() and w.engine.state == "idle" for w in wins))
        self.live_btn.setEnabled(any(w.live_btn.isEnabled() for w in wins))
        self.stop_btn.setEnabled(any(w.stop_btn.isEnabled() for w in wins))

    def ask_before_closing(self):
        running = [n for n, w in self.wins.items() if w.engine.mode]
        return ("VR controller", f"Setup {', '.join(running)}: running. Stop and quit? The virtual reality then stands still.") if running else None
