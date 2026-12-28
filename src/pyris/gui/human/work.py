"""One thing after the other in a thread, for a window: the newest wish of each kind counts, and nothing is calculated while anything is recorded."""

from __future__ import annotations

import threading


class Stopped(Exception):
    """The window was closed, or something newer of this kind is wanted."""


class Worker:
    def __init__(self, busy=lambda: False):
        self.busy, self.doing, self.share = busy, "", 0.0
        self._wanted: dict[str, tuple] = {}
        self._got: list[tuple] = []
        self._lock, self._wake, self._closed, self._now = threading.Lock(), threading.Event(), False, None
        self._mine, self._kind = None, None
        self._end = threading.Event()  # the window has closed
        threading.Thread(target=self._run, name="human", daemon=True).start()

    def ask(self, kind: str, words: str, call) -> None:
        """call(wait) in the thread. wait() is to be called now and then: it holds while something is recorded, and ends the call if it is not wanted any more. words: what
        the user reads meanwhile. The answer comes with take()."""
        with self._lock:
            self._wanted.pop(kind, None)
            self._wanted[kind] = words, call
        self._wake.set()

    def stop(self) -> None:
        """All that is wanted or under way."""
        with self._lock:
            self._wanted.clear()
            self._now = None
            self.doing = ""

    def take(self) -> list[tuple]:
        """(kind, answer or None, what went wrong) of all that has ended."""
        with self._lock:
            got, self._got = self._got, []
        return got

    def close(self) -> None:
        self._closed = True
        self.stop()
        self._end.set()
        self._wake.set()

    def stopped(self) -> bool:
        """For what runs in another process: whether it should end."""
        return self._closed or self._now is not self._mine or self._kind in self._wanted

    def _hold(self) -> None:
        while self.busy() and not self.stopped():
            self._end.wait(0.2)
        if self.stopped():
            raise Stopped

    def _run(self) -> None:
        while not self._closed:
            with self._lock:
                kind = next(iter(self._wanted), None)
                words, call = self._wanted.pop(kind) if kind else ("", None)
                self._mine = self._now = object()
                self._kind, self.doing, self.share = kind, words, 0.0
            if call is None:
                self._wake.wait()
                self._wake.clear()
                continue
            answer, wrong = None, ""
            try:
                self._hold()
                answer = call(self._hold)
            except (Stopped, InterruptedError):
                continue
            except (ValueError, OSError, MemoryError) as error:
                wrong = str(error) or type(error).__name__
            except Exception as error:  # of the packages
                wrong = f"{type(error).__name__} {error}"
            with self._lock:
                if self._now is self._mine:
                    self._got.append((kind, answer, wrong))
                    self.doing = ""
