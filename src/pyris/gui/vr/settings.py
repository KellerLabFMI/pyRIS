"""The sections of the Settings page of a setup with the virtual reality (settings_page.py)."""

from __future__ import annotations

from ...drivers import choices
from ..settings_page import LIVE, RESTART, _Field as F


def sections(cfg: dict) -> list[tuple]:
    flat, tip = cfg["screen"]["shape"] == "flat", "1 is the first screen of this PC. The page Devices names the screens if the number does not exist."
    numbers = [F(("screen", key), words, "int", lo=0, hi=16, tip=tip) for key, words in (
        (("left_monitor", "Screen number of the left display (0: not entered)"),
         ("right_monitor", "Of the right one (0: both are one wide screen)")) if flat else
        (("monitor", "Number of its screen (0: not entered)"),))]
    return [
        ("General", ("hardware",), RESTART, [
            F(("hardware", "vr_screen"), "Displays" if flat else "Projector", "choice", choices("vr_screen")),
            F(("hardware", "vr_position"), "Input for the position", "choice", choices("vr_position")),
            F(("hardware", "vr_marker"), "Marker outputs", "choice", choices("vr_marker"))]),
        ("Displays" if flat else "Projector", ("screen",), RESTART, [
            *numbers,
            F(("screen", "margin_ms"), "Position is read before the next picture", "float", lo=1, hi=50, decimals=1, suffix=" ms",
              tip="Smaller: less delay. Too small: pictures come late, see the footer."),
            F(("screen", "background"), "Grey where nothing is shown", "int", lo=0, hi=255)]),
        ("Board", ("position", "marker"), RESTART, [
            F(("position", "input"), "Input of the visual flow", tip="From the VR controller, for example Dev1/ai0"),
            F(("marker", "lines"), "Marker outputs", "list",
              tip="They tell the auxiliary recorder which grating is shown. For example Dev1/ao0; several with commas")]),
        ("Tunnel", ("position", "tunnel"), LIVE, [
            F(("position", "dead_band_v"), "Noise of the input", "float", lo=0, hi=1, decimals=3, suffix=" V",
              tip="A smaller change from picture to picture is noise. Whether it is dropped or kept: page Stimulus"),
            F(("tunnel", "half_width"), "Half its width", "float", lo=0.1, hi=100, decimals=1, suffix=" units"),
            F(("tunnel", "height"), "Its height", "float", lo=0.1, hi=100, decimals=1, suffix=" units", tip="The eye is at 4")]),
    ]
