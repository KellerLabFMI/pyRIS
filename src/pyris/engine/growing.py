"""Raw data on a disk that is full for a moment, or on a file server that is gone for a while.

A write that failed is not the end of a recording: the file stays as it was before it, and the same data are written again once that is possible
(Insist). Meanwhile what comes in waits in memory; how much may wait there is a matter of who gives the data.
"""

from __future__ import annotations

import io
import os
import threading
import time
from collections import deque
from pathlib import Path

AGAIN_S = 0.5  # a write that failed is tried again after this
GIVE_UP_S = 60.0  # when nothing more comes in, a disk that takes nothing for so long is given up


class GrowingFile:
    """A file that only gets longer. An append that failed counts as not done: the next one begins at the same place, also when the file had to be
    opened again for it."""

    def __init__(self, path, new: bool = True):
        """new: never over an older file."""
        self.path, self.size = Path(path), 0
        self._file = open(self.path, "xb" if new else "wb", buffering=0)

    def append(self, *pieces) -> None:
        """All of them, or none."""
        at = self.size
        for data in pieces:
            data = memoryview(data).cast("B")
            self._put(at, data)
            at += len(data)
        self.size = at

    def write_at(self, pieces, size: int) -> None:
        """pieces: [(place, data)], after which the file has this size. What belongs to the present end goes first, then what is changed before it
        (a page of a TIFF, and then the link to it). If one fails, all are given again."""
        for at, data in sorted(pieces, key=lambda piece: piece[0] < self.size):
            self._put(at, memoryview(data).cast("B"))
        self.size = size

    def _put(self, at: int, data) -> None:
        try:
            if self._file is None:
                self._file = open(self.path, "r+b", buffering=0)
            self._file.seek(at)
            done = 0
            while done < len(data):
                if not (n := self._file.write(data[done:])):
                    raise OSError(f"{self.path.name}: the disk takes no more")
                done += n
        except OSError:
            self._drop()  # after a server was gone the handle is of no use any more
            raise

    def _drop(self) -> None:
        file, self._file = self._file, None
        if file is not None:
            try:
                file.close()
            except OSError:
                pass

    def close(self, sync: bool = True) -> None:
        """sync: wait until it is on the disk."""
        if self._file is None:
            self._file = open(self.path, "r+b", buffering=0)
        try:
            if self._file.seek(0, os.SEEK_END) != self.size:
                self._file.truncate(self.size)  # what an append that failed has left
            if sync:
                os.fsync(self._file.fileno())
        finally:
            self._drop()


class LinesBeside:
    """A text file beside a recording, in a folder that can be on another server than the raw data. write() never waits: a thread of its own writes, and
    what cannot be written now waits for it. What is still not written at the end goes into the file `spare`, if there is one."""

    WAIT_S = 5.0  # at the end, for a folder that does not answer

    def __init__(self, path, head: str = "", spare=None):
        self.path, self.head, self.spare = Path(path), head, spare and Path(spare)
        self._waits: deque = deque([head] if head else [])  # taken out only by the thread, once it is in the file
        self._wake, self._ended, self._over, self.error = threading.Event(), False, threading.Event(), ""
        self._wake.set()
        threading.Thread(target=self._run, name=f"write {self.path.name}", daemon=True).start()

    def write(self, text: str) -> None:
        self._waits.append(text)
        self._wake.set()

    def _run(self) -> None:
        file = None
        while True:
            self._wake.wait()
            self._wake.clear()
            ended = self._ended
            try:
                if file is None:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    file = GrowingFile(self.path)
                if n := len(self._waits):
                    file.append("".join(self._waits[k] for k in range(n)).encode())
                    for _ in range(n):
                        self._waits.popleft()
                self.error = ""
                if ended:
                    file.close()
            except OSError as error:
                self.error = str(error) or type(error).__name__
                if not ended:
                    time.sleep(AGAIN_S)
                    self._wake.set()
            if ended:
                self._over.set()
                return

    def close(self) -> str:
        """What is wrong with it, or an empty text."""
        self._ended = True
        self._wake.set()
        error = self.error if self._over.wait(self.WAIT_S) else "the folder does not answer"
        if not error:
            return ""
        if self.spare is None:
            return f"{self.path.name} is not complete: {error}"
        rest = "".join(list(self._waits))
        self.spare.write_text(rest if rest.startswith(self.head) else self.head + rest, encoding="utf-8", newline="\n")
        return f"{self.path.name} could not be written ({error}), the rest of it is beside the raw data"


class Pieces(io.RawIOBase):
    """The file as a library sees it that makes the format (tifffile, FFmpeg). It keeps what is written, and where, until a GrowingFile has taken it."""

    def __init__(self):
        self.waiting, self.size, self._at = [], 0, 0

    def writable(self):
        return True

    def seekable(self):
        return True

    def seek(self, offset, whence=io.SEEK_SET):
        self._at = offset + {io.SEEK_SET: 0, io.SEEK_CUR: self._at, io.SEEK_END: self.size}[whence]
        return self._at

    def tell(self):
        return self._at

    def write(self, data):
        data = bytes(data)  # the library uses its memory again; bytes are not copied
        self.waiting.append((self._at, data))
        self._at += len(data)
        self.size = max(self.size, self._at)
        return len(data)

    def put_into(self, file: GrowingFile) -> None:
        """If the disk does not take it all, this can be called again."""
        file.write_at(self.waiting, self.size)
        self.waiting.clear()


class Insist:
    """For a thread that writes: does it until it works, as long as data come in, and for GIVE_UP_S after that."""

    def __init__(self, say, ended, what: str = "The images", waits: str = "They wait in memory", give_up_s: float | None = None):
        """say(text): once when it fails, once when it works again. ended(): nothing more comes in."""
        self.say, self.ended, self.what, self.waits = say, ended, what, waits
        self.give_up_s = give_up_s  # None: GIVE_UP_S
        self.trouble = ""  # why nothing can be written now
        self._since = None  # nothing more comes in, and since then nothing could be written

    def __call__(self, do, where=""):
        """Only an OSError is tried again, and what found no memory. A file that is there already stays an error, and is never written over."""
        while True:
            try:
                done = do()
            except FileExistsError:
                raise
            except (OSError, MemoryError) as error:
                if self.ended():
                    self._since = self._since or time.monotonic()
                    if time.monotonic() - self._since > (GIVE_UP_S if self.give_up_s is None else self.give_up_s):  # what is still to be written does not wait once more
                        raise
                if not self.trouble:
                    self.say(f"{self.what} cannot be written now: {str(error) or 'there is not enough memory'}. {self.waits} until {where or 'the disk'} can be written again.")
                self.trouble = str(error) or type(error).__name__
                time.sleep(AGAIN_S)
            except Exception:  # given up from outside: what comes next is a new case
                self.trouble, self._since = "", None
                raise
            else:
                if self.trouble:
                    self.trouble, self._since = "", None
                    self.say(f"{self.what} are being written again, nothing was lost.")
                return done


class NewText:
    """A text file, for Insist: never written over an older file, but again over its own half."""

    def __init__(self, path, text: str, **how):
        """how: as for open()."""
        self.path, self.text, self.how, self._mine = path, text, how, False

    def __call__(self) -> None:
        with open(self.path, "w" if self._mine else "x", **self.how) as f:
            self._mine = True
            f.write(self.text)
