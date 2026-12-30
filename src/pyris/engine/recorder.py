"""The files of one camera during a recording (used in the camera process).

Cameras, LEDs and board run once for the whole recording. Only the writer thread knows about files: at a
fixed frame number it opens the next one and goes on, while frames wait in the write queue. A second thread
finishes the old file (flush to disk, frames csv, .wii), so neither the camera nor the next file waits for it.

A part is one file per channel of this camera, under one stack ID:
  {"index": 0, "outputs": [{"wid", "wii", "frames_csv", "wii_extra"}, ...],
   "lost_file": the temporary file of lostframes.py}
The frames csv is written only if frames were lost. Of a .nwb it is inside, as the settings are (nwbmovie.py). An output with "values_csv" also gets what the
camera says about every frame (framevalues.py).
The first part comes with the job; the engine sends each next one well before it is needed.

The frames are counted in units of the longest file. Each unit after the first is either the beginning of a new part
("unit": its number, "first": its first frame), or, if there is no stack ID, more of the part before ("goes_on": True, with
the outputs as they are now). The engine decides that, so that all cameras do the same: the writer asks for it ("part_wanted")
if it knows nothing at the first frame of a unit. If no answer comes it goes on in the same file and says so ("part_kept").
Nothing here ends a recording because of a stack ID.

A disk that is full, or a file server that is gone, does not end it either while there is room in the queue: the writer tries the same frame again
(growing.py).
"""

from __future__ import annotations

import queue
import threading
import time
from functools import partial
from pathlib import Path

from .exposure_log import BLANK
from .framevalues import ValuesFile
from .framelog import FrameLog, Share, saturated
from .growing import Insist
from .lostframes import LostFrames
from .widfile import WidWriter, check_counters, wii_values, write_wii


def in_nwb(output: dict) -> bool:
    """The images and their settings go into one file."""
    return str(output["wid"]).endswith(".nwb")


def open_writer(output: dict, info=None):
    """info: the InfoWriter of the recording, for a file that has its settings inside.

    The writer of one movie: write(frame), frames, close(wait_for_disk). One that also has write_row(row) and
    finish(extra) keeps the frame list and the details of the recording in files of its own (fiber/fiberfile.py)."""
    if "fiber" in output:
        from .fiber.fiberfile import FiberWriter
        return FiberWriter(output["wid"], output["wii"], **output["fiber"])
    if in_nwb(output):
        from .nwbmovie import NwbWriter
        extra = output["wii_extra"]
        return NwbWriter(output["wid"], extra["Channel"], info.frame_shape, extra["Frames_planned"], info.fps, info.values(extra))
    return WidWriter(output["wid"])


class FrameDetails(FrameLog):
    """The details of each frame of one movie. A note: the row of the frame and its pixels at the highest value. d: Engine._details_spec."""

    def __init__(self, d: dict, first: int):
        self.d, self.first, self.tick = d, first, None  # tick: of the first exposure, if the board has seen them
        self.light = {name: Share(*zip(*rows)) for name, rows in d["pulses"].items()}
        super().__init__(d["path"], ["frame", "start_s", "stop_s", "status", "camera_counter", "camera_time_s", "arrival_s", "exposure_tick",
                                     "saturated_px", *(f"{name}_ms" for name in self.light)], self._rows)

    def _rows(self, notes):
        rate, exposure = self.d["rate"], self.d["exposure"]
        for row, full in notes:
            n, tick = row["frame"] - self.first, row.get("tick")
            if tick is not None:
                self.tick = tick if self.tick is None else self.tick
                begin = tick - self.tick
            else:
                begin = n * self.d["cycle"] + self.d["trigger"] if self.tick is None else None
            known = begin is not None
            yield [n, round(begin / rate, 6) if known else None, round((begin + exposure) / rate, 6) if known else None, row["status"], row["counter"],
                   row.get("camera_time"), "" if row["arrival"] == "" else round(row["arrival"], 6), tick, full,
                   *(round(1000 * s.within(begin, begin + exposure) / rate, 4) for s in self.light.values())]


class _Part:
    def __init__(self, spec: dict, last_counter: int | None, info=None, ahead=None):
        self.index = spec["index"]
        self.first = spec["first"]  # its first frame, counted from the start of the recording
        self.before: _Part | None = None  # while channels still write into it
        self.outputs = spec["outputs"]
        self.writers = ahead.take() if ahead else [open_writer(o, info) for o in self.outputs]
        self.details = [FrameDetails(o["details"], self.first) if "details" in o else None for o in self.outputs]
        self.rows = [[] for _ in self.outputs]
        self.values = [ValuesFile(o["values_csv"], o.get("values_more")) if o.get("values_csv") else None for o in self.outputs]
        self.lost = LostFrames(spec["lost_file"])  # numbers in this file; before a gap in the counter: of the next frame
        self.counters: list[int] = []
        self.last_counter = last_counter  # of the frame before this part: a loss between two files is seen
        self.left = set()  # channels that went on to the next part

    def changed(self, outputs: list[dict]) -> None:
        """It is longer than planned: what its details have to say now."""
        for o, writer, new in zip(self.outputs, self.writers, outputs):
            if "wii_extra" in new:
                o["wii_extra"] = new["wii_extra"]
            if hasattr(writer, "changed"):
                writer.changed(**new["fiber"])

    def check(self) -> dict:
        """Frames lost in this part: missing in the camera counter, or blank (a trigger without a frame)."""
        before = [] if self.last_counter is None else [self.last_counter]
        c = check_counters(before + self.counters)
        if before and c.get("first_bad"):
            c["first_bad"] -= 1
        blank = [sum(r["status"] == BLANK for r in rows) for rows in self.rows]
        return {**c, "blank_per_channel": blank, "lost": max(c["missing"], sum(blank)),
                "written_per_channel": [w.frames for w in self.writers]}


class Recorder:
    WAIT_S = 10.0  # for the engine to say how it goes on; frames wait in the queue
    STUCK_S = 120.0  # nothing written for so long: the disk or the network does not answer any more

    def __init__(self, first: dict, frames_per_file: int, max_queue: int, send, write_info, done_marker=False):
        """write_info(path, extra) writes the .wii, see InfoWriter; send(kind, data) reports to the engine."""
        self.per_file = int(frames_per_file)
        self.send = send
        self.write_info = write_info
        self.done_marker = done_marker
        self.queue: queue.Queue = queue.Queue(maxsize=max_queue)
        self.max_fill = 0
        self.written = [0] * len(first["outputs"])
        self.error: str | None = None
        self._last_counter = None
        self._missing = self._blank = 0  # so far
        self._specs: dict[int, dict] = {}  # unit -> what the engine said about it
        self._ahead: dict = {}  # unit -> its files
        self._more = threading.Condition()
        self._part_of: dict[int, _Part] = {}  # unit -> the part that has its frames
        self._open: list[_Part] = []
        self._ended = threading.Event()  # no frame comes any more
        self._insist = Insist(lambda text: send("note", text), self._ended.is_set)
        self._insist_at_end = Insist(lambda text: send("note", text), self._ended.is_set, "The files of the recording that are finished now", "It is tried again")
        self._begin(0, first)  # a folder that cannot be written is found before the start
        self._finish: queue.Queue = queue.Queue()
        self._writer = threading.Thread(target=self._write_loop, name="writer", daemon=True)
        self._finisher = threading.Thread(target=self._finish_loop, name="finish files", daemon=True)
        self._writer.start()
        self._finisher.start()

    @property
    def lost(self) -> int:
        """Frames lost so far, as in _Part.check (a frame missing in the counter may also have its blank one)."""
        return max(self._missing, self._blank)

    # ---------------- camera loop
    def add_part(self, spec: dict) -> None:
        """A new file, or that the present one goes on."""
        with self._more:
            unit = spec.get("unit", spec["index"])
            part = self._part_of.get(unit)
            if part is None:
                self._specs[unit] = spec
                if not spec.get("goes_on") and any(in_nwb(o) for o in spec["outputs"]):
                    from .nwbmovie import Ahead
                    self._ahead[unit] = Ahead(*(partial(open_writer, o, self.write_info) for o in spec["outputs"]))
                self._more.notify_all()
            elif spec.get("goes_on"):  # it did so already
                part.changed(spec["outputs"])

    def put(self, k: int, frame, row: dict, while_full=None) -> None:
        """k: number of the output, None for a frame of a channel that is not saved (only its counter is looked at).
        Waits only if ~4 GB are waiting (the driver FIFO keeps buffering meanwhile). If writing has
        failed (disk full, folder gone) nothing drains the queue: raise, so that the run stops."""
        while True:
            if self.error:
                raise RuntimeError(f"writing failed: {self.error}")
            try:
                self.queue.put((k, frame, row), timeout=0.5)
                break
            except queue.Full:
                if self._insist.trouble:  # what waits in memory is still written with close(), if the disk comes back
                    raise RuntimeError(f"writing failed, and the memory for waiting frames is full: {self._insist.trouble}") from None
                if while_full:
                    while_full()
        self.max_fill = max(self.max_fill, self.queue.qsize())

    def close(self, meanwhile=None) -> None:
        """Write what is waiting and finish every file. meanwhile() is called while waiting and something happens."""
        ended = False
        self._ended.set()
        meanwhile = meanwhile or (lambda: None)
        seen, since = None, 0.0

        def tell():
            nonlocal seen, since
            if seen != (now := (list(self.written), self._writer.is_alive())):
                seen, since = now, time.perf_counter()
            if time.perf_counter() - since < self.STUCK_S:
                meanwhile()
        while self._writer.is_alive():
            if not ended:
                try:
                    self.queue.put(None, timeout=0.1)
                    ended = True
                except queue.Full:
                    pass
            self._writer.join(0.05)
            tell()
        while self._open:
            self._finish.put(self._open.pop(0))
        self._finish.put(None)
        for ahead in self._ahead.values():
            ahead.discard()
        while self._finisher.is_alive():
            self._finisher.join(0.05)
            tell()

    # ---------------- writer thread
    def _begin(self, unit: int, spec: dict) -> _Part:
        ahead = self._ahead.pop(unit, None)

        def make():
            return _Part({"first": unit * self.per_file, **spec}, self._last_counter, self.write_info, ahead)
        again = unit and ahead is None and not any("fiber" in o for o in spec["outputs"])  # else a file is there already at the second try
        part = self._insist(make, Path(spec["outputs"][0]["wid"]).parent) if again else make()
        part.before = self._open[-1] if self._open else None
        self._open.append(part)
        self._part_of[unit] = part
        for o in part.outputs:
            if o.get("wii_extra", {}).get("Raw_ending"):  # without it nothing says what the movie is, should the program be cut off
                try:
                    self.write_info(o["wii"], dict(o["wii_extra"]))
                except OSError:  # it is written again at the end
                    pass
        self.send("part_started", {"index": part.index})
        return part

    def _next(self, unit: int) -> _Part:
        """The part for the frames from here on."""
        with self._more:
            if unit not in self._specs:
                self.send("part_wanted", {"unit": unit})
                end = time.perf_counter() + self.WAIT_S
                while unit not in self._specs and time.perf_counter() < end and not self._half_full():
                    self._more.wait(0.1)
            spec = self._specs.pop(unit, None)
            if spec is None or spec.get("goes_on"):
                part = self._part_of[unit] = self._open[-1]
                if spec is None:
                    self.send("part_kept", {"unit": unit})
                else:
                    part.changed(spec["outputs"])
                return part
        return self._begin(unit, spec)

    def _half_full(self) -> bool:
        return self.queue.qsize() > self.queue.maxsize / 2

    def _write_loop(self):
        try:
            while True:
                item = self.queue.get()
                if item is None:
                    return
                k, frame, row = item
                if k is None:  # it neither opens nor ends a file
                    part = self._open[-1]
                else:
                    part = self._save(k, frame, row)
                if row["counter"] != "":
                    before, self._last_counter = self._last_counter, int(row["counter"])
                    if before is not None and self._last_counter > before + 1:
                        self._missing += self._last_counter - before - 1
                        part.lost.add(row["frame"] - part.first)
                    part.counters.append(self._last_counter)
                if k is not None:
                    self.written[k] += 1
        except Exception as error:
            self.error = str(error) or type(error).__name__

    def _save(self, k, frame, row) -> _Part:
        unit = row["frame"] // self.per_file
        part = self._part_of.get(unit) or self._next(unit)
        before = part.before
        if before is not None and k not in before.left:
            before.left.add(k)
            if len(before.left) == len(before.outputs):
                part.before = None
                self._open.remove(before)
                self._finish.put(before)
        writer = part.writers[k]
        if getattr(writer, "can_go_on", False):
            self._insist(lambda: writer.write(frame), writer.path.parent)
        else:
            writer.write(frame)
        if hasattr(writer, "write_row"):
            writer.write_row(frame, row)
        if part.values[k] is not None and (problem := part.values[k].add(row["frame"] - part.first, row)):
            self.send("note", problem)
        part.rows[k].append(row)
        if part.details[k] is not None:
            part.details[k].put((row, 0 if row["status"] == BLANK else saturated(frame, part.details[k].d["full"])))
        if row["status"] == BLANK:
            self._blank += 1
            part.lost.add(row["frame"] - part.first)
        return part

    # ---------------- finishing thread
    def _finish_loop(self):
        while True:
            part = self._finish.get()
            if part is None:
                return
            result = part.check()
            # first the frame check, so that a bad file stops the recording without waiting for the disk
            self.send("part_checked", {"index": part.index, "lost": result["lost"]})
            error = None
            t = time.perf_counter()
            for details in filter(None, part.details):
                if problem := details.close():
                    self.send("note", f"{problem}. The images are not affected.")
            for k, o in enumerate(part.outputs):
                again = self._insist_at_end if getattr(part.writers[k], "can_go_on", False) else lambda do: do()
                try:
                    again(partial(part.writers[k].close, wait_for_disk=not self._writer.is_alive()))
                    if part.values[k] is not None and (problem := part.values[k].close()):
                        self.send("note", problem)
                    if result["lost"] and not in_nwb(o):
                        again(partial(self._write_rows, o["frames_csv"], part.rows[k], part.first))
                    extra = dict(o.get("wii_extra", {}))
                    extra["Frames_saved"] = part.writers[k].frames
                    extra["Frames_blank"] = result["blank_per_channel"][k]
                    extra["Frames_missing_camera_counter"] = result["missing"]
                    if in_nwb(o):
                        part.writers[k].finish(self.write_info.values(extra), self._columns(part.rows[k]) if result["lost"] else None)
                    elif hasattr(part.writers[k], "finish"):
                        part.writers[k].finish(result)
                    else:
                        again(partial(self.write_info, o["wii"], extra))
                    if self.done_marker:  # tells the online compressor that the file is complete
                        with open(str(o["wid"]) + ".done", "w") as f:
                            f.write(str(part.writers[k].frames))
                except Exception as e:
                    error = error or str(e) or type(e).__name__
            if error is None:
                part.lost.delete()
            elif not self.error:
                self.error = error
            self.send("part_done", {"index": part.index, **result, "written": sum(result["written_per_channel"]),
                                    "received": len(part.counters), "max_queue": self.max_fill,
                                    "write_error": error, "finish_s": round(time.perf_counter() - t, 3)})

    @staticmethod
    def _columns(rows) -> dict:
        """What _write_rows writes, for the file that has it inside. A number that there is not: -1, nan."""
        out = {"blank": [int(r["status"] == BLANK) for r in rows], "camera_counter": [-1 if r["counter"] == "" else int(r["counter"]) for r in rows],
               "arrival_s": [float("nan") if r["arrival"] == "" else float(r["arrival"]) for r in rows]}
        if any("tick" in r for r in rows):
            out["exposure_tick"] = [int(r["tick"]) if r.get("tick", "") != "" else -1 for r in rows]
        return out

    @staticmethod
    def _write_rows(path, rows, first_frame: int):
        with open(path, "w", encoding="utf-8") as f:
            # status: ok, or blank = all-zero frame put where a trigger gave no frame (exposure log).
            # arrival_s counts from the start of the whole recording, frame from the start of this file
            # exposure_tick: only from a camera that runs at its own rate, the start of the exposure on the board's clock
            ticks = any("tick" in r for r in rows)
            f.write("frame,camera_counter,arrival_s,status" + (",exposure_tick" if ticks else "") + "\n")
            for r in rows:
                a = f"{r['arrival']:.6f}" if r["arrival"] != "" else ""
                f.write(f"{r['frame'] - first_frame},{r['counter']},{a},{r['status']}" + (f",{r.get('tick', '')}" if ticks else "") + "\n")


class InfoWriter:
    """write_info for Recorder: the .wii with what the camera job knows, or the same values for a file that has them inside."""

    def __init__(self, job: dict, frame_shape, exposure_log: bool):
        self.job, self.frame_shape, self.exposure_log = job, tuple(frame_shape), exposure_log

    @property
    def fps(self) -> float:
        return self.job["fps"]

    def _about(self, extra: dict) -> tuple:
        extra = dict(extra)
        if self.exposure_log:
            extra["Exposure_log"] = "camera exposure output"
        else:
            extra.pop("Frames_blank", None)
        return self.fps, self.job.get("wii_exposure_s", self.job["exposure_s"]) * 1e3, self.job["roi"], self.frame_shape, extra

    def values(self, extra: dict) -> dict:
        return dict(wii_values(*self._about(extra)))

    def __call__(self, path, extra: dict) -> None:
        write_wii(path, *self._about(extra))
