"""Processes that calculate on all cores what can wait: movies in the data viewer, the search for a reference image.

A recording comes first, always, and so does a closed loop. While there is one on this computer, in this program or in another pyRIS,
recording() is True, and whoever uses these processes stops. They have a low priority, so that the window and the live view go before them too.

    pool = Pool()
    job = pool.job()
    future = job.submit(function, ...)    the function calls stopped() often, and gives up if that is True
    job.cancel()
"""

from __future__ import annotations

import multiprocessing as mp
import os
import pickle
import tempfile
import threading
import time
from concurrent.futures import Future, ProcessPoolExecutor
from pathlib import Path

from . import accounts

MOST = 61  # Windows cannot wait for more processes at once
JOBS = 64  # so many can be under way
MARK_S, FRESH_S = 1.0, 4.0  # how often a recording is marked, and how long a mark counts


def scratch(name: str) -> str:
    """A new folder for temporary files. With the number of this program, so that cleanup.py finds what a killed one has left behind."""
    return tempfile.mkdtemp(prefix=f"pyris_{name}_{os.getpid()}_")


def cores() -> int:
    """Those that this program may use."""
    return len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1


# ------------------------------------------------------------------ is something recorded?
_here: dict = {}  # who records in this program: when it was last told
_marked = _looked = 0.0
_elsewhere = False
_begins: list = []  # what is called when the first one begins in this program


def _marks() -> Path:
    return accounts.common() / "pyris_recording"


def when_one_begins(call) -> None:
    """call() as soon as a recording begins in this program. It is the window that calls: it may wake up a thread, and nothing more."""
    _begins.append(call)


def no_longer(call) -> None:
    if call in _begins:
        _begins.remove(call)


def tell(who, on: bool) -> None:
    """who (an engine) records or not. The window says it all the time: what is not repeated does not count any more, because its window was
    closed, or its program was killed. For the other programs there is a file that has to be new."""
    global _marked
    file, now = _marks() / str(os.getpid()), time.monotonic()
    for old in [k for k, at in list(_here.items()) if now - at >= FRESH_S]:
        _here.pop(old, None)
    before = bool(_here)
    if on:
        _here[id(who)] = now
        if not before:
            for call in tuple(_begins):
                call()
    else:
        _here.pop(id(who), None)
    try:
        if on and (not before or now - _marked > MARK_S):
            _marked = now
            file.parent.mkdir(exist_ok=True)
            file.touch()
        elif before and not _here:
            file.unlink(missing_ok=True)
    except OSError:
        pass  # the other programs then do not know


def recording() -> bool:
    """Something is recorded on this computer."""
    global _looked, _elsewhere
    if any(time.monotonic() - at < FRESH_S for at in list(_here.values())):
        return True
    if time.monotonic() - _looked > 0.1:
        _looked = time.monotonic()
        _elsewhere = _by_others()
    return _elsewhere


def _by_others() -> bool:
    own = str(os.getpid())
    try:
        return any(f.name != own and time.time() - f.stat().st_mtime < FRESH_S for f in os.scandir(_marks()))
    except OSError:  # there is none, or one has just ended
        return False


# ------------------------------------------------------------------ the processes
class Pool:
    """keep(*args) is called once in each process, for what all jobs need. They start at once; that takes up to a second, in which jobs can
    be given already."""

    def __init__(self, keep=None, args=(), most: int = MOST):
        context = mp.get_context("spawn")
        self.size = min(most, MOST, cores())
        self._ended = context.RawArray("b", JOBS)
        self._number, self._lock = 0, threading.Lock()
        # in memory that they share: to start a process takes as long as it needs to read what it is given
        data = pickle.dumps((keep, args), pickle.HIGHEST_PROTOCOL)
        shared = context.RawArray("b", len(data))
        memoryview(shared).cast("B")[:] = data
        self._pool = ProcessPoolExecutor(self.size, context, _begin, (self._ended, shared))
        threading.Thread(target=self._start, name="starting helpers", daemon=True).start()

    def _start(self) -> None:
        """One for each job that comes while the others are busy, or still starting."""
        try:
            for _ in range(self.size):
                self._pool.submit(cores)
        except RuntimeError:
            pass  # closed meanwhile

    def job(self) -> "Job":
        with self._lock:
            self._number = (self._number + 1) % JOBS
            self._ended[self._number] = 0
            return Job(self, self._number)

    def close(self) -> None:
        """Returns at once. What they are doing they give up at the next stopped()."""
        for i in range(JOBS):
            self._ended[i] = 1
        self._pool.shutdown(wait=False, cancel_futures=True)


class Job:
    def __init__(self, pool: Pool, number: int):
        self.pool, self.number = pool, number
        self._futures: list[Future] = []

    def submit(self, f, *args) -> Future:
        out = self.pool._pool.submit(_do, self.number, f, args)
        self._futures = [x for x in self._futures if not x.done()] + [out]
        return out

    def cancel(self) -> None:
        self.pool._ended[self.number] = 1
        for f in self._futures:
            f.cancel()


# ------------------------------------------------------------------ in a process
_all_ended = None
_now = 0


def _begin(ended, shared) -> None:
    global _all_ended
    _all_ended = ended
    from .compression import _set_low_priority  # only the helper processes need it, not the window
    _set_low_priority()
    threading.Thread(target=_end_with_program, daemon=True).start()
    keep, args = pickle.loads(memoryview(shared).cast("B"))
    if keep is not None:
        keep(*args)


def _end_with_program() -> None:
    mp.parent_process().join()  # also when it has crashed or was killed
    os._exit(0)


def _do(number: int, f, args):
    global _now
    _now = number
    return None if stopped() else f(*args)


def stopped() -> bool:
    """Nobody wants the result of this job any more."""
    return _all_ended is not None and bool(_all_ended[_now])
