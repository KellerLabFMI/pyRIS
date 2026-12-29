"""Acquisition processes.

  one process per camera   reads every frame, writes it to the .wid, and copies the
                           newest frame (at most ~30 per second) to shared memory for
                           the display. Reading and writing are two threads with a
                           large queue between them, so a slow disk moment never stalls
                           the camera driver (recorder.py; it also changes to a new file
                           during a long recording, without the camera noticing). The display copy is made in a third thread
                           (PreviewFeeder): the reader only leaves it a reference, frames
                           are skipped for the display while the recording is behind, and an
                           error there never reaches the recording.
  one board process        streams the timed outputs.

Processes run at high priority on Windows. Messages go back on one status queue as
(source, kind, data) tuples.
"""

from __future__ import annotations

import gc
import multiprocessing as mp
import queue
import sys
import threading
import time
import traceback
from multiprocessing import shared_memory

import numpy as np

from .alone import QUIET_S, Alone
from .config import top_count
from .resources import share_of_memory
from .widfile import MAX_COUNTS

PREVIEW_HEADER = 8  # int64 values: seq, n_lines, line_length, counter, frame_no, saturated, when it came (perf_counter_ns), 0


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


def _program_gone() -> bool:
    """The program that started this process has ended without telling it (crashed or was killed)."""
    parent = mp.parent_process()
    return parent is not None and not parent.is_alive()


def _keep_awake(on: bool) -> None:
    """While recording, Windows must not put the PC to sleep (it counts keyboard and mouse only)."""
    if sys.platform == "win32":
        try:
            import ctypes
            ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
            ctypes.windll.kernel32.SetThreadExecutionState(
                ctypes.c_uint(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0)))
        except Exception:
            pass


def _short_sleeps(on: bool) -> None:
    """Windows otherwise wakes a program that waits only every 10 to 16 ms: later than the gap between two files, or than the next report of the ball."""
    if sys.platform == "win32":
        import ctypes
        winmm = ctypes.WinDLL("winmm")
        (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)


def _queue_bytes() -> float:
    """How much may wait in memory for the disk, per camera: 4 GB, but never so much that Windows starts to move memory
    to the disk (up to four cameras can record at once, and Windows itself keeps written files in memory for a while)."""
    return min(4e9, share_of_memory())


class Preview:
    """Newest frame in shared memory with a sequence counter (odd while writing)."""

    dtype, saturated = np.uint16, MAX_COUNTS

    def __init__(self, name: str | None, max_pixels: int, create: bool):
        size = PREVIEW_HEADER * 8 + max_pixels * 2
        self.shm = shared_memory.SharedMemory(name=name, create=create, size=size)
        self.head = np.ndarray((PREVIEW_HEADER,), dtype=np.int64, buffer=self.shm.buf)
        self.max_pixels = max_pixels
        self._open, self._closing = True, threading.Lock()  # reading memory that is closed ends the whole program
        if create:
            self.head[:] = 0

    @property
    def name(self):
        return self.shm.name

    def put(self, frame: np.ndarray, counter: int, frame_no: int, at: float | None = None) -> None:
        """at: when the computer got it (perf_counter), None: now."""
        h, w = frame.shape
        if h * w > self.max_pixels:
            return
        self.head[0] += 1
        body = np.ndarray((h, w), dtype=self.dtype, buffer=self.shm.buf, offset=PREVIEW_HEADER * 8)
        body[:] = frame
        self.head[1:7] = (h, w, counter, frame_no, int((frame >= self.saturated).sum()), round((time.perf_counter() if at is None else at) * 1e9))
        self.head[0] += 1

    def get(self, last_seq: int = -1):
        """(seq, frame copy, info) or None if nothing new / being written."""
        seq = int(self.head[0])
        if seq == last_seq or seq % 2 == 1 or seq == 0:
            return None
        h, w = int(self.head[1]), int(self.head[2])
        info = {"counter": int(self.head[3]), "frame": int(self.head[4]), "saturated": int(self.head[5])}
        body = np.ndarray((h, w), dtype=self.dtype, buffer=self.shm.buf, offset=PREVIEW_HEADER * 8).copy()
        if int(self.head[0]) != seq:
            return None
        return seq, body, info

    def mean(self, last_seq: int = -1):
        """(seq, mean of every 8th pixel in both directions, when the image came) or None as get(), which copies the whole image. For another thread than the
        one that closes it."""
        with self._closing:
            seq = int(self.head[0]) if self._open else last_seq
            if seq == last_seq or seq % 2 == 1 or seq == 0:
                return None
            body = np.ndarray((int(self.head[1]), int(self.head[2])), dtype=self.dtype, buffer=self.shm.buf, offset=PREVIEW_HEADER * 8)
            mean, at = float(body[::8, ::8].mean()), int(self.head[6]) / 1e9
            return (seq, mean, at) if int(self.head[0]) == seq else None

    def small(self, n: int, last_seq: int = -1):
        """(seq, image in which n x n pixels are one, when it came) or None, as mean()."""
        with self._closing:
            seq = int(self.head[0]) if self._open else last_seq
            if seq == last_seq or seq % 2 == 1 or seq == 0:
                return None
            h, w = int(self.head[1]), int(self.head[2])
            body = np.ndarray((h, w), dtype=self.dtype, buffer=self.shm.buf, offset=PREVIEW_HEADER * 8)
            out = body[:h // n * n, :w // n * n].reshape(h // n, n, w // n, n).mean(axis=(1, 3), dtype=np.float32)
            at = int(self.head[6]) / 1e9
            return (seq, out, at) if int(self.head[0]) == seq else None

    def close(self, unlink: bool = False):
        try:
            with self._closing:
                self._open = False
                self.shm.close()
            if unlink:
                self.shm.unlink()
        except Exception:
            pass


class PreviewFeeder:
    """Copies the newest frames to the display's shared memory in its own thread.

    offer() only stores a reference (a newer frame replaces one not yet copied), so the thread that
    reads the camera never waits for the display. Frames given here are never changed.

    The recording comes first. Nothing is copied while more than MAX_WAITING frames wait in the camera
    (unread), or while so many wait for the disk (waiting) and are more than MAX_WAITING_S of the
    recording: a disk now and then takes 0.1 to 0.2 s for a write, and there is memory for seconds. It
    goes on when nothing has waited for HOLD_S, twice as long each time that it pauses again within
    RECOVER_S, up to LONGEST_HOLD_S. Each pause halves the rate, down to MIN_RATE_HZ; after RECOVER_S
    without delay it goes up again, step by step. The live view of two-photon does the same.
    limit() is for the closed loop of the page ephys: what is not drawn is not copied either.

    This thread keeps the normal priority of its process: a low-priority thread can be suspended
    while it holds the Python lock, and the camera reader would wait for it.
    """

    MAX_WAITING, MAX_WAITING_S = 6, 0.5
    MIN_RATE_HZ = 0.5
    HOLD_S, LONGEST_HOLD_S = 0.5, 5.0
    RECOVER_S = 10.0

    def __init__(self, previews, waiting=None, max_rate_hz: float = 30.0, enabled: bool = True, unread=None, fps: float = 0.0):
        """fps: frames that the camera gives per second, of all channels. 0: not known, then only their number counts."""
        self.previews = previews
        self.waiting, self.unread, self.fps = waiting or (lambda: 0), unread or (lambda: 0), fps
        self._hold_s = self.HOLD_S
        self.max_rate = float(max_rate_hz)
        self.rate = self.max_rate
        self.slowed = 0  # how often the rate was halved
        self._hold_until = 0.0
        self._changed = time.perf_counter()  # last change of the rate, or last delay
        self.enabled = enabled
        self.error: str | None = None
        self._most = None  # images per second, see limit()
        self.planes = None  # (planes of a volume, the one that is shown, from 0)
        self._end = [None] * len(previews)  # the newest frame while none is copied
        self._last = [0.0] * len(previews)
        self._slots = [None] * len(previews)
        self._wake = threading.Event()
        self._closing = False
        self._thread = threading.Thread(target=self._loop, name="preview", daemon=True)
        self._thread.start()

    def limit(self, hz: float | None) -> None:
        """At most so many images per second, 0: none but the last one, when it is over. None: no limit but its own rate."""
        self._most, self._end = hz, [None] * len(self.previews)

    def offer(self, k: int, frame, counter, frame_no: int) -> None:
        if not self.enabled or self.planes and (frame_no - 1) % self.planes[0] != self.planes[1]:
            return
        now = time.perf_counter()
        if self._most == 0:
            self._end[k] = (frame, int(counter), int(frame_no), now)
            return
        if self._late():
            if now >= self._hold_until:  # a new delay, not the one already acted on
                self.rate = max(self.MIN_RATE_HZ, self.rate / 2)
                self.slowed += 1
                self._hold_s = min(self.LONGEST_HOLD_S, 2 * self._hold_s) if now - self._hold_until < self.RECOVER_S and self.slowed > 1 else self.HOLD_S
            self._hold_until = now + self._hold_s
            self._changed = now
            return
        if now < self._hold_until:
            return
        if self.rate < self.max_rate and now - self._changed > self.RECOVER_S:
            self.rate = min(self.max_rate, self.rate * 1.5)
            self._changed = now
        if now - self._last[k] < 1.0 / min(self.rate, self._most or self.rate):
            return
        self._last[k] = now
        self._slots[k] = (frame, int(counter), int(frame_no), now)
        self._wake.set()

    def _late(self) -> bool:
        waiting = self.waiting()
        return self.unread() > self.MAX_WAITING or waiting > self.MAX_WAITING and waiting > self.MAX_WAITING_S * self.fps

    def _loop(self):
        while not self._closing:
            self._wake.wait()
            self._wake.clear()
            for k, preview in enumerate(self.previews):
                item, self._slots[k] = self._slots[k], None
                self._copy(preview, item)

    def _copy(self, preview, item) -> None:
        if item is None:
            return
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
        for preview, item in zip(self.previews, self._end):
            self._copy(preview, item)


def camera_worker(cfg, index, cmd_q, status_q, preview_name, max_pixels, trigger_queue=None, static_state=None,
                  exposure_queue=None, quick=None):
    """quick: gets the means of the regions of each frame at once, for triggers (engine/triggers/quick.py)."""
    from .calibration import find_spot, image_to_sensor
    from .widfile import check_counters
    from ..drivers import connect

    _high_priority()
    src, alone = f"cam{index}", Alone(f"Camera {index}")
    preview = Preview(preview_name, max_pixels, create=False)
    cam = None

    def send(kind, data=None):
        if not alone.gone:
            status_q.put((src, kind, data))

    def open_camera():
        nonlocal cam
        try:
            cam, info, device = connect(cfg, "camera", index, trigger_queue=trigger_queue, static_state=static_state)
            info = {**info, "device": device, "cooling": cam.cool()}
            send("opened", info)
            return info
        except Exception as error:
            send("open_failed", str(error))
            return None

    info = open_camera()
    if cfg.get("storage", {}).get("record_nwb"):
        import pynwb  # noqa: F401  takes seconds: now, not when a recording starts
    while True:
        try:
            cmd = cmd_q.get(timeout=1)
        except queue.Empty:
            if _program_gone():
                break
            continue
        if cmd is None or cmd[0] == "quit":
            break
        if cmd[0] == "open":  # try again (Devices, Connect all)
            info = info or open_camera()
            continue
        if cmd[0] == "cool":  # None: only look
            if cam is not None and info is not None:
                cam.cam_cfg.update(cmd[1] or {})
                send("cooling", cam.cooling() if cmd[1] is None else cam.cool())
            continue
        if cmd[0] == "adjust":
            if cam is not None and info is not None:
                adjust(cam, cmd[1], send)
            continue
        if cmd[0] == "target_mode":
            if hasattr(cam, "target_mode"):
                cam.target_mode = bool(cmd[1])
            continue
        if cmd[0] != "start" or info is None:
            continue
        job = cmd[1]
        try:
            _keep_awake(bool(job.get("record")))
            if job.get("record"):  # Python's search for unused objects would stop the camera loop now and then
                gc.collect()
                gc.freeze()
                gc.disable()
            _run_job(cam, job, cmd_q, send, preview, index, find_spot, image_to_sensor, check_counters,
                     exposure_queue, static_state, alone, quick)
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
            _keep_awake(False)
            gc.enable()
            gc.unfreeze()
            alone.end()
    problem = ""
    try:
        if cam is not None:
            cam.close()
    except Exception as error:
        problem = str(error) or type(error).__name__
    finally:
        preview.close()
        if _program_gone():
            status_q.cancel_join_thread()  # nobody reads the messages any more
        else:
            send("closed", problem)


def adjust(cam, settings, send) -> None:
    """A value that the camera refuses must not end a recording: it is said, and the old one stays."""
    try:
        cam.adjust(settings)
    except Exception as error:
        send("note", f"Camera {cam.index}: {error}")


class ValueFeed:
    """What the camera says about each frame, for the window: a few times per second, together."""

    EVERY_S = 0.1

    def __init__(self, send):
        self.send, self._waiting, self._t = send, [], 0.0

    def add(self, frame_no: int, values: dict) -> None:
        self._waiting.append((frame_no, values))
        now = time.perf_counter()
        if now - self._t > self.EVERY_S:
            self._t = now
            self.flush()

    def flush(self) -> None:
        waiting, self._waiting = self._waiting, []
        if waiting:
            self.send("values", waiting)


def _run_job(cam, job, cmd_q, send, preview, index, find_spot, image_to_sensor, check_counters,
             exposure_queue=None, static_state=None, alone=None, quick=None):
    from .exposure_log import FrameAssigner, first_image
    from .recorder import InfoWriter, Recorder

    if job.get("adjust"):
        cam.adjust(job["adjust"])
    camera_timed = job["mode"] == "internal"  # the camera runs at its own rate, and the board follows it
    cam.configure(job["roi"], job["binning"], job["exposure_s"], job["mode"], job.get("camera_fps", job.get("fps", 20.0)))
    record = job.get("record")
    for spec in (record or {}).get("part", {}).get("outputs", ()):
        if "fiber" in spec:  # asked now, before the first frame
            spec["fiber"]["config"]["camera_settings"]["sensor_temperature_c"] = cam.cooling().get("sensor_c", "")
    calib = job.get("calib")
    n_target = record["n_frames"] if record else (calib["n_frames"] if calib else None)
    # channels on this camera (several when LEDs are multiplexed): frame i belongs to channel i % n_out
    n_out = max(1, int(job.get("n_outputs") or (len(record["part"]["outputs"]) if record else 1)))
    # the channels that get a file, and which output that is; the others are only shown
    output_of = {k: i for i, k in enumerate(record.get("saved") or range(n_out))} if record else {}
    if camera_timed and cam.period_s:
        if cam.period_s < job["min_period_s"]:
            raise RuntimeError(f"it runs at {1 / cam.period_s:.3f} frames per second instead of {job['camera_fps']:.3f}: the "
                               "LED pattern of a frame does not fit. Use a lower frame rate.")
        job["fps"] = 1 / (cam.period_s * n_out)  # what it does, not what was asked for, goes into the .wii
    names = list(job.get("preview_names") or [preview.name])
    previews = [preview if nm == preview.name else Preview(nm, preview.max_pixels, create=False) for nm in names]
    for p in previews:
        p.saturated = top_count(cam.cfg)
    frame_bytes = cam.frame_shape[0] * cam.frame_shape[1] * 2 + 4
    max_queue = max(16, int(_queue_bytes() // frame_bytes))

    counters: list[int] = []
    arrival: list[float] = []
    recorder = None
    if record:  # its threads write the frames and change files; see recorder.py
        recorder = Recorder(record["part"], record["frames_per_file"], max_queue, send,
                            InfoWriter(job, cam.frame_shape, bool(job.get("exposure_log"))),
                            done_marker=bool(record.get("done_marker")))

    # exposure log (board.camera_exposure_in wired): frames go to the channel and time of the trigger
    # that started them; otherwise in arrival order (frame i -> channel i % n_out)
    assigner = None
    if record and job.get("exposure_log") and exposure_queue is not None:
        while True:  # anything left from an earlier run
            try:
                exposure_queue.get_nowait()
            except queue.Empty:
                break
        assigner = FrameAssigner(n_out, int(record["frames_per_channel"]), camera_timed=camera_timed)
        if job["exposure_log"] == "by count":
            assigner.by_count()
    by_count = assigner is not None and job["exposure_log"] == "by count"
    blank = np.zeros(cam.frame_shape, dtype=np.uint16)

    # fiber photometry: the mean of each region in every frame, for the traces on the screen
    tap = None
    if "rois" in job:
        from .fiber.tap import RoiTap
        tap = RoiTap(*job["rois"], send, every_s=job.get("rois_every_s", RoiTap.EVERY_S), quick=quick)
    # frames of this run so far, for what must not wait for messages: the last places of static_state, one per camera
    seen_at = None if static_state is None else len(static_state) - len(cam.cfg["cameras"]) + index
    if seen_at is not None:
        static_state[seen_at] = 0

    stop_requested, may_start = False, not camera_timed
    last_image = time.perf_counter()  # only looked at when the program has gone

    def commands():
        nonlocal stop_requested, may_start
        if alone is not None and alone.look():  # a recording goes on to its planned end, all else ends
            quiet = time.perf_counter() - last_image > max(QUIET_S, 3 / job.get("fps", 20.0))
            if not record or not may_start or alone.stop_asked or quiet:
                stop_requested = True
            else:
                feeder.enabled = False  # nobody looks
                alone.goes_on()
        while True:
            try:
                cmd = cmd_q.get_nowait()
            except queue.Empty:
                return
            if cmd is None or cmd[0] in ("stop", "quit"):
                stop_requested = True
                if cmd is not None and cmd[0] == "quit":
                    cmd_q.put(("quit",))
                return
            if cmd[0] == "go":
                may_start = True
            elif cmd[0] == "part" and recorder is not None:
                recorder.add_part(cmd[1])
            else:
                try:
                    for_the_screen(*cmd)
                except Exception as error:  # nothing of this may end a recording
                    send("note", f"Camera {index}: {error} The images are not affected.")

    def for_the_screen(what, *data):
        if what == "target_mode" and hasattr(cam, "target_mode"):
            cam.target_mode = bool(data[0])
        elif what == "adjust":
            adjust(cam, data[0], send)
        elif what == "rois" and tap is not None:
            tap.set(*data)
        elif what == "preview":
            feeder.enabled = bool(data[0])
        elif what == "preview_limit":
            feeder.limit(data[0])
        elif what == "plane":
            feeder.planes = data[0]

    def emit(k, fr, row):
        if k in output_of:
            recorder.put(output_of[k], blank if fr is None else fr, row, while_full=commands)
        elif fr is not None:
            recorder.put(None, None, row, while_full=commands)  # its counter still tells whether frames were lost
        if fr is not None and assigner is not None:
            feeder.offer(k, fr, row["counter"], row["frame"] + 1)

    def pull_log():
        while True:
            try:
                assigner.add_log(exposure_queue.get_nowait())
            except queue.Empty:
                return

    spots, feed = [], ValueFeed(send)
    background = None
    loop_error = None
    waiting = (lambda: max(recorder.queue.qsize(), cam.backlog())) if record else (lambda: 0)
    feeder = PreviewFeeder(previews, waiting=recorder.queue.qsize if record else None, unread=cam.backlog if record else None,
                           fps=1 / cam.period_s if camera_timed and cam.period_s else n_out * float(job.get("fps", 20.0)),
                           max_rate_hz=float(job.get("preview_hz", 30.0)), enabled=bool(job.get("preview", True)))
    feeder.limit(job.get("preview_limit"))
    feeder.planes = job.get("planes")
    stop_at = None
    last_status = 0.0
    received = 0
    peak = 0  # most frames waiting since the last progress message
    try:
        if may_start:
            cam.start()
        send("armed", {"frames": n_target, "period_s": cam.period_s if camera_timed else None})
        if not may_start:  # the board gets ready first: the first exposure must already meet its LED
            while not (may_start or stop_requested):
                commands()
                time.sleep(0.001)
            if may_start:
                cam.start()
            else:
                stop_at = 0.0  # it never ran: there is nothing to read
        t0 = time.perf_counter()
        while True:
            if assigner is not None:
                pull_log()
                for k, fr, row in assigner.ready(time.perf_counter() - t0):
                    emit(k, fr, row)
                if assigner.complete():
                    break
            if n_target is not None and received >= n_target:
                break
            commands()  # does not wait
            for text in cam.news():
                send("note", f"Camera {index}: {text}")
            if stop_requested:
                # drain what the driver already has, briefly (at most 2 s, also if triggers go on)
                if stop_at is None:
                    stop_at = time.perf_counter() + 2.0
                # (a camera that runs at its own rate goes on in the dark: only what the exposure log still names)
                wanted = record and (assigner is not None and not by_count or not camera_timed)
                got = cam.read(timeout_s=0.05) if wanted and time.perf_counter() < stop_at else None
                if got is None:
                    break
            else:
                got = cam.read(timeout_s=0.2)
                if got is None:
                    continue
                if camera_timed and (assigner is None or by_count):
                    commands()
                    if stop_requested:
                        break  # the LED may have gone off during this frame
            frame, counter = got
            received += 1
            last_image = time.perf_counter()
            counters.append(int(counter))
            out_k = (counters[-1] - first_image(counters[0]) if camera_timed else received - 1) % n_out
            if record:
                arrival.append(time.perf_counter() - t0)
                if assigner is not None:
                    assigner.add_frame(frame, counter, arrival[-1], cam.values)
                else:
                    # blocks only if ~4 GB are waiting; the driver FIFO keeps buffering
                    emit(out_k, frame, {"frame": (received - 1) // n_out, "counter": int(counter),
                                        "arrival": arrival[-1], "status": "ok", "camera_time": cam.frame_time_s, "values": cam.values})
            if cam.values:
                feed.add(counters[-1] - counters[0] + 1, cam.values)
            if seen_at is not None:
                static_state[seen_at] = counters[-1] - counters[0] + 1  # with those that were lost on the way
            if tap is not None:
                try:
                    tap.add(counters[-1] - counters[0] + 1, frame)
                except Exception as error:  # traces for the screen: the recording goes on without them
                    tap = None
                    send("note", f"Camera {index}: the live traces stopped ({error}); the recording is not affected.")
            if calib and calib.get("spots", True):
                if received == 1:
                    background = frame.astype(np.float32)
                else:
                    s = find_spot(frame, background)
                    sx, sy = image_to_sensor(s["x"], s["y"], job["roi"], job["binning"])
                    spots.append({"sx": float(sx), "sy": float(sy), "snr": float(s["snr"]), "peak": s["peak"]})
            now = time.perf_counter()
            if assigner is None:
                feeder.offer(out_k, frame, counter, (received - 1) // n_out + 1)
            peak = max(peak, waiting())
            if now - last_status > 0.25:
                send("progress", {"received": received, "written": min(recorder.written) if recorder else 0,
                                  "queue": recorder.queue.qsize() if recorder else 0, "peak": peak,
                                  "lost": recorder.lost if recorder else 0, "target": n_target, "live_hz": feeder.rate_now()})
                last_status, peak = now, 0

        if assigner is not None:
            # place what is left: wait briefly for the board's last exposures, then pad the end
            if by_count and stop_requested:
                assigner.sent_cycles = 0  # no blank frames for what was not recorded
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
    if tap is not None:
        tap.flush()
    feed.flush()
    feeder.close()
    result["live_view_slowed"] = feeder.slowed
    if feeder.error:
        send("note", f"Camera {index}: the live view stopped ({feeder.error}); the recording is not affected.")
    for p in previews:
        if p is not preview:
            p.close()
    if record:
        def still_writing():  # tells the engine that this camera is not stuck but busy with the disk
            nonlocal last_status
            commands()
            if time.perf_counter() - last_status > 0.25:
                last_status = time.perf_counter()
                send("progress", {"received": received, "written": min(recorder.written),
                                  "queue": recorder.queue.qsize(), "peak": 0, "lost": recorder.lost,
                                  "target": n_target, "live_hz": 0.0})

        recorder.close(meanwhile=still_writing)
        result["written"] = sum(recorder.written)
        result["written_per_channel"] = list(recorder.written)
        result["max_queue"] = recorder.max_fill
        result["lost"] = recorder.lost
        result["write_error"] = recorder.error
        send("record_done", result)
    elif calib:
        result["spots"] = spots
        send("calib_done", result)
    else:
        send("live_done", result)


def _empty(queues):
    """The simulated camera can be behind with the triggers. A process ends only when all that it put into a queue has
    gone through, so what nobody reads any more is taken out here."""
    for q in queues or ():
        if q is None:
            continue
        end = time.perf_counter() + 1.0
        try:
            while time.perf_counter() < end:
                q.get(timeout=0.05)
        except queue.Empty:
            pass
        q.cancel_join_thread()


def board_worker(cfg, cmd_q, status_q, trigger_queues, static_state, exposure_queues=None):
    from ..drivers import connect

    _high_priority()
    board = None
    run_id = None

    alone = Alone("Board", light=True)

    def send(kind, data=None):
        if not alone.gone:
            status_q.put(("board", kind, data))

    def open_board():
        nonlocal board
        try:
            board, label, device = connect(cfg, "board", trigger_queues=trigger_queues, static_state=static_state,
                                           exposure_queues=exposure_queues)
            board.on_sweep_error = sweep_failed
            send("opened", {"label": label, "device": device, "clock": board.clocked})
        except Exception as error:
            board = None
            send("open_failed", str(error))

    def done(error):
        send("run_done", {"error": error, "ticks": board.ticks_done, "total": board.total, "run": run_id,
                          "exposures": dict(board.exposure_report)})
        send("static", dict(board.static))

    def sweep_failed(error):
        send("error", f"the function generator ended: {error}. All outputs set by hand are off.")
        send("static", dict(board.static))

    open_board()

    last = 0.0
    while True:
        try:
            cmd = cmd_q.get(timeout=0.2)
        except queue.Empty:
            if alone.look():  # a recording goes on to its planned end; closing the board below switches everything off
                if board is None or not board.running or board.sweeping or board.total is None or alone.stop_asked:
                    break
                alone.goes_on((board.total - board.ticks_done) / board.rate)
                continue
            if board is not None and board.running and not board.sweeping and time.perf_counter() - last > 0.25:
                send("progress", {"ticks": board.ticks_done, "total": board.total, "run": run_id,
                                  "exposures": board.exposures_seen})
                last = time.perf_counter()
            continue
        if cmd is None or cmd[0] == "quit":
            break
        if cmd[0] == "open":
            if board is None:
                open_board()
            continue
        if board is None:
            if cmd[0] not in ("stop", "safe"):
                send("error", "The board is not connected.")
            continue
        try:
            if cmd[0] == "run":
                if board.running and not board.sweeping:
                    raise RuntimeError("The board is already running.")
                run_id = cmd[2]
                board.run(cmd[1], on_done=done)
                if cmd[1].camera_waits:
                    board.wait_playing(cmd[1])
                send("running", {"total": board.total, "run": run_id})
                send("static", dict(board.static))
            elif cmd[0] == "stop":
                sweeping = board.sweeping
                board.stop()
                if sweeping:
                    send("static", dict(board.static))
            elif cmd[0] == "static":
                board.set_static(**cmd[1])
                send("static", {**board.static, "seen": list(static_state or ())})
            elif cmd[0] == "hand":
                board.set_hand(*cmd[1:])
            elif cmd[0] == "block_laser":
                board.block_laser()
            elif cmd[0] == "shutters":
                board.set_shutters(cmd[1])
                send("static", dict(board.static))
            elif cmd[0] == "safe":
                board.stop()
                board.make_safe(keep_shutters=bool(cmd[1]) if len(cmd) > 1 else False)
                send("static", dict(board.static))
        except Exception as error:
            send("error", str(error))
    problem = ""
    try:
        if board is not None:
            board.close()
    except Exception as error:
        problem = str(error) or type(error).__name__
    alone.end()
    _empty(trigger_queues)
    if _program_gone():
        status_q.cancel_join_thread()
    else:
        send("closed", problem)
