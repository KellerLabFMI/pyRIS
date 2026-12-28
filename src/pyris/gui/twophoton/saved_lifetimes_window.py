"""Fluorescence lifetimes of the recording that is open in the data viewer (engine: twophoton/flim/saved.py): of a recording of pyRIS with its photons, or of a
file of another program. The same window as for the live images, for the ROIs of the page.

The file is read in a thread, again whenever other images or ROIs are chosen. It gives way to every recording: while one runs nothing is read, calculated or
drawn here.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PySide6 import QtWidgets

from ...engine import viewing
from ...engine.twophoton.flim import decay, offline, ptu, saved
from ...engine.twophoton.flim.lens import ALL
from ...engine.twophoton.rois import moved
from ...engine.twophoton.settings import channel_words
from .. import theme
from .flim_window import CROWDED, FIT_S, FlimWindow

REST_S = 0.4  # ROIs and choices have been left alone for so long before the file is read again


class _Settings:
    """In place of engine.flim: nothing is measured here."""

    lens, plane, view, responses, courses = None, ALL, None, (), ()

    def __init__(self, page):
        self.cfg = page.engine.cfg
        self.d = self.cfg["saved_lifetimes"]

    def set(self, **values):
        self.d.update(values)


class SavedLifetimes(FlimWindow):
    def __init__(self, page):
        self.page, self.rec = page, page._rec
        self.movie = self.rec.movies[0]
        self.own = not saved.has_lifetimes(self.movie)  # recorded by pyRIS
        layout = self.movie.layout or page._layout
        if layout is not None and (self.own or layout.stacks == 1):
            self.COURSE = "Over depth"
        self._asked, self._wanted, self._since = None, None, 0.0  # what was read last or is being read; what is wanted now, and since when
        self._pictured = self._left = None  # what the image shows; ROIs whose fits are still to be made
        self._found: dict = {}  # detector: (photons, Response) from the most photons so far
        cfg = page.engine.cfg if self.rec.other is None else {**page.engine.cfg, "display": {}}  # the flips are those of this setup
        super().__init__(SimpleNamespace(cfg=cfg, flim=_Settings(page), channels=()), page)
        self.setWindowTitle(f"Lifetimes: {self.rec.base}")

    # ------------------------------------------------------------------ building
    def _panels(self) -> list:
        return [self._display_panel(), self._fit_panel(), self._calibration_panel(), self._files_panel()]

    def _inputs(self) -> list:
        return []  # the detectors are known once the file has been read

    def _more_display(self, f):
        self.which = QtWidgets.QComboBox()
        self.which.addItem("All together", False)
        depths = self.movie.layout is not None or self.page._layout is not None
        if self.movie.n > 1 and (depths or not self.own):
            self.which.addItem("This depth" if depths else "The one on screen", True)
            self.which.setCurrentIndex(1 if depths else 0)
        self.which.setToolTip("Whose photons are shown: of the whole recording, or only of the image that is on the page Data viewer")
        self.which.setEnabled(self.which.count() > 1)
        f.addRow("Images", self.which)
        self.laser = self._number("laser_mhz", 1, 200, 0.1, " MHz", 3)
        self.laser.setToolTip("Pulses of the laser per second. Enter them if the file does not say it: lifetimes are wrong with a wrong number")
        self.laser.setEnabled(False)
        f.addRow("Laser", self.laser)

    def _calibration_panel(self):
        panel = theme.Panel("Calibration")
        body = theme.body_layout(panel)
        self.calibration = theme.label("", wrap=True)
        body.addWidget(self.calibration)
        self.dye = QtWidgets.QDoubleSpinBox()
        self.dye.setRange(0.01, 50)
        self.dye.setDecimals(2)
        self.dye.setValue(4.0)
        self.dye.setSuffix(" ns")
        self.dye.setAccessibleName("Lifetime of the dye")
        self.dye.setToolTip("Lifetime of the dye with which you calibrate, from the literature")
        self.dye_btn = self._button("This is a dye", "If this recording is of a dye with one known lifetime: used from now on for all files of the same unit, laser and channel",
                                    self._with_dye)
        self.forget_btn = self._button("Forget", "Without the dye: when the light arrives is found from the photons of each file again", self._forget)
        body.addLayout(theme.side_by_side((self.dye, 0), (self.dye_btn, 1), (self.forget_btn, 1)))
        return panel

    def _files_panel(self):
        panel = theme.Panel("Files")
        self.csv_btn = self._button("Save values", "Lifetimes of all ROIs, together and over time or depth, as a .csv file", self._save_values)
        theme.body_layout(panel).addWidget(self.csv_btn)
        return panel

    # ------------------------------------------------------------------ reading
    def _waits(self) -> bool:
        p = self.page.player
        return p.busy() or p.gentle()

    def _choice(self) -> tuple:
        """What is to be read: (image on screen or None: all, ROIs, laser)."""
        i = max(0, self.page._index) if self.which.currentData() else None
        if i is not None and self.own:
            stack, depth = self.page._layout.places(i)
            i = int(stack) * len(self.page._layout.z_um) + int(depth)
        return i, tuple((r.name, r.key) for r in self.page.regions), None if self.own or self.movie.file.clock_of(self._place())[1] else self.d["laser_mhz"]

    def _place(self):
        return self.movie.file.layers[self.movie.layer][0]

    def _follow(self):
        """Reads the file when something else is wanted than what is shown."""
        now, t = self._choice(), time.monotonic()
        if now != self._wanted:
            self._wanted, self._since = now, t
        if now != self._asked and (self._asked is None or t - self._since > REST_S):
            self._asked = now
            self._read_now(*now)

    def _regions(self, frame) -> list:
        """At their places in the file: with one image on screen, they were drawn where it is shown."""
        shift = self.page._moved
        if frame is None or shift is None:
            return list(self.page.regions)
        y, x = shift[min(max(0, self.page._index), len(shift) - 1)]
        return [moved(r, -int(x), -int(y)) for r in self.page.regions]

    def _corner(self) -> tuple:
        """Where the images begin in the full field."""
        if not self.own:
            return 0, 0
        if self.rec.other:  # in an NWB file, whose images have the lines of the flyback too
            return tuple(offline.plan_of(ptu.details_of(self.rec.photons)).roi[:2])
        return tuple((self.movie.sensor_region() or (0, 0))[:2])

    def _read_now(self, i, _regions, laser):
        self._stop_reading()
        job = self._job = {"stop": False}
        self._part_done(0.0)
        regions, movie, d = self._regions(i), self.movie, dict(self.d)
        x, y = self._corner()
        if laser != self._found_with:  # the fits were made for another time between two pulses
            self._found, self._found_with = {}, laser
        known = dict(self._found)

        def progress(part):
            self._part_done(part)
            return not job["stop"] and not self._waits()

        def work():
            try:
                if self.own:
                    view, measured = offline.load(self.rec.photons, [moved(r, x, y) for r in regions], 0 if self.rec.other else self.rec.layer, progress=progress, piece=i, only_saved=True)
                    view.info["crowded"] = view.crowded()
                else:
                    view, measured = saved.load(movie, regions, None if i is None else range(i, i + 1), d["laser_mhz"], progress), []
                for k, n in enumerate(view.detectors):
                    count = float(view.decays[k, 0].sum())
                    if not (n < len(measured) and measured[n]) and count > known.get(n, (0, None))[0]:
                        known[n] = count, saved.response_of(view.decays[k, 0], view.clock)
                got = view, measured, known
            except InterruptedError:
                got = None
            except Exception as error:
                got = str(error) or type(error).__name__
            try:
                self._read.emit((job, got))
            except RuntimeError:  # another recording was opened meanwhile, and the window is gone
                pass
        threading.Thread(target=work, name="read lifetimes", daemon=True).start()

    def _part_done(self, part: float):
        self._share = part

    def _opened(self, what):
        job, got = what
        if job is not self._job:
            return
        self._job = None
        self.working.set(None)
        self._problem = got if isinstance(got, str) else ""
        if got is None:  # something is recorded, or it was stopped
            self._asked = None if self._waits() else self._asked
        elif not isinstance(got, str):
            view, self._measured, self._found = got
            names = view.info["channels"]
            if self.detector.count() == 0:
                self.detector.blockSignals(True)
                for k in view.detectors:
                    self.detector.addItem(channel_words(self.page.engine.cfg, names[k]), k)
                self.detector.blockSignals(False)
            self.saved = view, self._responses(view)
            self._draw_again()

    def _responses(self, view) -> list:
        """For each channel: as it was measured on that day, with a dye for such files, or from the photons."""
        out = [None] * len(view.info["channels"])
        for k, n in enumerate(view.detectors):
            out[n] = (self._measured[n] if n < len(self._measured) else None) or saved.kept_for(self.d["calibration"], view, k) or self._found.get(n, (0, None))[1]
        return out

    # ------------------------------------------------------------------ drawing
    _problem, _measured, _share, _found_with = "", (), 0.0, None

    def tick(self):
        if self._waits():
            self._state()
            return
        self._follow()
        if self._job is not None:
            self._part = self._share
        if self._left:
            self._drawn = None
        super().tick()

    def closeEvent(self, ev):
        viewing.keep_or_say(self.page.engine.cfg)
        self._asked = self._asked if self._job is None else None
        super().closeEvent(ev)

    def _state(self):
        view = self.saved and self.saved[0]
        waits, r = self._waits(), self.shown()[1] if view else None
        n = view.detectors[self._row(view)] if view else -1
        measured = bool(view) and n < len(self._measured) and self._measured[n] is not None
        kept = bool(view) and saved.kept_for(self.d["calibration"], view, self._row(view)) is not None
        self.csv_btn.setEnabled(bool(view) and not waits and not self._left)
        self.dye_btn.setEnabled(bool(view) and not waits and not measured)
        self.forget_btn.setEnabled(kept and not measured)
        said = view.info.get("laser_said", True) if view else True
        self.laser.setEnabled(not said)
        if view and said:  # else it is what the user enters there
            self.laser.blockSignals(True)
            self.laser.setValue(1e3 / view.clock.period)
            self.laser.blockSignals(False)
        self.calibration.setText(f"Light arrives at {r.t0_ns:.2f} ns, spread {1000 * r.sigma_ns:.0f} ps ({r.source})" if r else
                                 "Too few photons to find when their light arrives: no lifetimes" if view else "")
        if waits:
            self.status.set("idle", "Waits until the recording has ended")
        elif self._job is not None:
            self.status.set("busy", "Reading the photons")
        elif self._problem:
            self.status.set("error", self._problem)
        elif view:
            crowded = view.info.get("crowded", 0.0)
            if not said:
                self.status.set("warning", f"The file does not say how often the laser pulses: {self.d['laser_mhz']:g} MHz is taken. Correct it under Laser if it is wrong")
            elif crowded > CROWDED:
                self.status.set("warning", f"{100 * crowded:.0f} % of the laser pulses gave a photon at the brightest places: lifetimes there are too short")
            else:
                self.status.set("ok", f"{view.counts.sum():,.0f} photons" + (f", {view.seconds:.4g} s" if view.seconds else "") + (f", {view.info['unit']}" if view.info.get("unit") else ""))

    def _draw_image(self, view, response):
        key = (self._drawn, self._row(view), tuple(self.d["tau_ns"]), self.d["least_photons"], self.d["smooth"])
        if key != self._pictured:  # not again for each fit
            self._pictured = key
            super()._draw_image(view, response)

    def _draw_again(self, *_):
        self._left = None
        super()._draw_again()

    def _some_fits(self, view, k, chosen, response) -> dict:
        """The one that is chosen first, the others a few at a time."""
        end = time.perf_counter() + FIT_S
        for r in [chosen, *(r for r in range(len(view.names)) if r != chosen)]:
            if view.names[r] not in self._fits:
                self._fits[view.names[r]] = self.fit_of(view, k, r, response)
                if time.perf_counter() > end:
                    break
        self._left = len(self._fits) < len(set(view.names))
        return self._fits

    def _fill(self, view, response):
        super()._fill(view, response)
        if response is not None:
            scale, turn = decay.Scale(view.clock, response), np.linspace(0, np.pi, 100)
            line = 0.5 + 0.5 * np.exp(1j * turn) if view.clock.whole else scale.line
            self.single.setData(line.real, line.imag)

    def _course(self, view, k, chosen, scale) -> tuple:
        course = view.info.get("course")
        self.course_panel.setVisible(course is not None)
        if course is None or scale is None:
            return [], []
        self.course_plot.setLabel("bottom", course.across)
        order = np.argsort(course.x, kind="stable")
        return course.x[order], course.tau(k, chosen, scale, self.d["least_photons"])[order]

    # ------------------------------------------------------------------ buttons
    def _with_dye(self):
        def go():
            view = self.saved[0]
            k = self._row(view)
            f = decay.fit(view.decays[k, 0], view.clock, 1, {"tau1": self.dye.value()})
            self._keep(k, decay.Response(f.t0, f.sigma, f"dye of {self.dye.value():g} ns"))
        self._try(go)

    def _forget(self):
        self._keep(self._row(self.saved[0]), None)

    def _keep(self, k, response):
        view = self.saved[0]
        self.flim.set(calibration=saved.keep(self.d["calibration"], view, k, response))
        self.saved = view, self._responses(view)
        self._draw_again()

    def _save_values(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save lifetimes", f"{Path(self.rec.base).stem}_lifetimes.csv", "CSV (*.csv)")
        if path:
            view, known = self.saved
            k = self._row(view)
            self._try(lambda: saved.save_table(path, view, [known[n] for n in view.detectors], {(k, name): f for name, f in self._fits.items()}))
