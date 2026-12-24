"""The virtual reality of several setups on one computer in one window (rigs/<setup>/A, B, ...), see together_window.py.

Each is drawn in a process of its own (engine/vr/display.py), so that none can delay the pictures of another one. Their inputs may be on one board:
engine/vr/inputs.py reads it for all. Gratings and patches are the same in all of them at the same time, unless "Own gratings for each setup" is
ticked: they then have the same settings on all pages, and the processes get the same start of the sequence.
"""

from __future__ import annotations

import copy
import random
import time

from PySide6 import QtWidgets

from ...engine.vr.engine import VREngine
from ...engine.vr.inputs import Inputs
from ...engine.vr.settings import IN_CONDITION
from ..together_window import Tile, TogetherWindow
from .window import Picture, VRWindow


class _Tile(Tile):
    NUMBERS = ("Pictures", "Late", "Longest delay", "Shown")

    def make_view(self, engine):
        return Picture(engine)


class VRSceneUnitsWindow(TogetherWindow):
    TILE = _Tile
    BUTTONS = (("rec_btn", "Show", "play", "In every ticked setup that shows nothing: the stimulus that is chosen on its page"),
               ("stop_btn", "Stop", "stop", "Grey screens and marker outputs at 0 V in every ticked setup"))
    CLOSING = ("Virtual reality", "The screens then turn black.")

    def __init__(self, *args, **kwargs):
        self.inputs = Inputs()
        self._same: dict = {}  # kind: settings of the gratings or patches that all pages have
        self._running: dict = {}  # kind: (settings, seed, start) of the sequence that was started last
        self._part: dict = {}  # setup: the sequence that it takes part in
        super().__init__(*args, **kwargs)

    def build_options(self, row) -> None:
        self.own = QtWidgets.QCheckBox("Own gratings for each setup")
        self.own.setToolTip("Off: gratings and patches have the same settings in all setups, and all show the same one at the same time.\n"
                            "On: each setup has its own settings and its own order. Used with the next Show.\n"
                            "Switched off again, all get the settings of the first setup.")
        self.own.toggled.connect(self._own_changed)
        row.addWidget(self.own)

    def new_page(self, name: str, cfg: dict) -> VRWindow:
        engine = VREngine(cfg, self.inputs.add(cfg))
        engine.common = lambda kind: self._sequence(name, kind)
        return VRWindow(engine)

    def page_made(self, name: str, win) -> None:
        super().page_made(name, win)
        if len(self.wins) == 1 and not self._same:  # the first one, when the window opens
            self.own.setChecked(bool(win.cfg["own_gratings"]))
        win.cfg["own_gratings"] = self.own.isChecked()
        if self._same:
            for kind, settings in self._same.items():
                if win.cfg[kind] != settings:
                    win.take_gratings(kind, settings)
        else:
            self._same_settings()

    # ------------------------------------------------------------------ the same gratings in all
    def _own_changed(self, on: bool) -> None:
        for w in self.wins.values():
            w.cfg["own_gratings"] = on
        self._same = {}
        self._same_settings()

    def _same_settings(self) -> None:
        """What was changed on one page is changed on all."""
        if self.own.isChecked():
            return
        for kind in IN_CONDITION:
            changed = [w for w in self.wins.values() if w.cfg[kind] != self._same.get(kind)]
            if changed:
                self._same[kind] = copy.deepcopy(changed[0].cfg[kind])
                for w in self.wins.values():
                    if w.cfg[kind] != self._same[kind]:
                        w.take_gratings(kind, self._same[kind])

    def _sequence(self, name: str, kind: str) -> tuple | None:
        """(seed, start) for a setup that is about to show: that of the others if they show this already."""
        if self.own.isChecked():
            self._part.pop(name, None)
            return None
        self._same_settings()
        mine = self.wins[name].cfg[kind]
        others = [n for n, w in self.wins.items() if n != name and w.engine.showing == kind and self._part.get(n) == self._running.get(kind)
                  and n in self._part]
        if not others:
            self._running[kind] = copy.deepcopy(mine), random.getrandbits(32), time.perf_counter()
        elif self._running[kind][0] != mine:
            raise RuntimeError(f"Setup {', '.join(others)}: showing with the settings from before the change. Stop all of them and press Show, or tick "
                               "Own gratings for each setup.")
        self._part[name] = self._running[kind]
        return self._running[kind][1:]

    def _tick(self) -> None:
        self._same_settings()
        super()._tick()

    def end_as_page(self) -> None:
        super().end_as_page()
        self.inputs.close()

    def closeEvent(self, ev) -> None:
        super().closeEvent(ev)
        if self._closed_all:
            self.inputs.close()
