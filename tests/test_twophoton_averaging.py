"""Averaging of lines and frames while images are taken, the dwell time of a pixel, and both switched off on the setups of the lab."""

import copy
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_twophoton_engine import details, light, make  # noqa: E402
from test_twophoton_mirrors import galvos  # noqa: E402

from pyris import rigs  # noqa: E402
from pyris.engine.config import load_config  # noqa: E402
from pyris.engine.twophoton.binfile import BinReader, read_ini  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402
from pyris.engine.twophoton.opto import turn_round  # noqa: E402
from pyris.engine.twophoton.scan import MOST_FRAMES, averages, make_plan, piezo_lines, waveforms, zoomed_plan  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON  # noqa: E402
from pyris.engine.twophoton.worker import Averager  # noqa: E402


@pytest.fixture
def cfg():
    return copy.deepcopy(TWOPHOTON)


def average(cfg, lines=1, frames=1, **more):
    cfg["acquisition"].update(line_average=lines, frame_average=frames, **more)
    return cfg


# ------------------------------------------------------------------ the plan
def test_rates_and_lines(cfg):
    one, plan = make_plan(cfg), make_plan(average(cfg, 2, 3))
    assert plan.shape == one.shape and plan.frame_bytes == one.frame_bytes and plan.swept_lines == 2 * one.roi[3]
    assert plan.frame_rate_hz == pytest.approx(one.frame_rate_hz / 6) and plan.scan_rate_hz == pytest.approx(one.frame_rate_hz / 2)
    assert plan.place_of(np.array([0, 1, 2, 799, 800, 2399, 2400])) == (pytest.approx([0, 0, 0, 0, 0, 0, 1]), pytest.approx([0, 0, 1, 399, 0, 399, 0]))
    assert zoomed_plan(cfg, 4).swept_lines == one.roi[3]


@pytest.mark.parametrize("name", ["rig2-2p/rig.yaml", "rig4-2p/rig.yaml", "rig4-2p/no-stage.yaml"])
def test_off_on_the_setups_of_the_lab(name):
    cfg = load_config(rigs.RIG_FOLDER / name)
    assert cfg["averaging"] == {"lines": False, "frames": False}
    one = make_plan(cfg)
    plan = make_plan(average(cfg, 4, 5))
    assert plan == one and averages(cfg) == (1, 1) and not {"line_average", "frame_average"} & set(plan.to_dict())
    cfg["averaging"]["lines"] = True
    assert averages(cfg) == (4, 1)


@pytest.mark.parametrize("lines, frames", [(0, 1), (33, 1), (1, 0), (1, MOST_FRAMES + 1)])
def test_too_many_are_refused(cfg, lines, frames):
    with pytest.raises(ValueError, match="Averaging"):
        make_plan(average(cfg, lines, frames))


def test_each_line_is_swept_again(cfg):
    one, plan = (waveforms(make_plan(c), c["scanner"], c["piezo"])["galvo_y"] for c in (cfg, average(copy.deepcopy(cfg), 3, 2)))
    n = 3 * make_plan(cfg).flyback_lines
    assert len(plan) == 3 * len(one)
    np.testing.assert_array_equal(plan[n:], np.repeat(one, 3)[n:])
    assert np.abs(np.diff(plan[:n])).max() < np.abs(np.diff(one)).max()  # the way back is slower, not in steps
    average(cfg, 3, 2, layers=3)
    assert len(piezo_lines(make_plan(cfg), cfg["piezo"])) == 3 * make_plan(cfg).swept_lines


# ------------------------------------------------------------------ the mean
def scans(plan, n):
    return np.random.default_rng(1).integers(-32768, 32768, (n, 2, plan.swept_lines, plan.roi[2]), np.int16)


@pytest.mark.parametrize("layers", [1, 3])
def test_mean_is_exact(cfg, layers):
    plan = make_plan(average(cfg, 2, 3, layers=layers))
    raw, a, out = scans(plan, 6 * layers), Averager(plan), []
    for i, frame in enumerate(raw):
        out += a.add(i, frame)
    assert [i for i, _ in out] == list(range(2 * layers)) and a.incomplete == 0
    for i, frame in out:
        turn, layer = divmod(i, layers)
        own = raw[layer::layers][3 * turn:3 * turn + 3].astype(np.int64)
        total = (own[:, :, ::2] + own[:, :, 1::2]).sum(axis=0)
        assert frame.dtype == np.int16
        np.testing.assert_array_equal(frame, np.floor(total / 6 + 0.5))


def test_without_averaging_the_frame_goes_through_untouched(cfg):
    frame = object()
    assert Averager(make_plan(cfg)).add(7, frame) == [(7, frame)]


def test_lost_scans(cfg):
    plan = make_plan(average(cfg, 1, 3))
    raw, a = scans(plan, 12), Averager(plan)
    out = [x for i in (0, 1, 3, 4, 5, 9, 10, 11) for x in a.add(i, raw[i])]  # 2 is lost, and all of frame 2
    assert [i for i, _ in out] == [0, 1, 3] and a.incomplete == 1
    np.testing.assert_array_equal(out[0][1], np.floor(raw[:2].astype(int).sum(axis=0) / 2 + 0.5))


# ------------------------------------------------------------------ recordings
def open_engine(cfg):
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    light(e)
    return e


@pytest.mark.parametrize("layers", [1, 2])
def test_recording(tmp_path, layers):
    cfg = average(make(tmp_path), 2, 5, layers=layers, duration_s=1.0)
    cfg["averaging"] = {"lines": True, "frames": True}
    e = open_engine(cfg)
    try:
        info = e.start_recording()
        r = e.wait_idle(40)
        assert r["problems"] == [] and r["frames"] == info["frames"] == 20 // layers  # 200 Hz / 2 / 5
        m = details(e)
        b, ini = BinReader(m["files"]["ch525"]), read_ini(m["files"]["ch525"].replace(".bin", ".ini"))
        assert b.shape == (80, 128) and float(ini["pyris.framerate_hz"]) == 20
        assert (ini["pyris.scan.line_average"], ini["pyris.scan.frame_average"]) == ("2", "5")
        e.start_live()
        with pytest.raises(RuntimeError, match="both scan directions"):
            e.line_offset_from([b.frame(0)])
        e.stop()
        e.wait_idle(20)
    finally:
        e.shutdown()


def test_less_noise(tmp_path):
    noise = {}
    for name, n in (("one", 1), ("mean", 8)):
        (tmp_path / name).mkdir()
        cfg = average(make(tmp_path / name), 1, n, duration_s=0.8)
        cfg["averaging"] = {"lines": True, "frames": True}
        e = open_engine(cfg)
        try:
            e.start_recording()
            assert e.wait_idle(40)["problems"] == []
            b = BinReader(details(e)["files"]["ch525"])
            noise[name] = np.std(np.diff([b.frame(k).astype(float) for k in range(8)], axis=0))
        finally:
            e.shutdown()
    assert noise["mean"] < 0.6 * noise["one"]


def test_z_series(tmp_path):
    cfg = average(make(tmp_path), 1, 4, type="z")
    cfg["averaging"] = {"lines": False, "frames": True}
    cfg["zseries"].update(start_um=150.0, stop_um=170.0, step_um=10.0, frames=3)
    e = open_engine(cfg)
    try:
        e.start_recording()
        r = e.wait_idle(60)
        assert r["problems"] == [] and r["frames"] == 9
        assert [(s["first_frame"], s["frames"], s["z_um"]) for s in details(e)["segments"]] == [(0, 3, 150), (3, 3, 160), (6, 3, 170)]
    finally:
        e.shutdown()


# ------------------------------------------------------------------ dwell time
def test_dwell_time(tmp_path):
    cfg = make(tmp_path)
    cfg["hardware"].update(scanner="ni-galvos", digitizer="ni-analog-pmts")
    galvos(cfg, pixels=128, lines=80, flyback=6, turn_us=44.0)
    cfg["acquisition"].update(roi=None, duration_s=1.0, line_average=4)
    cfg["averaging"] = {"lines": True, "frames": True}
    e = open_engine(cfg)
    try:
        slow = e.plan()[0]
        assert slow.line_average == 1  # these have the dwell time
        e.set_averaging(4, 2, 1.0)
        scan = e.plan()[0]
        assert (scan.pixel_us, scan.turn_px, scan.frame_average) == (1.0, 44, 2) and e.cfg["digitizer"]["samples_per_pixel"] == 1
        assert scan.line_rate_hz == pytest.approx(1e6 / (128 + 44))
        assert turn_round(e.cfg, scan.line_rate_hz)[1] <= 44
        info = e.start_recording()
        r = e.wait_idle(40)
        assert r["problems"] == [] and r["frames"] == info["frames"] == round(scan.rate_hz)
        ini = read_ini(details(e)["files"]["ch525"].replace(".bin", ".ini"))
        assert float(ini["pyris.scan.pixel_us"]) == 1 and ini["pyris.scan.frame_average"] == "2"
        e.set_averaging(1, 1, 1.5)
        assert "whole number" in " ".join(e.plan()[1].errors)
        e.set_averaging(1, 1, 30.0)
        assert "22 µs at most" in " ".join(e.plan()[1].errors)
    finally:
        e.shutdown()


# ------------------------------------------------------------------ the page
def test_fields_appear_when_switched_on(tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.acquisition_panel import AcquisitionPanel
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = TwoPhotonEngine(make(tmp_path))
    try:
        panel = AcquisitionPanel(e, lambda text: pytest.fail(text))
        assert panel.average_box.isHidden()
        e.cfg["averaging"].update(lines=True, frames=True)
        panel.show_averaging()
        assert not panel.average_box.isHidden() and panel.dwell_cell.isHidden()
        assert not panel.lines_cell.isHidden() and not panel.frames_avg_cell.isHidden() and panel.lines_avg.text() == "Off"
        panel.lines_avg.setValue(4)
        panel.frames_avg.setValue(3)
        assert averages(e.cfg) == (4, 3)
        e.cfg["averaging"].update(lines=False, frames=False)
        panel.show_averaging()
        assert panel.average_box.isHidden() and averages(e.cfg) == (1, 1)
        panel.deleteLater()
    finally:
        e.shutdown()
