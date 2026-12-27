"""The process of the photon timing unit.

  unit -> loop -> writer thread -> .ptu, every record
               \\-> show thread: images and decays of the last seconds, twice a second

Every record goes to the writer first. The show thread may leave photons out when the computer is busy, and says so; the file never does. An error here
never reaches the images of the digitizer: the recording goes on without photons, and says that it did.

Commands: ("open",) ("start", {...}) ("show", {...}) ("clear",) ("stop", details or None) ("quit",)
"""

from __future__ import annotations

import queue
import threading
import time
from collections import deque

import numpy as np

from .... import drivers
from ...alone import Alone
from ...workers import _high_priority, _queue_bytes
from .decay import Clock, arrivals, responses
from .images import Collector, masks, pulses_per_pixel
from .ptu import PtuWriter
from .records import Decoder, Placer, raster_of

EVERY_S = 0.5  # a new view for the screen
SILENT_S = 5.0  # without line pulses for so long, the scan is over
RATES_S = 0.5


class Writer(threading.Thread):
    def __init__(self, file: PtuWriter):
        super().__init__(name="photons", daemon=True)
        self.file, self.q, self.error = file, queue.Queue(), ""
        self.waiting, self.most = 0, _queue_bytes() / 4  # bytes in memory
        self.start()

    def put(self, records) -> None:
        self.waiting += records.nbytes
        if self.waiting > self.most:
            raise RuntimeError("the disk is too slow: the memory for waiting photons is full")
        self.q.put(records)

    def finish(self) -> None:
        self.q.put(None)
        self.join()

    def run(self):
        while (records := self.q.get()) is not None:
            if not self.error:
                try:
                    self.file.write(records)
                except OSError as error:
                    self.error = str(error)
            self.waiting -= records.nbytes


class Show(threading.Thread):
    """Of one scan."""

    EACH_S = 0.05  # what came in this time is added up at once: each time costs as much as many photons
    ROOM = 1 << 23  # records that may wait; above it photons are left out here, never in the file

    def __init__(self, job, unit: dict, rates: dict, inputs, digitizer, lifetime, tell):
        super().__init__(name="lifetimes", daemon=True)
        self.plan, self.unit, self.tell, self.inputs = job["plan"], unit, tell, inputs
        self.digitizer, self.lifetime, self.sync = digitizer, dict(lifetime), rates["sync"]
        self.line_offset = job["line_offset"]
        self.decoder = Decoder()
        self.placer = Placer(self.plan, self._raster(job["show"]), unit, self.sync, arrivals(responses(lifetime["calibration"], len(inputs)), inputs))
        self.clock = Clock(unit["resolution_ps"], 1e9 / self.sync, unit["divider"])
        self.collector = None
        self.left_out, self._problem, self._t = 0, "", time.monotonic()
        self.todo, self.wake = deque(), threading.Event()
        self._set(job["show"])
        self.start()

    def _raster(self, show):
        self.lifetime["shift_us"] = show["shift_us"]
        return raster_of(self.plan, self.digitizer, self.line_offset, self.lifetime, show["sine"])

    def _set(self, show) -> None:
        self.show = show
        self.placer.raster = self._raster(show)
        self.collector = Collector(self.plan, self.clock, self.inputs, masks(show["regions"], self.plan) if self.plan.zoom == 1 else (), show["seconds"],
                                   min(show["layer"], self.plan.layers - 1))
        self.collector.lines1 = self.placer.number + 1

    def offer(self, what) -> None:
        self.todo.append(what)
        self.wake.set()

    def run(self):
        while True:
            self.wake.wait()
            time.sleep(self.EACH_S)
            self.wake.clear()
            while self.todo:
                what = self.todo.popleft()
                if isinstance(what, np.ndarray):
                    more = [what]
                    while self.todo and isinstance(self.todo[0], np.ndarray):
                        more.append(self.todo.popleft())
                    what = np.concatenate(more)
                if what is None:
                    return
                try:
                    if isinstance(what, dict):
                        self._set(what)
                    else:
                        self._records(what)
                except Exception as error:
                    self.tell("show_failed", str(error) or type(error).__name__)
                    return

    def _records(self, records) -> None:
        placed = self.placer.feed(self.decoder.feed(records))
        if self.placer.problem and self.placer.problem != self._problem:
            self._problem = self.placer.problem
            self.tell("warning", self._problem)
        if placed is None:
            return
        if len(records) > self.ROOM:
            self.left_out += len(placed.pixel)
            self.collector.lines1 = placed.lines
        else:
            self.collector.add(placed)
        now = time.monotonic()
        if now - self._t >= EVERY_S:
            self._t = now
            view = self.collector.view()
            if view is not None:
                view.info = {**self.state(), "layer": self.collector.layer, "pulses_per_pixel": pulses_per_pixel(self.plan, self.placer.raster, self.sync, view.scans),
                             "roi": self.plan.roi, "flyback": self.plan.flyback_lines, "aspect": self.plan.aspect}
                view.info["crowded"] = view.crowded()
                self.tell("view", view)

    def state(self) -> dict:
        p = self.placer
        return {"missed_lines": p.missed, "extra_pulses": p.lines.extra if p.lines else 0, "slipped": p.slipped, "left_out": self.left_out,
                "lost": p.lost, "lines": p.number + 1, "pulse_us": p.pulse_us}

    def finish(self) -> None:
        self.todo.append(None)
        self.wake.set()
        self.join(timeout=30)


class Run:
    def __init__(self, job, unit, tell):
        self.job, self.unit, self.tell = job, unit, tell
        rates = unit.rates()
        words = unit.warnings()
        if words:
            tell("warning", f"The unit warns: {words}")
        laser = float(unit.d["laser_mhz"]) * 1e6
        if abs(rates["sync"] / laser - 1) > 0.05:
            raise RuntimeError(f"it counts {rates['sync'] / 1e6:.3g} million laser pulses per second, not {laser / 1e6:g}. Check that the laser runs, the cable of its "
                               "pulses, and their trigger level")
        self.about = {"model": unit.model, "serial": unit.serial, "record_type": unit.record_type, "resolution_ps": unit.resolution_ps, "divider": unit.divider,
                      "sync_hz": rates["sync"], "line_marker": int(unit.d["line_marker"]), "frame_marker": int(unit.d["frame_marker"])}
        self.details = {**job["details"], "unit": self.about, "inputs": unit.used} if job["path"] else None
        self.writer = Writer(PtuWriter(job["path"], self.about, self.details, job["room"])) if job["path"] else None
        self.show = Show(job, self.about, rates, unit.used, unit.cfg["digitizer"], unit.d, tell)
        self.photons, self.problem, self.heard = 0, "", time.monotonic()
        self.trouble: dict = {}  # in this scan, in words; also in the file
        self._rates_at, self._lines = time.monotonic(), 0
        try:
            unit.start(job["plan"])
        except Exception:
            self.end(None)
            raise

    def step(self) -> bool:
        """False: nothing has come."""
        records = self.unit.read()
        if len(records):
            if self.writer is not None:
                if self.writer.error:
                    raise RuntimeError(f"the photons could not be written: {self.writer.error}")
                self.writer.put(records)
            self.photons += int(np.count_nonzero(records < 1 << 31))
            self.show.offer(records)
        for name, words in self.unit.trouble.items():
            if name not in self.trouble:
                self.trouble[name] = words
                self.tell("trouble", words)
        now = time.monotonic()
        if now - self._rates_at > RATES_S:
            self._rates_at = now
            self.tell("rates", {**self.unit.rates(), "photons": self.photons, "queue": self.writer.waiting if self.writer else 0})
            if self.show.placer.number != self._lines:
                self._lines, self.heard = self.show.placer.number, now
        return len(records) > 0

    def end(self, details) -> dict:
        """The scan is over. All that is still in the unit first."""
        try:
            for _ in range(50 if not self.problem else 0):
                if not self.step():
                    break
        except Exception as error:
            self.problem = str(error)
        try:
            self.unit.stop()
        except Exception as error:
            self.problem = self.problem or str(error)
        self.show.finish()
        out = {"run": self.job["run"], "photons": self.photons, "path": self.job["path"], **self.show.state()}
        if self.writer is not None:
            self.writer.finish()
            pulse = out["pulse_us"]
            out["records"] = self.writer.file.records
            try:
                self.writer.file.close({**self.details, **(details or {}), "problem": self.problem, "trouble": list(self.trouble.values()), "scanned_lines": out["lines"],
                                        **{k: out[k] for k in ("missed_lines", "slipped", "lost", "pulse_us")}},
                                       pulse and pulse * 1e-6)
            except (OSError, ValueError) as error:
                self.problem = self.problem or str(error)
            self.problem = self.problem or self.writer.error
        return {**out, "problem": self.problem}


def flim_worker(cfg, commands, status, world):
    _high_priority()
    alone = Alone("Photons")

    def tell(kind, data=None):
        if not alone.gone:
            status.put((kind, data))
    unit, run = None, None

    def end(details=None):
        nonlocal run
        r, run = run, None
        if r is not None:
            tell("done", r.end(details))

    def open_unit():
        nonlocal unit
        if unit is not None:
            return
        try:
            unit, _, found = drivers.connect(cfg, "lifetime", world=world)
            tell("opened", {"label": unit.label, "device": found})
        except Exception as error:
            tell("opened", {"error": str(error) or type(error).__name__})
    open_unit()
    try:
        while True:
            if alone.look():  # a recording that goes on without the window: until the scanner stops
                if run is None or run.writer is None or alone.stop_asked or time.monotonic() - run.heard > SILENT_S:
                    status.cancel_join_thread()
                    break
                alone.goes_on()
            try:
                kind, *data = commands.get(timeout=0.2) if run is None else commands.get_nowait()
            except queue.Empty:
                kind, data = None, []
            data = data[0] if data else None
            try:
                if kind == "quit":
                    break
                if kind == "open":
                    open_unit()
                elif kind == "start":
                    end()
                    if unit is None:
                        raise RuntimeError("the unit is not connected")
                    run = Run(data, unit, tell)
                    tell("started", data["run"])
                elif kind == "show" and run is not None:
                    run.show.offer(data)
                elif kind == "stop":
                    end(data)
                elif kind is None and run is not None and not run.step():
                    time.sleep(0.005)
            except Exception as error:
                words = str(error) or type(error).__name__
                tell("failed", {"run": data["run"] if kind == "start" else run.job["run"] if run else None, "error": words, "over": run is None})
                if run is not None:
                    run.problem = words
                    end()
    finally:
        problem = ""
        try:
            end()
        finally:
            if unit is not None:
                try:
                    unit.close()
                except Exception as error:
                    problem = str(error) or type(error).__name__
            alone.end()
            tell("closed", problem)
