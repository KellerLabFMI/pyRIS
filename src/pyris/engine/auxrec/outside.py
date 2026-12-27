"""Another program, such as Bonsai, and a behaviour board beside the auxiliary recorder: triggers/outside.py says what they are.

    other program, board -> [threads of their drivers] -> Inlet -> traces for triggers
                                                       -> SideFile -> <recording>_bonsai.csv, <recording>_harp.csv or _inputs.csv
    recorder -> [thread of its own, here] -> other program

The reader of the board only notes where it is (feed). It never waits for anything here, and whatever fails, the recording goes on.
"""

from __future__ import annotations

import re
import threading
import time
from collections import deque

from ... import drivers
from ..licks import mcu
from ..triggers import osc
from ..triggers.live import hub
from ..triggers.outside import Came, Inlet
from .sidefile import SideFile

EVERY_S = 0.005
NAME_EVERY_S = 0.05
RECORDER = "Recorder"  # the traces of the auxiliary recorder itself, in the addresses
ALL = "all"


def names(text) -> list[str]:
    return [n for n in map(str.strip, re.split(r"[;\n]", str(text))) if n]


def there(cfg: dict, kind: str) -> bool:
    return cfg["hardware"].get(kind, drivers.NONE) != drivers.NONE


def address(name: str) -> str:
    """Imaging: ROI 1 GCaMP -> /pyris/value/Imaging/ROI_1_GCaMP"""
    source, colon, own = name.partition(": ")
    return "/pyris/value/" + "/".join(map(osc.part, (source, own) if colon else (RECORDER, name)))


class Outside:
    def __init__(self, engine):
        self.e, self.cfg = engine, engine.cfg
        self.exchange = self.board = None
        self.files: dict[str, SideFile] = {}
        self._inlets: dict[str, Inlet] = {}
        self._seen: tuple | None = None  # (samples since the start of listening, when, rate)
        self._last = None  # the newest sample of all traces, and when it came
        self._since: int | None = None
        self._rows: deque = deque()  # for the file of the other program: (sample, cells)
        self._trouble = ""
        self._told: deque = deque(maxlen=50)  # files whose names the other program knows
        self._over, self._thread = threading.Event(), None
        self._opening = threading.Lock()
        self._sent: dict[str, float] = {}  # name -> count or time of the last value that was sent
        self._next = 0.0
        self.unknown: list[str] = []  # traces for the other program that are not there

    # ------------------------------------------------------------------ open and close
    def open(self) -> None:
        """In a thread of its own. Without them everything else works. Once more: what was not opened is tried again."""
        with self._opening:
            if not self._over.is_set():
                self._open()

    def _open(self) -> None:
        board = SideFile("_inputs.csv", ("board_s", "input", "value")) if mcu.chosen(self.cfg, "behaviour_board") else SideFile("_harp.csv", ("harp_s", "input", "value"))
        for kind, attribute, file, words in (("exchange", "exchange", SideFile("_bonsai.csv", ("way", "address", "values")), "The other program"),
                                             ("behaviour_board", "board", board, "The behaviour board")):
            if not there(self.cfg, kind) or getattr(self, attribute) is not None:
                continue
            try:
                device, label, _ = drivers.connect(self.cfg, kind, said=self.e._msg, came=lambda *all, kind=kind: self._came(kind, *all))
            except Exception as error:
                self.e._msg(f"{words} cannot be used: {error}", "ERROR")
                continue
            if self._seen is not None:
                file.listen(self._seen[2])
            inlet = Inlet(device.title.removeprefix("Simulated "), kind, hub, self.e._msg)
            inlet.there(False)
            if kind == "exchange":
                for n in names(self.cfg["bonsai"]["values"]):
                    inlet.expect(n, "Value from Bonsai")
                for n in names(self.cfg["bonsai"]["events"]):
                    inlet.expect(n, "Event from Bonsai: a pulse of 5 for 20 ms", event=True)
            else:
                for s in device.signals():
                    inlet.expect(s.name, s.what, s.unit)
            self.files[kind], self._inlets[kind] = file, inlet
            setattr(self, attribute, device)
            device.start()
            if kind == "behaviour_board":
                self._recording()
            self.e._msg(f"{label}.")
        if self._thread is None and self._inlets:
            self._thread = threading.Thread(target=self._run, name="outside", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._over.set()
        with self._opening:
            self._close()

    def _close(self) -> None:
        if self._thread is not None:
            self._thread.join(timeout=2)
        for device in (self.exchange, self.board):
            if device is not None:
                try:
                    device.close()
                except Exception as error:
                    self.e._msg(f"{device.title}: {error}", "WARN")
        for inlet in self._inlets.values():
            inlet.close()
        self.exchange = self.board = None

    def state(self, kind: str) -> tuple[str, str]:
        """(status kind, words) for the settings."""
        device = self.exchange if kind == "exchange" else self.board
        if device is None:
            return "idle", "Not opened"
        status, words = device.state()
        if kind == "exchange" and self.unknown and self.e.listening:
            return "warning", f"{words}. There is no trace {', '.join(self.unknown)}"
        return status, words

    # ------------------------------------------------------------------ the reader of the board
    @property
    def looks(self) -> bool:
        """Something is connected, so the samples should come quickly: their times are then known better."""
        return any(d is not None and d.connected for d in (self.exchange, self.board))

    def listen(self, rate: float) -> None:
        self._since, self._last, self._seen = None, None, (0, time.perf_counter(), rate)
        for f in self.files.values():
            f.listen(rate)

    def feed(self, block, rate: float, since: int | None) -> None:
        """Returns at once, and never raises. since: the sample at which the recording began, None: none runs."""
        now = time.perf_counter()
        self._seen = self._seen[0] + len(block), now, rate
        if not len(block):
            return
        self._last = block[-1], now
        if since != self._since:
            before, self._since = self._since, since
            self._recording()
            if before is not None:
                self._tell("/pyris/recording/stop", (self._seen[0] - before) / rate)
            if since is not None:
                self._tell("/pyris/recording/start", (self._seen[0] - since) / rate)

    def ended(self) -> None:
        """Listening has stopped, and a recording with it."""
        since, self._since, self._last = self._since, None, None
        self._recording()
        if since is not None:
            self._tell("/pyris/recording/stop", (self._seen[0] - since) / self._seen[2])

    def _recording(self) -> None:
        if (board := self.board) is not None:
            board.recording(self._since is not None)

    def _tell(self, address: str, *values) -> None:
        """Also in the reader of the board: the row for the file is written by the thread here."""
        exchange = self.exchange
        if exchange is None:
            return
        try:
            exchange.tell(address, *values)
        except Exception as error:
            self._trouble = f"{type(error).__name__}: {error}"
        self._rows.append((self._sample(time.perf_counter()), ("to", address, osc.words(values))))

    def given(self, name: str, seconds: float) -> None:
        """pyRIS gave this trigger, so many s after the start of the recording. Returns at once."""
        self._tell(f"/pyris/trigger/{osc.part(name)}", float(seconds))

    def _sample(self, at: float) -> float:
        """The sample of the recorder at this time (perf_counter)."""
        n, seen_at, rate = self._seen
        return n + (at - seen_at) * rate

    # ------------------------------------------------------------------ files, in the threads that write and complete the recordings
    def begin(self, part, path, rate: float) -> None:
        """Never raises: the samples of the recorder come first."""
        for f in list(self.files.values()):
            try:
                f.begin(part, path, rate)
            except Exception as error:
                self.e._msg(f"{path.name}{f.ending} is not written: {type(error).__name__}: {error}", "ERROR")

    def end(self, part) -> None:
        for f in list(self.files.values()):
            f.end(part)

    def complete(self, part, path) -> list[str]:
        out = []
        for f in list(self.files.values()):
            try:
                out += f.complete(part, path)
            except OSError as error:
                out.append(f"{path.name}{f.ending}: {error}")
        return out

    # ------------------------------------------------------------------ in the threads of the drivers
    def _came(self, kind: str, what: Came) -> None:
        if (inlet := self._inlets.get(kind)) is None:
            return  # it is just being opened
        inlet.there(True)
        known = what.true_at if kind == "behaviour_board" else None
        if what.kind == "value":
            inlet.value(what.name, what.value, known, "Value from Bonsai")
        elif what.kind == "event":
            inlet.event(what.name, known, "Event from Bonsai: a pulse of 5 for 20 ms")
        if self.e.listening and self._seen is not None:
            row = self._sample(what.true_at), what.cells
            if kind == "exchange":
                self._rows.append(row)
            else:
                self.files[kind].lay(*row)

    # ------------------------------------------------------------------ in a thread of its own
    def _run(self) -> None:
        named = 0.0
        failed = ""
        while not self._over.wait(EVERY_S):
            try:
                for kind, device in (("exchange", self.exchange), ("behaviour_board", self.board)):
                    if device is not None:
                        connected = device.connected
                        self._inlets[kind].there(connected)
                        if kind == "behaviour_board" and not connected:
                            self.files[kind].gap()
                        self._inlets[kind].tick()
                rows = [self._rows.popleft() for _ in range(len(self._rows))]
                for row in sorted(rows, key=lambda r: r[0]):
                    self.files["exchange"].lay(*row)
                if self._trouble:
                    raise RuntimeError(self._trouble)
                now = time.perf_counter()
                if self.exchange is not None and self.exchange.connected:
                    if now >= self._next:
                        self._next = now + max(0.005, float(self.cfg["bonsai"]["every_ms"]) / 1000)
                        self._show(now)
                    if now - named > NAME_EVERY_S:
                        named = now
                        self._tell_names()
            except Exception as error:  # the next turn may work: a trace that has just gone, for example
                self._trouble = ""
                if failed != (failed := f"{type(error).__name__}: {error}"):
                    self.e._msg(f"The data for the other program: {failed}", "WARN")

    def _tell_names(self) -> None:
        """Each file of the recording that runs, as soon as its stack ID is known."""
        since = self._since
        for part, f in list(self.e._files.items()):
            if since is not None and part.rise >= since and f.look is not None and f.look.number is not None and f not in self._told:
                self._told.append(f)
                self._tell("/pyris/recording/name", int(f.look.number), f"{self.cfg['file_prefix']}{f.look.number}")

    def _show(self, now: float) -> None:
        """The newest values of the chosen traces."""
        wanted = names(self.cfg["bonsai"]["sends"])
        if not wanted:
            return
        hub.want()
        every = ALL in [n.lower() for n in wanted]
        known, last = set(), self._last
        for k, c in enumerate(self.cfg["channels"]):
            known.add(c["name"])
            if last is not None and (every or c["name"] in wanted) and self._sent.get(c["name"]) != last[1]:
                self._sent[c["name"]] = last[1]
                self.exchange.show(address(c["name"]), float(last[0][k]), now - last[1])
        own = {id(self._inlets["exchange"].series)}
        for s in hub.series():
            if id(s) in own:
                continue
            chosen = [(k, x.name) for k, x in enumerate(s.signals) if every or x.name in wanted]
            known.update(x.name for x in s.signals)
            if not chosen or (got := s.newest()) is None:
                continue
            count, at, row = got
            for k, name in chosen:
                if self._sent.get(name) != count and k < len(row) and row[k] == row[k]:
                    self._sent[name] = count
                    self.exchange.show(address(name), float(row[k]), now - at)
        self.unknown = [n for n in wanted if n not in known and n.lower() != ALL]
