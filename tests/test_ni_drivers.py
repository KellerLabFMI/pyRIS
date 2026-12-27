"""The drivers for boards of National Instruments: what they ask of nidaqmx, and what they do when the board reports an error."""

import copy
import queue

import numpy as np
import pytest
from nidaqmx.constants import AcquisitionType, Edge, OverwriteMode, RegenerationMode
from nidaqmx_checked import install

from pyris.engine.config import DEFAULTS, complete
from pyris.engine.timing import AcqParams, SensorModel, solve
from pyris.engine.waveforms import Generator, PulseTable


# ------------------------------------------------------------------ triggers, LEDs, laser and mirrors of a recording
def settings(opto=True, power="analog"):
    cfg = complete(copy.deepcopy(DEFAULTS))
    cfg["hardware"].update(board="ni", opto=opto)
    cfg["board"].update(device="Dev1", camera_exposure_in=["PFI0", "PFI2"], sample_rate_hz=20000)
    cfg["laser"].update(power_control=power, analog_line="ao2")
    cfg["acquisition"].update(exposure_ms=5.0, binning=4, roi=[824, 824, 400, 400])
    return cfg


def a_run(b, cfg, n_cycles=200, opto=True):
    s = solve(AcqParams.from_config(cfg), SensorModel.from_config(cfg))
    assert s.ok, s.errors
    on = np.array([1000, 9000], dtype=np.int64)
    table = PulseTable(on, on + 200, on - 500, np.array([[1.0, -2.0], [0.5, 3.0]]), on - 500, np.array([10.0, 20.0]), [], []) if opto else None
    gen = Generator(s, b.lines, n_cycles, table, power_analog={"v_per_mw": 0.05} if b.power_line else None)
    gen.exposure_log = (0, 1)
    return gen


def played(step=700):
    """A board on which that many samples are played between two questions."""
    def generated(task):
        task.answers["n"] = task.answers.get("n", 0) + step
        return task.answers["n"]
    return generated


def room(task):
    return task.set["out_stream.output_buf_size"] + task.answers.get("n", 0) - sum(w.shape[-1] for w in task.written)


def edges_of(gen, camera, lost=()):
    ticks = [gen.frame_tick(k, f) for k, c in enumerate(gen.s.cameras) if c["camera"] == camera for f in range(gen.n_cycles)]
    return np.array(sorted(ticks))[[i for i in range(len(ticks)) if i not in lost]]


def counter(edges):
    """Sampled with the clock of the board: at each tick the number of exposures so far."""
    def available(task):
        clock = next(t for name in ("pyris_ao", "pyris_do") for t in task.made if t.name == name)
        return clock.answers.get("n", 0) - task.answers.get("k", 0)

    def read(task, number_of_samples_per_channel, **_):
        first = task.answers.get("k", 0)
        task.answers["k"] = first + number_of_samples_per_channel
        return np.searchsorted(edges[task.name], np.arange(first, first + number_of_samples_per_channel), side="right").tolist()
    return available, read


def start(monkeypatch, cfg, opto=True, lost=(), **answers):
    from pyris.drivers.board.ni import NiBoard
    edges = {}
    available, read = counter(edges)
    ni = install(monkeypatch, out_stream__total_samp_per_chan_generated=answers.pop("generated", played()), out_stream__space_avail=room,
                 in_stream__avail_samp_per_chan=available, read=read, **answers)
    queues = [queue.Queue(), queue.Queue()]
    b = NiBoard(cfg, queues)
    b.open()
    gen = a_run(b, cfg, opto=opto)
    edges.update({f"pyris_exp{c}": edges_of(gen, c, lost) for c in (0, 1)})
    ni.made.clear()
    ni.happened.clear()
    b.run(gen)
    b._thread.join(30)
    assert not b.running
    return b, gen, {t.name: t for t in ni.made if t.name}, ni, queues


def said(q):
    out = []
    while not q.empty():
        out.append(q.get())
    return out


def test_every_sample_of_a_recording_goes_to_the_board_once_and_in_order(monkeypatch):
    b, gen, tasks, ni, queues = start(monkeypatch, settings())
    assert b.error is None
    do, ao = tasks["pyris_do"], tasks["pyris_ao"]
    assert do.channels == ["Dev1/port0"] and ao.channels == ["Dev1/ao0", "Dev1/ao1", "Dev1/ao2"]
    digital, analog = gen.chunk(0, gen.total_ticks)
    assert np.array_equal(np.concatenate(do.written)[:gen.total_ticks], digital)
    assert np.array_equal(np.concatenate(ao.written, axis=1)[:, :gen.total_ticks], analog)
    assert analog[2].max() == 1.0 and analog[1].min() == -2.0  # 20 mW at 0.05 V/mW, and the mirrors: the pulses are in it
    b.close()


def test_all_outputs_and_exposures_share_the_clock_of_the_mirrors(monkeypatch):
    b, gen, tasks, ni, queues = start(monkeypatch, settings())
    clocks = {name: dict(t.calls)["timing.cfg_samp_clk_timing"] for name, t in tasks.items()}
    assert "source" not in clocks["pyris_ao"] and {clocks[k]["source"] for k in ("pyris_do", "pyris_exp0", "pyris_exp1")} == {"/Dev1/ao/SampleClock"}
    assert {(c["rate"], c["sample_mode"]) for c in clocks.values()} == {(20000.0, AcquisitionType.CONTINUOUS)}
    order = [name for what, name in ni.happened if what == "start"]
    assert order[-1] == "pyris_ao" and set(order[:-1]) == {"pyris_do", "pyris_exp0", "pyris_exp1"}  # the others wait for its clock
    for name in ("pyris_do", "pyris_ao"):  # nothing is played twice if the program is late: the board reports an error
        assert tasks[name].set["out_stream.regen_mode"] == RegenerationMode.DONT_ALLOW_REGENERATION
    assert [tasks[f"pyris_exp{k}"].set["channel0.ci_count_edges_term"] for k in (0, 1)] == ["/Dev1/PFI0", "/Dev1/PFI2"]
    assert dict(tasks["pyris_exp0"].calls)["ci_channels.add_ci_count_edges_chan"]["edge"] == Edge.RISING


def test_an_exposure_that_did_not_come_is_known(monkeypatch):
    b, gen, tasks, ni, queues = start(monkeypatch, settings(), lost=(3, 77))
    for cam in (0, 1):
        r = b.exposure_report[cam]
        n = r["triggers"]
        assert r["n_missed"] == 2 and r["exposures"] == n - 2 and r["unexpected"] == 0 and n >= gen.n_cycles
        told = [e for kind, data in said(queues[cam]) if kind == "exp" for e in data]
        assert len(told) == n - 2 and not set(map(tuple, r["missed"])) & set(told)


def test_without_opto_the_digital_lines_have_their_own_clock(monkeypatch):
    b, gen, tasks, ni, queues = start(monkeypatch, settings(opto=False), opto=False)
    assert b.error is None and "pyris_ao" not in tasks
    assert "source" not in dict(tasks["pyris_do"].calls)["timing.cfg_samp_clk_timing"]
    assert dict(tasks["pyris_exp0"].calls)["timing.cfg_samp_clk_timing"]["source"] == "/Dev1/do/SampleClock"
    assert [name for what, name in ni.happened if what == "start"][-1] == "pyris_do"
    assert not any(c.startswith("Dev1/ao") for t in ni.made for c in t.channels)  # its analog outputs are not touched


def test_a_board_that_runs_empty_ends_the_run_with_everything_off(monkeypatch):
    def generated(task):
        task.answers["n"] = task.answers.get("n", 0) + 700
        if task.answers["n"] > 9500:  # the second laser pulse is on
            raise RuntimeError("-200290: the generation has stopped to prevent the regeneration of old samples")
        return task.answers["n"]
    b, gen, tasks, ni, queues = start(monkeypatch, settings(), generated=generated)
    assert "-200290" in b.error
    assert all(t.closed for t in ni.made)
    after = ni.made[-2:]  # by software, once the clocked tasks are closed: the board would keep the last sample
    assert [t.channels[0] for t in after] == ["Dev1/port0", "Dev1/ao0"] and ni.happened.index(("close", "pyris_do")) < ni.happened.index(("close", "Dev1/port0"))
    assert after[0].written == [0] and after[1].written[0].tolist() == [*b.park, 0.0]  # light off before the mirrors move


@pytest.mark.parametrize("fails", ["ci_channels.add_ci_count_edges_chan", "do_channels.add_do_chan"])
def test_a_line_that_is_refused_leaves_no_task_open(monkeypatch, fails):
    def refuse(task, **given):
        if task.name:
            raise RuntimeError("-200170: physical channel does not exist")
        task.channels.append("Dev1/port0")
    b, gen, tasks, ni, queues = start(monkeypatch, settings(), **{fails.replace(".", "__"): refuse})
    assert "-200170" in b.error and tasks and all(t.closed for t in ni.made) and not any(n in tasks for what, n in ni.happened if what == "start")


def test_the_light_goes_on_after_the_mirrors_and_off_before_them(monkeypatch):
    from pyris.drivers.board.ni import NiBoard
    ni = install(monkeypatch)
    b = NiBoard(settings())
    b.open()
    ni.made.clear()
    b.set_static(laser=True, galvo=(1.0, 2.0), power_v=0.7)
    assert [t.channels[0] for t in ni.made] == ["Dev1/ao0", "Dev1/port0"] and ni.made[0].written[0].tolist() == [1.0, 2.0, 0.7]
    assert ni.made[1].written == [1 << b.lines.laser]
    ni.made.clear()
    b.set_static(laser=False, galvo=(0.0, 0.0))
    assert [t.channels[0] for t in ni.made] == ["Dev1/port0", "Dev1/ao0"] and ni.made[0].written == [0] and ni.made[1].written[0].tolist() == [0, 0, 0]


# ------------------------------------------------------------------ the auxiliary recorder and the start signal
def aux(**changes):
    from pyris.engine.auxrec.settings import AUXREC
    cfg = copy.deepcopy(AUXREC)
    cfg["analog_in"].update(device="Dev2", terminal="RSE", range_v=10.0, buffer_s=30.0)
    cfg["channels"] = [{**cfg["channels"][0], "input": f"ai{k}"} for k in (0, 3, 5)]
    return cfg


def test_inputs_are_recorded_in_the_order_of_the_channels_and_never_overwritten(monkeypatch):
    from pyris.drivers.analog_in.ni import NiAnalogIn
    ni = install(monkeypatch, timing__samp_clk_rate=999.5, read=lambda task, n: np.arange(3)[:, None] * 100 + np.arange(n))
    d = NiAnalogIn(aux())
    asked = d.rate
    d.start()
    t, = ni.made
    assert t.channels == ["Dev2/ai0", "Dev2/ai3", "Dev2/ai5"]
    clock = dict(t.calls)["timing.cfg_samp_clk_timing"]
    assert clock["rate"] == asked and clock["samps_per_chan"] == t.set["in_stream.input_buf_size"] >= 30 * asked
    assert t.set["in_stream.over_write"] == OverwriteMode.DO_NOT_OVERWRITE_UNREAD_SAMPLES
    assert d.rate == 999.5  # what the board really does is what the file says
    data = d.read()
    assert data.shape == (d.block, 3) and data[2].tolist() == [2, 102, 202]
    d.stop()
    d.stop()
    assert t.closed


def test_the_start_signal_is_read_and_a_wrong_line_leaves_nothing_open(monkeypatch):
    from pyris.drivers.trigger_in.ni import NiTriggerIn
    levels = iter([False, False, True])
    ni = install(monkeypatch, read=lambda task: next(levels))
    d = NiTriggerIn({"trigger": {"device": "Dev3", "line": "port1/line2"}})
    assert d.open() == "NI PCIe-6363 (Dev3/port1/line2)" and (d.read(), d.read()) == (False, True)
    d.close()
    assert ni.made[0].channels == ["Dev3/port1/line2"] and ni.made[0].closed

    def fails(task):
        raise RuntimeError("no such line")
    ni = install(monkeypatch, read=fails)
    with pytest.raises(RuntimeError, match="no such line"):
        d.open()
    assert ni.made[0].closed and d.task is None


# ------------------------------------------------------------------ outputs of the VR controller
def controller(**lines):
    from pyris.drivers.analog_out.ni import SIGNALS, NiOutputs
    return NiOutputs({"outputs": {**dict.fromkeys((*SIGNALS, "playback_trigger", "gate", "start"), ""), **lines}})


def test_outputs_of_the_vr_controller_begin_and_end_at_0_v(monkeypatch):
    ni = install(monkeypatch, out_stream__total_samp_per_chan_generated=12, is_task_done=lambda task: False)
    d = controller(running="Dev1/ao0", visual_flow="Dev1/ao1", rotation="Dev2/ao0", playback_trigger="/Dev1/PFI3")
    assert d.open() == "NI PCIe-6363 (Dev1), NI PCIe-6363 (Dev2)"
    assert [(t.channels, np.ravel(t.written[-1]).tolist()) for t in ni.made] == [(["Dev1/ao0", "Dev1/ao1"], [0, 0]), (["Dev2/ao0"], [0])]
    ni.made.clear()
    d.begin(("running", "rotation"))
    d.write({"running": 1.5, "rotation": -2.0, "visual_flow": 9.0})
    assert [(t.channels, np.ravel(t.written[-1]).tolist()) for t in ni.made] == [(["Dev1/ao0"], [1.5]), (["Dev2/ao0"], [-2.0])]
    ni.made.clear()
    d.close()
    assert all(t.closed for t in ni.made) and all(not np.any(t.written[-1]) for t in ni.made) and len(ni.made) == 2


def test_a_playback_waits_for_its_trigger_with_the_first_value_out(monkeypatch):
    ni = install(monkeypatch, out_stream__total_samp_per_chan_generated=12, is_task_done=lambda task: False)
    d = controller(running="Dev1/ao0", perturbation="Dev1/ao2", visual_flow="Dev1/ao1", playback_trigger="/Dev1/PFI3")
    d.open()
    ni.made.clear()
    ni.happened.clear()
    data = np.arange(20.0).reshape(len(d.PLAYED), 5)
    d.arm(data, 1000.0)
    t, = ni.made
    rows = [i for i, s in enumerate(d.PLAYED) if d.line(s)]
    assert [d.line(d.PLAYED[i]) for i in rows] == t.channels
    assert np.array_equal(np.ravel(t.written[0]), data[rows, 0]) and np.array_equal(np.atleast_2d(t.written[1]), data[rows])
    assert dict(t.calls)["triggers.start_trigger.cfg_dig_edge_start_trig"]["trigger_source"] == "/Dev1/PFI3"
    assert dict(t.calls)["timing.cfg_samp_clk_timing"]["samps_per_chan"] == data.shape[1]
    assert [what for what, _ in ni.happened] == ["stop", "start"] and d.played() == (12, False)
    d.close()
    away = controller(visual_flow="Dev1/ao1", running_playback="Dev2/ao1", playback_trigger="/Dev1/PFI3")
    away.open()
    with pytest.raises(RuntimeError, match="not on the board"):
        away.arm(data, 1000.0)
