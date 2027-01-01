"""Window of a fiber photometry setup: that of the widefield setups with one camera, whose image shows the ends of the fibers.

What is new: the fibers beside the image, the laser by hand, the pages Traces and Fiber scan, and on the Stim page the protocols as the module opto.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta

import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from ...engine.fiber import stimulation
from ...engine.timing import full_roi
from labstyle import SIZE

from .. import lab_lock, theme
from ..detach import seen
from ..main_window import MainWindow, _MsAxis, _SettingsColumn
from ..regions import go_on
from ..reset_view import ResetView
from . import settings
from .fibers_panel import FibersPanel
from .laser_panel import LaserPanel
from .protocol_page import ProtocolPage
from .scan_page import ScanPage
from .traces_page import TracesPage

UNITS = (("ms", 1e-3), ("s", 1.0), ("min", 60.0))
PAGES = ("Acquire", "Traces", "Ephys", "Record", "Behaviour", "Stim", "VR", "Playback", "Quests", "Fiber scan", "Optics", "Recordings", "Devices", "Settings")
PAGE_ICONS = ("camera", "pulse", "ephys", "channels", "mouse", "lightning", "virtual-reality", "film-strip", "quests", "crosshair", "prism", "clipboard", "plug", "gear")


class DurationField(QtWidgets.QWidget):
    """A number with a unit to choose. value() is in seconds."""

    editingFinished = QtCore.Signal()

    def __init__(self, seconds: float):
        super().__init__()
        self._s = float(seconds)
        self.box = QtWidgets.QDoubleSpinBox()
        self.box.setToolTip("The recording ends by itself after this time")
        self.unit = QtWidgets.QComboBox()
        self.unit.setToolTip("The unit of the duration: milliseconds, seconds or minutes")
        self.unit.setAccessibleName("Unit of the duration")
        for words, s in UNITS:
            self.unit.addItem(words, s)
        self.unit.setCurrentIndex(next((i for i in (2, 1) if round(1000 * self._s) % round(1000 * UNITS[i][1]) == 0), 0))
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(self.box, 1)
        lay.addWidget(self.unit)
        self._show()
        self.unit.currentIndexChanged.connect(self._show)
        self.box.valueChanged.connect(self._typed)
        self.box.editingFinished.connect(self.editingFinished)

    def _show(self, *_):
        s = self.unit.currentData()
        self.box.blockSignals(True)
        self.box.setDecimals(0 if s < 1 else 2)
        self.box.setRange(0.02 / s, 86400 / s)
        self.box.setValue(self._s / s)
        self.box.blockSignals(False)

    def _typed(self, number):
        self._s = float(number * self.unit.currentData())

    def value(self) -> float:
        return self._s

    def setValue(self, seconds: float) -> None:
        self._s = float(seconds)
        self._show()


class FiberWindow(MainWindow):
    PAGES, PAGE_ICONS = PAGES, PAGE_ICONS
    LIVE_TIP = "Live view with the timing of a recording; nothing is saved"
    REGISTER = False
    CHOOSE_SAVED = False
    BRAIN = False
    FILTERS = False

    def __init__(self, engine):
        self._after_live = None  # what was pressed during Live and waits until it has stopped
        self._live_after_scan = False
        self._accepted = False  # the warnings of the protocol, for the recording that is being started
        self._slow_t = 0.0
        self._opto_used = engine.stim.uses("opto")
        super().__init__(engine)
        self.recorded = QtWidgets.QGraphicsRectItem()
        pen = pg.mkPen(theme.current().accent, width=1, style=QtCore.Qt.PenStyle.DashLine)
        self.recorded.setPen(pen)
        self.recorded.hide()
        self.panels[self.ref].vb.addItem(self.recorded, ignoreBounds=True)
        self.traces_page.aligned.redraw()
        self._protocol_changed()

    # ------------------------------------------------------------------ building
    def _build_timing(self):
        a = self.cfg["acquisition"]
        v = self._group("Imaging timing").body

        def number(value, lo, hi, suffix, tip):
            w = QtWidgets.QDoubleSpinBox()
            w.setRange(lo, hi)
            w.setDecimals(3)
            w.setSuffix(suffix)
            w.setValue(value)
            w.setToolTip(tip)
            w.setFixedHeight(SIZE["control_height"])
            w.editingFinished.connect(self._timing_changed)
            return w
        self.exp = number(a["exposure_ms"], 0.01, 2000, " ms", "Exposure of every frame")
        self.fps = number(a["fps"], 0.1, 5000, " Hz", "Frames per second. A frame has to hold the exposure, the readout and a laser pulse.")
        self.binning = QtWidgets.QComboBox()
        self.binning.setToolTip("2 x 2 joins four pixels to one: brighter and smaller files, but less sharp")
        for b in (1, 2, 4):
            self.binning.addItem(f"{b} x {b}", b)
        self.binning.setCurrentIndex([1, 2, 4].index(int(a["binning"])))
        self.binning.currentIndexChanged.connect(self._timing_changed)
        v.addLayout(theme.side_by_side(theme.form_field("Exposure", self.exp), theme.form_field("Frame rate", self.fps),
                                       theme.form_field("Binning", self.binning), (self._device_menu(), 0)))
        self.timing_text = theme.ElidedLabel()
        v.addWidget(self.timing_text)
        self.pulse_text = theme.ElidedLabel()
        v.addWidget(self.pulse_text)
        self.timing_status = theme.StatusList(short=True)
        v.addWidget(self.timing_status)
        self.diag = pg.PlotWidget(axisItems={"bottom": _MsAxis()})
        self.diag.setFixedHeight(_SettingsColumn.DIAGRAM[1])
        self.left_scroll.diagram = self.diag
        self.diag.hideAxis("left")
        self.diag.setMouseEnabled(x=True, y=False)
        self.reset_diag = ResetView(self._whole_diagram)
        self.reset_diag.add(self.diag)
        v.addWidget(self.diag)

    def _build_channels(self):
        """There is one camera and one light: here is the laser instead."""
        self.laser_panel = LaserPanel(self.engine)
        self.laser_panel.problem.connect(self._problem)
        self.laser_panel.choice_wanted.connect(lambda: self._choose_device(("hardware", "laser")))
        self.left.addWidget(self.laser_panel)
        self.laser_panel.setVisible(self.engine.has_opto)

    def _build_roi(self):
        super()._build_roi()
        self.whole = QtWidgets.QCheckBox("Live view of the whole sensor")
        self.whole.setToolTip("To line up the fibers. The dashed rectangle is the region that a recording has.")
        self.whole.toggled.connect(self._whole_changed)
        self.roi_label.window()  # its panel is the last one of the column
        self.left.itemAt(self.left.count() - 1).widget().body.addWidget(self.whole)

    def _build_recording(self):
        super()._build_recording()
        self.folder.setToolTip(self._save_folder_tip(".tif", "_config.h5, _aux.h5"))
        lab_lock.folder(self.cfg, self.folder)
        old = self.duration
        self.duration = DurationField(self.cfg["acquisition"]["duration_s"])
        self.duration.setFixedHeight(SIZE["control_height"])
        self.duration.editingFinished.connect(self._update_timing)
        self.duration.unit.currentIndexChanged.connect(self._update_timing)
        old.parentWidget().layout().replaceWidget(old, self.duration)
        old.hide()
        old.deleteLater()
        self.protocol_words = theme.ElidedLabel(kind="numbers")
        self.protocol_btn = QtWidgets.QPushButton("Choose")
        self.protocol_btn.setToolTip("To the protocols on the Stimulation page")
        self.protocol_btn.clicked.connect(self._to_protocols)
        self.until = theme.ElidedLabel()
        self.trial_words = theme.Status(short=True)
        self.trial_words.hide()
        body = self.left.itemAt(self.left.count() - 1).widget().body
        # one line each: the whole column has to be in view on a 1080p screen
        line = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(line)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        row.addWidget(theme.label("Stimulation"))
        row.addWidget(self.protocol_words, 1)
        row.addWidget(self.trial_words, 1)  # in place of the protocol while it runs
        row.addWidget(self.protocol_btn)
        body.insertWidget(body.indexOf(self.note_field), line)
        self.engine.has_opto or line.hide()
        size = QtWidgets.QHBoxLayout()
        size.setSpacing(SIZE["gap"])
        at = body.indexOf(self.size_label)
        body.insertLayout(at, size)
        size.addWidget(self.size_label, 3)
        size.addWidget(self.until, 2)

    def _build_beside_images(self, images):
        self.fibers_panel = FibersPanel(self.engine, self.panels[self.ref])
        self.fibers_panel.changed.connect(self._fibers_changed)
        self.fibers_panel.colors_changed.connect(self._colors_changed)
        self.fibers_panel.problem.connect(self._problem)
        images.add(self.fibers_panel, 310)

    def _build_more_pages(self):
        self.traces_page = TracesPage(self.engine)
        self.traces_page.color_picked.connect(self.fibers_panel.set_color)
        self.traces_page.fibers_wanted.connect(lambda: self.show_page("Acquire"))
        self.pages.addWidget(self.traces_page)

    def _opto_view(self):
        if not self.engine.has_opto:
            return None
        self.protocol_page = ProtocolPage(self.engine)
        self.protocol_page.changed.connect(self._protocol_changed)
        return self.protocol_page

    def _to_protocols(self, _checked=False):
        self.stim.select("opto")
        self.show_page("Stim")

    def _build_calibration(self):
        self.scan_page = ScanPage(self.engine)
        self.scan_page.find_wanted.connect(self._find_fibers)
        self.scan_page.problem.connect(self._problem)
        self.scan_page.image.color_chosen.connect(self._color_chosen)
        self.pages.addWidget(self.scan_page)

    def _settings_page(self):
        return super()._settings_page(sections=settings.sections(self.cfg), check=settings.check, on_applied=self._settings_applied)

    # ------------------------------------------------------------------ settings → params
    def _params(self):
        a = self.cfg["acquisition"]
        a["exposure_ms"], a["binning"] = self.exp.value(), self.binning.currentData()
        if not self.engine.camera_timed:
            a["fps"] = self.fps.value()
        a["duration_s"] = self.duration.value()
        if a.get("roi"):
            a["roi"] = self.engine.roi_from_drawing(*a["roi"], binning=a["binning"]).as_list()
        self._folders_changed()
        return self.engine.params()

    def _show_timing_fields(self, params, sched):
        own = self.engine.camera_timed
        self.fps.setReadOnly(own)
        self.fps.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons if own
                                  else QtWidgets.QAbstractSpinBox.ButtonSymbols.UpDownArrows)
        if own:
            self.fps.blockSignals(True)
            self.fps.setValue(sched.fps)
            self.fps.blockSignals(False)
            self.fps.setToolTip("The camera runs at its own rate: as fast as the exposure allows")
            self.pulse_text.setText("The camera starts its frames itself: no laser pulses between them", self.engine.NO_PULSES)
        elif sched.errors or not self.engine.has_opto:
            self.pulse_text.setText("")
        else:
            wrong = stimulation.problems(sched, self.cfg)
            self.pulse_text.setText(wrong[0] if wrong else stimulation.budget(sched, self.cfg))
        self.pulse_text.setVisible(bool(self.pulse_text.text()))
        self.timing_text.setVisible(self.pulse_text.isHidden())  # one line, so that the column stays in view

    @property
    def _timing_shown(self):
        s = self._sched
        return self.binning.currentData(), s and (s.cycle_ticks, s.exposure_ticks)

    def _timing_changed(self, *_):
        before = self._timing_shown
        self._update_timing()
        if before != self._timing_shown:
            self.fibers_panel.show_fibers()  # their place on the screen depends on the binning
            self._restart_live_if_running()

    def _update_timing(self):
        super()._update_timing()
        if hasattr(self, "whole"):
            self._show_region()
        if self._stimulates() and not self._in_check:
            self._in_check = True
            self.protocol_page.check()
            self._in_check = False

    _in_check = False

    def _duration_s(self) -> float:
        return self.protocol_page.expected_s() if self._stimulates() else self.duration.value()

    def _protocol_changed(self):
        page = getattr(self, "protocol_page", None)
        if page is None or not hasattr(self, "protocol_words"):
            return  # the window is still being built
        self.protocol_words.setText(page.words() if self._opto_used else "Opto left out on the Stimulation page")
        self.duration.setVisible(not self._stimulates())
        self.duration.parentWidget().setVisible(not self._stimulates())
        self._show_until()
        if not self._in_check:
            self._in_check = True
            self._update_timing()
            self._in_check = False

    def _show_until(self):
        """How long the recording takes and when it ends."""
        if self.engine.state == "recording" and self.engine.job and self._rec_t0:
            job = self.engine.job
            s, end, words = job["duration_s"], datetime.fromtimestamp(self._rec_t0 + job["duration_s"]), "ends at"
        else:
            s, words = self._duration_s(), "until"
            end = datetime.now() + timedelta(seconds=s)
        about = "About " if words == "until" and self._stimulates() else ""
        self.until.setText(f"{about}{f'{s:.1f} s' if s < 120 else f'{s / 60:.1f} min'}, {words} {end:%H:%M}")

    def _stimulates(self) -> bool:
        """The next recording has a protocol."""
        page = getattr(self, "protocol_page", None)
        return page is not None and page.stimulates and self._opto_used

    # ------------------------------------------------------------------ fibers
    def _fibers_changed(self):
        self.traces_page.set_rois(self.engine.fibers)
        if self._pages_built():
            self.protocol_page.fibers_changed()

    def _pages_built(self) -> bool:
        return getattr(self, "protocol_page", None) is not None

    def _colors_changed(self):
        self.traces_page.set_colors(self.engine.fibers)

    def _draw_traces(self):
        """The small plot of the Acquire page: the last frames of every fiber."""
        page, curves = self.traces_page, self._trace_curves
        n = min(page.samples.value(), len(page.numbers))
        for i in list(curves):
            if i >= len(page.rois):
                self.traces.removeItem(curves.pop(i))
        for i, r in enumerate(page.rois):
            if i not in curves:
                curves[i] = self.traces.plot(antialias=False)
            curves[i].setPen(page.curves[i].opts["pen"])
            curves[i].setData(page.numbers[len(page.numbers) - n:], page.means[len(page.means) - n:, i])
            curves[i].setVisible(r.name not in page.hidden)

    def _apply_show(self):
        curves, self._trace_curves = self._trace_curves, {}  # they are those of the fibers, not of the channels
        super()._apply_show()
        self._trace_curves = curves

    # ------------------------------------------------------------------ live view, whole sensor
    def _whole_now(self) -> bool:
        return self.whole.isChecked() and self.engine.state not in ("recording", "calibrating", "starting") and self._after_live is None

    def _show_region(self):
        """The recorded region fills the view, or is a dashed rectangle on the whole sensor."""
        roi = self.cfg["acquisition"].get("roi") or full_roi(self.engine.sensor).as_list()
        whole = self._whole_now()
        self.panels[self.ref].set_region(None if whole else roi)
        if hasattr(self, "recorded"):
            self.recorded.setRect(*roi)
            self.recorded.setVisible(whole)

    def _whole_changed(self, _on):
        self._show_region()
        self._restart_live_if_running()

    def _live_region(self):
        if self.engine.state == "live" and self.whole.isChecked():
            return full_roi(self.engine.sensor).as_list(), self.cfg["acquisition"]["binning"]
        return super()._live_region()

    def _live(self):
        if not self.whole.isChecked():
            return super()._live()
        self._clear_name()
        self.recording = ""
        try:
            self._update_timing()
            self.engine.start_full_frame()
        except Exception as error:
            self._error(error)

    # ------------------------------------------------------------------ fiber scan
    def _find_fibers(self):
        self._update_timing()
        self._live_after_scan = self.engine.state == "live"
        if self.engine.state == "live":
            self._after_live = self._start_scan
            self.engine.stop()
        else:
            self._start_scan()

    def _start_scan(self):
        try:
            self.engine.run_fiber_scan()
            self._show_region()
        except Exception as error:
            self._error(f"Find fibers: {error}")
            self._scan_over()

    def _calibration_ended(self):
        e = self.engine
        if e.scan is not None and not e.scan.result["finished"] and "Stop was pressed" not in e.scan.result["message"]:
            self._problem(f"Fiber scan: {e.scan.result['message']}")
        if e.fiber_volts() and e.scan is not None and e.scan.result["finished"]:
            self.fibers_panel.lock_for_scan()
        self.protocol_page.check()
        self._scan_over()

    def _scan_over(self):
        if self._live_after_scan:
            self._live_after_scan, self._live_pending = False, True
            QtCore.QTimer.singleShot(300, self, self._live_again)

    # ------------------------------------------------------------------ recording
    def _record(self, _checked=False, *, asked=False, stack=None):
        if not self._accepted and not self._protocol_accepted(ask=stack is None):
            return
        self._accepted = True  # once for this recording: from Live it comes here twice
        super()._record(asked=asked, stack=stack)
        self._accepted = bool(self._record_pending)
        self._show_region()

    def nothing_waits(self):
        super().nothing_waits()
        self._after_live, self._live_after_scan, self._accepted = None, False, False

    def _protocol_accepted(self, ask: bool = True) -> bool:
        """ask=False: the ephys on the other computer has started already, so no question may hold the images up."""
        self._look_at_use()
        if not self._stimulates():
            return True
        page = self.protocol_page
        page.check()
        if ask and (page.modified or not page.name):
            self._error("The protocol has changes that are not saved. Save it on the Stimulation page first.")
        elif page.errors:
            self._error("The protocol cannot run: " + " ".join(page.errors))
        else:
            return not ask or not page.warnings or go_on(self, "Protocol", "\n".join(page.warnings), "Record anyway")
        return False

    def _start_recording(self, stack):
        if self._stimulates():
            return self.engine.start_protocol(self.protocol_page.read(), notes=self.note(), stack=stack)
        self._params()
        return self.engine.start_recording(duration_s=self.duration.value(), notes=self.note(), stack=stack)

    def _fixed_while_recording(self):
        return self.exp, self.fps, self.binning, self.draw_btn, self.duration, self.whole

    # ------------------------------------------------------------------ timer
    def _frame_shown(self, i, frame, roi, binning, info):
        if self._pages_built():
            self.scan_page.show_frame(frame, roi, binning, info)

    def _tick(self):
        super()._tick()
        e = self.engine
        self.traces_page.add(*e.new_samples(), e.new_stim_events(), draw=e.state != "recording" or self.live_view.due("fibers"))
        if self._after_live is not None and e.state == "idle":
            what, self._after_live = self._after_live, None
            what()
        now = time.monotonic()
        if now - self._slow_t < 0.12:
            return
        self._slow_t = now
        busy = e.state in ("recording", "calibrating", "starting")
        self._look_at_use()
        self.fibers_panel.set_running(busy)
        self.laser_panel.update_state()
        self._show_until()
        words = e.trial_words()
        self.trial_words.setVisible(bool(words))
        self.protocol_words.setVisible(not words)
        if words:
            self.trial_words.set("error" if e.stim_error else "active", words)
        if self._pages_built():
            self.protocol_page.setEnabled(not busy and self._opto_used)
            if seen(self.scan_page):
                self.scan_page.update_state()

    def _look_at_use(self):
        """Opto was used or left out on the Stim page: that changes what the next recording does."""
        used = self.engine.stim.uses("opto")
        if used != self._opto_used:
            self._opto_used = used
            self._protocol_changed()

    def _stim_rows(self):
        """The plot of the fibers counts frames, not seconds."""
        s = self._frame_s()
        return [r._replace(on=r.on / s + 1, off=r.off / s + 1) for r in super()._stim_rows()]

    def _update_colors(self):
        super()._update_colors()
        if self._pages_built():
            self.scan_page.image.set_channel(self.panels[self.ref].channel, theme.channel_color(self.cfg, self.panels[self.ref].channel))

    def _update_header(self, state):
        super()._update_header(state)
        if state == "calibrating":
            self._show_state("active", "Fiber scan, not saving")

    def _settings_applied(self, changed) -> None:
        if "fiber" not in changed:
            return
        self.traces_page.aligned.use_settings()
        self.fibers_panel.folder_changed()
        if self._pages_built():
            self.protocol_page.folder_changed()
        self._update_timing()
