"""Networks that give one of several answers for a whole image: what a quest of the kind "Choose an answer" has taught (own.py, tools/quests/train_choice.py).

    python -m pyris.engine.quests.choice NETWORK.onnx FOLDER TABLE.csv

answers all images and videos of a folder: a line for each image, with the answer and how likely each answer is. --every N: only every Nth image of a video.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import numpy as np
from scipy import ndimage

SIZE = 224  # pixels of a side that the network gets


def prepared(image: np.ndarray) -> np.ndarray:
    """[line, pixel] as the network gets it, in the training as well: SIZE x SIZE, 0 to 1, the whole image in the middle and black beside it."""
    a = np.asarray(image, np.float32)
    low, high = np.percentile(a, (0.5, 99.8))
    a = np.clip((a - low) / max(float(high - low), 1e-6), 0, 1)
    by = SIZE / max(a.shape)
    if by < 1:  # else fine patterns would become coarse ones that are not there
        a = ndimage.gaussian_filter(a, 0.4 / by)
    shape = [max(1, min(SIZE, round(n * by))) for n in a.shape]
    at = np.meshgrid(*((np.arange(m) + 0.5) * n / m - 0.5 for n, m in zip(a.shape, shape)), indexing="ij")
    out, first = np.zeros((SIZE, SIZE), np.float32), [(SIZE - m) // 2 for m in shape]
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


def main(arguments=None) -> None:
    from . import own_making
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("network", type=Path)
    p.add_argument("folder", type=Path)
    p.add_argument("table", type=Path)
    p.add_argument("--every", type=int, default=1)
    a = p.parse_args(arguments)
    if a.table.exists():
        p.error(f"{a.table} is there already")
    network, n = Network(a.network, 4), 0
    with open(a.table, "x", newline="", encoding="utf-8") as f:
        table = csv.writer(f)
        table.writerow(["file", "image", "answer", *network.choices])
        for file, k, image in own_making.everything_in(a.folder, max(1, a.every)):
            likely = network.likely(image)
            table.writerow([file.relative_to(a.folder).as_posix(), k, network.choices[int(likely.argmax())], *(f"{v:.3f}" for v in likely)])
            n += 1
    print(f"{n} images: {a.table}")


if __name__ == "__main__":
    main()
