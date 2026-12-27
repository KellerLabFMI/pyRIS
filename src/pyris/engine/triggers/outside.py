"""What comes from outside of pyRIS for the triggers: from another program (drivers/exchange/) or from a board with a clock of its own (drivers/behaviour_board/).

Both only tell the auxiliary recorder what came. It makes traces of it (Inlet), which can start what the user has armed, like every other trace. Nothing that comes from
outside sets, moves or opens something by itself.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass

from ..device import Driver
from .live import Hub, Signal

EVENT_HIGH, EVENT_S = 5.0, 0.02  # an event is a pulse like that of a line, so that the usual level of a trigger finds it
MOST_NAMES = 64  # traces from one source


@dataclass(frozen=True)
class Came:
    """kind: value | event | note | other. true_at: perf_counter, when it happened or, if the source does not say that, when it came. cells: for the file."""
    kind: str
    name: str
    value: float
    true_at: float
    cells: tuple


class Exchange(Driver):
    """Another program. came(Came) is called in a thread of the driver."""

    def __init__(self, cfg: dict, said=lambda words, level="INFO": None, came=lambda what: None, **_):
        self.cfg, self._said, self._came = cfg, said, came

    def open(self) -> str:
        """Returns its name. Does not wait for the other program."""
        return self.title

    def start(self) -> None:
        """What comes is taken from now on."""

    @property
    def connected(self) -> bool:
        return False

    def tell(self, address: str, *values) -> None:
        """Something that happened. Returns at once."""

    def show(self, address: str, value: float, age_s: float) -> None:
        """The newest value: it takes the place of one that was not sent yet. Returns at once."""

    def state(self) -> tuple[str, str]:
        """(status kind, words)"""
        return "idle", ""

    def close(self) -> None:
        pass


class BehaviourBoard(Driver):
    """A board with inputs and a clock of its own. came(Came) is called in a thread of the driver."""

    def __init__(self, cfg: dict, said=lambda words, level="INFO": None, came=lambda what: None, **_):
        self.cfg, self._said, self._came = cfg, said, came

    def signals(self) -> list[Signal]:
        """What it can tell, with these settings."""
        return []

    def open(self) -> str:
        return self.title

    def start(self) -> None:
        """What comes is taken from now on. First the state of the inputs."""

    def recording(self, on: bool) -> None:
        """A recording has begun or ended. Called by the reader of the recorder: only takes note of it."""

    @property
    def connected(self) -> bool:
        return False

    def state(self) -> tuple[str, str]:
        return "idle", ""

    def close(self) -> None:
        pass


class Inlet:
    """The traces of one of them."""

    def __init__(self, title: str, kind: str, hub: Hub, said=lambda words, level="INFO": None):
        self.hub, self._said = hub, said
        self.series = hub.far(title, kind, "")
        self._signals: dict[str, Signal] = {}
        self._now: dict[str, float] = {}
        self._events: set[str] = set()
        self._pulses: dict[str, float] = {}  # event -> when it ends
        self._lock = threading.Lock()
        self._full = False

    def expect(self, name: str, what: str, unit: str = "", event: bool = False) -> bool:
        """A trace of this name from now on. False: there are too many. With the lock, or before anything comes."""
        if name in self._signals:
            return True
        if len(self._signals) >= MOST_NAMES:
            if not self._full:
                self._full = True
                self._said(f"{self.series.title} sends more than {MOST_NAMES} names. {name} and all further ones are only saved, they are no traces.", "WARN")
            return False
        if event:
            self._events.add(name)
        self._signals[name], self._now[name] = Signal(f"{self.series.title}: {name}", what, unit), 0.0 if event and self.series.there else math.nan
        self.series.describe(self._signals.values())
        return True

    def _add(self, true_at: float | None = None) -> None:
        self.series.add([list(self._now.values())], None if true_at is None else [true_at])

    def value(self, name: str, value: float, true_at: float | None = None, what: str = "") -> None:
        """true_at None: the source does not say when it was true, so nobody can say how late it is."""
        with self._lock:
            if self.expect(name, what):
                self._now[name] = value
                self._add(true_at)

    def event(self, name: str, true_at: float | None = None, what: str = "") -> None:
        with self._lock:
            if self.expect(name, what, event=True):
                self._now[name], self._pulses[name] = EVENT_HIGH, time.perf_counter() + EVENT_S
                self._add(true_at)

    def tick(self) -> None:
        """Every few ms: the pulses of the events end."""
        if self._pulses:
            with self._lock:
                now = time.perf_counter()
                if over := [n for n, end in self._pulses.items() if end <= now]:
                    for n in over:
                        del self._pulses[n]
                        self._now[n] = 0.0
                    self._add()

    def there(self, connected: bool) -> None:
        """Without a connection nothing is known, so nothing can start something."""
        if connected == self.series.there:
            return
        self.series.there = connected
        with self._lock:
            self._pulses.clear()
            self._now = {n: 0.0 if n in self._events and connected else math.nan for n in self._now}
            if self._now:
                self._add()

    def close(self) -> None:
        self.hub.drop([self.series])
