"""Two galvos that also record a part of the turn at the end of each line (scan.turn_recorded_percent): shorter lines, and the image is straight all the same."""

import copy

import numpy as np
import pytest
from test_twophoton_engine import details, light
from test_twophoton_mirrors import Board, galvos, new_setup, opened

from pyris.engine.twophoton import beam
from pyris.engine.twophoton.binfile import BinReader, read_ini
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.opto import turn_round
from pyris.engine.twophoton.scan import edges, line_rate, make_plan, set_timing, waveforms
from pyris.engine.twophoton.settings import TWOPHOTON


def setup(percent, pixels=60, **scan):
    return galvos(copy.deepcopy(TWOPHOTON), pixels=pixels, turn_recorded_percent=percent, **scan)


def test_lines_are_shorter_and_nothing_else_changes_at_zero():
    before, plan = make_plan(setup(0)), make_plan(setup(50))
    assert before.line_px == 60 + 20 and before.edge_px == 0 and "edge_px" not in before.to_dict()
    assert plan.edge_px == 5 and plan.line_rate_hz > 1.05 * before.line_rate_hz and plan.to_dict()["edge_px"] == 5
    assert line_rate(setup(50)) == pytest.approx(plan.line_rate_hz)
    far = make_plan(setup(80, pixels=256, pixel_us=1.0, turn_us=300.0))  # like the published three-photon microscopes
    assert far.line_rate_hz / make_plan(setup(0, pixels=256, pixel_us=1.0, turn_us=300.0)).line_rate_hz > 1.29


@pytest.mark.parametrize("percent", [0, 1, 30, 50, 80])
@pytest.mark.parametrize("pixels, turn_us", [(60, 40.0), (16, 40.0), (256, 600.0), (256, 9.0), (61, 122.0)])
def test_the_mirror_never_jumps_and_every_pixel_has_samples(percent, pixels, turn_us):
    c = setup(percent, pixels=pixels, turn_us=turn_us)
    plan = make_plan(c)
    x = waveforms(plan, c["scanner"], c["piezo"])["galvo_x"]
    assert len(x) == plan.line_px * 40 and plan.turn_px >= 2
    step = 3.5 / (pixels - 1)
    speed = np.diff(np.append(x, x[0]))
    assert np.abs(speed).max() <= step * 1.001  # never faster than without
    turn = plan.turn_px + 2 * plan.edge_px
    assert np.abs(np.diff(np.append(speed, speed[0]))).max() <= step * 2.5 / turn  # nor harder to follow
    assert np.abs(x).max() <= 1.75 + step * (turn / 4 + 1)
    if plan.edge_px:
        for per in (1, 2, 7):
            e = edges(plan, per)
            each = np.diff(e)
            assert e[0] == 0 and e[-1] == plan.sweep_px * per and each.min() >= per - 1 and each.min() >= 1 and len(each) == pixels
            assert each.max() <= per / (1 - percent / 100) * 1.3 + 2  # so much more light at the edge


@pytest.mark.parametrize("percent", [30, 50, 80])
@pytest.mark.parametrize("layers, lines", [(1, 40), (1, 41), (3, 40)])
def test_every_pixel_is_where_the_mirrors_were(monkeypatch, percent, layers, lines):
    Board(monkeypatch)
    cfg = setup(percent)
    cfg["scan"]["lines"], cfg["piezo"]["retrace_lines"], cfg["acquisition"]["layers"] = lines, 10, layers
    set_timing(cfg)
    scanner, digitizer = opened(cfg)
    plan = make_plan(cfg)
    scanner.start(plan)
    digitizer.start(plan)
    vx, vy = np.linspace(-1.75, 1.75, 60), np.linspace(-1.75, 1.75, lines)
    for n in range(4):
        i, image = digitizer.read(0.1)
        assert i == n and image.shape == (2, lines, 60)
        half = 1000 * (vx[1] - vx[0]) / 2  # the mean of the samples in a pixel lies within it
        assert np.abs(image[0, 6:] - (1000 * vx + 3000 * vy[6:, None])).max() <= half + 1
        assert np.abs(image[1, 6:] + 2000 * vx).max() <= 2 * half + 1
        assert np.abs(image[1, 6:-1:2] - image[1, 7::2]).max() <= 2 * half + 1  # both directions, the same place
    scanner.close(), digitizer.close()


def test_light_only_where_it_is_recorded():
    cfg = setup(50)
    cfg["scanner"]["turn_margin_us"] = 1.0
    plan = make_plan(cfg)
    start, length = turn_round(cfg, plan.line_rate_hz)
    assert length == pytest.approx(plan.turn_px * 2.0 - 2) and start == pytest.approx(14 + plan.sweep_px * 2.0 + 1)
    cfg["power"].update(timed=True, dark_return=True)
    lit = beam.lit(plan, cfg)[0].reshape(-1, plan.line_px)
    margin = max(1, plan.turn_px // 4)
    assert (lit[10:].sum(axis=1) == plan.sweep_px + 2 * margin).all()


def test_a_share_that_is_not_possible():
    for percent in (-1, 81, 100):
        with pytest.raises(ValueError, match="0 to 80 %"):
            make_plan(setup(percent))


def test_a_recording_says_how_much_of_the_turn_is_in_it(tmp_path):
    e = TwoPhotonEngine(new_setup(tmp_path, turn_recorded_percent=50))
    try:
        e.wait_ready()
        light(e)
        e.start_recording()
        assert e.wait_idle(40)["problems"] == []
        m = details(e)
        ini = read_ini(m["files"]["ch525"].replace(".bin", ".ini"))
        assert float(ini["pyris.scan.turn_us"]) == 44 and float(ini["pyris.scan.turn_recorded_us"]) == 2 * 2 * m["scan"]["edge_px"] == 20
        assert BinReader(m["files"]["ch525"]).shape == (80, 128)
    finally:
        e.shutdown()
