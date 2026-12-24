"""Measure pupil and whisker pad in recorded .eye files, with the same code as during a recording: pyris-eye FILE...

It writes a .csv file with the columns of a recording, and never touches the .eye file. For the comparison with other
analyses, and to try other settings on images that are there already.
"""

from __future__ import annotations

import argparse
from contextlib import closing
from pathlib import Path

import numpy as np

from .eyefile import TraceWriter, read_eye
from .settings import EYETRACKER
from .tracker import PadTracker, PupilTracker


def measure(path, out, pupil_region=None, pad_region=None, **tracker) -> tuple[int, int]:
    """(images, images with a pupil). Regions in pixels of the saved images; tracker: as in settings.py."""
    t = {**EYETRACKER["tracker"], **tracker}
    meta, images = read_eye(path)
    pupils = PupilTracker(pupil_region, t["min_diameter"], t["max_diameter"], t["min_contrast"], t["min_quality"])
    pads = PadTracker(pad_region, t["max_pad_shift"])
    found = 0
    with closing(TraceWriter(out)) as csv:
        for n, image in enumerate(images):
            image = np.asarray(image)
            if n == 0:
                pads.set_reference(image)
            pupil, pad = pupils.find(image), pads.find(image)
            found += pupil.found
            csv.write(n, meta[n, 0], meta[n, 1], pupil, pad, True)
    return len(images), found


def main(args=None) -> None:
    p = argparse.ArgumentParser(prog="pyris-eye", description=__doc__.split(":")[0] + ".")
    p.add_argument("files", nargs="+", type=Path, help=".eye or .eyeR files")
    p.add_argument("--out", type=Path, help="folder for the .csv files (as a rule beside each file)")
    d = EYETRACKER["tracker"]
    for key in ("min_diameter", "max_diameter", "min_contrast", "min_quality"):
        p.add_argument(f"--{key.replace('_', '-')}", type=float, default=d[key], help=f"as a rule {d[key]:g}")
    for key in ("pupil", "pad"):
        p.add_argument(f"--{key}", type=int, nargs=4, metavar=("X", "Y", "WIDTH", "HEIGHT"), help="region in the saved image")
    a = p.parse_args(args)
    for path in a.files:
        out = (a.out or path.parent) / f"{path.stem}_{path.suffix[1:]}_tracked.csv"
        images, found = measure(path, out, a.pupil, a.pad, min_diameter=a.min_diameter, max_diameter=a.max_diameter,
                                min_contrast=a.min_contrast, min_quality=a.min_quality)
        print(f"{out}: {images} images, pupil found in {found}")
