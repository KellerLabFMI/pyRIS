"""Cameras without a trigger input: they run at their own rate, and their exposure output switches the LEDs."""

import copy
import csv
import json
import queue
import sys
import time
import types
from pathlib import Path

import numpy as np
import pytest

from pyris import drivers, rigs
from pyris.engine.config import DEFAULTS, complete, load_config
from pyris.engine.engine import Engine
from pyris.engine.exposure_log import BLANK, ExposureFollower, FrameAssigner
from pyris.engine.timing import AcqParams, SensorModel, solve
from pyris.engine.waveforms import ExposureClocked, Generator, OutputLines
from pyris.engine.widfile import WidReader


def config(tmp_path=None, wired="PFI0", mode="minimal_crosstalk", channels="multiplexed", exposure_ms=5.0, **simulation):
    cfg = complete(copy.deepcopy(DEFAULTS))
    cfg["hardware"].update(camera="simulated", board="simulated", laser="simulated", opto=False)
    cfg["cameras"][1]["installed"] = False
    cfg["board"].update(frames_started_by="camera", camera_exposure_in=[wired, ""])
    cfg["acquisition"].update(channel_mode=channels, mode=mode, exposure_ms=exposure_ms, binning=4,
                              roi=[824, 824, 400, 400])
    cfg["simulation"].update(simulation)
    if tmp_path is not None:
        cfg.update(save_folder=str(tmp_path), test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"), records_folder=str(tmp_path / "records"), min_free_disk_gb=0)
        cfg["calibration"]["file"] = str(tmp_path / "cal.yaml")
        cfg["storage"]["save_details"] = True
    return cfg


def plan(cfg, **kw):
    p = AcqParams.from_config(cfg)
    for k, v in kw.items():
        setattr(p, k, v)
    return solve(p, SensorModel.from_config(cfg))


# ---------------------------------------------------------------------------- timing and patterns
def test_what_the_board_cannot_follow_is_refused_with_the_reason():
    assert plan(config()).ok and plan(config(channels="single")).ok
    assert plan(config(wired="", mode="simultaneous", channels="single")).ok  # one LED that stays on
    assert "exposure output" in plan(config(wired="")).errors[0]
    assert "exposure output" in plan(config(wired="", channels="single")).errors[0]
    assert "minimal crosstalk" in plan(config(mode="sequential")).errors[0]
    cfg = config(channels="separate")
    cfg["cameras"][1]["installed"] = True
    assert "one camera" in plan(cfg).errors[0]
    cfg["board"]["frames_started_by"] = "cable"
    with pytest.raises(ValueError, match="board or camera"):
        plan(cfg)


@pytest.mark.parametrize("enforce, exposure_ms, fps", [("exposure", 5.0, 0), ("exposure", 20.0, 0), ("fps", 0, 20.0), ("fps", 0, 60.0)])
def test_every_exposure_plays_the_light_of_its_own_channel(enforce, exposure_ms, fps):
    cfg = config(exposure_ms=exposure_ms or 5.0)
    s = plan(cfg, enforce=enforce, **({"fps": fps} if fps else {}))
    assert s.ok and s.cycle_ticks % 2 == 0
    lines = OutputLines.from_config(cfg)
    assert lines.camera_trigger == [None, None]  # their lines are free
    gen = ExposureClocked(s, lines, 5, 0)
    period = s.cycle_ticks // 2
    assert s.exposure_ticks <= gen.burst_ticks <= period - 10
    line = 1  # one row time
    for k in range(10):
        d = gen.burst(k)
        own, other = (((d >> lines.led[j]) & 1).astype(bool) for j in (k % 2, 1 - k % 2))
        on = np.flatnonzero(own) + gen.FIRST  # ticks after the edge
        assert not other.any() and on[0] >= s.readout_ticks + line and on[-1] < s.exposure_ticks
        assert len(on) == s.lit_ticks[k % 2]  # while all rows expose, and as long as planned
        assert not own[-1]  # dark until the next exposure, whenever it comes
    assert not gen.burst(10).any() and gen.n_bursts == 10
    assert gen.waiting_word() == 0


def test_an_led_that_stays_on_is_on_before_the_first_exposure():
    cfg = config(mode="simultaneous", channels="single")
    lines = OutputLines.from_config(cfg)
    gen = ExposureClocked(plan(cfg), lines, 5, 0)
    assert gen.waiting_word() == 1 << lines.led[0]
    assert all(((gen.burst(k) >> lines.led[0]) & 1).all() for k in range(5))


@pytest.mark.parametrize("mode, channels", [("minimal_crosstalk", "multiplexed"), ("simultaneous", "single")])
def test_recording_trigger_rises_once_per_file(mode, channels):
    cfg = config(mode=mode, channels=channels, exposure_ms=30.0)
    s = plan(cfg)
    lines = OutputLines.from_config(cfg)
    gen = ExposureClocked(s, lines, 9, 0, recording_signal=True, active_signal=True, cycles_per_file=3, file_gap_s=1e-5)
    d = gen.bursts(0, gen.n_bursts)
    high = np.concatenate([[0], (d >> lines.recording) & 1]).astype(int)
    rises = np.flatnonzero(np.diff(high) > 0)
    assert list(rises) == [k * 3 * len(gen.starts) * gen.burst_ticks for k in range(3)]
    assert ((d >> lines.active) & 1).all()


# ---------------------------------------------------------------------------- which exposure is which channel
def follow(edges, n_out=2, period=1000.0, burst=980):
    f = ExposureFollower(n_out, period, burst)
    f.edges(edges)
    return f, [e and e[:2] for e in f.played(f.bursts, last=True)]


def test_exposures_go_to_the_channel_whose_led_was_on():
    f, got = follow([5000 + 1003 * k for k in range(6)])  # the camera's clock is a little slower
    assert got == [(0, 0), (0, 1), (1, 0), (1, 1), (2, 0), (2, 1)] and not f.unseen and not f.extra
    assert f.measured_period == 1003


def test_an_exposure_that_the_board_did_not_see_shifts_the_leds_and_the_log_says_so():
    f, got = follow([1000 * k for k in range(8) if k != 3])
    # after the unseen exposure 3 the LEDs are one frame late: exposure 4 has LED 1
    assert got == [(0, 0), (0, 1), (1, 0), None, (2, 1), (2, 0), (3, 1), (3, 0)] and f.unseen == 1


def test_a_pulse_within_a_pattern_starts_nothing():
    f, got = follow([0, 1000, 1400, 2000, 3000])
    assert got == [(0, 0), (0, 1), (1, 0), (1, 1)] and f.extra == [1400]


def test_a_pulse_before_the_camera_runs_does_not_swap_the_channels():
    f, got = follow([0, 3400, 4400, 5400])  # the first one played the pattern of LED 0, but no frame belongs to it
    assert got == [(0, 1), (0, 0), (1, 1)] and f.extra == [0] and f.measured_period == 1000


def test_the_log_waits_until_a_pattern_has_been_played():
    f = ExposureFollower(1, 1000.0, 980)
    f.edges([0])
    assert f.played(1) == []  # could still be a pulse before the camera runs
    f.edges([1000, 2000])
    assert [e[:2] for e in f.played(2)] == [(0, 0), (1, 0)] and f.played(2) == [] and len(f.played(3)) == 1


def test_frames_keep_their_channel_with_losses_everywhere():
    """The first image is lost on the way, exposure 3 is dark, and image 8 is lost."""
    _, log = follow([1000 * k for k in range(12) if k != 3])
    a = FrameAssigner(2, 6, camera_timed=True)
    a.add_log(("exp", log))
    a.add_log(("end", {"exposures": 12, "cycles": 6}))
    for image in (n for n in range(1, 16) if n not in (1, 8)):  # the camera runs on after the board has ended
        a.add_frame(np.full((1, 1), image), image, 0.0)
    rows = a.ready(0.0) + a.pad_end()
    assert a.complete() and not a.fallback and not a.notes
    led = {e + 1: x[1] for e, x in enumerate(log) if x}
    for k in (0, 1):
        mine = [(r["frame"], f) for c, f, r in rows if c == k]
        assert [n for n, _ in mine] == list(range(6))  # every frame number once, in order
        assert all(led[int(f[0, 0])] == k for _, f in mine if f is not None)
    assert sum(r["status"] == BLANK for _, _, r in rows) == 3


# ---------------------------------------------------------------------------- whole recordings, simulated
@pytest.fixture
def start():
    engines = []

    def make(cfg):
        e = Engine(cfg)
        engines.append(e)
        e.wait_ready()
        return e
    yield make
    for e in engines:
        e.shutdown()


def record(e, seconds):
    names = e.start_recording(duration_s=seconds)["names"]
    end = time.time() + seconds + 30
    while e.state != "idle" and time.time() < end:
        e.poll()
        time.sleep(0.02)
    assert e.state == "idle"
    with open(names["json"], encoding="utf-8") as f:
        return names, json.load(f), e.last_result


def rows(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def brightness(path):
    r = WidReader(path)
    return np.array([float(np.asarray(r.frame(i))[2:].mean()) for i in range(len(r))])


@pytest.mark.parametrize("missed", [[], [21]])
def test_two_leds_follow_the_camera(tmp_path, start, missed):
    """The simulated camera sees its own LED brightly and the other one dimly: a swapped frame shows."""
    e = start(config(tmp_path, camera_rate=0.997, missed_triggers={0: missed}))
    e.start_live()
    time.sleep(0.3)
    e.stop()
    end = time.time() + 5
    while time.time() < end and e.state != "idle":
        e.poll()
    names, meta, result = record(e, 2.0)
    n = meta["frames_per_channel"]
    a, b = brightness(names["wid0"]), brightness(names["wid1"])
    assert len(a) == len(b) == n
    listed = Path(names["frames0"]).exists()  # only if a frame was lost
    assert listed == bool(result["lost_in"]) == Path(names["frames1"]).exists() and (listed or not missed)
    blank = [[r["status"] == BLANK for r in rows(names[f"frames{k}"])] if listed else [False] * n for k in (0, 1)]
    lit_a, lit_b = a[~np.array(blank[0])], b[~np.array(blank[1])]
    assert lit_a.min() > 2 * lit_b.max() and lit_b.min() > 100.5
    ticks = [int(r["exposure_tick"]) for r in rows(names["frames0"]) if r["exposure_tick"]] if listed else []
    assert ticks == sorted(ticks) and bool(ticks) == listed
    told = meta["board"]["camera_period_s"]
    assert told["measured"] == pytest.approx(told["told_by_camera"], rel=1e-3)
    assert told["told_by_camera"] == pytest.approx(told["planned"] / 0.997, rel=1e-6)
    if missed:
        assert sum(blank[0]) + sum(blank[1]) >= 1 and any("did not see 1 exposures" in p for p in result["problems"])
    else:
        assert not result["problems"] and not any(blank[0] + blank[1])


def test_one_led_that_stays_on_needs_no_exposure_output(tmp_path, start):
    e = start(config(tmp_path, wired="", mode="simultaneous", channels="single"))
    names, meta, result = record(e, 1.0)
    assert not result["problems"]
    b = brightness(names["wid0"])
    assert len(b) == meta["frames_per_channel"] and b.min() > 0.9 * b.max()  # lit from the first to the last frame
    assert not Path(names["frames0"]).exists() and "not known" in meta["board"]["frame_tick"]


def test_stop_keeps_only_frames_with_their_light(tmp_path, start):
    e = start(config(tmp_path))
    names = e.start_recording(duration_s=60)["names"]
    end = time.time() + 1.5
    while time.time() < end:
        e.poll()
        time.sleep(0.02)
    e.stop()
    end = time.time() + 20
    while e.state != "idle" and time.time() < end:
        e.poll()
        time.sleep(0.02)
    a, b = brightness(names["wid0"]), brightness(names["wid1"])
    assert len(a) > 10 and abs(len(a) - len(b)) <= 1
    assert a.min() > 2 * b.max() and b.min() > 100.5


def test_an_exposure_output_that_is_not_wired_ends_the_recording(tmp_path, start):
    e = start(config(tmp_path, missed_triggers={0: list(range(5000))}))
    e.start_recording(duration_s=60)
    end = time.time() + 25
    while e.state != "idle" and time.time() < end:
        e.poll()
        time.sleep(0.02)
    assert e.state == "idle" and any("does not reach PFI0" in text for _, _, text in e.log)


def test_a_camera_that_is_too_fast_is_refused(tmp_path, start):
    e = start(config(tmp_path, camera_rate=1.1))
    with pytest.raises(RuntimeError, match="does not fit"):
        e.start_recording(duration_s=5)
    end = time.time() + 10
    while e.state != "idle" and time.time() < end:
        e.poll()
        time.sleep(0.02)
    assert e.state == "idle"


def test_opto_and_calibration_are_refused(tmp_path, start):
    from pyris.engine.opto import StimEvent
    cfg = config(tmp_path)
    cfg["hardware"]["opto"] = True
    e = start(cfg)
    e.opto_plan.events.append(StimEvent(0.1, ["spot"]))
    with pytest.raises(ValueError, match="own rate"):
        e.start_recording(duration_s=1)
    with pytest.raises(RuntimeError, match="own rate"):
        e.run_calibration()


@pytest.mark.parametrize("setup", ["rig1-wf-optostim", "rig2-wf-1c", "rig8-wf-2c", "rig1-wf-1c-4x"])
def test_setups_without_a_trigger_have_a_timing(setup):
    rig = rigs.rigs()[setup]
    cfg = load_config(str(rig.path))
    assert cfg["board"]["frames_started_by"] == "camera"
    drivers.apply(cfg, cfg["hardware"]["usual_camera"])
    assert plan(cfg).ok, plan(cfg).errors


# ---------------------------------------------------------------------------- NI board, with a stand-in for the driver
class FakeTask:
    """Plays a burst for each exposure edge, as the counter does. Exposures come one per look at the task."""
    made = {}
    order = []
    lost_bursts = 0  # patterns that are not played although an exposure came

    def __init__(self, name=""):
        self.name, self.settings, self.data, self.edges = name, {}, [], 0
        if name:
            FakeTask.made[name] = self
        me, note = self, self.settings
        ch = types.SimpleNamespace()
        note["channel"] = ch
        self.do_channels = types.SimpleNamespace(add_do_chan=lambda n, **k: note.update(line=n))
        self.ci_channels = types.SimpleNamespace(add_ci_count_edges_chan=lambda n, **k: note.update(counter=n) or ch)
        self.co_channels = types.SimpleNamespace(add_co_pulse_chan_time=lambda n, **k: note.update(counter=n, **k) or ch)
        self.timing = types.SimpleNamespace(cfg_samp_clk_timing=lambda rate, source="own", **k: note.update(clock=source),
                                            cfg_implicit_timing=lambda **k: note.update(k))
        self.triggers = types.SimpleNamespace(start_trigger=types.SimpleNamespace(
            cfg_dig_edge_start_trig=lambda t: note.update(trigger=t)))

        class Stream:
            task = me

            @property
            def avail_samp_per_chan(_):
                me.edges += 1
                return 1

            @property
            def total_samp_per_chan_generated(_):
                bursts = FakeTask.made["pyris_exposures"].edges - FakeTask.lost_bursts
                return max(0, bursts) * FakeTask.made["pyris_burst"].settings["samps_per_chan"]

            @property
            def space_avail(_):
                return _.output_buf_size - (sum(len(d) for d in me.data) - _.total_samp_per_chan_generated)
        self.in_stream = self.out_stream = Stream()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def write(self, data, auto_start=False):
        FakeTask.order.append(f"static {data}")

    def read(self, number_of_samples_per_channel):
        return [1000 * self.edges]  # 100 kHz clock, an exposure every 10 ms

    def start(self):
        FakeTask.order.append(self.name)

    def stop(self):
        pass

    def close(self):
        pass


@pytest.fixture
def ni(monkeypatch):
    class Any:
        def __getattr__(self, k):
            return k

    class Writer:
        def __init__(self, stream, auto_start=False):
            self.task = stream.task

        def write_many_sample_port_uint32(self, d, timeout=0):
            self.task.data.append(d)
    mods = {n: types.ModuleType(n) for n in ("nidaqmx", "nidaqmx.constants", "nidaqmx.system", "nidaqmx.stream_writers")}
    mods["nidaqmx"].Task = FakeTask
    for k in ("AcquisitionType", "LineGrouping", "RegenerationMode", "Edge"):
        setattr(mods["nidaqmx.constants"], k, Any())
    mods["nidaqmx.stream_writers"].DigitalSingleChannelWriter = Writer
    mods["nidaqmx.system"].Device = lambda n: types.SimpleNamespace(product_type="PCIe-test", do_max_rate=1e6)
    mods["nidaqmx"].system, mods["nidaqmx"].constants = mods["nidaqmx.system"], mods["nidaqmx.constants"]
    for name, m in mods.items():
        monkeypatch.setitem(sys.modules, name, m)
    FakeTask.made, FakeTask.order, FakeTask.lost_bursts = {}, [], 0


def test_ni_board_plays_a_pattern_for_each_exposure(ni):
    from pyris.drivers.board.ni import NiBoard
    cfg = config(exposure_ms=2.0)
    q = queue.Queue()
    b = NiBoard(cfg, [q, None])
    b.open()
    gen = ExposureClocked(plan(cfg, enforce="fps", fps=50.0), b.lines, 200, 0)  # 400 exposures, 100 per second
    gen.exposure_log = (0,)
    FakeTask.order.clear()
    b.run(gen)
    b.wait_playing(gen)
    b._thread.join(20)
    assert b.error is None and not b.running
    assert FakeTask.order[:4] == ["static 0", "pyris_do", "pyris_exposures", "pyris_burst"]  # the counter starts last
    burst, times, do = (FakeTask.made[k].settings for k in ("pyris_burst", "pyris_exposures", "pyris_do"))
    assert burst["trigger"] == times["clock"] == "/Dev1/PFI0" and burst["samps_per_chan"] == gen.burst_ticks
    assert {burst["counter"], times["counter"]} == {"Dev1/ctr0", "Dev1/ctr1"} and do["clock"] == "/Dev1/Ctr0InternalOutput"
    out = np.concatenate(FakeTask.made["pyris_do"].data)
    assert np.array_equal(out[:gen.total_ticks], gen.bursts(0, gen.n_bursts))
    log = []
    while not q.empty():
        kind, data = q.get()
        log += data if kind == "exp" else []
    assert [e[:2] for e in log] == [(k // 2, k % 2) for k in range(400)]
    assert kind == "end" and data == {"exposures": 400, "cycles": 200}
    b.close()


def test_ni_board_ends_the_run_when_patterns_and_exposures_do_not_agree(ni):
    from pyris.drivers.board.ni import NiBoard
    cfg = config(exposure_ms=2.0)
    b = NiBoard(cfg)
    b.open()
    FakeTask.lost_bursts = 3
    b.run(ExposureClocked(plan(cfg, enforce="fps", fps=50.0), b.lines, None, 0))
    b._thread.join(20)
    assert "do not agree" in b.error and not b.running
    b.close()


# ---------------------------------------------------------------------------- boards that set their lines by software only
def by_software(tmp_path=None, led=0, **kw):
    cfg = config(tmp_path, mode="simultaneous", channels="single", **kw)  # the exposure output may be wired: it is not needed
    cfg["acquisition"]["single"] = {"camera": 0, "led": led}
    return cfg


def test_a_board_without_a_clock_is_asked_only_for_an_led_that_stays_on(tmp_path, start):
    e = start(config(tmp_path, board_clock=False))
    assert "Single channel" in e.plan().errors[0]
    with pytest.raises(ValueError, match="no clock"):
        e.start_recording(duration_s=1)
    with pytest.raises(ValueError, match="no clock"):
        e.start_live()
    assert e.state == "idle"


@pytest.mark.parametrize("led", [0, 1])
def test_one_led_by_software_for_the_whole_recording(tmp_path, start, led):
    cfg = by_software(tmp_path, led, board_clock=False)
    cfg["leds"][led]["suffix"] = f"light{led}"
    e = start(cfg)
    names, meta, result = record(e, 1.5)
    assert not result["problems"]
    b = brightness(names["wid0"])
    assert len(b) == meta["frames_per_channel"] and b.min() > 0.9 * b.max()
    assert (e.board_static["leds"], list(e.static_state[:2])) == ([False] * len(cfg["leds"]), [0.0, 0.0])
    # one camera for several LEDs: the file is named after the light, unless it is the camera's own
    assert ("light1" in Path(names["wid0"]).name) == (led == 1)


@pytest.mark.parametrize("stalls", [False, True])
def test_the_start_signal_by_software_drops_before_every_file(stalls):
    from pyris.drivers.board.simulated import SimulatedBoard
    cfg = by_software(board_clock=False, exposure_ms=20.0)
    b, sent = SimulatedBoard(cfg), []
    s = plan(cfg)
    gen = Generator(s, b.lines, None, until_stopped=True, recording_signal=True, active_signal=True, cycles_per_file=5, file_gap_s=0.01)
    gen.camera_waits = True

    def put(word):
        sent.append((time.perf_counter(), word))
        if stalls and len(sent) == 2:
            time.sleep(3.5 * gen.file_ticks / b.rate)  # the computer is busy for longer than three files
    b._hw_static = lambda word, galvo: put(word)
    b.run(gen)
    b.wait_playing(gen)
    assert b.running
    time.sleep(6 * gen.file_ticks / b.rate)
    b.stop()
    assert b.error is None
    led, rec = 1 << b.lines.led[0], 1 << b.lines.recording
    *run, last = sent[1:]  # sent[0]: before the run
    assert last[1] == 0 and all(w & led for _, w in run)
    high = [bool(w & rec) for _, w in run]
    assert high == [k % 2 == 0 for k in range(len(high))] and high.count(False) >= 4
    for (t0, w0), (t1, _) in zip(run, run[1:]):
        if not w0 & rec:
            assert t1 - t0 >= gen.file_gap / b.rate - 1e-3


def test_ni_board_sets_only_the_lines_that_are_entered(ni, monkeypatch):
    from pyris.drivers.board.ni import NiBoard
    lines = {}

    class Task:
        def __init__(self, name=""):
            self.mine = []
            self.do_channels = types.SimpleNamespace(add_do_chan=self.add)

        def add(self, line, **_):
            self.mine.append(line)
            lines[line] = channel = types.SimpleNamespace(value=None)
            return channel

        def write(self, values, auto_start=False):
            for line, v in zip(self.mine, values if isinstance(values, list) else [values]):
                lines[line].value = v

        def __enter__(self):
            return self

        def __exit__(self, *_): ...
    monkeypatch.setattr(sys.modules["nidaqmx"], "Task", Task)
    sys.modules["nidaqmx.constants"].DigitalDriveType = types.SimpleNamespace(ACTIVE_DRIVE="active")
    for model, drive in (("USB-6009", "active"), ("USB-6001", None)):
        sys.modules["nidaqmx.system"].Device = lambda n, m=model: types.SimpleNamespace(product_type=m)  # it has no do_max_rate
        cfg = by_software()
        cfg["board"].update(recording_trigger_line="port0/line0", acquisition_active_line="", laser_line="")
        for led, line in zip(cfg["leds"], ("port0/line1", "port0/line2")):
            led["do_line"] = line
        cfg["leds"] = cfg["leds"][:2]
        lines.clear()
        b = NiBoard(cfg)
        b.open()
        assert not b.clocked and set(lines) == {f"Dev1/port0/line{k}" for k in (0, 1, 2)}
        assert all(getattr(c, "do_output_drive_type", None) == drive for c in lines.values())
        s = plan(cfg)
        gen = Generator(s, b.lines, None, until_stopped=True, recording_signal=True, cycles_per_file=10000)
        gen.camera_waits = True
        b.run(gen)
        b.wait_playing(gen)
        assert [lines[f"Dev1/port0/line{k}"].value for k in (0, 1, 2)] == [True, True, False]
        b.stop()
        assert b.error is None and not any(c.value for c in lines.values())
        b.run(Generator(plan(config()), b.lines, None))  # LEDs that take turns: never by software
        b._thread.join(10)
        assert "no clock" in b.error and not any(c.value for c in lines.values())
        b.close()


# ---------------------------------------------------------------------------- the cameras' own settings
def test_pco_camera_gets_the_delay_that_gives_the_planned_rate():
    from pyris.drivers.camera.pco import PcoCamera

    class Sdk:
        """Starts the next frame when the readout is over (10 ms) or after delay and exposure (5 ms)."""
        def get_coc_runtime(self):
            return {"coc runtime": max(0.010, cam.cam.delay_time + 0.005) + 20e-6}

        def arm_camera(self):
            pass
    cam = PcoCamera(config(), 0)
    cam.cam, cam.exposure_s = types.SimpleNamespace(sdk=Sdk(), delay_time=0.0), 0.005
    assert cam._set_period(0.0125) == pytest.approx(0.0125, abs=2e-6)
    assert cam._set_period(0.009) == pytest.approx(0.01002)  # cannot be faster: said, not hidden


def test_photometrics_camera_exposes_through_the_rest_of_the_period():
    from pyris.drivers.camera.photometrics import PhotometricsCamera
    cfg = config()
    drivers.apply(cfg, "prime-95b")
    cfg["acquisition"]["roi"] = None
    s = plan(cfg)
    cam = PhotometricsCamera(cfg, 0)
    cam.const, cam._raw_data_only = types.SimpleNamespace(EXPOSE_OUT_ANY_ROW=2, EXT_TRIG_EDGE_RISING=1, EXT_TRIG_INTERNAL=0,
                                                          EXP_RES_ONE_MICROSEC=1), lambda: None
    cam.cam = types.SimpleNamespace(reset_rois=lambda: None, set_roi=lambda *_: None)
    cam.configure([0, 0, 1200, 1200], 1, s.exposure_s, "internal", 2 * s.fps)
    sensor = SensorModel.from_config(cfg)
    period = cam.exposure_s + s.readout_s + sensor.frame_overhead_s
    assert not sensor.readout_overlap
    assert cam.cam.exp_mode == 0 and cam.exposure_s >= s.exposure_s - 1e-9
    assert period == pytest.approx(s.cycle_s / 2, rel=1e-3)
