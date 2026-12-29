"""A second movie that is made of a recorded one, in a thread: a miniscope recording without movement (miniscope/corrected.py), the channels of a widefield recording as they lie on
each other (aligned.py). The recorded files are only read, and nothing that exists is written over.

It gives way to everything: it stands still while anything is recorded on this computer.
"""

from __future__ import annotations

import threading
from pathlib import Path

from .files import check_disk
from .savefile import replace

RESERVE_GB = 20.0  # that stay free on the disk: it is the one that recordings go to


class Copying:
    """waits(): True while it has to stand still. Of who makes one: total (frames), path (the movie that is there last), files(), bytes(), write()."""

    path: Path
    total = 0
    reserve_gb = RESERVE_GB

    def __init__(self, waits=lambda: False):
        self.waits = waits
        self.done = 0  # frames
        self.error, self.finished = "", False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="copy of a recording", daemon=True)

    def files(self) -> list[Path]:
        """All that it makes; the movies come last."""
        raise NotImplementedError

    def bytes(self) -> int:
        raise NotImplementedError

    def write(self, new: dict[Path, Path]) -> bool:
        """{file: under which name it is written first}. False: it was stopped."""
        raise NotImplementedError

    def start(self):
        self._thread.start()
        return self

    def running(self) -> bool:
        return self._thread.is_alive()

    def stop(self, wait_s: float = 5.0) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(wait_s)

    def go_on(self) -> bool:
        while not self._stop.is_set() and self.waits():
            self._stop.wait(0.2)
        return not self._stop.is_set()

    # ---- in the thread
    def _run(self) -> None:
        begun = []
        try:
            if self.path.exists():
                raise FileExistsError(f"{self.path.name} is there already.")
            if problem := check_disk(self.path.parent, self.bytes(), self.reserve_gb):
                raise OSError(problem.replace("the recording needs", "the copy needs"))
            new = {final: final.with_name(final.name + ".tmp") for final in self.files()}
            for file in new.values():
                file.parent.mkdir(parents=True, exist_ok=True)
                file.unlink(missing_ok=True)  # of a program that was ended
            begun = list(new.values())
            if self.write(new):
                for final, file in new.items():
                    replace(file, final)
                self.finished = True
        except Exception as error:
            self.error = str(error) or type(error).__name__
        finally:
            for file in begun:
                try:
                    file.unlink(missing_ok=True)
                except OSError:
                    pass  # it is written over the next time
