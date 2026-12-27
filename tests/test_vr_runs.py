"""The length of the 2D tunnel, wall patches, sparse noise, and the .vrd file beside a recording."""

import copy
import datetime
import json
import re
import time
from pathlib import Path

import numpy as np
import pytest

from pyris.engine.savefile import read_bytes
from pyris.engine.vr import noise, runs
from pyris.engine.vr.device import Painter  # noqa: F401
from pyris.engine.vr.engine import VREngine
from pyris.engine.vr.settings import LEAST, VR, check
from pyris.engine.vr.stimuli import Sequence
from pyris.engine.vr.tunnels import Training
from test_vr import draw, painter, until  # noqa: F401
from test_vr_tunnels import Mouse, tunnel


# ------------------------------------------------------------------ the length
def training(length=20.0, **changes):
    cfg = copy.deepcopy(VR["tunnel_2d"])
    cfg["training"].update(changes)
    t = Training({**cfg, "length": length})
    t.begin(0.0)
    return t


def lengths(t, intervals, now=0.0):
    out = []
    for s in intervals:
        now += s
        t.rewarded(now)
        out.append(t.length)
    return out


def test_the_tunnel_grows_as_with_the_present_program():
    """RewardController.vi: every 4 rewards, factor 26 s / mean interval, 1.5 at most, up to a multiple of 4, 100 at most."""
    assert lengths(training(), [10.0] * 20) == [20] * 3 + [32] * 4 + [48] * 4 + [72] * 4 + [100] * 5
    assert lengths(training(), [20.0] * 4)[-1] == 28  # 26
    assert lengths(training(), [40.0] * 8) == [20] * 8  # never shorter
    assert lengths(training(), [60.0, 10.0, 10.0, 10.0])[-1] == 24  # the mean counts: 23.1
    assert lengths(training(21.0), [40.0] * 4)[-1] == 24
    assert lengths(training(120.0), [10.0] * 8) == [120] * 8  # longer than the greatest one because somebody entered it
    assert lengths(training(on=False), [10.0] * 8) == [20] * 8


def test_a_new_length_begins_the_mean_again():
    t = training()
    lengths(t, [5.0] * 4)
    t.start(12.0)
    assert t.interval_s == 0 and lengths(t, [26.0] * 4, 20.0) == [12.0] * 4


def test_the_next_run_has_the_new_length_and_the_mouse_is_at_the_start():
    t = tunnel(length=8.0, pause_s=0.5)
    t.training.cfg = {**t.training.cfg, "every": 1, "on": True}
    m = Mouse(t)
    while not t.runs:
        m.go(units=0.1)
    assert t.length == 8.0 and t.training.length == 12.0 and t.reward and t.volts()["along"] == 5.0
    while t.pausing:
        m.go(units=0.1)
    assert t.length == 12.0 and t.y == 0.0 and t.picture(0.4)["course"][3] == 12.0
    e, = t.told
    assert (e["run"], e["ran"], e["length"], e["rewards"]) == (1, 8.0, 12.0, 1) and e["took_s"] == pytest.approx(e["interval_s"])


# ------------------------------------------------------------------ the .vrd file
T = 1.7e9  # some time in 2023: Windows takes none near 1970


def shown_in(tmp_path, events, since=T, until=None, length=20.0, written=None):
    show = {"kind": "tunnel_2d", "since": since, "until": until, "length": length, "units_per_volt": -0.2, "right_deg_per_volt": 0.1, "target_interval_s": 26.0,
            "events": [{"at": at, "run": run, "took_s": 9.5, "ran": 0, "length": now, "initial": 20.0, "rewards": n, "interval_s": 10.0}
                       for n, (at, run, now) in enumerate(events, 1)]}
    file = tmp_path / "vr.json"
    file.write_text(json.dumps({"written": written or time.time(), "shows": [show]}))
    return file


def parsed(text):
    """[(header, {key: value})]"""
    out = []
    for line in text.splitlines():
        if line.startswith("["):
            out.append((line[1:-1], {}))
        elif line:
            key, _, value = line.partition(" = ")
            out[-1][1][key] = value
    return out


def test_a_recording_gets_its_runs_and_the_length_of_each(tmp_path):
    file = shown_in(tmp_path, [(T + 10, 1, 20.0), (T + 20, 2, 32.0), (T + 35, 0, 32.0), (T + 40, 3, 48.0), (T + 60, 4, 48.0)])
    path, = runs.save_vrd(file, tmp_path / "S1-T5", T + 15, T + 50, {"hostname": "pc", "file": "S1-T5.vrd"})
    assert path.name == "S1-T5.vrd"
    a, b, c = parsed(path.read_bytes().decode())
    assert datetime.datetime.strptime(a[0], "%d-%b-%Y %H:%M:%S").timestamp() == T + 15
    assert a[1]["Current_Length"] == "20" and a[1]["hostname"] == "pc" and a[1]["read(1)"].startswith(b[0]) and "read(2)" not in a[1]
    assert b[1]["Current_Length"] == "32" and b[1]["n_Rewards"] == "2" and b[1]["traversal_time_in_s(2)"] == "9.500"
    assert c[1]["Current_Length"] == "48" and "read(3)" not in c[1] and "hostname" not in c[1]


def test_no_file_when_nothing_of_it_was_shown(tmp_path):
    assert runs.save_vrd(tmp_path / "none.json", tmp_path / "a", 0, 1e12, {}) == []
    file = shown_in(tmp_path, [(T + 10, 1, 20.0)], until=T + 20)
    assert runs.save_vrd(file, tmp_path / "a", T + 21, T + 50, {}) == [] and runs.save_vrd(file, tmp_path / "a", T - 100, T - 1, {}) == []
    crashed = shown_in(tmp_path, [], written=T + 100)  # it was not told that it ended
    assert runs.save_vrd(crashed, tmp_path / "a", T + 200, T + 300, {}) == [] and len(runs.save_vrd(crashed, tmp_path / "a", T + 50, T + 300, {})) == 1


def test_a_vrd_file_that_is_there_is_not_touched(tmp_path):
    file = shown_in(tmp_path, [])
    (tmp_path / "a.vrd").write_text("mine")
    with pytest.raises(FileExistsError):
        runs.save_vrd(file, tmp_path / "a", T, T + 10, {})
    assert (tmp_path / "a.vrd").read_text() == "mine"


def test_callioPY_reads_the_file(tmp_path):
    aux = pytest.importorskip("calliopy.io")
    path, = runs.save_vrd(shown_in(tmp_path, [(T + 10, 1, 20.0), (T + 20, 2, 32.0), (T + 40, 3, 32.0)]), tmp_path / "a", T, T + 50, {"hostname": "pc", "file": "a.vrd"})
    rd = aux.parse_vrd(path).vrd_processed["rd"]
    assert rd["Current_Length"].ravel().tolist() == [20, 20, 32] and rd["traversal_time_in_s"].ravel().tolist() == [9.5] * 3


# ------------------------------------------------------------------ sparse noise
def test_dots_keep_away_from_each_other():
    rng, longest = np.random.default_rng(1), 0
    for size in (LEAST, 10, 60):
        for _ in range(200):
            dots = noise.dots_of(rng, size)
            longest = max(longest, len(dots))
            for k in (0, 1):
                places = sorted(d[k] for d in dots)
                assert min(np.diff(places), default=999) > 2 * size and places[0] >= size / 2 and places[-1] < 256 - size / 2
    assert 10 < longest <= noise.DOTS


def test_other_dots_every_quarter_of_a_second_and_the_marker():
    n = noise.SparseNoise({**VR["sparse_noise"], "total_s": 2.0}, np.random.default_rng(1))
    new = [n(k / 60) for k in range(130)]
    assert np.nonzero(new)[0].tolist() == list(range(0, 120, 15)) and n.over and n.shown == 8
    n.dots = [(1, 1, 1), (1, 1, 0)]
    assert n.volts() == 3.0
    n.dots = [(1, 1, 0), (1, 1, 1)]
    assert n.volts() == 2.5


THEIRS = Path(__file__).parent / "data" / "vr_present_patches.npz"  # movpatch_VR.py and noise_VR.py (revision 627), a quarter of 1024 x 768, green
DOTS = [(111, 157, 1), (177, 230, 0), (5, 26, 1), (215, 208, 1), (36, 67, 1), (136, 119, 0), (246, 94, 0), (83, 178, 0), (59, 5, 0)]


def wall_patch(index, gap=False):
    s = Sequence("wall_patches", {**copy.deepcopy(VR["wall_patches"]), "stimulus_s": [5.0, 5.0], "gap_s": [3.0, 3.0]}, np.random.default_rng(1))
    s(0.0)
    if index is None:
        return s.picture(0.0)
    s.index = index
    s(3.0)
    if gap:
        s(8.0)
    return s.picture(8.0 if gap else 3.0)


@pytest.mark.parametrize("name, what", [("gap", wall_patch(None)), ("both", wall_patch(0)), ("gap_after_both", wall_patch(0, True)), ("right_top", wall_patch(1)),
                                        ("left_bottom", wall_patch(4)), ("noise", {"scene": noise.NOISE, "spots": noise.packed(DOTS, 10, 128)})])
def test_pictures_are_those_of_the_present_programs(painter, name, what):  # noqa: F811
    """The camera of movpatch_VR.py is 25 above the ring, that of all others 23: its ring is smaller by that. Here all stimuli are on the same ring."""
    theirs = np.load(THEIRS)[name].astype(float)
    smaller = 1.0 if name == "noise" else 23 / 25
    ours = draw(painter, channel=1, screen={"inner_radius": 0.245 * smaller, "outer_radius": 0.98 * smaller}, **what).reshape(192, 4, 256, 4).mean((1, 3))
    there = (theirs > 0) | (ours > 0)
    assert np.corrcoef(ours[there], theirs[there])[0, 1] > 0.95
    if name in ("right_top", "left_bottom", "noise"):
        assert np.corrcoef(ours[:, ::-1][there], theirs[there])[0, 1] < 0.6


def test_stripes_on_both_walls_come_towards_the_mouse(painter):  # noqa: F811
    s = Sequence("wall_patches", {**copy.deepcopy(VR["wall_patches"]), "gap_s": [0.0, 0.0]}, np.random.default_rng(1))
    s(0.0)
    s.index = 0
    s(0.1)
    before, after = (s.picture(t)["grating"][2] for t in (0.1, 0.2))
    assert after - before == pytest.approx(0.8, abs=0.001)  # 8 rad/s


@pytest.mark.parametrize("change, words", [
    (lambda c: c["wall_patches"]["conditions"][0].update(wall="top"), "left, right or both"), (lambda c: c["wall_patches"]["conditions"][1].update(low=4.5), "upper edge"),
    (lambda c: c["wall_patches"]["conditions"][1].update(direction_deg=4), "not known"), (lambda c: c["sparse_noise"].update(size=3), "size"),
    (lambda c: c["sparse_noise"].update(size=10.5), "whole"), (lambda c: c["tunnel_2d"]["training"].update(every=0), "rewards")])
def test_settings_that_cannot_be_used(change, words):
    cfg = copy.deepcopy(VR)
    change(cfg)
    with pytest.raises(ValueError, match=words):
        check(cfg)


# ------------------------------------------------------------------ engine
def test_sparse_noise_ends_by_itself_and_its_dots_are_in_the_file(tmp_path):
    cfg = copy.deepcopy(VR)
    cfg["stimulus"], cfg["stimulus_file"] = "sparse_noise", str(tmp_path / "vr.json")
    cfg["sparse_noise"].update(total_s=1.0, frame_s=0.2)
    e = VREngine(cfg)
    try:
        e.wait_ready()
        began = time.time()
        e.start()
        until(lambda: not e.showing)
        until(lambda: json.loads(read_bytes(tmp_path / "vr_simulated.json"))["shows"][0]["until"])
        path, = runs.save_vrd(tmp_path / "vr_simulated.json", tmp_path / "S1-T7", began, time.time(), {})
        text = path.read_text()
        frames = [json.loads(line) for line in text.splitlines() if line.startswith("[[")]
        assert text.startswith("[main]\nSTIM_DUR = 0.2\nTOTAL_DUR = 1\nSTIM_SIZE = 10\n\n--patch locations") and 3 <= len(frames) <= 5
        assert all(len(d) == 3 and d[2] in (0, 1) for f in frames for d in f)
        cfg["stimulus"] = "wall_patches"
        cfg["wall_patches"]["gap_s"] = [0.0, 0.0]
        e.start()
        until(lambda: any(re.search("Patch 1: .*wall", text) for _, _, text in e.log))
    finally:
        assert not e.shutdown().failed
