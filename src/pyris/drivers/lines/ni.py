"""Digital lines of NI boards beside a board for electrodes (nidaqmx).

  start trigger in    read by the program with every block of samples, so its time is only known to one block. The times are aligned with
                      the sync pulse, not with this
  sync pulse, start   digital outputs, set by the program
  pulse outputs       counters of the board lines.device, prepared beforehand

Another program may sample the analog inputs of the same board meanwhile, as the auxiliary recorder does.

Not yet run on a board. CHECK there:
  - the lines can be used while the auxiliary recorder samples on the same board
  - an output is low before the program opens it, and after it has closed it
"""

from __future__ import annotations

from ...engine.device import Wire
from ...engine.ephys.device import LineBoard
from ..ni_outputs import NiOutputs, all_of


class NiLines(NiOutputs, LineBoard):
    driver, title = "ni", "NI board"
    wiring = (Wire("lines.start_in", "pyRIS start trigger in", "di", full=True,
                   needed=lambda cfg: cfg["started_by"] == "trigger" and not cfg["trigger"]["channel"],
                   hint="Only if it does not come in at the board for the electrodes. If this program starts the recordings, it shows where the images begin"),
              Wire("lines.start_line", "pyRIS start trigger out", "do", full=True, needed=False, applies=lambda cfg: cfg["started_by"] == "here"),
              Wire("lines.sync", "Sync pulse", "do", full=True, needed=False, hint="To an input of the board for the electrodes and to the auxiliary recorder"),
              Wire("lines.device", "Board of the pulse outputs", "board", applies=lambda cfg: bool(cfg["pulse_outputs"])))

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._start_in = self._sync = None

    def open(self) -> str:
        import nidaqmx
        import nidaqmx.system
        c = self.cfg["lines"]
        self.dev = str(c["device"]).strip()
        if self.cfg["pulse_outputs"] and not self.dev:
            raise RuntimeError("The name of the NI board for the pulse outputs is not entered (lines.device).")
        lines = {k: str(c[k]).strip() for k in ("start_in", "sync", "start_line")}
        names = list(dict.fromkeys([v.split("/")[0] for v in lines.values() if v] + [self.dev] * bool(self.dev)))
        products = {n: nidaqmx.system.Device(n).product_type for n in names}
        self._ni = nidaqmx
        if lines["start_in"]:
            self._start_in = nidaqmx.Task()
            self._start_in.di_channels.add_di_chan(lines["start_in"])
        self._sync, self._line = (self._output(lines[k]) for k in ("sync", "start_line"))
        self.label = ", ".join(f"NI {p} ({n})" for n, p in products.items())
        return self.label

    def _output(self, line: str):
        if not line:
            return None
        task = self._ni.Task()
        try:
            task.do_channels.add_do_chan(line)
            task.write(False, auto_start=True)
        except Exception:
            task.close()
            raise
        return task

    def start_in(self) -> bool:
        return bool(self._start_in.read())

    def sync(self, high) -> None:
        if self._sync is not None:
            self._sync.write(bool(high))

    def stop(self) -> None:
        if self._ni is not None:
            all_of(self.disarm, lambda: self.sync(False), lambda: self.start_line(False))

    def close(self) -> None:
        try:
            self.stop()
        finally:
            tasks = [t for t in (self._start_in, self._sync, self._line) if t is not None]
            self._start_in = self._sync = self._line = None
            if tasks:
                all_of(*(t.close for t in tasks))
