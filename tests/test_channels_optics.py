import copy

import numpy as np
import pytest

from pyris.engine import optics as om
from pyris.engine.config import DEFAULTS
from pyris.engine.timing import AcqParams, Roi, SensorModel, channels_from_config, solve

SENSOR = SensorModel()
ROI = Roi(424, 470, 1200, 1108)


def cfg_with(mode, **acq):
    cfg = copy.deepcopy(DEFAULTS)
    cfg["acquisition"]["channel_mode"] = mode
    cfg["acquisition"].update(acq)
    return cfg


def test_channels_from_config():
    assert [(c["camera"], c["led"], c["suffix"]) for c in channels_from_config(cfg_with("separate"))] == \
        [(0, 0, "ch525"), (1, 1, "ch610")]
    assert [(c["camera"], c["led"]) for c in channels_from_config(cfg_with("single", single={"camera": 1, "led": 1}))] \
        == [(1, 1)]
    mux = channels_from_config(cfg_with("multiplexed", multiplexed={"camera": 0, "leds": [0, 1]}))
    assert [(c["camera"], c["led"], c["suffix"]) for c in mux] == [(0, 0, "ch525"), (0, 1, "ch610")]


def test_multiplexed_one_camera_same_rate_as_two_cameras():
    p = AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, guard_s=1e-3, roi=ROI, channels=((0, 0), (0, 1)))
    s = solve(p, SENSOR)
    assert s.ok, s.errors
    two = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, guard_s=1e-3, roi=ROI), SENSOR)
    assert s.cycle_ticks == two.cycle_ticks  # the LED timing, not the camera, limits it
    assert [c["camera"] for c in s.cameras] == [0, 0]
    assert s.cameras[1]["trigger"] == s.cycle_ticks // 2
    assert any("Multiplexed" in w for w in s.warnings)


def test_multiplexed_refuses_simultaneous_and_same_led():
    p = AcqParams(mode="simultaneous", roi=ROI, channels=((0, 0), (0, 1)))
    assert not solve(p, SENSOR).ok
    p = AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=ROI, channels=((0, 0), (0, 0)))
    assert not solve(p, SENSOR).ok


def test_multiplexed_camera_limits_rate():
    # short exposure: the camera taking two frames per cycle sets the limit
    p = AcqParams(mode="minimal_crosstalk", exposure_s=1e-3, guard_s=0, roi=ROI, channels=((0, 0), (0, 1)))
    s = solve(p, SENSOR)
    assert s.ok
    assert s.cycle_s >= 2 * (SENSOR.readout_s(ROI.height) + SENSOR.frame_overhead_s) - 1e-9


def test_single_channel():
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=ROI, channels=((1, 1),)), SENSOR)
    assert s.ok and len(s.cameras) == 1 and s.cameras[0]["camera"] == 1


def test_filters_and_bands():
    assert om.parse_bands("525/50, 600-650") == [[500.0, 550.0], [600.0, 650.0]]
    bp = om.Component("bp", "bandpass", bands=[[500, 550]], od=6)
    t = bp.transmission()
    assert t[om.WL == 525][0] > 0.9 and t[om.WL == 470][0] < 1e-5
    dc = om.Component("dc", "dichroic", edge=500)
    assert dc.transmission()[om.WL == 550][0] > 0.9 and dc.reflection()[om.WL == 450][0] > 0.9


def test_example_setup_assessment():
    cfg = cfg_with("separate")
    res = om.evaluate(cfg, copy.deepcopy(om.DEFAULT_OPTICS), channels_from_config(cfg))
    g, r = res["channels"]
    assert g["excitation"] > 0.5 and g["collection"] > 0.4
    assert g["crosstalk"]["jRGECO1a"] < 0.05
    assert r["laser_leak_od"] < 1  # a 594 nm laser passes the red emission filter: must be flagged
    assert any(k == "error" and "594" in t for k, t in r["items"])


def test_multiplexed_needs_dual_band_emitter():
    cfg = cfg_with("multiplexed")
    optics = copy.deepcopy(om.DEFAULT_OPTICS)
    optics["microscopes"][0]["camera_paths"]["0"] = {"splitter": "", "emission": "ET525/50m"}
    res = om.evaluate(cfg, optics, channels_from_config(cfg))
    red = res["channels"][1]
    assert red["collection"] < 0.15  # jRGECO emission is blocked by a green-only filter


def test_spectrum_csv_import(tmp_path):
    p = tmp_path / "dye.csv"
    wl = np.arange(350, 750)
    ex = np.exp(-0.5 * ((wl - 488) / 15) ** 2)
    em = np.exp(-0.5 * ((wl - 510) / 15) ** 2)
    p.write_text("wavelength,Dye ex,Dye em\n" + "\n".join(f"{w},{a:.4f},{b:.4f}" for w, a, b in zip(wl, ex, em)))
    d = om.dye_from_csv(p, "Dye")
    assert abs(d.ex_peak - 488) <= 1 and abs(d.em_peak - 510) <= 1


def test_shutters_in_waveform():
    from pyris.engine.waveforms import Generator, OutputLines
    cfg = cfg_with("separate")
    cfg["board"]["recording_trigger_line"] = ""  # on line 6 by default
    cfg["shutters"] = [{"name": "Laser shutter", "line": "port0/line6", "mode": "auto", "covers": ["laser"],
                        "open_ms": 30},
                       {"name": "LED shutter", "line": "port0/line7", "mode": "manual", "covers": ["led:0"]}]
    lines = OutputLines.from_config(cfg)
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=ROI), SENSOR)
    gen = Generator(s, lines, 5)
    assert gen.preroll >= int(0.03 * s.sample_rate_hz)  # first trigger waits for the auto shutter
    do, _ = gen.chunk(0, gen.total_ticks)
    assert ((do >> 6) & 1).all()  # auto: open for the whole run
    assert not ((do >> 7) & 1).any()  # manual: closed unless opened
    gen.manual_shutter_word = lines.shutter_word(["LED shutter"])
    do, _ = gen.chunk(0, 100)
    assert ((do >> 7) & 1).all()


def test_simulated_board_shutter_blocks_light():
    from pyris.drivers.board.simulated import SimulatedBoard
    from pyris.engine.waveforms import Generator
    cfg = cfg_with("separate")
    cfg["shutters"] = [{"name": "LED shutter", "line": "port0/line7", "mode": "manual", "covers": ["led:0"]}]
    b = SimulatedBoard(cfg)
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=ROI), SENSOR)
    gen = Generator(s, b.lines, 5)
    cam0 = s.cameras[0]
    closed = b._light(gen, 0, gen.preroll + cam0["trigger"])
    assert closed["led"][0] == 0.0
    gen.manual_shutter_word = b.lines.shutter_word(["LED shutter"])
    opened = b._light(gen, 0, gen.preroll + cam0["trigger"])
    assert opened["led"][0] > 0.2


# ---------------------------------------------------------------------------- colours of wavelengths
def _hue(color):
    import colorsys
    return 360 * colorsys.rgb_to_hsv(*(int(color[i:i + 2], 16) for i in (1, 3, 5)))[0]


def test_wavelengths_have_their_colours():
    hues = [_hue(om.wavelength_color(nm)) for nm in range(420, 645, 5)]
    assert all(a >= b - 3 for a, b in zip(hues, hues[1:]))  # violet to red, without a step back that can be seen
    for nm, lo, hi in ((405, 260, 290), (473, 210, 245), (525, 100, 140), (575, 45, 65), (595, 15, 40), (640, 0, 1), (920, 0, 1)):
        assert lo <= _hue(om.wavelength_color(nm)) <= hi, nm
    assert om.wavelength_color(1040) == om.wavelength_color(920) != om.wavelength_color(660)  # infrared: a dimmed red
    band = np.where(abs(om.WL - 525) < 25, 0.95, 0.0)
    assert _hue(om.curve_color(band)) == pytest.approx(120, abs=5) and om.curve_color(np.zeros_like(om.WL)) is None
