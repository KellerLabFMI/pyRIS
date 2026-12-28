"""Switches off what belongs to the process of the window, if this process is gone without having done so: it crashed, or was ended by force.

The camera, board and scan processes notice by themselves that the program has gone (workers.py, twophoton/worker.py). PMTs, laser power control and
lasers are driven from the process of the window, and most of them stay as they are when their port closes. So a small process of its own waits for the
end of the program (auxrec/last_resort.py). Then it opens each of these devices with its driver and closes it again: every driver leaves its device
in the safe state when it is closed, the same as with the checklist of the program.

A stage is never in this list: nothing moves while nobody looks. A computer that stops, or that is without power, is not helped by this.
"""

from __future__ import annotations

import json
import os
import threading
import time

from .. import drivers
from . import alone, journal
from .auxrec.last_resort import LastResort

SWITCHED = ("imaging_laser", "power", "detector", "laser")  # kinds of devices, in the order in which they are switched off
LIGHTS = "lights"  # of the fibre photometry, all of them together
NAMES = {"imaging_laser": "imaging laser (its shutter)", "power": "laser power", "detector": "PMTs", "laser": "opto laser", LIGHTS: "lights"}


class Guard:
    """An engine names each device once it is connected, and says at its end that all of them are off."""

    def __init__(self, cfg: dict):
        self.cfg, self.kinds, self._process = cfg, [], None
        self._watcher, self._lock = LastResort(__name__, "lights, lasers and PMTs"), threading.Lock()  # each device is connected in a thread of its own

    def follow(self, process) -> None:
        """This process has the light. If it still records when the program is gone (alone.py), the devices stay on until it has ended."""
        with self._lock:
            self._process = process.pid
            if self.kinds:
                self._watch()

    def add(self, kind: str, tell=lambda text, level: None) -> None:
        """This device is connected now. Nothing to do for a simulated one."""
        if drivers.is_simulated(self.cfg, "modulation" if kind == LIGHTS else kind):
            return
        with self._lock:
            self._watcher.tell = tell
            if kind not in self.kinds:
                self.kinds.append(kind)
            try:
                self._watch()
            except Exception as error:  # the device works without it
                tell(f"If pyRIS crashes, nothing will switch this off: {error}", "ERROR")

    def _watch(self) -> None:
        what = {"cfg": self._settings(), "kinds": self.kinds, "program": os.getpid(), "process": self._process}
        self._watcher.watch(json.loads(json.dumps(what, default=_plain)))

    def _settings(self) -> dict:
        """With the devices that were found, so that no other port is tried."""
        found = self.cfg.get("_devices") or {}
        return {**self.cfg, "hardware": {**self.cfg["hardware"], **{k: found[k] for k in self.kinds if found.get(k)}}}

    def close(self) -> None:
        """All are off. If one of them did not confirm it, this is not called: then it is tried once more when the program has ended."""
        with self._lock:
            self._watcher.close()
            self.kinds = []


def _plain(value):
    return value.item() if hasattr(value, "item") else value.tolist() if hasattr(value, "tolist") else str(value)


SEEN_S = 10.0


def _wait_for_recording(what: dict) -> None:
    """Returns once nothing is recorded any more with these devices."""
    program, process, end = what.pop("program", None), what.pop("process", None), time.monotonic() + SEEN_S
    while process and time.monotonic() < end and alone.alive(process) and not alone.running(program):
        time.sleep(0.2)  # it sees within a second that the program is gone, and then ends or says that it records
    while process and any(p["light"] for p in alone.running(program).get(program, ())):
        time.sleep(0.2)


def look(what: dict) -> None:
    """Loads the drivers that set_low() will need."""
    for kind in what["kinds"]:
        name = what["cfg"]["hardware"].get(kind)
        if kind != LIGHTS and name in drivers.drivers(kind):
            drivers.load(kind, name)


def set_low(what: dict) -> None:
    """The work of the process, see last_resort.main. Every device, also after one that failed; it is asked again if one did."""
    _wait_for_recording(what)
    failed, done, told = [], [], what.setdefault("told", [])
    for kind in sorted(what["kinds"], key=lambda k: SWITCHED.index(k) if k in SWITCHED else len(SWITCHED)):
        try:
            if kind == LIGHTS:
                from .photometry.lights import Lights
                lights = Lights(what["cfg"])
                lights.open()
                lights.close()
            else:
                drivers.connect(what["cfg"], kind)[0].close()
            done.append(kind)
        except Exception as error:
            failed.append(f"{kind}: {error}")
    journal.note_after([f"Switched off after the end of the program: {', '.join(NAMES[k] for k in done)}"] * bool(done)
          + [f"NOT switched off after the end of the program: {f}. Look at the device" for f in failed if f not in told])
    told += failed  # it is tried again for a while, but told once
    what["kinds"] = [k for k in what["kinds"] if any(f.startswith(f"{k}:") for f in failed)]
    if failed:
        raise RuntimeError("; ".join(failed))
