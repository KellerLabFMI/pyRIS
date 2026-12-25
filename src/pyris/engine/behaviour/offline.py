"""Follows the body parts in every image of recorded files (.avi, .eye), with the same code as live: to compare networks and settings, or to
have the points of all images after a recording. Writes <name>_eye_tracked.csv beside the files, or into another folder.

    uv run --extra behaviour pyris-track S1-T350000_eye.avi --model face.onnx --binning 2
    uv run pyris-track S1-T350000.eye --pupil --region 100 50 200 180  [--dark --contrast 5] [--pad 10 170 76 64]
"""

from __future__ import annotations

import argparse
import copy
import time
from pathlib import Path

import numpy as np

from . import trackers
from .eyefile import PointsWriter
from .settings import BEHAVIOUR, check
from .video import read_images


def track(file, settings: dict, out=None, most: int | None = None) -> dict:
    """settings: as cfg["tracking"]. out: the .csv file. Gives {images, ms: median time per image, points, parts}."""
    clock, images = read_images(file)
    h, w = images.shape[1:]
    tracker = trackers.load(settings, w, h)
    if tracker is None:
        raise ValueError("Nothing to follow: name a network, or take the method pupil.")
    writer = PointsWriter(out, tracker.parts, tracker.others) if out is not None else None
    times, found = [], []
    try:
        for n in range(len(images) if most is None else min(most, len(images))):
            image = np.array(images[n])
            begin = time.perf_counter()
            points, others = tracker.find(image)
            times.append(1000 * (time.perf_counter() - begin))
            found.append(points)
            if writer is not None:
                writer.write(n, n, *clock[n], times[-1], points, others)
    finally:
        if writer is not None:
            writer.close()
    return {"images": len(found), "ms": float(np.median(times)) if times else 0.0, "points": np.array(found), "parts": list(tracker.parts)}


def main(arguments=None):
    p = argparse.ArgumentParser(prog="pyris-track", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", type=Path, nargs="+")
    p.add_argument("--model", default="")
    p.add_argument("--pupil", action="store_true", help="the pupil and whisker pad tracker, without a network")
    p.add_argument("--dark", action="store_true", help="with --pupil: the pupil is darker than the iris (an infrared lamp lights the eye)")
    p.add_argument("--contrast", type=float, help="with --pupil: of the pupil against what is around it, at least, in grey levels")
    p.add_argument("--smallest", type=float, help="with --pupil: its diameter in pixels, at least")
    p.add_argument("--largest", type=float, help="with --pupil: its diameter in pixels, at most")
    p.add_argument("--outline", type=float, help="with --pupil: so much of its outline has to be seen, up to 1")
    p.add_argument("--pupil-points", nargs="*", metavar="PART", help="body parts of the network on the edge of the pupil, if its file does not say it")
    p.add_argument("--region", type=int, nargs=4)
    p.add_argument("--pad", type=int, nargs=4, help="region of the whisker pad, with --pupil")
    p.add_argument("--binning", type=int, default=1)
    p.add_argument("--cores", type=int, default=2, help="of the processor, that a network may use")
    p.add_argument("--out", type=Path)
    a = p.parse_args(arguments)
    if Path(a.model).is_file():  # from the folder in which this is run
        a.model = str(Path(a.model).resolve())
    cfg = copy.deepcopy(BEHAVIOUR)
    cfg["tracking"].update(method="pupil" if a.pupil else "network", model=a.model, region=a.region, binning=a.binning, cores=a.cores,
                           pupil_points=a.pupil_points)
    numbers = {"min_contrast": a.contrast, "min_diameter": a.smallest, "max_diameter": a.largest, "min_quality": a.outline}
    cfg["tracking"]["pupil"].update({k: v for k, v in numbers.items() if v is not None}, pad=a.pad, looks="dark" if a.dark else "bright")
    check(cfg)
    for file in a.files:
        out = (a.out or file.parent) / (file.stem + ("" if file.suffix.lower() == ".avi" else f"_{file.suffix[1:]}") + "_tracked.csv")
        out.parent.mkdir(parents=True, exist_ok=True)
        got = track(file, cfg["tracking"], out)
        sure = (got["points"][:, :, 2] >= cfg["tracking"]["min_likelihood"]).mean(0) if got["images"] else []
        print(f"{out}: {got['images']} images, {got['ms']:.1f} ms each; found in " +
              ", ".join(f"{100 * s:.0f} % {name}" for name, s in zip(got["parts"], sure)))


if __name__ == "__main__":
    main()
