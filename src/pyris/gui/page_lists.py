"""Which pages the windows have, in their usual order: the same for all programs of a setup.

The imaging program has the list of its kind (MAIN). A program that records along, on the auxiliary computer or alone (auxiliary recorder, behaviour camera,
electrophysiology), shows the list of the imaging setup that it belongs to. The pages that this program does not have are locked, and the mouse finds on them
where they live. What only this program has stands before Settings."""

from __future__ import annotations

from ..engine import streams

ICONS = {"Acquire": "camera", "Traces": "pulse", "ePhys": "ephys", "Record": "time-series", "Behaviour": "mouse", "Stim": "lightning", "VR": "virtual-reality",
         "Playback": "play", "Training": "drop", "Quests": "quests", "Calibration": "crosshair", "Fiber scan": "crosshair", "Optics": "prism", "Laser power": "power-meter", "PSF": "psf",
         "Recordings": "clipboard", "Backup": "floppy-disk", "Devices": "plug", "Channels": "channels", "Log": "log", "Settings": "gear"}
MAIN = {  # engine -> pages of its window
    "widefield": ("Acquire", "ePhys", "Record", "Behaviour", "Stim", "VR", "Playback", "Quests", "Calibration", "Optics", "Recordings", "Backup", "Devices", "Settings"),
    "twophoton": ("Acquire", "ePhys", "Record", "Behaviour", "Stim", "VR", "Playback", "Quests", "Optics", "Laser power", "PSF", "Recordings", "Backup", "Devices", "Settings"),
    "fiber": ("Acquire", "Traces", "ePhys", "Record", "Behaviour", "Stim", "VR", "Playback", "Quests", "Fiber scan", "Optics", "Recordings", "Backup", "Devices", "Settings")}


def icons(pages) -> tuple:
    return tuple(ICONS[p] for p in pages)


def listener(cfg: dict, own) -> tuple[tuple, dict]:
    """(pages, {page: where it lives}) of a program that records along. own: the pages that it has itself. The order is that of the imaging program, and
    without an imaging setup there are only its own."""
    main = streams.main_of(cfg)
    if main is None:
        return tuple(own), {}
    pages = list(MAIN[main.engine])
    pages[-1:-1] = [p for p in own if p not in pages]
    return tuple(pages), streams.live_on(cfg, main, [p for p in pages if p not in own])
