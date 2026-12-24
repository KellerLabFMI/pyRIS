"""The files of one camera during a recording (used in the camera process).

Cameras, LEDs and board run once for the whole recording. Only the writer thread knows about files: at a
fixed frame number it opens the next one and goes on, while frames wait in the write queue. A second thread
finishes the old file (flush to disk, frames csv, .wii), so neither the camera nor the next file waits for it.

A part is one file per channel of this camera, under one stack ID:
  {"index": 0, "outputs": [{"wid", "wii", "frames_csv", "wii_extra"}, ...],
   "lost_file": the temporary file of lostframes.py}
The frames csv is written only if frames were lost.
The first part comes with the job; the engine sends each next one well before it is needed.
"""

from __future__ import annotations

import queue
import threading
import time

from .exposure_log import BLANK
from .lostframes import LostFrames
from .widfile import WidWriter, check_counters, write_wii


def open_writer(output: dict):
    """The writer of one movie: write(frame), frames, close(wait_for_disk). One that also has write_row(row) and
    finish(extra) keeps the frame list and the details of the recording in files of its own (fiber/fiberfile.py)."""
    if "fiber" in output:
        from .fiber.fiberfile import FiberWriter
        return FiberWriter(output["wid"], output["wii"], **output["fiber"])
    return WidWriter(output["wid"])


class _Part:
    def __init__(self, spec: dict, last_counter: int | None):
        self.index = spec["index"]
        self.outputs = spec["outputs"]
        self.writers = [open_writer(o) for o in self.outputs]
        self.rows = [[] for _ in self.outputs]
        self.lost = LostFrames(spec["lost_file"])  # numbers in this file; before a gap in the counter: of the next frame
        self.counters: list[int] = []
        self.last_counter = last_counter  # of the frame before this part: a loss between two files is seen
        self.left = set()  # channels that went on to the next part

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
    WAIT_S = 10.0  # for the names of the next files, if the engine is late; frames wait in the queue
    STUCK_S = 120.0  # nothing written for so long: the disk or the network does not answer any more

    def __init__(self, first: dict, frames_per_file: int, max_queue: int, send, write_info, done_marker=False):
        """write_info(path, extra) writes the .wii; send(kind, data) reports to the engine."""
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
        self._specs = {first["index"]: first}
        self._more = threading.Condition()
        self._open: dict[int, _Part] = {}
        self._begin(first["index"])  # a folder that cannot be written is found before the start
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
        with self._more:
            self._specs[spec["index"]] = spec
            self._more.notify_all()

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
                if while_full:
                    while_full()
        self.max_fill = max(self.max_fill, self.queue.qsize())

    def close(self, meanwhile=None) -> None:
        """Write what is waiting and finish every file. meanwhile() is called while waiting and something happens."""
        ended = False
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
        for i in sorted(self._open):
            self._finish.put(self._open.pop(i))
        self._finish.put(None)
        while self._finisher.is_alive():
            self._finisher.join(0.05)
            tell()

    # ---------------- writer thread
    def _begin(self, index: int) -> _Part:
        with self._more:
            end = time.perf_counter() + self.WAIT_S
            while index not in self._specs and time.perf_counter() < end and not self._half_full():
                self._more.wait(0.1)
            if index not in self._specs:
                raise RuntimeError("no stack ID for the next file")
            spec = self._specs.pop(index)
        part = self._open[index] = _Part(spec, self._last_counter)
        self.send("part_started", {"index": index})
        return part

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
                    part = self._open[max(self._open)]
                else:
                    part = self._save(k, frame, row)
                if row["counter"] != "":
                    before, self._last_counter = self._last_counter, int(row["counter"])
                    if before is not None and self._last_counter > before + 1:
                        self._missing += self._last_counter - before - 1
                        part.lost.add(row["frame"] - part.index * self.per_file)
                    part.counters.append(self._last_counter)
                if k is not None:
                    self.written[k] += 1
        except Exception as error:
            self.error = str(error) or type(error).__name__

    def _save(self, k, frame, row) -> _Part:
        index = row["frame"] // self.per_file
        part = self._open.get(index) or self._begin(index)
        before = self._open.get(index - 1)
        if before is not None and k not in before.left:
            before.left.add(k)
            if len(before.left) == len(before.outputs):
                self._finish.put(self._open.pop(index - 1))
        writer = part.writers[k]
        writer.write(frame)
        if hasattr(writer, "write_row"):
            writer.write_row(frame, row)
        part.rows[k].append(row)
        if row["status"] == BLANK:
            self._blank += 1
            part.lost.add(row["frame"] - index * self.per_file)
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
            for k, o in enumerate(part.outputs):
                try:
                    part.writers[k].close(wait_for_disk=not self._writer.is_alive())
                    if result["lost"]:
                        self._write_rows(o["frames_csv"], part.rows[k], part.index * self.per_file)
                    extra = dict(o.get("wii_extra", {}))
                    extra["Frames_saved"] = part.writers[k].frames
                    extra["Frames_blank"] = result["blank_per_channel"][k]
                    extra["Frames_missing_camera_counter"] = result["missing"]
                    if hasattr(part.writers[k], "finish"):
                        part.writers[k].finish(result)
                    else:
                        self.write_info(o["wii"], extra)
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


def info_writer(job: dict, frame_shape, exposure_log: bool):
    """write_info for Recorder: the .wii with what the camera job knows."""
    def write(path, extra):
        if exposure_log:
            extra["Exposure_log"] = "camera exposure output"
        else:
            extra.pop("Frames_blank", None)
        write_wii(path, job["fps"], job.get("wii_exposure_s", job["exposure_s"]) * 1e3, job["roi"], frame_shape,
                  extra)
    return write
