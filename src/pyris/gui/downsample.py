"""How many points of a signal are drawn: the list "Downsample to" beside the live traces of the ePhys page and those of the data viewer."""

from __future__ import annotations

from PySide6 import QtWidgets

from . import theme

KEEP_PERCENT = (100, 50, 25, 10, 5, 2, 1)  # 1 % is the default
KEY = "signals_keep_percent"  # in display


class Downsample(QtWidgets.QWidget):
    """Unlike the images, of which some are skipped, a signal keeps the lowest and the highest value of each stretch, so that no action potential is
    left out. More points than two for each pixel cannot be seen and are never drawn; fewer than one for two pixels would change the line."""

    def __init__(self, shown: dict, changed=lambda: None):
        """shown: the settings `display`."""
        super().__init__()
        self.shown, self._changed, self._rate = shown, changed, None
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(theme.label("Downsample to"))
        self.box = theme.ShortCombo(8)
        self.box.setAccessibleName("Downsample the signals to")
        self.box.help = ("Share of the samples that is drawn: the lowest and the highest value of each stretch, so that no spike is left out. "
                         "The files and the closed loop have every sample. Slow signals are drawn with all of theirs: there is never less than "
                         "one point for two pixels.")
        for p in KEEP_PERCENT:
            self.box.addItem(f"{p}%", p)
        self.box.setCurrentIndex(max(0, self.box.findData(shown.get(KEY, KEEP_PERCENT[-1]))))
        self.box.activated.connect(self._chosen)
        row.addWidget(self.box)

    def _chosen(self, _i) -> None:
        self.shown[KEY] = self.box.currentData()
        self._changed()

    def name(self, rate: float) -> None:
        """Tell how many points per second that is."""
        if rate != self._rate:
            self._rate = rate
            for i, p in enumerate(KEEP_PERCENT):
                hz = rate * p / 100
                self.box.setItemText(i, f"{p}% ({hz:,.0f} Hz)" if hz >= 10 else f"{p}%")  # of a slow signal more is drawn than that

    def points(self, samples: float, width: int) -> int:
        """For so many samples in a plot of this width."""
        width = max(400, width)
        return int(min(max(samples * self.box.currentData() / 100, width // 2), 2 * width))
