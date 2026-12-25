"""Motion JPEG in .avi: the images of a recording in about a tenth of the space, with small losses (docs/behaviour-camera.md says how small).

Every image is a JPEG of its own. So any one can be read without the others, writing takes about 2 ms, and of a recording that was cut off
everything up to then can be read. DeepLabCut, MATLAB, ImageJ and every player read these files.

A video has no times, only a rate. When each image was taken is in <name>_eye_times.csv, one line per image of the video:
    saved     which one in the video, from 0
    image     which one of the recording, from 0. The same as saved, if all images are saved
    ms        since the start signal rose
    clock_ms  on the clock of this program, as in an .eye file

    uv run --extra behaviour python -m pyris.engine.behaviour.video S1-T350000_eye.avi --to-eye   makes S1-T350000.eye of it, for programs that read only that
    uv run --extra behaviour python -m pyris.engine.behaviour.video S1-T350000_eye.avi --repair   a copy with an index, if the program had ended in the middle
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from fractions import Fraction
from pathlib import Path

import numpy as np

from .eyefile import EyeWriter, _File, read_eye
from .settings import least_likelihood

MISSING = "The library for videos is not installed. In the folder of pyRIS: uv sync --extra behaviour. Or save the images uncompressed (.eye)."
RATE = 30.0  # said in a video whose camera has only just started. The times are in the .csv


def library():
    """PyAV, that is FFmpeg. RuntimeError if it is not there."""
    try:
        import av
    except ImportError as error:
        raise RuntimeError(f"{MISSING} ({error})") from None
    return av


class AviWriter:
    """The images in a video and their times beside it. Both are safe up to the last image if this program ends unexpectedly."""

    def __init__(self, path, times, rate: float = RATE, quality: int = 2):
        """times: the .csv file. quality: of the JPEG images, 1 is the best, 31 the smallest."""
        self._av = library()
        self.images = 0
        self._rate, self._quality = Fraction(rate or RATE).limit_denominator(1000), str(int(quality))
        self._file = _File(path)
        try:
            self._times = _File(times)
        except OSError:
            self._file.close()
            self._file.path.unlink()  # nothing is in it
            raise
        self._times._put(b"saved,image,ms,clock_ms\r\n")
        self._video = None

    @property
    def bytes(self) -> int:
        return self._file._file.tell()

    def _open(self, h: int, w: int) -> None:
        self._shape = h, w
        H, W = h + h % 2, w + w % 2  # the format wants even numbers: a last row or column is there twice then
        self._planes = np.full((H * 3 // 2, W), 128, np.uint8)  # brightness, and below it the colours: none
        self._video = self._av.open(self._file._file, "w", format="avi", options={"flush_packets": "1"})
        self._stream = s = self._video.add_stream("mjpeg", rate=self._rate, options={"qmin": self._quality, "qmax": self._quality})
        c = s.codec_context
        c.width, c.height, c.pix_fmt, c.color_range, c.thread_count = W, H, "yuvj420p", 2, 1  # 2: grey values from 0 to 255, not 16 to 235

    def write(self, image: np.ndarray, ms: float, clock_ms: float, index: int) -> None:
        if image.dtype != np.uint8 or image.ndim != 2:
            raise ValueError(f"{image.dtype} {image.shape} is not an image of the behaviour camera")
        if self._video is None:
            self._open(*image.shape)
        if image.shape != self._shape:
            raise ValueError("The size of the images has changed")
        h, w = image.shape
        self._planes[:h, :w] = image
        if w % 2:
            self._planes[:h, w] = image[:, -1]
        if h % 2:
            self._planes[h, :] = self._planes[h - 1, :]
        frame = self._av.VideoFrame.from_ndarray(self._planes, format="yuvj420p")
        frame.pts = self.images
        try:
            self._video.mux(self._stream.encode(frame))
        except self._av.FFmpegError as error:
            raise OSError(str(error)) from error
        self._file._put()  # to Windows at once
        self._times._put(f"{self.images},{index},{ms:.3f},{clock_ms:.3f}\r\n".encode())
        self.images += 1

    def close(self) -> None:
        try:
            if self._video is not None:
                video, self._video = self._video, None
                try:
                    video.mux(self._stream.encode(None))
                finally:
                    video.close()
        except self._av.FFmpegError as error:
            raise OSError(str(error)) from error
        finally:
            try:
                self._file.close()
            finally:
                self._times.close()


def _whole(packet) -> bool:
    """Is it an image? The last one of a file that was cut off may not have its end."""
    return packet.size > 0 and bytes(packet).rstrip(b"\0").endswith(b"\xff\xd9")


class AviImages:
    """The images of a video like an array: len(), shape and [n], uint8 [rows x columns]. Fast one after the other."""

    def __init__(self, path):
        self._av, self.path = library(), Path(path)
        try:
            self._video = self._av.open(str(path))
            self._stream = self._video.streams.video[0]
        except (self._av.FFmpegError, IndexError) as error:
            raise ValueError(f"{self.path.name} cannot be read as a video: {error}") from None
        self._stream.codec_context.thread_count = 1
        self.rate = float(self._stream.average_rate or RATE)
        self._decoded, self._next = None, 0
        count = self._stream.frames
        if not count:  # without an index: the program ended in the middle
            count = sum(_whole(p) for p in self._video.demux(self._stream))
            self._video.seek(0, stream=self._stream)
        self.shape = count, self._stream.codec_context.height, self._stream.codec_context.width

    def __len__(self) -> int:
        return self.shape[0]

    def __getitem__(self, n: int) -> np.ndarray:
        n = range(len(self))[n]
        if n != self._next or self._decoded is None:
            self._video.seek(max(0, n), stream=self._stream, backward=True) if n else self._video.seek(0, stream=self._stream)
            self._decoded = self._video.decode(self._stream)
        while True:
            frame = next(self._decoded, None)
            if frame is None:
                raise IndexError(f"{self.path.name} has no image {n}")
            if frame.pts is None or frame.pts >= n:
                break
        self._next = n + 1
        _, h, w = self.shape
        if frame.format.name.startswith(("yuvj", "gray")) or frame.format.name.startswith("yuv4") and frame.color_range == 2:
            plane = frame.planes[0]  # the brightness as it is
            return np.frombuffer(plane, np.uint8).reshape(-1, plane.line_size)[:h, :w].copy()
        return frame.to_ndarray(format="gray")[:h, :w].copy()

    def close(self) -> None:
        self._video.close()


def times_of(path) -> Path:
    """The .csv file with the times of the images of a video."""
    path = Path(path)
    return path.with_name(f"{path.stem}_times.csv")


def read_images(path) -> tuple[np.ndarray, np.ndarray]:
    """(times [images x (ms, clock_ms)], images) of an .eye file or a video, for whatever goes through recorded images. A video that pyRIS did not
    make has no file with times: then they come from its rate."""
    path = Path(path)
    if path.suffix.lower() != ".avi":
        meta, images = read_eye(path)
        return meta[:, :2], images
    images = AviImages(path)
    if not times_of(path).is_file():
        return np.repeat(1000 * np.arange(len(images))[:, None] / images.rate, 2, 1), images
    with open(times_of(path), newline="", encoding="utf-8") as f:
        times = np.array([(float(line["ms"]), float(line["clock_ms"])) for line in csv.DictReader(f) if line["clock_ms"]]).reshape(-1, 2)
    n = min(len(times), len(images))  # not the same if the program ended between the two
    w, h = _about(path).get("image_size") or images.shape[:0:-1]  # those of a video are always even
    images.shape = n, int(h), int(w)
    return times[:n], images


def _about(path: Path) -> dict:
    """The .json of the recording that a video belongs to. Empty if there is none."""
    try:
        about = json.loads(path.with_name(f"{path.stem}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return about if isinstance(about, dict) else {}


def _places(path: Path, images: int) -> np.ndarray:
    """[images x (x, y of the whisker pad, x, y, radius of the pupil)] as in an .eye file (eyefile.py), from the points that were saved with a video.
    -1: not found, or not followed."""
    places, points, about = np.full((images, 5), -1.0), path.with_name(f"{path.stem}_points.csv"), _about(path)
    tracking = about.get("tracking") or {}
    if not tracking.get("settings") or not points.is_file():
        return places
    x0, y0 = (about["saved"]["region"] or (0, 0))[:2]
    least = {part: least_likelihood(tracking["settings"], part, tracking.get("clicked", ())) for part in ("pupil", "whisker_pad")}

    def place(line, part):
        x, y, sure = (float(line.get(f"{part}_{what}") or "nan") for what in ("x", "y", "likelihood"))
        return (x, y) if x == x and sure >= least[part] else None
    with open(points, newline="", encoding="utf-8") as f:
        for line in csv.DictReader(f):
            if not line["saved"] or int(line["saved"]) >= images:
                continue
            at = places[int(line["saved"])]
            if pad := place(line, "whisker_pad"):
                at[:2] = pad
            if pupil := place(line, "pupil"):
                at[2:] = pupil[0] - x0, pupil[1] - y0, float(line.get("pupil_diameter") or -2) / 2
    return places


def to_eye(path, out=None) -> Path:
    """The images of a video as an .eye file, as they are in the video: the losses stay. With the places of pupil and whisker pad, for programs that take
    them from there."""
    path = Path(path)
    name = re.fullmatch(r"(.+)_([A-Za-z0-9]+)", path.stem)
    out = Path(out) if out else path.with_name(f"{name[1]}.{name[2]}" if name else f"{path.stem}.eye")
    times, images = read_images(path)
    places = _places(path, len(images))
    writer = EyeWriter(out)
    try:
        for n, at in enumerate(places):
            writer.write(images[n], *times[n], pad=at[:2], pupil=at[2:])
    finally:
        writer.close()
        images.close()
    return out


def repair(path) -> Path:
    """A copy with an index, <name>_repaired.avi, of a video that was cut off. The images are the same, bit for bit; the original stays."""
    av, path = library(), Path(path)
    out = path.with_name(f"{path.stem}_repaired.avi")
    with av.open(str(path)) as old, open(out, "xb") as file, av.open(file, "w", format="avi") as new:
        stream = old.streams.video[0]
        copy = new.add_stream_from_template(stream)
        n = 0
        for packet in old.demux(stream):
            if not _whole(packet):
                continue
            packet.stream, packet.pts, packet.dts = copy, n, n
            packet.time_base = 1 / stream.average_rate
            new.mux(packet)
            n += 1
    return out


def main(arguments=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", type=Path, nargs="+")
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--to-eye", action="store_true")
    what.add_argument("--repair", action="store_true")
    a = p.parse_args(arguments)
    for file in a.files:
        out = to_eye(file) if a.to_eye else repair(file)
        print(f"{out}: {len(read_images(out)[1])} images")


if __name__ == "__main__":
    main()
