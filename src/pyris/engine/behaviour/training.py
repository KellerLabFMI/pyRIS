"""A network is trained on another computer, one with a graphics card. The two computers only share a folder, usually on the NAS:

    <folder>/<set>/images/        the images with the places of the body parts, in the form of DeepLabCut, see labels.py
    <folder>/<set>/request.json   written last by pyRIS: what is to be trained
    <folder>/<set>/status.json    written by the computer that trains: how far it is
    <folder>/<set>/networks/      what came out: <id>.onnx, and <id>.json with how good it is

A set is one view of one setup, like rig4-2p-aux_eye. Neither computer waits for the other: if one is switched off, the files stay there until it
runs again. The program on the other computer is tools/deeplabcut/training_computer.py; it uses this file, so only the standard library is
imported here.

Files are written as a whole or not at all (savefile.py). Here everything that touches the shared folder runs in a thread of its own, because a
server that does not answer can hold up a program for a long time.
"""

from __future__ import annotations

import json
import queue
import re
import socket
import threading
import time
from pathlib import Path

from .. import savefile
from .labels import TABLE, Labels

IMAGES, REQUEST, STATUS, NETWORKS = "images", "request.json", "status.json", "networks"


def _read(file: Path) -> dict:
    """An empty dict if there is none, or if it is being written now."""
    try:
        got = json.loads(file.read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def _write(file: Path, what: dict) -> None:
    savefile.write_bytes(file, json.dumps(what, indent=1).encode())


class Shared:
    """One set in the shared folder, for both computers. Every method may take long, or raise OSError."""

    def __init__(self, folder, name: str):
        self.top = Path(folder)
        self.folder = self.top / name
        self.labels = Labels(self.folder / IMAGES)

    # ------------------------------------------------------------------ the computer with the camera
    def send(self, labels: Labels, how: dict) -> dict:
        """All images that were clicked, and that a network is wanted. Gives the request."""
        if not self.top.is_dir():
            raise OSError(f"The folder {self.top} cannot be reached.")
        points = {file: at for file, at in labels.read().items() if at}
        there = {f.name for f in self.labels.folder.glob("*.png")} if self.labels.folder.is_dir() else set()
        for file in points:
            if file not in there:
                savefile.write_bytes(self.labels.folder / file, (labels.folder / file).read_bytes())
        savefile.write_bytes(self.labels.folder / TABLE, (labels.folder / TABLE).read_bytes())
        count: dict[str, int] = {}
        for at in points.values():
            for part in at:
                count[part] = count.get(part, 0) + 1
        now = time.strftime("%Y-%m-%d_%H%M%S")
        request = {"id": now, "by": socket.gethostname().lower(), "images": len(points), "parts": count, **how}
        _write(self.folder / REQUEST, request)
        return request

    def newest(self) -> dict:
        """The newest network: what is in its .json, and file. An empty dict if there is none."""
        folder = self.folder / NETWORKS
        done = sorted(folder.glob("*.json"), key=lambda f: f.name) if folder.is_dir() else []
        for about in reversed(done):
            told, file = _read(about), about.with_suffix(".onnx")
            if told and file.is_file():
                return {**told, "file": str(file)}
        return {}

    # ------------------------------------------------------------------ the computer that trains
    def wanted(self, me: str, patience_s: float) -> dict:
        """The request, if nobody has done it or is at it. A computer that has been silent for longer than patience_s has given up."""
        request, status = self.request(), self.status()
        if request and status.get("id") == request["id"]:
            state, at_it = status.get("state"), status.get("computer") != me
            if state in ("done", "failed") or state == "training" and at_it and time.time() - (self.folder / STATUS).stat().st_mtime < patience_s:
                return {}
        return request

    def say(self, request: dict, state: str, **more) -> None:
        """state: training | stopped (somebody has ended it, any computer may take it) | done | failed. more: epoch, epochs, off_px, words"""
        _write(self.folder / STATUS, {"id": request["id"], "state": state, "computer": socket.gethostname().lower(), "count": time.monotonic(), **more})

    def give(self, request: dict, network: bytes, about: dict) -> None:
        """The network that came out. Its .json comes last: from then on the other computer sees it."""
        file = self.folder / NETWORKS / f"{request['id']}.onnx"
        savefile.write_bytes(file, network)
        _write(file.with_suffix(".json"), {**{k: v for k, v in request.items() if k != "by"}, **about})

    # ------------------------------------------------------------------ both
    def request(self) -> dict:
        got = _read(self.folder / REQUEST)
        return got if re.fullmatch(r"[\w-]+", str(got.get("id", ""))) else {}  # files get this name

    def status(self) -> dict:
        return _read(self.folder / STATUS)


def sets(folder) -> list[str]:
    """The sets in a shared folder for which a network was asked."""
    return sorted(f.parent.name for f in Path(folder).glob(f"*/{REQUEST}"))


def set_name(cfg: dict) -> str:
    """Of the view that this setup records now. The camera that is a part of a setup (rigs/<setup>/behaviour) has the name of the setup."""
    folder = Path(cfg.get("_path") or "behaviour-camera/rig.yaml").resolve().parent
    setup = folder.parent if (folder.parent / "rig.yaml").exists() else folder
    return re.sub(r"[^\w-]+", "-", f"{setup.name}_{cfg['save']['ending']}")


class Training:
    """What the window shows about the other computer, and what is sent there and fetched from there."""
    LOOK_S = 10.0
    SILENT_S = 900.0  # the other computer says something after every epoch
    HANGS_S = 20.0

    def __init__(self, say):
        """say(text, level): into the log"""
        self._say = say
        self.shared: Shared | None = None
        self.network: dict = {}  # the newest one in the shared folder
        self.fetched: tuple[dict, Path] | None = None  # (about it, the copy on this computer)
        self._request, self._status = {}, {}
        self._changed = 0.0  # when the status was last another one
        self._doing, self._since, self._error = "", 0.0, ""
        self._tasks: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._over = False

    def use(self, folder: str, name: str) -> None:
        """folder: the shared one, or nothing."""
        new = Shared(folder, name) if str(folder).strip() else None
        if (new and new.folder) == (self.shared and self.shared.folder):
            return
        self.shared, self.network, self._request, self._status, self._error = new, {}, {}, {}, ""
        if new is not None and (self._thread is None or not self._thread.is_alive()):
            self._thread = threading.Thread(target=self._work, name="training folder", daemon=True)
            self._thread.start()
        self._tasks.put(None)  # look now

    def close(self) -> None:
        self._over = True
        self._tasks.put(None)

    def send(self, labels: Labels, how: dict) -> None:
        if self.shared is None:
            raise ValueError("Enter the folder that this computer shares with the one that trains.")
        shared = self.shared

        def task():
            request = shared.send(labels, how)
            self._say(f"{request['images']} images with {len(request['parts'])} body parts were sent for the training.", "INFO")
        self._tasks.put(("Sending the images", task))

    def fetch(self, folder: Path) -> None:
        """Copies the newest network to this computer, where it is safe from a server that is away. Then it is in `fetched`."""
        about = self.network
        if not about:
            raise ValueError("There is no new network.")

        def task():
            self.fetched = about, savefile.write_bytes(folder / self.name_here(about), Path(about["file"]).read_bytes())
        self._tasks.put(("Copying the network", task))

    @staticmethod
    def name_here(about: dict) -> str:
        """Of the copy of a network: with the name of its set."""
        file = Path(about["file"])
        return f"{file.parents[1].name}_{file.name}"

    def _work(self) -> None:
        while not self._over:
            try:
                task = self._tasks.get(timeout=self.LOOK_S)
            except queue.Empty:
                task = None
            shared = self.shared
            if self._over or shared is None:
                continue
            words, do = task or ("", lambda: None)
            self._doing, self._since = words, time.monotonic()
            try:
                do()
                self._look(shared)
                self._error = ""
            except (OSError, ValueError) as error:
                if words or not self._error:
                    self._say(f"Training folder: {error}", "ERROR" if words else "WARN")
                self._error = str(error)
            finally:
                self._since, self._doing = 0.0, ""

    def _look(self, shared: Shared) -> None:
        if not shared.top.is_dir():
            raise OSError(f"The folder {shared.top} cannot be reached.")
        request, status, network = shared.request(), shared.status(), shared.newest()
        if shared is not self.shared:
            return  # another one was chosen meanwhile
        if (request, status) != (self._request, self._status):
            self._changed = time.monotonic()
        self._request, self._status, self.network = request, status, network

    def state(self) -> tuple[str, str]:
        """(status kind, words) for the window."""
        since, request, status = self._since, self._request, self._status
        if self.shared is None:
            return "idle", "No shared folder is set"
        if since and time.monotonic() - since > self.HANGS_S:
            return "warning", "The shared folder does not answer"
        if self._doing:
            return "busy", self._doing
        if self._error:
            return "error", self._error
        if not request:
            return "idle", "Nothing was sent yet"
        what = f"{request.get('images', 0)} images"
        if status.get("id") != request["id"] or status["state"] == "stopped":
            return "busy", f"{what} are waiting for the computer that trains"
        if status["state"] == "failed":
            return "error", f"The training failed: {status.get('words', '')}"
        if status["state"] == "done":
            return "ok", f"Trained with {what}"
        if time.monotonic() - self._changed > self.SILENT_S:
            return "warning", f"The computer that trains has said nothing for {(time.monotonic() - self._changed) / 60:.0f} min"
        epoch, epochs = status.get("epoch", 0), status.get("epochs", 0)
        return "active", f"Training with {what}" + (f", {100 * epoch / epochs:.0f} % done" if epochs else "")
