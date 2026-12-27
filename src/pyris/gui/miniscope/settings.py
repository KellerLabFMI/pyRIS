"""Sections of the Settings page of a miniscope setup: those of the widefield setups, without what a miniscope does not have."""

from __future__ import annotations

from .. import settings_page
from ...drivers import choices
from ..settings_page import LIVE, RESTART, _Field

NOT_HERE = ("frames_started_by", "leds_by", "camera_trigger_lines", "line_time_us", "trigger_delay_us", "frame_overhead_us", "serial", "installed", "opto", "opto_from",
            "laser")


def sections(cfg) -> list:
    out = []
    for name, keys, note, fields in settings_page.default_sections(cfg):
        if name in ("Mouse folder", "LEDs"):
            continue
        if name in ("General", "Cameras"):
            fields = [f for f in fields if f.path[-1] not in NOT_HERE]
        if name == "Cameras":
            fields += [_Field(("cameras", 0, "usb_path"), "Which Miniscope DAQ (empty: the only one)",
                              tip="Needed only if several are connected: a part of the device path that Windows shows in the Device Manager, "
                                  "for example that of the USB socket"),
                       _Field(("cameras", 0, "read_with"), "Images are read with", "choice",
                              [("media foundation", "Media Foundation: the bytes of the sensor"), ("directshow", "DirectShow: Windows converts them")],
                              tip="DirectShow is what the makers' program uses. It turns the images into colours, which changes the values a little. "
                                  "Only if the other way does not work.")]
        out.append((name, keys, note, fields))
        if name == "General":
            out.append(("Miniscope", ("miniscope",), LIVE, [
                _Field(("miniscope", "neuron_px"), "Width of a neuron in the image", "float", lo=2, hi=200, decimals=0, suffix=" px",
                       tip="What is much wider is taken for background, and the images are registered by what is about this wide")]))
            out.append(("Commutator", ("commutator", "hardware"), RESTART, [
                _Field(("hardware", "commutator"), "Commutator with a motor", "choice", choices("commutator", "miniscope"),
                       tip="It turns the cable with the head of the animal, by the orientation sensor of the miniscope"),
                _Field(("commutator", "com_port"), "COM port"),
                _Field(("commutator", "reversed"), "Turns the other way round", "bool", tip="If it turns to the right when the head turns to the left"),
                _Field(("commutator", "least_deg"), "Follows from", "float", lo=1, hi=180, decimals=0, suffix="°", tip="Smaller turns of the head are left alone"),
                _Field(("commutator", "gear_ratio"), "Turns of the motor for one of the cable", "float", lo=0.01, hi=1000, decimals=4,
                       tip="Only for a motor with a driver of its own: teeth of the wheel at the cable, divided by those of the wheel at the motor.\n"
                           "If it is wrong, the cable twists more and more"),
                _Field(("commutator", "turns_per_s"), "Speed of the cable", "float", lo=0.05, hi=5, decimals=2, suffix=" turns/s", tip="Only for a motor with a driver of its own"),
                _Field(("commutator", "motor_address"), "Number of the motor", "int", lo=1, hi=9, tip="Only for a motor with a driver of its own, if several share its port")]))
    return out


def check(cfg) -> None:
    if not 2 <= float(cfg["miniscope"]["neuron_px"]) <= 200:
        raise ValueError("The width of a neuron is 2 to 200 pixels.")
