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
        self.by_stage = self.job.moves() == STAGE
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.kind = theme.ShortCombo()
        for key, words, tip in KINDS:
            self.kind.addItem(words, key)
            self.kind.setItemData(self.kind.count() - 1, tip, QtCore.Qt.ItemDataRole.ToolTipRole)
        self.kind.help = "What the best depth is. " + ". ".join(f"{words}: {tip[0].lower()}{tip[1:]}" for _, words, tip in KINDS)
        most, mover = self.job.most(), "The fine z motor of the stage" if self.by_stage else "The piezo"
        self.range = spin(1, most, min(most, float(engine.cfg["focus_finder"]["range_um"])), " µm", 5, 0,
                          f"How far above and below the present depth to look, at most {most:g} µm. {mover} does it")
        self.range.setPrefix("± ")
        self.range.valueChanged.connect(lambda value: engine.cfg["focus_finder"].update(range_um=float(value)))
        v.addLayout(theme.side_by_side((theme.form_field("Look for", self.kind), 3), (theme.form_field("Range", self.range), 2)))
        self.clear = spin(0, 5000, 0, " µm", 50, 0,
                          "Look at the objective in live view and enter how much free space there is below it at least, down to the glass or the sample. pyRIS cannot see "
                          "that. The search never uses more, and counts what it has used. It has to be entered again at another place, for another subject and after a start")
        theme.word_at_lowest(self.clear, "Look and enter")
        self.clear.valueChanged.connect(self._set_clear)
        if self.job.touches():
            v.addWidget(theme.form_field("Free space below the objective", self.clear))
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

    def _set_clear(self, um):
        self._try(self.job.set_clear, um)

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
        left = job.clear_um()
        for w in (self.kind, self.range):
            w.setEnabled(free)
        self.find.setEnabled(free and (left is not None or not job.touches()))
        self.clear.setEnabled(free and e.state == "live")
        if not self.clear.hasFocus() or left is None:
            self.clear.blockSignals(True)
            self.clear.setValue(max(0, int(left)) if left is not None else 0)
            self.clear.blockSignals(False)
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
            self.status.set("ok", f"Now {r.in_words()} than before" + (f". The image is {abs(r.left_px[0]):.0f} x {abs(r.left_px[1]):.0f} pixels beside the saved one"
                                                                      if beside else ""))

    def _room(self) -> str:
        """The piezo cannot look on both sides when it stands at the end of its way."""
        if self.job.touches() and self.job.clear_um() is None:
            return "Look at the objective and enter the free space below it" if self.engine.state == "live" else "Start live view first"
        if self.by_stage:
            return "Not searched yet"
        if not self.job.um_per_v():
            return "Enter first how far, and in which direction, the piezo moves (Program settings, Scanner)"
        lo, hi = self.job.window(self.range.value())
        home = float(self.engine.cfg["acquisition"]["piezo_offset_v"])
        way = f"Looks from {lo:.2f} to {hi:.2f} V"
        return way if min(home - lo, hi - home) > 0.01 else f"{way}: one side only. For both, move the offset of the piezo away from its end"
