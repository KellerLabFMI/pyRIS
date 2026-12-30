"""The page Behaviour camera of an imaging program and of the auxiliary recorder, for setups whose camera is on that computer.

It holds the window of the behaviour camera (window.py) with its own engine, whose camera and tracking are processes of their own: neither the
images nor the auxiliary inputs wait for them. On the other computer the page is locked and says where the camera is (engine/streams.py).

With several cameras on this computer each has its own engine and window. They are tabs of this page, after one that shows all of them (together.py)."""

from __future__ import annotations

from pathlib import Path

from ... import rigs
from ...engine import streams
from ...engine.auxrec import host
from ...engine.behaviour import several
from ...engine.config import whole_setup
from ...engine.ephys.host import Host
from .. import theme
from ..auxrec.page import AuxRecPage


class BehaviourPage(AuxRecPage):
    STREAM, WORDS = "behaviour", "Behaviour camera"
    together = None  # Together, if there are several

    def _open(self) -> None:
        win, simulate, known = self.win, bool(self.win.cfg.get("_simulate")), rigs.rigs()
        names = [n for n, place in streams.places(win.cfg, self.STREAM).items() if n in known and streams.is_here(known[n], place, win.HERE, simulate)]
        if len(names) < 2:
            super()._open()
            return
        if whole_setup(Path(win.cfg.get("_path") or "")) is not None:
            raise ValueError("a setup with several units cannot have it as a page: each unit would open the same device.")
        cfgs, closed = {}, {}
        for name in names:  # one that cannot be opened does not keep the others from it
            closed[name] = host.why_not(known[name], simulate)
            if not closed[name]:
                try:
                    cfgs[name] = host.with_folder(host.own_settings(known[name], simulate, win.cfg.get("_profile", "")), win.cfg)
                except (ValueError, OSError) as error:
                    closed[name] = str(error)
                    win._problem(f"{self.WORDS} {name}: {error}")
        self.refused = "\n".join(f"{name}: {why}" for name, why in closed.items() if why)
        if not cfgs:
            return
        for name in several.tell_apart(cfgs):
            word = cfgs[name]["save"]["ending"]
            win._problem(f"{self.WORDS} {name}: two cameras had the same word in the names of their files. This one has {word} now. Another word can be "
                         "entered on its tab, below Recording.")
        around = Host(win.engine, win.HERE)
        guests = [rigs.load_class(known[name].engine, window=True)(engine, win) for name, engine in
                  zip(cfgs, several.open_engines(rigs.load_class("behaviour"), cfgs.values(), around))]
        self.name, self.guest = next(iter(cfgs)), guests[0]
        for g in guests:
            win.guests.append(g)
            g.as_page()
        if len(guests) > 1:
            from .together import Together
            self.together = Together(guests)
            state = self.together.host_state
        else:
            state = self.guest.host_state = theme.StateDot("idle", "")
        win.guest_states.addWidget(state)
        for name in (n for n, why in closed.items() if why):
            win.guest_states.addWidget(theme.StateDot("warning", f"{name}: not open"))

    def content(self):
        return self.together or self.guest

    @property
    def system_shown(self):
        """The camera that is seen has a viewer and settings; all of them beside each other have none."""
        shown = self.together.shown if self.together else self.guest
        return shown.record_page if shown is not None and shown.split else None
