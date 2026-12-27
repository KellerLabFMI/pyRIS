"""The computer that is recommended for a new setup (engine/computer.py), and what this one has."""

import os

import pytest

from pyris import drivers, rigs
from pyris.engine import computer, newrig
from pyris.engine.computer import Here


def camera(engine, device, n=1):
    cfg = newrig.empty(engine)
    newrig.choose(cfg, "camera", device)
    newrig.set_cameras(cfg, n)
    return computer.wanted(cfg)


def test_cameras_say_what_is_needed():
    assert computer.wanted(newrig.empty("widefield")) is None  # no camera yet
    one, two = camera("widefield", "pco-edge-42-cl"), camera("widefield", "pco-edge-42-cl", 2)
    assert one.rate == pytest.approx(0.837e9, rel=0.01)  # 2048 x 2048 x 2 bytes at 99.8 Hz
    assert two.rate == pytest.approx(2 * one.rate) == pytest.approx(1.67e9, rel=0.01)  # as in docs/widefield.md
    assert (one.memory_gb, two.memory_gb) == (64, 128) and (one.disk_tb, two.disk_tb) == (4, 8)
    assert one.waiting == 2000 * 2048 * 2048 * 2 + 4e9 and "NVMe" in one.rows[2][1] and "1.0 GB/s" in one.rows[2][1]
    prime = camera("widefield", "prime-95b")
    assert prime.waiting == 5e9 and prime.memory_gb == 32  # its driver takes 1 GB at most
    fibers = camera("fiber", "prime-95b")
    assert fibers.rate < prime.rate and not fibers.fast_disk


def test_every_kind_of_setup_has_a_recommendation():
    for engine in rigs.ENGINES:
        cfg = newrig.empty(engine)
        if "camera" in cfg["hardware"]:
            newrig.choose(cfg, "camera", "pco-panda-42")
        wanted = computer.wanted(cfg)
        assert wanted.cores >= 4 and wanted.memory_gb >= 32 and wanted.disk_tb >= 1 and len(wanted.rows) == 3, engine
        assert all(text and why for _, text, why in wanted.rows)
    two_photon = newrig.empty("twophoton")
    before = computer.wanted(two_photon).rate
    assert before == pytest.approx(2 * 2 * 750 * 24000)  # two channels, 24000 lines per second
    newrig.choose(two_photon, "scanner", "ni-galvos")
    assert computer.wanted(two_photon).rate < before and two_photon["scan"]["mirrors"] == "resonant_galvo"  # the settings stay as they are


def test_each_camera_can_be_recommended_for():
    assert all(camera("widefield", d).rate > 1e7 for d in drivers.devices("camera"))


def test_this_computer_beside_the_recommendation():
    wanted = camera("widefield", "pco-edge-42-cl")
    kinds = [k for k, _ in Here(16, 63.7, "D:", 5e12).rows(wanted)]
    assert kinds == ["ok", "ok", "idle"]  # nobody has measured the speed of the disk
    assert [k for k, _ in Here(4, 15.9, "C:", 25e9).rows(wanted)] == ["warning"] * 3
    assert Here().rows(wanted) == [("idle", "not known")] * 3


def test_reads_this_computer():
    here = computer.here()
    assert 1 <= here.cores <= os.cpu_count() and here.memory_gb > 1 and here.drive and here.free > 0
