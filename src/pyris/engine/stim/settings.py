"""Defaults of the stimulation modules, the same for every engine."""

from __future__ import annotations

import copy

from .modules import MODULES

STIM_LINES = {
    # Where the lines of a module are. from: imaging (the computer that images) or aux (the one with the auxiliary recorder, which follows the start
    # trigger), or the number of another Listener. Only the program on that computer drives them and shows the controls. An empty line is a placeholder: never driven.
    # Lines of the widefield board: port0/line8. Of an auxiliary computer with the board: Dev1/port0/line8 or Dev1/ao3 (0 or 5 V).
    # opto: only for the auxiliary computer; where it is, is hardware.opto_from
    # trigger: the laser. control: the light in its place in some trials. mismatch: to outputs.start of the VR controller
    "opto": dict.fromkeys(MODULES["opto"].signals, ""),
    # With them is what is connected there, such as ma_per_v and highest_ma of tDCS. 0: not entered, and then never driven.
    **{k: {"from": "aux", **dict.fromkeys(m.signals, ""), **{f.key: 0.0 for f in m.device}} for k, m in MODULES.items() if k != "opto" and m.everywhere},
    # photoconversion: only on setups that name it here, for example photoconversion: {from: aux, trigger: Dev1/port0/line5}
}


# channel: of the auxiliary recorder, which records its pulses. light: of a laser or an LED, such as 637 nm. mw: its power at the animal, 0: not entered.
# They are only told, on the page and in the files: pyRIS sets none of it.
DEVICE = {"channel": "", "light": "", "mw": 0.0}


def stim_defaults() -> dict:
    return copy.deepcopy({"stim_modules": {},  # made by a user (own.py): key -> name, output, lowest_v, highest_v, and sensory: true if made on the page Sensory stimuli
                          "stim_lines": STIM_LINES,
                          "stim": {"added": [],  # the modules that the page shows, in this order; a setup names those that belong to it
                                   "use": ["opto"],  # chosen for the experiment; they are shown in any case
                                   "devices": {},  # module -> DEVICE, what is known about the device at its lines
                                   "triggers": {},  # module -> what starts it, if not the recording: engine/triggers/settings.py, TRIGGER
                                   **{k: m.defaults() for k, m in MODULES.items() if m.fields}}})
