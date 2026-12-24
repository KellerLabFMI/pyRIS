"""Makes a video for DeepLabCut out of recordings of the behaviour camera (.eye), in the size in which the network sees them live.

    python eye_to_video.py S1-T350000.eye [more.eye ...] [--binning 2] [--region X Y WIDTH HEIGHT] [--out FOLDER]

Region and binning are those of the recording (its _eye.json) if they are not given. A network works best on images like those that it was
trained with, so train and track with the same two. The video is an .avi without losses (FFV1), which DeepLabCut reads.

Runs in the environment of DeepLabCut, from any folder of a copy of pyRIS.
"""

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/pyris/engine/behaviour"))
from eyefile import read_eye  # noqa: E402
from small import part_of, small  # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", type=Path, nargs="+")
    p.add_argument("--binning", type=int)
    p.add_argument("--region", type=int, nargs=4)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    for file in a.files:
        meta, images = read_eye(file)
        about = file.with_name(f"{file.stem}_{file.suffix[1:]}.json")
        live = json.loads(about.read_text(encoding="utf-8")).get("tracking", {}).get("settings", {}) if about.exists() else {}
        region = a.region or live.get("region")
        binning = a.binning or live.get("binning") or 1
        h, w = images.shape[1:]
        _, _, columns, rows = part_of(region, w, h, binning)
        rate = 1000 * (len(meta) - 1) / (meta[-1, 1] - meta[0, 1]) if len(meta) > 1 else 30.0
        out = (a.out or file.parent) / f"{file.stem}_{columns // binning}x{rows // binning}.avi"
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists():
            print(f"{out} exists already, it was not touched")
            continue
        video = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"FFV1"), round(rate, 3), (columns // binning, rows // binning), isColor=False)
        if not video.isOpened():
            raise SystemExit(f"{out} cannot be written")
        for image in images:
            video.write(np.ascontiguousarray(small(image, region, binning)))
        video.release()
        print(f"{out}: {len(images)} images of {columns // binning} x {rows // binning}, {rate:.1f} per second, binning {binning}, region {region or 'whole image'}")


if __name__ == "__main__":
    main()
