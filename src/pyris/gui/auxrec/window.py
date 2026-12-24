"""The window of the auxiliary recorder: the signals of all channels, and whether they are being saved.

It listens as soon as the board is there. A recording starts and ends with the shutter signal, never with a button.
"""

from __future__ import annotations

import pyqtgraph as pg
from PySide6 import QtWidgets

from labstyle import SIZE, plot_pen, set_kind

from ...drivers import choices
from ...engine.auxrec.settings import LONGEST_S, check
from .. import theme
from ..detach import seen
from ..follower_window import FollowerWindow
from ..settings_page import RESTART, SettingsPage, _Field as F
from .channels_page import ChannelsPage

PAGES = ("Record", "Channels", "Log", "Settings")
PAGE_ICONS = ("time-series", "plug", "clipboard", "gear")


def sections(cfg: dict) -> list[tuple]:
    return [
        ("General", ("file_prefix", "current_stack_id_file", "min_free_disk_gb"), RESTART, [
            F(("current_stack_id_file",), "File with the stack ID, written by the leader",
              tip="The computer that starts the recordings writes it before the shutter signal rises. Usually on the NAS."),
            F(("file_prefix",), "File name prefix"),
            F(("min_free_disk_gb",), "Tell when less is free on disk", "float", lo=0, hi=100000, decimals=0, suffix=" GB")]),
        ("Board", ("hardware", "analog_in"), RESTART, [
            F(("hardware", "analog_in"), "Board", "choice", choices("analog_in")),
            F(("analog_in", "device"), "Name in NI MAX"),
            F(("analog_in", "sample_rate_hz"), "Sampling rate per channel", "float", lo=1, hi=1e6, suffix=" Hz"),
            F(("analog_in", "range_v"), "Input range (plus and minus)", "float", lo=0.1, hi=10, suffix=" V"),
            F(("analog_in", "terminal"), "Wiring of the inputs", "choice",
              [("RSE", "Against ground (RSE)"), ("NRSE", "Against AI SENSE (NRSE)"), ("DIFF", "Differential"),
               ("DEFAULT", "Default of the board")]),
            F(("analog_in", "buffer_s"), "Memory of the driver", "float", lo=1, hi=600, decimals=0, suffix=" s")])]


class AuxRecWindow(FollowerWindow):
    PAGES, PAGE_ICONS = PAGES, PAGE_ICONS
    FOOTER = (("Board", "f_board"), ("Rate per channel", "f_rate"), ("Disk free", "f_disk"))
    NOT_CONNECTED = "Board not connected"

    def __init__(self, engine):
        super().__init__(engine)
        self.resize(1400, 900)
        self.record_page = page = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        side = QtWidgets.QWidget()
        side.setFixedWidth(440)
        self.left = QtWidgets.QVBoxLayout(side)
        self.left.setContentsMargins(0, 0, 0, 0)
        self.left.setSpacing(SIZE["gap"])
        self._build_recording()
        self._build_list()
        row.addWidget(side)
        row.addWidget(self._build_signals(), 1)
        self.log_view = QtWidgets.QPlainTextEdit(readOnly=True)
        set_kind(self.log_view, "log")
        for w in (page, ChannelsPage(engine), self.log_view, SettingsPage(engine, sections=sections(self.cfg), check=check)):
            self.pages.addWidget(w)
        self.nav.currentRowChanged.connect(self._page_changed)
        self.outer.addWidget(self._build_footer())
        self._start()

    # ------------------------------------------------------------------ parts of the window
    def _build_recording(self):
        g = self._group("Recording")
        r = self.cfg["recorder"]
        self.trigger_state = theme.Status("idle", "")
        self.leader_state = theme.Status("idle", "")
        g.body.addWidget(self.trigger_state)
        g.body.addWidget(self.leader_state)
        cells = []
        for key, words in (("pre_s", "Before the signal"), ("post_s", "After the signal")):
            box = QtWidgets.QDoubleSpinBox()
            box.setRange(0, LONGEST_S)
            box.setSingleStep(0.5)
            box.setSuffix(" s")
            box.setValue(float(r[key]))
            box.valueChanged.connect(lambda v, key=key: r.update({key: v}))
            setattr(self, key, box)
            cells.append(theme.form_field(words, box))
        g.body.addLayout(theme.side_by_side(*cells))
        g.body.addWidget(self._folder_field())

    def _build_signals(self):
        g = theme.Panel("Signals")
        top = QtWidgets.QHBoxLayout()
        top.addWidget(theme.label("Volts, newest at the right"))
        top.addStretch(1)
        top.addWidget(theme.label("Show the last"))
        self.seconds = QtWidgets.QDoubleSpinBox()
        self.seconds.setRange(1, 60)
        self.seconds.setDecimals(0)
        self.seconds.setSuffix(" s")
        self.seconds.setValue(float(self.cfg["display"]["seconds"]))
        self.seconds.valueChanged.connect(lambda v: self.cfg["display"].update(seconds=v))
        top.addWidget(self.seconds)
        g.body.addLayout(top)
        self.graphs = pg.GraphicsLayoutWidget()
        self.lines = []
        for k, c in enumerate(self.cfg["channels"]):
            p = self.graphs.addPlot(row=2 * k + 1, col=0)
            self.graphs.addLabel(c["name"], row=2 * k, col=0, justify="left")
            p.setMouseEnabled(x=False, y=False)
            p.setMenuEnabled(False)
            p.hideButtons()
            p.getAxis("left").setWidth(48)
            p.getAxis("left").setStyle(maxTickLevel=0)
            if k < len(self.cfg["channels"]) - 1:
                p.hideAxis("bottom")
            else:
                p.setLabel("bottom", "Time (s)")
            line = p.plot(pen=plot_pen(k), skipFiniteCheck=True)
            line.setDownsampling(auto=True, method="peak")
            self.lines.append((p, line))
        g.body.addWidget(self.graphs, 1)
        return g

    # ------------------------------------------------------------------ display
    def _draw(self, busy):
        name, limit = self.cfg["trigger"]["channel"], float(self.cfg["trigger"]["threshold_v"])
        t, v = self.engine.latest(self.seconds.value()) if busy else ((), ())
        if not len(t):
            self.trigger_state.set("idle", f"{name}: not watched")
            return
        k = [c["name"] for c in self.cfg["channels"]].index(name)
        high = v[-1, k] > limit
        self.trigger_state.set("active" if high else "idle", f"{name}: {'high' if high else 'low'}")
        if not seen(self.record_page):
            return
        for c, (plot, line) in enumerate(self.lines):
            line.setData(t, v[:, c])
            low, top = float(v[:, c].min()), float(v[:, c].max())
            room = max(0.05 * (top - low), 0.05)  # noise of a signal that stands still is not blown up
            plot.setXRange(-self.seconds.value(), 0, padding=0)
            plot.setYRange(low - room, top + room, padding=0)

    def _show_slow(self):
        e = self.engine
        self.leader_state.set(*e.leader_state())
        self.f_board.setText(e.label or "–")
        self.f_rate.setText(f"{e.rate:,.0f} Hz")
        super()._show_slow()

    def _saved_now(self):
        return self.engine.current_name(), f"{self.engine.saved_s:.1f} s saved", self.engine.saved_s
