"""Two-photon miniscopes: the scan of a MEMS mirror, its driver on a model of the board, and the focus lens."""

import copy
import os
import sys
import time
import types

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_twophoton_engine import details, light, make  # noqa: E402

from pyris import drivers, rigs  # noqa: E402
from pyris.drivers import catalogue  # noqa: E402
from pyris.engine import newrig  # noqa: E402
from pyris.engine.config import load_config  # noqa: E402
from pyris.engine.twophoton import lens, mems  # noqa: E402
from pyris.engine.twophoton.binfile import BinReader, read_ini  # noqa: E402
from pyris.engine.twophoton.devices import WORLD  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402
from pyris.engine.twophoton.scan import MEMS, RESONANT, make_plan, set_timing, waveforms_of  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON  # noqa: E402

PHASE_US = 60.0


def miniscope(cfg, pixels=64, lines=40, flyback=6, rate=1.0, **m):
    cfg["scan"].update(mirrors=MEMS, mirror_types=[RESONANT, MEMS], pixels=pixels, lines=lines, flyback_lines=flyback, min_lines=16, min_pixels=16)
    cfg["scanner"].update(device="Dev1", galvo_x="ao0", galvo_y="ao1", piezo="ao2", shutter_line="port0/line7", shutter_open_ms=0)
    cfg["digitizer"].update(inputs=["ai0", "ai1"], polarity=1, input_rate_mhz=rate)
    cfg["mems"].update({"frequency_hz": 2000.0, "min_hz": 1800, "max_hz": 2080, "fast_v": 2.0, "slow_first_v": -3.0, "slow_last_v": 3.0,
                        "fast_limit_v": 2.5, "slow_limit_v": 3.5, "phase_us": PHASE_US, "ramp_ms": 100.0, "ahead_s": 0.2, "enable_line": "port0/line6",
                        "fast_filter": "ctr0", "fast_filter_hz": 250000, "slow_filter": "ctr1", "slow_filter_hz": 100000, **m})
    set_timing(cfg)
    return cfg


@pytest.fixture
def cfg():
    c = copy.deepcopy(TWOPHOTON)
    c["hardware"].update(scanner="ni-mems", digitizer="ni-analog-pmts", stage="focus-lens")
    c["scan"]["regions"] = True
    return miniscope(c)


def with_lens(cfg, layers=1):
    cfg["lens"].update(present=True, curve=[[1.0, -100.0], [4.0, 0.0], [9.0, 100.0]])
    cfg["acquisition"].update(layers=layers, plane_um=30.0)
    return cfg


# ------------------------------------------------------------------ the plan
def test_the_frequency_is_one_that_the_clock_can_do(cfg):
    plan = make_plan(cfg)
    assert plan.line_samples == 248 and plan.line_samples % (2 * mems.PER_OUTPUT) == 0
    assert mems.frequency(cfg) == pytest.approx(1e6 / 496) and plan.line_rate_hz == pytest.approx(1e6 / 248)
    assert plan.frame_rate_hz == pytest.approx(plan.line_rate_hz / 40)
    assert cfg["digitizer"]["start_delay"] == 60 and cfg["digitizer"]["sample_rate_mhz"] == 1.0
    cfg["digitizer"]["input_rate_mhz"] = 3.6  # not more than the board can do: 100 MHz / 28
    assert mems.rate_hz(cfg) == pytest.approx(100e6 / 28)
    cfg["acquisition"]["roi"] = [10, 0, 30, 20]
    assert make_plan(cfg).frame_rate_hz == pytest.approx(make_plan(cfg).line_rate_hz / 20)  # fewer lines are faster, fewer pixels are not


@pytest.mark.parametrize("change, words", [({"frequency_hz": 2300}, "Outside it can break"), ({"fast_limit_v": 1.9}, "fast axis"), ({"slow_limit_v": 2.9}, "slow axis"),
                                           ({"phase_us": 700}, "one period"), ({"fill": 0.1}, "share"), ({"slow_last_v": None}, "mems.slow_last_v"),
                                           ({"ramp_ms": 0}, "slowly"), ({"fast_limit_v": float("nan")}, "fast axis"), ({"fast_v": float("nan")}, "fast axis")])
def test_what_could_break_the_mirror_is_refused(cfg, change, words):
    cfg["mems"].update(change)
    with pytest.raises(ValueError, match=words):
        waveforms_of(cfg, make_plan(cfg))


def test_more_pixels_than_samples_are_refused(cfg):
    cfg["scan"]["pixels"] = 256
    with pytest.raises(ValueError, match="at most 142 are possible"):
        make_plan(cfg)
    cfg["scan"]["pixels"] = 142
    assert np.diff(mems.edges(make_plan(cfg))).min() >= 1


@pytest.mark.parametrize("lines, layers", [(40, 1), (41, 1), (41, 2)])
def test_waveforms_never_jump(cfg, lines, layers):
    cfg["scan"]["lines"] = lines
    cfg["acquisition"]["layers"], cfg["piezo"]["retrace_lines"] = layers, 10
    plan = make_plan(cfg)
    wave = waveforms_of(cfg, plan)
    x, y = wave["galvo_x"], wave["galvo_y"]
    per_line = 62
    assert len(x) == len(y) == per_line * lines * layers * (1 + lines * layers % 2)
    t = (np.arange(len(x)) + 0.5) / per_line
    assert np.allclose(x, -2 * np.cos(np.pi * t))  # one sine without a break, also where the round begins anew
    assert ("piezo" in wave) == (layers > 1)
    speed = np.diff(np.append(y, y[:2]))
    even = 6 / (lines - 1) / per_line
    late = round(60 / 4)
    frame = np.roll(y, -late)[:per_line * lines]
    assert np.allclose(np.diff(frame[per_line * 6:]), even)  # evenly through the lines that are shown
    assert np.allclose(frame[per_line * 6:].reshape(-1, per_line).mean(axis=1), np.linspace(-3, 3, lines)[6:])
    assert np.abs(np.diff(speed)).max() < 0.04 * np.abs(speed).max()  # and back without a jerk


def test_the_present_setups_do_not_have_one():
    for name in ("rig2-2p/rig.yaml", "rig4-2p/rig.yaml", "rig4-2p/no-stage.yaml"):
        c = load_config(rigs.RIG_FOLDER / name)
        assert c["scan"]["mirror_types"] == [RESONANT] and not c["lens"]["present"]
        c["scan"]["mirrors"] = MEMS
        with pytest.raises(ValueError, match="does not have them"):
            make_plan(c)


# ------------------------------------------------------------------ the driver, on a model of the board, the mirror and the lens
class Board:
    """nidaqmx for one board in real time. The fast axis follows PHASE_US late, the slow one at once. The inputs see where the mirror is."""

    def __init__(self, monkeypatch):
        self.log, self.volts, self.levels, self.t0, self.ao, self.fail = [], {}, {}, None, None, False
        board = self

        class Task:
            def __init__(self):
                self.names, self.kind, self.asked, self.at, self.parts, self.written = [], "", {}, 0, [], 0
                self.ao_channels = types.SimpleNamespace(add_ao_voltage_chan=lambda n, **k: self._add("ao", n))
                self.ai_channels = types.SimpleNamespace(add_ai_voltage_chan=lambda n, **k: self._add("ai", n))
                self.do_channels = types.SimpleNamespace(add_do_chan=lambda n, **k: self._add("do", n))
                self.co_channels = types.SimpleNamespace(add_co_pulse_chan_freq=lambda n, freq, duty_cycle: self._add("co", (n, freq, duty_cycle)))
                self.timing = types.SimpleNamespace(cfg_samp_clk_timing=self._clock, cfg_implicit_timing=lambda **k: None, samp_clk_rate=None)
                self.triggers = types.SimpleNamespace(start_trigger=types.SimpleNamespace(cfg_dig_edge_start_trig=lambda s: self.asked.update(trigger=s)))
                self.in_stream = self.out_stream = self
                self.output_buf_size = self.regen_mode = 0

            def _now(self):
                return 0 if board.t0 is None else int((time.perf_counter() - board.t0) * self.asked["rate"])

            total_samp_per_chan_generated = property(lambda self: min(self._now(), self.written))
            space_avail = property(lambda self: self.output_buf_size - self.written + self.total_samp_per_chan_generated)
            avail_samp_per_chan = property(lambda self: self._now() - self.at)

            def _add(self, kind, name):
                self.kind = kind
                self.names.append(name)

            def _clock(self, rate, **k):
                self.asked.update(rate=rate, **k)
                self.timing.samp_clk_rate = rate

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.close()

            def write(self, data, auto_start=False):
                if auto_start:
                    for n, v in zip(self.names, np.atleast_1d(data).tolist()):
                        (board.levels if self.kind == "do" else board.volts)[n] = v
                        board.log.append((self.kind, n, v))
                else:
                    self.parts.append(data)
                    self.written += data.shape[1]

            def start(self):
                board.log.append(("start", self.kind))
                if self.kind == "ao":
                    board.ao, board.t0 = self, None
                if self.kind == "ai":
                    assert board.ao.asked["trigger"] == "/Dev1/ai/StartTrigger"
                    board.t0 = time.perf_counter()

            def is_task_done(self):
                if board.fail:
                    raise RuntimeError("underflow")
                return False

            def close(self):
                board.log.append(("closed", self.kind))
        ni = types.ModuleType("nidaqmx")
        ni.Task, ni.system = Task, types.ModuleType("nidaqmx.system")
        ni.system.Device = lambda name: types.SimpleNamespace(product_type="PCIe-6374")
        ni.constants = types.ModuleType("nidaqmx.constants")
        ni.constants.AcquisitionType = types.SimpleNamespace(FINITE="finite", CONTINUOUS="continuous")
        ni.constants.RegenerationMode = types.SimpleNamespace(ALLOW_REGENERATION=1, DONT_ALLOW_REGENERATION=0)
        ni.stream_readers = types.ModuleType("nidaqmx.stream_readers")
        ni.stream_readers.AnalogUnscaledReader = lambda task: types.SimpleNamespace(read_int16=lambda out, **k: board.read(task, out))
        for name, m in (("nidaqmx", ni), ("nidaqmx.system", ni.system), ("nidaqmx.constants", ni.constants),
                        ("nidaqmx.stream_readers", ni.stream_readers)):
            monkeypatch.setitem(sys.modules, name, m)

    def played(self):
        return np.concatenate(self.ao.parts, axis=1)

    def read(self, task, out):
        n = task.at + np.arange(out.shape[1])
        task.at += out.shape[1]
        per = task.asked["rate"] / self.ao.asked["rate"]
        wave = self.played()
        x = np.interp((n + 0.5 - PHASE_US * 1e-6 * task.asked["rate"]) / per - 0.5, np.arange(wave.shape[1]), wave[0])
        y = np.interp((n + 0.5) / per - 0.5, np.arange(wave.shape[1]), wave[1])
        out[0], out[1] = np.rint(1000 * x + 3000 * y), np.rint(-5000 * x)


def opened(cfg, world=None):
    return [drivers.connect(cfg, kind, world=world)[0] for kind in ("scanner", "digitizer")]


def run(scanner, digitizer, plan):
    scanner.start(plan)
    digitizer.start(plan)
    while not scanner.moving():
        assert not scanner.problem
        time.sleep(0.005)
    return int(np.ceil(digitizer.waiting())) + 2  # the first frame that counts


@pytest.mark.parametrize("lines, roi", [(40, None), (41, None), (40, [6, 0, 20, 30]), (41, [30, 4, 30, 21])])
def test_every_pixel_is_where_the_mirror_was(cfg, monkeypatch, lines, roi):
    board = Board(monkeypatch)
    cfg["scan"].update(lines=lines, roi_step=1)
    cfg["acquisition"]["roi"] = roi
    scanner, digitizer = opened(cfg)
    plan = make_plan(cfg)
    first = run(scanner, digitizer, plan)
    x0, y0, w, h = plan.roi
    vx = 2.0 * 0.9 * (2 * (np.arange(x0, x0 + w) + 0.5) / 64 - 1)  # pixels of the same width
    vy = np.linspace(-3, 3, lines)[y0:y0 + h]
    seen = 0
    while seen < 4:
        i, image = digitizer.read(1.0)
        if i < first:
            continue
        seen += 1
        assert image.shape == (2, h, w) and image.dtype == np.int16
        x = image[1, 6:] / -5000
        assert np.abs(x - vx).max() < 0.03  # half a pixel; both directions, in all frames
        y = image[0, 6:] / 3000 - x / 3
        assert np.abs(y.mean(axis=1) - vy[6:]).max() < 0.4 * 6 / lines  # a line is a little slanted, as with every slow axis that moves on evenly
    scanner.close()
    digitizer.close()
    assert not scanner.problem and board.levels["Dev1/port0/line6"] is False


def test_the_mirror_starts_and_stops_slowly(cfg, monkeypatch):
    board = Board(monkeypatch)
    scanner, digitizer = opened(cfg)
    assert [e for e in board.log if e[0] in ("do", "ao") or e == ("start", "co")][:6] == [
        ("do", "Dev1/port0/line7", False), ("ao", "Dev1/ao0", 0.0), ("ao", "Dev1/ao1", 0.0), ("start", "co"), ("start", "co"), ("do", "Dev1/port0/line6", True)]
    run(scanner, digitizer, make_plan(cfg))
    scanner.set_shutter(True)
    board.log.clear()
    scanner.stop()
    did = [e for e in board.log if e[0] in ("do", "ao", "closed")]
    assert did[0] == ("do", "Dev1/port0/line7", False)  # the light first
    assert board.volts["Dev1/ao0"] == board.volts["Dev1/ao1"] == 0
    x, y = board.played()[:2]
    turns = np.abs(x).reshape(-1, 62).max(axis=1)[:len(x) // 62] if len(x) % 62 == 0 else np.array([np.abs(x[k:k + 62]).max() for k in range(0, len(x) - 62, 62)])
    assert turns[0] < 0.01 and turns.max() == pytest.approx(2, abs=0.01) and np.abs(x[-300:]).max() < 0.01 and np.abs(y[-300:]).max() < 0.01
    assert np.abs(np.diff(turns)).max() < 0.05  # never at once
    assert np.abs(np.diff(x)).max() <= 2 * np.pi / 62 * 1.01
    scanner.close()
    assert board.levels["Dev1/port0/line6"] is False and not scanner.clocks


def test_a_failure_of_the_board_ends_the_scan(cfg, monkeypatch):
    board = Board(monkeypatch)
    scanner, digitizer = opened(cfg)
    run(scanner, digitizer, make_plan(cfg))
    board.fail = True
    end = time.monotonic() + 5
    while not scanner.problem and time.monotonic() < end:
        time.sleep(0.01)
    assert "underflow" in scanner.problem
    scanner.set_shutter(True)
    scanner.stop()
    assert board.levels["Dev1/port0/line7"] is False and board.volts["Dev1/ao0"] == 0


def test_the_mirror_gets_0_v_also_if_the_failure_shows_only_at_the_end(cfg, monkeypatch):
    Board(monkeypatch)
    scanner = opened(cfg)[0]
    scanner.start(make_plan(cfg))
    task, closed = scanner.task, []

    class Failed:
        @property
        def total_samp_per_chan_generated(self):
            raise RuntimeError("underflow")

        def close(self):
            closed.append(True)
    failed = Failed()
    failed.out_stream = failed
    scanner.task = failed
    scanner.stop()
    assert closed and scanner.task is None
    task.close()


def test_refused_before_the_mirror_gets_a_voltage(cfg, monkeypatch):
    board = Board(monkeypatch)
    for key, value, words in (("fast_limit_v", 1.0, "fast axis"), ("frequency_hz", 2600, "can break"), ("fast_v", None, "mems.fast_v"), ("slow_filter_hz", None, "filter clock")):
        c = copy.deepcopy(cfg)
        c["mems"][key] = value
        with pytest.raises(RuntimeError, match=words):
            drivers.connect(c, "scanner")
    assert board.volts == {} and board.levels.get("Dev1/port0/line6") is not True


# ------------------------------------------------------------------ the focus lens
def test_curve_of_the_lens(cfg):
    with_lens(cfg)
    assert lens.reach(cfg) == (-100, 100) and lens.volts(cfg, 50) == pytest.approx(6.5) and lens.rest_um(cfg) == -100
    with pytest.raises(ValueError, match="reaches -100 to 100"):
        lens.volts(cfg, 101)
    for curve, words in (([[0, 0]], "two pairs"), ([[0, 0], [5, 10], [3, 20]], "one direction"), ([[0, 0], [11, 10]], "allowed"), ([], "no curve")):
        cfg["lens"]["curve"] = curve
        with pytest.raises(ValueError, match=words):
            lens.curve(cfg)
    cfg["lens"].update(curve=[[0, 0], [5, 10]], highest_v=float("nan"))
    with pytest.raises(ValueError, match="allowed"):
        lens.curve(cfg)
    cfg["lens"]["highest_v"] = 10.0
    cfg["lens"]["curve"], cfg["scan"]["mirrors"] = [[0, 0], [5, 10]], RESONANT
    with pytest.raises(ValueError, match="MEMS"):
        make_plan(cfg)


def test_planes_and_focus_of_the_lens(cfg, monkeypatch):
    board = Board(monkeypatch)
    with_lens(cfg, layers=3)
    world = np.zeros(len(WORLD))
    scanner, digitizer = opened(cfg, world)
    stage = drivers.connect(cfg, "stage", world=world)[0]
    assert not stage.released  # no control box, so nobody has to press Take control
    assert stage.position() == {"z_fine": -100.0} and board.volts["Dev1/ao2"] == 1.0
    stage.move_to({"z_fine": -40.0})
    assert stage.position() == {"z_fine": -100.0}  # not before the board has done it
    scanner.rest()
    assert stage.position() == {"z_fine": -40.0} and board.volts["Dev1/ao2"] == pytest.approx(2.8)
    plan = make_plan(cfg)
    assert plan.planes_um == (0, 30, 60) and plan.layer_um == 30
    run(scanner, digitizer, plan)
    per_frame = 62 * 40
    v = board.played()[2][:3 * per_frame].reshape(3, -1)
    for row, um in zip(v, (-40, -10, 20)):
        assert np.allclose(row[200:], lens.volts(cfg, um))  # each plane its own voltage, reached in the flyback
    stage.move_to({"z_fine": 10.0})  # while it scans
    end = time.monotonic() + 3
    while stage.read()["z_fine"] != 10.0 and time.monotonic() < end:
        time.sleep(0.01)
    assert stage.read()["z_fine"] == 10.0 and not stage.released
    assert board.played()[2].max() == pytest.approx(float(lens.volts(cfg, 70)))
    stage.move_to({"z_fine": 60.0})  # the last plane would be at 120: not taken, the lens stays
    time.sleep(0.5)
    assert stage.read()["z_fine"] == 10.0 and not scanner.problem
    with pytest.raises(ValueError, match="allowed travel"):
        stage.move_to({"z_fine": 130.0})
    scanner.close()
    with pytest.raises(RuntimeError, match="not connected"):
        stage.position()


# ------------------------------------------------------------------ a new setup, simulated
def new_setup(tmp_path, lens_too=True, **more):
    c = make(tmp_path, **more)
    c["hardware"].update(scanner="ni-mems", digitizer="ni-analog-pmts", **({"stage": "focus-lens"} if lens_too else {}))
    c["hardware"]["opto"] = False
    miniscope(c, pixels=128, lines=128, flyback=8)
    c["acquisition"].update(roi=None, duration_s=1.0)
    c["scan"].update(mirrors=RESONANT, um_per_px=[3.5, 3.5])  # the scanner in devices/ says what it is
    return c


def test_recording_with_a_miniscope(tmp_path):
    e = TwoPhotonEngine(new_setup(tmp_path))
    try:
        e.wait_ready()
        assert e.cfg["scan"]["mirrors"] == MEMS and e.cfg["lens"]["present"]
        e.poll()
        assert not e.stage_released and not e.stage_room
        e.cfg["acquisition"].update(layers=2, plane_um=25.0)
        light(e)
        info = e.start_recording()
        r = e.wait_idle(40)
        assert r["problems"] == [] and r["frames"] == info["frames"]
        m = details(e)
        b = BinReader(m["files"]["ch525"])
        assert b.shape == (128, 128) and b.total == 2 * r["frames"] and all(b.frame(i).max() > 100 for i in range(b.total))
        ini = read_ini(m["files"]["ch525"].replace(".bin", ".ini"))
        assert ini["pyris.scan.mirrors"] == MEMS and float(ini["pyris.scan.mems_hz"]) == pytest.approx(mems.frequency(e.cfg), abs=1e-3)
        assert ini["pyris.scan.lens_planes_um"] == "0 25" and float(ini["pyris.layer_distance_um"]) == 25
        assert float(ini["pyris.resonance_hz"]) == 0 and "pyris.scan.mirror_lag_us" not in ini
        z = e.position()["z_fine"]
        e.cfg["acquisition"].update(type="z", layers=1)
        e.cfg["zseries"].update(start_um=z, stop_um=z + 20, step_um=10.0, frames=3, settle_frames=1)
        e.start_recording()
        assert e.wait_idle(40)["problems"] == []
        e.cfg["acquisition"].update(type="time", layers=4, plane_um=100.0)
        with pytest.raises(ValueError, match="focus lens reaches"):
            e.start_live()
    finally:
        c = e.shutdown()
    assert any("mirror" in item.text.lower() for item in c.items)


def test_new_setup_with_a_miniscope():
    c = newrig.empty("twophoton")
    newrig.choose(c, "scanner", "mini2p-mems-l")
    newrig.choose(c, "digitizer", "ni-analog-pmts")
    newrig.choose(c, "stage", "focus-lens")
    assert not catalogue.problems(c)
    missing = " ".join(catalogue.missing(c))
    for words in ("Fast axis of the mirror", "Slow axis of the mirror", "Fast axis, amplitude", "Most that the fast axis may get", "Focus lens"):
        assert words in missing
    assert "resonant" not in missing.lower() and "FPGA" not in missing and "Galvo" not in missing
