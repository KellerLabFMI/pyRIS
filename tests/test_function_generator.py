"""The function generator of the panel "Test outputs": what comes out of the lines, what is refused, and that everything goes off."""

import copy
import time

import numpy as np
import pytest

from pyris.drivers.board.simulated import SimulatedBoard
from pyris.engine.config import load_config
from pyris.engine.function_generator import ANALOG, Blinker, HandWaves, Limits, limits, problem

SHUTTERS = [{"name": "Hand", "line": "port0/line7", "mode": "manual", "covers": ["led:0"], "open_ms": 30},
            {"name": "Auto", "line": "port0/line8", "mode": "auto", "covers": ["led:1"]}]


def square(hz, **more):
    return {"shape": "square", "hz": hz, **more}


def pulses(hz, width_ms):
    return {"shape": "pulses", "hz": hz, "width_ms": width_ms}


@pytest.fixture
def board():
    cfg = copy.deepcopy(load_config("does-not-exist.yaml"))
    cfg["shutters"] = SHUTTERS
    b = SimulatedBoard(cfg)
    b.open()
    yield b
    b.close()


def played(b, bit, seconds=1.0):
    return (b._gen.chunk(0, round(seconds * b.rate))[0] >> bit & 1).astype(int)


def test_lines_and_mirrors_each_with_a_wave_of_their_own():
    axes = {"x": {"shape": "triangle", "hz": 10.0, "amplitude_v": 2.0, "offset_v": 0.5}}
    gen = HandWaves(1e5, 1, (0.0, -0.5), {2: square(100.0), 5: pulses(10.0, 1.0)}, axes, 0.3)
    do, ao = gen.chunk(0, 100_000)
    assert (do & 1).all()  # stays as it is
    for bit, rises, high in ((2, 100, 50_000), (5, 10, 1000)):
        line = (do >> bit & 1).astype(int)
        assert line.sum() == high and (np.diff(line, prepend=0) == 1).sum() == rises
    assert abs(ao[0].max() - 2.5) < 1e-6 and abs(ao[0].min() + 1.5) < 1e-6 and ao[0][0] == 0.5
    assert (ao[1] == -0.5).all() and (ao[2] == 0.3).all()
    pieces = [gen.chunk(i, 777) for i in range(0, 100_000, 777)]  # no seam between the pieces that the board asks for
    assert np.array_equal(np.concatenate([d for d, _ in pieces])[:100_000], do) and np.array_equal(np.hstack([a for _, a in pieces])[:, :100_000], ao)


@pytest.mark.parametrize("shape", ANALOG)
def test_no_shape_goes_beyond_its_amplitude(shape):
    p = np.arange(1000) / 1000
    v = ANALOG[shape](p)
    assert np.abs(v).max() <= 1 and np.ptp(v) > 1.99 and abs(v.mean()) < 0.002


def test_what_is_beyond_the_limits_of_an_output_is_refused():
    cfg = load_config("does-not-exist.yaml")
    shutters = {"S": {"open_ms": 40.0}}
    assert limits(cfg, "led:0", {}).max_hz == 1000 and limits(cfg, "recording", {}).max_hz == 1
    assert limits(cfg, "shutter:S", shutters).shortest_ms == 40 and limits(cfg, "led:0", {}, clock=False).max_hz == 5
    by_shutter = {**cfg, "laser": {**cfg["laser"], "switched_by": "shutter", "shutter_open_ms": 30, "shutter_close_ms": 25}}
    assert limits(by_shutter, "laser", {}) == Limits(max_hz=5, shortest_ms=55)
    light = limits(cfg, "led:0", {})
    assert problem(square(1000.0), light) == "" == problem(pulses(100.0, 0.1), light)
    for bad in (square(1001.0), square(0.0), square(float("nan")), pulses(100.0, 0.05), pulses(100.0, 10.0), pulses(100.0, float("nan")),
                {"shape": "sine", "hz": 1.0}, {"hz": 1.0}):
        assert problem(bad, light)
    galvo = limits({**cfg, "galvo": {**cfg["galvo"], "limit_v": 5.0, "max_step_v": 4.0}}, "galvo:x", {})
    assert problem(square(20.0, amplitude_v=2.0, offset_v=3.0), galvo) == ""
    for bad in (square(20.0, amplitude_v=2.1), square(21.0, amplitude_v=1.0), square(1.0, amplitude_v=2.0, offset_v=3.1), square(1.0, amplitude_v=float("nan")),
                square(1.0, amplitude_v=1.0, offset_v=float("nan")), square(1.0, amplitude_v=-1.0), {"shape": "sine", "hz": 101.0, "amplitude_v": 1.0}):
        assert problem(bad, galvo)


def test_a_light_goes_on_and_off_and_its_shutter_stays_open(board):
    led, auto = board.lines.led[1], board.lines.shutters["Auto"]["bit"]
    board.set_static(leds={1: True}, waves={"led:1": square(10.0)})
    assert played(board, led).sum() == board.rate / 2 and played(board, auto).all()
    board.set_static(tests={"recording": True})  # another output changes nothing
    assert played(board, led).sum() == board.rate / 2 and played(board, board.lines.recording).all()
    board.set_static(leds={1: False})
    assert not board.running and not board.static["waves"]
    board.set_static(leds={1: True})  # from another page: steady
    assert not board.running and board._static_word() >> led & 1
    with pytest.raises(ValueError, match="1000 Hz"):
        board.set_static(leds={1: True}, waves={"led:1": square(2000.0)})
    with pytest.raises(ValueError, match="No output called led:9"):
        board.set_static(waves={"led:9": square(1.0)})


def test_a_shutter_that_moved_by_itself_is_closed_at_the_end(board):
    bit = board.lines.shutters["Hand"]["bit"]
    board.set_static(shutters={"Hand": True}, waves={"shutter:Hand": square(2.0)})
    assert played(board, bit).sum() == board.rate / 2
    board.stop()
    board.make_safe(keep_shutters=True)
    assert not board.static["shutters"]["Hand"] and not board._static_word()
    board.set_shutters({"Hand": True})  # one that the user opened stays open
    board.make_safe(keep_shutters=True)
    assert board.static["shutters"]["Hand"]


def test_a_board_without_a_clock_plays_slow_waves_by_software():
    cfg = copy.deepcopy(load_config("does-not-exist.yaml"))
    cfg["simulation"] = {**cfg.get("simulation", {}), "board_clock": False}
    b = SimulatedBoard(cfg)
    b.open()
    put, keep = [], b._hw_static
    b._hw_static = lambda word, galvo: (put.append(word), keep(word, galvo))
    with pytest.raises(ValueError, match="5 Hz"):
        b.set_static(leds={0: True}, waves={"led:0": square(6.0)})
    b.set_static(leds={0: True}, waves={"led:0": square(5.0)})
    time.sleep(1.0)
    b.stop()
    changes = [w >> b.lines.led[0] & 1 for w in put]
    assert 3 <= sum(changes) <= 6 and changes[-1] == 0 and b.error is None
    b.close()


def test_the_blinker_ends_low_and_tells_when_it_fails():
    states, told = [], []
    blinker = Blinker(states.append, square(5.0), told.append)
    time.sleep(0.5)
    blinker.end()
    assert True in states and states[-1] is False and not told
    Blinker(lambda high: 1 / 0, square(5.0), told.append)._thread.join(5)
    assert told == ["division by zero"]


def test_the_engine_starts_and_ends_waves(tmp_path):
    from test_rig_options import config, settle

    from pyris.engine.engine import Engine
    cfg = config(tmp_path)
    cfg["shutters"] = [SHUTTERS[0]]
    e = Engine(cfg)
    try:
        e.wait_ready()

        def on():
            settle(e)
            return {o["key"] for o in e.outputs() if o["on"]}
        for key in ("led:0", "shutter:Hand", "camera:0"):
            e.set_output(key, True, wave=square(5.0))
        e.set_output("laser", True, 1.0, wave=pulses(100.0, 2.0))
        e.set_output("galvo:y", True, wave=square(2.0, amplitude_v=0.5))
        assert on() == {"led:0", "shutter:Hand", "camera:0", "laser", "galvo:y"} == set(e.board_static["waves"])
        assert e.light_state()["leds"][0]["status"] == e.light_state()["laser"]["status"] == "pulsed" and e.light_in_use
        with pytest.raises(ValueError, match="1000 Hz"):
            e.set_output("led:1", True, wave=square(1500.0))
        e.set_output("led:0", True)  # steady again
        e.set_output("galvo:y", False)
        assert on() == {"led:0", "shutter:Hand", "camera:0", "laser"} and "led:0" not in e.board_static["waves"]
        e.start_live()
        settle(e)
        with pytest.raises(RuntimeError):
            e.set_output("shutter:Hand", True, wave=square(1.0))
        e.stop()
        assert not on() and not e.board_static["waves"] and not e.laser.emission
    finally:
        e.shutdown()


def test_the_panel_offers_a_wave_for_every_output(tmp_path):
    from PySide6 import QtWidgets
    from test_rig_options import config, settle

    from pyris.engine.engine import Engine
    from pyris.gui.devices_page import TestPanel
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = Engine(config(tmp_path))
    try:
        e.wait_ready()
        p = TestPanel(e)
        p.show()

        def look():
            settle(e)
            p.update_state()
            app.processEvents()

        def choose(row, shape):
            i = row.shape.findData(shape)
            row.shape.setCurrentIndex(i)
            row.shape.activated.emit(i)
        look()
        assert set(p.rows) == {o["key"] for o in e.outputs()} and all(r.shape.count() > 2 for r in p.rows.values())
        led, x = p.rows["led:0"], p.rows["galvo:x"]
        assert not led.numbers.isVisible() and x.numbers.isVisible() and led.button.text() == "Switch on"
        choose(led, "pulses")
        look()
        assert led.width.isVisible() and led.button.text() == "Start" and not led.on  # choosing alone switches nothing on
        led.hz.setValue(20.0)
        led.width.setValue(5.0)
        led.button.click()
        look()
        assert led.on and e.board_static["waves"]["led:0"] == pulses(20.0, 5.0) and led.button.text() == "Stop" and p.off.isEnabled()
        led.hz.setValue(40.0)
        led.hz.editingFinished.emit()
        look()
        assert e.board_static["waves"]["led:0"]["hz"] == 40.0
        led.width.setValue(30.0)  # longer than the period
        led.width.editingFinished.emit()
        look()
        assert "high and low" in p.status.text() and e.board_static["waves"]["led:0"] == pulses(40.0, 5.0)
        choose(x, "square")
        assert x.hz.maximum() == 20.0
        p.off.click()
        look()
        assert not led.on and not e.board_static["waves"]
        p.close()
    finally:
        e.shutdown()


@pytest.mark.parametrize("cell", [False, True])
def test_waves_of_the_ephys_outputs(tmp_path, monkeypatch, cell):
    from test_ephys_devices import LASER, LINES, TWO

    from pyris.engine.ephys.engine import EphysEngine
    from pyris.engine.ephys.settings import ELECTRODES, EPHYS
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    cfg = copy.deepcopy(EPHYS if cell else ELECTRODES)
    cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0,
               started_by="here")
    if cell:
        cfg["patch"]["start_line"] = "Dev1/port0/line2"
    else:
        cfg.update(hardware=TWO, lines=LINES, pulse_outputs=LASER)
    pulse = cfg["pulse_outputs"][0]["name"]
    e = EphysEngine(cfg)
    try:
        e.wait_ready()

        def on():
            return {o["key"] for o in e.outputs() if o["on"]}
        e.set_output("line:start", True, wave=square(1.0))
        e.set_output(pulse, True, wave=pulses(50.0, 2.0))
        time.sleep(0.3)  # longer than a single pulse
        assert on() == {"line:start", pulse}
        with pytest.raises(ValueError, match="1 Hz"):
            e.set_output("line:start", True, wave=square(2.0))
        e.set_output(pulse, True, wave=square(20.0))  # another one while it runs
        e.set_output(pulse, False)
        assert on() == {"line:start"}
        e.set_output(pulse, True)  # and a single pulse after it
        e.tests_off()
        assert not on() and not e.testing
        e.set_output("line:start", True, wave=square(1.0))
        e.listen()
        assert not on()
    finally:
        e.shutdown()
