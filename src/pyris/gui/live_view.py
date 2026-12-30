"""What a window draws of the live view during a recording with the closed loop of the page ephys (engine/ephys/drawing.py): everything, twice per
second, or only a progress bar in its place."""

from __future__ import annotations

import time

from PySide6 import QtCore, QtWidgets

from ..engine.ephys.drawing import BAR, FULL, LESS, LESS_S
from ..engine.ephys.settings import latency_ms
from ..engine.registration import OnlineRegistration
from . import theme


class NoView(theme.Panel):
    """In the place of these widgets, which must have the parent among their ancestors."""

    def __init__(self, parent, widgets, above=()):
        """above: children of parent that stay to be seen."""
        super().__init__("No live view during this recording")
        self.setParent(parent)
        self.widgets, self.above = widgets, above
        self.words = theme.label("", wrap=True)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setTextVisible(False)
        self.time = theme.label("", "numbers")
        self.body.addStretch(1)
        for w in (self.words, self.bar, self.time):
            self.body.addWidget(w)
        self.body.addStretch(1)
        self.hide()

    def show_state(self, words: str, share: float | None, time_: str) -> None:
        """share: of the recording that is over, None if nobody knows how long it lasts."""
        area = QtCore.QRect()
        for w in self.widgets:
            if w.isVisibleTo(self.parentWidget()) and self.parentWidget().isAncestorOf(w):  # not in a window of its own
                area = area.united(QtCore.QRect(w.mapTo(self.parentWidget(), QtCore.QPoint()), w.size()))
        self.setGeometry(area)
        self.words.setText(words)
        self.bar.setVisible(share is not None)
        self.bar.setMaximum(1000)
        self.bar.setValue(round(1000 * (share or 0)))
        self.time.setText(time_)
        self.show()
        self.raise_()
        for w in self.above:
            w.raise_()


class _Registers:
    """The live images in line with each other (engine/registration.py). Only what is drawn changes."""

    def prepare(self, cfg, tip: str) -> None:
        self.setChecked(bool(cfg["display"]["register"]))
        self.setToolTip("Holds the images on the screen still while the animal moves. Display only: the files, snapshots and other pages have them "
                        f"as they come. {tip}")
        self.images = OnlineRegistration()
        self.toggled.connect(lambda on: cfg["display"].update(register=on))
        self.toggled.connect(lambda _: self.images.forget())

    def failed(self, problem) -> None:
        """problem(words): the window shows them. Pressed again, it is tried again."""
        problem(f"The images could not be registered and are shown as they come: {self.images.error}. The files are not affected.")
        self.images.error = ""
        self.setChecked(False)


class RegisterButton(_Registers, QtWidgets.QPushButton):
    def __init__(self, cfg, tip: str):
        super().__init__("Register")
        self.setCheckable(True)
        self.setIcon(theme.own_icon("register"))
        self.prepare(cfg, tip)


class RegisterTick(_Registers, QtWidgets.QCheckBox):
    """The same among settings."""

    def __init__(self, cfg, tip: str):
        super().__init__("Register: hold the images still while the animal moves")
        self.prepare(cfg, tip)


class LiveView:
    IMAGES_HZ = {FULL: None, LESS: 1 / LESS_S, BAR: 0}  # that the program copies for the screen, None: as many as it does by itself

    def __init__(self, win):
        self.win, self.cover, self._drawn = win, None, {}

    @property
    def _loop(self):
        """The engine whose closed loop asks for the most, or None."""
        engines = [w.engine for w in (self.win.host or self.win).windows if getattr(w.engine, "drawing", None)]
        return max(engines, key=lambda e: e.drawing.level, default=None)

    @property
    def level(self) -> int:
        return self._loop.drawing.level if self._loop else FULL

    def limit_images(self) -> None:
        """Called again and again: what is not drawn need not be copied. With large images the copies hold up the closed loop more than drawing them."""
        hz = self.IMAGES_HZ[self.level]
        if hz != self.win.engine.live_limit:
            self.win.engine.limit_live(hz)

    def due(self, what) -> bool:
        """May this part be drawn now? what: any name for it."""
        if self.level == FULL:
            return True
        now = time.monotonic()
        if self.level == BAR or now - self._drawn.get(what, 0.0) < LESS_S:
            return False
        self._drawn[what] = now
        return True

    def instead(self, recording: bool, share, time_: str) -> None:
        """Called again and again: shows the progress bar where there is no live view, and takes it away again."""
        if self.cover is None:
            return
        on = recording and self.level == BAR
        if not on:
            if not self.cover.isHidden():
                self.cover.hide()
            return
        now = time.monotonic()
        if now - self._drawn.get(self.cover, 0.0) < LESS_S:
            return
        self._drawn[self.cover] = now
        e = self._loop
        reached = e.now.get("loop", {}).get("reached_ms")
        self.cover.show_state(f"The closed loop is to answer within {latency_ms(e.cfg):g} ms, so the computer does nothing else than record and answer. "
                              + (f"It answers within {reached:.1f} ms. " if reached else "")
                              + "Everything is saved. A longer acceptable delay brings the live view back.", share, time_)
