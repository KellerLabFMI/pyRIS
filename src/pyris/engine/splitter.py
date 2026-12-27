"""An image splitter in front of a camera (Cairn OptoSplit, Hamamatsu W-VIEW GEMINI, Photometrics DualView and others): two colours beside each other on one
sensor.

The file stays what the camera gave: one frame with both images. The .wii says where they are, and the Data viewer shows them as two channels. So the
splitter costs nothing while recording, and another place of the border can be tried later without a loss.
"""

from __future__ import annotations

SPLITTER: dict = {
    "layout": "none",  # none | left_right | top_bottom: how the two images lie on the sensor of every camera
    "border_px": None,  # first column (or row) of the second image, in pixels of the whole sensor. None: the middle
    "names": ["short", "long"],  # of the left or upper, and of the right or lower image
}
LAYOUTS = {"none": "None", "left_right": "Images left and right", "top_bottom": "Images above each other"}


def halves(layout: str, border: int, roi, binning: int = 1) -> tuple:
    """((y, x, height, width) of each image in the frame). roi: [x0, y0, width, height] on the sensor. Only what both images show, so that a pixel of one
    belongs to the same pixel of the other. ValueError: the region has no part that both show."""
    at = 1 if layout == "top_bottom" else 0
    start, size, other = int(roi[at]), int(roi[2 + at]), int(roi[3 - at]) // binning
    if start % binning or border % binning:
        raise ValueError(f"The border of the image splitter ({border}) does not fit binning {binning}.")
    end = min(border, start + size - border)  # in the first image
    if end <= start:
        raise ValueError("The region does not hold the same part of both images of the splitter. Take the full frame, or one that reaches as far on both sides.")
    n, first, second = (end - start) // binning, 0, border // binning
    return ((first, 0, n, other), (second, 0, n, other)) if at else ((0, first, other, n), (0, second, other, n))


def border(cfg: dict) -> int:
    s = cfg["splitter"]
    return int(s["border_px"] or cfg["sensor"]["height" if s["layout"] == "top_bottom" else "width"] // 2)


def problem(cfg: dict, roi, binning: int) -> str:
    """Why this region cannot be divided, or an empty text."""
    layout = cfg["splitter"]["layout"]
    if layout == "none":
        return ""
    try:
        halves(layout, border(cfg), roi, binning)
    except ValueError as error:
        return str(error)
    return ""


def for_wii(cfg: dict) -> dict:
    s = cfg["splitter"]
    if s["layout"] == "none":
        return {}
    return {"Splitter": s["layout"], "Splitter_border_px": border(cfg), "Splitter_names": ";".join(str(n) for n in s["names"])}


def of_info(info: dict) -> tuple | None:
    """(halves, names) from what a .wii says, or None for a recording without a splitter. ValueError if it does not fit."""
    if info.get("Splitter") not in ("left_right", "top_bottom"):
        return None
    roi = [int(info[k]) for k in ("ROI_x0", "ROI_y0", "ROI_sensor_width", "ROI_sensor_height")]
    names = (info.get("Splitter_names", "").split(";") + ["", ""])[:2]
    return halves(info["Splitter"], int(info["Splitter_border_px"]), roi, int(info.get("Binning", 1))), [n or f"image {k + 1}" for k, n in enumerate(names)]
