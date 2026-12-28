"""Aligns the cameras of a widefield recording: the image of one channel is put over that of the first one. Opened from the data viewer (engine: coregister.py).

pyRIS proposes how they fit, by the blood vessels, and says if it is not sure. The user always sees both images over each other, and can move, turn and enlarge the second
one by hand, with contrast, gamma and colours for each channel, because vessels are often hazy in one of them. "Improve" goes from there to the best place near it.

Only the pictures of this window move. The recording is not changed: what is kept is a small file beside it, and with it an ROI lies at the same place of the brain in every channel.

The images are read and compared in a thread that ends as soon as something is recorded.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, set_kind

from ..engine import coregister
from ..engine.coregister import SAME, after, back
from ..engine.quests import look
from ..engine.quests.own_making import mean_of_movie
from . import theme
from .lay_window import LayWindow, Light, transform

TWO = ("green", "magenta")  # if both channels have the same colour


class AlignWindow(LayWindow):
    aligned = QtCore.Signal(object, str)  # {channel: placed}, in pixels of the sensor; who or what has placed them

    def __init__(self, page):
        super().__init__(page, "Align channels", "Both channels over each other",
                         "Drag: move. Then Shift and drag: turn and enlarge around the cross. Put one crossing of vessels in place, then pull another one with Shift. "
                         "Wheel: zoom. Arrow keys: one pixel")
        self._pictures = {}  # {(number, vessels): on one scale}. Mean images: {channel number: image}
        self.placed: dict[int, np.ndarray] = {}  # {channel number: from pixels of the first image to those of this one}
        self._by: dict[int, str] = {}
        self._before: list = []  # (channel number, placed, by, what was done), to take back
        self.items = [pg.ImageItem(), pg.ImageItem()]
        for item in self.items:
            item.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Plus)
            self.vb.addItem(item)
        right = self.side
        panel = theme.Panel("Position")
        body = theme.body_layout(panel)
        self.channel = QtWidgets.QComboBox()
        self.channel.setAccessibleName("Channel that is moved")
        self.channel.setToolTip("The channel that is put over the first one")
        self.channel.currentIndexChanged.connect(lambda _i: self._channel_chosen())
        body.addWidget(self.channel)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.find_btn = QtWidgets.QPushButton("Align automatically")
        self.find_btn.setToolTip("Looks for the position in which the blood vessels of both channels fit, also turned and mirrored. Check it afterwards")
        self.find_btn.clicked.connect(self._find)
        self.improve_btn = QtWidgets.QPushButton("Improve")
        self.improve_btn.setToolTip("From where it is now to the best place near it. For hazy or few vessels: put it roughly in place first")
        self.improve_btn.clicked.connect(self._improve)
        row.addWidget(self.find_btn, 1)
        row.addWidget(self.improve_btn)
        body.addLayout(row)
        self._hand_tools(body, "Mirror it, left to right: one camera sees the brain in a mirror", "As recorded: pixel on pixel", lambda: self._put(SAME.copy(), "by hand"))
        right.addWidget(panel)
        panel = theme.Panel("View")
        body = theme.body_layout(panel)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.which = [QtWidgets.QRadioButton(words) for words in ("Both", "First", "Second")]
        for b, tip in zip(self.which, ("Both over each other", "Only the first channel", "Only the channel that is moved")):
            b.setToolTip(f"{tip}. Space goes to the next one")
            b.toggled.connect(lambda on: on and self._show_which())
            row.addWidget(b)
        row.addStretch(1)
        self.vessels = QtWidgets.QCheckBox("Vessels")
        self.vessels.setToolTip("Brings out hazy blood vessels: each place is compared with its surroundings. Off: the images as they are")
        self.vessels.setChecked(True)
        self.vessels.toggled.connect(lambda _on: self._draw())
        row.addWidget(self.vessels)
        body.addLayout(row)
        self.luts: list[Light] = []
        self._luts = body
        right.addWidget(panel)
        right.addStretch(1)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.use_btn, self.remove_btn = QtWidgets.QPushButton("Use"), QtWidgets.QPushButton("Remove")
        set_kind(self.use_btn, "primary")
        self.use_btn.setToolTip("ROIs then lie at the same place of the brain in each channel. It is saved beside the recording, which is not changed")
        self.remove_btn.setToolTip("ROIs lie at the same pixels in each channel again")
        self.use_btn.clicked.connect(self._use)
        self.remove_btn.clicked.connect(self._remove)
        row.addStretch(1)
        row.addWidget(self.remove_btn)
        row.addWidget(self.use_btn)
        right.addLayout(row)
        self.which[0].setChecked(True)
        QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Space), self, self._next_view).setContext(QtCore.Qt.ShortcutContext.WindowShortcut)

    # ------------------------------------------------------------------ the recording
    def _take(self, rec) -> None:
        self._stop()
        self._rec, self._images, self._pictures, self._before, self.pin = rec, {}, {}, [], None
        for lut in self.luts:
            self._luts.removeWidget(lut)
            lut.hide()
            lut.deleteLater()
        self.luts = []
        self.name = rec.movies[0].suffix
        start, self.guess = rec.alignment, ""
        if not start:
            start = coregister.seen_from(self.name, *coregister.last_of(self._setup()))
            self.guess = "As this setup was aligned last. Check whether it still fits, or align it automatically" if start else ""
        self.placed, self._by = {}, {}
        for k, m in enumerate(rec.movies[1:], 1):
            self.placed[k] = SAME.copy() if m.suffix not in start else coregister.on_images(start[m.suffix], self._of(rec.movies[0]), self._of(m))
            self._by[k] = "" if m.suffix not in start or rec.alignment else "as before"
        self.channel.blockSignals(True)
        self.channel.clear()
        for m in rec.movies[1:]:
            self.channel.addItem(self.page.words_of(m.suffix))
        self.channel.setVisible(len(rec.movies) > 2)
        self.channel.blockSignals(False)
        self._look_as_page()
        for item in self.items:
            item.clear()
        colors = [theme.channel_color(self.cfg, m.suffix) for m in rec.movies]
        for k, m in enumerate(rec.movies):
            color = TWO[min(k, 1)] if len(set(colors)) < len(colors) else colors[k]
            lut = Light(self.page.words_of(m.suffix))
            lut.set_color(color)
            lut.setAccessibleName(f"Contrast of {self.page.words_of(m.suffix)}")
            lut.changed.connect(self._repaint)
            self._luts.addWidget(lut)
            self.luts.append(lut)
        self._channel_chosen()
        self._read()

    @staticmethod
    def _of(movie) -> tuple:
        return movie.sensor_region(), movie.width

    @property
    def number(self) -> int:
        return self.channel.currentIndex() + 1

    def _read(self) -> None:
        rec = self._rec

        def do(work, stop):
            work["rec"], out = rec, {}
            for k, m in enumerate(rec.movies):
                def step(done, of, k=k):
                    if stop():
                        raise coregister.Stopped("a recording has started")
                    work["share"] = (k + done / of) / len(rec.movies)
                image = mean_of_movie(m, step)
                ends = np.percentile(image, (0.5, 99.8))
                scaled = look.on_scale(image[None], np.array([[ends[0], max(ends[1], ends[0] + 1)]]))[0]
                out[k] = image, scaled, look.of_vessels(image)
            return out
        self._do("Reading the images", do, self._have_images)

    def _have_images(self, out) -> None:
        for k, (image, scaled, vessels) in out.items():
            self._images[k], self._pictures[k, False], self._pictures[k, True] = image, scaled, vessels
        self._draw()
        self.vb.autoRange(padding=0.02)
        if self._rec.alignment:
            self.status.set("ok", "Aligned. Check whether the vessels lie on each other")
        elif self.guess:
            self.status.set("idle", self.guess)
        else:
            self._find()

    def _find(self) -> None:
        if not self._images:
            self._read()
            return
        k = self.number
        first, other = self._images[0], self._images[k]

        def do(work, stop):
            return coregister.find(first, other, stop, lambda share: work.__setitem__("share", share))

        def then(found):
            if found.good:
                self._put(found.placed, "automatic", k)
                self.status.set("ok", f"Found (likeness of the vessels {found.likeness:.2f}). Check whether they lie on each other")
            else:
                self.status.set("warning", "pyRIS is not sure where it fits, so nothing was moved. Put it roughly in place by hand, then press Improve")
        self._do("Comparing the blood vessels", do, then)

    def _improve(self) -> None:
        k = self.number
        if k not in self._images:
            return
        first, other, start = self._images[0], self._images[k], self.placed[k]

        def then(found):
            if found.clear:
                self._put(found.placed, "by hand, improved", k)
                self.status.set("ok" if found.good else "warning", f"Improved (likeness of the vessels {found.likeness:.2f}). " +
                                ("Check whether they lie on each other" if found.good else "They agree only a little: look closely, or take it back"))
            else:
                self.status.set("warning", "No better place was found near it, so nothing was moved")
        self._do("Looking for the best place near it", lambda work, stop: coregister.improve(first, other, start, stop), then)

    # ------------------------------------------------------------------ by hand
    def _put(self, placed, by: str, k: int | None = None, again: str = "") -> None:
        """again: what is done many times in a row is taken back as one."""
        k = k or self.number
        if not (again and self._before and self._before[-1][0] == k and self._before[-1][3] == again):
            self._before.append((k, self.placed[k], self._by[k], again))
        self.placed[k], self._by[k] = np.asarray(placed, float), by
        self._place()
        self._enable()

    def _take_back(self) -> None:
        if self._before and self._work is None:
            k, self.placed[k], self._by[k], _ = self._before.pop()
            self.channel.setCurrentIndex(k - 1)
            self._place()
            self._enable()

    def _lies(self) -> np.ndarray:
        return back(self.placed[self.number])

    def _lay(self, lies, again: str = "") -> None:
        self._put(back(lies), "by hand", again=again)

    def _preview(self, lies) -> None:
        self.items[1].setTransform(transform(lies))

    # ------------------------------------------------------------------ what is seen
    def _channel_chosen(self) -> None:
        if self._rec is None:
            return
        for k, lut in enumerate(self.luts):
            lut.setVisible(k in (0, self.number))
        self._draw()
        self._enable()

    def _draw(self) -> None:
        fine = self.vessels.isChecked()
        if (0, fine) in self._pictures:
            if self.pin is None:
                h, w = self._images[0].shape
                self.pin = complex(w / 2, h / 2)
            for item, k in zip(self.items, (0, self.number)):
                self.luts[k].take(self._pictures[k, fine])
                item.setImage(self._pictures[k, fine], autoLevels=False)
            self._repaint()
        self._place()

    def _repaint(self) -> None:
        for item, k in zip(self.items, (0, self.number)):
            if item.image is not None and k < len(self.luts):
                self.luts[k].paint(item)

    def _place(self) -> None:
        if not self.placed:
            return
        lies = back(self.placed[self.number])
        self.items[1].setTransform(transform(lies))
        self._put_mark()
        angle, by = np.degrees(np.arctan2(lies[1], lies[0])), np.hypot(*lies[:2])
        middle = complex(coregister.moved(self.pin or 0, self.placed[self.number])) - (self.pin or 0)
        self.where.setText(f"{angle:+.1f}°, {100 * by:.1f} %" + (", mirrored" if lies[4] else f", {-middle.real:+.0f}, {-middle.imag:+.0f} px"))

    def _show_which(self) -> None:
        both, first, second = (b.isChecked() for b in self.which)
        self.items[0].setVisible(both or first)
        self.items[1].setVisible(both or second)

    def _next_view(self) -> None:
        at = next(k for k, b in enumerate(self.which) if b.isChecked())
        self.which[(at + 1) % len(self.which)].setChecked(True)

    def _enable(self) -> None:
        ready = self._work is None and bool(self._images)
        self.find_btn.setEnabled(self._work is None and self._rec is not None)
        for b in (self.improve_btn, self.use_btn, self.channel, *self.tools.values()):
            b.setEnabled(ready)
        self.back_btn.setEnabled(ready and bool(self._before))
        self.remove_btn.setEnabled(self._work is None and self._rec is not None and bool(self._rec.alignment))

    # ------------------------------------------------------------------ in use
    def _use(self) -> None:
        first = self._rec.movies[0]
        channels = {m.suffix: after(after(back(coregister.of_pixels(*self._of(first))), self.placed[k]), coregister.of_pixels(*self._of(m)))
                    for k, m in enumerate(self._rec.movies[1:], 1)}
        by = ", ".join(dict.fromkeys(words for words in self._by.values() if words)) or "by hand"
        self.aligned.emit(channels, by)
        self._enable()

    def _remove(self) -> None:
        self.aligned.emit({}, "")
        self._enable()
