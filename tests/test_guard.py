"""What belongs to the process of the window is switched off also after a crash of it."""

import os
import signal
import subprocess
import sys
import time

import pytest

from pyris import drivers
from pyris.engine import guard, journal


class Device:
    done = []

    def __init__(self, kind):
        self.kind = kind

    def close(self):
        self.done.append(self.kind)


@pytest.fixture
def devices(monkeypatch, tmp_path):
    """tried: every device that was asked for. broken: those that do not answer."""
    tried, broken = [], set()

    def connect(cfg, kind, **links):
        tried.append((kind, cfg["hardware"].get(kind)))
        if kind in broken:
            raise RuntimeError("no answer")
        return Device(kind), {}, "x"
    monkeypatch.setattr(drivers, "connect", connect)
    monkeypatch.setattr(journal, "FOLDER", tmp_path)
    Device.done = []
    return tried, broken


def told(tmp_path):
    file = tmp_path / journal.AFTER
    return file.read_text(encoding="utf-8").splitlines() if file.exists() else []


def test_each_device_is_closed_light_first(devices, tmp_path):
    guard.set_low({"cfg": {"hardware": {}}, "kinds": ["laser", "detector", "power", "imaging_laser"]})
    assert Device.done == ["imaging_laser", "power", "detector", "laser"]
    assert len(told(tmp_path)) == 1 and "PMTs" in told(tmp_path)[0]


def test_one_that_does_not_answer_is_tried_again_alone(devices, tmp_path):
    tried, broken = devices
    broken.add("power")
    what = {"cfg": {"hardware": {}}, "kinds": ["power", "detector"]}
    for _ in range(3):
        with pytest.raises(RuntimeError, match="power"):
            guard.set_low(what)
    assert Device.done == ["detector"]  # not three times
    assert sum("NOT switched off" in line for line in told(tmp_path)) == 1  # told once
    broken.clear()
    guard.set_low(what)
    assert Device.done == ["detector", "power"] and "laser power" in told(tmp_path)[-1]


class Watcher:
    def __init__(self, module, what=""):
        self.seen, self.closed = [], 0

    def watch(self, lines):
        self.seen.append(lines)

    def close(self):
        self.closed += 1


def test_simulated_devices_need_no_guard(monkeypatch):
    monkeypatch.setattr(guard, "LastResort", Watcher)
    cfg = {"hardware": {"detector": "simulated", "power": "auto", "laser": "obis"}, "_devices": {"power": "ni"}}
    g = guard.Guard(cfg)
    g.add("detector")
    assert not g._watcher.seen
    g.add("power")
    g.add("laser")
    assert g._watcher.seen[-1]["kinds"] == ["power", "laser"]
    assert g._watcher.seen[-1]["cfg"]["hardware"]["power"] == "ni"  # the one that was found, no search
    g.close()
    assert g._watcher.closed == 1


PROGRAM = """
import sys, time
from pyris.engine.guard import Guard
g = Guard({"hardware": {"detector": "ni", "power": "ni"}})
g.add("detector")
g.add("power")
if sys.argv[1] == "close":
    g.close()
print("ready", flush=True)
if sys.argv[1] == "wait":
    time.sleep(60)
"""

# read by every Python that starts with this folder on its path: drivers that write down what is done
SITE = """
import pathlib, sys
import pyris.drivers as drivers
from pyris.engine import journal
HERE = pathlib.Path({folder!r})
journal.FOLDER = HERE
class Device:
    def __init__(self, kind): self.kind = kind
    def close(self):
        with open(HERE / "closed.txt", "a") as f: f.write(self.kind + "\\n")
drivers.connect = lambda cfg, kind, **links: (Device(kind), {{}}, "x")
"""


@pytest.mark.parametrize("ends", ["wait", "close"])
def test_after_the_program_was_ended_by_force(tmp_path, ends):
    (tmp_path / "sitecustomize.py").write_text(SITE.format(folder=str(tmp_path)), encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), *sys.path])}
    program = subprocess.Popen([sys.executable, "-c", PROGRAM, ends], stdout=subprocess.PIPE, text=True, env=env)
    assert program.stdout.readline() == "ready\n"
    if ends == "wait":
        program.send_signal(getattr(signal, "SIGKILL", signal.SIGTERM))
    program.wait(20)
    seen = tmp_path / "closed.txt"
    if ends == "close":
        time.sleep(2)
        assert not seen.exists()  # the program has done it itself
        return
    end = time.monotonic() + 30
    while not told(tmp_path):
        assert time.monotonic() < end, "nothing was switched off"
        time.sleep(0.05)
    assert seen.read_text().split() == ["power", "detector"]
