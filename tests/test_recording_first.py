"""Nothing may cost a recording its frames: slow disks, compression, Python's memory search, needless modules."""

import copy
import gc
import json
import queue
import subprocess
import sys
import threading
import time
import types

import numpy as np
import pytest

from pyris.engine import compression, recorder, workers
from pyris.engine.camera import Camera
from pyris.engine.config import DEFAULTS, complete, load_config
from pyris.engine.engine import Engine
from pyris.engine.widfile import WidReader, WidWriter


class FakeCamera(Camera):
    """Delivers its frames at once; the disk is what takes the time."""
    frame_shape = (8, 8)
    gc_was_on = None
    frame_time_s = values = None
    cfg = {"sensor": {}}

    def __init__(self, n):
        self.n, self.i = n, 0

    def configure(self, *a): ...

    def start(self): ...

    def stop(self): ...

    def close(self): ...

    def cool(self):
        return {}

    def backlog(self):
        return 0

    def read(self, timeout_s=0.5):
        FakeCamera.gc_was_on = gc.isenabled()
        if self.i == self.n:
            return None
        self.i += 1
        return np.full(self.frame_shape, self.i, np.uint16), self.i


@pytest.fixture
def slow_disk(monkeypatch):
    write = WidWriter.write

    def slow(self, frame):
        time.sleep(0.01)
        write(self, frame)
    monkeypatch.setattr(recorder.WidWriter, "write", slow)


def test_a_camera_that_still_writes_says_so_and_loses_nothing(tmp_path, slow_disk, monkeypatch):
    cmd, status, n = queue.Queue(), queue.Queue(), 150
    monkeypatch.setattr("pyris.drivers.connect", lambda *a, **k: (FakeCamera(n), {"model": "fake"}, ""))
    preview = workers.Preview(None, 64, create=True)
    part = {"index": 0, "lost_file": str(tmp_path / "lost.txt"), "outputs": [{"wid": str(tmp_path / "a.wid"), "wii": str(tmp_path / "a.wii"),
                                     "frames_csv": str(tmp_path / "a.csv")}]}
    cmd.put(("start", {"roi": [0, 0, 8, 8], "binning": 1, "exposure_s": 0.01, "mode": "external", "fps": 100,
                       "record": {"part": part, "frames_per_file": n, "n_frames": n, "frames_per_channel": n}}))
    cmd.put(("quit",))
    workers.camera_worker({}, 0, cmd, status, preview.name, 64)
    preview.close(unlink=True)
    got = list(status.queue)
    written = [d["written"] for _, kind, d in got if kind == "progress"]
    assert len(written) >= 4 and written == sorted(written)  # 1.5 s of writing after the last frame has come
    assert next(d for _, kind, d in got if kind == "record_done")["written"] == n == len(WidReader(tmp_path / "a.wid"))
    assert FakeCamera.gc_was_on is False and gc.isenabled()


def test_stop_waits_for_a_camera_that_writes_but_not_for_a_silent_one():
    class Alive:
        is_alive = staticmethod(lambda: True)
    e = Engine.__new__(Engine)
    now = time.time()
    e.cfg = complete(copy.deepcopy(DEFAULTS))
    e.board_proc, e.cam_proc = Alive, {0: Alive, 1: Alive}
    e.messages, e.log, e.state = [], [], "calibrating"
    e.cam_progress = [{"time": now}, {"time": now - 30}]
    e.job = {"kind": "calibration", "cams": [0, 1], "stop_requested": now - 30, "board_done": {}}
    e._check_job()
    assert set(e.job["results"]) == {1} and "Camera 1 did not answer Stop" in e.messages[-1]


def test_compression_leaves_the_disk_alone_while_frames_wait(tmp_path):
    w = WidWriter(tmp_path / "a.wid")
    for i in range(20):
        w.write(np.full((8, 8), i, np.uint16))
    w.close()
    (tmp_path / "a.wid.done").touch()

    class Hold:
        value = time.time() + 1.0
    jobs = queue.Queue()
    jobs.put(str(tmp_path / "a.wid"))
    jobs.put(None)
    t = threading.Thread(target=compression.online_queue, args=(jobs, "zstd", 1, False, None, Hold))
    t.start()
    while not (tmp_path / "a.h5").exists() and t.is_alive():
        time.sleep(0.01)
    assert time.time() >= Hold.value  # not a fixed wait: on a busy computer that can end after the hold
    t.join(20)
    assert compression.verify(tmp_path / "a.wid", tmp_path / "a.h5")


def test_the_queue_in_memory_is_never_larger_than_4_gb():
    assert 0 < workers._queue_bytes() <= 4e9


@pytest.mark.parametrize("free_gb, frames", [(5.3, 94), (112, 2000), (0.1, 16)])
def test_the_images_in_the_camera_driver_leave_memory_for_the_rest(monkeypatch, free_gb, frames):
    from pyris.drivers.camera import pco
    monkeypatch.setattr(pco, "share_of_memory", lambda: 0.15 * free_gb * 1e9)
    cam = pco.PcoCamera(load_config(), 0)
    cam.roi, cam.binning = [0, 0, 2048, 2048], 1
    asked = []
    cam.cam = types.SimpleNamespace(record=lambda number_of_images, mode: asked.append(number_of_images))
    cam.start()
    assert asked == [frames]


LOADED = """
import json, os, sys
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6 import QtWidgets
from labstyle import apply_style
from pyris.engine.config import load_config, REPO_ROOT
from pyris.engine import notes, nwb
from pyris.engine.engine import Engine
from pyris.gui.main_window import MainWindow
if __name__ == "__main__":
    app = QtWidgets.QApplication([])
    apply_style(app)
    cfg = load_config(REPO_ROOT / "rigs" / sys.argv[1] / "rig.yaml")
    cfg.update(_simulate=True)
    nwb.WAITING = notes.LOCAL = Path(sys.argv[2])  # an NWB file that is still to be made loads more
    e = Engine(cfg)
    e.wait_ready()
    w = MainWindow(e)
    sections = [w.settings.nav.item(i).text() for i in range(w.settings.nav.count())]
    print(json.dumps([sorted(sys.modules), sections]))
    w.timer.stop()
    e.shutdown()
"""


@pytest.mark.parametrize("rig, opto", [("rig1-wf-2c", False), ("rig1-wf-optostim", True)])
def test_only_what_the_setup_needs_is_loaded(tmp_path, rig, opto):
    (tmp_path / "start.py").write_text(LOADED)
    out = subprocess.run([sys.executable, str(tmp_path / "start.py"), rig, str(tmp_path / "waiting")], capture_output=True, text=True, timeout=120)
    assert out.stdout, out.stderr
    loaded, sections = json.loads(out.stdout.splitlines()[-1])
    assert ("pyris.gui.opto_tab" in loaded) == ("pyris.gui.calib_tab" in loaded) == opto
    assert ("Laser" in sections) == ("Galvo" in sections) == opto
    never = {"pyris.gui.fpbase_dialog", "pyris.engine.fpbase", "pyris.engine.compression", "h5py", "hdf5plugin", "nidaqmx",
             "serial", "pco", "pyvcam", "pyris.gui.units_window",
             "pyris.gui.ephys.person_page", "pyris.engine.person.engine", "pyris.gui.twophoton.headset_window", "scipy"}  # those for people: 60 MB
    assert sorted(never & set(loaded)) == []
    drivers = {m for m in loaded if m.startswith("pyris.drivers.") and m.count(".") == 3}
    assert not {m for m in drivers if not m.endswith(".simulated")}
