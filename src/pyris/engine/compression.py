"""Lossless compression of .wid movies into HDF5.

The raw .wid is always written first, so compression can never cost frames:

  online    a separate low-priority process follows the growing .wid file and
            compresses what is already on disk. If it falls behind it simply finishes
            after the recording. The raw file stays until the copy is verified (and is
            only deleted when storage.delete_raw_after_verify is on).
  posthoc   `pyris-compress <file or folder>` does the same for finished recordings.

Output: <name>.h5 with dataset 'frames' (n, n_lines, line_length) uint16, one chunk per
frame, plus the .wii settings as attributes. Codecs:
  zstd   Blosc2 + zstd + bit shuffle (hdf5plugin); fast. On a session of 2026 (ch525) every level
         gave 60-62 % of the .wid size (about 1.6x); level 1 is the sensible default.
         MATLAB needs the HDF5 plugin folder: setenv('HDF5_PLUGIN_PATH', <hdf5plugin.PLUGIN_PATH>)
         before h5read (print it with `pyris-compress --plugin-path`).
  gzip   built into every HDF5 reader, plain MATLAB h5read works; slower to write.
`pyris-compress --to-wid file.h5` restores the exact original .wid (verified byte for byte), with the ending that it had (endings.py).
"""

from __future__ import annotations

import argparse
import hashlib
import multiprocessing as mp
import os
import sys
import time
from pathlib import Path

import numpy as np

from .endings import raw_beside, raw_ending
from .savefile import replace
from .widfile import HEADER, WidReader, WidWriter, read_wii


SILENT_S = 300.0  # a movie that does not grow for so long was left by its recorder


def _left_alone() -> bool:
    """The program that started this process has ended."""
    parent = mp.parent_process()
    return parent is not None and not parent.is_alive()


def _filter_kwargs(codec: str, level: int) -> dict:
    if codec == "gzip":
        return {"compression": "gzip", "compression_opts": int(level), "shuffle": True}
    # Blosc2 compresses with one thread unless told otherwise: 4 threads took level 1 from about
    # 54 to 93 frames/s on the acquisition PC (16 cores); more gave nothing. The process runs at low
    # priority, so these threads never compete with the cameras.
    os.environ.setdefault("BLOSC_NTHREADS", "4")
    import hdf5plugin
    return dict(hdf5plugin.Blosc2(cname="zstd", clevel=int(level), filters=hdf5plugin.Blosc2.BITSHUFFLE))


def _set_low_priority() -> None:
    if sys.platform == "win32":
        try:
            import ctypes
            BELOW_NORMAL = 0x00004000
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), BELOW_NORMAL)
        except Exception:
            pass
    else:
        try:
            os.nice(10)
        except Exception:
            pass


def compress_wid(wid_path, out_path=None, codec: str = "zstd", level: int = 3, follow_done_file=None,
                 progress=None, poll_s: float = 0.2, wait=lambda: None) -> Path:
    """Compress a .wid. With follow_done_file, keep following the growing file until
    that marker file exists and every frame has been compressed. wait() is called before each batch."""
    import h5py

    wid_path = Path(wid_path)
    out_path = Path(out_path) if out_path else wid_path.with_suffix(".h5")
    tmp = out_path.with_suffix(".h5.partial")
    began = time.time()  # wait for the first frame header
    while not wid_path.exists() or wid_path.stat().st_size < 4:
        if follow_done_file is None or Path(follow_done_file).exists():
            if not wid_path.exists() or wid_path.stat().st_size < 4:
                raise ValueError(f"{wid_path} has no frames.")
        elif _left_alone() and time.time() - began > SILENT_S:
            raise ValueError(f"{wid_path} has no frames, and the program that records has ended.")
        time.sleep(poll_s)
    with open(wid_path, "rb") as f:
        line_length, n_lines = HEADER.unpack(f.read(4))
    record = 4 + 2 * line_length * n_lines
    done = 0
    with h5py.File(tmp, "w") as h5, open(wid_path, "rb", buffering=8 * 1024 * 1024) as f:
        ds = h5.create_dataset("frames", shape=(0, n_lines, line_length), maxshape=(None, n_lines, line_length),
                               dtype="<u2", chunks=(1, n_lines, line_length), **_filter_kwargs(codec, level))
        ds.attrs["source"] = wid_path.name
        ds.attrs["layout"] = "frames[i] is one camera frame (n_lines, line_length) as stored in the .wid"
        ds.attrs["codec"] = codec
        wii = wid_path.with_suffix(".wii")
        if wii.exists():
            for k, v in read_wii(wii).items():
                h5.attrs[k] = v
        batch = 32 if follow_done_file is None else 8  # beside a recording: short turns at the disk
        last_growth = time.time()
        while True:
            wait()
            size = os.path.getsize(wid_path)
            available = size // record - done
            finished = follow_done_file is None or Path(follow_done_file).exists()
            if available <= 0:
                if finished and os.path.getsize(wid_path) // record == done:
                    break
                if time.time() - last_growth > SILENT_S:  # the recorder died without marking the end
                    break
                time.sleep(poll_s)
                continue
            take = min(available, batch)
            f.seek(done * record)
            buf = f.read(take * record)
            take = len(buf) // record
            arr = np.frombuffer(buf[: take * record], dtype="<u2").reshape(take, record // 2)
            if np.any(arr[:, 0] != line_length) or np.any(arr[:, 1] != n_lines):
                raise ValueError(f"Frame size changed inside {wid_path}.")
            ds.resize(done + take, axis=0)
            ds[done:done + take] = arr[:, 2:].reshape(take, n_lines, line_length)
            done += take
            last_growth = time.time()
            if progress:
                progress(done)
        ds.attrs["n_frames"] = done
    replace(tmp, out_path)
    return out_path


def _digest_wid(path, chunk=64 * 1024 * 1024, wait=lambda: None) -> str:
    h = hashlib.blake2b(digest_size=20)
    with open(path, "rb") as f:
        while True:
            wait()
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _digest_h5_as_wid(path, wait=lambda: None) -> str:
    import h5py
    h = hashlib.blake2b(digest_size=20)
    with h5py.File(path, "r") as f:
        ds = f["frames"]
        n, n_lines, line_length = ds.shape
        head = HEADER.pack(line_length, n_lines)
        for i in range(0, n, 32):
            wait()
            block = ds[i:i + 32]
            for fr in block:
                h.update(head)
                h.update(np.ascontiguousarray(fr, dtype="<u2").tobytes())
    return h.hexdigest()


def verify(wid_path, h5_path, wait=lambda: None) -> bool:
    """True if the HDF5 file decodes to exactly the bytes of the .wid file."""
    return _digest_wid(wid_path, wait=wait) == _digest_h5_as_wid(h5_path, wait=wait)


def h5_to_wid(h5_path, wid_path=None) -> Path:
    """The .wid as it was. FileExistsError if there is one: raw data are never written over."""
    import h5py
    h5_path = Path(h5_path)
    wid_path = Path(wid_path) if wid_path else None
    with h5py.File(h5_path, "r") as f:
        wid_path = wid_path or h5_path.with_suffix(raw_ending({"raw_ending": f.attrs.get("Raw_ending")}, ".wid"))
        if wid_path.exists():
            raise FileExistsError(f"{wid_path} is there already, and stays as it is.")
        part = wid_path.with_name(wid_path.name + ".partial")
        w = WidWriter(part)
        try:
            ds = f["frames"]
            for i in range(0, ds.shape[0], 32):
                for fr in ds[i:i + 32]:
                    w.write(fr)
        finally:
            w.close()
    replace(part, wid_path)
    return wid_path


def online_worker(wid_path: str, done_file: str, codec: str, level: int, delete_raw: bool, status_queue=None,
                  wait=lambda: None) -> None:
    """Compress and check one file of a recording that may still be running."""
    try:
        out = compress_wid(wid_path, codec=codec, level=level, follow_done_file=done_file, wait=wait)
        ended = os.path.exists(done_file)  # asked before the check: from then on nothing is added that the check would not see
        ok = verify(wid_path, out, wait)
        try:
            os.remove(done_file)
        except OSError:
            pass
        msg = f"compressed {Path(wid_path).name} -> {out.name} ({'verified' if ok else 'VERIFY FAILED'})"
        if ok and delete_raw and not ended:
            msg += ", raw kept: the recorder has not said that it is complete"
        elif ok and delete_raw:
            for attempt in range(20):  # playback may have the file open for a moment
                try:
                    os.remove(wid_path)
                    msg += ", raw deleted"
                    break
                except PermissionError:
                    time.sleep(0.5)
            else:
                msg += ", raw kept: another program has it open"
        if status_queue is not None:
            status_queue.put(("compression", "done", {"file": str(wid_path), "ok": ok, "message": msg}))
    except Exception as error:  # report, never crash the acquisition
        if status_queue is not None:
            status_queue.put(("compression", "done", {"file": str(wid_path), "ok": False, "message": f"compression failed: {error}"}))


def online_queue(jobs, codec: str, level: int, delete_raw: bool, status_queue=None, hold=None) -> None:
    """One process per channel for a whole recording: compresses its files one after the other, so that a
    recording of many files never has more of them than channels. None in jobs ends it.
    hold: time until which the disk belongs to the cameras, because frames are waiting to be written."""
    import queue
    _set_low_priority()

    def wait():
        while hold is not None and time.time() < hold.value:
            time.sleep(0.2)
    while True:
        try:
            wid = jobs.get(timeout=5)
        except queue.Empty:
            if _left_alone():
                return
            continue
        if wid is None:
            return
        online_worker(wid, wid + ".done", codec, level, delete_raw, status_queue, wait)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Compress .wid movies to HDF5 losslessly, or restore them.")
    p.add_argument("paths", nargs="*", help=".wid / .h5 files or folders")
    p.add_argument("--codec", default="zstd", choices=["zstd", "gzip"])
    p.add_argument("--level", type=int, default=3)
    p.add_argument("--delete-raw", action="store_true", help="delete the .wid after a verified copy")
    p.add_argument("--to-wid", action="store_true", help="restore .wid files from .h5")
    p.add_argument("--plugin-path", action="store_true", help="print the HDF5 plugin folder for MATLAB")
    a = p.parse_args(argv)
    if a.plugin_path:
        import hdf5plugin
        print(hdf5plugin.PLUGIN_PATH)
        return 0
    files = []
    for path in map(Path, a.paths):
        found = path.rglob("*.h5") if a.to_wid else {*path.rglob("*.wid"), *(p for wii in path.rglob("*.wii") if (p := raw_beside(wii)).exists())}
        files.extend(sorted(found) if path.is_dir() else [path])
    status = 0
    for path in files:
        t0 = time.time()
        if a.to_wid:
            try:
                print(f"{path} -> {h5_to_wid(path)} ({time.time() - t0:.0f} s)")
            except FileExistsError as error:
                print(f"{path}: {error}")
                status = 1
            continue
        n = len(WidReader(path))
        out = compress_wid(path, codec=a.codec, level=a.level,
                           progress=lambda d: print(f"\r{path.name}: {d}/{n}", end="", flush=True))
        ok = verify(path, out)
        ratio = os.path.getsize(path) / max(1, os.path.getsize(out))
        print(f"\r{path.name} -> {out.name}: {ratio:.2f}x, {'verified' if ok else 'VERIFY FAILED'} "
              f"({time.time() - t0:.0f} s)")
        if not ok:
            status = 1
        elif a.delete_raw:
            os.remove(path)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
