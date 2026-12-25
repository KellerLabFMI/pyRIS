"""Processes that calculate on all cores (engine/helpers.py), and who uses them. They never disturb a recording."""

import os
import subprocess
import sys
import time
from dataclasses import replace

import numpy as np
import pytest
from test_playback import _make, _wait

from pyris.engine import helpers, playback
from pyris.engine.playback import Player, Region, find_recordings
from pyris.engine.twophoton import register
from pyris.engine.twophoton.binfile import BinWriter, write_ini


@pytest.fixture(autouse=True)
def alone_on_this_computer(tmp_path, monkeypatch):
    """No recording of another test or program counts."""
    monkeypatch.setattr(helpers, "_marks", lambda: tmp_path / "marks")
    monkeypatch.setattr(helpers, "_here", {})
    monkeypatch.setattr(helpers, "_looked", 0.0)
    monkeypatch.setattr(helpers, "_elsewhere", False)


def count_until_stopped(most_s=30.0, begun=None):
    """begun: a file that says that this runs now. The process has to load this file first, which takes up to some seconds on Windows."""
    if begun:
        begun.touch()
    end = time.monotonic() + most_s
    while time.monotonic() < end:
        if helpers.stopped():
            return "stopped"
        time.sleep(0.001)
    return "not stopped"


def test_a_job_can_be_stopped_and_others_go_on(tmp_path):
    pool = helpers.Pool(most=2)
    try:
        assert pool.size == min(2, helpers.cores())
        one, other = pool.job(), pool.job()
        busy = one.submit(count_until_stopped, 30.0, tmp_path / "begun")
        _wait((tmp_path / "begun").exists)
        time.sleep(0.2)
        began = time.monotonic()
        one.cancel()
        assert busy.result(timeout=10) == "stopped" and time.monotonic() - began < 1
        assert other.submit(max, 3, 4).result(timeout=10) == 4
    finally:
        pool.close()


def test_no_process_is_left_when_the_program_is_killed():
    code = """
import os, time
from pyris.engine.helpers import Pool
if __name__ == "__main__":
    pool = Pool(most=2)
    print(pool.job().submit(os.getpid).result(), flush=True)
    time.sleep(60)
"""
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    pid = int(p.stdout.readline())
    p.kill()
    p.wait()
    # its output is open as long as one of its processes lives
    p.stdout.read()
    if sys.platform != "win32":
        _wait(lambda: not _runs(pid))


def _runs(pid) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def test_a_recording_is_known_to_all_programs_of_the_computer(tmp_path, monkeypatch):
    engine = object()
    own = tmp_path / "marks" / str(os.getpid())
    assert not helpers.recording()
    helpers.tell(engine, True)
    assert helpers.recording() and own.exists()
    helpers.tell(engine, False)
    assert not helpers.recording() and not own.exists()
    other = own.with_name("1")
    other.touch()  # another program records
    time.sleep(0.15)
    assert helpers.recording()
    old = time.time() - 60  # it was killed
    os.utime(other, (old, old))
    time.sleep(0.15)
    assert not helpers.recording()
    helpers.tell(engine, True)
    monkeypatch.setattr(helpers, "FRESH_S", 0.0)  # its window was closed, and says nothing any more
    assert not helpers.recording()


REGIONS = [Region("a", "circle", 20, 20, radius=6), Region("b", "rect", 30, 12, width=8, height=5)]


def _results(entry, regions=REGIONS, moved=False, follows=False):
    """Median images and traces of a new player, and whether other processes were used. moved: each frame is shown beside its place in the file. follows: one
    of the regions goes a way of its own."""
    p, used = Player(), []
    way = np.random.default_rng(2).integers(-4, 5, (5000, 2))
    regions = [replace(regions[0], moved=way), *regions[1:]] if follows else regions
    make = p._helpers
    p._helpers = lambda: used.append(True) or make()
    try:
        p.open(entry)
        _wait(p.take_frames)
        p.show_dff(True)
        if moved:
            p.set_moved(way[::-1])
        p.set_regions(regions)
        n = len(p.recording.movies)
        _wait(lambda: all((t := p.trace(k, r)) is not None and t.complete for k in range(n) for r in regions) and len(p._medians) == n)
        assert not p.take_errors()
        return [p.trace(k, r).values for k in range(n) for r in regions] + [p._medians[k] for k in range(n)], bool(used)
    finally:
        p.shutdown()


def _make_two_photon(folder, n):
    """Two piezo layers, and four lines of flyback."""
    r = np.random.default_rng(1)
    writer = BinWriter(folder / "S7-T1_ch525.bin", (44, 48))
    for _ in range(2 * n):
        writer.write(r.integers(-50, 2000, (44, 48)).astype(np.int16))
    writer.close()
    write_ini(folder / "S7-T1_ch525.ini", {"piezo.nbrlayers": 2, "pyris.flyback_lines": 4, "pyris.framerate_per_layer_hz": 30})


@pytest.mark.parametrize("make, moved, follows", [(_make, False, False), (_make_two_photon, False, False), (_make_two_photon, True, False),
                                                  (_make_two_photon, False, True), (_make_two_photon, True, True)])
def test_playback_gives_the_same_on_many_cores(tmp_path, monkeypatch, make, moved, follows):
    make(tmp_path, n=700)
    entry = find_recordings(tmp_path)[0]
    alone, used = _results(entry, moved=moved, follows=follows)
    assert not used
    if follows:  # the others do not go with it
        stays, _ = _results(entry, moved=moved)
        assert not np.array_equal(alone[0], stays[0], equal_nan=True) and np.array_equal(alone[1], stays[1], equal_nan=True)
    monkeypatch.setattr(playback, "MANY_FRAMES", 100)
    monkeypatch.setattr(playback, "STRIP_BYTES", 40e3)
    together, used = _results(entry, moved=moved, follows=follows)
    assert used and len(alone) == len(together)
    for a, b in zip(alone, together):
        assert a.dtype == b.dtype and np.array_equal(a, b, equal_nan=True)


def test_playback_gives_the_cores_back_when_a_recording_starts(tmp_path, monkeypatch):
    _make(tmp_path, n=700)
    monkeypatch.setattr(playback, "MANY_FRAMES", 100)
    monkeypatch.setattr(playback, "means_of_regions", _slow_means)
    records = [False]
    p = Player(gentle=lambda: records[0])
    try:
        p.open(find_recordings(tmp_path)[0])
        _wait(p.take_frames)
        p.set_regions(REGIONS)
        _wait(lambda: p._pool is not None)
        pool = p._pool
        time.sleep(0.5)
        records[0] = True
        _wait(lambda: p._pool is None)
        assert all(pool._ended)
        _wait(lambda: p.trace(1, REGIONS[1]).complete)  # it goes on, slowly, in the window's process
        assert p._pool is None and not p.take_errors()
    finally:
        p.shutdown()


def _slow_means(*what):
    count_until_stopped(1.0)
    return playback.means_of_regions(*what)


def test_playback_goes_on_if_a_process_is_killed(tmp_path, monkeypatch):
    _make(tmp_path, n=700)
    monkeypatch.setattr(playback, "MANY_FRAMES", 100)
    monkeypatch.setattr(playback, "means_of_regions", _dies)
    p = Player()
    try:
        p.open(find_recordings(tmp_path)[0])
        _wait(p.take_frames)
        p.set_regions(REGIONS)
        _wait(lambda: (t := p.trace(1, REGIONS[1])) is not None and t.complete)
        assert "without its helper processes" in p.take_errors()[0]
    finally:
        p.shutdown()


def _dies(*_):
    os._exit(1)


@pytest.mark.parametrize("elsewhere", [False, True])
def test_reference_search_gives_the_same_on_many_cores(tmp_path, elsewhere):
    if elsewhere:  # then one angle after the other
        (tmp_path / "marks").mkdir()
        (tmp_path / "marks" / "1").touch()
    rng = np.random.default_rng(0)
    tissue = np.repeat(np.repeat(rng.normal(size=(2, 40, 50)), 8, 1), 8, 2)
    a, b = (tissue[:, y:y + 240, x:x + 300] * 100 + rng.normal(size=(2, 240, 300)) * 60 for y, x in ((40, 20), (33, 31)))
    ref, now, turn = register.Picture.of(a, (0, 0)), register.Picture.of(b, (0, 0)), np.array([[1.2, 0.1], [0.0, 1.1]])
    one = register.coarse(ref, now, turn, register.ANGLES)
    compare = register.Comparer(ref, turn)
    try:
        many = compare.coarse(now, register.ANGLES).result(timeout=30)
        fine = compare.refine(now, many).result(timeout=30)
    finally:
        compare.close()
    assert np.array_equal(one.shift, many.shift) and (one.angle, one.score, one.overlap, one.lead) == (many.angle, many.score, many.overlap, many.lead)
    assert np.abs(np.abs(fine.shift) - (11, 7)).max() < 0.5 and fine.clear
