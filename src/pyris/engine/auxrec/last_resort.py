"""Sets the stimulation lines low when the program is gone without having done so: it crashed, or was ended by force.

An output of an NI board keeps its last level when the program that drives it ends. A current through an animal would stay on. So a small process of its own
waits for the end of the program, which it sees as the end of its input. It does nothing while the program lives, and it cannot help if the computer
itself stops.

    python -m pyris.engine.auxrec.last_resort pyris.drivers.pulse_out.ni
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import time

DONE = "done"
TRY_S = 30.0  # the board can be taken for a moment by what is left of the program


class LastResort:
    """driver: a module with set_low(lines), lines: (digital, analog)."""

    def __init__(self, driver: str):
        self.driver, self._process = driver, None

    def watch(self, lines) -> None:
        """From now on these are set low if the program ends. Raises OSError if that is not possible."""
        said = json.dumps(lines)
        for again in (False, True):
            if self._process is None or self._process.poll() is not None:
                self._process = subprocess.Popen([sys.executable, "-m", __name__, self.driver], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                                 text=True, start_new_session=True,  # Ctrl+C is for the program
                                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
            try:
                self._say(said)
                return
            except OSError:
                if again:
                    raise

    def _say(self, line: str) -> None:
        self._process.stdin.write(line + "\n")
        self._process.stdin.flush()

    def close(self) -> None:
        """The program has set its lines low itself."""
        process, self._process = self._process, None
        if process is not None:
            try:
                process.stdin.write(DONE + "\n")
                process.stdin.close()
            except OSError:
                pass  # it is gone already


def main(driver: str) -> None:
    lines = None
    for line in sys.stdin:
        if line.strip() == DONE:
            return
        lines = json.loads(line)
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
