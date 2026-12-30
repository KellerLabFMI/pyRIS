"""Sets the stimulation lines low when the program is gone without having done so: it crashed, or was ended by force.

An output of an NI board keeps its last level when the program that drives it ends. A current through an animal would stay on. So a small process of its own
waits for the end of the program, which it sees as the end of its input. It does nothing while the program lives, and it cannot help if the computer
itself stops.

    python -m pyris.engine.auxrec.last_resort pyris.drivers.pulse_out.ni

A safeguard that is not there must not go unnoticed. So the process answers when it has loaded what it will need. If it does not, or if it ends while the
program lives, it is started once more, and if that does not help it is told as an error.
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import threading
import time

from .. import own_process

DONE, READY = "done", "ready"
TRY_S = 30.0  # the board can be taken for a moment by what is left of the program
ANSWER_S = 60.0  # a computer that is busy takes long to start a program
KNOWN_S = 3.0  # the same if it is waited for, because it has failed before

class LastResort:
    """driver: a module with set_low(lines), lines: (digital, analog). It can have look(lines), which loads what set_low() needs and raises if that is missing."""

    def __init__(self, driver: str, what: str = "the lines of the stimulation", tell=lambda text, level: None):
        """what: that would stay on. tell(text, level) is called in any thread."""
        self.driver, self.what, self.tell, self._process = driver, what, tell, None
        self._lock, self._said, self._ready, self._again, self.failed = threading.RLock(), "", threading.Event(), True, ""

    def watch(self, lines) -> None:
        """From now on these are set low if the program ends. It does not wait for the answer of the process, unless that has failed before.
        Raises OSError if it is not possible."""
        with self._lock:
            self._said, self._again = json.dumps(lines), True
            for again in (False, True):
                if self._process is None or self._process.poll() is not None:
                    self._start()
                try:
                    self._say(self._said)
                    break
                except OSError:
                    if again:
                        raise
            waits = bool(self.failed)
        if waits and not self._ready.wait(KNOWN_S):
            raise OSError(self.failed)
        self.failed = ""

    def _start(self) -> None:
        self._ready = threading.Event()
        self._process = subprocess.Popen(own_process.command(__name__, self.driver), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         encoding="utf-8", errors="replace", start_new_session=True,  # Ctrl+C is for the program
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        threading.Thread(target=self._listen, args=(self._process, self._ready), name="last resort", daemon=True).start()

    def _say(self, line: str) -> None:
        self._process.stdin.write(line + "\n")
        self._process.stdin.flush()

    def _listen(self, process, ready) -> None:
        """Until the process ends. One that says nothing at all is as good as none."""
        late = threading.Timer(ANSWER_S, lambda: None if ready.is_set() else self._gone(process, f"no answer for {ANSWER_S:g} s"))
        late.daemon = True
        late.start()
        why = ""
        for line in process.stdout:
            if line.strip() == READY:
                ready.set()
            elif why := line.strip() or why:  # it runs, but could not do its work
                self._warn(why)
        late.cancel()
        self._gone(process, why or f"it ended with the code {process.wait()}")

    def _gone(self, process, why: str) -> None:
        with self._lock:
            if process is not self._process:
                return  # the program has closed it, or it has a successor
            process.kill()
            process.wait()
            self._process = None
            if self._again:
                self._again = False
                try:
                    self._start()
                    self._say(self._said)
                    return
                except OSError as error:
                    why = str(error)
                    self._process = None
        self._warn(why)

    def _warn(self, why: str) -> None:
        self.failed = text = f"If pyRIS crashes, nothing will switch off {self.what}: the process that watches over it does not work ({why})."
        self.tell(text, "ERROR")

    def close(self) -> None:
        """The program has set its lines low itself."""
        with self._lock:
            process, self._process, self.failed = self._process, None, ""
        if process is not None:
            try:
                process.stdin.write(DONE + "\n")
                process.stdin.close()
            except OSError:
                pass  # it is gone already


def _answer(text: str) -> None:
    try:
        print(" ".join(text.split()), flush=True)
    except OSError:
        pass  # the program is gone, and its lines are what counts


def main(driver: str) -> None:
    lines = None
    for line in sys.stdin:
        if line.strip() == DONE:
            return
        lines = json.loads(line)
        try:
            getattr(importlib.import_module(driver), "look", lambda _: None)(lines)
            _answer(READY)
        except Exception as error:  # it goes on: what is missing now may be there when it is needed
            _answer(f"{type(error).__name__}: {error}")
    if not lines or not any(lines):
        return
    ends = None
    while True:
        try:
            importlib.import_module(driver).set_low(lines)
            return
        except Exception:
            ends = ends or time.monotonic() + TRY_S
            if time.monotonic() > ends:
                raise
            time.sleep(0.2)


if __name__ == "__main__":
    main(sys.argv[1])
