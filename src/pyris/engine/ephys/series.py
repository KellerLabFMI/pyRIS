"""A recording that the ePhys starts by itself, and its files. No Qt in here.

After the longest time of a file (storage.limit_file, storage.max_file_min) it goes on in another one with a stack ID of its own. The number is taken early,
because the file server may be slow, and the file changes only once it is there: as long as there is none, the recording goes on in the file that it has.
Nothing ever ends because of a number.
"""

from __future__ import annotations

import threading

EARLY_S = 60.0  # before the next file begins its stack ID is taken, or half a file before, as for the images
AGAIN_S = 1.0  # after a failure


class Series:
    def __init__(self, number: int, limit_s: float, longest_s: float, take, tell, divide, say):
        """number: stack ID of the first file. limit_s: longest time of a file, 0: no limit. longest_s: the recording ends by itself after this, 0: it does not.
        take(): the next stack ID. tell(numbers): to those who record along, one number for each file. Both raise if that is not possible now.
        divide(file, seconds): the file with this number (of the core) is followed by another one after so long. say(text, level)."""
        self.numbers = [number]  # one for each file
        self.limit_s, self.longest_s = limit_s, longest_s
        self._take, self._tell, self._divide, self._say = take, tell, divide, say
        self._lock = threading.Lock()
        self._files = 0  # that have begun
        self._over = threading.Event()

    def began(self, file: int) -> tuple[int, int]:
        """A file has begun. file: its number in the core. Returns its stack ID, and which file of the recording it is, from 1."""
        with self._lock:
            self._files += 1
            k = self._files
            number = self.numbers[k - 1]
        if self.limit_s and not (self.longest_s and k * self.limit_s >= self.longest_s):
            threading.Thread(target=self._prepare, args=(file,), name="next stack ID", daemon=True).start()
        return number, k

    @property
    def number(self) -> int:
        """Stack ID of the newest file that has begun."""
        return self.numbers[max(0, self._files - 1)]

    def _prepare(self, file: int) -> None:
        if self._over.wait(max(self.limit_s - EARLY_S, self.limit_s / 2)):
            return
        number, failed = None, False
        while True:
            try:
                if number is None:
                    number = self._take()
                self._tell([*self.numbers, number])
                break
            except Exception as error:
                if not failed:
                    failed = True
                    self._say(f"There is no stack ID for the next file yet, the recording goes on in this one: {error}", "WARN")
            if self._over.wait(AGAIN_S):
                break
        with self._lock:
            if self._over.is_set():
                if number is not None:
                    self._unused(number)
                return
            self.numbers.append(number)
        if failed:
            self._say("There is a stack ID for the next file now.", "INFO")
        try:
            self._divide(file, self.limit_s)
        except RuntimeError:  # the board has just stopped
            pass

    def _unused(self, number: int) -> None:
        self._say(f"The stack ID {number} stays unused: the recording ended before it needed another file.", "INFO")

    def end(self) -> None:
        with self._lock:
            if not self._over.is_set():
                self._over.set()
                if len(self.numbers) > self._files:
                    self._unused(self.numbers[-1])
