"""The network that finds the body parts in a small image: a file made from a network trained in DeepLabCut.

tools/deeplabcut/export_model.py makes the file. It holds everything from the grey values to the places of the body parts, so that
neither DeepLabCut nor PyTorch is needed here, only ONNX Runtime:

    image  uint8 [rows x columns]  ->  pose  float [body parts x (x, y, likelihood)], in pixels of this image

and as notes in the file: bodyparts (JSON list), divisor (rows and columns must be a multiple of it), trained_on (JSON [width,
height] of the images of the training), network, and pupil (JSON list of the body parts on the edge of the pupil), if somebody told it.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .frames import MOST_PARTS
from .settings import EXAMPLE

MISSING = "ONNX Runtime is not installed. In the folder of pyRIS: uv sync --extra behaviour"


class PoseModel:
    def __init__(self, path: str, threads: int = 2):
        try:
            import onnxruntime
        except ImportError as error:
            raise RuntimeError(f"{MISSING} ({error})") from None
        file = Path(__file__).with_name("example.onnx") if path == EXAMPLE else Path(path)
        if not file.is_file():
            raise RuntimeError(f"There is no file {file}.")
        o = onnxruntime.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads = threads, 1
        o.add_session_config_entry("session.intra_op.allow_spinning", "0")  # waiting threads give the processor to other programs
        o.log_severity_level = 3
        try:
            self._session = onnxruntime.InferenceSession(str(file), o, providers=["CPUExecutionProvider"])
            notes = self._session.get_modelmeta().custom_metadata_map
            self.parts = [str(p) for p in json.loads(notes["bodyparts"])]
        except Exception as error:
            raise RuntimeError(f"{file.name} cannot be used. It has to be made with tools/deeplabcut/export_model.py: {error}") from None
        if not 1 <= len(self.parts) <= MOST_PARTS:
            raise RuntimeError(f"{file.name} has {len(self.parts)} body parts. Between 1 and {MOST_PARTS} can be followed.")
        self.name = file.name
        self.network = notes.get("network", "")
        self.trained_on = json.loads(notes.get("trained_on", "null"))  # [width, height]
        self.pupil_points: list[str] | None = json.loads(notes.get("pupil", "null"))
        self._divisor = int(notes.get("divisor", 1))

    def find(self, image: np.ndarray) -> np.ndarray:
        """[body parts x (x, y, likelihood)] in pixels of this small image."""
        d = self._divisor
        h, w = image.shape
        if h % d or w % d:
            image = np.pad(image, ((0, -h % d), (0, -w % d)))
        elif not image.flags.c_contiguous:
            image = np.ascontiguousarray(image)
        return self._session.run(None, {"image": image})[0]
