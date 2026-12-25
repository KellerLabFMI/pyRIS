"""Pause of the live view: it stands still, and the last minute can be looked at with the mouse. Everything else goes on, above all the recording."""

from __future__ import annotations

import time

from labstyle import icon

from .. import theme
from ..reset_view import ResetView

WORDS = "Pause the view and look back at the last minute: the wheel of the mouse zooms, dragging moves. Everything else goes on, above all the recording."
GO_ON = "Go on with the live view"
AXIS = "Time (s)"


class Pause:
    """button switches it. While it is on, `held` has the samples (engine/ephys/view.py), and seen() is what the plots show of them. The first plot
    has the button for the way back, all of them move together."""

    def __init__(self, engine, graphs, seconds):
        """seconds(): how much the live view shows."""
        self.engine, self.graphs, self.seconds = engine, graphs, seconds
        self.held, self.plots, self.axis, self._drawn = None, [], AXIS, None  # axis: the words at the time axis
        self.button = theme.icon_button("pause", WORDS, lambda: None, own=False)
        self.button.setCheckable(True)
        self.button.clicked.connect(self.switch)
        self.reset = ResetView(self.home)

    def use(self, plots) -> None:
        """The plots, once they are made: one below the other, with the same time axis."""
        self.plots = list(plots)
        for p in self.plots[1:]:
            p.setXLink(self.plots[0])
        self.reset.add(self.graphs, self.plots[0].vb, [p.vb for p in self.plots[1:]])

    def switch(self, on: bool) -> None:
        self.held = self.engine.hold() if on else None
        on, self._drawn = self.held is not None, None
        self.button.setChecked(on)
        self.button.setIcon(icon("play" if on else "pause"))
        self.button.setToolTip(GO_ON if on else WORDS)
        self.axis = f"Paused at {time.strftime('%H:%M:%S')}, seconds before that. Everything else goes on" if on else AXIS
        for p in self.plots:
            p.setMouseEnabled(x=on, y=False)
            if (axis := p.getAxis("bottom")).isVisible():
                p.setLabel("bottom", self.axis)
                axis.resizeEvent()  # puts the new words in the middle
        self.plots[0].setLimits(xMin=-self.held.seconds if on else None, xMax=0 if on else None)
        self.reset.clear()
        self.home()

    def home(self) -> None:
        self.plots[0].setXRange(-self.seconds(), 0, padding=0)

    def new(self, *what) -> bool:
        """Is anything different from the last picture? what: all that it depends on beside the time that is shown."""
        now = *self.plots[0].viewRange()[0], self.graphs.width(), self.graphs.height(), *what
        self._drawn, last = now, self._drawn
        return now != last

    def picture(self, columns=None, band=(0.0, 0.0)):
        """(time in s, values, number of the sample at 0, first and last second on the screen), with some more at both sides, for a hand that drags."""
        first, last = self.plots[0].viewRange()[0]
        more = (last - first) / 2
        t, v = self.held.look(first - more, last + more, 4 * max(400, self.graphs.width()), columns, band)
        return t, v, self.held.end, (first, last)
