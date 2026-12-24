import numpy as np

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


def test_expand_and_play():
    plan = OptoPlan(targets=[OptoTarget("A", "point", 1024, 1024), OptoTarget("B", "circle", 1100, 1000, radius=30,
                                                                                   fill="spiral", spacing_px=10)],
                    events=[StimEvent(0.5, ["A"], pulse_ms=5, freq_hz=20, n_pulses=4, power_mw=2),
                            StimEvent(1.0, ["A", "B"], pulse_ms=10, freq_hz=10, n_pulses=2, power_mw=2)])
    table, errors = expand(plan, _cal(), 1e5, CFG["galvo"], CFG["laser"], duration_s=2)
    assert not errors, errors
    assert table.laser_on[0] == 50000 and table.laser_off[0] == 50500
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=Roi(424, 470, 1200, 1108)), SensorModel())
    lines = OutputLines.from_config(CFG)
    gen = Generator(s, lines, 100, table, park_v=CFG["galvo"]["park_v"])
    do, ao = gen.chunk(0, gen.total_ticks)
    trig0 = (do >> lines.camera_trigger[0]) & 1
    assert np.count_nonzero(np.diff(trig0.astype(int)) == 1) == 100
    laser = (do >> lines.laser) & 1
    assert laser[gen.preroll + 50000] == 1 and laser[gen.preroll + 50500] == 0
    assert np.allclose(ao[:, gen.preroll + 50000], [0, 0], atol=1e-6)  # pixel 1024,1024 -> 0 V
    assert np.allclose(ao[:, -1], CFG["galvo"]["park_v"])
    led0 = (do >> lines.led[0]) & 1
    led1 = (do >> lines.led[1]) & 1
    assert not np.any(led0 & led1)


def test_plan_errors():
    plan = OptoPlan(targets=[OptoTarget("A", "point", 1024, 1024)],
                    events=[StimEvent(0.5, ["A"], power_mw=2), StimEvent(0.6, ["A"], power_mw=3),
                            StimEvent(1.0, ["missing"])])
    _, errors = expand(plan, _cal(), 1e5, CFG["galvo"], CFG["laser"], duration_s=2)
    text = " ".join(errors)
    assert "overlap" in text and "does not exist" in text and "different powers" in text
    _, errors = expand(plan, None, 1e5, CFG["galvo"], CFG["laser"])
    assert "calibration" in errors[0]


def test_acquisition_active_line():
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=Roi(424, 470, 1200, 1108)), SensorModel())
    lines = OutputLines.from_config(CFG)
    gen = Generator(s, lines, 50, park_v=CFG["galvo"]["park_v"], active_signal=True)
    do, _ = gen.chunk(0, gen.total_ticks)
    act = (do >> lines.active) & 1
    first_trig = np.flatnonzero((do >> lines.camera_trigger[0]) & 1)[0]
    on = np.flatnonzero(act)
    assert on[0] == first_trig  # high with the first trigger
    last_b = gen.frame_tick(1, 49)
    assert on[-1] == last_b + s.exposure_ticks + s.readout_ticks - 1  # low once the last frame is read out
    assert act[-1] == 0 and np.all(np.diff(on) == 1)  # one clean high period
    assert not np.any((do[on[-1] + 1:] >> lines.camera_trigger[1]) & 1)
    live = Generator(s, lines, None, park_v=CFG["galvo"]["park_v"])  # off in Live unless configured
    d, _ = live.chunk(0, 10000)
    assert not np.any((d >> lines.active) & 1)


def test_a_laser_behind_a_shutter_gets_the_time_of_its_shutter():
    laser = {**CFG["laser"], "switched_by": "shutter", "name": "Cobolt 561"}

    def errors_of(ms=30.0, hz=10.0, points=None, **times):
        target = points or OptoTarget("A", "point", 1000, 1000)
        plan = OptoPlan(targets=[target], events=[StimEvent(0.5, [target.name], pulse_ms=ms, freq_hz=hz, n_pulses=3, power_mw=1)])
        return expand(plan, _cal(), 1e5, CFG["galvo"], {**laser, **times}, duration_s=2)
    assert "measure and enter" in errors_of()[1][0]
    times = {"shutter_open_ms": 12.0, "shutter_close_ms": 20.0}
    table, errors = errors_of(**times)
    assert not errors and table.galvo_t[-1] == table.laser_off[-1] + 2000 + 1  # the mirrors wait until the light is gone
    assert "shorter than the laser" in errors_of(ms=11, **times)[1][0]
    assert "closing of the shutter" in errors_of(ms=85, **times)[1][0]
    assert "too slow" in errors_of(points=OptoTarget("B", "circle", 1000, 1000, radius=50, fill="spiral"), **times)[1][0]
