"""Follows the body parts in every saved image of recordings (.avi, .eye), with the same code as live: to compare networks and settings, or to
have the points of all images after a recording that keeps them all. Writes <name>_eye_tracked.csv beside the files, or into another folder.

    uv run --extra behaviour-camera python -m pyris.engine.behaviour.offline S1-T350000_eye.avi --model face.onnx --binning 2
    uv run python -m pyris.engine.behaviour.offline S1-T350000.eye --pupil --region 100 50 200 180 --binning 1  [--dark --contrast 5]
"""

from __future__ import annotations

import argparse
import copy
import time
from pathlib import Path

import numpy as np

from . import trackers
from .eyefile import PointsWriter, about_of
from .settings import BEHAVIOUR, check
from .video import numbers_of, read_images


def track(file, settings: dict, out=None, most: int | None = None) -> dict:
    """settings: as cfg["tracking"]. out: the .csv file. Gives {images, ms: median time per image, points, parts}."""
    clock, images = read_images(file)
    numbers = numbers_of(file, len(images))[:most]
    h, w = images.shape[1:]
    tracker = trackers.load(settings, w, h)
    if tracker is None:
        raise ValueError("Nothing to follow: name a network, or take the method pupil or arena.")
    writer = PointsWriter(out, tracker.parts, tracker.others) if out is not None else None
    times, found = [], []
    try:
        for n, number in enumerate(numbers):
            image = np.array(images[n])
            begin = time.perf_counter()
            tracker.t = clock[n][0] / 1000
            points, others = tracker.find(image, number)
            times.append(1000 * (time.perf_counter() - begin))
            found.append(points)
            if writer is not None:
                writer.write(number, n, *clock[n], times[-1], points, others)
    finally:
        if writer is not None:
            writer.close()
    return {"images": len(found), "ms": float(np.median(times)) if times else 0.0, "points": np.array(found), "parts": list(tracker.parts)}


def main(arguments=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", type=Path, nargs="+")
    p.add_argument("--model", default="")
    p.add_argument("--pupil", action="store_true", help="the pupil and whisker pad tracker, without a network")
    p.add_argument("--arena", type=float, metavar="CM", help="one animal in an arena seen from above, without a network: the width of the region, or of the image")
    p.add_argument("--bright", action="store_true", help="with --arena: the animal is brighter than the floor")
    p.add_argument("--length", type=float, default=8.0, metavar="CM", help="with --arena: of the body of the animal, without the tail")
    p.add_argument("--dark", action="store_true", help="with --pupil: the pupil is darker than the iris (an infrared lamp lights the eye)")
    p.add_argument("--contrast", type=float, help="with --pupil or --arena: of the pupil or the animal against what is around it, at least, in grey levels")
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
    cfg["tracking"].update(method="pupil" if a.pupil else "arena" if a.arena else "network", model=a.model, region=a.region, binning=a.binning, cores=a.cores,
                           pupil_points=a.pupil_points)
    cfg["tracking"]["pupil"].update(pad=a.pad, looks="dark" if a.dark else "bright", **({"min_contrast": a.contrast} if a.contrast else {}))
    cfg["tracking"]["arena"].update(looks="bright" if a.bright else "dark", length_cm=a.length, **({"width_cm": a.arena} if a.arena else {}),
                                    **({"min_contrast": a.contrast} if a.contrast else {}))
    check(cfg)
    for file in a.files:
        out = (a.out or file.parent) / f"{about_of(file).stem}_tracked.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        got = track(file, cfg["tracking"], out)
        sure = (got["points"][:, :, 2] >= cfg["tracking"]["min_likelihood"]).mean(0) if got["images"] else []
        print(f"{out}: {got['images']} images, {got['ms']:.1f} ms each; found in " +
              ", ".join(f"{100 * s:.0f} % {name}" for name, s in zip(got["parts"], sure)))


if __name__ == "__main__":
    main()
