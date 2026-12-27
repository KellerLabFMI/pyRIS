"""A setup for electrophysiology on the other computer starts the recordings, and the imaging listens. No Qt in here.

The other program writes its stack ID into the file that all programs of the setup share (stackid.write_current) when Record is pressed there. This
looks for a new one again and again. It is as fast as the file server, some tenths of a second: the exact time of the first image is where the
start trigger of the imaging rises in the recording of the other program.
"""

from __future__ import annotations

import threading
import time


class Waiting:
    EVERY_S = 0.1
    ANSWER_S = 5.0  # a file server that does not answer for so long is told

    def __init__(self, read):
        """read: as stackid.read_current. What the file says at first is about an earlier recording."""
        self._read, self._last, self._known = read, None, False
        self._number: int | None = None  # stack ID of a recording that has started and was not taken yet
        self._why = ""
        self._answered = time.monotonic()
        self._over = threading.Event()
        threading.Thread(target=self._look, name="wait for the start", daemon=True).start()

    @property
    def ready(self) -> bool:
        """It knows the last recording. One that starts before this is not seen."""
        return self._known

    @property
    def error(self) -> str:
        """Why a start would not be seen now."""
        return self._why or ("the file server does not answer" if time.monotonic() - self._answered > self.ANSWER_S else "")

    def take(self) -> int | None:
        """The stack ID of a recording that has started since the last call."""
        number, self._number = self._number, None
        return number

    def end(self) -> None:
        self._over.set()

    def _look(self) -> None:
        while not self._over.is_set():
            try:
                told, self._why = self._read(), ""
            except Exception as error:  # the file server may come back
                self._why = str(error) or type(error).__name__
                self._answered = time.monotonic()
                self._over.wait(self.EVERY_S)
                continue
            self._answered = time.monotonic()
            first = told["stack_ids"][0] if told and told["stack_ids"] else None  # the same for all files of a recording, whoever writes it
            if self._known and first is not None and first != self._last:
                self._number = first
            self._last, self._known = first, True
            self._over.wait(self.EVERY_S)
