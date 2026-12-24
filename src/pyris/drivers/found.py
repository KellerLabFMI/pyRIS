"""Names of what is plugged into this computer, as choices for the person who sets up a rig. Only lists are read: no device is opened
and no output is set."""

from __future__ import annotations


def here() -> dict:
    """{"board": names of the NI boards, "com": COM ports}. Without the driver of NI there are no boards."""
    return {"board": _boards(), "com": _ports()}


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
