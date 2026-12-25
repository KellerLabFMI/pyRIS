"""The signals of the other devices with the same stack ID on the page Data viewer: EEG, LFP, patch clamp, injected current, the traces of fibers and of the
photometry, the channels of the auxiliary recorder, the body parts and the pupil of the behaviour camera.

The chosen signals are drawn below the image traces: one alone with its axis, several under each other. The first of them can also go over the image
traces. Over a signal that is alone goes either the image traces or another signal, for example the injected current over the membrane potential. An icon
button for each of these three; what is chosen is kept in display.ephys_traces, separately for recordings without images, where all signals are drawn at
first. What there is, is looked for by engine/recorded.py, and the samples are read by engine/ephys/trace.py, each in threads of their own.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, plot_pen

from ..engine.config import resolve_path
from ..engine.ephys.trace import Reader, folders_of
from ..engine.files import SOURCES, raw_folder, recording_folders
from ..engine.optics import wavelength_color
from ..engine.recorded import Found, Look, everything
from ..engine.twophoton.settings import channel_words
from . import theme
from .detach import mark
from .downsample import Downsample
from .overlay import Overlay, reserve
from .signal_choice import SignalChoice

# channels: names of the chosen signals, None: nothing was chosen yet. alone: the same for recordings without images
START = {"below": True, "over_images": False, "over_ephys": False, "channels": None, "alone": None, "other": ""}
DEVICES = {"patch": "Patch clamp", "Aux": "Auxiliary recorder", "Camera": "Behaviour camera"}  # the others are called as in the names of their files
ROW = 14  # pixels that a name needs
EXPANDING = QtWidgets.QSizePolicy.Policy.Expanding
SETTING = "Folders with ePhys and auxiliary recordings"  # its name in Settings, General


def name_of(source) -> str:
    return source.label or DEVICES.get(source.kind, source.kind)


def nice(value: float) -> float:
    """1, 2 or 5 times a power of ten, not less than this."""
    if not value > 0:
        return 1.0
    ten = 10.0 ** np.floor(np.log10(value))
    return float(next((k * ten for k in (1, 2, 5) if k * ten >= value * 0.999), 10 * ten))


class EphysTraces(QtCore.QObject):
    found = QtCore.Signal(object)  # recorded.Found: what there is of the recording on screen, once for each time that more of it is known

    def __init__(self, page, guests=()):
        """page: the PlaybackPage. guests: windows whose programs record on this computer too (the page ePhys)."""
        super().__init__(page)
        self.guests = guests
        self.page, self.cfg = page, page.engine.cfg
        self.state = self.cfg["display"].setdefault("ephys_traces", {})
        for k, v in START.items():
            self.state.setdefault(k, v)
        self.sources, self.readers, self.problems, self.searched, self.look = [], [], [], [], None
        self.names, self.images = {}, {}
        self.scales: dict = {}  # (source, channel): (middle, height of its row), of the signals under each other
        self.data: dict = {}  # (source, channel): (seconds, values), as far as they are read
        self.plots: dict[str, pg.PlotWidget] = {}  # one for each kind of image trace, so that it is in line with that one
        self.lines: dict = {}
        self.stacks: dict[str, list] = {}  # kind: the lines of several signals
        self.overlays: dict = {}  # plot: Overlay
        self._waited = False
        self._asked = False  # a button was pressed though there is nothing to show
        self.below_btn = self._button("ephys", "below", "Signals of the other devices with this stack ID below the image traces: EEG, LFP, patch clamp, "
                                                        "injected current, fibers, photometry, auxiliary recorder, pupil and body parts.")
        self.over_btn = self._button("overlay", "over_images", "The first chosen signal over the image traces. Its axis is at the right.")
        self.back_btn = self._button("overlay", "over_ephys", "Draw this over the chosen signal, if that is one alone. Its axis is at the right.")
        self.channel, self.other = SignalChoice("Signals"), theme.ShortCombo(12)
        self.channel.changed.connect(lambda names: self._chosen(self._key, names))
        self.other.setAccessibleName("Over the signal")
        self.other.setMaximumWidth(220)
        self.other.activated.connect(lambda _i: self._chosen("other", self.other.currentData()))
        self.status = theme.Status()
        self.row = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(self.row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.keep = Downsample(self.cfg["display"], self._want)
        for w in (theme.label("Signals"), self.channel, self.keep, theme.label("Over it"), self.other, self.back_btn):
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
    def places(self) -> list:
        """The folders on this computer in which recordings are, without those of other computers."""
        own = [raw_folder(self.cfg, source) for source in SOURCES if str((self.cfg.get("save_folders") or {}).get(source) or "").strip()]
        guests = [g.engine.folder() for g in self.guests if hasattr(g.engine, "folder")]  # the page VR controller records nothing
        return list(dict.fromkeys([*recording_folders(self.cfg), *own, *guests]))

    def others(self) -> list:
        """Those entered in Settings. They may be on another computer, that does not answer."""
        return [resolve_path(self.cfg, str(f)) for f in folders_of(self.cfg.get("ephys_folders", ""))]

    def waits(self) -> bool:
        """While anything is recorded on this computer, no signals are read: its raw data need the disk."""
        return self.page.player.busy() or self.page.player.gentle()

    def _folders(self, rec) -> list:
        beside = [rec.entry["beside"]] if "beside" in rec.entry else []
        return [*self.others(), rec.folder, *beside, *self.places(), rec.records]

    def of_recording(self, rec) -> Found:
        """For a recording without images, called in the thread of the player: its length is that of its signals."""
        return everything(rec.base, self._folders(rec), self.page.engine.stim.modules, self.cfg)

    def open(self, rec) -> None:
        self.close()
        self.rec, self.searched, self._asked = rec, self._folders(rec), False
        self._key = "channels" if rec.movies else "alone"
        self.images = {f"{channel_words(self.cfg, m.suffix)} of the ROIs": k for k, m in enumerate(rec.movies)}
        self.over_btn.setVisible(bool(rec.movies))
        if rec.found is None:
            self.look = Look(rec.base, self.searched, self.page.engine.stim.modules, self.cfg, rec.n / rec.fps if rec.rate_known else None,
                             busy=self.waits)
        self._use([])
        self._take(rec.found or Found())

    def _take(self, found: Found) -> None:
        """What is known now."""
        self.problems = found.problems
        if found.sources != self.sources:
            self._use(found.sources)
        self.page.cameras.use(found.sources)
        self.show()
        self.found.emit(found)

    def _use(self, sources) -> None:
        self.sources, self.readers = sources, [Reader(s, self.waits) for s in sources]
        self.names = {f"{s.kind} {name}": (k, c) for k, s in enumerate(sources) for c, (name, _) in enumerate(s.channels)}
        groups = [(name_of(s), [(f"{s.kind} {name}", name) for name, _ in s.channels]) for s in sources if s.channels]
        self.channel.set_groups(groups)
        self.channel.choose(self._wanted())
        self.other.clear()
        for name in self.images:
            self.other.addItem(name, name)
        for device, signals in groups:
            for key, name in signals:
                self.other.addItem(name if len(groups) == 1 else f"{device}, {name}", key)
        self.other.setCurrentIndex(max(0, self.other.findData(self.state["other"])))

    def _wanted(self) -> list:
        """Those that were chosen last. If this recording has none of them: the first one, or if there are no images all that a device shows at first."""
        chosen = self.state[self._key]
        there = [n for n in self.names if n in (chosen or ())]
        first = [n for n, (k, c) in self.names.items() if self.sources[k].at_first is None or c in self.sources[k].at_first]
        return there or ([] if chosen == [] else first if self._key == "alone" else first[:1])

    def close(self) -> None:
        if self.look:
            self.look.close()
        for r in self.readers:
            r.close()
        self.sources, self.readers, self.names, self.images, self.data, self.scales, self.look = [], [], {}, {}, {}, {}, None

    # ------------------------------------------------------------------ what the user does
    def _switched(self, key: str, on: bool) -> None:
        self.state[key] = bool(on)
        self._asked = True
        self.show()

    def _chosen(self, key: str, what) -> None:
        self.state[key] = what
        self.show()

    # ------------------------------------------------------------------ display
    def add_plot(self, kind: str, like: pg.PlotWidget) -> pg.PlotWidget:
        """Below the image traces of this kind (mean or ΔF/F). like: one of them, with the same time axis."""
        p = self.plots[kind] = mark(pg.PlotWidget(), "Traces")
        p.setMinimumHeight(90)
        p.setSizePolicy(EXPANDING, QtWidgets.QSizePolicy.Policy.Ignored)
        p.setLabel("bottom", "Time (s)")
        p.getPlotItem().getAxis("left").setWidth(70)
        p.setMenuEnabled(False)
        p.setMouseEnabled(x=True, y=False)
        self.page.in_line(p)
        p.part_name = "Signals"
        line = self.lines[kind] = pg.PlotDataItem(pen=pg.mkPen(theme.current().text2, width=1))
        line.curve.setSegmentedLineMode("on")
        p.addItem(line, ignoreBounds=True)
        self.stacks[kind] = []
        like.getPlotItem().vb.sigXRangeChanged.connect(self._want)
        p.hide()
        return p

    @property
    def chosen(self) -> list[tuple]:
        """(source, channel) of the signals to draw."""
        return [self.names[n] for n in self.channel.chosen]

    def _b(self):
        """(source, channel) of what goes over the signal, or the number of an image channel."""
        name = self.other.currentData()
        return self.images[name] if name in self.images else self.names.get(name)

    @property
    def _over(self) -> bool:
        """Something goes over the signal below."""
        return self.state["over_ephys"] and len(self.chosen) == 1

    def _overlay(self, plot) -> Overlay:
        if plot not in self.overlays:
            self.overlays[plot] = Overlay(plot.getPlotItem())
        return self.overlays[plot]

    def show(self) -> None:
        """After a change of the recording, of a button or of a choice."""
        there, s, images = bool(self.names), self.state, bool(self.images)
        below, over_images = s["below"] or not images, s["over_images"] and images
        self.row.setVisible((there or self._asked) and (below or over_images))
        self.below_btn.setEnabled(images)
        self.channel.setEnabled(there)
        for w in (self.other, self.back_btn):
            w.setEnabled(there and len(self.chosen) == 1)
        kinds = self.page.kinds()
        for kind, p in self.plots.items():
            p.setVisible(there and below and kind in kinds)
        for (k, _), p in self.page.plots.items():  # with one more plot below they share their room, and the images keep theirs
            p.setSizePolicy(EXPANDING, QtWidgets.QSizePolicy.Policy.Ignored if there and below else EXPANDING)
            p.showAxis("bottom", k == len(self.images) - 1 and not (there and below))
        self.page.share_room(there and below, len(self.chosen))
        over = there and (over_images or below and self._over)
        for p in (*self.page.plots.values(), *self.plots.values(), *self.page.stim_strips.values(), *self.page.event_strips.values()):
            if p in self.overlays:
                self.overlays[p].clear()
            reserve(p.getPlotItem(), over)
        self._want()
        self.draw()
        self._words()

    def _want(self, *_) -> None:
        """Ask for what is on the screen."""
        if not self.sources or not self.page.plots:
            return
        first, last = self.page.plots[0, "mean"].getPlotItem().vb.viewRange()[0]
        width = max(400, *(p.width() for p in (*self.page.plots.values(), *self.plots.values()) if p.isVisible()), 0)
        wanted: dict = {}
        for what in (*self.chosen, *([self._b()] if self._over else [])):
            if isinstance(what, tuple):
                wanted.setdefault(what[0], set()).add(what[1])
        for k, channels in wanted.items():
            rate = self.sources[k].rate
            self.readers[k].want(sorted(channels), first, last, self.keep.points((last - first) * rate, width))
        self.keep.name(max((self.sources[k].rate for k in wanted), default=0.0))

    def tick(self) -> None:
        """Called some times per second."""
        if self.look and (found := self.look.take()):
            self._take(found)
        if self.waits() != self._waited:
            self._waited = not self._waited
            self._words()
        new = False
        for k, r in enumerate(self.readers):
            got = r.take()
            if got is not None:
                new = True
                self.data.update({(k, c): trace for c, trace in got.items()})
        if new:
            self.draw()
            self._words()  # they tell the scale of what was drawn
        elif any(r.error for r in self.readers):
            self._words()

    def _words(self) -> None:
        used = list(dict.fromkeys(k for k, _ in self.chosen))
        error = next((r.error for r in self.readers if r.error), "") or "; ".join(self.problems)
        reading = [self.readers[k].share for k in used if self.readers[k].share < 1]
        if error:
            self.status.set("error", error[0].upper() + error[1:] + ".")
        elif self._waited and (reading or self.look and not self.look.done):
            self.status.set("idle", "The signals are read when the recording that runs has ended.")
        elif self.look and not self.look.done and not self.names:
            self.status.set("active", "Looking for signals with this stack ID")
        elif not self.names:
            base = self.page._rec.base if self.page._rec else "this recording"
            where = " or ".join(dict.fromkeys(map(str, self.searched)))
            self.status.set("idle", f"No signals of {base} in {where}. Enter their folder in Settings, General: {SETTING}.")
        elif not used:
            self.status.set("idle", "No signal is chosen.")
        elif reading:
            self.status.set("active", f"Reading the signals: {100 * min(reading):.0f} %")
        else:
            said: dict = {}
            for k in used:
                said.setdefault(self.sources[k].words, []).append(name_of(self.sources[k]))
            words = [w if len(said) == 1 else f"{', '.join(of)}: {w[0].lower()}{w[1:]}" for w, of in said.items()]
            self.status.set("ok" if all(self.sources[k].exact for k in used) else "error", ". ".join([*words, *self._scale_words()]) + ".")

    def _scale_words(self) -> list[str]:
        """What the distance of two signals under each other is."""
        if len(self.chosen) < 2:
            return []
        out = []
        for k, s in enumerate(self.sources):
            height = next((h for (of, c), (_, h) in self.scales.items() if of == k and s.together(c)), 0)
            if height:
                out.append(f"{s.kind}: {height:g} µV from one line to the next")
        if any(not self.sources[k].together(c) for k, c in self.chosen):
            out.append("The others each have a scale of their own" if out else "Each signal has a scale of its own")
        return out

    def images_changed(self) -> None:
        """There are new values of the image traces."""
        if self.sources and self.state["below"] and self._over and not isinstance(self._b(), tuple):
            self.draw()

    def draw(self) -> None:
        chosen, s = self.chosen, self.state
        empty = (np.zeros(0), np.zeros(0))
        kinds = self.page.kinds()
        if s["over_images"] and chosen:
            t, y = self.data.get(chosen[0], empty)
            for (k, kind), p in self.page.plots.items():
                if kind in kinds and k < len(self.images):
                    self._overlay(p).show([(t, y, self._pen(chosen[0]))], self._title(chosen[0]))
        for kind, p in self.plots.items():
            if kind in kinds and (s["below"] or not self.images):
                self._draw_one(kind, p, chosen[0]) if len(chosen) == 1 else self._draw_several(kind, p, chosen)

    def _draw_one(self, kind, p, what) -> None:
        empty = (np.zeros(0), np.zeros(0))
        t, y = self.data.get(what, empty)
        self._no_stack(kind, p)
        p.getPlotItem().getAxis("left").setTicks(None)
        p.setLabel("left", self._title(what))
        self.lines[kind].setPen(self._pen(what))
        self.lines[kind].setData(t, y)
        if np.isfinite(y).any():
            low, high = float(np.nanmin(y)), float(np.nanmax(y))
            room = max(0.05 * (high - low), 1e-9)
            p.setYRange(low - room, high + room, padding=0)
        if not self.state["over_ephys"]:
            return
        b = self._b()
        if isinstance(b, tuple):
            self._overlay(p).show([(*self.data.get(b, empty), self._pen(b, 1))], self._title(b))
        elif b is not None:
            lines = [(*(v if v is not None else np.zeros(0) for v in (c.xData, c.yData)), plot_pen(i))
                     for (k, i, of), c in sorted(self.page.curves.items(), key=lambda x: x[0][:2]) if k == b and of == kind]
            suffix = self.page._rec.movies[b].suffix
            self._overlay(p).show(lines, f"{suffix} {'mean' if kind == 'mean' else 'ΔF/F'}")

    def _no_stack(self, kind, p, keep: int = 0) -> None:
        lines = self.stacks[kind]
        while len(lines) > keep:
            p.removeItem(lines.pop())

    def _draw_several(self, kind, p, chosen) -> None:
        """Under each other. Signals of one kind (electrodes) have one scale, all others are as high as their row."""
        self.lines[kind].setData([], [])
        self._no_stack(kind, p, len(chosen))
        lines = self.stacks[kind]
        while len(lines) < len(chosen):
            line = pg.PlotDataItem()
            line.curve.setSegmentedLineMode("on")
            p.addItem(line, ignoreBounds=True)
            lines.append(line)
        self._measure(chosen)
        empty = (np.zeros(0), np.zeros(0))
        for row, (line, what) in enumerate(zip(lines, chosen)):
            t, y = self.data.get(what, empty)
            middle, height = self.scales.get(what, (0.0, 1.0))
            line.setPen(self._pen(what, row))
            line.setData(t, (y - middle) / height - row)
        n = max(1, len(chosen))
        p.setLabel("left", "")
        p.setYRange(0.6 - n, 0.6, padding=0)
        every = max(1, int(np.ceil(ROW * n / max(1.0, p.getPlotItem().vb.height()))))
        short = p.fontMetrics().elidedText
        p.getPlotItem().getAxis("left").setTicks([[(-row, short(self.sources[k].channels[c][0], QtCore.Qt.TextElideMode.ElideMiddle, 62))
                                                   for row, (k, c) in enumerate(chosen) if row % every == 0]])

    def _measure(self, chosen) -> None:
        """The scale of each signal, from what is on the screen. That of electrodes is the same for all of them, and a single artefact does not
        change it."""
        self.scales, spread = {}, {}
        for what in chosen:
            _, y = self.data.get(what, (None, ()))
            if not np.isfinite(y).any():
                continue
            if self.sources[what[0]].together(what[1]):
                low, middle, high = np.nanpercentile(y, (1, 50, 99))
                spread.setdefault(what[0], []).append(high - low)
                self.scales[what] = (float(middle), 1.0)
            else:
                low, high = float(np.nanmin(y)), float(np.nanmax(y))
                self.scales[what] = ((low + high) / 2, (high - low) / 0.8 or 1.0)
        for k, all_ in spread.items():
            height = nice(1.2 * float(np.median(all_)))
            self.scales.update({what: (middle, height) for what, (middle, _) in self.scales.items()
                                if what[0] == k and self.sources[k].together(what[1])})

    def _pen(self, what, row: int | None = None) -> QtGui.QPen:
        """A light has the colour of its wavelength, a body part that of its mark in the image, all others that of their row. row: None if it is alone."""
        source, channel = self.sources[what[0]], what[1]
        place = source.part.get(channel, row)
        pen = theme.signal_pen((place or 0) % len(theme.SET2))
        if channel in source.nm:
            pen.setColor(QtGui.QColor(wavelength_color(source.nm[channel])))
        elif place is None:
            pen.setColor(QtGui.QColor(theme.current().text2))
        return pen

    def _title(self, channel) -> str:
        name, units = self.sources[channel[0]].channels[channel[1]]
        return f"{name} ({units.replace('uV', 'µV')})" if units else name
