"""The program with the window is ended by force: what records goes on to its planned end, all else ends and is off."""

import json
import os
import signal
import subprocess
import sys
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine import alone
from pyris.engine.widfile import WidReader

PROGRAM = """
import os, sys, time
from pathlib import Path
from pyris import rigs
from pyris.engine.config import load_config

def main(kind, folder, seconds):
    print(os.getpid(), flush=True)  # on Windows the python of a venv is only a starter, with another number
    folder = Path(folder)
    two = kind.startswith("2p")
    cfg = load_config(rigs.RIG_FOLDER / ("rig2-2p" if two else "rig1-wf-2c") / "rig.yaml")
    cfg.update(_simulate=True, save_folder=str(folder / "raw"), records_folder=str(folder / "records"), min_free_disk_gb=0.1, lost_frames_folder=str(folder / "lost"),
               test_stack_id_folder=str(folder / "ids"))
    if two:
        from pyris.engine.twophoton.engine import TwoPhotonEngine as Engine
    else:
        from pyris.engine.engine import Engine
        for c in cfg["cameras"]:
            c.pop("save_folder", None)
        cfg["acquisition"].update(roi=[0, 0, 256, 256], binning=1, fps=20.0)
        cfg["storage"].update(online_compression=False)
    e = Engine(cfg)
    e.wait_ready()
    if kind.endswith("live"):
        e.start_live()
        print("{}", flush=True)
    else:
        e.cfg["acquisition"]["duration_s"] = seconds
        got = e.start_recording()
        import json
        print(json.dumps(got, default=str), flush=True)
    while True:
        e.poll()
        time.sleep(0.02)

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], float(sys.argv[3]))
"""


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(alone, "FOLDER", tmp_path / "pyris_alone")
    (tmp_path / "program.py").write_text(PROGRAM, encoding="utf-8")
    env = {**os.environ, "TMPDIR": str(tmp_path), "TEMP": str(tmp_path), "TMP": str(tmp_path), "QT_QPA_PLATFORM": "offscreen"}
    programs = []

    def start(kind, seconds):
        p = subprocess.Popen([sys.executable, str(tmp_path / "program.py"), kind, str(tmp_path), str(seconds)], stdout=subprocess.PIPE, text=True, env=env)
        p.real = int(p.stdout.readline())
        programs.append(p)
        return p, json.loads(p.stdout.readline())
    yield start
    for p in programs:
        p.kill()
        alone.stop(p.real)


def kill(program):
    os.kill(program.real, getattr(signal, "SIGKILL", signal.SIGTERM))
    program.wait(10)


def until(what, seconds=40):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "it took too long"
        time.sleep(0.05)


def test_widefield_goes_on_to_the_planned_end(run):
    program, got = run("wf", 8)
    time.sleep(2)
    kill(program)
    until(lambda: any(p["light"] for p in alone.running(program.real).get(program.real, ())))
    assert {p["name"] for p in alone.running(program.real)[program.real]} >= {"Board"}
    until(lambda: not alone.running(program.real))
    movies = [v for k, v in got["names"].items() if k.startswith("wid")]
    assert len(movies) == 2
    for path in movies:
        assert len(WidReader(path)) == got["frames"], path
        assert os.path.exists(path[:-3] + "wii")


def test_it_can_be_stopped(run):
    program, got = run("wf", 300)
    time.sleep(2)
    kill(program)
    until(lambda: alone.running(program.real))
    time.sleep(2)
    alone.stop(program.real)
    until(lambda: not alone.running(program.real))
    n = [len(WidReader(v)) for k, v in got["names"].items() if k.startswith("wid")]
    assert all(20 < k < got["frames"] / 2 for k in n)


def test_two_photon_goes_on_to_the_planned_end(run, tmp_path):
    program, got = run("2p", 8)
    time.sleep(2)
    kill(program)
    until(lambda: alone.running(program.real))
    until(lambda: not alone.running(program.real))
    movies = list(tmp_path.rglob("*.bin"))
    assert movies
    from pyris.engine.twophoton.binfile import BinReader
    assert {BinReader(m).n for m in movies} == {got["frames"]}


@pytest.mark.parametrize("kind", ["wf live", "2p live"])
def test_live_images_end(run, kind):
    program, _ = run(kind, 0)
    children = [int(pid) for pid in subprocess.run(["ps", "-o", "pid=", "--ppid", str(program.real)], capture_output=True, text=True).stdout.split()] \
        if sys.platform != "win32" else []
    kill(program)
    until(lambda: not any(alone.alive(pid) for pid in children), 15)
    assert not alone.running(program.real)


def test_files_of_processes_that_are_gone(tmp_path, monkeypatch):
    monkeypatch.setattr(alone, "FOLDER", tmp_path)
    (tmp_path / f"1_{os.getpid()}.json").write_text('{"name": "Scan", "light": true, "ends": null}')
    assert alone.running() == {1: [{"pid": os.getpid(), "name": "Scan", "light": True, "ends": None}]} and not alone.running(2)
    os.utime(tmp_path / f"1_{os.getpid()}.json", (0, 0))  # nobody has touched it: another process has this number now
    assert not alone.running() and not list(tmp_path.iterdir())


def test_the_window_tells_and_stops(tmp_path, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.gui.alone_panel import AlonePanel
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(alone, "FOLDER", tmp_path)
    file = tmp_path / f"77_{os.getpid()}.json"
    file.write_text(json.dumps({"name": "Scan", "light": True, "ends": time.time() + 600}))
    panel = AlonePanel(waits=True)
    panel.show()
    app.processEvents()
    assert "goes on until about" in panel.head.text() and panel.stop_button.isEnabled()
    panel.stop_button.click()
    assert (tmp_path / "77.stop").exists() and "being closed" in panel.head.text()
    file.unlink()
    panel._look()
    assert panel.result() == QtWidgets.QDialog.DialogCode.Accepted and not (tmp_path / "77.stop").exists()
    panel.deleteLater()


def test_pulses_after_stop_are_not_in_the_log(tmp_path):
    """They were planned, and written when the file began, but the board never gave them."""
    from pyris.engine.calibration import GalvoCalibration, fit_map
    from pyris.engine.config import load_config
    from pyris.engine.engine import Engine
    from pyris.engine.opto import OptoTarget, StimEvent
    cfg = load_config(str(tmp_path / "none.yaml"))
    cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), min_free_disk_gb=0.1, lost_frames_folder=str(tmp_path / "lost"),
               test_stack_id_folder=str(tmp_path / "ids"))
    cfg["calibration"]["file"] = str(tmp_path / "cal.yaml")
    cfg["acquisition"].update(roi=[896, 960, 256, 128], exposure_ms=5.0)
    e = Engine(cfg)
    try:
        e.wait_ready()
        volts = np.array([[x, y] for x in (-1, 0, 1) for y in (-1, 0, 1)], float)
        px = volts * 200 + 1024
        e.calibration = GalvoCalibration(volts_to_px=fit_map(volts, px, "affine"), px_to_volts=fit_map(px, volts, "affine"))
        e.opto_plan.targets = [OptoTarget("A", "point", 1024, 1024)]
        e.opto_plan.events = [StimEvent(at, ["A"], pulse_ms=5, freq_hz=20, n_pulses=1, power_mw=3) for at in (0.2, 0.5, 20.0, 25.0)]
        got = e.start_recording(duration_s=30)
        until(lambda: list(tmp_path.rglob("*_stim.csv")), 10)
        file = next(tmp_path.rglob("*_stim.csv"))
        until(lambda: len(file.read_text().splitlines()) == 5, 5)  # as planned
        end = time.monotonic() + 3
        while time.monotonic() < end:
            e.poll()
            time.sleep(0.02)
        e.stop()
        e.wait_idle(30)
        assert len(file.read_text().splitlines()) == 3, got
    finally:
        e.shutdown()


def test_the_program_names_the_window_that_exists():
    import importlib.util
    import re

    from pyris import main
    name, module = re.search(r'setdefault\("(PYRIS_ALONE_WINDOW)", "([\w.]+)"\)', open(main.__file__, encoding="utf-8").read()).groups()
    assert name == alone.WINDOW and importlib.util.find_spec(module)
