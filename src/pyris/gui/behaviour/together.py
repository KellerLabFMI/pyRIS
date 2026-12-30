"""The page Behaviour camera with several cameras on this computer: first the images of all of them beside each other, then a tab with the whole window of each.

Every camera draws its own image here (window.py), as often as its recording leaves room for it. The buttons listen and stop with all; everything else is set
in the tab of a camera."""

from __future__ import annotations

import math

from PySide6 import QtWidgets

from labstyle import SIZE, icon, set_kind

from .. import theme
from ..image_panel import ImagePanel
from .marks import Marks

FIRST = ("error", "warning", "active", "busy", "ok", "idle")  # of several states the one that is told in the top bar


class CameraTile(theme.Panel):
    """The newest image of one camera with its body parts, and what it does."""

    def __init__(self, window):
        """window: its BehaviourWindow."""
        super().__init__(window.called)
        self.name, self._size = self.findChild(QtWidgets.QLabel), None
        self.dot, self.saved = theme.StateDot("idle", ""), theme.label("", "numbers")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2 * SIZE["gap"])
        row.addWidget(self.dot)
        row.addWidget(self.saved)
        row.addStretch(1)
        self.body.addLayout(row)
        self.image = ImagePanel("Image", (640, 480), vertical_lut=True, kind="bytes")
        self.image.detachable = False  # the whole panel is
        self.image.set_channel(window.image.channel, window.image.color)
        self.image.color_chosen.connect(window.image.color_chosen)
        self.body.addWidget(self.image, 1)
        self.marks = Marks(self.image.vb, int(window.cfg["display"]["marker_px"]))

    def show_state(self, name: str, kind: str, words: str, saved: str) -> None:
        self.name.setText(name)
        self.dot.set_status(kind, words)
        self.saved.setText(saved)

    def show_image(self, frame, every: int, parts, places, outline, marker_px: int) -> None:
        h, w = frame.image.shape
        if (w, h) != self._size:
            self._size = w, h
            self.image.set_sensor_size(w, h)
            self.image.info.setText(f"{w} x {h} pixels")
        self.image.show_frame(frame.image[::every, ::every], (0, 0, w, h), every)
        self.marks.points.setSize(marker_px)
        self.marks.show(parts, places, outline)


class Together(QtWidgets.QWidget):
    ALL = "All cameras"

    def __init__(self, windows):
        """windows: the BehaviourWindow of each camera, as pages of the same window."""
        super().__init__()
        self.windows = list(windows)
        self.host_state = theme.StateDot("idle", "")  # one for all, in the top bar of the window around them
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.tabs = theme.Tabs()
        self.tabs.addTab(self.ALL)
        self.stack = QtWidgets.QStackedWidget()
        self.stack.addWidget(self._build_overview())
        for w in self.windows:
            self.tabs.addTab(w.called)
            self.stack.addWidget(w)
        self.tabs.currentChanged.connect(self.stack.setCurrentIndex)
        lay.addWidget(self.tabs)
        lay.addWidget(self.stack, 1)
        for w, tile in zip(self.windows, self.tiles):
            w.tile, w.told = tile, self.show_states

    def _build_overview(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.listen_btn = QtWidgets.QPushButton("Listen with all")
        set_kind(self.listen_btn, "primary")
        self.listen_btn.setIcon(icon("play", "on_accent"))
        self.listen_btn.setToolTip("Start every camera that does not run yet. Each records whenever the start signal is high")
        self.listen_btn.clicked.connect(lambda: [w.listen_btn.click() for w in self.windows])  # those that listen already have it disabled
        self.stop_btn = QtWidgets.QPushButton("Stop all")
        self.stop_btn.setIcon(icon("stop"))
        self.stop_btn.setToolTip("Stop every camera. While one is recording, it is ended in its own tab")
        self.stop_btn.clicked.connect(lambda: [w.stop_btn.click() for w in self.windows if w.engine.state != "recording"])
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        row.addWidget(self.listen_btn)
        row.addWidget(self.stop_btn)
        row.addStretch(1)
        lay.addLayout(row)
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(SIZE["gap"])
        self.tiles = [CameraTile(w) for w in self.windows]
        columns = math.ceil(math.sqrt(len(self.tiles)))
        for i, tile in enumerate(self.tiles):
            grid.addWidget(tile, i // columns, i % columns)
            grid.setRowStretch(i // columns, 1)
            grid.setColumnStretch(i % columns, 1)
        lay.addLayout(grid, 1)
        return page

    @property
    def shown(self):
        """The camera whose tab is open, None: all of them."""
        i = self.tabs.currentIndex()
        return self.windows[i - 1] if i else None

    def show_states(self) -> None:
        """Called by each camera when it has looked at its engine."""
        states = [(w.said, w.engine.state) for w in self.windows]
        for i, w in enumerate(self.windows, 1):
            if self.tabs.tabText(i) != w.called:
                self.tabs.setTabText(i, w.called)
        self.listen_btn.setEnabled(any(w.listen_btn.isEnabled() for w in self.windows))
        self.stop_btn.setEnabled(any(state == "live" for _, state in states) and not any(state == "recording" for _, state in states))
        kind, words = min((said for said, _ in states), key=lambda s: FIRST.index(s[0]))
        same = sum(said == (kind, words) for said, _ in states)
        many = f"{len(states)} cameras" if same == len(states) else f"{same} of {len(states)} cameras"
        self.host_state.set_status(kind, f"Behaviour, {many}: {words[:1].lower()}{words[1:]}")
