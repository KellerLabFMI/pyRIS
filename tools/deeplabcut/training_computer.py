"""Trains the networks that pyRIS asks for. For a computer with a graphics card.

    python training_computer.py FOLDER [--once] [--network cspnext_s] [--epochs N] [--work FOLDER]

FOLDER is shared with the computers that have a behaviour camera, mostly on the NAS; the same one is entered in pyRIS. "Send for training" puts the
images there in which body parts were clicked. This program looks for them every few seconds, trains a network with them (train_clicked.py) and puts it
into the same folder, from where pyRIS fetches it. It goes on until Ctrl+C. With --once it ends when nothing is left to do, for example as a job of
a cluster.

If newer images of the same camera come during a training, it begins again with these. Several computers can look at the same folder: each one takes what
no other one is at.

It runs in the environment of DeepLabCut 3, with the packages onnx and onnxruntime added, from any folder of a copy of pyRIS. How to make one:
docs/behaviour-camera.md.
"""

import argparse
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from pyris.engine.behaviour.training import Shared, Training, sets  # noqa: E402

LOOK_S = 10.0  # between two looks into the shared folder
SAY_S = 5.0  # between two reports of how far it is
AGAIN_S = 30.0  # if the shared folder does not answer when there is something to put into it
BOTH_S = 1.0  # until it is clear which of two computers has a training that both want
EPOCH = re.compile(r"\bEpoch (\d+)/(\d+)")
NEEDED = "deeplabcut", "onnx", "onnxruntime"
CARD = """import torch
if not torch.cuda.is_available(): raise SystemExit("PyTorch finds none that it can use")
torch.ones(9, 9, device="cuda") @ torch.ones(9, 9, device="cuda")
print(torch.cuda.get_device_name(0))"""


def tell(words: str) -> None:
    print(time.strftime("[%H:%M:%S]"), words, flush=True)


class Program:
    """A program that does the training. It is one of its own, so that it gives the memory of the graphics card back, and can be ended any time."""

    def __init__(self, command: list[str], log: Path):
        self.epoch = self.epochs = 0
        self.last: deque[str] = deque(maxlen=15)  # lines
        self._child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                                       env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"})
        self._reader = threading.Thread(target=self._read, args=(log,), daemon=True)
        self._reader.start()

    def _read(self, log: Path) -> None:
        with open(log, "w", encoding="utf-8") as file:
            for line in self._child.stdout:
                file.write(line)
                file.flush()
                if line.strip():
                    self.last.append(line.strip())
                if found := EPOCH.search(line):
                    self.epoch, self.epochs = int(found[1]), int(found[2])

    def runs(self, seconds: float) -> bool:
        """Waits so long, or until it has ended."""
        self._reader.join(seconds)
        return self._reader.is_alive()

    def end(self) -> int:
        """Its exit code. If it still runs, it is ended."""
        if self._reader.is_alive():
            self._child.kill()
        code = self._child.wait()
        self._reader.join(10)
        return code


class Line:
    """To the computer with the camera. The shared folder may be away for a while; that does not end a training."""

    def __init__(self, shared: Shared, request: dict):
        self.shared, self.request, self.away = shared, request, False

    def _try(self, do):
        try:
            got = do()
        except OSError as error:
            if not self.away:
                tell(f"The shared folder does not answer: {error}")
            self.away = True
            return False, None
        if self.away:
            tell("The shared folder answers again.")
        self.away = False
        return True, got

    def say(self, state: str, **more) -> None:
        self._try(lambda: self.shared.say(self.request, state, **more))

    def insist(self, do) -> None:
        while not self._try(do)[0]:
            time.sleep(AGAIN_S)

    def newer(self) -> bool:
        """Newer images were sent."""
        return bool((got := self._try(self.shared.request)[1]) and got["id"] != self.request["id"])


def train(shared: Shared, request: dict, folder: Path, command: list[str]) -> bool:
    """Trains what was asked for, in this empty folder and with this command, and gives it back. False if it failed."""
    images, network, line = folder / "images", folder / "network.onnx", Line(shared, request)
    shutil.copytree(shared.labels.folder, images)  # so that nothing changes meanwhile, and that a slow server does not matter
    where = ["--region", *(str(int(v)) for v in request["region"])] if request.get("region") else []
    turned = ["--any-direction"] if request.get("any_direction") else []
    program = Program([*command, str(images), "--out", str(network), "--binning", str(int(request["binning"])), *where, *turned, "--work", str(folder / "deeplabcut")],
                      folder / "log.txt")
    shown = 0
    try:
        while program.runs(SAY_S):
            line.say("training", epoch=program.epoch, epochs=program.epochs)
            if line.newer():
                tell("Newer images have come. This training is ended.")
                return True
            if program.epochs and 10 * program.epoch // program.epochs > shown:
                shown = 10 * program.epoch // program.epochs
                tell(f"{10 * shown} % done")
    except KeyboardInterrupt:
        line.say("stopped")
        raise
    finally:
        code = program.end()
    if code or not network.is_file():
        words = program.last[-1] if program.last else f"it ended with {code}"
        line.insist(lambda: shared.say(request, "failed", words=words[:200]))
        tell("The training failed. The last lines of it, all of them are in " + str(folder / "log.txt") + ":\n    " + "\n    ".join(program.last))
        return False
    about = json.loads(network.with_suffix(".json").read_text(encoding="utf-8"))
    line.insist(lambda: shared.give(request, network.read_bytes(), about))
    line.insist(lambda: shared.say(request, "done", off_px=about["off_px"]))
    tell(f"Done after {about['minutes']} min. In the {about['kept_back']} images kept back the network is off by {about['off_px']} px (median): "
         + ", ".join(f"{part} {v}" for part, v in about["off_px_of"].items()))
    return True


def waiting(folder: Path, me: str) -> tuple[Shared, dict] | None:
    """What was asked for first, of all cameras."""
    if not folder.is_dir():
        raise OSError(f"{folder} cannot be reached")
    found = [(shared, request) for shared in (Shared(folder, name) for name in sets(folder)) if (request := shared.wanted(me, Training.SILENT_S))]
    return min(found, key=lambda f: f[1]["id"], default=None)


def do(shared: Shared, request: dict, me: str, work: Path, command: list[str]) -> bool:
    """False if the training failed."""
    shared.say(request, "training")
    time.sleep(BOTH_S)
    if shared.status().get("computer") != me:
        return True  # another one has begun with it in the same moment
    tell(f"{shared.folder.name}: {request.get('images')} images with {', '.join(request.get('parts', {}))}")
    (work / shared.folder.name).mkdir(parents=True, exist_ok=True)
    try:
        return train(shared, request, Path(tempfile.mkdtemp(prefix=f"{request['id']}_", dir=work / shared.folder.name)), command)
    except Exception as error:  # with these images; others may do
        traceback.print_exc()
        words = f"{type(error).__name__}: {error}"[:200]
        Line(shared, request).insist(lambda: shared.say(request, "failed", words=words))
        return False


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", type=Path)
    p.add_argument("--once", action="store_true")
    p.add_argument("--network", default="cspnext_s", help="of DeepLabCut, one without a detector. cspnext_s is the fastest")
    p.add_argument("--epochs", type=int, help="how often each image is seen; if not given, so often that it is enough")
    p.add_argument("--work", type=Path, default=Path.home() / "pyris_training", help="the projects of DeepLabCut are made and left there")
    a = p.parse_args()
    if missing := [name for name in NEEDED if importlib.util.find_spec(name) is None]:
        raise SystemExit(f"Not installed here: {', '.join(missing)}. Start this program in the environment of DeepLabCut, see docs/behaviour-camera.md.")
    if not a.folder.is_dir():
        raise SystemExit(f"The folder {a.folder} cannot be reached.")
    got = subprocess.run([sys.executable, "-c", CARD], capture_output=True, text=True, errors="replace")
    if got.returncode:
        tell(f"No graphics card can be used: {(got.stderr.strip().splitlines() or ['?'])[-1]}. The training runs on the processor, which takes many times longer.")
    else:
        tell(f"Graphics card: {got.stdout.strip()}")
    command = [sys.executable, str(HERE / "train_clicked.py"), "--network", a.network, *(["--epochs", str(a.epochs)] if a.epochs else [])]
    me, away, failed = socket.gethostname().lower(), False, False
    tell(f"Looking for images in {a.folder}. Ctrl+C ends it.")
    try:
        while True:
            try:
                found = waiting(a.folder, me)
                if found:
                    failed |= not do(*found, me, a.work.resolve(), command)
                away = False
            except OSError as error:
                if not away:
                    tell(f"The shared folder does not answer: {error}")
                away, found = True, None
            if not found:
                if a.once:
                    raise SystemExit(1 if failed or away else 0)
                time.sleep(LOOK_S)
    except KeyboardInterrupt:
        tell("Ended.")


if __name__ == "__main__":
    main()
