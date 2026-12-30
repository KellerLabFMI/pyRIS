"""Settings, Computers: which setups belong to this one, and on which computer the device of each is (engine/streams.py)."""

from __future__ import annotations

from PySide6 import QtWidgets

from labstyle import SIZE

from ..engine import streams
from ..engine.config import save_overrides
from ..engine.stim.places import AUX, IMAGING, Places
from . import theme

# as a section of the Settings page. It has no fields: a choice counts at once
SECTION = ("Computers", (), "A page whose device is on the other computer is locked in the list of pages. A new choice counts when pyRIS is started again. If "
           "the lab's private settings name the computers of a setup, these names decide.", [])


class ComputersPart(QtWidgets.QWidget):
    def __init__(self, cfg: dict, here: str):
        """here: imaging | aux, the computer that this program is for."""
        super().__init__()
        self.cfg, self.boxes = cfg, {}
        there = Places(cfg, here)
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(2 * SIZE["gap"])
        grid.setVerticalSpacing(SIZE["gap"])
        grid.setColumnStretch(1, 1)
        self.streams = [s for s in streams.STREAMS if s in cfg]  # the auxiliary recorder does not say which images belong to it
        row = 0
        for stream in self.streams:
            grid.addWidget(theme.label(f"Setups for {streams.STREAMS[stream].words}"), row, 0, 1, 3)
            row += 1
            for name in streams.offered(stream, cfg):
                box = self.boxes[stream, name] = QtWidgets.QComboBox()
                box.setToolTip("The computer that records this setup. Its page is then locked on the other one")
                box.setAccessibleName(f"Computer of {name}")
                box.addItem("Not used with this setup", None)
                for place in (IMAGING, AUX):
                    box.addItem(there.computer(place) + (" (this one)" if place == here else ""), place)
                box.activated.connect(lambda _=0, s=stream: self._chosen(s))
                grid.addWidget(QtWidgets.QLabel(name), row, 0)
                grid.addWidget(theme.label(streams.title(stream, name)), row, 1)
                grid.addWidget(box, row, 2)
                row += 1
        self.note = theme.Status()
        grid.addWidget(self.note, row, 0, 1, 3)
        self.load()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self.load()  # the page Electrophysiology has the same choice

    def load(self) -> None:
        for (stream, name), box in self.boxes.items():
            box.setCurrentIndex(max(0, box.findData(streams.named(self.cfg, stream).get(name))))

    def _chosen(self, stream: str) -> None:
        old = dict(self.cfg.get(stream) or {})
        new = {name: box.currentData() for (s, name), box in self.boxes.items() if s == stream and box.currentData() is not None}
        self.cfg[stream] = {**{k: None for k in old if k not in new}, **new}  # None: also if the settings of the setup have it
        try:
            save_overrides(self.cfg, {stream: dict(self.cfg[stream])})
        except (OSError, ValueError) as error:
            self.cfg[stream] = old
            self.load()
            self.note.set("error", f"It could not be saved: {error}")
            return
        self.note.set("ok", "Saved. It counts when pyRIS is started again.")
