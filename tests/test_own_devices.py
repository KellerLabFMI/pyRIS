"""Devices, signals and rooms that only one lab has: from its lab-config, as if they were part of pyRIS."""

import os

import pytest
import yaml

from pyris import drivers, rigs
from pyris.engine import config, machines
from pyris.engine.auxrec.settings import known_signals, module_of

SIGNAL = {"name": "Our signal", "what": "Something", "kind": "signal", "module": "Behaviour",
          "entry": {"channels": {"name": "OurSignal", "input": "", "values": "[0 5]", "key": "[off, on]", "description": "Ours"}}}


@pytest.fixture
def write(private_settings):
    last = 0

    def file(name, data):
        nonlocal last
        path = private_settings / "pyris" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else yaml.safe_dump(data), encoding="utf-8")
        # The clock of Windows moves in steps of 16 ms: later than after every file before, or a thread that reads between two of them keeps a list that lacks the second
        t = last = max(last, path.parent.stat().st_mtime_ns) + 20_000_000
        os.utime(path.parent, ns=(t, t))
        return path
    return file


def test_a_signal_of_the_lab_is_offered_like_those_of_pyris(write):
    before = drivers.devices()
    assert "OurSignal" not in known_signals({"own_signals": []})
    write("devices/our-signal.yaml", SIGNAL)
    assert drivers.devices().keys() - before.keys() == {"our-signal"}
    assert list(drivers.devices()) == sorted(drivers.devices())
    assert known_signals({"own_signals": []})["OurSignal"]["description"] == "Ours"
    assert module_of({}, "oursignal") == "Behaviour"


def test_the_file_of_the_lab_comes_in_place_of_that_of_pyris(write):
    here = drivers.devices()["ni-pcie-6363"]
    data = yaml.safe_load((drivers.DEVICE_FOLDER / f"{here.id}.yaml").read_text(encoding="utf-8"))
    write(f"devices/{here.id}.yaml", data)
    assert drivers.devices()[here.id] == here  # the same file moves to the lab: nothing changes
    write(f"devices/{here.id}.yaml", {**data, "name": "Ours"})
    assert drivers.devices()[here.id].name == "Ours"
    assert drivers.devices(folder=drivers.DEVICE_FOLDER)[here.id] == here


def test_a_file_with_a_mistake_is_left_out_and_told(write):
    write("devices/our-signal.yaml", SIGNAL)
    for name, text in (("a", "name: [\n"), ("b", {**SIGNAL, "kind": "nothing"}), ("c", {"name": "x", "kind": "laser", "driver": "missing"}), ("d", "- 1\n")):
        write(f"devices/{name}.yaml", text)
    assert "our-signal" in drivers.devices() and not {"a", "b", "c", "d"} & drivers.devices().keys()
    said = rigs.not_used(next(iter(rigs.rigs().values())))
    assert all(f"{name}.yaml: not used" in said for name in "abcd") and "our-signal" not in said


def test_rooms_of_the_lab(write):
    write("rigs/lab.yaml", {"rooms": {"rig77": "Rig 77", "wetlab": "Kitchen"}})
    assert machines.room_title("rig77") == "Rig 77" and machines.room_title("wetlab") == "Kitchen" and machines.room_title("other") == "other"
    write("rigs/lab.yaml", {"rooms": ["rig77"]})
    assert machines.rooms() == config.read_yaml(config.REPO_ROOT / config.OWN_SETUPS / "rigs" / "lab.yaml")["rooms"]
