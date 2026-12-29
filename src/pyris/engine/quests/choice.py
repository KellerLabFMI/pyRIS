"""Networks that give one of several answers for a whole image: what a quest of the kind "Choose an answer" has taught (own.py, tools/quests/train_choice.py).

    python -m pyris.engine.quests.choice NETWORK.onnx FOLDER TABLE.csv

answers all images and videos of a folder: a line for each image, with the answer and how likely each answer is. --every N: only every Nth image of a video,
or of a file with several images. The button "Label a folder" on the page Training does the same.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
from scipy import ndimage

from .. import helpers, savefile
from . import own_making

SAY_S = 3.0  # between two reports of how far it is
SIZE = 224  # pixels of a side that the network gets


def shape_in(shape, size: int) -> list[int]:
    """Lines and pixels of an image that was made as large as fits into so many pixels."""
    return [max(1, min(size, round(n * size / max(shape)))) for n in shape]


def prepared(image: np.ndarray, size: int = SIZE, around: int = 0) -> np.ndarray:
    """[line, pixel] as the network gets it, in the training as well: size x size, 0 to 1, the whole image in the middle and black beside it, and `around` it."""
    a = np.asarray(image, np.float32)
    low, high = np.percentile(a, (0.5, 99.8))
    a = np.clip((a - low) / max(float(high - low), 1e-6), 0, 1)
    by = size / max(a.shape)
    if by < 1:  # else fine patterns would become coarse ones that are not there
        a = ndimage.gaussian_filter(a, 0.4 / by)
    shape, whole = shape_in(a.shape, size), size + 2 * around
    at = np.meshgrid(*((np.arange(m) + 0.5) * n / m - 0.5 for n, m in zip(a.shape, shape)), indexing="ij")
    out, first = np.zeros((whole, whole), np.float32), [(whole - m) // 2 for m in shape]
    out[tuple(slice(f, f + m) for f, m in zip(first, shape))] = ndimage.map_coordinates(a, at, order=1, mode="nearest")
    return out


class Network:
    def __init__(self, path, threads: int = 1):
        try:
            import onnxruntime
        except ImportError as error:
            raise RuntimeError(f"The library for networks is not installed. In the folder of pyRIS: uv sync --extra find-cells-spines ({error})") from None
        o = onnxruntime.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads, o.log_severity_level = threads, 1, 3
        try:
            self._session = onnxruntime.InferenceSession(str(path), o, providers=["CPUExecutionProvider"])
            self.choices = tuple(map(str, json.loads(self._session.get_modelmeta().custom_metadata_map["choices"])))
        except Exception as error:
            raise RuntimeError(f"{Path(path).name} is no network that chooses an answer: {error}") from None

    def likely(self, image: np.ndarray) -> np.ndarray:
        """How likely each answer is, together 1."""
        return self._session.run(None, {"image": prepared(image)[None, None]})[0][0]

    def __call__(self, image: np.ndarray) -> tuple[str, float]:
        return self.of_prepared(prepared(image))

    def of_prepared(self, image: np.ndarray) -> tuple[str, float]:
        """(answer, how likely it is) of an image that prepared() has given."""
        likely = self._session.run(None, {"image": image[None, None]})[0][0]
        return self.choices[int(likely.argmax())], float(likely.max())


def label(network, folder, table, every: int = 1, replace: bool = False, rests=helpers.recording, say=lambda words: None) -> str:
    """The table with the answers for all images in the folder, as a whole or not at all. Gives what came out, in words. ValueError: why not."""
    folder, table = Path(folder), Path(table)
    if not folder.is_dir():
        raise ValueError(f"The folder cannot be reached: {folder}")
    if table.exists() and not replace:
        raise ValueError(f"{table} is there already")
    net, found = Network(network, 4), own_making.files_in(folder)
    if not found:
        raise ValueError(f"No images were found: {folder}")
    part, n, bad, said, counts = table.with_name(table.name + ".part"), 0, [], -SAY_S, Counter()

    def cannot(words):
        bad.append(words)
        say(words)
    try:
        with open(part, "w", newline="", encoding="utf-8") as f:
            rows = csv.writer(f)
            rows.writerow(["file", "image", "answer", *net.choices])
            for k, file in enumerate(found, 1):
                for number, image in own_making.images_of(file, max(1, every), cannot):
                    if rests():
                        raise InterruptedError("This computer records")
                    likely = net.likely(image)
                    answer = net.choices[int(likely.argmax())]
                    counts[answer] += 1
                    rows.writerow([file.relative_to(folder).as_posix(), number, answer, *(f"{v:.3f}" for v in likely)])
                    n += 1
                    if time.monotonic() - said > SAY_S:
                        said = time.monotonic()
                        say(f"File {k} of {len(found)}, {n} image{'s' * (n != 1)}")
        if not n:
            raise ValueError(f"None of the files could be read. {bad[0] if bad else ''}".strip())
        savefile.replace(part, table)
    finally:
        part.unlink(missing_ok=True)
    left = f". {len(bad)} file{'s' * (len(bad) != 1)} could not be read to the end" if bad else ""
    return f"{n} image{'s' * (n != 1)} ({', '.join(f'{c}: {counts[c]}' for c in net.choices)}){left}. The table: {table}"


def main(*arguments) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("network", type=Path)
    p.add_argument("folder", type=Path)
    p.add_argument("table", type=Path)
    p.add_argument("--every", type=int, default=1)
    p.add_argument("--replace", action="store_true", help="a table that is there already")
    a = p.parse_args(arguments or None)
    if hasattr(sys.stdout, "reconfigure"):  # as in parcel.py
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from ..compression import _set_low_priority
    _set_low_priority()

    def say(words):
        print(words, flush=True)
    try:
        say(label(a.network, a.folder, a.table, a.every, a.replace, say=say))
    except (OSError, ValueError, RuntimeError) as error:
        say(str(error) or repr(error))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
