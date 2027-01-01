"""The Stim page of a program that has the page ephys as well: one list of modules, of which each belongs to one engine.

Patch clamp, DBS and transcranial stimulation come from the board of the ephys engine if that board is on this computer; everything else, also
what is on the other computer, comes from the program's own engine.
"""

from __future__ import annotations

OF_ONE = ("place", "where", "is_here", "own_page", "lines", "settings", "cannot", "line_problem", "uses", "use", "change", "set_lines", "problems", "edges", "state",
          "arm", "disarm", "edit", "remove", "precision", "set_step", "ask_board", "connected", "add", "take_off", "trigger", "waits", "set_trigger", "one",
          "only_recording", "shapes", "device", "set_device", "light", "times_given", "train", "by_hand", "not_by_hand")  # methods whose first argument is the module


class JoinedStim:
    def __init__(self, own, others):
        """own, others: StimControl. The others have the modules of their keys()."""
        self._own, self._others = own, list(others)
        self.here = own.here
        for o in self._others:
            o.here, o.places = own.here, own.places  # on the same computer
        for name in OF_ONE:
            setattr(self, name, lambda key, *args, _name=name, **values: getattr(self._of(key), _name)(key, *args, **values))

    def _of(self, key: str):
        return next((o for o in self._others if key in o.keys()), self._own)

    def __getattr__(self, name):  # modules made by a user, the rate of the board for them, and so on
        return getattr(self._own, name)

    @property
    def parts(self) -> list:
        return [self._own, *self._others]

    @property
    def modules(self) -> dict:
        return {**self._own.modules, **{k: o.modules[k] for o in self._others for k in o.keys()}}

    @property
    def armed(self) -> set:
        """Of all; to look at."""
        return set().union(*(p.armed for p in self.parts))

    def keys(self) -> list[str]:
        own = self._own.keys()
        return [*own, *(k for o in self._others for k in o.keys() if k not in own)]

    def added(self) -> list[str]:
        """Each part only knows of its own modules."""
        return [k for p in self.parts for k in p.added() if self._of(k) is p]

    def chosen(self) -> list[str]:
        return [k for k in self.keys() if self.uses(k)]

    def busy(self) -> bool:
        return any(p.busy() for p in self.parts)
