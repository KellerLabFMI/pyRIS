"""Exposure log: camera exposure outputs recorded by the board, frames matched to triggers."""

import copy

import numpy as np

from pyris.engine.config import DEFAULTS
from pyris.engine.exposure_log import BLANK, ExposureMatcher, FrameAssigner, edge_ticks
from pyris.engine.timing import AcqParams, Roi, SensorModel, solve
from pyris.engine.waveforms import Generator, OutputLines

ROI = Roi(424, 470, 1200, 1108)


def _gen(mode="separate", n=20):
    cfg = copy.deepcopy(DEFAULTS)
    cfg["acquisition"]["channel_mode"] = mode
    chans = ((0, 0), (0, 1)) if mode == "multiplexed" else ()
    p = AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=ROI, channels=chans)
    s = solve(p, SensorModel())
    return Generator(s, OutputLines.from_config(cfg), n)


def test_edge_ticks_from_sampled_counter():
    ticks, last = edge_ticks(np.array([0, 0, 1, 1, 1, 2, 2]), 100, 0)
    assert ticks == [102, 105] and last == 2
    ticks, last = edge_ticks(np.array([2, 3]), 107, last)
    assert ticks == [108] and last == 3


def test_matcher_finds_ignored_trigger_multiplexed():
    gen = _gen("multiplexed", 10)
    cam = gen.s.cameras[0]["camera"]
    offs = sorted(c["trigger"] for c in gen.s.cameras if c["camera"] == cam)
    assert len(offs) == 2
    m = ExposureMatcher(gen, cam, tolerance_ticks=50, delay_ticks=2)
    ticks = [gen.preroll + k * gen.s.cycle_ticks + o + 3 for k in range(10) for o in offs]
    del ticks[7]  # cycle 3, slot 1 started no exposure
    pairs = m.match(ticks)
    assert pairs[6] == (3, 0) and pairs[7] == (4, 0)
    assert m.missed(20) == [(3, 1)] and not m.unexpected
    assert m.match([gen.preroll + 5 * gen.s.cycle_ticks + offs[0] + 400]) == []  # no trigger near it
    assert len(m.unexpected) == 1


def test_assigner_keeps_channels_after_an_ignored_trigger():
    a = FrameAssigner(n_out=2, frames_per_channel=5)
    log = [(k, j) for k in range(5) for j in range(2) if (k, j) != (2, 0)]  # trigger (2, 0) ignored
    a.add_log(("exp", log))
    a.add_log(("end", {"exposures": len(log), "cycles": 5}))
    for i in range(len(log)):
        a.add_frame(np.full((2, 2), i, np.uint16), counter=100 + i, arrival_s=0.0)
    out = a.ready(0.0) + a.pad_end()
    by = {0: [], 1: []}
    for k, fr, row in out:
        by[k].append((row["frame"], row["status"], None if fr is None else int(fr[0, 0])))
    # channel 0: frames 0, 1, blank, 3, 4 ; channel 1 unchanged
    assert [f for f, _, _ in by[0]] == [0, 1, 2, 3, 4] and by[0][2][1] == BLANK
    assert [v for _, _, v in by[1]] == [1, 3, 4, 6, 8]  # second frame of each cycle, never swapped
    assert a.blanks == [1, 0] and a.complete()


def test_assigner_blank_for_frame_lost_in_transfer():
    a = FrameAssigner(n_out=1, frames_per_channel=4)
    a.add_log(("exp", [(0, 0), (1, 0), (2, 0), (3, 0)]))
    a.add_log(("end", {"exposures": 4, "cycles": 4}))
    for c in (1, 2, 4):  # counter 3 never arrived
        a.add_frame(np.zeros((1, 1), np.uint16), c, 0.0)
    out = a.ready(0.0, flush=True) + a.pad_end()
    assert [(r["frame"], r["status"]) for _, _, r in out] == [(0, "ok"), (1, "ok"), (2, BLANK), (3, "ok")]


def test_assigner_without_log_keeps_arrival_order():
    a = FrameAssigner(n_out=2, frames_per_channel=3, wait_s=0.5)
    for i in range(4):
        a.add_frame(np.zeros((1, 1), np.uint16), i, 0.0)
    assert a.ready(0.1) == []  # waits for the log a little
    out = a.ready(1.0)
    assert [(k, r["frame"]) for k, _, r in out] == [(0, 0), (1, 0), (0, 1), (1, 1)]
    assert a.fallback == 4 and not a.complete()
