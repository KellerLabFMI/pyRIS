"""The ePhys recording with the same stack ID on the Playback page: EEG, LFP, patch clamp, injected current.

One chosen channel is drawn below the image traces, over them, or both. Over that channel goes either the image traces or another channel, for example
the injected current over the membrane potential. An icon button for each of these three; what is chosen is kept in display.ephys_traces.
The files are read by engine/ephys/trace.py.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, plot_pen

from ..engine.config import resolve_path
from ..engine.ephys.trace import Reader, find, folders_of
from ..engine.files import record_folder, recording_folders
from ..engine.stim.rows import rows_of_files
from ..engine.twophoton.settings import channel_words
from . import theme
from .detach import mark
from .overlay import Overlay, reserve

START = {"below": True, "over_images": False, "over_ephys": False, "channel": "", "other": ""}
EXPANDING = QtWidgets.QSizePolicy.Policy.Expanding
SETTING = "Folders with the ePhys recordings"  # its name in Settings, General


class EphysTraces(QtCore.QObject):
    def __init__(self, page):
        """page: the PlaybackPage."""
        super().__init__(page)
        self.page, self.cfg = page, page.engine.cfg
        self.state = self.cfg["display"].setdefault("ephys_traces", {})
        for k, v in START.items():
            self.state.setdefault(k, v)
        self.sources, self.readers, self.problems, self.searched = [], [], [], []
        self.data: dict = {}  # (source, channel): (seconds, values), as far as they are read
        self.plots: dict[str, pg.PlotWidget] = {}  # one for each kind of image trace, so that it is in line with that one
        self.lines: dict = {}
        self.overlays: dict = {}  # plot: Overlay
        self._asked = False  # a button was pressed though there is nothing to show
        self.below_btn = self._button("ephys", "below", "ePhys trace below the image traces. EEG, LFP, patch clamp or injected current of the recording with "
                                                        "this stack ID.")
        self.over_btn = self._button("overlay", "over_images", "ePhys trace over the image traces. Its axis is at the right.")
        self.back_btn = self._button("overlay", "over_ephys", "Draw this over the ePhys trace. Its axis is at the right.")
        self.channel, self.other = theme.ShortCombo(12), theme.ShortCombo(12)
        for combo, key, name in ((self.channel, "channel", "ePhys trace"), (self.other, "other", "Over the ePhys trace")):
            combo.setAccessibleName(name)
            combo.setMaximumWidth(220)
            combo.activated.connect(lambda _i, combo=combo, key=key: self._chosen(key, combo.currentText()))
        self.status = theme.Status()
        self.row = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(self.row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        for w in (theme.label("ePhys"), self.channel, theme.label("Over it"), self.other, self.back_btn):
            lay.addWidget(w)
        lay.addWidget(self.status, 1)
        self.row.hide()

    def _button(self, icon: str, key: str, words: str) -> QtWidgets.QPushButton:
        b = theme.icon_button(icon, words, lambda: None)
        b.setCheckable(True)
        b.setChecked(bool(self.state[key]))
        b.clicked.connect(lambda on, key=key: self._switched(key, on))
        return b

    # ------------------------------------------------------------------ the recording
    def _entered(self) -> list:
        return [resolve_path(self.cfg, str(f)) for f in folders_of(self.cfg.get("ephys_folders", ""))]

    def open(self, rec) -> None:
        self.close()
        self.searched, self._asked = [*self._entered(), rec.folder, *recording_folders(self.cfg), rec.records], False
        self.sources, self.problems = find(rec.base, self.searched)
        for s in self.sources:
            s.line_up(rec.n / rec.fps if rec.rate_known else None)
        self.readers = [Reader(s, self.page.player.busy) for s in self.sources]
        several = len(self.sources) > 1
        self.names = {(f"{s.kind} " if several else "") + name: (k, c) for k, s in enumerate(self.sources) for c, (name, _) in enumerate(s.channels)}
        images = [f"{channel_words(self.cfg, m.suffix)} of the ROIs" for m in rec.movies]
        for combo, key, choices in ((self.channel, "channel", list(self.names)), (self.other, "other", [*images, *self.names])):
            combo.clear()
            combo.addItems(choices)
            combo.setCurrentIndex(max(0, combo.findText(self.state[key])))
        self.images = {words: k for k, words in enumerate(images)}
        self.show()

    def close(self) -> None:
        for r in self.readers:
            r.close()
        self.sources, self.readers, self.names, self.images, self.data = [], [], {}, {}, {}

    def stim_rows(self, rec) -> list:
        """The pulses that the ePhys program gave, by the clock of the images. Raises like rows_of_files."""
        places = dict.fromkeys(f for one in self._entered() for f in (one, record_folder(one, rec.base)) if f not in (rec.folder, rec.records))
        stretch = self.sources[0].stretch if self.sources else 1.0
        return [r._replace(on=r.on * stretch, off=r.off * stretch)
                for f in places for r in rows_of_files((f,), rec.base, self.page.engine.stim.modules)]

    # ------------------------------------------------------------------ what the user does
    def _switched(self, key: str, on: bool) -> None:
        self.state[key] = bool(on)
        self._asked = True
        self.show()

    def _chosen(self, key: str, text: str) -> None:
        self.state[key] = text
        self.show()

    # ------------------------------------------------------------------ display
    def add_plot(self, kind: str, like: pg.PlotWidget) -> pg.PlotWidget:
        """Below the image traces of this kind (mean or ΔF/F), with the same time axis."""
        p = self.plots[kind] = mark(pg.PlotWidget(), "Traces")
        p.setMinimumHeight(90)
        p.setSizePolicy(EXPANDING, QtWidgets.QSizePolicy.Policy.Ignored)
        p.setLabel("bottom", "Time (s)")
        p.getPlotItem().getAxis("left").setWidth(70)
        p.setMenuEnabled(False)
        p.setMouseEnabled(x=True, y=False)
        p.setXLink(like)
        p.part_name = "ePhys"
        line = self.lines[kind] = pg.PlotDataItem(pen=pg.mkPen(theme.current().text2, width=1))
        line.curve.setSegmentedLineMode("on")
        p.addItem(line, ignoreBounds=True)
        like.getPlotItem().vb.sigXRangeChanged.connect(self._want)
        p.hide()
        return p

    def _a(self):
        return self.names.get(self.channel.currentText())

    def _b(self):
        """(source, channel), or the number of an image channel."""
        text = self.other.currentText()
        return self.images[text] if text in self.images else self.names.get(text)

    def _overlay(self, plot) -> Overlay:
        if plot not in self.overlays:
            self.overlays[plot] = Overlay(plot.getPlotItem())
        return self.overlays[plot]

    def show(self) -> None:
        """After a change of the recording, of a button or of a choice."""
        there, s = bool(self.sources), self.state
        self.row.setVisible(there and (s["below"] or s["over_images"]) or self._asked and (s["below"] or s["over_images"]))
        for w in (self.channel, self.other, self.back_btn):
            w.setEnabled(there)
        kinds = self.page.show_kind.currentData()
        for kind, p in self.plots.items():
            p.setVisible(there and s["below"] and kind in kinds)
        for (k, _), p in self.page.plots.items():  # with one more plot below they share their room, and the images keep theirs
            p.setSizePolicy(EXPANDING, QtWidgets.QSizePolicy.Policy.Ignored if there and s["below"] else EXPANDING)
            p.showAxis("bottom", k == len(self.images) - 1 and not (there and s["below"]))
        over = there and (s["over_images"] or s["below"] and s["over_ephys"])
        for p in (*self.page.plots.values(), *self.plots.values(), *self.page.stim_strips.values()):
            if p in self.overlays:
                self.overlays[p].clear()
            reserve(p.getPlotItem(), over)
        self._words()
        self._want()
        self.draw()

    def _want(self, *_) -> None:
        """Ask for what is on the screen."""
        if not self.sources or not self.page.plots:
            return
        first, last = self.page.plots[0, "mean"].getPlotItem().vb.viewRange()[0]
        width = max(400, *(p.width() for p in self.page.plots.values() if p.isVisible()), 0) if self.page.plots else 400
        wanted: dict = {}
        for what in (self._a(), self._b() if self.state["over_ephys"] else None):
            if isinstance(what, tuple):
                wanted.setdefault(what[0], set()).add(what[1])
        for k, channels in wanted.items():
            self.readers[k].want(sorted(channels), first, last, 2 * width)

    def tick(self) -> None:
        """Called some times per second."""
        new = False
        for k, r in enumerate(self.readers):
            got = r.take()
            if got is not None:
                new = True
                self.data.update({(k, c): trace for c, trace in got.items()})
        if new:
            self._words()
            self.draw()
        elif any(r.error for r in self.readers):
            self._words()

    def _words(self) -> None:
        a = self._a()
        error = next((r.error for r in self.readers if r.error), "") or "; ".join(self.problems)
        if error:
            self.status.set("error", error[0].upper() + error[1:] + ".")
        elif a is None:
            base = self.page._rec.base if self.page._rec else "this recording"
            where = " or ".join(dict.fromkeys(map(str, self.searched)))
            self.status.set("idle", f"No ePhys recording of {base} in {where}. Enter its folder in Settings, General: {SETTING}.")
        elif self.readers[a[0]].share < 1:
            self.status.set("active", f"Reading the ePhys data: {100 * self.readers[a[0]].share:.0f} %")
        else:
            s = self.sources[a[0]]
            self.status.set("ok" if s.known else "error", s.words + ".")

    def images_changed(self) -> None:
        """There are new values of the image traces."""
        if self.sources and self.state["below"] and self.state["over_ephys"] and not isinstance(self._b(), tuple):
            self.draw()

    def draw(self) -> None:
        a, b, s = self._a(), self._b(), self.state
        if a is None:
            return
        empty = (np.zeros(0), np.zeros(0))
        pen, words = pg.mkPen(theme.current().text2, width=1), self._title(a)
        kinds = self.page.show_kind.currentData()
        t, y = self.data.get(a, empty)
        if s["over_images"]:
            for (k, kind), p in self.page.plots.items():
                if kind in kinds and k < len(self.images):
                    self._overlay(p).show([(t, y, pen)], words)
        if not s["below"]:
            return
        for kind, p in self.plots.items():
            if kind not in kinds:
                continue
            p.setLabel("left", words)
            self.lines[kind].setData(t, y)
            if len(y):
                low, high = float(y.min()), float(y.max())
                room = max(0.05 * (high - low), 1e-9)
                p.setYRange(low - room, high + room, padding=0)
            if not s["over_ephys"]:
                continue
            if isinstance(b, tuple):
                self._overlay(p).show([(*self.data.get(b, empty), plot_pen(1))], self._title(b))
            elif b is not None:
                lines = [(*(v if v is not None else np.zeros(0) for v in (c.xData, c.yData)), plot_pen(i))
                         for (k, i, of), c in sorted(self.page.curves.items(), key=lambda x: x[0][:2]) if k == b and of == kind]
                suffix = self.page._rec.movies[b].suffix
                self._overlay(p).show(lines, f"{suffix} {'mean' if kind == 'mean' else 'ΔF/F'}")

    def _title(self, channel) -> str:
        name, units = self.sources[channel[0]].channels[channel[1]]
        return f"{name} ({units.replace('uV', 'µV')})"
