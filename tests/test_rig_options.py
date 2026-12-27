"""Rigs without opto stimulation or without a second camera, the recording trigger, and outputs by hand."""

import copy
import os
import subprocess
import sys
import textwrap
import time
import types

import numpy as np
import pytest

from pyris.drivers.board.ni import NiBoard
from pyris.drivers.board.simulated import SimulatedBoard
from pyris.engine import alone
from pyris.engine.board import hand_outputs
from pyris.engine.config import REPO_ROOT, complete, load_config
from pyris.engine.engine import Engine
from pyris.engine.timing import AcqParams, Roi, SensorModel, solve
from pyris.engine.waveforms import Generator, OutputLines, SineGenerator, pulse_generator
from pyris.engine.widfile import WidReader


def config(tmp_path, **hardware):
    cfg = load_config(str(tmp_path / "none.yaml"))
    cfg["save_folder"] = str(tmp_path)
    cfg["test_stack_id_folder"] = str(tmp_path / "ids")
    cfg["lost_frames_folder"] = str(tmp_path / "lost")
    cfg["records_folder"] = str(tmp_path / "records")
    cfg["min_free_disk_gb"] = 0
    cfg["calibration"]["file"] = str(tmp_path / "cal.yaml")
    cfg["acquisition"].update(roi=[896, 960, 256, 128], exposure_ms=5.0)
    cfg["simulation"]["prerendered"] = True
    cfg["hardware"].update(hardware)
    return cfg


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


def settle(e, s=0.6):
    t = time.time()
    while time.time() - t < s:
        e.poll()
        time.sleep(0.02)


# ------------------------------------------------------------------ rigs
def test_opto_line_on_the_auxiliary_board(tmp_path, start):
    """Laser, galvos and the board's analog outputs are left alone; only the Stim page says who controls them."""
    from PySide6 import QtWidgets

    from pyris.gui.main_window import PAGES, MainWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = config(tmp_path, opto_from="aux")
    assert OutputLines.from_config(cfg).laser is None and not NiBoard(cfg)._ao_names()
    e = start(cfg)
    with pytest.raises(RuntimeError, match="auxiliary computer"):
        e.set_static(laser=True)
    e.stim.add("opto")
    w = MainWindow(e)
    try:
        w.show()
        assert w.page_list.item("Calibration").isHidden() and not w.page_list.item("Stim").isHidden()
        w.show_page("Stim")
        w.stim.select("opto")
        for _ in range(10):
            app.processEvents()
            time.sleep(0.02)
        view = w.stim.views["opto"]
        assert view.elsewhere.isVisible() and "on the Listener: control it there" in view.elsewhere.text() and not view.controls.isVisible()
        w.stim.buttons["opto"].click()
        assert not e.stim.uses("opto") and w.stim.use_btns["opto"].isHidden()
        e.start_recording(duration_s=0.5)
        assert e.wait_idle(30)["problems"] == []
    finally:
        w.close()


@pytest.mark.parametrize("missing", [0, 1])
def test_one_camera_without_opto(tmp_path, start, missing):
    cfg = config(tmp_path, opto=False)
    cfg["cameras"][missing]["installed"] = False
    there = 1 - missing
    e = start(cfg)
    assert list(e.cam_proc) == [there] and not [t for _, level, t in e.log if level != "INFO"]
    e.start_recording(duration_s=0.5)
    r = e.wait_idle(30)
    assert r["problems"] == [] and list(r["channels"]) == [cfg["cameras"][there]["suffix"]]
    # both LEDs on the one camera, shown in two places
    cfg["acquisition"].update(channel_mode="multiplexed", multiplexed={"camera": there, "leds": [0, 1]})
    e.start_live()
    settle(e)
    e.stop()
    settle(e, 0.3)
    e.start_recording(duration_s=0.5)
    r = e.wait_idle(30)
    assert r["problems"] == [] and len(r["channels"]) == 2
    with pytest.raises(RuntimeError, match="no opto"):
        e.set_static(galvo=(0, 0))
    assert "laser" not in {o["key"] for o in e.outputs()}


def test_config_file_with_one_camera_only(tmp_path, start):
    cfg = config(tmp_path)
    cfg["cameras"] = cfg["cameras"][:1]
    cfg["acquisition"].update(channel_mode="multiplexed")
    e = start(complete(cfg))
    e.start_recording(duration_s=0.3)
    assert e.wait_idle(30)["problems"] == []


def test_a_camera_that_does_not_open_leaves_the_other_usable(tmp_path, start):
    cfg = config(tmp_path)
    cfg["simulation"]["not_connected"] = ["camera 1"]
    e = start(cfg)
    assert e.state == "idle" and "1" in str(list(e.cam_error))
    with pytest.raises(RuntimeError, match="Camera 1 .* is not connected"):
        e.start_recording(duration_s=0.3)
    assert e.state == "idle"
    cfg["acquisition"].update(channel_mode="single", single={"camera": 0, "led": 0})
    e.start_recording(duration_s=0.3)
    assert e.wait_idle(30)["problems"] == []


def test_a_missing_board_is_said_in_words(tmp_path, start):
    cfg = config(tmp_path)
    cfg["simulation"]["not_connected"] = ["board"]
    e = start(cfg)
    with pytest.raises(RuntimeError, match="board is not connected"):
        e.start_live()
    e.connect_devices()  # tries again
    assert e.state == "starting"
    e.wait_ready()
    assert e.board_error


# ------------------------------------------------------------------ recording trigger
def _signal(gen, bit):
    do, _ = gen.chunk(0, gen.total_ticks)
    return ((do >> bit) & 1).astype(int)


@pytest.mark.parametrize("n_cycles, edges", [(100, 1), (250, 3), (300, 3)])
def test_recording_trigger_rises_once_per_file(n_cycles, edges):
    cfg = load_config("does-not-exist.yaml")
    lines = OutputLines.from_config(cfg)
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=Roi(424, 470, 1200, 1108)), SensorModel())
    gen = Generator(s, lines, n_cycles, active_signal=True, recording_signal=True, cycles_per_file=100)
    sig = _signal(gen, lines.recording)
    up, down = np.flatnonzero(np.diff(sig) == 1) + 1, np.flatnonzero(np.diff(sig) == -1) + 1
    assert list(up) == [gen.preroll + k * 100 * s.cycle_ticks for k in range(edges)]  # with the first trigger
    assert list(up[1:] - down[:-1]) == [1000] * (edges - 1)  # 10 ms low before the next file
    assert down[-1] == gen.preroll + gen.active_end  # until the last frame has been read out
    pieces = np.concatenate([gen.chunk(i, 777)[0] for i in range(0, gen.total_ticks, 777)])[:gen.total_ticks]
    assert np.array_equal((pieces >> lines.recording) & 1, sig)  # the same however it is cut
    live = Generator(s, lines, None, active_signal=True)
    assert not ((live.chunk(0, 50000)[0] >> lines.recording) & 1).any()


# ------------------------------------------------------------------ outputs by hand
def test_every_output_can_be_switched_and_a_run_switches_them_off(tmp_path, start):
    cfg = config(tmp_path)
    cfg["shutters"] = [{"name": "Laser shutter", "line": "port0/line7", "mode": "auto", "covers": ["laser"]}]
    e = start(cfg)
    keys = [o["key"] for o in e.outputs()]
    assert keys == ["led:0", "led:1", "laser", "shutter:Laser shutter", "camera:0", "camera:1", "recording", "active",
                    "galvo:x", "galvo:y"]
    assert next(o["name"] for o in e.outputs() if o["key"] == "recording") == "pyRIS start trigger out"
    for k in keys:
        e.set_output(k, True, 2.0)
    settle(e)
    assert all(o["on"] for o in e.outputs()) and e.laser.emission and e.laser.power_mw == 2.0
    with pytest.raises(ValueError):
        e.set_output("laser", True, cfg["laser"]["max_power_mw"] + 1)
    e.start_recording(duration_s=0.3)
    assert not e.laser.emission
    assert e.wait_idle(30)["problems"] == []
    settle(e)
    assert not any(o["on"] for o in e.outputs())


def test_static_word_of_the_board():
    cfg = load_config("does-not-exist.yaml")
    b = SimulatedBoard(cfg)
    b.open()
    b.set_static(leds={1: True}, tests={"recording": True, "camera:0": True})
    assert b._static_word() == 1 << 3 | 1 << 6 | 1 << 0
    b.set_static(leds={0: True}, tests={"recording": False})
    assert b._static_word() == 1 << 3 | 1 << 2 | 1 << 0
    b.make_safe()
    assert b._static_word() == 0
    assert set(hand_outputs(b.lines)) == {"camera:0", "camera:1", "recording", "active"}


def test_galvo_sine():
    gen = SineGenerator(1e5, 5, (0.5, -0.5), {"x": True}, 2.0, 10.0, 0.3)
    do, ao = gen.chunk(0, 20000)
    assert (do == 5).all() and (ao[1] == -0.5).all() and (ao[2] == 0.3).all()
    assert abs(ao[0].max() - 2.5) < 1e-6 and abs(ao[0].min() + 1.5) < 1e-6
    assert np.allclose(ao[0, :10000], ao[0, 10000:])  # 10 Hz
    cut = np.concatenate([gen.chunk(i, 777)[1] for i in range(0, 20000, 777)], axis=1)[:, :20000]
    assert np.allclose(cut, ao)


@pytest.mark.parametrize("ni", [False, True])
def test_galvo_test_plays_until_stopped_and_other_outputs_keep(ni, fake_ni):
    cfg = copy.deepcopy(load_config("does-not-exist.yaml"))
    b = (NiBoard if ni else SimulatedBoard)(cfg)
    b.open()
    sine = {"amplitude_v": 1.0, "hz": 20.0}
    b.set_static(leds={0: True}, sweep={"axes": {"x": True}, **sine})
    assert b.sweeping and b._gen.word == 1 << 2
    b.set_static(sweep={"axes": {"y": True}, **sine})
    assert b.sweeping and b._gen.axes == {"x": True, "y": True} and b.static["leds"][0]
    b.set_static(leds={0: False})  # a new sine without the light
    assert b.sweeping and b._gen.word == 0
    for bad in ({"amplitude_v": 11.0, "hz": 1.0}, {"amplitude_v": 1.0, "hz": 1000.0}):
        with pytest.raises(ValueError):
            b.set_static(sweep={"axes": {"x": True}, **bad})
    assert b.sweeping and b.static["sweep"]["hz"] == 20.0  # as before
    b.set_static(sweep={"axes": {"x": False, "y": False}, **sine})
    assert not b.running and b.static["sweep"] is None and b.static["galvo"] == b.park
    b.set_static(sweep={"axes": {"x": True}, **sine})
    ended = []
    b.run(pulse_generator(cfg, b.lines, 0.01), on_done=ended.append)  # a run ends the test
    b._thread.join(20)
    assert ended == [None] and not b.sweeping and b.static["sweep"] is None
    b.close()


def test_galvo_test_that_fails_is_told_and_switches_off():
    b = SimulatedBoard(load_config("does-not-exist.yaml"))
    b.open()
    told = []
    b.on_sweep_error = told.append

    def play(gen):
        raise RuntimeError("underflow")
    b._hw_play = play
    b.set_static(leds={0: True}, sweep={"axes": {"x": True}, "amplitude_v": 1.0, "hz": 1.0})
    b._thread.join(5)
    assert told == ["RuntimeError: underflow"] and not b.running and b._static_word() == 0


def test_laser_pulse_is_timed_by_the_board():
    cfg = load_config("does-not-exist.yaml")
    lines = OutputLines.from_config(cfg)
    gen = pulse_generator(cfg, lines, 0.05, (1.0, -2.0), 3.0, {"v_per_mw": 0.1})
    do, ao = gen.chunk(0, gen.total_ticks)
    on = np.flatnonzero((do >> lines.laser) & 1)
    assert len(on) == 5000 and on[0] == gen.preroll and on[-1] - on[0] == 4999
    assert not (do & ~np.uint32(1 << lines.laser)).any()  # nothing else
    assert (ao[0, :on[-1] + 1] == 1.0).all() and (ao[1, on] == -2.0).all() and np.allclose(ao[2, on], 0.3)
    assert list(ao[:, -1]) == [*cfg["galvo"]["park_v"], 0.0]


# ------------------------------------------------------------------ faults
def test_laser_stays_off_when_the_recording_cannot_start(tmp_path, start):
    from pyris.engine.calibration import GalvoCalibration, fit_map
    from pyris.engine.opto import OptoTarget, StimEvent
    e = start(config(tmp_path))
    v = np.array([[x, y] for x in (-1, 0, 1) for y in (-1, 0, 1)], float)
    p = v * 200 + 1024
    e.calibration = GalvoCalibration(volts_to_px=fit_map(v, p, "affine"), px_to_volts=fit_map(p, v, "affine"))
    e.opto_plan.targets = [OptoTarget("A", "point", 1024, 1024)]
    e.opto_plan.events = [StimEvent(0.1, ["A"], pulse_ms=5, freq_hz=20, n_pulses=2, power_mw=3)]

    def locked(*_):
        raise RuntimeError("locked by another program")
    e._new_files, keep = locked, e._new_files
    with pytest.raises(RuntimeError, match="locked"):
        e.start_recording(duration_s=0.5)
    assert e.state == "idle" and not e.laser.emission
    e._new_files = keep
    e.laser_pulse(1024, 1024, 0.05, 1.0)
    assert e.state == "testing" and e.laser.emission
    e.wait_idle(10)
    assert not e.laser.emission


def test_the_end_of_an_earlier_run_does_not_touch_the_present_one(tmp_path, start):
    e = start(config(tmp_path))
    e.start_live()
    settle(e, 0.3)
    e.stop()  # its "run_done" is still on the way
    e.start_recording(duration_s=0.5)
    assert not e.job.get("board_done")
    assert e.wait_idle(30)["problems"] == []


def test_a_board_that_dies_ends_the_recording(tmp_path, start):
    e = start(config(tmp_path))
    e.start_recording(duration_s=60)
    settle(e)
    e.board_proc.terminate()
    r = e.wait_idle(30)
    assert any("board process ended" in p for p in r["problems"])
    assert len(WidReader(next(tmp_path.glob("*_ch525.wid")))) == r["channels"]["ch525"]["written"] > 0
    t = time.time()
    while not e.board_ok and time.time() - t < 20:  # it is opened again, which switches everything off
        e.poll()
        time.sleep(0.02)
    e.start_live()
    settle(e)
    assert e.state == "live"


def test_a_camera_without_frames_is_told_during_the_recording(tmp_path, start):
    cfg = config(tmp_path)
    cfg["simulation"]["missed_triggers"] = {1: list(range(5000))}
    e = start(cfg)
    e.start_recording(duration_s=5)
    t = time.time()
    while e.state == "recording" and not any("gets no frames" in m for _, _, m in e.log):
        e.poll()
        time.sleep(0.02)
    assert e.state == "recording" and time.time() - t < 5
    assert "Camera 1" in [m for _, level, m in e.log if level == "ERROR"][0]
    e.stop()
    e.wait_idle(30)


def test_outputs_off_and_files_closed_when_the_program_is_killed(tmp_path):
    """The camera and board processes go on with the recording (test_alone.py), but only until they are told to stop."""
    script = tmp_path / "run.py"
    script.write_text(textwrap.dedent(f"""
        import os, sys, time
        sys.path[:0] = [{str(REPO_ROOT / 'src')!r}, {str(REPO_ROOT / 'tests')!r}]
        from pathlib import Path
        if __name__ == "__main__":
            from test_rig_options import config
            from pyris.engine.engine import Engine
            e = Engine(config(Path({str(tmp_path)!r}))); e.wait_ready()
            e.start_recording(duration_s=60)
            t = time.time()
            while time.time() - t < 1.5: e.poll(); time.sleep(.02)
            print(os.getpid(), e.board_proc.pid, *[p.pid for p in e.cam_proc.values()], flush=True)
            os._exit(1)
        """), encoding="utf-8")
    program = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, text=True, env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")})
    real, *pids = [int(x) for x in program.stdout.readline().split()]  # on Windows the python of a venv is only a starter
    assert len(pids) == 3
    program.wait(60)
    t = time.time()
    while not alone.running(real) and time.time() - t < 20:
        time.sleep(0.1)
    alone.stop(real)
    t = time.time()
    while any(_alive(p) for p in pids) and time.time() - t < 20:
        time.sleep(0.2)
    assert not any(_alive(p) for p in pids)
    for ch in ("ch525", "ch610"):
        wid = next(tmp_path.glob(f"*_{ch}.wid"))
        n = len(WidReader(wid))
        assert n > 0 and wid.stat().st_size == n * WidReader(wid).record  # whole frames
        assert wid.with_suffix(".wii").exists()


def _alive(pid):
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
    if not h:
        return False
    waiting = k.WaitForSingleObject(h, 0) == 0x102  # WAIT_TIMEOUT: still running
    k.CloseHandle(h)
    return waiting


# ------------------------------------------------------------------ NI board, with a stand-in for the driver
class _FakeTask:
    made = []

    def __init__(self, name=""):
        self.name, self.chans, self.clock, self.data, self.started = name, [], None, [], None
        self.written = 0
        _FakeTask.made.append(self)
        me = self
        self.ao_channels = types.SimpleNamespace(add_ao_voltage_chan=lambda n, **k: me.chans.append(n))
        self.do_channels = types.SimpleNamespace(add_do_chan=lambda n, **k: me.chans.append(n))
        self.timing = types.SimpleNamespace(cfg_samp_clk_timing=lambda rate, source="own", **k: setattr(me, "clock", source))

        class Out:
            @property
            def total_samp_per_chan_generated(_):
                return me.written  # plays as fast as it is written

            @property
            def space_avail(_):
                return 10 ** 9
        self.out_stream = Out()
        self.out_stream.task = self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def write(self, data, auto_start=False):
        self.data.append(data)

    def start(self):
        self.started = len([t for t in _FakeTask.made if t.started is not None])

    def stop(self):
        pass

    def close(self):
        pass


@pytest.fixture
def fake_ni(monkeypatch):
    class Any:
        def __getattr__(self, k):
            return k
    ni = types.ModuleType("nidaqmx")
    ni.Task = _FakeTask
    ni.constants = types.ModuleType("nidaqmx.constants")
    for k in ("AcquisitionType", "LineGrouping", "RegenerationMode", "Edge"):
        setattr(ni.constants, k, Any())
    ni.system = types.ModuleType("nidaqmx.system")
    ni.system.Device = lambda n: types.SimpleNamespace(product_type="PCIe-test", do_max_rate=1e6)
    ni.stream_writers = types.ModuleType("nidaqmx.stream_writers")

    class Writer:
        def __init__(self, stream, auto_start=False):
            self.task = stream.task

        def write_many_sample(self, a, timeout=0):
            assert a.shape[0] == len(self.task.chans)  # as the driver demands
            self.task.data.append(a)
            self.task.written += a.shape[1]

        def write_many_sample_port_uint32(self, d, timeout=0):
            self.task.data.append(d)
            self.task.written += len(d)
    ni.stream_writers.AnalogMultiChannelWriter = ni.stream_writers.DigitalSingleChannelWriter = Writer
    for m in (ni, ni.constants, ni.system, ni.stream_writers):
        monkeypatch.setitem(sys.modules, m.__name__, m)
    _FakeTask.made = []
    return _FakeTask.made


@pytest.mark.parametrize("opto, analog_power", [(True, False), (True, True), (False, False)])
def test_ni_board_tasks(fake_ni, opto, analog_power):
    cfg = copy.deepcopy(load_config("does-not-exist.yaml"))
    cfg["hardware"]["opto"] = opto
    if analog_power:
        cfg["laser"].update(power_control="analog", analog_line="ao2")
    b = NiBoard(cfg)
    b.open()
    assert bool([t for t in fake_ni if any("ao" in c for c in t.chans)]) == opto  # no opto: AO is never touched
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=Roi(424, 470, 1200, 1108)), SensorModel())
    gen = Generator(s, b.lines, 200, recording_signal=True)  # without laser: the power row is added
    ended = []
    del fake_ni[:]
    b.run(gen, on_done=ended.append)
    b._thread.join(20)
    assert ended == [None]
    tasks = {t.name: t for t in fake_ni if t.name}
    do = tasks["pyris_do"]
    want, _ = gen.chunk(0, gen.total_ticks)
    assert np.array_equal(np.concatenate(do.data)[:gen.total_ticks], want)
    if opto:
        ao = tasks["pyris_ao"]
        assert do.clock == "/Dev1/ao/SampleClock" and ao.clock == "own" and do.started < ao.started
        assert len(ao.chans) == (3 if analog_power else 2)
    else:
        assert list(tasks) == ["pyris_do"] and do.clock == "own"
    assert fake_ni[-1].data[-1] == 0 or opto  # everything low at the end
    b.set_static(leds={0: True})
    assert [t for t in fake_ni if t.chans == ["Dev1/port0"]][-1].data == [1 << 2]


def test_a_settings_file_of_a_two_photon_setup_opens_its_engine(tmp_path, monkeypatch):
    from PySide6 import QtWidgets

    from pyris import main, rigs
    asked = []

    def load_class(name, window=False):
        asked.append(name)
        raise KeyboardInterrupt  # far enough
    monkeypatch.setattr(rigs, "load_class", load_class)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(QtWidgets, "QApplication", lambda *a: app)
    monkeypatch.setattr("labstyle.apply_style", lambda app: None)
    monkeypatch.setattr("pyris.gui.base_window.tell_unexpected_errors", lambda: None)
    monkeypatch.setattr("pyris.gui.report_window.offer_crash", lambda: None)  # asks, if a pyRIS of another test was killed
    file = tmp_path / "rig.yaml"
    for text, engine in (("rig: {engine: twophoton}", "twophoton"), ("save_folder: data", "widefield")):
        file.write_text(text, encoding="utf-8")
        with pytest.raises(KeyboardInterrupt):
            main.main(["--config", str(file), "--profile", ""])
        assert asked.pop() == engine
