"""Makes videos for the training in DeepLabCut out of recordings of the behaviour camera, in the size in which the network sees them live.

    python training_video.py S1-T350000_eye.avi [S1-T350001.eye ...] [--binning 2] [--region X Y WIDTH HEIGHT] [--out FOLDER]

A network works best on images like those that it was trained with, so train and track with the same binning and region. If they are not given,
they are those that the recording was tracked with (its .json). The new video has no further losses (FFV1 in .avi); DeepLabCut reads it.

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


def read(file: Path) -> tuple:
    """(images per second, (rows, columns), the images one after the other, what its .json says)"""
    video = file.suffix.lower() == ".avi"
    about = file.with_name(f"{file.stem}.json" if video else f"{file.stem}_{file.suffix[1:]}.json")
    about = json.loads(about.read_text(encoding="utf-8")) if about.exists() else {}
    if not video:
        meta, images = read_eye(file)
        return 1000 * (len(meta) - 1) / (meta[-1, 1] - meta[0, 1]) if len(meta) > 1 else 30.0, images.shape[1:], images, about
    source = cv2.VideoCapture(str(file))
    if not source.isOpened():
        raise SystemExit(f"{file} cannot be read")
    w, h = about.get("image_size") or (int(source.get(cv2.CAP_PROP_FRAME_WIDTH)), int(source.get(cv2.CAP_PROP_FRAME_HEIGHT)))

    def images():
        while (got := source.read())[0]:
            yield got[1][:h, :w, 0]
    return about.get("images_per_s") or source.get(cv2.CAP_PROP_FPS), (h, w), images(), about


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", type=Path, nargs="+")
    p.add_argument("--binning", type=int)
    p.add_argument("--region", type=int, nargs=4)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    for file in a.files:
        rate, (h, w), images, about = read(file)
        live = about.get("tracking", {}).get("settings", {})
        region = a.region or live.get("region")
        binning = a.binning or live.get("binning") or 1
        _, _, columns, rows = part_of(region, w, h, binning)
        out = (a.out or file.parent) / f"{file.stem}_{columns // binning}x{rows // binning}.avi"
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists():
            print(f"{out} exists already, it was not touched")
            continue
        video = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"FFV1"), round(rate, 3), (columns // binning, rows // binning), isColor=False)
        if not video.isOpened():
            raise SystemExit(f"{out} cannot be written")
        n = 0
        for image in images:
            video.write(np.ascontiguousarray(small(image, region, binning)))
            n += 1
        video.release()
        print(f"{out}: {n} images of {columns // binning} x {rows // binning}, {rate:.1f} per second, binning {binning}, region {region or 'whole image'}")


if __name__ == "__main__":
    main()
