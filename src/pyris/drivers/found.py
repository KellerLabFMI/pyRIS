"""Names of what is plugged into this computer, as choices for the person who sets up a rig. Only lists are read: no device is opened
and no output is set."""

from __future__ import annotations


def here() -> dict:
    """{"board": names of the NI boards, "com": COM ports, "about": name of a board -> ni_models.NiBoard or, if it does not answer, why; port -> its name in Windows}.
    Without the driver of NI there are no boards."""
    boards = _boards()
    return {"board": boards, "com": _ports(), "about": {**{name: _about(name) for name in boards}, **_port_names()}}


def _about(name: str):
    from .ni_models import ask
    try:
        return ask(name)
    except Exception as error:
        return str(error)


def _boards() -> list[str]:
    try:
        import nidaqmx.system
        return [d.name for d in nidaqmx.system.System.local().devices]
    except Exception:  # NI-DAQmx is not installed
        return []


def _ports() -> list[str]:
    try:
        from serial.tools import list_ports
        return sorted(p.device for p in list_ports.comports())
    except Exception:
        return []


def _port_names() -> dict:
    try:
        from serial.tools import list_ports
        return {p.device: p.description for p in list_ports.comports() if p.description and p.description != "n/a"}
    except Exception:
        return {}
