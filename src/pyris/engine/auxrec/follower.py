"""For a listener: which stack ID does a recording belong to?

The main program (leader in the code) starts the recordings. It writes its file with the numbers (stackid.write_current) before
the shutter signal rises: the number of the first file before the first rise, each next one before its rise, sometimes a
minute early. So the n-th rise of a recording belongs to its n-th number.

A number is only used if that is certain. The file still names the last recording when the main program could not write it, so a
recording that was seen before gives no number: the data then keep their temporary name, and the user is told. Looking
ends when the signal falls, because after that the file may already be about the next recording.

Listening can begin in the middle of a recording: the program was started late, or its board had stopped and came back. How
many rises there were before is not known then, so this file gets no number, only the words which one it probably is. One of
the next files gets one again: between two rises the main program writes one number, long before the second of them. So if there is
a new one just after a rise, it belongs to that rise (only if the main program says how long its files are: "file_min").
"""

from __future__ import annotations

import threading
import time

from .. import stackid

SOON_S = 2.0  # so soon after a rise the main program has not yet written the number of the file after this one
SHORTEST_MIN = 0.5  # if its files are at least so long: it writes half a file early


class _Recording:
    """Of the main program, as seen from here."""

    def __init__(self, blind: str = ""):
        self.name = None  # as in the main program's file, once it was read
        self.rises = 0
        self.blind = blind  # why it is not known which of its numbers is next
        self.unsure = ""  # why a rise may have been missed: then only its first number is certain
        self.there: int | None = None  # so many numbers the main program's file had just after the last rise


class Follower:
    READ_S = 3.0  # a file server that is gone would hold the program for minutes
    AGAIN_S = 0.25

    def __init__(self, read):
        """read(): what the main program's file says, {"recording", "stack_ids"}, or None if there is none yet."""
        self._read = read
        self._lock = threading.Lock()
        self._seen: set[str] = set()  # recordings of the main program that are over, or under way
        self._now: _Recording | None = None
        self.newest = None
        self.known = False  # what the file said before the first rise
        self.error = ""  # why the file cannot be read, at the last try

    def read(self):
        try:
            told = stackid.in_time(self._read, self.READ_S)
        except Exception as error:
            self.error = str(error) or type(error).__name__
            raise
        self.error = ""
        return told

    def look_before(self) -> bool:
        """When listening starts: what the file says now is about an earlier recording. False: it cannot be read."""
        try:
            told = self.read()
        except Exception:
            return False
        with self._lock:
            if not self.known and (self._now is None or self._now.blind):
                if told:
                    self._seen.add(told["recording"])
                    if self._now is not None:
                        self._now.name = told["recording"]
                self.known = True
        return True

    def restart(self) -> None:
        with self._lock:
            self._now, self.known = None, False

    def rise(self, follows: bool, whole: bool = True) -> "Lookup":
        """follows: directly after the last one, so another file of the same recording."""
        with self._lock:
            if self._now is None or not follows:
                self._now = _Recording("" if whole else "listening started in the middle of this recording")
            self._now.rises += 1
            self.newest = Lookup(self, self._now, self._now.rises - 1)
        self.newest.start()
        return self.newest

    def state(self) -> dict:
        """What is known of the recording that runs, for another Follower that goes on with it: see resume."""
        with self._lock:
            r = self._now or _Recording()
            return {"name": r.name, "rises": r.rises, "blind": r.blind, "unsure": r.unsure, "seen": sorted(self._seen), "known": self.known}

    def resume(self, state: dict, next_file: bool) -> None:
        """Go on with the recording of another Follower. next_file: the rise that comes now is one more than it knew, otherwise it is its last one."""
        with self._lock:
            self._now = r = _Recording(state["blind"])
            r.name, r.unsure, r.rises = state["name"], state["unsure"], state["rises"] - (not next_file)
            self._seen, self.known = set(state["seen"]), state["known"]

    def may_have_missed(self, why: str) -> None:
        """The signal may have fallen and risen again without being seen: the count of the rises is not certain any more."""
        with self._lock:
            if self._now is not None:
                self._now.unsure = why

    def _number(self, look: "Lookup", told: dict | None) -> tuple[int | None, str]:
        """(number, or why there is none)"""
        if not told:
            return None, "the main program has not written a stack ID yet"
        name, ids = told["recording"], told["stack_ids"]
        with self._lock:
            if not self.known:  # the file may be an old one
                self._seen.add(name)
                self.known = True
                look.recording.name = look.recording.name or name
                look.recording.blind = "the file with the stack ID could not be read before the recording started"
                return None, look.recording.blind
            r, late = look.recording, look is not self.newest or time.monotonic() - look.began > SOON_S
            if name != r.name:
                if name in self._seen:
                    if r.name is not None or not r.blind:
                        return None, r.blind or "the main program has not written a new stack ID"
                elif r.name is not None or r.blind:
                    if look is not self.newest:
                        return None, r.blind or "the main program has gone on to another recording"
                    if not r.blind or r.rises > 1 and not (late and len(ids) > 1):
                        r = look.recording = self._now = _Recording()  # another recording, right after the last one
                        r.rises, look.index = 1, 0
                    r.there = None  # otherwise it is the one that was joined late: the main program could not write it sooner
                r.name = name
                self._seen.add(name)
            if look is self.newest and r.there is None:
                r.there = len(ids)
            if unknown := r.blind or look.index and r.unsure:
                new = look.before is not None and len(ids) > look.before and float(told.get("file_min") or 0) >= SHORTEST_MIN
                if late or not new:
                    prefix = name.removesuffix(str(ids[0])) if ids else ""
                    return None, unknown + (f", probably {' or '.join(f'{prefix}{n}' for n in ids[-2:])}" if ids else "")
                r.blind, r.unsure, r.rises, look.index = "", "", len(ids), len(ids) - 1  # from here on they are known
            if look.index >= len(ids):
                return None, "the main program has not written the stack ID of this file"
            look.first, look.movements = int(ids[0]), [int(n) for n in told.get("movements") or ()]
            return int(ids[look.index]), ""


class Lookup:
    """The search for the number of one recording, in a thread of its own."""

    def __init__(self, follower: Follower, recording: _Recording, index: int):
        self.follower, self.recording, self.index = follower, recording, index
        self.began = time.monotonic()
        self.before, recording.there = recording.there, None  # numbers after the rise before this one
        self.number: int | None = None
        self.first: int | None = None  # of the first file of this recording
        self.movements: list[int] = []  # of the frame galvo before each file of the main program, if it goes on scanning between them
        self.why = ""
        self.fell = threading.Event()  # to be set when the signal has fallen
        self.done = threading.Event()
        self._thread = threading.Thread(target=self._run, name="stack ID of the main program", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _run(self):
        while True:
            try:
                self.number, self.why = self.follower._number(self, self.follower.read())
            except Exception as error:
                self.why = str(error) or type(error).__name__
            if self.number is not None or self.fell.wait(self.follower.AGAIN_S):
                break
        self.done.set()
