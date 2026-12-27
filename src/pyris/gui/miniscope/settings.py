"""Sections of the Settings page of a miniscope setup: those of the widefield setups, without what a miniscope does not have."""

from __future__ import annotations

from .. import settings_page
from ..settings_page import LIVE, _Field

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
    return out


def check(cfg) -> None:
    if not 2 <= float(cfg["miniscope"]["neuron_px"]) <= 200:
        raise ValueError("The width of a neuron is 2 to 200 pixels.")
