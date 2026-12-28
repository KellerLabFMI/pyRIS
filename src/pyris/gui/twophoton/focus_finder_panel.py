"""Find focus: looks for the best depth around the present one, with the piezo or the fine z motor (engine: focusfinder.py). Experimental."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.twophoton.devices import LOCKED
from ...engine.twophoton.focusfinder import DETAIL, REFERENCE, SIGNAL, STAGE
from .. import theme
from .piezo_panel import spin

KINDS = ((DETAIL, "Sharpest detail", "The depth with the most fine structure, for a new place. Also for one photon without a pinhole"),
         (SIGNAL, "Strongest signal", "The brightest depth. Not for one photon without a pinhole: there the brightness hardly changes with the depth"),
         (REFERENCE, "Like the saved image", "The depth that is most like the image of the location chosen in Saved locations"))


class FocusFinderPanel(theme.Panel):
    changed = QtCore.Signal()  # the piezo is to stand somewhere else

    def __init__(self, engine, problem):
        super().__init__("Find focus (experimental)")
        self.engine, self.job, self.problem = engine, engine.focus_finder, problem
        self.by_stage = engine.cfg["focus_finder"]["moves"] == STAGE
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.kind = theme.ShortCombo()
        for key, words, tip in KINDS:
            self.kind.addItem(words, key)
            self.kind.setItemData(self.kind.count() - 1, tip, QtCore.Qt.ItemDataRole.ToolTipRole)
        self.kind.help = "What the best depth is. " + ". ".join(f"{words}: {tip[0].lower()}{tip[1:]}" for _, words, tip in KINDS)
        um = self.job.unit() == "µm"
        self.key = "range_um" if um else "range_v"
        most, mover = self.job.most(), "The fine z motor of the stage" if self.by_stage else "The piezo"
        self.range = spin(1 if um else 0.05, most, min(most, float(engine.cfg["focus_finder"][self.key])), f" {self.job.unit()}", 5 if um else 0.1, 0 if um else 2,
                          f"How far above and below the present depth to look, at most {most:g} {self.job.unit()}. {mover} does it"
                          + ("" if um else ". In volts, because it is not entered how many µm the piezo moves for 1 V"))
        self.range.setPrefix("± ")
        self.range.valueChanged.connect(lambda value: engine.cfg["focus_finder"].update({self.key: float(value)}))
        v.addLayout(theme.side_by_side((theme.form_field("Look for", self.kind), 3), (theme.form_field("Range", self.range), 2)))
        self.find = QtWidgets.QPushButton("Find focus")
        self.find.setToolTip(f"{mover} goes through the depths while the laser scans, and stays at the best one. The laser power stays as it is")
        self.find.clicked.connect(self._find)
        self.back = QtWidgets.QPushButton("Back")
        self.back.setToolTip("To the depth from before the search")
        self.back.clicked.connect(self._back)
        self.stop = theme.stop_motion_button("Stop search", "Ends the search. The stage stands still at once" if self.by_stage else
                                             "Ends the search. The piezo goes back to where it was, and live view goes on")
        self.stop.clicked.connect(self.job.cancel)
        v.addLayout(theme.side_by_side((self.find, 1), (self.back, 1), (self.stop, 1)))
        self.status = theme.Status()
        v.addWidget(self.status)
        self.update_state()

    def _find(self):
        self._try(self.job.find, self.kind.currentData(), self.range.value())

    def _back(self):
        self._try(self.job.back)
        self.changed.emit()

    def _try(self, do, *args):
        try:
            do(*args)
        except Exception as error:
            self.problem(str(error))
        self.update_state()

    def update_state(self):
        e, job = self.engine, self.job
        free = e.state in ("idle", "live") and not e.busy_with
        r = job.result
        for w in (self.find, self.kind, self.range):
            w.setEnabled(free)
        self.back.setEnabled(free and r is not None and r.best is not None)
        self.stop.setEnabled(bool(job.busy))
        if self.by_stage:
            theme.lock([self.find, self.back], LOCKED if e.stage_locked else "")
        if job.busy:
            self.status.set("busy", job.busy)
        elif job.error:
            self.status.set("warning" if job.error == "Stopped." else "error", job.error)
        elif r is None:
            self.status.set("idle", self._room())
        elif r.best is None:
            self.status.set("warning", f"Back to where it was. {r.words}")
        else:
            beside = r.left_px and max(abs(p) for p in r.left_px) >= 5
            self.status.set("ok", f"Moved by {r.in_words(r.moved)}" + (f". The image is {abs(r.left_px[0]):.0f} x {abs(r.left_px[1]):.0f} pixels beside the saved one"
                                                                      if beside else ""))

    def _room(self) -> str:
        """The piezo cannot look on both sides when it stands at the end of its way."""
        if self.by_stage:
            return "Not searched yet"
        lo, hi = self.job.window(self.range.value())
        home = float(self.engine.cfg["acquisition"]["piezo_offset_v"])
        way = f"Looks from {lo:.2f} to {hi:.2f} V"
        return way if min(home - lo, hi - home) > 0.01 else f"{way}: one side only. For both, move the offset of the piezo away from its end"
