"""Modules made on the Stim page with the function generator, and the stimulation shown in line with the traces."""

import numpy as np
import pytest
from PySide6 import QtWidgets

import pyqtgraph as pg
from pyris.engine.auxrec.pulse_out import PulseOut
from pyris.engine.config import load_config
from pyris.engine.stim.control import Play, write_given
from pyris.engine.stim.modules import MODULES
from pyris.engine.stim.own import SHAPES, STEP, OwnModule, wave
from pyris.engine.stim.rows import Row, rows_of_files, rows_of_run, source_nm
from test_rig_options import config as widefield
from test_rig_options import start  # noqa: F401
from test_stim import aux, rows  # noqa: F401

RATE = 10000.0


@pytest.fixture
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def analog(**limits):
    return OwnModule("own_1", {"name": "LED", "output": "analog", "lowest_v": -5, "highest_v": 5, **limits})


# ------------------------------------------------------------------ what is played
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_shapes_reach_the_volts_and_not_more(shape):
    y = wave(shape, 3.0, 200)
    assert len(y) == 200 and 2.9 < np.abs(y).max() <= 3.0
    if shape in ("biphasic", "sine"):
        assert abs(y.sum()) < 1e-9  # no net current
    else:
        assert y.min() >= 0


def test_steps_follow_each_other():
    m = analog()
    s = {"steps": [{"start_delay_s": 0.5, "train_on_s": 1.0, "inter_hz": 2, "trains": 2, "train_off_s": 0.5},
                   {"start_delay_s": 0.25, "train_on_s": 1.0, "inter_hz": 1, "shape": "sine", "volts": 2.0}]}
    assert m.problems(s, {}, RATE) == [] and m.begins(s) == [(0.5, 3.0), (3.25, 4.25)]
    on, off = m.edges(s, RATE)["trigger"]
    assert (on / RATE).tolist() == [0.5, 1.0, 2.0, 2.5, 3.25] and set((off - on).tolist()) == {100}
    assert m.forms(s) == {"trigger": ((4, "square", 5.0), (1, "sine", 2.0))}


@pytest.mark.parametrize("step, word", [
    ({"volts": 5.5}, "outside the limits"), ({"shape": "sine", "volts": -5.5}, "outside the limits"), ({"volts": 0.0}, "volts"),
    ({"volts": float("nan")}, "volts"), ({"shape": "saw"}, "no shape"), ({"shape": "sine", "pulse_ms": 0.5}, "at least 2 ms"),
    ({"pulse_ms": 200.0}, "")])
def test_what_cannot_be_played_is_refused(step, word):
    problems = analog().step_problems({**STEP, **step}, RATE)
    assert problems and word in " ".join(problems)


def test_waves_may_touch_but_squares_may_not():
    step = {**STEP, "pulse_ms": 100.0, "inter_hz": 10.0}
    assert analog().step_problems({**step, "shape": "sine"}, RATE) == []
    assert analog().step_problems(step, RATE)


def test_a_module_that_only_goes_up_cannot_give_a_sine():
    assert "limits" in analog(lowest_v=0).step_problems({**STEP, "shape": "sine"}, RATE)[0]


def test_a_digital_line_gives_only_squares():
    m = OwnModule("own_1", {"name": "x"})
    assert m.step_problems({**STEP, "shape": "sine"}, RATE) and not m.step_problems(STEP, RATE) and m.forms({"steps": [STEP]}) == {}
    assert m.line_problem("Dev2/ao1") and not m.line_problem("Dev2/port0/line1") and analog().line_problem("Dev2/port0/line1")


def test_volts_are_zero_between_the_pulses():
    p = Play("own_1", "trigger", "Dev2/ao1", np.array([10, 50, 100]), np.array([20, 60, 140]), ((2, "square", 4.0), (1, "sine", -2.0)))
    v = PulseOut.volts(p, 200)
    assert set(v[10:20]) == set(v[50:60]) == {4.0} and np.allclose(v[100:140], wave("sine", -2.0, 40))
    v[10:20] = v[50:60] = v[100:140] = 0
    assert not v.any()


# ------------------------------------------------------------------ the module itself
def test_make_change_and_delete_a_module(aux):  # noqa: F811
    e = aux(first_s=30)
    s = e.stim
    key = s.create("LED ramp", "analog", 0, 5)
    saved = load_config(e.cfg["_path"])
    assert saved["stim_modules"][key]["name"] == "LED ramp" and s.keys()[-1] == key and not s.uses(key)
    with pytest.raises(ValueError, match="already"):
        s.create("led RAMP")
    for wrong in ({"name": " "}, {"output": "current"}, {"output": "analog", "highest_v": 11}, {"output": "analog", "lowest_v": 1}):
        with pytest.raises(ValueError):
            s.create(**{"name": "Other", **wrong})
    s.use(key, True)
    with pytest.raises(ValueError, match="not set"):
        s.arm(key)
    with pytest.raises(ValueError, match="digital line"):
        s.set_lines(key, "aux", trigger="Dev2/port0/line5")
    s.set_lines(key, "aux", trigger="Dev2/ao1")
    s.change(key, steps=[{**STEP, "shape": "ramp_up", "volts": 4.0, "pulse_ms": 50.0}])
    s.arm(key)
    s.edit(key, "LED", "analog", 0, 3)
    assert not s.armed and s.lines(key) == {"trigger": "Dev2/ao1"}
    with pytest.raises(ValueError, match="limits"):
        s.arm(key)  # never made smaller to fit
    s.edit(key, "LED", "digital", 0, 5)
    assert not s.lines(key)  # an analog line is no digital one
    with pytest.raises(ValueError, match="of pyRIS"):
        s.remove("ect")
    s.remove(key)
    assert key not in s.keys() and not s.uses(key) and load_config(e.cfg["_path"])["stim_modules"][key] is None
    assert s.create("LED") != key  # its number is not given to another one: files speak of it


def test_own_modules_of_a_widefield_board_are_digital(tmp_path, start):  # noqa: F811
    e = start(widefield(tmp_path))
    s = e.stim
    key = s.create("Valve")
    s.set_lines(key, "imaging", trigger="port0/line20")
    s.change(key, steps=[{**STEP, "start_delay_s": 0.2, "train_on_s": 0.4}])
    s.use(key, True)
    s.arm(key)
    e.start_recording(duration_s=1.0)
    row, = rows_of_run(e)
    assert row.name == "Valve" and np.allclose(row.on, [0.2, 0.4], atol=1e-3)
    assert e.wait_idle(40)["problems"] == []
    path = next(tmp_path.rglob("*_estim.csv"))
    read, = rows_of_files([tmp_path / "nowhere", path.parent], path.name.removesuffix("_estim.csv"), s.modules)
    assert read.name == "Valve" and np.allclose(read.on, row.on, atol=1e-5) and np.allclose(read.off, row.off, atol=1e-5)
    assert rows_of_run(e) == []
    s.edit(key, "Valve", "analog", 0, 5)
    assert "galvos" in s.cannot(key)


def test_shapes_and_volts_are_in_the_file(tmp_path):
    plays = [Play("own_1", "trigger", "Dev2/ao1", np.array([100, 200, 300]), np.array([150, 250, 350]), ((2, "sine", 1.5), (1, "ramp_up", 2.0))),
             Play("ect", "eeg_off", "Dev2/port0/line9", np.array([50]), np.array([400]))]
    write_given(tmp_path / "S1-T1_estim.csv", plays, 1000.0)
    got = rows(tmp_path / "S1-T1_estim.csv")
    assert [(r["shape"], r["volts"]) for r in got] == [("ttl", ""), ("sine", "1.5"), ("sine", "1.5"), ("ramp_up", "2")]
    ect, own = rows_of_files([tmp_path], "S1-T1", {**MODULES, "own_1": analog()})
    assert own.name == "LED" and own.forms == plays[0].forms and own.on.tolist() == [0.1, 0.2, 0.3]
    assert ect.forms == () and ect.name.startswith("ECT, ")
    assert [r.name for r in rows_of_files([tmp_path], "S1-T1")][1] == "own_1"  # made on another computer
    (tmp_path / "S1-T1_estim.csv").write_text("module,signal\nect,trigger\n", encoding="utf-8")
    with pytest.raises(ValueError, match="on_s"):
        rows_of_files([tmp_path], "S1-T1")


# ------------------------------------------------------------------ the page
def test_the_function_generator(aux, app):  # noqa: F811
    from pyris.gui.stim_page import StimPage
    e = aux(first_s=30)
    p = StimPage(e, {})
    try:
        p.show()
        p.new_btn.click()
        app.processEvents()
        g, key = p.generator, p.shown
        assert g.isVisible() and key.startswith("own_") and p.plan.isVisible()  # seen before it is used
        g.name.setText("LED ramp")
        g.output.setCurrentIndex(g.output.findData("analog"))
        g._edited()
        g.line.setText("Dev2/ao1")
        g._edited()
        g.apply_btn.click()
        assert e.stim.modules[key].analog and p.buttons[key].text().startswith("LED ramp")
        g.add_btn.click()
        g.shape.setCurrentIndex(g.shape.findData("ramp_up"))
        g._set("shape", "ramp_up")
        assert [s["shape"] for s in g.steps()] == ["square", "ramp_up"] and g.at == 1
        g.up_btn.click()
        assert [s["shape"] for s in g.steps()] == ["ramp_up", "square"] and g.at == 0
        g.copy_btn.click()
        assert [s["shape"] for s in g.steps()] == ["ramp_up", "ramp_up", "square"]
        g.delete_btn.click()
        assert len(g.steps()) == 2
        p.buttons[key].click()
        assert not e.stim.uses(key)  # only looked at
        p.use_btns[key].click()
        g.arm.arm_btn.click()
        assert e.stim.armed == {key} and not g.add_btn.isEnabled()
        e.stim.disarm(key)
        g.delete_module()
        app.processEvents()
        assert key not in p.buttons and p.shown != key
    finally:
        p.close()
        p.deleteLater()


# ------------------------------------------------------------------ in line with the traces
def test_light_has_the_colour_of_its_wavelength(tmp_path, app):
    from pyris.engine.optics import wavelength_color
    from pyris.gui.stim_trace import color_of
    assert [source_nm({}, "own_1", n) for n in ("LED 595", "470 nm", "laser 638nm", "LED ramp", "Module 500", "TMS")] == [595, 470, 638, None, None, None]
    assert source_nm({}, "opto") is None
    cfg = load_config("rigs/rig1-wf-optostim/rig.yaml")
    cfg.update(optics_file=str(tmp_path / "optics.yaml"))
    cfg["laser"]["wavelength_nm"] = 0
    (tmp_path / "optics.yaml").write_text("current: x\nmicroscopes: [{name: x, laser_nm: 638}]\n", encoding="utf-8")
    assert source_nm(cfg, "opto") == 638 and source_nm(cfg, "opto", signal="control") is None
    red, blue = (color_of(Row("Opto", np.zeros(1), np.ones(1), nm=nm)) for nm in (638, 470))
    assert red == wavelength_color(638) and int(red[1:3], 16) > 2 * int(red[5:7], 16) and int(blue[5:7], 16) > 2 * int(blue[1:3], 16)
    assert color_of(Row("ECT", np.zeros(1), np.ones(1)), 1) != color_of(Row("ECT", np.zeros(1), np.ones(1)), 0)


def test_the_strip_follows_its_plot_and_its_button(app):
    from pyris.gui.stim_trace import DRAWN, StimStrip, StimSwitch
    cfg = {"display": {}}
    box = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(box)
    plot, switch = pg.PlotWidget(), StimSwitch(cfg)
    strip, button = StimStrip(plot, switch), switch.button()
    for w in (plot, strip, button):
        lay.addWidget(w)
    try:
        box.show()
        assert not strip.isVisible()  # no stimulation, no empty place
        strip.set_rows([Row("ECT", np.array([2.0]), np.array([2.5])), Row("nothing", np.zeros(0), np.zeros(0)),
                        Row("LED", np.array([4.0, 5.0]), np.array([4.5, 5.5]), ((1, "sine", 2.0), (1, "square", 1.0)))])
        assert strip.isVisible() and len(strip.rows) == 2
        plot.setXRange(4.8, 8.0, padding=0)
        assert np.allclose(strip.getPlotItem().getViewBox().viewRange()[0], [4.8, 8.0])
        ect, led = (c.getData() for c in strip.getPlotItem().listDataItems())
        assert np.ptp(ect[1]) == 0  # the shock is over
        assert led[0].min() == 4.8 and 5.0 in led[0] and 4.0 not in led[0]
        button.click()
        assert not strip.isVisible() and cfg["display"]["stim_trace"] is False
        button.click()
        assert strip.isVisible() and cfg["display"]["stim_trace"] is True
        on = np.arange(50000) / 50
        strip.set_rows([Row("Opto", on, on + 0.01)])
        plot.setXRange(0, 1000, padding=0)
        assert len(strip.getPlotItem().listDataItems()[0].getData()[0]) <= 4 * DRAWN + 2  # quick, however many there are
        plot.setXRange(10, 11, padding=0)
        assert len(strip.getPlotItem().listDataItems()[0].getData()[0]) > 4 * 49
    finally:
        box.close()
        box.deleteLater()
