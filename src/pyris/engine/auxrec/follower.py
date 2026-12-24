"""Follower mode: which stack ID does a recording belong to?

The leader is the computer that starts the recordings. It writes its file with the numbers (stackid.write_current) before
the shutter signal rises: the number of the first file before the first rise, each next one before its rise, sometimes a
minute early. So the n-th rise of a recording belongs to its n-th number.

A number is only used if that is certain. The file still names the last recording when the leader could not write it, so a
recording that was seen before gives no number: the data then keep their temporary name, and the user is told. Looking
ends when the signal falls, because after that the file may already be about the next recording.
"""

from __future__ import annotations

import threading

from .. import stackid


class _Recording:
    """Of the leader, as seen from here."""

    def __init__(self, blind: str = ""):
        self.name = None  # as in the leader's file, once it was read
        self.rises = 0
        self.blind = blind  # why it is not known which of its numbers is next
        self.unsure = ""  # why a rise may have been missed: then only its first number is certain


class Follower:
    READ_S = 3.0  # a file server that is gone would hold the program for minutes
    AGAIN_S = 0.25

    def __init__(self, read):
        """read(): what the leader's file says, {"recording", "stack_ids"}, or None if there is none yet."""
        self._read = read
        self._lock = threading.Lock()
        self._seen: set[str] = set()  # recordings of the leader that are over, or under way
        self._now: _Recording | None = None
        self._newest = None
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
            self._newest = Lookup(self, self._now, self._now.rises - 1)
        self._newest.start()
        return self._newest

    def may_have_missed(self, why: str) -> None:
        """The signal may have fallen and risen again without being seen: the count of the rises is not certain any more."""
        with self._lock:
            if self._now is not None:
                self._now.unsure = why

    def _number(self, look: "Lookup", told: dict | None) -> tuple[int | None, str]:
        """(number, or why there is none)"""
        if not told:
            return None, "the leader has not written a stack ID yet"
        name, ids = told["recording"], told["stack_ids"]
        with self._lock:
            if not self.known:  # the file may be an old one
                self._seen.add(name)
                self.known = True
                look.recording.name = look.recording.name or name
                look.recording.blind = "the file with the stack ID could not be read before the recording started"
                return None, look.recording.blind
            if name != look.recording.name:
                if name in self._seen:
                    return None, look.recording.blind or "the leader has not written a new stack ID"
                if look.recording.name is not None or look.recording.blind:
                    if look is not self._newest:
                        return None, "the leader has gone on to another recording"
                    look.recording, look.index = _Recording(), 0  # another recording, right after the last one
                    look.recording.rises = 1
                    self._now = look.recording
                look.recording.name = name
                self._seen.add(name)
            if look.recording.blind:
                return None, look.recording.blind
            if look.recording.unsure and look.index:
                return None, look.recording.unsure
            if look.index >= len(ids):
                return None, "the leader has not written the stack ID of this file"
            return int(ids[look.index]), ""


class Lookup:
    """The search for the number of one recording, in a thread of its own."""

    def __init__(self, follower: Follower, recording: _Recording, index: int):
        self.follower, self.recording, self.index = follower, recording, index
        self.number: int | None = None
        self.why = ""
        self.fell = threading.Event()  # to be set when the signal has fallen
        self.done = threading.Event()
        self._thread = threading.Thread(target=self._run, name="stack ID of the leader", daemon=True)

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
