"""The virtual reality as a page of an imaging program or of the auxiliary recorder (its view VR controller). No Qt in here.

There are two kinds of screens for the mouse, each with a setup or a part of one in rigs/ (engine: vr): the dome with projector and mirror, and two flat displays
in a V. The section `vr` of a setup says which of them belongs to it, and which VR controller (engine: vrcontrol), and on which computer each is:

    vr: {rig4-2p-aux: aux}

With real devices the page opens only those. With simulated devices any of them can be tried."""

from __future__ import annotations

from .. import streams
from ..config import load_config
from ..ephys.host import own_settings, why_not  # noqa: F401, the same rules for every setup inside another program

DOME, FLAT = "Dome: projector and mirror", "Two flat displays in a V"


def _setups(engine: str) -> dict:
    return {name: r for name, r in streams.setups("vr").items() if r.engine == engine}


def screens() -> dict:
    """name of the setup -> what its screen is, in words."""
    out = {}
    for name, rig in _setups("vr").items():
        path = next(iter(rig.units.values()), rig.path)
        units = list(rig.units)
        words = FLAT if load_config(path)["screen"]["shape"] == "flat" else DOME
        out[name] = f"{words}, setups {units[0]} to {units[-1]}" if units else words
    return out


def _here(cfg: dict, here: str, engine: str) -> list[str]:
    """Those of this kind that belong to this setup and are on this computer."""
    known, simulate = _setups(engine), bool(cfg.get("_simulate"))
    return [n for n, place in streams.places(cfg, "vr").items() if n in known and streams.is_here(known[n], place, here, simulate)]


def has(cfg: dict, here: str, engine: str) -> bool:
    """engine: vr (the screen) or vrcontrol. Does one belong to this setup, on this computer? With simulated devices any can be tried."""
    return bool(cfg.get("_simulate")) or bool(_here(cfg, here, engine))


def usual_screen(cfg: dict, here: str) -> str:
    """The setup of the screen that the page opens with: the one chosen last, otherwise the one that belongs to this setup."""
    known, own = screens(), _here(cfg, here, "vr")
    last = (cfg.get("display") or {}).get("vr_screen")
    if last in known and (cfg.get("_simulate") or last in own):
        return last
    return next(iter([*own, *known]), "")


def controller_of(cfg: dict, here: str, screen: str) -> str:
    """The VR controller that goes with this screen: that of this setup. When another setup's screen is tried, that of the other one."""
    if own := _here(cfg, here, "vrcontrol"):
        if not cfg.get("_simulate") or screen in _here(cfg, here, "vr") or not _here(cfg, here, "vr"):
            return own[0]
    every = streams.rigs.rigs()
    known = {n: r for n, r in every.items() if r.engine == "vrcontrol"}
    for rig in every.values():
        names = [n for name, place in rig.vr if place for n in streams.members("vr", name, every)]
        if screen in names and (found := [n for n in names if n in known]):
            return found[0]
    return own[0] if own else ""


def refused(cfg: dict, here: str, name: str) -> str:
    """Why this setup cannot be opened on this page, or an empty text."""
    rig = streams.setups("vr").get(name)
    if rig is None:
        return "No VR controller belongs to this setup yet. Choose it in Settings, Computers."
    if cfg.get("_simulate"):
        return ""
    if name not in _here(cfg, here, rig.engine):
        return f"{name} does not belong to this setup, or its devices are on another computer (Settings, Computers). With simulated devices it can be tried."
    return why_not(rig, False)
