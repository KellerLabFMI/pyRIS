"""The acquisition process of a two-photon setup: scanner and digitizer, and the writer of the files.

  digitizer -> loop (mean of lines and frames, which frame is saved?) -> queue -> writer thread -> .bin
                   \\-> display thread: a running average in shared memory, and the ROI traces of every frame

The recording comes first. The loop never waits for the display: it only hands over a reference to the frame. As soon as frames
wait for longer to be read or written, the display pauses until they do not, and goes on at half the rate; Python's search for unused memory is
off while a recording runs. Only the display may skip frames. A frame that the digitizer lost is written as a blank one, so that all others stay at
their time; blank frames are marked in <file>_frames.csv (../lostframes.py).

Commands: ("open",) ("start", job) ("segment", {...}) ("part", {...}) ("grab", {...}) ("line_offset", samples)
("display", {...}) ("flicker", (mode, times)) ("resonance", on) ("stop",) ("quit",)
"""

from __future__ import annotations

import gc
import math
import queue
import threading
import time
from collections import deque
from functools import partial
from pathlib import Path

import numpy as np

from ... import drivers
from .. import savefile
from ..framelog import saturated
from ..growing import Insist
from ..lostframes import LostFrames
from ..alone import Alone
from ..workers import Preview, _high_priority, _keep_awake, _queue_bytes
from ..nwbmovie import TWO_PHOTON, Ahead, NwbWriter
from .binfile import BinWriter, ini_texts, ini_time, write_frames_csv, write_ini
from .scan import GALVOS, MEMS


OF_THE_RUN = ("start", "stop", "segment", "part", "shutter")  # commands without which a run cannot go on. If another one fails it does
DETAILS_S = 0.5  # so often the details of the frames go to the program


class BinPreview(Preview):
    dtype, saturated = np.int16, 32767


class Writer(threading.Thread):
    """Writes the frames one after the other into the files of the recording. Each frame: [channel, line, pixel], with all
    channels; part["channels"] are the numbers of those that have a file."""

    WAIT_S = 10  # for the engine to say how it goes on
    clock_mhz = None  # pulses of the laser as they were counted before the scan, if they are its clock: for the files

    def __init__(self, plan, tell, sizes=()):
        """sizes: frames of each file as planned. At each of these changes the engine sends the next file, or, if there is no stack ID, that the present one
        goes on ("goes_on"). The writer asks if it knows nothing, and if no answer comes it goes on in the same file and says so."""
        super().__init__(name="writer", daemon=True)
        self.plan, self.tell, self.sizes = plan, tell, list(sizes)
        self.unit, self._said = 0, None  # which of the sizes is being written; what the engine said about the next one
        self.q, self.parts, self.ending = queue.Queue(), queue.Queue(), threading.Event()
        self.error, self.written, self.max_waiting = "", 0, 0
        self._insist = Insist(lambda text: tell("note", text), self.ending.is_set)
        self.limit = max(20, int(_queue_bytes() / (plan.frame_bytes * plan.channels)))
        self.start()

    def put(self, frame, note=None) -> None:
        """frame None: a lost one. note: see framedetails.py."""
        self.max_waiting = max(self.max_waiting, self.q.qsize())
        if self.q.qsize() > self.limit:
            raise RuntimeError(f"writing failed, and the memory for waiting frames is full: {why}" if (why := self._insist.trouble) else
                               "the disk is too slow: the memory for waiting frames is full")
        self.q.put(("frame", frame, note))

    def finish(self, waiting=lambda: None) -> None:
        """Returns when the files are closed. waiting() is called meanwhile."""
        self.ending.set()
        self.q.put(("end", None, None))
        while self.is_alive():
            self.join(0.5)
            waiting()

    def add(self, part: dict) -> None:
        """The next file, or that the present one goes on. Files that take a moment to be made are made now, before they are needed."""
        if "bin" in part and not part.get("goes_on") and part["bin"] and part["bin"][0].endswith(".nwb"):
            part["ahead"] = Ahead(*(partial(self._nwb, path, ini["values"], part["frames"]) for path, ini in zip(part["bin"], part["ini"])))
        self.parts.put(part)

    def _nwb(self, path: str, values: dict, frames: int) -> NwbWriter:
        return NwbWriter(path, Path(path).stem.rpartition("_")[2], self.plan.shape, frames, self.plan.frame_rate_hz, ini_texts(values), TWO_PHOTON)

    def _first_part(self) -> dict | None:
        while True:
            try:
                return self.parts.get(timeout=0.2)
            except queue.Empty:
                if self.ending.is_set():
                    return None

    def _heard(self, unit: int) -> dict | None:
        """What the engine has said about this one of the sizes, without waiting."""
        while self._said is None or self._said["unit"] < unit:
            try:
                self._said = self.parts.get_nowait()
            except queue.Empty:
                return None
        return self._said if self._said["unit"] == unit else None

    def _take(self) -> dict | None:
        said, self._said = self._said, None
        return said

    def _next_part(self) -> dict | None:
        """The next file, or that the present one goes on. None: nothing was heard, so it goes on."""
        unit = self.unit + 1
        if self._heard(unit) is None:
            self.tell("part_wanted", {"unit": unit})
            end = time.monotonic() + self.WAIT_S
            while self._heard(unit) is None and not self.ending.is_set() and time.monotonic() < end and self.q.qsize() < self.limit / 2:
                time.sleep(0.02)
        self.unit = unit
        if self._heard(unit) is None:
            self.tell("part_kept", {"unit": unit})
            return None
        return self._take()

    def _longer(self, part: dict, more: int) -> dict:
        """What the engine would say about a file that gets so many more frames. It cannot answer any more once the last frame was read."""
        (a, b), ini = part["mean_of"], [{**i, "values": dict(i["values"])} for i in part["ini"]]
        for values in (i["values"] for i in ini):
            if "pyris.frames_planned" in values:
                file, _, of = values["pyris.file_of_recording"].partition(" of ")
                values.update({"pyris.frames_planned": (part["frames"] + more) // self.plan.layers, "pyris.file_of_recording": f"{file} of {int(of) - 1}"})
        return {"mean_of": (a, b + more if (a, b) == (0, part["frames"]) else b), "ini": ini}

    def _list_lost(self, movies, lost, frames: int, folder) -> None:
        """In a thread of its own: the folder can be on a server that does not answer, and the next images are to be written."""
        insist = Insist(lambda text: self.tell("note", text), self.ending.is_set, "The list of lost frames", "It is tried again")
        try:
            write_frames_csv(movies, lost.numbers, frames, folder, insist)
        except Exception as error:  # the temporary file stays
            self.tell("note", f"The list of lost frames could not be written: {error}. The numbers are in {lost.path}.")
        else:
            lost.delete()

    def run(self):
        part, files, n, lost, total, count = self._first_part(), [], 0, None, None, None  # count: frames in the mean of each layer
        is_open = False
        details, told = [], 0.0  # of the frames since they were last sent
        beside = []  # threads that write what is not raw data

        def send_details():
            nonlocal details, told
            if details:
                self.tell("frame_details", {"index": part["index"], "notes": details})
            details, told = [], time.perf_counter()

        def change(new):
            """More of this file than planned. new: what its details have to say now."""
            a, b = new["mean_of"]
            if a >= n and total is not None:  # its reference image comes from what follows
                total[:], count[:] = 0, 0
            for old, ini in zip(part["ini"], new["ini"]):
                if old["time_now"]:
                    ini["values"]["time"] = old["values"]["time"]
                counted(ini)
            part.update(mean_of=(a, b), ini=new["ini"], changed=True)

        def counted(ini):
            if self.clock_mhz:
                ini["values"]["pyris.laser_clock_mhz"] = round(self.clock_mhz, 6)

        def close():
            for f in files:
                self._insist(f.close) if getattr(f, "can_go_on", False) else f.close()
            if not is_open:
                return
            send_details()
            problem = self.error
            if "ahead" in part:
                blank = np.isin(np.arange(n), lost.numbers).astype(np.uint8)
                for f, ini in zip(files, part["ini"]):
                    try:
                        f.finish({**ini_texts(ini["values"]), "Frames_saved": f.frames}, {"blank": blank} if blank.any() else None)
                    except (OSError, RuntimeError, KeyError) as error:
                        problem = problem or f"{f.path.name} was not closed as it should be: {error}"
            elif part.get("changed"):
                for ini in part["ini"]:
                    try:
                        Path(ini["path"] + ".new").unlink(missing_ok=True)
                        write_ini(ini["path"] + ".new", ini["values"])
                        savefile.replace(ini["path"] + ".new", ini["path"])
                    except OSError as error:
                        problem = problem or f"{Path(ini['path']).name} has the number of frames that was planned first: {error}"
            if "ahead" not in part and lost.numbers:
                beside.append(threading.Thread(target=self._list_lost, args=([f.path for f in files], lost, n, part["records"]), name="list lost frames", daemon=True))
                beside[-1].start()
            else:
                lost.delete()
            try:
                mean = None if total is None else np.clip(total / np.maximum(count, 1)[:, None, None, None], -32768, 32767).astype(np.int16)
            except MemoryError:
                mean = None
            self.tell("part_done", {"index": part["index"], "written": n, "lost": len(lost.numbers), "mean": mean,
                                    "error": problem})
        try:
            while True:
                kind, frame, note = self.q.get()
                if kind == "end":
                    break
                if self.error:
                    continue  # empties the queue; what is on the disk stays valid
                if is_open and n == part["frames"]:
                    new = self._next_part()
                    if new is None or new.get("goes_on"):
                        change(new or self._longer(part, self.sizes[self.unit]))
                        part["frames"] += self.sizes[self.unit]
                    else:
                        close()
                        part, is_open = new, False
                elif is_open and self._heard(self.unit) is not None:  # late: it goes on in this file already
                    said = self._take()
                    if said.get("goes_on"):
                        change(said)
                if not is_open:
                    n, lost, files = 0, LostFrames(part["lost_file"]), []
                    try:
                        total = np.zeros((self.plan.layers, self.plan.channels, *self.plan.shape), np.int64)
                    except MemoryError:  # there is no mean image then; the frames are saved
                        total = None
                    count = np.zeros(self.plan.layers, int)
                    if "ahead" in part:
                        files = part["ahead"].take()
                    for path, ini in zip(part["bin"], part["ini"]):
                        if ini["time_now"]:  # of a z series: when its frames come is not known before
                            ini["values"]["time"] = ini_time(time.time())
                        counted(ini)
                        if "ahead" not in part:
                            files.append(self._insist(partial(BinWriter, path, self.plan.shape), Path(path).parent))
                            write_ini(ini["path"], ini["values"], self._insist)
                    is_open = True
                    self.tell("part_started", {"index": part["index"]})
                blank = frame is None
                if blank:
                    lost.add(n)
                    frame = np.zeros((self.plan.channels, *self.plan.shape), np.int16)
                elif total is not None and part["mean_of"][0] <= n < part["mean_of"][1]:
                    total[n % self.plan.layers] += frame
                    count[n % self.plan.layers] += 1
                for f, k in zip(files, part["channels"]):
                    if getattr(f, "can_go_on", False):
                        self._insist(partial(f.write, frame[k]), f.path.parent)
                    else:
                        f.write(frame[k])
                if note is not None:  # after the frame is written
                    details.append((n, *note, blank, [0 if blank else saturated(frame[k], BinPreview.saturated) for k in part["channels"]]))
                    if time.perf_counter() - told > DETAILS_S:
                        send_details()
                n += 1
                self.written += 1
                if n == part["frames"] and self.unit + 1 < len(self.sizes) and not (self._heard(self.unit + 1) or {"goes_on": 1}).get("goes_on"):
                    close()  # the next frame can be a while away
                    part, files, is_open = self._next_part(), [], False
        except Exception as error:
            self.error = str(error) or type(error).__name__
            self.tell("error", f"The recording could not be written: {self.error}")
            while self.q.get()[0] != "end":
                pass
        try:
            close()
        except Exception as error:
            self.tell("error", f"The end of the recording could not be written: {error}")
        for thread in beside:
            thread.join()
        left = [self._said] if self._said else []
        while not self.parts.empty():
            left.append(self.parts.get_nowait())
        for made in (part if not is_open else None, *left):  # files that were made for nothing
            if made and "ahead" in made:
                made["ahead"].discard()


class Display:
    """Running average of the layer on screen, and the traces of the ROIs from every frame, in a thread of its own.

    Saving comes first. If the computer falls behind, the traces pause first and the images only if that was not enough; what is left out here is in the file.
    ROIs that a trigger waits for are read as long as there are images."""

    # With more frames than this to be read or written, and more time in them than this, the display pauses. A disk now and then takes 0.1 to 0.2 s for a
    # write. That is no danger: there is memory for seconds.
    MAX_WAITING, MAX_WAITING_S = 6, 0.5
    TRACES_WAITING_S, TRACES_LATE = 0.2, 10  # the traces pause earlier: with so much time in these frames, or with so many frames that wait for this thread
    TRACES_HOLD_S = 1.0  # so long neither may be, before they go on
    MIN_HZ, RECOVER_S = 0.5, 10.0
    HOLD_S, LONGEST_HOLD_S = 0.5, 5.0  # so long nothing may wait before it goes on. Twice as long each time that it pauses again within RECOVER_S
    ROOM = 30  # frames that may wait for this thread; more are left out here, never in the file

    def __init__(self, plan, previews, failed=lambda text: None, quick=None, was_paused=lambda pause: None):
        """quick: gets the ROIs of each volume at once, for triggers (engine/triggers/quick.py). was_paused: told after each pause, for the log file."""
        self.was_paused, self._pause, self._hold_s = was_paused, None, self.HOLD_S  # _pause: {"began", "unread", "unwritten"} while it lasts
        self._went_on = -math.inf
        self._traces, self._traces_until = None, 0.0  # as _pause, and until when they pause at least
        self._reads = True  # the ROIs of the present round of layers
        self.plan, self.previews, self.failed, self.quick = plan, previews, failed, quick
        self.on, self.hz, self.average, self.layer = True, 20.0, 1, 0
        self.key, self.jobs, self.trace, self._t, self._last = 0, [], deque(), 0.0, deque()
        self._sum = None
        self.share, self.slowed = 1.0, 0  # of the wanted rate; how often it was halved
        self._hold_until, self._changed = 0.0, time.perf_counter()
        self._todo, self._wake, self._i = deque(), threading.Event(), 0
        self._thread = None

    # ---- called by the loop: these return at once
    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="display", daemon=True)
        self._thread.start()

    def tell(self, d: dict) -> None:
        self._todo.append((None, d, 0.0))
        self._wake.set()

    def offer(self, i: int, frame, unread: int, unwritten: int = 0) -> None:
        """unread: scans that wait in the digitizer. unwritten: frames that wait for the disk."""
        now = time.perf_counter()
        late_s = unread / self.plan.scan_rate_hz + unwritten / self.plan.frame_rate_hz if unread + unwritten > self.MAX_WAITING else 0.0
        self._pause_traces(now, late_s, unread, unwritten)
        if late_s > self.MAX_WAITING_S:
            if self._pause is None:
                self._pause = {"began": now, "unread": 0, "unwritten": 0}
                self._hold_s = min(self.LONGEST_HOLD_S, 2 * self._hold_s) if now - self._went_on < self.RECOVER_S else self.HOLD_S
                self.share, self.slowed = max(self.MIN_HZ / max(self.hz, self.MIN_HZ), self.share / 2), self.slowed + 1
            self._pause.update(unread=max(unread, self._pause["unread"]), unwritten=max(unwritten, self._pause["unwritten"]))
            self._hold_until, self._changed = now + self._hold_s, now
            return
        if now < self._hold_until:
            return
        self._go_on(now)
        if len(self._todo) > self.ROOM:
            return
        if self.share < 1 and now - self._changed > self.RECOVER_S:
            self.share, self._changed = min(1.0, self.share * 1.5), now
        self._todo.append((i, frame, now))
        self._wake.set()

    def _pause_traces(self, now: float, late_s: float, unread: int, unwritten: int) -> None:
        if late_s > self.TRACES_WAITING_S or len(self._todo) > self.TRACES_LATE:
            if self._traces is None:
                self._traces = {"began": now, "unread": 0, "unwritten": 0}
            self._traces.update(unread=max(unread, self._traces["unread"]), unwritten=max(unwritten, self._traces["unwritten"]))
            self._traces_until = now + self.TRACES_HOLD_S
        elif self._traces is not None and now >= self._traces_until:
            self._traces_go_on(now)

    def _traces_go_on(self, now: float) -> None:
        pause, self._traces = self._traces, None
        if pause is not None and self.jobs:
            self.was_paused({"what": "traces", "seconds": now - pause["began"], "unread": pause["unread"], "unwritten": pause["unwritten"]})

    def _go_on(self, now: float) -> None:
        pause, self._pause = self._pause, None
        if pause is not None:
            self._went_on = now
            self.was_paused({"what": "images", "seconds": now - pause["began"], "unread": pause["unread"], "unwritten": pause["unwritten"]})

    @property
    def paused(self) -> bool:
        return self._pause is not None

    def close(self) -> None:
        now = time.perf_counter()
        self._go_on(now)
        self._traces_go_on(now)
        thread, self._thread = self._thread, None
        if thread is not None:
            self._todo.clear()
            self._todo.append((None, None, 0.0))
            self._wake.set()
            thread.join(timeout=5)

    # ---- in the thread
    def _loop(self) -> None:
        while True:
            self._wake.wait()
            self._wake.clear()
            while self._todo:
                i, what, came = self._todo.popleft()
                if i is None and what is None:
                    return
                try:
                    self.set(what) if i is None else self.frame(i, what, came)
                except Exception as error:  # what only the screen needs must not end a recording
                    self.failed(str(error) or type(error).__name__)
                    return

    def set(self, d: dict) -> None:
        self.on, self.hz = d.get("on", self.on), float(d.get("hz", self.hz))
        average, layer = max(1, int(d.get("average", self.average))), min(int(d.get("layer", self.layer)), self.plan.layers - 1)
        if (average, layer) != (self.average, self.layer):
            self.average, self.layer = average, layer
            self._last.clear()
            self._sum = None
        if "regions" in d:
            same, self.key, self.jobs = d["key"] == self.key and len(d["regions"]) == len(self.jobs), d["key"], []  # moved with the animal: no gap
            h, w = self.plan.shape
            for region in d["regions"]:  # in pixels of the frame
                y0, y1, mask = region.mask(h, w, stamp=0)
                hidden = max(0, self.plan.flyback_lines - y0)  # not part of the image
                y0, mask = y0 + hidden, mask[hidden:]
                cols = np.flatnonzero(mask.any(axis=0))
                if not len(cols):
                    self.jobs.append(None)
                    continue
                x = slice(int(cols[0]), int(cols[-1]) + 1)
                inside = mask[:, x]
                self.jobs.append((min(region.layer, self.plan.layers - 1), slice(y0, y1), x, None if inside.all() else inside))
            if not same:
                self._row = [[np.nan] * len(self.jobs) for _ in range(self.plan.channels)]

    def frame(self, i: int, frame, came: float = 0.0) -> None:
        """came: when it was there (perf_counter)."""
        layer = i % self.plan.layers
        if layer == 0:  # whole rounds: never the means of two times in one row
            self._reads = self._traces is None or self.quick is not None and self.quick.wanted
        for k, job in enumerate(self.jobs if self._reads else ()):
            if job is not None and job[0] == layer:
                cut = frame[:, job[1], job[2]]
                for c in range(len(cut)):
                    self._row[c][k] = float(cut[c].mean() if job[3] is None else cut[c][job[3]].mean())
        if self.jobs and self._reads and layer == self.plan.layers - 1:
            row = [list(r) for r in self._row]
            if self._traces is None:
                self.trace.append((self.key, (i // self.plan.layers / self.plan.rate_hz, row)))
            if self.quick is not None:
                self.quick.offer(self.key, came, row)
        if not self.on or layer != self.layer:
            return
        if i - self._i > 3 * self.plan.layers:  # after a pause: not together with images from before
            self._last.clear()
            self._sum = None
        self._i = i
        if self._sum is None:
            self._sum = np.zeros(frame.shape, np.int32)
        self._sum += frame
        self._last.append(frame)
        if len(self._last) > self.average:
            self._sum -= self._last.popleft()
        now = time.perf_counter()
        if now - self._t >= 1 / (self.hz * self.share):
            self._t = now
            shown = (self._sum // len(self._last)).astype(np.int16) if len(self._last) > 1 else frame
            for preview, channel in zip(self.previews, shown):
                preview.put(channel, i, i // self.plan.layers)

    def take_traces(self) -> dict:
        """key -> rows, since the last call."""
        out: dict = {}
        for _ in range(len(self.trace)):
            key, row = self.trace.popleft()
            out.setdefault(key, []).append(row)
        return out


class Averager:
    """Makes the frames that are shown and saved out of those that are scanned: line_average lines after one another become one line, and
    frame_average frames of a layer one frame. The numbers are added whole and rounded once. Of a frame with a part that was lost the
    others are averaged; one of which nothing came is left out, so it counts as lost."""

    def __init__(self, plan):
        self.plan = plan
        self.on = plan.line_average > 1 or plan.frame_average > 1
        self.incomplete = 0  # frames that have fewer scans in them than wanted
        self.scans: dict = {}  # number of a frame that has such -> how many
        self._open: dict = {}  # number of the frame -> [sum, scans in it]

    def _lines(self, frame) -> np.ndarray:
        """The sum of the scans of each line."""
        n = self.plan.line_average
        if n == 1:
            return frame.astype(np.int32)
        out = frame[:, ::n].astype(np.int32)
        for k in range(1, n):
            out += frame[:, k::n]
        return out

    @staticmethod
    def _mean(total, n: int) -> np.ndarray:
        return ((total + n // 2) // n).astype(np.int16)

    def lines(self, frame) -> np.ndarray:
        """One frame as it was scanned, only the lines averaged."""
        return frame if self.plan.line_average == 1 else self._mean(self._lines(frame), self.plan.line_average)

    def add(self, i: int, frame) -> list:
        """i: number of the frame as scanned. [(number, frame)] of what is ready now, in their order."""
        if not self.on:
            return [(i, frame)]
        p, ready = self.plan, []
        turn, layer = divmod(i, p.layers)
        number = turn // p.frame_average * p.layers + layer
        for old in sorted(k for k in self._open if k < number and self.ends(k) < i):  # their last scan was lost
            ready.append(self._close(old))
        total = self._lines(frame)
        if number in self._open:
            self._open[number][0] += total
            self._open[number][1] += 1
        else:
            self._open[number] = [total, 1]
        if i == self.ends(number):
            ready.append(self._close(number))
        return ready

    def ends(self, number: int) -> int:
        """The last scan of a frame."""
        turn, layer = divmod(number, self.plan.layers)
        return ((turn + 1) * self.plan.frame_average - 1) * self.plan.layers + layer

    def forget(self) -> None:
        """What is not complete: the scan has ended."""
        self._open.clear()

    def _close(self, number: int) -> tuple:
        total, n = self._open.pop(number)
        if n < self.plan.frame_average:
            self.incomplete += 1
            self.scans[number] = n
        return number, self._mean(total, n * self.plan.line_average)


NO_IMAGE = "no image came for {:g} s. Check the resonant scanner and its line trigger."
NO_SAMPLES = "no image came for {:g} s. Check the analog inputs of the board."


class Run:
    """One live view or recording. With job["restarts"] each file is a scan of its own: at its end the shutter closes, the scanner and the digitizer stop,
    and they start again for the next file. So a program that records the shutter and the galvo makes a file for each of them, too."""

    MOVES_S = 0.2  # two galvos: from the start until they surely move
    REST_S = 1.2  # so long the galvo stands still between two such scans: the auxiliary recorder keeps 1 s before the shutter opens, and what moves in it is taken for images

    def __init__(self, job, scanner, digitizer, previews, tell, quick=None):
        self.plan, self.job, self.tell = job["plan"], job, tell
        self.scanner, self.digitizer = scanner, digitizer
        self.display = Display(self.plan, previews, lambda text: tell("display_failed", text), quick, lambda pause: tell("display_paused", pause))
        self.display.set(job.get("display", {}))
        self.total = job.get("rounds")  # to be saved; None: live view
        self.writer = Writer(self.plan, tell, job.get("sizes") or [self.total]) if self.total else None
        self.averager, self.scanned = Averager(self.plan), 0  # scanned: number of the next frame as the scanner makes it; next: as it is saved
        self.details = bool(job.get("details"))  # of each frame: framedetails.py
        self.segment, self.next, self.lost, self.saved, self.ended = None, 0, 0, 0, False
        self._t = 0.0
        self.max_unread = 0  # scans that waited in the digitizer
        # The first frames of the card, which do not count. A recording has them all: its first image is the first movement of the galvo that others record
        self.dark = math.ceil(float(scanner.cfg["digitizer"]["dark_ms"]) / 1000 * self.plan.look_rate_hz) * self.plan.layers
        self.waits = self.dark > 0  # the shutter does, for the first frame
        self.ramp_s = float(scanner.cfg["mems"]["ramp_ms"]) / 1000 if self.plan.mirrors == MEMS else 0.0  # until the mirror swings fully
        self.rests = self.plan.mirrors in (GALVOS, MEMS)  # without a resonant mirror the beam stands still until the scan has begun
        if self.rests:  # these are over once the shutter is open
            opens_s = float(scanner.cfg["scanner"]["shutter_open_ms"]) / 1000 + self.MOVES_S + self.ramp_s
            self.dark = max(self.dark, math.ceil(opens_s * self.plan.look_rate_hz) * self.plan.layers)
            self.waits = False
        elif self.writer is not None:
            self.dark = 0
        self.early, self.unlit, self.lit_from = None, False, 0  # unlit: the shutter still waits; lit_from: the first frame that is shown
        self.unit, self.known = 0, set()  # which file of a recording it is, counted as the writer does; of which the next ones are known
        self.changes = np.cumsum(job["sizes"])[:-1].tolist() if job.get("restarts") and self.writer else []  # the frames with which the next files begin
        if self.changes:
            self.writer.WAIT_S = 0  # what is not known when a file ends comes too late: the scan went on
        self.first = 0  # the frame with which this scan began
        self.begins_at, self.tried, self.start_s = None, False, 0.0  # when the next scan begins; whether that failed once; from the start to the first line
        self.origin = 0  # the round with which the first segment began
        self.no_frames_s, self._last = float(scanner.cfg["scanner"]["no_frames_s"]), time.monotonic()
        if self.rests or self.plan.line_average > 1:  # a frame can take longer than that
            self.no_frames_s += 2 / self.plan.scan_rate_hz
        self.windows = list(job.get("means") or [])  # [first, end) of frames whose mean images are wanted (head.py)
        self._mean = [0, None, 0]  # which window, sum, frames
        self.keeper, self._dark_told = None, 0  # of the holograms: pulses that got no light
        self.grab = None  # {"number", "from", "left", ...}, see take
        first = job.get("segment")
        if first:  # from the very first frame
            self.segment = (first["number"], 0, first["rounds"] * self.plan.layers)

    def start(self):
        if self.job.get("timing"):
            for device in (self.scanner, self.digitizer):  # each has a copy of the settings of its own
                device.cfg["digitizer"].update(self.job["timing"])
        self.display.start()
        pulses = self.job.get("pulses")
        if pulses is not None and self.dark:  # they are counted from the first line of the card, all else from the first frame with light
            pulses = pulses.later(self.dark * self.plan.swept_lines)
        self._begin(pulses)
        self.keeper = self.scanner.keeper or self.digitizer.keeper if pulses is not None and pulses.patterns else None
        if self.unlit:
            self._light()
        self._last = time.monotonic()

    def _begin(self, pulses=None) -> None:
        self.digitizer.pulses = pulses
        self.scanner.calm = self.segment is not None
        self.scanner.start(self.plan, pulses)
        self.digitizer.set_line_offset(self.job.get("line_offset", 0))
        if not self.dark and not self.waits:
            self.scanner.set_shutter(True)
        self.unlit = self.waits
        self.digitizer.start(self.plan)
        self._last = time.monotonic()
        self.scanner.go()
        if self.scanner.clock_mhz:
            self.tell("laser_clock", self.scanner.clock_mhz)
            if self.writer is not None:
                self.writer.clock_mhz = self.scanner.clock_mhz
        if self.rests:
            self._light_when_moving()

    def _light_when_moving(self) -> None:
        """Two galvos: a frame takes long, so the shutter opens during the first one. What has begun before is left out by step()."""
        begin = time.monotonic()
        while not self.scanner.moving():
            if self.scanner.problem:
                raise RuntimeError(self.scanner.problem)
            if time.monotonic() - begin > 2 + self.ramp_s:
                raise RuntimeError("the mirrors do not start to move, so the shutter stays closed.")
            time.sleep(0.005)
        self.scanner.set_shutter(True)
        begun = math.ceil((time.monotonic() - begin) * self.plan.scan_rate_hz)
        if begun > self.dark:
            self.tell("problem", f"The first {begun - self.dark} frames are dark: the shutter opened late (scanner.shutter_open_ms).")

    def _light(self) -> None:
        """Opens the shutter once frames come: before, the card gives no line pulse, and the beam would stand on one line of the sample. In a live view
        the frames taken meanwhile are left out, whole rounds of layers."""
        i, end = -1, time.monotonic() + self.no_frames_s
        while i < max(self.dark - 1, 0):
            got = self.digitizer.read(0.2)
            if got is None:
                if time.monotonic() > end:
                    raise RuntimeError(NO_IMAGE.format(self.no_frames_s))
                continue
            if self.unlit:
                self._open(got[0])
            i, end = got[0], time.monotonic() + self.no_frames_s
        self.early = got if i >= self.dark else None  # after a loss: the first one that counts

    def shutter(self, is_open: bool) -> None:
        """By hand, in a live view. If it fails the scan ends, which closes it."""
        if self.writer is not None:  # it was pressed just before the recording began
            return
        if is_open and self.scanner.problem:
            raise RuntimeError(self.scanner.problem)
        self.scanner.set_shutter(is_open)

    def _open(self, i: int) -> None:
        """Frame i is the first one that came."""
        self.start_s = max(0.0, time.monotonic() - self._last - (i + 1 + self.digitizer.waiting()) / self.plan.scan_rate_hz)
        self.scanner.set_shutter(True)
        self.unlit = False
        begun = i + 2 + self.digitizer.waiting()  # frames that began before it was open
        if self.writer is None:
            if begun > self.dark:
                self.tell("problem", f"The first {begun - self.dark} frames are dark: the shutter opened late (digitizer.dark_ms).")
            return
        self.scanned = self.first * self.plan.frame_average + i + 1
        rounds = -(-begun // (self.plan.layers * self.plan.frame_average))
        self.lit_from = self.first + rounds * self.plan.layers
        self.tell("light", {"run": self.job["run"], "unit": self.unit, "dark": rounds})

    # ---- a scan for each file
    def add(self, part: dict) -> None:
        """The next file, or that the present one goes on, for the writer."""
        if self.job.get("restarts") and not part.get("goes_on"):
            if part["unit"] <= self.unit:  # too late: the scan went on, and so does the file
                return
            self.known.add(part["unit"])
        self.writer.add(part)

    def _file_ends(self, i: int) -> int | None:
        """The frame with which the next file begins, if that is frame i + 1 or an earlier one. A next file that is not known yet does not stop the scan."""
        while self.changes and self.changes[0] <= i + 1:
            end = self.changes.pop(0)
            self.unit += 1
            if self.unit in self.known:
                return end
        return None

    def _pause(self, end: int) -> None:
        """Between two files. The resonant scanner stays on."""
        self.scanner.stop()
        self.digitizer.stop()
        self.averager.forget()
        self.first = self.next = end
        self.tried = False
        self.begins_at = time.monotonic() + max(0.0, self.REST_S - self.start_s)
        self.tell("between", {"run": self.job["run"], "unit": self.unit})

    def _go_on(self) -> None:
        if (left := self.begins_at - time.monotonic()) > 0:
            time.sleep(min(left, 0.02))
            return
        self.begins_at = None
        try:
            self._begin()
        except Exception as error:
            self._try_again(error)

    def _try_again(self, error) -> None:
        """Once: a long recording does not end because the board refused one start."""
        if self.tried:
            raise error
        self.tried = True
        self.tell("note", f"The scan for the next file did not start: {error} It is tried again.")
        for stop in (self.scanner.stop, self.digitizer.stop):
            stop()
        self.begins_at = time.monotonic() + self.REST_S

    def _coming(self, skip: int) -> int:
        """The first round of saved frames that begins after `skip` whole rounds of scanned ones from now on.
        Frames that wait to be read were taken earlier, perhaps while the stage still moved."""
        now = -(-(self.scanned + self.digitizer.waiting()) // self.plan.layers)
        return -(-(now + (skip + 1 if skip else 0)) // self.plan.frame_average)

    def arm(self, s: dict) -> None:
        """Save `rounds` rounds, beginning `skip` whole rounds of the scanner from now, but not before `not_before` rounds after the first
        segment began."""
        begin = max(self._coming(s["skip"]), self.origin + s["not_before"])
        if s["number"] == 0:
            self.origin = begin
        self.segment = (s["number"], begin * self.plan.layers, (begin + s["rounds"]) * self.plan.layers)

    def take(self, s: dict) -> None:
        """Mean images for the finder: `frames` frames of a layer as they are scanned, `skip` rounds from now. The even and the odd ones apart.
        layer None: of every layer, each told as soon as it is complete."""
        begin = -(-(self.scanned + self.digitizer.waiting()) // self.plan.layers) + s["skip"] + 1
        left = range(self.plan.layers) if s["layer"] is None else [min(s["layer"], self.plan.layers - 1)]
        self.grab = {**s, "from": begin * self.plan.layers, "left": {k: [0, None] for k in left}}  # layer: frames, their sums

    def _take(self, i, frame) -> None:
        g = self.grab
        layer = i % self.plan.layers
        if i < g["from"] or layer not in g["left"]:
            return
        n, sums = g["left"][layer]
        if sums is None:
            sums = np.zeros((2, self.plan.channels, *self.plan.shape), np.int64)
        sums[n % 2] += frame
        g["left"][layer] = [n + 1, sums]
        if n + 1 >= 2 * max(1, g["frames"] // 2):
            del g["left"][layer]
            if not g["left"]:
                self.grab = None
            self.tell("grabbed", {"number": g["number"], "layer": layer, "halves": (sums / ((n + 1) / 2)).astype(np.float32)})

    def _mean_of(self, i, frame) -> None:
        k, total, n = self._mean
        first, end = self.windows[0]
        if i >= first and i < end:
            total = frame.astype(np.int64) if total is None else total + frame
            n += 1
        if i >= end - 1:
            self.windows.pop(0)
            if total is not None:
                self.tell("mean", {"run": self.job["run"], "number": k, "image": (total / n).astype(np.float32)})
            k, total, n = k + 1, None, 0
        self._mean = [k, total, n]

    @property
    def needs_nobody(self) -> bool:
        """It records, and all that is missing is told already. In a z series the program moves the stage before each depth."""
        return self.writer is not None and self.segment is not None and self.saved + self.segment[2] - max(self.next, self.segment[1]) >= self.total * self.plan.layers

    @property
    def seconds_left(self) -> float:
        return max(0, self.segment[2] - self.next) / self.plan.frame_rate_hz + len(self.changes) * max(self.REST_S, self.start_s)

    def set_line_offset(self, samples) -> None:
        self.digitizer.set_line_offset(samples)
        self.job["line_offset"] = samples  # for the scans of the next files

    def step(self) -> None:
        if self.begins_at is not None:
            self._go_on()
            self._watch(0)
            return
        got, self.early = self.early or self.digitizer.read(0.2), None
        waiting = self.digitizer.waiting()
        self.max_unread = max(self.max_unread, waiting)
        if got is not None and got[0] < self.dark:  # only with two galvos: the shutter was not open yet
            got, self._last = None, time.monotonic()
        if got is not None:
            if self.unlit:  # the scan of a next file
                self._open(got[0])
            scan, scanned = got[0] - self.dark + self.first * self.plan.frame_average, got[1]
            begin = time.perf_counter() - (waiting + scan + 1) / self.plan.scan_rate_hz if self.details else 0.0  # of the first scan, by this one
            self._last, self.scanned = time.monotonic(), scan + 1
            for i, frame in self.averager.add(scan, scanned):
                end = self._file_ends(i)
                for k in range(self.next, i if end is None else min(i, end)):
                    self._save(k, None, begin)
                if end is not None and i >= end:  # the last frames of the file were lost
                    self._pause(end)
                    break
                self._save(i, frame, begin)
                self.next = i + 1
                if i >= self.lit_from:
                    self.display.offer(i, frame, waiting, self.writer.q.qsize() if self.writer else 0)
                if self.windows:
                    self._mean_of(i, frame)
                if end is not None:
                    self._pause(end)
                    break
            if self.grab is not None:
                self._take(scan, self.averager.lines(scanned))
        elif time.monotonic() - self._last > self.no_frames_s:
            error = RuntimeError((NO_SAMPLES if self.rests else NO_IMAGE).format(self.no_frames_s))
            if not self.first or self.next > self.first:
                raise error
            self._try_again(error)
        self._watch(waiting)

    def _watch(self, waiting: int) -> None:
        if self.writer is not None and self.writer.error:
            raise RuntimeError(self.writer.error)
        now = time.perf_counter()
        if now - self._t > 0.1:
            self._t = now
            if self.scanner.problem:  # asks the board, so not for every frame
                raise RuntimeError(self.scanner.problem)
            self.progress(waiting)

    def progress(self, waiting=0):
        w = self.writer
        dark = self.keeper.dark[self._dark_told:] if self.keeper is not None else ()
        if dark:
            self._dark_told += len(dark)
            self.tell("no_light", {"run": self.job["run"], "pulses": list(dark)})
        self.tell("progress", {"frames": self.next, "saved": w.written if w else 0, "lost": self.lost,
                               "queue": (w.q.qsize() if w else 0) + waiting, "behind": self.display.paused,
                               "saving": self.segment is not None and self.next > self.segment[1]})
        for key, rows in self.display.take_traces().items():
            self.tell("traces", {"key": key, "rows": rows})

    def _save(self, i, frame, begin=0.0):
        if self.segment is None or not self.segment[1] <= i < self.segment[2]:
            return
        if self.details:
            scans = 0 if frame is None else self.averager.scans.pop(i, self.plan.frame_average)
            self.writer.put(frame, (i, begin + (self.averager.ends(i) + 1) / self.plan.scan_rate_hz, scans))
        else:
            self.writer.put(frame)
        self.saved += 1
        self.lost += frame is None
        if i + 1 == self.segment[2]:
            number, self.segment = self.segment[0], None
            self.tell("segment_done", {"number": number, "round": (i + 1) // self.plan.layers})
            self.ended = self.saved == self.total * self.plan.layers

    def stop(self) -> None:
        """Light off first, then the files are finished."""
        problems = []
        for what in (self.scanner.stop, self.digitizer.stop):
            try:
                what()
            except Exception as error:
                problems.append(str(error))
        self.display.close()
        if self.averager.incomplete and self.writer is not None:
            self.tell("problem", f"{self.averager.incomplete} averaged frames are the mean of fewer scans than chosen, because the digitizer lost some.")
        if self.writer is not None:
            self.writer.finish(self.progress)
        self.progress()
        for p in problems:
            self.tell("error", f"The scan did not stop as it should: {p}. Check that the shutter is closed.")


def scan_worker(cfg, commands, status, steps, preview_names, max_px, world, quick=None):
    """steps: a queue of its own for finished segments and mean images, read by the thread that moves the stage. quick: see Display."""
    _high_priority()

    alone = Alone("Scan", light=True)

    def tell(kind, data=None):
        if not alone.gone:
            (steps if kind in ("segment_done", "grabbed", "mean") else status).put(("scan", kind, data))
    previews = [BinPreview(n, max_px, create=False) for n in preview_names]
    device: dict = {}
    looked = time.monotonic()
    run = starting = None
    swings = False  # the resonant scanner, as it was last told
    is_open = None  # the shutter of the microscope, as it was last told

    def open_devices():
        errors = {}
        for kind in ("scanner", "digitizer"):
            if kind in device:
                continue
            try:
                dev, _, found = drivers.connect(cfg, kind, world=world)
                device[kind] = dev
                tell("opened", {"kind": kind, "label": dev.label, "device": found})
            except Exception as error:
                errors[kind] = str(error)
        tell("ready", errors)

    def end():
        nonlocal run
        if run is not None:
            r, run = run, None
            r.stop()
            if r.writer is not None:
                _keep_awake(False)
                gc.enable()
                gc.unfreeze()
            tell("run_done", {"run": r.job["run"], "lost": r.lost, "saved": r.saved, "error": r.writer.error if r.writer else "",
                              "max_waiting": r.writer.max_waiting if r.writer else 0, "max_unread": r.max_unread})
    open_devices()
    if cfg["storage"].get("record_nwb"):
        import pynwb  # noqa: F401  takes seconds: now, not when a recording starts
    try:
        while True:
            if time.monotonic() - looked > 1:
                looked = time.monotonic()
                if alone.look():  # nobody else closes the shutter. A recording that needs nothing more from the program goes on
                    if run is None or not run.needs_nobody or alone.stop_asked:
                        for q in (status, steps):
                            q.cancel_join_thread()
                        break
                    run.display.tell({"on": False, "regions": [], "key": 0})
                    alone.goes_on(run.seconds_left)
                if "scanner" in device and device["scanner"].flicker_problem:  # the images go on, with light of the monitor in them
                    tell("flicker", {"error": device["scanner"].flicker_problem})
                    try:
                        device["scanner"].set_flicker("off")
                    except Exception as error:
                        tell("flicker", {"error": str(error)})
            if "scanner" in device and device["scanner"].swings != swings:
                swings = not swings
                tell("resonance", swings)
            if "scanner" in device and device["scanner"].is_open != is_open:
                is_open = device["scanner"].is_open
                tell("shutter", is_open)
            try:
                cmd = commands.get(timeout=0.2) if run is None else commands.get_nowait()
            except queue.Empty:
                cmd = None
            try:
                if cmd is not None:
                    kind, data = cmd[0], cmd[1] if len(cmd) > 1 else None
                    if kind == "quit":
                        break
                    if kind == "open":
                        open_devices()
                    elif kind == "flicker":
                        try:
                            device["scanner"].set_flicker(*data)
                        except Exception as error:  # a scan goes on
                            tell("flicker", {"error": str(error) or type(error).__name__})
                    elif kind == "resonance":
                        try:
                            device["scanner"].resonance(data)
                        finally:  # the engine took it for done
                            swings = device["scanner"].swings
                            tell("resonance", swings)
                    elif kind == "test":
                        if run is None:
                            try:
                                device["scanner"].test(*data)
                            except Exception:
                                tell("tested", data[0])
                                raise
                    elif kind == "tests_off":
                        device["scanner"].tests_off()
                    elif kind == "stop" and run is not None:
                        end()
                    elif kind == "start":
                        end()
                        starting = data["run"]
                        device["scanner"].tests_off()
                        run = Run(data, device["scanner"], device["digitizer"], previews, tell, quick)
                        starting = None
                        if run.writer is not None:
                            _keep_awake(True)
                            gc.collect()
                            gc.freeze()
                            gc.disable()  # else it stops all threads now and then while a recording runs
                            run.writer.add(data["part"])
                            if "ahead" in data["part"]:
                                data["part"]["ahead"].take()  # before the scan begins; a folder that cannot be written is found now
                        run.start()
                        tell("running", {"run": data["run"], "dark": run.dark})
                    elif run is not None and kind == "segment":
                        run.arm(data)
                    elif run is not None and kind == "line_offset":
                        run.set_line_offset(data)
                    elif run is not None and kind == "shutter":
                        run.shutter(data)
                    elif run is not None and kind == "grab":
                        run.take(data)
                    elif run is not None and kind == "part":
                        run.add(data)
                    elif run is not None and kind == "display":
                        run.display.tell(data)
                    continue
                if run is None and "scanner" in device:
                    tested, why = device["scanner"].testing, device["scanner"].test_problem
                    if device["scanner"].test_over():
                        tell("tested", tested)
                        if why:
                            tell("error", f"The test of an output has ended: {why}")
                    device["scanner"].rest()
                if run is not None:
                    run.step()
                    if run.ended:
                        end()
            except Exception as error:
                if run is not None and cmd is not None and cmd[0] not in OF_THE_RUN:  # such as a line offset that the card refuses
                    tell("note", f"{str(error) or type(error).__name__} The scan goes on.")
                    continue
                tell("error", str(error) or type(error).__name__)
                if starting is not None:  # there is no run that could end
                    tell("run_done", {"run": starting, "lost": 0, "saved": 0, "error": str(error), "max_waiting": 0, "max_unread": 0})
                    starting = None
                try:
                    end()
                except Exception as error2:
                    tell("error", str(error2))
    finally:
        try:
            end()
        finally:
            problems = {}
            for kind, dev in device.items():
                try:
                    dev.close()
                except Exception as error:
                    problems[kind] = str(error) or type(error).__name__
            for p in previews:
                p.close()
            alone.end()
            tell("closed", problems)
