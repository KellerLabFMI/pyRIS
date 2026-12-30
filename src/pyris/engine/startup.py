"""The check at the start of the program: every device that the setup needs has answered, and every output is in its start
state (lights and lasers off, shutters closed). No Qt in here.

The devices open by themselves when the engine is made; the steps wait for them, switch off what can be on, and tell what
came out, with the same checklist as the end of the program (shutdown.py). The check never moves a stage, never homes
anything and never opens a shutter.
"""

from __future__ import annotations

import threading

from .journal import commands
from .shutdown import Checklist, NotUsed, wait_for


@commands()
class StartsUp:
    """For an engine: it gives _startup_steps(), a list of (name, function of the item)."""

    READY_S = 60  # for a device to open
    ANSWER_S = 10  # for one that is open to do what it was told
    _startup: Checklist | None = None

    def startup(self, checklist: Checklist | None = None, poll=None) -> Checklist:
        """poll: called while waiting. A window polls the engine itself and gives a function that does nothing."""
        c = checklist if checklist is not None else Checklist()
        self._startup_poll = poll or getattr(self, "poll", lambda: None)
        self._startup_over = threading.Event()
        self._startup = c
        try:
            c.work(*self._startup_steps())
            self._tell_untested(c)
        finally:
            self._startup_over.set()
        for item in c.failed:  # the devices have told their errors already: no second entry in the problem strip
            self._msg(f"Startup check, {item.name}: {item.text}", "WARN")
        if c.stopped.is_set():
            self._msg("The startup check was stopped before its end.", "WARN")
        elif not c.failed:
            self._msg("Startup check: everything is there, all outputs are in their start state.")
        return c

    def _tell_untested(self, c: Checklist) -> None:
        """That a driver answers does not mean that it does the right thing: whoever is there should look at it."""
        from ..drivers import untested
        names = list(untested(self.cfg).values())
        if names:
            c.add_untested(names)
            self._msg(f"Untested: pyRIS has not been used with a real one yet of {', '.join(names)}. Its checklist: page Devices, Try untested devices.", "WARN")

    def _end_startup(self) -> None:
        """First of all when the program closes: two checklists must not switch the same devices."""
        if self._startup is not None:
            self._startup.stopped.set()
            self._startup_over.wait(self.ANSWER_S)

    def _await(self, ready, seconds: float, late: str) -> None:
        """RuntimeError(late) if it is not ready in time."""
        stopped = self._startup.stopped.is_set
        in_time = wait_for(lambda: ready() or stopped(), seconds, self._startup_poll)
        if stopped():
            raise NotUsed("Not checked")
        if not in_time:
            raise RuntimeError(late)
