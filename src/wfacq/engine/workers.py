"""Acquisition processes.

  one process per camera   reads every frame, writes it to the .wid, and copies the
                           newest frame (at most ~30 per second) to shared memory for
                           the display. Reading and writing are two threads with a
                           large queue between them, so a slow disk moment never stalls
                           the camera driver. The display copy is made in a third thread
                           (PreviewFeeder): the reader only leaves it a reference, frames
                           are skipped for the display while the recording is behind, and an
                           error there never reaches the recording.
  one board process        streams the timed outputs.

Processes run at high priority on Windows. Messages go back on one status queue as
(source, kind, data) tuples.
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import traceback
from multiprocessing import shared_memory

import numpy as np

from .widfile import MAX_COUNTS

PREVIEW_HEADER = 8  # int64 values: seq, n_lines, line_length, counter, frame_no, saturated, 0, 0


def _high_priority() -> None:
    """Camera and board processes go before ordinary programs when the PC is busy."""
    if sys.platform == "win32":
        try:
            import ctypes
            HIGH_PRIORITY_CLASS = 0x00000080
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), HIGH_PRIORITY_CLASS)
        except Exception:
            pass


class Preview:
    """Newest frame in shared memory with a sequence counter (odd while writing)."""

    def __init__(self, name: str | None, max_pixels: int, create: bool):
        size = PREVIEW_HEADER * 8 + max_pixels * 2
        self.shm = shared_memory.SharedMemory(name=name, create=create, size=size)
        self.head = np.ndarray((PREVIEW_HEADER,), dtype=np.int64, buffer=self.shm.buf)
        self.max_pixels = max_pixels
        if create:
            self.head[:] = 0

    @property
    def name(self):
        return self.shm.name

    def put(self, frame: np.ndarray, counter: int, frame_no: int) -> None:
        h, w = frame.shape
        if h * w > self.max_pixels:
            return
        self.head[0] += 1
        body = np.ndarray((h, w), dtype=np.uint16, buffer=self.shm.buf, offset=PREVIEW_HEADER * 8)
        body[:] = frame
        self.head[1:6] = (h, w, counter, frame_no, int((frame >= MAX_COUNTS).sum()))
        self.head[0] += 1

    def get(self, last_seq: int = -1):
        """(seq, frame copy, info) or None if nothing new / being written."""
        seq = int(self.head[0])
        if seq == last_seq or seq % 2 == 1 or seq == 0:
            return None
        h, w = int(self.head[1]), int(self.head[2])
        info = {"counter": int(self.head[3]), "frame": int(self.head[4]), "saturated": int(self.head[5])}
        body = np.ndarray((h, w), dtype=np.uint16, buffer=self.shm.buf, offset=PREVIEW_HEADER * 8).copy()
        if int(self.head[0]) != seq:
            return None
        return seq, body, info

    def close(self, unlink: bool = False):
        try:
            self.shm.close()
            if unlink:
                self.shm.unlink()
        except Exception:
            pass


class PreviewFeeder:
    """Copies the newest frames to the display's shared memory in its own thread.

    offer() only stores a reference (a newer frame replaces one not yet copied), so the thread that
    reads the camera never waits for the display. Frames given here are never changed.

    The recording comes first: waiting() is the number of frames not yet read from the camera or not
    yet written. Above MAX_WAITING nothing is copied until it has been fine again for HOLD_S, and the
    rate is halved, down to MIN_RATE_HZ. After RECOVER_S without delay it goes up again, step by step.

    This thread keeps the normal priority of its process: a low-priority thread can be suspended
    while it holds the Python lock, and the camera reader would wait for it.
    """

    MAX_WAITING = 6
    MIN_RATE_HZ = 0.5
    HOLD_S = 5.0
    RECOVER_S = 10.0

    def __init__(self, previews, waiting=None, max_rate_hz: float = 30.0, enabled: bool = True):
        self.previews = previews
        self.waiting = waiting or (lambda: 0)
        self.max_rate = float(max_rate_hz)
        self.rate = self.max_rate
        self.slowed = 0  # how often the rate was halved
        self._hold_until = 0.0
        self._changed = time.perf_counter()  # last change of the rate, or last delay
        self.enabled = enabled
        self.error: str | None = None
        self._last = [0.0] * len(previews)
        self._slots = [None] * len(previews)
        self._wake = threading.Event()
        self._closing = False
        self._thread = threading.Thread(target=self._loop, name="preview", daemon=True)
        self._thread.start()

    def offer(self, k: int, frame, counter, frame_no: int) -> None:
        if not self.enabled:
            return
        now = time.perf_counter()
        if self.waiting() > self.MAX_WAITING:
            if now >= self._hold_until:  # a new delay, not the one already acted on
                self.rate = max(self.MIN_RATE_HZ, self.rate / 2)
                self.slowed += 1
            self._hold_until = now + self.HOLD_S
            self._changed = now
            return
        if now < self._hold_until:
            return
        if self.rate < self.max_rate and now - self._changed > self.RECOVER_S:
            self.rate = min(self.max_rate, self.rate * 1.5)
            self._changed = now
        if now - self._last[k] < 1.0 / self.rate:
            return
        self._last[k] = now
        self._slots[k] = (frame, int(counter), int(frame_no))
        self._wake.set()

    def _loop(self):
        while not self._closing:
            self._wake.wait()
            self._wake.clear()
            for k, preview in enumerate(self.previews):
                item, self._slots[k] = self._slots[k], None
                if item is None:
                    continue
                try:
                    preview.put(*item)
                except Exception as error:  # the display must never stop a recording
                    self.error = f"{type(error).__name__}: {error}"
                    self.enabled = False

    def rate_now(self) -> float:
        """Images per second and channel at the moment, 0 while paused or off."""
        return 0.0 if not self.enabled or time.perf_counter() < self._hold_until else self.rate

    def close(self) -> None:
        self._closing = True
        self._wake.set()
        self._thread.join(timeout=2)


def camera_worker(cfg, index, cmd_q, status_q, preview_name, max_pixels, trigger_queue=None, static_state=None,
                  exposure_queue=None):
    from .calibration import find_spot, image_to_sensor
    from .camera import create_camera
    from .widfile import WidWriter, check_counters, write_wii

    _high_priority()
    src = f"cam{index}"
    preview = Preview(preview_name, max_pixels, create=False)
    cam = create_camera(cfg, index, trigger_queue=trigger_queue, static_state=static_state)

    def send(kind, data=None):
        status_q.put((src, kind, data))

    try:
        info = cam.open()
        send("opened", info)
    except Exception as error:
        send("error", f"Camera {index} did not open: {error}")
        info = None

    while True:
        cmd = cmd_q.get()
        if cmd is None or cmd[0] == "quit":
            break
        if cmd[0] == "target_mode":
            if hasattr(cam, "target_mode"):
                cam.target_mode = bool(cmd[1])
            continue
        if cmd[0] != "start" or info is None:
            continue
        job = cmd[1]
        try:
            _run_job(cam, job, cmd_q, send, preview, index, find_spot, image_to_sensor, WidWriter, check_counters,
                     write_wii, exposure_queue)
        except Exception as error:
            send("error", f"Camera {index}: {error}\n{traceback.format_exc()}")
            # the engine waits for a result from every camera: tell it this one has ended
            kind = "record_done" if job.get("record") else "calib_done" if job.get("calib") else "live_done"
            send(kind, {"error": str(error), "received": 0, "written": 0, "spots": []})
        finally:
            try:
                cam.stop()
            except Exception:
                pass
    try:
        cam.close()
    finally:
        preview.close()
        send("closed")


def _run_job(cam, job, cmd_q, send, preview, index, find_spot, image_to_sensor, WidWriter, check_counters, write_wii,
             exposure_queue=None):
    from .exposure_log import FrameAssigner

    cam.configure(job["roi"], job["binning"], job["exposure_s"], job["mode"], job.get("fps", 20.0))
    record = job.get("record")
    calib = job.get("calib")
    n_target = record["n_frames"] if record else (calib["n_frames"] if calib else None)
    # channels on this camera (several when LEDs are multiplexed): frame i belongs to channel i % n_out
    outputs = record["outputs"] if record else []
    n_out = max(1, len(outputs) if record else int(job.get("n_outputs", 1)))
    names = list(job.get("preview_names") or [preview.name])
    previews = [preview if nm == preview.name else Preview(nm, preview.max_pixels, create=False) for nm in names]
    frame_bytes = cam.frame_shape[0] * cam.frame_shape[1] * 2 + 4
    max_queue = max(16, int(float(job.get("queue_bytes", 4e9)) // frame_bytes))

    writers = []
    write_q: queue.Queue | None = None
    write_error = []
    counters: list[int] = []
    arrival: list[float] = []
    written = [0] * n_out
    max_fill = [0]
    if record:
        writers = [WidWriter(o["wid"]) for o in outputs]
        write_q = queue.Queue(maxsize=max_queue)

        def write_loop():
            try:
                while True:
                    item = write_q.get()
                    if item is None:
                        break
                    k, fr = item
                    writers[k].write(fr)
                    written[k] += 1
            except Exception as error:
                write_error.append(str(error))

        wt = threading.Thread(target=write_loop, name=f"writer{index}", daemon=True)
        wt.start()

    # exposure log (board.camera_exposure_in wired): frames go to the channel and time of the trigger
    # that started them; otherwise in arrival order (frame i -> channel i % n_out)
    assigner = None
    if record and job.get("exposure_log") and exposure_queue is not None:
        while True:  # anything left from an earlier run
            try:
                exposure_queue.get_nowait()
            except queue.Empty:
                break
        assigner = FrameAssigner(n_out, int(record["frames_per_channel"]))
    rows = [[] for _ in range(n_out)]  # frames csv rows per channel
    blank = np.zeros(cam.frame_shape, dtype=np.uint16)

    def to_writer(item):
        # blocks only if ~4 GB are waiting (the driver FIFO keeps buffering meanwhile); if the
        # writer has failed (disk full, folder gone) nothing drains the queue: stop the run
        while True:
            if write_error:
                raise RuntimeError(f"writing failed: {write_error[0]}")
            try:
                write_q.put(item, timeout=0.5)
                return
            except queue.Full:
                continue

    def emit(k, fr, row):
        if fr is None:
            to_writer((k, blank))
        else:
            to_writer((k, fr))
            if assigner is not None:
                feeder.offer(k, fr, row["counter"], row["frame"] + 1)
        rows[k].append(row)
        max_fill[0] = max(max_fill[0], write_q.qsize())

    def pull_log():
        while True:
            try:
                assigner.add_log(exposure_queue.get_nowait())
            except queue.Empty:
                return

    spots = []
    background = None
    loop_error = None
    feeder = PreviewFeeder(previews, waiting=(lambda: max(write_q.qsize(), cam.backlog())) if record else None,
                           max_rate_hz=float(job.get("preview_hz", 30.0)), enabled=bool(job.get("preview", True)))
    cam.start()
    send("armed", {"frames": n_target})
    t0 = time.perf_counter()
    last_status = 0.0
    received = 0
    stop_requested = False
    stop_at = None
    try:
        while True:
            if assigner is not None:
                pull_log()
                for k, fr, row in assigner.ready(time.perf_counter() - t0):
                    emit(k, fr, row)
                if assigner.complete():
                    break
            if n_target is not None and received >= n_target:
                break
            # commands without blocking the frame loop
            try:
                cmd = cmd_q.get_nowait()
                if cmd is None or cmd[0] in ("stop", "quit"):
                    stop_requested = True
                    if cmd is not None and cmd[0] == "quit":
                        cmd_q.put(("quit",))
                elif cmd[0] == "target_mode" and hasattr(cam, "target_mode"):
                    cam.target_mode = bool(cmd[1])
                elif cmd[0] == "preview":
                    feeder.enabled = bool(cmd[1])
            except queue.Empty:
                pass
            if stop_requested:
                # drain what the driver already has, briefly (at most 2 s, also if triggers go on)
                if stop_at is None:
                    stop_at = time.perf_counter() + 2.0
                got = cam.read(timeout_s=0.05) if record and time.perf_counter() < stop_at else None
                if got is None:
                    break
            else:
                got = cam.read(timeout_s=0.2)
                if got is None:
                    continue
            frame, counter = got
            received += 1
            counters.append(int(counter))
            out_k = (received - 1) % n_out
            if record:
                arrival.append(time.perf_counter() - t0)
                if assigner is not None:
                    assigner.add_frame(frame, counter, arrival[-1])
                else:
                    # blocks only if ~4 GB are waiting; the driver FIFO keeps buffering
                    emit(out_k, frame, {"frame": (received - 1) // n_out, "counter": int(counter),
                                        "arrival": arrival[-1], "status": "ok"})
            if calib:
                if received == 1:
                    background = frame.astype(np.float32)
                else:
                    s = find_spot(frame, background)
                    sx, sy = image_to_sensor(s["x"], s["y"], job["roi"], job["binning"])
                    spots.append({"sx": float(sx), "sy": float(sy), "snr": float(s["snr"]), "peak": s["peak"]})
            now = time.perf_counter()
            if assigner is None:
                feeder.offer(out_k, frame, counter, (received - 1) // n_out + 1)
            if now - last_status > 0.25:
                send("progress", {"received": received, "written": min(written), "queue": write_q.qsize() if write_q else 0,
                                  "target": n_target, "live_hz": feeder.rate_now()})
                last_status = now

        if assigner is not None:
            # place what is left: wait briefly for the board's last exposures, then pad the end
            t_end = time.perf_counter() + 3.0
            while assigner.log_total is None and time.perf_counter() < t_end:
                pull_log()
                for k, fr, row in assigner.ready(time.perf_counter() - t0):
                    emit(k, fr, row)
                time.sleep(0.01)
            pull_log()
            for k, fr, row in assigner.ready(time.perf_counter() - t0, flush=True) + assigner.pad_end():
                emit(k, fr, row)
    except Exception as error:
        # camera or disk error: keep what was recorded, close the files, report
        loop_error = f"{type(error).__name__}: {error}"
        send("error", f"Camera {index}: {loop_error}")
    result = {"received": received, "target": n_target, "stopped_early": bool(stop_requested), "error": loop_error}
    if assigner is not None:
        result["exposure_log"] = {"exposures": assigner.log_total, "blank_per_channel": list(assigner.blanks),
                                  "placed_without_log": assigner.fallback, "notes": assigner.notes[:20]}
    result.update(check_counters(counters))
    feeder.close()
    result["live_view_slowed"] = feeder.slowed
    if feeder.error:
        send("note", f"Camera {index}: the live view stopped ({feeder.error}); the recording is not affected.")
    for p in previews:
        if p is not preview:
            p.close()
    if record:
        if wt.is_alive():
            while True:
                try:
                    write_q.put(None, timeout=0.5)
                    break
                except queue.Full:
                    if not wt.is_alive():
                        break
            wt.join()
        for w in writers:
            try:
                w.close()
            except Exception as error:
                write_error.append(str(error))
        result["written"] = sum(written)
        result["written_per_channel"] = list(written)
        result["max_queue"] = max_fill[0]
        result["write_error"] = write_error[0] if write_error else None
        for k, o in enumerate(outputs):
            with open(o["frames_csv"], "w", encoding="utf-8") as f:
                # status: ok, or blank = all-zero frame put where a trigger gave no frame (exposure log)
                f.write("frame,camera_counter,arrival_s,status\n")
                for r in rows[k]:
                    a = f"{r['arrival']:.6f}" if r["arrival"] != "" else ""
                    f.write(f"{r['frame']},{r['counter']},{a},{r['status']}\n")
            extra = dict(o.get("wii_extra", {}))
            extra["Frames_saved"] = written[k]
            if assigner is not None:
                extra["Frames_blank"] = assigner.blanks[k]
                extra["Exposure_log"] = "camera exposure output"
            extra["Frames_missing_camera_counter"] = result["missing"]
            write_wii(o["wii"], job["fps"], job.get("wii_exposure_s", job["exposure_s"]) * 1e3, job["roi"], cam.frame_shape, extra)
            if record.get("done_marker"):  # tells the online compressor that the file is complete
                with open(str(o["wid"]) + ".done", "w") as f:
                    f.write(str(written[k]))
        send("record_done", result)
    elif calib:
        result["spots"] = spots
        send("calib_done", result)
    else:
        send("live_done", result)


def board_worker(cfg, cmd_q, status_q, trigger_queues, static_state, exposure_queues=None):
    from .board import create_board

    _high_priority()
    board = create_board(cfg, trigger_queues=trigger_queues, static_state=static_state,
                         exposure_queues=exposure_queues)

    def send(kind, data=None):
        status_q.put(("board", kind, data))

    try:
        send("opened", board.open())
        ok = True
    except Exception as error:
        send("error", f"The board did not open: {error}")
        ok = False

    def done(error):
        send("run_done", {"error": error, "ticks": board.ticks_done, "total": board.total,
                          "exposures": dict(board.exposure_report)})
        send("static", dict(board.static))

    last = 0.0
    while True:
        try:
            cmd = cmd_q.get(timeout=0.2)
        except queue.Empty:
            if board.running and time.perf_counter() - last > 0.25:
                send("progress", {"ticks": board.ticks_done, "total": board.total})
                last = time.perf_counter()
            continue
        if cmd is None or cmd[0] == "quit":
            break
        if not ok:
            send("error", "The board is not open.")
            continue
        try:
            if cmd[0] == "run":
                board.run(cmd[1], on_done=done)
                send("running", {"total": board.total})
                send("static", dict(board.static))
            elif cmd[0] == "stop":
                board.stop()
            elif cmd[0] == "static":
                board.set_static(**cmd[1])
                send("static", dict(board.static))
            elif cmd[0] == "shutters":
                board.set_shutters(cmd[1])
                send("static", dict(board.static))
            elif cmd[0] == "safe":
                board.stop()
                board.make_safe(keep_shutters=bool(cmd[1]) if len(cmd) > 1 else False)
                send("static", dict(board.static))
        except Exception as error:
            send("error", str(error))
    try:
        board.close()
    except Exception as error:
        send("error", f"closing the board: {error}")
    send("closed")
