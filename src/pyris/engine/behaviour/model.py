"""The network that finds the body parts in a small image: a file made from a network trained in DeepLabCut.

tools/deeplabcut/export_model.py makes the file. It holds everything from the grey values to the places of the body parts, so that
neither DeepLabCut nor PyTorch is needed here, only ONNX Runtime:

    image  uint8 [rows x columns]  ->  pose  float [body parts x (x, y, likelihood)], in pixels of this image

and as notes in the file: bodyparts (JSON list), divisor (rows and columns must be a multiple of it), trained_on (JSON [width,
height] of the images of the training), network, and pupil (JSON list of the body parts on the edge of the pupil), if somebody told it.

It works on as many images at the same time as it may use cores. The first few have threads that help them, so that their points are known soon. If
the images come faster than that, the others get one thread each: then none of the cores waits for another, and a third more images are found in
the same time (cspnext_s and resnet_50 with 14 cores).
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import numpy as np

from ..config import REPO_ROOT
from .frames import MOST_PARTS
from .settings import EXAMPLE, present

MISSING = "ONNX Runtime is not installed. In the folder of pyRIS: uv sync --extra behaviour-camera"
KEPT = 2  # cores that are left to the camera and to all other programs


def cores_for(wanted: int, cameras: int = 1) -> int:
    """0: as many as this computer has to spare, shared by the trackings of all its behaviour cameras. The tracking has a low priority, so others get a core at
    once if they need it."""
    return wanted or max(1, ((os.cpu_count() or 1) - KEPT) // cameras)


class PoseModel:
    def __init__(self, path: str, cores: int = 2):
        """path: a relative one starts at the folder of pyRIS, as in settings.NETWORKS. cores: of the processor that it may use at a time, see
        cores_for."""
        try:
            import onnxruntime
        except ImportError as error:
            raise RuntimeError(f"{MISSING} ({error})") from None
        file = Path(__file__).with_name("example.onnx") if path == EXAMPLE else REPO_ROOT / present(path)
        if not file.is_file():
            raise RuntimeError(f"There is no file {file}.")
        self.at_a_time = cores = cores_for(cores)  # images that it works on at the same time, each in the thread that calls find()
        self._few = cores - cores // 2  # so many of them share the helping threads
        self._at_work, self._lock = 0, threading.Lock()

        def session(threads: int):
            o = onnxruntime.SessionOptions()
            o.intra_op_num_threads, o.inter_op_num_threads, o.log_severity_level = threads, 1, 3
            o.add_session_config_entry("session.intra_op.allow_spinning", "0")  # waiting threads give the processor to other programs
            return onnxruntime.InferenceSession(str(file), o, providers=["CPUExecutionProvider"])
        try:
            self._helped = session(1 + cores // 2)  # the thread that calls find(), and those that help
            self._alone = session(1) if cores > 1 else self._helped
            notes = self._helped.get_modelmeta().custom_metadata_map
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
        """[body parts x (x, y, likelihood)] in pixels of this small image. Several threads may call it at the same time."""
        d = self._divisor
        h, w = image.shape
        if h % d or w % d:
            image = np.pad(image, ((0, -h % d), (0, -w % d)))
        elif not image.flags.c_contiguous:
            image = np.ascontiguousarray(image)
        with self._lock:
            self._at_work += 1
            session = self._helped if self._at_work <= self._few else self._alone
        try:
            return session.run(None, {"image": image})[0]
        finally:
            with self._lock:
                self._at_work -= 1
