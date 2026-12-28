"""The engine of the fibre photometry with a point detector. No Qt in here.

It is the auxiliary recorder (../auxrec/engine.py), which records the detector, a copy of every light signal and whatever else is a
channel, plus the lights:

    lights.py        switches them in turn on the clock of the board, and sets the power of the lasers. It is in the process that records
                     (../auxrec/core.py): if this program ends without a word, a recording goes on with its lights
    demultiplex.py   gives one trace for each light, from the recorded copies

The recorder's files stay as they are. When one is complete, the traces are written beside it as <name>_photometry.csv, and the settings
of the lights go into the .ach file.

The lights are on from Lights on until Lights off, also between recordings: a start with each recording would come too late for the
seconds before the trigger. They go off with the listening, with an error, and when the program closes.

Script use:
    eng = PhotometryEngine(load_config("rigs/rig1-wf-optostim/photometry/rig.yaml")); eng.wait_ready()
    eng.listen(); eng.lights_on(); ...; eng.lights_off(); eng.stop(); eng.shutdown()
"""

from __future__ import annotations

from collections import deque
from pathlib import Path

import numpy as np

from ..auxrec.board import Board, FarLights
from ..auxrec.engine import SHOWN_S, AuxRecEngine
from ..guard import LIGHTS, Guard
from ..journal import commands
from ..shutdown import NotUsed
from .demultiplex import Demultiplexer
from .lights import Lights
from .settings import check, lags, places, settle_samples
from .tracefile import write_traces


@commands(but=("traces", "clipped"))
class PhotometryEngine(AuxRecEngine):
    DARK_S = 2.0  # so long without a pulse of a light that should be on
    CLIPPED = 0.98  # of the input range
    NO_FAULT = (*AuxRecEngine.NO_FAULT, "lights were off", "lights were switched")  # when the program is closed
    check = staticmethod(check)

    def __init__(self, cfg: dict, host=None):
        self.lights, self._guard = None, Guard(cfg)
        self._demux: Demultiplexer | None = None
        self._seen: list[deque] = [deque() for _ in cfg["lights"]]  # (sample, volts) of each light
        self._last: list[int] = []  # newest pulse of each light
        self._lit: dict = {}  # what the lights are set to, empty: off
        self._switched = 0  # how often
        self._went_dark = False  # with a board that stopped by itself
        self._clipped_at = -np.inf
        super().__init__(cfg, host)

    def _board(self) -> Board:
        """The lights are where the board is read."""
        here = Lights(self.cfg)
        board = super()._board(here)
        self.lights = FarLights(self.cfg, board) if board.in_process else here
        board.on_process = self._guard.follow  # they stay on while it records alone
        return board

    # ------------------------------------------------------------------ devices
    def _open(self):
        if not self.lights.ready:
            try:
                self._msg(f"{self.lights.open()} is connected, all lights are off.")
                self._guard.add(LIGHTS, self._msg)
            except Exception as error:
                self._msg(f"The lights cannot be used: {error}", "ERROR")
        if self.device is None:
            super()._open()
        else:
            self.starting = False

    def _incomplete(self) -> bool:
        return super()._incomplete() or not self.lights.ready

    def _startup_steps(self) -> list:
        return [*super()._startup_steps(), ("Lights", self._start_lights)]

    def _start_lights(self, item) -> str:
        self._await(lambda: not self.starting, self.READY_S, "The board of the lights does not answer.")
        if not self.lights.ready:
            raise RuntimeError(f"Not connected: {self.lights.error}")
        self.lights.off()
        return f"{self.lights.label}: connected, all lights are off"

    def _shutdown_steps(self) -> list:
        return [("Lights", self._end_lights), *super()._shutdown_steps()]

    def _end_lights(self, item) -> str:
        self._opener.join(timeout=20)
        if self._opener.is_alive():
            raise RuntimeError("The board of the lights does not answer. Switch the lights off by hand.")
        if not self.lights.ready and not self.lights.is_on:
            raise NotUsed("Not connected")
        self._lit = {}
        self.lights.close()
        self._guard.close()
        return "All off"

    # ------------------------------------------------------------------ commands
    def lights_on(self) -> None:
        """ValueError or RuntimeError with the reason if that is not possible."""
        if not self.listening or self._halt.is_set() or self._ending:
            raise RuntimeError("Listen first: the lights go off with the listening.")
        if self.lights.is_on:
            return
        now = self._at
        self._last = [now] * len(self._seen)
        said = self.lights.on()
        with self._lock:  # switching on can take longer than the lights may be without a pulse
            self._last = [max(last, self._at) for last in self._last]
        self._lit = said
        self._switched += 1
        if self._halt.is_set():  # it ended meanwhile
            self.lights_off()
            raise RuntimeError("Listening has ended, so the lights are off again.")
        p = self.cfg["photometry"]
        self._msg(f"Lights on, in turn: {', '.join(e['name'] for e in self.lights.entries())}; {float(p['on_ms']):g} ms each, "
                  f"{float(p['gap_ms']):g} ms dark after each.")
        if self.lights.late:
            self._msg(f"{' and '.join(self.lights.late)}: the light can come some seconds late, because the laser waits after it is switched on. Record once its trace is there.")

    def lights_off(self) -> None:
        was = self.lights.is_on or bool(self._lit)
        if was:
            self._switched += 1
        self._lit = {}
        self.lights.off()
        if was:
            self._msg("Lights off.")

    def stop(self) -> None:
        """Stop listening, with the lights off. A running recording ends here and is kept."""
        super().stop()
        self._dark("")

    def use_channels(self, channels: list, trigger: dict) -> None:
        """The lights go off with the listening, and stay off: they go on only when someone says so."""
        lit = bool(self._lit)
        super().use_channels(channels, trigger)
        if lit and not self.lights.is_on:
            self._msg("The lights went off with the change of the channels. Switch them on again.", "WARN")

    def make_safe(self) -> None:
        """All lights off."""
        self._dark("")

    def _dark(self, why: str) -> None:
        """Off, whatever happens; what went wrong is told."""
        if why:
            self._msg(f"The lights are switched off: {why}", "ERROR")
        if self.lights.is_on or self._lit:
            try:
                self.lights_off()
            except Exception as error:
                self._msg(str(error), "ERROR")

    # ------------------------------------------------------------------ live traces
    def _listen(self) -> None:
        if not self.listening and not self._recording and self.device is not None:
            rate = self.rate
            check(self.cfg, self.simulated)
            detector, copies = places(self.cfg)
            self._demux = Demultiplexer(detector, copies, float(self.cfg["photometry"]["threshold_v"]), settle_samples(self.cfg, rate),
                                        lags(self.cfg, rate))
            self._seen = [deque() for _ in copies]
            self._last = [0] * len(copies)
            self._clipped_at = -np.inf
        super()._listen()

    def _read_loop(self, halt):
        try:
            super()._read_loop(halt)
        finally:
            self._went_dark = bool(self._lit) and not self._over.is_set()  # the process that reads has switched them off already
            self._dark("")

    def _reopen(self) -> None:
        if self.board.gone:  # its lights were there as well
            try:
                self.lights.open()
            except Exception as error:  # the recorder works without them
                self._msg(f"The lights cannot be used: {error}", "ERROR")
        super()._reopen()

    def _told_again(self) -> None:
        """The lights stay off: they go on only when someone says so."""
        super()._told_again()
        if self._went_dark:
            self._msg("The lights went off when the board stopped. Switch them on again.", "ERROR")

    def _show(self, block):
        try:
            self._sort(block)
        finally:  # without new pulses it switches the lights off
            if self._lit:
                self._watch()

    def _sort(self, block) -> None:
        super()._show(block)
        limit = self.CLIPPED * float(self.cfg["analog_in"]["range_v"])
        if np.abs(block[:, self._demux.detector]).max(initial=0) >= limit:
            self._clipped_at = self._at
        new = self._demux.feed(block)
        with self._lock:
            for light, at, volts in zip(new.light.tolist(), new.at.tolist(), new.volts.tolist()):
                self._seen[light].append((at, volts))
                self._last[light] = max(self._last[light], int(at))
            for seen in self._seen:
                while seen and seen[0][0] < self._at - SHOWN_S * self.rate:
                    seen.popleft()

    def _watch(self) -> None:
        """Are they really in turn? The copies say so."""
        try:
            self.lights.check()
        except Exception as error:
            self._dark(f"{error}.")
            return
        for light, last in zip(self.lights.entries(), self._last):
            if self._at - last > self.DARK_S * self.rate:
                self._dark(f"no pulses of {light['name']} arrive on the channel {light['channel']}. Check its output and the input of its copy.")
                return

    def traces(self, seconds: float) -> list[tuple[np.ndarray, np.ndarray]]:
        """For each light (time in s, 0 is now; volts without the dark value): a copy for the display."""
        with self._lock:
            now, parts = self._at, [np.array(seen, dtype=float).reshape(-1, 2) for seen in self._seen]
        out = []
        for part in parts:
            t = (part[:, 0] - now) / self.rate
            new = t >= -seconds
            out.append((t[new], part[new, 1]))
        return out

    def clipped(self) -> bool:
        """The detector was at the end of the input range within the last second."""
        return self._at - self._clipped_at < self.rate

    # ------------------------------------------------------------------ files
    def _begin(self, part, rate, told):
        now = self._switched, dict(self._lit), dict(self.cfg["photometry"])
        super()._begin(part, rate, told)
        f = self._files[part]
        f.switched, f.lit, f.photometry = now

    def _end(self, part):
        f = self._files[part]
        f.switched_later = self._switched != getattr(f, "switched", None)
        super()._end(part)

    def _describe(self, f, folder: Path) -> dict:
        return write_traces(folder / f.base, f)
