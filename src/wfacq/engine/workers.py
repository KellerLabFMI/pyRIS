"""Acquisition processes.

  one process per camera   reads every frame, writes it to the .wid, and copies the
                           newest frame (at most ~30 per second) to shared memory for
                           the display. Reading and writing are two threads with a
                           large queue between them, so a slow disk moment never stalls
                           the camera driver. The display can never slow either.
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

PREVIEW_HEADER = 8  # int64 values: seq, n_lines, line_length, counter, frame_no, saturated, 0, 0


def _high_priority():
    if sys.platform == "win32":
        try:
            import ctypes
            HIGH = 0x00000080
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), HIGH)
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
        self.head[1:6] = (h, w, counter, frame_no, int((frame >= 65535).sum()))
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


def camera_worker(cfg, index, cmd_q, status_q, preview_name, max_pixels, trigger_queue=None, static_state=None):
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
                     write_wii)
        except Exception as error:
            send("error", f"Camera {index}: {error}\n{traceback.format_exc()}")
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


def _run_job(cam, job, cmd_q, send, preview, index, find_spot, image_to_sensor, WidWriter, check_counters, write_wii):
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

    spots = []
    background = None
    cam.start()
    send("armed", {"frames": n_target})
    t0 = time.perf_counter()
    last_preview = [0.0] * n_out
    last_status = 0.0
    received = 0
    stop_requested = False
    while True:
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
        except queue.Empty:
            pass
        if stop_requested:
            # drain what the driver already has, briefly
            got = cam.read(timeout_s=0.05) if record else None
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
            write_q.put((out_k, frame))  # blocks only if ~4 GB are waiting; the driver FIFO keeps buffering
            max_fill[0] = max(max_fill[0], write_q.qsize())
        if calib:
            if received == 1:
                background = frame.astype(np.float32)
            else:
                s = find_spot(frame, background)
                sx, sy = image_to_sensor(s["x"], s["y"], job["roi"], job["binning"])
                spots.append({"sx": float(sx), "sy": float(sy), "snr": float(s["snr"]), "peak": s["peak"]})
        now = time.perf_counter()
        if now - last_preview[out_k] > 1 / 30:
            previews[out_k].put(frame, counter, (received - 1) // n_out + 1)
            last_preview[out_k] = now
        if now - last_status > 0.25:
            send("progress", {"received": received, "written": min(written), "queue": write_q.qsize() if write_q else 0,
                              "target": n_target})
            last_status = now

    result = {"received": received, "target": n_target, "stopped_early": bool(stop_requested)}
    result.update(check_counters(counters))
    for p in previews:
        if p is not preview:
            p.close()
    if record:
        write_q.put(None)
        wt.join()
        for w in writers:
            w.close()
        result["written"] = sum(written)
        result["written_per_channel"] = list(written)
        result["max_queue"] = max_fill[0]
        result["write_error"] = write_error[0] if write_error else None
        for k, o in enumerate(outputs):
            with open(o["frames_csv"], "w", encoding="utf-8") as f:
                f.write("frame,camera_counter,arrival_s\n")
                rows = list(zip(counters, arrival))[k::n_out]
                for i, (c, a) in enumerate(rows):
                    f.write(f"{i},{c},{a:.6f}\n")
            extra = dict(o.get("wii_extra", {}))
            extra["Frames_saved"] = written[k]
            extra["Frames_missing_camera_counter"] = result["missing"]
            write_wii(o["wii"], job["fps"], job["exposure_s"] * 1e3, job["roi"], cam.frame_shape, extra)
            if record.get("done_marker"):  # tells the online compressor that the file is complete
                with open(str(o["wid"]) + ".done", "w") as f:
                    f.write(str(written[k]))
        send("record_done", result)
    elif calib:
        result["spots"] = spots
        send("calib_done", result)
    else:
        send("live_done", result)


def board_worker(cfg, cmd_q, status_q, trigger_queues, static_state):
    from .board import create_board

    _high_priority()
    board = create_board(cfg, trigger_queues=trigger_queues, static_state=static_state)

    def send(kind, data=None):
        status_q.put(("board", kind, data))

    try:
        send("opened", board.open())
        ok = True
    except Exception as error:
        send("error", f"The board did not open: {error}")
        ok = False

    def done(error):
        send("run_done", {"error": error, "ticks": board.ticks_done, "total": board.total})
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
