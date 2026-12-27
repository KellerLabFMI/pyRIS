"""Regression tests for the faults found in the full review."""

import copy
import inspect
from collections import Counter

import numpy as np
import pytest

from pyris.drivers.camera import pco as camera
from pyris.engine.calibration import GalvoCalibration, fit_map
from pyris.engine.config import load_config
from pyris.engine.opto import OptoPlan, OptoTarget, StimEvent, expand
from pyris.engine.timing import AcqParams, Roi, SensorModel, solve
from pyris.engine.waveforms import Generator, OutputLines

CFG = load_config("does-not-exist.yaml")


def _cal():
    v = np.array([[x, y] for x in (-1, 0, 1) for y in (-1, 0, 1)], float)
    p = v * 200 + 1024
    return GalvoCalibration(volts_to_px=fit_map(v, p, "affine"), px_to_volts=fit_map(p, v, "affine"))


def test_one_pco_camera_class_using_the_documented_hwio_calls():
    src = inspect.getsource(camera)
    assert src.count("class PcoCamera") == 1
    pco_src = inspect.getsource(camera.PcoCamera)
    assert "configureHWIO_4_statusExpos" in pco_src and "configureHWIO_1_exposureTrigger" in pco_src
    assert "_world" not in pco_src  # simulator code had been pasted into the pco class


def test_two_outputs_on_one_line_are_refused():
    cfg = copy.deepcopy(CFG)
    cfg["board"]["laser_line"] = cfg["leds"][0]["do_line"]
    with pytest.raises(ValueError, match="both on"):
        OutputLines.from_config(cfg)
    OutputLines.from_config(CFG)


def test_analog_laser_power_returns_to_zero():
    laser = dict(CFG["laser"], power_control="analog")
    plan = OptoPlan(targets=[OptoTarget("A", "point", 1024, 1024)],
                    events=[StimEvent(0.2, ["A"], pulse_ms=5, freq_hz=20, n_pulses=2, power_mw=3),
                            StimEvent(0.6, ["A"], pulse_ms=5, freq_hz=20, n_pulses=2, power_mw=7)])
    table, errors = expand(plan, _cal(), 1e5, CFG["galvo"], laser, duration_s=1)
    assert not errors, errors
    assert list(table.power_mw) == [3, 0, 7, 0] and np.all(np.diff(table.power_t) > 0)
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=Roi(424, 470, 1200, 1108)), SensorModel())
    gen = Generator(s, OutputLines.from_config(CFG), 50, table, park_v=CFG["galvo"]["park_v"],
                    power_analog={"v_per_mw": 0.1})
    _, ao = gen.chunk(0, gen.total_ticks)
    assert abs(ao[2, gen.preroll + 20100] - 0.3) < 1e-9  # during the first event
    assert ao[2, gen.preroll + 40000] == 0  # between the events
    assert ao[2, -1] == 0  # after the recording


def test_multi_point_pulse_gives_every_point_the_same_time():
    target = OptoTarget("B", "rect", 1024, 1024, width=40, height=40, fill="grid", spacing_px=20)
    n = len(target.points())
    plan = OptoPlan(targets=[target], events=[StimEvent(0.2, ["B"], pulse_ms=10, freq_hz=10, n_pulses=3, power_mw=2)])
    table, errors = expand(plan, _cal(), 1e5, CFG["galvo"], CFG["laser"], duration_s=1)
    assert not errors, errors
    on_time = Counter()
    for row in table.log:
        on_time[(row[6], row[7])] += row[1] - row[0]
    assert len(on_time) == n and len(set(on_time.values())) == 1, on_time
    # fixed dwell too long for all points in one pulse: the train still reaches every point
    plan.events = [StimEvent(0.2, ["B"], pulse_ms=10, freq_hz=10, n_pulses=3, power_mw=2, dwell_us=2000)]
    table, errors = expand(plan, _cal(), 1e5, CFG["galvo"], CFG["laser"], duration_s=1)
    assert not errors, errors
    assert len({(row[6], row[7]) for row in table.log}) == n
    plan.events = [StimEvent(0.2, ["B"], pulse_ms=10, freq_hz=10, n_pulses=1, power_mw=2, dwell_us=2000)]
    _, errors = expand(plan, _cal(), 1e5, CFG["galvo"], CFG["laser"], duration_s=1)
    assert errors


def test_roi_off_centre_reads_out_as_its_larger_half():
    s = SensorModel()
    assert s.readout_s(1000, 524) == pytest.approx(500 * s.line_time_s)  # symmetric
    assert s.readout_s(1000, 24) == pytest.approx(1000 * s.line_time_s)  # all rows in the upper half
    assert s.readout_s(1000, 324) == pytest.approx(700 * s.line_time_s)


NAN = float("nan")


@pytest.mark.parametrize("bad", [NAN, float("inf"), 1e6])
def test_a_voltage_or_power_that_is_not_a_number_is_refused_like_one_that_is_too_high(bad):
    """Every comparison with it is false, so `if v > limit` lets it pass."""
    from pyris.drivers.board.simulated import SimulatedBoard
    from pyris.drivers.laser.simulated import SimulatedLaser
    board, laser = SimulatedBoard(CFG), SimulatedLaser(CFG)
    for galvo in ((bad, 0.0), (0.0, bad)):
        with pytest.raises(ValueError, match="outside"):
            board.set_static(galvo=galvo)
    assert board.static["galvo"] == board.park
    with pytest.raises(ValueError, match="outside"):
        laser.set_power(bad)
    assert laser.power_mw == 0


def test_the_mirrors_are_not_aimed_by_what_is_not_a_number():
    from types import SimpleNamespace

    from pyris.engine.engine import Engine
    from pyris.engine.fiber.engine import FiberEngine
    e = SimpleNamespace(cfg=CFG, state="idle", job=None)
    for volts in ((NAN, 0.0), (0.0, NAN)):
        with pytest.raises(ValueError, match="limits"):
            FiberEngine._by_hand(e, volts, False)
        e.__dict__.update(_require_idle=lambda: None, _require_light=lambda: None, _require_devices=lambda cams: None,
                          calibration=SimpleNamespace(pixel_to_volts=lambda x, y: volts),
                          laser=SimpleNamespace(connected=True))
        with pytest.raises(ValueError, match="limits"):
            Engine.laser_pulse(e, 10, 10, 0.1, 3)
