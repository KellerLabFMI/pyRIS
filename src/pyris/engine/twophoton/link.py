"""One thread for each slow device (serial ports). Commands return at once; what the device says is in `state`."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict, deque
from concurrent.futures import Future

from ..follows import Blocked
from ..journal import device


class Link:
    """connect() gives an open driver. read(driver) gives its state as a dict, asked for every period_s, and not again for at least rest_s after an
    answer, however long that took: somebody else may need the line.

    do(f, key): f(driver) in the thread, in order. A command that is still waiting is replaced by a newer one with the same
    key, so that dragging a slider does not fill the queue. The Future has the result; errors nobody waits for are kept for
    take_errors().

    A device that gives no answer for LOST_S is let go: it counts as not connected, and reopen() tries again."""

    LOST_S = 2.0
    KEPT = 600  # readings

    def __init__(self, name: str, connect, read, period_s: float = 0.1, rest_s: float = 0.0):
        self.name, self._connect, self._read, self.period, self.rest = name, connect, read, period_s, rest_s
        self.driver, self.state, self.error, self.label = None, {}, "", ""
        self.readings: deque = deque(maxlen=self.KEPT)  # (time.perf_counter() when the answer was there, state), for the details of each frame
        self.answered = False  # opened, or failed to
        self.lost = False  # it was let go because it did not answer: nobody knows what it does now
        self._todo: OrderedDict = OrderedDict()
        self._count = 0
        self._errors: list[str] = []
        self._alarms: list[str] = []
        self.close_error = ""
        self._wake = threading.Condition()
        self._closing = False
        self._reopen = True
        self._thread = threading.Thread(target=self._loop, name=name, daemon=True)
        self._thread.start()

    @property
    def connected(self) -> bool:
        return self.driver is not None

    def do(self, f, key=None, quiet: bool = False, first: bool = False) -> Future:
        """quiet: the caller looks at the Future itself. first: before everything that waits."""
        done = Future()
        with self._wake:
            if key is None:
                self._count += 1
                key = self._count
            old = self._todo.pop(key, None)
            if old is not None:
                old[1].cancel()
            self._todo[key] = (f, done, quiet)
            if first:
                self._todo.move_to_end(key, last=False)
            self._wake.notify()
        return done

    def reopen(self) -> None:
        with self._wake:
            if self.driver is None:
                self._reopen, self.answered = True, False
                self._wake.notify()

    def take_errors(self) -> list[str]:
        with self._wake:
            out, self._errors = self._errors, []
        return out

    def take_alarms(self) -> list[str]:
        """Critical: it was told to move and did not."""
        with self._wake:
            out, self._alarms = self._alarms, []
        return out

    def _alarm(self, text):
        with self._wake:
            self._alarms.append(f"{self.name}: {text}")

    def _fail(self, text):
        with self._wake:
            if text not in self._errors:
                self._errors.append(text)

    def _keep(self, state: dict) -> None:
        self.state = state
        self.readings.append((time.perf_counter(), state))

    def _open(self):
        self._reopen, driver = False, None
        try:
            driver = self._connect()
            self._keep(self._read(driver))
            self.driver, self.error, self.label, self.lost = driver, "", driver.label, False
        except Exception as error:
            self.error = str(error) or type(error).__name__
            if driver is not None:  # it is open, but does not answer as it should: it would keep its port, and could not be opened again
                try:
                    driver.close()
                except Exception:
                    pass  # why it cannot be used is known
        self.answered = True

    def _loop(self):
        next_read, failed, since = 0.0, 0, 0.0
        while True:
            with self._wake:
                if not self._todo and not self._closing and not self._reopen:
                    self._wake.wait(max(0.001, next_read - time.monotonic()) if self.driver else 0.5)
                item = self._todo.popitem(last=False)[1] if self._todo else None
                if item is None and self._closing:
                    break
            if self._reopen:
                self._open()
            if item is not None:
                f, done, quiet = item
                if not done.set_running_or_notify_cancel():
                    continue
                try:
                    if self.driver is None:
                        raise RuntimeError(f"{self.name} is not connected{': ' + self.error if self.error else ''}.")
                    done.set_result(f(device(self.name, self.driver)))
                except Exception as error:
                    done.set_exception(error)
                    if isinstance(error, Blocked) and not quiet:
                        self._alarm(str(error))
                    elif not quiet:
                        self._fail(f"{self.name}: {error}")
                next_read = 0.0  # show the effect at once
            if self.driver is not None and time.monotonic() >= next_read:
                next_read = time.monotonic() + self.period
                try:
                    self._keep(self._read(self.driver))
                    failed = 0
                    for text in getattr(self.driver, "follow_up", lambda state: ())(self.state):
                        self._alarm(text)
                except Exception as error:
                    failed += 1
                    since = time.monotonic() if failed == 1 else since
                    if failed >= 3 and time.monotonic() - since >= self.LOST_S:  # one garbled answer is no news
                        self._fail(f"{self.name} does not answer any more: {error}. Check it, then connect it again on the "
                                   "Devices page.")
                        if getattr(getattr(self.driver, "watch", None), "waits", False):
                            self._alarm("It was told to move and does not answer any more. Nobody knows where it is.")
                        self._let_go(str(error))
                        failed = 0
                next_read = max(next_read, time.monotonic() + self.rest)
        self._let_go()

    def _let_go(self, why: str = "") -> None:
        driver, self.driver = self.driver, None
        if driver is None:
            return
        self._keep({})
        self.error, self.label, self.lost = why, "", bool(why)
        try:
            driver.close()
        except Exception as error:
            self.close_error = str(error) or type(error).__name__
            if not why:  # else it is known
                self._fail(f"{self.name}: {error}")

    def close(self) -> bool:
        """Leaves the device in its safe state. False: there was none. An error if it did not confirm that."""
        connected = self.connected
        with self._wake:
            self._closing = True
            self._wake.notify()
        self._thread.join(timeout=10)
        if self._thread.is_alive():
            raise RuntimeError("it does not answer")
        if self.lost:
            raise RuntimeError(f"the connection was lost before ({self.error})")
        if self.close_error:
            raise RuntimeError(self.close_error)
        return connected
