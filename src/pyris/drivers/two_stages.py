"""A stage with two controllers: one for x and y, and another one for fine z alone (stage.z_device), each on its own port.

For the rest of pyRIS it is one stage. The base class compares every reading with what was ordered, keeps to the room and the travel, and stops: here for both together.
So if one of them moves without an order, or does not answer, both stop. z is stopped first, because it can touch something.
"""

from ..engine import firstuse
from ..engine.follows import UNKNOWN, worst
from ..engine.twophoton.devices import AXES, Stage, do_all
from . import connect, each_stage, named
from .serial_stage import SerialStage


class TwoStages(Stage):
    title = "Stage with two controllers"
    position_is = UNKNOWN  # until both are open
    first = ""  # name in devices/ of the one for x and y

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.parts: list[SerialStage] = []

    def open(self):
        if str(self.d["com_port"]).strip().lower() == str(self.d["z_com_port"]).strip().lower():
            raise RuntimeError("fine z has a controller of its own, so it needs another COM port than the stage (stage.z_com_port)")
        each, names = each_stage(self.cfg), []
        for cls in (named(cfg, "stage") for cfg in each):
            if not issubclass(cls, SerialStage):
                raise RuntimeError(f"{cls.title} cannot be one of two controllers of a stage. Leave stage.z_device empty")
        try:
            for cfg, what in zip(each, ("x and y", "fine z")):
                try:
                    dev, _, name = connect(cfg, "stage", world=self.world)
                except RuntimeError as error:
                    raise RuntimeError(f"controller of {what}: {error}") from error
                self.parts.append(dev)
                names.append(name)
        except Exception:
            self._close_parts()
            raise
        self.first = names[0]
        self.axes = tuple(a for a in AXES if any(a in p.axes for p in self.parts))
        self.label = ", fine z: ".join(p.label for p in self.parts)
        self.first_use = firstuse.together(*(p.first_use for p in self.parts))
        self.position_is = worst(*(p.position_is for p in self.parts))
        self.connected = True

    def of_axis(self, axis):
        return self.parts[axis == "z_fine"]

    def _tell_ways(self) -> None:
        """Some controllers answer for the axes that are under way."""
        for p in self.parts:
            p._ways = {a: way for a, way in self._ways.items() if a in p.axes}

    def _beyond(self, a):
        return self.of_axis(a)._beyond(a)

    def _busy(self):
        self._tell_ways()
        return any(p._busy() for p in self.parts)

    def _stalled(self):
        return next((a for p in self.parts if (a := p._stalled())), "")

    def _unread(self, a):
        return self.of_axis(a)._unread(a)

    def take(self):
        for p in self.parts:  # what each has to look at first
            p.take()
        super().take()

    def position(self):
        at = {a: v for p in self.parts for a, v in p.position().items()}
        for p in self.parts:
            if p.released and not self.released:  # it has given up by itself, as one that did not tell the end of a move
                self.release(p.released)
        return at

    def _move(self, target):
        self._tell_ways()
        for p in self.parts:
            if own := {a: v for a, v in target.items() if self.of_axis(a) is p}:
                p._move(own)

    def _stop(self):
        self._tell_ways()
        do_all(*(p._stop for p in reversed(self.parts)))

    def _close_parts(self):
        parts, self.parts = self.parts, []
        do_all(*(p.close for p in reversed(parts)))

    def close(self):
        do_all(super().close, self._close_parts)
