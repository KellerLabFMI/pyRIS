"""The auxiliary recorder as a page of an imaging program, for setups whose board with the auxiliary inputs is on the imaging computer.

Its engine stays the one of the separate program, with its own settings and profiles. From the program around it (ephys/host.py, Host) it takes the
stack ID of the running recording, and with simulated devices the start trigger. The board samples on its own clock into the memory of its
driver, so nothing here has to be in time with the images."""

from __future__ import annotations

from ..config import DEFAULTS
from ..ephys.host import own_settings, why_not  # noqa: F401, the same rules for every setup inside another program


def with_folder(cfg: dict, around: dict) -> dict:
    """For a part of a setup for which no save folder was chosen: that of the program around it, not the one in the folder of pyRIS."""
    if cfg["save_folder"] == DEFAULTS["save_folder"] and str(around.get("save_folder") or "").strip():
        cfg["save_folder"] = around["save_folder"]
    return cfg


def open_engine(host, rig, simulate: bool, profile: str = ""):
    """The engine of this auxiliary recorder, for the profile of the same name as in the program around it."""
    from ... import rigs
    return rigs.load_class(rig.engine)(with_folder(own_settings(rig, simulate, profile), host.cfg), host)
