"""The commands of the engines in short words, for the command line (journal.py): the part of the setup, and what it does.

A command that is not here is shown by its name. None: not shown, because an engine says it itself (recordings, snapshots), it
belongs to another command, or it changes only what is on the screen. {0}, {1}: the arguments, by position or name.
"""

from __future__ import annotations

OWNERS = {"finder": "Reference", "pixel_size": "Size of a pixel", "stage_values": "Stage", "psf": "PSF", "psf.log": "PSF", "tour": "Several locations", "sample_power": "Laser power",
          "power.log": "Laser power", "head": "Opto scan head", "map": "Stage", "mouse": "Subject", "job": "Stage", "playback": "Data viewer",
          "stim": "Stimulation", "events": "Behaviour events", "manipulator": "Micromanipulator", "tetrodes": "Tetrodes"}

WORDS = {
    "start_live": "Acquisition: live view",
    "start_recording": None,
    "stop": "Acquisition: stop",
    "make_safe": None,
    "tests_off": None,
    "set_cooling": "Camera {camera}: cooling set",
    "connect_devices": "Devices: connecting those that are missing",
    "connect": "Board: connecting",
    "listen": "Acquisition: listening for the start signal",
    "lights_on": None,  # photometry: it says itself what is lit
    "lights_off": None,
    "record": "Recording: start",
    "end_recording": "Recording: end",
    "set_seal": "Seal test: {on:on|off}",
    "stop_protocol": "Protocol: stop",
    "give": "By hand: {rule}",
    "look_at_spike": None,
    "learn": "Spike sorting: units of {detector} are learned again",
    "set_loop": "Closed loop: {on:on|off}",
    "apply": "Settings: changed",
    "check_stack_ids": None,
    "save_snapshot": None,
    "save_settings": "Settings: kept for the next start",
    "startup": None,
    "shutdown": "Program: closing is finished",
    "set_live_during_recording": "Display: live view during recordings {0:on|off}",
    "limit_live": None,  # the closed loop says itself what is drawn less
    "set_output": "Board: output {key} {on:on|off}",
    "set_static": None,
    "set_shutter": "Shutter {name}: {is_open:open|closed}",
    "aim_pixel": "Opto laser: aimed at pixel {sx:.0f}, {sy:.0f}",
    "laser_pulse": "Opto laser: test pulse of {seconds:g} s, {power_mw:g} mW",
    "run_calibration": "Opto scan head: calibration",
    "set_target_mode": None,
    # Stim page: what is armed and what was given it says itself
    "stim.use": None,
    "stim.change": None,
    "stim.set_lines": "Stimulation: line of {key} set",
    "stim.set_step": None,
    "stim.ask_board": None,
    "stim.create": "Stimulation: new module",
    "stim.edit": "Stimulation: module {key} is now {name}, {output}",
    "stim.remove": "Stimulation: module {key} deleted",
    "stim.add": "Stimulation: module {key} added",
    "stim.take_off": "Stimulation: module {key} taken off the page",
    "stim.set_trigger": "Stimulation: trigger of {key} set",
    # tetrodes that are turned by hand
    "tetrodes.open": "Tetrodes: another subject",
    "tetrodes.leave": "Tetrodes: no subject",
    "tetrodes.begin": "Tetrodes: the log of a subject begins",
    "tetrodes.turn": "Tetrodes: {turns:g} turns",
    "tetrodes.set_depth": "Tetrodes: depth set to {depth_um:g} µm",
    "tetrodes.take_back": "Tetrodes: an entry was taken back",
    "stim.arm": None,
    "stim.disarm": None,
    "stim.abort": None,
    "stim.for_recording": None,
    "stim.recorded": None,
    # behaviour events: what is armed and what was given they say themselves
    "events.add": "Behaviour events: {key} added",
    "events.take_off": "Behaviour events: {key} taken off the page",
    "events.change": None,
    "events.set_trigger": "Behaviour events: trigger of {key} set",
    "events.set_line": "Behaviour events: line of {key} is {line}",
    "events.create": "Behaviour events: new event",
    "events.edit": "Behaviour events: {key} is now {name}",
    "events.remove": "Behaviour events: {key} deleted",
    "events.arm": None,
    "events.disarm": None,
    "events.stop": None,
    "events.give": "Behaviour events: {key} by hand",
    "events.close": None,
    # VR controller: it says itself what runs
    "start": None,
    "start_playback": None,
    "load_playback": None,
    "play": None,
    # behaviour camera
    "record_by_hand": "Acquisition: recording by hand {on:on|off}",
    "set_tracking": "Tracking: other settings",
    "set_saving": "Recording: other settings for the files",
    "set_exposure": "Camera: exposure time {ms:g} ms",
    # fiber photometry
    "start_full_frame": "Acquisition: live view of the full frame",
    "set_fibers": None,
    "load_fiber_set": "Fibers: set {name} loaded",
    "save_fiber_set": "Fibers: set {name} saved",
    "delete_fiber_set": "Fibers: set {name} deleted",
    "start_protocol": None,
    "run_fiber_scan": "Fiber scan: looking for the fibers",
    "set_laser_power": "Opto laser: {power_mw:g} mW",
    "set_light": "Opto laser: light {on:on|off}",
    "aim": "Opto laser: aimed at {x_v:.2f}, {y_v:.2f} V",
    "aim_at_fiber": "Opto laser: aimed at fiber {number}",
    "park": "Opto laser: mirrors parked",
    # two-photon
    "set_wavelength": "Imaging laser: to {nm:g} nm",
    "set_laser_shutter": "Imaging laser: shutter {is_open:open|closed}",
    "set_power": "Laser power: {percent:g} %",
    "set_gain": ("PMT {k:+1}: gain {percent:g} %", "Amplifier: gain of {channel} is {gain:g}"),  # of two engines: the one that fits
    "set_pmt": "PMT {k:+1}: {on:on|off}",
    "set_opto": "Opto laser: {on:on|off}",
    "set_flicker": "Monitor flicker: {mode}",
    "set_flicker_times": "Monitor flicker: new times",
    "set_calibration": "Opto scan head: calibration in use",
    "set_line_offset": "Scanner: phase offset {samples}",
    "line_offset_from": "Scanner: phase offset measured",
    "go": "Stage: moving",
    "go_to": "Stage: moving to a location",
    "go_to_z": "Stage: moving in z",
    "zero_z": "Stage: z set to zero",
    "keep_z": "Stage: z kept",
    "step_stage": "Stage: {axis} by {by:g}",
    "stop_stage": "Stage: stop",
    "order_stage": "Stage: moving",
    "halt_stage": "Stage: stop",
    "leave_stage": "Stage: left to the control box",
    "take_stage": "Stage: taking control",
    "give_up_stage": "Stage: stopped",
    "set_origin": "Stage: origin set",
    "save_location": "Stage: location saved",
    "keep_location": "Stage: location saved",
    "save_image": "Stage: reference image of the location replaced",
    "set_regions": None,
    "finder.set_file": "Reference: loaded",
    "finder.here_it_is": "Reference: this is the place",
    "finder.change_places": "Reference: saved locations updated",
    "finder.calibrate": "Reference: measuring how the image moves with the stage",
    "finder.measure": "Reference: looking for it",
    "finder.move": "Reference: moving to it",
    "pixel_size.alone": "Size of a pixel: measuring, with moves of the stage",
    "pixel_size.begin": "Size of a pixel: image at the start",
    "pixel_size.image": "Size of a pixel: image after a move of the stage",
    "pixel_size.give_up": "Size of a pixel: ended",
    "pixel_size.use": "Size of a pixel: the measured one is in use",
    "stage_values.begin": "Stage: measuring {kind} of {axis}, moved by hand",
    "stage_values.read": "Stage: reading what the motors count",
    "stage_values.give_up": "Stage: measuring by hand ended",
    "stage_values.use": "Stage: what was measured is entered, for the next start",
    "pixel_size.enter": "Size of a pixel: entered",
    "psf.show": "PSF: live view",
    "psf.measure": "PSF: measuring",
    "psf.load": None,
    "tour.start": None,
    "sample_power.use": None,
    "sample_power.connect": "Laser power: connecting the power meter",
    "sample_power.disconnect": "Laser power: power meter disconnected",
    "sample_power.start": "Laser power: measuring at the sample",
    "head.calibrate": "Opto scan head: calibration",
    "head.check": "Opto scan head: checking the calibration",
    "mouse.read": "Subject: opening its places",
    "mouse.use": "Subject: its places are in use",
    "mouse.leave": "Subject: none chosen",
    "mouse.store": "Subject: place saved",
    "mouse.set_origin": "Subject: origin set",
    "mouse.start_again": "Subject: starting again with a new origin",
    "mouse.origin_as_before": "Subject: origin as before",
    "mouse.calibrated": None,
    "mouse.found": None,
    "mouse.recorded": None,
    "mouse.look_for_newer": None,
    "mouse.read_iris": "Subject: reading a list of Iris",
    "mouse.take_iris": "Subject: places taken from Iris",
    "mouse.close": None,
    "job.cancel": None,  # also asked for when nothing is running
    "map.save": None,
    "manipulator.connect": "Micromanipulator: connecting",
    "manipulator.take": "Micromanipulator: pyRIS has control",
    "manipulator.leave": "Micromanipulator: left to the hand control",
    "manipulator.step": "Micromanipulator: {axis} by {um:g} µm",
    "manipulator.step_in": "Micromanipulator: {um:g} µm deeper",
    "manipulator.move_in": "Micromanipulator: {um:g} µm inwards at {speed:g} µm/s",
    "manipulator.set_surface": None,
    "manipulator.go_to_depth": "Micromanipulator: to a depth of {um:g} µm at {speed:g} µm/s",
    "manipulator.take_out": "Micromanipulator: out of the brain at {speed:g} µm/s",
    "manipulator.set_axis": "Micromanipulator: goes in with {axis}",
    "manipulator.stop": None,
    "manipulator.halt": None,
    "manipulator.close": None,
    "playback.open": "Data viewer: opening a recording",
    "playback.close_recording": None,
    "playback.show_dff": "Data viewer: ΔF/F {on:on|off}",
    "playback.set_regions": None,
    "playback.set_step": None,
    "playback.shutdown": None,
}


class _Value:
    """{x:on|off}: words for yes and no. {x:+1}: counted from 1, as on the screen."""

    def __init__(self, value):
        self.value = value

    def __format__(self, spec):
        if "|" in spec:
            return spec.split("|")[0 if self.value else 1]
        return str(self.value + 1) if spec == "+1" else format(self.value, spec)


def in_words(title: str, args=(), kw=None, names=(), always: bool = False) -> str:
    """Empty: not to be shown. names: of the arguments. always: a command that was refused is shown in any case."""
    words = WORDS.get(title, "")
    if words is None and not always:
        return ""
    if words:
        words = words if isinstance(words, tuple) else (words,)
        values = {**dict(zip(names, args)), **(kw or {})}
        for text in words:
            try:
                return text.format(*map(_Value, args), **{k: _Value(v) for k, v in values.items()})
            except Exception:
                pass
        return words[0].split(":")[0]  # an argument was left out
    owner, _, method = title.rpartition(".")
    return f"{OWNERS.get(owner, 'Engine')}: {method.replace('_', ' ')}"
