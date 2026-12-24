"""The window of the eye tracker: the image with the pupil and the whisker pad in it, their course, and whether it is saved."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, plot_pen, set_kind

from ...drivers import choices
from ...engine.eyetracker.settings import check
from .. import theme
from ..detach import seen
from ..follower_window import FollowerWindow
from ..image_panel import ImagePanel
from ..settings_page import RESTART, SettingsPage, _Field as F

REGIONS = (("image", "Saved image", "Whole image"), ("pupil", "Search for the pupil", "Whole image"),
           ("pad", "Whisker pad", "Not followed"))
TRACES = (("Pupil diameter (px)", (3,)), ("Pupil position, x and y (px from the middle value)", (1, 2)),
          ("Whisker pad, x and y (px from the reference)", (4, 5)))


def sections(cfg: dict) -> list[tuple]:
    return [
        ("General", ("file_prefix", "current_stack_id_file", "min_free_disk_gb", "eye"), RESTART, [
            F(("current_stack_id_file",), "File with the stack ID, written by the leader",
              tip="The computer that starts the recordings writes it before the shutter signal rises. Usually on the NAS."),
            F(("file_prefix",), "File name prefix"),
            F(("eye",), "Eye", "choice", [("left", "Left (.eye)"), ("right", "Right (.eyeR)")]),
            F(("min_free_disk_gb",), "Tell when less is free on disk", "float", lo=0, hi=100000, decimals=0, suffix=" GB")]),
        ("Camera", ("hardware", "camera"), RESTART, [
            F(("hardware", "eye_camera"), "Camera", "choice", choices("eye_camera")),
            F(("camera", "name"), "Name in NI MAX"),
            F(("camera", "exposure_attribute"), "Attribute of the exposure time", tip="NI MAX, Camera Attributes"),
            F(("camera", "exposure_unit_ms"), "One unit of it", "float", lo=1e-6, hi=1e6, decimals=6, suffix=" ms"),
            F(("camera", "buffers"), "Memory of the driver", "int", lo=2, hi=10000, suffix=" images")]),
        ("Shutter signal", ("hardware", "trigger"), RESTART, [
            F(("hardware", "trigger_in"), "Read by", "choice", choices("trigger_in")),
            F(("trigger", "device"), "Board, name in NI MAX"),
            F(("trigger", "line"), "Digital input")])]


class EyeTrackerWindow(FollowerWindow):
    PAGES = ("Record", "Log", "Settings")
    PAGE_ICONS = ("time-series", "clipboard", "gear")
    FOOTER = (("Camera", "f_camera"), ("Images per second", "f_rate"), ("Images lost", "f_lost"), ("Disk free", "f_disk"))
    NOT_CONNECTED = "Camera or shutter signal not connected"
    DRAWN_S = 0.05

    def __init__(self, engine):
        super().__init__(engine)
        self.resize(1500, 1000)
        self._drawing = ""  # the region that is being drawn
        self._sensor = None
        self._changing = False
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
        self._build_tracking()
        self._build_list()
        row.addWidget(side)
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(SIZE["gap"])
        right.addWidget(self._build_image(), 1)
        right.addWidget(self._build_traces(), 1)
        row.addLayout(right, 1)
        self.log_view = QtWidgets.QPlainTextEdit(readOnly=True)
        set_kind(self.log_view, "log")
        for w in (page, self.log_view, SettingsPage(engine, sections=sections(self.cfg), check=check)):
            self.pages.addWidget(w)
        self.nav.currentRowChanged.connect(self._page_changed)
        self.outer.addWidget(self._build_footer())
        self._show_regions()
        self._start()

    # ------------------------------------------------------------------ parts of the window
    def _build_recording(self):
        g = self._group("Recording")
        self.trigger_state = theme.Status("idle", "")
        self.leader_state = theme.Status("idle", "")
        g.body.addWidget(self.trigger_state)
        g.body.addWidget(self.leader_state)
        self.what = QtWidgets.QComboBox()
        self.what.addItem("All images, with the values of each", "all")
        self.what.addItem("Values of all images, and a few images as a check", "check")
        self.what.setCurrentIndex(self.what.findData(self.cfg["save"]["images"]))
        self.what.currentIndexChanged.connect(self._what_changed)
        g.body.addWidget(theme.form_field("What is saved", self.what))
        self.what_note = theme.Status()
        g.body.addWidget(self.what_note)
        g.body.addWidget(self._folder_field())
        self._show_what()

    def _build_tracking(self):
        g = self._group("Pupil and whisker pad")
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(SIZE["gap"])
        grid.setColumnStretch(1, 1)
        self.region_rows = {}
        for r, (key, words, _none) in enumerate(REGIONS):
            value = theme.label("", "numbers")
            draw, clear = QtWidgets.QPushButton("Draw"), QtWidgets.QPushButton()
            draw.setToolTip(f"{words}: drag a rectangle on the image")
            clear.setIcon(icon("x"))
            clear.setAccessibleName(f"{words}: remove the region")
            clear.setToolTip(f"Remove the region: {_none.lower()}")
            draw.clicked.connect(lambda _=False, k=key: self._draw_region(k))
            clear.clicked.connect(lambda _=False, k=key: self._set_region(k, None))
            for c, w in enumerate((theme.label(words), value, draw, clear)):
                grid.addWidget(w, r, c)
            self.region_rows[key] = value, draw, clear
        g.body.addLayout(grid)
        self.reference = QtWidgets.QPushButton("Take the pad's present place as reference")
        self.reference.setToolTip("The position of the whisker pad is measured from here. Also done when its region is drawn.")
        self.reference.clicked.connect(lambda: self._try(self.engine.take_reference))
        g.body.addWidget(self.reference)
        t = self.cfg["tracker"]
        self.numbers = {}
        for key, lo, hi, suffix, tip in (
                ("min_diameter", 4, 1000, " px", "Set it above the size of the reflections of lamps in the eye"),
                ("max_diameter", 5, 2000, " px", ""), ("min_contrast", 1, 255, "", "Brightness of the pupil above its surround")):
            box = QtWidgets.QDoubleSpinBox()
            box.setRange(lo, hi)
            box.setDecimals(0)
            box.setSuffix(suffix)
            box.setToolTip(tip)
            box.setValue(float(t[key]))
            box.valueChanged.connect(lambda v, k=key: self._number(k, v))
            self.numbers[key] = box
        self.exposure = QtWidgets.QDoubleSpinBox()
        self.exposure.setRange(0, 10000)
        self.exposure.setSuffix(" ms")
        self.exposure.setSpecialValueText("As in the camera")
        self.exposure.setKeyboardTracking(False)
        self.exposure.setValue(float(self.cfg["exposure_ms"]))
        self.exposure.valueChanged.connect(self._exposure_changed)
        n = self.numbers
        g.body.addLayout(theme.side_by_side(theme.form_field("Smallest pupil", n["min_diameter"]),
                                            theme.form_field("Largest pupil", n["max_diameter"])))
        g.body.addLayout(theme.side_by_side(theme.form_field("Least contrast", n["min_contrast"]),
                                            theme.form_field("Exposure time", self.exposure)))

    def _build_image(self):
        g = theme.Panel("Eye")
        self.image = ImagePanel("Camera", (640, 480), vertical_lut=True)
        self.image.detachable = False  # the whole panel is
        self.image.roi_drawn.connect(self._region_drawn)
        g.body.addWidget(self.image)
        self.boxes = {}
        for k, (key, words, _none) in enumerate(REGIONS):
            box = QtWidgets.QGraphicsRectItem()
            box.setPen(pg.mkPen(theme.SET2[k], width=1.5, style=QtCore.Qt.PenStyle.DashLine))
            label = pg.TextItem(words, color=theme.SET2[k], anchor=(0, 1))
            for item in (box, label):
                item.hide()
                self.image.vb.addItem(item, ignoreBounds=True)
            self.boxes[key] = box, label
        self.pupil = QtWidgets.QGraphicsEllipseItem()
        self.pupil.setPen(pg.mkPen(theme.current().accent, width=2))
        self.middle = pg.ScatterPlotItem(size=11, symbol="+", pen=pg.mkPen(theme.current().accent, width=1.5))
        self.pad = pg.ScatterPlotItem(size=12, symbol="x", pen=pg.mkPen(theme.SET2[2], width=2))
        for item in (self.pupil, self.middle, self.pad):
            self.image.vb.addItem(item, ignoreBounds=True)
        return g

    def _build_traces(self):
        g = theme.Panel("Values")
        top = QtWidgets.QHBoxLayout()
        self.now = theme.label("", "numbers")
        top.addWidget(self.now, 1)
        top.addWidget(theme.label("Show the last"))
        self.seconds = QtWidgets.QDoubleSpinBox()
        self.seconds.setRange(1, 120)
        self.seconds.setDecimals(0)
        self.seconds.setSuffix(" s")
        self.seconds.setValue(float(self.cfg["display"]["seconds"]))
        self.seconds.valueChanged.connect(lambda v: self.cfg["display"].update(seconds=v))
        top.addWidget(self.seconds)
        g.body.addLayout(top)
        graphs = pg.GraphicsLayoutWidget()
        graphs.ci.layout.setSpacing(2)
        self.lines = []
        for k, (words, columns) in enumerate(TRACES):
            graphs.addLabel(words, row=2 * k, col=0, justify="left")
            p = graphs.addPlot(row=2 * k + 1, col=0)
            p.setMouseEnabled(x=False, y=False)
            p.setMenuEnabled(False)
            p.hideButtons()
            p.getAxis("left").setWidth(48)
            p.getAxis("left").setStyle(maxTickLevel=0)
            if k < len(TRACES) - 1:
                p.hideAxis("bottom")
            else:
                p.setLabel("bottom", "Time (s)")
            self.lines.append((p, columns, [theme.add_trace(p, plot_pen(c)) for c in range(len(columns))]))
        g.body.addWidget(graphs, 1)
        return g

    # ------------------------------------------------------------------ what the user does
    def _try(self, do, *args):
        try:
            do(*args)
        except Exception as error:
            self._problem(error)

    def _what_changed(self):
        self.cfg["save"]["images"] = self.what.currentData()
        self._show_what()

    def _show_what(self):
        check_only = self.cfg["save"]["images"] == "check"
        self.what_note.setVisible(check_only)
        self.what_note.set("warning", f"One image every {float(self.cfg['save']['check_every_s']):g} s is kept. The pupil cannot be "
                                      "measured again later.")

    def _number(self, key, value):
        if self._changing:
            return
        before = self.cfg["tracker"][key]
        self.cfg["tracker"][key] = value
        try:
            self.engine.settings_changed()
        except ValueError as error:
            self.cfg["tracker"][key] = before
            self._changing = True
            self.numbers[key].setValue(float(before))
            self._changing = False
            self._flash(str(error))

    def _exposure_changed(self, ms):
        if self._changing:
            return
        if not ms or self.engine.camera is None:
            self.cfg["exposure_ms"] = ms  # at the next start
            return
        self._changing = True
        try:
            self.exposure.setValue(self.engine.set_exposure(ms))
        except Exception as error:
            self._problem(f"The exposure time could not be set: {error}")
        finally:
            self._changing = False

    def _draw_region(self, key):
        again = self._drawing == key
        self._stop_drawing()
        if not again:
            self._drawing = key
            self.region_rows[key][1].setText("Cancel")
            self.image.start_drawing("rect")
            self._flash("Drag a rectangle on the image.")

    def _stop_drawing(self):
        if self._drawing:
            self.region_rows[self._drawing][1].setText("Draw")
        self._drawing = ""
        self.image.stop_drawing()

    def _region_drawn(self, _shape, x0, y0, x1, y1):
        key = self._drawing
        self._stop_drawing()
        if key:
            self._set_region(key, [min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)])

    def _set_region(self, key, region):
        try:
            self.engine.set_region(key, region)
        except (ValueError, RuntimeError) as error:
            self._flash(str(error))
        self._show_regions()

    def _show_regions(self):
        for key, _words, none in REGIONS:
            region = self.cfg["regions"][key]
            value, _draw, _clear = self.region_rows[key]
            value.setText("{2} x {3} px at {0}, {1}".format(*region) if region else none)
            for item in self.boxes[key]:
                item.setVisible(region is not None)
            if region:
                self.boxes[key][0].setRect(*region)
                self.boxes[key][1].setPos(region[0], region[1])

    # ------------------------------------------------------------------ display
    def _draw(self, busy):
        e = self.engine
        recording = e.state == "recording"
        self.trigger_state.set(*(("active", "Shutter signal: high") if e.high else ("idle", "Shutter signal: low")) if busy
                               else ("idle", "Shutter signal: not watched"))
        if recording and self._drawing:
            self._stop_drawing()
        for key, (_value, draw, clear) in self.region_rows.items():
            draw.setEnabled(busy and not recording)
            clear.setEnabled(not recording and self.cfg["regions"][key] is not None)
        self.reference.setEnabled(busy and not recording and self.cfg["regions"]["pad"] is not None)
        for w in (self.what, self.exposure, *self.numbers.values()):
            w.setEnabled(not recording)
        got = e.latest() if busy else None
        if got is None or not seen(self.record_page):
            return
        image, pupil, pad = got
        h, w = image.shape
        if (w, h) != self._sensor:
            self._sensor = w, h
            self.image.set_sensor_size(w, h)
        self.image.show_frame(image, (0, 0, w, h), 1)
        self.pupil.setVisible(pupil.found)
        if pupil.found:  # x and y are the middle of a pixel, drawn half a pixel from its corner
            d = pupil.diameter
            self.pupil.setRect(pupil.x + 0.5 - d / 2, pupil.y + 0.5 - d / 2, d, d)
        self.middle.setData(*(([pupil.x + 0.5], [pupil.y + 0.5]) if pupil.found else ([], [])))
        self.pad.setData(*(([pad.x + 0.5], [pad.y + 0.5]) if np.isfinite(pad.x) else ([], [])))
        self.now.setText(f"Pupil {pupil.diameter:.1f} px at {pupil.x:.1f}, {pupil.y:.1f}" if pupil.found else "No pupil found")
        self._draw_traces(e.values(self.seconds.value()))

    def _draw_traces(self, v):
        pad = self.cfg["regions"]["pad"]
        for plot, columns, lines in self.lines:
            y = v[:, columns]
            if columns == (1, 2) and np.isfinite(y).any():
                y = y - np.nanmedian(y, axis=0)
            elif columns == (4, 5) and pad:
                y = y - (pad[0] + (pad[2] - 1) / 2, pad[1] + (pad[3] - 1) / 2)
            for k, line in enumerate(lines):
                line.setData(v[:, 0], y[:, k])
            plot.setXRange(-self.seconds.value(), 0, padding=0)
            if np.isfinite(y).any():
                low, top = float(np.nanmin(y)), float(np.nanmax(y))
                room = max(0.05 * (top - low), 0.5)
                plot.setYRange(low - room, top + room, padding=0)

    def _saved_now(self):
        got = self.engine.current()
        if got is None:  # it has just ended
            return "", "", 0
        name, images, found, seconds = got
        return name, f"{images} images saved, pupil in {100 * found:.0f} %", seconds

    def _show_slow(self):
        e = self.engine
        self.leader_state.set(*e.leader_state())
        self.f_camera.setText(e.camera_label or "–")
        self.f_rate.setText(f"{e.fps:.1f}" if e.listening else "–")
        self.f_lost.setText(str(e.lost))
        super()._show_slow()
