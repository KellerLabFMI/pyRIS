"""The process of the photon timing unit.

  unit -> loop -> writer thread -> .ptu, every record (with several boards each has a file of its own)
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
from functools import partial

import numpy as np

from .... import drivers
from ...alone import Alone
from ...growing import Insist
from ...workers import _high_priority, _queue_bytes
from .decay import Clock, arrivals, responses
from .device import each_board
from .images import BOARD, Collector, joined, masks, pulses_per_pixel
from .lens import Lens
from .ptu import PtuWriter
from .records import Decoder, Placer, raster_of

EVERY_S = 0.5  # a new view for the screen
SILENT_S = 5.0  # without line pulses for so long, the scan is over
RATES_S = 0.5


class Writer(threading.Thread):
    """Of one file. While the disk is full or gone the photons wait in memory."""

    LAST_S = 10.0  # after the end of the scan, a disk that takes nothing for so long is given up
    AT_ONCE = 1 << 22  # bytes

    def __init__(self, file: PtuWriter, say):
        super().__init__(name="photons", daemon=True)
        self._ended = threading.Event()
        self._insist = Insist(say, self._ended.is_set, "The photons", give_up_s=self.LAST_S)
        self.file, self.q, self.error = file, queue.Queue(), ""
        self.waiting, self.most = 0, _queue_bytes() / 4  # bytes in memory
        self.start()

    def put(self, records) -> None:
        self.waiting += records.nbytes
        if self.waiting > self.most:
            raise RuntimeError(f"the memory for waiting photons is full, because the disk {'fails: ' + why if (why := self._insist.trouble) else 'is too slow'}")
        self.q.put(records)

    def finish(self) -> None:
        self._ended.set()
        self.q.put(None)
        self.join()

    def run(self):
        while (records := self.q.get()) is not None:
            some = [records]
            while sum(r.nbytes for r in some) < self.AT_ONCE and not self.q.empty() and self.q.queue[0] is not None:
                some.append(self.q.get())
            if not self.error:
                try:
                    self._insist(lambda some=some: self.file.write(np.concatenate(some)), self.file.path.parent)
                except (OSError, MemoryError) as error:
                    self.error = str(error) or "there is not enough memory"
            self.waiting -= sum(r.nbytes for r in some)


class Show(threading.Thread):
    """Of one scan."""

    EACH_S = 0.05  # what came in this time is added up at once: each time costs as much as many photons
    ROOM = 1 << 23  # records that may wait; above it photons are left out here, never in the file

    def __init__(self, job, units: list, inputs: list, digitizer, lifetime, tell):
        """units: what Run says about each board; inputs: for each board the input of every detector. Each board has a clock of its own. They all get the same line
        pulses, and are started before the scanner: so a line has the same number on all."""
        super().__init__(name="lifetimes", daemon=True)
        self.plan, self.tell, self.inputs = job["plan"], tell, joined(inputs)
        self.digitizer, self.lifetime, self.sync = digitizer, dict(lifetime), units[0]["sync_hz"]
        self.line_offset = job["line_offset"]
        self.decoders = [Decoder() for _ in units]
        known, raster = responses(lifetime["calibration"], len(self.inputs)), self._raster(job["show"])
        self.placers = [Placer(self.plan, raster, u, u["sync_hz"], arrivals(known, own)) for u, own in zip(units, inputs)]
        self.clock = Clock(units[0]["resolution_ps"], 1e9 / self.sync, units[0]["divider"])
        self.collector = None
        self.left_out, self._problem, self._t, self.failed = 0, "", time.monotonic(), False
        self.todo, self.wake = deque(), threading.Event()
        self._set(job["show"])
        self.start()

    def _raster(self, show):
        self.lifetime["shift_us"] = show["shift_us"]
        return raster_of(self.plan, self.digitizer, self.line_offset, self.lifetime, show["sine"])

    def _set(self, show) -> None:
        self.show = show
        for p in self.placers:
            p.raster = self._raster(show)
        lens = Lens(**show["lens"]) if show.get("lens") else None
        self.collector = Collector(self.plan, self.clock, self.inputs, masks(show["regions"], self.plan) if self.plan.zoom == 1 else (), show["seconds"],
                                   min(show["layer"], self.plan.layers - 1), lens, show.get("plane", -1))
        self.collector.lines1 = self.number + 1

    @property
    def number(self) -> int:
        """Of the last line."""
        return max(p.number for p in self.placers)

    def offer(self, what) -> None:
        if self.failed:  # nobody takes it any more: hours of photons would fill the memory
            return
        self.todo.append(what)
        self.wake.set()

    def run(self):
        while True:
            self.wake.wait()
            time.sleep(self.EACH_S)
            self.wake.clear()
            try:
                while self.todo:
                    what = self.todo.popleft()
                    if isinstance(what, tuple):
                        board, more = what[0], [what[1]]
                        while self.todo and isinstance(self.todo[0], tuple) and self.todo[0][0] == board:
                            more.append(self.todo.popleft()[1])
                        self._records(board, np.concatenate(more))
                    elif what is None:
                        return
                    else:
                        self._set(what)
            except Exception as error:
                self.failed = True
                self.todo.clear()
                self.tell("show_failed", str(error) or type(error).__name__)
                return

    def _records(self, board: int, records) -> None:
        placer = self.placers[board]
        placed = placer.feed(self.decoders[board].feed(records))
        if placer.problem and placer.problem != self._problem:
            self._problem = placer.problem
            self.tell("warning", self._problem)
        if placed is None:
            return
        placed.input = placed.input + BOARD * board
        if len(records) > self.ROOM:
            self.left_out += len(placed.pixel)
            self.collector.lines1 = max(self.collector.lines1, placed.lines)
        else:
            self.collector.add(placed)
        now = time.monotonic()
        if now - self._t >= EVERY_S:
            self._t = now
            view = self.collector.view()
            if view is not None:
                view.info = {**self.state(), "layer": self.collector.layer, "plane": self.collector.plane, "lens": self.collector.lens,
                             "pulses_per_pixel": pulses_per_pixel(self.plan, placer.raster, self.sync, view.scans)
                             * (self.collector.lens.share(self.collector.plane) if self.collector.lens else 1.0),
                             "roi": self.plan.roi, "flyback": self.plan.flyback_lines, "aspect": self.plan.aspect}
                view.info["crowded"] = view.crowded()
                if self.collector.lens:
                    try:
                        view.info["turn"] = self.collector.turn.find(self.collector.lens.phase)
                    except RuntimeError as error:
                        view.info["turn"] = str(error)
                self.tell("view", view)

    def state(self) -> dict:
        p = self.placers
        return {"missed_lines": sum(x.missed for x in p), "extra_pulses": sum(x.lines.extra for x in p if x.lines), "slipped": sum(x.slipped for x in p),
                "left_out": self.left_out, "lost": sum(x.lost for x in p), "lines": self.number + 1, "pulse_us": p[0].pulse_us}

    def finish(self) -> None:
        self.todo.append(None)
        self.wake.set()
        self.join(timeout=30)


class Run:
    """One scan, with one board or several."""

    def __init__(self, job, units: list, cfg, tell):
        self.job, self.units, self.tell = job, units, tell
        self.about, self.writers, self.rates = [], [], []
        d, laser = cfg["lifetime"], float(cfg["lifetime"]["laser_mhz"]) * 1e6
        for unit in units:
            name = f"Board {unit.serial}: " if len(units) > 1 else ""
            rates = unit.rates()
            self.rates.append(rates)
            words = unit.warnings()
            if words:
                tell("warning", f"{name}The unit warns: {words}")
            if abs(rates["sync"] / laser - 1) > 0.05:
                raise RuntimeError(f"{name}it counts {rates['sync'] / 1e6:.3g} million laser pulses per second, not {laser / 1e6:g}. Check that the laser runs, the "
                                   "cable of its pulses, and their trigger level")
            self.about.append({"model": unit.model, "serial": unit.serial, "record_type": unit.record_type, "resolution_ps": unit.resolution_ps, "divider": unit.divider,
                               "sync_hz": rates["sync"], **{k: int(d[k]) for k in ("line_marker", "frame_marker", "lens_marker")}})
        first = self.about[0]
        for a in self.about[1:]:
            if a["divider"] != first["divider"] or abs(a["resolution_ps"] / first["resolution_ps"] - 1) > 0.01:
                raise RuntimeError("the boards time in different steps, so their photons cannot be shown together: use boards of the same kind")
        self.photons, self.problem, self.heard = 0, "", time.monotonic()
        self.trouble: dict = {}  # in this scan, in words; also in the file
        self._rates_at, self._line = time.monotonic(), 0
        self.paths = [board_path(job["path"], k) for k in range(len(units))] if job["path"] else []
        self.details = [{**(job["details"] or {}), "unit": a, "inputs": u.used, "boards": len(units)} for a, u in zip(self.about, units)]
        self.show = None
        try:
            for path, a, details in zip(self.paths, self.about, self.details):
                self.writers.append(Writer(PtuWriter(path, a, details, job["room"]), partial(tell, "warning")))
            self.show = Show(job, self.about, [u.used for u in units], cfg["digitizer"], d, tell)
            for unit in units:
                unit.start(job["plan"])
        except Exception:
            self.end(None)
            raise

    def step(self) -> bool:
        """False: nothing has come."""
        came = False
        for k, unit in enumerate(self.units):
            records = unit.read()
            if len(records):
                came = True
                if self.writers:
                    if self.writers[k].error:
                        raise RuntimeError(f"the photons could not be written: {self.writers[k].error}")
                    self.writers[k].put(records)
                self.photons += int(np.count_nonzero(records < 1 << 31))
                self.show.offer((k, records))
            for name, words in unit.trouble.items():
                if name not in self.trouble:
                    self.trouble[name] = words
                    self.tell("trouble", words)
        now = time.monotonic()
        if now - self._rates_at > RATES_S:
            self._rates_at = now
            every = [u.rates() for u in self.units]
            self.tell("rates", {"sync": every[0]["sync"], "inputs": [n for r in every for n in r["inputs"]], "photons": self.photons,
                                "queue": sum(w.waiting for w in self.writers)})
            if self.show.number != self._line or came and self.show.failed:
                self._line, self.heard = self.show.number, now
        return came

    def end(self, details) -> dict:
        """The scan is over. All that is still in the units first."""
        try:
            for _ in range(50 if not self.problem and self.show else 0):
                if not self.step():
                    break
        except Exception as error:
            self.problem = str(error)
        for unit in self.units:  # every one, whatever the others say
            try:
                unit.stop()
            except Exception as error:
                self.problem = self.problem or str(error)
        state = {"lines": 0, "missed_lines": 0, "slipped": 0, "lost": 0, "pulse_us": None}
        if self.show is not None:
            self.show.finish()
            state = self.show.state()
        out = {"run": self.job["run"], "photons": self.photons, "path": self.job["path"], "records": 0, **state}
        for k, (writer, about) in enumerate(zip(self.writers, self.details)):
            writer.finish()
            pulse = self.show.placers[k].pulse_us if self.show else None
            out["records"] += writer.file.records
            try:
                writer.file.close({**about, **(details or {}), "problem": self.problem, "trouble": list(self.trouble.values()), "scanned_lines": out["lines"],
                                   **{key: out[key] for key in ("missed_lines", "slipped", "lost")}, "pulse_us": pulse},
                                  pulse and pulse * 1e-6)
            except (OSError, ValueError) as error:
                self.problem = self.problem or str(error)
            self.problem = self.problem or writer.error
        return {**out, "problem": self.problem}


def board_path(path, k: int) -> str:
    """File of each board: the name for the first one, with _2, _3 at its end for the others."""
    path = str(path)
    return path if k == 0 else f"{path[:-4]}_{k + 1}{path[-4:]}"


def flim_worker(cfg, commands, status, world):
    _high_priority()
    alone = Alone("Photons")

    def tell(kind, data=None):
        if not alone.gone:
            status.put((kind, data))
    units, run = [], None

    def end(details=None):
        nonlocal run
        r, run = run, None
        if r is not None:
            tell("done", r.end(details))

    def close_units() -> list:
        """What went wrong."""
        problems = []
        while units:
            try:
                units.pop().close()
            except Exception as error:
                problems.append(str(error) or type(error).__name__)
        return problems

    def open_units():
        if units:
            return
        try:
            found = ""
            for own in each_board(cfg):
                unit, _, found = drivers.connect(own, "lifetime", world=world)
                units.append(unit)
            tell("opened", {"label": " and ".join(u.label for u in units), "device": found})
        except Exception as error:
            close_units()  # all or none: images from half of the detectors would mislead
            tell("opened", {"error": str(error) or type(error).__name__})
    open_units()
    try:
        while True:
            if alone.look():  # a recording that goes on without the window: until the scanner stops
                if run is None or not run.writers or alone.stop_asked or time.monotonic() - run.heard > SILENT_S:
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
                    open_units()
                elif kind == "start":
                    end()
                    if not units:
                        raise RuntimeError("the unit is not connected")
                    run = Run(data, units, cfg, tell)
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
            problem = "; ".join(close_units())
            alone.end()
            tell("closed", problem)
